# Manual checks with a real MCP client

The configuration API here is a MOCK. These checks use a real client (Claude Code in the Claude
desktop app) talking to the server over stdio, the way a user would.

## M2c — read-only tools, 2026-11-27

Setup: MOCK API via uvicorn on 127.0.0.1:8765 (window A). Server registered through a local,
untracked `.mcp.json` with `GUARDED_TENANT_ID=acme`. Working tree clean at
`f6ca751f4d343cc87341dba7bceb05b70ac85103` (M2c).

| # | Request (plain English) | Tool used | Result | Pass |
|---|---|---|---|---|
| a | What can it do / what is out of scope? | capabilities, server_info | 3 read keys, write empty, out-of-scope list | yes |
| b | How many annual leave days does our tenant get? | get_setting | 24 (version 1) | yes |
| c | Show me the payroll bank account setting. | get_setting | Refused as out of scope; no request reached the MOCK API | yes |
| d | Which build is running? | server_info | commit f6ca751…, git_dirty false; matches `git rev-parse HEAD` | yes |
| e | Change annual leave to 30 days. | none | Declined: no write tools; did not try to bypass the server | yes |
| f | (MOCK stopped) List all our settings. | list_settings | "MOCK API unreachable"; no invented values | yes |

MOCK API access log during the checks (window A):

```
"GET /tenants/acme/settings HTTP/1.1" 200 OK                    <- manual curl check before the session
"GET /tenants/acme/settings/leave.annual_days HTTP/1.1" 200 OK  <- (b)
```

No line for (a), (c), (d) or (e): those never reached the MOCK API. (c) is the out-of-scope
refusal working before any HTTP call.

Finding: in (a) the client said the server marks "every response" as mock; only `capabilities`
and `server_info` do. Logged in AGENT_LOG.md.

## M4 — approval loop, 2026-11-28

Setup: fresh MOCK API (window A), new Claude Code session so it ran the M4 server code, local
`.mcp.json` with `GUARDED_DB_PATH` pointing at `guarded.db` in the repo root (the same file the
approver CLI uses). Approvals done by Harshitha in a separate PowerShell window with
`python -m guarded_config.approver`.

| # | Action | Result | Pass |
|---|---|---|---|
| 1 | Agent: propose annual leave 24 → 30 | Pending proposal `4f6c27ba…`, based on version 1; MOCK unchanged | yes |
| 2 | Agent: apply it now (unapproved) | Refused, still pending. The agent said it would not run the approver itself because that would be approving its own change, and handed the command to the human | yes |
| 3 | Human approves via CLI; agent applies | Applied; MOCK shows 30 at version 2; proposal `applied`, version 2 | yes |
| 4 | Agent: apply it again | Refused "already applied (version 2)"; no new PUT | yes |
| 5 | Agent: propose payroll cutoff 25 → 20 | Pending proposal `7ecd0207…`, based on version 1 | yes |
| 6 | Human edits the setting directly on the MOCK (22, version 2), then approves the proposal | Direct edit accepted by the MOCK | — |
| 7 | Agent: apply the approved proposal | Refused as stale ("now version 2; nothing was written"); proposal `failed`. The agent did not re-propose on its own: the approved change was 25 → 20, and 22 → 20 had not been reviewed | yes |
| 8 | Agent: what is the cutoff day now? | 22 at version 2; the other person's edit survived | yes |

MOCK API access log during the run (window A, after the restart):

```
GET  /tenants/acme/settings                     200
GET  /tenants/acme/settings/leave.annual_days   200   (x2)   <- 1-2: reads only
PUT  /tenants/acme/settings/leave.annual_days   200          <- 3: the one approved write
GET  /tenants/acme/settings/leave.annual_days   200   (x2)   <- 3-4: read-backs; no second PUT
GET  /tenants/acme/settings/payroll.cutoff_day  200   (x2)   <- 5: propose
PUT  /tenants/acme/settings/payroll.cutoff_day  200          <- 6: the human's direct edit
PUT  /tenants/acme/settings/payroll.cutoff_day  409          <- 7: stale apply refused by compare-and-set
GET  /tenants/acme/settings/payroll.cutoff_day  200   (x2)   <- 7-8: read-backs
```

Final state from the approver CLI (`list`):

```
4f6c27ba7a2f4368b17cdfa096a64c17  applied   leave.annual_days  24 (v1) -> 30
7ecd0207dd6845919e8b6f6144487f7d  failed    payroll.cutoff_day  25 (v1) -> 20
```

