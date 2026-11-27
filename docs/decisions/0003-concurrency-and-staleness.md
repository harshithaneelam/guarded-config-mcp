# 0003 — Concurrency and staleness

Status: Accepted · Date: 2026-11-27 · Decided by: Harshitha

## Context
A setting can change between propose and apply, and the same approved proposal could be applied twice.

## Options
- In-process lock.
- Optimistic concurrency.

## Decision
Optimistic concurrency. The proposal stores `base_version`, and the MOCK API does compare-and-set
(409 on mismatch). Before writing, `apply_change` claims the proposal with one conditional UPDATE
(approved → applying), so two concurrent applies can't both proceed. The compare-and-set is a second
layer: a repeated write against the old version gets a 409. A lock wouldn't catch someone changing
the setting between propose and apply.

## Consequences
A stale proposal fails with 409 and must be proposed again. The approval store and the MOCK API are
not one transaction: a crash after the write but before marking "applied" leaves the proposal in
"applying", which is reported for a human to check and never retried automatically.

## How we'd know it's wrong
A change lands over a newer version, or one proposal is applied more than once.
