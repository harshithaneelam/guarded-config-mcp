"""Tests for the approver CLI's layout check and its `costs` command (M7 follow-up c).

The CLI is called in-process through main(argv). The MCP server talks to the MOCK app through
httpx (ASGI transport, in-memory, no network). Assertions read the systems of record: the SQLite
file's bytes and its tool_calls table.
"""

import sqlite3
from contextlib import asynccontextmanager

import httpx
import pytest
from mcp import Client

from guarded_config.mcp_server import store
from guarded_config.mock_api.app import create_app

BASE_URL = "http://mock-api"
KEY = "leave.annual_days"  # acme starts at value 24, version 1 (MOCK default seed)
TOKEN_NOTE = "estimated as response bytes / 4; this server cannot see the model's real token usage"
COMMANDS = (
    ["list"],
    ["show", "c1"],
    ["approve", "c1", "--as", "hr-lead"],
    ["reject", "c1", "--as", "hr-lead"],
    ["audit"],
    ["costs"],
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def old_layout_db(path, with_audit):
    """A database as an M5 build (proposals only) or an M6 build (plus audit_events) left it:
    user_version never set (0). Holds one pending proposal 'c1' for acme."""
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE proposals (change_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, key TEXT NOT NULL,"
            " old_value TEXT, base_version INTEGER NOT NULL, new_value TEXT NOT NULL, status TEXT NOT NULL,"
            " created_at TEXT NOT NULL, decided_by TEXT, decided_at TEXT, decision_reason TEXT,"
            " applied_at TEXT, applied_version INTEGER, failure_reason TEXT, rollback_of TEXT)"
        )
        if with_audit:
            conn.execute(
                "CREATE TABLE audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,"
                " tenant TEXT NOT NULL, change_id TEXT, event TEXT NOT NULL, actor TEXT NOT NULL,"
                " details TEXT NOT NULL)"
            )
        conn.execute(
            "INSERT INTO proposals (change_id, tenant, key, old_value, base_version, new_value, status, created_at)"
            " VALUES ('c1', 'acme', ?, '24', 1, '30', 'pending', '2026-01-01T00:00:00+00:00')",
            (KEY,),
        )
        conn.commit()
    finally:
        conn.close()
    return path


def approver(capsys, db_path, tenant_id, *args):
    """Run the approver CLI in-process. Returns (exit_code, stdout, stderr)."""
    from guarded_config.approver.__main__ import main

    try:
        code = main(["--db", str(db_path), "--tenant", tenant_id, *args])
    except SystemExit as exit_:  # argparse exits on bad arguments
        code = exit_.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@asynccontextmanager
async def connect(db_path, tenant_id="acme"):
    """Yield an MCP client for a server fixed to tenant_id, writing to db_path."""
    from guarded_config.mcp_server.server import build_server

    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as http:
        server = build_server(http, tenant_id, db_path)
        async with Client(server, raise_exceptions=True) as client:
            yield client


def call_rows(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute("SELECT * FROM tool_calls ORDER BY id").fetchall()]
    finally:
        conn.close()


@pytest.mark.parametrize("with_audit", [False, True], ids=["m5_layout", "m6_layout"])
@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: c[0])
def test_01_cli_refuses_an_old_layout_and_leaves_the_file_alone(tmp_path, capsys, with_audit, command):
    db_path = old_layout_db(tmp_path / "old.db", with_audit)
    before = db_path.read_bytes()

    code, out, err = approver(capsys, db_path, "acme", *command)

    assert code == 2
    assert out == ""
    lines = err.strip().splitlines()
    assert len(lines) == 1, err
    assert str(db_path) in lines[0]
    assert "Traceback" not in err
    assert db_path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["old.db"]  # no journal or other file left


def test_02_cli_list_works_on_a_current_database(tmp_path, capsys):
    db_path = tmp_path / "current.db"
    store.init_db(db_path)
    proposal = store.create_proposal(db_path, "acme", KEY, 24, 1, 30)
    before = db_path.read_bytes()

    code, out, err = approver(capsys, db_path, "acme", "list")

    assert code == 0, err
    assert proposal["change_id"] in out
    assert db_path.read_bytes() == before


@pytest.mark.anyio
async def test_03_costs_prints_one_line_per_tool_matching_tool_calls(tmp_path, capsys):
    db_path = tmp_path / "current.db"
    async with connect(db_path) as client:
        await client.call_tool("list_settings", {})
        await client.call_tool("get_setting", {"key": KEY})
        await client.call_tool("get_setting", {"key": "payroll.bank_account"})  # out of scope: error
        proposed = await client.call_tool("propose_change", {"key": KEY, "value": 30})
        await client.call_tool("apply_change", {"change_id": proposed.structured_content["change_id"]})  # refused
        await client.call_tool("cost_report", {})
    rows = call_rows(db_path)
    before = db_path.read_bytes()

    code, out, err = approver(capsys, db_path, "acme", "costs")

    assert code == 0, err
    assert db_path.read_bytes() == before  # read-only
    lines = out.splitlines()
    header, body, totals, note = lines[0], lines[1:-2], lines[-2], lines[-1]
    assert header.split() == ["tool", "calls", "errors", "avg_ms", "est_output_tokens", "mock_http_calls"]
    assert len({len(line) for line in lines[:-1]}) == 1, out  # aligned: every table line has the same width
    assert note == f"token_note: {TOKEN_NOTE}"

    expected = {}
    for row in rows:
        entry = expected.setdefault(row["tool"], {"calls": 0, "errors": 0, "ms": 0.0, "tokens": 0, "http": 0})
        entry["calls"] += 1
        entry["errors"] += 1 - row["ok"]
        entry["ms"] += row["duration_ms"]
        entry["tokens"] += row["est_output_tokens"]
        entry["http"] += row["mock_http_calls"]

    printed = [line.split() for line in body]
    assert [cells[0] for cells in printed] == list(expected)  # one line per tool, first-call order
    for name, calls, errors, avg_ms, tokens, http in printed:
        entry = expected[name]
        assert (int(calls), int(errors), int(tokens), int(http)) == (
            entry["calls"], entry["errors"], entry["tokens"], entry["http"]
        ), name
        assert float(avg_ms) == pytest.approx(entry["ms"] / entry["calls"], abs=0.01), name
    assert expected["get_setting"]["errors"] == 1 and expected["apply_change"]["errors"] == 1

    name, calls, errors, avg_ms, tokens, http = totals.split()
    assert name == "total"
    assert (int(calls), int(errors), int(tokens), int(http)) == (
        len(rows),
        sum(1 - row["ok"] for row in rows),
        sum(row["est_output_tokens"] for row in rows),
        sum(row["mock_http_calls"] for row in rows),
    )
    assert float(avg_ms) == pytest.approx(sum(row["duration_ms"] for row in rows) / len(rows), abs=0.01)


def test_04_check_layout_on_a_missing_path_errors_and_creates_nothing(tmp_path):
    missing = tmp_path / "missing.db"
    with pytest.raises(sqlite3.OperationalError):
        store.check_layout(missing)
    assert not missing.exists()
    assert list(tmp_path.iterdir()) == []
