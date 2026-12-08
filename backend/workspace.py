"""In-memory workspaces: per-workspace resources, relationship edits, idle expiry and cleanup.

Each workspace owns its DuckDB connection, temp directory (agent cwd + Claude config dir),
relationships, transcript and agent session id. Nothing here is shared between workspaces.
This module holds state only; agent turns run in ``agent/engine.py`` and the SDK keeps the
conversation itself (resumed by ``session_id``).
Release order: cancel and await the running turn (which closes its SDK client and CLI
process), then close DuckDB (which interrupts and drains in-flight queries), then remove files.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import shutil
import tempfile
import time
from collections.abc import Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from config import Settings
from data.database import WorkspaceDatabase
from data.ingestion import Limits, UploadedFile, parse_files
from data.profiling import profile_findings, profile_table
from data.relationships import (
    build_relationship,
    detect_relationships,
    orphan_findings,
    validate_relationship,
)
from errors import (
    InvalidRelationshipError,
    RelationshipNotFoundError,
    TurnInProgressError,
    WorkspaceLimitError,
    WorkspaceNotFoundError,
)
from models.chat import Message, Suggestion
from models.relationships import Relationship, RelationshipCreate, RelationshipUpdate
from models.workspace import QualityFinding, TableProfile, WorkspaceOverview

log = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass
class Workspace:
    id: str
    created_at: datetime
    root: Path
    db: WorkspaceDatabase
    schema: dict[str, dict[str, str]]
    profiles: list[TableProfile]
    base_findings: list[QualityFinding]
    relationships: list[Relationship]
    transcript: list[Message] = field(default_factory=list)
    session_id: str | None = None
    suggestions: list[Suggestion] | None = None
    turn_task: asyncio.Task[None] | None = None
    # Other work that may run the CLI or DuckDB (AI suggestions); awaited before release.
    tasks: set[asyncio.Task[Any]] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_used: float = field(default_factory=time.monotonic)
    closed: bool = False

    @property
    def cwd(self) -> Path:
        return self.root / "cwd"

    @property
    def config_dir(self) -> Path:
        return self.root / "claude"

    @property
    def busy(self) -> bool:
        return self.turn_task is not None and not self.turn_task.done()

    @property
    def findings(self) -> list[QualityFinding]:
        return [*self.base_findings, *orphan_findings(self.relationships)]

    async def track(self, coro: Coroutine[Any, Any, T]) -> T:
        """Run work that must finish (or be cancelled) before the workspace is released."""
        if self.closed:
            raise WorkspaceNotFoundError("This workspace does not exist or has expired.")
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return await task

    def touch(self) -> None:
        self.last_used = time.monotonic()

    def overview(self) -> WorkspaceOverview:
        return WorkspaceOverview(
            workspace_id=self.id,
            created_at=self.created_at,
            tables=self.profiles,
            findings=self.findings,
            relationships=self.relationships,
        )

    # ------------------------------------------------------------------ relationships

    def get_relationship(self, rel_id: str) -> Relationship:
        for r in self.relationships:
            if r.id == rel_id:
                return r
        raise RelationshipNotFoundError("Relationship not found.")

    def _ensure_unique(self, ft: str, fc: str, tt: str, tc: str, skip: str | None) -> None:
        key = frozenset({(ft, fc), (tt, tc)})
        for r in self.relationships:
            if (
                r.id != skip
                and frozenset({(r.from_table, r.from_column), (r.to_table, r.to_column)}) == key
            ):
                raise InvalidRelationshipError("This relationship already exists.")

    async def add_relationship(self, body: RelationshipCreate) -> Relationship:
        validate_relationship(
            self.schema, body.from_table, body.from_column, body.to_table, body.to_column
        )
        self._ensure_unique(body.from_table, body.from_column, body.to_table, body.to_column, None)
        rel = await self.db.run(
            lambda: build_relationship(
                self.db,
                self.schema,
                body.from_table,
                body.from_column,
                body.to_table,
                body.to_column,
                origin="manual",
                status="confirmed",
            )
        )
        self.relationships.append(rel)
        return rel

    async def update_relationship(self, rel_id: str, body: RelationshipUpdate) -> Relationship:
        current = self.get_relationship(rel_id)
        from_column = body.from_column or current.from_column
        to_column = body.to_column or current.to_column
        status = body.status or current.status
        if (from_column, to_column) != (current.from_column, current.to_column):
            validate_relationship(
                self.schema, current.from_table, from_column, current.to_table, to_column
            )
            self._ensure_unique(
                current.from_table, from_column, current.to_table, to_column, rel_id
            )
            updated = await self.db.run(
                lambda: build_relationship(
                    self.db,
                    self.schema,
                    current.from_table,
                    from_column,
                    current.to_table,
                    to_column,
                    origin="manual",
                    status=body.status or "confirmed",
                    rel_id=rel_id,
                )
            )
        else:
            updated = current.model_copy(update={"status": status})
        self.relationships = [updated if r.id == rel_id else r for r in self.relationships]
        return updated

    # ------------------------------------------------------------------ conversation

    def reset_conversation(self) -> None:
        """Keep data, profiles and relationships; drop session, transcript and artifacts."""
        if self.busy:
            raise TurnInProgressError("Wait for the current answer to finish before resetting.")
        self.session_id = None
        self.transcript.clear()
        shutil.rmtree(self.config_dir / "projects", ignore_errors=True)

    # ------------------------------------------------------------------ lifecycle

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        running = [t for t in (self.turn_task, *self.tasks) if t is not None and not t.done()]
        for task in running:
            task.cancel()
        for task in running:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        await asyncio.to_thread(self.db.close)
        await asyncio.to_thread(shutil.rmtree, self.root, True)
        log.info("Workspace %s closed", self.id)


def _limits(settings: Settings) -> Limits:
    mb = 1024 * 1024
    return Limits(
        max_files=settings.max_files,
        max_file_bytes=int(settings.max_file_mb * mb),
        max_total_bytes=int(settings.max_total_mb * mb),
        max_columns=settings.max_columns,
        max_rows=settings.max_rows,
    )


@dataclass
class _Loaded:
    db: WorkspaceDatabase
    schema: dict[str, dict[str, str]]
    profiles: list[TableProfile]
    findings: list[QualityFinding]
    relationships: list[Relationship]


def _load(files: list[UploadedFile], settings: Settings) -> _Loaded:
    """Blocking: parse, load once, harden, profile and detect relationships."""
    parsed = parse_files(files, _limits(settings))
    db = WorkspaceDatabase(
        memory_limit=settings.duckdb_memory_limit, threads=settings.duckdb_threads
    )
    try:
        db.load_tables(parsed)
        db.harden()
        schema = db.table_columns()
        profiles = [profile_table(db, p, schema[p.table_name], p.findings) for p in parsed]
        findings = [f for p in parsed for f in p.findings] + profile_findings(profiles)
        return _Loaded(db, schema, profiles, findings, detect_relationships(db, profiles, schema))
    except Exception:
        db.close()
        raise


class WorkspaceStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._items: dict[str, Workspace] = {}
        self._creating = 0
        self._sweeper: asyncio.Task[None] | None = None

    def __len__(self) -> int:
        return len(self._items)

    async def create(self, files: list[UploadedFile]) -> Workspace:
        if len(self._items) + self._creating >= self.settings.max_workspaces:
            raise WorkspaceLimitError(
                "The server has reached its workspace limit. Try again in a few minutes."
            )
        self._creating += 1
        try:
            loaded = await asyncio.to_thread(_load, files, self.settings)
        finally:
            self._creating -= 1
        root = Path(tempfile.mkdtemp(prefix="daa-ws-"))
        (root / "cwd").mkdir()
        (root / "claude").mkdir()
        ws = Workspace(
            id=secrets.token_urlsafe(16),
            created_at=datetime.now(UTC),
            root=root,
            db=loaded.db,
            schema=loaded.schema,
            profiles=loaded.profiles,
            base_findings=loaded.findings,
            relationships=loaded.relationships,
        )
        self._items[ws.id] = ws
        log.info(
            "Workspace %s created: tables=%d rows=%d relationships=%d",
            ws.id,
            len(loaded.profiles),
            sum(p.row_count for p in loaded.profiles),
            len(loaded.relationships),
        )
        return ws

    def get(self, workspace_id: str) -> Workspace:
        ws = self._items.get(workspace_id)
        if ws is None or ws.closed:
            raise WorkspaceNotFoundError("This workspace does not exist or has expired.")
        ws.touch()
        return ws

    async def delete(self, workspace_id: str) -> None:
        ws = self._items.pop(workspace_id, None)
        if ws is None:
            raise WorkspaceNotFoundError("This workspace does not exist or has expired.")
        await ws.close()

    async def sweep(self) -> int:
        ttl = self.settings.workspace_ttl_min * 60
        now = time.monotonic()
        expired = [w for w in self._items.values() if not w.busy and now - w.last_used > ttl]
        for ws in expired:
            self._items.pop(ws.id, None)
            await ws.close()
        if expired:
            log.info("Expired %d idle workspaces", len(expired))
        return len(expired)

    async def _sweep_loop(self) -> None:
        while True:
            await asyncio.sleep(self.settings.sweep_interval_s)
            try:
                await self.sweep()
            except Exception:
                log.exception("Workspace sweep failed")

    def start(self) -> None:
        if self._sweeper is None:
            self._sweeper = asyncio.create_task(self._sweep_loop())

    async def shutdown(self) -> None:
        if self._sweeper is not None:
            self._sweeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._sweeper
            self._sweeper = None
        items = list(self._items.values())
        self._items.clear()
        await asyncio.gather(*(ws.close() for ws in items), return_exceptions=True)
