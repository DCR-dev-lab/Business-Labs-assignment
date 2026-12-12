"""SQLite persistence for Task 3 projects, SOWs, change orders, and approval gate."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.schemas import ApprovalStatus, ChangeOrderReport, ProjectRecord


def utc_now_iso() -> str:
    """Return ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


class ProjectStore:
    """Thread-safe SQLite store for Meeting-to-SOW projects and human approvals."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    client_name TEXT NOT NULL,
                    project_title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save_project(self, record: ProjectRecord) -> ProjectRecord:
        """Insert or update a full ProjectRecord."""
        record.updated_at = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (id, client_name, project_title, status, created_at, updated_at, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    client_name = excluded.client_name,
                    project_title = excluded.project_title,
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    payload_json = excluded.payload_json
                """,
                (
                    record.id,
                    record.client_name,
                    record.project_title,
                    record.status,
                    record.created_at,
                    record.updated_at,
                    record.model_dump_json(),
                ),
            )
            conn.commit()
        return record

    def get_project(self, project_id: str) -> Optional[ProjectRecord]:
        """Fetch a single ProjectRecord by ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM projects WHERE id = ?",
                (project_id,),
            ).fetchone()
        if not row:
            return None
        return ProjectRecord.model_validate_json(row["payload_json"])

    def list_projects(self) -> list[ProjectRecord]:
        """List all projects ordered by most recently updated."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM projects ORDER BY updated_at DESC"
            ).fetchall()
        return [ProjectRecord.model_validate_json(r["payload_json"]) for r in rows]

    def update_project_review(
        self,
        project_id: str,
        decision: ApprovalStatus,
        reviewer_name: str,
        notes: str,
    ) -> Optional[ProjectRecord]:
        """Apply human approval gate decision to a project's SOW."""
        record = self.get_project(project_id)
        if not record:
            return None
        record.status = decision
        record.reviewer_name = reviewer_name
        record.review_notes = notes
        record.reviewed_at = utc_now_iso()
        return self.save_project(record)

    def add_change_order(
        self,
        project_id: str,
        change_order: ChangeOrderReport,
    ) -> Optional[ProjectRecord]:
        """Append a newly generated ChangeOrderReport to a project."""
        record = self.get_project(project_id)
        if not record:
            return None
        record.change_orders.append(change_order)
        return self.save_project(record)

    def update_change_order_review(
        self,
        project_id: str,
        change_order_id: str,
        decision: ApprovalStatus,
        reviewer_name: str,
        notes: str,
    ) -> Optional[ProjectRecord]:
        """Apply human approval gate decision to a specific Change Order."""
        record = self.get_project(project_id)
        if not record:
            return None
        found = False
        for co in record.change_orders:
            if co.id == change_order_id:
                co.status = decision
                co.reviewer_name = reviewer_name
                co.review_notes = notes
                co.reviewed_at = utc_now_iso()
                found = True
                break
        if not found:
            return None
        return self.save_project(record)
