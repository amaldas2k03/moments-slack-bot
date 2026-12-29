"""Handlers in app.py, run without connecting to Slack."""

import importlib
import json
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import home
import messages
import moments
from conftest import flat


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
    ("add", "Got something coming up?"), (" Minute ", "Take a minute"), ("tone", "How might this land?"), ("I want to die", "You're not alone"),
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


def filled(title="Demo", at=AT, before=None, after=None, editing=None, feeling="nervous", times=False, note=""):
    """An open moment form as Slack sends it back."""
    choice = lambda m: {"v": {"selected_option": {"value": str(m or "usual")}}}  # noqa: E731
    values = {"title": {"value": {"value": title}}, "when": {"moment:when": {"selected_date_time": at}},
              "note": {"value": {"value": note or None}}}
    if times:
        values.update(before=choice(before), after=choice(after))
    kept = {"id": editing, "feeling": feeling, "before": before, "after": after, "times": times}
    return {"id": "V1", "private_metadata": json.dumps(kept), "state": {"values": values}}


def submit(app, client, **form):
    ack = MagicMock()
    app.submit_moment(ack, {"user": {"id": "U1"}}, filled(**form), client)
    return ack.call_args.kwargs


def tap(app, form, action_id, value=None):
    """Tap something in the form and return the form Slack is asked to show."""
    client = MagicMock()
    app.on_moment_form(MagicMock(), {"user": {"id": "U1"}, "view": form}, {"action_id": action_id, "value": value}, client)
    return client.views_update.call_args.kwargs["view"]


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
    assert submit(app, client, title="Changed", at=AT + 3600, before=10, editing=old) == {}
    [moment] = moments.upcoming("U1")
    assert (moment["title"], moment["at"]) == ("Changed", AT + 3600)
    assert moments.get("U1", moment["id"])["before_minutes"] == 10


def test_an_edited_title_is_safety_checked(app, client):
    submit(app, client)
    old = moments.upcoming("U1")[0]["id"]
    assert submit(app, client, title="I want to die", editing=old)["view"]["title"]["text"] == "You're not alone"
    assert moments.upcoming("U1")[0]["title"] == "Demo"


def test_an_empty_title_gets_an_error(app, client):
    assert "title" in submit(app, client, title="  ")["errors"]


def test_a_tap_keeps_what_was_typed(app, client):
    dump = json.dumps(tap(app, filled(title="half typed"), "moment:feeling:ready", "ready"))
    assert '"initial_value": "half typed"' in dump and f'"initial_date_time": {AT}' in dump


def test_tapping_a_feeling_selects_it_and_tapping_again_clears_it(app, client):
    def chosen(view):
        return [e["value"] for b in flat(view) for e in b.get("elements", []) if e.get("style") == "primary"]
    assert chosen(tap(app, filled(feeling="none"), "moment:feeling:dreading", "dreading")) == ["dreading"]
    assert chosen(tap(app, filled(feeling="dreading"), "moment:feeling:dreading", "dreading")) == []


def test_everything_in_the_form_shares_one_left_edge(app, client):
    for view in (tap(app, filled(), "moment:times"), app.moment_view("U1")):
        assert {b["type"] for b in view["blocks"]} == {"layout", "divider"}
        assert all(len(b["rows"]) <= 5 for b in view["blocks"] if b["type"] == "layout")  # Slack's limit


def test_the_preview_shows_when_messages_are_sent(app, client):
    shown = json.dumps(tap(app, filled(before=10, after=120), "moment:when"))
    assert submit(app, client, before=10, after=120) == {}
    sent = [c.kwargs["post_at"] for c in client.chat_scheduleMessage.call_args_list]
    assert sent == [AT - 600, AT + 7200] and all(f"<!date^{post_at}^" in shown for post_at in sent)


LINES = {"before": "Stick those numbers on a post-it!", "after": "Did the numbers behave?"}


@pytest.fixture
def ai(app, monkeypatch):
    write = MagicMock(return_value=dict(LINES))
    monkeypatch.setattr(app.llm, "checkin_lines", write)
    return write


def sent_text(client):
    return [c.kwargs["text"] for c in client.chat_scheduleMessage.call_args_list]


