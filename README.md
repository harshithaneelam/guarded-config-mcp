# guarded-config-mcp

An MCP server that lets an AI agent read and change settings in a SaaS configuration API **without being
able to change anything a human hasn't approved**. Every write is a dry-run proposal first, a human
approves it out of band, and the apply step refuses stale, repeated or unapproved changes. Every action is
audited, and every tool call's cost is recorded.

> **The SaaS configuration API in this repo is a MOCK** (`src/guarded_config/mock_api/`): a small FastAPI
> app with HR/payroll-style settings for two tenants, kept in memory. It is not a real product.

Built by Harshitha Neelam. Claude Code wrote the code under my direction, one small step at a time; I
planned and reviewed each step with Claude in a separate chat and reviewed every change before committing
it. Mistakes the agents made with confidence, and how they were caught, are in [AGENT_LOG.md](AGENT_LOG.md).

## Problem

An agent that changes live configuration for a customer can do real damage with one wrong call: change
the wrong tenant, write a value that fails validation halfway through an onboarding, apply a change twice,
or overwrite an edit someone made a minute ago. "The agent said it worked" is not evidence. The question
this project explores is: **what has to be true of the server for a human to trust an agent with writes?**

## Approach

```
agent (any MCP client)
   │  stdio
   ▼
guarded MCP server ──── approval store (SQLite: proposals, audit_events, tool_calls)
   │  HTTP (httpx)              ▲
   ▼                            │ approve / reject / audit / costs
MOCK config API             approver CLI (humans only, not exposed over MCP)
```

| Guard | How it works | Decision |
|---|---|---|
| Fixed tenant | Set at startup from `GUARDED_TENANT_ID`; no tool takes a tenant argument; the MOCK also rejects a mismatched tenant header | [0001](docs/decisions/0001-mock-domain-and-tenancy.md) |
| Capability manifest | `capabilities` lists what is covered; anything else is refused **before** any HTTP call | — |
| Dry run first | `propose_change` validates and records a pending proposal; it never sends a write | [0006](docs/decisions/0006-dry-run-validation-source.md) |
| Human approval, out of band | Only the approver CLI can approve; no MCP tool, argument or code path can | [0002](docs/decisions/0002-where-approval-happens.md), [0007](docs/decisions/0007-agent-with-a-shell-and-the-approver.md) |
| Apply once, never stale | `apply_change` claims the proposal with one conditional UPDATE (approved → applying), then writes with the proposal's `base_version`; the MOCK's compare-and-set refuses a stale write with 409 | [0003](docs/decisions/0003-concurrency-and-staleness.md) |
| Unknown outcome is not retried | A lost connection or unexpected status leaves the proposal in `applying` for a human to check | [0003](docs/decisions/0003-concurrency-and-staleness.md) |
| Audit trail | Append-only (database triggers refuse UPDATE/DELETE); each event is written in the same transaction as the state change it describes | — |
| Rollback | Just another proposal, based on the version the change produced, so it needs approval and fails as stale if someone edited the setting since | — |
| Fail fast | No tenant → exit 2. Database with a different layout version → refused at startup (server and CLI) | — |
| Cost per call | SDK middleware records every tool call: time, bytes, MOCK HTTP calls, **estimated** output tokens. Telemetry fails open; audit fails closed | [0004](docs/decisions/0004-cost-tracking.md) |
| Which build is running | `server_info` reports the git commit and whether the working tree was dirty, captured at startup | — |

Tools: `list_settings`, `get_setting`, `capabilities`, `server_info`, `propose_change`, `get_proposal`,
`apply_change`, `propose_rollback`, `cost_report`.

## How to run

Python 3.12+. Commands are for Windows PowerShell; on macOS/Linux use `.venv/bin/python` instead of
`.venv\Scripts\python.exe`.

```powershell
git clone <this repo> ; cd <repo folder>
py -3.13 -m venv .venv                      # or: python3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-lock.txt -e ".[dev]"
.venv\Scripts\python.exe -m pytest           # 158 passed
```

Try it with a real agent:

1. Start the MOCK API (leave it running):
   `.venv\Scripts\python.exe -m uvicorn guarded_config.mock_api.app:create_app --factory --port 8765`
2. Copy `.mcp.json.example` to `.mcp.json`, fill in the absolute paths, and open a new Claude Code session
   in the repo folder (any MCP client that supports stdio works). Keep `.mcp.json` out of git.
