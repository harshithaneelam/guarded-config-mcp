"""Tests for the database layout check (M7 follow-up b).

init_db stamps a new database with PRAGMA user_version = SCHEMA_VERSION and refuses a file that
already has tables under a different user_version, instead of running on a layout it doesn't know.
The entrypoint test starts a real subprocess with a timeout; no MOCK API is needed because the
server stops before it would reach one.
"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from guarded_config.mcp_server import store
from guarded_config.mcp_server.server import build_server

REPO_ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_SECONDS = 30


@pytest.fixture
def old_db(tmp_path):
    """A database as an M5 build left it: the proposals table only, user_version never set (0)."""
    path = tmp_path / "m5.db"
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE proposals (change_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, key TEXT NOT NULL,"
            " old_value TEXT, base_version INTEGER NOT NULL, new_value TEXT NOT NULL, status TEXT NOT NULL,"
            " created_at TEXT NOT NULL, decided_by TEXT, decided_at TEXT, decision_reason TEXT,"
            " applied_at TEXT, applied_version INTEGER, failure_reason TEXT)"
        )
        conn.commit()
    finally:
        conn.close()
    return path


def layout(path):
    """(user_version, table names) read straight from the SQLite file."""
    conn = sqlite3.connect(path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        conn.close()
    return version, tables


def test_01_new_database_is_stamped_with_the_schema_version(tmp_path):
    path = tmp_path / "new.db"
    store.init_db(path)
    store.init_db(path)  # a second start on the same file is fine
    version, tables = layout(path)
    assert store.SCHEMA_VERSION == 3
    assert version == 3
    assert {"proposals", "audit_events"} <= tables


def test_02_old_layout_makes_build_server_raise_and_leaves_the_file_alone(old_db):
    http = httpx.AsyncClient(base_url="http://mock-api")  # never used: build_server stops first
    with pytest.raises(store.SchemaMismatch) as raised:
        build_server(http, "acme", old_db)
    message = str(raised.value)
    assert str(old_db) in message
    assert "delete" in message and "migrate" in message
    assert layout(old_db) == (0, {"proposals"})  # nothing was added to the old file


def test_03_entrypoint_exits_2_on_old_layout(old_db):
    env = dict(os.environ)
    env["GUARDED_TENANT_ID"] = "acme"
    env["GUARDED_MOCK_API_URL"] = "http://127.0.0.1:9"
    env["GUARDED_DB_PATH"] = str(old_db)
    result = subprocess.run(
        [sys.executable, "-m", "guarded_config.mcp_server"],
        env=env,
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1, result.stderr
    assert str(old_db) in lines[0]
    assert "Traceback" not in result.stderr
