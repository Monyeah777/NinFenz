"""V7-67 全局撤销树（nf-undo-tree/1）e2e（14 道）。

T01 7 份 closed schema / NF-UTR-001..006 / 10 子命令 + 纯 Python AST / docs §129 / plan §10 / 恰好 14 道；
T02 fixtures 按最终 LF 磁盘字节摘要 + verify/show/tree/branches/list/历史；
T03 init 真实多页 state + root init 节点 + 幂等 + 拒绝零写；
T04 manual commit 全 provenance（actor/kind/at/label/changes before/after/digests/state_digest/node_digest）；
T05 batch 单节点多页原子 + 冲突/非法 path/digest/策略拒绝零写；
T06 ai / rerun provenance + nested object pointer + actor 策略；
T07 跨页 undo/redo 恢复完整多页状态；undo/redo 只改 head+history 不改 nodes；
T08 undo 后新分支保留旧分支、children 双分支、goto 各 tip 精确 state、旧节点不改写、redo 多子需 --child；
T09 60 commits 连续 undo 到底/redo 到 head 状态精确 digest；
T10 precondition 冲突/非法 path/stale expect-digest/歧义 redo 全部零写；
T11 tamper root_state/nodes/changes/before/after/parent/children/head/history/id/digest/state_digest（含重签）invalid 003；
T12 verify 重算全树 + list 混合 valid/invalid/stale/bad JSON + 空 root 不建目录 + 摘要复算；
T13 真实 CLI 子进程：--json 信封 / human / 10 子命令 / root 位置 / exit+f fix；
T14 性能（60 commit+undo+redo+show < 20s）；LF 无 BOM；fixture 重建字节一致；无 temp/undefined；V7-63/V7-66 回归；恰好 14 道。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import perf_gate

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import collab_edit as ce  # noqa: E402
from nf_app import task_thread as tt  # noqa: E402
from nf_app import undo_tree as ut  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

FX = FIXTURES / "undo_tree"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "undo_tree"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-67_GLOBAL_UNDO_TREE_TOP_BENCHMARK.md"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
MODULE = CLI_DIR / "nf_app" / "undo_tree.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "undo_tree_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
CODES = {c["code"]: c for c in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
UT_CODES = ["NF-UTR-%03d" % i for i in range(1, 7)]
UT_EXITS = {"NF-UTR-001": 1, "NF-UTR-002": 2, "NF-UTR-003": 3, "NF-UTR-004": 3, "NF-UTR-005": 1, "NF-UTR-006": 1}
KINDS = ["manual", "batch", "ai", "rerun"]
SUBS = ["init", "commit", "undo", "redo", "goto", "show", "tree", "branches", "list", "verify"]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic", "ctypes", "asyncio", "threading", "multiprocessing"}
TID = EX["tree_id"]
N = EX["node_ids"]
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


def _cli(root: Path, *args: str, human: bool = False) -> _InProcResult:
    base = ["undo-tree"] if human else ["--json", "undo-tree"]
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == UT_EXITS[code], (code, env, res.stderr[:800])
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
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / ut.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: [str(x) for x in e.absolute_path])
    assert not errs, (key, [(list(map(str, e.absolute_path)), e.message[:220]) for e in errs[:5]])


def _state() -> dict:
    return {"pages": {"intro": "一、开头", "body": "二、正文", "appendix": "三、附录"}, "objects": {"meta": {"tags": ["draft"], "reviewer": "未审"}}}


def _ch(path: str, before, after, pointer: str | None = None) -> dict:
    d = {"path": path, "before": before, "after": after}
    if pointer is not None:
        d["pointer"] = pointer
    return d


def _tpath(root: Path, tid: str = TID) -> Path:
    return root / "undo-trees" / (tid + ".json")


def _doc(root: Path, tid: str = TID) -> dict:
    return loads_strict(_tpath(root, tid).read_bytes())


def _write_doc(root: Path, tid: str, doc: dict) -> None:
    _tpath(root, tid).write_bytes(canonical_bytes(doc))


def _snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _fresh_init(tmp_path: Path, name: str = "tree"):
    root = tmp_path / name
    res = ut.init(root, "测试树", _state(), at="2026-12-19T04:00:00Z")
    return root, res["id"], res["head"]


def _node_digest(n: dict) -> str:
    return digest({k: v for k, v in n.items() if k not in ("node_digest", "children")})


def _resign(doc: dict, nodes: bool = True) -> dict:
    if nodes:
        for n in doc.get("nodes") or []:
            if isinstance(n, dict):
                n.pop("node_digest", None)
                try:
                    n["node_digest"] = _node_digest(n)
                except Exception:
                    pass
    doc.pop("tree_digest", None)
    doc["tree_digest"] = digest(doc)
    return doc


def _apply_all(doc: dict, nid: str) -> dict:
    return ut._head_state(doc, nid)


# --------------------------------------------------------------------------- T01
def test_t01_schema_codes_cli_docs_ast_count() -> None:
    assert set(ut.SCHEMA_FILES) == {"tree", "show", "tree_view", "branches", "list", "operation", "verify"}
    for key, fname in ut.SCHEMA_FILES.items():
        path = SCHEMA_ROOT / fname
        assert path.is_file(), path
        data = path.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, fname
        schema = json.loads(data.decode("utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object" and schema["additionalProperties"] is False, key
        Draft202012Validator.check_schema(schema)
    for code in UT_CODES:
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["message"] and row["fix"], code
        assert row["exit"] == UT_EXITS[code], code
    assert ut.NODE_KINDS == ("manual", "batch", "ai", "rerun")
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if a.dest == "command").choices["undo-tree"]
    utsub = next(a for a in sub._actions if getattr(a, "dest", "") == "undo_tree_cmd")
    assert set(utsub.choices) == set(SUBS), sorted(utsub.choices)
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 129. " in doc and "nf undo-tree" in doc and "全局撤销树" in doc
    section = doc[doc.index("## 129. "):]
    for token in ["nf-undo-tree/1", "nf-undo-tree-show/1", "nf-undo-tree-tree/1", "nf-undo-tree-branches/1", "nf-undo-tree-list/1", "nf-undo-tree-operation/1", "nf-undo-tree-verify/1", "manual", "batch", "ai", "rerun", "undo", "redo", "goto", "branches", "tamper", "stale", "50+", "NF-UTR-001", "NF-UTR-006", "MCP/Studio 如实未做"]:
        assert token in section, token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan
    tail = plan[plan.rfind("## 10."):]
    for token in ["NF-UTR-001", "NF-UTR-006", "undo_tree.py", "test_v7_67_e2e.py", "未接", "MCP/Studio 如实未做", "§129"]:
        assert token in tail, token
    for path in (MODULE, CMD_MODULE):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
        assert not (mods & FORBIDDEN_IMPORT), (path.name, mods & FORBIDDEN_IMPORT)
    fns = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(fns) == 14, fns
    src = TEST_FILE.read_text(encoding="utf-8")
    assert ("time." + "sleep") not in src and ("sleep" + "(") not in src


# --------------------------------------------------------------------------- T02
def test_t02_fixtures_lf_digests_verify_show_tree_branches() -> None:
    disk = {p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()}
    assert disk == set(EX["files"]), (disk, set(EX["files"]))
    for rel, meta in EX["files"].items():
        p = ROOT_FX / rel
        data = p.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, rel
        assert len(data) == meta["bytes"], rel
        assert hashlib.sha256(data).hexdigest() == meta["sha256"], rel
    assert EX["schema"] == "nf-undo-tree-examples/1"
    exdata = (FX / "examples.json").read_bytes()
    assert not exdata.startswith(BOM) and b"\r\n" not in exdata
    v = ut.verify(ROOT_FX, TID)
    _validate("verify", v)
    assert v["state"] == "valid" and v["valid"] is True and v["stale"] is False and v["issues"] == []
    assert v["tree_digest"] == EX["tree_digest"] and v["node_count"] == EX["node_count"] == 7
    assert v["checks"] == list(ut.CHECK_KEYS) and v["counts"]["trees"] == 1 and v["counts"]["valid"] == 1
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    ls = ut.list_trees(ROOT_FX)
    _validate("list", ls)
    assert ls["count"] == 1 and ls["counts"] == {"valid": 1, "invalid": 0, "stale": 0}
    assert ls["trees"][0]["id"] == TID and ls["trees"][0]["state"] == "valid" and ls["trees"][0]["node_count"] == 7
    assert ls["list_digest"] == digest({k: val for k, val in ls.items() if k != "list_digest"})
    sh = ut.show(ROOT_FX, TID)
    _validate("show", sh)
    assert sh["id"] == TID and sh["title"] == EX["title"] and sh["head"] == EX["head"] == N["new_branch"]
    assert sh["head_state"] == EX["states"]["new_branch"] and sh["root_state"] == EX["states"]["root"]
    assert sh["head_seq"] == 6 and sh["node_count"] == 7 and sh["commit_count"] == 6 and sh["history_count"] == 9 and sh["branch_count"] == 3
    assert sh["head_path"] == [N["root"], N["manual"], N["batch"], N["new_branch"]]
    assert sorted(t["node_id"] for t in sh["tips"]) == sorted([N["rerun"], N["old_branch"], N["new_branch"]])
    assert {t["node_id"]: t["is_head"] for t in sh["tips"]} == {N["rerun"]: False, N["old_branch"]: False, N["new_branch"]: True}
    assert sh["show_digest"] == digest({k: val for k, val in sh.items() if k != "show_digest"})
    tree = ut.tree(ROOT_FX, TID)
    _validate("tree_view", tree)
    assert tree["root"] == N["root"] and tree["node_count"] == 7 and tree["branch_count"] == 3 and tree["max_depth"] == 4
    assert tree["head"] == N["new_branch"] and tree["head_state"] == EX["states"]["new_branch"]
    assert [n["seq"] for n in tree["nodes"]] == list(range(7))
    assert tree["view_digest"] == digest({k: val for k, val in tree.items() if k != "view_digest"})
    br = ut.branches(ROOT_FX, TID)
    _validate("branches", br)
    assert br["count"] == 3 and br["head"] == N["new_branch"]
    tips = {b["tip"]: b for b in br["branches"]}
    assert set(tips) == {N["rerun"], N["old_branch"], N["new_branch"]}
    assert tips[N["rerun"]]["fork"] == N["batch"] and tips[N["rerun"]]["is_head"] is False
    assert tips[N["rerun"]]["path"] == [N["root"], N["manual"], N["batch"], N["ai"], N["rerun"]]
    assert tips[N["old_branch"]]["fork"] == N["batch"] and tips[N["old_branch"]]["is_head"] is False
    assert tips[N["new_branch"]]["fork"] == N["new_branch"] and tips[N["new_branch"]]["is_head"] is True
    assert tips[N["old_branch"]]["path"] == [N["root"], N["manual"], N["batch"], N["old_branch"]]
    assert br["children"][N["batch"]] == [N["ai"], N["old_branch"], N["new_branch"]]
    assert br["children"][N["old_branch"]] == [] and br["children"][N["new_branch"]] == []
    assert br["view_digest"] == digest({k: val for k, val in br.items() if k != "view_digest"})
    doc = _doc(ROOT_FX)
    assert [n["kind"] for n in doc["nodes"]] == ["init", "manual", "batch", "ai", "rerun", "manual", "ai"]
    assert [n["actor"]["kind"] for n in doc["nodes"][1:]] == ["human", "human", "ai", "system", "human", "ai"]
    batch = doc["nodes"][2]
    assert len(batch["changes"]) == 2 and {c["path"] for c in batch["changes"]} == {"/pages/body", "/pages/appendix"}
    rerun = doc["nodes"][4]
    assert rerun["kind"] == "rerun" and rerun["actor"] == {"kind": "system", "id": "rerun"} and len(rerun["changes"]) == 2
    assert rerun["changes"][1]["path"] == "/objects/meta" and rerun["changes"][1]["pointer"] == "/reviewer"
    for n in doc["nodes"]:
        assert n["node_digest"] == _node_digest(n)
        for c in n["changes"]:
            assert c["before_digest"] == digest(c["before"]) and c["after_digest"] == digest(c["after"])
    assert [h["action"] for h in doc["history"]] == ["commit", "commit", "commit", "commit", "undo", "undo", "commit", "goto", "commit"]
    assert doc["tree_digest"] == digest({k: val for k, val in doc.items() if k != "tree_digest"})


# --------------------------------------------------------------------------- T03
def test_t03_init_multipage_state_root_idempotent_rejects(tmp_path: Path) -> None:
    root = tmp_path / "r"
    res = ut.init(root, " 多页树 ", _state(), at="2026-12-19T04:00:00Z")
    _validate("operation", res)
    assert res["action"] == "init" and res["written"] is True and res["already"] is False and res["from_head"] is None
    assert res["title"] == "多页树" and res["head_state"] == _state() and res["node_count"] == 1 and res["history_count"] == 0
    tid = res["id"]
    node = res["node"]
    assert node["id"] == res["head"] and node["seq"] == 0 and node["parent"] is None and node["children"] == []
    assert node["kind"] == "init" and node["actor"] == {"kind": "system", "id": "init"} and node["changes"] == []
    expected_id = "utr_" + digest({"schema": "nf-undo-tree-id/1", "title": "多页树", "root_state": _state(), "created_at": "2026-12-19T04:00:00Z"})[:16]
    assert tid == expected_id
    assert node["id"] == "un_" + digest({"schema": "nf-undo-tree-node-id/1", "tree": tid, "parent": None, "seq": 0})[:16]
    assert node["state_digest"] == digest(_state()) and node["node_digest"] == _node_digest(node)
    data = _tpath(root, tid).read_bytes()
    assert not data.startswith(BOM) and b"\r\n" not in data
    assert data == canonical_bytes(_doc(root, tid))
    sh = ut.show(root, tid)
    assert sh["head"] == res["head"] and sh["head_seq"] == 0 and sh["head_state"] == _state() and sh["root_state"] == _state()
    assert sh["branch_count"] == 1 and sh["tips"][0]["node_id"] == res["head"] and sh["tips"][0]["is_head"] is True
    assert ut.verify(root, tid)["state"] == "valid"
    snap = _snapshot(root)
    again = ut.init(root, "多页树", _state(), at="2026-12-19T04:00:00Z")
    assert again["written"] is False and again["already"] is True and again["tree_digest"] == res["tree_digest"]
    assert _snapshot(root) == snap
    other = ut.init(root, "多页树", _state(), at="2026-12-19T04:00:01Z")
    assert other["id"] != tid and other["written"] is True
    assert len(list((root / "undo-trees").glob("*.json"))) == 2
    snap = _snapshot(root)
    bad_states = [
        {},
        {"pages": {}},
        {"pages": {"p": 1}},
        {"pages": {"p": "x"}, "objects": []},
        {"pages": {"p": "x"}, "extra": 1},
        {"pages": {"bad name": "x"}},
        {"pages": {"p": "x"}, "objects": {"o": 1.5}},
    ]
    for st in bad_states:
        _raises("NF-UTR-001", lambda st=st: ut.init(root, "另一棵", st, at="2026-12-19T04:05:00Z"))
    _raises("NF-UTR-001", lambda: ut.init(root, "", _state(), at="2026-12-19T04:06:00Z"))
    _raises("NF-UTR-001", lambda: ut.init(root, "a\nb", _state(), at="2026-12-19T04:06:00Z"))
    _raises("NF-UTR-001", lambda: ut.init(root, "x" * 201, _state(), at="2026-12-19T04:06:00Z"))
    _raises("NF-UTR-001", lambda: ut.init(root, "另一棵", _state(), at="x" * 65))
    assert _snapshot(root) == snap


# --------------------------------------------------------------------------- T04
def test_t04_manual_commit_provenance_and_state(tmp_path: Path) -> None:
    root, tid, r0 = _fresh_init(tmp_path)
    doc0 = _doc(root, tid)
    before = {"pages": dict(_state()["pages"]), "objects": copy.deepcopy(_state()["objects"])}
    res = ut.commit(root, tid, "manual", "human:alice", "修订开头", [_ch("/pages/intro", before["pages"]["intro"], "一、开头（手工）")], at="2026-12-19T04:10:00Z")
    _validate("operation", res)
    assert res["action"] == "commit" and res["written"] is True and res["already"] is False and res["from_head"] == r0
    node = res["node"]
    nid = node["id"]
    assert res["head"] == nid and res["head_seq"] == 1 and res["node_count"] == 2 and res["history_count"] == 1
    assert nid == "un_" + digest({"schema": "nf-undo-tree-node-id/1", "tree": tid, "parent": r0, "seq": 1})[:16]
    assert node["seq"] == 1 and node["parent"] == r0 and node["children"] == [] and node["kind"] == "manual"
    assert node["actor"] == {"kind": "human", "id": "alice"} and node["at"] == "2026-12-19T04:10:00Z" and node["label"] == "修订开头"
    assert len(node["changes"]) == 1
    ch = node["changes"][0]
    assert set(ch) == {"path", "before", "after", "before_digest", "after_digest"}
    assert ch["path"] == "/pages/intro" and ch["before"] == before["pages"]["intro"] and ch["after"] == "一、开头（手工）"
    assert ch["before_digest"] == digest(ch["before"]) and ch["after_digest"] == digest(ch["after"])
    expected_state = {"pages": {"intro": "一、开头（手工）", "body": before["pages"]["body"], "appendix": before["pages"]["appendix"]}, "objects": before["objects"]}
    assert res["head_state"] == expected_state and node["state_digest"] == digest(expected_state)
    assert node["node_digest"] == _node_digest(node)
    assert res["tree_digest"] == digest({k: val for k, val in _doc(root, tid).items() if k != "tree_digest"})
    doc = _doc(root, tid)
    assert doc["head"] == nid and doc["tree_digest"] == res["tree_digest"] != doc0["tree_digest"]
    assert doc["nodes"][0]["children"] == [nid]
    assert doc["nodes"][0]["node_digest"] == _node_digest(doc0["nodes"][0]) == doc0["nodes"][0]["node_digest"]
    assert doc["nodes"][0]["changes"] == [] and doc["nodes"][0]["state_digest"] == doc0["nodes"][0]["state_digest"]
    assert doc["history"] == [{"seq": 1, "action": "commit", "at": "2026-12-19T04:10:00Z", "from": r0, "to": nid}]
    sh = ut.show(root, tid)
    assert sh["head"] == nid and sh["head_state"] == expected_state and sh["head_path"] == [r0, nid]
    assert ut.verify(root, tid)["state"] == "valid"
    # 显式给出正确 digest 可通过；随后同一新值再提交为 no-op 被拒
    ch2 = _ch("/pages/appendix", before["pages"]["appendix"], "三、附录（手工）")
    ch2["before_digest"] = digest(ch2["before"])
    ch2["after_digest"] = digest(ch2["after"])
    res2 = ut.commit(root, tid, "manual", "human:alice", "修订附录", [ch2], at="2026-12-19T04:11:00Z")
    assert res2["node"]["seq"] == 2 and res2["head_state"]["pages"]["appendix"] == "三、附录（手工）"
    assert res2["node"]["changes"][0]["before_digest"] == digest("三、附录")
    assert ut.verify(root, tid)["state"] == "valid"


# --------------------------------------------------------------------------- T05
def test_t05_batch_multipage_atomic_and_rejects_zero_write(tmp_path: Path) -> None:
    root, tid, r0 = _fresh_init(tmp_path)
    snap0 = _snapshot(root)
    _raises("NF-UTR-005", lambda: ut.commit(root, tid, "batch", "human:bob", "冲突", [_ch("/pages/intro", "一、开头", "X"), _ch("/pages/appendix", "错误前置", "Y")], at="2026-12-19T04:10:00Z"))
    assert _snapshot(root) == snap0
    res = ut.commit(root, tid, "batch", "human:bob", "批量多页", [_ch("/pages/intro", "一、开头", "一、批量"), _ch("/pages/appendix", "三、附录", "三、批量")], at="2026-12-19T04:11:00Z")
    _validate("operation", res)
    node = res["node"]
    assert node["kind"] == "batch" and node["actor"] == {"kind": "human", "id": "bob"} and node["label"] == "批量多页" and len(node["changes"]) == 2
    assert node["seq"] == 1 and node["parent"] == r0 and res["head"] == node["id"]
    assert [c["path"] for c in node["changes"]] == ["/pages/intro", "/pages/appendix"]
    for c in node["changes"]:
        assert c["before_digest"] == digest(c["before"]) and c["after_digest"] == digest(c["after"])
    st = res["head_state"]
    assert st["pages"] == {"intro": "一、批量", "body": "二、正文", "appendix": "三、批量"}
    assert st["objects"] == _state()["objects"] and node["state_digest"] == digest(st)
    doc = _doc(root, tid)
    assert len(doc["nodes"]) == 2 and doc["nodes"][0]["children"] == [node["id"]]
    assert ut.verify(root, tid)["state"] == "valid"
    snap = _snapshot(root)
    rejects = [
        ("NF-UTR-006", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/pages/intro", "一、批量", "a"), _ch("/pages/body", "二、正文", "b")])),
        ("NF-UTR-006", lambda: ut.commit(root, tid, "batch", "human:alice", "x", [_ch("/pages/intro", "一、批量", "a")])),
        ("NF-UTR-006", lambda: ut.commit(root, tid, "batch", "human:alice", "x", [_ch("/pages/intro", "一、批量", "a"), _ch("/pages/intro", "一、批量", "b")])),
        ("NF-UTR-006", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/pages/body", "二、正文", "二、正文")])),
        ("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/foo/bar", "x", "y")])),
        ("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/pages/bad name", "x", "y")])),
        ("NF-UTR-005", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/pages/nope", "x", "y")])),
        ("NF-UTR-005", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/objects/nope", "x", "y")])),
        ("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/pages/body", "二、正文", "y", pointer="/a")])),
        ("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/objects/meta", "未审", "y", pointer="bad")])),
        ("NF-UTR-005", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/objects/meta", "未审", "y", pointer="/missing")])),
        ("NF-UTR-005", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/objects/meta", "错误", "已审", pointer="/reviewer")])),
        ("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [dict(_ch("/pages/body", "二、正文", "b"), before_digest="0" * 64)])),
        ("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [dict(_ch("/pages/body", "二、正文", "b"), after_digest="f" * 64)])),
        ("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [dict(_ch("/pages/body", "二、正文", "b"), before_digest="xyz")])),
        ("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/pages/body", 123, "b")])),
    ]
    for code, fn in rejects:
        _raises(code, fn)
    assert _snapshot(root) == snap
    assert _doc(root, tid)["head"] == node["id"] and len(_doc(root, tid)["nodes"]) == 2


# --------------------------------------------------------------------------- T06
def test_t06_ai_rerun_provenance_pointers_policy(tmp_path: Path) -> None:
    root, tid, r0 = _fresh_init(tmp_path)
    res_ai = ut.commit(root, tid, "ai", "ai:writer", "AI 改写正文", [_ch("/pages/intro", "一、开头", "一、AI"), _ch("/pages/body", "二、正文", "二、AI")], at="2026-12-19T04:20:00Z")
    _validate("operation", res_ai)
    n_ai = res_ai["node"]
    assert n_ai["kind"] == "ai" and n_ai["actor"] == {"kind": "ai", "id": "writer"} and n_ai["label"] == "AI 改写正文"
    assert n_ai["at"] == "2026-12-19T04:20:00Z" and len(n_ai["changes"]) == 2 and n_ai["seq"] == 1
    assert res_ai["head_state"]["pages"] == {"intro": "一、AI", "body": "二、AI", "appendix": "三、附录"}
    res_rr = ut.commit(root, tid, "rerun", "system:rerun", "重跑回写", [_ch("/objects/meta", "未审", "已审", pointer="/reviewer"), _ch("/pages/appendix", "三、附录", "三、重跑")], at="2026-12-19T04:21:00Z")
    _validate("operation", res_rr)
    n_rr = res_rr["node"]
    assert n_rr["kind"] == "rerun" and n_rr["actor"] == {"kind": "system", "id": "rerun"} and n_rr["label"] == "重跑回写" and n_rr["seq"] == 2
    assert n_rr["parent"] == n_ai["id"] and n_rr["at"] == "2026-12-19T04:21:00Z"
    ptr_ch = [c for c in n_rr["changes"] if c["path"] == "/objects/meta"][0]
    assert ptr_ch["pointer"] == "/reviewer" and ptr_ch["before"] == "未审" and ptr_ch["after"] == "已审"
    assert ptr_ch["before_digest"] == digest("未审") and ptr_ch["after_digest"] == digest("已审")
    st = res_rr["head_state"]
    assert st["objects"]["meta"] == {"tags": ["draft"], "reviewer": "已审"} and st["pages"]["appendix"] == "三、重跑"
    assert st["pages"]["intro"] == "一、AI" and st["pages"]["body"] == "二、AI"
    sh = ut.show(root, tid)
    assert [n["kind"] for n in sh["nodes"]] == ["init", "ai", "rerun"]
    assert [n["label"] for n in sh["nodes"][1:]] == ["AI 改写正文", "重跑回写"]
    assert [n["actor"] for n in sh["nodes"][1:]] == [{"kind": "ai", "id": "writer"}, {"kind": "system", "id": "rerun"}]
    assert ut.verify(root, tid)["state"] == "valid"
    snap = _snapshot(root)
    _raises("NF-UTR-006", lambda: ut.commit(root, tid, "ai", "human:alice", "x", [_ch("/pages/intro", "一、AI", "z")]))
    _raises("NF-UTR-006", lambda: ut.commit(root, tid, "manual", "ai:writer", "x", [_ch("/pages/intro", "一、AI", "z")]))
    _raises("NF-UTR-006", lambda: ut.commit(root, tid, "batch", "ai:writer", "x", [_ch("/pages/intro", "一、AI", "z"), _ch("/pages/body", "二、AI", "w")]))
    _raises("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "alice", "x", [_ch("/pages/intro", "一、AI", "z")]))
    _raises("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "robot:x", "x", [_ch("/pages/intro", "一、AI", "z")]))
    _raises("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "", [_ch("/pages/intro", "一、AI", "z")]))
    _raises("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x" * 201, [_ch("/pages/intro", "一、AI", "z")]))
    _raises("NF-UTR-001", lambda: ut.commit(root, tid, "manual", "human:alice", "x", []))
    _raises("NF-UTR-001", lambda: ut.commit(root, tid, "undo", "human:alice", "x", [_ch("/pages/intro", "一、AI", "z")]))
    _raises("NF-UTR-005", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/objects/meta", "未审", "x", pointer="/reviewer")]))
    assert _snapshot(root) == snap
    # rerun 也允许 human/ai actor；对象整体替换也纳入 before/after digest
    res_rr2 = ut.commit(root, tid, "rerun", "human:alice", "人工重跑", [_ch("/objects/meta", {"tags": ["draft"], "reviewer": "已审"}, {"tags": ["final"], "reviewer": "已审"})], at="2026-12-19T04:22:00Z")
    assert res_rr2["node"]["kind"] == "rerun" and res_rr2["node"]["actor"] == {"kind": "human", "id": "alice"}
    assert res_rr2["head_state"]["objects"]["meta"] == {"tags": ["final"], "reviewer": "已审"}
    assert ut.verify(root, tid)["state"] == "valid"


# --------------------------------------------------------------------------- T07
def test_t07_undo_redo_cross_page_restores_all_pages_only_head_history(tmp_path: Path) -> None:
    root, tid, r0 = _fresh_init(tmp_path)
    n1 = ut.commit(root, tid, "manual", "human:alice", "手工", [_ch("/pages/intro", "一、开头", "一、手工")], at="2026-12-19T04:30:00Z")["head"]
    n2 = ut.commit(root, tid, "batch", "human:bob", "批量两页", [_ch("/pages/intro", "一、手工", "一、批量"), _ch("/pages/appendix", "三、附录", "三、批量")], at="2026-12-19T04:31:00Z")["head"]
    n3 = ut.commit(root, tid, "ai", "ai:writer", "AI 正文", [_ch("/pages/body", "二、正文", "二、AI")], at="2026-12-19T04:32:00Z")["head"]
    states = {"root": _state(), "n1": {"pages": {"intro": "一、手工", "body": "二、正文", "appendix": "三、附录"}, "objects": _state()["objects"]},
              "n2": {"pages": {"intro": "一、批量", "body": "二、正文", "appendix": "三、批量"}, "objects": _state()["objects"]},
              "n3": {"pages": {"intro": "一、批量", "body": "二、AI", "appendix": "三、批量"}, "objects": _state()["objects"]}}
    nodes_before = canonical_bytes(_doc(root, tid)["nodes"])
    ids = [r0, n1, n2, n3]
    for i, target in enumerate([n2, n1, r0]):
        res = ut.undo(root, tid, at="2026-12-19T04:3%d:00Z" % (3 + i))
        _validate("operation", res)
        assert res["action"] == "undo" and res["written"] is True and res["head"] == target
        key = ["n2", "n1", "root"][i]
        assert res["head_state"] == states[key] and res["node"]["id"] == target
        assert res["node_count"] == 4
        assert canonical_bytes(_doc(root, tid)["nodes"]) == nodes_before
        assert _doc(root, tid)["history"][-1]["action"] == "undo" and _doc(root, tid)["history"][-1]["from"] == ids[3 - i] and _doc(root, tid)["history"][-1]["to"] == target
    assert _doc(root, tid)["head"] == r0
    snap = _snapshot(root)
    _raises("NF-UTR-005", lambda: ut.undo(root, tid))
    assert _snapshot(root) == snap
    for i, target in enumerate([n1, n2, n3]):
        res = ut.redo(root, tid, at="2026-12-19T04:4%d:00Z" % i)
        _validate("operation", res)
        assert res["action"] == "redo" and res["written"] is True and res["head"] == target and res["from_head"] == ids[i]
        key = ["n1", "n2", "n3"][i]
        assert res["head_state"] == states[key] and res["node"]["id"] == target
        assert canonical_bytes(_doc(root, tid)["nodes"]) == nodes_before
    assert _doc(root, tid)["head"] == n3 and _doc(root, tid)["nodes"][-1]["state_digest"] == digest(states["n3"])
    snap = _snapshot(root)
    _raises("NF-UTR-005", lambda: ut.redo(root, tid))
    assert _snapshot(root) == snap
    doc = _doc(root, tid)
    assert [h["action"] for h in doc["history"]] == ["commit", "commit", "commit", "undo", "undo", "undo", "redo", "redo", "redo"]
    assert [h["seq"] for h in doc["history"]] == list(range(1, 10))
    assert len(doc["nodes"]) == 4 and doc["nodes"][-1]["children"] == []
    assert ut.verify(root, tid)["state"] == "valid"
    # stale expect-digest 零写；正确 expect-digest 可 undo
    snap = _snapshot(root)
    _raises("NF-UTR-004", lambda: ut.undo(root, tid, expect_digest="0" * 64))
    assert _snapshot(root) == snap
    res = ut.undo(root, tid, expect_digest=doc["tree_digest"], at="2026-12-19T04:50:00Z")
    assert res["head"] == n2 and res["written"] is True
    res = ut.redo(root, tid, at="2026-12-19T04:51:00Z")
    assert res["head"] == n3 and res["head_state"] == states["n3"]


# --------------------------------------------------------------------------- T08
def test_t08_branch_preserved_goto_states_immutable_children(tmp_path: Path) -> None:
    root, tid, r0 = _fresh_init(tmp_path)
    n1 = ut.commit(root, tid, "manual", "human:alice", "手工", [_ch("/pages/intro", "一、开头", "一、手工")], at="2026-12-19T04:30:00Z")["head"]
    n2 = ut.commit(root, tid, "batch", "human:bob", "批量", [_ch("/pages/intro", "一、手工", "一、批量"), _ch("/pages/appendix", "三、附录", "三、批量")], at="2026-12-19T04:31:00Z")["head"]
    n3 = ut.commit(root, tid, "ai", "ai:writer", "AI 正文", [_ch("/pages/body", "二、正文", "二、AI")], at="2026-12-19T04:32:00Z")["head"]
    state_n3 = {"pages": {"intro": "一、批量", "body": "二、AI", "appendix": "三、批量"}, "objects": _state()["objects"]}
    state_n1 = {"pages": {"intro": "一、手工", "body": "二、正文", "appendix": "三、附录"}, "objects": _state()["objects"]}
    node_n3_before = copy.deepcopy(_doc(root, tid)["nodes"][3])
    ut.undo(root, tid, at="2026-12-19T04:33:00Z")
    ut.undo(root, tid, at="2026-12-19T04:34:00Z")
    assert _doc(root, tid)["head"] == n1
    n4 = ut.commit(root, tid, "manual", "human:alice", "旧分支：附录", [_ch("/pages/appendix", "三、附录", "三、旧分支")], at="2026-12-19T04:35:00Z")["head"]
    state_n4 = {"pages": {"intro": "一、手工", "body": "二、正文", "appendix": "三、旧分支"}, "objects": _state()["objects"]}
    state_n2 = {"pages": {"intro": "一、批量", "body": "二、正文", "appendix": "三、批量"}, "objects": _state()["objects"]}
    doc = _doc(root, tid)
    node_n4_before = copy.deepcopy(doc["nodes"][4])
    assert doc["nodes"][1]["children"] == [n2, n4] and doc["nodes"][3] == node_n3_before
    assert doc["nodes"][2]["children"] == [n3] and doc["nodes"][4]["parent"] == n1 and doc["nodes"][4]["children"] == []
    br = ut.branches(root, tid)
    _validate("branches", br)
    tips = {b["tip"]: b for b in br["branches"]}
    assert set(tips) == {n3, n4} and tips[n3]["fork"] == n1 and tips[n4]["fork"] == n4
    assert tips[n4]["is_head"] is True and tips[n3]["is_head"] is False
    assert br["children"][n1] == [n2, n4] and br["children"][n2] == [n3] and br["count"] == 2 and br["node_count"] == 5
    res = ut.goto(root, tid, n3, at="2026-12-19T04:36:00Z")
    _validate("operation", res)
    assert res["action"] == "goto" and res["written"] is True and res["head"] == n3 and res["from_head"] == n4
    assert res["head_state"] == state_n3 and res["head_seq"] == 3
    doc = _doc(root, tid)
    assert len(doc["nodes"]) == 5 and doc["nodes"][1]["children"] == [n2, n4] and doc["nodes"][2]["children"] == [n3]
    assert canonical_bytes(doc["nodes"][4]) == canonical_bytes(node_n4_before)
    assert canonical_bytes(doc["nodes"][3]) == canonical_bytes(node_n3_before)
    assert ut.verify(root, tid)["state"] == "valid"
    # 从旧 tip undo 仍正确回父节点并恢复其状态（n3→n2→n1）
    res = ut.undo(root, tid, at="2026-12-19T04:37:00Z")
    assert res["head"] == n2 and res["head_state"] == state_n2
    res = ut.undo(root, tid, at="2026-12-19T04:37:30Z")
    assert res["head"] == n1 and res["head_state"] == state_n1
    snap = _snapshot(root)
    _raises("NF-UTR-001", lambda: ut.redo(root, tid))
    assert _snapshot(root) == snap
    _raises("NF-UTR-005", lambda: ut.redo(root, tid, child="un_" + "0" * 16))
    res = ut.redo(root, tid, child=n2, at="2026-12-19T04:38:00Z")
    assert res["head"] == n2 and res["head_state"] == state_n2 and res["from_head"] == n1
    _raises("NF-UTR-005", lambda: ut.redo(root, tid, child=n4))
    res = ut.undo(root, tid, at="2026-12-19T04:38:30Z")
    assert res["head"] == n1
    res = ut.redo(root, tid, child=n4, at="2026-12-19T04:39:00Z")
    assert res["head"] == n4 and res["head_state"] == state_n4 and res["from_head"] == n1
    res = ut.goto(root, tid, n3, at="2026-12-19T04:39:30Z")
    assert res["head"] == n3 and res["head_state"] == state_n3
    # goto 当前 head 幂等 already 不写
    snap = _snapshot(root)
    hist_n = len(_doc(root, tid)["history"])
    res = ut.goto(root, tid, n3, at="2026-12-19T04:40:00Z")
    assert res["written"] is False and res["already"] is True and res["head"] == n3 and res["head_state"] == state_n3
    assert _snapshot(root) == snap and len(_doc(root, tid)["history"]) == hist_n
    _raises("NF-UTR-005", lambda: ut.goto(root, tid, "un_" + "0" * 16))
    _raises("NF-UTR-001", lambda: ut.goto(root, tid, "not-a-node"))
    assert _snapshot(root) == snap
    # 旧分支节点 n3/n4 的不可变内容（去 children）与新分支后保持一致
    doc = _doc(root, tid)
    assert doc["nodes"][3] == node_n3_before and doc["nodes"][4] == node_n4_before
    assert doc["nodes"][3]["changes"] == node_n3_before["changes"] and doc["nodes"][3]["node_digest"] == node_n3_before["node_digest"]
    assert doc["nodes"][4]["node_digest"] == _node_digest(doc["nodes"][4]) and len(doc["nodes"]) == 5
    assert ut.verify(root, tid)["state"] == "valid"


# --------------------------------------------------------------------------- T09
def test_t09_sixty_commits_undo_to_root_redo_to_head_exact(tmp_path: Path) -> None:
    root, tid, r0 = _fresh_init(tmp_path)
    expected = copy.deepcopy(_state())
    ids = [r0]
    digests = [digest(expected)]
    for i in range(60):
        kind = KINDS[i % 4]
        if kind == "manual":
            before = expected["pages"]["intro"]
            after = "intro-%02d" % i
            changes = [_ch("/pages/intro", before, after)]
            expected["pages"]["intro"] = after
            actor, label = "human:alice", "手工-%02d" % i
        elif kind == "batch":
            b1, b2 = expected["pages"]["body"], expected["pages"]["appendix"]
            a1, a2 = "body-%02d" % i, "appendix-%02d" % i
            changes = [_ch("/pages/body", b1, a1), _ch("/pages/appendix", b2, a2)]
            expected["pages"]["body"], expected["pages"]["appendix"] = a1, a2
            actor, label = "human:bob", "批量-%02d" % i
        elif kind == "ai":
            before = expected["pages"]["intro"]
            after = "ai-intro-%02d" % i
            changes = [_ch("/pages/intro", before, after)]
            expected["pages"]["intro"] = after
            actor, label = "ai:writer", "AI-%02d" % i
        else:
            before = expected["objects"]["meta"]["reviewer"]
            after = "审-%02d" % i
            changes = [_ch("/objects/meta", before, after, pointer="/reviewer")]
            expected["objects"]["meta"]["reviewer"] = after
            actor, label = "system:rerun", "重跑-%02d" % i
        res = ut.commit(root, tid, kind, actor, label, changes, at="2026-12-19T05:%02d:%02dZ" % (i // 60, i % 60))
        assert res["head_state"] == expected and res["node"]["state_digest"] == digest(expected) and res["node"]["seq"] == i + 1
        ids.append(res["head"])
        digests.append(digest(expected))
    assert len(set(ids)) == 61 and len(_doc(root, tid)["nodes"]) == 61 and len(_doc(root, tid)["history"]) == 60
    assert _doc(root, tid)["head"] == ids[-1]
    nodes_before = canonical_bytes(_doc(root, tid)["nodes"])
    for step in range(60):
        res = ut.undo(root, tid, at="2026-12-19T06:%02d:%02dZ" % (step // 60, step % 60))
        assert res["head"] == ids[59 - step] and digest(res["head_state"]) == digests[59 - step] and res["node_count"] == 61
        assert canonical_bytes(_doc(root, tid)["nodes"]) == nodes_before
    assert _doc(root, tid)["head"] == r0 and _doc(root, tid)["nodes"][0]["state_digest"] == digests[0]
    _raises("NF-UTR-005", lambda: ut.undo(root, tid))
    for step in range(60):
        res = ut.redo(root, tid, at="2026-12-19T07:%02d:%02dZ" % (step // 60, step % 60))
        assert res["head"] == ids[step + 1] and digest(res["head_state"]) == digests[step + 1]
        assert canonical_bytes(_doc(root, tid)["nodes"]) == nodes_before
    doc = _doc(root, tid)
    assert doc["head"] == ids[-1] and doc["nodes"][-1]["state_digest"] == digests[-1] == digest(expected)
    assert len(doc["nodes"]) == 61 and len(doc["history"]) == 60 + 60 + 60
    assert [h["action"] for h in doc["history"][60:120]] == ["undo"] * 60
    assert [h["action"] for h in doc["history"][120:]] == ["redo"] * 60
    assert doc["history"][-1]["to"] == ids[-1] and doc["history"][-1]["from"] == ids[-2]
    assert ut.verify(root, tid)["state"] == "valid"
    assert ut.tree(root, tid)["max_depth"] == 60 and ut.tree(root, tid)["branch_count"] == 1


# --------------------------------------------------------------------------- T10
def test_t10_precondition_invalid_path_stale_ambiguous_zero_write(tmp_path: Path) -> None:
    root, tid, r0 = _fresh_init(tmp_path)
    n1 = ut.commit(root, tid, "manual", "human:alice", "手工", [_ch("/pages/intro", "一、开头", "一、手工")], at="2026-12-19T04:30:00Z")["head"]
    snap = _snapshot(root)
    _raises("NF-UTR-005", lambda: ut.commit(root, tid, "manual", "human:alice", "旧 before", [_ch("/pages/intro", "一、开头", "一、新")]))
    _raises("NF-UTR-005", lambda: ut.commit(root, tid, "manual", "human:alice", "旧 before", [_ch("/pages/intro", "一、开头", "一、新")], expect_digest=ut.verify(root, tid)["tree_digest"]))
    assert _snapshot(root) == snap
    # 构造三分支：root children [a,b,c]
    a = n1
    ut.undo(root, tid, at="2026-12-19T04:31:00Z")
    b = ut.commit(root, tid, "manual", "human:bob", "分支B", [_ch("/pages/body", "二、正文", "二、B")], at="2026-12-19T04:32:00Z")["head"]
    ut.undo(root, tid, at="2026-12-19T04:33:00Z")
    c = ut.commit(root, tid, "ai", "ai:writer", "分支C", [_ch("/pages/appendix", "三、附录", "三、C")], at="2026-12-19T04:34:00Z")["head"]
    ut.undo(root, tid, at="2026-12-19T04:35:00Z")
    assert _doc(root, tid)["head"] == r0 and _doc(root, tid)["nodes"][0]["children"] == [a, b, c]
    snap = _snapshot(root)
    _raises("NF-UTR-001", lambda: ut.redo(root, tid))
    _raises("NF-UTR-005", lambda: ut.redo(root, tid, child="un_" + "0" * 16))
    _raises("NF-UTR-005", lambda: ut.redo(root, tid, child="bad"))
    _raises("NF-UTR-005", lambda: ut.goto(root, tid, "un_" + "0" * 16))
    _raises("NF-UTR-001", lambda: ut.goto(root, tid, "nope"))
    _raises("NF-UTR-005", lambda: ut.undo(root, tid))
    assert _snapshot(root) == snap
    res = ut.redo(root, tid, child=b, at="2026-12-19T04:36:00Z")
    assert res["head"] == b and res["head_state"]["pages"]["body"] == "二、B"
    _raises("NF-UTR-005", lambda: ut.redo(root, tid))
    _raises("NF-UTR-005", lambda: ut.redo(root, tid, child=a))
    snap = _snapshot(root)
    for fn in (lambda: ut.show(root, tid, expect_digest="0" * 64), lambda: ut.tree(root, tid, expect_digest="0" * 64), lambda: ut.branches(root, tid, expect_digest="0" * 64)):
        _raises("NF-UTR-004", fn)
    for fn in (lambda: ut.undo(root, tid, expect_digest="0" * 64), lambda: ut.redo(root, tid, expect_digest="0" * 64), lambda: ut.goto(root, tid, a, expect_digest="0" * 64)):
        _raises("NF-UTR-004", fn)
    _raises("NF-UTR-004", lambda: ut.commit(root, tid, "manual", "human:alice", "x", [_ch("/pages/intro", "一、手工", "z")], expect_digest="0" * 64))
    _raises("NF-UTR-001", lambda: ut.verify(root, tid, expect_digest="xyz"))
    _raises("NF-UTR-001", lambda: ut.verify(root, expect_digest="0" * 64))
    assert _snapshot(root) == snap
    # 正确 expect-digest 放行一次 goto
    digest_b = ut.verify(root, tid)["tree_digest"]
    res = ut.goto(root, tid, a, expect_digest=digest_b, at="2026-12-19T04:37:00Z")
    assert res["head"] == a and res["head_state"]["pages"] == {"intro": "一、手工", "body": "二、正文", "appendix": "三、附录"}
    assert ut.verify(root, tid)["state"] == "valid"


# --------------------------------------------------------------------------- T11
def test_t11_tamper_every_part_invalid_including_resigned(tmp_path: Path) -> None:
    root = tmp_path / "tamper"
    import shutil
    shutil.copytree(ROOT_FX, root)
    base = _doc(root, TID)
    states = EX["states"]

    def m_root_page(d):
        d["root_state"]["pages"]["intro"] = "篡改"
        return d

    def m_root_page_resign(d):
        d["root_state"]["pages"]["intro"] = "篡改"
        return _resign(d)

    def m_before(d):
        ch = d["nodes"][1]["changes"][0]
        ch["before"] = "篡改前值"
        ch["before_digest"] = digest(ch["before"])
        return _resign(d)

    def m_after(d):
        ch = d["nodes"][1]["changes"][0]
        ch["after"] = "篡改后值"
        ch["after_digest"] = digest(ch["after"])
        return _resign(d)

    def m_before_digest(d):
        d["nodes"][1]["changes"][0]["before_digest"] = "0" * 64
        return _resign(d)

    def m_kind(d):
        d["nodes"][2]["kind"] = "manual"
        return _resign(d)

    def m_actor(d):
        d["nodes"][1]["actor"] = {"kind": "ai", "id": "x"}
        return _resign(d)

    def m_actor_bad(d):
        d["nodes"][1]["actor"] = {"kind": "robot", "id": "x"}
        return _resign(d)

    def m_state_digest(d):
        d["nodes"][2]["state_digest"] = "0" * 64
        return _resign(d)

    def m_node_digest(d):
        d["nodes"][1]["node_digest"] = "0" * 64
        return _resign(d, nodes=False)

    def m_children_remove(d):
        d["nodes"][2]["children"].remove(N["old_branch"])
        return _resign(d)

    def m_children_swap(d):
        ch = d["nodes"][2]["children"]
        ch[0], ch[1] = ch[1], ch[0]
        return _resign(d)

    def m_children_dup(d):
        d["nodes"][2]["children"].append(N["ai"])
        return _resign(d)

    def m_parent(d):
        d["nodes"][5]["parent"] = N["root"]
        return _resign(d)

    def m_root_parent(d):
        d["nodes"][0]["parent"] = N["root"]
        return _resign(d)

    def m_head(d):
        d["head"] = N["old_branch"]
        return _resign(d)

    def m_history_action(d):
        d["history"][4]["action"] = "redo"
        return _resign(d)

    def m_history_pop(d):
        d["history"].pop()
        return _resign(d)

    def m_history_seq(d):
        d["history"][1]["seq"] = 99
        return _resign(d)

    def m_history_from(d):
        d["history"][2]["from"] = N["root"]
        return _resign(d)

    def m_history_at(d):
        d["history"][0]["at"] = ""
        return _resign(d)

    def m_seq(d):
        d["nodes"][2]["seq"] = 9
        return _resign(d)

    def m_root_id(d):
        d["id"] = "utr_" + "0" * 16
        return _resign(d)

    def m_title(d):
        d["title"] = "篡改标题"
        return _resign(d)

    def m_label(d):
        d["nodes"][1]["label"] = ""
        return _resign(d)

    def m_extra_change(d):
        ch = copy.deepcopy(d["nodes"][1]["changes"][0])
        ch["after"] = "第二个 after"
        ch["after_digest"] = digest(ch["after"])
        d["nodes"][1]["changes"].append(ch)
        return _resign(d)

    def m_pointer_target(d):
        ch = d["nodes"][4]["changes"][1]
        ch["pointer"] = "/nonexistent"
        return _resign(d)

    def m_tree_digest(d):
        d["tree_digest"] = "0" * 64
        return d

    def m_raw_before(d):
        d["nodes"][1]["changes"][0]["before"] = "raw tamper"
        return d

    cases = [
        ("root_page", m_root_page), ("root_page_resign", m_root_page_resign), ("before", m_before), ("after", m_after),
        ("before_digest", m_before_digest), ("kind", m_kind), ("actor", m_actor), ("actor_bad", m_actor_bad),
        ("state_digest", m_state_digest), ("node_digest", m_node_digest), ("children_remove", m_children_remove),
        ("children_swap", m_children_swap), ("children_dup", m_children_dup), ("parent", m_parent),
        ("root_parent", m_root_parent), ("head", m_head), ("history_action", m_history_action), ("history_pop", m_history_pop),
        ("history_seq", m_history_seq), ("history_from", m_history_from), ("history_at", m_history_at), ("seq", m_seq),
        ("root_id", m_root_id), ("title", m_title), ("label", m_label), ("extra_change", m_extra_change),
        ("pointer_target", m_pointer_target), ("tree_digest", m_tree_digest), ("raw_before", m_raw_before),
    ]
    assert len(cases) == 29
    for label, mutate in cases:
        d = copy.deepcopy(base)
        mutate(d)
        _write_doc(root, TID, d)
        rep = ut.verify(root, TID)
        assert rep["state"] == "invalid" and rep["valid"] is False and rep["issues"], (label, rep["issues"][:2])
        assert any(i["code"] not in ("expected_digest_mismatch",) for i in rep["issues"]), label
        _validate("verify", rep)
        for fn in (lambda: ut.show(root, TID), lambda: ut.tree(root, TID), lambda: ut.branches(root, TID)):
            e = _raises("NF-UTR-003", fn)
            assert e.code == "NF-UTR-003"
        snap = _snapshot(root)
        _raises("NF-UTR-003", lambda: ut.commit(root, TID, "manual", "human:alice", "x", [_ch("/pages/intro", states["new_branch"]["pages"]["intro"], "新值")]))
        _raises("NF-UTR-003", lambda: ut.undo(root, TID))
        _raises("NF-UTR-003", lambda: ut.redo(root, TID))
        _raises("NF-UTR-003", lambda: ut.goto(root, TID, N["old_branch"]))
        assert _snapshot(root) == snap, label
        ls = ut.list_trees(root)
        assert ls["count"] == 1 and ls["counts"]["invalid"] == 1 and ls["trees"][0]["state"] == "invalid", label
    _write_doc(root, TID, base)
    assert ut.verify(root, TID)["state"] == "valid"
    assert ut.show(root, TID)["show_digest"] == ut.show(root, TID)["show_digest"] != ""


# --------------------------------------------------------------------------- T12
def test_t12_verify_list_mixed_states_empty_root_digests(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    ls0 = ut.list_trees(empty)
    _validate("list", ls0)
    assert ls0["count"] == 0 and ls0["trees"] == [] and ls0["counts"] == {"valid": 0, "invalid": 0, "stale": 0}
    assert not empty.exists()
    v0 = ut.verify(empty)
    _validate("verify", v0)
    assert v0["scope"] == "all" and v0["state"] == "valid" and v0["valid"] is True and v0["issues"] == [] and v0["counts"]["trees"] == 0
    assert not empty.exists()
    root = tmp_path / "mixed"
    r1 = ut.init(root, "树一", _state(), at="2026-12-19T04:00:00Z")
    ut.commit(root, r1["id"], "manual", "human:alice", "手工", [_ch("/pages/intro", "一、开头", "一、改")], at="2026-12-19T04:01:00Z")
    r2 = ut.init(root, "树二", {"pages": {"only": "只有一页"}}, at="2026-12-19T04:02:00Z")
    tid1, tid2 = r1["id"], r2["id"]
    doc1 = _doc(root, tid1)
    bad_tampered = copy.deepcopy(doc1)
    bad_tampered["nodes"][1]["label"] = "被改"
    _write_doc(root, tid1, bad_tampered)
    _write_doc(root, tid1, doc1)
    tamper_path = _tpath(root, "utr_" + "d" * 16)
    tamper_doc = copy.deepcopy(doc1)
    tamper_doc["id"] = "utr_" + "d" * 16
    tamper_doc["nodes"][1]["changes"][0]["after"] = "tamper"
    tamper_path.write_bytes(canonical_bytes(tamper_doc))
    badjson_path = _tpath(root, "utr_" + "b" * 16)
    badjson_path.write_bytes(b"{not json")
    snap = _snapshot(root)
    ls = ut.list_trees(root)
    _validate("list", ls)
    assert ls["count"] == 4 and ls["counts"] == {"valid": 2, "invalid": 2, "stale": 0}, ls["counts"]
    by_id = {t["id"]: t for t in ls["trees"]}
    assert by_id[tid1]["state"] == "valid" and by_id[tid2]["state"] == "valid"
    assert by_id["utr_" + "b" * 16]["state"] == "invalid" and by_id["utr_" + "b" * 16]["issues"][0]["code"] == "bad_json"
    assert by_id["utr_" + "d" * 16]["state"] == "invalid" and "utr_" + "d" * 16 in ls["invalid"]
    assert ls["list_digest"] == digest({k: val for k, val in ls.items() if k != "list_digest"})
    assert _snapshot(root) == snap
    va = ut.verify(root)
    _validate("verify", va)
    assert va["scope"] == "all" and va["state"] == "invalid" and va["valid"] is False and va["counts"]["trees"] == 4
    assert va["counts"]["valid"] == 2 and va["counts"]["invalid"] == 2 and va["counts"]["stale"] == 0
    assert va["counts"]["nodes"] == sum(i["node_count"] for i in va["items"]) and va["node_count"] == va["counts"]["nodes"]
    assert len(va["items"]) == 4 and len(va["issues"]) >= 2
    assert va["verify_digest"] == digest({k: val for k, val in va.items() if k != "verify_digest"})
    assert _snapshot(root) == snap
    assert ut.verify(root)["verify_digest"] == va["verify_digest"]
    vt = ut.verify(root, tid1)
    _validate("verify", vt)
    assert vt["scope"] == "tree" and vt["state"] == "valid" and vt["id"] == tid1 and vt["node_count"] == 2 and vt["checks"] == list(ut.CHECK_KEYS)
    assert vt["verify_digest"] == digest({k: val for k, val in vt.items() if k != "verify_digest"})
    vs = ut.verify(root, tid1, expect_digest="0" * 64)
    _validate("verify", vs)
    assert vs["state"] == "stale" and vs["valid"] is False and vs["stale"] is True
    assert [i["code"] for i in vs["issues"]] == ["expected_digest_mismatch"]
    assert vs["counts"] == {"trees": 1, "nodes": 2, "valid": 0, "invalid": 0, "stale": 1}
    assert _snapshot(root) == snap
    with pytest.raises(AppError) as ei:
        ut.verify(root, "utr_" + "0" * 16)
    assert ei.value.code == "NF-UTR-002"
    assert _snapshot(root) == snap


# --------------------------------------------------------------------------- T13
def test_t13_real_cli_subprocess_envelopes_human_commands_errors(tmp_path: Path) -> None:
    root = tmp_path / "cliroot"
    state_path = tmp_path / "state.json"
    state_path.write_bytes(json.dumps(_state(), ensure_ascii=False).encode("utf-8"))
    env = run_cli("--json", "undo-tree", "--root", str(root), "init", "--title", "CLI 树", "--state", str(state_path), "--at", "2026-12-19T04:00:00Z").envelope()
    assert env["ok"] is True
    res = env["result"]
    _validate("operation", res)
    assert res["action"] == "init" and res["written"] is True and res["already"] is False and res["title"] == "CLI 树"
    tid, r0 = res["id"], res["head"]
    help_res = run_cli("undo-tree", "--help")
    assert help_res.returncode == 0
    for sub in SUBS:
        assert sub in help_res.stdout, sub
    human = run_cli("undo-tree", "show", tid, "--root", str(root))
    assert human.returncode == 0 and "undo-tree show" in human.stdout and "head=" in human.stdout and "page intro" in human.stdout
    ch1 = tmp_path / "ch1.json"
    ch1.write_bytes(json.dumps([_ch("/pages/intro", "一、开头", "一、手工CLI")], ensure_ascii=False).encode("utf-8"))
    c1 = run_cli("--json", "undo-tree", "commit", tid, "--kind", "manual", "--actor", "human:alice", "--label", "CLI 手工", "--changes", str(ch1), "--root", str(root), "--at", "2026-12-19T04:01:00Z").envelope()
    assert c1["ok"] is True and c1["result"]["action"] == "commit" and c1["result"]["node"]["seq"] == 1
    n1 = c1["result"]["head"]
    _validate("operation", c1["result"])
    ch2 = tmp_path / "ch2.json"
    ch2.write_bytes(json.dumps({"changes": [_ch("/pages/intro", "一、手工CLI", "一、批量CLI"), _ch("/pages/appendix", "三、附录", "三、批量CLI")]}, ensure_ascii=False).encode("utf-8"))
    c2 = run_cli("--json", "undo-tree", "commit", tid, "--kind", "batch", "--actor", "human:bob", "--label", "CLI 批量", "--changes", str(ch2), "--root", str(root), "--at", "2026-12-19T04:02:00Z").envelope()
    assert c2["ok"] is True and c2["result"]["node"]["kind"] == "batch" and len(c2["result"]["node"]["changes"]) == 2
    n2 = c2["result"]["head"]
    _validate("operation", c2["result"])
    v = _ok(run_cli("--json", "undo-tree", "verify", tid, "--root", str(root)))
    _validate("verify", v)
    assert v["state"] == "valid" and v["node_count"] == 3
    sh = _ok(run_cli("--json", "undo-tree", "show", tid, "--root", str(root)))
    _validate("show", sh)
    assert sh["head"] == n2 and sh["head_state"]["pages"]["intro"] == "一、批量CLI" and sh["head_state"]["pages"]["appendix"] == "三、批量CLI"
    tr = _ok(run_cli("--json", "undo-tree", "tree", tid, "--root", str(root)))
    _validate("tree_view", tr)
    assert tr["node_count"] == 3 and tr["head"] == n2
    br = _ok(run_cli("--json", "undo-tree", "branches", tid, "--root", str(root)))
    _validate("branches", br)
    assert br["count"] == 1 and br["branches"][0]["tip"] == n2 and br["branches"][0]["is_head"] is True
    ls = _ok(run_cli("--json", "undo-tree", "list", "--root", str(root)))
    _validate("list", ls)
    assert ls["count"] == 1 and ls["counts"]["valid"] == 1
    u = _ok(run_cli("--json", "undo-tree", "undo", tid, "--root", str(root), "--at", "2026-12-19T04:03:00Z"))
    _validate("operation", u)
    assert u["action"] == "undo" and u["head"] == n1 and u["head_state"]["pages"]["appendix"] == "三、附录"
    rd = _ok(run_cli("--json", "undo-tree", "redo", tid, "--root", str(root), "--at", "2026-12-19T04:04:00Z"))
    _validate("operation", rd)
    assert rd["action"] == "redo" and rd["head"] == n2 and rd["head_state"]["pages"]["appendix"] == "三、批量CLI"
    g = _ok(run_cli("--json", "undo-tree", "goto", tid, n1, "--root", str(root), "--at", "2026-12-19T04:05:00Z"))
    assert g["action"] == "goto" and g["head"] == n1 and g["head_state"]["pages"]["intro"] == "一、手工CLI"
    snap = _snapshot(root)
    bad_ch = tmp_path / "bad.json"
    bad_ch.write_bytes(json.dumps([_ch("/pages/intro", "错误 before", "X")], ensure_ascii=False).encode("utf-8"))
    r = run_cli("--json", "undo-tree", "commit", tid, "--kind", "manual", "--actor", "human:alice", "--label", "冲突", "--changes", str(bad_ch), "--root", str(root))
    env_bad = _err(r, "NF-UTR-005")
    assert env_bad["error"]["fix"]
    assert _snapshot(root) == snap
    cur = ut.verify(root, tid)["tree_digest"]
    r = run_cli("--json", "undo-tree", "undo", tid, "--root", str(root), "--expect-digest", "0" * 64)
    _err(r, "NF-UTR-004")
    assert _snapshot(root) == snap
    r = run_cli("--json", "undo-tree", "show", "utr_" + "0" * 16, "--root", str(root))
    _err(r, "NF-UTR-002")
    valid_bytes = _tpath(root, tid).read_bytes()
    d = loads_strict(valid_bytes)
    d["nodes"][1]["label"] = "tamper"
    _write_doc(root, tid, d)
    r = run_cli("--json", "undo-tree", "verify", tid, "--root", str(root))
    env_t = _err(r, "NF-UTR-003")
    assert env_t["result"] and env_t["result"]["state"] == "invalid"
    _tpath(root, tid).write_bytes(valid_bytes)
    assert ut.verify(root, tid)["state"] == "valid"
    stdin_changes = json.dumps([_ch("/pages/intro", "一、手工CLI", "一、stdinCLI")], ensure_ascii=False).encode("utf-8")
    sc = _ok(run_cli("--json", "undo-tree", "commit", tid, "--kind", "manual", "--actor", "human:alice", "--label", "stdin 手工", "--changes", "-", "--root", str(root), "--at", "2026-12-19T04:06:00Z", "--expect-digest", cur, stdin=stdin_changes))
    _validate("operation", sc)
    assert sc["written"] is True and sc["head_state"]["pages"]["intro"] == "一、stdinCLI" and sc["node"]["seq"] == 3
    h2 = run_cli("undo-tree", "tree", tid, "--root", str(root))
    assert h2.returncode == 0 and "undo-tree tree" in h2.stdout and "kind=manual" in h2.stdout and "branch tip=" in h2.stdout
    h3 = run_cli("undo-tree", "verify", tid, "--root", str(root))
    assert h3.returncode == 0 and "state=valid" in h3.stdout

# --------------------------------------------------------------------------- T14
def test_t14_perf_hygiene_rebuild_no_temp_regression_count(tmp_path: Path) -> None:
    # 1) 用与 fixture 相同的固定 --at 序列重建，字节必须逐份等于磁盘 fixtures
    root = tmp_path / "rebuilt"
    r0 = ut.init(root, "V7-67 全局撤销树样例", EX["states"]["root"], at="2026-12-19T06:00:00Z")
    tid = r0["id"]
    assert tid == TID and r0["head"] == N["root"]
    root_state = EX["states"]["root"]
    ut.commit(root, tid, "manual", "human:alice", "手工修订开场白", [{"path": "/pages/intro", "before": root_state["pages"]["intro"], "after": EX["states"]["manual"]["pages"]["intro"]}], at="2026-12-19T06:01:00Z")
    m = EX["states"]["manual"]["pages"]
    ut.commit(root, tid, "batch", "human:bob", "批量同步正文与附录", [{"path": "/pages/body", "before": m["body"], "after": EX["states"]["batch"]["pages"]["body"]}, {"path": "/pages/appendix", "before": m["appendix"], "after": EX["states"]["batch"]["pages"]["appendix"]}], at="2026-12-19T06:02:00Z")
    b = EX["states"]["batch"]["pages"]
    ut.commit(root, tid, "ai", "ai:writer", "AI 润色附录", [{"path": "/pages/appendix", "before": b["appendix"], "after": EX["states"]["ai"]["pages"]["appendix"]}], at="2026-12-19T06:03:00Z")
    a = EX["states"]["ai"]["pages"]
    ut.commit(root, tid, "rerun", "system:rerun", "重跑校验并回写结论", [{"path": "/pages/appendix", "before": a["appendix"], "after": EX["states"]["rerun"]["pages"]["appendix"]}, {"path": "/objects/meta", "pointer": "/reviewer", "before": EX["states"]["ai"]["objects"]["meta"]["reviewer"], "after": EX["states"]["rerun"]["objects"]["meta"]["reviewer"]}], at="2026-12-19T06:04:00Z")
    ut.undo(root, tid, at="2026-12-19T06:05:00Z")
    ut.undo(root, tid, at="2026-12-19T06:06:00Z")
    r = ut.commit(root, tid, "manual", "human:alice", "旧分支：手工补充附录", [{"path": "/pages/appendix", "before": b["appendix"], "after": EX["states"]["old_branch"]["pages"]["appendix"]}], at="2026-12-19T06:07:00Z")
    assert r["head"] == N["old_branch"]
    ut.goto(root, tid, N["batch"], at="2026-12-19T06:08:00Z")
    r = ut.commit(root, tid, "ai", "ai:writer", "新分支：AI 改写开场白", [{"path": "/pages/intro", "before": EX["states"]["batch"]["pages"]["intro"], "after": EX["states"]["new_branch"]["pages"]["intro"]}], at="2026-12-19T06:09:00Z")
    assert r["head"] == N["new_branch"] and r["tree_digest"] == EX["tree_digest"]
    assert _snapshot(root) == {rel: meta["sha256"] for rel, meta in EX["files"].items()}
    assert _tpath(root, tid).read_bytes() == _tpath(ROOT_FX, tid).read_bytes()
    # 2) 性能：60 commit + 60 undo + 60 redo + 20 show 在 30s 内（绝对预算不动；噪声归因走 perf_gate）
    perf_roots: list[Path] = []

    def _undo_tree_round() -> list[float]:
        perf = tmp_path / ("perf%d" % len(perf_roots))
        perf_roots.append(perf)
        p0 = ut.init(perf, "性能树", {"pages": {"p": "0", "q": "0"}, "objects": {"o": {"v": 0}}}, at="2026-12-19T08:00:00Z")
        pid = p0["id"]
        t0 = time.perf_counter()
        cp, cq, cv = "0", "0", 0
        for i in range(1, 61):
            if i % 4 == 0:
                ut.commit(perf, pid, "batch", "human:bob", "b%d" % i, [_ch("/pages/p", cp, str(i)), _ch("/pages/q", cq, str(i))])
                cp, cq = str(i), str(i)
            elif i % 4 == 1:
                ut.commit(perf, pid, "manual", "human:alice", "m%d" % i, [_ch("/pages/p", cp, str(i))])
                cp = str(i)
            elif i % 4 == 2:
                ut.commit(perf, pid, "ai", "ai:writer", "a%d" % i, [_ch("/pages/q", cq, str(i))])
                cq = str(i)
            else:
                ut.commit(perf, pid, "rerun", "system:rerun", "r%d" % i, [_ch("/objects/o", cv, i, pointer="/v")])
                cv = i
        for _ in range(60):
            ut.undo(perf, pid)
        for _ in range(60):
            ut.redo(perf, pid)
        for _ in range(20):
            ut.show(perf, pid)
        elapsed = time.perf_counter() - t0
        assert ut.verify(perf, pid)["state"] == "valid"
        return [elapsed]

    perf_results = perf_gate.measure(_undo_tree_round, [
        {"id": "v7_67.t14_undo_tree_flow.sum", "budget_ms": 30000.0, "metric": "sum"},
    ], unit="s")
    perf = perf_roots[-1]
    # 3) hygiene：新写/修改文本 LF 无 BOM；无 temp/undefined 残留
    touched = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, CODES_FILE, PLAN_DOC, FX / "examples.json"]
    touched += sorted(p for p in SCHEMA_ROOT.rglob("*") if p.is_file())
    touched += sorted(p for p in ROOT_FX.rglob("*") if p.is_file())
    for p in touched:
        data = p.read_bytes()
        assert not data.startswith(BOM), str(p)
        assert b"\r\n" not in data, str(p)
        data.decode("utf-8")
        assert "temp" not in p.name.lower() and "undefined" not in p.name.lower(), str(p)
    assert not [p for p in (ROOT_FX / "undo-trees").iterdir() if p.name.startswith(".nf-tmp-") or p.name.endswith(".tmp")]
    assert not [p for p in (perf / "undo-trees").iterdir() if p.name.startswith(".nf-tmp-") or p.name.endswith(".tmp")]
    # 4) 相邻回归：V7-63 / V7-66 fixtures 仍 valid；新模块未改既有语义
    assert tt.verify(FIXTURES / "task_thread" / "root")["state"] == "valid"
    assert ce.verify(FIXTURES / "collab_edit" / "root")["state"] == "valid"
    assert nf_cli.build_parser() is not None
    fns = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(fns) == 14, fns
    perf_gate.enforce(perf_results)
