import db
import home


def test_schema_creates_tables():
    with db.connect() as conn:
        names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"users", "moments", "checkins", "events"} <= names


def test_events_table_has_no_text_column():
    with db.connect() as conn:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(events)")}
    assert cols == {"id", "user_id", "name", "ts"}


def test_log_event():
    db.log_event("U1", "moment_added")
    with db.connect() as conn:
        row = conn.execute("SELECT user_id, name FROM events").fetchone()
    assert tuple(row) == ("U1", "moment_added")


def test_home_view_says_hello():
    view = home.home_view("U1", [], paused=False)
    assert view["type"] == "home"
    assert "Hello <@U1>" in view["blocks"][0]["text"]["text"]
