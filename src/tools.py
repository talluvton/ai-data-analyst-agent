import json
import tempfile
import uuid
from pathlib import Path
from typing import Any

import duckdb
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd

from claude_agent_sdk import tool


MAX_QUERY_ROWS = 100
MAX_CHART_ROWS = 50

CHART_DIR = (
    Path(tempfile.gettempdir())
    / "data_analyst_agent_charts"
)

CHART_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


def validate_select_query(
    sql: str,
) -> tuple[bool, str]:
    """
    Validate that the SQL is a single read-only SELECT query.
    """

    normalized_sql = sql.strip().rstrip(";").strip()

    if not normalized_sql.lower().startswith("select"):
        return (
            False,
            "Only SELECT queries are allowed.",
        )

    if ";" in normalized_sql:
        return (
            False,
            "Multiple SQL statements are not allowed.",
        )

    forbidden_terms = [
        "read_csv",
        "read_parquet",
        "read_json",
        "attach ",
        "install ",
        "load ",
        "copy ",
        "pragma ",
    ]

    sql_lower = normalized_sql.lower()

    if any(
        term in sql_lower
        for term in forbidden_terms
    ):
        return (
            False,
            "The query contains an operation "
            "that is not allowed.",
        )

    return True, normalized_sql


def run_query(
    dataset_path: Path,
    sql: str,
) -> pd.DataFrame:
    """
    Execute SQL against the CSV dataset using DuckDB.
    """

    df = pd.read_csv(dataset_path)

    result = duckdb.query_df(
        df,
        "dataset",
        sql,
    ).to_df()

    return result