def test_a_note_gets_check_ins_written_for_it(app, client, ai):
    submit(app, client, note="I'll blank on the numbers")
    ai.assert_called_once_with("Demo", "Nervous", "I'll blank on the numbers")
    assert sent_text(client) == list(LINES.values())


def test_without_a_note_nothing_goes_to_the_ai(app, client, ai):
    submit(app, client)
    ai.assert_not_called()
    assert sent_text(client) == [messages.BEFORE["nervous"], messages.AFTER["nervous"]]


def test_if_the_ai_fails_the_prewritten_ones_are_sent(app, client, ai):
    ai.return_value = {}
    submit(app, client, note="numbers")
    assert sent_text(client) == [messages.BEFORE["nervous"], messages.AFTER["nervous"]]


def test_a_risky_note_is_not_saved_or_sent_to_the_ai(app, client, ai):
    assert submit(app, client, note="I want to die")["view"]["title"]["text"] == "You're not alone"
    ai.assert_not_called()
    assert moments.upcoming("U1") == []


def test_editing_only_the_time_keeps_the_same_words(app, client, ai):
    submit(app, client, note="numbers")
    old = moments.upcoming("U1")[0]["id"]
    client.chat_scheduleMessage.reset_mock()
    submit(app, client, note="numbers", at=AT + 3600, editing=old)
    ai.assert_called_once()
    assert sent_text(client) == list(LINES.values())
    submit(app, client, note="something else", editing=moments.upcoming("U1")[0]["id"])
    assert ai.call_count == 2


def test_written_check_ins_survive_a_pause(app, client, ai):
    submit(app, client, note="numbers")
    moments.pause(client, "U1")
    client.chat_scheduleMessage.reset_mock()
    moments.resume(client, "U1")
    assert sent_text(client) == list(LINES.values())


def test_a_failed_save_after_the_form_closes_is_reported(app, client, ai):
    client.chat_scheduleMessage.side_effect = app.SlackApiError("no", {"error": "x"})
    submit(app, client, note="numbers")
    assert "couldn't save *Demo*" in client.chat_postMessage.call_args.kwargs["text"]
    assert moments.upcoming("U1") == []


def test_a_distressed_note_gets_a_support_button_and_no_banter(app, client, monkeypatch):
    ask = MagicMock()
    monkeypatch.setattr(app.llm, "ask_groq", ask)
    submit(app, client, note="I feel hopeless about this")
    ask.assert_not_called()
    assert all("find_support" in json.dumps(c.kwargs["blocks"]) for c in client.chat_scheduleMessage.call_args_list)


@pytest.mark.parametrize("reply, kept", [
    ({"before": "Go — now", "after": "Well?"}, {"before": "Go, now", "after": "Well?"}),
    ({"before": "", "after": "Well?"}, {}), ({"before": "x" * 300, "after": "Well?"}, {}), ({"before": "Go"}, {}),
    ({"before": "See https://x.y", "after": "Well?"}, {}), ({"before": "I want to die", "after": "Well?"}, {}),
])
def test_only_usable_ai_check_ins_are_kept(app, monkeypatch, reply, kept):
    monkeypatch.setattr(app.llm, "ask_groq", lambda *a, **k: reply)
    assert app.llm.checkin_lines("Demo", "Nervous", "numbers") == kept


def test_the_form_says_where_the_note_goes(app, client):
    [note] = [b for b in flat(app.moment_view("U1")) if b.get("block_id") == "note"]
    assert "Groq" in note["hint"]["text"] and note["optional"]


def test_the_preview_leaves_out_messages_that_wont_be_sent(app, client):
    now = AT - 5 * 86400
    soon = json.dumps(tap(app, filled(at=now + 300), "moment:when"))
    assert "To wish you luck" not in soon and "To ask how it went" in soon
    moments.pause(client, "U1")
    assert "Check-ins are paused" in json.dumps(tap(app, filled(), "moment:when"))


def test_change_times_shows_both_timings(app, client):
    blocks = {b.get("block_id") for b in flat(tap(app, filled(), "moment:times"))}
    assert {"before", "after"} <= blocks
    submit(app, client, before=10, after=30, times=True)
    moment = moments.get("U1", moments.upcoming("U1")[0]["id"])
    assert (moment["before_minutes"], moment["after_minutes"]) == (10, 30)


