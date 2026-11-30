"""SQLite serialization for grant issue, use and revocation across processes.

No migration of production records: legacy incomplete grants stay unusable.
The object store projects grants; this store pins issued scope and serializes
authority. A crash or inconsistent ledger conservatively blocks reuse.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager


@contextmanager
def authority_transaction(ledger_path: str):
    path = os.getenv("AUTHORITY_DB_PATH") or ledger_path + ".authority.sqlite3"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS grants (id TEXT PRIMARY KEY, approval_id TEXT UNIQUE NOT NULL, "
                   "scope TEXT NOT NULL, scope_digest TEXT NOT NULL, operator TEXT NOT NULL, "
                   "approval_digest TEXT NOT NULL, uses INTEGER NOT NULL DEFAULT 0, "
                   "spent TEXT NOT NULL DEFAULT '0', status TEXT NOT NULL DEFAULT 'active', "
                   "revoked_at TEXT, revocation_reason TEXT)")
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def stored_scope(row):
    from services.execution_scope import ExecutionScope
    return ExecutionScope.model_validate(json.loads(row["scope"]))
