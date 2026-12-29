"""The few public pages Dost needs: the breathing GIF, which Slack loads from a web address, and Google's callback."""

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import gcal

GIF_PATH = "/breathe.gif"
GIF = Path(__file__).parent.joinpath("assets", "breathe.gif").read_bytes()


def gif_url():
    """Where Slack can load the GIF, or None. Railway sets this name once the service has a public domain."""
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    return f"https://{domain}{GIF_PATH}" if domain else None


class Pages(BaseHTTPRequestHandler):
    timeout = 10
    server_version, sys_version = "Dost", ""

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == GIF_PATH:
            return self.reply(200, "image/gif", GIF, "public, max-age=86400")
        if url.path == gcal.CALLBACK_PATH and gcal.enabled():
            return self.reply(200, "text/plain; charset=utf-8", gcal.on_callback(url.query).encode())
        self.reply(404, "text/plain; charset=utf-8", b"Not found")

    def reply(self, status, kind, body, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # the default log line includes the URL, which can hold Google's one-time code


def start():
    """Railway sets PORT; without it, only this computer can connect."""
    port = os.environ.get("PORT")
    server = ThreadingHTTPServer(("0.0.0.0" if port else "127.0.0.1", int(port or 8080)), Pages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
