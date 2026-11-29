# AGENT_LOG — guarded-config-mcp

Maintained by Harshitha. Claude Code must not edit this file.

## Entry template

```
### <Date> — <Step>
- What the agent claimed:
- How it was caught:
- Fix:
- Lesson:
```

## Entries

### 2026-11-27 — M2 (read-only MCP tools) · severity: minor, no code impact
- What the agent claimed: In its step report, Claude Code said the MCP SDK adds the
  "Error executing tool <name>:" prefix to a tool's own ToolError at
  `mcp/server/mcpserver/tools/base.py:156`, and listed that line as evidence it had read the source.
- How it was caught: In review (my Claude review chat), the installed SDK source was opened and checked. Line 156 is the
  argument-validation branch (the model sent arguments that don't match the schema). The prefix for
  a ToolError raised inside the tool body is added at line 210 (`except (ToolError, ResourceError)`).
  The behaviour it described was right; the evidence it cited was wrong.
- Fix: No code change. The tests check error text with `in`, so they don't depend on the prefix.
  The correct location is recorded here.
- Lesson: An agent's citations are claims too. "I read file X at line N" gets checked like code:
  open the line before repeating it.

### 2026-11-27 — M2c manual check (Claude Code as the MCP client) · severity: minor, no code impact
- What the agent claimed: Asked what the guarded-config server can do, Claude Code (using the
  server's tools) said the API is a mock "and the server says so in every response ("mock": true)".
- How it was caught: Checked server.py in review: only `capabilities` and `server_info` return
  `"mock": true`. `list_settings` and `get_setting` return the settings without that flag.
- Fix: None yet. Option for a later step: add `"mock": true` to every tool result so the claim
  becomes true by construction instead of relying on the model's wording.
- Lesson: An agent summarising tool output can generalise beyond what the tools returned. Check
  "always / every" claims against the code that produces the output.

### 2026-11-29 — Demo rehearsal (Claude Code as the MCP client) · severity: minor, no code impact
- What the agent claimed: Explaining the cost report, it said the one failed `list_settings` call
  (2,054 ms, made before the MOCK API was running) took 2 seconds because "the connection [was]
  timing out".
- How it was caught: Checked against the code and an earlier measurement. The server's HTTP timeout is
  5 s (`httpx.Timeout(5.0)` in `mcp_server/__main__.py`), so a timeout would take about 5 s, not 2. In M2c,
  a connect to a closed local port on this Windows machine measured 2.28 s before `ConnectError`:
  Windows retries a refused connection before giving up. The error was a refused connection, not a timeout.
- Fix: None needed in code. The README states the cause correctly.
- Lesson: When an agent explains a number, check the explanation against the number. "Timeout" and
  "2 s" can't both be right when the timeout is 5 s.
