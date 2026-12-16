"""UI smoke 用的带 provenance 的解释样例单：由 UiSmoke 调起，写入 App 的 NFStudioData 数据根。
用法：python app/scripts/ui_smoke_explain_fixture.py <data_root>
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app.canonical import canonical_bytes  # noqa: E402
from nf_app.commands import order_cmd  # noqa: E402

AT = "2999-01-01T00:00:00+08:00"
OID = "po_000-expl-0001"
TEXTS = {"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"}


def spec() -> dict:
    return {"schema": "nf-md-spec/1", "id": "ui-spec", "title": "UI 规范", "domain": "demo",
            "version": "1.0.0", "heading_level": 2,
            "sections": [{"id": "SEC-01", "title": "开场", "order": 1, "required": True, "slots": ["SLT-01", "SLT-02"]},
                         {"id": "SEC-02", "title": "正文", "order": 2, "required": True, "slots": ["SLT-03"]}],
            "slots": [{"id": "SLT-01", "name": "角色", "section": "SEC-01", "kind": "text", "required": True,
                       "constraints": [{"op": "min_chars", "value": 1}], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
                      {"id": "SLT-02", "name": "地点", "section": "SEC-01", "kind": "text", "required": False,
                       "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
                      {"id": "SLT-03", "name": "正文", "section": "SEC-02", "kind": "code", "required": True, "lang": "text",
                       "constraints": [{"op": "non_empty"}], "examples": [], "acceptance": [], "budget": {"max_chars": 2000}}],
            "constraints": [], "acceptance": [], "references": []}


def plan() -> dict:
    p = {"schema": "nf-assembly-plan/2", "pipeline": {"id": "ui-demo", "version": "2.0.0", "digest": "4a" * 32},
         "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-a", "weight": 40,
                    "inputs": ["SLT-01", "SLT-02"], "outputs": ["SLT-01", "SLT-02"], "params": {"tone": "冷静"}},
                   {"id": "S02", "node": "N03", "stage": "N01", "executor": "module", "module": "mod-b", "weight": 30,
                    "inputs": ["SLT-01"], "outputs": ["SLT-03"]},
                   {"id": "S03", "node": "N04", "stage": "N01", "executor": "gate", "weight": 10,
                    "inputs": ["SLT-03"], "outputs": [], "gate": {"prompt": "确认可用？", "block_on": "always"}}],
         "modules": [{"id": "mod-a", "version": "1.0.0", "digest": "a" * 64},
                     {"id": "mod-b", "version": "1.0.0", "digest": "c" * 64}],
         "assets": [{"key": "tone", "version": "1.0.0", "digest": "d" * 64}],
         "slots": ["SLT-01", "SLT-02", "SLT-03"],
         "output": {"form": "md", "path": "result.md"},
         "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 42},
         "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"}}
    p["digest"] = hashlib.sha256(canonical_bytes(p)).hexdigest()
    return p




def inventory(provide_mod_b: bool = True) -> dict:
    """V6-05 UI smoke 的 inventory 快照：provide_mod_b=False → 缺 SLT-03 提供者（cannot_build）。"""
    mods = [{"id": "mod-a", "version": "1.0.0", "provides": ["SLT-01", "SLT-02"], "cost": 1}]
    if provide_mod_b:
        mods.append({"id": "mod-b", "version": "1.0.0", "provides": ["SLT-03"], "cost": 1})
    return {"schema": "nf-can-build-inventory/1", "source": "ui-smoke", "packs": [],
            "modules": mods, "assets": [{"key": "tone"}], "gates": [],
            "recipes": [{"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}], "budget": 10}


def main() -> int:
    root = Path(sys.argv[1]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / "_explain_fixture"
    tmp.mkdir(parents=True, exist_ok=True)
    (root / "inventory.json").write_text(json.dumps(inventory(True), ensure_ascii=False), encoding="utf-8")
    (root / "inventory_missing.json").write_text(json.dumps(inventory(False), ensure_ascii=False), encoding="utf-8")
    order_path = root / "orders" / (OID + ".json")
    if order_path.exists():
        print("exists")
        return 0
    patch = {"inputs": [{"slot": k, "uri": f"{k}.md", "digest": hashlib.sha256(v.encode("utf-8")).hexdigest(), "kind": "text"} for k, v in TEXTS.items()],
             "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
             "parameters": {"language": "zh-CN"},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}]}
    pp = tmp / "patch.json"; pp.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    order_cmd.cmd_new(SimpleNamespace(root=str(root), order_id=OID, title="UI 解释单", from_file=str(pp),
                                       at=AT, actor="user"))
    order_cmd.cmd_release(SimpleNamespace(root=str(root), order_id=OID, expected_revision=None, at=AT, actor="user"))
    pj = tmp / "plan.json"; pj.write_text(json.dumps(plan(), ensure_ascii=False), encoding="utf-8")
    sj = tmp / "spec.json"; sj.write_text(json.dumps(spec(), ensure_ascii=False), encoding="utf-8")
    ij = tmp / "inputs.json"; ij.write_text(json.dumps(TEXTS, ensure_ascii=False), encoding="utf-8")
    res = order_cmd.cmd_run(SimpleNamespace(root=str(root), order_id=OID, expected_revision=None, plan=str(pj),
                                            spec=str(sj), inputs=str(ij), mode="all", until=None,
                                            from_dry_run=None, at=AT, actor="user"))
    print("run_dir", res.result.get("run_dir"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
