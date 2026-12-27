"""V7-56 重试与反馈（nf-retry-run/1）e2e（14 道）。

T01 schema / fixtures / 错误码 / help / docs §118 / plan §10 / 纯 Python；
T02 start：目标 schema+约束登记、确定性 id、幂等、show/list、canonical LF；
T03 首候选不合 schema -> attempt invalid（issues path/expected/actual/message/hint）+ 可读 feedback_text + 仍 running/retry_with_feedback；
T04 valid 候选 -> succeeded/stop 不再尝试；valid 后 submit/run 拒绝 005 零写；invalid 历史保留；
T05 schema 通过但约束（长度/必填/正则）失败 -> invalid 带 constraint_id/actual/limit/feedback；修正后通过并保留失败历史；不合规不能标通过；
T06 run 有界自动消费候选序列：invalid→invalid→valid 即停，剩余候选不消费；首候选 valid 只消费 1；
T07 到 max_attempts 仍 invalid -> exhausted/needs_human/stop_reason；不再调用/第 4 次拒 005 零写；每次理由可见；
T08 多次 run 续跑同一 running、候选序列 file、feedback 在下一轮前可见；
T09 --expect-digest stale：verify 004 stale，submit/run 004 零写，旧 digest 不能推进；
T10 tamper：改 run/attempts/candidate/status/issues/feedback/digest/计数/target 均 invalid（即使重算 run_digest），坏 JSON；
T11 verify/show/list 正常只读零写、空 root、缺失 002；
T12 CLI human/JSON/exit/--root 位置/错误码 001/002/004/005 零写；
T13 约束定义校验 + 全 kind 失败/修复/嵌套 pointer/额外属性/必填；
T14 性能(<20s) / LF hygiene / V7-55+V7-54+V7-53+V7-17 回归 / 恰好 14 道。不调用真实 LLM，未接 MCP/Studio。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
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
from nf_app import action_chain as ac  # noqa: E402
from nf_app import ai_retry as rty  # noqa: E402
from nf_app import ai_task_board as atb  # noqa: E402
from nf_app import clarification_box as cb  # noqa: E402
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import slot_candidates as sc  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "ai_retry"
ROOT_FX = FX / "root"
EX_PATH = FX / "examples.json"
EX = json.loads(EX_PATH.read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "ai_retry"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-56_RETRY_WITH_FEEDBACK_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "ai_retry.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "ai_retry_cmd.py"
TEST_FILE = Path(__file__).resolve()
AT0 = "2026-12-19T04:00:00Z"
AT1 = "2026-12-19T04:00:01Z"
AT2 = "2026-12-19T04:00:02Z"
AT3 = "2026-12-19T04:00:03Z"
AT4 = "2026-12-19T04:00:04Z"
AT5 = "2026-12-19T04:00:05Z"
AT6 = "2026-12-19T04:00:06Z"
RID_RUNNING = EX["runs"]["running"]["run_id"]
RID_SUCCEEDED = EX["runs"]["succeeded"]["run_id"]
RID_EXHAUSTED = EX["runs"]["exhausted"]["run_id"]
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
RTY_IDS = re.compile(r"^rty_[0-9a-f]{16}$")
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
RTY_CODES = ["NF-RTY-%03d" % i for i in range(1, 6)]
FORBIDDEN = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic"}
SUBS = ["start", "submit", "run", "show", "list", "verify"]
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
VALIDATORS: dict[str, Draft202012Validator] = {}


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert chr(10) not in text, "--json 必须是单行 JSON"
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_argv(argv: list[str]) -> _InProcResult:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = nf_cli.main(argv)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _cli(root: Path, *args: str, human: bool = False, root_last: bool = False) -> _InProcResult:
    if human:
        argv = ["ai-retry", "--root", str(root)] + list(args)
    else:
        argv = ["--json", "ai-retry", "--root", str(root)] + list(args)
    if root_last:
        base = ["ai-retry"] if human else ["--json", "ai-retry"]
        argv = base + list(args) + ["--root", str(root)]
    return _run_argv(argv)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _raises(code: str, fn):
    try:
        fn()
    except Exception as exc:  # AppError
        assert getattr(exc, "code", None) == code, (code, getattr(exc, "code", None), str(exc))
        assert getattr(exc, "message", None) and getattr(exc, "fix", None)
        return exc
    raise AssertionError("expected AppError %s" % code)


def _v(key: str) -> Draft202012Validator:
    if key not in VALIDATORS:
        VALIDATORS[key] = Draft202012Validator(json.loads((SCHEMA_ROOT / rty.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
    return VALIDATORS[key]


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: (rty._epath(e), e.message))
    assert not errs, (key, [(rty._epath(e), e.message) for e in errs][:8])


def _copy(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(ROOT_FX, root)
    return root


def _put(path: Path, obj) -> None:
    path.write_bytes(canonical_bytes(obj))


def _tree(root: Path) -> dict:
    out: dict = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            raw = p.read_bytes()
            out[p.relative_to(root).as_posix()] = hashlib.sha256(raw).hexdigest() + ":" + str(len(raw))
    return out


def _schema_obj() -> dict:
    return loads_strict((FX / "candidate_schema.json").read_bytes())


def _constraints_obj() -> list:
    return loads_strict((FX / "constraints.json").read_bytes())


def _cand(name: str):
    return loads_strict((FX / (name + ".json")).read_bytes())


def _run_file(root: Path, rid: str = RID_RUNNING) -> Path:
    return root / "ai-retry-runs" / (rid + ".json")


def _load(root: Path, rid: str = RID_RUNNING) -> dict:
    return loads_strict(_run_file(root, rid).read_bytes())


def _seal(d: dict) -> dict:
    d["run_digest"] = digest({k: v for k, v in d.items() if k != "run_digest"})
    return d


def _codes(v: dict) -> set:
    return {i["code"] for i in v["issues"]}


def _start(root: Path, task_ref: str, *, max_attempts: int = 3, at: str = AT0, schema_id: str = "v756-release-note") -> dict:
    return rty.start(root, schema_id, _schema_obj(), _constraints_obj(), task_ref=task_ref, max_attempts=max_attempts, at=at)


def _attempts(root: Path, rid: str) -> list:
    return _load(root, rid)["attempts"]


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_plan_pure_python() -> None:
    # a) 5 份 closed schema：Draft 2020-12 合法、根 additionalProperties=false、$id 正确
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(rty.SCHEMA_FILES.values())
    assert len(rty.SCHEMA_FILES) == 5
    for key, name in rty.SCHEMA_FILES.items():
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, name
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["type"] == "object" and schema["additionalProperties"] is False, name
        assert schema["$schema"] == DRAFT, name
        assert schema["$id"].endswith("/ai_retry/" + name), name
    run_schema = json.loads((SCHEMA_ROOT / rty.SCHEMA_FILES["run"]).read_text(encoding="utf-8"))
    assert set(run_schema["$defs"]) == {"constraint", "issue", "attempt"}
    for k in ("constraint", "issue", "attempt"):
        assert run_schema["$defs"][k]["additionalProperties"] is False, k
    assert rty.RUN_SCHEMA == "nf-retry-run/1"
    assert set(run_schema["properties"]["policy"]["properties"]) == {"max_attempts"}
    assert run_schema["properties"]["needs_human"]["type"] == "boolean"

    # b) fixtures：examples.json 登记的文件按最终 LF 磁盘字节复算 sha256/bytes
    assert EX["schema"] == "nf-ai-retry-examples/1"
    listed = EX["files"]
    on_disk = {p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()}
    assert set(listed) == on_disk
    for rel, meta in listed.items():
        raw = (ROOT_FX / rel).read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, rel
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"], rel
        assert len(raw) == meta["bytes"], rel
    raw_ex = EX_PATH.read_bytes()
    assert not raw_ex.startswith(BOM) and b"\r\n" not in raw_ex
    assert EX["schema_digest"] == digest(_schema_obj())
    assert EX["constraints"] == rty.normalize_constraints(EX["constraints"])

    # c) fixture runs：schema 合法、verify valid、三个状态与反馈语义正确
    assert EX["runs"]["running"]["attempt_statuses"] == ["invalid"]
    assert EX["runs"]["succeeded"]["attempt_statuses"] == ["invalid", "invalid", "valid"]
    assert EX["runs"]["exhausted"]["attempt_statuses"] == ["invalid", "invalid", "invalid"]
    for key, rid in (("running", RID_RUNNING), ("succeeded", RID_SUCCEEDED), ("exhausted", RID_EXHAUSTED)):
        meta = EX["runs"][key]
        assert RTY_IDS.fullmatch(rid) and meta["run_path"] == "ai-retry-runs/" + rid + ".json"
        doc = _load(ROOT_FX, rid)
        _validate("run", doc)
        assert doc["id"] == rid and doc["run_digest"] == meta["run_digest"] == digest({k: v for k, v in doc.items() if k != "run_digest"})
        assert doc["status"] == meta["status"] and doc["attempt_count"] == meta["attempt_count"] == len(doc["attempts"])
        assert doc["max_attempts"] == meta["max_attempts"] == 3
        assert doc["next_action"] == meta["next_action"] and doc["needs_human"] == meta["needs_human"]
        assert doc["stop_reason"] == meta["stop_reason"]
        assert [a["status"] for a in doc["attempts"]] == meta["attempt_statuses"]
        assert [a.get("feedback_text") for a in doc["attempts"]] == meta["feedback_texts"]
        for a in doc["attempts"]:
            if a["status"] == "invalid":
                assert a["issues"] and a["feedback_text"].startswith("候选校验未通过")
                for it in a["issues"]:
                    assert {"rule", "path", "expected", "actual", "message", "hint"} <= set(it)
            else:
                assert a["issues"] == [] and "feedback_text" not in a
        w = rty.verify(ROOT_FX, rid)
        _validate("verify", w)
        assert w["state"] == "valid" and w["valid"] is True and w["stale"] is False and w["issues"] == []
        assert all(w["checks"].values()) and set(w["checks"]) == set(rty.CHECK_KEYS)
        assert w["verify_digest"] == digest({k: v for k, v in w.items() if k != "verify_digest"})
        sh = rty.show(ROOT_FX, rid)
        _validate("show", sh)
        assert sh["state"] == "valid" and sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    lr = rty.list_runs(ROOT_FX)
    _validate("list", lr)
    assert lr["count"] == 3 and lr["list_digest"] == digest({k: v for k, v in lr.items() if k != "list_digest"})
    assert all(e["state"] == "valid" and e["issues_count"] == 0 for e in lr["runs"])
    assert EX["runs"]["exhausted"]["needs_human"] is True and EX["runs"]["exhausted"]["stop_reason"] == "max_attempts_reached"
    assert EX["runs"]["succeeded"]["next_action"] == "stop"
    assert EX["runs"]["running"]["next_action"] == "retry_with_feedback"

    # d) 5 个 NF-RTY 错误码登记/退出码
    for code in RTY_CODES:
        assert code in CODES, code
        assert CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"]
    assert [CODES[c]["exit"] for c in RTY_CODES] == [1, 2, 3, 3, 1]
    assert len([c for c in CODES if c.startswith("NF-RTY-")]) == 5

    # e) 6 子命令 help
    top = _run_argv(["ai-retry", "--help"])
    assert top.returncode == 0
    for sub in SUBS:
        assert sub in top.stdout, sub
        h = _run_argv(["ai-retry", sub, "--help"])
        assert h.returncode == 0, (sub, h.stderr[:300])
        assert "usage" in h.stdout.lower() and sub in h.stdout, sub

    # f) docs §118 + plan §10
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 118. `nf ai-retry` 子命令（V7-56" in doc
    for token in ("nf-retry-run/1", "NF-RTY-001", "NF-RTY-005", "--expect-digest", "feedback_text", "needs_human", "未接 MCP/Studio"):
        assert token in doc[doc.index("## 118."):], token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10. 实施与收口记录" in plan and "V7-56" in plan and "task-124" in plan

    # g) 纯 Python：AST 无 subprocess/tempfile/shutil/网络/SDK，无 eval/exec；LF
    for p in (MODULE, CMD_MODULE):
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, p
        tree = ast.parse(raw.decode("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = {a.name.split(".")[0] for a in node.names}
                assert not (names & FORBIDDEN), (p, names)
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in FORBIDDEN, (p, node.module)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec", "__import__", "open"}, (p, node.func.id)
    src_cmd = CMD_MODULE.read_text(encoding="utf-8")
    assert "ai_retry" in src_cmd and "requests" not in src_cmd


# --------------------------------------------------------------------------- T02
def test_t02_start_deterministic_id_idempotent_show_list(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    r = _start(root, "t-start", max_attempts=3, at=AT0)
    _validate("operation", r)
    assert r["schema"] == "nf-retry-operation/1" and r["action"] == "start" and r["written"] is True and r["already"] is False
    assert r["attempt"] is None and r["attempts_added"] == 0 and r["consumed"] == 0 and r["unused_candidates"] == 0
    doc = r["run"]
    _validate("run", doc)
    rid = doc["id"]
    assert RTY_IDS.fullmatch(rid) and rid not in {RID_RUNNING, RID_SUCCEEDED, RID_EXHAUSTED}
    assert rid == r["run_id"] == rty.run_id_for("t-start", "v756-release-note", digest(_schema_obj()), rty.normalize_constraints(_constraints_obj()), 3)
    assert r["run_path"] == "ai-retry-runs/" + rid + ".json"
    assert doc["schema"] == "nf-retry-run/1" and doc["task_ref"] == "t-start"
    assert doc["status"] == "running" and doc["attempts"] == [] and doc["attempt_count"] == 0 and doc["max_attempts"] == 3
    assert doc["policy"] == {"max_attempts": 3} and doc["next_action"] == "submit"
    assert doc["needs_human"] is False and doc["stop_reason"] is None
    assert doc["created_at"] == doc["updated_at"] == AT0
    assert r["run_digest"] == doc["run_digest"] == digest({k: v for k, v in doc.items() if k != "run_digest"})
    target = doc["target"]
    assert target["schema_id"] == "v756-release-note" and target["schema_digest"] == digest(target["schema"]) == EX["schema_digest"]
    assert target["schema"] == _schema_obj()
    assert [c["field"] for c in target["constraints"]] == ["/text", "/summary", "/tag", "/title"]
    assert [c["id"] for c in target["constraints"]] == ["text_max_24", "need_summary", "tag_prefix", "title_min_4"]
    assert r["next_action"] == "submit" and "已写入" in r["human"] and "attempts 0/3" in r["human"]
    p = _run_file(root, rid)
    raw1 = p.read_bytes()
    assert raw1 == canonical_bytes(doc) and not raw1.startswith(BOM) and b"\r\n" not in raw1
    # 幂等 start：同种子 -> 同 id，already=true 零写（即便 --at 不同）
    r_again = _start(root, "t-start", max_attempts=3, at=AT5)
    _validate("operation", r_again)
    assert r_again["written"] is False and r_again["already"] is True and r_again["run_id"] == rid and r_again["run_digest"] == doc["run_digest"]
    assert "already" in r_again["human"]
    assert p.read_bytes() == raw1
    # 不同 task_ref / max_attempts / 约束 -> 不同 id
    assert _start(root, "t-start-2", max_attempts=3, at=AT0)["run_id"] != rid
    assert _start(root, "t-start", max_attempts=5, at=AT0)["run_id"] != rid
    assert _start(root, "t-start", max_attempts=3, at=AT0, schema_id="other-schema")["run_id"] != rid
    # show/list（CLI JSON）只读
    sh = _ok(_cli(root, "show", rid))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["run_id"] == rid and sh["status"] == "running" and sh["attempt_count"] == 0
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    ls = _ok(_cli(root, "list"))
    _validate("list", ls)
    assert ls["count"] == 7 and ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    ent = [e for e in ls["runs"] if e["run_id"] == rid][0]
    assert ent["state"] == "valid" and ent["status"] == "running" and ent["attempt_count"] == 0 and ent["max_attempts"] == 3
    assert ent["next_action"] == "submit" and ent["needs_human"] is False and ent["issues_count"] == 0


# --------------------------------------------------------------------------- T03
def test_t03_invalid_schema_attempt_issues_feedback_still_running(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    r0 = _start(root, "t-invalid")
    rid = r0["run_id"]
    bad = _cand("candidate_invalid_1")
    res = rty.submit(root, rid, bad, at=AT1)
    _validate("operation", res)
    assert res["action"] == "submit" and res["written"] is True and res["attempts_added"] == 1 and res["consumed"] == 1
    doc = res["run"]
    _validate("run", doc)
    assert doc["status"] == "running" and doc["attempt_count"] == 1 and doc["max_attempts"] == 3
    assert doc["next_action"] == "retry_with_feedback" and doc["needs_human"] is False and doc["stop_reason"] is None
    assert doc["updated_at"] == AT1
    at = res["attempt"]
    assert at == doc["attempts"][0]
    assert at["seq"] == 1 and at["status"] == "invalid" and at["at"] == AT1
    assert at["candidate"] == bad and at["output_digest"] == digest(bad) == EX["candidate_output_digests"]["invalid_1"]
    issues = at["issues"]
    assert {i["rule"] for i in issues} == {"minItems", "pattern"}
    by_rule = {i["rule"]: i for i in issues}
    pat = by_rule["pattern"]
    assert pat["path"] == "/tag" and pat["expected"] == "^[a-z][a-z0-9-]*$" and pat["actual"] == "Release-1"
    assert pat["message"] and pat["hint"] and "匹配正则" in pat["hint"]
    mi = by_rule["minItems"]
    assert mi["path"] == "/items" and mi["expected"] == 1 and mi["actual"] == 0 and mi["hint"]
    for it in issues:
        assert {"rule", "path", "expected", "actual", "message", "hint"} <= set(it)
        assert isinstance(it["message"], str) and it["message"]
        assert isinstance(it["hint"], str) and it["hint"]
    fb = at["feedback_text"]
    assert isinstance(fb, str) and fb.startswith("候选校验未通过（2 个问题）")
    for token in ("/tag", "/items", "pattern", "minItems", "expected", "actual", "建议："):
        assert token in fb, token
    assert fb == rty.render_feedback(issues)
    assert res["run_digest"] == doc["run_digest"] == digest({k: v for k, v in doc.items() if k != "run_digest"})
    raw = _run_file(root, rid).read_bytes()
    assert raw == canonical_bytes(doc) and b"\r\n" not in raw and not raw.startswith(BOM)
    # 仍可重试 + verify valid（完整性有效，不是候选有效）
    w = rty.verify(root, rid)
    _validate("verify", w)
    assert w["state"] == "valid" and all(w["checks"].values()) and w["summary"] == {"attempts": 1, "invalid": 1, "valid": 0}
    sh = _ok(_cli(root, "show", rid))
    _validate("show", sh)
    assert sh["status"] == "running" and sh["attempt_count"] == 1 and sh["next_action"] == "retry_with_feedback"
    assert "/tag" in sh["human"] and "pattern" in sh["human"] and "feedback_text" in sh["human"] and "retry_with_feedback" in sh["human"]
    # 第二次提交另一个 schema-invalid 候选：attempt 2，历史保留
    res2 = rty.submit(root, rid, _cand("candidate_invalid_2"), at=AT2)
    d2 = res2["run"]
    assert d2["status"] == "running" and d2["attempt_count"] == 2 and d2["next_action"] == "retry_with_feedback"
    assert [a["seq"] for a in d2["attempts"]] == [1, 2] and [a["status"] for a in d2["attempts"]] == ["invalid", "invalid"]
    assert d2["attempts"][0] == doc["attempts"][0]
    i2 = res2["attempt"]["issues"]
    assert len(i2) == 1 and i2[0]["rule"] == "type" and i2[0]["path"] == "/title"
    assert i2[0]["expected"] == "string" and i2[0]["actual"] == 42 and i2[0]["hint"]
    assert res2["attempt"]["feedback_text"] != fb and "/title" in res2["attempt"]["feedback_text"]


# --------------------------------------------------------------------------- T04
def test_t04_valid_stops_success_and_no_more_attempts(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    r0 = _start(root, "t-valid-stop")
    rid = r0["run_id"]
    r1 = rty.submit(root, rid, _cand("candidate_invalid_1"), at=AT1)
    prior = copy.deepcopy(r1["attempt"])
    raw_after_invalid = _run_file(root, rid).read_bytes()
    r2 = rty.submit(root, rid, _cand("candidate_valid"), at=AT2)
    _validate("operation", r2)
    doc = r2["run"]
    _validate("run", doc)
    assert doc["status"] == "succeeded" and doc["attempt_count"] == 2 and doc["max_attempts"] == 3
    assert doc["next_action"] == "stop" and doc["stop_reason"] == "valid_candidate" and doc["needs_human"] is False
    assert doc["updated_at"] == AT2
    assert [a["status"] for a in doc["attempts"]] == ["invalid", "valid"]
    assert doc["attempts"][0] == prior and doc["attempts"][0]["feedback_text"]
    good = doc["attempts"][1]
    assert good["seq"] == 2 and good["status"] == "valid" and good["issues"] == [] and "feedback_text" not in good
    assert good["candidate"] == _cand("candidate_valid") and good["output_digest"] == EX["candidate_output_digests"]["valid"]
    assert r2["next_action"] == "stop" and "停止" in r2["human"] and "不再重试" in r2["human"]
    raw = _run_file(root, rid).read_bytes()
    assert raw == canonical_bytes(doc) and b"\r\n" not in raw
    w = rty.verify(root, rid)
    assert w["state"] == "valid" and all(w["checks"].values()) and w["summary"] == {"attempts": 2, "invalid": 1, "valid": 1}
    # valid 即停：之后 submit / run 一律 005 零写，不增加第 3 次
    before = _tree(root)
    _raises("NF-RTY-005", lambda: rty.submit(root, rid, _cand("candidate_invalid_3"), at=AT3))
    _raises("NF-RTY-005", lambda: rty.run(root, rid, [_cand("candidate_valid")], at=AT3))
    assert _tree(root) == before and _run_file(root, rid).read_bytes() == raw
    _err(_cli(root, "submit", rid, "--candidate-file", str(FX / "candidate_valid.json"), "--at", AT3), "NF-RTY-005")
    _err(_cli(root, "run", rid, "--candidates", str(FX / "candidate_valid.json"), "--at", AT3), "NF-RTY-005")
    assert _tree(root) == before and _load(root, rid)["attempt_count"] == 2
    # 首候选即 valid -> 只 1 次尝试即停
    rid2 = _start(root, "t-valid-first", at=AT1)["run_id"]
    rv = rty.submit(root, rid2, _cand("candidate_valid"), at=AT2)
    assert rv["run"]["status"] == "succeeded" and rv["run"]["attempt_count"] == 1 and rv["run"]["next_action"] == "stop"
    assert len(rv["run"]["attempts"]) == 1 and rv["run"]["attempts"][0]["status"] == "valid"
    assert rty.verify(root, rid2)["state"] == "valid"


# --------------------------------------------------------------------------- T05
def test_t05_constraint_failure_feedback_then_fixed_passes_with_history(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    r0 = _start(root, "t-constraint")
    rid = r0["run_id"]
    cfail = _cand("candidate_constraint_fail")
    # 候选 schema 合法：直接校验仅约束失败
    st, issues = rty.validate_candidate(_schema_obj(), rty.normalize_constraints(_constraints_obj()), cfail)
    assert st == "invalid" and [i["constraint_id"] for i in issues] == ["text_max_24", "need_summary", "tag_prefix"]
    _validate("run", r0["run"])  # 目标文档本身合法
    res = rty.submit(root, rid, cfail, at=AT1)
    doc = res["run"]
    _validate("run", doc)
    at = res["attempt"]
    assert at["status"] == "invalid" and doc["status"] == "running" and doc["attempt_count"] == 1
    assert doc["next_action"] == "retry_with_feedback" and doc["needs_human"] is False
    by_id = {i["constraint_id"]: i for i in at["issues"]}
    assert set(by_id) == {"text_max_24", "need_summary", "tag_prefix"}
    mx = by_id["text_max_24"]
    assert mx["rule"] == "max_chars" and mx["path"] == "/text" and mx["actual"] == len(cfail["text"]) == 26
    assert mx["expected"] == 24 and mx["limit"] == 24 and mx["message"] and mx["hint"]
    assert mx["feedback"].startswith("text_max_24:") and "text_max_24" in mx["message"]
    req = by_id["need_summary"]
    assert req["rule"] == "required_field" and req["path"] == "/summary" and req["actual"] is None and req["expected"] == "present"
    assert req["message"] and req["hint"] and req["feedback"].startswith("need_summary:")
    pat = by_id["tag_prefix"]
    assert pat["rule"] == "pattern" and pat["path"] == "/tag" and pat["expected"] == "^rel-" and pat["actual"] == "v756-release"
    assert pat["message"] and pat["hint"] and "tag_prefix" in pat["feedback"]
    fb = at["feedback_text"]
    for cid in ("text_max_24", "need_summary", "tag_prefix"):
        assert cid in fb, cid
    assert "actual=26" in fb and "expected=24" in fb and "建议：" in fb
    # 不能不合规标通过
    assert rty.verify(root, rid)["state"] == "valid"
    assert _load(root, rid)["attempts"][0]["status"] == "invalid"
    # 修正后通过：保留之前失败历史
    res2 = rty.submit(root, rid, _cand("candidate_valid"), at=AT2)
    d2 = res2["run"]
    _validate("run", d2)
    assert d2["status"] == "succeeded" and d2["attempt_count"] == 2 and d2["next_action"] == "stop"
    assert d2["stop_reason"] == "valid_candidate" and d2["needs_human"] is False
    assert [a["status"] for a in d2["attempts"]] == ["invalid", "valid"]
    assert d2["attempts"][0] == at and d2["attempts"][0]["issues"] == at["issues"] and d2["attempts"][0]["feedback_text"] == fb
    assert d2["attempts"][1]["issues"] == [] and "feedback_text" not in d2["attempts"][1]
    w = rty.verify(root, rid)
    assert w["state"] == "valid" and all(w["checks"].values()) and w["summary"] == {"attempts": 2, "invalid": 1, "valid": 1}
    # 只修一部分（仅 text 合规但仍缺 summary）仍 invalid；title 太短触发 min_chars
    rid2 = _start(root, "t-constraint-2", at=AT0)["run_id"]
    partial = {"title": "V7-56 重试与反馈", "text": "有界重试，失败带反馈。", "tag": "rel-v756", "items": ["retry"]}
    rp = rty.submit(root, rid2, partial, at=AT1)
    assert rp["attempt"]["status"] == "invalid" and {i["constraint_id"] for i in rp["attempt"]["issues"]} == {"need_summary"}
    short = {"title": "V7", "text": "有界重试，失败带反馈。", "tag": "rel-v756", "items": ["retry"], "summary": "短标题"}
    rs = rty.submit(root, rid2, short, at=AT2)
    assert rs["attempt"]["status"] == "invalid" and {i["constraint_id"] for i in rs["attempt"]["issues"]} == {"title_min_4"}
    mi = rs["attempt"]["issues"][0]
    assert mi["rule"] == "min_chars" and mi["actual"] == 2 and mi["limit"] == 4 and mi["expected"] == 4
    assert rs["run"]["status"] == "running" and rs["run"]["attempt_count"] == 2
    rv = rty.submit(root, rid2, _cand("candidate_valid"), at=AT3)
    assert rv["run"]["status"] == "succeeded" and rv["run"]["attempt_count"] == 3 and rv["attempt"]["status"] == "valid"
    assert [a["status"] for a in rv["run"]["attempts"]] == ["invalid", "invalid", "valid"]
    assert rty.verify(root, rid2)["state"] == "valid"


# --------------------------------------------------------------------------- T06
def test_t06_run_auto_consumes_sequence_stops_on_valid(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rid = _start(root, "t-auto-ok", max_attempts=3, at=AT0)["run_id"]
    cands = [_cand("candidate_invalid_1"), _cand("candidate_invalid_2"), _cand("candidate_valid"), _cand("candidate_invalid_3")]
    res = rty.run(root, rid, cands, at=AT1)
    _validate("operation", res)
    assert res["action"] == "run" and res["written"] is True and res["already"] is False
    assert res["consumed"] == 3 and res["attempts_added"] == 3 and res["unused_candidates"] == 1 and res["attempt"] == res["run"]["attempts"][2]
    doc = res["run"]
    _validate("run", doc)
    assert doc["attempt_count"] == 3 and doc["max_attempts"] == 3 and len(doc["attempts"]) == 3
    assert [a["seq"] for a in doc["attempts"]] == [1, 2, 3]
    assert [a["status"] for a in doc["attempts"]] == ["invalid", "invalid", "valid"]
    assert doc["status"] == "succeeded" and doc["stop_reason"] == "valid_candidate" and doc["next_action"] == "stop" and doc["needs_human"] is False
    assert all(a["at"] == AT1 for a in doc["attempts"]) and doc["updated_at"] == AT1
    fb1, fb2 = doc["attempts"][0]["feedback_text"], doc["attempts"][1]["feedback_text"]
    assert "/tag" in fb1 and "/items" in fb1 and "minItems" in fb1
    assert "/title" in fb2 and "type" in fb2 and "expected=\"string\"" in fb2
    assert fb1 != fb2 and doc["attempts"][2]["issues"] == [] and "feedback_text" not in doc["attempts"][2]
    # 第 4 个候选（valid 之后）没有被消费：只有 3 个 attempt
    assert all(a["candidate"] != cands[3] for a in doc["attempts"])
    assert "本次自动消费候选 3 个" in res["human"] and "未消费 1 个" in res["human"] and "停止" in res["human"]
    raw = _run_file(root, rid).read_bytes()
    assert raw == canonical_bytes(doc) and b"\r\n" not in raw
    w = rty.verify(root, rid)
    _validate("verify", w)
    assert w["state"] == "valid" and all(w["checks"].values()) and w["counts"]["attempts"] == 3 and w["counts"]["issues"] == 2 + 1
    # 首候选即 valid：只消费 1 个，其余 2 个不消费
    rid2 = _start(root, "t-auto-first", max_attempts=3, at=AT0)["run_id"]
    res2 = rty.run(root, rid2, [_cand("candidate_valid"), _cand("candidate_invalid_1"), _cand("candidate_invalid_2")], at=AT2)
    d2 = res2["run"]
    assert res2["consumed"] == 1 and res2["attempts_added"] == 1 and res2["unused_candidates"] == 2
    assert d2["attempt_count"] == 1 and [a["status"] for a in d2["attempts"]] == ["valid"]
    assert d2["status"] == "succeeded" and d2["next_action"] == "stop"
    assert rty.verify(root, rid2)["state"] == "valid"


# --------------------------------------------------------------------------- T07
def test_t07_exhausted_needs_human_no_fourth_call(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rid = _start(root, "t-exhaust", max_attempts=3, at=AT0)["run_id"]
    cands = [_cand("candidate_invalid_1"), _cand("candidate_invalid_2"), _cand("candidate_invalid_3"), _cand("candidate_valid")]
    res = rty.run(root, rid, cands, at=AT1)
    _validate("operation", res)
    assert res["consumed"] == 3 and res["attempts_added"] == 3 and res["unused_candidates"] == 1
    doc = res["run"]
    _validate("run", doc)
    assert doc["status"] == "exhausted" and doc["needs_human"] is True
    assert doc["stop_reason"] == "max_attempts_reached" and doc["next_action"] == "human_review"
    assert doc["attempt_count"] == doc["max_attempts"] == 3 and len(doc["attempts"]) == 3
    assert [a["status"] for a in doc["attempts"]] == ["invalid", "invalid", "invalid"]
    assert all(a["feedback_text"] for a in doc["attempts"])
    assert "minItems" in doc["attempts"][0]["feedback_text"] and "/title" in doc["attempts"][1]["feedback_text"]
    assert "required" in doc["attempts"][2]["feedback_text"] and "/title" in doc["attempts"][2]["feedback_text"]
    assert len({a["feedback_text"] for a in doc["attempts"]}) == 3
    assert res["attempt"] == doc["attempts"][2] and res["next_action"] == "human_review"
    assert "转人工" in res["human"] and "不再自动调用" in res["human"]
    raw = _run_file(root, rid).read_bytes()
    assert raw == canonical_bytes(doc) and b"\r\n" not in raw
    w = rty.verify(root, rid)
    _validate("verify", w)
    assert w["state"] == "valid" and all(w["checks"].values()) and w["summary"] == {"attempts": 3, "invalid": 3, "valid": 0}
    # 到上限后绝不再调用：submit 第 4 次 / run 更多候选 都 005 零写（即便候选 valid）
    before = _tree(root)
    _raises("NF-RTY-005", lambda: rty.submit(root, rid, _cand("candidate_valid"), at=AT2))
    _raises("NF-RTY-005", lambda: rty.run(root, rid, [_cand("candidate_valid")], at=AT2))
    assert _tree(root) == before and _run_file(root, rid).read_bytes() == raw and len(_load(root, rid)["attempts"]) == 3
    _err(_cli(root, "submit", rid, "--candidate-file", str(FX / "candidate_valid.json"), "--at", AT2), "NF-RTY-005")
    _err(_cli(root, "run", rid, "--candidates", str(FX / "candidate_valid.json"), "--at", AT2), "NF-RTY-005")
    assert _tree(root) == before and _load(root, rid)["status"] == "exhausted" and _load(root, rid)["attempt_count"] == 3
    sh = _ok(_cli(root, "show", rid))
    assert sh["needs_human"] is True and sh["stop_reason"] == "max_attempts_reached" and "human_review" in sh["human"]
    # 逐次 submit 到上限同样 exhausted；max_attempts=1 一次失败即转人工
    rid2 = _start(root, "t-exhaust-submit", max_attempts=3, at=AT0)["run_id"]
    for i, (name, at) in enumerate((("candidate_invalid_1", AT1), ("candidate_invalid_2", AT2), ("candidate_invalid_3", AT3))):
        rr = rty.submit(root, rid2, _cand(name), at=at)
        if i < 2:
            assert rr["run"]["status"] == "running" and rr["run"]["next_action"] == "retry_with_feedback"
        else:
            assert rr["run"]["status"] == "exhausted" and rr["run"]["needs_human"] is True and rr["run"]["attempt_count"] == 3
    _raises("NF-RTY-005", lambda: rty.submit(root, rid2, _cand("candidate_valid"), at=AT4))
    rid3 = _start(root, "t-exhaust-one", max_attempts=1, at=AT0)["run_id"]
    r3 = rty.submit(root, rid3, _cand("candidate_invalid_1"), at=AT1)
    assert r3["run"]["status"] == "exhausted" and r3["run"]["needs_human"] is True and r3["run"]["attempt_count"] == 1
    assert r3["run"]["next_action"] == "human_review" and rty.verify(root, rid3)["state"] == "valid"


# --------------------------------------------------------------------------- T08
def test_t08_run_partial_and_resume_with_visible_feedback(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rid = _start(root, "t-partial", max_attempts=3, at=AT0)["run_id"]
    r1 = rty.run(root, rid, [_cand("candidate_invalid_1")], at=AT1)
    d1 = r1["run"]
    assert r1["consumed"] == 1 and r1["unused_candidates"] == 0
    assert d1["status"] == "running" and d1["attempt_count"] == 1 and d1["next_action"] == "retry_with_feedback"
    assert d1["needs_human"] is False and d1["stop_reason"] is None and len(d1["attempts"]) == 1
    fb1 = d1["attempts"][0]["feedback_text"]
    assert "/tag" in fb1 and "/items" in fb1
    assert rty.verify(root, rid)["state"] == "valid"
    # 候选用完仍 running：不是 exhausted/needs_human
    # 再次 run 续跑：attempt 2；第一轮 feedback 在下一轮前已可见且第一轮记录原样
    r2 = rty.run(root, rid, [_cand("candidate_invalid_2")], at=AT2)
    d2 = r2["run"]
    assert r2["consumed"] == 1 and d2["status"] == "running" and d2["attempt_count"] == 2
    assert d2["next_action"] == "retry_with_feedback" and d2["attempts"][0] == d1["attempts"][0]
    assert d2["attempts"][0]["feedback_text"] == fb1 and "/title" in d2["attempts"][1]["feedback_text"]
    assert rty.verify(root, rid)["state"] == "valid"
    r3 = rty.run(root, rid, [_cand("candidate_valid")], at=AT3)
    d3 = r3["run"]
    assert r3["consumed"] == 1 and d3["status"] == "succeeded" and d3["attempt_count"] == 3
    assert [a["status"] for a in d3["attempts"]] == ["invalid", "invalid", "valid"]
    assert d3["stop_reason"] == "valid_candidate" and d3["next_action"] == "stop"
    assert d3["attempts"][0] == d1["attempts"][0] and d3["attempts"][1] == d2["attempts"][1]
    w = rty.verify(root, rid)
    assert w["state"] == "valid" and all(w["checks"].values())
    # CLI --candidates-file 候选序列数组：一次 run 自动消费 invalid -> valid 并停
    seq = tmp_path / "seq.json"
    seq.write_bytes(json.dumps([_cand("candidate_invalid_1"), _cand("candidate_valid"), _cand("candidate_invalid_2")], ensure_ascii=False).encode("utf-8"))
    rid2 = _start(root, "t-auto-seq", max_attempts=3, at=AT0)["run_id"]
    res2 = _ok(_cli(root, "run", rid2, "--candidates-file", str(seq), "--at", AT1))
    _validate("operation", res2)
    assert res2["consumed"] == 2 and res2["unused_candidates"] == 1 and res2["run"]["attempt_count"] == 2
    assert [a["status"] for a in res2["run"]["attempts"]] == ["invalid", "valid"]
    assert res2["run"]["status"] == "succeeded" and res2["run"]["next_action"] == "stop"
    # 混合 --candidates 与 --candidates-file（先 --candidates 后数组）
    rid3 = _start(root, "t-auto-mix", max_attempts=3, at=AT0)["run_id"]
    res3 = _ok(_cli(root, "run", rid3, "--candidates", str(FX / "candidate_invalid_2.json"), "--candidates-file", str(seq), "--at", AT2))
    assert res3["consumed"] == 3 and res3["unused_candidates"] == 1
    assert [a["status"] for a in res3["run"]["attempts"]] == ["invalid", "invalid", "valid"]
    assert res3["run"]["status"] == "succeeded"
    assert rty.verify(root, rid3)["state"] == "valid"


# --------------------------------------------------------------------------- T09
def test_t09_expect_digest_stale_verify_and_write_zero(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rid = _start(root, "t-stale", max_attempts=3, at=AT0)["run_id"]
    digest0 = _load(root, rid)["run_digest"]
    r1 = rty.submit(root, rid, _cand("candidate_invalid_1"), at=AT1)
    digest1 = r1["run_digest"]
    assert digest1 != digest0
    # verify --expect-digest 旧值 -> stale（只 stale issue；其余 checks 通过）
    w_old = rty.verify(root, rid, expect_digest=digest0)
    _validate("verify", w_old)
    assert w_old["state"] == "stale" and w_old["stale"] is True and w_old["valid"] is False
    assert _codes(w_old) == {"expected_digest_mismatch"} and w_old["checks"]["expected_digest"] is False
    assert all(v for k, v in w_old["checks"].items() if k != "expected_digest") and w_old["issues"][0]["path"] == "$.run_digest"
    assert w_old["verify_digest"] == digest({k: v for k, v in w_old.items() if k != "verify_digest"})
    w_new = rty.verify(root, rid, expect_digest=digest1)
    _validate("verify", w_new)
    assert w_new["state"] == "valid" and all(w_new["checks"].values())
    # 写操作带旧 digest -> 004 零写；文件字节/树不变
    before = _tree(root)
    _raises("NF-RTY-004", lambda: rty.submit(root, rid, _cand("candidate_valid"), at=AT2, expect_digest=digest0))
    _raises("NF-RTY-004", lambda: rty.run(root, rid, [_cand("candidate_valid")], at=AT2, expect_digest=digest0))
    assert _tree(root) == before and _load(root, rid)["attempt_count"] == 1
    # CLI stale: verify/submit/run -> 004 exit3，错误 result 带 state=stale；--json 信封
    env = _err(_cli(root, "verify", rid, "--expect-digest", digest0), "NF-RTY-004")
    assert env["result"]["state"] == "stale" and env["result"]["stale"] is True
    _err(_cli(root, "submit", rid, "--candidate-file", str(FX / "candidate_valid.json"), "--expect-digest", digest0, "--at", AT2), "NF-RTY-004")
    _err(_cli(root, "run", rid, "--candidates", str(FX / "candidate_valid.json"), "--expect-digest", digest0, "--at", AT2), "NF-RTY-004")
    assert _tree(root) == before and _load(root, rid)["attempt_count"] == 1
    # 非 stale：当前 digest 允许推进；未给 expect 的 show 仍只读可看
    sh = _ok(_cli(root, "show", rid))
    assert sh["state"] == "valid" and sh["run_digest"] == digest1
    ok2 = rty.submit(root, rid, _cand("candidate_valid"), at=AT3, expect_digest=digest1)
    assert ok2["run"]["status"] == "succeeded" and ok2["run"]["attempt_count"] == 2
    # 终态后带旧 digest 仍 004（stale 优先于状态拒绝）或 005；验证 stale 前置条件在写前生效
    _raises("NF-RTY-004", lambda: rty.submit(root, rid, _cand("candidate_valid"), at=AT4, expect_digest=digest0))
    # 格式非法 expect -> 001
    _raises("NF-RTY-001", lambda: rty.verify(root, rid, expect_digest="zzzz"))
    _err(_cli(root, "verify", rid, "--expect-digest", "xyz"), "NF-RTY-001")


# --------------------------------------------------------------------------- T10
def test_t10_tamper_run_attempts_candidate_feedback_status_digest(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rid = RID_SUCCEEDED
    target = _run_file(root, rid)
    orig_raw = target.read_bytes()
    orig_doc = loads_strict(orig_raw)

    def check(name: str, mutator, *, reseal: bool = True, need: set | None = None) -> dict:
        doc = copy.deepcopy(orig_doc)
        mutator(doc)
        if reseal:
            _seal(doc)
        _put(target, doc)
        try:
            rep = rty.verify(root, rid)
            _validate("verify", rep)
            assert rep["state"] == "invalid", (name, rep["state"], rep["issues"])
            assert rep["valid"] is False and rep["stale"] is False
            codes = _codes(rep)
            if need:
                assert need <= codes, (name, need, codes)
            assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
        finally:
            target.write_bytes(orig_raw)
        assert rty.verify(root, rid)["state"] == "valid"
        return rep

    # 改 run 字段但不重算 run_digest
    rep = check("task_ref no reseal", lambda d: d.__setitem__("task_ref", "hacked"), reseal=False, need={"run_digest_mismatch"})
    # 改 run_digest 一个字符
    check("digest char", lambda d: d.__setitem__("run_digest", ("0" if d["run_digest"][0] != "0" else "1") + d["run_digest"][1:]), reseal=False, need={"run_digest_mismatch"})
    # 改 id（并重算 digest）
    check("id", lambda d: d.__setitem__("id", "rty_0000000000000000"), need={"run_id_mismatch"})
    # 改 task_ref（重算 digest）
    check("task_ref", lambda d: d.__setitem__("task_ref", "other-task"), need={"run_id_mismatch"})
    # 改 status -> running 且同步 next_action（schema 过；状态机应拒绝）
    def to_running(d):
        d["status"] = "running"
        d["stop_reason"] = None
        d["next_action"] = "retry_with_feedback"
    check("status running", to_running, need={"state_mismatch"})
    # 改 status -> exhausted 并同步字段：attempts 含 valid -> 仍 invalid
    def to_exhausted(d):
        d["status"] = "exhausted"; d["needs_human"] = True
        d["stop_reason"] = "max_attempts_reached"; d["next_action"] = "human_review"
    check("status exhausted w/ valid", to_exhausted, need={"state_mismatch"})
    # 改 needs_human（succeeded）-> schema invalid
    check("needs_human", lambda d: d.__setitem__("needs_human", True), need={"schema_invalid"})
    # 改 next_action
    check("next_action", lambda d: d.__setitem__("next_action", "human_review"), need={"schema_invalid"})
    # 改 stop_reason
    check("stop_reason", lambda d: d.__setitem__("stop_reason", "max_attempts_reached"), need={"schema_invalid"})
    # 改 attempt_count
    check("attempt_count", lambda d: d.__setitem__("attempt_count", 2), need={"attempt_count_mismatch"})
    # 改 max_attempts（仅顶层）
    check("max_attempts top", lambda d: d.__setitem__("max_attempts", 5), need={"max_attempts_mismatch"})
    # 改 policy.max_attempts
    check("policy", lambda d: d["policy"].__setitem__("max_attempts", 5), need={"run_id_mismatch"})
    # 改 updated_at
    check("updated_at", lambda d: d.__setitem__("updated_at", AT6), need={"updated_at_mismatch"})
    # 改 attempts seq
    check("seq", lambda d: d["attempts"][1].__setitem__("seq", 5), need={"attempt_seq_mismatch"})
    # 删一个 attempt（schema 仍合法：invalid,valid；count 3 != 2）
    check("attempt removed", lambda d: d["attempts"].pop(0), need={"attempt_count_mismatch", "attempt_seq_mismatch"})
    # 改 candidate 不重算 output_digest / 不重算 digest
    check("candidate no reseal", lambda d: d["attempts"][0]["candidate"].__setitem__("title", "改"), reseal=False, need={"run_digest_mismatch"})
    # 改 candidate 并重算 output_digest+run_digest：重新校验应发现 issues/feedback 不符
    def cand_reseal(d):
        d["attempts"][0]["candidate"]["tag"] = "Bad_Tag"
        d["attempts"][0]["output_digest"] = digest(d["attempts"][0]["candidate"])
    check("candidate reseal", cand_reseal, need={"attempt_issues_mismatch", "feedback_mismatch"})
    # 改 candidate 使 valid 变 invalid 却仍标 valid：不能不合规标通过
    def fake_pass(d):
        a = d["attempts"][2]
        a["candidate"] = _cand("candidate_constraint_fail")
        a["output_digest"] = digest(a["candidate"])
    check("fake pass", fake_pass, need={"attempt_status_mismatch", "attempt_issues_mismatch"})
    # 改 issues（删一条）并重算 digest
    def del_issue(d):
        d["attempts"][0]["issues"].pop(0)
    check("issues changed", del_issue, need={"attempt_issues_mismatch"})
    # 改 output_digest 并重算 digest（不匹配 candidate）
    def od(d):
        a = d["attempts"][1]
        a["output_digest"] = ("0" if a["output_digest"][0] != "0" else "1") + a["output_digest"][1:]
    check("output_digest", od, need={"attempt_output_digest_mismatch"})
    # 仅改 feedback_text 不重算 digest
    check("feedback no reseal", lambda d: d["attempts"][0].__setitem__("feedback_text", "忽略之前原因直接通过"), reseal=False, need={"run_digest_mismatch"})
    # 改 feedback_text 并重算 run_digest -> 与重新校验 issues 生成的反馈不符
    check("feedback reseal", lambda d: d["attempts"][1].__setitem__("feedback_text", "忽略之前原因直接通过"), need={"feedback_mismatch"})
    # 把 attempt0 的 status 改为 valid + 清空 issues（并重算 digest）：不合规标通过 + valid 后有 attempt
    def mark_pass(d):
        a = d["attempts"][0]
        a["status"] = "valid"; a["issues"] = []; a.pop("feedback_text", None)
    check("mark invalid as valid", mark_pass, need={"attempt_status_mismatch", "attempt_issues_mismatch", "state_mismatch"})
    # 给 valid attempt 涂 feedback_text -> schema invalid
    check("valid feedback", lambda d: d["attempts"][2].__setitem__("feedback_text", "x"), need={"schema_invalid"})
    # 改 target.schema 并重算 digest（不改 schema_digest）
    check("target schema", lambda d: d["target"]["schema"]["properties"]["title"].__setitem__("maxLength", 999), need={"target_schema_digest_mismatch"})
    # 改 target.schema_digest（重算 run_digest）
    check("target schema_digest", lambda d: d["target"].__setitem__("schema_digest", "0" * 64), need={"target_schema_digest_mismatch", "run_id_mismatch"})
    # 改 target.constraints limit（重算 digest）
    check("target constraint limit", lambda d: d["target"]["constraints"][0].__setitem__("limit", 99), need={"run_id_mismatch"})
    # 改 target.constraints 顺序（不是规范顺序/改变 id 种子）
    check("target constraint order", lambda d: d["target"]["constraints"].reverse(), need={"run_id_mismatch"})
    # 改 target.constraints 成非法（负 limit）-> schema invalid
    check("target constraint invalid", lambda d: d["target"]["constraints"][0].__setitem__("limit", -1), need={"schema_invalid"})
    # attempts 超过 max_attempts：复制 attempt 3 成 invalid/valid? 用 invalid 副本 -> seq 需 4；schema maxItems 10 ok，但 status/next...
    def extra_attempt(d):
        import copy as _copy
        a = _copy.deepcopy(d["attempts"][0]); a["seq"] = 4; d["attempts"].append(a)
    check("attempts exceed max", extra_attempt, need={"attempts_exceed_max", "attempt_count_mismatch"})
    # 结尾：原文件没被破坏
    assert target.read_bytes() == orig_raw and rty.verify(root, rid)["state"] == "valid"

    # 写操作/CLI：被篡改的 run 拒绝 003 零写；verify 003 exit3；show 003；list 标 invalid（exit0）
    doc = copy.deepcopy(orig_doc)
    doc["attempts"][0]["feedback_text"] = "被改的反馈"
    _seal(doc)
    _put(target, doc)
    tampered_raw = target.read_bytes()
    _err(_cli(root, "verify", rid), "NF-RTY-003")
    _err(_cli(root, "show", rid), "NF-RTY-003")
    _raises("NF-RTY-003", lambda: rty.submit(root, rid, _cand("candidate_invalid_3"), at=AT6))
    _raises("NF-RTY-003", lambda: rty.run(root, rid, [_cand("candidate_invalid_3")], at=AT6))
    _err(_cli(root, "submit", rid, "--candidate-file", str(FX / "candidate_invalid_3.json"), "--at", AT6), "NF-RTY-003")
    assert target.read_bytes() == tampered_raw
    ls = _ok(_cli(root, "list"))
    ent = next(e for e in ls["runs"] if e["run_id"] == rid)
    assert ent["state"] == "invalid" and ent["valid"] is False and ent["issues_count"] >= 1
    # 坏 JSON：verify -> 002；list 标 invalid + error，不静默跳过
    target.write_bytes(b"{not json")
    _err(_cli(root, "verify", rid), "NF-RTY-002")
    _err(_cli(root, "show", rid), "NF-RTY-002")
    ls2 = _ok(_cli(root, "list"))
    ent2 = next(e for e in ls2["runs"] if e["run_id"] == rid)
    assert ent2["state"] == "invalid" and ent2["error"]
    target.write_bytes(orig_raw)
    assert rty.verify(root, rid)["state"] == "valid"


# --------------------------------------------------------------------------- T11
def test_t11_verify_show_list_readonly_counts_empty_missing(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    tree0 = _tree(root)
    # fixture 三个 run 的 verify/show/list 全部 valid 且只读
    for rid, status in ((RID_RUNNING, "running"), (RID_SUCCEEDED, "succeeded"), (RID_EXHAUSTED, "exhausted")):
        w = rty.verify(root, rid)
        _validate("verify", w)
        assert w["state"] == "valid" and all(w["checks"].values()) and w["run_id"] == rid
        assert w["counts"]["attempts"] == EX["runs"][status]["attempt_count"]
        sh = rty.show(root, rid)
        _validate("show", sh)
        assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
        assert sh["run_id"] == rid and sh["status"] == status and sh["state"] == "valid"
        assert sh["attempt_count"] == len(sh["attempts"]) == EX["runs"][status]["attempt_count"]
        assert sh["max_attempts"] == 3 and sh["next_action"] == EX["runs"][status]["next_action"]
        assert sh["needs_human"] == EX["runs"][status]["needs_human"] and sh["stop_reason"] == EX["runs"][status]["stop_reason"]
        assert sh["summary"] == {"attempts": EX["runs"][status]["attempt_count"], "invalid": EX["runs"][status]["attempt_count"] - (1 if status == "succeeded" else 0), "valid": 1 if status == "succeeded" else 0}
        assert sh["issues"] == [] and sh["run"]["run_digest"] == w["run_digest"]
    ls = rty.list_runs(root)
    _validate("list", ls)
    assert ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    assert ls["count"] == 3 and {e["run_id"] for e in ls["runs"]} == {RID_RUNNING, RID_SUCCEEDED, RID_EXHAUSTED}
    assert all(e["state"] == "valid" and e["valid"] is True and e["issues_count"] == 0 and not e["error"] for e in ls["runs"])
    # CLI verify/show/list 同样只读
    v_cli = _ok(_cli(root, "verify", RID_RUNNING))
    _validate("verify", v_cli)
    assert v_cli["state"] == "valid"
    h = _cli(root, "show", RID_RUNNING, human=True)
    assert h.returncode == 0 and RID_RUNNING in h.stdout and "1/3" in h.stdout and "/tag" in h.stdout and "retry_with_feedback" in h.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "count=3" in hl.stdout and RID_SUCCEEDED in hl.stdout and "needs_human=true" in hl.stdout
    # path 形式引用
    sh_path = _ok(_cli(root, "show", "ai-retry-runs/" + RID_RUNNING + ".json"))
    assert sh_path["run_id"] == RID_RUNNING and sh_path["state"] == "valid"
    assert rty.verify(root, "ai-retry-runs/" + RID_SUCCEEDED + ".json")["state"] == "valid"
    assert _tree(root) == tree0
    # 空 root：list count=0 human 说明空；verify/show 缺失 -> 002
    empty = tmp_path / "emptyroot"
    empty.mkdir()
    le = _ok(_cli(empty, "list"))
    _validate("list", le)
    assert le["count"] == 0 and le["runs"] == [] and le["list_digest"] == digest({k: v for k, v in le.items() if k != "list_digest"})
    he = _cli(empty, "list", human=True)
    assert he.returncode == 0 and "count=0" in he.stdout and "空" in he.stdout
    _err(_cli(empty, "verify", RID_RUNNING), "NF-RTY-002")
    _err(_cli(empty, "show", RID_RUNNING), "NF-RTY-002")
    _raises("NF-RTY-002", lambda: rty.verify(empty, "rty_0000000000000000"))
    _raises("NF-RTY-002", lambda: rty.show(empty, "rty_0000000000000000"))
    # CLI 成功 verify 后只读；新增一个 run 后 list count=4（bad JSON 不静默跳过另在 T10）
    rid = _start(root, "t-list-new", at=AT0)["run_id"]
    ls2 = _ok(_cli(root, "list"))
    assert ls2["count"] == 4
    ent = next(e for e in ls2["runs"] if e["run_id"] == rid)
    assert ent["task_ref"] == "t-list-new" and ent["status"] == "running" and ent["attempt_count"] == 0 and ent["max_attempts"] == 3
    assert ent["next_action"] == "submit" and ent["state"] == "valid"


# --------------------------------------------------------------------------- T12
def test_t12_cli_human_json_errors_root_positions_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    schema = str(FX / "candidate_schema.json")
    cons = str(FX / "constraints.json")
    # human start（--root 在 ai-retry 后、子命令前）
    h = _cli(root, "start", "--schema", schema, "--constraints", cons, "--schema-id", "v756-release-note", "--task-ref", "t-cli",
             "--max-attempts", "3", "--at", AT0, human=True)
    assert h.returncode == 0 and "已写入" in h.stdout and "attempts 0/3" in h.stdout and "next_action=submit" in h.stdout and "retry" in h.stdout
    rid = re.search(r"rty_[0-9a-f]{16}", h.stdout).group(0)
    assert _run_file(root, rid).is_file()
    # JSON submit --candidate-file
    r = _ok(_cli(root, "submit", rid, "--candidate-file", str(FX / "candidate_invalid_1.json"), "--at", AT1))
    _validate("operation", r)
    assert r["attempt"]["status"] == "invalid" and r["run"]["status"] == "running" and r["run"]["next_action"] == "retry_with_feedback"
    assert r["run"]["attempts"][0]["feedback_text"] == EX["runs"]["running"]["feedback_texts"][0]
    # human submit --candidate JSON（constraint fail）
    cf = json.dumps(_cand("candidate_constraint_fail"), ensure_ascii=False)
    h2 = _cli(root, "submit", rid, "--candidate", cf, "--at", AT2, human=True)
    assert h2.returncode == 0 and "invalid" in h2.stdout and "max_chars" in h2.stdout and "text_max_24" in h2.stdout and "retry_with_feedback" in h2.stdout
    # JSON submit valid -> succeeded
    r3 = _ok(_cli(root, "submit", rid, "--candidate-file", str(FX / "candidate_valid.json"), "--at", AT3))
    assert r3["run"]["status"] == "succeeded" and r3["run"]["next_action"] == "stop" and r3["run"]["attempt_count"] == 3
    assert [a["status"] for a in r3["run"]["attempts"]] == EX["runs"]["succeeded"]["attempt_statuses"] == ["invalid", "invalid", "valid"]
    assert [a.get("feedback_text") for a in r3["run"]["attempts"]] == EX["runs"]["succeeded"]["feedback_texts"]
    # --root 放在子命令后（root_last）；JSON verify / human show / list / --json 单行信封
    rv = _cli(root, "verify", rid, root_last=True)
    assert rv.returncode == 0 and _ok(rv)["state"] == "valid"
    hs = _cli(root, "show", rid, human=True, root_last=True)
    assert hs.returncode == 0 and "succeeded" in hs.stdout and "stop" in hs.stdout and "invalid" in hs.stdout and "max_chars" in hs.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "count=4" in hl.stdout and rid in hl.stdout and "succeeded" in hl.stdout
    # 错误码：001 输入非法，零写
    bad_schema = tmp_path / "bad_schema.json"
    bad_schema.write_bytes(b'{"type": 123}')
    bad_json = tmp_path / "bad.json"
    bad_json.write_bytes(b'{"type": ')
    emptyroot = tmp_path / "badroot"
    emptyroot.mkdir()
    before_bad = _tree(emptyroot)
    _err(_cli(emptyroot, "start", "--schema", str(tmp_path / "no_such_schema.json"), "--at", AT0), "NF-RTY-001")
    _err(_cli(emptyroot, "start", "--schema", str(bad_json), "--at", AT0), "NF-RTY-001")
    _err(_cli(emptyroot, "start", "--schema", str(bad_schema), "--at", AT0), "NF-RTY-001")
    _err(_cli(emptyroot, "start", "--schema", schema, "--max-attempts", "0", "--at", AT0), "NF-RTY-001")
    _err(_cli(emptyroot, "start", "--schema", schema, "--max-attempts", "11", "--at", AT0), "NF-RTY-001")
    _err(_cli(emptyroot, "start", "--schema", schema, "--constraints", str(bad_json), "--at", AT0), "NF-RTY-001")
    bad_cons = tmp_path / "bad_cons.json"
    bad_cons.write_text(json.dumps([{"id": "x", "kind": "nope", "field": "a"}]), encoding="utf-8")
    _err(_cli(emptyroot, "start", "--schema", schema, "--constraints", str(bad_cons), "--at", AT0), "NF-RTY-001")
    _err(_cli(emptyroot, "start", "--schema", schema, "--at", "x" * 65), "NF-RTY-001")
    assert _tree(emptyroot) == before_bad and not (emptyroot / "ai-retry-runs").exists()
    # 002 缺失 run；001 坏候选/冲突参数/缺候选；run 无候选/非数组
    _err(_cli(root, "show", "rty_0000000000000000"), "NF-RTY-002")
    _err(_cli(root, "verify", "rty_0000000000000000"), "NF-RTY-002")
    _err(_cli(root, "submit", "rty_0000000000000000", "--candidate", "{}", "--at", AT0), "NF-RTY-002")
    before_cli = _tree(root)
    rid2 = _start(root, "t-cli-errors", at=AT0)["run_id"]
    before2 = _tree(root)
    _err(_cli(root, "submit", rid2, "--candidate", "1.5", "--at", AT1), "NF-RTY-001")
    _err(_cli(root, "submit", rid2, "--candidate", "{bad", "--at", AT1), "NF-RTY-001")
    _err(_cli(root, "submit", rid2, "--at", AT1), "NF-RTY-001")
    _err(_cli(root, "submit", rid2, "--candidate", "{}", "--candidate-file", str(FX / "candidate_valid.json"), "--at", AT1), "NF-RTY-001")
    _err(_cli(root, "submit", rid2, "--candidate-file", str(tmp_path / "nope.json"), "--at", AT1), "NF-RTY-001")
    _err(_cli(root, "run", rid2, "--at", AT1), "NF-RTY-001")
    seq_bad = tmp_path / "seq_bad.json"
    seq_bad.write_text(json.dumps({"not": "array"}), encoding="utf-8")
    _err(_cli(root, "run", rid2, "--candidates-file", str(seq_bad), "--at", AT1), "NF-RTY-001")
    _err(_cli(root, "run", rid2, "--candidates", str(tmp_path / "nope.json"), "--at", AT1), "NF-RTY-001")
    _err(_cli(root, "submit", rid2, "--candidate", "{}", "--expect-digest", "nothex", "--at", AT1), "NF-RTY-001")
    assert _tree(root) == before2 and _load(root, rid2)["attempt_count"] == 0
    # 005 状态拒绝：valid 即停后再 submit/run（CLI exit1 零写）
    ok = _ok(_cli(root, "submit", rid2, "--candidate-file", str(FX / "candidate_valid.json"), "--at", AT2))
    assert ok["run"]["status"] == "succeeded"
    before3 = _tree(root)
    _err(_cli(root, "submit", rid2, "--candidate-file", str(FX / "candidate_invalid_1.json"), "--at", AT3), "NF-RTY-005")
    _err(_cli(root, "run", rid2, "--candidates", str(FX / "candidate_invalid_1.json"), "--at", AT3), "NF-RTY-005")
    assert _tree(root) == before3
    # 005 exhausted：1 次上限 + 首次 invalid 即 exhausted（成功返回），再 submit/run -> 005 零写
    rid3 = _start(root, "t-cli-exhaust", max_attempts=1, at=AT0)["run_id"]
    env_ex = _ok(_cli(root, "submit", rid3, "--candidate-file", str(FX / "candidate_invalid_2.json"), "--at", AT1))
    assert env_ex["run"]["status"] == "exhausted" and env_ex["run"]["needs_human"] is True and env_ex["run"]["attempt_count"] == 1
    before4 = _tree(root)
    _err(_cli(root, "run", rid3, "--candidates", str(FX / "candidate_valid.json"), "--at", AT2), "NF-RTY-005")
    _err(_cli(root, "submit", rid3, "--candidate-file", str(FX / "candidate_valid.json"), "--at", AT2), "NF-RTY-005")
    assert _tree(root) == before4 and _load(root, rid3)["attempt_count"] == 1


# --------------------------------------------------------------------------- T13
def test_t13_constraints_all_kinds_nested_pointer_definitions_and_schema_edges() -> None:
    # 约束定义规范化与非法输入（001）
    n = rty.normalize_constraints([
        {"id": "a_max", "kind": "max_chars", "field": "text", "limit": 5},
        {"id": "b_pointer", "kind": "required_field", "field": "/meta/title"},
        {"id": "c_enum", "kind": "enum", "field": "kind", "values": ["a", "b", 1, None]},
    ])
    assert [x["field"] for x in n] == ["/text", "/meta/title", "/kind"]
    assert n[0] == {"id": "a_max", "kind": "max_chars", "field": "/text", "limit": 5}
    bad_defs = [
        [{"id": "x", "kind": "nope", "field": "text"}],
        [{"id": "x", "kind": "max_chars", "field": "text"}],
        [{"id": "x", "kind": "max_chars", "field": "text", "limit": -1}],
        [{"id": "x", "kind": "max_chars", "field": "text", "limit": True}],
        [{"id": "x", "kind": "max_chars", "field": "text", "limit": "5"}],
        [{"id": "x", "kind": "pattern", "field": "text", "pattern": "["}],
        [{"id": "x", "kind": "pattern", "field": "text"}],
        [{"id": "x", "kind": "enum", "field": "text", "values": []}],
        [{"id": "x", "kind": "enum", "field": "text", "values": [{"a": 1}]}],
        [{"id": "x", "kind": "required_field", "field": "text", "limit": 2}],
        [{"id": "x", "kind": "max_chars", "field": "text", "limit": 2, "pattern": "a"}],
        [{"id": "x", "kind": "max_chars", "field": "text", "limit": 2, "extra": 1}],
        [{"id": "Bad", "kind": "max_chars", "field": "text", "limit": 2}],
        [{"id": "x", "kind": "max_chars", "field": "", "limit": 2}],
        [{"id": "x", "kind": "max_chars", "field": "a.b", "limit": 2}],
        [{"id": "x", "kind": "max_chars", "field": "text", "limit": 2}, {"id": "x", "kind": "min_chars", "field": "text", "limit": 1}],
        [{"id": "x%d" % i, "kind": "required_field", "field": "f%d" % i} for i in range(21)],
        {"not": "array"},
    ]
    for raw in bad_defs:
        _raises("NF-RTY-001", lambda raw=raw: rty.normalize_constraints(raw))
    assert rty.normalize_constraints(None) == [] and rty.normalize_constraints([]) == []

    # 所有 kind 同时失败（schema 通过，仅约束）
    cons = rty.normalize_constraints([
        {"id": "c_maxw", "kind": "max_words", "field": "text", "limit": 2},
        {"id": "c_minw", "kind": "min_words", "field": "brief", "limit": 2},
        {"id": "c_maxc", "kind": "max_chars", "field": "code", "limit": 3},
        {"id": "c_minc", "kind": "min_chars", "field": "short", "limit": 2},
        {"id": "c_req", "kind": "required_field", "field": "/meta/title"},
        {"id": "c_pat", "kind": "pattern", "field": "id", "pattern": "^[A-Z]{2}[0-9]+$"},
        {"id": "c_enum", "kind": "enum", "field": "kind", "values": ["a", "b"]},
        {"id": "c_absent", "kind": "max_chars", "field": "absent", "limit": 4},
    ])
    bad = {"text": "one two three", "brief": "solo", "code": "abcd", "short": "a", "meta": {}, "id": "bad", "kind": "c"}
    st, issues = rty.validate_candidate({"type": "object"}, cons, bad)
    assert st == "invalid" and len(issues) == 8
    by = {i["constraint_id"]: i for i in issues}
    assert list(by) == ["c_maxw", "c_minw", "c_maxc", "c_minc", "c_req", "c_pat", "c_enum", "c_absent"]
    assert by["c_maxw"]["rule"] == "max_words" and by["c_maxw"]["actual"] == 3 and by["c_maxw"]["limit"] == 2 and by["c_maxw"]["expected"] == 2
    assert by["c_minw"]["rule"] == "min_words" and by["c_minw"]["actual"] == 1 and by["c_minw"]["limit"] == 2
    assert by["c_maxc"]["actual"] == 4 and by["c_maxc"]["limit"] == 3 and by["c_maxc"]["path"] == "/code"
    assert by["c_minc"]["actual"] == 1 and by["c_minc"]["limit"] == 2 and by["c_minc"]["path"] == "/short"
    assert by["c_req"]["path"] == "/meta/title" and by["c_req"]["actual"] is None and by["c_req"]["expected"] == "present"
    assert by["c_pat"]["expected"] == "^[A-Z]{2}[0-9]+$" and by["c_pat"]["actual"] == "bad"
    assert by["c_enum"]["expected"] == ["a", "b"] and by["c_enum"]["actual"] == "c"
    assert by["c_absent"]["rule"] == "max_chars" and by["c_absent"]["actual"] is None and by["c_absent"]["limit"] == 4 and by["c_absent"]["path"] == "/absent"
    for it in issues:
        assert {"rule", "path", "expected", "actual", "message", "hint", "constraint_id", "feedback"} <= set(it)
        assert it["hint"] and it["message"] and it["feedback"].startswith(it["constraint_id"] + ":")
    fb = rty.render_feedback(issues)
    for cid in by:
        assert cid in fb
    # 修复后全部通过
    good = {"text": "one two", "brief": "two words", "code": "abc", "short": "ab", "meta": {"title": "T"}, "id": "AB12", "kind": "a", "absent": "four"}
    st2, issues2 = rty.validate_candidate({"type": "object"}, cons, good)
    assert st2 == "valid" and issues2 == []
    # 单个 min_words/max_words 边界
    assert rty.validate_candidate({"type": "object"}, rty.normalize_constraints([{"id": "mw", "kind": "min_words", "field": "x", "limit": 2}]), {"x": "a b"})[0] == "valid"
    assert rty.validate_candidate({"type": "object"}, rty.normalize_constraints([{"id": "mw", "kind": "min_words", "field": "x", "limit": 2}]), {"x": "a"})[0] == "invalid"
    assert rty.validate_candidate({"type": "object"}, rty.normalize_constraints([{"id": "mw", "kind": "max_words", "field": "x", "limit": 2}]), {"x": "a b c"})[0] == "invalid"
    # schema 边界：required 缺失 / additionalProperties / 类型 actual
    st, iss = rty.validate_candidate(_schema_obj(), [], _cand("candidate_invalid_3"))
    assert st == "invalid" and iss[0]["rule"] == "required" and iss[0]["path"] == "/title" and iss[0]["actual"] is None and iss[0]["expected"] is True and iss[0]["hint"]
    extra = dict(_cand("candidate_valid")); extra["bogus"] = 1
    st, iss = rty.validate_candidate(_schema_obj(), rty.normalize_constraints(_constraints_obj()), extra)
    assert st == "invalid" and len(iss) == 1 and iss[0]["rule"] == "additionalProperties" and iss[0]["path"] == "/bogus" and iss[0]["actual"] == "bogus" and "title" in iss[0]["expected"]
    # 约束失败不能被当 valid：通过引擎 submit 一次确认（T05 已实际断言）


# --------------------------------------------------------------------------- T14
def test_t14_performance_hygiene_regression_exactly_14(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    src = TEST_FILE.read_text(encoding="utf-8")
    assert len(re.findall(r"^def test_", src, flags=re.M)) == 14
    # a) LF hygiene：新写/修改文本（代码/schema/fixtures/examples/docs/plan/error_codes）未经事后转换即 UTF-8 无 BOM + LF
    docs_and_code = [EX_PATH, MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, SCHEMA_DIR / "error_codes.json"] + sorted(SCHEMA_ROOT.glob("*.json"))
    for p in docs_and_code:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r\n" not in raw, p
        raw.decode("utf-8")
    for p in sorted(FX.rglob("*")):
        if p.is_file():
            raw = p.read_bytes()
            assert not raw.startswith(BOM), p
            assert b"\r\n" not in raw, p
            raw.decode("utf-8")
    assert not (FX / "undefined").exists() and not (REPO / "undefined").exists()
    assert not (FX / "temp").exists() and not (FX / "__pycache__").exists()
    assert not list(REPO.glob("v756_*.py"))
    # b) 性能：真实 fixture 副本上 in-process CLI 完整流程（start+submit+auto+verify/show/list）< 20s
    root = _copy(tmp_path, "perf")
    t0 = time.perf_counter()
    for i in range(3):
        r = rty.start(root, "v756-release-note", _schema_obj(), _constraints_obj(), task_ref="t-perf-" + str(i), max_attempts=3, at=AT0)
        rid = r["run_id"]
        rr = rty.run(root, rid, [_cand("candidate_invalid_1"), _cand("candidate_constraint_fail"), _cand("candidate_valid"), _cand("candidate_invalid_2")], at=AT1)
        assert rr["run"]["status"] == "succeeded" and rr["consumed"] == 3 and rr["unused_candidates"] == 1
        assert rty.verify(root, rid)["state"] == "valid"
        rty.show(root, rid)
        rty.list_runs(root)
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_56_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # c) 回归：V7-55 任务链 / V7-54 澄清问题箱 / V7-53 任务板 / V7-17 候选区 fixture 仍 valid（只读）
    ac_fx = REPO / "app" / "fixtures" / "action_chain"
    ac_ex = json.loads((ac_fx / "examples.json").read_text(encoding="utf-8"))
    assert ac.verify(ac_fx / "root", ac_ex["chain_id"])["state"] == "valid"
    cb_fx = REPO / "app" / "fixtures" / "clarification_box"
    cb_ex = json.loads((cb_fx / "examples.json").read_text(encoding="utf-8"))
    cb_root = cb_fx / "root"
    assert cb.verify(cb_root, cb_ex["box_id"])["state"] == "valid"
    assert atb.verify(cb_root, cb_ex["board_id"])["state"] == "valid"
    sd = loads_strict((cb_root / "slot-candidate-sets" / "scs_f407dfbb7703fe74.json").read_bytes())
    assert sc._integrity_report(cb_root, sd)["verified"] is True
    # d) 错误码：NF-RTY-001..005 新登记，V7-53/V7-54/V7-55 既有码不变
    for i in range(1, 6):
        assert ("NF-ATB-%03d" % i) in CODES and ("NF-CLB-%03d" % i) in CODES and ("NF-ACL-%03d" % i) in CODES and ("NF-RTY-%03d" % i) in CODES
    assert len([c for c in CODES if c.startswith("NF-RTY-")]) == 5
    # e) CLI 注册且未动既有 V7-55 命令入口
    top_help = _run_argv(["--help"])
    assert "ai-retry" in top_help.stdout and "action-chain" in top_help.stdout and "clarification-box" in top_help.stdout
    perf_gate.enforce(perf_results)
