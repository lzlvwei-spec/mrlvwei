from __future__ import annotations

import json
import sqlite3
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from config import Settings, get_settings
from schemas.common import (
    ArtifactEnvelope,
    ArtifactSummary,
    FullTextProcessingStatus,
    GenerationMode,
    PlanningMode,
    RunMode,
    RunQualityLevel,
    RunRecord,
    RunStatus,
    TokenUsage,
    TraceRecord,
)
from schemas.novel import Chapter, ChapterList, NovelManifest
from services.tracing import utc_now


class PersistenceService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_directories()
        self.db_path = Path(self.settings.db_path)
        self.init_db()

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS novels (
                    novel_id TEXT PRIMARY KEY,
                    title TEXT,
                    author TEXT,
                    source_format TEXT,
                    original_filename TEXT,
                    stored_path TEXT,
                    source_files_json TEXT NOT NULL DEFAULT '[]',
                    manifest_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS chapters (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    novel_id TEXT NOT NULL,
                    chapter_id TEXT NOT NULL,
                    chapter_no INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    char_count INTEGER NOT NULL,
                    source_refs_json TEXT NOT NULL DEFAULT '[]'
                );

                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    novel_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    trace_id TEXT NOT NULL,
                    target_length INTEGER NOT NULL,
                    requested_target_length TEXT NOT NULL DEFAULT 'auto',
                    planning_mode TEXT NOT NULL DEFAULT 'auto',
                    recommended_episode_count INTEGER,
                    run_mode TEXT NOT NULL DEFAULT 'full',
                    generate_scripts INTEGER NOT NULL,
                    operator_notes TEXT,
                    selected_model_name TEXT,
                    actual_model_called INTEGER NOT NULL DEFAULT 0,
                    full_text_processing_status TEXT NOT NULL DEFAULT 'not_completed',
                    run_quality_level TEXT NOT NULL DEFAULT 'preview_run',
                    quality_gate_passed INTEGER NOT NULL DEFAULT 1,
                    quality_gate_message TEXT,
                    current_node TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT
                );

                CREATE TABLE IF NOT EXISTS agent_outputs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    node_name TEXT NOT NULL,
                    artifact_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    selected_model_name TEXT,
                    actual_model_called INTEGER NOT NULL DEFAULT 0,
                    actual_model_id TEXT,
                    generation_mode TEXT NOT NULL DEFAULT 'heuristic',
                    prompt_version TEXT NOT NULL,
                    retry_count INTEGER NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    validation_ok INTEGER NOT NULL,
                    input_json TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    token_usage_json TEXT NOT NULL DEFAULT '{}',
                    fallback_occurred INTEGER NOT NULL DEFAULT 0,
                    processing_scope TEXT NOT NULL DEFAULT 'unknown',
                    full_text_processing_status TEXT NOT NULL DEFAULT 'not_completed',
                    error_context_json TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS traces (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    node_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    model_id TEXT NOT NULL,
                    selected_model_name TEXT,
                    actual_model_called INTEGER NOT NULL DEFAULT 0,
                    actual_model_id TEXT,
                    generation_mode TEXT NOT NULL DEFAULT 'heuristic',
                    prompt_version TEXT NOT NULL,
                    retry_count INTEGER NOT NULL,
                    validation_ok INTEGER NOT NULL,
                    token_usage_json TEXT NOT NULL DEFAULT '{}',
                    fallback_occurred INTEGER NOT NULL DEFAULT 0,
                    processing_scope TEXT NOT NULL DEFAULT 'unknown',
                    full_text_processing_status TEXT NOT NULL DEFAULT 'not_completed',
                    error_message TEXT
                );

                CREATE TABLE IF NOT EXISTS artifacts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    node_name TEXT NOT NULL,
                    artifact_name TEXT NOT NULL,
                    artifact_format TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    content_text TEXT NOT NULL,
                    stored_path TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._ensure_column(conn, "runs", "requested_target_length", "TEXT NOT NULL DEFAULT 'auto'")
            self._ensure_column(conn, "runs", "planning_mode", "TEXT NOT NULL DEFAULT 'auto'")
            self._ensure_column(conn, "runs", "recommended_episode_count", "INTEGER")
            self._ensure_column(conn, "runs", "run_mode", "TEXT NOT NULL DEFAULT 'full'")
            self._ensure_column(conn, "runs", "operator_notes", "TEXT")
            self._ensure_column(conn, "runs", "selected_model_name", "TEXT")
            self._ensure_column(conn, "runs", "actual_model_called", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "runs", "full_text_processing_status", "TEXT NOT NULL DEFAULT 'not_completed'")
            self._ensure_column(conn, "runs", "run_quality_level", "TEXT NOT NULL DEFAULT 'preview_run'")
            self._ensure_column(conn, "runs", "quality_gate_passed", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "runs", "quality_gate_message", "TEXT")
            self._ensure_column(conn, "agent_outputs", "selected_model_name", "TEXT")
            self._ensure_column(conn, "agent_outputs", "actual_model_called", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "agent_outputs", "actual_model_id", "TEXT")
            self._ensure_column(conn, "agent_outputs", "generation_mode", "TEXT NOT NULL DEFAULT 'heuristic'")
            self._ensure_column(conn, "agent_outputs", "fallback_occurred", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "agent_outputs", "processing_scope", "TEXT NOT NULL DEFAULT 'unknown'")
            self._ensure_column(conn, "agent_outputs", "full_text_processing_status", "TEXT NOT NULL DEFAULT 'not_completed'")
            self._ensure_column(conn, "traces", "selected_model_name", "TEXT")
            self._ensure_column(conn, "traces", "actual_model_called", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "traces", "actual_model_id", "TEXT")
            self._ensure_column(conn, "traces", "generation_mode", "TEXT NOT NULL DEFAULT 'heuristic'")
            self._ensure_column(conn, "traces", "fallback_occurred", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "traces", "processing_scope", "TEXT NOT NULL DEFAULT 'unknown'")
            self._ensure_column(conn, "traces", "full_text_processing_status", "TEXT NOT NULL DEFAULT 'not_completed'")

    def register_novel_source(
        self,
        *,
        novel_id: str,
        filename: str,
        stored_path: str,
        source_format: str,
    ) -> None:
        now = utc_now().isoformat()
        existing = self.get_novel_row(novel_id)
        source_files = self._loads(existing["source_files_json"], default=[]) if existing else []
        source_files.append(
            {
                "filename": filename,
                "stored_path": stored_path,
                "source_format": source_format,
            }
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO novels (
                    novel_id, title, author, source_format, original_filename, stored_path,
                    source_files_json, manifest_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(novel_id) DO UPDATE SET
                    source_format = excluded.source_format,
                    original_filename = excluded.original_filename,
                    stored_path = excluded.stored_path,
                    source_files_json = excluded.source_files_json,
                    updated_at = excluded.updated_at
                """,
                (
                    novel_id,
                    existing["title"] if existing else None,
                    existing["author"] if existing else None,
                    source_format,
                    filename,
                    stored_path,
                    self._dumps(source_files),
                    existing["manifest_json"] if existing else None,
                    existing["created_at"] if existing else now,
                    now,
                ),
            )

    def update_novel_manifest(self, novel_id: str, manifest: NovelManifest) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE novels
                SET title = ?, author = ?, manifest_json = ?, updated_at = ?
                WHERE novel_id = ?
                """,
                (
                    manifest.title,
                    manifest.author,
                    self._dumps(manifest.model_dump(mode="json")),
                    utc_now().isoformat(),
                    novel_id,
                ),
            )

    def replace_chapters(self, novel_id: str, chapter_list: ChapterList) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chapters WHERE novel_id = ?", (novel_id,))
            conn.executemany(
                """
                INSERT INTO chapters (
                    novel_id, chapter_id, chapter_no, title, content, summary, char_count, source_refs_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        novel_id,
                        chapter.chapter_id,
                        chapter.chapter_no,
                        chapter.title,
                        chapter.content,
                        chapter.summary,
                        chapter.char_count,
                        self._dumps(chapter.source_refs),
                    )
                    for chapter in chapter_list.chapters
                ],
            )

    def get_chapters(self, novel_id: str) -> ChapterList:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT chapter_id, chapter_no, title, content, summary, char_count, source_refs_json
                FROM chapters
                WHERE novel_id = ?
                ORDER BY chapter_no ASC
                """,
                (novel_id,),
            ).fetchall()
        return ChapterList(
            chapters=[
                Chapter(
                    chapter_id=row["chapter_id"],
                    chapter_no=row["chapter_no"],
                    title=row["title"],
                    content=row["content"],
                    summary=row["summary"],
                    char_count=row["char_count"],
                    source_refs=self._loads(row["source_refs_json"], default=[]),
                )
                for row in rows
            ]
        )

    def get_novel_source_paths(self, novel_id: str) -> list[str]:
        row = self.get_novel_row(novel_id)
        if not row:
            return []
        return [item["stored_path"] for item in self._loads(row["source_files_json"], default=[])]

    def create_run(
        self,
        *,
        run_id: str,
        novel_id: str,
        trace_id: str,
        target_length: int,
        requested_target_length: str,
        planning_mode: PlanningMode | str,
        run_mode: RunMode | str,
        generate_scripts: bool,
        operator_notes: str | None = None,
        selected_model_name: str | None = None,
    ) -> RunRecord:
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, novel_id, status, trace_id, target_length, requested_target_length,
                    planning_mode, recommended_episode_count, run_mode, generate_scripts,
                    operator_notes, selected_model_name, actual_model_called,
                    full_text_processing_status, run_quality_level, quality_gate_passed, quality_gate_message,
                    current_node, error_message, created_at, updated_at, started_at, finished_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    novel_id,
                    RunStatus.pending.value,
                    trace_id,
                    target_length,
                    requested_target_length,
                    planning_mode.value if isinstance(planning_mode, PlanningMode) else str(planning_mode),
                    None,
                    run_mode.value if isinstance(run_mode, RunMode) else str(run_mode),
                    int(generate_scripts),
                    operator_notes,
                    selected_model_name,
                    0,
                    FullTextProcessingStatus.not_completed.value,
                    RunQualityLevel.preview_run.value,
                    1,
                    None,
                    None,
                    None,
                    now.isoformat(),
                    now.isoformat(),
                    None,
                    None,
                ),
            )
        return self.get_run(run_id)

    def update_run_status(
        self,
        run_id: str,
        status: RunStatus,
        *,
        current_node: str | None = None,
        error_message: str | None = None,
    ) -> None:
        row = self.get_run_row(run_id)
        started_at = row["started_at"] if row else None
        finished_at = row["finished_at"] if row else None
        now = utc_now().isoformat()
        if status == RunStatus.running and not started_at:
            started_at = now
        if status in {RunStatus.completed, RunStatus.failed}:
            finished_at = now
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runs
                SET status = ?, current_node = ?, error_message = ?, updated_at = ?, started_at = ?, finished_at = ?
                WHERE run_id = ?
                """,
                (
                    status.value,
                    current_node,
                    error_message,
                    now,
                    started_at,
                    finished_at,
                    run_id,
                ),
            )

    def get_run(self, run_id: str) -> RunRecord:
        row = self.get_run_row(run_id)
        if not row:
            raise KeyError(f"Run not found: {run_id}")
        return RunRecord(
            run_id=row["run_id"],
            novel_id=row["novel_id"],
            status=row["status"],
            trace_id=row["trace_id"],
            target_length=row["target_length"],
            requested_target_length=row["requested_target_length"] or str(row["target_length"]),
            planning_mode=row["planning_mode"] or PlanningMode.manual.value,
            recommended_episode_count=row["recommended_episode_count"],
            run_mode=row["run_mode"] or RunMode.full.value,
            generate_scripts=bool(row["generate_scripts"]),
            operator_notes=row["operator_notes"],
            selected_model_name=row["selected_model_name"],
            actual_model_called=bool(row["actual_model_called"]),
            full_text_processing_status=row["full_text_processing_status"] or FullTextProcessingStatus.not_completed.value,
            run_quality_level=row["run_quality_level"] or RunQualityLevel.preview_run.value,
            quality_gate_passed=bool(row["quality_gate_passed"]),
            quality_gate_message=row["quality_gate_message"],
            current_node=row["current_node"],
            error_message=row["error_message"],
            created_at=self._parse_dt(row["created_at"]),
            updated_at=self._parse_dt(row["updated_at"]),
            started_at=self._parse_dt(row["started_at"]) if row["started_at"] else None,
            finished_at=self._parse_dt(row["finished_at"]) if row["finished_at"] else None,
                )

    def list_runs(self, limit: int = 50) -> list[RunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM runs
                ORDER BY datetime(created_at) DESC, run_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            RunRecord(
                run_id=row["run_id"],
                novel_id=row["novel_id"],
                status=row["status"],
                trace_id=row["trace_id"],
                target_length=row["target_length"],
                requested_target_length=row["requested_target_length"] or str(row["target_length"]),
                planning_mode=row["planning_mode"] or PlanningMode.manual.value,
                recommended_episode_count=row["recommended_episode_count"],
                run_mode=row["run_mode"] or RunMode.full.value,
                generate_scripts=bool(row["generate_scripts"]),
                operator_notes=row["operator_notes"],
                selected_model_name=row["selected_model_name"],
                actual_model_called=bool(row["actual_model_called"]),
                full_text_processing_status=row["full_text_processing_status"] or FullTextProcessingStatus.not_completed.value,
                run_quality_level=row["run_quality_level"] or RunQualityLevel.preview_run.value,
                quality_gate_passed=bool(row["quality_gate_passed"]),
                quality_gate_message=row["quality_gate_message"],
                current_node=row["current_node"],
                error_message=row["error_message"],
                created_at=self._parse_dt(row["created_at"]),
                updated_at=self._parse_dt(row["updated_at"]),
                started_at=self._parse_dt(row["started_at"]) if row["started_at"] else None,
                finished_at=self._parse_dt(row["finished_at"]) if row["finished_at"] else None,
            )
            for row in rows
        ]

    def update_run_planning(
        self,
        run_id: str,
        *,
        target_length: int | None = None,
        requested_target_length: str | None = None,
        planning_mode: PlanningMode | None = None,
        recommended_episode_count: int | None = None,
    ) -> None:
        row = self.get_run_row(run_id)
        if not row:
            raise KeyError(f"Run not found: {run_id}")
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runs
                SET target_length = ?,
                    requested_target_length = ?,
                    planning_mode = ?,
                    recommended_episode_count = ?,
                    updated_at = ?
                WHERE run_id = ?
                """,
                (
                    target_length if target_length is not None else row["target_length"],
                    requested_target_length if requested_target_length is not None else row["requested_target_length"],
                    (planning_mode.value if planning_mode is not None else row["planning_mode"]),
                    recommended_episode_count if recommended_episode_count is not None else row["recommended_episode_count"],
                    utc_now().isoformat(),
                    run_id,
                ),
            )

    def update_run_quality(
        self,
        run_id: str,
        *,
        actual_model_called: bool,
        full_text_processing_status: FullTextProcessingStatus | str,
        run_quality_level: RunQualityLevel | str,
        quality_gate_passed: bool,
        quality_gate_message: str | None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runs
                SET actual_model_called = ?,
                    full_text_processing_status = ?,
                    run_quality_level = ?,
                    quality_gate_passed = ?,
                    quality_gate_message = ?,
                    updated_at = ?
                WHERE run_id = ?
                """,
                (
                    int(actual_model_called),
                    (
                        full_text_processing_status.value
                        if isinstance(full_text_processing_status, FullTextProcessingStatus)
                        else str(full_text_processing_status)
                    ),
                    (
                        run_quality_level.value
                        if isinstance(run_quality_level, RunQualityLevel)
                        else str(run_quality_level)
                    ),
                    int(quality_gate_passed),
                    quality_gate_message,
                    utc_now().isoformat(),
                    run_id,
                ),
            )

    def save_agent_output(
        self,
        *,
        run_id: str,
        node_name: str,
        artifact_name: str,
        status: str,
        model_id: str,
        selected_model_name: str | None,
        actual_model_called: bool,
        actual_model_id: str | None,
        generation_mode: GenerationMode | str,
        prompt_version: str,
        retry_count: int,
        duration_ms: int,
        validation_ok: bool,
        input_payload: dict[str, Any],
        output_payload: dict[str, Any],
        token_usage: TokenUsage | None = None,
        fallback_occurred: bool = False,
        processing_scope: str = "unknown",
        full_text_processing_status: FullTextProcessingStatus | str = FullTextProcessingStatus.not_completed,
        error_context: dict[str, Any] | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_outputs (
                    run_id, node_name, artifact_name, status, model_id, selected_model_name,
                    actual_model_called, actual_model_id, generation_mode, prompt_version,
                    retry_count, duration_ms, validation_ok, input_json, output_json,
                    token_usage_json, fallback_occurred, processing_scope,
                    full_text_processing_status, error_context_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    node_name,
                    artifact_name,
                    status,
                    model_id,
                    selected_model_name,
                    int(actual_model_called),
                    actual_model_id,
                    generation_mode.value if isinstance(generation_mode, GenerationMode) else str(generation_mode),
                    prompt_version,
                    retry_count,
                    duration_ms,
                    int(validation_ok),
                    self._dumps(input_payload),
                    self._dumps(output_payload),
                    self._dumps((token_usage or TokenUsage()).model_dump(mode="json")),
                    int(fallback_occurred),
                    processing_scope,
                    (
                        full_text_processing_status.value
                        if isinstance(full_text_processing_status, FullTextProcessingStatus)
                        else str(full_text_processing_status)
                    ),
                    self._dumps(error_context) if error_context else None,
                    utc_now().isoformat(),
                ),
            )

    def get_latest_agent_output(self, run_id: str, node_name: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT output_json
                FROM agent_outputs
                WHERE run_id = ? AND node_name = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (run_id, node_name),
            ).fetchone()
        if not row:
            return None
        return self._loads(row["output_json"], default={})

    def save_trace(self, trace: TraceRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO traces (
                    trace_id, run_id, node_name, status, started_at, finished_at,
                    duration_ms, model_id, selected_model_name, actual_model_called,
                    actual_model_id, generation_mode, prompt_version, retry_count, validation_ok,
                    token_usage_json, fallback_occurred, processing_scope,
                    full_text_processing_status, error_message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace.trace_id,
                    trace.run_id,
                    trace.node_name,
                    trace.status,
                    trace.started_at.isoformat(),
                    trace.finished_at.isoformat(),
                    trace.duration_ms,
                    trace.model_id,
                    trace.selected_model_name,
                    int(trace.actual_model_called),
                    trace.actual_model_id,
                    trace.generation_mode,
                    trace.prompt_version,
                    trace.retry_count,
                    int(trace.validation_ok),
                    self._dumps(trace.token_usage.model_dump(mode="json")),
                    int(trace.fallback_occurred),
                    trace.processing_scope,
                    trace.full_text_processing_status,
                    trace.error_message,
                ),
            )

    def list_traces(self, run_id: str) -> list[TraceRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT trace_id, run_id, node_name, status, started_at, finished_at,
                       duration_ms, model_id, selected_model_name, actual_model_called,
                       actual_model_id, generation_mode, prompt_version, retry_count,
                       validation_ok, token_usage_json, fallback_occurred,
                       processing_scope, full_text_processing_status, error_message
                FROM traces
                WHERE run_id = ?
                ORDER BY id ASC
                """,
                (run_id,),
            ).fetchall()
        return [
            TraceRecord(
                trace_id=row["trace_id"],
                run_id=row["run_id"],
                node_name=row["node_name"],
                status=row["status"],
                started_at=self._parse_dt(row["started_at"]),
                finished_at=self._parse_dt(row["finished_at"]),
                duration_ms=row["duration_ms"],
                model_id=row["model_id"],
                selected_model_name=row["selected_model_name"],
                actual_model_called=bool(row["actual_model_called"]),
                actual_model_id=row["actual_model_id"],
                generation_mode=row["generation_mode"] or GenerationMode.heuristic.value,
                prompt_version=row["prompt_version"],
                retry_count=row["retry_count"],
                validation_ok=bool(row["validation_ok"]),
                token_usage=TokenUsage(**self._loads(row["token_usage_json"], default={})),
                fallback_occurred=bool(row["fallback_occurred"]),
                processing_scope=row["processing_scope"] or "unknown",
                full_text_processing_status=(
                    row["full_text_processing_status"] or FullTextProcessingStatus.not_completed.value
                ),
                error_message=row["error_message"],
            )
            for row in rows
        ]

    def save_artifact(
        self,
        *,
        run_id: str,
        node_name: str,
        artifact_name: str,
        artifact_format: str,
        content_type: str,
        content: str,
        stored_path: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO artifacts (
                    run_id, node_name, artifact_name, artifact_format,
                    content_type, content_text, stored_path, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    node_name,
                    artifact_name,
                    artifact_format,
                    content_type,
                    content,
                    stored_path,
                    utc_now().isoformat(),
                ),
            )

    def list_artifacts(self, run_id: str) -> list[ArtifactSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT a.run_id, a.node_name, a.artifact_name, a.artifact_format, a.content_type, a.created_at
                FROM artifacts a
                INNER JOIN (
                    SELECT artifact_name, MAX(id) AS latest_id
                    FROM artifacts
                    WHERE run_id = ?
                    GROUP BY artifact_name
                ) latest ON a.id = latest.latest_id
                ORDER BY a.id ASC
                """,
                (run_id,),
            ).fetchall()
        return [
            ArtifactSummary(
                run_id=row["run_id"],
                node_name=row["node_name"],
                artifact_name=row["artifact_name"],
                artifact_format=row["artifact_format"],
                content_type=row["content_type"],
                created_at=self._parse_dt(row["created_at"]),
            )
            for row in rows
        ]

    def get_artifact(self, run_id: str, artifact_name: str) -> ArtifactEnvelope:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT run_id, node_name, artifact_name, artifact_format, content_type, content_text, created_at
                FROM artifacts
                WHERE run_id = ? AND artifact_name = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (run_id, artifact_name),
            ).fetchone()
        if not row:
            raise KeyError(f"Artifact not found: {artifact_name}")
        content: Any = row["content_text"]
        if row["artifact_format"] == "json":
            content = self._loads(content, default={})
        return ArtifactEnvelope(
            run_id=row["run_id"],
            node_name=row["node_name"],
            artifact_name=row["artifact_name"],
            artifact_format=row["artifact_format"],
            content_type=row["content_type"],
            created_at=self._parse_dt(row["created_at"]),
            content=content,
        )

    def delete_run(self, run_id: str) -> None:
        if not self.get_run_row(run_id):
            raise KeyError(f"Run not found: {run_id}")

        artifact_dir = self.settings.storage_dir / "artifacts" / run_id
        export_dir = self.settings.storage_dir / "exports" / run_id

        with self._connect() as conn:
            conn.execute("DELETE FROM agent_outputs WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM traces WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM artifacts WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))

        for path in [artifact_dir, export_dir]:
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)

    def get_app_setting(self, setting_key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT setting_value FROM app_settings WHERE setting_key = ?",
                (setting_key,),
            ).fetchone()
        if not row:
            return None
        return row["setting_value"]

    def set_app_setting(self, setting_key: str, setting_value: str) -> None:
        now = utc_now().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    setting_value = excluded.setting_value,
                    updated_at = excluded.updated_at
                """,
                (setting_key, setting_value, now),
            )

    def delete_app_setting(self, setting_key: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM app_settings WHERE setting_key = ?", (setting_key,))

    def get_novel_row(self, novel_id: str) -> sqlite3.Row | None:
        with self._connect() as conn:
            return conn.execute("SELECT * FROM novels WHERE novel_id = ?", (novel_id,)).fetchone()

    def get_run_row(self, run_id: str) -> sqlite3.Row | None:
        with self._connect() as conn:
            return conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, table_name: str, column_name: str, column_sql: str) -> None:
        existing_columns = {
            row["name"]
            for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        if column_name not in existing_columns:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_sql}")

    @staticmethod
    def _dumps(payload: Any) -> str:
        return json.dumps(payload, ensure_ascii=False)

    @staticmethod
    def _loads(payload: str | None, default: Any) -> Any:
        if payload in {None, ""}:
            return default
        return json.loads(payload)

    @staticmethod
    def _parse_dt(value: str) -> Any:
        return datetime.fromisoformat(value)
