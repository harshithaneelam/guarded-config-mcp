"""Tests for per-call cost tracking and cost_report (M7, decision 0004).

The MCP server talks to the MOCK app through httpx (ASGI transport, in-memory, no network).
The approver CLI is called in-process through main(argv). Assertions read the systems of
record: the tool_calls and audit_events tables in SQLite, the MOCK API's own GET, and the
requests the httpx client actually sent.
"""

import json
import math
import sqlite3
from contextlib import asynccontextmanager

import httpx
import pytest
from mcp import Client

from guarded_config.mcp_server import store
from guarded_config.mock_api.app import create_app

pytestmark = pytest.mark.anyio

BASE_URL = "http://mock-api"
KEY = "leave.annual_days"  # acme starts at value 24, version 1; emptyco has no settings (MOCK seed)
TOKEN_NOTE = "estimated as response bytes / 4; this server cannot see the model's real token usage"
SUMMED = ("request_bytes", "response_bytes", "est_output_tokens", "mock_http_calls")

# Every tool's input schema as the client listed it before M7 (dumped from the M6 server).
SCHEMAS_BEFORE_M7 = {
    "apply_change": {
        "properties": {"change_id": {"title": "Change Id", "type": "string"}},
        "required": ["change_id"],
        "title": "apply_changeArguments",
        "type": "object",
    },
    "capabilities": {"properties": {}, "title": "capabilitiesArguments", "type": "object"},
    "get_proposal": {
        "properties": {"change_id": {"title": "Change Id", "type": "string"}},
        "required": ["change_id"],
        "title": "get_proposalArguments",
        "type": "object",
    },
    "get_setting": {
        "properties": {"key": {"title": "Key", "type": "string"}},
        "required": ["key"],
        "title": "get_settingArguments",
        "type": "object",
    },
    "list_settings": {"properties": {}, "title": "list_settingsArguments", "type": "object"},
    "propose_change": {
        "properties": {"key": {"title": "Key", "type": "string"}, "value": {"title": "Value"}},
        "required": ["key", "value"],
        "title": "propose_changeArguments",
        "type": "object",
    },
    "propose_rollback": {
        "properties": {"change_id": {"title": "Change Id", "type": "string"}},
        "required": ["change_id"],
        "title": "propose_rollbackArguments",
        "type": "object",
    },
    "server_info": {"properties": {}, "title": "server_infoArguments", "type": "object"},
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "proposals.db"


@asynccontextmanager
async def connect(db_path, tenant_id="acme", mock_app=None):
    """Yield (mcp_client, mock_app, recorded_requests) for a server fixed to tenant_id."""
    from guarded_config.mcp_server.server import build_server

    mock_app = mock_app or create_app()
    requests = []

    async def record(request):
        requests.append((request.method, request.url.path))

    transport = httpx.ASGITransport(app=mock_app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL, event_hooks={"request": [record]}) as http:
        server = build_server(http, tenant_id, db_path)
        async with Client(server, raise_exceptions=True) as client:
            yield client, mock_app, requests


def raw_rows(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def call_rows(db_path, tenant_id=None):
    """tool_calls rows straight from SQLite, in id order; optionally one tenant's only."""
    if tenant_id is None:
        return raw_rows(db_path, "SELECT * FROM tool_calls ORDER BY id")
    return raw_rows(db_path, "SELECT * FROM tool_calls WHERE tenant = ? ORDER BY id", (tenant_id,))


def audit_events(db_path):
    return [(e["event"], e["change_id"]) for e in raw_rows(db_path, "SELECT * FROM audit_events ORDER BY id")]


def approver(capsys, db_path, tenant_id, *args):
    """Run the approver CLI in-process. Returns (exit_code, stdout, stderr)."""
    from guarded_config.approver.__main__ import main

    code = main(["--db", str(db_path), "--tenant", tenant_id, *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def text(result):
    return " ".join(getattr(block, "text", "") for block in result.content)


async def mock_setting(mock_app, key=KEY, tenant_id="acme"):
    """The MOCK API's own view of one setting, read outside the MCP server."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_app), base_url=BASE_URL) as http:
        response = await http.get(f"/tenants/{tenant_id}/settings/{key}", headers={"X-Mock-Tenant": tenant_id})
    assert response.status_code == 200
    return response.json()


async def known_sequence(client):
    """The six calls of tests 1 and 2. Returns [(tool, arguments, result)] in call order."""
    calls = []

    async def call(tool, arguments):
        result = await client.call_tool(tool, arguments)
        calls.append((tool, arguments, result))
        return result

    await call("list_settings", {})
    await call("get_setting", {"key": KEY})
    await call("get_setting", {"key": "payroll.bank_account"})  # out of scope
    proposed = await call("propose_change", {"key": KEY, "value": 30})
    change_id = proposed.structured_content["change_id"]
    await call("get_proposal", {"change_id": change_id})
    await call("apply_change", {"change_id": change_id})  # refused: still pending
    return calls


def expected_report(rows):
    """cost_report's numbers, computed here straight from tool_calls rows."""
    tools = {}
    for row in rows:
        entry = tools.setdefault(row["tool"], {"calls": 0, "errors": 0, "total_ms": 0.0, **dict.fromkeys(SUMMED, 0)})
        entry["calls"] += 1
        entry["errors"] += 1 - row["ok"]
        entry["total_ms"] += row["duration_ms"]
        for field in SUMMED:
            entry[field] += row[field]
    for entry in tools.values():
        entry["avg_ms"] = entry["total_ms"] / entry["calls"]
    totals = {"calls": 0, "errors": 0, "total_ms": 0.0, **dict.fromkeys(SUMMED, 0)}
    for entry in tools.values():
        for field in totals:
            totals[field] += entry[field]
    totals["avg_ms"] = totals["total_ms"] / totals["calls"]
    return tools, totals


def assert_numbers_equal(actual, expected):
    """Exact for counts; approx for float milliseconds, since SQL and Python may add in a different order."""
    assert set(actual) == set(expected)
    for field, value in expected.items():
        if field in ("total_ms", "avg_ms"):
            assert actual[field] == pytest.approx(value), field
        else:
            assert actual[field] == value, field


async def test_01_one_row_per_call_in_order_with_ok_flags(db_path):
    async with connect(db_path) as (client, _, _):
        calls = await known_sequence(client)

    rows = call_rows(db_path)
    assert [row["tool"] for row in rows] == [
        "list_settings",
        "get_setting",
        "get_setting",
        "propose_change",
        "get_proposal",
        "apply_change",
    ]
    assert [row["ok"] for row in rows] == [1, 1, 0, 1, 1, 0]
    assert [row["ok"] for row in rows] == [int(not result.is_error) for _, _, result in calls]
    assert {row["tenant"] for row in rows} == {"acme"}
    assert [row["id"] for row in rows] == sorted(row["id"] for row in rows)
    for row, (tool, arguments, result) in zip(rows, calls):
        assert row["request_bytes"] == len(json.dumps(arguments).encode()), tool
        if result.is_error:
            assert row["error"] == text(result), tool
            assert row["response_bytes"] == len(text(result).encode()), tool
        else:
            assert row["error"] is None, tool
            assert row["response_bytes"] == len(json.dumps(result.structured_content).encode()), tool
        assert row["duration_ms"] >= 0


async def test_02_mock_http_calls_counted_per_call(db_path, capsys):
    async with connect(db_path) as (client, _, requests):
        calls = await known_sequence(client)
        assert [row["mock_http_calls"] for row in call_rows(db_path)] == [1, 1, 0, 1, 0, 0]

        change_id = calls[3][2].structured_content["change_id"]
        code, _, err = approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
        assert code == 0, err
        applied = await client.call_tool("apply_change", {"change_id": change_id})
    assert applied.is_error is False, text(applied)

    rows = call_rows(db_path)
    assert (rows[-1]["tool"], rows[-1]["ok"], rows[-1]["mock_http_calls"]) == ("apply_change", 1, 1)
    assert sum(row["mock_http_calls"] for row in rows) == len(requests)  # what the httpx client really sent


async def test_03_cost_report_equals_sums_from_the_table(db_path):
    async with connect(db_path) as (client, _, _):
        await known_sequence(client)
        await client.call_tool("cost_report", {})
        report = await client.call_tool("cost_report", {})
    assert report.is_error is False, text(report)
    body = report.structured_content

    rows = call_rows(db_path)
    assert rows[-1]["tool"] == "cost_report"  # the second report's own row, written after it returned
    before = rows[:-1]
    tools, totals = expected_report(before)
    assert list(body["tools"]) == list(tools)  # first-call order
    for name, expected in tools.items():
        assert_numbers_equal(body["tools"][name], expected)
    assert_numbers_equal(body["totals"], totals)
    assert body["tools"]["cost_report"]["calls"] == 1  # the first report call is tracked too
    assert body["tenant"] == "acme"
    assert body["since"] == before[0]["at"]
    assert body["token_note"] == TOKEN_NOTE
    assert body["mock"] is True
    for row in rows:
        assert row["est_output_tokens"] == math.ceil(row["response_bytes"] / 4), row["id"]


async def test_04_cost_report_only_counts_this_tenant(db_path):
    mock_app = create_app()
    async with connect(db_path, "acme", mock_app) as (acme, _, _):
        await known_sequence(acme)
    async with connect(db_path, "emptyco", mock_app) as (emptyco, _, _):
        await emptyco.call_tool("list_settings", {})
        report = await emptyco.call_tool("cost_report", {})
    body = report.structured_content

    assert len(call_rows(db_path, "acme")) == 6  # acme's calls are in the table...
    emptyco_rows = call_rows(db_path, "emptyco")
    assert body["tenant"] == "emptyco"
    assert list(body["tools"]) == ["list_settings"]  # ...but not in emptyco's report
    assert body["totals"]["calls"] == 1
    assert body["since"] == emptyco_rows[0]["at"]


async def test_05_telemetry_fails_open(db_path, capsys, monkeypatch):
    def broken_insert(*args, **kwargs):
        raise sqlite3.OperationalError("simulated: tool_calls insert failed")

    monkeypatch.setattr(store, "record_tool_call", broken_insert)
    async with connect(db_path) as (client, mock_app, _):
        got = await client.call_tool("get_setting", {"key": KEY})
        got_err = capsys.readouterr().err
        proposed = await client.call_tool("propose_change", {"key": KEY, "value": 30})
        proposed_err = capsys.readouterr().err
        change_id = proposed.structured_content["change_id"]
        refused = await client.call_tool("apply_change", {"change_id": change_id})
        refused_err = capsys.readouterr().err
        setting = await mock_setting(mock_app)

    assert got.is_error is False, text(got)
    assert got.structured_content == {**setting, "mock": True}
    assert proposed.is_error is False, text(proposed)
    assert proposed.structured_content["status"] == "pending"
    assert refused.is_error is True
    assert "not approved" in text(refused)
    for err in (got_err, proposed_err, refused_err):
        lines = err.strip().splitlines()
        assert len(lines) == 1, err
        assert "tool_calls" in lines[0]

    assert call_rows(db_path) == []
    # Audit is untouched by the telemetry failure: the proposal and the refusal are both recorded.
    assert audit_events(db_path) == [("proposed", change_id), ("apply_refused", change_id)]
    assert raw_rows(db_path, "SELECT status FROM proposals") == [{"status": "pending"}]


async def test_06_tool_input_schemas_unchanged_by_tracking(db_path):
    async with connect(db_path) as (client, _, _):
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(tools) == set(SCHEMAS_BEFORE_M7) | {"cost_report"}
    for name, schema in SCHEMAS_BEFORE_M7.items():
        assert tools[name].input_schema == schema, name
    assert tools["cost_report"].input_schema == {"properties": {}, "title": "cost_reportArguments", "type": "object"}
