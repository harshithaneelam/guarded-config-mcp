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

No migrations: a database created before a column or table was added must be deleted and recreated.
"""

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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
                   'applied', 'apply_refused', 'apply_failed', 'apply_outcome_unknown')),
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
"""
DECISIONS = ("approved", "rejected")
AGENT = "agent"  # actor for everything the MCP server does; CLI decisions use the approver's name


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def open_db(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(path: str | Path) -> None:
    # executescript runs several statements and commits them; closing() closes the connection.
    with closing(open_db(path)) as conn:
        conn.executescript(SCHEMA)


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
    """approved → applying. Only one caller can win this for a given proposal.
    No event of its own: apply_change follows it with applied, apply_failed or apply_outcome_unknown."""
    return update_one(
        path,
        "UPDATE proposals SET status = 'applying' WHERE change_id = ? AND tenant = ? AND status = 'approved'",
        (change_id, tenant),
        None,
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
