"""Chat route: starts one agent turn and streams its real events as Server-Sent Events."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.agent.session import Turn
from app.api.deps import get_app_settings, get_store
from app.config import Settings
from app.errors import TurnInProgressError
from app.models.chat import ChatRequest
from app.workspaces import WorkspaceStore

router = APIRouter(prefix="/api/workspaces", tags=["chat"])


def _frame(event: str, data: object) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


async def _stream(turn: Turn) -> AsyncIterator[bytes]:
    try:
        async for item in turn.events():
            if item is None:
                yield b": ping\n\n"
            else:
                yield _frame(item.event, item.data)
    finally:
        # Client disconnected or stream finished: never leave the turn running unobserved.
        task = turn.ws.turn_task
        if task is not None and not task.done():
            task.cancel()


@router.post("/{workspace_id}/chat")
async def chat(
    workspace_id: str,
    body: ChatRequest,
    store: Annotated[WorkspaceStore, Depends(get_store)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> StreamingResponse:
    ws = store.get(workspace_id)
    if ws.busy:
        raise TurnInProgressError("The agent is still answering the previous question.")
    turn = Turn(ws, settings, body.message)
    turn.start()
    return StreamingResponse(
        _stream(turn),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
