"""端到端链路：随包管线 → v2 编译 → 召回 → 替换 → 装配 → 导出（同一份产物两次逐字节一致）。

为什么单独建这条用例：召回、替换、执行器、装配、导出各自都有单测，但**没有任何一条测试
把它们串起来**——单点绿、串起来断，是这类流水线最常见的失效方式。

口径说明：随包 `pipeline/main.nfg.json` 自 creator-pack 1.2.0 起是 `nf-pipeline-graph/2`——
执行器/召回/替换都以 plan/2 为一等输入，随包若停在 v1，新链路在默认产物上不可用。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_core_raw

REPO = Path(__file__).resolve().parents[2]
PACK = REPO / "app" / "android" / "app" / "src" / "main" / "assets" / "creator-pack"


def call_core(core_bin: Path, op: str, request: dict) -> dict:
    code, out, err = run_core_raw(core_bin, op, request)
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env, err[:400])
    return env


def pack_graph() -> dict:
    """随包管线：自 1.2.0 起是 v2（执行器/替换以 plan/2 为一等输入）。"""
    g = json.loads((PACK / "pipeline" / "main.nfg.json").read_text(encoding="utf-8"))
    assert g["schema"] == "nf-pipeline-graph/2", (
        "随包图退回 v1 会让执行器链路在默认产物上不可用；升级见 creator_pack.py"
    )
    for node in g["nodes"]:
        if node.get("kind") == "gate":
            assert node.get("gate"), "v2 的 gate 节点必须带 gate{prompt,block_on}"
    return g


def test_end_to_end_chain_is_reproducible(core, tmp_path) -> None:
    assert PACK.is_dir(), f"缺随包：{PACK}"
    spec = json.loads((PACK / "spec" / "main.nfspec.json").read_text(encoding="utf-8"))

    # 1) 随包能过核心自检
    verify = call_core(core, "pack-verify", {"root": str(PACK)})
    assert verify["ok"], verify

    # 2) v2 编译：每步有 executor / inputs_digest
    graph = pack_graph()
    compiled = call_core(core, "graph-compile", {"graph": graph, "spec": spec, "ranker_version": "ranker-v0"})
    assert compiled["ok"], compiled
    plan = compiled["result"]
    assert plan["schema"] == "nf-assembly-plan/2"
    assert plan["settings"]["ranker_version"] == "ranker-v0"
    assert all(step.get("executor") for step in plan["steps"])

    # 3) 召回：随包模块真的能被召回（不是只有内置样例）
    recall = call_core(core, "module-recall", {
        "need": "写一份产品简报，先给结论再列要点",
        "pipeline": graph["id"],
        "assets": ["report"],
        "pack_root": str(PACK),
    })
    assert recall["ok"], recall
    candidates = recall["result"]["candidates"]
    assert candidates, "随包模块召回为空"
    assert all(c["reason"] for c in candidates), "每条候选都必须有理由"

    # 4) 替换：换一个模块再编译，然后用 plan-replace 合并
    swapped = json.loads(json.dumps(graph))
    replaced = None
    for node in swapped["nodes"]:
        if node.get("kind") == "module":
            before = (node.get("module_ref") or {}).get("id")
            pick = next((c for c in candidates if c["id"] != before), None)
            if pick is None:
                pytest.skip("随包里只有一个模块，替换路径无法演示")
            node["module_ref"] = {"id": pick["id"], "version": pick.get("version") or "1.0.0"}
            replaced = pick
            break
    assert replaced is not None
    new_plan = call_core(core, "graph-compile", {"graph": swapped, "spec": spec})["result"]
    merged = call_core(core, "plan-replace", {"old": plan, "new": new_plan})
    assert merged["ok"], merged
    merged_plan = merged["result"]["plan"]
    assert merged_plan["steps"], merged_plan

    # 5) 装配 + 导出：同一份请求跑两次，导出清单逐字节一致
    inputs = {slot["id"]: "示例正文" for slot in spec["slots"] if slot.get("required")}
    manifests = []
    for run in range(2):
        out_dir = tmp_path / f"run{run}"
        out_dir.mkdir()
        assembled = call_core(core, "assemble", {"plan": merged_plan, "spec": spec, "inputs": inputs})
        assert assembled["ok"], assembled
        markdown = assembled["result"]["markdown"]
        assert markdown.strip(), "装配产物为空"
        exported = call_core(core, "export", {
            "markdown": markdown,
            "plan_digest": merged["result"]["digest_merged"],
            "spec_digest": assembled["result"]["meta"]["spec_digest"],
            "format": "md",
            "out_dir": str(out_dir),
            "manifest": True,
        })
        assert exported["ok"], exported
        manifest = out_dir / "manifest.json"
        assert manifest.is_file(), "导出必须落清单"
        manifests.append(manifest.read_bytes())
    assert manifests[0] == manifests[1], "同输入两次导出清单必须逐字节一致"


def test_failed_recall_surfaces_reason_not_empty(core) -> None:
    """没有模块可召回时必须给出理由（`rejected` 或错误），不能只回空数组。"""
    env = call_core(core, "module-recall", {
        "need": "写点东西",
        "pipeline": "content-assembly-pipeline",
        "assets": ["report"],
        "pack_root": str(PACK),
    })
    assert env["ok"], env
    result = env["result"]
    assert result["candidates"] or result["rejected"], "既没有候选也没有拒绝理由"
