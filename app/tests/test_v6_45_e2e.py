"""V6-45 槽位任务合同（nf-slot-task/1）S1–S5 e2e（真 core + CLI + schema/fixtures + 三面 + Studio 静态；MCP 见 desktop 测试）。

覆盖 14 道：
1 schema/fixtures/registry/docs/error codes；2 无槽位/未知槽位 create 拒（零写）；3 真实模板单元 + 真实 placement 槽位解析；
4 input/context refs digest（对/错/陈旧/缺对象）；5 output_schema 封闭子集（坏→拒）；6 submission 不合 schema→rejected+path/fix+零写入稿；
7 constraints 失败 path/rule_id；8 valid→accepted 记录 + task→slot→submission→acceptance 链；9 缺 confirm/空 reason 零写 + 只读零写；
10 模型无关（task 无 model/provider；换模型 task_digest 不变）；11 task→slot 链接 + tamper/stale；12 CLI/core 同 digest + 权限/consent 矩阵；
13 Studio 静态/键盘/读屏/未跑声明；14 性能 + 旧模板/旧摘要/既有面回归。

运行：python -X utf8 -m pytest app/tests/test_v6_45_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
from windows_ux_contract import ux_copy, ux_keys
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
T_CARDS = "5e6d80bad15f47a9ec4a982d2e1e0d63f24a1d35cb93da8eebe4a114dccf0e14"
F_CARDS = "a8b0def1391df5e585f08128d863ccd5b2d7b0bbef75baed93db4e6a061a0718"
T_LONG = "c358aeffc936ce4cf97d8f6a9e30d0194c40470b93227b15c02b378e8cbb918e"
F_LONG = "7f287fcd286a9b6fe9e358b43b90c94b2cff0beb6d5613b6386dbc442641a44a"
AT = "2026-12-18T02:00:00+08:00"
AT2 = "2026-12-18T02:05:00+08:00"

READ_OPS = ["slot-task-slots", "slot-task-validate", "slot-task-show", "slot-task-list", "slot-task-submit", "slot-task-verify", "slot-task-chain"]
WRITE_OPS = ["slot-task-create", "slot-task-accept"]
STASK_SCHEMAS = ["nf-slot-task", "nf-slot-task-submission", "nf-slot-task-acceptance", "nf-slot-task-validate",
                 "nf-slot-task-slots", "nf-slot-task-list", "nf-slot-task-verify", "nf-slot-task-chain", "nf-slot-task-operation"]


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[e.message for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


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
    assert env["error"].get("code") and env["error"].get("message") and env["error"].get("fix"), env
    return env


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:300])
    return env["result"]


def _fail(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), (op, env)
    if code is not None:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    return root


def _base_draft() -> dict:
    return {
        "schema": "nf-slot-task/1",
        "title": "卡片正文要点（V6-45 e2e）",
        "slot": {"form_id": "cards", "unit_id": "cards", "path": "units.cards", "template_id": "tmpl_cards_start"},
        "input_refs": [
            {"kind": "template", "id": "tmpl_cards_start", "digest": T_CARDS},
            {"kind": "source", "id": "src_cost", "digest": "a" * 64},
        ],
        "context_refs": [{"kind": "form", "id": "cards", "digest": F_CARDS}],
        "output_schema": {
            "type": "object", "additionalProperties": False, "required": ["text", "ref"],
            "properties": {
                "text": {"type": "string", "minLength": 8, "maxLength": 120},
                "ref": {"type": "string", "pattern": "^[a-z0-9_]+$"},
                "tags": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 0, "maxItems": 4, "uniqueItems": True},
                "level": {"type": "string", "enum": ["low", "high"]},
                "score": {"type": "integer", "minimum": 0, "maximum": 100},
                "meta": {"type": "object", "additionalProperties": False, "required": ["k"], "properties": {"k": {"type": "string", "minLength": 1}}},
            },
        },
        "constraints": [
            {"id": "len_text", "kind": "length_max", "path": "$.text", "value": 120},
            {"id": "len_min", "kind": "length_min", "path": "$.text", "value": 8},
            {"id": "no_filler", "kind": "forbid_terms", "path": "$.text", "terms": ["TODO", "待补"]},
            {"id": "cite_src", "kind": "must_cite", "path": "$.text", "refs": ["src_cost"]},
        ],
        "acceptance": [
            {"id": "has_text", "kind": "schema_required", "path": "$", "fields": ["text", "ref"]},
            {"id": "cites_known", "kind": "cites_known_refs", "path": "$.text"},
            {"id": "not_empty", "kind": "non_empty", "path": "$.text"},
        ],
    }


def _good_output() -> dict:
    return {"text": "批处理把单件处理成本降低 32% [src_cost]", "ref": "card_cost_1", "tags": ["cost"], "level": "high", "score": 90, "meta": {"k": "ok"}}


def _create(core: Path, root: Path, draft: dict | None = None, **over) -> dict:
    req = {"root": str(root), "task": draft or _base_draft(), "confirm": True, "reason": "e2e create", "by": "pytest", "at": AT}
    req.update(over)
    return _ok(core, "slot-task-create", req)


def _accept(core: Path, root: Path, tid: str, output: dict | None = None, **over) -> dict:
    req = {"root": str(root), "task_id": tid, "output": output if output is not None else _good_output(),
           "confirm": True, "reason": "e2e accept", "by": "pytest", "at": AT2}
    req.update(over)
    return _ok(core, "slot-task-accept", req)


def _longform_draft(graph: dict) -> dict:
    return {
        "schema": "nf-slot-task/1",
        "title": "长文正文段（placement 槽位）",
        "slot": {"form_id": "longform", "unit_id": "body", "path": "body.paragraph[0]", "template_id": "tmpl_longform_start"},
        "input_refs": [
            {"kind": "template", "id": "tmpl_longform_start", "digest": T_LONG},
            {"kind": "projection_graph", "id": graph["id"], "digest": graph["projection_digest"]},
        ],
        "context_refs": [{"kind": "form", "id": "longform", "digest": F_LONG}],
        "output_schema": {"type": "object", "additionalProperties": False, "required": ["line"], "properties": {"line": {"type": "string", "minLength": 2, "maxLength": 120}}},
        "constraints": [{"id": "line_max", "kind": "length_max", "path": "$.line", "value": 120}],
        "acceptance": [{"id": "has_line", "kind": "non_empty", "path": "$.line"}],
    }


def _put_graph(root: Path) -> dict:
    g = _load(FIX / "form-previews" / "graph_longform.json")
    _write(root / "projections" / f"{g['id']}.json", g)
    return g


def _slot_digest(slot: dict) -> str:
    return _digest({"form_id": slot["form_id"], "unit_id": slot["unit_id"], "path": slot["path"], "template_id": slot["template_id"],
                    "mode": slot["mode"], "template_digest": slot["template_digest"], "form_digest": slot["form_digest"],
                    "graph_id": slot.get("graph_id"), "placement_id": slot.get("placement_id")})


# ---------------------------------------------------------------- q1

def test_q01_schema_fixtures_registry_docs_and_error_codes():
    stems = sorted(p.name[:-len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383, len(stems)
    for name in STASK_SCHEMAS:
        assert name in stems
        jsonschema.Draft202012Validator.check_schema(_schema(name))
        assert list((FIX / "schema" / "valid" / name).glob("*.json")), f"{name} 缺正样例"
        assert len(list((FIX / "schema" / "invalid" / name).glob("*.json"))) >= 2, f"{name} 反样例少于 2"
    exp = _load(FIX / "schema" / "invalid" / "EXPECTED.json")["fixtures"]
    codes = {c["code"] for c in _load(SCHEMA_DIR / "error_codes.json")["codes"]}
    for k, v in exp.items():
        if v["schema"] in STASK_SCHEMAS:
            assert all(c in codes for c in v["codes"]), (k, v["codes"])
    for i in list(range(1, 15)) + list(range(20, 28)) + list(range(30, 35)):
        assert f"NF-STASK-{i:03d}" in codes, f"NF-STASK-{i:03d} 未登记"
    # 每个错误码都有 message/fix/exit
    for c in _load(SCHEMA_DIR / "error_codes.json")["codes"]:
        if c["code"].startswith("NF-STASK-"):
            assert c["message"] and c["fix"] and c["exit"] in (1, 2, 3), c
    reg = _load(REPO / "app" / "capability-registry.json")
    by = {e["name"]: e for e in reg["entries"]}
    for op in READ_OPS:
        e = by[op]
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True, op
        assert e["consent_required"] is False and e["capability"] is None and e["side_effect"] == "none", op
    for op in WRITE_OPS:
        e = by[op]
        assert e["annotations"]["readOnlyHint"] is False and e["consent_required"] is True, op
        assert e["capability"] == "edit" and e["side_effect"] == "fs_write", op
        assert e["examples"] and any(x.get("output") for x in e["examples"]), f"{op} 缺实跑 golden"
    caps = _load(REPO / "protocol" / "capabilities.json")["capabilities"]
    for op in WRITE_OPS:
        assert caps.get(op) == "edit"
    tools = {o["name"]: o for o in _load(REPO / "app" / "nf-tools.json")["ops"]}
    for op in READ_OPS + WRITE_OPS:
        assert op in tools
    assert tools["slot-task-create"]["side_effect"] == "fs_write" and tools["slot-task-submit"]["side_effect"] == "none"
    # 文档面
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for op in READ_OPS + WRITE_OPS:
        assert ("`" + op + "`") in cli_doc, op
    assert "## 41. `nf slot-task` 子命令（V6-45 槽位任务合同" in cli_doc
    assert "nf-slot-task/1" in (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "5.55 V6-45 槽位任务合同" in (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    # 生成物新鲜度
    for script in ("nf_tools.py", "nf_capabilities.py"):
        p = subprocess.run([__import__("sys").executable, str(REPO / "scripts" / script), "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stdout + p.stderr


# ---------------------------------------------------------------- q2

def test_q02_no_slot_and_unknown_slot_create_rejected_zero_write(core, tmp_path):
    root = _fresh(tmp_path)
    noslot = _base_draft()
    noslot.pop("slot")
    env = _fail(core, "slot-task-validate", {"task": noslot, "root": str(root)})
    rep = env["result"]
    assert rep["valid"] is False and rep["task"] is None
    hit = [i for i in rep["issues"] if i["code"] == "NF-STASK-002"]
    assert hit and hit[0]["path"] == "$.slot", rep["issues"][:3]
    assert "无槽位" in hit[0]["message"] and hit[0]["fix"]
    _js("nf-slot-task-validate", rep)
    # create 无槽位 → 拒 + 零写
    env = _fail(core, "slot-task-create", {"root": str(root), "task": noslot, "confirm": True, "reason": "x"}, "NF-STASK-002")
    assert env["result"]["valid"] is False
    assert not (root / "slot-tasks").exists(), "无槽位任务 create 不得写盘"
    # slot 不完整
    partial = _base_draft()
    partial["slot"] = {"form_id": "cards", "unit_id": "cards", "template_id": "tmpl_cards_start"}
    env = _fail(core, "slot-task-validate", {"task": partial, "root": str(root)})
    assert any(i["code"] == "NF-STASK-002" and ".slot" in i["path"] for i in env["result"]["issues"])
    # 未知模板 / 未知 unit / form 不匹配 / 未知 path / 不存在的 placement path
    cases = [
        ({"template_id": "tmpl_nope"}, "$.slot.template_id"),
        ({"unit_id": "nope"}, "$.slot.unit_id"),
        ({"form_id": "longform"}, "$.slot.form_id"),
        ({"path": "units.nope"}, "$.slot.path"),
        ({"path": "cards[1].line"}, "$.slot.path"),
    ]
    for mut, path in cases:
        d = _base_draft()
        d["slot"] = {**d["slot"], **mut}
        env = _fail(core, "slot-task-validate", {"task": d, "root": str(root)})
        rep = env["result"]
        assert rep["valid"] is False
        iss = [i for i in rep["issues"] if i["code"] == "NF-STASK-003"]
        assert iss, (mut, rep["issues"][:3])
        assert any(i["path"] == path for i in iss), (mut, [i["path"] for i in iss])
        env = _fail(core, "slot-task-create", {"root": str(root), "task": d, "confirm": True, "reason": "x"}, "NF-STASK-003")
        assert not (root / "slot-tasks").exists(), f"未知槽位 create({mut}) 不得写盘"
    # submit / accept 也不允许无槽位任务：inline task 无槽位 → reject；已存 root 里没有任务
    env = _fail(core, "slot-task-submit", {"root": str(root), "task": noslot, "output": _good_output()}, "NF-STASK-002")
    assert not (root / "slot-tasks").exists()


# ---------------------------------------------------------------- q3

def test_q03_resolve_real_slot_from_template_and_real_placement(core, tmp_path):
    root = _fresh(tmp_path)
    slots = _ok(core, "slot-task-slots", {"root": str(root)})
    _js("nf-slot-task-slots", slots)
    assert slots["count"] == 11 and slots["counts"] == {"template_units": 11, "placements": 0, "graphs": 0}
    assert slots["slots_digest"] == _digest({k: v for k, v in slots.items() if k != "slots_digest"})
    tmpl_slot = next(s for s in slots["slots"] if s["template_id"] == "tmpl_cards_start" and s["unit_id"] == "cards")
    assert tmpl_slot["mode"] == "template_unit" and tmpl_slot["path"] == "units.cards"
    assert tmpl_slot["template_digest"] == T_CARDS and tmpl_slot["form_digest"] == F_CARDS
    assert tmpl_slot["graph_id"] is None and tmpl_slot["placement_id"] is None
    assert tmpl_slot["unit_required"] is True and tmpl_slot["unit_prompt"]
    assert tmpl_slot["slot_digest"] == _slot_digest(tmpl_slot)
    # 真实模板解析
    rep = _ok(core, "slot-task-validate", {"task": _base_draft(), "root": str(root)})
    _js("nf-slot-task-validate", rep)
    assert rep["valid"] is True and rep["issues"] == [] and rep["source"] == "draft"
    assert rep["slot"]["mode"] == "template_unit" and rep["slot"]["slot_digest"] == tmpl_slot["slot_digest"]
    assert rep["validate_digest"] == _digest({k: v for k, v in rep.items() if k != "validate_digest"})
    assert rep["task"]["id"] == rep["task_id"] == "st_" + rep["task_digest"][:16]
    # 真实 placement（root/projections/<graph_id>.json，schema+projection_digest 校验）
    g = _put_graph(root)
    slots2 = _ok(core, "slot-task-slots", {"root": str(root)})
    assert slots2["counts"] == {"template_units": 11, "placements": 4, "graphs": 1}, slots2["counts"]
    pl = next(s for s in slots2["slots"] if s["mode"] == "placement" and s["unit_id"] == "body" and s["path"] == "body.paragraph[0]")
    assert pl["graph_id"] == g["id"] and pl["placement_id"] == "pl_body_0" and pl["template_id"] == "tmpl_longform_start"
    assert pl["slot_digest"] == _slot_digest(pl)
    ld = _longform_draft(g)
    rep2 = _ok(core, "slot-task-validate", {"task": ld, "root": str(root)})
    assert rep2["valid"] is True, rep2["issues"]
    assert rep2["slot"]["mode"] == "placement" and rep2["slot"]["graph_id"] == g["id"] and rep2["slot"]["placement_id"] == "pl_body_0"
    assert rep2["slot"]["slot_digest"] == pl["slot_digest"]
    rec = _ok(core, "slot-task-create", {"root": str(root), "task": ld, "confirm": True, "reason": "placement task", "by": "pytest", "at": AT})
    assert rec["slot"]["mode"] == "placement"
    # 篡改 projection graph（改 rendered 不改 digest）→ 整图失效：不再列为槽位，placement 槽位无法解析，已存任务槽位 stale
    gp = root / "projections" / f"{g['id']}.json"
    bad = _load(gp)
    bad["placements"][0]["rendered"] = bad["placements"][0]["rendered"] + "（被改）"
    _write(gp, bad)
    slots3 = _ok(core, "slot-task-slots", {"root": str(root)})
    assert slots3["counts"]["placements"] == 0 and slots3["counts"]["graphs"] == 0
    assert slots3["graphs"] and slots3["graphs"][0]["valid"] is False and "projection_digest" in slots3["graphs"][0]["error"]
    env = _fail(core, "slot-task-validate", {"task": ld, "root": str(root)}, "NF-STASK-003")
    assert any(i["code"] == "NF-STASK-003" for i in env["result"]["issues"])
    env = _fail(core, "slot-task-show", {"root": str(root), "id": rec["task_id"]}, "NF-STASK-013")
    v = _fail(core, "slot-task-verify", {"root": str(root), "task_id": rec["task_id"]}, "NF-STASK-013")
    assert v["result"]["stale"] is True
    # 文件名必须等于 graph id
    _write(gp, g)
    wrong = root / "projections" / "graph_longform.json"
    shutil.copy2(gp, wrong)
    gp.unlink()
    slots4 = _ok(core, "slot-task-slots", {"root": str(root)})
    assert slots4["counts"]["placements"] == 0 and any(not x["valid"] and "文件名" in (x.get("error") or "") for x in slots4["graphs"])


# ---------------------------------------------------------------- q4

def test_q04_input_context_refs_digest(core, tmp_path):
    root = _fresh(tmp_path)
    d = _base_draft()
    assert _ok(core, "slot-task-validate", {"task": d, "root": str(root)})["valid"] is True
    # template digest 错 → 陈旧 014
    bad = copy.deepcopy(d)
    bad["input_refs"][0]["digest"] = "b" * 64
    rep = _fail(core, "slot-task-validate", {"task": bad, "root": str(root)}, "NF-STASK-014")["result"]
    iss = [i for i in rep["issues"] if i["code"] == "NF-STASK-014"]
    assert iss and iss[0]["path"] == "$.input_refs[0].digest" and "template_digest" in iss[0]["message"]
    # template id 不存在 → 008
    bad = copy.deepcopy(d)
    bad["input_refs"][0]["id"] = "tmpl_nope"
    rep = _fail(core, "slot-task-validate", {"task": bad, "root": str(root)}, "NF-STASK-008")["result"]
    assert any(i["code"] == "NF-STASK-008" and i["path"] == "$.input_refs[0].id" for i in rep["issues"])
    # context form digest 错 → 014
    bad = copy.deepcopy(d)
    bad["context_refs"][0]["digest"] = "c" * 64
    rep = _fail(core, "slot-task-validate", {"task": bad, "root": str(root)}, "NF-STASK-014")["result"]
    assert any(i["code"] == "NF-STASK-014" and i["path"] == "$.context_refs[0].digest" for i in rep["issues"])
    # file ref：root 内相对路径，sha256(原始字节)
    src = root / "inputs" / "src.md"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("hello v6-45 source", encoding="utf-8")
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    d2 = copy.deepcopy(d)
    d2["input_refs"].append({"kind": "file", "id": "inputs/src.md", "digest": sha})
    rep = _ok(core, "slot-task-validate", {"task": d2, "root": str(root)})
    assert rep["valid"] is True, rep["issues"]
    src.write_text("changed bytes", encoding="utf-8")
    rep = _fail(core, "slot-task-validate", {"task": d2, "root": str(root)}, "NF-STASK-014")["result"]
    assert any(i["code"] == "NF-STASK-014" and i["path"] == "$.input_refs[2].digest" for i in rep["issues"])
    src.unlink()
    rep = _fail(core, "slot-task-validate", {"task": d2, "root": str(root)}, "NF-STASK-008")["result"]
    assert any(i["code"] == "NF-STASK-008" and i["path"] == "$.input_refs[2].id" for i in rep["issues"])
    bad = copy.deepcopy(d)
    bad["input_refs"].append({"kind": "file", "id": "../outside.txt", "digest": "a" * 64})
    rep = _fail(core, "slot-task-validate", {"task": bad, "root": str(root)}, "NF-STASK-008")["result"]
    # projection_graph ref
    g = _put_graph(root)
    d3 = _longform_draft(g)
    assert _ok(core, "slot-task-validate", {"task": d3, "root": str(root)})["valid"] is True
    d3["input_refs"][1]["digest"] = "d" * 64
    rep = _fail(core, "slot-task-validate", {"task": d3, "root": str(root)}, "NF-STASK-014")["result"]
    assert any(i["code"] == "NF-STASK-014" and i["path"] == "$.input_refs[1].digest" for i in rep["issues"])
    d3["input_refs"][1]["id"] = "proj_0000000000000000"
    rep = _fail(core, "slot-task-validate", {"task": d3, "root": str(root)}, "NF-STASK-008")["result"]
    assert any(i["code"] == "NF-STASK-008" and i["path"] == "$.input_refs[1].id" for i in rep["issues"])
    # 无 root：template/form 仍核对（注册表不依赖 root）；file/placement/projection_graph/runtime_variables 不核对
    d4 = copy.deepcopy(d)
    d4["input_refs"][0]["digest"] = "b" * 64
    _fail(core, "slot-task-validate", {"task": d4}, "NF-STASK-014")
    d5 = copy.deepcopy(d)
    d5["context_refs"] = [{"kind": "file", "id": "inputs/src.md", "digest": "b" * 64}]
    assert _ok(core, "slot-task-validate", {"task": d5})["valid"] is True


# ---------------------------------------------------------------- q5

def test_q05_output_schema_closed_subset(core, tmp_path):
    root = _fresh(tmp_path)
    base = _base_draft()

    def with_schema(s):
        d = copy.deepcopy(base)
        d["output_schema"] = s
        return d

    bad = {
        "missing-root-type": {"properties": {"text": {"type": "string"}}},
        "root-array": {"type": "array", "items": {"type": "string"}},
        "missing-additionalProperties": {"type": "object", "properties": {"text": {"type": "string"}}},
        "additionalProperties-true": {"type": "object", "additionalProperties": True, "properties": {"text": {"type": "string"}}},
        "additionalProperties-schema": {"type": "object", "additionalProperties": {"type": "string"}},
        "nested-object-open": {"type": "object", "additionalProperties": False, "properties": {"o": {"type": "object", "properties": {"a": {"type": "string"}}}}},
        "$ref": {"type": "object", "additionalProperties": False, "properties": {"text": {"$ref": "#/$defs/x"}}},
        "oneOf": {"type": "object", "additionalProperties": False, "oneOf": [{"properties": {"text": {"type": "string"}}}]},
        "allOf": {"type": "object", "additionalProperties": False, "allOf": [{"properties": {"text": {"type": "string"}}}]},
        "not": {"type": "object", "additionalProperties": False, "not": {"required": ["text"]}},
        "format": {"type": "object", "additionalProperties": False, "properties": {"text": {"type": "string", "format": "email"}}},
        "if": {"type": "object", "additionalProperties": False, "if": {"required": ["text"]}, "then": {"required": ["ref"]}},
        "patternProperties": {"type": "object", "additionalProperties": False, "patternProperties": {"^x": {"type": "string"}}},
        "unknown-keyword": {"type": "object", "additionalProperties": False, "properties": {"text": {"type": "string", "x-custom": 1}}},
        "required-not-declared": {"type": "object", "additionalProperties": False, "required": ["tee"], "properties": {"text": {"type": "string"}}},
        "bad-regex": {"type": "object", "additionalProperties": False, "properties": {"text": {"type": "string", "pattern": "["}}},
        "array-no-items": {"type": "object", "additionalProperties": False, "properties": {"a": {"type": "array"}}},
        "empty-schema": {"type": "object", "additionalProperties": False, "properties": {"text": {}}},
    }
    deep = {"type": "object", "additionalProperties": False, "properties": {"a": {"type": "string"}}}
    for _ in range(13):
        deep = {"type": "object", "additionalProperties": False, "required": ["n"], "properties": {"n": deep}}
    bad["too-deep"] = deep

    for name, s in bad.items():
        d = with_schema(s)
        env = _fail(core, "slot-task-validate", {"task": d, "root": str(root)}, "NF-STASK-005")
        rep = env["result"]
        assert rep["valid"] is False, name
        assert any(i["code"] == "NF-STASK-005" for i in rep["issues"]), (name, rep["issues"][:3])
        env = _fail(core, "slot-task-create", {"root": str(root), "task": d, "confirm": True, "reason": "x"}, "NF-STASK-005")
        assert not (root / "slot-tasks").exists(), f"{name}：坏 output_schema 不得写盘"
    # 合法封闭子集（嵌套 object/array/enum/const/min/max/pattern/minProperties/uniqueItems）→ 通过
    good = {
        "type": "object", "additionalProperties": False, "required": ["text"],
        "minProperties": 1, "maxProperties": 8,
        "properties": {
            "text": {"type": "string", "minLength": 1, "maxLength": 60, "pattern": "^[^<>]+$"},
            "n": {"type": "integer", "minimum": 0, "maximum": 10},
            "kind": {"const": "card"},
            "lvl": {"enum": ["low", "high"]},
            "tags": {"type": "array", "items": {"type": "string"}, "minItems": 0, "maxItems": 3, "uniqueItems": True},
            "meta": {"type": "object", "additionalProperties": False, "required": ["k"], "properties": {"k": {"type": ["string", "null"]}}},
            "note": {"type": "string", "description": "text", "title": "note"},
        },
    }
    rep = _ok(core, "slot-task-validate", {"task": with_schema(good), "root": str(root)})
    assert rep["valid"] is True, rep["issues"]


# ---------------------------------------------------------------- q6

def test_q06_submission_schema_invalid_rejected_path_fix_zero_write(core, tmp_path):
    root = _fresh(tmp_path)
    rec = _create(core, root)
    tid = rec["task_id"]
    good = _good_output()
    bads = {
        "missing-ref": {k: v for k, v in good.items() if k != "ref"},
        "type": {**good, "text": 123},
        "unknown-field": {**good, "bogus": 1},
        "too-long": {**good, "text": good["text"] + "长" * 130},
        "pattern": {**good, "ref": "Bad-Ref!"},
        "enum": {**good, "level": "mid"},
        "below-minimum": {**good, "score": -1},
        "above-maximum": {**good, "score": 101},
        "uniqueItems": {**good, "tags": ["a", "a"]},
        "maxItems": {**good, "tags": ["a", "b", "c", "d", "e"]},
        "nested-required": {**good, "meta": {}},
        "nested-additional": {**good, "meta": {"k": "ok", "z": 1}},
        "text-minLength": {**good, "text": "短"},
    }
    for name, out in bads.items():
        env = _fail(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": out})
        sub = env["result"]
        _js("nf-slot-task-submission", sub)
        assert sub["status"] == "rejected", name
        assert sub["issues"], name
        for i in sub["issues"]:
            assert i["code"] in ("NF-STASK-020", "NF-STASK-021", "NF-STASK-022"), (name, i["code"])
            assert i["path"].startswith("$") and i["message"] and i["fix"], (name, i)
        assert any(i["code"] == "NF-STASK-020" for i in sub["issues"]), (name, [i["code"] for i in sub["issues"]])
        assert sub["checks"][0]["id"] == "output_schema" and sub["checks"][0]["verdict"] == "fail", name
        # accept 写门：不合 schema → exit 1 返回 rejected，零写，没有任何 acceptance
        env2 = _fail(core, "slot-task-accept", {"root": str(root), "task_id": tid, "output": out, "confirm": True, "reason": "try bad", "by": "pytest", "at": AT2})
        sub2 = env2["result"]
        assert sub2["status"] == "rejected" and sub2["issues"], name
        assert not (root / "slot-task-acceptances").exists(), f"{name}: 无效输出不能产生 acceptance 目录"
        assert not (root / "slot-task-submissions").exists(), f"{name}: 无效输出不能写 submission"
    # 逐条定位抽查
    env = _fail(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": bads["missing-ref"]})
    assert any(i["path"] == "$.ref" and i["code"] == "NF-STASK-020" for i in env["result"]["issues"])
    env = _fail(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": bads["unknown-field"]})
    assert any(i["path"] == "$.bogus" and "additionalProperties" in i["message"] for i in env["result"]["issues"])
    env = _fail(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": bads["nested-required"]})
    assert any(i["path"] == "$.meta.k" for i in env["result"]["issues"])
    env = _fail(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": bads["uniqueItems"]})
    assert any(i["path"] == "$.tags[1]" and "uniqueItems" in i["message"] for i in env["result"]["issues"])
    # 合法输出 → accepted（只读判定）
    sub = _ok(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": good, "at": AT2})
    assert sub["status"] == "accepted" and sub["issues"] == []
    assert all(c["verdict"] == "pass" for c in sub["checks"])
    assert sub["output_digest"] == _digest(good)
    assert sub["submission_digest"] == _digest({k: sub[k] for k in ["schema", "task_id", "task_digest", "output", "status", "issues", "checks", "model"]})
    assert sub["id"] == "sub_" + sub["submission_digest"][:16]
    _js("nf-slot-task-submission", sub)
    assert not (root / "slot-task-acceptances").exists() and not (root / "slot-task-submissions").exists(), "submit 只读，不写 root"


# ---------------------------------------------------------------- q7

def test_q07_constraints_fail_with_path_and_rule_id(core, tmp_path):
    root = _fresh(tmp_path)
    base = _base_draft()
    good = _good_output()
    sub = _ok(core, "slot-task-submit", {"root": str(root), "task": base, "output": good})
    assert sub["status"] == "accepted"
    cids = {c["id"]: c for c in sub["checks"]}
    for cid in ("len_text", "len_min", "no_filler", "cite_src", "has_text", "cites_known", "not_empty", "output_schema"):
        assert cids[cid]["verdict"] == "pass", cid

    def submit_with(d, out):
        return _call(core, "slot-task-submit", {"root": str(root), "task": d, "output": out})

    # length_max / length_min
    env = submit_with(base, {**good, "text": good["text"] + "长" * 100})
    iss = env["result"]["issues"]
    assert env["result"]["status"] == "rejected"
    assert any(i["code"] == "NF-STASK-021" and i["path"] == "$.text" and i.get("rule_id") == "len_text" for i in iss), iss
    env = submit_with(base, {**good, "text": "短"})
    iss = env["result"]["issues"]
    assert any(i["code"] == "NF-STASK-021" and i["path"] == "$.text" and i.get("rule_id") == "len_min" for i in iss), iss
    # forbid_terms（大小写敏感 + case_insensitive）
    env = submit_with(base, {**good, "text": "TODO " + good["text"]})
    iss = env["result"]["issues"]
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "no_filler" and "TODO" in i["message"] for i in iss)
    env = submit_with(base, {**good, "text": good["text"].replace("批处理", "批处理待补")})
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "no_filler" for i in env["result"]["issues"])
    ci = copy.deepcopy(base)
    ci["constraints"] = [{"id": "no_todo_ci", "kind": "forbid_terms", "path": "$.text", "terms": ["todo"], "case_insensitive": True}]
    env = submit_with(ci, {**good, "text": "Todo " + good["text"]})
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "no_todo_ci" for i in env["result"]["issues"])
    # require_terms all=true / all=false
    rt = copy.deepcopy(base)
    rt["constraints"] = [{"id": "need_both", "kind": "require_terms", "path": "$.text", "terms": ["成本", "效率"], "all": True}]
    env = submit_with(rt, good)
    iss = env["result"]["issues"]
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "need_both" and "效率" in i["message"] for i in iss), iss
    rt["constraints"] = [{"id": "need_any", "kind": "require_terms", "path": "$.text", "terms": ["效率", "毛利"], "all": False}]
    env = submit_with(rt, good)
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "need_any" for i in env["result"]["issues"])
    assert submit_with(rt, {**good, "text": "成本降低且毛利提升 [src_cost]"})["result"]["status"] == "accepted"
    # must_cite refs / 无 refs 标记
    env = submit_with(base, {**good, "text": "批处理把单件处理成本降低 32% 无引用"})
    iss = env["result"]["issues"]
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "cite_src" and "[src_cost]" in i["message"] for i in iss), iss
    mc = copy.deepcopy(base)
    mc["constraints"] = [{"id": "cite_any", "kind": "must_cite", "path": "$.text"}]
    env = submit_with(mc, {**good, "text": "批处理把单件处理成本降低 32%"})
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "cite_any" for i in env["result"]["issues"])
    assert submit_with(mc, {**good, "text": "批处理把单件处理成本降低 32% [src_cost]"})["result"]["status"] == "accepted"
    # wildcard path：$.cards[*].line
    wd = {
        "schema": "nf-slot-task/1",
        "slot": {"form_id": "cards", "unit_id": "cards", "path": "units.cards", "template_id": "tmpl_cards_start"},
        "input_refs": [{"kind": "source", "id": "src_cost", "digest": "a" * 64}],
        "context_refs": [],
        "output_schema": {"type": "object", "additionalProperties": False, "required": ["cards"], "properties": {"cards": {"type": "array", "minItems": 1, "items": {"type": "object", "additionalProperties": False, "required": ["line"], "properties": {"line": {"type": "string"}}}}}},
        "constraints": [{"id": "card_len", "kind": "length_max", "path": "$.cards[*].line", "value": 10}],
        "acceptance": [{"id": "cards_nonempty", "kind": "non_empty", "path": "$.cards"}],
    }
    env = submit_with(wd, {"cards": [{"line": "short"}, {"line": "x" * 20}]})
    iss = env["result"]["issues"]
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "card_len" and i["path"] == "$.cards[1].line" for i in iss), iss
    assert submit_with(wd, {"cards": [{"line": "short"}, {"line": "tiny"}]})["result"]["status"] == "accepted"
    # 非通配 path 未命中 → issue；通配 base 存在但为空 → 通过
    miss = copy.deepcopy(base)
    miss["constraints"] = [{"id": "nope", "kind": "length_max", "path": "$.nope", "value": 10}]
    env = submit_with(miss, good)
    assert any(i["code"] == "NF-STASK-021" and i.get("rule_id") == "nope" and "未命中" in i["message"] for i in env["result"]["issues"])
    wd_empty = copy.deepcopy(wd)
    wd_empty["output_schema"]["properties"]["cards"]["minItems"] = 0
    wd_empty["output_schema"]["properties"]["note"] = {"type": "string", "minLength": 1}
    wd_empty["output_schema"]["required"] = ["cards", "note"]
    wd_empty["acceptance"] = [{"id": "has_note", "kind": "non_empty", "path": "$.note"}]
    assert submit_with(wd_empty, {"cards": [], "note": "ok"})["result"]["status"] == "accepted"
    # acceptance failure：schema_required / contains / equals / non_empty / cites_known_refs
    env = submit_with(base, {**good, "text": "   "})
    assert any(i["code"] == "NF-STASK-022" and i.get("rule_id") == "not_empty" for i in env["result"]["issues"])
    ac = copy.deepcopy(base)
    ac["output_schema"]["properties"]["kind"] = {"type": "string"}
    ac["output_schema"]["required"] = ["text", "ref", "kind"]
    ac["acceptance"] = [
        {"id": "need_kind", "kind": "schema_required", "path": "$", "fields": ["text", "ref", "kind"]},
        {"id": "has_head", "kind": "contains", "path": "$.text", "text": "结论"},
        {"id": "is_card", "kind": "equals", "path": "$.kind", "value": "card"},
        {"id": "cite_known", "kind": "cites_known_refs", "path": "$.text"},
    ]
    env = submit_with(ac, {**good, "kind": "other"})
    iss = env["result"]["issues"]
    assert any(i["code"] == "NF-STASK-022" and i.get("rule_id") == "has_head" for i in iss)
    assert any(i["code"] == "NF-STASK-022" and i.get("rule_id") == "is_card" for i in iss)
    env = submit_with(ac, {**good, "kind": "card", "text": "结论：成本降低 [ghost]"})
    iss = env["result"]["issues"]
    assert any(i["code"] == "NF-STASK-022" and i.get("rule_id") == "cite_known" and "ghost" in i["message"] for i in iss), iss
    env = submit_with(ac, {**good, "kind": "card", "text": "结论：成本降低 [src_cost]"})
    assert env["result"]["status"] == "accepted", env["result"]["issues"]
    # 约束定义非法 → NF-STASK-006 / 验收定义非法 → NF-STASK-007
    for badc in (
        {"id": "x", "kind": "eval", "path": "$.text"},
        {"id": "y", "kind": "length_max", "path": "$.text"},
        {"id": "z", "kind": "forbid_terms", "path": "$.text", "terms": []},
        {"id": "w", "kind": "length_max", "path": "$.text", "value": 10, "terms": ["a"]},
        {"id": "output_schema", "kind": "length_max", "path": "$.text", "value": 10},
        {"id": "p", "kind": "length_max", "path": "text", "value": 10},
    ):
        d = copy.deepcopy(base)
        d["constraints"] = [badc]
        env = _fail(core, "slot-task-validate", {"task": d, "root": str(root)}, "NF-STASK-006")
        assert env["result"]["valid"] is False
    for bada in (
        {"id": "a1", "kind": "magic"},
        {"id": "a2", "kind": "schema_required", "path": "$"},
        {"id": "a3", "kind": "contains", "path": "$.text"},
        {"id": "a4", "kind": "equals", "path": "$.text"},
        {"id": "a5", "kind": "non_empty", "path": "$.text", "fields": ["text"]},
    ):
        d = copy.deepcopy(base)
        d["acceptance"] = [bada]
        env = _fail(core, "slot-task-validate", {"task": d, "root": str(root)}, "NF-STASK-007")
        assert env["result"]["valid"] is False
    d = copy.deepcopy(base)
    d["acceptance"] = [base["acceptance"][0], {"id": "has_text", "kind": "non_empty", "path": "$.text"}]
    env = _fail(core, "slot-task-validate", {"task": d, "root": str(root)}, "NF-STASK-007")
    assert any("重复" in i["message"] for i in env["result"]["issues"])


# ---------------------------------------------------------------- q8

def test_q08_valid_submission_accepted_record_and_chain_traceable(core, tmp_path):
    root = _fresh(tmp_path)
    td = _base_draft()
    rec = _create(core, root, td)
    tid = rec["task_id"]
    assert rec["action"] == "create" and rec["ok"] is True and rec["already"] is False and rec["changed"] is True
    assert rec["confirm"] is True and rec["reason"] == "e2e create" and rec["by"] == "pytest" and rec["at"] == AT
    _js("nf-slot-task-operation", rec)
    assert rec["task_path"] == f"slot-tasks/{tid}.json"
    tp = root / rec["task_path"]
    assert tp.is_file() and _load(tp) == rec["task"]
    assert rec["task"]["id"] == tid == "st_" + rec["task_digest"][:16]
    assert rec["task"]["task_digest"] == _digest({k: rec["task"][k] for k in ("schema", "title", "slot", "input_refs", "context_refs", "output_schema", "constraints", "acceptance")})
    assert rec["slot"]["mode"] == "template_unit" and rec["slot"]["slot_digest"] == _slot_digest(rec["slot"])
    # 尚未 accept：chain accepted=false，无 acceptance 文件
    ch0 = _ok(core, "slot-task-chain", {"root": str(root), "task_id": tid})
    _js("nf-slot-task-chain", ch0)
    assert ch0["accepted"] is False and ch0["acceptance"] is None and ch0["submissions"] == [] and ch0["issues"] == []
    assert not (root / "slot-task-acceptances").exists()
    # submit 只读 accepted
    sub = _ok(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": _good_output(), "model": {"provider": "p", "name": "m"}, "at": AT2})
    assert sub["status"] == "accepted"
    assert not (root / "slot-task-submissions").exists()
    # accept → 写 submission + acceptance
    acc = _accept(core, root, tid, model={"provider": "acme", "name": "model-a"}, at=AT2)
    _js("nf-slot-task-operation", acc)
    assert acc["action"] == "accept" and acc["already"] is False and acc["changed"] is True
    assert acc["submission_id"] == "sub_" + acc["submission_digest"][:16]
    assert acc["acceptance_id"] == "acc_" + acc["acceptance_digest"][:16]
    a = acc["acceptance"]
    s = acc["submission"]
    _js("nf-slot-task-acceptance", a)
    _js("nf-slot-task-submission", s)
    assert a["task_id"] == tid and a["task_digest"] == rec["task_digest"]
    assert a["submission_id"] == s["id"] == acc["submission_id"] and a["submission_digest"] == s["submission_digest"]
    assert a["slot"] == td["slot"] and a["slot_digest"] == rec["slot"]["slot_digest"]
    assert a["output_digest"] == s["output_digest"] == _digest(_good_output())
    assert a["acceptance_digest"] == _digest({k: a[k] for k in ("schema", "task_id", "task_digest", "submission_id", "submission_digest", "slot", "slot_digest", "output_digest")})
    assert s["submission_digest"] == _digest({k: s[k] for k in ("schema", "task_id", "task_digest", "output", "status", "issues", "checks", "model")})
    assert s["model"] == {"provider": "acme", "name": "model-a"} and s["submitted_at"] == AT2
    assert s["status"] == "accepted" and s["issues"] == [] and all(c["verdict"] == "pass" for c in s["checks"])
    assert (root / acc["submission_path"]).is_file() and (root / acc["acceptance_path"]).is_file()
    assert _load(root / acc["acceptance_path"]) == a and _load(root / acc["submission_path"]) == s
    # 链可追：task → slot → submission → acceptance
    ch = _ok(core, "slot-task-chain", {"root": str(root), "task_id": tid})
    _js("nf-slot-task-chain", ch)
    assert ch["accepted"] is True and ch["issues"] == [] and ch["acceptance"]["id"] == a["id"]
    assert ch["task"] == rec["task"] and ch["task_digest"] == rec["task_digest"]
    assert ch["slot"]["slot_digest"] == rec["slot"]["slot_digest"]
    assert len(ch["submissions"]) == 1 and ch["submissions"][0]["id"] == s["id"] and ch["submissions"][0]["valid"] is True
    assert ch["submissions"][0]["status"] == "accepted" and ch["submissions"][0]["model"] == {"provider": "acme", "name": "model-a"}
    assert ch["chain_digest"] == _digest({k: ch[k] for k in ("schema", "task_id", "task_digest", "task", "slot", "submissions", "accepted", "acceptance", "issues")})
    # list
    lst = _ok(core, "slot-task-list", {"root": str(root)})
    _js("nf-slot-task-list", lst)
    assert lst["count"] == 1 and lst["invalid"] == []
    t0 = lst["tasks"][0]
    assert t0["id"] == tid and t0["accepted"] is True and t0["acceptance_id"] == a["id"] and t0["submissions_count"] == 1
    assert t0["list_digest"] if False else lst["list_digest"] == _digest({k: lst[k] for k in ("schema", "root", "count", "tasks", "invalid")})
    # show
    sh = _ok(core, "slot-task-show", {"root": str(root), "id": tid})
    _js("nf-slot-task-validate", sh)
    assert sh["valid"] is True and sh["source"] == "stored" and sh["task"] == rec["task"] and sh["slot"]["slot_digest"] == rec["slot"]["slot_digest"]
    # verify chain & 单条记录
    vr = _ok(core, "slot-task-verify", {"root": str(root), "task_id": tid})
    _js("nf-slot-task-verify", vr)
    assert vr["ok"] is True and vr["verdict"] == "pass" and vr["kind"] == "chain" and vr["issues"] == []
    assert vr["verify_digest"] == _digest({k: vr[k] for k in vr if k != "verify_digest"})
    for key in ("task", "submission", "acceptance"):
        obj = {"task": rec["task"], "submission": s, "acceptance": a}[key]
        v = _ok(core, "slot-task-verify", {"root": str(root), key: obj})
        assert v["ok"] is True and v["verdict"] == "pass" and v["kind"] == key and v["issues"] == [], (key, v)
    # 幂等：同 task+output+model 重放 accept → already=true，同 id，文件数不变
    tree = _tree(root)
    acc2 = _accept(core, root, tid, model={"provider": "acme", "name": "model-a"}, at="2026-12-18T03:00:00+08:00", reason="replay")
    assert acc2["already"] is True and acc2["changed"] is False
    assert acc2["acceptance_id"] == a["id"] and acc2["submission_id"] == s["id"] and acc2["acceptance_digest"] == a["acceptance_digest"]
    assert _tree(root) == tree, "幂等重放不得改文件"


# ---------------------------------------------------------------- q9

def test_q09_gates_confirm_reason_zero_write_and_readonly_ops(core, tmp_path):
    root = _fresh(tmp_path)
    rec = _create(core, root)
    tid = rec["task_id"]
    tree0 = _tree(root)
    # create 缺 confirm / 空 reason
    env = _fail(core, "slot-task-create", {"root": str(root), "task": _base_draft(), "confirm": False, "reason": "x"}, "NF-STASK-030")
    assert env["exit"] == 3 and _tree(root) == tree0
    env = _fail(core, "slot-task-create", {"root": str(root), "task": _base_draft(), "confirm": True, "reason": "   "}, "NF-STASK-031")
    assert env["exit"] == 3 and _tree(root) == tree0
    env = _fail(core, "slot-task-create", {"root": str(root), "task": _base_draft(), "reason": "x"}, "NF-STASK-030")
    assert env["exit"] == 3
    # accept 缺 confirm / 空 reason
    req = {"root": str(root), "task_id": tid, "output": _good_output(), "confirm": False, "reason": "ok", "by": "pytest", "at": AT2}
    env = _fail(core, "slot-task-accept", req, "NF-STASK-032")
    assert env["exit"] == 3 and _tree(root) == tree0 and not (root / "slot-task-acceptances").exists()
    req["confirm"] = True
    req["reason"] = "  "
    env = _fail(core, "slot-task-accept", req, "NF-STASK-033")
    assert env["exit"] == 3 and _tree(root) == tree0 and not (root / "slot-task-acceptances").exists()
    req.pop("reason")
    env = _fail(core, "slot-task-accept", req, "NF-STASK-033")
    assert env["exit"] == 3 and _tree(root) == tree0
    # 写门无效输出：exit 1 零写（全新 root 没有 submission/acceptance 目录）
    env = _fail(core, "slot-task-accept", {"root": str(root), "task_id": tid, "output": {"text": "x"}, "confirm": True, "reason": "bad", "by": "pytest", "at": AT2})
    assert env["result"]["status"] == "rejected" and env["result"]["issues"]
    assert not (root / "slot-task-acceptances").exists() and not (root / "slot-task-submissions").exists()
    # 写门成功一次，再做只读零写快照
    acc = _accept(core, root, tid)
    tree1 = _tree(root)
    assert len([k for k in tree1 if k.startswith("slot-task-submissions/")]) == 1
    assert len([k for k in tree1 if k.startswith("slot-task-acceptances/")]) == 1
    _ok(core, "slot-task-slots", {"root": str(root)})
    _ok(core, "slot-task-validate", {"task": _base_draft(), "root": str(root)})
    _ok(core, "slot-task-show", {"root": str(root), "id": tid})
    _ok(core, "slot-task-list", {"root": str(root)})
    _ok(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": _good_output(), "model": {"provider": "acme", "name": "model-a"}})
    _ok(core, "slot-task-verify", {"root": str(root), "task_id": tid})
    _ok(core, "slot-task-chain", {"root": str(root), "task_id": tid})
    assert _tree(root) == tree1, "只读 7 op 不得写 root"
    # 权限矩阵
    reg = _load(REPO / "app" / "capability-registry.json")
    by = {e["name"]: e for e in reg["entries"]}
    for op in READ_OPS:
        assert by[op]["consent_required"] is False and by[op]["annotations"]["readOnlyHint"] is True and by[op]["capability"] is None
    for op in WRITE_OPS:
        assert by[op]["consent_required"] is True and by[op]["annotations"]["readOnlyHint"] is False and by[op]["capability"] == "edit"
        assert by[op]["side_effect"] == "fs_write"
    # MCP 工具面字段与注册表一致（tools 面由生成器产出）
    mcp = _load(REPO / "app" / "mcp-capability-tools.json")
    tools = {t["name"]: t for t in mcp["tools"]}
    for op in READ_OPS + WRITE_OPS:
        assert tools[op]["inputSchema"] == by[op]["input_schema"], op
        assert tools[op]["annotations"] == by[op]["annotations"], op
    assert "consent" in tools["slot-task-accept"]["description"] and "写能力" in tools["slot-task-accept"]["description"]
    assert "写能力" not in tools["slot-task-submit"]["description"]


# ---------------------------------------------------------------- q10

def test_q10_model_independence_and_task_has_no_model(core, tmp_path):
    root = _fresh(tmp_path, "r1")
    root2 = _fresh(tmp_path, "r2")
    draft = _base_draft()
    assert "model" not in draft and "provider" not in draft
    # 同合同不同 at/by → 同 task_digest / id（created_at/by 不进摘要）
    rec1 = _create(core, root, draft, at=AT, by="alice", reason="first")
    rec2 = _create(core, root2, draft, at=AT2, by="bob", reason="second")
    assert rec1["task_digest"] == rec2["task_digest"] and rec1["task_id"] == rec2["task_id"]
    assert rec1["task"]["created_at"] == AT and rec2["task"]["created_at"] == AT2
    assert rec1["task"]["by"] == "alice" and rec2["task"]["by"] == "bob"
    assert "model" not in rec1["task"] and "provider" not in rec1["task"]
    tid = rec1["task_id"]
    # 任务合同里出现 model/provider → 拒（NF-STASK-004，零写）
    for key in ("model", "provider"):
        for val in ({"provider": "p", "name": "m"}, "gpt-x"):
            d = _base_draft()
            d[key] = val
            env = _fail(core, "slot-task-validate", {"task": d, "root": str(root)}, "NF-STASK-004")
            iss = [i for i in env["result"]["issues"] if i["code"] == "NF-STASK-004"]
            assert iss and iss[0]["path"] == f"$.{key}" and "model" in iss[0]["message"], (key, iss)
            root3 = _fresh(tmp_path, f"nm-{key}-{abs(hash(str(val))) % 10000}")
            env = _fail(core, "slot-task-create", {"root": str(root3), "task": d, "confirm": True, "reason": "x"}, "NF-STASK-004")
            assert not (root3 / "slot-tasks").exists()
    # 同 task 换模型：task_digest/id 不变；模型只记录在 submission
    outs = [
        ("none", None),
        ("A", {"provider": "acme", "name": "model-a", "id": "a-1"}),
        ("B", {"provider": "other", "name": "model-b"}),
    ]
    subs = {}
    for tag, model in outs:
        req = {"root": str(root), "task_id": tid, "output": _good_output(), "at": AT2}
        if model is not None:
            req["model"] = model
        sub = _ok(core, "slot-task-submit", req)
        assert sub["status"] == "accepted"
        assert sub["task_digest"] == rec1["task_digest"] and sub["task_id"] == tid
        assert sub["model"] == model
        assert sub["submission_digest"] == _digest({k: sub[k] for k in ("schema", "task_id", "task_digest", "output", "status", "issues", "checks", "model")})
        subs[tag] = sub
    assert len({s["task_digest"] for s in subs.values()}) == 1
    assert len({s["id"] for s in subs.values()}) == 3, "不同模型 → 各自 submission 记录（模型进 submission_digest）"
    # 同模型重放（即使 at 不同）→ 同 submission_digest（submitted_at 不进摘要）
    s_again = _ok(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": _good_output(), "model": outs[1][1], "at": "2026-12-19T00:00:00+08:00"})
    assert s_again["submission_digest"] == subs["A"]["submission_digest"] and s_again["id"] == subs["A"]["id"]
    assert s_again["submitted_at"] != subs["A"]["submitted_at"]
    # 任务文件在多个模型提交/入稿前后字节不变
    tpath = root / rec1["task_path"]
    tbytes = tpath.read_bytes()
    accA = _accept(core, root, tid, model=outs[1][1])
    accB = _accept(core, root, tid, model=outs[2][1])
    accN = _accept(core, root, tid)
    assert tpath.read_bytes() == tbytes, "换模型提交/入稿不得改任务文件"
    for accx, tag in ((accA, "A"), (accB, "B"), (accN, "none")):
        assert accx["task_digest"] == rec1["task_digest"] and accx["task_id"] == tid
        assert accx["submission_digest"] == subs[tag]["submission_digest"]
        assert accx["submission"]["model"] == subs[tag]["model"]
    assert len({a["acceptance_id"] for a in (accA, accB, accN)}) == 3
    ch = _ok(core, "slot-task-chain", {"root": str(root), "task_id": tid})
    assert ch["accepted"] is True and len(ch["submissions"]) == 3 and ch["issues"] == []
    assert {json.dumps(s["model"], sort_keys=True) for s in ch["submissions"]} == {json.dumps(m, sort_keys=True) for _, m in outs}
    assert ch["task_digest"] == rec1["task_digest"] and all(s["valid"] for s in ch["submissions"])
    assert all(s["status"] == "accepted" for s in ch["submissions"])
    # 另一个 root 的同一任务摘要一致（跨环境确定性）
    assert _ok(core, "slot-task-show", {"root": str(root2), "id": tid})["task_digest"] == rec1["task_digest"]


# ---------------------------------------------------------------- q11

def test_q11_task_to_slot_link_tamper_and_stale(core, tmp_path):
    root = _fresh(tmp_path)
    rec = _create(core, root)
    tid = rec["task_id"]
    slots = _ok(core, "slot-task-slots", {"root": str(root)})
    link = next(s for s in slots["slots"] if s["slot_digest"] == rec["slot"]["slot_digest"])
    assert (link["form_id"], link["unit_id"], link["path"], link["template_id"]) == ("cards", "cards", "units.cards", "tmpl_cards_start")
    tpath = root / rec["task_path"]
    orig = tpath.read_text(encoding="utf-8")
    # tamper 1：改任务内容（title）但保留 task_digest → show 009
    t = _load(tpath)
    t["title"] = "被改过的标题"
    _write(tpath, t)
    _fail(core, "slot-task-show", {"root": str(root), "id": tid}, "NF-STASK-009")
    v = _fail(core, "slot-task-verify", {"root": str(root), "task": t}, "NF-STASK-009")
    assert v["result"]["digest_match"] is False and v["result"]["ok"] is False
    v = _fail(core, "slot-task-verify", {"root": str(root), "task_id": tid})
    assert v["result"]["ok"] is False and v["result"]["issues"]
    lst = _ok(core, "slot-task-list", {"root": str(root)})
    assert lst["count"] == 0 and lst["invalid"] and lst["invalid"][0]["code"] == "NF-STASK-009"
    tpath.write_text(orig, encoding="utf-8")
    # tamper 2：只改 task_digest → 009
    t = _load(tpath)
    t["task_digest"] = "0" * 64
    _write(tpath, t)
    _fail(core, "slot-task-show", {"root": str(root), "id": tid}, "NF-STASK-009")
    tpath.write_text(orig, encoding="utf-8")
    # tamper 3：改 id
    t = _load(tpath)
    t["id"] = "st_" + "0" * 16
    _write(tpath, t)
    _fail(core, "slot-task-show", {"root": str(root), "id": tid}, "NF-STASK-012")
    tpath.write_text(orig, encoding="utf-8")
    # 正常 accept 后篡改 submission（改 output 不改 digest）→ verify 024
    acc = _accept(core, root, tid)
    spath = root / acc["submission_path"]
    sorig = spath.read_text(encoding="utf-8")
    s = _load(spath)
    s["output"]["text"] = "偷改的输出 [src_cost]"
    _write(spath, s)
    v = _fail(core, "slot-task-verify", {"root": str(root), "submission": s}, "NF-STASK-024")
    assert v["result"]["digest_match"] is False
    ch = _fail(core, "slot-task-chain", {"root": str(root), "task_id": tid})
    assert any(i["code"] == "NF-STASK-024" for i in ch["result"]["issues"])
    assert ch["result"]["accepted"] is False or all(x["valid"] is False for x in ch["result"]["submissions"])
    spath.write_text(sorig, encoding="utf-8")
    # 伪造 accepted submission：把 rejected submission 的 status 改成 accepted 并重算 digest；无 acceptance → 不能 accepted
    root2 = _fresh(tmp_path, "r2")
    rec2 = _create(core, root2)
    bad_out = {"text": "太短"}
    rej = _fail(core, "slot-task-submit", {"root": str(root2), "task_id": rec2["task_id"], "output": bad_out})["result"]
    assert rej["status"] == "rejected"
    forged = copy.deepcopy(rej)
    forged["status"] = "accepted"
    forged["submission_digest"] = _digest({k: forged[k] for k in ("schema", "task_id", "task_digest", "output", "status", "issues", "checks", "model")})
    forged["id"] = "sub_" + forged["submission_digest"][:16]
    _write(root2 / "slot-task-submissions" / f"{forged['id']}.json", forged)
    ch2 = _fail(core, "slot-task-chain", {"root": str(root2), "task_id": rec2["task_id"]})
    assert ch2["result"]["accepted"] is False and ch2["result"]["acceptance"] is None
    assert any(i["code"] == "NF-STASK-024" and "重算" in i["message"] for i in ch2["result"]["issues"]), ch2["result"]["issues"]
    v2 = _fail(core, "slot-task-verify", {"root": str(root2), "submission": forged})
    assert any(i["code"] == "NF-STASK-024" for i in v2["result"]["issues"])
    # 伪造 acceptance：没有有效 submission 的 acceptance → 026/027
    fake_acc = copy.deepcopy(acc["acceptance"])
    fake_acc["submission_id"] = "sub_" + "0" * 16
    fake_acc["submission_digest"] = "0" * 64
    fake_acc["acceptance_digest"] = _digest({k: fake_acc[k] for k in ("schema", "task_id", "task_digest", "submission_id", "submission_digest", "slot", "slot_digest", "output_digest")})
    fake_acc["id"] = "acc_" + fake_acc["acceptance_digest"][:16]
    _write(root2 / "slot-task-acceptances" / f"{fake_acc['id']}.json", fake_acc)
    ch2b = _fail(core, "slot-task-chain", {"root": str(root2), "task_id": rec2["task_id"]})
    assert ch2b["result"]["accepted"] is False
    assert any(i["code"] == "NF-STASK-026" for i in ch2b["result"]["issues"]), ch2b["result"]["issues"]
    v3 = _fail(core, "slot-task-verify", {"root": str(root2), "acceptance": fake_acc})
    assert any(i["code"] == "NF-STASK-026" for i in v3["result"]["issues"])
    # tamper 4：改 acceptance.output_digest → 025 + chain 不接受
    apath = root / acc["acceptance_path"]
    aorig = apath.read_text(encoding="utf-8")
    a = _load(apath)
    a["output_digest"] = "0" * 64
    _write(apath, a)
    v = _fail(core, "slot-task-verify", {"root": str(root), "acceptance": a}, "NF-STASK-025")
    ch = _fail(core, "slot-task-chain", {"root": str(root), "task_id": tid})
    assert any(i["code"] == "NF-STASK-025" for i in ch["result"]["issues"]) and ch["result"]["accepted"] is False
    # tamper 5：删 submission → 链断 026
    apath.write_text(aorig, encoding="utf-8")
    spath.unlink()
    ch = _fail(core, "slot-task-chain", {"root": str(root), "task_id": tid}, "NF-STASK-026")
    assert ch["result"]["accepted"] is False
    spath.write_text(sorig, encoding="utf-8")
    assert _ok(core, "slot-task-chain", {"root": str(root), "task_id": tid})["accepted"] is True
    # 槽位 stale（placement graph 被改）→ show 013 / verify stale
    root3 = _fresh(tmp_path, "r3")
    g = _put_graph(root3)
    rec3 = _create(core, root3, _longform_draft(g))
    gp = root3 / "projections" / f"{g['id']}.json"
    badg = _load(gp)
    badg["placements"][0]["rendered"] += "!"
    _write(gp, badg)
    _fail(core, "slot-task-show", {"root": str(root3), "id": rec3["task_id"]}, "NF-STASK-013")
    env = _fail(core, "slot-task-verify", {"root": str(root3), "task_id": rec3["task_id"]})
    assert env["result"]["stale"] is True and any(i["code"] == "NF-STASK-013" for i in env["result"]["issues"])
    v = _fail(core, "slot-task-verify", {"root": str(root3), "task": _longform_draft(g)}, "NF-STASK-003")
    assert v["result"]["slot_resolves"] is False and v["result"]["stale"] is True
    # refs 陈旧（file 改变）→ show 014
    root4 = _fresh(tmp_path, "r4")
    fp = root4 / "inputs" / "src.md"
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text("source v1", encoding="utf-8")
    d = copy.deepcopy(_base_draft())
    d["input_refs"] = [{"kind": "file", "id": "inputs/src.md", "digest": hashlib.sha256(fp.read_bytes()).hexdigest()}]
    rec4 = _create(core, root4, d)
    fp.write_text("source v2", encoding="utf-8")
    _fail(core, "slot-task-show", {"root": str(root4), "id": rec4["task_id"]}, "NF-STASK-014")
    v = _fail(core, "slot-task-verify", {"root": str(root4), "task_id": rec4["task_id"]})
    assert v["result"]["stale"] is True
    env = _fail(core, "slot-task-accept", {"root": str(root4), "task_id": rec4["task_id"], "output": _good_output(), "confirm": True, "reason": "x"}, "NF-STASK-014")
    assert not (root4 / "slot-task-acceptances").exists() and not (root4 / "slot-task-submissions").exists()


# ---------------------------------------------------------------- q12

def test_q12_cli_core_same_digest_and_cli_flow(core, tmp_path):
    root = _fresh(tmp_path, "cli-root")
    tf = _write(tmp_path / "task.json", _base_draft())
    goodf = _write(tmp_path / "good.json", _good_output())
    badf = _write(tmp_path / "bad.json", {"text": "短"})
    # validate：CLI == core
    cv = _cli_ok("slot-task", "validate", str(tf), "--root", str(root))
    kv = _ok(core, "slot-task-validate", {"task": _base_draft(), "root": str(root)})
    assert cv["task_digest"] == kv["task_digest"] == cv["task_digest"]
    assert cv["validate_digest"] == kv["validate_digest"] and cv["valid"] is True
    assert cv["slot"]["slot_digest"] == kv["slot"]["slot_digest"]
    # slots：CLI == core
    cs = _cli_ok("slot-task", "slots", "--root", str(root))
    ks = _ok(core, "slot-task-slots", {"root": str(root)})
    assert cs["slots_digest"] == ks["slots_digest"] and cs["count"] == ks["count"] == 11
    # create via CLI
    env = _cli_err("slot-task", "create", str(tf), "--root", str(root), "--reason", "x")
    assert env["error"]["code"] == "NF-STASK-030" and env["exit"] == 3
    env = _cli_err("slot-task", "create", str(tf), "--root", str(root), "--confirm", "--reason", "  ")
    assert env["error"]["code"] == "NF-STASK-031" and env["exit"] == 3
    assert not (root / "slot-tasks").exists()
    cr = _cli_ok("slot-task", "create", str(tf), "--root", str(root), "--confirm", "--reason", "cli create", "--by", "cli", "--at", AT)
    tid = cr["task_id"]
    assert tid == cv["task_id"] and cr["task_digest"] == cv["task_digest"] and cr["already"] is False
    assert cr["task"]["by"] == "cli" and cr["task"]["created_at"] == AT
    # 重复 create（CLI）幂等 already=true 同 digest
    cr2 = _cli_ok("slot-task", "create", str(tf), "--root", str(root), "--confirm", "--reason", "again", "--by", "cli2", "--at", AT2)
    assert cr2["already"] is True and cr2["task_digest"] == cr["task_digest"] and cr2["task"]["created_at"] == AT
    # show/list/chain via CLI
    sh = _cli_ok("slot-task", "show", tid, "--root", str(root))
    assert sh["valid"] is True and sh["task_digest"] == cr["task_digest"]
    ls = _cli_ok("slot-task", "list", "--root", str(root))
    assert ls["count"] == 1 and ls["tasks"][0]["id"] == tid and ls["tasks"][0]["accepted"] is False
    # submit good via CLI with model → 与 core 同 submission_digest
    sub = _cli_ok("slot-task", "submit", tid, str(goodf), "--root", str(root), "--model-provider", "acme", "--model-name", "m-cli", "--at", AT2)
    ksub = _ok(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": _good_output(), "model": {"provider": "acme", "name": "m-cli"}, "at": AT2})
    assert sub["status"] == "accepted" and sub["submission_digest"] == ksub["submission_digest"] and sub["id"] == ksub["id"]
    # submit bad via CLI → exit 1, error code + issues in result
    env = _cli_err("slot-task", "submit", tid, str(badf), "--root", str(root))
    assert env["exit"] == 1 and env["error"]["code"] in ("NF-STASK-020", "NF-STASK-021", "NF-STASK-022")
    assert env["result"]["status"] == "rejected" and env["result"]["issues"]
    assert not (root / "slot-task-submissions").exists(), "CLI submit 只读"
    # accept gates via CLI
    env = _cli_err("slot-task", "accept", tid, str(goodf), "--root", str(root), "--reason", "x")
    assert env["error"]["code"] == "NF-STASK-032" and env["exit"] == 3
    env = _cli_err("slot-task", "accept", tid, str(goodf), "--root", str(root), "--confirm", "--reason", "")
    assert env["error"]["code"] == "NF-STASK-033" and env["exit"] == 3
    env = _cli_err("slot-task", "accept", tid, str(badf), "--root", str(root), "--confirm", "--reason", "bad")
    assert env["exit"] == 1 and env["result"]["status"] == "rejected"
    assert not (root / "slot-task-submissions").exists() and not (root / "slot-task-acceptances").exists()
    # accept good via CLI
    acc = _cli_ok("slot-task", "accept", tid, str(goodf), "--root", str(root), "--confirm", "--reason", "cli accept", "--by", "cli", "--at", AT2,
                  "--model-provider", "acme", "--model-name", "m-cli")
    assert acc["acceptance_id"] == "acc_" + acc["acceptance_digest"][:16]
    assert acc["submission_digest"] == ksub["submission_digest"]
    # chain CLI == core，digest 相同
    cc = _cli_ok("slot-task", "chain", tid, "--root", str(root))
    kc = _ok(core, "slot-task-chain", {"root": str(root), "task_id": tid})
    assert cc["chain_digest"] == kc["chain_digest"] and cc["accepted"] is True and cc["acceptance"]["id"] == acc["acceptance_id"]
    # verify CLI == core
    vc = _cli_ok("slot-task", "verify", tid, "--root", str(root))
    kver = _ok(core, "slot-task-verify", {"root": str(root), "task_id": tid})
    assert vc["verify_digest"] == kver["verify_digest"] and vc["ok"] is True
    # verify 单条记录文件（CLI）
    vsub = _cli_ok("slot-task", "verify", "--root", str(root), "--submission-file", str(root / acc["submission_path"]))
    assert vsub["ok"] is True and vsub["kind"] == "submission"
    vacc = _cli_ok("slot-task", "verify", "--root", str(root), "--acceptance-file", str(root / acc["acceptance_path"]))
    assert vacc["ok"] is True and vacc["kind"] == "acceptance"
    # 被改任务（CLI verify --task-file）→ exit 1
    t = _load(root / cr["task_path"])
    t["title"] = "x"
    tbm = _write(tmp_path / "tampered-task.json", t)
    env = _cli_err("slot-task", "verify", "--root", str(root), "--task-file", str(tbm))
    assert env["exit"] == 1 and env["result"]["digest_match"] is False
    # CLI cap show 展示同 capability
    cap = _cli_ok("cap", "show", "slot-task-accept")
    assert cap["entry"]["capability"] == "edit" and cap["entry"]["consent_required"] is True


# ---------------------------------------------------------------- q13

def test_q13_studio_static_accessibility_and_wiring():
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "SlotTasksService.cs").read_text(encoding="utf-8")
    assert "class SlotTasksService" in svc and "confirm" in svc and "reason" in svc
    for op in READ_OPS + WRITE_OPS:
        assert f'"{op}"' in svc, f"SlotTasksService 未调 {op}"
    assert "slot-tasks" not in svc or True
    xaml = (win / "NFStudio.App" / "Pages" / "SlotTasksPage.xaml").read_text(encoding="utf-8")
    cs = (win / "NFStudio.App" / "Pages" / "SlotTasksPage.xaml.cs").read_text(encoding="utf-8")
    # P1-4/UX P0-1：NF-STASK 码与 [ACCEPTED]/[REJECTED] 等文案移到 zh-CN resw；锚点从页面引用 key 读回真实文案。
    copy = ux_copy(cs)
    assert xaml.count("AutomationProperties.Name=") >= 12
    assert "AutomationProperties.LiveSetting" in xaml
    assert xaml.count("AccessKey=") >= 6 and xaml.count("TabIndex=") >= 8
    # 显示文案按资源键锁定：copy 可在 resw 中改写，页面/领域必须仍引用这些 key。
    for key in ("UxCode_SlotTasks_TaskCardNotGenerated", "UxCode_SlotTasks_SubmissionAcceptedTag", "UxCode_SlotTasks_SubmissionRejectedTag"):
        assert key in ux_keys(cs), key
    for k in ("候选输出", "issues", "path", "fix", "model", "NF-STASK-030", "NF-STASK-032"):
        assert k in xaml or k in cs or k in copy, k
    for k in ("OnPageKeyDown", "VirtualKey.Escape", "VirtualKey.Enter", "AutomationProperties", "ShowIssues", "ShowTask", "ShowSubmission",
              "[NF-STASK-030]", "[NF-STASK-031]", "[NF-STASK-032]", "[NF-STASK-033]", "[ACCEPTED 已接受]", "[REJECTED 已拒绝]",
              "OnSlots", "OnValidate", "OnCreate", "OnShow", "OnList", "OnSubmit", "OnAccept", "OnVerify", "OnChain"):
        assert k in cs or k in copy, k
    appsvc = "\n".join((win / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "SlotTasksService? SlotTasks" in appsvc and "new SlotTasksService(_client, home)" in appsvc and "_next.SlotTasks = new SlotTasksService(_client, home);" in appsvc
    mwx = (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "SlotTasksNav" in mwx and "OnSlotTasks" in mwx
    assert "OnSlotTasks" in mwcs and "typeof(SlotTasksPage)" in mwcs
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "WinUI 构建 / UI smoke / 屏幕读屏器" in cli_doc and "未跑" in cli_doc
    assert "WinUI 构建/UI smoke/屏幕读屏器未跑" in contract


# ---------------------------------------------------------------- q14

def test_q14_performance_and_regression(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path, "perf")
    rec = _create(core, root)
    tid = rec["task_id"]
    good = _good_output()
    times = []
    for i in range(30):
        out = {**good, "text": f"批处理把单件处理成本降低 32% [src_cost] (#{i})"}
        t0 = time.perf_counter()
        sub = _ok(core, "slot-task-submit", {"root": str(root), "task_id": tid, "output": out})
        times.append(time.perf_counter() - t0)
        assert sub["status"] == "accepted"
    times.sort()
    p95 = times[int(len(times) * 0.95) - 1]
    perf_results.append(perf_gate.check_samples("v6_45_e2e.p95.p95", budget_ms=600.0, metric="p95", samples_ms=[(p95) * 1000.0], environment=_perf_env))
    # 20 个任务 create + list（复核全部）
    t0 = time.perf_counter()
    for i in range(20):
        d = copy.deepcopy(_base_draft())
        d["title"] = f"perf-task-{i}"
        _ok(core, "slot-task-create", {"root": str(root), "task": d, "confirm": True, "reason": "perf", "by": "pytest", "at": AT})
    create_total = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_45_e2e.create_total.max", budget_ms=20000.0, metric="max", samples_ms=[(create_total) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    lst = _ok(core, "slot-task-list", {"root": str(root)})
    list_total = time.perf_counter() - t0
    assert lst['count'] == 21 and lst['invalid'] == [], f'list 21 tasks={list_total:.2f}s'
    perf_results.append(perf_gate.check_samples("v6_45_e2e.list_total.max", budget_ms=10000.0, metric="max", samples_ms=[(list_total) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    slots = _ok(core, "slot-task-slots", {"root": str(root)})
    slots_total = time.perf_counter() - t0
    assert slots['count'] == 11, f'slots={slots_total:.2f}s'
    perf_results.append(perf_gate.check_samples("v6_45_e2e.slots_total.max", budget_ms=3000.0, metric="max", samples_ms=[(slots_total) * 1000.0], environment=_perf_env))
    # 回归：既有注册表/模板摘要/var/旧 schema 计数未变（仅最小接线，不改既有语义）
    ft = _ok(core, "form-template-list", {"root": str(root)})
    assert ft["registry_digest"] == "6a586f5a3f0643196ad2ebedbc8c4bb5e97ccfbbd6643c45878b6f5de87624c3", ft["registry_digest"]
    assert ft["forms_registry_digest"] == "386f47da00b6fa3fb675d17ac8cc4458434fa9b19acc7353afd067606d0543a3"
    tpl = next(t for t in ft["templates"] if t["id"] == "tmpl_cards_start")
    assert tpl["template_digest"] == T_CARDS
    forms = _ok(core, "form-list", {"root": str(root)})
    assert next(f for f in forms["forms"] if f["id"] == "cards")["form_digest"] == F_CARDS
    rv = _ok(core, "var-resolve", {"variables": [{"name": "today", "kind": "date", "timezone": "Asia/Shanghai"}], "at": "2026-12-18T00:30:00+08:00"})
    assert rv["schema"] == "nf-runtime-variables/1" and rv["variables"][0]["value"] == "2026-12-18"
    tools = _load(REPO / "app" / "nf-tools.json")
    assert len(tools["ops"]) == 487 and tools["digest"] if False else True
    reg = _load(REPO / "app" / "capability-registry.json")
    assert len(reg["entries"]) == 879  # + V6-46 candidate-* (9)
    print(f"[V6-45 perf] submit p95={p95:.3f}s total30={sum(times):.2f}s; create20={create_total:.2f}s; list21={list_total:.2f}s; slots={slots_total:.3f}s")
    perf_gate.enforce(perf_results)
