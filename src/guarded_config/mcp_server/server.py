"""Guarded MCP server over the MOCK SaaS configuration API: reads, dry-run proposals, approved applies.

The tenant is fixed when the server is built; no tool takes a tenant argument.
The MOCK API is reached only over the injected httpx client (decision 0005), so this
module never imports guarded_config.mock_api. The validation rules below are the server's
own copy of the MOCK's rules (decision 0006); a drift test keeps the two in line.
propose_change only reads from the MOCK API and records a pending proposal. apply_change writes
only a proposal a human approved out of band (approver CLI); no tool here can approve or reject.
"""

import importlib.metadata
import subprocess
from pathlib import Path
from typing import Any

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import guarded_config
from guarded_config.mcp_server import store

SERVER_NAME = "guarded-config-mcp"
NEXT_STEP = "Nothing was changed. A human must approve this change_id before it can be applied."
OUTCOME_UNKNOWN = "outcome unknown; a human must check the MOCK API before anything else happens"


def is_int(value: Any) -> bool:
    """True for ints; False for bools, which Python treats as ints."""
    return isinstance(value, int) and not isinstance(value, bool)


def valid_annual_days(value: Any) -> bool:
    return is_int(value) and 0 <= value <= 60


def valid_cutoff_day(value: Any) -> bool:
    return is_int(value) and 1 <= value <= 28


def valid_approval_chain(value: Any) -> bool:
    return (
        isinstance(value, list)
        and 1 <= len(value) <= 5
        and all(isinstance(item, str) and item.strip() != "" for item in value)
        and len(set(value)) == len(value)
    )


