"""V7-02 生产系列 / 生产链（nf-production-series/1）e2e（14 道）。

覆盖 S1–S5：
1 schema 闭合/夹具/help/错误码；2 create 从 root order 建系列 + 重复/缺 confirm 零写；
3 next 全字段继承 + 父单字节/digest 不变；4 override 整字段替换 + 字段路径级 diff；
5 多代链 + 每代父单不变；6 同一父多子（分支）+ tree 节点/边/depth/branches；
7 ancestors 按序前序链（root→自身）+ 任意节点；8 未知/坏父单、非系列订单、坏 id/name 拒绝零写；
9 非法 overrides/缺 confirm 全部零写；10 嵌套继承链（累加差异）+ 相同单 diff 空；
11 任意两单 diff（兄弟/跨分支/反转）+ diff_digest 复算 + 继承 vs 覆盖；12 tamper digest 与环/孤儿 fail-closed；
13 CLI 人读/list/show/--overrides @file/stdin + 原有 order 语义（release）回归；
14 性能 + docs §64/§10 + 既有 CLI 回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import production_series as ps  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-02_PRODUCTION_SERIES_TOP_BENCHMARK.md"
SCHEMA = SCHEMA_DIR / "production-series" / "nf-production-series.schema.json"
FX = REPO / "app" / "fixtures" / "production-series"

AT = "2026-12-18T20:00:00+08:00"
AT2 = "2026-12-18T20:05:00+08:00"
AT3 = "2026-12-18T20:10:00+08:00"
AT4 = "2026-12-18T20:15:00+08:00"
AT5 = "2026-12-18T20:20:00+08:00"
AT6 = "2026-12-18T20:25:00+08:00"
SID = "ps_test-0001"


def _cli(root: Path, *args: str):
    return run_cli("--json", "production-series", "--root", str(root), *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, env
    e = env["error"]
    assert e.get("message") and e.get("fix"), e
    return env


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _base_patch() -> dict:
    return {
        "intent": "第一季 目标",
        "inputs": [
            {"slot": "brief", "uri": "brief.md", "digest": "a" * 64, "kind": "file"},
            {"slot": "notes", "uri": None, "digest": "b" * 64, "kind": "text"},
        ],
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": {"audience": "kids", "tone": "warm", "rounds": 2},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": ["season-1", "story"],
    }


def _make_order(root: Path, tmp_path: Path, oid: str = "po_root-0001", *, title: str = "第一季",
                at: str = AT, patch: dict | None = None, release: bool = False) -> Path:
    p = _base_patch() if patch is None else patch
    pp = _write_json(tmp_path / f"{oid}-patch.json", p)
    env = run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", oid,
                  "--title", title, "--from", str(pp), "--at", at)
    assert env.envelope()["ok"] is True, env.stderr
    if release:
        rel = run_cli("--json", "order", "--root", str(root), "release", oid, "--at", at)
        assert rel.envelope()["ok"] is True, rel.stderr
    return root / "orders" / f"{oid}.json"


def _create(root: Path, root_oid: str = "po_root-0001", name: str = "儿童故事系列", sid: str = SID,
            by: str = "human:alice", at: str = AT) -> dict:
    return _ok(_cli(root, "create", "--from-order", root_oid, "--name", name, "--id", sid,
                    "--by", by, "--at", at, "--confirm"))


def _next(root: Path, from_oid: str, oid: str, overrides=None, *, label: str | None = None,
          by: str = "human:bob", at: str = AT2, human: bool = False):
    args = ["next", "--from", from_oid, "--order-id", oid, "--by", by, "--at", at, "--confirm"]
    if overrides is not None:
        args += ["--overrides", json.dumps(overrides, ensure_ascii=False)]
    if label is not None:
        args += ["--label", label]
    res = _cli(root, *args)
    if human:
        return res
    return _ok(res)


# 1. schema / fixtures / help / error codes
def test_q01_schema_closed_fixtures_help_and_error_codes():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert schema["$schema"].endswith("2020-12/schema")
    assert schema["additionalProperties"] is False
    assert schema["properties"]["schema"] == {"const": "nf-production-series/1"}
    assert schema["$defs"]["node"]["additionalProperties"] is False
    for key in ("id", "name", "root_order_id", "nodes", "series_digest"):
        assert key in schema["required"]
    for key in ("order_id", "parent_order_id", "seq", "version", "label", "inherits_from", "delta_summary", "created_at", "by"):
        assert key in schema["$defs"]["node"]["required"]
    valid = json.loads((FX / "valid" / "nf-production-series.json").read_text(encoding="utf-8"))
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(valid))
    assert errs == [], [e.message for e in errs]
    assert ps.validate_series(valid) == []
    assert valid["schema"] == "nf-production-series/1"
    assert valid["series_digest"] == ps.series_digest(valid) == digest({k: v for k, v in valid.items() if k != "series_digest"})
    assert len(valid["nodes"]) == 4 and valid["nodes"][0]["parent_order_id"] is None
    invalids = sorted((FX / "invalid").glob("*.json"))
    assert len(invalids) >= 5
    for p in invalids:
        doc = json.loads(p.read_text(encoding="utf-8"))
        assert ps.validate_series(doc), p.name
    by_name = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in invalids}
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(by_name["inv-extra-field.json"]))
    bad = ps.validate_series(by_name["inv-bad-digest.json"])
    assert [i["code"] for i in bad] == ["NF-PSR-003"], bad
    dup = ps.validate_series(by_name["inv-dup-order.json"])
    assert any("重复" in i["message"] for i in dup) and all(i["code"] == "NF-PSR-001" for i in dup), dup
    cyc = ps.validate_series(by_name["inv-cycle.json"])
    assert any("cycle" in i["message"] for i in cyc), cyc
    orp = ps.validate_series(by_name["inv-orphan.json"])
    assert any("orphan" in i["message"] for i in orp), orp
    # seq / version 不变量：手工改 seq 并重算摘要也拒绝
    badseq = copy.deepcopy(valid)
    badseq["nodes"][1]["seq"] = 9
    badseq["series_digest"] = ps.series_digest(badseq)
    iss = ps.validate_series(badseq)
    assert iss and iss[0]["code"] == "NF-PSR-001" and "seq" in iss[0]["message"], iss
    codes = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in range(1, 13):
        assert f"NF-PSR-{i:03d}" in codes and codes[f"NF-PSR-{i:03d}"]["exit"] in (1, 2, 3, 4)
    proc = run_cli("--json", "production-series", "--help")
    assert proc.returncode == 0
    for verb in ("create", "next", "list", "show", "tree", "ancestors", "diff"):
        assert verb in proc.stdout
    # 顶层 schema 计数不变（子目录存放）
    assert not (SCHEMA_DIR / "nf-production-series.schema.json").exists()


# 2. create series from root order
def test_q02_create_series_from_root_order(tmp_path):
    root = tmp_path / "root"
    root_path = _make_order(root, tmp_path)
    before_root = root_path.read_bytes()
    res = _create(root)
    d = res["series"]
    assert d["schema"] == "nf-production-series/1" and d["id"] == SID and d["name"] == "儿童故事系列"
    assert d["root_order_id"] == "po_root-0001" and d["by"] == "human:alice"
    assert len(d["nodes"]) == 1
    n0 = d["nodes"][0]
    assert n0 == {"order_id": "po_root-0001", "parent_order_id": None, "seq": 1, "version": 1, "label": "第1期",
                  "inherits_from": None, "delta_summary": None, "created_at": AT, "by": "human:alice"}
    assert d["series_digest"] == res["recomputed_digest"] == ps.series_digest(d) == digest({k: v for k, v in d.items() if k != "series_digest"})
    assert res["root_order_digest"] == digest(json.loads(before_root.decode("utf-8")))
    assert Path(res["path"]) == root / "production-series" / f"{SID}.json"
    assert json.loads(Path(res["path"]).read_text(encoding="utf-8")) == d
    assert root_path.read_bytes() == before_root, "建系列不得改根订单字节"
    # show 可由 ps_ 或 po_ 解析；list 可见
    shown = _ok(_cli(root, "show", SID))
    assert shown["series"] == d and shown["node_count"] == 1 and shown["head_order_id"] == "po_root-0001"
    assert shown["recomputed_digest"] == d["series_digest"]
    assert _ok(_cli(root, "show", "po_root-0001"))["series_id"] == SID
    lst = _ok(_cli(root, "list"))
    assert lst["total"] == 1 and lst["series"][0]["id"] == SID and lst["invalid_count"] == 0
    # 缺 confirm → 006 零写
    snap = _tree(root)
    env = _err(_cli(root, "create", "--from-order", "po_root-0001", "--name", "未确认", "--id", "ps_no-0001"), "NF-PSR-006")
    assert env["exit"] == 3 and _tree(root) == snap
    # 同一 root 再建另一系列 → 007 零写（每个订单至多一个系列）
    _err(_cli(root, "create", "--from-order", "po_root-0001", "--name", "重复", "--id", "ps_no-0002", "--confirm"), "NF-PSR-007")
    assert _tree(root) == snap
    # 同 id 已在 → 007
    _err(_cli(root, "create", "--from-order", "po_root-0001", "--name", "重复", "--id", SID, "--confirm"), "NF-PSR-007")
    assert _tree(root) == snap
    # 未知订单 → 005 零写；空 name/坏 id → 012 零写
    _make_order(root, tmp_path, "po_other-0001", title="另一单")
    snap2 = _tree(root)
    _err(_cli(root, "create", "--from-order", "po_nope-0001", "--name", "x", "--id", "ps_no-0003", "--confirm"), "NF-PSR-005")
    _err(_cli(root, "create", "--from-order", "po_other-0001", "--name", "  ", "--id", "ps_no-0003", "--confirm"), "NF-PSR-012")
    _err(_cli(root, "create", "--from-order", "po_other-0001", "--name", "x", "--id", "bad-id", "--confirm"), "NF-PSR-012")
    assert _tree(root) == snap2
    # 另一个订单可建第二个系列（命名系列可多个）
    r2 = _create(root, "po_other-0001", name="另一系列", sid="ps_test-0002")
    assert r2["series"]["root_order_id"] == "po_other-0001"
    assert _ok(_cli(root, "list"))["total"] == 2
    assert not list(root.rglob("*.lock"))


# 3. next inherits everything when no overrides; parent untouched
def test_q03_next_inherits_everything_and_parent_unchanged(tmp_path):
    root = tmp_path / "root"
    root_path = _make_order(root, tmp_path, release=True)
    created = _create(root)
    parent_order = json.loads(root_path.read_text(encoding="utf-8"))
    parent_digest = digest(parent_order)
    parent_bytes = root_path.read_bytes()
    series_before = (root / "production-series" / f"{SID}.json").read_bytes()
    res = _next(root, "po_root-0001", "po_child-0001")
    child = res["order"]
    # 新单封套
    assert child["schema"] == "nf-production-order/1" and child["id"] == "po_child-0001"
    assert child["revision"] == 1 and child["state"] == "draft" and child["runs"] == []
    assert child["release_digest"] is None and "parent_revision" not in child
    assert child["created_at"] == AT2 and child["updated_at"] == AT2
    assert len(child["history"]) == 1
    h = child["history"][0]
    assert h["action"] == "created" and h["actor"] == "human:bob" and h["revision"] == 1 and h["at"] == AT2
    assert SID in h["detail"] and "po_root-0001" in h["detail"] and parent_digest in h["detail"] and "overrides=none" in h["detail"]
    # 可复用字段逐值等于父单
    for f in ps.REUSABLE_FIELDS:
        assert child[f] == parent_order[f], f
    assert res["override_fields"] == [] and res["changed_paths"] == [] and res["changed"] == []
    assert res["inherited_fields"] == list(ps.REUSABLE_FIELDS)
    assert res["canonical_digest"] == digest(child)
    # 系列追加节点
    d = res["series"]
    assert len(d["nodes"]) == 2 and d["series_digest"] == ps.series_digest(d) == res["recomputed_digest"]
    n1 = d["nodes"][1]
    assert n1["order_id"] == "po_child-0001" and n1["parent_order_id"] == "po_root-0001"
    assert n1["seq"] == 2 and n1["version"] == 2 and n1["label"] == "第2期"
    assert n1["created_at"] == AT2 and n1["by"] == "human:bob"
    assert n1["inherits_from"] == {"order_id": "po_root-0001", "order_digest": parent_digest, "parent_revision": parent_order["revision"]}
    assert n1["delta_summary"] == {"base_order_digest": parent_digest, "override_fields": [], "changed_paths": []}
    assert d["updated_at"] == AT2 and d["created_at"] == AT and d["by"] == "human:alice"
    assert d["nodes"][0] == created["series"]["nodes"][0]
    # 父单文件字节/digest 永远不变；系列旧记录只追加不改写
    assert root_path.read_bytes() == parent_bytes
    assert digest(json.loads(root_path.read_text(encoding="utf-8"))) == parent_digest
    old_series = json.loads(series_before.decode("utf-8"))
    assert d["nodes"][0] == old_series["nodes"][0] and d["name"] == old_series["name"]
    # 新单过原有 order-check
    chk = run_cli("--json", "order", "--root", str(root), "check", "po_child-0001")
    assert chk.envelope()["ok"] is True and chk.envelope()["result"]["valid"] is True
    # 无 override 的父→子 diff 完全一致；子单为独立 draft，不继承 released 状态
    diff = _ok(_cli(root, "diff", "po_root-0001", "po_child-0001"))
    assert diff["identical"] is True and diff["changes"] == [] and diff["change_count"] == 0
    assert diff["lineage"]["relation"] == "a_ancestor_of_b" and diff["lineage"]["direct_parent_child"] is True
    assert all(s["equal"] is True for s in diff["field_status"])
    assert not list(root.rglob("*.lock"))


# 4. overrides replace whole fields; diff reports paths old/new and override origin
def test_q04_overrides_change_only_specified_fields(tmp_path):
    root = tmp_path / "root"
    root_path = _make_order(root, tmp_path)
    _create(root)
    parent = json.loads(root_path.read_text(encoding="utf-8"))
    parent_bytes = root_path.read_bytes()
    # 只覆盖一个字段（整字段替换语义）：parameters 只剩新值
    r1 = _next(root, "po_root-0001", "po_child-0001", {"parameters": {"tone": "formal"}})
    c1 = r1["order"]
    assert c1["parameters"] == {"tone": "formal"}
    assert r1["override_fields"] == ["parameters"]
    assert r1["changed_paths"] == ["$.parameters.audience", "$.parameters.rounds", "$.parameters.tone"]
    for f in ps.REUSABLE_FIELDS:
        if f != "parameters":
            assert c1[f] == parent[f], f
    d1 = _ok(_cli(root, "diff", "po_root-0001", "po_child-0001"))
    assert d1["identical"] is False and d1["change_count"] == 3
    ch = {c["path"]: c for c in d1["changes"]}
    assert ch["$.parameters.tone"] == {"path": "$.parameters.tone", "kind": "changed", "old": "warm", "new": "formal",
                                       "field": "parameters", "override": True, "origin": "override"}
    assert ch["$.parameters.rounds"]["old"] == 2 and ch["$.parameters.rounds"]["new"] is None
    assert ch["$.parameters.audience"]["old"] == "kids" and ch["$.parameters.audience"]["new"] is None
    fs = {s["field"]: s for s in d1["field_status"]}
    assert fs["parameters"] == {"field": "parameters", "equal": False, "b_declared": "override", "a_declared": "root"}
    for f in ps.REUSABLE_FIELDS:
        if f != "parameters":
            assert fs[f]["equal"] is True and fs[f]["b_declared"] == "inherited", f
    # 全字段覆盖（含 goal/params 别名）
    ov = {
        "title": "第二季", "goal": "第二季 目标",
        "inputs": [{"slot": "brief", "uri": "brief-v2.md", "digest": "d" * 64, "kind": "file"}],
        "recipe": {"id": "rcp_story_v2", "version": "2.0.0", "digest": "e" * 64},
        "parameters": {"audience": "adults", "tone": "formal", "rounds": 3},
        "targets": [{"form": "cards", "format": "pptx", "profile": "default", "required": False}],
        "gates": [{"id": "postflight", "mode": "warn"}],
        "tags": ["season-2", "revised"],
    }
    r2 = _next(root, "po_root-0001", "po_child-0002", ov, label="第二季·定制", at=AT3)
    c2 = r2["order"]
    assert r2["override_fields"] == ["title", "intent", "inputs", "recipe", "parameters", "targets", "gates", "tags"]
    assert r2["label"] == "第二季·定制" and r2["node"]["seq"] == 3 and r2["node"]["version"] == 3
    assert c2["title"] == "第二季" and c2["intent"] == "第二季 目标"
    assert c2["inputs"] == ov["inputs"] and c2["recipe"] == ov["recipe"] and c2["parameters"] == ov["parameters"]
    assert c2["targets"] == ov["targets"] and c2["gates"] == ov["gates"] and c2["tags"] == ov["tags"]
    paths = set(r2["changed_paths"])
    for expected in ("$.title", "$.intent", "$.inputs[0].uri", "$.inputs[0].digest", "$.recipe.id", "$.recipe.version",
                     "$.recipe.digest", "$.parameters.audience", "$.parameters.tone", "$.parameters.rounds",
                     "$.targets[0].form", "$.targets[0].format", "$.targets[0].required",
                     "$.gates[0].id", "$.gates[0].mode", "$.tags[0]", "$.tags[1]"):
        assert expected in paths, (expected, sorted(paths))
    assert "$.targets[0].profile" not in paths and "$.inputs[0].kind" not in paths and "$.inputs[0].slot" not in paths
    # inputs 从 2 项变 1 项 → 第 1 项整项 removed 路径；tags 两项都变 → 两个 changed 路径
    assert "$.inputs[1]" in paths and "$.tags[2]" not in paths
    d2 = _ok(_cli(root, "diff", "po_root-0001", "po_child-0002"))
    assert d2["change_count"] == len(d2["changes"]) == len(r2["changed_paths"])
    assert d2["change_count"] > 10 and all(c["override"] is True and c["origin"] == "override" for c in d2["changes"])
    byp = {c["path"]: c for c in d2["changes"]}
    assert byp["$.intent"]["old"] == "第一季 目标" and byp["$.intent"]["new"] == "第二季 目标"
    assert byp["$.title"]["old"] == "第一季" and byp["$.title"]["new"] == "第二季"
    assert byp["$.recipe.version"]["old"] == "1.2.0" and byp["$.recipe.version"]["new"] == "2.0.0"
    # 别名 params 生效；goal→intent
    r3 = _next(root, "po_root-0001", "po_child-0003", {"params": {"tone": "calm"}, "goal": "别名目标"})
    assert r3["order"]["parameters"] == {"tone": "calm"} and r3["order"]["intent"] == "别名目标"
    assert r3["override_fields"] == ["intent", "parameters"]
    assert set(r3["changed_paths"]) == {"$.intent", "$.parameters.audience", "$.parameters.rounds", "$.parameters.tone"}
    # 显式覆盖为相同值：override_fields 记录声明，changed_paths=[]，diff 仍 identical
    r4 = _next(root, "po_root-0001", "po_child-0004", {"title": "第一季"})
    assert r4["override_fields"] == ["title"] and r4["changed_paths"] == []
    d4 = _ok(_cli(root, "diff", "po_root-0001", "po_child-0004"))
    assert d4["identical"] is True and d4["changes"] == []
    assert {s["field"]: s for s in d4["field_status"]}["title"]["b_declared"] == "override"
    # 父单字节始终未变
    assert root_path.read_bytes() == parent_bytes
    for oid in ("po_child-0001", "po_child-0002", "po_child-0003", "po_child-0004"):
        chk = run_cli("--json", "order", "--root", str(root), "check", oid)
        assert chk.envelope()["ok"] is True and chk.envelope()["result"]["valid"] is True, oid
    assert not list(root.rglob("*.lock"))


# 5. multi-generation chain; each parent stays byte-identical
def test_q05_nested_chain_parents_never_mutated(tmp_path):
    root = tmp_path / "root"
    p_root = _make_order(root, tmp_path, release=True)
    _create(root)
    b_root = p_root.read_bytes()
    d_root = digest(json.loads(b_root.decode("utf-8")))
    r1 = _next(root, "po_root-0001", "po_gen1-0001", {"parameters": {"tone": "formal", "rounds": 2}})
    b_gen1 = (root / "orders" / "po_gen1-0001.json").read_bytes()
    d_gen1 = r1["canonical_digest"]
    r2 = _next(root, "po_gen1-0001", "po_gen2-0001", {"goal": "第二代目标"}, at=AT3)
    assert r2["order"]["intent"] == "第二代目标"
    assert r2["order"]["parameters"] == {"tone": "formal", "rounds": 2}  # 继承 gen1 的覆盖值
    assert r2["order"]["title"] == "第一季"
    assert r2["node"]["parent_order_id"] == "po_gen1-0001" and r2["node"]["seq"] == 2 and r2["node"]["version"] == 3
    assert r2["changed_paths"] == ["$.intent"]
    assert r2["node"]["inherits_from"] == {"order_id": "po_gen1-0001", "order_digest": d_gen1, "parent_revision": 1}
    assert r2["node"]["delta_summary"] == {"base_order_digest": d_gen1, "override_fields": ["intent"], "changed_paths": ["$.intent"]}
    r3 = _next(root, "po_gen2-0001", "po_gen3-0001", {"tags": ["season-3"]}, at=AT4)
    assert r3["node"]["version"] == 4 and r3["node"]["seq"] == 2
    assert r3["order"]["intent"] == "第二代目标" and r3["order"]["parameters"] == {"tone": "formal", "rounds": 2}
    assert r3["order"]["tags"] == ["season-3"]
    # 每代父单字节与 digest 不变
    assert p_root.read_bytes() == b_root and digest(json.loads(p_root.read_text(encoding="utf-8"))) == d_root
    assert (root / "orders" / "po_gen1-0001.json").read_bytes() == b_gen1
    assert digest(json.loads((root / "orders" / "po_gen1-0001.json").read_text(encoding="utf-8"))) == d_gen1
    # 再从 root 分支出另一代：root 仍不变
    r_alt = _next(root, "po_root-0001", "po_alt-0001", {"title": "外传"}, at=AT5)
    assert r_alt["node"]["parent_order_id"] == "po_root-0001" and r_alt["node"]["seq"] == 3 and r_alt["node"]["version"] == 5
    assert p_root.read_bytes() == b_root
    # 系列 5 节点、集成前后旧节点未改
    d = _ok(_cli(root, "show", SID))["series"]
    assert [n["order_id"] for n in d["nodes"]] == ["po_root-0001", "po_gen1-0001", "po_gen2-0001", "po_gen3-0001", "po_alt-0001"]
    assert d["nodes"][1]["delta_summary"]["override_fields"] == ["parameters"]
    assert d["nodes"][1]["inherits_from"]["order_digest"] == d_root
    anc = _ok(_cli(root, "ancestors", "po_gen3-0001"))
    assert anc["chain_ids"] == ["po_root-0001", "po_gen1-0001", "po_gen2-0001", "po_gen3-0001"]
    # 既有 order 状态：root 仍 released；新单均 draft
    assert json.loads(p_root.read_text(encoding="utf-8"))["state"] == "released"
    for oid in ("po_gen1-0001", "po_gen2-0001", "po_gen3-0001", "po_alt-0001"):
        assert json.loads((root / "orders" / f"{oid}.json").read_text(encoding="utf-8"))["state"] == "draft"
    assert not list(root.rglob("*.lock"))


# 6. branching: multiple children of the same parent + tree
def test_q06_multiple_children_branching_and_tree(tmp_path):
    root = tmp_path / "root"
    _make_order(root, tmp_path)
    _create(root)
    _next(root, "po_root-0001", "po_a-0001", {"title": "支线 A"})
    _next(root, "po_root-0001", "po_b-0001", {"title": "支线 B"}, at=AT3)
    _next(root, "po_a-0001", "po_a1-0001", {"parameters": {"tone": "dramatic"}}, at=AT4)
    _next(root, "po_b-0001", "po_b1-0001", {"tags": ["branch-b"]}, at=AT5)
    _next(root, "po_a-0001", "po_a2-0001", {"title": "支线 A 第二版"}, at=AT6)
    t = _ok(_cli(root, "tree", SID))
    assert t["schema"] == "nf-production-series-tree/1" and t["node_count"] == 6 and t["edge_count"] == 5
    assert t["root_order_id"] == "po_root-0001" and t["branch_count"] == 2
    by = {n["order_id"]: n for n in t["nodes"]}
    assert by["po_root-0001"]["depth"] == 0 and by["po_root-0001"]["children"] == ["po_a-0001", "po_b-0001"]
    assert by["po_root-0001"]["path"] == ["po_root-0001"] and by["po_root-0001"]["seq"] == 1 and by["po_root-0001"]["version"] == 1
    assert by["po_a-0001"]["depth"] == 1 and by["po_a-0001"]["seq"] == 2 and by["po_a-0001"]["version"] == 2
    assert by["po_b-0001"]["depth"] == 1 and by["po_b-0001"]["seq"] == 3 and by["po_b-0001"]["version"] == 3
    assert by["po_a1-0001"]["depth"] == 2 and by["po_a1-0001"]["seq"] == 2 and by["po_a1-0001"]["version"] == 4
    assert by["po_a1-0001"]["path"] == ["po_root-0001", "po_a-0001", "po_a1-0001"]
    assert by["po_a2-0001"]["depth"] == 2 and by["po_a2-0001"]["seq"] == 3 and by["po_a2-0001"]["version"] == 6
    assert by["po_b1-0001"]["depth"] == 2 and by["po_b1-0001"]["seq"] == 2 and by["po_b1-0001"]["version"] == 5
    assert by["po_a-0001"]["children"] == ["po_a1-0001", "po_a2-0001"]
    assert by["po_root-0001"]["order"]["state"] == "draft" and by["po_root-0001"]["order"]["current_digest"]
    assert t["leaves"] == ["po_a1-0001", "po_b1-0001", "po_a2-0001"]
    br = {b["parent_order_id"]: b for b in t["branches"]}
    assert set(br) == {"po_root-0001", "po_a-0001"}
    assert br["po_root-0001"]["children"] == ["po_a-0001", "po_b-0001"] and br["po_root-0001"]["child_count"] == 2
    assert br["po_a-0001"]["children"] == ["po_a1-0001", "po_a2-0001"]
    assert [(e["from"], e["to"]) for e in t["edges"]] == [
        ("po_root-0001", "po_a-0001"), ("po_root-0001", "po_b-0001"), ("po_a-0001", "po_a1-0001"),
        ("po_b-0001", "po_b1-0001"), ("po_a-0001", "po_a2-0001")]
    assert all(e["kind"] == "inherits_from" and len(e["source_order_digest"]) == 64 for e in t["edges"])
    # tree_digest 可复算（去掉 tree_digest 的视图核心）
    core_view = {"series_id": t["series_id"], "series_digest": t["series_digest"], "nodes": t["nodes"], "edges": t["edges"]}
    assert t["tree_digest"] == digest(core_view)
    # 传订单 id 也可解析到同一系列
    t2 = _ok(_cli(root, "tree", "po_b1-0001"))
    assert t2["series_id"] == SID and t2["tree_digest"] == t["tree_digest"]
    # 人读树包含分支连接符与节点
    h = run_cli("production-series", "--root", str(root), "tree", SID)
    assert h.returncode == 0
    for token in (SID, "po_root-0001", "po_a-0001", "po_b-0001", "├─", "└─", "branches:", "tree_digest="):
        assert token in h.stdout, token
    assert not list(root.rglob("*.lock"))


# 7. ancestors: ordered chain root -> self, any node, root/leaf
def test_q07_ancestors_ordered_and_any_node(tmp_path):
    root = tmp_path / "root"
    _make_order(root, tmp_path)
    _create(root)
    _next(root, "po_root-0001", "po_c1-0001", {"parameters": {"tone": "formal"}})
    _next(root, "po_c1-0001", "po_c2-0001", {"goal": "二代"}, at=AT3)
    _next(root, "po_c2-0001", "po_c3-0001", {"tags": ["t3"]}, at=AT4)
    _next(root, "po_c1-0001", "po_side-0001", {"title": "旁支"}, at=AT5)
    a = _ok(_cli(root, "ancestors", "po_c3-0001"))
    assert a["schema"] == "nf-production-series-ancestors/1" and a["series_id"] == SID and a["order_id"] == "po_c3-0001"
    assert a["chain_ids"] == ["po_root-0001", "po_c1-0001", "po_c2-0001", "po_c3-0001"]
    assert a["ancestor_ids"] == ["po_root-0001", "po_c1-0001", "po_c2-0001"]
    assert a["root_order_id"] == "po_root-0001" and a["depth"] == 3
    assert [n["depth"] for n in a["chain"]] == [0, 1, 2, 3]
    assert [n["label"] for n in a["chain"]] == ["第1期", "第2期", "第3期", "第4期"]
    assert a["ancestors"] == a["chain"][:-1] and a["chain"][-1]["order_id"] == "po_c3-0001"
    assert a["chain"][2]["inherits_from"]["order_id"] == "po_c1-0001"
    # 每个节点都能追到 root；分支侧链只含自己的前序
    s = _ok(_cli(root, "ancestors", "po_side-0001"))
    assert s["chain_ids"] == ["po_root-0001", "po_c1-0001", "po_side-0001"] and s["depth"] == 2
    c1 = _ok(_cli(root, "ancestors", "po_c1-0001"))
    assert c1["chain_ids"] == ["po_root-0001", "po_c1-0001"]
    r = _ok(_cli(root, "ancestors", "po_root-0001"))
    assert r["chain_ids"] == ["po_root-0001"] and r["ancestors"] == [] and r["ancestor_ids"] == [] and r["depth"] == 0
    # 每个系列成员都可追到 root
    for oid in ("po_root-0001", "po_c1-0001", "po_c2-0001", "po_c3-0001", "po_side-0001"):
        chain = _ok(_cli(root, "ancestors", oid))["chain_ids"]
        assert chain[0] == "po_root-0001" and chain[-1] == oid
        for prev, nxt in zip(chain, chain[1:]):
            assert _ok(_cli(root, "show", nxt))["series"]["nodes"][[n["order_id"] for n in _ok(_cli(root, "show", nxt))["series"]["nodes"]].index(nxt)]["parent_order_id"] == prev
    # 非系列订单 / 未知 / 坏 id
    _make_order(root, tmp_path, "po_lonely-0001", title="未入系列")
    _err(_cli(root, "ancestors", "po_lonely-0001"), "NF-PSR-002")
    _err(_cli(root, "ancestors", "po_nope-0001"), "NF-PSR-005")
    _err(_cli(root, "ancestors", "not-an-id"), "NF-PSR-005")
    h = run_cli("production-series", "--root", str(root), "ancestors", "po_c3-0001")
    assert h.returncode == 0 and "po_c3-0001" in h.stdout and "前序链" in h.stdout
    assert not list(root.rglob("*.lock"))


# 8. unknown/invalid parent, standalone order, bad id/name, bad series files -> zero write
def test_q08_unknown_parent_and_invalid_inputs_rejected_zero_write(tmp_path):
    root = tmp_path / "root"
    root_path = _make_order(root, tmp_path)
    _create(root)
    _make_order(root, tmp_path, "po_lonely-0001", title="未入系列")
    snap = _tree(root)
    root_bytes = root_path.read_bytes()
    # next 未知订单 → 005；存在但不在系列 → 009；缺 confirm → 006；坏 order-id → 010；id 已存在 → 007
    env = _err(_cli(root, "next", "--from", "po_nope-0001", "--order-id", "po_x-0001", "--confirm"), "NF-PSR-005")
    assert env["exit"] == 2 and _tree(root) == snap
    env = _err(_cli(root, "next", "--from", "po_lonely-0001", "--order-id", "po_x-0001", "--confirm"), "NF-PSR-009")
    assert env["exit"] == 2 and _tree(root) == snap
    env = _err(_cli(root, "next", "--from", "po_root-0001", "--order-id", "po_x-0001"), "NF-PSR-006")
    assert env["exit"] == 3 and _tree(root) == snap
    _err(_cli(root, "next", "--from", "po_root-0001", "--order-id", "bad", "--confirm"), "NF-PSR-010")
    assert _tree(root) == snap
    _err(_cli(root, "next", "--from", "po_root-0001", "--order-id", "po_lonely-0001", "--confirm"), "NF-PSR-007")
    assert _tree(root) == snap
    _err(_cli(root, "next", "--from", "po_root-0001", "--order-id", "po_lonely-0001", "--overrides", '{"title":"x"}', "--confirm"), "NF-PSR-007")
    assert _tree(root) == snap
    # 父单损坏（不是合法订单）→ 004 零写
    bad = root / "orders" / "po_bad-0001.json"
    bad.write_text("{not json", encoding="utf-8")
    snap_bad = _tree(root)
    _err(_cli(root, "create", "--from-order", "po_bad-0001", "--name", "x", "--id", "ps_bad-0001", "--confirm"), "NF-PSR-004")
    _err(_cli(root, "next", "--from", "po_bad-0001", "--order-id", "po_x-0001", "--confirm"), "NF-PSR-004")
    assert _tree(root) == snap_bad
    bad.unlink()
    # show/tree 未知系列或订单 → 002
    _err(_cli(root, "show", "ps_nope-0001"), "NF-PSR-002")
    _err(_cli(root, "show", "po_lonely-0001"), "NF-PSR-002")
    _err(_cli(root, "tree", "ps_nope-0001"), "NF-PSR-002")
    _err(_cli(root, "tree", "po_lonely-0001"), "NF-PSR-002")
    _err(_cli(root, "show", "weird-ref"), "NF-PSR-002")
    # 坏系列 id（show 路径经 _check_series_id → 012）
    _err(_cli(root, "show", "ps_"), "NF-PSR-012")
    # 失败后恢复原样：系列仍只 1 节点
    shown = _ok(_cli(root, "show", SID))
    assert shown["node_count"] == 1 and root_path.read_bytes() == root_bytes
    assert _ok(_cli(root, "list"))["total"] == 1
    assert not list(root.rglob("*.lock"))


# 9. invalid overrides: all rejected before any write (orders/series byte-identical)
def test_q09_invalid_overrides_zero_write(tmp_path):
    root = tmp_path / "root"
    root_path = _make_order(root, tmp_path)
    _create(root)
    snap = _tree(root)
    series_file = root / "production-series" / f"{SID}.json"
    series_before = series_file.read_bytes()
    root_bytes_before = root_path.read_bytes()
    cases = [
        ('{"unknown": 1}', "unknown key"),
        ('{"parameters": "not-an-object"}', "parameters type"),
        ('{"inputs": [{"slot": "only"}]}', "input missing fields"),
        ('{"goal": 123}', "goal type"),
        ('{"title": ""}', "empty title"),
        ('{"params": {"a": 1}, "parameters": {"a": 2}}', "alias duplicate"),
        ('{"parameters": {"x": 1.5}}', "float not canonical"),
        ('{"recipe": {"id": "r", "version": "not-semver", "digest": "' + "a" * 64 + '"}}', "bad recipe version"),
        ('{"inputs": [{"slot": "brief", "uri": "a", "digest": "' + "a" * 64 + '", "kind": "file"}, {"slot": "brief", "uri": "b", "digest": "' + "b" * 64 + '", "kind": "file"}]}', "duplicate slot"),
        ('{"inputs": [{"slot": "x", "uri": "a", "digest": "zzzz", "kind": "file"}]}', "bad digest"),
        ('{"targets": [{"form": "f", "format": "x", "profile": "p", "required": "yes"}]}', "required not bool"),
        ('[]', "top-level array"),
        ('{bad json', "invalid JSON"),
    ]
    for i, (raw, why) in enumerate(cases):
        env = _err(_cli(root, "next", "--from", "po_root-0001", "--order-id", f"po_bad-{i:04d}", "--overrides", raw, "--confirm"), "NF-PSR-008")
        assert env["exit"] == 1, (why, env)
        assert _tree(root) == snap, f"{why}: 非法 override 不得写任何文件"
        assert series_file.read_bytes() == series_before and root_path.read_bytes() == root_bytes_before
    # 未知键给出 path/fix 与 issues 列表
    env = _err(_cli(root, "next", "--from", "po_root-0001", "--overrides", '{"unknown": 1}', "--confirm"), "NF-PSR-008")
    assert env["error"].get("path") == "$.overrides.unknown"
    assert env["result"]["order_written"] is False
    assert env["result"]["issues"][0]["path"] == "$.overrides.unknown" and env["result"]["issues"][0]["fix"]
    env = _err(_cli(root, "next", "--from", "po_root-0001", "--overrides", '{"inputs": [{"slot": "only"}]}', "--confirm"), "NF-PSR-008")
    assert env["result"]["order_written"] is False and env["result"]["issues"]
    assert str(env["result"]["issues"][0]["path"]).startswith("$.inputs")
    # 无 override 参数（未确认）也不写
    env = _err(_cli(root, "next", "--from", "po_root-0001", "--order-id", "po_nc-0001"), "NF-PSR-006")
    assert env["exit"] == 3 and _tree(root) == snap
    # 合法 overrides 仍可成功（证明上述失败不是系列被弄坏）
    ok = _next(root, "po_root-0001", "po_good-0001", {"parameters": {"tone": "formal"}})
    assert ok["order_id"] == "po_good-0001" and ok["changed_paths"] == ["$.parameters.audience", "$.parameters.rounds", "$.parameters.tone"]
    assert root_path.read_bytes() == root_bytes_before
    assert len(_ok(_cli(root, "show", SID))["series"]["nodes"]) == 2
    assert not list(root.rglob("*.lock"))


# 10. nested inherited chain: cumulative diff, v3 inherits v2's overrides without re-declaring
def test_q10_nested_inheritance_and_cumulative_diff(tmp_path):
    root = tmp_path / "root"
    _make_order(root, tmp_path)
    _create(root)
    _next(root, "po_root-0001", "po_v2-0001", {"parameters": {"audience": "kids", "tone": "formal", "rounds": 3}})
    v2_doc = json.loads((root / "orders" / "po_v2-0001.json").read_text(encoding="utf-8"))
    r3 = _next(root, "po_v2-0001", "po_v3-0001", {"goal": "第三季 目标"}, at=AT3)
    v3 = r3["order"]
    # v3 未覆盖 parameters → 逐值等于 v2（不是 root）
    assert v3["parameters"] == {"audience": "kids", "tone": "formal", "rounds": 3}
    assert v3["parameters"] != _base_patch()["parameters"]
    assert v3["intent"] == "第三季 目标" and v3["title"] == "第一季"
    assert r3["override_fields"] == ["intent"] and r3["changed_paths"] == ["$.intent"]
    assert r3["node"]["delta_summary"]["override_fields"] == ["intent"]
    assert r3["node"]["inherits_from"]["order_digest"] == digest(v2_doc)
    d23 = _ok(_cli(root, "diff", "po_v2-0001", "po_v3-0001"))
    assert d23["identical"] is False and [c["path"] for c in d23["changes"]] == ["$.intent"]
    assert d23["changes"][0]["override"] is True and d23["changes"][0]["origin"] == "override"
    fs23 = {s["field"]: s for s in d23["field_status"]}
    assert fs23["parameters"]["equal"] is True and fs23["parameters"]["b_declared"] == "inherited" and fs23["parameters"]["a_declared"] == "override"
    assert fs23["intent"]["equal"] is False and fs23["intent"]["b_declared"] == "override"
    # root → v3 累积差异：intent + parameters 3 个路径；非直系 → origin=lineage_difference, override=False
    d13 = _ok(_cli(root, "diff", "po_root-0001", "po_v3-0001"))
    paths = {c["path"] for c in d13["changes"]}
    assert paths == {"$.intent", "$.parameters.tone", "$.parameters.rounds"}
    assert d13["lineage"]["relation"] == "a_ancestor_of_b" and d13["lineage"]["direct_parent_child"] is False
    assert d13["lineage"]["b_override_fields"] == ["intent"]
    assert d13["lineage"]["b_changed_paths_at_creation"] == ["$.intent"]
    assert all(c["origin"] == "lineage_difference" and c["override"] is False for c in d13["changes"])
    fs13 = {s["field"]: s for s in d13["field_status"]}
    assert fs13["parameters"]["equal"] is False and fs13["parameters"]["b_declared"] == "inherited"
    assert fs13["intent"]["equal"] is False and fs13["intent"]["b_declared"] == "override"
    assert fs13["intent"]["a_declared"] == "root"
    # 同值续作 v4：全部继承 v3，diff 空；无 override 字段
    r4 = _next(root, "po_v3-0001", "po_v4-0001", {}, at=AT4)
    for f in ps.REUSABLE_FIELDS:
        assert r4["order"][f] == v3[f], f
    assert r4["override_fields"] == [] and r4["changed_paths"] == []
    d34 = _ok(_cli(root, "diff", "po_v3-0001", "po_v4-0001"))
    assert d34["identical"] is True and d34["changes"] == [] and d34["change_count"] == 0
    assert all(s["equal"] is True and s["b_declared"] == "inherited" for s in d34["field_status"])
    assert d34["lineage"]["relation"] == "a_ancestor_of_b" and d34["lineage"]["direct_parent_child"] is True
    assert _ok(_cli(root, "ancestors", "po_v4-0001"))["chain_ids"] == ["po_root-0001", "po_v2-0001", "po_v3-0001", "po_v4-0001"]
    assert not list(root.rglob("*.lock"))


# 11. diff any two orders in a series: siblings/diverged/reverse/self; digest recomputable
def test_q11_diff_any_two_orders_and_digest_recompute(tmp_path):
    root = tmp_path / "root"
    _make_order(root, tmp_path)
    _create(root)
    _next(root, "po_root-0001", "po_a-0001", {"parameters": {"tone": "formal", "rounds": 2}, "title": "A"})
    _next(root, "po_root-0001", "po_b-0001", {"parameters": {"tone": "warm", "rounds": 2}, "tags": ["b"]}, at=AT3)
    _next(root, "po_a-0001", "po_a1-0001", {"goal": "A1"}, at=AT4)
    _next(root, "po_b-0001", "po_b1-0001", {"goal": "B1"}, at=AT5)
    _make_order(root, tmp_path, "po_other-0001", title="另一系列根")
    _create(root, "po_other-0001", name="另一系列", sid="ps_test-0002", at=AT5)

    def _diff(a: str, b: str) -> dict:
        return _ok(_cli(root, "diff", a, b))

    def _redigest(report: dict) -> str:
        return digest({k: v for k, v in report.items() if k != "diff_digest"})

    # 父→子 A：title + tone 变，rounds 同值未列；origin=override
    da = _diff("po_root-0001", "po_a-0001")
    assert {c["path"] for c in da["changes"]} == {"$.title", "$.parameters.audience", "$.parameters.tone"}
    assert all(c["override"] is True and c["origin"] == "override" for c in da["changes"])
    assert da["lineage"]["direct_parent_child"] is True and da["lineage"]["relation"] == "a_ancestor_of_b"
    assert da["diff_digest"] == _redigest(da) and len(da["diff_digest"]) == 64
    # 兄弟 A vs B（同一父）：siblings，merge_base=root，changes: title(A→原)、tags、tone
    dab = _diff("po_a-0001", "po_b-0001")
    assert dab["lineage"]["relation"] == "siblings" and dab["lineage"]["merge_base_order_id"] == "po_root-0001"
    assert dab["lineage"]["direct_parent_child"] is False
    assert {c["path"] for c in dab["changes"]} == {"$.title", "$.parameters.tone", "$.tags[0]", "$.tags[1]"}
    byp = {c["path"]: c for c in dab["changes"]}
    assert byp["$.title"]["old"] == "A" and byp["$.title"]["new"] == "第一季"
    assert byp["$.parameters.tone"]["old"] == "formal" and byp["$.parameters.tone"]["new"] == "warm"
    assert byp["$.tags[0]"]["old"] == "season-1" and byp["$.tags[0]"]["new"] == "b" and byp["$.tags[0]"]["kind"] == "changed"
    assert byp["$.tags[1]"]["kind"] == "removed" and byp["$.tags[1]"]["old"] == "story" and byp["$.tags[1]"]["new"] is None
    assert all(c["override"] is False and c["origin"] == "lineage_difference" for c in dab["changes"])
    assert dab["diff_digest"] == _redigest(dab)
    fs = {s["field"]: s for s in dab["field_status"]}
    assert fs["title"]["equal"] is False and fs["parameters"]["equal"] is False and fs["tags"]["equal"] is False
    assert fs["intent"]["equal"] is True and fs["inputs"]["equal"] is True and fs["recipe"]["equal"] is True
    assert fs["title"]["a_declared"] == "override" and fs["parameters"]["a_declared"] == "override"
    assert fs["title"]["b_declared"] == "inherited" and fs["tags"]["b_declared"] == "override"
    assert fs["intent"]["b_declared"] == "inherited"
    # 堂兄弟 A1 vs B1：diverged，merge_base=root；两边的 goal 都不同
    dc = _diff("po_a1-0001", "po_b1-0001")
    assert dc["lineage"]["relation"] == "diverged" and dc["lineage"]["merge_base_order_id"] == "po_root-0001"
    assert dc["lineage"]["a_depth"] == 2 and dc["lineage"]["b_depth"] == 2
    cp = {c["path"]: c for c in dc["changes"]}
    assert cp["$.intent"]["old"] == "A1" and cp["$.intent"]["new"] == "B1"
    # 父子 B→B1：只有 intent 变；反向 B1→B 为 b_ancestor_of_a
    db = _diff("po_b-0001", "po_b1-0001")
    assert [c["path"] for c in db["changes"]] == ["$.intent"] and db["changes"][0]["override"] is True
    rev = _diff("po_b-0001", "po_a-0001")
    assert rev["lineage"]["relation"] == "siblings"
    assert {c["path"]: (c["old"], c["new"]) for c in rev["changes"]}["$.parameters.tone"] == ("warm", "formal")
    assert rev["diff_digest"] != dab["diff_digest"]
    rev2 = _diff("po_b1-0001", "po_b-0001")
    assert rev2["lineage"]["relation"] == "b_ancestor_of_a"
    assert rev2["lineage"]["a_is_ancestor_of_b"] is False and rev2["lineage"]["b_is_ancestor_of_a"] is True
    # 同一单 diff：identical，changes=[]，digest 可复算且与不同单不同
    same = _diff("po_a-0001", "po_a-0001")
    assert same["identical"] is True and same["changes"] == [] and same["change_count"] == 0
    assert same["lineage"]["relation"] == "same" and same["lineage"]["merge_base_order_id"] == "po_a-0001"
    assert same["diff_digest"] == _redigest(same) and same["diff_digest"] != da["diff_digest"]
    for rep in (da, dab, dc, db, rev, rev2, same):
        assert rep["diff_digest"] == _redigest(rep)
        assert rep["change_count"] == len(rep["changes"]) and rep["identical"] is (rep["change_count"] == 0)
        assert rep["old"]["canonical_digest"] == digest(json.loads((root / "orders" / f"{rep['old']['order_id']}.json").read_text(encoding="utf-8")))
        assert rep["new"]["canonical_digest"] == digest(json.loads((root / "orders" / f"{rep['new']['order_id']}.json").read_text(encoding="utf-8")))
    # 跨系列 → 011；不在系列/未知 → 002；坏 id → 005
    _err(_cli(root, "diff", "po_a-0001", "po_other-0001"), "NF-PSR-011")
    _make_order(root, tmp_path, "po_lonely-0001", title="未入系列")
    _err(_cli(root, "diff", "po_a-0001", "po_lonely-0001"), "NF-PSR-002")
    _err(_cli(root, "diff", "po_lonely-0001", "po_a-0001"), "NF-PSR-002")
    _err(_cli(root, "diff", "po_a-0001", "po_nope-0001"), "NF-PSR-002")
    _err(_cli(root, "diff", "not-an-id", "po_a-0001"), "NF-PSR-005")
    # 人读 diff 输出含路径与 diff_digest
    h = run_cli("production-series", "--root", str(root), "diff", "po_root-0001", "po_a-0001")
    assert h.returncode == 0 and "$.parameters.tone" in h.stdout and "diff_digest=" in h.stdout and "origin=override" in h.stdout
    assert not list(root.rglob("*.lock"))


# 12. tamper digest / cycle / orphan / broken JSON fail-closed; list surfaces invalid; restore recovers
def test_q12_tamper_cycle_orphan_fail_closed(tmp_path):
    root = tmp_path / "root"
    root_path = _make_order(root, tmp_path)
    _create(root)
    _next(root, "po_root-0001", "po_child-0001", {"parameters": {"tone": "formal"}})
    series_file = root / "production-series" / f"{SID}.json"
    good_bytes = series_file.read_bytes()
    good = json.loads(good_bytes.decode("utf-8"))
    root_bytes = root_path.read_bytes()
    # 改节点 label（不改摘要）→ 003 fail-closed，所有读面 + 写面都拒绝
    tampered = copy.deepcopy(good)
    tampered["nodes"][1]["label"] = "被篡改的第2期"
    series_file.write_text(json.dumps(tampered, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    snap = _tree(root)
    for argv, code in (
        (("show", SID), "NF-PSR-003"), (("show", "po_child-0001"), "NF-PSR-003"),
        (("tree", SID), "NF-PSR-003"), (("tree", "po_root-0001"), "NF-PSR-003"),
        (("ancestors", "po_child-0001"), "NF-PSR-003"),
        (("diff", "po_root-0001", "po_child-0001"), "NF-PSR-003"),
        (("next", "--from", "po_child-0001", "--order-id", "po_after-0001", "--confirm"), "NF-PSR-003"),
        (("next", "--from", "po_root-0001", "--order-id", "po_after-0001", "--confirm"), "NF-PSR-003"),
        (("create", "--from-order", "po_child-0001", "--name", "重建", "--id", "ps_after-0001", "--confirm"), "NF-PSR-003"),
    ):
        env = _err(_cli(root, *argv), code)
        assert env["exit"] == 3, argv
        assert _tree(root) == snap, f"tamper 后 {argv} 不得写盘"
    assert _tree(root) == snap and root_path.read_bytes() == root_bytes
    # list 不静默跳过：invalid 列出，valid 为空
    lst = _ok(_cli(root, "list"))
    assert lst["total"] == 0 and lst["valid_count"] == 0 and lst["invalid_count"] == 1
    assert lst["invalid"][0]["file"] == f"{SID}.json" and lst["invalid"][0]["error"]["code"] == "NF-PSR-003"
    assert lst["invalid"][0]["error"]["message"] and lst["invalid"][0]["error"]["fix"]
    # 篡改 delta_summary.changed_paths 但重算 digest 使摘要一致 → 语义校验仍拒绝（未被 override 声明的变化）
    sem = copy.deepcopy(good)
    sem["nodes"][1]["delta_summary"]["override_fields"] = []
    sem["nodes"][1]["delta_summary"]["changed_paths"] = ["$.intent"]
    sem["series_digest"] = ps.series_digest(sem)
    assert ps.validate_series(sem) and any("未在 override_fields 中声明" in i["message"] for i in ps.validate_series(sem))
    series_file.write_text(json.dumps(sem, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    _err(_cli(root, "show", SID), "NF-PSR-001")  # 摘要一致但 changed_paths 未在 override_fields 声明 → 语义 001
    # 环 / 孤儿 fixture 放到 series 目录且文件名与 id 一致 → 通过摘要校验的伪造也按 001 拒绝
    for fx in ("inv-cycle.json", "inv-orphan.json", "inv-dup-order.json"):
        shutil.copyfile(FX / "invalid" / fx, series_file)
        env = _err(_cli(root, "show", SID), "NF-PSR-001")
        assert env["exit"] == 1
        lst = _ok(_cli(root, "list"))
        assert lst["invalid_count"] == 1 and lst["invalid"][0]["error"]["code"] == "NF-PSR-001"
        _err(_cli(root, "tree", SID), "NF-PSR-001")
        _err(_cli(root, "ancestors", "po_child-0001"), "NF-PSR-001")
    # 坏 JSON → 003（list invalid，show 拒绝）
    series_file.write_text("{broken", encoding="utf-8")
    _err(_cli(root, "show", SID), "NF-PSR-003")
    _err(_cli(root, "ancestors", "po_root-0001"), "NF-PSR-003")
    lst = _ok(_cli(root, "list"))
    assert lst["invalid_count"] == 1 and lst["invalid"][0]["error"]["code"] == "NF-PSR-003"
    # 恢复原字节 → 读面恢复；next 成功
    series_file.write_bytes(good_bytes)
    shown = _ok(_cli(root, "show", SID))
    assert shown["series_digest"] == good["series_digest"] and shown["node_count"] == 2
    r = _next(root, "po_root-0001", "po_after-0001", {"title": "恢复后"})
    assert r["node"]["version"] == 3 and r["series_id"] == SID
    assert root_path.read_bytes() == root_bytes
    assert not list(root.rglob("*.lock"))


# 13. CLI surfaces + @file/stdin overrides + existing order lifecycle still works
def test_q13_cli_surfaces_override_files_and_order_lifecycle(tmp_path):
    root = tmp_path / "root"
    p_root = _make_order(root, tmp_path, release=True)
    _create(root, name="春季系列")
    _create_order2 = _make_order(root, tmp_path, "po_second-0001", title="另一单")
    _create(root, "po_second-0001", name="夏季系列", sid="ps_test-0002", at=AT2)
    # --overrides @file 与 .json 文件路径、stdin "-" 三种来源
    ov = {"parameters": {"tone": "formal"}, "goal": "第二季 via file"}
    ovp = _write_json(tmp_path / "ov.json", ov)
    r1 = _ok(_cli(root, "next", "--from", "po_root-0001", "--order-id", "po_cli1-0001", "--overrides", f"@{ovp}", "--confirm", "--at", AT3))
    assert r1["order"]["intent"] == "第二季 via file" and r1["order"]["parameters"] == {"tone": "formal"}
    r2 = _ok(_cli(root, "next", "--from", "po_root-0001", "--order-id", "po_cli2-0001", "--overrides", str(ovp), "--confirm", "--at", AT4))
    assert r2["order"]["parameters"] == {"tone": "formal"}
    r3 = _ok(run_cli("--json", "production-series", "--root", str(root), "next", "--from", "po_root-0001",
                     "--order-id", "po_cli3-0001", "--overrides", "-", "--confirm", "--at", AT5,
                     stdin=json.dumps({"title": "stdin 标题"}, ensure_ascii=False).encode("utf-8")))
    assert r3["order"]["title"] == "stdin 标题" and r3["changed_paths"] == ["$.title"]
    # list --name 过滤；list_digest 确定性；invalid 清空
    l1 = _ok(_cli(root, "list"))
    l2 = _ok(_cli(root, "list"))
    assert l1["total"] == 2 and l1["list_digest"] == l2["list_digest"] and l1["invalid_count"] == 0
    lf = _ok(_cli(root, "list", "--name", "春季"))
    assert lf["total"] == 1 and lf["series"][0]["id"] == SID
    assert _ok(_cli(root, "list", "--name", "不存在"))["total"] == 0
    # show 两种 ref、tree、ancestors、diff 的 JSON schema 标记
    assert _ok(_cli(root, "show", SID))["schema"] == "nf-production-series-show/1"
    assert _ok(_cli(root, "show", "po_cli3-0001"))["series_id"] == SID
    assert _ok(_cli(root, "tree", SID))["schema"] == "nf-production-series-tree/1"
    assert _ok(_cli(root, "ancestors", "po_cli3-0001"))["schema"] == "nf-production-series-ancestors/1"
    assert _ok(_cli(root, "diff", "po_cli1-0001", "po_cli3-0001"))["schema"] == "nf-production-series-diff/1"
    # 人读模式（无 --json）
    for argv, tokens in (
        (("show", SID), (SID, "春季系列", "po_cli3-0001", "series_digest=")),
        (("tree", SID), (SID, "po_cli3-0001", "tree_digest=")),
        (("ancestors", "po_cli3-0001"), ("po_cli3-0001", "前序链")),
        (("list",), (SID, "ps_test-0002", "nodes=")),
        (("diff", "po_root-0001", "po_cli1-0001"), ("$.intent", "$.parameters.tone", "origin=override", "diff_digest=")),
    ):
        h = run_cli("production-series", "--root", str(root), *argv)
        assert h.returncode == 0, (argv, h.stderr[:500])
        for tok in tokens:
            assert tok in h.stdout, (argv, tok, h.stdout[:500])
    # 原有 order 语义：新子单为独立 draft，可被原 order release；父单保持 released 且字节不变；系列节点/摘要不变
    p_root_bytes = p_root.read_bytes()
    series_before = json.loads((root / "production-series" / f"{SID}.json").read_text(encoding="utf-8"))
    rel = run_cli("--json", "order", "--root", str(root), "release", "po_cli3-0001", "--at", AT6)
    assert rel.envelope()["ok"] is True, rel.stderr
    released = json.loads((root / "orders" / "po_cli3-0001.json").read_text(encoding="utf-8"))
    assert released["state"] == "released" and released["release_digest"]
    series_after = json.loads((root / "production-series" / f"{SID}.json").read_text(encoding="utf-8"))
    assert series_after == series_before, "既有 order 生命周期操作不改系列记录"
    assert p_root.read_bytes() == p_root_bytes
    shown = _ok(_cli(root, "show", SID))
    states = {o["order_id"]: o["order"]["state"] for o in shown["orders"]}
    assert states["po_cli3-0001"] == "released" and states["po_root-0001"] == "released"
    # 另一个系列的根仍 draft；series diff 不跨系列
    assert json.loads((root / "orders" / "po_second-0001.json").read_text(encoding="utf-8"))["state"] == "draft"
    _err(_cli(root, "diff", "po_root-0001", "po_second-0001"), "NF-PSR-011")
    # JSON 信封单行性由 run_cli.envelope() 已断言；无锁残留
    assert not list(root.rglob("*.lock"))


# 14. performance + docs §64/§10 + existing CLI regression
def test_q14_perf_docs_and_existing_cli_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    _make_order(root, tmp_path, "po_perf-root", title="性能系列根")
    _create(root, "po_perf-root", name="性能系列", sid="ps_perf-0001")
    n = 40
    t0 = time.perf_counter()
    for i in range(n):
        r = ps.next_order(root, "po_perf-root", {"parameters": {"i": i}}, order_id=f"po_perf-{i:04d}", at=AT, confirm=True)
        assert r["order"]["state"] == "draft" and r["node"]["version"] == i + 2
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_02_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert len(list((root / "orders").glob("po_perf-*.json"))) == n + 1
    t1 = time.perf_counter()
    listed = ps.list_series(root)
    assert listed["total"] == 1 and listed["series"][0]["node_count"] == n + 1
    perf_results.append(perf_gate.check_samples("v7_02_e2e.elapsed_t1.max", budget_ms=1000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    assert ps.show_series(root, "ps_perf-0001")["node_count"] == n + 1
    tr = ps.series_tree(root, "ps_perf-0001")
    assert tr["edge_count"] == n and tr["nodes"][0]["order_id"] == "po_perf-root"
    assert tr["nodes"][0]["children"] == [f"po_perf-{i:04d}" for i in range(n)]
    assert ps.series_ancestors(root, f"po_perf-{n - 1:04d}")["depth"] == 1
    perf_results.append(perf_gate.check_samples("v7_02_e2e.elapsed_t2.max", budget_ms=10000.0, metric="max", samples_ms=[(time.perf_counter() - t2) * 1000.0], environment=_perf_env))
    t3 = time.perf_counter()
    d = ps.diff_orders(root, "po_perf-root", f"po_perf-{n - 1:04d}")
    assert d["identical"] is False and len(d["changes"]) == 4
    assert all(c["path"].startswith("$.parameters.") for c in d["changes"])
    perf_results.append(perf_gate.check_samples("v7_02_e2e.elapsed_t3.max", budget_ms=2000.0, metric="max", samples_ms=[(time.perf_counter() - t3) * 1000.0], environment=_perf_env))
    # docs CLI §64
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 64." in cli_doc and "nf production-series" in cli_doc
    section = cli_doc.split("## 64.")[1].split("\n## ")[0]
    for token in ("production-series", "create", "next", "list", "show", "tree", "ancestors", "diff",
                  "NF-PSR-", "nf-production-series/1", "series_digest", "diff_digest", "纯 Python", "Rust op", "MCP", "§10"):
        assert token in section, token
    # plan §10 收口（含实际测试命令/结果、未做/偏差）
    plan_doc = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "CLI.md" in plan_doc
    sec = plan_doc.split("## 10.")[1]
    for token in ("test_v7_02_e2e.py", "14", "未做", "偏差"):
        assert token in sec, token
    # existing CLI regression
    h = run_cli("--json", "order", "--help")
    assert h.returncode == 0 and "release" in h.stdout and "run" in h.stdout
    assert run_cli("--json", "production-template", "--help").returncode == 0
    assert run_cli("--json", "compat", "--help").returncode == 0
    c = run_cli("--json", "order", "--root", str(root), "list")
    assert c.envelope()["ok"] is True and c.envelope()["result"]["total"] == n + 1
    assert not list(root.rglob("*.lock"))
    perf_gate.enforce(perf_results)
