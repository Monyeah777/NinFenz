"""规划器：同一份 planner_cases 也由 Android `AgentPlannerTest` 跑；计划必须过 schema。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nf_app.agent_planner import plan, tools_for
from nf_app.schemas import validate

ROOT = Path(__file__).resolve().parents[2]
CASES = json.loads((ROOT / "app" / "fixtures" / "agent" / "planner_cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_planner_matches_shared_fixture(case: dict) -> None:
    out = plan(case["goal"], case["context"])
    assert out["kind"] == case["expected_kind"]
    assert out["tools"] == case["expected_tools"]


def test_generated_plan_passes_schema_and_policy() -> None:
    from nf_app.agent_plan import check

    out = plan("把这份草稿导出成 docx", {"draft_id": "d1"})
    payload = out["plan"]
    assert validate("nf-agent-plan", payload) == []
    checked = check(payload)
    assert checked["ok"] is True
    assert checked["denies"] == []
    assert [s["tool"] for s in payload["steps"]] == ["read_draft", "export"]


def test_planner_is_deterministic() -> None:
    a = plan("改短一点", {"draft_id": "d1"})
    b = plan("改短一点", {"draft_id": "d1"})
    assert a == b


def test_clarify_asks_exactly_one_question() -> None:
    out = plan("随便做点什么")
    assert out["kind"] == "clarify"
    assert out["question"].count("？") == 1


def test_tools_for_has_no_destructive_defaults() -> None:
    for case in CASES:
        tools = tools_for(case["goal"]) or []
        assert "delete_draft" not in tools
