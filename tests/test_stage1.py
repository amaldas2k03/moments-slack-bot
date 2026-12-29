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


def test_init_adds_new_columns_to_an_existing_database(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "old.db"))
    with db.connect() as conn:  # the users table as first deployed
        conn.execute("CREATE TABLE users (user_id TEXT PRIMARY KEY, paused INTEGER NOT NULL DEFAULT 0,"
                     " resumed_at INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO users VALUES ('U1', 1, 5)")
        conn.execute("CREATE TABLE moments (id INTEGER PRIMARY KEY, user_id TEXT NOT NULL, title TEXT NOT NULL,"
                     " feeling TEXT NOT NULL, at INTEGER NOT NULL, created_at INTEGER NOT NULL)")
        conn.execute("INSERT INTO moments VALUES (1, 'U1', 'Demo', 'nervous', 10, 5)")
    db.init()
    db.init()  # safe to run on every start
    with db.connect() as conn:
        assert tuple(conn.execute("SELECT * FROM users").fetchone()) == ("U1", 1, 5, 0, None, None, None)
        assert tuple(conn.execute("SELECT * FROM moments").fetchone()) == (1, "U1", "Demo", "nervous", 10, 5, None, None,
                                                                                  None, None, None)


def test_log_event():
    db.log_event("U1", "moment_added")
    with db.connect() as conn:
        row = conn.execute("SELECT user_id, name FROM events").fetchone()
    assert tuple(row) == ("U1", "moment_added")


def test_home_view_says_hello():
    view = home.home_view([], paused=False)
    assert view["type"] == "home"
    assert "I'm Dost" in view["blocks"][0]["text"]["text"]
