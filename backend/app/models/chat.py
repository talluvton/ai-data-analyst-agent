"""Conversation models: messages, artifacts, activity and streamed events."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.models.charts import ChartSpec
from app.models.workspace import WorkspaceOverview


class QueryArtifact(BaseModel):
    type: Literal["query"] = "query"
    id: str
    tool: Literal["query_dataset", "create_chart"]
    sql: str
    purpose: str | None = None
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    duration_ms: int
    warnings: list[str] = []


class ChartArtifact(BaseModel):
    type: Literal["chart"] = "chart"
    id: str
    query_id: str
    spec: ChartSpec


Artifact = Annotated[QueryArtifact | ChartArtifact, Field(discriminator="type")]


class ActivityItem(BaseModel):
    id: str
    kind: Literal["tool", "skill"]
    name: str
    status: Literal["running", "ok", "error", "loaded", "failed"]
    summary: str | None = None
    duration_ms: int | None = None


class Message(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    activity: list[ActivityItem] = []
    artifacts: list[Artifact] = []
    error: str | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class Suggestion(BaseModel):
    question: str
    tables: list[str] = []
    source: Literal["ai", "heuristic"]


class SuggestionsResponse(BaseModel):
    suggestions: list[Suggestion]


class WorkspaceState(BaseModel):
    overview: WorkspaceOverview
    messages: list[Message]


EventType = Literal[
    "turn_started",
    "skill_started",
    "skill_completed",
    "tool_started",
    "tool_completed",
    "artifact",
    "text_delta",
    "turn_completed",
    "error",
]


class StreamEvent(BaseModel):
    event: EventType
    data: dict[str, Any]
