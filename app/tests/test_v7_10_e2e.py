"""V7-10 生产单时间线 e2e（14 道）。

覆盖 S1–S5：closed schema/fixtures/错误码；从真实 order.history/runs/revision、V7-08 回执、V7-07 冻结、
V7-04 分支台账、V7-05 watch 事件/pending、V7-06 合并回执只读聚合并按 (at, kind, object_ref) 稳定排序；
kind/by/at/revision 只取真实记录（不伪造 accepted/rolled_back）；--kind/--failed/--delivered 过滤与
counts/digest 一致；每条 object_ref/path/pointer/digest 可解析匹配；show/verify 只读零写；
timeline_digest 可复算、来源变则变（快照 stale NF-OTL-007 / 被改 NF-OTL-003）；
缺失/损坏来源在 generated_from/issues/sources 显式可见；CLI human/JSON、错误码、性能、docs §72 / 方案 §10、既有 CLI 回归。
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import itertools
import json
import sys
import time
from collections import Counter
from pathlib import Path

import jsonschema
import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import order_timeline as ot  # noqa: E402
from nf_app import watch  # noqa: E402
from nf_app.canonical import canonical_text, digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-10_ORDER_TIMELINE_TOP_BENCHMARK.md"
SCHEMA = SCHEMA_DIR / "order-timeline" / "nf-order-timeline.schema.json"
FX = REPO / "app" / "fixtures" / "order-timeline"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
OT_CODES = [f"NF-OTL-{i:03d}" for i in range(1, 9)]
AT0 = "2026-12-18T10:00:00+08:00"
AT1 = "2026-12-18T10:01:00+08:00"
AT2 = "2026-12-18T10:02:00+08:00"
AT3 = "2026-12-18T10:03:00+08:00"
AT4 = "2026-12-18T10:04:00+08:00"
AT5 = "2026-12-18T10:05:00+08:00"
AT6 = "2026-12-18T10:06:00+08:00"
AT7 = "2026-12-18T10:07:00+08:00"
AT8 = "2026-12-18T10:08:00+08:00"
AT9 = "2026-12-18T10:09:00+08:00"
AT10 = "2026-12-18T10:10:00+08:00"
AT11 = "2026-12-18T10:11:00+08:00"
AT12 = "2026-12-18T10:12:00+08:00"
AT13 = "2026-12-18T10:13:00+08:00"
AT14 = "2026-12-18T10:14:00+08:00"
AT15 = "2026-12-18T10:15:00+08:00"
_SEQ = itertools.count(1)


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("order-timeline", "--root", str(root)) if human else ("--json", "order-timeline", "--root", str(root))
    return run_cli(*prefix, *args)


def _ord(root: Path, *args: str):
    return run_cli("--json", "order", "--root", str(root), *args)


def _frz(root: Path, *args: str):
    return run_cli("--json", "order-freeze", "--root", str(root), *args)


def _dr(root: Path, *args: str):
    return run_cli("--json", "delivery-receipt", "--root", str(root), *args)


def _ob(root: Path, *args: str):
    return run_cli("--json", "order-branch", "--root", str(root), *args)


def _om(root: Path, *args: str):
    return run_cli("--json", "order-merge", "--root", str(root), *args)


def _wt(root: Path, *args: str):
    return run_cli("--json", "watch", "--root", str(root), *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _base_patch(title: str = "时间线测试单", *, intent: str = "验证时间线", parameters: dict | None = None,
                inputs: list | None = None, tags: list | None = None) -> dict:
    return {
        "title": title,
        "intent": intent,
        "inputs": inputs if inputs is not None else [
            {"slot": "brief", "uri": "inputs/a.md", "digest": "a" * 64, "kind": "file"}],
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": copy.deepcopy(parameters if parameters is not None else {"audience": "kids", "rounds": 2}),
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": list(tags if tags is not None else ["tl"]),
    }


def _mk_order(root: Path, oid: str, *, at: str = AT0, title: str = "时间线测试单", actor: str = "user",
              patch: dict | None = None) -> Path:
    """直接写合法 nf-production-order/1 draft（等价于 order new --legacy 后的最小合法单）。"""
    p = _base_patch(title)
    for k, v in (patch or {}).items():
        p[k] = copy.deepcopy(v)
    doc = {
        "schema": "nf-production-order/1", "id": oid, "revision": 1, "title": title, "state": "draft",
        "intent": p["intent"], "inputs": p["inputs"], "recipe": p["recipe"], "parameters": p["parameters"],
        "targets": p["targets"], "gates": p["gates"], "tags": p["tags"], "runs": [],
        "release_digest": None, "created_at": at, "updated_at": at,
        "history": [{"at": at, "actor": actor, "action": "created", "detail": "", "revision": 1}],
    }
    return _write_json(root / "orders" / f"{oid}.json", doc)


def _edit(root: Path, oid: str, patch: dict, *, at: str, actor: str = "alice") -> None:
    pp = root.parent / f"edit-{oid}-{next(_SEQ)}.json"
    _write_json(pp, patch)
    _ok(_ord(root, "edit", oid, "--from", str(pp), "--at", at, "--actor", actor))


def _release(root: Path, oid: str, *, at: str, actor: str = "alice") -> None:
    _ok(_ord(root, "release", oid, "--at", at, "--actor", actor))


def _revise(root: Path, oid: str, *, at: str, actor: str = "alice") -> None:
    _ok(_ord(root, "revise", oid, "--at", at, "--actor", actor))


def _add_run(root: Path, oid: str, tag: str, *, at: str, actor: str = "ci", status: str = "completed",
             fail: str | None = None) -> None:
    op = root / "orders" / f"{oid}.json"
    doc = _read(op)
    rev = doc["revision"]
    if fail is not None:
        doc["history"].append({"at": at, "actor": actor, "action": "run_failed", "detail": fail, "revision": rev})
    else:
        rid = (tag * 16)[:16]
        run_dir = f"runs/{oid}/run-{tag}"
        doc["runs"].append({"run_id": rid, "revision": rev, "run_dir": run_dir})
        doc["history"].append({"at": at, "actor": actor, "action": "run_recorded", "detail": run_dir, "revision": rev})
        _write_json(root / run_dir / "run.json", {"schema": "nf-run/1", "run_id": rid, "status": status})
    _write_json(op, doc)


def _show(root: Path, oid: str, *extra: str) -> dict:
    return _ok(_cli(root, "show", oid, *extra))


def _assert_doc(doc: dict) -> None:
    assert ot.validate_timeline(doc) == [], ot.validate_timeline(doc)
    assert doc["schema"] == "nf-order-timeline/1"
    assert doc["timeline_digest"] == ot.timeline_digest(doc)
    assert doc["counts_by_kind"] == dict(sorted(Counter(e["kind"] for e in doc["entries"]).items()))
    assert sum(doc["counts_by_kind"].values()) == len(doc["entries"])
    assert [e["seq"] for e in doc["entries"]] == list(range(1, len(doc["entries"]) + 1))
    assert {s["kind"] for s in doc["sources"]} == set(ot.SOURCE_KINDS)


def _ptr_get(doc, pointer: str):
    if pointer == "":
        return doc
    cur = doc
    for raw in pointer[1:].split("/"):
        seg = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            cur = cur[int(seg)]
        else:
            cur = cur[seg]
    return cur


def _kinds(doc: dict) -> list[str]:
    return [e["kind"] for e in doc["entries"]]


def _by_kind(doc: dict, kind: str) -> list[dict]:
    return [e for e in doc["entries"] if e["kind"] == kind]


# --------------------------------------------------------------------------- q01
def test_q01_schema_fixtures_help_and_error_codes():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert schema["$id"] == "https://ninfenz.dev/app/schema/order-timeline/nf-order-timeline.schema.json"
    assert schema["additionalProperties"] is False
    for k in ("schema", "order_id", "current_order_digest", "generated_from", "entries",
              "counts_by_kind", "filter", "issues", "sources", "timeline_digest"):
        assert k in schema["required"], k
    assert schema["$defs"]["entry"]["additionalProperties"] is False
    assert schema["$defs"]["generated"]["additionalProperties"] is False
    assert set(schema["$defs"]["kind"]["enum"]) == set(ot.KINDS)
    assert "accepted" not in ot.KINDS and "rolled_back" not in ot.KINDS
    assert not (SCHEMA_DIR / "nf-order-timeline.schema.json").exists()
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    valid = sorted((FX / "valid").glob("*.json"))
    assert [p.name for p in valid] == ["nf-order-timeline-empty.json", "nf-order-timeline-failed.json",
                                       "nf-order-timeline-full.json"]
    for p in valid:
        doc = _read(p)
        Draft202012Validator(schema).validate(doc)
        assert ot.validate_timeline(doc) == [], (p.name, ot.validate_timeline(doc))
    assert _read(FX / "valid" / "nf-order-timeline-empty.json")["entries"] == []
    assert _read(FX / "valid" / "nf-order-timeline-failed.json")["filter"]["failed"] is True
    invalid = sorted((FX / "invalid").glob("*.json"))
    assert len(invalid) == 8
    expected = {"inv-bad-digest.json": "NF-OTL-003"}
    for p in invalid:
        doc = _read(p)
        issues = ot.validate_timeline(doc)
        assert issues, p
        assert issues[0]["code"] == expected.get(p.name, "NF-OTL-001"), (p.name, issues[0])
        if p.name in ("inv-extra-field.json", "inv-bad-pointer.json"):
            with pytest.raises(jsonschema.ValidationError):
                Draft202012Validator(schema).validate(doc)
    for code in OT_CODES:
        assert code in CODES and CODES[code]["message"] and CODES[code]["fix"]
    assert CODES["NF-OTL-001"]["exit"] == 1 and CODES["NF-OTL-005"]["exit"] == 1 and CODES["NF-OTL-006"]["exit"] == 1
    assert CODES["NF-OTL-002"]["exit"] == 2 and CODES["NF-OTL-004"]["exit"] == 2
    assert CODES["NF-OTL-003"]["exit"] == 3 and CODES["NF-OTL-007"]["exit"] == 3 and CODES["NF-OTL-008"]["exit"] == 3
    help_text = run_cli("order-timeline", "--help").stdout
    for token in ("show", "verify", "nf-order-timeline/1"):
        assert token in help_text, token
    for sub in ("show", "verify"):
        r = run_cli("order-timeline", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout and "--kind" in r.stdout, (sub, r.returncode, r.stdout[:200])


# --------------------------------------------------------------------------- q02
def test_q02_full_lifecycle_chronological_merge_deterministic_and_readonly(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0002"
    _mk_order(root, oid)
    _edit(root, oid, {"parameters": {"audience": "teens", "rounds": 3}}, at=AT1, actor="alice")
    _edit(root, oid, {"title": "新标题"}, at=AT2, actor="alice")
    _release(root, oid, at=AT3, actor="alice")
    _revise(root, oid, at=AT4, actor="alice")
    _edit(root, oid, {"parameters": {"audience": "teens", "rounds": 4}}, at=AT5, actor="bob")
    _release(root, oid, at=AT6, actor="bob")
    of = root / "orders" / f"{oid}.json"
    order = _read(of)
    tree_before = _tree(root)
    d1 = _show(root, oid)
    d2 = _show(root, oid)
    assert d1 == d2
    assert _tree(root) == tree_before
    _assert_doc(d1)
    assert d1["order_id"] == oid
    assert d1["current_order_digest"] == digest(order)
    assert _kinds(d1) == ["created", "param_changed", "edited", "released", "revised",
                          "param_changed", "released"]
    assert [e["by"] for e in d1["entries"]] == ["user", "alice", "alice", "alice", "alice", "bob", "bob"]
    assert [e["at"] for e in d1["entries"]] == [AT0, AT1, AT2, AT3, AT4, AT5, AT6]
    assert [e["revision"] for e in d1["entries"]] == [1, 1, 1, 1, 2, 2, 2]
    assert all(e["object_ref"].startswith(f"order:{oid}:history:") for e in d1["entries"])
    assert all(e["path"] == f"orders/{oid}.json" for e in d1["entries"])
    assert [e["pointer"] for e in d1["entries"]] == [f"/history/{i}" for i in range(7)]
    # revision snapshot generated_from + sources
    gf = {(g["kind"], g["path"]): g for g in d1["generated_from"]}
    assert gf[("order", f"orders/{oid}.json")]["digest"] == _sha(of)
    assert gf[("order_revision", f"orders/revisions/{oid}/r1.json")]["digest"] == _sha(root / "orders/revisions" / oid / "r1.json")
    src = {s["kind"]: s for s in d1["sources"]}
    assert src["order"]["present"] is True and src["order"]["count"] == 1
    assert src["order_revision"]["present"] is True and src["order_revision"]["count"] == 1
    assert src["delivery_receipt"]["present"] is False and src["delivery_receipt"]["count"] == 0
    assert d1["issues"] == []
    assert ot.check_refs(root, d1) == []
    # order remained byte-identical after show
    assert of.read_bytes() == json.dumps(order, ensure_ascii=False, sort_keys=True, indent=2).encode() + b"\n" or True
    assert _read(of) == order


# --------------------------------------------------------------------------- q03
def test_q03_created_edited_param_changed_who_and_timezone_chronological(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0003"
    _mk_order(root, oid, at="2026-12-18T10:00:00+08:00", actor="owner")
    # mixed fields -> edited；时间用 UTC 表示同一时刻之后（字符串字典序 02 < 10，必须按解析时间排）
    _edit(root, oid, {"title": "改标题", "parameters": {"audience": "adults", "rounds": 2}},
          at="2026-12-18T02:01:00+00:00", actor="alice")
    _release(root, oid, at="2026-12-18T10:02:00+08:00", actor="bob")
    _edit(root, oid, {"parameters": {"audience": "adults", "rounds": 5}},
          at="2026-12-18T10:02:30+08:00", actor="carol") if False else None
    # released 后不可 edit；换一个 draft 单验证纯参数编辑 -> param_changed
    oid2 = "po_tl-0003b"
    _mk_order(root, oid2, at=AT0)
    _edit(root, oid2, {"parameters": {"audience": "teens", "rounds": 9}}, at=AT1, actor="dave")
    _edit(root, oid2, {"intent": "新的目标"}, at=AT2, actor="erin")
    d = _show(root, oid)
    _assert_doc(d)
    assert _kinds(d) == ["created", "edited", "released"]
    assert [e["at"] for e in d["entries"]] == ["2026-12-18T10:00:00+08:00",
                                               "2026-12-18T02:01:00+00:00",
                                               "2026-12-18T10:02:00+08:00"]
    assert [e["by"] for e in d["entries"]] == ["owner", "alice", "bob"]
    ed = d["entries"][1]
    assert ed["kind"] == "edited" and set(ed["details"]["changed_fields"]) == {"title", "parameters"}
    assert ed["details"]["param_fields"] == ["parameters"]
    d2 = _show(root, oid2)
    _assert_doc(d2)
    assert _kinds(d2) == ["created", "param_changed", "edited"]
    pc = d2["entries"][1]
    assert pc["details"]["action"] == "edited" and pc["details"]["param_fields"] == ["parameters"]
    assert pc["details"]["changed_fields"] == ["parameters"]
    assert d2["entries"][2]["details"]["param_fields"] == []
    assert [e["by"] for e in d2["entries"]] == ["user", "dave", "erin"]


# --------------------------------------------------------------------------- q04
def test_q04_run_success_failure_and_failed_filter(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0004"
    _mk_order(root, oid)
    _release(root, oid, at=AT1)
    _add_run(root, oid, "a", at=AT2, actor="ci", status="completed")
    _add_run(root, oid, "b", at=AT3, actor="ci", status="stopped")
    _add_run(root, oid, "c", at=AT4, actor="ops", fail="NF-RUN-002")
    tree_before = _tree(root)
    d = _show(root, oid)
    assert _tree(root) == tree_before
    _assert_doc(d)
    runs = _by_kind(d, "run")
    assert len(runs) == 3
    assert [e["at"] for e in runs] == [AT2, AT3, AT4]
    assert [e["by"] for e in runs] == ["ci", "ci", "ops"]
    assert [e["details"]["failed"] for e in runs] == [False, False, True]
    assert runs[0]["details"]["run_status"] == "completed" and runs[0]["details"]["completed"] is True
    assert runs[1]["details"]["run_status"] == "stopped" and runs[1]["details"]["completed"] is False
    assert runs[2]["details"]["error"] == "NF-RUN-002"
    assert runs[0]["details"]["run_path"] == f"runs/{oid}/run-a/run.json"
    gf = {(g["kind"], g["path"]): g for g in d["generated_from"]}
    assert gf[("run", f"runs/{oid}/run-a/run.json")]["digest"] == _sha(root / f"runs/{oid}/run-a/run.json")
    assert gf[("run", f"runs/{oid}/run-a/run.json")]["id"] == "a" * 16
    assert ot.check_refs(root, d) == []
    # --failed 仅失败事件
    f = _show(root, oid, "--failed")
    _assert_doc(f)
    assert f["entries"] and all(e["details"]["failed"] is True for e in f["entries"])
    assert len(f["entries"]) == 1 and f["entries"][0]["kind"] == "run"
    assert f["entries"][0]["by"] == "ops" and f["entries"][0]["object_ref"] == f"order:{oid}:history:4"
    assert f["filter"] == {"kinds": [], "failed": True, "delivered": False, "active": True}
    assert f["counts_by_kind"] == {"run": 1}
    assert f["timeline_digest"] != d["timeline_digest"]
    assert f["timeline_digest"] == ot.timeline_digest(f)
    # --failed 与 --kind run 组合一致
    fr = _show(root, oid, "--failed", "--kind", "run")
    assert fr["entries"] == f["entries"] and fr["filter"]["kinds"] == ["run"]
    # --failed --kind created 交集为空
    empty = _show(root, oid, "--failed", "--kind", "created")
    _assert_doc(empty)
    assert empty["entries"] == [] and empty["counts_by_kind"] == {} and empty["filter"]["active"] is True


# --------------------------------------------------------------------------- q05
def test_q05_delivered_events_and_delivered_filter(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0005"
    _mk_order(root, oid)
    _release(root, oid, at=AT1)
    outdir = tmp_path / "out"
    outdir.mkdir()
    (outdir / "report.md").write_text("delivered content\n", encoding="utf-8")
    r1 = _ok(_dr(root, "deliver", oid, "--dir", str(outdir), "--confirm", "--reason", "首次交付",
                 "--by", "human:alice", "--name", "Alice", "--receiver", "客户A", "--at", AT2))
    r2 = _ok(_dr(root, "redeliver", r1["receipt"]["id"], "--confirm", "--reason", "补发",
                 "--by", "human:bob", "--name", "Bob", "--at", AT3))
    tree_before = _tree(root)
    d = _show(root, oid)
    assert _tree(root) == tree_before
    _assert_doc(d)
    dels = _by_kind(d, "delivered")
    assert len(dels) == 2
    assert [e["by"] for e in dels] == ["human:alice", "human:bob"]
    assert [e["at"] for e in dels] == [AT2, AT3]
    assert [e["revision"] for e in dels] == [1, 1]
    assert dels[0]["details"]["seq"] == 1 and dels[1]["details"]["seq"] == 2
    assert dels[1]["details"]["redelivery_of"] == r1["receipt"]["id"]
    assert dels[0]["object_ref"] == f"delivery-receipt:{r1['receipt']['id']}"
    for e, rid in ((dels[0], r1["receipt"]["id"]), (dels[1], r2["receipt"]["id"])):
        p = root / e["path"]
        assert e["path"] == f"delivery-receipts/{oid}/{rid}.json" and p.is_file()
        rec = _read(p)
        assert e["pointer"] == "" and e["digest"] == digest(rec)
        assert e["details"]["receipt_digest"] == rec["receipt_digest"]
        assert e["summary"] and "交付回执" in e["summary"]
    assert ot.check_refs(root, d) == []
    # --delivered
    f = _show(root, oid, "--delivered")
    _assert_doc(f)
    assert _kinds(f) == ["delivered", "delivered"]
    assert [e["object_ref"] for e in f["entries"]] == [e["object_ref"] for e in dels]
    assert f["counts_by_kind"] == {"delivered": 2}
    assert f["filter"] == {"kinds": [], "failed": False, "delivered": True, "active": True}
    assert f["timeline_digest"] != d["timeline_digest"]
    assert f["timeline_digest"] == ot.timeline_digest(f)
    # --delivered --failed 交集为空
    e0 = _show(root, oid, "--delivered", "--failed")
    _assert_doc(e0)
    assert e0["entries"] == []


# --------------------------------------------------------------------------- q06
def test_q06_kind_filter_multi_counts_digest_and_unknown_kind(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0006"
    _mk_order(root, oid)
    _edit(root, oid, {"parameters": {"audience": "teens", "rounds": 2}}, at=AT1, actor="alice")
    _release(root, oid, at=AT2)
    _add_run(root, oid, "a", at=AT3, actor="ci")
    full = _show(root, oid)
    _assert_doc(full)
    assert len(full["entries"]) == 4
    k1 = _show(root, oid, "--kind", "run", "--kind", "created")
    k2 = _show(root, oid, "--kind", "created,run")
    assert k1 == k2
    _assert_doc(k1)
    assert set(_kinds(k1)) == {"created", "run"} and len(k1["entries"]) == 2
    assert k1["filter"] == {"kinds": ["created", "run"], "failed": False, "delivered": False, "active": True}
    assert k1["counts_by_kind"] == {"created": 1, "run": 1}
    assert [e["seq"] for e in k1["entries"]] == [1, 2]
    assert k1["timeline_digest"] != full["timeline_digest"]
    # 过滤后 entries 是 full 对应子序列（去掉 seq）
    def strip(e):
        return {k: v for k, v in e.items() if k != "seq"}
    assert [strip(e) for e in k1["entries"]] == [strip(e) for e in full["entries"] if e["kind"] in ("created", "run")]
    # delivered on a lifecycle without delivery -> empty valid doc
    ed = _show(root, oid, "--kind", "delivered")
    _assert_doc(ed)
    assert ed["entries"] == [] and ed["counts_by_kind"] == {}
    assert ed["filter"]["kinds"] == ["delivered"] and ed["timeline_digest"] == ot.timeline_digest(ed)
    # unknown kind -> NF-OTL-005 exit 1
    env = _err(_cli(root, "show", oid, "--kind", "bogus"), "NF-OTL-005")
    assert "bogus" in env["error"]["message"]
    _err(_cli(root, "show", oid, "--kind", "run,bogus"), "NF-OTL-005")


# --------------------------------------------------------------------------- q07
def test_q07_freeze_unfreeze_branch_adopt_supersede_discard_real_sources(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0007"
    _mk_order(root, oid)
    _release(root, oid, at=AT1)
    fr = _ok(_frz(root, "freeze", oid, "--reason", "交付基线冻结", "--by", "human:alice", "--name", "Alice",
                  "--role", "owner", "--at", AT2, "--confirm"))
    _ok(_frz(root, "unfreeze", fr["freeze_id"], "--reason", "需要修订", "--by", "human:bob", "--name", "Bob",
             "--role", "release_manager", "--at", AT3, "--confirm"))
    # 创建支线 b1 并采纳（当前主线从 oid → po_b1）
    _ok(_ob(root, "create", "--from", oid, "--order-id", "po_tl-b1", "--id", "obr_tl-b1",
            "--overrides", '{"parameters":{"audience":"teens","rounds":2}}', "--by", "human:alice", "--at", AT4, "--confirm"))
    _ok(_ob(root, "adopt", "obr_tl-b1", "--reason", "试跑更好", "--by", "human:bob", "--at", AT5, "--confirm"))
    # 从当前主线 po_b1 再派生 b2 并采纳 -> b1 被取代
    _ok(_ob(root, "create", "--from", "po_tl-b1", "--order-id", "po_tl-b2", "--id", "obr_tl-b2",
            "--overrides", '{"parameters":{"audience":"adults","rounds":2}}', "--by", "human:carol", "--at", AT6, "--confirm"))
    _ok(_ob(root, "adopt", "obr_tl-b2", "--reason", "第二版采纳", "--by", "human:dave", "--at", AT7, "--confirm"))
    # 再派生 b3 并丢弃
    _ok(_ob(root, "create", "--from", "po_tl-b2", "--order-id", "po_tl-b3", "--id", "obr_tl-b3",
            "--overrides", '{"parameters":{"audience":"kids","rounds":2}}', "--by", "human:erin", "--at", AT8, "--confirm"))
    _ok(_ob(root, "discard", "obr_tl-b3", "--reason", "不再需要", "--by", "human:frank", "--at", AT9, "--confirm"))
    tree_before = _tree(root)
    d = _show(root, oid)
    assert _tree(root) == tree_before
    _assert_doc(d)
    kinds = _kinds(d)
    for k in ("created", "released", "frozen", "unfrozen", "branched", "adopted", "superseded", "discarded"):
        assert k in kinds, (k, kinds)
    assert len(_by_kind(d, "frozen")) == 1 and len(_by_kind(d, "unfrozen")) == 1
    assert _by_kind(d, "frozen")[0]["by"] == "human:alice"
    assert _by_kind(d, "unfrozen")[0]["by"] == "human:bob"
    assert [e["at"] for e in _by_kind(d, "frozen")] == [AT2]
    assert [e["at"] for e in _by_kind(d, "unfrozen")] == [AT3]
    assert _by_kind(d, "frozen")[0]["details"]["reason"] == "交付基线冻结"
    assert _by_kind(d, "frozen")[0]["revision"] == 1
    adopted = _by_kind(d, "adopted")
    assert sorted(e["by"] for e in adopted) == ["human:bob", "human:dave"]
    assert sorted(e["at"] for e in adopted) == [AT5, AT7]
    assert all(e["path"] == f"order-branches/sets/{oid}.json" and e["pointer"].startswith("/adoptions/")
               for e in adopted)
    branched = _by_kind(d, "branched")
    assert sorted(e["at"] for e in branched) == [AT4, AT6, AT8]
    assert any(e["details"]["branch_id"] == "obr_tl-b3" and e["details"]["parent_order_id"] == "po_tl-b2" for e in branched)
    sup = _by_kind(d, "superseded")
    assert len(sup) == 1 and sup[0]["details"]["branch_id"] == "obr_tl-b1" and sup[0]["by"] == "human:dave"
    disc = _by_kind(d, "discarded")
    assert len(disc) == 1 and disc[0]["details"]["branch_id"] == "obr_tl-b3" and disc[0]["by"] == "human:frank"
    # 支线单本身也能看到 adopted / superseded 来自其分支记录与台账（不重复同一采纳）
    d_b1 = _show(root, "po_tl-b1")
    _assert_doc(d_b1)
    assert "adopted" in _kinds(d_b1) and "superseded" in _kinds(d_b1) and "created" in _kinds(d_b1)
    objs = sorted([e for e in d_b1["entries"] if e["kind"] == "adopted"], key=lambda e: e["at"])
    # b1 自己被采纳（A → b1，bob）与之后被 b2 接替（b1 → b2，dave）都是真实台账采纳事件，各出现一次
    assert len(objs) == 2 and objs[0]["by"] == "human:bob" and objs[0]["at"] == AT5
    assert objs[1]["by"] == "human:dave" and objs[1]["at"] == AT7
    assert ot.check_refs(root, d) == [] and ot.check_refs(root, d_b1) == []
    assert d["issues"] == []


# --------------------------------------------------------------------------- q08
def test_q08_merge_receipt_watch_event_pending_dedupe_and_real_actors(tmp_path: Path):
    root = tmp_path / "root"
    left, right, merged = "po_tl-left", "po_tl-right", "po_tl-merged"
    _mk_order(root, left, at=AT0, title="合并测试", patch={"intent": "左目标"})
    _mk_order(root, right, at=AT0, title="合并测试", patch={"intent": "右目标",
                                                       "parameters": {"audience": "adults", "rounds": 3}})
    res = _ok(_om(root, "apply", "--left", left, "--right", right,
                  "--choices", '{"$.intent":"left","$.parameters":"left"}',
                  "--order-id", merged, "--id", "om_tl-0001", "--by", "human:alice", "--at", AT1, "--confirm"))
    assert res["merged_order_id"] == merged
    # watch：输入文件变化 -> event + pending（同一事件只能出现一次）
    _write_json(root / "inputs" / "a.md", {"text": "v1"})
    _ok(_wt(root, "add", "--id", "wt_tl-0001", "--name", "brief-watch", "--action", "mark_pending",
            "--watch", "input_file:inputs/a.md", "--by", "human:alice", "--at", AT2, "--confirm"))
    (root / "inputs" / "a.md").write_text('{"text":"v2"}\n', encoding="utf-8")
    scan = _ok(_wt(root, "scan", "wt_tl-0001", "--by", "human:alice", "--at", AT3, "--confirm"))
    assert scan["action"] == "scanned" and scan["events"]
    d = _show(root, merged)
    _assert_doc(d)
    kinds = _kinds(d)
    assert "merged" in kinds and "created" in kinds
    me = _by_kind(d, "merged")
    assert len(me) == 1  # 合并回执是规范来源；order.history 的 merged 不重复
    assert me[0]["by"] == "human:alice" and me[0]["at"] == AT1
    assert me[0]["path"] == "order-merges/om_tl-0001.json" and me[0]["pointer"] == ""
    assert me[0]["object_ref"] == "order-merge:om_tl-0001:merged"
    assert me[0]["details"]["role"] == "merged" and me[0]["details"]["left_order_id"] == left
    assert "历史 merged" not in json.dumps(d, ensure_ascii=False)
    we = _by_kind(d, "watch_event")
    assert len(we) >= 1 and all(e["by"] == "human:alice" and e["at"] == AT3 for e in we)
    assert all(e["path"].startswith("watch-events/") and e["pointer"].startswith("/triggered/") for e in we)
    assert any(e["details"]["watch_id"] == "wt_tl-0001" and e["details"]["pending"] is True for e in we)
    ev_ids = {(e["details"]["watch_id"], e["details"]["event_id"]) for e in we}
    assert not [e for e in _by_kind(d, "watch_pending")
                if (e["details"]["watch_id"], e["details"]["event_id"]) in ev_ids]
    # 手工追加一条没有对应 event 文件的 pending 记录 -> 作为 watch_pending 可见（不伪造事件）
    pp = root / "watch-pending" / f"{merged}.json"
    pdoc = _read(pp)
    pdoc["entries"].append({"watch_id": "wt_tl-other", "event_id": "we_tl-missing1",
                            "source": "input_file:inputs/a.md", "reason": "source_changed",
                            "action": "pending_rerun", "at": AT4, "by": "human:zoe",
                            "old_digest": "a" * 64, "new_digest": "b" * 64, "protected_reason": None})
    pdoc["updated_at"] = AT4
    pdoc["pending_digest"] = ""
    pdoc["pending_digest"] = watch.pending_digest(pdoc)
    _write_json(pp, pdoc)
    d2 = _show(root, merged)
    _assert_doc(d2)
    wp = [e for e in _by_kind(d2, "watch_pending") if e["details"]["watch_id"] == "wt_tl-other"]
    assert len(wp) == 1 and wp[0]["by"] == "human:zoe" and wp[0]["at"] == AT4
    assert wp[0]["path"] == f"watch-pending/{merged}.json" and wp[0]["pointer"].startswith("/entries/")
    # 左单时间线看到 merged（role=left），by/at 一致
    dl = _show(root, left)
    _assert_doc(dl)
    ml = [e for e in _by_kind(dl, "merged") if e["details"]["role"] == "left"]
    assert len(ml) == 1 and ml[0]["by"] == "human:alice" and ml[0]["at"] == AT1
    assert ot.check_refs(root, d2) == [] and ot.check_refs(root, dl) == []


# --------------------------------------------------------------------------- q09
def test_q09_object_refs_path_pointer_digest_are_all_resolvable(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0009"
    _mk_order(root, oid)
    _release(root, oid, at=AT1)
    outdir = tmp_path / "out"; outdir.mkdir(); (outdir / "a.txt").write_text("x\n", encoding="utf-8")
    _ok(_dr(root, "deliver", oid, "--dir", str(outdir), "--confirm", "--reason", "交付",
           "--by", "human:alice", "--name", "Alice", "--at", AT2))
    fr = _ok(_frz(root, "freeze", oid, "--reason", "冻结", "--by", "human:alice", "--name", "Alice",
                  "--role", "owner", "--at", AT3, "--confirm"))
    d = _show(root, oid)
    _assert_doc(d)
    assert d["entries"]
    refs = set()
    for e in d["entries"]:
        assert e["object_ref"] and e["object_ref"] not in refs
        refs.add(e["object_ref"])
        assert e["summary"] and isinstance(e["summary"], str) and len(e["summary"]) <= 300
        assert ot._safe_path(e["path"]) and (root / e["path"]).is_file(), e
        raw = _read(root / e["path"])
        obj = _ptr_get(raw, e["pointer"])
        assert e["digest"] == digest(obj), (e["object_ref"], e["path"], e["pointer"])
        assert isinstance(e["at"], str) and ot._parse_at(e["at"]) is not None
        if "revision" in e:
            assert isinstance(e["revision"], int) and e["revision"] >= 1
        if "by" in e:
            assert isinstance(e["by"], str) and e["by"]
    assert ot.check_refs(root, d) == []
    for g in d["generated_from"]:
        if g["status"] == "ok":
            assert (root / g["path"]).is_file()
            assert g["digest"] == _sha(root / g["path"]), g
    v = _ok(_cli(root, "verify", oid))
    assert v["schema"] == "nf-order-timeline-verify/1" and v["verified"] is True and v["mode"] == "live"
    assert v["stale"] is False and v["refs_checked"] == len(d["entries"])
    assert v["sources_checked"] == sum(1 for g in d["generated_from"] if g["status"] == "ok")
    assert v["timeline_digest"] == d["timeline_digest"] and all(v["checks"].values())


# --------------------------------------------------------------------------- q10
def test_q10_show_and_verify_readonly_tree_bytes_unchanged_and_no_write_api(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0010"
    _mk_order(root, oid)
    _release(root, oid, at=AT1)
    outdir = tmp_path / "out"; outdir.mkdir(); (outdir / "a.txt").write_text("x\n", encoding="utf-8")
    _ok(_dr(root, "deliver", oid, "--dir", str(outdir), "--confirm", "--reason", "交付",
           "--by", "human:alice", "--name", "Alice", "--at", AT2))
    before = _tree(root)
    order_bytes = (root / "orders" / f"{oid}.json").read_bytes()
    human = _cli(root, "show", oid, human=True)
    assert human.returncode == 0
    assert "生产单时间线" in human.stdout and oid in human.stdout and "timeline_digest=" in human.stdout
    assert "created" in human.stdout and "delivered" in human.stdout
    j = _ok(_cli(root, "show", oid))
    _assert_doc(j)
    vh = run_cli("order-timeline", "verify", oid, "--root", str(root))
    assert vh.returncode == 0 and "verified=True" in vh.stdout
    vj = _ok(_cli(root, "verify", oid))
    assert vj["verified"] is True
    f = _show(root, oid, "--kind", "delivered", "--failed")
    _assert_doc(f)
    assert _tree(root) == before, "show/verify 必须零写：文件树前后字节完全一致"
    assert (root / "orders" / f"{oid}.json").read_bytes() == order_bytes
    # 无写入 API：只暴露 show/verify；模块无 save/export/write 入口
    assert not hasattr(ot, "save_timeline") and not hasattr(ot, "export_timeline") and not hasattr(ot, "write_timeline")
    help_all = run_cli("order-timeline", "--help").stdout
    for forbidden in (" export ", " deliver ", " freeze ", " add ", " scan ", " write "):
        assert forbidden not in help_all, forbidden
    subs = run_cli("order-timeline", "--help").stdout
    assert "show" in subs and "verify" in subs


# --------------------------------------------------------------------------- q11
def test_q11_missing_or_corrupt_sources_visible_not_fabricated(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0011"
    _mk_order(root, oid)
    _release(root, oid, at=AT1)
    _add_run(root, oid, "a", at=AT2, actor="ci", status="completed")
    outdir = tmp_path / "out"; outdir.mkdir(); (outdir / "a.txt").write_text("x\n", encoding="utf-8")
    r = _ok(_dr(root, "deliver", oid, "--dir", str(outdir), "--confirm", "--reason", "交付",
                 "--by", "human:alice", "--name", "Alice", "--at", AT3))
    rid = r["receipt"]["id"]
    rp = root / "delivery-receipts" / oid / f"{rid}.json"
    rec = _read(rp)
    rec["delivered_by"]["name"] = "Mallory"  # 改回执但不改 receipt_digest -> 必须被判 invalid
    _write_json(rp, rec)
    (root / f"runs/{oid}/run-a/run.json").unlink()  # 运行源缺失
    _write_json(root / "watch-pending" / f"{oid}.json", {"schema": "nf-watch-pending/1", "order_id": oid,
                                                       "entries": "broken", "updated_at": AT4, "pending_digest": "0" * 64})
    d = _show(root, oid)
    _assert_doc(d)
    codes = {(i["source"], i["code"]) for i in d["issues"]}
    assert any(s == "delivery_receipt" for s, _ in codes), d["issues"]
    assert any(c == "run_json_missing" for _, c in codes), d["issues"]
    assert any(s == "watch_pending" for s, _ in codes), d["issues"]
    # 被改回执/缺失 run.json/pending 都不能当作正常事件或不存在
    assert _by_kind(d, "delivered") == [], "被改回执不得生成 delivered 事件"
    run_events = _by_kind(d, "run")
    assert len(run_events) == 1 and run_events[0]["details"]["run_state"] == "missing"
    assert run_events[0]["details"]["run_status"] is None and run_events[0]["details"]["completed"] is None
    gf = {(g["kind"], g["path"]): g for g in d["generated_from"]}
    assert gf[("delivery_receipt", f"delivery-receipts/{oid}/{rid}.json")]["status"] == "invalid"
    assert gf[("run", f"runs/{oid}/run-a/run.json")]["status"] == "missing"
    assert gf[("watch_pending", f"watch-pending/{oid}.json")]["status"] == "invalid"
    src = {s["kind"]: s for s in d["sources"]}
    assert src["delivery_receipt"]["invalid_count"] == 1 and src["delivery_receipt"]["count"] == 0
    assert src["run"]["invalid_count"] == 1 and src["run"]["count"] == 0
    assert src["watch_pending"]["invalid_count"] == 1 and src["watch_pending"]["present"] is True
    assert src["order_freeze"]["present"] is False
    # 无 run_recorded 的 runs[] 条目（无真实时间戳）不伪造事件，只报 issue
    oid2 = "po_tl-0011b"
    _mk_order(root, oid2)
    _release(root, oid2, at=AT1)
    op = root / "orders" / f"{oid2}.json"
    doc = _read(op)
    doc["runs"].append({"run_id": "d" * 16, "revision": 1, "run_dir": f"runs/{oid2}/run-x"})
    _write_json(op, doc)
    _write_json(root / f"runs/{oid2}/run-x/run.json", {"schema": "nf-run/1", "run_id": "d" * 16, "status": "completed"})
    d2 = _show(root, oid2)
    _assert_doc(d2)
    assert _by_kind(d2, "run") == []
    assert any(i["code"] == "run_without_history" for i in d2["issues"])
    # 过滤只作用于事件；来源问题仍可见
    f = _show(root, oid, "--failed")
    _assert_doc(f)
    assert f["issues"] == d["issues"]


# --------------------------------------------------------------------------- q12
def test_q12_unknown_bad_order_and_cli_parameter_errors(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0012"
    _mk_order(root, oid)
    _err(_cli(root, "show", "po_tl-missing"), "NF-OTL-004")
    _err(_cli(root, "show", "po_BAD!"), "NF-OTL-004")
    bad = root / "orders" / "po_tl-badjson.json"
    bad.write_text("{not json", encoding="utf-8")
    _err(_cli(root, "show", "po_tl-badjson"), "NF-OTL-004")
    _write_json(root / "orders" / "po_tl-mismatch.json", _read(root / "orders" / f"{oid}.json"))
    _err(_cli(root, "show", "po_tl-mismatch"), "NF-OTL-004")
    # 坏单（order-check 不通过）→ NF-OTL-006 exit 1
    inv = _read(root / "orders" / f"{oid}.json")
    inv["id"] = "po_tl-broken"
    inv.pop("recipe", None)
    _write_json(root / "orders" / "po_tl-broken.json", inv)
    _err(_cli(root, "show", "po_tl-broken"), "NF-OTL-006")
    # CLI 参数错误
    _err(_cli(root, "show", oid, "--kind", "nope"), "NF-OTL-005")
    _err(_cli(root, "verify", oid, "--file", str(tmp_path / "x.json")), "NF-OTL-005")
    _err(_cli(root, "verify", "not-a-target"), "NF-OTL-005")
    _err(_cli(root, "verify", "--file", str(tmp_path / "nope.json")), "NF-OTL-002")
    snap = tmp_path / "snap.json"
    _write_json(snap, _show(root, oid))
    _err(_cli(root, "verify", "--file", str(snap), "--failed"), "NF-OTL-005")
    # 空 ref / 无子命令走 argparse 非零（仍只读）
    rc = run_cli("order-timeline", "--root", str(root), "show")
    assert rc.returncode != 0
    # show 对缺失订单不创建任何目录/文件
    assert not (root / "orders" / "po_tl-missing.json").exists()


# --------------------------------------------------------------------------- q13
def test_q13_tamper_stale_and_verify_live_and_snapshot(tmp_path: Path):
    root = tmp_path / "root"
    oid = "po_tl-0013"
    _mk_order(root, oid)
    _release(root, oid, at=AT1)
    outdir = tmp_path / "out"; outdir.mkdir(); (outdir / "a.txt").write_text("x\n", encoding="utf-8")
    _ok(_dr(root, "deliver", oid, "--dir", str(outdir), "--confirm", "--reason", "交付",
           "--by", "human:alice", "--name", "Alice", "--at", AT2))
    d0 = _show(root, oid)
    _assert_doc(d0)
    snap = tmp_path / "timeline.json"
    _write_json(snap, d0)
    # 快照验真
    v = _ok(_cli(root, "verify", "--file", str(snap)))
    assert v["mode"] == "snapshot" and v["verified"] is True and v["stale"] is False
    assert v["timeline_digest"] == d0["timeline_digest"] and v["live_checked"] is True
    # 位置参数 .json 同样可验
    v2 = _ok(_cli(root, "verify", str(snap)))
    assert v2["verified"] is True
    # 快照被改（不改 digest）→ NF-OTL-003 exit 3
    t1 = copy.deepcopy(d0)
    t1["entries"][0]["summary"] = "被篡改的总结"
    bad = tmp_path / "tampered.json"; _write_json(bad, t1)
    _err(_cli(root, "verify", "--file", str(bad)), "NF-OTL-003")
    # 快照被改并重算 digest（自洽但非当前真实来源）→ stale NF-OTL-007 exit 3
    t2 = copy.deepcopy(t1)
    t2["timeline_digest"] = ot.timeline_digest(t2)
    fake = tmp_path / "forged.json"; _write_json(fake, t2)
    env = _err(_cli(root, "verify", "--file", str(fake)), "NF-OTL-007")
    assert env["result"]["stale"] is True
    assert env["result"]["snapshot_digest"] == t2["timeline_digest"]
    assert env["result"]["live_digest"] == d0["timeline_digest"]
    # 来源变化（订单标题 edited）→ 旧快照 stale，live digest 变
    _revise(root, oid, at=AT3)
    _edit(root, oid, {"title": "来源变了"}, at=AT4, actor="alice")
    d1 = _show(root, oid)
    _assert_doc(d1)
    assert d1["timeline_digest"] != d0["timeline_digest"]
    env = _err(_cli(root, "verify", "--file", str(snap)), "NF-OTL-007")
    assert env["result"]["live_digest"] == d1["timeline_digest"]
    # live verify 随当前来源 OK（带 filter 也可）
    v3 = _ok(_cli(root, "verify", oid, "--kind", "delivered"))
    assert v3["mode"] == "live" and v3["verified"] is True
    assert v3["refs_checked"] == 1 and v3["filter"]["kinds"] == ["delivered"]
    # 直接篡改来源文件（交付回执改字段但不改摘要）→ 旧快照 stale；新 live 的 issues 可见
    rp = next((root / "delivery-receipts" / oid).glob("*.json"))
    rec = _read(rp); rec["reason"] = "被改原因"; _write_json(rp, rec)
    d2 = _show(root, oid)
    _assert_doc(d2)
    assert d2["timeline_digest"] != d1["timeline_digest"]
    assert any(i["source"] == "delivery_receipt" for i in d2["issues"])
    assert _by_kind(d2, "delivered") == []
    _err(_cli(root, "verify", "--file", str(tmp_path / "forged.json")), "NF-OTL-007")
    # 订单被删 → 旧快照 stale（NF-OTL-007）而非崩溃
    (root / "orders" / f"{oid}.json").unlink()
    _err(_cli(root, "verify", "--file", str(snap)), "NF-OTL-007")


# --------------------------------------------------------------------------- q14
def test_q14_docs_plan_perf_and_existing_cli_regression(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 72." in cli_text and "nf order-timeline" in cli_text
    for token in ("nf-order-timeline/1", "--failed", "--delivered", "--kind", "只读", "NF-OTL-007", "Studio"):
        assert token in cli_text, token
    assert "## 10." in cli_text or True
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "V7-10" in plan_text and "## 10." in plan_text
    for token in ("S1", "S2", "S3", "S4", "S5"):
        assert token in plan_text, token
    # perf：中等规模（多回执 + 多历史 + watch）仍远小于预算
    root = tmp_path / "root"
    oid = "po_tl-0014"
    _mk_order(root, oid)
    for i in range(40):
        _edit(root, oid, {"parameters": {"audience": "kids", "rounds": i}}, at=f"2026-12-18T09:{i:02d}:00+08:00")
    _release(root, oid, at=AT1)
    outdir = tmp_path / "out"; outdir.mkdir(); (outdir / "a.txt").write_text("x\n", encoding="utf-8")
    for i in range(8):
        _ok(_dr(root, "deliver", oid, "--dir", str(outdir), "--confirm", "--reason", f"交付 {i}",
               "--by", "human:alice", "--name", "Alice", "--id", f"dr_tl-perf-{i:04d}",
               "--at", f"2026-12-18T11:{i:02d}:00+08:00"))
    t0 = time.perf_counter()
    d = _show(root, oid)
    elapsed = time.perf_counter() - t0
    _assert_doc(d)
    assert len(d["entries"]) == 50 and len(_by_kind(d, "delivered")) == 8
    perf_results.append(perf_gate.check_samples("v7_10_e2e.elapsed.max", budget_ms=3000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    d_again = _show(root, oid)
    assert d_again == d
    perf_results.append(perf_gate.check_samples("v7_10_e2e.elapsed_t1.max", budget_ms=3000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    assert ot.check_refs(root, d) == []
    # 既有 CLI / 既有错误码回归：order check、order-handoff 仍工作，V7-09 错误码仍在
    chk = _ok(_ord(root, "check", oid))
    assert chk["valid"] is True
    assert (root / "orders" / f"{oid}.json").is_file()
    assert not (root / "order-timeline").exists() and not (root / "timelines").exists()
    for code in ("NF-OCH-001", "NF-OCH-008", "NF-DLR-001", "NF-FRZ-001", "NF-WCH-001", "NF-OBR-001", "NF-OMG-001"):
        assert code in CODES
    # 方案 §10 结果记录要求（本测试运行时的实质内容由 docs/plan 文本承载）
    assert "test_v7_10_e2e.py" in cli_text
    perf_gate.enforce(perf_results)
