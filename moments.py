import os
import time

from slack_sdk.errors import SlackApiError

import db
import home
import messages
import safety

DAY = 24 * 60 * 60
MAX_AHEAD = 120 * DAY  # Slack's limit for chat.scheduleMessage
MIN_LEAD = 60  # Slack can't cancel a message within 60s of sending, so don't schedule one that close
KEEP_FOR = 90 * DAY  # long enough to look back over a quarter

# A moment is active until its "after" check-in is due. Uses the stored time, so env changes don't affect old moments.
ACTIVE = "EXISTS (SELECT 1 FROM checkins c WHERE c.moment_id = moments.id AND c.kind = 'after' AND c.post_at > ?)"
# When a check-in will still be sent, or NULL if it was sent, skipped, stopped or paused.
NEXT_CHECKIN = ("(SELECT MAX(c.post_at) FROM checkins c WHERE c.moment_id = moments.id AND c.kind = '{kind}'"
                " AND c.status = 'scheduled' AND c.post_at > ?)")
STOPPED = "EXISTS (SELECT 1 FROM checkins c WHERE c.moment_id = moments.id AND c.answer = 'stop')"


def default_minutes():
    """(before, after) for anyone who hasn't chosen. Read on each call so .env changes and tests apply."""
    return int(os.environ.get("BEFORE_MINUTES", 15)), int(os.environ.get("AFTER_MINUTES", 60))


def settings(user_id):
    """The (before, after) minutes this person chose. None means they use the default."""
    with db.connect() as conn:
        row = conn.execute("SELECT before_minutes, after_minutes FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return tuple(row) if row else (None, None)


def save_settings(user_id, before, after):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (user_id, before_minutes, after_minutes) VALUES (?, ?, ?) ON CONFLICT(user_id)"
            " DO UPDATE SET before_minutes = excluded.before_minutes, after_minutes = excluded.after_minutes",
            (user_id, before, after),
        )


def usual_minutes(user_id):
    return tuple(chosen or default for chosen, default in zip(settings(user_id), default_minutes()))


def validate(user_id, at, now=None, ignore_id=None, after_minutes=None):
    """Return an error message for the modal, or None if the time is fine. ignore_id: the moment being edited."""
    now = now or int(time.time())
    after = (after_minutes or usual_minutes(user_id)[1]) * 60
    if at <= now:
        return "That time has already passed."
    if at + after > now + MAX_AHEAD:
        return "That's too far ahead for Slack to schedule a check-in. Try something within about 4 months."
    with db.connect() as conn:
        clash = conn.execute(
            f"SELECT 1 FROM moments WHERE user_id = ? AND ABS(at - ?) < ? AND {ACTIVE} AND NOT {STOPPED}"
            " AND id IS NOT ?",
            (user_id, at, DAY, now, ignore_id),
        ).fetchone()
    if clash:
        return "You already have a moment within 24 hours of this one. One at a time keeps check-ins meaningful."
    return None


def add(client, user_id, title, feeling, at, now=None, before_minutes=None, after_minutes=None,
        replaces=None, note=None, lines=None):
    """Save the moment and schedule its check-ins. Undo everything if Slack refuses.

    note: what's on their mind. lines: the check-ins written from it, {"before": ..., "after": ...}.
    To edit, pass the old moment's id as replaces: it is only deleted once the new one is fully scheduled.
    """
    now, lines = now or int(time.time()), lines or {}
    usual_before, usual_after = usual_minutes(user_id)
    before, after = (before_minutes or usual_before) * 60, (after_minutes or usual_after) * 60
    with db.connect() as conn:
        moment_id = conn.execute(
            "INSERT INTO moments (user_id, title, feeling, at, created_at, before_minutes, after_minutes,"
            " note, before_line, after_line) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, title, feeling, at, now, before_minutes, after_minutes, note or None,
             lines.get("before"), lines.get("after")),
        ).lastrowid
    paused = is_paused(user_id)
    try:
        for kind, post_at in (("before", at - before), ("after", at + after)):
            if post_at < now + MIN_LEAD:
                continue  # the "before" time has already passed
            if paused:  # keep it ready for resume, but don't put it in Slack's queue
                with db.connect() as conn:
                    conn.execute(
                        "INSERT INTO checkins (moment_id, kind, post_at, status) VALUES (?, ?, ?, 'paused')",
                        (moment_id, kind, post_at),
                    )
            else:
                schedule(client, user_id, moment_id, kind, post_at, feeling, note, lines.get(kind))
    except SlackApiError:
        cancel_pending(client, moment_id)
        with db.connect() as conn:
            conn.execute("DELETE FROM moments WHERE id = ?", (moment_id,))
        raise
    if replaces:
        delete_moment(client, user_id, replaces)
    else:
        db.log_event(user_id, "moment_added")
    return moment_id


