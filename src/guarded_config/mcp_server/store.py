"""Proposal and audit store: SQLite via the stdlib, plain functions, one connection per call.

Values are stored as JSON text. An unset setting's old value is stored as SQL NULL.
Every status change is one conditional UPDATE (WHERE ... AND status = <expected>); it took
effect only if exactly one row changed, so two callers can never both make the same move.

Status flow:  pending → approved | rejected      (decide: the approver CLI, humans only)
              approved → applying                (claim_for_apply: apply_change)
              applying → applied | failed        (mark_applied / mark_failed)

Audit: audit_events is append-only (triggers refuse UPDATE and DELETE). A state change writes its
event on the same connection, in the same transaction, so both happen or neither does.
Refusals change no state and are recorded on their own with record_event.

Telemetry: tool_calls holds one row per MCP tool call (decision 0004). It is not append-only and
not part of any audit transaction; the server writes it fail-open.

No migrations. A new database is stamped with PRAGMA user_version = SCHEMA_VERSION; a file that
already has tables under another version is refused (SchemaMismatch) and must be deleted or migrated.
check_layout does the same check read-only, for callers that must not create anything (the approver CLI).
"""

import json
import math
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 3  # bump whenever SCHEMA changes in a way an older file would not match

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
    change_id       TEXT PRIMARY KEY,
    tenant          TEXT NOT NULL,
    key             TEXT NOT NULL,
    old_value       TEXT,
    base_version    INTEGER NOT NULL,
    new_value       TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN
                        ('pending', 'approved', 'applying', 'applied', 'rejected', 'failed')),
    created_at      TEXT NOT NULL,
    decided_by      TEXT,
    decided_at      TEXT,
    decision_reason TEXT,
    applied_at      TEXT,
    applied_version INTEGER,
    failure_reason  TEXT,
    rollback_of     TEXT
);
CREATE TABLE IF NOT EXISTS audit_events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT NOT NULL,
    tenant    TEXT NOT NULL,
    change_id TEXT,
    event     TEXT NOT NULL CHECK (event IN
                  ('proposed', 'propose_refused', 'approved', 'rejected', 'decide_refused',
                   'apply_started', 'applied', 'apply_refused', 'apply_failed', 'apply_outcome_unknown')),
    actor     TEXT NOT NULL,
    details   TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_events_no_update BEFORE UPDATE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit_events is append-only');
