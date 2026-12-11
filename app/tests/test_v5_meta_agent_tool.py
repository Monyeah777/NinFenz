"""v5 6.6/§9 第三段：自定义工具进入 Agent 计划检查/执行。"""

from __future__ import annotations

from nf_app.agent_exec import run
from nf_app.agent_plan import check
from nf_app.meta.registry import MetaRegistry


def _tool_spec() -> dict:
    return {
        "schema": "nf-tool-spec/1",
        "id": "tool-canon",
        "version": "1.0.0",
        "title": "规范输出",
        "description": "组合 canonical op",
        "ops": ["canonical"],
        "effect": "read",
        "risk": "R0",
        "scopes": ["project", "pack", "export"],
        "reversible": True,
    }


def _plan(tool: str = "tool-canon", scopes=("project", "pack", "export")) -> dict:
    return {
        "schema": "nf-agent-plan/1",
        "id": "ap_meta",
        "goal": "g",
        "mode": "co_pilot",
        "steps": [{"id": "s1", "tool": tool, "args": {"value": {"b": 1, "a": 2}}, "effect": "read", "risk": "R0", "reversible": True}],
        "budget": {"max_steps": 10, "max_tokens": 1000, "max_seconds": 60},
        "permissions": {"profile": "co_pilot", "scopes": list(scopes)},
        "status": "planned",
    }


def test_custom_tool_is_denied_for_daily() -> None:
    out = check(_plan(), edition="daily", custom_tools={"tool-canon": _tool_spec()})
    assert out["denies"] == ["s1"]


def test_custom_tool_allows_and_executes_in_pro() -> None:
    custom = {"tool-canon": _tool_spec()}
    checked = check(_plan(), edition="pro", custom_tools=custom)
    assert checked["allow"] == ["s1"]
    executed = run(_plan(), edition="pro", custom_tools=custom)
    assert executed["ok"] is True
    assert executed["steps"][0]["status"] == "done"
    assert executed["steps"][0]["results"][0]["steps"][0]["result"]["canonical"] == '{"a":2,"b":1}'


def test_registry_tool_is_picked_up(tmp_path) -> None:
    reg = MetaRegistry(tmp_path / "meta")
    reg.install("tool", _tool_spec())
    loaded = {row["id"]: reg.resolve("tool", row["id"])["spec"] for row in reg.list("tool")["objects"] if row["active"]}
    checked = check(_plan(), edition="pro", custom_tools=loaded)
    assert checked["allow"] == ["s1"]
