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

