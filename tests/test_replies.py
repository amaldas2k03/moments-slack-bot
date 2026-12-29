from unittest.mock import MagicMock

import pytest

import db
import messages
import moments

NOW = 1_800_000_000
HOUR = 3600
DAY = 24 * HOUR


@pytest.fixture
def client():
    c = MagicMock()
    ids = iter(range(100))
    c.chat_scheduleMessage.side_effect = lambda **kw: {"channel": "D1", "scheduled_message_id": f"Q{next(ids)}"}
    return c


def statuses(moment_id):
    with db.connect() as conn:
        return dict(conn.execute("SELECT kind, status FROM checkins WHERE moment_id = ?", (moment_id,)).fetchall())


def events():
    with db.connect() as conn:
        return [r["name"] for r in conn.execute("SELECT name FROM events ORDER BY id")]


def test_buttons_are_attached_to_scheduled_messages(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    blocks = client.chat_scheduleMessage.call_args_list[0].kwargs["blocks"]
    buttons = blocks[1]["elements"]
    assert [b["action_id"] for b in buttons] == ["breathe", "checkin:thanks", "checkin:stop"]
    assert buttons[1]["value"] == f"{moment_id}:before"


@pytest.mark.parametrize("kind, feeling, offered", [
    ("before", "nervous", True), ("before", "dreading", True), ("before", "excited", False),
    ("before", "unsure", False), ("after", "nervous", False),
])
def test_breathe_first_is_only_offered_before_hard_moments(kind, feeling, offered):
    buttons = messages.checkin_blocks(1, kind, feeling, "text")[1]["elements"]
    assert ("breathe" in [b["action_id"] for b in buttons]) == offered


def test_answer_is_recorded_once_and_reply_varies_by_feeling(client):
    moment_id = moments.add(client, "U1", "Demo", "dreading", NOW + 2 * HOUR, now=NOW)
    reply = moments.answer(client, "U1", f"{moment_id}:after", "okay")
    assert messages.REPLIES["okay"]["dreading"] in reply
    moments.answer(client, "U1", f"{moment_id}:after", "went_well")  # second tap is ignored
    with db.connect() as conn:
        assert conn.execute("SELECT answer FROM checkins WHERE kind = 'after'").fetchone()[0] == "okay"
    assert events() == ["moment_added", "answered_okay"]


def test_an_answered_checkin_shrinks_to_the_title_and_a_reply(client):
    moment_id = moments.add(client, "U1", "Q&A", "nervous", NOW + 2 * HOUR, now=NOW)
    assert moments.answer(client, "U1", f"{moment_id}:after", "went_well") == (
        "*Q&amp;A*: went well\n" + messages.REPLIES["went_well"]["nervous"])
    # "Not now" is gone, but messages sent before that still carry the button.
    assert messages.REPLIES["not_now"]["nervous"] in moments.answer(client, "U1", f"{moment_id}:before", "not_now")


def test_every_feeling_has_its_own_check_ins():
    for kind in ("before", "after"):
        lines = [messages.checkin_text(kind, feeling) for feeling in (*messages.FEELINGS, messages.NO_FEELING)]
        assert all(lines) and "\u2014" not in "".join(lines)


def test_stop_on_before_cancels_the_after_message(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.answer(client, "U1", f"{moment_id}:before", "stop")
    assert statuses(moment_id) == {"before": "answered", "after": "cancelled"}
    client.chat_deleteScheduledMessage.assert_called_once()


def test_other_users_cannot_answer(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    assert "removed" in moments.answer(client, "U2", f"{moment_id}:before", "stop")
    assert statuses(moment_id) == {"before": "scheduled", "after": "scheduled"}


# --- auto-pause ---

def add_past_moments(client, user_id, count, answered=()):
    """Moments whose 'after' check-ins were delivered more than 24h ago. answered: indexes to mark tapped."""
    for i in range(count):
        moment_id = moments.add(client, user_id, f"M{i}", "unsure", NOW + (i + 1) * 2 * DAY, now=NOW)
        if i in answered:
            moments.answer(client, user_id, f"{moment_id}:after", "okay")
    return NOW + (count + 2) * 2 * DAY  # a "now" well after all of them


def is_paused(user_id):
    with db.connect() as conn:
        row = conn.execute("SELECT paused FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return bool(row and row[0])


def test_auto_pause_after_two_ignored_checkins(client):
    later = add_past_moments(client, "U1", 2)
    moments.add(client, "U1", "Future", "nervous", later + 2 * DAY, now=NOW)
    moments.auto_pause(client, now=later)
    assert is_paused("U1")
    assert "auto_paused" in events()
    client.chat_postMessage.assert_called_once_with(channel="U1", text=messages.AUTO_PAUSED)
    with db.connect() as conn:
        future = conn.execute("SELECT status FROM checkins c JOIN moments m ON m.id = c.moment_id"
                              " WHERE m.title = 'Future'").fetchall()
    assert {r[0] for r in future} == {"paused"}


def test_no_auto_pause_if_one_of_last_two_was_answered(client):
    later = add_past_moments(client, "U1", 2, answered={1})
    moments.auto_pause(client, now=later)
    assert not is_paused("U1")


def test_no_auto_pause_before_24_hours_pass(client):
    add_past_moments(client, "U1", 2)
    last_after = NOW + 4 * DAY + HOUR  # the second moment's 'after' check-in
    moments.auto_pause(client, now=last_after + DAY - 1)
    assert not is_paused("U1")


def test_no_auto_pause_from_checkins_before_a_resume(client):
    later = add_past_moments(client, "U1", 2)
    with db.connect() as conn:
        conn.execute("INSERT INTO users (user_id, paused, resumed_at) VALUES ('U1', 0, ?)", (later - 1,))
    moments.auto_pause(client, now=later)
    assert not is_paused("U1")
