"""V7-68 会话快照（nf-session-snapshot/1）e2e（14 道）。

T01 6 份 closed schema / NF-SSN-001..005 / 5 子命令 + 纯 Python AST / docs §130 / plan §10 / 恰好 14 道 / 无 sleep；
T02 fixtures 按最终 LF 磁盘字节摘要 + verify/list/show/restore + 三份 corrupt fixture；
T03 save 完整工作现场（>=3 tabs/每 tab selected+scroll/panel open+width/expanded nodes）+ 非法 scene/name 零写；
T04 新进程 CLI restore 逐字段精确等价（tab 顺序/active/selected/scroll top-left-anchor/panels open-width-collapsed/expanded）+ 摘要一致；
T05 保存后改 live scene/其他快照不影响已存；T06 多 name 独立互不串；
T07 重名冲突 NF-SSN-005 零写 / 幂等 already / --overwrite 归档旧字节写新历史 / 覆盖损坏文件也归档；
T08 坏 JSON/坏 schema/缺字段 → restore 不返回半残 scene（003）、list 标 corrupt、原文件不删不改；
T09 tamper（scene/name/id/created_at/workspace_id/version/digests/缺多字段/重签后语义非法）+ stale 004；
T10 fallback good / default 安全现场 / missing / fallback 自身坏或缺失 / restore default；
T11 list/show/verify 摘要、空 root 不建目录、history_count；
T12 真实 CLI 子进程 --json 单行信封/人类输出/--root 前后/stdin/exit+fix；
T13 性能（24 tabs 大场景 20 次 save+restore 等 <20s）+ LF 无 BOM + 无 temp/undefined；
T14 固定 --at 重建 fixtures 字节一致 + hygiene + V7-63/V7-66/V7-67 回归 + 恰好 14 道。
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

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import collab_edit as ce  # noqa: E402
from nf_app import session_snapshot as ss  # noqa: E402
from nf_app import task_thread as tt  # noqa: E402
from nf_app import undo_tree as ut  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "session_snapshot"
ROOT_FX = FX / "root"
SCENES_DIR = FX / "scenes"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCENE_A_V1 = json.loads((FX / "scenes" / "work-a-v1.scene.json").read_text(encoding="utf-8"))
SCENE_A = json.loads((FX / "scenes" / "work-a.scene.json").read_text(encoding="utf-8"))
SCENE_B = json.loads((FX / "scenes" / "work-b.scene.json").read_text(encoding="utf-8"))
SCENE_N = json.loads((FX / "scenes" / "night-review.scene.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "session_snapshot"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-68_SESSION_SNAPSHOT_TOP_BENCHMARK.md"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
MODULE = CLI_DIR / "nf_app" / "session_snapshot.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "session_snapshot_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
CODES = {c["code"]: c for c in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
SS_CODES = ["NF-SSN-%03d" % i for i in range(1, 6)]
SS_EXITS = {"NF-SSN-001": 1, "NF-SSN-002": 2, "NF-SSN-003": 3, "NF-SSN-004": 3, "NF-SSN-005": 1}
SUBS = ["save", "restore", "list", "show", "verify"]
FORBIDDEN_IMPORT = {
    "subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib",
    "telnetlib", "openai", "anthropic", "ctypes", "asyncio", "threading", "multiprocessing",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
_CACHED_PARSER = None
VALID_NAMES = ["night-review", "work-a", "work-b"]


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
    base = ["session-snapshot"] if human else ["--json", "session-snapshot"]
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == SS_EXITS[code], (code, env, res.stderr[:800])
    assert env["error"]["code"] == code, env["error"]
    return env


def _raises(code: str, fn) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.exit == SS_EXITS[code]
    return ei.value


def _v(key: str) -> Draft202012Validator:
    v = VALIDATORS.get(key)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / ss.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: [str(x) for x in e.absolute_path])
    assert not errs, (key, [(list(map(str, e.absolute_path)), e.message[:240]) for e in errs[:5]])


def _spath(root: Path, name: str) -> Path:
    return root / "session-snapshots" / (name + ".json")


def _doc(root: Path, name: str) -> dict:
    return loads_strict(_spath(root, name).read_bytes())


def _write_doc(root: Path, name: str, doc: dict) -> None:
    _spath(root, name).write_bytes(canonical_bytes(doc))


def _snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _resign(doc: dict) -> dict:
    doc["scene_digest"] = digest(doc["scene"])
    doc["id"] = "ssn_" + digest({
        "schema": "nf-session-snapshot-id/1", "name": doc["name"], "created_at": doc["created_at"],
        "scene_digest": doc["scene_digest"],
    })[:16]
    doc["snapshot_digest"] = digest({k: v for k, v in doc.items() if k != "snapshot_digest"})
    return doc


def _save(root: Path, name: str, scene: dict, at: str = "2026-12-19T10:00:00Z", **kw) -> dict:
    return ss.save(root, name, copy.deepcopy(scene), at=at, **kw)


def _fresh(tmp_path: Path, label: str):
    root = tmp_path / label
    r = _save(root, "work-a", SCENE_A, at=EX["at"]["work-a"])
    return root, r


# --------------------------------------------------------------------------- T01
def test_t01_schema_codes_cli_docs_ast_count() -> None:
    assert set(ss.SCHEMA_FILES) == {"record", "operation", "show", "restore", "list", "verify"}
    for key, fname in ss.SCHEMA_FILES.items():
        path = SCHEMA_ROOT / fname
        assert path.is_file(), path
        data = path.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, fname
        schema = json.loads(data.decode("utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object" and schema["additionalProperties"] is False, key
        Draft202012Validator.check_schema(schema)
    assert set(ss.SCHEMA_FILES.values()) == {p.name for p in SCHEMA_ROOT.iterdir() if p.is_file()}
    for code in SS_CODES:
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["message"] and row["fix"], code
        assert row["exit"] == SS_EXITS[code], code
    assert ss.SNAPSHOTS_DIR == "session-snapshots" and ss.HISTORY_DIR == "session-snapshot-history"
    assert ss.DEFAULT_NAME == "default"
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if a.dest == "command").choices["session-snapshot"]
    ssub = next(a for a in sub._actions if getattr(a, "dest", "") == "session_snapshot_cmd")
    assert set(ssub.choices) == set(SUBS), sorted(ssub.choices)
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 130. " in doc and "nf session-snapshot" in doc and "会话快照" in doc
    section = doc[doc.index("## 130. "):]
    for token in ["nf-session-snapshot/1", "nf-session-snapshot-operation/1", "nf-session-snapshot-show/1",
                  "nf-session-snapshot-restore/1", "nf-session-snapshot-list/1", "nf-session-snapshot-verify/1",
                  "save", "restore", "list", "show", "verify", "fallback", "default", "overwrite", "tamper", "stale",
                  "NF-SSN-001", "NF-SSN-005", "MCP/Studio 如实未做"]:
        assert token in section, token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan
    tail = plan[plan.rfind("## 10."):]
    for token in ["NF-SSN-001", "NF-SSN-005", "session_snapshot.py", "test_v7_68_e2e.py", "未接", "MCP/Studio 如实未做", "§130"]:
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
def test_t02_fixtures_lf_digests_verify_list_show_restore() -> None:
    disk = {p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()}
    assert disk == set(EX["files"]), (disk, set(EX["files"]))
    for rel, meta in EX["files"].items():
        data = (ROOT_FX / rel).read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, rel
        assert len(data) == meta["bytes"], rel
        assert hashlib.sha256(data).hexdigest() == meta["sha256"], rel
    assert EX["schema"] == "nf-session-snapshot-examples/1"
    for name, scene in [("work-a", SCENE_A), ("work-b", SCENE_B), ("night-review", SCENE_N), ("work-a-v1", SCENE_A_V1)]:
        assert EX["scenes"][name] == scene and digest(scene) == EX["scene_digests"][name]
        if name != "work-a-v1":
            raw = _spath(ROOT_FX, name).read_bytes()
            assert raw == canonical_bytes(loads_strict(raw))
            assert loads_strict(raw)["id"] == EX["ids"][name]
            assert loads_strict(raw)["snapshot_digest"] == EX["snapshot_digests"][name]
    assert EX["default"]["scene_digest"] == digest(ss.DEFAULT_SCENE)
    assert EX["default"]["snapshot_digest"] == ss.DEFAULT_SNAPSHOT["snapshot_digest"]
    assert EX["default"]["id"] == ss.DEFAULT_SNAPSHOT["id"]
    exdata = (FX / "examples.json").read_bytes()
    assert not exdata.startswith(BOM) and b"\r\n" not in exdata
    v = ss.verify(ROOT_FX)
    _validate("verify", v)
    assert v["scope"] == "all" and v["state"] == "corrupt" and v["valid"] is False and v["stale"] is False
    assert v["counts"] == {"snapshots": 6, "valid": 3, "corrupt": 3, "stale": 0}, v["counts"]
    assert v["checks"] == list(ss.CHECK_KEYS)
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    codes = {it["name"]: [i["code"] for i in it["issues"]] for it in v["items"]}
    assert "bad_json" in codes["broken"] and "schema_invalid" in codes["odd-schema"]
    assert "scene_digest_mismatch" in codes["tampered-notes"]
    for nm in VALID_NAMES:
        one = ss.verify(ROOT_FX, nm)
        _validate("verify", one)
        assert one["state"] == "valid" and one["counts"] == {"snapshots": 1, "valid": 1, "corrupt": 0, "stale": 0}
        assert one["items"][0]["snapshot_digest"] == EX["snapshot_digests"][nm]
    ls = ss.list_snapshots(ROOT_FX)
    _validate("list", ls)
    assert ls["count"] == 6 and ls["counts"] == {"snapshots": 6, "valid": 3, "corrupt": 3}
    assert ls["corrupt"] == sorted(EX["corrupt_names"]) == ["broken", "odd-schema", "tampered-notes"]
    assert ls["list_digest"] == digest({k: val for k, val in ls.items() if k != "list_digest"})
    items = {s["name"]: s for s in ls["snapshots"]}
    for nm in VALID_NAMES:
        it = items[nm]
        assert it["state"] == "valid" and it["valid"] is True and it["issues"] == []
        assert it["id"] == EX["ids"][nm] and it["snapshot_digest"] == EX["snapshot_digests"][nm]
        assert it["tab_count"] == len(EX["scenes"][nm]["tabs"]) and it["tab_count"] >= 3
        assert it["panel_count"] == len(EX["scenes"][nm]["panels"]) and it["expanded_count"] == len(EX["scenes"][nm]["expanded_nodes"])
        assert it["workspace_id"] == EX["workspace_id"][nm]
    assert items["work-a"]["history_count"] == 1 and items["work-b"]["history_count"] == 0
    for nm in EX["corrupt_names"]:
        assert items[nm]["state"] == "corrupt" and items[nm]["valid"] is False and items[nm]["issues"]
        assert items[nm]["snapshot_digest"] is None and items[nm]["tab_count"] is None
    sh = ss.show(ROOT_FX, "work-a")
    _validate("show", sh)
    assert sh["id"] == EX["ids"]["work-a"] and sh["snapshot"] == _doc(ROOT_FX, "work-a")
    assert sh["summary"] == {"tab_count": 3, "selected_total": 6, "panel_count": 3, "open_panel_count": 2, "expanded_count": 5, "history_count": 1}
    assert sh["history_files"] == [EX["history_ids"]["work-a"][0] + ".json"]
    assert sh["show_digest"] == digest({k: val for k, val in sh.items() if k != "show_digest"})
    shn = ss.show(ROOT_FX, "night-review")
    _validate("show", shn)
    assert shn["workspace_id"] == "ws-night-review" and shn["summary"]["history_count"] == 0
    r = ss.restore(ROOT_FX, "work-a")
    _validate("restore", r)
    assert r["state"] == "restored" and r["fallback_used"] is False and r["warnings"] == []
    assert r["scene"] == SCENE_A and r["scene_digest"] == EX["scene_digests"]["work-a"]
    assert r["snapshot_digest"] == EX["snapshot_digests"]["work-a"] and r["restore_digest"] == digest({k: val for k, val in r.items() if k != "restore_digest"})
    rn = ss.restore(ROOT_FX, "night-review")
    assert rn["scene"] == SCENE_N and rn["workspace_id"] == "ws-night-review" and rn["id"] == EX["ids"]["night-review"]
    # history archive is the v1 snapshot bytes
    hist_path = ROOT_FX / "session-snapshot-history" / "work-a" / (EX["history_ids"]["work-a"][0] + ".json")
    hist = loads_strict(hist_path.read_bytes())
    assert hist["scene"] == SCENE_A_V1 and hist["snapshot_digest"] == EX["snapshot_digests"]["work-a-v1"]


# --------------------------------------------------------------------------- T03
def test_t03_save_full_scene_and_invalid_rejections_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "save"
    scene = copy.deepcopy(SCENE_A)
    assert len(scene["tabs"]) == 3
    for tab in scene["tabs"]:
        assert isinstance(tab["selected_ids"], list) and tab["scroll"]["top"] >= 0
    assert any(p["open"] and "width" in p for p in scene["panels"]) and len(scene["expanded_nodes"]) >= 3
    res = ss.save(root, "work-a", scene, at="2026-12-19T13:05:00Z")
    _validate("operation", res)
    assert res["action"] == "saved" and res["written"] is True and res["already"] is False and res["overwrote"] is False
    assert res["name"] == "work-a" and res["created_at"] == "2026-12-19T13:05:00Z" and res["version"] == 1
    assert res["workspace_id"] is None and res["history_archived"] is None
    assert res["scene"] == scene and res["scene"] is not scene
    assert res["scene_digest"] == digest(scene) and res["tab_count"] == 3
    assert res["panel_count"] == 3 and res["expanded_count"] == 5 and res["selected_total"] == 6
    want_id = "ssn_" + digest({"schema": "nf-session-snapshot-id/1", "name": "work-a", "created_at": "2026-12-19T13:05:00Z", "scene_digest": digest(scene)})[:16]
    assert res["id"] == want_id and res["path"] == "session-snapshots/work-a.json"
    rec = _doc(root, "work-a")
    assert rec["snapshot_digest"] == digest({k: v for k, v in rec.items() if k != "snapshot_digest"}) == res["snapshot_digest"]
    assert set(rec) == {"schema", "id", "name", "created_at", "version", "scene", "scene_digest", "snapshot_digest"}
    raw = _spath(root, "work-a").read_bytes()
    assert raw == canonical_bytes(rec) and not raw.startswith(BOM) and b"\r\n" not in raw
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    assert ss.verify(root, "work-a")["state"] == "valid"
    rr = ss.restore(root, "work-a")
    assert rr["scene"] == scene and rr["snapshot_digest"] == res["snapshot_digest"]
    sh = ss.show(root, "work-a")
    assert sh["summary"]["selected_total"] == 6 and sh["summary"]["open_panel_count"] == 2
    # workspace_id + optional fields preserved (absent optional keys stay absent)
    resb = ss.save(root, "work-b", copy.deepcopy(SCENE_B), at="2026-12-19T13:06:00Z", workspace_id="ws-edit-desk")
    assert resb["workspace_id"] == "ws-edit-desk" and "workspace_id" in loads_strict(_spath(root, "work-b").read_bytes())
    rb = ss.restore(root, "work-b")
    assert rb["workspace_id"] == "ws-edit-desk" and rb["scene"] == SCENE_B
    lean = copy.deepcopy(SCENE_B)
    lean["tabs"][2]["scroll"] = {"top": 320}
    lean["tabs"][1].pop("active", None)
    lean["panels"][2] = {"id": "chat", "open": True}
    ss.save(root, "work-lean", lean, at="2026-12-19T13:09:00Z")
    rl = ss.restore(root, "work-lean")
    assert rl["scene"] == lean and rl["scene"]["tabs"][2]["scroll"] == {"top": 320}
    assert "left" not in rl["scene"]["tabs"][2]["scroll"] and "anchor" not in rl["scene"]["tabs"][2]["scroll"]
    assert "active" not in rl["scene"]["tabs"][1]
    assert rl["scene"]["panels"][2] == {"id": "chat", "open": True} and "width" not in rl["scene"]["panels"][2] and "collapsed" not in rl["scene"]["panels"][2]

    # ---- invalid scene/name/at/workspace: NF-SSN-001 zero write (no dir created)
    badroot = tmp_path / "bad"
    assert not badroot.exists()
    def bad_scene(mut) -> None:
        d = copy.deepcopy(SCENE_A)
        mut(d)
        with pytest.raises(AppError) as ei:
            ss.save(badroot, "work-a", d, at="2026-12-19T13:05:00Z")
        assert ei.value.code == "NF-SSN-001", (ei.value.code, ei.value.message)
        assert ei.value.exit == 1
        assert not (badroot / "session-snapshots").exists()
    bad_scene(lambda d: d.__setitem__("tabs", []))
    bad_scene(lambda d: d["tabs"][0].pop("selected_ids"))
    bad_scene(lambda d: d["tabs"][0].pop("scroll"))
    bad_scene(lambda d: d["tabs"][0]["scroll"].pop("top"))
    bad_scene(lambda d: d["tabs"][1].__setitem__("id", d["tabs"][0]["id"]))
    bad_scene(lambda d: d.__setitem__("active_tab", "ghost"))
    bad_scene(lambda d: d["tabs"][1].__setitem__("active", True))
    bad_scene(lambda d: d["tabs"][0]["scroll"].__setitem__("top", -1))
    bad_scene(lambda d: d["tabs"][0]["scroll"].__setitem__("left", 12.5))
    bad_scene(lambda d: d["panels"][0].__setitem__("width", 260.5))
    bad_scene(lambda d: d.__setitem__("extra", 1))
    bad_scene(lambda d: d["tabs"][0].__setitem__("bogus", True))
    bad_scene(lambda d: d["panels"][1].__setitem__("id", d["panels"][0]["id"]))
    bad_scene(lambda d: d["panels"][0].__setitem__("width", "260"))
    bad_scene(lambda d: d["tabs"][0].__setitem__("selected_ids", ["sp_2", "sp_2"]))
    bad_scene(lambda d: d.__setitem__("expanded_nodes", ["root", "root"]))
    bad_scene(lambda d: d.__setitem__("selected_ids", "x"))
    bad_scene(lambda d: d["tabs"][0]["scroll"].__setitem__("anchor", 3))
    bad_scene(lambda d: d["tabs"][0].__setitem__("title", ""))
    bad_scene(lambda d: d["tabs"][0].__setitem__("object_ref", "x" * 501))
    bad_scene(lambda d: d.__setitem__("panels", "nope"))
    bad_scene(lambda d: d["tabs"][0].__setitem__("active", "yes"))
    for nm in ["../x", "a/b", "", "default", "DEFAULT", "CON", "nul", "COM1", "x.", "a b", "a..b", "-x", "审阅", "x" * 65, "sub\\dir"]:
        with pytest.raises(AppError) as ei:
            ss.save(badroot, nm, copy.deepcopy(SCENE_A), at="2026-12-19T13:05:00Z")
        assert ei.value.code == "NF-SSN-001", (nm, ei.value.code)
        assert not (badroot / "session-snapshots").exists()
    for wsid in ["", "w" * 201, "x\ny"]:
        with pytest.raises(AppError) as ei:
            ss.save(badroot, "work-a", copy.deepcopy(SCENE_A), at="2026-12-19T13:05:00Z", workspace_id=wsid)
        assert ei.value.code == "NF-SSN-001" and not (badroot / "session-snapshots").exists()
    for at in ["not-a-date", "2026-12-19T13:05:00", "2026-13-99T99:99:99Z"]:
        with pytest.raises(AppError) as ei:
            ss.save(badroot, "work-a", copy.deepcopy(SCENE_A), at=at)
        assert ei.value.code == "NF-SSN-001" and not (badroot / "session-snapshots").exists()
    with pytest.raises(AppError) as ei:
        ss.save(badroot, "work-a", [1, 2, 3], at="2026-12-19T13:05:00Z")
    assert ei.value.code == "NF-SSN-001" and not (badroot / "session-snapshots").exists()
    with pytest.raises(AppError) as ei:
        ss.save(badroot, "work-a", {"tabs": [], "active_tab": "x", "panels": [], "expanded_nodes": []}, at="2026-12-19T13:05:00Z")
    assert ei.value.code == "NF-SSN-001"
    # valid safe names still work
    okroot = tmp_path / "oknames"
    for nm in ["a", "work-a", "night.review_2", "A1" * 16]:
        r = ss.save(okroot, nm, copy.deepcopy(SCENE_A), at="2026-12-19T13:05:00Z")
        assert r["action"] == "saved" and _spath(okroot, nm).is_file()


# --------------------------------------------------------------------------- T04
def test_t04_new_process_restore_exact_fields(tmp_path: Path) -> None:
    root = tmp_path / "restart"
    scene = copy.deepcopy(SCENE_B)
    scene["tabs"][0]["scroll"] = {"top": 1200, "left": 7, "anchor": "p12"}
    scene["panels"][0]["collapsed"] = True
    scene["expanded_nodes"] = ["root", "root/ch3", "root/ch3/sec-1"]
    saved = ss.save(root, "work-b", scene, at="2026-12-19T13:06:00Z", workspace_id="ws-edit-desk")
    item_path = tmp_path / "work-b.scene.json"
    item_path.write_bytes(json.dumps(scene, ensure_ascii=False).encode("utf-8"))
    r = run_cli("--json", "session-snapshot", "restore", "work-b", "--root", str(root))
    env = r.envelope()
    assert env["ok"] is True, env
    res = env["result"]
    _validate("restore", res)
    assert res["state"] == "restored" and res["restored"] is True and res["fallback_used"] is False
    assert res["name"] == "work-b" and res["requested"] == "work-b" and res["workspace_id"] == "ws-edit-desk"
    assert res["id"] == saved["id"] and res["snapshot_digest"] == saved["snapshot_digest"]
    assert res["scene_digest"] == digest(scene) == saved["scene_digest"]
    assert res["scene"] == scene
    assert json.dumps(res["scene"], ensure_ascii=False, sort_keys=True) == json.dumps(scene, ensure_ascii=False, sort_keys=True)
    # every field explicitly: tab order, active tab, per-tab selection, scroll top/left/anchor, panels open/width/collapsed, expanded nodes
    assert [t["id"] for t in res["scene"]["tabs"]] == ["tab-draft", "tab-diff", "tab-sources", "tab-preview"]
    assert res["scene"]["active_tab"] == "tab-diff"
    assert [t["active"] for t in res["scene"]["tabs"]] == [False, True, False, False]
    assert res["scene"]["tabs"][0]["selected_ids"] == ["para_12"]
    assert res["scene"]["tabs"][1]["selected_ids"] == ["df_3", "df_4", "df_5"]
    assert res["scene"]["tabs"][2]["selected_ids"] == [] and res["scene"]["tabs"][2]["scroll"]["top"] == 320
    assert res["scene"]["tabs"][3]["scroll"] == {"top": 0, "left": 0, "anchor": "top"}
    assert res["scene"]["tabs"][0]["scroll"] == {"top": 1200, "left": 7, "anchor": "p12"}
    assert res["scene"]["tabs"][0]["object_ref"] == "/docs/v7-68-draft"
    assert res["scene"]["panels"] == [
        {"id": "outline", "open": False, "width": 260, "collapsed": True},
        {"id": "review", "open": True, "width": 340, "collapsed": False},
        {"id": "chat", "open": True, "width": 300},
    ]
    assert res["scene"]["expanded_nodes"] == ["root", "root/ch3", "root/ch3/sec-1"]
    assert res["scene"]["selected_ids"] == ["df_3", "df_4", "df_5"]
    assert res["restore_digest"] == digest({k: v for k, v in res.items() if k != "restore_digest"})
    # independent second process shows same digests / list summary
    sh = _ok(run_cli("--json", "session-snapshot", "show", "work-b", "--root", str(root)))
    _validate("show", sh)
    assert sh["snapshot_digest"] == saved["snapshot_digest"] and sh["snapshot"]["scene"] == scene
    ls = _ok(run_cli("--json", "session-snapshot", "list", "--root", str(root)))
    _validate("list", ls)
    assert ls["count"] == 1 and ls["snapshots"][0]["state"] == "valid" and ls["snapshots"][0]["id"] == saved["id"]
    assert ls["snapshots"][0]["tab_count"] == 4 and ls["snapshots"][0]["panel_count"] == 3 and ls["snapshots"][0]["expanded_count"] == 3
    assert ls["snapshots"][0]["scene_digest"] == saved["scene_digest"]
    # in-process module restore identical
    assert ss.restore(root, "work-b")["scene"] == scene


# --------------------------------------------------------------------------- T05
def test_t05_saved_isolated_from_live_scene_and_other_saves(tmp_path: Path) -> None:
    root = tmp_path / "iso"
    live = copy.deepcopy(SCENE_A)
    original = copy.deepcopy(SCENE_A)
    before = _snapshot(root) if root.exists() else {}
    r1 = ss.save(root, "work-a", live, at="2026-12-19T13:05:00Z")
    _validate("operation", r1)
    d1 = r1["snapshot_digest"]
    file_bytes = _spath(root, "work-a").read_bytes()
    snap_after_save = _snapshot(root)
    # mutate caller live object aggressively
    live["tabs"][0]["title"] = "LIVE-MUTATED"
    live["tabs"][0]["selected_ids"].clear()
    live["tabs"][0]["scroll"]["top"] = 9999
    live["tabs"].pop()
    live["active_tab"] = "tab-notes"
    live["panels"][0]["open"] = False
    live["panels"][0]["width"] = 1
    live["expanded_nodes"].clear()
    live["selected_ids"].append("injected")
    live["extra"] = {"x": 1}
    # mutate returned result scene too
    r1["scene"]["tabs"][0]["title"] = "RETURNED-MUTATED"
    # save another snapshot with a different scene
    r2 = _save(root, "work-b", SCENE_B, at="2026-12-19T13:06:00Z")
    assert r2["snapshot_digest"] != d1
    # saved work-a bytes + restore are untouched
    assert _spath(root, "work-a").read_bytes() == file_bytes
    got = ss.restore(root, "work-a")
    assert got["scene"] == original
    assert got["scene_digest"] == digest(original) == r1["scene_digest"]
    assert got["snapshot_digest"] == d1
    assert got["scene"]["tabs"][0]["selected_ids"] == ["sp_2", "sp_7"]
    assert got["scene"]["tabs"][0]["scroll"] == {"top": 420, "left": 0, "anchor": "p3"}
    assert got["scene"]["panels"][0] == {"id": "outline", "open": True, "width": 260, "collapsed": False}
    assert got["scene"]["expanded_nodes"] == original["expanded_nodes"]
    assert "extra" not in got["scene"]
    # overwrite work-b only; work-a untouched; restoring after re-save still same
    _save(root, "work-b", SCENE_N, at="2026-12-19T13:07:00Z", overwrite=True)
    assert _spath(root, "work-a").read_bytes() == file_bytes
    assert ss.restore(root, "work-a")["scene"] == original
    assert ss.restore(root, "work-b")["scene"] == SCENE_N
    # a second save of work-a with the (now mutated) live scene conflicts unless overwrite; original stays
    env = _err(_cli(root, "save", "work-a", "--scene", str(_write_scene(tmp_path, "different.json", SCENE_B)), "--at", "2026-12-19T13:08:00Z"), "NF-SSN-005")
    assert _spath(root, "work-a").read_bytes() == file_bytes and ss.restore(root, "work-a")["scene"] == original
    assert _snapshot(root)["session-snapshots/work-a.json"] == snap_after_save["session-snapshots/work-a.json"]


def _write_scene(tmp_path: Path, fname: str, scene: dict) -> Path:
    p = tmp_path / fname
    p.write_bytes(json.dumps(scene, ensure_ascii=False).encode("utf-8"))
    return p


# --------------------------------------------------------------------------- T06
def test_t06_multiple_named_snapshots_independent(tmp_path: Path) -> None:
    root = tmp_path / "multi"
    ra = _save(root, "work-a", SCENE_A, at=EX["at"]["work-a"])
    rb = ss.save(root, "work-b", copy.deepcopy(SCENE_B), at=EX["at"]["work-b"], workspace_id="ws-edit-desk")
    rn = ss.save(root, "night-review", copy.deepcopy(SCENE_N), at=EX["at"]["night-review"], workspace_id="ws-night-review")
    _validate("operation", ra); _validate("operation", rb); _validate("operation", rn)
    assert len({ra["id"], rb["id"], rn["id"]}) == 3
    assert len({ra["scene_digest"], rb["scene_digest"], rn["scene_digest"]}) == 3
    ls = ss.list_snapshots(root)
    _validate("list", ls)
    assert [s["name"] for s in ls["snapshots"]] == ["night-review", "work-a", "work-b"]
    assert ls["count"] == 3 and ls["counts"] == {"snapshots": 3, "valid": 3, "corrupt": 0} and ls["corrupt"] == []
    ra2 = ss.restore(root, "work-a"); rb2 = ss.restore(root, "work-b"); rn2 = ss.restore(root, "night-review")
    assert ra2["scene"] == SCENE_A and rb2["scene"] == SCENE_B and rn2["scene"] == SCENE_N
    assert ra2["snapshot_digest"] == ra["snapshot_digest"] and rb2["snapshot_digest"] == rb["snapshot_digest"] and rn2["snapshot_digest"] == rn["snapshot_digest"]
    assert "tab-diff" not in [t["id"] for t in ra2["scene"]["tabs"]] and "tab-release" not in [t["id"] for t in rb2["scene"]["tabs"]]
    assert rb2["workspace_id"] == "ws-edit-desk" and rn2["workspace_id"] == "ws-night-review" and ra2["workspace_id"] is None
    bytes_a, bytes_b, bytes_n = _spath(root, "work-a").read_bytes(), _spath(root, "work-b").read_bytes(), _spath(root, "night-review").read_bytes()
    # overwrite only work-a -> work-b and night-review untouched, independent restore
    _save(root, "work-a", SCENE_N, at="2026-12-19T13:20:00Z", overwrite=True)
    assert _spath(root, "work-b").read_bytes() == bytes_b and _spath(root, "night-review").read_bytes() == bytes_n
    assert ss.restore(root, "work-b")["scene"] == SCENE_B and ss.restore(root, "night-review")["scene"] == SCENE_N
    assert ss.restore(root, "work-a")["scene"] == SCENE_N
    assert len(ss.show(root, "work-a")["history_files"]) == 1 and ss.show(root, "work-b")["history_files"] == []
    ls2 = ss.list_snapshots(root)
    assert ls2["counts"] == {"snapshots": 3, "valid": 3, "corrupt": 0}
    assert {s["name"]: s["history_count"] for s in ls2["snapshots"]} == {"work-a": 1, "work-b": 0, "night-review": 0}


# --------------------------------------------------------------------------- T07
def test_t07_overwrite_conflict_idempotent_and_history(tmp_path: Path) -> None:
    root = tmp_path / "overwrite"
    r1 = _save(root, "work-a", SCENE_A, at="2026-12-19T13:00:00Z")
    bytes1 = _spath(root, "work-a").read_bytes()
    # identical save idempotent (same content; --at different still already, keeps first created_at/id)
    r2 = _save(root, "work-a", SCENE_A, at="2026-12-19T13:00:00Z")
    r3 = _save(root, "work-a", SCENE_A, at="2026-12-19T13:30:00Z")
    for r in (r2, r3):
        _validate("operation", r)
        assert r["action"] == "already" and r["already"] is True and r["written"] is False and r["overwrote"] is False
        assert r["id"] == r1["id"] and r["snapshot_digest"] == r1["snapshot_digest"] and r["created_at"] == "2026-12-19T13:00:00Z"
        assert r["history_archived"] is None
    assert _spath(root, "work-a").read_bytes() == bytes1
    # different scene without --overwrite -> NF-SSN-005 zero write
    before = _snapshot(root)
    exc = _raises("NF-SSN-005", lambda: ss.save(root, "work-a", copy.deepcopy(SCENE_B), at="2026-12-19T13:40:00Z"))
    assert exc.result is None and "overwrite" in (exc.message or "")
    assert _snapshot(root) == before and not (root / "session-snapshot-history").exists()
    # different workspace_id only without --overwrite -> conflict
    with pytest.raises(AppError) as ei:
        ss.save(root, "work-a", copy.deepcopy(SCENE_A), at="2026-12-19T13:00:00Z", workspace_id="ws-other")
    assert ei.value.code == "NF-SSN-005" and _snapshot(root) == before
    # --overwrite archives old bytes then writes new snapshot
    o1 = ss.save(root, "work-a", copy.deepcopy(SCENE_B), at="2026-12-19T13:40:00Z", overwrite=True, workspace_id="ws-b")
    _validate("operation", o1)
    assert o1["action"] == "overwritten" and o1["written"] is True and o1["already"] is False and o1["overwrote"] is True
    assert o1["snapshot_digest"] != r1["snapshot_digest"] and o1["id"] != r1["id"]
    assert o1["history_archived"] == "session-snapshot-history/work-a/" + r1["id"] + ".json"
    hist1 = root / o1["history_archived"]
    assert hist1.read_bytes() == bytes1 and loads_strict(hist1.read_bytes())["snapshot_digest"] == r1["snapshot_digest"]
    assert loads_strict(hist1.read_bytes())["scene"] == SCENE_A
    assert ss.restore(root, "work-a")["scene"] == SCENE_B and ss.restore(root, "work-a")["workspace_id"] == "ws-b"
    assert ss.show(root, "work-a")["history_files"] == [r1["id"] + ".json"]
    assert ss.list_snapshots(root)["snapshots"][0]["history_count"] == 1
    # overwrite again -> second archive, first remains
    o1_bytes = _spath(root, "work-a").read_bytes()
    o2 = _save(root, "work-a", SCENE_N, at="2026-12-19T13:50:00Z", overwrite=True)
    assert o2["action"] == "overwritten" and o2["history_archived"] == "session-snapshot-history/work-a/" + o1["id"] + ".json"
    assert hist1.read_bytes() == bytes1 and (root / o2["history_archived"]).read_bytes() == o1_bytes
    assert len(ss.show(root, "work-a")["history_files"]) == 2
    assert ss.restore(root, "work-a")["scene"] == SCENE_N
    # corrupt existing file: default reject zero write; --overwrite archives corrupt bytes (not deleted silently)
    garbled = b'{"schema":"nf-session-snapshot/1","name":"broken"'
    _spath(root, "broken").write_bytes(garbled)
    before_broken = _snapshot(root)
    with pytest.raises(AppError) as ei:
        ss.save(root, "broken", copy.deepcopy(SCENE_A), at="2026-12-19T14:00:00Z")
    assert ei.value.code == "NF-SSN-005" and _snapshot(root) == before_broken
    oc = _save(root, "broken", SCENE_A, at="2026-12-19T14:00:00Z", overwrite=True)
    assert oc["action"] == "overwritten" and oc["overwrote"] is True
    carch = root / oc["history_archived"]
    assert oc["history_archived"].startswith("session-snapshot-history/broken/corrupt-")
    assert carch.read_bytes() == garbled
    assert ss.verify(root, "broken")["state"] == "valid" and ss.restore(root, "broken")["scene"] == SCENE_A
    # CLI-level conflict keeps bytes; CLI --overwrite writes
    sf = _write_scene(tmp_path, "scene-b.json", SCENE_B)
    env = _err(_cli(root, "save", "work-a", "--scene", str(sf), "--at", "2026-12-19T14:10:00Z"), "NF-SSN-005")
    assert env["error"]["fix"]
    assert ss.restore(root, "work-a")["scene"] == SCENE_N
    ok = _ok(_cli(root, "save", "work-a", "--scene", str(sf), "--at", "2026-12-19T14:20:00Z", "--overwrite"))
    _validate("operation", ok)
    assert ok["action"] == "overwritten" and ok["history_archived"] and len(ss.show(root, "work-a")["history_files"]) == 3


# --------------------------------------------------------------------------- T08
def test_t08_corrupt_json_schema_missing_field_fail_closed_list_marks(tmp_path: Path) -> None:
    root = tmp_path / "corrupt"
    _save(root, "work-a", SCENE_A, at=EX["at"]["work-a"])
    _save(root, "work-b", SCENE_B, at=EX["at"]["work-b"])
    good_a = _spath(root, "work-a").read_bytes()
    good_b = _spath(root, "work-b").read_bytes()
    # 1) bad JSON
    garbled = b'{"schema":"nf-session-snapshot/1","name":"garbled","scene":{"tabs":['
    _spath(root, "garbled").write_bytes(garbled)
    before = _snapshot(root)
    exc = _raises("NF-SSN-003", lambda: ss.restore(root, "garbled"))
    assert exc.result is not None and exc.result["state"] == "corrupt"
    assert exc.result["items"][0]["issues"][0]["code"] == "bad_json"
    assert "scene" not in exc.result and "scene" not in (exc.result["items"][0])
    with pytest.raises(AppError) as ei:
        ss.show(root, "garbled")
    assert ei.value.code == "NF-SSN-003" and ei.value.result and ei.value.result["state"] == "corrupt"
    assert _spath(root, "garbled").read_bytes() == garbled and _snapshot(root) == before
    ls = ss.list_snapshots(root)
    _validate("list", ls)
    items = {s["name"]: s for s in ls["snapshots"]}
    assert items["garbled"]["state"] == "corrupt" and items["garbled"]["valid"] is False
    assert items["garbled"]["issues"][0]["code"] == "bad_json" and items["garbled"]["id"] is None
    assert ls["counts"] == {"snapshots": 3, "valid": 2, "corrupt": 1} and ls["corrupt"] == ["garbled"]
    vr = ss.verify(root, "garbled")
    _validate("verify", vr)
    assert vr["state"] == "corrupt" and vr["counts"] == {"snapshots": 1, "valid": 0, "corrupt": 1, "stale": 0}
    env = _err(_cli(root, "verify", "garbled"), "NF-SSN-003")
    assert env["result"]["state"] == "corrupt" and env["result"]["items"][0]["issues"][0]["code"] == "bad_json"
    # 2) bad schema (schema name changed) + name field mismatch
    doc = _doc(root, "work-a")
    odd = copy.deepcopy(doc); odd["schema"] = "nf-session-snapshot/99"; odd["name"] = "oldschema"
    _write_doc(root, "oldschema", odd)
    exc = _raises("NF-SSN-003", lambda: ss.restore(root, "oldschema"))
    assert exc.result["items"][0]["issues"][0]["code"] == "schema_invalid" and "scene" not in exc.result
    # missing required field
    miss = copy.deepcopy(doc); miss["name"] = "missing-field"; del miss["scene_digest"]
    _write_doc(root, "missing-field", miss)
    exc = _raises("NF-SSN-003", lambda: ss.restore(root, "missing-field"))
    assert exc.result["items"][0]["issues"][0]["code"] == "schema_invalid"
    assert any("scene_digest" in i["reason"] or "scene_digest" in i["path"] for i in exc.result["items"][0]["issues"])
    # wrong version / non-object JSON
    vers = copy.deepcopy(doc); vers["name"] = "bad-version"; vers["version"] = 2
    _write_doc(root, "bad-version", vers)
    assert "schema_invalid" in [i["code"] for i in ss.verify(root, "bad-version")["items"][0]["issues"]]
    _spath(root, "bad-json-array").write_bytes(b"[1,2,3]")
    assert "schema_invalid" in [i["code"] for i in ss.verify(root, "bad-json-array")["items"][0]["issues"]]
    _raises("NF-SSN-003", lambda: ss.restore(root, "bad-json-array"))
    # good snapshots untouched and restorable; original corrupt bytes not deleted
    assert _spath(root, "work-a").read_bytes() == good_a and _spath(root, "work-b").read_bytes() == good_b
    assert _spath(root, "garbled").read_bytes() == garbled and _spath(root, "oldschema").exists() and _spath(root, "missing-field").exists()
    assert ss.restore(root, "work-a")["scene"] == SCENE_A and ss.restore(root, "work-b")["scene"] == SCENE_B
    ls = ss.list_snapshots(root)
    _validate("list", ls)
    assert ls["counts"] == {"snapshots": 7, "valid": 2, "corrupt": 5}
    assert set(ls["corrupt"]) == {"garbled", "oldschema", "missing-field", "bad-version", "bad-json-array"}
    va = ss.verify(root)
    _validate("verify", va)
    assert va["state"] == "corrupt" and va["counts"]["valid"] == 2 and va["counts"]["corrupt"] >= 4


# --------------------------------------------------------------------------- T09
def test_t09_tamper_every_field_and_stale(tmp_path: Path) -> None:
    root = tmp_path / "tamper"
    _save(root, "work-a", SCENE_A, at=EX["at"]["work-a"])
    good = _spath(root, "work-a").read_bytes()
    doc = loads_strict(good)
    cur = doc["snapshot_digest"]
    cases: list[tuple[str, dict, set[str]]] = []
    def add(label: str, mut, codes: set[str]) -> None:
        d = copy.deepcopy(doc)
        mut(d)
        cases.append((label, d, codes))
    add("scene_selected", lambda d: d["scene"]["tabs"][0]["selected_ids"].__setitem__(0, "sp_X"), {"scene_digest_mismatch"})
    add("scene_scroll", lambda d: d["scene"]["tabs"][0]["scroll"].__setitem__("top", 421), {"scene_digest_mismatch"})
    add("scene_scroll_anchor", lambda d: d["scene"]["tabs"][0]["scroll"].__setitem__("anchor", "pX"), {"scene_digest_mismatch"})
    add("scene_title", lambda d: d["scene"]["tabs"][0].__setitem__("title", "改"), {"scene_digest_mismatch"})
    add("scene_object_ref", lambda d: d["scene"]["tabs"][0].__setitem__("object_ref", "/docs/other"), {"scene_digest_mismatch"})
    add("scene_panel_open", lambda d: d["scene"]["panels"][0].__setitem__("open", False), {"scene_digest_mismatch"})
    add("scene_panel_width", lambda d: d["scene"]["panels"][0].__setitem__("width", 261), {"scene_digest_mismatch"})
    add("scene_expanded", lambda d: d["scene"].__setitem__("expanded_nodes", ["root"]), {"scene_digest_mismatch"})
    add("scene_tab_order", lambda d: d["scene"]["tabs"].reverse(), {"scene_digest_mismatch"})
    add("scene_active_tab", lambda d: d["scene"].__setitem__("active_tab", "tab-notes"), {"scene_digest_mismatch"})
    add("name", lambda d: d.__setitem__("name", "renamed"), {"name_mismatch", "snapshot_digest_mismatch"})
    add("id", lambda d: d.__setitem__("id", "ssn_" + "0" * 16), {"id_mismatch", "snapshot_digest_mismatch"})
    add("scene_digest", lambda d: d.__setitem__("scene_digest", "0" * 64), {"scene_digest_mismatch"})
    add("snapshot_digest", lambda d: d.__setitem__("snapshot_digest", "0" * 64), {"snapshot_digest_mismatch"})
    add("created_at", lambda d: d.__setitem__("created_at", "2026-12-19T14:00:00Z"), {"snapshot_digest_mismatch"})
    add("created_at_bad", lambda d: d.__setitem__("created_at", "not-a-date"), {"created_at_invalid"})
    add("version", lambda d: d.__setitem__("version", 2), {"schema_invalid"})
    add("schema", lambda d: d.__setitem__("schema", "nf-session-snapshot/2"), {"schema_invalid"})
    add("workspace_id", lambda d: d.__setitem__("workspace_id", "ws-injected"), {"snapshot_digest_mismatch"})
    add("workspace_id_empty", lambda d: d.__setitem__("workspace_id", ""), {"schema_invalid"})
    add("missing_scene_digest", lambda d: d.pop("scene_digest"), {"schema_invalid"})
    add("missing_scene", lambda d: d.pop("scene"), {"schema_invalid"})
    add("extra_field", lambda d: d.__setitem__("extra", 1), {"schema_invalid"})
    add("dup_selected", lambda d: d["scene"]["tabs"][0].__setitem__("selected_ids", ["sp_2", "sp_2"]), {"schema_invalid"})
    add("negative_scroll", lambda d: d["scene"]["tabs"][0]["scroll"].__setitem__("top", -1), {"schema_invalid"})
    # re-signed semantic-invalid cases
    def re_bad_active(d):
        d["scene"]["active_tab"] = "ghost"; _resign(d)
    cases.append(("resign_bad_active_tab", copy.deepcopy(doc), {"scene_invalid"}))
    re_bad_active(cases[-1][1])
    def re_dup_tab(d):
        d["scene"]["tabs"][1]["id"] = d["scene"]["tabs"][0]["id"]; _resign(d)
    cases.append(("resign_dup_tab_id", copy.deepcopy(doc), {"scene_invalid"}))
    re_dup_tab(cases[-1][1])
    def re_bad_flag(d):
        d["scene"]["tabs"][1]["active"] = True; _resign(d)
    cases.append(("resign_bad_active_flag", copy.deepcopy(doc), {"scene_invalid"}))
    re_bad_flag(cases[-1][1])
    def re_dup_panel(d):
        d["scene"]["panels"][1]["id"] = d["scene"]["panels"][0]["id"]; _resign(d)
    cases.append(("resign_dup_panel_id", copy.deepcopy(doc), {"scene_invalid"}))
    re_dup_panel(cases[-1][1])
    cases.append(("resign_bad_id", _resign(copy.deepcopy(doc)), {"id_mismatch"}))
    cases[-1][1]["id"] = "ssn_" + "1" * 16
    cases.append(("resign_bad_scene_digest", _resign(copy.deepcopy(doc)), {"scene_digest_mismatch"}))
    cases[-1][1]["scene_digest"] = "0" * 64
    cases.append(("resign_bad_snapshot_digest", _resign(copy.deepcopy(doc)), {"snapshot_digest_mismatch"}))
    cases[-1][1]["snapshot_digest"] = "0" * 64
    assert _resign(copy.deepcopy(doc))["snapshot_digest"] == doc["snapshot_digest"]  # sanity: resign is identity on valid
    for label, bad, want in cases:
        _write_doc(root, "work-a", bad)
        rep = ss.verify(root, "work-a")
        _validate("verify", rep)
        assert rep["state"] == "corrupt", (label, rep["state"])
        assert rep["items"][0]["valid"] is False
        got = {i["code"] for i in rep["items"][0]["issues"]}
        assert want <= got, (label, want, got)
        exc = _raises("NF-SSN-003", lambda: ss.restore(root, "work-a"))
        assert exc.result and exc.result["state"] == "corrupt" and "scene" not in exc.result, label
        with pytest.raises(AppError) as ei:
            ss.show(root, "work-a")
        assert ei.value.code == "NF-SSN-003" and ei.value.result["state"] == "corrupt", label
        ls = ss.list_snapshots(root)
        assert ls["counts"] == {"snapshots": 1, "valid": 0, "corrupt": 1} and ls["corrupt"] == ["work-a"], label
        assert ls["snapshots"][0]["issues"], label
        _spath(root, "work-a").write_bytes(good)
    assert ss.verify(root, "work-a")["state"] == "valid"
    snap_before = _snapshot(root)
    # stale: --expect-digest mismatch on verify/show/restore -> NF-SSN-004, zero write
    bad = "0" * 64
    rep = ss.verify(root, "work-a", expect_digest=bad)
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["valid"] is False and rep["stale"] is True
    assert rep["counts"] == {"snapshots": 1, "valid": 0, "corrupt": 0, "stale": 1}
    assert rep["items"][0]["state"] == "stale" and rep["items"][0]["issues"][0]["code"] == "expected_digest_mismatch"
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    exc = _raises("NF-SSN-004", lambda: ss.restore(root, "work-a", expect_digest=bad))
    assert exc.result and exc.result["state"] == "stale"
    exc = _raises("NF-SSN-004", lambda: ss.show(root, "work-a", expect_digest=bad))
    assert exc.result and exc.result["state"] == "stale"
    _raises("NF-SSN-001", lambda: ss.verify(root, "work-a", expect_digest="XYZ"))
    _raises("NF-SSN-001", lambda: ss.verify(root, None, expect_digest=cur))
    _raises("NF-SSN-001", lambda: ss.restore(root, "work-a", expect_digest="0" * 63))
    _raises("NF-SSN-001", lambda: ss.show(root, "work-a", expect_digest="bad"))
    assert ss.restore(root, "work-a", expect_digest=cur)["scene"] == SCENE_A
    assert ss.show(root, "work-a", expect_digest=cur)["snapshot_digest"] == cur
    assert ss.verify(root, "work-a", expect_digest=cur)["state"] == "valid"
    env = _err(_cli(root, "verify", "work-a", "--expect-digest", bad), "NF-SSN-004")
    assert env["result"]["state"] == "stale" and env["error"]["fix"]
    env = _err(_cli(root, "restore", "work-a", "--expect-digest", bad), "NF-SSN-004")
    assert env["result"]["state"] == "stale"
    env = _err(_cli(root, "show", "work-a", "--expect-digest", bad), "NF-SSN-004")
    assert env["result"]["state"] == "stale"
    assert _snapshot(root) == snap_before  # zero write on tamper/stale checks
    assert _raises("NF-SSN-002", lambda: ss.restore(root, "ghost-name")).code == "NF-SSN-002"
    assert _raises("NF-SSN-002", lambda: ss.show(root, "ghost-name")).code == "NF-SSN-002"
    assert _raises("NF-SSN-002", lambda: ss.verify(root, "ghost-name")).code == "NF-SSN-002"
    _raises("NF-SSN-001", lambda: ss.verify(root, "bad name"))
    _raises("NF-SSN-001", lambda: ss.restore(root, "../escape"))


# --------------------------------------------------------------------------- T10
def test_t10_fallback_good_and_default_safe_scene(tmp_path: Path) -> None:
    root = tmp_path / "fallback"
    ra = _save(root, "work-a", SCENE_A, at=EX["at"]["work-a"])
    rb = ss.save(root, "work-b", copy.deepcopy(SCENE_B), at=EX["at"]["work-b"], workspace_id="ws-edit-desk")
    garbled = b'{"schema":"nf-session-snapshot/1","name":"broken","scene":'
    _spath(root, "broken").write_bytes(garbled)
    before = _snapshot(root)
    _raises("NF-SSN-003", lambda: ss.restore(root, "broken"))
    # fallback to known good snapshot
    fb = ss.restore(root, "broken", fallback="work-a")
    _validate("restore", fb)
    assert fb["restored"] is True and fb["state"] == "fallback" and fb["fallback_used"] is True
    assert fb["requested"] == "broken" and fb["fallback_for"] == "broken" and fb["fallback_source"] == "work-a"
    assert fb["name"] == "work-a" and fb["id"] == ra["id"] and fb["snapshot_digest"] == ra["snapshot_digest"]
    assert fb["scene"] == SCENE_A and fb["scene_digest"] == ra["scene_digest"]
    assert len(fb["warnings"]) >= 1 and any("broken" in w for w in fb["warnings"]) and any("work-a" in w for w in fb["warnings"])
    assert fb["primary_state"] == "corrupt" and fb["primary_issues"] and fb["primary_issues"][0]["code"] == "bad_json"
    assert fb["restore_digest"] == digest({k: v for k, v in fb.items() if k != "restore_digest"})
    assert _spath(root, "broken").read_bytes() == garbled and _snapshot(root) == before
    ls = ss.list_snapshots(root)
    assert ls["corrupt"] == ["broken"] and ls["counts"] == {"snapshots": 3, "valid": 2, "corrupt": 1}
    # fallback default builtin safe scene
    fd = ss.restore(root, "broken", fallback="default")
    _validate("restore", fd)
    assert fd["state"] == "fallback" and fd["fallback_used"] is True and fd["fallback_for"] == "broken"
    assert fd["fallback_source"] == "default" and fd["name"] == "default" and fd["requested"] == "broken"
    assert fd["scene"] == ss.DEFAULT_SCENE and fd["scene"] == EX["scenes"].get("default", ss.DEFAULT_SCENE)
    assert fd["scene_digest"] == digest(ss.DEFAULT_SCENE) == EX["default"]["scene_digest"]
    assert fd["snapshot_digest"] == ss.DEFAULT_SNAPSHOT["snapshot_digest"] == EX["default"]["snapshot_digest"]
    assert fd["id"] == ss.DEFAULT_SNAPSHOT["id"] == EX["default"]["id"] and fd["workspace_id"] is None
    assert len(fd["warnings"]) >= 1 and any("default" in w for w in fd["warnings"])
    assert fd["primary_state"] == "corrupt" and fd["primary_issues"]
    # default scene is a safe neutral scene: >=3 tabs, empty selections, scroll zero, panels closed, no object refs
    assert len(ss.DEFAULT_SCENE["tabs"]) == 3 and ss.DEFAULT_SCENE["active_tab"] == "default-tab-1"
    for tab in ss.DEFAULT_SCENE["tabs"]:
        assert tab["selected_ids"] == [] and tab["scroll"]["top"] == 0 and tab["scroll"]["left"] == 0 and "object_ref" not in tab
    assert ss.DEFAULT_SCENE["selected_ids"] == [] and all(not p["open"] for p in ss.DEFAULT_SCENE["panels"])
    assert _spath(root, "broken").read_bytes() == garbled and _snapshot(root) == before
    # restore default directly (builtin)
    rd = ss.restore(root, "default")
    _validate("restore", rd)
    assert rd["state"] == "restored" and rd["fallback_used"] is False and rd["name"] == "default" and rd["scene"] == ss.DEFAULT_SCENE
    assert rd["requested"] == "default" and rd["warnings"] == []
    # missing primary with fallback -> fallback used, primary_state missing
    fm = ss.restore(root, "not-saved", fallback="work-b")
    _validate("restore", fm)
    assert fm["state"] == "fallback" and fm["fallback_used"] is True and fm["fallback_for"] == "not-saved"
    assert fm["primary_state"] == "missing" and fm["fallback_source"] == "work-b"
    assert fm["scene"] == SCENE_B and fm["workspace_id"] == "ws-edit-desk" and fm["snapshot_digest"] == rb["snapshot_digest"]
    assert any("not-saved" in w for w in fm["warnings"])
    assert not _spath(root, "not-saved").exists()  # missing original not created
    # invalid fallback usage
    _raises("NF-SSN-001", lambda: ss.restore(root, "broken", fallback="broken"))
    _raises("NF-SSN-001", lambda: ss.restore(root, "broken", fallback="../evil"))
    _raises("NF-SSN-001", lambda: ss.restore(root, "bad name", fallback="work-a"))
    _raises("NF-SSN-002", lambda: ss.restore(root, "broken", fallback="no-such-good"))
    # fallback target itself corrupt -> NF-SSN-003 with its verify report, no scene
    _spath(root, "also-bad").write_bytes(b"not json at all")
    exc = _raises("NF-SSN-003", lambda: ss.restore(root, "broken", fallback="also-bad"))
    assert exc.result is not None and exc.result["state"] == "corrupt" and exc.result["target"] == "also-bad"
    assert "scene" not in exc.result
    # expect-digest with fallback: checked against returned fallback snapshot
    _raises("NF-SSN-004", lambda: ss.restore(root, "broken", fallback="work-a", expect_digest="0" * 64))
    fbd = ss.restore(root, "broken", fallback="work-a", expect_digest=ra["snapshot_digest"])
    assert fbd["fallback_used"] is True
    _raises("NF-SSN-004", lambda: ss.restore(root, "not-saved", fallback="default", expect_digest="0" * 64))
    # CLI fallback (in-process and result shape)
    res = _ok(_cli(root, "restore", "broken", "--fallback", "work-a"))
    _validate("restore", res)
    assert res["fallback_used"] is True and res["fallback_for"] == "broken" and res["scene"] == SCENE_A
    res = _ok(_cli(root, "restore", "broken", "--fallback", "default"))
    assert res["fallback_source"] == "default" and res["scene"] == ss.DEFAULT_SCENE
    assert _spath(root, "broken").read_bytes() == garbled


# --------------------------------------------------------------------------- T11
def test_t11_list_show_verify_summaries_and_empty_root(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    ls = ss.list_snapshots(empty)
    _validate("list", ls)
    assert ls["count"] == 0 and ls["counts"] == {"snapshots": 0, "valid": 0, "corrupt": 0} and ls["corrupt"] == []
    assert ls["snapshots"] == [] and ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    vr = ss.verify(empty)
    _validate("verify", vr)
    assert vr["scope"] == "all" and vr["state"] == "valid" and vr["valid"] is True and vr["counts"] == {"snapshots": 0, "valid": 0, "corrupt": 0, "stale": 0}
    assert vr["items"] == [] and vr["issues"] == [] and vr["checks"] == list(ss.CHECK_KEYS)
    assert not empty.exists()  # never create on read paths
    assert _ok(_cli(empty, "list"))["count"] == 0 and not empty.exists()
    assert _ok(_cli(empty, "verify"))["state"] == "valid" and not empty.exists()
    _raises("NF-SSN-002", lambda: ss.show(empty, "work-a"))
    root = tmp_path / "listing"
    r1 = _save(root, "work-a", SCENE_A, at=EX["at"]["work-a"])
    base = _spath(root, "work-a").read_bytes()
    r2 = _save(root, "work-a", SCENE_N, at="2026-12-19T13:20:00Z", overwrite=True)
    rb = ss.save(root, "work-b", copy.deepcopy(SCENE_B), at=EX["at"]["work-b"], workspace_id="ws-edit-desk")
    _save(root, "zebra", SCENE_A, at="2026-12-19T13:21:00Z")
    _spath(root, "aaa-bad").write_bytes(b"{{{")
    ls = ss.list_snapshots(root)
    _validate("list", ls)
    assert ls["count"] == 4 and ls["counts"] == {"snapshots": 4, "valid": 3, "corrupt": 1}
    assert [s["name"] for s in ls["snapshots"]] == ["aaa-bad", "work-a", "work-b", "zebra"]
    assert ls["corrupt"] == ["aaa-bad"]
    its = {s["name"]: s for s in ls["snapshots"]}
    assert its["work-a"]["history_count"] == 1 and its["work-a"]["snapshot_digest"] == r2["snapshot_digest"]
    assert its["work-a"]["scene_digest"] == digest(SCENE_N) and its["work-a"]["tab_count"] == 3
    assert its["work-a"]["panel_count"] == 3 and its["work-a"]["expanded_count"] == 4 and its["work-a"]["workspace_id"] is None
    assert its["work-b"]["workspace_id"] == "ws-edit-desk" and its["work-b"]["created_at"] == EX["at"]["work-b"]
    assert its["work-b"]["version"] == 1 and its["work-b"]["id"] == rb["id"] and its["zebra"]["history_count"] == 0
    assert its["aaa-bad"]["valid"] is False and its["aaa-bad"]["issues"][0]["code"] == "bad_json" and its["aaa-bad"]["file"] == "aaa-bad.json"
    assert ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    sh = ss.show(root, "work-a")
    _validate("show", sh)
    assert sh["snapshot"]["scene"] == SCENE_N and sh["scene_digest"] == digest(SCENE_N)
    assert sh["summary"] == {"tab_count": 3, "selected_total": 5, "panel_count": 3, "open_panel_count": 2, "expanded_count": 4, "history_count": 1}
    assert sh["history_files"] == [r1["id"] + ".json"] and sh["workspace_id"] is None
    assert loads_strict(_spath(root, "work-a").read_bytes()) == sh["snapshot"]
    shb = ss.show(root, "work-b")
    _validate("show", shb)
    assert shb["workspace_id"] == "ws-edit-desk" and shb["summary"] == {"tab_count": 4, "selected_total": 5, "panel_count": 3, "open_panel_count": 2, "expanded_count": 3, "history_count": 0}
    assert shb["show_digest"] == digest({k: v for k, v in shb.items() if k != "show_digest"})
    _raises("NF-SSN-003", lambda: ss.show(root, "aaa-bad"))
    _raises("NF-SSN-002", lambda: ss.show(root, "no-such"))
    va = ss.verify(root)
    _validate("verify", va)
    assert va["state"] == "corrupt" and va["scope"] == "all" and va["target"] is None
    assert va["counts"] == {"snapshots": 4, "valid": 3, "corrupt": 1, "stale": 0}
    assert len(va["items"]) == 4 and va["issues"] and va["checks"] == list(ss.CHECK_KEYS)
    assert va["verify_digest"] == digest({k: v for k, v in va.items() if k != "verify_digest"})
    one = ss.verify(root, "work-b")
    _validate("verify", one)
    assert one["scope"] == "one" and one["target"] == "work-b" and one["state"] == "valid"
    assert one["counts"] == {"snapshots": 1, "valid": 1, "corrupt": 0, "stale": 0} and one["issues"] == []
    assert one["items"][0]["name"] == "work-b" and one["items"][0]["id"] == rb["id"]
    _raises("NF-SSN-002", lambda: ss.verify(root, "nope"))
    _raises("NF-SSN-001", lambda: ss.verify(root, "bad name"))
    env = _err(_cli(root, "verify"), "NF-SSN-003")
    assert env["result"]["state"] == "corrupt" and env["result"]["counts"]["valid"] == 3
    res = _ok(_cli(root, "verify", "work-a"))
    assert res["state"] == "valid" and res["items"][0]["snapshot_digest"] == r2["snapshot_digest"]
    assert _snapshot(root)  # reads did not delete


# --------------------------------------------------------------------------- T12
def test_t12_real_cli_subprocess_envelopes_human_stdin_help(tmp_path: Path) -> None:
    root = tmp_path / "cli"
    fa = _write_scene(tmp_path, "a.json", SCENE_A)
    fb = _write_scene(tmp_path, "b.json", SCENE_B)
    t1, t2, t3 = "2026-12-19T13:00:00Z", "2026-12-19T13:05:00Z", "2026-12-19T13:06:00Z"
    r = run_cli("--json", "session-snapshot", "save", "work-a", "--scene", str(fa), "--at", t1, "--root", str(root))
    op = _ok(r)
    _validate("operation", op)
    assert op["action"] == "saved" and op["written"] is True and op["scene"] == SCENE_A and op["snapshot_digest"]
    saved_id = op["id"]
    # idempotent repeat (in-process; CLI spawn cost budget)
    op2 = _ok(_cli(root, "save", "work-a", "--scene", str(fa), "--at", t1))
    assert op2["action"] == "already" and op2["already"] is True and op2["written"] is False and op2["id"] == saved_id
    # conflict without --overwrite -> exit1 NF-SSN-005, zero write
    bytes_before = _spath(root, "work-a").read_bytes()
    env = _err(run_cli("--json", "session-snapshot", "save", "work-a", "--scene", str(fb), "--at", t2, "--root", str(root)), "NF-SSN-005")
    assert env["error"]["fix"] and _spath(root, "work-a").read_bytes() == bytes_before
    # overwrite with --root after subcommand + --workspace-id
    ow = _ok(run_cli("--json", "session-snapshot", "save", "work-a", "--scene", str(fb), "--at", t2, "--workspace-id", "ws-cli", "--overwrite", "--root", str(root)))
    _validate("operation", ow)
    assert ow["action"] == "overwritten" and ow["overwrote"] is True and ow["history_archived"] == "session-snapshot-history/work-a/" + saved_id + ".json"
    assert (root / ow["history_archived"]).read_bytes() == bytes_before
    # restore in real new process, --root before subcommand
    rr = _ok(run_cli("--json", "session-snapshot", "--root", str(root), "restore", "work-a"))
    _validate("restore", rr)
    assert rr["state"] == "restored" and rr["scene"] == SCENE_B and rr["workspace_id"] == "ws-cli"
    assert rr["snapshot_digest"] == ow["snapshot_digest"] and rr["scene_digest"] == digest(SCENE_B)
    # missing -> exit2 NF-SSN-002
    env = _err(_cli(root, "restore", "nope"), "NF-SSN-002")
    assert env["error"]["fix"]
    # list / show / verify good
    ls = _ok(run_cli("--json", "session-snapshot", "list", "--root", str(root)))
    _validate("list", ls)
    assert ls["count"] == 1 and ls["snapshots"][0]["name"] == "work-a" and ls["snapshots"][0]["history_count"] == 1
    sh = _ok(run_cli("--json", "session-snapshot", "show", "work-a", "--root", str(root)))
    _validate("show", sh)
    assert sh["id"] == ow["id"] and sh["summary"]["history_count"] == 1 and sh["snapshot"]["scene"] == SCENE_B
    vg = _ok(run_cli("--json", "session-snapshot", "verify", "work-a", "--root", str(root)))
    _validate("verify", vg)
    assert vg["state"] == "valid" and vg["items"][0]["snapshot_digest"] == ow["snapshot_digest"]
    # corrupt file -> verify exit3 NF-SSN-003 with result report; fallback good/default exit0
    _spath(root, "corrupt-one").write_bytes(b'{"schema": "nf-session-snapshot/1", "name": "corrupt-one"')
    env = _err(_cli(root, "verify", "corrupt-one"), "NF-SSN-003")
    assert env["result"]["state"] == "corrupt" and env["result"]["items"][0]["issues"][0]["code"] == "bad_json"
    fg = _ok(run_cli("--json", "session-snapshot", "restore", "corrupt-one", "--fallback", "work-a", "--root", str(root)))
    _validate("restore", fg)
    assert fg["fallback_used"] is True and fg["fallback_for"] == "corrupt-one" and fg["fallback_source"] == "work-a"
    assert fg["warnings"] and fg["scene"] == SCENE_B and fg["primary_issues"]
    fd = _ok(_cli(root, "restore", "corrupt-one", "--fallback", "default"))
    _validate("restore", fd)
    assert fd["fallback_source"] == "default" and fd["scene"] == ss.DEFAULT_SCENE and fd["warnings"]
    env = _err(run_cli("--json", "session-snapshot", "verify", "--root", str(root)), "NF-SSN-003")
    assert env["result"]["state"] == "corrupt" and env["result"]["counts"] == {"snapshots": 2, "valid": 1, "corrupt": 1, "stale": 0}
    # stdin scene save
    stdin_scene = json.dumps(SCENE_N, ensure_ascii=False).encode("utf-8")
    rs = _ok(run_cli("--json", "session-snapshot", "save", "night-review", "--scene", "-", "--at", t3, "--root", str(root), stdin=stdin_scene))
    _validate("operation", rs)
    assert rs["action"] == "saved" and rs["scene"] == SCENE_N and rs["tab_count"] == 3
    # human outputs (multi-line) for list / restore / verify / show
    h = run_cli("session-snapshot", "list", "--root", str(root))
    assert h.returncode == 0 and "session-snapshot list" in h.stdout and "work-a" in h.stdout and "corrupt-one" in h.stdout and "state=corrupt" in h.stdout
    h = _cli(root, "restore", "work-a", human=True)
    assert h.returncode == 0 and "session-snapshot restore" in h.stdout and "state=restored" in h.stdout and "tabs=4" in h.stdout
    h = run_cli("session-snapshot", "restore", "corrupt-one", "--fallback", "work-a", "--root", str(root))
    assert h.returncode == 0 and "fallback_used=true" in h.stdout and "WARNING:" in h.stdout and "fallback_for=corrupt-one" in h.stdout
    h = _cli(root, "show", "work-a", human=True)
    assert h.returncode == 0 and "session-snapshot show" in h.stdout and "snapshot_digest=" in h.stdout
    h = _cli(root, "verify", "work-a", human=True)
    assert h.returncode == 0 and "state=valid" in h.stdout
    h = run_cli("session-snapshot", "--help")
    assert h.returncode == 0 and "save" in h.stdout and "restore" in h.stdout and "verify" in h.stdout
    # human error path: corrupt without fallback exits 3 and stderr mentions corrupt
    h = run_cli("session-snapshot", "restore", "corrupt-one", "--root", str(root))
    assert h.returncode == 3 and ("NF-SSN-003" in h.stderr or "corrupt" in h.stderr.lower())


# --------------------------------------------------------------------------- T13
def test_t13_perf_large_scene_lf_no_temp_files(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf"
    tabs = []
    for i in range(24):
        tabs.append({
            "id": "tab-%02d" % i, "title": "标签 %02d" % i, "object_ref": "/docs/chapter-%02d" % i,
            "active": i == 17, "selected_ids": ["obj-%02d-%02d" % (i, j) for j in range(24)],
            "scroll": {"top": i * 137, "left": i * 3, "anchor": "anchor-%02d" % i},
        })
    big = {
        "tabs": tabs,
        "active_tab": "tab-17",
        "panels": [{"id": "panel-%02d" % i, "open": i % 2 == 0, "width": 200 + i * 4, "collapsed": i % 3 == 0} for i in range(12)],
        "expanded_nodes": ["root/%02d/%02d" % (i, j) for i in range(10) for j in range(20)],
        "selected_ids": ["obj-17-%02d" % j for j in range(24)],
    }
    t0 = time.perf_counter()
    results = []
    for i in range(20):
        results.append(ss.save(root, "perf-%02d" % i, big, at="2026-12-19T15:00:%02dZ" % i))
    for i, r in enumerate(results):
        got = ss.restore(root, "perf-%02d" % i)
        assert got["scene"] == big and got["scene_digest"] == r["scene_digest"] and got["snapshot_digest"] == r["snapshot_digest"]
    for _ in range(5):
        ls = ss.list_snapshots(root)
        _validate("list", ls)
        assert ls["count"] == 20 and ls["counts"] == {"snapshots": 20, "valid": 20, "corrupt": 0}
    for i in range(5):
        assert ss.verify(root, "perf-%02d" % i)["state"] == "valid"
        sh = ss.show(root, "perf-%02d" % i)
        _validate("show", sh)
        assert sh["summary"]["tab_count"] == 24 and sh["summary"]["selected_total"] == 24 * 24
        assert sh["summary"]["panel_count"] == 12 and sh["summary"]["expanded_count"] == 200
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_68_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # LF/no BOM on every generated file; canonical snapshot bytes; no temp/undefined artifacts
    snames = set()
    for p in root.rglob("*"):
        if p.is_file():
            data = p.read_bytes()
            assert not data.startswith(BOM) and b"\r\n" not in data, str(p)
            data.decode("utf-8")
            assert "temp" not in p.name.lower() and "undefined" not in p.name.lower(), p.name
            assert not p.name.startswith(".nf-tmp-") and not p.name.endswith(".tmp"), p.name
            assert "\\" not in p.relative_to(root).as_posix(), p
            snames.add(p.name)
    assert len(list((root / "session-snapshots").iterdir())) == 20 and len(snames) >= 20
    assert not (root / "session-snapshot-history").exists() or list((root / "session-snapshot-history").rglob("*")) == []
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_rebuild_fixtures_hygiene_regression_count(tmp_path: Path) -> None:
    # 1) rebuild the valid fixture root with the fixed --at / workspace_id sequence -> bytes identical
    rebuild = tmp_path / "rebuild"
    r0 = ss.save(rebuild, "work-a", copy.deepcopy(SCENE_A_V1), at=EX["at"]["work-a-v1"])
    r1 = ss.save(rebuild, "work-a", copy.deepcopy(SCENE_A), at=EX["at"]["work-a"], overwrite=True)
    r2 = ss.save(rebuild, "work-b", copy.deepcopy(SCENE_B), at=EX["at"]["work-b"], workspace_id=EX["workspace_id"]["work-b"])
    r3 = ss.save(rebuild, "night-review", copy.deepcopy(SCENE_N), at=EX["at"]["night-review"], workspace_id=EX["workspace_id"]["night-review"])
    assert r0["id"] == EX["ids"]["work-a-v1"] and r1["id"] == EX["ids"]["work-a"]
    assert r2["id"] == EX["ids"]["work-b"] and r3["id"] == EX["ids"]["night-review"]
    assert r1["snapshot_digest"] == EX["snapshot_digests"]["work-a"] and r3["snapshot_digest"] == EX["snapshot_digests"]["night-review"]
    built = {p.relative_to(rebuild).as_posix(): p.read_bytes() for p in rebuild.rglob("*") if p.is_file()}
    fixture_names = ("work-a.json", "work-b.json", "night-review.json")
    fixture = {rel: (ROOT_FX / rel).read_bytes() for rel in EX["files"] if rel.startswith(("session-snapshots/", "session-snapshot-history/")) and rel.split("/")[-1] in fixture_names or rel.startswith("session-snapshot-history/")}
    assert set(built) == set(fixture), (sorted(built), sorted(fixture))
    for rel, data in fixture.items():
        assert built[rel] == data, rel
    # 2) hygiene: new/modified texts are UTF-8 no BOM LF; no temp/undefined names
    touched = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, CODES_FILE, PLAN_DOC, FX / "examples.json"]
    touched += sorted(p for p in SCENES_DIR.rglob("*") if p.is_file())
    touched += sorted(p for p in SCHEMA_ROOT.rglob("*") if p.is_file())
    touched += sorted(p for p in ROOT_FX.rglob("*") if p.is_file())
    for p in touched:
        data = p.read_bytes()
        assert not data.startswith(BOM), str(p)
        assert b"\r\n" not in data, str(p)
        data.decode("utf-8")
        assert "temp" not in p.name.lower() and "undefined" not in p.name.lower(), str(p)
        assert not p.name.startswith(".nf-tmp-") and not p.name.endswith(".tmp"), str(p)
    assert not [p for p in ROOT_FX.rglob("*") if p.name.startswith(".nf-tmp-") or p.name.endswith(".tmp")]
    # fixture files are canonical JSON (snapshots) / LF pretty JSON (examples, scenes)
    for rel in EX["files"]:
        if rel.startswith("session-snapshots/") and rel.split("/")[-1] not in ("broken.json", "odd-schema.json", "tampered-notes.json"):
            raw = (ROOT_FX / rel).read_bytes()
            assert raw == canonical_bytes(loads_strict(raw)), rel
    # 3) adjacent regressions: V7-63 / V7-66 / V7-67 fixtures still valid; parser still exposes their subcommands
    assert tt.verify(FIXTURES / "task_thread" / "root")["state"] == "valid"
    assert ce.verify(FIXTURES / "collab_edit" / "root")["state"] == "valid"
    assert ut.verify(FIXTURES / "undo_tree" / "root")["state"] == "valid"
    parser = nf_cli.build_parser()
    choices = next(a for a in parser._actions if a.dest == "command").choices
    for cmd in ("session-snapshot", "undo-tree", "task-thread", "collab-edit"):
        assert cmd in choices, cmd
    # quick smoke that undo-tree still round-trips in a temp root
    uroot = tmp_path / "undotree"
    ui = ut.init(uroot, "回归", {"pages": {"intro": "A"}}, at="2026-12-19T16:00:00Z")
    um = ut.commit(uroot, ui["id"], "manual", "human:alice", "regression", [{"path": "/pages/intro", "before": "A", "after": "B"}], at="2026-12-19T16:01:00Z")
    assert um["head_state"]["pages"]["intro"] == "B"
    assert ut.undo(uroot, ui["id"])["head_state"]["pages"]["intro"] == "A"
    # 4) exactly 14 tests, no sleep
    fns = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(fns) == 14, fns
    src = TEST_FILE.read_text(encoding="utf-8")
    assert ("time." + "sleep") not in src and ("sleep" + "(") not in src
