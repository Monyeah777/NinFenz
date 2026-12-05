"""agent 执行器：allow 执行、ask 停等、deny 拒绝。"""

from __future__ import annotations

import json

import pytest

from nf_app.agent_exec import run


def _plan(tool: str, args: dict, risk: str = "R1", scopes=("draft",)) -> dict:
    return {
        "schema": "nf-agent-plan/1", "id": "ap_exec", "goal": "g", "mode": "co_pilot",
        "steps": [{"id": "s1", "tool": tool, "args": args, "effect": "write", "risk": risk, "reversible": True}],
        "budget": {"max_steps": 10, "max_tokens": 1000, "max_seconds": 60},
        "permissions": {"profile": "co_pilot", "scopes": list(scopes)},
        "status": "planned",
    }


def test_executes_draft_create() -> None:
    out = run(_plan("create_draft", {"title": "演示", "text": "正文"}))
    assert out["ok"] is True
    assert out["steps"][0]["status"] == "done"
    assert out["steps"][0]["results"][0]["schema"] == "nf-draft/1"


def test_ask_stops_without_approval() -> None:
    plan = _plan("assemble", {}, risk="R2", scopes=("draft", "export"))
    out = run(plan)
    assert out["ok"] is False
    assert out["stopped"] == "awaiting_approval"


def test_denied_audit_daily() -> None:
    plan = _plan("audit-append", {}, risk="R3", scopes=("project", "pack", "export"))
    out = run(plan)
    assert out["stopped"] == "denied"


def test_cli_agent_run(tmp_path) -> None:
    from conftest import run_cli

    p = tmp_path / "plan.json"
    p.write_text(json.dumps(_plan("create_draft", {"title": "t", "text": "x"})), encoding="utf-8")
    env = run_cli("agent", "run", "--plan", str(p), "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["steps"][0]["status"] == "done"


def test_trace_is_valid_nf_agent_trace_v2() -> None:
    from nf_app.schemas import validate

    out = run(_plan("create_draft", {"title": "t", "text": "x"}))
    trace = out["trace"]
    assert trace["schema"] == "nf-agent-trace/2"
    assert validate("nf-agent-trace", trace) == []
    types = [e["type"] for e in trace["events"]]
    assert types[0] == "plan_created"
    assert "tool_result" in types


def test_budget_stops_before_second_step() -> None:
    plan = _plan("create_draft", {"title": "t", "text": "x"})
    plan["steps"].append({"id": "s2", "tool": "create_draft", "args": {"title": "t2", "text": "y"},
                          "effect": "write", "risk": "R1", "reversible": True})
    out = run(plan, max_steps=1)
    assert out["stopped"] == "budget_exceeded"
    assert out["ok"] is False
    assert [s["status"] for s in out["steps"]] == ["done"]


def test_stop_after_pauses_and_resume_skips_done_steps() -> None:
    plan = _plan("create_draft", {"title": "t", "text": "x"})
    plan["steps"].append({"id": "s2", "tool": "create_draft", "args": {"title": "t2", "text": "y"},
                          "effect": "write", "risk": "R1", "reversible": True})
    paused = run(plan, stop_after=1)
    assert paused["stopped"] == "paused"
    resumed = run(plan, resume_from=1)
    assert resumed["ok"] is True
    assert resumed["steps"][0]["status"] == "skipped"
    assert resumed["steps"][1]["status"] == "done"


def test_artifacts_include_created_draft() -> None:
    out = run(_plan("create_draft", {"title": "t", "text": "x"}))
    assert any(a.startswith("draft:") for a in out["artifacts"])
