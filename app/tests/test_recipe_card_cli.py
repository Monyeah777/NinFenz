"""V6-08 做法卡 CLI：recipe card（只读、digest、gaps、example、signals）+ recipe start（draft 正门）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from conftest import REPO, run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app.canonical import digest as digest_value  # noqa: E402

AT = "2026-12-16T16:00:00+08:00"
FIX = REPO / "app" / "fixtures" / "recipe_card"


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _write(p: Path, obj) -> Path:
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return p


def _setup(tmp: Path) -> tuple[dict, dict, dict, Path, Path, Path]:
    spec = _load(FIX / "spec.json")
    graph = _load(FIX / "graph.json")
    specp = _write(tmp / "spec.json", spec)
    graphp = _write(tmp / "graph.json", graph)
    recipe = {
        "schema": "nf-recipe/1", "id": "rcp-demo-card", "version": "1.0.0",
        "title": "演示做法", "form": "longform",
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": "c" * 64},
            "graph": {"id": "demo-graph", "version": "1.0.0", "digest": digest_value(graph)},
            "spec": {"id": "demo-spec", "version": "1.0.0", "digest": digest_value(spec)},
            "modules": [{"id": "mod-setting", "version": "1.0.0", "digest": "a" * 64}],
            "assets": [],
        },
        "output_presets": ["md-default"],
    }
    rp = _write(tmp / "recipe.json", recipe)
    return spec, graph, recipe, specp, graphp, rp


def _card(tmp: Path, rp: Path, specp: Path, graphp: Path, *extra: str) -> dict:
    env = run_cli("recipe", "card", str(rp), "--spec", str(specp), "--graph", str(graphp),
                  "--now", AT, "--json", *extra).envelope()
    assert env["ok"], env
    return env["result"]


def test_card_readonly_derived_fields_and_digest(tmp_path: Path):
    spec, graph, recipe, specp, graphp, rp = _setup(tmp_path)
    c = _card(tmp_path, rp, specp, graphp)
    assert c["schema"] == "nf-recipe-card/1"
    assert c["card_id"] == "rcpt_" + c["card_digest"][:16]
    assert len(c["source_digest"]) == 64 and len(c["card_digest"]) == 64
    assert c["recipe_ref"]["id"] == "rcp-demo-card"
    assert c["recipe_ref"]["digest"] == digest_value(recipe)
    assert c["status"] == "blocked"  # example unverified
    assert c["runnable"] is False
    assert c["title"] == "演示做法" and c["form"] == "longform"
    assert c["purpose"] == "演示规范" and c["purpose_from"] == "spec.title"
    assert [i["slot"] for i in c["inputs"]] == ["SLT-01", "SLT-02"]
    assert c["inputs"][0]["required"] is True and c["inputs"][0]["example"] == "法师"
    assert c["inputs"][0]["from"] == "spec.slots[0]"
    assert c["outputs"][0]["preset"] == "md-default"
    assert any(x["source"] == "spec.acceptance[0]" for x in c["constraints"])
    assert c["gates"][0]["step"] == "N03" and c["gates"][0]["block_on"] == "always"
    assert {s["id"] for s in c["steps"]} == {"N01", "N02"}
    # 无 example 断言时，example 来自 spec.slots[].examples → unverified
    assert c["example"]["name"] == "spec-examples"
    assert c["example"]["last_result"] == "unverified"
    assert c["example"]["input"] == {"SLT-01": "法师", "SLT-02": "塔"}
    assert any(g["code"] == "NF-CARD-005" for g in c["gaps"])
    assert c["signals"]["runs"] == 0 and c["signals"]["latency"]["p50_ms"] is None
    assert c["cost_hint"]["basis"] == "unknown"
    # 同一源 → 同一 digest
    c2 = _card(tmp_path, rp, specp, graphp)
    assert c2["card_digest"] == c["card_digest"]
    assert c2["source_digest"] == c["source_digest"]
    # 改 recipe → source_digest 变；旧 source_digest → stale
    recipe["title"] = "改名做法"
    rp2 = _write(tmp_path / "recipe2.json", recipe)
    c3 = _card(tmp_path, rp2, specp, graphp)
    assert c3["source_digest"] != c["source_digest"]
    env = run_cli("recipe", "card", str(rp2), "--spec", str(specp), "--graph", str(graphp),
                  "--expected-source-digest", c["source_digest"], "--now", AT, "--json").envelope()
    assert env["ok"]
    assert env["result"]["status"] == "stale"
    assert env["result"]["runnable"] is False
    assert any(g["code"] == "NF-CARD-006" for g in env["result"]["gaps"])


def test_card_example_verified_failed_and_runs_signals(tmp_path: Path):
    spec, graph, recipe, specp, graphp, rp = _setup(tmp_path)
    example = {"name": "standard", "input": {"SLT-01": "法师", "SLT-02": "塔"},
               "expected_output_digest": "e" * 64}
    exp = _write(tmp_path / "example.json", example)
    ig = digest_value(example["input"])
    results = [{"name": "standard", "input_digest": ig, "output_digest": "e" * 64,
                "ok": True, "run_ref": "nf://order/po_x@1/run/r1-01"}]
    rsp = _write(tmp_path / "results.json", results)
    runs = [{"run_id": f"r{i}", "ok": i != 1, "duration_ms": 100 + i,
             "error_code": "NF-ORD-009" if i == 1 else None} for i in range(4)]
    runsp = _write(tmp_path / "runs.json", runs)
    c = _card(tmp_path, rp, specp, graphp, "--example", str(exp), "--example-results", str(rsp),
              "--runs", str(runsp))
    assert c["example"]["last_result"] == "verified"
    assert c["example"]["run_ref"] == "nf://order/po_x@1/run/r1-01"
    assert c["status"] == "ready" and c["runnable"] is True
    assert c["gaps"] == []
    assert c["signals"]["runs"] == 4
    assert c["signals"]["errors"]["failed"] == 1
    assert c["signals"]["errors"]["total"] == 4
    assert c["signals"]["errors"]["rate_ppm"] == 250000
    assert c["signals"]["errors"]["by_code"]["NF-ORD-009"] == 1
    assert c["cost_hint"]["basis"] == "measured"
    # failed：output digest 不符
    results[0]["output_digest"] = "0" * 64
    rsp2 = _write(tmp_path / "results2.json", results)
    c2 = _card(tmp_path, rp, specp, graphp, "--example", str(exp), "--example-results", str(rsp2))
    assert c2["example"]["last_result"] == "failed"
    assert c2["status"] == "blocked"
    assert any(g["code"] == "NF-CARD-004" for g in c2["gaps"])


def test_card_missing_refs_and_recipe_lookup_errors(tmp_path: Path):
    spec, graph, recipe, specp, graphp, rp = _setup(tmp_path)
    env = run_cli("recipe", "card", str(rp), "--json", "--now", AT).envelope()
    assert env["ok"], env
    c = env["result"]
    assert c["status"] == "blocked" and c["runnable"] is False
    codes = [g["code"] for g in c["gaps"]]
    assert "NF-CARD-002" in codes
    assert c["purpose"].startswith("unknown")
    # 按 id 从 <root>/recipes 读取
    root = tmp_path / "home"
    (root / "recipes").mkdir(parents=True)
    _write(root / "recipes" / "rcp-demo-card.json", recipe)
    env2 = run_cli("recipe", "card", "rcp-demo-card", "--root", str(root), "--spec", str(specp),
                   "--graph", str(graphp), "--now", AT, "--json").envelope()
    assert env2["ok"], env2
    assert env2["result"]["card_digest"] == _card(tmp_path, rp, specp, graphp)["card_digest"]
    # 不存在的 recipe → NF-CARD-008 exit 1
    e = run_cli("recipe", "card", "rcp-nope", "--root", str(root), "--json").envelope()
    assert e["exit"] == 1 and e["error"]["code"] == "NF-CARD-008"


def test_recipe_start_goes_through_order_new_draft(tmp_path: Path):
    spec, graph, recipe, specp, graphp, rp = _setup(tmp_path)
    root = tmp_path / "home"
    env = run_cli("recipe", "start", str(rp), "--root", str(root), "--spec", str(specp),
                  "--order-id", "po_recipe-0001", "--at", AT, "--json").envelope()
    assert env["ok"], env
    res = env["result"]
    assert res["schema"] == "nf-recipe-start/1"
    assert res["order"]["state"] == "draft"
    assert res["order"]["recipe"]["id"] == "rcp-demo-card"
    assert res["order"]["recipe"]["version"] == "1.0.0"
    assert res["order"]["recipe"]["digest"] == digest_value(recipe)
    assert [i["slot"] for i in res["order"]["inputs"]] == ["SLT-01", "SLT-02"]
    assert res["order"]["inputs"][0]["digest"] is None
    shown = run_cli("order", "show", "po_recipe-0001", "--root", str(root), "--json").envelope()
    assert shown["ok"] and shown["result"]["order"]["state"] == "draft"
    # 不自动 release / 不自动 run
    assert shown["result"]["order"]["state"] == "draft"
    assert not (root / "runs").exists()