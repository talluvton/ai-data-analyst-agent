from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from tests.support.mock_anthropic import MockState, start_mock


@pytest.fixture
def settings() -> Settings:
    return Settings(ai_suggestions=False, sweep_interval_s=3600)


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            c.app = app  # type: ignore[attr-defined]
            yield c


@pytest.fixture
def mock_api(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[MockState, str]]:
    """Local mock Messages API. Strips inherited CLAUDE* variables so the CLI is isolated."""
    for name in list(os.environ):
        if name.startswith(("CLAUDE", "ANTHROPIC")):
            monkeypatch.delenv(name, raising=False)
    server, state, url = start_mock()
    try:
        yield state, url
    finally:
        server.shutdown()


def parse_sse(body: str) -> list[tuple[str, dict]]:
    import json

    events = []
    for frame in body.split("\n\n"):
        lines = [ln for ln in frame.splitlines() if not ln.startswith(":")]
        if not lines:
            continue
        event = next(ln[7:] for ln in lines if ln.startswith("event: "))
        data = json.loads(next(ln[6:] for ln in lines if ln.startswith("data: ")))
        events.append((event, data))
    return events
