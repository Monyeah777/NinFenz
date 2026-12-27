"""V7-71 多窗口冲突锁（nf-window-object/1 + nf-window-conflict/1）e2e（14 道）。

T01 10 份 closed schema / NF-WOB-001..006 / 9 子命令 / 纯 Python AST / docs §133 / plan §10 / 恰好 14 道 / 无睡眠；
T02 fixtures 最终 LF 磁盘字节摘要 + 依序重建逐字节一致 + verify/conflicts/list；
T03 init 对象 v1：id/history/change_digest/object_digest/canonical 文件 + already 幂等 + get/list；
T04 open winA/winB 同取 base v1；winA commit CAS 写 v2、history 链、会话推进、旧版本可查；
T05 winB 旧 base 提交：NF-WOB-006、绝不覆盖对象（字节/摘要仍 v2）、open conflict 三份内容+定位+提示、重试幂等；
T06 冲突定位：逐差异字段 path/field/行范围/base/current/proposed；未变字段不列；重建确定；
T07 resolve 参数与人类策略：缺 by/reason、空白、机器/模型样 by、错 choice 一律拒且零写；
T08 resolve choice=current：对象字节不变仍 v2、resolved 记录完整、重复 resolve 拒、旧 base 再提交生成新冲突；
T09 resolve choice=proposed：写 v3 精确等于 proposed、history/version/object_digest/result_version 一致、旧版本保留、后续旧 base 新冲突；
T10 篡改对象（content/version/history/change_digest/prev/id/name/at/object_digest/缺多字段/重签）→ invalid 003；
T11 篡改冲突/会话（proposed/locations/resolution/choice/by/reason/result_version/会话 digest/base）→ invalid 003；
T12 stale：--expect-digest 不符 004 零写（含 commit 不建冲突）、对象前进使 open 冲突过期 004/state:stale、缺对象、提交边界；
T13 真实 CLI 子进程信封/人类提示与错误；init 输入/JSON/content 编码策略；
T14 性能 + LF/无 BOM hygiene + 无临时残留 + 回归子命令仍在 + 恰好 14 道。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import window_object as wo  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "window_conflict"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "window_object"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-71_MULTI_WINDOW_CONFLICT_LOCK_TOP_BENCHMARK.md"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
MODULE = CLI_DIR / "nf_app" / "window_object.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "window_object_cmd.py"
CLI_FILE = CLI_DIR / "nf_app" / "cli.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SPECS = EX["specs"]
AT = SPECS["at"]
OID = EX["object"]["id"]
CIDS = [c["id"] for c in EX["conflicts"]]
CID1, CID2 = CIDS
CODES = {c["code"]: c for c in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
WOB_CODES = ["NF-WOB-%03d" % i for i in range(1, 7)]
WOB_EXITS = {"NF-WOB-001": 1, "NF-WOB-002": 2, "NF-WOB-003": 3, "NF-WOB-004": 3, "NF-WOB-005": 1, "NF-WOB-006": 1}
SUBS = ["init", "open", "get", "commit", "conflicts", "show-conflict", "resolve", "verify", "list"]
FORBIDDEN_IMPORT = {
    "subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib",
    "telnetlib", "openai", "anthropic", "ctypes", "asyncio", "threading", "multiprocessing",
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
    base = ["window-object"] if human else ["--json", "window-object"]
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == WOB_EXITS[code], (code, env, res.stderr[:800])
    assert env["error"]["code"] == code, env["error"]
    return env


def _raises(code: str, fn) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.exit == WOB_EXITS[code]
    return ei.value


def _v(key: str) -> Draft202012Validator:
    v = VALIDATORS.get(key)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / wo.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: [str(x) for x in e.absolute_path])
    assert not errs, (key, [(list(map(str, e.absolute_path)), e.message[:240]) for e in errs[:5]])


def _snap(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            out[rel] = "<dir>"
        elif p.is_file():
            out[rel] = sha256_hex(p.read_bytes())
    return out


def _fresh_root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(ROOT_FX, root)
    return root


def _seed(root: Path, *, do_commit: bool = True) -> dict:
    """按 fixtures 的前半段在全新 root 建：v1 → open winA/winB → winA commit v2。"""
    if root.exists():
        shutil.rmtree(root)
    initp = FX / "definitions" / "initial.json"
    r = wo.init(root, EX["name"], str(initp), at=AT["init"])
    oid = r["object_id"]
    oa = wo.open_(root, "winA", oid, at=AT["open_a"])
    ob = wo.open_(root, "winB", oid, at=AT["open_b"])
    if do_commit:
        ca = wo.commit(root, "winA", oid, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"])
    return {"root": root, "oid": oid, "open_a": oa, "open_b": ob}


def _conflict_root(tmp_path: Path, name: str = "case") -> dict:
    """建到 winB stale-base commit 创建 open conflict（v2 不被覆盖）为止。"""
    root = tmp_path / name
    d = _seed(root)
    with pytest.raises(AppError) as ei:
        wo.commit(root, "winB", d["oid"], str(FX / "definitions" / "win_b.json"), at=AT["conflict_b"])
    assert ei.value.code == "NF-WOB-006"
    assert ei.value.result["action"] == "conflict"
    d["cid"] = ei.value.result["conflict_id"]
    d["conflict"] = ei.value.result["conflict"]
    d["object_path"] = root / EX["object"]["path"]
    d["conflict_path"] = root / ei.value.result["conflict_path"]
    return d


def _write_json(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, (dict, list)):
        path.write_bytes(canonical_bytes(value) + b"\n")
    else:
        path.write_text(value, encoding="utf-8", newline="\n")
    return path


def _entry_digest(e: dict) -> str:
    return digest({
        "schema": "nf-window-history-entry/1", "version": e["version"], "window": e["window"],
        "base_version": e["base_version"], "at": e["at"], "content": e["content"],
        "content_digest": e["content_digest"], "prev_digest": e["prev_digest"],
        "source": e["source"], "conflict_id": e["conflict_id"],
    })


def _put(path: Path, doc: dict) -> None:
    path.write_bytes(canonical_bytes(doc) + b"\n")


# --------------------------------------------------------------------------- T01
def test_t01_schema_codes_cli_docs_ast_count() -> None:
    assert len(wo.SCHEMA_FILES) == 10
    expected = {
        "object": "nf-window-object.schema.json", "conflict": "nf-window-conflict.schema.json",
        "session": "nf-window-session.schema.json", "operation": "nf-window-object-operation.schema.json",
        "open": "nf-window-object-open.schema.json", "show": "nf-window-object-show.schema.json",
        "conflicts": "nf-window-object-conflicts.schema.json", "conflict_show": "nf-window-object-conflict-show.schema.json",
        "verify": "nf-window-object-verify.schema.json", "list": "nf-window-object-list.schema.json",
    }
    assert dict(wo.SCHEMA_FILES) == expected
    for key, name in wo.SCHEMA_FILES.items():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert schema["required"]
    obj_schema = json.loads((SCHEMA_ROOT / wo.SCHEMA_FILES["object"]).read_text(encoding="utf-8"))
    assert set(obj_schema["required"]) == {"schema", "id", "name", "content", "version", "created_at", "updated_at", "history", "object_digest"}
    he = obj_schema["$defs"]["history_entry"]
    assert he["additionalProperties"] is False
    assert set(he["required"]) == {"version", "window", "base_version", "at", "content", "content_digest", "prev_digest", "source", "conflict_id", "change_digest"}
    cf_schema = json.loads((SCHEMA_ROOT / wo.SCHEMA_FILES["conflict"]).read_text(encoding="utf-8"))
    assert set(cf_schema["required"]) == {"schema", "id", "object_id", "object_name", "seq", "window", "base_version", "current_version",
        "base_content", "current_content", "proposed_content", "base_digest", "current_digest", "proposed_digest",
        "current_window", "current_at", "locations", "status", "resolution", "created_at", "conflict_digest"}
    res_def = cf_schema["$defs"]["resolution"]
    assert res_def["additionalProperties"] is False
    assert set(res_def["required"]) == {"choice", "by", "at", "reason", "result_version", "result_digest"}
    assert res_def["properties"]["choice"]["enum"] == ["current", "proposed"]
    loc_def = cf_schema["$defs"]["location"]
    assert loc_def["additionalProperties"] is False
    assert set(loc_def["required"]) == {"path", "field", "base", "current", "proposed", "line_ranges"}
    sess_schema = json.loads((SCHEMA_ROOT / wo.SCHEMA_FILES["session"]).read_text(encoding="utf-8"))
    assert set(sess_schema["required"]) == {"schema", "window", "opens", "updated_at", "session_digest"}
    for code in WOB_CODES:
        assert code in CODES, code
        assert CODES[code]["severity"] == "error" and CODES[code]["exit"] == WOB_EXITS[code]
        assert CODES[code]["message"] and CODES[code]["fix"]
    parser = nf_cli.build_parser()
    main_sub = parser._subparsers._group_actions[0].choices
    assert "window-object" in main_sub
    wop = main_sub["window-object"]
    leaf_choices = wop._subparsers._group_actions[0].choices
    assert set(leaf_choices) == set(SUBS), sorted(leaf_choices)
    for leaf in leaf_choices.values():
        assert leaf.get_default("func") is not None
        opts = {o for action in leaf._actions for o in action.option_strings}
        assert "--root" in opts and "--json" in opts
    for path in (MODULE, CMD_MODULE):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            roots: list[str] = []
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                roots = [(node.module or "").split(".")[0]]
            for root in roots:
                assert root not in FORBIDDEN_IMPORT, (path.name, root)
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 133. " + chr(96) + "nf window-object" + chr(96) in cli_text
    for token in ("nf-window-object/1", "nf-window-conflict/1", "nf-window-session/1", "nf-window-object-verify/1", "NF-WOB-006"):
        assert token in cli_text, token
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-71" in plan_text
    for token in ("S1", "S2", "S3", "S4", "S5", "test_v7_71_e2e.py"):
        assert token in plan_text, token
    test_src = TEST_FILE.read_text(encoding="utf-8")
    tree = ast.parse(test_src)
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    assert ("sle" + "ep(") not in test_src
    assert ("time" + "out=300") not in test_src


# --------------------------------------------------------------------------- T02
def test_t02_fixtures_digests_verify_conflicts_list_and_reconstruction(tmp_path: Path) -> None:
    assert EX["schema"] == "nf-window-object-examples/1"
    assert EX["by"] == "human:alice" and EX["name"] == "共享提纲"
    assert len(EX["files"]) == 9, sorted(EX["files"])
    for rel, meta in EX["files"].items():
        raw = (FX / rel).read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw and b"\r" not in raw, rel
        raw.decode("utf-8")
        assert meta == {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}, rel
    obj_raw = (ROOT_FX / EX["object"]["path"]).read_bytes()
    assert obj_raw.endswith(b"\n") and b"\r\n" not in obj_raw and not obj_raw.startswith(BOM)
    obj = loads_strict(obj_raw)
    _validate("object", obj)
    assert obj_raw == canonical_bytes(obj) + b"\n"
    assert obj["id"] == OID and obj["version"] == 3 and obj["object_digest"] == EX["object"]["object_digest"]
    assert len(obj["history"]) == 3 and [h["source"] for h in obj["history"]] == ["init", "commit", "resolve"]
    assert [(h["version"], h["content_digest"], h["change_digest"]) for h in obj["history"]] == [
        (h["version"], h["content_digest"], h["change_digest"]) for h in EX["object"]["history"]]
    assert obj["content"] == SPECS["win_b"] and obj["history"][2]["conflict_id"] == CID1
    for item in EX["conflicts"]:
        raw = (ROOT_FX / item["path"]).read_bytes()
        assert raw.endswith(b"\n") and b"\r\n" not in raw and not raw.startswith(BOM)
        rec = loads_strict(raw)
        _validate("conflict", rec)
        assert raw == canonical_bytes(rec) + b"\n"
        assert rec["id"] == item["id"] and rec["seq"] == item["seq"] and rec["status"] == item["status"]
        assert rec["conflict_digest"] == item["conflict_digest"]
        assert rec["conflict_digest"] == digest({k: v for k, v in rec.items() if k != "conflict_digest"})
        assert [(l["path"], l["field"], l["line_ranges"]) for l in rec["locations"]] == [
            (l["path"], l["field"], l["line_ranges"]) for l in item["locations"]]
        if item["resolution_choice"] is None:
            assert rec["resolution"] is None and rec["status"] == "open"
        else:
            assert rec["resolution"]["choice"] == item["resolution_choice"]
            assert rec["resolution"]["result_version"] == item["result_version"]
    for item in EX["sessions"]:
        raw = (ROOT_FX / item["path"]).read_bytes()
        rec = loads_strict(raw)
        _validate("session", rec)
        assert raw == canonical_bytes(rec) + b"\n"
        assert rec["window"] == item["window"] and rec["session_digest"] == item["session_digest"]
        entry = rec["opens"][OID]
        assert entry["base_version"] == item["base_version"] and entry["object_digest"] == item["object_digest"]
    rep = wo.verify(ROOT_FX)
    _validate("verify", rep)
    assert rep["state"] == "current" and rep["verified"] is True and rep["scope"] == "all"
    assert rep["counts"] == {"items": 5, "current": 5, "stale": 0, "invalid": 0}
    cf = wo.conflicts(ROOT_FX)
    _validate("conflicts", cf)
    assert cf["count"] == 2 and cf["counts"] == {"total": 2, "open": 1, "resolved": 1, "stale": 0, "invalid": 0}
    assert {e["id"] for e in cf["conflicts"]} == set(CIDS)
    by_id = {e["id"]: e for e in cf["conflicts"]}
    assert by_id[CID1]["state"] == "resolved" and by_id[CID2]["state"] == "open"
    assert by_id[CID2]["prompt"] and "冲突" in by_id[CID2]["prompt"]
    lst = wo.list_objects(ROOT_FX)
    _validate("list", lst)
    assert lst["count"] == 1 and lst["counts"] == {"objects": 1, "current": 1, "invalid": 0}
    assert lst["objects"][0]["id"] == OID and lst["objects"][0]["version"] == 3
    # 依序重建：init → open winA/winB → commit winA → winB 冲突 → resolve proposed → winA 旧 base 再冲突
    root = tmp_path / "rebuild"
    r = wo.init(root, EX["name"], str(FX / "definitions" / "initial.json"), at=AT["init"])
    assert r["object_id"] == OID
    wo.open_(root, "winA", OID, at=AT["open_a"])
    wo.open_(root, "winB", OID, at=AT["open_b"])
    wo.commit(root, "winA", OID, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"])
    with pytest.raises(AppError) as e1:
        wo.commit(root, "winB", OID, str(FX / "definitions" / "win_b.json"), at=AT["conflict_b"])
    assert e1.value.code == "NF-WOB-006" and e1.value.result["conflict_id"] == CID1
    rs = wo.resolve(root, CID1, "proposed", by=EX["by"], reason=SPECS["reason"], at=AT["resolve"])
    _validate("operation", rs)
    with pytest.raises(AppError) as e2:
        wo.commit(root, "winA", OID, str(FX / "definitions" / "win_a_again.json"), at=AT["conflict_a"])
    assert e2.value.code == "NF-WOB-006" and e2.value.result["conflict_id"] == CID2
    for rel in EX["files"]:
        if rel.startswith("root/"):
            got = (tmp_path / "rebuild" / rel[len("root/"):]).read_bytes()
            want = (FX / rel).read_bytes()
            assert got == want, rel
    rep2 = wo.verify(root)
    assert rep2["state"] == "current" and rep2["counts"] == {"items": 5, "current": 5, "stale": 0, "invalid": 0}


# --------------------------------------------------------------------------- T03
def test_t03_init_object_v1_digests_canonical_already_get_list(tmp_path: Path) -> None:
    root = tmp_path / "initroot"
    out = wo.init(root, EX["name"], str(FX / "definitions" / "initial.json"), at=AT["init"])
    _validate("operation", out)
    assert out["action"] == "init" and out["changed"] is True and out["written"] is True
    assert out["conflict"] is None and out["conflict_id"] is None and out["conflict_path"] is None and out["conflict_digest"] is None
    assert out["choice"] is None and out["result_version"] is None
    obj = out["object"]
    _validate("object", obj)
    assert obj["schema"] == "nf-window-object/1" and obj["id"] == OID and obj["name"] == EX["name"]
    assert obj["version"] == 1 and obj["content"] == SPECS["initial"]
    assert obj["created_at"] == AT["init"] and obj["updated_at"] == AT["init"]
    assert len(obj["history"]) == 1
    e = obj["history"][0]
    assert e["version"] == 1 and e["window"] == "init" and e["base_version"] == 0
    assert e["at"] == AT["init"] and e["source"] == "init" and e["conflict_id"] is None and e["prev_digest"] is None
    assert e["content"] == SPECS["initial"] and e["content_digest"] == digest(SPECS["initial"])
    assert e["change_digest"] == _entry_digest(e)
    assert obj["id"] == "wob_" + digest({"schema": "nf-window-object-id/1", "name": EX["name"], "created_at": AT["init"], "content_digest": e["content_digest"]})[:16]
    assert obj["object_digest"] == digest({k: v for k, v in obj.items() if k != "object_digest"})
    assert out["object_id"] == obj["id"] and out["object_version"] == 1 and out["object_digest"] == obj["object_digest"]
    assert out["operation_digest"] == digest({k: v for k, v in out.items() if k not in ("operation_digest", "human")})
    assert "v1" in out["human"] and OID in out["human"]
    path = root / "window-objects" / "objects" / (OID + ".json")
    raw = path.read_bytes()
    assert raw == canonical_bytes(obj) + b"\n" and not raw.startswith(BOM) and b"\r\n" not in raw
    # already 幂等零写
    before = _snap(root)
    again = wo.init(root, EX["name"], str(FX / "definitions" / "initial.json"), at=AT["init"])
    _validate("operation", again)
    assert again["action"] == "already" and again["changed"] is False and again["written"] is False
    assert again["object_digest"] == obj["object_digest"] and _snap(root) == before
    g = wo.get(root, OID)
    _validate("show", g)
    assert g["state"] == "current" and g["verified"] is True and g["is_current"] is True
    assert g["current_version"] == 1 and g["selected_version"] == 1
    assert g["content"] == SPECS["initial"] and g["view_record"] == obj["history"][0]
    assert g["object"] == obj and g["current_digest"] == obj["object_digest"]
    assert g["show_digest"] == digest({k: v for k, v in g.items() if k not in ("show_digest", "human")})
    assert OID in g["human"] and "字段 title" in g["human"] and "旧标题" in g["human"]
    gl = _ok(_cli(root, "get", OID))
    _validate("show", gl)
    assert gl["content"] == SPECS["initial"]
    lst = wo.list_objects(root)
    _validate("list", lst)
    assert lst["count"] == 1 and lst["counts"] == {"objects": 1, "current": 1, "invalid": 0}
    assert lst["objects"][0]["id"] == OID and lst["objects"][0]["version"] == 1 and lst["objects"][0]["valid"] is True
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    vl = _ok(_cli(root, "list"))
    _validate("list", vl)
    assert vl["count"] == 1


# --------------------------------------------------------------------------- T04
def test_t04_open_base_and_win_a_commit_v2_history_session(tmp_path: Path) -> None:
    root = tmp_path / "cas"
    init = wo.init(root, EX["name"], str(FX / "definitions" / "initial.json"), at=AT["init"])
    oid = init["object_id"]
    assert oid == OID
    oa = wo.open_(root, "winA", oid, at=AT["open_a"])
    ob = wo.open_(root, "winB", oid, at=AT["open_b"])
    for out, win, at_v in ((oa, "winA", AT["open_a"]), (ob, "winB", AT["open_b"])):
        _validate("open", out)
        assert out["action"] == "opened" and out["changed"] is True and out["written"] is True
        assert out["window"] == win and out["object_id"] == oid and out["base_version"] == 1
        assert out["content_digest"] == digest(SPECS["initial"])
        assert out["object_digest"] == init["object_digest"] and out["opened_at"] == at_v
        assert out["object_path"] == EX["object"]["path"]
        assert out["session_path"] == "window-sessions/" + win + ".json"
        assert out["session"]["window"] == win and out["session"]["updated_at"] == at_v
        ent = out["session"]["opens"][oid]
        assert ent == {"object_id": oid, "base_version": 1, "content_digest": digest(SPECS["initial"]),
                       "object_digest": init["object_digest"], "opened_at": at_v}
        assert out["session"]["session_digest"] == digest({k: v for k, v in out["session"].items() if k != "session_digest"})
        assert out["open_digest"] == digest({k: v for k, v in out.items() if k not in ("open_digest", "human")})
        sp = root / "window-sessions" / (win + ".json")
        raw = sp.read_bytes()
        assert raw == canonical_bytes(out["session"]) + b"\n"
        rec = loads_strict(raw)
        _validate("session", rec)
    assert oa["object_digest"] == ob["object_digest"] and oa["content_digest"] == ob["content_digest"]
    # 重复 open 相同 base：already 零写，不刷新 opened_at
    snap = _snap(root)
    oa2 = wo.open_(root, "winA", oid, at="2026-12-19T14:01:30Z")
    _validate("open", oa2)
    assert oa2["action"] == "already" and oa2["changed"] is False and oa2["written"] is False
    assert oa2["opened_at"] == AT["open_a"]
    assert oa2["open_digest"] == digest({k: v for k, v in oa2.items() if k not in ("open_digest", "human")})
    assert _snap(root) == snap
    # winA commit 基于当前 base v1 → v2
    ca = wo.commit(root, "winA", oid, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"])
    _validate("operation", ca)
    assert ca["action"] == "commit" and ca["changed"] is True and ca["written"] is True
    assert ca["object_id"] == oid and ca["object_version"] == 2 and ca["result_version"] is None and ca["choice"] is None
    assert ca["conflict"] is None and ca["conflict_digest"] is None
    obj2 = ca["object"]
    _validate("object", obj2)
    assert ca["object_digest"] == obj2["object_digest"] == digest({k: v for k, v in obj2.items() if k != "object_digest"})
    assert obj2["version"] == 2 and obj2["content"] == SPECS["win_a"] and obj2["updated_at"] == AT["commit_a"]
    assert obj2["created_at"] == AT["init"] and len(obj2["history"]) == 2
    e1, e2 = obj2["history"]
    assert e1 == init["object"]["history"][0]
    assert e2["version"] == 2 and e2["window"] == "winA" and e2["base_version"] == 1 and e2["at"] == AT["commit_a"]
    assert e2["content"] == SPECS["win_a"] and e2["content_digest"] == digest(SPECS["win_a"])
    assert e2["prev_digest"] == e1["change_digest"] and e2["source"] == "commit" and e2["conflict_id"] is None
    assert e2["change_digest"] == _entry_digest(e2)
    assert ca["operation_digest"] == digest({k: v for k, v in ca.items() if k not in ("operation_digest", "human")})
    opath = root / EX["object"]["path"]
    assert opath.read_bytes() == canonical_bytes(obj2) + b"\n"
    # 会话推进：winA base 2；winB 仍 base 1
    sA = loads_strict((root / "window-sessions" / "winA.json").read_bytes())
    sB = loads_strict((root / "window-sessions" / "winB.json").read_bytes())
    _validate("session", sA)
    _validate("session", sB)
    assert sA["opens"][oid]["base_version"] == 2 and sA["opens"][oid]["object_digest"] == obj2["object_digest"]
    assert sA["opens"][oid]["content_digest"] == e2["content_digest"] and sA["opens"][oid]["opened_at"] == AT["open_a"]
    assert sA["updated_at"] == AT["commit_a"]
    assert sB["opens"][oid]["base_version"] == 1 and sB["opens"][oid]["object_digest"] == init["object_digest"]
    assert sB["updated_at"] == AT["open_b"]
    # get 当前与旧版本
    g2 = wo.get(root, oid)
    _validate("show", g2)
    assert g2["current_version"] == 2 and g2["selected_version"] == 2 and g2["is_current"] is True
    assert g2["content"] == SPECS["win_a"] and g2["view_record"] == e2 and g2["object"] == obj2
    g1 = wo.get(root, oid, version=1)
    _validate("show", g1)
    assert g1["current_version"] == 2 and g1["selected_version"] == 1 and g1["is_current"] is False
    assert g1["content"] == SPECS["initial"] and g1["view_record"] == e1 and g1["content_digest"] == e1["content_digest"]
    assert "旧版本" in g1["human"] and "新标题A" in g2["human"]
    assert wo.verify(root)["state"] == "current"


# --------------------------------------------------------------------------- T05
def test_t05_win_b_stale_commit_conflict_never_overwrites_object(tmp_path: Path) -> None:
    root = tmp_path / "stale"
    d = _seed(root)
    oid = d["oid"]
    opath = root / EX["object"]["path"]
    before_bytes = opath.read_bytes()
    before_obj = loads_strict(before_bytes)
    assert before_obj["version"] == 2 and before_obj["content"] == SPECS["win_a"]
    exc = _raises("NF-WOB-006", lambda: wo.commit(root, "winB", oid, str(FX / "definitions" / "win_b.json"), at=AT["conflict_b"]))
    out = exc.result
    _validate("operation", out)
    assert out["action"] == "conflict" and out["changed"] is True and out["written"] is True
    assert out["object_id"] == oid and out["object_version"] == 2 and out["object_digest"] == before_obj["object_digest"]
    assert out["choice"] is None and out["result_version"] is None
    assert out["object"] == before_obj
    # 对象字节、对象文件都不变；没有写旧值
    assert opath.read_bytes() == before_bytes
    assert digest(loads_strict(opath.read_bytes())) == digest(before_obj)
    conf = out["conflict"]
    _validate("conflict", conf)
    assert conf["schema"] == "nf-window-conflict/1" and conf["id"] == out["conflict_id"] == CID1
    assert conf["object_id"] == oid and conf["object_name"] == EX["name"] and conf["seq"] == 1
    assert conf["window"] == "winB" and conf["base_version"] == 1 and conf["current_version"] == 2
    assert conf["base_content"] == SPECS["initial"] and conf["current_content"] == SPECS["win_a"]
    assert conf["proposed_content"] == SPECS["win_b"]
    assert conf["base_digest"] == digest(SPECS["initial"]) and conf["current_digest"] == digest(SPECS["win_a"])
    assert conf["proposed_digest"] == digest(SPECS["win_b"])
    assert conf["current_window"] == "winA" and conf["current_at"] == AT["commit_a"]
    assert conf["created_at"] == AT["conflict_b"] and conf["status"] == "open" and conf["resolution"] is None
    assert conf["id"] == "wcf_" + digest({"schema": "nf-window-conflict-id/1", "object_id": oid, "seq": 1,
        "base_version": 1, "current_version": 2, "window": "winB", "proposed_digest": digest(SPECS["win_b"])})[:16]
    assert conf["conflict_digest"] == out["conflict_digest"] == digest({k: v for k, v in conf.items() if k != "conflict_digest"})
    assert out["conflict_path"] == "window-conflicts/" + CID1 + ".json"
    cpath = root / out["conflict_path"]
    craw = cpath.read_bytes()
    assert craw == canonical_bytes(conf) + b"\n" and not craw.startswith(BOM)
    assert cpath.name == CID1 + ".json"
    # 定位：逐差异字段（footer 未变不列）；行范围
    locs = {l["field"]: l for l in conf["locations"]}
    assert list(locs) == ["body", "title"]
    assert locs["body"]["path"] == "/content/body"
    assert locs["body"]["base"] == SPECS["initial"]["body"] and locs["body"]["current"] == SPECS["win_a"]["body"]
    assert locs["body"]["proposed"] == SPECS["win_b"]["body"]
    assert locs["body"]["line_ranges"] == {"base": {"start": 1, "end": 3}, "current": {"start": 1, "end": 3}, "proposed": {"start": 1, "end": 4}}
    assert locs["title"]["path"] == "/content/title"
    assert locs["title"]["line_ranges"] == {"base": {"start": 1, "end": 1}, "current": {"start": 1, "end": 1}, "proposed": {"start": 1, "end": 1}}
    assert "footer" not in locs
    # 会话：winB 不前进仍 base 1；winA base 2
    sA = loads_strict((root / "window-sessions" / "winA.json").read_bytes())
    sB = loads_strict((root / "window-sessions" / "winB.json").read_bytes())
    assert sA["opens"][oid]["base_version"] == 2 and sB["opens"][oid]["base_version"] == 1
    # 提示：what/who/when + 定位 + 解决指引
    prompt = out["human"]
    for token in ("冲突", oid, "共享提纲", "winB", "winA", AT["conflict_b"], AT["commit_a"], "v1", "v2", CID1,
                  "/content/body", "/content/title", "行范围", "proposed", "current", "human:", "--reason", "resolve"):
        assert token in prompt, token
    # show-conflict 与 conflicts 列表
    shown = wo.show_conflict(root, CID1)
    _validate("conflict_show", shown)
    assert shown["state"] == "current" and shown["verified"] is True and shown["conflict"] == conf
    assert shown["object_version"] == 2 and shown["conflict_status"] == "open"
    assert shown["show_digest"] == digest({k: v for k, v in shown.items() if k not in ("show_digest", "human")})
    for token in ("winB", "winA", AT["conflict_b"], AT["commit_a"], "/content/body", "conflict_digest="):
        assert token in shown["human"], token
    json_show = _ok(_cli(root, "show-conflict", CID1))
    _validate("conflict_show", json_show)
    assert json_show["conflict"] == conf
    cf = wo.conflicts(root, oid)
    _validate("conflicts", cf)
    assert cf["count"] == 1 and cf["counts"] == {"total": 1, "open": 1, "resolved": 0, "stale": 0, "invalid": 0}
    e = cf["conflicts"][0]
    assert e["id"] == CID1 and e["state"] == "open" and e["conflict_status"] == "open"
    assert e["conflict"] == conf and e["prompt"] == prompt
    assert cf["conflicts_digest"] == digest({k: v for k, v in cf.items() if k not in ("conflicts_digest", "human")})
    # 同一 open 冲突重试：复用同一 id，不再写文件
    snap = _snap(root)
    exc2 = _raises("NF-WOB-006", lambda: wo.commit(root, "winB", oid, str(FX / "definitions" / "win_b.json"), at="2026-12-19T14:04:30Z"))
    _validate("operation", exc2.result)
    assert exc2.result["conflict_id"] == CID1 and exc2.result["conflict"] == conf
    assert exc2.result["changed"] is False and exc2.result["written"] is False
    assert _snap(root) == snap
    rep = wo.verify(root)
    _validate("verify", rep)
    assert rep["state"] == "current" and rep["counts"] == {"items": 4, "current": 4, "stale": 0, "invalid": 0}


# --------------------------------------------------------------------------- T06
def test_t06_conflict_locations_per_field_path_line_ranges_and_determinism() -> None:
    c1 = loads_strict((ROOT_FX / "window-conflicts" / (CID1 + ".json")).read_bytes())
    c2 = loads_strict((ROOT_FX / "window-conflicts" / (CID2 + ".json")).read_bytes())
    locs1 = wo.build_locations(c1["base_content"], c1["current_content"], c1["proposed_content"])
    assert locs1 == c1["locations"]
    assert wo.build_locations(c1["base_content"], c1["current_content"], c1["proposed_content"]) == locs1
    assert [l["field"] for l in locs1] == ["body", "title"]
    assert [l["path"] for l in locs1] == ["/content/body", "/content/title"]
    for l in locs1:
        assert set(l) == {"path", "field", "base", "current", "proposed", "line_ranges"}
        assert l["base"] == SPECS["initial"][l["field"]]
        assert l["current"] == SPECS["win_a"][l["field"]]
        assert l["proposed"] == SPECS["win_b"][l["field"]]
    b, t = locs1
    assert b["line_ranges"] == {"base": {"start": 1, "end": 3}, "current": {"start": 1, "end": 3}, "proposed": {"start": 1, "end": 4}}
    assert t["line_ranges"] == {"base": {"start": 1, "end": 1}, "current": {"start": 1, "end": 1}, "proposed": {"start": 1, "end": 1}}
    # 第二个（open）冲突：base=win_a → current=win_b → proposed=win_a_again；title/body 双方都改
    locs2 = wo.build_locations(c2["base_content"], c2["current_content"], c2["proposed_content"])
    assert locs2 == c2["locations"] and c2["locations"] == c2["locations"]
    assert [l["field"] for l in locs2] == ["body", "title"]
    assert locs2[0]["line_ranges"] == {"base": {"start": 1, "end": 3}, "current": {"start": 1, "end": 4}, "proposed": {"start": 1, "end": 4}}
    assert locs2[1]["base"] == "新标题A" and locs2[1]["current"] == "新标题B" and locs2[1]["proposed"] == "新标题A"
    assert locs2[0]["current"] != locs2[0]["proposed"] and locs2[0]["current"] != locs2[0]["base"] and locs2[0]["proposed"] != locs2[0]["base"]
    # 未变字段不列；仅一侧字段（缺失侧 base/proposed=null，line_ranges=null）
    cur = {"a": "同", "b": "新字段\n第二行", "same": "不变"}
    base = {"a": "同", "same": "不变"}
    prop = {"a": "同", "same": "不变"}
    ls = wo.build_locations(base, cur, prop)
    assert len(ls) == 1 and ls[0] == {"path": "/content/b", "field": "b", "base": None, "current": "新字段\n第二行", "proposed": None,
        "line_ranges": {"base": None, "current": {"start": 1, "end": 2}, "proposed": None}}
    assert wo.build_locations({"a": "x"}, {"a": "x"}, {"a": "x"}) == []
    # 定位内容 tamper 由 verify 发现（重建逐字段比较）
    assert c1["locations"] == wo.build_locations(c1["base_content"], c1["current_content"], c1["proposed_content"])
    loaded = loads_strict((ROOT_FX / "window-objects" / "objects" / (OID + ".json")).read_bytes())
    assert loaded["content"] == SPECS["win_b"] == c1["proposed_content"]


# --------------------------------------------------------------------------- T07
def test_t07_resolve_requires_named_human_and_reason_and_rejects_machine(tmp_path: Path) -> None:
    d = _conflict_root(tmp_path)
    root, oid, cid = d["root"], d["oid"], d["cid"]
    opath = root / EX["object"]["path"]
    cpath = root / d["conflict_path"]
    snap = _snap(root)
    before_obj = opath.read_bytes()
    before_conf = cpath.read_bytes()
    bad_by = [None, "", "  ", "human", "human:", "human:   ", "ai:bot", "AI:helper", "gpt-4", "gpt4", "bot", "model:x",
              "system", "llm-agent", "machine", "auto", "Claude", "openai:assistant", "robot", "human:ai-helper", "agent.smith"]
    for by in bad_by:
        err = _raises("NF-WOB-005", lambda by=by: wo.resolve(root, cid, "current", by=by, reason="有效原因", at=AT["resolve"]))
        assert "具名人类" in err.message
    bad_reason = [None, "", "   ", "\t", "a" * 501, "原因\r换行", "原因\x00空"]
    for reason in bad_reason:
        _raises("NF-WOB-005", lambda reason=reason: wo.resolve(root, cid, "proposed", by="human:alice", reason=reason, at=AT["resolve"]))
    for choice in ("merged", "CURRENT", "", None, "both"):
        _raises("NF-WOB-001", lambda choice=choice: wo.resolve(root, cid, choice, by="human:alice", reason="有效原因", at=AT["resolve"]))
    _raises("NF-WOB-001", lambda: wo.resolve(root, cid, "current", by="human:alice", reason="有效原因", at="not-a-time"))
    assert _snap(root) == snap, "被拒的 resolve 必须零写"
    assert opath.read_bytes() == before_obj and cpath.read_bytes() == before_conf
    conf = loads_strict(cpath.read_bytes())
    assert conf["status"] == "open" and conf["resolution"] is None
    assert wo.verify(root)["state"] == "current"
    assert wo._human_by_ok("human:alice") is True and wo._human_by_ok("alice") is True
    assert wo._human_by_ok("human:bob.smith") is True
    assert wo._human_by_ok("winB") is True  # 普通具名标识；resolve 的机器样 token 由策略拒
    # 合法参数此时可成功（验证上面失败皆未消耗冲突）
    ok = wo.resolve(root, cid, "current", by="human:alice", reason="  保留当前版本  ", at=AT["resolve"])
    _validate("operation", ok)
    assert ok["action"] == "resolved" and ok["conflict"]["resolution"]["reason"] == "保留当前版本"
    assert ok["conflict"]["resolution"]["by"] == "human:alice"


# --------------------------------------------------------------------------- T08
def test_t08_resolve_current_keeps_v2_bytes_and_repeat_or_new_conflict(tmp_path: Path) -> None:
    d = _conflict_root(tmp_path, "cur")
    root, oid, cid = d["root"], d["oid"], d["cid"]
    opath = root / EX["object"]["path"]
    cpath = root / d["conflict_path"]
    obj_before = opath.read_bytes()
    cbefore = loads_strict(cpath.read_bytes())
    out = wo.resolve(root, cid, "current", by="human:alice", reason="保留 winA 已提交的 v2，winB 提议仍存于冲突", at=AT["resolve"])
    _validate("operation", out)
    assert out["action"] == "resolved" and out["changed"] is True and out["written"] is True
    assert out["choice"] == "current" and out["result_version"] == 2 and out["object_version"] == 2
    assert out["object_digest"] == loads_strict(obj_before)["object_digest"]
    assert opath.read_bytes() == obj_before, "choice=current 不得改写对象字节"
    assert out["object"] == loads_strict(obj_before)
    conf = out["conflict"]
    _validate("conflict", conf)
    assert conf["status"] == "resolved"
    res = conf["resolution"]
    assert res == {"choice": "current", "by": "human:alice", "at": AT["resolve"],
                   "reason": "保留 winA 已提交的 v2，winB 提议仍存于冲突", "result_version": 2, "result_digest": cbefore["current_digest"]}
    assert conf["base_content"] == cbefore["base_content"] and conf["current_content"] == cbefore["current_content"]
    assert conf["proposed_content"] == cbefore["proposed_content"] and conf["locations"] == cbefore["locations"]
    assert conf["conflict_digest"] == digest({k: v for k, v in conf.items() if k != "conflict_digest"})
    assert out["conflict_digest"] == conf["conflict_digest"] != cbefore["conflict_digest"]
    assert cpath.read_bytes() == canonical_bytes(conf) + b"\n"
    assert out["operation_digest"] == digest({k: v for k, v in out.items() if k not in ("operation_digest", "human")})
    assert "human:alice" in out["human"] and "保留 winA" in out["human"] and "result_version=v2" in out["human"]
    # 历史仍 v1,v2；旧版本可查；proposed 没丢
    obj = out["object"]
    assert obj["version"] == 2 and len(obj["history"]) == 2 and obj["content"] == SPECS["win_a"]
    g1 = wo.get(root, oid, version=1)
    g2 = wo.get(root, oid, version=2)
    _validate("show", g1)
    _validate("show", g2)
    assert g1["content"] == SPECS["initial"] and g2["content"] == SPECS["win_a"] and g2["is_current"] is True
    cnow = loads_strict(cpath.read_bytes())
    assert cnow["proposed_content"] == SPECS["win_b"] and cnow["resolution"]["choice"] == "current"
    shown = wo.show_conflict(root, cid)
    _validate("conflict_show", shown)
    assert shown["conflict_status"] == "resolved" and shown["object_version"] == 2
    assert "已解决" in shown["human"] and "choice=current" in shown["human"] and "human:alice" in shown["human"]
    cf = wo.conflicts(root, oid)
    _validate("conflicts", cf)
    assert cf["counts"] == {"total": 1, "open": 0, "resolved": 1, "stale": 0, "invalid": 0}
    assert cf["conflicts"][0]["state"] == "resolved" and cf["conflicts"][0]["conflict"] == cnow
    # 重复 resolve（无论同 choice 还是 proposed，参数合法与否合法先过）→ 005 零写
    snap = _snap(root)
    _raises("NF-WOB-005", lambda: wo.resolve(root, cid, "current", by="human:bob", reason="再解决一次", at="2026-12-19T14:07:00Z"))
    _raises("NF-WOB-005", lambda: wo.resolve(root, cid, "proposed", by="human:bob", reason="改为采纳提议", at="2026-12-19T14:08:00Z"))
    _raises("NF-WOB-005", lambda: wo.resolve(root, cid, "current", by="ai:bot", reason="x", at="2026-12-19T14:08:00Z"))
    assert _snap(root) == snap
    # 后续用旧 base（winB 会话仍 v1）提交 → 新冲突（新 id/seq 2，current 仍 v2），不覆盖
    exc = _raises("NF-WOB-006", lambda: wo.commit(root, "winB", oid, str(FX / "definitions" / "win_b.json"), at="2026-12-19T14:09:00Z"))
    nout = exc.result
    _validate("operation", nout)
    nconf = nout["conflict"]
    _validate("conflict", nconf)
    assert nout["action"] == "conflict" and nconf["id"] != cid and nout["conflict_id"] == nconf["id"]
    assert nconf["seq"] == 2 and nconf["base_version"] == 1 and nconf["current_version"] == 2
    assert nconf["window"] == "winB" and nconf["status"] == "open" and nconf["resolution"] is None
    assert nconf["current_content"] == SPECS["win_a"] and nconf["proposed_content"] == SPECS["win_b"]
    assert opath.read_bytes() == obj_before
    old = loads_strict(cpath.read_bytes())
    assert old["status"] == "resolved" and old["resolution"]["choice"] == "current"
    rep = wo.verify(root)
    _validate("verify", rep)
    assert rep["state"] == "current" and rep["counts"] == {"items": 5, "current": 5, "stale": 0, "invalid": 0}


# --------------------------------------------------------------------------- T09
def test_t09_resolve_proposed_writes_v3_exact_and_preserves_versions(tmp_path: Path) -> None:
    d = _conflict_root(tmp_path, "prop")
    root, oid, cid = d["root"], d["oid"], d["cid"]
    opath = root / EX["object"]["path"]
    cpath = root / d["conflict_path"]
    old_obj = loads_strict(opath.read_bytes())
    old_conf = loads_strict(cpath.read_bytes())
    old_bytes = opath.read_bytes()
    proposed = old_conf["proposed_content"]
    assert proposed == SPECS["win_b"] and proposed != old_obj["content"]
    out = wo.resolve(root, cid, "proposed", by="human:alice", reason="采纳 winB 对标题与正文的修改（含新增行）", at=AT["resolve"])
    _validate("operation", out)
    assert out["action"] == "resolved" and out["changed"] is True and out["written"] is True
    assert out["choice"] == "proposed" and out["result_version"] == 3 and out["object_version"] == 3
    new = out["object"]
    _validate("object", new)
    assert out["object_digest"] == new["object_digest"] == digest({k: v for k, v in new.items() if k != "object_digest"})
    assert new["id"] == oid and new["content"] == proposed
    assert canonical_bytes(new["content"]) == canonical_bytes(proposed)
    assert new["version"] == 3 and len(new["history"]) == 3
    assert new["history"][:2] == old_obj["history"]
    e3 = new["history"][2]
    assert e3["version"] == 3 and e3["window"] == old_conf["window"] == "winB" and e3["base_version"] == 2
    assert e3["at"] == AT["resolve"] and e3["source"] == "resolve" and e3["conflict_id"] == cid
    assert e3["content"] == proposed and e3["content_digest"] == digest(proposed) == old_conf["proposed_digest"]
    assert e3["prev_digest"] == new["history"][1]["change_digest"] and e3["change_digest"] == _entry_digest(e3)
    assert new["created_at"] == old_obj["created_at"] and new["updated_at"] == AT["resolve"]
    assert opath.read_bytes() == canonical_bytes(new) + b"\n" and opath.read_bytes() != old_bytes
    conf = out["conflict"]
    _validate("conflict", conf)
    assert conf["status"] == "resolved"
    assert conf["resolution"] == {"choice": "proposed", "by": "human:alice", "at": AT["resolve"],
        "reason": "采纳 winB 对标题与正文的修改（含新增行）", "result_version": 3, "result_digest": old_conf["proposed_digest"]}
    assert conf["base_content"] == old_conf["base_content"] and conf["current_content"] == old_conf["current_content"]
    assert conf["proposed_content"] == proposed and conf["locations"] == old_conf["locations"]
    assert conf["conflict_digest"] == digest({k: v for k, v in conf.items() if k != "conflict_digest"})
    assert out["conflict_digest"] == conf["conflict_digest"] != old_conf["conflict_digest"]
    assert cpath.read_bytes() == canonical_bytes(conf) + b"\n"
    assert "result_version=v3" in out["human"] and "human:alice" in out["human"]
    # 旧版本 v1/v2/v3 全部可查，内容各自正确
    g1 = wo.get(root, oid, version=1)
    g2 = wo.get(root, oid, version=2)
    g3 = wo.get(root, oid)
    for g in (g1, g2, g3):
        _validate("show", g)
    assert g1["content"] == SPECS["initial"] and g1["is_current"] is False
    assert g2["content"] == SPECS["win_a"] and g2["is_current"] is False
    assert g3["content"] == proposed and g3["is_current"] is True and g3["selected_version"] == 3
    assert g3["view_record"] == e3 and g3["current_digest"] == new["object_digest"]
    assert [h["version"] for h in g3["object"]["history"]] == [1, 2, 3]
    assert [h["content_digest"] for h in g3["object"]["history"]] == [digest(SPECS["initial"]), digest(SPECS["win_a"]), digest(proposed)]
    # 冲突里 base/current/proposed 三份都仍可查
    cnow = loads_strict(cpath.read_bytes())
    assert cnow["base_content"] == SPECS["initial"] and cnow["current_content"] == SPECS["win_a"] and cnow["proposed_content"] == proposed
    # 会话：winA 仍 base 2（未因 resolve 自动前进）→ 旧 base 再提交生成新冲突，不覆盖 v3
    assert loads_strict((root / "window-sessions" / "winA.json").read_bytes())["opens"][oid]["base_version"] == 2
    v3_bytes = opath.read_bytes()
    exc = _raises("NF-WOB-006", lambda: wo.commit(root, "winA", oid, str(FX / "definitions" / "win_a_again.json"), at=AT["conflict_a"]))
    nout = exc.result
    _validate("operation", nout)
    nconf = nout["conflict"]
    _validate("conflict", nconf)
    assert nconf["id"] == CID2 and nconf["seq"] == 2 and nconf["window"] == "winA"
    assert nconf["base_version"] == 2 and nconf["current_version"] == 3
    assert nconf["base_content"] == SPECS["win_a"] and nconf["current_content"] == proposed
    assert nconf["proposed_content"] == SPECS["win_a_again"]
    assert nconf["status"] == "open" and nconf["resolution"] is None and nconf["current_window"] == "winB"
    assert nconf["current_at"] == AT["resolve"] and nconf["current_digest"] == digest(proposed)
    assert opath.read_bytes() == v3_bytes
    assert loads_strict(cpath.read_bytes())["status"] == "resolved"
    cf = wo.conflicts(root, oid)
    _validate("conflicts", cf)
    assert cf["counts"] == {"total": 2, "open": 1, "resolved": 1, "stale": 0, "invalid": 0}
    rep = wo.verify(root)
    _validate("verify", rep)
    assert rep["state"] == "current" and rep["counts"] == {"items": 5, "current": 5, "stale": 0, "invalid": 0}
    assert wo.verify(root, cid)["state"] == "current"
    assert wo.verify(root, nconf["id"])["state"] == "current"


# --------------------------------------------------------------------------- T10
def test_t10_tamper_object_content_version_history_digests_invalid_003(tmp_path: Path) -> None:
    root = _fresh_root(tmp_path, "objtamper")
    opath = root / EX["object"]["path"]
    original = opath.read_bytes()
    obj = loads_strict(original)
    assert wo.get(root, OID)["current_version"] == 3
    cases = []
    def add(label, fn):
        cases.append((label, fn))
    add("content title", lambda d: d["content"].__setitem__("title", "篡改标题"))
    add("version", lambda d: d.__setitem__("version", 9))
    add("version+resign object_digest", lambda d: (d.__setitem__("version", 9), d.__setitem__("object_digest", digest({k: v for k, v in d.items() if k != "object_digest"}))))
    add("history0 content", lambda d: d["history"][0]["content"].__setitem__("title", "伪造初始"))
    add("history1 window", lambda d: d["history"][1].__setitem__("window", "winZ"))
    add("history1 base_version", lambda d: d["history"][1].__setitem__("base_version", 0))
    add("history1 at", lambda d: d["history"][1].__setitem__("at", "2026-12-20T00:00:00Z"))
    add("history2 source", lambda d: d["history"][2].__setitem__("source", "commit"))
    add("history2 content", lambda d: d["history"][2]["content"].__setitem__("body", "被改正文"))
    add("history2 conflict_id", lambda d: d["history"][2].__setitem__("conflict_id", None))
    add("history1 change_digest", lambda d: d["history"][1].__setitem__("change_digest", "0" * 64))
    add("history2 prev_digest", lambda d: d["history"][2].__setitem__("prev_digest", "0" * 64))
    add("id", lambda d: d.__setitem__("id", "wob_" + "0" * 16))
    add("name", lambda d: d.__setitem__("name", "改名"))
    add("created_at", lambda d: d.__setitem__("created_at", "2026-12-19T13:59:59Z"))
    add("updated_at", lambda d: d.__setitem__("updated_at", "2026-12-20T00:00:00Z"))
    add("object_digest", lambda d: d.__setitem__("object_digest", "0" * 64))
    add("missing name", lambda d: d.pop("name"))
    add("extra field", lambda d: d.__setitem__("extra", 1))
    add("schema", lambda d: d.__setitem__("schema", "nf-window-object/2"))
    add("history reorder", lambda d: d.__setitem__("history", [d["history"][0], d["history"][2], d["history"][1]]))
    add("history truncated", lambda d: d["history"].pop())
    add("content non-string", lambda d: d["content"].__setitem__("title", 7))
    add("bad content field", lambda d: d["content"].__setitem__("bad field", "x"))
    add("empty history", lambda d: d.__setitem__("history", []))
    add("init window changed", lambda d: d["history"][0].__setitem__("window", "winA"))
    add("content + resign object_digest only", lambda d: (d["content"].__setitem__("title", "仅重签外层"), d.__setitem__("object_digest", digest({k: v for k, v in d.items() if k != "object_digest"}))))
    for label, fn in cases:
        doc = copy.deepcopy(obj)
        fn(doc)
        _put(opath, doc)
        rep = wo.verify(root, OID)
        assert rep["state"] == "invalid" and rep["verified"] is False, (label, rep["state"])
        assert rep["items"][0]["valid"] is False and rep["items"][0]["issues"], label
        assert any(i["kind"] == "integrity" for i in rep["items"][0]["issues"]), label
        assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
        err = _raises("NF-WOB-003", lambda: wo.get(root, OID))
        assert err.result is not None
        env = _err(_cli(root, "get", OID), "NF-WOB-003")
        assert env["result"]["state"] == "invalid"
        assert wo.verify(root)["state"] == "invalid", label
        opath.write_bytes(original)
    # 原样恢复后 current
    assert opath.read_bytes() == original and wo.verify(root)["state"] == "current"
    # 重签 object_digest 后仍因历史链不符而 invalid 的语义案例
    doc = copy.deepcopy(obj)
    doc["history"][2]["base_version"] = 1
    doc["history"][2]["change_digest"] = _entry_digest(doc["history"][2])
    doc["object_digest"] = digest({k: v for k, v in doc.items() if k != "object_digest"})
    _put(opath, doc)
    assert wo.verify(root, OID)["state"] == "invalid"
    opath.write_bytes(original)


# --------------------------------------------------------------------------- T11
def test_t11_tamper_conflict_locations_resolution_and_sessions_invalid_003(tmp_path: Path) -> None:
    root = _fresh_root(tmp_path, "conftamper")
    c1path = root / "window-conflicts" / (CID1 + ".json")
    c2path = root / "window-conflicts" / (CID2 + ".json")
    o1, o2 = c1path.read_bytes(), c2path.read_bytes()
    c1, c2 = loads_strict(o1), loads_strict(o2)
    assert c1["status"] == "resolved" and c2["status"] == "open"
    def resign_c(d):
        d["conflict_digest"] = digest({k: v for k, v in d.items() if k != "conflict_digest"})
    c2cases = []
    def a2(label, fn):
        c2cases.append((label, fn))
    a2("proposed_content", lambda d: d["proposed_content"].__setitem__("title", "篡改提议"))
    a2("proposed_digest", lambda d: d.__setitem__("proposed_digest", "0" * 64))
    a2("base_content", lambda d: d["base_content"].__setitem__("body", "篡改 base"))
    a2("base_digest", lambda d: d.__setitem__("base_digest", "0" * 64))
    a2("current_content", lambda d: d["current_content"].__setitem__("title", "篡改 current"))
    a2("current_digest", lambda d: d.__setitem__("current_digest", "0" * 64))
    a2("locations text", lambda d: d["locations"][0].__setitem__("current", "篡改定位"))
    a2("locations drop", lambda d: d["locations"].pop())
    a2("locations path", lambda d: d["locations"][0].__setitem__("path", "/content/footer"))
    a2("locations field", lambda d: d["locations"][0].__setitem__("field", "title"))
    a2("locations line end", lambda d: d["locations"][0]["line_ranges"]["proposed"].__setitem__("end", 99))
    a2("locations line start", lambda d: d["locations"][0]["line_ranges"]["current"].__setitem__("start", 0))
    a2("locations extra", lambda d: d["locations"][0].__setitem__("extra", "x"))
    a2("window", lambda d: d.__setitem__("window", "winZ"))
    a2("base_version", lambda d: d.__setitem__("base_version", 1))
    a2("current_version", lambda d: d.__setitem__("current_version", 9))
    a2("seq", lambda d: d.__setitem__("seq", 5))
    a2("current_window", lambda d: d.__setitem__("current_window", "winZ"))
    a2("current_at", lambda d: d.__setitem__("current_at", "2026-12-20T00:00:00Z"))
    a2("created_at", lambda d: d.__setitem__("created_at", "2026-12-20T00:00:00Z"))
    a2("id", lambda d: d.__setitem__("id", "wcf_" + "0" * 16))
    a2("conflict_digest", lambda d: d.__setitem__("conflict_digest", "0" * 64))
    a2("status resolved no resolution", lambda d: d.__setitem__("status", "resolved"))
    a2("status unknown", lambda d: d.__setitem__("status", "merged"))
    a2("open with resolution", lambda d: d.__setitem__("resolution", copy.deepcopy(c1["resolution"])))
    a2("extra field", lambda d: d.__setitem__("extra", 1))
    a2("missing field", lambda d: d.pop("locations"))
    a2("schema", lambda d: d.__setitem__("schema", "nf-window-conflict/2"))
    a2("current_at + re-sign digest", lambda d: (d.__setitem__("current_at", "2026-12-20T00:00:00Z"), resign_c(d)))
    a2("current_window + re-sign digest", lambda d: (d.__setitem__("current_window", "winZ"), resign_c(d)))
    for label, fn in c2cases:
        doc = copy.deepcopy(c2)
        fn(doc)
        _put(c2path, doc)
        rep = wo.verify(root, CID2)
        assert rep["state"] == "invalid" and rep["items"][0]["valid"] is False, (label, rep["state"])
        assert rep["items"][0]["issues"], label
        _raises("NF-WOB-003", lambda: wo.show_conflict(root, CID2))
        _raises("NF-WOB-003", lambda: wo.resolve(root, CID2, "current", by="human:alice", reason="有效原因", at=AT["resolve"]))
        assert c2path.read_bytes() == canonical_bytes(doc) + b"\n"  # 拒绝不修复
        c2path.write_bytes(o2)
    c1cases = []
    def a1(label, fn):
        c1cases.append((label, fn))
    a1("resolution choice", lambda d: d["resolution"].__setitem__("choice", "current"))
    a1("resolution by machine", lambda d: d["resolution"].__setitem__("by", "ai:bot"))
    a1("resolution by empty", lambda d: d["resolution"].__setitem__("by", ""))
    a1("resolution reason empty", lambda d: d["resolution"].__setitem__("reason", ""))
    a1("resolution reason whitespace", lambda d: d["resolution"].__setitem__("reason", "   "))
    a1("resolution at invalid", lambda d: d["resolution"].__setitem__("at", "2026-12-19T99:99:99Z"))
    a1("resolution result_version", lambda d: d["resolution"].__setitem__("result_version", 2))
    a1("resolution result_digest", lambda d: d["resolution"].__setitem__("result_digest", "0" * 64))
    a1("status open with resolution", lambda d: d.__setitem__("status", "open"))
    a1("resolved null resolution", lambda d: d.__setitem__("resolution", None))
    a1("resolution extra", lambda d: d["resolution"].__setitem__("extra", "x"))
    a1("resolution missing choice", lambda d: d["resolution"].pop("choice"))
    a1("by machine + re-sign", lambda d: (d["resolution"].__setitem__("by", "gpt-4"), resign_c(d)))
    a1("reason blank + re-sign", lambda d: (d["resolution"].__setitem__("reason", "   "), resign_c(d)))
    a1("choice current + re-sign", lambda d: (d["resolution"].__setitem__("choice", "current"), resign_c(d)))
    for label, fn in c1cases:
        doc = copy.deepcopy(c1)
        fn(doc)
        _put(c1path, doc)
        rep = wo.verify(root, CID1)
        assert rep["state"] == "invalid" and rep["items"][0]["valid"] is False, (label, rep["state"])
        assert rep["items"][0]["issues"], label
        _raises("NF-WOB-003", lambda: wo.show_conflict(root, CID1))
        _raises("NF-WOB-003", lambda: wo.resolve(root, CID1, "proposed", by="human:alice", reason="x", at=AT["resolve"]))
        c1path.write_bytes(o1)
    # 会话篡改
    spA = root / "window-sessions" / "winA.json"
    sA_orig = spA.read_bytes()
    sA = loads_strict(sA_orig)
    def resign_s(d):
        d["session_digest"] = digest({k: v for k, v in d.items() if k != "session_digest"})
    scases = []
    def asess(label, fn):
        scases.append((label, fn))
    asess("base_version", lambda d: d["opens"][OID].__setitem__("base_version", 1))
    asess("base_version + re-sign digest", lambda d: (d["opens"][OID].__setitem__("base_version", 1), resign_s(d)))
    asess("object_digest", lambda d: d["opens"][OID].__setitem__("object_digest", "0" * 64))
    asess("content_digest", lambda d: d["opens"][OID].__setitem__("content_digest", "0" * 64))
    asess("opened_at invalid", lambda d: d["opens"][OID].__setitem__("opened_at", "2026-12-19T99:99:99Z"))
    asess("opened_at invalid + re-sign", lambda d: (d["opens"][OID].__setitem__("opened_at", "2026-12-19T99:99:99Z"), resign_s(d)))
    asess("base 3 wrong object_digest + re-sign", lambda d: (d["opens"][OID].__setitem__("base_version", 3), d["opens"][OID].__setitem__("content_digest", digest(SPECS["win_b"])), d["opens"][OID].__setitem__("object_digest", "0" * 64), resign_s(d)))
    asess("window mismatch + re-sign", lambda d: (d.__setitem__("window", "winZ"), resign_s(d)))
    asess("session_digest", lambda d: d.__setitem__("session_digest", "0" * 64))
    asess("updated_at invalid", lambda d: d.__setitem__("updated_at", "2026-12-19T99:99:99Z"))
    asess("opens empty", lambda d: d.__setitem__("opens", {}))
    asess("open entry object_id mismatch", lambda d: d["opens"][OID].__setitem__("object_id", "wob_" + "0" * 16))
    asess("base_version 99", lambda d: d["opens"][OID].__setitem__("base_version", 99))
    asess("extra field", lambda d: d.__setitem__("extra", 1))
    asess("missing opens", lambda d: d.pop("opens"))
    asess("schema", lambda d: d.__setitem__("schema", "nf-window-session/2"))
    for label, fn in scases:
        doc = copy.deepcopy(sA)
        fn(doc)
        _put(spA, doc)
        rep = wo.verify(root, "window-sessions/winA.json")
        assert rep["scope"] == "one" and rep["state"] == "invalid" and rep["items"][0]["kind"] == "session", (label, rep["state"])
        assert rep["items"][0]["valid"] is False and rep["items"][0]["issues"], label
        env = _err(_cli(root, "verify", "window-sessions/winA.json"), "NF-WOB-003")
        assert env["result"]["state"] == "invalid"
        spA.write_bytes(sA_orig)
    # 冲突引用的对象被篡改：冲突校验 invalid（object_invalid，integrity 优先）
    opath = root / EX["object"]["path"]
    oob = opath.read_bytes()
    od = loads_strict(oob)
    od["content"]["title"] = "被篡改"
    _put(opath, od)
    repc = wo.verify(root, CID2)
    assert repc["state"] == "invalid" and any(i["code"] == "object_invalid" for i in repc["items"][0]["issues"])
    _raises("NF-WOB-003", lambda: wo.show_conflict(root, CID2))
    opath.write_bytes(oob)
    assert wo.verify(root)["state"] == "current"


# --------------------------------------------------------------------------- T12
def test_t12_stale_expect_digest_conflict_superseded_and_commit_edges(tmp_path: Path) -> None:
    root = _fresh_root(tmp_path, "stale1")
    zeros = "0" * 64
    opath = root / EX["object"]["path"]
    c2path = root / "window-conflicts" / (CID2 + ".json")
    before_obj = opath.read_bytes()
    before_c2 = c2path.read_bytes()
    # --expect-digest 不符 → 004 零写（读命令）
    _raises("NF-WOB-004", lambda: wo.get(root, OID, expect_digest=zeros))
    _raises("NF-WOB-004", lambda: wo.get(root, OID, version=1, expect_digest=zeros))
    _raises("NF-WOB-004", lambda: wo.show_conflict(root, CID2, expect_digest=zeros))
    _raises("NF-WOB-004", lambda: wo.open_(root, "winC", OID, at=AT["conflict_a"], expect_digest=zeros))
    _raises("NF-WOB-004", lambda: wo.conflicts(root, OID, expect_digest=zeros))
    assert not (root / "window-sessions" / "winC.json").exists()
    _raises("NF-WOB-004", lambda: wo.resolve(root, CID2, "current", by="human:alice", reason="有效原因", at=AT["resolve"], expect_digest=zeros))
    assert c2path.read_bytes() == before_c2 and opath.read_bytes() == before_obj
    # commit --expect-digest 不符：004 且零写、不建冲突
    cdir_before = sorted(p.name for p in (root / "window-conflicts").glob("*.json"))
    _raises("NF-WOB-004", lambda: wo.commit(root, "winB", OID, str(FX / "definitions" / "win_a_again.json"), at=AT["conflict_a"], expect_digest=zeros))
    assert sorted(p.name for p in (root / "window-conflicts").glob("*.json")) == cdir_before
    assert opath.read_bytes() == before_obj
    # verify 指定 target --expect-digest 不符 → state stale；CLI 004
    rep = wo.verify(root, CID2, expect_digest=zeros)
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["verified"] is False and rep["counts"] == {"items": 1, "current": 0, "stale": 1, "invalid": 0}
    assert any(i["code"] == "expected_digest_mismatch" and i["kind"] == "stale" for i in rep["items"][0]["issues"])
    env = _err(_cli(root, "verify", CID2, "--expect-digest", zeros), "NF-WOB-004")
    assert env["result"]["state"] == "stale"
    eg = _err(_cli(root, "get", OID, "--expect-digest", zeros), "NF-WOB-004")
    assert eg["result"]["kind"] == "object" and eg["result"]["state"] == "current" and eg["result"]["issues"] == []
    _raises("NF-WOB-001", lambda: wo.verify(root, expect_digest=zeros))
    _raises("NF-WOB-001", lambda: wo.get(root, OID, expect_digest="xyz"))
    assert opath.read_bytes() == before_obj and c2path.read_bytes() == before_c2
    # open 冲突过期：对象前进到 v3（winB 重新 open 后提交成功），旧 open 冲突 stale
    case2 = _conflict_root(tmp_path, "stale2")
    root2, oid, cid = case2["root"], case2["oid"], case2["cid"]
    op2 = root2 / EX["object"]["path"]
    cp2 = root2 / case2["conflict_path"]
    cbytes = cp2.read_bytes()
    re = wo.open_(root2, "winB", oid, at="2026-12-19T14:05:30Z")
    _validate("open", re)
    assert re["action"] == "opened" and re["base_version"] == 2
    ca = wo.commit(root2, "winB", oid, str(FX / "definitions" / "win_b.json"), at="2026-12-19T14:06:00Z")
    _validate("operation", ca)
    assert ca["action"] == "commit" and ca["object_version"] == 3 and ca["conflict"] is None
    o2bytes = op2.read_bytes()
    assert loads_strict(o2bytes)["content"] == SPECS["win_b"]
    rshow = _raises("NF-WOB-004", lambda: wo.show_conflict(root2, cid))
    assert isinstance(rshow.result, dict) and rshow.result["state"] == "stale"
    assert _raises("NF-WOB-004", lambda: wo.resolve(root2, cid, "current", by="human:alice", reason="旧冲突", at="2026-12-19T14:07:00Z"))
    assert _raises("NF-WOB-004", lambda: wo.resolve(root2, cid, "proposed", by="human:alice", reason="旧冲突", at="2026-12-19T14:07:00Z"))
    assert cp2.read_bytes() == cbytes and op2.read_bytes() == o2bytes
    rv = wo.verify(root2, cid)
    _validate("verify", rv)
    assert rv["state"] == "stale" and rv["items"][0]["valid"] is True
    assert any(i["code"] == "object_advanced" and i["kind"] == "stale" for i in rv["items"][0]["issues"])
    assert _err(_cli(root2, "show-conflict", cid), "NF-WOB-004")["result"] is not None
    assert _err(_cli(root2, "verify", cid), "NF-WOB-004")["result"]["state"] == "stale"
    allv = wo.verify(root2)
    _validate("verify", allv)
    assert allv["state"] == "stale" and allv["counts"]["stale"] == 1 and allv["counts"]["invalid"] == 0
    cfs = wo.conflicts(root2, oid)
    _validate("conflicts", cfs)
    assert cfs["counts"] == {"total": 1, "open": 0, "resolved": 0, "stale": 1, "invalid": 0}
    assert cfs["conflicts"][0]["state"] == "stale" and cfs["conflicts"][0]["conflict_status"] == "open"
    assert cfs["conflicts"][0]["prompt"] is None
    # winB 基于 v3 再提交 → v4；winA 旧会话 base 2 再提交 → 新冲突 seq2（current v4），对象不被覆盖
    cb = wo.commit(root2, "winB", oid, str(FX / "definitions" / "win_a_again.json"), at="2026-12-19T14:08:00Z")
    _validate("operation", cb)
    assert cb["action"] == "commit" and cb["object_version"] == 4 and cb["object"]["content"] == SPECS["win_a_again"]
    o4bytes = op2.read_bytes()
    exc = _raises("NF-WOB-006", lambda: wo.commit(root2, "winA", oid, str(FX / "definitions" / "win_a.json"), at="2026-12-19T14:09:00Z"))
    nconf = exc.result["conflict"]
    _validate("conflict", nconf)
    assert exc.result["conflict_id"] == nconf["id"] != cid and nconf["seq"] == 2
    assert nconf["base_version"] == 2 and nconf["current_version"] == 4 and nconf["window"] == "winA"
    assert nconf["base_content"] == SPECS["win_a"] and nconf["current_content"] == SPECS["win_a_again"]
    assert nconf["proposed_content"] == SPECS["win_a"] and op2.read_bytes() == o4bytes
    assert [l["field"] for l in nconf["locations"]] == ["body"]
    assert nconf["locations"][0]["line_ranges"] == {"base": {"start": 1, "end": 3}, "current": {"start": 1, "end": 4}, "proposed": {"start": 1, "end": 3}}
    cfs2 = wo.conflicts(root2, oid)
    _validate("conflicts", cfs2)
    assert cfs2["counts"] == {"total": 2, "open": 1, "resolved": 0, "stale": 1, "invalid": 0}
    # 提交边界：未 open 且无显式 base → 005；--base-version 与会话不一致 → 005；超过当前 → 005；非法 → 001；无变化 → 005
    root3 = tmp_path / "edges"
    init = wo.init(root3, EX["name"], str(FX / "definitions" / "initial.json"), at=AT["init"])
    oid3 = init["object_id"]
    zero_snap = _snap(root3)
    _raises("NF-WOB-005", lambda: wo.commit(root3, "winX", oid3, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"]))
    _raises("NF-WOB-005", lambda: wo.commit(root3, "winX", oid3, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"], base_version=9))
    _raises("NF-WOB-001", lambda: wo.commit(root3, "winX", oid3, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"], base_version=0))
    _raises("NF-WOB-001", lambda: wo.commit(root3, "winX", oid3, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"], base_version="abc"))
    _raises("NF-WOB-001", lambda: wo.open_(root3, "init", oid3, at=AT["open_a"]))
    _raises("NF-WOB-001", lambda: wo.open_(root3, "bad win", oid3, at=AT["open_a"]))
    _snap3 = _snap(root3)
    assert _snap(root3) == zero_snap
    wo.open_(root3, "winA", oid3, at=AT["open_a"])
    _raises("NF-WOB-005", lambda: wo.commit(root3, "winA", oid3, str(FX / "definitions" / "initial.json"), at=AT["commit_a"]))  # 无变化
    _raises("NF-WOB-005", lambda: wo.commit(root3, "winA", oid3, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"], base_version=2))
    assert loads_strict((root3 / EX["object"]["path"]).read_bytes())["version"] == 1
    # 显式 base 与会话一致时可用
    ca3 = wo.commit(root3, "winA", oid3, str(FX / "definitions" / "win_a.json"), at=AT["commit_a"], base_version=1)
    _validate("operation", ca3)
    assert ca3["action"] == "commit" and ca3["object_version"] == 2
    # 引用对象缺失：冲突/会话 state stale
    root4 = _fresh_root(tmp_path, "missingobj")
    (root4 / EX["object"]["path"]).unlink()
    rvc = wo.verify(root4, CID2)
    _validate("verify", rvc)
    assert rvc["state"] == "stale" and any(i["code"] == "object_missing" for i in rvc["items"][0]["issues"])
    assert _err(_cli(root4, "show-conflict", CID2), "NF-WOB-004")["result"] is not None
    rvs = wo.verify(root4, "window-sessions/winA.json")
    assert rvs["state"] == "stale"
    assert wo.verify(root4)["state"] == "stale"


# --------------------------------------------------------------------------- T13
def test_t13_cli_subprocess_envelopes_human_prompt_and_input_validation(tmp_path: Path) -> None:
    root = tmp_path / "cliroot"
    init_file = str(FX / "definitions" / "initial.json")
    r = run_cli("--json", "window-object", "init", "--name", EX["name"], "--content", init_file, "--at", AT["init"], "--root", str(root))
    env = r.envelope()
    out = env["result"]
    _validate("operation", out)
    assert out["action"] == "init" and out["object_id"] == OID and out["object_version"] == 1
    assert (root / EX["object"]["path"]).is_file()
    # 人类 init 输出 + 同参 already
    rh = run_cli("window-object", "init", "--name", EX["name"], "--content", init_file, "--at", AT["init"], "--root", str(root))
    assert rh.returncode == 0 and "window-object already" in rh.stdout and OID in rh.stdout and "object_digest=" in rh.stdout
    # open（--root 放子命令后）与 get（--root 放 window-object 后）
    for win, at_v in (("winA", AT["open_a"]), ("winB", AT["open_b"])):
        ro = run_cli("--json", "window-object", "open", "--window", win, "--object", OID, "--at", at_v, "--root", str(root))
        eo = ro.envelope()
        _validate("open", eo["result"])
        assert eo["result"]["window"] == win and eo["result"]["base_version"] == 1
    rg = run_cli("--json", "window-object", "--root", str(root), "get", OID)
    eg = rg.envelope()
    _validate("show", eg["result"])
    assert eg["result"]["current_version"] == 1 and eg["result"]["content"] == SPECS["initial"]
    # winA commit v2
    rc = run_cli("--json", "window-object", "commit", "--window", "winA", "--object", OID, "--proposed", str(FX / "definitions" / "win_a.json"), "--at", AT["commit_a"], "--root", str(root))
    ec = rc.envelope()
    _validate("operation", ec["result"])
    assert ec["result"]["action"] == "commit" and ec["result"]["object_version"] == 2
    opath = root / EX["object"]["path"]
    v2bytes = opath.read_bytes()
    # winB stale commit：exit1 NF-WOB-006；result 带 conflict/prompt；对象字节不变
    rb = run_cli("--json", "window-object", "commit", "--window", "winB", "--object", OID, "--proposed", str(FX / "definitions" / "win_b.json"), "--at", AT["conflict_b"], "--root", str(root))
    eb = rb.envelope()
    assert eb["ok"] is False and eb["exit"] == 1 and eb["error"]["code"] == "NF-WOB-006"
    assert eb["error"]["fix"] and "resolve" in eb["error"]["fix"]
    bres = eb["result"]
    _validate("operation", bres)
    assert bres["action"] == "conflict" and bres["conflict_id"] == CID1 and bres["object_version"] == 2
    assert bres["conflict"]["status"] == "open" and opath.read_bytes() == v2bytes
    prompt = bres["human"]
    for token in ("冲突", "winB", "winA", AT["conflict_b"], AT["commit_a"], "/content/body", "/content/title", CID1, "human:", "--reason"):
        assert token in prompt, token
    # 人类模式：stderr 含冲突提示/修复指引；stdout 为 pretty JSON result；对象仍不变
    rbh = run_cli("window-object", "commit", "--window", "winB", "--object", OID, "--proposed", str(FX / "definitions" / "win_b.json"), "--at", AT["conflict_b"], "--root", str(root))
    assert rbh.returncode == 1 and rbh.stderr.startswith("错误 NF-WOB-006:")
    for token in ("冲突", "winB", "winA", "/content/body", CID1, "human:", "resolve", "修复:"):
        assert token in rbh.stderr, token
    assert CID1 in rbh.stdout and opath.read_bytes() == v2bytes
    # 参数/策略错误：缺 by、缺 reason、机器 by、错 choice 都拒且不改
    cpath = root / "window-conflicts" / (CID1 + ".json")
    csnap = cpath.read_bytes()
    e1 = run_cli("--json", "window-object", "resolve", CID1, "--choice", "current", "--reason", "有效原因", "--root", str(root)).envelope()
    assert e1["ok"] is False and e1["exit"] == 1 and e1["error"]["code"] == "NF-WOB-005"
    e2 = run_cli("--json", "window-object", "resolve", CID1, "--choice", "current", "--by", "human:alice", "--root", str(root)).envelope()
    assert e2["exit"] == 1 and e2["error"]["code"] == "NF-WOB-005"
    e3 = run_cli("--json", "window-object", "resolve", CID1, "--choice", "current", "--by", "ai:bot", "--reason", "机器决定", "--root", str(root)).envelope()
    assert e3["exit"] == 1 and e3["error"]["code"] == "NF-WOB-005"
    e4 = run_cli("--json", "window-object", "resolve", CID1, "--choice", "merged", "--by", "human:alice", "--reason", "原因", "--root", str(root)).envelope()
    assert e4["exit"] == 1 and e4["error"]["code"] == "NF-WOB-001"
    e5 = run_cli("--json", "window-object", "resolve", CID1, "--choice", "current", "--by", "human:alice", "--reason", "   ", "--root", str(root)).envelope()
    assert e5["exit"] == 1 and e5["error"]["code"] == "NF-WOB-005"
    assert cpath.read_bytes() == csnap and opath.read_bytes() == v2bytes
    # show-conflict / resolve 成功 / get 旧版本 / conflicts --object / verify / list
    rsc = run_cli("--json", "window-object", "show-conflict", CID1, "--root", str(root))
    esc = rsc.envelope()
    _validate("conflict_show", esc["result"])
    assert esc["result"]["conflict"]["status"] == "open" and "winB" in esc["result"]["human"]
    rs = run_cli("--json", "window-object", "resolve", CID1, "--choice", "proposed", "--by", "human:alice", "--reason", "采纳 winB 的标题与正文修改（含新增行）", "--at", AT["resolve"], "--root", str(root))
    es = rs.envelope()
    _validate("operation", es["result"])
    assert es["result"]["action"] == "resolved" and es["result"]["object_version"] == 3 and es["result"]["choice"] == "proposed"
    rv1 = run_cli("--json", "window-object", "get", OID, "--version", "1", "--root", str(root)).envelope()
    _validate("show", rv1["result"])
    assert rv1["result"]["content"] == SPECS["initial"] and rv1["result"]["is_current"] is False
    rv3 = run_cli("--json", "window-object", "get", OID, "--root", str(root)).envelope()
    _validate("show", rv3["result"])
    assert rv3["result"]["content"] == SPECS["win_b"] and rv3["result"]["selected_version"] == 3
    rcf = run_cli("--json", "window-object", "conflicts", "--object", OID, "--root", str(root)).envelope()
    _validate("conflicts", rcf["result"])
    assert rcf["result"]["count"] == 1 and rcf["result"]["counts"]["resolved"] == 1
    rcfh = run_cli("window-object", "conflicts", OID, "--status", "resolved", "--root", str(root))
    assert rcfh.returncode == 0 and CID1 in rcfh.stdout and "resolved=1" in rcfh.stdout
    rver = run_cli("--json", "window-object", "verify", "--root", str(root)).envelope()
    _validate("verify", rver["result"])
    assert rver["result"]["state"] == "current" and rver["result"]["counts"] == {"items": 4, "current": 4, "stale": 0, "invalid": 0}
    rvh = run_cli("window-object", "verify", "--root", str(root))
    assert rvh.returncode == 0 and "window-object verify" in rvh.stdout and "verified=true" in rvh.stdout and "verify_digest=" in rvh.stdout
    rlist = run_cli("--json", "window-object", "list", "--root", str(root)).envelope()
    _validate("list", rlist["result"])
    assert rlist["result"]["count"] == 1 and rlist["result"]["objects"][0]["version"] == 3
    # 缺目标 002；verify 路径目标；错误信封字段齐全
    em = run_cli("--json", "window-object", "get", "wob_" + "0" * 16, "--root", str(root)).envelope()
    assert em["exit"] == 2 and em["error"]["code"] == "NF-WOB-002" and em["error"]["fix"]
    em2 = run_cli("--json", "window-object", "show-conflict", "wcf_" + "0" * 16, "--root", str(root)).envelope()
    assert em2["exit"] == 2 and em2["error"]["code"] == "NF-WOB-002"
    evbad = run_cli("--json", "window-object", "verify", OID, "--expect-digest", "xyz", "--root", str(root)).envelope()
    assert evbad["exit"] == 1 and evbad["error"]["code"] == "NF-WOB-001"
    evpath = run_cli("--json", "window-object", "verify", "window-sessions/winA.json", "--root", str(root)).envelope()
    _validate("verify", evpath["result"])
    assert evpath["result"]["scope"] == "one" and evpath["result"]["state"] == "current"
    # init 输入/JSON/content 编码验证（全部零写、不建 root）
    badroot = tmp_path / "never"
    good = SPECS["initial"]
    def rawfile(name: str, data: bytes) -> str:
        p = tmp_path / "badinputs" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return str(p)
    bad_json = rawfile("bad.json", b"{not json")
    float_json = rawfile("float.json", b'{"title":1.5}')
    list_json = rawfile("list.json", b"[]")
    empty_json = rawfile("empty.json", b"{}")
    nonstr = rawfile("nonstr.json", b'{"title":1}')
    badfield = rawfile("badfield.json", b'{"bad field":"x"}')
    cr = rawfile("cr.json", b'{"title":"a\\rb"}')
    bom = rawfile("bom.json", BOM + b'{"title":"x"}')
    dup = rawfile("dup.json", b'{"title":"a","title":"b"}')
    nul = rawfile("nul.json", b'{"title":"a\\u0000b"}')
    toobig = rawfile("big.json", b'{"title":"' + b"a" * 20001 + b'"}')
    for path in (bad_json, float_json, list_json, empty_json, nonstr, badfield, cr, bom, dup, nul, toobig):
        _raises("NF-WOB-001", lambda path=path: wo.init(badroot, EX["name"], path, at=AT["init"]))
    _raises("NF-WOB-002", lambda: wo.init(badroot, EX["name"], str(tmp_path / "nope.json"), at=AT["init"]))
    _raises("NF-WOB-001", lambda: wo.init(badroot, " x", init_file, at=AT["init"]))
    _raises("NF-WOB-001", lambda: wo.init(badroot, "bad\tname", init_file, at=AT["init"]))
    _raises("NF-WOB-001", lambda: wo.init(badroot, EX["name"], init_file, at="2026-13-99T99:00:00Z"))
    _raises("NF-WOB-001", lambda: wo.init(badroot, EX["name"], init_file, at="yesterday"))
    assert not badroot.exists()
    # stdin 模式可读（-）
    rstdin = run_cli("--json", "window-object", "init", "--name", "stdin-object", "--content", "-", "--at", AT["init"], "--root", str(tmp_path / "stdinroot"),
                     stdin=canonical_bytes(good) + b"\n")
    est = rstdin.envelope()
    _validate("operation", est["result"])
    assert est["result"]["action"] == "init" and est["result"]["object"]["content"] == good


# --------------------------------------------------------------------------- T14
def test_t14_perf_hygiene_no_temp_regression_subcommands(tmp_path: Path) -> None:
    # 读/校验/冲突列表性能（fixture 副本：1 对象 3 版本 + 2 冲突 + 2 会话）
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh_root(tmp_path, "perf")
    t0 = time.perf_counter()
    for k in range(30):
        g = wo.get(root, OID, version=(k % 3) + 1)
        assert g["selected_version"] == (k % 3) + 1
        assert g["show_digest"] == digest({kk: vv for kk, vv in g.items() if kk not in ("show_digest", "human")})
    for k in range(20):
        cf = wo.conflicts(root, OID)
        assert cf["count"] == 2 and cf["counts"]["open"] == 1 and cf["counts"]["resolved"] == 1
    for k in range(8):
        rep = wo.verify(root)
        assert rep["state"] == "current" and rep["counts"]["items"] == 5
    for k in range(10):
        sc = wo.show_conflict(root, CID2 if k % 2 else CID1)
        assert sc["id"] == (CID2 if k % 2 else CID1) and sc["verified"] is True
    # 写路径性能：交替成功提交与旧 base 冲突（8 轮，对象最终 v9）
    root2 = tmp_path / "perfwrite"
    inputs = tmp_path / "perfinputs"
    inputs.mkdir()
    contents = []
    for k in range(8):
        content = {"title": "版本标题 %d" % k, "body": "第一行\n第二行 %d\n第三行" % k, "footer": "尾注"}
        path = _write_json(inputs / ("c%d.json" % k), content)
        contents.append(str(path))
    init = wo.init(root2, "性能对象", str(FX / "definitions" / "initial.json"), at=AT["init"])
    oid2 = init["object_id"]
    wo.open_(root2, "winA", oid2, at=AT["open_a"])
    wo.open_(root2, "winB", oid2, at=AT["open_b"])
    for k in range(8):
        minute = 10 + k * 2
        at_a = "2026-12-19T15:%02d:00Z" % minute
        at_b = "2026-12-19T15:%02d:30Z" % (minute + 1)
        wo.open_(root2, "winA", oid2, at=at_a)
        ca = wo.commit(root2, "winA", oid2, contents[k], at=at_a)
        assert ca["action"] == "commit" and ca["object_version"] == k + 2
        with pytest.raises(AppError) as ei:
            wo.commit(root2, "winB", oid2, contents[k], at=at_b)
        assert ei.value.code == "NF-WOB-006" and ei.value.result["object_version"] == k + 2
        assert ei.value.result["conflict"]["status"] == "open"
    final = wo.get(root2, oid2)
    assert final["current_version"] == 9 and len(final["object"]["history"]) == 9
    assert final["content"] == loads_strict(Path(contents[-1]).read_bytes())
    assert len(list((root2 / "window-conflicts").glob("*.json"))) == 8
    assert wo.verify(root2, oid2)["state"] == "current"
    wo.verify(root2)
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_71_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 无临时残留 / undefined/temp
    for r in (root, root2):
        assert not any(".tmp." in p.name for p in r.rglob("*")), "无临时残留"
        for p in r.rglob("*"):
            assert "undefined" not in p.name.lower() and p.name not in ("temp.json", "temp", "tmp", "undefined.json")
    for base in (FX, SCHEMA_ROOT):
        for p in sorted(base.rglob("*")):
            assert "undefined" not in p.name.lower() and p.name not in ("temp.json", "temp", "tmp", "undefined.json")
            assert ".tmp." not in p.name
    # hygiene：本任务新写/修改文本全部 UTF-8 无 BOM + LF（无裸 CR）
    app_files = [MODULE, CMD_MODULE, CLI_FILE, TEST_FILE, CLI_DOC, PLAN_DOC, CODES_FILE, FX / "examples.json"]
    app_files += sorted(p for p in FX.rglob("*") if p.is_file())
    app_files += sorted(SCHEMA_ROOT.glob("*.json"))
    for path in app_files:
        data = path.read_bytes()
        assert not data.startswith(BOM), "%s 带 BOM" % path
        assert b"\r\n" not in data, "%s 用了 CRLF" % path
        data.decode("utf-8")
        assert b"\r" not in data, "%s 含裸 CR" % path
    # 回归：既有子命令仍在同一 parser；fixture root 仍全 current；旧 V7-70 视图 fixture 仍 current
    main_sub = nf_cli.build_parser()._subparsers._group_actions[0].choices
    for name in ("window-object", "side-by-side", "undo-tree", "session-snapshot", "workspace-layout", "collab-edit", "task-thread", "source-coloring"):
        assert name in main_sub, name
    assert wo.verify(ROOT_FX)["state"] == "current" and wo.list_objects(ROOT_FX)["count"] == 1
    assert wo.conflicts(ROOT_FX)["counts"] == {"total": 2, "open": 1, "resolved": 1, "stale": 0, "invalid": 0}
    # 本任务 e2e 恰好 14 道
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    perf_gate.enforce(perf_results)
