"""V7-21 失败诊断（nf-failure-diagnosis/1）e2e（14 道）。

覆盖 S1–S5：closed schema/夹具/错误码/文档；从真实 V7-14 debug_session 失败步骤（原生 NF-DBG-007 缺失槽）
只读提取 failed_step/class/missing/expected/actual + 当时 inputs/params/slots 快照（digest 可复算）；
分类 missing_input/invalid_schema/invalid_input/timeout/unknown 只依据记录（无证据→unknown 不编造）；
suggestions 基于真实 code/path（补槽 edit 命令、按记录 path 期望修正、超时重试/缩小、unknown 只读+候选重试）；
retry 只生成命令不自动执行/不改源；copy_text human 与 JSON parity；object_refs 实际解析到 session/step/error/inputs/
params/slot_values/history；来源被改→stale 004、诊断被改/重签→tamper 003 零写不自动修复；CLI human/json/--copy/退出码；
确定性、引擎 15 轮与 CLI 主流程性能、既有 help/schema 计数回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import debug_session as dbg  # noqa: E402
from nf_app import failure_diagnosis as fd  # noqa: E402
from nf_app.canonical import canonical_bytes, digest  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-21_FAILURE_DIAGNOSIS_TOP_BENCHMARK.md"
FD_SCHEMA_DIR = SCHEMA_DIR / "failure-diagnosis"
FX = REPO / "app" / "fixtures" / "failure-diagnosis"
FX_PLAN = FX / "root" / "plan.json"
SCHEMA_FILES = ["nf-failure-diagnosis.schema.json", "nf-failure-diagnosis-create.schema.json",
                "nf-failure-diagnosis-show.schema.json", "nf-failure-diagnosis-verify.schema.json",
                "nf-failure-diagnosis-list.schema.json"]
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
FD_CODES = {"NF-FD-001": 1, "NF-FD-002": 1, "NF-FD-003": 3, "NF-FD-004": 3, "NF-FD-005": 2, "NF-FD-006": 3}
SID = "dbg_fd-e2e"
CHECK_KEYS = ["schema", "diagnosis_digest", "id", "source_digest", "source_diagnosable", "rederived",
              "copy_text", "context_snapshot", "suggestions", "retry", "object_refs"]


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("failure-diagnose", "--root", str(root)) if human else ("--json", "failure-diagnose", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200], res.stdout[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _schema(name: str, obj) -> None:
    Draft202012Validator(_read(FD_SCHEMA_DIR / name)).validate(obj)


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    root.mkdir(parents=True)
    shutil.copyfile(FX_PLAN, root / "plan.json")
    return root


def _state(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = "DIR" if p.is_dir() else _sha(p)
    return out


def _session_path(root: Path, sid: str = SID) -> Path:
    return root / "debug-sessions" / (sid + ".json")


def _diag_path(root: Path, fid: str) -> Path:
    return root / "failure-diagnoses" / (fid + ".json")


def _dump(path: Path, obj) -> None:
    path.write_bytes(canonical_bytes(obj))


def _resign(session: dict) -> dict:
    session["debug_digest"] = digest({k: v for k, v in session.items() if k != "debug_digest"})
    return session


def _failed(root: Path, sid: str = SID, inputs=None) -> dict:
    """在 tmp root 里真实走 V7-14：start(inputs) + step → NF-DBG-007 持久化 failed 步骤。"""
    if inputs is None:
        inputs = {}
    dbg.start_session(root, root / "plan.json", inputs=inputs, session_id=sid, confirm=True)
    with pytest.raises(AppError) as ei:
        dbg.step_session(root, sid, confirm=True)
    assert ei.value.code == "NF-DBG-007"
    return _read(_session_path(root, sid))


def _mutate_failed(root: Path, sid: str, *, error: dict, clear_missing: bool = True) -> dict:
    """合法修改一条 failed debug 会话的 error（并按需清 missing/绑定槽）后重签 debug_digest，用于分类夹具。"""
    p = _session_path(root, sid)
    s = _read(p)
    st = s["steps"][0]
    assert st["status"] == "failed" and st["error"]["code"] == "NF-DBG-007"
    st["error"] = error
    if clear_missing and st["inputs"].get("missing"):
        st["inputs"]["missing"] = []
        if "SLT-01" in st["inputs"].get("resolved", {}):
            cell = st["inputs"]["resolved"]["SLT-01"]
            cell["bound"] = True
            cell["value"] = "示例输入"
            cell["source"] = "input"
            cell["value_digest"] = digest("示例输入")
        st["inputs_digest"] = digest(st["inputs"])
        sc = s["slot_values"]["SLT-01"]
        sc["bound"] = True
        sc["value"] = "示例输入"
        sc["source"] = "edit"
        sc["value_digest"] = digest("示例输入")
        h = [x for x in s["history"] if x.get("step_index") == 0 and x.get("to_status") == "failed"][-1]
        h["error"] = copy.deepcopy(error)
        h["inputs_digest"] = st["inputs_digest"]
    else:
        h = [x for x in s["history"] if x.get("step_index") == 0 and x.get("to_status") == "failed"][-1]
        h["error"] = copy.deepcopy(error)
    _resign(s)
    _dump(p, s)
    return s


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


def _diag(root: Path, sid: str = SID, *, human: bool = False):
    return _cli(root, "diagnose", "--session", sid, human=human)


# --------------------------------------------------------------------------- Q01

def test_q01_schemas_fixture_help_codes_and_docs():
    assert sorted(p.name for p in FD_SCHEMA_DIR.glob("*.schema.json")) == sorted(SCHEMA_FILES)
    for name in SCHEMA_FILES:
        doc = _read(FD_SCHEMA_DIR / name)
        Draft202012Validator.check_schema(doc)
        assert doc.get("additionalProperties") is False and doc.get("type") == "object", name
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数
    main = _read(FD_SCHEMA_DIR / "nf-failure-diagnosis.schema.json")
    assert main["properties"]["schema"] == {"const": "nf-failure-diagnosis/1"}
    assert main["properties"]["failure"]["$ref"] == "#/$defs/failure"
    assert main["$defs"]["failure"]["properties"]["class"]["enum"] == [
        "missing_input", "invalid_schema", "invalid_input", "timeout", "unknown"]
    req = set(main["required"])
    assert req == {"schema", "id", "source", "failed_step", "failure", "context", "suggestions",
                   "object_refs", "copy_text", "retry", "diagnosis_digest"}
    for key in ("source", "failed_step", "failure", "context", "suggestion", "object_ref", "retry"):
        assert main["$defs"][key]["additionalProperties"] is False, key
    assert main["$defs"]["suggestion"]["properties"]["available"]["type"] == "boolean"

    for code, exit_code in FD_CODES.items():
        assert code in CODES, code
        assert CODES[code]["exit"] == exit_code and CODES[code]["severity"] == "error"
        assert CODES[code]["message"].strip() and CODES[code]["fix"].strip()

    # fixture 是真实 nf-assembly-plan/2（与 V7-14 demo 计划同一份；未改旧夹具）
    plan = _read(FX_PLAN)
    assert plan["schema"] == "nf-assembly-plan/2" and [s["id"] for s in plan["steps"]] == ["S01", "S02", "S03"]
    assert dbg._plan_semantic_issues(plan) == []
    assert FX_PLAN.read_bytes() == (REPO / "app" / "fixtures" / "debug-session" / "valid" / "plan-debug-demo.json").read_bytes()

    before = _state(FX)
    res = run_cli("failure-diagnose", "--help")
    assert res.returncode == 0 and "failure-diagnose" in res.stdout
    for sub in ("diagnose", "show", "list", "verify"):
        assert sub in res.stdout
        r = run_cli("failure-diagnose", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout
    assert _state(FX) == before

    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 83." in cli_md and "failure-diagnose" in cli_md and "nf-failure-diagnosis/1" in cli_md
    assert "NF-FD-003" in cli_md and "NF-FD-004" in cli_md and "test_v7_21_e2e.py" in cli_md
    plan_doc = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "nf-failure-diagnosis/1" in plan_doc and "test_v7_21_e2e.py" in plan_doc


# --------------------------------------------------------------------------- Q02

def test_q02_diagnose_real_missing_slot_new_file_only_source_untouched_idempotent(tmp_path):
    root = _fresh(tmp_path)
    s = _failed(root)
    sid = s["id"]
    assert s["steps"][0]["status"] == "failed" and s["steps"][0]["error"]["code"] == "NF-DBG-007"
    before = _state(root)
    root2 = tmp_path / "root_copy"
    shutil.copytree(root, root2)

    res = _ok(_diag(root, sid))
    _schema("nf-failure-diagnosis-create.schema.json", res)
    rec = res["diagnosis"]
    _schema("nf-failure-diagnosis.schema.json", rec)
    fid = res["id"]
    assert re.fullmatch(r"fd_[0-9a-f]{16}", fid)
    assert res["already"] is False and res["written"] is True and res["changed"] is True
    assert res["path"] == "failure-diagnoses/%s.json" % fid and res["diagnosis_digest"] == rec["diagnosis_digest"]
    assert rec["schema"] == "nf-failure-diagnosis/1" and rec["id"] == fid
    assert rec["diagnosis_digest"] == digest({k: v for k, v in rec.items() if k != "diagnosis_digest"})

    after = _state(root)
    added = {k: v for k, v in after.items() if k not in before}
    assert set(added) == {"failure-diagnoses", "failure-diagnoses/%s.json" % fid}, added
    assert {k: v for k, v in after.items() if k in before} == before
    assert _sha(_session_path(root, sid)) == before["debug-sessions/%s.json" % sid]

    assert rec["source"] == {"kind": "debug_session", "id": sid, "path": "debug-sessions/%s.json" % sid,
                             "digest": _sha(_session_path(root, sid)), "session_digest": s["debug_digest"],
                             "revision": s["revision"]}
    assert rec["failed_step"] == {"id": "S01", "index": 0, "name": s["steps"][0]["name"], "attempt": 1}
    f = rec["failure"]
    assert f["code"] == "NF-DBG-007" and f["message"] == s["steps"][0]["error"]["message"]
    assert f["fix"] == s["steps"][0]["error"]["fix"]
    assert f["class"] == "missing_input" and f["missing"] == ["SLT-01"]
    assert f["expected"] == "bound:SLT-01" and f["actual"] == "unbound:SLT-01" and f["path"] is None
    assert "SLT-01" in f["class_basis"]
    ctx = rec["context"]
    assert ctx["inputs"] == s["steps"][0]["inputs"] and ctx["params"] == s["steps"][0]["params"]
    assert ctx["inputs_digest"] == s["steps"][0]["inputs_digest"] == digest(s["steps"][0]["inputs"])
    assert ctx["params_digest"] == digest(s["steps"][0]["params"])
    assert ctx["slots_digest"] == digest(s["slot_values"])
    assert ctx["missing_slots"] == ["SLT-01"]
    assert set(ctx["slots"]) == {"SLT-01", "SLT-02", "SLT-03", "SLT-04"}
    assert ctx["slots"]["SLT-01"] == {"bound": False, "value": None, "source": "unbound", "from_step": None,
                                      "from_output": None, "value_digest": None}

    # 幂等：同源重复 diagnose 不重写
    path = _diag_path(root, fid)
    first_sha = _sha(path)
    again = _ok(_diag(root, sid))
    assert again["id"] == fid and again["already"] is True and again["written"] is False and again["changed"] is False
    assert _sha(path) == first_sha and _state(root) == after

    # 两份相同来源副本诊断字节完全一致（内容寻址确定性）
    res2 = _ok(_diag(root2, sid))
    assert res2["id"] == fid and res2["diagnosis_digest"] == res["diagnosis_digest"]
    assert _diag_path(root2, fid).read_bytes() == path.read_bytes()


# --------------------------------------------------------------------------- Q03

def test_q03_missing_input_classification_suggestions_and_no_auto_retry(tmp_path):
    root = _fresh(tmp_path)
    s = _failed(root)
    sid = s["id"]
    rec = _ok(_diag(root, sid))["diagnosis"]
    f = rec["failure"]
    assert f["class"] == "missing_input" and f["missing"] == ["SLT-01"] and f["path"] is None
    sug = rec["suggestions"]
    assert [x["id"] for x in sug] == ["s%d" % (i + 1) for i in range(len(sug))]
    first = sug[0]
    assert first["kind"] == "provide_slot" and first["available"] is True
    assert "SLT-01" in first["title"] and "SLT-01" in first["description"]
    assert first["command"] == "nf debug-session edit %s --at S01 --slot SLT-01=<JSON 值> --confirm" % sid
    assert first["why"] and "不编造" in first["why"]
    inspect_s = [x for x in sug if x["kind"] == "inspect"]
    assert inspect_s and inspect_s[0]["command"] == "nf --json debug-session show %s" % sid and inspect_s[0]["available"]
    assert rec["retry"]["available"] is False and rec["retry"]["command"] is None
    assert "确定性" in rec["retry"]["reason"] and "SLT-01" in first["description"]
    for x in sug:
        assert set(x) == {"id", "kind", "title", "description", "command", "available", "why"}
        _schema("nf-failure-diagnosis.schema.json", rec)

    # 纯函数分类：missing 列表优先；无误导 expected/actual
    pure = fd.classify_failure(s["steps"][0])
    assert pure["class"] == "missing_input" and pure["missing"] == ["SLT-01"]

    # 诊断只生成命令：不执行 edit/retry，源会话 revision/attempt/槽位均不变
    assert _read(_session_path(root, sid)) == s
    sh = _ok(_cli(root, "show", rec["id"]))
    assert sh["diagnosis"] == rec and _read(_session_path(root, sid)) == s
    assert not list((root / "debug-sessions").glob("*.lock"))


# --------------------------------------------------------------------------- Q04

def test_q04_invalid_schema_and_invalid_input_path_expected_actual(tmp_path):
    root = _fresh(tmp_path)
    _failed(root)
    err_schema = {"code": "NF-DBG-090", "fix": "按 schema 修正 params.tone 后重走",
                  "message": "步骤 S01 参数 schema 校验失败：字段 $.params.tone 期望 string，实际 integer"}
    _mutate_failed(root, SID, error=err_schema)
    r = _ok(_diag(root, SID))["diagnosis"]
    f = r["failure"]
    assert f["code"] == "NF-DBG-090" and f["class"] == "invalid_schema"
    assert f["path"] == "$.params.tone" and f["expected"] == "string" and f["actual"] == "integer"
    assert f["missing"] == [] and "schema" in f["class_basis"]
    sug = r["suggestions"]
    s1 = sug[0]
    assert s1["kind"] == "fix_schema" and s1["available"] is True
    assert "$.params.tone" in s1["title"] and "string" in s1["description"] and "integer" in s1["description"]
    assert s1["command"] == "nf debug-session edit %s --at S01 --params '<修正后的 JSON 参数>' --confirm" % SID
    assert s1["why"] and "error.message" in s1["why"]
    assert r["retry"]["available"] is False and r["retry"]["command"] is None
    assert all(x["kind"] != "retry" for x in sug)

    root2 = _fresh(tmp_path, "root2")
    _failed(root2)
    err_input = {"code": "NF-DBG-091", "fix": "给 SLT-01 非空字符串",
                 "message": "步骤 S01 输入值非法：字段 $.slot_values.SLT-01 期望 非空字符串，实际 空字符串（invalid input）"}
    _mutate_failed(root2, SID, error=err_input)
    r2 = _ok(_diag(root2, SID))["diagnosis"]
    f2 = r2["failure"]
    assert f2["class"] == "invalid_input" and f2["path"] == "$.slot_values.SLT-01"
    assert f2["expected"] == "非空字符串" and f2["actual"] == "空字符串"
    s2 = r2["suggestions"][0]
    assert s2["kind"] == "fix_input" and s2["available"] is True
    assert "--slot <SLT 槽位>=<JSON 值>" in s2["command"] and "--at S01" in s2["command"]
    assert r2["retry"]["available"] is False

    # 记录未给 path/期望 → 不编造，fix 建议不可用并说明
    root3 = _fresh(tmp_path, "root3")
    _failed(root3)
    _mutate_failed(root3, SID, error={"code": "NF-DBG-093", "fix": "人工复核", "message": "步骤 S01 schema 不符"})
    r3 = _ok(_diag(root3, SID))["diagnosis"]
    assert r3["failure"]["class"] == "invalid_schema"
    assert r3["failure"]["path"] is None and r3["failure"]["expected"] is None and r3["failure"]["actual"] is None
    s3 = r3["suggestions"][0]
    assert s3["kind"] == "fix_schema" and s3["available"] is False and s3["command"] is None
    assert "未给出可定位的字段路径" in s3["why"]


# --------------------------------------------------------------------------- Q05

def test_q05_timeout_classification_retry_command_and_reduce_scope(tmp_path):
    root = _fresh(tmp_path)
    _failed(root)
    err = {"code": "NF-DBG-092", "fix": "缩小输入或重试",
           "message": "步骤 S01 执行超时（timeout）：超过 30s 未返回"}
    s = _mutate_failed(root, SID, error=err)
    before_sha = _sha(_session_path(root, SID))
    res = _ok(_diag(root, SID))
    rec = res["diagnosis"]
    f = rec["failure"]
    assert f["class"] == "timeout" and f["missing"] == []
    assert f["expected"] is None and f["actual"] is None and f["path"] is None
    rt = rec["retry"]
    assert rt["available"] is True and rt["command"] == "nf debug-session step %s --confirm" % SID
    assert "超时" in rt["reason"] and "未自动执行" in rt["reason"]
    kinds = [x["kind"] for x in rec["suggestions"]]
    assert kinds == ["retry", "reduce_scope", "inspect"]
    assert rec["suggestions"][0]["command"] == rt["command"] and rec["suggestions"][0]["available"] is True
    red = rec["suggestions"][1]
    assert red["available"] is True and "--at S01 --params" in red["command"] and "--confirm" in red["command"]
    assert "不能确证" in red["why"] or "无法确证" in red["why"]
    assert "timeout" in f["class_basis"]

    # 只生成命令：retry 不自动执行；源会话字节/revision/attempt 不变
    assert _sha(_session_path(root, SID)) == before_sha
    assert _read(_session_path(root, SID)) == s
    assert _ok(_cli(root, "verify", rec["id"]))["verified"] is True
    assert _sha(_session_path(root, SID)) == before_sha

    # 会话被 abort 后：class 仍 timeout，retry 不可用且给原因（旧诊断 stale 004，新诊断新 id）
    dbg.abort_session(root, SID, confirm=True)
    _err(_cli(root, "verify", rec["id"]), "NF-FD-004")
    rec2 = _ok(_diag(root, SID))["diagnosis"]
    assert rec2["id"] != rec["id"]
    assert rec2["failure"]["class"] == "timeout"
    assert rec2["retry"]["available"] is False and rec2["retry"]["command"] is None
    assert "aborted" in rec2["retry"]["reason"]
    assert all(x["available"] is False for x in rec2["suggestions"] if x["kind"] in ("retry", "reduce_scope"))
    assert _read(_diag_path(root, rec["id"])) == rec


# --------------------------------------------------------------------------- Q06

def test_q06_unknown_class_no_fabricated_cause(tmp_path):
    root = _fresh(tmp_path)
    _failed(root)
    err = {"code": "NF-DBG-099", "fix": "查看原始日志后人工判断", "message": "步骤 S01 执行失败"}
    s = _mutate_failed(root, SID, error=err)
    rec = _ok(_diag(root, SID))["diagnosis"]
    f = rec["failure"]
    assert f["code"] == "NF-DBG-099" and f["class"] == "unknown"
    assert f["missing"] == [] and f["expected"] is None and f["actual"] is None and f["path"] is None
    assert "不能确证" in f["class_basis"] and "unknown" in f["class_basis"]
    kinds = [x["kind"] for x in rec["suggestions"]]
    assert kinds == ["inspect", "retry"]
    assert all(x["kind"] not in ("fix_schema", "fix_input", "provide_slot", "reduce_scope") for x in rec["suggestions"])
    ins = rec["suggestions"][0]
    assert ins["kind"] == "inspect" and ins["available"] is True and ins["command"] == "nf --json debug-session show %s" % SID
    assert "不编造" in ins["description"] and "unknown" in ins["description"]
    rt = rec["retry"]
    assert rt["available"] is True and rt["command"] == "nf debug-session step %s --confirm" % SID
    assert "unknown" in rt["reason"] and "不保证成功" in rt["reason"] and "未自动执行" in rt["reason"]
    assert rec["suggestions"][1]["command"] == rt["command"]
    assert _read(_session_path(root, SID)) == s

    # 纯函数：没有任何可确证特征的消息不强行分类
    for msg in ("步骤 S01 执行失败", "步骤 S01 返回了意外的结果"):
        c = fd.classify_failure({"error": {"code": "NF-DBG-099", "message": msg}, "inputs": {"missing": []}})
        assert c["class"] == "unknown" and c["expected"] is None and c["actual"] is None and c["path"] is None
    # 只有真实 timeout/schema/invalid 字样才分类
    assert fd.classify_failure({"error": {"code": "NF-X-001", "message": "request timed out"}, "inputs": {"missing": []}})["class"] == "timeout"
    assert fd.classify_failure({"error": {"code": "NF-X-001", "message": "schema mismatch at $.a expected integer actual string"}, "inputs": {"missing": []}})["class"] == "invalid_schema"
    assert fd.classify_failure({"error": {"code": "NF-X-001", "message": "非法参数值"}, "inputs": {"missing": []}})["class"] == "invalid_input"


# --------------------------------------------------------------------------- Q07

def test_q07_context_snapshot_at_later_failed_step(tmp_path):
    root = _fresh(tmp_path)
    dbg.start_session(root, root / "plan.json", inputs={"SLT-01": "已有输入"}, session_id=SID, confirm=True)
    dbg.step_session(root, SID, confirm=True)                       # S01 done → SLT-02 绑定 artifact
    dbg.skip_session(root, SID, reason="先跳过 S02", confirm=True)  # S02 skipped → SLT-03 仍未绑定
    with pytest.raises(AppError) as ei:
        dbg.step_session(root, SID, confirm=True)                  # S03 failed NF-DBG-007 missing SLT-03
    assert ei.value.code == "NF-DBG-007"
    s = _read(_session_path(root, SID))
    src_sha = _sha(_session_path(root, SID))
    rec = _ok(_diag(root, SID))["diagnosis"]
    _schema("nf-failure-diagnosis.schema.json", rec)
    assert rec["failed_step"] == {"id": "S03", "index": 2, "name": s["steps"][2]["name"], "attempt": 1}
    f = rec["failure"]
    assert f["class"] == "missing_input" and f["missing"] == ["SLT-03"]
    assert "S03" in f["message"] and f["code"] == "NF-DBG-007"
    ctx = rec["context"]
    assert ctx["inputs"] == s["steps"][2]["inputs"] and ctx["inputs"]["missing"] == ["SLT-03"]
    assert ctx["inputs_digest"] == s["steps"][2]["inputs_digest"]
    assert ctx["params"] == {"format": "md"} and ctx["params_digest"] == digest({"format": "md"})
    slots = ctx["slots"]
    assert slots["SLT-01"] == {"bound": True, "value": "已有输入", "source": "input", "from_step": None,
                               "from_output": None, "value_digest": digest("已有输入")}
    assert slots["SLT-02"]["bound"] is True and slots["SLT-02"]["source"] == "step" and slots["SLT-02"]["from_step"] == "S01"
    assert slots["SLT-03"]["bound"] is False and slots["SLT-03"]["value"] is None and slots["SLT-03"]["value_digest"] is None
    assert slots["SLT-04"]["bound"] is False
    assert ctx["slots_digest"] == digest(s["slot_values"])
    assert [r["pointer"] for r in rec["object_refs"]] == [
        "", "/steps/2", "/steps/2/error", "/steps/2/inputs", "/steps/2/params", "/slot_values",
        "/slot_values/SLT-03", "/history/%d" % (len(s["history"]) - 1)]
    ct = rec["copy_text"]
    for needle in ("S03", "SLT-03", '{"format": "md"}', "已有输入", "--at S03 --slot SLT-03=", "index=2"):
        assert needle in ct, needle
    sug = rec["suggestions"][0]
    assert sug["kind"] == "provide_slot" and "SLT-03" in sug["title"] and "--at S03 --slot SLT-03=<JSON 值>" in sug["command"]
    assert rec["retry"]["available"] is False
    assert _sha(_session_path(root, SID)) == src_sha


# --------------------------------------------------------------------------- Q08

def test_q08_object_refs_resolve_to_real_session_objects(tmp_path):
    root = _fresh(tmp_path)
    s = _failed(root)
    sb = _session_path(root, SID).read_bytes()
    rec = _ok(_diag(root, SID))["diagnosis"]
    refs = rec["object_refs"]
    assert len(refs) == 8
    for r in refs:
        assert set(r) == {"label", "ref", "path", "pointer"}
        assert r["path"] == "debug-sessions/%s.json" % SID
        assert r["ref"] == "debug_session:%s#%s" % (SID, r["pointer"])
        assert fd.resolve_object_ref(root, r["ref"]) is not None, r
    by_ptr = {r["pointer"]: r for r in refs}
    assert fd.resolve_object_ref(root, by_ptr[""]["ref"]) == s
    assert fd.resolve_object_ref(root, by_ptr["/steps/0"]["ref"]) == s["steps"][0]
    assert fd.resolve_object_ref(root, by_ptr["/steps/0/error"]["ref"]) == s["steps"][0]["error"]
    assert fd.resolve_object_ref(root, by_ptr["/steps/0/inputs"]["ref"]) == s["steps"][0]["inputs"]
    assert fd.resolve_object_ref(root, by_ptr["/steps/0/params"]["ref"]) == s["steps"][0]["params"]
    assert fd.resolve_object_ref(root, by_ptr["/slot_values"]["ref"]) == s["slot_values"]
    assert fd.resolve_object_ref(root, by_ptr["/slot_values/SLT-01"]["ref"]) == s["slot_values"]["SLT-01"]
    hist_ptr = [p for p in by_ptr if p.startswith("/history/")][0]
    hist = fd.resolve_object_ref(root, by_ptr[hist_ptr]["ref"])
    assert hist["to_status"] == "failed" and hist["error"]["code"] == "NF-DBG-007" and hist["step_id"] == "S01"
    # 负例：坏 pointer / 不存在 session / 非本协议 ref → None（不假装可定位）
    assert fd.resolve_object_ref(root, "debug_session:%s#/steps/99" % SID) is None
    assert fd.resolve_object_ref(root, "debug_session:%s#/steps/0/nope" % SID) is None
    assert fd.resolve_object_ref(root, "debug_session:dbg_not-here#/steps/0") is None
    assert fd.resolve_object_ref(root, "other:%s#/steps/0" % SID) is None
    assert fd.resolve_object_ref(root, "debug_session:%s" % SID) is None
    # 篡改 object_ref pointer 并重签 → verify 拒绝 003，不自动修复
    p = _diag_path(root, rec["id"])
    orig = p.read_bytes()
    bad = copy.deepcopy(rec)
    bad["object_refs"][1]["pointer"] = "/steps/99"
    bad["object_refs"][1]["ref"] = "debug_session:%s#/steps/99" % SID
    bad["diagnosis_digest"] = digest({k: v for k, v in bad.items() if k != "diagnosis_digest"})
    _dump(p, bad)
    _err(_cli(root, "verify", rec["id"]), "NF-FD-003")
    p.write_bytes(orig)
    assert _ok(_cli(root, "verify", rec["id"]))["verified"] is True


# --------------------------------------------------------------------------- Q09

def test_q09_copy_text_parity_human_copy_and_content(tmp_path):
    root = _fresh(tmp_path)
    _failed(root)
    res = _ok(_diag(root, SID))
    rec = res["diagnosis"]
    ct = rec["copy_text"]
    assert ct == fd.render_copy_text(rec)
    for needle in ("【失败诊断】", "nf-failure-diagnosis/1", "来源: debug_session dbg_fd-e2e",
                   "失败步骤: S01（index=0，第 1 步）", "[missing_input] NF-DBG-007", "缺失: SLT-01",
                   "当时输入快照", "当时参数 params", '"tone": "冷静"', "当时槽位 slots", "SLT-01=unbound",
                   "建议:", "[provide_slot] 补绑输入槽 SLT-01",
                   "nf debug-session edit dbg_fd-e2e --at S01 --slot SLT-01=<JSON 值> --confirm",
                   "重试: 不可用", "对象定位:", "debug_session:dbg_fd-e2e#/steps/0/error",
                   "debug-sessions/dbg_fd-e2e.json#/steps/0/inputs"):
        assert needle in ct, needle
    assert "\n" in ct and len(ct.splitlines()) >= 20

    # human --copy 与 JSON copy_text 完全同源
    cp = _cli(root, "diagnose", "--session", SID, "--copy", human=True)
    assert cp.returncode == 0 and _norm(cp.stdout) == _norm(ct)
    r = run_cli("failure-diagnose", "--root", str(root), "show", rec["id"], "--copy")
    assert r.returncode == 0 and _norm(r.stdout) == _norm(ct)
    shown = _ok(_cli(root, "show", rec["id"]))
    assert shown["copy_text"] == ct and shown["diagnosis"]["copy_text"] == ct
    human = _cli(root, "diagnose", "--session", SID, human=True)
    assert human.returncode == 0 and _norm(ct) in _norm(human.stdout)
    for label in ("失败步骤:", "错因:", "缺失:", "当时输入快照", "当时参数", "当时槽位", "建议:", "重试:", "对象定位:"):
        assert label in human.stdout, label
    # show human 也带同一文本
    hs = run_cli("failure-diagnose", "--root", str(root), "show", rec["id"])
    assert hs.returncode == 0 and _norm(ct) in _norm(hs.stdout)


# --------------------------------------------------------------------------- Q10

def test_q10_non_failed_and_bad_source_rejected_zero_write(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    # 只有 pending 的 active 会话（非失败）→ 002，且不建 failure-diagnoses/
    dbg.start_session(root, root / "plan.json", inputs={}, session_id=SID, confirm=True)
    _err(_diag(root, SID), "NF-FD-002")
    assert not (root / "failure-diagnoses").exists()
    assert _state(root) == {**before, "debug-sessions": "DIR", "debug-sessions/%s.json" % SID: _sha(_session_path(root, SID))}
    # 已完成会话 → 002
    dbg.edit_session(root, SID, at="S01", slots={"SLT-01": "补好的输入"}, confirm=True)
    for _ in range(2):
        dbg.step_session(root, SID, confirm=True)
    assert _read(_session_path(root, SID))["status"] == "completed"
    _err(_diag(root, SID), "NF-FD-002")
    assert not (root / "failure-diagnoses").exists()
    # 不存在 / 非法 id / 不存在诊断 id
    _err(_diag(root, "dbg_not-there"), "NF-FD-005")
    _err(_diag(root, "not a dbg id"), "NF-FD-001")
    _err(_cli(root, "show", "fd_0000000000000000"), "NF-FD-005")
    _err(_cli(root, "show", "nope"), "NF-FD-005")
    _err(_cli(root, "verify", "fd_0000000000000000"), "NF-FD-005")
    assert not (root / "failure-diagnoses").exists()

    # 坏源：坏 JSON → 003；改字段未重签 → 003；源计划变 → 004；均零写
    root2 = _fresh(tmp_path, "root2")
    _failed(root2, SID)
    raw = _session_path(root2, SID).read_bytes()
    _session_path(root2, SID).write_bytes(b'{"schema": "nf-debug-session/1", ')
    _err(_diag(root2, SID), "NF-FD-003")
    _session_path(root2, SID).write_bytes(raw.replace(b'"name": "mod-outline"', b'"name": "tampered-name"'))
    _err(_diag(root2, SID), "NF-FD-003")
    _session_path(root2, SID).write_bytes(raw)
    plan_p = root2 / "plan.json"
    plan = _read(plan_p)
    plan["settings"]["seed"] = 43
    _dump(plan_p, plan)
    _err(_diag(root2, SID), "NF-FD-004")
    plan_p.write_bytes(FX_PLAN.read_bytes())
    assert not (root2 / "failure-diagnoses").exists()
    assert _ok(_diag(root2, SID))["written"] is True


# --------------------------------------------------------------------------- Q11

def test_q11_stale_source_and_tampered_diagnosis_fail_closed_zero_write(tmp_path):
    root = _fresh(tmp_path)
    _failed(root)
    res = _ok(_diag(root, SID))
    fid, rec = res["id"], res["diagnosis"]
    dpath = _diag_path(root, fid)
    dbytes = dpath.read_bytes()
    src_bytes = _session_path(root, SID).read_bytes()

    # (1) 源会话合法前进（重试 attempt=2 仍 failed）→ 旧诊断 stale 004
    with pytest.raises(AppError) as ei:
        dbg.step_session(root, SID, confirm=True)
    assert ei.value.code == "NF-DBG-007" and ei.value.result["session"]["revision"] == 3
    _err(_cli(root, "show", fid), "NF-FD-004")
    _err(_cli(root, "verify", fid), "NF-FD-004")
    lst = _ok(_cli(root, "list"))
    _schema("nf-failure-diagnosis-list.schema.json", lst)
    assert lst["count"] == 0 and lst["invalid_count"] == 1
    assert lst["invalid"] == [{"path": "failure-diagnoses/%s.json" % fid, "code": "NF-FD-004",
                               "reason": lst["invalid"][0]["reason"]}]
    assert dpath.read_bytes() == dbytes
    # 重新 diagnose 新失败态 → 新 id（新 attempt），旧诊断原样保留为 stale
    new = _ok(_diag(root, SID))
    assert new["id"] != fid and new["diagnosis"]["failed_step"]["attempt"] == 2
    nid = new["id"]
    src2 = _session_path(root, SID).read_bytes()
    _err(_cli(root, "verify", fid), "NF-FD-004")
    assert _ok(_cli(root, "verify", nid))["verified"] is True
    lst = _ok(_cli(root, "list"))
    assert lst["count"] == 1 and lst["invalid_count"] == 1 and lst["diagnoses"][0]["id"] == nid
    assert dpath.read_bytes() == dbytes

    # (2) 篡改诊断（未重签）→ 003；重签后与来源重算不一致 → 003；零写且不自动修复
    rec2 = new["diagnosis"]
    ndpath = _diag_path(root, nid)
    nbytes = ndpath.read_bytes()
    variants = []
    v = copy.deepcopy(rec2); v["failure"]["class"] = "unknown"; variants.append(("class-nosign", v, False))
    v = copy.deepcopy(rec2); v["copy_text"] = "伪造的文本"; variants.append(("copytext-sign", v, True))
    v = copy.deepcopy(rec2); v["context"]["params"]["tone"] = "伪造"; variants.append(("params-sign", v, True))
    v = copy.deepcopy(rec2); v["suggestions"][0]["command"] = "rm -rf /"; variants.append(("suggestion-sign", v, True))
    v = copy.deepcopy(rec2); v["retry"]["available"] = True; v["retry"]["command"] = "nf debug-session step %s --confirm" % SID
    variants.append(("retry-sign", v, True))
    v = copy.deepcopy(rec2); v["failure"]["class"] = "timeout"; variants.append(("class-sign", v, True))
    v = copy.deepcopy(rec2); v["extra"] = 1; variants.append(("extra-sign", v, True))
    for name, bad, sign in variants:
        if sign:
            bad["diagnosis_digest"] = digest({k: x for k, x in bad.items() if k != "diagnosis_digest"})
        _dump(ndpath, bad)
        _err(_cli(root, "verify", nid), "NF-FD-003")
        _err(_cli(root, "show", nid), "NF-FD-003")
        assert ndpath.read_bytes() != nbytes, name
    ndpath.write_bytes(nbytes)
    assert _ok(_cli(root, "verify", nid))["verified"] is True
    # 坏 JSON 诊断 → 003，list 进 invalid
    ndpath.write_bytes(b"{broken")
    _err(_cli(root, "verify", nid), "NF-FD-003")
    lst = _ok(_cli(root, "list"))
    assert any(x["code"] == "NF-FD-003" for x in lst["invalid"])
    ndpath.write_bytes(nbytes)
    # id 重签但非派生 → 003
    bad = copy.deepcopy(rec2)
    bad["id"] = "fd_" + "0" * 16
    bad["diagnosis_digest"] = digest({k: x for k, x in bad.items() if k != "diagnosis_digest"})
    _dump(ndpath, bad)
    _err(_cli(root, "verify", nid), "NF-FD-003")
    ndpath.write_bytes(nbytes)

    # (3) 来源被改（未重签）→ 先命中 stale 004；删除来源 → 004；恢复后 verify 通过
    _session_path(root, SID).write_bytes(src2.replace(b"mod-outline", b"changed-name"))
    _err(_cli(root, "show", nid), "NF-FD-004")
    _err(_cli(root, "verify", nid), "NF-FD-004")
    assert ndpath.read_bytes() == nbytes
    _session_path(root, SID).write_bytes(src2)
    assert _ok(_cli(root, "verify", nid))["verified"] is True
    saved = _session_path(root, SID).read_bytes()
    _session_path(root, SID).unlink()
    _err(_cli(root, "verify", nid), "NF-FD-004")
    _session_path(root, SID).write_bytes(saved)
    assert _ok(_cli(root, "verify", nid))["verified"] is True

    # (4) 来源计划 stale → 004；恢复后通过
    plan_p = root / "plan.json"
    plan = _read(plan_p)
    plan["settings"]["seed"] = 44
    _dump(plan_p, plan)
    _err(_cli(root, "verify", nid), "NF-FD-004")
    plan_p.write_bytes(FX_PLAN.read_bytes())
    assert _ok(_cli(root, "verify", nid))["verified"] is True


# --------------------------------------------------------------------------- Q12

def test_q12_verify_show_list_digests_and_checks(tmp_path):
    root = _fresh(tmp_path)
    _failed(root)
    res = _ok(_diag(root, SID))
    fid, rec = res["id"], res["diagnosis"]
    ver = _ok(_cli(root, "verify", fid))
    _schema("nf-failure-diagnosis-verify.schema.json", ver)
    assert ver["schema"] == "nf-failure-diagnosis-verify/1" and ver["id"] == fid
    assert ver["verified"] is True and ver["issues"] == []
    assert set(ver["checks"].keys()) == set(CHECK_KEYS) and all(v is True for v in ver["checks"].values())
    assert ver["diagnosis_digest"] == rec["diagnosis_digest"]
    assert ver["source_digest"] == rec["source"]["digest"] == _sha(_session_path(root, SID))
    assert ver["verify_digest"] == digest({k: v for k, v in ver.items() if k != "verify_digest"})
    assert re.fullmatch(r"[0-9a-f]{64}", ver["verify_digest"])

    show = _ok(_cli(root, "show", fid))
    _schema("nf-failure-diagnosis-show.schema.json", show)
    assert show["schema"] == "nf-failure-diagnosis-show/1" and show["id"] == fid
    assert show["diagnosis"] == rec and show["copy_text"] == rec["copy_text"]
    assert show["diagnosis_digest"] == rec["diagnosis_digest"]
    assert show["verify"]["verified"] is True and show["verify"]["verify_digest"] == ver["verify_digest"]
    assert show["verify"]["checks"] == ver["checks"]
    assert show["show_digest"] == digest({k: v for k, v in show.items() if k != "show_digest"})

    lst = _ok(_cli(root, "list"))
    _schema("nf-failure-diagnosis-list.schema.json", lst)
    assert lst["count"] == 1 and lst["invalid_count"] == 0 and lst["invalid"] == []
    row = lst["diagnoses"][0]
    assert row == {"id": fid, "source_kind": "debug_session", "source_id": SID,
                   "source_path": "debug-sessions/%s.json" % SID, "failed_step_id": "S01",
                   "failed_step_index": 0, "failure_class": "missing_input", "failure_code": "NF-DBG-007",
                   "retry_available": False, "suggestions_count": len(rec["suggestions"]),
                   "diagnosis_digest": rec["diagnosis_digest"]}
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    assert res["diagnosis_digest"] == rec["diagnosis_digest"] == digest({k: v for k, v in rec.items() if k != "diagnosis_digest"})
    # id 独立派生复算
    expect_id = "fd_" + digest({"source_id": SID, "source_digest": _sha(_session_path(root, SID)),
                                "step_id": "S01", "step_index": 0, "attempt": 1})[:16]
    assert fid == expect_id
    # 空 store：list 0/0 且不建目录
    empty = _fresh(tmp_path, "empty")
    e = _ok(_cli(empty, "list"))
    assert e["count"] == 0 and e["invalid_count"] == 0 and e["diagnoses"] == [] and e["invalid"] == []
    assert not (empty / "failure-diagnoses").exists()
    assert e["list_digest"] == digest({k: v for k, v in e.items() if k != "list_digest"})


# --------------------------------------------------------------------------- Q13

def test_q13_cli_human_json_root_position_and_error_envelopes(tmp_path):
    root = _fresh(tmp_path)
    _failed(root)
    # --root 放在子命令之后也可用
    r = run_cli("--json", "failure-diagnose", "diagnose", "--root", str(root), "--session", SID)
    res = _ok(r)
    fid = res["id"]
    # human 顶层（无 --json）输出可读诊断，不是只有状态栏一句
    h = _cli(root, "diagnose", "--session", SID, human=True)
    assert h.returncode == 0 and "【失败诊断】" in h.stdout and "失败步骤: S01" in h.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and fid in hl.stdout and "missing_input" in hl.stdout and "diagnoses=1" in hl.stdout
    hv = _cli(root, "verify", fid, human=True)
    assert hv.returncode == 0 and "verified=true" in hv.stdout and "checks:" in hv.stdout and "object_refs=true" in hv.stdout
    hs = run_cli("failure-diagnose", "--root", str(root), "show", fid)
    assert hs.returncode == 0 and "【失败诊断】" in hs.stdout and "show_digest=" in hs.stdout
    # 错误信封：code/message/fix 与登记 exit
    _err(_cli(root, "show", "fd_ffffffffffffffff"), "NF-FD-005")
    _err(_cli(root, "verify", "fd_zzzz"), "NF-FD-005")
    _err(_cli(root, "diagnose", "--session", "dbg_x"), "NF-FD-001")
    _err(_cli(root, "diagnose", "--session", "dbg_missing-session"), "NF-FD-005")
    # diagnose 缺 --session → CLI 用法错误（非 0，不写）
    bad = run_cli("--json", "failure-diagnose", "--root", str(root), "diagnose")
    assert bad.returncode != 0 and bad.envelope()["ok"] is False
    # 未知子命令
    unk = run_cli("failure-diagnose", "nope")
    assert unk.returncode != 0


# --------------------------------------------------------------------------- Q14

def test_q14_performance_determinism_and_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    _failed(root)
    root_copy = tmp_path / "copy"
    shutil.copytree(root, root_copy)  # 同一来源字节（含 source.path）副本
    t0 = time.perf_counter()
    a = _ok(_diag(root, SID))
    b = _ok(_diag(root_copy, SID))
    assert a["id"] == b["id"] and a["diagnosis_digest"] == b["diagnosis_digest"]
    assert _diag_path(root, a["id"]).read_bytes() == _diag_path(root_copy, a["id"]).read_bytes()
    fid = a["id"]
    # 引擎 15 轮 verify+show+list
    for _ in range(15):
        assert fd.verify_diagnosis(root, fid)["verified"] is True
        assert fd.show_diagnosis(root, fid)["id"] == fid
        assert fd.list_diagnoses(root)["count"] == 1
    perf_results.append(perf_gate.check_samples("v7_21_e2e.elapsed_t0.max", budget_ms=15000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))
    # CLI 主流程（diagnose/show/list/verify）性能
    t1 = time.perf_counter()
    c = _ok(_diag(root_copy, SID))
    assert c["already"] is True
    assert _ok(_cli(root_copy, "show", fid))["id"] == fid
    assert _ok(_cli(root_copy, "list"))["count"] == 1
    assert _ok(_cli(root_copy, "verify", fid))["verified"] is True
    perf_results.append(perf_gate.check_samples("v7_21_e2e.elapsed_t1.max", budget_ms=30000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    # 既有 help / 顶层 schema 计数不回归
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    for cmd in ("debug-session", "repair", "tbd-draft", "recipe-standoff", "run-replay"):
        rr = run_cli(cmd, "--help")
        assert rr.returncode == 0 and cmd in rr.stdout
    # 旧夹具未被改动
    assert FX_PLAN.read_bytes() == (REPO / "app" / "fixtures" / "debug-session" / "valid" / "plan-debug-demo.json").read_bytes()
    perf_gate.enforce(perf_results)
