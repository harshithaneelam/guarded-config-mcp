"""Tests for out-of-band human approval (M4): the approver CLI and apply_change.

The MCP server talks to the MOCK app through httpx (ASGI transport, in-memory, no network).
The approver CLI is called in-process through main(argv), plus one real subprocess test.
Assertions read the systems of record: the MOCK API's own GET and the SQLite store.
"""

import sqlite3
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from mcp import Client

from guarded_config.mock_api.app import create_app

pytestmark = pytest.mark.anyio

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_URL = "http://mock-api"
KEY = "leave.annual_days"  # acme starts at value 24, version 1 (MOCK default seed)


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


def db_row(db_path, change_id):
    """One proposal row, read straight from SQLite."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM proposals WHERE change_id = ?", (change_id,)).fetchone()
    finally:
        conn.close()
    return dict(row)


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
    assert result.is_error is False
    return result.structured_content["change_id"]


async def apply(client, change_id):
    return await client.call_tool("apply_change", {"change_id": change_id})


async def test_01_unapproved_proposal_is_not_applied(db_path):
    async with connect(db_path) as (client, mock_app, requests):
        change_id = await propose(client)
        result = await apply(client, change_id)
        setting = await mock_setting(mock_app)
    assert result.is_error is True
    assert "not approved" in text(result)
    assert puts(requests) == []
    assert setting == {"key": KEY, "value": 24, "version": 1}
    assert db_row(db_path, change_id)["status"] == "pending"


async def test_02_approved_proposal_is_applied_once(db_path, capsys):
    async with connect(db_path) as (client, mock_app, requests):
        change_id = await propose(client)
        code, out, _ = approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
        approved = db_row(db_path, change_id)
        result = await apply(client, change_id)
        setting = await mock_setting(mock_app)

    assert code == 0
    assert KEY in out and "24" in out and "30" in out
    assert approved["status"] == "approved"
    assert approved["decided_by"] == "hr-lead"
    assert approved["decided_at"]

    assert result.is_error is False
    assert result.structured_content["status"] == "applied"
    assert setting == {"key": KEY, "value": 30, "version": 2}
    row = db_row(db_path, change_id)
    assert row["status"] == "applied"
    assert row["applied_version"] == 2
    assert row["applied_at"]
    assert len(puts(requests)) == 1


async def test_03_applying_twice_is_refused(db_path, capsys):
    async with connect(db_path) as (client, mock_app, requests):
        change_id = await propose(client)
        approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
        first = await apply(client, change_id)
        second = await apply(client, change_id)
        setting = await mock_setting(mock_app)
    assert first.is_error is False
    assert second.is_error is True
    assert "already applied" in text(second)
    assert len(puts(requests)) == 1
    assert setting == {"key": KEY, "value": 30, "version": 2}


async def test_04_rejected_proposal_is_not_applied(db_path, capsys):
    async with connect(db_path) as (client, mock_app, requests):
        change_id = await propose(client)
        code, _, _ = approver(capsys, db_path, "acme", "reject", change_id, "--as", "hr-lead", "--reason", "too high")
        result = await apply(client, change_id)
        setting = await mock_setting(mock_app)
    assert code == 0
    assert result.is_error is True
    assert "rejected" in text(result)
    assert puts(requests) == []
    assert setting["value"] == 24
    row = db_row(db_path, change_id)
    assert row["status"] == "rejected"
    assert row["decision_reason"] == "too high"


async def test_05_second_decision_is_refused(db_path, capsys):
    async with connect(db_path) as (client, _, _):
        change_id = await propose(client)
    first, _, _ = approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
    second, _, err = approver(capsys, db_path, "acme", "approve", change_id, "--as", "someone-else")
    assert first == 0
    assert second == 1
    assert err.strip()
    assert db_row(db_path, change_id)["decided_by"] == "hr-lead"


async def test_06_blank_approver_name_is_refused(db_path, capsys):
    async with connect(db_path) as (client, _, _):
        change_id = await propose(client)
    code, _, err = approver(capsys, db_path, "acme", "approve", change_id, "--as", "   ")
    assert code in (1, 2)
    assert "--as" in err
    row = db_row(db_path, change_id)
    assert row["status"] == "pending"
    assert row["decided_by"] is None


async def test_07_other_tenant_cannot_approve_or_apply(db_path, capsys):
    mock_app = create_app()
    async with connect(db_path, "acme", mock_app) as (acme, _, _):
        change_id = await propose(acme)

    code, _, err = approver(capsys, db_path, "emptyco", "approve", change_id, "--as", "hr-lead")
    assert code == 1
    assert err.strip()
    assert db_row(db_path, change_id)["status"] == "pending"

    approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
    async with connect(db_path, "emptyco", mock_app) as (emptyco, _, requests):
        result = await apply(emptyco, change_id)
    assert result.is_error is True
    assert "no proposal" in text(result)
    assert puts(requests) == []
    assert db_row(db_path, change_id)["status"] == "approved"
    assert (await mock_setting(mock_app))["value"] == 24


async def test_08_stale_proposal_fails_and_keeps_the_newer_value(db_path, capsys):
    async with connect(db_path) as (client, mock_app, _):
        change_id = await propose(client)  # base version 1
        await mock_put(mock_app, 40, expected_version=1)  # someone else changes it: version 2
        approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
        result = await apply(client, change_id)
        setting = await mock_setting(mock_app)
    assert result.is_error is True
    assert "stale" in text(result) and "propose" in text(result)
    row = db_row(db_path, change_id)
    assert row["status"] == "failed"
    assert "stale" in row["failure_reason"]
    assert setting == {"key": KEY, "value": 40, "version": 2}


async def test_09_lost_put_leaves_applying_and_is_not_retried(db_path, capsys):
    mock_app = create_app()
    async with connect(db_path, mock_app=mock_app, transport=PutRaises(mock_app)) as (client, _, requests):
        change_id = await propose(client)
        approver(capsys, db_path, "acme", "approve", change_id, "--as", "hr-lead")
        first = await apply(client, change_id)
        second = await apply(client, change_id)
    assert first.is_error is True
    assert "outcome unknown" in text(first)
    assert db_row(db_path, change_id)["status"] == "applying"
    assert second.is_error is True
    assert "in progress or outcome unknown" in text(second)
    assert len(puts(requests)) == 1


async def test_10_no_tool_can_approve_or_reject(db_path):
    async with connect(db_path) as (client, _, _):
        tools = (await client.list_tools()).tools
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


def test_11_cli_lists_pending_proposal_in_a_subprocess(db_path):
    from guarded_config.mcp_server import store

    store.init_db(db_path)
    proposal = store.create_proposal(db_path, "acme", KEY, 24, 1, 30)
    result = subprocess.run(
        [sys.executable, "-m", "guarded_config.approver", "--db", str(db_path), "--tenant", "acme", "list"],
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert proposal["change_id"] in result.stdout


@pytest.mark.parametrize("command,new_status", [("approve", "approved"), ("reject", "rejected")])
async def test_12_cli_prints_the_status_after_the_decision(db_path, capsys, command, new_status):
    async with connect(db_path) as (client, _, _):
        change_id = await propose(client)
    code, out, _ = approver(capsys, db_path, "acme", command, change_id, "--as", "hr-lead")
    assert code == 0
    assert db_row(db_path, change_id)["status"] == new_status
    assert f"status:    {new_status}" in out
    assert "pending" not in out
