"""V6-54 最小读集路由（nf-reading-set/1 · nf-reading-route-index/1 · gate · citations）S1–S5 e2e。

覆盖 14 道：
1 schema/registry/error_codes/valid+invalid fixtures/Studio 静态；
2 最小读集不是全仓（只收 task file refs/pinned 约束包/命中路由；非 file 进 skipped；不命中路由不读取）；
3 逐项 why 可解释（哪条需求→哪项）+ item 字段/roles/tokens/digest 复算；
4 可复现/确定性：同输入同策略同 digest，跨 root 副本同 digest，at/by 不进摘要，重复 build 幂等；
5 build fail-closed：缺 required 文件/ref digest 陈旧/重复 id/重复 path/越界路径/空读集/无效索引/未知 route_ids；
6 optional 不阻断（缺失/未请求进 skipped）；needs.route_ids/capabilities/include_optional/index 过滤；
7 gate 缺文件/被改 stale/不可读/未挂接读集/读集无效/任务不一致 → allowed=false blocked+missing+fix；全过 allowed=true；optional 坏不阻断；
8 verify 被改/改名/重复/required/token 问题；show 被改拒；list invalid 不静默跳过；
9 citations：valid/unknown/not_included；仅读集 item id；cited/unused/by_item；空引用合法；CLI 非零；
10 save/attach：confirm+reason 写门零写；不可变/幂等/换读集 previous；挂接被改拒；
11 CLI parity 与人类输出（build/save/attach/gate 阻断 exit1/cites 阻断 exit1/verify ok=false exit0/show/list）；
12 V6-51 最小接线：未挂接旧行为；挂接/显式指定读集 → gate 必须通过，缺/坏/stale→NF-LMP-047 零写不调用 provider；放行记录 reading_set_id/digest；
13 性能预算/大量无关文件不影响最小读集；非法 JSON/越界/超大/权限拒绝矩阵；
14 回归：V6-45/48/51 既有行为不变，源文件/任务不被 build/gate/cites 改写。

运行：python -X utf8 -m pytest app/tests/test_v6_54_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
RSFIX = FIX / "reading-set"
LFIX = FIX / "local-model"
STUB = LFIX / "stub_provider.py"
REFS = json.loads((LFIX / "refs.json").read_text(encoding="utf-8"))
TASK_ID = "st_2f5378da73d459a1"
TASK_DIGEST = "2f5378da73d459a1b2f7c2405e48d11a0f572270f1d2d52af410f549c39030bf"
TASK2_ID = "st_41a587117583da84"
AT = "2026-12-18T05:55:00+08:00"
AT2 = "2026-12-18T05:56:00+08:00"
AT3 = "2026-12-18T05:57:00+08:00"

NEW_SCHEMAS = [
    "nf-reading-set", "nf-reading-route-index", "nf-reading-set-verify", "nf-reading-set-gate",
    "nf-reading-set-cites", "nf-reading-set-list", "nf-reading-set-operation", "nf-reading-set-attachment",
]
OPS = [
    "reading-set-build", "reading-set-show", "reading-set-verify", "reading-set-list",
    "reading-set-gate", "reading-set-cites", "reading-set-save", "reading-set-attach",
]
WRITE_OPS = ["reading-set-save", "reading-set-attach"]
READ_OPS = [o for o in OPS if o not in WRITE_OPS]
SET_FIELDS = ["schema", "task_id", "task_digest", "slot", "needs", "route_index", "matched_routes",
              "items", "optional", "skipped", "token_estimate"]


# ---------------------------------------------------------------- helpers

def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _dg(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _call(core: Path, op: str, req: dict) -> dict:
    p = subprocess.run([str(core), op, "--in", "-"], input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:600])
    return env["result"]


def _err(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and isinstance(env.get("error"), dict), (op, env)
    e = env["error"]
    assert e.get("code") and e.get("message") and e.get("fix"), (op, e)
    return env


def _fresh_root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(RSFIX / "root", root)
    return root


def _build(core: Path, root: Path, task_id: str = TASK_ID, at: str = AT, **over) -> dict:
    req = {"root": str(root), "task_id": task_id, "at": at, "by": "tester"}
    req.update(over)
    return _ok(core, "reading-set-build", req)


def _save(core: Path, root: Path, rs: dict, at: str = AT2, **over) -> dict:
    req = {"root": str(root), "reading_set": rs, "confirm": True, "reason": "v6-54 test save", "by": "tester", "at": at}
    req.update(over)
    return _ok(core, "reading-set-save", req)


def _attach(core: Path, root: Path, task_id: str, rs_id: str, at: str = AT2, **over) -> dict:
    req = {"root": str(root), "task_id": task_id, "reading_set_id": rs_id, "confirm": True,
           "reason": "v6-54 test attach", "by": "tester", "at": at}
    req.update(over)
    return _ok(core, "reading-set-attach", req)


def _gate(core: Path, root: Path, **over) -> dict:
    req = {"root": str(root)}
    req.update(over)
    return _ok(core, "reading-set-gate", req)


def _index() -> dict:
    return json.loads((RSFIX / "index.json").read_text(encoding="utf-8"))


def _set_digest(rs: dict) -> str:
    return _dg({k: rs[k] for k in SET_FIELDS})


def _task_without_file_refs(root: Path) -> dict:
    t = json.loads((root / "slot-tasks" / f"{TASK_ID}.json").read_text(encoding="utf-8"))
    t["input_refs"] = [r for r in t["input_refs"] if r["kind"] != "file"]
    t["context_refs"] = [r for r in t["context_refs"] if r["kind"] != "file"]
    t.pop("created_at", None); t.pop("by", None); t.pop("task_digest", None); t.pop("id", None)
    d = _dg(t)
    t["id"] = "st_" + d[:16]; t["task_digest"] = d
    return t


def _root_hashes(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


# ---------------------------------------------------------------- 1 schema / registry / static

def test_01_schema_registry_error_codes_fixtures_and_studio_static(core: Path, tmp_path: Path):
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    for s in NEW_SCHEMAS:
        assert (SCHEMA_DIR / f"{s}.schema.json").is_file(), s
        docs = sorted((FIX / "schema" / "valid" / s).glob("*.json"))
        assert docs, s
        for d in docs:
            _js(s, json.loads(d.read_text(encoding="utf-8")))
        inv = sorted((FIX / "schema" / "invalid" / s).glob("*.json"))
        assert len(inv) >= 2, s
    reg = _ok(core, "capability-registry", {})
    disk = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert reg["registry_digest"] == disk["registry_digest"]
    by = {e["name"]: e for e in reg["entries"]}
    for op in OPS:
        e = by[op]
        assert e["surfaces"]["cli"] is not None and e["surfaces"]["mcp"] is not None, op
        assert e["surfaces"]["nf_tools"] is True, op
        if op in WRITE_OPS:
            assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, op
            assert e["annotations"]["readOnlyHint"] is False, op
            assert e["examples"] and any("output" in ex for ex in e["examples"]), op
            for ex in e["examples"]:
                jsonschema.Draft202012Validator(e["input_schema"]).validate(ex["input"])
                jsonschema.Draft202012Validator(e["output_schema"]).validate(ex["output"])
        else:
            assert e["side_effect"] == "none" and e["annotations"]["readOnlyHint"] is True and e["consent_required"] is False, op
    nf_tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    tb = {t["name"]: t for t in nf_tools["ops"]}
    for op in OPS:
        assert tb[op]["side_effect"] == ("fs_write" if op in WRITE_OPS else "none"), op
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for op in WRITE_OPS:
        assert caps.get(op) == "edit", op
    for op in READ_OPS:
        assert op not in caps, op
    ec = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for c in ["NF-RDS-001", "NF-RDS-003", "NF-RDS-004", "NF-RDS-012", "NF-RDS-013", "NF-RDS-014", "NF-RDS-015",
              "NF-RDS-016", "NF-RDS-017", "NF-RDS-018", "NF-RDS-020", "NF-RDS-022", "NF-RDS-023", "NF-RDS-024",
              "NF-RDS-025", "NF-RDS-030", "NF-RDS-031", "NF-RDS-032", "NF-RDS-033", "NF-RDS-040", "NF-RDS-041",
              "NF-RDS-042", "NF-RDS-043", "NF-RDS-044", "NF-RDS-045", "NF-RDS-046", "NF-RDS-050", "NF-RDS-051",
              "NF-RDS-052", "NF-RDS-053", "NF-RDS-054", "NF-RDS-055", "NF-RDS-056", "NF-RDS-057", "NF-RDS-060",
              "NF-LMP-047"]:
        assert c in ec, c
    # Studio static surface (WinUI build / UI smoke / screen reader NOT run; static assertions only)
    win = REPO / "app" / "windows" / "src" / "NFStudio.App"
    svc = (win.parent / "NFStudio.App.Core" / "ReadingSetService.cs").read_text(encoding="utf-8")
    for op in OPS:
        assert op in svc, op
    xaml = (win / "Pages" / "ReadingSetPage.xaml").read_text(encoding="utf-8")
    pcs = (win / "Pages" / "ReadingSetPage.xaml.cs").read_text(encoding="utf-8")
    for token in ["ReadingSetPage", "TaskIdBox", "NeedsBox", "IndexPathBox", "BuildButton", "ReadSetItems",
                  "SetIdInputBox", "ShowButton", "VerifyButton", "ListButton", "GateButton", "GateStatusText",
                  "MissingText", "CitesBox", "CitesButton", "CitesResultText", "SavePathBox", "ReasonBox",
                  "ConfirmCheck", "SaveButton", "AttachButton", "HelpButton", "ErrorText", "FailureReasonText",
                  "HelpText", "AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex="]:
        assert token in xaml, token
    for token in ["OnBuild", "OnShow", "OnVerify", "OnList", "OnGate", "OnCites", "OnSave", "OnAttach", "OnHelp",
                  "OnTaskKeyDown", "OnPageKeyDown", "VirtualKey.Enter", "VirtualKey.Escape", "AutomationProperties"]:
        assert token in pcs, token
    mw = (win / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    apps = (win / "AppServices.cs").read_text(encoding="utf-8")
    assert 'x:Name="ReadingSetNav"' in mw and "OnReadingSet" in mwcs and "ReadingSetPage" in mwcs
    assert "ReadingSetService" in apps and "ReadingSet" in apps


# ---------------------------------------------------------------- 2-3 minimal + why

def test_02_minimal_reading_set_not_whole_repo_with_explanatory_why(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    all_files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    rs = _build(core, root)
    _js("nf-reading-set", rs)
    assert rs["task_id"] == TASK_ID and rs["task_digest"] == TASK_DIGEST
    assert rs["slot"] == {"form_id": "cards", "unit_id": "cards", "path": "units.cards", "template_id": "tmpl_cards_start"}
    assert [i["id"] for i in rs["items"]] == ["rd_input_0", "rd_context_0", "rd_agent_start", "rd_routes", "rd_slot_guide"]
    assert [i["id"] for i in rs["optional"]] == ["rd_brief_template"]
    assert rs["matched_routes"] == ["slot_cards_base"]
    assert rs["needs"]["task_kind"] == "slot_task" and rs["needs"]["include_optional"] is True
    assert rs["route_index"]["id"] == "default" and len(rs["route_index"]["digest"]) == 64
    # NOT whole repo: unrelated files/routes weren't pulled in; also add junk files and confirm unchanged
    picked = {i["path"] for i in rs["items"] + rs["optional"]}
    assert "guides/not_present_for_cards.md" not in picked
    assert len(picked) == 6 and len(all_files) > len(picked)
    for p in ("docs/agent/AI_ROUTING.md", "unrelated/README.md", "unrelated/data.csv"):
        (root / p).parent.mkdir(parents=True, exist_ok=True); (root / p).write_text("junk", encoding="utf-8")
    rs_junk = _build(core, root)
    assert rs_junk["reading_set_digest"] == rs["reading_set_digest"]
    assert [i["id"] for i in rs_junk["items"]] == [i["id"] for i in rs["items"]]
    # per-item fields + why maps need -> item
    by = {i["id"]: i for i in rs["items"] + rs["optional"]}
    assert by["rd_input_0"]["kind"] == "document" and by["rd_input_0"]["role"] == "input" and by["rd_input_0"]["source"] == "task.input_refs[0]"
    assert by["rd_input_0"]["why"].startswith("need:task.input_refs[0]") and "inputs/metrics.md" in by["rd_input_0"]["why"]
    assert by["rd_context_0"]["role"] == "context" and by["rd_context_0"]["why"].startswith("need:task.context_refs[0]")
    assert by["rd_agent_start"]["source"].startswith("reading-index:default:route:slot_cards_base")
    assert "need:route slot_cards_base" in by["rd_agent_start"]["why"] and "role=guide" in by["rd_agent_start"]["why"]
    assert by["rd_brief_template"]["required"] is False and "optional" not in by["rd_brief_template"]["why"]
    for it in rs["items"]:
        assert it["required"] is True and it["kind"] in ("document", "asset", "constraint", "evidence")
        assert it["digest"] == hashlib.sha256((root / it["path"]).read_bytes()).hexdigest()
        assert it["tokens"] == (len((root / it["path"]).read_text(encoding="utf-8")) + 3) // 4
        assert it["why"] and it["source"]
    te = rs["token_estimate"]
    assert te == {"method": "nf-char-ceil-div4", "version": "1",
                  "required": sum(i["tokens"] for i in rs["items"]),
                  "optional": sum(i["tokens"] for i in rs["optional"]),
                  "total": sum(i["tokens"] for i in rs["items"] + rs["optional"])}
    # non-file refs are skipped, not pretended text
    sk = {(s["field"], s["reason"]) for s in rs["skipped"]}
    assert ("input_refs[1]", "non_file_ref_kind") in sk and ("context_refs[1]", "non_file_ref_kind") in sk
    # digest/id reproducible by Python
    assert rs["reading_set_digest"] == _set_digest(rs) and rs["id"] == "rd_" + rs["reading_set_digest"][:16]
    # needs.capabilities route adds citation rule (second task with provider_needs citations)
    rs2 = _build(core, root, task_id=TASK2_ID, needs={"capabilities": ["citations"]})
    assert rs2["matched_routes"] == ["slot_cards_base", "slot_cards_citations"]
    assert "rd_cite_rule" in [i["id"] for i in rs2["items"]]
    assert rs2["needs"]["capabilities"] == ["citations"]
    # route_ids filters + include_optional=false
    rs3 = _build(core, root, needs={"route_ids": ["slot_cards_base"], "include_optional": False})
    assert rs3["matched_routes"] == ["slot_cards_base"]
    assert rs3["optional"] == [] and any(s["reason"] == "optional_not_requested" for s in rs3["skipped"])
    assert rs3["reading_set_digest"] != rs["reading_set_digest"]
    # unknown route ids rejected
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "needs": {"route_ids": ["nope"]}})
    assert e["error"]["code"] == "NF-RDS-018"


# ---------------------------------------------------------------- 4 deterministic

def test_03_deterministic_same_digest_across_roots_and_at_by_excluded(core: Path, tmp_path: Path):
    ra, rb = _fresh_root(tmp_path, "root_a"), _fresh_root(tmp_path, "root_b")
    a = _build(core, ra, at=AT)
    b = _build(core, rb, at=AT3, by="other", task_id=TASK_ID)
    assert a["reading_set_digest"] == b["reading_set_digest"] == _set_digest(a)
    assert a["id"] == b["id"]
    assert {k: v for k, v in a.items() if k not in ("at", "by")} == {k: v for k, v in b.items() if k not in ("at", "by")}
    c = _build(core, ra, at=AT3, by="other")
    assert c["reading_set_digest"] == a["reading_set_digest"] and c["id"] == a["id"]
    # repeat with identical at -> exact same bytes/doc
    aa = _build(core, ra, at=AT); bb = _build(core, ra, at=AT)
    assert _canon(aa) == _canon(bb)
    # different needs/index policy -> different digest
    d = _build(core, ra, needs={"include_optional": False})
    assert d["reading_set_digest"] != a["reading_set_digest"]
    # file content change -> item digest + reading_set_digest change (and old set later stale)
    (ra / "guides" / "slot_task.md").write_text("# changed guide\n", encoding="utf-8")
    e = _build(core, ra, at=AT)
    assert e["reading_set_digest"] != a["reading_set_digest"]
    old = {i["id"]: i for i in a["items"]}["rd_slot_guide"]["digest"]
    new = {i["id"]: i for i in e["items"]}["rd_slot_guide"]["digest"]
    assert old != new


# ---------------------------------------------------------------- 5-6 build fail-closed / optional / filters

def test_04_build_fail_closed_missing_stale_duplicate_unsafe_empty_and_optional(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    # missing required file -> NF-RDS-020
    p = root / "guides" / "slot_task.md"; orig = p.read_bytes(); p.unlink()
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID}); assert e["error"]["code"] == "NF-RDS-020"
    assert "slot_task.md" in e["error"]["message"]; p.write_bytes(orig)
    # task ref digest stale -> NF-RDS-022
    p = root / "inputs" / "metrics.md"; orig = p.read_bytes(); p.write_bytes(orig + b"\nchanged\n")
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID}); assert e["error"]["code"] == "NF-RDS-003"  # V6-45 task show catches stale ref first (NF-STASK-014) -> fail-closed
    p.write_bytes(orig)
    # optional missing -> build succeeds, optional skipped
    p = root / "assets" / "brief_template.md"; orig = p.read_bytes(); p.unlink()
    rs = _build(core, root)
    assert rs["optional"] == [] and any(s.get("id") == "rd_brief_template" and s["reason"] == "optional_missing" for s in rs["skipped"])
    p.write_bytes(orig)
    # unsafe ../ path in routine -> NF-RDS-016; absolute path -> schema 017; empty when -> 017
    idx = _index(); idx["routes"][0]["items"][0]["path"] = "../outside.md"
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index": idx}); assert e["error"]["code"] == "NF-RDS-016"
    idx = _index(); idx["routes"][0]["items"][0]["path"] = "/abs/outside.md"
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index": idx}); assert e["error"]["code"] == "NF-RDS-017"
    idx = _index(); idx["routes"][0]["when"] = {}
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index": idx}); assert e["error"]["code"] == "NF-RDS-017"
    # duplicate item id different definitions in index -> 017; duplicate id colliding with task item -> 014
    idx = _index(); idx["routes"][0]["items"][1]["id"] = idx["routes"][0]["items"][0]["id"]; idx["routes"][0]["items"][1]["path"] = "guides/citations.md"
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index": idx}); assert e["error"]["code"] == "NF-RDS-017"
    idx = _index(); idx["routes"][0]["items"][0]["id"] = "rd_input_0"; idx["routes"][0]["items"][0]["path"] = "guides/citations.md"
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index": idx}); assert e["error"]["code"] == "NF-RDS-014"
    # same path with different ids across two matched routes -> 015
    idx = _index(); idx["routes"].append({"id": "slot_cards_dup_path", "when": {"task_kind": "slot_task", "form_id": "cards"},
                                          "items": [{"id": "rd_agent_start_dup", "kind": "document", "path": "docs/agent/AGENT_START.md", "role": "guide", "required": True}]})
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index": idx}); assert e["error"]["code"] == "NF-RDS-015"
    # unknown route_ids; missing explicit index_path -> 018 / 025
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "needs": {"route_ids": ["nope"]}}); assert e["error"]["code"] == "NF-RDS-018"
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index_path": "missing-index.json"}); assert e["error"]["code"] == "NF-RDS-025"
    # empty required set: task with only non-file refs + index with only optional item -> 024
    t0 = _task_without_file_refs(root)
    idx = {"schema": "nf-reading-route-index/1", "id": "opt_only", "routes": [{"id": "only_optional", "when": {"task_kind": "slot_task"},
            "items": [{"id": "rd_opt_only", "kind": "document", "path": "guides/slot_task.md", "role": "guide", "required": False}]}]}
    e = _err(core, "reading-set-build", {"root": str(root), "task": t0, "index": idx}); assert e["error"]["code"] == "NF-RDS-024"
    # invalid index schema (extra field in when) -> 017
    idx = _index(); idx["routes"][0]["when"]["bogus"] = 1
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index": idx}); assert e["error"]["code"] == "NF-RDS-017"
    # index_path insecure -> 016
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index_path": "../reading-index.json"}); assert e["error"]["code"] == "NF-RDS-016"
    # inline valid index works same digest as root file index
    assert _build(core, root, index=_index())["reading_set_digest"] == _build(core, root)["reading_set_digest"]


# ---------------------------------------------------------------- 7 gate

def test_05_gate_blocks_missing_stale_unreadable_unattached_invalid_and_passes(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    rs = _build(core, root)
    # before any attachment or save: task-mode gate blocked (missing read set), set-id gate blocked not found
    g = _gate(core, root, task_id=TASK_ID); _js("nf-reading-set-gate", g)
    assert g["allowed"] is False and g["status"] == "blocked" and g["reason"] == "no_reading_set"
    assert g["missing"] and g["missing"][0]["reason"] == "no_reading_set" and g["missing"][0]["fix"]
    assert any(i["code"] == "NF-RDS-055" for i in g["issues"]) and g["fix"]
    assert g["gate_digest"] == _dg({k: v for k, v in g.items() if k != "gate_digest"})
    g0 = _gate(core, root, reading_set_id=rs["id"])
    assert g0["allowed"] is False and g0["reason"] == "reading_set_not_found"
    _save(core, root, rs); _attach(core, root, TASK_ID, rs["id"])
    # all pass -> allowed
    g = _gate(core, root, task_id=TASK_ID); _js("nf-reading-set-gate", g)
    assert g["allowed"] is True and g["status"] == "allowed" and g["reason"] == "allowed" and g["fix"] == ""
    assert g["missing"] == [] and g["issues"] == []
    assert g["source"] == "task" and g["task_id"] == TASK_ID and g["reading_set_id"] == rs["id"]
    assert g["counts"] == {"required": 5, "required_ok": 5, "required_bad": 0, "optional": 1, "optional_ok": 1, "optional_bad": 0}
    assert all(i["status"] == "ok" for i in g["items"]) and all(i["actual_digest"] == i["recorded_digest"] for i in g["items"])
    assert g["gate_digest"] == _dg({k: v for k, v in g.items() if k != "gate_digest"})
    gi = _gate(core, root, reading_set=rs); assert gi["allowed"] is True and gi["source"] == "inline"
    gs = _gate(core, root, reading_set_id=rs["id"]); assert gs["allowed"] is True and gs["source"] == "stored"
    # missing required -> blocked + missing path/fix + NF-RDS-050
    brief = root / "inputs" / "brief.md"; brief_orig = brief.read_bytes(); brief.unlink()
    g = _gate(core, root, task_id=TASK_ID)
    assert g["allowed"] is False and g["status"] == "blocked" and g["reason"] == "missing_file"
    m = g["missing"][0]; assert m["path"] == "inputs/brief.md" and m["reason"] == "missing_file" and m["fix"] and m["id"] == "rd_context_0"
    assert any(i["code"] == "NF-RDS-050" and i.get("item_id") == "rd_context_0" for i in g["issues"])
    assert any(i["status"] == "missing" for i in g["items"]) and g["counts"]["required_bad"] == 1
    assert g["gate_digest"] == _dg({k: v for k, v in g.items() if k != "gate_digest"})
    brief.write_bytes(brief_orig)
    assert _gate(core, root, task_id=TASK_ID)["allowed"] is True
    # stale (file changed) -> blocked + digest mismatch + NF-RDS-051
    guide = root / "guides" / "slot_task.md"; guide_orig = guide.read_bytes(); guide.write_bytes(guide_orig + b"\nchanged\n")
    g = _gate(core, root, task_id=TASK_ID)
    assert g["allowed"] is False and g["reason"] == "digest_mismatch"
    assert any(m["path"] == "guides/slot_task.md" and m["reason"] == "digest_mismatch" for m in g["missing"])
    assert any(i["code"] == "NF-RDS-051" for i in g["issues"])
    stale_item = next(i for i in g["items"] if i["path"] == "guides/slot_task.md")
    assert stale_item["status"] == "stale" and stale_item["actual_digest"] != stale_item["recorded_digest"]
    guide.write_bytes(guide_orig)
    # unreadable required (replace file with a directory) -> blocked + NF-RDS-052
    metrics = root / "inputs" / "metrics.md"; metrics_orig = metrics.read_bytes(); metrics.unlink(); metrics.mkdir()
    try:
        g = _gate(core, root, task_id=TASK_ID)
        assert g["allowed"] is False
        assert any(i["code"] == "NF-RDS-052" for i in g["issues"]), g["issues"]
        assert next(i for i in g["items"] if i["path"] == "inputs/metrics.md")["status"] == "unreadable"
    finally:
        metrics.rmdir(); metrics.write_bytes(metrics_orig)
    # optional missing does not block
    opt = root / "assets" / "brief_template.md"; opt_orig = opt.read_bytes(); opt.unlink()
    g = _gate(core, root, task_id=TASK_ID)
    assert g["allowed"] is True and g["counts"]["optional_bad"] == 1 and g["counts"]["required_bad"] == 0
    assert g["optional"][0]["status"] == "missing"
    opt.write_bytes(opt_orig)
    # tampered stored set -> invalid_reading_set blocked NF-RDS-031
    sp = root / "reading-sets" / f"{rs['id']}.json"; saved_orig = sp.read_text(encoding="utf-8")
    bad = json.loads(saved_orig); bad["items"][0]["why"] = "tampered"; sp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    g = _gate(core, root, reading_set_id=rs["id"])
    assert g["allowed"] is False and g["reason"] == "invalid_reading_set"
    assert any(i["code"] == "NF-RDS-031" for i in g["issues"]) and g["missing"][0]["fix"]
    sp.write_text(saved_orig, encoding="utf-8")
    assert _gate(core, root, task_id=TASK_ID)["allowed"] is True
    # task changed -> task_mismatch blocked NF-RDS-057
    tp = root / "slot-tasks" / f"{TASK_ID}.json"; task_orig = tp.read_text(encoding="utf-8")
    tv = json.loads(task_orig); tv["task_digest"] = "0" * 64; tp.write_text(json.dumps(tv, ensure_ascii=False), encoding="utf-8")
    g = _gate(core, root, task_id=TASK_ID)
    assert g["allowed"] is False and g["reason"] == "task_mismatch"
    assert any(i["code"] == "NF-RDS-057" for i in g["issues"])
    tp.write_text(task_orig, encoding="utf-8")
    # attachment tampered -> invalid_attachment blocked NF-RDS-056
    ap = root / "reading-set-attachments" / f"{TASK_ID}.json"; att_orig = ap.read_text(encoding="utf-8")
    av = json.loads(att_orig); av["task_digest"] = "1" * 64; ap.write_text(json.dumps(av, ensure_ascii=False), encoding="utf-8")
    g = _gate(core, root, task_id=TASK_ID)
    assert g["allowed"] is False and g["reason"] == "invalid_attachment"
    assert any(i["code"] == "NF-RDS-056" for i in g["issues"])
    ap.write_text(att_orig, encoding="utf-8")
    # attached set file missing -> blocked missing_reading_set NF-RDS-055
    sp.unlink()
    g = _gate(core, root, task_id=TASK_ID)
    assert g["allowed"] is False and g["reason"] == "missing_reading_set" and any(i["code"] == "NF-RDS-055" for i in g["issues"])
    # restore set and gate passes again
    sp.write_text(saved_orig, encoding="utf-8")
    assert _gate(core, root, task_id=TASK_ID)["allowed"] is True


# ---------------------------------------------------------------- 8 verify/show/list tamper

def test_06_verify_show_list_tamper_duplicates_required_token_issues(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    rs = _build(core, root)
    v = _ok(core, "reading-set-verify", {"reading_set": rs}); _js("nf-reading-set-verify", v)
    assert v["ok"] is True and v["source"] == "inline" and v["issues"] == []
    assert v["reading_set_id"] == rs["id"] and v["reading_set_digest"] == rs["reading_set_digest"]
    assert v["recomputed_digest"] == _set_digest(rs)
    assert v["verify_digest"] == _dg({k: x for k, x in v.items() if k != "verify_digest"})
    # tamper a field -> digest + id mismatch issues, ok false
    bad = copy.deepcopy(rs); bad["items"][0]["why"] = "tampered"
    vb = _ok(core, "reading-set-verify", {"reading_set": bad})
    assert vb["ok"] is False and {i["code"] for i in vb["issues"]} >= {"NF-RDS-031"}
    # schema invalid -> 030
    bad2 = copy.deepcopy(rs); del bad2["reading_set_digest"]
    vs = _ok(core, "reading-set-verify", {"reading_set": bad2})
    assert vs["ok"] is False and any(i["code"] == "NF-RDS-030" for i in vs["issues"])
    # duplicate item id across items/optional (with recomputed digest to reach structural check)
    dup = copy.deepcopy(rs); dup["optional"][0]["id"] = dup["items"][0]["id"]
    d = _set_digest(dup); dup["reading_set_digest"] = d; dup["id"] = "rd_" + d[:16]
    vd = _ok(core, "reading-set-verify", {"reading_set": dup})
    assert vd["ok"] is False and any(i["code"] == "NF-RDS-032" for i in vd["issues"])
    # required flag wrong
    rq = copy.deepcopy(rs); rq["items"][0]["required"] = False
    d = _set_digest(rq); rq["reading_set_digest"] = d; rq["id"] = "rd_" + d[:16]
    vr = _ok(core, "reading-set-verify", {"reading_set": rq})
    assert any(i["code"] == "NF-RDS-032" and "required" in i["message"] for i in vr["issues"])
    # token estimate mismatch
    tk = copy.deepcopy(rs); tk["token_estimate"]["required"] += 1; tk["token_estimate"]["total"] += 1
    d = _set_digest(tk); tk["reading_set_digest"] = d; tk["id"] = "rd_" + d[:16]
    vt = _ok(core, "reading-set-verify", {"reading_set": tk})
    assert any(i["code"] == "NF-RDS-033" for i in vt["issues"])
    # store then tamper: show refuses, verify stored ok=false, list puts invalid
    _save(core, root, rs)
    sp = root / "reading-sets" / f"{rs['id']}.json"
    v_stored = _ok(core, "reading-set-verify", {"root": str(root), "reading_set_id": rs["id"]})
    assert v_stored["ok"] is True and v_stored["source"] == "stored"
    assert _ok(core, "reading-set-show", {"root": str(root), "reading_set_id": rs["id"]}) == rs
    orig = sp.read_text(encoding="utf-8"); bad = json.loads(orig); bad["items"][1]["path"] = "inputs/other.md"; bad["items"][1]["digest"] = "0" * 64
    sp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    vs2 = _ok(core, "reading-set-verify", {"root": str(root), "reading_set_id": rs["id"]})
    assert vs2["ok"] is False and any(i["code"] == "NF-RDS-031" for i in vs2["issues"])
    e = _err(core, "reading-set-show", {"root": str(root), "reading_set_id": rs["id"]}); assert e["error"]["code"] == "NF-RDS-040"
    lst = _ok(core, "reading-set-list", {"root": str(root)})
    assert lst["count"] == 0 and len(lst["invalid"]) == 1 and lst["invalid"][0]["code"] == "NF-RDS-031"
    # corrupt JSON file also invalid (not silently skipped)
    sp.write_text("{not json", encoding="utf-8")
    lst2 = _ok(core, "reading-set-list", {"root": str(root)})
    assert lst2["count"] == 0 and len(lst2["invalid"]) == 1 and lst2["invalid"][0]["code"] == "NF-RDS-040"
    # restore, rename/move detection
    sp.write_text(orig, encoding="utf-8")
    assert _ok(core, "reading-set-list", {"root": str(root)})["count"] == 1
    other = root / "reading-sets" / "rd_0000000000000000.json"; sp.rename(other)
    lst3 = _ok(core, "reading-set-list", {"root": str(root)})
    assert lst3["count"] == 0 and lst3["invalid"][0]["code"] == "NF-RDS-031"
    e = _err(core, "reading-set-show", {"root": str(root), "reading_set_id": "rd_0000000000000000"}); assert e["error"]["code"] == "NF-RDS-040"
    other.unlink()
    e = _err(core, "reading-set-show", {"root": str(root), "reading_set_id": rs["id"]}); assert e["error"]["code"] == "NF-RDS-004"


# ---------------------------------------------------------------- 9 citations

def test_07_citations_only_read_set_item_ids_cited_unused_and_cli(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    rs = _build(core, root); _save(core, root, rs)
    ids = [i["id"] for i in rs["items"]]
    opt_ids = [i["id"] for i in rs["optional"]]
    out = {"text": "V6-54 fixture output", "citations": ["rd_agent_start", "rd_context_0", "rd_agent_start"]}
    c = _ok(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"], "output": out}); _js("nf-reading-set-cites", c)
    assert c["ok"] is True and c["issues"] == []
    assert c["cited"] == ["rd_agent_start", "rd_context_0"]
    assert c["unused"] == [i for i in ids + opt_ids if i not in c["cited"]]
    assert c["output_digest"] == _dg(out)
    assert c["counts"]["citations"] == 3 and c["counts"]["valid"] == 3 and c["counts"]["distinct_cited"] == 2 and c["counts"]["invalid"] == 0
    by = {x["item_id"]: x for x in c["by_item"]}
    assert by["rd_agent_start"]["count"] == 2 and by["rd_agent_start"]["cited"] is True and by["rd_agent_start"]["listed"] == "items"
    assert by["rd_input_0"]["count"] == 0 and by["rd_input_0"]["cited"] is False
    assert c["cites_digest"] == _dg({k: v for k, v in c.items() if k != "cites_digest"})
    # optional item is part of read set and may be cited
    c_opt = _ok(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"], "citations": [opt_ids[0]]})
    assert c_opt["ok"] is True and c_opt["cited"] == [opt_ids[0]]
    # object citations accepted
    c_obj = _ok(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"], "citations": [{"item_id": "rd_input_0", "quote": "x"}]})
    assert c_obj["ok"] is True and c_obj["cited"] == ["rd_input_0"]
    # unknown item -> NF-RDS-045; skipped source -> NF-RDS-046 (not_included)
    c_bad = _ok(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"],
                                           "citations": ["rd_nope", "cards", "rd_agent_start"]})
    assert c_bad["ok"] is False and c_bad["cited"] == ["rd_agent_start"]
    statuses = {x["item_id"]: x["status"] for x in c_bad["citations"]}
    assert statuses == {"rd_nope": "unknown", "cards": "not_included", "rd_agent_start": "valid"}
    codes = [i["code"] for i in c_bad["issues"]]
    assert codes == ["NF-RDS-045", "NF-RDS-046"]
    assert c_bad["counts"]["unknown"] == 1 and c_bad["counts"]["not_included"] == 1 and c_bad["counts"]["invalid"] == 2
    assert c_bad["unused"] == [i for i in ids + opt_ids if i != "rd_agent_start"]
    # empty citations legal, all unused; output without citations legal
    c_empty = _ok(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"], "citations": []})
    assert c_empty["ok"] is True and c_empty["cited"] == [] and c_empty["unused"] == ids + opt_ids
    c_noc = _ok(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"], "output": {"text": "no citations"}})
    assert c_noc["ok"] is True and c_noc["cited"] == []
    # invalid citations request -> 044
    e = _err(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"], "output": {"citations": "rd_agent_start"}})
    assert e["error"]["code"] == "NF-RDS-044"
    e = _err(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"], "citations": [{"quote": "x"}]})
    assert e["error"]["code"] == "NF-RDS-044"
    # tampered set refuses cites validation
    sp = root / "reading-sets" / f"{rs['id']}.json"; orig = sp.read_text(encoding="utf-8")
    bad = json.loads(orig); bad["items"][0]["why"] = "tampered"; sp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "reading-set-cites", {"root": str(root), "reading_set_id": rs["id"], "citations": ["rd_agent_start"]})
    assert e["error"]["code"] == "NF-RDS-040"
    sp.write_text(orig, encoding="utf-8")
    # CLI parity + non-zero exit on invalid citations
    of = tmp_path / "out.json"; of.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    env = run_cli("--json", "reading-set", "cites", "--root", str(root), "--set-id", rs["id"], "--output-file", str(of))
    assert env.returncode == 0 and env.json()["result"]["cited"] == ["rd_agent_start", "rd_context_0"]
    badf = tmp_path / "bad_out.json"; badf.write_text(json.dumps({"citations": ["rd_nope"]}, ensure_ascii=False), encoding="utf-8")
    b = run_cli("--json", "reading-set", "cites", "--root", str(root), "--set-id", rs["id"], "--output-file", str(badf))
    assert b.returncode == 1
    be = b.envelope()
    assert be["error"]["code"] == "NF-RDS-045" and be["result"]["ok"] is False and be["result"]["cited"] == []


# ---------------------------------------------------------------- 10 save / attach / write gate

def test_08_save_attach_immutable_idempotent_replace_tamper_and_write_gate(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    rs = _build(core, root)
    # write gate: missing confirm / empty reason -> NF-RDS-012/013 zero write
    e = _err(core, "reading-set-save", {"root": str(root), "reading_set": rs, "confirm": False, "reason": "r"}); assert e["error"]["code"] == "NF-RDS-012"
    e = _err(core, "reading-set-save", {"root": str(root), "reading_set": rs, "confirm": True, "reason": "  "}); assert e["error"]["code"] == "NF-RDS-013"
    assert not (root / "reading-sets").exists()
    s = _save(core, root, rs); _js("nf-reading-set-operation", s)
    assert s["action"] == "save" and s["already"] is False and s["changed"] is True and s["confirm"] is True
    assert s["reading_set_id"] == rs["id"] and s["reading_set_digest"] == rs["reading_set_digest"]
    assert s["path"] == f"reading-sets/{rs['id']}.json"
    assert s["receipt_digest"] == _dg({k: v for k, v in s.items() if k != "receipt_digest"})
    sp = root / "reading-sets" / f"{rs['id']}.json"
    assert json.loads(sp.read_text(encoding="utf-8")) == rs
    s2 = _save(core, root, rs)
    assert s2["already"] is True and s2["changed"] is False
    # invalid set -> 042; tampered existing -> 043 refuse overwrite
    bad = copy.deepcopy(rs); bad["items"][0]["why"] = "x"
    e = _err(core, "reading-set-save", {"root": str(root), "reading_set": bad, "confirm": True, "reason": "bad"}); assert e["error"]["code"] == "NF-RDS-042"
    orig = sp.read_text(encoding="utf-8"); tv = json.loads(orig); tv["items"][0]["why"] = "tampered"; sp.write_text(json.dumps(tv, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "reading-set-save", {"root": str(root), "reading_set": rs, "confirm": True, "reason": "r"}); assert e["error"]["code"] == "NF-RDS-043"
    sp.write_text(orig, encoding="utf-8")
    # attach write gate, missing set, wrong task -> zero write / 042
    e = _err(core, "reading-set-attach", {"root": str(root), "task_id": TASK_ID, "reading_set_id": rs["id"], "confirm": False, "reason": "r"}); assert e["error"]["code"] == "NF-RDS-012"
    e = _err(core, "reading-set-attach", {"root": str(root), "task_id": TASK_ID, "reading_set_id": rs["id"], "confirm": True, "reason": ""}); assert e["error"]["code"] == "NF-RDS-013"
    assert not (root / "reading-set-attachments").exists()
    e = _err(core, "reading-set-attach", {"root": str(root), "task_id": TASK_ID, "reading_set_id": "rd_0000000000000000", "confirm": True, "reason": "r"}); assert e["error"]["code"] == "NF-RDS-004"
    rs2 = _build(core, root, task_id=TASK2_ID); _save(core, root, rs2)
    e = _err(core, "reading-set-attach", {"root": str(root), "task_id": TASK_ID, "reading_set_id": rs2["id"], "confirm": True, "reason": "r"}); assert e["error"]["code"] == "NF-RDS-042"
    a = _attach(core, root, TASK_ID, rs["id"]); _js("nf-reading-set-operation", a)
    assert a["action"] == "attach" and a["already"] is False and a["changed"] is True
    assert a["attachment_path"] == f"reading-set-attachments/{TASK_ID}.json" and a["attachment_digest"]
    assert a["previous_reading_set_id"] is None
    rec = json.loads((root / "reading-set-attachments" / f"{TASK_ID}.json").read_text(encoding="utf-8")); _js("nf-reading-set-attachment", rec)
    assert rec["reading_set_id"] == rs["id"] and rec["task_digest"] == TASK_DIGEST
    assert rec["attachment_digest"] == _dg({k: v for k, v in rec.items() if k != "attachment_digest"})
    a2 = _attach(core, root, TASK_ID, rs["id"])
    assert a2["already"] is True and a2["changed"] is False
    # switch to another reading set for same task (needs capabilities route) -> changed + previous
    rs_alt = _build(core, root, needs={"capabilities": ["citations"]})
    assert rs_alt["id"] != rs["id"]; _save(core, root, rs_alt)
    a3 = _attach(core, root, TASK_ID, rs_alt["id"], at=AT3)
    assert a3["already"] is False and a3["changed"] is True and a3["previous_reading_set_id"] == rs["id"]
    rec2 = json.loads((root / "reading-set-attachments" / f"{TASK_ID}.json").read_text(encoding="utf-8"))
    assert rec2["reading_set_id"] == rs_alt["id"] and rec2["previous_reading_set_id"] == rs["id"]
    assert _gate(core, root, task_id=TASK_ID)["reading_set_id"] == rs_alt["id"]
    # tampered attachment -> gate invalid_attachment and attach refuses 041 (no silent overwrite)
    ap = root / "reading-set-attachments" / f"{TASK_ID}.json"; att_orig = ap.read_text(encoding="utf-8")
    av = json.loads(att_orig); av["reason"] = "tampered"; ap.write_text(json.dumps(av, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "reading-set-attach", {"root": str(root), "task_id": TASK_ID, "reading_set_id": rs["id"], "confirm": True, "reason": "r"}); assert e["error"]["code"] == "NF-RDS-041"
    assert _gate(core, root, task_id=TASK_ID)["reason"] == "invalid_attachment"
    ap.write_text(att_orig, encoding="utf-8")
    # show missing and ID validation
    e = _err(core, "reading-set-show", {"root": str(root), "reading_set_id": "bad"}); assert e["error"]["code"] == "NF-RDS-001"
    e = _err(core, "reading-set-show", {"root": str(root), "reading_set_id": "rd_1111111111111111"}); assert e["error"]["code"] == "NF-RDS-004"
    # CLI write gate exits 3 on missing confirm, zero write in fresh root
    root2 = _fresh_root(tmp_path, "root_cli")
    setf = tmp_path / "set_for_cli.json"; setf.write_text(json.dumps(_build(core, root2), ensure_ascii=False), encoding="utf-8")
    env = run_cli("--json", "reading-set", "save", "--root", str(root2), "--set-file", str(setf), "--reason", "r")
    assert env.returncode == 3 and env.envelope()["error"]["code"] == "NF-RDS-012"
    assert not (root2 / "reading-sets").exists()


# ---------------------------------------------------------------- 11 CLI parity + human output

def test_09_cli_parity_human_outputs_and_exit_codes(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    rs = _build(core, root)
    # CLI build same as core (same at/by)
    env = run_cli("--json", "reading-set", "build", "--root", str(root), "--task-id", TASK_ID, "--at", AT, "--by", "tester")
    assert env.returncode == 0
    cb = env.envelope()["result"]
    assert cb == rs
    human = run_cli("reading-set", "build", "--root", str(root), "--task-id", TASK_ID, "--at", AT, "--by", "tester")
    assert human.returncode == 0 and "已生成最小读集" in human.stdout and "why:" in human.stdout and "rd_agent_start" in human.stdout
    # save via stdin set-file
    ep = run_cli("--json", "reading-set", "save", "--root", str(root), "--set-file", "-", "--confirm", "--reason", "cli save", "--by", "tester", "--at", AT2,
                 stdin=json.dumps(rs, ensure_ascii=False).encode("utf-8"))
    assert ep.returncode == 0
    saved = ep.envelope()["result"]; _js("nf-reading-set-operation", saved)
    assert saved["action"] == "save" and saved["already"] is False
    # attach
    aa = run_cli("--json", "reading-set", "attach", "--root", str(root), "--task-id", TASK_ID, "--set-id", rs["id"], "--confirm", "--reason", "cli attach", "--by", "tester", "--at", AT2)
    assert aa.returncode == 0 and aa.envelope()["result"]["action"] == "attach"
    # gate allowed exit 0; same as core
    g = run_cli("--json", "reading-set", "gate", "--root", str(root), "--task-id", TASK_ID)
    assert g.returncode == 0 and g.envelope()["result"]["allowed"] is True
    assert g.envelope()["result"] == _gate(core, root, task_id=TASK_ID)
    gh = run_cli("reading-set", "gate", "--root", str(root), "--task-id", TASK_ID)
    assert gh.returncode == 0 and "allowed=True" in gh.stdout and "gate_digest=" in gh.stdout
    # show / list / verify via CLI
    assert run_cli("--json", "reading-set", "show", "--root", str(root), "--set-id", rs["id"]).envelope()["result"] == rs
    vl = run_cli("--json", "reading-set", "list", "--root", str(root)).envelope()["result"]
    assert vl["count"] == 1 and vl["sets"][0]["id"] == rs["id"]
    vv = run_cli("--json", "reading-set", "verify", "--root", str(root), "--set-id", rs["id"]).envelope()["result"]
    assert vv["ok"] is True
    # blocked gate: missing file -> CLI exit 1, envelope error code NF-RDS-050, result.allowed=false + missing/fix
    brief = root / "inputs" / "brief.md"; orig = brief.read_bytes(); brief.unlink()
    bg = run_cli("--json", "reading-set", "gate", "--root", str(root), "--task-id", TASK_ID)
    assert bg.returncode == 1
    be = bg.envelope()
    assert be["error"]["code"] == "NF-RDS-050" and be["result"]["allowed"] is False and be["result"]["missing"][0]["fix"]
    bgh = run_cli("reading-set", "gate", "--root", str(root), "--task-id", TASK_ID)
    assert bgh.returncode == 1 and "blocked" in bgh.stdout
    brief.write_bytes(orig)
    # unattached task CLI gate exit 1 NF-RDS-055
    root2 = _fresh_root(tmp_path, "root_unattached")
    ug = run_cli("--json", "reading-set", "gate", "--root", str(root2), "--task-id", TASK_ID)
    assert ug.returncode == 1 and ug.envelope()["error"]["code"] == "NF-RDS-055"
    # verify ok=false still exit 0 + issues
    badf = tmp_path / "bad_set.json"; bad = copy.deepcopy(rs); bad["items"][0]["why"] = "tampered"; badf.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    vb = run_cli("--json", "reading-set", "verify", "--set-file", str(badf))
    assert vb.returncode == 0 and vb.envelope()["result"]["ok"] is False and vb.envelope()["result"]["issues"]
    # human cites output includes cited/unused
    of = tmp_path / "out_cli.json"; of.write_text(json.dumps({"citations": ["rd_agent_start"]}, ensure_ascii=False), encoding="utf-8")
    ch = run_cli("reading-set", "cites", "--root", str(root), "--set-id", rs["id"], "--output-file", str(of))
    assert ch.returncode == 0 and "cited=['rd_agent_start']" in ch.stdout and "unused=" in ch.stdout


# ---------------------------------------------------------------- 12 V6-51 minimal wiring

def _context(core: Path, root: Path, call_id: str = "call_v654", task_id: str = TASK_ID, at: str = AT) -> dict:
    return _ok(core, "context-assemble", {"root": str(root), "call_id": call_id, "task_id": task_id,
                                          "refs": REFS, "token_budget": 6000, "at": at, "by": "tester"})


def _local_cfg() -> dict:
    return {"schema": "nf-local-provider/1", "id": "local_stub", "name": "本地 stub（fixture）", "mode": "command",
            "command": "python", "args": [str(STUB), "--mode", "ok"], "model": "fixture-stub",
            "timeout_ms": 5000, "env_allowlist": [], "network_policy": "local_only", "provider_card_id": "local_fixture"}


def _local_run(core: Path, root: Path, **over) -> dict:
    req = {"root": str(root), "provider_id": "local_stub", "task_id": TASK_ID, "call_id": "call_v654", "confirm": True,
           "reason": "v6-54 local run", "by": "tester", "at": AT3}
    req.update(over)
    return _call(core, "local-model-run", req)


def test_10_local_model_run_minimal_gate_wiring(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    _ok(core, "local-provider-save", {"root": str(root), "config": _local_cfg(), "confirm": True, "reason": "v6-54 test", "by": "tester", "at": AT})
    _context(core, root)
    # legacy path: no reading set attached and no reading_set_id → old V6-51 behaviour unchanged (no reading set fields)
    env = _local_run(core, root)
    assert env["exit"] == 0 and env["ok"] is True, env.get("error")
    legacy = env["result"]
    assert legacy["schema"] == "nf-local-run/1" and legacy["status"] == "accepted"
    assert "reading_set_id" not in legacy and "reading_set_digest" not in legacy
    assert _ok(core, "local-model-verify", {"root": str(root), "run_id": legacy["run_id"]})["ok"] is True
    runs_dir = root / "local-runs"; n0 = len(list(runs_dir.glob("*.json")))
    # attach read set → run now requires gate to pass; allowed run records reading_set_id/digest
    rs = _build(core, root); _save(core, root, rs); _attach(core, root, TASK_ID, rs["id"])
    env = _local_run(core, root, at="2026-12-18T05:58:00+08:00")
    assert env["exit"] == 0 and env["ok"] is True, env.get("error")
    run = env["result"]; _js("nf-local-run", run)
    assert run["reading_set_id"] == rs["id"] and run["reading_set_digest"] == rs["reading_set_digest"]
    assert run["run_digest"] == _dg({k: v for k, v in run.items() if k not in ("run_id", "run_digest", "duration_ms")})
    assert _ok(core, "local-model-verify", {"root": str(root), "run_id": run["run_id"]})["ok"] is True
    n1 = len(list(runs_dir.glob("*.json"))); assert n1 == n0 + 1
    # missing required route doc → reading-set gate blocked → NF-LMP-047 zero write, provider not called
    guide = root / "guides" / "slot_task.md"; gorig = guide.read_bytes(); guide.unlink()
    e = _err(core, "local-model-run", {"root": str(root), "provider_id": "local_stub", "task_id": TASK_ID, "call_id": "call_v654",
                                      "confirm": True, "reason": "must block", "by": "tester", "at": "2026-12-18T05:59:00+08:00"})
    assert e["error"]["code"] == "NF-LMP-047" and "missing_file" in e["error"]["message"] and e["error"]["fix"]
    assert len(list(runs_dir.glob("*.json"))) == n1
    guide.write_bytes(gorig)
    # stale required route doc → gate blocked NF-LMP-047 zero write
    routes_doc = root / "docs" / "agent" / "ROUTES.md"; rorig = routes_doc.read_bytes(); routes_doc.write_bytes(rorig + b"\nchanged\n")
    e = _err(core, "local-model-run", {"root": str(root), "provider_id": "local_stub", "task_id": TASK_ID, "call_id": "call_v654",
                                      "confirm": True, "reason": "must block stale", "by": "tester", "at": "2026-12-18T05:59:00+08:00"})
    assert e["error"]["code"] == "NF-LMP-047" and "digest_mismatch" in e["error"]["message"]
    assert len(list(runs_dir.glob("*.json"))) == n1
    routes_doc.write_bytes(rorig)
    # explicit reading_set_id of another task → NF-LMP-047 zero write
    rs2 = _build(core, root, task_id=TASK2_ID); _save(core, root, rs2)
    e = _err(core, "local-model-run", {"root": str(root), "provider_id": "local_stub", "task_id": TASK_ID, "call_id": "call_v654",
                                      "reading_set_id": rs2["id"], "confirm": True, "reason": "wrong set", "by": "tester", "at": "2026-12-18T05:59:00+08:00"})
    assert e["error"]["code"] == "NF-LMP-047"
    assert len(list(runs_dir.glob("*.json"))) == n1
    # explicit reading_set_id of same task (without attachment) passes gate and records it
    root_noatt = _fresh_root(tmp_path, "root_noatt")
    _ok(core, "local-provider-save", {"root": str(root_noatt), "config": _local_cfg(), "confirm": True, "reason": "v6-54 test", "by": "tester", "at": AT})
    _context(core, root_noatt)
    rs_na = _build(core, root_noatt); _save(core, root_noatt, rs_na)
    env = _local_run(core, root_noatt, reading_set_id=rs_na["id"])
    assert env["exit"] == 0 and env["ok"] is True, env.get("error")
    assert env["result"]["reading_set_id"] == rs_na["id"]
    # attached set missing file → NF-LMP-047
    sp = root_noatt / "reading-sets" / f"{rs_na['id']}.json"; sp.unlink()
    e = _err(core, "local-model-run", {"root": str(root_noatt), "provider_id": "local_stub", "task_id": TASK_ID, "call_id": "call_v654",
                                      "reading_set_id": rs_na["id"], "confirm": True, "reason": "missing set", "by": "tester", "at": "2026-12-18T05:59:00+08:00"})
    assert e["error"]["code"] == "NF-LMP-047"


# ---------------------------------------------------------------- 13 perf + limits

def test_11_performance_and_oversize_limit(core: Path, tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh_root(tmp_path)
    # add many unrelated files; selection stays minimal and build doesn't scan them
    for i in range(120):
        p = root / "unrelated" / f"file_{i:03d}.md"; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(f"unrelated {i}\n", encoding="utf-8")
    times = []
    for _ in range(15):
        t0 = time.perf_counter(); r = _build(core, root); times.append(time.perf_counter() - t0)
    times.sort(); p95 = times[int(0.95 * (len(times) - 1))]
    assert len(r["items"]) == 5 and len(r["optional"]) == 1 and len(r["skipped"]) == 2
    perf_results.append(perf_gate.check_samples("v6_54_e2e.p95.p95", budget_ms=1500.0, metric="p95", samples_ms=[(p95) * 1000.0], environment=_perf_env))
    _save(core, root, r); _attach(core, root, TASK_ID, r["id"])
    gt = []
    for _ in range(15):
        t0 = time.perf_counter(); g = _gate(core, root, task_id=TASK_ID); gt.append(time.perf_counter() - t0)
    gt.sort(); gp95 = gt[int(0.95 * (len(gt) - 1))]
    assert g['allowed'] is True, f'gate p95={gp95:.3f}s'
    perf_results.append(perf_gate.check_samples("v6_54_e2e.gp95.p95", budget_ms=1000.0, metric="p95", samples_ms=[(gp95) * 1000.0], environment=_perf_env))
    # oversize required route doc -> NF-RDS-023 (8MiB cap), no huge set emitted
    big = root / "guides" / "slot_task.md"
    big.write_bytes(b"x" * (8 * 1024 * 1024 + 1))
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID}); assert e["error"]["code"] == "NF-RDS-023"
    # invalid JSON input -> 001/025; malformed request field -> 001
    badidx = tmp_path / "bad_index.json"; badidx.write_text("{oops", encoding="utf-8")
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "index_path": str(badidx)}); assert e["error"]["code"] in ("NF-RDS-016", "NF-RDS-025")
    e = _err(core, "reading-set-build", {"root": str(root), "task_id": TASK_ID, "bogus": 1}); assert e["error"]["code"] == "NF-RDS-001"
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- 14 regressions + immutability

def test_12_regression_v6_45_48_51_and_inputs_not_mutated(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    before = _root_hashes(root)
    rs = _build(core, root)
    _ok(core, "reading-set-verify", {"reading_set": rs})
    _gate(core, root, reading_set=rs)
    _ok(core, "reading-set-cites", {"root": str(root), "reading_set": rs, "citations": ["rd_agent_start"]})
    after = _root_hashes(root)
    # reading operations never modify task/input/route-index files (no reading-sets/attachments created)
    assert before == after
    assert not (root / "reading-sets").exists() and not (root / "reading-set-attachments").exists()
    # V6-45 task still shows valid and unchanged task_digest/id
    t = _ok(core, "slot-task-show", {"root": str(root), "task_id": TASK_ID})
    assert t["valid"] is True and t["task_digest"] == TASK_DIGEST and t["task"]["id"] == TASK_ID
    # V6-48 context assemble unchanged by V6-54 (same refs/budget -> deterministic digest; no reading-set fields injected)
    m1 = _context(core, root, call_id="call_reg_a", at=AT)
    m2 = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_reg_b", "task_id": TASK_ID, "refs": REFS, "token_budget": 6000, "at": AT3, "by": "other"})
    assert m1["context_digest"] == m2["context_digest"]
    assert "reading_set_id" not in m1
    cv = _ok(core, "context-verify", {"root": str(root), "call_id": "call_reg_a"}); assert cv["ok"] is True
    # V6-51 legacy local-model run without reading set still works exactly (no reading_set fields; schema unchanged for old records)
    _ok(core, "local-provider-save", {"root": str(root), "config": _local_cfg(), "confirm": True, "reason": "v6-54 reg", "by": "tester", "at": AT})
    env = _local_run(core, root, call_id="call_reg_a", at="2026-12-18T06:05:00+08:00")
    assert env["exit"] == 0 and env["ok"] is True, env.get("error")
    assert env["result"]["schema"] == "nf-local-run/1" and "reading_set_id" not in env["result"]
    assert _ok(core, "local-model-verify", {"root": str(root), "run_id": env["result"]["run_id"]})["ok"] is True
    # task2 fixture with provider_needs citations builds only with citation rule
    rs2 = _build(core, root, task_id=TASK2_ID)
    assert "rd_cite_rule" in [i["id"] for i in rs2["items"]] and rs2["needs"]["capabilities"] == ["citations"]
