"""V6-42 样例回归集 S1-S5 e2e（真 core + CLI + schema/fixtures + 三面 + Studio 静态；MCP 见 desktop 测试）。

覆盖 14 道：suite schema/fixtures/registry/docs；suite 校验与摘要；真实执行（form-sample-verify 三形态 + 真实 md 导出）；
失败定位（digest 不符 + first_diff、断言失败 path expected actual、exit 不符、child error）；坏输入/缺件/逃逸/超时 fail 且 path 明确；
--changed 只重跑受影响/未选显式 skipped/无 covers 显式 unknown + fail-safe/无匹配 empty_selection；报告 save/verify/list/被改拒/stale；
交付门（无 suite/0 case/不可执行/版本不符/target_not_found/recipe/suite）；真实 rebuild-verify case；1000 例选择性能；
CLI/registry/consent/Studio 静态（WinUI 未跑如实）与断言边界/权限矩阵；回归既有语义。

运行：python -X utf8 -m pytest app/tests/test_v6_42_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
import time
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
from windows_ux_contract import ux_copy
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
REG_FIX = REPO / "app" / "fixtures" / "regression" / "suites"
REG_INPUTS = REG_FIX / "inputs"
FIX_SCHEMAS = [
    "nf-regression-suite", "nf-regression-report", "nf-regression-suite-validate",
    "nf-regression-suite-save", "nf-regression-suite-list", "nf-regression-report-save",
    "nf-regression-report-verify", "nf-regression-report-list", "nf-regression-deliverable",
]
AT = "2026-12-18T00:00:00+08:00"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / (name + ".schema.json")).read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], "%s 不合 schema: %s" % (name, [e.message for e in errs])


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


def _fixture(name: str = "rs_forms_golden") -> dict:
    return _load(REG_FIX / (name + ".json"))


def _rehash(suite: dict) -> dict:
    """重算每个 case 的 input_digest 与 suite_digest（仅测试改造后使 suite 自洽）。"""
    s = copy.deepcopy(suite)
    for c in s.get("cases", []):
        c["input_digest"] = _digest(c["input"])
    s.pop("suite_digest", None)
    s["suite_digest"] = _digest(s)
    return s


def _report_digest(rep: dict) -> str:
    body = {k: v for k, v in rep.items() if k not in ("report_digest", "id", "created_at", "metrics")}
    return _digest(body)


def _copy_inputs(root: Path) -> None:
    (root / "inputs").mkdir(parents=True, exist_ok=True)
    for p in REG_INPUTS.glob("*.json"):
        (root / "inputs" / p.name).write_bytes(p.read_bytes())


def _run(core: Path, suite: dict, root: Path, **kw) -> dict:
    # 夹具的 input.files 在 REG_FIX/inputs 下；默认 base_dir = 夹具 suites 目录（等价于 CLI 传 suite 文件时的缺省解析）
    if "base_dir" not in kw:
        kw["base_dir"] = str(REG_FIX)
    return _ok(core, "regression-run", {"root": str(root), "suite": suite, **kw})


# ---- delivery helper (same builder as V6-41 e2e) for the real rebuild-verify case ----
def _plan(slots: list[str]) -> dict:
    steps = [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "m",
              "weight": 100, "inputs": list(slots), "outputs": list(slots), "inputs_digest": "a" * 64}]
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": steps, "modules": [{"id": "m", "version": "1.0.0"}], "assets": [], "slots": list(slots),
        "output": {"form": "md", "path": "result.md"}, "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42}, "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
    }
    plan["digest"] = _digest(plan)
    return plan


def _spec(slots: list[str]) -> dict:
    return {"schema": "nf-md-spec/1", "id": "reg-demo-spec", "title": "回归演示", "domain": "demo",
            "version": "1.0.0", "heading_level": 2,
            "sections": [{"id": "SEC-01", "title": "正文", "order": 1, "required": True, "slots": list(slots)}],
            "slots": [{"id": s, "name": s, "section": "SEC-01", "kind": "text", "required": True, "constraints": [],
                       "examples": [], "acceptance": [], "budget": {"max_chars": 4000}} for s in slots],
            "constraints": [], "acceptance": [], "references": []}


def _make_delivery(tmp_path: Path, tag: str = "root") -> dict:
    slots = ["SLT-01", "SLT-02"]
    root = tmp_path / tag
    root.mkdir(parents=True, exist_ok=True)
    brief_b = "V6-42 回归：同输入同字节，样例改坏要当场看见。\n第二行：批处理让单位成本下降 32%。\n".encode("utf-8")
    notes_b = "备注：口径说明（inline text 快照）。\n".encode("utf-8")
    (root / "brief.txt").write_bytes(brief_b)
    (root / "notes.md").write_bytes(notes_b)
    inputs = [{"slot": slots[0], "uri": "brief.txt", "digest": _sha(brief_b), "kind": "file"},
              {"slot": slots[1], "uri": "notes.md", "digest": _sha(notes_b), "kind": "text"}]
    plan_doc, spec_doc = _plan(slots), _spec(slots)
    texts = {slots[0]: brief_b.decode("utf-8"), slots[1]: notes_b.decode("utf-8")}
    patch = {"inputs": inputs, "recipe": {"id": "recipe-demo", "version": "1.0.0", "digest": "b" * 64},
             "parameters": {}, "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}], "gates": []}
    planp = _write(tmp_path / (tag + "-plan.json"), plan_doc)
    specp = _write(tmp_path / (tag + "-spec.json"), spec_doc)
    inputsp = _write(tmp_path / (tag + "-inputs.json"), texts)
    patchp = _write(tmp_path / (tag + "-patch.json"), patch)
    oid = "po_reg-0001"
    _cli_ok("order", "new", "--root", str(root), "--id", oid, "--title", "回归 " + tag, "--from", str(patchp), "--form", "longform", "--at", AT)
    _cli_ok("order", "release", oid, "--root", str(root), "--at", AT)
    _cli_ok("order", "run", oid, "--root", str(root), "--plan", str(planp), "--spec", str(specp), "--inputs", str(inputsp), "--at", AT)
    return {"root": root, "oid": oid, "plan": plan_doc, "spec": spec_doc, "inputs": inputs, "planp": planp, "specp": specp, "inputsp": inputsp}


# ============================================================ Q1 schema / fixtures / registry / docs

def test_q1_schema_fixtures_registry_and_docs(core):
    for schema in FIX_SCHEMAS:
        valids = list((REPO / "app/fixtures/schema/valid" / schema).glob("*.json"))
        invalids = list((REPO / "app/fixtures/schema/invalid" / schema).glob("*.json"))
        assert valids and len(invalids) >= 2, schema
        for p in valids:
            _js(schema, _load(p))
        for p in invalids:
            assert list(jsonschema.Draft202012Validator(_schema(schema)).iter_errors(_load(p))), p
    for name in ("rs_forms_golden", "rs_recipe_cost_brief"):
        suite = _fixture(name)
        _js("nf-regression-suite", suite)
        body = {k: v for k, v in suite.items() if k != "suite_digest"}
        assert _digest(body) == suite["suite_digest"], name
        for c in suite["cases"]:
            assert c["input_digest"] == _digest(c["input"]), (name, c["id"])
            exp = c["expected"]
            if "value" in exp:
                assert exp["digest"] == _digest(exp["value"]), (name, c["id"])
            assert exp.get("digest") or exp.get("assertions"), (name, c["id"])
        res = _ok(core, "regression-suite-validate", {"suite": suite})
        assert res["valid"] is True and res["issues"] == [], (name, res["issues"])
    forms = _fixture("rs_forms_golden")
    assert forms["pack_id"] == "nf-forms-golden" and forms["pack_version"] == "1.0.0" and len(forms["cases"]) == 4
    recipe = _fixture("rs_recipe_cost_brief")
    assert recipe["recipe_id"] == "rcp-cost-brief" and recipe["recipe_version"] == "1.0.0"

    rep = _load(REPO / "app/fixtures/schema/valid/nf-regression-report/minimal.json")
    _js("nf-regression-report", rep)
    assert rep["id"] == "rr_" + rep["report_digest"][:16] and _report_digest(rep) == rep["report_digest"]
    assert rep["summary"]["verdict"] == "passed" and rep["summary"]["passed"] == 1
    dl = _load(REPO / "app/fixtures/schema/valid/nf-regression-deliverable/minimal.json")
    assert dl["deliverable"] is True and dl["cases_executable"] == 4 and dl["reason"] is None

    reg = json.loads((REPO / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    reads = ["regression-suite-validate", "regression-suite-show", "regression-suite-list", "regression-run",
             "regression-report-show", "regression-report-verify", "regression-report-list", "regression-deliverable"]
    for n in reads:
        e = by[n]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, n
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True, n
        assert e["input_schema"].get("additionalProperties") is False, n
    for n in ("regression-suite-save", "regression-report-save"):
        e = by[n]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, n
        assert e["annotations"]["readOnlyHint"] is False and e["annotations"]["destructiveHint"] is False, n
        assert e["examples"] and any("output" in x for x in e["examples"]) and not e["examples"][0]["name"].endswith("-input-shape"), n
    assert by["regression-suite-save"]["examples"][0]["name"] == "regression-suite-save-real"
    assert by["regression-report-save"]["examples"][0]["name"] == "regression-report-save-real"
    assert "changed" in by["regression-run"]["input_schema"]["properties"]
    assert "timeout_ms" in by["regression-run"]["input_schema"]["properties"]
    assert "pack_version" in by["regression-deliverable"]["input_schema"]["properties"]
    caps = json.loads((REPO / "protocol/capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["regression-suite-save"] == "edit" and caps["regression-report-save"] == "edit"
    assert all(n not in caps for n in reads)
    tools_doc = json.loads((REPO / "app/nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools_doc["ops"]}
    for n in reads:
        assert ops[n]["side_effect"] == "none" and ops[n]["documented"] is True, n
    for n in ("regression-suite-save", "regression-report-save"):
        assert ops[n]["side_effect"] == "fs_write" and ops[n]["documented"] is True, n
    mcp = json.loads((REPO / "app/mcp-capability-tools.json").read_text(encoding="utf-8"))
    mt = {t["name"]: t for t in mcp["tools"]}
    for n in reads + ["regression-suite-save", "regression-report-save"]:
        assert n in mt and mt[n]["annotations"] == by[n]["annotations"], n

    cli = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "## 38. \u0060nf regression\u0060 子命令（V6-42 样例回归集" in cli
    for op in reads + ["regression-suite-save", "regression-report-save"]:
        assert ("\u0060" + op + "\u0060") in cli, op
    for needle in ("NF-REG-002", "NF-REG-005", "NF-REG-015", "uncovered_case_rerun", "empty_selection",
                   "first_diff", "not_executable", "version_mismatch", "no_covers_rerun", "未跑"):
        assert needle in cli, needle
    contract = (REPO / "app/docs/CONTRACT.md").read_text(encoding="utf-8")
    assert "## 5.52 V6-42 样例回归集" in contract
    for needle in ("nf-regression-suite/1", "nf-regression-report/1", "suite_digest", "report_digest",
                   "uncovered_cases_rerun", "no_suite", "not_executable", "version_mismatch", "NF-REG-015"):
        assert needle in contract, needle
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py"):
        p = subprocess.run([sys.executable, script, "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, (script, p.stdout[-1200:], p.stderr[-1200:])
    codes = {r["code"] for r in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in range(1, 17):
        assert ("NF-REG-%03d" % i) in codes, i


# ============================================================ Q2 suite validation: digests & issues

def test_q2_suite_validation_digests_and_issues(core):
    base = _fixture()
    bad = copy.deepcopy(base); bad["suite_digest"] = "0" * 64
    v = _ok(core, "regression-suite-validate", {"suite": bad})
    assert v["valid"] is False
    it = next(x for x in v["issues"] if x["code"] == "suite_digest_mismatch")
    assert it["path"] == "$.suite_digest" and it["expected"] == base["suite_digest"] and it["actual"] == "0" * 64
    assert v["suite_digest"] == base["suite_digest"]
    bad = copy.deepcopy(base); bad["cases"][0]["input_digest"] = "1" * 64
    bad["suite_digest"] = _digest({k: val for k, val in bad.items() if k != "suite_digest"})
    v = _ok(core, "regression-suite-validate", {"suite": bad})
    it = next(x for x in v["issues"] if x["code"] == "input_digest_mismatch")
    assert it["path"] == "$.cases[0].input_digest" and it["expected"] == base["cases"][0]["input_digest"] and it["actual"] == "1" * 64
    bad = copy.deepcopy(base)
    bad["cases"][0]["expected"]["value"]["passed"] = False
    bad["suite_digest"] = _digest({k: val for k, val in bad.items() if k != "suite_digest"})
    v = _ok(core, "regression-suite-validate", {"suite": bad})
    it = next(x for x in v["issues"] if x["code"] == "expected_value_digest_mismatch")
    assert it["path"] == "$.cases[0].expected.digest" and it["expected"] != it["actual"]

    bad = copy.deepcopy(base)
    c0 = bad["cases"][0]
    c0["expected"]["assertions"].append({"path": "not-a-path", "op": "eq", "value": 1})
    c0["expected"]["assertions"].append({"path": "$.passed", "op": "eq"})
    c0["expected"]["assertions"].append({"path": "$.passed", "op": "eval", "value": 1})
    bad["cases"][1]["input"]["op"] = "shell-exec"
    bad["cases"][2]["id"] = "case_longform_verify"
    bad["cases"][2]["covers"] = ["form:qa", ""]
    bad["cases"][3]["covers"] = ["form:longform", "form:longform"]
    bad["cases"][3]["expected"] = {"exit": 0}
    bad["suite_digest"] = _digest({k: val for k, val in bad.items() if k != "suite_digest"})
    v = _ok(core, "regression-suite-validate", {"suite": bad})
    codes = {i["code"] for i in v["issues"]}
    for need in ("invalid_assertion_path", "assertion_value_missing", "unknown_assertion_op", "unknown_op",
                 "duplicate_case_id", "covers_empty_item", "covers_duplicate", "expected_weak"):
        assert need in codes, (need, sorted(codes))
    assert v["valid"] is False
    bad = copy.deepcopy(base); bad.pop("pack_id"); bad.pop("pack_version")
    bad["suite_digest"] = _digest({k: val for k, val in bad.items() if k != "suite_digest"})
    v = _ok(core, "regression-suite-validate", {"suite": bad})
    assert any(i["code"] == "binding_missing" and i["path"] == "$.pack_id" for i in v["issues"])
    bad = copy.deepcopy(base); bad.pop("pack_version")
    bad["suite_digest"] = _digest({k: val for k, val in bad.items() if k != "suite_digest"})
    v = _ok(core, "regression-suite-validate", {"suite": bad})
    assert any(i["code"] == "binding_incomplete" for i in v["issues"])
    # 0 case: validate issue, run NF-REG-004, save NF-REG-004 (use tmp root to avoid writes)
    empty = {"schema": "nf-regression-suite/1", "id": "rs_empty_cases", "version": "1.0.0",
             "pack_id": "nf-forms-golden", "pack_version": "1.0.0", "cases": []}
    empty["suite_digest"] = _digest(empty)
    _js("nf-regression-suite", empty)
    v = _ok(core, "regression-suite-validate", {"suite": empty})
    assert v["valid"] is False and v["issues"][0]["code"] == "empty_cases" and v["issues"][0]["path"] == "$.cases"
    env = _call(core, "regression-run", {"root": str(REPO), "suite": empty})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-004"
    env = _call(core, "regression-suite-save", {"root": str(REPO), "suite": empty, "confirm": True, "reason": "x"})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-004"


# ============================================================ Q3 real run: all pass + real digests + determinism

def test_q3_real_run_all_pass_real_digests_and_determinism(tmp_path, core):
    suite = _fixture()
    root = tmp_path / "root"; root.mkdir()
    rep = _run(core, suite, root, at=AT)
    _js("nf-regression-report", rep)
    assert rep["summary"]["verdict"] == "passed" and rep["summary"]["total"] == 4
    assert rep["summary"]["passed"] == 4 and rep["summary"]["failed"] == 0 and rep["summary"]["skipped"] == 0
    assert rep["report_digest"] == _report_digest(rep) and rep["id"] == "rr_" + rep["report_digest"][:16]
    assert rep["suite_digest"] == suite["suite_digest"] and rep["suite_id"] == "rs_forms_golden"
    assert rep["pack_id"] == "nf-forms-golden" and rep["pack_version"] == "1.0.0"
    by = {c["case_id"]: c for c in rep["cases"]}
    for c in rep["cases"]:
        assert c["status"] == "pass", c["case_id"]
        assert c["actual"]["executed"] is True and c["actual"]["exit"] == 0
        assert c["actual"]["digest"] == c["expected"]["digest"], c["case_id"]
        assert all(a["state"] == "pass" for a in c["assertions"]), c["case_id"]
        assert c["diff"] is None and c["first_diff"] is None and c["issues"] == []
    res_lf = _ok(core, "form-sample-verify", {"id": "sample_longform_cost_brief"})
    assert res_lf["passed"] is True and res_lf["issues"] == []
    assert by["case_longform_verify"]["actual"]["digest"] == _digest(res_lf)
    assert by["case_longform_verify"]["expected"]["digest"] == _digest(res_lf)
    for cid, sid in (("case_cards_verify", "sample_cards_cost_cards"), ("case_qa_verify", "sample_qa_cost_faq")):
        r = _ok(core, "form-sample-verify", {"id": sid})
        assert r["passed"] is True and by[cid]["actual"]["digest"] == _digest(r)
    exp_dir = tmp_path / "fresh-export"
    exp = _ok(core, "form-sample-export", {"id": "sample_longform_cost_brief", "format": "md", "out_dir": str(exp_dir), "confirm": True})
    f0 = exp_dir / exp["files"][0]["name"]
    assert _sha(f0.read_bytes()) == exp["chain"]["output_sha256"]
    assert by["case_longform_export_md"]["actual"]["digest"] == _digest(exp["chain"]["output_sha256"])
    assert by["case_longform_export_md"]["expected"]["digest"] == _digest(exp["chain"]["output_sha256"])
    rep2 = _run(core, suite, root, at=AT)
    assert rep2["report_digest"] == rep["report_digest"] and rep2["id"] == rep["id"]
    assert _report_digest(rep2) == rep2["report_digest"]
    before = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    rep3 = _run(core, suite, root, at=AT)
    after = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    assert before == after == {}
    assert rep3["report_digest"] == rep["report_digest"]
    cli_env = run_cli("--json", "regression", "run", str(REG_FIX / "rs_forms_golden.json"), "--root", str(root), "--at", AT).envelope()
    assert cli_env["exit"] == 0, cli_env
    cli_rep = cli_env["result"]
    assert cli_rep["summary"] == rep3["summary"]
    assert [c["actual"]["digest"] for c in cli_rep["cases"]] == [c["actual"]["digest"] for c in rep3["cases"]]
    # 同源（均 suite_path=file）时 core 与 CLI 得同一 report_digest；inline vs file 仅 suite_source.kind 不同
    core_file = _ok(core, "regression-run", {"root": str(root), "suite_path": str(REG_FIX / "rs_forms_golden.json"), "at": AT})
    assert core_file["report_digest"] == cli_rep["report_digest"]
    assert core_file["report_digest"] != rep3["report_digest"]


# ============================================================ Q4 failure localization

def test_q4_failure_localization_digest_assertion_exit_and_child_error(tmp_path, core):
    root = tmp_path / "root"; root.mkdir()
    base = _fixture()

    s = copy.deepcopy(base)
    c = s["cases"][0]
    c["expected"]["value"] = copy.deepcopy(c["expected"]["value"])
    c["expected"]["value"]["can_build"]["verdict"] = "cannot_build"
    c["expected"]["digest"] = _digest(c["expected"]["value"])
    s = _rehash(s)
    _ok(core, "regression-suite-validate", {"suite": s})
    rep = _run(core, s, root, at=AT)
    assert rep["summary"]["verdict"] == "failed" and rep["summary"]["passed"] == 3 and rep["summary"]["failed"] == 1
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_longform_verify")
    assert rc["status"] == "fail" and rc["actual"]["digest"] != rc["expected"]["digest"]
    assert rc["diff"]["kind"] == "digest" and rc["diff"]["path"] == "$.expected.digest"
    assert rc["diff"]["expected"] == c["expected"]["digest"] and rc["diff"]["actual"] == rc["actual"]["digest"]
    fd = rc["diff"]["first_diff"]
    assert fd["path"] == "$.can_build.verdict" and fd["expected"] == "cannot_build" and fd["actual"] == "can_build"
    assert rc["first_diff"] == fd and rc["diff"]["diff_count"] >= 1
    dg = next(a for a in rc["assertions"] if a["kind"] == "digest")
    assert dg["state"] == "fail" and dg["path"] == "$.expected.digest"
    assert _report_digest(rep) == rep["report_digest"]
    assert all(x["status"] == "pass" for x in rep["cases"] if x["case_id"] != "case_longform_verify")

    s2 = copy.deepcopy(base)
    s2["cases"][0]["expected"].pop("value")
    s2["cases"][0]["expected"]["digest"] = "f" * 64
    s2 = _rehash(s2)
    rep = _run(core, s2, root, at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_longform_verify")
    assert rc["status"] == "fail" and rc["diff"]["kind"] == "digest"
    assert rc["diff"]["expected"] == "f" * 64 and rc["diff"]["actual"] == rc["actual"]["digest"]
    assert rc["diff"]["first_diff"] is None and "expected.value" in rc["diff"]["message"]

    s3 = copy.deepcopy(base)
    s3["cases"][1]["expected"]["assertions"].append({"path": "$.can_build.verdict", "op": "eq", "value": "definitely_not"})
    s3 = _rehash(s3)
    rep = _run(core, s3, root, at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_cards_verify")
    assert rc["status"] == "fail" and rc["diff"]["kind"] == "assertion"
    assert rc["diff"]["path"] == "$.can_build.verdict" and rc["diff"]["op"] == "eq"
    assert rc["diff"]["expected"] == "definitely_not" and rc["diff"]["actual"] == "can_build"
    assert rc["diff"]["first_diff"]["path"] == "$"
    fa = [a for a in rc["assertions"] if a["state"] == "fail"]
    assert len(fa) == 1 and fa[0]["path"] == "$.can_build.verdict" and fa[0]["expected"] == "definitely_not" and fa[0]["actual"] == "can_build"
    assert rc["first_diff"]["expected"] == "definitely_not" and rc["first_diff"]["actual"] == "can_build"
    assert rep["summary"]["failed"] == 1 and rep["summary"]["passed"] == 3

    s4 = copy.deepcopy(base)
    s4["cases"][2]["expected"]["exit"] = 7
    s4 = _rehash(s4)
    rep = _run(core, s4, root, at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_qa_verify")
    assert rc["status"] == "fail" and rc["diff"]["kind"] == "exit" and rc["diff"]["path"] == "$.expected.exit"
    assert rc["diff"]["expected"] == 7 and rc["diff"]["actual"] == 0
    ex = next(a for a in rc["assertions"] if a["kind"] == "exit")
    assert ex["state"] == "fail" and ex["expected"] == 7 and ex["actual"] == 0

    s5 = copy.deepcopy(base)
    s5["cases"][1]["input"]["args"]["id"] = "sample_does_not_exist"
    s5 = _rehash(s5)
    rep = _run(core, s5, root, at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_cards_verify")
    assert rc["status"] == "fail"
    assert rc["diff"]["kind"] == "exit" and rc["diff"]["actual"] != 0
    child = [i for i in rc["issues"] if i.get("source") == "child_error"]
    assert child and child[0]["code"].startswith("NF-") and child[0]["message"] and child[0].get("fix")
    assert child[0].get("path")


# ============================================================ Q5 bad input / missing / escape / timeout / empty

def test_q5_bad_inputs_missing_timeout_escape_and_empty_suite(tmp_path, core):
    fx = tmp_path / "suites"
    fx.mkdir()
    (fx / "inputs").mkdir()
    for p in REG_INPUTS.glob("*.json"):
        shutil.copy2(p, fx / "inputs" / p.name)
    root = tmp_path / "root"; root.mkdir()
    suite = _fixture()

    target = fx / "inputs" / "sample_cards_cost_cards.json"
    orig = target.read_bytes()
    target.write_bytes(orig + b"\n")
    rep = _run(core, suite, root, base_dir=str(fx), at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_cards_verify")
    assert rc["status"] == "fail" and rc["actual"]["executed"] is False and rc["assertions"] == []
    assert rc["diff"]["kind"] == "input" and rc["diff"]["path"] == "$.input.files[0].digest"
    assert rc["diff"]["expected"] == _sha(orig) and rc["diff"]["actual"] == _sha(orig + b"\n")
    assert rc["issues"][0]["code"] == "input_digest_mismatch"
    assert rep["summary"]["failed"] == 1 and rep["summary"]["passed"] == 3
    target.write_bytes(orig)

    target.unlink()
    rep = _run(core, suite, root, base_dir=str(fx), at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_cards_verify")
    assert rc["status"] == "fail" and rc["actual"]["executed"] is False
    assert rc["issues"][0]["code"] == "input_missing" and rc["issues"][0]["path"] == "$.input.files[0].path"
    assert rc["diff"]["kind"] == "input" and rc["diff"]["path"] == "$.input.files[0].path"
    target.write_bytes(orig)

    outside = tmp_path / "outside_secret.json"
    outside.write_bytes(b'{"secret":true}')
    s_esc = copy.deepcopy(suite)
    s_esc["cases"][1]["input"]["files"] = [{"slot": "evil", "path": "../outside_secret.json", "digest": _sha(outside.read_bytes()), "kind": "data"}]
    s_esc = _rehash(s_esc)
    rep = _run(core, s_esc, root, base_dir=str(fx), at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_cards_verify")
    assert rc["status"] == "fail" and rc["issues"][0]["code"] == "input_outside_base"
    assert rc["issues"][0]["path"] == "$.input.files[0].path" and rc["actual"]["executed"] is False

    s_abs = copy.deepcopy(suite)
    s_abs["cases"][1]["input"]["files"] = [{"slot": "abs", "path": str(outside), "digest": _sha(outside.read_bytes()), "kind": "data"}]
    s_abs = _rehash(s_abs)
    rep = _run(core, s_abs, root, base_dir=str(fx), at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_cards_verify")
    assert rc["status"] == "fail" and rc["issues"][0]["code"] == "input_outside_base"

    rep = _run(core, suite, root, base_dir=str(fx), timeout_ms=1, case_ids=["case_cards_verify"], at=AT)
    rc = next(x for x in rep["cases"] if x["case_id"] == "case_cards_verify")
    assert rc["status"] == "fail" and rc["diff"]["kind"] == "timeout"
    assert rc["diff"]["path"] == "$.timeout_ms" and rc["diff"]["expected"] == 1 and rc["diff"]["actual"] >= 1
    to = next(a for a in rc["assertions"] if a["kind"] == "timeout")
    assert to["state"] == "fail" and to["expected"] == 1
    assert any(i["code"] == "case_timeout" for i in rc["issues"])
    assert rep["summary"]["passed"] == 0
    rep = _run(core, suite, root, base_dir=str(fx), timeout_ms=120000, case_ids=["case_cards_verify"], at=AT)
    assert rep["summary"]["verdict"] == "passed" and rep["summary"]["passed"] == 1

    empty = {"schema": "nf-regression-suite/1", "id": "rs_empty_cases", "version": "1.0.0", "pack_id": "p", "pack_version": "1.0.0", "cases": []}
    empty["suite_digest"] = _digest(empty)
    _fail(core, "regression-run", {"root": str(root), "suite": empty}, "NF-REG-004")
    _fail(core, "regression-suite-validate", {"suite": "not-an-object"}, "NF-REG-001")
    _fail(core, "regression-run", {"root": str(root)}, "NF-REG-001")
    _fail(core, "regression-run", {"root": str(root), "suite": suite, "changed": "not-array"}, "NF-REG-001")
    _fail(core, "regression-run", {"root": str(root), "suite": suite, "timeout_ms": 0}, "NF-REG-001")
    _fail(core, "regression-run", {"root": str(root), "suite": suite, "base_dir": str(tmp_path / "nope")}, "NF-REG-001")


# ============================================================ Q6 --changed selection

def test_q6_changed_selects_only_affected_and_unknown_policy(tmp_path, core):
    root = tmp_path / "root"; root.mkdir()
    suite = _fixture()

    def run_changed(*changed, extra=None):
        req = {"root": str(root), "suite": suite, "base_dir": str(REG_FIX), "changed": list(changed), "at": AT}
        if extra:
            req.update(extra)
        return _ok(core, "regression-run", req)

    rep = run_changed("asset:cost_summary")
    assert rep["selection"]["mode"] == "changed"
    assert rep["selection"]["changed"] == ["asset:cost_summary"]
    assert rep["selection"]["affected"] == ["case_cards_verify"]
    assert rep["selection"]["unaffected"] == ["case_longform_verify", "case_qa_verify", "case_longform_export_md"]
    assert rep["selection"]["unknown"] == []
    assert "asset:cost_summary" in rep["selection"]["matched_changed"]
    assert rep["summary"]["total"] == 4 and rep["summary"]["selected"] == 1 and rep["summary"]["executed"] == 1
    assert rep["summary"]["passed"] == 1 and rep["summary"]["failed"] == 0 and rep["summary"]["skipped"] == 3
    assert rep["summary"]["verdict"] == "passed"
    by = {c["case_id"]: c for c in rep["cases"]}
    assert by["case_cards_verify"]["status"] == "pass" and by["case_cards_verify"]["actual"]["executed"] is True
    for cid in ("case_longform_verify", "case_qa_verify", "case_longform_export_md"):
        assert by[cid]["status"] == "skipped" and by[cid]["skip_reason"] == "unaffected"
        assert by[cid]["actual"] is None and by[cid]["assertions"] == [] and by[cid]["diff"] is None
        assert by[cid]["selection"]["selected"] is False
    rows = {r["case_id"]: r for r in rep["selection"]["cases"]}
    assert rows["case_cards_verify"]["selected"] is True and rows["case_cards_verify"]["reason"] == "changed_match"
    assert rows["case_longform_verify"]["reason"] == "unaffected"
    _js("nf-regression-report", rep)

    rep = run_changed("app/core/src/form_templates.rs")
    assert rep["selection"]["affected"] == ["case_longform_verify"], rep["selection"]
    assert rep["summary"]["passed"] == 1 and rep["summary"]["skipped"] == 3
    rep = run_changed("form:longform")
    assert sorted(rep["selection"]["affected"]) == ["case_longform_export_md", "case_longform_verify"]
    assert rep["summary"]["passed"] == 2 and rep["summary"]["skipped"] == 2
    rep = run_changed("inputs/sample_qa_cost_faq.json")
    assert rep["selection"]["affected"] == ["case_qa_verify"], rep["selection"]
    assert rep["summary"]["passed"] == 1
    rep = run_changed("cost_faq")
    assert rep["selection"]["affected"] == ["case_qa_verify"]
    rep = run_changed("asset:cost_summary", "asset:cost_faq")
    assert sorted(rep["selection"]["affected"]) == ["case_cards_verify", "case_qa_verify"]

    rep = run_changed("asset:definitely_not_here")
    assert rep["selection"]["affected"] == [] and rep["selection"]["unaffected"] == [c["id"] for c in suite["cases"]]
    assert rep["summary"]["selected"] == 0 and rep["summary"]["skipped"] == 4 and rep["summary"]["verdict"] == "empty_selection"
    assert all(c["status"] == "skipped" for c in rep["cases"])
    assert any(w["code"] == "no_affected_cases" for w in rep["warnings"])
    env = run_cli("--json", "regression", "run", str(REG_FIX / "rs_forms_golden.json"), "--root", str(root), "--changed", "asset:definitely_not_here", "--at", AT).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["result"]["summary"]["verdict"] == "empty_selection"

    rep = _run(core, suite, root, case_ids=["case_cards_verify"], at=AT)
    assert rep["selection"]["mode"] == "all"
    assert rep["selection"]["affected"] == ["case_cards_verify"] and rep["summary"]["passed"] == 1 and rep["summary"]["skipped"] == 3
    assert all(c["skip_reason"] == "filtered_by_case_ids" for c in rep["cases"] if c["status"] == "skipped")
    rep = _run(core, suite, root, changed=["form:longform"], case_ids=["case_longform_verify"], at=AT)
    assert rep["selection"]["affected"] == ["case_longform_verify"] and rep["summary"]["passed"] == 1 and rep["summary"]["skipped"] == 3

    recipe = _fixture("rs_recipe_cost_brief")
    rep = _run(core, recipe, root, changed=["asset:whatever"], at=AT)
    assert rep["selection"]["affected"] == ["case_recipe_uncovered"]
    assert rep["selection"]["unaffected"] == ["case_recipe_cards_verify"]
    assert rep["selection"]["unknown"] == ["case_recipe_uncovered"]
    assert any(w["code"] == "uncovered_case_rerun" and w["case_id"] == "case_recipe_uncovered" and w["path"] == "$.cases[1].covers" for w in rep["warnings"])
    row = next(r for r in rep["selection"]["cases"] if r["case_id"] == "case_recipe_uncovered")
    assert row["selected"] is True and row["reason"] == "no_covers_rerun"
    assert rep["summary"]["passed"] == 1 and rep["summary"]["skipped"] == 1 and rep["summary"]["executed"] == 1
    assert rep["selection"]["policy"] == "uncovered_cases_rerun"
    rep = _run(core, recipe, root, changed=["form:cards"], at=AT)
    assert sorted(rep["selection"]["affected"]) == ["case_recipe_cards_verify", "case_recipe_uncovered"]
    assert rep["selection"]["unknown"] == ["case_recipe_uncovered"] and rep["summary"]["passed"] == 2
    rep = _run(core, recipe, root, at=AT)
    assert rep["selection"]["mode"] == "all" and rep["selection"]["unknown"] == [] and rep["selection"]["affected"] == ["case_recipe_cards_verify", "case_recipe_uncovered"]
    assert rep["warnings"] == []


# ============================================================ Q7 report save/verify/list/tamper/stale

def test_q7_report_save_verify_list_tamper_stale_and_immutability(tmp_path, core):
    root = tmp_path / "root"; root.mkdir()
    suite = _fixture()
    rep = _run(core, suite, root, at=AT)
    digest0 = rep["report_digest"]

    env = _call(core, "regression-report-save", {"root": str(root), "report": rep, "confirm": False, "reason": "x"})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-008"
    env = _call(core, "regression-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "  "})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-009"
    assert not (root / "regression-reports").exists()
    saved = _ok(core, "regression-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "归档", "at": AT, "by": "tester"})
    assert saved["saved"] is True and saved["confirm"] is True and saved["already"] is False
    assert saved["report_id"] == rep["id"] and saved["report_digest"] == digest0
    assert saved["path"] == "regression-reports/" + rep["id"] + ".json" and (root / saved["path"]).is_file()
    stored = _load(root / saved["path"])
    assert stored["report_digest"] == digest0 and _report_digest(stored) == digest0
    saved2 = _ok(core, "regression-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "再存", "at": AT})
    assert saved2["already"] is True
    lst = _ok(core, "regression-report-list", {"root": str(root)})
    _js("nf-regression-report-list", lst)
    assert lst["count"] == 1 and lst["invalid"] == []
    row = lst["reports"][0]
    assert row["id"] == rep["id"] and row["valid"] is True and row["verdict"] == "passed" and row["passed"] == 4
    assert row["report_digest"] == digest0
    shown = _ok(core, "regression-report-show", {"root": str(root), "id": rep["id"]})
    assert shown["report_digest"] == digest0 and shown["summary"] == rep["summary"]
    ver = _ok(core, "regression-report-verify", {"report": rep})
    _js("nf-regression-report-verify", ver)
    assert ver["valid"] is True and ver["ok"] is True and ver["current"] is None and ver["stale"] is None
    assert ver["report_digest"] == digest0 == ver["recomputed_digest"]
    ver = _ok(core, "regression-report-verify", {"root": str(root), "id": rep["id"]})
    assert ver["valid"] is True and ver["suite_found"] is False and ver["current"] is False and ver["stale"] is True
    ss = _ok(core, "regression-suite-save", {"root": str(root), "suite": suite, "confirm": True, "reason": "归档 suite", "at": AT})
    assert ss["saved"] is True and ss["already"] is False and ss["path"] == "regression-suites/rs_forms_golden.json"
    ver = _ok(core, "regression-report-verify", {"root": str(root), "id": rep["id"]})
    assert ver["valid"] is True and ver["suite_found"] is True and ver["suite_digest_matches"] is True and ver["current"] is True and ver["stale"] is False
    vd_body = {k: val for k, val in ver.items() if k != "verify_digest"}
    assert _digest(vd_body) == ver["verify_digest"]

    rp = root / saved["path"]
    good_bytes = rp.read_bytes()
    bad = json.loads(good_bytes.decode("utf-8"))
    bad["summary"]["passed"] = 99
    rp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    env = _call(core, "regression-report-show", {"root": str(root), "id": rep["id"]})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-011"
    vbad = _ok(core, "regression-report-verify", {"root": str(root), "id": rep["id"]})
    assert vbad["valid"] is False and vbad["ok"] is False
    vcodes = {i["code"] for i in vbad["issues"]}
    assert "report_digest_mismatch" in vcodes and "summary_mismatch" in vcodes
    lst = _ok(core, "regression-report-list", {"root": str(root)})
    assert lst["reports"][0]["valid"] is False and lst["reports"][0]["issues_count"] >= 2
    env = _call(core, "regression-report-save", {"root": str(root), "report": bad, "confirm": True, "reason": "x", "at": AT})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-011"
    rp.write_bytes(good_bytes)
    assert _ok(core, "regression-report-show", {"root": str(root), "id": rep["id"]})["report_digest"] == digest0

    ss2 = _ok(core, "regression-suite-save", {"root": str(root), "suite": suite, "confirm": True, "reason": "again", "at": AT})
    assert ss2["already"] is True
    sp = root / "regression-suites/rs_forms_golden.json"
    suite_bytes = sp.read_bytes()
    mod = copy.deepcopy(suite); mod["version"] = "1.0.1"; mod = _rehash(mod)
    env = _call(core, "regression-suite-save", {"root": str(root), "suite": mod, "confirm": True, "reason": "改版本", "at": AT})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-007"
    assert sp.read_bytes() == suite_bytes
    assert _cli_ok("regression", "report", "show", rep["id"], "--root", str(root))["report_digest"] == digest0
    cver = _cli_ok("regression", "report", "verify", rep["id"], "--root", str(root))
    assert cver["valid"] is True and cver["current"] is True
    clst = _cli_ok("regression", "report", "list", "--root", str(root))
    assert clst["count"] == 1 and clst["reports"][0]["report_digest"] == digest0

    (root / "regression-suites" / "zz_badname.json").write_text(good_bytes.decode("utf-8"), encoding="utf-8")
    (root / "regression-suites" / "rs_badjson.json").write_text("{not json", encoding="utf-8")
    sl = _ok(core, "regression-suite-list", {"root": str(root)})
    _js("nf-regression-suite-list", sl)
    inv = {i["path"]: i["code"] for i in sl["invalid"]}
    assert inv.get("regression-suites/zz_badname.json") == "bad_suite_id"
    assert inv.get("regression-suites/rs_badjson.json") == "bad_json"
    (root / "regression-reports" / "zz_badname.json").write_text(good_bytes.decode("utf-8"), encoding="utf-8")
    (root / "regression-reports" / "rr_bad.json").write_text("{not json", encoding="utf-8")
    rl = _ok(core, "regression-report-list", {"root": str(root)})
    rinv = {i["path"]: i["code"] for i in rl["invalid"]}
    assert rinv.get("regression-reports/zz_badname.json") == "bad_report_id"
    assert rinv.get("regression-reports/rr_bad.json") == "bad_json"

    bad_suite = copy.deepcopy(suite)
    bad_suite["cases"][0]["expected"]["assertions"].append({"path": "$.passed", "op": "eq", "value": False})
    bad_suite = _rehash(bad_suite)
    sp_bad = _write(tmp_path / "bad_suite.json", bad_suite)
    root2 = tmp_path / "root2"; root2.mkdir()
    env = run_cli("--json", "regression", "run", str(sp_bad), "--root", str(root2), "--base-dir", str(REG_FIX), "--at", AT, "--save", "--confirm", "--reason", "失败也归档", "--by", "tester").envelope()
    assert env["exit"] == 1 and env["ok"] is False and env["error"]["code"] == "NF-REG-015"
    res = env["result"]
    assert res["report"]["summary"]["verdict"] == "failed" and res["report"]["summary"]["failed"] == 1
    assert res["saved"]["saved"] is True and (root2 / res["saved"]["path"]).is_file()
    assert res["report"]["report_digest"] == res["saved"]["report_digest"]
    env2 = run_cli("--json", "regression", "run", str(sp_bad), "--root", str(root2), "--base-dir", str(REG_FIX), "--at", AT, "--save", "--confirm", "--reason", "again").envelope()
    assert env2["exit"] == 1 and env2["result"]["saved"]["already"] is True
    root3 = tmp_path / "root3"; root3.mkdir()
    e3 = _cli_err("regression", "run", str(sp_bad), "--root", str(root3), "--base-dir", str(REG_FIX), "--save", "--reason", "x")
    assert e3["error"]["code"] == "NF-REG-008" and not (root3 / "regression-reports").exists()
    e4 = _cli_err("regression", "run", str(sp_bad), "--root", str(root3), "--base-dir", str(REG_FIX), "--save", "--confirm", "--reason", " ")
    assert e4["error"]["code"] == "NF-REG-009" and not (root3 / "regression-reports").exists()


# ============================================================ Q8 deliverable gate

def test_q8_deliverable_gate_no_suite_empty_not_executable_version_mismatch_and_ok(tmp_path, core):
    root = tmp_path / "root"; root.mkdir()
    _copy_inputs(root)
    suite = _fixture()

    d = _ok(core, "regression-deliverable", {"root": str(root), "pack_id": "nf-forms-golden", "pack_version": "1.0.0"})
    _js("nf-regression-deliverable", d)
    assert d["deliverable"] is False and d["reason"] == "no_suite" and d["fix"]
    assert d["target_type"] == "pack" and d["target_id"] == "nf-forms-golden" and d["target_version"] == "1.0.0"
    assert d["version_source"] == "request" and d["cases_total"] == 0 and d["cases_executable"] == 0
    assert d["reasons"][0]["code"] == "no_suite" and d["reasons"][0]["path"] == "$.pack_id"

    _ok(core, "regression-suite-save", {"root": str(root), "suite": suite, "confirm": True, "reason": "x"})
    before_bytes = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    d = _ok(core, "regression-deliverable", {"root": str(root), "pack_id": "nf-forms-golden", "pack_version": "1.0.0"})
    assert d["deliverable"] is True and d["reason"] is None and d["fix"] is None and d["reasons"] == []
    assert d["suite_id"] == "rs_forms_golden" and d["suite_digest"] == suite["suite_digest"]
    assert d["cases_total"] == 4 and d["cases_executable"] == 4
    after_bytes = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    assert before_bytes == after_bytes

    _write(root / "domain_packs" / "catalog.json", {"schema": "nf-domain-pack-catalog/1", "entries": [{"pack_id": "nf-forms-golden", "version": "1.1.0"}]})
    d = _ok(core, "regression-deliverable", {"root": str(root), "pack_id": "nf-forms-golden"})
    assert d["target_version"] == "1.1.0" and d["version_source"] == "catalog"
    assert d["deliverable"] is False and d["reason"] == "version_mismatch" and d["fix"]
    assert any("1.1.0" in r["message"] for r in d["reasons"])
    s11 = copy.deepcopy(suite); s11["id"] = "rs_forms_golden_v11"; s11["version"] = "1.1.0"
    s11["pack_version"] = "1.1.0"; s11 = _rehash(s11)
    _ok(core, "regression-suite-save", {"root": str(root), "suite": s11, "confirm": True, "reason": "upgrade"})
    d = _ok(core, "regression-deliverable", {"root": str(root), "pack_id": "nf-forms-golden"})
    assert d["deliverable"] is True and d["suite_id"] == "rs_forms_golden_v11" and d["target_version"] == "1.1.0"
    assert _load(root / "regression-suites/rs_forms_golden.json")["pack_version"] == "1.0.0"

    root_v620 = tmp_path / "root20"; (root_v620 / "packages" / "installed").mkdir(parents=True)
    _copy_inputs(root_v620)
    rec = {"schema": "nf-package-install/1", "id": "pki_test", "package": {"id": "nf-forms-golden", "version": "1.0.0"}, "installed": {"state": "installed"}}
    _write(root_v620 / "packages" / "installed" / "pki_test.json", rec)
    s20 = copy.deepcopy(suite); s20["id"] = "rs_forms_pkg20"; s20 = _rehash(s20)
    _ok(core, "regression-suite-save", {"root": str(root_v620), "suite": s20, "confirm": True, "reason": "x"})
    d = _ok(core, "regression-deliverable", {"root": str(root_v620), "pack_id": "nf-forms-golden"})
    assert d["version_source"] == "installed" and d["target_version"] == "1.0.0" and d["deliverable"] is True

    empty = {"schema": "nf-regression-suite/1", "id": "rs_empty_cases", "version": "1.0.0", "pack_id": "nf-forms-golden", "pack_version": "1.0.0", "cases": []}
    empty["suite_digest"] = _digest(empty)
    root_e = tmp_path / "root_empty"; (root_e / "regression-suites").mkdir(parents=True)
    _write(root_e / "regression-suites" / "rs_empty_cases.json", empty)
    d = _ok(core, "regression-deliverable", {"root": str(root_e), "pack_id": "nf-forms-golden", "pack_version": "1.0.0"})
    assert d["deliverable"] is False and d["reason"] == "empty_cases" and d["cases_total"] == 0
    assert any(r["code"] == "empty_cases" for r in d["reasons"]) and d["fix"]
    sl = _ok(core, "regression-suite-list", {"root": str(root_e)})
    assert sl["suites"][0]["valid"] is False and sl["suites"][0]["issues_count"] >= 1

    root_bad = tmp_path / "root_bad"; root_bad.mkdir(); _copy_inputs(root_bad)
    bad_missing = copy.deepcopy(suite); bad_missing["id"] = "rs_missing_input"
    bad_missing["cases"][1]["input"]["files"][0]["path"] = "inputs/nope.json"
    bad_missing = _rehash(bad_missing)
    _ok(core, "regression-suite-validate", {"suite": bad_missing})
    _ok(core, "regression-suite-save", {"root": str(root_bad), "suite": bad_missing, "confirm": True, "reason": "x"})
    d = _ok(core, "regression-deliverable", {"root": str(root_bad), "pack_id": "nf-forms-golden", "pack_version": "1.0.0"})
    assert d["deliverable"] is False and d["reason"] == "not_executable"
    assert d["cases_executable"] == 3 and d["cases_total"] == 4
    assert any(r["code"] == "not_executable" and "cases[1]" in r["path"] for r in d["reasons"])
    root_bad2 = tmp_path / "root_bad2"; root_bad2.mkdir()
    _copy_inputs(root_bad2)
    bad_hash = copy.deepcopy(suite); bad_hash["id"] = "rs_bad_hash"; bad_hash = _rehash(bad_hash)
    _ok(core, "regression-suite-save", {"root": str(root_bad2), "suite": bad_hash, "confirm": True, "reason": "x"})
    p = root_bad2 / "inputs" / "sample_cards_cost_cards.json"; p.write_bytes(p.read_bytes() + b"x")
    d = _ok(core, "regression-deliverable", {"root": str(root_bad2), "pack_id": "nf-forms-golden", "pack_version": "1.0.0"})
    assert d["deliverable"] is False and d["reason"] == "not_executable"
    assert any(r.get("issue") == "input_digest_mismatch" for r in d["reasons"])
    root_inv = tmp_path / "root_inv"; (root_inv / "regression-suites").mkdir(parents=True)
    inv = copy.deepcopy(suite); inv["id"] = "rs_invalid_one"; inv["cases"][0]["expected"] = {"exit": 0}
    inv["suite_digest"] = _digest({k: val for k, val in inv.items() if k != "suite_digest"})
    _write(root_inv / "regression-suites" / "rs_invalid_one.json", inv)
    d = _ok(core, "regression-deliverable", {"root": str(root_inv), "pack_id": "nf-forms-golden", "pack_version": "1.0.0"})
    assert d["deliverable"] is False and d["reason"] == "suite_invalid"

    d = _ok(core, "regression-deliverable", {"root": str(root), "pack_id": "no-such-pack"})
    assert d["deliverable"] is False and d["reason"] == "target_not_found"

    root_r = tmp_path / "root_recipe"; root_r.mkdir(); _copy_inputs(root_r)
    _write(root_r / "recipes" / "rcp-cost-brief.json", {"id": "rcp-cost-brief", "version": "1.0.0"})
    recipe = _fixture("rs_recipe_cost_brief")
    _ok(core, "regression-suite-save", {"root": str(root_r), "suite": recipe, "confirm": True, "reason": "x"})
    d = _ok(core, "regression-deliverable", {"root": str(root_r), "recipe_id": "rcp-cost-brief"})
    assert d["deliverable"] is True and d["target_type"] == "recipe" and d["target_version"] == "1.0.0" and d["version_source"] == "recipe"
    assert d["cases_total"] == 2 and d["cases_executable"] == 2
    _write(root_r / "recipes" / "rcp-cost-brief.json", {"id": "rcp-cost-brief", "version": "1.1.0"})
    d = _ok(core, "regression-deliverable", {"root": str(root_r), "recipe_id": "rcp-cost-brief"})
    assert d["deliverable"] is False and d["reason"] == "version_mismatch"

    root_s = tmp_path / "root_by_suite"; root_s.mkdir(); _copy_inputs(root_s)
    _ok(core, "regression-suite-save", {"root": str(root_s), "suite": suite, "confirm": True, "reason": "x"})
    d = _ok(core, "regression-deliverable", {"root": str(root_s), "suite_id": "rs_forms_golden"})
    assert d["deliverable"] is True and d["target_type"] == "pack" and d["suite_id"] == "rs_forms_golden" and d["cases_total"] == 4
    d = _ok(core, "regression-deliverable", {"root": str(root_s), "suite_id": "rs_no_such_suite"})
    assert d["deliverable"] is False and d["reason"] == "no_suite" and d["target_type"] == "suite"
    _fail(core, "regression-deliverable", {"root": str(root_s)}, "NF-REG-001")
    cd = _cli_ok("regression", "deliverable", "--root", str(root_s), "--pack-id", "nf-forms-golden", "--pack-version", "1.0.0")
    assert cd["deliverable"] is True and cd["suite_id"] == "rs_forms_golden"


# ============================================================ Q9 real rebuild-verify case

def test_q9_rebuild_verify_case_real_delivered_order(tmp_path, core):
    d = _make_delivery(tmp_path)
    root, oid = d["root"], d["oid"]
    rb = _ok(core, "rebuild-verify", {"root": str(root), "order_id": oid, "at": AT})
    assert rb["verdict"] == "identical", rb.get("blockers")
    inp = {"op": "rebuild-verify", "args": {"root": "${root}", "order_id": oid, "at": AT}}
    case_ok = {
        "id": "case_rebuild_identical", "kind": "rebuild", "title": "已交付订单隔离真实重建：identical + report_digest 固定",
        "input": inp, "input_digest": _digest(inp),
        "covers": ["order:" + oid, "core:rebuild.rs", "asset:cost"],
        "expected": {
            "exit": 0, "digest": _digest(rb), "value": rb,
            "assertions": [
                {"path": "$.verdict", "op": "eq", "value": "identical"},
                {"path": "$.blockers", "op": "eq", "value": []},
                {"path": "$.schema", "op": "eq", "value": "nf-rebuild-report/1"},
                {"path": "$.report_digest", "op": "exists"},
            ],
        },
    }
    suite = {"schema": "nf-regression-suite/1", "id": "rs_rebuild_verify_demo", "version": "1.0.0",
             "title": "已交付订单重建回归", "recipe_id": "recipe-demo", "recipe_version": "1.0.0",
             "cases": [case_ok]}
    suite["suite_digest"] = _digest(suite)
    _js("nf-regression-suite", suite)
    v = _ok(core, "regression-suite-validate", {"suite": suite})
    assert v["valid"] is True, v["issues"]
    rep = _run(core, suite, root, at=AT)
    assert rep["summary"]["verdict"] == "passed" and rep["summary"]["passed"] == 1
    rc = rep["cases"][0]
    assert rc["status"] == "pass" and rc["actual"]["exit"] == 0
    assert rc["actual"]["digest"] == _digest(rb) == rc["expected"]["digest"]
    assert all(a["state"] == "pass" for a in rc["assertions"])
    bad_suite = copy.deepcopy(suite)
    ev = copy.deepcopy(rb)
    ev["verdict"] = "different"
    bad_suite["cases"][0]["expected"]["value"] = ev
    bad_suite["cases"][0]["expected"]["digest"] = _digest(ev)
    bad_suite = _rehash(bad_suite)
    rep2 = _run(core, bad_suite, root, at=AT)
    rc2 = rep2["cases"][0]
    assert rc2["status"] == "fail" and rc2["diff"]["kind"] == "digest"
    assert rc2["first_diff"]["path"] == "$.verdict" and rc2["first_diff"]["expected"] == "different" and rc2["first_diff"]["actual"] == "identical"
    assert rep2["summary"]["verdict"] == "failed"
    assert not (root / "regression-reports").exists() and not (root / "regression-suites").exists()
    rep3 = _ok(core, "regression-run", {"root": str(root), "suite": suite, "changed": ["order:" + oid], "at": AT})
    assert rep3["selection"]["affected"] == ["case_rebuild_identical"] and rep3["summary"]["passed"] == 1


# ============================================================ Q10 performance: 1000-case selection

def test_q10_perf_1000_cases_selection_and_run(tmp_path, core):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"; root.mkdir()
    cases = []
    for i in range(1000):
        inp = {"op": "canonical", "args": {"value": {"i": i, "group": "g" + str(i % 10)}}}
        expected_value = '{"group":"g' + str(i % 10) + '","i":' + str(i) + "}"
        cases.append({
            "id": "case_perf_%04d" % i, "kind": "contract", "title": "perf",
            "input": inp, "input_digest": _digest(inp),
            "covers": ["asset:group_%d" % (i % 10)],
            "expected": {"exit": 0, "digest_path": "$.canonical", "digest": _digest(expected_value),
                         "value": expected_value,
                         "assertions": [{"path": "$.canonical", "op": "eq", "value": expected_value}]},
        })
    suite = {"schema": "nf-regression-suite/1", "id": "rs_perf_1000", "version": "1.0.0",
             "title": "1000 cases selection perf", "pack_id": "nf-forms-golden", "pack_version": "1.0.0", "cases": cases}
    suite["suite_digest"] = _digest(suite)
    t0 = time.perf_counter()
    v = _ok(core, "regression-suite-validate", {"suite": suite})
    t_validate = time.perf_counter() - t0
    assert v["valid"] is True and v["case_count"] == 1000
    perf_results.append(perf_gate.check_samples("v6_42_e2e.t_validate.max", budget_ms=10000.0, metric="max", samples_ms=[(t_validate) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    rep = _ok(core, "regression-run", {"root": str(root), "suite": suite, "changed": ["asset:group_3"], "at": AT})
    dt_changed = time.perf_counter() - t0
    assert rep["selection"]["affected"] == ["case_perf_%04d" % i for i in range(3, 1000, 10)]
    assert rep["summary"]["total"] == 1000 and rep["summary"]["selected"] == 100 and rep["summary"]["skipped"] == 900
    assert rep["summary"]["passed"] == 100 and rep["summary"]["verdict"] == "passed"
    perf_results.append(perf_gate.check_samples("v6_42_e2e.dt_changed.max", budget_ms=20000.0, metric="max", samples_ms=[(dt_changed) * 1000.0], environment=_perf_env))
    assert _report_digest(rep) == rep["report_digest"]
    _js("nf-regression-report", rep)
    t0 = time.perf_counter()
    rep0 = _ok(core, "regression-run", {"root": str(root), "suite": suite, "changed": ["asset:missing"], "at": AT})
    dt_none = time.perf_counter() - t0
    assert rep0["summary"]["verdict"] == "empty_selection" and rep0["summary"]["selected"] == 0 and rep0["summary"]["skipped"] == 1000
    perf_results.append(perf_gate.check_samples("v6_42_e2e.dt_none.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_none) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    rep_all = _ok(core, "regression-run", {"root": str(root), "suite": suite, "at": AT})
    dt_all = time.perf_counter() - t0
    assert rep_all["summary"]["passed"] == 1000 and rep_all["summary"]["verdict"] == "passed"
    perf_results.append(perf_gate.check_samples("v6_42_e2e.dt_all.max", budget_ms=30000.0, metric="max", samples_ms=[(dt_all) * 1000.0], environment=_perf_env))
    assert list(root.iterdir()) == []
    print("[perf] validate=%.2fs changed_100=%.2fs none=%.2fs all_1000=%.2fs" % (t_validate, dt_changed, dt_none, dt_all))
    perf_gate.enforce(perf_results)


# ============================================================ Q11 three surfaces + Studio static

def test_q11_cli_registry_consent_and_studio_static(core):
    p = run_cli("regression", "--help")
    assert p.returncode == 0 and "run" in p.stdout and "deliverable" in p.stdout and "suite" in p.stdout
    p2 = run_cli("regression", "run", "--help")
    assert p2.returncode == 0 and "--changed" in p2.stdout and "--timeout-ms" in p2.stdout and "--save" in p2.stdout
    p3 = run_cli("regression", "deliverable", "--help")
    assert p3.returncode == 0 and "--pack-id" in p3.stdout and "--recipe-id" in p3.stdout and "--suite-id" in p3.stdout
    mcp_test = (REPO / "desktop/tests/test_mcp_ops.py").read_text(encoding="utf-8")
    assert "class TestRegressionMcp" in mcp_test
    for op in ("regression-suite-validate", "regression-run", "regression-suite-save", "regression-report-save", "regression-report-verify"):
        assert op in mcp_test, op
    win = REPO / "app/windows/src"
    svc = (win / "NFStudio.App.Core/RegressionService.cs").read_text(encoding="utf-8")
    for op in ("regression-suite-validate", "regression-suite-show", "regression-suite-list", "regression-suite-save",
               "regression-run", "regression-report-show", "regression-report-verify", "regression-report-list",
               "regression-report-save", "regression-deliverable"):
        assert op in svc, op
    assert "class RegressionService" in svc and "confirm" in svc and "reason" in svc
    xaml = (win / "NFStudio.App/Pages/RegressionPage.xaml").read_text(encoding="utf-8")
    cs = (win / "NFStudio.App/Pages/RegressionPage.xaml.cs").read_text(encoding="utf-8")
    # P1-4/UX P0-1：[SKIP]/report_digest/读屏声明迁入 resw 动态文案或页面注释；锚点读真实资源。
    copy = ux_copy(cs)
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground",
                   "[PASS]", "[FAIL]", "[SKIP]", "first_diff", "path", "expected", "actual", "report_digest",
                   "selection", "--changed", "deliverable", "reason", "fix", "NF-REG-015", "未跑", "屏幕阅读器", "受影响"):
        # UX P0-1 不再把内部错误码写进可见文案：运行失败由 UxCode_Regression_RunFailedStatus 呈现、Err(res) 带出码；
        # NF-REG-015 的协议/CLI 锚点仍由本文件 CLI.md/CONTRACT.md/error_codes 断言锁定。
        needle = "UxCode_Regression_RunFailedStatus" if needle == "NF-REG-015" else needle
        assert needle in xaml or needle in cs or needle in copy, needle
    for needle in ("AppServices.Regression.Run", "AppServices.Regression.Deliverable", "AppServices.Regression.SaveSuite",
                   "AppServices.Regression.SaveReport", "AppServices.Regression.ShowReport", "AppServices.Regression.VerifyReport",
                   "AppServices.Regression.ListReports", "AppServices.Regression.ListSuites", "VirtualKey.Escape", "VirtualKey.Enter",
                   "NF-REG-005", "NF-REG-006", "NF-REG-008", "NF-REG-009", "first_diff", "expected", "actual", "path"):
        assert needle in cs, needle
    appsvc = "\n".join((win / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "RegressionService? Regression" in appsvc and "new RegressionService(_client, home)" in appsvc and "_next.Regression = new RegressionService(_client, home);" in appsvc
    mwx = (win / "NFStudio.App/MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "NFStudio.App/MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="RegressionNav"' in mwx and "OnRegression" in mwx
    assert "OnRegression" in mwcs and "typeof(RegressionPage)" in mwcs
    cli = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "WinUI 构建 / UI smoke / 屏幕阅读器实测未跑" in cli
    plan = (REPO / ".nf-logs/plans/2026-12-15_V6-42_SAMPLE_REGRESSION_SUITE_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "WinUI" in plan and "未跑" in plan


# ============================================================ Q12 assertion op boundaries

def test_q12_assertion_ops_boundaries(tmp_path, core):
    root = tmp_path / "root"; root.mkdir()
    inp = {"op": "form-sample-show", "args": {"id": "sample_longform_cost_brief"}}
    ref = _ok(core, "form-sample-show", {"id": "sample_longform_cost_brief"})
    assert ref["found"] is True and ref["conflicts"] == 0 and ref["invalid"] == 0
    asserts = [
        {"path": "$.found", "op": "eq", "value": True},
        {"path": "$.sample.id", "op": "ne", "value": "other_sample"},
        {"path": "$.sample.id", "op": "contains", "value": "longform"},
        {"path": "$.next", "op": "contains", "value": "nf form-sample verify <id>"},
        {"path": "$.found", "op": "exists"},
        {"path": "$.definitely_missing", "op": "not_exists"},
        {"path": "$.conflicts", "op": "gt", "value": -1},
        {"path": "$.conflicts", "op": "gte", "value": 0},
        {"path": "$.conflicts", "op": "lt", "value": 1},
        {"path": "$.conflicts", "op": "lte", "value": 0},
        {"path": "$.sample.id", "op": "in", "value": ["sample_longform_cost_brief", "sample_cards_cost_cards"]},
    ]
    passing = {"id": "case_assert_all_pass", "kind": "contract", "input": inp, "input_digest": _digest(inp),
               "covers": ["asset:assertions"], "expected": {"exit": 0, "assertions": asserts}}
    failing_cases = [
        ("case_gt_fail", {"path": "$.conflicts", "op": "gt", "value": 5}, "$.conflicts", 5, 0),
        ("case_contains_fail", {"path": "$.sample.id", "op": "contains", "value": "not_in_it"}, "$.sample.id", "not_in_it", "sample_longform_cost_brief"),
        ("case_in_fail", {"path": "$.sample.id", "op": "in", "value": ["x", "y"]}, "$.sample.id", ["x", "y"], "sample_longform_cost_brief"),
        ("case_exists_fail", {"path": "$.definitely_missing", "op": "exists"}, "$.definitely_missing", True, None),
        ("case_not_exists_fail", {"path": "$.found", "op": "not_exists"}, "$.found", False, True),
        ("case_eq_missing_fail", {"path": "$.definitely_missing", "op": "eq", "value": 1}, "$.definitely_missing", 1, None),
    ]
    cases = [passing]
    for cid, a, *_ in failing_cases:
        cases.append({"id": cid, "kind": "contract", "input": inp, "input_digest": _digest(inp),
                      "covers": ["asset:assertions"], "expected": {"exit": 0, "assertions": [a]}})
    suite = {"schema": "nf-regression-suite/1", "id": "rs_assertions", "version": "1.0.0",
             "pack_id": "nf-forms-golden", "pack_version": "1.0.0", "cases": cases}
    suite["suite_digest"] = _digest(suite)
    v = _ok(core, "regression-suite-validate", {"suite": suite})
    assert v["valid"] is True, v["issues"]
    rep = _run(core, suite, root, at=AT)
    by = {c["case_id"]: c for c in rep["cases"]}
    assert by["case_assert_all_pass"]["status"] == "pass", by["case_assert_all_pass"]["diff"]
    assert all(a["state"] == "pass" for a in by["case_assert_all_pass"]["assertions"])
    assert len(by["case_assert_all_pass"]["assertions"]) == 1 + len(asserts)
    for cid, a, path, exp, act in failing_cases:
        rc = by[cid]
        assert rc["status"] == "fail", cid
        assert rc["diff"]["kind"] == "assertion" and rc["diff"]["path"] == path, (cid, rc["diff"])
        assert rc["diff"]["op"] == a["op"]
        assert rc["diff"]["expected"] == exp, (cid, rc["diff"]["expected"], exp)
        if a["op"] in ("exists", "not_exists"):
            assert rc["diff"]["expected"] == (a["op"] == "exists")
            continue
        assert rc["diff"]["actual"] == act, (cid, rc["diff"]["actual"], act)
        fchk = next(x for x in rc["assertions"] if x["state"] == "fail")
        assert fchk["kind"] == "assertion" and fchk["path"] == path and fchk["op"] == a["op"]
    assert rep["summary"]["passed"] == 1 and rep["summary"]["failed"] == len(failing_cases)
    assert _report_digest(rep) == rep["report_digest"]


# ============================================================ Q13 permission matrix / zero-write on deny

def test_q13_permission_matrix_and_zero_write(tmp_path, core):
    root = tmp_path / "root"; root.mkdir()
    suite = _fixture()
    _fail(core, "regression-run", {"root": str(root), "suite_id": "rs_nope_nope"}, "NF-REG-002")
    _fail(core, "regression-run", {"root": str(root), "suite_id": "../escape"}, "NF-REG-001")
    badjson = tmp_path / "bad.json"; badjson.write_text("{not json", encoding="utf-8")
    _fail(core, "regression-run", {"root": str(root), "suite_path": str(badjson)}, "NF-REG-002")
    _fail(core, "regression-suite-show", {"root": str(root), "id": "rs_nope_nope"}, "NF-REG-002")
    _fail(core, "regression-report-show", {"root": str(root), "id": "rr_" + "0" * 16}, "NF-REG-012")
    _fail(core, "regression-report-show", {"root": str(root), "id": "../x"}, "NF-REG-001")
    _fail(core, "regression-report-verify", {"root": str(root), "id": "rr_" + "0" * 16}, "NF-REG-012")
    _fail(core, "regression-suite-save", {"root": str(root), "suite": "x", "confirm": True, "reason": "x"}, "NF-REG-001")
    _fail(core, "regression-report-save", {"root": str(root), "report": "x", "confirm": True, "reason": "x"}, "NF-REG-001")
    _fail(core, "regression-suite-list", {}, "NF-REG-001")
    _fail(core, "regression-report-list", {}, "NF-REG-001")

    env = _call(core, "regression-suite-save", {"root": str(root), "suite": suite, "confirm": False, "reason": "x"})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-005"
    env = _call(core, "regression-suite-save", {"root": str(root), "suite": suite, "confirm": True, "reason": "   "})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-006"
    assert list(root.iterdir()) == []
    bad = copy.deepcopy(suite); bad["suite_digest"] = "a" * 64
    env = _call(core, "regression-suite-save", {"root": str(root), "suite": bad, "confirm": True, "reason": "x"})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-003" and list(root.iterdir()) == []
    empty = {"schema": "nf-regression-suite/1", "id": "rs_empty_cases", "version": "1.0.0", "pack_id": "p", "pack_version": "1.0.0", "cases": []}
    empty["suite_digest"] = _digest(empty)
    env = _call(core, "regression-suite-save", {"root": str(root), "suite": empty, "confirm": True, "reason": "x"})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-004" and list(root.iterdir()) == []
    saved = _ok(core, "regression-suite-save", {"root": str(root), "suite": suite, "confirm": True, "reason": "matrix", "at": AT, "by": "tester"})
    _js("nf-regression-suite-save", saved)
    assert saved["suite_id"] == "rs_forms_golden" and saved["suite"] == suite and saved["confirm"] is True
    before = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    rep = _run(core, suite, root, at=AT)
    env = _call(core, "regression-report-save", {"root": str(root), "report": rep, "confirm": False, "reason": "x"})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-008"
    env = _call(core, "regression-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": " "})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-009"
    badr = copy.deepcopy(rep); badr["summary"]["verdict"] = "failed"
    env = _call(core, "regression-report-save", {"root": str(root), "report": badr, "confirm": True, "reason": "x"})
    assert env["ok"] is False and env["error"]["code"] == "NF-REG-011"
    after_deny = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    assert before == after_deny
    rsaved = _ok(core, "regression-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "matrix", "at": AT, "by": "tester"})
    _js("nf-regression-report-save", rsaved)
    assert rsaved["report_id"] == rep["id"] and rsaved["report"] == rep and rsaved["confirm"] is True
    e = _cli_err("regression", "suite", "validate", str(badjson))
    assert e["error"]["code"] == "NF-REG-002" and e["error"]["fix"]
    e = _cli_err("regression", "report", "show", "rr_" + "0" * 16, "--root", str(root))
    assert e["error"]["code"] == "NF-REG-012"
    e = _cli_err("regression", "suite", "save", str(badjson), "--root", str(root), "--confirm", "--reason", "x")
    assert e["error"]["code"] == "NF-REG-002"
    e = _cli_err("regression", "deliverable", "--root", str(root))
    assert e["error"]["code"] == "NF-REG-001"
    invalidp = _write(tmp_path / "invalid_suite.json", bad)
    out = _cli_ok("regression", "suite", "validate", str(invalidp))
    assert out["valid"] is False and any(i["code"] == "suite_digest_mismatch" for i in out["issues"])
    e = _cli_err("regression", "suite", "save", str(REG_FIX / "rs_recipe_cost_brief.json"), "--root", str(root), "--confirm")
    assert e["error"]["code"] == "NF-REG-006"


# ============================================================ Q14 regressions: existing semantics untouched

def test_q14_regressions_old_semantics_and_untouched_artifacts(tmp_path, core):
    for stem in ("nf-environment-fingerprint", "nf-form-sample", "nf-run-lock", "nf-rebuild-report"):
        p = REPO / "app/fixtures/schema/valid" / stem / "minimal.json"
        _js(stem, _load(p))
    env_fp = _ok(core, "environment-capture", {"at": AT, "fonts_limit": 3})
    _js("nf-environment-fingerprint", env_fp)
    assert env_fp["environment_digest"] and env_fp["id"] == "env_" + env_fp["environment_digest"][:16]
    for sid in ("sample_longform_cost_brief", "sample_cards_cost_cards", "sample_qa_cost_faq"):
        r = _ok(core, "form-sample-verify", {"id": sid})
        assert r["passed"] is True and r["issues"] == [] and r["stale"]["is_current"] is True
    reg = json.loads((REPO / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert by["environment-save"]["side_effect"] == "fs_write" and by["environment-save"]["capability"] == "edit"
    assert by["form-sample-verify"]["side_effect"] == "none" and by["form-sample-verify"]["capability"] is None
    assert by["impact-analyze"]["side_effect"] == "none" and by["rebuild-verify"]["side_effect"] == "none"
    root = tmp_path / "root"; root.mkdir()
    suite = _fixture()
    _ok(core, "regression-suite-save", {"root": str(root), "suite": suite, "confirm": True, "reason": "x"})
    rep = _run(core, suite, root, at=AT)
    _ok(core, "regression-report-save", {"root": str(root), "report": rep, "confirm": True, "reason": "x"})
    assert sorted(p.name for p in root.iterdir()) == ["regression-reports", "regression-suites"]
    assert not (root / "orders").exists() and not (root / "runs").exists()
    for stem in FIX_SCHEMAS:
        assert (REPO / "app/fixtures/schema/valid" / stem / "minimal.json").is_file()
        assert len(list((REPO / "app/fixtures/schema/invalid" / stem).glob("*.json"))) >= 2
