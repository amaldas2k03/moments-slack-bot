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


def test_welcome_is_short_and_offers_the_form(client):
    moments.welcome(client, "U1")
    sent = client.chat_postMessage.call_args.kwargs
    assert len(sent["text"]) < 250 and "a bot" in sent["text"]
    assert "open_add_moment" in json.dumps(sent["blocks"])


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
    view = home.home_view(moments.upcoming("U1", now=NOW + 2 * HOUR), paused=True)
    dump = json.dumps(view)
    assert "Future" in dump and "Past" not in dump
    assert f"<!date^{NOW + 3 * DAY}^" in dump
    assert '"action_id": "delete_moment"' in dump
    assert '"action_id": "resume"' in dump


def test_delete_everything_is_in_settings_and_asks_first():
    assert "delete_everything" not in json.dumps(home.home_view([], paused=False))
    blocks = home.settings_modal((None, None), (15, 60))["blocks"]
    [delete_all] = [b["accessory"] for b in blocks if "accessory" in b]
    assert delete_all["action_id"] == "delete_everything" and "confirm" in delete_all


def test_moment_stays_on_home_until_its_after_checkin(client):
    moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    assert len(moments.upcoming("U1", now=NOW + 3 * HOUR - 1)) == 1
    assert len(moments.upcoming("U1", now=NOW + 3 * HOUR)) == 0


def test_home_says_when_dost_will_message(client):
    def shown(now):
        return json.dumps(home.home_view(moments.upcoming("U1", now=now), paused=False))
    at = NOW + 2 * HOUR
    before, after = (f"<!date^{t}^{{time}}|soon>" for t in (at - HOUR // 4, at + HOUR))
    moments.add(client, "U1", "Demo", "nervous", at, now=NOW)
    assert "You said: :cold_sweat: nervous" in shown(NOW)
    assert f"I'll message you at {before} and again at {after}." in shown(NOW)
    assert f"I'll message you at {after}." in shown(at)  # the "before" one has gone out
    moments.pause(client, "U1")
    assert "I'll message you at" not in shown(NOW)


def test_home_offers_help_as_buttons_not_commands():
    view = home.home_view([], paused=False)
    actions = {b["accessory"]["action_id"] for b in view["blocks"] if "accessory" in b}
    assert actions == {"check_draft", "breathe"}
    assert "/dost" not in json.dumps(view)


def test_stopped_moments_cannot_be_edited(client):
    moment_id = moments.add(client, "U1", "Demo", "nervous", NOW + 2 * HOUR, now=NOW)
    assert "edit_moment" in json.dumps(home.home_view(moments.upcoming("U1", now=NOW), paused=False))
    moments.answer(client, "U1", f"{moment_id}:before", "stop")
    dump = json.dumps(home.home_view(moments.upcoming("U1", now=NOW), paused=False))
    assert "edit_moment" not in dump and "Check-ins stopped" in dump


def test_home_stays_within_slacks_100_blocks():
    many = [{"id": i, "title": "Demo", "feeling": "nervous", "at": NOW, "stopped": 0,
             "before_at": None, "after_at": NOW + HOUR} for i in range(1, 121)]
    view = home.home_view(many, paused=False)
    assert len(view["blocks"]) < 100 and "And 100 more" in json.dumps(view)


def test_past_moments_show_the_last_five_and_how_they_went(client):
    answers = ["okay", "went_well", "rough", "stop", None, None]
    for i, choice in enumerate(answers):
        moment_id = moments.add(client, "U1", f"M{i}", "nervous", NOW + (i + 1) * DAY, now=NOW)
        if choice:
            moments.answer(client, "U1", f"{moment_id}:after", choice)
    moments.add(client, "U2", "Someone else's", "nervous", NOW + DAY, now=NOW)
    past = moments.past("U1", now=NOW + 7 * DAY)
    assert [(m["title"], home.outcome(m)) for m in past] == [
        ("M5", "No answer"), ("M4", "No answer"), ("M3", "You skipped this one"),
        ("M2", "It was rough"), ("M1", "Went well"),
    ]


def test_looking_back_counts_only_answers_and_needs_two(client):
    def finished(user_id, feeling, day, choice):
        moment_id = moments.add(client, user_id, "M", feeling, NOW + day * DAY, now=NOW)
        if choice:
            moments.answer(client, user_id, f"{moment_id}:after", choice)
    for day, (feeling, choice) in enumerate([
        ("nervous", "went_well"), ("nervous", "okay"), ("nervous", "rough"), ("nervous", None), ("nervous", "stop"),
        ("dreading", "rough"), ("dreading", "rough"), ("excited", "went_well"),
    ], 1):
        finished("U1", feeling, day, choice)
    finished("U2", "nervous", 1, "rough")
    assert [home.looking_back_line(r) for r in moments.looking_back("U1")] == [
        "Of 3 things you were nervous about, 2 went okay or well.",
        "2 things you were dreading were rough, and you got through all of them.",
    ]
    assert moments.looking_back("U2") == []


def test_support_modal_labels_samples_and_puts_the_real_helpline_first():
    dump = json.dumps(home.support_modal())
    assert dump.count("SAMPLE, NOT A REAL CONTACT") == 2
    assert dump.index("14416") < dump.index("SAMPLE")


def test_no_button_has_an_empty_value():
    # Slack rejects the whole view if any button has value "".
    view = home.home_view([{"id": 1, "title": "Demo", "feeling": "nervous", "at": NOW, "stopped": 0,
             "before_at": None, "after_at": NOW + HOUR}], paused=False)
    buttons = [e for b in view["blocks"] for e in b.get("elements", []) + [b.get("accessory") or {}]
               if e.get("type") == "button"]
    assert buttons and all(b.get("value", "x") != "" for b in buttons)
