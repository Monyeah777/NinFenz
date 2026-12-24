"""V6-19 引用影响面（谁在用）E2E：真实 nf-app-core + nf_app CLI + MCP OpsRuntime。

覆盖：S1 报告 schema/digest 复算；S2 module/asset/template/constraint 查询、跨来源扫描（orders/revisions/recipes/
templates/specs/graphs/projects/workbench/lock/compat/domain_pack/documents/docs/induction/migration/provenance）、
计数/去重/证据/位置/coverage/unresolved/缺源/坏 shape/未知 shape/目标未找到；S3 只读、保存确认、路径越界、并发锁、
幂等、篡改、stale、V6-07 address+locator 跳转；S4 CLI==core==MCP 同 report_digest、consent/capability grant 拒绝；
S5 1000 对象/5000 边 p95 性能、稳定排序、并发无半成品、旧 reuse-impact 保留。
不使用 mock；只读断言用树快照逐字节比较。
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw
from nf_app.canonical import digest, canonical_bytes

SCHEMA = REPO / "app" / "schema"
AT = "2026-12-17T02:00:00+08:00"
AT2 = "2026-12-17T03:00:00+08:00"
MOD = "mod-alpha"
MD = "a" * 64
AD = "b" * 64
TREE = "c" * 64


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _w(root: Path, rel: str, obj) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, str):
        p.write_text(obj, encoding="utf-8", newline="\n")
    else:
        p.write_bytes(canonical_bytes(obj))


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), env.get("result"))
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    assert env["error"]["code"] == code, (op, code, env["error"])
    assert env["error"]["message"] and env["error"]["fix"], env["error"]
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:800])
    return env["result"]


def _cli_env(*args: str):
    return run_cli(*args, "--json")


def _spec() -> dict:
    return {
        "schema": "nf-md-spec/1", "id": "spec-1", "title": "S", "domain": "d", "version": "1.0.0",
        "heading_level": 2,
        "sections": [{"id": "SEC-01", "title": "T", "order": 1, "required": True, "slots": ["SLT-01"]}],
        "slots": [{"id": "SLT-01", "name": "n", "section": "SEC-01", "kind": "text", "required": True,
                   "constraints": [], "examples": [], "acceptance": ["A-01"], "budget": {"max_chars": 100}}],
        "constraints": [{"op": "non_empty"}],
        "acceptance": [{"id": "A-01", "description": "d", "severity": "error"}],
        "references": [{"kind": "module", "ref": MOD, "digest": MD}],
    }


def _graph() -> dict:
    return {
        "schema": "nf-pipeline-graph/2", "id": "graph-1", "version": "1.0.0", "title": "G", "mode": "simple",
        "nodes": [{"id": "N01", "kind": "module", "title": "m",
                   "module_ref": {"id": MOD, "version": "1.0.0", "digest": MD},
                   "ports": {"in": ["x"], "out": ["y"]}}],
        "edges": [], "weights": {"N01": 100}, "params": {}, "settings": {},
    }


def _template(spec: dict, graph: dict) -> dict:
    return {
        "schema": "nf-template/1", "manifest": {"id": "tpl-1", "version": "1.0.0", "title": "T"},
        "template_md": {"path": "template.md", "sha256": "1" * 64},
        "spec": {"path": "spec.json", "sha256": digest(spec)},
        "protocol": {"path": "protocol.json", "sha256": "2" * 64},
        "pipeline": {"path": "pipeline.json", "sha256": digest(graph)},
        "assets": [], "hashes": {"tree": TREE, "count": 4},
        "compat": {"min_app_version": "0.1.0", "schema_version": 1},
    }


def _recipe(rid: str = "rcp-1", mods=None, assets=None, graph_digest: str | None = None, spec_digest: str | None = None) -> dict:
    r = {
        "schema": "nf-recipe/1", "id": rid, "version": "1.0.0", "title": "R", "form": "md",
        "refs": {
            "pack": {"id": "pack-x", "version": "1.0.0", "tree": TREE},
            "graph": {"id": "graph-1", "version": "1.0.0", "digest": graph_digest or ("1" * 64)},
            "spec": {"id": "spec-1", "version": "1.0.0", "digest": spec_digest or ("1" * 64)},
            "modules": mods if mods is not None else [{"id": MOD, "version": "1.0.0", "digest": MD}],
            "assets": assets if assets is not None else [{"key": "tone", "version": "1.0.0", "digest": AD}],
        },
        "output_presets": ["md-default"],
    }
    return r


def _order(oid: str, rev: int, recipe_ref: dict | None) -> dict:
    return {
        "schema": "nf-production-order/1", "id": oid, "revision": rev, "title": "O", "state": "released",
        "inputs": [], "recipe": recipe_ref, "targets": [], "runs": [],
        "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00",
        "history": [{"action": "created", "revision": rev, "at": "2026-01-01T00:00:00+00:00", "actor": "t"}],
    }


def _setup(tmp_path: Path, *, broken: bool = False, ambiguous: bool = False) -> dict:
    root = tmp_path / "root"
    root.mkdir(parents=True, exist_ok=True)
    spec = _spec()
    graph = _graph()
    tpl = _template(spec, graph)
    SD, GD, TD = digest(spec), digest(graph), digest(tpl)
    recipe = _recipe(graph_digest=GD, spec_digest=SD)
    RD = digest(recipe)
    # v2.0.0 的 module 引用（版本过滤：查 mod-alpha@2.0.0 只该命中 rcp-beta 链）
    beta = _recipe("rcp-beta", mods=[{"id": MOD, "version": "2.0.0", "digest": "e" * 64}], assets=[], graph_digest=GD, spec_digest=SD)
    beta["version"] = "2.0.0"
    BD = digest(beta)
    # 不引用 module 的普通 recipe（旧 revision 的 head 指向它）
    plain = _recipe("rcp-plain", mods=[], assets=[], graph_digest=GD, spec_digest=SD)
    PD = digest(plain)
    _w(root, "specs/spec-1.json", spec)
    _w(root, "graphs/graph-1.json", graph)
    _w(root, "templates/tpl-1.json", tpl)
    _w(root, "templates/tpl-1/spec.json", spec)
    _w(root, "templates/tpl-1/pipeline.json", graph)
    _w(root, "templates/tpl-1/protocol.json", {"schema": "nf-x-protocol/1"})
    _w(root, "recipes/rcp-1.json", recipe)
    _w(root, "recipes/rcp-beta.json", beta)
    _w(root, "recipes/rcp-plain.json", plain)
    order = _order("po_main-0001", 1, {"id": "rcp-1", "version": "1.0.0", "digest": RD})
    _w(root, "orders/po_main-0001.json", order)
    # 旧 revision 引用 rcp-1（含 module）；head revision 2 引用 rcp-plain（不含 module）
    old_snap = _order("po_old-0001", 1, {"id": "rcp-1", "version": "1.0.0", "digest": RD})
    head2 = _order("po_old-0001", 2, {"id": "rcp-plain", "version": "1.0.0", "digest": PD})
    _w(root, "orders/po_old-0001.json", head2)
    _w(root, "orders/revisions/po_old-0001/r1.json", old_snap)
    wb = {
        "schema": "nf-combo-workbench/1", "id": "cwb_0123456789abcdef", "name": "WB", "revision": 1, "state": "solved",
        "selection": {"packs": ["pack-x"], "modules": [MOD], "assets": ["pack-x:tone"]},
        "selection_digest": "d" * 64, "result": {},
        "derived_from": {"source_packs": ["pack-x"], "selected_modules": [MOD], "selected_assets": ["pack-x:tone"],
                         "certificate_digest": "e" * 64, "certificate_schema": "nf-combo/1", "engine": "pack_combo.combine"},
        "materialized": None, "order_ref": None,
        "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00", "history": [],
    }
    _w(root, "combos/workbenches/cwb_0123456789abcdef.json", wb)
    lock = {
        "schema": "nf-run-lock/1", "lock_digest": "f" * 64,
        "order_ref": {"order_id": "po_main-0001", "revision": 1, "canonical_digest": digest(order)},
        "packages": [{"kind": "module", "id": MOD, "version": "1.0.0", "digest": MD},
                     {"kind": "asset", "id": "pack-x:tone", "version": "1.0.0", "digest": AD}],
        "capabilities": {"registry_digest": "0" * 64, "used": []},
        "tool": {"nf_app_core": "x", "schema_set_digest": "1" * 64},
        "sources": ["orders/po_main-0001.json"],
    }
    _w(root, "locks/po_main-0001/r1.json", lock)
    compat = {
        "schema": "nf-combo-compat/1", "id": "ccp_0123456789abcdef", "report_digest": "2" * 64, "state": "ok",
        "workbench_ref": {"workbench_id": "cwb_0123456789abcdef", "workbench_revision": 1,
                          "selection_digest": "d" * 64, "combo_digest": "e" * 64},
        "generated_from": {"certificate_digest": "e" * 64},
        "findings": [{"id": "F-001", "severity": "info", "category": "license", "code": "NF-CC-132", "message": "x",
                      "fix": "x", "path": "selection.modules[0]", "target": MOD,
                      "evidence": [{"kind": "module", "digest": MD, "module": MOD}, {"kind": "asset", "digest": AD, "asset": "tone"}]}],
        "delivery_coverage": [], "summary": {}, "acks": [], "disclaimer": "x",
    }
    _w(root, "combos/compat_reports/ccp_0123456789abcdef.json", compat)
    draft = {
        "schema": "nf-domain-pack-draft/1", "id": "dpd_0123456789abcdef", "state": "draft", "params": {},
        "basis": {"template": {"id": "tpl-1", "version": "1.0.0", "digest": TD}},
        "allocation": {"pack_id": "pack-x", "category": "X", "module_ids": [MOD], "pipeline_ids": ["P01"],
                       "asset_keys": ["tone"], "sample_ids": []},
        "files": [], "validation": None, "install": None, "derived_from": {}, "draft_digest": "3" * 64,
    }
    _w(root, "domain_packs/drafts/dpd_0123456789abcdef.json", draft)
    doc = {
        "schema": "nf-iade-document/1", "id": "doc-1", "source_id": "s1", "name": "D", "text_digest": "4" * 64,
        "created_at": "2026-01-01T00:00:00+00:00",
        "metadata": {"refs": [{"kind": "module", "id": MOD}, {"kind": "template", "id": "tpl-1"}]},
    }
    _w(root, "documents/doc-1.json", doc)
    _w(root, "docs/doc-refs-1.json", {"id": "doc-refs-1", "title": "refs",
                                      "refs": [{"kind": "asset", "key": "tone", "digest": AD}, {"kind": "module", "id": MOD}]})
    ind = {
        "schema": "nf-recipe-induction/1", "id": "rind_0123456789abcdef", "state": "draft", "title": "I",
        "samples": [], "candidates": [],
        "draft": {"computed": True, "spec_digest": None, "template_digest": None, "recipe_digest": None,
                  "graph_digest": None, "template_sha256": None,
                  "target": {"template_id": "tpl-1", "spec_id": "spec-1", "recipe_id": "rcp-1", "graph_id": "graph-1"}},
        "shape_check": {}, "derived_from": [], "induction_digest": "5" * 64,
    }
    _w(root, "inductions/rind_0123456789abcdef.json", ind)
    mig = {
        "schema": "nf-recipe-migration/1", "id": "rmg_0123456789abcdef", "state": "preview",
        "order_ref": {"order_id": "po_main-0001", "revision": 1, "canonical_digest": digest(order)},
        "from": {"recipe_id": "rcp-1", "version": "1.0.0", "digest": RD},
        "to": {"recipe_id": "rcp-1", "version": "1.0.0", "digest": RD},
        "diff": {}, "diff_digest": "6" * 64, "preview": {}, "decision": None, "applied": None,
        "rollback_of": None, "rolled_back_by": None, "derived_from": {},
        "created_at": "2026-01-01T00:00:00+00:00", "migration_digest": "7" * 64,
    }
    _w(root, "recipe-migrations/rmg_0123456789abcdef.json", mig)
    prov = {
        "schema": "nf-provenance/1", "order_ref": {"order_id": "po_main-0001", "revision": 1, "canonical_digest": digest(order)},
        "plan_digest": "1" * 64, "run_id": "0123456789abcdef", "artifact": "result.md", "artifact_digest": "2" * 64,
        "fragments": [],
        "entities": [{"id": "entity:module:mod-alpha@1.0.0", "class": "Entity", "kind": "module",
                      "ref": "$.modules[0]", "version": "1.0.0", "digest": MD}],
        "activities": [{"id": "act:S01", "class": "Activity", "step": "S01", "executor": "module",
                        "module": "mod-alpha@1.0.0", "inputs_digest": "4" * 64, "used": [], "generated": []}],
        "agents": [], "edges": [], "gaps": [], "provenance_digest": "8" * 64,
    }
    _w(root, "runs/po_main-0001/run-1/provenance.json", prov)
    if ambiguous:
        spec2 = copy.deepcopy(spec)
        spec2["id"] = "spec-2"
        spec2["references"] = [{"kind": "asset", "ref": "tone", "digest": AD}]
        _w(root, "specs/spec-2.json", spec2)
    if broken:
        badref = _recipe("rcp-bad", mods=[{"id": MOD, "digest": "zz"}])
        _w(root, "recipes/rcp-bad.json", badref)
        _w(root, "recipes/broken.json", {"schema": "nf-recipe/1", "refs": {"modules": [{"id": MOD}]}, "output_presets": []})
        _w(root, "recipes/weird.json", {"schema": "something-else", "id": "w1", "refs": {"modules": [{"id": MOD}]}})
        _w(root, "recipes/badjson.json", "{ not json")
    return {"root": root, "spec": spec, "graph": graph, "tpl": tpl, "SD": SD, "GD": GD, "TD": TD,
            "recipe": recipe, "RD": RD, "beta": beta, "BD": BD, "plain": plain, "PD": PD, "order": order}


def _find(rep: dict, kind: str, ident: str, revision=None):
    for a in rep["affected"]:
        if a["kind"] == kind and a["id"] == ident and (revision is None or a["revision"] == revision):
            return a
    return None


def _truth(rep: dict) -> None:
    _validate("nf-reference-impact", rep)
    assert set(rep["unresolved"][0].keys()) >= {"source_kind", "path", "raw", "reason", "fix", "possible_missing"} if rep["unresolved"] else True
    keys = {(a["kind"], a["id"], a["revision"]) for a in rep["affected"]}
    assert len(keys) == len(rep["affected"]), "affected 必须按 kind+id+revision 去重"
    assert rep["summary"]["affected_objects"] == len(rep["affected"])
    assert rep["summary"]["locations"] == sum(a["locations_count"] for a in rep["affected"])
    assert rep["summary"]["locations"] == sum(len(a["locations"]) for a in rep["affected"])
    by = {}
    for a in rep["affected"]:
        by[a["kind"]] = by.get(a["kind"], 0) + 1
    assert rep["summary"]["by_kind"] == by
    assert rep["summary"]["unresolved"] == len(rep["unresolved"])
    for a in rep["affected"]:
        assert a["locations_count"] == len(a["locations"]) and a["locations_count"] >= 1
        assert len(a["source_digest"]) == 64 and len(a["evidence_digest"]) == 64
        for loc in a["locations"]:
            assert loc["path"] and loc["json_pointer"].startswith("/") and loc["via"]
            assert loc["relation"] in ("direct", "transitive")
            assert len(loc["source_digest"]) == 64 and len(loc["evidence_digest"]) == 64
            if loc["relation"] == "transitive":
                assert loc["through"]["kind"] and isinstance(loc["through"]["id"], str)
            assert loc["address_kind"] == ("v6_07" if loc["address"] else "path_fallback")
            assert loc["locator"] and len(loc["evidence_digest"]) == 64
            assert "raw" not in loc and "jump" not in loc
            ev = {k: loc[k] for k in ("path", "json_pointer", "via", "value", "relation", "through", "file", "source_digest")}
            ev.update({"schema": "nf-reference-evidence/1", "target": {k: rep["target"][k] for k in ("kind", "id", "version", "digest", "scope")},
                       "source_kind": a["kind"], "source_id": a["id"], "source_revision": a["revision"]})
            assert digest(ev) == loc["evidence_digest"], (a["kind"], a["id"], loc["path"])
        evset = {"schema": "nf-reference-affected-evidence/1", "kind": a["kind"], "id": a["id"],
                 "revision": a["revision"], "source_digest": a["source_digest"],
                 "locations": [l["evidence_digest"] for l in a["locations"]]}
        assert digest(evset) == a["evidence_digest"]
    body = {k: v for k, v in rep.items() if k not in ("report_digest", "generated_at")}
    assert digest(body) == rep["report_digest"]
    assert rep["index"]["stale"] is False and len(rep["index"]["index_digest"]) == 64


# ------------------------------------------------------------------ S1/S2


def test_s1_report_schema_counts_dedupe_evidence_and_digest(tmp_path, core) -> None:
    s = _setup(tmp_path)
    rep = _core_ok(core, "reference-impact", {"root": str(s["root"]), "target": {"kind": "module", "id": MOD}, "at": AT})
    _truth(rep)
    assert rep["schema"] == "nf-reference-impact/1" and rep["target"]["kind"] == "module" and rep["target"]["id"] == MOD
    assert rep["generated_at"] == AT, "at 只回显到 generated_at，不进 report_digest"
    test_rep = _core_ok(core, "reference-impact", {"root": str(s["root"]), "target": {"kind": "module", "id": MOD}, "at": AT2})
    assert test_rep["report_digest"] == rep["report_digest"], "同输入同 report_digest（与时间无关）"
    assert test_rep["generated_at"] == AT2 and test_rep != rep
    # 核心 schema 自检（jsonschema 与 core validate 同 schema）
    _validate("nf-reference-impact", rep)
    # 同对象多处引用合并 locations 不重复计数
    wb = _find(rep, "workbench", "cwb_0123456789abcdef", 1)
    assert wb is not None and wb["locations_count"] >= 2
    paths = {l["path"] for l in wb["locations"]}
    assert any(p.startswith("selection.modules") for p in paths) and any(p.startswith("derived_from.selected_modules") for p in paths)
    # 旧 revision 引用照样列出；head 的新版本不受影响
    old_r1 = _find(rep, "order", "po_old-0001", 1)
    assert old_r1 is not None and old_r1["is_current"] is False
    assert _find(rep, "order", "po_old-0001", 2) is None, "head r2 的 recipe 不引用 module"
    old_locs = old_r1["locations"]
    assert old_locs[0]["relation"] == "transitive" and old_locs[0]["through"]["kind"] == "recipe"
    assert old_locs[0]["file"] == "orders/revisions/po_old-0001/r1.json"
    # 转导链：order→recipe→module、migration→recipe、induction→template/spec/graph/recipe
    main = _find(rep, "order", "po_main-0001", 1)
    assert main is not None and any(l["via"] == "order_recipe_ref" and l["relation"] == "transitive" for l in main["locations"])
    assert main["is_current"] is True and main["state"] == "released"
    assert _find(rep, "migration", "rmg_0123456789abcdef") is not None
    assert _find(rep, "induction", "rind_0123456789abcdef") is not None
    # 各真实来源：lock / compat / draft / docs / provenance / template(内嵌 spec/pipeline) / graph / spec
    for kind, ident in [("lock", "f" * 64), ("compat", "ccp_0123456789abcdef"),
                        ("domain_pack_draft", "dpd_0123456789abcdef"), ("document", "doc-1"),
                        ("document", "doc-refs-1"), ("provenance", "8" * 64), ("graph", "graph-1"),
                        ("spec", "spec-1"), ("template", "tpl-1"), ("recipe", "rcp-1"), ("recipe", "rcp-beta")]:
        assert _find(rep, kind, ident) is not None, (kind, ident)
    tpl = _find(rep, "template", "tpl-1")
    assert tpl["locations_count"] >= 2, "模板内嵌 spec.json/pipeline.json 的引用也计入"
    assert any(l["file"].endswith("spec.json") for l in tpl["locations"])
    assert any(l["file"].endswith("pipeline.json") for l in tpl["locations"])
    # 不误报：不直接引用 module 的 recipe 只能经由其引用的受影响 graph/spec 转导，不能有 direct 位置
    plain = _find(rep, "recipe", "rcp-plain")
    assert plain is not None and all(l["relation"] == "transitive" for l in plain["locations"])
    # coverage 诚实
    cov = rep["coverage"]
    assert cov["scope"] == "data_root" and cov["complete"] is True and cov["failures"] == [] and cov["unsupported_shapes"] == []
    assert cov["scanned_by_kind"]["orders"] == 2 and cov["scanned_by_kind"]["order_revisions"] == 1
    assert cov["scanned_by_kind"]["recipes"] == 3 and cov["scanned_by_kind"]["specs"] == 1
    for k in ("orders", "order_revisions", "recipes", "templates", "template_files", "specs", "graphs", "workbenches",
              "compat_reports", "locks", "recipe_migrations", "inductions", "domain_pack_drafts", "domain_packs",
              "documents", "docs_refs", "iade_workspace", "provenance", "run_locks"):
        assert k in cov["scanned_by_kind"], k
    assert "repro_bundles" in cov["not_scanned_kinds"] and "community_repo" in cov["not_scanned_kinds"]
    # 目标 address 用 V6-07（module+nofixed version）
    assert rep["target"]["address"] == "nf://module/mod-alpha"
    # 每个 order location 有 V6-07 address+locator（可跳）
    for a in rep["affected"]:
        if a["kind"] == "order":
            assert a["address"] == "nf://order/po_main-0001@1" or a["address"] == "nf://order/po_old-0001@1"
            for l in a["locations"]:
                assert l["address_kind"] == "v6_07" and l["locator"].startswith(a["address"] + "#/")
                assert l["address"] == a["address"]
    # 报告只读：不写盘
    before = _tree(s["root"])
    _core_ok(core, "reference-impact", {"root": str(s["root"]), "target": {"kind": "module", "id": MOD}})
    assert _tree(s["root"]) == before


def test_s2_version_scope_and_asset_key_vs_digest(tmp_path, core) -> None:
    s = _setup(tmp_path)
    root = str(s["root"])
    full = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "module", "id": MOD}})
    assert _find(full, "recipe", "rcp-1") is not None and _find(full, "recipe", "rcp-beta") is not None
    v1 = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "module", "id": MOD, "version": "1.0.0"}})
    v2 = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "module", "id": MOD, "version": "2.0.0"}})
    _truth(v1); _truth(v2)
    r1v = _find(v1, "recipe", "rcp-1")
    assert r1v is not None and any(l["path"].startswith("refs.modules") and l["relation"] == "direct" for l in r1v["locations"])
    bv = _find(v1, "recipe", "rcp-beta")
    assert bv is None or not any(l["path"].startswith("refs.modules") and l["relation"] == "direct" for l in bv["locations"]), "v1 口径下 rcp-beta 的 module@2.0.0 直接引用不匹配（至多经 graph/spec 转导）"
    r2v = _find(v2, "recipe", "rcp-beta")
    assert r2v is not None and any(l["path"].startswith("refs.modules") and l["relation"] == "direct" for l in r2v["locations"])
    assert _find(v2, "recipe", "rcp-1") is None
    assert v1["report_digest"] != v2["report_digest"]
    assert v2["target"]["version"] == "2.0.0" and v2["target"]["address"] == "nf://module/mod-alpha@2.0.0"
    # asset 按 key（pack:key 归一）与纯 digest 两个口径
    by_key = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "asset", "id": "tone"}})
    by_full = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "asset", "id": "pack-x:tone"}})
    by_digest = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "asset", "digest": AD}})
    assert by_key["report_digest"] == by_full["report_digest"], "asset pack:key 与 key 归一后同报告"
    _truth(by_key); _truth(by_digest)
    wbk = _find(by_key, "workbench", "cwb_0123456789abcdef")
    assert wbk is not None and wbk["locations_count"] >= 2, "selection + derived_from 两处"
    assert _find(by_key, "domain_pack_draft", "dpd_0123456789abcdef") is not None
    assert _find(by_key, "recipe", "rcp-1") is not None and _find(by_key, "lock", "f" * 64) is not None
    assert _find(by_digest, "recipe", "rcp-1") is not None and _find(by_digest, "compat", "ccp_0123456789abcdef") is not None
    assert _find(by_digest, "workbench", "cwb_0123456789abcdef") is None, "无 digest 的 selection 引用不能冒充 digest 命中"
    assert _find(by_digest, "domain_pack_draft", "dpd_0123456789abcdef") is None
    assert by_key["target"]["address"] == "nf://asset/tone"


def test_s2_template_and_constraint_scope(tmp_path, core) -> None:
    s = _setup(tmp_path)
    root = str(s["root"])
    tpl = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "template", "id": "tpl-1"}})
    _truth(tpl)
    for kind, ident in [("document", "doc-1"), ("domain_pack_draft", "dpd_0123456789abcdef"),
                        ("induction", "rind_0123456789abcdef"), ("recipe", "rcp-1"), ("order", "po_main-0001")]:
        assert _find(tpl, kind, ident) is not None, (kind, ident)
    rcp_tpl = _find(tpl, "recipe", "rcp-1")
    assert any(l["via"] == "pack_tree_matches_template" and l["path"] == "refs.pack.tree" for l in rcp_tpl["locations"])
    assert tpl["target"]["address"] is None, "V6-07 顶层 kind 不含 template，不冒充地址"
    for a in tpl["affected"]:
        if a["kind"] not in ("order", "document"):
            assert all(l["address_kind"] == "path_fallback" and l["locator"].startswith("path:") for l in a["locations"])
    # constraint：作用域 spec-1，acceptance A-01
    con = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "constraint", "id": "A-01", "scope": "spec-1"}})
    _truth(con)
    spec_a = _find(con, "spec", "spec-1")
    assert spec_a is not None and spec_a["locations_count"] == 2
    vias = {l["via"] for l in spec_a["locations"]}
    assert vias == {"constraint_acceptance_def", "slot_acceptance_ref"}
    assert _find(con, "template", "tpl-1") is not None, "模板内嵌 spec.json 也定义/引用同一 acceptance"
    assert _find(con, "recipe", "rcp-1") is not None
    assert _find(con, "order", "po_main-0001") is not None, "recipe→order 转导"
    assert con["target"]["scope"] == "spec-1"
    # 内联约束：constraints/0 与 slots/SLT-01/constraints/0（spec-1 的 slot 无 constraints，故只查顶层）
    inline = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "constraint", "id": "constraints/0", "scope": "spec-1"}})
    _truth(inline)
    assert _find(inline, "spec", "spec-1") is not None and _find(inline, "recipe", "rcp-1") is not None
    # 无需 scope 且唯一：自动解析为 spec-1，同报告 digest
    auto = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "constraint", "id": "A-01"}})
    assert auto["report_digest"] == con["report_digest"] and auto["target"]["scope"] == "spec-1"
    # 同名不同 scope 不混淆
    s2 = _setup(tmp_path / "amb", ambiguous=True)
    _core_err(core, "reference-impact", {"root": str(s2["root"]), "target": {"kind": "constraint", "id": "A-01"}}, "NF-REF-003")
    sc1 = _core_ok(core, "reference-impact", {"root": str(s2["root"]), "target": {"kind": "constraint", "id": "A-01", "scope": "spec-1"}})
    assert _find(sc1, "spec", "spec-1") is not None and _find(sc1, "spec", "spec-2") is None, "scope 不同的同名 acceptance 不混"
    sc2 = _core_ok(core, "reference-impact", {"root": str(s2["root"]), "target": {"kind": "constraint", "id": "A-01", "scope": "spec-2"}})
    assert _find(sc2, "spec", "spec-2") is not None and _find(sc2, "spec", "spec-1") is None
    assert _find(sc1, "order", "po_main-0001") is not None
    # 不存在的 acceptance → 无 affected + unresolved target_not_found
    nf = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "constraint", "id": "A-99", "scope": "spec-1"}})
    assert nf["affected"] == [] and any(u["reason"] == "target_not_found" for u in nf["unresolved"])


def test_s2_unresolved_missing_source_bad_shape_bad_digest_unknown_and_failures(tmp_path, core) -> None:
    s = _setup(tmp_path, broken=True)
    rep = _core_ok(core, "reference-impact", {"root": str(s["root"]), "target": {"kind": "module", "id": MOD}})
    _truth(rep)
    cov = rep["coverage"]
    assert cov["complete"] is False
    assert any(f["file"] == "recipes/badjson.json" and f["reason"] == "unreadable_json" for f in cov["failures"])
    assert any(u["file"] == "recipes/weird.json" and u["reason"] == "unknown_shape" for u in cov["unsupported_shapes"])
    reasons = {(u["source_kind"], u["path"], u["reason"]) for u in rep["unresolved"]}
    # 无来源引用：recipe 缺 id，但 refs.modules[0] 指向 target —— 不静默、不入 clean affected
    ms = [u for u in rep["unresolved"] if u["reason"] == "missing_source"]
    assert ms and any(u["source_kind"] == "recipe" and u["source_id"] is None and u["path"] == "refs.modules[0]"
                      and u["raw"].get("id") == MOD and u["possible_missing"] is True for u in ms), ms
    assert all(a["id"] for a in rep["affected"]), "缺源对象不得列入 clean affected"
    assert not any(a["id"] == "broken" for a in rep["affected"])
    # 坏 digest → extra unresolved bad_digest（只记 path/raw 不丢）
    bad = [u for u in rep["unresolved"] if u["reason"] == "bad_digest"]
    assert bad and any(u["source_id"] == "rcp-bad" and u["path"] == "refs.modules[0]" and u["raw"]["digest"] == "zz" for u in bad), bad
    # 未知 shape → unknown_shape + unsupported_shapes（不算无影响）
    assert any(u["source_kind"] == "recipe" and u["reason"] == "unknown_shape" and u["file"] == "recipes/weird.json" for u in rep["unresolved"])
    # 读不了的文件 → unreadable_file + failures
    assert any(u["file"] == "recipes/badjson.json" and u["reason"] == "unreadable_file" for u in rep["unresolved"])
    assert rep["summary"]["possible_missing"] == rep["summary"]["unresolved"] == len(rep["unresolved"]) >= 4
    # 正常引用仍可回答（坏文件不阻断 clean 报告）
    assert _find(rep, "recipe", "rcp-1") is not None and _find(rep, "order", "po_main-0001") is not None
    # 空 root：明说 scope 与 0，不虚报；module 无本地库不虚报 target_not_found
    empty = tmp_path / "empty"
    empty.mkdir()
    z = _core_ok(core, "reference-impact", {"root": str(empty), "target": {"kind": "module", "id": "mod-nope"}})
    _truth(z)
    assert z["affected"] == [] and z["summary"]["affected_objects"] == 0 and z["unresolved"] == []
    assert z["coverage"]["scope"] == "data_root" and len(z["coverage"]["scanned_kinds"]) == 26  # + V6-21 object_types/object_instances (2)
    assert all(v == 0 for v in z["coverage"]["scanned_by_kind"].values())
    assert z["coverage"]["not_scanned_kinds"] and z["coverage"]["complete"] is True
    # 本库可查的 target 缺失 → unresolved target_not_found（不是“无影响”）
    t = _core_ok(core, "reference-impact", {"root": str(s["root"]), "target": {"kind": "recipe", "id": "rcp-nope"}})
    assert t["affected"] == [] and any(u["reason"] == "target_not_found" and u["source_kind"] == "target" for u in t["unresolved"])
    # bad target kind/缺 id → NF-REF-001 exit 1
    _core_err(core, "reference-impact", {"root": str(s["root"]), "target": {"kind": "bogus", "id": "x"}}, "NF-REF-001")
    _core_err(core, "reference-impact", {"root": str(s["root"]), "target": {"kind": "module"}}, "NF-REF-001")
    _core_err(core, "reference-impact", {"root": str(tmp_path / "no-such-root"), "target": {"kind": "module", "id": MOD}}, "NF-REF-007")


# ------------------------------------------------------------------ S3 save / verify / locate


def test_s3_save_readonly_confirm_escape_idempotent_lock_and_tamper_stale(tmp_path, core) -> None:
    s = _setup(tmp_path)
    root = s["root"]
    rep = _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "module", "id": MOD}})
    rid = "ref_" + rep["report_digest"][:16]
    # 缺 confirm → NF-REF-006 零写盘
    _core_err(core, "reference-impact-save", {"root": str(root), "target": {"kind": "module", "id": MOD}} , "NF-REF-006")
    assert not (root / "reference-reports").exists()
    # out_path 越界 → NF-REF-011 零写盘（root 外/绝对/..）
    for bad in ("../evil.json", "reference-reports/../../evil.json", "/abs.json", "C:/abs.json", "a\\b.json"):
        _core_err(core, "reference-impact-save", {"root": str(root), "target": {"kind": "module", "id": MOD}, "confirm": True, "out_path": bad}, "NF-REF-011")
    assert not (tmp_path / "evil.json").exists()
    src_before = _tree(root)
    # 成功保存
    saved = _core_ok(core, "reference-impact-save", {"root": str(root), "target": {"kind": "module", "id": MOD}, "confirm": True, "at": AT})
    _validate("nf-reference-impact-saved", saved)
    assert saved["report_id"] == rid and saved["report_digest"] == rep["report_digest"] and saved["already_saved"] is False
    saved_path = root / "reference-reports" / (rid + ".json")
    assert saved_path.is_file() and saved["saved"]["path"] == "reference-reports/" + rid + ".json"
    raw = saved_path.read_bytes()
    assert len(raw) == saved["saved"]["bytes"] and hashlib.sha256(raw).hexdigest() == saved["saved"]["sha256"]
    disk = json.loads(raw.decode("utf-8"))
    assert disk["report_digest"] == rep["report_digest"]
    body = {k: v for k, v in disk.items() if k not in ("report_digest", "generated_at")}
    assert digest(body) == disk["report_digest"], "保存文件 digest 可复算"
    assert {k: v for k, v in disk.items() if k != "generated_at"} == {k: v for k, v in rep.items() if k != "generated_at"}
    # 保存不改任何源对象
    after = _tree(root)
    src_after = {k: v for k, v in after.items() if not k.startswith("reference-reports/")}
    assert src_after == src_before and all(not k.endswith(".lock") for k in after)
    # 幂等 already_saved
    again = _core_ok(core, "reference-impact-save", {"root": str(root), "target": {"kind": "module", "id": MOD}, "confirm": True})
    assert again["already_saved"] is True and again["report_digest"] == rep["report_digest"]
    assert saved_path.read_bytes() == raw
    # 已有不同内容 → NF-REF-008，原文件不动
    tampered = json.loads(raw.decode("utf-8"))
    tampered["report_digest"] = "0" * 64
    saved_path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    _core_err(core, "reference-impact-save", {"root": str(root), "target": {"kind": "module", "id": MOD}, "confirm": True}, "NF-REF-008")
    assert saved_path.read_text(encoding="utf-8").startswith("{\"")
    # 被篡改的报告 → verify failed（digest_match=false, NF-REF-005）
    tv = _core_ok(core, "reference-impact-verify", {"root": str(root), "report_id": rid})
    _validate("nf-reference-impact-verify", tv)
    assert tv["ok"] is False and tv["verdict"] == "failed" and tv["digest_match"] is False and tv["stale"] is False
    assert any(i["code"] == "NF-REF-005" for i in tv["issues"])
    assert tv["current"]["schema"] == "nf-reference-impact/1" and tv["current"]["report_digest"] == rep["report_digest"]
    saved_path.write_bytes(raw)
    v = _core_ok(core, "reference-impact-verify", {"root": str(root), "report_id": rid})
    assert v["ok"] is True and v["verdict"] == "verified" and v["digest_match"] is True and v["stale"] is False
    assert v["current"]["report_digest"] == rep["report_digest"] and v["issues"] == []
    # 数据变 → stale，不返回旧“无影响”结论
    rp = root / "recipes" / "rcp-1.json"
    d = json.loads(rp.read_text(encoding="utf-8"))
    d["title"] = "R changed after save"
    rp.write_bytes(canonical_bytes(d))
    sv = _core_ok(core, "reference-impact-verify", {"root": str(root), "report_id": rid})
    _validate("nf-reference-impact-verify", sv)
    assert sv["ok"] is False and sv["verdict"] == "stale" and sv["stale"] is True and sv["digest_match"] is True
    assert sv["saved_index_digest"] != sv["current_index_digest"]
    assert any(i["code"] == "NF-REF-013" for i in sv["issues"])
    fresh = _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "module", "id": MOD}})
    assert sv["current"]["report_digest"] == fresh["report_digest"] and sv["current"]["index"]["index_digest"] == fresh["index"]["index_digest"]
    assert sv["current"]["report_digest"] != rep["report_digest"]
    # 不存在的 report_id → NF-REF-004
    _core_err(core, "reference-impact-verify", {"root": str(root), "report_id": "ref_ffffffffffffffff"}, "NF-REF-004")
    # 并发锁：同 report_id 锁已存在 → NF-REF-009（release 后重跑 root）
    rid2 = "ref_" + fresh["report_digest"][:16]
    lock = root / "reference-reports" / (rid2 + ".lock")
    lock.write_text("{}", encoding="utf-8")
    _core_err(core, "reference-impact-save", {"root": str(root), "target": {"kind": "module", "id": MOD}, "confirm": True}, "NF-REF-009")
    lock.unlink()
    # 写失败（目标是已有目录 → rename 失败）→ NF-REF-010 且清理临时文件
    target_dir = root / "reference-reports" / "dir-target"
    target_dir.mkdir(parents=True, exist_ok=True)
    _core_err(core, "reference-impact-save", {"root": str(root), "target": {"kind": "module", "id": MOD}, "confirm": True, "out_path": "reference-reports/dir-target"}, "NF-REF-010")
    leaks = [p.name for p in (root / "reference-reports").iterdir() if ".tmp-" in p.name]
    assert leaks == [], leaks
    # 指定 out_path（root 内相对）成功
    alt = _core_ok(core, "reference-impact-save", {"root": str(root), "target": {"kind": "asset", "id": "tone"}, "confirm": True, "out_path": "reference-reports/tone.json"})
    assert alt["saved"]["path"] == "reference-reports/tone.json" and (root / "reference-reports" / "tone.json").is_file()
    assert alt["report_id"] == "ref_" + alt["report_digest"][:16]


def test_s3_locate_v607_order_document_path_pointer_and_errors(tmp_path, core) -> None:
    s = _setup(tmp_path)
    root = str(s["root"])
    rep = _core_ok(core, "reference-impact", {"root": root, "target": {"kind": "module", "id": MOD}})
    main = _find(rep, "order", "po_main-0001", 1)
    loc = main["locations"][0]
    assert loc["address"] == "nf://order/po_main-0001@1" and loc["locator"] == loc["address"] + "#" + loc["json_pointer"]
    lr = _core_ok(core, "reference-impact-locate", {"root": root, "locator": loc["locator"]})
    _validate("nf-reference-location", lr)
    assert lr["ok"] is True and lr["source_kind"] == "order" and lr["source_id"] == "po_main-0001"
    assert lr["source_revision"] == 1 and lr["file"] == "orders/po_main-0001.json" and lr["json_pointer"] == "/recipe"
    assert lr["value"]["id"] == "rcp-1" and lr["value_digest"] == digest(lr["value"])
    assert lr["address_kind"] == "v6_07" and lr["address"] == "nf://order/po_main-0001@1"
    # 也可由报告 location 对象直接定位
    lr2 = _core_ok(core, "reference-impact-locate", {"root": root, "location": loc})
    assert lr2["ok"] is True and lr2["value"] == lr["value"]
    # 旧 revision 的 order pin 命中 revisions 快照；不存在的 pin 不回退 head
    old = _find(rep, "order", "po_old-0001", 1)
    lr_old = _core_ok(core, "reference-impact-locate", {"root": root, "locator": old["locations"][0]["locator"]})
    assert lr_old["ok"] is True and lr_old["file"] == "orders/revisions/po_old-0001/r1.json" and lr_old["value"]["id"] == "rcp-1"
    miss_pin = _core_ok(core, "reference-impact-locate", {"root": root, "locator": "nf://order/po_old-0001@3#/recipe"})
    assert miss_pin["ok"] is False and miss_pin["issues"][0]["code"] == "NF-REF-012"
    # unpinned order 指向 head（revision 2）
    head = _core_ok(core, "reference-impact-locate", {"root": root, "locator": "nf://order/po_old-0001#/recipe"})
    assert head["ok"] is True and head["value"]["id"] == "rcp-plain" and head["source_revision"] == 2
    # document：V6-07 地址 + metadata.refs JSON Pointer
    doc_aff = _find(rep, "document", "doc-1")
    dl = doc_aff["locations"][0]
    assert dl["address"] == "nf://document/doc-1" and dl["locator"].startswith("nf://document/doc-1#/metadata/refs/")
    dr = _core_ok(core, "reference-impact-locate", {"root": root, "locator": dl["locator"]})
    assert dr["ok"] is True and dr["file"] == "documents/doc-1.json" and dr["value"]["id"] == MOD
    # path: fallback（非 V6-07 源 kind）：定位 recipe 字段值
    rec = _find(rep, "recipe", "rcp-1")
    rl = rec["locations"][0]
    assert rl["address"] is None and rl["address_kind"] == "path_fallback" and rl["locator"] == "path:recipes/rcp-1.json#/refs/modules/0"
    rr = _core_ok(core, "reference-impact-locate", {"root": root, "locator": rl["locator"]})
    assert rr["ok"] is True and rr["value"]["id"] == MOD and rr["value_digest"] == digest(rr["value"])
    assert rr["jump"]["kind"] == "recipe" and rr["jump"]["file"] == "recipes/rcp-1.json"
    # 错误：pointer 不存在 / 文件不存在 / 越界 / kind 无文件位置 / 非法地址 → ok=false + NF-REF-012 可读 message/fix
    for bad in ("path:recipes/rcp-1.json#/refs/modules/99", "path:recipes/nope.json#/x", "path:../outside.json#/a",
                "nf://module/mod-alpha@1.0.0#/x", "nf://order/po_main-0001@9#/recipe", "bogus-locator"):
        er = _core_ok(core, "reference-impact-locate", {"root": root, "locator": bad})
        _validate("nf-reference-location", er)
        assert er["ok"] is False and er["issues"] and er["issues"][0]["code"] == "NF-REF-012", (bad, er)
        assert er["issues"][0]["message"] and er["issues"][0]["fix"]
    # locate 只读
    before = _tree(s["root"])
    _core_ok(core, "reference-impact-locate", {"root": root, "locator": loc["locator"]})
    assert _tree(s["root"]) == before


# ------------------------------------------------------------------ S4 three faces + consent


def test_s4_cli_core_mcp_same_digest_and_consent_capability(tmp_path, core, monkeypatch) -> None:
    src = str(REPO / "desktop" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    from core import mcp_ingress as ing
    from core import mcp_ops

    def mcp_rt():
        gate = ing.Ingress({"require_consent_for_effects": True}, side_effects=dict(mcp_ops.SIDE_EFFECTS))
        return mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)

    def mcp_call(rt, name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta:
            params["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})

    s = _setup(tmp_path)
    root = s["root"]
    rt = mcp_rt()
    tools = {t["name"] for t in rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})["result"]["tools"]}
    assert {"reference-impact", "reference-impact-verify", "reference-impact-locate", "reference-impact-save"} <= tools
    target = {"kind": "module", "id": MOD}
    core_rep = _core_ok(core, "reference-impact", {"root": str(root), "target": target})
    cli_rep = _cli_ok("refs", "who-uses", "module:" + MOD, "--root", str(root))
    env = mcp_call(rt, "reference-impact", {"root": str(root), "target": target})
    assert "result" in env, env
    mcp_rep = env["result"]["structuredContent"]
    assert core_rep["report_digest"] == cli_rep["report_digest"] == mcp_rep["report_digest"]
    assert core_rep == cli_rep == mcp_rep, "三面同报告（同 digest/同数量/同列表）"
    # CLI --kind/--id/--version/--digest/--scope 与 core 同 digest
    c2 = _cli_ok("refs", "who-uses", "--kind", "asset", "--digest", AD, "--root", str(root))
    k2 = _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "asset", "digest": AD}})
    assert c2 == k2
    c3 = _cli_ok("refs", "who-uses", "--kind", "constraint", "--id", "A-01", "--scope", "spec-1", "--root", str(root))
    k3 = _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "constraint", "id": "A-01", "scope": "spec-1"}})
    assert c3 == k3 and c3["report_digest"] == k3["report_digest"]
    env_bad = _cli_env("refs", "who-uses", "bogus:x", "--root", str(root))
    assert env_bad.envelope()["ok"] is False and env_bad.envelope()["error"]["code"] == "NF-REF-001"
    # 只读面：MCP reference-impact / nf_op 放行；CLI 只读命令不写盘
    before = _tree(root)
    nfop = mcp_call(rt, "nf_op", {"op": "reference-impact", "payload": {"root": str(root), "target": target}})
    assert "result" in nfop, nfop
    body = nfop["result"]["structuredContent"]
    assert body["ok"] is True and body["result"]["report_digest"] == core_rep["report_digest"]
    # locate/verify via CLI == core（Rust 同源，跨面同 digest 的结构一致）
    locator = _find(core_rep, "recipe", "rcp-1")["locations"][0]["locator"]
    cli_loc = _cli_ok("refs", "locate", locator, "--root", str(root))
    core_loc = _core_ok(core, "reference-impact-locate", {"root": str(root), "locator": locator})
    assert cli_loc == core_loc and cli_loc["ok"] is True
    mcp_loc = mcp_call(rt, "reference-impact-locate", {"root": str(root), "locator": locator})["result"]["structuredContent"]
    assert mcp_loc == core_loc
    assert _tree(root) == before, "只读查询/定位不写任何对象"
    # 写面 reference-impact-save：无 consent → 拒；有 consent 无 grant → 拒；有 grant+consent → 成功
    write_args = {"root": str(root), "target": target, "confirm": True, "at": AT}
    r1 = mcp_call(rt, "reference-impact-save", write_args)
    assert "error" in r1, r1
    assert not (root / "reference-reports").exists(), "无 consent 必须零写"
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    r2 = mcp_call(rt, "reference-impact-save", write_args, meta={"consent": True})
    assert "error" in r2, r2
    assert not (root / "reference-reports").exists(), "无 capability grant 必须零写"
    grant = tmp_path / "grant.json"
    grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "s-1",
                                 "actor": {"kind": "human", "id": "author"}, "granted": ["edit"], "denied": []}), encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    r3 = mcp_call(rt, "reference-impact-save", write_args, meta={"consent": True})
    assert "result" in r3, r3
    saved = r3["result"]["structuredContent"]
    _validate("nf-reference-impact-saved", saved)
    assert saved["report_digest"] == core_rep["report_digest"] and saved["report_id"] == "ref_" + core_rep["report_digest"][:16]
    # CLI save 同 root 幂等 + 同 report_id/digest
    cli_saved = _cli_ok("refs", "save", "module:" + MOD, "--root", str(root), "--confirm")
    assert cli_saved["report_id"] == saved["report_id"] and cli_saved["report_digest"] == saved["report_digest"]
    assert cli_saved["already_saved"] is True
    # CLI verify == core verify == MCP verify
    cli_v = _cli_ok("refs", "verify", saved["report_id"], "--root", str(root))
    core_v = _core_ok(core, "reference-impact-verify", {"root": str(root), "report_id": saved["report_id"]})
    mcp_v = mcp_call(rt, "reference-impact-verify", {"root": str(root), "report_id": saved["report_id"]})["result"]["structuredContent"]
    assert cli_v == core_v == mcp_v and cli_v["verdict"] == "verified"
    _validate("nf-reference-impact-verify", cli_v)
    # CLI save 缺 --confirm → NF-REF-006
    env_nc = _cli_env("refs", "save", "module:" + MOD, "--root", str(root))
    assert env_nc.envelope()["ok"] is False and env_nc.envelope()["error"]["code"] == "NF-REF-006"
    # 人类可读输出含「谁在用」/路径/计数
    human = run_cli("refs", "who-uses", "module:" + MOD, "--root", str(root))
    assert human.returncode == 0 and "谁在用" in human.stdout and "report_digest=" in human.stdout and "覆盖 scope=" in human.stdout


# ------------------------------------------------------------------ S5 perf / concurrency


def test_s5_perf_1000_objects_5000_edges_p95_and_stable_order(tmp_path, core) -> None:
    root = tmp_path / "root"
    (root / "recipes").mkdir(parents=True)
    spec_d = "1" * 64
    graph_d = "1" * 64
    for i in range(1000):
        mods = [{"id": MOD, "version": "1.0.0", "digest": MD} for _ in range(5)]
        rec = {"schema": "nf-recipe/1", "id": "rcp-perf-" + str(i).zfill(4), "version": "1.0.0", "title": "P" + str(i),
               "form": "md", "refs": {"pack": {"id": "pack-x", "version": "1.0.0", "tree": TREE},
                                     "graph": {"id": "graph-1", "version": "1.0.0", "digest": graph_d},
                                     "spec": {"id": "spec-1", "version": "1.0.0", "digest": spec_d},
                                     "modules": mods, "assets": []},
               "output_presets": ["md-default"]}
        (root / "recipes" / ("rcp-perf-" + str(i).zfill(4) + ".json")).write_bytes(canonical_bytes(rec))
    env = _core(core, "reference-impact", {"root": str(root), "target": {"kind": "module", "id": MOD}})
    assert env["ok"] is True and env["exit"] == 0
    rep = env["result"]
    _validate("nf-reference-impact", rep)
    assert rep["index"]["objects_scanned"] == 1000 and rep["index"]["edges_scanned"] >= 5000
    assert rep["summary"]["affected_objects"] == 1000 and rep["summary"]["locations"] == 5000
    ids = [a["id"] for a in rep["affected"]]
    assert ids == sorted(ids), "结果稳定排序（kind,id,revision）"
    assert all(a["locations_count"] == 5 for a in rep["affected"])
    def p95(xs):
        xs = sorted(xs)
        idx = max(0, min(len(xs) - 1, int(0.95 * len(xs) + 0.999) - 1))
        return xs[idx]
    _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "module", "id": MOD}})
    _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "module", "id": MOD}})
    samples = []
    for _ in range(12):
        t0 = time.perf_counter()
        _core_ok(core, "reference-impact", {"root": str(root), "target": {"kind": "module", "id": MOD}})
        samples.append((time.perf_counter() - t0) * 1000.0)
    print("V6-19 PERF ms: 1000obj_5000edges_p95=%.1f min=%.1f max=%.1f" % (p95(samples), min(samples), max(samples)))
    assert p95(samples) <= 300.0, ("p95", p95(samples))
    assert max(samples) <= 900.0, ("max outlier", max(samples))


def test_s5_legacy_reuse_impact_preserved(tmp_path, core) -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    names = {e["name"] for e in reg["entries"]}
    assert {"reuse-index", "reuse-impact", "reference-impact", "reference-impact-verify",
            "reference-impact-locate", "reference-impact-save"} <= names
    rs = (REPO / "app" / "core" / "src" / "reuse.rs").read_text(encoding="utf-8")
    assert "nf-reuse-index/1" in rs and "nf-reuse-impact/1" in rs and "pub fn reuse_impact_op" in rs
    # 旧 reuse-index（内容 block hash→projects）仍可调用，不混入 nf-reference-impact 计数
    sdir = json.loads((REPO / "app" / "fixtures" / "schema" / "valid" / "nf-sdir" / "basic.json").read_text(encoding="utf-8"))
    old = _core_ok(core, "reuse-index", {"projects": [{"id": "p1", "sdir": sdir}]})
    assert old.get("schema") == "nf-reuse-index/1", old
    changed = [b["hash"] for b in old.get("blocks", [])][:1] or ["h1"]
    leg = _core_ok(core, "reuse-impact", {"index": old, "changed": changed})
    assert leg.get("schema") == "nf-reuse-impact/1", leg

