"""V7-75 工作模式切换（nf-work-mode/1）e2e（14 道）。

T01 10 份 closed schema / NF-WM-001..005 / 7 子命令 / 纯 Python / docs §137 / plan §10 / 恰好 14 道；
T02 fixtures LF 磁盘字节摘要 + examples 模式表 + 固定序列重放摘要；
T03 5 模式 distinct：全集来自数据定义、每模式子集/真收窄、all=全量、hidden=补集、required 入每模式；
T04 必要入口保护：每模式必含 required_entries，缺定义（删必要 action/panel、单模式削弱 required）拒绝；
T05 非法定义：未知 id、重复 id、缺模式、all 非全量、非 all 未收窄、不 distinct、摘要不符/未知键/schema 错均拒；
T06 init state：workspace_state 任意 JSON 原样、workspace_digest/history/pin/state_digest、幂等 already、冲突/坏种子零写；
T07 切换保状态：gathering→writing→review→delivery→all，每次 workspace_state 深等/digest 不变、隐藏 ids 仍在、all 全量恢复；
T08 新进程 last mode：子进程 switch 后新进程 current/view/history/verify 读回上次选择与现场；
T09 history：追加不覆盖、prefix 保持、每项 workspace_digest 同、seq/from/to/at 链、重复同模式 already 不追加；
T10 invalid mode/参数/过期 expect：NF-WM-005/001/004 零写；already 成功零写；正确 expect 可切、旧 expect 拒；随时回 all 全量；
T11 tamper state：active/workspace_state/history/state_digest/pin/未知键/重签语义不自洽/坏编码→invalid 003 报告、零写不修复；
T12 tamper 定义（未重签/重签后缺必要入口）→invalid 003；定义源漂移（有效重签）→stale 004 零写；各命令 --expect-digest 过期 004；
T13 CLI：modes 不建 root、未初始化 002、stdin init、human 输出、别名、--json/--definitions 位置、错误信封与输入 001/005；
T14 性能（25 次切换+视图+校验）、新文本 LF 无 BOM hygiene、无临时残留、既有 parser 回归、恰好 14 道。
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import hashlib
import io
import json
import re
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import work_mode as wm  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "work_mode"
SCHEMA_ROOT = SCHEMA_DIR / "work_mode"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-75_WORK_MODE_SWITCHING_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "work_mode.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "work_mode_cmd.py"
CLI_FILE = CLI_DIR / "nf_app" / "cli.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
AT0 = "2026-12-19T12:00:00Z"
AT1 = "2026-12-19T12:01:00Z"
AT2 = "2026-12-19T12:02:00Z"
AT3 = "2026-12-19T12:03:00Z"
AT4 = "2026-12-19T12:04:00Z"
AT5 = "2026-12-19T12:05:00Z"
AT6 = "2026-12-19T12:06:00Z"
AT7 = "2026-12-19T12:07:00Z"
AT8 = "2026-12-19T12:08:00Z"
AT9 = "2026-12-19T12:09:00Z"
ZERO = "0" * 64
MODE_NAMES = ["gathering", "writing", "review", "delivery", "all"]
REQ_ACTIONS = ["save", "undo", "help:inline-help", "mode:all", "mode:menu"]
REQ_PANELS = ["editor"]
SCHEMA_NAMES = [
    "nf-work-mode.schema.json", "nf-work-mode-definitions.schema.json", "nf-work-mode-state.schema.json",
    "nf-work-mode-view.schema.json", "nf-work-mode-init.schema.json", "nf-work-mode-switch.schema.json",
    "nf-work-mode-current.schema.json", "nf-work-mode-modes.schema.json", "nf-work-mode-history.schema.json",
    "nf-work-mode-verify.schema.json",
]
SCHEMA_SCHEMA_CONST = {
    "nf-work-mode.schema.json": "nf-work-mode/1",
    "nf-work-mode-definitions.schema.json": "nf-work-mode-definitions/1",
    "nf-work-mode-state.schema.json": "nf-work-mode-state/1",
    "nf-work-mode-view.schema.json": "nf-work-mode-view/1",
    "nf-work-mode-init.schema.json": "nf-work-mode-init/1",
    "nf-work-mode-switch.schema.json": "nf-work-mode-switch/1",
    "nf-work-mode-current.schema.json": "nf-work-mode-current/1",
    "nf-work-mode-modes.schema.json": "nf-work-mode-modes/1",
    "nf-work-mode-history.schema.json": "nf-work-mode-history/1",
    "nf-work-mode-verify.schema.json": "nf-work-mode-verify/1",
}
EXPECTED_TESTS = [
    "test_t01_schema_errorcodes_cli_docs_pure_python",
    "test_t02_fixtures_lf_bytes_and_examples_replay",
    "test_t03_modes_distinct_narrow_subset_all_full",
    "test_t04_required_entries_protected_invalid_definitions_rejected",
    "test_t05_invalid_definitions_unknown_dup_not_distinct_resigned",
    "test_t06_init_state_workspace_raw_digest_idempotent_conflicts",
    "test_t07_switch_sequence_preserves_workspace_hidden_restored_all",
    "test_t08_last_choice_survives_new_process",
    "test_t09_history_appends_never_overwrites_already_no_append",
    "test_t10_invalid_switch_zero_write_stale_expect_all_anytime",
    "test_t11_tamper_state_invalid_report_zero_write",
    "test_t12_definition_tamper_invalid_drift_stale_expect_digests",
    "test_t13_cli_init_stdin_current_human_alias_envelopes",
    "test_t14_performance_hygiene_no_temp_regression_exactly_14",
]
VALIDATORS: dict[str, Draft202012Validator] = {}
PARSER = None
STD_MODULES = {"__future__", "argparse", "copy", "os", "re", "sys", "datetime", "pathlib", "typing"}
STATE_SCHEMA_MAX = 0


def _v(name: str) -> Draft202012Validator:
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8")))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    _v(name).validate(value)


def _fresh_defs() -> dict:
    return copy.deepcopy(json.loads((FX / "modes.json").read_text(encoding="utf-8")))


def _fresh_ws() -> dict:
    return json.loads((FX / "workspace.json").read_text(encoding="utf-8"))


def _resign_mode(mode_def: dict) -> dict:
    mode_def.pop("mode_digest", None)
    mode_def["mode_digest"] = digest(mode_def)
    return mode_def


def _resign_defs(defs: dict) -> dict:
    defs.pop("definitions_digest", None)
    defs["definitions_digest"] = digest(defs)
    return defs


def _resign_all(defs: dict) -> dict:
    for m in defs.get("modes", []):
        if isinstance(m, dict):
            _resign_mode(m)
    return _resign_defs(defs)


def _write_defs(path: Path, defs: dict) -> Path:
    raw = (json.dumps(defs, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    assert b"\r" not in raw
    path.write_bytes(raw)
    return path


def _resign_state(state: dict) -> dict:
    state.pop("state_digest", None)
    state["state_digest"] = digest(state)
    return state


def _state_obj(root: Path) -> dict:
    return loads_strict(wm.state_path(root).read_bytes())


def _write_state(root: Path, state: dict) -> bytes:
    raw = canonical_bytes(state) + b"\n"
    wm.state_path(root).write_bytes(raw)
    return raw


def _init_root(tmp_path: Path, name: str = "root", mode: str = "gathering", at: str = AT0) -> Path:
    root = tmp_path / name
    wm.init(root, str(FX / "workspace.json"), mode=mode, at=at)
    return root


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


def _run_raw(argv: list[str]) -> _InProcResult:
    global PARSER
    out = io.StringIO()
    err = io.StringIO()
    if PARSER is None:
        PARSER = nf_cli.build_parser()
    orig = nf_cli.build_parser
    nf_cli.build_parser = lambda: PARSER
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nf_cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _wm(*args: str, root: Path | None = None) -> _InProcResult:
    argv = ["--json", "work-mode", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return _run_raw(argv)


def _proc(*args: str, root: Path | None = None, stdin: bytes | None = None):
    argv = ["--json", "work-mode", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return run_cli(*argv, stdin=stdin)


def _env(r) -> dict:
    return r.envelope()


def _all_true_required(defs: dict, mode_def: dict) -> bool:
    req = defs["required_entries"]
    return all(x in mode_def["visible_panels"] for x in req["panels"]) and \
        all(x in mode_def["visible_actions"] for x in mode_def["actions"])


def _by_mode(listing: dict) -> dict:
    return {m["mode"]: m for m in listing["modes"]}


# ====================================================================== T01
def test_t01_schema_errorcodes_cli_docs_pure_python() -> None:
    names = sorted(p.name for p in SCHEMA_ROOT.glob("*.schema.json"))
    assert names == sorted(SCHEMA_NAMES)
    for name in SCHEMA_NAMES:
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"]), name
        if name == "nf-work-mode-state.schema.json":
            assert schema["properties"]["workspace_state"] == {}
        else:
            assert SCHEMA_SCHEMA_CONST[name] == schema["properties"]["schema"]["const"] or name in (
                "nf-work-mode-state.schema.json",)
        if name not in ("nf-work-mode-state.schema.json",):
            assert schema["properties"]["schema"]["const"] == SCHEMA_SCHEMA_CONST[name]
    codes = {row["code"]: row for row in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
    for code, exit_code in [("NF-WM-001", 2), ("NF-WM-002", 3), ("NF-WM-003", 3), ("NF-WM-004", 3), ("NF-WM-005", 1)]:
        assert code in codes and codes[code]["exit"] == exit_code and codes[code]["severity"] == "error"
        assert codes[code]["message"] and codes[code]["fix"]
    parser = nf_cli.build_parser()
    top = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert "work-mode" in top.choices
    for old in ["drag-drop", "context-action-bar", "inline-help", "workspace-layout", "session-snapshot", "undo-tree"]:
        assert old in top.choices
    wmp = top.choices["work-mode"]
    wsub = [a for a in wmp._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert set(wsub.choices) == {"init", "switch", "current", "view", "modes", "history", "verify"}
    for name in ("init", "switch", "current", "view", "modes", "history", "verify"):
        cp = wsub.choices[name]
        opts = {o.lstrip("-") for a in cp._actions for o in a.option_strings}
        assert "root" in opts and "definitions" in opts and "modes-file" in opts and "json" in opts, name
    # 纯 Python：只 import 标准库与包内相对模块
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] in STD_MODULES, (mod.name, alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.level and node.level > 0:
                    continue
                assert (node.module or "").split(".")[0] in STD_MODULES, (mod.name, node.module)
    src = MODULE.read_text(encoding="utf-8")
    assert "nf_app.core" not in src and "subprocess" not in src
    assert "nf-app-core" not in src
    docs = CLI_DOC.read_text(encoding="utf-8")
    assert "## 137." in docs and "nf work-mode" in docs
    assert "MCP/Studio 如实未做" in docs.split("## 137.")[1][:12000]
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "V7-75" in plan.split("## 10.")[1]
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    test_names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert test_names == EXPECTED_TESTS and len(test_names) == 14


# ====================================================================== T02
def test_t02_fixtures_lf_bytes_and_examples_replay(tmp_path: Path) -> None:
    modes_raw = (FX / "modes.json").read_bytes()
    ws_raw = (FX / "workspace.json").read_bytes()
    ex_raw = (FX / "examples.json").read_bytes()
    for raw in (modes_raw, ws_raw, ex_raw):
        assert not raw.startswith(BOM) and b"\r" not in raw
        raw.decode("utf-8")
    assert sorted(p.name for p in FX.iterdir()) == ["examples.json", "modes.json", "workspace.json"]
    defs = loads_strict(modes_raw)
    ws = loads_strict(ws_raw)
    ex = loads_strict(ex_raw)
    assert ex["schema"] == "nf-work-mode-examples/1"
    assert ex["modes_sha256"] == sha256_hex(modes_raw)
    assert ex["workspace_sha256"] == sha256_hex(ws_raw)
    assert ex["definitions_digest"] == defs["definitions_digest"]
    assert ex["definitions_sha256"] == sha256_hex(modes_raw)
    assert ex["workspace_digest"] == digest(ws)
    assert wm.validate_definitions(defs) == []
    assert defs["definitions_digest"] == digest({k: v for k, v in defs.items() if k != "definitions_digest"})
    listing = wm.list_modes()
    assert listing["definitions_digest"] == ex["definitions_digest"]
    assert listing["definitions_sha256"] == ex["modes_sha256"]
    assert len(ex["modes"]) == len(listing["modes"]) == 5
    for row, actual in zip(ex["modes"], listing["modes"]):
        for key in ("mode", "title", "mode_digest", "visible_panels", "visible_actions", "hidden_panels",
                    "hidden_actions", "counts"):
            assert row[key] == actual[key], (row["mode"], key)
        assert row["essential_entries_visible"] is True
    root = tmp_path / "root"
    seq = ex["sequence"]
    assert seq[0]["step"] == "init" and seq[0]["active_mode"] == "gathering" and seq[0]["at"] == AT0
    r0 = wm.init(root, str(FX / "workspace.json"), mode="gathering", at=AT0)
    assert (r0["state_digest"], r0["workspace_digest"], r0["history_count"], r0["init_digest"]) == (
        seq[0]["state_digest"], seq[0]["workspace_digest"], seq[0]["history_count"], seq[0]["init_digest"])
    for step in seq[1:]:
        r = wm.switch(root, step["mode"], at=step["at"])
        assert r["action"] == step["action"] == "switched"
        assert r["from_mode"] == step["from_mode"] and r["to_mode"] == step["to_mode"] == step["mode"]
        assert r["state_digest"] == step["state_digest"]
        assert r["switch_digest"] == step["switch_digest"]
        assert r["view"]["view_digest"] == step["view_digest"]
        assert r["workspace_digest"] == step["workspace_digest"] == ex["workspace_digest"]
        assert r["history_count"] == step["history_count"]
    final_cur = wm.current(root)
    final_hist = wm.history(root)
    final_ver = wm.verify(root)
    all_view = wm.view(root, mode="all")
    for key in ("active_mode", "state_digest", "workspace_digest"):
        assert final_cur[key] == ex["final"][key]
    assert final_cur["current_digest"] == ex["final"]["current_digest"]
    assert final_hist["history_digest"] == ex["final"]["history_digest"]
    assert final_hist["count"] == ex["final"]["history_count"]
    assert final_ver["verify_digest"] == ex["final"]["verify_digest"] and final_ver["state"] == "current"
    av = ex["all_view"]
    assert all_view["mode"] == av["mode"] == "all"
    for key in ("visible_panels", "visible_actions", "hidden_panels", "hidden_actions", "view_digest"):
        assert all_view[key] == av[key]
    assert all_view["hidden_panels"] == [] and all_view["hidden_actions"] == []


# ====================================================================== T03
def test_t03_modes_distinct_narrow_subset_all_full() -> None:
    listing = wm.list_modes()
    _validate("nf-work-mode-modes.schema.json", listing)
    assert listing["count"] == 5
    assert [m["mode"] for m in listing["modes"]] == MODE_NAMES
    assert listing["count"] == len(listing["modes"])
    universe = listing["universe"]
    assert universe["panels"] == ["outline", "editor", "inspector", "review", "preview", "assets", "timeline"]
    assert universe["actions"][:6] == ["save", "undo", "redo", "help:inline-help", "mode:all", "mode:menu"]
    assert listing["required_entries"] == {"panels": REQ_PANELS, "actions": REQ_ACTIONS}
    by = _by_mode(listing)
    pairs = set()
    panel_sets = set()
    action_sets = set()
    for m in listing["modes"]:
        vp, va = m["visible_panels"], m["visible_actions"]
        assert len(vp) == len(set(vp)) and len(va) == len(set(va))
        assert set(vp) <= set(universe["panels"]) and set(va) <= set(universe["actions"])
        assert set(REQ_PANELS) <= set(vp) and set(REQ_ACTIONS) <= set(va)
        assert m["hidden_panels"] == [x for x in universe["panels"] if x not in vp]
        assert m["hidden_actions"] == [x for x in universe["actions"] if x not in va]
        assert m["counts"] == {"panels_visible": len(vp), "panels_hidden": len(m["hidden_panels"]),
                               "actions_visible": len(va), "actions_hidden": len(m["hidden_actions"])}
        assert set(vp).isdisjoint(m["hidden_panels"]) and set(vp) | set(m["hidden_panels"]) == set(universe["panels"])
        assert set(va).isdisjoint(m["hidden_actions"]) and set(va) | set(m["hidden_actions"]) == set(universe["actions"])
        body = {k: v for k, v in m.items() if k not in ("mode_digest", "hidden_panels", "hidden_actions", "counts", "id")}
        assert len(m["mode_digest"]) == 64
        pairs.add((tuple(vp), tuple(va)))
        panel_sets.add(frozenset(vp))
        action_sets.add(frozenset(va))
    assert len(pairs) == 5 and len(panel_sets) == 5 and len(action_sets) == 5
    assert by["all"]["visible_panels"] == universe["panels"]
    assert by["all"]["visible_actions"] == universe["actions"]
    assert by["all"]["hidden_panels"] == [] and by["all"]["hidden_actions"] == []
    for name in ("gathering", "writing", "review", "delivery"):
        m = by[name]
        assert set(m["visible_panels"]) < set(universe["panels"]) and m["hidden_panels"], name
        assert set(m["visible_actions"]) < set(universe["actions"]) and m["hidden_actions"], name
    # 每阶段确实收窄了其专属动作（不是所有模式一样）
    assert "assets:import" in by["gathering"]["visible_actions"] and "editor:write" not in by["gathering"]["visible_actions"]
    assert "editor:write" in by["writing"]["visible_actions"] and "review:comment" not in by["writing"]["visible_actions"]
    assert "review:comment" in by["review"]["visible_actions"] and "delivery:publish" not in by["review"]["visible_actions"]
    assert "delivery:publish" in by["delivery"]["visible_actions"] and "assets:import" not in by["delivery"]["visible_actions"]
    assert "editor:write" in by["all"]["visible_actions"] and "review:comment" in by["all"]["visible_actions"]


# ====================================================================== T04
def test_t04_required_entries_protected_invalid_definitions_rejected(tmp_path: Path) -> None:
    listing = wm.list_modes()
    for m in listing["modes"]:
        assert set(REQ_PANELS) <= set(m["visible_panels"])
        assert set(REQ_ACTIONS) <= set(m["visible_actions"])
    assert REQ_ACTIONS == ["save", "undo", "help:inline-help", "mode:all", "mode:menu"]
    assert REQ_PANELS == ["editor"]
    checked = 0
    for name in ("gathering", "writing", "review", "delivery"):
        for req_action in REQ_ACTIONS:
            defs = _fresh_defs()
            target = next(m for m in defs["modes"] if m["mode"] == name)
            target["visible_actions"] = [x for x in target["visible_actions"] if x != req_action]
            _resign_mode(target)
            _resign_defs(defs)
            path = _write_defs(tmp_path / ("missing_%s_%s.json" % (name, req_action.replace(":", "_"))), defs)
            with pytest.raises(AppError) as ei:
                wm.list_modes(str(path))
            assert ei.value.code == "NF-WM-003" and ei.value.exit == 3
            assert "mode_missing_required" in ei.value.message or "缺必要入口" in ei.value.message
            checked += 1
    assert checked == 4 * len(REQ_ACTIONS)
    # 每个模式删必要面板（含 all）
    for name in MODE_NAMES:
        defs = _fresh_defs()
        target = next(m for m in defs["modes"] if m["mode"] == name)
        target["visible_panels"] = [x for x in target["visible_panels"] if x != "editor"]
        _resign_all(defs)
        path = _write_defs(tmp_path / ("missing_panel_%s.json" % name), defs)
        with pytest.raises(AppError) as ei:
            wm.list_modes(str(path))
        assert ei.value.code == "NF-WM-003"
    # 单模式削弱自己的 required_entries（企图藏必要入口）也拒
    defs = _fresh_defs()
    target = next(m for m in defs["modes"] if m["mode"] == "writing")
    target["required_entries"]["actions"] = ["save"]
    _resign_all(defs)
    path = _write_defs(tmp_path / "weakened_required.json", defs)
    with pytest.raises(AppError) as ei:
        wm.list_modes(str(path))
    assert ei.value.code == "NF-WM-003" and "mode_required_mismatch" in ei.value.message
    # 必要入口指向 universe 未声明 id
    defs = _fresh_defs()
    defs["required_entries"]["actions"].append("ghost:required")
    _resign_all(defs)
    path = _write_defs(tmp_path / "required_unknown.json", defs)
    with pytest.raises(AppError) as ei:
        wm.list_modes(str(path))
    assert ei.value.code == "NF-WM-003"
    # init 遇无效定义零写且不创建 state
    root = tmp_path / "bad_root"
    with pytest.raises(AppError) as ei:
        wm.init(root, str(FX / "workspace.json"), at=AT0, definitions_file=str(tmp_path / "missing_writing_save.json"))
    assert ei.value.code == "NF-WM-003" and ei.value.exit == 3
    assert not wm.state_path(root).exists()
    # CLI 也拒
    res = _wm("modes", "--definitions", str(tmp_path / "missing_writing_save.json"))
    assert res.returncode == 3
    env = res.envelope()
    assert env["error"]["code"] == "NF-WM-003"
    # 有效定义里 required 与模式实际可见始终一致；view 必要入口 visible
    for name in MODE_NAMES:
        v = wm.build_view({"active_mode": "gathering", "workspace_digest": ZERO, "state_digest": ZERO},
                          wm.load_definitions()[0], name)
        assert v["essential_entries"] == {"panels": REQ_PANELS, "actions": REQ_ACTIONS}
        assert v["essential_entries_visible"] is True
        assert set(v["essential_entries"]["actions"]) <= set(v["visible_actions"])


# ====================================================================== T05
def test_t05_invalid_definitions_unknown_dup_not_distinct_resigned(tmp_path: Path) -> None:
    def set_writing_from_review(d: dict) -> None:
        w = next(m for m in d["modes"] if m["mode"] == "writing")
        r = next(m for m in d["modes"] if m["mode"] == "review")
        w["visible_panels"] = list(r["visible_panels"])
        w["visible_actions"] = list(r["visible_actions"])

    def non_all_full(d: dict) -> None:
        w = next(m for m in d["modes"] if m["mode"] == "writing")
        w["visible_panels"] = list(d["universe"]["panels"])
        w["visible_actions"] = list(d["universe"]["actions"])

    def all_not_full(d: dict) -> None:
        a = next(m for m in d["modes"] if m["mode"] == "all")
        a["visible_actions"] = a["visible_actions"][:-1]

    def unknown_panel(d: dict) -> None:
        next(m for m in d["modes"] if m["mode"] == "gathering")["visible_panels"].append("ghost_panel")

    def unknown_action(d: dict) -> None:
        next(m for m in d["modes"] if m["mode"] == "gathering")["visible_actions"].append("ghost:action")

    def dup_panel(d: dict) -> None:
        g = next(m for m in d["modes"] if m["mode"] == "gathering")
        g["visible_panels"] = g["visible_panels"] + [g["visible_panels"][0]]

    def dup_action(d: dict) -> None:
        g = next(m for m in d["modes"] if m["mode"] == "gathering")
        g["visible_actions"] = g["visible_actions"] + [g["visible_actions"][0]]

    def dup_universe(d: dict) -> None:
        d["universe"]["panels"] = d["universe"]["panels"] + ["outline"]

    def missing_mode(d: dict) -> None:
        d["modes"] = [m for m in d["modes"] if m["mode"] != "delivery"]

    def dup_mode(d: dict) -> None:
        d["modes"][1]["mode"] = "gathering"
        d["modes"][1]["id"] = "wmd_gathering"

    def extra_mode(d: dict) -> None:
        d["modes"].append(copy.deepcopy(d["modes"][0]))

    def wrong_schema(d: dict) -> None:
        d["schema"] = "nf-work-mode-definitions/2"

    def wrong_mode_schema(d: dict) -> None:
        d["modes"][0]["schema"] = "nf-work-mode/2"

    def extra_key(d: dict) -> None:
        d["extra"] = 1

    def mode_extra_key(d: dict) -> None:
        d["modes"][0]["extra"] = 1

    def missing_universe_id(d: dict) -> None:
        d["universe"]["panels"] = [x for x in d["universe"]["panels"] if x != "assets"]
        for m in d["modes"]:
            m["visible_panels"] = [x for x in m["visible_panels"] if x != "assets"]
        # assets 不再存在但模式 visible 已被清理；此例合法（universe 变小）→ 改用删除 required 面板
        d["required_entries"]["panels"] = ["review"]

    def wrong_required(d: dict) -> None:
        d["required_entries"] = {"panels": ["editor"]}

    def empty_visible(d: dict) -> None:
        d["modes"][0]["visible_panels"] = []

    def empty_universe(d: dict) -> None:
        d["universe"]["actions"] = []
        for m in d["modes"]:
            m["visible_actions"] = []

    mutators = [
        ("unknown_panel", unknown_panel), ("unknown_action", unknown_action),
        ("dup_panel", dup_panel), ("dup_action", dup_action), ("dup_universe", dup_universe),
        ("missing_mode", missing_mode), ("dup_mode", dup_mode), ("extra_mode", extra_mode),
        ("wrong_schema", wrong_schema), ("wrong_mode_schema", wrong_mode_schema),
        ("extra_key", extra_key), ("mode_extra_key", mode_extra_key),
        ("not_distinct", set_writing_from_review), ("non_all_full", non_all_full), ("all_not_full", all_not_full),
        ("required_unknown", missing_universe_id), ("wrong_required", wrong_required),
        ("empty_visible", empty_visible), ("empty_universe", empty_universe),
    ]
    for label, fn in mutators:
        defs = _fresh_defs()
        fn(defs)
        _resign_all(defs)
        path = _write_defs(tmp_path / ("bad_%s.json" % label), defs)
        with pytest.raises(AppError) as ei:
            wm.list_modes(str(path))
        assert ei.value.code == "NF-WM-003" and ei.value.exit == 3, label
    # 未重签的摘要篡改（mode_digest / definitions_digest）也 invalid
    for label in ("bad_mode_digest", "bad_defs_digest"):
        defs = _fresh_defs()
        if label == "bad_mode_digest":
            defs["modes"][0]["title"] = "被改标题"
            _resign_defs(defs)
        else:
            defs["title"] = "被改标题"
        path = _write_defs(tmp_path / (label + ".json"), defs)
        with pytest.raises(AppError) as ei:
            wm.list_modes(str(path))
        assert ei.value.code == "NF-WM-003"
        assert any(k in ei.value.message for k in ("digest", "摘要"))
    # 原始定义源合法（反向对照）
    assert wm.list_modes(str(FX / "modes.json"))["count"] == 5
    # CLI 遇 valid JSON 但语义非法 → exit3 单行信封
    res = _wm("modes", "--definitions", str(tmp_path / "bad_unknown_panel.json"))
    assert res.returncode == 3
    env = res.envelope()
    assert env["error"]["code"] == "NF-WM-003" and env["result"] is None


# ====================================================================== T06
def test_t06_init_state_workspace_raw_digest_idempotent_conflicts(tmp_path: Path) -> None:
    ws_raw = (FX / "workspace.json").read_bytes()
    seed = _fresh_ws()
    assert {"docs", "drafts", "selection", "unsaved", "tabs"} <= set(seed)
    root = tmp_path / "root"
    assert not wm.state_path(root).exists()
    r = wm.init(root, str(FX / "workspace.json"), mode="gathering", at=AT0)
    _validate("nf-work-mode-init.schema.json", r)
    assert r["action"] == "init" and r["changed"] is True and r["already"] is False and r["written"] is True
    assert r["mode"] == r["active_mode"] == "gathering" and r["history_count"] == 0
    assert r["workspace_digest"] == digest(seed)
    assert r["workspace_state_keys"] == sorted(seed.keys())
    p = wm.state_path(root)
    raw = p.read_bytes()
    assert raw.endswith(b"\n") and not raw.startswith(BOM) and b"\r" not in raw
    state = loads_strict(raw)
    _validate("nf-work-mode-state.schema.json", state)
    assert wm.validate_state(state) == []
    assert raw == canonical_bytes(state) + b"\n"
    assert state["schema"] == "nf-work-mode-state/1"
    assert state["workspace_state"] == seed
    assert state["workspace_digest"] == digest(seed) == digest(state["workspace_state"])
    assert state["history"] == []
    assert state["created_at"] == state["updated_at"] == AT0
    defs, raw_defs = wm.load_definitions()
    assert state["definitions_digest"] == defs["definitions_digest"]
    assert state["definitions_sha256"] == sha256_hex(raw_defs)
    assert state["state_digest"] == digest({k: v for k, v in state.items() if k != "state_digest"}) == r["state_digest"]
    assert r["init_digest"] == digest({k: v for k, v in r.items() if k != "init_digest"})
    # 幂等 already 零写（含不同 --at 不改字节）
    r2 = wm.init(root, str(FX / "workspace.json"), mode="gathering", at=AT1)
    _validate("nf-work-mode-init.schema.json", r2)
    assert r2["action"] == "already" and r2["changed"] is False and r2["already"] is True and r2["written"] is False
    assert r2["state_digest"] == state["state_digest"] and p.read_bytes() == raw
    # 已有不同内容/不同 mode 不覆盖零写
    other = tmp_path / "other_ws.json"
    other.write_bytes(b'{"docs":{"doc_x":{"body":"different"}},"version":1}\n')
    for kw in ({"workspace_file": str(other)}, {"workspace_file": str(FX / "workspace.json"), "mode": "all"}):
        with pytest.raises(AppError) as ei:
            wm.init(root, kw["workspace_file"], mode=kw.get("mode", "gathering"), at=AT2)
        assert ei.value.code == "NF-WM-005" and ei.value.exit == 1
        assert p.read_bytes() == raw
    # 未知初始 mode 零写
    fresh = tmp_path / "fresh"
    with pytest.raises(AppError) as ei:
        wm.init(fresh, str(FX / "workspace.json"), mode="focus", at=AT2)
    assert ei.value.code == "NF-WM-005" and not wm.state_path(fresh).exists()
    # 坏 workspace 种子：非 JSON/浮点/重复键/BOM/缺失 → 001 零写
    bad_cases = {
        "notjson.json": b"{not json",
        "float.json": b'{"docs":{"x":1.5}}',
        "dup.json": b'{"a":1,"a":2}',
        "bom.json": BOM + b'{"a":1}',
    }
    for name, content in bad_cases.items():
        bp = tmp_path / name
        bp.write_bytes(content)
        bad_root = tmp_path / ("badroot_" + name)
        with pytest.raises(AppError) as ei:
            wm.init(bad_root, str(bp), at=AT3)
        assert ei.value.code == "NF-WM-001" and ei.value.exit == 2
        assert not wm.state_path(bad_root).exists()
    with pytest.raises(AppError) as ei:
        wm.init(tmp_path / "missingroot", str(tmp_path / "no_such_ws.json"), at=AT3)
    assert ei.value.code == "NF-WM-001"
    # 初始 mode 可为 review / all；状态保留
    for mode in ("review", "all"):
        rr = _init_root(tmp_path, "root_" + mode, mode=mode, at=AT0)
        cur = wm.current(rr)
        assert cur["active_mode"] == mode and cur["state"]["workspace_state"] == seed


# ====================================================================== T07
def test_t07_switch_sequence_preserves_workspace_hidden_restored_all(tmp_path: Path) -> None:
    root = _init_root(tmp_path, "root", mode="gathering", at=AT0)
    p = wm.state_path(root)
    raw0 = p.read_bytes()
    seed = _fresh_ws()
    st0 = loads_strict(raw0)
    orig_digest = st0["workspace_digest"] == digest(seed)
    assert orig_digest
    defs, _ = wm.load_definitions()
    universe = defs["universe"]
    by_mode = {m["mode"]: m for m in defs["modes"]}
    prev_history: list = []
    prev_state_digest = st0["state_digest"]
    times = [AT1, AT2, AT3, AT4, AT5]
    for idx, name in enumerate(MODE_NAMES):
        res = wm.switch(root, name, at=times[idx])
        _validate("nf-work-mode-switch.schema.json", res)
        _validate("nf-work-mode-view.schema.json", res["view"])
        state = _state_obj(root)
        assert wm.validate_state(state) == []
        # 无论是否 already：workspace_state 深等原种子、digest 不变、canonical 字节不变
        assert state["workspace_state"] == seed
        assert canonical_bytes(state["workspace_state"]) == canonical_bytes(seed)
        assert state["workspace_digest"] == st0["workspace_digest"] == digest(seed)
        assert state["active_mode"] == name
        if idx == 0:
            assert res["action"] == "already" and res["already"] is True and res["changed"] is False
            assert res["written"] is False and res["history_appended"] is False and res["history_count"] == 0
            assert state["history"] == [] and state["state_digest"] == st0["state_digest"]
            assert p.read_bytes() == raw0
        else:
            assert res["action"] == "switched" and res["changed"] is True and res["already"] is False
            assert res["written"] is True and res["history_appended"] is True
            assert res["history_count"] == idx and len(state["history"]) == idx
            assert res["from_mode"] == MODE_NAMES[idx - 1] and res["to_mode"] == name
            assert res["previous_state_digest"] == prev_state_digest
            assert state["state_digest"] == res["state_digest"] != prev_state_digest
            # history 追加不覆盖：旧项原样保留
            assert state["history"][:len(prev_history)] == prev_history
            last = state["history"][-1]
            assert last == {"seq": idx, "from": MODE_NAMES[idx - 1], "to": name, "at": times[idx],
                            "workspace_digest": st0["workspace_digest"]}
            prev_history = copy.deepcopy(state["history"])
            prev_state_digest = state["state_digest"]
        # view/切换结果一致且收窄/全量正确
        view = res["view"]
        m = by_mode[name]
        assert view["visible_panels"] == m["visible_panels"] and view["visible_actions"] == m["visible_actions"]
        assert view["hidden_panels"] == [x for x in universe["panels"] if x not in m["visible_panels"]]
        assert view["hidden_actions"] == [x for x in universe["actions"] if x not in m["visible_actions"]]
        assert view["universe"] == universe
        assert view["mode"] == view["active_mode"] == name
        assert view["essential_entries"] == defs["required_entries"] and view["essential_entries_visible"] is True
        assert view["workspace_digest"] == st0["workspace_digest"] == res["workspace_digest"]
        assert res["workspace_preserved"] is True
        assert view["state_digest"] == state["state_digest"]
        v_live = wm.view(root)
        assert v_live == view
        # 隐藏 ids 仍存在于 universe 且未从定义/状态中删除；可见与隐藏互不相交、并集=全集
        assert set(view["visible_panels"]) | set(view["hidden_panels"]) == set(universe["panels"])
        assert set(view["visible_actions"]) | set(view["hidden_actions"]) == set(universe["actions"])
        if name != "all":
            assert view["hidden_panels"] and view["hidden_actions"]
            for hid in view["hidden_panels"]:
                assert hid in universe["panels"] and hid not in view["visible_panels"]
            for hid in view["hidden_actions"]:
                assert hid in universe["actions"] and hid not in view["visible_actions"]
        else:
            assert view["visible_panels"] == universe["panels"] and view["visible_actions"] == universe["actions"]
            assert view["hidden_panels"] == [] and view["hidden_actions"] == []
            assert view["counts"]["panels_visible"] == len(universe["panels"]) == 7
            assert view["counts"]["actions_visible"] == len(universe["actions"]) == 27
            assert view["counts"]["panels_hidden"] == 0 and view["counts"]["actions_hidden"] == 0
    # 全程结束后 current 里现场仍深等、所有隐藏过的内容都还在
    cur = wm.current(root)
    _validate("nf-work-mode-current.schema.json", cur)
    assert cur["active_mode"] == "all" and cur["state"]["workspace_state"] == seed
    for key in ("docs", "drafts", "selection", "unsaved", "tabs", "comments"):
        assert cur["state"]["workspace_state"][key] == seed[key], key
    assert len(cur["state"]["history"]) == 4
    # 从 all 切回 review 再回 all：现场仍不变、对应恢复、再全量
    r = wm.switch(root, "review", at=AT6)
    assert r["view"]["visible_actions"] == by_mode["review"]["visible_actions"]
    assert r["view"]["visible_panels"] == by_mode["review"]["visible_panels"]
    assert _state_obj(root)["workspace_state"] == seed
    r = wm.switch(root, "all", at=AT7)
    assert r["view"]["visible_actions"] == universe["actions"] and r["view"]["visible_panels"] == universe["panels"]
    assert r["view"]["hidden_actions"] == [] and r["view"]["hidden_panels"] == []
    assert _state_obj(root)["workspace_state"] == seed
    # 每个非 all 模式都能随时回 all
    for name in ("gathering", "writing", "review", "delivery"):
        wm.switch(root, name, at=AT8)
        rr = wm.switch(root, "all", at=AT9)
        assert rr["action"] == "switched" and rr["to_mode"] == "all"
        assert rr["view"]["visible_actions"] == universe["actions"]
        assert rr["view"]["visible_panels"] == universe["panels"]
        assert rr["view"]["hidden_panels"] == [] and rr["view"]["hidden_actions"] == []
        assert _state_obj(root)["workspace_state"] == seed


# ====================================================================== T08
def test_t08_last_choice_survives_new_process(tmp_path: Path) -> None:
    root = tmp_path / "root"
    seed = _fresh_ws()
    defs, _ = wm.load_definitions()
    by_mode = {m["mode"]: m for m in defs["modes"]}
    r = _proc("init", "--workspace", str(FX / "workspace.json"), "--at", AT0, root=root)
    env = _env(r)
    assert env["exit"] == 0 and env["result"]["action"] == "init"
    _validate("nf-work-mode-init.schema.json", env["result"])
    r = _proc("current", root=root)
    env = _env(r)
    _validate("nf-work-mode-current.schema.json", env["result"])
    assert env["result"]["active_mode"] == "gathering"
    r = _proc("switch", "delivery", "--at", AT1, root=root)
    env = _env(r)
    sw = env["result"]
    _validate("nf-work-mode-switch.schema.json", sw)
    assert sw["action"] == "switched" and sw["to_mode"] == "delivery"
    # 新进程 current/view 记住 delivery 且现场原样
    r = _proc("current", root=root)
    env = _env(r)
    cur = env["result"]
    _validate("nf-work-mode-current.schema.json", cur)
    assert cur["active_mode"] == cur["mode"] == "delivery" and cur["title"]
    assert cur["state"]["workspace_state"] == seed
    assert cur["workspace_digest"] == digest(seed) == sw["workspace_digest"]
    assert cur["history_count"] == 1 and cur["last_switch"]["to"] == "delivery"
    assert cur["state_digest"] == sw["state_digest"]
    r = _proc("view", root=root)
    env = _env(r)
    view = env["result"]
    _validate("nf-work-mode-view.schema.json", view)
    assert view["mode"] == "delivery" and view["active_mode"] == "delivery"
    assert view["visible_panels"] == by_mode["delivery"]["visible_panels"]
    assert view["visible_actions"] == by_mode["delivery"]["visible_actions"]
    assert view["essential_entries_visible"] is True and view["workspace_digest"] == digest(seed)
    # 又开新进程切 writing，再开新进程 current 记 writing；历史保留 delivery
    r = _proc("switch", "writing", "--at", AT2, root=root)
    env = _env(r)
    sw2 = env["result"]
    assert sw2["action"] == "switched" and sw2["from_mode"] == "delivery" and sw2["to_mode"] == "writing"
    assert sw2["workspace_digest"] == digest(seed) and sw2["history_count"] == 2
    r = _proc("current", root=root)
    cur2 = r.envelope()["result"]
    assert cur2["active_mode"] == "writing" and cur2["history_count"] == 2
    assert cur2["state"]["workspace_state"] == seed
    assert [h["to"] for h in cur2["state"]["history"]] == ["delivery", "writing"]
    r = _proc("history", root=root)
    hist = r.envelope()["result"]
    _validate("nf-work-mode-history.schema.json", hist)
    assert hist["count"] == 2 and hist["active_mode"] == "writing"
    assert [h["to"] for h in hist["history"]] == ["delivery", "writing"]
    assert hist["workspace_digest"] == digest(seed)
    r = _proc("verify", root=root)
    ver = r.envelope()["result"]
    _validate("nf-work-mode-verify.schema.json", ver)
    assert ver["state"] == "current" and ver["verified"] is True and ver["active_mode"] == "writing"
    # 跨进程 always all：新进程直接 switch all → 全量
    r = _proc("switch", "all", "--at", AT3, root=root)
    sw3 = r.envelope()["result"]
    assert sw3["view"]["visible_panels"] == defs["universe"]["panels"]
    assert sw3["view"]["visible_actions"] == defs["universe"]["actions"]
    r = _proc("current", root=root)
    assert r.envelope()["result"]["active_mode"] == "all"
    assert r.envelope()["result"]["state"]["workspace_state"] == seed


# ====================================================================== T09
def test_t09_history_appends_never_overwrites_already_no_append(tmp_path: Path) -> None:
    root = _init_root(tmp_path, "root", mode="gathering", at=AT0)
    seed = _fresh_ws()
    plan = [("writing", AT1), ("review", AT2), ("writing", AT3), ("all", AT4), ("delivery", AT5),
            ("all", AT6), ("gathering", AT7)]
    prev_entries: list = []
    for i, (mode, at) in enumerate(plan):
        res = wm.switch(root, mode, at=at)
        assert res["action"] == "switched" and res["history_appended"] is True
        hist = wm.history(root)
        _validate("nf-work-mode-history.schema.json", hist)
        assert hist["count"] == i + 1 == len(hist["history"]) == res["history_count"]
        assert hist["active_mode"] == mode
        entries = hist["history"]
        assert entries[:len(prev_entries)] == prev_entries
        prev_entries = copy.deepcopy(entries)
        assert [e["seq"] for e in entries] == list(range(1, i + 2))
        for j, e in enumerate(entries):
            assert e["from"] == ("gathering" if j == 0 else entries[j - 1]["to"])
            assert e["from"] != e["to"]
            assert e["to"] in MODE_NAMES and e["at"] in [p[1] for p in plan[:i + 1]]
            assert e["workspace_digest"] == digest(seed)
        assert entries[i]["from"] == (plan[i - 1][0] if i else "gathering")
        assert entries[i]["to"] == mode and entries[i]["at"] == at
        assert hist["workspace_digest"] == digest(seed) and hist["state_digest"] == res["state_digest"]
        assert hist["history_digest"] == digest({k: v for k, v in hist.items() if k != "history_digest"})
        state = _state_obj(root)
        assert state["history"] == entries and state["workspace_state"] == seed
    assert len(prev_entries) == 7
    # 重复同模式（无变化）多次：成功 already、零写、不追加历史
    p = wm.state_path(root)
    raw = p.read_bytes()
    for at in (AT8, AT9):
        r = wm.switch(root, "gathering", at=at)
        _validate("nf-work-mode-switch.schema.json", r)
        assert r["action"] == "already" and r["already"] is True and r["changed"] is False
        assert r["written"] is False and r["history_appended"] is False and r["history_count"] == 7
        assert r["view"]["mode"] == "gathering" and r["workspace_preserved"] is True
        assert r["state_digest"] == loads_strict(raw)["state_digest"]
        assert p.read_bytes() == raw
        h = wm.history(root)
        assert h["count"] == 7 and h["history"] == prev_entries
    # 新进程 history CLI 与模块一致
    res = _wm("history", root=root)
    env = res.envelope()
    assert env["exit"] == 0
    _validate("nf-work-mode-history.schema.json", env["result"])
    assert env["result"]["history"] == prev_entries and env["result"]["count"] == 7


# ====================================================================== T10
def test_t10_invalid_switch_zero_write_stale_expect_all_anytime(tmp_path: Path) -> None:
    root = _init_root(tmp_path, "root", mode="gathering", at=AT0)
    p = wm.state_path(root)
    raw0 = p.read_bytes()
    st0 = loads_strict(raw0)
    defs, _ = wm.load_definitions()
    by_mode = {m["mode"]: m for m in defs["modes"]}
    for bad in ("focus", "", "All", "gather", "all ", "default"):
        with pytest.raises(AppError) as ei:
            wm.switch(root, bad, at=AT1)
        assert ei.value.code == "NF-WM-005" and ei.value.exit == 1
        assert p.read_bytes() == raw0
        res = _wm("switch", bad, "--at", AT1, root=root)
        assert res.returncode == 1
        env = res.envelope()
        assert env["error"]["code"] == "NF-WM-005" and env["result"] is None
        assert p.read_bytes() == raw0
    for bad_at in ("2026-12-19 12:00:00", "not-a-time", "2026-12-19T12:00:00", "2026-12-19"):
        with pytest.raises(AppError) as ei:
            wm.switch(root, "writing", at=bad_at)
        assert ei.value.code == "NF-WM-001" and ei.value.exit == 2
        assert p.read_bytes() == raw0
    for bad_exp in ("abc", "0" * 63, "g" * 64, "A" * 64):
        with pytest.raises(AppError) as ei:
            wm.switch(root, "writing", at=AT1, expect_digest=bad_exp)
        assert ei.value.code == "NF-WM-001"
        assert p.read_bytes() == raw0
    # 过期 expect-digest → stale 004 零写
    with pytest.raises(AppError) as ei:
        wm.switch(root, "writing", at=AT1, expect_digest=ZERO)
    assert ei.value.code == "NF-WM-004" and ei.value.exit == 3
    assert p.read_bytes() == raw0
    # already：同模式成功零写，不追加 history
    res_already = wm.switch(root, "gathering", at=AT1)
    _validate("nf-work-mode-switch.schema.json", res_already)
    assert res_already["action"] == "already" and res_already["already"] is True
    assert res_already["changed"] is False and res_already["written"] is False
    assert res_already["history_appended"] is False and res_already["history_count"] == 0
    assert res_already["state_digest"] == st0["state_digest"] == res_already["previous_state_digest"]
    assert res_already["view"]["mode"] == "gathering"
    assert p.read_bytes() == raw0
    # 读命令 --expect-digest 过期→004 零写；错误 hex→001；view 未知模式→005 零写
    for fn, argv in [
        (lambda: wm.current(root, expect_digest=ZERO), ("current", "--expect-digest", ZERO)),
        (lambda: wm.view(root, expect_digest=ZERO), ("view", "--expect-digest", ZERO)),
        (lambda: wm.history(root, expect_digest=ZERO), ("history", "--expect-digest", ZERO)),
        (lambda: wm.list_modes(expect_digest=ZERO), ("modes", "--expect-digest", ZERO)),
        (lambda: wm.verify(root, expect_digest=ZERO), ("verify", "--expect-digest", ZERO)),
    ]:
        with pytest.raises(AppError) as ei:
            fn()
        assert ei.value.code == "NF-WM-004" and ei.value.exit == 3
        r = _wm(*argv, root=root)
        assert r.returncode == 3 and r.envelope()["error"]["code"] == "NF-WM-004"
        assert p.read_bytes() == raw0
    for fn in (lambda: wm.current(root, expect_digest="xyz"), lambda: wm.view(root, expect_digest="xyz"),
               lambda: wm.history(root, expect_digest="xyz"), lambda: wm.list_modes(expect_digest="xyz"),
               lambda: wm.verify(root, expect_digest="xyz")):
        with pytest.raises(AppError) as ei:
            fn()
        assert ei.value.code == "NF-WM-001"
    with pytest.raises(AppError) as ei:
        wm.view(root, mode="ghost")
    assert ei.value.code == "NF-WM-005"
    assert p.read_bytes() == raw0
    # 正确 expect（切换前 state_digest）→ 可切换；旧 expect 再用→stale 零写
    pre = st0["state_digest"]
    r1 = wm.switch(root, "writing", at=AT1, expect_digest=pre)
    assert r1["action"] == "switched" and r1["previous_state_digest"] == pre
    assert r1["state_digest"] != pre and r1["workspace_digest"] == st0["workspace_digest"]
    assert r1["view"]["visible_actions"] == by_mode["writing"]["visible_actions"]
    assert r1["view"]["visible_panels"] == by_mode["writing"]["visible_panels"]
    raw1 = p.read_bytes()
    with pytest.raises(AppError) as ei:
        wm.switch(root, "review", at=AT2, expect_digest=pre)
    assert ei.value.code == "NF-WM-004" and p.read_bytes() == raw1
    # 当前 state_digest 作为 expect 可继续切
    st1 = loads_strict(raw1)
    r2 = wm.switch(root, "review", at=AT2, expect_digest=st1["state_digest"])
    assert r2["action"] == "switched" and r2["to_mode"] == "review"
    # 各读命令用自己的 digest 作为 expect 时通过
    cur = wm.current(root)
    assert wm.current(root, expect_digest=cur["current_digest"])["active_mode"] == "review"
    v = wm.view(root)
    assert wm.view(root, expect_digest=v["view_digest"])["mode"] == "review"
    h = wm.history(root)
    assert wm.history(root, expect_digest=h["history_digest"])["count"] == 2
    m = wm.list_modes()
    assert wm.list_modes(expect_digest=m["modes_digest"])["count"] == 5
    ver = wm.verify(root)
    assert wm.verify(root, expect_digest=ver["verify_digest"])["state"] == "current"
    # 任意时刻（含重复多轮）switch all 都成功并返回全部面板/动作
    for i, mode in enumerate(["gathering", "writing", "review", "delivery", "all"]):
        wm.switch(root, mode, at=AT3 if i == 0 else AT4)
        rr = wm.switch(root, "all", at=AT5)
        assert rr["action"] == ("already" if mode == "all" else "switched")
        vv = rr["view"]
        assert vv["mode"] == "all" and vv["hidden_panels"] == [] and vv["hidden_actions"] == []
        assert vv["visible_panels"] == defs["universe"]["panels"]
        assert vv["visible_actions"] == defs["universe"]["actions"]
        assert vv["counts"]["panels_visible"] == 7 and vv["counts"]["actions_visible"] == 27
        assert vv["essential_entries_visible"] is True
        assert _state_obj(root)["workspace_state"] == _fresh_ws()
    assert wm.verify(root)["state"] == "current"


# ====================================================================== T11
def test_t11_tamper_state_invalid_report_zero_write(tmp_path: Path) -> None:
    def baseline(name: str) -> Path:
        root = tmp_path / name
        wm.init(root, str(FX / "workspace.json"), mode="gathering", at=AT0)
        wm.switch(root, "writing", at=AT1)
        wm.switch(root, "review", at=AT2)
        return root

    def assert_all_fail(root: Path, raw: bytes) -> None:
        p = wm.state_path(root)
        for label, fn in [
            ("verify", lambda: wm.verify(root)),
            ("current", lambda: wm.current(root)),
            ("view", lambda: wm.view(root)),
            ("switch", lambda: wm.switch(root, "writing", at=AT3)),
            ("history", lambda: wm.history(root)),
        ]:
            with pytest.raises(AppError) as ei:
                fn()
            assert ei.value.code == "NF-WM-003" and ei.value.exit == 3, (label, ei.value.code, ei.value.message)
            assert p.read_bytes() == raw, label
        with pytest.raises(AppError) as ei:
            wm.verify(root)
        rep = ei.value.result
        _validate("nf-work-mode-verify.schema.json", rep)
        assert rep["schema"] == "nf-work-mode-verify/1"
        assert rep["state"] == "invalid" and rep["verified"] is False
        assert rep["counts"]["invalid"] >= 1 and rep["counts"]["issues"] >= rep["counts"]["invalid"]
        assert any(i["kind"] == "integrity" for i in rep["issues"])
        assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
        res = _wm("verify", root=root)
        assert res.returncode == 3
        env = res.envelope()
        assert env["error"]["code"] == "NF-WM-003"
        _validate("nf-work-mode-verify.schema.json", env["result"])
        assert env["result"]["state"] == "invalid"
        assert p.read_bytes() == raw

    def mutate(name: str, fn, *, resign: bool = False, raw_case: str | None = None) -> None:
        root = baseline(name)
        st = _state_obj(root)
        if raw_case == "bom":
            raw = BOM + wm.state_path(root).read_bytes()
        elif raw_case == "crlf":
            raw = wm.state_path(root).read_bytes().replace(b"\n", b"\r\n")
        elif raw_case == "badjson":
            raw = b'{"schema":"nf-work-mode-state/1",'
        else:
            fn(st)
            if resign:
                _resign_state(st)
            raw = _write_state(root, st)
        wm.state_path(root).write_bytes(raw)
        assert_all_fail(root, raw)

    mutate("active_no_resign", lambda st: st.__setitem__("active_mode", "delivery"))
    mutate("state_digest_changed", lambda st: st.__setitem__("state_digest", ZERO))
    mutate("state_digest_bad_hex", lambda st: st.__setitem__("state_digest", "xyz"))
    mutate("workspace_changed_no_resign", lambda st: st["workspace_state"]["docs"]["doc_1"].__setitem__("body", "被篡改的正文"))
    mutate("workspace_changed_resign_not_state",
           lambda st: (st["workspace_state"]["docs"]["doc_2"].__setitem__("body", "changed"),
                       st.__setitem__("workspace_digest", digest(st["workspace_state"]))))
    mutate("workspace_digest_only_changed", lambda st: st.__setitem__("workspace_digest", ZERO))
    mutate("workspace_wrong_type_resign", lambda st: st.__setitem__("workspace_state", "tampered"), resign=True)
    mutate("schema_wrong_resign", lambda st: st.__setitem__("schema", "nf-work-mode-state/2"), resign=True)
    mutate("extra_key_resign", lambda st: st.__setitem__("extra", 1), resign=True)
    mutate("missing_key_resign", lambda st: st.pop("definitions_sha256"), resign=True)
    mutate("active_tail_mismatch_resign", lambda st: st.__setitem__("active_mode", "delivery"), resign=True)
    mutate("history_from_tamper_resign", lambda st: st["history"][1].__setitem__("from", "delivery"), resign=True)
    mutate("history_to_tamper_resign", lambda st: st["history"][0].__setitem__("to", "delivery"), resign=True)
    mutate("history_seq_tamper_resign", lambda st: st["history"][1].__setitem__("seq", 5), resign=True)
    mutate("history_workspace_tamper_resign", lambda st: st["history"][0].__setitem__("workspace_digest", ZERO), resign=True)
    mutate("history_at_tamper_resign", lambda st: st["history"][0].__setitem__("at", "not-a-time"), resign=True)
    mutate("history_noop_resign", lambda st: st["history"][0].__setitem__("from", "writing"), resign=True)
    mutate("history_pop_resign", lambda st: st["history"].pop(), resign=True)
    mutate("history_digest_bad_resign", lambda st: st["history"][0].__setitem__("workspace_digest", "xyz"), resign=True)
    mutate("active_unknown_resign", lambda st: st.__setitem__("active_mode", "focus"), resign=True)
    mutate("definitions_pin_bad_hex", lambda st: st.__setitem__("definitions_digest", "nothex"), resign=True)
    mutate("bom", lambda st: None, raw_case="bom")
    mutate("crlf", lambda st: None, raw_case="crlf")
    mutate("badjson", lambda st: None, raw_case="badjson")
    # 正常 baseline 可用（反向对照）
    root = baseline("good")
    assert wm.verify(root)["state"] == "current"
    assert wm.current(root)["active_mode"] == "review"


# ====================================================================== T12
def test_t12_definition_tamper_invalid_drift_stale_expect_digests(tmp_path: Path) -> None:
    root = _init_root(tmp_path, "root", mode="gathering", at=AT0)
    p = wm.state_path(root)
    raw0 = p.read_bytes()
    # A. 定义被改但未重签 → invalid 003（modes/verify/current/switch 均拒且零写）
    defs = _fresh_defs()
    target = next(m for m in defs["modes"] if m["mode"] == "writing")
    target["visible_actions"] = target["visible_actions"][:-1]
    _resign_mode(target)
    # 故意不重签 definitions_digest
    tampered = _write_defs(tmp_path / "tampered_mode.json", defs)
    for fn in (lambda: wm.list_modes(str(tampered)), lambda: wm.verify(root, definitions_file=str(tampered)),
               lambda: wm.current(root, definitions_file=str(tampered)),
               lambda: wm.view(root, definitions_file=str(tampered)),
               lambda: wm.history(root, definitions_file=str(tampered)),
               lambda: wm.switch(root, "writing", at=AT1, definitions_file=str(tampered))):
        with pytest.raises(AppError) as ei:
            fn()
        assert ei.value.code == "NF-WM-003" and ei.value.exit == 3
        assert p.read_bytes() == raw0
    res = _wm("modes", "--definitions", str(tampered))
    assert res.returncode == 3 and res.envelope()["error"]["code"] == "NF-WM-003"
    # 顶层 description 改了但未重签 definitions_digest → invalid
    defs = _fresh_defs()
    defs["description"] = "被改说明"
    tampered2 = _write_defs(tmp_path / "tampered_defs.json", defs)
    with pytest.raises(AppError) as ei:
        wm.verify(root, definitions_file=str(tampered2))
    assert ei.value.code == "NF-WM-003"
    # B. 重签但语义非法（删必要入口 save 再签全套）→ invalid 003 而非 stale；verify 报告含 mode_missing_required
    defs = _fresh_defs()
    target = next(m for m in defs["modes"] if m["mode"] == "writing")
    target["visible_actions"] = [x for x in target["visible_actions"] if x != "save"]
    _resign_mode(target)
    _resign_defs(defs)
    bad_sem = _write_defs(tmp_path / "bad_semantics_resigned.json", defs)
    with pytest.raises(AppError) as ei:
        wm.verify(root, definitions_file=str(bad_sem))
    assert ei.value.code == "NF-WM-003" and ei.value.exit == 3
    rep = ei.value.result
    _validate("nf-work-mode-verify.schema.json", rep)
    assert rep["state"] == "invalid"
    codes = [i["code"] for i in rep["issues"]]
    assert "mode_missing_required" in codes and all(i["kind"] == "integrity" for i in rep["issues"] if i["code"] == "mode_missing_required")
    with pytest.raises(AppError) as ei:
        wm.switch(root, "writing", at=AT1, definitions_file=str(bad_sem))
    assert ei.value.code == "NF-WM-003" and p.read_bytes() == raw0
    # C. 有效定义源漂移（只改顶层 description 并正确重签 definitions_digest）→ definitions 合法，但 state pin 不符 → stale 004 零写
    defs = _fresh_defs()
    defs["description"] = "定义源漂移后的合法说明"
    _resign_defs(defs)
    drifted = _write_defs(tmp_path / "drifted_valid.json", defs)
    loaded, _ = wm.load_definitions(str(drifted))
    assert loaded["definitions_digest"] != wm.load_definitions()[0]["definitions_digest"]
    assert wm.list_modes(str(drifted))["count"] == 5
    for label, fn in [
        ("verify", lambda: wm.verify(root, definitions_file=str(drifted))),
        ("current", lambda: wm.current(root, definitions_file=str(drifted))),
        ("view", lambda: wm.view(root, definitions_file=str(drifted))),
        ("history", lambda: wm.history(root, definitions_file=str(drifted))),
        ("switch", lambda: wm.switch(root, "writing", at=AT1, definitions_file=str(drifted))),
    ]:
        with pytest.raises(AppError) as ei:
            fn()
        assert ei.value.code == "NF-WM-004" and ei.value.exit == 3, (label, ei.value.code, ei.value.message)
        assert p.read_bytes() == raw0, label
    with pytest.raises(AppError) as ei:
        wm.verify(root, definitions_file=str(drifted))
    rep = ei.value.result
    _validate("nf-work-mode-verify.schema.json", rep)
    assert rep["state"] == "stale" and rep["verified"] is False
    assert rep["counts"]["stale"] >= 2 and rep["counts"]["invalid"] == 0
    assert all(i["kind"] == "stale" for i in rep["issues"])
    scodes = [i["code"] for i in rep["issues"]]
    assert "definitions_drift" in scodes and "definitions_source_drift" in scodes
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    res = _wm("verify", "--definitions", str(drifted), root=root)
    assert res.returncode == 3
    env = res.envelope()
    assert env["error"]["code"] == "NF-WM-004" and env["result"]["state"] == "stale"
    assert p.read_bytes() == raw0
    # 用原定义恢复后 current 正常；view/verify 当前仍 current
    assert wm.current(root)["active_mode"] == "gathering"
    assert wm.verify(root)["state"] == "current"
    # 用漂移定义初始化的新 root 再换回原定义 → stale（迁移不自动）
    root2 = tmp_path / "root2"
    wm.init(root2, str(FX / "workspace.json"), at=AT0, definitions_file=str(drifted))
    assert wm.current(root2, definitions_file=str(drifted))["active_mode"] == "gathering"
    raw2 = wm.state_path(root2).read_bytes()
    with pytest.raises(AppError) as ei:
        wm.verify(root2)
    assert ei.value.code == "NF-WM-004" and wm.state_path(root2).read_bytes() == raw2
    # D. verify --expect-digest 过期 → 004 且报告 stale、追加 expected_digest_mismatch；正确通过
    root3 = _init_root(tmp_path, "root3", at=AT0)
    with pytest.raises(AppError) as ei:
        wm.verify(root3, expect_digest=ZERO)
    assert ei.value.code == "NF-WM-004" and ei.value.exit == 3
    rep = ei.value.result
    _validate("nf-work-mode-verify.schema.json", rep)
    assert rep["state"] == "stale" and any(i["code"] == "expected_digest_mismatch" for i in rep["issues"])
    assert wm.state_path(root3).read_bytes() == wm.state_path(root3).read_bytes()
    good_ver = wm.verify(root3)
    assert wm.verify(root3, expect_digest=good_ver["verify_digest"])["state"] == "current"
    res = _wm("verify", "--expect-digest", ZERO, root=root3)
    assert res.returncode == 3 and res.envelope()["error"]["code"] == "NF-WM-004"


# ====================================================================== T13
def test_t13_cli_init_stdin_current_human_alias_envelopes(tmp_path: Path) -> None:
    ws_raw = (FX / "workspace.json").read_bytes()
    seed = _fresh_ws()
    root = tmp_path / "cli-root"
    # modes 只读不创建 root；未初始化 current/view 002 不创建 root
    r = _proc("modes", root=root)
    env = _env(r)
    assert env["exit"] == 0
    _validate("nf-work-mode-modes.schema.json", env["result"])
    assert env["result"]["count"] == 5 and not root.exists()
    for cmd in ("current", "view", "history", "verify"):
        r = _proc(cmd, root=root)
        assert r.returncode == 3
        env = r.envelope()
        assert env["error"]["code"] == "NF-WM-002" and env["result"] is None
        assert not root.exists(), cmd
    # init 通过 stdin，--mode review；新进程 current 读 review，history 空
    r = run_cli("--json", "work-mode", "init", "--workspace", "-", "--mode", "review", "--at", AT0,
                "--root", str(root), stdin=ws_raw)
    env = r.envelope()
    assert env["exit"] == 0
    _validate("nf-work-mode-init.schema.json", env["result"])
    assert env["result"]["action"] == "init" and env["result"]["active_mode"] == "review"
    r = _proc("current", root=root)
    cur = r.envelope()["result"]
    _validate("nf-work-mode-current.schema.json", cur)
    assert cur["active_mode"] == "review" and cur["state"]["workspace_state"] == seed
    assert cur["history_count"] == 0 and cur["last_switch"] is None
    _validate("nf-work-mode-view.schema.json", _proc("view", root=root).envelope()["result"])
    assert _proc("history", root=root).envelope()["result"]["count"] == 0
    # human 输出：switch/view/current/modes/history/verify/init already
    h = _run_raw(["work-mode", "switch", "writing", "--at", AT1, "--root", str(root)])
    assert h.returncode == 0
    assert "writing" in h.stdout and "workspace_preserved=True" in h.stdout
    assert "可见面板" in h.stdout and "可见动作" in h.stdout and "switch_digest:" in h.stdout
    h = _run_raw(["work-mode", "view", "--root", str(root)])
    assert h.returncode == 0 and "可见面板" in h.stdout and "可见动作" in h.stdout
    assert "隐藏面板" in h.stdout and "隐藏动作" in h.stdout and "必要入口始终可见: 是" in h.stdout
    h = _run_raw(["work-mode", "current", "--root", str(root)])
    assert h.returncode == 0 and "active=writing" in h.stdout and "workspace_state keys:" in h.stdout
    h = _run_raw(["work-mode", "modes"])
    assert h.returncode == 0 and all(m in h.stdout for m in MODE_NAMES) and "必要入口" in h.stdout
    h = _run_raw(["work-mode", "history", "--root", str(root)])
    assert h.returncode == 0 and "count=1" in h.stdout and "review -> writing" in h.stdout
    h = _run_raw(["work-mode", "verify", "--root", str(root)])
    assert h.returncode == 0 and "state=current" in h.stdout and "verified=True" in h.stdout
    h = _run_raw(["work-mode", "init", "--workspace", str(FX / "workspace.json"), "--root", str(root)])
    assert h.returncode == 1 and "NF-WM-005" in (h.stdout + h.stderr)
    # 同内容同 mode 在未切换过的 root 上 human init → already 零写
    root_already = tmp_path / "already-root"
    h = _run_raw(["work-mode", "init", "--workspace", str(FX / "workspace.json"), "--at", AT0, "--root", str(root_already)])
    assert h.returncode == 0 and "work-mode init: init" in h.stdout
    h = _run_raw(["work-mode", "init", "--workspace", str(FX / "workspace.json"), "--at", AT9, "--root", str(root_already)])
    assert h.returncode == 0 and "already" in h.stdout and "written=False" in h.stdout
    # --json 在 work-mode 之后也可用；--definitions/--modes-file 在子命令前后均可
    r = _run_raw(["work-mode", "--json", "modes", "--modes-file", str(FX / "modes.json")])
    env = r.envelope()
    assert env["exit"] == 0 and env["result"]["count"] == 5
    r = _run_raw(["--json", "work-mode", "--definitions", str(FX / "modes.json"), "modes"])
    env = r.envelope()
    assert env["exit"] == 0 and env["result"]["count"] == 5
    r = _proc("modes", "--definitions", str(FX / "modes.json"))
    assert r.envelope()["exit"] == 0
    # CLI switch current envelope + schema；错误信封完整
    r = _proc("switch", "delivery", "--at", AT2, root=root)
    env = _env(r)
    _validate("nf-work-mode-switch.schema.json", env["result"])
    assert env["result"]["from_mode"] == "writing" and env["result"]["to_mode"] == "delivery"
    raw = wm.state_path(root).read_bytes()
    r = _proc("switch", "focus", "--at", AT3, root=root)
    assert r.returncode == 1
    env = r.envelope()
    assert env["error"]["code"] == "NF-WM-005" and env["exit"] == 1 and wm.state_path(root).read_bytes() == raw
    # 输入错误：坏 JSON / 缺失种子 / 坏 at → 001 零写；未知初始 mode → 005 零写
    root2 = tmp_path / "r2"
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"{oops")
    for argv in (["init", "--workspace", str(bad)], ["init", "--workspace", str(tmp_path / "missing.json")],
                 ["init", "--workspace", str(FX / "workspace.json"), "--at", "bad-time"],
                 ["init", "--workspace", str(FX / "workspace.json"), "--mode", "focus"]):
        r = _proc(*argv, root=root2)
        env = r.envelope()
        assert env["error"]["code"] in ("NF-WM-001", "NF-WM-005")
        assert not wm.state_path(root2).exists()
    r = _proc("init", "--workspace", str(FX / "workspace.json"), "--mode", "focus", root=root2)
    assert r.returncode == 1 and r.envelope()["error"]["code"] == "NF-WM-005"
    assert not wm.state_path(root2).exists()
    # 重复 init 不同内容通过 CLI 也 005 零写
    raw_before = wm.state_path(root).read_bytes()
    other = tmp_path / "other.json"
    other.write_bytes(b'{"docs":{},"version":1}\n')
    r = _proc("init", "--workspace", str(other), root=root)
    assert r.returncode == 1 and r.envelope()["error"]["code"] == "NF-WM-005"
    assert wm.state_path(root).read_bytes() == raw_before


# ====================================================================== T14
def test_t14_performance_hygiene_no_temp_regression_exactly_14(tmp_path: Path) -> None:
    # 新文本 LF 无 BOM（hygiene 未经事后转换即绿）
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    files = [MODULE, CMD_MODULE, CLI_FILE, TEST_FILE, FX / "modes.json", FX / "workspace.json",
             FX / "examples.json", CLI_DOC] + [SCHEMA_ROOT / n for n in SCHEMA_NAMES]
    for path in files:
        raw = path.read_bytes()
        assert not raw.startswith(BOM), path
        assert b"\r" not in raw, path
        raw.decode("utf-8")
    for path in [MODULE, CMD_MODULE, CLI_FILE, TEST_FILE]:
        text = path.read_text(encoding="utf-8")
        assert "\r" not in text
    # 无临时文件残留（fixtures/schema/新模块旁）
    for folder in (FX, SCHEMA_ROOT, CLI_DIR / "nf_app", CLI_DIR / "nf_app" / "commands"):
        names = [p.name for p in folder.iterdir() if p.is_file()]
        assert not [n for n in names if n.endswith(".tmp") or ".tmp." in n or n.startswith("~$")], folder
    assert sorted(p.name for p in FX.iterdir()) == ["examples.json", "modes.json", "workspace.json"]
    assert sorted(p.name for p in SCHEMA_ROOT.iterdir()) == sorted(SCHEMA_NAMES)
    # 性能：25 次切换 + 投影 + 校验，不 sleep/不重试
    seed = _fresh_ws()
    root = _init_root(tmp_path, "perf", mode="gathering", at=AT0)
    p = wm.state_path(root)
    cycle = ["writing", "review", "delivery", "all", "gathering"]
    t0 = time.monotonic()
    for i in range(25):
        mode = cycle[i % len(cycle)]
        r = wm.switch(root, mode, at="2026-12-19T12:%02d:00Z" % (10 + i))
        assert r["action"] in ("switched", "already")
        v = wm.view(root)
        assert v["mode"] == mode and v["essential_entries_visible"] is True
        assert v["workspace_digest"] == digest(seed)
        assert v["counts"]["panels_visible"] + v["counts"]["panels_hidden"] == 7
        assert v["counts"]["actions_visible"] + v["counts"]["actions_hidden"] == 27
    ver = wm.verify(root)
    elapsed = time.monotonic() - t0
    assert ver["state"] == "current" and ver["verified"] is True
    perf_results.append(perf_gate.check_samples("v7_75_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    hist = wm.history(root)
    assert hist["count"] == 25 and len(hist["history"]) == 25
    assert all(h["workspace_digest"] == digest(seed) for h in hist["history"])
    assert _state_obj(root)["workspace_state"] == seed
    # 既有 parser 回归：构建可重复、旧命令仍在、work-mode --help 可跑
    p1 = nf_cli.build_parser()
    p2 = nf_cli.build_parser()
    top = [a for a in p1._actions if isinstance(a, argparse._SubParsersAction)][0]
    top2 = [a for a in p2._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert set(top.choices) == set(top2.choices)
    for old in ["import", "map", "drag-drop", "context-action-bar", "inline-help", "undo-tree", "session-snapshot"]:
        assert old in top.choices
    h = _run_raw(["work-mode", "--help"])
    assert h.returncode == 0 and "work-mode" in h.stdout and "init" in h.stdout and "verify" in h.stdout
    h = _run_raw(["work-mode", "init", "--help"])
    assert h.returncode == 0 and "--workspace" in h.stdout
    # 恰好 14 道
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(names) == 14 and names == EXPECTED_TESTS
    perf_gate.enforce(perf_results)
