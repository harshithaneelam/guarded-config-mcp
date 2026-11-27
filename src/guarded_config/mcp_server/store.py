"""Proposal store: SQLite via the stdlib, plain functions, one connection per call.

Values are stored as JSON text. An unset setting's old value is stored as SQL NULL.
Every status change is one conditional UPDATE (WHERE ... AND status = <expected>); it took
effect only if exactly one row changed, so two callers can never both make the same move.

Status flow:  pending → approved | rejected      (decide: the approver CLI, humans only)
              approved → applying                (claim_for_apply: apply_change)
              applying → applied | failed        (mark_applied / mark_failed)

No migrations: a database created before a column was added must be deleted and recreated.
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
    failure_reason  TEXT
)
"""
DECISIONS = ("approved", "rejected")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def open_db(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(path: str | Path) -> None:
    # closing() closes the connection; `with conn` commits (or rolls back on error).
    with closing(open_db(path)) as conn, conn:
        conn.execute(SCHEMA)


def row_to_proposal(row: sqlite3.Row) -> dict[str, Any]:
    proposal = dict(row)
    proposal["old_value"] = None if row["old_value"] is None else json.loads(row["old_value"])
    proposal["new_value"] = json.loads(row["new_value"])
    return proposal


def create_proposal(
    path: str | Path, tenant: str, key: str, old_value: Any, base_version: int, new_value: Any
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
    }
    with closing(open_db(path)) as conn, conn:
        conn.execute(
            "INSERT INTO proposals (change_id, tenant, key, old_value, base_version, new_value, status, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                proposal["change_id"],
                tenant,
                key,
                None if old_value is None else json.dumps(old_value),
                base_version,
                json.dumps(new_value),
                proposal["status"],
                proposal["created_at"],
            ),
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


def update_one(path: str | Path, sql: str, params: tuple[Any, ...]) -> bool:
    """Run one conditional UPDATE; True only if it changed exactly one row."""
    with closing(open_db(path)) as conn, conn:
        return conn.execute(sql, params).rowcount == 1


def decide(
    path: str | Path, tenant: str, change_id: str, decision: str, by: str, reason: str | None = None
) -> bool:
    """pending → approved | rejected. For the approver CLI only; never called by the MCP server."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    if not by or not by.strip():
        raise ValueError("the deciding person's name must be non-blank")
    return update_one(
        path,
        "UPDATE proposals SET status = ?, decided_by = ?, decided_at = ?, decision_reason = ?"
        " WHERE change_id = ? AND tenant = ? AND status = 'pending'",
        (decision, by.strip(), now(), reason, change_id, tenant),
    )


def claim_for_apply(path: str | Path, tenant: str, change_id: str) -> bool:
    """approved → applying. Only one caller can win this for a given proposal."""
    return update_one(
        path,
        "UPDATE proposals SET status = 'applying' WHERE change_id = ? AND tenant = ? AND status = 'approved'",
        (change_id, tenant),
    )


def mark_applied(path: str | Path, tenant: str, change_id: str, version: int) -> bool:
    """applying → applied, recording the version the MOCK API reported."""
    return update_one(
        path,
        "UPDATE proposals SET status = 'applied', applied_at = ?, applied_version = ?"
        " WHERE change_id = ? AND tenant = ? AND status = 'applying'",
        (now(), version, change_id, tenant),
    )


def mark_failed(path: str | Path, tenant: str, change_id: str, reason: str) -> bool:
    """applying → failed, recording why."""
    return update_one(
        path,
        "UPDATE proposals SET status = 'failed', failure_reason = ?"
        " WHERE change_id = ? AND tenant = ? AND status = 'applying'",
        (reason, change_id, tenant),
    )
