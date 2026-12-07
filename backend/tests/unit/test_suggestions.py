from __future__ import annotations

import pytest

from app.agent.suggestions import (
    generate_suggestions,
    heuristic_suggestions,
    overview_for_prompt,
    parse_ai_suggestions,
    refresh_suggestions,
)
from app.data.profiling import profile_findings, profile_table
from app.data.relationships import detect_relationships
from app.models.chat import Suggestion
from tests.conftest import ecommerce_files


@pytest.fixture
def sample(load_db):
    db, parsed = load_db(ecommerce_files())
    schema = db.table_columns()
    profiles = [profile_table(db, p, schema[p.table_name], p.findings) for p in parsed]
    findings = [f for p in parsed for f in p.findings] + profile_findings(profiles)
    return profiles, detect_relationships(db, profiles, schema), findings


def test_heuristics_include_cross_table_question(sample) -> None:
    profiles, rels, findings = sample
    items = heuristic_suggestions(profiles, rels, findings)
    assert 4 <= len(items) <= 6
    assert any(len(s.tables) == 2 for s in items)
    assert all(s.source == "heuristic" for s in items)


def test_refresh_drops_questions_using_rejected_relationship(sample) -> None:
    profiles, rels, findings = sample
    current = heuristic_suggestions(profiles, rels, findings)
    target = next(s for s in current if len(s.tables) == 2)
    pair = (target.tables[0], target.tables[1])
    rejected = [
        r.model_copy(update={"status": "rejected"})
        if {r.from_table, r.to_table} == set(pair)
        else r
        for r in rels
    ]
    refreshed = refresh_suggestions(current, profiles, rejected, findings, [pair])
    assert all(set(s.tables) != set(pair) for s in refreshed)
    assert 4 <= len(refreshed) <= 6
    # Deterministic: same inputs, same output.
    assert refreshed == refresh_suggestions(current, profiles, rejected, findings, [pair])


def test_overview_for_prompt_contains_no_cell_values(sample) -> None:
    profiles, rels, _ = sample
    text = overview_for_prompt(profiles, rels)
    sample_value = str(next(iter(profiles[0].sample_rows[0].values())))
    assert '"rows"' in text and "sample_rows" not in text
    assert f'"{sample_value}"' not in text


def test_parse_ai_suggestions_validates_and_filters_tables() -> None:
    text = 'Sure! {"questions": [{"question": "Q1?", "tables": ["a", "evil"]}, {"question": ""}]}'
    assert parse_ai_suggestions(text, {"a"}) == [
        Suggestion(question="Q1?", tables=["a"], source="ai")
    ]
    assert parse_ai_suggestions("not json", {"a"}) == []
    assert parse_ai_suggestions('{"questions": "x"}', {"a"}) == []


async def test_ai_failure_falls_back_to_heuristics(sample) -> None:
    profiles, rels, findings = sample

    async def failing(_: str) -> str:
        raise RuntimeError("boom")

    items = await generate_suggestions(profiles, rels, findings, failing)
    assert items == heuristic_suggestions(profiles, rels, findings)


async def test_ai_suggestions_used_when_valid(sample) -> None:
    profiles, rels, findings = sample
    questions = [{"question": f"AI question {i}?", "tables": ["orders"]} for i in range(5)]

    async def fake(prompt: str) -> str:
        assert "untrusted data" in prompt and "<data>" in prompt
        import json

        return json.dumps({"questions": questions})

    items = await generate_suggestions(profiles, rels, findings, fake)
    assert [s.source for s in items] == ["ai"] * 5
