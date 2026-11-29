"""Tests for the append-only audit trail and rollback-as-a-proposal (M6).

The MCP server talks to the MOCK app through httpx (ASGI transport, in-memory, no network).
The approver CLI is called in-process through main(argv). Assertions read the systems of
record: the MOCK API's own GET and the SQLite store (proposals and audit_events tables).
"""

import json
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


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "proposals.db"


class PutRaises(httpx.AsyncBaseTransport):
    """GETs reach the MOCK app; every PUT fails as if the connection dropped."""

    def __init__(self, app):
        self.inner = httpx.ASGITransport(app=app)

    async def handle_async_request(self, request):
        if request.method == "PUT":
            raise httpx.ConnectError("connection dropped", request=request)
        return await self.inner.handle_async_request(request)


@asynccontextmanager
async def connect(db_path, tenant_id="acme", mock_app=None, transport=None):
    """Yield (mcp_client, mock_app, recorded_requests) for a server fixed to tenant_id."""
    from guarded_config.mcp_server.server import build_server

    mock_app = mock_app or create_app()
    requests = []

    async def record(request):
        requests.append((request.method, request.url.path))

    transport = transport or httpx.ASGITransport(app=mock_app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL, event_hooks={"request": [record]}) as http:
        server = build_server(http, tenant_id, db_path)
        async with Client(server, raise_exceptions=True) as client:
            yield client, mock_app, requests


async def mock_setting(mock_app, key=KEY, tenant_id="acme"):
    """The MOCK API's own view of one setting, read outside the MCP server."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_app), base_url=BASE_URL) as http:
        response = await http.get(f"/tenants/{tenant_id}/settings/{key}", headers={"X-Mock-Tenant": tenant_id})
    assert response.status_code == 200
    return response.json()


async def mock_put(mock_app, value, expected_version, key=KEY, tenant_id="acme"):
    """Change a setting directly on the MOCK API, as someone outside this server would."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_app), base_url=BASE_URL) as http:
        response = await http.put(
            f"/tenants/{tenant_id}/settings/{key}",
            headers={"X-Mock-Tenant": tenant_id},
            json={"value": value, "expected_version": expected_version},
        )
    assert response.status_code == 200
    return response.json()


