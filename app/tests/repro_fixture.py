"""V6-10 测试夹具：真实 order → params set → release → order run（带 spec/inputs/provenance）→ bundle。

只构造仓库既有真实入口能接受的文档；不 mock 核心。供 app/tests/test_repro_cli.py 与 desktop MCP 测试复用。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from conftest import run_cli
from nf_app.canonical import digest as dg

AT = "2026-12-16T15:00:00+08:00"
TEXTS = {"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def spec_doc() -> dict:
    return {
        "schema": "nf-md-spec/1", "id": "demo-spec", "title": "演示规范", "domain": "demo",
        "version": "1.0.0", "heading_level": 2,
        "sections": [
            {"id": "SEC-01", "title": "开场", "order": 1, "required": True, "slots": ["SLT-01", "SLT-02"]},
            {"id": "SEC-02", "title": "正文", "order": 2, "required": True, "slots": ["SLT-03"]},
        ],
        "slots": [
            {"id": "SLT-01", "name": "角色", "section": "SEC-01", "kind": "text", "required": True,
             "constraints": [{"op": "min_chars", "value": 1}], "examples": [], "acceptance": ["A-01"],
             "budget": {"max_chars": 200}},
            {"id": "SLT-02", "name": "地点", "section": "SEC-01", "kind": "text", "required": False,
             "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
            {"id": "SLT-03", "name": "正文", "section": "SEC-02", "kind": "text", "required": True,
             "constraints": [{"op": "non_empty"}], "examples": [], "acceptance": [], "budget": {"max_chars": 2000}},
        ],
        "constraints": [],
        "acceptance": [{"id": "A-01", "description": "角色名非空", "severity": "error"}],
        "references": [],
    }


def graph_doc() -> dict:
    return {"schema": "nf-pipeline-graph/2", "id": "demo-graph", "version": "1.0.0",
            "title": "demo graph", "nodes": [], "edges": []}


def plan_doc(graph: dict, *, gate: bool = False) -> dict:
    steps = [
        {"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-aa",
         "weight": 40, "inputs": ["SLT-01", "SLT-02", "tone"], "outputs": ["SLT-01", "SLT-02"],
         "params": {"tone": "冷静"}},
        {"id": "S02", "node": "N03", "stage": "N01", "executor": "module", "module": "mod-bb",
         "weight": 30, "inputs": ["SLT-01", "tone"], "outputs": ["SLT-03"]},
    ]
    if gate:
        steps.append({"id": "S03", "node": "N04", "stage": "N01", "executor": "gate", "weight": 10,
                      "inputs": ["SLT-03"], "outputs": [],
                      "gate": {"prompt": "确认可用？", "block_on": "always"}})
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": steps,
        "modules": [{"id": "mod-aa", "version": "1.0.0", "digest": "a" * 64},
                    {"id": "mod-bb", "version": "1.0.0", "digest": "c" * 64}],
        "assets": [{"key": "tone", "version": "1.0.0", "digest": "d" * 64}],
        "slots": ["SLT-01", "SLT-02", "SLT-03"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": dg(graph), "parent_digest": "", "revision": 0, "author": "ai"},
    }
    plan["digest"] = dg(plan)
    return plan


def recipe_doc(spec: dict, graph: dict, *, unpinned_asset: bool = False) -> dict:
    assets = [{"key": "tone", "version": "1.0.0", "digest": "d" * 64}]
    if unpinned_asset:
        assets.append({"key": "logo"})
    return {
        "schema": "nf-recipe/1", "id": "rcp-repro", "version": "1.0.0",
        "title": "演示做法", "form": "longform",
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": "c" * 64},
            "graph": {"id": "demo-graph", "version": "1.0.0", "digest": dg(graph)},
            "spec": {"id": "demo-spec", "version": "1.0.0", "digest": dg(spec)},
            "modules": [{"id": "mod-aa", "version": "1.0.0", "digest": "a" * 64},
                        {"id": "mod-bb", "version": "1.0.0", "digest": "c" * 64}],
            "assets": assets,
        },
        "output_presets": ["md-default"],
        "parameter_schema": {
            "type": "object", "additionalProperties": False,
            "properties": {"tone": {"type": "string", "enum": ["formal", "friendly"], "default": "formal"}},
            "required": [],
        },
    }


def _ok(res, code: int = 0) -> dict:
    env = res.envelope()
    assert env["exit"] == code and env["ok"] is (code == 0), (env, res.stderr[:1500])
    return env["result"]


def make_source(tmp_path: Path, *, order_id: str = "po_repro-0001", gate: bool = False,
                unpinned_asset: bool = False, tone: str = "formal", tag: str = "src") -> dict:
    """写一个真实可跑的 released 单 + completed run，返回构造包所需路径。"""
    base = tmp_path / tag
    root = base / "root"
    (root / "recipes").mkdir(parents=True)
    (root / "specs").mkdir()
    (root / "graphs").mkdir()
    spec = spec_doc()
    graph = graph_doc()
    plan = plan_doc(graph, gate=gate)
    recipe = recipe_doc(spec, graph, unpinned_asset=unpinned_asset)
    (root / "recipes" / "rcp-repro.json").write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf-8")
    (root / "specs" / "demo-spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (root / "graphs" / "demo-graph.json").write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    (root / "inputs.json").write_text(json.dumps(TEXTS, ensure_ascii=False), encoding="utf-8")
    plan_path = base / "plan.json"
    spec_path = base / "spec.json"
    inputs_path = base / "inputs.json"
    patch_path = base / "patch.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    inputs_path.write_text(json.dumps(TEXTS, ensure_ascii=False), encoding="utf-8")
    patch = {
        "inputs": [
            {"slot": k, "uri": f"{k}.md", "digest": sha(v.encode("utf-8")), "kind": "text"}
            for k, v in TEXTS.items()
        ],
        "recipe": {"id": "rcp-repro", "version": "1.0.0", "digest": dg(recipe)},
        "parameters": {},
        "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}],
        "gates": [],
    }
    patch_path.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    _ok(run_cli("order", "new", "--legacy", "--root", str(root), "--id", order_id, "--title", "复现演示",
                "--from", str(patch_path), "--at", AT, "--json"))
    _ok(run_cli("order", "params", "set", order_id, "--root", str(root), "--set", f"tone={tone}",
                "--at", AT, "--json"))
    _ok(run_cli("order", "release", order_id, "--root", str(root), "--at", AT, "--json"))
    run_res = _ok(run_cli("order", "run", order_id, "--root", str(root), "--plan", str(plan_path),
                          "--spec", str(spec_path), "--inputs", str(inputs_path), "--mode", "all",
                          "--at", AT, "--json"))
    if gate:
        assert run_res["run"]["status"] == "awaiting_gate", run_res["run"]
        run_res = _ok(run_cli("order", "resume", order_id, "--root", str(root), "--confirm-gate",
                              "--at", AT, "--json"))
        assert run_res["run"]["status"] == "completed", run_res["run"]
    assert run_res["run"]["status"] == "completed", run_res["run"]
    return {
        "base": base, "root": root, "order_id": order_id, "spec": spec, "graph": graph,
        "plan": plan, "recipe": recipe, "plan_path": plan_path, "spec_path": spec_path,
        "inputs_path": inputs_path, "run_dir": Path(run_res["run_dir"]),
        "run_ref": run_res["run_ref"], "texts": TEXTS,
    }


# ---- 测试用 re-seal 辅助（只用于构造「自洽但语义被改」的包，以检验 verify/rebuild 的更高层判定）


def recompute_ids(nf: dict) -> None:
    body = {k: v for k, v in nf.items() if k not in ("repro_digest", "bundle_id", "source_date_epoch")}
    nf["repro_digest"] = dg(body)
    seed = {
        "source_date_epoch": nf.get("source_date_epoch"),
        "order_ref": nf.get("order_ref"),
        "recipe_ref": nf.get("recipe_ref"),
        "parameters_digest": nf.get("parameters_digest"),
        "plan_digest": nf.get("plan_digest"),
        "outputs": nf.get("outputs"),
    }
    nf["bundle_id"] = "rb_" + dg(seed)[:16]


def write_canonical(path: Path, obj) -> None:
    path.write_bytes(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def refresh_crate_files(bundle: Path) -> None:
    """按当前 payload 字节刷新 RO-Crate File 实体的 sha256/contentSize（保持结构不变）。"""
    mp = bundle / "data" / "ro-crate-metadata.json"
    crate = json.loads(mp.read_text(encoding="utf-8"))
    sizes = {}
    for p in sorted((bundle / "data").rglob("*")):
        if p.is_file() and p != mp:
            rel = p.relative_to(bundle / "data").as_posix()
            data = p.read_bytes()
            sizes[rel] = (len(data), sha(data))
    for node in crate["@graph"]:
        if isinstance(node, dict) and node.get("@type") == "File" and node.get("@id") in sizes:
            size, digest = sizes[node["@id"]]
            node["contentSize"] = size
            node["sha256"] = digest
    write_canonical(mp, crate)


def reseal_bag(bundle: Path) -> None:
    """按当前 data/ 与 nf-repro 重算 manifest-sha256 / bag-info / tagmanifest-sha256（不重算 nf-repro 自摘要）。"""
    nf = json.loads((bundle / "data" / "nf-repro.json").read_text(encoding="utf-8"))
    data_dir = bundle / "data"
    lines = []
    for p in sorted(x for x in data_dir.rglob("*") if x.is_file()):
        rel = "data/" + p.relative_to(data_dir).as_posix()
        lines.append(f"{sha(p.read_bytes())}  {rel}\n")
    manifest = bundle / "manifest-sha256.txt"
    manifest.write_bytes("".join(lines).encode("utf-8"))
    old_info = (bundle / "bag-info.txt").read_text(encoding="utf-8") if (bundle / "bag-info.txt").is_file() else ""
    agent = "nf-app-core/0.1.0"
    for ln in old_info.splitlines():
        if ln.startswith("Bag-Software-Agent:"):
            agent = ln.split(":", 1)[1].strip()
    bag_info = (
        f"Source-Organization: NinFenz\n"
        f"NF-Order-Id: {nf['order_ref']['order_id']}\n"
        f"NF-Revision: {nf['order_ref']['revision']}\n"
        f"NF-Bundle-Id: {nf['bundle_id']}\n"
        f"NF-Repro-Digest: {nf['repro_digest']}\n"
        f"Source-Date-Epoch: {nf['source_date_epoch']}\n"
        f"Bag-Software-Agent: {agent}\n"
    )
    (bundle / "bag-info.txt").write_bytes(bag_info.encode("utf-8"))
    tags = []
    for name in sorted(["bag-info.txt", "bagit.txt", "manifest-sha256.txt"]):
        tags.append(f"{sha((bundle / name).read_bytes())}  {name}\n")
    (bundle / "tagmanifest-sha256.txt").write_bytes("".join(tags).encode("utf-8"))


def export_bundle(src: dict, out: Path, *extra: str):
    return run_cli("bundle", "export", src["order_id"], "--root", str(src["root"]), "--out", str(out), *extra, "--json")