END;
CREATE TRIGGER IF NOT EXISTS audit_events_no_delete BEFORE DELETE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit_events is append-only');
END;
CREATE TABLE IF NOT EXISTS tool_calls (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    at                TEXT,
    tenant            TEXT,
    tool              TEXT,
    ok                INTEGER,
    duration_ms       REAL,
    request_bytes     INTEGER,
    response_bytes    INTEGER,
    est_output_tokens INTEGER,
    mock_http_calls   INTEGER,
    error             TEXT NULL
);
"""
DECISIONS = ("approved", "rejected")
AGENT = "agent"  # actor for everything the MCP server does; CLI decisions use the approver's name


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def open_db(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


class SchemaMismatch(Exception):
    """The database file has tables, but not the layout this build expects."""


def init_db(path: str | Path) -> None:
    # executescript runs several statements and commits them; closing() closes the connection.
    with closing(open_db(path)) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        has_tables = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'").fetchone() is not None
        if has_tables and version != SCHEMA_VERSION:
            raise SchemaMismatch(
                f"database {path} has layout version {version}, but this build needs {SCHEMA_VERSION}; "
                "delete the file or migrate it"
            )
        conn.executescript(SCHEMA + f"PRAGMA user_version = {SCHEMA_VERSION};")


def check_layout(path: str | Path) -> None:
    """Raise SchemaMismatch unless an existing file has this build's layout version. Opens the file
    read-only (SQLite URI mode=ro), so it never creates a file or tables; a missing file is an
    sqlite3.OperationalError."""
    uri = Path(path).absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version != SCHEMA_VERSION:
        raise SchemaMismatch(
            f"database {path} has layout version {version}, but this build needs {SCHEMA_VERSION}; "
            "delete the file or migrate it"
        )


def insert_event(
    conn: sqlite3.Connection, *, at: str, tenant: str, change_id: str | None, event: str, actor: str, details: dict
) -> None:
    """Append one audit event on the caller's connection, so inside the caller's transaction."""
    conn.execute(
        "INSERT INTO audit_events (at, tenant, change_id, event, actor, details) VALUES (?, ?, ?, ?, ?, ?)",
        (at, tenant, change_id, event, actor, json.dumps(details)),
    )


def record_event(path: str | Path, tenant: str, change_id: str | None, event: str, actor: str, details: dict) -> None:
    """Record an event that goes with no state change (a refusal, or an outcome nobody knows yet)."""
    with closing(open_db(path)) as conn, conn:
        insert_event(conn, at=now(), tenant=tenant, change_id=change_id, event=event, actor=actor, details=details)


def list_events(path: str | Path, tenant: str, change_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM audit_events WHERE tenant = ?"
    params: tuple[Any, ...] = (tenant,)
    if change_id is not None:
        sql += " AND change_id = ?"
        params += (change_id,)
    with closing(open_db(path)) as conn:
        rows = conn.execute(sql + " ORDER BY id", params).fetchall()
    return [{**dict(row), "details": json.loads(row["details"])} for row in rows]


def row_to_proposal(row: sqlite3.Row) -> dict[str, Any]:
    proposal = dict(row)
    proposal["old_value"] = None if row["old_value"] is None else json.loads(row["old_value"])
    proposal["new_value"] = json.loads(row["new_value"])
    return proposal


def create_proposal(
    path: str | Path,
    tenant: str,
    key: str,
    old_value: Any,
    base_version: int,
    new_value: Any,
    rollback_of: str | None = None,
) -> dict[str, Any]:
    proposal = {
        "change_id": uuid.uuid4().hex,
        "tenant": tenant,
        "key": key,
        "old_value": old_value,
        "base_version": base_version,
        "new_value": new_value,
        "status": "pending",
        "created_at": now(),
        "rollback_of": rollback_of,
    }
    with closing(open_db(path)) as conn, conn:
        conn.execute(
            "INSERT INTO proposals"
            " (change_id, tenant, key, old_value, base_version, new_value, status, created_at, rollback_of)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                proposal["change_id"],
                tenant,
                key,
                None if old_value is None else json.dumps(old_value),
                base_version,
                json.dumps(new_value),
                proposal["status"],
                proposal["created_at"],
                rollback_of,
            ),
        )
        insert_event(
            conn,
            at=proposal["created_at"],
            tenant=tenant,
            change_id=proposal["change_id"],
            event="proposed",
            actor=AGENT,
            details={
                "key": key,
                "from": old_value,
                "base_version": base_version,
                "to": new_value,
                "rollback_of": rollback_of,
            },
        )
    return proposal


def get_proposal(path: str | Path, tenant: str, change_id: str) -> dict[str, Any] | None:
    with closing(open_db(path)) as conn:
        row = conn.execute("SELECT * FROM proposals WHERE change_id = ? AND tenant = ?", (change_id, tenant)).fetchone()
    return None if row is None else row_to_proposal(row)


def list_proposals(path: str | Path, tenant: str, status: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM proposals WHERE tenant = ?"
    params: tuple[Any, ...] = (tenant,)
    if status is not None:
        sql += " AND status = ?"
        params += (status,)
    with closing(open_db(path)) as conn:
        rows = conn.execute(sql + " ORDER BY created_at", params).fetchall()
    return [row_to_proposal(row) for row in rows]


def update_one(path: str | Path, sql: str, params: tuple[Any, ...], event: dict[str, Any] | None) -> bool:
    """Run one conditional UPDATE; True only if it changed exactly one row. When it did and an
    event is given, the event is inserted in the same transaction: if the insert fails, so does the update."""
    with closing(open_db(path)) as conn, conn:
        if conn.execute(sql, params).rowcount != 1:
            return False
        if event is not None:
            insert_event(conn, **event)
        return True


def decide(
    path: str | Path, tenant: str, change_id: str, decision: str, by: str, reason: str | None = None
) -> bool:
    """pending → approved | rejected. For the approver CLI only; never called by the MCP server."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    if not by or not by.strip():
        raise ValueError("the deciding person's name must be non-blank")
    at, name = now(), by.strip()
    return update_one(
        path,
        "UPDATE proposals SET status = ?, decided_by = ?, decided_at = ?, decision_reason = ?"
        " WHERE change_id = ? AND tenant = ? AND status = 'pending'",
        (decision, name, at, reason, change_id, tenant),
        {"at": at, "tenant": tenant, "change_id": change_id, "event": decision, "actor": name,
         "details": {"reason": reason}},
    )


