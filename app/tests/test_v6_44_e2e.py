"""V6-44 可变项声明（确定性开关）S1–S5 e2e（真 core + CLI + schema/fixtures + 三面 + Studio 静态；MCP 见 desktop 测试）。

覆盖 14 道：
1 schema/fixtures/registry/docs/error codes；2 date/time canonical+timezone；3 random seed 确定 + machine/env；
4 freeze 幂等同值同 digest + 缺 confirm/reason 零写；5 refresh 显式新值/新 digest + 同值不伪造；
6 同输入同设置→同 variables_digest/run lock digest，run-lock/run.json 挂载；7 缺声明/未知 kind/未冻结/被改拒绝；
8 used_by 定位 + usage 核验 artifact；9 audit（已声明/未记录 NF-VAR-020/缺失 021/未出现 022/未检查）；
10 重建 old/new 同→stable，不同→variable_drift（与 V6-41 env 归类兼容）；11 报告 verify/tamper/保存；
12 CLI/core 同 digest + consent/权限矩阵 + 只读零写；13 Studio 静态/键盘/读屏/未跑声明；
14 性能 + 旧 schema/旧 lock/旧 report/V6-41 回归。

运行：python -X utf8 -m pytest app/tests/test_v6_44_e2e.py -q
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

from conftest import REPO, run_cli_inprocess as run_cli
from windows_ux_contract import ux_copy
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
AT = "2026-12-18T00:30:00+08:00"
AT_NEXT = "2026-12-19T09:00:00+08:00"
AT_UTC = "2026-12-17T20:00:00Z"

READ_OPS = ["var-resolve", "var-show", "var-list", "var-usage", "var-audit", "var-diff"]
WRITE_OPS = ["var-freeze", "var-refresh"]
RV_SCHEMAS = ["nf-runtime-variables", "nf-runtime-variables-diff", "nf-variable-usage",
              "nf-variable-audit", "nf-runtime-variables-list", "nf-runtime-variables-operation"]


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[e.message for e in errs]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    err = env["error"]
    assert err.get("code") and err.get("message") and err.get("fix"), err
    return env


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"))
    return env["result"]


def _fail(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), (op, env)
    if code is not None:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _resolve(core: Path, decls: list, at: str | None = AT_UTC) -> dict:
    req = {"variables": decls}
    if at is not None:
        req["at"] = at
    return _ok(core, "var-resolve", req)


def _plain_decls() -> list:
    return [
        {"name": "today", "kind": "date", "timezone": "Asia/Shanghai",
         "used_by": [{"slot": "SLT-01", "path": "sections[0].slots[0]", "artifact": "result.md"}]},
        {"name": "stamp", "kind": "time", "timezone": "UTC"},
        {"name": "sample_id", "kind": "random", "seed": "v6-44-seed"},
    ]


def _seal(vars_list: list, captured_at: str = AT_UTC) -> dict:
    d = _digest(vars_list)
    return {"schema": "nf-runtime-variables/1", "id": "rv_" + d[:16], "captured_at": captured_at,
            "revision": 1, "variables": vars_list, "variables_digest": d}


def _plan(slots=None) -> dict:
    slots = slots or ["SLT-01", "SLT-02"]
    steps = [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "m",
              "weight": 100, "inputs": list(slots), "outputs": list(slots), "inputs_digest": "a" * 64}]
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": steps,
        "modules": [{"id": "m", "version": "1.0.0"}],
        "assets": [],
        "slots": list(slots),
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
    }
    plan["digest"] = _digest(plan)
    return plan


def _slot_spec(sid: str) -> dict:
    return {"id": sid, "name": sid, "section": "SEC-01", "kind": "text", "required": True,
            "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 4000}}


def _spec(slots=None) -> dict:
    slots = slots or ["SLT-01", "SLT-02"]
    return {"schema": "nf-md-spec/1", "id": "rv-demo-spec", "title": "可变项声明演示", "domain": "demo",
            "version": "1.0.0", "heading_level": 2,
            "sections": [{"id": "SEC-01", "title": "正文", "order": 1, "required": True, "slots": list(slots)}],
            "slots": [_slot_spec(s) for s in slots], "constraints": [], "acceptance": [], "references": []}


BRIEF = "V6-44 可变项声明：今天 2026-12-18 做确定性开关，同输入同设置同 digest。\n第二行：批处理让单位成本下降 32%。\n"
NOTES = "备注：口径说明（inline text 快照）。\n"


def _make_delivery(tmp_path: Path, tag: str = "root", *, oid: str = "po_rv-0001", at: str = AT,
                   freeze: bool = True, freeze_at: str = AT) -> dict:
    """真实 order new --form longform → release →（可选 var freeze）→ order run（带 --spec/--inputs）。"""
    slots = ["SLT-01", "SLT-02"]
    root = tmp_path / tag
    root.mkdir(parents=True, exist_ok=True)
    brief_b = BRIEF.encode("utf-8")
    notes_b = NOTES.encode("utf-8")
    (root / "brief.txt").write_bytes(brief_b)
    (root / "notes.md").write_bytes(notes_b)
    inputs = [
        {"slot": slots[0], "uri": "brief.txt", "digest": _sha(brief_b), "kind": "file"},
        {"slot": slots[1], "uri": "notes.md", "digest": _sha(notes_b), "kind": "text"},
    ]
    plan = _plan(slots)
    spec_doc = _spec(slots)
    texts = {slots[0]: BRIEF, slots[1]: NOTES}
    patch = {"inputs": inputs, "recipe": {"id": "recipe-demo", "version": "1.0.0", "digest": "b" * 64},
             "parameters": {}, "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}], "gates": []}
    planp = _write(tmp_path / f"{tag}-plan.json", plan)
    specp = _write(tmp_path / f"{tag}-spec.json", spec_doc)
    inputsp = _write(tmp_path / f"{tag}-inputs.json", texts)
    patchp = _write(tmp_path / f"{tag}-patch.json", patch)
    _cli_ok("order", "new", "--root", str(root), "--id", oid, "--title", "可变项声明 e2e", "--from", str(patchp),
            "--form", "longform", "--at", at)
    _cli_ok("order", "release", oid, "--root", str(root), "--at", at)
    freeze_res = None
    if freeze:
        vp = _write(tmp_path / f"{tag}-vars.json", _plain_decls())
        freeze_res = _cli_ok("var", "freeze", "--root", str(root), "--vars", str(vp), "--at", freeze_at,
                             "--confirm", "--reason", f"V6-44 e2e freeze {tag}", "--by", "tester")
    run_res = _cli_ok("order", "run", oid, "--root", str(root), "--plan", str(planp), "--spec", str(specp),
                      "--inputs", str(inputsp), "--at", at)
    return {"root": root, "oid": oid, "plan": plan, "spec": spec_doc, "texts": texts, "inputs": inputs,
            "planp": planp, "specp": specp, "inputsp": inputsp, "run": run_res, "run_dir": Path(run_res["run_dir"]),
            "freeze": freeze_res}


# ================================================================== Q1

def test_q1_schema_fixtures_registry_and_docs():
    for schema in RV_SCHEMAS:
        valids = list((REPO / "app/fixtures/schema/valid" / schema).glob("*.json"))
        invalids = list((REPO / "app/fixtures/schema/invalid" / schema).glob("*.json"))
        assert valids and len(invalids) >= 2, schema
        for p in valids:
            _js(schema, _load(p))
        for p in invalids:
            assert list(jsonschema.Draft202012Validator(_schema(schema)).iter_errors(_load(p))), p
    m = _load(REPO / "app/fixtures/schema/valid/nf-runtime-variables/minimal.json")
    _js("nf-runtime-variables", m)
    assert m["variables_digest"] == _digest(m["variables"]) and m["id"] == "rv_" + m["variables_digest"][:16]
    kinds = {v["kind"] for v in m["variables"]}
    assert {"date", "time", "random"} <= kinds
    d = _load(REPO / "app/fixtures/schema/valid/nf-runtime-variables-diff/minimal.json")
    _js("nf-runtime-variables-diff", d)
    body = {k: v for k, v in d.items() if k not in ("diff_digest", "id")}
    assert _digest(body) == d["diff_digest"] and d["id"] == "vd_" + d["diff_digest"][:16]
    assert d["equal"] is False and "today" in d["changed"]
    u = _load(REPO / "app/fixtures/schema/valid/nf-variable-usage/minimal.json")
    _js("nf-variable-usage", u)
    assert u["locations"] and u["summary"]["locations"] == len(u["locations"])
    a = _load(REPO / "app/fixtures/schema/valid/nf-variable-audit/minimal.json")
    _js("nf-variable-audit", a)
    assert a["verdict"] in ("pass", "warn", "not_checked")
    op = _load(REPO / "app/fixtures/schema/valid/nf-runtime-variables-operation/minimal.json")
    _js("nf-runtime-variables-operation", op)
    assert op["confirm"] is True and op["action"] == "freeze" and op["manifest"]["schema"] == "nf-runtime-variables/1"

    reg = json.loads((REPO / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    for n in READ_OPS:
        e = by[n]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True
    for n in WRITE_OPS:
        e = by[n]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert e["annotations"]["readOnlyHint"] is False and e["annotations"]["destructiveHint"] is False
        assert e["examples"] and "output" in e["examples"][0]
        assert e["examples"][0]["name"] == n + "-real"
    caps = json.loads((REPO / "protocol/capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["var-freeze"] == "edit" and caps["var-refresh"] == "edit"
    assert all(n not in caps for n in READ_OPS)
    tools = json.loads((REPO / "app/nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    for n in READ_OPS:
        assert ops[n]["side_effect"] == "none" and ops[n]["documented"] is True
    for n in WRITE_OPS:
        assert ops[n]["side_effect"] == "fs_write" and ops[n]["documented"] is True
    mcp = json.loads((REPO / "app/mcp-capability-tools.json").read_text(encoding="utf-8"))
    mt = {t["name"]: t for t in mcp["tools"]}
    for n in READ_OPS + WRITE_OPS:
        assert n in mt and mt[n]["annotations"] == by[n]["annotations"]

    cli = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "## 40. " in cli and "nf var" in cli and "V6-44 可变项声明" in cli
    bt = chr(96)
    for n in READ_OPS + WRITE_OPS:
        assert ("| " + bt + n + bt + " |") in cli, n
    for needle in ("NF-VAR-002", "NF-VAR-005", "NF-VAR-020", "variables_digest", "variable_drift",
                   "used_by", "runtime-variables/active.json", "未跑", "固定偏移"):
        assert needle in cli, needle
    contract = (REPO / "app/docs/CONTRACT.md").read_text(encoding="utf-8")
    assert "## 5.54 V6-44" in contract
    for needle in ("variables_digest=sha256", "nf-runtime-variables-diff/1", "variable_drift", "NF-VAR-011",
                   "used_by", "classification_with_variables"):
        assert needle in contract, needle
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py"):
        p = subprocess.run([sys.executable, script, "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, (script, p.stdout[-1200:], p.stderr[-1200:])
    codes = {r["code"] for r in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in list(range(1, 13)) + [20, 21, 22]:
        assert ("NF-VAR-%03d" % i) in codes, i


# ================================================================== Q2

def test_q2_date_time_canonical_and_timezone(core):
    decls = [
        {"name": "today", "kind": "date", "timezone": "Asia/Shanghai",
         "used_by": [{"slot": "SLT-01", "path": "sections[0].slots[0]", "artifact": "result.md"}]},
        {"name": "stamp", "kind": "time", "timezone": "UTC"},
        {"name": "fixed_day", "kind": "date", "timezone": "Asia/Shanghai", "value": "2026-12-25"},
        {"name": "fixed_time", "kind": "time", "timezone": "Asia/Shanghai", "value": "2026-12-25T08:00:00+08:00"},
        {"name": "fixed_utc", "kind": "time", "timezone": "UTC", "value": "2026-12-25T08:00:00+08:00"},
    ]
    m = _resolve(core, decls, AT_UTC)
    _js("nf-runtime-variables", m)
    by = {v["name"]: v for v in m["variables"]}
    assert by["today"]["value"] == "2026-12-18" and by["today"]["timezone"] == "Asia/Shanghai"
    assert by["stamp"]["value"] == "2026-12-17T20:00:00Z" and by["stamp"]["timezone"] == "UTC"
    assert by["fixed_day"]["value"] == "2026-12-25" and by["fixed_day"]["source"] == "config"
    assert by["fixed_time"]["value"] == "2026-12-25T08:00:00+08:00" and by["fixed_time"]["source"] == "config"
    assert by["fixed_utc"]["value"] == "2026-12-25T00:00:00Z", "显式 time 值按声明 timezone 规范化到 canonical offset"
    assert by["today"]["source"] == "system" and by["today"]["frozen"] is False
    assert by["today"]["used_by"] == [{"slot": "SLT-01", "path": "sections[0].slots[0]", "artifact": "result.md"}]
    assert m["captured_at"] == AT_UTC and m["variables_digest"] == _digest(m["variables"])
    m2 = _resolve(core, decls, AT_UTC)
    assert m2 == m, "same declarations + same at → 同清单同 digest"
    # 时区换算：UTC 的 20:00 是上海次日 04:00
    m3 = _resolve(core, [{"name": "t", "kind": "time", "timezone": "Asia/Shanghai"}], AT_UTC)
    assert m3["variables"][0]["value"] == "2026-12-18T04:00:00+08:00"
    # 固定偏移 / Windows id
    m4 = _resolve(core, [{"name": "d", "kind": "date", "timezone": "+08:00"}], AT_UTC)
    assert m4["variables"][0]["value"] == "2026-12-18"
    m5 = _resolve(core, [{"name": "d", "kind": "date", "timezone": "China Standard Time"}], AT_UTC)
    assert m5["variables"][0]["value"] == "2026-12-18"

    # 非法：非 canonical date / time、未知 kind、未知 timezone
    _fail(core, "var-resolve", {"variables": [{"name": "d", "kind": "date", "timezone": "UTC", "value": "2026/12/18"}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "d", "kind": "date", "timezone": "UTC", "value": "2026-02-30"}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "t", "kind": "time", "timezone": "UTC", "value": "2026-12-18 09:00:00"}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "t", "kind": "time", "timezone": "UTC", "value": "2026-12-18T09:00:00"}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "x", "kind": "weather"}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "d", "kind": "date", "timezone": "Mars/Olympus"}]}, "NF-VAR-009")
    _fail(core, "var-resolve", {"variables": [{"name": "d", "kind": "date", "timezone": "UTC"}], "at": "2026-12-17 20:00"}, "NF-VAR-001")


# ================================================================== Q3

def test_q3_random_seed_machine_env(core, monkeypatch):
    a = _resolve(core, [{"name": "rnd", "kind": "random", "seed": "seed-a"}], AT_UTC)
    b = _resolve(core, [{"name": "rnd", "kind": "random", "seed": "seed-a"}], AT_UTC)
    c = _resolve(core, [{"name": "rnd", "kind": "random", "seed": "seed-b"}], AT_UTC)
    d = _resolve(core, [{"name": "rnd", "kind": "random", "seed": 42}], AT_UTC)
    e = _resolve(core, [{"name": "rnd", "kind": "random", "seed": "42"}], AT_UTC)
    va, vb, vc = a["variables"][0], b["variables"][0], c["variables"][0]
    assert va["value"] == vb["value"] and len(va["value"]) == 16 and va["value"] != vc["value"]
    assert va["seed"] == "seed-a" and va["draw"] == 0 and va["source"] == "seed"
    assert a["variables_digest"] == b["variables_digest"] != c["variables_digest"]
    assert d["variables"][0]["value"] == e["variables"][0]["value"]
    assert d["variables"][0]["value"] == _resolve(core, [{"name": "rnd", "kind": "random", "seed": 42, "draw": 0}], AT_UTC)["variables"][0]["value"]
    # draw 确定变化
    f = _resolve(core, [{"name": "rnd", "kind": "random", "seed": "seed-a", "draw": 1}], AT_UTC)
    assert f["variables"][0]["value"] != va["value"] and f["variables"][0]["draw"] == 1
    # random 缺 seed / 显式值不合法
    _fail(core, "var-resolve", {"variables": [{"name": "rnd", "kind": "random"}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "rnd", "kind": "random", "seed": "s", "value": "xyz"}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "rnd", "kind": "random", "seed": ""}]}, "NF-VAR-004")

    # machine：m_<16hex>，确定（同机同值）且不暴露原主机名
    m1 = _resolve(core, [{"name": "host", "kind": "machine"}], AT_UTC)
    m2 = _resolve(core, [{"name": "host", "kind": "machine"}], AT_UTC)
    hv = m1["variables"][0]["value"]
    assert hv == m2["variables"][0]["value"] and hv.startswith("m_") and len(hv) == 18
    assert all(c in "0123456789abcdef" for c in hv[2:])
    assert m1["variables"][0]["source"] == "system"

    # env：读显式声明的环境变量；缺失/疑密钥拒绝
    monkeypatch.setenv("NF_VAR_E2E_ENV", "east-1")
    en = _resolve(core, [{"name": "region", "kind": "env", "env": "NF_VAR_E2E_ENV"}], AT_UTC)
    ev = en["variables"][0]
    assert ev["value"] == "east-1" and ev["source"] == "env" and ev["env"] == "NF_VAR_E2E_ENV"
    _fail(core, "var-resolve", {"variables": [{"name": "missing", "kind": "env", "env": "NF_VAR_E2E_NOT_SET"}]}, "NF-VAR-008")
    monkeypatch.setenv("NF_VAR_API_TOKEN", "secret-value")
    _fail(core, "var-resolve", {"variables": [{"name": "leak", "kind": "env", "env": "NF_VAR_API_TOKEN"}]}, "NF-VAR-008")
    ex = _resolve(core, [{"name": "region", "kind": "env", "value": "west-2"}], AT_UTC)
    assert ex["variables"][0]["value"] == "west-2" and ex["variables"][0]["source"] == "config"
    _fail(core, "var-resolve", {"variables": [{"name": "e", "kind": "env"}]}, "NF-VAR-004")


# ================================================================== Q4

def test_q4_freeze_stable_idempotent_and_confirm_gate(core, tmp_path):
    root = tmp_path / "root"
    decls = _plain_decls()
    # 缺 confirm / 空 reason → exit 3 错误码，零写（core 直接调用）
    e = _fail(core, "var-freeze", {"root": str(root), "variables": decls, "at": AT, "reason": "x"}, "NF-VAR-005")
    assert e["exit"] == 3
    e = _fail(core, "var-freeze", {"root": str(root), "variables": decls, "at": AT, "confirm": True, "reason": "  "}, "NF-VAR-006")
    assert e["exit"] == 3
    assert not (root / "runtime-variables").exists(), "拒绝的写 op 必须零写"
    # freeze
    r1 = _ok(core, "var-freeze", {"root": str(root), "variables": decls, "at": AT, "confirm": True, "reason": "freeze", "by": "tester"})
    _js("nf-runtime-variables-operation", r1)
    m1 = r1["manifest"]
    _js("nf-runtime-variables", m1)
    assert r1["action"] == "freeze" and r1["already"] is False and r1["changed"] is True
    assert m1["variables_digest"] == _digest(m1["variables"]) and m1["id"] == "rv_" + m1["variables_digest"][:16]
    assert all(v["frozen"] is True for v in m1["variables"])
    assert m1["variables"][0]["value"] == "2026-12-18"
    for rel in ("runtime-variables/active.json", "runtime-variables/declaration.json", r1["snapshot_path"]):
        assert (root / rel).is_file(), rel
    active_bytes = (root / "runtime-variables/active.json").read_bytes()
    snap_bytes = (root / r1["snapshot_path"]).read_bytes()
    # 多次读取 same value/digest
    for _ in range(3):
        s = _ok(core, "var-show", {"root": str(root), "id": "active"})
        assert s == m1 and s["variables_digest"] == m1["variables_digest"]
        s2 = _ok(core, "var-show", {"root": str(root), "id": m1["id"]})
        assert s2 == m1
    # 同配置再 freeze（不同 at）→ 幂等：保持原值/原 digest，不重解析时钟
    r2 = _ok(core, "var-freeze", {"root": str(root), "variables": decls, "at": "2026-12-31T23:00:00+08:00", "confirm": True, "reason": "again"})
    assert r2["already"] is True and r2["changed"] is False and r2["id"] == m1["id"]
    assert r2["manifest"] == m1 and r2["previous_id"] == m1["id"]
    assert (root / "runtime-variables/active.json").read_bytes() == active_bytes
    assert (root / r1["snapshot_path"]).read_bytes() == snap_bytes
    # 未知 kind 拒绝
    _fail(core, "var-resolve", {"variables": [{"name": "x", "kind": "bogus", "used_by": []}]}, "NF-VAR-004")
    # 损坏 active → 拒绝在其上 freeze（NF-VAR-007）
    badroot = tmp_path / "badroot"
    (badroot / "runtime-variables").mkdir(parents=True)
    (badroot / "runtime-variables" / "active.json").write_text("{not json", encoding="utf-8")
    _fail(core, "var-freeze", {"root": str(badroot), "variables": decls, "confirm": True, "reason": "x"}, "NF-VAR-007")
    # 篡改快照 → var-show NF-VAR-002；var-list valid=false 不静默跳过
    snap = root / r1["snapshot_path"]
    tampered = _load(snap)
    tampered["variables"][0]["value"] = "2020-01-01"
    snap.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    env = _call(core, "var-show", {"root": str(root), "id": m1["id"]})
    assert env["exit"] != 0 and env["error"]["code"] == "NF-VAR-002"
    lst = _ok(core, "var-list", {"root": str(root)})
    assert any(s["id"] == m1["id"] and s["valid"] is False and s["issues_count"] >= 1 for s in lst["snapshots"])


# ================================================================== Q5

def test_q5_refresh_new_value_new_digest_and_same_value_no_fake(core, tmp_path):
    root = tmp_path / "root"
    decls = _plain_decls()
    f = _ok(core, "var-freeze", {"root": str(root), "variables": decls, "at": AT, "confirm": True, "reason": "freeze"})
    old = f["manifest"]
    old_var = {v["name"]: v for v in old["variables"]}
    r = _ok(core, "var-refresh", {"root": str(root), "at": AT_NEXT, "confirm": True, "reason": "next day"})
    _js("nf-runtime-variables-operation", r)
    new = r["manifest"]
    _js("nf-runtime-variables", new)
    assert r["action"] == "refresh" and r["changed"] is True and r["already"] is False
    assert r["previous_id"] == old["id"] and r["previous_digest"] == old["variables_digest"]
    assert new["id"] != old["id"] and new["variables_digest"] != old["variables_digest"]
    assert r["revision"] == 2 and new["revision"] == 2
    nv = {v["name"]: v for v in new["variables"]}
    assert nv["today"]["value"] == "2026-12-19" and nv["today"]["value"] != old_var["today"]["value"]
    assert nv["sample_id"]["draw"] == 1 and nv["sample_id"]["seed"] == "v6-44-seed"
    assert nv["sample_id"]["value"] != old_var["sample_id"]["value"]
    assert nv["stamp"]["value"] == "2026-12-19T01:00:00Z"
    # 旧快照保留；active 切到新
    old_snap = _ok(core, "var-show", {"root": str(root), "id": old["id"]})
    assert old_snap == old
    assert (root / f["snapshot_path"]).is_file() and (root / r["snapshot_path"]).is_file()
    active = _ok(core, "var-show", {"root": str(root), "id": "active"})
    assert active == new
    listing = _ok(core, "var-list", {"root": str(root)})
    assert listing["count"] == 2 and listing["active_id"] == new["id"] and listing["active_valid"] is True
    # diff old/new
    d = _ok(core, "var-diff", {"old": old, "new": new})
    _js("nf-runtime-variables-diff", d)
    assert d["equal"] is False and {"today", "stamp", "sample_id"} <= set(d["changed"])
    row = next(x for x in d["variables"] if x["name"] == "today")
    assert row["state"] == "diff" and "value" in row["changed_fields"]
    assert _ok(core, "var-diff", {"old": old, "new": old})["equal"] is True

    # 同值 refresh 不伪造：只有 date，同一天不同 at → changed=false, same id/digest
    root2 = tmp_path / "root2"
    ddecl = [{"name": "today", "kind": "date", "timezone": "Asia/Shanghai"}]
    f2 = _ok(core, "var-freeze", {"root": str(root2), "variables": ddecl, "at": "2026-12-19T09:00:00+08:00", "confirm": True, "reason": "freeze"})
    r2 = _ok(core, "var-refresh", {"root": str(root2), "at": "2026-12-19T10:00:00+08:00", "confirm": True, "reason": "same day"})
    assert r2["changed"] is False and r2["already"] is True and r2["id"] == f2["id"]
    assert r2["manifest"] == f2["manifest"]
    assert r2["previous_id"] == f2["id"]
    assert (root2 / "runtime-variables").joinpath(f2["id"] + ".json").is_file()
    # 缺 confirm/reason 的 refresh 零写
    root3 = tmp_path / "root3"
    _fail(core, "var-refresh", {"root": str(root3), "variables": ddecl, "at": AT, "reason": "x"}, "NF-VAR-005")
    _fail(core, "var-refresh", {"root": str(root3), "variables": ddecl, "at": AT, "confirm": True, "reason": ""}, "NF-VAR-006")
    assert not (root3 / "runtime-variables").exists()


# ================================================================== Q6

def test_q6_same_input_same_settings_same_digests_and_run_attachment(tmp_path):
    d1 = _make_delivery(tmp_path, "rootA", oid="po_rv-same", at=AT)
    d2 = _make_delivery(tmp_path, "rootB", oid="po_rv-same", at=AT)
    lock1 = _load(d1["run_dir"] / "lock.json")
    lock2 = _load(d2["run_dir"] / "lock.json")
    rj1 = _load(d1["run_dir"] / "run.json")
    rj2 = _load(d2["run_dir"] / "run.json")
    assert "runtime_variables" in lock1 and lock1["runtime_variables"] == d1["freeze"]["manifest"]
    assert lock1["runtime_variables"]["variables_digest"] == d1["freeze"]["variables_digest"]
    assert rj1["runtime_variables_digest"] == lock1["runtime_variables"]["variables_digest"]
    assert rj1["runtime_variables_id"] == lock1["runtime_variables"]["id"]
    assert rj1["lock_digest"] == lock1["lock_digest"]
    # 同输入+同设置 → 同 variables_digest、同 lock_digest、同 run 变量摘要
    assert lock1["runtime_variables"]["variables_digest"] == lock2["runtime_variables"]["variables_digest"]
    assert lock1["runtime_variables"]["id"] == lock2["runtime_variables"]["id"]
    assert rj1["runtime_variables_digest"] == rj2["runtime_variables_digest"]
    assert lock1["lock_digest"] == lock2["lock_digest"], "同 order/plan/input/registry/at/冻结变量 → 同 lock_digest"
    assert rj1["lock_digest"] == rj2["lock_digest"]
    # 旧语义：没有 active 变量时 lock.json 不含 runtime_variables，run.json 不含摘要；schema 仍合法
    d0 = _make_delivery(tmp_path, "root0", oid="po_rv-none", at=AT, freeze=False)
    lock0 = _load(d0["run_dir"] / "lock.json")
    rj0 = _load(d0["run_dir"] / "run.json")
    assert "runtime_variables" not in lock0 and "runtime_variables_digest" not in rj0
    _js("nf-run-lock", lock0)
    _js("nf-run-state", rj0)
    # 挂载 run 的锁仍合法；旧 run-lock fixture 仍合法
    for p in (REPO / "app/fixtures/schema/valid/nf-run-lock").glob("*.json"):
        doc = _load(p)
        assert list(jsonschema.Draft202012Validator(_schema("nf-run-lock")).iter_errors(doc)) == [], p
        assert "runtime_variables" not in doc
    assert _schema("nf-run-lock")["properties"]["runtime_variables"]["$ref"] == "#/$defs/runtime_variables_manifest"


# ================================================================== Q7

def test_q7_missing_unknown_unfrozen_tamper_rejected(core, tmp_path):
    # 缺声明 / 空声明 / 重复 / used_by 无定位符 / 未知 kind
    _fail(core, "var-resolve", {"variables": []}, "NF-VAR-004")
    _fail(core, "var-resolve", {"root": str(tmp_path / "no-such-root")}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "a", "kind": "date", "timezone": "UTC"}, {"name": "a", "kind": "time", "timezone": "UTC"}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "a", "kind": "date", "timezone": "UTC", "used_by": [{"anchor": "x"}]}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "a", "kind": "date", "timezone": "UTC", "used_by": [{"slot": "S", "extra": "x"}]}]}, "NF-VAR-004")
    _fail(core, "var-resolve", {"variables": [{"name": "Bad Name", "kind": "date", "timezone": "UTC"}]}, "NF-VAR-004")
    # 未冻结清单不能挂 run-lock
    unfrozen = _resolve(core, _plain_decls(), AT_UTC)
    assert all(v["frozen"] is False for v in unfrozen["variables"])
    _fail(core, "run-lock-build", {"plan": _plan(), "runtime_variables": unfrozen}, "NF-VAR-011")
    # var-show 被改清单：改 value 不改 digest → NF-VAR-002
    tam = copy.deepcopy(unfrozen)
    tam["variables"][0]["value"] = "2026-12-31"
    _fail(core, "var-show", {"manifest": tam}, "NF-VAR-002")
    # 无效 id
    _fail(core, "var-show", {"root": str(tmp_path), "id": "rv_zzzz"}, "NF-VAR-001")
    _fail(core, "var-show", {"root": str(tmp_path), "id": "rv_0123456789abcdef"}, "NF-VAR-003")
    # run-lock 挂载 tamper → run-lock-verify issues 含 NF-VAR-002；重建 blocked
    d = _make_delivery(tmp_path, "root", oid="po_rv-tamper", at=AT)
    lock = _load(d["run_dir"] / "lock.json")
    good_lock_bytes = (d["run_dir"] / "lock.json").read_bytes()
    lock["runtime_variables"]["variables"][0]["value"] = "2026-12-31"
    (d["run_dir"] / "lock.json").write_bytes(_canon(lock) + b"\n")
    rep = _ok(core, "run-lock-verify", {"lock": lock})
    assert rep["ok"] is False
    assert any("NF-VAR-002" in (i.get("message") or "") for i in rep["issues"]), rep["issues"][:3]
    renv = _call(core, "rebuild-verify", {"root": str(d["root"]), "order_id": d["oid"], "at": AT})
    assert renv["exit"] == 0 and renv["ok"] is True, renv.get("error")
    rrep = renv["result"]
    assert rrep["verdict"] == "blocked" and rrep["blockers"], "lock 内嵌 runtime_variables 被改 → 重建 blocked"
    # 恢复原锁后 run-lock-verify 通过
    (d["run_dir"] / "lock.json").write_bytes(good_lock_bytes)
    good = _ok(core, "run-lock-verify", {"lock": _load(d["run_dir"] / "lock.json")})
    assert good["ok"] is True
    # 从 active 篡改：var-list/var-show 拒绝被改 active
    ap = d["root"] / "runtime-variables" / "active.json"
    orig = ap.read_bytes()
    am = _load(ap)
    am["variables"][1]["value"] = "x"
    ap.write_text(json.dumps(am, ensure_ascii=False), encoding="utf-8")
    _fail(core, "var-show", {"path": str(ap)}, "NF-VAR-002")
    lst = _ok(core, "var-list", {"root": str(d["root"])})
    assert lst["active_valid"] is False and any(i["code"] == "NF-VAR-002" for i in lst["invalid"])
    # 用坏 active 再 freeze → NF-VAR-007（拒绝其上操作）
    _fail(core, "var-freeze", {"root": str(d["root"]), "variables": _plain_decls(), "confirm": True, "reason": "x"}, "NF-VAR-007")
    # 用坏 active 时 order run 应在写任何 run 文件之前失败（var-show → NF-VAR-002）
    n_before = sorted(p.name for p in (d["root"] / "runs" / d["oid"]).iterdir())
    e = _cli_err("order", "run", d["oid"], "--root", str(d["root"]), "--plan", str(d["planp"]), "--at", AT)
    assert e["error"]["code"] == "NF-VAR-002", e["error"]
    assert sorted(p.name for p in (d["root"] / "runs" / d["oid"]).iterdir()) == n_before
    ap.write_bytes(orig)


# ================================================================== Q8

def test_q8_used_by_locations_usage_and_zero_write(core, tmp_path):
    d = _make_delivery(tmp_path, "root", oid="po_rv-usage", at=AT)
    root, run_dir = d["root"], d["run_dir"]
    manifest = d["freeze"]["manifest"]
    before = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    # 不带 run：所有 artifact 未核验（null）
    u0 = _ok(core, "var-usage", {"manifest": manifest})
    _js("nf-variable-usage", u0)
    assert u0["artifact_checked"] is False and u0["summary"]["resolved"] == 0
    assert all(l["resolved"] is None for l in u0["locations"])
    loc0 = next(l for l in u0["locations"] if l["variable"] == "today")
    assert loc0["slot"] == "SLT-01" and loc0["path"] == "sections[0].slots[0]" and loc0["artifact"] == "result.md"
    # 带 run_dir：today 的 artifact result.md 已定位；再补 missing/unverified 条目
    vars_more = copy.deepcopy(manifest["variables"])
    vars_more[0]["used_by"] = [
        {"slot": "SLT-01", "path": "sections[0].slots[0]", "artifact": "result.md", "anchor": "SEC-01"},
        {"artifact": "missing.md"},
        {"path": "sections[0]"},
    ]
    m2 = _seal(vars_more, manifest["captured_at"])
    _js("nf-runtime-variables", m2)
    u1 = _ok(core, "var-usage", {"root": str(root), "manifest": m2, "run_dir": "runs/po_rv-usage/r1-01"})
    _js("nf-variable-usage", u1)
    assert u1["artifact_checked"] is True
    sm = u1["summary"]
    assert sm["locations"] == 3 and sm["resolved"] == 1 and sm["unresolved"] == 1 and sm["unverified"] == 1
    assert sm["locations_without_artifact"] == 1
    tl = [l for l in u1["locations"] if l["variable"] == "today"]
    assert tl[0]["resolved"] is True and tl[0]["artifact_path"].endswith("result.md")
    assert tl[1]["resolved"] is False and tl[1]["reason"] == "artifact_not_found"
    assert tl[2]["resolved"] is None
    # 只读零写
    after = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    assert before == after
    # CLI 人类可读：哪里用了「今天」
    human = run_cli("var", "usage", "active", "--root", str(root), "--run", str(run_dir)).stdout
    assert "today = 2026-12-18" in human and "slot=SLT-01" in human and "artifact=result.md" in human and "已定位" in human


# ================================================================== Q9

def test_q9_audit_reported_unreported_missing_declared_not_found(core, tmp_path):
    root = tmp_path / "root"
    run_dir = root / "runs" / "po_rv-audit" / "r1-01"
    run_dir.mkdir(parents=True)
    (run_dir / "result.md").write_text("# 审计演示\n\n今天 2026-12-18 用了日期。\n", encoding="utf-8")
    decl_reported = [{"name": "today", "kind": "date", "timezone": "Asia/Shanghai", "frozen": True,
                      "used_by": [{"slot": "SLT-01", "path": "sections[0].slots[0]", "artifact": "result.md"}]}]
    m = _resolve(core, decl_reported, AT_UTC)
    _js("nf-runtime-variables", m)
    # 已声明 → pass
    a = _ok(core, "var-audit", {"root": str(root), "manifest": m, "run_dir": "runs/po_rv-audit/r1-01"})
    _js("nf-variable-audit", a)
    assert a["verdict"] == "pass" and a["summary"]["occurrences"] == 1 and a["summary"]["reported"] == 1
    assert a["summary"]["unreported"] == 0 and a["issues"] == []
    # 未声明 used_by → NF-VAR-020 未记录用法
    decl_un = [{"name": "today", "kind": "date", "timezone": "Asia/Shanghai", "frozen": True}]
    mu = _resolve(core, decl_un, AT_UTC)
    au = _ok(core, "var-audit", {"root": str(root), "manifest": mu, "run_dir": "runs/po_rv-audit/r1-01"})
    assert au["verdict"] == "warn" and au["summary"]["unreported"] == 1
    assert any(i["code"] == "NF-VAR-020" for i in au["issues"])
    assert any(mt["variable"] == "today" and mt["artifact"] == "result.md" and mt["declared"] is False for mt in au["matches"])
    # 声明 artifact 缺失 → NF-VAR-021（同时声明 result.md 避免 020 干扰）
    decl_missing = [{"name": "today", "kind": "date", "timezone": "Asia/Shanghai", "frozen": True,
                     "used_by": [{"artifact": "result.md"}, {"artifact": "missing.md"}]}]
    mm = _resolve(core, decl_missing, AT_UTC)
    am = _ok(core, "var-audit", {"root": str(root), "manifest": mm, "run_dir": "runs/po_rv-audit/r1-01"})
    assert am["summary"]["unresolved"] == 1 and am["summary"]["unreported"] == 0
    assert [i["code"] for i in am["issues"]] == ["NF-VAR-021"]
    # 声明用在 result.md 但值不在产物（用另一日期）→ NF-VAR-022
    decl_notfound = [{"name": "today", "kind": "date", "timezone": "Asia/Shanghai", "frozen": True,
                      "value": "2026-01-01", "used_by": [{"artifact": "result.md"}]}]
    mn = _resolve(core, decl_notfound, AT_UTC)
    an = _ok(core, "var-audit", {"root": str(root), "manifest": mn, "run_dir": "runs/po_rv-audit/r1-01"})
    assert an["summary"]["declared_missing"] == 1 and an["summary"]["unreported"] == 0
    assert [i["code"] for i in an["issues"]] == ["NF-VAR-022"]
    # 无 run_dir → not_checked（不是通过）
    anc = _ok(core, "var-audit", {"manifest": m})
    assert anc["verdict"] == "not_checked" and anc["run_dir"] is None and anc["summary"]["occurrences"] == 0
    # 只读零写
    before = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    _ok(core, "var-audit", {"root": str(root), "manifest": m, "run_dir": "runs/po_rv-audit/r1-01"})
    after = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    assert before == after
    # CLI 审计输出含 NF-VAR-020
    _write(tmp_path / "mu.json", mu)
    human = run_cli("var", "audit", str(tmp_path / "mu.json"), "--root", str(root), "--run", str(run_dir)).stdout
    assert "NF-VAR-020" in human and "未记录" in human


# ================================================================== Q10

def test_q10_rebuild_stable_variable_drift_and_env_compat(core, tmp_path):
    d = _make_delivery(tmp_path, "root", oid="po_rv-rebuild", at=AT)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    old_manifest = d["freeze"]["manifest"]
    # old/new vars same → comparison same/status stable，V6-41 归类不变
    r1 = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT)
    _js("nf-rebuild-report", r1)
    assert r1["verdict"] == "identical" and r1["classification"] == "identical"
    rv1 = r1["runtime_variables"]
    assert rv1["comparison"] == "same" and rv1["status"] == "stable" and rv1["diff"]["equal"] is True
    assert rv1["baseline"]["id"] == old_manifest["id"] and rv1["rebuild"]["id"] == old_manifest["id"]
    r1b = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT)
    assert r1 == r1b, "同输入同变量 → 同报告/digest"
    # refresh → 旧 run 重建 → variable_drift（内容相同但变量不同），环境 comparison 仍 same
    rf = _cli_ok("var", "refresh", "--root", str(root), "--at", AT_NEXT, "--confirm", "--reason", "drift")
    r2 = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT)
    assert r2["verdict"] == "identical"
    assert r2["classification"] == "variable_drift", r2["classification"]
    rv2 = r2["runtime_variables"]
    assert rv2["comparison"] == "different" and rv2["status"] == "variable_drift"
    assert "today" in rv2["changed_names"] and "today" in rv2["diff"]["changed"]
    assert rv2["baseline"]["id"] == old_manifest["id"] and rv2["rebuild"]["id"] == rf["id"]
    assert rv2["diff"]["equal"] is False
    assert r2["environment"]["comparison"] == "same", "环境分析保留且有效环境项相同"
    # 显式 runtime_variables 覆盖：同 → stable；不同 → drift；null → drift（removed）
    req = {"root": str(root), "order_id": oid, "at": AT, "runtime_variables": old_manifest}
    r3 = _ok(core, "rebuild-verify", req)
    assert r3["classification"] == "identical" and r3["runtime_variables"]["status"] == "stable"
    req2 = dict(req, runtime_variables=rf["manifest"])
    r4 = _ok(core, "rebuild-verify", req2)
    assert r4["classification"] == "variable_drift" and "today" in r4["runtime_variables"]["changed_names"]
    req3 = dict(req, runtime_variables=None)
    r5 = _ok(core, "rebuild-verify", req3)
    assert r5["classification"] == "variable_drift" and r5["runtime_variables"]["comparison"] == "different"
    assert set(r5["runtime_variables"]["removed"]) == {v["name"] for v in old_manifest["variables"]}
    # V6-41 环境覆盖：active 已是 refreshed，与旧 baseline 不同 → variable_drift 优先（环境差异仍记录）
    r6 = _cli_ok("environment", "rebuild", oid, "--root", str(root), "--locale", "de-DE", "--at", AT)
    assert r6["environment"]["comparison"] == "different"
    assert r6["classification"] == "variable_drift" and r6["runtime_variables"]["status"] == "variable_drift"
    # 同时覆盖变量为 old 并改 locale → 变量 stable，环境归类 environment_only（V6-41 语义保留）
    r7 = _ok(core, "environment-rebuild", {"root": str(root), "order_id": oid, "at": AT,
                                            "locale": "de-DE", "runtime_variables": old_manifest})
    assert r7["runtime_variables"]["status"] == "stable"
    assert r7["classification"] == "environment_only" and r7["environment"]["comparison"] == "different"
    # 无变量旧交付：报告无 runtime_variables，行为与 V6-41 前一致
    d0 = _make_delivery(tmp_path, "root0", oid="po_rv-legacy", at=AT, freeze=False)
    r0 = _cli_ok("rebuild", "verify", d0["oid"], "--root", str(d0["root"]), "--at", AT)
    assert "runtime_variables" not in r0 and r0["classification"] == "identical" and r0["verdict"] == "identical"
    # 旧 report fixture verify-report 仍 ok（无 runtime_variables）
    old_rep = _load(REPO / "app/fixtures/schema/valid/nf-rebuild-report/minimal.json")
    assert "runtime_variables" not in old_rep
    vr = _ok(core, "rebuild-report-verify", {"report": old_rep})
    assert vr["ok"] is True


# ================================================================== Q11

def test_q11_rebuild_report_verify_tamper_and_save(core, tmp_path):
    d = _make_delivery(tmp_path, "root", oid="po_rv-rpt", at=AT)
    root, oid = d["root"], d["oid"]
    _cli_ok("var", "refresh", "--root", str(root), "--at", AT_NEXT, "--confirm", "--reason", "drift")
    direct = _ok(core, "rebuild-verify", {"root": str(root), "order_id": oid, "at": AT})
    assert direct["classification"] == "variable_drift"
    v = _ok(core, "rebuild-report-verify", {"report": direct})
    assert v["ok"] is True, v.get("issues")
    saved = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT,
                    "--save", "--confirm", "--reason", "save v644", "--by", "tester")
    rep = saved["report"]
    assert rep["classification"] == "variable_drift"
    saved_rec = saved["saved"]
    rep_path = root / saved_rec["path"]
    assert rep_path.is_file()
    show = _cli_ok("rebuild", "show", saved_rec["report_id"], "--root", str(root))
    assert show["report_digest"] == rep["report_digest"]
    # tamper：改 baseline 变量值（清单/报告自洽被破坏）
    bad = copy.deepcopy(rep)
    bad["runtime_variables"]["baseline"]["variables"][0]["value"] = "2020-01-01"
    vb = _ok(core, "rebuild-report-verify", {"report": bad})
    assert vb["ok"] is False and any(i["code"] == "NF-RB-019" for i in vb["issues"]), vb["issues"][:3]
    # tamper：改 status 而不改 digest → 报告自洽失败
    bad2 = copy.deepcopy(rep)
    bad2["runtime_variables"]["status"] = "stable"
    vb2 = _ok(core, "rebuild-report-verify", {"report": bad2})
    assert vb2["ok"] is False and any(i["code"] == "NF-RB-019" for i in vb2["issues"])
    # tamper：改 classification
    bad3 = copy.deepcopy(rep)
    bad3["classification"] = "content_difference"
    vb3 = _ok(core, "rebuild-report-verify", {"report": bad3})
    assert vb3["ok"] is False and any(i["code"] == "NF-RB-019" for i in vb3["issues"])
    # 旧报告 fixture 仍可 verify
    old_rep = _load(REPO / "app/fixtures/schema/valid/nf-rebuild-report/minimal.json")
    assert _ok(core, "rebuild-report-verify", {"report": old_rep})["ok"] is True


# ================================================================== Q12

def _cli_core() -> Path:
    from nf_app.core import available
    p = available()
    assert p is not None, "nf-app-core 不可用"
    return p


def test_q12_cli_core_same_digest_consent_matrix_and_zero_write(tmp_path):
    decls = _plain_decls()
    vp = _write(tmp_path / "vars.json", decls)
    # resolve：core vs CLI 同清单/digest（同一 at）
    direct = _resolve(_cli_core(), decls, AT_UTC)
    cli = _cli_ok("var", "resolve", "--vars", str(vp), "--at", AT_UTC)
    assert cli == direct and cli["variables_digest"] == direct["variables_digest"]
    # freeze：core(rootA) vs CLI(rootB) 同 id/digest/receipt（by/reason 同）
    rootA, rootB = tmp_path / "rootA", tmp_path / "rootB"
    c = _ok(_cli_core(), "var-freeze", {"root": str(rootA), "variables": decls, "at": AT, "confirm": True,
                                        "reason": "same", "by": "tester"})
    l = _cli_ok("var", "freeze", "--root", str(rootB), "--vars", str(vp), "--at", AT,
                "--confirm", "--reason", "same", "--by", "tester")
    assert c == l and c["variables_digest"] == l["variables_digest"] and c["id"] == l["id"]
    # CLI 写闸：缺 --confirm → NF-VAR-005 exit 3 零写；--confirm 但空 reason → NF-VAR-006 零写
    rootC = tmp_path / "rootC"
    e = _cli_err("var", "freeze", "--root", str(rootC), "--vars", str(vp), "--at", AT, "--reason", "x")
    assert e["error"]["code"] == "NF-VAR-005" and e["exit"] == 3
    assert not (rootC / "runtime-variables").exists()
    e = _cli_err("var", "freeze", "--root", str(rootC), "--vars", str(vp), "--at", AT, "--confirm")
    assert e["error"]["code"] == "NF-VAR-006" and e["exit"] == 3
    assert not (rootC / "runtime-variables").exists()
    e = _cli_err("var", "refresh", "--root", str(rootC), "--vars", str(vp), "--at", AT, "--confirm", "--reason", " ")
    assert e["error"]["code"] == "NF-VAR-006" and not (rootC / "runtime-variables").exists()
    # show/list/usage/audit/diff CLI 同摘要
    sh = _cli_ok("var", "show", "active", "--root", str(rootB))
    assert sh["id"] == l["id"] and sh["variables_digest"] == l["variables_digest"]
    ls = _cli_ok("var", "list", "--root", str(rootB))
    assert ls["active_id"] == l["id"] and ls["count"] == 1 and ls["active_valid"] is True
    us = _cli_ok("var", "usage", "active", "--root", str(rootB))
    assert us["id"] == l["id"]
    au = _cli_ok("var", "audit", "active", "--root", str(rootB))
    assert au["verdict"] == "not_checked", "没有 run_dir 的审计不是通过"
    df = _cli_ok("var", "diff", str(rootA / "runtime-variables" / (c["id"] + ".json")),
                 str(rootB / "runtime-variables" / (l["id"] + ".json")))
    assert df["equal"] is True
    # refresh CLI 与 core 同（同一 at、同一状态）：rootA 用 CLI、rootB 用 core
    cli_rf = _cli_ok("var", "refresh", "--root", str(rootA), "--at", AT_NEXT, "--confirm", "--reason", "next", "--by", "tester")
    core_rf = _ok(_cli_core(), "var-refresh", {"root": str(rootB), "at": AT_NEXT, "confirm": True, "reason": "next", "by": "tester"})
    assert cli_rf == core_rf and cli_rf["changed"] is True
    # MCP 测试静态存在（desktop stdlib unittest）
    mcp_test = (REPO / "desktop/tests/test_mcp_ops.py").read_text(encoding="utf-8")
    assert "class TestVariablesMcp" in mcp_test and "var-freeze" in mcp_test and "var-refresh" in mcp_test
    # 只读零写：对 rootB 调全部只读 op 后字节不变
    before = {p.relative_to(rootB).as_posix(): p.read_bytes() for p in sorted(rootB.rglob("*")) if p.is_file()}
    _cli_ok("var", "show", "active", "--root", str(rootB))
    _cli_ok("var", "list", "--root", str(rootB))
    _cli_ok("var", "usage", "active", "--root", str(rootB))
    _cli_ok("var", "audit", "active", "--root", str(rootB))
    _cli_ok("var", "resolve", "--root", str(rootB), "--at", AT)
    _cli_ok("var", "diff", str(rootA / "runtime-variables" / "active.json"), str(rootB / "runtime-variables" / "active.json"))
    after = {p.relative_to(rootB).as_posix(): p.read_bytes() for p in sorted(rootB.rglob("*")) if p.is_file()}
    assert before == after, "只读变量 op 不得改数据根字节"


# ================================================================== Q13

def test_q13_studio_static_accessibility_and_wiring():
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "VariablesService.cs").read_text(encoding="utf-8")
    for op in READ_OPS + WRITE_OPS:
        assert op in svc, op
    assert "class VariablesService" in svc and "confirm" in svc and "reason" in svc
    xaml = (win / "NFStudio.App" / "Pages" / "VariablesPage.xaml").read_text(encoding="utf-8")
    cs = (win / "NFStudio.App" / "Pages" / "VariablesPage.xaml.cs").read_text(encoding="utf-8")
    # P1-4/UX P0-1：variables_digest/读屏声明等锚点在 zh-CN resw 动态文案与页面注释里；从页面/领域 Text 的 UxText key 读回。
    vars_text = (win / "NFStudio.App.Core" / "Domain" / "Variables" / "VariablesText.cs").read_text(encoding="utf-8")
    copy = ux_copy(cs, vars_text)
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground",
                   "variables_digest", "runtime-variables", "used_by", "[RESOLVED]", "[UNRESOLVED]", "[UNVERIFIED]",
                   "NF-VAR-020", "NF-VAR-021", "NF-VAR-022", "variable_drift", "确认", "未跑", "屏幕阅读器", "今天"):
        assert needle in xaml or needle in cs or needle in copy, needle
    for needle in ("AppServices.Variables.Resolve", "AppServices.Variables.Show", "AppServices.Variables.List",
                   "AppServices.Variables.Usage", "AppServices.Variables.Audit", "AppServices.Variables.Freeze",
                   "AppServices.Variables.Refresh", "VirtualKey.Escape", "VirtualKey.Enter",
                   "NF-VAR-005", "NF-VAR-006", "NF-VAR-020"):
        assert needle in cs or needle in copy, needle
    appsvc = "\n".join((win / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "VariablesService? Variables" in appsvc and "new VariablesService(_client, home)" in appsvc and "_next.Variables = new VariablesService(_client, home);" in appsvc
    mwx = (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="VariablesNav"' in mwx and "OnVariables" in mwx
    assert "OnVariables" in mwcs and "typeof(VariablesPage)" in mwcs


# ================================================================== Q14

def test_q14_perf_and_regressions(core, tmp_path):
    # 64 变量（上限）解析性能：20 轮 p95
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    decls = []
    for i in range(64):
        if i % 4 == 0:
            decls.append({"name": "d%02d" % i, "kind": "date", "timezone": "Asia/Shanghai",
                          "used_by": [{"slot": "SLT-01", "path": "sections[0].slots[0]", "artifact": "result.md"}]})
        elif i % 4 == 1:
            decls.append({"name": "t%02d" % i, "kind": "time", "timezone": "UTC"})
        elif i % 4 == 2:
            decls.append({"name": "r%02d" % i, "kind": "random", "seed": "seed-%d" % i})
        else:
            decls.append({"name": "m%02d" % i, "kind": "machine"})
    times = []
    digest = None
    for _ in range(20):
        t0 = time.perf_counter()
        m = _resolve(core, decls, AT_UTC)
        times.append(time.perf_counter() - t0)
        if digest is None:
            digest = m["variables_digest"]
        else:
            assert m["variables_digest"] == digest
    times.sort()
    p95 = times[int(len(times) * 0.95) - 1]
    perf_results.append(perf_gate.check_samples("v6_44_e2e.p95.p95", budget_ms=1000.0, metric="p95", samples_ms=[(p95) * 1000.0], environment=_perf_env))
    # 256KB result.md 审计性能（64 变量）
    root = tmp_path / "perfroot"
    run_dir = root / "runs" / "po_rv-perf" / "r1-01"
    run_dir.mkdir(parents=True)
    m = _resolve(core, decls, AT_UTC)
    body = ("今天 " + m["variables"][0]["value"] + " 演示正文。\n").encode("utf-8")
    filler = b"x" * 1024 + b"\n"
    with open(run_dir / "result.md", "wb") as f:
        f.write(body)
        while f.tell() < 256 * 1024:
            f.write(filler)
    ta = time.perf_counter()
    a = _ok(core, "var-audit", {"root": str(root), "run_dir": "runs/po_rv-perf/r1-01",
                                "manifest": _seal(m["variables"], m["captured_at"])})
    audit_s = time.perf_counter() - ta
    assert a['summary']['occurrences'] >= 1, ('audit too slow', audit_s, a['summary'])
    perf_results.append(perf_gate.check_samples("v6_44_e2e.audit_s.max", budget_ms=3000.0, metric="max", samples_ms=[(audit_s) * 1000.0], environment=_perf_env))

    # 回归：旧 schema valid fixtures 在修改后的 schema 下仍合法
    reg_lock = json.loads((SCHEMA_DIR / "nf-run-lock.schema.json").read_text(encoding="utf-8"))
    reg_rep = json.loads((SCHEMA_DIR / "nf-rebuild-report.schema.json").read_text(encoding="utf-8"))
    reg_rs = json.loads((SCHEMA_DIR / "nf-run-state.schema.json").read_text(encoding="utf-8"))
    for p in (REPO / "app/fixtures/schema/valid/nf-run-lock").glob("*.json"):
        assert list(jsonschema.Draft202012Validator(reg_lock).iter_errors(_load(p))) == [], p
    for p in (REPO / "app/fixtures/schema/valid/nf-rebuild-report").glob("*.json"):
        assert list(jsonschema.Draft202012Validator(reg_rep).iter_errors(_load(p))) == [], p
    for p in (REPO / "app/fixtures/schema/valid/nf-run-state").glob("*.json"):
        assert list(jsonschema.Draft202012Validator(reg_rs).iter_errors(_load(p))) == [], p
    # V6-41 环境指纹仍可用（旧语义）：capture 返回 fingerprint；diff 自身 equal
    fp = _ok(core, "environment-capture", {"at": AT, "fonts_limit": 5})
    assert fp["schema"] == "nf-environment-fingerprint/1"
    dd = _ok(core, "environment-diff", {"old": fp, "new": fp})
    assert dd["equal"] is True
    # 旧语义：不传 runtime_variables 的 run-lock-build 结果无 runtime_variables
    lock = _ok(core, "run-lock-build", {"plan": _plan(), "at": AT})
    assert "runtime_variables" not in lock
    _js("nf-run-lock", lock)
    print("PERF resolve64_p95=%.4fs audit_256kb=%.4fs" % (p95, audit_s))
    perf_gate.enforce(perf_results)
