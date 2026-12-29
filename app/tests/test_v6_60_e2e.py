"""V6-60 我的动作（用户组合）e2e（14 道）。

覆盖：
1 schema/fixtures/registry/docs/errors/Studio 静态 + 生成器 --check；
2 save 命名参数化 + 默认值 + 同名唯一 + 幂等；
3 未知 op / my-action 嵌套 / script-shell-eval 后门 / 未知 placeholder / 坏 params 全拒且零写；
4 show 每步可见 op/有效参数/是否写/所需能力 + 缺参 unresolved + 历史版本；
5 update 新版本保留历史 + expected_version 冲突 + 改名唯一 + 坏规格零写；
6 只读动作 run 成功（无需 grant）：步骤结果/摘要/run record/run_digest/落盘；
7 多步顺序 + 类型化整值占位 + 写后读（同层真实落盘 task-center）；
8 写步骤不绕过门：缺 approve→NF-MA-030、缺/无效/denied/read_only grant→NF-MA-031、缺显式 confirm/reason→NF-MA-032 均在该步 blocked 不继续零写；
9 子 op 失败即停：定位 step id/op/code/message/fix + completed/pending/result_digest；CLI exit 1 保留 run record；
10 tamper：改 action/version 文件、id 与文件名不符 → NF-MA-007 fail-closed，list invalid；
11 CLI 契约：save --confirm/--reason 门、save/list/show/update/run、缺参 exit 2、dev run 外层同意；
12 registry/MCP/consent 元数据 parity（579 op）；
13 性能：64 步 show / 12 步 run / 30 动作 list；
14 回归：surface-matrix verify、canonical/action-kinds/task-center 旧语义、计划 §10。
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

FIX = REPO / "app" / "fixtures" / "my-action"
PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V6-60_MY_ACTIONS_TOP_BENCHMARK.md"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"
MA_SCHEMAS = ["nf-my-action", "nf-my-action-operation", "nf-my-action-list", "nf-my-action-show", "nf-my-action-run"]
MA_ERROR_CODES = ["NF-MA-001", "NF-MA-002", "NF-MA-003", "NF-MA-004", "NF-MA-005", "NF-MA-006", "NF-MA-007",
                  "NF-MA-008", "NF-MA-009", "NF-MA-010", "NF-MA-011", "NF-MA-012", "NF-MA-020", "NF-MA-021",
                  "NF-MA-022", "NF-MA-030", "NF-MA-031", "NF-MA-032", "NF-MA-040", "NF-MA-041", "NF-MA-043", "NF-MA-044"]


def _dg(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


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


def _read_spec() -> dict:
    return json.loads((FIX / "read-proof.json").read_text(encoding="utf-8"))


def _write_spec() -> dict:
    return json.loads((FIX / "write-proof.json").read_text(encoding="utf-8"))


def _save(root: Path, spec: dict, **kw) -> dict:
    req = {"root": str(root), "action": spec, "confirm": True, "reason": "e2e save",
           "by": "v6-60-e2e", "at": "2026-12-18T06:00:00+08:00"}
    req.update(kw)
    return _call("my-action-save", req)


def _run(root: Path, **kw) -> dict:
    req = {"root": str(root), "by": "v6-60-e2e"}
    req.update(kw)
    return _call("my-action-run", req)


def _grant(tmp: Path, granted, denied=None, read_only=None, name: str = "grant.json") -> Path:
    doc = {"schema": "nf-capability-grant/1", "session": "v660-e2e",
           "actor": {"kind": "human", "id": "tester"}, "granted": list(granted), "denied": list(denied or [])}
    if read_only is not None:
        doc["read_only"] = read_only
    p = tmp / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def _root_s(p: Path) -> str:
    return str(p).replace("\\", "/")


# ---------------------------------------------------------------- 1
def test_01_schema_fixtures_registry_docs_errors_and_studio_static():
    for stem in MA_SCHEMAS:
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
    for code in MA_ERROR_CODES:
        assert code in codes, code
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 862
    for op in ("my-action-save", "my-action-update", "my-action-list", "my-action-show", "my-action-run"):
        assert op in by, op
        assert by[op]["surfaces"]["cli"] and by[op]["surfaces"]["mcp"], op
    for op, cap in (("my-action-save", "edit"), ("my-action-update", "edit"), ("my-action-run", "run")):
        assert by[op]["annotations"]["readOnlyHint"] is False and by[op]["side_effect"] == "fs_write", op
        assert by[op]["consent_required"] is True and by[op]["capability"] == cap, op
        assert any(x["name"].endswith("-real") for x in by[op]["examples"]), (op, "缺实跑 golden 例")
    for op in ("my-action-list", "my-action-show"):
        assert by[op]["annotations"]["readOnlyHint"] is True and by[op]["side_effect"] == "none", op
        assert by[op]["consent_required"] is False and by[op]["capability"] is None, op
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 56. " in cli_doc and "nf my-action" in cli_doc and "nf-my-action/1" in cli_doc
    for tok in ("my-action-save", "my-action-update", "my-action-run", "my-action-show", "NF-MA-030",
                "NF-MA-031", "NF-MA-032", "nf-my-action-run/1", "{{param}}"):
        assert tok in cli_doc, tok
    # Studio 静态接线（读前端源码/C# 字面调用；未构建 WinUI）
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "MyActionsService.cs").read_text(encoding="utf-8")
    for op in ("my-action-save", "my-action-update", "my-action-list", "my-action-show", "my-action-run"):
        assert f'Call("{op}"' in svc, op
    page_xaml = (win / "NFStudio.App" / "Pages" / "MyActionsPage.xaml").read_text(encoding="utf-8")
    page_cs = (win / "NFStudio.App" / "Pages" / "MyActionsPage.xaml.cs").read_text(encoding="utf-8")
    # P1-4/UX P0-1：NF-MA- 码族等文案在 zh-CN resw；与已迁出的领域 Text 一起，从页面引用 key 读回真实文案。
    ma_domain = "\n".join(p.read_text(encoding="utf-8") for p in sorted((win / "NFStudio.App.Core" / "Domain" / "MyActions").glob("*.cs")))
    copy = ux_copy(page_cs, ma_domain)
    for tok in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "TabIndex="):
        assert tok in page_xaml, tok
    for tok in ("approve_steps", "ApprovedSteps", "NF-MA-"):
        assert tok.lower() in (page_cs + page_xaml + copy).lower(), tok
    pal_xaml = (win / "NFStudio.App" / "Pages" / "CommandPalettePage.xaml").read_text(encoding="utf-8")
    pal_cs = (win / "NFStudio.App" / "Pages" / "CommandPalettePage.xaml.cs").read_text(encoding="utf-8")
    assert "MyActionsList" in pal_xaml and "LoadMyActions" in pal_cs and "MyActionsPage" in pal_cs
    assert "MyActionsService? MyActions" in (win / "NFStudio.App" / "AppServices.cs").read_text(encoding="utf-8")
    assert "MyActionsNav" in (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    assert "OnMyActions" in (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    # 生成器 --check（逐字节一致）
    for script, extra in (("scripts/nf_tools.py", ["--check"]), ("scripts/nf_capabilities.py", ["--check"]),
                          ("scripts/agent_tools.py", ["--check"]), ("app/scripts/app_ops.py", ["--check"]),
                          ("scripts/nf_surface_matrix.py", ["--check"])):
        proc = subprocess.run([sys.executable, "-X", "utf8", str(REPO / script), *extra], cwd=str(REPO),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        assert proc.returncode == 0, (script, proc.stdout[-500:], proc.stderr[-500:])


# ---------------------------------------------------------------- 2
def test_02_save_named_params_defaults_uniqueness_idempotent(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    spec = _read_spec(); spec["name"] = "daily-proof"
    res = _save(root, spec, at="2026-12-18T06:10:00+08:00")
    assert res["schema"] == "nf-my-action-operation/1" and res["action"] == "save"
    assert res["ok"] is True and res["already"] is False and res["changed"] is True and res["confirm"] is True
    assert res["version"] == 1 and res["previous_version"] is None
    aid = res["action_id"]; assert aid.startswith("ma_") and len(aid) == 19
    rec = res["record"]
    assert rec["schema"] == "nf-my-action/1" and rec["id"] == aid and rec["name"] == "daily-proof" and rec["version"] == 1
    body = {k: v for k, v in rec.items() if k != "action_digest"}
    assert rec["action_digest"] == _dg(body) == res["action_digest"]
    assert res["history"] == [{"version": 1, "action_digest": rec["action_digest"], "updated_at": rec["updated_at"],
                               "by": "v6-60-e2e", "path": f"my-actions/versions/{aid}/v1.json"}]
    assert _dg({k: v for k, v in res.items() if k != "receipt_digest"}) == res["receipt_digest"]
    on_disk = json.loads((root / "my-actions" / "actions" / f"{aid}.json").read_text(encoding="utf-8"))
    assert on_disk == rec
    assert json.loads((root / "my-actions" / "versions" / aid / "v1.json").read_text(encoding="utf-8")) == rec
    p0, p1 = rec["params"]
    assert p0 == {"name": "topic", "type": "string", "required": True, "description": "主题文本"}
    assert p1 == {"name": "limit", "type": "integer", "required": False, "default": 2, "description": "整数默认参数"}
    res2 = _save(root, spec, at="2026-12-18T06:10:05+08:00")
    assert res2["already"] is True and res2["changed"] is False and res2["version"] == 1
    assert res2["action_id"] == aid and res2["action_digest"] == res["action_digest"]
    assert len(res2["history"]) == 1 and res2["at"] == "2026-12-18T06:10:00+08:00"
    spec2 = copy.deepcopy(spec); spec2["description"] = "different content same name"
    err = _err("my-action-save", {"root": str(root), "action": spec2, "confirm": True, "reason": "dup"})
    assert err["code"] == "NF-MA-003" and "update" in err["fix"]
    assert len(list((root / "my-actions" / "actions").glob("*.json"))) == 1
    root2 = tmp_path / "root2"; root2.mkdir()
    assert _err("my-action-save", {"root": str(root2), "action": spec, "confirm": False, "reason": "x"})["code"] == "NF-MA-004"
    assert _err("my-action-save", {"root": str(root2), "action": spec, "confirm": True, "reason": "   "})["code"] == "NF-MA-005"
    assert not (root2 / "my-actions").exists()
    lst = _call("my-action-list", {"root": str(root)})
    assert lst["schema"] == "nf-my-action-list/1" and lst["count"] == 1 and lst["total"] == 1 and lst["invalid_count"] == 0
    assert _dg({k: v for k, v in lst.items() if k != "list_digest"}) == lst["list_digest"]
    a = lst["actions"][0]
    assert (a["id"], a["name"], a["version"], a["param_count"], a["step_count"], a["write_step_count"]) == (aid, "daily-proof", 1, 2, 2, 0)
    assert a["action_digest"] == rec["action_digest"] and a["path"] == f"my-actions/actions/{aid}.json"
    sh = _call("my-action-show", {"root": str(root), "name": "daily-proof", "params": {"topic": "hello"}})
    assert sh["action"]["id"] == aid and sh["source"] == "latest" and sh["all_valid"] is True
    sh_by_id = _call("my-action-show", {"root": str(root), "id": aid})
    assert sh_by_id["action"]["action_digest"] == rec["action_digest"]
    other = _read_spec(); other["name"] = "other-proof"
    _save(root, other, at="2026-12-18T06:11:00+08:00")
    err = _err("my-action-update", {"root": str(root), "name": "other-proof", "action": spec, "confirm": True, "reason": "rename"})
    assert err["code"] == "NF-MA-003"


# ---------------------------------------------------------------- 3
def test_03_unknown_op_nested_backdoor_placeholder_bad_params_rejected_zero_write(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    def bad(action, code, label):
        err = _err("my-action-save", {"root": str(root), "action": action, "confirm": True, "reason": "bad " + label})
        assert err["code"] == code, (label, err)
        assert not (root / "my-actions").exists(), (label, "坏定义必须零写")
    base = _read_spec()
    s = copy.deepcopy(base); s["steps"][0]["op"] = "no-such-registered-op"
    bad(s, "NF-MA-011", "unknown op")
    s = copy.deepcopy(base); s["steps"][1]["op"] = "my-action-run"
    bad(s, "NF-MA-011", "nested my-action op")
    s = copy.deepcopy(base); s["steps"][0]["op"] = "my-action-list"
    bad(s, "NF-MA-011", "nested my-action list")
    s = copy.deepcopy(base); s["steps"][0]["script"] = "echo hi"
    bad(s, "NF-MA-010", "step script")
    s = copy.deepcopy(base); s["shell"] = "pwsh"
    bad(s, "NF-MA-010", "action shell")
    s = copy.deepcopy(base); s["eval"] = "1+1"
    bad(s, "NF-MA-010", "action eval")
    s = copy.deepcopy(base); s["steps"][0]["args"] = {"value": "{{unknown_param}}"}
    bad(s, "NF-MA-012", "undeclared placeholder")
    s = copy.deepcopy(base); s["steps"][0]["args"] = {"value": "{{topic"}
    bad(s, "NF-MA-012", "unclosed brace")
    s = copy.deepcopy(base); s["steps"][0]["args"] = {"value": "x}}y"}
    bad(s, "NF-MA-012", "stray close brace")
    s = copy.deepcopy(base); s["params"].append({"name": "obj", "type": "object", "required": False, "default": {"a": 1}})
    s["steps"][0]["args"] = {"value": "topic-{{obj}}"}
    bad(s, "NF-MA-012", "object embedded in text")
    s = copy.deepcopy(base); s["params"].append({"name": "topic", "type": "string", "required": False})
    bad(s, "NF-MA-010", "duplicate param name")
    s = copy.deepcopy(base); s["params"][1]["type"] = "number"
    bad(s, "NF-MA-010", "bad param type")
    s = copy.deepcopy(base); s["params"][1]["required"] = True
    bad(s, "NF-MA-010", "required with default")
    s = copy.deepcopy(base); s["params"][1]["default"] = "two"
    bad(s, "NF-MA-010", "default type mismatch")
    s = copy.deepcopy(base); s["steps"] = []
    bad(s, "NF-MA-010", "empty steps")
    s = copy.deepcopy(base); s["steps"][1]["id"] = "s1"
    bad(s, "NF-MA-010", "duplicate step id")
    s = copy.deepcopy(base); s["steps"][0]["args"] = {"value": {"n": 1.5}}
    bad(s, "NF-MA-010", "float args")
    res = _save(root, _read_spec(), at="2026-12-18T06:20:00+08:00")
    assert res["changed"] is True
    err = _err("my-action-run", {"root": str(root), "name": "read-proof", "params": {}})
    assert err["code"] == "NF-MA-020" and "topic" in err["message"]
    err = _err("my-action-run", {"root": str(root), "name": "read-proof", "params": {"topic": "x", "nope": 1}})
    assert err["code"] == "NF-MA-021"
    err = _err("my-action-run", {"root": str(root), "name": "read-proof", "params": {"topic": 7}})
    assert err["code"] == "NF-MA-022"
    err = _err("my-action-run", {"root": str(root), "name": "read-proof", "params": {"topic": "x", "limit": 1.5}})
    assert err["code"] == "NF-MA-022"
    err = _err("my-action-run", {"root": str(root), "name": "read-proof", "params": {"topic": "x", "limit": None}})
    assert err["code"] == "NF-MA-022"
    assert not (root / "my-actions" / "runs").exists(), "参数校验失败不得产生 run record / 执行步骤"


# ---------------------------------------------------------------- 4
def test_04_show_step_visibility_effective_args_write_flag_and_unresolved(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    res = _save(root, _read_spec(), at="2026-12-18T06:30:00+08:00")
    sh = _call("my-action-show", {"root": str(root), "name": "read-proof"})
    assert sh["all_valid"] is False and sh["params"]["missing"] == ["topic"]
    assert sh["params"]["effective"] == {"limit": 2} and sh["params"]["issues"] == []
    st0, st1 = sh["steps"]
    assert st0["unresolved"] == ["topic"] and st0["valid"] is False and st0["write"] is False and st0["capability"] is None
    assert st0["effective_args"] == {"value": {"topic": "{{topic}}"}}
    assert st0["label"] == "规范化主题" and st0["why"] == "只读步骤直接执行" and st0["issues"][0]["code"] == "NF-MA-020"
    assert st1["unresolved"] == ["topic"] and st1["effective_args"] == {"value": {"topic": "{{topic}}", "limit": 2}}
    assert _dg({k: v for k, v in sh.items() if k != "show_digest"}) == sh["show_digest"]
    sh2 = _call("my-action-show", {"root": str(root), "name": "read-proof", "params": {"topic": "hello"}})
    assert sh2["all_valid"] is True and sh2["params"]["missing"] == [] and sh2["params"]["effective"] == {"limit": 2, "topic": "hello"}
    e0 = sh2["steps"][0]["effective_args"]; e1 = sh2["steps"][1]["effective_args"]
    assert e0 == {"value": {"topic": "hello"}} and e1 == {"value": {"topic": "hello", "limit": 2}}
    assert isinstance(e1["value"]["limit"], int) and not isinstance(e1["value"]["limit"], bool)
    assert sh2["steps"][0]["effective_args_digest"] == _dg(e0) and sh2["steps"][1]["effective_args_digest"] == _dg(e1)
    assert sh2["steps"][0]["args"] == {"value": {"topic": "{{topic}}"}}, "原始模板 args 仍可见"
    _save(root, _write_spec(), at="2026-12-18T06:31:00+08:00")
    shw = _call("my-action-show", {"root": str(root), "name": "write-proof", "params": {"root": _root_s(root)}})
    assert shw["all_valid"] is True
    w = [(s["id"], s["op"], s["write"], s["capability"]) for s in shw["steps"]]
    assert w == [("s1", "canonical", False, None), ("s2", "task-center-submit", True, "edit"),
                 ("s3", "task-center-list", False, None)]
    assert shw["steps"][1]["effective_args"]["root"] == _root_s(root)
    assert shw["steps"][1]["effective_args"]["confirm"] is True and shw["steps"][1]["effective_args"]["reason"]
    sh3 = _call("my-action-show", {"root": str(root), "name": "read-proof", "params": {"topic": "x", "bogus": 1}})
    assert sh3["all_valid"] is False and sh3["params"]["unknown"] == ["bogus"]
    assert any(i["code"] == "NF-MA-021" for i in sh3["params"]["issues"])
    sh4 = _call("my-action-show", {"root": str(root), "name": "read-proof", "params": {"topic": 7}})
    assert sh4["all_valid"] is False and any(i["code"] == "NF-MA-022" for i in sh4["params"]["issues"])
    assert sh4["steps"][0]["valid"] is False and sh4["steps"][0]["issues"]
    assert _err("my-action-show", {"root": str(root), "name": "no-such-action"})["code"] == "NF-MA-002"


# ---------------------------------------------------------------- 5
def test_05_update_new_version_history_expected_version_and_bad_spec_zero_write(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    spec = _read_spec()
    res1 = _save(root, spec, at="2026-12-18T06:40:00+08:00")
    aid = res1["action_id"]; ad1 = res1["action_digest"]
    spec2 = copy.deepcopy(spec)
    spec2["description"] = "v2 changed description"
    spec2["params"][1]["default"] = 5
    spec2["steps"][0]["label"] = "规范化（改标签）"
    up = _call("my-action-update", {"root": str(root), "name": "read-proof", "action": spec2, "expected_version": 1,
                                    "confirm": True, "reason": "e2e update v2", "by": "v6-60-e2e",
                                    "at": "2026-12-18T06:41:00+08:00"})
    assert up["schema"] == "nf-my-action-operation/1" and up["action"] == "update" and up["changed"] is True
    assert up["version"] == 2 and up["previous_version"] == 1 and up["already"] is False
    assert [h["version"] for h in up["history"]] == [1, 2] and up["history"][0]["action_digest"] == ad1
    rec = up["record"]
    assert rec["id"] == aid and rec["version"] == 2 and rec["created_at"] == "2026-12-18T06:40:00+08:00"
    assert rec["updated_at"] == "2026-12-18T06:41:00+08:00" and rec["action_digest"] == up["action_digest"] != ad1
    assert _dg({k: v for k, v in rec.items() if k != "action_digest"}) == rec["action_digest"]
    assert _dg({k: v for k, v in up.items() if k != "receipt_digest"}) == up["receipt_digest"]
    sh_latest = _call("my-action-show", {"root": str(root), "name": "read-proof", "params": {"topic": "x"}})
    assert sh_latest["version"] == 2 and sh_latest["action"]["description"] == "v2 changed description"
    assert sh_latest["params"]["effective"]["limit"] == 5
    sh_v1 = _call("my-action-show", {"root": str(root), "name": "read-proof", "version": 1, "params": {"topic": "x"}})
    assert sh_v1["source"] == "version" and sh_v1["version"] == 1 and sh_v1["action"]["action_digest"] == ad1
    assert sh_v1["params"]["effective"]["limit"] == 2 and sh_v1["action"]["description"] != "v2 changed description"
    assert json.loads((root / "my-actions" / "versions" / aid / "v1.json").read_text(encoding="utf-8"))["action_digest"] == ad1
    up_same = _call("my-action-update", {"root": str(root), "id": aid, "action": spec2, "confirm": True, "reason": "same",
                                          "at": "2026-12-18T06:42:00+08:00"})
    assert up_same["already"] is True and up_same["changed"] is False and up_same["version"] == 2 and len(up_same["history"]) == 2
    assert not (root / "my-actions" / "versions" / aid / "v3.json").exists()
    spec3 = copy.deepcopy(spec2); spec3["description"] = "v3 attempt"
    err = _err("my-action-update", {"root": str(root), "name": "read-proof", "action": spec3, "expected_version": 1,
                                    "confirm": True, "reason": "stale"})
    assert err["code"] == "NF-MA-009"
    assert not (root / "my-actions" / "versions" / aid / "v3.json").exists()
    bad = copy.deepcopy(spec2); bad["steps"][0]["op"] = "ghost-op"
    assert _err("my-action-update", {"root": str(root), "name": "read-proof", "action": bad, "confirm": True, "reason": "bad"})["code"] == "NF-MA-011"
    assert _call("my-action-show", {"root": str(root), "name": "read-proof"})["version"] == 2
    ren = copy.deepcopy(spec2); ren["name"] = "read-proof-renamed"
    up_ren = _call("my-action-update", {"root": str(root), "name": "read-proof", "action": ren, "confirm": True, "reason": "rename",
                                        "at": "2026-12-18T06:43:00+08:00"})
    assert up_ren["version"] == 3 and up_ren["name"] == "read-proof-renamed"
    assert _call("my-action-list", {"root": str(root)})["actions"][0]["name"] == "read-proof-renamed"
    fresh = _read_spec()
    res_new = _save(root, fresh, at="2026-12-18T06:44:00+08:00")
    assert res_new["action_id"] != aid and res_new["changed"] is True
    assert _err("my-action-show", {"root": str(root), "name": "read-proof", "version": 9})["code"] == "NF-MA-008"
    assert _err("my-action-update", {"root": str(root), "name": "ghost", "action": spec, "confirm": True, "reason": "x"})["code"] == "NF-MA-002"


# ---------------------------------------------------------------- 6
def test_06_read_run_success_record_digests_and_persistence(tmp_path, monkeypatch):
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    root = tmp_path / "root"; root.mkdir()
    sv = _save(root, _read_spec(), at="2026-12-18T06:50:00+08:00")
    rec = sv["record"]
    run = _run(root, name="read-proof", params={"topic": "hello"}, at="2026-12-18T06:51:00+08:00")
    assert run["schema"] == "nf-my-action-run/1" and run["status"] == "succeeded" and run["error"] is None
    assert run["action_id"] == rec["id"] and run["action_name"] == "read-proof" and run["action_version"] == 1
    assert run["action_digest"] == rec["action_digest"]
    assert run["params_digest"] == _dg({"limit": 2, "topic": "hello"}) and run["param_names"] == ["limit", "topic"]
    assert run["approve_steps"] == [] and run["write_steps"] == []
    assert run["completed_steps"] == ["s1", "s2"] and run["pending_steps"] == [] and run["at"] == "2026-12-18T06:51:00+08:00" and run["by"] == "v6-60-e2e"
    assert len(run["steps"]) == 2
    for i, st in enumerate(run["steps"]):
        assert st["index"] == i and st["status"] == "succeeded" and st["write"] is False and st["error"] is None
        assert st["result_digest"] == _dg(st["result"]) and len(st["effective_args_digest"]) == 64
        assert st["capability"] is None
    assert run["steps"][0]["result"]["canonical"] == '{"topic":"hello"}'
    assert run["steps"][1]["result"]["canonical"] == '{"limit":2,"topic":"hello"}'
    assert run["steps"][1]["result"]["digest"] == _dg({"limit": 2, "topic": "hello"})
    body = {k: v for k, v in run.items() if k not in ("run_id", "run_digest")}
    assert run["run_digest"] == _dg(body) and run["run_id"] == "mar_" + run["run_digest"][:16]
    p = root / "my-actions" / "runs" / (run["run_id"] + ".json")
    assert p.exists()
    assert p.read_text(encoding="utf-8") == _canon(run), "run record 落盘 canonical 且与返回一致"
    again = _run(root, name="read-proof", params={"topic": "hello"}, at="2026-12-18T06:51:00+08:00")
    assert again["run_id"] == run["run_id"] and again["run_digest"] == run["run_digest"]
    later = _run(root, name="read-proof", params={"topic": "hello"}, at="2026-12-18T06:52:00+08:00")
    assert later["run_id"] != run["run_id"] and later["run_digest"] != run["run_digest"]
    assert len(list((root / "my-actions" / "runs").glob("*.json"))) == 2
    v1 = _run(root, name="read-proof", version=1, params={"topic": "hello"}, at="2026-12-18T06:53:00+08:00")
    assert v1["status"] == "succeeded" and v1["action_version"] == 1
    cli = run_cli("my-action", "run", "read-proof", "--root", str(root), "--param", "topic=cli-hello", "--json",
                  env={"NF_CAPABILITY_GRANT": ""})
    envl = cli.envelope()
    assert envl["ok"] is True and envl["exit"] == 0 and envl["result"]["status"] == "succeeded"
    assert envl["result"]["steps"][0]["result"]["canonical"] == '{"topic":"cli-hello"}'


# ---------------------------------------------------------------- 7
def test_07_multi_step_order_typed_placeholders_and_write_then_read(tmp_path, monkeypatch):
    root = tmp_path / "root"; root.mkdir()
    spec = {"name": "typed-demo", "description": "typed placeholders", "params": [
        {"name": "s", "type": "string", "required": True}, {"name": "i", "type": "integer", "required": True},
        {"name": "b", "type": "boolean", "required": True}, {"name": "o", "type": "object", "required": True},
        {"name": "a", "type": "array", "required": True}],
        "steps": [{"id": "one", "op": "canonical", "args": {"value": {"s": "{{s}}", "i": "{{i}}", "b": "{{b}}", "o": "{{o}}", "a": "{{a}}"}}}]}
    _save(root, spec, at="2026-12-18T07:00:00+08:00")
    r1 = _run(root, name="typed-demo", params={"s": "txt", "i": 7, "b": True, "o": {"k": "v"}, "a": [3, 1, 2]},
              at="2026-12-18T07:01:00+08:00")
    assert r1["status"] == "succeeded"
    val = {"s": "txt", "i": 7, "b": True, "o": {"k": "v"}, "a": [3, 1, 2]}
    assert r1["steps"][0]["result"]["canonical"] == _canon(val)
    _save(root, _write_spec(), at="2026-12-18T07:02:00+08:00")
    grant = _grant(tmp_path, ["edit"])
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    r = _run(root, name="write-proof", params={"root": _root_s(root), "note": "seq-proof"}, approve_steps=["s2"],
             at="2026-12-18T07:03:00+08:00")
    assert r["status"] == "succeeded", r
    assert r["completed_steps"] == ["s1", "s2", "s3"] and r["pending_steps"] == []
    assert r["write_steps"] == ["s2"] and r["approve_steps"] == ["s2"]
    assert [s["status"] for s in r["steps"]] == ["succeeded", "succeeded", "succeeded"]
    assert [s["write"] for s in r["steps"]] == [False, True, False]
    sub = r["steps"][1]["result"]
    assert sub["schema"] == "nf-task-center-operation/1" and sub["action"] == "submit"
    assert sub["task"]["title"] == "seq-proof" and sub["task"]["kind"] == "import"
    assert (root / "task-center" / "tasks" / (sub["task"]["id"] + ".json")).exists()
    lst = r["steps"][2]["result"]
    assert lst["schema"] == "nf-task-center-list/1" and lst["count"] == 1
    assert lst["tasks"][0]["id"] == sub["task"]["id"], "s3 必须看到 s2 刚写出的任务（按序执行）"
    assert r["steps"][2]["result_digest"] == _dg(lst)


# ---------------------------------------------------------------- 8
def test_08_write_step_consent_and_confirm_gates_not_bypassed(tmp_path, monkeypatch):
    root = tmp_path / "root"; root.mkdir()
    _save(root, _write_spec(), at="2026-12-18T07:10:00+08:00")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", "")
    root_s = _root_s(root)
    # (a) 缺 approve → s2 blocked NF-MA-030；s1 已完成、s3 未执行、零写 task-center
    r = _run(root, name="write-proof", params={"root": root_s}, at="2026-12-18T07:11:00+08:00")
    assert r["status"] == "blocked" and r["completed_steps"] == ["s1"] and r["pending_steps"] == ["s3"]
    assert [s["id"] for s in r["steps"]] == ["s1", "s2"] and [s["status"] for s in r["steps"]] == ["succeeded", "blocked"]
    e = r["error"]; assert e["step_id"] == "s2" and e["step_index"] == 1 and e["op"] == "task-center-submit"
    assert e["code"] == "NF-MA-030" and "approve" in e["message"] and e["fix"]
    assert r["steps"][1]["error"]["code"] == "NF-MA-030" and r["steps"][1]["result"] is None and r["steps"][1]["result_digest"] is None
    assert not (root / "task-center").exists(), "写步骤 blocked 必须零写"
    saved = _call("my-action-show", {"root": str(root), "name": "write-proof"})["action"]
    orig_args = saved["steps"][1]["args"]
    preview = _call("my-action-show", {"root": str(root), "name": "write-proof", "params": {"root": root_s}})
    expected_args = preview["steps"][1]["effective_args"]
    assert set(expected_args) == set(orig_args), "未自动添加 confirm/reason 等任何字段"
    assert r["steps"][1]["effective_args_digest"] == _dg(expected_args) == preview["steps"][1]["effective_args_digest"]
    # (b) 有 approve 但无 grant → blocked NF-MA-031 零写
    r = _run(root, name="write-proof", params={"root": root_s}, approve_steps=["s2"], at="2026-12-18T07:12:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-031" and r["error"]["step_id"] == "s2"
    assert "NF-AUTH-001" in r["error"]["message"] and r["pending_steps"] == ["s3"]
    assert not (root / "task-center").exists()
    # (c) grant 未被授予 / denied 优先 / read_only 会话 → blocked NF-MA-031
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(_grant(tmp_path, ["run"], name="g_noedit.json")))
    r = _run(root, name="write-proof", params={"root": root_s}, approve_steps=["s2"], at="2026-12-18T07:13:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-031" and not (root / "task-center").exists()
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(_grant(tmp_path, ["edit"], denied=["edit"], name="g_denied.json")))
    r = _run(root, name="write-proof", params={"root": root_s}, approve_steps=["s2"], at="2026-12-18T07:14:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-031"
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(_grant(tmp_path, ["edit"], read_only=True, name="g_ro.json")))
    r = _run(root, name="write-proof", params={"root": root_s}, approve_steps=["s2"], at="2026-12-18T07:15:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-031"
    bad_grant = tmp_path / "g_bad.json"; bad_grant.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(bad_grant))
    r = _run(root, name="write-proof", params={"root": root_s}, approve_steps=["s2"], at="2026-12-18T07:16:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-031"
    assert not (root / "task-center").exists()
    # (d) 有效参数缺显式 confirm / reason 空 → blocked NF-MA-032 不自动注入
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(_grant(tmp_path, ["edit"], name="g_ok.json")))
    noc = _write_spec(); noc["name"] = "write-noconfirm"
    del noc["steps"][1]["args"]["confirm"]
    _save(root, noc, at="2026-12-18T07:17:00+08:00")
    r = _run(root, name="write-noconfirm", params={"root": root_s}, approve_steps=["s2"], at="2026-12-18T07:18:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-032" and r["error"]["step_id"] == "s2"
    assert "confirm" in r["error"]["message"] and "不自动" in r["error"]["message"]
    assert not (root / "task-center").exists()
    nor = _write_spec(); nor["name"] = "write-noreason"
    nor["steps"][1]["args"]["reason"] = "   "
    _save(root, nor, at="2026-12-18T07:19:00+08:00")
    r = _run(root, name="write-noreason", params={"root": root_s}, approve_steps=["s2"], at="2026-12-18T07:20:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-032" and "reason" in r["error"]["message"]
    assert not (root / "task-center").exists()
    # (e) confirm 通过显式 boolean 参数传入（默认 false → blocked；传 true 且 approve+grant → 成功）
    par = _write_spec(); par["name"] = "write-paramconfirm"
    par["params"].append({"name": "allow", "type": "boolean", "required": False, "default": False})
    par["steps"][1]["args"]["confirm"] = "{{allow}}"
    _save(root, par, at="2026-12-18T07:21:00+08:00")
    r = _run(root, name="write-paramconfirm", params={"root": root_s}, approve_steps=["s2"], at="2026-12-18T07:22:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-032" and not (root / "task-center").exists()
    r = _run(root, name="write-paramconfirm", params={"root": root_s, "allow": True}, approve_steps=["s2"], at="2026-12-18T07:23:00+08:00")
    assert r["status"] == "succeeded" and (root / "task-center" / "tasks").is_dir()
    # (f) 只批准其它步骤不批准 s2 → 仍 blocked NF-MA-030
    r = _run(root, name="write-proof", params={"root": root_s}, approve_steps=["s1", "s3"], at="2026-12-18T07:24:00+08:00")
    assert r["status"] == "blocked" and r["error"]["code"] == "NF-MA-030"
    assert _err("my-action-run", {"root": str(root), "name": "write-proof", "params": {"root": root_s},
                                  "approve_steps": ["nope"]})["code"] == "NF-MA-001"
    # CLI 不绕过：无 --approve → exit 1 NF-MA-030，result 保留 run record；有 --approve+grant → exit 0
    envgrant = {"NF_CAPABILITY_GRANT": str(tmp_path / "g_ok.json")}
    cli = run_cli("my-action", "run", "write-proof", "--root", str(root), "--params", json.dumps({"root": root_s}),
                  "--at", "2026-12-18T07:25:00+08:00", "--json", env=envgrant)
    envl = cli.envelope()
    assert envl["ok"] is False and envl["exit"] == 1 and envl["error"]["code"] == "NF-MA-030"
    assert "s2" in envl["error"]["message"] and "task-center-submit" in envl["error"]["message"]
    assert envl["result"]["status"] == "blocked" and envl["result"]["pending_steps"] == ["s3"]
    cli = run_cli("my-action", "run", "write-proof", "--root", str(root), "--params", json.dumps({"root": root_s}),
                  "--approve", "s2", "--at", "2026-12-18T07:26:00+08:00", "--json", env=envgrant)
    envl = cli.envelope()
    assert envl["ok"] is True and envl["exit"] == 0 and envl["result"]["status"] == "succeeded"
    cli = run_cli("my-action", "run", "write-proof", "--root", str(root), "--params", json.dumps({"root": root_s}),
                  "--approve", "s2", "--at", "2026-12-18T07:27:00+08:00", "--json", env={"NF_CAPABILITY_GRANT": ""})
    envl = cli.envelope()
    assert envl["exit"] == 1 and envl["error"]["code"] == "NF-MA-031" and envl["result"]["status"] == "blocked"


# ---------------------------------------------------------------- 9
def test_09_failure_stops_and_locates_step_id_op_code_message_fix(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    fail = {"name": "fail-demo", "description": "s2 fails", "params": [{"name": "topic", "type": "string", "required": True}],
            "steps": [{"id": "s1", "op": "canonical", "args": {"value": {"topic": "{{topic}}"}}},
                      {"id": "s2", "op": "capability-get", "args": {"name": "__definitely_missing_op__"}},
                      {"id": "s3", "op": "canonical", "args": {"value": {"never": "runs"}}}]}
    _save(root, fail, at="2026-12-18T07:30:00+08:00")
    r = _run(root, name="fail-demo", params={"topic": "hi"}, at="2026-12-18T07:31:00+08:00")
    assert r["status"] == "failed" and r["completed_steps"] == ["s1"] and r["pending_steps"] == ["s3"]
    assert [s["id"] for s in r["steps"]] == ["s1", "s2"] and [s["status"] for s in r["steps"]] == ["succeeded", "failed"]
    e = r["error"]
    assert e["step_id"] == "s2" and e["step_index"] == 1 and e["op"] == "capability-get"
    assert e["code"] == "NF-E-003" and e["message"] and e["fix"]
    st = r["steps"][1]
    assert st["error"]["code"] == e["code"] == "NF-E-003" and st["error"]["message"] and st["error"]["fix"]
    assert st["result_digest"] == _dg(st["result"]) and st["result_digest"] is not None
    assert r["steps"][0]["result"]["canonical"] == '{"topic":"hi"}' and r["steps"][0]["result_digest"] == _dg(r["steps"][0]["result"])
    body = {k: v for k, v in r.items() if k not in ("run_id", "run_digest")}
    assert r["run_digest"] == _dg(body)
    assert (root / "my-actions" / "runs" / (r["run_id"] + ".json")).exists()
    cli = run_cli("my-action", "run", "fail-demo", "--root", str(root), "--param", "topic=cli", "--json",
                  env={"NF_CAPABILITY_GRANT": ""})
    envl = cli.envelope()
    assert envl["ok"] is False and envl["exit"] == 1 and envl["error"]["code"] == "NF-E-003"
    assert "s2" in envl["error"]["message"] and "capability-get" in envl["error"]["message"]
    rr = envl["result"]
    assert rr["status"] == "failed" and rr["error"]["step_id"] == "s2" and rr["completed_steps"] == ["s1"]
    assert rr["pending_steps"] == ["s3"] and rr["run_digest"] == _dg({k: v for k, v in rr.items() if k not in ("run_id", "run_digest")})


# ---------------------------------------------------------------- 10
def test_10_tamper_action_digest_and_version_fail_closed(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    sv = _save(root, _read_spec(), at="2026-12-18T07:40:00+08:00")
    aid = sv["action_id"]
    ap = root / "my-actions" / "actions" / f"{aid}.json"
    original = ap.read_text(encoding="utf-8")
    doc = json.loads(original)
    doc["steps"][0]["args"] = {"value": {"topic": "tampered"}}
    ap.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    assert _err("my-action-show", {"root": str(root), "name": "read-proof"})["code"] == "NF-MA-007"
    assert _err("my-action-show", {"root": str(root), "id": aid})["code"] == "NF-MA-007"
    assert _err("my-action-run", {"root": str(root), "name": "read-proof", "params": {"topic": "x"}})["code"] == "NF-MA-007"
    assert _err("my-action-update", {"root": str(root), "name": "read-proof", "action": _read_spec(), "confirm": True, "reason": "x"})["code"] == "NF-MA-007"
    lst = _call("my-action-list", {"root": str(root)})
    assert lst["count"] == 0 and lst["invalid_count"] == 1 and lst["invalid"][0]["code"] == "NF-MA-007"
    assert lst["invalid"][0]["path"] == f"my-actions/actions/{aid}.json" and lst["invalid"][0]["message"]
    assert not (root / "my-actions" / "runs").exists(), "tamper 后 run 前即拒，不产生新 run"
    ap.write_text(original, encoding="utf-8")
    assert _call("my-action-show", {"root": str(root), "name": "read-proof"})["action"]["id"] == aid
    vp = root / "my-actions" / "versions" / aid / "v1.json"
    vdoc = json.loads(vp.read_text(encoding="utf-8")); vdoc["description"] = "tampered version"
    vp.write_text(json.dumps(vdoc, ensure_ascii=False), encoding="utf-8")
    assert _err("my-action-show", {"root": str(root), "name": "read-proof", "version": 1})["code"] == "NF-MA-007"
    root2 = tmp_path / "root2"; acts = root2 / "my-actions" / "actions"; acts.mkdir(parents=True)
    other_id = "ma_0000000000000000"
    (acts / f"{other_id}.json").write_text(original, encoding="utf-8")
    assert _err("my-action-show", {"root": str(root2), "id": other_id})["code"] == "NF-MA-007"
    lst2 = _call("my-action-list", {"root": str(root2)})
    assert lst2["invalid_count"] == 1 and lst2["invalid"][0]["code"] == "NF-MA-007"
    (acts / f"{other_id}.json").write_text("{broken", encoding="utf-8")
    assert _err("my-action-show", {"root": str(root2), "id": other_id})["code"] == "NF-MA-007"
    assert _call("my-action-list", {"root": str(root2)})["invalid"][0]["code"] == "NF-MA-007"


# ---------------------------------------------------------------- 11
def test_11_cli_contract_save_list_show_update_run(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    spec_path = FIX / "read-proof.json"
    cli = run_cli("my-action", "save", "--file", str(spec_path), "--root", str(root), "--reason", "cli", "--json")
    envl = cli.envelope()
    assert envl["exit"] == 3 and envl["error"]["code"] == "NF-MA-004" and not (root / "my-actions").exists()
    cli = run_cli("my-action", "save", "--file", str(spec_path), "--root", str(root), "--confirm", "--json")
    envl = cli.envelope()
    assert envl["exit"] == 3 and envl["error"]["code"] == "NF-MA-005" and not (root / "my-actions").exists()
    cli = run_cli("my-action", "save", "--file", str(spec_path), "--root", str(root), "--confirm", "--reason", "cli save",
                  "--by", "cli-tester", "--at", "2026-12-18T07:50:00+08:00", "--json")
    envl = cli.envelope()
    assert envl["ok"] is True and envl["exit"] == 0
    res = envl["result"]; assert res["schema"] == "nf-my-action-operation/1" and res["changed"] is True
    aid = res["action_id"]
    lst = run_cli("my-action", "list", "--root", str(root), "--json").envelope()
    assert lst["ok"] and lst["result"]["count"] == 1 and lst["result"]["actions"][0]["id"] == aid
    human = run_cli("my-action", "list", "--root", str(root))
    assert human.returncode == 0 and "read-proof" in human.stdout and "写步骤=0" in human.stdout
    sh = run_cli("my-action", "show", "read-proof", "--root", str(root), "--param", "topic=hi", "--param", "limit=3", "--json").envelope()
    assert sh["ok"] and sh["result"]["all_valid"] is True and sh["result"]["params"]["effective"] == {"limit": 3, "topic": "hi"}
    assert sh["result"]["steps"][1]["effective_args"]["value"]["limit"] == 3
    shh = run_cli("my-action", "show", "read-proof", "--root", str(root))
    assert shh.returncode == 0 and "step id=s1" in shh.stdout and "write=no" in shh.stdout and "all_valid=False" in shh.stdout
    envl = run_cli("my-action", "run", "read-proof", "--root", str(root), "--json", env={"NF_CAPABILITY_GRANT": ""}).envelope()
    assert envl["exit"] == 2 and envl["error"]["code"] == "NF-MA-020"
    envl = run_cli("my-action", "run", "read-proof", "--root", str(root), "--param", "topic=cli", "--json",
                   env={"NF_CAPABILITY_GRANT": ""}).envelope()
    assert envl["ok"] and envl["result"]["status"] == "succeeded" and envl["result"]["completed_steps"] == ["s1", "s2"]
    mod = _read_spec(); mod["description"] = "cli updated v2"; mod["params"][1]["default"] = 9
    fp = tmp_path / "mod.json"; fp.write_text(json.dumps(mod), encoding="utf-8")
    envl = run_cli("my-action", "update", "read-proof", "--file", str(fp), "--root", str(root),
                   "--expected-version", "1", "--confirm", "--reason", "cli update", "--at", "2026-12-18T07:51:00+08:00",
                   "--json").envelope()
    assert envl["ok"] and envl["result"]["version"] == 2 and envl["result"]["previous_version"] == 1
    assert [h["version"] for h in envl["result"]["history"]] == [1, 2]
    envl = run_cli("my-action", "update", "read-proof", "--file", str(fp), "--root", str(root), "--reason", "x", "--json").envelope()
    assert envl["exit"] == 3 and envl["error"]["code"] == "NF-MA-004"
    envl = run_cli("my-action", "update", "read-proof", "--file", str(fp), "--root", str(root), "--confirm", "--reason", "x",
                   "--expected-version", "1", "--json").envelope()
    assert envl["ok"] is False and envl["error"]["code"] == "NF-MA-009"
    req = json.dumps({"root": str(root), "action": mod, "confirm": True, "reason": "dev run"})
    envl = run_cli("dev", "run", "--op", "my-action-save", "--input", req, "--json").envelope()
    assert envl["ok"] is False and envl["error"]["code"] == "NF-E-003" and ("审批" in envl["error"]["message"] or "approve" in envl["error"]["message"])
    envl = run_cli("dev", "run", "--op", "my-action-save", "--input", req, "--approve", "--json",
                   env={"NF_CAPABILITY_GRANT": ""}).envelope()
    assert envl["ok"] is False and envl["error"]["code"] == "NF-AUTH-001"
    envl = run_cli("dev", "run", "--op", "my-action-list", "--input", json.dumps({"root": str(root)}), "--json").envelope()
    assert envl["ok"] is True and envl["result"]["count"] == 1
    envl = run_cli("my-action", "show", "read-proof", "--root", str(root), "--params", "[1]", "--json").envelope()
    assert envl["exit"] == 2 and envl["error"]["code"] == "NF-MA-001"


# ---------------------------------------------------------------- 12
def test_12_registry_mcp_consent_parity():
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    tools = {t["name"]: t for t in mcp["tools"]}
    assert mcp["registry_digest"] == reg["registry_digest"] and mcp["schema"] == "nf-mcp-capability-tools/1"
    for op in ("my-action-save", "my-action-update", "my-action-list", "my-action-show", "my-action-run"):
        assert op in tools, op
        assert tools[op]["annotations"]["readOnlyHint"] == by[op]["annotations"]["readOnlyHint"], op
    nft = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in nft["ops"]}
    for op in ("my-action-save", "my-action-update", "my-action-list", "my-action-show", "my-action-run"):
        assert op in ops, op
    assert ops["my-action-save"]["side_effect"] == "fs_write" and ops["my-action-list"]["side_effect"] == "none"
    assert ops["my-action-run"]["side_effect"] == "fs_write"
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["my-action-save"] == "edit" and caps["my-action-update"] == "edit" and caps["my-action-run"] == "run"
    assert "my-action-list" not in caps and "my-action-show" not in caps
    core_entry = _call("capability-get", {"name": "my-action-run"})
    assert core_entry["entry"]["capability"] == "run" and core_entry["entry"]["annotations"]["readOnlyHint"] is False
    core_entry = _call("capability-get", {"name": "my-action-list"})
    assert core_entry["entry"]["annotations"]["readOnlyHint"] is True and core_entry["entry"]["capability"] is None
    assert core_entry["registry_digest"] == reg["registry_digest"]
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    for op in ("my-action-save", "my-action-update", "my-action-run"):
        ex = fx["examples"][op][0]
        assert ex["name"].endswith("-real") and "output" in ex
        jsonschema.Draft202012Validator(by[op]["input_schema"]).validate(ex["input"])
        jsonschema.Draft202012Validator(by[op]["output_schema"]).validate(ex["output"])
    for op in ("my-action-list", "my-action-show"):
        assert "properties" in by[op]["input_schema"] and by[op]["input_schema"]["required"] == ["root"]
    assert "approve_steps" in by["my-action-run"]["input_schema"]["properties"]
    assert "params" in by["my-action-show"]["input_schema"]["properties"]


# ---------------------------------------------------------------- 13
def test_13_performance_64_step_show_12_step_run_and_30_action_list(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"; root.mkdir()
    steps = [{"id": f"s{i}", "op": "canonical", "args": {"value": {"i": i, "topic": "{{topic}}"}}} for i in range(64)]
    spec = {"name": "perf-64", "description": "64 steps", "params": [{"name": "topic", "type": "string", "required": True}], "steps": steps}
    _save(root, spec, at="2026-12-18T08:00:00+08:00")
    t0 = time.perf_counter(); sh = _call("my-action-show", {"root": str(root), "name": "perf-64", "params": {"topic": "p"}}); t_show = time.perf_counter() - t0
    assert len(sh["steps"]) == 64 and sh["all_valid"] is True
    perf_results.append(perf_gate.check_samples("v6_60_e2e.t_show.max", budget_ms=2000.0, metric="max", samples_ms=[(t_show) * 1000.0], environment=_perf_env))
    steps12 = [{"id": f"s{i}", "op": "canonical", "args": {"value": {"i": i, "topic": "{{topic}}"}}} for i in range(12)]
    spec12 = {"name": "perf-12", "params": [{"name": "topic", "type": "string", "required": True}], "steps": steps12}
    _save(root, spec12, at="2026-12-18T08:01:00+08:00")
    times = []
    for k in range(10):
        t0 = time.perf_counter()
        r = _run(root, name="perf-12", params={"topic": f"p{k}"}, at=f"2026-12-18T08:02:{k:02d}+08:00")
        times.append(time.perf_counter() - t0)
        assert r["status"] == "succeeded" and len(r["completed_steps"]) == 12
    perf_results.append(perf_gate.check_samples("v6_60_e2e.times.max.max", budget_ms=2000.0, metric="max", samples_ms=[(max(times)) * 1000.0], environment=_perf_env))
    for k in range(28):
        sp = {"name": f"perf-extra-{k:02d}", "params": [], "steps": [{"id": "s1", "op": "canonical", "args": {"value": {"k": k}}}]}
        _save(root, sp, at=f"2026-12-18T08:03:{k:02d}+08:00")
    t0 = time.perf_counter(); lst = _call("my-action-list", {"root": str(root)}); t_list = time.perf_counter() - t0
    assert lst["count"] == 30 and lst["invalid_count"] == 0
    perf_results.append(perf_gate.check_samples("v6_60_e2e.t_list.max", budget_ms=2000.0, metric="max", samples_ms=[(t_list) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- 14
def test_14_regression_surface_matrix_existing_ops_and_plan_section_10(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    envl = run_cli("surface-matrix", "verify", "--json").envelope()
    assert envl["ok"] is True and envl["result"]["ok"] is True and envl["result"]["ops_total"] == 862
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert len(reg["entries"]) == 862
    assert _call("capability-registry", {})["registry_digest"] == reg["registry_digest"]
    c = _call("canonical", {"value": {"a": 1}})
    assert c == {"canonical": '{"a":1}', "digest": "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"}
    kinds = _call("action-kinds", {})
    assert "kinds" in kinds or kinds.get("schema")
    e = _err("task-center-submit", {"root": str(root), "kind": "import", "content": '[{"id":1}]', "confirm": False, "reason": "x"})
    assert e["code"] == "NF-TC-004"
    assert not (root / "task-center").exists()
    text = PLAN.read_text(encoding="utf-8")
    assert "## 10" in text
    for tok in ("V6-60", "test_v6_60_e2e.py", "NF-MA-030", "579"):
        assert tok in text, tok
