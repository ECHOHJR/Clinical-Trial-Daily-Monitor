from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Iterable, Iterator

from clinical_monitor.models import NormalizedRecord, RawPayload, RunLog


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS records (
                    source TEXT NOT NULL,
                    source_record_id TEXT NOT NULL,
                    registry_number TEXT,
                    disclosure_number TEXT,
                    title TEXT NOT NULL,
                    drug TEXT,
                    indication TEXT,
                    protocol_summary TEXT,
                    study_phase TEXT,
                    primary_endpoint TEXT,
                    secondary_endpoint TEXT,
                    sponsor TEXT,
                    first_published_date TEXT,
                    last_updated_date TEXT,
                    detail_url TEXT,
                    raw_hash TEXT,
                    captured_at TEXT NOT NULL,
                    PRIMARY KEY (source, source_record_id)
                );

                CREATE TABLE IF NOT EXISTS raw_payloads (
                    source TEXT NOT NULL,
                    source_record_id TEXT NOT NULL,
                    payload_type TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    captured_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS run_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL,
                    new_count INTEGER NOT NULL,
                    updated_count INTEGER NOT NULL,
                    failed_count INTEGER NOT NULL,
                    message TEXT
                );

                CREATE TABLE IF NOT EXISTS source_state (
                    source TEXT PRIMARY KEY,
                    last_success_at TEXT,
                    last_cursor TEXT,
                    state_json TEXT
                );
                """
            )
            self._ensure_column(connection, "records", "study_phase", "TEXT")

    def _ensure_column(
        self,
        connection: sqlite3.Connection,
        table_name: str,
        column_name: str,
        column_definition: str,
    ) -> None:
        columns = {
            row["name"]
            for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        if column_name in columns:
            return
        connection.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_definition}"
        )

    def upsert_records(self, records: Iterable[NormalizedRecord]) -> int:
        rows = [record.model_dump(mode="json") for record in records]
        if not rows:
            return 0
        with self.connect() as connection:
            self._upsert_records_rows(connection, rows)
        return len(rows)

    def replace_source_window_records(
        self,
        source: str,
        start_date: date,
        end_date: date,
        records: Iterable[NormalizedRecord],
        payloads: Iterable[RawPayload],
    ) -> int:
        record_rows = [record.model_dump(mode="json") for record in records]
        payload_rows = [payload.model_dump(mode="json") for payload in payloads]

        with self.connect() as connection:
            existing_ids = {
                row["source_record_id"]
                for row in connection.execute(
                    """
                    SELECT source_record_id
                    FROM records
                    WHERE source = ?
                      AND first_published_date >= ?
                      AND first_published_date <= ?
                    """,
                    (source, start_date.isoformat(), end_date.isoformat()),
                ).fetchall()
            }
            payload_ids = {row["source_record_id"] for row in payload_rows}
            ids_to_clear = sorted(existing_ids | payload_ids)

            if ids_to_clear:
                placeholders = ", ".join("?" for _ in ids_to_clear)
                connection.execute(
                    f"DELETE FROM raw_payloads WHERE source = ? AND source_record_id IN ({placeholders})",
                    [source, *ids_to_clear],
                )

            connection.execute(
                """
                DELETE FROM records
                WHERE source = ?
                  AND first_published_date >= ?
                  AND first_published_date <= ?
                """,
                (source, start_date.isoformat(), end_date.isoformat()),
            )

            if record_rows:
                self._upsert_records_rows(connection, record_rows)
            if payload_rows:
                self._insert_raw_payload_rows(connection, payload_rows)

        return len(record_rows)

    def save_raw_payloads(self, payloads: Iterable[RawPayload]) -> int:
        rows = [payload.model_dump(mode="json") for payload in payloads]
        if not rows:
            return 0
        with self.connect() as connection:
            self._insert_raw_payload_rows(connection, rows)
        return len(rows)

    def _upsert_records_rows(
        self,
        connection: sqlite3.Connection,
        rows: list[dict],
    ) -> None:
        connection.executemany(
            """
            INSERT INTO records (
                source, source_record_id, registry_number, disclosure_number,
                title, drug, indication, protocol_summary, study_phase, primary_endpoint,
                secondary_endpoint, sponsor, first_published_date,
                last_updated_date, detail_url, raw_hash, captured_at
            ) VALUES (
                :source, :source_record_id, :registry_number, :disclosure_number,
                :title, :drug, :indication, :protocol_summary, :study_phase, :primary_endpoint,
                :secondary_endpoint, :sponsor, :first_published_date,
                :last_updated_date, :detail_url, :raw_hash, :captured_at
            )
            ON CONFLICT(source, source_record_id) DO UPDATE SET
                registry_number=excluded.registry_number,
                disclosure_number=excluded.disclosure_number,
                title=excluded.title,
                drug=excluded.drug,
                indication=excluded.indication,
                protocol_summary=excluded.protocol_summary,
                study_phase=excluded.study_phase,
                primary_endpoint=excluded.primary_endpoint,
                secondary_endpoint=excluded.secondary_endpoint,
                sponsor=excluded.sponsor,
                first_published_date=excluded.first_published_date,
                last_updated_date=excluded.last_updated_date,
                detail_url=excluded.detail_url,
                raw_hash=excluded.raw_hash,
                captured_at=excluded.captured_at
            """,
            rows,
        )

    def _insert_raw_payload_rows(
        self,
        connection: sqlite3.Connection,
        rows: list[dict],
    ) -> None:
        connection.executemany(
            """
            INSERT INTO raw_payloads (
                source, source_record_id, payload_type, payload, payload_hash, captured_at
            ) VALUES (
                :source, :source_record_id, :payload_type, :payload, :payload_hash, :captured_at
            )
            """,
            rows,
        )

    def save_run_log(self, run_log: RunLog) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO run_logs (
                    job_name, source, started_at, finished_at, status,
                    new_count, updated_count, failed_count, message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_log.job_name,
                    run_log.source,
                    run_log.started_at.isoformat(),
                    run_log.finished_at.isoformat() if run_log.finished_at else None,
                    run_log.status,
                    run_log.new_count,
                    run_log.updated_count,
                    run_log.failed_count,
                    run_log.message,
                ),
            )

    def update_source_state(self, source: str, state: dict) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO source_state (source, last_success_at, last_cursor, state_json)
                VALUES (?, CURRENT_TIMESTAMP, ?, ?)
                ON CONFLICT(source) DO UPDATE SET
                    last_success_at=CURRENT_TIMESTAMP,
                    last_cursor=excluded.last_cursor,
                    state_json=excluded.state_json
                """,
                (source, state.get("cursor"), json.dumps(state, ensure_ascii=True)),
            )

    def get_records_by_first_published_date(self, target_date: date) -> list[NormalizedRecord]:
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    source, source_record_id, registry_number, disclosure_number,
                    title, drug, indication, protocol_summary, study_phase, primary_endpoint,
                    secondary_endpoint, sponsor, first_published_date,
                    last_updated_date, detail_url, raw_hash, captured_at
                FROM records
                WHERE first_published_date = ?
                ORDER BY source, registry_number, disclosure_number, source_record_id
                """,
                (target_date.isoformat(),),
            ).fetchall()

        return [NormalizedRecord(**dict(row)) for row in rows]
