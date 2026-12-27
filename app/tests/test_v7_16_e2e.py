"""V7-16 改做法前的影响预演（nf-recipe-change-impact/1）e2e（14 道）。

覆盖 S1–S5：closed schema/夹具/错误码/help；preview 真实扫 orders/组合·变体·路由/产物/样例（无关不列 + 未连订单如实 unresolved）；
零写 + 确定性 digest；样张 before/after diff（recipe 字段 + 产物/样例 preview_only 不伪造新输出）；apply 缺 confirm/reason/by 零写；
显式确认落新 recipe 版本（旧原文保留 + 其它零改 + receipt）+ 落改后可再 preview + 幂等 already；stale/tamper 零写 fail-closed；
目标版本冲突零写；rerun-plan 只列受影响 orders/samples + 命令、非受影响只计数、不写 pending；verify/show/list 完整性 + stale 如实；
CLI JSON/human/stdin/@file；性能/docs §78/方案 §10/回归基线。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import recipe_change_impact as rci  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "recipe-change-impact"
ROOT = FX / "root"
PROP = FX / "proposals"
PROPOSAL = PROP / "rcp-demo.v2.proposal.json"
PATCH = PROP / "rcp-demo.v2.patch.json"
JSONPATCH = PROP / "rcp-demo.v2.jsonpatch.json"
SCHEMA_DIR_RCI = SCHEMA_DIR / "recipe-change-impact"
MAIN_SCHEMA = SCHEMA_DIR_RCI / "nf-recipe-change-impact.schema.json"
APPLY_SCHEMA = SCHEMA_DIR_RCI / "nf-recipe-change-impact-apply.schema.json"
RERUN_SCHEMA = SCHEMA_DIR_RCI / "nf-recipe-change-impact-rerun-plan.schema.json"
VERIFY_SCHEMA = SCHEMA_DIR_RCI / "nf-recipe-change-impact-verify.schema.json"
PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-16_RECIPE_CHANGE_IMPACT_PREVIEW_TOP_BENCHMARK.md"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
AT = "2026-12-19T00:52:00Z"
PROPOSAL_DOC = json.loads(PROPOSAL.read_text(encoding="utf-8"))
PATCH_DOC = json.loads(PATCH.read_text(encoding="utf-8"))
JSONPATCH_DOC = json.loads(JSONPATCH.read_text(encoding="utf-8"))
RCI_CODES = ["NF-RCI-%03d" % i for i in range(1, 9)]


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("recipe-change-impact", "--root", str(root)) if human else ("--json", "recipe-change-impact", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _raises(code: str, fn):
    try:
        fn()
    except AppError as exc:
        assert exc.code == code, (code, exc.code, exc.message)
        assert exc.message and exc.fix
        return exc
    raise AssertionError("expected AppError %s" % code)


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj) -> Path:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _copy(tmp_path: Path, name: str = "root") -> Path:
    target = tmp_path / name
    shutil.copytree(ROOT, target)
    return target


def _schema(path: Path, obj) -> None:
    Draft202012Validator(_read(path)).validate(obj)


def _prev(root: Path, *, doc=None, patch=None, to_version=None, source: str = "inline", from_version=None) -> dict:
    if doc is None and patch is None:
        doc = copy.deepcopy(PROPOSAL_DOC)
    return rci.preview_impact(root, "rcp-demo", from_version=from_version, proposal=copy.deepcopy(doc) if doc is not None else None,
                              patch=copy.deepcopy(patch) if patch is not None else None, to_version=to_version, source=source)


def _apply(root: Path, prev: dict, **kw) -> dict:
    kw.setdefault("confirm", True)
    kw.setdefault("reason", "采用 v2 报告形态（预演审阅通过）")
    kw.setdefault("by", "tester")
    kw.setdefault("at", AT)
    return rci.apply_impact(root, prev, **kw)


def _record_path(root: Path, impact_id: str) -> Path:
    return root / "recipe-change-impacts" / (impact_id + ".json")


def _orders(root: Path) -> dict:
    return {p.stem: _read(p) for p in sorted((root / "orders").glob("*.json"))}


# --------------------------------------------------------------------------- q01
def test_q01_schemas_fixtures_help_and_error_codes():
    for path in (MAIN_SCHEMA, APPLY_SCHEMA, RERUN_SCHEMA, VERIFY_SCHEMA):
        schema = _read(path)
        Draft202012Validator.check_schema(schema)
        assert schema["$id"].startswith("https://ninfenz.dev/app/schema/recipe-change-impact/")
        assert schema["additionalProperties"] is False
        for sub in schema.get("$defs", {}).values():
            if isinstance(sub, dict) and sub.get("type") == "object":
                assert sub.get("additionalProperties") is False, sub
    main = _read(MAIN_SCHEMA)
    assert main["properties"]["schema"]["const"] == "nf-recipe-change-impact/1"
    for key in ("schema", "id", "preview_only", "recipe", "proposal", "proposal_digest", "changed_paths", "affected_orders",
                "affected_dependents", "affected_artifacts", "affected_samples", "unresolved", "sample_diffs", "summary", "impact_digest"):
        assert key in main["required"], key
    assert main["properties"]["preview_only"]["const"] is True
    assert set(main["$defs"]["sampleDiff"]["properties"]["kind"]["enum"]) == {"recipe-fields", "artifact-output", "sample-expected"}
    assert "recompute_after_rerun" in main["$defs"]["diffItem"]["properties"]["change"]["enum"]
    assert _read(APPLY_SCHEMA)["properties"]["schema"]["const"] == "nf-recipe-change-impact-apply/1"
    assert _read(RERUN_SCHEMA)["properties"]["only_affected"]["const"] is True
    assert _read(VERIFY_SCHEMA)["properties"]["schema"]["const"] == "nf-recipe-change-impact-verify/1"
    assert not (SCHEMA_DIR / "nf-recipe-change-impact.schema.json").exists()
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    expected_exit = {"NF-RCI-001": 1, "NF-RCI-002": 1, "NF-RCI-003": 3, "NF-RCI-004": 3,
                     "NF-RCI-005": 2, "NF-RCI-006": 1, "NF-RCI-007": 3, "NF-RCI-008": 3}
    for code in RCI_CODES:
        assert code in CODES, code
        assert CODES[code]["exit"] == expected_exit[code]
        assert CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"]
    assert CODES["NF-RPR-010"]["exit"] == 1 and CODES["NF-RCP-001"]["exit"] == 1
    for name in ("po_demo-a", "po_demo-b", "po_demo-dep", "po_other", "po_demo-oldver"):
        assert (ROOT / "orders" / (name + ".json")).is_file()
    for name in ("rcp-demo.1.0.0.json", "rcp-other.1.0.0.json"):
        assert (ROOT / "recipes" / name).is_file()
    assert (ROOT / "runs" / "0123456789abcdef" / "result.md").is_file()
    assert (ROOT / "recipe-compositions" / "rcpcomp-demo.json").is_file()
    assert (ROOT / "recipe-variants" / "rv_demo.json").is_file()
    assert (ROOT / "conditional-routes" / "cr_demo.json").is_file()
    assert (ROOT / "regression-suites" / "rs_demo.json").is_file()
    for p in (PROPOSAL, PATCH, JSONPATCH, PROP / "invalid-schema.proposal.json", PROP / "invalid-downgrade.patch.json", PROP / "invalid-change-id.patch.json"):
        assert p.is_file(), p
    help_res = run_cli("recipe-change-impact", "--help")
    assert help_res.returncode == 0, help_res.stderr[:500]
    for cmd in ("preview", "show", "list", "apply", "rerun-plan", "verify"):
        assert cmd in help_res.stdout
    for sub in ("preview", "apply", "rerun-plan", "verify"):
        h = run_cli("recipe-change-impact", sub, "--help")
        assert h.returncode == 0, h.stderr[:500]
        assert "usage: nf-app recipe-change-impact " + sub in h.stdout


# --------------------------------------------------------------------------- q02
def test_q02_preview_scans_real_refs_dependents_artifacts_samples_and_excludes_unrelated(tmp_path: Path):
    res = _prev(ROOT)
    _schema(MAIN_SCHEMA, res)
    assert res["schema"] == "nf-recipe-change-impact/1" and res["preview_only"] is True
    assert res["id"] == "rci_" + res["impact_digest"][:16]
    assert digest({k: v for k, v in res.items() if k not in ("id", "impact_digest")}) == res["impact_digest"]
    assert digest(PROPOSAL_DOC) == res["recipe"]["to_digest"] and res["proposal_digest"] == digest(PROPOSAL_DOC)
    assert res["recipe"]["from_version"] == "1.0.0" and res["recipe"]["to_version"] == "2.0.0"
    assert res["recipe"]["from_path"] == "recipes/rcp-demo.1.0.0.json"
    assert res["recipe"]["to_path"] == "recipes/rcp-demo.2.0.0.json"
    orders = _orders(ROOT)
    ids = [o["order_id"] for o in res["affected_orders"]]
    assert ids == ["po_demo-a", "po_demo-b", "po_demo-dep"]
    assert "po_other" not in ids and "po_demo-oldver" not in ids
    for o in res["affected_orders"]:
        assert o["digest"] == digest(orders[o["order_id"]])
        assert o["path"] == f"orders/{o['order_id']}.json" and o["reason"]
        assert o["ref"]["digest"] == res["recipe"]["from_digest"]
        if o["order_id"] in ("po_demo-a", "po_demo-b"):
            assert o["ref"]["pointer"] == "$.recipe"
            assert o["pin_digest_match"] is True and o["reason"].find("digest 均匹配") >= 0
    deps = {d["kind"]: d for d in res["affected_dependents"]}
    assert set(deps) == {"composition", "variant", "route"}
    comp = deps["composition"]
    assert comp["id"] == "rcpcomp-demo" and comp["path"] == "recipe-compositions/rcpcomp-demo.json"
    assert comp["digest"] == digest(_read(ROOT / comp["path"]))
    assert comp["linked_orders"] == [{"order_id": "po_demo-dep", "pointer": "$.tags[0]"}]
    dep_order = next(o for o in res["affected_orders"] if o["order_id"] == "po_demo-dep")
    assert dep_order["ref"]["via_kind"] == "composition" and dep_order["ref"]["via_id"] == "rcpcomp-demo"
    assert dep_order["ref"]["pointer"] == "$.tags[0]"
    assert deps["variant"]["linked_orders"] == [] and deps["route"]["linked_orders"] == []
    unres = {(u["kind"], u["ref"]) for u in res["unresolved"]}
    assert ("dependent_order_link", "variant:rv_demo") in unres and ("dependent_order_link", "route:cr_demo") in unres
    arts = res["affected_artifacts"]
    assert all(a["order_id"] in ids for a in arts)
    by_kind = {}
    for a in arts:
        by_kind.setdefault(a["kind"], []).append(a)
        assert a["reason"] and a["ref"] and a["order_id"]
        if a["kind"] != "target":
            assert (ROOT / a["path"]).is_file() and a["digest"] == _sha(ROOT / a["path"])
    assert sorted(a["path"] for a in by_kind["target"]) == ["orders/po_demo-a.json", "orders/po_demo-b.json", "orders/po_demo-b.json", "orders/po_demo-dep.json"]
    md = next(a for a in arts if a["kind"] == "run_result")
    assert md["path"] == "runs/0123456789abcdef/result.md" and md["digest"] == _sha(ROOT / md["path"]) and md["order_id"] == "po_demo-a"
    assert {a["kind"] for a in arts} >= {"target", "run_result", "run_meta", "provenance"}
    assert not any(a["order_id"] in ("po_other", "po_demo-oldver") for a in arts)
    assert [(s["suite_id"], s["example"]) for s in res["affected_samples"]] == [("rs_demo", "case_a"), ("rs_demo", "case_b")]
    for s in res["affected_samples"]:
        assert s["path"] == "regression-suites/rs_demo.json"
        assert s["digest"] == digest(_read(ROOT / s["path"]))
        assert s["case_digest"] == digest(_read(ROOT / s["path"])["cases"][s["case_index"]])
        assert s["reason"]
    root = _copy(tmp_path)
    doc = _read(root / "orders" / "po_demo-b.json")
    doc["recipe"]["digest"] = "0" * 64
    _write(root / "orders" / "po_demo-pin.json", dict(doc, id="po_demo-pin"))
    res2 = _prev(root)
    pin = next(o for o in res2["affected_orders"] if o["order_id"] == "po_demo-pin")
    assert pin["pin_digest_match"] is False and "pin digest" in pin["reason"]
    assert "po_other" not in [o["order_id"] for o in res2["affected_orders"]]
    assert all(s["suite_id"] == "rs_demo" for s in res2["affected_samples"])


# --------------------------------------------------------------------------- q03
def test_q03_preview_zero_write_deterministic_digest_and_optional_out(tmp_path: Path):
    root = _copy(tmp_path)
    before = _tree(root)
    res1 = _prev(root)
    res2 = _prev(root)
    assert res1 == res2 and res1["impact_digest"] == res2["impact_digest"]
    assert _tree(root) == before, "engine preview 不得写任何文件"
    env1 = _ok(_cli(root, "preview", "--recipe", "rcp-demo", "--proposal", str(PROPOSAL)))
    env2 = _ok(_cli(root, "preview", "--recipe", "rcp-demo", "--proposal", str(PROPOSAL)))
    assert env1 == env2 and env1["impact_digest"] == env2["impact_digest"]
    _schema(MAIN_SCHEMA, env1)
    assert env1["proposal"]["source"] == "file" and env1["proposal"]["kind"] == "new-recipe"
    assert _tree(root) == before, "CLI preview 默认零写"
    out = tmp_path / "preview-out.json"
    env3 = _ok(_cli(root, "preview", "--recipe", "rcp-demo", "--proposal", str(PROPOSAL), "--out", str(out)))
    assert out.is_file() and _read(out) == env3 == env1
    assert _tree(root) == before
    inline = _ok(_cli(root, "preview", "--recipe", "rcp-demo", "--proposal", json.dumps(PROPOSAL_DOC, ensure_ascii=False)))
    assert inline["proposal"]["source"] == "inline" and inline["proposal_digest"] == env1["proposal_digest"]
    assert inline["recipe"] == env1["recipe"]
    p1 = _prev(root, patch=PATCH_DOC)
    p2 = _prev(root, patch=PATCH_DOC)
    assert p1 == p2 and p1["proposal"]["kind"] == "patch"
    assert _tree(root) == before


# --------------------------------------------------------------------------- q04
def test_q04_sample_diffs_before_after_preview_only_no_fabricated_output(tmp_path: Path):
    res = _prev(ROOT)
    old_doc = _read(ROOT / "recipes" / "rcp-demo.1.0.0.json")
    sfs = res["sample_diffs"]
    assert [s["kind"] for s in sfs[:1]] == ["recipe-fields"]
    rf = sfs[0]
    assert rf["path"] == "recipes/rcp-demo.1.0.0.json"
    assert rf["before"]["recipe"] == old_doc and rf["after"]["recipe"] == PROPOSAL_DOC
    assert rf["requires_rerun"] is False and rf["preview_only"] is True
    assert {d["path"] for d in rf["diff"]} == set(res["changed_paths"])
    for d in rf["diff"]:
        assert {"path", "change", "before", "after", "breaking"} <= set(d)
        assert d["change"] in ("added", "removed", "changed")
    assert {"form", "output_presets", "parameter_schema.properties.tone.enum", "parameter_schema.required", "refs.spec.digest", "title", "version"} <= set(res["changed_paths"])
    art_entries = [s for s in sfs if s["kind"] == "artifact-output"]
    assert len(art_entries) == len(res["affected_artifacts"]) == 7
    for e, art in zip(art_entries, res["affected_artifacts"]):
        assert e["artifact_id"] == art["id"] and e["order_id"] == art["order_id"] and e["path"] == art["path"]
        assert e["preview_only"] is True and e["requires_rerun"] is True
        assert e["before"]["output_digest"] == art["digest"]
        assert e["after"]["output_digest"] is None, "不得伪造新输出 digest"
        assert e["after"]["recipe_ref"]["version"] == "2.0.0" and e["after"]["recipe_ref"]["digest"] == res["recipe"]["to_digest"]
        assert e["before"]["recipe_ref"]["version"] == "1.0.0"
        marker = [d for d in e["diff"] if d["path"] == "output_digest"]
        assert marker and marker[0]["change"] == "recompute_after_rerun" and marker[0]["after"] is None and marker[0]["before"] == art["digest"]
        assert any(d["path"] == "recipe_effective.form" and d["before"] == "longform" and d["after"] == "report" for d in e["diff"])
        assert any(d["path"].startswith("recipe_effective.output_presets") for d in e["diff"])
        assert e["before_digest"] == digest(e["before"]) and e["after_digest"] == digest(e["after"]) and e["diff_digest"] == digest(e["diff"])
        assert e["after"]["note"].startswith("preview_only")
    sample_entries = [s for s in sfs if s["kind"] == "sample-expected"]
    assert len(sample_entries) == len(res["affected_samples"]) == 2
    suite = _read(ROOT / "regression-suites" / "rs_demo.json")
    for e, sm in zip(sample_entries, res["affected_samples"]):
        assert e["suite_id"] == sm["suite_id"] and e["example"] == sm["example"] and e["path"] == sm["path"]
        assert e["before"]["expected"] == suite["cases"][sm["case_index"]]["expected"]
        assert e["after"]["expected"] is None
        assert e["after"]["expected_preview"]["status"] == "recompute_after_rerun"
        assert e["after"]["expected_preview"]["new_expected_digest"] is None
        assert e["after"]["expected_preview"]["before_expected"] == e["before"]["expected"]
        assert e["preview_only"] is True and e["requires_rerun"] is True
        exp_diff = next(d for d in e["diff"] if d["path"] == "expected")
        assert exp_diff["change"] == "recompute_after_rerun" and exp_diff["after"] is None
        assert any(d["path"] == "recipe_effective.form" for d in e["diff"])
        assert e["before_digest"] == digest(e["before"]) and e["after_digest"] == digest(e["after"]) and e["diff_digest"] == digest(e["diff"])
    assert res["summary"]["sample_diffs"] == len(sfs) == 1 + 7 + 2
    assert [s["kind"] for s in sfs].count("recipe-fields") == 1


# --------------------------------------------------------------------------- q05
def test_q05_unresolved_honest_and_no_affected_is_ok(tmp_path: Path):
    root = tmp_path / "root"
    (root / "recipes").mkdir(parents=True)
    (root / "orders").mkdir(parents=True)
    shutil.copy2(ROOT / "recipes" / "rcp-demo.1.0.0.json", root / "recipes" / "rcp-demo.1.0.0.json")
    order = _read(ROOT / "orders" / "po_demo-a.json")
    order["id"] = "po_solo"
    order["targets"] = []
    order["runs"] = [{"run_id": "ffffffffffffffff", "revision": 1, "run_dir": "runs/ffffffffffffffff"}]
    _write(root / "orders" / "po_solo.json", order)
    (root / "orders" / "po_bad.json").write_text("{not json", encoding="utf-8")
    before = _tree(root)
    res = _prev(root)
    assert [o["order_id"] for o in res["affected_orders"]] == ["po_solo"]
    assert res["affected_artifacts"] == []
    assert res["affected_dependents"] == [] and res["affected_samples"] == []
    kinds = {(u["kind"], u["ref"]) for u in res["unresolved"]}
    assert ("artifact", "po_solo:run:ffffffffffffffff") in kinds
    assert ("store", "orders") in kinds
    assert all(u["reason"] and u["path"] for u in res["unresolved"])
    assert _tree(root) == before
    _schema(MAIN_SCHEMA, res)
    root2 = tmp_path / "root2"
    (root2 / "recipes").mkdir(parents=True)
    shutil.copy2(ROOT / "recipes" / "rcp-demo.1.0.0.json", root2 / "recipes" / "rcp-demo.1.0.0.json")
    before2 = _tree(root2)
    r2 = _prev(root2)
    assert r2["affected_orders"] == [] and r2["affected_dependents"] == [] and r2["affected_artifacts"] == [] and r2["affected_samples"] == []
    assert r2["unresolved"] == [] and r2["summary"]["affected_orders"] == 0
    assert [s["kind"] for s in r2["sample_diffs"]] == ["recipe-fields"]
    assert _tree(root2) == before2
    e1 = _raises("NF-RCI-005", lambda: rci.preview_impact(root2, "rcp-nope", proposal=copy.deepcopy(PROPOSAL_DOC)))
    assert "rcp-nope" in e1.message
    e2 = _raises("NF-RCI-005", lambda: rci.preview_impact(root2, "rcp-demo", from_version="9.9.9", proposal=copy.deepcopy(PROPOSAL_DOC)))
    assert "9.9.9" in e2.message
    env = _err(_cli(root2, "preview", "--recipe", "rcp-nope", "--proposal", str(PROPOSAL)), "NF-RCI-005")
    assert env["error"]["fix"]


# --------------------------------------------------------------------------- q06
def test_q06_proposal_merge_patch_json_patch_and_invalid_inputs_zero_write(tmp_path: Path):
    root = _copy(tmp_path)
    before = _tree(root)
    old_doc = _read(root / "recipes" / "rcp-demo.1.0.0.json")
    rp = _prev(root, patch=PATCH_DOC)
    _schema(MAIN_SCHEMA, rp)
    assert rp["proposal"]["kind"] == "patch" and rp["proposal"]["to_version"] == "2.0.0"
    assert rp["proposal"]["digest"] == digest({"patch": PATCH_DOC, "to_version": "2.0.0"}) == rp["proposal_digest"]
    expect_new = rci._merge_patch(old_doc, PATCH_DOC)
    assert expect_new["version"] == "2.0.0" and rp["recipe"]["to_digest"] == digest(expect_new)
    assert {"form", "output_presets", "title", "parameter_schema.properties.audience", "version"} <= set(rp["changed_paths"])
    rj = _prev(root, patch=JSONPATCH_DOC)
    assert rj["proposal"]["kind"] == "patch" and rj["recipe"]["to_version"] == "2.0.0"
    expect_j = rci._apply_json_patch(old_doc, JSONPATCH_DOC)
    assert rj["recipe"]["to_digest"] == digest(expect_j)
    assert rj["proposal"]["digest"] == digest({"patch": JSONPATCH_DOC, "to_version": "2.0.0"})
    assert "parameter_schema.properties.audience" in rj["changed_paths"] and "form" in rj["changed_paths"]
    only_title = {"title": "只改标题补版本"}
    r1 = _prev(root, patch=only_title, to_version="2.0.0")
    r2 = _prev(root, patch=only_title, to_version="2.0.0")
    assert r1 == r2 and r1["recipe"]["to_version"] == "2.0.0"
    assert r1["proposal"]["digest"] == digest({"patch": only_title, "to_version": "2.0.0"})
    assert r1["changed_paths"] == ["title", "version"]
    bad_full = copy.deepcopy(PROPOSAL_DOC); bad_full["form"] = "bogus-form"
    _raises("NF-RCI-002", lambda: _prev(root, doc=bad_full))
    bad_schema = _read(PROP / "invalid-schema.proposal.json")
    e = _raises("NF-RCI-002", lambda: _prev(root, doc=bad_schema)); assert "nf-recipe/1" in e.message
    extra = copy.deepcopy(PROPOSAL_DOC); extra["unknown_field"] = 1
    _raises("NF-RCI-002", lambda: _prev(root, doc=extra))
    _raises("NF-RCI-002", lambda: _prev(root, patch=_read(PROP / "invalid-downgrade.patch.json")))
    _raises("NF-RCI-002", lambda: _prev(root, patch=_read(PROP / "invalid-change-id.patch.json")))
    _raises("NF-RCI-002", lambda: _prev(root, patch={"title": "同版覆盖", "version": "1.0.0"}))
    _raises("NF-RCI-002", lambda: _prev(root, patch={"version": "1.5.0"}, to_version="2.0.0"))
    _raises("NF-RCI-002", lambda: _prev(root, patch={"title": "缺版本"}))
    _raises("NF-RCI-002", lambda: _prev(root, patch=[{"op": "test", "path": "/version", "value": "9.9.9"}, {"op": "replace", "path": "/version", "value": "2.0.0"}]))
    _raises("NF-RCI-002", lambda: _prev(root, patch=[{"op": "move", "path": "/title", "from": "/form"}]))
    _raises("NF-RCI-002", lambda: _prev(root, patch=[{"op": "replace", "path": "/no/such", "value": 1}, {"op": "replace", "path": "/version", "value": "2.0.0"}]))
    _raises("NF-RCI-002", lambda: _prev(root, doc=PROPOSAL_DOC, patch={"title": "both"}))
    _raises("NF-RCI-002", lambda: rci.preview_impact(root, "rcp-demo"))
    _err(_cli(root, "preview", "--recipe", "rcp-demo", "--proposal", "{bad"), "NF-RCI-002")
    _err(_cli(root, "preview", "--recipe", "rcp-demo", "--patch", '{"version":"2.0.0","n":1.5}'), "NF-RCI-002")
    _err(_cli(root, "preview", "--recipe", "rcp-demo"), "NF-RCI-002")
    _err(_cli(root, "preview", "--recipe", "rcp-demo", "--proposal", str(PROPOSAL), "--patch", str(PATCH)), "NF-RCI-002")
    _err(_cli(root, "preview", "--recipe", "rcp-demo", "--proposal", str(tmp_path / "missing.json")), "NF-RCI-005")
    assert _tree(root) == before, "所有非法预演都必须零写"


# --------------------------------------------------------------------------- q07
def test_q07_apply_requires_confirm_reason_by_zero_write(tmp_path: Path):
    root = _copy(tmp_path)
    prev = _prev(root, source="file")
    prev_file = _write(tmp_path / "preview.json", prev)
    before = _tree(root)
    _raises("NF-RCI-006", lambda: rci.apply_impact(root, prev, confirm=False, reason="r", by="tester", at=AT))
    _raises("NF-RCI-006", lambda: rci.apply_impact(root, prev, confirm=True, reason=None, by="tester", at=AT))
    for blank in ("", "   ", "\t"):
        _raises("NF-RCI-006", lambda: rci.apply_impact(root, prev, confirm=True, reason=blank, by="tester", at=AT))
        _raises("NF-RCI-006", lambda: rci.apply_impact(root, prev, confirm=True, reason="ok", by=blank, at=AT))
    _raises("NF-RCI-006", lambda: rci.apply_impact(root, prev, confirm=True, reason="ok", by=None, at=AT))
    _raises("NF-RCI-006", lambda: rci.apply_impact(root, prev, confirm=True, reason="ok", by="tester", at="  "))
    assert _tree(root) == before
    _err(_cli(root, "apply", str(prev_file), "--reason", "r", "--by", "tester"), "NF-RCI-006")
    _err(_cli(root, "apply", str(prev_file), "--confirm", "--by", "tester"), "NF-RCI-006")
    _err(_cli(root, "apply", str(prev_file), "--confirm", "--reason", "r"), "NF-RCI-006")
    _err(_cli(root, "apply", str(prev_file), "--confirm", "--reason", "  ", "--by", "tester"), "NF-RCI-006")
    assert _tree(root) == before
    assert not (root / "recipe-change-impacts").exists()
    assert not (root / "recipes" / "rcp-demo.2.0.0.json").exists()


# --------------------------------------------------------------------------- q08
def test_q08_apply_writes_new_recipe_version_preserves_old_then_repreview_and_idempotent(tmp_path: Path):
    root = _copy(tmp_path)
    prev = _prev(root, source="file")
    before = _tree(root)
    old_path = root / "recipes" / "rcp-demo.1.0.0.json"
    old_bytes = old_path.read_bytes()
    res = _apply(root, prev)
    pid = prev["id"]
    assert res["status"] == "applied" and res["written"] is True and res["already"] is False
    assert res["written_paths"] == ["recipes/rcp-demo.2.0.0.json", f"recipe-change-impacts/{pid}.json"]
    assert res["old_preserved"] is True
    assert res["checks"] == {"preview_current": True, "from_recipe_present": True, "old_file_unchanged": True, "to_recipe_digest": True}
    after = _tree(root)
    assert set(after) - set(before) == {"recipes/rcp-demo.2.0.0.json", f"recipe-change-impacts/{pid}.json"}
    assert set(before) - set(after) == set()
    assert {k: v for k, v in after.items() if k in before} == before, "既有文件（含旧 recipe 原文）字节零改"
    assert old_path.read_bytes() == old_bytes
    new_path = root / "recipes" / "rcp-demo.2.0.0.json"
    new_doc = _read(new_path)
    assert new_doc == PROPOSAL_DOC and digest(new_doc) == prev["recipe"]["to_digest"]
    loaded = rci._load_store(root)
    assert set(loaded["index"]["rcp-demo"]) == {"1.0.0", "2.0.0"}
    assert loaded["index"]["rcp-demo"]["1.0.0"]["digest"] == prev["recipe"]["from_digest"] == digest(_read(old_path))
    assert loaded["index"]["rcp-demo"]["2.0.0"]["digest"] == prev["recipe"]["to_digest"]
    assert loaded["index"]["rcp-demo"]["2.0.0"]["path"] == "recipes/rcp-demo.2.0.0.json"
    assert not loaded.get("invalid") or ("rcp-demo", "2.0.0") not in loaded["invalid"]
    rec = _read(_record_path(root, pid))
    _schema(APPLY_SCHEMA, rec)
    assert rec["impact"] == prev and rec["impact_id"] == pid and rec["impact_digest"] == prev["impact_digest"]
    assert rec["decision"] == {"confirm": True, "reason": "采用 v2 报告形态（预演审阅通过）", "by": "tester", "at": AT}
    assert rec["recipe"] == prev["recipe"] and rec["old_preserved"] is True and rec["status"] == "applied"
    assert rec["receipt_digest"] == digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    assert rec["from_file_sha256"] == hashlib.sha256(old_bytes).hexdigest()
    assert rec["to_file_sha256"] == _sha(new_path)
    v3 = copy.deepcopy(PROPOSAL_DOC); v3["version"] = "3.0.0"; v3["title"] = "演示做法 3.0"
    nxt = _prev(root, doc=v3)
    assert nxt["recipe"]["from_version"] == "2.0.0" and nxt["recipe"]["from_digest"] == prev["recipe"]["to_digest"]
    assert nxt["recipe"]["to_version"] == "3.0.0" and nxt["affected_orders"] == [] and nxt["affected_samples"] == []
    assert "title" in nxt["changed_paths"] and "version" in nxt["changed_paths"] and nxt["id"] != pid
    snapshot = _tree(root)
    again = _apply(root, prev)
    assert again["status"] == "already" and again["written"] is False and again["written_paths"] == []
    assert again["receipt_digest"] == rec["receipt_digest"] and _tree(root) == snapshot
    env = _ok(_cli(root, "apply", pid, "--confirm", "--reason", "幂等重试", "--by", "tester"))
    assert env["status"] == "already" and env["written"] is False and _tree(root) == snapshot
    v = rci.verify_document(root, rec)
    assert v["verified"] is True and v["current"] is True and v["stale"] is False
    assert v["checks"]["old_preserved"] is True and v["checks"]["to_recipe_present"] is True


# --------------------------------------------------------------------------- q09
def test_q09_stale_and_tamper_fail_closed_zero_write(tmp_path: Path):
    root = _copy(tmp_path)
    prev = _prev(root, source="file")
    extra = _read(root / "orders" / "po_demo-b.json"); extra["id"] = "po_demo-late"
    _write(root / "orders" / "po_demo-late.json", extra)
    before = _tree(root)
    e = _raises("NF-RCI-004", lambda: _apply(root, prev))
    assert "过期" in e.message or "不再相符" in e.message
    assert _tree(root) == before
    env = _err(_cli(root, "apply", str(_write(tmp_path / "stale.json", prev)), "--confirm", "--reason", "r", "--by", "t"), "NF-RCI-004")
    assert _tree(root) == before
    v = rci.verify_document(root, prev)
    assert v["verified"] is True and v["current"] is False and v["stale"] is True
    assert v["checks"]["current_store"] is False and any(i["code"] == "NF-RCI-004" for i in v["issues"])
    _schema(VERIFY_SCHEMA, v)
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    _raises("NF-RCI-004", lambda: rci.rerun_plan(root, prev))
    tampered = copy.deepcopy(prev); tampered["affected_orders"][0]["reason"] = "tampered"
    tp = _write(tmp_path / "tampered.json", tampered)
    for code, fn in (("NF-RCI-003", lambda: _apply(root, tampered)), ("NF-RCI-003", lambda: rci.verify_document(root, tampered)),
                     ("NF-RCI-003", lambda: rci.show_document(root, tampered)), ("NF-RCI-003", lambda: rci.rerun_plan(root, tampered))):
        _raises(code, fn)
    _err(_cli(root, "verify", str(tp)), "NF-RCI-003")
    _err(_cli(root, "show", str(tp)), "NF-RCI-003")
    _err(_cli(root, "apply", str(tp), "--confirm", "--reason", "r", "--by", "t"), "NF-RCI-003")
    assert _tree(root) == before
    forged = copy.deepcopy(prev); forged["proposal"]["digest"] = "0" * 64
    forged["impact_digest"] = digest({k: v for k, v in forged.items() if k not in ("id", "impact_digest")})
    forged["id"] = "rci_" + forged["impact_digest"][:16]
    _raises("NF-RCI-003", lambda: rci.verify_document(root, forged))
    root2 = _copy(tmp_path, "root2")
    prev2 = _prev(root2, source="file")
    res = _apply(root2, prev2)
    rec_path = _record_path(root2, prev2["id"])
    rec = _read(rec_path)
    bad = copy.deepcopy(rec); bad["decision"]["reason"] = "tampered"
    _write(rec_path, bad)
    _err(_cli(root2, "show", prev2["id"]), "NF-RCI-003")
    _err(_cli(root2, "verify", prev2["id"]), "NF-RCI-003")
    listed = _ok(_cli(root2, "list"))
    assert listed["count"] == 0 and listed["invalid_count"] == 1 and listed["invalid"][0]["code"] == "NF-RCI-003"
    bad2 = copy.deepcopy(rec); bad2["impact"]["affected_orders"] = []
    _write(rec_path, bad2)
    _err(_cli(root2, "verify", prev2["id"]), "NF-RCI-003")
    _write(rec_path, rec)
    new_path = root2 / "recipes" / "rcp-demo.2.0.0.json"
    new_doc = _read(new_path); new_doc["title"] = "被外部改动的新版"
    _write(new_path, new_doc)
    v2 = rci.verify_document(root2, rec)
    assert v2["verified"] is True and v2["current"] is False and v2["stale"] is True
    assert v2["checks"]["old_preserved"] is True and v2["checks"]["to_recipe_present"] is False
    _write(new_path, PROPOSAL_DOC)
    (root2 / "recipes" / "rcp-demo.1.0.0.json").unlink()
    v3 = rci.verify_document(root2, rec)
    assert v3["stale"] is True and v3["checks"]["old_preserved"] is False
    _raises("NF-RCI-004", lambda: rci.apply_impact(root2, rec, confirm=True, reason="r", by="t", at=AT))


# --------------------------------------------------------------------------- q10
def test_q10_conflicting_target_version_or_path_zero_write(tmp_path: Path):
    root = _copy(tmp_path, "r-conflict")
    prev = _prev(root, source="file")
    conflict_doc = copy.deepcopy(PROPOSAL_DOC); conflict_doc["title"] = "另一份 2.0.0（冲突）"
    _write(root / "recipes" / "rcp-demo.2.0.0.json", conflict_doc)
    before = _tree(root)
    _raises("NF-RCI-007", lambda: _apply(root, prev))
    assert _tree(root) == before
    env = _err(_cli(root, "apply", str(_write(tmp_path / "c.json", prev)), "--confirm", "--reason", "r", "--by", "t"), "NF-RCI-007")
    assert "2.0.0" in env["error"]["message"]
    _raises("NF-RCI-007", lambda: _prev(root, from_version="1.0.0"))
    assert _tree(root) == before
    root2 = _copy(tmp_path, "r-applied")
    prev2 = _prev(root2)
    _apply(root2, prev2)
    _raises("NF-RCI-007", lambda: _prev(root2, from_version="1.0.0"))
    root3 = _copy(tmp_path, "r-occupied")
    prev3 = _prev(root3)
    (root3 / "recipes" / "rcp-demo.2.0.0.json").write_text("not a recipe", encoding="utf-8")
    before3 = _tree(root3)
    _raises("NF-RCI-007", lambda: _apply(root3, prev3))
    assert _tree(root3) == before3
    _raises("NF-RCI-007", lambda: _prev(root3))


# --------------------------------------------------------------------------- q11
def test_q11_rerun_plan_only_affected_orders_samples_with_commands(tmp_path: Path):
    root = _copy(tmp_path)
    prev = _prev(root, source="file")
    _schema(MAIN_SCHEMA, prev)
    before = _tree(root)
    plan_pre = rci.rerun_plan(root, prev)
    assert _tree(root) == before
    res = _apply(root, prev)
    after = _tree(root)
    pid = prev["id"]
    plan = rci.rerun_plan(root, res["record"])
    _schema(RERUN_SCHEMA, plan)
    assert plan["schema"] == "nf-recipe-change-impact-rerun-plan/1" and plan["only_affected"] is True
    assert plan["impact_id"] == pid and plan["impact_digest"] == prev["impact_digest"]
    orders = plan["to_rerun"]["orders"]
    assert [o["order_id"] for o in orders] == ["po_demo-a", "po_demo-b", "po_demo-dep"]
    for o in orders:
        assert o["kind"] == "order" and o["requires_plan"] is True and o["rerun_required"] is True
        assert o["command"] == f"nf order run {o['order_id']} --plan <plan.json>"
        assert isinstance(o["affected_artifact_ids"], list) and o["reason"] and o["digest"]
    assert len(orders[0]["affected_artifact_ids"]) == 4
    samples = plan["to_rerun"]["samples"]
    assert [(s["suite_id"], s["example"]) for s in samples] == [("rs_demo", "case_a"), ("rs_demo", "case_b")]
    assert samples[0]["command"] == "nf regression run rs_demo --case case_a"
    assert samples[1]["command"] == "nf regression run rs_demo --case case_b"
    assert all(s["kind"] == "sample" and s["rerun_required"] is True for s in samples)
    assert plan["excluded"]["orders_total"] == 5 and plan["excluded"]["orders_not_listed"] == 2
    assert plan["excluded"]["samples_total"] == 3 and plan["excluded"]["samples_not_listed"] == 1
    assert plan["excluded"]["artifacts_total"] == len(prev["affected_artifacts"]) == 7
    blob = json.dumps(plan["to_rerun"], ensure_ascii=False)
    for bad in ("po_other", "po_demo-oldver", "rs_other", "case_other"):
        assert bad not in blob, bad
    assert plan["pending"]["written"] is False and plan["pending"]["mechanism"] == "none"
    assert plan["rerun_digest"] == digest({k: v for k, v in plan.items() if k != "rerun_digest"})
    assert _tree(root) == after and not (root / "watch-pending").exists()
    assert rci.rerun_plan(root, prev) == plan == plan_pre
    env = _ok(_cli(root, "rerun-plan", pid))
    assert env["rerun_digest"] == plan["rerun_digest"] and env == plan
    _schema(RERUN_SCHEMA, env)
    extra = _read(root / "orders" / "po_demo-b.json"); extra["id"] = "po_demo-late2"
    _write(root / "orders" / "po_demo-late2.json", extra)
    _err(_cli(root, "rerun-plan", plan["impact_id"]), "NF-RCI-004")


# --------------------------------------------------------------------------- q12
def test_q12_verify_show_list_integrity_and_currentness(tmp_path: Path):
    root = _copy(tmp_path)
    empty = _ok(_cli(root, "list"))
    assert empty["count"] == 0 and empty["invalid_count"] == 0
    assert not (root / "recipe-change-impacts").exists()
    prev = _prev(root, source="file")
    prev_file = _write(tmp_path / "preview.json", prev)
    shown_p = _ok(_cli(root, "show", str(prev_file)))
    assert shown_p["kind"] == "preview" and shown_p["impact"] == prev
    assert shown_p["show_digest"] == digest({k: v for k, v in shown_p.items() if k != "show_digest"})
    assert _ok(_cli(root, "show", "--file", str(prev_file))) == shown_p
    vp = _ok(_cli(root, "verify", str(prev_file)))
    _schema(VERIFY_SCHEMA, vp)
    assert vp["verified"] is True and vp["current"] is True and vp["stale"] is False and vp["kind"] == "preview"
    ar = _ok(_cli(root, "apply", str(prev_file), "--confirm", "--reason", "审阅通过", "--by", "alice", "--at", AT))
    pid = prev["id"]
    assert ar["status"] == "applied" and ar["written"] is True
    v = _ok(_cli(root, "verify", pid))
    _schema(VERIFY_SCHEMA, v)
    assert v["verified"] is True and v["current"] is True and v["stale"] is False and v["kind"] == "record"
    assert v["impact_id"] == pid and v["impact_digest"] == prev["impact_digest"]
    assert v["checks"] == {"schema": True, "digest": True, "id": True, "proposal_digest": True, "receipt_digest": True,
                           "old_preserved": True, "to_recipe_present": True, "current_store": True}
    assert v["issues"] == [] and v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    rec_file = _record_path(root, pid)
    assert _ok(_cli(root, "verify", str(rec_file)))["verify_digest"] == v["verify_digest"]
    shown = _ok(_cli(root, "show", pid))
    assert shown["kind"] == "applied-record" and shown["record"]["impact"] == prev and shown["record"]["receipt_digest"]
    assert shown["id"] == pid and shown["impact_digest"] == prev["impact_digest"]
    listed = _ok(_cli(root, "list"))
    assert listed["count"] == 1 and listed["invalid_count"] == 0 and listed["invalid"] == []
    row = listed["records"][0]
    assert row["path"] == f"recipe-change-impacts/{pid}.json" and row["impact_id"] == pid and row["valid"] is True
    assert row["recipe_id"] == "rcp-demo" and row["from_version"] == "1.0.0" and row["to_version"] == "2.0.0"
    assert row["by"] == "alice" and row["at"] == AT and row["reason"] == "审阅通过" and row["status"] == "applied"
    assert row["affected_orders"] == 3 and row["affected_artifacts"] == 7 and row["affected_samples"] == 2
    assert listed["list_digest"] == digest({k: val for k, val in listed.items() if k != "list_digest"})
    (root / "recipe-change-impacts" / "rci_0000000000000000.json").write_text('{"schema":"bogus"}', encoding="utf-8")
    listed2 = _ok(_cli(root, "list"))
    assert listed2["count"] == 1 and listed2["invalid_count"] == 1
    assert listed2["invalid"][0]["path"] == "recipe-change-impacts/rci_0000000000000000.json" and listed2["invalid"][0]["code"] == "NF-RCI-003"
    _err(_cli(root, "show", "rci_ffffffffffffffff"), "NF-RCI-005")
    _err(_cli(root, "verify", "rci_ffffffffffffffff"), "NF-RCI-005")
    _err(_cli(root, "apply", "rci_ffffffffffffffff", "--confirm", "--reason", "r", "--by", "t"), "NF-RCI-005")
    _err(_cli(root, "verify", str(tmp_path / "missing-preview.json")), "NF-RCI-005")
    _err(_cli(root, "show"), "NF-RCI-002")


# --------------------------------------------------------------------------- q13
def test_q13_cli_json_human_stdin_at_file_and_help(tmp_path: Path):
    root = _copy(tmp_path)
    before = _tree(root)
    out = tmp_path / "preview.json"
    human = _cli(root, "preview", "--recipe", "rcp-demo", "--proposal", str(PROPOSAL), "--out", str(out), human=True)
    assert human.returncode == 0, human.stderr[:500]
    for needle in ("preview_only 影响预演", "rcp-demo: 1.0.0 → 2.0.0", "affected: orders=3", "订单 po_demo-a", "样张差异", "preview_only=True", "已按 --out 写出"):
        assert needle in human.stdout, (needle, human.stdout[:500])
    assert out.is_file() and _tree(root) == before
    prev = _read(out)
    _schema(MAIN_SCHEMA, prev)
    env = _ok(_cli(root, "preview", "--recipe", "rcp-demo", "--proposal", str(PROPOSAL)))
    assert env == prev
    assert set(run_cli("--json", "recipe-change-impact", "--root", str(root), "preview", "--recipe", "rcp-demo", "--proposal", str(PROPOSAL)).json()) == {"ok", "exit", "result", "error"}
    atp = _ok(_cli(root, "preview", "--recipe", "rcp-demo", "--patch", "@" + str(PATCH)))
    assert atp["proposal"]["kind"] == "patch" and atp["recipe"]["to_version"] == "2.0.0"
    assert _tree(root) == before
    stdin = json.dumps(prev, ensure_ascii=False).encode("utf-8")
    ap = _ok(_cli(root, "apply", "-", "--confirm", "--reason", "stdin 确认落改", "--by", "tester", "--at", AT, stdin=stdin))
    assert ap["status"] == "applied" and ap["written"] is True
    pid = prev["id"]
    h_verify = _cli(root, "verify", pid, human=True)
    assert h_verify.returncode == 0 and "verified=True" in h_verify.stdout and "current=True" in h_verify.stdout and "stale=False" in h_verify.stdout
    h_rerun = _cli(root, "rerun-plan", pid, human=True)
    assert h_rerun.returncode == 0 and "only_affected=True" in h_rerun.stdout and "重跑订单 po_demo-a" in h_rerun.stdout and "nf regression run rs_demo --case case_a" in h_rerun.stdout
    assert "非受影响 orders=2/5、samples=1/3 未列" in h_rerun.stdout and "pending: written=false" in h_rerun.stdout
    h_list = _cli(root, "list", human=True)
    assert h_list.returncode == 0 and "count=1 invalid=0" in h_list.stdout and pid in h_list.stdout
    h_show = _cli(root, "show", pid, human=True)
    assert h_show.returncode == 0 and "kind=applied-record" in h_show.stdout and "old_preserved=True" in h_show.stdout
    h_apply = _cli(root, "apply", pid, "--confirm", "--reason", "again", "--by", "t", human=True)
    assert h_apply.returncode == 0 and "already" in h_apply.stdout
    e = _err(_cli(root, "verify", pid, "--file", str(out)), "NF-RCI-002")
    assert "不能同时给" in e["error"]["message"]


# --------------------------------------------------------------------------- q14
def test_q14_perf_docs_plan_and_regression_baseline(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _copy(tmp_path)
    doc = copy.deepcopy(PROPOSAL_DOC)
    t0 = time.perf_counter()
    r1 = rci.preview_impact(root, "rcp-demo", proposal=doc)
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_16_e2e.elapsed.max", budget_ms=10000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    for _ in range(3):
        r = rci.preview_impact(root, "rcp-demo", proposal=copy.deepcopy(doc))
        assert r["impact_digest"] == r1["impact_digest"] and r["id"] == r1["id"]
    perf_results.append(perf_gate.check_samples("v7_16_e2e.elapsed_t0.max", budget_ms=20000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))
    tick = chr(96)
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert ("## 78. " + tick + "nf recipe-change-impact" + tick) in cli_md
    idx77 = cli_md.index("## 77. " + tick + "nf repair" + tick)
    idx78 = cli_md.index("## 78. " + tick + "nf recipe-change-impact" + tick)
    assert idx78 > idx77
    section = cli_md[idx78:]
    for needle in ("nf-recipe-change-impact/1", "preview", "show", "list", "apply", "rerun-plan", "verify",
                   "NF-RCI-001", "NF-RCI-008", "preview_only", "impact_digest", "recipe_change_impact.py",
                   "test_v7_16_e2e.py", "14 道"):
        assert needle in section, needle
    plan = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan and "V7-16" in plan
    for needle in ("14 道", "test_v7_16_e2e.py", "nf-recipe-change-impact/1", "S1", "S5", "遗留"):
        assert needle in plan[plan.index("## 10."):], needle
    top_help = run_cli("--help")
    assert top_help.returncode == 0 and "recipe-change-impact" in top_help.stdout
    assert run_cli("recipe-change-impact", "--help").returncode == 0
    assert run_cli("recipe-composition", "--help").returncode == 0
    assert run_cli("repair", "--help").returncode == 0
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    codes = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    assert len({c["code"] for c in codes}) == len(codes), "错误码单一真源不得重复"
    assert {"NF-RCP-001", "NF-RV-001", "NF-CR-001", "NF-RPR-001", "NF-WCH-001"} <= {c["code"] for c in codes}
    perf_gate.enforce(perf_results)
