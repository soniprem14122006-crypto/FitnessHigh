"""Supabase PostgreSQL-backed field-level audit logging with SHA-256 hash chain."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv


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
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise AuditLogError(
            f"Value is not JSON-serializable: {exc}"
        ) from exc


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    result = {}

    if isinstance(value, dict):
        for key in sorted(value):
            if not isinstance(key, str):
                raise AuditLogError(
                    "Record dictionary keys must be strings."
                )

            path = f"{prefix}.{key}" if prefix else key
            result.update(_flatten(value[key], path))
    else:
        result[prefix] = value

    return result


def _field_changes(before, after, ignored_fields):
    old_flat = _flatten(before)
    new_flat = _flatten(after)

    changes = []

    for field in sorted(set(old_flat) | set(new_flat)):
        if field in ignored_fields:
            continue

        old = old_flat.get(field, _MISSING)
        new = new_flat.get(field, _MISSING)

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

    for change in changes:
        _canonical_json(change)

    return changes


class AuditLog:
    """Supabase PostgreSQL audit log."""

    GENESIS_HASH = "0" * 64

    # Serializes writes to the global hash chain.
    LOCK_ID = 847201

    def __init__(
        self,
        database: str | None = None,
        ignored_fields: Iterable[str] = ()
    ):
        load_dotenv()

        self.database = database or os.getenv("DATABASE_URL")

        if not self.database:
            raise AuditLogError(
                "DATABASE_URL not found. Check your .env file."
            )

        self.ignored_fields = set(ignored_fields)
        self._lock = threading.RLock()

        try:
            self._create_schema()
        except Exception as exc:
            raise AuditLogError(
                f"Could not initialize PostgreSQL database: {exc}"
            ) from exc

    @staticmethod
    def _hash_payload(payload: dict[str, Any]) -> str:
        return hashlib.sha256(
            _canonical_json(payload).encode("utf-8")
        ).hexdigest()

    def _connect(self):
        return psycopg.connect(
            self.database,
            row_factory=dict_row,
            connect_timeout=15
        )

    def _create_schema(self):
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS audit_events (
                    sequence BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    event_id TEXT NOT NULL UNIQUE,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    field TEXT NOT NULL,
                    old_value_json TEXT,
                    new_value_json TEXT,
                    old_present BOOLEAN NOT NULL,
                    new_present BOOLEAN NOT NULL,
                    metadata_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_audit_entity
                ON audit_events(entity_type, entity_id, sequence)
            """)

    def record_change(
        self,
        entity_type: str,
        entity_id: str,
        actor: str,
        before: dict[str, Any],
        after: dict[str, Any],
        metadata: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:

        if not all(
            isinstance(v, str) and v.strip()
            for v in (entity_type, entity_id, actor)
        ):
            raise AuditLogError(
                "entity_type, entity_id and actor must be non-empty strings."
            )

        if not isinstance(before, dict) or not isinstance(after, dict):
            raise AuditLogError(
                "before and after must be dictionaries."
            )

        metadata = {} if metadata is None else metadata

        if not isinstance(metadata, dict):
            raise AuditLogError("metadata must be a dictionary.")

        changes = _field_changes(
            before, after, self.ignored_fields
        )

        metadata_json = _canonical_json(metadata)

        if not changes:
            return []

        inserted = []

        with self._lock:
            try:
                with self._connect() as conn:

                    # Prevent simultaneous writers from breaking the chain.
                    conn.execute(
                        "SELECT pg_advisory_xact_lock(%s)",
                        (self.LOCK_ID,)
                    )

                    row = conn.execute("""
                        SELECT event_hash
                        FROM audit_events
                        ORDER BY sequence DESC
                        LIMIT 1
                    """).fetchone()

                    previous_hash = (
                        row["event_hash"]
                        if row else self.GENESIS_HASH
                    )

                    for change in changes:
                        occurred_at = datetime.now(
                            timezone.utc
                        ).isoformat()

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

                        row = conn.execute("""
                            INSERT INTO audit_events (
                                event_id,
                                entity_type,
                                entity_id,
                                actor,
                                occurred_at,
                                field,
                                old_value_json,
                                new_value_json,
                                old_present,
                                new_present,
                                metadata_json,
                                previous_hash,
                                event_hash
                            )
                            VALUES (
                                %s, %s, %s, %s, %s, %s,
                                %s, %s, %s, %s, %s, %s, %s
                            )
                            RETURNING sequence
                        """, (
                            event["event_id"],
                            entity_type,
                            entity_id,
                            actor,
                            occurred_at,
                            change["field"],
                            _canonical_json(change["old_value"])
                            if change["old_present"] else None,
                            _canonical_json(change["new_value"])
                            if change["new_present"] else None,
                            change["old_present"],
                            change["new_present"],
                            metadata_json,
                            previous_hash,
                            event_hash
                        )).fetchone()

                        event["sequence"] = row["sequence"]
                        event["event_hash"] = event_hash

                        inserted.append(event)
                        previous_hash = event_hash

                return inserted

            except Exception as exc:
                if isinstance(exc, AuditLogError):
                    raise

                raise AuditLogError(
                    f"Could not append PostgreSQL audit event: {exc}"
                ) from exc

    def verify(self) -> VerificationResult:
        """Verify the SHA-256 chain."""

        try:
            with self._connect() as conn:
                rows = conn.execute("""
                    SELECT *
                    FROM audit_events
                    ORDER BY sequence ASC
                """).fetchall()

        except Exception as exc:
            raise AuditLogError(
                f"Could not read audit events: {exc}"
            ) from exc

        previous_hash = self.GENESIS_HASH
        previous_sequence = 0

        for index, row in enumerate(rows):

            sequence = row["sequence"]

            if sequence <= previous_sequence:
                return VerificationResult(
                    False,
                    index,
                    sequence,
                    "Sequence ordering error."
                )

            if row["previous_hash"] != previous_hash:
                return VerificationResult(
                    False,
                    index,
                    sequence,
                    "Previous-hash link mismatch."
                )

            try:
                event = {
                    "event_id": row["event_id"],
                    "entity_type": row["entity_type"],
                    "entity_id": row["entity_id"],
                    "actor": row["actor"],
                    "occurred_at": row["occurred_at"],
                    "field": row["field"],
                    "old_value": (
                        json.loads(row["old_value_json"])
                        if row["old_present"] else None
                    ),
                    "new_value": (
                        json.loads(row["new_value_json"])
                        if row["new_present"] else None
                    ),
                    "old_present": row["old_present"],
                    "new_present": row["new_present"],
                    "metadata": json.loads(row["metadata_json"]),
                    "previous_hash": row["previous_hash"],
                }

                calculated = self._hash_payload(event)

            except (ValueError, TypeError, AuditLogError) as exc:
                return VerificationResult(
                    False,
                    index,
                    sequence,
                    f"Invalid event data: {exc}"
                )

            if calculated != row["event_hash"]:
                return VerificationResult(
                    False,
                    index,
                    sequence,
                    "Event hash mismatch."
                )

            previous_hash = row["event_hash"]
            previous_sequence = sequence

        return VerificationResult(True, len(rows))

    def get_events(
        self,
        entity_type: str | None = None,
        entity_id: str | None = None
    ) -> list[dict[str, Any]]:

        query = "SELECT * FROM audit_events"
        clauses = []
        params = []

        if entity_type is not None:
            clauses.append("entity_type = %s")
            params.append(entity_type)

        if entity_id is not None:
            clauses.append("entity_id = %s")
            params.append(entity_id)

        if clauses:
            query += " WHERE " + " AND ".join(clauses)

        query += " ORDER BY sequence ASC"

        try:
            with self._connect() as conn:
                rows = conn.execute(query, params).fetchall()

        except Exception as exc:
            raise AuditLogError(
                f"Could not retrieve audit events: {exc}"
            ) from exc

        result = []

        for row in rows:
            result.append({
                "sequence": row["sequence"],
                "event_id": row["event_id"],
                "entity_type": row["entity_type"],
                "entity_id": row["entity_id"],
                "actor": row["actor"],
                "occurred_at": row["occurred_at"],
                "field": row["field"],
                "old_value": (
                    json.loads(row["old_value_json"])
                    if row["old_present"] else None
                ),
                "new_value": (
                    json.loads(row["new_value_json"])
                    if row["new_present"] else None
                ),
                "old_present": row["old_present"],
                "new_present": row["new_present"],
                "metadata": json.loads(row["metadata_json"]),
                "previous_hash": row["previous_hash"],
                "event_hash": row["event_hash"],
            })

        return result