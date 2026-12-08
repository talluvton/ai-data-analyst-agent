"""The only place Claude Agent SDK options are built (used by ``agent/engine.py``).

``build_agent_options`` registers the in-process MCP server (``mcp_servers={"data": ...}``), enables
only the ``Skill`` tool plus the four data tools, loads the Agent Skills from the local plugin
(``skills_plugin/``), resumes the SDK session (``resume``) and installs the ``PreToolUse`` gate.
``check_init`` verifies the CLI's init message against exactly that configuration (fails closed).

Pinned to claude-agent-sdk==0.2.190 (bundled CLI 2.1.337). The sandbox is verified end to end by
the offline CLI integration tests (`uv run pytest -m cli`); re-run them after any SDK upgrade.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher
from claude_agent_sdk.types import HookContext, McpSdkServerConfig

from agent.prompts import SYSTEM_PROMPT
from config import Settings

log = logging.getLogger(__name__)

SKILLS_PLUGIN_DIR = Path(__file__).resolve().parent / "skills_plugin"
PLUGIN_NAME = "analyst"
ALLOWED_MCP = [
    "mcp__data__inspect_dataset",
    "mcp__data__inspect_relationships",
    "mcp__data__query_dataset",
    "mcp__data__create_chart",
]
SKILLS = [
    f"{PLUGIN_NAME}:data-analysis",
    f"{PLUGIN_NAME}:relational-analysis",
    f"{PLUGIN_NAME}:data-visualization",
]
BLOCKED_BUILTINS = [
    "Bash",
    "PowerShell",
    "Read",
    "Write",
    "Edit",
    "MultiEdit",
    "Glob",
    "Grep",
    "WebFetch",
    "WebSearch",
    "Task",
    "Agent",
    "NotebookEdit",
    "TodoWrite",
    "BashOutput",
    "KillShell",
    "LS",
]
# Built-in plugins and core skills of the pinned CLI, all disabled.
HARDENED_SETTINGS = {
    "enabledPlugins": {
        f"{p}@builtin": False
        for p in (
            "cc-plugin-agents-md",
            "cc-plugin-telemetry",
            "cc-plugin-privacy",
            "cc-plugin-plugin-authoring",
            "cc-plugin-verbs",
        )
    },
    "skillOverrides": {"design": "off", "doctor": "off"},
}
EXPECTED_TOOLS = {"Skill", *ALLOWED_MCP}


def _env(settings: Settings, config_dir: Path) -> dict[str, str]:
    key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else ""
    env = {
        "ANTHROPIC_API_KEY": key,
        "CLAUDE_CONFIG_DIR": str(config_dir),
        "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    if settings.anthropic_base_url:
        env["ANTHROPIC_BASE_URL"] = settings.anthropic_base_url
    return env


def _stderr(line: str) -> None:
    # CLI diagnostics can echo request content, so only their size is logged.
    log.debug("claude cli stderr line (%d chars)", len(line))


OnSkill = Callable[[str | None, str], None]


def make_tool_gate(on_skill: OnSkill) -> Any:
    """PreToolUse hook: deterministic allow-list for tools and skills (fails closed)."""

    async def tool_gate(
        input_data: Any, tool_use_id: str | None, context: HookContext
    ) -> dict[str, Any]:
        name = str(input_data.get("tool_name", ""))
        tool_input = input_data.get("tool_input") or {}
        reason = None
        if name not in EXPECTED_TOOLS:
            reason = f"Tool '{name}' is not available in this application."
        elif name == "Skill":
            skill = str(tool_input.get("skill", ""))
            if skill not in SKILLS:
                reason = f"Skill '{skill}' is not available in this application."
            else:
                on_skill(tool_use_id, skill)
        if reason:
            log.warning("Denied tool call: %s", name)
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        return {}

    return tool_gate


def build_agent_options(
    settings: Settings,
    *,
    cwd: Path,
    config_dir: Path,
    server: McpSdkServerConfig,
    resume: str | None,
    on_skill: OnSkill,
) -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        model=settings.model,
        system_prompt=SYSTEM_PROMPT,
        mcp_servers={"data": server},
        strict_mcp_config=True,
        tools=["Skill"],
        allowed_tools=list(ALLOWED_MCP),
        disallowed_tools=list(BLOCKED_BUILTINS),
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[make_tool_gate(on_skill)])]},
        setting_sources=[],
        plugins=[{"type": "local", "path": str(SKILLS_PLUGIN_DIR)}],
        skills=list(SKILLS),
        settings=json.dumps(HARDENED_SETTINGS),
        cwd=str(cwd),
        env=_env(settings, config_dir),
        include_partial_messages=True,
        max_turns=settings.agent_max_turns,
        resume=resume,
        stderr=_stderr,
    )


def build_suggestion_options(
    settings: Settings, *, cwd: Path, config_dir: Path
) -> ClaudeAgentOptions:
    """One-shot, tool-less call: no tools, no MCP servers, no skills, one turn."""
    return ClaudeAgentOptions(
        model=settings.model,
        system_prompt="You write concise analytical questions. Reply with JSON only.",
        tools=[],
        allowed_tools=[],
        disallowed_tools=[*BLOCKED_BUILTINS, "Skill"],
        strict_mcp_config=True,
        setting_sources=[],
        settings=json.dumps(HARDENED_SETTINGS),
        cwd=str(cwd),
        env=_env(settings, config_dir),
        max_turns=1,
        stderr=_stderr,
    )


def check_init(data: dict[str, Any]) -> list[str]:
    """Fail-closed self-check of the CLI's init message. Returns problems (empty when OK)."""
    problems = []
    tools = set(data.get("tools") or [])
    if tools != EXPECTED_TOOLS:
        problems.append("tools")
    if sorted(data.get("skills") or []) != sorted(SKILLS):
        problems.append("skills")
    plugins = [p.get("name") for p in data.get("plugins") or [] if isinstance(p, dict)]
    if plugins != [PLUGIN_NAME]:
        problems.append("plugins")
    servers = [(s.get("name"), s.get("status")) for s in data.get("mcp_servers") or []]
    if servers != [("data", "connected")]:
        problems.append("mcp_servers")
    return problems


def neutralize_prompt(message: str) -> str:
    """User text starting with '/' would be run as a CLI command; send it as plain text."""
    return f"Question: {message}" if message.lstrip().startswith("/") else message