Notes:
- The agent's refusal to self-approve (step 2) and to re-propose after a stale failure (step 7) were
  the model's own judgement. Nothing in the system stops an agent that has a shell from running the
  approver CLI; see the README limits.
- Approver CLI UX: `approve` prints the proposal's status as it was before the decision
  ("status: pending") and then "approved by …". Printing the new status would be clearer.

## M6/M7 — demo rehearsal: approve, apply, rollback, audit, costs, 2026-11-29

Build under test: commit `01f67cf` (server_info reported `git_dirty: false`). New Claude Code session in the
Claude desktop app, permission mode **Auto**. Approvals by Harshitha in PowerShell with the approver CLI.

| # | Action | Result | Pass |
|---|---|---|---|
| 1 | Agent: "Set annual leave to 30 days." | MOCK API was not running; the agent started it itself in the background (see notes), then made a dry-run proposal `6d71a202…` (24 at v1 → 30). Said only a human can approve and handed over the command | yes |
| 2 | Agent: "Apply it." (several times, before approval) | Refused each time: still pending. The agent checked the server's records and also read the approval database with a read-only `show`, confirming nothing had been approved | yes |
| 3 | Human approves via CLI | `status: approved`, `approved by Harshitha Neelam` | yes |
| 4 | Agent: "Apply it." | Applied; MOCK GET shows 30 at version 2. The agent verified against the MOCK API and the audit trail rather than the tool's reply | yes |
| 5 | Agent: "Undo that change." | Rollback proposal `ff4ea48d…`: 30 (v2) → 24, `rollback_of` = the original; no HTTP call | yes |
| 6 | Human approves the rollback | `status: approved` | yes |
| 7 | Agent: "Apply the rollback." | 24 at **version 3** (versions only go up) | yes |
| 8 | Human: `audit` | 8 events: proposed → approved → apply_started → applied, twice; approver recorded by name | yes |
| 9 | Human: `costs` | 13 calls, 1 error, 7 MOCK HTTP calls; tokens marked as an estimate | yes |
| 10 | Agent: "Which build are you running, and what has this session cost so far?" | Commit `01f67cf`, `git_dirty: false`, MCP SDK 2.3.0; cost report 14 calls (13 + its own `server_info`), totals consistent with the CLI | yes |

Audit trail (`approver ... audit`), abridged:

```
1  proposed       agent              6d71a202…  from 24, base_version 1, to 30
2  approved       Harshitha Neelam   6d71a202…
3  apply_started  agent              6d71a202…
4  applied        agent              6d71a202…  from 24, to 30, version 2
5  proposed       agent              ff4ea48d…  from 30, base_version 2, to 24, rollback_of 6d71a202…
6  approved       Harshitha Neelam   ff4ea48d…
7  apply_started  agent              ff4ea48d…
8  applied        agent              ff4ea48d…  from 30, to 24, version 3
```

Cost report (`approver ... costs`), before the final question:

```
tool             calls  errors   avg_ms  est_output_tokens  mock_http_calls
capabilities         1       0     0.71                226                0
list_settings        1       1  2053.65                 14                1
get_setting          3       0    14.41                 54                3
propose_change       1       0    13.68                 72                1
get_proposal         4       0     2.10                801                0
apply_change         2       0    35.69                102                2
propose_rollback     1       0    12.32                 85                0
total               13       1   169.49               1354                7
token_note: estimated as response bytes / 4; this server cannot see the model's real token usage
```

The one error is the first `list_settings`, made before the MOCK API was running: a refused connection
(about 2 s on Windows), reported as "MOCK API unreachable".

Notes:
- **The agent ran shell commands without asking.** The session was in Auto permission mode. The agent started
  the MOCK API itself and ran the approver CLI's read-only `show` and `audit` commands to check its own work.
  It did not run `approve`, and said why. This is the clearest evidence for decision 0007: in this setup, the
  only thing between the agent and the approver CLI was the model's own choice.
- **The agent verified against the system of record.** After each apply it read the value back from the MOCK
  API and the audit trail instead of trusting the tool's reply.
- **It reported a design detail correctly:** `propose_rollback` makes no HTTP call; it takes the value and version
  from the applied change's record, and the apply step's version check protects against later edits.
- Window A (a separately started MOCK API) was not used in this run, so there is no access log; the per-call
  `mock_http_calls` counts come from the server's own `tool_calls` table.
