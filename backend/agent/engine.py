"""Agent engine: runs one user question through the Claude Agent SDK and streams real events.

Entry point: ``AgentTurn(ws, settings, question).start()``, called by ``api/chat.py``.

One turn, step by step:
1. ``start()`` runs ``_run()`` as the workspace's background task.
2. ``_run()`` records the user message, calls ``_ask_claude()``, turns failures into an ``error``
   event and finally stores the assistant message in the transcript (``turn_completed``).
3. ``_ask_claude()`` registers the four MCP tools (``create_data_server``), builds the sandboxed SDK
   options (``build_agent_options``, which resumes ``ws.session_id``), opens a ``ClaudeSDKClient``,
   submits the question and maps every SDK message to an app event. The CLI loads the Agent Skills
   plugin itself; skill use is reported by the ``PreToolUse`` gate (``_on_skill``) and the skill's
   tool result. Data analysis runs inside the MCP tool handlers (``agent/tools.py``).
4. The final ``ResultMessage`` carries the SDK session id. It is stored on the workspace, so the
   next question resumes the same native SDK session (the SDK keeps the conversation history).

State: the workspace owns the data and the session id across questions; an ``AgentTurn`` lives for
one question. Nothing is simulated: every event comes from an SDK message, hook or tool execution.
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
    UserMessage,
)
from pydantic import TypeAdapter

from agent.configuration import build_agent_options, check_init, neutralize_prompt
from agent.tools import create_data_server
from config import Settings
from errors import AgentError, AgentMisconfiguredError, AppError
from models.chat import ActivityItem, Artifact, Message
from models.chat import StreamEvent as AppEvent
from workspace import Workspace

log = logging.getLogger(__name__)

_ARTIFACT = TypeAdapter(Artifact)
_END = object()  # queued after the last event of a turn
HEARTBEAT_S = 15

NO_KEY_MESSAGE = (
    "The Anthropic API key is not configured. Set ANTHROPIC_API_KEY in the backend environment "
    "and restart the server."
)


class AgentTurn:
    """One question → one streamed answer, stored in the workspace transcript."""

    def __init__(self, ws: Workspace, settings: Settings, question: str) -> None:
        self.ws = ws
        self.settings = settings
        self.question = question
        self.message = Message(
            id=uuid.uuid4().hex[:12], role="assistant", content="", created_at=datetime.now(UTC)
        )
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._texts: list[str] = []
        self._skill_calls: dict[str, str] = {}  # Skill tool_use_id → skill name

    # ------------------------------------------------------------------ public API

    def start(self) -> asyncio.Task[None]:
        """Run the turn in the background; the workspace tracks it (busy flag, cancellation)."""
        task = asyncio.create_task(self._run())
        self.ws.turn_task = task
        return task

    async def events(self) -> AsyncIterator[AppEvent | None]:
        """Yield the turn's events as they happen; ``None`` is a heartbeat when idle."""
        while True:
            try:
                item = await asyncio.wait_for(self._queue.get(), timeout=HEARTBEAT_S)
            except TimeoutError:
                yield None
                continue
            if item is _END:
                return
            yield item

    def emit(self, event: str, data: dict[str, Any]) -> None:
        """Record an event in the assistant message and queue it for the stream.

        Also the callback the MCP tools use for their tool and artifact events.
        """
        self._record(event, data)
        self._queue.put_nowait(AppEvent(event=event, data=data))  # type: ignore[arg-type]

    # ------------------------------------------------------------------ turn lifecycle

    async def _run(self) -> None:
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
            await self._ask_claude()
        except asyncio.CancelledError:
            cancelled = True
            self.message.error = "cancelled"
            raise
        except AppError as exc:
            self._fail(exc.code, exc.message)
        except CLINotFoundError:
            log.error("Claude Code CLI not found")
            self._fail(
                "agent_error", "The Claude Code CLI bundled with the SDK could not be started."
            )
        except Exception as exc:
            log.exception("Agent turn failed (%s)", type(exc).__name__)
            self._fail("agent_error", "The agent failed unexpectedly. Try again.")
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
            self._queue.put_nowait(_END)

    def _fail(self, code: str, message: str) -> None:
        self.message.error = message
        self.emit("error", {"code": code, "message": message})

    # ------------------------------------------------------------------ Claude Agent SDK

    async def _ask_claude(self) -> None:
        """Run the question through the SDK, resuming the workspace's session."""
        if self.settings.anthropic_api_key is None:
            raise AgentError(NO_KEY_MESSAGE)
        options = build_agent_options(
            self.settings,
            cwd=self.ws.cwd,
            config_dir=self.ws.config_dir,
            server=create_data_server(self.ws, self.settings, self.emit),
            resume=self.ws.session_id,
            on_skill=self._on_skill,
        )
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
                    self._on_stream_event(msg)
                elif isinstance(msg, AssistantMessage):
                    self._texts.extend(b.text for b in msg.content if isinstance(b, TextBlock))
                elif isinstance(msg, UserMessage) and isinstance(msg.content, list):
                    for block in msg.content:
                        if isinstance(block, ToolResultBlock):
                            self._on_tool_result(block)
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

    def _on_stream_event(self, msg: StreamEvent) -> None:
        """Forward answer text as it is generated (top-level text blocks only)."""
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

    def _on_skill(self, tool_use_id: str | None, skill: str) -> None:
        """Called by the PreToolUse gate when the model loads an allowed skill."""
        call_id = tool_use_id or uuid.uuid4().hex[:12]
        self._skill_calls[call_id] = skill
        self.emit("skill_started", {"call_id": call_id, "name": _skill_label(skill)})

    def _on_tool_result(self, block: ToolResultBlock) -> None:
        """A Skill tool result completes its skill_started event (MCP tools report themselves)."""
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

    # ------------------------------------------------------------------ transcript

    def _record(self, event: str, data: dict[str, Any]) -> None:
        """Keep the stored message in step with the stream (activity items and artifacts)."""
        activity = self.message.activity
        if event == "tool_started":
            activity.append(
                ActivityItem(
                    id=data["call_id"],
                    kind="tool",
                    name=data["tool"],
                    status="running",
                    summary=data.get("summary"),
                )
            )
        elif event == "skill_started":
            activity.append(
                ActivityItem(id=data["call_id"], kind="skill", name=data["name"], status="running")
            )
        elif event in ("tool_completed", "skill_completed"):
            item = next((a for a in activity if a.id == data["call_id"]), None)
            if item is not None:
                item.status = data["status"]
                item.summary = data.get("summary") or item.summary
                item.duration_ms = data.get("duration_ms")
        elif event == "artifact":
            self.message.artifacts.append(_ARTIFACT.validate_python(data))


def _skill_label(skill: str) -> str:
    """Shown without the plugin prefix: ``analyst:data-analysis`` → ``data-analysis``."""
    return skill.split(":", 1)[-1]


def _result_error(msg: ResultMessage) -> str:
    """A short, actionable message for a failed SDK result."""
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
