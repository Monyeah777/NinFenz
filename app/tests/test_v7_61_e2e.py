"""V7-61 AI 交接续跑（nf-handoff-pack/1）e2e（14 道）。

T01 10 份 closed schema/夹具摘要复算/7 错误码/8 子命令 help/docs §123/plan §10/纯 Python AST/恰好 14 道；
T02 真实未完成 V7-55 paused chain 只读 export + --attach V7-54 context；源 root 零改动；幂等/冲突/已完成 007/非法 001/002 零写；
T03 SBAR 由真实 state+context 自动派生：已完成步骤+outputs/current/blockers/next，verify/derive 复算一致；
T04 manifest sha256/bytes/manifest_digest/pack_digest/id 公式按最终 LF 磁盘字节复算；
T05 import 新 root awaiting_acceptance、原 pack/来源 root 零改动、record 初始 history/state_digests/work 镜像、verify valid；
T06 accept 前 resume 一律 005 零写 + accept 人工闸（缺 confirm/机器 by/空 reason）005 零写；
T07 accept confirm+具名人类 by+非空 reason → accepted + history import 原样保留+accept 追加 + 幂等/重复拒绝/expect stale 004 零写；
T08 accept 后 resume 仅从 cursor 当前步继续下一步不重跑前序；旧 chain history/steps 原样保留并追加；wrong step/expect stale/completed 拒零写；可完成；
T09 before/after brief：之前做过什么/当前/blockers/next/acceptance/history 逐阶段可看；旧日志前缀不变；完成后仍可看；
T10 show/list（pack/imported/坏 record 不静默跳过）与 digest/human；
T11 tamper pack（SBAR/manifest/file/state/pack_digest/task/source，重算 digest 仍 invalid）+ 坏 JSON 002；show/brief/import 拒且零写不修复；
T12 missing/extra/context 篡改 → invalid 003 零写；缺失目标 002；
T13 in-process + 真实子进程 CLI 信封/human/--root 位置/错误码/exit/accept/accept gate/resume/verify/stale；
T14 import 幂等/同 id 异内容冲突 006、record/accept/work state tamper 与 stale 004 零写、性能、全部新文本 LF 无 BOM、fixture 最终字节摘要、V7-60/V7-55/V7-54 回归 smoke、无 temp 落盘、恰好 14 道。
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
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import handoff_pack as hp  # noqa: E402
from nf_app import action_chain as ac  # noqa: E402
from nf_app import cost_limit as cl  # noqa: E402
from nf_app import clarification_box as cb  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "handoff"
PACK_FX = FX / "pack"
ROOT_FX = FX / "imported"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "handoff"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-61_AI_HANDOFF_CONTINUE_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "handoff_pack.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "handoff_cmd.py"
TEST_FILE = Path(__file__).resolve()
SRC_ROOT = REPO / "app" / "fixtures" / "action_chain" / "root"
SRC_CHAIN = "acl_6dc9733f4ff627ed"
SRC_CHAIN_REL = "action-chains/" + SRC_CHAIN + ".json"
CTX_SRC = REPO / "app" / "fixtures" / "clarification_box" / "root" / "clarification-context" / "att_c7716b382e520b4b.json"
CTX_PACK_REL = "context/clarification_context/att_c7716b382e520b4b.json"
CHAIN_REL = "state/action-chains/" + SRC_CHAIN + ".json"
PID = EX["id"]
AT0 = "2026-12-19T11:30:00Z"
AT1 = "2026-12-19T11:31:00Z"
AT2 = "2026-12-19T11:33:00Z"
AT3 = "2026-12-19T11:34:00Z"
AT4 = "2026-12-19T11:35:00Z"
AT5 = "2026-12-19T11:36:00Z"
AT6 = "2026-12-19T11:40:00Z"
AT7 = "2026-12-19T11:59:00Z"
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
TITLES = {
    "pack": "nf-handoff-pack/1", "record": "nf-handoff-import-record/1", "export": "nf-handoff-export/1",
    "import": "nf-handoff-import/1", "accept": "nf-handoff-accept/1", "resume": "nf-handoff-resume/1",
    "show": "nf-handoff-show/1", "brief": "nf-handoff-brief/1", "list": "nf-handoff-list/1", "verify": "nf-handoff-verify/1",
}
SUBS = ["export", "show", "list", "brief", "import", "accept", "resume", "verify"]
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
HND_CODES = ["NF-HND-%03d" % i for i in range(1, 8)]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http",
                    "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
VALIDATORS: dict[str, Draft202012Validator] = {}
_CACHED_PARSER = None


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert "\n" not in text, "--json 必须是单行 JSON"
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_argv(argv: list[str]) -> _InProcResult:
    global _CACHED_PARSER
    out = io.StringIO()
    err = io.StringIO()
    if _CACHED_PARSER is None:
        _CACHED_PARSER = nf_cli.build_parser()
    orig = nf_cli.build_parser
    nf_cli.build_parser = lambda: _CACHED_PARSER
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nf_cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _cli(root: Path, *args: str, human: bool = False, root_last: bool = False) -> _InProcResult:
    base = ["handoff"] if human else ["--json", "handoff"]
    if root_last:
        return _run_argv(base + list(args) + ["--root", str(root)])
    if human:
        return _run_argv(base + ["--root", str(root)] + list(args))
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == CODES[code]["exit"], (code, env, res.stderr[:800])
    assert env["error"]["code"] == code, env["error"]
    return env


def _raises(code: str, fn) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    return ei.value


def _v(key: str) -> Draft202012Validator:
    v = VALIDATORS.get(key)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / hp.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [(list(e.absolute_path), e.message[:220]) for e in errs[:5]])


def _copy_root(tmp_path: Path, name: str = "root") -> Path:
    dst = tmp_path / name
    shutil.copytree(ROOT_FX, dst)
    return dst


def _copy_pack(tmp_path: Path, name: str = "pack") -> Path:
    dst = tmp_path / name
    shutil.copytree(PACK_FX, dst)
    return dst


def _read(path: Path) -> dict:
    return loads_strict(path.read_bytes())


def _put(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj))


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _reseal_pack_digest(doc: dict) -> dict:
    doc["pack_digest"] = digest({k: v for k, v in doc.items() if k != "pack_digest"})
    return doc


def _seal_pack(doc: dict, *, new_id: bool = True) -> dict:
    doc["manifest_digest"] = digest({"schema": "nf-handoff-manifest/1", "files": doc["files"]})
    if new_id:
        doc["id"] = "hfp_" + digest({"schema": "nf-handoff-pack-id/1", "source": doc["source"], "files": doc["files"]})[:16]
    doc["pack_digest"] = digest({k: v for k, v in doc.items() if k != "pack_digest"})
    return doc


def _rehash_hist(rec: dict, i: int) -> None:
    e = rec["history"][i]
    e["entry_digest"] = digest({k: v for k, v in e.items() if k != "entry_digest"})


def _seal_record(rec: dict) -> dict:
    rec["record_digest"] = digest({k: v for k, v in rec.items() if k != "record_digest"})
    return rec


def _record(root: Path, hid: str = PID) -> dict:
    return _read(root / "handoffs" / hid / "record.json")


def _record_path(root: Path, hid: str = PID) -> Path:
    return root / "handoffs" / hid / "record.json"


def _work_chain(root: Path, hid: str = PID) -> dict:
    return _read(root / "handoffs" / hid / "work" / CHAIN_REL)


def _source_chain() -> dict:
    return _read(SRC_ROOT / SRC_CHAIN_REL)


def _dir_files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_codes_help_docs_ast() -> None:
    assert set(hp.SCHEMA_FILES) == set(TITLES)
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 10
    for key, title in TITLES.items():
        path = SCHEMA_ROOT / hp.SCHEMA_FILES[key]
        raw = path.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, path
        doc = json.loads(raw.decode("utf-8"))
        assert doc["$schema"] == DRAFT and doc["title"] == title, key
        assert doc["type"] == "object" and doc["additionalProperties"] is False, key
        assert doc.get("required"), key
        Draft202012Validator.check_schema(doc)
    main = json.loads((SCHEMA_ROOT / hp.SCHEMA_FILES["pack"]).read_text(encoding="utf-8"))
    for k in ("schema", "id", "created_at", "by", "source", "task", "sbar", "files", "manifest_digest", "pack_digest"):
        assert k in main["properties"], k
    for k in ("situation", "background", "assessment", "recommendation"):
        assert k in main["$defs"]["sbar"]["properties"], k
    rec = json.loads((SCHEMA_ROOT / hp.SCHEMA_FILES["record"]).read_text(encoding="utf-8"))
    assert rec["properties"]["status"]["enum"] == ["awaiting_acceptance", "accepted"]
    for k in ("accepted_by", "accepted_at", "reason", "history", "state_digests", "record_digest", "chain_path", "work_path"):
        assert k in rec["properties"], k
    for name in ("source", "task", "sbar", "file_entry", "state_digest", "actor", "acceptance", "step_summary"):
        assert main["$defs"][name]["additionalProperties"] is False, name
    for code in HND_CODES:
        assert code in CODES and CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"], code
    assert [CODES[c]["exit"] for c in HND_CODES] == [1, 2, 3, 3, 1, 1, 1]
    for sub in SUBS:
        res = _run_argv(["handoff", sub, "--help"])
        assert res.returncode == 0 and sub in res.stdout, (sub, res.stderr[:300])
    top = _run_argv(["handoff", "--help"])
    assert top.returncode == 0
    for sub in SUBS:
        assert sub in top.stdout, sub
    full = _run_argv(["--help"])
    assert full.returncode == 0 and "handoff" in full.stdout
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    bt = chr(96)
    assert "## 123. " + bt + "nf handoff" + bt in cli_text and "nf-handoff-pack/1" in cli_text and "MCP/Studio" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "test_v7_61_e2e.py" in plan_text and "14 passed" in plan_text, "plan §10 需记录执行结果与 14 passed"
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in FORBIDDEN_IMPORT, (mod.name, n)
    # fixture pack tree LF/no BOM, examples files digest/bytes agree with final LF disk bytes
    disks = {p.relative_to(PACK_FX).as_posix(): p for p in sorted(PACK_FX.rglob("*")) if p.is_file()}
    assert set(EX["files"]) == set(disks) - {"handoff.json"}, set(EX["files"]) ^ set(disks)
    for rel, meta in EX["files"].items():
        raw = disks[rel].read_bytes()
        assert sha256_hex(raw) == meta["sha256"] and len(raw) == meta["bytes"], rel
        assert not raw.startswith(BOM) and b"\r\n" not in raw, rel
        raw.decode("utf-8")
    ex_raw = (FX / "examples.json").read_bytes()
    assert not ex_raw.startswith(BOM) and b"\r\n" not in ex_raw
    pack = _read(PACK_FX / "handoff.json")
    assert EX["id"] == PID == pack["id"] == "hfp_20355afbb2e0d9ce"
    assert EX["pack_digest"] == pack["pack_digest"] == "0ca4d590e932c87b20813bdf6f7505af93a3562f7aa562b7f93a9f0d4946ecff"
    assert pack["manifest_digest"] == EX["manifest_digest"] == digest({"schema": "nf-handoff-manifest/1", "files": pack["files"]})
    assert pack["pack_digest"] == digest({k: v for k, v in pack.items() if k != "pack_digest"})
    assert (PACK_FX / "handoff.json").read_bytes() == canonical_bytes(pack)
    _validate("pack", pack)
    _validate("record", _record(ROOT_FX))
    rec_doc = _record(ROOT_FX)
    assert rec_doc["status"] == "awaiting_acceptance" and rec_doc["accepted_by"] is None and rec_doc["accepted_at"] is None
    assert rec_doc["reason"] is None and len(rec_doc["history"]) == 1 and rec_doc["history"][0]["action"] == "import"
    assert rec_doc["record_digest"] == EX["import"]["record_digest"] == digest({k: v for k, v in rec_doc.items() if k != "record_digest"})
    assert (ROOT_FX / "handoffs" / PID / "record.json").read_bytes() == canonical_bytes(rec_doc)
    rep = hp.verify(PACK_FX)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["valid"] is True and rep["stale"] is False and rep["issues"] == []
    rep2 = hp.verify(ROOT_FX, PID)
    _validate("verify", rep2)
    assert rep2["state"] == "valid" and rep2["handoff_status"] == "awaiting_acceptance" and rep2["issues"] == []
    assert rep2["verify_digest"] == digest({k: v for k, v in rep2.items() if k != "verify_digest"})
    b = hp.brief(ROOT_FX, PID)
    _validate("brief", b)
    assert b["brief_digest"] == EX["brief"]["brief_digest"] == digest({k: v for k, v in b.items() if k != "brief_digest"})
    assert b["sbar"] == EX["sbar"] and b["progress"] == {"cursor": 1, "total_steps": 4, "done": 1, "remaining": 3, "chain_status": "paused"}
    assert b["can_resume"] is False and b["acceptance"]["needs_human_acceptance"] is True
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests


# --------------------------------------------------------------------------- T02
def test_t02_export_real_paused_chain_readonly_idempotent_and_refusals(tmp_path: Path) -> None:
    src_before = _tree(SRC_ROOT)
    ctx_before = sha256_hex(CTX_SRC.read_bytes())
    out = tmp_path / "pack"
    res = hp.export_pack(SRC_ROOT, SRC_CHAIN, out, by="agent:relay", at=AT0, attachments=[("clarification_context", CTX_SRC)])
    _validate("export", res)
    _validate("pack", res["pack"])
    assert res["schema"] == "nf-handoff-export/1" and res["action"] == "export"
    assert res["written"] is True and res["already"] is False
    assert res["id"] == PID and res["created_at"] == AT0 and res["by"] == "agent:relay"
    assert res["pack_digest"] == EX["pack_digest"] and res["manifest_digest"] == EX["manifest_digest"]
    assert res["source"] == EX["source"] == {"kind": "action_chain", "chain_id": SRC_CHAIN, "chain_digest": _source_chain()["chain_digest"]}
    assert [f["path"] for f in res["files"]] == [CHAIN_REL, CTX_PACK_REL]
    assert [f["role"] for f in res["files"]] == ["action_chain", "clarification_context"]
    # source chain bytes copied verbatim (history/steps/cursor/log untouched) + context bytes verbatim
    assert (out / CHAIN_REL).read_bytes() == (SRC_ROOT / SRC_CHAIN_REL).read_bytes()
    assert (out / CTX_PACK_REL).read_bytes() == CTX_SRC.read_bytes()
    assert (out / "handoff.json").read_bytes() == canonical_bytes(res["pack"])
    assert not (out / "handoff.json").read_bytes().startswith(BOM) and b"\r\n" not in (out / "handoff.json").read_bytes()
    # read-only: source root and real V7-54 context untouched
    assert _tree(SRC_ROOT) == src_before and sha256_hex(CTX_SRC.read_bytes()) == ctx_before
    assert _tree(out) == _tree(PACK_FX)  # same real fixture pack
    # same out + same state => already zero write
    tree1 = _tree(out)
    res2 = hp.export_pack(SRC_ROOT, SRC_CHAIN, out, by="agent:relay", at=AT0, attachments=[("clarification_context", CTX_SRC)])
    _validate("export", res2)
    assert res2["written"] is False and res2["already"] is True and res2["pack_digest"] == res["pack_digest"]
    assert _tree(out) == tree1
    # same out different --at => conflict zero write (same id, different pack_digest)
    _raises("NF-HND-006", lambda: hp.export_pack(SRC_ROOT, SRC_CHAIN, out, by="agent:relay", at=AT6, attachments=[("clarification_context", CTX_SRC)]))
    assert _tree(out) == tree1 and _tree(SRC_ROOT) == src_before
    # new out + different --at: same state => same id derived from state/files, different pack_digest (created_at)
    out2 = tmp_path / "pack2"
    res3 = hp.export_pack(SRC_ROOT, SRC_CHAIN, out2, by="agent:relay", at=AT6, attachments=[("clarification_context", CTX_SRC)])
    _validate("export", res3)
    assert res3["written"] is True and res3["id"] == PID and res3["pack_digest"] != res["pack_digest"]
    assert _tree(out2 / CHAIN_REL) == _tree(out / CHAIN_REL)
    # completed chain is not handoff-able -> NF-HND-007 zero write
    croot = tmp_path / "completed-root"
    cr = ac.create(croot, "done task", ["query:one"], {"x": 1}, at=AT0)
    ac.resume(croot, cr["chain_id"], at=AT1)
    assert ac.show(croot, cr["chain_id"])["status"] == "completed"
    cbefore = _tree(croot)
    outc = tmp_path / "out-completed"
    _raises("NF-HND-007", lambda: hp.export_pack(croot, cr["chain_id"], outc, at=AT0))
    assert not outc.exists() and _tree(croot) == cbefore
    # missing source chain -> NF-HND-002
    _raises("NF-HND-002", lambda: hp.export_pack(SRC_ROOT, "acl_" + "0" * 16, tmp_path / "no-such-out", at=AT0))
    # invalid at / invalid attachment specs / missing attach / duplicate path / reserved role -> NF-HND-001 zero write
    for name, kw in (
        ("bad-at", dict(at="not-a-time")),
        ("bad-role", dict(attachments=[("Bad-Role", CTX_SRC)])),
        ("reserved-role", dict(attachments=[("action_chain", CTX_SRC)])),
        ("missing-attach", dict(attachments=[("clarification_context", tmp_path / "nope.json")])),
        ("dup-attach", dict(attachments=[("clarification_context", CTX_SRC), ("clarification_context", CTX_SRC)])),
        ("bad-attach-spec", dict(attachments=[("clarification_context",)])),
    ):
        o = tmp_path / ("bad-" + name)
        opts = dict(by="agent:relay", at=AT0)
        opts.update(kw)
        _raises("NF-HND-001", lambda o=o, opts=opts: hp.export_pack(SRC_ROOT, SRC_CHAIN, o, **opts))
        assert not o.exists(), name
    _raises("NF-HND-001", lambda: hp.export_pack(SRC_ROOT, SRC_CHAIN, tmp_path / "bad-by", by="", at=AT0))
    assert not (tmp_path / "bad-by").exists()


# --------------------------------------------------------------------------- T03
def test_t03_sbar_derived_from_real_state_and_context_not_handwritten(tmp_path: Path) -> None:
    chain = _source_chain()
    pack = _read(PACK_FX / "handoff.json")
    sbar = pack["sbar"]
    bg, asm = sbar["background"], sbar["assessment"]
    # background = real completed steps + outputs
    assert bg["total_steps"] == 4 and bg["done_count"] == 1 and bg["history_count"] == 2
    assert [c["seq"] for c in bg["completed"]] == [1]
    c = bg["completed"][0]
    step1 = chain["steps"][0]
    assert step1["status"] == "done" and step1["attempt"] == 1
    assert c["id"] == step1["id"] == "acs_10ffda2ea609d6f2" and c["name"] == "查来源" and c["type"] == "query" and c["attempt"] == 1
    assert c["input_digest"] == step1["input_digest"] == "559148e4819ce93250e9bde2960caa97f62ee1a3f2846397c8f13c1ddbf4f18c"
    assert c["output_digest"] == step1["output_digest"] == "ad051000b1acf182529b49e9144785f762c16dd6f0a06430199f21fd9a337759"
    assert c["output_summary"] == hp._output_summary(step1)
    assert "V7-55 任务链" in c["output_summary"] and "query" in c["output_summary"] and len(c["output_summary"]) <= 320
    # assessment = real current cursor + current ready step + real blockers from V7-54 clarification context
    assert asm["status"] == "paused" and asm["cursor"] == 1 and asm["remaining_count"] == 3
    assert asm["current_step"] == {"seq": 2, "id": "acs_b60ca92a346e8719", "name": "拟稿", "type": "draft", "status": "ready"}
    assert asm["open_questions"] == ["clq_657ef6426d1447c6", "clq_00b15dea2e9bb020"]
    assert asm["blocking_questions"] == ["clq_657ef6426d1447c6"]
    assert any("clq_657ef6426d1447c6" in b for b in asm["blockers"])
    assert asm["contexts"] == [{"path": CTX_PACK_REL, "role": "clarification_context", "task_id": "att_c7716b382e520b4b",
                                "complete": False, "open_count": 2, "blocking_count": 1}]
    assert "发布准备" in sbar["situation"] and "cursor=1" in sbar["situation"] and "1/4" in sbar["situation"]
    rec_txt = sbar["recommendation"]
    for tok in ("resume", "拟稿", "不要重跑", "clq_657ef6426d1447c6", "人工确认", "accept --confirm"):
        assert tok in rec_txt, tok
    assert sbar == EX["sbar"]
    # derive from state+context bytes directly == stored pack sbar (not handwritten)
    att = [(CTX_PACK_REL, "clarification_context", (PACK_FX / CTX_PACK_REL).read_bytes())]
    derived = hp.derive_sbar(chain, att)
    assert derived == sbar
    assert hp.derive_sbar(chain, []) != sbar  # blockers/questions really come from attached context
    # a fresh export from source+context reproduces exactly the same SBAR
    res = hp.export_pack(SRC_ROOT, SRC_CHAIN, tmp_path / "sb", at=AT0, by="agent:relay", attachments=[("clarification_context", CTX_SRC)])
    assert res["sbar"] == sbar
    # show/brief surface the derived SBAR and human readable done/current/next
    sh = hp.show(PACK_FX)
    _validate("show", sh)
    assert sh["sbar"] == sbar and sh["steps"][0]["output_summary"] == c["output_summary"]
    b = hp.brief(PACK_FX)
    _validate("brief", b)
    assert b["sbar"] == sbar and b["next"] == sbar["recommendation"]
    assert b["progress"] == {"cursor": 1, "total_steps": 4, "done": 1, "remaining": 3, "chain_status": "paused"}
    for tok in ("done #1", "查来源", c["output_digest"], "V7-55 任务链", "current: #2", "拟稿", "blockers:", "clq_657ef6426d1447c6", "next:"):
        assert tok in b["human"], tok


# --------------------------------------------------------------------------- T04
def test_t04_manifest_sha_bytes_pack_digest_id_formula_recomputed_from_final_lf_bytes(tmp_path: Path) -> None:
    pack = _read(PACK_FX / "handoff.json")
    assert pack["schema"] == "nf-handoff-pack/1"
    assert len(pack["files"]) == 2
    for f in pack["files"]:
        raw = (PACK_FX / f["path"]).read_bytes()
        assert f["sha256"] == sha256_hex(raw) and f["bytes"] == len(raw), f["path"]
        assert not raw.startswith(BOM) and b"\r\n" not in raw
        assert f["path"].startswith(("state/", "context/"))
    assert pack["files"][0]["sha256"] == sha256_hex((SRC_ROOT / SRC_CHAIN_REL).read_bytes()) == "b16bc62bc47bbc9b9be3f515abf6d2f9bb59ca3da8c845bef62fca9c6058eb7f"
    assert pack["files"][0]["bytes"] == 1781 and pack["files"][1]["bytes"] == 1318
    assert pack["files"][1]["sha256"] == sha256_hex(CTX_SRC.read_bytes())
    assert pack["manifest_digest"] == digest({"schema": "nf-handoff-manifest/1", "files": pack["files"]})
    assert pack["id"] == "hfp_" + digest({"schema": "nf-handoff-pack-id/1", "source": pack["source"], "files": pack["files"]})[:16]
    assert pack["pack_digest"] == digest({k: v for k, v in pack.items() if k != "pack_digest"})
    assert (PACK_FX / "handoff.json").read_bytes() == canonical_bytes(pack)
    assert pack["manifest_digest"] == EX["manifest_digest"] and pack["pack_digest"] == EX["pack_digest"]
    assert EX["files"] == {f["path"]: {"sha256": f["sha256"], "bytes": f["bytes"], "role": f["role"]} for f in pack["files"]}
    # fixture imported record binds the same manifest: state_digests sha/bytes == pack files
    rec = _record(ROOT_FX)
    for it in rec["state_digests"]:
        raw = (ROOT_FX / rec["work_path"] / it["path"]).read_bytes()
        assert it["sha256"] == sha256_hex(raw) and it["bytes"] == len(raw)
    assert [(x["path"], x["sha256"], x["bytes"]) for x in rec["state_digests"]] == sorted(
        [(f["path"], f["sha256"], f["bytes"]) for f in pack["files"]], key=lambda x: x[0])
    # changing any file byte without updating manifest is caught by file digest/bytes checks
    d = _copy_pack(tmp_path, "raw-bytes")
    p = d / CTX_PACK_REL
    p.write_bytes(p.read_bytes() + b" ")
    rep = hp.verify(d)
    _validate("verify", rep)
    codes = {i["code"] for i in rep["issues"]}
    assert rep["state"] == "invalid" and "file_digest_mismatch" in codes and "file_bytes_mismatch" in codes
    assert rep["checks"]["files"] is False and rep["checks"]["pack_digest"] is True
    rep2 = hp.verify(PACK_FX)
    _validate("verify", rep2)
    assert rep2["state"] == "valid" and all(rep2["checks"].values()) and rep2["verify_digest"] == digest({k: v for k, v in rep2.items() if k != "verify_digest"})
    assert rep2["target_kind"] == "pack" and rep2["counts"] == {"errors": 0, "stale": 0, "issues": 0}


# --------------------------------------------------------------------------- T05
def test_t05_import_new_root_awaiting_original_untouched_work_mirror(tmp_path: Path) -> None:
    pack_before = _tree(PACK_FX)
    src_before = _tree(SRC_ROOT)
    fixture_root_before = _tree(ROOT_FX)
    root = tmp_path / "new-root"
    assert not root.exists()
    res = hp.import_pack(PACK_FX, root, at=AT1)
    _validate("import", res)
    _validate("record", res["record"])
    assert res["schema"] == "nf-handoff-import/1" and res["action"] == "import"
    assert res["written"] is True and res["already"] is False
    assert res["id"] == PID and res["status"] == "awaiting_acceptance" and res["pack_digest"] == EX["pack_digest"]
    assert res["handoff_path"] == "handoffs/%s/record.json" % PID
    recp = _record_path(root)
    rec = _read(recp)
    assert rec == res["record"] == _record(ROOT_FX)
    assert rec["record_digest"] == EX["import"]["record_digest"] and res["record_digest"] == rec["record_digest"]
    assert recp.read_bytes() == canonical_bytes(rec) and not recp.read_bytes().startswith(BOM)
    assert rec["status"] == "awaiting_acceptance"
    assert rec["accepted_by"] is None and rec["accepted_at"] is None and rec["reason"] is None
    assert rec["imported_at"] == AT1 and rec["imported_by"] == {"id": "nf handoff import", "kind": "system", "name": "nf handoff import"}
    assert rec["pack_path"] == "handoffs/%s/pack/handoff.json" % PID
    assert rec["work_path"] == "handoffs/%s/work" % PID
    assert rec["chain_rel"] == CHAIN_REL and rec["chain_path"] == "handoffs/%s/work/%s" % (PID, CHAIN_REL)
    assert rec["chain_id"] == SRC_CHAIN and rec["chain_digest"] == _source_chain()["chain_digest"]
    assert len(rec["history"]) == 1
    h = rec["history"][0]
    assert h["seq"] == 1 and h["action"] == "import" and h["at"] == AT1 and h["by"] == rec["imported_by"]
    assert h["status_before"] == "pack" and h["status_after"] == "awaiting_acceptance"
    assert h["state_digests"] == rec["state_digests"] and h["chain_digest_after"] == rec["chain_digest"]
    assert h["entry_digest"] == digest({k: v for k, v in h.items() if k != "entry_digest"})
    assert rec["record_digest"] == digest({k: v for k, v in rec.items() if k != "record_digest"})
    # only handoffs/<id>/{pack,work,record.json} written in new root
    assert set(_dir_files(root)) == set(
        ["handoffs/%s/record.json" % PID, "handoffs/%s/pack/handoff.json" % PID,
         "handoffs/%s/pack/%s" % (PID, CHAIN_REL), "handoffs/%s/pack/%s" % (PID, CTX_PACK_REL),
         "handoffs/%s/work/%s" % (PID, CHAIN_REL), "handoffs/%s/work/%s" % (PID, CTX_PACK_REL)])
    # mirrored bytes: pack snapshot == original pack; work == source state exactly
    assert (root / rec["pack_path"]).read_bytes() == (PACK_FX / "handoff.json").read_bytes()
    assert (root / "handoffs" / PID / "pack" / CHAIN_REL).read_bytes() == (PACK_FX / CHAIN_REL).read_bytes()
    assert (root / "handoffs" / PID / "work" / CHAIN_REL).read_bytes() == (SRC_ROOT / SRC_CHAIN_REL).read_bytes()
    assert (root / "handoffs" / PID / "work" / CTX_PACK_REL).read_bytes() == CTX_SRC.read_bytes()
    # original pack, original source root, and fixture imported root untouched
    assert _tree(PACK_FX) == pack_before and _tree(SRC_ROOT) == src_before and _tree(ROOT_FX) == fixture_root_before
    # verify valid, all checks true, brief says awaiting & cannot resume
    rep = hp.verify(root, PID)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["valid"] is True and all(rep["checks"].values())
    assert rep["target_kind"] == "imported" and rep["handoff_status"] == "awaiting_acceptance"
    assert rep["record_digest"] == rec["record_digest"] and rep["pack_digest"] == rec["pack_digest"]
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    sh = hp.show(root, PID)
    _validate("show", sh)
    assert sh["kind"] == "imported" and sh["status"] == "awaiting_acceptance" and sh["record_digest"] == rec["record_digest"]
    assert sh["source"] == EX["source"] and sh["sbar"] == EX["sbar"]
    assert sh["acceptance"] == {"status": "awaiting_acceptance", "accepted_by": None, "accepted_at": None, "reason": None,
                                "needs_human_acceptance": True, "can_resume": False}
    assert sh["state"]["chain_path"] == rec["chain_path"] and sh["state"]["done"] == 1 and sh["state"]["remaining"] == 3
    b = hp.brief(root, PID)
    _validate("brief", b)
    assert b["brief_digest"] == digest({k: v for k, v in b.items() if k != "brief_digest"})
    assert b["can_resume"] is False and b["status"] == "awaiting_acceptance" and b["next"] == EX["sbar"]["recommendation"]
    assert b["steps"][0]["status"] == "done" and b["steps"][1]["status"] == "ready" and b["steps"][3]["status"] == "pending"
    assert not (root / "action-chains").exists()


# --------------------------------------------------------------------------- T06
def test_t06_before_accept_resume_rejected_and_accept_gate(tmp_path: Path) -> None:
    root = _copy_root(tmp_path, "awaiting")
    snap = _tree(root)
    rec_before = _record(root)
    for at in (AT2, AT3):
        _raises("NF-HND-005", lambda at=at: hp.resume(root, PID, at=at))
        _raises("NF-HND-005", lambda at=at: hp.resume(root, PID, step_ref=2, at=at))
    assert _tree(root) == snap and _record(root) == rec_before and _work_chain(root) == _source_chain()
    gate_cases = [
        dict(confirm=False, by="alice", reason="ok"), dict(confirm=None, by="alice", reason="ok"),
        dict(by="alice", reason="ok"),
        dict(confirm=True, by=None, reason="ok"), dict(confirm=True, by="", reason="ok"), dict(confirm=True, by="   ", reason="ok"),
        dict(confirm=True, by="gpt-4", reason="ok"), dict(confirm=True, by="ai:reviewer", reason="ok"), dict(confirm=True, by="bot", reason="ok"),
        dict(confirm=True, by={"id": "ai", "kind": "system", "name": "auto"}, reason="ok"),
        dict(confirm=True, by={"id": "bot", "kind": "human", "name": "x"}, reason="ok"),
        dict(confirm=True, by={"id": "alice", "kind": "model", "name": "alice"}, reason="ok"),
        dict(confirm=True, by={"id": "alice", "kind": "human", "name": "Alice", "extra": 1}, reason="ok"),
        dict(confirm=True, by="alice", reason=None), dict(confirm=True, by="alice", reason=""), dict(confirm=True, by="alice", reason="   "),
        dict(confirm=True, by="alice", reason="x" * 1001),
    ]
    for kw in gate_cases:
        _raises("NF-HND-005", lambda kw=kw: hp.accept(root, PID, at=AT2, **kw))
    assert _tree(root) == snap and _record(root) == rec_before
    # invalid --at / bad expect digest -> NF-HND-001 zero write; wrong expect -> stale NF-HND-004 zero write
    _raises("NF-HND-001", lambda: hp.accept(root, PID, confirm=True, by="alice", reason="ok", at="not-a-time"))
    _raises("NF-HND-001", lambda: hp.accept(root, PID, confirm=True, by="alice", reason="ok", at=AT2, expect_digest="zz"))
    e = _raises("NF-HND-004", lambda: hp.accept(root, PID, confirm=True, by="alice", reason="ok", at=AT2, expect_digest="0" * 64))
    assert e.result["state"] == "stale" and [i["code"] for i in e.result["issues"]] == ["expected_digest_mismatch"]
    assert _tree(root) == snap and _record(root)["status"] == "awaiting_acceptance"
    rep = hp.verify(root, PID)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["handoff_status"] == "awaiting_acceptance"


# --------------------------------------------------------------------------- T07
def test_t07_accept_requires_confirm_human_reason_and_appends_history(tmp_path: Path) -> None:
    root = _copy_root(tmp_path, "accept")
    base_rec = _record(root)
    work_before = _tree(root / "handoffs" / PID / "work")
    snap_before = _tree(root / "handoffs" / PID / "pack")
    reason = "接续发布准备，人工确认"
    res = hp.accept(root, PID, confirm=True, by="alice", reason=reason, at=AT2)
    _validate("accept", res)
    rec = _record(root)
    _validate("record", rec)
    _validate("verify", hp.verify(root, PID))
    assert res["schema"] == "nf-handoff-accept/1" and res["action"] == "accept"
    assert res["written"] is True and res["already"] is False and res["status"] == "accepted"
    assert res["id"] == PID and res["accepted_by"] == {"id": "alice", "kind": "human", "name": "alice"}
    assert res["accepted_at"] == AT2 and res["reason"] == reason and res["history_count"] == 2
    assert res["handoff_path"] == "handoffs/%s/record.json" % PID
    assert rec == res["record"] and rec["record_digest"] == res["record_digest"]
    assert rec["status"] == "accepted" and rec["accepted_by"] == {"id": "alice", "kind": "human", "name": "alice"}
    assert rec["accepted_at"] == AT2 and rec["reason"] == reason
    # old import event retained verbatim, accept appended
    assert len(rec["history"]) == 2 and rec["history"][0] == base_rec["history"][0]
    a = rec["history"][1]
    assert a["seq"] == 2 and a["action"] == "accept" and a["at"] == AT2 and a["by"] == rec["accepted_by"]
    assert a["confirm"] is True and a["reason"] == reason
    assert a["status_before"] == "awaiting_acceptance" and a["status_after"] == "accepted"
    assert a["state_digests"] == base_rec["state_digests"] and a["chain_digest_after"] == base_rec["chain_digest"]
    assert a["entry_digest"] == digest({k: v for k, v in a.items() if k != "entry_digest"})
    assert rec["record_digest"] == digest({k: v for k, v in rec.items() if k != "record_digest"})
    assert rec["state_digests"] == base_rec["state_digests"] and rec["chain_digest"] == base_rec["chain_digest"]
    assert recp_bytes_ok(root)
    # accept does not touch work state or pack snapshot
    assert _tree(root / "handoffs" / PID / "work") == work_before
    assert _tree(root / "handoffs" / PID / "pack") == snap_before
    # verify/brief/show after accept
    v = hp.verify(root, PID)
    _validate("verify", v)
    assert v["state"] == "valid" and v["handoff_status"] == "accepted" and all(v["checks"].values())
    b = hp.brief(root, PID)
    _validate("brief", b)
    assert b["acceptance"]["status"] == "accepted" and b["acceptance"]["accepted_by"] == {"id": "alice", "kind": "human", "name": "alice"}
    assert b["acceptance"]["accepted_at"] == AT2 and b["acceptance"]["reason"] == reason
    assert b["acceptance"]["needs_human_acceptance"] is False and b["can_resume"] is True
    assert b["history_counts"] == {"chain": 2, "handoff": 2}
    assert "accepted_by=alice" in b["human"] and "can_resume=true" in b["human"]
    # same human+reason again -> idempotent already zero write (keeps original at)
    tree1 = _tree(root)
    res2 = hp.accept(root, PID, confirm=True, by="alice", reason=reason, at=AT6)
    _validate("accept", res2)
    assert res2["written"] is False and res2["already"] is True and res2["accepted_at"] == AT2
    assert res2["record_digest"] == res["record_digest"] and _tree(root) == tree1
    # different human or different reason after accepted -> gate reject zero write
    _raises("NF-HND-005", lambda: hp.accept(root, PID, confirm=True, by="bob", reason=reason, at=AT6))
    _raises("NF-HND-005", lambda: hp.accept(root, PID, confirm=True, by="alice", reason="another reason", at=AT6))
    assert _tree(root) == tree1
    # dict human with role is accepted; expect-digest mismatch stale 004 zero write
    root2 = _copy_root(tmp_path, "accept2")
    _raises("NF-HND-004", lambda: hp.accept(root2, PID, confirm=True, by="alice", reason="ok", at=AT2, expect_digest="0" * 64))
    assert _tree(root2) == _tree(ROOT_FX)
    res3 = hp.accept(root2, PID, confirm=True, by={"id": "alice", "kind": "human", "name": "Alice", "role": "owner"},
                     reason="owner handoff confirm", at=AT2, expect_digest=EX["import"]["record_digest"])
    _validate("accept", res3)
    assert res3["accepted_by"] == {"id": "alice", "kind": "human", "name": "Alice", "role": "owner"}
    assert res3["record_digest"] != EX["import"]["record_digest"] and res3["written"] is True


def recp_bytes_ok(root: Path, hid: str = PID) -> bool:
    p = _record_path(root, hid)
    return p.read_bytes() == canonical_bytes(_read(p)) and not p.read_bytes().startswith(BOM)


# --------------------------------------------------------------------------- T08
def test_t08_resume_after_accept_only_next_step_no_rerun_logs_preserved_until_completed(tmp_path: Path) -> None:
    root = _copy_root(tmp_path, "resume")
    base_chain = _source_chain()
    acc = hp.accept(root, PID, confirm=True, by="alice", reason="human confirm", at=AT2)
    rec_acc = _record(root)
    snap = _tree(root)
    r1 = hp.resume(root, PID, at=AT3, by="bob")
    _validate("resume", r1)
    _validate("record", r1["record"])
    _validate("verify", hp.verify(root, PID))
    assert r1["schema"] == "nf-handoff-resume/1" and r1["action"] == "resume" and r1["written"] is True and r1["already"] is False
    assert r1["id"] == PID and r1["handoff_id"] == PID and r1["status"] == "accepted"
    assert r1["chain_status"] == "paused" and r1["cursor"] == 2 and r1["history_count"] == 3 and r1["chain_history_count"] == 3
    step2 = r1["step"]
    expected_output = ac.execute_builtin("draft", copy.deepcopy(base_chain["steps"][1]["input"]))
    assert step2["seq"] == 2 and step2["id"] == "acs_b60ca92a346e8719" and step2["name"] == "拟稿" and step2["type"] == "draft"
    assert step2["status"] == "done" and step2["attempt"] == 1 and step2["output"] == expected_output
    assert step2["output_digest"] == digest(expected_output)
    assert r1["next"] == {"seq": 3, "id": "acs_d64af161b4ed7369", "type": "edit", "name": "改稿", "status": "ready"}
    chain1 = _work_chain(root)
    # completed prefix not rerun: step1 identical (attempt=1, output, history), old chain history prefix identical
    assert chain1["steps"][0] == base_chain["steps"][0]
    assert chain1["steps"][0]["attempt"] == 1 and len(chain1["steps"][0]["history"]) == 1
    assert chain1["history"][:2] == base_chain["history"]
    assert len(chain1["history"]) == 3 and chain1["history"][2]["action"] == "step" and chain1["history"][2]["step_seq"] == 2
    assert chain1["steps"][1]["status"] == "done" and chain1["steps"][1]["attempt"] == 1 and chain1["steps"][1]["history"][0]["action"] == "step"
    assert chain1["steps"][1]["history"][0]["detail"] == "resume"
    # step3 ready with input = step2 output, step4 still pending (only one step executed)
    assert chain1["steps"][2]["status"] == "ready" and chain1["steps"][2]["input"] == expected_output
    assert chain1["steps"][2]["input_digest"] == step2["output_digest"] and chain1["steps"][3]["status"] == "pending"
    assert chain1["cursor"] == 2 and chain1["status"] == "paused" and chain1["updated_at"] == AT3
    # record history: import + accept prefix verbatim, resume event appended
    rec1 = _record(root)
    assert rec1["history"][:2] == rec_acc["history"] and rec1["history"][:1] == acc["record"]["history"][:1]
    h = rec1["history"][2]
    assert h["seq"] == 3 and h["action"] == "resume" and h["at"] == AT3 and h["by"] == {"id": "bob", "kind": "agent", "name": "bob"}
    assert h["step"] == {"seq": 2, "id": "acs_b60ca92a346e8719", "name": "拟稿", "type": "draft", "attempt": 1}
    assert h["cursor_before"] == 1 and h["cursor_after"] == 2 and h["status_before"] == "paused" and h["status_after"] == "paused"
    assert h["chain_digest_before"] == base_chain["chain_digest"] and h["chain_digest_after"] == chain1["chain_digest"]
    for sd in h["state_digests"]:
        raw = (root / "handoffs" / PID / "work" / sd["path"]).read_bytes()
        assert sd["sha256"] == sha256_hex(raw) and sd["bytes"] == len(raw)
    assert h["state_digests"] == rec1["state_digests"] and rec1["chain_digest"] == chain1["chain_digest"]
    assert rec1["record_digest"] == digest({k: v for k, v in rec1.items() if k != "record_digest"})
    assert h["entry_digest"] == digest({k: v for k, v in h.items() if k != "entry_digest"})
    assert rec1["history"][:2] == rec_acc["history"]
    # wrong --step / stale expect rejected 005/004 zero write
    snap1 = _tree(root)
    _raises("NF-HND-005", lambda: hp.resume(root, PID, step_ref=1, at=AT4))
    _raises("NF-HND-005", lambda: hp.resume(root, PID, step_ref=4, at=AT4))
    _raises("NF-HND-005", lambda: hp.resume(root, PID, step_ref="acs_10ffda2ea609d6f2", at=AT4))
    _raises("NF-HND-004", lambda: hp.resume(root, PID, at=AT4, expect_digest="0" * 64))
    assert _tree(root) == snap1
    # continue: step 3 then step 4 -> completed; cursor/counts/history grow, prefixes intact
    r2 = hp.resume(root, PID, at=AT4)
    _validate("resume", r2)
    assert r2["step"]["seq"] == 3 and r2["step"]["name"] == "改稿" and r2["step"]["type"] == "edit" and r2["cursor"] == 3 and r2["chain_status"] == "paused"
    r3 = hp.resume(root, PID, at=AT5)
    _validate("resume", r3)
    assert r3["step"]["seq"] == 4 and r3["step"]["name"] == "校验" and r3["step"]["type"] == "verify"
    assert r3["step"]["output"]["ok"] is True and r3["step"]["output"]["type"] == "verify"
    assert r3["cursor"] == 4 and r3["chain_status"] == "completed" and r3["next"] is None
    assert r3["history_count"] == 5 and r3["chain_history_count"] == 5
    chain3 = _work_chain(root)
    assert [s["status"] for s in chain3["steps"]] == ["done", "done", "done", "done"]
    assert [s["attempt"] for s in chain3["steps"]] == [1, 1, 1, 1]  # none of the prior steps rerun
    assert chain3["steps"][0] == base_chain["steps"][0] and chain3["history"][:2] == base_chain["history"]
    assert [h["action"] for h in chain3["history"]] == ["create", "step", "step", "step", "step"]
    assert [h["detail"] for h in chain3["history"][2:]] == ["resume", "resume", "resume"]
    rec3 = _record(root)
    assert [h["action"] for h in rec3["history"]] == ["import", "accept", "resume", "resume", "resume"]
    assert rec3["history"][:3] == rec1["history"]  # prior record events incl first resume untouched
    assert rec3["history"][4]["step"]["seq"] == 4 and rec3["history"][4]["status_after"] == "completed"
    assert rec3["chain_digest"] == chain3["chain_digest"]
    v = hp.verify(root, PID)
    _validate("verify", v)
    assert v["state"] == "valid" and v["handoff_status"] == "accepted" and all(v["checks"].values()), v["issues"]
    # completed: resume rejected NF-HND-005 zero write, logs remain; brief still readable
    snap3 = _tree(root)
    _raises("NF-HND-005", lambda: hp.resume(root, PID, at=AT6))
    assert _tree(root) == snap3
    b = hp.brief(root, PID)
    _validate("brief", b)
    assert b["progress"] == {"cursor": 4, "total_steps": 4, "done": 4, "remaining": 0, "chain_status": "completed"}
    assert b["can_resume"] is False and [c["seq"] for c in b["sbar"]["background"]["completed"]] == [1, 2, 3, 4]
    assert b["history_counts"] == {"chain": 5, "handoff": 5}
    assert "任务已完成" in b["next"] and "done #4" in b["human"] and "校验" in b["human"]
    assert _work_chain(root)["history"] == chain3["history"] and len(_work_chain(root)["history"]) == 5


# --------------------------------------------------------------------------- T09
def test_t09_brief_before_after_shows_what_done_current_blockers_next_and_logs_never_cleared(tmp_path: Path) -> None:
    root = _copy_root(tmp_path, "brief")
    base_chain = _source_chain()
    base_rec = _record(root)
    b0 = hp.brief(root, PID)
    _validate("brief", b0)
    assert b0["brief_digest"] == digest({k: v for k, v in b0.items() if k != "brief_digest"})
    assert b0["kind"] == "imported" and b0["id"] == PID and b0["status"] == "awaiting_acceptance"
    assert b0["source"] == base_rec["source"] and b0["task"]["title"] == "发布准备" and b0["task"]["task_ref"] == "rel-prep-001"
    assert [c["seq"] for c in b0["sbar"]["background"]["completed"]] == [1]
    assert "V7-55 任务链" in b0["sbar"]["background"]["completed"][0]["output_summary"]
    assert b0["progress"] == {"cursor": 1, "total_steps": 4, "done": 1, "remaining": 3, "chain_status": "paused"}
    assert b0["sbar"]["assessment"]["current_step"]["seq"] == 2 and b0["sbar"]["assessment"]["current_step"]["name"] == "拟稿"
    assert any("clq_657ef6426d1447c6" in x for x in b0["blockers"])
    assert "resume" in b0["next"] and "拟稿" in b0["next"] and "不要重跑" in b0["next"]
    assert b0["acceptance"]["needs_human_acceptance"] is True and b0["can_resume"] is False
    assert b0["history_counts"] == {"chain": 2, "handoff": 1}
    for tok in ("handoff brief", PID, "done #1", "查来源", "output_digest=ad051000", "current: #2", "拟稿", "blockers:", "clq_657ef6426d1447c6", "next:", "acceptance:"):
        assert tok in b0["human"], tok
    # pack brief shows same initial state
    bp = hp.brief(root, PACK_FX)
    _validate("brief", bp)
    assert bp["kind"] == "pack" and bp["status"] == "pack" and bp["sbar"] == b0["sbar"] and bp["can_resume"] is False
    # after accept
    hp.accept(root, PID, confirm=True, by="alice", reason="confirmed handoff", at=AT2)
    b1 = hp.brief(root, PID)
    _validate("brief", b1)
    assert b1["status"] == "accepted" and b1["acceptance"]["status"] == "accepted"
    assert b1["acceptance"]["accepted_by"]["id"] == "alice" and b1["acceptance"]["reason"] == "confirmed handoff"
    assert b1["acceptance"]["accepted_at"] == AT2 and b1["acceptance"]["needs_human_acceptance"] is False and b1["can_resume"] is True
    assert b1["history_counts"] == {"chain": 2, "handoff": 2}
    assert b1["sbar"] == b0["sbar"] and b1["progress"] == b0["progress"]
    assert "accepted_by=alice" in b1["human"] and "can_resume=true" in b1["human"]
    # after first resume
    hp.resume(root, PID, at=AT3)
    b2 = hp.brief(root, PID)
    _validate("brief", b2)
    assert b2["progress"] == {"cursor": 2, "total_steps": 4, "done": 2, "remaining": 2, "chain_status": "paused"}
    assert [c["seq"] for c in b2["sbar"]["background"]["completed"]] == [1, 2]
    assert b2["sbar"]["background"]["completed"][1]["name"] == "拟稿" and "draft" in b2["sbar"]["background"]["completed"][1]["output_summary"]
    assert b2["sbar"]["assessment"]["current_step"]["seq"] == 3 and b2["sbar"]["assessment"]["current_step"]["name"] == "改稿"
    assert "改稿" in b2["next"] and b2["history_counts"] == {"chain": 3, "handoff": 3}
    assert "done #2" in b2["human"] and "current: #3" in b2["human"]
    # after all resumes: completed, logs still visible and original prefixes intact
    hp.resume(root, PID, at=AT4)
    hp.resume(root, PID, at=AT5)
    b3 = hp.brief(root, PID)
    _validate("brief", b3)
    assert b3["status"] == "accepted" and b3["can_resume"] is False
    assert b3["progress"] == {"cursor": 4, "total_steps": 4, "done": 4, "remaining": 0, "chain_status": "completed"}
    assert [c["seq"] for c in b3["sbar"]["background"]["completed"]] == [1, 2, 3, 4]
    assert b3["sbar"]["assessment"]["current_step"] is None and b3["sbar"]["assessment"]["remaining_count"] == 0
    assert "任务已完成" in b3["next"] and b3["history_counts"] == {"chain": 5, "handoff": 5}
    for tok in ("done #1", "查来源", "done #2", "拟稿", "done #3", "改稿", "done #4", "校验"):
        assert tok in b3["human"], tok
    assert "current: (none)" in b3["human"]
    # logs never cleared: original chain history/steps and original record import event verbatim prefixes
    chain_now = _work_chain(root)
    assert chain_now["history"][:2] == base_chain["history"]
    assert chain_now["steps"][0] == base_chain["steps"][0]
    assert len(chain_now["history"]) == 5 and len(chain_now["steps"]) == 4
    rec_now = _record(root)
    assert rec_now["history"][0] == base_rec["history"][0]
    assert [h["action"] for h in rec_now["history"]] == ["import", "accept", "resume", "resume", "resume"]
    sh = hp.show(root, PID)
    _validate("show", sh)
    assert sh["chain_history"] == chain_now["history"] and sh["record_history"] == rec_now["history"]
    assert sh["sbar"] == b3["sbar"] and sh["steps"] == b3["steps"]


# --------------------------------------------------------------------------- T10
def test_t10_show_list_pack_imported_bad_records_and_digests(tmp_path: Path) -> None:
    root = _copy_root(tmp_path, "show")
    sp = hp.show(root, PACK_FX)
    _validate("show", sp)
    assert sp["kind"] == "pack" and sp["status"] == "pack" and sp["id"] == PID
    assert sp["show_digest"] == digest({k: v for k, v in sp.items() if k != "show_digest"})
    assert sp["record_digest"] is None and sp["record_history"] == []
    assert sp["acceptance"] == {"status": "pack", "accepted_by": None, "accepted_at": None, "reason": None,
                                "needs_human_acceptance": True, "can_resume": False}
    assert sp["state"]["chain_status"] == "paused" and sp["state"]["cursor"] == 1 and sp["state"]["done"] == 1 and sp["state"]["remaining"] == 3
    assert sp["state"]["chain_history_count"] == 2 and sp["state"]["chain_path"] == CHAIN_REL
    assert [s["status"] for s in sp["steps"]] == ["done", "ready", "pending", "pending"]
    assert sp["steps"][0]["output_summary"] == EX["sbar"]["background"]["completed"][0]["output_summary"]
    assert len(sp["chain_history"]) == 2 and sp["chain_history"][0]["action"] == "create"
    assert sp["sbar"] == EX["sbar"] and sp["human"].startswith("handoff brief")
    si = hp.show(root, PID)
    _validate("show", si)
    assert si["kind"] == "imported" and si["status"] == "awaiting_acceptance" and si["id"] == PID
    assert si["record_digest"] == EX["import"]["record_digest"] and si["pack_digest"] == EX["pack_digest"]
    assert si["state"]["chain_path"] == EX["import"]["chain_path"]
    assert si["record_history"] == _record(root)["history"] and len(si["record_history"]) == 1
    assert si["acceptance"]["needs_human_acceptance"] is True and si["acceptance"]["can_resume"] is False
    assert si["show_digest"] == digest({k: v for k, v in si.items() if k != "show_digest"})
    assert si["sbar"] == sp["sbar"] and si["source"] == sp["source"] and si["steps"] == sp["steps"]
    # show by handoff.json / record.json / imported directory paths
    assert hp.show(tmp_path, PACK_FX / "handoff.json") == sp
    assert hp.show(root, _record_path(root)) == si
    assert hp.show(tmp_path, root / "handoffs" / PID) == si
    # list empty root: no error, no creation
    empty = tmp_path / "empty-root"
    le = hp.list_handoffs(empty)
    _validate("list", le)
    assert le["count"] == 0 and le["handoffs"] == [] and le["invalid"] == []
    assert le["list_digest"] == digest({k: v for k, v in le.items() if k != "list_digest"})
    assert not empty.exists()
    # list imported awaiting
    li = hp.list_handoffs(root)
    _validate("list", li)
    assert li["count"] == 1 and li["invalid"] == [] and li["handoffs"][0] == {
        "id": PID, "status": "awaiting_acceptance", "source_kind": "action_chain", "title": "发布准备", "task_ref": "rel-prep-001",
        "chain_status": "paused", "cursor": 1, "total_steps": 4, "done": 1, "pack_digest": EX["pack_digest"],
        "record_digest": EX["import"]["record_digest"], "imported_at": AT1, "history_count": 1, "accepted_by": None,
    }
    assert li["list_digest"] == digest({k: v for k, v in li.items() if k != "list_digest"})
    assert PID in li["human"] and "status=awaiting_acceptance" in li["human"]
    # bad record files are reported in invalid[] not silently skipped
    bad = tmp_path / "bad-list"
    shutil.copytree(root, bad)
    (bad / "handoffs" / "hfp_0000000000000000").mkdir(parents=True)
    (bad / "handoffs" / "hfp_0000000000000000" / "record.json").write_bytes(b"{broken")
    (bad / "handoffs" / "hfp_1111111111111111").mkdir(parents=True)
    lb = hp.list_handoffs(bad)
    _validate("list", lb)
    assert lb["count"] == 1 and len(lb["invalid"]) == 2
    assert {x["id"] for x in lb["invalid"]} == {"hfp_0000000000000000", "hfp_1111111111111111"}
    assert all(x["reason"] for x in lb["invalid"])
    assert lb["list_digest"] == digest({k: v for k, v in lb.items() if k != "list_digest"})
    assert "invalid" in lb["human"] and "missing record.json" in lb["human"]
    # show on bad record -> NF-HND-002; verify on missing -> NF-HND-002
    _raises("NF-HND-002", lambda: hp.show(bad, "hfp_0000000000000000"))
    _raises("NF-HND-002", lambda: hp.verify(tmp_path / "nowhere", PID))
    _raises("NF-HND-002", lambda: hp.show(root, "hfp_" + "0" * 16))


# --------------------------------------------------------------------------- T11
def test_t11_tamper_pack_even_resealed_invalid_show_brief_import_zero_write_no_repair(tmp_path: Path) -> None:
    def run_case(name: str, mutate, expected: str) -> None:
        d = _copy_pack(tmp_path, "t-" + name)
        doc = _read(d / "handoff.json")
        mutate(d, doc)
        (d / "handoff.json").write_bytes(canonical_bytes(doc))
        before = _tree(d)
        rep = hp.verify(d)
        _validate("verify", rep)
        assert rep["state"] == "invalid" and rep["valid"] is False and rep["stale"] is False, (name, rep["state"], rep["issues"][:3])
        codes = {i["code"] for i in rep["issues"]}
        assert expected in codes, (name, expected, sorted(codes))
        assert rep["counts"]["errors"] >= 1 and rep["checks"]["schema"] is True
        assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
        _raises("NF-HND-003", lambda: hp.show(d))
        _raises("NF-HND-003", lambda: hp.brief(d))
        target = tmp_path / ("imp-" + name)
        _raises("NF-HND-003", lambda: hp.import_pack(d, target, at=AT1))
        assert not target.exists(), name
        assert _tree(d) == before, "verify/show/brief/import must not repair tampered pack"

    def m_sbar(d, doc):
        doc["sbar"]["background"]["completed"][0]["output_summary"] = "forged summary"
        _reseal_pack_digest(doc)
    run_case("sbar", m_sbar, "sbar_mismatch")

    def m_task(d, doc):
        doc["task"]["done"] = 3
        _reseal_pack_digest(doc)
    run_case("task", m_task, "task_mismatch")

    def m_source(d, doc):
        doc["source"]["chain_digest"] = "0" * 64
        _seal_pack(doc, new_id=True)
    run_case("source", m_source, "source_mismatch")

    def m_packdigest(d, doc):
        doc["pack_digest"] = "0" * 64
    run_case("packdigest", m_packdigest, "pack_digest_mismatch")

    def m_manifest(d, doc):
        doc["files"][0]["bytes"] += 1
        _seal_pack(doc, new_id=True)
    run_case("manifest", m_manifest, "file_bytes_mismatch")

    def m_state(d, doc):
        chain = _read(d / CHAIN_REL)
        chain["title"] = "tampered title"
        _put(d / CHAIN_REL, chain)
    run_case("state", m_state, "file_digest_mismatch")

    def m_context(d, doc):
        ctx = _read(d / CTX_PACK_REL)
        ctx["complete"] = True
        _put(d / CTX_PACK_REL, ctx)
    run_case("context", m_context, "file_digest_mismatch")

    def m_files_count(d, doc):
        doc["files"] = doc["files"][:1]
        _seal_pack(doc, new_id=True)
    run_case("files-count", m_files_count, "unexpected_file")

    # duplicate / illegal path entry in manifest, resealed
    d = _copy_pack(tmp_path, "t-duppath")
    doc = _read(d / "handoff.json")
    doc["files"].append(copy.deepcopy(doc["files"][1]))
    _seal_pack(doc, new_id=True)
    (d / "handoff.json").write_bytes(canonical_bytes(doc))
    rep = hp.verify(d)
    assert rep["state"] == "invalid" and "file_duplicate" in {i["code"] for i in rep["issues"]}
    # bad JSON handoff.json -> NF-HND-002 on verify/show/brief/import; zero write
    bad = _copy_pack(tmp_path, "t-badjson")
    (bad / "handoff.json").write_bytes(b"{not valid json")
    _raises("NF-HND-002", lambda: hp.verify(bad))
    _raises("NF-HND-002", lambda: hp.show(bad))
    _raises("NF-HND-002", lambda: hp.brief(bad))
    target = tmp_path / "imp-badjson"
    _raises("NF-HND-002", lambda: hp.import_pack(bad, target, at=AT1))
    assert not target.exists()
    # non-object JSON -> invalid report / import 003 zero write
    arr = _copy_pack(tmp_path, "t-array")
    (arr / "handoff.json").write_bytes(b"[1,2,3]")
    rep = hp.verify(arr)
    assert rep["state"] == "invalid" and any(i["code"] == "schema_invalid" for i in rep["issues"])
    _raises("NF-HND-003", lambda: hp.import_pack(arr, tmp_path / "imp-array", at=AT1))
    assert not (tmp_path / "imp-array").exists()


# --------------------------------------------------------------------------- T12
def test_t12_missing_extra_and_missing_target_zero_write(tmp_path: Path) -> None:
    # missing context attachment
    d = _copy_pack(tmp_path, "missing-context")
    (d / CTX_PACK_REL).unlink()
    rep = hp.verify(d)
    _validate("verify", rep)
    codes = {i["code"] for i in rep["issues"]}
    assert rep["state"] == "invalid" and "file_missing" in codes and "file_count_mismatch" in codes
    assert rep["checks"]["files"] is False
    before = _tree(d)
    target = tmp_path / "imp-missing-context"
    _raises("NF-HND-003", lambda: hp.import_pack(d, target, at=AT1))
    assert not target.exists() and _tree(d) == before
    _raises("NF-HND-003", lambda: hp.show(d))
    # missing state chain
    d2 = _copy_pack(tmp_path, "missing-state")
    (d2 / CHAIN_REL).unlink()
    rep2 = hp.verify(d2)
    _validate("verify", rep2)
    codes2 = {i["code"] for i in rep2["issues"]}
    assert rep2["state"] == "invalid" and "file_missing" in codes2 and rep2["checks"]["state"] is False
    target2 = tmp_path / "imp-missing-state"
    _raises("NF-HND-003", lambda: hp.import_pack(d2, target2, at=AT1))
    assert not target2.exists()
    # unexpected extra file in pack dir
    d3 = _copy_pack(tmp_path, "extra")
    (d3 / "extra.txt").write_bytes(b"stray")
    rep3 = hp.verify(d3)
    _validate("verify", rep3)
    codes3 = {i["code"] for i in rep3["issues"]}
    assert rep3["state"] == "invalid" and "unexpected_file" in codes3 and "file_count_mismatch" in codes3
    target3 = tmp_path / "imp-extra"
    _raises("NF-HND-003", lambda: hp.import_pack(d3, target3, at=AT1))
    assert not target3.exists()
    # symlink in pack rejected
    d4 = _copy_pack(tmp_path, "symlink")
    try:
        (d4 / "link.txt").symlink_to(CTX_SRC)
    except (OSError, NotImplementedError):
        pass
    else:
        rep4 = hp.verify(d4)
        assert rep4["state"] == "invalid" and any(i["code"] in ("unexpected_file", "file_symlink") for i in rep4["issues"])
    # missing pack dir / missing handoff.json / missing target root -> NF-HND-002 zero write
    _raises("NF-HND-002", lambda: hp.verify(tmp_path / "no-such-pack"))
    _raises("NF-HND-002", lambda: hp.show(tmp_path / "no-such-pack"))
    _raises("NF-HND-002", lambda: hp.brief(tmp_path / "no-such-pack"))
    _raises("NF-HND-002", lambda: hp.import_pack(tmp_path / "no-such-pack", tmp_path / "imp-nope", at=AT1))
    assert not (tmp_path / "imp-nope").exists()
    nodoc = tmp_path / "pack-no-handoff"
    nodoc.mkdir()
    (nodoc / "state").mkdir()
    _raises("NF-HND-002", lambda: hp.verify(nodoc))
    _raises("NF-HND-002", lambda: hp.import_pack(nodoc, tmp_path / "imp-nodoc", at=AT1))
    assert not (tmp_path / "imp-nodoc").exists()
    _raises("NF-HND-002", lambda: hp.verify(tmp_path, PID))
    _raises("NF-HND-002", lambda: hp.resume(tmp_path, PID, at=AT2))


# --------------------------------------------------------------------------- T13
def test_t13_cli_envelopes_human_root_positions_subprocess_and_errors(tmp_path: Path) -> None:
    data_root = tmp_path / "cli-root"
    clipack = tmp_path / "cli-pack"
    exp = _ok(_cli(SRC_ROOT, "export", SRC_CHAIN, "--out", str(clipack), "--by", "agent:relay", "--at", AT0,
                   "--attach", "clarification_context=" + str(CTX_SRC)))
    _validate("export", exp)
    assert exp["id"] == PID and exp["pack_digest"] == EX["pack_digest"] and exp["written"] is True
    imp = _ok(_cli(data_root, "import", str(clipack), "--at", AT1))
    _validate("import", imp)
    assert imp["status"] == "awaiting_acceptance" and imp["already"] is False and imp["id"] == PID
    assert imp["record_digest"] == EX["import"]["record_digest"]
    # list JSON + human; root position after subcommand
    lst = _ok(_cli(data_root, "list"))
    _validate("list", lst)
    assert lst["count"] == 1 and lst["handoffs"][0]["id"] == PID
    lh = _cli(data_root, "list", human=True)
    assert lh.returncode == 0 and "handoff list count=1" in lh.stdout and PID in lh.stdout and "status=awaiting_acceptance" in lh.stdout
    # brief JSON + human (root_last)
    br = _ok(_cli(data_root, "brief", PID, root_last=True))
    _validate("brief", br)
    assert br["can_resume"] is False and br["sbar"] == EX["sbar"]
    bh = _cli(data_root, "brief", PID, human=True)
    assert bh.returncode == 0 and "handoff brief" in bh.stdout and "done #1" in bh.stdout and "查来源" in bh.stdout and "next:" in bh.stdout
    # show human
    sh = _ok(_cli(data_root, "show", PID))
    _validate("show", sh)
    assert sh["human"].startswith("handoff brief") and "current: #2" in sh["human"]
    # accept before confirm / machine by / empty reason -> NF-HND-005 exit1 zero write
    snap = _tree(data_root)
    _err(_cli(data_root, "resume", PID, "--at", AT2), "NF-HND-005")
    _err(_cli(data_root, "accept", PID, "--by", "alice", "--reason", "x", "--at", AT2), "NF-HND-005")
    _err(_cli(data_root, "accept", PID, "--confirm", "--by", "gpt-4", "--reason", "x", "--at", AT2), "NF-HND-005")
    _err(_cli(data_root, "accept", PID, "--confirm", "--by", "alice", "--reason", "   ", "--at", AT2), "NF-HND-005")
    assert _tree(data_root) == snap
    # accept ok through CLI
    acc = _ok(_cli(data_root, "accept", PID, "--confirm", "--by", "alice", "--reason", "接续发布准备", "--at", AT2))
    _validate("accept", acc)
    assert acc["status"] == "accepted" and acc["history_count"] == 2 and acc["accepted_by"]["id"] == "alice"
    # resume via CLI: wrong step -> 005 zero write; stale expect -> 004 zero write; then next step ok
    snap2 = _tree(data_root)
    _err(_cli(data_root, "resume", PID, "--step", "1", "--at", AT3), "NF-HND-005")
    _err(_cli(data_root, "resume", PID, "--expect-digest", "0" * 64, "--at", AT3), "NF-HND-004")
    assert _tree(data_root) == snap2
    rr = _ok(_cli(data_root, "resume", PID, "--at", AT3))
    _validate("resume", rr)
    assert rr["step"]["seq"] == 2 and rr["cursor"] == 2 and rr["chain_status"] == "paused" and rr["history_count"] == 3
    # verify valid JSON (root_last) + human; stale expect 004
    v = _ok(_cli(data_root, "verify", PID, root_last=True))
    _validate("verify", v)
    assert v["state"] == "valid" and v["handoff_status"] == "accepted" and all(v["checks"].values())
    vh = _cli(data_root, "verify", PID, human=True)
    assert vh.returncode == 0 and "handoff verify imported" in vh.stdout and "state=valid" in vh.stdout and "issues=0" in vh.stdout
    env = _err(_cli(data_root, "verify", PID, "--expect-digest", "0" * 64), "NF-HND-004")
    assert env["result"]["state"] == "stale" and env["result"]["stale"] is True
    vh2 = _cli(data_root, "verify", PID, "--expect-digest", "0" * 64, human=True)
    assert vh2.returncode == 3 and "NF-HND-004" in vh2.stderr
    # --json after subcommand + real subprocess JSON/human/errors
    direct = _run_argv(["handoff", "brief", PID, "--root", str(data_root), "--json"])
    assert direct.returncode == 0 and json.loads(direct.stdout)["ok"] is True
    pres = run_cli("--json", "handoff", "--root", str(data_root), "verify", PID)
    pv = _ok(pres)
    _validate("verify", pv)
    assert pv["state"] == "valid" and pv["handoff_status"] == "accepted"
    pres2 = run_cli("handoff", "--root", str(data_root), "brief", PID)
    assert pres2.returncode == 0 and "handoff brief" in pres2.stdout and "done #2" in pres2.stdout and "拟稿" in pres2.stdout
    pres3 = run_cli("--json", "handoff", "--root", str(data_root), "resume", PID, "--step", "1", "--at", AT4)
    _err(pres3, "NF-HND-005")
    pres4 = run_cli("--json", "handoff", "--root", str(data_root), "verify", "hfp_" + "0" * 16)
    _err(pres4, "NF-HND-002")
    # CLI verify tampered pack -> NF-HND-003 exit3 and human stderr code; zero repair
    tp = _copy_pack(tmp_path, "cli-tamper")
    tdoc = _read(tp / "handoff.json")
    tdoc["sbar"]["situation"] = "forged"
    _reseal_pack_digest(tdoc)
    (tp / "handoff.json").write_bytes(canonical_bytes(tdoc))
    tbefore = _tree(tp)
    envt = _err(_cli(tmp_path, "verify", str(tp)), "NF-HND-003")
    assert envt["result"]["state"] == "invalid" and "sbar_mismatch" in {i["code"] for i in envt["result"]["issues"]}
    th = _cli(tmp_path, "verify", str(tp), human=True)
    assert th.returncode == 3 and "NF-HND-003" in th.stderr
    assert _tree(tp) == tbefore
    # export CLI bad --attach spec -> NF-HND-001 exit1 zero write
    _err(_cli(SRC_ROOT, "export", SRC_CHAIN, "--out", str(tmp_path / "cli-bad-out"), "--attach", "noequals"), "NF-HND-001")
    assert not (tmp_path / "cli-bad-out").exists()


# --------------------------------------------------------------------------- T14
def test_t14_idempotent_conflict_record_work_tamper_stale_perf_hygiene_regression(tmp_path: Path) -> None:
    # ---- import idempotency / same id different content conflict / export existing target conflict
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "r"
    ir = hp.import_pack(PACK_FX, root, at=AT1)
    tree1 = _tree(root)
    ir2 = hp.import_pack(PACK_FX, root, at=AT6)
    _validate("import", ir2)
    assert ir2["written"] is False and ir2["already"] is True and ir2["record_digest"] == ir["record_digest"]
    assert ir2["record"]["imported_at"] == AT1 and _tree(root) == tree1
    conf = _copy_pack(tmp_path, "conflict-pack")
    cdoc = _read(conf / "handoff.json")
    cdoc["created_at"] = AT7
    cdoc["by"] = "agent:other"
    _reseal_pack_digest(cdoc)
    (conf / "handoff.json").write_bytes(canonical_bytes(cdoc))
    crep = hp.verify(conf)
    assert crep["state"] == "valid" and cdoc["id"] == PID and cdoc["pack_digest"] != EX["pack_digest"]
    _raises("NF-HND-006", lambda: hp.import_pack(conf, root, at=AT6))
    assert _tree(root) == tree1 and _record(root)["status"] == "awaiting_acceptance"
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_bytes(b"keep")
    _raises("NF-HND-006", lambda: hp.export_pack(SRC_ROOT, SRC_CHAIN, occupied, at=AT0))
    assert (occupied / "keep.txt").read_bytes() == b"keep" and not (occupied / "handoff.json").exists()
    # ---- accepted record tampering
    acc = hp.accept(root, PID, confirm=True, by="alice", reason="human confirm", at=AT2)
    rp = _record_path(root)
    rec_good = _read(rp)
    raw_good = rp.read_bytes()
    # (a) flip a field without resealing -> record_digest mismatch invalid
    bad = copy.deepcopy(rec_good)
    bad["reason"] = "forged reason"
    rp.write_bytes(canonical_bytes(bad))
    rep = hp.verify(root, PID)
    _validate("verify", rep)
    assert rep["state"] == "invalid" and "record_digest_mismatch" in {i["code"] for i in rep["issues"]}
    _raises("NF-HND-003", lambda: hp.show(root, PID))
    snap = _tree(root)
    _raises("NF-HND-003", lambda: hp.resume(root, PID, at=AT3))
    assert _tree(root) == snap
    rp.write_bytes(raw_good)
    # (b) tamper accept event confirm=false and reseal entry+record -> semantic acceptance gate catches
    bad = copy.deepcopy(rec_good)
    bad["history"][1]["confirm"] = False
    _rehash_hist(bad, 1)
    _seal_record(bad)
    rp.write_bytes(canonical_bytes(bad))
    rep = hp.verify(root, PID)
    _validate("verify", rep)
    assert rep["state"] == "invalid" and "acceptance_invalid" in {i["code"] for i in rep["issues"]}, rep["issues"]
    _raises("NF-HND-003", lambda: hp.resume(root, PID, at=AT3))
    _raises("NF-HND-003", lambda: hp.show(root, PID))
    rp.write_bytes(raw_good)
    # (c) machine-like accepted_by + accept event by, fully resealed -> human gate catches
    bad = copy.deepcopy(rec_good)
    mach = {"id": "gpt-4", "kind": "human", "name": "gpt-4"}
    bad["accepted_by"] = mach
    bad["history"][1]["by"] = mach
    _rehash_hist(bad, 1)
    _seal_record(bad)
    rp.write_bytes(canonical_bytes(bad))
    rep = hp.verify(root, PID)
    assert rep["state"] == "invalid" and "acceptance_invalid" in {i["code"] for i in rep["issues"]}, rep["issues"]
    rp.write_bytes(raw_good)
    assert hp.verify(root, PID)["state"] == "valid"
    # ---- work state drift -> stale 004 zero write; restore -> valid
    wctx = root / "handoffs" / PID / "work" / CTX_PACK_REL
    raw_ctx = wctx.read_bytes()
    wctx.write_bytes(raw_ctx + b" ")
    rep = hp.verify(root, PID)
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["valid"] is False and rep["stale"] is True
    assert {i["code"] for i in rep["issues"]} == {"state_digest_mismatch"}, rep["issues"]
    assert rep["checks"]["state_digests"] is False
    snap = _tree(root)
    _raises("NF-HND-004", lambda: hp.resume(root, PID, at=AT3))
    _raises("NF-HND-004", lambda: hp.accept(root, PID, confirm=True, by="alice", reason="human confirm", at=AT3))
    _raises("NF-HND-004", lambda: hp.show(root, PID))
    _raises("NF-HND-004", lambda: hp.brief(root, PID))
    e = hp.verify(root, PID, expect_digest="0" * 64)
    _validate("verify", e)
    assert e["state"] == "stale" and e["stale"] is True and e["valid"] is False
    assert {"state_digest_mismatch", "expected_digest_mismatch"} <= {i["code"] for i in e["issues"]}
    assert _tree(root) == snap
    wctx.write_bytes(raw_ctx)
    assert hp.verify(root, PID)["state"] == "valid"
    # work chain tampered without reseal -> invalid state_invalid/state_digest_mismatch, resume 003 zero write
    wchain_p = root / "handoffs" / PID / "work" / CHAIN_REL
    raw_chain = wchain_p.read_bytes()
    badc = loads_strict(raw_chain)
    badc["title"] = "forged title"
    wchain_p.write_bytes(canonical_bytes(badc))
    rep = hp.verify(root, PID)
    codes = {i["code"] for i in rep["issues"]}
    assert rep["state"] == "invalid" and "state_invalid" in codes and "state_digest_mismatch" in codes
    snap = _tree(root)
    _raises("NF-HND-003", lambda: hp.resume(root, PID, at=AT3))
    assert _tree(root) == snap
    wchain_p.write_bytes(raw_chain)
    assert hp.verify(root, PID)["state"] == "valid"
    # expected digest for valid imported record: accept a fresh root with matching record_digest works
    root_g = _copy_root(tmp_path, "expect-ok")
    ag = hp.accept(root_g, PID, confirm=True, by="alice", reason="ok", at=AT2, expect_digest=EX["import"]["record_digest"])
    assert ag["written"] is True and hp.verify(root_g, PID, expect_digest=ag["record_digest"])["state"] == "valid"
    # ---- performance: several full round trips export->import->accept->resume*3->verify
    t0 = time.perf_counter()
    perf = tmp_path / "perf"
    for i in range(6):
        pout = perf / ("pack-%d" % i)
        proot = perf / ("root-%d" % i)
        r = hp.export_pack(SRC_ROOT, SRC_CHAIN, pout, by="agent:relay", at="2026-12-19T12:00:%02dZ" % i, attachments=[("clarification_context", CTX_SRC)])
        ir = hp.import_pack(pout, proot, at="2026-12-19T12:01:%02dZ" % i)
        hp.accept(proot, ir["id"], confirm=True, by="alice", reason="perf round", at="2026-12-19T12:02:%02dZ" % i)
        for j in range(3):
            hp.resume(proot, ir["id"], at="2026-12-19T12:03:%02dZ" % (i * 3 + j))
        v = hp.verify(proot, ir["id"])
        _validate("verify", v)
        assert v["state"] == "valid" and v["handoff_status"] == "accepted" and all(v["checks"].values())
        assert _work_chain(proot, ir["id"])["status"] == "completed"
        assert len(v["checks"]) >= 8 and len(v["issues"]) == 0
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_61_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # ---- LF/no BOM hygiene of every new/modified text file + fixture digests from final disk bytes
    files = [MODULE, CMD_MODULE, TEST_FILE, FX / "examples.json", CLI_DOC, PLAN_DOC, SCHEMA_DIR / "error_codes.json", CLI_DIR / "nf_app" / "cli.py"]
    files += sorted(SCHEMA_ROOT.glob("*.json"))
    files += [FX / "examples.json"] + sorted([PACK_FX / rel for rel in _dir_files(PACK_FX)])
    files += [ROOT_FX / rel for rel in _dir_files(ROOT_FX)]
    for p in files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r\n" not in raw, p
        raw.decode("utf-8")
    ex_disk = json.loads((FX / "examples.json").read_bytes().decode("utf-8"))
    for rel, meta in ex_disk["files"].items():
        raw = (PACK_FX / rel).read_bytes()
        assert sha256_hex(raw) == meta["sha256"] and len(raw) == meta["bytes"], rel
    # ---- no temporary artifacts leaked into repo
    assert not (REPO / "handoffs").exists()
    assert not (REPO / "undefined").exists()
    for pat in ("nf_h61*", "nf_v761*", "nf_handoff*", "hfp_*"):
        assert list(REPO.glob(pat)) == [], (pat, list(REPO.glob(pat)))
    # ---- regression smoke on V7-60 / V7-55 / V7-54 valid fixtures (existing semantics untouched)
    cl_ex = json.loads((REPO / "app" / "fixtures" / "cost_limit" / "examples.json").read_text(encoding="utf-8"))
    cl_rep = cl.verify(REPO / "app" / "fixtures" / "cost_limit" / "root", cl_ex["ledger_id"])
    assert cl_rep["state"] == "valid" and cl_rep["issues"] == []
    ac_rep = ac.verify(SRC_ROOT, SRC_CHAIN)
    assert ac_rep["state"] == "valid" and ac_rep["issues"] == []
    cb_ex = json.loads((REPO / "app" / "fixtures" / "clarification_box" / "examples.json").read_text(encoding="utf-8"))
    cb_rep = cb.verify(REPO / "app" / "fixtures" / "clarification_box" / "root", cb_ex["box_id"])
    assert cb_rep["state"] == "valid"
    # exactly 14 tests
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    perf_gate.enforce(perf_results)
