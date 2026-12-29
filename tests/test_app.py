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
    ("went_well", "open_add_moment"), ("rough", None), ("okay", None), ("stop", None),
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

def reading(ok=False, support=False):
    return {"reading": "Sounds sharp.", "draft": "Could you take a look?", "ok": ok, "support": support}


def check_draft(app, monkeypatch, draft, status="ok", ok=False, opened=None):
    """Type draft into the box of an open form and press the button."""
    ai = MagicMock(return_value=(status, reading(ok) if status == "ok" else None))
    monkeypatch.setattr(app.llm, "talk_through", ai)
    view = opened or home.draft_modal()
    blocks = [{"block_id": f"auto{i}", **b} for i, b in enumerate(view["blocks"])]  # Slack adds these
    ack, client = MagicMock(), MagicMock()
    app.submit_check_draft(ack, {"id": "V1", "title": view["title"], "blocks": blocks,
                                 "state": {"values": {"xK3": {"value": {"value": draft}}}}}, client)
    updated = client.views_update.call_args
    return ack.call_args.kwargs, updated and updated.kwargs["view"], ai


def test_a_message_that_might_land_badly_can_be_changed_and_checked_again(app, monkeypatch):
    ack, view, ai = check_draft(app, monkeypatch, "Why is this late AGAIN")
    assert ack["response_action"] == "update"
    ai.assert_called_once_with("Why is this late AGAIN", app.llm.DRAFT_PROMPT)
    dump = json.dumps(view)
    assert "Sounds sharp." in dump and "Could you take a look?" in dump and "sounds good" not in dump
    [box] = [b for b in view["blocks"] if b["type"] == "input"]
    assert box["element"]["initial_value"] == "Why is this late AGAIN"
    assert "block_id" not in box  # a fixed id could make Slack restore older text
    assert len(view["submit"]["text"]) <= 24  # Slack's limit


def test_a_good_message_is_shown_ready_to_copy(app, monkeypatch):
    _, view, _ = check_draft(app, monkeypatch, "On it, thanks!", ok=True)
    dump = json.dumps(view)
    assert "This sounds good" in dump and "On it, thanks!" in dump and "Could you take a look?" not in dump
    assert "submit" not in view


def test_dosts_take_stays_on_screen_through_repeated_checks(app, monkeypatch):
    talk = home.talk_modal("ok", {"reading": "They want an update.", "draft": "On it!", "support": False})
    [box] = [b for b in talk["blocks"] if b["type"] == "input"]
    assert "initial_value" not in box["element"]  # the suggestion is only for reference
    ack, first, _ = check_draft(app, monkeypatch, "Fine.", opened=talk)
    _, second, _ = check_draft(app, monkeypatch, "Okay, on it.", opened=first)
    for view in (ack["view"], first, second):
        assert json.dumps(view).count("They want an update.") == 1 and view["title"]["text"] == "Talk this through"
    assert "Fine." not in json.dumps(second)


# --- reply styles ---

FOUND = {"time": "Seen this, will come back to it.", "boundary": "Happy to help tomorrow."}


def click(app, monkeypatch, view, action, found=None):
    """Click a style button in an open modal and return the updated modal."""
    ai = MagicMock(return_value=found)
    monkeypatch.setattr(app.llm, "other_replies", ai)
    view = {**view, "id": "V1", "hash": "x",
            "blocks": [{"block_id": f"auto{i}", **b} for i, b in enumerate(view["blocks"])]}
    [pressed] = [e for b in view["blocks"] if b["type"] == "actions" for e in b["elements"] if e["action_id"] == action]
    client = MagicMock()
    handler = app.on_reply_style if action.startswith("reply_style") else app.on_more_styles
    handler(MagicMock(), {"view": view}, pressed, client)
    return client.views_update.call_args.kwargs["view"], view, ai


@pytest.fixture
def talk():
    return home.talk_modal("ok", {"reading": "They want an update.", "draft": "On it!", "support": False}, "Any update?")


def shown(view):
    [reply] = [b for b in view["blocks"] if b.get("block_id") in ("reply:calm", "reply:time", "reply:boundary")]
    return reply["elements"][0]["elements"][0]["text"]


def test_other_styles_load_on_the_first_click_only(app, monkeypatch, talk):
    first, _, ai = click(app, monkeypatch, talk, "more_styles:time", FOUND)
    ai.assert_called_once_with("Any update?")
    assert shown(first) == FOUND["time"]
    second, _, ai = click(app, monkeypatch, first, "reply_style:boundary")
    ai.assert_not_called()
    assert shown(second) == FOUND["boundary"]
    third, _, _ = click(app, monkeypatch, second, "reply_style:calm")
    assert shown(third) == "On it!"


def test_switching_style_keeps_everything_else(app, monkeypatch, talk):
    after, before, _ = click(app, monkeypatch, talk, "more_styles:time", FOUND)

    def rest(view):
        return [b for b in view["blocks"] if not b["block_id"].startswith("reply:")]
    assert rest(after) == rest(before)  # same ids, so Slack keeps what was typed in the box
    assert "hash" not in after and after["callback_id"] == "check_draft"


@pytest.mark.parametrize("found, note, can_retry", [
    (None, "try again", True), ({}, "doesn't really fit", False), ({"boundary": "No."}, "doesn't really fit", False),
])
def test_a_style_that_fails_or_does_not_fit_leaves_the_first_reply(app, monkeypatch, talk, found, note, can_retry):
    after, _, _ = click(app, monkeypatch, talk, "more_styles:time", found)
    assert shown(after) == "On it!" and note in json.dumps(after)
    assert ("more_styles:time" in json.dumps(after)) == can_retry


def test_a_failed_check_keeps_the_message_in_the_box(app, monkeypatch):
    _, view, _ = check_draft(app, monkeypatch, "my words", status="error")
    assert view["blocks"][-1]["element"]["initial_value"] == "my words"


@pytest.mark.parametrize("draft", ["I want to die", "   "])
def test_risky_or_empty_drafts_never_reach_the_ai(app, monkeypatch, draft):
    ack, view, ai = check_draft(app, monkeypatch, draft)
    ai.assert_not_called()
    assert view is None
    assert "xK3" in ack.get("errors", {}) or ack["view"]["title"]["text"] == "You're not alone"
