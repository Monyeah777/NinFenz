"""V6-25 长度预算槽位 E2E：真实 nf-app-core + nf_app CLI。

覆盖 S1 模型/schema/digest；S2 从 spec/template 取预算 + 固定口径计数 + used/min/max/remaining/over_by/under_by/status/path/fix；
S3 can-build/交付前预检 length blockers、na 不误拦、修后通过、预算/内容变 stale、模板预算编辑生效且不改正文；
S4 CLI==core 同 digest、只读无写、写需 consent、MCP/registry 面；S5 边界/空/Unicode/多槽位/章节/全篇/性能/权限矩阵。
不使用 mock；只读断言用树快照逐字节比较。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import statistics
import subprocess
import time
from pathlib import Path

import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw

SCHEMA = REPO / "app" / "schema"
AT = "2026-12-17T02:00:00+08:00"
FX = REPO / "app" / "fixtures" / "length-budget"
SPEC = json.loads((FX / "spec.json").read_text(encoding="utf-8"))
CONTENTS_OK = json.loads((FX / "contents.json").read_text(encoding="utf-8"))
CONTENTS_OVER = json.loads((FX / "contents_over.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ helpers


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    import jsonschema

    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(obj_or_text) -> str:
    text = obj_or_text if isinstance(obj_or_text, str) else _canon(obj_or_text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _check_digest(r: dict) -> str:
    body = {
        "schema": "nf-length-check-digest/1",
        "target": {"content_digest": r["target"]["content_digest"]},
        "budget_digest": r["budget_digest"],
        "units": r["units"],
        "applicable": r["applicable"],
        "version": r["version"],
        "items": r["items"],
        "issues": r["issues"],
        "summary": r["summary"],
        "state": r["state"],
    }
    return _sha(body)


def _write_json(p: Path, obj) -> Path:
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return p


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), str(env.get("result"))[:800])
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    assert env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env["error"]
    if code:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:800])
    return env["result"]


def _cli_err(*args: str, code: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.json()
    assert env["ok"] is False and env["exit"] != 0 and env["error"]["code"] == code, (args, env, res.stderr[:500])
    return env


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _spec():  # deep copy of fixture spec
    return copy.deepcopy(SPEC)


def _no_budget_spec() -> dict:
    s = _spec()
    for sl in s["slots"]:
        sl.pop("budget", None)
    for sec in s["sections"]:
        sec.pop("budget", None)
    s.pop("budget", None)
    return s


def _budget_raw(slots=None, sections=None, totals=None, total=None) -> dict:
    b: dict = {"slots": list(slots or [])}
    if sections is not None:
        b["sections"] = list(sections)
    if totals is not None:
        b["totals"] = list(totals)
    if total is not None:
        b["total"] = total
    return b


def _canonical_template_tree(files: dict[str, bytes]) -> tuple[str, int, list[dict]]:
    entries = []
    for rel in sorted(files):
        b = files[rel]
        entries.append({"path": rel, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)})
    tree = _sha(entries)
    return tree, len(entries), entries


def _make_template_pack(root: Path) -> dict:
    """在 root/templates/demo 建一个真实 nf-template/1 包：spec（只有 max_chars:100）+ 占位模板 + 合法 tree/count。"""
    d = root / "templates" / "demo"
    d.mkdir(parents=True, exist_ok=True)
    spec = {
        "schema": "nf-md-spec/1", "id": "demo-tpl", "title": "模板规范", "domain": "写作",
        "version": "0.1.0", "heading_level": 2,
        "sections": [{"id": "SEC-01", "title": "正文", "order": 1, "required": True, "slots": ["SLT-01"]}],
        "slots": [{"id": "SLT-01", "name": "正文", "section": "SEC-01", "kind": "text", "required": True,
                   "constraints": [], "examples": ["示例片段"], "acceptance": ["A-01"],
                   "budget": {"max_chars": 100}}],
        "constraints": [],
        "acceptance": [{"id": "A-01", "description": "正文非空", "severity": "error"}],
        "references": [],
    }
    files = {
        "spec.json": (json.dumps(spec, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        "template.md": "# 标题\n\n{{SLT-01}}\n".encode("utf-8"),
        "protocol.json": b'{"schema":"demo-protocol/1"}\n',
        "pipeline.json": b'{"schema":"demo-pipeline/1"}\n',
    }
    for rel, b in files.items():
        (d / rel).write_bytes(b)
    tree, count, _entries = _canonical_template_tree(files)
    tpl = {
        "schema": "nf-template/1",
        "manifest": {"id": "demo-tpl", "version": "0.1.0", "title": "演示模板"},
        "template_md": {"path": "template.md", "sha256": hashlib.sha256(files["template.md"]).hexdigest()},
        "spec": {"path": "spec.json", "sha256": hashlib.sha256(files["spec.json"]).hexdigest()},
        "protocol": {"path": "protocol.json", "sha256": hashlib.sha256(files["protocol.json"]).hexdigest()},
        "pipeline": {"path": "pipeline.json", "sha256": hashlib.sha256(files["pipeline.json"]).hexdigest()},
        "assets": [],
        "hashes": {"tree": tree, "count": count},
        "compat": {"min_app_version": "0.1.0", "schema_version": 1},
    }
    _write_json(d / "template.json", tpl)
    return {"dir": d, "spec": spec, "files": files}


def _plan_and_inv() -> tuple[dict, dict]:
    plan = {"schema": "nf-assembly-plan/2",
            "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
            "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                       "module": "m", "weight": 40, "inputs": ["SLT-01"], "outputs": ["out"],
                       "inputs_digest": "a" * 64}],
            "modules": [{"id": "m", "version": "1.0.0"}], "assets": [{"key": "a-1"}], "slots": ["SLT-01"],
            "output": {"form": "md", "path": "result.md"},
            "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 42},
            "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
            "digest": "3f" * 32}
    inv = {"schema": "nf-can-build-inventory/1", "source": "acceptance", "packs": [],
           "modules": [{"id": "m", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}],
           "assets": [{"key": "a-1"}], "gates": [{"id": "g-1"}],
           "recipes": [{"id": "rcp", "version": "1.0.0", "digest": "b" * 64}], "budget": 5}
    return plan, inv


def _order(core: Path, *, order_id: str = "po_len-0001", inputs=None) -> dict:
    patch = {
        "inputs": list(inputs or []),
        "recipe": {"id": "rcp", "version": "1.0.0", "digest": "b" * 64},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "g-1", "mode": "block"}],
    }
    return _core_ok(core, "order-new", {"legacy": True, "id": order_id, "title": "长度预检单", "at": AT, "patch": patch})["order"]


# ------------------------------------------------------------------ S1/S2 model + units + exact deltas


def test_s1_s2_budget_from_spec_units_and_exact_deltas(core, tmp_path) -> None:
    budget = _core_ok(core, "length-budget-build", {"spec": _spec()})
    _validate("nf-length-budget", budget)
    assert budget["schema"] == "nf-length-budget/1"
    body = {k: v for k, v in budget.items() if k not in ("id", "budget_digest")}
    assert budget["budget_digest"] == _sha(body)
    assert budget["id"] == "lb_" + budget["budget_digest"][:16]
    assert budget["units"] == {"primary": "chars", "chars": "unicode_scalar_lf",
                               "words": "whitespace_tokens", "tokens": "ascii_runs_cjk_v1"}
    assert len(budget["slots"]) == 4 and len(budget["sections"]) == 2 and len(budget["totals"]) == 1
    assert [(s["slot_id"], s["unit"], s["min"], s["max"]) for s in budget["slots"]] == [
        ("SLT-01", "chars", 5, 20), ("SLT-02", "chars", 3, 30), ("SLT-02", "words", 1, 5),
        ("SLT-02", "tokens", 2, 10)]
    assert [(s["section_id"], s["unit"], s.get("min"), s["max"]) for s in budget["sections"]] == [
        ("SEC-01", "chars", None, 30), ("SEC-02", "chars", 5, 40)]
    assert budget["totals"] == [{"min": 10, "max": 60, "unit": "chars"}]
    # 幂等：把规范化预算再当 budget 输入 → 同 digest/id
    again = _core_ok(core, "length-budget-build", {"budget": budget})
    assert again == budget

    # 成功内容：used/min/max/remaining/over_by/under_by/status/path
    rep = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OK})
    _validate("nf-length-check", rep)
    assert rep["state"] == "ok" and rep["applicable"] is True
    assert rep["summary"] == {"ok": 7, "over": 0, "under": 0, "unknown": 0, "total": 7,
                              "violations": 0, "applicable": True}
    assert rep["target"]["content_digest"] == _sha(CONTENTS_OK)
    assert rep["check_digest"] == _check_digest(rep)
    assert rep["id"] == "lc_" + rep["check_digest"][:16]
    assert rep["issues"] == []
    items = {(i["kind"], i["id"], i["unit"]): i for i in rep["items"]}
    a = items[("slot", "SLT-01", "chars")]
    assert (a["used"], a["min"], a["max"], a["remaining"], a["over_by"], a["under_by"], a["status"]) == (10, 5, 20, 10, 0, 0, "ok")
    assert a["slot_id"] == "SLT-01" and a["section_id"] == "SEC-01" and a["path"] == "slots[0]"
    b = items[("slot", "SLT-02", "chars")]
    assert (b["used"], b["path"]) == (8, "slots[1]")
    w = items[("slot", "SLT-02", "words")]
    assert (w["used"], w["min"], w["max"]) == (2, 1, 5) and w["path"] == "slots[2]"
    tk = items[("slot", "SLT-02", "tokens")]
    assert (tk["used"], tk["min"], tk["max"]) == (3, 2, 10) and tk["path"] == "slots[3]"
    assert items[("section", "SEC-01", "chars")]["used"] == 10
    assert items[("section", "SEC-02", "chars")]["used"] == 8
    assert items[("total", "total:chars", "chars")]["used"] == 18
    assert items[("total", "total:chars", "chars")]["path"] == "totals[0]"

    # 超限：精确差值 + 定位到 slot/path + fix；不改内容
    over_copy = copy.deepcopy(CONTENTS_OVER)
    rep2 = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OVER})
    assert CONTENTS_OVER == over_copy  # 调用方内容未被改
    _validate("nf-length-check", rep2)
    assert rep2["state"] == "violations"
    assert rep2["summary"] == {"ok": 5, "over": 2, "under": 0, "unknown": 0, "total": 7,
                               "violations": 2, "applicable": True}
    assert rep2["check_digest"] == _check_digest(rep2) and rep2["check_digest"] != rep["check_digest"]
    it2 = {(i["kind"], i["id"], i["unit"]): i for i in rep2["items"]}
    a2 = it2[("slot", "SLT-01", "chars")]
    assert (a2["used"], a2["max"], a2["remaining"], a2["over_by"], a2["under_by"], a2["status"]) == (25, 20, -5, 5, 0, "over")
    assert a2["path"] == "slots[0]" and "删 5 字" in a2["fix"]
    w2 = it2[("slot", "SLT-02", "words")]
    assert (w2["used"], w2["over_by"], w2["status"], w2["path"]) == (6, 1, "over", "slots[2]")
    assert "删 1 词" in w2["fix"]
    codes = [(i["code"], i["slot_id"], i["section_id"], i["path"], i["unit"], i["used"], i["max"], i["over_by"]) for i in rep2["issues"]]
    assert codes == [
        ("NF-LEN-002", "SLT-01", "SEC-01", "slots[0]", "chars", 25, 20, 5),
        ("NF-LEN-002", "SLT-02", "SEC-02", "slots[2]", "words", 6, 5, 1)]
    assert "超 5 字" in rep2["issues"][0]["message"] and "超 1 词" in rep2["issues"][1]["message"]
    assert all(i["fix"] and i["path"] for i in rep2["issues"])

    # Unicode/空白/换行口径：CRLF==LF，CJK 每字、组合字符、emoji
    u_budget = _budget_raw(slots=[
        {"slot_id": "U", "max": 100, "unit": "chars"},
        {"slot_id": "U", "max": 100, "unit": "words"},
        {"slot_id": "U", "max": 100, "unit": "tokens"}])
    text = "héllo\r\n世界 e\u0301 😀"
    u = _core_ok(core, "length-check", {"budget": u_budget, "contents": {"U": text}})
    vals = {i["unit"]: i["used"] for i in u["items"] if i["kind"] == "slot"}
    assert vals == {"chars": 13, "words": 4, "tokens": 8}, vals  # CRLF 计 1 个换行；不 trim
    lf = _core_ok(core, "length-check", {"budget": u_budget, "contents": {"U": text.replace("\r\n", "\n")}})
    assert lf["items"][0]["used"] == vals["chars"]
    # 标点/空白：chars 计入，tokens 计标点不计空白，words 按 Unicode 空白
    p = _core_ok(core, "length-check", {"budget": u_budget, "contents": {"U": "a,  b!\n　c"}})
    pv = {i["unit"]: i["used"] for i in p["items"] if i["kind"] == "slot"}
    assert pv == {"chars": 9, "words": 3, "tokens": 5}, pv  # a , 空格 b ! 换行 全角空格 c
    # 同内容同预算 → 同 used/check_digest（多次/标签不漂移）
    rep_again = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OVER})
    assert rep_again["check_digest"] == rep2["check_digest"]
    tagged = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OVER,
                                            "target": {"kind": "order", "ref": "po_x"}})
    assert tagged["check_digest"] == rep2["check_digest"] and tagged["target"]["kind"] == "order"


def test_s2_boundaries_empty_unknown_under_and_whitespace(core) -> None:
    b = _budget_raw(slots=[
        {"slot_id": "SLT-A", "min": 3, "max": 3, "unit": "chars"},
        {"slot_id": "SLT-B", "max": 5, "unit": "chars"},
        {"slot_id": "SLT-C", "min": 2, "unit": "chars"}])
    r = _core_ok(core, "length-check", {"budget": b, "contents": {"SLT-A": "abc", "SLT-B": "", "SLT-C": "d"}})
    _validate("nf-length-check", r)
    it = {i["slot_id"]: i for i in r["items"]}
    # used==min==max 边界；空串是已提供内容 used=0（B max ok；C under_by=1）
    assert (it["SLT-A"]["used"], it["SLT-A"]["status"], it["SLT-A"]["over_by"], it["SLT-A"]["under_by"]) == (3, "ok", 0, 0)
    assert (it["SLT-B"]["used"], it["SLT-B"]["status"]) == (0, "ok")
    assert (it["SLT-C"]["used"], it["SLT-C"]["status"], it["SLT-C"]["under_by"]) == (1, "under", 1)
    assert r["summary"]["ok"] == 2 and r["summary"]["under"] == 1 and r["state"] == "violations"
    assert [i["code"] for i in r["issues"]] == ["NF-LEN-003"]
    assert r["issues"][0]["slot_id"] == "SLT-C" and r["issues"][0]["path"] == "slots[2]"
    assert "还差 1 字" in r["issues"][0]["message"] and "补 1 字" in r["issues"][0]["fix"]
    # 近空/缺内容：缺键 → unknown（不是 0 也不是 ok）
    r2 = _core_ok(core, "length-check", {"budget": b, "contents": {"SLT-A": "abc", "SLT-B": ""}})
    it2 = {i["slot_id"]: i for i in r2["items"]}
    c = it2["SLT-C"]
    assert c["used"] is None and c["status"] == "unknown" and c["remaining"] is None
    assert c["min"] == 2 and c["over_by"] == 0 and c["under_by"] == 0
    assert r2["state"] == "unknown" and r2["summary"]["unknown"] == 1
    assert [i["code"] for i in r2["issues"]] == ["NF-LEN-008"]
    assert r2["issues"][0]["slot_id"] == "SLT-C" and r2["issues"][0]["path"] == "slots[2]" and "unknown" in r2["issues"][0]["message"]
    # 空白-only 内容：chars 计空白；words=0 → under（不是缺内容）
    wb = _budget_raw(slots=[{"slot_id": "W", "min": 1, "unit": "words"}, {"slot_id": "W", "min": 1, "unit": "chars"}])
    rw = _core_ok(core, "length-check", {"budget": wb, "contents": {"W": "   \n\t"}})
    wi = {(i["slot_id"], i["unit"]): i for i in rw["items"]}
    assert wi[("W", "words")]["used"] == 0 and wi[("W", "words")]["status"] == "under"
    assert wi[("W", "chars")]["used"] == 5 and wi[("W", "chars")]["status"] == "ok"
    # min=0 声明：空串合法 ok
    r0 = _core_ok(core, "length-check", {"budget": _budget_raw(slots=[{"slot_id": "E", "min": 0, "max": 3}]), "contents": {"E": ""}})
    assert r0["state"] == "ok" and r0["items"][0]["used"] == 0


def test_s2_sections_totals_sum_and_empty_budget_na(core) -> None:
    b = _budget_raw(
        slots=[{"slot_id": "s1", "section_id": "A", "max": 100},
               {"slot_id": "s2", "section_id": "A", "max": 100},
               {"slot_id": "s3", "section_id": "B", "max": 100}],
        sections=[{"section_id": "A", "min": 5, "max": 8}, {"section_id": "B", "min": 1, "max": 2}],
        totals=[{"min": 10, "max": 12, "unit": "chars"}])
    r = _core_ok(core, "length-check", {"budget": b, "contents": {"s1": "aaaa", "s2": "bbb", "s3": "cc"}})
    u = {(i["kind"], i["id"]): i for i in r["items"]}
    assert (u[("section", "A")]["used"], u[("section", "A")]["min"], u[("section", "A")]["max"], u[("section", "A")]["path"]) == (7, 5, 8, "sections[0]")
    assert u[("section", "B")]["used"] == 2
    # total = 唯一 slot 合计 4+3+2 = 9（不是再加 section 合计）→ under 1
    assert u[("total", "total:chars")]["used"] == 9
    assert u[("total", "total:chars")]["under_by"] == 1 and u[("total", "total:chars")]["status"] == "under"
    assert r["state"] == "violations" and [i["code"] for i in r["issues"]] == ["NF-LEN-007"]
    assert r["issues"][0]["kind"] == "total" and r["issues"][0]["path"] == "totals[0]"
    # 超 section/total 分别报告：5+4=9 > section A max 8；B 3 > max 2；total 12 == max ok
    r2 = _core_ok(core, "length-check", {"budget": b, "contents": {"s1": "aaaaa", "s2": "bbbb", "s3": "ccc"}})
    u2 = {(i["kind"], i["id"]): i for i in r2["items"]}
    assert (u2[("section", "A")]["used"], u2[("section", "A")]["over_by"], u2[("section", "A")]["status"]) == (9, 1, "over")
    assert (u2[("section", "B")]["used"], u2[("section", "B")]["over_by"], u2[("section", "B")]["status"]) == (3, 1, "over")
    assert u2[("total", "total:chars")]["used"] == 12 and u2[("total", "total:chars")]["status"] == "ok"
    assert [(i["code"], i["kind"], i["id"]) for i in r2["issues"]] == [("NF-LEN-004", "section", "A"), ("NF-LEN-004", "section", "B")]
    # 成员缺内容 → section/total unknown（不冒充 ok）
    r3 = _core_ok(core, "length-check", {"budget": b, "contents": {"s1": "aaaa"}})
    u3 = {(i["kind"], i["id"]): i for i in r3["items"]}
    assert u3[("section", "A")]["status"] == "unknown" and u3[("section", "A")]["used"] is None
    assert u3[("total", "total:chars")]["status"] == "unknown"
    assert r3["state"] == "unknown"
    # 只有 total 无 slot 预算：对全部 contents 求和
    rt = _core_ok(core, "length-check", {"budget": _budget_raw(total={"max": 5, "unit": "chars"}), "contents": {"x": "abc", "y": "de"}})
    assert rt["items"][0]["kind"] == "total" and rt["items"][0]["used"] == 5 and rt["state"] == "ok"
    rt2 = _core_ok(core, "length-check", {"budget": _budget_raw(total={"max": 4, "unit": "chars"}), "contents": {"x": "abc", "y": "de"}})
    assert rt2["items"][0]["over_by"] == 1 and rt2["state"] == "violations"
    # 空预算 → na；无预算 spec → 零约束 na；不冒充 ok
    for bsrc in (_budget_raw(),):
        nb = _core_ok(core, "length-budget-build", {"budget": bsrc})
        _validate("nf-length-budget", nb)
        assert nb["slots"] == [] and nb["sections"] == [] and nb["totals"] == []
    rn = _core_ok(core, "length-check", {"budget": bsrc, "contents": {"x": "ignored"}})
    _validate("nf-length-check", rn)
    assert rn["state"] == "na" and rn["applicable"] is False and rn["items"] == [] and rn["issues"] == []
    assert rn["summary"] == {"ok": 0, "over": 0, "under": 0, "unknown": 0, "total": 0,
                             "violations": 0, "applicable": False}
    nb2 = _core_ok(core, "length-budget-build", {"spec": _no_budget_spec()})
    assert nb2["slots"] == [] and nb2["sections"] == [] and nb2["totals"] == []
    rn2 = _core_ok(core, "length-check", {"spec": _no_budget_spec(), "contents": {"SLT-01": "x"}})
    assert rn2["state"] == "na" and rn2["applicable"] is False


def test_s1_s2_error_matrix_bad_unit_min_gt_max_and_request_errors(core) -> None:
    bads = [
        (_budget_raw(slots=[{"slot_id": "A", "min": 10, "max": 5}]), "$.budget.slots[0]"),
        (_budget_raw(slots=[{"slot_id": "A", "max": 5, "unit": "kb"}]), "$.budget.slots[0].unit"),
        (_budget_raw(slots=[{"slot_id": "A", "max": 5}, {"slot_id": "A", "max": 6}]), "$.budget.slots[1]"),
        (_budget_raw(slots=[{"slot_id": "A"}]), "$.budget.slots[0]"),
        (_budget_raw(slots=[{"slot_id": "A", "max": 5, "bogus": 1}]), "$.budget.slots[0].bogus"),
        (_budget_raw(totals=[{"min": 9, "max": 2}]), "$.budget.totals[0]"),
        (_budget_raw(totals=[{"max": 2}, {"min": 1, "unit": "chars"}]), "$.budget.totals[1]"),
    ]
    for raw, _path in bads:
        env = _core_err(core, "length-budget-build", {"budget": raw}, "NF-LEN-001")
        assert env["exit"] == 2
    # spec 里 min_chars > max_chars：schema 放行（各自合法整数），core 语义拒
    s = _spec()
    s["slots"][0]["budget"] = {"min_chars": 10, "max_chars": 5}
    _core_err(core, "length-budget-build", {"spec": s}, "NF-LEN-001")
    # spec schema 非法 → NF-LEN-001
    s2 = _spec(); s2["slots"][0]["budget"] = {"max_chars": "abc"}
    _core_err(core, "length-budget-build", {"spec": s2}, "NF-LEN-001")
    # 请求错误
    _core_err(core, "length-budget-build", {}, "NF-LEN-013")
    _core_err(core, "length-check", {"spec": _spec(), "contents": {"SLT-01": 123}}, "NF-LEN-013")
    _core_err(core, "length-check", {"spec": _spec(), "contents": "not-an-object"}, "NF-LEN-013")
    _core_err(core, "length-check", {"spec": _spec(), "target": {"kind": "bogus"}}, "NF-LEN-013")
    # 未知单位不会出现在输出（所有 items unit ∈ 固定三值）
    ok = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OK})
    assert {i["unit"] for i in ok["items"]} <= {"chars", "words", "tokens"}


# ------------------------------------------------------------------ stale / verify


def test_s2_s3_stale_verify_budget_content_change_and_tamper(core) -> None:
    rep = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OK})
    v = _core_ok(core, "length-verify", {"report": rep, "spec": _spec(), "contents": CONTENTS_OK})
    _validate("nf-length-verify", v)
    assert v["state"] == "fresh" and v["reasons"] == [] and v["issues"] == []
    assert v["recorded"]["check_digest"] == rep["check_digest"] == v["current"]["check_digest"]
    assert v["id"] == "lv_" + v["verify_digest"][:16]
    vbody = {k: x for k, x in v.items() if k not in ("id", "verify_digest")}
    assert v["verify_digest"] == _sha(vbody)
    # 内容变 → stale；旧报告对象/文件不被改写
    before = copy.deepcopy(rep)
    changed = copy.deepcopy(CONTENTS_OK); changed["SLT-01"] = changed["SLT-01"] + "加"
    v2 = _core_ok(core, "length-verify", {"report": rep, "spec": _spec(), "contents": changed})
    _validate("nf-length-verify", v2)
    assert v2["state"] == "stale"
    assert "content_digest_changed" in v2["reasons"] and "check_digest_changed" in v2["reasons"]
    assert "budget_digest_changed" not in v2["reasons"]
    assert v2["recorded"]["check_digest"] == rep["check_digest"] and v2["current"]["check_digest"] != rep["check_digest"]
    assert [i["code"] for i in v2["issues"]] == ["NF-LEN-010"]
    assert rep == before
    # 预算变 → stale（budget_digest_changed），旧检查不能冒充通过
    s2 = _spec(); s2["slots"][0]["budget"]["max_chars"] = 21
    v3 = _core_ok(core, "length-verify", {"report": rep, "spec": s2, "contents": CONTENTS_OK})
    _validate("nf-length-verify", v3)
    assert v3["state"] == "stale" and "budget_digest_changed" in v3["reasons"]
    assert v3["recorded"]["budget_digest"] != v3["current"]["budget_digest"]
    assert [i["code"] for i in v3["issues"]] == ["NF-LEN-010"]
    # 修后重跑：新检查 fresh、digest 变；旧报告仍 stale
    rep_new = _core_ok(core, "length-check", {"spec": s2, "contents": CONTENTS_OK})
    assert rep_new["budget_digest"] != rep["budget_digest"] and rep_new["check_digest"] != rep["check_digest"]
    v4 = _core_ok(core, "length-verify", {"report": rep_new, "spec": s2, "contents": CONTENTS_OK})
    assert v4["state"] == "fresh"
    v_old_again = _core_ok(core, "length-verify", {"report": rep, "spec": s2, "contents": CONTENTS_OK})
    assert v_old_again["state"] == "stale"
    # 被改报告：used 改 → invalid / NF-LEN-009；check_digest 改 → invalid
    bad = copy.deepcopy(rep); bad["items"][0]["used"] = 999
    vb = _core_ok(core, "length-verify", {"report": bad, "spec": _spec(), "contents": CONTENTS_OK})
    _validate("nf-length-verify", vb)
    assert vb["state"] == "invalid" and "check_digest_mismatch" in vb["reasons"]
    assert [i["code"] for i in vb["issues"]] == ["NF-LEN-009"]
    bad2 = copy.deepcopy(rep); bad2["check_digest"] = "0" * 64
    vb2 = _core_ok(core, "length-verify", {"report": bad2, "spec": _spec(), "contents": CONTENTS_OK})
    assert vb2["state"] == "invalid"
    bad3 = copy.deepcopy(rep); bad3.pop("summary")
    vb3 = _core_ok(core, "length-verify", {"report": bad3, "spec": _spec(), "contents": CONTENTS_OK})
    assert vb3["state"] == "invalid" and "report_schema_invalid" in vb3["reasons"]
    # receipt/verify digest covers verify content (id tamper)
    vbad = copy.deepcopy(v); vbad["current"]["state"] = "ok" if v["current"]["state"] != "ok" else "violations"
    # verify_digest 不以 verify_digest 重算；外部复算能看出被改
    vbody2 = {k: x for k, x in vbad.items() if k not in ("id", "verify_digest")}
    assert _sha(vbody2) != vbad["verify_digest"]


# ------------------------------------------------------------------ S3 can-build


def test_s3_can_build_length_blockers_na_fix_and_stale(core) -> None:
    plan, inv = _plan_and_inv()
    order = _order(core)
    base = {"order": order, "plan": plan, "inventory": inv}
    cb0 = _core_ok(core, "order-can-build", base)
    _validate("nf-can-build", cb0)
    assert cb0["verdict"] == "can_build" and "length" not in cb0
    # 超限 → cannot_build，定位 slot/path/差值；无 witness；unsat_core 指 length
    over_chk = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OVER})
    env = _core_ok(core, "order-can-build", dict(base, length=over_chk))
    _validate("nf-can-build", env)
    assert env["verdict"] == "cannot_build" and env["witness"] is None
    assert env["can_build_digest"] != cb0["can_build_digest"]
    ls = env["length"]
    assert ls["counted"] is True and ls["applicable"] is True and ls["state"] == "violations"
    assert ls["freshness"] == "fresh" and ls["blocking"] is True and ls["can_deliver"] is False
    assert ls["check_digest"] == over_chk["check_digest"] and ls["summary"]["over"] == 2
    lb = [b for b in env["blockers"] if b["kind"] == "length"]
    assert len(lb) == 2 and [b["reason_code"] for b in lb] == ["length_over", "length_over"]
    assert [b["path"] for b in lb] == ["$.length.issues[0]", "$.length.issues[1]"]
    assert "SLT-01" in lb[0]["message"] and "超 5 字" in lb[0]["message"]
    assert "SLT-02" in lb[1]["message"] and "超 1 词" in lb[1]["message"]
    assert all(b["fix_options"] and b["fix_options"][0]["why"] for b in lb)
    reqs = {r["id"]: r for r in env["requirements"] if r["kind"] == "length"}
    assert reqs["req:length:slot:SLT-01:chars"]["status"] == "unmet"
    assert reqs["req:length:slot:SLT-02:words"]["status"] == "unmet"
    assert env["unsat_core"] == ["req:length:slot:SLT-01:chars"]
    assert env["summary"]["requirements_total"] == len(env["requirements"])
    assert env["summary"]["blockers"] == len(env["blockers"])
    # 修内容 → ok check → can_build（len summary ok、无 length blocker）
    ok_chk = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OK})
    cb_fixed = _core_ok(core, "order-can-build", dict(base, length=ok_chk))
    _validate("nf-can-build", cb_fixed)
    assert cb_fixed["verdict"] == "can_build" and cb_fixed["witness"] is not None
    assert cb_fixed["length"]["state"] == "ok" and cb_fixed["length"]["blocking"] is False
    assert cb_fixed["length"]["can_deliver"] is True and cb_fixed["length"]["applicable"] is True
    assert not [b for b in cb_fixed["blockers"] if b["kind"] == "length"]
    assert not [r for r in cb_fixed["requirements"] if r["kind"] == "length"]
    # unknown（缺内容）→ blocking，rep 不能当 ok
    unk = _core_ok(core, "length-check", {"spec": _spec(), "contents": {"SLT-01": "一二三四五六七八九十"}})
    assert unk["state"] == "unknown" and unk["summary"]["unknown"] == 5
    cb_unk = _core_ok(core, "order-can-build", dict(base, length=unk))
    _validate("nf-can-build", cb_unk)
    assert cb_unk["verdict"] == "cannot_build"
    assert cb_unk["length"]["state"] == "unknown" and cb_unk["length"]["blocking"] is True
    ub = [b for b in cb_unk["blockers"] if b["kind"] == "length"]
    assert ub and all(b["reason_code"] == "length_unknown" for b in ub)
    assert any(r["kind"] == "length" and r["status"] == "unknown" for r in cb_unk["requirements"])
    # na（无预算）→ 不误拦，不冒充通过
    na_chk = _core_ok(core, "length-check", {"spec": _no_budget_spec(), "contents": CONTENTS_OK})
    assert na_chk["state"] == "na" and na_chk["applicable"] is False
    cb_na = _core_ok(core, "order-can-build", dict(base, length=na_chk))
    _validate("nf-can-build", cb_na)
    assert cb_na["verdict"] == "can_build"
    assert cb_na["length"]["state"] == "na" and cb_na["length"]["applicable"] is False
    assert cb_na["length"]["blocking"] is False and cb_na["length"]["can_deliver"] is True
    assert not [b for b in cb_na["blockers"] if b["kind"] == "length"]
    assert not [r for r in cb_na["requirements"] if r["kind"] == "length"]
    # 旧检查过期：verify wrapper stale → blocker length_stale，verdict cannot_build
    v_stale = _core_ok(core, "length-verify", {"report": ok_chk, "spec": _spec(), "contents": CONTENTS_OVER})
    _validate("nf-length-verify", v_stale)
    assert v_stale["state"] == "stale" and v_stale["report"]["state"] == "violations" and v_stale["recorded"]["state"] == "ok"
    cb_stale = _core_ok(core, "order-can-build", dict(base, length=v_stale))
    _validate("nf-can-build", cb_stale)
    assert cb_stale["verdict"] == "cannot_build" and cb_stale["witness"] is None
    assert cb_stale["length"]["freshness"] == "stale" and cb_stale["length"]["blocking"] is True
    sb = [b for b in cb_stale["blockers"] if b["kind"] == "length"]
    assert len(sb) == 1 and sb[0]["reason_code"] == "length_stale" and sb[0]["path"] == "$.length"
    assert "req:length:stale" in cb_stale["unsat_core"]
    assert any(r["id"] == "req:length:stale" and r["status"] == "unmet" for r in cb_stale["requirements"])
    # fresh verify wrapper（ok）→ can_build
    v_fresh = _core_ok(core, "length-verify", {"report": ok_chk, "spec": _spec(), "contents": CONTENTS_OK})
    assert v_fresh["state"] == "fresh"
    cb_vf = _core_ok(core, "order-can-build", dict(base, length=v_fresh))
    assert cb_vf["verdict"] == "can_build" and cb_vf["length"]["freshness"] == "fresh"
    # 与 V6-24 stale 并列不互斥：stale 报告 + length over 同时计入
    stale_fx = json.loads((REPO / "app" / "fixtures" / "data-stale" / "report_stale.json").read_text(encoding="utf-8"))
    cb_both = _core_ok(core, "order-can-build", dict(base, stale=stale_fx, length=over_chk))
    _validate("nf-can-build", cb_both)
    assert cb_both["verdict"] == "cannot_build"
    kinds = {b["kind"] for b in cb_both["blockers"]}
    assert "stale" in kinds and "length" in kinds
    assert cb_both["stale"]["blocking"] is True and cb_both["length"]["blocking"] is True
    # 被改/非法 length 报告 → NF-LEN-009 exit 3，不得当凭据
    bad = copy.deepcopy(ok_chk); bad["items"][0]["used"] = 999
    env_bad = _core_err(core, "order-can-build", dict(base, length=bad), "NF-LEN-009")
    assert env_bad["exit"] == 3
    _core_err(core, "order-can-build", dict(base, length={"schema": "nf-length-check/1"}), "NF-LEN-009")
    _core_err(core, "order-can-build", dict(base, length={"schema": "nf-length-verify/1"}), "NF-LEN-009")


# ------------------------------------------------------------------ S3 template config + write ops


def test_s3_template_budget_config_edit_effect_consent_and_content_untouched(core, tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    pack = _make_template_pack(root)
    d = pack["dir"]
    content_path = tmp_path / "slot01.txt"
    content_path.write_bytes(("x" * 50).encode("utf-8"))
    # 用模板目录读取预算并检查（50 字 > 初始 max_chars 100? 不，100 足够；故先断言 ok）
    show = _cli_ok("length", "budget", "show", "--template", str(d))
    _validate("nf-length-budget", show)
    assert [(s["slot_id"], s.get("min"), s["max"], s["unit"]) for s in show["slots"]] == [("SLT-01", None, 100, "chars")]
    r_ok = _cli_ok("length", "check", "--template", str(d), "--text", f"SLT-01={content_path}")
    _validate("nf-length-check", r_ok)
    assert r_ok["state"] == "ok" and r_ok["items"][0]["used"] == 50 and r_ok["items"][0]["max"] == 100
    old_digest = r_ok["budget_digest"]
    # 未确认：写拒绝 NF-LEN-011 exit 2，spec/template 字节不变
    before = _tree(root)
    env = _cli_err("length", "--root", str(root), "budget", "set", "--spec-path", "templates/demo/spec.json",
                   "--slot", "SLT-01", "--min", "20", "--max", "40", "--unit", "chars", code="NF-LEN-011")
    assert env["exit"] == 2 and _tree(root) == before
    # 确认写模板预算：只改 slot.budget；同步 template 哈希；template.md 与槽位例子不动
    tpl_before = json.loads((d / "template.json").read_text(encoding="utf-8"))
    md_before = (d / "template.md").read_bytes()
    op = _cli_ok("length", "--root", str(root), "budget", "set", "--spec-path", "templates/demo/spec.json",
                 "--slot", "SLT-01", "--min", "20", "--max", "40", "--unit", "chars", "--confirm",
                 "--at", AT, "--by", "tester")
    _validate("nf-length-operation", op)
    assert op["action"] == "spec-budget-set" and op["ok"] is True and op["changed_slots"] == ["SLT-01"]
    assert op["path"] == "templates/demo/spec.json" and op["template_path"] == "templates/demo/template.json"
    assert op["already"] is False and op["before_digest"] != op["after_digest"]
    assert op["budget_id"] == "lb_" + op["budget_digest"][:16] and op["budget_digest"] != show["budget_digest"]
    spec_after_bytes = (d / "spec.json").read_bytes()
    spec_after = json.loads(spec_after_bytes.decode("utf-8"))
    assert op["after_digest"] == hashlib.sha256(spec_after_bytes).hexdigest()
    assert spec_after["slots"][0]["budget"] == {"max_chars": 40, "min_chars": 20}
    # 正文相关字段不变（例子/名称/约束/模板占位文本）
    for k in ("id", "name", "section", "kind", "required", "constraints", "examples", "acceptance"):
        assert spec_after["slots"][0][k] == pack["spec"]["slots"][0][k], k
    assert spec_after["sections"] == pack["spec"]["sections"] and spec_after["acceptance"] == pack["spec"]["acceptance"]
    assert (d / "template.md").read_bytes() == md_before
    tpl_after = json.loads((d / "template.json").read_text(encoding="utf-8"))
    assert tpl_after["spec"]["sha256"] == hashlib.sha256(spec_after_bytes).hexdigest()
    files_after = {"spec.json": spec_after_bytes, "template.md": md_before,
                   "protocol.json": (d / "protocol.json").read_bytes(),
                   "pipeline.json": (d / "pipeline.json").read_bytes()}
    tree, count, _ = _canonical_template_tree(files_after)
    assert tpl_after["hashes"] == {"tree": tree, "count": count}
    assert tpl_after["manifest"] == tpl_before["manifest"]
    # 新预算生效：50 字 → 超 10 字；25 字 → ok；budget_digest 变了
    r_over = _cli_ok("length", "check", "--template", str(d), "--text", f"SLT-01={content_path}")
    _validate("nf-length-check", r_over)
    assert r_over["budget_digest"] != old_digest
    assert r_over["state"] == "violations" and r_over["items"][0]["over_by"] == 10
    assert r_over["items"][0]["used"] == 50 and r_over["items"][0]["min"] == 20 and r_over["items"][0]["max"] == 40
    assert r_over["issues"][0]["code"] == "NF-LEN-002" and "删 10 字" in r_over["issues"][0]["fix"]
    p25 = tmp_path / "slot25.txt"; p25.write_bytes(("y" * 25).encode("utf-8"))
    r25 = _cli_ok("length", "check", "--template", str(d), "--text", f"SLT-01={p25}")
    assert r25["state"] == "ok"
    # 只改 min（保留 max）：min=50 > max=40 → NF-LEN-012 零写入；min=30 → 30-40
    snap = _tree(root)
    _cli_err("length", "--root", str(root), "budget", "set", "--spec-path", "templates/demo/spec.json",
             "--slot", "SLT-01", "--min", "50", "--confirm", code="NF-LEN-012")
    assert _tree(root) == snap
    op2 = _cli_ok("length", "--root", str(root), "budget", "set", "--spec-path", "templates/demo/spec.json",
                  "--slot", "SLT-01", "--min", "30", "--confirm", "--at", AT, "--by", "tester")
    assert json.loads((d / "spec.json").read_text(encoding="utf-8"))["slots"][0]["budget"] == {"max_chars": 40, "min_chars": 30}
    # 验证旧检查过期：用它 + 新预算+内容 verify → stale budget_digest_changed
    old_check_path = tmp_path / "old_check.json"
    res = run_cli("length", "check", "--template", str(d), "--text", f"SLT-01={p25}", "--json")
    old_check_path.write_text(res.stdout, encoding="utf-8", newline="\n")
    old_result = json.loads(res.stdout)["result"]
    op3 = _cli_ok("length", "--root", str(root), "budget", "set", "--spec-path", "templates/demo/spec.json",
                  "--slot", "SLT-01", "--max", "60", "--confirm", "--at", AT, "--by", "tester")
    v = _cli_ok("length", "verify", str(old_check_path), "--template", str(d), "--text", f"SLT-01={p25}")
    _validate("nf-length-verify", v)
    assert v["state"] == "stale" and "budget_digest_changed" in v["reasons"]
    # clear 该单位预算 → check na
    op4 = _cli_ok("length", "--root", str(root), "budget", "set", "--spec-path", "templates/demo/spec.json",
                  "--slot", "SLT-01", "--unit", "chars", "--clear", "--confirm", "--at", AT, "--by", "tester")
    assert "budget" not in json.loads((d / "spec.json").read_text(encoding="utf-8"))["slots"][0]
    r_na = _cli_ok("length", "check", "--template", str(d), "--text", f"SLT-01={content_path}")
    assert r_na["state"] == "na" and r_na["applicable"] is False
    # 路径越界 / 绝对路径 / 未知槽位 / 非 spec → NF-LEN-012
    _cli_err("length", "--root", str(root), "budget", "set", "--spec-path", "../escape.json",
             "--slot", "SLT-01", "--max", "5", "--confirm", code="NF-LEN-012")
    _cli_err("length", "--root", str(root), "budget", "set", "--spec-path", str(d / "spec.json"),
             "--slot", "SLT-01", "--max", "5", "--confirm", code="NF-LEN-012")
    _cli_err("length", "--root", str(root), "budget", "set", "--spec-path", "templates/demo/spec.json",
             "--slot", "SLT-99", "--max", "5", "--confirm", code="NF-LEN-012")
    # 保存预算 presets：缺 confirm 零写入；确认写文件；重复幂等 already
    budget_path = _write_json(tmp_path / "budget.json", _core_ok(core, "length-budget-build", {"spec": _spec()}))
    snap2 = _tree(root)
    _cli_err("length", "--root", str(root), "budget", "save", "--budget", str(budget_path), code="NF-LEN-011")
    assert _tree(root) == snap2
    saved = _cli_ok("length", "--root", str(root), "budget", "save", "--budget", str(budget_path),
                    "--confirm", "--at", AT, "--by", "tester")
    _validate("nf-length-operation", saved)
    assert saved["action"] == "budget-save" and saved["already"] is False
    assert saved["path"] == f"length/budgets/{saved['budget_id']}.json"
    disk = json.loads((root / saved["path"]).read_text(encoding="utf-8"))
    assert disk["budget_digest"] == saved["budget_digest"] == disk["budget_digest"]
    assert disk["id"] == saved["budget_id"]
    saved2 = _cli_ok("length", "--root", str(root), "budget", "save", "--budget", str(budget_path),
                     "--confirm", "--at", AT, "--by", "tester")
    assert saved2["already"] is True and saved2["after_digest"] == saved["after_digest"]


# ------------------------------------------------------------------ S4 CLI == core, order can-build, readonly, MCP/registry


def test_s4_cli_equals_core_readonly_and_order_can_build_cli(core, tmp_path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    # 只读命令前后树逐字节不变
    snap = _tree(root)
    spec_path = _write_json(tmp_path / "spec.json", _spec())
    contents_path = _write_json(tmp_path / "contents.json", CONTENTS_OK)
    over_path = _write_json(tmp_path / "over.json", CONTENTS_OVER)
    budget_core = _core_ok(core, "length-budget-build", {"spec": _spec()})
    cli_budget = _cli_ok("length", "budget", "show", "--spec", str(spec_path))
    assert cli_budget == budget_core
    val = _cli_ok("length", "budget", "validate", "--spec", str(spec_path))
    assert val["valid"] is True and val["budget_digest"] == budget_core["budget_digest"]
    bad_budget = _budget_raw(slots=[{"slot_id": "A", "min": 10, "max": 5}])
    bad_path = _write_json(tmp_path / "bad_budget.json", bad_budget)
    val_bad = _cli_ok("length", "budget", "validate", "--budget", str(bad_path))
    assert val_bad["valid"] is False and val_bad["issues"][0]["code"] == "NF-LEN-001"
    check_core = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OK})
    check_cli = _cli_ok("length", "check", "--spec", str(spec_path), "--contents", str(contents_path))
    assert check_cli == check_core
    over_core = _core_ok(core, "length-check", {"spec": _spec(), "contents": CONTENTS_OVER})
    over_cli = _cli_ok("length", "check", "--spec", str(spec_path), "--contents", str(over_path))
    assert over_cli == over_core and over_cli["state"] == "violations"
    # --text 与 --contents 合并，结果同内容 map
    for sid, text in CONTENTS_OK.items():
        (tmp_path / f"{sid}.txt").write_bytes(text.encode("utf-8"))
    check_text = _cli_ok("length", "check", "--spec", str(spec_path),
                         "--text", f"SLT-01={tmp_path / 'SLT-01.txt'}",
                         "--text", f"SLT-02={tmp_path / 'SLT-02.txt'}")
    assert check_text == check_core
    # verify：CLI == core（包括读 CLI --json 信封文件）
    rep_path = tmp_path / "report.json"
    res = run_cli("length", "check", "--spec", str(spec_path), "--contents", str(contents_path), "--json")
    rep_path.write_text(res.stdout, encoding="utf-8", newline="\n")
    assert json.loads(res.stdout)["result"] == check_core
    v_core = _core_ok(core, "length-verify", {"report": check_core, "spec": _spec(), "contents": CONTENTS_OK})
    v_cli = _cli_ok("length", "verify", str(rep_path), "--spec", str(spec_path), "--contents", str(contents_path))
    assert v_cli == v_core and v_cli["state"] == "fresh"
    assert _tree(root) == snap  # 所有只读操作未写数据根
    # 读 op 不要求 consent/capability（registry 已测）；写 op 缺 confirm 零写入（已测 budget save/set）；越权写不落盘
    assert not (root / "length").exists()

    # 生产单 + order can-build --length CLI 端到端
    plan, inv = _plan_and_inv()
    plan_path = _write_json(tmp_path / "plan.json", plan)
    inv_path = _write_json(tmp_path / "inv.json", inv)
    patch_path = _write_json(tmp_path / "patch.json", {
        "inputs": [], "recipe": {"id": "rcp", "version": "1.0.0", "digest": "b" * 64},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "g-1", "mode": "block"}]})
    _cli_ok("order", "new", "--legacy", "--root", str(root), "--id", "po_len-0001", "--title", "长度预检单",
            "--from", str(patch_path), "--at", AT)
    cb_nolen = _cli_ok("order", "can-build", "po_len-0001", "--root", str(root), "--plan", str(plan_path),
                       "--inventory", str(inv_path))
    assert cb_nolen["verdict"] == "can_build" and "length" not in cb_nolen
    # CLI --length 用 over contents → cannot_build，与 core 直接结果同 digest
    cb_cli_over = _cli_ok("order", "can-build", "po_len-0001", "--root", str(root), "--plan", str(plan_path),
                          "--inventory", str(inv_path), "--length", "--length-spec", str(spec_path),
                          "--contents", str(over_path))
    _validate("nf-can-build", cb_cli_over)
    # 直接用同一 order 对象调 core：与 CLI 同 verdict/digest/length
    order_doc = _cli_ok("order", "show", "po_len-0001", "--root", str(root))["order"]
    cb_core_over = _core_ok(core, "order-can-build", {"order": order_doc, "plan": plan, "inventory": inv, "length": over_core})
    assert cb_cli_over == cb_core_over
    assert cb_cli_over["verdict"] == "cannot_build" and cb_cli_over["length"]["check_digest"] == over_core["check_digest"]
    lb = [b for b in cb_cli_over["blockers"] if b["kind"] == "length"]
    assert len(lb) == 2 and lb[0]["reason_code"] == "length_over" and "SLT-01" in lb[0]["message"]
    # 修好内容 → can_build
    cb_cli_ok = _cli_ok("order", "can-build", "po_len-0001", "--root", str(root), "--plan", str(plan_path),
                        "--inventory", str(inv_path), "--length", "--length-spec", str(spec_path),
                        "--contents", str(contents_path))
    assert cb_cli_ok["verdict"] == "can_build" and cb_cli_ok["length"]["state"] == "ok" and cb_cli_ok["witness"]
    # 旧 ok 报告 + 当前 over → --length-check stale → cannot_build (length_stale)
    old_ok_path = tmp_path / "old_ok.json"
    res = run_cli("length", "check", "--spec", str(spec_path), "--contents", str(contents_path), "--json")
    old_ok_path.write_text(res.stdout, encoding="utf-8", newline="\n")
    cb_stale = _cli_ok("order", "can-build", "po_len-0001", "--root", str(root), "--plan", str(plan_path),
                       "--inventory", str(inv_path), "--length-check", str(old_ok_path),
                       "--length-spec", str(spec_path), "--contents", str(over_path))
    _validate("nf-can-build", cb_stale)
    assert cb_stale["verdict"] == "cannot_build" and cb_stale["length"]["freshness"] == "stale"
    sb = [b for b in cb_stale["blockers"] if b["kind"] == "length"]
    assert len(sb) == 1 and sb[0]["reason_code"] == "length_stale"
    # --length-check 缺当前预算/内容 → NF-LEN-013；--length 缺预算 → NF-LEN-013
    _cli_err("order", "can-build", "po_len-0001", "--root", str(root), "--plan", str(plan_path),
             "--inventory", str(inv_path), "--length", code="NF-LEN-013")
    _cli_err("order", "can-build", "po_len-0001", "--root", str(root), "--plan", str(plan_path),
             "--inventory", str(inv_path), "--length-check", str(old_ok_path), code="NF-LEN-013")
    # 无预算 spec 的 --length na → 不拦
    nob_path = _write_json(tmp_path / "nobudget.json", _no_budget_spec())
    cb_na = _cli_ok("order", "can-build", "po_len-0001", "--root", str(root), "--plan", str(plan_path),
                    "--inventory", str(inv_path), "--length", "--length-spec", str(nob_path),
                    "--contents", str(over_path))
    assert cb_na["verdict"] == "can_build" and cb_na["length"]["state"] == "na" and cb_na["length"]["applicable"] is False


# ------------------------------------------------------------------ S5 performance


def test_s5_performance_1000_and_10000_slots(core) -> None:
    def req_for(n: int) -> bytes:
        budget = {"slots": [{"slot_id": f"S{i:05d}", "max": 20, "unit": "chars"} for i in range(n)]}
        contents = {f"S{i:05d}": "abcde" for i in range(n)}
        return json.dumps({"budget": budget, "contents": contents}, ensure_ascii=False,
                          sort_keys=True, separators=(",", ":")).encode("utf-8")

    def _slots_1000_round() -> list[float]:
        payload = req_for(1000)
        for _ in range(2):  # 预热：OS 文件缓存/首启不参与 p95
            p = subprocess.run([str(core), "length-check", "--in", "-"], input=payload,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            assert p.returncode == 0
        times = []
        for _ in range(30):
            t0 = time.perf_counter()
            p = subprocess.run([str(core), "length-check", "--in", "-"], input=payload,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
            times.append((time.perf_counter() - t0) * 1000)
            env = json.loads(p.stdout.decode("utf-8"))
            assert env["ok"] is True and env["exit"] == 0 and len(env["result"]["items"]) == 1000
            assert env["result"]["summary"]["ok"] == 1000
        return times

    # 1000 个槽位：CLI 进程 + 输出往返的 p95 ≤ 50 ms（内部 check 仅数毫秒）；绝对预算原值不变，噪声归因走 perf_gate。
    perf_results = perf_gate.measure(_slots_1000_round, [
        {"id": "v6_25.length_check_1000_slots.p95", "budget_ms": 50.0, "metric": "p95"},
    ], unit="ms")

    # 100 篇文档规模 = 单报告 10000 槽位：check 计算本身（预算构建+内容计数+差值+digest）≤ 200 ms。
    # 用 core 的只读计时探针 NF_LEN_TIMING（仅 stderr 输出，不进结果/digest）测内部 check_total；
    # 另记录墙钟（进程启动 + 2.3MB 输出 canonical 编码 + Python 解析）作参考。
    def _slots_10000_round() -> list[float]:
        payload = req_for(10000)
        envir = dict(os.environ)
        envir["NF_LEN_TIMING"] = "1"
        totals = []
        walls = []
        for _ in range(8):
            t0 = time.perf_counter()
            p = subprocess.run([str(core), "length-check", "--in", "-"], input=payload,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, env=envir)
            walls.append((time.perf_counter() - t0) * 1000)
            assert p.returncode == 0
            err = p.stderr.decode("utf-8", errors="replace")
            m = re.search(r"check_total=([0-9.]+)ms", err)
            assert m, err[:500]
            totals.append(float(m.group(1)))
            body = json.loads(p.stdout.decode("utf-8"))
            assert body["ok"] is True and len(body["result"]["items"]) == 10000
        print("V6-25 perf: 10000 slots totals_ms=%s walls_ms=%s" % ([round(x, 1) for x in totals], [round(x, 1) for x in walls]))
        return totals

    perf_results += perf_gate.measure(_slots_10000_round, [
        {"id": "v6_25.length_check_10000_slots.p95", "budget_ms": 200.0, "metric": "p95"},
    ], unit="ms")

    # 超长单槽位文本安全（不崩溃；used/over_by/remaining 为整数，无负数 used/NaN）
    huge = "a" * 200_000
    r = _core_ok(core, "length-check", {"budget": _budget_raw(slots=[{"slot_id": "H", "max": 100, "unit": "chars"}]), "contents": {"H": huge}})
    assert r["items"][0]["used"] == 200_000 and r["items"][0]["over_by"] == 199_900 and r["state"] == "violations"
    assert isinstance(r["items"][0]["remaining"], int) and r["items"][0]["remaining"] == -199_900
    perf_gate.enforce(perf_results)
