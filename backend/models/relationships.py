"""Relationship models.

Confidence (heuristic) and cardinality (verified) are deliberately separate fields.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Cardinality = Literal["1:1", "1:N", "N:M"]
RelationshipStatus = Literal["suggested", "confirmed", "rejected"]


class RelationshipEvidence(BaseModel):
    name_score: float = Field(ge=0, le=1)
    type_compatible: bool
    overlap_pct: float
    parent_uniqueness_pct: float
    child_uniqueness_pct: float
    parent_duplicate_keys: int
    child_duplicate_keys: int
    orphan_count: int
    null_count: int


class Relationship(BaseModel):
    id: str
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    cardinality: Cardinality
    """Verified: a side is "one" only when strictly unique (no duplicates among non-null keys)."""
    confidence: float = Field(ge=0, le=1)
    """Heuristic likelihood that the columns are related. Never implies cardinality."""
    status: RelationshipStatus
    origin: Literal["detected", "manual"]
    evidence: RelationshipEvidence


class RelationshipCreate(BaseModel):
    from_table: str
    from_column: str
    to_table: str
    to_column: str


class RelationshipUpdate(BaseModel):
    status: RelationshipStatus | None = None
    from_column: str | None = None
    to_column: str | None = None