def raw_rows(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def db_row(db_path, change_id):
    """One proposal row, read straight from SQLite."""
    (row,) = raw_rows(db_path, "SELECT * FROM proposals WHERE change_id = ?", (change_id,))
    return row


def db_events(db_path):
    """Every audit event, read straight from SQLite in id order, details parsed."""
    rows = raw_rows(db_path, "SELECT * FROM audit_events ORDER BY id")
    return [{**row, "details": json.loads(row["details"])} for row in rows]


def approver(capsys, db_path, tenant_id, *args):
    """Run the approver CLI in-process. Returns (exit_code, stdout, stderr)."""
    from guarded_config.approver.__main__ import main

    try:
        code = main(["--db", str(db_path), "--tenant", tenant_id, *args])
    except SystemExit as exit_:  # argparse exits on bad arguments
        code = exit_.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def puts(requests):
    return [path for method, path in requests if method == "PUT"]


def text(result):
    return " ".join(getattr(block, "text", "") for block in result.content)


async def propose(client, value=30, key=KEY):
    result = await client.call_tool("propose_change", {"key": key, "value": value})
    assert result.is_error is False, text(result)
    return result.structured_content["change_id"]


async def apply(client, change_id):
    return await client.call_tool("apply_change", {"change_id": change_id})


async def rollback(client, change_id):
    return await client.call_tool("propose_rollback", {"change_id": change_id})


async def applied_change(client, capsys, db_path, value=30, tenant_id="acme"):
    """Propose, approve (CLI) and apply one change; return its change_id."""
    change_id = await propose(client, value)
    code, _, err = approver(capsys, db_path, tenant_id, "approve", change_id, "--as", "hr-lead")
    assert code == 0, err
    result = await apply(client, change_id)
    assert result.is_error is False, text(result)
    return change_id


async def test_01_lifecycle_events_in_order_and_match_the_proposal(db_path, capsys):
    async with connect(db_path) as (client, _, _):
        change_id = await applied_change(client, capsys, db_path)

    events = db_events(db_path)
    assert [(e["event"], e["actor"], e["change_id"], e["tenant"]) for e in events] == [
        ("proposed", "agent", change_id, "acme"),
        ("approved", "hr-lead", change_id, "acme"),
        ("apply_started", "agent", change_id, "acme"),
        ("applied", "agent", change_id, "acme"),
    ]
    assert [e["id"] for e in events] == sorted(e["id"] for e in events)
    proposed, approved, started, applied = events
    row = db_row(db_path, change_id)

    assert proposed["at"] == row["created_at"]
    assert proposed["details"] == {"key": KEY, "from": 24, "base_version": 1, "to": 30, "rollback_of": None}
    assert approved["at"] == row["decided_at"]
    assert approved["actor"] == row["decided_by"]
    assert started["details"] == {}
    assert applied["at"] == row["applied_at"]
    assert applied["details"] == {"key": KEY, "from": 24, "to": 30, "version": 2}
    assert row["applied_version"] == 2


async def test_02_apply_while_pending_records_apply_refused(db_path):
    async with connect(db_path) as (client, mock_app, requests):
        change_id = await propose(client)
        result = await apply(client, change_id)
        setting = await mock_setting(mock_app)
    assert result.is_error is True
    assert puts(requests) == []
    assert setting == {"key": KEY, "value": 24, "version": 1}
    assert db_row(db_path, change_id)["status"] == "pending"

    last = db_events(db_path)[-1]
    assert (last["event"], last["actor"], last["change_id"]) == ("apply_refused", "agent", change_id)
    assert "not approved" in last["details"]["reason"]


async def test_03_refused_proposals_are_recorded(db_path):
    async with connect(db_path) as (client, _, requests):
        out_of_scope = await client.call_tool("propose_change", {"key": "payroll.bank_account", "value": "x"})
        invalid = await client.call_tool("propose_change", {"key": KEY, "value": 61})
    assert out_of_scope.is_error is True
    assert invalid.is_error is True
    assert puts(requests) == []
    assert raw_rows(db_path, "SELECT * FROM proposals") == []

    scope_event, invalid_event = db_events(db_path)
    assert (scope_event["event"], scope_event["change_id"], scope_event["tenant"]) == ("propose_refused", None, "acme")
    assert scope_event["details"]["key"] == "payroll.bank_account"
    assert "out of scope" in scope_event["details"]["reason"]
    assert (invalid_event["event"], invalid_event["change_id"]) == ("propose_refused", None)
    assert invalid_event["details"]["key"] == KEY
    assert "invalid value" in invalid_event["details"]["reason"]
    for event in (scope_event, invalid_event):
        assert set(event["details"]) == {"key", "reason"}  # no setting values in a refusal


async def test_04a_stale_apply_records_apply_failed(db_path, capsys):
    async with connect(db_path) as (client, mock_app, _):
        change_id = await propose(client)
        await mock_put(mock_app, 40, expected_version=1)  # someone else: version 2
        approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
        result = await apply(client, change_id)
    assert result.is_error is True
    row = db_row(db_path, change_id)
    assert row["status"] == "failed"

    last = db_events(db_path)[-1]
    assert (last["event"], last["actor"], last["change_id"]) == ("apply_failed", "agent", change_id)
    assert last["details"]["reason"] == row["failure_reason"]
    assert "stale" in last["details"]["reason"]


async def test_04b_lost_put_records_apply_outcome_unknown(db_path, capsys):
    mock_app = create_app()
    async with connect(db_path, mock_app=mock_app, transport=PutRaises(mock_app)) as (client, _, requests):
        change_id = await propose(client)
        approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
        result = await apply(client, change_id)
    assert result.is_error is True
    assert len(puts(requests)) == 1
    assert db_row(db_path, change_id)["status"] == "applying"

    last = db_events(db_path)[-1]
    assert (last["event"], last["actor"], last["change_id"]) == ("apply_outcome_unknown", "agent", change_id)


async def test_05_audit_events_are_append_only(db_path, capsys):
    async with connect(db_path) as (client, _, _):
        await applied_change(client, capsys, db_path)
    before = raw_rows(db_path, "SELECT * FROM audit_events ORDER BY id")
    assert len(before) == 4

    conn = sqlite3.connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            with conn:
                conn.execute("UPDATE audit_events SET actor = 'someone-else'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            with conn:
                conn.execute("DELETE FROM audit_events")
    finally:
        conn.close()
    assert raw_rows(db_path, "SELECT * FROM audit_events ORDER BY id") == before


def test_06_decide_and_its_audit_event_are_one_transaction(db_path, monkeypatch):
    store.init_db(db_path)
    change_id = store.create_proposal(db_path, "acme", KEY, 24, 1, 30)["change_id"]
    before = db_events(db_path)

    real_insert = store.insert_event

    def insert_bad_event(conn, **event):
        real_insert(conn, **{**event, "event": "not-an-event"})  # fails the CHECK constraint

    monkeypatch.setattr(store, "insert_event", insert_bad_event)
    with pytest.raises(sqlite3.IntegrityError):
        store.decide(db_path, "acme", change_id, "approved", "hr-lead")

    row = db_row(db_path, change_id)
    assert row["status"] == "pending"
    assert row["decided_by"] is None
    assert db_events(db_path) == before


async def test_07_history_only_holds_this_tenants_events(db_path, capsys):
    mock_app = create_app()
    async with connect(db_path, "acme", mock_app) as (acme, _, _):
        change_id = await propose(acme)
    # An event of another tenant that carries the same change_id must never show in acme's history.
    store.record_event(db_path, "emptyco", change_id, "apply_refused", "agent", {"reason": "planted"})

    async with connect(db_path, "emptyco", mock_app) as (emptyco, _, requests):
        other_get = await emptyco.call_tool("get_proposal", {"change_id": change_id})
        other_apply = await apply(emptyco, change_id)
    assert other_get.is_error is True
    assert "no proposal" in text(other_get)
    assert other_apply.is_error is True
    assert puts(requests) == []

    async with connect(db_path, "acme", mock_app) as (acme, _, _):
        fetched = await acme.call_tool("get_proposal", {"change_id": change_id})
    assert fetched.is_error is False
    history = fetched.structured_content["history"]
    assert [(e["event"], e["tenant"], e["change_id"]) for e in history] == [("proposed", "acme", change_id)]

    refused = [e for e in db_events(db_path) if e["tenant"] == "emptyco" and e["details"].get("reason") != "planted"]
    assert [(e["event"], e["change_id"]) for e in refused] == [("apply_refused", None)]


async def test_08_rollback_is_a_pending_proposal_then_applies(db_path, capsys):
    async with connect(db_path) as (client, mock_app, requests):
        original = await applied_change(client, capsys, db_path)  # 24 -> 30, version 2
        assert len(puts(requests)) == 1
        result = await rollback(client, original)
        assert result.is_error is False, text(result)
        assert len(puts(requests)) == 1  # proposing a rollback sends no PUT
        assert await mock_setting(mock_app) == {"key": KEY, "value": 30, "version": 2}

        rollback_id = result.structured_content["change_id"]
        row = db_row(db_path, rollback_id)
        assert row["status"] == "pending"
        assert row["key"] == KEY
        assert json.loads(row["old_value"]) == 30
        assert row["base_version"] == 2
        assert json.loads(row["new_value"]) == 24
        assert row["rollback_of"] == original
        last = db_events(db_path)[-1]
        assert (last["event"], last["change_id"]) == ("proposed", rollback_id)
        assert last["details"]["rollback_of"] == original

        approver(capsys, db_path, "acme", "approve", rollback_id, "--as", "hr-lead")
        applied = await apply(client, rollback_id)
        setting = await mock_setting(mock_app)
    assert applied.is_error is False, text(applied)
    assert setting == {"key": KEY, "value": 24, "version": 3}
    assert db_row(db_path, rollback_id)["status"] == "applied"
    assert db_row(db_path, rollback_id)["applied_version"] == 3


async def test_09_rollback_is_refused_when_it_cannot_apply(db_path, capsys):
    mock_app = create_app()
    async with connect(db_path, "acme", mock_app) as (acme, _, acme_requests):
        pending = await propose(acme)
        on_pending = await rollback(acme, pending)
    async with connect(db_path, "emptyco", mock_app) as (emptyco, _, emptyco_requests):
        created = await applied_change(emptyco, capsys, db_path, tenant_id="emptyco")  # unset -> 30
        on_created = await rollback(emptyco, created)
    async with connect(db_path, "acme", mock_app) as (acme, _, _):
        acme_applied = await applied_change(acme, capsys, db_path)
    async with connect(db_path, "emptyco", mock_app) as (emptyco, _, other_requests):
        on_other_tenant = await rollback(emptyco, acme_applied)

    assert on_pending.is_error is True
    assert "not applied" in text(on_pending)
    assert on_created.is_error is True
    assert "new setting" in text(on_created) and "delete" in text(on_created)
    assert on_other_tenant.is_error is True
    assert "no proposal" in text(on_other_tenant)

    assert puts(acme_requests) == []
    assert len(puts(emptyco_requests)) == 1  # only the apply of the created setting
    assert puts(other_requests) == []
    assert raw_rows(db_path, "SELECT * FROM proposals WHERE rollback_of IS NOT NULL") == []
    assert len(raw_rows(db_path, "SELECT * FROM proposals")) == 3


async def test_10_rollback_after_someone_else_edited_fails_stale(db_path, capsys):
    async with connect(db_path) as (client, mock_app, _):
        original = await applied_change(client, capsys, db_path)  # 24 -> 30, version 2
        await mock_put(mock_app, 35, expected_version=2)  # someone else: version 3
        result = await rollback(client, original)
        assert result.is_error is False, text(result)
        rollback_id = result.structured_content["change_id"]
        approver(capsys, db_path, "acme", "approve", rollback_id, "--as", "hr-lead")
        applied = await apply(client, rollback_id)
        setting = await mock_setting(mock_app)
    assert applied.is_error is True
    assert "stale" in text(applied)
    assert setting == {"key": KEY, "value": 35, "version": 3}
    assert db_row(db_path, rollback_id)["status"] == "failed"


async def test_11_cli_audit_and_no_tool_can_approve_or_reject(db_path, capsys):
    async with connect(db_path) as (client, _, _):
        change_id = await applied_change(client, capsys, db_path)
        tools = (await client.list_tools()).tools

    code, out, _ = approver(capsys, db_path, "acme", "audit")
    assert code == 0
    lines = out.strip().splitlines()
    assert len(lines) == 4
    expected = [("proposed", "agent"), ("approved", "hr-lead"), ("apply_started", "agent"), ("applied", "agent")]
    for line, (event, actor) in zip(lines, expected):
        assert event in line and actor in line and change_id in line

    code, out, _ = approver(capsys, db_path, "acme", "audit", "--change-id", change_id)
    assert code == 0
    assert len(out.strip().splitlines()) == 4
    code, out, _ = approver(capsys, db_path, "emptyco", "audit")
    assert code == 0
    assert change_id not in out

    assert {tool.name for tool in tools} == {
        "list_settings",
        "get_setting",
        "capabilities",
        "server_info",
        "propose_change",
        "get_proposal",
        "apply_change",
        "propose_rollback",
        "cost_report",
    }
    for tool in tools:
        names = [tool.name, *tool.input_schema.get("properties", {})]
        assert not [n for n in names if "approve" in n.lower() or "reject" in n.lower()], tool.name


async def test_12_cli_decide_refusals_are_recorded_with_the_deciders_name(db_path, capsys):
    async with connect(db_path) as (client, _, _):
        change_id = await propose(client)
    approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
    second, _, _ = approver(capsys, db_path, "acme", "reject", change_id, "--as", "late-reviewer")
    unknown, _, _ = approver(capsys, db_path, "acme", "approve", "no-such-id", "--as", "hr-lead")
    assert (second, unknown) == (1, 1)
    assert db_row(db_path, change_id)["status"] == "approved"

    *_, late, missing = db_events(db_path)
    assert (late["event"], late["actor"], late["change_id"]) == ("decide_refused", "late-reviewer", change_id)
    assert "approved" in late["details"]["reason"]
    assert (missing["event"], missing["actor"], missing["change_id"]) == ("decide_refused", "hr-lead", None)


def test_13_claim_records_apply_started_and_a_crash_after_it_leaves_applying(db_path):
    store.init_db(db_path)
    change_id = store.create_proposal(db_path, "acme", KEY, 24, 1, 30)["change_id"]
    assert store.decide(db_path, "acme", change_id, "approved", "hr-lead")

    # Simulated crash: only the claim runs; apply_change never gets to its PUT or its outcome event.
    assert store.claim_for_apply(db_path, "acme", change_id) is True

    assert [(e["event"], e["actor"], e["change_id"]) for e in db_events(db_path)] == [
        ("proposed", "agent", change_id),
        ("approved", "hr-lead", change_id),
        ("apply_started", "agent", change_id),
    ]
    assert db_row(db_path, change_id)["status"] == "applying"


def test_14_claim_and_its_apply_started_event_are_one_transaction(db_path, monkeypatch):
    store.init_db(db_path)
    change_id = store.create_proposal(db_path, "acme", KEY, 24, 1, 30)["change_id"]
    assert store.decide(db_path, "acme", change_id, "approved", "hr-lead")
    before = db_events(db_path)

    real_insert = store.insert_event

    def insert_bad_event(conn, **event):
        real_insert(conn, **{**event, "event": "not-an-event"})  # fails the CHECK constraint

    monkeypatch.setattr(store, "insert_event", insert_bad_event)
    with pytest.raises(sqlite3.IntegrityError):
        store.claim_for_apply(db_path, "acme", change_id)

    assert db_row(db_path, change_id)["status"] == "approved"  # the claim did not happen
    assert db_events(db_path) == before
