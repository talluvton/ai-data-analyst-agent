"""Per-workspace DuckDB connection: ingestion, hardening and guarded, cancellable execution.

Lifecycle: every query is tracked as in-flight. `close()` stops new queries, interrupts
running ones, waits until they have drained and only then closes the connection.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, TypeVar

import duckdb
import pandas as pd

from app.data.ingestion import ParsedCsv
from app.errors import QueryError, QueryTimeoutError, WorkspaceClosedError
from app.models.workspace import QualityFinding

log = logging.getLogger(__name__)

T = TypeVar("T")

_INT = r"-?(0|[1-9][0-9]*)"
_DEC = r"-?(0|[1-9][0-9]*)(\.[0-9]+)?"
_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_TS = r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?"
_AMBIGUOUS_DATE = r"[0-9]{1,2}[/.\-][0-9]{1,2}[/.\-][0-9]{2,4}"
_DECIMAL_COMMA = r"-?[0-9]+,[0-9]+"
_LEADING_ZERO = r"0[0-9]+"


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[dict[str, Any]]
    truncated: bool
    duration_ms: int


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def to_json_value(value: Any) -> Any:
    """Convert DuckDB values into JSON-safe Python values without changing their meaning."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return None if math.isnan(value) or math.isinf(value) else value
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else None
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes | bytearray):
        return value.hex()
    if isinstance(value, list | tuple):
        return [to_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_json_value(v) for k, v in value.items()}
    return str(value)


