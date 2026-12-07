"""Logging hygiene: no secrets, SQL text or cell values in logs."""

from __future__ import annotations

import logging
import sys

from app.data.sql_guard import validate_sql
from app.logging_config import RedactingFilter, SafeFormatter, sql_fingerprint
from tests.conftest import csv_file


def test_redacting_filter_masks_api_keys(caplog) -> None:
    logger = logging.getLogger("test.redact")
    logger.addFilter(RedactingFilter())
    with caplog.at_level(logging.INFO, logger="test.redact"):
        logger.info("using key sk-ant-api03-abcdefghijklmnop and api_key=secret123")
    assert "abcdefghijklmnop" not in caplog.text
    assert "secret123" not in caplog.text


def test_logs_never_contain_sql_or_cell_values(load_db, caplog) -> None:
    sentinel_value, sentinel_sql = "SENTINEL_CELL_9b1", "SENTINEL_LITERAL_4f2"
    sql = f"SELECT * FROM t WHERE a <> '{sentinel_sql}'"
    with caplog.at_level(logging.DEBUG):
        db, _ = load_db([csv_file("t.csv", f"a,b\n{sentinel_value},1\n")])
        guard = validate_sql(sql, db.table_columns(), [])
        db.execute_query(guard.sql, 10, 5)
    assert sentinel_value not in caplog.text
    assert sentinel_sql not in caplog.text
    assert guard.fingerprint == sql_fingerprint(sql)
    assert guard.fingerprint in caplog.text


def test_tracebacks_omit_exception_messages() -> None:
    cell = "SECRET" + "_CELL"  # the value must not appear in a source line shown in the traceback
    try:
        raise ValueError(f"Could not convert string '{cell}' to INT32")
    except ValueError:
        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "failed", None, sys.exc_info())
    text = SafeFormatter("%(message)s").format(record)
    assert "SECRET_CELL" not in text
    assert "ValueError: <message omitted>" in text and "test_tracebacks_omit" in text
