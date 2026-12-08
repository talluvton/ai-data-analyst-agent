"""End-to-end agent turns through the real bundled Claude Code CLI and a local mock Messages API.

Offline and free: the CLI talks only to tests/support/mock_anthropic.py with a dummy key.
The mock scripts the model's tool calls, so these tests verify wiring, sandboxing and streaming,
not model behavior.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

import agent.configuration as configuration
from agent.engine import AgentTurn
from config import Settings
from main import create_app
from tests.conftest import upload_ecommerce
from tests.integration.conftest import parse_sse

pytestmark = pytest.mark.cli

DUMMY_KEY = "sk-ant-dummy-offline-tests-only"
SHIPPING_SQL = (
    "WITH o AS (SELECT customer_id, SUM(shipping_cost) AS s FROM orders GROUP BY 1) "
    "SELECT c.region, SUM(o.s) AS shipping FROM o JOIN customers c "
    "ON c.customer_id = o.customer_id GROUP BY 1 ORDER BY 1"
)
FULL = [
    [("tool", "Skill", {"skill": "analyst:relational-analysis"})],
    [("tool", "mcp__data__inspect_relationships", {})],
    [("tool", "mcp__data__query_dataset", {"sql": SHIPPING_SQL, "purpose": "shipping by region"})],
    [("tool", "Skill", {"skill": "analyst:data-visualization"})],
    [
        (
            "tool",
            "mcp__data__create_chart",
            {
                "sql": SHIPPING_SQL,
                "chart_type": "bar",
                "x_column": "region",
                "y_columns": ["shipping"],
                "title": "Shipping cost by region",
            },
        )
    ],
    [("text", "Shipping cost is highest in the North region.")],
]
FORBIDDEN = [
    [("tool", "Bash", {"command": "whoami"})],
    [("tool", "Read", {"file_path": "C:/Windows/win.ini"})],
    [("tool", "Skill", {"skill": "update-config"})],
    [("tool", "mcp__other__anything", {})],
    [
        (
            "tool",
            "mcp__data__query_dataset",
            {"sql": "SELECT * FROM read_csv('x.csv')", "purpose": "x"},
        )
    ],
    [("text", "Done.")],
]


@pytest.fixture
async def agent_client(mock_api):
    state, url = mock_api
    state.scenarios.update({"full": FULL, "forbidden": FORBIDDEN})
    settings = Settings(
        anthropic_api_key=DUMMY_KEY,
        anthropic_base_url=url,  # type: ignore[arg-type]
        ai_suggestions=True,
        sweep_interval_s=3600,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t", timeout=120) as c:
            c.app = app  # type: ignore[attr-defined]
            c.mock = state  # type: ignore[attr-defined]
            yield c


async def _ask(client: httpx.AsyncClient, wid: str, message: str) -> list[tuple[str, dict]]:
    response = await client.post(f"/api/workspaces/{wid}/chat", json={"message": message})
    assert response.status_code == 200
    return parse_sse(response.text)


def _messages_requests(state) -> list[dict]:
    return [r for r in state.requests if r["path"].split("?")[0].endswith("/v1/messages")]


async def test_full_turn_streams_real_skill_and_tool_events(agent_client) -> None:
    wid = (await upload_ecommerce(agent_client)).json()["workspace_id"]
    events = await _ask(agent_client, wid, "SCENARIO:full What is the shipping cost by region?")
    names = [e for e, _ in events]
    assert names[0] == "turn_started" and names[-1] == "turn_completed"
    assert "error" not in names

    skills = [(d["name"], d["status"]) for e, d in events if e == "skill_completed"]
    assert skills == [("relational-analysis", "loaded"), ("data-visualization", "loaded")]
    tools = [(d["tool"], d["status"]) for e, d in events if e == "tool_completed"]
    assert tools == [
        ("inspect_relationships", "ok"),
        ("query_dataset", "ok"),
        ("create_chart", "ok"),
    ]
    artifacts = [d for e, d in events if e == "artifact"]
    assert [a["type"] for a in artifacts] == ["query", "query", "chart"]
    assert (
        artifacts[0]["sql"] == SHIPPING_SQL and artifacts[0]["row_count"] == 6
    )  # 5 regions + missing region
    text = "".join(d["text"] for e, d in events if e == "text_delta")
    assert "North" in text

    final = events[-1][1]["message"]
    assert final["content"] == "Shipping cost is highest in the North region."
    assert [a["kind"] for a in final["activity"]] == ["skill", "tool", "tool", "skill", "tool"]
    assert len(final["artifacts"]) == 3

    store = agent_client.app.state.store
    assert store.get(wid).session_id

    # What the model actually received: only the sandboxed tool set, no repo context.
    for request in _messages_requests(agent_client.mock):
        # The pinned CLI also sends a non-callable, defer_loading "DeferredToolPlaceholder";
        # the PreToolUse gate would deny it if it were ever called.
        sent = [t for t in request["tools"] if t != "DeferredToolPlaceholder"]
        assert sorted(sent) == sorted(
            [
                "Skill",
                "mcp__data__inspect_dataset",
                "mcp__data__inspect_relationships",
                "mcp__data__query_dataset",
                "mcp__data__create_chart",
            ]
        )
        blob = json.dumps(request, ensure_ascii=False)
        assert "Portfolio-grade" not in blob and "CLAUDE.md" not in blob


async def test_forbidden_tools_and_skills_are_denied(agent_client) -> None:
    wid = (await upload_ecommerce(agent_client)).json()["workspace_id"]
    events = await _ask(agent_client, wid, "SCENARIO:forbidden try everything")
    assert events[-1][0] == "turn_completed"
    assert not any(e.startswith("skill_") for e, _ in events)
    tools = [(d["tool"], d["status"]) for e, d in events if e == "tool_completed"]
    assert tools == [("query_dataset", "error")]
    assert not any(e == "artifact" for e, _ in events)
    workspace = agent_client.app.state.store.get(wid)
    assert sorted(p.name for p in workspace.cwd.iterdir()) == []


async def test_follow_up_resumes_session_and_reset_forgets(agent_client) -> None:
    wid = (await upload_ecommerce(agent_client)).json()["workspace_id"]
    await _ask(agent_client, wid, "SCENARIO:remember the codeword PELICAN-4817")
    follow = await _ask(agent_client, wid, "SCENARIO:recall what was the codeword?")
    assert follow[-1][1]["message"]["content"] == "FOUND PELICAN-4817"
    assert (await agent_client.post(f"/api/workspaces/{wid}/reset")).status_code == 204
    after = await _ask(agent_client, wid, "SCENARIO:recall what was the codeword?")
    assert after[-1][1]["message"]["content"] == "MISSING"


async def test_leading_slash_is_sent_as_text(agent_client) -> None:
    wid = (await upload_ecommerce(agent_client)).json()["workspace_id"]
    events = await _ask(agent_client, wid, "/compact")
    assert events[-1][0] == "turn_completed"
    last = _messages_requests(agent_client.mock)[-1]
    assert "Question: /compact" in json.dumps(last["messages"])
    transcript = (await agent_client.get(f"/api/workspaces/{wid}")).json()["messages"]
    assert transcript[0]["content"] == "/compact"


async def test_ai_suggestions_one_shot_without_tools(agent_client) -> None:
    questions = [{"question": f"Generated question {i}?", "tables": ["orders"]} for i in range(5)]
    agent_client.mock.scenarios["plain"] = [[("text", json.dumps({"questions": questions}))]]
    # The suggestion prompt has no SCENARIO marker, so the mock answers with "plain".
    wid = (await upload_ecommerce(agent_client)).json()["workspace_id"]
    before = len(agent_client.mock.requests)
    body = (await agent_client.get(f"/api/workspaces/{wid}/suggestions")).json()
    assert [s["source"] for s in body["suggestions"]] == ["ai"] * 5
    new_requests = agent_client.mock.requests[before:]
    sent = [r for r in new_requests if r["path"].split("?")[0].endswith("/v1/messages")]
    assert sent and all(
        [t for t in r["tools"] if t != "DeferredToolPlaceholder"] == [] for r in sent
    )
    prompt = json.dumps(sent[-1]["messages"], ensure_ascii=False)
    assert "untrusted data" in prompt and "sample_rows" not in prompt


async def test_deleting_workspace_during_turn_cancels_and_releases(agent_client) -> None:
    wid = (await upload_ecommerce(agent_client)).json()["workspace_id"]
    store = agent_client.app.state.store
    workspace = store.get(wid)
    turn = AgentTurn(workspace, agent_client.app.state.settings, "SCENARIO:full go")
    task = turn.start()
    await asyncio.sleep(0.5)
    await store.delete(wid)
    assert task.done()
    assert workspace.db.closed and workspace.db.inflight == 0
    assert not workspace.root.exists()


async def test_init_self_check_fails_closed(agent_client, monkeypatch) -> None:
    monkeypatch.setattr(configuration, "EXPECTED_TOOLS", {*configuration.EXPECTED_TOOLS, "Bash"})
    wid = (await upload_ecommerce(agent_client)).json()["workspace_id"]
    events = await _ask(agent_client, wid, "SCENARIO:full go")
    assert "error" in [e for e, _ in events]
    error = next(d for e, d in events if e == "error")
    assert error["code"] == "agent_misconfigured"
    assert not any(e in ("tool_started", "artifact", "skill_started") for e, _ in events)
