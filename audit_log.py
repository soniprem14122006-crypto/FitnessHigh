"""SQLite-backed, field-level audit logging with a SHA-256 hash chain."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable


class AuditLogError(Exception):
    """Raised when an audit operation cannot be completed safely."""


@dataclass(frozen=True)
class VerificationResult:
    valid: bool
    checked_events: int
    first_invalid_sequence: int | None = None
    reason: str | None = None


_MISSING = object()


def _canonical_json(value: Any) -> str:
    """Stable JSON representation; reject values that cannot be hashed safely."""
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise AuditLogError(f"Value is not JSON-serializable: {exc}") from exc


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    """Flatten nested dictionaries into dotted paths; lists/scalars remain atomic."""
    result: dict[str, Any] = {}
    if isinstance(value, dict):
        for key in sorted(value):
            if not isinstance(key, str):
                raise AuditLogError("Record dictionary keys must be strings.")
            path = f"{prefix}.{key}" if prefix else key
            result.update(_flatten(value[key], path))
    else:
        result[prefix] = value
    return result


def _field_changes(before: dict[str, Any], after: dict[str, Any],
                   ignored_fields: set[str]) -> list[dict[str, Any]]:
    old_flat, new_flat = _flatten(before), _flatten(after)
    changes = []
    for field in sorted(set(old_flat) | set(new_flat)):
        if field in ignored_fields:
            continue
        old, new = old_flat.get(field, _MISSING), new_flat.get(field, _MISSING)
        if old is _MISSING and new is _MISSING:
            continue
        if old is not _MISSING and new is not _MISSING:
            if _canonical_json(old) == _canonical_json(new):
                continue
        changes.append({
            "field": field,
            "old_value": None if old is _MISSING else old,
            "new_value": None if new is _MISSING else new,
            "old_present": old is not _MISSING,
            "new_present": new is not _MISSING,
        })
    # Validate values before opening a transaction.
    for change in changes:
        _canonical_json(change)
    return changes


class AuditLog:
    """Append-only audit log.

    One row is written per changed field. Rows created by one record_change call
    are committed atomically and form consecutive links in the global chain.
    """

    GENESIS_HASH = "0" * 64

    def __init__(self, database: str = "fitnesshigh_audit.db",
                 ignored_fields: Iterable[str] = ()) -> None:
        self.database = database
        self.ignored_fields = set(ignored_fields)
        self._lock = threading.RLock()
        try:
            self._connection = sqlite3.connect(
                database, timeout=30, isolation_level=None,
                check_same_thread=False
            )
            self._connection.row_factory = sqlite3.Row
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.execute("PRAGMA foreign_keys=ON")
            self._create_schema()
        except sqlite3.Error as exc:
            raise AuditLogError(f"Could not initialize audit database: {exc}") from exc

    def _create_schema(self) -> None:
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS audit_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                actor TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                field TEXT NOT NULL,
                old_value_json TEXT,
                new_value_json TEXT,
                old_present INTEGER NOT NULL,
                new_present INTEGER NOT NULL,
                metadata_json TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL
            )
        """)
        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_entity "
            "ON audit_events(entity_type, entity_id, sequence)"
        )

    @staticmethod
    def _hash_payload(payload: dict[str, Any]) -> str:
        return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()

    def record_change(self, entity_type: str, entity_id: str, actor: str,
                      before: dict[str, Any], after: dict[str, Any],
                      metadata: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Record changed fields. Returns inserted event dictionaries.

        A missing key differs from a key whose value is JSON null. An unchanged
        record produces an empty list and does not add an event.
        """
        if not all(isinstance(v, str) and v.strip()
                   for v in (entity_type, entity_id, actor)):
            raise AuditLogError("entity_type, entity_id and actor must be non-empty strings.")
        if not isinstance(before, dict) or not isinstance(after, dict):
            raise AuditLogError("before and after must be dictionaries.")
        metadata = {} if metadata is None else metadata
        if not isinstance(metadata, dict):
            raise AuditLogError("metadata must be a dictionary.")
        changes = _field_changes(before, after, self.ignored_fields)
        metadata_json = _canonical_json(metadata)
        if not changes:
            return []

        inserted: list[dict[str, Any]] = []
        with self._lock:
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                row = self._connection.execute(
                    "SELECT event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
                ).fetchone()
                previous_hash = row["event_hash"] if row else self.GENESIS_HASH

                for change in changes:
                    occurred_at = datetime.now(timezone.utc).isoformat()
                    event = {
                        "event_id": str(uuid.uuid4()),
                        "entity_type": entity_type,
                        "entity_id": entity_id,
                        "actor": actor,
                        "occurred_at": occurred_at,
                        **change,
                        "metadata": metadata,
                        "previous_hash": previous_hash,
                    }
                    event_hash = self._hash_payload(event)
                    self._connection.execute("""
                        INSERT INTO audit_events (
                            event_id, entity_type, entity_id, actor, occurred_at,
                            field, old_value_json, new_value_json, old_present,
                            new_present, metadata_json, previous_hash, event_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        event["event_id"], entity_type, entity_id, actor,
                        occurred_at, change["field"],
                        _canonical_json(change["old_value"]) if change["old_present"] else None,
                        _canonical_json(change["new_value"]) if change["new_present"] else None,
                        int(change["old_present"]), int(change["new_present"]),
                        metadata_json, previous_hash, event_hash
                    ))
                    event["event_hash"] = event_hash
                    inserted.append(event)
                    previous_hash = event_hash
                self._connection.execute("COMMIT")
                return inserted
            except Exception as exc:
                try:
                    self._connection.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                if isinstance(exc, AuditLogError):
                    raise
                raise AuditLogError(f"Could not append audit event: {exc}") from exc

    def verify(self) -> VerificationResult:
        """Recompute the entire chain and report the first invalid row."""
        with self._lock:
            try:
                rows = self._connection.execute(
                    "SELECT * FROM audit_events ORDER BY sequence ASC"
                ).fetchall()
            except sqlite3.Error as exc:
                raise AuditLogError(f"Could not read audit events: {exc}") from exc

            previous_hash = self.GENESIS_HASH
            expected_sequence = 1
            for row in rows:
                sequence = row["sequence"]
                if sequence != expected_sequence:
                    return VerificationResult(False, expected_sequence - 1,
                                              sequence, "Sequence gap or reordering.")
                if row["previous_hash"] != previous_hash:
                    return VerificationResult(False, expected_sequence - 1,
                                              sequence, "Previous-hash link mismatch.")
                try:
                    event = {
                        "event_id": row["event_id"],
                        "entity_type": row["entity_type"],
                        "entity_id": row["entity_id"],
                        "actor": row["actor"],
                        "occurred_at": row["occurred_at"],
                        "field": row["field"],
                        "old_value": json.loads(row["old_value_json"]) if row["old_present"] else None,
                        "new_value": json.loads(row["new_value_json"]) if row["new_present"] else None,
                        "old_present": bool(row["old_present"]),
                        "new_present": bool(row["new_present"]),
                        "metadata": json.loads(row["metadata_json"]),
                        "previous_hash": row["previous_hash"],
                    }
                    calculated = self._hash_payload(event)
                except (ValueError, TypeError, AuditLogError) as exc:
                    return VerificationResult(False, expected_sequence - 1,
                                              sequence, f"Invalid event data: {exc}")
                if calculated != row["event_hash"]:
                    return VerificationResult(False, expected_sequence - 1,
                                              sequence, "Event hash mismatch.")
                previous_hash = row["event_hash"]
                expected_sequence += 1
            return VerificationResult(True, len(rows))

    def get_events(self, entity_type: str | None = None,
                   entity_id: str | None = None) -> list[dict[str, Any]]:
        """Return events in append order, optionally filtered by entity."""
        query = "SELECT * FROM audit_events"
        clauses, params = [], []
        if entity_type is not None:
            clauses.append("entity_type = ?")
            params.append(entity_type)
        if entity_id is not None:
            clauses.append("entity_id = ?")
            params.append(entity_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY sequence ASC"
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        result = []
        for row in rows:
            result.append({
                "sequence": row["sequence"], "event_id": row["event_id"],
                "entity_type": row["entity_type"], "entity_id": row["entity_id"],
                "actor": row["actor"], "occurred_at": row["occurred_at"],
                "field": row["field"],
                "old_value": json.loads(row["old_value_json"]) if row["old_present"] else None,
                "new_value": json.loads(row["new_value_json"]) if row["new_present"] else None,
                "old_present": bool(row["old_present"]),
                "new_present": bool(row["new_present"]),
                "metadata": json.loads(row["metadata_json"]),
                "previous_hash": row["previous_hash"], "event_hash": row["event_hash"],
            })
        return result

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> "AuditLog":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
