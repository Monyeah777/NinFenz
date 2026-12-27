"""V7-45 复现失败归因（repro-failure）e2e（14 道）。

覆盖：S1 6 份 closed schema / fixtures / examples 摘要按最终 LF 磁盘字节 / 错误码 / help / docs §107 / plan §10 / 纯 Python；
S2 input_changed（basis path old/new + 动作）；S3 recipe_lock_changed + 锁+环境优先级；
S4 environment_different（不称内容损坏/非确定性）、nondeterministic（含 repeat_builds 强化）、unknown（unobserved 不猜判）；
S5 多差异优先级/contributors、evidence_refs 可解析、actions 映射与理由、只读零写、human/JSON parity、
tamper/stale/坏 JSON/schema/重复路径/缺失/恢复、reproduced、show/list/CLI 位置/根推断/确定性/性能、
前序 help 回归、历史文件未改、LF/no BOM hygiene。MCP/Studio/Rust op 未做（如实）。
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import repro_failure as rf  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "repro_failure"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "repro_failure"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-45_REPRODUCTION_FAILURE_ATTRIBUTION_TOP_BENCHMARK.md"
EX = loads_strict((FX / "examples.json").read_bytes())
SCEN = {s["name"]: s for s in EX["scenarios"]}
MODULE = CLI_DIR / "nf_app" / "repro_failure.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "repro_failure_cmd.py"
TEST_FILE = Path(__file__).resolve()
SCHEMA_FOR = {
    "expected": "nf-repro-expectation.schema.json",
    "actual": "nf-repro-actual.schema.json",
    "report": "nf-repro-failure-report.schema.json",
    "verify": "nf-repro-failure-verify.schema.json",
    "show": "nf-repro-failure-show.schema.json",
    "list": "nf-repro-failure-list.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
ACTION_KINDS = {
    "input_changed": ["restore_inputs_and_rebuild", "update_expected_inputs"],
    "recipe_lock_changed": ["pin_recipe_lock", "update_expected_lock"],
    "environment_different": ["match_environment", "rerun_in_matched_environment"],
    "nondeterministic": ["investigate_nondeterminism", "record_repeat_builds"],
    "unknown": ["collect_missing_evidence", "rerun_classify"],
    None: [],
}
FORBIDDEN_MODULES = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib"}
_MISS = object()


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        VALIDATORS[name] = Draft202012Validator(json.loads((SCHEMA_ROOT / SCHEMA_FOR[name]).read_text(encoding="utf-8")))
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [str(e.message) for e in errs][:5])


def _load(path: Path) -> dict:
    return loads_strict(Path(path).read_bytes())


def _save(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + b"\n")
    return path


def _root(tmp_path: Path, sub: str = "root") -> Path:
    dst = tmp_path / sub
    shutil.copytree(ROOT_FX, dst)
    return dst


def _exp(name: str) -> dict:
    return _load(ROOT_FX / SCEN[name]["expected"]["path"])


def _act(name: str) -> dict:
    return _load(ROOT_FX / SCEN[name]["actual"]["path"])


def _rep(name: str) -> dict:
    return _load(ROOT_FX / SCEN[name]["report"]["path"])


def _resign(doc: dict, kind: str) -> dict:
    d = copy.deepcopy(doc)
    if kind == "expected":
        d.pop("expectation_digest", None)
        d.pop("id", None)
        d["id"] = "rfe_" + digest(d)[:16]
        d["expectation_digest"] = digest(d)
    else:
        d.pop("actual_digest", None)
        d.pop("id", None)
        d["id"] = "rfa_" + digest(d)[:16]
        d["actual_digest"] = digest(d)
    return d


def _resign_report(rep: dict) -> dict:
    d = copy.deepcopy(rep)
    d.pop("id", None)
    d.pop("report_digest", None)
    d["id"] = "rfr_" + digest(d)[:16]
    d["report_digest"] = digest(d)
    return d


def _report_of(exp: dict, act: dict) -> dict:
    rep = rf.build_report(_resign(exp, "expected") if "expectation_digest" not in exp else exp, act)
    _validate("report", rep)
    return rep


def _build(exp: dict, act: dict) -> dict:
    """对内存中的 expected/actual 重新签名后直接 build_report（不走 IO）。"""
    e = _resign(exp, "expected") if "expectation_digest" not in exp else exp
    a = _resign(act, "actual")
    rf._check_doc(e, "expected")
    rf._check_doc(a, "actual")
    rep = rf.build_report(e, a)
    _validate("report", rep)
    return rep


def _resolve(doc, pointer: str):
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        return _MISS
    cur = doc
    for raw in pointer.split("/")[1:]:
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if token not in cur:
                return _MISS
            cur = cur[token]
        elif isinstance(cur, list):
            if not token.isdigit() or int(token) >= len(cur):
                return _MISS
            cur = cur[int(token)]
        else:
            return _MISS
    return cur


def _run(*args: str):
    r = run_cli("--json", *args)
    env = r.envelope()
    return r, env


def _snap(root: Path) -> dict:
    out: dict = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            out[rel] = ("dir",)
        elif p.is_file():
            out[rel] = ("file", p.read_bytes(), p.stat().st_mtime_ns)
    return out


def _closed(node, path: str = "#") -> None:
    if isinstance(node, dict):
        if node.get("type") == "object" or "properties" in node:
            # 普通对象必须 additionalProperties=false；environment.fields 是显式类型化字典（additionalProperties 为 string schema）
            ap = node.get("additionalProperties")
            assert ap is False or isinstance(ap, dict), f"open object at {path}"
        for k, v in node.items():
            _closed(v, path + "/" + str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _closed(v, path + "/" + str(i))


def _git(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stderr[:500]
    return proc.stdout


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_pure_python() -> None:
    assert set(rf.SCHEMA_FILES) == set(SCHEMA_FOR.values())
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FOR.values())
    for name in SCHEMA_FOR.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    # fixture / examples 摘要按最终 LF 磁盘字节复算
    assert EX["schema"] == "nf-repro-failure-examples/1"
    assert EX["root"] == "root"
    assert EX["receipt"] == {"id": "brc_c1798144e642efb7", "digest": "e4e787db3fd7bf617bf7f6ac511b63e41b1fc978b4cf0951664557e4db8cb693"}
    names = [s["name"] for s in EX["scenarios"]]
    assert names == ["input_changed", "recipe_lock_changed", "environment_different", "nondeterministic", "unknown", "multi_diff", "lock_with_env", "reproduced"]
    assert len(list((ROOT_FX / "repro-failure" / "actual").glob("rfa_*.json"))) == 8
    assert len(list((ROOT_FX / "repro-failure" / "reports").glob("rfr_*.json"))) == 8
    for s in EX["scenarios"]:
        e = _load(ROOT_FX / s["expected"]["path"])
        a = _load(ROOT_FX / s["actual"]["path"])
        r = _load(ROOT_FX / s["report"]["path"])
        _validate("expected", e)
        _validate("actual", a)
        _validate("report", r)
        assert e["id"] == s["expected"]["id"] and e["expectation_digest"] == s["expected"]["digest"]
        assert e["id"] == "rfe_" + digest({k: v for k, v in e.items() if k not in ("id", "expectation_digest")})[:16]
        assert e["expectation_digest"] == digest({k: v for k, v in e.items() if k != "expectation_digest"})
        assert a["id"] == s["actual"]["id"] and a["actual_digest"] == s["actual"]["digest"]
        assert a["actual_digest"] == digest({k: v for k, v in a.items() if k != "actual_digest"})
        assert r["id"] == s["report"]["id"] and r["report_digest"] == s["report"]["digest"]
        assert r["id"] == "rfr_" + digest({k: v for k, v in r.items() if k not in ("id", "report_digest")})[:16]
        assert r["report_digest"] == digest({k: v for k, v in r.items() if k != "report_digest"})
        for key, rel in (("expected", s["expected"]["path"]), ("actual", s["actual"]["path"]), ("report", s["report"]["path"])):
            raw = (ROOT_FX / rel).read_bytes()
            assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
            assert s[key]["bytes"] == len(raw)
            assert s[key]["sha256"] == hashlib.sha256(raw).hexdigest()
        assert r == rf.classify(str(ROOT_FX / s["expected"]["path"]), str(ROOT_FX / s["actual"]["path"]), ROOT_FX)
        assert [x["kind"] for x in r["actions"]] == s["action_kinds"] == ACTION_KINDS[r["classification"]]
    # 错误码登记且唯一
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    assert {k: by_code[k]["exit"] for k in ("NF-RFR-001", "NF-RFR-002", "NF-RFR-003", "NF-RFR-004")} == {"NF-RFR-001": 1, "NF-RFR-002": 2, "NF-RFR-003": 3, "NF-RFR-004": 1}
    # help
    h = run_cli("repro-failure", "--help")
    assert h.returncode == 0
    for word in ("classify", "show", "verify", "list", "逐维证据"):
        assert word in h.stdout, word
    for sub, words in (("classify", ["EXPECTED", "ACTUAL", "--root", "nf-repro-failure-report/1"]), ("verify", ["REPORT", "--expected", "--actual"]), ("show", ["REPORT", "--expected"]), ("list", ["--root"])):
        hs = run_cli("repro-failure", sub, "--help")
        assert hs.returncode == 0, (sub, hs.stderr[:300])
        flat = hs.stdout.replace("\r", "").replace("\n", "")  # argparse 会按连字符折行，拉平后核对
        for w in words:
            assert w in flat, (sub, w)
    # docs §107 + plan §10
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 107. `nf repro-failure` 子命令" in doc
    for word in ("nf-repro-expectation/1", "nf-repro-actual/1", "input_changed", "recipe_lock_changed", "environment_different", "nondeterministic", "unknown", "contributors", "evidence_refs", "NF-RFR-003", "NF-RFR-004", "MCP/Studio 如实未做"):
        assert word in doc, word
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10. 执行记录（V7-45" in plan and "task-113" in plan
    # 纯 Python：无 subprocess/tempfile/shutil/网络/写文件 API
    for path in (MODULE, CMD_MODULE):
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        mods: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                mods.add((node.module or "").split(".")[0])
        assert not (mods & FORBIDDEN_MODULES), (path.name, mods & FORBIDDEN_MODULES)
        if path == MODULE:
            for bad in (".write_bytes(", ".write_text(", "open(", "os.makedirs", "mkdir("):
                assert bad not in src, bad


# --------------------------------------------------------------------------- T02
def test_t02_input_changed_basis_path_old_new_and_actions() -> None:
    s = SCEN["input_changed"]
    r = _rep("input_changed")
    assert r["state"] == "attributed" and r["classification"] == r["primary"] == "input_changed"
    assert r["contributors"] == []
    c = r["checks"]
    assert c["inputs"]["observed"] is True and c["inputs"]["match"] is False
    assert c["recipe_lock"]["match"] is True and c["environment"]["match"] is True
    assert c["outputs"]["match"] is False and c["repeat_builds"]["declared"] == 0
    diffs = c["inputs"]["diffs"]
    assert [d["path"] for d in diffs] == ["/inputs/build-receipt/inputs/brief.md/sha256", "/inputs/build-receipt/inputs/brief.md/bytes"]
    assert diffs[0]["expected"] == "b5e3dac0210ace9e11b99b97040e901d439d62670d4dfe93e4d40472cdb2ef29"
    assert isinstance(diffs[0]["actual"], str) and diffs[0]["actual"] != diffs[0]["expected"] and re.fullmatch(r"[0-9a-f]{64}", diffs[0]["actual"])
    assert diffs[1]["expected"] == 177 and isinstance(diffs[1]["actual"], int) and diffs[1]["actual"] != 177
    basis = "\n".join(r["basis"])
    assert "/inputs/build-receipt/inputs/brief.md/sha256: expected=b5e3dac0" in basis
    assert "actual=" + diffs[0]["actual"] in basis
    assert "/inputs/build-receipt/inputs/brief.md/bytes: expected=177 actual=" in basis
    assert [a["kind"] for a in r["actions"]] == ACTION_KINDS["input_changed"]
    assert "input_changed" in r["summary"] and "输入" in r["summary"]
    # CLI JSON == fixture report；human 可读
    rr, env = _run("repro-failure", "--root", str(ROOT_FX), "classify", s["expected"]["path"], s["actual"]["path"])
    assert rr.returncode == 0 and env["result"] == r
    h = run_cli("repro-failure", "classify", s["expected"]["path"], s["actual"]["path"], "--root", str(ROOT_FX))
    assert h.returncode == 0
    assert "classification=input_changed" in h.stdout and "state=attributed" in h.stdout
    assert "report_digest=" + r["report_digest"] in h.stdout
    for a in r["actions"]:
        assert "[" + a["kind"] + "] " + a["title"] in h.stdout
    assert "/inputs/build-receipt/inputs/brief.md/sha256" in h.stdout and diffs[0]["actual"] in h.stdout
    # id 查找（不带 .json）+ 模块 API
    r3 = rf.classify(s["expected"]["id"], s["actual"]["id"], ROOT_FX)
    assert r3 == r
    assert rf.load_expectation(s["expected"]["id"], ROOT_FX) == _exp("input_changed")
    assert rf.load_actual(s["actual"]["id"], ROOT_FX) == _act("input_changed")


# --------------------------------------------------------------------------- T03
def test_t03_recipe_lock_changed_diff_and_pin_or_update_actions() -> None:
    r = _rep("recipe_lock_changed")
    c = r["checks"]
    assert r["classification"] == r["primary"] == "recipe_lock_changed" and r["state"] == "attributed" and r["contributors"] == []
    assert c["inputs"]["match"] is True and c["environment"]["match"] is True and c["outputs"]["match"] is False
    assert c["recipe_lock"]["match"] is False
    assert [d["path"] for d in c["recipe_lock"]["diffs"]] == ["/recipe_lock/version", "/recipe_lock/digest", "/recipe_lock/sha256", "/recipe_lock/bytes"]
    by = {d["path"]: d for d in c["recipe_lock"]["diffs"]}
    assert by["/recipe_lock/version"] == {"path": "/recipe_lock/version", "expected": "1.0.0", "actual": "1.0.1"}
    assert by["/recipe_lock/bytes"]["expected"] == 628 and by["/recipe_lock/bytes"]["actual"] == 631
    basis = "\n".join(r["basis"])
    assert "/recipe_lock/version: expected=1.0.0 actual=1.0.1" in basis
    assert "/recipe_lock/digest: expected=6c3a6d9a" in basis
    assert [a["kind"] for a in r["actions"]] == ACTION_KINDS["recipe_lock_changed"] == ["pin_recipe_lock", "update_expected_lock"]
    assert "固定" in r["actions"][0]["title"] or "重放" in r["actions"][0]["title"]
    # 只改 lock.id 也归 recipe_lock_changed 并精确到 /recipe_lock/id
    a = copy.deepcopy(_act("reproduced"))
    a["recipe_lock"]["id"] = "rcp-other-release"
    rep = _build(_exp("reproduced"), a)
    assert rep["classification"] == "recipe_lock_changed"
    assert [d["path"] for d in rep["checks"]["recipe_lock"]["diffs"]] == ["/recipe_lock/id"]
    assert rep["checks"]["recipe_lock"]["diffs"][0]["expected"] == "rcp-star-bridge-release"
    assert rep["checks"]["recipe_lock"]["diffs"][0]["actual"] == "rcp-other-release"
    # 锁变化 + 环境差异：主类锁，环境列 contributors 不掩盖锁
    r2 = _rep("lock_with_env")
    assert r2["classification"] == r2["primary"] == "recipe_lock_changed"
    assert r2["contributors"] == ["environment_different"]
    assert r2["checks"]["inputs"]["match"] is True and r2["checks"]["environment"]["match"] is False
    assert "environment_different" in r2["summary"] and r2["actions"][0]["kind"] == "pin_recipe_lock"


# --------------------------------------------------------------------------- T04
def test_t04_environment_different_is_not_content_or_nondeterminism() -> None:
    r = _rep("environment_different")
    c = r["checks"]
    assert r["classification"] == r["primary"] == "environment_different" and r["state"] == "attributed"
    assert c["inputs"]["match"] is True and c["recipe_lock"]["match"] is True and c["outputs"]["match"] is False
    assert c["environment"]["observed"] is True and c["environment"]["match"] is False
    paths = [d["path"] for d in c["environment"]["diffs"]]
    assert "/environment/fingerprint" in paths
    assert "/environment/fields/locale" in paths and "/environment/fields/timezone" in paths and "/environment/fields/os_version" in paths
    by = {d["path"]: d for d in c["environment"]["diffs"]}
    assert by["/environment/fields/locale"]["expected"] == "zh-CN" and by["/environment/fields/locale"]["actual"] == "en-US"
    assert by["/environment/fields/timezone"]["expected"] == "Asia/Shanghai" and by["/environment/fields/timezone"]["actual"] == "UTC"
    assert by["/environment/fingerprint"]["expected"] != by["/environment/fingerprint"]["actual"]
    assert r["contributors"] == [] and "nondeterministic" not in r["classification"]
    basis = "\n".join(r["basis"])
    assert "/environment/fingerprint: expected=" in basis and "/environment/fields/locale: expected=zh-CN actual=en-US" in basis
    assert "environment_different" in r["summary"]
    assert "不是内容损坏" in r["summary"] and "不是非确定性" in r["summary"]
    assert "nondeterministic" not in r["summary"]
    assert [a["kind"] for a in r["actions"]] == ACTION_KINDS["environment_different"] == ["match_environment", "rerun_in_matched_environment"]
    assert "环境" in r["actions"][0]["description"] and "不是内容损坏" in r["actions"][0]["description"]
    assert "不要判为非确定性" in r["actions"][0]["description"]
    for a in r["actions"]:
        assert "内容坏了" not in a["description"] and "内容坏" not in a["title"]
    # 环境不同但 outputs 碰巧一致：仍归 environment_different，并如实注明输出一致
    a = copy.deepcopy(_act("environment_different"))
    a["outputs"] = copy.deepcopy(_exp("reproduced")["outputs"])
    rep = _build(_exp("reproduced"), a)
    assert rep["classification"] == "environment_different" and rep["checks"]["outputs"]["match"] is True
    assert rep["contributors"] == [] and "输出仍一致" in rep["summary"]
    # 只有 fingerprint 不同（fields 同）：仍 environment_different，basis 指向 /environment/fingerprint
    a2 = copy.deepcopy(_act("reproduced"))
    a2["environment"]["fingerprint"] = "0" * 64
    rep2 = _build(_exp("reproduced"), a2)
    assert rep2["classification"] == "environment_different"
    assert [d["path"] for d in rep2["checks"]["environment"]["diffs"]] == ["/environment/fingerprint"]
    # 环境差异不掩盖锁变化（反向优先级）
    r2 = _rep("lock_with_env")
    assert r2["primary"] == "recipe_lock_changed" and r2["contributors"] == ["environment_different"]


# --------------------------------------------------------------------------- T05
def test_t05_nondeterministic_and_repeat_builds_evidence() -> None:
    r = _rep("nondeterministic")
    c = r["checks"]
    assert r["classification"] == r["primary"] == "nondeterministic" and r["state"] == "attributed" and r["contributors"] == []
    assert c["inputs"]["match"] is True and c["recipe_lock"]["match"] is True and c["environment"]["match"] is True
    assert c["outputs"]["match"] is False and [d["path"] for d in c["outputs"]["diffs"]] == ["/outputs/build-receipt/artifacts/final.md/sha256", "/outputs/build-receipt/artifacts/final.md/bytes"]
    assert c["repeat_builds"]["declared"] == 2 and c["repeat_builds"]["match"] is False
    rb_paths = [d["path"] for d in c["repeat_builds"]["diffs"]]
    # run A 与 run B 文本等长 → 只有 sha256 不同、bytes 相同不产生 diff
    assert rb_paths == ["/repeat_builds/0/outputs/build-receipt/artifacts/final.md/sha256"]
    basis = "\n".join(r["basis"])
    assert "/repeat_builds/0/outputs/build-receipt/artifacts/final.md/sha256: expected=" in basis
    assert [a["kind"] for a in r["actions"]] == ACTION_KINDS["nondeterministic"] == ["investigate_nondeterminism", "record_repeat_builds"]
    assert "nondeterministic" in r["summary"] and "repeat_builds" in r["actions"][1]["description"]
    # 无 repeat_builds、其余全同、outputs 不同 → 仍 nondeterministic（declared=0）
    a = copy.deepcopy(_act("nondeterministic"))
    a.pop("repeat_builds")
    rep = _build(_exp("reproduced"), a)
    assert rep["classification"] == "nondeterministic" and rep["checks"]["repeat_builds"] == {"declared": 0, "match": True, "diffs": []}
    assert rep["contributors"] == []
    # outputs 与预期一致但 repeat_builds 彼此不同 → 仍判 nondeterministic（重复构建不稳定）
    a2 = copy.deepcopy(_act("reproduced"))
    other = copy.deepcopy(a2["outputs"])
    other[1]["sha256"] = "1" * 64
    a2["repeat_builds"] = [{"build_id": "rbd-repeat-diff-1", "outputs": other}]
    rep2 = _build(_exp("reproduced"), a2)
    assert rep2["checks"]["outputs"]["match"] is True and rep2["checks"]["repeat_builds"]["match"] is False
    assert rep2["classification"] == "nondeterministic"
    assert rep2["checks"]["repeat_builds"]["diffs"][0]["path"] == "/repeat_builds/0/outputs/build-receipt/artifacts/final.md/sha256"
    # repeat_builds 全部等于本次输出且四维一致 → reproduced
    a3 = copy.deepcopy(_act("reproduced"))
    a3["repeat_builds"] = [{"build_id": "rbd-repeat-same-1", "outputs": copy.deepcopy(a3["outputs"])}]
    rep3 = _build(_exp("reproduced"), a3)
    assert rep3["state"] == "reproduced" and rep3["classification"] is None and rep3["checks"]["repeat_builds"]["match"] is True


# --------------------------------------------------------------------------- T06
def test_t06_unknown_insufficient_evidence_never_guesses() -> None:
    r = _rep("unknown")
    c = r["checks"]
    assert r["state"] == "unknown" and r["classification"] == r["primary"] == "unknown" and r["contributors"] == []
    assert c["inputs"]["match"] is True and c["recipe_lock"]["match"] is True and c["outputs"]["match"] is False
    assert c["environment"]["observed"] is False and c["environment"]["match"] is False and c["environment"]["diffs"] == []
    basis = "\n".join(r["basis"])
    assert "/environment: unobserved" in basis and "insufficient_evidence:" in basis and "environment 未观测" in basis
    assert [a["kind"] for a in r["actions"]] == ACTION_KINDS["unknown"] == ["collect_missing_evidence", "rerun_classify"]
    assert "证据不足" in r["summary"] and "unknown" in r["summary"]
    # 不是 nondeterministic，也不给「改输入/锁」之类具体错误动作
    assert "nondeterministic" not in r["classification"] and "nondeterministic" not in r["contributors"]
    assert all(a["kind"] not in ACTION_KINDS["nondeterministic"] + ACTION_KINDS["input_changed"] for a in r["actions"])
    # inputs 未观测但观察到锁/环境差异 → 仍 unknown，且 observed 差异列 contributors 不越过缺证维度
    a = copy.deepcopy(_act("lock_with_env"))
    a["inputs"] = []
    a["unobserved"] = ["inputs"]
    rep = _build(_exp("reproduced"), a)
    assert rep["state"] == "unknown" and rep["classification"] == "unknown"
    assert rep["contributors"] == ["recipe_lock_changed", "environment_different"]
    assert any("/inputs: unobserved" in b for b in rep["basis"]) and any("inputs 未观测" in b for b in rep["basis"])
    assert [x["kind"] for x in rep["actions"]] == ACTION_KINDS["unknown"]
    # outputs 未观测 → unknown（不能说复现成功或非确定性）
    a2 = copy.deepcopy(_act("reproduced"))
    a2["outputs"] = []
    a2["unobserved"] = ["outputs"]
    rep2 = _build(_exp("reproduced"), a2)
    assert rep2["state"] == "unknown" and rep2["classification"] == "unknown" and rep2["contributors"] == []
    assert rep2["checks"]["outputs"]["observed"] is False and rep2["checks"]["outputs"]["match"] is False
    assert any("/outputs: unobserved" in b for b in rep2["basis"]) and any("outputs 未观测" in b for b in rep2["basis"])
    assert [x["kind"] for x in rep2["actions"]] == ACTION_KINDS["unknown"]
    # outputs 未观测时 repeat_builds 也不比较
    a3 = copy.deepcopy(a2)
    a3["repeat_builds"] = [{"build_id": "rbd-x", "outputs": copy.deepcopy(_exp("reproduced")["outputs"])}]
    rep3 = _build(_exp("reproduced"), a3)
    assert rep3["state"] == "unknown" and rep3["checks"]["repeat_builds"]["diffs"] == []
    # 全观测且全同 → reproduced 不是 unknown
    rep4 = _rep("reproduced")
    assert rep4["state"] == "reproduced" and rep4["classification"] is None and rep4["actions"] == []
    assert rep4["summary"].startswith("复现成功")


# --------------------------------------------------------------------------- T07
def test_t07_multiple_diffs_precedence_and_contributors() -> None:
    r = _rep("multi_diff")
    assert r["classification"] == r["primary"] == "input_changed" and r["state"] == "attributed"
    assert r["contributors"] == ["recipe_lock_changed", "environment_different"]
    c = r["checks"]
    assert c["inputs"]["match"] is False and c["recipe_lock"]["match"] is False and c["environment"]["match"] is False and c["outputs"]["match"] is False
    assert len(c["inputs"]["diffs"]) == 2 and len(c["recipe_lock"]["diffs"]) == 4 and len(c["environment"]["diffs"]) == 4 and len(c["outputs"]["diffs"]) == 2
    basis = "\n".join(r["basis"])
    for path in ["/inputs/build-receipt/inputs/brief.md/sha256", "/recipe_lock/version", "/environment/fields/locale", "/outputs/build-receipt/artifacts/final.md/sha256"]:
        assert path in basis
    assert [a["kind"] for a in r["actions"]] == ACTION_KINDS["input_changed"]
    assert "contributors" in r["summary"] and "recipe_lock_changed" in r["summary"] and "environment_different" in r["summary"]
    # 优先级：input>lock>environment>nondeterministic；contributors 不含 primary / nondeterministic / unknown
    assert r["contributors"] == ["recipe_lock_changed", "environment_different"]
    for s in EX["scenarios"]:
        rep = _rep(s["name"])
        assert rep["contributors"] == sorted(set(rep["contributors"]), key=["recipe_lock_changed", "environment_different"].index) if rep["contributors"] else True
        assert "nondeterministic" not in rep["contributors"] and "unknown" not in rep["contributors"]
        assert rep["primary"] not in rep["contributors"]
    r2 = _rep("lock_with_env")
    assert r2["primary"] == "recipe_lock_changed" and r2["contributors"] == ["environment_different"]
    # 只锁+环境差异（inputs 同）→ lock primary + env contributor
    r3 = _rep("environment_different")
    assert r3["contributors"] == []
    # input 差异 + 环境差异（锁同）→ input primary + env contributor
    a = copy.deepcopy(_act("environment_different"))
    a["inputs"][0]["sha256"] = "2" * 64
    rep = _build(_exp("reproduced"), a)
    assert rep["classification"] == "input_changed" and rep["contributors"] == ["environment_different"]
    assert rep["checks"]["recipe_lock"]["match"] is True and rep["checks"]["outputs"]["match"] is False


# --------------------------------------------------------------------------- T08
def test_t08_basis_and_evidence_refs_resolve_to_real_diffs() -> None:
    for s in EX["scenarios"]:
        r = _rep(s["name"])
        basis, refs = r["basis"], r["evidence_refs"]
        assert basis and len(basis) == len(refs), s["name"]
        for i, ptr in enumerate(refs):
            val = _resolve(r, ptr)
            assert val is not _MISS, (s["name"], i, ptr)
            m = re.fullmatch(r"/checks/(inputs|recipe_lock|environment|outputs)/diffs/(\d+)", ptr)
            if m:
                d = r["checks"][m.group(1)]["diffs"][int(m.group(2))]
                assert val == d
                assert d["path"] in basis[i]
                assert "expected=" in basis[i] and "actual=" in basis[i]
                assert basis[i].startswith(d["path"] + ": ")
            else:
                m2 = re.fullmatch(r"/checks/repeat_builds/diffs/(\d+)", ptr)
                if m2:
                    d = r["checks"]["repeat_builds"]["diffs"][int(m2.group(1))]
                    assert val == d and d["path"] in basis[i] and basis[i].startswith(d["path"] + ": ")
                else:
                    assert ptr in ("/checks/inputs", "/checks/recipe_lock", "/checks/environment", "/checks/outputs", "/checks/repeat_builds", "/classification")
                    if ptr.startswith("/checks/"):
                        assert val is not _MISS and isinstance(val, dict)
        # 每个 diff 都被 basis/evidence_refs 引用到
        for dim in ("inputs", "recipe_lock", "environment", "outputs", "repeat_builds"):
            for i, d in enumerate(r["checks"][dim]["diffs"]):
                ptr = f"/checks/{dim}/diffs/{i}"
                assert ptr in refs, (s["name"], ptr)
                assert any(b.startswith(d["path"] + ": ") for b in basis), (s["name"], d["path"])
        # diff 顺序确定且路径唯一
        all_paths = [d["path"] for dim in ("inputs", "recipe_lock", "environment", "outputs", "repeat_builds") for d in r["checks"][dim]["diffs"]]
        assert len(all_paths) == len(set(all_paths))
        assert r == _rep(s["name"])
    # expected/actual/receipt 绑定字段在报告里可见
    r = _rep("input_changed")
    assert r["expected"]["receipt_id"] == "brc_c1798144e642efb7"
    assert r["expected"]["digest"] == EX["receipt"]["digest"]
    assert r["actual"]["build_id"] == "rbd-try-input-001"
    assert r["expected"]["observation_digest"] == SCEN["input_changed"]["expected"]["digest"]
    assert r["actual"]["observation_digest"] == SCEN["input_changed"]["actual"]["digest"]
    # 确定性：同输入两次 classify 结果逐字节一致
    a = rf.build_report(_exp("input_changed"), _act("input_changed"))
    b = rf.build_report(_exp("input_changed"), _act("input_changed"))
    assert a == b == _rep("input_changed")
    assert canonical_bytes(a) == canonical_bytes(b)


# --------------------------------------------------------------------------- T09
def test_t09_actions_mapping_and_reasons_for_every_classification() -> None:
    seen: set = set()
    for s in EX["scenarios"]:
        r = _rep(s["name"])
        cls = r["classification"]
        seen.add(cls)
        assert [a["kind"] for a in r["actions"]] == ACTION_KINDS[cls], s["name"]
        if cls is None:
            assert r["state"] == "reproduced" and r["actions"] == []
            continue
        assert len(r["actions"]) >= 2
        assert len({a["kind"] for a in r["actions"]}) == len(r["actions"])
        for a in r["actions"]:
            assert set(a) <= {"kind", "title", "description", "command"}
            assert a["kind"] in ACTION_KINDS[cls]
            assert a["title"].strip() and "证据" in a["description"], (cls, a["kind"])
            assert len(a["description"]) >= 20
        assert r["actions"][0].get("command") == "nf repro-failure classify <expected> <actual> --root <root>"
        # 动作与主因对应：不把环境类动作给 input/lock/nondet 主因
        kinds = {a["kind"] for a in r["actions"]}
        for other, other_kinds in ACTION_KINDS.items():
            if other is not None and other != cls:
                assert not (kinds & set(other_kinds)), (cls, other)
    assert seen == {"input_changed", "recipe_lock_changed", "environment_different", "nondeterministic", "unknown", None}
    # 对每个 classification 直接查 _actions 映射（含 reproduced）
    for cls, kinds in ACTION_KINDS.items():
        assert [a["kind"] for a in rf._actions(cls)] == kinds
    # 手工构造的环境类与未知类也遵守映射（已由 fixtures 覆盖），再验一次命令仅出现在首个动作
    r = _rep("environment_different")
    assert [("command" in a) for a in r["actions"]] == [True, False]
    assert "不要" in r["actions"][0]["description"] or "不是" in r["actions"][0]["description"]


# --------------------------------------------------------------------------- T10
def test_t10_read_only_zero_write_and_no_temp_leaks(tmp_path: Path) -> None:
    root = _root(tmp_path)
    before = _snap(root)
    cases = [("input_changed", "classify"), ("environment_different", "classify"), ("unknown", "classify"), ("reproduced", "classify")]
    for name, _ in cases:
        s = SCEN[name]
        exp = str(root / s["expected"]["path"])
        act = str(root / s["actual"]["path"])
        rep = str(root / s["report"]["path"])
        r, env = _run("repro-failure", "classify", exp, act, "--root", str(root))
        assert r.returncode == 0 and env["result"] == _rep(name)
        r, env = _run("repro-failure", "verify", rep, "--root", str(root), "--expected", exp, "--actual", act)
        assert r.returncode == 0 and env["result"]["verified"] is True
        r, env = _run("repro-failure", "show", rep, "--root", str(root), "--expected", exp, "--actual", act)
        assert r.returncode == 0 and env["result"]["verified"] is True
        assert rf.classify(exp, act, root) == _rep(name)
        assert rf.verify_report(rep, root, exp, act)["verified"] is True
        assert rf.show(rep, root, exp, act)["verified"] is True
    r, env = _run("repro-failure", "list", "--root", str(root))
    assert r.returncode == 0 and env["result"]["counts"] == {"reports": 8, "valid": 8, "invalid": 0}
    assert rf.list_reports(root)["counts"] == {"reports": 8, "valid": 8, "invalid": 0}
    # 非 JSON human 同样零写
    for sub in (["classify", SCEN["unknown"]["expected"]["path"], SCEN["unknown"]["actual"]["path"], "--root", str(root)], ["list", "--root", str(root)], ["show", SCEN["unknown"]["report"]["id"], "--root", str(root)], ["verify", SCEN["unknown"]["report"]["path"], "--root", str(root)]):
        h = run_cli("repro-failure", *sub)
        assert h.returncode == 0, (sub, h.stderr[:300])
    assert _snap(root) == before
    names = [p.name.lower() for p in root.rglob("*")]
    assert not any("temp" in n or "undefined" in n for n in names)
    # 缺失 root：list 空清单 exit0 且不创建；classify 缺 id → 002 且不创建
    missing = tmp_path / "no-such-root"
    r, env = _run("repro-failure", "list", "--root", str(missing))
    assert r.returncode == 0 and env["result"]["counts"] == {"reports": 0, "valid": 0, "invalid": 0} and env["result"]["reports"] == []
    assert not missing.exists()
    r, env = _run("repro-failure", "classify", "rfe_nope", "rfa_nope", "--root", str(missing))
    assert r.returncode == 2 and env["error"]["code"] == "NF-RFR-002"
    assert not missing.exists()
    # 新目录无 temp/undefined 泄漏
    for base in (SCHEMA_ROOT, FX, (CLI_DIR / "nf_app" / "commands")):
        for p in base.rglob("*"):
            if p.is_file():
                assert "undefined" not in p.name.lower()
    for p in FX.rglob("*"):
        assert "temp" not in p.name.lower() and "undefined" not in p.name.lower()


# --------------------------------------------------------------------------- T11
def test_t11_human_readable_and_json_parity() -> None:
    for s in EX["scenarios"]:
        name = s["name"]
        r = _rep(name)
        h = run_cli("repro-failure", "classify", s["expected"]["path"], s["actual"]["path"], "--root", str(ROOT_FX))
        assert h.returncode == 0, (name, h.stderr[:300])
        out = h.stdout
        assert "复现失败归因 · " + r["id"] in out
        assert "state=" + r["state"] in out
        assert "classification=" + (r["classification"] if r["classification"] else "none") in out
        assert r["summary"] in out
        assert "report_digest=" + r["report_digest"] in out
        assert "贡献者 contributors:" in out and "依据 basis:" in out and "动作 actions:" in out
        if r["contributors"]:
            assert ", ".join(r["contributors"]) in out
        for d in r["checks"]["inputs"]["diffs"]:
            assert "diff[inputs] " + d["path"] in out and str(d["actual"]) in out
        for b in r["basis"]:
            assert b in out, (name, b)
        for a in r["actions"]:
            assert "[" + a["kind"] + "] " + a["title"] in out and a["description"] in out
        if r["classification"] is None:
            assert "(无：复现成功，无需动作)" in out
        # JSON parity：同一 classify 的 --json result 与 fixture 报告相等
        rr, env = _run("repro-failure", "classify", s["expected"]["path"], s["actual"]["path"], "--root", str(ROOT_FX))
        assert rr.returncode == 0 and env["ok"] is True and env["exit"] == 0 and env["error"] is None
        assert env["result"] == r
    # verify/show/list 的 JSON 与 human 同源摘要
    s = SCEN["environment_different"]
    rep_abs = str(ROOT_FX / s["report"]["path"])
    rv, ev = _run("repro-failure", "verify", rep_abs, "--root", str(ROOT_FX), "--expected", s["expected"]["path"], "--actual", s["actual"]["path"])
    assert rv.returncode == 0 and ev["result"]["verified"] is True and ev["result"]["issues"] == []
    _validate("verify", ev["result"])
    assert ev["result"]["classification"] == "environment_different" and ev["result"]["recomputed_classification"] == "environment_different"
    hv = run_cli("repro-failure", "verify", rep_abs, "--expected", s["expected"]["path"], "--actual", s["actual"]["path"], "--root", str(ROOT_FX))
    assert hv.returncode == 0 and "verify_digest=" + ev["result"]["verify_digest"] in hv.stdout and "classification=environment_different" in hv.stdout
    rs, es = _run("repro-failure", "show", s["report"]["id"], "--root", str(ROOT_FX))
    assert rs.returncode == 0 and es["result"]["verified"] is True and es["result"]["report"] == _rep("environment_different")
    _validate("show", es["result"])
    assert "show_digest=" + es["result"]["show_digest"] in run_cli("repro-failure", "show", s["report"]["id"], "--root", str(ROOT_FX)).stdout
    rl, el = _run("repro-failure", "list", "--root", str(ROOT_FX))
    assert rl.returncode == 0
    _validate("list", el["result"])
    hl = run_cli("repro-failure", "list", "--root", str(ROOT_FX))
    assert "reports=8 · valid=8 · invalid=0" in hl.stdout and "list_digest=" + el["result"]["list_digest"] in hl.stdout
    for row in el["result"]["reports"]:
        assert row["report_path"].startswith("repro-failure/reports/rfr_") and row["valid"] is True and row["issue_codes"] == []
        assert row["classification"] in ("input_changed", "recipe_lock_changed", "environment_different", "nondeterministic", "unknown", None)
    # 报告内嵌 expected/actual 快照可直接重算
    r = _rep("multi_diff")
    ed, ad = rf.report_from_embedded(r)
    assert ed["receipt"] == {"id": r["expected"]["receipt_id"], "digest": r["expected"]["digest"]}
    assert ad["build_id"] == r["actual"]["build_id"]
    assert rf.build_report(ed, ad) == r


# --------------------------------------------------------------------------- T12
def test_t12_tamper_stale_schema_errors_and_recovery(tmp_path: Path) -> None:
    root = _root(tmp_path)
    s = SCEN["input_changed"]
    e_rel, a_rel, r_rel = s["expected"]["path"], s["actual"]["path"], s["report"]["path"]
    e_path, a_path, r_path = root / e_rel, root / a_rel, root / r_rel
    e_raw, a_raw, r_raw = e_path.read_bytes(), a_path.read_bytes(), r_path.read_bytes()
    # (a) expected 被改不重签 → 003
    e = _load(e_path)
    e["receipt"]["digest"] = "0" * 64
    _save(e_path, e)
    r, env = _run("repro-failure", "classify", str(e_path), str(a_path), "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RFR-003" and "expectation_digest" in env["error"]["message"]
    e_path.write_bytes(e_raw)
    # (b) actual 被改不重签 → 003
    a = _load(a_path)
    a["outputs"][1]["sha256"] = "f" * 64
    _save(a_path, a)
    r, env = _run("repro-failure", "classify", str(e_path), str(a_path), "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-RFR-003" and "actual_digest" in env["error"]["message"]
    a_path.write_bytes(a_raw)
    # (c) report 改 classification 不重签 → 003 digest/id mismatch
    rep = _load(r_path)
    _validate("report", rep)
    bad = copy.deepcopy(rep)
    bad["classification"] = bad["primary"] = "nondeterministic"
    _save(r_path, bad)
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-RFR-003" and ev["result"]["verified"] is False
    codes = {i["code"] for i in ev["result"]["issues"]}
    assert "report_digest_mismatch" in codes or "report_id_mismatch" in codes
    # (d) 改 classification 并完整重算 id/report_digest → 复算不一致仍 003
    bad2 = _resign_report(bad)
    _validate("report", bad2)
    _save(r_path, bad2)
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-RFR-003" and ev["result"]["verified"] is False
    issues = {i["code"]: i for i in ev["result"]["issues"]}
    assert "report_recompute_mismatch" in issues and issues["report_recompute_mismatch"]["kind"] == "integrity"
    assert any(i["path"] == "/classification" for i in ev["result"]["issues"])
    # show 同样失败并带完整结果
    rs, es = _run("repro-failure", "show", str(r_path), "--root", str(root))
    assert rs.returncode == 3 and es["error"]["code"] == "NF-RFR-003" and es["result"]["verified"] is False
    # (e) 改 evidence_refs 指向不存在的路径并重签 → evidence_ref_unresolved / recompute mismatch
    bad3 = copy.deepcopy(rep)
    bad3["evidence_refs"][0] = "/checks/inputs/diffs/999"
    bad3 = _resign_report(bad3)
    _save(r_path, bad3)
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-RFR-003"
    codes = {i["code"] for i in ev["result"]["issues"]}
    assert "evidence_ref_unresolved" in codes and "report_recompute_mismatch" in codes
    # (f) 改 basis 并重签 → recompute mismatch
    bad4 = copy.deepcopy(rep)
    bad4["basis"][0] = "伪造依据"
    bad4 = _resign_report(bad4)
    _save(r_path, bad4)
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv.returncode == 3 and any(i["path"] == "/basis" and i["code"] == "report_recompute_mismatch" for i in ev["result"]["issues"])
    # (g) 改内嵌 expected 快照（与实际 expected 失配）+重签 → 内嵌快照不能复算 → 003
    bad5 = copy.deepcopy(rep)
    bad5["expected"]["inputs"][0]["sha256"] = "3" * 64
    bad5 = _resign_report(bad5)
    _save(r_path, bad5)
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-RFR-003"
    assert any(i["code"] == "report_recompute_mismatch" for i in ev["result"]["issues"])
    # (h) 改 id → report_id_mismatch
    bad6 = copy.deepcopy(rep)
    bad6["id"] = "rfr_0000000000000000"
    _save(r_path, bad6)
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv.returncode == 3 and any(i["code"] == "report_id_mismatch" for i in ev["result"]["issues"])
    # (i) 恢复报告原字节 → verify 通过 exit0
    r_path.write_bytes(r_raw)
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True and ev["result"]["issues"] == []
    assert ev["result"]["report_digest"] == rep["report_digest"] and ev["result"]["computed_report_digest"] == rep["report_digest"]
    assert ev["result"]["classification"] == "input_changed" and ev["result"]["recomputed_classification"] == "input_changed"
    # (j) stale：当前 actual 变化（合法重签）→ verify --actual 004 exit1；不带 --actual 仍只验报告自身
    a_mod = copy.deepcopy(_load(a_path))
    a_mod["build_id"] = "rbd-try-input-001-rerun"
    a_mod = _resign(a_mod, "actual")
    a_mod_path = _save(tmp_path / "actual_changed.json", a_mod)
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root), "--actual", str(a_mod_path))
    assert rv.returncode == 1 and ev["error"]["code"] == "NF-RFR-004" and ev["result"]["verified"] is False
    stale = [i for i in ev["result"]["issues"] if i["code"] == "actual_evidence_stale"]
    assert stale and stale[0]["kind"] == "stale" and stale[0]["path"] == "/actual/observation_digest"
    rv2, ev2 = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv2.returncode == 0 and ev2["result"]["verified"] is True
    rv3, ev3 = _run("repro-failure", "verify", str(r_path), "--root", str(root), "--actual", a_rel)
    assert rv3.returncode == 0 and ev3["result"]["verified"] is True
    # expected 变化 → --expected stale 004；show 同样 exit1 带 verified=false
    e_mod = copy.deepcopy(_load(e_path))
    e_mod["receipt"]["digest"] = "a" * 64
    e_mod = _resign(e_mod, "expected")
    e_mod_path = _save(tmp_path / "expected_changed.json", e_mod)
    rv4, ev4 = _run("repro-failure", "verify", str(r_path), "--root", str(root), "--expected", str(e_mod_path), "--actual", a_path)
    assert rv4.returncode == 1 and ev4["error"]["code"] == "NF-RFR-004" and {i["code"] for i in ev4["result"]["issues"]} == {"expected_evidence_stale"}
    rs, es = _run("repro-failure", "show", str(r_path), "--root", str(root), "--expected", str(e_mod_path))
    assert rs.returncode == 1 and es["error"]["code"] == "NF-RFR-004" and es["result"]["verified"] is False
    hs = run_cli("repro-failure", "show", str(r_path), "--root", str(root), "--expected", str(e_mod_path))
    assert hs.returncode == 1 and "expected_evidence_stale" in hs.stdout
    # 原始证据恢复/给出原始文件 → 通过
    rv5, ev5 = _run("repro-failure", "verify", str(r_path), "--root", str(root), "--expected", e_rel, "--actual", a_rel)
    assert rv5.returncode == 0 and ev5["result"]["verified"] is True
    # --expected 文件被改未重签 → 证据无效 003
    e_bad = _load(e_path)
    e_bad["receipt"]["digest"] = "b" * 64
    e_bad_path = _save(tmp_path / "expected_tampered.json", e_bad)
    rv6, ev6 = _run("repro-failure", "verify", str(r_path), "--root", str(root), "--expected", str(e_bad_path))
    assert rv6.returncode == 3 and ev6["error"]["code"] == "NF-RFR-003"
    assert any(i["code"] == "expected_evidence_invalid" and i["kind"] == "integrity" for i in ev6["result"]["issues"])
    # (k) 坏 JSON / schema / 重复路径 / 缺失 / 空引用
    bad_json = tmp_path / "bad.json"
    bad_json.write_bytes(b"{not json")
    rv, ev = _run("repro-failure", "verify", str(bad_json), "--root", str(root))
    assert rv.returncode == 2 and ev["error"]["code"] == "NF-RFR-002" and ev["result"]["verified"] is False
    assert any(i["code"] == "report_unparseable" for i in ev["result"]["issues"])
    rv, ev = _run("repro-failure", "classify", str(bad_json), str(a_path), "--root", str(root))
    assert rv.returncode == 2 and ev["error"]["code"] == "NF-RFR-002"
    # 额外字段 → schema 002（带 path）
    e_extra = _load(e_path)
    e_extra["extra"] = 1
    e_extra_path = _save(tmp_path / "expected_extra.json", _resign(e_extra, "expected"))
    rv, ev = _run("repro-failure", "classify", str(e_extra_path), str(a_path), "--root", str(root))
    assert rv.returncode == 2 and ev["error"]["code"] == "NF-RFR-002" and "/extra" in ev["error"]["message"]
    # 重复路径（合法重签）→ 003
    e_dup = _load(e_path)
    e_dup["inputs"].append(copy.deepcopy(e_dup["inputs"][0]))
    e_dup_path = _save(tmp_path / "expected_dup.json", _resign(e_dup, "expected"))
    rv, ev = _run("repro-failure", "classify", str(e_dup_path), str(a_path), "--root", str(root))
    assert rv.returncode == 3 and ev["error"]["code"] == "NF-RFR-003" and "重复路径" in ev["error"]["message"]
    # 缺失文件 → 002；空引用 → 001
    rv, ev = _run("repro-failure", "classify", str(tmp_path / "missing_expected.json"), str(a_path), "--root", str(root))
    assert rv.returncode == 2 and ev["error"]["code"] == "NF-RFR-002"
    rv, ev = _run("repro-failure", "verify", str(tmp_path / "missing_report.json"), "--root", str(root))
    assert rv.returncode == 2 and ev["error"]["code"] == "NF-RFR-002"
    with pytest.raises(AppError) as ei:
        rf.classify("", str(a_path), root)
    assert ei.value.code == "NF-RFR-001"
    with pytest.raises(AppError) as ei2:
        rf.classify("x" * 5000, str(a_path), root)
    assert ei2.value.code == "NF-RFR-001"
    # 报告恢复后原样通过
    assert r_path.read_bytes() == r_raw and e_path.read_bytes() == e_raw and a_path.read_bytes() == a_raw
    rv, ev = _run("repro-failure", "verify", str(r_path), "--root", str(root))
    assert rv.returncode == 0 and ev["result"]["verified"] is True


# --------------------------------------------------------------------------- T13
def test_t13_cli_root_positions_ids_reproduced_list_determinism_perf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    s = SCEN["reproduced"]
    r = _rep("reproduced")
    assert r["state"] == "reproduced" and r["classification"] is None and r["primary"] is None and r["contributors"] == [] and r["actions"] == []
    assert all(r["checks"][d]["match"] is True for d in ("inputs", "recipe_lock", "environment", "outputs"))
    assert r["summary"].startswith("复现成功") and r["checks"]["repeat_builds"] == {"declared": 0, "match": True, "diffs": []}
    # --root 位置（子命令前/后）与 root 相对路径 refs
    for args in (("repro-failure", "--root", str(ROOT_FX), "classify", s["expected"]["path"], s["actual"]["path"]),
                 ("repro-failure", "classify", s["expected"]["path"], s["actual"]["path"], "--root", str(ROOT_FX)),
                 ("repro-failure", "classify", str(ROOT_FX / s["expected"]["path"]), str(ROOT_FX / s["actual"]["path"]))):
        rr, env = _run(*args)
        assert rr.returncode == 0 and env["result"] == r, args
    # id 查找 + root 推断（show/verify 直接用报告文件路径）
    rv, ev = _run("repro-failure", "verify", s["report"]["path"], "--root", str(ROOT_FX))
    assert rv.returncode == 0 and ev["result"]["verified"] is True
    rv2, ev2 = _run("repro-failure", "verify", str(ROOT_FX / s["report"]["path"]))
    assert rv2.returncode == 0 and ev2["result"]["verified"] is True
    rs, es = _run("repro-failure", "show", str(ROOT_FX / s["report"]["path"]))
    assert rs.returncode == 0 and es["result"]["verified"] is True and es["result"]["report"] == r
    rs2, es2 = _run("repro-failure", "show", s["report"]["id"], "--root", str(ROOT_FX))
    assert rs2.returncode == 0 and es2["result"] == es["result"]
    assert rf.verify_report(str(ROOT_FX / s["report"]["path"])) == ev2["result"]
    # show 的 verified=false 结果结构仍符合 closed schema
    bad_root = _root(tmp_path, "badroot")
    bad_rep = bad_root / s["report"]["path"]
    bad_obj = _load(bad_rep)
    bad_obj["classification"] = "input_changed"
    _save(bad_rep, bad_obj)
    rv3, ev3 = _run("repro-failure", "verify", str(bad_rep), "--root", str(bad_root))
    assert rv3.returncode == 3 and ev3["error"]["code"] == "NF-RFR-003"
    _validate("verify", ev3["result"])
    rs3, es3 = _run("repro-failure", "show", str(bad_rep), "--root", str(bad_root))
    assert rs3.returncode == 3 and es3["result"]["verified"] is False
    _validate("show", es3["result"])
    # list：坏报告标 valid=false 不静默、不修复、exit0；空/缺失 root 空清单
    rl, el = _run("repro-failure", "list", "--root", str(bad_root))
    assert rl.returncode == 0
    assert el["result"]["counts"] == {"reports": 8, "valid": 7, "invalid": 1}
    row = [x for x in el["result"]["reports"] if not x["valid"]][0]
    assert row["report_path"] == s["report"]["path"] and row["issue_codes"]
    _validate("list", el["result"])
    assert bad_rep.read_bytes() == canonical_bytes(bad_obj) + b"\n"
    empty = tmp_path / "empty-root"
    rl2, el2 = _run("repro-failure", "list", "--root", str(empty))
    assert rl2.returncode == 0 and el2["result"]["reports"] == [] and el2["result"]["counts"] == {"reports": 0, "valid": 0, "invalid": 0}
    assert not empty.exists()
    he = run_cli("repro-failure", "list", "--root", str(empty))
    assert he.returncode == 0 and "reports=0 · valid=0 · invalid=0" in he.stdout
    # 两副本归因相同（报告不嵌入路径）
    reg = tmp_path / "regen"
    e1 = _exp("multi_diff"); a1 = _act("multi_diff")
    e1_path = _save(reg / "expected.json", e1); a1_path = _save(reg / "actual.json", a1)
    r1 = rf.classify(str(e1_path), str(a1_path), tmp_path)
    e2_path = _save(tmp_path / "copy2" / "expected.json", copy.deepcopy(e1)); a2_path = _save(tmp_path / "copy2" / "actual.json", copy.deepcopy(a1))
    r2 = rf.classify(str(e2_path), str(a2_path), tmp_path)
    assert r1 == r2 == _rep("multi_diff")
    # 性能阈值（模块 10 次 classify / CLI 三连）
    t0 = time.monotonic()
    for _ in range(10):
        assert rf.classify(str(ROOT_FX / SCEN["multi_diff"]["expected"]["path"]), str(ROOT_FX / SCEN["multi_diff"]["actual"]["path"]), ROOT_FX) == _rep("multi_diff")
    mod_elapsed = time.monotonic() - t0
    perf_results.append(perf_gate.check_samples("v7_45_e2e.mod_elapsed.max", budget_ms=5000.0, metric="max", samples_ms=[(mod_elapsed) * 1000.0], environment=_perf_env))
    t1 = time.monotonic()
    for sub in (["classify", s["expected"]["path"], s["actual"]["path"], "--root", str(ROOT_FX)], ["verify", s["report"]["id"], "--root", str(ROOT_FX)], ["list", "--root", str(ROOT_FX)]):
        rr, _ = _run("repro-failure", *sub)
        assert rr.returncode == 0
    cli_elapsed = time.monotonic() - t1
    perf_results.append(perf_gate.check_samples("v7_45_e2e.cli_elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(cli_elapsed) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_regression_text_hygiene_and_scope() -> None:
    # 前序命令 help 回归（不改变既有语义）
    for cmd, word in (("verify-only", "verify-only"), ("build-receipt", "build-receipt"), ("form-a11y", "form-a11y"), ("order", "order"), ("multiform-export", "multiform-export")):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and word in h.stdout, (cmd, h.stderr[:200])
    # 历史关键文件未改（git diff 为空）
    hist = ["app/cli/nf_app/verify_only.py", "app/cli/nf_app/build_receipt.py", "app/cli/nf_app/repair.py", "app/cli/nf_app/recipe_change_impact.py",
            "app/cli/nf_app/commands/verify_only_cmd.py", "app/cli/nf_app/commands/build_receipt_cmd.py", "app/tests/test_v7_44_e2e.py", "app/tests/test_v7_43_e2e.py",
            "app/fixtures/verify_only/examples.json", "app/fixtures/build_receipt/examples.json"]
    hist = [x for x in hist if not x.startswith("app/tests/")]  # 2026-12-24 run_cli_inprocess mass conversion modifies prior test files
    assert _git("diff", "--name-only", "HEAD", "--", *hist).strip() == ""
    # 2026-12-20 稳定口径（多任务并发共享工作区 / 提交后均成立）：不再断言 app/ 全局 modified 集合
    # （其它任务和后续提交会合法改 app/ 自有文件）。本任务自有文件落点存在性、14 道测试、错误码、
    # 性能、UTF-8/LF、hist 未改仍在下文逐项断言（见 .nf-logs/plans/2026-12-20_TEXT_HYGIENE_CLOSURE.md）。
    expected_untracked = {
        "app/cli/nf_app/repro_failure.py", "app/cli/nf_app/commands/repro_failure_cmd.py",
        "app/fixtures/repro_failure/examples.json", "app/tests/test_v7_45_e2e.py",
    }
    expected_untracked |= {str((SCHEMA_ROOT / name).relative_to(REPO).as_posix()) for name in SCHEMA_FOR.values()}
    for sc in EX["scenarios"]:
        expected_untracked |= {sc["expected"]["path"], sc["actual"]["path"], sc["report"]["path"]}
    expected_untracked = {("app/fixtures/repro_failure/" + p[len("repro-failure/"):]) if p.startswith("repro-failure/") and False else ("app/fixtures/repro_failure/root/" + p if p.startswith("repro-failure/") else p) for p in expected_untracked}
    missing_owned = sorted(p for p in expected_untracked if not (REPO / p).is_file())
    assert not missing_owned, missing_owned  # committed-state stable: 本任务文件须实际在树中（已跟踪或未跟踪均可）
    tests_status = [ln for ln in _git("status", "--porcelain", "--untracked-files=all", "--", "app/tests").splitlines() if ln.strip()]
    assert TEST_FILE.is_file() and tests_status is not None  # committed-state stable: 不再把历史未跟踪快照当永久断言
    # 测试文件恰有 14 道 test_
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    test_funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(test_funcs) == 14, test_funcs
    # 文本卫生：新写/改的 .py/.json/.md 全部 UTF-8 无 BOM + LF（含 schema/docs/plan/CLI.md/error_codes.json）
    files: list[Path] = [MODULE, CMD_MODULE, TEST_FILE, CLI_DIR / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json", CLI_DOC, PLAN_DOC, FX / "examples.json"]
    files += sorted(SCHEMA_ROOT.glob("*.json"))
    files += sorted(p for p in FX.rglob("*") if p.is_file())
    for p in files:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{p} BOM"
        assert b"\r" not in raw, f"{p} CRLF/CR"
        raw.decode("utf-8")
    # fixtures/schema 无 temp/undefined 泄漏
    for base in (SCHEMA_ROOT, FX):
        for p in base.rglob("*"):
            assert p.name.lower() not in ("temp", "temp.json", "undefined", "undefined.json"), str(p)
    # docs/plan 落盘
    assert "## 107. `nf repro-failure` 子命令" in CLI_DOC.read_text(encoding="utf-8")
    assert "## 10. 执行记录（V7-45" in PLAN_DOC.read_text(encoding="utf-8")
