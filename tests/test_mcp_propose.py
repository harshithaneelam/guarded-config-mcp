"""Tests for dry-run proposals (M3): propose_change and get_proposal.

The MCP server talks to the MOCK app through httpx.ASGITransport (in-memory, no network).
Expected values come from the systems of record: the MOCK API's own GET, and the SQLite
proposal store read directly with sqlite3.
"""

import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
import pytest
from mcp import Client

from guarded_config.mock_api.app import VALIDATORS, create_app

pytestmark = pytest.mark.anyio

BASE_URL = "http://mock-api"
ACME_ANNUAL_DAYS = {"value": 24, "version": 1}  # from the MOCK's default seed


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

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_app), base_url=BASE_URL, event_hooks={"request": [record]}
    ) as http:
        server = build_server(http, tenant_id, db_path)
        async with Client(server, raise_exceptions=True) as client:
            yield client, mock_app, requests


async def mock_list(mock_app, tenant_id):
    """The MOCK API's own full settings list, read outside the MCP server."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_app), base_url=BASE_URL) as http:
        response = await http.get(f"/tenants/{tenant_id}/settings", headers={"X-Mock-Tenant": tenant_id})
    assert response.status_code == 200
    return response.json()


def db_rows(db_path):
    """Every proposal row, read straight from SQLite."""
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = [dict(row) for row in conn.execute("SELECT * FROM proposals")]
    conn.close()
    return rows


def result_text(result):
    return " ".join(getattr(block, "text", "") for block in result.content)


async def propose(client, key, value):
    return await client.call_tool("propose_change", {"key": key, "value": value})


async def test_01_propose_records_pending_and_changes_nothing(db_path):
    async with connect(db_path) as (client, mock_app, requests):
        before = await mock_list(mock_app, "acme")
        result = await propose(client, "leave.annual_days", 30)
        after = await mock_list(mock_app, "acme")

    assert result.is_error is False
    proposal = result.structured_content
    assert proposal["status"] == "pending"
    assert proposal["key"] == "leave.annual_days"
    assert proposal["from"] == ACME_ANNUAL_DAYS
    assert proposal["to"] == {"value": 30}
    assert proposal["applied"] is False
    assert proposal["mock"] is True
    assert "Nothing was changed" in proposal["next_step"]

    assert after == before
    methods = [method for method, _ in requests]
    assert methods and all(method == "GET" for method in methods)


async def test_02_proposal_row_is_stored(db_path):
    async with connect(db_path) as (client, _, _):
        result = await propose(client, "leave.annual_days", 30)

    rows = db_rows(db_path)
    assert len(rows) == 1
    row = rows[0]
    assert row["change_id"] == result.structured_content["change_id"]
    assert row["tenant"] == "acme"
    assert row["key"] == "leave.annual_days"
    assert row["status"] == "pending"
    assert row["base_version"] == 1
    assert json.loads(row["old_value"]) == 24
    assert json.loads(row["new_value"]) == 30
    assert datetime.fromisoformat(row["created_at"]).utcoffset().total_seconds() == 0


async def test_03_out_of_scope_key_is_refused_without_http_or_rows(db_path):
    async with connect(db_path) as (client, _, requests):
        result = await propose(client, "payroll.bank_account", "XX-1234")
    assert result.is_error is True
    assert "out of scope" in result_text(result)
    assert requests == []
    assert db_rows(db_path) == []


@pytest.mark.parametrize(
    "key,value",
    [
        pytest.param("leave.annual_days", 61, id="annual_days-61"),
        pytest.param("leave.annual_days", True, id="annual_days-true"),
        pytest.param("leave.annual_days", "24", id="annual_days-str"),
        pytest.param("approvals.chain", ["  ", "hr"], id="chain-whitespace-name"),
    ],
)
async def test_04_invalid_value_is_refused_without_http_or_rows(db_path, key, value):
    async with connect(db_path) as (client, _, requests):
        result = await propose(client, key, value)
    assert result.is_error is True
    assert "invalid value" in result_text(result)
    assert requests == []
    assert db_rows(db_path) == []


async def test_05_same_value_is_no_change_and_stores_nothing(db_path):
    async with connect(db_path) as (client, _, _):
        result = await propose(client, "leave.annual_days", 24)
    assert result.is_error is False
    assert result.structured_content == {
        "status": "no_change",
        "key": "leave.annual_days",
        "current": ACME_ANNUAL_DAYS,
        "mock": True,
    }
    assert db_rows(db_path) == []


async def test_06_unset_key_proposal_starts_from_version_0(db_path):
    async with connect(db_path, tenant_id="emptyco") as (client, _, _):
        result = await propose(client, "leave.annual_days", 10)
    assert result.is_error is False
    assert result.structured_content["status"] == "pending"
    assert result.structured_content["from"] == {"value": None, "version": 0}
    row = db_rows(db_path)[0]
    assert row["tenant"] == "emptyco"
    assert row["old_value"] is None
    assert row["base_version"] == 0


async def test_07_get_proposal_returns_the_stored_proposal(db_path):
    async with connect(db_path) as (client, _, _):
        proposed = await propose(client, "leave.annual_days", 30)
        fetched = await client.call_tool("get_proposal", {"change_id": proposed.structured_content["change_id"]})

    row = db_rows(db_path)[0]
    stored = {**row, "old_value": json.loads(row["old_value"]), "new_value": json.loads(row["new_value"])}
    assert fetched.is_error is False
    content = dict(fetched.structured_content)
    history = content.pop("history")  # since M6; covered in tests/test_audit.py
    assert content == {**stored, "mock": True}
    assert [(event["event"], event["change_id"]) for event in history] == [("proposed", row["change_id"])]


async def test_08_other_tenant_cannot_see_the_proposal(db_path):
    mock_app = create_app()
    async with connect(db_path, "acme", mock_app) as (acme, _, _):
        proposed = await propose(acme, "leave.annual_days", 30)
    change_id = proposed.structured_content["change_id"]
    missing_id = "0" * 32

    async with connect(db_path, "emptyco", mock_app) as (emptyco, _, _):
        other = await emptyco.call_tool("get_proposal", {"change_id": change_id})
        missing = await emptyco.call_tool("get_proposal", {"change_id": missing_id})

    assert other.is_error is True
    text = result_text(other).replace(change_id, "<id>")  # the id is echoed; check the rest
    assert "no proposal" in text
    assert "leave.annual_days" not in text
    assert "30" not in text and "24" not in text
    # Same answer as for an id that exists nowhere, so existence elsewhere isn't revealed.
    assert text == result_text(missing).replace(missing_id, "<id>")


SAMPLES = {
    "leave.annual_days": [0, 1, 24, 60, -1, 61, 1000, True, False, "24", "", 24.0, 24.5, None, [24], {}],
    "payroll.cutoff_day": [1, 15, 28, 0, 29, -5, True, False, "1", 1.0, None, [1]],
    "approvals.chain": [
        ["manager"],
        ["manager", "hr"],
        ["a", "b", "c", "d", "e"],
        ["a", "b", "c", "d", "e", "f"],
        [],
        ["a", "a"],
        ["", "hr"],
        ["  ", "hr"],
        ["\t", "hr"],
        [" hr ", "hr"],
        ["hr", None],
        [1, 2],
        [True],
        "manager",
        None,
        True,
        {"a": 1},
    ],
}
DRIFT_CASES = [
    pytest.param(key, value, id=f"{key}-{value!r}") for key, values in SAMPLES.items() for value in values
]


def test_09_drift_sample_keys_cover_every_rule():
    from guarded_config.mcp_server.server import MANIFEST

    assert set(SAMPLES) == set(MANIFEST) == set(VALIDATORS)


@pytest.mark.parametrize("key,value", DRIFT_CASES)
def test_09_drift_server_rules_match_mock_rules(key, value):
    from guarded_config.mcp_server.server import MANIFEST

    assert MANIFEST[key]["validate"](value) == VALIDATORS[key](value)


async def test_10_tool_names_have_no_approve_or_reject(db_path):
    # apply_change exists since M4; approving and rejecting stay out of MCP (decision 0002).
    async with connect(db_path) as (client, _, _):
        names = {tool.name for tool in (await client.list_tools()).tools}
    assert names == {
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
    assert not [name for name in names if "approve" in name or "reject" in name]
