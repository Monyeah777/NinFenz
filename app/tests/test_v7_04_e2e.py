"""V7-04 生产单分支 what-if（nf-order-branch/1 + nf-order-branchset/1）e2e（14 道）。

覆盖 task-71 的 S1–S5：
1 schema 闭合 / fixtures / help / 错误码；2 create 新 id + 继承字段 + 主线字节不变 + 缺 confirm 零写；
3 overrides 整字段替换 + changed_paths 逐路径 old/new；4 非法 overrides 零写；
5 同主线多支线并行独立 + 从 adopted 主线续派生 + 拒绝从支线草稿派生；
6 adopt 门禁 confirm/reason/by 零写；7 adopt 成功→指针/状态/adoption digest/旧主线不变；
8 二次 adopt→superseded/append-only/idempotent/冲突/回切；9 discard 只动支线、主线指针/字节不变；
10 show/list/tree/lineage 血缘与摘要；11 tamper fail-closed 与恢复；12 引用/冲突/锁零写；
13 CLI 人读/@file/stdin + 既有 order 生命周期独立 release；14 性能 + docs §66/§10 + 既有 CLI 回归。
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
from nf_app import order_branch as ob  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-04_ORDER_BRANCH_WHAT_IF_TOP_BENCHMARK.md"
BRANCH_SCHEMA = SCHEMA_DIR / "order-branch" / "nf-order-branch.schema.json"
SET_SCHEMA = SCHEMA_DIR / "order-branch" / "nf-order-branchset.schema.json"
FX = REPO / "app" / "fixtures" / "order-branch"

AT = "2026-12-18T20:00:00+08:00"
AT2 = "2026-12-18T20:05:00+08:00"
AT3 = "2026-12-18T20:10:00+08:00"
AT4 = "2026-12-18T20:15:00+08:00"
AT5 = "2026-12-18T20:20:00+08:00"
AT6 = "2026-12-18T20:25:00+08:00"
AT7 = "2026-12-18T20:30:00+08:00"

CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("order-branch", "--root", str(root)) if human else ("--json", "order-branch", "--root", str(root))
    return run_cli(*prefix, *args)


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


def _make_order(root: Path, tmp_path: Path, oid: str = "po_main-0001", *, title: str = "主线",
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


def _create(root: Path, from_oid: str = "po_main-0001", bid: str = "obr_b-001", oid: str = "po_branch-0001",
            overrides=None, *, by: str = "human:alice", at: str = AT2, confirm: bool = True):
    args = ["create", "--from", from_oid, "--order-id", oid, "--id", bid, "--by", by, "--at", at]
    if overrides is not None:
        args += ["--overrides", json.dumps(overrides, ensure_ascii=False)]
    if confirm:
        args.append("--confirm")
    res = _cli(root, *args)
    return res if not confirm else _ok(res)


def _adopt(root: Path, bid: str, *, reason: str = "试跑效果更好", by: str = "human:alice", at: str = AT3, confirm: bool = True):
    args = ["adopt", bid, "--reason", reason, "--by", by, "--at", at]
    if confirm:
        args.append("--confirm")
    return _ok(_cli(root, *args))


def _discard(root: Path, bid: str, *, reason: str = "不再需要", by: str = "human:alice", at: str = AT3, confirm: bool = True):
    args = ["discard", bid, "--reason", reason, "--by", by, "--at", at]
    if confirm:
        args.append("--confirm")
    return _ok(_cli(root, *args))


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _pointer(root: Path, main: str = "po_main-0001") -> dict:
    res = _ok(_cli(root, "list"))
    return next(p for p in res["main_pointers"] if p["main_order_id"] == main)


# 1. schema / fixtures / help / error codes
def test_q01_schema_closed_fixtures_help_and_error_codes():
    schema = json.loads(BRANCH_SCHEMA.read_text(encoding="utf-8"))
    ss = json.loads(SET_SCHEMA.read_text(encoding="utf-8"))
    assert schema["$schema"].endswith("2020-12/schema") and ss["$schema"].endswith("2020-12/schema")
    assert schema["additionalProperties"] is False and ss["additionalProperties"] is False
    assert schema["properties"]["schema"] == {"const": "nf-order-branch/1"}
    assert ss["properties"]["schema"] == {"const": "nf-order-branchset/1"}
    for key in ("id", "main_order_id", "parent_order_id", "branch_order_id", "branch_index", "state", "overrides",
                "base_digest", "delta", "created_at", "created_by", "adopted_at", "adopted_by", "adopt_reason",
                "discarded_at", "discarded_by", "discard_reason", "branch_digest"):
        assert key in schema["required"], key
    assert schema["properties"]["state"]["enum"] == ["active", "adopted", "discarded", "superseded"]
    assert schema["properties"]["overrides"]["additionalProperties"] is False
    assert schema["properties"]["delta"]["additionalProperties"] is False
    assert schema["$defs"]["digest"]["pattern"] == "^[0-9a-f]{64}$"
    for key in ("main_order_id", "initial_main_order_id", "current_main_order_id", "current_main_branch_id",
                "adoptions", "branch_ids", "branchset_digest"):
        assert key in ss["required"], key
    assert ss["$defs"]["adoption"]["additionalProperties"] is False
    for key in ("seq", "branch_id", "from_main_order_id", "to_main_order_id", "adopted_at", "adopted_by", "reason", "adoption_digest"):
        assert key in ss["$defs"]["adoption"]["required"], key

    valid = json.loads((FX / "valid" / "nf-order-branch.json").read_text(encoding="utf-8"))
    valid_set = json.loads((FX / "valid" / "nf-order-branchset.json").read_text(encoding="utf-8"))
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(valid)) == []
    assert list(jsonschema.Draft202012Validator(ss).iter_errors(valid_set)) == []
    assert ob.validate_branch(valid) == [] and ob.validate_branchset(valid_set) == []
    assert valid["branch_digest"] == ob.branch_digest(valid) == digest({k: v for k, v in valid.items() if k != "branch_digest"})
    assert valid_set["branchset_digest"] == ob.branchset_digest(valid_set) == digest({k: v for k, v in valid_set.items() if k != "branchset_digest"})
    assert valid_set["branch_ids"] == [valid["id"]]

    invalids = sorted((FX / "invalid").glob("*.json"))
    assert len(invalids) >= 9
    by_name = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in invalids}
    for name, doc in by_name.items():
        if name.startswith("set-"):
            assert ob.validate_branchset(doc), name
        else:
            assert ob.validate_branch(doc), name
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(by_name["inv-extra-field.json"]))
    assert [i["code"] for i in ob.validate_branch(by_name["inv-bad-digest.json"])] == ["NF-OBR-003"]
    assert any(i["code"] == "NF-OBR-001" for i in ob.validate_branch(by_name["inv-bad-state.json"]))
    assert any("adopted" in i["message"] for i in ob.validate_branch(by_name["inv-adopted-missing-by.json"]))
    assert list(jsonschema.Draft202012Validator(ss).iter_errors(by_name["set-inv-extra-field.json"]))
    assert [i["code"] for i in ob.validate_branchset(by_name["set-inv-bad-digest.json"])] == ["NF-OBR-003"]
    assert any(i["code"] == "NF-OBR-001" for i in ob.validate_branchset(by_name["set-inv-current-mismatch.json"]))
    assert any("current_main" in i["message"] for i in ob.validate_branchset(by_name["set-inv-current-mismatch.json"]))
    # 手改 branch 字段并重算 branch_digest 也不能绕过语义不变量
    x = copy.deepcopy(valid)
    x["state"] = "weird"
    x["branch_digest"] = ob.branch_digest(x)
    assert any(i["code"] == "NF-OBR-001" for i in ob.validate_branch(x))
    # adoption_digest 复算
    a = valid_set["adoptions"][0]
    payload = {k: a[k] for k in ("branch_id", "seq", "from_main_order_id", "to_main_order_id", "adopted_at", "adopted_by", "reason")}
    assert ob.adoption_digest(payload) == a["adoption_digest"] == valid["adoption_digest"]

    for i in range(1, 14):
        code = f"NF-OBR-{i:03d}"
        assert code in CODES and CODES[code]["exit"] in (1, 2, 3, 4), code
        assert CODES[code].get("message") and CODES[code].get("fix")
    proc = run_cli("--json", "order-branch", "--help")
    assert proc.returncode == 0
    for verb in ("create", "list", "show", "diff", "adopt", "discard", "tree", "lineage"):
        assert verb in proc.stdout, verb
    assert not (SCHEMA_DIR / "nf-order-branch.schema.json").exists()
    assert not (SCHEMA_DIR / "nf-order-branchset.schema.json").exists()


# 2. create from main: new draft, inherits all reusable fields, main bytes unchanged
def test_q02_create_branch_new_order_parent_untouched(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    main_bytes = main_p.read_bytes()
    main_doc = _read(main_p)
    main_dig = digest(main_doc)
    res = _create(root)
    assert res["action"] == "created" and res["schema"] == "nf-order-branch-create/1" and res["order_written"] is True
    assert res["branch_id"] == "obr_b-001" and res["order_id"] == "po_branch-0001"
    o = res["branch_order"]
    assert o["schema"] == "nf-production-order/1" and o["id"] == "po_branch-0001" and o["id"] != main_doc["id"]
    assert o["state"] == "draft" and o["revision"] == 1 and o["runs"] == [] and o["release_digest"] is None
    for f in ob.REUSABLE_FIELDS:
        assert o[f] == main_doc[f], f
    assert "inherits_from" not in o and "delta_summary" not in o and "parent_revision" not in o
    hist = o["history"][0]
    assert hist["action"] == "created" and hist["revision"] == 1 and hist["at"] == AT2 and hist["actor"] == "human:alice"
    for token in ("order-branch", "obr_b-001", "po_main-0001", main_dig):
        assert token in hist["detail"], token
    b = res["branch"]
    assert b["schema"] == "nf-order-branch/1" and b["id"] == "obr_b-001" and b["main_order_id"] == "po_main-0001"
    assert b["parent_order_id"] == "po_main-0001" and b["branch_order_id"] == "po_branch-0001"
    assert b["branch_index"] == 1 and b["state"] == "active"
    assert b["overrides"] == {} and b["delta"] == {"override_fields": [], "changed_paths": [], "change_count": 0}
    assert b["base_digest"] == main_dig == res["base_digest"] and b["base_revision"] == 1
    assert b["branch_order_digest"] == digest(o) == res["canonical_digest"]
    assert b["created_at"] == AT2 and b["created_by"] == "human:alice"
    for k in ("adopted_at", "adopted_by", "adopt_reason", "adoption_seq", "adoption_digest",
              "superseded_at", "superseded_by", "superseded_reason", "discarded_at", "discarded_by", "discard_reason"):
        assert b[k] is None, k
    assert b["branch_digest"] == ob.branch_digest(b) == res["branch_digest"] == res["recomputed_digest"]
    # main untouched (bytes/digest/revision) and still exists
    assert main_p.read_bytes() == main_bytes and digest(_read(main_p)) == main_dig
    assert res["parent"]["canonical_digest"] == main_dig and main_doc["revision"] == 1
    # stored files canonical & equal
    assert _read(root / "order-branches" / "obr_b-001.json") == b
    assert _read(root / "orders" / "po_branch-0001.json") == o
    s = _read(root / "order-branches" / "sets" / "po_main-0001.json")
    assert s["schema"] == "nf-order-branchset/1" and s["main_order_id"] == s["initial_main_order_id"] == "po_main-0001"
    assert s["current_main_order_id"] == "po_main-0001" and s["current_main_branch_id"] is None
    assert s["adoptions"] == [] and s["branch_ids"] == ["obr_b-001"]
    assert s["branchset_digest"] == ob.branchset_digest(s) == res["main"]["branchset_digest"]
    assert s == res["branchset"] and _pointer(root)["current_main_order_id"] == "po_main-0001"
    assert len(list((root / "orders").glob("po_*.json"))) == 2
    assert not list(root.rglob("*.lock"))
    # missing --confirm -> 006 exit 3, zero write
    snap = _tree(root)
    env = _err(_create(root, bid="obr_b-002", oid="po_branch-0002", confirm=False), "NF-OBR-006")
    assert env["result"] is None or isinstance(env.get("result"), dict)
    assert _tree(root) == snap and not (root / "order-branches" / "obr_b-002.json").exists()


# 3. overrides: whole-field replace (not deep merge) + paths old/new
def test_q03_overrides_replace_whole_fields_and_old_new_paths(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    main_bytes = main_p.read_bytes()
    main_doc = _read(main_p)
    ov = {
        "title": "支线标题",
        "goal": "支线目标",
        "parameters": {"tone": "formal"},
        "inputs": [{"slot": "brief", "uri": "brief-v2.md", "digest": "d" * 64, "kind": "file"}],
    }
    res = _create(root, overrides=ov)
    o = res["branch_order"]
    b = res["branch"]
    assert o["title"] == "支线标题" and o["intent"] == "支线目标"
    assert o["parameters"] == {"tone": "formal"}  # whole replace, audience/rounds removed
    assert o["inputs"] == [{"slot": "brief", "uri": "brief-v2.md", "digest": "d" * 64, "kind": "file"}]
    for f in ("recipe", "targets", "gates", "tags"):
        assert o[f] == main_doc[f], f
    assert b["overrides"] == {"title": "支线标题", "intent": "支线目标", "parameters": {"tone": "formal"}, "inputs": ov["inputs"]}
    assert b["delta"]["override_fields"] == ["title", "intent", "inputs", "parameters"]
    paths = b["delta"]["changed_paths"]
    assert paths == res["changed_paths"]
    assert paths == ["$.title", "$.intent", "$.inputs[0].digest", "$.inputs[0].uri", "$.inputs[1]", "$.parameters.audience", "$.parameters.rounds", "$.parameters.tone"], paths
    assert b["delta"]["change_count"] == len(paths) == res["delta"]["change_count"]
    by_path = {c["path"]: c for c in res["changed"]}
    assert by_path["$.intent"] == {"path": "$.intent", "kind": "changed", "old": "第一季 目标", "new": "支线目标", "field": "intent"}
    assert by_path["$.parameters.tone"] == {"path": "$.parameters.tone", "kind": "changed", "old": "warm", "new": "formal", "field": "parameters"}
    assert by_path["$.parameters.rounds"]["old"] == 2 and by_path["$.parameters.rounds"]["new"] is None and by_path["$.parameters.rounds"]["kind"] == "removed"
    assert by_path["$.inputs[1]"]["kind"] == "removed" and by_path["$.inputs[1]"]["old"]["slot"] == "notes"
    assert res["override_fields"] == ["title", "intent", "inputs", "parameters"]
    assert res["inherited_fields"] == ["recipe", "targets", "gates", "tags"]
    # parent bytes/digest never change
    assert main_p.read_bytes() == main_bytes
    assert digest(_read(main_p)) == b["base_digest"] == res["base_digest"]
    # aliases params/intent normalize
    r2 = _create(root, bid="obr_b-002", oid="po_branch-0002", overrides={"params": {"tone": "casual"}, "intent": "别名目标"})
    assert r2["branch_order"]["parameters"] == {"tone": "casual"} and r2["branch_order"]["intent"] == "别名目标"
    assert r2["branch"]["overrides"] == {"intent": "别名目标", "parameters": {"tone": "casual"}}
    assert r2["branch"]["delta"]["override_fields"] == ["intent", "parameters"]


# 4. invalid overrides / missing confirm / bad ids -> zero write
def test_q04_invalid_overrides_and_bad_inputs_zero_write(tmp_path):
    root = tmp_path / "root"
    _make_order(root, tmp_path)
    snap = _tree(root)
    bad = [
        ({"unknownKey": 1}, "NF-OBR-008"),
        ({"goal": "a", "intent": "b"}, "NF-OBR-008"),
        ({"params": {"a": 1}, "parameters": {"a": 2}}, "NF-OBR-008"),
        ({"parameters": {"ratio": 1.5}}, "NF-OBR-008"),
        ({"inputs": [{"slot": "brief"}]}, "NF-OBR-008"),
        ([], "NF-OBR-008"),
        ("not-an-object", "NF-OBR-008"),
    ]
    for i, (ov, code) in enumerate(bad):
        res = _cli(root, "create", "--from", "po_main-0001", "--id", f"obr_bad-{i:02d}", "--order-id", f"po_bad-{i:04d}",
                   "--overrides", json.dumps(ov), "--at", AT2, "--confirm")
        _err(res, code)
        assert _tree(root) == snap, (i, ov)
    # malformed JSON text -> NF-OBR-008
    _err(_cli(root, "create", "--from", "po_main-0001", "--overrides", "{not-json", "--confirm"), "NF-OBR-008")
    assert _tree(root) == snap
    # missing confirm with otherwise valid overrides -> 006 zero write
    _err(_cli(root, "create", "--from", "po_main-0001", "--id", "obr_noconfirm-01", "--order-id", "po_noconfirm-0001",
              "--overrides", json.dumps({"parameters": {"tone": "x"}})), "NF-OBR-006")
    assert _tree(root) == snap
    # bad branch id / bad order id -> 010 zero write
    _err(_cli(root, "create", "--from", "po_main-0001", "--id", "bad-id", "--order-id", "po_ok-0001", "--at", AT2, "--confirm"), "NF-OBR-010")
    _err(_cli(root, "create", "--from", "po_main-0001", "--id", "obr_ok-001", "--order-id", "bad-id", "--at", AT2, "--confirm"), "NF-OBR-010")
    assert _tree(root) == snap
    # unknown main -> 005; invalid main id -> 005
    _err(_cli(root, "create", "--from", "po_missing-0001", "--id", "obr_x-001", "--order-id", "po_x-0001", "--at", AT2, "--confirm"), "NF-OBR-005")
    _err(_cli(root, "create", "--from", "not-a-po", "--id", "obr_x-001", "--order-id", "po_x-0001", "--at", AT2, "--confirm"), "NF-OBR-005")
    assert _tree(root) == snap
    # empty --at -> 010
    _err(_cli(root, "create", "--from", "po_main-0001", "--id", "obr_x-001", "--order-id", "po_x-0001", "--at", "  ", "--confirm"), "NF-OBR-010")
    assert _tree(root) == snap


# 5. multiple parallel branches from same main + independent orders; fork rules
def test_q05_multiple_branches_parallel_and_fork_rules(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    main_bytes = main_p.read_bytes()
    main_dig = digest(_read(main_p))
    b1 = _create(root, bid="obr_b-001", oid="po_branch-0001", overrides={"parameters": {"tone": "formal"}})
    b1_file = root / "order-branches" / "obr_b-001.json"
    b1_branch_bytes = b1_file.read_bytes()
    b1_order_bytes = (root / "orders" / "po_branch-0001.json").read_bytes()
    b2 = _create(root, bid="obr_b-002", oid="po_branch-0002", overrides={"parameters": {"tone": "casual"}, "goal": "路线B"}, at=AT3)
    b3 = _create(root, bid="obr_b-003", oid="po_branch-0003", overrides={"title": "路线C", "recipe": {"id": "rcp_story", "version": "2.0.0", "digest": "e" * 64}}, at=AT4)
    # b1 file and main never rewritten by later sibling creations
    assert b1_file.read_bytes() == b1_branch_bytes
    assert (root / "orders" / "po_branch-0001.json").read_bytes() == b1_order_bytes
    assert main_p.read_bytes() == main_bytes and digest(_read(main_p)) == main_dig
    branches = {b["branch_id"]: b for b in [b1, b2, b3]}
    assert [branches[k]["branch"]["branch_index"] for k in ("obr_b-001", "obr_b-002", "obr_b-003")] == [1, 2, 3]
    assert [branches[k]["order_id"] for k in ("obr_b-001", "obr_b-002", "obr_b-003")] == ["po_branch-0001", "po_branch-0002", "po_branch-0003"]
    assert branches["obr_b-001"]["branch"]["overrides"]["parameters"] == {"tone": "formal"}
    assert branches["obr_b-002"]["branch"]["overrides"]["parameters"] == {"tone": "casual"}
    assert branches["obr_b-003"]["branch"]["overrides"] == {"title": "路线C", "recipe": {"id": "rcp_story", "version": "2.0.0", "digest": "e" * 64}}
    for k in ("obr_b-001", "obr_b-002", "obr_b-003"):
        assert branches[k]["branch"]["base_digest"] == main_dig and branches[k]["branch"]["main_order_id"] == "po_main-0001"
    st = _read(root / "order-branches" / "sets" / "po_main-0001.json")
    assert st["branch_ids"] == ["obr_b-001", "obr_b-002", "obr_b-003"] and st["current_main_order_id"] == "po_main-0001"
    assert len(list((root / "orders").glob("po_*.json"))) == 4
    assert len(list((root / "order-branches").glob("obr_*.json"))) == 3
    # from an active branch draft -> rejected 013 zero write
    snap = _tree(root)
    _err(_cli(root, "create", "--from", "po_branch-0002", "--id", "obr_b-004", "--order-id", "po_branch-0004", "--at", AT5, "--confirm"), "NF-OBR-013")
    assert _tree(root) == snap
    # adopt b1; new current main = b1 order; then branch from adopted main is allowed (same main_order_id)
    ad = _adopt(root, "obr_b-001", at=AT5)
    assert ad["main"]["current_main_order_id"] == "po_branch-0001"
    b1_doc = _read(root / "orders" / "po_branch-0001.json")
    b4 = _create(root, from_oid="po_branch-0001", bid="obr_b-004", oid="po_branch-0004", overrides={"parameters": {"tone": "bold"}}, at=AT6)
    assert b4["branch"]["main_order_id"] == "po_main-0001" and b4["branch"]["parent_order_id"] == "po_branch-0001"
    assert b4["branch"]["base_digest"] == digest(b1_doc) and b4["branch"]["branch_index"] == 4
    # from historical initial main is still allowed -> branch_index 5
    b5 = _create(root, from_oid="po_main-0001", bid="obr_b-005", oid="po_branch-0005", overrides={"tags": ["x"]}, at=AT7)
    assert b5["branch"]["branch_index"] == 5 and b5["branch"]["parent_order_id"] == "po_main-0001"
    assert _read(root / "order-branches" / "sets" / "po_main-0001.json")["branch_ids"] == ["obr_b-001", "obr_b-002", "obr_b-003", "obr_b-004", "obr_b-005"]
    assert main_p.read_bytes() == main_bytes


# 6. adopt gate: confirm + non-empty reason + named by -> zero write
def test_q06_adopt_gate_confirm_reason_by_zero_write(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    _create(root)
    snap = _tree(root)
    cases = [
        _cli(root, "adopt", "obr_b-001", "--reason", "好", "--by", "human:alice", "--at", AT3),
        _cli(root, "adopt", "obr_b-001", "--confirm", "--reason", "", "--by", "human:alice", "--at", AT3),
        _cli(root, "adopt", "obr_b-001", "--confirm", "--reason", "   ", "--by", "human:alice", "--at", AT3),
        _cli(root, "adopt", "obr_b-001", "--confirm", "--by", "human:alice", "--at", AT3),
        _cli(root, "adopt", "obr_b-001", "--confirm", "--reason", "好", "--at", AT3),
        _cli(root, "adopt", "obr_b-001", "--confirm", "--reason", "好", "--by", "   ", "--at", AT3),
        _cli(root, "adopt", "obr_b-001", "--reason", "好", "--by", "human:alice", "--at", AT3, "--confirm", "--reason", ""),
    ]
    for res in cases:
        _err(res, "NF-OBR-006")
        assert _tree(root) == snap
    assert _read(root / "order-branches" / "obr_b-001.json")["state"] == "active"
    p = _pointer(root)
    assert p["current_main_order_id"] == "po_main-0001" and p["current_main_branch_id"] is None and p["adoptions_count"] == 0
    # bad branch id -> 010; unknown branch -> 002; both zero write
    _err(_cli(root, "adopt", "bad-id", "--confirm", "--reason", "好", "--by", "human:alice"), "NF-OBR-010")
    _err(_cli(root, "adopt", "obr_missing-001", "--confirm", "--reason", "好", "--by", "human:alice"), "NF-OBR-002")
    assert _tree(root) == snap
    # success works and points main to branch order
    ad = _adopt(root, "obr_b-001", at=AT3)
    assert ad["action"] == "adopted" and ad["state"] == "adopted"
    p = _pointer(root)
    assert p["current_main_order_id"] == "po_branch-0001" and p["current_main_branch_id"] == "obr_b-001" and p["adoptions_count"] == 1
    assert main_p.exists()


# 7. adopt success: pointer/state/adoption digest; old main bytes immutable
def test_q07_adopt_updates_pointer_old_main_immutable(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    main_bytes = main_p.read_bytes()
    main_dig = digest(_read(main_p))
    cr = _create(root, overrides={"parameters": {"tone": "formal"}})
    branch_order_p = root / "orders" / "po_branch-0001.json"
    branch_order_bytes = branch_order_p.read_bytes()
    branch_dig = digest(cr["branch_order"])
    res = _adopt(root, "obr_b-001", reason="试跑产出更稳", by="human:alice", at=AT3)
    assert res["schema"] == "nf-order-branch-adopt/1" and res["action"] == "adopted" and res["idempotent"] is False
    assert res["previous_main"] == {"order_id": "po_main-0001", "branch_id": None}
    b = _read(root / "order-branches" / "obr_b-001.json")
    assert b == res["branch"]
    assert b["state"] == "adopted" and b["adopted_at"] == AT3 and b["adopted_by"] == "human:alice"
    assert b["adopt_reason"] == "试跑产出更稳" and b["adoption_seq"] == 1
    assert b["superseded_at"] is None and b["discarded_at"] is None
    s = _read(root / "order-branches" / "sets" / "po_main-0001.json")
    assert s == res["branchset"]
    assert len(s["adoptions"]) == 1
    a = s["adoptions"][0]
    assert a["seq"] == 1 and a["branch_id"] == "obr_b-001"
    assert a["from_main_order_id"] == "po_main-0001" and a["to_main_order_id"] == "po_branch-0001"
    assert a["adopted_at"] == AT3 and a["adopted_by"] == "human:alice" and a["reason"] == "试跑产出更稳"
    payload = {k: a[k] for k in ("branch_id", "seq", "from_main_order_id", "to_main_order_id", "adopted_at", "adopted_by", "reason")}
    assert a["adoption_digest"] == ob.adoption_digest(payload) == b["adoption_digest"] == res["adoption_digest"]
    assert res["adoption"] == a
    assert s["current_main_order_id"] == "po_branch-0001" and s["current_main_branch_id"] == "obr_b-001"
    assert s["initial_main_order_id"] == "po_main-0001" and s["main_order_id"] == "po_main-0001"
    assert s["branch_ids"] == ["obr_b-001"]
    assert s["branchset_digest"] == ob.branchset_digest(s) == res["branchset_digest"] == res["recomputed_branchset_digest"]
    assert b["branch_digest"] == ob.branch_digest(b) == res["branch_digest"] == res["recomputed_branch_digest"]
    p = _pointer(root)
    assert p["current_main_order_id"] == "po_branch-0001" and p["current_main_branch_id"] == "obr_b-001"
    assert p["adoptions_count"] == 1 and p["consistent"] is True and p["branch_count"] == 1
    # old main bytes/digest/state never changed, branch order bytes never changed
    assert main_p.read_bytes() == main_bytes and digest(_read(main_p)) == main_dig
    assert _read(main_p)["state"] == "draft" and main_p.exists()
    assert branch_order_p.read_bytes() == branch_order_bytes and digest(_read(branch_order_p)) == branch_dig
    # show reflects current-main and intact digests
    sh = _ok(_cli(root, "show", "obr_b-001"))
    assert sh["state"] == "adopted" and sh["lineage"]["is_current_main"] is True and sh["lineage"]["is_mainline"] is True
    assert sh["branch_order"]["digest_matches_created"] is True and sh["base"]["digest_matches_base"] is True
    assert sh["main"]["current_main_order_id"] == "po_branch-0001"
    assert not list(root.rglob("*.lock"))


# 8. second adoption supersedes previous main branch; append-only; idempotent; conflicts; re-adopt
def test_q08_multi_adoption_supersede_append_only_idempotent_conflict(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    main_bytes = main_p.read_bytes()
    _create(root, bid="obr_b-001", oid="po_branch-0001", overrides={"parameters": {"tone": "formal"}})
    _create(root, bid="obr_b-002", oid="po_branch-0002", overrides={"parameters": {"tone": "casual"}}, at=AT2)
    _create(root, bid="obr_b-003", oid="po_branch-0003", overrides={"parameters": {"tone": "bold"}}, at=AT2)
    ad1 = _adopt(root, "obr_b-001", reason="先试A", at=AT3)
    set_p = root / "order-branches" / "sets" / "po_main-0001.json"
    set1 = _read(set_p)
    ad1_entry = copy.deepcopy(set1["adoptions"][0])
    b1_adopted_bytes = (root / "order-branches" / "obr_b-001.json").read_bytes()
    b1_order_bytes = (root / "orders" / "po_branch-0001.json").read_bytes()
    b2_bytes = (root / "order-branches" / "obr_b-002.json").read_bytes()
    b3_bytes = (root / "order-branches" / "obr_b-003.json").read_bytes()
    ad2 = _adopt(root, "obr_b-002", reason="B 更合适", by="human:bob", at=AT4)
    assert ad2["action"] == "adopted" and ad2["previous_main"] == {"order_id": "po_branch-0001", "branch_id": "obr_b-001"}
    set2 = _read(set_p)
    assert len(set2["adoptions"]) == 2 and set2["adoptions"][0] == ad1_entry  # append-only old entry untouched
    a1, a2 = set2["adoptions"]
    assert a2["seq"] == 2 and a2["branch_id"] == "obr_b-002"
    assert a2["from_main_order_id"] == "po_branch-0001" and a2["to_main_order_id"] == "po_branch-0002"
    assert a2["adopted_by"] == "human:bob" and a2["reason"] == "B 更合适"
    assert set2["current_main_order_id"] == "po_branch-0002" and set2["current_main_branch_id"] == "obr_b-002"
    assert set2["branch_ids"] == ["obr_b-001", "obr_b-002", "obr_b-003"]
    b1 = _read(root / "order-branches" / "obr_b-001.json")
    b2 = _read(root / "order-branches" / "obr_b-002.json")
    assert b1["state"] == "superseded" and b1["adopted_at"] == AT3 and b1["adoption_seq"] == 1
    assert b1["adoption_digest"] == ad1_entry["adoption_digest"] == ad1["adoption_digest"]
    assert b1["superseded_at"] == AT4 and b1["superseded_by"] == "human:bob" and "obr_b-002" in b1["superseded_reason"]
    assert b1["discarded_at"] is None and b1["branch_digest"] == ob.branch_digest(b1)
    assert b2["state"] == "adopted" and b2["adoption_seq"] == 2 and b2["adopt_reason"] == "B 更合适"
    assert b2["adoption_digest"] == a2["adoption_digest"]
    assert b2["branch_digest"] == ob.branch_digest(b2)
    assert b2["branch_order_digest"] == digest(_read(root / "orders" / "po_branch-0002.json"))
    # superseded target order and old main bytes never touched; other active branch unchanged
    assert (root / "orders" / "po_branch-0001.json").read_bytes() == b1_order_bytes
    assert main_p.read_bytes() == main_bytes
    assert (root / "order-branches" / "obr_b-003.json").read_bytes() == b3_bytes
    assert _read(root / "order-branches" / "obr_b-003.json")["state"] == "active"
    assert ad2["previous_branch"]["id"] == "obr_b-001" and ad2["previous_branch"]["state"] == "superseded"
    # idempotent re-adopt of current main: action=already, zero byte change
    snap = _tree(root)
    again = _adopt(root, "obr_b-002", reason="重复采纳", by="human:bob", at=AT5)
    assert again["action"] == "already" and again["idempotent"] is True
    assert again["state"] == "adopted" and again["adoption_digest"] == a2["adoption_digest"]
    assert again["main"]["current_main_order_id"] == "po_branch-0002" and again["main"]["adoptions_count"] == 2
    assert _tree(root) == snap
    # discard current-main branch -> 009 zero write; adopt discarded -> 009 zero write
    _err(_cli(root, "discard", "obr_b-002", "--confirm", "--reason", "x", "--by", "human:bob", "--at", AT5), "NF-OBR-009")
    assert _tree(root) == snap
    _discard(root, "obr_b-003", reason="弃C", at=AT5)
    snap2 = _tree(root)
    _err(_cli(root, "adopt", "obr_b-003", "--confirm", "--reason", "试", "--by", "human:bob", "--at", AT6), "NF-OBR-009")
    assert _tree(root) == snap2
    # re-adopt superseded b1 -> adopted again (seq 3), b2 superseded, old entries untouched
    b2_before = _read(root / "order-branches" / "obr_b-002.json")
    ad3 = _adopt(root, "obr_b-001", reason="回切 A", at=AT6)
    assert ad3["action"] == "adopted" and ad3["state"] == "adopted"
    set3 = _read(set_p)
    assert len(set3["adoptions"]) == 3 and set3["adoptions"][:2] == set2["adoptions"]
    a3 = set3["adoptions"][2]
    assert a3["seq"] == 3 and a3["branch_id"] == "obr_b-001"
    assert a3["from_main_order_id"] == "po_branch-0002" and a3["to_main_order_id"] == "po_branch-0001"
    assert set3["current_main_order_id"] == "po_branch-0001" and set3["current_main_branch_id"] == "obr_b-001"
    b1b = _read(root / "order-branches" / "obr_b-001.json")
    assert b1b["state"] == "adopted" and b1b["adoption_seq"] == 3 and b1b["superseded_at"] is None
    b2b = _read(root / "order-branches" / "obr_b-002.json")
    assert b2b["state"] == "superseded" and b2b["adoption_seq"] == 2 and b2b["superseded_at"] == AT6
    assert b2b["adoption_digest"] == b2_before["adoption_digest"] and b2b["adopted_at"] == b2_before["adopted_at"]
    assert (root / "orders" / "po_branch-0002.json").exists() and main_p.read_bytes() == main_bytes
    sh = _ok(_cli(root, "show", "obr_b-002"))
    assert sh["state"] == "superseded" and sh["lineage"]["is_current_main"] is False and sh["lineage"]["is_mainline"] is True


# 9. discard only touches target branch; main pointer and main order untouched
def test_q09_discard_only_branch_main_unchanged(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    main_bytes = main_p.read_bytes()
    _create(root, bid="obr_b-001", oid="po_branch-0001", overrides={"parameters": {"tone": "formal"}})
    _create(root, bid="obr_b-002", oid="po_branch-0002", overrides={"parameters": {"tone": "casual"}}, at=AT2)
    set_p = root / "order-branches" / "sets" / "po_main-0001.json"
    set_before = set_p.read_bytes()
    b1_order_bytes = (root / "orders" / "po_branch-0001.json").read_bytes()
    b2_branch_bytes = (root / "order-branches" / "obr_b-002.json").read_bytes()
    b1_before = _read(root / "order-branches" / "obr_b-001.json")
    res = _discard(root, "obr_b-001", reason="方案A不试了", by="human:alice", at=AT3)
    assert res["schema"] == "nf-order-branch-discard/1" and res["action"] == "discarded" and res["idempotent"] is False
    assert res["state"] == "discarded" and res["previous_state"] == "active"
    assert res["main"]["current_main_order_id"] == "po_main-0001" and res["main"]["current_main_branch_id"] is None
    assert res["main"]["adoptions_count"] == 0 and res["main_unchanged"] is True and res["branch_order_unchanged"] is True
    b1 = _read(root / "order-branches" / "obr_b-001.json")
    assert b1 == res["branch"]
    assert b1["state"] == "discarded" and b1["discarded_at"] == AT3 and b1["discarded_by"] == "human:alice"
    assert b1["discard_reason"] == "方案A不试了"
    assert b1["branch_order_digest"] == b1_before["branch_order_digest"] and b1["base_digest"] == b1_before["base_digest"]
    assert b1["adopted_at"] is None and b1["superseded_at"] is None
    assert b1["branch_digest"] == ob.branch_digest(b1) == res["branch_digest"] == res["recomputed_branch_digest"]
    # main order, set/pointer, target branch order, other branch: bytes all unchanged
    assert main_p.read_bytes() == main_bytes
    assert set_p.read_bytes() == set_before
    assert (root / "orders" / "po_branch-0001.json").read_bytes() == b1_order_bytes
    assert (root / "order-branches" / "obr_b-002.json").read_bytes() == b2_branch_bytes
    p = _pointer(root)
    assert p["current_main_order_id"] == "po_main-0001" and p["current_main_branch_id"] is None
    assert p["adoptions_count"] == 0 and p["consistent"] is True and p["branch_count"] == 2
    bl = _ok(_cli(root, "list", "--state", "discarded"))
    assert bl["total"] == 1 and bl["branches"][0]["id"] == "obr_b-001"
    # repeat discard -> already, zero write
    snap = _tree(root)
    again = _discard(root, "obr_b-001", reason="再点一次", at=AT4)
    assert again["action"] == "already" and again["idempotent"] is True and again["state"] == "discarded"
    assert _tree(root) == snap
    # discard gate: confirm/reason/by required, zero write
    for argv in (
        ["discard", "obr_b-002", "--reason", "x", "--by", "human:alice", "--at", AT4],
        ["discard", "obr_b-002", "--confirm", "--reason", "  ", "--by", "human:alice", "--at", AT4],
        ["discard", "obr_b-002", "--confirm", "--reason", "x", "--at", AT4],
        ["discard", "obr_b-002", "--confirm", "--reason", "x", "--by", "", "--at", AT4],
    ):
        _err(_cli(root, *argv), "NF-OBR-006")
        assert _tree(root) == snap
    # discard remaining active; main pointer still initial main
    r3 = _discard(root, "obr_b-002", reason="也不试了", at=AT5)
    assert r3["state"] == "discarded" and r3["main"]["current_main_order_id"] == "po_main-0001"
    assert _pointer(root)["current_main_order_id"] == "po_main-0001" and main_p.read_bytes() == main_bytes
    assert set_p.read_bytes() == set_before


# 10. show / list / tree / lineage
def test_q10_show_list_tree_lineage(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    b1o = _create(root, bid="obr_b-001", oid="po_branch-0001", overrides={"parameters": {"tone": "formal"}})["branch_order"]
    b2o = _create(root, bid="obr_b-002", oid="po_branch-0002", overrides={"parameters": {"tone": "casual"}}, at=AT2)["branch_order"]
    _adopt(root, "obr_b-001", reason="A先跑", by="human:alice", at=AT3)
    b3r = _create(root, from_oid="po_branch-0001", bid="obr_b-003", oid="po_branch-0003", overrides={"parameters": {"tone": "bold"}}, at=AT4)
    _adopt(root, "obr_b-003", reason="A改进版", by="human:bob", at=AT5)
    _discard(root, "obr_b-002", reason="B 不要", at=AT6)
    b3o = b3r["branch_order"]

    l = _ok(_cli(root, "list"))
    l2 = _ok(_cli(root, "list"))
    assert l["schema"] == "nf-order-branch-list/1" and l["total"] == 3 and l["valid_count"] == 3 and l["invalid_count"] == 0
    assert l["list_digest"] == l2["list_digest"]
    states = {b["id"]: b["state"] for b in l["branches"]}
    assert states == {"obr_b-001": "superseded", "obr_b-002": "discarded", "obr_b-003": "adopted"}
    assert [b["branch_index"] for b in l["branches"]] == [1, 2, 3]
    assert len(l["main_pointers"]) == 1
    mp = l["main_pointers"][0]
    assert mp["main_order_id"] == "po_main-0001" and mp["initial_main_order_id"] == "po_main-0001"
    assert mp["current_main_order_id"] == "po_branch-0003" and mp["current_main_branch_id"] == "obr_b-003"
    assert mp["adoptions_count"] == 2 and mp["consistent"] is True and mp["branch_count"] == 3
    assert _ok(_cli(root, "list", "--state", "adopted"))["branches"][0]["id"] == "obr_b-003"
    assert _ok(_cli(root, "list", "--state", "active"))["total"] == 0
    assert _ok(_cli(root, "list", "--state", "discarded"))["branches"][0]["id"] == "obr_b-002"
    assert _ok(_cli(root, "list", "--state", "superseded"))["branches"][0]["id"] == "obr_b-001"
    assert _ok(_cli(root, "list", "--main", "po_main-0001"))["total"] == 3
    assert _ok(_cli(root, "list", "--main", "po_other-0001"))["total"] == 0
    _err(_cli(root, "list", "--state", "nope"), "NF-E-003")  # argparse choices
    _err(_cli(root, "list", "--main", "bad"), "NF-OBR-010")
    with pytest.raises(Exception) as ei:
        ob.list_branches(root, state="nope")
    assert getattr(ei.value, "code", None) == "NF-OBR-010"

    sh = _ok(_cli(root, "show", "obr_b-003"))
    assert sh["schema"] == "nf-order-branch-show/1" and sh["branch_id"] == "obr_b-003" and sh["state"] == "adopted"
    assert sh["branch_digest"] == ob.branch_digest(sh["branch"]) == sh["recomputed_digest"]
    assert sh["branch_order"]["digest_matches_created"] is True and sh["branch_order"]["state"] == "draft"
    assert sh["branch_order"]["current_digest"] == digest(b3o)
    assert sh["base"]["digest_matches_base"] is True and sh["base"]["order_id"] == "po_branch-0001"
    assert sh["lineage"]["base_digest"] == digest(b1o)
    assert sh["lineage"]["parent_order_id"] == "po_branch-0001" and sh["lineage"]["is_current_main"] is True and sh["lineage"]["is_mainline"] is True
    assert sh["main"]["current_main_order_id"] == "po_branch-0003"
    assert [e["type"] for e in sh["events"]].count("branch_adopted") == 2
    sh2 = _ok(_cli(root, "show", "obr_b-002"))
    assert sh2["state"] == "discarded" and sh2["lineage"]["is_current_main"] is False and sh2["lineage"]["is_mainline"] is False
    assert sh2["branch_order"]["digest_matches_created"] is True and sh2["base"]["digest_matches_base"] is True
    sh1 = _ok(_cli(root, "show", "obr_b-001"))
    assert sh1["state"] == "superseded" and sh1["lineage"]["is_mainline"] is True and sh1["lineage"]["is_current_main"] is False
    _err(_cli(root, "show", "obr_missing-001"), "NF-OBR-002")
    _err(_cli(root, "show", "bad-id"), "NF-OBR-010")

    tr = _ok(_cli(root, "tree"))
    tr2 = _ok(_cli(root, "tree", "obr_b-001"))
    assert tr["schema"] == "nf-order-branch-tree/1" and tr["set_count"] == 1 and tr["branch_count"] == 3
    assert tr["tree_digest"] == tr2["tree_digest"] and digest({"sets": tr["sets"]}) == tr["tree_digest"]
    s0 = tr["sets"][0]
    assert s0["main_order_id"] == "po_main-0001" and s0["initial_main_order_id"] == "po_main-0001"
    assert s0["current_main_order_id"] == "po_branch-0003" and s0["current_main_branch_id"] == "obr_b-003"
    assert [n["order_id"] for n in s0["mainline"]] == ["po_main-0001", "po_branch-0001", "po_branch-0003"]
    assert [n["role"] for n in s0["mainline"]] == ["initial_main", "adopted_main", "adopted_main"]
    assert [n["branch_id"] for n in s0["mainline"]] == [None, "obr_b-001", "obr_b-003"]
    assert len(s0["mainline_edges"]) == 2 and [e["seq"] for e in s0["mainline_edges"]] == [1, 2]
    assert len(s0["edges"]) == 3 and len(s0["branches"]) == 3
    assert {e["branch_id"] for e in s0["edges"]} == {"obr_b-001", "obr_b-002", "obr_b-003"}
    b3t = next(b for b in s0["branches"] if b["branch_id"] == "obr_b-003")
    assert b3t["parent_order_id"] == "po_branch-0001" and b3t["state"] == "adopted" and b3t["is_current_main"] is True
    assert s0["branchset_digest"] == s0["recomputed_digest"]
    assert _ok(_cli(root, "tree", "po_main-0001"))["sets"][0]["main_order_id"] == "po_main-0001"
    assert _ok(_cli(root, "tree", "po_branch-0002"))["set_count"] == 1
    _err(_cli(root, "tree", "po_not-in-set-0001"), "NF-OBR-002")

    ln = _ok(_cli(root, "lineage", "obr_b-003"))
    assert ln["schema"] == "nf-order-branch-lineage/1" and ln["ref_kind"] == "branch" and ln["branch_id"] == "obr_b-003"
    assert ln["initial_main_order_id"] == "po_main-0001" and ln["current_main_order_id"] == "po_branch-0003"
    assert ln["current_main_branch_id"] == "obr_b-003" and ln["verified"] is True
    assert ln["branchset_digest"] == ln["recomputed_branchset_digest"]
    assert ln["lineage_digest"] == digest({k: v for k, v in ln.items() if k != "lineage_digest"})
    assert [n["order_id"] for n in ln["mainline"]] == ["po_main-0001", "po_branch-0001", "po_branch-0003"]
    assert len(ln["branches"]) == 3 and len(ln["adoptions"]) == 2
    rec = {b["branch_id"]: b for b in ln["branches"]}
    assert rec["obr_b-001"]["parent_order_id"] == "po_main-0001" and rec["obr_b-001"]["state"] == "superseded"
    assert rec["obr_b-003"]["parent_order_id"] == "po_branch-0001" and rec["obr_b-003"]["base_digest"] == digest(b1o)
    assert rec["obr_b-002"]["state"] == "discarded" and rec["obr_b-002"]["discard_reason"] == "B 不要"
    types = [e["type"] for e in ln["events"]]
    for t in ("branch_created", "branch_adopted", "branch_superseded", "branch_discarded"):
        assert t in types, t
    assert types.count("branch_created") == 3 and types.count("branch_adopted") == 2 and types.count("branch_superseded") == 1 and types.count("branch_discarded") == 1
    ev_at = [e.get("at") for e in ln["events"]]
    assert ev_at == sorted(ev_at)
    created3 = next(e for e in ln["events"] if e["type"] == "branch_created" and e["branch_id"] == "obr_b-003")
    assert created3["parent_order_id"] == "po_branch-0001" and created3["base_digest"] == digest(b1o) and created3["branch_order_id"] == "po_branch-0003"
    adopted_ev = [e for e in ln["events"] if e["type"] == "branch_adopted"]
    assert [e["seq"] for e in adopted_ev] == [1, 2] and adopted_ev[1]["reason"] == "A改进版" and adopted_ev[1]["by"] == "human:bob"
    # statuses of real orders
    om = {o["order_id"]: o for o in ln["orders"]}
    assert om["po_main-0001"]["exists"] is True and om["po_main-0001"]["state"] == "draft"
    assert om["po_branch-0003"]["current_digest"] == digest(b3o) and om["po_branch-0001"]["state"] == "draft"
    for ref, want_kind, want_bid in (("po_branch-0002", "order", "obr_b-002"), ("po_branch-0001", "order", "obr_b-001"), ("po_main-0001", "order", None)):
        lx = _ok(_cli(root, "lineage", ref))
        assert lx["ref_kind"] == want_kind and lx["branch_id"] == want_bid and lx["main_order_id"] == "po_main-0001"
        assert lx["lineage_digest"] == digest({k: v for k, v in lx.items() if k != "lineage_digest"})
    # unknown order with no branch lineage -> 002; unknown obr -> 002; malformed -> 010
    _err(_cli(root, "lineage", "po_unknown-0001"), "NF-OBR-002")
    _err(_cli(root, "lineage", "obr_missing-001"), "NF-OBR-002")
    _err(_cli(root, "lineage", "nonsense"), "NF-OBR-010")
    assert main_p.read_bytes() == main_p.read_bytes() and main_p.is_file()


# 11. tamper / tamper-restore fail closed
def test_q11_tamper_fail_closed_and_restore(tmp_path):
    root = tmp_path / "root"
    _make_order(root, tmp_path)
    _create(root, bid="obr_b-001", oid="po_branch-0001", overrides={"parameters": {"tone": "formal"}})
    _create(root, bid="obr_b-002", oid="po_branch-0002", overrides={"parameters": {"tone": "casual"}}, at=AT2)
    _adopt(root, "obr_b-001", at=AT3)
    bp = root / "order-branches" / "obr_b-001.json"
    sp = root / "order-branches" / "sets" / "po_main-0001.json"
    bp_bytes = bp.read_bytes()
    sp_bytes = sp.read_bytes()

    # (a) tamper branch field, digest stale -> 003 fail-closed everywhere
    x = _read(bp)
    x["created_by"] = "tampered"
    bp.write_text(json.dumps(x, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    _err(_cli(root, "show", "obr_b-001"), "NF-OBR-003")
    _err(_cli(root, "lineage", "obr_b-001"), "NF-OBR-003")
    _err(_cli(root, "tree"), "NF-OBR-003")
    _err(_cli(root, "diff", "obr_b-001"), "NF-OBR-003")
    lst = _ok(_cli(root, "list"))
    assert lst["invalid_count"] >= 1
    assert any(i["kind"] == "branch" and i["error"]["code"] == "NF-OBR-003" for i in lst["invalid"])
    snap = _tree(root)
    _err(_cli(root, "adopt", "obr_b-002", "--confirm", "--reason", "x", "--by", "human:alice", "--at", AT4), "NF-OBR-003")
    assert _tree(root) == snap
    bp.write_bytes(bp_bytes)
    assert _ok(_cli(root, "show", "obr_b-001"))["state"] == "adopted"

    # (b) tamper branch state and recompute branch_digest -> semantic 001 fail-closed
    y = _read(root / "order-branches" / "obr_b-002.json")
    y["state"] = "adopted"
    y["branch_digest"] = ob.branch_digest(y)
    b2p = root / "order-branches" / "obr_b-002.json"
    b2_bytes = b2p.read_bytes()
    b2p.write_text(json.dumps(y, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    _err(_cli(root, "show", "obr_b-002"), "NF-OBR-001")
    lst = _ok(_cli(root, "list"))
    assert any(i["kind"] == "branch" and i["error"]["code"] == "NF-OBR-001" for i in lst["invalid"])
    b2p.write_bytes(b2_bytes)

    # (c) tamper branchset pointer, digest stale -> 003
    z = _read(sp)
    z["current_main_order_id"] = "po_branch-0002"
    sp.write_text(json.dumps(z, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    _err(_cli(root, "show", "obr_b-001"), "NF-OBR-003")
    _err(_cli(root, "lineage", "obr_b-001"), "NF-OBR-003")
    _err(_cli(root, "tree"), "NF-OBR-003")
    lst = _ok(_cli(root, "list"))
    assert any(i["kind"] == "branchset" and i["error"]["code"] == "NF-OBR-003" for i in lst["invalid"])
    snap = _tree(root)
    _err(_cli(root, "discard", "obr_b-002", "--confirm", "--reason", "x", "--by", "human:alice", "--at", AT4), "NF-OBR-003")
    assert _tree(root) == snap
    sp.write_bytes(sp_bytes)
    assert _ok(_cli(root, "show", "obr_b-001"))["state"] == "adopted"

    # (d) coherent-looking adoption tamper (recompute adoption_digest & branchset_digest) but branch record disagrees -> cross-check 011
    z = _read(sp)
    z["adoptions"][0]["reason"] = "被偷改的原因"
    payload = {k: z["adoptions"][0][k] for k in ("branch_id", "seq", "from_main_order_id", "to_main_order_id", "adopted_at", "adopted_by", "reason")}
    z["adoptions"][0]["adoption_digest"] = ob.adoption_digest(payload)
    z["branchset_digest"] = ob.branchset_digest(z)
    assert ob.validate_branchset(z) == []
    sp.write_text(json.dumps(z, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    _err(_cli(root, "show", "obr_b-001"), "NF-OBR-011")
    _err(_cli(root, "tree"), "NF-OBR-011")
    lst = _ok(_cli(root, "list"))
    assert any(i["kind"] == "branchset" and i["error"]["code"] == "NF-OBR-011" for i in lst["invalid"])
    sp.write_bytes(sp_bytes)
    assert _ok(_cli(root, "show", "obr_b-001"))["state"] == "adopted"

    # (e) deleting a branch file is detected by append-only branch_ids -> list/tree fail closed
    b2_backup = b2p.read_bytes()
    b2p.unlink()
    lst = _ok(_cli(root, "list"))
    assert any(i["kind"] == "branchset" and i["error"]["code"] == "NF-OBR-011" for i in lst["invalid"])
    assert lst["main_pointers"][0]["consistent"] is False
    _err(_cli(root, "tree"), "NF-OBR-011")
    b2p.write_bytes(b2_backup)
    assert _ok(_cli(root, "show", "obr_b-002"))["state"] == "active"
    assert _ok(_cli(root, "tree"))["branch_count"] == 2


# 12. refs / id conflicts / lock / zero write
def test_q12_id_conflicts_lock_and_zero_write(tmp_path):
    root = tmp_path / "root"
    _make_order(root, tmp_path)
    _make_order(root, tmp_path, "po_standalone-0001", title="独立单", at=AT2)
    _create(root, bid="obr_b-001", oid="po_branch-0001")
    _create(root, bid="obr_b-002", oid="po_branch-0002", at=AT2)
    snap = _tree(root)
    # branch id already exists -> 007
    _err(_cli(root, "create", "--from", "po_main-0001", "--id", "obr_b-001", "--order-id", "po_new-0001", "--at", AT3, "--confirm"), "NF-OBR-007")
    # order id already exists -> 007 (does not overwrite existing order)
    _err(_cli(root, "create", "--from", "po_main-0001", "--id", "obr_b-009", "--order-id", "po_branch-0001", "--at", AT3, "--confirm"), "NF-OBR-007")
    assert _tree(root) == snap
    # write lock occupied -> 007 zero write (existing lock file unchanged)
    lock = root / "order-branches" / ".write.lock"
    lock.write_text("{\"pid\": 1}", encoding="utf-8")
    snap_locked = _tree(root)
    _err(_cli(root, "create", "--from", "po_main-0001", "--id", "obr_b-010", "--order-id", "po_new-0010", "--at", AT3, "--confirm"), "NF-OBR-007")
    _err(_cli(root, "adopt", "obr_b-001", "--confirm", "--reason", "x", "--by", "human:alice"), "NF-OBR-007")
    _err(_cli(root, "discard", "obr_b-001", "--confirm", "--reason", "x", "--by", "human:alice"), "NF-OBR-007")
    assert _tree(root) == snap_locked
    lock.unlink()
    assert _tree(root) == snap
    # standalone order (no branchset yet) can be a main root: first branch creates a new main set
    r = _create(root, from_oid="po_standalone-0001", bid="obr_s-001", oid="po_sbranch-0001", overrides={"parameters": {"tone": "x"}}, at=AT4)
    assert r["branch"]["main_order_id"] == "po_standalone-0001" and r["branch"]["parent_order_id"] == "po_standalone-0001"
    assert _read(root / "order-branches" / "sets" / "po_standalone-0001.json")["main_order_id"] == "po_standalone-0001"
    assert len(_ok(_cli(root, "list"))["main_pointers"]) == 2
    # fork from active branch order rejected 013; from discarded branch order rejected 013
    _discard(root, "obr_b-002", at=AT4)
    snap2 = _tree(root)
    for from_oid in ("po_branch-0001", "po_branch-0002"):
        _err(_cli(root, "create", "--from", from_oid, "--id", "obr_x-001", "--order-id", "po_x-0001", "--at", AT5, "--confirm"), "NF-OBR-013")
    assert _tree(root) == snap2
    # diff refs errors
    _err(_cli(root, "diff", "nonsense"), "NF-OBR-010")
    _err(_cli(root, "diff", "obr_missing-001"), "NF-OBR-002")
    _err(_cli(root, "diff", "po_missing-0001", "po_main-0001"), "NF-OBR-005")
    _err(_cli(root, "diff", "po_main-0001"), "NF-OBR-010")  # single po ref has no implicit against
    _err(_cli(root, "diff", "obr_b-001", "nonsense"), "NF-OBR-010")
    # list must still show the two main sets consistently
    assert _ok(_cli(root, "list"))["invalid_count"] == 0


# 13. CLI human surfaces / @file / stdin overrides / existing order lifecycle independent release
def test_q13_cli_surfaces_override_sources_and_order_lifecycle(tmp_path):
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path)
    ovp = _write_json(tmp_path / "ov.json", {"parameters": {"tone": "formal"}, "goal": "via file"})
    # --overrides @file
    r1 = _ok(_cli(root, "create", "--from", "po_main-0001", "--id", "obr_b-001", "--order-id", "po_branch-0001",
                  "--overrides", f"@{ovp}", "--by", "human:alice", "--at", AT2, "--confirm"))
    assert r1["branch_order"]["intent"] == "via file" and r1["branch_order"]["parameters"] == {"tone": "formal"}
    # --overrides plain .json path
    r2 = _ok(_cli(root, "create", "--from", "po_main-0001", "--id", "obr_b-002", "--order-id", "po_branch-0002",
                  "--overrides", str(ovp), "--by", "human:alice", "--at", AT2, "--confirm"))
    assert r2["branch_order"]["intent"] == "via file"
    # --overrides stdin "-"
    r3 = _ok(run_cli("--json", "order-branch", "--root", str(root), "create", "--from", "po_main-0001",
                     "--id", "obr_b-003", "--order-id", "po_branch-0003", "--overrides", "-", "--by", "human:alice",
                     "--at", AT2, "--confirm", stdin=json.dumps({"title": "stdin 标题"}, ensure_ascii=False).encode("utf-8")))
    assert r3["branch_order"]["title"] == "stdin 标题" and r3["changed_paths"] == ["$.title"]
    # human-readable surfaces (no --json)
    h = _cli(root, "create", "--from", "po_main-0001", "--id", "obr_b-004", "--order-id", "po_branch-0004", "--at", AT3, "--confirm", human=True)
    assert h.returncode == 0 and "what-if" in h.stdout and "obr_b-004" in h.stdout and "po_branch-0004" in h.stdout
    for argv, token in (
        (("list",), "obr_b-004"),
        (("show", "obr_b-004"), "source:"),
        (("diff", "obr_b-004"), "diff_digest="),
        (("tree",), "mainline[0]"),
        (("lineage", "obr_b-004"), "branch_created"),
        (("adopt", "obr_b-004", "--reason", "人读采纳", "--by", "human:alice", "--at", AT4, "--confirm"), "adopted"),
        (("discard", "obr_b-002", "--reason", "人读丢弃", "--by", "human:alice", "--at", AT4, "--confirm"), "discarded"),
    ):
        hh = _cli(root, *argv, human=True)
        assert hh.returncode == 0 and token in hh.stdout, (argv, hh.returncode, hh.stdout[:300], hh.stderr[:300])
    assert _pointer(root)["current_main_order_id"] == "po_branch-0004"
    # existing order lifecycle: release one branch order independently; main/other branch bytes untouched
    main_bytes = main_p.read_bytes()
    other_p = root / "orders" / "po_branch-0001.json"
    other_bytes = other_p.read_bytes()
    set_before = (root / "order-branches" / "sets" / "po_main-0001.json").read_bytes()
    rel = run_cli("--json", "order", "--root", str(root), "release", "po_branch-0004", "--at", AT5)
    assert rel.envelope()["ok"] is True, rel.stderr
    rel_doc = _read(root / "orders" / "po_branch-0004.json")
    assert rel_doc["state"] == "released"
    assert main_p.read_bytes() == main_bytes and other_p.read_bytes() == other_bytes
    assert (root / "order-branches" / "sets" / "po_main-0001.json").read_bytes() == set_before
    assert _pointer(root)["current_main_order_id"] == "po_branch-0004"
    sh = _ok(_cli(root, "show", "obr_b-004"))
    assert sh["branch_order"]["digest_matches_created"] is False and sh["branch_order"]["state"] == "released" and sh["branch_order"]["valid"] is True
    # branch record itself still valid: diff still works vs main
    d = _ok(_cli(root, "diff", "po_main-0001", "obr_b-004"))
    assert d["identical"] is True  # b4 inherited everything from main; only runtime metadata changed
    assert d["left"]["canonical_digest"] != d["right"]["canonical_digest"]
    assert _ok(_cli(root, "list"))["invalid_count"] == 0
    # existing CLI regressions
    for argv in (("order", "--help"), ("production-series", "--help"), ("order-batch", "--help"), ("production-template", "--help"), ("compat", "--help")):
        hh = run_cli("--json", *argv)
        assert hh.returncode == 0, argv
    ol = run_cli("--json", "order", "--root", str(root), "list")
    assert ol.envelope()["ok"] is True and ol.envelope()["result"]["total"] == 5
    assert not list(root.rglob("*.lock"))


# 14. perf + docs §66 / plan §10 + existing CLI regression
def test_q14_perf_docs_and_existing_cli_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    main_p = _make_order(root, tmp_path, "po_perf-main", title="性能主线")
    main_bytes = main_p.read_bytes()
    n = 30
    t0 = time.perf_counter()
    for i in range(n):
        r = ob.create_branch(root, "po_perf-main", {"parameters": {"i": i}}, order_id=f"po_perf-{i:04d}",
                             branch_id=f"obr_perf-{i:04d}", at=AT2, confirm=True)
        assert r["branch"]["state"] == "active" and r["branch"]["branch_index"] == i + 1
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_04_e2e.elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert len(list((root / "orders").glob("po_perf-*.json"))) == n + 1
    assert len(list((root / "order-branches").glob("obr_perf-*.json"))) == n
    st = _read(root / "order-branches" / "sets" / "po_perf-main.json")
    assert st["branch_ids"] == [f"obr_perf-{i:04d}" for i in range(n)] and st["current_main_order_id"] == "po_perf-main"
    t1 = time.perf_counter()
    listed = ob.list_branches(root)
    assert listed["total"] == n and listed["invalid_count"] == 0 and listed["main_pointers"][0]["consistent"] is True
    shown = ob.show_branch(root, "obr_perf-0000")
    assert shown["state"] == "active" and shown["lineage"]["base_digest"] == digest(_read(main_p))
    perf_results.append(perf_gate.check_samples("v7_04_e2e.elapsed_t1.max", budget_ms=10000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    tr = ob.branch_tree(root)
    assert tr["set_count"] == 1 and tr["branch_count"] == n
    assert tr["sets"][0]["mainline"] == [{"order_id": "po_perf-main", "role": "initial_main", "branch_id": None, "adoption_seq": None, "at": st["created_at"], "by": None, "reason": None, "adoption_digest": None}]
    ln = ob.branch_lineage(root, "obr_perf-0000")
    assert ln["ref_kind"] == "branch" and len(ln["branches"]) == n and len([e for e in ln["events"] if e["type"] == "branch_created"]) == n
    perf_results.append(perf_gate.check_samples("v7_04_e2e.elapsed_t2.max", budget_ms=10000.0, metric="max", samples_ms=[(time.perf_counter() - t2) * 1000.0], environment=_perf_env))
    t3 = time.perf_counter()
    d = ob.diff_branches(root, "po_perf-main", "obr_perf-0029")
    assert d["identical"] is False and d["changed_fields"] == ["parameters"] and d["change_count"] == 4
    assert all(c["path"].startswith("$.parameters.") for c in d["changes"])
    assert d["diff_digest"] == digest({k: v for k, v in d.items() if k != "diff_digest"})
    perf_results.append(perf_gate.check_samples("v7_04_e2e.elapsed_t3.max", budget_ms=2000.0, metric="max", samples_ms=[(time.perf_counter() - t3) * 1000.0], environment=_perf_env))
    # adopt last branch via engine: pointer moves; old main untouched
    ad = ob.adopt_branch(root, "obr_perf-0029", confirm=True, reason="性能路径采纳", by="human:perf", at=AT3)
    assert ad["action"] == "adopted" and ad["main"]["current_main_order_id"] == "po_perf-0029"
    assert ad["main"]["adoptions_count"] == 1 and main_p.read_bytes() == main_bytes
    assert ob.list_branches(root)["main_pointers"][0]["current_main_branch_id"] == "obr_perf-0029"
    # docs CLI §66
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 66." in cli_doc and "nf order-branch" in cli_doc
    section = cli_doc.split("## 66.")[1].split("\n## ")[0]
    for token in ("order-branch", "create", "list", "show", "diff", "adopt", "discard", "tree", "lineage",
                  "NF-OBR-", "nf-order-branch/1", "nf-order-branchset/1", "branch_digest", "branchset_digest",
                  "adoption_digest", "纯 Python", "Rust op", "MCP", "§10"):
        assert token in section, token
    # plan §10 收口
    plan_doc = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "CLI.md" in plan_doc
    sec = plan_doc.split("## 10.")[1]
    for token in ("test_v7_04_e2e.py", "14", "未做", "偏差"):
        assert token in sec, token
    # existing CLI regression
    h = run_cli("--json", "order", "--help")
    assert h.returncode == 0 and "release" in h.stdout and "run" in h.stdout
    for argv in (("production-template", "--help"), ("production-series", "--help"), ("order-batch", "--help"), ("compat", "--help")):
        assert run_cli("--json", *argv).returncode == 0, argv
    c = run_cli("--json", "order", "--root", str(root), "list")
    assert c.envelope()["ok"] is True and c.envelope()["result"]["total"] == n + 1
    assert not list(root.rglob("*.lock"))
    perf_gate.enforce(perf_results)
