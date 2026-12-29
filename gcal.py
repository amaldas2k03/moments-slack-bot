"""Optional Google Calendar connection: read-only, and only when you open the picker."""

import base64
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from cryptography.fernet import Fernet, InvalidToken

import db

SCOPE = "https://www.googleapis.com/auth/calendar.events.owned.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
CALLBACK_PATH = "/google/callback"
SETTINGS = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI", "GOOGLE_TOKEN_KEY")

EXPIRES = 10 * 60  # seconds to finish connecting
AHEAD = 7 * 24 * 60 * 60
MAX_EVENTS = 50  # Slack allows 100 blocks in a modal, and each event uses one

FAILED = (OSError, HTTPException, ValueError, KeyError)  # network trouble, a refusal, or an unexpected reply

# Connections in progress, one per Slack user. Memory only: a restart just means starting again.
pending = {}


def enabled():
    return all(os.environ.get(name) for name in SETTINGS)


# --- Connecting: start() -> Google -> on_callback() -> check_code() -> finish() ---

def start(user_id):
    """Begin connecting and return the Google sign-in link. Replaces any earlier attempt by this person."""
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    pending[user_id] = {"state": state, "verifier": verifier, "expires": time.time() + EXPIRES}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return AUTH_URL + "?" + urlencode({
        "client_id": os.environ["GOOGLE_CLIENT_ID"], "redirect_uri": os.environ["GOOGLE_REDIRECT_URI"],
        "response_type": "code", "scope": SCOPE, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent",  # together these make Google send a refresh token
    })


def on_callback(query):
    """Handle Google's redirect and return the text to show in the browser. Makes no calls and saves nothing."""
    params = parse_qs(query)
    state, google_code = params.get("state", [""])[0], params.get("code", [""])[0]
    attempt = next((p for p in list(pending.values()) if state and p["state"] == state), None)
    if attempt is None or attempt["expires"] < time.time():
        return "This link has expired or was already used. Go back to Slack and connect again."
    attempt["state"] = None  # single use
    if not google_code:
        return "Nothing was connected. You can close this tab."
    # The state ties this to a Slack user, but not to whoever is at this browser: someone could send a colleague
    # their own link and end up with that colleague's calendar. Typing this code into Slack proves both are you.
    attempt["google_code"], attempt["confirm"] = google_code, secrets.token_hex(4)
    return (f"Your code is {attempt['confirm']}. Type it into the Dost window in Slack to finish. "
            "If someone sent you this link, close this tab and don't share the code: it would show them your calendar.")


def check_code(user_id, typed):
    """Return an error message for the modal, or None if the code is right."""
    attempt = pending.get(user_id)
    if attempt is None or attempt["expires"] < time.time():
        return "That took too long. Close this window and connect again."
    if "confirm" not in attempt:
        return "Sign in with Google first. The page you land on shows your code."
    if typed.strip().lower() != attempt["confirm"]:
        return "That code doesn't match."
    return None


def finish(user_id):
    """Swap Google's one-time code for a refresh token and store it encrypted. True if it worked."""
    attempt = pending.pop(user_id, None)
    if attempt is None:
        return False
    try:
        token = call(TOKEN_URL, {
            **client_details(), "grant_type": "authorization_code", "code": attempt["google_code"],
            "code_verifier": attempt["verifier"], "redirect_uri": os.environ["GOOGLE_REDIRECT_URI"],
        })["refresh_token"]
        encrypted = cipher().encrypt(token.encode()).decode()
    except FAILED as error:
        log_failure("connect", error)
        return False
    save_token(user_id, encrypted)
    return True


# --- Using and ending the connection ---

def events(user_id):
    """(status, events) for the next 7 days. Status is "ok", "disconnected" or "error". Nothing is saved."""
    try:
        token = stored_token(user_id)
        access = call(TOKEN_URL, {**client_details(), "grant_type": "refresh_token", "refresh_token": token})
        now = int(time.time())
        found = call(EVENTS_URL + "?" + urlencode({
            "timeMin": rfc3339(now), "timeMax": rfc3339(now + AHEAD), "singleEvents": "true", "orderBy": "startTime",
            "eventTypes": "default",  # leaves out birthdays, focus time, out of office and working location
            "maxResults": MAX_EVENTS, "fields": "items(summary,start/dateTime)",
        }), access_token=access["access_token"])
    except InvalidToken:  # nothing stored, or the encryption key has changed
        forget(user_id)
        return "disconnected", []
    except FAILED as error:
        if isinstance(error, HTTPError) and error.code == 400 and b"invalid_grant" in error.read():
            forget(user_id)  # access was removed at Google, or it expired
            return "disconnected", []
        log_failure("events", error)
        return "error", []
    timed = []
    for item in found.get("items", []):
        starts = item.get("start", {}).get("dateTime")  # all-day events don't have one
        at = int(datetime.fromisoformat(starts).timestamp()) if starts else 0
        if at > now:  # Google also returns events that are already under way
            timed.append({"title": " ".join(item.get("summary", "").split())[:150], "at": at})
    return "ok", timed


def disconnect(user_id):
    """Forget the token and revoke it at Google. False if Google may still list Dost as connected."""
    pending.pop(user_id, None)
    if not connected(user_id):
        return True
    try:
        call(REVOKE_URL, {"token": stored_token(user_id)})
    except (InvalidToken, *FAILED) as error:
        log_failure("revoke", error)
        return getattr(error, "code", None) == 400  # Google says the token was already invalid
    finally:
        forget(user_id)  # even if Google can't be reached
    return True


def connected(user_id):
    return bool(encrypted_token(user_id))


def encrypted_token(user_id):
    with db.connect() as conn:
        row = conn.execute("SELECT google_token FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return row and row["google_token"]


def save_token(user_id, encrypted):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (user_id, google_token) VALUES (?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET google_token = excluded.google_token",
            (user_id, encrypted),
        )


def forget(user_id):
    with db.connect() as conn:
        conn.execute("UPDATE users SET google_token = NULL WHERE user_id = ?", (user_id,))


def cipher():
    return Fernet(os.environ.get("GOOGLE_TOKEN_KEY", ""))


def stored_token(user_id):
    return cipher().decrypt(encrypted_token(user_id) or "").decode()


# --- Talking to Google ---

def client_details():
    return {"client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"]}


def call(url, form=None, access_token=None):
    """GET, or POST if there is a form. Tokens go in the body or a header, never in the URL."""
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
    request = Request(url, data=urlencode(form).encode() if form else None, headers=headers)
    with urlopen(request, timeout=10) as response:
        return json.loads(response.read() or "{}")


def log_failure(step, error):
    # Type and status only: Google's reply could contain calendar data or a token.
    logging.warning("google calendar %s failed: %s %s", step, type(error).__name__, getattr(error, "code", ""))


def rfc3339(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


# --- The callback page: the only thing on this port ---

class Callback(BaseHTTPRequestHandler):
    timeout = 10
    server_version, sys_version = "Dost", ""

    def do_GET(self):
        url = urlsplit(self.path)
        found = url.path == CALLBACK_PATH
        body = (on_callback(url.query) if found else "Not found").encode()
        self.send_response(200 if found else 404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # the default log line includes the URL, which holds Google's one-time code


def start_server():
    """Runs only when Google is set up. Railway sets PORT; without it, only this computer can connect."""
    port = os.environ.get("PORT")
    server = ThreadingHTTPServer(("0.0.0.0" if port else "127.0.0.1", int(port or 8080)), Callback)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
