"""Handlers in app.py, run without connecting to Slack."""

import importlib
import json
import sys
from unittest.mock import MagicMock

import pytest

import home
import messages
import moments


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
    app.on_dost(ack, {"text": typed, "trigger_id": "T"}, client, MagicMock(user_id="U1"))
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


# --- add, edit and settings forms ---

AT = 1_900_000_000


def submit(app, client, title="Demo", at=AT, before="usual", editing="", title_block="title"):
    choice = lambda value: {"value": {"selected_option": {"value": value}}}  # noqa: E731
    values = {title_block: {"value": {"value": title}}, "when": {"value": {"selected_date_time": at}},
              "feeling": choice("nervous"), "before": choice(before)}
    ack = MagicMock()
    app.submit_moment(ack, {"user": {"id": "U1"}}, {"private_metadata": editing, "state": {"values": values}}, client)
    return ack.call_args.kwargs


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("time.time", lambda: AT - 5 * 86400)
    c = MagicMock()
    ids = iter(range(100))
    c.chat_scheduleMessage.side_effect = lambda **kw: {"channel": "D1", "scheduled_message_id": f"Q{next(ids)}"}
    return c


def test_editing_from_the_form_replaces_the_moment(app, client):
    assert submit(app, client) == {}
    old = moments.upcoming("U1")[0]["id"]
    # An hour later would clash with the 24-hour rule if the moment being edited counted.
    assert submit(app, client, title="Changed", at=AT + 3600, before="10", editing=str(old)) == {}
    [moment] = moments.upcoming("U1")
    assert (moment["title"], moment["at"]) == ("Changed", AT + 3600)
    assert moments.get("U1", moment["id"])["before_minutes"] == 10


def test_an_edited_title_is_safety_checked(app, client):
    submit(app, client)
    old = moments.upcoming("U1")[0]["id"]
    assert submit(app, client, title="I want to die", editing=str(old))["view"]["title"]["text"] == "You're not alone"
    assert moments.upcoming("U1")[0]["title"] == "Demo"


def test_errors_point_at_the_title_block_even_after_a_quick_pick(app, client):
    assert "title:Interview" in submit(app, client, title="  ", title_block="title:Interview")["errors"]


def test_quick_pick_fills_the_title_and_keeps_the_rest(app):
    view = home.add_moment_modal(30, 60)
    for i, block in enumerate(view["blocks"]):
        block.setdefault("block_id", str(i))  # Slack adds these
    client = MagicMock()
    app.on_pick_template(MagicMock(), {"view": {**view, "id": "V1", "hash": "x"}},
                         {"selected_option": {"value": "Interview"}}, client)
    new = client.views_update.call_args.kwargs["view"]
    assert "id" not in new and len(new["blocks"]) == len(view["blocks"])
    assert new["blocks"][1]["element"]["initial_value"] == "Interview"
    assert new["blocks"][1]["block_id"] != "title"  # or Slack would keep showing the old text
    assert new["blocks"][2:] == view["blocks"][2:]


def test_settings_form_saves_the_choices(app):
    choice = lambda value: {"value": {"selected_option": {"value": value}}}  # noqa: E731
    app.submit_settings(MagicMock(), {"user": {"id": "U1"}},
                        {"state": {"values": {"before": choice("10"), "after": choice("default")}}})
    assert moments.settings("U1") == (10, None)


# --- How might this land? ---

def check_draft(app, monkeypatch, draft, box="draft"):
    ai = MagicMock(return_value=("ok", {"reading": "Sounds sharp.", "draft": "Could you take a look?"}))
    monkeypatch.setattr(app.llm, "talk_through", ai)
    ack, client = MagicMock(), MagicMock()
    app.submit_check_draft(ack, {"id": "V1", "state": {"values": {box: {"value": {"value": draft}}}}}, client)
    return ack.call_args.kwargs, client, ai


def test_draft_gets_a_reading_and_a_kinder_version(app, monkeypatch):
    ack, client, ai = check_draft(app, monkeypatch, "Why is this late AGAIN")
    assert ack["response_action"] == "update"
    ai.assert_called_once_with("Why is this late AGAIN", app.llm.DRAFT_PROMPT)
    dump = json.dumps(client.views_update.call_args.kwargs["view"])
    assert "soften it a little" in dump and "Could you take a look?" in dump
    assert "Why is this late AGAIN" in dump  # their own words stay visible next to the suggestion


def test_suggested_reply_can_be_edited_and_checked(app, monkeypatch):
    view = home.talk_modal("ok", {"reading": "They want an update.", "draft": "On it!"})
    [box] = [b for b in view["blocks"] if b["type"] == "input"]
    assert view["callback_id"] == "check_draft" and box["element"]["initial_value"] == "On it!"
    assert "block_id" not in box  # a fixed id would make Slack show the old text after a check
    assert len(view["submit"]["text"]) <= 24  # Slack's limit
    ack, client, ai = check_draft(app, monkeypatch, "On it, sorry!", box="xK3")
    ai.assert_called_once_with("On it, sorry!", app.llm.DRAFT_PROMPT)
    ack, client, ai = check_draft(app, monkeypatch, " ", box="xK3")
    assert "xK3" in ack["errors"]


@pytest.mark.parametrize("draft", ["I want to die", "   "])
def test_risky_or_empty_drafts_never_reach_the_ai(app, monkeypatch, draft):
    ack, client, ai = check_draft(app, monkeypatch, draft)
    ai.assert_not_called()
    client.views_update.assert_not_called()
    assert "errors" in ack or ack["view"]["title"]["text"] == "You're not alone"
