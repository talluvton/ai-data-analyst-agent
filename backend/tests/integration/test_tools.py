"""MCP tool handlers against a real fixture workspace (no model involved)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest

from app.agent.tools import DataTools
from app.config import Settings
from app.workspaces import Workspace, WorkspaceStore
from tests.conftest import ecommerce_files


@pytest.fixture
async def ws() -> AsyncIterator[Workspace]:
    store = WorkspaceStore(Settings())
    workspace = await store.create(ecommerce_files())
    yield workspace
    await store.shutdown()


@pytest.fixture
def events() -> list[tuple[str, dict[str, Any]]]:
    return []


@pytest.fixture
def tools(ws: Workspace, events: list) -> DataTools:
    return DataTools(
        ws,
        Settings(agent_row_cap=5, ui_row_cap=50, chart_row_cap=20),
        lambda e, d: events.append((e, d)),
    )


def payload(result: dict[str, Any]) -> Any:
    text = result["content"][0]["text"]
    return text if result.get("is_error") else json.loads(text)


async def test_inspect_dataset_all_and_one(tools: DataTools, events: list) -> None:
    everything = payload(await tools.inspect_dataset({}))
    assert {t["table_name"] for t in everything["data"]["tables"]} == {
        "customers",
        "orders",
        "order_items",
        "products",
    }
    one = payload(await tools.inspect_dataset({"table": "orders"}))
    assert [t["table_name"] for t in one["data"]["tables"]] == ["orders"]
    missing = await tools.inspect_dataset({"table": "nope"})
    assert missing["is_error"] and "Available:" in missing["content"][0]["text"]
    assert [e for e, _ in events].count("tool_started") == 3
    assert events[-1][1]["status"] == "error"


async def test_inspect_relationships(tools: DataTools) -> None:
    result = payload(await tools.inspect_relationships({}))
    assert len(result["data"]["relationships"]) >= 3
    assert any("Rejected" in n for n in result["notes"])


async def test_query_dataset_caps_rows_and_emits_artifact(tools: DataTools, events: list) -> None:
    sql = "SELECT order_id, shipping_cost FROM orders ORDER BY order_id"
    result = payload(await tools.query_dataset({"sql": sql, "purpose": "list orders"}))
    assert len(result["data"]["rows"]) == 5 and result["data"]["truncated"]
    artifact = next(d for e, d in events if e == "artifact")
    assert artifact["type"] == "query" and artifact["sql"] == sql
    assert artifact["row_count"] == 50 and artifact["truncated"]
    assert any("truncated" in w for w in artifact["warnings"])
    assert [e for e, _ in events] == ["tool_started", "artifact", "tool_completed"]


async def test_query_dataset_rejects_unsafe_sql_without_artifact(
    tools: DataTools, events: list
) -> None:
    for sql in ("DROP TABLE orders", "SELECT * FROM read_csv('x.csv')", "SELECT * FROM nope"):
        result = await tools.query_dataset({"sql": sql, "purpose": "x"})
        assert result["is_error"]
    assert not any(e == "artifact" for e, _ in events)
    bad_input = await tools.query_dataset({"purpose": "missing sql"})
    assert bad_input["is_error"] and "sql" in bad_input["content"][0]["text"]
    bad_chart = await tools.create_chart(
        {
            "sql": "SELECT 1 AS x, 2 AS y",
            "chart_type": "radar",
            "x_column": "x",
            "y_columns": ["y"],
            "title": "t",
        }
    )
    assert bad_chart["is_error"] and "chart_type" in bad_chart["content"][0]["text"]


async def test_rejected_relationship_blocked_in_both_tools(ws: Workspace, tools: DataTools) -> None:
    rel = next(
        r for r in ws.relationships if r.from_table == "orders" and r.to_table == "customers"
    )
    ws.relationships = [
        r.model_copy(update={"status": "rejected"}) if r.id == rel.id else r
        for r in ws.relationships
    ]
    sql = (
        "SELECT c.region, COUNT(*) AS n FROM orders o JOIN customers c "
        "ON o.customer_id = c.customer_id GROUP BY 1"
    )
    query = await tools.query_dataset({"sql": sql, "purpose": "x"})
    chart = await tools.create_chart(
        {"sql": sql, "chart_type": "bar", "x_column": "region", "y_columns": ["n"], "title": "t"}
    )
    for result in (query, chart):
        assert result["is_error"] and "rejected" in result["content"][0]["text"]


async def test_suggested_join_warning_passed_to_model(tools: DataTools) -> None:
    sql = (
        "SELECT c.region, COUNT(*) AS n FROM orders o JOIN customers c "
        "ON o.customer_id = c.customer_id GROUP BY 1"
    )
    result = payload(await tools.query_dataset({"sql": sql, "purpose": "x"}))
    assert any("unconfirmed" in w for w in result["warnings"])


async def test_create_chart_emits_query_and_chart(tools: DataTools, events: list) -> None:
    sql = "SELECT category, COUNT(*) AS n FROM products GROUP BY 1 ORDER BY 2 DESC"
    result = payload(
        await tools.create_chart(
            {
                "sql": sql,
                "chart_type": "bar",
                "x_column": "category",
                "y_columns": ["n"],
                "title": "Products per category",
            }
        )
    )
    assert result["status"] == "chart_created" and result["chart"]["rows_visualized"] == 6
    # The model gets the charted values, so it can quote them without re-running the query.
    assert result["data"]["columns"] == ["category", "n"] and len(result["data"]["rows"]) == 5
    assert result["data"]["row_count"] == 6 and result["data"]["truncated"]
    assert result["notes"]
    artifacts = [d for e, d in events if e == "artifact"]
    assert [a["type"] for a in artifacts] == ["query", "chart"]
    assert artifacts[1]["query_id"] == artifacts[0]["id"]
    assert artifacts[0]["sql"] == sql


async def test_create_chart_invalid_column_is_actionable(tools: DataTools) -> None:
    result = await tools.create_chart(
        {
            "sql": "SELECT category FROM products",
            "chart_type": "bar",
            "x_column": "category",
            "y_columns": ["total"],
            "title": "t",
        }
    )
    assert result["is_error"] and "Returned columns" in result["content"][0]["text"]


async def test_tool_payload_clips_long_values(ws: Workspace, tools: DataTools) -> None:
    result = payload(
        await tools.query_dataset({"sql": "SELECT repeat('x', 1000) AS v", "purpose": "x"})
    )
    assert len(result["data"]["rows"][0]["v"]) <= 201
