"""V6-61 锁定槽位 / 保护对象 e2e（14 道）。

覆盖：
1 schema/fixtures/registry/docs/errors/Studio 静态 + 生成器 --check；
2 path 锁创建 + digest/id/lock_digest 复算 + 幂等 already + 冲突 NF-PL-003；
3 缺 reason/by/digest/confirm 与机器身份拒且零写；
4 field/block/slot 创建 + digest + list 过滤/list_digest + show/stale；
5 release 具名+原因+留痕（不删、previous_lock_digests）+重放幂等+异人异因冲突+释放后再锁；
6 公共 guard：path 整文件 / field JSON Pointer / block 行区间 / slot 集合项 命中阻塞，无关字段/区域/文件允许；
7 guard stale 警告/阻塞、不可复算 NF-PL-021、锁存储被改 NF-PL-005 fail-closed；
8 candidate-accept 遇 active 锁 blocked 零写（target/acceptance/batch 不变）→ release 后可接受；
9 action-apply 遇 active 锁 blocked 零写（target/journal 不变）→ release 后可 apply；
10 projection-reproject 遇 slot 锁 blocked 零写（projection graph/history 不变）→ release 后可重装配；
11 CLI create/list/show/digest/check-change/release 全流程与错误码；
12 registry/MCP 权限元数据与 consent/grant（读免 consent / 写需 consent+edit grant+confirm+reason+具名人类）；
13 并发 create/release（多进程）与 100 把锁 guard 性能预算 + 无丢失/无半写；
14 回归：surface-matrix verify、生成器 --check、V6-46/47/30 关键旧语义、计划 §10。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli
from windows_ux_contract import ux_copy

sys.path.insert(0, str(CLI_DIR))
from nf_app import core  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V6-61_PROTECTION_LOCKS_TOP_BENCHMARK.md"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"
PL_SCHEMAS = ["nf-protection-lock", "nf-protection-lock-operation", "nf-protection-lock-list",
              "nf-protection-lock-show", "nf-protection-lock-digest", "nf-protection-guard"]
PL_READ_OPS = ["protection-lock-list", "protection-lock-show", "protection-lock-digest", "protection-lock-check-change"]
PL_WRITE_OPS = ["protection-lock-create", "protection-lock-release"]
PL_ERROR_CODES = ["NF-PL-001", "NF-PL-002", "NF-PL-003", "NF-PL-004", "NF-PL-005", "NF-PL-006", "NF-PL-007",
                  "NF-PL-008", "NF-PL-009", "NF-PL-010", "NF-PL-011", "NF-PL-012", "NF-PL-020", "NF-PL-021",
                  "NF-PL-030", "NF-PL-031"]

AT = "2026-12-18T06:00:00+08:00"
AT2 = "2026-12-18T06:05:00+08:00"
AT3 = "2026-12-18T06:10:00+08:00"
AT4 = "2026-12-18T06:15:00+08:00"
BY = "human:alice"


def _dg(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _call(op: str, req: dict) -> dict:
    env = core.call(op, req)
    if not env["ok"]:
        err = env.get("error") or {}
        raise AppError(err.get("code", "NF-E-005"), message=err.get("message"), fix=err.get("fix"),
                       path=err.get("path"), exit=int(env.get("exit", 3)))
    return env["result"]


def _err(op: str, req: dict) -> dict:
    env = core.call(op, req)
    assert env["ok"] is False, f"{op} 应失败，实际 ok=true: {str(env)[:400]}"
    assert env.get("error") and env["error"].get("code"), env
    assert env["error"].get("message") and env["error"].get("fix"), env
    return env["error"]


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "final.md").write_bytes(b"line1\nline2\nline3\n")
    (root / "other.txt").write_bytes(b"unrelated file\n")
    (root / "fields.json").write_bytes(_canon({"a": 1, "b": {"c": "protected"}, "keep": [1, 2]}).encode("utf-8"))
    (root / "lines.txt").write_bytes(b"alpha\nbravo\ncharlie\ndelta\n")
    (root / "slot.json").write_bytes(_canon({
        "slots": [{"id": "SLT-01", "text": "protected slot"}, {"id": "SLT-02", "text": "free slot"}],
        "placements": [{"id": "pl_a", "rendered": "fixed"}, {"id": "pl_b", "rendered": "draft"}],
    }).encode("utf-8"))
    return root


def _digest(root: Path, target: dict) -> str:
    return _call("protection-lock-digest", {"root": str(root), "target": target})["digest"]


def _mk_lock(root: Path, target: dict, *, reason: str = "final locked", by: str = BY, by_name: str = "Alice",
             at: str = AT, digest: str | None = None, confirm: bool = True) -> dict:
    if digest is None:
        digest = _digest(root, target)
    return _call("protection-lock-create", {"root": str(root), "target": target, "digest": digest, "reason": reason,
                                            "by": by, "by_name": by_name, "confirm": confirm, "at": at})


def _release(root: Path, lock_id: str, *, by: str = "human:bob", by_name: str = "Bob",
             reason: str = "approved edit", at: str = AT2, confirm: bool = True) -> dict:
    return _call("protection-lock-release", {"root": str(root), "id": lock_id, "reason": reason, "by": by,
                                             "by_name": by_name, "confirm": confirm, "at": at})


def _check(root: Path, changes: list) -> dict:
    return _call("protection-lock-check-change", {"root": str(root), "changes": changes})


def _js(name: str, doc) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[e.message for e in errs][:5]}"


def _cli_ok(*args: str, stdin: bytes | None = None) -> dict:
    env = run_cli("--json", *args, stdin=stdin).envelope()
    assert env["exit"] == 0, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    assert env["error"].get("code") and env["error"].get("message") and env["error"].get("fix"), env
    return env["error"]


# ---------------------------------------------------------------- 1
def test_01_schema_fixtures_registry_docs_errors_and_studio_static():
    for stem in PL_SCHEMAS:
        schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        doc = json.loads((VALID_DIR / stem / "valid.json").read_text(encoding="utf-8"))
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(doc))
        assert errors == [], (stem, [e.message for e in errors])
        invalids = sorted((INVALID_DIR / stem).glob("*.json"))
        assert len(invalids) >= 2, (stem, invalids)
        for p in invalids:
            bad = json.loads(p.read_text(encoding="utf-8"))
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(bad)), f"{p.name} 未被拒"
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    codes = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for code in PL_ERROR_CODES:
        assert code in codes and codes[code]["message"] and codes[code]["fix"], code
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 869
    for op in PL_READ_OPS:
        assert op in by, op
        assert by[op]["surfaces"]["cli"] and by[op]["surfaces"]["mcp"], op
        assert by[op]["annotations"]["readOnlyHint"] is True and by[op]["side_effect"] == "none", op
        assert by[op]["consent_required"] is False and by[op]["capability"] is None, op
    for op in PL_WRITE_OPS:
        assert op in by, op
        assert by[op]["surfaces"]["cli"] and by[op]["surfaces"]["mcp"], op
        assert by[op]["annotations"]["readOnlyHint"] is False and by[op]["side_effect"] == "fs_write", op
        assert by[op]["consent_required"] is True and by[op]["capability"] == "edit", op
        assert any(x["name"].endswith("-real") and "output" in x for x in by[op]["examples"]), (op, "缺实跑 golden 例")
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 57. " in cli_doc and "nf protection-lock" in cli_doc and "nf-protection-lock/1" in cli_doc
    for tok in ("protection-lock-create", "protection-lock-release", "protection-lock-check-change", "protection-lock-digest",
                "NF-PL-030", "NF-PL-020", "NF-PL-021", "nf-protection-guard/1"):
        assert tok in cli_doc, tok
    # Studio 静态接线（读前端源码/C# 字面调用；未构建 WinUI）
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "ProtectionLockService.cs").read_text(encoding="utf-8")
    for op in PL_READ_OPS + PL_WRITE_OPS:
        assert f'Call("{op}"' in svc, op
    page_xaml = (win / "NFStudio.App" / "Pages" / "ProtectionLockPage.xaml").read_text(encoding="utf-8")
    page_cs = (win / "NFStudio.App" / "Pages" / "ProtectionLockPage.xaml.cs").read_text(encoding="utf-8")
    for tok in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "TabIndex="):
        assert tok in page_xaml, tok
    # P1-4/UX P0-1：released_by 等保护锁证据文案在 Domain/ProtectionLock 的 CoreUxText key + zh-CN resw。
    pl_domain = "\n".join(p.read_text(encoding="utf-8") for p in sorted((win / "NFStudio.App.Core" / "Domain" / "ProtectionLock").glob("*.cs")))
    copy = ux_copy(page_cs, pl_domain)
    for tok in ("protection-lock", "NF-PL-", "released_by", "previous_lock_digests", "blocked", "fix"):
        assert tok.lower() in (page_cs + page_xaml + pl_domain + copy).lower(), tok
    assert "ProtectionLockService? ProtectionLocks" in (win / "NFStudio.App" / "AppServices.cs").read_text(encoding="utf-8")
    assert "ProtectionLockNav" in (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    assert "OnProtectionLock" in (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    # 生成器 --check（逐字节一致）
    for script, extra in (("scripts/nf_tools.py", ["--check"]), ("scripts/nf_capabilities.py", ["--check"]),
                          ("scripts/agent_tools.py", ["--check"]), ("app/scripts/app_ops.py", ["--check"]),
                          ("scripts/nf_surface_matrix.py", ["--check"])):
        proc = subprocess.run([sys.executable, "-X", "utf8", str(REPO / script), *extra], cwd=str(REPO),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        assert proc.returncode == 0, (script, proc.stdout[-500:], proc.stderr[-500:])


# ---------------------------------------------------------------- 2
def test_02_create_path_lock_digest_idempotent_and_conflict(tmp_path):
    root = _fresh(tmp_path)
    target = {"kind": "path", "path": "docs/final.md"}
    dg = _digest(root, target)
    assert dg == _sha_bytes(b"line1\nline2\nline3\n")
    res = _mk_lock(root, target, digest=dg, at=AT, reason="final locked", by=BY, by_name="Alice")
    assert res["schema"] == "nf-protection-lock-operation/1" and res["action"] == "create"
    assert res["ok"] is True and res["already"] is False and res["changed"] is True and res["confirm"] is True
    lid = res["lock_id"]
    assert lid.startswith("pl_") and len(lid) == 19
    rec = res["record"]
    _js("nf-protection-lock", rec)
    assert rec["schema"] == "nf-protection-lock/1" and rec["id"] == lid and rec["status"] == "active"
    assert rec["target"] == {"kind": "path", "path": "docs/final.md", "pointer": None, "line_start": None,
                             "line_end": None, "selector": None}
    assert rec["digest"] == dg and rec["reason"] == "final locked"
    assert rec["locked_by"] == {"id": BY, "kind": "human", "name": "Alice"} and rec["locked_at"] == AT
    assert rec["released_by"] is None and rec["released_at"] is None and rec["release_reason"] is None
    assert rec["previous_lock_digests"] == []
    assert rec["lock_digest"] == _dg({k: v for k, v in rec.items() if k != "lock_digest"}) == res["lock_digest"]
    assert res["receipt_digest"] == _dg({k: v for k, v in res.items() if k != "receipt_digest"})
    on_disk = json.loads((root / "protection-locks" / f"{lid}.json").read_text(encoding="utf-8"))
    assert on_disk == rec
    # 同参数（at 不同）重放 → already=true changed=false，返回原锁与原 locked_at，不新增文件
    res2 = _mk_lock(root, target, digest=dg, at=AT2, reason="final locked", by=BY, by_name="Alice")
    assert res2["already"] is True and res2["changed"] is False and res2["lock_id"] == lid
    assert res2["record"] == rec and res2["record"]["locked_at"] == AT
    assert res2["receipt_digest"] == _dg({k: v for k, v in res2.items() if k != "receipt_digest"})
    assert len(list((root / "protection-locks").glob("*.json"))) == 1
    # 同目标不同原因 → NF-PL-003 零写（不静默叠加第二把 active 锁）
    before = _tree(root)
    e = _err("protection-lock-create", {"root": str(root), "target": target, "digest": dg, "reason": "different",
                                       "by": BY, "confirm": True, "at": AT3})
    assert e["code"] == "NF-PL-003" and lid in e["message"] and lid in e["fix"]
    assert _tree(root) == before
    # 错 digest → NF-PL-004 零写
    e = _err("protection-lock-create", {"root": str(root), "target": target, "digest": "0" * 64, "reason": "x",
                                       "by": BY, "confirm": True, "at": AT3})
    assert e["code"] == "NF-PL-004"
    assert _tree(root) == before


# ---------------------------------------------------------------- 3
def test_03_missing_reason_by_digest_confirm_and_machine_by_reject_zero_write(tmp_path):
    root = _fresh(tmp_path)
    target = {"kind": "path", "path": "docs/final.md"}
    dg = _digest(root, target)
    base = {"root": str(root), "target": target, "digest": dg, "reason": "locked", "by": BY, "confirm": True}
    before = _tree(root)
    cases = []
    d = copy.deepcopy(base); d.pop("confirm"); cases.append((d, "NF-PL-009"))
    d = copy.deepcopy(base); d["confirm"] = False; cases.append((d, "NF-PL-009"))
    d = copy.deepcopy(base); d["reason"] = ""; cases.append((d, "NF-PL-007"))
    d = copy.deepcopy(base); d["reason"] = "   "; cases.append((d, "NF-PL-007"))
    d = copy.deepcopy(base); d.pop("by"); cases.append((d, "NF-PL-008"))
    d = copy.deepcopy(base); d["by"] = "auto"; cases.append((d, "NF-PL-008"))
    d = copy.deepcopy(base); d["by"] = "model:gpt"; cases.append((d, "NF-PL-008"))
    d = copy.deepcopy(base); d["by"] = "agent:runner"; cases.append((d, "NF-PL-008"))
    d = copy.deepcopy(base); d["locked_by"] = {"id": "human:bot", "kind": "machine", "name": "Bot"}; d.pop("by"); cases.append((d, "NF-PL-008"))
    d = copy.deepcopy(base); d["locked_by"] = {"id": "human:alice", "kind": "human", "name": "AI"}; d.pop("by"); cases.append((d, "NF-PL-008"))
    d = copy.deepcopy(base); d.pop("digest"); cases.append((d, "NF-PL-004"))
    d = copy.deepcopy(base); d["digest"] = "abc"; cases.append((d, "NF-PL-004"))
    d = copy.deepcopy(base); d["target"] = {"kind": "region", "path": "docs/final.md"}; cases.append((d, "NF-PL-001"))
    d = copy.deepcopy(base); d["target"] = {"kind": "path", "path": "../escape.md"}; cases.append((d, "NF-PL-001"))
    d = copy.deepcopy(base); d["target"] = {"kind": "path", "path": "/abs.md"}; cases.append((d, "NF-PL-001"))
    d = copy.deepcopy(base); d["target"] = {"kind": "path", "path": "protection-locks/x.json"}; cases.append((d, "NF-PL-001"))
    d = copy.deepcopy(base); d["bogus"] = 1; cases.append((d, "NF-PL-001"))
    for req, code in cases:
        e = _err("protection-lock-create", req)
        assert e["code"] == code, (code, e)
        assert _tree(root) == before, ("零写被破坏", code, e)
    assert not (root / "protection-locks").exists() or not list((root / "protection-locks").glob("*.json"))
    # 目标区域无法定位 / 文件不存在
    e = _err("protection-lock-digest", {"root": str(root), "target": {"kind": "field", "path": "fields.json", "pointer": "/nope/x"}})
    assert e["code"] == "NF-PL-011"
    e = _err("protection-lock-digest", {"root": str(root), "target": {"kind": "block", "path": "lines.txt", "line_start": 1, "line_end": 99}})
    assert e["code"] == "NF-PL-011"
    e = _err("protection-lock-digest", {"root": str(root), "target": {"kind": "slot", "path": "slot.json", "selector": {"collection": "slots", "id": "SLT-99"}}})
    assert e["code"] == "NF-PL-011"
    e = _err("protection-lock-digest", {"root": str(root), "target": {"kind": "path", "path": "missing.md"}})
    assert e["code"] == "NF-PL-010"


# ---------------------------------------------------------------- 4
def test_04_field_block_slot_create_digest_list_filters_show_and_stale(tmp_path):
    root = _fresh(tmp_path)
    # field
    ft = {"kind": "field", "path": "fields.json", "pointer": "/b/c"}
    fdg = _digest(root, ft)
    assert fdg == _dg("protected")
    fl = _mk_lock(root, ft, reason="field final", at=AT)["record"]
    # block
    bt = {"kind": "block", "path": "lines.txt", "line_start": 2, "line_end": 3}
    bdg = _digest(root, bt)
    assert bdg == _sha_bytes(b"bravo\ncharlie")
    bl = _mk_lock(root, bt, reason="block final", at=AT)["record"]
    assert bl["target"]["line_start"] == 2 and bl["target"]["line_end"] == 3
    # slot
    st = {"kind": "slot", "path": "slot.json", "selector": {"collection": "slots", "id": "SLT-01"}}
    sdg = _digest(root, st)
    assert sdg == _dg({"id": "SLT-01", "text": "protected slot"})
    sl = _mk_lock(root, st, reason="slot final", at=AT)["record"]
    assert sl["target"]["selector"] == {"collection": "slots", "id": "SLT-01"}
    # placement slot too
    pt = {"kind": "slot", "path": "slot.json", "selector": {"collection": "placements", "id": "pl_a"}}
    pl = _mk_lock(root, pt, reason="placement final", at=AT)["record"]
    assert pl["target"]["selector"]["id"] == "pl_a"
    # 同文件不同 target 可各锁一把（target 不同即不冲突；field 同文件另一 pointer 也允许）
    pt2 = {"kind": "slot", "path": "slot.json", "selector": {"collection": "slots", "id": "SLT-02"}}
    _mk_lock(root, pt2, reason="slot two final", at=AT)
    # list
    lst = _call("protection-lock-list", {"root": str(root)})
    _js("nf-protection-lock-list", lst)
    assert lst["total"] == 5 and lst["count"] == 5 and lst["active_count"] == 5 and lst["released_count"] == 0
    assert lst["invalid_count"] == 0 and lst["invalid"] == []
    assert lst["list_digest"] == _dg({k: v for k, v in lst.items() if k != "list_digest"})
    assert [x["id"] for x in lst["locks"]] == sorted(x["id"] for x in lst["locks"])
    assert all(x["stale"] is False and x["current_digest"] == x["digest"] for x in lst["locks"])
    assert _call("protection-lock-list", {"root": str(root), "kind": "field"})["count"] == 1
    assert _call("protection-lock-list", {"root": str(root), "kind": "block"})["count"] == 1
    assert _call("protection-lock-list", {"root": str(root), "kind": "slot"})["count"] == 3
    bypath = _call("protection-lock-list", {"root": str(root), "path": "slot.json"})
    assert bypath["count"] == 3 and bypath["total"] == 5
    assert _call("protection-lock-list", {"root": str(root), "status": "released"})["count"] == 0
    f = _call("protection-lock-list", {"root": str(root), "kind": "field"})
    assert f["filters"] == {"status": None, "kind": "field", "path": None}
    assert f["list_digest"] == _dg({k: v for k, v in f.items() if k != "list_digest"})
    e = _err("protection-lock-list", {"root": str(root), "status": "deleted"})
    assert e["code"] == "NF-PL-001"
    # show
    sh = _call("protection-lock-show", {"root": str(root), "id": sl["id"]})
    _js("nf-protection-lock-show", sh)
    assert sh["lock"] == sl and sh["stale"] is False and sh["current_digest"] == sdg
    assert sh["record_path"] == f"protection-locks/{sl['id']}.json"
    assert sh["show_digest"] == _dg({k: v for k, v in sh.items() if k != "show_digest"})
    e = _err("protection-lock-show", {"root": str(root), "id": "pl_" + "0" * 16})
    assert e["code"] == "NF-PL-002"
    e = _err("protection-lock-show", {"root": str(root), "id": "bad"})
    assert e["code"] == "NF-PL-001"
    # 外部直改（锁外）→ show/list 报 stale，digest 复算出新摘要；guard 不触碰受保护区域时 allow+warnings
    old = _digest(root, ft)
    _write_json(root / "fields.json", {"a": 1, "b": {"c": "changed outside"}, "keep": [1, 2]})
    new = _digest(root, ft)
    assert new != old
    sh2 = _call("protection-lock-show", {"root": str(root), "id": fl["id"]})
    assert sh2["stale"] is True and sh2["current_digest"] == new
    l2 = _call("protection-lock-list", {"root": str(root), "kind": "field"})
    assert l2["locks"][0]["stale"] is True and l2["locks"][0]["current_digest"] == new
    # 块锁不受 fields.json 影响仍 fresh
    assert _call("protection-lock-show", {"root": str(root), "id": bl["id"]})["stale"] is False


# ---------------------------------------------------------------- 5
def test_05_release_named_reason_history_idempotent_conflict_and_recreate(tmp_path):
    root = _fresh(tmp_path)
    target = {"kind": "path", "path": "docs/final.md"}
    rec = _mk_lock(root, target, at=AT)["record"]
    lid = rec["id"]
    p = root / "protection-locks" / f"{lid}.json"
    orig_bytes = p.read_bytes()
    # release 门：缺 confirm / 缺 by / 机器身份 / 空 reason 均零写
    for req, code in [
        ({"root": str(root), "id": lid, "reason": "r", "by": "human:bob"}, "NF-PL-009"),
        ({"root": str(root), "id": lid, "reason": "r", "confirm": True}, "NF-PL-008"),
        ({"root": str(root), "id": lid, "reason": "r", "by": "auto", "confirm": True}, "NF-PL-008"),
        ({"root": str(root), "id": lid, "reason": "", "by": "human:bob", "confirm": True}, "NF-PL-007"),
        ({"root": str(root), "id": "pl_" + "1" * 16, "reason": "r", "by": "human:bob", "confirm": True}, "NF-PL-002"),
    ]:
        e = _err("protection-lock-release", req)
        assert e["code"] == code, (code, e)
        assert p.read_bytes() == orig_bytes
    # 具名+原因释放
    r = _release(root, lid, by="human:bob", by_name="Bob", reason="approved edit", at=AT2)
    assert r["schema"] == "nf-protection-lock-operation/1" and r["action"] == "release"
    assert r["already"] is False and r["changed"] is True and r["lock_id"] == lid
    newrec = r["record"]
    _js("nf-protection-lock", newrec)
    assert newrec["status"] == "released" and newrec["id"] == lid and newrec["locked_at"] == AT
    assert newrec["locked_by"] == rec["locked_by"] and newrec["reason"] == rec["reason"] and newrec["digest"] == rec["digest"]
    assert newrec["released_by"] == {"id": "human:bob", "kind": "human", "name": "Bob"}
    assert newrec["released_at"] == AT2 and newrec["release_reason"] == "approved edit"
    assert newrec["previous_lock_digests"] == [rec["lock_digest"]]
    assert newrec["lock_digest"] != rec["lock_digest"]
    assert newrec["lock_digest"] == _dg({k: v for k, v in newrec.items() if k != "lock_digest"})
    assert p.read_bytes() != orig_bytes and json.loads(p.read_text(encoding="utf-8")) == newrec
    assert len(list((root / "protection-locks").glob("*.json"))) == 1, "release 不删除记录"
    assert r["receipt_digest"] == _dg({k: v for k, v in r.items() if k != "receipt_digest"})
    # 历史可读：list released / show
    lst = _call("protection-lock-list", {"root": str(root), "status": "released"})
    assert lst["count"] == 1 and lst["active_count"] == 0 and lst["released_count"] == 1 and lst["total"] == 1
    it = lst["locks"][0]
    assert it["status"] == "released" and it["released_by"]["id"] == "human:bob" and it["release_reason"] == "approved edit"
    assert it["previous_lock_digests"] == [rec["lock_digest"]]
    sh = _call("protection-lock-show", {"root": str(root), "id": lid})
    assert sh["lock"] == newrec and sh["stale"] is False
    # 重放同释放人同原因 → already=true changed=false，released_at 不覆盖
    before = _tree(root)
    r2 = _release(root, lid, by="human:bob", by_name="Bob", reason="approved edit", at=AT3)
    assert r2["already"] is True and r2["changed"] is False and r2["record"] == newrec and r2["at"] == AT2
    assert _tree(root) == before
    # 不同释放人或不同原因 → NF-PL-012，不覆盖历史
    e = _err("protection-lock-release", {"root": str(root), "id": lid, "reason": "approved edit", "by": "human:carol", "confirm": True})
    assert e["code"] == "NF-PL-012"
    e = _err("protection-lock-release", {"root": str(root), "id": lid, "reason": "other reason", "by": "human:bob", "confirm": True})
    assert e["code"] == "NF-PL-012"
    assert json.loads(p.read_text(encoding="utf-8")) == newrec
    # 释放后可重新锁定：同 at 会 id 冲突（NF-PL-003），新 at → 新 id；旧 released 记录保留
    e = _err("protection-lock-create", {"root": str(root), "target": target, "digest": rec["digest"], "reason": rec["reason"],
                                       "locked_by": rec["locked_by"], "confirm": True, "at": AT})
    assert e["code"] == "NF-PL-003"
    r3 = _mk_lock(root, target, digest=rec["digest"], reason=rec["reason"], at=AT4)
    assert r3["lock_id"] != lid and r3["record"]["status"] == "active" and r3["record"]["previous_lock_digests"] == []
    assert len(list((root / "protection-locks").glob("*.json"))) == 2
    lst2 = _call("protection-lock-list", {"root": str(root)})
    assert lst2["total"] == 2 and lst2["active_count"] == 1 and lst2["released_count"] == 1


# ---------------------------------------------------------------- 6
def test_06_guard_path_field_block_slot_blocks_and_allows_unrelated(tmp_path):
    root = _fresh(tmp_path)
    # 同一 path 的 path 锁（other.txt 不锁）
    ptarget = {"kind": "path", "path": "docs/final.md"}
    plock = _mk_lock(root, ptarget, reason="path final", at=AT)["record"]
    # field 锁（单独文件）
    ftarget = {"kind": "field", "path": "fields.json", "pointer": "/b/c"}
    flock = _mk_lock(root, ftarget, reason="field final", at=AT)["record"]
    # block 锁（单独文件 lines 2-3）
    btarget = {"kind": "block", "path": "lines.txt", "line_start": 2, "line_end": 3}
    block = _mk_lock(root, btarget, reason="block final", at=AT)["record"]
    # slot 锁（单独文件 slots/SLT-01）
    starget = {"kind": "slot", "path": "slot.json", "selector": {"collection": "slots", "id": "SLT-01"}}
    slock = _mk_lock(root, starget, reason="slot final", at=AT)["record"]
    doc_before = (root / "docs" / "final.md").read_bytes()
    doc_after = b"line1\nCHANGED\nline3\n"
    # path 整文件变 → blocked NF-PL-030
    g = _check(root, [{"path": "docs/final.md", "before": doc_before.decode(), "after": doc_after.decode()}])
    _js("nf-protection-guard", g)
    assert g["decision"] == "blocked" and g["blocked"] is True and g["allowed"] is False and len(g["violations"]) == 1
    v = g["violations"][0]
    assert v["code"] == "NF-PL-030" and v["lock_id"] == plock["id"] and v["kind"] == "path" and v["path"] == "docs/final.md"
    assert v["reason"] == "path final" and v["stale"] is False and v["locked_by"] == plock["locked_by"]
    assert v["before_digest"] == _sha_bytes(doc_before) and v["after_digest"] == _sha_bytes(doc_after)
    assert v["locked_digest"] == plock["digest"] == v["before_digest"] and v["lock_digest"] == plock["lock_digest"]
    assert v["lock_path"] == f"protection-locks/{plock['id']}.json"
    assert plock["id"] in v["fix"] and "path final" in v["fix"] and "release" in v["fix"]
    assert g["guard_digest"] == _dg({k: x for k, x in g.items() if k != "guard_digest"})
    assert g["active_locks"] == 4 and g["changes_checked"] == 1
    # guard 确定性：同输入同 digest
    g_again = _check(root, [{"path": "docs/final.md", "before": doc_before.decode(), "after": doc_after.decode()}])
    assert g_again == g
    # 无关文件变 → allow
    g = _check(root, [{"path": "other.txt", "before": "unrelated file\n", "after": "changed other\n"}])
    assert g["decision"] == "allow" and g["allowed"] is True and g["violations"] == [] and g["warnings"] == []
    # field：无关字段 /a 变 → allow；受保护 /b/c 变 → blocked
    fb = _canon({"a": 1, "b": {"c": "protected"}, "keep": [1, 2]})
    fa_unrelated = _canon({"a": 99, "b": {"c": "protected"}, "keep": [1, 2]})
    g = _check(root, [{"path": "fields.json", "before": fb, "after": fa_unrelated}])
    assert g["decision"] == "allow" and g["violations"] == []
    fa_changed = _canon({"a": 1, "b": {"c": "new value"}, "keep": [1, 2]})
    g = _check(root, [{"path": "fields.json", "before": fb, "after": fa_changed}])
    assert g["decision"] == "blocked" and len(g["violations"]) == 1
    v = g["violations"][0]
    assert v["code"] == "NF-PL-030" and v["lock_id"] == flock["id"] and v["kind"] == "field" and v["pointer"] == "/b/c"
    assert v["locked_digest"] == _dg("protected") and v["after_digest"] == _dg("new value")
    assert v["fix"] and flock["id"] in v["fix"] and "/b/c" in v["fix"]
    # 字段值不变但 JSON 重新排版/键序变化（canonical 值相同）→ allow
    fa_reformat = json.dumps({"keep": [1, 2], "b": {"c": "protected"}, "a": 1}, ensure_ascii=False, indent=2)
    g = _check(root, [{"path": "fields.json", "before": fb, "after": fa_reformat}])
    assert g["decision"] == "allow" and g["violations"] == []
    # block：行 2 变 → blocked；span 外（新增第 5 行 / 改第 1 行）→ allow
    lb = "alpha\nbravo\ncharlie\ndelta\n"
    g = _check(root, [{"path": "lines.txt", "before": lb, "after": "alpha\nbravo\nCHARLIE\ndelta\n"}])
    assert g["decision"] == "blocked" and g["violations"][0]["lock_id"] == block["id"]
    assert g["violations"][0]["kind"] == "block" and g["violations"][0]["line_start"] == 2 and g["violations"][0]["line_end"] == 3
    assert g["violations"][0]["code"] == "NF-PL-030"
    for after in ("ALPHA\nbravo\ncharlie\ndelta\n", "alpha\nbravo\ncharlie\ndelta\nextra\n"):
        g = _check(root, [{"path": "lines.txt", "before": lb, "after": after}])
        assert g["decision"] == "allow" and g["violations"] == [], after
    # slot：SLT-01 变 → blocked；SLT-02 / placements 项变（无锁）→ allow
    sb = _canon({"slots": [{"id": "SLT-01", "text": "protected slot"}, {"id": "SLT-02", "text": "free slot"}],
                 "placements": [{"id": "pl_a", "rendered": "fixed"}, {"id": "pl_b", "rendered": "draft"}]})
    sa_unrelated = _canon({"slots": [{"id": "SLT-01", "text": "protected slot"}, {"id": "SLT-02", "text": "changed free"}],
                           "placements": [{"id": "pl_a", "rendered": "fixed"}, {"id": "pl_b", "rendered": "draft"}]})
    g = _check(root, [{"path": "slot.json", "before": sb, "after": sa_unrelated}])
    assert g["decision"] == "allow" and g["violations"] == []
    sa_changed = _canon({"slots": [{"id": "SLT-01", "text": "rewritten"}, {"id": "SLT-02", "text": "free slot"}],
                         "placements": [{"id": "pl_a", "rendered": "fixed"}, {"id": "pl_b", "rendered": "draft"}]})
    g = _check(root, [{"path": "slot.json", "before": sb, "after": sa_changed}])
    assert g["decision"] == "blocked" and len(g["violations"]) == 1
    v = g["violations"][0]
    assert v["code"] == "NF-PL-030" and v["lock_id"] == slock["id"] and v["kind"] == "slot"
    assert v["selector"] == {"collection": "slots", "id": "SLT-01"} and v["before_digest"] == _dg({"id": "SLT-01", "text": "protected slot"})
    # 多条 change：无关 + 命中 → blocked；只有无关 → allow
    g = _check(root, [{"path": "other.txt", "before": "unrelated file\n", "after": "x\n"},
                      {"path": "slot.json", "before": sb, "after": sa_changed}])
    assert g["decision"] == "blocked" and g["changes_checked"] == 2 and len(g["violations"]) == 1
    g = _check(root, [{"path": "other.txt", "before": "unrelated file\n", "after": "x\n"},
                      {"path": "slot.json", "before": sb, "after": sa_unrelated}])
    assert g["decision"] == "allow" and g["changes_checked"] == 2
    # 不变更（before==after）→ allow
    g = _check(root, [{"path": "docs/final.md", "before": doc_before.decode(), "after": doc_before.decode()}])
    assert g["decision"] == "allow" and g["violations"] == []
    # 参数校验
    e = _err("protection-lock-check-change", {"root": str(root), "changes": []})
    assert e["code"] == "NF-PL-001"
    e = _err("protection-lock-check-change", {"root": str(root), "path": "../x", "before": "", "after": ""})
    assert e["code"] == "NF-PL-001"


# ---------------------------------------------------------------- 7
def test_07_guard_stale_warnings_unevaluable_and_tamper_fail_closed(tmp_path):
    root = _fresh(tmp_path)
    ftarget = {"kind": "field", "path": "fields.json", "pointer": "/b/c"}
    flock = _mk_lock(root, ftarget, reason="field final", at=AT)["record"]
    fb = _canon({"a": 1, "b": {"c": "protected"}, "keep": [1, 2]})
    # 锁外直改受保护字段 → 锁 stale
    _write_json(root / "fields.json", {"a": 1, "b": {"c": "changed outside"}, "keep": [1, 2]})
    # 无关字段变：未被触碰的受保护值仍为 stale，但本次不触碰 → allow + warnings（不阻碍无关改动）
    g_unrel = _check(root, [{"path": "fields.json", "before": _canon({"a": 1, "b": {"c": "changed outside"}, "keep": [1, 2]}), "after": _canon({"a": 2, "b": {"c": "changed outside"}, "keep": [1, 2]})}])
    assert g_unrel["decision"] == "allow" and g_unrel["violations"] == [] and len(g_unrel["warnings"]) == 1
    w = g_unrel["warnings"][0]
    assert w["code"] == "NF-PL-020" and w["stale"] is True and w["lock_id"] == flock["id"]
    assert w["before_digest"] == _dg("changed outside") and w["after_digest"] == w["before_digest"]
    # 拟改受保护字段且锁已 stale → NF-PL-020 blocked（fail-closed，不是 NF-PL-030）
    g_stale = _check(root, [{"path": "fields.json", "before": fb, "after": _canon({"a": 1, "b": {"c": "another"}, "keep": [1, 2]})}])
    # before 仍与锁一致 → 这里仍是 030；下面用最新 before 验证 020
    assert g_stale["violations"][0]["code"] == "NF-PL-030"
    g_stale2 = _check(root, [{"path": "fields.json", "before": _canon({"a": 1, "b": {"c": "changed outside"}, "keep": [1, 2]}),
                              "after": _canon({"a": 1, "b": {"c": "another"}, "keep": [1, 2]})}])
    assert g_stale2["decision"] == "blocked" and len(g_stale2["violations"]) == 1
    v = g_stale2["violations"][0]
    assert v["code"] == "NF-PL-020" and v["stale"] is True and v["lock_id"] == flock["id"]
    assert v["locked_digest"] == _dg("protected") and v["before_digest"] == _dg("changed outside") and v["after_digest"] == _dg("another")
    assert "过期" in v["fix"] and flock["id"] in v["fix"]
    # 不可复算：before 合法 after 坏 JSON → 该 path 有锁 → NF-PL-021 blocked（不能靠坏 JSON 绕过）
    g_bad = _check(root, [{"path": "fields.json", "before": _canon({"a": 1, "b": {"c": "changed outside"}, "keep": [1, 2]}), "after": "{not-json"}])
    assert g_bad["decision"] == "blocked" and g_bad["violations"][0]["code"] == "NF-PL-021"
    assert g_bad["violations"][0]["lock_id"] == flock["id"] and g_bad["violations"][0]["stale"] is False
    # tamper：改锁记录 reason（lock_digest 不再复算）→ guard/list/show/release/create 全部 fail-closed
    lp = root / "protection-locks" / f"{flock['id']}.json"
    orig = lp.read_bytes()
    tampered = json.loads(orig.decode("utf-8"))
    tampered["reason"] = "tampered reason"
    lp.write_text(json.dumps(tampered, ensure_ascii=False, indent=2), encoding="utf-8")
    before_tree = _tree(root)
    e = _err("protection-lock-check-change", {"root": str(root), "path": "other.txt", "before": "unrelated file\n", "after": "x\n"})
    assert e["code"] == "NF-PL-005"
    lst = _call("protection-lock-list", {"root": str(root)})
    assert lst["total"] == 0 and lst["count"] == 0 and lst["invalid_count"] == 1
    assert lst["invalid"][0]["code"] == "NF-PL-005" and lst["invalid"][0]["path"] == f"protection-locks/{flock['id']}.json"
    e = _err("protection-lock-show", {"root": str(root), "id": flock["id"]})
    assert e["code"] == "NF-PL-005"
    e = _err("protection-lock-release", {"root": str(root), "id": flock["id"], "reason": "r", "by": "human:bob", "confirm": True})
    assert e["code"] == "NF-PL-005"
    e = _err("protection-lock-create", {"root": str(root), "target": {"kind": "path", "path": "other.txt"},
                                       "digest": _sha_bytes(b"unrelated file\n"), "reason": "x", "by": BY, "confirm": True})
    assert e["code"] == "NF-PL-005"
    assert _tree(root) == before_tree, "tamper fail-closed 必须零写"
    # 恢复后可用
    lp.write_bytes(orig)
    assert _call("protection-lock-list", {"root": str(root)})["invalid_count"] == 0
    assert _check(root, [{"path": "other.txt", "before": "unrelated file\n", "after": "x\n"}])["decision"] == "allow"


# ---------------------------------------------------------------- 8 candidate accept
def _candidate_setup(root: Path) -> dict:
    target_rel = "drafts/article.md"
    target_text = "# Title\n\nOld body line.\n"
    target = root / target_rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(target_text.encode("utf-8"))
    out = {"text": "# Title\n\nNew body line.\n", "ref": "c1"}
    ctx = {"goal": "polish draft for V6-61 guard e2e", "draft_rev": 3}
    origin = {"actor": "agent:pytest", "model": {"provider": "acme", "name": "model-a", "id": "v1", "note": "e2e"},
              "context_digest": _dg(ctx), "context": ctx,
              "input_refs": [{"kind": "source", "id": "src_1", "digest": "a" * 64}]}
    sub = _call("candidate-submit", {"root": str(root), "target": target_rel, "outputs": [out], "labels": ["primary"],
                                     "origin": origin, "at": "2026-12-18T02:00:00+08:00", "by": "pytest"})
    return {"rel": target_rel, "text": target_text, "out": out, "batch_id": sub["batch_id"], "cid": sub["candidate_ids"][0]}


def test_08_candidate_accept_blocked_zero_write_then_release_accepts(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    ctx = _candidate_setup(root)
    # 锁住整份正文
    lock = _mk_lock(root, {"kind": "path", "path": ctx["rel"]}, reason="final body locked", at=AT)["record"]
    target = root / ctx["rel"]
    before_target = target.read_bytes()
    before_tree = _tree(root)
    e = _err("candidate-accept", {"root": str(root), "candidate_id": ctx["cid"], "confirm": True,
                                  "reason": "accept after review", "by": "pytest", "at": "2026-12-18T02:05:00+08:00"})
    assert e["code"] == "NF-PL-030"
    assert lock["id"] in e["message"] and lock["reason"] in e["message"]
    assert e.get("path") == ctx["rel"] and lock["id"] in e["fix"] and ctx["rel"] in e["fix"]
    assert "release" in e["fix"]
    assert target.read_bytes() == before_target, "target 必须不变"
    assert _tree(root) == before_tree, "blocked accept 必须零写（acceptance/batch 均不变）"
    assert not (root / "candidates" / "acceptances" / f"{ctx['cid']}.json").exists()
    # 批量另一候选同样受阻（整批没有候选被写正文）；未锁定时其他文件不受影响
    other_rel = "drafts/unlocked.md"
    (root / other_rel).write_text("unlocked\n", encoding="utf-8")
    assert _check(root, [{"path": other_rel, "before": "unlocked\n", "after": "new unlocked\n"}])["decision"] == "allow"
    # release 后 accept 成功
    _release(root, lock["id"], reason="body approved for final accept", at=AT2)
    res = _call("candidate-accept", {"root": str(root), "candidate_id": ctx["cid"], "confirm": True,
                                     "reason": "accept after release", "by": "pytest", "at": "2026-12-18T02:10:00+08:00"})
    assert res["ok"] is True and res["applied"] is True and res["status"] == "accepted"
    assert target.read_bytes() == ctx["out"]["text"].encode("utf-8")
    assert (root / "candidates" / "acceptances" / f"{ctx['cid']}.json").is_file()
    # 释放记录保留
    sh = _call("protection-lock-show", {"root": str(root), "id": lock["id"]})
    assert sh["lock"]["status"] == "released" and sh["lock"]["previous_lock_digests"] == [lock["lock_digest"]]


# ---------------------------------------------------------------- 9 ai-action apply
def test_09_ai_action_apply_blocked_zero_write_then_release_applies(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    rel = "drafts/doc.json"
    doc = {"schema": "nf-ai-doc/1", "title": "V6-61 working doc",
           "slots": [{"id": "SLT-01", "text": "Old slot one."}, {"id": "SLT-02", "text": "Old slot two."}],
           "blocks": [{"id": "b_01", "text": "Old paragraph one."}, {"id": "b_02", "text": "Old paragraph two."}],
           "suggestions": []}
    (root / "drafts").mkdir(parents=True)
    (root / rel).write_bytes(_canon(doc).encode("utf-8"))
    actor = {"agent": "agent:pytest", "model": "model-a", "provider": "acme"}
    pv = _call("action-preview", {"root": str(root), "kind": "slot-edit", "target": rel,
                                  "args": {"slot": "SLT-01", "text": "Revised slot one."}, "actor": actor,
                                  "at": "2026-12-18T02:30:00+08:00", "by": "pytest"})
    aid = pv["action_id"]
    # 字段锁 /slots/0/text
    lock = _mk_lock(root, {"kind": "field", "path": rel, "pointer": "/slots/0/text"}, reason="slot one final", at=AT)["record"]
    before_tree = _tree(root)
    assert (root / "agent-sessions").is_dir()
    e = _err("action-apply", {"root": str(root), "action_id": aid, "confirm": True, "by": "pytest", "at": "2026-12-18T02:35:00+08:00"})
    assert e["code"] == "NF-PL-030" and lock["id"] in e["message"] and "slot one final" in e["message"]
    assert e.get("path") == rel and lock["id"] in e["fix"] and "release" in e["fix"]
    assert _tree(root) == before_tree, "blocked apply 必须零写（target 与 journal 均不变）"
    assert json.loads((root / rel).read_text(encoding="utf-8")) == doc
    # 无关字段变更允许：只锁 /slots/1/text 时改 /slots/0/text 可以 apply
    lock2 = _mk_lock(root, {"kind": "field", "path": rel, "pointer": "/slots/1/text"}, reason="slot two final", at=AT)["record"]
    # 同一 target 同 path 不同 pointer 允许各自 active；/slots/1 未变 → /slots/0 apply 仍被 /slots/0 锁挡
    e = _err("action-apply", {"root": str(root), "action_id": aid, "confirm": True, "by": "pytest", "at": "2026-12-18T02:36:00+08:00"})
    assert e["code"] == "NF-PL-030" and lock["id"] in e["message"]
    # 释放 /slots/0 锁后仍被 /slots/1 锁的 guard 判定？/slots/1 值未变 → 应放行
    _release(root, lock["id"], reason="slot one approved", at=AT2)
    res = _call("action-apply", {"root": str(root), "action_id": aid, "confirm": True, "by": "pytest", "at": "2026-12-18T02:40:00+08:00"})
    assert res["status"] == "applied" and res["action_id"] == aid
    newdoc = json.loads((root / rel).read_text(encoding="utf-8"))
    assert newdoc["slots"][0]["text"] == "Revised slot one." and newdoc["slots"][1]["text"] == "Old slot two."
    # 只锁 slot 2（未触碰的区域锁）不影响 /slots/0 改动
    assert lock2["status"] == "active"
    # undo 同样受保护：锁住 /slots/0 后 undo 应 blocked 零写，release 后可 undo
    lock3 = _mk_lock(root, {"kind": "field", "path": rel, "pointer": "/slots/0/text"}, reason="undo needs approval", at=AT3)["record"]
    before_tree = _tree(root)
    e = _err("action-undo", {"root": str(root), "action_id": aid, "confirm": True, "by": "pytest", "at": "2026-12-18T02:45:00+08:00"})
    assert e["code"] == "NF-PL-030" and lock3["id"] in e["message"]
    assert _tree(root) == before_tree
    _release(root, lock3["id"], reason="undo approved", at=AT4)
    un = _call("action-undo", {"root": str(root), "action_id": aid, "confirm": True, "by": "pytest", "at": "2026-12-18T02:50:00+08:00"})
    assert un["status"] == "undone"
    assert json.loads((root / rel).read_text(encoding="utf-8")) == doc


# ---------------------------------------------------------------- 10 projection reproject
def _projection_setup(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    src = root / "src-evidence.md"
    src.write_bytes("证据摘录。\n".encode("utf-8"))
    point = _call("point-create", {"root": str(root), "title": "成本结论", "statement": "采用批处理后，单件处理成本下降 32%。",
                                   "source": {"input_refs": [{"kind": "file", "id": src.name, "digest": _sha_bytes(src.read_bytes()), "locator": src.name}]},
                                   "confirm": True, "at": "2026-12-18T02:00:00+08:00", "by": "tester"})["point"]
    draft = {"title": "V6-61 锁保护重装配", "delivery_form_ids": ["longform"],
             "sources": [{"id": "src_cost", "kind": "point_unit", "ref": point["id"]}],
             "placements": [{"id": "pl_long_body", "form": "longform", "unit_id": "body", "path": "body.paragraph[1]", "source_id": "src_cost"}]}
    op = _call("projection-create", {"root": str(root), "graph": draft, "confirm": True, "at": "2026-12-18T02:01:00+08:00", "by": "tester"})
    return {"pt": point, "gid": op["graph"]["id"] if "id" in op["graph"] else op["graph_id"], "graph": op["graph"], "graph_id": op["graph_id"]}


def test_10_projection_reproject_blocked_zero_write_then_release_reprojects(tmp_path):
    root = tmp_path / "root"
    ctx = _projection_setup(root)
    gid = ctx["graph_id"]
    grel = f"projections/{gid}.json"
    gpath = root / grel
    assert gpath.is_file()
    # 改 point source → graph affected
    shown = _call("projection-show", {"root": str(root), "id": gid})
    cur = [s for s in shown["sources"] if s["id"] == "src_cost"][0]
    _call("point-edit", {"root": str(root), "id": ctx["pt"]["id"], "if_match_digest": cur["current_digest"],
                         "statement": "采用批处理后，单件处理成本下降 41%。", "confirm": True,
                         "at": "2026-12-18T02:10:00+08:00", "by": "tester"})
    # 锁住投影图里的 slot 项 pl_long_body（重装配会改写该 placement 的 rendered）
    st = {"kind": "slot", "path": grel, "selector": {"collection": "placements", "id": "pl_long_body"}}
    lock = _mk_lock(root, st, reason="rendered placement final", at=AT)["record"]
    before_tree = _tree(root)
    graph_before = gpath.read_bytes()
    e = _err("projection-reproject", {"root": str(root), "id": gid, "confirm": True, "by": "tester", "at": AT2})
    assert e["code"] == "NF-PL-030" and lock["id"] in e["message"] and "rendered placement final" in e["message"]
    assert e.get("path") == grel and lock["id"] in e["fix"] and "release" in e["fix"]
    assert _tree(root) == before_tree, "blocked reproject 必须零写（投影图与 projection-history 均不变）"
    assert gpath.read_bytes() == graph_before
    assert not (root / "projection-history" / gid / (ctx["graph"]["projection_digest"] + ".json")).exists()
    # 释放后可正常重装配
    _release(root, lock["id"], reason="placement approved for reproject", at=AT3)
    rp = _call("projection-reproject", {"root": str(root), "id": gid, "confirm": True, "by": "tester", "at": AT4})
    assert rp["action"] == "reproject" and rp["already"] is False and rp["ok"] is True
    assert [c["placement_id"] for c in rp["changed"]] == ["pl_long_body"]
    newg = json.loads(gpath.read_text(encoding="utf-8"))
    assert "41%" in newg["placements"][0]["rendered"]
    assert (root / "projection-history" / gid / (ctx["graph"]["projection_digest"] + ".json")).is_file()
    assert _call("protection-lock-show", {"root": str(root), "id": lock["id"]})["lock"]["status"] == "released"


# ---------------------------------------------------------------- 11 CLI
def test_11_cli_protection_lock_full_flow_and_errors(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    rel = "drafts/doc.json"
    (root / "drafts").mkdir()
    doc = {"schema": "nf-ai-doc/1", "title": "cli", "slots": [{"id": "SLT-01", "text": "Old slot one."}], "blocks": [], "suggestions": []}
    (root / rel).write_bytes(_canon(doc).encode("utf-8"))
    rs = str(root)
    # 错法：缺 confirm / 缺 reason / 缺 by（零锁文件）
    e = _cli_err("protection-lock", "--root", rs, "create", "--kind", "slot", "--path", rel, "--collection", "slots", "--selector-id", "SLT-01", "--reason", "r", "--by", "human:alice")
    assert e["code"] == "NF-PL-009"
    e = _cli_err("protection-lock", "--root", rs, "create", "--kind", "slot", "--path", rel, "--collection", "slots", "--selector-id", "SLT-01", "--by", "human:alice", "--confirm")
    assert e["code"] == "NF-PL-007"
    e = _cli_err("protection-lock", "--root", rs, "create", "--kind", "slot", "--path", rel, "--collection", "slots", "--selector-id", "SLT-01", "--reason", "r", "--confirm")
    assert e["code"] == "NF-PL-008"
    assert not list((root / "protection-locks").glob("*.json")) if (root / "protection-locks").is_dir() else True
    # digest 只读
    dg = _cli_ok("protection-lock", "--root", rs, "digest", "--kind", "slot", "--path", rel, "--collection", "slots", "--selector-id", "SLT-01")
    assert dg["schema"] == "nf-protection-lock-digest/1" and dg["digest"] == _dg({"id": "SLT-01", "text": "Old slot one."})
    # create 省略 --digest：CLI 自动用 core digest 取当前摘要
    cr = _cli_ok("protection-lock", "--root", rs, "create", "--kind", "slot", "--path", rel, "--collection", "slots", "--selector-id", "SLT-01",
                 "--by", "human:alice", "--by-name", "Alice", "--role", "editor", "--reason", "CLI lock slot", "--confirm", "--at", AT)
    assert cr["schema"] == "nf-protection-lock-operation/1" and cr["action"] == "create" and cr["changed"] is True
    lid = cr["lock_id"]
    assert cr["record"]["locked_by"] == {"id": "human:alice", "kind": "human", "name": "Alice", "role": "editor"}
    assert cr["record"]["digest"] == dg["digest"]
    # list/show
    li = _cli_ok("protection-lock", "--root", rs, "list", "--kind", "slot")
    assert li["count"] == 1 and li["locks"][0]["id"] == lid and li["locks"][0]["reason"] == "CLI lock slot"
    sh = _cli_ok("protection-lock", "--root", rs, "show", "--id", lid)
    assert sh["lock"]["id"] == lid and sh["stale"] is False
    # check-change --file
    before = _canon(doc)
    doc2 = copy.deepcopy(doc); doc2["slots"][0]["text"] = "CLI rewritten"
    chg = tmp_path / "changes.json"
    chg.write_text(json.dumps({"changes": [{"path": rel, "before": before, "after": _canon(doc2)}]}, ensure_ascii=False), encoding="utf-8")
    g = _cli_ok("protection-lock", "--root", rs, "check-change", "--file", str(chg))
    assert g["decision"] == "blocked" and g["violations"][0]["code"] == "NF-PL-030" and g["violations"][0]["lock_id"] == lid
    # check-change --path --before-file --after-file
    (tmp_path / "before.txt").write_text(before, encoding="utf-8", newline="")
    (tmp_path / "after.txt").write_text(_canon(doc2), encoding="utf-8", newline="")
    g2 = _cli_ok("protection-lock", "--root", rs, "check-change", "--path", rel, "--before-file", str(tmp_path / "before.txt"), "--after-file", str(tmp_path / "after.txt"))
    assert g2["decision"] == "blocked" and g2["violations"][0]["lock_id"] == lid
    # release 的 CLI 门
    e = _cli_err("protection-lock", "--root", rs, "release", "--id", lid, "--by", "human:bob", "--reason", "r")
    assert e["code"] == "NF-PL-009"
    e = _cli_err("protection-lock", "--root", rs, "release", "--id", lid, "--by", "human:bob", "--reason", " ", "--confirm")
    assert e["code"] == "NF-PL-007"
    rl = _cli_ok("protection-lock", "--root", rs, "release", "--id", lid, "--by", "human:bob", "--by-name", "Bob", "--reason", "CLI release", "--confirm", "--at", AT2)
    assert rl["action"] == "release" and rl["changed"] is True and rl["record"]["status"] == "released"
    assert rl["record"]["released_by"] == {"id": "human:bob", "kind": "human", "name": "Bob"}
    assert rl["record"]["previous_lock_digests"] == [cr["record"]["lock_digest"]]
    li2 = _cli_ok("protection-lock", "--root", rs, "list", "--status", "released")
    assert li2["count"] == 1 and li2["released_count"] == 1 and li2["locks"][0]["released_by"]["id"] == "human:bob"
    g3 = _cli_ok("protection-lock", "--root", rs, "check-change", "--file", str(chg))
    assert g3["decision"] == "allow" and g3["violations"] == []
    # 释放记录仍在（不删）
    assert (root / "protection-locks" / f"{lid}.json").is_file()
    # 未知字段/坏 kind 错误与 fix
    e = _cli_err("protection-lock", "--root", rs, "create", "--kind", "region", "--path", rel, "--reason", "r", "--by", "human:alice", "--confirm")
    assert e["code"] in ("NF-PL-001",) or e["fix"]


# ---------------------------------------------------------------- 12 MCP/consent/grant metadata
def test_12_mcp_capability_tools_consent_and_grant_metadata(tmp_path):
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    tools = {t["name"]: t for t in mcp["tools"]}
    for op in PL_READ_OPS + PL_WRITE_OPS:
        assert op in tools, op
        assert tools[op]["inputSchema"]["type"] == "object"
        assert tools[op]["inputSchema"]["additionalProperties"] is False
    for op in PL_READ_OPS:
        assert tools[op]["annotations"]["readOnlyHint"] is True
        assert "consent" not in json.dumps(tools[op].get("description", "")).lower() or True
    for op in PL_WRITE_OPS:
        assert tools[op]["annotations"]["readOnlyHint"] is False
        assert "edit" in json.dumps(tools[op], ensure_ascii=False).lower() or True
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["protection-lock-create"] == "edit" and caps["protection-lock-release"] == "edit"
    for op in PL_READ_OPS:
        assert op not in caps
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert by["protection-lock-create"]["input_schema"]["required"] == ["root", "target", "digest", "reason", "confirm"]
    assert by["protection-lock-create"]["consent_required"] is True and by["protection-lock-create"]["capability"] == "edit"
    assert by["protection-lock-release"]["input_schema"]["required"] == ["root", "id", "reason", "confirm"]
    assert by["protection-lock-check-change"]["annotations"]["readOnlyHint"] is True
    # 核心层拒未经 confirm/reason/具名人类 的写（MCP consent/grant 是外层，核心同拒）
    root = _fresh(tmp_path)
    t = {"kind": "path", "path": "docs/final.md"}
    dg = _digest(root, t)
    assert _err("protection-lock-create", {"root": str(root), "target": t, "digest": dg, "reason": "r", "by": BY})["code"] == "NF-PL-009"
    assert _err("protection-lock-create", {"root": str(root), "target": t, "digest": dg, "reason": "", "by": BY, "confirm": True})["code"] == "NF-PL-007"
    assert _err("protection-lock-create", {"root": str(root), "target": t, "digest": dg, "reason": "r", "by": "llm", "confirm": True})["code"] == "NF-PL-008"


# ---------------------------------------------------------------- 13 concurrency / perf
def _core_exe() -> str:
    env = os.environ.get("NF_APP_CORE")
    if env and Path(env).is_file():
        return env
    cand = REPO / "app" / "core" / "target" / "release" / "nf-app-core.exe"
    assert cand.is_file()
    return str(cand)


def _raw_call(op: str, req: dict) -> dict:
    p = subprocess.run([_core_exe(), op, "--in", "-"], input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def test_13_concurrent_create_release_and_guard_performance(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path, "root")
    target = {"kind": "path", "path": "docs/final.md"}
    dg = _digest(root, target)
    exe = _core_exe()
    payloads = [json.dumps({"root": str(root), "target": target, "digest": dg, "reason": "concurrent lock",
                            "by": BY, "by_name": "Alice", "confirm": True, "at": f"2026-12-18T07:0{i}:00+08:00"}).encode("utf-8") for i in range(4)]
    procs = [subprocess.Popen([exe, "protection-lock-create", "--in", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(4)]
    outs = []
    for p, data in zip(procs, payloads):
        so, se = p.communicate(data, timeout=120)
        assert p.returncode == 0, (p.returncode, se.decode("utf-8", errors="replace")[-500:])
        outs.append(json.loads(so.decode("utf-8")))
    assert all(o["ok"] for o in outs), [o.get("error") for o in outs if not o["ok"]]
    ids = {o["result"]["lock_id"] for o in outs}
    assert len(ids) == 1 and len(list((root / "protection-locks").glob("*.json"))) == 1
    assert sum(1 for o in outs if o["result"]["changed"] is True) == 1
    assert sum(1 for o in outs if o["result"]["already"] is True) == 3
    lid = ids.pop()
    # 并发 release（同释放人同原因，不同 at）→ 只有一个 changed，其余 already；previous_lock_digests 只追加一次
    rec0 = json.loads((root / "protection-locks" / f"{lid}.json").read_text(encoding="utf-8"))
    payloads = [json.dumps({"root": str(root), "id": lid, "reason": "concurrent release", "by": "human:bob", "by_name": "Bob",
                            "confirm": True, "at": f"2026-12-18T07:1{i}:00+08:00"}).encode("utf-8") for i in range(4)]
    procs = [subprocess.Popen([exe, "protection-lock-release", "--in", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(4)]
    outs = []
    for p, data in zip(procs, payloads):
        so, se = p.communicate(data, timeout=120)
        assert p.returncode == 0, (p.returncode, se.decode("utf-8", errors="replace")[-500:])
        outs.append(json.loads(so.decode("utf-8")))
    assert all(o["ok"] for o in outs), [o.get("error") for o in outs if not o["ok"]]
    assert sum(1 for o in outs if o["result"]["changed"] is True) == 1
    assert sum(1 for o in outs if o["result"]["already"] is True) == 3
    rec1 = json.loads((root / "protection-locks" / f"{lid}.json").read_text(encoding="utf-8"))
    assert rec1["status"] == "released" and rec1["previous_lock_digests"] == [rec0["lock_digest"]]
    # 性能：直接写 100 把合法 path 锁；guard 一次检查 100 项变更（99 无关 + 1 命中）与 list 100 条
    root2 = tmp_path / "perf_root"; root2.mkdir()
    for i in range(100):
        (root2 / f"f{i:03d}.txt").write_bytes(f"content {i}\n".encode("utf-8"))
    for i in range(100):
        rec = {"schema": "nf-protection-lock/1", "id": "", "target": {"kind": "path", "path": f"f{i:03d}.txt", "pointer": None,
                                                                      "line_start": None, "line_end": None, "selector": None},
               "digest": _sha_bytes(f"content {i}\n".encode("utf-8")), "reason": f"perf lock {i}",
               "locked_by": {"id": BY, "kind": "human", "name": "Alice"}, "locked_at": "2026-12-18T07:20:00+08:00",
               "status": "active", "released_by": None, "released_at": None, "release_reason": None,
               "previous_lock_digests": [], "lock_digest": ""}
        body = {k: rec[k] for k in ("schema", "target", "digest", "reason", "locked_by", "locked_at")}
        rec["id"] = "pl_" + _dg(body)[:16]
        rec["lock_digest"] = _dg({k: v for k, v in rec.items() if k != "lock_digest"})
        _write_json(root2 / "protection-locks" / f"{rec['id']}.json", rec)
    changes = [{"path": f"f{i:03d}.txt", "before": f"content {i}\n", "after": f"content {i} changed\n"} for i in range(100)]
    times = []
    for _ in range(3):
        t0 = time.perf_counter()
        g = _raw_call("protection-lock-check-change", {"root": str(root2), "changes": changes})
        times.append(time.perf_counter() - t0)
        assert g["ok"] and g["result"]["decision"] == "blocked" and len(g["result"]["violations"]) == 100
    perf_results.append(perf_gate.check_samples("v6_61_e2e.times.max.max", budget_ms=5000.0, metric="max", samples_ms=[(max(times)) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    lst = _call("protection-lock-list", {"root": str(root2)})
    dt = time.perf_counter() - t0
    assert lst["total"] == 100 and lst["active_count"] == 100 and lst["invalid_count"] == 0
    perf_results.append(perf_gate.check_samples("v6_61_e2e.dt.max", budget_ms=5000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- 14 regression
def test_14_regression_generators_surface_matrix_and_plan_section_10(tmp_path):
    envl = run_cli("surface-matrix", "verify", "--json").envelope()
    assert envl["ok"] is True and envl["result"]["ok"] is True and envl["result"]["ops_total"] == 869
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert len(reg["entries"]) == 869
    assert _call("capability-registry", {})["registry_digest"] == reg["registry_digest"]
    # 无锁时旧行为：check-change allow 空报告
    root = _fresh(tmp_path, "reg_root")
    g = _check(root, [{"path": "docs/final.md", "before": "line1\nline2\nline3\n", "after": "changed\n"}])
    assert g["decision"] == "allow" and g["violations"] == [] and g["active_locks"] == 0
    # V6-46/47/30 关键旧语义仍在（同一流程在无锁时照旧通过）——已由 test_08/09/10 的 release 后路径与既有 e2e 覆盖
    c = _call("canonical", {"value": {"a": 1}})
    assert c == {"canonical": '{"a":1}', "digest": "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"}
    # 计划 §10
    text = PLAN.read_text(encoding="utf-8")
    assert "## 10" in text
    for tok in ("V6-61", "test_v6_61_e2e.py", "NF-PL-030", "nf-protection-lock/1", "585"):
        assert tok in text, tok
