"""Per-table profiles and data quality findings, computed with DuckDB aggregates."""

from __future__ import annotations

import re
from typing import Any

from app.data.database import WorkspaceDatabase, quote_ident, to_json_value
from app.data.ingestion import ParsedCsv
from app.models.workspace import ColumnProfile, QualityFinding, SemanticType, TableProfile

SAMPLE_ROWS = 5
_ID_NAME = re.compile(r"(^id$|_id$|^id_|code$|_key$|^key$|_no$|number$|^uuid$|_uuid$)", re.I)
_TEMPORAL = ("DATE", "TIMESTAMP")


def type_family(db_type: str) -> str:
    t = db_type.upper()
    if t.startswith(("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UBIGINT")):
        return "integer"
    if t.startswith(("DECIMAL", "DOUBLE", "FLOAT", "REAL")):
        return "decimal"
    if t.startswith(_TEMPORAL):
        return "temporal"
    if t.startswith("BOOLEAN"):
        return "boolean"
    return "text"


def is_numeric(db_type: str) -> bool:
    return type_family(db_type) in ("integer", "decimal")


def _semantic(
    name: str, db_type: str, distinct: int, non_null: int, row_count: int, leading_zeros: bool
) -> SemanticType:
    family = type_family(db_type)
    if family == "boolean":
        return "boolean"
    if family == "temporal":
        return "datetime"
    if _ID_NAME.search(name) or leading_zeros:
        return "identifier"
    if family in ("integer", "decimal"):
        return "numeric"
    if non_null and distinct <= max(20, int(row_count * 0.05)) and distinct < non_null:
        return "categorical"
    return "text"


def profile_table(
    db: WorkspaceDatabase, parsed: ParsedCsv, schema: dict[str, str], findings: list[QualityFinding]
) -> TableProfile:
    table = parsed.table_name
    t = quote_ident(table)
    columns = list(schema)
    parts = ["COUNT(*)"]
    for c in columns:
        q = quote_ident(c)
        parts += [f"COUNT({q})", f"COUNT(DISTINCT {q})"]
        if is_numeric(schema[c]):
            parts += [f"MIN({q})", f"MAX({q})", f"AVG({q})"]
        elif type_family(schema[c]) == "temporal":
            parts += [f"MIN({q})", f"MAX({q})", "NULL"]
        else:
            parts += ["NULL", "NULL", "NULL"]
    row = db.execute_internal(f"SELECT {', '.join(parts)} FROM {t}")[0]
    row_count = int(row[0])
    duplicates = (
        int(
            db.execute_internal(
                f"SELECT COUNT(*) - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {t})) FROM {t}"
            )[0][0]
        )
        if row_count
        else 0
    )
    leading = {f.column for f in findings if f.table == table and f.kind == "leading_zeros"}

    profiles: list[ColumnProfile] = []
    for i, c in enumerate(columns):
        non_null, distinct, mn, mx, mean = row[1 + i * 5 : 6 + i * 5]
        missing = row_count - int(non_null)
        notes = []
        if c in leading:
            notes.append("Leading zeros preserved; stored as text.")
        profiles.append(
            ColumnProfile(
                name=c,
                db_type=schema[c],
                semantic_type=_semantic(
                    c, schema[c], int(distinct), int(non_null), row_count, c in leading
                ),
                missing_count=missing,
                missing_pct=round(100 * missing / row_count, 2) if row_count else 0.0,
                distinct_count=int(distinct),
                min=_stat(mn),
                max=_stat(mx),
                mean=float(mean) if mean is not None else None,
                notes=notes,
            )
        )
    samples = db.execute_internal(f"SELECT * FROM {t} LIMIT {SAMPLE_ROWS}")
    sample_rows = [{c: to_json_value(v) for c, v in zip(columns, r, strict=True)} for r in samples]
    return TableProfile(
        table_name=table,
        display_name=parsed.display_name,
        encoding=parsed.encoding,
        delimiter=parsed.delimiter,
        row_count=row_count,
        column_count=len(columns),
        duplicate_row_count=duplicates,
        columns=profiles,
        sample_rows=sample_rows,
    )


def _stat(value: Any) -> str | float | None:
    v = to_json_value(value)
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, bool):
        return str(v)
    return float(v) if isinstance(v, int | float) else str(v)


def profile_findings(profiles: list[TableProfile]) -> list[QualityFinding]:
    findings: list[QualityFinding] = []
    for p in profiles:
        if p.duplicate_row_count:
            findings.append(
                QualityFinding(
                    severity="warning",
                    table=p.table_name,
                    kind="duplicate_rows",
                    count=p.duplicate_row_count,
                    message=(
                        f"{p.duplicate_row_count} rows are exact duplicates of another row. "
                        "They are kept as uploaded."
                    ),
                )
            )
        for c in p.columns:
            if c.missing_count:
                findings.append(
                    QualityFinding(
                        severity="warning" if c.missing_pct >= 5 else "info",
                        table=p.table_name,
                        column=c.name,
                        kind="missing_values",
                        count=c.missing_count,
                        message=f"{c.missing_count} missing values ({c.missing_pct:g}%).",
                    )
                )
            if p.row_count > 1 and c.distinct_count == 1 and c.missing_count == 0:
                findings.append(
                    QualityFinding(
                        severity="info",
                        table=p.table_name,
                        column=c.name,
                        kind="constant_column",
                        message="All rows have the same value.",
                    )
                )
    return findings
