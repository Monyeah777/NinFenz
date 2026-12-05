"""策略内核双侧对拍：同一份 cases 也由 Android `AgentPolicyCasesTest` 跑。

任何一侧改判定规则而另一侧没改，这里先红。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nf_app.agent_policy import evaluate

ROOT = Path(__file__).resolve().parents[2]
CASES = json.loads((ROOT / "app" / "fixtures" / "agent" / "policy_cases.json").read_text(encoding="utf-8"))["cases"]


def test_cases_are_well_formed() -> None:
    assert len(CASES) >= 30
    for case in CASES:
        assert case["expected"] in {"allow", "ask", "deny"}, case
        assert case["profile"] in {"suggest", "co_pilot", "autopilot", "custom"}, case


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_decision_matches_shared_fixture(case: dict) -> None:
    got = evaluate(
        case["tool"],
        "daily",
        tuple(case["scopes"]),
        approved=False,
        profile=case["profile"],
        approval=case.get("approval"),
    )
    assert got == case["expected"], f"{case['name']}: expected {case['expected']}, got {got}"
