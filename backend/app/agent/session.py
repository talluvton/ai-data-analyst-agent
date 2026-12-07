"""Agent turns: one ClaudeSDKClient per turn (resumed session), streamed as real events.

Every event comes from an actual SDK message, hook call or tool execution. Nothing is simulated.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    CLINotFoundError,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
    query,
)
from pydantic import TypeAdapter

from app.agent.options import (
    build_agent_options,
    build_suggestion_options,
    check_init,
    neutralize_prompt,
)
from app.agent.tools import create_data_server
from app.config import Settings
from app.errors import AgentError, AgentMisconfiguredError, AppError
from app.models.chat import ActivityItem, Artifact, Message
from app.models.chat import StreamEvent as AppEvent
from app.workspaces import Workspace

log = logging.getLogger(__name__)

_ARTIFACT = TypeAdapter(Artifact)
_DONE = object()
SUGGESTION_TIMEOUT_S = 60

NO_KEY_MESSAGE = (
    "The Anthropic API key is not configured. Set ANTHROPIC_API_KEY in the backend environment "
    "and restart the server."
)


def _result_error(msg: ResultMessage) -> str:
    if msg.subtype == "error_max_turns" or msg.terminal_reason == "max_turns":
        return (
            "The analysis needed more steps than allowed. Try a more specific question or split "
            "it into smaller ones."
        )
    status = msg.api_error_status
    if status in (401, 403):
        return "The Anthropic API rejected the API key. Check ANTHROPIC_API_KEY."
    if status == 429:
        return "The Anthropic API rate limit was reached. Wait a moment and try again."
    if status in (500, 502, 503, 529):
        return "The Anthropic API is temporarily unavailable. Try again shortly."
    return "The agent could not complete this answer. Try again or rephrase the question."


def _skill_label(skill: str) -> str:
    return skill.split(":", 1)[-1]


class Turn:
    """One question → one streamed answer, stored in the workspace transcript."""

    def __init__(self, ws: Workspace, settings: Settings, question: str) -> None:
        self.ws = ws
        self.settings = settings
        self.question = question
        self.queue: asyncio.Queue[Any] = asyncio.Queue()
        self.message = Message(
            id=uuid.uuid4().hex[:12],
            role="assistant",
            content="",
            created_at=datetime.now(UTC),
        )
        self._texts: list[str] = []
        self._skill_calls: dict[str, str] = {}

    # ------------------------------------------------------------------ events

    def emit(self, event: str, data: dict[str, Any]) -> None:
        self._record(event, data)
        self.queue.put_nowait(AppEvent(event=event, data=data))  # type: ignore[arg-type]

    def _activity(self, item_id: str) -> ActivityItem | None:
        return next((a for a in self.message.activity if a.id == item_id), None)

    def _record(self, event: str, data: dict[str, Any]) -> None:
        if event == "tool_started":
            self.message.activity.append(
                ActivityItem(
                    id=data["call_id"],
                    kind="tool",
                    name=data["tool"],
                    status="running",
                    summary=data.get("summary"),
                )
            )
        elif event == "skill_started":
            self.message.activity.append(
                ActivityItem(id=data["call_id"], kind="skill", name=data["name"], status="running")
            )
        elif event in ("tool_completed", "skill_completed"):
            item = self._activity(data["call_id"])
            if item is not None:
                item.status = data["status"]
                item.summary = data.get("summary") or item.summary
                item.duration_ms = data.get("duration_ms")
        elif event == "artifact":
            self.message.artifacts.append(_ARTIFACT.validate_python(data))

    def _on_skill(self, tool_use_id: str | None, skill: str) -> None:
        call_id = tool_use_id or uuid.uuid4().hex[:12]
        self._skill_calls[call_id] = skill
        self.emit("skill_started", {"call_id": call_id, "name": _skill_label(skill)})

    # ------------------------------------------------------------------ driver

    def start(self) -> asyncio.Task[None]:
        task = asyncio.create_task(self._drive())
        self.ws.turn_task = task
        return task

    async def events(self) -> AsyncIterator[AppEvent | None]:
        """Yield events; yields None as a heartbeat when idle for 15 seconds."""
        while True:
            try:
                item = await asyncio.wait_for(self.queue.get(), timeout=15)
            except TimeoutError:
                yield None
                continue
            if item is _DONE:
                return
            yield item

    async def _drive(self) -> None:
        user = Message(
            id=uuid.uuid4().hex[:12],
            role="user",
            content=self.question,
            created_at=datetime.now(UTC),
        )
        self.ws.transcript.append(user)
        self.emit("turn_started", {"message_id": self.message.id, "user_message_id": user.id})
        started = time.monotonic()
        cancelled = False
        try:
            await self._converse()
        except asyncio.CancelledError:
            cancelled = True
            self.message.error = "cancelled"
            raise
        except AppError as exc:
            self.message.error = exc.message
            self.emit("error", {"code": exc.code, "message": exc.message})
        except CLINotFoundError:
            log.error("Claude Code CLI not found")
            self.message.error = "The Claude Code CLI bundled with the SDK could not be started."
            self.emit("error", {"code": "agent_error", "message": self.message.error})
        except Exception as exc:
            log.exception("Agent turn failed (%s)", type(exc).__name__)
            self.message.error = "The agent failed unexpectedly. Try again."
            self.emit("error", {"code": "agent_error", "message": self.message.error})
        finally:
            self.message.content = "\n\n".join(t for t in self._texts if t.strip())
            for item in self.message.activity:
                if item.status == "running":
                    item.status = "error" if item.kind == "tool" else "failed"
            self.ws.transcript.append(self.message)
            log.info(
                "Turn finished ws=%s tools=%d artifacts=%d error=%s duration_ms=%d",
                self.ws.id,
                sum(a.kind == "tool" for a in self.message.activity),
                len(self.message.artifacts),
                self.message.error is not None,
                int((time.monotonic() - started) * 1000),
            )
            if not cancelled:
                self.emit("turn_completed", {"message": self.message.model_dump(mode="json")})
            self.queue.put_nowait(_DONE)

    async def _converse(self) -> None:
        if self.settings.anthropic_api_key is None:
            raise AgentError(NO_KEY_MESSAGE)
        server = create_data_server(self.ws, self.settings, self.emit)
        options = build_agent_options(
            self.settings,
            cwd=self.ws.cwd,
            config_dir=self.ws.config_dir,
            server=server,
            resume=self.ws.session_id,
            on_skill=self._on_skill,
        )
        tool_names: dict[str, str] = {}
        async with ClaudeSDKClient(options=options) as client:
            await client.query(neutralize_prompt(self.question))
            async for msg in client.receive_response():
                if isinstance(msg, SystemMessage) and msg.subtype == "init":
                    problems = check_init(msg.data)
                    if problems:
                        log.error("Agent init self-check failed: %s", ",".join(problems))
                        raise AgentMisconfiguredError(
                            "The agent is misconfigured and was stopped for safety."
                        )
                elif isinstance(msg, StreamEvent):
                    self._stream_event(msg)
                elif isinstance(msg, AssistantMessage):
                    for block in msg.content:
                        if isinstance(block, TextBlock):
                            self._texts.append(block.text)
                        elif isinstance(block, ToolUseBlock):
                            tool_names[block.id] = block.name
                elif isinstance(msg, UserMessage) and isinstance(msg.content, list):
                    for block in msg.content:
                        if isinstance(block, ToolResultBlock):
                            self._tool_result(block)
                elif isinstance(msg, ResultMessage):
                    if msg.session_id:
                        self.ws.session_id = msg.session_id
                    if msg.is_error:
                        log.warning(
                            "Agent result error subtype=%s status=%s",
                            msg.subtype,
                            msg.api_error_status,
                        )
                        raise AgentError(_result_error(msg))

    def _stream_event(self, msg: StreamEvent) -> None:
        if msg.parent_tool_use_id is not None:
            return
        event = msg.event
        kind = event.get("type")
        if kind == "content_block_start":
            block = event.get("content_block") or {}
            if block.get("type") == "text" and any(t.strip() for t in self._texts):
                self.emit("text_delta", {"text": "\n\n"})
        elif kind == "content_block_delta":
            delta = event.get("delta") or {}
            if delta.get("type") == "text_delta" and delta.get("text"):
                self.emit("text_delta", {"text": delta["text"]})

    def _tool_result(self, block: ToolResultBlock) -> None:
        skill = self._skill_calls.pop(block.tool_use_id, None)
        if skill is None:
            return
        failed = bool(block.is_error)
        self.emit(
            "skill_completed",
            {
                "call_id": block.tool_use_id,
                "name": _skill_label(skill),
                "status": "failed" if failed else "loaded",
                "summary": "Skill could not be loaded" if failed else "Methodology loaded",
            },
        )


async def ai_complete(ws: Workspace, settings: Settings, prompt: str) -> str:
    """One tool-less model call (used for suggested questions)."""
    if settings.anthropic_api_key is None:
        raise AgentError(NO_KEY_MESSAGE)
    options = build_suggestion_options(settings, cwd=ws.cwd, config_dir=ws.config_dir)
    texts: list[str] = []

    async def collect() -> None:
        async for msg in query(prompt=neutralize_prompt(prompt), options=options):
            if isinstance(msg, AssistantMessage):
                texts.extend(b.text for b in msg.content if isinstance(b, TextBlock))
            elif isinstance(msg, ResultMessage) and msg.is_error:
                raise AgentError(_result_error(msg))

    await asyncio.wait_for(collect(), timeout=SUGGESTION_TIMEOUT_S)
    return "\n".join(texts)