def create_data_tools(
    dataset_path: str,
):
    """
    Create MCP tools bound to one specific CSV dataset.

    The generated_charts list lets the application know
    whether Claude created a visualization during this turn.
    """

    path = Path(dataset_path)

    generated_charts: list[str] = []

    @tool(
        "inspect_dataset",
        (
            "Inspect the currently loaded CSV dataset. "
            "Returns file name, row count, columns, data types, "
            "missing values, and sample rows."
        ),
        {},
    )
    async def inspect_dataset(
        args: dict[str, Any],
    ) -> dict[str, Any]:

        try:
            df = pd.read_csv(path)

            summary = {
                "file_name": path.name,
                "row_count": len(df),
                "column_count": len(df.columns),
                "columns": list(df.columns),
                "data_types": {
                    column: str(dtype)
                    for column, dtype
                    in df.dtypes.items()
                },
                "missing_values": (
                    df.isnull()
                    .sum()
                    .to_dict()
                ),
                "sample_rows": (
                    df.head(5)
                    .to_dict(orient="records")
                ),
            }

            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            summary,
                            ensure_ascii=False,
                            default=str,
                        ),
                    }
                ]
            }

        except Exception as exc:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Failed to inspect dataset: "
                            f"{exc}"
                        ),
                    }
                ],
                "is_error": True,
            }

    @tool(
        "query_dataset",
        (
            "Run a read-only SQL SELECT query against "
            "the currently loaded dataset. "
            "The CSV is available as a table named 'dataset'. "
            "Use this for calculations, aggregation, filtering, "
            "grouping, comparisons, and data analysis."
        ),
        {
            "sql": str,
        },
    )
    async def query_dataset(
        args: dict[str, Any],
    ) -> dict[str, Any]:

        sql = args["sql"]

        valid, result_or_error = (
            validate_select_query(sql)
        )

        if not valid:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": result_or_error,
                    }
                ],
                "is_error": True,
            }

        try:
            result = run_query(
                path,
                result_or_error,
            )

            truncated = (
                len(result) > MAX_QUERY_ROWS
            )

            result = result.head(
                MAX_QUERY_ROWS
            )

            payload = {
                "rows": (
                    result
                    .to_dict(orient="records")
                ),
                "row_count_returned": len(result),
                "truncated": truncated,
            }

            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            payload,
                            ensure_ascii=False,
                            default=str,
                        ),
                    }
                ]
            }

        except Exception as exc:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"Query failed: {exc}"
                        ),
                    }
                ],
                "is_error": True,
            }

    @tool(
        "create_chart",
        (
            "Create a chart from the dataset. "
            "Use this when the user explicitly requests a chart "
            "or when a visualization would materially improve "
            "the analysis. "
            "Provide a read-only SELECT query returning the data "
            "to visualize, the chart type, x column, y column, "
            "and a descriptive title. "
            "Supported chart types: bar, line, pie, scatter."
        ),
        {
            "sql": str,
            "chart_type": str,
            "x_column": str,
            "y_column": str,
            "title": str,
        },
    )
    async def create_chart(
        args: dict[str, Any],
    ) -> dict[str, Any]:

        sql = args["sql"]
        chart_type = (
            args["chart_type"]
            .strip()
            .lower()
        )
        x_column = args["x_column"]
        y_column = args["y_column"]
        title = args["title"]

        supported_types = {
            "bar",
            "line",
            "pie",
            "scatter",
        }

        if chart_type not in supported_types:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Unsupported chart type. "
                            "Use bar, line, pie, or scatter."
                        ),
                    }
                ],
                "is_error": True,
            }

        valid, result_or_error = (
            validate_select_query(sql)
        )

        if not valid:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": result_or_error,
                    }
                ],
                "is_error": True,
            }

        try:
            result = run_query(
                path,
                result_or_error,
            )

            if result.empty:
                return {
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "The query returned no rows, "
                                "so a chart cannot be created."
                            ),
                        }
                    ],
                    "is_error": True,
                }

            if x_column not in result.columns:
                return {
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Column '{x_column}' "
                                "was not returned by the query."
                            ),
                        }
                    ],
                    "is_error": True,
                }

            if y_column not in result.columns:
                return {
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Column '{y_column}' "
                                "was not returned by the query."
                            ),
                        }
                    ],
                    "is_error": True,
                }

            result = result.head(
                MAX_CHART_ROWS
            )

            plt.figure(
                figsize=(8, 4.5)
            )

            if chart_type == "bar":
                plt.bar(
                    result[x_column].astype(str),
                    result[y_column],
                )

                if len(result) > 4:
                    plt.xticks(
                        rotation=45,
                        ha="right",
                    )

            elif chart_type == "line":
                plt.plot(
                    result[x_column].astype(str),
                    result[y_column],
                    marker="o",
                )

                if len(result) > 4:
                    plt.xticks(
                        rotation=45,
                        ha="right",
                    )

            elif chart_type == "scatter":
                plt.scatter(
                    result[x_column],
                    result[y_column],
                )

            elif chart_type == "pie":
                plt.pie(
                    result[y_column],
                    labels=(
                        result[x_column]
                        .astype(str)
                    ),
                    autopct="%1.1f%%",
                )

            plt.title(title)

            if chart_type != "pie":
                plt.xlabel(x_column)
                plt.ylabel(y_column)

            plt.tight_layout()

            chart_path = (
                CHART_DIR
                / f"chart_{uuid.uuid4().hex}.png"
            )

            plt.savefig(
                chart_path,
                dpi=150,
                bbox_inches="tight",
            )

            plt.close()

            generated_charts.append(
                str(chart_path)
            )

            payload = {
                "status": "chart_created",
                "chart_type": chart_type,
                "title": title,
                "x_column": x_column,
                "y_column": y_column,
                "rows_visualized": len(result),
            }

            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            payload,
                            ensure_ascii=False,
                        ),
                    }
                ]
            }

        except Exception as exc:
            plt.close()

            return {
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Chart creation failed: "
                            f"{exc}"
                        ),
                    }
                ],
                "is_error": True,
            }

    return (
        inspect_dataset,
        query_dataset,
        create_chart,
        generated_charts,
    )