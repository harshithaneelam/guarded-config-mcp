"""Guarded MCP server over the MOCK SaaS configuration API: read-only tools (M2).

The tenant is fixed when the server is built; no tool takes a tenant argument.
The MOCK API is reached only over the injected httpx client (decision 0005), so this
module never imports guarded_config.mock_api.
"""

import importlib.metadata
import subprocess
from pathlib import Path
from typing import Any

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import guarded_config

SERVER_NAME = "guarded-config-mcp"

# The settings this server covers, each with its rule in words.
MANIFEST = {
    "leave.annual_days": "Annual leave days per employee: a whole number from 0 to 60.",
    "payroll.cutoff_day": "Day of the month payroll is cut off: a whole number from 1 to 28.",
    "approvals.chain": "Approvers in order: 1 to 5 non-blank names, no duplicates.",
}


def run_git(*args: str) -> str | None:
    """Output of a git command run next to this file, or None if git fails."""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def build_info() -> dict[str, Any]:
    commit = run_git("rev-parse", "HEAD")
    status = run_git("status", "--porcelain")
    return {
        "name": SERVER_NAME,
        "version": guarded_config.__version__,
        "git_commit": commit or "unknown",
        "git_dirty": "unknown" if status is None else status != "",
        "mcp_sdk_version": importlib.metadata.version("mcp"),
        "mock": True,
    }


def build_server(http: httpx.AsyncClient, tenant_id: str) -> MCPServer:
    info = build_info()  # once: the running build doesn't change
    server = MCPServer(name=SERVER_NAME, version=guarded_config.__version__)

    async def mock_get(path: str) -> httpx.Response:
        try:
            return await http.get(f"/tenants/{tenant_id}{path}", headers={"X-Mock-Tenant": tenant_id})
        except httpx.TransportError:  # connection errors and timeouts
            raise ToolError("MOCK API unreachable") from None

    def unexpected(response: httpx.Response) -> ToolError:
        return ToolError(f"MOCK API returned unexpected status {response.status_code}")

    @server.tool()
    async def list_settings() -> dict[str, Any]:
        """List the covered settings (see `capabilities`) for this server's tenant in the MOCK API."""
        response = await mock_get("/settings")
        if response.status_code != 200:
            raise unexpected(response)
        settings = [setting for setting in response.json() if setting["key"] in MANIFEST]
        return {"tenant": tenant_id, "count": len(settings), "settings": settings}

    @server.tool()
    async def get_setting(key: str) -> dict[str, Any]:
        """Get one setting (key, value, version). Only keys listed by `capabilities` are covered."""
        if key not in MANIFEST:
            raise ToolError(f"out of scope: '{key}' is not covered; see capabilities")
        response = await mock_get(f"/settings/{key}")
        if response.status_code == 404:
            raise ToolError(f"'{key}' is not set for this tenant")
        if response.status_code != 200:
            raise unexpected(response)
        return response.json()

    @server.tool()
    async def capabilities() -> dict[str, Any]:
        """What this server can and cannot do. The configuration API behind it is a MOCK."""
        return {
            "mock": True,
            "tenant": tenant_id,
            "read": [{"key": key, "description": rule} for key, rule in MANIFEST.items()],
            "write": [],
            "out_of_scope": [
                "settings not listed in read",
                "creating or deleting tenants",
                "approving changes (humans only)",
                "any write (not available yet)",
            ],
        }

    @server.tool()
    async def server_info() -> dict[str, Any]:
        """Name, version, git commit and MCP SDK version of the running server build."""
        return info

    return server
