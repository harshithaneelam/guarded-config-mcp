# AGENT_LOG

I keep this file myself; Claude Code isn't allowed to edit it. An entry goes in only when an agent said
something with confidence that turned out to be wrong, and we caught it. Small ones count too, because
the habit of checking is the point.

For context on "we": Claude Code wrote the code, and I used Claude in a separate chat as a reviewer while I
directed each step. Where the reviewer caught something rather than me, I say so.

## Entry template

```
### <Date> — <Step>
- What the agent claimed:
- How it was caught:
- Fix:
- Lesson:
```

## Entries

### 2026-11-27 — M2, read-only MCP tools · minor, no code impact
- **What the agent claimed:** In its step report, Claude Code said the MCP SDK adds the
  `Error executing tool <name>:` prefix to a tool's own `ToolError` at `mcp/server/mcpserver/tools/base.py:156`,
  and gave that line as proof it had read the SDK source.
- **How it was caught:** My review opened the installed SDK file. Line 156 handles a different case: the
  model sending arguments that don't match the tool's schema. The prefix for an error raised inside the tool
  is added at line 210 (`except (ToolError, ResourceError)`). In the next step Claude Code checked the file
  itself and agreed. So the behaviour it described was right, but the evidence it pointed to was wrong.
- **Fix:** No code change. My tests check error text with `in`, so they don't depend on the prefix.
- **Lesson:** "I read file X, line N" is a claim like any other. I open the line before I repeat it.

### 2026-11-27 — M2c, first run with a real MCP client · minor, fixed in the next step
- **What the agent claimed:** I asked Claude Code (using my server's tools) what the server can do. It said
  the API is a mock "and the server says so in every response".
- **How it was caught:** My review checked `server.py`. Only `capabilities` and `server_info` returned
  `"mock": true`; `list_settings` and `get_setting` didn't.
- **Fix:** In M3 I had Claude Code add `"mock": true` to every tool result, so the statement is now true
  because of the code, not because of how the model phrased it. (Error messages still don't carry the flag.)
- **Lesson:** When an agent summarises tool output, it can generalise past what the tools actually returned.
  I check "every" and "always" against the code that produces the output.

### 2026-11-29 — Demo rehearsal · minor, no code impact
- **What the agent claimed:** Explaining the cost report, Claude Code said the one failed `list_settings`
  call (2,054 ms, made before the mock API was running) took 2 seconds because the connection was
  "timing out".
- **How it was caught:** My review compared it with the code and an earlier measurement. The server's HTTP
  timeout is 5 seconds (`httpx.Timeout(5.0)` in `mcp_server/__main__.py`), so a timeout would have taken about
  5 seconds. Back in M2c, connecting to a closed local port on this Windows laptop took 2.28 seconds before
  `ConnectError`, because Windows retries a refused connection before giving up. So it was a refused
  connection, not a timeout.
- **Fix:** Nothing to change in the code. The README gives the right cause.
- **Lesson:** When an agent explains a number, I check the explanation against the number. "Timeout" and
  "2 seconds" can't both be true when the timeout is 5.
