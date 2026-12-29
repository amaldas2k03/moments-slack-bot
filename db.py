import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    paused INTEGER NOT NULL DEFAULT 0,
    resumed_at INTEGER NOT NULL DEFAULT 0, -- auto-pause only looks at check-ins after this
    welcomed INTEGER NOT NULL DEFAULT 0,   -- 1 once the welcome DM has been sent
    before_minutes INTEGER,                -- this person's usual timings; NULL means the default from env
    after_minutes INTEGER,
    google_token TEXT                      -- Google refresh token, encrypted (gcal.py); NULL means not connected
);

CREATE TABLE IF NOT EXISTS moments (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    feeling TEXT NOT NULL,
    at INTEGER NOT NULL,          -- unix time of the moment
    created_at INTEGER NOT NULL,
    before_minutes INTEGER,       -- "before" timing chosen for this moment; NULL means the person's usual
    after_minutes INTEGER,        -- the same for "after"
    note TEXT,                    -- what they said is on their mind, if anything
    before_line TEXT,             -- the check-ins the AI wrote from the note; NULL means prewritten ones
    after_line TEXT
);

-- One row per scheduled DM. channel + scheduled_message_id let us cancel it.
CREATE TABLE IF NOT EXISTS checkins (
    id INTEGER PRIMARY KEY,
    moment_id INTEGER NOT NULL REFERENCES moments(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,           -- 'before' or 'after'
    post_at INTEGER NOT NULL,
    channel TEXT,
    scheduled_message_id TEXT,
    status TEXT NOT NULL,         -- 'scheduled', 'answered', 'cancelled' (stop/delete) or 'paused'
    answer TEXT,                  -- button value only, never free text
    answered_at INTEGER
);

-- Measurement. Never store message text here.
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    ts INTEGER NOT NULL
);
"""

# Columns added since the first deploy. CREATE TABLE IF NOT EXISTS leaves an existing table as it is.
NEW_COLUMNS = [
    ("users", "welcomed", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "before_minutes", "INTEGER"),
    ("users", "after_minutes", "INTEGER"),
    ("moments", "before_minutes", "INTEGER"),
    ("moments", "after_minutes", "INTEGER"),
    ("moments", "note", "TEXT"),
    ("moments", "before_line", "TEXT"),
    ("moments", "after_line", "TEXT"),
    ("users", "google_token", "TEXT"),
]


def connect():
    conn = sqlite3.connect(os.environ.get("DATABASE_PATH", "moments.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init():
    with connect() as conn:
        conn.executescript(SCHEMA)
        for table, column, kind in NEW_COLUMNS:
            if column not in {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")


def log_event(user_id, name):
    with connect() as conn:
        conn.execute(
            "INSERT INTO events (user_id, name, ts) VALUES (?, ?, ?)",
            (user_id, name, int(time.time())),
        )
