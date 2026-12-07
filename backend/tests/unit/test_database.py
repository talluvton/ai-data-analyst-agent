from __future__ import annotations

import asyncio
import threading
import time

import duckdb
import pytest

from app.data.database import WorkspaceDatabase, sanitize_db_error
from app.errors import QueryError, QueryTimeoutError, WorkspaceClosedError
from tests.conftest import csv_file

SLOW_SQL = "SELECT COUNT(*) FROM range(100000000) a, range(100000) b WHERE a.range * b.range = -1"


def test_connection_is_hardened_and_locked(load_db) -> None:
    db, _ = load_db([csv_file("t.csv", "a\n1\n")])
    # Raw execution (bypassing the SQL guard) still cannot reach files or change settings.
    for sql in (
        "SELECT * FROM read_text('C:/Windows/win.ini')",
        "COPY t TO 'out.csv'",
        "ATTACH 'x.db'",
        "SET enable_external_access = true",
        "INSTALL httpfs",
    ):
        with pytest.raises(QueryError):
            db.execute_query(sql, 10, 5)


def test_python_replacement_scans_disabled(load_db) -> None:
    db, _ = load_db([csv_file("t.csv", "a\n1\n")])
    secret_frame = duckdb  # noqa: F841 - a local name DuckDB must not resolve as a table
    with pytest.raises(QueryError):
        db.execute_query("SELECT * FROM secret_frame", 10, 5)


def test_row_cap_and_truncation(load_db) -> None:
    db, _ = load_db([csv_file("t.csv", "a\n" + "\n".join(str(i) for i in range(10)) + "\n")])
    result = db.execute_query("SELECT a FROM t ORDER BY a", 3, 5)
    assert [r["a"] for r in result.rows] == [0, 1, 2]
    assert result.truncated
    assert not db.execute_query("SELECT a FROM t", 10, 5).truncated


def test_timeout_interrupts_query(load_db) -> None:
    db, _ = load_db([csv_file("t.csv", "a\n1\n")])
    start = time.monotonic()
    with pytest.raises(QueryTimeoutError):
        db.execute_query(SLOW_SQL, 10, timeout_s=0.3)
    assert time.monotonic() - start < 10


def test_close_waits_for_running_query_and_blocks_new_ones(load_db) -> None:
    db, _ = load_db([csv_file("t.csv", "a\n1\n")])
    errors: list[Exception] = []

    def run() -> None:
        try:
            db.execute_query(SLOW_SQL, 10, timeout_s=60)
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=run)
    worker.start()
    for _ in range(100):
        if db.inflight:
            break
        time.sleep(0.01)
    assert db.inflight == 1
    db.close()  # interrupts, waits for the query to drain, then closes
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert db.closed and db.inflight == 0
    assert errors and isinstance(errors[0], QueryError)
    with pytest.raises(WorkspaceClosedError):
        db.execute_query("SELECT 1", 1, 1)


async def test_cancelling_async_query_interrupts_and_waits(load_db) -> None:
    db, _ = load_db([csv_file("t.csv", "a\n1\n")])
    task = asyncio.create_task(db.run(lambda: db.execute_query(SLOW_SQL, 10, 60)))
    for _ in range(200):
        if db.inflight:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert db.inflight == 0  # the thread finished before cancellation completed


def test_load_after_harden_is_refused() -> None:
    db = WorkspaceDatabase()
    db.harden()
    with pytest.raises(RuntimeError):
        db.load_tables([])
    db.close()


def test_sanitize_db_error_removes_paths() -> None:
    message = sanitize_db_error(
        Exception('Permission Error: Cannot access file "C:\\Users\\x\\a.csv"')
    )
    assert "Users" not in message
    assert "<path>" in message
