"""Google Calendar, with Google mocked."""

import base64
import hashlib
import io
import json
import logging
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import MagicMock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

import pytest
from conftest import flat
from cryptography.fernet import Fernet
from test_app import app  # noqa: F401  (fixture)

import db
import gcal
import web
import home
import moments

NOW = 1_800_000_000


class FakeGoogle:
    """Stands in for gcal.call and remembers every request."""

    def __init__(self):
        self.requests, self.items, self.fail = [], [], {}

    def __call__(self, url, form=None, access_token=None):
        self.requests.append((url, form, access_token))
        base = url.split("?")[0]
        if base in self.fail:
            raise self.fail[base]
        return {gcal.TOKEN_URL: {"access_token": "ACCESS", "refresh_token": "REFRESH"},
                gcal.EVENTS_URL: {"items": self.items}, gcal.REVOKE_URL: {}}[base]

    def urls(self):
        return [url.split("?")[0] for url, *_ in self.requests]


def refusal(code, body=b"{}"):
    return HTTPError("https://google", code, "no", {}, io.BytesIO(body))


@pytest.fixture(autouse=True)
def google(monkeypatch):
    for name in gcal.SETTINGS:
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr("time.time", lambda: NOW)
    gcal.pending.clear()
    fake = FakeGoogle()
    monkeypatch.setattr(gcal, "call", fake)
    return fake


def sign_in(user_id="U1"):
    """Go through Google and return the code shown in the browser."""
    params = parse_qs(urlsplit(gcal.start(user_id)).query)
    page = gcal.on_callback(f"state={params['state'][0]}&code=GCODE")
    return page.split("Your code is ")[1].split(".")[0]


def connect(user_id="U1"):
    assert gcal.check_code(user_id, sign_in(user_id)) is None
    assert gcal.finish(user_id)


def database():
    with db.connect() as conn:
        return "\n".join(conn.iterdump())


def view_of(call):
    return json.dumps(call.call_args.kwargs["view"])


def event(title, seconds):
    return {"summary": title, "start": {"dateTime": gcal.rfc3339(NOW + seconds)}}


# --- connecting ---

def test_connecting_uses_pkce_and_stores_only_an_encrypted_token(google):
    params = parse_qs(urlsplit(gcal.start("U1")).query)
    assert params["scope"] == ["https://www.googleapis.com/auth/calendar.events.owned.readonly"]
    code = gcal.on_callback(f"state={params['state'][0]}&code=GCODE").split("Your code is ")[1].split(".")[0]
    assert google.requests == [] and not gcal.connected("U1")  # nothing happens until the code is typed in Slack
    assert gcal.check_code("U1", f" {code.upper()} ") is None
    assert gcal.finish("U1") and gcal.connected("U1")
    [(_, form, _)] = google.requests
    digest = hashlib.sha256(form["code_verifier"].encode()).digest()
    assert params["code_challenge"] == [base64.urlsafe_b64encode(digest).rstrip(b"=").decode()]
    assert "REFRESH" not in database() and gcal.stored_token("U1") == "REFRESH"


def test_state_works_once_and_must_match():
    state = parse_qs(urlsplit(gcal.start("U1")).query)["state"][0]
    for query in ("", "code=G", "state=&code=G", "state=wrong&code=G", "state=None&code=G"):
        assert "expired or was already used" in gcal.on_callback(query)
    assert "Your code is" in gcal.on_callback(f"state={state}&code=G")
    assert "already used" in gcal.on_callback(f"state={state}&code=OTHER")
    assert gcal.pending["U1"]["google_code"] == "G"


def test_state_and_code_expire(monkeypatch):
    state = parse_qs(urlsplit(gcal.start("U1")).query)["state"][0]
    code = sign_in("U2")
    monkeypatch.setattr("time.time", lambda: NOW + gcal.EXPIRES + 1)
    assert "expired" in gcal.on_callback(f"state={state}&code=G")
    assert "too long" in gcal.check_code("U2", code)


def test_a_new_attempt_cancels_the_old_link():
    old = parse_qs(urlsplit(gcal.start("U1")).query)["state"][0]
    gcal.start("U1")
    assert "expired" in gcal.on_callback(f"state={old}&code=G")


def test_saying_no_at_google_connects_nothing():
    state = parse_qs(urlsplit(gcal.start("U1")).query)["state"][0]
    assert "Nothing was connected" in gcal.on_callback(f"state={state}&error=access_denied")
    assert "Sign in with Google first" in gcal.check_code("U1", "anything")


def test_the_code_only_works_for_the_person_who_started():
    code = sign_in("U1")
    gcal.start("U2")
    assert gcal.check_code("U2", code) and gcal.check_code("U3", code)
    assert "doesn't match" in gcal.check_code("U1", "wrong é")


def submit_code(app, code, client):  # noqa: F811
    ack = MagicMock()
    app.submit_connect_calendar(ack, {"user": {"id": "U1"}},
                                {"id": "V1", "state": {"values": {"code": {"value": {"value": code}}}}}, client)
    return ack.call_args.kwargs


