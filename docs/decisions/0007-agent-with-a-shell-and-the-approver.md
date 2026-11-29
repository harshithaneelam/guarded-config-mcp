# 0007 — An agent with a shell and the approver CLI

Status: Accepted · Date: 2026-11-29 · Decided by: Harshitha

## Context
Approval is out-of-band from the MCP side: no MCP tool, argument or code path can approve
(decision 0002). In the manual checks, Claude Code (the MCP client) also had a terminal tool. It
twice chose not to run `python -m guarded_config.approver` itself, and handed the command to the
human. Nothing in the system stopped it from doing so.

## Options
- Document the limit precisely; no code.
- Add a speed bump to the CLI (interactive terminal only, human re-types part of the change_id).
- Real separation: approvals in a separate service or OS account with credentials the agent can't read.

## Decision
Document it. The README states the threat model: the approval guarantee holds against the MCP
interface only. It does not hold if the agent runs as the same OS user as the approver and has a
shell. In production, approvals belong in a separate service with authenticated approvers, so the
audit trail's "who approved" can be trusted. A speed bump was rejected because it could be mistaken
for security.

## Consequences
No code change. The README limits section must say this plainly, and the demo must not claim that
the agent "cannot" approve, only that the MCP server gives it no way to.

## How we'd know it's wrong
Any write-up or demo claims the agent is prevented from approving, or an approval appears in the
store that no human made.
