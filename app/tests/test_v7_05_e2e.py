"""V7-05 触发式重跑（watch）e2e（14 道）。

覆盖 task-72 / 方案 S1–S5：
1 schema 闭合 / fixtures / help / 错误码；2 add 捕获真实 baseline + list/show + 写门零写；
3 scan 无变化无事件 + baseline 稳定 + 缺 confirm 零写；4 input_file 变化只触发引用该文件的订单；
5 template 升版只触发引用该模板的订单（tags/history）；6 dataset slot 换数据只触发引用旧 dataset 的订单；
7 多 source 多变化一源一事件 + 事件过滤；8 mark_pending 只写事件 + pending 标记、订单字节不变；
9 已交付/closed 单 auto_rerun 不覆盖、只 pending + protected_reason；10 auto_rerun 给 draft 派生全新 draft 子单、父单不变；
11 pause 零写门/暂停扫描 skipped baseline 不变/resume 后恢复触发；12 watch/event/pending 篡改 fail-closed 与恢复；
13 CLI 人读/@file/stdin + 错误码 + order 生命周期独立 release；14 性能 + docs §67/plan §10 + 既有 CLI 回归。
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
from nf_app import watch as wt  # noqa: E402
from nf_app import production_template as pt  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-05_WATCH_TRIGGERED_RERUN_TOP_BENCHMARK.md"
WSCHEMA = SCHEMA_DIR / "watch" / "nf-watch.schema.json"
ESCHEMA = SCHEMA_DIR / "watch" / "nf-watch-event.schema.json"
PSCHEMA = SCHEMA_DIR / "watch" / "nf-watch-pending.schema.json"
FX = REPO / "app" / "fixtures" / "watch"

AT = "2026-12-18T20:40:00+08:00"
AT2 = "2026-12-18T20:45:00+08:00"
AT3 = "2026-12-18T20:50:00+08:00"
AT4 = "2026-12-18T20:55:00+08:00"
AT5 = "2026-12-19T09:00:00+08:00"
AT6 = "2026-12-19T09:05:00+08:00"
AT7 = "2026-12-19T09:10:00+08:00"

CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("watch", "--root", str(root)) if human else ("--json", "watch", "--root", str(root))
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


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _base_inputs(file_uri: str | None = "inputs/brief.md", dataset_id: str | None = None, inputs=None) -> list:
    if inputs is not None:
        return copy.deepcopy(inputs)
    if dataset_id is not None:
        return [{"slot": "data", "uri": f"nf://dataset/{dataset_id}", "digest": "a" * 64, "kind": "dataset"}]
    if file_uri is not None:
        return [{"slot": "brief", "uri": file_uri, "digest": "a" * 64, "kind": "file"}]
    return [{"slot": "notes", "uri": None, "digest": "b" * 64, "kind": "text"}]


def _make_order(root: Path, tmp_path: Path, oid: str, *, file_uri: str | None = "inputs/brief.md",
                dataset_id: str | None = None, inputs=None, tags: list | None = None,
                parameters: dict | None = None, release: bool = False, close: bool = False,
                title: str = "测试单", at: str = AT) -> Path:
    patch = {
        "intent": "第一季 目标",
        "inputs": _base_inputs(file_uri, dataset_id, inputs),
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": copy.deepcopy(parameters or {"audience": "kids", "tone": "warm", "rounds": 2}),
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": list(tags or ["season-1", "story"]),
    }
    pp = _write_json(tmp_path / f"{oid}-patch.json", patch)
    env = run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", oid,
                  "--title", title, "--from", str(pp), "--at", at)
    assert env.envelope()["ok"] is True, env.stderr
    if release or close:
        rel = run_cli("--json", "order", "--root", str(root), "release", oid, "--at", at)
        assert rel.envelope()["ok"] is True, rel.stderr
    if close:
        cl = run_cli("--json", "order", "--root", str(root), "close", oid, "--reason", "已交付归档测试", "--at", at)
        assert cl.envelope()["ok"] is True, cl.stderr
    return root / "orders" / f"{oid}.json"


def _writer_order(root: Path, oid: str, *, inputs=None, tags: list | None = None,
                  parameters: dict | None = None, state: str = "draft", release_digest=None,
                  intent: str = "第一季 目标", history_extra: list | None = None) -> Path:
    doc = {
        "schema": "nf-production-order/1", "id": oid, "revision": 1, "title": "直写单", "state": state,
        "intent": intent, "inputs": _base_inputs(inputs=inputs),
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": copy.deepcopy(parameters or {"audience": "kids", "tone": "warm", "rounds": 2}),
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": list(tags if tags is not None else ["season-1"]), "runs": [],
        "release_digest": release_digest, "created_at": AT, "updated_at": AT,
        "history": [{"at": AT, "actor": "user", "action": "created", "revision": 1, "detail": "created"}] + list(history_extra or []),
    }
    return _write_json(root / "orders" / f"{oid}.json", doc)


def _add(root: Path, wid: str = "wt_brief-0001", name: str = "brief-watch", action: str = "mark_pending",
         watches: tuple | list = ("input_file:inputs/brief.md",), *, by: str = "human:alice", at: str = AT,
         confirm: bool = True):
    args = ["add", "--id", wid, "--name", name, "--action", action, "--by", by, "--at", at]
    for w in watches:
        if isinstance(w, str):
            args += ["--watch", w]
        else:
            args += ["--watches", json.dumps(list(watches), ensure_ascii=False)]
            break
    if confirm:
        args.append("--confirm")
    return _cli(root, *args)


def _scan(root: Path, wid: str, *, at: str = AT2, by: str = "human:alice", confirm: bool = True):
    args = ["scan", wid, "--by", by, "--at", at]
    if confirm:
        args.append("--confirm")
    return _cli(root, *args)


def _make_template(root: Path) -> tuple[str, str]:
    doc = json.loads((REPO / "app" / "fixtures" / "production-template" / "valid" / "nf-production-template.json").read_text(encoding="utf-8"))
    _write_json(root / "production-templates" / doc["id"] / "v1.json", doc)
    return doc["id"], doc["template_digest"]


def _make_dataset(root: Path, ds_id: str, dg_char: str) -> None:
    _write_json(root / "datasets" / f"{ds_id}.json", {"schema": "nf-dataset/1", "id": ds_id, "dataset_digest": dg_char * 64, "rows": []})


def _set_slot(root: Path, slot: str, ds_id: str | None, dg_char: str | None) -> None:
    _write_json(root / "dataset-slots" / f"{slot}.json", {"schema": "nf-dataset-slot/1", "id": slot, "dataset_id": ds_id,
                                                           "dataset_digest": (dg_char * 64) if dg_char else None})


# 1. schema / fixtures / help / error codes
def test_q01_schema_closed_fixtures_help_and_error_codes():
    wschema = json.loads(WSCHEMA.read_text(encoding="utf-8"))
    eschema = json.loads(ESCHEMA.read_text(encoding="utf-8"))
    pschema = json.loads(PSCHEMA.read_text(encoding="utf-8"))
    for s in (wschema, eschema, pschema):
        assert s["$schema"].endswith("2020-12/schema") and s["additionalProperties"] is False
    assert wschema["properties"]["schema"] == {"const": "nf-watch/1"}
    assert eschema["properties"]["schema"] == {"const": "nf-watch-event/1"}
    assert pschema["properties"]["schema"] == {"const": "nf-watch-pending/1"}
    for key in ("id", "name", "action", "watches", "baseline", "paused", "paused_at", "paused_by", "pause_reason",
                "activity", "created_at", "updated_at", "created_by", "last_scanned_at", "scan_count", "last_event_ids", "watch_digest"):
        assert key in wschema["required"], key
    assert wschema["properties"]["action"]["enum"] == ["mark_pending", "auto_rerun"]
    assert wschema["$defs"]["watchSpec"]["properties"]["kind"]["enum"] == ["input_file", "template", "dataset", "order_param"]
    assert wschema["$defs"]["baselineEntry"]["additionalProperties"] is False
    for key in ("source", "kind", "digest", "state"):
        assert key in wschema["$defs"]["baselineEntry"]["required"], key
    for key in ("id", "type", "watch_id", "source", "source_kind", "old_digest", "new_digest", "triggered", "at", "event_digest"):
        assert key in eschema["required"], key
    assert eschema["properties"]["type"] == {"const": "nf.watch.triggered/v1"}
    for key in ("order_id", "reason", "action", "new_order_id", "state", "pending", "protected_reason", "evidence"):
        assert key in eschema["$defs"]["triggered"]["required"], key
    assert eschema["$defs"]["triggered"]["properties"]["action"]["enum"] == ["pending_rerun", "new_draft"]
    assert wschema["$defs"]["digest"]["pattern"] == "^[0-9a-f]{64}$"
    assert eschema["$defs"]["digest"]["pattern"] == "^[0-9a-f]{64}$"

    w = _read(FX / "valid" / "nf-watch.json")
    e = _read(FX / "valid" / "nf-watch-event.json")
    p = _read(FX / "valid" / "nf-watch-pending.json")
    assert list(jsonschema.Draft202012Validator(wschema).iter_errors(w)) == []
    assert list(jsonschema.Draft202012Validator(eschema).iter_errors(e)) == []
    assert list(jsonschema.Draft202012Validator(pschema).iter_errors(p)) == []
    assert wt.validate_watch(w) == [] and wt.validate_event(e) == [] and wt.validate_pending(p) == []
    assert w["watch_digest"] == wt.watch_digest(w) == digest({k: v for k, v in w.items() if k != "watch_digest"})
    assert e["event_digest"] == wt.event_digest(e) == digest({k: v for k, v in e.items() if k != "event_digest"})
    assert p["pending_digest"] == wt.pending_digest(p)
    assert e["triggered"][0]["new_order_id"] is None and e["triggered"][0]["pending"] is True
    assert len(w["watches"]) == 2 and len(w["baseline"]) == 2

    invalids = sorted((FX / "invalid").glob("*.json"))
    assert len(invalids) >= 15
    by_name = {p.name: _read(p) for p in invalids}
    for name, doc in by_name.items():
        if name.startswith("watch-"):
            assert wt.validate_watch(doc), name
        elif name.startswith("pending-"):
            assert wt.validate_pending(doc), name
        else:
            assert wt.validate_event(doc), name
        for issue in (wt.validate_watch(doc) if name.startswith("watch-") else wt.validate_pending(doc) if name.startswith("pending-") else wt.validate_event(doc)):
            assert issue["code"] in wt.VALID_CODES and issue.get("message") and issue.get("fix"), (name, issue)
    assert list(jsonschema.Draft202012Validator(eschema).iter_errors(by_name["inv-extra-field.json"]))
    assert list(jsonschema.Draft202012Validator(wschema).iter_errors(by_name["watch-inv-extra-field.json"]))
    assert list(jsonschema.Draft202012Validator(pschema).iter_errors(by_name["pending-inv-extra-field.json"]))
    assert [i["code"] for i in wt.validate_event(by_name["inv-bad-event-digest.json"])] == ["NF-WCH-003"]
    assert any(i["code"] == "NF-WCH-001" for i in wt.validate_event(by_name["inv-trigger-action-mismatch.json"]))
    assert any(i["code"] == "NF-WCH-001" for i in wt.validate_event(by_name["inv-new-draft-on-released.json"]))
    assert [i["code"] for i in wt.validate_watch(by_name["watch-inv-bad-digest.json"])] == ["NF-WCH-003"]
    assert any(i["code"] == "NF-WCH-001" for i in wt.validate_watch(by_name["watch-inv-baseline-missing.json"]))
    assert any(i["code"] == "NF-WCH-001" for i in wt.validate_watch(by_name["watch-inv-paused-no-fields.json"]))
    assert any(i["code"] == "NF-WCH-010" for i in wt.validate_pending(by_name["pending-inv-bad-digest.json"]))
    # 手改名字并重算 watch_digest 也不能绕过语义不变量
    x = copy.deepcopy(w)
    x["paused"] = True
    x["watch_digest"] = wt.watch_digest(x)
    assert any(i["code"] == "NF-WCH-001" for i in wt.validate_watch(x))

    for i in range(1, 11):
        code = f"NF-WCH-{i:03d}"
        assert code in CODES and CODES[code]["exit"] in (1, 2, 3, 4), code
        assert CODES[code].get("message") and CODES[code].get("fix")
    proc = run_cli("--json", "watch", "--help")
    assert proc.returncode == 0
    for verb in ("add", "list", "show", "pause", "resume", "scan", "events", "event-show", "pending"):
        assert verb in proc.stdout, verb
    assert not (SCHEMA_DIR / "nf-watch.schema.json").exists()
    assert not (SCHEMA_DIR / "nf-watch-event.schema.json").exists()
    assert not (SCHEMA_DIR / "nf-watch-pending.schema.json").exists()


# 2. add: real baseline + list/show + gates
def test_q02_add_captures_baseline_list_show_and_zero_write_gates(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    brief_sha = _sha((root / "inputs" / "brief.md").read_bytes())
    order_p = _make_order(root, tmp_path, "po_rel-0001")
    order_bytes = order_p.read_bytes()
    snap = _tree(root)
    # missing --confirm -> 006 exit 3 zero write
    _err(_add(root, wid="wt_gate-0001", confirm=False), "NF-WCH-006")
    assert _tree(root) == snap and not (root / "watches").exists()
    # missing source -> 005 zero write
    _err(_cli(root, "add", "--id", "wt_gate-0002", "--name", "bad", "--watch", "input_file:inputs/nope.md", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-005")
    assert _tree(root) == snap and not (root / "watches").exists()
    # missing template source -> 005 zero write
    _err(_cli(root, "add", "--id", "wt_gate-0003", "--name", "bad", "--watch", "template:pt_missing-0001", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-005")
    assert _tree(root) == snap
    # invalid specs -> 007/009 zero write
    _err(_cli(root, "add", "--id", "wt_gate-0004", "--name", "bad", "--watch", "bogus:x", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-009")
    _err(_cli(root, "add", "--id", "wt_gate-0005", "--name", "bad", "--watch", "template:not-a-template", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-009")
    _err(_cli(root, "add", "--id", "wt_gate-0006", "--name", "bad", "--watch", "order_param:nope", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-009")
    _err(_cli(root, "add", "--id", "wt_gate-0007", "--name", "bad", "--watch", "input_file:../outside.md", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-009")
    _err(_cli(root, "add", "--id", "wt_gate-0008", "--name", "bad", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-007")
    _err(_cli(root, "add", "--id", "wt_gate-0009", "--name", "   ", "--watch", "input_file:inputs/brief.md", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-007")
    _err(_cli(root, "add", "--id", "bad-id", "--name", "x", "--watch", "input_file:inputs/brief.md", "--by", "a", "--at", AT, "--confirm"), "NF-WCH-007")
    assert _tree(root) == snap and not (root / "watches").exists()
    # add default action mark_pending (--action omitted)
    res = _ok(_cli(root, "add", "--id", "wt_brief-0001", "--name", "brief-watch", "--watch", "input_file:inputs/brief.md",
                   "--by", "human:alice", "--at", AT, "--confirm"))
    assert res["schema"] == "nf-watch-create/1" and res["action"] == "created" and res["watch_id"] == "wt_brief-0001"
    w = res["watch"]
    assert w["schema"] == "nf-watch/1" and w["name"] == "brief-watch" and w["action"] == "mark_pending"
    assert w["watches"] == [{"kind": "input_file", "path": "inputs/brief.md", "ref": None}]
    assert w["baseline"]["input_file:inputs/brief.md"]["digest"] == brief_sha
    assert w["baseline"]["input_file:inputs/brief.md"]["state"] == "present"
    assert w["paused"] is False and w["paused_at"] is None and w["pause_reason"] is None and w["activity"] == []
    assert w["scan_count"] == 0 and w["last_scanned_at"] is None and w["last_event_ids"] == []
    assert w["created_at"] == AT and w["updated_at"] == AT and w["created_by"] == "human:alice"
    assert w["watch_digest"] == wt.watch_digest(w) == res["watch_digest"] == res["recomputed_digest"]
    wp = root / "watches" / "wt_brief-0001.json"
    assert _read(wp) == w and res["path"] == str(wp)
    assert order_p.read_bytes() == order_bytes
    # duplicate id -> 004 zero write
    before = _tree(root)
    _err(_add(root, wid="wt_brief-0001"), "NF-WCH-004")
    assert _tree(root) == before
    # list
    listed = _ok(_cli(root, "list"))
    assert listed["schema"] == "nf-watch-list/1" and listed["total"] == 1 and listed["invalid_count"] == 0
    row = listed["watches"][0]
    assert row["id"] == "wt_brief-0001" and row["name"] == "brief-watch" and row["paused"] is False
    assert row["watch_count"] == 1 and row["sources"] == ["input_file:inputs/brief.md"] and row["scan_count"] == 0
    assert listed["list_digest"] == digest({"watches": listed["watches"], "invalid": []})
    # show
    shown = _ok(_cli(root, "show", "wt_brief-0001"))
    assert shown["schema"] == "nf-watch-show/1" and shown["verified"] is True and shown["watch"] == w
    assert shown["sources"] == [{"source": "input_file:inputs/brief.md", "kind": "input_file", "path": "inputs/brief.md", "ref": None,
                                 "baseline_state": "present", "baseline_digest": brief_sha, "dataset_id": None}]
    assert shown["event_count"] == 0 and shown["pending_count"] == 0
    assert shown["watch_digest"] == w["watch_digest"] and shown["recomputed_digest"] == w["watch_digest"]
    assert not list(root.rglob("*.lock"))


# 3. scan no change -> no events, baseline stable, gates
def test_q03_scan_no_change_no_events_baseline_stable(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    order_p = _make_order(root, tmp_path, "po_rel-0001")
    _ok(_add(root))
    wp = root / "watches" / "wt_brief-0001.json"
    w0 = _read(wp)
    order_bytes = order_p.read_bytes()
    r = _ok(_scan(root, "wt_brief-0001", at=AT2))
    assert r["schema"] == "nf-watch-scan/1" and r["action"] == "scanned" and r["paused"] is False and r["skipped"] is False
    assert r["changed"] == [] and r["events"] == [] and r["pending_orders"] == [] and r["derived_orders"] == []
    assert r["unchanged"] == [{"source": "input_file:inputs/brief.md", "kind": "input_file",
                               "digest": w0["baseline"]["input_file:inputs/brief.md"]["digest"], "state": "present"}]
    assert r["baseline_updated"] is True and r["scan_count"] == 1 and r["last_event_ids"] == []
    w1 = _read(wp)
    assert w1["baseline"] == w0["baseline"] and w1["scan_count"] == 1 and w1["last_scanned_at"] == AT2
    assert w1["last_event_ids"] == [] and w1["watch_digest"] == wt.watch_digest(w1)
    assert not (root / "watch-events").exists() or not list((root / "watch-events").glob("*.json"))
    assert not (root / "watch-pending").exists()
    assert order_p.read_bytes() == order_bytes
    # second scan no change still events=[]
    r2 = _ok(_scan(root, "wt_brief-0001", at=AT3))
    assert r2["events"] == [] and r2["changed"] == [] and r2["scan_count"] == 2
    assert _read(wp)["baseline"] == w0["baseline"]
    assert _ok(_cli(root, "events"))["total"] == 0
    # missing confirm -> 006 zero write
    snap = _tree(root)
    _err(_scan(root, "wt_brief-0001", at=AT4, confirm=False), "NF-WCH-006")
    assert _tree(root) == snap
    # unknown / bad id
    _err(_scan(root, "wt_missing-0001"), "NF-WCH-002")
    _err(_scan(root, "not-an-id"), "NF-WCH-007")
    assert not list(root.rglob("*.lock"))


# 4. input_file change triggers only orders referencing that file
def test_q04_input_change_triggers_only_related_orders(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    (root / "inputs" / "other.md").write_text("other v1\n", encoding="utf-8")
    rel_p = _make_order(root, tmp_path, "po_rel-0001")
    rel2_p = _make_order(root, tmp_path, "po_rel2-0002", file_uri="./inputs/brief.md")
    unrel_p = _make_order(root, tmp_path, "po_unrel-0003", file_uri="inputs/other.md")
    text_p = _make_order(root, tmp_path, "po_text-0004", file_uri=None)
    order_bytes = {p.name: p.read_bytes() for p in (rel_p, rel2_p, unrel_p, text_p)}
    _ok(_add(root))
    r0 = _ok(_scan(root, "wt_brief-0001", at=AT2))
    assert r0["events"] == []
    old_digest = _read(root / "watches" / "wt_brief-0001.json")["baseline"]["input_file:inputs/brief.md"]["digest"]
    (root / "inputs" / "brief.md").write_text("brief v2 changed\n", encoding="utf-8")
    new_digest = _sha((root / "inputs" / "brief.md").read_bytes())
    assert new_digest != old_digest
    r1 = _ok(_scan(root, "wt_brief-0001", at=AT3))
    assert len(r1["changed"]) == 1 and len(r1["events"]) == 1
    c = r1["changed"][0]
    assert c["source"] == "input_file:inputs/brief.md" and c["old_digest"] == old_digest and c["new_digest"] == new_digest
    assert c["triggered_count"] == 2
    ev = r1["events"][0]
    assert ev["schema"] == "nf-watch-event/1" and ev["type"] == "nf.watch.triggered/v1"
    assert ev["watch_id"] == "wt_brief-0001" and ev["watch_name"] == "brief-watch" and ev["watch_action"] == "mark_pending"
    assert ev["source"] == "input_file:inputs/brief.md" and ev["source_kind"] == "input_file"
    assert ev["old_digest"] == old_digest and ev["new_digest"] == new_digest and ev["old_state"] == ev["new_state"] == "present"
    assert ev["at"] == AT3 and ev["by"] == "human:alice"
    assert ev["event_digest"] == wt.event_digest(ev)
    ids = [t["order_id"] for t in ev["triggered"]]
    assert ids == ["po_rel-0001", "po_rel2-0002"] and "po_unrel-0003" not in ids and "po_text-0004" not in ids
    for t in ev["triggered"]:
        assert t["action"] == "pending_rerun" and t["new_order_id"] is None and t["pending"] is True and t["protected_reason"] is None
        assert t["state"] == "draft"
        assert t["reason"].startswith("input_ref:brief@inputs/brief.md") and "inputs[" in t["evidence"]
        assert "brief" in t["evidence"]
    assert _read(root / "watch-events" / f"{ev['id']}.json") == ev
    # original order bytes unchanged
    for p in (rel_p, rel2_p, unrel_p, text_p):
        assert p.read_bytes() == order_bytes[p.name]
    # baseline updated after successful scan; next scan silent
    w = _read(root / "watches" / "wt_brief-0001.json")
    assert w["baseline"]["input_file:inputs/brief.md"]["digest"] == new_digest
    assert w["last_event_ids"] == [ev["id"]] and w["scan_count"] == 2
    assert _ok(_scan(root, "wt_brief-0001", at=AT4))["events"] == []
    # event queries & filters
    all_ev = _ok(_cli(root, "events"))
    assert all_ev["schema"] == "nf-watch-event-list/1" and all_ev["total"] == 1 and all_ev["invalid_count"] == 0
    assert all_ev["events"] == [ev]
    assert _ok(_cli(root, "events", "--order", "po_rel-0001"))["total"] == 1
    assert _ok(_cli(root, "events", "--order", "po_rel2-0002"))["total"] == 1
    assert _ok(_cli(root, "events", "--order", "po_unrel-0003"))["total"] == 0
    assert _ok(_cli(root, "events", "--source", "brief.md"))["total"] == 1
    assert _ok(_cli(root, "events", "--source", "other.md"))["total"] == 0
    assert _ok(_cli(root, "events", "--kind", "input_file"))["total"] == 1
    assert _ok(_cli(root, "events", "--kind", "template"))["total"] == 0
    assert _ok(_cli(root, "events", "--watch", "wt_brief-0001"))["total"] == 1
    assert _ok(_cli(root, "events", "--watch", "wt_other-0001"))["total"] == 0
    shown = _ok(_cli(root, "event-show", ev["id"]))
    assert shown["schema"] == "nf-watch-event-show/1" and shown["event"] == ev and shown["verified"] is True
    assert shown["event_digest"] == shown["recomputed_digest"] == ev["event_digest"]
    assert [o["order_id"] for o in shown["orders"]] == ["po_rel-0001", "po_rel2-0002"]
    assert all(o["exists"] and o["valid"] and o["state"] == "draft" for o in shown["orders"])
    assert shown["watch"]["valid"] is True and shown["watch"]["paused"] is False
    assert sorted(p["order_id"] for p in shown["pending"]) == ["po_rel-0001", "po_rel2-0002"]
    assert not list(root.rglob("*.lock"))


# 5. template upgrade triggers only orders referencing that template
def test_q05_template_change_triggers_only_orders_referencing_it(tmp_path):
    root = tmp_path / "root"
    (root / "orders").mkdir(parents=True)
    tid, tdigest = _make_template(root)
    v1_path = root / "production-templates" / tid / "v1.json"
    v1_bytes = v1_path.read_bytes()
    po_tpl = _writer_order(root, "po_tpl-0001", tags=[f"production-template:{tid}@v1:{tdigest}"])
    po_hist = _writer_order(root, "po_hist-0002", tags=["no-template-tag"],
                            history_extra=[{"at": AT, "actor": "user", "action": "noted", "revision": 1,
                                           "detail": f"from production-template {tid}@v1 template_digest={tdigest}"}])
    po_other = _writer_order(root, "po_other-0003", tags=["season-1"])
    orig_bytes = {p.name: p.read_bytes() for p in (po_tpl, po_hist, po_other)}
    _ok(_add(root, wid="wt_tpl-0001", name="template-watch", watches=(f"template:{tid}",)))
    w0 = _read(root / "watches" / "wt_tpl-0001.json")
    assert w0["baseline"][f"template:{tid}"]["digest"] == tdigest
    assert _ok(_scan(root, "wt_tpl-0001", at=AT2))["events"] == []
    # real V7-01 template upgrade -> v2 draft
    up = pt.update_template(root, tid, {"name": "新版模板名"}, new_version=True, by="human:alice", at=AT3, confirm=True)
    assert up["action"] == "updated" and up["version"] == 2
    assert v1_path.read_bytes() == v1_bytes
    t2 = _read(root / "production-templates" / tid / "v2.json")
    t2digest = t2["template_digest"]
    assert t2digest != tdigest
    r = _ok(_scan(root, "wt_tpl-0001", at=AT3))
    assert len(r["changed"]) == 1 and len(r["events"]) == 1
    c = r["changed"][0]
    assert c["source"] == f"template:{tid}" and c["old_digest"] == tdigest and c["new_digest"] == t2digest
    ev = r["events"][0]
    assert ev["source_kind"] == "template" and ev["old_digest"] == tdigest and ev["new_digest"] == t2digest
    ids = [t["order_id"] for t in ev["triggered"]]
    assert ids == ["po_hist-0002", "po_tpl-0001"] and "po_other-0003" not in ids
    by_oid = {t["order_id"]: t for t in ev["triggered"]}
    assert by_oid["po_tpl-0001"]["reason"] == f"template_ref:{tid}" and "tags[0]" in by_oid["po_tpl-0001"]["evidence"]
    assert by_oid["po_hist-0002"]["reason"] == f"template_ref:{tid}" and "history[1]" in by_oid["po_hist-0002"]["evidence"]
    for p in (po_tpl, po_hist, po_other):
        assert p.read_bytes() == orig_bytes[p.name]
    assert _read(root / "watches" / "wt_tpl-0001.json")["baseline"][f"template:{tid}"]["digest"] == t2digest
    assert _ok(_scan(root, "wt_tpl-0001", at=AT4))["events"] == []
    assert _ok(_cli(root, "events", "--source", f"template:{tid}"))["total"] == 1
    assert _ok(_cli(root, "events", "--kind", "template"))["total"] == 1


# 6. dataset slot swap triggers only orders bound to the old dataset id
def test_q06_dataset_change_triggers_only_orders_bound_to_old_dataset(tmp_path):
    root = tmp_path / "root"
    (root / "orders").mkdir(parents=True)
    ds_a, ds_b, ds_c = "ds_aaaaaaaaaaaaaaaa", "ds_bbbbbbbbbbbbbbbb", "ds_cccccccccccccccc"
    _make_dataset(root, ds_a, "1")
    _make_dataset(root, ds_b, "2")
    _make_dataset(root, ds_c, "3")
    _set_slot(root, "sales", ds_a, "1")
    po_a = _make_order(root, tmp_path, "po_dsa-0001", dataset_id=ds_a)
    po_b = _make_order(root, tmp_path, "po_dsb-0002", dataset_id=ds_b)
    po_text = _make_order(root, tmp_path, "po_text-0003", file_uri=None)
    bytes0 = {p.name: p.read_bytes() for p in (po_a, po_b, po_text)}
    _ok(_add(root, wid="wt_ds-0001", name="dataset-watch", watches=("dataset:slot:sales",)))
    w0 = _read(root / "watches" / "wt_ds-0001.json")
    assert w0["baseline"]["dataset:slot:sales"]["digest"] == "1" * 64
    assert w0["baseline"]["dataset:slot:sales"]["dataset_id"] == ds_a
    assert _ok(_scan(root, "wt_ds-0001", at=AT2))["events"] == []
    # real slot swap shape: dataset_id/dataset_digest change
    _set_slot(root, "sales", ds_b, "2")
    r = _ok(_scan(root, "wt_ds-0001", at=AT3))
    assert len(r["events"]) == 1
    ev = r["events"][0]
    assert ev["source"] == "dataset:slot:sales" and ev["source_kind"] == "dataset"
    assert ev["old_digest"] == "1" * 64 and ev["new_digest"] == "2" * 64
    assert [t["order_id"] for t in ev["triggered"]] == ["po_dsa-0001"]
    t = ev["triggered"][0]
    assert t["reason"] == f"dataset_ref:{ds_a}" and "nf://dataset/" in t["evidence"] and t["pending"] is True
    assert "po_dsb-0002" not in [x["order_id"] for x in ev["triggered"]]
    assert _read(root / "watches" / "wt_ds-0001.json")["baseline"]["dataset:slot:sales"]["dataset_id"] == ds_b
    assert _read(root / "watches" / "wt_ds-0001.json")["baseline"]["dataset:slot:sales"]["digest"] == "2" * 64
    assert _ok(_scan(root, "wt_ds-0001", at=AT4))["events"] == []
    # direct dataset id watch detects dataset_digest change and triggers only orders bound to that id
    _ok(_add(root, wid="wt_ds-0002", name="dataset-id-watch", watches=("dataset:" + ds_b,)))
    assert _ok(_scan(root, "wt_ds-0002", at=AT4))["events"] == []
    _make_dataset(root, ds_b, "4")
    r2 = _ok(_scan(root, "wt_ds-0002", at=AT5))
    assert len(r2["events"]) == 1 and r2["events"][0]["source"] == f"dataset:{ds_b}"
    assert r2["events"][0]["old_digest"] == "2" * 64 and r2["events"][0]["new_digest"] == "4" * 64
    assert [t["order_id"] for t in r2["events"][0]["triggered"]] == ["po_dsb-0002"]
    for p in (po_a, po_b, po_text):
        assert p.read_bytes() == bytes0[p.name]


# 7. multiple sources: one event per changed source, multiple changes, filtering
def test_q07_multiple_sources_one_event_per_source_and_filters(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "a.md").write_text("a v1\n", encoding="utf-8")
    (root / "inputs" / "b.md").write_text("b v1\n", encoding="utf-8")
    inputs_ab = [{"slot": "a", "uri": "inputs/a.md", "digest": "a" * 64, "kind": "file"},
                 {"slot": "b", "uri": "inputs/b.md", "digest": "b" * 64, "kind": "file"}]
    po_a = _make_order(root, tmp_path, "po_a-0001", file_uri="inputs/a.md")
    po_b = _make_order(root, tmp_path, "po_b-0002", file_uri="inputs/b.md")
    po_ab = _make_order(root, tmp_path, "po_ab-0003", inputs=inputs_ab)
    _ok(_add(root, wid="wt_multi-0001", name="multi-watch", watches=("input_file:inputs/a.md", "input_file:inputs/b.md")))
    w0 = _read(root / "watches" / "wt_multi-0001.json")
    assert sorted(w0["baseline"]) == ["input_file:inputs/a.md", "input_file:inputs/b.md"]
    assert _ok(_scan(root, "wt_multi-0001", at=AT2))["events"] == []
    (root / "inputs" / "a.md").write_text("a v2\n", encoding="utf-8")
    (root / "inputs" / "b.md").write_text("b v2\n", encoding="utf-8")
    r = _ok(_scan(root, "wt_multi-0001", at=AT3))
    assert len(r["changed"]) == 2 and len(r["events"]) == 2
    by_source = {e["source"]: e for e in r["events"]}
    assert sorted(by_source) == ["input_file:inputs/a.md", "input_file:inputs/b.md"]
    assert [t["order_id"] for t in by_source["input_file:inputs/a.md"]["triggered"]] == ["po_a-0001", "po_ab-0003"]
    assert [t["order_id"] for t in by_source["input_file:inputs/b.md"]["triggered"]] == ["po_ab-0003", "po_b-0002"]
    a_t = next(t for t in by_source["input_file:inputs/a.md"]["triggered"] if t["order_id"] == "po_ab-0003")
    assert a_t["reason"] == "input_ref:a@inputs/a.md" and "inputs[0]" in a_t["evidence"]
    b_t = next(t for t in by_source["input_file:inputs/b.md"]["triggered"] if t["order_id"] == "po_ab-0003")
    assert b_t["reason"] == "input_ref:b@inputs/b.md" and "inputs[1]" in b_t["evidence"]
    w1 = _read(root / "watches" / "wt_multi-0001.json")
    assert w1["last_event_ids"] == [e["id"] for e in r["events"]] and w1["scan_count"] == 2
    # events list + filters
    evs = _ok(_cli(root, "events"))
    assert evs["total"] == 2 and evs["invalid_count"] == 0
    assert _ok(_cli(root, "events", "--order", "po_ab-0003"))["total"] == 2
    assert _ok(_cli(root, "events", "--order", "po_a-0001"))["total"] == 1
    assert _ok(_cli(root, "events", "--order", "po_b-0002"))["total"] == 1
    assert _ok(_cli(root, "events", "--source", "inputs/a.md"))["total"] == 1
    assert _ok(_cli(root, "events", "--source", "inputs/b.md"))["total"] == 1
    assert _ok(_cli(root, "events", "--watch", "wt_multi-0001"))["total"] == 2
    # only one source changes again -> only one event
    (root / "inputs" / "a.md").write_text("a v3\n", encoding="utf-8")
    r2 = _ok(_scan(root, "wt_multi-0001", at=AT4))
    assert len(r2["events"]) == 1 and r2["events"][0]["source"] == "input_file:inputs/a.md"
    assert len(r2["unchanged"]) == 1 and r2["unchanged"][0]["source"] == "input_file:inputs/b.md"
    assert _ok(_cli(root, "events"))["total"] == 3
    for p in (po_a, po_b, po_ab):
        assert _read(p)["state"] == "draft" and _read(p)["runs"] == []


# 8. mark_pending writes event + pending marker only; order bytes unchanged
def test_q08_mark_pending_only_writes_event_and_pending_marker(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    order_p = _make_order(root, tmp_path, "po_rel-0001")
    orig_bytes = order_p.read_bytes()
    orig_digest = digest(_read(order_p))
    _ok(_add(root, action="mark_pending"))
    (root / "inputs" / "brief.md").write_text("brief v2\n", encoding="utf-8")
    r = _ok(_scan(root, "wt_brief-0001", at=AT2))
    ev = r["events"][0]
    assert ev["triggered"][0]["order_id"] == "po_rel-0001" and ev["triggered"][0]["action"] == "pending_rerun"
    assert order_p.read_bytes() == orig_bytes and digest(_read(order_p)) == orig_digest
    assert _read(order_p)["state"] == "draft" and _read(order_p)["revision"] == 1
    assert len(list((root / "orders").glob("po_*.json"))) == 1
    # pending marker file exists and is readable
    pp = root / "watch-pending" / "po_rel-0001.json"
    assert pp.is_file()
    pdoc = _read(pp)
    assert pdoc["schema"] == "nf-watch-pending/1" and pdoc["order_id"] == "po_rel-0001"
    assert pdoc["pending_digest"] == wt.pending_digest(pdoc) and wt.validate_pending(pdoc) == []
    assert len(pdoc["entries"]) == 1
    pe = pdoc["entries"][0]
    assert pe["watch_id"] == "wt_brief-0001" and pe["event_id"] == ev["id"]
    assert pe["source"] == "input_file:inputs/brief.md" and pe["reason"].startswith("input_ref:brief@")
    assert pe["action"] == "pending_rerun" and pe["at"] == AT2 and pe["by"] == "human:alice"
    assert pe["old_digest"] == ev["old_digest"] and pe["new_digest"] == ev["new_digest"] and pe["protected_reason"] is None
    pl = _ok(_cli(root, "pending"))
    assert pl["schema"] == "nf-watch-pending-list/1" and pl["total"] == 1 and pl["invalid_count"] == 0
    assert pl["pending"][0]["order_id"] == "po_rel-0001" and pl["pending"][0]["entries"] == pdoc["entries"]
    assert _ok(_cli(root, "pending", "--order", "po_rel-0001"))["total"] == 1
    assert _ok(_cli(root, "pending", "--order", "po_other-0002"))["total"] == 0
    shown = _ok(_cli(root, "event-show", ev["id"]))
    assert shown["pending"] == [dict(pe, order_id="po_rel-0001")]
    sw = _ok(_cli(root, "show", "wt_brief-0001"))
    assert sw["pending_count"] == 1 and sw["pending"][0]["order_id"] == "po_rel-0001"
    # second scan silent; pending entries not duplicated
    assert _ok(_scan(root, "wt_brief-0001", at=AT3))["events"] == []
    assert len(_read(pp)["entries"]) == 1
    assert order_p.read_bytes() == orig_bytes
    assert not list(root.rglob("*.lock"))


# 9. delivered/frozen orders never overwritten: auto_rerun only pending/skip with reason
def test_q09_delivered_orders_not_overwritten_and_only_pending(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    draft_p = _make_order(root, tmp_path, "po_draft-0001")
    released_p = _make_order(root, tmp_path, "po_rel-0002", release=True)
    closed_p = _make_order(root, tmp_path, "po_closed-0003", close=True)
    assert _read(released_p)["state"] == "released" and _read(closed_p)["state"] == "closed"
    assert _read(released_p)["release_digest"] is not None and _read(closed_p)["release_digest"] is not None
    bytes0 = {p.name: p.read_bytes() for p in (draft_p, released_p, closed_p)}
    _ok(_add(root, wid="wt_auto-0001", action="auto_rerun", watches=("input_file:inputs/brief.md",)))
    (root / "inputs" / "brief.md").write_text("brief v2\n", encoding="utf-8")
    r = _ok(_scan(root, "wt_auto-0001", at=AT2))
    assert len(r["events"]) == 1
    ev = r["events"][0]
    by_oid = {t["order_id"]: t for t in ev["triggered"]}
    assert sorted(by_oid) == ["po_closed-0003", "po_draft-0001", "po_rel-0002"]
    # draft gets a NEW child draft; parent untouched
    assert by_oid["po_draft-0001"]["action"] == "new_draft" and by_oid["po_draft-0001"]["pending"] is False
    child_id = by_oid["po_draft-0001"]["new_order_id"]
    assert isinstance(child_id, str) and child_id.startswith("po_") and child_id != "po_draft-0001"
    # released/closed stay pending, never new_draft
    for oid, state in (("po_rel-0002", "released"), ("po_closed-0003", "closed")):
        t = by_oid[oid]
        assert t["state"] == state and t["action"] == "pending_rerun" and t["new_order_id"] is None and t["pending"] is True
        assert t["protected_reason"] == f"protected:state={state}"
    # original order bytes ALL unchanged, including released/closed
    for p in (draft_p, released_p, closed_p):
        assert p.read_bytes() == bytes0[p.name]
    # exactly one new draft child file, no overwriting any of the 3
    files = sorted(p.name for p in (root / "orders").glob("po_*.json"))
    assert files == sorted(["po_draft-0001.json", "po_rel-0002.json", "po_closed-0003.json", f"{child_id}.json"])
    child = _read(root / "orders" / f"{child_id}.json")
    assert child["state"] == "draft" and child["revision"] == 1 and child["runs"] == [] and child["release_digest"] is None
    # pending markers only for released/closed (not for draft with new child)
    assert sorted(p.stem for p in (root / "watch-pending").glob("po_*.json")) == ["po_closed-0003", "po_rel-0002"]
    pl = _ok(_cli(root, "pending"))
    assert sorted(p["order_id"] for p in pl["pending"]) == ["po_closed-0003", "po_rel-0002"]
    for p in pl["pending"]:
        assert p["entries"][0]["protected_reason"] == f"protected:state={_read(root / 'orders' / (p['order_id'] + '.json'))['state']}"
    shown = _ok(_cli(root, "event-show", ev["id"]))
    sr = {o["order_id"]: o for o in shown["orders"]}
    assert sr["po_rel-0002"]["state"] == "released" and sr["po_closed-0003"]["state"] == "closed"
    assert sr[child_id]["state"] == "draft" and sr[child_id]["valid"] is True
    # child reaches order-check and is readable
    chk = run_cli("--json", "order", "--root", str(root), "check", child_id)
    assert chk.envelope()["ok"] is True and chk.envelope()["result"].get("valid") is True, chk.stdout
    # release the child independently; event remains, parent untouched
    rel = run_cli("--json", "order", "--root", str(root), "release", child_id, "--at", AT3)
    assert rel.envelope()["ok"] is True, rel.stderr
    assert draft_p.read_bytes() == bytes0[draft_p.name] and released_p.read_bytes() == bytes0[released_p.name]
    shown2 = _ok(_cli(root, "event-show", ev["id"]))
    assert {o["order_id"]: o for o in shown2["orders"]}[child_id]["state"] == "released"
    assert not list(root.rglob("*.lock"))


# 10. auto_rerun draft -> new draft child (new id, copied fields, traceability), parent immutable
def test_q10_auto_rerun_creates_new_draft_child_and_parent_unchanged(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    parent_p = _make_order(root, tmp_path, "po_parent-0001", tags=["season-1", "story"],
                           parameters={"audience": "kids", "tone": "warm", "rounds": 3})
    parent0 = _read(parent_p)
    parent_bytes = parent_p.read_bytes()
    parent_digest = digest(parent0)
    _ok(_add(root, wid="wt_auto-0001", action="auto_rerun", watches=("input_file:inputs/brief.md",)))
    (root / "inputs" / "brief.md").write_text("brief v2\n", encoding="utf-8")
    r = _ok(_scan(root, "wt_auto-0001", at=AT2, by="human:alice"))
    assert len(r["events"]) == 1 and len(r["derived_orders"]) == 1
    ev = r["events"][0]
    assert len(ev["triggered"]) == 1
    t = ev["triggered"][0]
    assert t["order_id"] == "po_parent-0001" and t["action"] == "new_draft" and t["pending"] is False
    assert t["new_order_id"] and t["new_order_id"] != "po_parent-0001" and t["protected_reason"] is None
    child_id = t["new_order_id"]
    assert r["derived_orders"][0] == {"order_id": "po_parent-0001", "new_order_id": child_id,
                                     "source": "input_file:inputs/brief.md", "reason": t["reason"]}
    child_p = root / "orders" / f"{child_id}.json"
    assert child_p.is_file()
    child = _read(child_p)
    assert child["schema"] == "nf-production-order/1" and child["id"] == child_id
    assert child["state"] == "draft" and child["revision"] == 1 and child["runs"] == [] and child["release_digest"] is None
    assert "parent_revision" not in child
    for f in wt.REUSABLE_FIELDS:
        if f == "tags":
            assert child["tags"][: len(parent0["tags"])] == parent0["tags"]
            assert child["tags"][-1].startswith(f"watch-rerun:wt_auto-0001@{ev['id']}:from=po_parent-0001")
        else:
            assert child[f] == parent0[f], f
    assert child["created_at"] == AT2 and child["updated_at"] == AT2
    assert len(child["history"]) == 1 and child["history"][0]["action"] == "created"
    assert child["history"][0]["actor"] == "human:alice" and child["history"][0]["at"] == AT2
    detail = child["history"][0]["detail"]
    for token in ("watch auto_rerun", "wt_auto-0001", ev["id"], "po_parent-0001", "inputs/brief.md"):
        assert token in detail, token
    # parent bytes & digest immutable
    assert parent_p.read_bytes() == parent_bytes and digest(_read(parent_p)) == parent_digest
    # child passes existing order check and is readable via order show
    chk = run_cli("--json", "order", "--root", str(root), "check", child_id)
    assert chk.envelope()["ok"] is True and chk.envelope()["result"].get("valid") is True, chk.stdout
    shown = run_cli("--json", "order", "--root", str(root), "show", child_id)
    assert shown.envelope()["ok"] is True and shown.envelope()["result"]["order"]["id"] == child_id
    assert len(list((root / "orders").glob("po_*.json"))) == 2
    # second scan silent: baseline updated, no additional child
    r2 = _ok(_scan(root, "wt_auto-0001", at=AT3))
    assert r2["events"] == [] and len(list((root / "orders").glob("po_*.json"))) == 2
    assert parent_p.read_bytes() == parent_bytes
    # events filter by child new_order_id finds the trigger event
    assert _ok(_cli(root, "events", "--order", child_id))["total"] == 1
    assert _ok(_cli(root, "events", "--order", "po_parent-0001"))["total"] == 1
    ev_shown = _ok(_cli(root, "event-show", ev["id"]))
    assert ev_shown["event"]["triggered"][0]["new_order_id"] == child_id
    assert not list(root.rglob("*.lock"))


# 11. pause/resume gates, paused scan skipped/baseline stable, resume triggers
def test_q11_pause_resume_gates_paused_scan_skipped_and_resume_recovers(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    order_p = _make_order(root, tmp_path, "po_rel-0001")
    order_bytes = order_p.read_bytes()
    _ok(_add(root))
    wp = root / "watches" / "wt_brief-0001.json"
    w0 = _read(wp)
    # pause gates zero write
    for args in (["pause", "wt_brief-0001", "--reason", "冻结窗口", "--by", "human:bob", "--at", AT3],
                 ["pause", "wt_brief-0001", "--by", "human:bob", "--at", AT3, "--confirm"],
                 ["pause", "wt_brief-0001", "--reason", "  ", "--by", "human:bob", "--at", AT3, "--confirm"],
                 ["pause", "wt_brief-0001", "--reason", "冻结窗口", "--by", "  ", "--at", AT3, "--confirm"]):
        snap = _tree(root)
        _err(_cli(root, *args), "NF-WCH-006")
        assert _tree(root) == snap
    # paused scan of not-yet-paused is normal; do pause now
    p = _ok(_cli(root, "pause", "wt_brief-0001", "--reason", "冻结发布窗口", "--by", "human:bob", "--at", AT3, "--confirm"))
    assert p["schema"] == "nf-watch-control/1" and p["action"] == "paused" and p["paused"] is True and p["written"] is True
    w = p["watch"]
    assert w["paused"] is True and w["paused_at"] == AT3 and w["paused_by"] == "human:bob" and w["pause_reason"] == "冻结发布窗口"
    assert w["activity"] == [{"action": "paused", "at": AT3, "by": "human:bob", "reason": "冻结发布窗口"}]
    assert w["updated_at"] == AT3 and w["watch_digest"] == wt.watch_digest(w) == p["watch_digest"]
    assert w["baseline"] == w0["baseline"] and w["scan_count"] == 0
    assert _read(wp) == w
    assert _ok(_cli(root, "show", "wt_brief-0001"))["watch"]["paused"] is True
    assert _ok(_cli(root, "list"))["watches"][0]["paused"] is True
    # pause again idempotent no byte change
    before = wp.read_bytes()
    p2 = _ok(_cli(root, "pause", "wt_brief-0001", "--reason", "另一个原因", "--by", "human:bob", "--at", AT4, "--confirm"))
    assert p2["action"] == "already" and p2["idempotent"] is True and p2["written"] is False
    assert wp.read_bytes() == before
    # change input while paused -> scan skipped: no events, no pending, baseline unchanged, watch bytes unchanged
    (root / "inputs" / "brief.md").write_text("brief v2 while paused\n", encoding="utf-8")
    new_digest = _sha((root / "inputs" / "brief.md").read_bytes())
    assert new_digest != w0["baseline"]["input_file:inputs/brief.md"]["digest"]
    snap = _tree(root)
    r = _ok(_scan(root, "wt_brief-0001", at=AT4))
    assert r["schema"] == "nf-watch-scan/1" and r["action"] == "skipped" and r["skipped"] is True and r["paused"] is True
    assert r["skip_reason"] == "watch_paused" and r["baseline_updated"] is False
    assert r["events"] == [] and r["changed"] == [] and r["pending_orders"] == [] and r["derived_orders"] == []
    assert r["scan_count"] == 0 and wp.read_bytes() == before
    assert _tree(root) == snap and order_p.read_bytes() == order_bytes
    assert not (root / "watch-events").exists() and not (root / "watch-pending").exists()
    # resume gates zero write
    for args in (["resume", "wt_brief-0001", "--reason", "恢复", "--by", "human:bob", "--at", AT5],
                 ["resume", "wt_brief-0001", "--by", "human:bob", "--at", AT5, "--confirm"],
                 ["resume", "wt_brief-0001", "--reason", "恢复", "--at", AT5, "--confirm"],
                 ["resume", "wt_brief-0001", "--reason", "  ", "--by", "human:bob", "--at", AT5, "--confirm"]):
        snap = _tree(root)
        _err(_cli(root, *args), "NF-WCH-006")
        assert _tree(root) == snap
    rs = _ok(_cli(root, "resume", "wt_brief-0001", "--reason", "窗口结束恢复", "--by", "human:bob", "--at", AT5, "--confirm"))
    assert rs["action"] == "resumed" and rs["paused"] is False and rs["written"] is True
    w2 = rs["watch"]
    assert w2["paused"] is False and w2["paused_at"] is None and w2["paused_by"] is None and w2["pause_reason"] is None
    assert [a["action"] for a in w2["activity"]] == ["paused", "resumed"]
    assert w2["activity"][1] == {"action": "resumed", "at": AT5, "by": "human:bob", "reason": "窗口结束恢复"}
    assert w2["baseline"] == w0["baseline"] and w2["scan_count"] == 0
    assert w2["watch_digest"] == wt.watch_digest(w2) == rs["watch_digest"]
    # resume again idempotent
    before2 = wp.read_bytes()
    rs2 = _ok(_cli(root, "resume", "wt_brief-0001", "--reason", "重复", "--by", "human:bob", "--at", AT6, "--confirm"))
    assert rs2["action"] == "already" and rs2["written"] is False and wp.read_bytes() == before2
    # scan after resume picks up paused change with old baseline digest
    r2 = _ok(_scan(root, "wt_brief-0001", at=AT6))
    assert len(r2["events"]) == 1
    ev = r2["events"][0]
    assert ev["old_digest"] == w0["baseline"]["input_file:inputs/brief.md"]["digest"] and ev["new_digest"] == new_digest
    assert [t["order_id"] for t in ev["triggered"]] == ["po_rel-0001"]
    assert _read(wp)["baseline"]["input_file:inputs/brief.md"]["digest"] == new_digest
    assert _ok(_scan(root, "wt_brief-0001", at=AT7))["events"] == []
    assert order_p.read_bytes() == order_bytes
    # unknown watch
    _err(_cli(root, "pause", "wt_missing-0001", "--reason", "x", "--by", "y", "--at", AT7, "--confirm"), "NF-WCH-002")
    _err(_cli(root, "resume", "wt_missing-0001", "--reason", "x", "--by", "y", "--at", AT7, "--confirm"), "NF-WCH-002")
    assert not list(root.rglob("*.lock"))


# 12. tamper watch / event / pending fail-closed and restore
def test_q12_tamper_watch_event_pending_fail_closed_and_restore(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    _make_order(root, tmp_path, "po_rel-0001")
    _ok(_add(root))
    (root / "inputs" / "brief.md").write_text("brief v2\n", encoding="utf-8")
    r = _ok(_scan(root, "wt_brief-0001", at=AT2))
    ev = r["events"][0]
    wp = root / "watches" / "wt_brief-0001.json"
    ep = root / "watch-events" / f"{ev['id']}.json"
    pp = root / "watch-pending" / "po_rel-0001.json"
    w0, e0, p0 = wp.read_bytes(), ep.read_bytes(), pp.read_bytes()
    # --- tamper watch: rename field without recomputing digest -> 003
    wbad = _read(wp)
    wbad["name"] = "tampered"
    _write_json(wp, wbad)
    snap = _tree(root)
    _err(_cli(root, "show", "wt_brief-0001"), "NF-WCH-003")
    _err(_cli(root, "list"), "NF-WCH-003") if False else None
    listed = _ok(_cli(root, "list"))
    assert listed["total"] == 0 and listed["invalid_count"] == 1 and listed["invalid"][0]["error"]["code"] == "NF-WCH-003"
    _err(_scan(root, "wt_brief-0001", at=AT3), "NF-WCH-003")
    _err(_cli(root, "pause", "wt_brief-0001", "--reason", "x", "--by", "y", "--at", AT3, "--confirm"), "NF-WCH-003")
    assert _tree(root) == snap
    wp.write_bytes(w0)
    assert _ok(_cli(root, "show", "wt_brief-0001"))["verified"] is True
    # --- tamper watch: extra field + recomputed digest -> 001 (schema)
    wbad = _read(wp)
    wbad["extra"] = True
    wbad["watch_digest"] = wt.watch_digest(wbad)
    _write_json(wp, wbad)
    _err(_cli(root, "show", "wt_brief-0001"), "NF-WCH-001")
    wp.write_bytes(w0)
    # --- corrupt watch JSON -> 003
    wp.write_text("{not json", encoding="utf-8")
    _err(_cli(root, "show", "wt_brief-0001"), "NF-WCH-003")
    wp.write_bytes(w0)
    # --- tamper event digest -> event-show 003, events invalid, show watch invalid_events
    ebad = _read(ep)
    ebad["new_digest"] = "0" * 64
    _write_json(ep, ebad)
    _err(_cli(root, "event-show", ev["id"]), "NF-WCH-003")
    el = _ok(_cli(root, "events"))
    assert el["total"] == 0 and el["invalid_count"] == 1 and el["invalid"][0]["error"]["code"] == "NF-WCH-003"
    sw = _ok(_cli(root, "show", "wt_brief-0001"))
    assert sw["event_count"] == 0 and len(sw["invalid_events"]) == 1
    ep.write_bytes(e0)
    assert _ok(_cli(root, "event-show", ev["id"]))["verified"] is True
    # --- event extra field -> invalid 001
    ebad = _read(ep)
    ebad["extra"] = 1
    _write_json(ep, ebad)
    _err(_cli(root, "event-show", ev["id"]), "NF-WCH-001")
    ep.write_bytes(e0)
    # --- corrupt event JSON -> 003
    ep.write_text("[broken", encoding="utf-8")
    _err(_cli(root, "event-show", ev["id"]), "NF-WCH-003")
    ep.write_bytes(e0)
    # --- tamper pending marker -> 010 in pending list; event-show omits invalid pending; restore
    pbad = _read(pp)
    pbad["entries"][0]["reason"] = "tampered"
    _write_json(pp, pbad)
    pl = _ok(_cli(root, "pending"))
    assert pl["total"] == 0 and pl["invalid_count"] == 1 and pl["invalid"][0]["error"]["code"] == "NF-WCH-010"
    shown = _ok(_cli(root, "event-show", ev["id"]))
    assert shown["pending"] == []
    pp.write_bytes(p0)
    assert _ok(_cli(root, "pending"))["total"] == 1
    # scan after restore: baseline already new; no events; all good
    assert _ok(_scan(root, "wt_brief-0001", at=AT4))["events"] == []
    assert _ok(_cli(root, "event-show", ev["id"]))["verified"] is True
    assert not list(root.rglob("*.lock"))


# 13. CLI human/@file/stdin, error codes, order lifecycle independence
def test_q13_cli_surfaces_watch_sources_and_order_lifecycle(tmp_path):
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief v1\n", encoding="utf-8")
    order_p = _make_order(root, tmp_path, "po_rel-0001")
    v1_sha = _sha((root / "inputs" / "brief.md").read_bytes())
    # add via --watches @file (objects)
    wfile = _write_json(tmp_path / "watches.json", [{"kind": "input_file", "path": "inputs/brief.md"}])
    a1 = _ok(_cli(root, "add", "--id", "wt_cli-0001", "--name", "由文件添加", "--watches", "@" + str(wfile),
                  "--by", "human:carol", "--at", AT, "--confirm"))
    assert a1["watch"]["created_by"] == "human:carol" and a1["watch"]["action"] == "mark_pending"
    assert a1["watch"]["watches"] == [{"kind": "input_file", "path": "inputs/brief.md", "ref": None}]
    # add via --watches - (stdin) with string items
    a2 = _ok(run_cli("--json", "watch", "--root", str(root), "add", "--id", "wt_cli-0002", "--name", "由 stdin 添加",
                     "--action", "auto_rerun", "--watches", "-", "--at", AT, "--confirm",
                     stdin=json.dumps(["input_file:inputs/brief.md"]).encode("utf-8")))
    assert a2["watch"]["action"] == "auto_rerun" and a2["watch"]["created_by"] == "user"
    # bad --watches JSON / non-array -> 007 zero write
    _err(_cli(root, "add", "--id", "wt_cli-0003", "--name", "bad", "--watches", "{bad", "--at", AT, "--confirm"), "NF-WCH-007")
    _err(_cli(root, "add", "--id", "wt_cli-0004", "--name", "bad", "--watches", "{\"kind\":\"input_file\",\"path\":\"inputs/brief.md\"}", "--at", AT, "--confirm"), "NF-WCH-007")
    assert not (root / "watches" / "wt_cli-0003.json").exists() and not (root / "watches" / "wt_cli-0004.json").exists()
    # human outputs: list/show
    h_list = _cli(root, "list", human=True)
    assert h_list.returncode == 0 and "wt_cli-0001" in h_list.stdout and "由文件添加" in h_list.stdout
    h_show = _cli(root, "show", "wt_cli-0001", human=True)
    assert h_show.returncode == 0 and "watch wt_cli-0001" in h_show.stdout and "source input_file:inputs/brief.md" in h_show.stdout
    # human scan no-change
    h_scan0 = _cli(root, "scan", "wt_cli-0001", "--at", AT2, "--confirm", human=True)
    assert h_scan0.returncode == 0 and "scan 完成" in h_scan0.stdout and "changed=0" in h_scan0.stdout
    # change input; human scan reports CHANGED/triggered
    (root / "inputs" / "brief.md").write_text("brief v2\n", encoding="utf-8")
    h_scan = _cli(root, "scan", "wt_cli-0001", "--at", AT3, "--confirm", human=True)
    assert h_scan.returncode == 0 and "CHANGED input_file:inputs/brief.md" in h_scan.stdout
    assert "po_rel-0001" in h_scan.stdout and "pending_rerun" in h_scan.stdout and "pending_orders: po_rel-0001" in h_scan.stdout
    # human events/event-show/pending
    evs = _ok(_cli(root, "events"))
    ev = evs["events"][0]
    h_events = _cli(root, "events", "--order", "po_rel-0001", human=True)
    assert h_events.returncode == 0 and ev["id"] in h_events.stdout and "po_rel-0001" in h_events.stdout
    h_es = _cli(root, "event-show", ev["id"], human=True)
    assert h_es.returncode == 0 and "event " + ev["id"] in h_es.stdout and "triggered po_rel-0001" in h_es.stdout
    h_pending = _cli(root, "pending", "--order", "po_rel-0001", human=True)
    assert h_pending.returncode == 0 and "po_rel-0001" in h_pending.stdout and ev["id"] in h_pending.stdout
    # errors: unknown watch/event, invalid ids/filters
    _err(_cli(root, "show", "wt_missing-0001"), "NF-WCH-002")
    _err(_cli(root, "event-show", "we_missing-0001"), "NF-WCH-002")
    _err(_cli(root, "show", "nope"), "NF-WCH-007")
    _err(_cli(root, "event-show", "nope"), "NF-WCH-007")
    _err(_cli(root, "events", "--order", "nope"), "NF-WCH-007")
    _err(_cli(root, "events", "--watch", "nope"), "NF-WCH-007")
    _err(_cli(root, "events", "--source", ""), "NF-WCH-007")
    _err(_cli(root, "pending", "--order", "nope"), "NF-WCH-007")
    _err(_cli(root, "scan", "wt_cli-0001", "--at", AT4), "NF-WCH-006")
    # lifecycle independence: release original order; event live view reflects it; pending remains
    rel = run_cli("--json", "order", "--root", str(root), "release", "po_rel-0001", "--at", AT4)
    assert rel.envelope()["ok"] is True, rel.stderr
    assert _read(order_p)["state"] == "released" and _read(order_p)["release_digest"] is not None
    es2 = _ok(_cli(root, "event-show", ev["id"]))
    assert {o["order_id"]: o for o in es2["orders"]}["po_rel-0001"]["state"] == "released"
    assert es2["event"] == ev and es2["pending"][0]["order_id"] == "po_rel-0001"
    assert _ok(_cli(root, "show", "wt_cli-0001"))["watch"]["scan_count"] == 2
    # auto watch wt_cli-0002 was added before change (baseline v1), never scanned: still baseline v1 and can trigger now
    w2 = _read(root / "watches" / "wt_cli-0002.json")
    assert w2["baseline"]["input_file:inputs/brief.md"]["digest"] == v1_sha
    r2 = _ok(_scan(root, "wt_cli-0002", at=AT5))
    assert len(r2["events"]) == 1 and r2["events"][0]["triggered"][0]["action"] == "pending_rerun"
    assert r2["events"][0]["triggered"][0]["protected_reason"] == "protected:state=released"
    # parent order bytes/digest unchanged after release + auto protected handling
    assert _read(order_p)["state"] == "released" and len(list((root / "orders").glob("po_*.json"))) == 1
    assert not list(root.rglob("*.lock"))


# 14. perf + docs §67 / plan §10 + existing CLI regression
def test_q14_perf_docs_and_existing_cli_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "brief.md").write_text("brief perf v1\n", encoding="utf-8")
    n = 30
    for i in range(n):
        _writer_order(root, f"po_perf-{i:04d}")
    parent_bytes = {p.name: p.read_bytes() for p in (root / "orders").glob("po_*.json")}
    _ok(_add(root, wid="wt_perf-0001", name="perf mark_pending", watches=("input_file:inputs/brief.md",)))
    (root / "inputs" / "brief.md").write_text("brief perf v2\n", encoding="utf-8")
    t0 = time.perf_counter()
    r = _ok(_scan(root, "wt_perf-0001", at=AT2))
    elapsed_mark = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_05_e2e.elapsed_mark.max", budget_ms=10000.0, metric="max", samples_ms=[(elapsed_mark) * 1000.0], environment=_perf_env))
    assert len(r["events"]) == 1 and len(r["events"][0]["triggered"]) == n and len(r["pending_orders"]) == n
    assert all(t["action"] == "pending_rerun" for t in r["events"][0]["triggered"])
    assert len(list((root / "watch-pending").glob("po_*.json"))) == n
    t1 = time.perf_counter()
    listed = _ok(_cli(root, "list"))
    shown = _ok(_cli(root, "show", "wt_perf-0001"))
    evs = _ok(_cli(root, "events"))
    es = _ok(_cli(root, "event-show", r["events"][0]["id"]))
    assert listed["total"] == 1 and shown["event_count"] == 1 and shown["pending_count"] == n
    assert evs["total"] == 1 and len(es["pending"]) == n
    elapsed_read = time.perf_counter() - t1
    perf_results.append(perf_gate.check_samples("v7_05_e2e.elapsed_read.max", budget_ms=10000.0, metric="max", samples_ms=[(elapsed_read) * 1000.0], environment=_perf_env))
    for p in (root / "orders").glob("po_*.json"):
        assert p.read_bytes() == parent_bytes[p.name]
    # auto_rerun scanning 30 draft orders -> 30 new draft children
    _ok(_add(root, wid="wt_perf-0002", name="perf auto", action="auto_rerun", watches=("input_file:inputs/brief.md",)))
    (root / "inputs" / "brief.md").write_text("brief perf v3\n", encoding="utf-8")
    t2 = time.perf_counter()
    r2 = _ok(_scan(root, "wt_perf-0002", at=AT3))
    elapsed_auto = time.perf_counter() - t2
    perf_results.append(perf_gate.check_samples("v7_05_e2e.elapsed_auto.max", budget_ms=60000.0, metric="max", samples_ms=[(elapsed_auto) * 1000.0], environment=_perf_env))
    assert len(r2["events"]) == 1 and len(r2["derived_orders"]) == n
    assert all(t["action"] == "new_draft" and t["new_order_id"] and t["pending"] is False for t in r2["events"][0]["triggered"])
    assert len(list((root / "orders").glob("po_*.json"))) == 2 * n
    for p in (root / "orders").glob("po_perf-*.json"):
        assert p.read_bytes() == parent_bytes[p.name]
    assert not list(root.rglob("*.lock"))
    # docs CLI §67
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 67." in cli_doc and "nf watch" in cli_doc
    section = cli_doc.split("## 67.")[1].split("\n## ")[0]
    for token in ("watch", "add", "list", "show", "pause", "resume", "scan", "events", "event-show", "pending",
                  "NF-WCH-", "nf-watch/1", "nf-watch-event/1", "watch_digest", "event_digest",
                  "纯 Python", "Rust op", "MCP", "§10"):
        assert token in section, token
    # plan §10 收口
    plan_doc = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "CLI.md" in plan_doc
    sec = plan_doc.split("## 10.")[1]
    for token in ("test_v7_05_e2e.py", "14", "未做", "偏差", "watch"):
        assert token in sec, token
    # existing CLI regression
    h = run_cli("--json", "order", "--help")
    assert h.returncode == 0 and "release" in h.stdout and "run" in h.stdout
    for argv in (("production-template", "--help"), ("production-series", "--help"), ("order-batch", "--help"),
                 ("order-branch", "--help"), ("compat", "--help")):
        assert run_cli("--json", *argv).returncode == 0, argv
    c = run_cli("--json", "order", "--root", str(root), "list")
    assert c.envelope()["ok"] is True and c.envelope()["result"]["total"] == 2 * n
    print(f"perf: mark_pending n={n} {elapsed_mark:.2f}s; read {elapsed_read:.2f}s; auto_rerun n={n} {elapsed_auto:.2f}s")
    perf_gate.enforce(perf_results)
