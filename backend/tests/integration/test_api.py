"""API endpoints through the ASGI app (no model calls: no API key configured)."""

from __future__ import annotations

from pathlib import Path

import httpx

from tests.conftest import upload_ecommerce
from tests.integration.conftest import parse_sse


async def _create(client: httpx.AsyncClient) -> dict:
    response = await upload_ecommerce(client)
    assert response.status_code == 201
    return response.json()


async def test_health(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.json() == {"status": "ok", "agent_configured": False}


async def test_upload_workspace_overview(client: httpx.AsyncClient) -> None:
    overview = await _create(client)
    assert {t["table_name"] for t in overview["tables"]} == {
        "customers",
        "orders",
        "order_items",
        "products",
    }
    assert len(overview["relationships"]) >= 3
    kinds = {f["kind"] for f in overview["findings"]}
    assert {"orphan_keys", "duplicate_rows", "leading_zeros", "missing_values"} <= kinds
    got = await client.get(f"/api/workspaces/{overview['workspace_id']}")
    assert got.status_code == 200 and got.json()["messages"] == []


async def test_upload_hebrew_windows_1255(client: httpx.AsyncClient) -> None:
    data = "מזהה;עיר;סכום\n001;תל אביב;10,5\n002;חיפה;3\n".encode("windows-1255")
    response = await client.post(
        "/api/workspaces", files=[("files", ("לקוחות.csv", data, "text/csv"))]
    )
    assert response.status_code == 201, response.text
    table = response.json()["tables"][0]
    assert table["display_name"] == "לקוחות.csv"
    assert table["encoding"] == "windows-1255" and table["delimiter"] == ";"
    assert [c["name"] for c in table["columns"]] == ["מזהה", "עיר", "סכום"]
    assert table["sample_rows"][0] == {"מזהה": "001", "עיר": "תל אביב", "סכום": "10,5"}


async def test_upload_errors_use_envelope(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/workspaces",
        files=[
            ("files", ("a.csv", b"x\n1\n", "text/csv")),
            ("files", ("b.txt", b"x", "text/plain")),
        ],
    )
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "invalid_csv"
    assert body["details"][0]["file"] == "b.txt"
    missing = await client.post("/api/workspaces")
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "invalid_request"
    too_many = [("files", (f"f{i}.csv", b"a\n1\n", "text/csv")) for i in range(6)]
    response = await client.post("/api/workspaces", files=too_many)
    assert response.status_code == 422 and response.json()["error"]["code"] == "too_many_files"


async def test_unknown_workspace_404(client: httpx.AsyncClient) -> None:
    for method, path in [("GET", ""), ("DELETE", ""), ("POST", "/reset"), ("GET", "/suggestions")]:
        response = await client.request(method, f"/api/workspaces/nope{path}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "workspace_not_found"


async def test_relationship_review_flow(client: httpx.AsyncClient) -> None:
    ws = await _create(client)
    base = f"/api/workspaces/{ws['workspace_id']}/relationships"
    rel = next(
        r
        for r in ws["relationships"]
        if r["from_table"] == "orders" and r["to_table"] == "customers"
    )

    confirmed = await client.patch(f"{base}/{rel['id']}", json={"status": "confirmed"})
    assert confirmed.json()["status"] == "confirmed"

    modified = await client.patch(f"{base}/{rel['id']}", json={"to_column": "customer_code"})
    assert modified.status_code == 422  # BIGINT vs VARCHAR: incompatible

    rejected = await client.patch(f"{base}/{rel['id']}", json={"status": "rejected"})
    assert rejected.json()["status"] == "rejected"

    duplicate = await client.post(
        base,
        json={
            "from_table": "orders",
            "from_column": "customer_id",
            "to_table": "customers",
            "to_column": "customer_id",
        },
    )
    assert duplicate.status_code == 422

    bad = await client.post(
        base,
        json={
            "from_table": "orders",
            "from_column": "nope",
            "to_table": "customers",
            "to_column": "customer_id",
        },
    )
    assert bad.status_code == 422 and "Unknown column" in bad.json()["error"]["message"]

    manual = await client.post(
        base,
        json={
            "from_table": "order_items",
            "from_column": "quantity",
            "to_table": "products",
            "to_column": "product_id",
        },
    )
    assert manual.status_code == 201
    assert manual.json()["origin"] == "manual" and manual.json()["status"] == "confirmed"
    assert (await client.patch(f"{base}/missing", json={"status": "rejected"})).status_code == 404


async def test_suggestions_heuristic_and_refreshed_after_rejection(
    client: httpx.AsyncClient,
) -> None:
    ws = await _create(client)
    wid = ws["workspace_id"]
    first = (await client.get(f"/api/workspaces/{wid}/suggestions")).json()
    assert 4 <= len(first["suggestions"]) <= 6
    assert all(s["source"] == "heuristic" for s in first["suggestions"])
    cross = next(s for s in first["suggestions"] if len(s["tables"]) == 2)
    rel = next(
        r for r in ws["relationships"] if {r["from_table"], r["to_table"]} == set(cross["tables"])
    )
    await client.patch(
        f"/api/workspaces/{wid}/relationships/{rel['id']}", json={"status": "rejected"}
    )
    after = (await client.get(f"/api/workspaces/{wid}/suggestions")).json()
    assert cross["question"] not in [s["question"] for s in after["suggestions"]]
    assert all(set(s["tables"]) != set(cross["tables"]) for s in after["suggestions"])


async def test_chat_without_api_key_streams_error_and_records_turn(
    client: httpx.AsyncClient,
) -> None:
    ws = await _create(client)
    wid = ws["workspace_id"]
    response = await client.post(
        f"/api/workspaces/{wid}/chat", json={"message": "How many orders?"}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    assert [e for e, _ in events] == ["turn_started", "error", "turn_completed"]
    assert "API key" in events[1][1]["message"]
    transcript = (await client.get(f"/api/workspaces/{wid}")).json()["messages"]
    assert [m["role"] for m in transcript] == ["user", "assistant"]
    assert transcript[1]["error"]

    invalid = await client.post(f"/api/workspaces/{wid}/chat", json={"message": ""})
    assert invalid.status_code == 422


async def test_reset_keeps_data_and_relationships(client: httpx.AsyncClient) -> None:
    ws = await _create(client)
    wid = ws["workspace_id"]
    store = client.app.state.store  # type: ignore[attr-defined]
    workspace = store.get(wid)
    await client.post(f"/api/workspaces/{wid}/chat", json={"message": "hi"})
    workspace.session_id = "previous-session"
    (workspace.config_dir / "projects").mkdir()
    rel_id = ws["relationships"][0]["id"]
    await client.patch(f"/api/workspaces/{wid}/relationships/{rel_id}", json={"status": "rejected"})

    assert (await client.post(f"/api/workspaces/{wid}/reset")).status_code == 204
    state = (await client.get(f"/api/workspaces/{wid}")).json()
    assert state["messages"] == []
    assert workspace.session_id is None
    assert not (workspace.config_dir / "projects").exists()
    assert len(state["overview"]["tables"]) == 4
    assert (
        next(r for r in state["overview"]["relationships"] if r["id"] == rel_id)["status"]
        == "rejected"
    )
    assert not workspace.db.closed


async def test_delete_releases_resources(client: httpx.AsyncClient) -> None:
    ws = await _create(client)
    store = client.app.state.store  # type: ignore[attr-defined]
    workspace = store.get(ws["workspace_id"])
    root: Path = workspace.root
    assert root.exists()
    assert (await client.delete(f"/api/workspaces/{ws['workspace_id']}")).status_code == 204
    assert workspace.db.closed and not root.exists()
    assert (await client.get(f"/api/workspaces/{ws['workspace_id']}")).status_code == 404


async def test_idle_expiry_and_workspace_limit(client: httpx.AsyncClient) -> None:
    store = client.app.state.store  # type: ignore[attr-defined]
    store.settings = store.settings.model_copy(update={"max_workspaces": 1, "workspace_ttl_min": 0})
    ws = await _create(client)
    limited = await upload_ecommerce(client)
    assert limited.status_code == 503 and limited.json()["error"]["code"] == "workspace_limit"
    workspace = store.get(ws["workspace_id"])
    workspace.last_used -= 1
    assert await store.sweep() == 1
    assert workspace.db.closed and not workspace.root.exists()
    assert (await upload_ecommerce(client)).status_code == 201


async def test_shutdown_releases_all(settings) -> None:
    from app.main import create_app

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            ids = [(await _create(c))["workspace_id"] for _ in range(2)]
            workspaces = [app.state.store.get(i) for i in ids]
    assert all(w.db.closed and not w.root.exists() for w in workspaces)


async def test_close_cancels_tracked_background_work(client: httpx.AsyncClient) -> None:
    import asyncio

    ws = await _create(client)
    store = client.app.state.store  # type: ignore[attr-defined]
    workspace = store.get(ws["workspace_id"])
    started = asyncio.Event()

    async def slow() -> None:
        started.set()
        await asyncio.sleep(60)

    pending = asyncio.create_task(workspace.track(slow()))
    await started.wait()
    await store.delete(ws["workspace_id"])
    assert not workspace.tasks and workspace.db.closed and not workspace.root.exists()
    pending.cancel()
