# PLAN — guarded-config-mcp

The SaaS configuration API in this project is a MOCK.

**Status: complete (2026-11-29).** All milestones M0–M8 are done; see the README for results and limits.

## Milestones
- **M0** — Skeleton: project layout, smoke tests, CLAUDE.md, plan, decision records.
- **M1** — MOCK config API (separate FastAPI app).
- **M2** — Read-only MCP tools: `list_settings`, `get_setting`, `capabilities`, `server_info`.
- **M3** — Dry-run `propose_change`.
- **M4** — Out-of-band approval guard on `apply_change`.
- **M5** — Concurrency + stale-version guard.
- **M6** — Audit (+ rollback as a stretch goal).
- **M7** — Per-call cost tracking.
- **M8** — Review docs/guard-checks.md end to end, README, demo plan.

## Decisions (made by Harshitha, 2026-11-27)
- **D1** — HR/payroll-style MOCK settings with validation; one tenant fixed per server process, no tool takes `tenant_id`. → [0001](docs/decisions/0001-mock-domain-and-tenancy.md)
- **D2** — Out-of-band approval via an approver CLI; no MCP tool can approve; `apply_change` only checks status. → [0002](docs/decisions/0002-where-approval-happens.md)
- **D3** — Optimistic concurrency: proposal stores `base_version`, mock does compare-and-set (409 on mismatch); a proposal is claimed (approved→applying) with one conditional UPDATE before the write, so two applies can't both proceed; the store and the MOCK API are not one transaction (see 0003). → [0003](docs/decisions/0003-concurrency-and-staleness.md)
- **D4** — Server-side cost tracking: calls, latency, request/response bytes, ESTIMATED output tokens (labelled estimate). Real model tokens via a demo harness is a stretch goal. → [0004](docs/decisions/0004-cost-tracking.md)
- **D5** — MOCK API is a separate FastAPI app called over httpx; tests use httpx ASGI transport; demo over stdio. → [0005](docs/decisions/0005-mock-boundary-and-transport.md)
- **D6** — Dry-run validation: the server keeps its own copy of the rules, guarded by a drift test against the MOCK's rules. → [0006](docs/decisions/0006-dry-run-validation-source.md)
- **D7** — An agent with a shell could run the approver CLI: documented as a limit (threat model in README), no speed bump. → [0007](docs/decisions/0007-agent-with-a-shell-and-the-approver.md)

## Guard-break method
Done in the step that builds each guard, not batched in M8: each guard is disabled by a throwaway
edit, its test is shown failing, and the edit is reverted with `git checkout`. The output is saved
in `docs/guard-checks.md`. There are no disable-guard flags in product code.

## Out of scope
- Real SaaS
- OAuth/OIDC
- Browser automation
- Kubernetes
- Multi-process deployment
- Streamable HTTP transport
