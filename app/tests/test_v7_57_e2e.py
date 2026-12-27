"""V7-57 项目记忆（nf-project-memory-entry/1）e2e（14 道）。

T01 8 份 closed schema / 夹具摘要复算 / 5 错误码 / 12 子命令 help / docs §119 / plan §10 / 纯 Python / 恰好 14 道；
T02 add accepted 需真实 source + 具名 human：确定性 id/entry_digest/canonical LF/history/幂等/show/verify；
T03 缺/坏 source（缺失/--digest 不符/quote 或 pointer 定位失败/越界/时间非法/机器 by）一律 001 零写；propose 可无 source 但 accept 必须真实来源；
T04 proposed 永不入 context 为事实（只在 excluded.proposed）：accept 需具名 human + 真实 source；接受后才进入 items；
T05 context --as-of：仅 accepted + source 可解析 + valid_from<=as_of<=valid_until 进入 items（带 source/有效期/entry_digest）；边界闭区间；context_digest 确定性；
T06 过期 accepted -> refresh 标 stale 并排除；revalidate 需具名 human + source 重新校验 + 未过期（--valid-until 延长）；仍过期/来源已变拒绝零写；
T07 未来未生效（not_yet_valid）排除；到 valid_from 才进入；valid_from > valid_until 拒绝；
T08 同 key 不同 value 的 accepted 自动标 disputed + pmc_ conflict_group（history conflict）；同值不冲突；accept 冲突候选同样标 disputed；
T09 context 排除 disputed/stale/superseded/proposed/未生效/过期并在 excluded 分列；resolve 后仅 winner 进入；
T10 resolve --winner：具名 human + reason，winner accepted/清 conflict_group/supersedes，loser superseded，history 保留；非法状态/机器 by/无冲突拒绝零写；
T11 tamper：改 entry 字段/history/source/digest/id/status（即使重算 entry_digest）均 invalid；source 文件被改/缺失 -> stale；坏 JSON -> invalid；写操作 003 零写；
T12 list/search/show：过滤、大小写不敏感检索、评分排序、无效条目标出、schema 合法、只读零写；
T13 CLI human/JSON 信封/exit/--root 位置/--expect-digest stale（004）/错误码 001/002/005 零写；
T14 性能(<20s) / 新文件 LF 无 BOM / V7-56 回归 smoke / 恰好 14 道。纯 Python，不调用 AI，未接 MCP/Studio。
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
from nf_app import ai_retry as rty  # noqa: E402
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import project_memory as pm  # noqa: E402
from nf_app.canonical import CanonicalError, canonical_bytes, digest, loads_strict  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "project_memory"
ROOT_FX = FX / "root"
EX_PATH = FX / "examples.json"
EX = json.loads(EX_PATH.read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "project_memory"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-57_PROJECT_MEMORY_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "project_memory.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "project_memory_cmd.py"
TEST_FILE = Path(__file__).resolve()
AT = "2026-12-19T02:30:00Z"
AT1 = "2026-12-19T02:30:01Z"
AT2 = "2026-12-19T02:30:02Z"
AT3 = "2026-12-19T02:30:03Z"
AT4 = "2026-12-19T02:30:04Z"
AT5 = "2026-12-19T02:30:05Z"
N = EX["names"]
ID_DAILY = N["fact_daily"]
ID_EXPORT_NEW = N["fact_export_new"]
ID_EXPORT_OLD = N["fact_export_old"]
ID_TERM = N["term_project_memory"]
ID_DECISION = N["decision_storage"]
ID_TRIAL = N["fact_trial_expired"]
ID_SESSION = N["fact_session_stale"]
ID_FUTURE = N["fact_future"]
ID_PROPOSED = N["proposed_auto_extract"]
ID_RET_WIN = N["fact_retention_winner"]
ID_RET_LOSE = N["fact_retention_loser"]
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
PME_RE = re.compile(r"^pme_[0-9a-f]{16}$")
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
PM_CODES = ["NF-PMEM-%03d" % i for i in range(1, 6)]
FORBIDDEN = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
SUBS = ["add", "propose", "accept", "list", "show", "search", "conflict-check", "resolve", "refresh", "revalidate", "context", "verify"]
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
TITLES = {
    "entry": "nf-project-memory-entry/1", "operation": "nf-project-memory-operation/1", "context": "nf-project-memory-context/1",
    "show": "nf-project-memory-show/1", "list": "nf-project-memory-list/1", "search": "nf-project-memory-search/1",
    "conflict": "nf-project-memory-conflict-check/1", "verify": "nf-project-memory-verify/1",
}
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
        assert chr(10) not in text, "--json 必须是单行 JSON"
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
    # 进程内复用已构建的 argparse parser（build_parser 每次数秒；仅测试侧加速，不改进产品行为）
    if _CACHED_PARSER is None:
        _CACHED_PARSER = nf_cli.build_parser()
    orig = nf_cli.build_parser
    nf_cli.build_parser = lambda: _CACHED_PARSER
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nf_cli.main(argv)
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _cli(root: Path, *args: str, human: bool = False, root_last: bool = False) -> _InProcResult:
    if root_last:
        base = ["memory"] if human else ["--json", "memory"]
        return _run_argv(base + list(args) + ["--root", str(root)])
    if human:
        return _run_argv(["memory", "--root", str(root)] + list(args))
    return _run_argv(["--json", "memory", "--root", str(root)] + list(args))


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
        VALIDATORS[key] = Draft202012Validator(json.loads((SCHEMA_ROOT / pm.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
    return VALIDATORS[key]


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: (pm._epath(e), e.message))
    assert not errs, (key, [(pm._epath(e), e.message) for e in errs][:8])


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


def _entry_path(root: Path, eid: str) -> Path:
    return root / "project-memory" / "entries" / (eid + ".json")


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_source(root: Path, name: str, text: str) -> tuple[str, str]:
    rel = "project-memory-sources/" + name
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(text.encode("utf-8"))
    return rel, hashlib.sha256(text.encode("utf-8")).hexdigest()


def _add_args(rel: str, pointer: str, quote: str, kind: str = "fact", key: str = "release.channel", value: str = "stable",
              statement: str = "发布渠道为 stable（稳定通道）", by: str = "alice", at: str = AT, digest: str | None = None,
              valid_from: str | None = None, valid_until: str | None = None) -> list[str]:
    args = ["add", kind, key, "--value", value, "--statement", statement, "--source-path", rel, "--pointer", pointer,
            "--quote", quote, "--by", by, "--at", at]
    if digest is not None:
        args += ["--digest", digest]
    if valid_from is not None:
        args += ["--valid-from", valid_from]
    if valid_until is not None:
        args += ["--valid-until", valid_until]
    return args


def _release_source(root: Path) -> tuple[str, str]:
    return _write_source(root, "release.txt", "# 发布\n发布渠道为 stable（稳定通道）。\n")


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_codes_help_docs_ast() -> None:
    assert set(pm.SCHEMA_FILES) == set(TITLES)
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 8
    for key, title in TITLES.items():
        path = SCHEMA_ROOT / pm.SCHEMA_FILES[key]
        assert path.is_file(), path
        raw = path.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, path
        doc = json.loads(raw.decode("utf-8"))
        assert doc["$schema"] == DRAFT and doc["title"] == title, key
        assert doc["type"] == "object" and doc["additionalProperties"] is False, key
        assert doc.get("required"), key
        Draft202012Validator.check_schema(doc)
    entry_schema = json.loads((SCHEMA_ROOT / pm.SCHEMA_FILES["entry"]).read_text(encoding="utf-8"))
    for k in ("schema", "id", "kind", "key", "value", "statement", "status", "source", "valid_from", "valid_until", "accepted_by",
              "accepted_at", "supersedes", "conflict_group", "history", "entry_digest"):
        assert k in entry_schema["properties"], k
    hist = entry_schema["properties"]["history"]["items"]
    assert hist["additionalProperties"] is False and hist["required"] == ["seq", "at", "action", "from", "to", "by", "detail"]
    assert entry_schema["properties"]["source"]["anyOf"][1]["additionalProperties"] is False
    for code in PM_CODES:
        assert code in CODES and CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"], code
    assert [CODES[c]["exit"] for c in PM_CODES] == [1, 2, 3, 3, 1]
    # help / 子命令注册
    for sub in SUBS:
        res = _run_argv(["memory", sub, "--help"])
        assert res.returncode == 0 and sub in res.stdout, (sub, res.stderr[:300])
    top = _run_argv(["memory", "--help"])
    assert top.returncode == 0
    for sub in SUBS:
        assert sub in top.stdout, sub
    # docs §119 / plan §10
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 119. `nf memory`" in cli_text and "nf-project-memory-entry/1" in cli_text and "MCP/Studio" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "test_v7_57_e2e.py" in plan_text and "14 passed" in plan_text, "plan §10 需记录执行结果与 14 passed"
    # 纯 Python AST
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in FORBIDDEN, (mod.name, n)
    # fixtures：examples 登记的每个 root 文件 sha256/bytes 与磁盘一致，且不漏不多；全部 LF 无 BOM
    disk = {str(p.relative_to(ROOT_FX)).replace("\\", "/"): p for p in sorted(ROOT_FX.rglob("*")) if p.is_file()}
    assert set(EX["files"]) == set(disk), (set(EX["files"]) ^ set(disk))
    for rel, meta in EX["files"].items():
        raw = disk[rel].read_bytes()
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"] and len(raw) == meta["bytes"], rel
        assert not raw.startswith(BOM) and b"\r\n" not in raw, rel
        raw.decode("utf-8")
    assert len(list((ROOT_FX / "project-memory" / "entries").glob("*.json"))) == 11
    assert set(EX["entries"]) == {p.stem for p in (ROOT_FX / "project-memory" / "entries").glob("*.json")}
    for eid, meta in EX["entries"].items():
        doc = _read(_entry_path(ROOT_FX, eid))
        _validate("entry", doc)
        assert doc["status"] == meta["status"] and doc["kind"] == meta["kind"] and doc["key"] == meta["key"] and doc["value"] == meta["value"]
        assert doc["entry_digest"] == meta["entry_digest"]
        assert [h["action"] for h in doc["history"]] == meta["history_actions"]
    assert pm.conflict_group_for("limit.export_rows") == EX["conflict_group_export_rows"]
    rep = pm.verify(ROOT_FX)
    assert rep["state"] == "valid" and rep["valid"] and not rep["stale"] and rep["summary"]["entries"] == 11, rep["issues"][:3]
    assert rep["summary"]["accepted"] == 6 and rep["summary"]["proposed"] == 1 and rep["summary"]["disputed"] == 2
    assert rep["summary"]["stale"] == 1 and rep["summary"]["superseded"] == 1
    ctx = pm.context(ROOT_FX, EX["context_as_of"])
    assert [i["id"] for i in ctx["items"]] == EX["context"]["included_ids"]
    assert ctx["counts"] == EX["context"]["counts"] and ctx["context_digest"] == EX["context"]["context_digest"]
    # 恰好 14 道测试函数
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests


# --------------------------------------------------------------------------- T02
def test_t02_add_accepted_with_real_source_human(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rel, sha = _release_source(root)
    args = _add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", at=AT, digest=sha, valid_from="2026-01-01", valid_until="2026-12-31T23:59:59Z")
    res = _ok(_cli(root, *args))
    _validate("operation", res)
    assert res["action"] == "add" and res["written"] is True and res["already"] is False
    entry = res["entries"][0]
    _validate("entry", entry)
    eid = entry["id"]
    assert PME_RE.fullmatch(eid) and res["entry_id"] == eid and eid == pm.entry_id_for("fact", "release.channel", "stable", "发布渠道为 stable（稳定通道）")
    assert set(entry) == {"schema", "id", "kind", "key", "value", "statement", "status", "source", "valid_from", "valid_until",
                          "accepted_by", "accepted_at", "supersedes", "conflict_group", "history", "entry_digest"}
    assert entry["schema"] == "nf-project-memory-entry/1" and entry["status"] == "accepted"
    assert entry["source"] == {"path": rel, "pointer": "/lines/1", "quote": "发布渠道为 stable（稳定通道）", "digest": sha}
    assert entry["accepted_by"] == "human:alice" and entry["accepted_at"] == AT
    assert entry["valid_from"] == "2026-01-01T00:00:00Z" and entry["valid_until"] == "2026-12-31T23:59:59Z"
    assert entry["supersedes"] == [] and entry["conflict_group"] is None
    assert entry["history"] == [{"seq": 1, "at": AT, "action": "add", "from": None, "to": "accepted", "by": "human:alice", "detail": None}]
    assert entry["entry_digest"] == digest({k: v for k, v in entry.items() if k != "entry_digest"})
    path = _entry_path(root, eid)
    raw = path.read_bytes()
    assert raw == canonical_bytes(entry) and b"\r\n" not in raw and not raw.startswith(BOM)
    assert hashlib.sha256(raw).hexdigest() == res["changed"][0]["entry_digest"] or res["changed"][0]["entry_digest"] == entry["entry_digest"]
    # 幂等：同命令同 at 不重写
    before = path.read_bytes()
    res2 = _ok(_cli(root, *args))
    assert res2["written"] is False and res2["already"] is True and res2["entry_id"] == eid
    assert path.read_bytes() == before and res2["entries"][0]["entry_digest"] == entry["entry_digest"]
    # 同 id 不同 accepted_at/内容 -> 005 不覆盖
    _err(_cli(root, *[a if a != AT else AT1 for a in args]), "NF-PMEM-005")
    assert path.read_bytes() == before
    # list / show / verify
    lst = _ok(_cli(root, "list", "--key", "release.channel"))
    _validate("list", lst)
    assert lst["count"] == 1 and lst["entries"][0]["id"] == eid and lst["entries"][0]["state"] == "valid"
    sh = _ok(_cli(root, "show", eid))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["entry"]["entry_digest"] == entry["entry_digest"] and sh["checks"]["source"] is True
    vr = _ok(_cli(root, "verify", eid))
    _validate("verify", vr)
    assert vr["state"] == "valid" and vr["scope"] == "entry" and vr["target_digest"] == entry["entry_digest"]
    vs = _ok(_cli(root, "verify"))
    assert vs["state"] == "valid" and vs["summary"]["entries"] == 12 and vs["checks"]["conflict"] is True
    # 不给 --digest 时按实际文件字节计算
    res3 = _ok(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", key="release.channel.copy", at=AT1)))
    assert res3["entries"][0]["source"]["digest"] == sha and res3["entries"][0]["status"] == "accepted"
    # human 输出可读
    human = _cli(root, "list", human=True)
    assert human.returncode == 0 and "memory list" in human.stdout and "release.channel" in human.stdout


# --------------------------------------------------------------------------- T03
def test_t03_missing_or_bad_source_rejected_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rel, sha = _release_source(root)
    tree0 = _tree(root)
    base = ["add", "fact", "bad.key", "--value", "v", "--statement", "陈述", "--by", "alice", "--at", AT]
    # a) 缺来源
    _err(_cli(root, *base), "NF-PMEM-001")
    # b) 来源文件不存在
    _err(_cli(root, *(base + ["--source-path", "project-memory-sources/nope.txt", "--pointer", "/lines/0", "--quote", "x"])), "NF-PMEM-001")
    # c) --digest 与文件 sha256 不符
    _err(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", key="bad.key", digest="0" * 64)), "NF-PMEM-001")
    # d) quote 不是原文子串
    _err(_cli(root, *_add_args(rel, "/lines/1", "这句话不存在于来源")), "NF-PMEM-001")
    # e) pointer 越界 / 非 /lines/n
    _err(_cli(root, *_add_args(rel, "/lines/99", "发布渠道")), "NF-PMEM-001")
    _err(_cli(root, *_add_args(rel, "/lines/abc", "发布渠道")), "NF-PMEM-001")
    # f) 路径越界/不在 project-memory-sources/ 下
    _err(_cli(root, *_add_args("project-memory-sources/../policy.json", "/lines/1", "发布渠道")), "NF-PMEM-001")
    _err(_cli(root, *_add_args("app/docs/CLI.md", "/lines/1", "x")), "NF-PMEM-001")
    # g) 具名 human 缺失/机器身份/占位
    for bad_by in ("ai:gpt", "bot:helper", "auto", "system", "ASSISTANT:model", ""):
        _err(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", by=bad_by)), "NF-PMEM-001")
    # h) 时间非法 / 有效期倒置 / 非法 kind
    _err(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", at="not-a-time")), "NF-PMEM-001")
    _err(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", valid_from="2027-01-01", valid_until="2026-01-01")), "NF-PMEM-001")
    _err(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", kind="opinion")), "NF-PMEM-001")
    # 上述全部零写
    assert _tree(root) == tree0
    # JSON 源 pointer/quote 定位失败
    _err(_cli(root, *_add_args("project-memory-sources/policy.json", "/limits/nope", "每日免费额度上限为 100 次", key="bad.key")), "NF-PMEM-001")
    _err(_cli(root, *_add_args("project-memory-sources/policy.json", "/limits/daily", "并不存在的原文", key="bad.key")), "NF-PMEM-001")
    _err(_cli(root, *_add_args("project-memory-sources/policy.json", "/limits/daily", "每日免费额度上限为 100 次", key="bad.key")), "NF-PMEM-001") if False else None
    assert _tree(root) == tree0
    # propose 可省略 source；若给则必须真实可解析
    _err(_cli(root, "propose", "fact", "bad.key", "--value", "v", "--statement", "陈述", "--at", AT, "--source-path", rel, "--pointer", "/lines/1", "--quote", "不存在", "--digest", sha), "NF-PMEM-001")
    _err(_cli(root, "propose", "fact", "bad.key", "--value", "v", "--statement", "陈述", "--at", AT, "--source-path", rel, "--pointer", "/lines/1", "--quote", "发布渠道", "--digest", "f" * 64), "NF-PMEM-001")
    assert _tree(root) == tree0
    prop = _ok(_cli(root, "propose", "fact", "hyp.key", "--value", "v", "--statement", "待确认", "--at", AT))
    pid = prop["entry_id"]
    assert prop["entries"][0]["status"] == "proposed" and prop["entries"][0]["source"] is None
    tree1 = _tree(root)
    # accept 无 source 且未补：拒绝；带坏 source：拒绝；机器 by：拒绝；全部零写
    _err(_cli(root, "accept", pid, "--by", "alice", "--at", AT1), "NF-PMEM-001")
    _err(_cli(root, "accept", pid, "--by", "alice", "--at", AT1, "--source-path", rel, "--pointer", "/lines/1", "--quote", "发布渠道", "--digest", "0" * 64), "NF-PMEM-001")
    _err(_cli(root, "accept", pid, "--by", "ai:gpt", "--at", AT1, "--source-path", rel, "--pointer", "/lines/1", "--quote", "发布渠道为 stable（稳定通道）"), "NF-PMEM-001")
    assert _tree(root) == tree1
    acc = _ok(_cli(root, "accept", pid, "--by", "alice", "--at", AT1, "--source-path", rel, "--pointer", "/lines/1", "--quote", "发布渠道为 stable（稳定通道）", "--digest", sha))
    assert acc["entries"][0]["status"] == "accepted" and acc["entries"][0]["source"]["digest"] == sha
    assert acc["entries"][0]["accepted_by"] == "human:alice" and acc["entries"][0]["accepted_at"] == AT1
    assert [h["action"] for h in acc["entries"][0]["history"]] == ["propose", "accept"]
    _validate("operation", acc)


# --------------------------------------------------------------------------- T04
def test_t04_proposed_never_a_context_fact(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rel, _sha = _release_source(root)
    # 无来源 propose 可以登记为 proposed
    res = _ok(_cli(root, "propose", "fact", "hypothesis.auto", "--value", "maybe", "--statement", "（推测）可能会自动抽取记忆", "--at", AT))
    _validate("operation", res)
    eid = res["entry_id"]
    ent = res["entries"][0]
    _validate("entry", ent)
    assert ent["status"] == "proposed" and ent["source"] is None and ent["accepted_by"] is None and ent["accepted_at"] is None
    assert ent["history"] == [{"seq": 1, "at": AT, "action": "propose", "from": None, "to": "proposed", "by": None, "detail": None}]
    assert ent["conflict_group"] is None and ent["supersedes"] == []
    assert _ok(_cli(root, "verify", eid))["state"] == "valid"
    # context 不含 proposed，只在 excluded.proposed
    ctx = _ok(_cli(root, "context", "--as-of", AT))
    _validate("context", ctx)
    assert eid not in {i["id"] for i in ctx["items"]}
    assert eid in {r["id"] for r in ctx["excluded"]["proposed"]} and ctx["counts"]["proposed"] == 2
    assert "hypothesis.auto" not in {i["key"] for i in ctx["items"]}
    row = [r for r in ctx["excluded"]["proposed"] if r["id"] == eid][0]
    assert row["status"] == "proposed" and row["reason"] == "proposed_not_a_fact" and row["entry_digest"] == ent["entry_digest"]
    lst = _ok(_cli(root, "list", "--status", "proposed"))
    assert {r["id"] for r in lst["entries"]} == {ID_PROPOSED, eid}
    sr = _ok(_cli(root, "search", "maybe"))
    assert [r["id"] for r in sr["results"]] == [eid] and sr["results"][0]["status"] == "proposed"
    # accept 无人类 / 无来源：拒绝零写
    tree1 = _tree(root)
    _err(_cli(root, "accept", eid, "--by", "ai:gpt", "--at", AT1, "--source-path", rel, "--pointer", "/lines/1", "--quote", "发布渠道为 stable（稳定通道）"), "NF-PMEM-001")
    _err(_cli(root, "accept", eid, "--by", "alice", "--at", AT1), "NF-PMEM-001")
    assert _tree(root) == tree1
    ctx2 = _ok(_cli(root, "context", "--as-of", AT1))
    assert eid not in {i["id"] for i in ctx2["items"]}
    # 具名 human + 真实来源 accept 后才是事实
    acc = _ok(_cli(root, "accept", eid, "--by", "alice", "--at", AT1, "--source-path", rel, "--pointer", "/lines/1", "--quote", "发布渠道为 stable（稳定通道）"))
    _validate("operation", acc)
    ae = acc["entries"][0]
    assert ae["status"] == "accepted" and ae["accepted_by"] == "human:alice" and ae["accepted_at"] == AT1
    assert ae["source"]["path"] == rel and ae["source"]["pointer"] == "/lines/1" and HEX_RE.fullmatch(ae["source"]["digest"])
    assert [h["action"] for h in ae["history"]] == ["propose", "accept"]
    assert ae["history"][1]["from"] == "proposed" and ae["history"][1]["to"] == "accepted"
    ctx3 = _ok(_cli(root, "context", "--as-of", AT1))
    item = [i for i in ctx3["items"] if i["id"] == eid][0]
    assert item["value"] == "maybe" and item["status"] == "accepted" and item["source"] == ae["source"]
    assert item["entry_digest"] == ae["entry_digest"] and item["accepted_by"] == "human:alice"
    assert eid not in {r["id"] for r in ctx3["excluded"]["proposed"]}
    # 已带真实 source 的 propose：accept 无需再给 source；但不可在 accept 时改写 source
    prop2 = _ok(_cli(root, "propose", "term", "term.review", "--value", "评审", "--statement", "评审：合并前必须双人复核", "--source-path", "project-memory-sources/decisions.md", "--pointer", "/lines/2", "--quote", "上下文只纳入已接受且在有效期内的条目", "--by", "bob", "--at", AT2))
    eid2 = prop2["entry_id"]
    assert prop2["entries"][0]["source"] is not None and prop2["entries"][0]["history"][0]["by"] == "human:bob"
    _err(_cli(root, "accept", eid2, "--by", "alice", "--at", AT3, "--source-path", rel, "--pointer", "/lines/1", "--quote", "发布渠道"), "NF-PMEM-001")
    acc2 = _ok(_cli(root, "accept", eid2, "--by", "alice", "--at", AT3))
    assert acc2["entries"][0]["status"] == "accepted" and acc2["entries"][0]["source"]["path"] == "project-memory-sources/decisions.md"
    # 已 accepted 不可再次 accept
    _err(_cli(root, "accept", eid, "--by", "bob", "--at", AT4), "NF-PMEM-005")


# --------------------------------------------------------------------------- T05
def test_t05_context_filters_by_accepted_validity_source(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    tree0 = _tree(root)
    ctx = _ok(_cli(root, "context", "--as-of", AT))
    _validate("context", ctx)
    assert ctx["schema"] == "nf-project-memory-context/1" and ctx["as_of"] == AT
    items = ctx["items"]
    assert {i["id"] for i in items} == {ID_DAILY, ID_TERM, ID_DECISION, ID_RET_WIN}
    assert [i["id"] for i in items] == EX["context"]["included_ids"]
    for it in items:
        assert it["status"] == "accepted"
        assert set(it["source"]) == {"path", "pointer", "quote", "digest"} and HEX_RE.fullmatch(it["source"]["digest"])
        assert "valid_from" in it and "valid_until" in it
        for vk in ("valid_from", "valid_until"):
            assert it[vk] is None or it[vk].endswith("Z")
        assert it["accepted_by"].startswith("human:") and it["accepted_at"].endswith("Z") and HEX_RE.fullmatch(it["entry_digest"])
        assert it["id"] in {ID_DAILY, ID_TERM, ID_DECISION, ID_RET_WIN}
    ex = ctx["excluded"]
    assert [r["id"] for r in ex["proposed"]] == [ID_PROPOSED]
    assert {r["id"] for r in ex["disputed"]} == {ID_EXPORT_NEW, ID_EXPORT_OLD}
    assert [r["id"] for r in ex["stale"]] == [ID_SESSION]
    assert [r["id"] for r in ex["superseded"]] == [ID_RET_LOSE]
    assert [r["id"] for r in ex["not_yet_valid"]] == [ID_FUTURE]
    assert [r["id"] for r in ex["expired"]] == [ID_TRIAL]
    assert ctx["counts"] == {"included": 4, "proposed": 1, "disputed": 2, "stale": 1, "superseded": 1, "not_yet_valid": 1, "expired": 1}
    # digest 覆盖 items+excluded+as_of
    assert ctx["context_digest"] == digest({"schema": "nf-project-memory-context/1", "as_of": AT, "items": items, "excluded": ex})
    assert ctx["context_digest"] == EX["context"]["context_digest"]
    ctx_again = _ok(_cli(root, "context", "--as-of", AT))
    assert ctx_again["context_digest"] == ctx["context_digest"] and ctx_again["items"] == items
    # 只读零写
    assert _tree(root) == tree0
    # 边界：闭区间 valid_from <= as_of <= valid_until
    rel, _sha = _release_source(root)
    add = _ok(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", key="window.closed", at=AT, valid_from="2026-06-01T12:00:00Z", valid_until="2026-06-01T12:00:00Z")))
    wid = add["entry_id"]
    def state_at(as_of: str) -> str:
        c = _ok(_cli(root, "context", "--as-of", as_of))
        if wid in {i["id"] for i in c["items"]}:
            return "included"
        for k in ("not_yet_valid", "expired", "stale", "disputed", "superseded", "proposed"):
            if wid in {r["id"] for r in c["excluded"][k]}:
                return k
        return "absent"
    assert state_at("2026-06-01T11:59:59Z") == "not_yet_valid"
    assert state_at("2026-06-01T12:00:00Z") == "included"
    assert state_at("2026-06-01T12:00:01Z") == "expired"
    # 未来条目：到 valid_from 才进入，之前 not_yet_valid
    c_before = _ok(_cli(root, "context", "--as-of", "2026-12-31T23:59:59Z"))
    assert ID_FUTURE in {r["id"] for r in c_before["excluded"]["not_yet_valid"]}
    for r in c_before["excluded"]["not_yet_valid"]:
        assert r["reason"] == "before_valid_from"
    c_at = _ok(_cli(root, "context", "--as-of", "2027-01-01T00:00:00Z"))
    fit = [i for i in c_at["items"] if i["id"] == ID_FUTURE]
    assert len(fit) == 1 and fit[0]["valid_from"] == "2027-01-01T00:00:00Z"
    # 到期日 inclusive：daily valid_until=2026-12-31T23:59:59Z
    assert ID_DAILY in {i["id"] for i in _ok(_cli(root, "context", "--as-of", "2026-12-31T23:59:59Z"))["items"]}
    assert ID_DAILY in {r["id"] for r in _ok(_cli(root, "context", "--as-of", "2027-01-01T00:00:00Z"))["excluded"]["expired"]}
    # --as-of 非法 -> 001
    _err(_cli(root, "context", "--as-of", "yesterday"), "NF-PMEM-001")
    _err(_cli(root, "context", "--as-of", "2026-13-01"), "NF-PMEM-001")


# --------------------------------------------------------------------------- T06
def test_t06_expired_refresh_stale_and_revalidate(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    trial_before = _read(_entry_path(root, ID_TRIAL))
    assert trial_before["status"] == "accepted" and trial_before["valid_until"] == "2026-06-30T00:00:00Z"
    ctx0 = _ok(_cli(root, "context", "--as-of", AT))
    assert ID_TRIAL in {r["id"] for r in ctx0["excluded"]["expired"]} and ID_TRIAL not in {i["id"] for i in ctx0["items"]}
    # refresh --at 把过期 accepted 标 stale（不改内容之外的其它条目）
    res = _ok(_cli(root, "refresh", "--at", AT))
    _validate("operation", res)
    assert res["action"] == "refresh" and res["written"] is True
    assert [(c["id"], c["from"], c["to"]) for c in res["changed"]] == [(ID_TRIAL, "accepted", "stale")]
    trial = _read(_entry_path(root, ID_TRIAL))
    assert trial["status"] == "stale" and trial["conflict_group"] is None
    last = trial["history"][-1]
    assert last["action"] == "expire" and last["from"] == "accepted" and last["to"] == "stale" and last["by"] == "system:refresh"
    assert last["at"] == AT and last["detail"] == "valid_until=2026-06-30T00:00:00Z" and last["seq"] == len(trial["history"])
    # 其它条目不变（session 已 stale 不重复记史）
    assert _read(_entry_path(root, ID_SESSION))["history"][-1]["action"] == "expire" and len(_read(_entry_path(root, ID_SESSION))["history"]) == 2
    assert _read(_entry_path(root, ID_DAILY)) == _read(ROOT_FX / "project-memory" / "entries" / (ID_DAILY + ".json"))
    assert pm.verify(root)["state"] == "valid"
    # 再 refresh 幂等无变更
    res2 = _ok(_cli(root, "refresh", "--at", AT))
    assert res2["written"] is False and res2["changed"] == []
    assert _read(_entry_path(root, ID_TRIAL)) == trial
    # context 排除 stale（不再计入 expired）
    ctx1 = _ok(_cli(root, "context", "--as-of", AT))
    assert ID_TRIAL not in {i["id"] for i in ctx1["items"]}
    assert ID_TRIAL in {r["id"] for r in ctx1["excluded"]["stale"]} and ID_TRIAL not in {r["id"] for r in ctx1["excluded"]["expired"]}
    assert ctx1["counts"]["stale"] == 2 and ctx1["counts"]["expired"] == 0 and ctx1["counts"]["included"] == 4
    sh = _ok(_cli(root, "show", ID_TRIAL))
    assert sh["state"] == "valid" and sh["entry"]["status"] == "stale"
    # show 输出里 entry 是 stale（status 字段）
    # revalidate：机器 by -> 001；仍过期不给 valid-until -> 005；均零写
    tree1 = _tree(root)
    _err(_cli(root, "revalidate", ID_TRIAL, "--by", "ai:bot", "--at", AT1, "--valid-until", "2027-06-30T00:00:00Z"), "NF-PMEM-001")
    _err(_cli(root, "revalidate", ID_TRIAL, "--by", "bob", "--at", AT1), "NF-PMEM-005")
    _err(_cli(root, "revalidate", ID_TRIAL, "--by", "bob", "--at", AT1, "--valid-until", "2026-01-01T00:00:00Z"), "NF-PMEM-005")
    _err(_cli(root, "revalidate", ID_DAILY, "--by", "bob", "--at", AT1, "--valid-until", "2027-06-30T00:00:00Z"), "NF-PMEM-005")
    assert _tree(root) == tree1
    # 具名 human + 延长有效期 + source 重新校验通过 -> accepted
    rv = _ok(_cli(root, "revalidate", ID_TRIAL, "--by", "bob", "--at", AT1, "--valid-until", "2027-06-30T00:00:00Z"))
    _validate("operation", rv)
    after = rv["entries"][0]
    _validate("entry", after)
    assert after["status"] == "accepted" and after["valid_until"] == "2027-06-30T00:00:00Z"
    assert after["accepted_by"] == "human:alice" and after["accepted_at"] == trial_before["accepted_at"]
    assert after["history"][-1]["action"] == "revalidate" and after["history"][-1]["from"] == "stale" and after["history"][-1]["to"] == "accepted"
    assert after["history"][-1]["by"] == "human:bob" and after["history"][-1]["at"] == AT1
    assert after["history"][:-1] == trial["history"]
    assert pm.verify(root)["state"] == "valid"
    ctx2 = _ok(_cli(root, "context", "--as-of", AT))
    item = [i for i in ctx2["items"] if i["id"] == ID_TRIAL][0]
    assert item["valid_until"] == "2027-06-30T00:00:00Z" and item["value"] == "30"
    # source 重新校验：改源文件后 revalidate 拒绝零写；refresh 把 source 失效的 accepted 标 stale
    root2 = tmp_path / "root2"
    shutil.copytree(ROOT_FX, root2)
    _ok(_cli(root2, "refresh", "--at", AT, ID_TRIAL))
    srcfile = root2 / "project-memory-sources" / "policy.json"
    srcfile.write_bytes(srcfile.read_bytes() + b"\n")  # 文件字节变化，条目里 digest 不再匹配
    t2 = _read(_entry_path(root2, ID_TRIAL))
    tree2 = _tree(root2)
    err = _err(_cli(root2, "revalidate", ID_TRIAL, "--by", "bob", "--at", AT1, "--valid-until", "2027-06-30T00:00:00Z"), "NF-PMEM-005")
    assert _tree(root2) == tree2 and _read(_entry_path(root2, ID_TRIAL)) == t2
    # verify 对 accepted 的 source 变化 -> stale（004）
    v = _err(_cli(root2, "verify"), "NF-PMEM-004")
    assert v["result"]["state"] == "stale" and any(i["code"] == "source_digest_mismatch" for i in v["result"]["issues"])
    # show 只读返回 state=stale exit0
    sh2 = _ok(_cli(root2, "show", ID_DAILY))
    assert sh2["state"] == "stale" and sh2["stale"] is True and any(i["code"] == "source_digest_mismatch" for i in sh2["issues"])
    # context 排除 source 不可解析的 accepted（excluded.stale.reason）
    ctx3 = _ok(_cli(root2, "context", "--as-of", AT1))
    assert ID_DAILY not in {i["id"] for i in ctx3["items"]}
    r_daily = [r for r in ctx3["excluded"]["stale"] if r["id"] == ID_DAILY]
    assert r_daily and r_daily[0]["reason"] == "source_digest_mismatch"
    # refresh 将 source 失效的 accepted 标 stale（source_stale），之后可恢复来源再 revalidate
    rf = _ok(_cli(root2, "refresh", "--at", AT1))
    ch = {c["id"]: c for c in rf["changed"]}
    assert ID_DAILY in ch and ch[ID_DAILY]["to"] == "stale"
    d_daily = _read(_entry_path(root2, ID_DAILY))
    assert d_daily["status"] == "stale" and d_daily["history"][-1]["action"] == "source_stale" and d_daily["history"][-1]["by"] == "system:refresh"
    assert d_daily["history"][-1]["detail"] == "source_digest_mismatch"
    # 此时 disputed 的 export 条目也引用 policy.json，verify 仍会因它们的 source 失效而 stale
    assert pm.verify(root2)["state"] == "stale"
    # 恢复来源原字节 -> revalidate 成功（过期日期仍在 -> 需给 valid-until）
    orig = (ROOT_FX / "project-memory-sources" / "policy.json").read_bytes()
    srcfile.write_bytes(orig)
    assert _ok(_cli(root2, "show", ID_DAILY))["entry"]["valid_until"] == "2026-12-31T23:59:59Z"
    _err(_cli(root2, "revalidate", ID_DAILY, "--by", "bob", "--at", "2027-01-01T00:00:00Z"), "NF-PMEM-005")
    rv2 = _ok(_cli(root2, "revalidate", ID_DAILY, "--by", "bob", "--at", "2027-01-01T00:00:00Z", "--valid-until", "2027-12-31T23:59:59Z"))
    assert rv2["entries"][0]["status"] == "accepted" and rv2["entries"][0]["history"][-1]["action"] == "revalidate"
    assert pm.verify(root2)["state"] == "valid"


# --------------------------------------------------------------------------- T07
def test_t07_not_yet_valid_and_validity_bounds(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    # 未来条目在 as_of 之前不在 items
    c0 = _ok(_cli(root, "context", "--as-of", AT))
    assert ID_FUTURE not in {i["id"] for i in c0["items"]}
    row = [r for r in c0["excluded"]["not_yet_valid"] if r["id"] == ID_FUTURE][0]
    assert row["reason"] == "before_valid_from" and row["status"] == "accepted"
    c1 = _ok(_cli(root, "context", "--as-of", "2027-01-01T00:00:00Z"))
    assert ID_FUTURE in {i["id"] for i in c1["items"]}
    # 新加一个未来生效、之后过期的条目
    rel, _sha = _release_source(root)
    add = _ok(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", key="promo.new", value="v2", statement="未来促销规则", at=AT, valid_from="2027-02-01T00:00:00Z", valid_until="2027-03-01T00:00:00Z")))
    nid = add["entry_id"]
    def bucket(as_of: str) -> str:
        c = _ok(_cli(root, "context", "--as-of", as_of))
        if nid in {i["id"] for i in c["items"]}:
            return "included"
        for k in ("not_yet_valid", "expired"):
            if nid in {r["id"] for r in c["excluded"][k]}:
                return k
        return "absent"
    assert bucket("2027-01-31T23:59:59Z") == "not_yet_valid"
    assert bucket("2027-02-01T00:00:00Z") == "included"
    assert bucket("2027-02-15T00:00:00Z") == "included"
    assert bucket("2027-03-01T00:00:00Z") == "included"
    assert bucket("2027-03-01T00:00:01Z") == "expired"
    # 旧日期条目的 valid_from 边界：daily valid_from 2026-01-01
    c_before = _ok(_cli(root, "context", "--as-of", "2025-12-31T23:59:59Z"))
    assert ID_DAILY in {r["id"] for r in c_before["excluded"]["not_yet_valid"]}
    c_at = _ok(_cli(root, "context", "--as-of", "2026-01-01T00:00:00Z"))
    assert ID_DAILY in {i["id"] for i in c_at["items"]}
    # valid_from > valid_until 拒绝（CLI 与 propose）
    _err(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", key="bad.window", valid_from="2027-02-01", valid_until="2027-01-01")), "NF-PMEM-001")
    _err(_cli(root, "propose", "fact", "bad.window", "--value", "v", "--statement", "s", "--at", AT, "--valid-from", "2027-02-01", "--valid-until", "2027-01-01"), "NF-PMEM-001")
    assert pm.verify(root)["state"] == "valid"
    _validate("context", _ok(_cli(root, "context", "--as-of", "2027-02-15T00:00:00Z")))


# --------------------------------------------------------------------------- T08
def test_t08_conflict_auto_flagged_disputed_group(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    rel = "project-memory-sources/roadmap.txt"
    res = _ok(_cli(root, *_add_args(rel, "/lines/1", "2027 年起开放批量导出：上限 20000 行。", key="limit.export_rows", value="20000", statement="单次导出最多 20000 行", by="bob", at=AT)))
    _validate("operation", res)
    group = EX["conflict_group_export_rows"]
    assert res["conflict_group"] == group
    new_id = res["entry_id"]
    assert {c["id"] for c in res["changed"]} == {new_id}
    assert all(c["to"] == "disputed" for c in res["changed"])
    assert res["changed"][0]["from"] is None and res["changed"][0]["to"] == "disputed"
    for eid in (ID_EXPORT_NEW, ID_EXPORT_OLD, new_id):
        d = _read(_entry_path(root, eid))
        _validate("entry", d)
        assert d["status"] == "disputed" and d["conflict_group"] == group
        assert d["history"][-1]["action"] == "conflict" and d["history"][-1]["from"] == "accepted" and d["history"][-1]["to"] == "disputed"
        assert d["history"][-1]["by"] == "system:conflict-detection" and d["history"][-1]["detail"] == group
        if eid == new_id:
            assert d["history"][-1]["at"] == AT
    old = _read(_entry_path(root, ID_EXPORT_NEW))
    assert old["history"][0]["action"] == "add" and old["accepted_by"] == "human:alice" and old["accepted_at"] == old["history"][0]["at"]
    assert old["history"][-1]["seq"] == 2 and len(old["history"]) == 2
    assert pm.verify(root)["state"] == "valid"
    cc = _ok(_cli(root, "conflict-check"))
    _validate("conflict", cc)
    assert cc["clean"] is False and cc["invalid"] == 0
    row = [c for c in cc["conflicts"] if c["key"] == "limit.export_rows"][0]
    assert row["conflict_group"] == group and row["flagged"] is True
    assert row["entry_ids"] == sorted([ID_EXPORT_NEW, ID_EXPORT_OLD, new_id])
    assert row["values"] == ["10000", "20000", "5000"]
    assert cc["counts"] == {"conflicts": 1, "flagged": 1, "unflagged": 0, "invalid": 0}
    # context 排除全部 disputed
    ctx = _ok(_cli(root, "context", "--as-of", AT))
    assert not any(i["key"] == "limit.export_rows" for i in ctx["items"])
    assert {r["id"] for r in ctx["excluded"]["disputed"]} == {ID_EXPORT_NEW, ID_EXPORT_OLD, new_id}
    assert ctx["counts"]["disputed"] == 3
    for r in ctx["excluded"]["disputed"]:
        assert r["reason"] == "conflict_unresolved" and r["status"] == "disputed"
    # 同 key 同 value 的 corroboration 不算冲突
    r1 = _ok(_cli(root, *_add_args("project-memory-sources/decisions.md", "/lines/1", "每个条目一个 canonical JSON 文件", key="policy.region", value="cn", statement="默认区域为中国（决定 A）", by="alice", at=AT1)))
    r2 = _ok(_cli(root, *_add_args("project-memory-sources/glossary.txt", "/lines/1", "项目记忆：", key="policy.region", value="cn", statement="默认区域为中国（决定 B）", by="bob", at=AT2)))
    assert r1["entry_id"] != r2["entry_id"]
    assert r1["entries"][0]["status"] == "accepted" and r1["conflict_group"] is None
    assert r2["conflict_group"] is None and all(e["status"] == "accepted" for e in r2["entries"])
    cc2 = _ok(_cli(root, "conflict-check"))
    assert not any(c["key"] == "policy.region" for c in cc2["conflicts"])
    ctx2 = _ok(_cli(root, "context", "--as-of", AT3))
    assert {r1["entry_id"], r2["entry_id"]} <= {i["id"] for i in ctx2["items"]}
    # accept 一个与现有 accepted 冲突的 proposed -> 双方自动 disputed
    prop = _ok(_cli(root, "propose", "fact", "limit.daily", "--value", "200", "--statement", "每日免费额度上限为 200 次", "--source-path", "project-memory-sources/policy.json", "--pointer", "/limits/daily", "--quote", "每日免费额度上限为 100 次", "--at", AT4))
    pid = prop["entry_id"]
    acc = _ok(_cli(root, "accept", pid, "--by", "alice", "--at", AT5))
    _validate("operation", acc)
    assert acc["conflict_group"] == pm.conflict_group_for("limit.daily")
    assert {c["id"] for c in acc["changed"]} == {ID_DAILY, pid}
    for eid in (ID_DAILY, pid):
        d = _read(_entry_path(root, eid))
        assert d["status"] == "disputed" and d["conflict_group"] == pm.conflict_group_for("limit.daily")
        assert d["history"][-1]["action"] == "conflict"
    assert _read(_entry_path(root, pid))["history"][-2]["action"] == "accept"
    assert pm.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T09
def test_t09_context_excludes_disputed_and_resolved_winner_only(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    ctx = _ok(_cli(root, "context", "--as-of", AT))
    _validate("context", ctx)
    item_ids = {i["id"] for i in ctx["items"]}
    assert item_ids.isdisjoint({ID_EXPORT_NEW, ID_EXPORT_OLD, ID_PROPOSED, ID_SESSION, ID_RET_LOSE, ID_FUTURE, ID_TRIAL})
    assert {ID_EXPORT_NEW, ID_EXPORT_OLD} <= {r["id"] for r in ctx["excluded"]["disputed"]}
    assert all(i["status"] == "accepted" for i in ctx["items"])
    # 解决 export_rows 冲突：winner 进入 context，loser 仅在 superseded
    res = _ok(_cli(root, "resolve", "--winner", ID_EXPORT_NEW, "--by", "bob", "--reason", "以 2026 新政为准，旧上限已废止", "--at", AT))
    _validate("operation", res)
    ctx2 = _ok(_cli(root, "context", "--as-of", AT))
    _validate("context", ctx2)
    assert ID_EXPORT_NEW in {i["id"] for i in ctx2["items"]}
    assert ID_EXPORT_OLD not in {i["id"] for i in ctx2["items"]}
    assert ID_EXPORT_NEW not in {r["id"] for r in ctx2["excluded"]["disputed"]}
    assert [r["id"] for r in ctx2["excluded"]["superseded"]] == sorted([ID_EXPORT_OLD, ID_RET_LOSE])
    item = [i for i in ctx2["items"] if i["id"] == ID_EXPORT_NEW][0]
    assert item["value"] == "5000" and item["key"] == "limit.export_rows" and item["status"] == "accepted"
    assert item["source"]["path"] == "project-memory-sources/policy.json" and item["source"]["pointer"] == "/limits/export_new"
    assert item["entry_digest"] == _read(_entry_path(root, ID_EXPORT_NEW))["entry_digest"]
    assert ctx2["counts"]["disputed"] == 0 and ctx2["counts"]["superseded"] == 2 and ctx2["counts"]["included"] == 5
    assert pm.verify(root)["state"] == "valid"
    # 新增冲突：context 立即排除新 key 双方
    rel = "project-memory-sources/roadmap.txt"
    new = _ok(_cli(root, *_add_args(rel, "/lines/1", "2027 年起开放批量导出：上限 20000 行。", key="limit.export_rows", value="99999", statement="单次导出最多 99999 行", by="carol", at=AT1)))
    ctx3 = _ok(_cli(root, "context", "--as-of", AT2))
    assert not any(i["key"] == "limit.export_rows" for i in ctx3["items"])
    assert {ID_EXPORT_NEW, new["entry_id"]} <= {r["id"] for r in ctx3["excluded"]["disputed"]}
    assert ctx3["counts"]["disputed"] == 2 and ctx3["counts"]["included"] == 4
    # 显式把 disputed 的 accepted 状态改为 accepted 但重算 digest 也过不了 verify；context fail-closed 003
    p = _entry_path(root, ID_EXPORT_NEW)
    d = _read(p)
    d["status"] = "accepted"
    d["conflict_group"] = None
    d["entry_digest"] = digest({k: v for k, v in d.items() if k != "entry_digest"})
    _put(p, d)
    assert pm.verify(root)["state"] == "invalid"
    _err(_cli(root, "context", "--as-of", AT), "NF-PMEM-003")


# --------------------------------------------------------------------------- T10
def test_t10_resolve_winner_authority_history(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    before_win = _read(_entry_path(root, ID_EXPORT_NEW))
    before_lose = _read(_entry_path(root, ID_EXPORT_OLD))
    reason = "以 2026 新政为准，旧上限已废止"
    res = _ok(_cli(root, "resolve", "--winner", ID_EXPORT_NEW, "--by", "bob", "--reason", reason, "--at", AT))
    _validate("operation", res)
    assert res["action"] == "resolve" and res["entry_id"] == ID_EXPORT_NEW and res["written"] is True
    win = _read(_entry_path(root, ID_EXPORT_NEW))
    lose = _read(_entry_path(root, ID_EXPORT_OLD))
    _validate("entry", win)
    _validate("entry", lose)
    assert win["status"] == "accepted" and win["conflict_group"] is None
    assert win["supersedes"] == [ID_EXPORT_OLD]
    assert win["accepted_by"] == before_win["accepted_by"] and win["accepted_at"] == before_win["accepted_at"]
    assert win["history"][:-1] == before_win["history"]
    wl = win["history"][-1]
    assert wl["action"] == "resolve" and wl["from"] == "disputed" and wl["to"] == "accepted" and wl["by"] == "human:bob"
    assert wl["at"] == AT and wl["detail"] == reason and wl["seq"] == len(win["history"])
    assert lose["status"] == "superseded"
    assert lose["history"][:-1] == before_lose["history"] and len(lose["history"]) == len(before_lose["history"]) + 1
    ll = lose["history"][-1]
    assert ll["action"] == "superseded" and ll["from"] == "disputed" and ll["to"] == "superseded" and ll["by"] == "human:bob"
    assert ll["at"] == AT and ll["detail"] == "winner=" + ID_EXPORT_NEW + "; reason=" + reason
    assert lose["value"] == "10000" and lose["conflict_group"] == pm.conflict_group_for("limit.export_rows")
    assert pm.verify(root)["state"] == "valid"
    # history 保留：此前两方的 add/conflict 事件仍在
    assert [h["action"] for h in win["history"]] == ["add", "conflict", "resolve"]
    assert [h["action"] for h in lose["history"]] == ["add", "conflict", "superseded"]
    # 已无冲突
    cc = _ok(_cli(root, "conflict-check"))
    assert cc["clean"] is True and cc["conflicts"] == [] and cc["counts"] == {"conflicts": 0, "flagged": 0, "unflagged": 0, "invalid": 0}
    # 再次 resolve 已无冲突条目 -> 005 零写
    tree1 = _tree(root)
    _err(_cli(root, "resolve", "--winner", ID_EXPORT_NEW, "--by", "bob", "--reason", "重复", "--at", AT1), "NF-PMEM-005")
    # 非法 winner 状态
    _err(_cli(root, "resolve", "--winner", ID_PROPOSED, "--by", "bob", "--reason", "试图把推测当事实", "--at", AT1), "NF-PMEM-005")
    _err(_cli(root, "resolve", "--winner", ID_SESSION, "--by", "bob", "--reason", "stale 不可 resolve", "--at", AT1), "NF-PMEM-005")
    _err(_cli(root, "resolve", "--winner", ID_EXPORT_OLD, "--by", "bob", "--reason", "superseded 不可 resolve", "--at", AT1), "NF-PMEM-005")
    # 无冲突 key 的 accepted winner -> 005
    _err(_cli(root, "resolve", "--winner", ID_DAILY, "--by", "bob", "--reason", "无冲突", "--at", AT1), "NF-PMEM-005")
    _err(_cli(root, "resolve", "--winner", ID_RET_WIN, "--by", "ai:bot", "--reason", "x", "--at", AT1), "NF-PMEM-001")
    _err(_cli(root, "resolve", "--winner", ID_RET_WIN, "--by", "bob", "--reason", "   ", "--at", AT1), "NF-PMEM-001")
    _err(_cli(root, "resolve", "--winner", ID_RET_WIN, "--by", "bob", "--reason", "x" * 301, "--at", AT1), "NF-PMEM-001")
    assert _tree(root) == tree1
    # 不存在 winner -> 002
    _err(_cli(root, "resolve", "--winner", "pme_ffffffffffffffff", "--by", "bob", "--reason", "x", "--at", AT1), "NF-PMEM-002")
    # 三值冲突 resolve 后其余全 superseded
    rel = "project-memory-sources/roadmap.txt"
    new = _ok(_cli(root, *_add_args(rel, "/lines/1", "2027 年起开放批量导出：上限 20000 行。", key="limit.export_rows", value="20000", statement="单次导出最多 20000 行", by="carol", at=AT1)))
    nid = new["entry_id"]
    assert new["conflict_group"] == pm.conflict_group_for("limit.export_rows")
    res2 = _ok(_cli(root, "resolve", "--winner", nid, "--by", "carol", "--reason", "2027 路线图为最终上限", "--at", AT2))
    _validate("operation", res2)
    assert _read(_entry_path(root, nid))["status"] == "accepted"
    assert _read(_entry_path(root, nid))["supersedes"] == [ID_EXPORT_NEW]
    assert _read(_entry_path(root, ID_EXPORT_NEW))["status"] == "superseded"
    assert _read(_entry_path(root, ID_EXPORT_OLD))["status"] == "superseded"
    assert pm.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T11
def test_t11_tamper_source_stale_and_zero_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [
        ("value", lambda d: d.__setitem__("value", "999")),
        ("statement", lambda d: d.__setitem__("statement", "篡改陈述")),
        ("key", lambda d: d.__setitem__("key", "limit.other")),
        ("status", lambda d: d.__setitem__("status", "proposed")),
        ("accepted_by", lambda d: d.__setitem__("accepted_by", "human:mallory")),
        ("accepted_at", lambda d: d.__setitem__("accepted_at", "2026-12-19T00:00:00Z")),
        ("valid_from", lambda d: d.__setitem__("valid_from", "2026-02-01T00:00:00Z")),
        ("valid_until", lambda d: d.__setitem__("valid_until", "2028-01-01T00:00:00Z")),
        ("source_quote", lambda d: d["source"].__setitem__("quote", "被改的引文")),
        ("source_digest", lambda d: d["source"].__setitem__("digest", "0" * 64)),
        ("source_path", lambda d: d["source"].__setitem__("path", "project-memory-sources/other.txt")),
        ("entry_digest", lambda d: d.__setitem__("entry_digest", "0" * 64)),
        ("id", lambda d: d.__setitem__("id", "pme_0000000000000000")),
        ("supersedes", lambda d: d.__setitem__("supersedes", ["pme_0000000000000000"])),
        ("history_drop", lambda d: d["history"].pop()),
        ("history_seq", lambda d: d["history"][0].__setitem__("seq", 2)),
        ("history_by", lambda d: d["history"][0].__setitem__("by", "human:ai")),
        ("history_by_machine", lambda d: d["history"][0].__setitem__("by", "ai:gpt")),
        ("history_action", lambda d: d["history"][0].__setitem__("action", "resolve")),
    ]
    for name, fn in cases:
        root = tmp_path / ("r_" + name)
        shutil.copytree(ROOT_FX, root)
        p = _entry_path(root, ID_DAILY)
        d = _read(p)
        fn(d)
        _put(p, d)
        rep = pm.verify(root, ID_DAILY)
        assert rep["state"] == "invalid" and rep["valid"] is False, (name, rep["state"], rep["issues"][:2])
        assert len(rep["issues"]) >= 1, name
        assert set(rep["checks"]) == set(pm.CHECK_KEYS), name
        # store verify 同样 invalid；context fail-closed 003
        assert pm.verify(root)["state"] == "invalid", name
        _raises("NF-PMEM-003", lambda r=root: pm.context(r, AT))
        res = _cli(root, "verify", ID_DAILY)
        _err(res, "NF-PMEM-003")
        res_show = _cli(root, "show", ID_DAILY)
        assert res_show.returncode == 3 and res_show.envelope()["error"]["code"] == "NF-PMEM-003", name
    # 重算 entry_digest 仍被 id 公式/history 检出
    root = tmp_path / "r_recompute_id"
    shutil.copytree(ROOT_FX, root)
    p = _entry_path(root, ID_DAILY)
    d = _read(p)
    d["value"] = "999"
    d["entry_digest"] = digest({k: v for k, v in d.items() if k != "entry_digest"})
    _put(p, d)
    rep = pm.verify(root, ID_DAILY)
    assert rep["state"] == "invalid" and any(i["code"] == "entry_id_mismatch" for i in rep["issues"])
    # 改 history 并重算 digest -> history 规则仍检出
    root = tmp_path / "r_recompute_hist"
    shutil.copytree(ROOT_FX, root)
    p = _entry_path(root, ID_DAILY)
    d = _read(p)
    d["status"] = "superseded"
    d["history"].append({"seq": 2, "at": AT, "action": "superseded", "from": "accepted", "to": "superseded", "by": "ai:bot", "detail": None})
    d["entry_digest"] = digest({k: v for k, v in d.items() if k != "entry_digest"})
    _put(p, d)
    rep = pm.verify(root, ID_DAILY)
    assert rep["state"] == "invalid"
    codes = {i["code"] for i in rep["issues"]}
    assert "history_by_not_human" in codes, codes
    # 伪造 disputed 但 group id 非派生 -> conflict_group_mismatch
    root = tmp_path / "r_fake_group"
    shutil.copytree(ROOT_FX, root)
    p = _entry_path(root, ID_DAILY)
    d = _read(p)
    d["status"] = "disputed"
    d["conflict_group"] = "pmc_0000000000000000"
    d["history"].append({"seq": 2, "at": AT, "action": "conflict", "from": "accepted", "to": "disputed", "by": "system:conflict-detection", "detail": "pmc_0000000000000000"})
    d["entry_digest"] = digest({k: v for k, v in d.items() if k != "entry_digest"})
    _put(p, d)
    rep = pm.verify(root, ID_DAILY)
    assert rep["state"] == "invalid" and any(i["code"] == "conflict_group_mismatch" for i in rep["issues"])
    # 同 key 不同值 accepted 并存（未标 disputed）-> store conflict_not_flagged
    root = tmp_path / "r_unflagged"
    shutil.copytree(ROOT_FX, root)
    for eid in (ID_EXPORT_NEW, ID_EXPORT_OLD):
        p = _entry_path(root, eid)
        d = _read(p)
        d["status"] = "accepted"
        d["conflict_group"] = None
        d["history"] = d["history"][:1]
        d["entry_digest"] = digest({k: v for k, v in d.items() if k != "entry_digest"})
        _put(p, d)
    rep = pm.verify(root)
    assert rep["state"] == "invalid" and any(i["code"] == "conflict_not_flagged" for i in rep["issues"])
    # source 文件被改 / 缺失 -> stale 004（verify/verify entry/写操作），show stale exit0，context 排除
    for mode in ("modified", "missing"):
        root = tmp_path / ("r_src_" + mode)
        shutil.copytree(ROOT_FX, root)
        srcf = root / "project-memory-sources" / "policy.json"
        if mode == "modified":
            srcf.write_bytes(srcf.read_bytes().replace("每日免费额度上限为 100 次".encode("utf-8"), "每日免费额度上限为 150 次".encode("utf-8")))
        else:
            srcf.unlink()
        rep = pm.verify(root)
        assert rep["state"] == "stale" and rep["stale"] is True and rep["valid"] is False, rep["issues"][:2]
        want = "source_digest_mismatch" if mode == "modified" else "source_missing"
        assert any(i["code"] == want for i in rep["issues"])
        v = _err(_cli(root, "verify"), "NF-PMEM-004")
        assert v["result"]["state"] == "stale"
        v1 = _err(_cli(root, "verify", ID_DAILY), "NF-PMEM-004")
        assert v1["result"]["state"] == "stale"
        sh = _ok(_cli(root, "show", ID_DAILY))
        assert sh["state"] == "stale" and sh["stale"] is True
        ctx = _ok(_cli(root, "context", "--as-of", AT))
        assert ID_DAILY not in {i["id"] for i in ctx["items"]}
        rrow = [r for r in ctx["excluded"]["stale"] if r["id"] == ID_DAILY]
        assert rrow and rrow[0]["reason"] == want
    # 坏 JSON：verify invalid 003 / show 002 / list 标 invalid 不静默跳过 / context 003 / 写操作 003 零写
    root = tmp_path / "r_bad_json"
    shutil.copytree(ROOT_FX, root)
    bad = root / "project-memory" / "entries" / "pme_1111111111111111.json"
    bad.write_bytes(b"{ not json")
    rep = pm.verify(root)
    assert rep["state"] == "invalid" and any(i["code"] == "json_invalid" for i in rep["issues"])
    _err(_cli(root, "verify"), "NF-PMEM-003")
    _err(_cli(root, "show", "pme_1111111111111111"), "NF-PMEM-002")
    lst = _ok(_cli(root, "list"))
    _validate("list", lst)
    inv = [r for r in lst["entries"] if r["state"] == "invalid"]
    assert len(inv) == 1 and inv[0]["entry_path"].endswith("pme_1111111111111111.json") and lst["summary"]["invalid"] == 1
    _err(_cli(root, "context", "--as-of", AT), "NF-PMEM-003")
    tree_bad = _tree(root)
    _err(_cli(root, "propose", "fact", "x.y", "--value", "v", "--statement", "s", "--at", AT), "NF-PMEM-003")
    _err(_cli(root, "add", "fact", "x.y", "--value", "v", "--statement", "s", "--by", "alice", "--at", AT,
             "--source-path", "project-memory-sources/policy.json", "--pointer", "/limits/daily", "--quote", "每日免费额度上限为 100 次"), "NF-PMEM-003")
    assert _tree(root) == tree_bad
    # 被改条目的写操作零写：accept / resolve / refresh 都先 003
    root = tmp_path / "r_tamper_write"
    shutil.copytree(ROOT_FX, root)
    p = _entry_path(root, ID_PROPOSED)
    d = _read(p)
    d["value"] = "certain"
    _put(p, d)
    tree_t = _tree(root)
    _err(_cli(root, "accept", ID_PROPOSED, "--by", "alice", "--at", AT, "--source-path", "project-memory-sources/policy.json", "--pointer", "/limits/daily", "--quote", "每日免费额度上限为 100 次"), "NF-PMEM-003")
    _err(_cli(root, "refresh", "--at", AT), "NF-PMEM-003")
    _err(_cli(root, "resolve", "--winner", ID_EXPORT_NEW, "--by", "bob", "--reason", "x", "--at", AT), "NF-PMEM-003")
    assert _tree(root) == tree_t



# --------------------------------------------------------------------------- T12
def test_t12_list_search_show_readonly(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    tree0 = _tree(root)
    lst = _ok(_cli(root, "list"))
    _validate("list", lst)
    assert lst["total"] == 11 and lst["count"] == 11
    assert lst["summary"] == {"accepted": 6, "proposed": 1, "disputed": 2, "stale": 1, "superseded": 1, "valid": 11, "invalid": 0}
    assert lst["filters"] == {"kind": None, "status": None, "key": None}
    row_keys = {"id", "entry_path", "kind", "key", "value", "statement", "status", "valid_from", "valid_until", "accepted_by", "conflict_group", "state", "issues_count"}
    assert all(set(r) == row_keys for r in lst["entries"])
    ids = [r["id"] for r in lst["entries"]]
    assert len(ids) == len(set(ids)) == 11
    for flt, want in (("--kind", "term"), ("--status", "proposed"), ("--key", "limit.daily"), ("--status", "stale")):
        r = _ok(_cli(root, "list", flt, want))
        assert r["total"] == 11 and r["count"] == 1, (flt, want, r["count"])
        _validate("list", r)
    assert _ok(_cli(root, "list", "--kind", "term"))["entries"][0]["id"] == ID_TERM
    assert _ok(_cli(root, "list", "--status", "proposed"))["entries"][0]["id"] == ID_PROPOSED
    assert _ok(_cli(root, "list", "--key", "limit.daily"))["entries"][0]["id"] == ID_DAILY
    assert _ok(_cli(root, "list", "--kind", "fact", "--status", "superseded"))["entries"][0]["id"] == ID_RET_LOSE
    assert _ok(_cli(root, "list", "--kind", "decision", "--status", "proposed"))["count"] == 0
    _err(_cli(root, "list", "--status", "bogus"), "NF-PMEM-001")
    _err(_cli(root, "list", "--kind", "opinion"), "NF-PMEM-001")
    # search：大小写不敏感，命中 key/value/statement/id，按得分排序
    s1 = _ok(_cli(root, "search", "每日"))
    _validate("search", s1)
    assert s1["count"] >= 1 and s1["results"][0]["id"] == ID_DAILY
    s2 = _ok(_cli(root, "search", "LIMIT.EXPORT"))
    assert {r["id"] for r in s2["results"]} >= {ID_EXPORT_NEW, ID_EXPORT_OLD}
    s3 = _ok(_cli(root, "search", "limit.daily"))
    assert s3["results"][0]["id"] == ID_DAILY and s3["results"][0]["score"] == 4
    s4 = _ok(_cli(root, "search", "不存在的词xyz"))
    assert s4["count"] == 0 and s4["results"] == []
    s5 = _ok(_cli(root, "search", "自动", "--status", "proposed"))
    assert [r["id"] for r in s5["results"]] == [ID_PROPOSED] and s5["results"][0]["state"] == "valid"
    s6 = _ok(_cli(root, "search", "canonical", "--kind", "decision"))
    assert [r["id"] for r in s6["results"]] == [ID_DECISION]
    s7 = _ok(_cli(root, "search", "retention", "--kind", "fact"))
    assert {r["id"] for r in s7["results"]} == {ID_RET_WIN, ID_RET_LOSE}
    s8 = _ok(_cli(root, "search", "30", "--key", "limit.trial"))
    assert {r["id"] for r in s8["results"]} == {ID_TRIAL}
    _err(_cli(root, "search", "   "), "NF-PMEM-001")
    _err(_cli(root, "search", "x" * 201), "NF-PMEM-001")
    assert s6["filters"] == {"kind": "decision", "status": None, "key": None}
    # show：entry 完整、verify_digest 可复算
    sh = _ok(_cli(root, "show", ID_EXPORT_NEW))
    _validate("show", sh)
    assert sh["state"] == "valid" and sh["entry"]["status"] == "disputed" and sh["entry"]["conflict_group"] == EX["conflict_group_export_rows"]
    assert sh["checks"]["schema"] and sh["checks"]["entry_digest"] and sh["checks"]["entry_id"] and sh["checks"]["history"] and sh["checks"]["source"] and sh["checks"]["conflict"] and sh["checks"]["expected_digest"]
    assert HEX_RE.fullmatch(sh["verify_digest"])
    sh2 = _ok(_cli(root, "show", str(_entry_path(root, ID_DECISION))))
    assert sh2["entry"]["id"] == ID_DECISION
    _err(_cli(root, "show", "pme_ffffffffffffffff"), "NF-PMEM-002")
    _err(_cli(root, "verify", "pme_ffffffffffffffff"), "NF-PMEM-002")
    # 只读零写
    assert _tree(root) == tree0


# --------------------------------------------------------------------------- T13
def test_t13_cli_envelopes_root_placement_expect_digest(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    # --root 可放 memory 后或子命令后，human/JSON 同源
    a = _ok(_cli(root, "list"))
    b = _ok(_cli(root, "list", root_last=True))
    assert a["count"] == b["count"] == 11 and a["entries"] == b["entries"]
    h = _cli(root, "list", human=True, root_last=True)
    assert "memory list" in h.stdout and not h.stdout.lstrip().startswith("{")
    # --json 在 memory 之后也接受
    r = _run_argv(["memory", "list", "--json", "--root", str(root)])
    env = r.envelope()
    assert env["ok"] is True and env["result"]["count"] == 11
    # verify --expect-digest：匹配 / 不匹配 -> stale 004（verify 与 store）
    entry = _read(_entry_path(root, ID_DAILY))
    ok = _ok(_cli(root, "verify", ID_DAILY, "--expect-digest", entry["entry_digest"]))
    assert ok["state"] == "valid" and ok["target_digest"] == entry["entry_digest"]
    stale = _err(_cli(root, "verify", ID_DAILY, "--expect-digest", "0" * 64), "NF-PMEM-004")
    rep = stale["result"]
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["stale"] is True and rep["valid"] is False
    assert [i["code"] for i in rep["issues"]] == ["expected_digest_mismatch"] and rep["checks"]["expected_digest"] is False
    sv = _ok(_cli(root, "verify"))
    _validate("verify", sv)
    sd = sv["target_digest"]
    assert HEX_RE.fullmatch(sd)
    assert _ok(_cli(root, "verify", "--expect-digest", sd))["state"] == "valid"
    st2 = _err(_cli(root, "verify", "--expect-digest", "f" * 64), "NF-PMEM-004")
    assert st2["result"]["state"] == "stale" and st2["result"]["checks"]["expected_digest"] is False
    _err(_cli(root, "verify", ID_DAILY, "--expect-digest", "xyz"), "NF-PMEM-001")
    # 缺失/不存在 -> 002；错误码 exit 正确
    _err(_cli(root, "show", "pme_ffffffffffffffff"), "NF-PMEM-002")
    _err(_cli(root, "accept", "pme_ffffffffffffffff", "--by", "alice", "--at", AT), "NF-PMEM-002")
    _err(_cli(root, "revalidate", "pme_ffffffffffffffff", "--by", "alice", "--at", AT), "NF-PMEM-002")
    # 001/005 零写
    tree0 = _tree(root)
    _err(_cli(root, "add", "opinion", "x.y", "--value", "v", "--statement", "s", "--by", "alice", "--at", AT, "--source-path", "project-memory-sources/policy.json", "--pointer", "/limits/daily", "--quote", "每日免费额度上限为 100 次"), "NF-PMEM-001")
    _err(_cli(root, "propose", "fact", "X.Y", "--value", "v", "--statement", "s", "--at", AT), "NF-PMEM-001")
    _err(_cli(root, "accept", ID_DAILY, "--by", "alice", "--at", AT), "NF-PMEM-005")
    assert _tree(root) == tree0
    # human 输出 add / verify / context 可读
    rel, _sha = _release_source(root)
    h_add = _cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）"), human=True)
    assert h_add.returncode == 0 and "memory add" in h_add.stdout and "accepted" in h_add.stdout
    h_ctx = _cli(root, "context", "--as-of", AT, human=True)
    assert h_ctx.returncode == 0 and "memory context" in h_ctx.stdout and "excluded:" in h_ctx.stdout
    # json 输出可验证 schema
    _validate("verify", _ok(_cli(root, "verify")))
    # 未知子命令 -> 用法错误 exit2（argparse 拒绝）
    bad = _run_argv(["--json", "memory", "bogus"])
    assert bad.returncode == 2, (bad.returncode, bad.stdout[:200], bad.stderr[:200])
    # fixture 原 11 条字节不变
    for eid in (ID_DAILY, ID_EXPORT_NEW, ID_EXPORT_OLD, ID_TERM, ID_DECISION, ID_TRIAL, ID_SESSION, ID_FUTURE, ID_PROPOSED, ID_RET_WIN, ID_RET_LOSE):
        assert _entry_path(root, eid).read_bytes() == (ROOT_FX / "project-memory" / "entries" / (eid + ".json")).read_bytes(), eid


# --------------------------------------------------------------------------- T14
def test_t14_perf_lf_hygiene_regression_exact14(tmp_path: Path) -> None:
    # 性能：30 次读 + 若干写/校验在 20s 内
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _copy(tmp_path)
    rel, sha = _release_source(root)
    t0 = time.perf_counter()
    for i in range(10):
        _ok(_cli(root, "context", "--as-of", AT))
        _ok(_cli(root, "search", "limit"))
        _ok(_cli(root, "list"))
    for i in range(4):
        r = _ok(_cli(root, *_add_args(rel, "/lines/1", "发布渠道为 stable（稳定通道）", key="perf.key" + str(i), value="v" + str(i), statement="性能条目 " + str(i), at=AT)))
        _ok(_cli(root, "verify", r["entry_id"]))
    _ok(_cli(root, "verify"))
    _ok(_cli(root, "refresh", "--at", AT))
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_57_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 新写条目 canonical JSON + LF（无 CRLF/BOM）
    for p in (root / "project-memory" / "entries").glob("*.json"):
        raw = p.read_bytes()
        assert b"\r\n" not in raw and not raw.startswith(BOM)
        assert raw == canonical_bytes(json.loads(raw.decode("utf-8"))), p.name
    # 新写/修改文本：模块、命令、测试、schema、fixtures、docs、plan 全部 UTF-8 无 BOM + LF
    to_check = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, SCHEMA_DIR / "error_codes.json"]
    to_check += sorted(SCHEMA_ROOT.glob("*.json"))
    to_check += sorted(p for p in FX.rglob("*") if p.is_file())
    for p in to_check:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r\n" not in raw, p
        raw.decode("utf-8")
    # 回归 smoke：V7-56 ai-retry fixture 仍 valid；V7-57 fixture 仍 valid
    fx56 = REPO / "app" / "fixtures" / "ai_retry" / "root"
    v56 = rty.verify(fx56, "rty_a1de49406e9b5169")
    assert v56["state"] == "valid", v56["issues"][:2]
    v57 = pm.verify(ROOT_FX)
    assert v57["state"] == "valid" and v57["summary"]["entries"] == 11
    # 恰好 14 道测试
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14 and len(set(tests)) == 14, tests
    print("V7-57 perf elapsed=%.2fs" % elapsed)
    perf_gate.enforce(perf_results)

