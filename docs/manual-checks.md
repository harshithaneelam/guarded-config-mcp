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
