"""Dataset overview models: tables, columns, profiles and data quality findings."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.models.relationships import Relationship

SemanticType = Literal["numeric", "categorical", "datetime", "text", "boolean", "identifier"]
Encoding = Literal["utf-8", "utf-8-sig", "windows-1255"]
FindingKind = Literal[
    "missing_values",
    "duplicate_rows",
    "orphan_keys",
    "mixed_format",
    "leading_zeros",
    "decimal_comma",
    "renamed_column",
    "constant_column",
]


class ColumnProfile(BaseModel):
    name: str
    db_type: str
    semantic_type: SemanticType
    missing_count: int
    missing_pct: float
    distinct_count: int
    min: str | float | None = None
    max: str | float | None = None
    mean: float | None = None
    notes: list[str] = []


class QualityFinding(BaseModel):
    severity: Literal["info", "warning"]
    table: str
    column: str | None = None
    kind: FindingKind
    message: str
    count: int | None = None


class TableProfile(BaseModel):
    table_name: str
    display_name: str
    encoding: Encoding
    delimiter: str | None
    row_count: int
    column_count: int
    duplicate_row_count: int
    columns: list[ColumnProfile]
    sample_rows: list[dict[str, Any]]


class WorkspaceOverview(BaseModel):
    workspace_id: str
    created_at: datetime
    tables: list[TableProfile]
    findings: list[QualityFinding]
    relationships: list[Relationship]
