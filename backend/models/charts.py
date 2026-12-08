"""Chart specification rendered by the frontend with Recharts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ChartType = Literal["bar", "line", "area", "pie", "scatter"]


class ChartSeries(BaseModel):
    key: str
    label: str


class ChartSpec(BaseModel):
    chart_type: ChartType
    title: str
    x_key: str
    series: list[ChartSeries] = Field(min_length=1, max_length=4)
    data: list[dict[str, Any]]
    x_label: str | None = None
    y_label: str | None = None
    truncated: bool = False
