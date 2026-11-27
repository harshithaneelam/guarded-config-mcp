# 0006 — Where dry-run validation comes from

Status: Accepted · Date: 2026-11-27 · Decided by: Harshitha

## Context
`propose_change` should reject invalid values when the change is proposed, so a human never approves
a change that is bound to fail at apply time.

## Options
- The server keeps its own copy of the rules, with a drift test against the MOCK's rules.
- The MOCK API gets a validate-only endpoint (e.g. `PUT ...?dry_run=true`).
- No validation at proposal time; invalid values fail only at apply.

## Decision
The server keeps its own copy of the rules next to the MANIFEST. A drift test runs a table of sample
values (valid and invalid) through both the server's validators and the MOCK's validators and fails if
they disagree. This works for products that offer no dry-run API, which many real SaaS APIs don't.

## Consequences
The rules exist twice; the drift test is what keeps them honest. The MOCK still validates on write, so
a rule the server misses is caught at apply time instead of silently written.

## How we'd know it's wrong
The drift test is deleted or skipped, or a proposal that passed validation is rejected with 422 at apply.
