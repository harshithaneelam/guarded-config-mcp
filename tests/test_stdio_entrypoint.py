"""Tests for the stdio entrypoint, `python -m guarded_config.mcp_server` (M2c).

Each test starts a real subprocess with a timeout, so a hang fails the test.
No MOCK API is running: the server must still start and degrade cleanly.
"""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

pytestmark = pytest.mark.anyio

REPO_ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_SECONDS = 30
NOTHING_LISTENS_HERE = "http://127.0.0.1:9"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def run_entrypoint(env):
    return subprocess.run(
        [sys.executable, "-m", "guarded_config.mcp_server"],
        env=env,
        cwd=REPO_ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
    )


def git_or_unknown(*args):
    try:
        out = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def test_01_missing_tenant_exits_2():
    env = dict(os.environ)
    env.pop("GUARDED_TENANT_ID", None)
    result = run_entrypoint(env)
    assert result.returncode == 2
    assert "GUARDED_TENANT_ID" in result.stderr
    assert result.stdout == ""


def test_02_blank_tenant_exits_2():
    env = dict(os.environ)
    env["GUARDED_TENANT_ID"] = "   "
    result = run_entrypoint(env)
    assert result.returncode == 2
    assert "GUARDED_TENANT_ID" in result.stderr
    assert result.stdout == ""


async def test_03_stdio_server_starts_and_degrades_without_mock_api(tmp_path):
    env = dict(os.environ)
    env["GUARDED_TENANT_ID"] = "acme"
    env["GUARDED_MOCK_API_URL"] = NOTHING_LISTENS_HERE
    env["GUARDED_DB_PATH"] = str(tmp_path / "proposals.db")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "guarded_config.mcp_server"],
        env=env,
        cwd=REPO_ROOT,
    )
    commit = git_or_unknown("rev-parse", "HEAD")

    async with asyncio.timeout(TIMEOUT_SECONDS):
        async with Client(params) as client:
            tools = (await client.list_tools()).tools
            info = await client.call_tool("server_info", {})
            caps = await client.call_tool("capabilities", {})
            listed = await client.call_tool("list_settings", {})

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

    assert info.is_error is False
    assert info.structured_content["git_commit"] == (commit or "unknown")

    assert caps.is_error is False
    assert caps.structured_content["tenant"] == "acme"

    assert listed.is_error is True
    listed_text = " ".join(getattr(block, "text", "") for block in listed.content)
    assert "unreachable" in listed_text
    assert "Traceback" not in listed_text
