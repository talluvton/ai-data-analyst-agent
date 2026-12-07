"""Build and validate chart specifications from query results."""

from __future__ import annotations

from typing import Any

from app.data.database import QueryResult
from app.errors import ChartError
from app.models.charts import ChartSeries, ChartSpec, ChartType

MAX_PIE_SLICES = 12


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def build_chart_spec(
    result: QueryResult,
    *,
    chart_type: ChartType,
    x_column: str,
    y_columns: list[str],
    title: str,
    x_label: str | None = None,
    y_label: str | None = None,
    max_rows: int = 200,
) -> ChartSpec:
    """Validate that the result can be drawn as the requested chart (input shape is validated
    by the tool's Pydantic model)."""
    if not result.rows:
        raise ChartError("The query returned no rows, so there is nothing to chart.")
    for column in [x_column, *y_columns]:
        if column not in result.columns:
            raise ChartError(
                f"Column '{column}' was not returned by the query. "
                f"Returned columns: {', '.join(result.columns)}."
            )
    for y in y_columns:
        values = [r[y] for r in result.rows if r[y] is not None]
        if not values or not all(_is_number(v) for v in values):
            raise ChartError(f"Column '{y}' must be numeric to be plotted.")
    if chart_type == "pie":
        if len(y_columns) != 1:
            raise ChartError("A pie chart takes exactly one y column.")
        if any((r[y_columns[0]] or 0) < 0 for r in result.rows):
            raise ChartError("A pie chart cannot show negative values; use a bar chart.")
        if len(result.rows) > MAX_PIE_SLICES:
            raise ChartError(
                f"A pie chart with more than {MAX_PIE_SLICES} slices is unreadable; "
                "use a bar chart or group small categories."
            )
    if chart_type == "scatter" and not all(
        _is_number(r[x_column]) for r in result.rows if r[x_column] is not None
    ):
        raise ChartError("A scatter chart needs a numeric x column.")

    rows = result.rows[:max_rows]
    data = [{x_column: r[x_column], **{y: r[y] for y in y_columns}} for r in rows]
    return ChartSpec(
        chart_type=chart_type,
        title=title.strip() or "Chart",
        x_key=x_column,
        series=[ChartSeries(key=y, label=y) for y in y_columns],
        data=data,
        x_label=x_label or x_column,
        y_label=y_label or (y_columns[0] if len(y_columns) == 1 else None),
        truncated=result.truncated or len(result.rows) > max_rows,
    )
