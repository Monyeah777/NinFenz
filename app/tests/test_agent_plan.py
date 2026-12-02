"""agent plan 检查：schema + 权限决策，不执行。"""

from __future__ import annotations

import json

import pytest

from nf_app.agent_plan import check
from nf_app.errors import AppError


def _plan(tool: str, risk: str = "R0", scopes=("draft",)) -> dict:
    return {
        "schema": "nf-agent-plan/1", "id": "ap_demo", "goal": "g", "mode": "co_pilot",
        "steps": [{"id": "s1", "tool": tool, "args": {}, "effect": "read", "risk": risk, "reversible": True}],
        "budget": {"max_steps": 10, "max_tokens": 1000, "max_seconds": 60},
        "permissions": {"profile": "co_pilot", "scopes": list(scopes)},
        "status": "planned",
    }


def test_read_step_allows() -> None:
    out = check(_plan("read_draft"))
    assert out["ok"] is True
    assert out["allow"] == ["s1"]


def test_audit_step_denied_daily() -> None:
    out = check(_plan("audit-append", "R3", ("project", "pack", "export")))
    assert out["ok"] is False
    assert out["denies"] == ["s1"]


def test_pro_requires_approval_for_audit() -> None:
    plan = _plan("audit-append", "R3", ("project", "pack", "export"))
    ask = check(plan, edition="pro")
    assert ask["asks"] == ["s1"]
    ok = check(plan, edition="pro", approved={"s1"})
    assert ok["allow"] == ["s1"]


def test_invalid_schema_fails_closed() -> None:
    plan = _plan("read_draft")
    plan["steps"] = []
    with pytest.raises(AppError) as exc:
        check(plan)
    assert exc.value.code == "NF-E-002"


def test_cli_agent_check(tmp_path) -> None:
    from conftest import run_cli

    p = tmp_path / "plan.json"
    p.write_text(json.dumps(_plan("read_draft")), encoding="utf-8")
    env = run_cli("agent", "check", "--plan", str(p), "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["allow"] == ["s1"]


def test_policy_can_tighten_allow_to_ask() -> None:
    plan = _plan("read_draft")
    policy = {"schema": "nf-policy/1", "id": "pol", "version": "1.0.0", "title": "t", "description": "d",
              "rules": [{"subject": "tool", "name": "read_draft", "decision": "ask", "risk": "R0", "scopes": ["draft"]}]}
    out = check(plan, policy=policy)
    assert out["asks"] == ["s1"]
    assert out["allow"] == []
