"""Domain errors. Each carries a stable code, a user-safe message and an HTTP status."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    code = "internal_error"
    status = 500

    def __init__(self, message: str, *, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class InvalidCsvError(AppError):
    code, status = "invalid_csv", 422


class FileTooLargeError(AppError):
    code, status = "file_too_large", 413


class TooManyFilesError(AppError):
    code, status = "too_many_files", 422


class WorkspaceLimitError(AppError):
    code, status = "workspace_limit", 503


class WorkspaceNotFoundError(AppError):
    code, status = "workspace_not_found", 404


class TurnInProgressError(AppError):
    code, status = "turn_in_progress", 409


class InvalidRelationshipError(AppError):
    code, status = "invalid_relationship", 422


class RelationshipNotFoundError(AppError):
    code, status = "relationship_not_found", 404


class SqlGuardError(AppError):
    code, status = "sql_rejected", 422


class QueryError(AppError):
    code, status = "query_failed", 422


class QueryTimeoutError(AppError):
    code, status = "query_timeout", 422


class WorkspaceClosedError(AppError):
    code, status = "workspace_closed", 409


class ChartError(AppError):
    code, status = "chart_invalid", 422


class AgentError(AppError):
    code, status = "agent_error", 502


class AgentMisconfiguredError(AgentError):
    code = "agent_misconfigured"