# The settings this server covers: each has its rule in words and the function that checks it.
MANIFEST = {
    "leave.annual_days": {
        "description": "Annual leave days per employee: a whole number from 0 to 60.",
        "validate": valid_annual_days,
    },
    "payroll.cutoff_day": {
        "description": "Day of the month payroll is cut off: a whole number from 1 to 28.",
        "validate": valid_cutoff_day,
    },
    "approvals.chain": {
        "description": "Approvers in order: 1 to 5 non-blank names, no duplicates.",
        "validate": valid_approval_chain,
    },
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


def build_server(http: httpx.AsyncClient, tenant_id: str, db_path: str | Path) -> MCPServer:
    info = build_info()  # once: the running build doesn't change
    store.init_db(db_path)
    server = MCPServer(name=SERVER_NAME, version=guarded_config.__version__)

    async def mock_get(path: str) -> httpx.Response:
        try:
            return await http.get(f"/tenants/{tenant_id}{path}", headers={"X-Mock-Tenant": tenant_id})
        except httpx.TransportError:  # connection errors and timeouts
            raise ToolError("MOCK API unreachable") from None

    def unexpected(response: httpx.Response) -> ToolError:
        return ToolError(f"MOCK API returned unexpected status {response.status_code}")

    def out_of_scope(key: str) -> ToolError:
        return ToolError(f"out of scope: '{key}' is not covered; see capabilities")

    def no_proposal(change_id: str) -> ToolError:
        # Same text whether the id exists for another tenant or not at all.
        return ToolError(f"no proposal '{change_id}' for this tenant")

    def cannot_apply(change_id: str, proposal: dict[str, Any] | None) -> ToolError:
        """Why a proposal could not be claimed for apply. No HTTP happens on this path."""
        if proposal is None:
            return no_proposal(change_id)
        status = proposal["status"]
        reasons = {
            "pending": "not approved yet: a human must approve it out of band first",
            "rejected": "rejected by a human; it will not be applied",
            "applying": "in progress or outcome unknown; a human must check the MOCK API",
            "applied": f"already applied (version {proposal['applied_version']})",
            "failed": f"failed earlier ({proposal['failure_reason']}); propose the change again",
        }
        return ToolError(f"cannot apply '{change_id}': {reasons.get(status, f'status is {status!r}')}")

    @server.tool()
    async def list_settings() -> dict[str, Any]:
        """List the covered settings (see `capabilities`) for this server's tenant in the MOCK API."""
        response = await mock_get("/settings")
        if response.status_code != 200:
            raise unexpected(response)
        settings = [setting for setting in response.json() if setting["key"] in MANIFEST]
        return {"tenant": tenant_id, "count": len(settings), "settings": settings, "mock": True}

    @server.tool()
    async def get_setting(key: str) -> dict[str, Any]:
        """Get one setting (key, value, version). Only keys listed by `capabilities` are covered."""
        if key not in MANIFEST:
            raise out_of_scope(key)
        response = await mock_get(f"/settings/{key}")
        if response.status_code == 404:
            raise ToolError(f"'{key}' is not set for this tenant")
        if response.status_code != 200:
            raise unexpected(response)
        return {**response.json(), "mock": True}

    @server.tool()
    async def propose_change(key: str, value: Any) -> dict[str, Any]:
        """Dry run: record a proposed change for a human to approve. Changes nothing in the MOCK API."""
        if key not in MANIFEST:
            raise out_of_scope(key)
        rule = MANIFEST[key]
        if not rule["validate"](value):
            raise ToolError(f"invalid value for '{key}': {rule['description']}")

        response = await mock_get(f"/settings/{key}")
        if response.status_code == 200:
            current = response.json()
            old_value, base_version = current["value"], current["version"]
        elif response.status_code == 404:
            old_value, base_version = None, 0
        else:
            raise unexpected(response)

        if value == old_value:
            return {
                "status": "no_change",
                "key": key,
                "current": {"value": old_value, "version": base_version},
                "mock": True,
            }

        proposal = store.create_proposal(db_path, tenant_id, key, old_value, base_version, value)
        return {
            "change_id": proposal["change_id"],
            "status": proposal["status"],
            "key": key,
            "from": {"value": old_value, "version": base_version},
            "to": {"value": value},
            "applied": False,
            "mock": True,
            "next_step": NEXT_STEP,
        }

    @server.tool()
    async def get_proposal(change_id: str) -> dict[str, Any]:
        """Get a proposal recorded by propose_change for this server's tenant."""
        proposal = store.get_proposal(db_path, tenant_id, change_id)
        if proposal is None:
            raise no_proposal(change_id)
        return {**proposal, "mock": True}

    @server.tool()
    async def apply_change(change_id: str) -> dict[str, Any]:
        """Apply a proposal that a human approved out of band. Each proposal is applied at most once."""
        claimed = store.claim_for_apply(db_path, tenant_id, change_id)  # approved → applying, or nothing
        if not claimed:
            raise cannot_apply(change_id, store.get_proposal(db_path, tenant_id, change_id))

        proposal = store.get_proposal(db_path, tenant_id, change_id)
        key = proposal["key"]
        try:
            response = await http.put(
                f"/tenants/{tenant_id}/settings/{key}",
                headers={"X-Mock-Tenant": tenant_id},
                # base_version from the proposal: the MOCK refuses the write if the setting moved since.
                json={"value": proposal["new_value"], "expected_version": proposal["base_version"]},
            )
        except httpx.TransportError:
            # The write may or may not have happened. Stay in 'applying'; never retry.
            raise ToolError(OUTCOME_UNKNOWN) from None

        if response.status_code == 200:
            version = response.json()["version"]
            store.mark_applied(db_path, tenant_id, change_id, version)
            return {
                "change_id": change_id,
                "status": "applied",
                "key": key,
                "from": {"value": proposal["old_value"], "version": proposal["base_version"]},
                "to": {"value": proposal["new_value"]},
                "version": version,
                "applied": True,
                "mock": True,
            }
        if response.status_code == 409:
            current = response.json().get("current_version")
            store.mark_failed(db_path, tenant_id, change_id, f"stale: current version {current}")
            raise ToolError(
                f"stale: '{key}' changed since it was proposed (now version {current}); "
                "nothing was written. Read it again and propose the change again."
            )
        if response.status_code == 422:
            store.mark_failed(db_path, tenant_id, change_id, "rejected by MOCK API validation")
            raise ToolError("rejected by MOCK API validation; nothing was written")
        # Any other status: we can't tell whether it was written. Stay in 'applying'.
        raise ToolError(f"MOCK API returned unexpected status {response.status_code}; {OUTCOME_UNKNOWN}")

    @server.tool()
    async def capabilities() -> dict[str, Any]:
        """What this server can and cannot do. The configuration API behind it is a MOCK."""
        return {
            "mock": True,
            "tenant": tenant_id,
            "read": [{"key": key, "description": rule["description"]} for key, rule in MANIFEST.items()],
            "write": [
                {"tool": "propose_change", "effect": "dry-run: records a pending proposal; changes nothing"},
                {"tool": "apply_change", "effect": "applies only a proposal a human approved; once"},
            ],
            "out_of_scope": [
                "settings not listed in read",
                "creating or deleting tenants",
                "approving changes (humans only)",
            ],
        }

    @server.tool()
    async def server_info() -> dict[str, Any]:
        """Name, version, git commit and MCP SDK version of the running server build."""
        return info

    return server
