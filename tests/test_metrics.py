"""Runs metrics.sql against hand-built rows, so the queries are checked, not just written."""

import time
from pathlib import Path

import db

NOW = int(time.time())
DAY = 86400


def run_metrics():
    statements = [s for s in Path(__file__).parent.parent.joinpath("metrics.sql").read_text().split(";") if "SELECT" in s]
    with db.connect() as conn:
        return [tuple(conn.execute(s).fetchone()) for s in statements]


def test_metrics_queries():
    with db.connect() as conn:
        conn.execute("INSERT INTO moments (id, user_id, title, feeling, at, created_at) VALUES (1, 'U1', 't', 'nervous', 0, 0)")
        rows = [
            ("after", NOW - DAY, "answered", "went_well"),
            ("before", NOW - DAY, "answered", "not_now"),
            ("after", NOW - DAY, "scheduled", None),     # delivered, ignored
            ("before", NOW - DAY, "cancelled", None),    # never delivered
            ("after", NOW - DAY, "paused", None),        # never delivered
            ("after", NOW + DAY, "scheduled", None),     # not sent yet
        ]
        conn.executemany("INSERT INTO checkins (moment_id, kind, post_at, status, answer) VALUES (1, ?, ?, ?, ?)", rows)
        conn.executemany("INSERT INTO events (user_id, name, ts) VALUES (?, ?, ?)", [
            ("U1", "moment_added", NOW - 20 * DAY), ("U1", "moment_added", NOW - 15 * DAY),  # returned within 7 days
            ("U2", "moment_added", NOW - 20 * DAY), ("U2", "moment_added", NOW - 5 * DAY),   # came back too late
            ("U3", "moment_added", NOW - 2 * DAY),                                            # too new to count
            ("U1", "paused", NOW), ("U2", "auto_paused", NOW), ("U2", "auto_paused", NOW),
        ])

    engagement, pushback, returned = run_metrics()
    assert engagement == (3, 2, 66.7)
    assert pushback == (2, 1, 50.0, 1, 2)
    assert returned == (2, 1, 50.0)
