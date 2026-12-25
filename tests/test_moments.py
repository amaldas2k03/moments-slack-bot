from unittest.mock import MagicMock

import pytest
from slack_sdk.errors import SlackApiError

import db
import moments

NOW = 1_800_000_000
HOUR = 3600


@pytest.fixture
def client():
    c = MagicMock()
    ids = iter(range(100))
    c.chat_scheduleMessage.side_effect = lambda **kw: {"channel": "D1", "scheduled_message_id": f"Q{next(ids)}"}
    return c


def checkins():
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM checkins ORDER BY post_at")]


# --- validation ---

def test_rejects_past_time():
    assert "already passed" in moments.validate("U1", NOW - 1, now=NOW)


def test_rejects_too_far_ahead():
    assert "too far" in moments.validate("U1", NOW + moments.MAX_AHEAD, now=NOW)


def test_rejects_moment_within_24_hours_of_another(client):
    moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    assert "24 hours" in moments.validate("U1", NOW + 20 * HOUR, now=NOW)
    assert moments.validate("U1", NOW + 26 * HOUR, now=NOW) is None  # exactly 24h apart is fine
    assert moments.validate("U2", NOW + 20 * HOUR, now=NOW) is None  # other users don't clash


def test_24_hour_rule_ignores_finished_moments(client):
    moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    after_due = NOW + 3 * HOUR
    assert moments.validate("U1", NOW + 5 * HOUR, now=after_due - 1)  # check-in still to come
    assert moments.validate("U1", NOW + 5 * HOUR, now=after_due) is None


def test_24_hour_rule_ignores_stopped_moments(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.answer(client, "U1", f"{moment_id}:before", "thanks")
    assert moments.validate("U1", NOW + 5 * HOUR, now=NOW)  # only "stop" frees the slot
    other = moments.add(client, "U2", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.answer(client, "U2", f"{other}:before", "stop")
    assert moments.validate("U2", NOW + 5 * HOUR, now=NOW) is None


# --- scheduling ---

def test_schedules_before_and_after_and_stores_ids(client):
    at = NOW + 2 * HOUR
    moments.add(client, "U1", "Demo", "nervous", at, now=NOW)
    rows = checkins()
    assert [(r["kind"], r["post_at"]) for r in rows] == [("before", at - 30 * 60), ("after", at + 60 * 60)]
    assert all(r["channel"] == "D1" and r["scheduled_message_id"] and r["status"] == "scheduled" for r in rows)
    assert client.chat_scheduleMessage.call_args.kwargs["channel"] == "U1"


def test_skips_before_when_already_passed(client):
    moments.add(client, "U1", "Demo", "nervous", NOW + 10 * 60, now=NOW)
    assert [r["kind"] for r in checkins()] == ["after"]


def test_offsets_come_from_env(client, monkeypatch):
    monkeypatch.setenv("BEFORE_MINUTES", "1")
    monkeypatch.setenv("AFTER_MINUTES", "2")
    at = NOW + 10 * 60
    moments.add(client, "U1", "Demo", "excited", at, now=NOW)
    assert [r["post_at"] for r in checkins()] == [at - 60, at + 120]


def test_slack_failure_rolls_back(client):
    client.chat_scheduleMessage.side_effect = [
        {"channel": "D1", "scheduled_message_id": "Q1"},
        SlackApiError("boom", {"ok": False, "error": "restricted_too_many"}),
    ]
    with pytest.raises(SlackApiError):
        moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    client.chat_deleteScheduledMessage.assert_called_once_with(channel="D1", scheduled_message_id="Q1")
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM moments").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM checkins").fetchone()[0] == 0


def test_checkin_text_escapes_title():
    import messages
    out = messages.checkin_text("before", "nervous", "<!channel> & co", NOW)
    assert "&lt;!channel&gt; &amp; co" in out


# --- cancelling ---

def test_cancel_pending(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.cancel_pending(client, moment_id)
    assert client.chat_deleteScheduledMessage.call_count == 2
    assert {r["status"] for r in checkins()} == {"cancelled"}


def test_cancel_keeps_status_when_slack_says_already_sent(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    client.chat_deleteScheduledMessage.side_effect = SlackApiError("sent", {"ok": False, "error": "invalid_scheduled_message_id"})
    moments.cancel_pending(client, moment_id)
    assert {r["status"] for r in checkins()} == {"scheduled"}
