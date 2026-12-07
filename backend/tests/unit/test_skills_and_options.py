"""Skill lint and agent option invariants (no model calls)."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from app.agent.options import (
    ALLOWED_MCP,
    BLOCKED_BUILTINS,
    SKILLS,
    SKILLS_PLUGIN_DIR,
    build_agent_options,
    build_suggestion_options,
    check_init,
    make_tool_gate,
    neutralize_prompt,
)
from app.agent.prompt import SYSTEM_PROMPT
from app.config import Settings

SKILL_FILES = sorted((SKILLS_PLUGIN_DIR / "skills").glob("*/SKILL.md"))
SAMPLE_DOMAIN_TERMS = [
    "customer",
    "product",
    "shipping",
    "order_id",
    "order_items",
    "revenue",
    "e-commerce",
    "ecommerce",
]


def _frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert match, "missing frontmatter"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def test_plugin_manifest_and_three_skills() -> None:
    manifest = json.loads((SKILLS_PLUGIN_DIR / ".claude-plugin" / "plugin.json").read_text())
    assert manifest["name"] == "analyst"
    assert [p.parent.name for p in SKILL_FILES] == [
        "data-analysis",
        "data-visualization",
        "relational-analysis",
    ]
    assert sorted(f"analyst:{p.parent.name}" for p in SKILL_FILES) == sorted(SKILLS)


@pytest.mark.parametrize("path", SKILL_FILES, ids=lambda p: p.parent.name)
def test_skill_lint(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    fm = _frontmatter(text)
    assert set(fm) == {"name", "description"}, "only name and description; no allowed-tools"
    assert fm["name"] == path.parent.name
    assert 50 < len(fm["description"]) <= 1000
    assert "Use " in fm["description"], "description says when to use the skill"
    assert len(text.splitlines()) <= 150
    # Self-contained: no supporting files, scripts or links to other files.
    assert not re.search(r"\]\(|\b[\w/-]+\.(md|py|sh|txt|json)\b|scripts/|references/", text)
    lowered = text.lower()
    for term in SAMPLE_DOMAIN_TERMS:
        assert term not in lowered, f"sample-domain term {term!r} in {path.parent.name}"
    # Only the plugin directory content: one SKILL.md per skill, nothing else.
    assert [p.name for p in path.parent.iterdir()] == ["SKILL.md"]


def test_system_prompt_has_rules_but_no_methodology() -> None:
    for required in (
        "untrusted",
        "language",
        "inspect_relationships",
        "never invent",
        "key numbers",
    ):
        assert required.lower() in SYSTEM_PROMPT.lower()
    for methodology in ("fan-out", "IQR", "pre-aggregate", "pie"):
        assert methodology.lower() not in SYSTEM_PROMPT.lower()
    for skill in SKILLS:  # the prompt points to every skill, without its methodology
        assert skill.split(":")[-1] in SYSTEM_PROMPT


def test_agent_options_are_sandboxed(tmp_path: Path) -> None:
    settings = Settings(anthropic_api_key="sk-test")  # type: ignore[arg-type]
    opts = build_agent_options(
        settings,
        cwd=tmp_path,
        config_dir=tmp_path / "c",
        server={"type": "sdk", "name": "data", "instance": None},  # type: ignore[typeddict-item]
        resume=None,
        on_skill=lambda *_: None,
    )
    assert opts.tools == ["Skill"]
    assert opts.allowed_tools == ALLOWED_MCP
    assert set(BLOCKED_BUILTINS) <= set(opts.disallowed_tools)
    assert opts.setting_sources == []
    assert opts.strict_mcp_config is True
    assert opts.skills == SKILLS
    assert opts.max_turns == settings.agent_max_turns
    assert opts.env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "c")
    assert opts.env["CLAUDE_CODE_DISABLE_BUNDLED_SKILLS"] == "1"
    assert opts.env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
    assert "ANTHROPIC_BASE_URL" not in opts.env
    assert opts.cwd == str(tmp_path)
    assert opts.can_use_tool is None
    assert "PreToolUse" in (opts.hooks or {})
    suggestion = build_suggestion_options(settings, cwd=tmp_path, config_dir=tmp_path)
    assert suggestion.tools == [] and suggestion.max_turns == 1 and not suggestion.mcp_servers
    assert suggestion.setting_sources == []


def _gate(name: str, tool_input: dict) -> tuple[dict, list]:
    seen: list = []
    gate = make_tool_gate(lambda call_id, skill: seen.append((call_id, skill)))
    result = asyncio.run(gate({"tool_name": name, "tool_input": tool_input}, "tu_1", None))
    return result, seen


@pytest.mark.parametrize(
    ("name", "tool_input"),
    [
        ("Bash", {"command": "whoami"}),
        ("Read", {"file_path": "/etc/passwd"}),
        ("WebFetch", {"url": "https://example.com"}),
        ("Task", {}),
        ("Agent", {}),
        ("mcp__other__tool", {}),
        ("Skill", {"skill": "update-config"}),
        ("Skill", {"skill": "analyst:unknown"}),
        ("Skill", {}),
    ],
)
def test_tool_gate_denies_everything_else(name: str, tool_input: dict) -> None:
    result, seen = _gate(name, tool_input)
    assert result["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert seen == []


@pytest.mark.parametrize("name", ALLOWED_MCP)
def test_tool_gate_allows_data_tools(name: str) -> None:
    assert _gate(name, {})[0] == {}


def test_tool_gate_allows_listed_skill_and_reports_it() -> None:
    result, seen = _gate("Skill", {"skill": "analyst:relational-analysis"})
    assert result == {}
    assert seen == [("tu_1", "analyst:relational-analysis")]


def test_init_self_check() -> None:
    good = {
        "tools": ["Skill", *ALLOWED_MCP],
        "skills": list(reversed(SKILLS)),
        "plugins": [{"name": "analyst", "path": "x"}],
        "mcp_servers": [{"name": "data", "status": "connected"}],
    }
    assert check_init(good) == []
    assert check_init({**good, "tools": [*good["tools"], "Bash"]}) == ["tools"]
    assert check_init({**good, "skills": [*SKILLS, "design"]}) == ["skills"]
    assert check_init({**good, "plugins": [{"name": "analyst"}, {"name": "x"}]}) == ["plugins"]
    assert check_init({**good, "mcp_servers": [{"name": "data", "status": "failed"}]}) == [
        "mcp_servers"
    ]
    assert len(check_init({})) == 4


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("/compact", "Question: /compact"),
        ("  /init please", "Question:   /init please"),
        ("What is 10/2?", "What is 10/2?"),
        ("מה הסכום?", "מה הסכום?"),
    ],
)
def test_leading_slash_is_neutralized(message: str, expected: str) -> None:
    assert neutralize_prompt(message) == expected