def claim_for_apply(path: str | Path, tenant: str, change_id: str) -> bool:
    """approved → applying, with an apply_started event in the same transaction. Only one caller can
    win this for a given proposal. apply_change follows it with applied, apply_failed or
    apply_outcome_unknown; if the process dies first, apply_started is the last event in the trail."""
    return update_one(
        path,
        "UPDATE proposals SET status = 'applying' WHERE change_id = ? AND tenant = ? AND status = 'approved'",
        (change_id, tenant),
        {"at": now(), "tenant": tenant, "change_id": change_id, "event": "apply_started", "actor": AGENT,
         "details": {}},
    )


def mark_applied(path: str | Path, tenant: str, change_id: str, version: int, details: dict[str, Any]) -> bool:
    """applying → applied, recording the version the MOCK API reported. details: key, from, to."""
    at = now()
    return update_one(
        path,
        "UPDATE proposals SET status = 'applied', applied_at = ?, applied_version = ?"
        " WHERE change_id = ? AND tenant = ? AND status = 'applying'",
        (at, version, change_id, tenant),
        {"at": at, "tenant": tenant, "change_id": change_id, "event": "applied", "actor": AGENT,
         "details": {**details, "version": version}},
    )


def mark_failed(path: str | Path, tenant: str, change_id: str, reason: str) -> bool:
    """applying → failed, recording why."""
    return update_one(
        path,
        "UPDATE proposals SET status = 'failed', failure_reason = ?"
        " WHERE change_id = ? AND tenant = ? AND status = 'applying'",
        (reason, change_id, tenant),
        {"at": now(), "tenant": tenant, "change_id": change_id, "event": "apply_failed", "actor": AGENT,
         "details": {"reason": reason}},
    )


def record_tool_call(
    path: str | Path,
    *,
    at: str,
    tenant: str,
    tool: str,
    ok: bool,
    duration_ms: float,
    request_bytes: int,
    response_bytes: int,
    mock_http_calls: int,
    error: str | None,
) -> None:
    """One tool_calls row. est_output_tokens is an ESTIMATE: ceil(response_bytes / 4)."""
    with closing(open_db(path)) as conn, conn:
        conn.execute(
            "INSERT INTO tool_calls (at, tenant, tool, ok, duration_ms, request_bytes, response_bytes,"
            " est_output_tokens, mock_http_calls, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (at, tenant, tool, int(ok), duration_ms, request_bytes, response_bytes,
             math.ceil(response_bytes / 4), mock_http_calls, error),
        )


def cost_report(path: str | Path, tenant: str) -> dict[str, Any]:
    """Per-tool and total sums over this tenant's tool_calls rows; tools in first-call order."""
    with closing(open_db(path)) as conn:
        first = conn.execute("SELECT at FROM tool_calls WHERE tenant = ? ORDER BY id LIMIT 1", (tenant,)).fetchone()
        rows = conn.execute(
            "SELECT tool, COUNT(*) AS calls, SUM(1 - ok) AS errors, SUM(duration_ms) AS total_ms,"
            " SUM(request_bytes) AS request_bytes, SUM(response_bytes) AS response_bytes,"
            " SUM(est_output_tokens) AS est_output_tokens, SUM(mock_http_calls) AS mock_http_calls"
            " FROM tool_calls WHERE tenant = ? GROUP BY tool ORDER BY MIN(id)",
            (tenant,),
        ).fetchall()
    tools = {}
    for row in rows:
        entry = dict(row)
        del entry["tool"]
        entry["avg_ms"] = entry["total_ms"] / entry["calls"]
        tools[row["tool"]] = entry
    fields = ("calls", "errors", "total_ms", "request_bytes", "response_bytes", "est_output_tokens", "mock_http_calls")
    totals: dict[str, Any] = {field: sum(entry[field] for entry in tools.values()) for field in fields}
    totals["avg_ms"] = totals["total_ms"] / totals["calls"] if totals["calls"] else 0.0
    return {"tenant": tenant, "since": None if first is None else first["at"], "tools": tools, "totals": totals}
