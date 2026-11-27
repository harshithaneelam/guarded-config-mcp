# 0004 — Cost tracking

Status: Accepted · Date: 2026-11-27 · Decided by: Harshitha

## Context
We want per-call cost data, but the MCP server cannot see the model's tokens.

## Options
- Server-side metrics only.
- Real model tokens from the client side.

## Decision
Server-side: calls, latency, request/response bytes, and ESTIMATED output tokens, clearly labelled as an
estimate. Counts are read from the server's own log. Stretch goal: real tokens from a demo harness using
API usage fields (API key via env var only).

## Consequences
Numbers describe tool traffic, not model spend; reports must keep the estimate label.

## How we'd know it's wrong
An estimate is shown as a real token count, or counts disagree with the server's own log.
