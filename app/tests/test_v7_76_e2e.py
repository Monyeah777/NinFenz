"""V7-76 无障碍导航路由（nf-accessibility-route/1）e2e（14 道）。

T01 12 份 closed schema / NF-AR-001..005 / 10 子命令 / 纯 Python / docs §138 / plan §10 / 恰好 14 道；
T02 fixtures LF 最终磁盘字节摘要 + examples 固定键盘序列重放；
T03 landmarks 唯一合法 role+name + main/navigation + skip_links 目标存在且至少一条跳 main；
T04 nodes role/aria-name/description、required 不可 aria-hidden、focus_order 恰覆盖交互节点一次、逐步 read-screen announce；
T05 shortcuts 清单与节点 shortcut 一致覆盖（6 节点 6 快捷键）；
T06 仅键盘（Enter×3,Alt+P,Enter）完成一单：逐步推进 current/step、每步 announce 角色名/说明/状态、completed_order=true；
T07 partial 执行保留 current/step、新进程 status 读回、history 追加可追、resume 完成、完成后再按不进展；
T08 invalid key（F5/Click/Mouse/Space 等）/ 未 start / 错误激活 / 未知快捷键零进展零写；run 含坏键整段拒绝；无鼠标选项；
T09 WCAG 对比度公式 ratio 正确计算；default 全对达 AA、high-contrast 全对达 AAA；token/cues 可篡改判 invalid；不只靠颜色；
T10 high-contrast view 节点/actions/shortcuts/landmarks/skip_links 全保留、无截断、palette AAA；
T11 zoom 200/400 重排换行不丢，字体放大/列数缩小/lines 增加、clipped=false；high-contrast+zoom 同时成立；坏 theme/zoom 001；
T12 tamper route/state（未重签/重签语义不自洽/坏编码）→NF-AR-003 invalid 报告、零写不修复；
T13 order/route 漂移与 --expect-digest 过期→NF-AR-004 stale 零写；恢复原源正常；坏 expect→001；
T14 CLI 未初始化 002 不建 root / show|landmarks|shortcuts 只读 / human / 参数位置 / help / 性能 / hygiene / 回归 / 恰好 14。
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import io
import json
import sys
import time
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import a11y_route as ar  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "a11y_route"
SCHEMA_ROOT = SCHEMA_DIR / "a11y_route"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-76_ACCESSIBLE_NAVIGATION_ROUTE_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "a11y_route.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "a11y_route_cmd.py"
CLI_FILE = CLI_DIR / "nf_app" / "cli.py"
TEST_FILE = Path(__file__).resolve()
BOM = bytes([0xEF, 0xBB, 0xBF])
NL = bytes([10])
AT0 = "2026-12-20T00:10:00Z"
AT1 = "2026-12-20T00:10:01Z"
AT2 = "2026-12-20T00:10:02Z"
AT3 = "2026-12-20T00:10:03Z"
AT4 = "2026-12-20T00:10:04Z"
AT5 = "2026-12-20T00:10:05Z"
AT6 = "2026-12-20T00:10:06Z"
AT7 = "2026-12-20T00:10:07Z"
AT9 = "2026-12-20T00:10:09Z"
ZERO = "0" * 64
SCHEMA_NAMES = [
    "nf-accessibility-route.schema.json", "nf-accessibility-route-state.schema.json",
    "nf-accessibility-route-view.schema.json", "nf-accessibility-route-status.schema.json",
    "nf-accessibility-route-verify.schema.json", "nf-accessibility-route-init.schema.json",
    "nf-accessibility-route-start.schema.json", "nf-accessibility-route-press.schema.json",
    "nf-accessibility-route-run.schema.json", "nf-accessibility-route-show.schema.json",
    "nf-accessibility-route-landmarks.schema.json", "nf-accessibility-route-shortcuts.schema.json",
]
EXPECTED_TESTS = [
    "test_t01_schema_errorcodes_cli_docs_pure_python",
    "test_t02_fixtures_lf_bytes_examples_replay",
    "test_t03_landmarks_skip_unique_roles_names_targets_main",
    "test_t04_nodes_roles_names_descriptions_aria_hidden_focus_order",
    "test_t05_shortcuts_manifest_consistent_coverage",
    "test_t06_keyboard_sequence_completes_order_with_announcements",
    "test_t07_partial_state_current_steps_announce_history",
    "test_t08_invalid_keys_mouse_no_progress_zero_write",
    "test_t09_contrast_ratio_formula_default_aa_high_contrast_aaa",
    "test_t10_high_contrast_view_no_loss",
    "test_t11_zoom_200_400_view_no_loss_reflow",
    "test_t12_tamper_route_state_invalid_report_zero_write",
    "test_t13_stale_order_route_drift_expect_digests",
    "test_t14_cli_human_performance_hygiene_regression_exactly_14",
]
VALIDATORS: dict[str, Draft202012Validator] = {}
PARSER = None
STD_MODULES = {"__future__", "argparse", "copy", "os", "re", "sys", "datetime", "decimal", "pathlib", "typing"}
AT_BY_INDEX = [AT0, AT1, AT2, AT3, AT4, AT5, AT6, AT7]


def _v(name: str) -> Draft202012Validator:
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8")))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    _v(name).validate(value)


def _fresh_route() -> dict:
    return copy.deepcopy(json.loads((FX / "route.json").read_text(encoding="utf-8")))


def _fresh_order() -> dict:
    return copy.deepcopy(json.loads((FX / "order.json").read_text(encoding="utf-8")))


def _fresh_examples() -> dict:
    return json.loads((FX / "examples.json").read_text(encoding="utf-8"))


def _node(route: dict, nid: str) -> dict:
    for n in route["nodes"]:
        if n["id"] == nid:
            return n
    raise AssertionError(nid)


def _write_route(path: Path, route: dict) -> bytes:
    raw = (json.dumps(route, ensure_ascii=False, indent=2) + chr(10)).encode("utf-8")
    assert b"\r" not in raw
    path.write_bytes(raw)
    return raw


def _mutation_codes(mut) -> list[str]:
    r = _fresh_route()
    mut(r)
    r.pop("route_digest", None)
    r["route_digest"] = digest(r)
    return [i["code"] for i in ar.validate_route(r)]


def _state_bytes(root: Path) -> bytes:
    return ar.state_path(root).read_bytes()


def _state_obj(root: Path) -> dict:
    return loads_strict(_state_bytes(root))


def _write_state(root: Path, state: dict) -> bytes:
    raw = canonical_bytes(state) + NL
    ar.state_path(root).write_bytes(raw)
    return raw


def _resign_state(state: dict) -> dict:
    state.pop("state_digest", None)
    state["state_digest"] = digest(state)
    return state


def _fresh_init(tmp_path: Path, name: str = "root", at: str = AT0) -> Path:
    root = tmp_path / name
    ar.init(root, at=at)
    return root


def _fresh_start(tmp_path: Path, name: str = "root", at0: str = AT0, at1: str = AT1) -> Path:
    root = _fresh_init(tmp_path, name, at0)
    ar.start(root, at=at1)
    return root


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


def _ar_cli(*args: str, root: Path | None = None) -> _InProcResult:
    argv = ["--json", "a11y-route", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return _run_raw(argv)


def _proc(*args: str, root: Path | None = None, stdin: bytes | None = None):
    argv = ["--json", "a11y-route", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return run_cli(*argv, stdin=stdin)


def _leaf_options(cp) -> set[str]:
    return {o for a in cp._actions for o in a.option_strings}


# ====================================================================== T01
def test_t01_schema_errorcodes_cli_docs_pure_python() -> None:
    names = sorted(p.name for p in SCHEMA_ROOT.glob("*.schema.json"))
    assert names == sorted(SCHEMA_NAMES)
    for name in SCHEMA_NAMES:
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema", name
        assert schema["type"] == "object" and schema["additionalProperties"] is False, name
        assert set(schema["required"]) == set(schema["properties"]), name
        assert "schema" in schema["properties"] and "const" in schema["properties"]["schema"], name
        stack = [schema]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                if "properties" in cur:
                    assert cur.get("additionalProperties") is False, (name, list(cur["properties"])[:5])
                stack.extend(cur.values())
            elif isinstance(cur, list):
                stack.extend(cur)
    codes = {row["code"]: row for row in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
    for code, exit_code in [("NF-AR-001", 2), ("NF-AR-002", 3), ("NF-AR-003", 3), ("NF-AR-004", 3), ("NF-AR-005", 1)]:
        assert code in codes and codes[code]["exit"] == exit_code and codes[code]["severity"] == "error"
        assert codes[code]["message"] and codes[code]["fix"]
    parser = nf_cli.build_parser()
    top = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert "a11y-route" in top.choices
    for old in ["drag-drop", "context-action-bar", "inline-help", "workspace-layout", "session-snapshot",
                "undo-tree", "work-mode", "order"]:
        assert old in top.choices
    arp = top.choices["a11y-route"]
    asub = [a for a in arp._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert set(asub.choices) == {"init", "show", "landmarks", "shortcuts", "start", "press", "run", "status", "view", "verify"}
    for name in sorted(asub.choices):
        opts = _leaf_options(asub.choices[name])
        assert {"--root", "--route", "--order", "--json"} <= opts, name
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
    assert "mouse" not in src.lower() and "click" not in src.lower()
    docs = CLI_DOC.read_text(encoding="utf-8")
    assert "## 138." in docs and "nf a11y-route" in docs
    assert "MCP/Studio 如实未做" in docs.split("## 138.")[1][:14000]
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "V7-76" in plan.split("## 10.")[1]
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    test_names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert test_names == EXPECTED_TESTS and len(test_names) == 14


# ====================================================================== T02
def test_t02_fixtures_lf_bytes_examples_replay(tmp_path: Path) -> None:
    route_raw = (FX / "route.json").read_bytes()
    order_raw = (FX / "order.json").read_bytes()
    ex_raw = (FX / "examples.json").read_bytes()
    for raw in (route_raw, order_raw, ex_raw):
        assert not raw.startswith(BOM) and bytes([13]) not in raw
        raw.decode("utf-8")
        assert raw.endswith(NL)
    assert sorted(p.name for p in FX.iterdir()) == ["examples.json", "order.json", "route.json"]
    route = loads_strict(route_raw)
    order = loads_strict(order_raw)
    ex = loads_strict(ex_raw)
    assert ex["schema"] == "nf-a11y-route-examples/1"
    assert ex["route_sha256"] == sha256_hex(route_raw)
    assert ex["order_sha256"] == sha256_hex(order_raw)
    assert ex["route_digest"] == route["route_digest"] == digest({k: v for k, v in route.items() if k != "route_digest"})
    assert ex["order_digest"] == digest(order)
    assert ar.validate_route(route) == [] and ar.validate_order(order) == []
    assert order["id"] == route["order_id"] == ex["order_id"] == "po_ai-board-0001"
    assert order["schema"] == "nf-production-order/1"
    # real V7-53 order fixture snapshot (byte copy)
    real = (FIXTURES / "ai_task_board" / "root" / "orders" / "po_ai-board-0001.json").read_bytes()
    assert order_raw == real
    assert ex["landmarks"] == route["landmarks"] and ex["skip_links"] == route["skip_links"]
    assert ex["focus_order"] == route["focus_order"] and ex["shortcuts"] == route["shortcuts"]
    assert ex["steps"] == [{"id": s["id"], "node_id": s["node_id"], "key": s["key"], "next": s["next"]} for s in route["steps"]]
    assert ex["nodes"] == [{"id": n["id"], "role": n["role"], "label": n["label"], "required": n.get("required"),
                            "shortcut": n.get("shortcut")} for n in route["nodes"]]
    # 固定序列重放：init -> start -> press×5 -> run(4 键完成) -> status/views/verify
    root = tmp_path / "replay"
    seq = ex["sequence"]
    assert [s["op"] for s in seq] == ["init", "start", "press", "press", "press", "press", "press", "run"]
    r = ar.init(root, at=seq[0]["at"])
    _validate("nf-accessibility-route-init.schema.json", r)
    assert r["action"] == seq[0]["action"] == "init"
    assert r["state_digest"] == seq[0]["state_digest"] and r["init_digest"] == seq[0]["init_digest"]
    r = ar.start(root, at=seq[1]["at"])
    _validate("nf-accessibility-route-start.schema.json", r)
    for key in ("action", "state_digest", "start_digest", "announcement", "next_key", "current", "step"):
        assert r[key] == seq[1][key], key
    for item in seq[2:7]:
        r = ar.press(root, item["key"], at=item["at"])
        _validate("nf-accessibility-route-press.schema.json", r)
        for key in ("op",):
            assert item[key] == "press"
        for key in ("action", "current", "step", "step_index", "advanced", "changed", "state_digest", "press_digest", "history_count"):
            assert r[key] == item[key], (item["key"], key)
    item = seq[7]
    r = ar.run(root, item["keys"], at=item["at"])
    _validate("nf-accessibility-route-run.schema.json", r)
    assert r["action"] == item["action"] == "ran" and r["completed_order"] is True and r["completed_now"] is True
    assert r["advanced_count"] == item["advanced_count"] == 4
    assert [x["action"] for x in r["results"]] == item["results_actions"]
    assert r["state_digest"] == item["state_digest"] and r["run_digest"] == item["run_digest"]
    assert r["history_count"] == item["history_count"] == 9 and r["announcement"] == item["announcement"]
    st = ar.status(root)
    _validate("nf-accessibility-route-status.schema.json", st)
    for key, value in ex["after_complete"].items():
        assert st[key] == value, key
    assert st["completed_order"] is True and st["step"] is None and st["step_index"] == 5
    for theme in ("default", "high-contrast"):
        for zoom in (100, 200, 400):
            v = ar.view(root, theme=theme, zoom=zoom)
            _validate("nf-accessibility-route-view.schema.json", v)
            assert v["view_digest"] == ex["views"][theme + "-" + str(zoom)], (theme, zoom)
    ver = ar.verify(root)
    _validate("nf-accessibility-route-verify.schema.json", ver)
    assert ver["verify_digest"] == ex["verify_digest"] and ver["state"] == "current" and ver["verified"] is True
    # invalid key 零进展零写（examples 记录前后 state_digest）
    before = _state_bytes(root)
    with pytest.raises(AppError) as ei:
        ar.press(root, ex["invalid_key"]["key"])
    assert ei.value.code == ex["invalid_key"]["code"] == "NF-AR-005"
    rec = ei.value.result
    _validate("nf-accessibility-route-press.schema.json", rec)
    assert rec["action"] == "rejected" and rec["advanced"] is False and rec["changed"] is False
    assert rec["state_digest"] == ex["invalid_key"]["state_digest_before"] == ex["invalid_key"]["state_digest_after"]
    assert _state_bytes(root) == before
    assert _state_bytes(root).endswith(NL) and bytes([13]) not in _state_bytes(root)
    assert canonical_bytes(_state_obj(root)) + NL == before


# ====================================================================== T03
def test_t03_landmarks_skip_unique_roles_names_targets_main() -> None:
    rec = ar.landmarks()
    _validate("nf-accessibility-route-landmarks.schema.json", rec)
    lms = rec["landmarks"]
    roles = [x["role"] for x in lms]
    assert len(roles) == len(set(roles)) == 5
    assert set(roles) == {"banner", "navigation", "main", "complementary", "contentinfo"}
    assert roles.count("main") == 1 and roles.count("navigation") == 1
    assert all(isinstance(x["name"], str) and x["name"].strip() for x in lms)
    ids = [x["id"] for x in lms]
    assert len(ids) == len(set(ids))
    by_id = {x["id"]: x for x in lms}
    assert [x["id"] for x in rec["skip_links"]][:1] == ["skip_main"]
    assert [x["label"] for x in rec["skip_links"]] == ["跳到生产单主内容", "跳到快捷键说明"]
    targets = {x["target"] for x in rec["skip_links"]}
    assert targets <= set(ids) and any(by_id[t]["role"] == "main" for t in targets)
    assert rec["counts"] == {"landmarks": 5, "skip_links": 2}
    sh = ar.show()
    _validate("nf-accessibility-route-show.schema.json", sh)
    assert sh["route"]["landmarks"] == lms and sh["route"]["skip_links"] == rec["skip_links"]
    r = _proc("landmarks")
    env = r.envelope()
    assert env["exit"] == 0
    _validate("nf-accessibility-route-landmarks.schema.json", env["result"])
    assert env["result"] == rec
    # 非法定义（重签后语义仍不自洽）
    assert "landmark_duplicate_role" in _mutation_codes(lambda r: r["landmarks"].append({"id": "lm_nav2", "role": "navigation", "name": "第二导航"}))
    assert "landmark_role_invalid" in _mutation_codes(lambda r: r["landmarks"][0].__setitem__("role", "header"))
    assert "landmark_main_missing" in _mutation_codes(lambda r: r.__setitem__("landmarks", [x for x in r["landmarks"] if x["role"] != "main"]))
    assert "landmark_nav_missing" in _mutation_codes(lambda r: r.__setitem__("landmarks", [x for x in r["landmarks"] if x["role"] != "navigation"]))
    assert "landmark_name_invalid" in _mutation_codes(lambda r: r["landmarks"][1].__setitem__("name", ""))
    assert "landmark_duplicate_id" in _mutation_codes(lambda r: r["landmarks"].append({"id": "lm_nav", "role": "complementary", "name": "副说明"}))
    assert "skip_target_missing" in _mutation_codes(lambda r: r["skip_links"][0].__setitem__("target", "lm_ghost"))
    assert "skip_main_missing" in _mutation_codes(lambda r: r["skip_links"].pop(0))
    assert "skip_link_duplicate_id" in _mutation_codes(lambda r: r["skip_links"].append({"id": "skip_main", "target": "lm_main", "label": "再跳主内容"}))
    assert "skip_link_label_invalid" in _mutation_codes(lambda r: r["skip_links"][1].__setitem__("label", ""))
    # 未重签的篡改也 invalid（digest 不符）
    bad = _fresh_route()
    bad["skip_links"][0]["target"] = "lm_help"
    assert "route_digest_mismatch" in [i["code"] for i in ar.validate_route(bad)]


# ====================================================================== T04
def test_t04_nodes_roles_names_descriptions_aria_hidden_focus_order(tmp_path: Path) -> None:
    route = ar.show()["route"]
    nodes = route["nodes"]
    ids = [n["id"] for n in nodes]
    assert ids == ["n_title", "n_qty", "n_help", "n_form", "n_preview", "n_confirm"]
    assert len(ids) == len(set(ids))
    for n in nodes:
        assert n["role"] in ar.ROLE_ZH and n["role"] in ar.ALLOWED_ROLES
        assert isinstance(n["label"], str) and n["label"].strip()
        assert isinstance(n["description"], str) and n["description"].strip()
        assert n.get("aria_hidden", False) is False
        assert isinstance(n.get("required"), bool)
        assert isinstance(n.get("shortcut"), str) and n["shortcut"].startswith("Alt+")
        assert isinstance(n.get("action"), str) and n["action"]
    assert [n["id"] for n in nodes if n.get("required")] == ["n_title", "n_qty", "n_form", "n_preview", "n_confirm"]
    assert [n["id"] for n in nodes if not n.get("required")] == ["n_help"]
    fo = route["focus_order"]
    assert fo == ["n_title", "n_qty", "n_help", "n_form", "n_preview", "n_confirm"]
    assert sorted(fo) == sorted(ids) and len(fo) == len(ids) == len(set(fo))
    by_id = {n["id"]: n for n in nodes}
    steps = route["steps"]
    assert [s["node_id"] for s in steps] == ["n_title", "n_qty", "n_form", "n_preview", "n_confirm"]
    assert [s["key"] for s in steps] == ["Enter", "Enter", "Enter", "Alt+P", "Enter"]
    for i, s in enumerate(steps):
        nd = by_id[s["node_id"]]
        ann = ar.compose_step_announce(route, i)
        assert s["announce"] == ann
        assert ar.ROLE_ZH[nd["role"]] in ann and nd["label"] in ann and nd["description"][:-1] in ann
        assert ("第 " + str(i + 1) + " 步") in ann and ("共 " + str(len(steps)) + " 步") in ann
        assert "状态：" in ann and "尚未完成" in ann
    assert steps[3]["key"] == by_id["n_preview"]["shortcut"] == "Alt+P"
    # mutations
    assert "node_label_invalid" in _mutation_codes(lambda r: _node(r, "n_title").__setitem__("label", ""))
    assert "node_role_invalid" in _mutation_codes(lambda r: _node(r, "n_title").__setitem__("role", "div"))
    assert "node_description_invalid" in _mutation_codes(lambda r: _node(r, "n_title").__setitem__("description", ""))
    assert "node_duplicate_id" in _mutation_codes(lambda r: r["nodes"].append(dict(_node(r, "n_qty"))))
    assert "node_required_invalid" in _mutation_codes(lambda r: _node(r, "n_title").__setitem__("required", "yes"))
    assert "node_shape_invalid" in _mutation_codes(lambda r: _node(r, "n_title").__setitem__("aria-label", "x"))
    assert "focus_order_missing" in _mutation_codes(lambda r: r["focus_order"].remove("n_help"))
    codes = _mutation_codes(lambda r: r["focus_order"].__setitem__(2, "n_qty"))
    assert "focus_order_duplicate" in codes and "focus_order_missing" in codes
    assert "focus_order_unknown" in _mutation_codes(lambda r: r["focus_order"].append("n_ghost"))
    assert "required_node_aria_hidden" in _mutation_codes(lambda r: _node(r, "n_title").__setitem__("aria_hidden", True))
    assert "interactive_node_aria_hidden" in _mutation_codes(lambda r: _node(r, "n_help").__setitem__("aria_hidden", True))
    assert "node_aria_hidden_invalid" in _mutation_codes(lambda r: _node(r, "n_title").__setitem__("aria_hidden", "yes"))
    assert "step_node_missing" in _mutation_codes(lambda r: r["steps"][0].__setitem__("node_id", "n_ghost"))
    # view：required 节点一律 aria-hidden=false、visible/focusable、state_text 明示必填
    root = _fresh_init(tmp_path, "viewready")
    v = ar.view(root)
    _validate("nf-accessibility-route-view.schema.json", v)
    for vn in v["nodes"]:
        assert vn["aria_hidden"] is False and vn["visible"] is True and vn["focusable"] is True
        assert vn["state_text"]
        if vn["required"]:
            assert "必填" in vn["state_text"] and vn["state_text"].count("必填") == 1
        else:
            assert "可选" in vn["state_text"]


# ====================================================================== T05
def test_t05_shortcuts_manifest_consistent_coverage() -> None:
    sc = ar.shortcuts()
    _validate("nf-accessibility-route-shortcuts.schema.json", sc)
    route = ar.show()["route"]
    nodes = {n["id"]: n for n in route["nodes"]}
    shortcuts = route["shortcuts"]
    assert sc["count"] == len(shortcuts) == len(sc["shortcuts"]) == 6
    assert [(s["key"], s["node_id"]) for s in shortcuts] == [
        ("Alt+T", "n_title"), ("Alt+Q", "n_qty"), ("Alt+H", "n_help"),
        ("Alt+F", "n_form"), ("Alt+P", "n_preview"), ("Alt+C", "n_confirm")]
    assert [(s["key"], s["node_id"], s["description"], s["label"]) for s in sc["shortcuts"]] == [
        (s["key"], s["node_id"], s["description"], nodes[s["node_id"]]["label"]) for s in shortcuts]
    for s in shortcuts:
        assert nodes[s["node_id"]]["shortcut"] == s["key"]
        assert isinstance(s["description"], str) and s["description"].strip()
    assert {s["node_id"] for s in shortcuts} == {nid for nid, n in nodes.items() if n.get("shortcut")}
    assert len({s["key"] for s in shortcuts}) == len(shortcuts)
    assert sc["coverage"] == {"nodes_total": 6, "nodes_with_shortcut": 6, "shortcuts_count": 6, "covered": True}
    assert sc["focus_order"] == route["focus_order"]
    env = _proc("shortcuts").envelope()
    assert env["exit"] == 0
    _validate("nf-accessibility-route-shortcuts.schema.json", env["result"])
    assert env["result"] == sc
    # mutations
    assert "shortcut_unlisted" in _mutation_codes(lambda r: r["shortcuts"].pop(2))
    assert "shortcut_key_duplicate" in _mutation_codes(lambda r: r["shortcuts"][1].__setitem__("key", "Alt+T"))
    assert "shortcut_node_missing" in _mutation_codes(lambda r: r["shortcuts"][0].__setitem__("node_id", "n_ghost"))
    assert "shortcut_description_invalid" in _mutation_codes(lambda r: r["shortcuts"][0].__setitem__("description", ""))
    assert "shortcut_key_invalid" in _mutation_codes(lambda r: r["shortcuts"][0].__setitem__("key", "Ctrl+X"))
    assert "shortcut_node_duplicate" in _mutation_codes(lambda r: r["shortcuts"].append({"key": "Alt+Z", "node_id": "n_title", "description": "重复清单项"}))
    codes = _mutation_codes(lambda r: _node(r, "n_title").__setitem__("shortcut", "Alt+Y"))
    assert "shortcut_node_mismatch" in codes
    assert "shortcut_shape_invalid" in _mutation_codes(lambda r: r["shortcuts"][0].__setitem__("extra", 1))


# ====================================================================== T06
def test_t06_keyboard_sequence_completes_order_with_announcements(tmp_path: Path) -> None:
    route = ar.show()["route"]
    nodes = {n["id"]: n for n in route["nodes"]}
    root = _fresh_start(tmp_path, "full-run")
    st = ar.status(root)
    _validate("nf-accessibility-route-status.schema.json", st)
    assert st["status"] == "active" and st["started"] is True and st["step"] == "st_1" and st["step_index"] == 0
    assert st["current"] == "n_title" and st["focus_index"] == 0 and st["next_key"] == "Enter"
    assert st["announcement"] == route["steps"][0]["announce"] and "文本框" in st["announcement"]
    keys = "Enter,Enter,Enter,Alt+P,Enter"
    run = ar.run(root, keys, at=AT6)
    _validate("nf-accessibility-route-run.schema.json", run)
    assert run["action"] == "ran" and run["keys"] == ["Enter", "Enter", "Enter", "Alt+P", "Enter"]
    assert run["count"] == run["accepted"] == 5 and run["advanced_count"] == 5 and run["focus_moves"] == 0
    assert run["completed_now"] is True and run["partial"] is False and run["completed_order"] is True
    assert run["changed"] is True and run["written"] is True
    assert [r["action"] for r in run["results"]] == ["step_advanced", "step_advanced", "step_advanced", "step_advanced", "completed"]
    assert [r["key"] for r in run["results"]] == ["Enter", "Enter", "Enter", "Alt+P", "Enter"]
    assert [r["accepted"] for r in run["results"]] == [True] * 5
    expected_targets = [("n_qty", "st_2"), ("n_form", "st_3"), ("n_preview", "st_4"), ("n_confirm", "st_5")]
    for i, (nid, sid) in enumerate(expected_targets):
        res = run["results"][i]
        _validate("nf-accessibility-route-press.schema.json", res)
        assert res["advanced"] is True and res["progress"] is True and res["changed"] is True and res["written"] is True
        assert res["current"] == nid and res["step"] == sid and res["step_index"] == i + 1
        assert res["focus_index"] == route["focus_order"].index(nid)
        assert res["complete"] is False and res["completed_order"] is False and res["accepted"] is True
        nd = nodes[nid]
        ann = res["announcement"]
        assert ar.ROLE_ZH[nd["role"]] in ann and nd["label"] in ann and nd["description"][:-1] in ann
        assert ("第 " + str(i + 2) + " 步，共 5 步") in ann and "进行中" in ann and "尚未完成" in ann
        assert res["history_entry"]["announcement"] == ann and res["history_entry"]["seq"] == i + 1
        assert res["history_entry"]["action"] == "step" and res["history_entry"]["advanced"] is True
        assert res["state_digest"] == res["state"]["state_digest"]
    last = run["results"][-1]
    _validate("nf-accessibility-route-press.schema.json", last)
    assert last["action"] == "completed" and last["advanced"] is True and last["progress"] is True
    assert last["complete"] is True and last["completed_order"] is True and last["step"] is None
    assert last["step_index"] == 5 and last["current"] == "n_confirm" and last["focus_index"] == 5
    assert "已完成" in last["announcement"] and "completed_order=true" in last["announcement"]
    assert "按钮" in last["announcement"] and "确认并完成生产单" in last["announcement"]
    assert "提交并完成本单" in last["announcement"]
    assert last["history_entry"]["to_step"] is None and last["history_entry"]["to_step_index"] == 5 and last["history_entry"]["advanced"] is True
    assert last["hint"].startswith("本单已完成")
    # state 落盘与 history
    fin = ar.status(root)
    _validate("nf-accessibility-route-status.schema.json", fin)
    assert fin["status"] == "complete" and fin["complete"] is True and fin["completed_order"] is True
    assert fin["steps_done"] == 5 and fin["steps_remaining"] == 0 and fin["next_key"] is None
    assert fin["history_count"] == 5 and len(fin["state"]["history"]) == 5
    hist = fin["state"]["history"]
    assert [h["seq"] for h in hist] == [1, 2, 3, 4, 5]
    assert [h["key"] for h in hist] == ["Enter", "Enter", "Enter", "Alt+P", "Enter"]
    assert all(h["action"] == "step" and h["advanced"] is True for h in hist)
    assert all(isinstance(h["announcement"], str) and h["announcement"] for h in hist)
    assert hist[-1]["to_step"] is None and hist[-1]["to_step_index"] == 5 and hist[-1]["to_current"] == "n_confirm"
    assert [h["to_current"] for h in hist] == ["n_qty", "n_form", "n_preview", "n_confirm", "n_confirm"]
    assert hist[-1]["announcement"] == last["announcement"]
    # 逐次 press（仅键盘）在第二个 root 得到同一 state_digest
    root2 = _fresh_start(tmp_path, "full-press")
    for i, key in enumerate(["Enter", "Enter", "Enter", "Alt+P", "Enter"]):
        p = ar.press(root2, key, at=AT6)
        _validate("nf-accessibility-route-press.schema.json", p)
        assert p["accepted"] is True
        if i < 4:
            assert p["action"] == "step_advanced" and p["advanced"] is True and p["progress"] is True
        else:
            assert p["action"] == "completed" and p["completed_order"] is True and p["complete"] is True
    fin2 = ar.status(root2)
    assert fin2["completed_order"] is True and fin2["state_digest"] == fin["state_digest"] == run["state_digest"]
    # CLI run 完成第三张单（纯键盘命令，无鼠标参数）
    root3 = _fresh_start(tmp_path, "full-cli")
    res = _proc("run", "--keys", keys, "--at", AT6, root=root3)
    env = res.envelope()
    assert env["exit"] == 0
    _validate("nf-accessibility-route-run.schema.json", env["result"])
    assert env["result"]["completed_order"] is True and env["result"]["state_digest"] == fin["state_digest"]
    third = _proc("status", root=root3).envelope()["result"]
    assert third["completed_order"] is True and third["history_count"] == 5
    # parser 层面：press/run 只有键盘入口
    parser = nf_cli.build_parser()
    top = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    asub = [a for a in top.choices["a11y-route"]._actions if isinstance(a, argparse._SubParsersAction)][0]
    popts = _leaf_options(asub.choices["press"])
    ropts = _leaf_options(asub.choices["run"])
    assert "--key" in popts and "--keys" in ropts
    for opts in (popts, ropts):
        assert not any(("mouse" in o.lower() or "click" in o.lower() or "pointer" in o.lower()) for o in opts)


# ====================================================================== T07
def test_t07_partial_state_current_steps_announce_history(tmp_path: Path) -> None:
    route = ar.show()["route"]
    nodes = {n["id"]: n for n in route["nodes"]}
    root = _fresh_start(tmp_path, "partial")
    r1 = ar.run(root, "Enter,Enter", at=AT2)
    _validate("nf-accessibility-route-run.schema.json", r1)
    assert r1["action"] == "ran" and r1["partial"] is True and r1["completed_order"] is False and r1["completed_now"] is False
    assert r1["advanced_count"] == 2 and r1["changed"] is True and r1["written"] is True
    assert r1["state"]["complete"] is False
    assert r1["initial"] == {"current": "n_title", "step": "st_1", "step_index": 0, "complete": False, "completed_order": False}
    assert r1["final"] == {"current": "n_form", "step": "st_3", "step_index": 2, "complete": False, "completed_order": False}
    assert [x["action"] for x in r1["results"]] == ["step_advanced", "step_advanced"]
    assert all(x["accepted"] is True and x["advanced"] is True and x["progress"] is True for x in r1["results"])
    assert "组合框" in r1["announcement"] and "交付形态" in r1["announcement"] and "进行中" in r1["announcement"]
    st = ar.status(root)
    _validate("nf-accessibility-route-status.schema.json", st)
    assert st["status"] == "active" and st["started"] is True and st["complete"] is False and st["completed_order"] is False
    assert st["step"] == "st_3" and st["step_index"] == 2 and st["steps_done"] == 2 and st["steps_remaining"] == 3
    assert st["current"] == "n_form" and st["current_label"] == "交付形态" and st["next_key"] == "Enter"
    assert st["history_count"] == 2 and st["last_history"]["seq"] == 2
    assert st["last_history"]["action"] == "step" and st["last_history"]["advanced"] is True
    assert st["last_history"]["from_current"] == "n_qty" and st["last_history"]["to_current"] == "n_form"
    assert st["last_history"]["from_step"] == "st_2" and st["last_history"]["to_step"] == "st_3"
    for i, part in enumerate(["组合框", "交付形态", "第 3 步", "共 5 步", "进行中"]):
        assert part in st["announcement"], part
    # 新进程读回 partial 状态
    r = _proc("status", root=root)
    env = r.envelope()
    assert env["exit"] == 0
    _validate("nf-accessibility-route-status.schema.json", env["result"])
    assert env["result"]["state_digest"] == st["state_digest"]
    assert env["result"]["current"] == "n_form" and env["result"]["step_index"] == 2
    assert env["result"]["completed_order"] is False and env["result"]["history_count"] == 2
    state = _state_obj(root)
    assert state["history"][0]["seq"] == 1 and state["history"][1]["seq"] == 2
    assert state["history"][0]["from_current"] == "n_title" and state["history"][0]["to_current"] == "n_qty"
    assert state["history"][0]["from_step"] == "st_1" and state["history"][0]["to_step"] == "st_2"
    assert state["history"][1]["from_current"] == state["history"][0]["to_current"]
    assert state["history"][1]["from_step"] == state["history"][0]["to_step"]
    assert state["history"][1]["to_step_index"] == state["history"][0]["to_step_index"] + 1
    # resume 完成
    r2 = ar.run(root, "Enter,Alt+P,Enter", at=AT3)
    _validate("nf-accessibility-route-run.schema.json", r2)
    assert r2["completed_order"] is True and r2["completed_now"] is True and r2["partial"] is False
    assert r2["advanced_count"] == 3
    assert [x["action"] for x in r2["results"]] == ["step_advanced", "step_advanced", "completed"]
    assert r2["initial"]["step_index"] == 2 and r2["final"]["step_index"] == 5
    fin = ar.status(root)
    assert fin["status"] == "complete" and fin["completed_order"] is True
    assert fin["complete"] is True and fin["current"] == "n_confirm" and fin["focus_index"] == 5
    assert fin["step"] is None and fin["steps_remaining"] == 0 and fin["next_key"] is None
    hist = fin["state"]["history"]
    assert len(hist) == 5 and [h["seq"] for h in hist] == [1, 2, 3, 4, 5]
    for i, h in enumerate(hist):
        assert h["at"] in (AT2, AT3) and h["announcement"]
        if i == 0:
            assert (h["from_current"], h["from_step"], h["from_step_index"]) == ("n_title", "st_1", 0)
        else:
            assert h["from_current"] == hist[i - 1]["to_current"]
            assert h["from_step"] == hist[i - 1]["to_step"]
            assert h["from_step_index"] == hist[i - 1]["to_step_index"]
        assert h["to_step_index"] == h["from_step_index"] + 1
        assert h["advanced"] is True and h["action"] == "step"
        if h["to_step"] is not None:
            assert h["to_step"] == route["steps"][h["to_step_index"]]["id"]
            assert h["to_current"] == route["steps"][h["to_step_index"]]["node_id"]
        else:
            assert h["to_step_index"] == 5 and h["to_current"] == "n_confirm"
    assert hist[-1]["to_step"] is None and hist[-1]["to_step_index"] == 5
    assert hist[-1]["announcement"] == fin["announcement"]
    # 完成后再按：already_complete，零写
    raw = _state_bytes(root)
    p = ar.press(root, "Enter", at=AT4)
    _validate("nf-accessibility-route-press.schema.json", p)
    assert p["action"] == "already_complete" and p["accepted"] is True and p["advanced"] is False and p["progress"] is False
    assert p["changed"] is False and p["written"] is False and p["complete"] is True and p["completed_order"] is True
    assert p["reason"] == "already_complete" and p["history_count"] == 5 and p["history_entry"] is None
    assert "已完成" in p["announcement"] and _state_bytes(root) == raw
    r3 = ar.run(root, "Tab,Enter", at=AT5)
    _validate("nf-accessibility-route-run.schema.json", r3)
    assert r3["action"] == "ran" and r3["changed"] is False and r3["written"] is False and r3["advanced_count"] == 0
    assert [x["action"] for x in r3["results"]] == ["already_complete", "already_complete"]
    assert r3["completed_order"] is True and r3["partial"] is False and _state_bytes(root) == raw


# ====================================================================== T08
def test_t08_invalid_keys_mouse_no_progress_zero_write(tmp_path: Path) -> None:
    root = _fresh_start(tmp_path, "badkeys")
    raw0 = _state_bytes(root)
    st0 = ar.status(root)
    bad_keys = ["F5", "Click", "MouseLeft", "mouse:left", "Space", "Ctrl+Tab", "Alt+", "Alt+ab",
                "Enter;Enter", "Tab Click", "a", "click:left", ""]
    for key in bad_keys:
        with pytest.raises(AppError) as ei:
            ar.press(root, key, at=AT2)
        e = ei.value
        assert e.code == "NF-AR-005" and e.exit == 1, key
        rec = e.result
        _validate("nf-accessibility-route-press.schema.json", rec)
        assert rec["action"] == "rejected" and rec["reason"] == "invalid_key", key
        assert rec["accepted"] is False and rec["advanced"] is False and rec["progress"] is False, key
        assert rec["changed"] is False and rec["written"] is False and rec["history_entry"] is None, key
        assert rec["state_digest"] == st0["state_digest"] and rec["history_count"] == 0, key
        assert _state_bytes(root) == raw0, key
    # 合法键盘键但未推进：未知快捷键 / 焦点不变
    for key, reason in [("Alt+Z", "shortcut_unknown"), ("Escape", "focus_unchanged")]:
        p = ar.press(root, key, at=AT2)
        _validate("nf-accessibility-route-press.schema.json", p)
        assert p["action"] == "no_progress" and p["accepted"] is True and p["advanced"] is False
        assert p["progress"] is False and p["changed"] is False and p["written"] is False and p["reason"] == reason
        assert p["state_digest"] == st0["state_digest"] and p["history_count"] == 0 and p["history_entry"] is None
        assert _state_bytes(root) == raw0
    # Tab 移动焦点但不推进；错误节点 Enter 不推进
    p = ar.press(root, "Tab", at=AT2)
    _validate("nf-accessibility-route-press.schema.json", p)
    assert p["action"] == "focus_moved" and p["current"] == "n_qty" and p["advanced"] is False and p["progress"] is False
    assert p["changed"] is True and p["written"] is True and p["history_entry"]["action"] == "focus"
    p = ar.press(root, "Tab", at=AT3)
    assert p["action"] == "focus_moved" and p["current"] == "n_help" and p["advanced"] is False
    raw1 = _state_bytes(root)
    st1 = ar.status(root)
    assert st1["history_count"] == 2 and st1["step_index"] == 0 and st1["current"] == "n_help"
    p = ar.press(root, "Enter", at=AT4)
    _validate("nf-accessibility-route-press.schema.json", p)
    assert p["action"] == "no_progress" and p["reason"] == "wrong_activation"
    assert p["accepted"] is True and p["advanced"] is False and p["progress"] is False
    assert p["changed"] is False and p["written"] is False and p["current"] == "n_help"
    assert p["state_digest"] == st1["state_digest"] and p["history_count"] == 2 and _state_bytes(root) == raw1
    # run：含坏键整段拒绝、零写、零进展
    for keys in ["Enter,Click,Enter", "F5", "Tab,mouse", "Enter,Enter,Space"]:
        before = _state_bytes(root)
        sb = ar.status(root)
        with pytest.raises(AppError) as ei:
            ar.run(root, keys, at=AT5)
        assert ei.value.code == "NF-AR-005" and ei.value.exit == 1, keys
        rec = ei.value.result
        _validate("nf-accessibility-route-run.schema.json", rec)
        assert rec["action"] == "rejected" and rec["reason"] == "invalid_key", keys
        assert rec["accepted"] == 0 and rec["advanced_count"] == 0 and rec["focus_moves"] == 0
        assert rec["results"] == [] and rec["changed"] is False and rec["written"] is False
        assert rec["bad_key"] is not None and isinstance(rec["bad_index"], int), keys
        assert rec["state_digest"] == sb["state_digest"] and rec["history_count"] == 2
        assert _state_bytes(root) == before, keys
    # 未 start：press/run 拒绝、零写
    root2 = _fresh_init(tmp_path, "nostart")
    raw2 = _state_bytes(root2)
    with pytest.raises(AppError) as ei:
        ar.press(root2, "Enter", at=AT2)
    assert ei.value.code == "NF-AR-005"
    _validate("nf-accessibility-route-press.schema.json", ei.value.result)
    assert ei.value.result["action"] == "rejected" and ei.value.result["reason"] == "not_started"
    assert ei.value.result["changed"] is False and _state_bytes(root2) == raw2
    with pytest.raises(AppError) as ei:
        ar.run(root2, "Enter,Enter", at=AT2)
    rec = ei.value.result
    _validate("nf-accessibility-route-run.schema.json", rec)
    assert ei.value.code == "NF-AR-005" and rec["action"] == "rejected" and rec["reason"] == "not_started"
    assert rec["results"] == [] and rec["written"] is False and rec["changed"] is False
    assert rec["completed_order"] is False and rec["partial"] is True and _state_bytes(root2) == raw2
    # CLI 非法键（错误信封带 rejected result）
    r = _proc("press", "--key", "Click", "--at", AT5, root=root)
    env = r.envelope()
    assert r.returncode == 1 and env["error"]["code"] == "NF-AR-005" and env["exit"] == 1
    _validate("nf-accessibility-route-press.schema.json", env["result"])
    assert env["result"]["action"] == "rejected" and env["result"]["changed"] is False
    assert _state_bytes(root) == raw1
    r = _proc("run", "--keys", "Enter,Click", "--at", AT5, root=root)
    env = r.envelope()
    assert r.returncode == 1 and env["error"]["code"] == "NF-AR-005"
    _validate("nf-accessibility-route-run.schema.json", env["result"])
    assert env["result"]["action"] == "rejected" and env["result"]["written"] is False
    assert _state_bytes(root) == raw1
    # 拒绝之后仍可继续：Alt+T 回焦点序首，再完整完成
    p = ar.press(root, "Alt+T", at=AT5)
    assert p["action"] == "focus_moved" and p["current"] == "n_title" and p["advanced"] is False
    fin = ar.run(root, "Enter,Enter,Enter,Alt+P,Enter", at=AT6)
    assert fin["completed_order"] is True and fin["advanced_count"] == 5 and fin["state_digest"] == fin["state"]["state_digest"]
    # 无鼠标替代：press 记录 / schema 枚举无 click/mouse 动作
    press_schema = json.loads((SCHEMA_ROOT / "nf-accessibility-route-press.schema.json").read_text(encoding="utf-8"))
    actions = press_schema["properties"]["action"]["enum"]
    assert not any(("click" in a.lower() or "mouse" in a.lower() or "pointer" in a.lower()) for a in actions)


# ====================================================================== T09
def _lum(hexc: str) -> float:
    ch = [int(hexc[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
    lin = [(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4) for c in ch]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _ratio_txt(fg: str, bg: str) -> str:
    a, b = _lum(fg), _lum(bg)
    hi, lo = max(a, b), min(a, b)
    return str(Decimal(repr((hi + 0.05) / (lo + 0.05))).quantize(Decimal("0.01")))


def test_t09_contrast_ratio_formula_default_aa_high_contrast_aaa(tmp_path: Path) -> None:
    route = ar.show()["route"]
    assert ar.contrast_ratio("#000000", "#ffffff") == Decimal("21.00")
    assert ar.contrast_ratio("#ffffff", "#000000") == Decimal("21.00")
    assert ar.contrast_ratio("#ffffff", "#ffffff") == Decimal("1.00")
    assert ar.contrast_ratio("#777777", "#ffffff") == Decimal(_ratio_txt("#777777", "#ffffff"))
    expected = {
        "default": {"body": "15.80", "accent": "6.70", "focus": "5.02", "muted": "7.56"},
        "high-contrast": {"body": "21.00", "accent": "14.88", "focus": "13.65", "muted": "16.96"},
    }
    root = _fresh_start(tmp_path, "contrast")
    for theme in ("default", "high-contrast"):
        pal = ar.build_palette(route, theme)
        tokens = route["themes"][theme]
        assert pal["theme"] == theme and pal["tokens"]["fg"] == tokens["fg"] and pal["tokens"]["bg"] == tokens["bg"]
        got = {p["id"]: p["ratio"] for p in pal["pairs"]}
        assert got == expected[theme], (theme, got)
        assert len(pal["pairs"]) == 4
        for p in pal["pairs"]:
            assert p["fg"] == tokens[p["fg_token"]] and p["bg"] == tokens[p["bg_token"]]
            assert p["ratio"] == _ratio_txt(p["fg"], p["bg"])
            assert p["threshold_aa"] == "4.50" and p["threshold_aaa"] == "7.00"
            assert p["passes_aa"] is (Decimal(p["ratio"]) >= Decimal("4.50"))
            assert p["passes_aaa"] is (Decimal(p["ratio"]) >= Decimal("7.00"))
            assert p["level"] == ("AAA" if p["passes_aaa"] else ("AA" if p["passes_aa"] else "fail"))
        if theme == "default":
            assert pal["all_pass_aa"] is True and pal["all_pass_aaa"] is False
            assert all(p["passes_aa"] for p in pal["pairs"])
        else:
            assert pal["all_pass_aa"] is True and pal["all_pass_aaa"] is True
            assert all(p["level"] == "AAA" for p in pal["pairs"])
    # view 中 palette 与 build_palette 一致；state_text 不只靠颜色
    for theme in ("default", "high-contrast"):
        v = ar.view(root, theme=theme, zoom=200)
        _validate("nf-accessibility-route-view.schema.json", v)
        assert v["palette"] == ar.build_palette(route, theme)
        if theme == "default":
            assert v["palette"]["all_pass_aa"] is True and v["palette"]["all_pass_aaa"] is False
        else:
            assert v["palette"]["all_pass_aaa"] is True
        cues = v["non_color_cues"]
        assert cues == route["non_color_cues"]
        for vn in v["nodes"]:
            assert vn["state_text"]
            assert "当前焦点" in vn["state_text"] or "非当前焦点" in vn["state_text"]
            assert ("必填" in vn["state_text"]) if vn["required"] else ("可选" in vn["state_text"])
            assert ("已完成" in vn["state_text"]) or ("未完成" in vn["state_text"])
            assert vn["shortcut_text"].startswith("快捷键") or vn["shortcut_text"] == "无快捷键"
    # 对比度不足 / 坏 token 的 route（重签）→ invalid
    assert "contrast_below_aa" in _mutation_codes(lambda r: r["themes"]["default"].__setitem__("fg", "#cccccc"))
    assert "contrast_below_aa" in _mutation_codes(lambda r: r["themes"]["default"].__setitem__("focus", "#eeeeee"))
    assert "contrast_below_aaa" in _mutation_codes(lambda r: r["themes"]["high-contrast"].__setitem__("fg", "#777777"))
    assert "theme_hex_invalid" in _mutation_codes(lambda r: r["themes"]["default"].__setitem__("bg", "white"))
    assert "themes_shape_invalid" in _mutation_codes(lambda r: r["themes"].pop("high-contrast"))
    assert "theme_shape_invalid" in _mutation_codes(lambda r: r["themes"]["default"].pop("muted_bg"))
    assert "non_color_cues_invalid" in _mutation_codes(lambda r: r["non_color_cues"].__setitem__("focus", ""))
    assert "non_color_cues_invalid" in _mutation_codes(lambda r: r["non_color_cues"].pop("shortcut"))


# ====================================================================== T10
def test_t10_high_contrast_view_no_loss(tmp_path: Path) -> None:
    route = ar.show()["route"]
    root = _fresh_start(tmp_path, "hc")
    ar.run(root, "Enter,Enter,Enter,Alt+P,Enter", at=AT6)
    raw = _state_bytes(root)
    expected_actions = [{"node_id": n["id"], "action": n["action"], "label": n["label"], "shortcut": n.get("shortcut"),
                         "required": bool(n.get("required", False))} for n in route["nodes"] if n.get("action")]
    for zoom in (100, 200, 400):
        v = ar.view(root, theme="high-contrast", zoom=zoom)
        _validate("nf-accessibility-route-view.schema.json", v)
        assert v["theme"] == "high-contrast" and v["zoom"] == zoom and v["title"] == route["title"]
        assert [n["id"] for n in v["nodes"]] == [n["id"] for n in route["nodes"]] == ["n_title", "n_qty", "n_help", "n_form", "n_preview", "n_confirm"]
        assert [n["label"] for n in v["nodes"]] == [n["label"] for n in route["nodes"]]
        assert [n["description"] for n in v["nodes"]] == [n["description"] for n in route["nodes"]]
        assert v["shortcuts"] == route["shortcuts"] and len(v["shortcuts"]) == 6
        assert v["actions"] == expected_actions and len(v["actions"]) == 6
        assert v["landmarks"] == route["landmarks"] and v["skip_links"] == route["skip_links"]
        assert v["focus_order"] == route["focus_order"] and v["non_color_cues"] == route["non_color_cues"]
        assert v["counts"] == {"nodes": 6, "nodes_total": 6, "landmarks": 5, "skip_links": 2,
                               "shortcuts": 6, "shortcuts_total": 6, "actions": 6, "actions_total": 6, "steps": 5}
        assert v["preserved"] == {"nodes": True, "actions": True, "shortcuts": True, "landmarks": True,
                                  "skip_links": True, "focus_order": True, "no_clipping": True, "no_truncation": True}
        assert v["clipped"] is False and v["wrapped"] is True
        assert v["complete"] is True and v["completed_order"] is True and v["step"] is None and v["step_index"] == 5
        assert v["palette"]["theme"] == "high-contrast" and v["palette"]["all_pass_aaa"] is True
        assert all(p["level"] == "AAA" for p in v["palette"]["pairs"])
        for vn, rn in zip(v["nodes"], route["nodes"]):
            assert vn["role"] == rn["role"] and vn["role_label"] == ar.ROLE_ZH[rn["role"]]
            assert vn["shortcut"] == rn["shortcut"] and rn["shortcut"] in vn["shortcut_text"]
            assert vn["action"] == rn["action"] and vn["required"] is rn.get("required")
            assert vn["aria_hidden"] is False and vn["visible"] is True and vn["focusable"] is True
            assert vn["in_focus_order"] is True and vn["tabindex"] == 0 and vn["shortcut_preserved"] is True
            assert vn["rendered_label"] == rn["label"] and vn["rendered_description"] == rn["description"]
            assert vn["clipped"] is False and vn["truncated"] is False and vn["wrap"] is True
            assert vn["label_lines"] >= 1 and vn["description_lines"] >= 1 and vn["state_text"]
        # high-contrast 与 default 节点/动作/快捷键完全一致（只是配色/视图不同）
        d = ar.view(root, theme="default", zoom=zoom)
        assert [n["id"] for n in d["nodes"]] == [n["id"] for n in v["nodes"]]
        assert [n["label"] for n in d["nodes"]] == [n["label"] for n in v["nodes"]]
        assert d["shortcuts"] == v["shortcuts"] and d["actions"] == v["actions"] and d["focus_order"] == v["focus_order"]
        assert d["palette"]["theme"] == "default" and d["view_digest"] != v["view_digest"]
    assert _state_bytes(root) == raw
    # CLI 与 API 一致
    r = _proc("view", "--theme", "high-contrast", "--zoom", "200", root=root)
    env = r.envelope()
    assert env["exit"] == 0 and env["result"]["view_digest"] == ar.view(root, theme="high-contrast", zoom=200)["view_digest"]
    _validate("nf-accessibility-route-view.schema.json", env["result"])
    assert env["result"]["clipped"] is False and env["result"]["palette"]["all_pass_aaa"] is True
    h = _run_raw(["a11y-route", "view", "--theme", "high-contrast", "--zoom", "200", "--root", str(root)])
    assert h.returncode == 0 and "theme=high-contrast" in h.stdout and "zoom=200%" in h.stdout and "ratio=" in h.stdout
    assert "clipped=false" in h.stdout and "wrapped=true" in h.stdout


# ====================================================================== T11
def test_t11_zoom_200_400_view_no_loss_reflow(tmp_path: Path) -> None:
    route = ar.show()["route"]
    root = _fresh_start(tmp_path, "zoom")
    ar.run(root, "Enter,Enter,Enter,Alt+P,Enter", at=AT6)
    raw = _state_bytes(root)
    v100 = ar.view(root, theme="default", zoom=100)
    v200 = ar.view(root, theme="default", zoom=200)
    v400 = ar.view(root, theme="default", zoom=400)
    for v in (v100, v200, v400):
        _validate("nf-accessibility-route-view.schema.json", v)
        assert [n["id"] for n in v["nodes"]] == [n["id"] for n in route["nodes"]]
        assert [n["label"] for n in v["nodes"]] == [n["label"] for n in route["nodes"]]
        assert [n["description"] for n in v["nodes"]] == [n["description"] for n in route["nodes"]]
        assert v["shortcuts"] == route["shortcuts"] and v["focus_order"] == route["focus_order"]
        assert len(v["actions"]) == 6 and v["clipped"] is False and v["wrapped"] is True
        assert all(v["preserved"].values()) and v["preserved"]["no_truncation"] is True
        assert v["palette"]["all_pass_aa"] is True
        for n in v["nodes"]:
            assert n["clipped"] is False and n["truncated"] is False and n["wrap"] is True
            assert n["label"] == n["rendered_label"] and n["description"] == n["rendered_description"]
    assert [v["viewport"]["font_px"] for v in (v100, v200, v400)] == [16, 32, 64]
    assert [v["viewport"]["line_height_px"] for v in (v100, v200, v400)] == [24, 48, 96]
    cols = [v["viewport"]["columns"] for v in (v100, v200, v400)]
    assert cols[0] > cols[1] > cols[2] >= 8, cols
    assert all(v["viewport"]["reflow"] is True and v["viewport"]["scroll"] is True for v in (v100, v200, v400))
    assert all(v["viewport"]["width_px"] == 360 and v["viewport"]["height_px"] == 640 for v in (v100, v200, v400))
    total_100 = sum(n["label_lines"] + n["description_lines"] for n in v100["nodes"])
    total_200 = sum(n["label_lines"] + n["description_lines"] for n in v200["nodes"])
    total_400 = sum(n["label_lines"] + n["description_lines"] for n in v400["nodes"])
    assert total_200 >= total_100 and total_400 > total_100
    for a, b in zip(v100["nodes"], v400["nodes"]):
        assert b["label_lines"] >= a["label_lines"] and b["description_lines"] >= a["description_lines"]
        assert b["label"] == a["label"] and b["shortcut"] == a["shortcut"] and b["state_text"] == a["state_text"]
    # high-contrast + zoom 200/400 同时成立：节点/动作/快捷键不丢
    for zoom in (200, 400):
        hc = ar.view(root, theme="high-contrast", zoom=zoom)
        _validate("nf-accessibility-route-view.schema.json", hc)
        assert hc["zoom"] == zoom and hc["theme"] == "high-contrast"
        assert [n["id"] for n in hc["nodes"]] == [n["id"] for n in route["nodes"]]
        assert [n["label"] for n in hc["nodes"]] == [n["label"] for n in route["nodes"]]
        assert hc["shortcuts"] == route["shortcuts"] and [a["action"] for a in hc["actions"]] == [a["action"] for a in v100["actions"]]
        assert hc["clipped"] is False and hc["palette"]["all_pass_aaa"] is True
        assert all(hc["preserved"].values())
    assert _state_bytes(root) == raw
    # CLI zoom 400 与坏 theme/zoom → NF-AR-001 exit2
    r = _proc("view", "--zoom", "400", "--theme", "high-contrast", root=root)
    env = r.envelope()
    assert env["exit"] == 0 and env["result"]["zoom"] == 400 and env["result"]["clipped"] is False
    _validate("nf-accessibility-route-view.schema.json", env["result"])
    for bad in (dict(zoom=300), dict(zoom=150), dict(zoom=0), dict(theme="sepia")):
        with pytest.raises(AppError) as ei:
            ar.view(root, **bad)
        assert ei.value.code == "NF-AR-001" and ei.value.exit == 2, bad
    r = _proc("view", "--zoom", "300", root=root)
    env = r.envelope()
    assert r.returncode == 2 and env["error"]["code"] == "NF-AR-001"
    r = _proc("view", "--theme", "sepia", root=root)
    env = r.envelope()
    assert r.returncode == 2 and env["error"]["code"] == "NF-AR-001"
    assert _state_bytes(root) == raw


# ====================================================================== T12
def test_t12_tamper_route_state_invalid_report_zero_write(tmp_path: Path) -> None:
    root = _fresh_start(tmp_path, "tamper")
    ar.run(root, "Enter", at=AT2)
    state_raw = _state_bytes(root)
    base = _fresh_route()
    _validate("nf-accessibility-route-verify.schema.json", ar.verify(root))
    # 未重签 route 篡改 → route_digest_mismatch
    bad = copy.deepcopy(base)
    bad["title"] = "被改标题"
    pbad = tmp_path / "bad_route_unsigned.json"
    _write_route(pbad, bad)
    with pytest.raises(AppError) as ei:
        ar.verify(root, route_file=str(pbad))
    assert ei.value.code == "NF-AR-003" and ei.value.exit == 3
    rep = ei.value.result
    _validate("nf-accessibility-route-verify.schema.json", rep)
    assert rep["state"] == "invalid" and rep["verified"] is False and rep["counts"]["invalid"] >= 1
    codes = [i["code"] for i in rep["issues"]]
    assert "route_digest_mismatch" in codes
    assert _state_bytes(root) == state_raw
    rr = _proc("verify", "--route", str(pbad), root=root)
    env = rr.envelope()
    assert rr.returncode == 3 and env["error"]["code"] == "NF-AR-003" and env["result"]["state"] == "invalid"
    _validate("nf-accessibility-route-verify.schema.json", env["result"])
    assert _state_bytes(root) == state_raw
    # 重签后语义仍不自洽的 route 篡改 → invalid
    cases = [
        ("landmark_main_removed", lambda r: r.__setitem__("landmarks", [x for x in r["landmarks"] if x["role"] != "main"]), "landmark_main_missing"),
        ("skip_target_bogus", lambda r: r["skip_links"][0].__setitem__("target", "lm_ghost"), "skip_target_missing"),
        ("node_label_empty", lambda r: _node(r, "n_title").__setitem__("label", ""), "node_label_invalid"),
        ("required_aria_hidden", lambda r: _node(r, "n_confirm").__setitem__("aria_hidden", True), "required_node_aria_hidden"),
        ("shortcut_removed", lambda r: r["shortcuts"].pop(2), "shortcut_unlisted"),
        ("step_key_bad", lambda r: r["steps"][0].__setitem__("key", "Tab"), "step_key_invalid"),
        ("step_next_bad", lambda r: r["steps"][1].__setitem__("next", "st_5"), "step_next_invalid"),
        ("step_announce_changed", lambda r: r["steps"][2].__setitem__("announce", "被改的播报"), "step_announce_mismatch"),
        ("duplicate_node_id", lambda r: r["nodes"].append(dict(_node(r, "n_qty"))), "node_duplicate_id"),
        ("focus_order_removed", lambda r: r["focus_order"].remove("n_help"), "focus_order_missing"),
        ("contrast_weak", lambda r: r["themes"]["default"].__setitem__("fg", "#cccccc"), "contrast_below_aa"),
    ]
    for name, mut, expected in cases:
        r = copy.deepcopy(base)
        mut(r)
        r.pop("route_digest", None)
        r["route_digest"] = digest(r)
        path = tmp_path / ("tamper_" + name + ".json")
        _write_route(path, r)
        with pytest.raises(AppError) as ei:
            ar.verify(root, route_file=str(path))
        assert ei.value.code == "NF-AR-003", name
        rep = ei.value.result
        _validate("nf-accessibility-route-verify.schema.json", rep)
        assert rep["state"] == "invalid" and rep["verified"] is False, name
        codes = [i["code"] for i in rep["issues"]]
        assert expected in codes, (name, codes)
        assert any(c["pass"] is False and c["issue_count"] >= 1 for c in rep["checks"]), name
        assert _state_bytes(root) == state_raw, name
    # state 篡改（重签后语义不自洽）→ invalid 报告、零写不修复
    def state_case(name, mut, expected):
        st = copy.deepcopy(_state_obj(root))
        mut(st)
        _resign_state(st)
        raw = _write_state(root, st)
        try:
            with pytest.raises(AppError) as ei:
                ar.verify(root)
            assert ei.value.code == "NF-AR-003", name
            rep = ei.value.result
            _validate("nf-accessibility-route-verify.schema.json", rep)
            assert rep["state"] == "invalid" and rep["verified"] is False, name
            codes = [i["code"] for i in rep["issues"]]
            assert expected in codes, (name, codes)
            assert _state_bytes(root) == raw, name
            if name == "state_current":
                with pytest.raises(AppError) as ei2:
                    ar.status(root)
                assert ei2.value.code == "NF-AR-003" and _state_bytes(root) == raw
            return rep
        finally:
            ar.state_path(root).write_bytes(state_raw)
    state_case("state_current", lambda st: st.__setitem__("current", "n_confirm"), "state_current_invalid")
    state_case("state_complete_flag", lambda st: (st.__setitem__("complete", True), st.__setitem__("completed_order", True)), "state_step_invalid")
    state_case("state_history_seq", lambda st: st["history"][0].__setitem__("seq", 99), "state_history_invalid")
    state_case("state_history_pop", lambda st: st["history"].pop(), "state_history_missing")
    state_case("state_history_chain", lambda st: st["history"][0].__setitem__("to_current", "n_form"), "state_history_invalid")
    state_case("state_pin_bad", lambda st: st.__setitem__("route_sha256", "zz"), "state_pin_invalid")
    state_case("state_extra_key", lambda st: st.__setitem__("extra", 1), "state_shape_invalid")
    # state_digest 不符（不重签）
    st = copy.deepcopy(_state_obj(root))
    st["current"] = "n_title"
    raw = _write_state(root, st)
    try:
        with pytest.raises(AppError) as ei:
            ar.verify(root)
        assert ei.value.code == "NF-AR-003"
        rep = ei.value.result
        _validate("nf-accessibility-route-verify.schema.json", rep)
        assert rep["state"] == "invalid" and "state_digest_mismatch" in [i["code"] for i in rep["issues"]]
        assert _state_bytes(root) == raw
        with pytest.raises(AppError) as ei:
            ar.press(root, "Enter")
        assert ei.value.code == "NF-AR-003" and _state_bytes(root) == raw
    finally:
        ar.state_path(root).write_bytes(state_raw)
    # 坏编码 / 截断 → invalid，零写不修复
    for name, raw_bad, expected in [
        ("bom", BOM + state_raw, "state_encoding_invalid"),
        ("crlf", state_raw.replace(NL, bytes([13, 10])), "state_encoding_invalid"),
        ("truncated", state_raw[:40], "state_parse_error"),
    ]:
        ar.state_path(root).write_bytes(raw_bad)
        try:
            with pytest.raises(AppError) as ei:
                ar.verify(root)
            assert ei.value.code == "NF-AR-003", name
            rep = ei.value.result
            _validate("nf-accessibility-route-verify.schema.json", rep)
            assert rep["state"] == "invalid" and expected in [i["code"] for i in rep["issues"]], name
            assert _state_bytes(root) == raw_bad
        finally:
            ar.state_path(root).write_bytes(state_raw)
    # 恢复原 state 后 verify current
    ver = ar.verify(root)
    assert ver["state"] == "current" and ver["verified"] is True and all(c["pass"] for c in ver["checks"])
    assert _state_bytes(root) == state_raw


# ====================================================================== T13
def test_t13_stale_order_route_drift_expect_digests(tmp_path: Path) -> None:
    root = _fresh_start(tmp_path, "stale")
    ar.run(root, "Enter", at=AT2)
    raw = _state_bytes(root)
    base_route = _fresh_route()
    base_order = _fresh_order()
    drifted = copy.deepcopy(base_route)
    drifted["title"] = drifted["title"] + "（合法重签漂移）"
    drifted.pop("route_digest", None)
    drifted["route_digest"] = digest(drifted)
    assert ar.validate_route(drifted) == []
    pr = tmp_path / "route_drifted.json"
    _write_route(pr, drifted)
    for name, call in [
        ("verify", lambda: ar.verify(root, route_file=str(pr))),
        ("status", lambda: ar.status(root, route_file=str(pr))),
        ("view", lambda: ar.view(root, route_file=str(pr))),
        ("start", lambda: ar.start(root, route_file=str(pr), at=AT3)),
        ("press", lambda: ar.press(root, "Enter", route_file=str(pr), at=AT3)),
    ]:
        with pytest.raises(AppError) as ei:
            call()
        assert ei.value.code == "NF-AR-004" and ei.value.exit == 3, name
        assert _state_bytes(root) == raw, name
    with pytest.raises(AppError) as ei:
        ar.verify(root, route_file=str(pr))
    rep = ei.value.result
    _validate("nf-accessibility-route-verify.schema.json", rep)
    assert rep["state"] == "stale" and rep["verified"] is False
    assert rep["counts"]["invalid"] == 0 and rep["counts"]["stale"] >= 2
    codes = [i["code"] for i in rep["issues"]]
    assert "route_drift" in codes and "route_source_drift" in codes
    assert all(i["kind"] == "stale" for i in rep["issues"])
    checks = {c["name"]: c for c in rep["checks"]}
    assert checks["pins"]["pass"] is False and checks["pins"]["issue_count"] >= 2
    assert _state_bytes(root) == raw
    # 原 route 恢复后 current
    assert ar.verify(root)["state"] == "current"
    assert ar.status(root)["state_digest"] == _state_obj(root)["state_digest"]
    # 用漂移 route init 的 root 再访问原 route → stale（pin 不同）
    root2 = tmp_path / "stale2"
    ar.init(root2, at=AT0, route_file=str(pr))
    assert ar.start(root2, at=AT1, route_file=str(pr))["action"] == "started"
    raw2 = _state_bytes(root2)
    with pytest.raises(AppError) as ei:
        ar.verify(root2)
    assert ei.value.code == "NF-AR-004" and ei.value.result["state"] == "stale"
    codes2 = [i["code"] for i in ei.value.result["issues"]]
    assert "route_drift" in codes2 and "route_source_drift" in codes2
    assert ei.value.result["counts"]["invalid"] == 0 and _state_bytes(root2) == raw2
    # order 漂移（合法 JSON 内容改 title）→ stale
    drift_order = copy.deepcopy(base_order)
    drift_order["title"] = drift_order["title"] + "（订单漂移）"
    po = tmp_path / "order_drifted.json"
    po.write_bytes((json.dumps(drift_order, ensure_ascii=False, indent=2) + chr(10)).encode("utf-8"))
    with pytest.raises(AppError) as ei:
        ar.verify(root, order_file=str(po))
    assert ei.value.code == "NF-AR-004" and ei.value.exit == 3
    rep = ei.value.result
    _validate("nf-accessibility-route-verify.schema.json", rep)
    assert rep["state"] == "stale" and rep["counts"]["invalid"] == 0 and rep["verified"] is False
    codes = [i["code"] for i in rep["issues"]]
    assert "order_digest_drift" in codes and "order_pin_drift" in codes and "order_source_drift" in codes
    assert _state_bytes(root) == raw
    with pytest.raises(AppError) as ei:
        ar.status(root, order_file=str(po))
    assert ei.value.code == "NF-AR-004" and _state_bytes(root) == raw
    with pytest.raises(AppError) as ei:
        ar.press(root, "Enter", order_file=str(po), at=AT3)
    assert ei.value.code == "NF-AR-004" and _state_bytes(root) == raw
    assert ar.verify(root)["state"] == "current"
    # init 时 route 引用与 order 不符 → stale 且不写 state
    root3 = tmp_path / "stale3"
    with pytest.raises(AppError) as ei:
        ar.init(root3, at=AT0, order_file=str(po))
    assert ei.value.code == "NF-AR-004" and not ar.state_path(root3).exists()
    # --expect-digest 过期 → stale 零写
    st0 = ar.status(root)
    sd = st0["state_digest"]
    for name, call in [
        ("press", lambda: ar.press(root, "Enter", at=AT3, expect_digest=ZERO)),
        ("run", lambda: ar.run(root, "Enter", at=AT3, expect_digest=ZERO)),
        ("status", lambda: ar.status(root, expect_digest=ZERO)),
        ("view", lambda: ar.view(root, expect_digest=ZERO)),
    ]:
        with pytest.raises(AppError) as ei:
            call()
        assert ei.value.code == "NF-AR-004" and ei.value.exit == 3, name
        assert _state_bytes(root) == raw, name
    p1 = ar.press(root, "Enter", at=AT3, expect_digest=sd)
    _validate("nf-accessibility-route-press.schema.json", p1)
    assert p1["action"] == "step_advanced" and p1["step"] == "st_3" and p1["state_digest"] != sd
    raw_after = _state_bytes(root)
    with pytest.raises(AppError) as ei:
        ar.press(root, "Enter", at=AT4, expect_digest=sd)
    assert ei.value.code == "NF-AR-004" and _state_bytes(root) == raw_after
    # verify --expect-digest 过期 → stale 报告（invalid=0），正确 digest 通过
    ver = ar.verify(root)
    good = ver["verify_digest"]
    with pytest.raises(AppError) as ei:
        ar.verify(root, expect_digest=ZERO)
    rep = ei.value.result
    _validate("nf-accessibility-route-verify.schema.json", rep)
    assert rep["state"] == "stale" and rep["counts"]["invalid"] == 0 and rep["verified"] is False
    assert "expected_digest_mismatch" in [i["code"] for i in rep["issues"]]
    assert all(i["kind"] == "stale" for i in rep["issues"])
    assert ar.verify(root, expect_digest=good)["state"] == "current"
    with pytest.raises(AppError) as ei:
        ar.start(root, expect_digest=ZERO)
    assert ei.value.code == "NF-AR-004" and _state_bytes(root) == raw_after
    # 坏 expect 格式 → NF-AR-001 exit2 零写
    with pytest.raises(AppError) as ei:
        ar.press(root, "Enter", expect_digest="xyz")
    assert ei.value.code == "NF-AR-001" and ei.value.exit == 2 and _state_bytes(root) == raw_after
    rr = _proc("press", "--key", "Enter", "--expect-digest", "xyz", root=root)
    env = rr.envelope()
    assert rr.returncode == 2 and env["error"]["code"] == "NF-AR-001" and _state_bytes(root) == raw_after
    # 未 start root 的过期 expect → 004 零写
    root4 = _fresh_init(tmp_path, "stale4")
    raw4 = _state_bytes(root4)
    with pytest.raises(AppError) as ei:
        ar.start(root4, at=AT1, expect_digest=ZERO)
    assert ei.value.code == "NF-AR-004" and _state_bytes(root4) == raw4 and _state_obj(root4)["started"] is False
    # status / view 的正常 expect 可用
    v = ar.view(root)
    assert ar.view(root, expect_digest=v["view_digest"])["view_digest"] == v["view_digest"]
    st = ar.status(root)
    assert ar.status(root, expect_digest=st["status_digest"])["status_digest"] == st["status_digest"]


# ====================================================================== T14
def test_t14_cli_human_performance_hygiene_regression_exactly_14(tmp_path: Path) -> None:
    # 未初始化：需要 state 的命令 → NF-AR-002 exit3，不创建 root；只读目录命令不需要 state
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    missing = tmp_path / "missing-root"
    for cmd, extra in [("start", []), ("press", ["--key", "Enter"]), ("run", ["--keys", "Enter"]),
                       ("status", []), ("view", []), ("verify", [])]:
        r = _proc(cmd, *extra, root=missing)
        env = r.envelope()
        assert r.returncode == 3 and env["error"]["code"] == "NF-AR-002", cmd
        assert env["result"] is None
        assert not missing.exists(), cmd
    for cmd in ("show", "landmarks", "shortcuts"):
        r = _proc(cmd)
        env = r.envelope()
        assert env["exit"] == 0, cmd
        _validate("nf-accessibility-route-" + cmd + ".schema.json", env["result"])
        assert not missing.exists()
    # CLI init（幂等 already）/ start（幂等 already）/ 已开始 init 不覆盖
    root = tmp_path / "cli"
    r = _proc("init", "--at", AT0, root=root)
    env = r.envelope()
    _validate("nf-accessibility-route-init.schema.json", env["result"])
    assert env["result"]["action"] == "init" and env["result"]["written"] is True
    raw0 = _state_bytes(root)
    r = _proc("init", "--at", AT9, root=root)
    env = r.envelope()
    assert env["result"]["action"] == "already" and env["result"]["already"] is True
    assert env["result"]["written"] is False and _state_bytes(root) == raw0
    r = _proc("start", "--at", AT1, root=root)
    env = r.envelope()
    _validate("nf-accessibility-route-start.schema.json", env["result"])
    assert env["result"]["action"] == "started" and env["result"]["current"] == "n_title"
    r = _proc("start", "--at", AT2, root=root)
    env = r.envelope()
    assert env["result"]["action"] == "already" and env["result"]["written"] is False
    raw1 = _state_bytes(root)
    r = _proc("init", "--at", AT2, root=root)
    env = r.envelope()
    assert r.returncode == 1 and env["error"]["code"] == "NF-AR-005" and env["result"] is None
    assert _state_bytes(root) == raw1
    # CLI press / run 坏键；human 输出
    r = _proc("press", "--key", "Enter", "--at", AT2, root=root)
    env = r.envelope()
    _validate("nf-accessibility-route-press.schema.json", env["result"])
    assert env["result"]["action"] == "step_advanced" and env["result"]["current"] == "n_qty"
    raw2 = _state_bytes(root)
    r = _proc("press", "--key", "Click", "--at", AT3, root=root)
    env = r.envelope()
    assert r.returncode == 1 and env["error"]["code"] == "NF-AR-005"
    _validate("nf-accessibility-route-press.schema.json", env["result"])
    assert env["result"]["action"] == "rejected" and env["result"]["changed"] is False
    assert _state_bytes(root) == raw2
    r = _proc("run", "--keys", "Enter,Click", "--at", AT3, root=root)
    env = r.envelope()
    assert r.returncode == 1 and env["error"]["code"] == "NF-AR-005"
    _validate("nf-accessibility-route-run.schema.json", env["result"])
    assert env["result"]["action"] == "rejected" and env["result"]["written"] is False
    assert _state_bytes(root) == raw2
    h = _run_raw(["a11y-route", "show"])
    assert h.returncode == 0 and "a11y-route show" in h.stdout and "focus_order=" in h.stdout and "n_confirm" in h.stdout
    h = _run_raw(["a11y-route", "landmarks"])
    assert h.returncode == 0 and "role=main" in h.stdout and "skip_main" in h.stdout and "跳到生产单主内容" in h.stdout
    h = _run_raw(["a11y-route", "shortcuts"])
    assert h.returncode == 0 and "Alt+P" in h.stdout and "covered=true" in h.stdout and "n_preview" in h.stdout
    h = _run_raw(["a11y-route", "status", "--root", str(root)])
    assert h.returncode == 0 and "status=active" in h.stdout and "读屏播报" in h.stdout and "next_key=Enter" in h.stdout
    h = _run_raw(["a11y-route", "press", "--key", "Enter", "--at", AT3, "--root", str(root)])
    assert h.returncode == 0 and "读屏播报" in h.stdout and "press_digest:" in h.stdout and "action=step_advanced" in h.stdout
    h = _run_raw(["a11y-route", "view", "--theme", "high-contrast", "--zoom", "200", "--root", str(root)])
    assert h.returncode == 0 and "theme=high-contrast" in h.stdout and "zoom=200%" in h.stdout and "ratio=" in h.stdout
    h = _run_raw(["a11y-route", "verify", "--root", str(root)])
    assert h.returncode == 0 and "state=current" in h.stdout and "verified=true" in h.stdout
    # CLI run 完成一单
    r = _proc("run", "--keys", "Enter,Alt+P,Enter", "--at", AT4, root=root)
    env = r.envelope()
    _validate("nf-accessibility-route-run.schema.json", env["result"])
    assert env["result"]["completed_order"] is True and env["result"]["completed_now"] is True
    r = _proc("status", root=root)
    env = r.envelope()
    _validate("nf-accessibility-route-status.schema.json", env["result"])
    assert env["result"]["status"] == "complete" and env["result"]["completed_order"] is True
    r = _proc("view", "--theme", "high-contrast", "--zoom", "400", root=root)
    env = r.envelope()
    _validate("nf-accessibility-route-view.schema.json", env["result"])
    assert env["result"]["palette"]["all_pass_aaa"] is True and env["result"]["clipped"] is False
    r = _proc("verify", root=root)
    env = r.envelope()
    _validate("nf-accessibility-route-verify.schema.json", env["result"])
    assert env["result"]["state"] == "current" and all(c["pass"] for c in env["result"]["checks"])
    h = _run_raw(["a11y-route", "run", "--keys", "Enter", "--at", AT5, "--root", str(root)])
    assert h.returncode == 0 and "completed_order=true" in h.stdout and "advanced=0" in h.stdout
    # 参数位置：--json / --route / --order / --root 可在子命令前后；help
    r = _run_raw(["a11y-route", "--json", "show"])
    assert r.envelope()["exit"] == 0
    r = _run_raw(["--json", "a11y-route", "--route", str(FX / "route.json"), "show"])
    assert r.envelope()["exit"] == 0
    r = _run_raw(["--json", "a11y-route", "--order", str(FX / "order.json"), "landmarks"])
    assert r.envelope()["exit"] == 0
    r = _proc("shortcuts", "--route", str(FX / "route.json"))
    assert r.envelope()["exit"] == 0
    r = _run_raw(["--json", "a11y-route", "--root", str(root), "status"])
    assert r.envelope()["exit"] == 0
    h = _run_raw(["a11y-route", "--help"])
    assert h.returncode == 0 and all(x in h.stdout for x in ["init", "show", "landmarks", "shortcuts", "start", "press", "run", "status", "view", "verify"])
    h = _run_raw(["a11y-route", "press", "--help"])
    assert h.returncode == 0 and "--key" in h.stdout
    # 坏参数 → NF-AR-001 exit2
    badroot = tmp_path / "badargs"
    for cmd, args in [("init", ["--at", "bad-time"]), ("view", ["--zoom", "300"]), ("view", ["--theme", "sepia"]),
                      ("run", ["--keys", ""])]:
        r = _proc(cmd, *args, root=badroot)
        env = r.envelope()
        assert r.returncode == 2 and env["error"]["code"] == "NF-AR-001", (cmd, args)
        assert not badroot.exists(), (cmd, args)
    r = _proc("press", "--key", "Enter", "--expect-digest", "xyz", root=root)
    env = r.envelope()
    assert r.returncode == 2 and env["error"]["code"] == "NF-AR-001"
    # parser 回归：可重复构建、旧命令仍在、a11y-route 子命令/选项齐
    p1 = nf_cli.build_parser()
    p2 = nf_cli.build_parser()
    top = [a for a in p1._actions if isinstance(a, argparse._SubParsersAction)][0]
    top2 = [a for a in p2._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert set(top.choices) == set(top2.choices)
    for old in ["import", "map", "order", "drag-drop", "context-action-bar", "inline-help", "undo-tree",
                "session-snapshot", "work-mode"]:
        assert old in top.choices
    asub = [a for a in top.choices["a11y-route"]._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert set(asub.choices) == {"init", "show", "landmarks", "shortcuts", "start", "press", "run", "status", "view", "verify"}
    for name in sorted(asub.choices):
        assert {"--root", "--route", "--order", "--json"} <= _leaf_options(asub.choices[name]), name
    # 性能：25 次 press+status+view(high-contrast 400)+verify，不 sleep/不重试
    perf = tmp_path / "perf"
    ar.init(perf, at=AT0)
    ar.start(perf, at=AT9)
    t0 = time.monotonic()
    for i in range(25):
        p = ar.press(perf, "Tab" if i % 2 == 0 else "Shift+Tab", at="2026-12-20T00:11:%02dZ" % i)
        assert p["action"] == "focus_moved" and p["advanced"] is False
        s = ar.status(perf)
        v = ar.view(perf, theme="high-contrast", zoom=400)
        ver = ar.verify(perf)
        assert s["history_count"] == i + 1 and v["clipped"] is False and ver["state"] == "current"
    elapsed = time.monotonic() - t0
    perf_results.append(perf_gate.check_samples("v7_76_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert ar.status(perf)["history_count"] == 25
    # hygiene：新文本 LF 无 BOM（app/tests/test_text_hygiene.py 未经事后转换即绿）
    files = [MODULE, CMD_MODULE, CLI_FILE, TEST_FILE, CODES_FILE, CLI_DOC, PLAN_DOC,
             FX / "route.json", FX / "order.json", FX / "examples.json"] + [SCHEMA_ROOT / n for n in SCHEMA_NAMES]
    for path in files:
        raw = path.read_bytes()
        assert not raw.startswith(BOM), path
        assert bytes([13]) not in raw, path
        raw.decode("utf-8")
    for folder in (FX, SCHEMA_ROOT, CLI_DIR / "nf_app", CLI_DIR / "nf_app" / "commands"):
        names = [p.name for p in folder.iterdir() if p.is_file()]
        assert not [n for n in names if n.endswith(".tmp") or ".tmp." in n or n.startswith("~$")], folder
    assert sorted(p.name for p in FX.iterdir()) == ["examples.json", "order.json", "route.json"]
    assert sorted(p.name for p in SCHEMA_ROOT.iterdir()) == sorted(SCHEMA_NAMES)
    # 恰好 14 道
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(names) == 14 and names == EXPECTED_TESTS
    perf_gate.enforce(perf_results)
