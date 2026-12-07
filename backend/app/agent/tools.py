"""The four MCP tools: capabilities with structured results and actionable errors.

`query_dataset` and `create_chart` share one guard-and-execute path. Every artifact shown to the
user comes from the execution that happened here. Data values are only placed under "data".
Each tool's input schema is generated from its Pydantic model, which also validates the input.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool
from claude_agent_sdk.types import McpSdkServerConfig
from pydantic import BaseModel, Field, ValidationError

from app.config import Settings
from app.data.charts import build_chart_spec
from app.data.database import QueryResult
from app.data.sql_guard import GuardResult, validate_sql
from app.errors import AppError
from app.models.charts import ChartType
from app.models.chat import ChartArtifact, QueryArtifact
from app.workspaces import Workspace

log = logging.getLogger(__name__)

MAX_VALUE_CHARS = 200

Emit = Callable[[str, dict[str, Any]], None]
Payload = dict[str, Any]


class InspectDatasetInput(BaseModel):
    table: str | None = Field(default=None, description="Optional table name.")


class InspectRelationshipsInput(BaseModel):
    pass


class QueryInput(BaseModel):
    sql: str = Field(min_length=1, description="One read-only DuckDB SELECT/WITH query.")
    purpose: str = Field(default="", description="Short description of what it computes.")


class ChartInput(BaseModel):
    sql: str = Field(min_length=1, description="Read-only query aggregated to the chart grain.")
    chart_type: ChartType
    x_column: str = Field(description="Result column for the x axis or categories.")
    y_columns: list[str] = Field(
        min_length=1, max_length=4, description="Numeric result columns to plot."
    )
    title: str
    x_label: str | None = None
    y_label: str | None = None


def _clip(value: Any) -> Any:
    if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
        return value[:MAX_VALUE_CHARS] + "…"
    return value


def _ok(payload: Payload) -> Payload:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}]
    }


def _error(message: str) -> Payload:
    return {"content": [{"type": "text", "text": message}], "is_error": True}


def _input_error(exc: ValidationError) -> str:
    first = exc.errors()[0]
    where = ".".join(str(p) for p in first.get("loc", ())) or "input"
    return f"Invalid tool input ({where}: {first.get('msg', 'invalid')})."


def _query_artifact(
    tool_name: Literal["query_dataset", "create_chart"],
    guard: GuardResult,
    result: QueryResult,
    purpose: str,
    warnings: list[str],
) -> QueryArtifact:
    return QueryArtifact(
        id=uuid.uuid4().hex[:12],
        tool=tool_name,
        sql=guard.sql,
        purpose=purpose or None,
        columns=result.columns,
        rows=result.rows,
        row_count=len(result.rows),
        truncated=result.truncated,
        duration_ms=result.duration_ms,
        warnings=warnings,
    )


def _result_for_agent(result: QueryResult, agent_cap: int) -> tuple[dict[str, Any], list[str]]:
    """The query result the model sees: capped, clipped rows plus a note when rows were cut."""
    rows = [{k: _clip(v) for k, v in r.items()} for r in result.rows[:agent_cap]]
    data = {
        "columns": result.columns,
        "rows": rows,
        "row_count": len(result.rows),
        "truncated": result.truncated or len(result.rows) > agent_cap,
    }
    notes = []
    if len(result.rows) > agent_cap:
        notes.append(f"Only the first {agent_cap} rows are shown to you; aggregate in SQL.")
    return data, notes


class DataTools:
    """Tool handlers bound to one workspace and one turn's event emitter."""

    def __init__(self, ws: Workspace, settings: Settings, emit: Emit) -> None:
        self.ws = ws
        self.settings = settings
        self.emit = emit

    async def _guarded(self, sql: str, max_rows: int) -> tuple[GuardResult, QueryResult]:
        """The single execution path for agent SQL: guard first, then run with limits."""
        guard = validate_sql(
            sql, self.ws.schema, self.ws.relationships, max_chars=self.settings.max_sql_chars
        )
        result = await self.ws.db.run(
            lambda: self.ws.db.execute_query(guard.sql, max_rows, self.settings.query_timeout_s)
        )
        return guard, result

    async def _run(
        self, name: str, summary: str, body: Callable[[], Awaitable[tuple[Payload, str]]]
    ) -> Payload:
        """Run one tool call as a real activity item: started, then ok or error."""
        call_id = uuid.uuid4().hex[:12]
        self.emit("tool_started", {"call_id": call_id, "tool": name, "summary": summary})
        start = time.perf_counter()
        status, result_summary = "ok", None
        try:
            payload, result_summary = await body()
            return _ok(payload)
        except ValidationError as exc:
            status, result_summary = "error", "Invalid input"
            return _error(_input_error(exc))
        except AppError as exc:
            status, result_summary = "error", exc.message
            log.info("Tool %s failed: %s", name, type(exc).__name__)
            return _error(exc.message)
        except Exception as exc:
            status, result_summary = "error", "Internal error"
            log.exception("Tool %s crashed (%s)", name, type(exc).__name__)
            return _error("The tool failed unexpectedly. Try a simpler query.")
        finally:
            self.emit(
                "tool_completed",
                {
                    "call_id": call_id,
                    "tool": name,
                    "status": status,
                    "duration_ms": int((time.perf_counter() - start) * 1000),
                    "summary": result_summary,
                },
            )

    async def inspect_dataset(self, args: dict[str, Any]) -> Payload:
        async def body() -> tuple[Payload, str]:
            table = InspectDatasetInput.model_validate(args).table
            profiles = self.ws.profiles
            if table:
                profiles = [p for p in profiles if p.table_name == table]
                if not profiles:
                    names = ", ".join(p.table_name for p in self.ws.profiles)
                    raise AppError(f"Table '{table}' not found. Available: {names}.")
            tables = []
            for p in profiles:
                d = p.model_dump(mode="json")
                d["sample_rows"] = [{k: _clip(v) for k, v in r.items()} for r in p.sample_rows]
                for c in d["columns"]:
                    c["min"], c["max"] = _clip(c["min"]), _clip(c["max"])
                tables.append(d)
            wanted = {p.table_name for p in profiles}
            findings = [f.model_dump() for f in self.ws.findings if f.table in wanted]
            return {"data": {"tables": tables, "findings": findings}}, f"{len(tables)} tables"

        return await self._run("inspect_dataset", str(args.get("table") or "all tables"), body)

    async def inspect_relationships(self, args: dict[str, Any]) -> Payload:
        async def body() -> tuple[Payload, str]:
            rels = [r.model_dump(mode="json") for r in self.ws.relationships]
            payload = {
                "data": {"relationships": rels},
                "notes": [
                    "Rejected relationships cannot be used in queries.",
                    "Cardinality is verified by strict uniqueness; confidence is a heuristic.",
                    "Validate suggested relationships before relying on them.",
                ],
            }
            return payload, f"{len(rels)} relationships"

        return await self._run("inspect_relationships", "relationships", body)

    async def query_dataset(self, args: dict[str, Any]) -> Payload:
        async def body() -> tuple[Payload, str]:
            params = QueryInput.model_validate(args)
            ui_cap, agent_cap = self.settings.ui_row_cap, self.settings.agent_row_cap
            guard, result = await self._guarded(params.sql, ui_cap)
            warnings = list(guard.warnings)
            if result.truncated:
                warnings.append(f"Result truncated to {ui_cap} rows.")
            artifact = _query_artifact("query_dataset", guard, result, params.purpose, warnings)
            self.emit("artifact", artifact.model_dump(mode="json"))
            data, notes = _result_for_agent(result, agent_cap)
            payload: Payload = {"data": data, "warnings": warnings}
            if notes:
                payload["notes"] = notes
            return payload, f"{len(result.rows)} rows"

        return await self._run("query_dataset", str(args.get("purpose") or "query"), body)

    async def create_chart(self, args: dict[str, Any]) -> Payload:
        async def body() -> tuple[Payload, str]:
            params = ChartInput.model_validate(args)
            cap = self.settings.chart_row_cap
            guard, result = await self._guarded(params.sql, cap)
            spec = build_chart_spec(
                result,
                chart_type=params.chart_type,
                x_column=params.x_column,
                y_columns=params.y_columns,
                title=params.title,
                x_label=params.x_label,
                y_label=params.y_label,
                max_rows=cap,
            )
            warnings = list(guard.warnings)
            if spec.truncated:
                warnings.append(f"Chart limited to {cap} rows.")
            query = _query_artifact("create_chart", guard, result, params.title, warnings)
            chart = ChartArtifact(id=uuid.uuid4().hex[:12], query_id=query.id, spec=spec)
            self.emit("artifact", query.model_dump(mode="json"))
            self.emit("artifact", chart.model_dump(mode="json"))
            # The charted rows come back too, so the answer can quote them without re-running SQL.
            data, notes = _result_for_agent(result, self.settings.agent_row_cap)
            payload: Payload = {
                "status": "chart_created",
                "chart": {
                    "type": spec.chart_type,
                    "title": spec.title,
                    "rows_visualized": len(spec.data),
                    "truncated": spec.truncated,
                },
                "data": data,
                "warnings": warnings,
            }
            if notes:
                payload["notes"] = notes
            return payload, f"{spec.chart_type} chart, {len(spec.data)} points"

        return await self._run("create_chart", str(args.get("title") or "chart"), body)


