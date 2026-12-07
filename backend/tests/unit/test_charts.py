from __future__ import annotations

import pytest

from app.data.charts import build_chart_spec
from app.data.database import QueryResult
from app.errors import ChartError


def result(rows: list[dict], truncated: bool = False) -> QueryResult:
    return QueryResult(
        columns=list(rows[0]) if rows else ["x", "y"], rows=rows, truncated=truncated, duration_ms=1
    )


def test_chart_spec_built_and_truncated_to_row_cap() -> None:
    rows = [{"x": f"k{i}", "y": i + 0.5} for i in range(10)]
    spec = build_chart_spec(
        result(rows), chart_type="bar", x_column="x", y_columns=["y"], title="T", max_rows=5
    )
    assert spec.chart_type == "bar" and spec.series[0].key == "y"
    assert spec.truncated and len(spec.data) == 5


@pytest.mark.parametrize(
    ("rows", "kwargs", "message"),
    [
        ([], {"chart_type": "bar"}, "no rows"),
        ([{"x": "a", "y": 1}], {"chart_type": "bar", "y_columns": ["z"]}, "not returned"),
        ([{"x": "a", "y": "text"}], {"chart_type": "bar"}, "numeric"),
        ([{"x": "a", "y": -1}], {"chart_type": "pie"}, "negative"),
        ([{"x": str(i), "y": 1} for i in range(13)], {"chart_type": "pie"}, "slices"),
        ([{"x": "a", "y": 1}], {"chart_type": "scatter"}, "numeric x"),
    ],
)
def test_chart_validation_errors(rows, kwargs, message) -> None:
    args = {"x_column": "x", "y_columns": ["y"], "title": "T", **kwargs}
    with pytest.raises(ChartError, match=message):
        build_chart_spec(result(rows), **args)
