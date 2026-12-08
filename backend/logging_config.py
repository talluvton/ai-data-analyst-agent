"""Logging setup with secret redaction.

Policy (CLAUDE.md): log metadata only, never secrets, cell values, result rows or raw SQL.
The redaction filter is a safety net for API-key-shaped strings; callers must still avoid
passing data values to the logger.
"""

from __future__ import annotations

import hashlib
import logging
import re
import traceback
from typing import Any

_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)\S+"),
]


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = message
        for pattern in _SECRET_PATTERNS:
            redacted = pattern.sub(
                lambda m: (m.group(1) if m.groups() else "") + "[REDACTED]", redacted
            )
        if redacted != message:
            record.msg, record.args = redacted, None
        return True


class SafeFormatter(logging.Formatter):
    """Tracebacks keep the frames and the exception type but drop exception messages, which can
    contain SQL fragments or cell values (for example DuckDB conversion errors)."""

    def formatException(self, ei: Any) -> str:
        exc_type, _, tb = ei
        frames = "".join(traceback.format_tb(tb))
        name = exc_type.__name__ if exc_type else "Exception"
        header = "Traceback (most recent call last):"
        return f"{header}\n{frames}{name}: <message omitted>"


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        SafeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S")
    )
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # The SDK logs CLI paths at INFO; keep third-party noise down.
    logging.getLogger("claude_agent_sdk").setLevel(logging.WARNING)


def sql_fingerprint(sql: str) -> str:
    """Stable short identifier for a SQL statement, safe to log instead of the SQL itself."""
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()[:12]
