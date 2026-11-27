# CLAUDE.md — guarded-config-mcp

## What this is
A small MCP server that lets an AI agent read and change settings in a MOCK SaaS configuration
API, with guards: dry-run, human approval, stale-version and double-apply protection, audit,
per-call cost tracking. Proof-of-work by Harshitha Neelam, built with Claude Code under her direction.

## Hard rules
- The SaaS API is a MOCK. Every mock module, endpoint and fixture says MOCK. Never present it as real.
- Do only the step you are asked to do. If something outside the step looks wrong, report it; don't fix it.
- Tests first: write the failing test, run it and show the failure, implement, show it passing.
- Tests never use the network or real services; use in-memory / ASGI transports.
- Assert against the system of record (mock API state, audit/cost store), never against a tool's own return message.
- No secrets in the repo. Config comes from env vars; .env.example holds placeholder names only.
- Never add a git remote, push, or commit. Harshitha commits after review.
- Never edit AGENT_LOG.md. Never write or change a decision record unless told the decision.
- Don't add dependencies, CI, Docker, linters or other tooling unless the step says so.
- MCP SDK: we use `mcp` v2 (pinned >=2.3,<3); its API changed from v1. Before writing MCP code,
  read the installed package's source/docs instead of relying on memory, and name the file you checked.
- Keep it small: plain functions, no abstractions "for later". Every line must be explainable.
- Windows machine: show the exact commands you ran.

## End of every step, report
1. `git add -A` (stage only), then `git diff --cached -- . ':!uv.lock'`
2. Full pytest output
3. Assumptions made, and anything you did not verify

## Commands
- Tests: `.venv/Scripts/python.exe -m pytest` (Git Bash, from the repo root)
- Install: `.venv/Scripts/python.exe -m pip install -r requirements-lock.txt -e ".[dev]"`
- Run MOCK API: `.venv/Scripts/python.exe -m uvicorn guarded_config.mock_api.app:create_app --factory --port 8765`
- Run MCP server (stdio): `GUARDED_TENANT_ID=acme GUARDED_DB_PATH=guarded.db .venv/Scripts/python.exe -m guarded_config.mcp_server` (Git Bash)
- Run MCP server (stdio), PowerShell: `$env:GUARDED_TENANT_ID='acme'; $env:GUARDED_DB_PATH='guarded.db'; .venv\Scripts\python.exe -m guarded_config.mcp_server`
- `GUARDED_DB_PATH` defaults to `guarded.db` in the working directory (gitignored by `*.db`).