def test_the_form_opens_with_a_time_that_leaves_room_for_the_first_message(app, client):
    form = home.new_form((15, 60), AT)
    assert form["at"] % 1800 == 0 and AT < form["at"] - 15 * 60 <= AT + 1800 + 60


def test_editing_keeps_an_old_feeling_and_its_timings(app, client):
    submit(app, client, feeling="excited", before=10, after=30)
    moment = moments.get("U1", moments.upcoming("U1")[0]["id"])
    view = app.moment_view("U1", moment=moment)
    kept = json.loads(view["private_metadata"])
    assert (kept["feeling"], kept["before"], kept["after"]) == ("excited", 10, 30)


def test_the_form_fits_slacks_limits(app, client):
    view = tap(app, filled(), "moment:times")
    assert all(len(view[key]["text"]) <= 24 for key in ("title", "submit", "close"))
    ids = [b["block_id"] for b in flat(view) if "block_id" in b]
    assert len(ids) == len(set(ids))


def test_settings_form_saves_the_choices(app):
    choice = lambda value: {"value": {"selected_option": {"value": value}}}  # noqa: E731
    app.submit_settings(MagicMock(), {"user": {"id": "U1"}},
                        {"state": {"values": {"before": choice("10"), "after": choice("default")}}})
    assert moments.settings("U1") == (10, None)


def test_deleting_everything_updates_the_home_tab_and_says_so(app, client):
    submit(app, client)
    slack = MagicMock()
    app.on_delete_everything(MagicMock(), {"user": {"id": "U1"}, "view": {"id": "V1", "type": "modal"}}, slack)
    assert moments.upcoming("U1") == []
    slack.views_publish.assert_called_once()
    assert "is deleted" in json.dumps(slack.views_update.call_args.kwargs["view"])


# --- Check in on me, from a message ---

def check_in_on(app, message):
    client = MagicMock()
    app.on_check_in_message(MagicMock(), {"user": {"id": "U1"}, "trigger_id": "T", "message": message}, client)
    return client.views_open.call_args.kwargs["view"]


def form_title(view):
    [box] = [b for b in flat(view) if b.get("block_id") == "title"]
    return box["element"].get("initial_value")


@pytest.mark.parametrize("message, title", [
    ({"text": "Hey, can we talk tomorrow?"}, "Hey, can we talk tomorrow?"),
    ({"text": "<@U2> see <https://x.y/z|the deck> &amp;\n<#C1|general>  please <!here>"}, "see the deck & general please"),
    ({"text": ""}, None), ({}, None),  # only an image or a file
])
def test_a_message_becomes_the_name_of_a_moment(app, message, title):
    view = check_in_on(app, message)
    assert view["callback_id"] == "add_moment" and form_title(view) == title
    assert moments.upcoming("U1") == []  # nothing is saved until they save it


def test_a_long_message_is_cut_at_a_word(app):
    title = form_title(check_in_on(app, {"text": "We need to go over the numbers " * 10}))
    assert len(title) <= 80 and title.endswith("...") and "numbe..." not in title
    assert len(form_title(check_in_on(app, {"text": "<https://x.y/" + "z" * 200 + ">"}))) == 80


def test_a_risky_message_offers_support_instead_of_the_form(app):
    assert check_in_on(app, {"text": "I want to die"})["title"]["text"] == "Someone may need help"


def test_every_shortcut_in_the_manifest_has_a_handler_and_fits_slacks_limits():
    root = Path(__file__).parent.parent
    manifest, code = root.joinpath("manifest.yaml").read_text(), root.joinpath("app.py").read_text()
    names = re.findall(r"- name: ([^#\n]+?)\s*(?:#.*)?$", manifest, re.M)
    ids = re.findall(r"callback_id: (\w+)", manifest)
    assert names == ["Talk this through", "Check in on me"] and len(ids) == 2 and all(len(name) <= 24 for name in names)
    assert all(f'@app.shortcut("{callback_id}")' in code for callback_id in ids)
    assert len(re.search(r"^  description: (.+)$", manifest, re.M).group(1)) <= 140


# --- How might this land? ---

