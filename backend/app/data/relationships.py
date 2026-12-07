"""Single-column relationship detection, evidence and validation.

Confidence is a heuristic score. Cardinality is *verified*: a side is "one" only when it has no
duplicate non-null keys (strict; 99.9 % unique is not unique).
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Literal

from app.data.database import WorkspaceDatabase, quote_ident
from app.data.profiling import type_family
from app.errors import InvalidRelationshipError
from app.models.relationships import (
    Cardinality,
    Relationship,
    RelationshipEvidence,
    RelationshipStatus,
)
from app.models.workspace import QualityFinding, TableProfile

log = logging.getLogger(__name__)

MIN_CONFIDENCE = 0.5
MAX_FALLBACK_PAIRS = 60


def _norm(name: str) -> str:
    return re.sub(r"[^0-9a-z֐-׿]+", "_", name.lower()).strip("_")


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("ses", "xes", "ches", "shes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def name_score(child_col: str, parent_table: str, parent_col: str) -> float:
    """How strongly the column names suggest that `child_col` references `parent_col`."""
    c, p = _norm(child_col), _norm(parent_col)
    parent_entity = _singular(_norm(parent_table))
    if c == p and c not in ("id", "name", ""):
        return 1.0
    if p == "id" and c in (
        f"{parent_entity}_id",
        f"{_norm(parent_table)}_id",
        f"{parent_entity}id",
    ):
        return 0.9
    if c == f"{parent_entity}_{p}" or (_singular(c) == _singular(p) and c not in ("id", "name")):
        return 0.8
    return 0.0


def types_compatible(a: str, b: str) -> bool:
    fa, fb = type_family(a), type_family(b)
    return fa == fb or {fa, fb} == {"integer", "decimal"}


@dataclass
class _Counts:
    child_non_null: int
    child_distinct: int
    child_nulls: int
    parent_non_null: int
    parent_distinct: int
    matched_distinct: int
    orphans: int


def _counts(db: WorkspaceDatabase, ct: str, cc: str, pt: str, pc: str) -> _Counts:
    c, p = quote_ident(cc), quote_ident(pc)
    row = db.execute_internal(
        f"""
        WITH ch AS (SELECT {c} AS k FROM {quote_ident(ct)}),
             pa AS (SELECT {p} AS k FROM {quote_ident(pt)})
        SELECT
          (SELECT COUNT(k) FROM ch), (SELECT COUNT(DISTINCT k) FROM ch),
          (SELECT COUNT(*) - COUNT(k) FROM ch),
          (SELECT COUNT(k) FROM pa), (SELECT COUNT(DISTINCT k) FROM pa),
          (SELECT COUNT(DISTINCT k) FROM ch WHERE k IN (SELECT k FROM pa)),
          (SELECT COUNT(*) FROM ch WHERE k IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM pa WHERE pa.k = ch.k))
        """
    )[0]
    return _Counts(*(int(v) for v in row))


def verified_cardinality(counts: _Counts) -> Cardinality:
    parent_unique = counts.parent_non_null == counts.parent_distinct
    child_unique = counts.child_non_null == counts.child_distinct
    if parent_unique and child_unique:
        return "1:1"
    if parent_unique:
        return "1:N"
    return "N:M"


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 2) if whole else 0.0


def build_relationship(
    db: WorkspaceDatabase,
    schema: dict[str, dict[str, str]],
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
    *,
    origin: Literal["detected", "manual"],
    status: RelationshipStatus,
    rel_id: str | None = None,
) -> Relationship:
    counts = _counts(db, from_table, from_column, to_table, to_column)
    nscore = max(
        name_score(from_column, to_table, to_column),
        name_score(to_column, from_table, from_column),
    )
    overlap = counts.matched_distinct / counts.child_distinct if counts.child_distinct else 0.0
    parent_uniq = counts.parent_distinct / counts.parent_non_null if counts.parent_non_null else 0.0
    confidence = round(0.3 * nscore + 0.4 * overlap + 0.3 * parent_uniq, 3)
    evidence = RelationshipEvidence(
        name_score=nscore,
        type_compatible=types_compatible(
            schema[from_table][from_column], schema[to_table][to_column]
        ),
        overlap_pct=round(100 * overlap, 2),
        parent_uniqueness_pct=_pct(counts.parent_distinct, counts.parent_non_null),
        child_uniqueness_pct=_pct(counts.child_distinct, counts.child_non_null),
        parent_duplicate_keys=counts.parent_non_null - counts.parent_distinct,
        child_duplicate_keys=counts.child_non_null - counts.child_distinct,
        orphan_count=counts.orphans,
        null_count=counts.child_nulls,
    )
    return Relationship(
        id=rel_id or uuid.uuid4().hex[:10],
        from_table=from_table,
        from_column=from_column,
        to_table=to_table,
        to_column=to_column,
        cardinality=verified_cardinality(counts),
        confidence=min(confidence, 1.0),
        status=status,
        origin=origin,
        evidence=evidence,
    )


def _orient(
    db: WorkspaceDatabase, a: tuple[str, str], b: tuple[str, str]
) -> tuple[tuple[str, str], tuple[str, str]]:
    """Return (child, parent): the parent is the strictly unique side, else the 'id'-named side."""

    def dup(t: str, c: str) -> int:
        q = quote_ident(c)
        return int(
            db.execute_internal(f"SELECT COUNT({q}) - COUNT(DISTINCT {q}) FROM {quote_ident(t)}")[
                0
            ][0]
        )

    da, dbb = dup(*a), dup(*b)
    if (da == 0) != (dbb == 0):
        return (b, a) if da == 0 else (a, b)
    if _norm(a[1]) == "id" and _norm(b[1]) != "id":
        return b, a
    return a, b


def detect_relationships(
    db: WorkspaceDatabase, profiles: list[TableProfile], schema: dict[str, dict[str, str]]
) -> list[Relationship]:
    candidates: dict[tuple[str, str, str, str], float] = {}
    fallback_budget = MAX_FALLBACK_PAIRS
    for i, ta in enumerate(profiles):
        for tb in profiles[i + 1 :]:
            for ca in ta.columns:
                for cb in tb.columns:
                    if not types_compatible(ca.db_type, cb.db_type):
                        continue
                    if type_family(ca.db_type) in ("boolean", "temporal", "decimal"):
                        continue
                    a, b = (ta.table_name, ca.name), (tb.table_name, cb.name)
                    score = max(name_score(a[1], *b), name_score(b[1], *a))
                    if score == 0.0:
                        both_ids = ca.semantic_type == cb.semantic_type == "identifier"
                        if not both_ids or fallback_budget <= 0:
                            continue
                        fallback_budget -= 1
                    child, parent = _orient(db, a, b)
                    candidates[(*child, *parent)] = score
    found: list[Relationship] = []
    for ct, cc, pt, pc in candidates:
        rel = build_relationship(db, schema, ct, cc, pt, pc, origin="detected", status="suggested")
        if rel.evidence.name_score == 0.0 and (
            rel.evidence.overlap_pct < 90 or rel.cardinality == "1:1"
        ):
            # Name-less matches need near-full overlap, and two independent unique keys
            # (e.g. surrogate ids 1..N in unrelated tables) are not evidence of a relationship.
            continue
        if rel.confidence >= MIN_CONFIDENCE and rel.evidence.overlap_pct > 0:
            found.append(rel)
    best: dict[tuple[str, str], Relationship] = {}
    for rel in sorted(found, key=lambda r: -r.confidence):
        best.setdefault((rel.from_table, rel.from_column), rel)
    result = sorted(best.values(), key=lambda r: (r.from_table, r.from_column))
    log.info("Detected %d relationship candidates", len(result))
    return result


def validate_relationship(
    schema: dict[str, dict[str, str]],
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
) -> None:
    for table, column in ((from_table, from_column), (to_table, to_column)):
        if table not in schema:
            raise InvalidRelationshipError(f"Unknown table '{table}'.")
        if column not in schema[table]:
            raise InvalidRelationshipError(f"Unknown column '{column}' in table '{table}'.")
    if from_table == to_table:
        raise InvalidRelationshipError("A relationship must connect two different tables.")
    if not types_compatible(schema[from_table][from_column], schema[to_table][to_column]):
        raise InvalidRelationshipError(
            f"'{from_table}.{from_column}' ({schema[from_table][from_column]}) and "
            f"'{to_table}.{to_column}' ({schema[to_table][to_column]}) have incompatible types."
        )


def orphan_findings(relationships: list[Relationship]) -> list[QualityFinding]:
    return [
        QualityFinding(
            severity="warning",
            table=r.from_table,
            column=r.from_column,
            kind="orphan_keys",
            count=r.evidence.orphan_count,
            message=(
                f"{r.evidence.orphan_count} rows reference a {r.to_table}.{r.to_column} value "
                "that does not exist."
            ),
        )
        for r in relationships
        if r.status != "rejected" and r.evidence.orphan_count > 0
    ]
