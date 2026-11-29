"""Tests for the read-only MCP tools (M2) over the MOCK SaaS configuration API.

The MCP server talks to the MOCK app through httpx.ASGITransport (in-memory, no network),
and the tests talk to the MCP server through the SDK's in-memory Client.
Expected values come from the MOCK API itself (the system of record), not from the tools.
"""

import importlib.metadata
import json
import subprocess
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from mcp import Client

import guarded_config
from guarded_config.mock_api.app import VALIDATORS, create_app, default_seed

pytestmark = pytest.mark.anyio

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_URL = "http://mock-api"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@asynccontextmanager
async def connect(tenant_id="acme", transport=None, seed=None):
    """Yield (mcp_client, mock_app, recorded_requests) for a server fixed to tenant_id."""
    # Imported here so each test reports its own failure while server.py does not exist yet.
    from guarded_config.mcp_server.server import build_server

    mock_app = create_app(seed)
    requests = []

    async def record(request):
        requests.append((request.method, request.url.path, request.headers.get("X-Mock-Tenant")))

    transport = transport or httpx.ASGITransport(app=mock_app)
    with tempfile.TemporaryDirectory() as tmp_dir:
        async with httpx.AsyncClient(
            transport=transport, base_url=BASE_URL, event_hooks={"request": [record]}
        ) as http:
            server = build_server(http, tenant_id, Path(tmp_dir) / "proposals.db")
            async with Client(server, raise_exceptions=True) as client:
                yield client, mock_app, requests


async def mock_get(mock_app, path, tenant_id):
    """Read straight from the MOCK API, outside the MCP server (and outside the recorder)."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_app), base_url=BASE_URL) as http:
        response = await http.get(path, headers={"X-Mock-Tenant": tenant_id})
    assert response.status_code == 200
    return response.json()


def error_text(result):
    return " ".join(block.text for block in result.content)


async def test_01_read_tools_are_listed():
    # The exact full tool set is asserted in test_mcp_propose.py (test 10).
    async with connect() as (client, _, _):
        tools = (await client.list_tools()).tools
    assert {"list_settings", "get_setting", "capabilities", "server_info"} <= {tool.name for tool in tools}


async def test_02_no_tool_takes_a_tenant_argument():
    async with connect() as (client, _, _):
        tools = (await client.list_tools()).tools
    for tool in tools:
        properties = tool.input_schema.get("properties", {})
        assert not [name for name in properties if "tenant" in name.lower()], tool.name


async def test_03_list_settings_matches_mock_api():
    from guarded_config.mcp_server.server import MANIFEST

    async with connect() as (client, mock_app, _):
        result = await client.call_tool("list_settings", {})
        mock_list = await mock_get(mock_app, "/tenants/acme/settings", "acme")
    expected = [setting for setting in mock_list if setting["key"] in MANIFEST]
    assert len(expected) == 3
    assert result.is_error is False
    assert result.structured_content == {
        "tenant": "acme",
        "count": 3,
        "settings": expected,
        "mock": True,
    }


async def test_04_list_settings_for_empty_tenant_is_not_an_error():
    async with connect("emptyco") as (client, _, _):
        result = await client.call_tool("list_settings", {})
    assert result.is_error is False
    assert result.structured_content == {"tenant": "emptyco", "count": 0, "settings": [], "mock": True}


async def test_05_get_setting_matches_mock_api():
    async with connect() as (client, mock_app, _):
        result = await client.call_tool("get_setting", {"key": "payroll.cutoff_day"})
        expected = await mock_get(mock_app, "/tenants/acme/settings/payroll.cutoff_day", "acme")
    assert result.is_error is False
    assert result.structured_content == {**expected, "mock": True}


async def test_06_get_setting_not_set_is_a_readable_error():
    async with connect("emptyco") as (client, _, _):
        result = await client.call_tool("get_setting", {"key": "leave.annual_days"})
    assert result.is_error is True
    assert "not set" in error_text(result)


async def test_07_out_of_scope_key_is_refused_without_calling_mock_api():
    async with connect() as (client, _, requests):
        result = await client.call_tool("get_setting", {"key": "payroll.bank_account"})
    assert result.is_error is True
    assert "out of scope" in error_text(result)
    assert requests == []


async def test_08_capabilities_match_mock_api_keys():
    async with connect() as (client, _, _):
        result = await client.call_tool("capabilities", {})
    caps = result.structured_content
    assert result.is_error is False
    assert caps["mock"] is True
    assert caps["tenant"] == "acme"
    assert caps["write"] == [
        {"tool": "propose_change", "effect": "dry-run: records a pending proposal; changes nothing"},
        {"tool": "apply_change", "effect": "applies only a proposal a human approved; once"},
        {
            "tool": "propose_rollback",
            "effect": "dry-run: proposes undoing an applied change; needs approval like any change",
        },
    ]
    assert {entry["key"] for entry in caps["read"] if "key" in entry} == set(VALIDATORS)
    assert caps["read"][-1] == {
        "tool": "cost_report",
        "effect": "per-tool call counts, latency and bytes; token counts are estimates",
    }


def git_or_unknown(*args):
    try:
        out = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


async def test_09_server_info_reports_the_running_build():
    commit = git_or_unknown("rev-parse", "HEAD")
    async with connect() as (client, _, _):
        result = await client.call_tool("server_info", {})
    info = result.structured_content
    assert result.is_error is False
    assert info["git_commit"] == (commit or "unknown")
    assert info["mcp_sdk_version"] == importlib.metadata.version("mcp")
    assert info["version"] == guarded_config.__version__
    assert info["mock"] is True


async def test_10_unreachable_mock_api_is_a_readable_error():
    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)

    async with connect(transport=httpx.MockTransport(refuse)) as (client, _, _):
        result = await client.call_tool("list_settings", {})
    assert result.is_error is True
    assert "unreachable" in error_text(result)
    assert "Traceback" not in error_text(result)


async def test_11_every_request_uses_the_fixed_tenant():
    async with connect() as (client, _, requests):
        await client.call_tool("list_settings", {})
        await client.call_tool("get_setting", {"key": "leave.annual_days"})
        await client.call_tool("capabilities", {})
        await client.call_tool("server_info", {})
    assert requests  # the read tools did reach the MOCK API
    for method, path, tenant_header in requests:
        assert tenant_header == "acme"
        assert path.startswith("/tenants/acme/")


async def test_12_list_settings_only_returns_manifest_keys():
    seed = default_seed()
    seed["acme"]["payroll.bank_account"] = {"value": "XX-1234", "version": 1}
    async with connect(seed=seed) as (client, _, _):
        result = await client.call_tool("list_settings", {})
    assert result.is_error is False
    listed = result.structured_content
    assert listed["mock"] is True
    assert listed["count"] == 3
    assert {setting["key"] for setting in listed["settings"]} == {
        "leave.annual_days",
        "payroll.cutoff_day",
        "approvals.chain",
    }
    assert "XX-1234" not in json.dumps(result.structured_content)
    assert "XX-1234" not in " ".join(getattr(block, "text", "") for block in result.content)


async def test_13_server_info_reports_dirty_state():
    status = git_or_unknown("status", "--porcelain")
    expected = "unknown" if status is None else status != ""
    async with connect() as (client, _, _):
        result = await client.call_tool("server_info", {})
    assert result.is_error is False
    assert result.structured_content["git_dirty"] == expected
