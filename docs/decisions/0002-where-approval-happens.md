# 0002 — Where approval happens

Status: Accepted · Date: 2026-11-27 · Decided by: Harshitha

## Context
A change must be approved by a human before `apply_change` writes it to the MOCK API.

## Options
- Approve as an MCP tool.
- Out-of-band approver CLI.
- MCP elicitation.

## Decision
Out-of-band approver CLI. An MCP approve tool would let the agent approve its own change.
`apply_change` only checks the proposal's status; no MCP tool can approve.

## Consequences
Known limit: approvals live in a local SQLite file the server process could technically write; the guarantee is "no tool exposes approval", not OS-level isolation.

## How we'd know it's wrong
Any MCP tool, or any argument to one, can move a proposal to approved.
