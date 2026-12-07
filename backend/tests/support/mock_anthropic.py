"""Local mock of the Anthropic Messages API for offline agent tests (no network, no paid calls).

No network access and no paid calls: the bundled Claude Code CLI is pointed here through
ANTHROPIC_BASE_URL. The server records every request (system prompt, tools, messages) and answers
with scripted responses selected by a `SCENARIO:<name>` marker in the latest user prompt.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

log = logging.getLogger(__name__)

# A scenario is a list of steps; step n answers the n-th model call after the scenario prompt.
# A step is a list of blocks: ("text", str) or ("tool", name, input). Tests register scenarios on
# the MockState and select one with a `SCENARIO:<name>` marker in the user question.
Step = list[tuple[Any, ...]]


def _texts(content: Any) -> list[str]:
    if isinstance(content, str):
        return [content]
    out = []
    for b in content or []:
        if b.get("type") == "text":
            out.append(b.get("text", ""))
    return out


def _scenario_and_step(messages: list[dict[str, Any]]) -> tuple[str, int]:
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.get("role") != "user":
            continue
        for t in _texts(m.get("content")):
            if "SCENARIO:" in t:
                name = t.split("SCENARIO:", 1)[1].split()[0].strip(".,")
                step = sum(1 for x in messages[i + 1 :] if x.get("role") == "assistant")
                return name, step
    return "plain", 0


class MockState:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.scenarios: dict[str, list[Step]] = {}
        self.lock = threading.Lock()

    def record(self, path: str, body: dict[str, Any]) -> None:
        system = body.get("system")
        system_text = (
            system
            if isinstance(system, str)
            else "\n".join(b.get("text", "") for b in (system or []) if isinstance(b, dict))
        )
        with self.lock:
            self.requests.append(
                {
                    "path": path,
                    "model": body.get("model"),
                    "system": system_text,
                    "tools": [t.get("name") for t in body.get("tools", [])],
                    "tool_defs": body.get("tools", []),
                    "messages": body.get("messages", []),
                }
            )


def _blocks_for(
    state: MockState, scenario: str, step: int, messages: list[dict[str, Any]]
) -> list[tuple[Any, ...]]:
    if scenario == "recall":
        history = json.dumps(messages)
        return [("text", "FOUND PELICAN-4817" if "PELICAN-4817" in history else "MISSING")]
    steps = state.scenarios.get(scenario, [[("text", "OK")]])
    if step < len(steps):
        return steps[step]
    return [("text", f"[mock] scenario {scenario} complete")]


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


def _message(model: str, blocks: list[tuple[Any, ...]]) -> tuple[dict[str, Any], str]:
    content = []
    for b in blocks:
        if b[0] == "text":
            content.append({"type": "text", "text": b[1]})
        else:
            content.append(
                {
                    "type": "tool_use",
                    "id": f"toolu_{uuid.uuid4().hex[:20]}",
                    "name": b[1],
                    "input": b[2],
                }
            )
    stop = "tool_use" if any(c["type"] == "tool_use" for c in content) else "end_turn"
    return {
        "id": f"msg_{uuid.uuid4().hex[:20]}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }, stop


def make_handler(state: MockState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            log.debug("mock %s", fmt % args)

        def _json(self, code: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            state.record(self.path, {})
            self._json(
                404, {"type": "error", "error": {"type": "not_found_error", "message": "mock"}}
            )

        def do_POST(self) -> None:
            length = int(self.headers.get("content-length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            path = self.path.split("?")[0]
            state.record(self.path, body)
            if path.endswith("/count_tokens"):
                return self._json(200, {"input_tokens": 10})
            if not path.endswith("/v1/messages"):
                return self._json(
                    404, {"type": "error", "error": {"type": "not_found_error", "message": "mock"}}
                )
            scenario, step = _scenario_and_step(body.get("messages", []))
            msg, stop = _message(
                body.get("model", "mock"),
                _blocks_for(state, scenario, step, body.get("messages", [])),
            )
            if not body.get("stream"):
                return self._json(200, msg)
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            start = dict(msg, content=[], stop_reason=None)
            out = [_sse("message_start", {"type": "message_start", "message": start})]
            for i, c in enumerate(msg["content"]):
                if c["type"] == "text":
                    out.append(
                        _sse(
                            "content_block_start",
                            {
                                "type": "content_block_start",
                                "index": i,
                                "content_block": {"type": "text", "text": ""},
                            },
                        )
                    )
                    out.append(
                        _sse(
                            "content_block_delta",
                            {
                                "type": "content_block_delta",
                                "index": i,
                                "delta": {"type": "text_delta", "text": c["text"]},
                            },
                        )
                    )
                else:
                    out.append(
                        _sse(
                            "content_block_start",
                            {
                                "type": "content_block_start",
                                "index": i,
                                "content_block": dict(c, input={}),
                            },
                        )
                    )
                    out.append(
                        _sse(
                            "content_block_delta",
                            {
                                "type": "content_block_delta",
                                "index": i,
                                "delta": {
                                    "type": "input_json_delta",
                                    "partial_json": json.dumps(c["input"]),
                                },
                            },
                        )
                    )
                out.append(_sse("content_block_stop", {"type": "content_block_stop", "index": i}))
            out.append(
                _sse(
                    "message_delta",
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": stop, "stop_sequence": None},
                        "usage": {"output_tokens": 5},
                    },
                )
            )
            out.append(_sse("message_stop", {"type": "message_stop"}))
            self.wfile.write(b"".join(out))
            self.wfile.flush()

    return Handler


def start_mock() -> tuple[ThreadingHTTPServer, MockState, str]:
    state = MockState()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    log.info("mock Messages API at %s", url)
    return server, state, url
