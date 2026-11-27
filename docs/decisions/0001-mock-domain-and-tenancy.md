# 0001 — MOCK domain and tenancy

Status: Accepted · Date: 2026-11-27 · Decided by: Harshitha

## Context
The MOCK API needs settings where a bad change matters, and the agent must not reach another tenant.

## Options
- Generic feature flags vs HR/payroll-style settings.
- Tenant as a tool argument vs tenant fixed per server process.

## Decision
HR/payroll-style MOCK settings with validation, e.g. `leave.annual_days` (0–60), `payroll.cutoff_day` (1–28),
and an approval-chain list. Tenant is fixed per server process, so the agent cannot even request another
tenant. The MOCK API also rejects a tenant mismatch, as a second layer.

## Consequences
Validation gives real failure cases to test. Serving another tenant needs another server process.

## How we'd know it's wrong
A tool schema gains a tenant argument, or a request for another tenant reaches the MOCK API and succeeds.