3. Ask the agent in plain English, e.g. "Set annual leave to 30 days", then approve as a human:
   ```powershell
   .venv\Scripts\python.exe -m guarded_config.approver --db guarded.db --tenant acme list
   .venv\Scripts\python.exe -m guarded_config.approver --db guarded.db --tenant acme show <change_id>
   .venv\Scripts\python.exe -m guarded_config.approver --db guarded.db --tenant acme approve <change_id> --as "Your Name"
   .venv\Scripts\python.exe -m guarded_config.approver --db guarded.db --tenant acme audit
   .venv\Scripts\python.exe -m guarded_config.approver --db guarded.db --tenant acme costs
   ```

The 60-second demo script is in [docs/demo.md](docs/demo.md).

## Results

- **158 tests pass** (89 test functions, some parametrised), on Windows and on Linux from a clean export of the
  repo installed only from `requirements-lock.txt`. Most tests use in-memory transports; a few start the real
  stdio entrypoint or the approver CLI as subprocesses.
- **Every guard was made to fail before it was trusted: 26 recorded breaks.** For each one, the guard was
  disabled with a throwaway edit, its test was shown failing for the right reason, and the code was restored.
  All in [docs/guard-checks.md](docs/guard-checks.md). The ones that taught the most:
  - With a hidden write inserted into the dry run, the tool **still replied "Nothing was changed"** while the MOCK
    held the new value. Only reading the MOCK's own state caught it.
  - With the MOCK's lock broken, **16 of 16 concurrent writes succeeded** and the final version still looked right
    (every writer computed 1 + 1). Fifteen lost updates were visible only by counting the 200 responses.
  - Sending a freshly read version instead of the proposal's `base_version` let a stale change **overwrite
    someone else's edit**. A rollback based on a fresh read did the same.
  - Writing an audit event outside the state change's transaction let an approval commit **with no audit record**.
- **Concurrency:** claims, approve-vs-reject decisions and the MOCK's compare-and-set each run 20 rounds of 16
  threads released together; exactly one winner every round, 5 runs in a row. Read-sleep-write versions of each
  guard lost the race 16 of 16 times.
- **With a real agent** (Claude Code over stdio, [docs/manual-checks.md](docs/manual-checks.md)): out-of-scope reads
  never reached the MOCK; an unapproved apply was refused; an approved change applied exactly once; a change
  approved before someone else edited the setting was refused as stale and their edit survived; a rollback took
  the setting back to 24 at version 3; the audit trail and cost report matched the session.

## Limits

- **The SaaS API is a MOCK**, in memory, restarted fresh each run. No real product, OAuth/OIDC, browser automation,
  Kubernetes or multi-process deployment.
- **Approval is out of band only from the MCP side** ([0007](docs/decisions/0007-agent-with-a-shell-and-the-approver.md)).
  An agent that runs as the same OS user and has a shell can run the approver CLI itself. In the manual checks,
  Claude Code (in Auto permission mode) ran the CLI's read-only commands and started the MOCK API on its own, but
  chose not to approve. That was the model's choice, not something the system enforces. In production, approvals
  belong in a separate service with authenticated approvers. The approver's name (`--as`) is not authenticated here.
- **Tokens are estimated** (response bytes / 4). The server cannot see the model's real token usage, and every
  `cost_report` result carries a note saying so.
- **Validation rules exist twice** (server and MOCK). A drift test compares them on a table of sample values; values
  outside that table aren't compared. The MOCK still validates on write.
- **Races were tested with threads in one process.** SQLite's file locking should handle separate processes, but that
  wasn't tested.
- **The MCP SDK's middleware API is marked provisional** in mcp 2.3.0; the lock file pins it, and the cost tests would
  fail if it changed.
- **No migrations.** A database from an older layout is refused at startup; delete it and start again.
- **Small things:** approver names aren't trimmed inside a list (`" hr "` and `"hr"` differ); a body that isn't valid
  JSON gets a 422 from the MOCK before its tenant check; stdio transport only.

## Repo map

| Path | What it is |
|---|---|
| `src/guarded_config/mock_api/` | The MOCK configuration API |
| `src/guarded_config/mcp_server/` | The guarded MCP server (`server.py`), store (`store.py`), stdio entrypoint |
| `src/guarded_config/approver/` | The human-only approver CLI |
| `docs/decisions/` | Short decision records |
| `docs/guard-checks.md` | Every guard break, with the failing output |
| `docs/manual-checks.md` | Runs with a real MCP client |
| `AGENT_LOG.md` | Confident agent mistakes, how they were caught, and the fix |
| `CLAUDE.md`, `PLAN.md` | The instructions and plan the coding agent worked from |
