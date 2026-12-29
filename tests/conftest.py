import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    db.init()


def flat(view):
    """Every block in a view, with the ones inside layouts lifted out."""
    return [b for block in view["blocks"] for b in (
        [i["block"] for row in block["rows"] for i in row["items"]] if block["type"] == "layout" else [block])]
