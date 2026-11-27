# 0005 — MOCK boundary and transport

Status: Accepted · Date: 2026-11-27 · Decided by: Harshitha

## Context
The MCP server needs to talk to the MOCK API in a way that exercises real failure modes.

## Options
- Direct Python import of the MOCK API.
- Separate FastAPI app called over httpx.

## Decision
Separate FastAPI app over httpx; tests use httpx ASGI transport; the demo runs over stdio.
This makes HTTP errors, 404/409 and timeouts testable.

## Consequences
Tests stay off the network but still go through HTTP request/response handling.

## How we'd know it's wrong
Server code imports MOCK API internals directly, or a test needs a real network socket.