class WorkspaceDatabase:
    def __init__(self, *, memory_limit: str = "512MB", threads: int = 2) -> None:
        self._con = duckdb.connect(":memory:")
        self._memory_limit = memory_limit
        self._threads = threads
        self._lock = threading.Lock()
        self._state = threading.Condition()
        self._inflight = 0
        self._closing = False
        self._closed = False
        self.hardened = False

    # ------------------------------------------------------------------ ingestion

    def load_tables(self, parsed: list[ParsedCsv]) -> None:
        """Load parsed CSVs as typed tables (type findings are added to each ParsedCsv).
        Must run before `harden()`."""
        if self.hardened:
            raise RuntimeError("Tables cannot be loaded after the connection is hardened.")
        with self._lock:
            for p in parsed:
                self._load_one(p)

    def _load_one(self, p: ParsedCsv) -> None:
        stage = f"__stage_{p.table_name}"
        df = pd.DataFrame(p.frame).astype(object)
        view = f"__df_{uuid.uuid4().hex}"
        self._con.register(view, df)
        try:
            cols = ", ".join(
                f"CAST({quote_ident(str(c))} AS VARCHAR) AS {quote_ident(str(c))}" for c in df
            )
            self._con.execute(f"CREATE TABLE {quote_ident(stage)} AS SELECT {cols} FROM {view}")
        finally:
            self._con.unregister(view)
        select_parts = []
        for column in df.columns:
            target, column_findings = self._infer_type(stage, column, p.table_name)
            p.findings.extend(column_findings)
            q = quote_ident(column)
            select_parts.append(f"CAST({q} AS {target}) AS {q}" if target != "VARCHAR" else q)
        self._con.execute(
            f"CREATE TABLE {quote_ident(p.table_name)} AS "
            f"SELECT {', '.join(select_parts)} FROM {quote_ident(stage)}"
        )
        self._con.execute(f"DROP TABLE {quote_ident(stage)}")

    def _infer_type(self, stage: str, column: str, table: str) -> tuple[str, list[QualityFinding]]:
        q, t = quote_ident(column), quote_ident(stage)
        stats = self._con.execute(
            f"""
            SELECT
              COUNT({q}),
              COUNT_IF(regexp_full_match({q}, '{_INT}') AND TRY_CAST({q} AS BIGINT) IS NOT NULL),
              COUNT_IF(regexp_full_match({q}, '{_DEC}')),
              MAX(CASE WHEN regexp_full_match({q}, '{_DEC}')
                  THEN length(split_part(ltrim({q}, '-'), '.', 1)) END),
              MAX(CASE WHEN regexp_full_match({q}, '{_DEC}') AND contains({q}, '.')
                  THEN length(split_part({q}, '.', 2)) ELSE 0 END),
              COUNT_IF(lower({q}) IN ('true', 'false')),
              COUNT_IF(regexp_full_match({q}, '{_DATE}') AND TRY_CAST({q} AS DATE) IS NOT NULL),
              COUNT_IF(regexp_full_match({q}, '{_TS}') AND TRY_CAST({q} AS TIMESTAMP) IS NOT NULL),
              COUNT_IF(regexp_full_match({q}, '{_AMBIGUOUS_DATE}')),
              COUNT_IF(regexp_full_match({q}, '{_DECIMAL_COMMA}')),
              COUNT_IF(regexp_full_match({q}, '{_LEADING_ZERO}'))
            FROM {t}
            """
        ).fetchone()
        assert stats is not None
        n, n_int, n_dec, int_digits, scale, n_bool, n_date, n_ts, n_amb, n_dcomma, n_lead = stats
        findings: list[QualityFinding] = []
        if n == 0:
            return "VARCHAR", findings
        if n_int == n:
            return "BIGINT", findings
        if n_dec == n and (int_digits or 0) + (scale or 0) <= 38 and scale:
            return f"DECIMAL({max((int_digits or 1) + scale, scale + 1)}, {scale})", findings
        if n_bool == n:
            return "BOOLEAN", findings
        if n_date == n:
            return "DATE", findings
        if n_ts + n_date == n and n_ts > 0:
            return "TIMESTAMP", findings
        if n_lead > 0 and n_lead + n_int + n_dec >= n:
            findings.append(
                QualityFinding(
                    severity="info",
                    table=table,
                    column=column,
                    kind="leading_zeros",
                    count=n_lead,
                    message=(
                        f"{n_lead} values have leading zeros; the column is kept as text so "
                        "identifiers stay exact."
                    ),
                )
            )
        if n_dcomma > 0 and n_dcomma + n_int + n_dec >= n:
            findings.append(
                QualityFinding(
                    severity="warning",
                    table=table,
                    column=column,
                    kind="decimal_comma",
                    count=n_dcomma,
                    message=(
                        f"{n_dcomma} values use a decimal comma (e.g. 1,5); the column is kept as "
                        "text. Cast explicitly in SQL to compute with it."
                    ),
                )
            )
        if n_amb > 0 and n_amb + n_date + n_ts >= n * 0.5:
            findings.append(
                QualityFinding(
                    severity="warning",
                    table=table,
                    column=column,
                    kind="mixed_format",
                    count=n_amb,
                    message=(
                        f"{n_amb} values look like dates in an ambiguous format (e.g. 03/04/2024);"
                        " the column is kept as text."
                    ),
                )
            )
        return "VARCHAR", findings

    def harden(self) -> None:
        """Lock the connection down. Called once, after all tables are loaded."""
        with self._lock:
            for statement in (
                "SET enable_external_access = false",
                "SET autoinstall_known_extensions = false",
                "SET autoload_known_extensions = false",
                "SET python_enable_replacements = false",
                f"SET memory_limit = '{self._memory_limit}'",
                f"SET threads = {int(self._threads)}",
                "SET lock_configuration = true",
            ):
                self._con.execute(statement)
        self.hardened = True

    # ------------------------------------------------------------------ execution

    def _begin(self) -> None:
        with self._state:
            if self._closing:
                raise WorkspaceClosedError("This workspace has been closed.")
            self._inflight += 1

    def _end(self) -> None:
        with self._state:
            self._inflight -= 1
            self._state.notify_all()

    def execute_internal(self, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
        """Trusted, application-authored SQL (profiling, evidence). Never agent SQL."""
        self._begin()
        try:
            with self._lock:
                return self._con.execute(sql, params or []).fetchall()
        finally:
            self._end()

    def execute_query(self, sql: str, max_rows: int, timeout_s: float) -> QueryResult:
        """Run an already-guarded query with a timeout and a row cap."""
        self._begin()
        try:
            with self._lock:
                timer = threading.Timer(timeout_s, self._con.interrupt)
                timed_out = False
                start = time.perf_counter()
                timer.start()
                try:
                    cursor = self._con.execute(sql)
                    columns = [d[0] for d in cursor.description or []]
                    fetched = cursor.fetchmany(max_rows + 1)
                except duckdb.InterruptException as exc:
                    timed_out = not timer.is_alive()
                    if timed_out:
                        raise QueryTimeoutError(
                            f"The query exceeded the {timeout_s:g} s time limit. "
                            "Aggregate or filter more."
                        ) from exc
                    raise QueryError("The query was cancelled.") from exc
                except duckdb.Error as exc:
                    raise QueryError(sanitize_db_error(exc)) from exc
                finally:
                    timer.cancel()
                duration_ms = int((time.perf_counter() - start) * 1000)
        finally:
            self._end()
        truncated = len(fetched) > max_rows
        rows = [
            {c: to_json_value(v) for c, v in zip(columns, r, strict=True)}
            for r in fetched[:max_rows]
        ]
        return QueryResult(columns=columns, rows=rows, truncated=truncated, duration_ms=duration_ms)

    async def run(self, fn: Callable[[], T]) -> T:
        """Run blocking work in a thread. On cancellation, interrupt and wait for it to finish."""
        loop = asyncio.get_running_loop()
        future = loop.run_in_executor(None, fn)
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # The query may not have reached DuckDB yet; keep interrupting until the worker ends.
            while not future.done():
                self.interrupt()
                await asyncio.wait([future], timeout=0.05)
            raise

    def interrupt(self) -> None:
        if not self._closed:
            self._con.interrupt()

    @property
    def inflight(self) -> int:
        return self._inflight

    def close(self, wait_timeout_s: float = 30) -> None:
        """Stop new work, interrupt running work, wait for it to drain, then close."""
        with self._state:
            if self._closing:
                return
            self._closing = True
        deadline = time.monotonic() + wait_timeout_s
        with self._state:
            while self._inflight > 0:
                self._con.interrupt()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    log.warning("Closing a workspace database with queries still in flight")
                    break
                self._state.wait(timeout=min(0.1, remaining))
        with self._lock:
            self._con.close()
            self._closed = True

    @property
    def closed(self) -> bool:
        return self._closed

    def table_columns(self) -> dict[str, dict[str, str]]:
        """{table: {column: type}} for user tables."""
        rows = self.execute_internal(
            "SELECT table_name, column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'main' ORDER BY table_name, ordinal_position"
        )
        schema: dict[str, dict[str, str]] = {}
        for table, column, dtype in rows:
            schema.setdefault(table, {})[column] = dtype
        return schema


def sanitize_db_error(exc: Exception) -> str:
    """Keep DuckDB's useful first line, without file paths or internal hints."""
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    text = text.replace("Catalog Error: ", "").replace("Binder Error: ", "")
    text = text.replace("Parser Error: ", "Syntax error: ").replace("Conversion Error: ", "")

    text = re.sub(r"[A-Za-z]:[\\/][^\s\"']+|/(?:[\w.\-]+/)+[\w.\-]+", "<path>", text)
    return text[:300]