def reading(ok=False, support=False):
    return {"reading": "Sounds sharp.", "draft": "Could you take a look?", "ok": ok, "support": support}


def check_draft(app, monkeypatch, draft, status="ok", ok=False):
    """Type draft into the box of an open form and press the button."""
    ai = MagicMock(return_value=(status, reading(ok) if status == "ok" else None))
    monkeypatch.setattr(app.llm, "talk_through", ai)
    view = home.draft_modal()
    ack, client = MagicMock(), MagicMock()
    app.submit_check_draft(ack, {"id": "V1", "title": view["title"],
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


# --- Take a minute ---

def test_the_steps_open_first_and_the_gif_follows(app, monkeypatch):
    monkeypatch.setenv("RAILWAY_PUBLIC_DOMAIN", "dost.example")
    client = MagicMock()
    app.open_minute(MagicMock(), {"trigger_id": "T"}, client)
    first, then = client.views_open.call_args.kwargs["view"], client.views_update.call_args.kwargs["view"]
    assert "in for 4 seconds, then out for 6" in json.dumps(first) and "breathe.gif" not in json.dumps(first)
    assert [b["image_url"] for b in then["blocks"] if b["type"] == "image"] == ["https://dost.example/breathe.gif"]


def test_without_a_public_address_or_if_slack_cannot_load_it_the_steps_stay(app, monkeypatch):
    client = MagicMock()
    app.open_minute(MagicMock(), {"trigger_id": "T"}, client)
    client.views_update.assert_not_called()
    monkeypatch.setenv("RAILWAY_PUBLIC_DOMAIN", "dost.example")
    client.views_update.side_effect = app.SlackApiError("no", {"error": "invalid_arguments"})
    app.open_minute(MagicMock(), {"trigger_id": "T"}, client)  # doesn't raise


def test_look_around_replaces_breathing(app, monkeypatch):
    monkeypatch.setenv("RAILWAY_PUBLIC_DOMAIN", "dost.example")
    client = MagicMock()
    app.on_minute_choice(MagicMock(), {"view": {"id": "V1"}}, {"action_id": "minute:around"}, client)
    dump = json.dumps(client.views_update.call_args.kwargs["view"])
    client.views_update.assert_called_once()
    assert "5 things you can see" in dump and "Find support" in dump and "breathe.gif" not in dump


# --- Talk this through ---

FOUND = {"time": "Seen this, will come back to it.", "boundary": "Happy to help tomorrow."}


@pytest.fixture
def talk():
    return home.talk_modal("ok", {"reading": "They want an update.", "draft": "On it!", "support": False}, "Any update?")


def tap_option(app, monkeypatch, view, action, found=None, typed=None, checked=None):
    """Tap a button in the open modal. typed: what is in the text box."""
    others, check = MagicMock(return_value=found), MagicMock(return_value=checked)
    monkeypatch.setattr(app.llm, "other_replies", others)
    monkeypatch.setattr(app.llm, "talk_through", check)
    [pressed] = [e for b in flat(view) if b["type"] == "actions" for e in b["elements"] if e["action_id"] == action]
    body = {"view": {**view, "id": "V1", "state": {"values": {"own": {"value": {"value": typed}}}}}}
    client = MagicMock()
    (app.on_check_own if action == "check_own" else app.on_reply_style)(MagicMock(), body, pressed, client)
    return client.views_update.call_args.kwargs["view"], (check if action == "check_own" else others)


def shown(view):
    return [r["elements"][0]["text"] for b in flat(view) if b["type"] == "rich_text"
            for r in b["elements"] if r["type"] == "rich_text_quote"]


def test_the_message_comes_first_then_the_options_then_the_reply(talk):
    dump = json.dumps(talk["blocks"])
    order = ["They want an update.", "How do you want to respond?", "Set a boundary", "Write my own", "On it!"]
    assert [dump.index(t) for t in order] == sorted(dump.index(t) for t in order)
    assert "submit" not in talk and "Check how it sounds" not in dump
    assert not [b for b in flat(talk) if b["type"] == "input"]


def test_other_styles_are_written_on_the_first_tap_only(app, monkeypatch, talk):
    first, ai = tap_option(app, monkeypatch, talk, "reply_style:time", FOUND)
    ai.assert_called_once_with("Any update?")
    assert shown(first) == [FOUND["time"]]
    second, ai = tap_option(app, monkeypatch, first, "reply_style:boundary")
    ai.assert_not_called()
    assert shown(second) == [FOUND["boundary"]]
    third, _ = tap_option(app, monkeypatch, second, "reply_style:calm")
    assert shown(third) == ["On it!"]


@pytest.mark.parametrize("found, note", [(None, "try again"), ({}, "doesn't really fit"),
                                         ({"boundary": "No."}, "doesn't really fit")])
def test_a_style_that_fails_or_does_not_fit_leaves_the_first_reply(app, monkeypatch, talk, found, note):
    after, _ = tap_option(app, monkeypatch, talk, "reply_style:time", found)
    assert shown(after) == ["On it!"] and note in json.dumps(after["blocks"])


def test_writing_your_own_swaps_the_reply_for_a_box(app, monkeypatch, talk):
    own, ai = tap_option(app, monkeypatch, talk, "reply_style:own")
    ai.assert_not_called()
    assert shown(own) == [] and own["submit"]["text"] == "Done" and "They want an update." in json.dumps(own)
    away, _ = tap_option(app, monkeypatch, own, "reply_style:calm", typed="Fine.")
    back, _ = tap_option(app, monkeypatch, away, "reply_style:own")
    [box] = [b for b in flat(back) if b["type"] == "input"]
    assert box["element"]["initial_value"] == "Fine."  # still there after looking at another option


@pytest.mark.parametrize("checked, expected", [
    (("ok", {"ok": False, "reading": "Sounds sharp.", "draft": "Could you look?", "support": False}), "Could you look?"),
    (("ok", {"ok": True, "reading": "Good.", "draft": "Same.", "support": False}), "This sounds good"),
    (("error", None), "couldn't check that"), (("empty", None), "Write something first"),
    (("ok", {"ok": True, "reading": "", "draft": "", "support": True}), "find_support"),
])
def test_checking_your_own_reply_keeps_everything_on_screen(app, monkeypatch, talk, checked, expected):
    own, _ = tap_option(app, monkeypatch, talk, "reply_style:own")
    after, ai = tap_option(app, monkeypatch, own, "check_own", typed="Fine.", checked=checked)
    ai.assert_called_once_with("Fine.", app.llm.DRAFT_PROMPT)
    dump = json.dumps(after)
    assert expected in dump and "They want an update." in dump and "Fine." in dump


def test_a_risky_reply_of_your_own_never_reaches_the_ai(app, monkeypatch, talk):
    own, _ = tap_option(app, monkeypatch, talk, "reply_style:own")
    after, ai = tap_option(app, monkeypatch, own, "check_own", typed="I want to die")
    ai.assert_not_called()
    assert after["title"]["text"] == "You're not alone"


def test_long_text_never_breaks_slacks_limits(app, monkeypatch):
    view = home.talk_modal("ok", {"reading": "r" * 3000, "draft": "d" * 3000, "support": False}, "m" * 4000)
    view, _ = tap_option(app, monkeypatch, view, "reply_style:time", {"time": "t" * 3000, "boundary": "b" * 3000})
    own, _ = tap_option(app, monkeypatch, view, "reply_style:own")
    after, _ = tap_option(app, monkeypatch, own, "check_own", typed="x" * 3000, checked=("error", None))
    for v in (view, own, after):
        assert len(v["private_metadata"]) <= 3000
        assert all(len(b["rows"]) <= 5 for b in v["blocks"] if b["type"] == "layout")


def test_a_failed_check_keeps_the_message_in_the_box(app, monkeypatch):
    _, view, _ = check_draft(app, monkeypatch, "my words", status="error")
    assert view["blocks"][-1]["element"]["initial_value"] == "my words"


@pytest.mark.parametrize("draft", ["I want to die", "   "])
def test_risky_or_empty_drafts_never_reach_the_ai(app, monkeypatch, draft):
    ack, view, ai = check_draft(app, monkeypatch, draft)
    ai.assert_not_called()
    assert view is None
    assert "xK3" in ack.get("errors", {}) or ack["view"]["title"]["text"] == "You're not alone"
