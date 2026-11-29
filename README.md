# guarded-config-mcp

I built an MCP server that lets an AI agent read and change settings in a SaaS configuration API, but
**never change anything a person hasn't approved**. Every write starts as a dry-run proposal. A person
approves it outside the agent's reach, and only then can the agent apply it, exactly once, and only if
nobody else has changed the setting in the meantime. Every step is audited, and every tool call is costed.

> **The SaaS API here is a MOCK** (`src/guarded_config/mock_api/`): a small FastAPI app with HR/payroll-style
> settings for two tenants, held in memory. It is not a real product.

**How I built it:** Claude Code wrote the code, one small step at a time, from prompts I gave it. I planned
each step and reviewed every report and diff with Claude in a separate chat before committing. The
confident mistakes the agents made along the way, and how they were caught, are in [AGENT_LOG.md](AGENT_LOG.md).

## Problem

When an agent changes live configuration for a customer, one wrong call is enough to cause damage: the
wrong tenant, a value that fails halfway through an onboarding, the same change applied twice, or someone's
edit from a minute ago quietly overwritten. And "the agent says it worked" isn't proof. I wanted to work out
what a server has to guarantee before I'd let an agent make writes at all.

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

Python 3.12+. I developed on Windows PowerShell; on macOS/Linux use `.venv/bin/python` instead of
`.venv\Scripts\python.exe`.

```powershell
git clone <this repo> ; cd <repo folder>
py -3.13 -m venv .venv                      # or: python3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-lock.txt -e ".[dev]"
.venv\Scripts\python.exe -m pytest           # 158 passed
```

To try it with a real agent:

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

My 60-second demo script is in [docs/demo.md](docs/demo.md).

## Results

- **158 tests pass** (89 test functions, some parametrised), on Windows and on Linux. The Linux run started
  from a clean export of the repo installed only from `requirements-lock.txt`. Most tests use in-memory
  transports; a few start the real stdio entrypoint or the approver CLI as subprocesses.
- **I made every guard fail on purpose before trusting it: 26 recorded breaks.** For each one I had the guard
  switched off with a throwaway edit, confirmed its test failed for the right reason, and restored the code.
  They're all in [docs/guard-checks.md](docs/guard-checks.md). The ones that taught me the most:
  - With a hidden write slipped into the dry run, the tool **still replied "Nothing was changed"** while the mock
    already held the new value. Only reading the mock's own state caught it.
  - With the mock's lock broken, **16 of 16 concurrent writes succeeded**, and the final version number still
    looked right because every writer computed 1 + 1. Fifteen lost writes only showed up when I counted the
    200 responses.
  - Sending a freshly read version instead of the proposal's `base_version` let a stale change **overwrite
    someone else's edit**. A rollback built from a fresh read did the same thing.
  - Writing an audit event outside the state change's transaction let an approval go through **with no audit
    record**.
- **Concurrency:** claims, approve-vs-reject decisions and the mock's compare-and-set each run 20 rounds of 16
  threads released at the same moment. There was exactly one winner every round, 5 runs in a row. When I swapped
  each guard for a read-sleep-write version, it lost the race 16 times out of 16.
- **With a real agent** (Claude Code over stdio, [docs/manual-checks.md](docs/manual-checks.md)): out-of-scope reads
  never reached the mock; an unapproved apply was refused; an approved change applied exactly once; a change
  approved before someone else edited the same setting was refused as stale, and their edit survived; a rollback
  took the setting back to 24 at version 3; the audit trail and cost report matched the session.

## Limits

- **The SaaS API is a mock**, in memory, starting fresh each run. There's no real product, OAuth/OIDC, browser
  automation, Kubernetes or multi-process deployment here.
- **Approval is out of band only from the MCP side** ([0007](docs/decisions/0007-agent-with-a-shell-and-the-approver.md)).
  If the agent runs as the same OS user and has a shell, it can run the approver CLI itself. In my last run,
  Claude Code was in Auto permission mode. It started the mock API on its own and ran the CLI's read-only commands,
  but chose not to approve. That was the model's choice, not something my system enforces. In production I'd put
  approvals in a separate service with authenticated approvers. The `--as` name isn't authenticated here.
- **Token counts are estimates** (response bytes / 4). The server can't see the model's real token usage, and every
  `cost_report` result carries a note saying so.
- **The validation rules exist twice**, in the server and in the mock. A drift test compares them on a table of sample
  values, but values outside that table aren't compared. The mock still validates on write.
- **I tested races with threads in one process.** SQLite's file locking should handle separate processes too, but I
  haven't tested that.
- **The MCP SDK marks its middleware API as provisional** in mcp 2.3.0. The lock file pins the version, and my cost
  tests would fail if the API changed.
- **There are no migrations.** A database from an older layout is refused at startup; delete it and start again.
- **Small things:** approver names inside a list aren't trimmed (`" hr "` and `"hr"` count as different); a request body
  that isn't valid JSON gets a 422 from the mock before its tenant check; stdio is the only transport.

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