def _tool(
    name: str, description: str, model: type[BaseModel], handler: Callable[..., Any]
) -> SdkMcpTool[Any]:
    return tool(name, description, model.model_json_schema())(handler)


def create_data_server(ws: Workspace, settings: Settings, emit: Emit) -> McpSdkServerConfig:
    handlers = DataTools(ws, settings, emit)
    tools = [
        _tool(
            "inspect_dataset",
            "Inspect the workspace tables: columns, types, roles, statistics, sample rows and data "
            "quality findings. Pass `table` to inspect one table.",
            InspectDatasetInput,
            handlers.inspect_dataset,
        ),
        _tool(
            "inspect_relationships",
            "List relationships between tables with status (confirmed/suggested/rejected), "
            "verified cardinality, confidence and evidence.",
            InspectRelationshipsInput,
            handlers.inspect_relationships,
        ),
        _tool(
            "query_dataset",
            "Run one read-only DuckDB SQL query (SELECT/WITH) over the workspace tables. "
            "Quote identifiers with double quotes when needed. Returns columns, rows and warnings.",
            QueryInput,
            handlers.query_dataset,
        ),
        _tool(
            "create_chart",
            "Run one read-only query and show its result to the user as an interactive chart "
            "(bar, line, area, pie or scatter). y_columns must be numeric result columns. "
            "Returns the charted rows as well, so there is no need to run the same query again.",
            ChartInput,
            handlers.create_chart,
        ),
    ]
    return create_sdk_mcp_server(name="data", version="1.0.0", tools=tools)