def test_connecting_from_slack(app, google):  # noqa: F811
    client = MagicMock()
    app.on_connect_calendar(MagicMock(), {"user": {"id": "U1"}, "trigger_id": "T"}, client)
    link = client.views_open.call_args.kwargs["view"]["blocks"][1]["elements"][0]["url"]
    page = gcal.on_callback(f"state={parse_qs(urlsplit(link).query)['state'][0]}&code=G")
    assert "errors" in submit_code(app, "wrong", client) and google.requests == []
    submit_code(app, page.split("Your code is ")[1].split(".")[0], client)
    assert "Connected." in view_of(client.views_update)
    assert "pick_from_calendar" in view_of(client.views_publish)


@pytest.mark.parametrize("error", [refusal(400), URLError("down"), TimeoutError()])
def test_failed_exchange_connects_nothing_and_logs_no_secrets(app, google, caplog, error):  # noqa: F811
    google.fail[gcal.TOKEN_URL] = error
    client = MagicMock()
    with caplog.at_level(logging.DEBUG):
        submit_code(app, sign_in(), client)
    assert "couldn't connect" in view_of(client.views_update) and not gcal.connected("U1")
    assert "failed" in caplog.text and "GCODE" not in caplog.text


# --- the callback server ---

def test_server_answers_only_its_own_pages_and_never_logs_the_url(capfd, caplog):
    state = parse_qs(urlsplit(gcal.start("U1")).query)["state"][0]
    server = ThreadingHTTPServer(("127.0.0.1", 0), web.Pages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(f"{base}/google/callback?state={state}&code=SECRET") as page:
            assert "Your code is" in page.read().decode()
            assert page.headers["Cache-Control"] == "no-store"
        with urlopen(base + "/breathe.gif") as gif:
            assert gif.headers["Content-Type"] == "image/gif" and gif.read(6) == b"GIF89a"
        for path in ("/", "/assets/breathe.gif", "/moments.db", "/google/callback/x"):
            with pytest.raises(HTTPError) as error:
                urlopen(base + path)
            assert error.value.code == 404
            error.value.close()
    finally:
        server.shutdown()
        server.server_close()
    out, err = capfd.readouterr()
    assert "SECRET" not in out + err + caplog.text


# --- the picker ---

def open_picker(app):  # noqa: F811
    client = MagicMock()
    app.on_pick_from_calendar(MagicMock(), {"user": {"id": "U1"}, "trigger_id": "T"}, client)
    return client


def test_picker_shows_future_timed_events_and_asks_only_for_what_it_needs(app, google):  # noqa: F811
    connect()
    google.items = [event("Under way", -60), event("Review <!here>\nQ3", 3600), {"summary": "All day", "start": {}},
                    {"start": {"dateTime": "2027-01-16T10:00:00+05:30"}}]
    dump = view_of(open_picker(app).views_update)
    assert "Under way" not in dump and "All day" not in dump
    assert "Review &lt;!here&gt; Q3" in dump and "No title" in dump and f"<!date^{NOW + 3600}^" in dump
    url, _, access_token = google.requests[-1]
    query = parse_qs(urlsplit(url).query)
    assert query["fields"] == ["items(summary,start/dateTime)"] and access_token == "ACCESS"
    assert (query["timeMin"], query["timeMax"]) == ([gcal.rfc3339(NOW)], [gcal.rfc3339(NOW + 7 * 86400)])
    assert "ACCESS" not in url and "REFRESH" not in url


def test_only_the_picked_event_is_saved_and_only_after_save(app, google, caplog):  # noqa: F811
    connect()
    google.items = [event("Picked one", 86400), event("Private lunch", 2 * 86400)]
    before = database()
    with caplog.at_level(logging.INFO):
        picker = open_picker(app).views_update.call_args.kwargs["view"]
        choose = picker["blocks"][1]["accessory"]
        client = MagicMock()
        app.on_choose_event(MagicMock(), {"user": {"id": "U1"}, "view": {"id": "V1"}}, choose, client)
    assert database() == before and "Picked" not in caplog.text and "Private" not in caplog.text
    form = client.views_update.call_args.kwargs["view"]
    fields = {b["block_id"]: b["element"] for b in flat(form) if b["type"] == "input"}
    assert fields["title"]["initial_value"] == "Picked one"
    assert fields["when"]["initial_date_time"] == NOW + 86400
    kept = json.loads(form["private_metadata"])
    assert kept["id"] is None and kept["feeling"] == "none"  # a new moment; the feeling is still yours
    assert form["callback_id"] == "add_moment"  # so submitting it runs the usual checks


def test_a_full_picker_fits_slacks_limits(app, google):  # noqa: F811
    connect()
    google.items = [event("é" * 500, 60 + i) for i in range(gcal.MAX_EVENTS)]
    view = open_picker(app).views_update.call_args.kwargs["view"]
    assert len(view["blocks"]) <= 100
    assert all(len(b["accessory"]["value"]) <= 2000 for b in view["blocks"] if "accessory" in b)


def test_revoked_or_expired_access_disconnects_and_says_so(app, google):  # noqa: F811
    connect()
    google.fail[gcal.TOKEN_URL] = refusal(400, b'{"error": "invalid_grant"}')
    client = open_picker(app)
    assert "ended the connection" in view_of(client.views_update) and not gcal.connected("U1")
    assert "connect_calendar" in view_of(client.views_publish)


def test_a_lost_key_means_reconnecting(app, monkeypatch):  # noqa: F811
    connect()
    monkeypatch.setenv("GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
    assert "connect again" in view_of(open_picker(app).views_update) and not gcal.connected("U1")


@pytest.mark.parametrize("error", [refusal(503), refusal(400, b'{"error": "invalid_client"}'), URLError("down")])
def test_a_temporary_problem_keeps_the_connection(app, google, error):  # noqa: F811
    connect()
    google.fail[gcal.TOKEN_URL] = error
    assert "couldn't reach" in view_of(open_picker(app).views_update) and gcal.connected("U1")


# --- disconnecting ---

BODY = {"user": {"id": "U1"}, "trigger_id": "T"}
IN_SETTINGS = {**BODY, "view": {"id": "V1", "type": "modal"}}


def test_disconnect_revokes_and_deletes_but_keeps_moments(app, google):  # noqa: F811
    connect()
    connect("U2")
    client = MagicMock()
    client.chat_scheduleMessage.return_value = {"channel": "D1", "scheduled_message_id": "Q1"}
    moments.add(client, "U1", "Demo", "nervous", NOW + 86400)
    app.on_disconnect_calendar(MagicMock(), BODY, client)
    assert google.requests[-1] == (gcal.REVOKE_URL, {"token": "REFRESH"}, None)
    assert "is disconnected" in view_of(client.views_update)
    assert not gcal.connected("U1") and gcal.connected("U2") and len(moments.upcoming("U1")) == 1


@pytest.mark.parametrize("error, message", [
    (URLError("down"), "myaccount.google.com"), (refusal(503), "myaccount.google.com"),
    (refusal(400), "is disconnected"),  # already removed at Google
])
def test_the_token_goes_even_if_google_cannot_confirm(app, google, error, message):  # noqa: F811
    connect()
    google.fail[gcal.REVOKE_URL] = error
    client = MagicMock()
    app.on_disconnect_calendar(MagicMock(), BODY, client)
    assert message in view_of(client.views_update) and not gcal.connected("U1")


def test_delete_everything_revokes_too(app, google):  # noqa: F811
    connect()
    app.on_delete_everything(MagicMock(), IN_SETTINGS, MagicMock())
    assert google.urls().count(gcal.REVOKE_URL) == 1
    assert "U1" not in database()


def test_delete_everything_still_works_if_slack_cannot_update_the_modal(app, google):  # noqa: F811
    connect()
    client = MagicMock()
    client.views_update.side_effect = RuntimeError
    with pytest.raises(RuntimeError):
        app.on_delete_everything(MagicMock(), IN_SETTINGS, client)
    assert gcal.REVOKE_URL in google.urls() and "U1" not in database()


def test_delete_everything_drops_a_half_finished_connection(app, google):  # noqa: F811
    sign_in()
    client = MagicMock()
    app.on_delete_everything(MagicMock(), IN_SETTINGS, client)
    client.views_open.assert_not_called()
    assert not gcal.finish("U1") and google.requests == []


def test_delete_everything_says_if_google_could_not_confirm(app, google):  # noqa: F811
    connect()
    google.fail[gcal.REVOKE_URL] = URLError("down")
    client = MagicMock()
    app.on_delete_everything(MagicMock(), IN_SETTINGS, client)
    assert "myaccount.google.com" in view_of(client.views_update) and "U1" not in database()


def test_delete_everything_from_an_old_home_tab_still_works(app, google):  # noqa: F811
    connect()
    client = MagicMock()
    app.on_delete_everything(MagicMock(), {**BODY, "view": {"id": "V1", "type": "home"}}, client)
    client.views_update.assert_not_called()
    assert "U1" not in database()


# --- optional ---

def test_without_google_settings_home_is_unchanged(app, monkeypatch):  # noqa: F811
    monkeypatch.delenv("GOOGLE_CLIENT_ID")
    client = MagicMock()
    app.publish_home(client, "U1")
    assert client.views_publish.call_args.kwargs["view"] == home.home_view([], False)
    assert '_calendar"' not in view_of(client.views_publish)


def test_confirm_text_fits_slacks_300_characters():
    blocks = [*home.home_view([], False, calendar="connected")["blocks"],
              *home.settings_modal((None, None), (15, 60))["blocks"]]
    confirms = [b["confirm"] for block in blocks
                for b in [*block.get("elements", []), block.get("accessory", {})] if "confirm" in b]
    assert len(confirms) == 2 and all(len(c["text"]["text"]) <= 300 for c in confirms)
