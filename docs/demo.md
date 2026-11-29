# 60-second demo

What it shows: an agent can propose a change, can't apply it until a human approves, applies it exactly
once, and can undo it the same way. Everything is audited and costed. The API behind it is a MOCK.

## Before recording (not on camera)

- Commit everything; `git status` is clean (so `server_info` shows `git_dirty: false`).
- Delete `guarded.db` if it exists, so the audit and cost reports start empty.
- Window A: start the MOCK API (`... uvicorn guarded_config.mock_api.app:create_app --factory --port 8765`).
- Window B: PowerShell in the repo folder, font large enough to read.
- A new Claude Code session in the repo folder, with `guarded-config` connected (`/mcp`).
- Screen layout: Claude on the left, window B on the right, window A's log visible at the bottom.

## Script

| Time | On screen | Say (roughly) |
|---|---|---|
| 0:00 | Claude | "This agent manages SaaS configuration through an MCP server I built. The API behind it is a mock. Watch what it can and can't do." |
| 0:05 | Claude: *Set annual leave to 30 days.* | "It can only propose. Nothing has changed: that's a dry run with an ID." |
| 0:15 | Claude: *Apply it.* | "Applying an unapproved change is refused. No tool on the server can approve; only a human can." |
| 0:22 | Window B: `approve <id> --as "Harshitha Neelam"` | "I approve it out of band." |
| 0:28 | Claude: *Apply it.* Point at window A's single PUT. | "Applied once: one write in the API's own log. Asking again gets 'already applied'." |
| 0:38 | Claude: *Undo that change.* then window B approve, then *Apply the rollback.* | "Undo is just another proposal and needs approval too. Back to 24, but at version 3: versions only go up." |
| 0:50 | Window B: `audit`, then `costs` | "Every step is audited in the same transaction as the change, append-only. Every tool call is costed: time, API calls, estimated tokens. The estimate is labelled, because the server can't see the model's real tokens." |
| 0:58 | — | "Each of these guards was made to fail on purpose before I trusted it. That's in the repo." |

## If something goes wrong on camera

- MOCK not running → the agent says "MOCK API unreachable". Start window A and ask again. (In one rehearsal the
  agent started it itself; don't rely on that.)
- Approval "didn't take" → check `--db` points at the same `guarded.db` the server uses (`.mcp.json`).
- Server refuses to start with a layout-version error → delete the old `guarded.db`.

## Don't say

- That the agent *cannot* approve. Say the server gives it **no way to**; an agent with a shell could run the
  approver CLI (decision 0007).
- That token numbers are real. They are estimates.
- That this runs against a real product. It's a mock.

## Optional 30-second extension: the stale guard

Propose a change, edit the same setting directly on the MOCK (`Invoke-RestMethod -Method Put ...`, see
docs/manual-checks.md, M4 step 6), approve, then apply: refused as stale, and the direct edit survives.
