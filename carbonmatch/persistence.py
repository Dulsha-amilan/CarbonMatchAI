"""SQLite persistence for GUI workspaces and execution history."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any


class SQLiteWorkspaceStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS gui_workspaces (
                    workspace_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    input_fingerprint TEXT,
                    ifc_name TEXT,
                    ifc_bytes BLOB,
                    use_uploaded_epd INTEGER NOT NULL DEFAULT 0,
                    epd_name TEXT,
                    epd_bytes BLOB,
                    current_run_id TEXT,
                    approved_proxy_targets_json TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS gui_runs (
                    workspace_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    status TEXT NOT NULL,
                    summary_json TEXT,
                    error_text TEXT,
                    PRIMARY KEY (workspace_id, run_id),
                    FOREIGN KEY (workspace_id)
                        REFERENCES gui_workspaces(workspace_id)
                );
                CREATE TABLE IF NOT EXISTS gui_execution_events (
                    workspace_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    event_json TEXT NOT NULL,
                    PRIMARY KEY (workspace_id, run_id, sequence),
                    FOREIGN KEY (workspace_id, run_id)
                        REFERENCES gui_runs(workspace_id, run_id)
                );
                CREATE TABLE IF NOT EXISTS gui_review_state (
                    workspace_id TEXT NOT NULL,
                    review_key TEXT NOT NULL,
                    state_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (workspace_id, review_key, state_type),
                    FOREIGN KEY (workspace_id)
                        REFERENCES gui_workspaces(workspace_id)
                );
                CREATE TABLE IF NOT EXISTS epd_corpora (
                    corpus_hash TEXT PRIMARY KEY,
                    source_name TEXT NOT NULL,
                    corpus_json TEXT NOT NULL,
                    record_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS epd_records (
                    corpus_hash TEXT NOT NULL,
                    epd_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    material_class TEXT NOT NULL,
                    tier_type TEXT NOT NULL,
                    declared_unit TEXT NOT NULL,
                    gwp_total REAL NOT NULL,
                    valid_until TEXT NOT NULL,
                    country TEXT NOT NULL,
                    source TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    PRIMARY KEY (corpus_hash, epd_id),
                    FOREIGN KEY (corpus_hash)
                        REFERENCES epd_corpora(corpus_hash)
                );
                CREATE TABLE IF NOT EXISTS workspace_epd_corpora (
                    workspace_id TEXT NOT NULL,
                    corpus_hash TEXT NOT NULL,
                    PRIMARY KEY (workspace_id, corpus_hash),
                    FOREIGN KEY (workspace_id)
                        REFERENCES gui_workspaces(workspace_id),
                    FOREIGN KEY (corpus_hash)
                        REFERENCES epd_corpora(corpus_hash)
                );
                """
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat()

    def create_workspace(self, workspace_id: str) -> None:
        now = self._now()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO gui_workspaces (workspace_id, created_at, updated_at)
                VALUES (?, ?, ?)
                """,
                (workspace_id, now, now),
            )

    def workspace_exists(self, workspace_id: str) -> bool:
        with self._connection() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM gui_workspaces WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchone()
                is not None
            )

    def list_workspaces(self) -> list[dict[str, str | None]]:
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT workspace_id, ifc_name, created_at, updated_at
                FROM gui_workspaces
                ORDER BY updated_at DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def save_inputs(
        self,
        workspace_id: str,
        *,
        fingerprint: str,
        ifc_name: str,
        ifc_bytes: bytes,
        use_uploaded_epd: bool,
        epd_name: str | None,
        epd_bytes: bytes | None,
    ) -> bool:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT input_fingerprint FROM gui_workspaces WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown SQLite workspace: {workspace_id}")
            changed = row["input_fingerprint"] != fingerprint
            if changed:
                conn.execute(
                    """
                    UPDATE gui_workspaces
                    SET input_fingerprint = ?, ifc_name = ?, ifc_bytes = ?,
                        use_uploaded_epd = ?, epd_name = ?, epd_bytes = ?,
                        current_run_id = NULL, updated_at = ?
                    WHERE workspace_id = ?
                    """,
                    (
                        fingerprint,
                        ifc_name,
                        ifc_bytes,
                        int(use_uploaded_epd),
                        epd_name,
                        epd_bytes,
                        self._now(),
                        workspace_id,
                    ),
                )
                conn.execute(
                    "DELETE FROM gui_review_state WHERE workspace_id = ?",
                    (workspace_id,),
                )
                conn.execute(
                    """
                    UPDATE gui_workspaces
                    SET approved_proxy_targets_json = '[]'
                    WHERE workspace_id = ?
                    """,
                    (workspace_id,),
                )
            else:
                conn.execute(
                    """
                    UPDATE gui_workspaces
                    SET ifc_name = ?, use_uploaded_epd = ?, epd_name = ?,
                        updated_at = ?
                    WHERE workspace_id = ?
                    """,
                    (
                        ifc_name,
                        int(use_uploaded_epd),
                        epd_name,
                        self._now(),
                        workspace_id,
                    ),
                )
        return changed

    def save_epd_corpus(
        self,
        workspace_id: str | None,
        *,
        source_name: str,
        records: list[dict[str, Any]],
    ) -> str:
        """Persist a complete normalized EPD corpus and link it to a workspace."""
        corpus_json = json.dumps(
            records,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        corpus_hash = sha256(corpus_json.encode("utf-8")).hexdigest()
        now = self._now()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO epd_corpora (
                    corpus_hash, source_name, corpus_json, record_count,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(corpus_hash) DO UPDATE SET
                    source_name = excluded.source_name,
                    corpus_json = excluded.corpus_json,
                    record_count = excluded.record_count,
                    updated_at = excluded.updated_at
                """,
                (corpus_hash, source_name, corpus_json, len(records), now, now),
            )
            conn.execute(
                "DELETE FROM epd_records WHERE corpus_hash = ?",
                (corpus_hash,),
            )
            conn.executemany(
                """
                INSERT INTO epd_records (
                    corpus_hash, epd_id, name, material_class, tier_type,
                    declared_unit, gwp_total, valid_until, country, source,
                    record_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        corpus_hash,
                        record["epd_id"],
                        record["name"],
                        record["material_class"],
                        record["tier_type"],
                        record["declared_unit"],
                        record["gwp_total"],
                        record["valid_until"],
                        record.get("country", "AU"),
                        record.get("source", ""),
                        json.dumps(record, ensure_ascii=False, allow_nan=False),
                    )
                    for record in records
                ],
            )
            if workspace_id is not None:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO workspace_epd_corpora (
                        workspace_id, corpus_hash
                    ) VALUES (?, ?)
                    """,
                    (workspace_id, corpus_hash),
                )
                conn.execute(
                    "UPDATE gui_workspaces SET updated_at = ? WHERE workspace_id = ?",
                    (now, workspace_id),
                )
        return corpus_hash

    def list_epd_records(self, corpus_hash: str) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT record_json
                FROM epd_records
                WHERE corpus_hash = ?
                ORDER BY epd_id
                """,
                (corpus_hash,),
            ).fetchall()
        return [json.loads(row["record_json"]) for row in rows]

    def list_epd_corpora(self) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT c.corpus_hash, c.source_name, c.record_count,
                       c.created_at, c.updated_at
                FROM epd_corpora c
                ORDER BY c.updated_at DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def start_run(self, workspace_id: str, run_id: str) -> None:
        now = self._now()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO gui_runs (
                    workspace_id, run_id, started_at, status
                ) VALUES (?, ?, ?, 'running')
                """,
                (workspace_id, run_id, now),
            )
            conn.execute(
                """
                UPDATE gui_workspaces
                SET current_run_id = ?, updated_at = ?
                WHERE workspace_id = ?
                """,
                (run_id, now, workspace_id),
            )

    def append_event(
        self, workspace_id: str, run_id: str, event: dict[str, Any]
    ) -> None:
        payload = json.dumps(event, ensure_ascii=False, allow_nan=False)
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence
                FROM gui_execution_events
                WHERE workspace_id = ? AND run_id = ?
                """,
                (workspace_id, run_id),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO gui_execution_events (
                    workspace_id, run_id, sequence, event_json
                ) VALUES (?, ?, ?, ?)
                """,
                (workspace_id, run_id, row["next_sequence"], payload),
            )
            conn.execute(
                "UPDATE gui_workspaces SET updated_at = ? WHERE workspace_id = ?",
                (self._now(), workspace_id),
            )

    def save_review_state(
        self,
        workspace_id: str,
        *,
        pending: dict[str, dict[str, Any]],
        answers: dict[str, dict[str, Any]],
        approved_proxy_targets: set[str],
    ) -> None:
        rows = [
            (workspace_id, key, "pending", json.dumps(value, ensure_ascii=False))
            for key, value in pending.items()
        ]
        rows.extend(
            (workspace_id, key, "answer", json.dumps(value, ensure_ascii=False))
            for key, value in answers.items()
        )
        with self._connection() as conn:
            conn.execute(
                "DELETE FROM gui_review_state WHERE workspace_id = ?",
                (workspace_id,),
            )
            conn.executemany(
                """
                INSERT INTO gui_review_state (
                    workspace_id, review_key, state_type, payload_json
                ) VALUES (?, ?, ?, ?)
                """,
                rows,
            )
            conn.execute(
                """
                UPDATE gui_workspaces
                SET approved_proxy_targets_json = ?, updated_at = ?
                WHERE workspace_id = ?
                """,
                (
                    json.dumps(sorted(approved_proxy_targets)),
                    self._now(),
                    workspace_id,
                ),
            )

    def finish_run(
        self,
        workspace_id: str,
        run_id: str,
        *,
        status: str,
        summary_json: str | None = None,
        error_text: str | None = None,
    ) -> None:
        now = self._now()
        with self._connection() as conn:
            conn.execute(
                """
                UPDATE gui_runs
                SET completed_at = ?, status = ?, summary_json = ?, error_text = ?
                WHERE workspace_id = ? AND run_id = ?
                """,
                (now, status, summary_json, error_text, workspace_id, run_id),
            )
            conn.execute(
                "UPDATE gui_workspaces SET updated_at = ? WHERE workspace_id = ?",
                (now, workspace_id),
            )

    def load_workspace(self, workspace_id: str) -> dict[str, Any] | None:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM gui_workspaces WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchone()
            if row is None:
                return None
            state_rows = conn.execute(
                """
                SELECT review_key, state_type, payload_json
                FROM gui_review_state
                WHERE workspace_id = ?
                """,
                (workspace_id,),
            ).fetchall()
            run = None
            events: list[dict[str, Any]] = []
            if row["current_run_id"]:
                run = conn.execute(
                    """
                    SELECT * FROM gui_runs
                    WHERE workspace_id = ? AND run_id = ?
                    """,
                    (workspace_id, row["current_run_id"]),
                ).fetchone()
                events = self._load_events(
                    conn, workspace_id, row["current_run_id"]
                )
        pending = {
            item["review_key"]: json.loads(item["payload_json"])
            for item in state_rows
            if item["state_type"] == "pending"
        }
        answers = {
            item["review_key"]: json.loads(item["payload_json"])
            for item in state_rows
            if item["state_type"] == "answer"
        }
        return {
            **dict(row),
            "summary_json": run["summary_json"] if run else None,
            "last_error": run["error_text"] if run else None,
            "run_status": run["status"] if run else None,
            "pending_reviews": pending,
            "review_answers": answers,
            "approved_proxy_targets": set(
                json.loads(row["approved_proxy_targets_json"] or "[]")
            ),
            "execution_events": events,
        }

    @staticmethod
    def _load_events(
        conn: sqlite3.Connection, workspace_id: str, run_id: str
    ) -> list[dict[str, Any]]:
        rows = conn.execute(
            """
            SELECT event_json FROM gui_execution_events
            WHERE workspace_id = ? AND run_id = ?
            ORDER BY sequence
            """,
            (workspace_id, run_id),
        ).fetchall()
        return [json.loads(row["event_json"]) for row in rows]

    def list_runs(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT run_id, started_at, completed_at, status, summary_json
                FROM gui_runs
                WHERE workspace_id = ?
                ORDER BY started_at DESC
                """,
                (workspace_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def load_run(self, workspace_id: str, run_id: str) -> dict[str, Any] | None:
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM gui_runs
                WHERE workspace_id = ? AND run_id = ?
                """,
                (workspace_id, run_id),
            ).fetchone()
            if row is None:
                return None
            events = self._load_events(conn, workspace_id, run_id)
        return {**dict(row), "events": events}
