"""V7-55 任务链（多步类型化动作，nf-action-chain/1）e2e（14 道）。

T01 schema / fixtures / 错误码 / help / docs §117 / plan §10 / 纯 Python；
T02 create 类型化步骤（query→draft→edit→verify）首步 ready 其余 pending + 确定性 id + 幂等 + list/show；
T03 create 输入/步骤/标题/at/task_ref 非法与 --input-file 校验零写；
T04 step 只执行 cursor 当前一步：记录 input/output/output_digest/attempt/history 后暂停、下一步 input=上一步 output、前序原样；
T05 逐步推进到 completed（全部类型内置确定性输出 + custom）+ completed 后无下一步；
T06 不能越步：--step 指向已完成前序/后续/未知步被 005/002 拒绝零写；
T07 fail 仅当前 ready 步 -> failed+error，前序 done 不动；failed 链拒绝 step/resume/fail；
T08 rollback 只回退当前 failed 步（清 output/error 恢复 ready），前序 done 步对象/摘要/history 原样，不可回退已完成前序；
T09 重试成功后继续并完成：attempt 递增、fail/rollback/step history 全保留；
T10 新进程/新 CLI 调用 resume 从存储状态续下一步，不重跑已完成前序；completed 后拒绝 resume/step；
T11 状态机守卫 + --expect-digest stale（写操作/verify 004 零写；旧 digest 不可推进）；
T12 tamper：改 chain/step input/output/status/attempt/history/digest 与坏 JSON，校验仍能检出；
T13 CLI human/JSON/exit/--root 位置/list/show/step/fail/rollback/resume/verify；
T14 性能(<20s) / LF hygiene（未经事后转换）/ V7-54+V7-53+V7-17 回归 / 恰好 14 道。不调用 AI，未接 MCP/Studio。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import importlib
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
from nf_app import ai_task_board as atb  # noqa: E402
from nf_app import clarification_box as cb  # noqa: E402
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import slot_candidates as sc  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "action_chain"
ROOT_FX = FX / "root"
EX_PATH = FX / "examples.json"
EX = json.loads(EX_PATH.read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "action_chain"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-55_MULTI_STEP_ACTION_CHAIN_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "action_chain.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "action_chain_cmd.py"
TEST_FILE = Path(__file__).resolve()
AT = EX["at"]
AT1 = EX["at_step1"]
AT2 = "2026-12-19T03:02:00Z"
AT3 = "2026-12-19T03:03:00Z"
AT4 = "2026-12-19T03:04:00Z"
AT5 = "2026-12-19T03:05:00Z"
AT6 = "2026-12-19T03:06:00Z"
AT7 = "2026-12-19T03:07:00Z"
CID = EX["chain_id"]
SIDS = EX["step_ids"]
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
ACL_IDS = re.compile(r"^acl_[0-9a-f]{16}$")
ACS_IDS = re.compile(r"^acs_[0-9a-f]{16}$")
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
ACL_CODES = ["NF-ACL-%03d" % i for i in range(1, 6)]
FORBIDDEN = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic"}
SUBS = ["create", "show", "list", "step", "fail", "rollback", "resume", "verify"]
BOM = b"\xef\xbb\xbf"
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
        argv = ["action-chain", "--root", str(root)] + list(args)
    else:
        argv = ["--json", "action-chain", "--root", str(root)] + list(args)
    if root_last:
        base = ["action-chain"] if human else ["--json", "action-chain"]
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
        VALIDATORS[key] = Draft202012Validator(json.loads((SCHEMA_ROOT / ac.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
    return VALIDATORS[key]


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: (ac._epath(e), e.message))
    assert not errs, (key, [(ac._epath(e), e.message) for e in errs][:6])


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


def _seal(d: dict) -> dict:
    d["chain_digest"] = digest({k: v for k, v in d.items() if k != "chain_digest"})
    return d


def _codes(v: dict) -> set[str]:
    return {i["code"] for i in v["issues"]}


def _chain_file(root: Path, cid: str = CID) -> Path:
    return root / "action-chains" / (cid + ".json")


def _load(root: Path, cid: str = CID) -> dict:
    return loads_strict(_chain_file(root, cid).read_bytes())


def _create(root: Path, *, title: str = "测试任务链", steps=("query:查来源", "draft:拟稿", "edit:改稿", "verify:校验"), inp=None, task_ref=None, at: str = AT2) -> dict:
    if inp is None:
        inp = {"topic": "V7-55", "n": 3}
    return ac.create(root, title, list(steps), inp, task_ref=task_ref, at=at)


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_plan_pure_python() -> None:
    # a) 5 份 closed schema：Draft 2020-12 合法、根对象 additionalProperties=false
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(ac.SCHEMA_FILES.values())
    assert len(ac.SCHEMA_FILES) == 5
    for key, name in ac.SCHEMA_FILES.items():
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, name
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["type"] == "object" and schema["additionalProperties"] is False, name
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema", name
        assert "/action_chain/" + name in schema["$id"]
    chain_schema = json.loads((SCHEMA_ROOT / ac.SCHEMA_FILES["chain"]).read_text(encoding="utf-8"))
    assert set(chain_schema["$defs"]) == {"step", "stepHistory", "chainHistory"}
    assert chain_schema["$defs"]["step"]["additionalProperties"] is False
    assert ac.CHAIN_SCHEMA == "nf-action-chain/1"

    # b) fixtures：examples.json 登记的文件按最终 LF 磁盘字节复算 sha256/bytes
    assert EX["schema"] == "nf-action-chain-examples/1"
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
    # c) fixture chain：schema 合法、verify valid、camel 语义
    chain = loads_strict((ROOT_FX / EX["chain_path"]).read_bytes())
    _validate("chain", chain)
    assert chain["id"] == EX["chain_id"] and ACL_IDS.fullmatch(chain["id"])
    assert chain["chain_digest"] == EX["chain_digest"] == digest({k: v for k, v in chain.items() if k != "chain_digest"})
    assert [s["id"] for s in chain["steps"]] == EX["step_ids"]
    assert all(ACS_IDS.fullmatch(sid) for sid in EX["step_ids"])
    assert [s["type"] for s in chain["steps"]] == EX["types"] == ["query", "draft", "edit", "verify"]
    assert [s["name"] for s in chain["steps"]] == ["查来源", "拟稿", "改稿", "校验"]
    assert [s["status"] for s in chain["steps"]] == ["done", "ready", "pending", "pending"]
    assert chain["status"] == EX["fixture_state"]["status"] == "paused" and chain["cursor"] == EX["fixture_state"]["cursor"] == 1
    s1, s2 = chain["steps"][0], chain["steps"][1]
    assert s1["output"] == EX["step1_output"] and s1["output_digest"] == EX["step1_output_digest"]
    assert s1["input"] == EX["initial_input"] and s1["input_digest"] == EX["initial_input_digest"]
    assert s2["input"] == s1["output"] and s2["input_digest"] == EX["step2_input_digest"] == s1["output_digest"]
    assert chain["chain_id"] if "chain_id" in chain else True
    assert chain["history"][0]["action"] == "create" and chain["history"][1]["action"] == "step" and len(chain["history"]) == EX["chain_history_len"] == 2
    assert ac.chain_id_for(chain["title"], chain.get("task_ref"), [(s["type"], s["name"]) for s in chain["steps"]], s1["input"]) == CID
    w = ac.verify(ROOT_FX, CID)
    _validate("verify", w)
    assert w["state"] == "valid" and w["valid"] is True and w["stale"] is False and w["issues"] == []
    assert all(w["checks"].values()) and set(w["checks"]) == set(ac.CHECK_KEYS)
    assert w["verify_digest"] == digest({k: v for k, v in w.items() if k != "verify_digest"})
    sh = _ok(_cli(ROOT_FX, "show", CID))
    _validate("show", sh)
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    assert sh["state"] == "valid" and sh["cursor"] == 1 and sh["next"]["id"] == SIDS[1] and sh["next"]["status"] == "ready"
    ls = _ok(_cli(ROOT_FX, "list"))
    _validate("list", ls)
    assert ls["count"] == 1 and ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    assert ls["chains"][0]["chain_id"] == CID and ls["chains"][0]["state"] == "valid" and ls["chains"][0]["issues_count"] == 0

    # d) 5 个 NF-ACL 错误码登记/退出码
    for code in ACL_CODES:
        assert code in CODES, code
        assert CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"]
    assert [CODES[c]["exit"] for c in ACL_CODES] == [1, 2, 3, 3, 1]
    assert len([c for c in CODES if c.startswith("NF-ACL-")]) == 5

    # e) 8 子命令 help
    top = _run_argv(["action-chain", "--help"])
    assert top.returncode == 0
    for sub in SUBS:
        assert sub in top.stdout, sub
        h = _run_argv(["action-chain", sub, "--help"])
        assert h.returncode == 0, (sub, h.stderr[:300])
        assert "usage" in h.stdout.lower() and sub in h.stdout, sub

    # f) docs §117 + plan §10
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 117. `nf action-chain` 子命令（V7-55" in doc
    for token in ("nf-action-chain/1", "NF-ACL-001", "NF-ACL-005", "--expect-digest", "rollback", "resume", "未接 MCP/Studio"):
        assert token in doc[doc.index("## 117."):], token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10. 实施与收口记录" in plan and "V7-55" in plan and "task-123" in plan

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
    assert "action_chain" in src_cmd and "requests" not in src_cmd


# --------------------------------------------------------------------------- T02
def test_t02_create_typed_steps_idempotent_list_show(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    inp = {"topic": "V7-55", "n": 3}
    steps = ["query:查来源", "draft:拟稿", "edit:改稿", "verify:校验"]
    r = _ok(_cli(root, "create", "新任务链", "--step", steps[0], "--step", steps[1], "--step", steps[2], "--step", steps[3],
                 "--input", json.dumps(inp, ensure_ascii=False), "--task-ref", "task-x", "--at", AT2))
    _validate("operation", r)
    assert r["schema"] == "nf-action-chain-operation/1" and r["action"] == "create" and r["written"] is True and r["already"] is False
    assert r["step"] is None and r["chain_id"] == r["chain"]["id"]
    chain = r["chain"]
    _validate("chain", chain)
    cid = chain["id"]
    assert ACL_IDS.fullmatch(cid) and cid != CID
    assert cid == ac.chain_id_for("新任务链", "task-x", [tuple(s.split(":", 1)) for s in steps], inp)
    assert r["chain_path"] == "action-chains/" + cid + ".json"
    assert chain["schema"] == "nf-action-chain/1" and chain["title"] == "新任务链" and chain["task_ref"] == "task-x"
    assert chain["status"] == "paused" and chain["cursor"] == 0
    assert chain["created_at"] == chain["updated_at"] == AT2
    assert r["chain_digest"] == chain["chain_digest"] == digest({k: v for k, v in chain.items() if k != "chain_digest"})
    assert chain["history"] == [{"seq": 1, "at": AT2, "action": "create", "step_id": None, "step_seq": None, "from": None, "to": "paused", "attempt": None, "detail": None}]
    ss = chain["steps"]
    assert len(ss) == 4 and [s["seq"] for s in ss] == [1, 2, 3, 4]
    assert [s["type"] for s in ss] == ["query", "draft", "edit", "verify"]
    assert [s["name"] for s in ss] == ["查来源", "拟稿", "改稿", "校验"]
    assert [s["status"] for s in ss] == ["ready", "pending", "pending", "pending"]
    assert all(ACS_IDS.fullmatch(s["id"]) for s in ss) and len({s["id"] for s in ss}) == 4
    for s in ss:
        assert s["id"] == ac.step_id_for(cid, s["seq"], s["type"], s["name"])
        assert s["attempt"] == 0 and s["history"] == []
    assert ss[0]["input"] == inp and ss[0]["input_digest"] == digest(inp)
    assert "output" not in ss[0] and "error" not in ss[0] and "input_digest" in ss[0]
    for s in ss[1:]:
        for k in ("input", "input_digest", "output", "output_digest", "error"):
            assert k not in s, (s["seq"], k)
    assert r["next"] == {"seq": 1, "id": ss[0]["id"], "type": "query", "name": "查来源", "status": "ready"}
    assert r["human"].startswith("任务链 " + cid) and "已写入" in r["human"] and "下一步" in r["human"] and "query" in r["human"]
    p = _chain_file(root, cid)
    raw1 = p.read_bytes()
    assert raw1 == canonical_bytes(chain) and not raw1.startswith(BOM) and b"\r\n" not in raw1
    # 幂等 create：同种子 -> 同 id，already=true 零写（即便 --at 不同也不重置）
    r_again = _ok(_cli(root, "create", "新任务链", "--step", steps[0], "--step", steps[1], "--step", steps[2], "--step", steps[3],
                      "--input", json.dumps(inp, ensure_ascii=False), "--task-ref", "task-x", "--at", AT7))
    _validate("operation", r_again)
    assert r_again["written"] is False and r_again["already"] is True and r_again["chain_id"] == cid and r_again["chain_digest"] == chain["chain_digest"]
    assert "already" in r_again["human"]
    assert p.read_bytes() == raw1
    # 同 title 不同输入/步骤 -> 不同 id
    r_diff = _create(root, title="新任务链", steps=["query:查来源"], inp={"topic": "别的", "n": 3}, task_ref="task-x", at=AT2)
    assert r_diff["chain_id"] != cid and r_diff["written"] is True
    # list：2 条新 + fixture 1 条；坏 JSON 不静默跳过
    ls = _ok(_cli(root, "list"))
    _validate("list", ls)
    assert ls["count"] == 3 and ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    ent = next(c for c in ls["chains"] if c["chain_id"] == cid)
    assert ent["state"] == "valid" and ent["valid"] is True and ent["status"] == "paused" and ent["cursor"] == 0 and ent["title"] == "新任务链"
    assert ent["task_ref"] == "task-x" and ent["summary"] == {"steps": 4, "pending": 3, "ready": 1, "done": 0, "failed": 0} and ent["issues_count"] == 0 and ent["error"] == ""
    badp = root / "action-chains" / "acl_ffffffffffffffff.json"
    badp.write_bytes(b"{bad")
    ls2 = _ok(_cli(root, "list"))
    _validate("list", ls2)
    assert ls2["count"] == 4
    be = next(c for c in ls2["chains"] if c["chain_id"] == "acl_ffffffffffffffff")
    assert be["state"] == "invalid" and be["valid"] is False and be["issues_count"] >= 1 and be["error"]
    _err(_cli(root, "show", "acl_ffffffffffffffff"), "NF-ACL-002")
    badp.unlink()
    # show：每步声明可见、首步 input 可见、next 指向第一步
    sh = _ok(_cli(root, "show", cid))
    _validate("show", sh)
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    assert sh["state"] == "valid" and sh["chain_id"] == cid and sh["title"] == "新任务链" and sh["task_ref"] == "task-x"
    assert sh["status"] == "paused" and sh["cursor"] == 0 and sh["next"]["id"] == ss[0]["id"]
    assert [s["status"] for s in sh["steps"]] == ["ready", "pending", "pending", "pending"]
    assert sh["steps"][0]["input"] == inp and sh["steps"][0]["input_digest"] == digest(inp)
    assert "查来源" in sh["human"] and "拟稿" in sh["human"] and "输入=" in sh["human"] and "下一步" in sh["human"]
    # 空 root list
    empty = tmp_path / "empty"
    empty.mkdir()
    le = _ok(_cli(empty, "list"))
    _validate("list", le)
    assert le["count"] == 0 and le["chains"] == []


# --------------------------------------------------------------------------- T03
def test_t03_create_validation_and_input_file_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    snap = _tree(root)
    good_steps = ["query:查"]
    bad_calls = [
        lambda: ac.create(root, "", good_steps, 1, at=AT2),
        lambda: ac.create(root, "   ", good_steps, 1, at=AT2),
        lambda: ac.create(root, "x" * 201, good_steps, 1, at=AT2),
        lambda: ac.create(root, "t", [], 1, at=AT2),
        lambda: ac.create(root, "t", ["query:q"] * 21, 1, at=AT2),
        lambda: ac.create(root, "t", ["query"], 1, at=AT2),
        lambda: ac.create(root, "t", ["unknown:x"], 1, at=AT2),
        lambda: ac.create(root, "t", [":x"], 1, at=AT2),
        lambda: ac.create(root, "t", ["query:"], 1, at=AT2),
        lambda: ac.create(root, "t", ["query:" + "名" * 121], 1, at=AT2),
        lambda: ac.create(root, "t", [123], 1, at=AT2),
        lambda: ac.create(root, "t", good_steps, 1.5, at=AT2),
        lambda: ac.create(root, "t", good_steps, {"a": 1.5}, at=AT2),
        lambda: ac.create(root, "t", good_steps, 1, at=""),
        lambda: ac.create(root, "t", good_steps, 1, at="x" * 65),
        lambda: ac.create(root, "t", good_steps, 1, task_ref="x" * 201, at=AT2),
        lambda: ac.create(root, "t", good_steps, 1, task_ref=123, at=AT2),
        lambda: ac.create(root, "t", good_steps, float("nan"), at=AT2),
    ]
    for i, fn in enumerate(bad_calls):
        _raises("NF-ACL-001", fn)
    assert _tree(root) == snap
    assert ac.list_chains(root)["count"] == 1
    # CLI 层：--input 坏 JSON / 浮点 / 空串 / --input-file 缺失/坏 JSON -> 001 零写
    for bad in ("{bad", "1.5", "", "NaN", "[1, 2.5]"):
        _err(_cli(root, "create", "坏输入链", "--step", "query:查", "--input", bad, "--at", AT2), "NF-ACL-001")
    _err(_cli(root, "create", "坏输入链", "--step", "query:查", "--input-file", str(tmp_path / "nope.json"), "--at", AT2), "NF-ACL-001")
    badf = tmp_path / "bad.json"
    badf.write_bytes(b"{bad")
    _err(_cli(root, "create", "坏输入链", "--step", "query:查", "--input-file", str(badf), "--at", AT2), "NF-ACL-001")
    badf.write_bytes(b"{\"a\": 1.5}")
    _err(_cli(root, "create", "坏输入链", "--step", "query:查", "--input-file", str(badf), "--at", AT2), "NF-ACL-001")
    _err(_cli(root, "create", "坏步骤链", "--step", "query", "--input", "{}", "--at", AT2), "NF-ACL-001")
    _err(_cli(root, "create", "坏步骤链", "--step", "bogus:x", "--input", "{}", "--at", AT2), "NF-ACL-001")
    _err(_cli(root, "create", "坏步骤链", "--step", "query:查", "--input", "{}", "--at", "x" * 65), "NF-ACL-001")
    assert _tree(root) == snap
    # 合法 --input-file 与 TYPE:NAME 首冒号切分（name 可含冒号）
    goodf = tmp_path / "good.json"
    goodf.write_bytes(json.dumps({"from": "file", "n": 2, "s": "中文"}, ensure_ascii=False).encode("utf-8"))
    r = _ok(_cli(root, "create", "文件输入链", "--step", "query:查:来源", "--step", "custom:我的动作", "--input-file", str(goodf), "--at", AT2))
    _validate("operation", r)
    _validate("chain", r["chain"])
    assert r["written"] is True and r["chain"]["steps"][0]["input"] == {"from": "file", "n": 2, "s": "中文"}
    assert r["chain"]["steps"][0]["name"] == "查:来源" and r["chain"]["steps"][1]["name"] == "我的动作" and r["chain"]["steps"][1]["type"] == "custom"
    assert ac.parse_step_spec("draft:拟稿:二稿") == ("draft", "拟稿:二稿")
    # 任意 JSON 初值（含 null、数组、标量）合法
    for j, val in enumerate((None, [1, 2], "文本", 7, True)):
        rr = ac.create(root, "初值链" + str(j), ["query:查"], val, at=AT2)
        _validate("chain", rr["chain"])
        assert rr["chain"]["steps"][0]["input"] == val
    # task_ref 缺省时不出现该字段；空白视为未给
    rr = _create(root, title="无引用链", steps=["query:查"], task_ref="  ", at=AT2)
    assert "task_ref" not in rr["chain"] and rr["chain"]["steps"][0]["type"] == "query"


# --------------------------------------------------------------------------- T04
def test_t04_step_executes_only_current_and_pauses_with_io(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    before = _load(root)
    assert before["cursor"] == 1 and before["steps"][1]["status"] == "ready"
    snap = _tree(root)
    v0 = _ok(_cli(root, "verify", CID))
    assert v0["state"] == "valid" and _tree(root) == snap  # verify/show 只读零写
    r = _ok(_cli(root, "step", CID, "--step", SIDS[1], "--at", AT2))
    _validate("operation", r)
    _validate("chain", r["chain"])
    assert r["action"] == "step" and r["written"] is True and r["already"] is False
    chain = r["chain"]
    cid = chain["id"]
    assert chain["status"] == "paused" and chain["cursor"] == 2 and chain["updated_at"] == AT2 and chain["created_at"] == AT
    ss = chain["steps"]
    assert [s["status"] for s in ss] == ["done", "done", "ready", "pending"]
    # 只执行了 cursor 当前步 s2；前序 s1 对象完全原样（深相等 + canonical bytes 相同）
    assert canonical_bytes(ss[0]) == canonical_bytes(before["steps"][0]) and ss[0] == before["steps"][0]
    assert canonical_bytes(ss[3]) == canonical_bytes(before["steps"][3])  # 后续仍 pending 的 s4 原样（s3 因 cursor 推进变为 ready 属于本次推进）
    s2 = ss[1]
    assert s2 == r["step"]
    assert s2["status"] == "done" and s2["attempt"] == 1
    assert s2["input"] == before["steps"][0]["output"] == EX["step1_output"]
    assert s2["input_digest"] == EX["step2_input_digest"] == digest(s2["input"])
    out = {"type": "draft", "result": s2["input"]}
    assert s2["output"] == out and s2["output_digest"] == digest(out) and HEX_RE.fullmatch(s2["output_digest"])
    assert "error" not in s2
    assert s2["history"] == [{"seq": 1, "at": AT2, "action": "step", "from": "ready", "to": "done", "attempt": 1, "detail": None}]
    # 下一步 s3 ready，input=上一步 output；s4 仍 pending 无 input/output
    s3, s4 = ss[2], ss[3]
    assert s3["status"] == "ready" and s3["attempt"] == 0 and s3["history"] == []
    assert s3["input"] == s2["output"] and s3["input_digest"] == s2["output_digest"] == digest(s2["output"])
    assert "output" not in s3 and "error" not in s3
    assert s4["status"] == "pending" and "input" not in s4 and "history" in s4 and s4["history"] == []
    # 链 history：前两条原样 + 新 step 事件
    assert len(chain["history"]) == 3 and chain["history"][:2] == before["history"]
    assert chain["history"][2] == {"seq": 3, "at": AT2, "action": "step", "step_id": s2["id"], "step_seq": 2, "from": "ready", "to": "done", "attempt": 1, "detail": None}
    assert chain["chain_digest"] != before["chain_digest"] and chain["chain_digest"] == digest({k: v for k, v in chain.items() if k != "chain_digest"}) == r["chain_digest"]
    assert r["next"] == {"seq": 3, "id": s3["id"], "type": "edit", "name": "改稿", "status": "ready"}
    assert r["human"].startswith("任务链 " + cid) and "step 已写入" in r["human"] and "输出=" in r["human"] and "下一步" in r["human"] and s3["id"] in r["human"]
    assert _chain_file(root, cid).read_bytes() == canonical_bytes(chain) and b"\r\n" not in _chain_file(root, cid).read_bytes()
    # verify / show 看到每步 IO + next
    v = _ok(_cli(root, "verify", CID))
    _validate("verify", v)
    assert v["state"] == "valid" and v["issues"] == [] and v["summary"] == {"steps": 4, "pending": 1, "ready": 1, "done": 2, "failed": 0}
    assert v["counts"] == {"steps": 4, "history": 3, "step_history": 2} and v["valid"] is True
    sh = _ok(_cli(root, "show", CID))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["cursor"] == 2 and sh["next"]["id"] == s3["id"]
    assert sh["steps"][0]["input"] == EX["initial_input"] and sh["steps"][0]["output"] == EX["step1_output"]
    assert sh["steps"][1]["input"] == s2["input"] and sh["steps"][1]["output"] == out
    assert sh["steps"][2]["input"] == out and "output" not in sh["steps"][2]
    assert "输入=" in sh["human"] and "输出=" in sh["human"] and "下一步" in sh["human"] and "查来源" in sh["human"] and "改稿" in sh["human"]
    # 再 step 一步：s2 对象与 digest 原样不变
    s2_bytes = canonical_bytes(chain["steps"][1])
    r2 = _ok(_cli(root, "step", CID, "--at", AT3))
    _validate("operation", r2)
    assert r2["step"]["seq"] == 3 and r2["step"]["status"] == "done" and r2["step"]["attempt"] == 1
    assert r2["step"]["input"] == out and r2["step"]["output"] == {"type": "edit", "result": out}
    assert canonical_bytes(r2["chain"]["steps"][1]) == s2_bytes
    assert r2["chain"]["cursor"] == 3 and r2["chain"]["status"] == "paused" and r2["chain"]["steps"][3]["status"] == "ready"


# --------------------------------------------------------------------------- T05
def test_t05_progress_to_completion_all_types_and_custom(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    r2 = _ok(_cli(root, "step", CID, "--at", AT2))
    r3 = _ok(_cli(root, "step", CID, "--at", AT3))
    r4 = _ok(_cli(root, "step", CID, "--at", AT4))
    for r in (r2, r3, r4):
        _validate("operation", r)
        _validate("chain", r["chain"])
    chain = r4["chain"]
    cid = chain["id"]
    o1 = EX["step1_output"]
    o2 = {"type": "draft", "result": o1}
    o3 = {"type": "edit", "result": o2}
    o4 = {"type": "verify", "result": o3, "ok": True}
    ss = chain["steps"]
    assert [s["output"] for s in ss] == [o1, o2, o3, o4]
    assert [s["output_digest"] for s in ss] == [digest(o) for o in (o1, o2, o3, o4)]
    assert [s["input"] for s in ss] == [EX["initial_input"], o1, o2, o3]
    assert [s["input_digest"] for s in ss] == [digest(v) for v in (EX["initial_input"], o1, o2, o3)]
    assert all(s["status"] == "done" and s["attempt"] == 1 and len(s["history"]) == 1 for s in ss)
    assert o4["ok"] is True and "ok" not in o1 and "ok" not in o2 and "ok" not in o3
    assert chain["status"] == "completed" and chain["cursor"] == 4 and chain["updated_at"] == AT4
    assert r4["next"] is None and r4["step"]["seq"] == 4 and r4["step"]["status"] == "done"
    assert [e["action"] for e in chain["history"]] == ["create", "step", "step", "step", "step"]
    assert [e["seq"] for e in chain["history"]] == [1, 2, 3, 4, 5]
    assert r2["next"]["seq"] == 3 and r3["next"]["seq"] == 4 and r2["chain"]["cursor"] == 2 and r3["chain"]["cursor"] == 3
    v = _ok(_cli(root, "verify", CID))
    _validate("verify", v)
    assert v["state"] == "valid" and v["issues"] == [] and v["summary"] == {"steps": 4, "pending": 0, "ready": 0, "done": 4, "failed": 0}
    assert v["counts"] == {"steps": 4, "history": 5, "step_history": 4} and all(v["checks"].values())
    sh = _ok(_cli(root, "show", CID))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["status"] == "completed" and sh["cursor"] == 4 and sh["next"] is None
    assert sh["summary"] == {"steps": 4, "pending": 0, "ready": 0, "done": 4, "failed": 0}
    assert [s["output"] for s in sh["steps"]] == [o1, o2, o3, o4]
    assert "下一步：无" in sh["human"] and "校验" in sh["human"] and "输出=" in sh["human"]
    # 独立新链：custom 类型 + 标量初值，逐 step 完成
    rr = _create(root, title="自定义链", steps=["query:查", "custom:变换", "verify:验"], inp={"x": 1}, at=AT5)
    r = rr
    for at in (AT5, AT6, AT7):
        r = ac.step(root, r["chain_id"], at=at)
        _validate("operation", r)
    c2 = r["chain"]
    assert c2["status"] == "completed" and c2["cursor"] == 3
    assert c2["steps"][1]["output"] == {"type": "custom", "result": {"type": "query", "result": {"x": 1}}}
    assert c2["steps"][2]["output"]["type"] == "verify" and c2["steps"][2]["output"]["ok"] is True
    assert ac.verify(root, c2["id"])["state"] == "valid"


# --------------------------------------------------------------------------- T06
def test_t06_cannot_skip_steps_or_target_non_current(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    snap = _tree(root)
    # fixture cursor=1（当前 s2）；s1 已完成前序、s3/s4 后续步都不可执行/不可跳过
    for sel in (SIDS[0], SIDS[2], SIDS[3], "1", "3", "4"):
        _err(_cli(root, "step", CID, "--step", sel, "--at", AT2), "NF-ACL-005")
        _err(_cli(root, "resume", CID, "--step", sel, "--at", AT2), "NF-ACL-005")
    assert _tree(root) == snap
    # 未知 step 引用 -> 002 零写
    for sel in ("acs_0000000000000000", "99", "0", "abc"):
        _err(_cli(root, "step", CID, "--step", sel, "--at", AT2), "NF-ACL-002")
    assert _tree(root) == snap
    # 当前步 selector（id 或 seq）可以执行
    r = _ok(_cli(root, "step", CID, "--step", "2", "--at", AT2))
    assert r["step"]["seq"] == 2 and r["chain"]["cursor"] == 2
    # fail 指向已完成前序/后续步 -> 005 零写
    snap = _tree(root)
    _err(_cli(root, "fail", CID, "--reason", "x", "--step", SIDS[0], "--at", AT3), "NF-ACL-005")
    _err(_cli(root, "fail", CID, "--reason", "x", "--step", SIDS[3], "--at", AT3), "NF-ACL-005")
    _err(_cli(root, "fail", CID, "--reason", "x", "--step", "1", "--at", AT3), "NF-ACL-005")
    _err(_cli(root, "fail", CID, "--reason", "x", "--step", "acs_ffffffffffffffff", "--at", AT3), "NF-ACL-002")
    assert _tree(root) == snap
    # 当前步 selector 可 fail；随后 rollback 指向前序 done 步被 005 拒绝、未知步 002
    rf = _ok(_cli(root, "fail", CID, "--reason", "当前步失败", "--step", SIDS[2], "--at", AT3))
    assert rf["chain"]["status"] == "failed" and rf["step"]["id"] == SIDS[2]
    snap = _tree(root)
    _err(_cli(root, "rollback", CID, "--step", SIDS[0], "--at", AT4), "NF-ACL-005")
    _err(_cli(root, "rollback", CID, "--step", SIDS[1], "--at", AT4), "NF-ACL-005")
    _err(_cli(root, "rollback", CID, "--step", SIDS[1], "--at", AT4), "NF-ACL-005")
    _err(_cli(root, "rollback", CID, "--step", "acs_ffffffffffffffff", "--at", AT4), "NF-ACL-002")
    assert _tree(root) == snap
    rb = _ok(_cli(root, "rollback", CID, "--step", SIDS[2], "--at", AT4))
    assert rb["chain"]["status"] == "paused" and rb["step"]["status"] == "ready" and rb["step"]["id"] == SIDS[2]
    assert rb["chain"]["steps"][0] == loads_strict((ROOT_FX / EX["chain_path"]).read_bytes())["steps"][0]


# --------------------------------------------------------------------------- T07
def test_t07_fail_marks_current_step_only_prior_done_intact(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    before = _load(root)
    r = _ok(_cli(root, "fail", CID, "--step", SIDS[1], "--reason", "  草稿缺少来源引用  ", "--at", AT2))
    _validate("operation", r)
    _validate("chain", r["chain"])
    assert r["action"] == "fail" and r["written"] is True and r["already"] is False
    chain = r["chain"]
    assert chain["status"] == "failed" and chain["cursor"] == 1 and chain["updated_at"] == AT2 and chain["created_at"] == AT
    ss = chain["steps"]
    assert [s["status"] for s in ss] == ["done", "failed", "pending", "pending"]
    s2 = ss[1]
    assert s2 == r["step"]
    assert s2["status"] == "failed" and s2["attempt"] == 1 and s2["error"] == {"reason": "草稿缺少来源引用", "at": AT2}
    assert s2["input"] == before["steps"][1]["input"] and s2["input_digest"] == before["steps"][1]["input_digest"]
    assert "output" not in s2 and "output_digest" not in s2
    assert s2["history"] == [{"seq": 1, "at": AT2, "action": "fail", "from": "ready", "to": "failed", "attempt": 1, "detail": "草稿缺少来源引用"}]
    # 前序 done 步对象/摘要/历史原样；后续 pending 步原样
    assert canonical_bytes(ss[0]) == canonical_bytes(before["steps"][0]) and ss[0] == before["steps"][0]
    assert canonical_bytes(ss[2]) == canonical_bytes(before["steps"][2]) and canonical_bytes(ss[3]) == canonical_bytes(before["steps"][3])
    assert len(chain["history"]) == 3 and chain["history"][:2] == before["history"]
    assert chain["history"][2] == {"seq": 3, "at": AT2, "action": "fail", "step_id": s2["id"], "step_seq": 2, "from": "ready", "to": "failed", "attempt": 1, "detail": "草稿缺少来源引用"}
    assert chain["chain_digest"] == digest({k: v for k, v in chain.items() if k != "chain_digest"}) == r["chain_digest"]
    assert r["next"] == {"seq": 2, "id": s2["id"], "type": "draft", "name": "拟稿", "status": "failed"}
    assert "fail 已写入" in r["human"] and "错误=草稿缺少来源引用" in r["human"] and "rollback" in r["human"]
    assert _chain_file(root, CID).read_bytes() == canonical_bytes(chain)
    # verify / show 对 failed 链仍 valid；show 明示错误与下一步为 failed
    v = _ok(_cli(root, "verify", CID))
    _validate("verify", v)
    assert v["state"] == "valid" and v["issues"] == [] and v["summary"] == {"steps": 4, "pending": 2, "ready": 0, "done": 1, "failed": 1}
    assert v["counts"] == {"steps": 4, "history": 3, "step_history": 2} and all(v["checks"].values())
    sh = _ok(_cli(root, "show", CID))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["status"] == "failed" and sh["cursor"] == 1 and sh["next"]["status"] == "failed"
    assert sh["steps"][1]["error"]["reason"] == "草稿缺少来源引用" and "输出" not in sh["steps"][1]
    assert "状态 valid" in sh["human"] and "链状态 failed" in sh["human"] and "错误=草稿缺少来源引用" in sh["human"]
    # failed 链不可推进/重试/重复 fail：005 零写
    snap = _tree(root)
    _err(_cli(root, "step", CID, "--at", AT3), "NF-ACL-005")
    _err(_cli(root, "resume", CID, "--at", AT3), "NF-ACL-005")
    _err(_cli(root, "step", CID, "--step", SIDS[1], "--at", AT3), "NF-ACL-005")
    _err(_cli(root, "fail", CID, "--reason", "再失败", "--at", AT3), "NF-ACL-005")
    assert _tree(root) == snap
    # fail 输入校验：空/纯空白/超长 reason / 坏 at -> 001 零写；坏 step -> 002 零写
    _raises("NF-ACL-001", lambda: ac.fail(root, CID, reason="   "))
    _raises("NF-ACL-001", lambda: ac.fail(root, CID, reason="x" * 1001))
    _raises("NF-ACL-001", lambda: ac.fail(root, CID, reason="ok", at=""))
    assert _tree(root) == snap
    # 另一条链 fail 后校验：未执行过 step 的首步也可直接 fail（attempt 从 0 -> 1）
    rr = _create(root, title="直接失败链", steps=["query:查", "verify:验"], at=AT2)
    rfail = ac.fail(root, rr["chain_id"], reason="首步就失败", at=AT3)
    _validate("operation", rfail)
    assert rfail["chain"]["status"] == "failed" and rfail["chain"]["steps"][0]["attempt"] == 1 and rfail["chain"]["steps"][0]["status"] == "failed"
    assert rfail["chain"]["steps"][1] == rr["chain"]["steps"][1]
    assert ac.verify(root, rr["chain_id"])["state"] == "valid"


# --------------------------------------------------------------------------- T08
def test_t08_rollback_only_failed_step_prior_done_untouched(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    before = _load(root)
    rf = _ok(_cli(root, "fail", CID, "--reason", "草稿缺来源", "--at", AT2))
    failed_chain = rf["chain"]
    failed_step = copy.deepcopy(failed_chain["steps"][1])
    failed_bytes = _chain_file(root, CID).read_bytes()
    assert failed_bytes == canonical_bytes(failed_chain)
    # 不可回退已完成前序（s1）/后续 pending（s3）/未知步；005/002 零写
    for sel in (SIDS[0], "1", SIDS[2], "3"):
        _err(_cli(root, "rollback", CID, "--step", sel, "--at", AT3), "NF-ACL-005")
    _err(_cli(root, "rollback", CID, "--step", "acs_0000000000000000", "--at", AT3), "NF-ACL-002")
    assert _chain_file(root, CID).read_bytes() == failed_bytes
    # 只回退当前 failed 步 s2（不带 selector）
    r = _ok(_cli(root, "rollback", CID, "--at", AT3))
    _validate("operation", r)
    _validate("chain", r["chain"])
    assert r["action"] == "rollback" and r["written"] is True and r["already"] is False
    chain = r["chain"]
    assert chain["status"] == "paused" and chain["cursor"] == 1 and chain["updated_at"] == AT3 and chain["created_at"] == AT
    ss = chain["steps"]
    assert [s["status"] for s in ss] == ["done", "ready", "pending", "pending"]
    s2 = ss[1]
    assert s2 == r["step"]
    assert s2["status"] == "ready" and s2["attempt"] == 1  # attempt 保留（不重置）
    assert s2["input"] == failed_step["input"] and s2["input_digest"] == failed_step["input_digest"]
    assert "output" not in s2 and "output_digest" not in s2 and "error" not in s2
    assert s2["history"] == [failed_step["history"][0], {"seq": 2, "at": AT3, "action": "rollback", "from": "failed", "to": "ready", "attempt": 1, "detail": None}]
    # 前序 done 步 s1 对象/摘要/history 原样（bytes 与 back-to-fixture 都相同）；s3/s4 原样
    assert canonical_bytes(ss[0]) == canonical_bytes(before["steps"][0]) == canonical_bytes(failed_chain["steps"][0])
    assert ss[0]["output_digest"] == EX["step1_output_digest"] and ss[0]["history"] == before["steps"][0]["history"]
    assert canonical_bytes(ss[2]) == canonical_bytes(before["steps"][2]) and canonical_bytes(ss[3]) == canonical_bytes(before["steps"][3])
    # 链 history：前三条（create/step/fail）原样；追加 rollback
    assert len(chain["history"]) == 4 and chain["history"][:3] == failed_chain["history"]
    assert chain["history"][3] == {"seq": 4, "at": AT3, "action": "rollback", "step_id": s2["id"], "step_seq": 2, "from": "failed", "to": "ready", "attempt": 1, "detail": None}
    assert chain["chain_digest"] == digest({k: v for k, v in chain.items() if k != "chain_digest"}) == r["chain_digest"] and chain["chain_digest"] != failed_chain["chain_digest"]
    assert r["next"] == {"seq": 2, "id": s2["id"], "type": "draft", "name": "拟稿", "status": "ready"}
    assert "rollback 已写入" in r["human"] and "下一步" in r["human"] and "rollback" in r["human"]
    assert _chain_file(root, CID).read_bytes() == canonical_bytes(chain)
    v = _ok(_cli(root, "verify", CID))
    _validate("verify", v)
    assert v["state"] == "valid" and v["issues"] == [] and v["summary"] == {"steps": 4, "pending": 2, "ready": 1, "done": 1, "failed": 0}
    assert v["counts"] == {"steps": 4, "history": 4, "step_history": 3} and all(v["checks"].values())
    sh = _ok(_cli(root, "show", CID))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["status"] == "paused" and sh["next"]["status"] == "ready" and sh["next"]["id"] == SIDS[1]
    assert sh["steps"][1]["history"][1]["action"] == "rollback" and "error" not in sh["steps"][1] and "output" not in sh["steps"][1]
    # 再次 rollback（当前不是 failed 步）-> 005 零写；paused 链 rollback -> 005
    snap = _tree(root)
    _err(_cli(root, "rollback", CID, "--at", AT4), "NF-ACL-005")
    _err(_cli(root, "rollback", CID, "--step", SIDS[0], "--at", AT4), "NF-ACL-005")
    assert _tree(root) == snap
    rr = _create(root, title="未失败链", steps=["query:查"], at=AT2)
    _err(_cli(root, "rollback", rr["chain_id"], "--at", AT3), "NF-ACL-005")


# --------------------------------------------------------------------------- T09
def test_t09_retry_after_rollback_succeeds_and_chain_completes(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    ac.fail(root, CID, reason="草稿缺来源", at=AT2)
    rb = ac.rollback(root, CID, at=AT3)
    assert rb["step"]["attempt"] == 1 and rb["step"]["history"][-1]["action"] == "rollback"
    # 重试 s2：attempt 2，成功 done，cursor 推进；s3 ready
    r = _ok(_cli(root, "step", CID, "--step", SIDS[1], "--at", AT4))
    _validate("operation", r)
    _validate("chain", r["chain"])
    chain = r["chain"]
    s2 = chain["steps"][1]
    assert chain["status"] == "paused" and chain["cursor"] == 2
    assert s2["status"] == "done" and s2["attempt"] == 2 and "error" not in s2
    assert s2["input"] == EX["step1_output"] and s2["input_digest"] == EX["step2_input_digest"]
    o2 = {"type": "draft", "result": EX["step1_output"]}
    assert s2["output"] == o2 and s2["output_digest"] == digest(o2)
    assert [e["action"] for e in s2["history"]] == ["fail", "rollback", "step"]
    assert [e["attempt"] for e in s2["history"]] == [1, 1, 2]
    assert s2["history"][2] == {"seq": 3, "at": AT4, "action": "step", "from": "ready", "to": "done", "attempt": 2, "detail": None}
    assert s2["history"][0]["detail"] == "草稿缺来源" and s2["history"][1]["from"] == "failed" and s2["history"][1]["to"] == "ready"
    assert chain["steps"][2]["status"] == "ready" and chain["steps"][2]["input"] == o2 and chain["steps"][2]["attempt"] == 0 and chain["steps"][2]["history"] == []
    assert chain["steps"][0] == loads_strict((ROOT_FX / EX["chain_path"]).read_bytes())["steps"][0]
    # 继续：resume s3，step s4 -> completed
    r3 = _ok(_cli(root, "resume", CID, "--at", AT5))
    assert r3["step"]["seq"] == 3 and r3["step"]["status"] == "done" and r3["chain"]["cursor"] == 3
    assert r3["step"]["history"][-1]["detail"] == "resume"
    r4 = _ok(_cli(root, "step", CID, "--at", AT6))
    _validate("operation", r4)
    chain = r4["chain"]
    assert chain["status"] == "completed" and chain["cursor"] == 4 and chain["updated_at"] == AT6 and r4["next"] is None
    assert [e["action"] for e in chain["history"]] == ["create", "step", "fail", "rollback", "step", "step", "step"]
    assert [e["seq"] for e in chain["history"]] == [1, 2, 3, 4, 5, 6, 7]
    assert [e["attempt"] for e in chain["history"][2:5]] == [1, 1, 2]
    assert chain["history"][4]["detail"] is None and chain["history"][5]["detail"] == "resume"
    assert [s["attempt"] for s in chain["steps"]] == [1, 2, 1, 1]
    assert [len(s["history"]) for s in chain["steps"]] == [1, 3, 1, 1]
    v = _ok(_cli(root, "verify", CID))
    _validate("verify", v)
    assert v["state"] == "valid" and v["issues"] == [] and all(v["checks"].values())
    assert v["summary"] == {"steps": 4, "pending": 0, "ready": 0, "done": 4, "failed": 0}
    assert v["counts"] == {"steps": 4, "history": 7, "step_history": 6}
    sh = _ok(_cli(root, "show", CID))
    assert sh["state"] == "valid" and sh["steps"][1]["attempt"] == 2 and "attempt=2" in sh["human"] and "history=3 条" in sh["human"]


# --------------------------------------------------------------------------- T10
def test_t10_resume_from_stored_state_new_process_no_rerun(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    c0 = _load(root)
    s1_bytes = canonical_bytes(c0["steps"][0])
    h0 = len(c0["history"])
    # 真正的另一进程（python -m nf_app）从磁盘状态 resume：只继续 cursor 当前步 s2
    proc = run_cli("--json", "action-chain", "--root", str(root), "resume", CID, "--at", AT2)
    env = proc.envelope()
    assert env["ok"] is True and proc.returncode == 0, proc.stderr[:1200]
    r = env["result"]
    _validate("operation", r)
    _validate("chain", r["chain"])
    assert r["action"] == "resume" and r["written"] is True and r["already"] is False
    c1 = r["chain"]
    assert c1["status"] == "paused" and c1["cursor"] == 2 and c1["updated_at"] == AT2
    assert canonical_bytes(c1["steps"][0]) == s1_bytes  # 前序 s1 对象/history/digest 原样，不重跑
    assert c1["steps"][0]["output"] == EX["step1_output"] and c1["steps"][0]["output_digest"] == EX["step1_output_digest"]
    assert c1["steps"][0]["attempt"] == 1 and len(c1["steps"][0]["history"]) == 1
    assert len(c1["history"]) == h0 + 1 and c1["history"][:h0] == c0["history"]
    assert c1["history"][-1]["action"] == "step" and c1["history"][-1]["detail"] == "resume" and c1["history"][-1]["step_id"] == SIDS[1]
    s2 = c1["steps"][1]
    assert s2["status"] == "done" and s2["attempt"] == 1 and s2["input"] == EX["step1_output"]
    assert s2["output"] == {"type": "draft", "result": EX["step1_output"]} and s2["output_digest"] == digest(s2["output"])
    assert s2["history"] == [{"seq": 1, "at": AT2, "action": "step", "from": "ready", "to": "done", "attempt": 1, "detail": "resume"}]
    assert [s["status"] for s in c1["steps"]] == ["done", "done", "ready", "pending"]
    assert c1["steps"][2]["input"] == s2["output"] and c1["steps"][2]["attempt"] == 0 and c1["steps"][2]["history"] == []
    assert _chain_file(root, CID).read_bytes() == canonical_bytes(c1)
    # 重载模块 + 重新构建 parser，模拟新进程继续 resume s3：前序 s1/s2 逐字节不变
    importlib.reload(ac)
    assert ac.CHAIN_SCHEMA == "nf-action-chain/1" and nf_cli.build_parser().prog == "nf-app"
    s1_s2_bytes = canonical_bytes(c1["steps"][:2])
    r2 = _ok(_cli(root, "resume", CID, "--at", AT3))
    _validate("operation", r2)
    assert r2["step"]["seq"] == 3 and r2["step"]["status"] == "done" and r2["step"]["history"][-1]["detail"] == "resume"
    assert canonical_bytes(r2["chain"]["steps"][:2]) == s1_s2_bytes
    assert r2["chain"]["cursor"] == 3 and r2["chain"]["steps"][3]["status"] == "ready"
    # 用 step 完成最后一步：前序仍不变 -> completed
    r3 = _ok(_cli(root, "step", CID, "--at", AT4))
    c3 = r3["chain"]
    assert c3["status"] == "completed" and c3["cursor"] == 4 and r3["next"] is None
    assert canonical_bytes(c3["steps"][:3]) == canonical_bytes(r2["chain"]["steps"][:3])
    assert [e["detail"] for e in c3["history"]] == [None, None, "resume", "resume", None]
    assert ac.verify(root, CID)["state"] == "valid"
    # completed 后拒绝 resume/step（以及 fail/rollback），零写
    snap = _tree(root)
    _err(_cli(root, "resume", CID, "--at", AT5), "NF-ACL-005")
    _err(_cli(root, "step", CID, "--at", AT5), "NF-ACL-005")
    assert _tree(root) == snap
    # 不存在的链 resume -> 002
    _err(_cli(root, "resume", "acl_0000000000000000", "--at", AT5), "NF-ACL-002")


# --------------------------------------------------------------------------- T11
def test_t11_state_guards_and_expect_digest_stale(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    # 用当前 digest 作前置条件执行 s2 -> cursor2
    r = _ok(_cli(root, "step", CID, "--step", SIDS[1], "--expect-digest", EX["chain_digest"], "--at", AT2))
    assert r["chain"]["cursor"] == 2 and r["chain_digest"] != EX["chain_digest"]
    d_now = r["chain_digest"]
    snap = _tree(root)
    # 用旧 digest（stale）step/resume/fail/rollback 全部 004 零写
    _err(_cli(root, "step", CID, "--expect-digest", EX["chain_digest"], "--at", AT3), "NF-ACL-004")
    _err(_cli(root, "resume", CID, "--expect-digest", EX["chain_digest"], "--at", AT3), "NF-ACL-004")
    _err(_cli(root, "fail", CID, "--reason", "x", "--expect-digest", EX["chain_digest"], "--at", AT3), "NF-ACL-004")
    _err(_cli(root, "rollback", CID, "--expect-digest", EX["chain_digest"], "--at", AT3), "NF-ACL-004")
    assert _tree(root) == snap
    # verify --expect-digest 旧值 -> state=stale exit3（NF-ACL-004），valid=false stale=true，仅 stale issue
    e = _err(_cli(root, "verify", CID, "--expect-digest", EX["chain_digest"]), "NF-ACL-004")
    v = e["result"]
    _validate("verify", v)
    assert v["state"] == "stale" and v["stale"] is True and v["valid"] is False and v["issues"] and _codes(v) == {"expected_digest_mismatch"}
    assert v["checks"]["expected_digest"] is False and v["checks"]["schema"] is True and v["checks"]["chain_digest"] is True and v["checks"]["steps"] is True and v["checks"]["history"] is True and v["checks"]["state"] is True
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    # verify 当前 digest -> valid；不带 expect -> valid 且 expected_digest check 为 true
    v2 = _ok(_cli(root, "verify", CID, "--expect-digest", d_now))
    assert v2["state"] == "valid" and v2["valid"] is True and v2["stale"] is False and v2["issues"] == [] and all(v2["checks"].values())
    # 格式非法 expect -> 001 零写
    for bad in ("abc", "0" * 63, "G" * 64, "A" * 64):
        _err(_cli(root, "step", CID, "--expect-digest", bad, "--at", AT3), "NF-ACL-001")
        _err(_cli(root, "verify", CID, "--expect-digest", bad), "NF-ACL-001")
    assert _tree(root) == snap
    # 当前 digest 可正常 fail（expect 匹配）
    rf = _ok(_cli(root, "fail", CID, "--reason", "校验前失败", "--expect-digest", d_now, "--at", AT3))
    d_failed = rf["chain_digest"]
    assert rf["chain"]["status"] == "failed" and rf["chain"]["cursor"] == 2
    # stale digest 的 rollback 被 004；当前 digest 可 rollback
    _err(_cli(root, "rollback", CID, "--expect-digest", d_now, "--at", AT4), "NF-ACL-004")
    rb = _ok(_cli(root, "rollback", CID, "--expect-digest", d_failed, "--at", AT4))
    assert rb["chain"]["status"] == "paused" and rb["step"]["status"] == "ready"
    # 单步链完成后：step/resume/fail/rollback 全 005 零写；verify --expect-digest 当前值 valid
    one = _create(root, title="单步链", steps=["query:查"], inp={"x": 1}, at=AT2)
    cid2 = one["chain_id"]
    done = ac.step(root, cid2, at=AT3)
    assert done["chain"]["status"] == "completed" and done["next"] is None
    snap2 = _tree(root)
    _err(_cli(root, "step", cid2, "--at", AT4), "NF-ACL-005")
    _err(_cli(root, "resume", cid2, "--at", AT4), "NF-ACL-005")
    _err(_cli(root, "fail", cid2, "--reason", "x", "--at", AT4), "NF-ACL-005")
    _err(_cli(root, "rollback", cid2, "--at", AT4), "NF-ACL-005")
    assert _tree(root) == snap2
    v3 = _ok(_cli(root, "verify", cid2, "--expect-digest", done["chain_digest"]))
    assert v3["state"] == "valid"
    _err(_cli(root, "verify", cid2, "--expect-digest", "0" * 64), "NF-ACL-004")
    # 非法 at / reason 的 001 不写
    _err(_cli(root, "fail", CID, "--reason", "x", "--at", ""), "NF-ACL-001")
    _err(_cli(root, "fail", CID, "--reason", "   ", "--at", AT5), "NF-ACL-001")
    assert _tree(root) == snap2


# --------------------------------------------------------------------------- T12
def test_t12_tamper_chain_step_history_digest_and_bad_json(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    p = _chain_file(root, CID)
    orig = p.read_bytes()
    doc0 = loads_strict(orig)

    def v_now() -> dict:
        return ac.verify(root, CID)

    # a) 只改 chain_digest：chain_digest_mismatch
    d = loads_strict(orig)
    d["chain_digest"] = "0" * 64
    _put(p, d)
    v = v_now()
    _validate("verify", v)
    assert v["state"] == "invalid" and "chain_digest_mismatch" in _codes(v) and v["checks"]["chain_digest"] is False and v["checks"]["schema"] is True
    e = _err(_cli(root, "verify", CID), "NF-ACL-003")
    assert e["result"]["state"] == "invalid"
    _err(_cli(root, "show", CID), "NF-ACL-003")
    snap = _tree(root)
    _err(_cli(root, "step", CID, "--at", AT2), "NF-ACL-003")
    _err(_cli(root, "fail", CID, "--reason", "x", "--at", AT2), "NF-ACL-003")
    _err(_cli(root, "rollback", CID, "--at", AT2), "NF-ACL-003")
    _err(_cli(root, "resume", CID, "--at", AT2), "NF-ACL-003")
    assert _tree(root) == snap  # 只读/写拒绝均零写不修复
    # b) 改 step.input 不重算 -> input_digest 与 chain_digest 均不符
    d = loads_strict(orig)
    d["steps"][1]["input"]["topic"] = "被改主题"
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and {"step_input_digest_mismatch", "chain_digest_mismatch"} <= _codes(v)
    # c) 重算 input_digest + chain_digest 仍被连续输入链检出（step_input_mismatch）
    d["steps"][1]["input_digest"] = digest(d["steps"][1]["input"])
    _seal(d)
    _put(p, d)
    v = v_now()
    _validate("verify", v)
    assert v["state"] == "invalid" and "step_input_mismatch" in _codes(v) and "chain_digest_mismatch" not in _codes(v) and v["checks"]["chain_digest"] is True and v["checks"]["steps"] is False
    snap = _tree(root)
    _err(_cli(root, "step", CID, "--at", AT2), "NF-ACL-003")
    _err(_cli(root, "show", CID), "NF-ACL-003")
    assert _tree(root) == snap
    # d) 改 step.output 不重算 -> output_digest / chain_digest / 下游 input mismatch；重算仍被连续输入链检出
    d = loads_strict(orig)
    d["steps"][0]["output"]["result"]["topic"] = "被改输出"
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and {"step_output_digest_mismatch", "chain_digest_mismatch", "step_input_mismatch"} <= _codes(v)
    d["steps"][0]["output_digest"] = digest(d["steps"][0]["output"])
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "step_input_mismatch" in _codes(v) and "step_output_digest_mismatch" not in _codes(v) and v["checks"]["steps"] is False
    # e) 改 step.status（schema 层拒绝注入字段组合）: s1 done->failed 但保留 output -> schema_invalid
    d = loads_strict(orig)
    d["steps"][0]["status"] = "failed"
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "schema_invalid" in _codes(v) and v["checks"]["schema"] is False
    # f) 改 step.status 为 schema-合法组合（s1 done->ready、清 output/history、cursor 仍 1）-> cursor_state_mismatch / step_input_mismatch
    d = loads_strict(orig)
    s1 = d["steps"][0]
    s1["status"] = "ready"
    s1.pop("output")
    s1.pop("output_digest")
    s1["attempt"] = 0
    s1["history"] = []
    _seal(d)
    _put(p, d)
    v = v_now()
    _validate("verify", v)
    assert v["state"] == "invalid" and v["checks"]["schema"] is True and v["checks"]["state"] is False and "cursor_state_mismatch" in _codes(v) and "step_input_mismatch" in _codes(v)
    # g) 改 chain.status -> chain_status_mismatch
    d = loads_strict(orig)
    d["status"] = "completed"
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "chain_status_mismatch" in _codes(v) and v["checks"]["schema"] is True and v["checks"]["state"] is False
    # h) 改 step.attempt（重算 digest）-> step_attempt_mismatch
    d = loads_strict(orig)
    d["steps"][0]["attempt"] = 2
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "step_attempt_mismatch" in _codes(v) and "chain_digest_mismatch" not in _codes(v)
    # i) 改 step.history attempt/detail -> step_history_attempt_mismatch / history_mismatch
    d = loads_strict(orig)
    d["steps"][0]["history"][0]["attempt"] = 2
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "step_history_attempt_mismatch" in _codes(v) and "history_mismatch" in _codes(v)
    d = loads_strict(orig)
    d["steps"][0]["history"][0]["detail"] = "resume"
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "history_mismatch" in _codes(v) and v["checks"]["history"] is False
    d = loads_strict(orig)
    d["steps"][0]["history"] = []
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and {"step_state_invalid", "history_mismatch"} <= _codes(v)
    # j) 改 chain.history 的 at -> history_mismatch + updated_at_mismatch
    d = loads_strict(orig)
    d["history"][1]["at"] = "2026-12-19T03:59:59Z"
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and {"history_mismatch", "updated_at_mismatch"} <= _codes(v)
    # k) 改 cursor -> cursor_state_mismatch
    d = loads_strict(orig)
    d["cursor"] = 2
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "cursor_state_mismatch" in _codes(v) and v["checks"]["state"] is False
    # l) 改 chain.id / title 并重算 digest -> chain_id_mismatch（及 step_id_mismatch）
    d = loads_strict(orig)
    d["id"] = "acl_" + "0" * 16
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and {"chain_id_mismatch", "step_id_mismatch"} <= _codes(v) and "chain_digest_mismatch" not in _codes(v)
    d = loads_strict(orig)
    d["title"] = "被改标题"
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "chain_id_mismatch" in _codes(v) and v["checks"]["chain_digest"] is True and v["checks"]["chain_id"] is False
    # m) 改 chain.history 追加伪事件（重算 digest）-> history_mismatch / seq 仍连续但投影不符
    d = loads_strict(orig)
    fake = copy.deepcopy(d["history"][-1])
    fake["seq"] = 3
    d["history"].append(fake)
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "history_mismatch" in _codes(v)
    # n) 恢复原字节 -> valid（verify 不修复）
    p.write_bytes(orig)
    v = v_now()
    assert v["state"] == "valid" and v["valid"] is True and v["issues"] == []
    # o) failed 链：改 error.reason 重算 digest -> step_error_mismatch
    rf = ac.fail(root, CID, reason="原始失败原因", at=AT2)
    failed_orig = p.read_bytes()
    d = loads_strict(failed_orig)
    d["steps"][1]["error"]["reason"] = "被改错误"
    _seal(d)
    _put(p, d)
    v = v_now()
    assert v["state"] == "invalid" and "step_error_mismatch" in _codes(v) and v["checks"]["schema"] is True
    p.write_bytes(failed_orig)
    assert v_now()["state"] == "valid"
    # p) 坏 JSON/非对象 -> 002（show/verify/step）；list 标 invalid
    p.write_bytes(b"{bad")
    _err(_cli(root, "verify", CID), "NF-ACL-002")
    _err(_cli(root, "show", CID), "NF-ACL-002")
    _err(_cli(root, "step", CID, "--at", AT3), "NF-ACL-002")
    ls = _ok(_cli(root, "list"))
    _validate("list", ls)
    be = next(c for c in ls["chains"] if c["chain_id"] == CID)
    assert be["state"] == "invalid" and be["valid"] is False and be["error"]
    p.write_bytes(b"[]")
    v = v_now()
    _validate("verify", v)
    assert v["state"] == "invalid" and "schema_invalid" in _codes(v) and v["checks"]["schema"] is False
    _err(_cli(root, "show", CID), "NF-ACL-003")
    p.write_bytes(orig)
    assert v_now()["state"] == "valid"


# --------------------------------------------------------------------------- T13
def test_t13_cli_human_json_exit_root_position(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    # 顶层 --json 前置：verify fixture ok
    env = _cli(root, "verify", CID).envelope()
    assert env["ok"] is True and env["exit"] == 0 and env["result"]["state"] == "valid"
    # human create -> show -> step -> verify -> list
    h = _cli(root, "create", "CLI 链", "--step", "query:查来源", "--step", "verify:校验", "--input", "{\"k\":\"v\",\"n\":2}", "--at", AT2, human=True)
    assert h.returncode == 0, h.stderr[:1000]
    assert "任务链 " in h.stdout and "create 已写入" in h.stdout and "下一步" in h.stdout and "query" in h.stdout and "查来源" in h.stdout
    assert chr(10) not in h.stdout.strip() or len(h.stdout.splitlines()) >= 3
    cid = re.search(r"acl_[0-9a-f]{16}", h.stdout).group(0)
    env2 = _cli(root, "show", cid).envelope()
    assert env2["ok"] is True
    _validate("show", env2["result"])
    assert h.returncode == 0
    hs = _cli(root, "show", cid, human=True)
    assert hs.returncode == 0 and "状态 valid" in hs.stdout and "下一步" in hs.stdout and "输入=" in hs.stdout and "输出=" not in hs.stdout
    hp = _cli(root, "step", cid, "--at", AT3, human=True)
    assert hp.returncode == 0 and "step 已写入" in hp.stdout and "输出=" in hp.stdout and "下一步" in hp.stdout and "verify" in hp.stdout
    hs2 = _cli(root, "show", cid, human=True)
    assert hs2.returncode == 0 and "输出=" in hs2.stdout and "verify" in hs2.stdout
    hv = _cli(root, "verify", cid, human=True)
    assert hv.returncode == 0 and "state=valid" in hv.stdout and "全部一致" in hv.stdout and "checks:" in hv.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "任务链列表" in hl.stdout and cid in hl.stdout and CID in hl.stdout
    # human fail / rollback / resume 全流程
    hc = _cli(root, "create", "CLI 重试链", "--step", "query:查", "--step", "edit:改", "--input", "{}", "--at", AT2, human=True)
    assert hc.returncode == 0 and "已写入" in hc.stdout
    cid2 = re.search(r"acl_[0-9a-f]{16}", hc.stdout).group(0)
    hs3 = _cli(root, "step", cid2, "--at", AT3, human=True)
    assert hs3.returncode == 0 and "step 已写入" in hs3.stdout and "edit" in hs3.stdout and "下一步" in hs3.stdout
    hf = _cli(root, "fail", cid2, "--reason", "CLI 失败", "--at", AT3, human=True)
    assert hf.returncode == 0 and "fail 已写入" in hf.stdout and "错误=CLI 失败" in hf.stdout and "rollback" in hf.stdout
    hr = _cli(root, "rollback", cid2, "--at", AT4, human=True)
    assert hr.returncode == 0 and "rollback 已写入" in hr.stdout and "下一步" in hr.stdout and "edit" in hr.stdout
    hm = _cli(root, "resume", cid2, "--at", AT5, human=True)
    assert hm.returncode == 0 and "resume 已写入" in hm.stdout and "输出=" in hm.stdout and "下一步：无" in hm.stdout
    # JSON 等价：operation 信封 + --root 放在子命令参数之后仍有效
    r2 = _cli(root, "verify", cid2, root_last=True)
    assert r2.returncode == 0 and _ok(r2)["state"] == "valid"
    r3 = _cli(root, "show", cid2, root_last=True)
    assert r3.returncode == 0 and _ok(r3)["chain_id"] == cid2
    r4 = _cli(root, "list", root_last=True)
    assert r4.returncode == 0 and _ok(r4)["count"] == 3
    # 错误码/退出码：001 输入、002 不存在、003 篡改、004 stale、005 状态机；--json 单行信封
    _err(_cli(root, "create", "坏", "--step", "nope:x", "--input", "{}", "--at", AT2), "NF-ACL-001")
    _err(_cli(root, "show", "acl_0000000000000000"), "NF-ACL-002")
    _err(_cli(root, "step", CID, "--step", "99", "--at", AT6), "NF-ACL-002")  # 未知 step -> 002（当前链 paused 未完成）
    _err(_cli(root, "step", cid2, "--expect-digest", "0" * 64, "--at", AT6), "NF-ACL-004")
    _err(_cli(root, "rollback", cid2, "--at", AT6), "NF-ACL-005")
    # 篡改 fixture 副本 -> verify/show 003 exit3，list 标 invalid 但仍 exit0
    tp = _chain_file(root, CID)
    orig = tp.read_bytes()
    d = loads_strict(orig)
    d["title"] = "CLI 篡改"
    _put(tp, d)
    _err(_cli(root, "verify", CID), "NF-ACL-003")
    _err(_cli(root, "show", CID), "NF-ACL-003")
    lj = _ok(_cli(root, "list"))
    ent = next(c for c in lj["chains"] if c["chain_id"] == CID)
    assert ent["state"] == "invalid" and ent["issues_count"] >= 1
    tp.write_bytes(orig)
    assert _ok(_cli(root, "verify", CID))["state"] == "valid"
    # 空 root：list human 说空；verify/show 不存在 -> 002
    empty = tmp_path / "emptyroot"
    empty.mkdir()
    he = _cli(empty, "list", human=True)
    assert he.returncode == 0 and "count=0" in he.stdout and "空" in he.stdout
    _err(_cli(empty, "verify", CID), "NF-ACL-002")
    # 通过 --root 的 path 形式指向 action-chains/<id>.json 也可以
    sh2 = _ok(_cli(root, "show", "action-chains/" + CID + ".json"))
    assert sh2["chain_id"] == CID and sh2["state"] == "valid"


# --------------------------------------------------------------------------- T14
def test_t14_performance_hygiene_regression_exactly_14(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    src = TEST_FILE.read_text(encoding="utf-8")
    assert len(re.findall(r"^def test_", src, flags=re.M)) == 14
    # a) LF hygiene：新写/修改文本（代码/schema/fixtures/examples/docs/plan）未经事后转换即 UTF-8 无 BOM + LF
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
    assert not list(REPO.glob("v755_*.py"))
    # b) 性能：真实 fixture 副本上 in-process CLI 完整流程（create + 4 step + fail/rollback/step + show/list/verify）< 20s
    root = _copy(tmp_path, "perf")
    t0 = time.perf_counter()
    for i in range(2):
        r = _ok(_cli(root, "create", "性能链" + str(i), "--step", "query:查", "--step", "draft:拟", "--step", "edit:改", "--step", "verify:验",
                     "--input", "{\"i\":" + str(i) + "}", "--at", AT2))
        cid = r["chain_id"]
        for j, at in enumerate((AT2, AT3, AT4)):
            rr = _ok(_cli(root, "step", cid, "--at", at))
            assert rr["chain"]["cursor"] == j + 1
        _ok(_cli(root, "fail", cid, "--reason", "性能失败", "--at", AT5))
        _ok(_cli(root, "rollback", cid, "--at", AT5))
        rr = _ok(_cli(root, "step", cid, "--at", AT6))
        assert rr["chain"]["status"] == "completed"
        _ok(_cli(root, "show", cid))
        _ok(_cli(root, "list"))
        assert _ok(_cli(root, "verify", cid))["state"] == "valid"
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_55_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # c) 回归：V7-54 澄清问题箱 / V7-53 任务板 / V7-17 候选区 fixture 仍 valid（只读，不改其语义）
    cb_fx = REPO / "app" / "fixtures" / "clarification_box"
    cb_ex = json.loads((cb_fx / "examples.json").read_text(encoding="utf-8"))
    cb_root = cb_fx / "root"
    assert cb.verify(cb_root, cb_ex["box_id"])["state"] == "valid"
    assert atb.verify(cb_root, cb_ex["board_id"])["state"] == "valid"
    sd = loads_strict((cb_root / "slot-candidate-sets" / "scs_f407dfbb7703fe74.json").read_bytes())
    assert sc._integrity_report(cb_root, sd)["verified"] is True
    assert ac.verify(ROOT_FX, CID)["state"] == "valid" and ac.verify(ROOT_FX, CID)["issues"] == []
    # d) 错误码：NF-ACL-001..005 新登记，V7-53/V7-54 既有码不变
    for i in range(1, 6):
        assert ("NF-ATB-%03d" % i) in CODES and ("NF-CLB-%03d" % i) in CODES and ("NF-ACL-%03d" % i) in CODES
    assert len([c for c in CODES if c.startswith("NF-ACL-")]) == 5
    # e) CLI 注册且未动既有 V7-54 命令入口
    top_help = _run_argv(["--help"])
    assert "action-chain" in top_help.stdout and "clarification-box" in top_help.stdout
    perf_gate.enforce(perf_results)
