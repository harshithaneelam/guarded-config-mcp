"""Run the guarded MCP server over stdio: `python -m guarded_config.mcp_server`.

Config comes from env vars only:
    GUARDED_TENANT_ID     required; the one tenant this process serves. No default.
    GUARDED_MOCK_API_URL  base URL of the MOCK configuration API (default below).

stdout carries only the MCP protocol. Errors and logs go to stderr.
"""

import asyncio
import os
import sys

import httpx

from guarded_config.mcp_server.server import build_server

DEFAULT_MOCK_API_URL = "http://127.0.0.1:8765"


async def serve(tenant_id: str, mock_api_url: str) -> None:
    # The `async with` closes the httpx client when the stdio session ends (stdin closed).
    async with httpx.AsyncClient(base_url=mock_api_url, timeout=httpx.Timeout(5.0)) as http:
        server = build_server(http, tenant_id)
        await server.run_stdio_async()


def main() -> int:
    tenant_id = os.environ.get("GUARDED_TENANT_ID", "").strip()
    if not tenant_id:
        print("error: GUARDED_TENANT_ID must be set to a non-blank tenant id", file=sys.stderr)
        return 2
    mock_api_url = os.environ.get("GUARDED_MOCK_API_URL") or DEFAULT_MOCK_API_URL
    asyncio.run(serve(tenant_id, mock_api_url))
    return 0


if __name__ == "__main__":
    sys.exit(main())