def schedule(client, user_id, moment_id, kind, post_at, feeling, note=None, line=None):
    # Posting to a user ID lands in the app's own DM, which needs only chat:write (no im:write).
    text = messages.checkin_text(kind, feeling, line)
    blocks = messages.checkin_blocks(moment_id, kind, feeling, text, support=safety.sounds_distressed(note or ""))
    resp = client.chat_scheduleMessage(channel=user_id, post_at=post_at, text=text, blocks=blocks)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO checkins (moment_id, kind, post_at, channel, scheduled_message_id, status)"
            " VALUES (?, ?, ?, ?, ?, 'scheduled')",
            (moment_id, kind, post_at, resp["channel"], resp["scheduled_message_id"]),
        )


def cancel_pending(client, moment_id, new_status="cancelled"):
    """Delete every not-yet-sent check-in for a moment from Slack's queue."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM checkins WHERE moment_id = ? AND status = 'scheduled'", (moment_id,)
        ).fetchall()
    for row in rows:
        try:
            client.chat_deleteScheduledMessage(
                channel=row["channel"], scheduled_message_id=row["scheduled_message_id"]
            )
        except SlackApiError:
            continue  # already sent, or too close to sending: it stays 'scheduled' because it will be delivered
        with db.connect() as conn:
            conn.execute("UPDATE checkins SET status = ? WHERE id = ?", (new_status, row["id"]))


def answer(client, user_id, value, choice, now=None):
    """Record a check-in button tap and return the text to show in its place."""
    now = now or int(time.time())
    moment_id, kind = value.split(":")
    with db.connect() as conn:
        row = conn.execute(
            "SELECT c.id, c.status, m.user_id, m.title, m.feeling, m.at FROM checkins c"
            " JOIN moments m ON m.id = c.moment_id WHERE c.moment_id = ? AND c.kind = ?",
            (int(moment_id), kind),
        ).fetchone()
    if row is None or row["user_id"] != user_id or choice not in messages.REPLIES:
        return "This one was changed or removed, so there's nothing to answer."
    if row["status"] == "scheduled":  # first tap counts; later taps just re-show the reply
        with db.connect() as conn:
            conn.execute(
                "UPDATE checkins SET status = 'answered', answer = ?, answered_at = ? WHERE id = ?",
                (choice, now, row["id"]),
            )
        db.log_event(user_id, f"answered_{choice}")
    if choice == "stop":
        cancel_pending(client, int(moment_id))
    return messages.answered_text(kind, choice, row["feeling"], row["title"], row["at"])


def pause(client, user_id):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO users (user_id, paused) VALUES (?, 1) ON CONFLICT(user_id) DO UPDATE SET paused = 1",
            (user_id,),
        )
        moment_ids = [r["id"] for r in conn.execute("SELECT id FROM moments WHERE user_id = ?", (user_id,))]
    for moment_id in moment_ids:
        cancel_pending(client, moment_id, new_status="paused")


def auto_pause(client, now=None):
    """Hourly: pause anyone whose last two delivered 'after' check-ins each went 24h with no reply."""
    now = now or int(time.time())
    with db.connect() as conn:
        user_ids = [r[0] for r in conn.execute(
            "SELECT DISTINCT user_id FROM moments"
            " WHERE user_id NOT IN (SELECT user_id FROM users WHERE paused = 1)"
        )]
    for user_id in user_ids:
        with db.connect() as conn:
            # 'scheduled' with post_at in the past means delivered but never tapped.
            last_two = conn.execute(
                "SELECT c.status, c.post_at FROM checkins c JOIN moments m ON m.id = c.moment_id"
                " WHERE m.user_id = ? AND c.kind = 'after' AND c.status IN ('scheduled', 'answered')"
                " AND c.post_at <= ?"
                " AND c.post_at > COALESCE((SELECT resumed_at FROM users WHERE user_id = ?), 0)"
                " ORDER BY c.post_at DESC LIMIT 2",
                (user_id, now, user_id),
            ).fetchall()
        if len(last_two) == 2 and all(r["status"] == "scheduled" and r["post_at"] + DAY <= now for r in last_two):
            pause(client, user_id)
            db.log_event(user_id, "auto_paused")
            try:
                client.chat_postMessage(channel=user_id, text=messages.AUTO_PAUSED)
            except SlackApiError:
                pass  # the pause itself already happened; a missed notice shouldn't stop other users


def is_paused(user_id):
    with db.connect() as conn:
        row = conn.execute("SELECT paused FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return bool(row and row["paused"])


def resume(client, user_id, now=None):
    """Unpause and put back in Slack's queue any paused check-ins that are still in the future."""
    now = now or int(time.time())
    with db.connect() as conn:
        conn.execute("UPDATE users SET paused = 0, resumed_at = ? WHERE user_id = ?", (now, user_id))
        rows = conn.execute(
            "SELECT c.id, c.moment_id, c.kind, c.post_at, m.feeling, m.note, m.before_line, m.after_line FROM checkins c"
            " JOIN moments m ON m.id = c.moment_id"
            " WHERE m.user_id = ? AND c.status = 'paused' AND c.post_at >= ?",
            (user_id, now + MIN_LEAD),
        ).fetchall()
    for r in rows:
        try:
            schedule(client, user_id, r["moment_id"], r["kind"], r["post_at"], r["feeling"], r["note"],
                     r[f"{r['kind']}_line"])
        except SlackApiError:
            continue  # leave it paused rather than lose it
        with db.connect() as conn:
            conn.execute("DELETE FROM checkins WHERE id = ?", (r["id"],))  # schedule() wrote a fresh row


