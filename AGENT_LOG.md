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
