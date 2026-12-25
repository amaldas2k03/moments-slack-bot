"""Handlers in app.py, run without connecting to Slack."""

import importlib
import json
import sys
from unittest.mock import MagicMock

import pytest

import messages


class FakeApp:
    """Stands in for slack_bolt.App: its decorators hand the function back unchanged."""

    def __init__(self, **kwargs):
        self.client = MagicMock()

    def __getattr__(self, name):
        return lambda *args: lambda func: func


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "test")
    monkeypatch.setattr("slack_bolt.App", FakeApp)
    monkeypatch.setattr("dotenv.load_dotenv", lambda: None)
    sys.modules.pop("app", None)
    yield importlib.import_module("app")
    sys.modules.pop("app", None)


def run_dost(app, typed):
    ack, client = MagicMock(), MagicMock()
    app.on_dost(ack, {"text": typed, "trigger_id": "T"}, client)
    ack.assert_called_once()
    opened = client.views_open.call_args
    return ack.call_args.kwargs, opened and opened.kwargs["view"]["title"]["text"]


@pytest.mark.parametrize("typed, title", [
    ("add", "Add a moment"), (" Minute ", "Take a minute"), ("I want to die", "You're not alone"),
])
def test_dost_command_opens_the_right_modal(app, typed, title):
    assert run_dost(app, typed) == ({}, title)


@pytest.mark.parametrize("typed", ["", "help", "something else"])
def test_dost_command_falls_back_to_private_help(app, typed):
    assert run_dost(app, typed) == ({"response_type": "ephemeral", "text": messages.HELP}, None)


def test_only_the_messages_tab_sends_a_welcome(app):
    client = MagicMock()
    app.on_home_opened(client, {"user": "U1", "tab": "home"})
    client.chat_postMessage.assert_not_called()
    app.on_home_opened(client, {"user": "U1", "tab": "messages"})
    client.chat_postMessage.assert_called_once()


@pytest.mark.parametrize("choice, expected", [
    ("went_well", "open_add_moment"), ("rough", "find_support"), ("okay", None), ("stop", None),
])
def test_follow_up_button_depends_on_the_answer(app, choice, expected):
    respond = MagicMock()
    app.on_checkin_button(MagicMock(), {"user": {"id": "U1"}},
                          {"action_id": f"checkin:{choice}", "value": "1:after"}, respond, MagicMock())
    buttons = [b["action_id"] for block in respond.call_args.kwargs["blocks"] for b in block.get("elements", [])]
    assert buttons == ([expected] if expected else [])


def test_find_support_stacks_on_an_open_modal(app):
    client = MagicMock()
    app.on_find_support(MagicMock(), {"trigger_id": "T", "view": {"type": "modal"}}, client)
    client.views_push.assert_called_once()
    app.on_find_support(MagicMock(), {"trigger_id": "T", "view": {"type": "home"}}, client)
    client.views_open.assert_called_once()


def test_tell_a_colleague_shows_a_link_and_posts_nothing(app):
    client = MagicMock()
    app.on_tell_colleague(MagicMock(), {"trigger_id": "T", "team": {"id": "T1"}, "api_app_id": "A1"}, client)
    assert "slack://app?team=T1&amp;id=A1&amp;tab=home" in json.dumps(client.views_open.call_args.kwargs["view"])
    client.chat_postMessage.assert_not_called()
