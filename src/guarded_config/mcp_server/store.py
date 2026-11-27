"""Proposal store: SQLite via the stdlib, plain functions, one connection per call.

Values are stored as JSON text. An unset setting's old value is stored as SQL NULL.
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
    change_id    TEXT PRIMARY KEY,
    tenant       TEXT NOT NULL,
    key          TEXT NOT NULL,
    old_value    TEXT,
    base_version INTEGER NOT NULL,
    new_value    TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN
                     ('pending', 'approved', 'applying', 'applied', 'rejected', 'failed')),
    created_at   TEXT NOT NULL
)
"""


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
        "created_at": datetime.now(timezone.utc).isoformat(),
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
