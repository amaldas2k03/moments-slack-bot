import json
from unittest.mock import MagicMock

import pytest

import db
import home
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


def count(table, user_id=None):
    with db.connect() as conn:
        if table == "checkins":
            return conn.execute("SELECT COUNT(*) FROM checkins").fetchone()[0]
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (user_id,)).fetchone()[0]


def statuses():
    with db.connect() as conn:
        return sorted(r[0] for r in conn.execute("SELECT status FROM checkins"))


# --- pause / resume ---

def test_pause_cancels_pending_and_resume_reschedules_future_ones(client):
    moments.add(client, "U1", "Soon", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.pause(client, "U1")
    assert statuses() == ["paused", "paused"]
    assert client.chat_deleteScheduledMessage.call_count == 2

    # Resume after the "before" time has passed: only "after" goes back in Slack's queue.
    client.chat_scheduleMessage.reset_mock()
    moments.resume(client, "U1", now=NOW + 2 * HOUR)
    assert client.chat_scheduleMessage.call_count == 1
    assert client.chat_scheduleMessage.call_args.kwargs["post_at"] == NOW + 3 * HOUR
    assert statuses() == ["paused", "scheduled"]
    assert not moments.is_paused("U1")


def test_moments_added_while_paused_wait_for_resume(client):
    moments.pause(client, "U1")
    moments.add(client, "U1", "Later", "unsure", NOW + 2 * HOUR, now=NOW)
    client.chat_scheduleMessage.assert_not_called()
    assert statuses() == ["paused", "paused"]
    moments.resume(client, "U1", now=NOW)
    assert statuses() == ["scheduled", "scheduled"]


def test_resume_does_not_bring_back_stopped_checkins(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.answer(client, "U1", f"{moment_id}:before", "stop")
    moments.pause(client, "U1")
    client.chat_scheduleMessage.reset_mock()
    moments.resume(client, "U1", now=NOW)
    client.chat_scheduleMessage.assert_not_called()


# --- deletion ---

def test_delete_moment_cancels_and_removes_it(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.delete_moment(client, "U2", moment_id)  # not the owner: nothing happens
    assert count("moments", "U1") == 1
    moments.delete_moment(client, "U1", moment_id)
    assert count("moments", "U1") == 0
    assert count("checkins") == 0
    assert client.chat_deleteScheduledMessage.call_count == 2


def test_delete_everything_removes_all_rows_including_events(client):
    moments.add(client, "U1", "One", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.add(client, "U1", "Two", "excited", NOW + 3 * DAY, now=NOW)
    moments.add(client, "U2", "Other person", "unsure", NOW + 2 * HOUR, now=NOW)
    moments.pause(client, "U1")
    db.log_event("U1", "paused")

    moments.delete_everything(client, "U1")
    for table in ("moments", "users", "events"):
        assert count(table, "U1") == 0
    assert count("moments", "U2") == 1 and count("events", "U2") == 1
    assert count("checkins") == 2  # only U2's remain


def test_purge_removes_only_old_moments_and_events(client):
    later = NOW + 100 * DAY
    moments.add(client, "U1", "Old", "nervous", NOW + DAY, now=NOW)
    moments.add(client, "U1", "Added long ago, still ahead", "nervous", NOW + 110 * DAY, now=NOW)
    moments.pause(client, "U1")
    with db.connect() as conn:
        conn.execute("DELETE FROM events")
        conn.executemany("INSERT INTO events (user_id, name, ts) VALUES ('U1', ?, ?)",
                         [("old", later - 90 * DAY - 1), ("kept", later - 90 * DAY)])
    moments.purge_old(now=later)
    with db.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT title FROM moments")] == ["Added long ago, still ahead"]
        assert [r[0] for r in conn.execute("SELECT name FROM events")] == ["kept"]
    assert count("checkins") == 2  # the old moment's check-ins went with it
    assert moments.is_paused("U1")


# --- welcome ---

def test_welcome_is_sent_only_once(client):
    moments.welcome(client, "U1")
    moments.welcome(client, "U1")
    client.chat_postMessage.assert_called_once()


def test_welcome_keeps_a_pause_and_skips_people_with_a_moment(client):
    moments.pause(client, "U1")
    moments.welcome(client, "U1")
    assert client.chat_postMessage.call_count == 1 and moments.is_paused("U1")
    moments.add(client, "U2", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    moments.welcome(client, "U2")
    moments.purge_old(now=NOW + 100 * DAY)
    moments.welcome(client, "U2")  # still not new, even once their moments are cleaned up
    assert client.chat_postMessage.call_count == 1


# --- App Home ---

def test_home_lists_upcoming_with_delete_buttons_and_slack_dates(client):
    moments.add(client, "U1", "Past", "nervous", NOW + HOUR, now=NOW)
    moments.add(client, "U1", "Future", "excited", NOW + 3 * DAY, now=NOW)
    view = home.home_view("U1", moments.upcoming("U1", now=NOW + 2 * HOUR), paused=True)
    dump = json.dumps(view)
    assert "Future" in dump and "Past" not in dump
    assert f"<!date^{NOW + 3 * DAY}^" in dump
    assert '"action_id": "delete_moment"' in dump
    assert '"action_id": "resume"' in dump
    delete_all = next(b for blk in view["blocks"] if blk["type"] == "actions"
                      for b in blk["elements"] if b["action_id"] == "delete_everything")
    assert "confirm" in delete_all


def test_moment_stays_on_home_until_its_after_checkin(client):
    moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    assert len(moments.upcoming("U1", now=NOW + 3 * HOUR - 1)) == 1
    assert len(moments.upcoming("U1", now=NOW + 3 * HOUR)) == 0


def test_support_modal_labels_samples_and_puts_the_real_helpline_first():
    dump = json.dumps(home.support_modal())
    assert dump.count("SAMPLE, NOT A REAL CONTACT") == 2
    assert dump.index("14416") < dump.index("SAMPLE")


def test_no_button_has_an_empty_value():
    # Slack rejects the whole view if any button has value "".
    view = home.home_view("U1", [{"id": 1, "title": "Demo", "feeling": "nervous", "at": NOW}], paused=False)
    buttons = [e for b in view["blocks"] for e in b.get("elements", []) + [b.get("accessory") or {}]
               if e.get("type") == "button"]
    assert buttons and all(b.get("value", "x") != "" for b in buttons)
