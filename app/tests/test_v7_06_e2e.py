"""V7-06 生产单合并（order-merge）e2e（14 道）。

覆盖 task-73 / 方案 S1–S5：
1 schema 闭合/fixtures/help/错误码；2 两单字段相同 plan changes=[]/确定性/只读零写；
3 两路单边字段 only_left/only_right 自动取；4 两边不同值→conflict 明示（绝不静默选）；
5 --base / V7-02 系列祖先自动 base 三路判定与 --no-base；6 缺 choices/部分 choices/manual 非法→006 零写零新单；
7 未知/重复/类型错/坏 JSON choices→006（unresolved/missing/unknown/invalid/duplicate）；
8 逐项显式 left/right/manual 选择→新 merged draft 字段正确、过 order-check；9 父母/基准单字节与 digest 不变；
10 merged 有效可继续既有 order check/release、同 plan+choices 重建字段一致；11 回执/计划持久化、show/list/verify 血缘；
12 plan/receipt tamper fail-closed 与恢复、merged 无效/父母漂移；13 CLI 人读/@file/stdin/path、错误码与零写；
14 性能 + docs CLI §68 / 方案 §10 + 既有 CLI 回归。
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

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import order_merge as om  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-06_ORDER_MERGE_TOP_BENCHMARK.md"
PSCHEMA = SCHEMA_DIR / "order-merge" / "nf-order-merge-plan.schema.json"
RSCHEMA = SCHEMA_DIR / "order-merge" / "nf-order-merge-receipt.schema.json"
FX = REPO / "app" / "fixtures" / "order-merge"
AT = "2026-12-18T21:10:00+08:00"
AT2 = "2026-12-18T21:20:00+08:00"
AT3 = "2026-12-18T21:30:00+08:00"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
FIELDS = ["title", "intent", "inputs", "recipe", "parameters", "targets", "gates", "tags"]
BT = chr(96)


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("order-merge", "--root", str(root)) if human else ("--json", "order-merge", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:800])
    e = env["error"]
    assert e.get("message") and e.get("fix"), e
    if code in CODES:
        assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _base_patch(title: str = "共同标题") -> dict:
    return {
        "title": title,
        "intent": "共同目标",
        "inputs": [{"slot": "brief", "uri": "inputs/a.md", "digest": "a" * 64, "kind": "file"}],
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": {"audience": "kids", "rounds": 1},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": ["v1"],
    }


def _make_order(root: Path, oid: str, patch: dict | None = None, *, title: str = "共同标题", at: str = AT) -> Path:
    p = _base_patch(title)
    for k, v in (patch or {}).items():
        p[k] = copy.deepcopy(v)
    pp = root / f"patch-{oid}.json"
    _write_json(pp, p)
    env = run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", oid,
                  "--from", str(pp), "--at", at)
    _env = env.envelope()
    assert _env["ok"] is True, (_env, env.stderr[:800])
    return root / "orders" / f"{oid}.json"


def _rewrite_order(root: Path, oid: str, fn) -> None:
    p = root / "orders" / f"{oid}.json"
    doc = _read(p)
    fn(doc)
    _write_json(p, doc)


def _conflict_pair(root: Path, *, left_id: str = "po_left", right_id: str = "po_right") -> tuple[str, str]:
    _make_order(root, left_id, {"intent": "左目标", "parameters": {"audience": "kids", "rounds": 2}})
    _make_order(root, right_id, {"intent": "右目标", "parameters": {"audience": "adults", "rounds": 3}})
    return left_id, right_id


def _plan(root: Path, left: str, right: str, *extra: str) -> dict:
    return _ok(_cli(root, "plan", "--left", left, "--right", right, *extra))


def _do_merge(root: Path, left: str, right: str, choices: str | None, oid: str, mid: str, *,
              at: str = AT2, by: str = "human:alice", extra: tuple[str, ...] = ()) -> dict:
    args = ["apply", "--left", left, "--right", right]
    if choices is not None:
        args += ["--choices", choices]
    args += ["--order-id", oid, "--id", mid, "--by", by, "--at", at, "--confirm"]
    args += list(extra)
    return _ok(_cli(root, *args))


CHOICES_FULL = '{"$.intent":"left","$.parameters":{"manual":{"audience":"teens","rounds":4,"note":"manual"}}}'


def _merged_case(root: Path, *, oid: str = "po_merged", mid: str = "om_0000000000000001",
                 choices: str = CHOICES_FULL, left_id: str = "po_left", right_id: str = "po_right",
                 at: str = AT2) -> dict:
    _make_order(root, left_id, {"intent": "左目标", "parameters": {"audience": "kids", "rounds": 2}})
    _make_order(root, right_id, {"intent": "右目标", "parameters": {"audience": "adults", "rounds": 3},
                                 "tags": ["v1", "right-tag"]})
    _rewrite_order(root, left_id, lambda d: d.pop("tags", None))
    return _do_merge(root, left_id, right_id, choices, oid, mid, at=at)


def test_q01_schemas_fixtures_help_error_codes(tmp_path: Path):
    ps = _read(PSCHEMA)
    rs = _read(RSCHEMA)
    assert ps["$id"] == "https://ninfenz.dev/app/schema/order-merge/nf-order-merge-plan.schema.json"
    assert rs["$id"] == "https://ninfenz.dev/app/schema/order-merge/nf-order-merge-receipt.schema.json"
    assert ps["additionalProperties"] is False and rs["additionalProperties"] is False
    for k in ["schema", "id", "left", "right", "base", "changes", "conflicts", "unchanged_fields", "summary", "plan_digest"]:
        assert k in ps["required"], k
    for k in ["merge_id", "plan_digest", "choices", "merged_order_id", "merged_order_digest", "left_digest", "right_digest", "at", "by", "receipt_digest"]:
        assert k in rs["required"], k
    ch = ps["$defs"]["change"]
    for k in ["path", "left", "right", "state"]:
        assert k in ch["required"], k
    assert set(ch["properties"]["state"]["enum"]) == {"same", "only_left", "only_right", "conflict"}
    assert not (SCHEMA_DIR / "nf-order-merge-plan.schema.json").exists()
    assert not (SCHEMA_DIR / "nf-order-merge-receipt.schema.json").exists()
    vp = _read(FX / "valid" / "nf-order-merge-plan.json")
    vr = _read(FX / "valid" / "nf-order-merge-receipt.json")
    jsonschema.validate(vp, ps)
    jsonschema.validate(vr, rs)
    assert om.validate_plan(vp) == []
    assert om.validate_receipt(vr) == []
    assert vr["plan_id"] == vp["id"] and vr["plan_digest"] == vp["plan_digest"]
    assert vr["choices"].keys() == set(vp["conflicts"])
    assert vr["auto_fields"] == [c["path"] for c in vp["changes"] if c["state"] in ("only_left", "only_right")]
    pv = jsonschema.Draft202012Validator(ps)
    rv = jsonschema.Draft202012Validator(rs)
    files = sorted((FX / "invalid").glob("*.json"))
    assert len([f for f in files if f.name.startswith("plan-inv")]) >= 5
    assert len([f for f in files if f.name.startswith("receipt-inv")]) >= 5
    for f in files:
        doc = _read(f)
        if f.name.startswith("plan-inv"):
            assert list(pv.iter_errors(doc)) or om.validate_plan(doc), f.name
        else:
            assert list(rv.iter_errors(doc)) or om.validate_receipt(doc), f.name
    for i in range(1, 12):
        code = f"NF-OMG-{i:03d}"
        assert code in CODES, code
        assert CODES[code]["exit"] in (1, 2, 3)
        assert CODES[code]["severity"] == "error"
        assert CODES[code]["message"] and CODES[code]["fix"]
    h = run_cli("order-merge", "--help")
    assert h.returncode == 0 and "order-merge" in h.stdout
    for sub in ("plan", "apply", "show", "list", "verify"):
        assert sub in h.stdout, sub
        s = run_cli("order-merge", sub, "--help")
        assert s.returncode == 0, (sub, s.stderr[:300])


def test_q02_plan_identical_deterministic_zero_write(tmp_path: Path):
    root = tmp_path / "root"
    _make_order(root, "po_aa")
    _make_order(root, "po_bb")
    before = _tree(root)
    res = _plan(root, "po_aa", "po_bb")
    jsonschema.validate(res, _read(PSCHEMA))
    assert res["schema"] == "nf-order-merge-plan/1"
    assert res["changes"] == [] and res["conflicts"] == []
    assert res["unchanged_fields"] == FIELDS
    assert res["summary"] == {"total": 0, "conflict": 0, "only_left": 0, "only_right": 0, "auto_mergeable": 0, "unchanged": 8}
    assert res["base"] is None
    assert res["left"] == {"order_id": "po_aa", "digest": digest(_read(root / "orders" / "po_aa.json"))}
    assert res["right"] == {"order_id": "po_bb", "digest": digest(_read(root / "orders" / "po_bb.json"))}
    assert res["id"] == "omp_" + om._plan_body_digest(res)[:16]
    assert om.plan_digest(res) == res["plan_digest"]
    assert om.validate_plan(res) == []
    assert _tree(root) == before
    assert not (root / "order-merges").exists()
    assert not (root / "orders" / "po_merged.json").exists()
    assert _plan(root, "po_aa", "po_bb") == res
    res_self = _plan(root, "po_aa", "po_aa")
    assert res_self["changes"] == [] and res_self["conflicts"] == []
    assert res_self["left"]["order_id"] == res_self["right"]["order_id"] == "po_aa"
    assert _tree(root) == before


def test_q03_two_way_only_left_right_auto(tmp_path: Path):
    root = tmp_path / "root"
    _make_order(root, "po_aa")
    _make_order(root, "po_bb", {"tags": ["v1", "right"]})
    _rewrite_order(root, "po_aa", lambda d: (d.pop("tags", None), d.pop("parameters", None)))
    _rewrite_order(root, "po_bb", lambda d: (d.pop("gates", None), d.pop("parameters", None)))
    before = _tree(root)
    res = _plan(root, "po_aa", "po_bb")
    assert res["conflicts"] == []
    assert res["unchanged_fields"] == ["title", "intent", "inputs", "recipe", "parameters", "targets"]
    changes = {c["path"]: c for c in res["changes"]}
    assert list(changes) == ["$.gates", "$.tags"]
    g = changes["$.gates"]
    assert g["state"] == "only_left" and g["left_present"] is True and g["right_present"] is False
    assert g["left"] == [{"id": "preflight", "mode": "block"}] and g["right"] is None
    t = changes["$.tags"]
    assert t["state"] == "only_right" and t["left_present"] is False and t["right_present"] is True
    assert t["left"] is None and t["right"] == ["v1", "right"]
    assert "base" not in g and "base_present" not in g
    assert res["summary"] == {"total": 2, "conflict": 0, "only_left": 1, "only_right": 1, "auto_mergeable": 2, "unchanged": 6}
    assert _tree(root) == before
    m = _ok(_cli(root, "apply", "--left", "po_aa", "--right", "po_bb", "--order-id", "po_auto", "--id", "om_auto-0001",
                 "--by", "human:alice", "--at", AT2, "--confirm"))
    assert m["choices"] == {} and m["auto_fields"] == ["$.gates", "$.tags"]
    o = m["merged_order"]
    assert o["id"] == "po_auto" and o["revision"] == 1 and o["state"] == "draft" and o["runs"] == []
    assert o["gates"] == [{"id": "preflight", "mode": "block"}]
    assert o["tags"] == ["v1", "right"]
    assert "parameters" not in o
    assert m["receipt"]["choices"] == {} and m["receipt"]["auto_fields"] == ["$.gates", "$.tags"]
    m2 = _ok(_cli(root, "apply", "--left", "po_aa", "--right", "po_bb", "--choices", "{}", "--order-id", "po_auto2",
                  "--id", "om_auto-0002", "--at", AT2, "--confirm"))
    assert m2["merged_order"]["gates"] == o["gates"] and m2["merged_order"]["tags"] == o["tags"]
    assert m2["merged_order_id"] != o["id"]


def test_q04_conflicts_detected_never_silent(tmp_path: Path):
    root = tmp_path / "root"
    _make_order(root, "po_left", {"title": "左标题", "intent": "左目标", "parameters": {"audience": "kids", "rounds": 2},
                                  "inputs": [{"slot": "brief", "uri": "inputs/left.md", "digest": "1" * 64, "kind": "file"}]})
    _make_order(root, "po_right", {"title": "右标题", "intent": "右目标", "parameters": {"audience": "adults", "rounds": 3},
                                   "inputs": [{"slot": "brief", "uri": "inputs/right.md", "digest": "2" * 64, "kind": "file"}]})
    before = _tree(root)
    res = _plan(root, "po_left", "po_right")
    jsonschema.validate(res, _read(PSCHEMA))
    changes = {c["path"]: c for c in res["changes"]}
    assert list(changes) == ["$.title", "$.intent", "$.inputs", "$.parameters"]
    for p in changes:
        assert changes[p]["state"] == "conflict"
        assert changes[p]["left"] != changes[p]["right"]
        assert changes[p]["left_present"] is True and changes[p]["right_present"] is True
        assert "base" not in changes[p]
    assert res["conflicts"] == ["$.title", "$.intent", "$.inputs", "$.parameters"]
    assert res["unchanged_fields"] == ["recipe", "targets", "gates", "tags"]
    assert res["summary"] == {"total": 4, "conflict": 4, "only_left": 0, "only_right": 0, "auto_mergeable": 0, "unchanged": 4}
    assert changes["$.intent"]["left"] == "左目标" and changes["$.intent"]["right"] == "右目标"
    assert changes["$.parameters"]["left"] == {"audience": "kids", "rounds": 2}
    assert changes["$.parameters"]["right"] == {"audience": "adults", "rounds": 3}
    assert changes["$.inputs"]["left"][0]["uri"] == "inputs/left.md"
    assert changes["$.title"]["left"] == "左标题" and changes["$.title"]["right"] == "右标题"
    assert om.validate_plan(res) == []
    flat = json.dumps(res, ensure_ascii=False)
    assert "resolved" not in flat and "chosen" not in flat
    assert _tree(root) == before
    assert not (root / "order-merges").exists()


def test_q05_base_three_way_series_lca_and_explicit(tmp_path: Path):
    root = tmp_path / "root"
    _make_order(root, "po_base", title="基底单")
    env = run_cli("--json", "production-series", "--root", str(root), "create", "--from-order", "po_base",
                  "--name", "V706 三路系列", "--id", "ps_v706", "--at", AT, "--confirm")
    assert env.envelope()["ok"] is True, env.stderr[:800]
    overwrites_left = {"intent": "左改目标", "gates": [{"id": "preflight", "mode": "warn"}]}
    overwrites_right = {"intent": "右改目标", "parameters": {"audience": "adults", "rounds": 1},
                        "gates": [{"id": "preflight", "mode": "warn"}], "tags": ["v1", "right"]}
    for oid, ov in (("po_left", overwrites_left), ("po_right", overwrites_right)):
        e = run_cli("--json", "production-series", "--root", str(root), "next", "--from", "po_base",
                    "--overrides", json.dumps(ov, ensure_ascii=False), "--order-id", oid, "--at", AT, "--confirm")
        assert e.envelope()["ok"] is True, e.stderr[:800]
    base_digest = digest(_read(root / "orders" / "po_base.json"))
    auto = _plan(root, "po_left", "po_right")
    assert auto["base"] == {"order_id": "po_base", "digest": base_digest, "source": "series_lca"}
    ch = {c["path"]: c for c in auto["changes"]}
    assert list(ch) == ["$.intent", "$.parameters", "$.tags"]
    assert ch["$.intent"]["state"] == "conflict"
    assert ch["$.intent"]["base"] == "共同目标"
    assert ch["$.intent"]["left"] == "左改目标" and ch["$.intent"]["right"] == "右改目标"
    assert ch["$.intent"]["base_present"] is True
    assert ch["$.parameters"]["state"] == "only_right"
    assert ch["$.parameters"]["base"] == {"audience": "kids", "rounds": 1}
    assert ch["$.parameters"]["left"] == {"audience": "kids", "rounds": 1}
    assert ch["$.parameters"]["right"] == {"audience": "adults", "rounds": 1}
    assert ch["$.tags"]["state"] == "only_right"
    assert auto["conflicts"] == ["$.intent"]
    assert auto["summary"] == {"total": 3, "conflict": 1, "only_left": 0, "only_right": 2, "auto_mergeable": 2, "unchanged": 5}
    assert auto["unchanged_fields"] == ["title", "inputs", "recipe", "targets", "gates"]
    assert om.validate_plan(auto) == []
    expl = _plan(root, "po_left", "po_right", "--base", "po_base")
    assert expl["base"] == {"order_id": "po_base", "digest": base_digest, "source": "explicit"}
    assert [(c["path"], c["state"]) for c in expl["changes"]] == [(c["path"], c["state"]) for c in auto["changes"]]
    assert expl["conflicts"] == auto["conflicts"]
    assert expl["plan_digest"] != auto["plan_digest"]
    two = _plan(root, "po_left", "po_right", "--no-base")
    assert two["base"] is None
    assert two["conflicts"] == ["$.intent", "$.parameters", "$.tags"]
    assert two["summary"]["conflict"] == 3
    assert all("base" not in c for c in two["changes"])
    m = _do_merge(root, "po_left", "po_right", '{"$.intent":"right"}', "po_3way", "om_three-0001")
    assert m["plan"]["base"]["order_id"] == "po_base"
    o = m["merged_order"]
    assert o["intent"] == "右改目标"
    assert o["parameters"] == {"audience": "adults", "rounds": 1}
    assert o["tags"] == ["v1", "right"]
    assert o["gates"] == [{"id": "preflight", "mode": "warn"}]
    assert m["receipt"]["base_order_id"] == "po_base" and m["receipt"]["base_digest"] == base_digest
    assert m["receipt"]["choices"] == {"$.intent": "right"}
    _err(_cli(root, "plan", "--left", "po_left", "--right", "po_right", "--base", "po_base", "--no-base"), "NF-OMG-009")


def test_q06_missing_and_invalid_choices_reject_zero_write(tmp_path: Path):
    root = tmp_path / "root"
    left, right = _conflict_pair(root)
    before = _tree(root)
    plan = _plan(root, left, right)
    assert plan["conflicts"] == ["$.intent", "$.parameters"]

    def apply(choices: str | None, oid: str, mid: str, extra: tuple[str, ...] = (), confirm: bool = True):
        args = ["apply", "--left", left, "--right", right, "--order-id", oid, "--id", mid,
                "--by", "human:alice", "--at", AT2]
        if choices is not None:
            args += ["--choices", choices]
        if confirm:
            args.append("--confirm")
        args += list(extra)
        return _cli(root, *args)

    e = _err(apply(None, "po_should-not-exist", "om_fail-000000000001"), "NF-OMG-006")
    r = e["result"]
    assert r["missing"] == ["$.intent", "$.parameters"] and r["unresolved"] == ["$.intent", "$.parameters"]
    assert r["unknown"] == [] and r["invalid"] == [] and r["duplicate"] == []
    assert r["order_written"] is False and r["plan_written"] is False and r["receipt_written"] is False
    assert r["plan_id"] == plan["id"] and r["plan_digest"] == plan["plan_digest"]
    assert _tree(root) == before and not (root / "order-merges").exists()
    e = _err(apply("{}", "po_should-not-exist", "om_fail-000000000002"), "NF-OMG-006")
    assert e["result"]["unresolved"] == ["$.intent", "$.parameters"]
    assert _tree(root) == before
    e = _err(apply('{"$.intent":"left"}', "po_should-not-exist", "om_fail-000000000003"), "NF-OMG-006")
    assert e["result"]["missing"] == ["$.parameters"] and e["result"]["unresolved"] == ["$.parameters"]
    assert _tree(root) == before
    for bad in ("", "both", "manual", "LEFT", None, True, 1, [], {"value": "left"}, {"left": 1}):
        choice = json.dumps({"$.intent": bad, "$.parameters": "left"}, ensure_ascii=False)
        e = _err(apply(choice, "po_should-not-exist", "om_fail-000000000004"), "NF-OMG-006")
        assert e["result"]["missing"] == []
        assert e["result"]["invalid"] and e["result"]["invalid"][0]["path"] == "$.intent", bad
        assert e["result"]["unresolved"] == ["$.intent"], bad
        assert _tree(root) == before and not (root / "order-merges").exists()
    for choice in ('{"$.intent":{"manual":5},"$.parameters":"left"}',
                   '{"$.intent":"left","$.parameters":{"manual":null}}'):
        e = _err(apply(choice, "po_should-not-exist", "om_fail-000000000005"), "NF-OMG-006")
        assert e["result"]["invalid"], choice
        assert e["result"]["order_written"] is False
        assert _tree(root) == before and not (root / "order-merges").exists()
    e = _err(apply('{"$.intent":"left","$.parameters":"left"}', "po_should-not-exist", "om_fail-000000000006", confirm=False), "NF-OMG-007")
    assert _tree(root) == before
    e = _err(apply('{"$.intent":"left","$.parameters":"left"}', "po_should-not-exist", "om_fail-000000000007", extra=("--by", "   ")), "NF-OMG-007")
    assert _tree(root) == before and not (root / "order-merges").exists()
    ok = _do_merge(root, left, right, '{"$.intent":"left","$.parameters":"left"}', "po_good-after", "om_good-0001")
    assert ok["merged_order_id"] == "po_good-after" and (root / "orders" / "po_good-after.json").is_file()
    assert sorted(p.name for p in (root / "order-merges").glob("om_*.json")) == ["om_good-0001.json"]


def test_q07_unknown_duplicate_malformed_choices_reject(tmp_path: Path):
    root = tmp_path / "root"
    left, right = _conflict_pair(root)
    _rewrite_order(root, left, lambda d: d.pop("tags", None))
    plan = _plan(root, left, right)
    assert plan["conflicts"] == ["$.intent", "$.parameters"]
    assert any(c["path"] == "$.tags" and c["state"] == "only_right" for c in plan["changes"])
    before = _tree(root)

    def attempt(choices: str, stdin: bytes | None = None, oid: str = "po_bad", mid: str = "om_bad-0001"):
        return _cli(root, "apply", "--left", left, "--right", right, "--choices", choices,
                    "--order-id", oid, "--id", mid, "--at", AT2, "--confirm", stdin=stdin)

    for ch in ('{"$.intent":"left","$.parameters":"left","$.tags":"left"}',
               '{"$.intent":"left","$.parameters":"left","$.nope":"left"}'):
        e = _err(attempt(ch), "NF-OMG-006")
        assert e["result"]["unknown"], ch
        assert e["result"]["missing"] == []
        assert _tree(root) == before
    dup_inline = '{"$.intent":"left","$.intent":"right","$.parameters":"left"}'
    e = _err(attempt(dup_inline), "NF-OMG-006")
    assert e["result"]["duplicate"] == ["$.intent"], e["result"]
    assert "重复键" in e["error"]["message"]
    dupfile = root.parent / "dup-choices.json"
    dupfile.write_text(dup_inline, encoding="utf-8")
    e = _err(attempt("@" + str(dupfile)), "NF-OMG-006")
    assert e["result"]["duplicate"] == ["$.intent"]
    e = _err(attempt("-", stdin=dup_inline.encode("utf-8")), "NF-OMG-006")
    assert e["result"]["duplicate"] == ["$.intent"]
    assert _tree(root) == before
    for bad in ('{"$.intent":', '["$.intent"]', '"left"', "null", "123", ""):
        e = _err(attempt(bad), "NF-OMG-006")
        assert _tree(root) == before
    e = _err(attempt("@" + str(root / "no-such-choices.json")), "NF-OMG-006")
    assert _tree(root) == before
    e = _err(attempt('{"$.intent":"left","$.bogus":"left"}'), "NF-OMG-006")
    assert e["result"]["unknown"] == ["$.bogus"] and e["result"]["missing"] == ["$.parameters"]
    assert _tree(root) == before and not (root / "order-merges").exists()
    ok = _do_merge(root, left, right, '{"$.intent":"right","$.parameters":"right"}', "po_ok", "om_ok-0001")
    assert ok["merged_order"]["intent"] == "右目标"
    assert ok["merged_order"]["parameters"] == {"audience": "adults", "rounds": 3}
    assert ok["merged_order"]["tags"] == ["v1"]


def test_q08_valid_choices_create_new_merged_order(tmp_path: Path):
    root = tmp_path / "root"
    res = _merged_case(root)
    jsonschema.validate(res["plan"], _read(PSCHEMA))
    jsonschema.validate(res["receipt"], _read(RSCHEMA))
    assert res["schema"] == "nf-order-merge-apply/1" and res["action"] == "merged"
    assert res["merge_id"] == "om_0000000000000001"
    o = res["merged_order"]
    assert o["schema"] == "nf-production-order/1"
    assert o["id"] == "po_merged" and o["id"] not in {"po_left", "po_right"}
    assert o["revision"] == 1 and o["state"] == "draft" and o["runs"] == [] and o["release_digest"] is None
    assert o["title"] == "共同标题" and o["intent"] == "左目标"
    assert o["parameters"] == {"audience": "teens", "rounds": 4, "note": "manual"}
    assert o["tags"] == ["v1", "right-tag"]
    assert o["inputs"] == _base_patch()["inputs"] and o["recipe"] == _base_patch()["recipe"]
    assert o["targets"] == _base_patch()["targets"] and o["gates"] == _base_patch()["gates"]
    assert res["choices"] == {"$.intent": "left", "$.parameters": {"manual": {"audience": "teens", "rounds": 4, "note": "manual"}}}
    assert res["auto_fields"] == ["$.tags"]
    assert [h["action"] for h in o["history"]] == ["created", "merged"]
    assert all(h["actor"] == "human:alice" and h["revision"] == 1 and h["at"] == AT2 for h in o["history"])
    disk = _read(root / "orders" / "po_merged.json")
    assert disk == o and digest(disk) == res["merged_order_digest"] == res["canonical_digest"]
    assert res["receipt"]["merged_order_digest"] == digest(disk)
    ck = run_cli("--json", "order", "--root", str(root), "check", "po_merged")
    assert ck.envelope()["ok"] is True and ck.envelope()["result"].get("valid") is True
    res2 = _do_merge(root, "po_left", "po_right", '{"$.intent":"right","$.parameters":"right"}',
                     "po_merged2", "om_0000000000000002")
    o2 = res2["merged_order"]
    assert o2["id"] == "po_merged2" and o2["intent"] == "右目标"
    assert o2["parameters"] == {"audience": "adults", "rounds": 3}
    assert o2["tags"] == ["v1", "right-tag"]
    assert res2["choices"] == {"$.intent": "right", "$.parameters": "right"}
    assert res2["plan"]["plan_digest"] == res["plan"]["plan_digest"]
    assert res2["receipt"]["receipt_digest"] != res["receipt"]["receipt_digest"]
    assert o2["id"] != o["id"]
    ck2 = run_cli("--json", "order", "--root", str(root), "check", "po_merged2")
    assert ck2.envelope()["ok"] is True and ck2.envelope()["result"].get("valid") is True


def test_q09_parents_bytes_and_digests_unchanged(tmp_path: Path):
    root = tmp_path / "root"
    left, right = _conflict_pair(root)
    lp, rp = root / "orders" / f"{left}.json", root / "orders" / f"{right}.json"
    lb, rb = lp.read_bytes(), rp.read_bytes()
    ld, rd = digest(_read(lp)), digest(_read(rp))
    before = _tree(root)
    p = _plan(root, left, right)
    assert _tree(root) == before
    _err(_cli(root, "apply", "--left", left, "--right", right, "--choices", '{"$.intent":"left"}',
              "--order-id", "po_nope", "--id", "om_nope-0001", "--at", AT2, "--confirm"), "NF-OMG-006")
    assert lp.read_bytes() == lb and rp.read_bytes() == rb
    assert _tree(root) == before
    m = _do_merge(root, left, right, '{"$.intent":"left","$.parameters":{"manual":{"audience":"x"}}}',
                  "po_mm", "om_keep-parents-0001")
    assert lp.read_bytes() == lb and rp.read_bytes() == rb
    assert digest(_read(lp)) == ld == p["left"]["digest"] == m["receipt"]["left_digest"]
    assert digest(_read(rp)) == rd == p["right"]["digest"] == m["receipt"]["right_digest"]
    after = _tree(root)
    for k, v in before.items():
        assert after.get(k) == v, k
    new_keys = set(after) - set(before)
    assert new_keys == {"orders/po_mm.json", "order-merges/om_keep-parents-0001.json",
                        "order-merges/plans/" + p["id"] + ".json"}
    pb = (root / "order-merges" / "plans" / (p["id"] + ".json")).read_bytes()
    m2 = _do_merge(root, left, right, '{"$.intent":"right","$.parameters":"right"}', "po_mm2", "om_keep-parents-0002")
    assert m2["reused_plan"] is True and m2["plan_written"] is False
    assert (root / "order-merges" / "plans" / (p["id"] + ".json")).read_bytes() == pb
    assert lp.read_bytes() == lb and rp.read_bytes() == rb
    assert digest(_read(lp)) == ld and digest(_read(rp)) == rd


def test_q10_merged_valid_release_and_reconstruct(tmp_path: Path):
    root = tmp_path / "root"
    m = _merged_case(root, oid="po_release", mid="om_release-0001")
    oid = m["merged_order_id"]
    ck = run_cli("--json", "order", "--root", str(root), "check", oid)
    env = ck.envelope()
    assert env["ok"] is True and env["result"].get("valid") is True, env
    rel = run_cli("--json", "order", "--root", str(root), "release", oid, "--at", AT3)
    assert rel.envelope()["ok"] is True, rel.stderr[:800]
    released = _read(root / "orders" / f"{oid}.json")
    assert released["state"] == "released" and released["release_digest"] and len(released["release_digest"]) == 64
    assert released["release_digest"] == digest({k: released[k] for k in ("inputs", "recipe", "parameters", "targets", "gates")})
    assert [h["action"] for h in released["history"]][:2] == ["created", "merged"]
    assert released["history"][-1]["action"] == "released"
    v = _ok(_cli(root, "verify", m["merge_id"]))
    assert v["verified"] is True and v["merged_order_state"] == "released"
    assert v["lifecycle_changed_since_merge"] is True
    assert v["merged_order_digest"] == m["merged_order_digest"] != v["merged_order_current_digest"]
    assert v["checks"]["merged_order_digest_matches_record"] is False
    assert v["checks"]["merged_order_valid"] is True and v["checks"]["parents_unchanged"] is True
    sh = _ok(_cli(root, "show", m["merge_id"]))
    assert sh["verified"] is True and sh["merged_order"]["valid"] is True
    assert sh["merged_order"]["state"] == "released" and sh["merged_order"]["digest_matches_created"] is False
    m2 = _ok(_cli(root, "apply", "--left", "po_left", "--right", "po_right", "--choices", CHOICES_FULL,
                  "--order-id", "po_rebuild", "--id", "om_rebuild-0001", "--at", AT3, "--confirm"))
    a, b = m["merged_order"], m2["merged_order"]
    assert m2["plan"]["plan_digest"] == m["plan"]["plan_digest"]
    for f in FIELDS:
        assert a.get(f) == b.get(f), f
    assert b["id"] != a["id"] and b["state"] == "draft"
    ck2 = run_cli("--json", "order", "--root", str(root), "check", "po_rebuild")
    assert ck2.envelope()["ok"] is True and ck2.envelope()["result"].get("valid") is True
    assert _read(root / "orders" / f"{oid}.json")["state"] == "released"


def test_q11_lineage_receipt_show_list_verify(tmp_path: Path):
    root = tmp_path / "root"
    m = _merged_case(root, oid="po_lineage", mid="om_lineage-0001")
    plan, receipt = m["plan"], m["receipt"]
    rpath = root / "order-merges" / "om_lineage-0001.json"
    ppath = root / "order-merges" / "plans" / (plan["id"] + ".json")
    assert _read(rpath) == receipt and _read(ppath) == plan
    jsonschema.validate(receipt, _read(RSCHEMA))
    assert om.validate_receipt(receipt) == [] and om.receipt_digest(receipt) == receipt["receipt_digest"]
    assert receipt["merge_id"] == "om_lineage-0001" and receipt["plan_id"] == plan["id"]
    assert receipt["plan_digest"] == plan["plan_digest"]
    assert receipt["left_order_id"] == "po_left" and receipt["left_digest"] == plan["left"]["digest"]
    assert receipt["right_order_id"] == "po_right" and receipt["right_digest"] == plan["right"]["digest"]
    assert receipt["base_order_id"] is None and receipt["base_digest"] is None
    assert receipt["choices"] == {"$.intent": "left", "$.parameters": {"manual": {"audience": "teens", "rounds": 4, "note": "manual"}}}
    assert receipt["auto_fields"] == ["$.tags"]
    assert receipt["merged_order_id"] == "po_lineage"
    assert receipt["merged_order_digest"] == digest(_read(root / "orders" / "po_lineage.json"))
    assert receipt["at"] == AT2 and receipt["by"] == "human:alice"
    order = _read(root / "orders" / "po_lineage.json")
    assert [h["action"] for h in order["history"]] == ["created", "merged"]
    detail = order["history"][1]["detail"]
    for needle in ("om_lineage-0001", plan["id"], plan["plan_digest"], "po_left@" + plan["left"]["digest"],
                   "po_right@" + plan["right"]["digest"], "$.intent", "$.tags"):
        assert needle in detail, needle
    sh = _ok(_cli(root, "show", "om_lineage-0001"))
    assert sh["schema"] == "nf-order-merge-show/1" and sh["verified"] is True
    assert sh["receipt"] == receipt and sh["plan"] == plan
    assert sh["recomputed_receipt_digest"] == receipt["receipt_digest"]
    assert sh["recomputed_plan_digest"] == plan["plan_digest"]
    assert sh["choices"] == receipt["choices"] and sh["auto_fields"] == ["$.tags"]
    assert sh["merged_order"]["order_id"] == "po_lineage" and sh["merged_order"]["valid"] is True
    assert sh["merged_order"]["exists"] is True and sh["merged_order"]["digest_matches_created"] is True
    assert sh["left"]["unchanged"] is True and sh["right"]["unchanged"] is True
    assert sh["plan_current_match"] is True and sh["recomputed_current_plan_digest"] == plan["plan_digest"]
    assert all(sh["checks"].values()), sh["checks"]
    sp = _ok(_cli(root, "show", plan["id"]))
    assert sp["schema"] == "nf-order-merge-plan-show/1" and sp["plan"] == plan and sp["verified"] is True
    assert sp["plan_digest"] == plan["plan_digest"] and sp["recomputed_digest"] == plan["plan_digest"]
    v = _ok(_cli(root, "verify", "om_lineage-0001"))
    assert v["schema"] == "nf-order-merge-verify/1" and v["verified"] is True
    assert all(v["checks"].values()), v["checks"]
    assert v["merged_order_valid"] is True and v["lifecycle_changed_since_merge"] is False
    assert v["left"]["unchanged"] is True and v["right"]["unchanged"] is True
    lst = _ok(_cli(root, "list"))
    assert lst["schema"] == "nf-order-merge-list/1" and lst["total"] == 1
    assert lst["valid_count"] == 1 and lst["invalid_count"] == 0 and lst["invalid"] == []
    row = lst["merges"][0]
    assert row["merge_id"] == "om_lineage-0001" and row["merged_order_id"] == "po_lineage"
    assert row["choice_count"] == 2 and row["auto_fields"] == ["$.tags"]
    assert row["receipt_digest"] == receipt["receipt_digest"] and row["plan_id"] == plan["id"]
    again = _ok(_cli(root, "list"))
    assert again == lst
    assert lst["list_digest"] == digest({"merges": lst["merges"], "invalid": []})
    empty_root = tmp_path / "empty"
    el = _ok(_cli(empty_root, "list"))
    assert el["total"] == 0 and el["valid_count"] == 0 and el["invalid_count"] == 0 and el["merges"] == []
    assert el["list_digest"] == digest({"merges": [], "invalid": []})


def test_q12_tamper_plan_receipt_fail_closed_and_recover(tmp_path: Path):
    root = tmp_path / "root"
    m = _merged_case(root, oid="po_tamper", mid="om_tamper-0001")
    plan, receipt = m["plan"], m["receipt"]
    rpath = root / "order-merges" / "om_tamper-0001.json"
    ppath = root / "order-merges" / "plans" / (plan["id"] + ".json")
    mpath = root / "orders" / "po_tamper.json"
    rb, pb, mb = rpath.read_bytes(), ppath.read_bytes(), mpath.read_bytes()
    lb = (root / "orders" / "po_left.json").read_bytes()

    def restore():
        rpath.write_bytes(rb)
        ppath.write_bytes(pb)
        mpath.write_bytes(mb)
        (root / "orders" / "po_left.json").write_bytes(lb)

    def list_invalid(code: str):
        lst = _ok(_cli(root, "list"))
        assert lst["valid_count"] == 0 and lst["invalid_count"] == 1, lst
        assert lst["invalid"][0]["error"]["code"] == code, lst["invalid"]
        assert lst["invalid"][0]["file"] == "om_tamper-0001.json"
        assert lst["merges"] == []

    d = _read(rpath); d["by"] = "mallory"; _write_json(rpath, d)
    _err(_cli(root, "show", "om_tamper-0001"), "NF-OMG-003")
    _err(_cli(root, "verify", "om_tamper-0001"), "NF-OMG-003")
    list_invalid("NF-OMG-003")
    restore()
    d = _read(rpath); d["merge_id"] = "om_tamper-9999"; _write_json(rpath, d)
    _err(_cli(root, "show", "om_tamper-0001"), "NF-OMG-003")
    restore()
    d = _read(rpath); d["receipt_digest"] = "0" * 64; _write_json(rpath, d)
    _err(_cli(root, "show", "om_tamper-0001"), "NF-OMG-003")
    list_invalid("NF-OMG-003")
    restore()
    d = _read(ppath); d["changes"][0]["left"] = "tampered-left"; _write_json(ppath, d)
    _err(_cli(root, "show", "om_tamper-0001"), "NF-OMG-003")
    _err(_cli(root, "verify", "om_tamper-0001"), "NF-OMG-003")
    list_invalid("NF-OMG-003")
    restore()
    d = _read(ppath); d["plan_digest"] = "0" * 64; _write_json(ppath, d)
    _err(_cli(root, "show", "om_tamper-0001"), "NF-OMG-003")
    restore()
    ppath.write_text("{not-json", encoding="utf-8")
    _err(_cli(root, "show", "om_tamper-0001"), "NF-OMG-003")
    restore()
    ppath.unlink()
    _err(_cli(root, "show", "om_tamper-0001"), "NF-OMG-002")
    _err(_cli(root, "verify", "om_tamper-0001"), "NF-OMG-002")
    list_invalid("NF-OMG-002")
    restore()
    d = _read(rpath); d["plan_digest"] = "a" * 64; d["receipt_digest"] = om.receipt_digest(d); _write_json(rpath, d)
    assert om.validate_receipt(d) == []
    _err(_cli(root, "show", "om_tamper-0001"), "NF-OMG-010")
    _err(_cli(root, "verify", "om_tamper-0001"), "NF-OMG-010")
    list_invalid("NF-OMG-010")
    restore()
    mpath.unlink()
    sh = _ok(_cli(root, "show", "om_tamper-0001"))
    assert sh["verified"] is False and sh["merged_order"]["exists"] is False
    assert sh["checks"]["merged_order_exists"] is False and sh["checks"]["merged_order_valid"] is False
    _err(_cli(root, "verify", "om_tamper-0001"), "NF-OMG-011")
    restore()
    d = _read(mpath); d["state"] = "bogus"; _write_json(mpath, d)
    sh = _ok(_cli(root, "show", "om_tamper-0001"))
    assert sh["verified"] is False and sh["merged_order"]["valid"] is False
    _err(_cli(root, "verify", "om_tamper-0001"), "NF-OMG-011")
    restore()
    rel = run_cli("--json", "order", "--root", str(root), "release", "po_left", "--at", AT3)
    assert rel.envelope()["ok"] is True, rel.stderr[:500]
    sh = _ok(_cli(root, "show", "om_tamper-0001"))
    assert sh["verified"] is False
    assert sh["parents_unchanged"] is False and sh["left"]["unchanged"] is False
    assert sh["plan_current_match"] is False and sh["plan"]["plan_digest"] == plan["plan_digest"]
    _err(_cli(root, "verify", "om_tamper-0001"), "NF-OMG-010")
    restore()
    assert _ok(_cli(root, "verify", "om_tamper-0001"))["verified"] is True
    assert _read(rpath) == receipt and _read(ppath) == plan


def test_q13_cli_human_file_stdin_path_errors(tmp_path: Path):
    root = tmp_path / "root"
    left, right = _conflict_pair(root)
    hp = _cli(root, "plan", "--left", left, "--right", right, human=True)
    assert hp.returncode == 0 and "CONFLICT" in hp.stdout and "$.intent" in hp.stdout and "只读零写" in hp.stdout
    cf = root / "choices-at.json"
    cf.write_text(CHOICES_FULL, encoding="utf-8")
    r1 = _cli(root, "apply", "--left", left, "--right", right, "--choices", "@" + str(cf),
              "--order-id", "po_cli1", "--id", "om_cli-0001", "--by", "human:alice", "--at", AT2, "--confirm")
    m1 = _ok(r1)
    assert m1["merged_order"]["intent"] == "左目标" and m1["merged_order"]["parameters"]["rounds"] == 4
    r2 = _cli(root, "apply", "--left", left, "--right", right, "--choices", "-",
              "--order-id", "po_cli2", "--id", "om_cli-0002", "--at", AT2, "--confirm",
              stdin=CHOICES_FULL.encode("utf-8"))
    m2 = _ok(r2)
    assert m2["merged_order_id"] == "po_cli2" and m2["merged_order"]["intent"] == "左目标"
    cp = root / "choices-path.json"
    cp.write_text('{"$.intent":"right","$.parameters":"right"}', encoding="utf-8")
    r3 = _cli(root, "apply", "--left", left, "--right", right, "--choices", str(cp),
              "--order-id", "po_cli3", "--id", "om_cli-0003", "--at", AT2, "--confirm")
    m3 = _ok(r3)
    assert m3["merged_order"]["intent"] == "右目标" and m3["merged_order"]["parameters"]["rounds"] == 3
    ha = _cli(root, "apply", "--left", left, "--right", right, "--choices", CHOICES_FULL,
              "--order-id", "po_cli4", "--id", "om_cli-0004", "--at", AT2, "--confirm", human=True)
    assert ha.returncode == 0 and "order-merge 完成" in ha.stdout and "om_cli-0004" in ha.stdout and "po_cli4" in ha.stdout
    hs = _cli(root, "show", "om_cli-0004", human=True)
    assert hs.returncode == 0 and "verified=True" in hs.stdout and "checks:" in hs.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "om_cli-0004" in hl.stdout and "total=4" in hl.stdout
    hv = _cli(root, "verify", "om_cli-0004", human=True)
    assert hv.returncode == 0 and "verified=True" in hv.stdout and "merged_digest_recorded=" in hv.stdout
    sp = _ok(_cli(root, "show", m1["plan"]["id"]))
    assert sp["plan"] == m1["plan"]
    _err(_cli(root, "plan", "--left", "po_missing", "--right", right), "NF-OMG-004")
    _err(_cli(root, "plan", "--left", "bad-id", "--right", right), "NF-OMG-004")
    _err(_cli(root, "apply", "--left", "po_missing", "--right", right, "--order-id", "po_xx", "--id", "om_x-0001",
              "--at", AT2, "--confirm"), "NF-OMG-004")
    _write_json(root / "orders" / "po_broken.json", {"schema": "nf-production-order/1", "id": "po_broken"})
    _err(_cli(root, "plan", "--left", "po_broken", "--right", right), "NF-OMG-005")
    _err(_cli(root, "apply", "--left", left, "--right", right, "--choices", CHOICES_FULL,
              "--order-id", "bad id", "--id", "om_z-0001", "--at", AT2, "--confirm"), "NF-OMG-009")
    _err(_cli(root, "apply", "--left", left, "--right", right, "--choices", CHOICES_FULL,
              "--order-id", "po_cli5", "--id", "bad", "--at", AT2, "--confirm"), "NF-OMG-009")
    _err(_cli(root, "show", "om_nope-0001"), "NF-OMG-002")
    _err(_cli(root, "verify", "om_nope-0001"), "NF-OMG-002")
    _err(_cli(root, "show", "bogus-ref"), "NF-OMG-002")
    before = _tree(root)
    _err(_cli(root, "apply", "--left", left, "--right", right, "--choices", CHOICES_FULL,
              "--order-id", "po_cli-should-not", "--id", "om_cli-0001", "--at", AT3, "--confirm"), "NF-OMG-008")
    assert _tree(root) == before
    _err(_cli(root, "apply", "--left", left, "--right", right, "--choices", CHOICES_FULL,
              "--order-id", "po_cli1", "--id", "om_cli-should-not", "--at", AT3, "--confirm"), "NF-OMG-008")
    assert _tree(root) == before
    _err(_cli(root, "apply", "--left", left, "--right", right, "--choices", CHOICES_FULL,
              "--order-id", left, "--id", "om_cli-should-not2", "--at", AT3, "--confirm"), "NF-OMG-008")
    assert _tree(root) == before
    hc = _cli(root, "apply", "--left", left, "--right", right, "--choices", CHOICES_FULL,
              "--order-id", "po_cli-should-not2", "--id", "om_cli-should-not3", "--at", AT3, human=True)
    assert hc.returncode == 3 and "confirm" in (hc.stdout + hc.stderr)
    assert _tree(root) == before


def test_q14_perf_docs_plan_and_regression(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    head = "## 68. " + BT + "nf order-merge" + BT
    assert head in cli_text
    sec = cli_text.split(head, 1)[1]
    for needle in ("nf-order-merge-plan/1", "nf-order-merge-receipt/1", "order-merge plan", "order-merge apply",
                   "order-merge show", "order-merge list", "order-merge verify", "NF-OMG-001", "NF-OMG-006",
                   "left/right", "manual", "order-merges", "未做/偏差"):
        assert needle in sec, needle
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "## 10. 收口" in plan_text
    sec10 = plan_text.split("## 10. 收口", 1)[1]
    for needle in ("V7-06", "S1", "S5", "order_merge.py", "test_v7_06_e2e.py", "14 passed", "未做"):
        assert needle in sec10, needle
    for cmd in ("order", "production-template", "production-series", "order-batch", "order-branch", "watch"):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and cmd in h.stdout, cmd
    ok = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    assert all("code" in c and "exit" in c for c in ok["codes"])
    assert not (SCHEMA_DIR / "nf-order-merge-plan.schema.json").exists()
    root = tmp_path / "root"
    _make_order(root, "po_perf-l", {"intent": "左目标", "parameters": {"audience": "kids", "rounds": 2}})
    _make_order(root, "po_perf-r", {"intent": "右目标", "parameters": {"audience": "adults", "rounds": 3}})
    t0 = time.perf_counter()
    first = _plan(root, "po_perf-l", "po_perf-r")
    for _ in range(8):
        again = _plan(root, "po_perf-l", "po_perf-r")
        assert again["plan_digest"] == first["plan_digest"]
    plan_elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_06_e2e.plan_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(plan_elapsed) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    merged = _do_merge(root, "po_perf-l", "po_perf-r", '{"$.intent":"left","$.parameters":"left"}',
                       "po_perf-m", "om_perf-0001")
    apply_elapsed = time.perf_counter() - t1
    perf_results.append(perf_gate.check_samples("v7_06_e2e.apply_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(apply_elapsed) * 1000.0], environment=_perf_env))
    assert merged["merged_order_id"] == "po_perf-m"
    t2 = time.perf_counter()
    for _ in range(3):
        sh = _ok(_cli(root, "show", "om_perf-0001"))
        assert sh["verified"] is True
        v = _ok(_cli(root, "verify", "om_perf-0001"))
        assert v["verified"] is True
        l = _ok(_cli(root, "list"))
        assert l["valid_count"] == 1
    query_elapsed = time.perf_counter() - t2
    perf_results.append(perf_gate.check_samples("v7_06_e2e.query_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(query_elapsed) * 1000.0], environment=_perf_env))
    print(f"V7-06 perf: plan_x9={plan_elapsed:.2f}s apply={apply_elapsed:.2f}s query_x3={query_elapsed:.2f}s")
    perf_gate.enforce(perf_results)