def welcome(client, user_id):
    """Send the welcome DM once. Anyone who already has a moment has found their way, so they don't get one."""
    with db.connect() as conn:
        # Mark first, in one statement: two quick tab opens can't both send it.
        first_time = conn.execute(
            "INSERT INTO users (user_id, welcomed) VALUES (?, 1)"
            " ON CONFLICT(user_id) DO UPDATE SET welcomed = 1 WHERE welcomed = 0",
            (user_id,),
        ).rowcount
        has_moment = conn.execute("SELECT 1 FROM moments WHERE user_id = ?", (user_id,)).fetchone()
    if first_time and not has_moment:
        client.chat_postMessage(channel=user_id, text=messages.WELCOME, blocks=home.welcome_blocks())


def upcoming(user_id, now=None):
    """Active moments, including one that has started but hasn't had its "after" check-in yet."""
    now = now or int(time.time())
    with db.connect() as conn:
        return conn.execute(
            f"SELECT id, title, feeling, at, {STOPPED} AS stopped,"
            f" {NEXT_CHECKIN.format(kind='before')} AS before_at, {NEXT_CHECKIN.format(kind='after')} AS after_at"
            f" FROM moments WHERE user_id = ? AND {ACTIVE} ORDER BY at",
            (now, now, user_id, now),
        ).fetchall()


def get(user_id, moment_id):
    with db.connect() as conn:
        return conn.execute("SELECT * FROM moments WHERE id = ? AND user_id = ?", (moment_id, user_id)).fetchone()


def past(user_id, now=None):
    """The last 5 finished moments, with what happened to each "after" check-in."""
    now = now or int(time.time())
    with db.connect() as conn:
        return conn.execute(
            f"SELECT title, at, status, answer, {STOPPED} AS stopped FROM moments"
            " JOIN checkins ON checkins.moment_id = moments.id AND kind = 'after'"
            " WHERE user_id = ? AND post_at <= ? ORDER BY at DESC LIMIT 5",
            (user_id, now),
        ).fetchall()


def looking_back(user_id):
    """Per feeling: how many moments got an answer, and how many went okay or well. One alone isn't a pattern."""
    with db.connect() as conn:
        return conn.execute(
            "SELECT feeling, COUNT(*) AS total, SUM(answer IN ('went_well', 'okay')) AS good FROM moments"
            " JOIN checkins ON checkins.moment_id = moments.id AND kind = 'after'"
            " WHERE user_id = ? AND answer IN ('went_well', 'okay', 'rough') AND feeling != 'none'"
            " GROUP BY feeling HAVING total >= 2 ORDER BY total DESC",
            (user_id,),
        ).fetchall()


def delete_moment(client, user_id, moment_id):
    if not get(user_id, moment_id):
        return
    cancel_pending(client, moment_id)
    with db.connect() as conn:
        conn.execute("DELETE FROM moments WHERE id = ?", (moment_id,))  # check-ins go with it (cascade)


def purge_old(now=None):
    """Hourly: delete moments (check-ins cascade) and events past KEEP_FOR. Users stay, or a pause would be lost."""
    cutoff = (now or int(time.time())) - KEEP_FOR
    with db.connect() as conn:
        # By moment time, not created_at: a moment can be added months ahead.
        conn.execute("DELETE FROM moments WHERE at < ?", (cutoff,))
        conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,))


def delete_everything(client, user_id):
    """Cancel pending messages, then remove every row about this user, events included."""
    with db.connect() as conn:
        moment_ids = [r["id"] for r in conn.execute("SELECT id FROM moments WHERE user_id = ?", (user_id,))]
    for moment_id in moment_ids:
        cancel_pending(client, moment_id)
    with db.connect() as conn:
        conn.execute("DELETE FROM moments WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM events WHERE user_id = ?", (user_id,))
