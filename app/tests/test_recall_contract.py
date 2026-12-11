"""C1/C2 的 CLI 面：`module-recall` 经真实核心二进制往返。

覆盖：内联 modules 与 pack_root 两种来源、拒绝理由在场、同输入两次输出逐字节一致。
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import run_core_raw


def _module(mid: str, title: str, pipelines: list[str], assets: list[str]) -> dict:
    return {
        "schema": "nf-module/1",
        "id": mid,
        "version": "1.0.0",
        "title": title,
        "kind": "section",
        "accepts": {"pipelines": pipelines, "assets": assets},
        "emits": {"blocks": ["section", "paragraph"]},
        "template": "## {{SLT-01}}\n",
    }


def _call(core: Path, request: dict) -> tuple[int, dict, bytes]:
    code, out, err = run_core_raw(core, "module-recall", request)
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (env, code, err[:500])
    return code, env, out


def test_recall_inline_modules(core):
    modules = [
        _module("mod-brief", "产品简报 结论 要点", ["P00"], ["report"]),
        _module("mod-other", "别家管线", ["P99"], ["report"]),
    ]
    code, env, out = _call(core, {"need": "写一份产品简报，先给结论",
                                  "pipeline": "P00", "assets": ["report"],
                                  "modules": modules})
    assert code == 0, env
    result = env["result"]
    assert result["schema"] == "nf-module-recall/1"
    assert [c["id"] for c in result["candidates"]] == ["mod-brief"]
    assert result["candidates"][0]["reason"]
    assert result["rejected"] and "P00" in result["rejected"][0]["reason"]
    assert result["ranker"]["version"] == "ranker-v0"

    # 同输入两次调用必须逐字节一致（固定 ranker 版本才可复算）。
    code2, _, out2 = _call(core, {"need": "写一份产品简报，先给结论",
                                  "pipeline": "P00", "assets": ["report"],
                                  "modules": modules})
    assert code2 == 0
    assert out == out2


def test_recall_from_pack_root(core, tmp_path):
    pack = tmp_path / "pack"
    mods = pack / "modules"
    mods.mkdir(parents=True)
    (mods / "brief.json").write_text(
        json.dumps(_module("mod-brief", "产品简报", ["*"], ["*"]), ensure_ascii=False),
        encoding="utf-8",
    )
    code, env, _ = _call(core, {"need": "产品简报", "pipeline": "P00",
                                "pack_root": str(pack)})
    assert code == 0, env
    assert env["result"]["candidates"][0]["id"] == "mod-brief"


def test_recall_missing_sources_is_usage_error(core):
    code, env, _ = _call(core, {"need": "产品简报", "pipeline": "P00"})
    assert code == 2
    assert env["error"]["code"] == "NF-E-003"


def test_recall_over_shipped_creator_pack(core, repo):
    """随包模块要真能被召回：这是 App 里「模块候选面板」的数据前提。"""
    pack = repo / "app" / "android" / "app" / "src" / "main" / "assets" / "creator-pack"
    assert pack.is_dir(), f"缺随包：{pack}"
    code, env, _ = _call(core, {"need": "写一份产品简报，先给结论再列要点",
                                "pipeline": "content-assembly-pipeline",
                                "assets": ["report"],
                                "pack_root": str(pack)})
    assert code == 0, env
    result = env["result"]
    ids = [c["id"] for c in result["candidates"]]
    assert "mod-brief" in ids, ids
    assert result["considered"] >= 8, result["considered"]
    brief = next(c for c in result["candidates"] if c["id"] == "mod-brief")
    assert brief["reason"] and brief["score"] > 0


def test_plan_replace_rejects_unresolved_conflicts(core):
    """两边都改 → NF-ASM-014 exit 1（不静默取一边），裁决后才出合并计划。"""
    def step(sid, module, inputs, outputs):
        return {"id": sid, "node": "N" + sid[1:], "stage": "N01", "executor": "module",
                "module": module, "weight": 10, "inputs": inputs, "outputs": outputs}

    def plan(second_inputs):
        return {"schema": "nf-assembly-plan/2",
                "pipeline": {"id": "demo", "version": "2.0.0", "digest": "a" * 64},
                "steps": [step("S01", "mod-a", ["text"], ["a1"]),
                          step("S02", "mod-b", second_inputs, ["a2"])],
                "modules": [{"id": "mod-a", "version": "1.0.0"}],
                "assets": [], "slots": [],
                "output": {"form": "md", "path": "result.md"},
                "fallback": {"on_failure": "abort", "max_retries": 0},
                "settings": {"seed": 42},
                "granularity": {"module": True, "paragraph": False, "slot": False},
                "provenance": {"graph_digest": "b" * 64, "parent_digest": "",
                               "revision": 0, "author": "ai"},
                "digest": "c" * 64}

    code, out, _ = run_core_raw(core, "plan-replace",
                                {"old": plan(["a1"]), "new": plan(["a1-v2"]),
                                 "edited": ["S02"]})
    env = json.loads(out.decode("utf-8"))
    assert code == 1 and env["exit"] == 1, env
    assert env["result"]["schema"] == "nf-plan-replace-conflict/1"
    assert env["result"]["conflicts"] == ["S02"]

    code, out, _ = run_core_raw(core, "plan-replace",
                                {"old": plan(["a1"]), "new": plan(["a1-v2"]),
                                 "edited": ["S02"], "decisions": {"S02": True}})
    env = json.loads(out.decode("utf-8"))
    assert code == 0, env
    assert env["result"]["plan"]["steps"][1]["inputs"] == ["a1-v2"]
    assert env["result"]["resolved"] == [{"step": "S02", "decision": "new"}]
