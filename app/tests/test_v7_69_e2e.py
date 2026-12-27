"""V7-69 布局保存（nf-workspace-layout/1）e2e（14 道）。

T01 8 份 closed schema / NF-WLT-001..005 / 8 子命令 + 纯 Python AST / docs §131 / plan §10 / 恰好 14 道 / 无 sleep；
T02 fixtures 按最终 LF 磁盘字节摘要 + 内置预设样本 + fixture root verify/list/current/resolve；
T03 三内置预设 writing/review/assembly distinct 面板编排 + list 零写 + show 逐字段；
T04 save 自定义（--from preset / --layout FILE|-）命名清晰；already 幂等；内置名/未知 panel/region/负数/min>max/重名冲突/缺 editor 拒零写；
T05 switch writing→review 持久、新进程 current 逐字段一致、重复切换幂等不追加历史、history 保留；
T06 custom save→switch→新进程精确回读；reset-default 恢复 writing 持久+history 追加、custom 仍留、重复 reset 幂等；
T07 resolve 1440x900/1024x768/800x600/480x360：rects 整数非负在界内互不重叠、min/max、editor 可见、全归属；
T08 小屏 overflow reason（insufficient_width/insufficient_height/hidden_in_layout）、editor 仍可见、无负宽；
T09 求解器规则（flex/min/max/列内堆叠/bottom/隐藏面板/缺省 current 零写读）；
T10 verify/tamper：layout/panel/active/history/resolved(rects/digest) 篡改 fail；重签后几何不符；stale 004；坏文件 list 标 corrupt；
T11 真实 CLI 子进程：--json 单行信封/人类输出/--root 位置/stdin --layout -/exit+fix；
T12 只读零写不建目录、canonical+LF+无 BOM、无临时或未定义残留、原子写无残留、子命令集合；
T13 性能（12 布局 save+switch + 48 次 resolve + verify）；
T14 固定 --at 重建 fixtures 字节一致 + LF hygiene + V7-68 会话快照回归 + 回归子命令存在。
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
from nf_app import session_snapshot as ss  # noqa: E402
from nf_app import workspace_layout as wl  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "workspace_layout"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "workspace_layout"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-69_WORKSPACE_LAYOUT_SAVE_TOP_BENCHMARK.md"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
MODULE = CLI_DIR / "nf_app" / "workspace_layout.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "workspace_layout_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
FOCUS_DEF = loads_strict((FX / "definitions" / "focus.json").read_bytes())
SAVED_AT = EX["at"]["saved"]
SWITCHED_AT = EX["at"]["switched"]
T2 = "2026-12-19T11:00:00Z"
T3 = "2026-12-19T11:01:00Z"
T4 = "2026-12-19T11:02:00Z"
T5 = "2026-12-19T11:03:00Z"
CODES = {c["code"]: c for c in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
WL_CODES = ["NF-WLT-%03d" % i for i in range(1, 6)]
WL_EXITS = {"NF-WLT-001": 1, "NF-WLT-002": 2, "NF-WLT-003": 3, "NF-WLT-004": 3, "NF-WLT-005": 1}
SUBS = ["list", "show", "save", "switch", "current", "resolve", "reset-default", "verify"]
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
    base = ["workspace-layout"] if human else ["--json", "workspace-layout"]
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == WL_EXITS[code], (code, env, res.stderr[:800])
    assert env["error"]["code"] == code, env["error"]
    return env


def _raises(code: str, fn) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.exit == WL_EXITS[code]
    return ei.value


def _v(key: str) -> Draft202012Validator:
    v = VALIDATORS.get(key)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / wl.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: [str(x) for x in e.absolute_path])
    assert not errs, (key, [(list(map(str, e.absolute_path)), e.message[:240]) for e in errs[:5]])


def _snap(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _layout_path(root: Path, name: str) -> Path:
    return root / "workspace-layouts" / "layouts" / (name + ".json")


def _current_path(root: Path) -> Path:
    return root / "workspace-layouts" / "current.json"


def _write_doc(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(doc))


def _copy_fixture_root(tmp_path: Path) -> Path:
    dst = tmp_path / "fxcopy"
    for rel in EX["files"]:
        src = FX / rel
        out = dst / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(src.read_bytes())
    return dst / "root"


def _resign_layout(doc: dict) -> dict:
    doc["id"] = "wlt_" + digest({
        "schema": "nf-workspace-layout-id/1", "name": doc["name"], "created_at": doc["created_at"],
        "builtin": doc["builtin"], "panels": doc["panels"],
    })[:16]
    doc["layout_digest"] = digest({k: v for k, v in doc.items() if k != "layout_digest"})
    return doc


def _resign_current(doc: dict) -> dict:
    doc["state_digest"] = digest({k: v for k, v in doc.items() if k != "state_digest"})
    return doc


def _resign_resolved(doc: dict) -> dict:
    doc["resolved_digest"] = digest({k: v for k, v in doc.items() if k != "resolved_digest"})
    return doc


def _codes(res: dict) -> set:
    return {i["code"] for i in res.get("issues", [])}


def _check_geometry(res: dict, layout: dict) -> None:
    _validate("resolved", res)
    vw, vh = res["viewport"]["width"], res["viewport"]["height"]
    panels = layout["panels"]
    pmap = {p["id"]: p for p in panels}
    rects = res["rects"]
    overflow = res["overflow"]
    rids = [r["id"] for r in rects]
    oids = [o["id"] for o in overflow]
    assert len(set(rids)) == len(rids) and len(set(oids)) == len(oids)
    assert set(rids).isdisjoint(set(oids))
    assert set(rids) | set(oids) == set(pmap)
    assert res["panel_count"] == len(panels) and res["visible_count"] == len(rects)
    assert res["layout_digest"] == layout["layout_digest"]
    assert res["resolved_digest"] == digest({k: v for k, v in res.items() if k != "resolved_digest"})
    assert "editor" in rids
    bottom_ys = [r["y"] for r in rects if pmap[r["id"]]["region"] == "bottom"]
    row_h = min(bottom_ys) if bottom_ys else vh
    for i, r in enumerate(rects):
        for k in ("x", "y", "w", "h"):
            assert isinstance(r[k], int) and not isinstance(r[k], bool), (i, k, r[k])
        assert r["x"] >= 0 and r["y"] >= 0 and r["w"] >= 1 and r["h"] >= 1, r
        assert r["x"] + r["w"] <= vw and r["y"] + r["h"] <= vh, r
        assert r["visible"] is True
        p = pmap[r["id"]]
        assert p["visible"] is True
        if p["region"] == "bottom":
            assert r["x"] == 0 and r["w"] == vw, r
            area = vh - row_h
        else:
            if vw >= p["min_width"]:
                assert r["w"] >= p["min_width"], (r, p)
            if "max_width" in p:
                assert r["w"] <= p["max_width"], (r, p)
            area = row_h
        if area >= p.get("min_height", 0):
            assert r["h"] >= p.get("min_height", 0), (r, p)
        if "max_height" in p:
            assert r["h"] <= p["max_height"], (r, p)
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            a, b = rects[i], rects[j]
            separate = a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"] or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"]
            assert separate, ("overlap", a, b)
    for o in overflow:
        assert o["reason"] in wl.OVERFLOW_REASONS, o
        p = pmap[o["id"]]
        if p["visible"] is False:
            assert o["reason"] == "hidden_in_layout", o
        else:
            assert o["reason"] != "hidden_in_layout", o
    for p in panels:
        if p["visible"] is False:
            assert p["id"] in oids
    assert res == wl._resolved_doc(layout, vw, vh)


# --------------------------------------------------------------------------- T01
def test_t01_schema_codes_cli_docs_ast_count() -> None:
    assert set(wl.SCHEMA_FILES) == {"record", "active", "resolved", "operation", "show", "list", "current", "verify"}
    for key, fname in wl.SCHEMA_FILES.items():
        path = SCHEMA_ROOT / fname
        assert path.is_file(), path
        data = path.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, fname
        schema = json.loads(data.decode("utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object" and schema["additionalProperties"] is False, key
        Draft202012Validator.check_schema(schema)
    assert set(wl.SCHEMA_FILES.values()) == {p.name for p in SCHEMA_ROOT.iterdir() if p.is_file()}
    for code in WL_CODES:
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["message"] and row["fix"], code
        assert row["exit"] == WL_EXITS[code], code
    assert wl.LAYOUTS_DIR == "workspace-layouts" and wl.CUSTOM_DIR == "layouts" and wl.CURRENT_FILE == "current.json"
    assert wl.BUILTIN_NAMES == ("writing", "review", "assembly") and wl.DEFAULT_LAYOUT == "writing"
    assert wl.DEFAULT_VIEWPORT == "1440x900"
    assert wl.OVERFLOW_REASONS == ("hidden_in_layout", "insufficient_width", "insufficient_height")
    assert wl.CHECK_KEYS and len(wl.CHECK_KEYS) >= 20
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if a.dest == "command").choices["workspace-layout"]
    ssub = next(a for a in sub._actions if getattr(a, "dest", "") == "workspace_layout_cmd")
    assert set(ssub.choices) == set(SUBS), sorted(ssub.choices)
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 131. " in doc and "nf workspace-layout" in doc and "布局保存" in doc
    section = doc[doc.index("## 131. "):]
    for token in ["nf-workspace-layout/1", "nf-workspace-layout-active/1", "nf-workspace-layout-resolved/1",
                  "nf-workspace-layout-operation/1", "nf-workspace-layout-current/1", "writing", "review", "assembly",
                  "save", "switch", "current", "resolve", "reset-default", "verify", "overflow", "insufficient_width",
                  "hidden_in_layout", "layout_digest", "NF-WLT-001", "NF-WLT-005", "MCP/Studio 如实未做"]:
        assert token in section, token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan
    tail = plan[plan.rfind("## 10."):]
    for token in ["NF-WLT-001", "NF-WLT-005", "workspace_layout.py", "test_v7_69_e2e.py", "MCP/Studio 如实未做", "§131"]:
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
def test_t02_fixtures_lf_digests_and_fixture_root() -> None:
    assert EX["schema"] == "nf-workspace-layout-examples/1"
    disk = {p.relative_to(FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()}
    assert disk == set(EX["files"]), (disk, set(EX["files"]))
    for rel, meta in EX["files"].items():
        data = (FX / rel).read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, rel
        assert len(data) == meta["bytes"], rel
        assert hashlib.sha256(data).hexdigest() == meta["sha256"], rel
    for rel in ("root/workspace-layouts/layouts/focus.json", "root/workspace-layouts/current.json"):
        raw = (FX / rel).read_bytes()
        assert raw == canonical_bytes(loads_strict(raw)), rel
    exdata = (FX / "examples.json").read_bytes()
    assert not exdata.startswith(BOM) and b"\r\n" not in exdata
    for name in wl.BUILTIN_NAMES:
        doc = wl.BUILTIN_LAYOUTS[name]
        meta = EX["builtins"][name]
        assert meta["id"] == doc["id"] and meta["layout_digest"] == doc["layout_digest"]
        assert meta["panel_ids"] == [p["id"] for p in doc["panels"]]
        arr = [[p["id"], p["region"], p["order"], p["visible"]] for p in doc["panels"]]
        assert meta["arrangement"] == arr and meta["arrangement_digest"] == digest(arr)
    assert len({EX["builtins"][n]["arrangement_digest"] for n in wl.BUILTIN_NAMES}) == 3
    res = wl.verify(ROOT_FX)
    assert res["state"] == "valid", res["issues"]
    _validate("verify", res)
    listing = wl.list_layouts(ROOT_FX)
    assert listing["active"] == "focus" and listing["active_state"] == "valid"
    names = [x["name"] for x in listing["layouts"]]
    assert names == ["writing", "review", "assembly", "focus"], names
    focus = next(x for x in listing["layouts"] if x["name"] == "focus")
    assert focus["kind"] == "custom" and focus["valid"] and focus["layout_digest"] == EX["custom"]["layout_digest"]
    cur = wl.current_layout(ROOT_FX)
    assert cur["active"] == "focus" and cur["persisted"] is True and cur["source"] == "custom"
    assert [e["name"] for e in cur["history"]] == ["writing", "focus"]
    assert cur["state_digest"] == EX["custom"]["state_digest"] and cur["layout_digest"] == EX["custom"]["layout_digest"]
    assert cur == wl.current_layout(ROOT_FX)
    for vp in EX["viewports"]:
        for name in wl.BUILTIN_NAMES:
            r = wl.resolve_layout(ROOT_FX, name, vp)
            _check_geometry(r, wl.BUILTIN_LAYOUTS[name])
        r = wl.resolve_layout(ROOT_FX, None, vp)
        _check_geometry(r, loads_strict((ROOT_FX / "workspace-layouts" / "layouts" / "focus.json").read_bytes()))
    assert EX["viewports"] == ["1440x900", "1024x768", "800x600", "480x360"]
    assert (FX / "definitions" / "focus.json").is_file()
    assert len(EX["definitions"]["invalid"]) == 6
    for rel in EX["definitions"]["invalid"]:
        raw = (FX / rel).read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, rel


# --------------------------------------------------------------------------- T03
def test_t03_presets_distinct_list_show_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    try:
        prefix = root
        res = _ok(_cli(prefix, "list"))
        _validate("list", res)
        assert not prefix.exists(), "list 不得创建 root"
        assert res["count"] == 3 and res["counts"] == {"layouts": 3, "builtin": 3, "custom": 0, "valid": 3, "corrupt": 0}
        assert res["active"] == "writing" and res["active_state"] == "default" and res["corrupt"] == []
        assert [x["name"] for x in res["layouts"]] == ["writing", "review", "assembly"]
        arr = {}
        for it in res["layouts"]:
            assert it["kind"] == "builtin" and it["builtin"] is True and it["valid"] is True and it["path"] is None
            show = _ok(_cli(prefix, "show", it["name"]))
            _validate("show", show)
            assert show["kind"] == "builtin" and show["name"] == it["name"]
            assert show["layout"] == wl.BUILTIN_LAYOUTS[it["name"]]
            assert show["layout_digest"] == it["layout_digest"] == wl.BUILTIN_LAYOUTS[it["name"]]["layout_digest"]
            assert show["panel_ids"] == it["panel_ids"] and show["panel_count"] == it["panel_count"]
            arr[it["name"]] = digest([[p["id"], p["region"], p["order"], p["visible"]] for p in show["layout"]["panels"]])
        assert len(set(arr.values())) == 3
        assert [len(wl.BUILTIN_LAYOUTS[n]["panels"]) for n in wl.BUILTIN_NAMES] == [3, 4, 5]
        for n in wl.BUILTIN_NAMES:
            editors = [p for p in wl.BUILTIN_LAYOUTS[n]["panels"] if p["id"] == "editor"]
            assert len(editors) == 1 and editors[0]["region"] == "center" and editors[0]["visible"] is True
        assert set(EX["builtins"]["writing"]["panel_ids"]) == {"outline", "editor", "inspector"}
        assert "review" in EX["builtins"]["review"]["panel_ids"] and "inspector" in EX["builtins"]["review"]["panel_ids"]
        assert {"assets", "preview", "timeline", "editor"} <= set(EX["builtins"]["assembly"]["panel_ids"])
        _err(_cli(prefix, "show", "Bad!"), "NF-WLT-001")
        _err(_cli(prefix, "show", "ghost-room"), "NF-WLT-002")
        _err(_cli(prefix, "show", "writing", "--expect-digest", "0" * 64), "NF-WLT-004")
        assert not prefix.exists(), "show/verify 不得创建 root"
        vr = _ok(_cli(prefix, "verify"))
        assert vr["state"] == "valid" and vr["counts"] == {"items": 4, "layouts": 3, "valid": 4, "corrupt": 0, "stale": 0}
        ait = [x for x in vr["items"] if x["kind"] == "active"][0]
        assert ait["present"] is False and ait["state"] == "valid" and ait["path"] is None
        assert not prefix.exists()
    finally:
        if root.exists():
            for p in sorted(root.rglob("*"), reverse=True):
                if p.is_file():
                    p.unlink()
                else:
                    p.rmdir()
            root.rmdir()


# --------------------------------------------------------------------------- T04
def test_t04_save_custom_file_preset_conflict_and_invalid_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    op = _ok(_cli(root, "save", "studio", "--from", "writing", "--at", SAVED_AT, "--by", "human:fixture"))
    _validate("operation", op)
    assert op["action"] == "saved" and op["written"] is True and op["already"] is False
    assert op["active"] == "writing" and op["previous_active"] == "writing" and op["history_count"] == 1
    assert _layout_path(root, "studio").is_file()
    op2 = _ok(_cli(root, "save", "focus", "--layout", str(FX / "definitions" / "focus.json"), "--at", SAVED_AT, "--by", "human:fixture"))
    assert op2["action"] == "saved"
    assert _layout_path(root, "focus").read_bytes() == _layout_path(ROOT_FX, "focus").read_bytes()
    assert op2["layout_digest"] == EX["custom"]["layout_digest"]
    listing = _ok(_cli(root, "list"))
    assert listing["count"] == 5 and listing["counts"]["custom"] == 2
    assert listing["active"] == "writing" and listing["active_state"] == "default"
    show = _ok(_cli(root, "show", "focus"))
    _validate("show", show)
    assert show["kind"] == "custom" and show["layout"]["name"] == "focus" and show["layout"]["builtin"] is False
    assert show["layout"]["created_at"] == SAVED_AT and show["layout"]["by"] == "human:fixture"
    assert show["layout_digest"] == EX["custom"]["layout_digest"] and show["panel_ids"] == ["outline", "editor", "review", "inspector", "timeline"]
    before = _snap(root)
    again = _ok(_cli(root, "save", "focus", "--layout", str(FX / "definitions" / "focus.json"), "--at", T2, "--by", "human:fixture"))
    assert again["action"] == "already" and again["written"] is False and again["already"] is True
    assert _snap(root) == before, "already 不得重写/改字节"
    _err(_cli(root, "save", "focus", "--from", "review", "--at", T2, "--by", "human:fixture"), "NF-WLT-005")
    assert _snap(root) == before, "重名冲突必须零写"
    _err(_cli(root, "save", "studio", "--from", "assembly", "--by", "human:other"), "NF-WLT-005")
    assert _snap(root) == before
    for bad_name in ("writing", "review", "assembly", "default", "UpperRoom", "bad name", "..", "con"):
        _err(_cli(root, "save", bad_name, "--from", "writing", "--at", T2), "NF-WLT-001")
    assert _snap(root) == before
    for rel in EX["definitions"]["invalid"]:
        _err(_cli(root, "save", "bad-room", "--layout", str(FX / rel), "--at", T2), "NF-WLT-001")
    assert _snap(root) == before
    bad_json = tmp_path / "bad.json"
    bad_json.write_bytes(b'{"panels": [')
    _err(_cli(root, "save", "bad-room", "--layout", str(bad_json), "--at", T2), "NF-WLT-001")
    _err(_cli(root, "save", "bad-room", "--layout", str(tmp_path / "missing.json"), "--at", T2), "NF-WLT-002")
    no_panels = tmp_path / "no-panels.json"
    no_panels.write_bytes(b'{"schema":"nf-workspace-layout/1"}\n')
    _err(_cli(root, "save", "bad-room", "--layout", str(no_panels), "--at", T2), "NF-WLT-001")
    extra = {"panels": FOCUS_DEF["panels"], "extra": 1}
    exf = tmp_path / "extra.json"
    exf.write_bytes(canonical_bytes(extra))
    _err(_cli(root, "save", "bad-room", "--layout", str(exf), "--at", T2), "NF-WLT-001")
    wr = tmp_path / "wrong-schema.json"
    wr.write_bytes(canonical_bytes({"schema": "nf-workspace-layout/2", "panels": FOCUS_DEF["panels"]}))
    _err(_cli(root, "save", "bad-room", "--layout", str(wr), "--at", T2), "NF-WLT-001")
    assert _snap(root) == before
    assert _ok(_cli(root, "list"))["count"] == 5
    _raises("NF-WLT-005", lambda: wl.save_layout(root, "focus", source="review"))


# --------------------------------------------------------------------------- T05
def test_t05_switch_persist_new_process_and_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = run_cli("--json", "workspace-layout", "--root", str(root), "switch", "review", "--at", T2)
    sw = r.envelope()["result"]
    _validate("operation", sw)
    assert sw["action"] == "switched" and sw["written"] is True and sw["active"] == "review"
    assert sw["previous_active"] == "writing" and sw["history_count"] == 2
    assert sw["layout_digest"] == wl.BUILTIN_LAYOUTS["review"]["layout_digest"]
    r2 = run_cli("--json", "workspace-layout", "--root", str(root), "current")
    cur = r2.envelope()["result"]
    _validate("current", cur)
    assert cur["active"] == "review" and cur["source"] == "builtin" and cur["persisted"] is True
    assert cur["layout"] == wl.BUILTIN_LAYOUTS["review"]
    assert cur["layout_digest"] == sw["layout_digest"] and cur["state_digest"] == sw["state_digest"]
    assert [e["name"] for e in cur["history"]] == ["writing", "review"]
    assert [e["action"] for e in cur["history"]] == ["init", "switch"]
    assert cur["history"][0] == {"seq": 0, "action": "init", "name": "writing", "from": None, "at": wl.DEFAULT_AT}
    assert cur["history"][1] == {"seq": 1, "action": "switch", "name": "review", "from": "writing", "at": T2}
    raw_cur = _current_path(root).read_bytes()
    assert raw_cur == canonical_bytes(loads_strict(raw_cur))
    assert loads_strict(raw_cur)["state_digest"] == sw["state_digest"]
    before = _snap(root)
    again = run_cli("--json", "workspace-layout", "--root", str(root), "switch", "review", "--at", T3)
    en = again.envelope()["result"]
    assert en["action"] == "already" and en["written"] is False and en["already"] is True and en["history_count"] == 2
    assert _snap(root) == before, "重复切换幂等不得写文件/追加历史"
    cur2 = run_cli("--json", "workspace-layout", "--root", str(root), "current").envelope()["result"]
    assert len(cur2["history"]) == 2 and cur2["state_digest"] == sw["state_digest"]
    _ok(_cli(root, "switch", "writing", "--at", T3))
    _ok(_cli(root, "switch", "review", "--at", T4))
    cur3 = _ok(_cli(root, "current"))
    assert [e["name"] for e in cur3["history"]] == ["writing", "review", "writing", "review"]
    assert [e["seq"] for e in cur3["history"]] == [0, 1, 2, 3]
    for i, e in enumerate(cur3["history"][1:], start=1):
        assert e["from"] == cur3["history"][i - 1]["name"]
    cur_proc = run_cli("--json", "workspace-layout", "--root", str(root), "current").envelope()["result"]
    assert cur_proc["history"] == cur3["history"] and cur_proc["state_digest"] == cur3["state_digest"]
    vr = _ok(_cli(root, "verify"))
    assert vr["state"] == "valid", vr["issues"]
    stale = _err(_cli(root, "verify", "review", "--expect-digest", "0" * 64), "NF-WLT-004")
    assert stale["result"]["state"] == "stale" and stale["result"]["items"][0]["stale"] is True
    _err(_cli(root, "show", "review", "--expect-digest", "0" * 64), "NF-WLT-004")
    _err(_cli(root, "switch", "ghost-room", "--at", T5), "NF-WLT-002")
    assert _ok(_cli(root, "current"))["active"] == "review"


# --------------------------------------------------------------------------- T06
def test_t06_custom_switch_reset_default_retains_custom(tmp_path: Path) -> None:
    root = _copy_fixture_root(tmp_path)
    cur = _ok(_cli(root, "current"))
    _validate("current", cur)
    assert cur["active"] == "focus" and cur["source"] == "custom" and cur["persisted"] is True
    assert cur["layout"] == loads_strict(_layout_path(root, "focus").read_bytes())
    assert cur["layout_digest"] == EX["custom"]["layout_digest"]
    assert [e["name"] for e in cur["history"]] == ["writing", "focus"]
    focus_raw = _layout_path(root, "focus").read_bytes()
    r = _ok(_cli(root, "reset-default", "--at", T2))
    _validate("operation", r)
    assert r["action"] == "reset" and r["written"] is True and r["name"] == "writing"
    assert r["active"] == "writing" and r["previous_active"] == "focus" and r["history_count"] == 3
    assert r["layout_digest"] == wl.BUILTIN_LAYOUTS["writing"]["layout_digest"]
    cur2 = _ok(_cli(root, "current"))
    assert cur2["active"] == "writing" and cur2["source"] == "builtin" and cur2["persisted"] is True
    assert cur2["layout_digest"] == wl.BUILTIN_LAYOUTS["writing"]["layout_digest"]
    assert [e["name"] for e in cur2["history"]] == ["writing", "focus", "writing"]
    assert cur2["history"][2]["action"] == "reset" and cur2["history"][2]["from"] == "focus" and cur2["history"][2]["at"] == T2
    assert _layout_path(root, "focus").read_bytes() == focus_raw, "reset-default 不得删改 custom 布局"
    lst = _ok(_cli(root, "list"))
    assert lst["active"] == "writing" and lst["active_state"] == "valid" and lst["count"] == 4
    assert next(x for x in lst["layouts"] if x["name"] == "focus")["valid"] is True and lst["corrupt"] == []
    assert _ok(_cli(root, "show", "focus"))["layout"] == loads_strict(focus_raw)
    vr = _ok(_cli(root, "verify"))
    assert vr["state"] == "valid", vr["issues"]
    before = _snap(root)
    r2 = _ok(_cli(root, "reset-default", "--at", T3))
    assert r2["action"] == "already" and r2["written"] is False and r2["history_count"] == 3
    assert _snap(root) == before, "重复 reset-default 幂等"
    sw = _ok(_cli(root, "switch", "focus", "--at", T4))
    assert sw["action"] == "switched" and sw["history_count"] == 4
    cur3 = _ok(_cli(root, "current"))
    assert cur3["active"] == "focus" and cur3["source"] == "custom" and [e["name"] for e in cur3["history"]] == ["writing", "focus", "writing", "focus"]
    r3 = _ok(_cli(root, "reset-default", "--at", T5))
    assert r3["active"] == "writing" and r3["history_count"] == 5
    cur4 = _ok(_cli(root, "current"))
    assert [e["name"] for e in cur4["history"]] == ["writing", "focus", "writing", "focus", "writing"]
    assert [e["action"] for e in cur4["history"]] == ["init", "switch", "reset", "switch", "reset"]
    assert _layout_path(root, "focus").read_bytes() == focus_raw
    assert _ok(_cli(root, "verify"))["state"] == "valid"


# --------------------------------------------------------------------------- T07
def test_t07_resolve_viewports_valid_geometry(tmp_path: Path) -> None:
    root = tmp_path / "root"
    seen_overflow = 0
    for name in wl.BUILTIN_NAMES:
        layout = wl.BUILTIN_LAYOUTS[name]
        for vp in EX["viewports"]:
            vw, vh = (int(x) for x in vp.split("x"))
            r = wl.resolve_layout(root, name, vp)
            assert r["viewport"] == {"width": vw, "height": vh} and r["name"] == name
            _check_geometry(r, layout)
            vr = wl.verify(root, resolved=r, resolved_label="mem")
            assert vr["state"] == "valid", (name, vp, vr["issues"])
            _validate("verify", vr)
            if vp in ("1440x900", "1024x768"):
                assert r["overflow"] == [], (name, vp, r["overflow"])
                assert len(r["rects"]) == len(layout["panels"])
            seen_overflow += len(r["overflow"])
            assert r == wl.resolve_layout(root, name, (vw, vh))
    assert seen_overflow > 0
    r = _ok(_cli(root, "resolve", "review", "--viewport", "1024x768"))
    _validate("resolved", r)
    assert r == wl.resolve_layout(root, "review", "1024x768")
    assert _ok(_cli(root, "resolve", "--viewport", "480x360")) == wl.resolve_layout(root, "writing", "480x360")
    for bad in ("1024", "1024X768", "0x0", "99999x900", "1024x10", "160x119", "1024.5x768", "1440x900x1", "abcxdef"):
        _err(_cli(root, "resolve", "writing", "--viewport", bad), "NF-WLT-001")
    assert not root.exists()


# --------------------------------------------------------------------------- T08
def test_t08_small_viewport_overflow_reasons_editor_visible(tmp_path: Path) -> None:
    root = tmp_path / "root"
    w = wl.resolve_layout(root, "writing", "480x360")
    _check_geometry(w, wl.BUILTIN_LAYOUTS["writing"])
    assert [(r["id"], r["x"], r["y"], r["w"], r["h"]) for r in w["rects"]] == [("editor", 0, 0, 480, 360)]
    assert w["overflow"] == [{"id": "outline", "reason": "insufficient_width"}, {"id": "inspector", "reason": "insufficient_width"}]
    assert w["rects"][0]["w"] >= 420 and w["rects"][0]["h"] >= 240
    rv = wl.resolve_layout(root, "review", "480x360")
    _check_geometry(rv, wl.BUILTIN_LAYOUTS["review"])
    rmap = {r["id"]: r for r in rv["rects"]}
    assert set(rmap) == {"editor", "inspector"}
    assert {o["id"]: o["reason"] for o in rv["overflow"]} == {"outline": "insufficient_width", "review": "insufficient_width"}
    assert rmap["editor"]["h"] == 260 and rmap["editor"]["w"] == 480
    assert rmap["inspector"] == {"id": "inspector", "x": 0, "y": 260, "w": 480, "h": 100, "visible": True}
    asm = wl.resolve_layout(root, "assembly", "480x360")
    _check_geometry(asm, wl.BUILTIN_LAYOUTS["assembly"])
    amap = {r["id"]: r for r in asm["rects"]}
    assert set(amap) == {"editor", "timeline"}
    assert {o["id"]: o["reason"] for o in asm["overflow"]} == {"assets": "insufficient_width", "preview": "insufficient_height", "inspector": "insufficient_width"}
    assert amap["editor"]["w"] == 480 and amap["editor"]["h"] == 250
    assert amap["timeline"]["y"] == 250 and amap["timeline"]["h"] == 110 and amap["timeline"]["w"] == 480
    focus_layout = loads_strict(_layout_path(ROOT_FX, "focus").read_bytes())
    fo = wl.resolve_layout(ROOT_FX, "focus", "480x360")
    _check_geometry(fo, focus_layout)
    assert {r["id"] for r in fo["rects"]} == {"editor", "timeline"}
    assert {o["id"]: o["reason"] for o in fo["overflow"]} == {"outline": "insufficient_width", "review": "insufficient_width", "inspector": "hidden_in_layout"}
    tiny = wl.resolve_layout(root, "writing", "320x240")
    _check_geometry(tiny, wl.BUILTIN_LAYOUTS["writing"])
    assert [(r["id"], r["w"], r["h"]) for r in tiny["rects"]] == [("editor", 320, 240)]
    assert wl.verify(root, resolved=tiny)["state"] == "valid"
    assert wl.verify(ROOT_FX, resolved=fo)["state"] == "valid"
    for res in (w, rv, asm):
        assert wl.verify(root, resolved=res)["state"] == "valid"
        for r in res["rects"]:
            assert r["w"] > 0 and r["h"] > 0 and r["x"] >= 0 and r["y"] >= 0
        for o in res["overflow"]:
            assert o["reason"] in ("insufficient_width", "insufficient_height", "hidden_in_layout")
        assert any(r["id"] == "editor" for r in res["rects"])


# --------------------------------------------------------------------------- T09
def test_t09_resolver_mechanics_custom_and_default_current(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    r = _ok(_cli(root, "resolve", "--viewport", "800x600"))
    assert r == wl.resolve_layout(root, "writing", "800x600")
    assert not root.exists(), "resolve 缺省读隐式 current 不得建目录"
    assert _ok(_cli(root, "resolve", "--viewport", "1024x768")) == wl.resolve_layout(root, "writing", "1024x768")
    w1440 = wl.resolve_layout(root, "writing", "1440x900")
    wmap = {x["id"]: x for x in w1440["rects"]}
    assert 180 <= wmap["outline"]["w"] <= 320 and 220 <= wmap["inspector"]["w"] <= 360 and wmap["editor"]["w"] >= 420
    assert sum(x["w"] for x in w1440["rects"]) == 1440
    ordered = sorted(w1440["rects"], key=lambda x: x["x"])
    assert ordered[0]["x"] == 0
    for a, b in zip(ordered, ordered[1:]):
        assert b["x"] == a["x"] + a["w"]
    w1024 = wl.resolve_layout(root, "writing", "1024x768")
    m = {x["id"]: x for x in w1024["rects"]}
    assert m["outline"]["w"] == 180 and m["inspector"]["w"] == 220 and m["editor"]["w"] == 624
    assert sum(x["w"] for x in w1024["rects"]) == 1024 and w1024["overflow"] == []
    a1024 = wl.resolve_layout(root, "assembly", "1024x768")
    am = {x["id"]: x for x in a1024["rects"]}
    assert am["preview"]["x"] == am["editor"]["x"] and am["preview"]["w"] == am["editor"]["w"]
    assert am["preview"]["y"] == 0 and am["editor"]["y"] == am["preview"]["y"] + am["preview"]["h"]
    assert am["timeline"]["x"] == 0 and am["timeline"]["w"] == 1024 and am["timeline"]["y"] == am["editor"]["y"] + am["editor"]["h"]
    focus_layout = loads_strict(_layout_path(ROOT_FX, "focus").read_bytes())
    f1440 = wl.resolve_layout(ROOT_FX, "focus", "1440x900")
    _check_geometry(f1440, focus_layout)
    assert {"id": "inspector", "reason": "hidden_in_layout"} in f1440["overflow"]
    assert "inspector" not in {x["id"] for x in f1440["rects"]}
    assert f1440 == wl.resolve_layout(ROOT_FX, "focus", "1440x900")
    assert wl.resolve_layout(root, "review", "1600x1200")["viewport"] == {"width": 1600, "height": 1200}
    _raises("NF-WLT-002", lambda: wl.resolve_layout(root, "ghost-room", "800x600"))
    _raises("NF-WLT-001", lambda: wl.resolve_layout(root, "Bad!", "800x600"))
    bad_root = _copy_fixture_root(tmp_path / "copy")
    p = _layout_path(bad_root, "focus")
    doc = loads_strict(p.read_bytes())
    doc["panels"][0]["order"] = 7
    p.write_bytes(canonical_bytes(doc))
    before = _snap(bad_root)
    _raises("NF-WLT-003", lambda: wl.resolve_layout(bad_root, "focus", "800x600"))
    _raises("NF-WLT-003", lambda: wl.current_layout(bad_root))
    assert _snap(bad_root) == before, "损坏时 resolve/current 零写"


# --------------------------------------------------------------------------- T10
def test_t10_verify_tamper_resolved_and_stale(tmp_path: Path) -> None:
    root = _copy_fixture_root(tmp_path)
    base = wl.verify(root)
    assert base["state"] == "valid" and base["counts"]["items"] == 5
    p = _layout_path(root, "focus")
    orig = p.read_bytes()
    orig_doc = loads_strict(orig)
    tampered = copy.deepcopy(orig_doc)
    tampered["panels"][0]["order"] = 3
    p.write_bytes(canonical_bytes(tampered))
    v = wl.verify(root, "focus")
    assert v["state"] == "corrupt" and {"layout_digest_mismatch", "id_mismatch"} & _codes(v), v["issues"]
    assert p.read_bytes() == canonical_bytes(tampered)
    _raises("NF-WLT-003", lambda: wl.show_layout(root, "focus"))
    _raises("NF-WLT-003", lambda: wl.switch_layout(root, "focus"))
    _raises("NF-WLT-003", lambda: wl.resolve_layout(root, "focus", "1024x768"))
    lst = wl.list_layouts(root)
    assert next(x for x in lst["layouts"] if x["name"] == "focus")["state"] == "corrupt"
    assert lst["corrupt"] == ["focus"]
    semantic = copy.deepcopy(orig_doc)
    semantic["panels"][0]["max_width"] = 100
    _resign_layout(semantic)
    p.write_bytes(canonical_bytes(semantic))
    v2 = wl.verify(root, "focus")
    assert v2["state"] == "corrupt" and "panels_invalid" in _codes(v2), v2["issues"]
    semantic2 = copy.deepcopy(orig_doc)
    semantic2["name"] = "writing"
    semantic2["builtin"] = True
    _resign_layout(semantic2)
    p.write_bytes(canonical_bytes(semantic2))
    v3 = wl.verify(root, "focus")
    assert v3["state"] == "corrupt" and {"name_mismatch", "builtin_flag_mismatch", "name_invalid"} & _codes(v3), v3["issues"]
    p.write_bytes(orig)
    assert wl.verify(root)["state"] == "valid"
    cp = _current_path(root)
    orig_cur = cp.read_bytes()
    orig_cdoc = loads_strict(orig_cur)
    for mutate in ("active", "history", "digest"):
        doc = copy.deepcopy(orig_cdoc)
        if mutate == "active":
            doc["active"] = "writing"
        elif mutate == "history":
            doc["history"] = doc["history"][:1]
        else:
            doc["state_digest"] = "0" * 64
        cp.write_bytes(canonical_bytes(doc))
        before = _snap(root)
        vv = wl.verify(root)
        assert vv["state"] == "corrupt" and vv["items"][-1]["kind"] == "active", (mutate, vv["issues"])
        _raises("NF-WLT-003", lambda: wl.current_layout(root))
        _raises("NF-WLT-003", lambda: wl.switch_layout(root, "writing"))
        _raises("NF-WLT-003", lambda: wl.reset_default(root))
        _raises("NF-WLT-003", lambda: wl.save_layout(root, "new-room", source="writing"))
        assert _snap(root) == before, "current 损坏时写命令拒绝且零写"
    hist_broken = copy.deepcopy(orig_cdoc)
    hist_broken["active"] = "writing"
    _resign_current(hist_broken)
    cp.write_bytes(canonical_bytes(hist_broken))
    vh = wl.verify(root)
    assert vh["state"] == "corrupt" and "history_invalid" in _codes(vh), vh["issues"]
    ghost_hist = [
        {"seq": 0, "action": "init", "name": "writing", "from": None, "at": wl.DEFAULT_AT},
        {"seq": 1, "action": "switch", "name": "ghost-room", "from": "writing", "at": T2},
    ]
    cp.write_bytes(canonical_bytes(wl._make_active("ghost-room", ghost_hist)))
    vg = wl.verify(root)
    assert vg["state"] == "corrupt" and "active_layout_missing" in _codes(vg), vg["issues"]
    _raises("NF-WLT-003", lambda: wl.current_layout(root))
    cp.write_bytes(orig_cur)
    assert wl.verify(root)["state"] == "valid"
    resolved = wl.resolve_layout(root, "writing", "1024x768")
    bad_r = copy.deepcopy(resolved)
    bad_r["rects"][0]["x"] += 1
    vr = wl.verify(root, resolved=bad_r, resolved_label="mem")
    assert vr["state"] == "corrupt" and {"resolved_digest_mismatch", "geometry_mismatch"} & _codes(vr), vr["issues"]
    bad_rf = tmp_path / "resolved-tampered.json"
    bad_rf.write_bytes(canonical_bytes(bad_r))
    _err(_cli(root, "verify", "--resolved", str(bad_rf)), "NF-WLT-003")
    resigned = _resign_resolved(copy.deepcopy(bad_r))
    vr2 = wl.verify(root, resolved=resigned, resolved_label="mem")
    assert vr2["state"] == "corrupt" and "geometry_mismatch" in _codes(vr2), vr2["issues"]
    reason_r = copy.deepcopy(resolved)
    reason_r["overflow"] = [{"id": "inspector", "reason": "hidden_in_layout"}]
    _resign_resolved(reason_r)
    vr3 = wl.verify(root, resolved=reason_r, resolved_label="mem")
    assert vr3["state"] == "corrupt" and "geometry_mismatch" in _codes(vr3), vr3["issues"]
    overlap_r = copy.deepcopy(resolved)
    overlap_r["rects"][1]["x"] = 0
    _resign_resolved(overlap_r)
    vr4 = wl.verify(root, resolved=overlap_r, resolved_label="mem")
    assert vr4["state"] == "corrupt" and "rects_overlap" in _codes(vr4), vr4["issues"]
    assert wl.verify(root, resolved=resolved, resolved_label="mem")["state"] == "valid"
    stale = wl.verify(root, "writing", expect_digest="0" * 64)
    assert stale["state"] == "stale" and stale["items"][0]["stale"] is True and _codes(stale) == {"expected_digest_mismatch"}
    _err(_cli(root, "verify", "writing", "--expect-digest", "0" * 64), "NF-WLT-004")
    _err(_cli(root, "verify", "writing", "--expect-digest", "xyz"), "NF-WLT-001")
    _err(_cli(root, "verify", "writing", "--expect-digest", "0" * 64, "--resolved", str(bad_rf)), "NF-WLT-001")
    junk = _layout_path(root, "junk")
    junk.write_bytes(b"{bad json")
    before = _snap(root)
    vj = wl.verify(root)
    assert vj["state"] == "corrupt" and "bad_json" in _codes(vj)
    lj = wl.list_layouts(root)
    assert lj["corrupt"] == ["junk"] and next(x for x in lj["layouts"] if x["name"] == "junk")["issues"][0]["code"] == "bad_json"
    _ok(_cli(root, "list"))
    assert _snap(root) == before
    assert _ok(_cli(root, "verify", "writing"))["state"] == "valid"
    badv = _copy_fixture_root(tmp_path / "badres")
    p2 = _layout_path(badv, "focus")
    docw = loads_strict(p2.read_bytes())
    docw["panels"][0]["region"] = "top"
    _resign_layout(docw)
    p2.write_bytes(canonical_bytes(docw))
    assert wl.verify(badv, "focus")["state"] == "corrupt"
    assert wl.verify(badv)["state"] == "corrupt"


# --------------------------------------------------------------------------- T11
def test_t11_real_cli_subprocess_envelope_human_stdin_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = run_cli("--json", "workspace-layout", "--root", str(root), "list")
    env = r.envelope()
    assert env["ok"] is True and env["exit"] == 0 and r.returncode == 0 and env["error"] is None
    assert env["result"]["count"] == 3 and env["result"]["active"] == "writing"
    h = run_cli("workspace-layout", "--root", str(root), "list")
    assert h.returncode == 0 and "workspace-layout 列表" in h.stdout and "writing" in h.stdout and "review" in h.stdout
    def_bytes = (FX / "definitions" / "focus.json").read_bytes()
    sv = run_cli("--json", "workspace-layout", "--root", str(root), "save", "focus", "--layout", "-", "--at", SAVED_AT, "--by", "human:fixture", stdin=def_bytes)
    sres = sv.envelope()["result"]
    assert sres["action"] == "saved" and sres["layout_digest"] == EX["custom"]["layout_digest"]
    assert _layout_path(root, "focus").read_bytes() == _layout_path(ROOT_FX, "focus").read_bytes()
    sw = run_cli("--json", "workspace-layout", "switch", "focus", "--at", SWITCHED_AT, "--root", str(root))
    assert sw.envelope()["ok"] is True
    assert _current_path(root).read_bytes() == _current_path(ROOT_FX).read_bytes()
    cu = run_cli("--json", "workspace-layout", "--root", str(root), "current").envelope()["result"]
    assert cu["active"] == "focus" and cu["source"] == "custom" and cu["state_digest"] == EX["custom"]["state_digest"]
    hs = run_cli("workspace-layout", "--root", str(root), "show", "focus")
    assert hs.returncode == 0 and "workspace-layout focus" in hs.stdout and "editor" in hs.stdout and "center" in hs.stdout
    hr = run_cli("workspace-layout", "--root", str(root), "resolve", "writing", "--viewport", "480x360")
    assert hr.returncode == 0 and "overflow" in hr.stdout and "insufficient_width" in hr.stdout
    e1 = run_cli("--json", "workspace-layout", "--root", str(root), "show", "nope")
    assert e1.returncode == 2 and e1.envelope()["error"]["code"] == "NF-WLT-002" and e1.envelope()["error"]["fix"]
    e2 = run_cli("--json", "workspace-layout", "--root", str(root), "save", "writing", "--from", "writing")
    assert e2.returncode == 1 and e2.envelope()["error"]["code"] == "NF-WLT-001"
    e3 = run_cli("--json", "workspace-layout", "--root", str(root), "save", "focus", "--from", "review")
    assert e3.returncode == 1 and e3.envelope()["error"]["code"] == "NF-WLT-005"
    e4 = run_cli("--json", "workspace-layout", "--root", str(root), "verify", "focus", "--expect-digest", "0" * 64)
    assert e4.returncode == 3 and e4.envelope()["error"]["code"] == "NF-WLT-004" and e4.envelope()["result"]["state"] == "stale"
    hd = run_cli("workspace-layout", "--root", str(root), "reset-default", "--at", T2)
    assert hd.returncode == 0 and "workspace-layout reset" in hd.stdout and "writing" in hd.stdout
    hr2 = run_cli("workspace-layout", "--root", str(root), "resolve", "--viewport", "800x600")
    assert hr2.returncode == 0 and "editor" in hr2.stdout
    assert run_cli("--json", "workspace-layout", "--root", str(root), "current").envelope()["result"]["active"] == "writing"


# --------------------------------------------------------------------------- T12
def test_t12_readonly_no_dirs_canonical_atomic_no_leftovers(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _ok(_cli(root, "list"))
    _ok(_cli(root, "current"))
    _ok(_cli(root, "resolve", "writing", "--viewport", "480x360"))
    _ok(_cli(root, "verify"))
    assert not root.exists(), "只读命令不得创建 root"
    _ok(_cli(root, "save", "room-a", "--from", "writing", "--at", SAVED_AT, "--by", "human:t"))
    _ok(_cli(root, "switch", "room-a", "--at", T2))
    files = _snap(root)
    assert set(files) == {"workspace-layouts/layouts/room-a.json", "workspace-layouts/current.json"}, files
    for p in root.rglob("*"):
        assert "tmp" not in p.name.lower() and ("undef" + "ined") not in p.name.lower(), p
        if p.is_file():
            raw = p.read_bytes()
            assert not raw.startswith(BOM) and b"\r\n" not in raw, p
            assert raw == canonical_bytes(loads_strict(raw)), p
            _validate("record" if p.parent.name == "layouts" else "active", loads_strict(raw))
    before = _snap(root)
    _ok(_cli(root, "list"))
    _ok(_cli(root, "show", "room-a"))
    _ok(_cli(root, "show", "writing"))
    _ok(_cli(root, "current"))
    _ok(_cli(root, "resolve", "--viewport", "1024x768"))
    _ok(_cli(root, "resolve", "room-a", "--viewport", "1440x900"))
    _ok(_cli(root, "verify"))
    _ok(_cli(root, "verify", "room-a"))
    assert _snap(root) == before, "只读命令必须零写"
    _err(_cli(root, "switch", "ghost-room", "--at", T3), "NF-WLT-002")
    _err(_cli(root, "switch", "Bad!", "--at", T3), "NF-WLT-001")
    _err(_cli(root, "save", "room-b", "--from", "ghost-room", "--at", T3), "NF-WLT-002")
    _err(_cli(root, "save", "room-c", "--layout", str(tmp_path / "not-there.json"), "--at", T3), "NF-WLT-002")
    _err(_cli(root, "reset-default", "--at", "not-a-time"), "NF-WLT-001")
    assert _snap(root) == before, "失败写操作必须零写"
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if a.dest == "command").choices["workspace-layout"]
    ssub = next(a for a in sub._actions if getattr(a, "dest", "") == "workspace_layout_cmd")
    assert set(ssub.choices) == set(SUBS)
    raw = loads_strict(_current_path(root).read_bytes())
    assert raw["active"] == "room-a" and [e["name"] for e in raw["history"]] == ["writing", "room-a"]
    assert _ok(_cli(root, "verify"))["state"] == "valid"


# --------------------------------------------------------------------------- T13
def test_t13_performance(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf"
    t0 = time.perf_counter()
    sources = ["writing", "review", "assembly"]
    names = []
    for i in range(12):
        nm = "room-%02d" % i
        names.append(nm)
        op = wl.save_layout(root, nm, source=sources[i % 3], at=SAVED_AT, by="human:perf")
        assert op["action"] == "saved"
    for i, nm in enumerate(names):
        op = wl.switch_layout(root, nm, at="2026-12-19T12:%02d:00Z" % i)
        assert op["action"] == "switched"
    resolved = 0
    for nm in names:
        for vp in EX["viewports"]:
            res = wl.resolve_layout(root, nm, vp)
            assert res["resolved_digest"]
            resolved += 1
    vr = wl.verify(root)
    assert vr["state"] == "valid" and vr["counts"]["layouts"] == 15, vr["issues"]
    cur = wl.current_layout(root)
    assert cur["active"] == names[-1] and len(cur["history"]) == 13
    last = wl.resolve_layout(root, names[-1], "1440x900")
    assert wl.verify(root, resolved=last, resolved_label="perf")["state"] == "valid"
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_69_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert resolved == 48
    big = wl.resolve_layout(root, "assembly", "1600x1200")
    assert big["viewport"] == {"width": 1600, "height": 1200}
    _check_geometry(big, wl.BUILTIN_LAYOUTS["assembly"])
    cli_t = time.perf_counter()
    _ok(_cli(root, "list"))
    _ok(_cli(root, "verify"))
    _ok(_cli(root, "resolve", "room-00", "--viewport", "1024x768"))
    perf_results.append(perf_gate.check_samples("v7_69_e2e.elapsed_cli_t.max", budget_ms=10000.0, metric="max", samples_ms=[(time.perf_counter() - cli_t) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_fixture_rebuild_hygiene_regression(tmp_path: Path) -> None:
    staging = tmp_path / "rebuild"
    wl.save_layout(staging, "focus", definition=FOCUS_DEF, at=SAVED_AT, by="human:fixture")
    wl.switch_layout(staging, "focus", at=SWITCHED_AT)
    assert _layout_path(staging, "focus").read_bytes() == _layout_path(ROOT_FX, "focus").read_bytes()
    assert _current_path(staging).read_bytes() == _current_path(ROOT_FX).read_bytes()
    for rel, meta in EX["files"].items():
        assert hashlib.sha256((staging / rel[len("root/"):]).read_bytes()).hexdigest() == meta["sha256"], rel
    files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC, CODES_FILE, FX / "examples.json"]
    files += sorted(SCHEMA_ROOT.glob("*.json"))
    files += [p for p in sorted(FX.rglob("*")) if p.is_file()]
    for path in files:
        data = path.read_bytes()
        assert not data.startswith(BOM), path
        assert b"\r\n" not in data, ("CRLF", path)
        data.decode("utf-8")
    for path in (MODULE, CMD_MODULE, TEST_FILE, FX / "examples.json"):
        txt = path.read_text(encoding="utf-8")
        assert ("undef" + "ined") not in txt and ("temp" + "/") not in txt, path
    ss_root = tmp_path / "ss-regression"
    ss.save(ss_root, "work-a", copy.deepcopy(ss.DEFAULT_SCENE), at="2026-12-19T10:00:00Z")
    restored = ss.restore(ss_root, "work-a")
    assert restored["scene"] == ss.DEFAULT_SCENE and restored["snapshot_digest"] == ss.save(ss_root, "work-a", copy.deepcopy(ss.DEFAULT_SCENE), at="2026-12-19T10:00:00Z")["snapshot_digest"]
    assert ss.verify(ss_root)["state"] == "valid"
    parser = nf_cli.build_parser()
    choices = set(next(a for a in parser._actions if a.dest == "command").choices)
    assert {"session-snapshot", "undo-tree", "collab-edit", "action-chain", "workspace-layout"} <= choices
    fns = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(fns) == 14, fns
    src = TEST_FILE.read_text(encoding="utf-8")
    assert "time." + "sleep" not in src and "sleep" + "(" not in src
    assert ss.DEFAULT_SNAPSHOT["snapshot_digest"]
    assert wl.verify(ROOT_FX)["state"] == "valid"
    for path in (MODULE, CMD_MODULE, TEST_FILE, *sorted(SCHEMA_ROOT.glob("*.json")), *[p for p in sorted(FX.rglob("*")) if p.is_file()]):
        txt = path.read_text(encoding="utf-8")
        assert ("nf-workspace-layout" in txt or "workspace_layout" in txt), path.name
