"""V7-72 就地帮助（nf-inline-help/1）e2e（14 道）。

T01 9 份 closed schema / NF-IHL-001..006 / 7 子命令 / 纯 Python AST / docs §134 / plan §10 / 恰好 14 道 / 无睡眠；
T02 fixtures LF 磁盘字节摘要 + bindings_digest + examples 期望摘要 + verify/list 当前；
T03 对象上下文：title/schema、what/parser help、next_steps、sources、help_digest、非手写；
T04 错误码上下文：message/fix/错误源 + 未绑定错误码无示例不编；topic/auto 上下文；
T05 sources 逐条真实文件/parser meta/row digest 校验；
T06 所有 example 真实 parser 可解析且只读白名单；未登记 topic/error not_found 不编造；无示例明说；
T07 do 一键执行只读示例：命令/exit/result 摘要/digest 与真实结果一致，root 零写入；
T08 do 安全白名单：写命令/坏选项/路径不符 tamper 拒绝且不执行；执行失败 NF-IHL-005；
T09 disable 持久：新进程 hint 隐藏 exit0 不报错、do 不执行、enable 恢复、already 幂等；
T10 settings 未知键/损坏/篡改/BOM/非布尔/坏时间/目录 → NF-IHL-003 不覆盖；
T11 bindings/source digest/example tamper → invalid 003；源摘要不符 → stale 004；do 不执行；
T12 源漂移：parser 命令缺失/help 变化 → stale；error_codes message/fix 变化 → stale；verify --help-file stale；
T13 verify --help-file 篡改/重签/源摘要/expect-digest/TARGET/互斥；
T14 性能 + 新文本 LF/无 BOM hygiene + 无临时残留 + 回归子命令仍在 + 恰好 14 道。
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import io
import json
import re
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

import sys

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import inline_help as ih  # noqa: E402
from nf_app.canonical import digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "inline_help"
SCHEMA_ROOT = SCHEMA_DIR / "inline_help"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-72_INLINE_CONTEXTUAL_HELP_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "inline_help.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "inline_help_cmd.py"
CLI_FILE = CLI_DIR / "nf_app" / "cli.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
AT1 = "2026-12-19T10:00:00Z"
AT2 = "2026-12-19T11:30:00Z"
ROWS = {c["code"]: c for c in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}


def _v(name: str) -> Draft202012Validator:
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8")))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    _v(name).validate(value)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:600])
    return env["result"]


def _fail(res, code: str, exit_code: int) -> object:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == exit_code, (code, env, res.stderr[:600])
    assert env["error"]["code"] == code, env["error"]
    assert env["error"]["message"] and env["error"]["fix"], env["error"]
    return env["result"]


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


_CACHED_PARSER = None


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


def _ih(*args: str, root: Path | None = None):
    argv = ["--json", "inline-help", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return _run_argv(argv)


def _proc(*args: str, root: Path | None = None):
    argv = ["--json", "inline-help", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return run_cli(*argv)


def _binding_doc() -> dict:
    return json.loads((FX / "bindings.json").read_text(encoding="utf-8"))


def _resign(doc: dict) -> dict:
    doc["bindings_digest"] = digest({"schema": doc["schema"], "topics": doc["topics"], "errors": doc["errors"]})
    return doc


def _write_bindings(tmp_path: Path, name: str, doc: dict, *, resign: bool = True) -> Path:
    if resign:
        _resign(doc)
    p = tmp_path / name
    p.write_bytes((json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return p


def _variant(tmp_path: Path, name: str, mutate, *, resign: bool = True) -> Path:
    doc = copy.deepcopy(_binding_doc())
    mutate(doc)
    return _write_bindings(tmp_path, name + ".json", doc, resign=resign)


def _help_json(rec: dict) -> bytes:
    return (json.dumps(rec, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _walk_closed(node, bad: list) -> None:
    if isinstance(node, dict):
        if node.get("type") == "object" and "properties" in node and node.get("additionalProperties") is not False:
            bad.append(node.get("title") or sorted(node.get("properties", {}))[:3])
        for v in node.values():
            _walk_closed(v, bad)
    elif isinstance(node, list):
        for v in node:
            _walk_closed(v, bad)


# ---------------------------------------------------------------- T01
def test_t01_schema_errors_cli_docs_plan_14() -> None:
    names = sorted(p.name for p in SCHEMA_ROOT.glob("*.schema.json"))
    assert len(names) == 9, names
    for name in names:
        doc = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(doc)
        assert doc.get("additionalProperties") is False, name
        bad: list = []
        _walk_closed(doc, bad)
        assert not bad, (name, bad)
    exits = {"NF-IHL-001": 2, "NF-IHL-002": 3, "NF-IHL-003": 3, "NF-IHL-004": 3, "NF-IHL-005": 1, "NF-IHL-006": 1}
    for code, exit_code in exits.items():
        row = ROWS[code]
        assert row["exit"] == exit_code and row["severity"] == "error" and row["message"] and row["fix"], code
    parser = nf_cli.build_parser()
    action = ih._find_action(parser, ["inline-help"])
    assert action is not None
    sub = next(a for a in action._actions if isinstance(a, argparse._SubParsersAction))
    assert set(sub.choices) == {"hint", "do", "enable", "disable", "show", "list", "verify"}
    # 纯 Python：模块 AST 不含网络/桌面/GUI/Rust 绑定依赖
    forbidden = {"requests", "urllib", "socket", "http", "httpx", "openai", "anthropic", "mcp", "PySide6", "tkinter", "websockets", "aiohttp"}
    for py in (MODULE, CMD_MODULE):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert not (imported & forbidden), (py.name, imported & forbidden)
    docs = CLI_DOC.read_text(encoding="utf-8")
    assert "## 134. `nf inline-help`" in docs
    for token in ("hint|show", "do", "enable|disable", "verify", "nf-inline-help/1", "not_found", "NF-IHL-001"):
        assert token in docs.split("## 134.", 1)[1][:4000], token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "V7-72" in plan
    src = TEST_FILE.read_text(encoding="utf-8")
    assert len(re.findall(r"^def test_t\d+_\w+\(", src, re.M)) == 14
    for bad in (".sl" + "eep(", "tena" + "city", "time" + "out="):
        assert bad not in src, bad


# ---------------------------------------------------------------- T02
def test_t02_fixture_lf_digests_and_current() -> None:
    bindings_raw = (FX / "bindings.json").read_bytes()
    assert not bindings_raw.startswith(BOM) and b"\r\n" not in bindings_raw
    bindings = loads_strict(bindings_raw)
    _validate("nf-inline-help-bindings.schema.json", bindings)
    assert bindings["bindings_digest"] == digest({"schema": bindings["schema"], "topics": bindings["topics"], "errors": bindings["errors"]})
    ex_raw = (FX / "examples.json").read_bytes()
    assert not ex_raw.startswith(BOM) and b"\r\n" not in ex_raw and ex_raw.endswith(b"\n")
    ex = loads_strict(ex_raw)
    assert ex["schema"] == "nf-inline-help-examples/1"
    assert ex["bindings_sha256"] == sha256_hex(bindings_raw)
    assert ex["bindings_digest"] == bindings["bindings_digest"]
    for item in ex["help"]:
        rec = ih.build_help(item["context"]["kind"], item["context"]["key"], repo=REPO)
        _validate("nf-inline-help.schema.json", rec)
        assert rec["help_digest"] == item["help_digest"], item["context"]
    assert ih.list_view(repo=REPO)["list_digest"] == ex["list_digest"]
    assert ih.verify(repo=REPO)["verify_digest"] == ex["verify_digest"]
    root = REPO / "app" / "tests" / "_not_a_real_root_should_not_exist"
    rep = _ok(_ih("verify", root=root))
    _validate("nf-inline-help-verify.schema.json", rep)
    assert rep["state"] == "current" and rep["verified"] is True and rep["counts"]["invalid"] == 0 and rep["counts"]["stale"] == 0
    lst = _ok(_ih("list", root=root))
    _validate("nf-inline-help-list.schema.json", lst)
    assert lst["enabled"] is True and lst["count"] == len(bindings["topics"]) and all(t["state"] == "current" and t["example_available"] for t in lst["topics"])
    assert all(e["state"] == "current" and e["example_available"] for e in lst["errors"])


# ---------------------------------------------------------------- T03
def test_t03_object_context_data_derived() -> None:
    parser = nf_cli.build_parser()
    action = ih._find_action(parser, ["window-object"])
    assert action is not None
    expected_help = str(getattr(action, "description", None) or getattr(action, "help", None) or "")
    schema_doc = json.loads((REPO / "app" / "schema" / "window_object" / "nf-window-object.schema.json").read_text(encoding="utf-8"))
    rec = ih.build_help("object", "window-object", repo=REPO)
    _validate("nf-inline-help.schema.json", rec)
    assert rec["context"] == {"kind": "object", "key": "window-object"}
    assert rec["title"] == schema_doc["title"]
    assert rec["what"] == expected_help.strip()
    assert len(rec["what"]) > 40 and len(rec["next_steps"]) >= 1
    assert any("window-object --help" in s for s in rec["next_steps"])
    assert any("inline-help do --object window-object" in s for s in rec["next_steps"])
    assert rec["example_command"] == "nf --json window-object list" and rec["example_argv"] == ["--json", "window-object", "list"]
    assert rec["example_available"] is True and rec["enabled"] is True and rec["hidden"] is False
    assert {s["type"] for s in rec["sources"]} == {"bindings", "parser", "schema", "error_codes"}
    assert rec["help_digest"] == digest({k: v for k, v in rec.items() if k != "help_digest"})
    # 不是把帮助文案写死在模块里：模块源码不含 parser help 的正文片段
    mod_src = MODULE.read_text(encoding="utf-8")
    assert "多窗口冲突锁" not in mod_src and "stale-base 提交冲突" not in mod_src
    # CLI 路径一致
    cli_rec = _ok(_ih("hint", "--object", "window-object", root=REPO / "app" / "tests" / "_no_root_t03"))
    assert cli_rec == rec
    show_rec = _ok(_ih("show", "--object", "window-object", root=REPO / "app" / "tests" / "_no_root_t03"))
    assert show_rec == rec
    # 其它 object 绑定同源
    for topic, schema_rel in (("side-by-side", "side_by_side/nf-side-by-side-view.schema.json"), ("workspace-layout", "workspace_layout/nf-workspace-layout.schema.json"), ("permission", "permission/nf-permission-request.schema.json")):
        other = ih.build_help("object", topic, repo=REPO)
        _validate("nf-inline-help.schema.json", other)
        assert other["title"] == json.loads((SCHEMA_DIR / schema_rel).read_text(encoding="utf-8"))["title"]
        assert other["what"] and other["example_available"] is True


# ---------------------------------------------------------------- T04
def test_t04_error_context_and_topic_auto() -> None:
    parser = nf_cli.build_parser()
    row = ROWS["NF-WOB-006"]
    rec = ih.build_help("error", "NF-WOB-006", repo=REPO)
    _validate("nf-inline-help.schema.json", rec)
    assert rec["context"] == {"kind": "error", "key": "NF-WOB-006"}
    assert rec["title"].startswith("NF-WOB-006")
    assert rec["what"] == row["message"] and rec["next_steps"][0] == row["fix"]
    assert rec["example_command"] == "nf --json window-object conflicts" and rec["example_available"] is True
    ns = parser.parse_args(rec["example_argv"])
    assert ns.command == "window-object" and ns.window_object_cmd == "conflicts"
    idx = next(i for i, r in enumerate(loads_strict(CODES_FILE.read_bytes())["codes"]) if r["code"] == "NF-WOB-006")
    src = next(s for s in rec["sources"] if s["type"] == "error_codes" and s["pointer"] == f"/codes/{idx}")
    assert src["path"] == "app/schema/error_codes.json" and src["digest"] == digest(row)
    assert rec["help_digest"] == digest({k: v for k, v in rec.items() if k != "help_digest"})
    # 未绑定示例的已登记错误码：help 来自 message/fix，但示例明说没有、不编命令
    unbound_row = ROWS["NF-A11Y-001"]
    un = ih.build_help("error", "NF-A11Y-001", repo=REPO)
    _validate("nf-inline-help.schema.json", un)
    assert un["what"] == unbound_row["message"] and un["next_steps"][0] == unbound_row["fix"]
    assert un["example_command"] is None and un["example_argv"] == [] and un["example_available"] is False
    assert [s["type"] for s in un["sources"]] == ["error_codes"]
    assert any("无 example" in s or "没有" in s for s in un["next_steps"])
    # topic 上下文（kind=topic）与 auto 位置参数
    topic_rec = ih.build_help("topic", "inline-help", repo=REPO)
    _validate("nf-inline-help.schema.json", topic_rec)
    assert topic_rec["context"] == {"kind": "topic", "key": "inline-help"}
    assert topic_rec["title"] == json.loads((SCHEMA_ROOT / "nf-inline-help.schema.json").read_text(encoding="utf-8"))["title"]
    assert {s["type"] for s in topic_rec["sources"]} == {"bindings", "parser", "schema", "error_codes"}
    assert ih.hint("auto", "window-object", root=REPO / "app" / "tests" / "_no_root_t04", repo=REPO)["context"] == {"kind": "object", "key": "window-object"}
    assert ih.hint("auto", "NF-WOB-006", root=REPO / "app" / "tests" / "_no_root_t04", repo=REPO)["context"] == {"kind": "error", "key": "NF-WOB-006"}
    pos = _ok(_ih("hint", "window-object", root=REPO / "app" / "tests" / "_no_root_t04"))
    assert pos["context"] == {"kind": "object", "key": "window-object"}
    default = _ok(_ih("hint", root=REPO / "app" / "tests" / "_no_root_t04"))
    assert default["context"] == {"kind": "topic", "key": "inline-help"}


# ---------------------------------------------------------------- T05
def test_t05_sources_match_real_files_and_parser() -> None:
    bindings = _binding_doc()
    parser = nf_cli.build_parser()
    rec = ih.build_help("object", "window-object", repo=REPO)
    topic = next(t for t in bindings["topics"] if t["topic"] == "window-object")
    for s in rec["sources"]:
        _validate("nf-inline-help.schema.json", {"schema": "nf-inline-help/1", "context": rec["context"], "title": rec["title"], "what": rec["what"], "next_steps": rec["next_steps"], "example_command": rec["example_command"], "example_argv": rec["example_argv"], "example_available": rec["example_available"], "enabled": True, "hidden": False, "sources": [s], "help_digest": rec["help_digest"]})
        if s["type"] == "bindings":
            assert s["path"] == "app/fixtures/inline_help/bindings.json" and s["pointer"] == "/topics/0"
            assert s["digest"] == digest(topic)
        elif s["type"] == "parser":
            assert s["path"] == "app/cli/nf_app/cli.py" and s["pointer"] == "/subcommands/window-object"
            action = ih._find_action(parser, ["window-object"])
            assert s["digest"] == digest(ih._meta_of_action(action)) == topic["parser_digest"]
        elif s["type"] == "schema":
            raw = (REPO / topic["schema_path"]).read_bytes()
            assert s["path"] == topic["schema_path"] and s["pointer"] == ""
            assert s["digest"] == sha256_hex(raw) == topic["schema_digest"]
        elif s["type"] == "error_codes":
            assert s["path"] == "app/schema/error_codes.json"
            idx = int(s["pointer"].rsplit("/", 1)[1])
            row = loads_strict(CODES_FILE.read_bytes())["codes"][idx]
            assert s["digest"] == digest(row) == topic["error_digests"][row["code"]]
    assert len([s for s in rec["sources"] if s["type"] == "error_codes"]) == len(topic["error_codes"])
    assert len({(s["type"], s["path"], s["pointer"], s["digest"]) for s in rec["sources"]}) == len(rec["sources"])
    # error 上下文同样带可用源
    erec = ih.build_help("error", "NF-WOB-006", repo=REPO)
    assert {"error_codes", "parser", "schema", "bindings"} <= {s["type"] for s in erec["sources"]}
    assert erec["sources"] == sorted(erec["sources"], key=lambda s: (s["type"], s["path"], s["pointer"], s["digest"]))


# ---------------------------------------------------------------- T06
def test_t06_examples_parse_and_not_found_no_fake(tmp_path: Path) -> None:
    parser = nf_cli.build_parser()
    bindings = _binding_doc()
    for t in bindings["topics"]:
        assert tuple(t["example_command_path"]) in ih.SAFE_READONLY
        ns = ih._parse_example(parser, t["example_argv"], t["example_command_path"])
        assert getattr(ns, "command") == t["example_command_path"][0]
        assert ih._find_action(parser, t["example_command_path"]) is not None
    for eb in bindings["errors"]:
        assert tuple(eb["example_command_path"]) in ih.SAFE_READONLY
        ih._parse_example(parser, eb["example_argv"], eb["example_command_path"])
    root = tmp_path / "root"
    cases = [
        (["--topic", "no-such-topic"], "topic", "no-such-topic", ["topics"]),
        (["--object", "no-such-object"], "object", "no-such-object", ["topics"]),
        (["--object", "inline-help"], "object", "inline-help", ["topics"]),
        (["--topic", "window-object"], "topic", "window-object", ["topics"]),
        (["--error", "NF-NOPE-999"], "error", "NF-NOPE-999", ["error_codes"]),
        (["no-such-positional"], "topic", "no-such-positional", ["topics"]),
    ]
    for flags, kind, key, searched in cases:
        res = _ih("hint", *flags, root=root)
        payload = _fail(res, "NF-IHL-002", 3)
        _validate("nf-inline-help-not-found.schema.json", payload)
        assert payload["state"] == "not_found" and payload["found"] is False
        assert payload["context"] == {"kind": kind, "key": key} and payload["searched"] == searched
        assert "不编造" in payload["message"]
        assert payload["not_found_digest"] == digest({k: v for k, v in payload.items() if k != "not_found_digest"})
        assert not root.exists()
    # 已登记但未绑定示例的错误码：hint 正常（无示例），do 明说 no_example 不执行
    hint = _ok(_ih("hint", "--error", "NF-A11Y-001", root=root))
    assert hint["example_available"] is False and hint["example_command"] is None
    res = _ih("do", "--error", "NF-A11Y-001", root=root)
    payload = _fail(res, "NF-IHL-006", 1)
    _validate("nf-inline-help-do.schema.json", payload)
    assert payload["executed"] is False and payload["reason"] == "no_example" and payload["enabled"] is True and payload["hidden"] is False
    assert payload["example_command"] is None and payload["example_argv"] == [] and payload["executed_argv"] == [] and payload["exit_code"] is None
    assert payload["context"] == {"kind": "error", "key": "NF-A11Y-001"} and payload["title"] == hint["title"]
    assert not root.exists()


# ---------------------------------------------------------------- T07
def test_t07_do_readonly_one_click_result(tmp_path: Path) -> None:
    root = tmp_path / "root"
    rec = _ok(_ih("do", "--object", "window-object", root=root))
    _validate("nf-inline-help-do.schema.json", rec)
    assert rec["executed"] is True and rec["ok"] is True and rec["exit_code"] == 0 and rec["reason"] == "ok"
    assert rec["enabled"] is True and rec["hidden"] is False
    hint = ih.build_help("object", "window-object", repo=REPO)
    assert rec["context"] == hint["context"] and rec["title"] == hint["title"]
    assert rec["example_command"] == hint["example_command"] and rec["example_argv"] == hint["example_argv"]
    assert rec["executed_argv"] == hint["example_argv"] + ["--root", str(root)]
    assert rec["do_digest"] == digest({k: v for k, v in rec.items() if k != "do_digest"})
    summary = rec["result_summary"]
    assert summary["schema"] == "nf-window-object-list/1" and summary["kind"] == "object" and "objects" in summary["keys"]
    # 与真实独立执行同一只读命令的 result 摘要一致
    live = _ok(run_cli("--json", "window-object", "list", "--root", str(root)))
    assert digest(live) == rec["result_digest"] == summary["digest"]
    assert len(rec["stdout_digest"]) == 64 and not root.exists()
    # 错误码绑定示例：window-object conflicts 同样只读
    rec2 = _ok(_ih("do", "--error", "NF-WOB-006", root=root))
    _validate("nf-inline-help-do.schema.json", rec2)
    assert rec2["executed"] is True and rec2["ok"] is True and rec2["context"] == {"kind": "error", "key": "NF-WOB-006"}
    assert rec2["example_command"] == "nf --json window-object conflicts"
    assert rec2["result_summary"]["schema"] == "nf-window-object-conflicts/1" and "conflicts" in rec2["result_summary"]["keys"]
    # 其它绑定话题也真能一键跑
    for flag, key, schema_name in (("--object", "side-by-side", "nf-side-by-side-list/1"), ("--object", "workspace-layout", "nf-workspace-layout-list/1"), ("--object", "permission", "nf-permission-list/1"), ("--topic", "inline-help", "nf-inline-help-list/1")):
        r = _ok(_ih("do", flag, key, root=root))
        _validate("nf-inline-help-do.schema.json", r)
        assert r["executed"] is True and r["ok"] is True and r["result_summary"]["schema"] == schema_name, (key, r)
    assert not root.exists()


# ---------------------------------------------------------------- T08
def test_t08_do_safety_whitelist_and_failure(tmp_path: Path) -> None:
    root = tmp_path / "root"
    def mut_write(doc: dict) -> None:
        doc["topics"][0]["example_command_path"] = ["window-object", "init"]
        doc["topics"][0]["example_argv"] = ["--json", "window-object", "init", "--name", "x", "--content", "-"]
    bp = _variant(tmp_path, "write", mut_write)
    res = _ih("do", "--object", "window-object", "--bindings", str(bp), root=root)
    _fail(res, "NF-IHL-003", 3)
    assert not root.exists(), "白名单外示例绝不能被 do 执行"
    res = _ih("hint", "--object", "window-object", "--bindings", str(bp), root=root)
    _fail(res, "NF-IHL-003", 3)
    def mut_badopt(doc: dict) -> None:
        doc["topics"][0]["example_argv"] = ["--json", "window-object", "list", "--definitely-not-an-option"]
    bp = _variant(tmp_path, "badopt", mut_badopt)
    _fail(_ih("hint", "--object", "window-object", "--bindings", str(bp), root=root), "NF-IHL-003", 3)
    _fail(_ih("do", "--object", "window-object", "--bindings", str(bp), root=root), "NF-IHL-003", 3)
    def mut_mismatch(doc: dict) -> None:
        doc["topics"][0]["example_argv"] = ["--json", "window-object", "verify"]
    bp = _variant(tmp_path, "mismatch", mut_mismatch)
    _fail(_ih("hint", "--object", "window-object", "--bindings", str(bp), root=root), "NF-IHL-003", 3)
    # 执行失败：白名单只读 verify 在坏数据上 exit3 -> NF-IHL-005，result 为完整 do 记录；坏文件保持原样
    bad_root = tmp_path / "badroot"
    objdir = bad_root / "window-objects" / "objects"
    objdir.mkdir(parents=True)
    (objdir / "wob_0000000000000000.json").write_bytes(b"{not json")
    before = {p.relative_to(bad_root).as_posix(): p.read_bytes() for p in bad_root.rglob("*") if p.is_file()}
    res = _ih("do", "--error", "NF-WOB-003", root=bad_root)
    payload = _fail(res, "NF-IHL-005", 1)
    _validate("nf-inline-help-do.schema.json", payload)
    assert payload["executed"] is True and payload["ok"] is False and payload["exit_code"] != 0
    assert payload["reason"] == "ok" and payload["context"] == {"kind": "error", "key": "NF-WOB-003"}
    assert payload["example_command"] == "nf --json window-object verify"
    after = {p.relative_to(bad_root).as_posix(): p.read_bytes() for p in bad_root.rglob("*") if p.is_file()}
    assert before == after


# ---------------------------------------------------------------- T09
def test_t09_disable_new_process_hidden_enable_restores(tmp_path: Path) -> None:
    root = tmp_path / "root"
    sp = root / "inline-help" / "settings.json"
    r = _ok(_proc("disable", "--at", AT1, root=root))
    _validate("nf-inline-help-toggle.schema.json", r)
    assert r["action"] == "disable" and r["changed"] is True and r["already"] is False and r["enabled"] is False
    _validate("nf-inline-help-settings.schema.json", r["settings"])
    assert r["settings"]["enabled"] is False and r["settings"]["updated_at"] == AT1
    assert r["settings"]["digest"] == digest({k: v for k, v in r["settings"].items() if k != "digest"})
    assert r["toggle_digest"] == digest({k: v for k, v in r.items() if k != "toggle_digest"})
    raw = sp.read_bytes()
    assert raw.endswith(b"\n") and b"\r\n" not in raw and not raw.startswith(BOM)
    assert loads_strict(raw) == r["settings"]
    # 新进程 hint 隐藏：exit0 不报错、无帮助内容字段
    hint = _ok(_proc("hint", "--object", "window-object", root=root))
    _validate("nf-inline-help-hidden.schema.json", hint)
    assert hint["schema"] == "nf-inline-help-hidden/1" and hint["enabled"] is False and hint["hidden"] is True
    assert hint["context"] == {"kind": "object", "key": "window-object"}
    assert set(hint) == {"schema", "context", "enabled", "hidden", "hidden_digest"}
    assert hint["hidden_digest"] == digest({k: v for k, v in hint.items() if k != "hidden_digest"})
    assert _ok(_proc("hint", "--error", "NF-WOB-006", root=root)) == {"schema": "nf-inline-help-hidden/1", "context": {"kind": "error", "key": "NF-WOB-006"}, "enabled": False, "hidden": True, "hidden_digest": digest({"schema": "nf-inline-help-hidden/1", "context": {"kind": "error", "key": "NF-WOB-006"}, "enabled": False, "hidden": True})}
    unknown = _ok(_proc("hint", "--topic", "does-not-exist", root=root))
    assert unknown["schema"] == "nf-inline-help-hidden/1" and unknown["enabled"] is False and unknown["hidden"] is True
    d = _ok(_proc("do", "--object", "window-object", root=root))
    _validate("nf-inline-help-do.schema.json", d)
    assert d["executed"] is False and d["enabled"] is False and d["hidden"] is True and d["reason"] == "disabled"
    assert d["executed_argv"] == [] and d["exit_code"] is None and d["ok"] is None
    assert _ok(_proc("list", root=root))["enabled"] is False
    assert sp.read_bytes() == raw
    # 重复 disable：already 零写
    r2 = _ok(_proc("disable", "--at", AT2, root=root))
    assert r2["already"] is True and r2["changed"] is False and r2["settings"]["updated_at"] == AT1
    assert sp.read_bytes() == raw
    # enable 新进程恢复
    e = _ok(_proc("enable", "--at", AT2, root=root))
    _validate("nf-inline-help-toggle.schema.json", e)
    assert e["action"] == "enable" and e["changed"] is True and e["already"] is False and e["enabled"] is True
    assert e["settings"]["updated_at"] == AT2 and e["settings"]["digest"] == digest({k: v for k, v in e["settings"].items() if k != "digest"})
    raw2 = sp.read_bytes()
    assert raw2 != raw and loads_strict(raw2) == e["settings"]
    visible = _ok(_proc("hint", "--object", "window-object", root=root))
    _validate("nf-inline-help.schema.json", visible)
    assert visible["schema"] == "nf-inline-help/1" and visible["enabled"] is True and visible["hidden"] is False
    assert visible["example_command"] == "nf --json window-object list" and visible["what"]
    e2 = _ok(_proc("enable", "--at", AT1, root=root))
    assert e2["already"] is True and e2["changed"] is False and e2["settings"]["updated_at"] == AT2 and sp.read_bytes() == raw2


# ---------------------------------------------------------------- T10
def test_t10_settings_tamper_corrupt_fail_closed(tmp_path: Path) -> None:
    base_root = tmp_path / "base"
    _ok(_ih("disable", "--at", AT1, root=base_root))
    raw = (base_root / "inline-help" / "settings.json").read_bytes()
    valid = loads_strict(raw)
    variants: list[tuple[str, bytes]] = []
    v = copy.deepcopy(valid); v["extra"] = 1; variants.append(("unknown", (json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")))
    v = copy.deepcopy(valid); v["enabled"] = True; variants.append(("flip_nosign", (json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")))
    v = copy.deepcopy(valid); v["digest"] = "0" * 64; variants.append(("wrong_digest", (json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")))
    variants.append(("bad_json", b"{broken\n"))
    variants.append(("bom", BOM + raw))
    v = copy.deepcopy(valid); v["enabled"] = "false"; v["digest"] = digest({k: x for k, x in v.items() if k != "digest"}); variants.append(("nonbool", (json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")))
    v = copy.deepcopy(valid); v["updated_at"] = "not-a-date"; v["digest"] = digest({k: x for k, x in v.items() if k != "digest"}); variants.append(("bad_at", (json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")))
    v = copy.deepcopy(valid); v["schema"] = "nf-inline-help-settings/2"; v["digest"] = digest({k: x for k, x in v.items() if k != "digest"}); variants.append(("bad_schema", (json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")))
    for name, data in variants:
        root = tmp_path / ("root_" + name)
        (root / "inline-help").mkdir(parents=True)
        sp = root / "inline-help" / "settings.json"
        sp.write_bytes(data)
        for sub in (["hint", "--object", "window-object"], ["show", "--topic", "inline-help"], ["list"], ["verify"], ["enable", "--at", AT2], ["disable", "--at", AT2], ["do", "--object", "window-object"]):
            res = _ih(*sub, root=root)
            payload = _fail(res, "NF-IHL-003", 3)
            if sub[0] == "verify":
                _validate("nf-inline-help-verify.schema.json", payload)
                assert payload["state"] == "invalid" and payload["verified"] is False and payload["counts"]["invalid"] >= 1
                assert any(i["code"] == "NF-IHL-003" and i["kind"] == "integrity" and "settings" in i["message"] for i in payload["issues"])
        assert sp.read_bytes() == data, name
    # settings 路径是目录：不是普通文件 -> 003
    root = tmp_path / "root_dir"
    (root / "inline-help" / "settings.json").mkdir(parents=True)
    _fail(_ih("hint", "--object", "window-object", root=root), "NF-IHL-003", 3)


# ---------------------------------------------------------------- T11
def test_t11_bindings_source_example_tamper(tmp_path: Path) -> None:
    root = tmp_path / "root"
    invalid_cases = []
    invalid_cases.append(("unknown_field", _variant(tmp_path, "unknown_field", lambda d: d["topics"][0].__setitem__("extra", True))))
    invalid_cases.append(("bad_bindings_digest", _write_bindings(tmp_path, "bad_bindings_digest.json", copy.deepcopy(_binding_doc()), resign=False)))
    # 上面 bad_bindings_digest 实际会重签；单独做一个不改 digest 的坏 digest
    doc = copy.deepcopy(_binding_doc()); doc["bindings_digest"] = "0" * 64; invalid_cases[-1] = ("bad_bindings_digest", _write_bindings(tmp_path, "bad_bindings_digest.json", doc, resign=False))
    def mut_write(doc: dict) -> None:
        doc["topics"][0]["example_command_path"] = ["window-object", "init"]
        doc["topics"][0]["example_argv"] = ["--json", "window-object", "init", "--name", "x", "--content", "-"]
    invalid_cases.append(("write_example", _variant(tmp_path, "write_example", mut_write)))
    invalid_cases.append(("bad_option", _variant(tmp_path, "bad_option", lambda d: d["topics"][0].__setitem__("example_argv", ["--json", "window-object", "list", "--nope-option"]))))
    invalid_cases.append(("path_mismatch", _variant(tmp_path, "path_mismatch", lambda d: d["topics"][0].__setitem__("example_argv", ["--json", "window-object", "verify"]))))
    invalid_cases.append(("root_in_argv", _variant(tmp_path, "root_in_argv", lambda d: d["topics"][0].__setitem__("example_argv", ["--json", "window-object", "list", "--root", "elsewhere"]))))
    for name, bp in invalid_cases:
        res = _ih("hint", "--object", "window-object", "--bindings", str(bp), root=root)
        _fail(res, "NF-IHL-003", 3)
        res = _ih("verify", "--bindings", str(bp), root=root)
        payload = _fail(res, "NF-IHL-003", 3)
        _validate("nf-inline-help-verify.schema.json", payload)
        assert payload["state"] == "invalid" and payload["verified"] is False and payload["counts"]["invalid"] >= 1, name
        assert payload["verify_digest"] == digest({k: v for k, v in payload.items() if k != "verify_digest"})
    # 白名单外示例即使被签名也不执行
    bp = next(p for n, p in invalid_cases if n == "write_example")
    _fail(_ih("do", "--object", "window-object", "--bindings", str(bp), root=root), "NF-IHL-003", 3)
    assert not root.exists()
    # 源摘要不符（bindings 自洽重签但 pin 的权威源 digest 过期）→ stale 004
    stale_muts = [
        ("parser_pin", lambda d: d["topics"][0].__setitem__("parser_digest", "0" * 64)),
        ("schema_pin", lambda d: d["topics"][0].__setitem__("schema_digest", "0" * 64)),
        ("error_pin", lambda d: d["topics"][0]["error_digests"].__setitem__("NF-WOB-006", "0" * 64)),
    ]
    for name, mut in stale_muts:
        bp = _variant(tmp_path, "stale_" + name, mut)
        _fail(_ih("hint", "--object", "window-object", "--bindings", str(bp), root=root), "NF-IHL-004", 3)
        res = _ih("verify", "--bindings", str(bp), root=root)
        payload = _fail(res, "NF-IHL-004", 3)
        _validate("nf-inline-help-verify.schema.json", payload)
        assert payload["state"] == "stale" and payload["verified"] is False and payload["counts"]["stale"] >= 1, name
    bp = _variant(tmp_path, "stale_error_pin", lambda d: d["topics"][0]["error_digests"].__setitem__("NF-WOB-006", "0" * 64))
    _fail(_ih("hint", "--error", "NF-WOB-006", "--bindings", str(bp), root=root), "NF-IHL-004", 3)


# ---------------------------------------------------------------- T12
def test_t12_stale_when_authority_drifts(monkeypatch, tmp_path: Path) -> None:
    # 基线：真实源可生成
    live = ih.build_help("error", "NF-WOB-006", repo=REPO)
    _validate("nf-inline-help.schema.json", live)
    # 1) parser 命令丢失
    with pytest.raises(AppError) as ei:
        ih.build_help("object", "window-object", parser=argparse.ArgumentParser(), repo=REPO)
    assert ei.value.code == "NF-IHL-004" and ei.value.exit == 3 and "parser" in ei.value.message
    # 2) parser help 变化（description 变）
    parser = nf_cli.build_parser()
    action = ih._find_action(parser, ["window-object"])
    assert action is not None
    action.description = str(action.description) + "（changed）"
    with pytest.raises(AppError) as ei:
        ih.build_help("object", "window-object", parser=parser, repo=REPO)
    assert ei.value.code == "NF-IHL-004" and "parser help 已变化" in ei.value.message
    # 3) error_codes.json message/fix 变化（message 与 fix 各测一次）
    original = ih._error_rows
    rows_msg = [dict(r) for r in original()]
    for r in rows_msg:
        if r["code"] == "NF-WOB-006":
            r["message"] = r["message"] + "（message changed）"
    monkeypatch.setattr(ih, "_error_rows", lambda: rows_msg)
    with pytest.raises(AppError) as ei:
        ih.build_help("error", "NF-WOB-006", repo=REPO)
    assert ei.value.code == "NF-IHL-004" and "message/fix 已变化" in ei.value.message
    monkeypatch.setattr(ih, "_error_rows", original)
    rows_fix = [dict(r) for r in original()]
    for r in rows_fix:
        if r["code"] == "NF-WOB-006":
            r["fix"] = r["fix"] + "（fix changed）"
    monkeypatch.setattr(ih, "_error_rows", lambda: rows_fix)
    with pytest.raises(AppError) as ei:
        ih.build_help("object", "window-object", repo=REPO)
    assert ei.value.code == "NF-IHL-004"
    # 4) verify --help-file：旧 help 遇到源漂移 → stale，不继续旧帮助
    hp = tmp_path / "old_help.json"
    hp.write_bytes(_help_json(live))
    rep = ih.verify(help_file=str(hp), repo=REPO)
    _validate("nf-inline-help-verify.schema.json", rep)
    assert rep["state"] == "stale" and rep["verified"] is False and rep["scope"] == "help"
    assert any(i["code"] == "NF-IHL-004" and i["kind"] == "stale" for i in rep["issues"])
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    # 5) 同一旧 help 在原始权威源下是 current
    monkeypatch.setattr(ih, "_error_rows", original)
    rep2 = ih.verify(help_file=str(hp), repo=REPO)
    assert rep2["state"] == "current" and rep2["verified"] is True


# ---------------------------------------------------------------- T13
def test_t13_verify_help_file_tamper_expect_digest(tmp_path: Path) -> None:
    root = tmp_path / "root"
    hint_res = _ih("hint", "--object", "window-object", root=root)
    rec = _ok(hint_res)
    hp = tmp_path / "help.json"
    hp.write_bytes(_help_json(rec))
    v = _ok(_ih("verify", "--help-file", str(hp), root=root))
    _validate("nf-inline-help-verify.schema.json", v)
    assert v["state"] == "current" and v["verified"] is True and v["scope"] == "help" and v["target"] == str(hp)
    assert v["issues"] == [] and v["counts"] == {"topics": 0, "errors": 0, "issues": 0, "invalid": 0, "stale": 0}
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    tampers = [
        ("what", lambda d: d.__setitem__("what", d["what"] + " TAMPER")),
        ("next_steps", lambda d: d["next_steps"].append("TAMPER STEP")),
        ("title", lambda d: d.__setitem__("title", "TAMPER TITLE")),
        ("example_command", lambda d: d.__setitem__("example_command", "nf --json window-object verify")),
        ("example_argv", lambda d: d.__setitem__("example_argv", ["--json", "window-object", "verify"])),
        ("source_digest", lambda d: d["sources"][0].__setitem__("digest", "0" * 64)),
        ("drop_source", lambda d: d["sources"].pop()),
        ("help_digest", lambda d: d.__setitem__("help_digest", "0" * 64)),
        ("unknown_field", lambda d: d.__setitem__("extra", 1)),
        ("hidden_flag", lambda d: d.__setitem__("hidden", True)),
    ]
    for name, mut in tampers:
        d = copy.deepcopy(rec)
        mut(d)
        p = tmp_path / ("tamper_" + name + ".json")
        p.write_bytes(_help_json(d))
        res = _ih("verify", "--help-file", str(p), root=root)
        payload = _fail(res, "NF-IHL-003", 3)
        _validate("nf-inline-help-verify.schema.json", payload)
        assert payload["state"] == "invalid" and payload["verified"] is False and payload["counts"]["invalid"] >= 1, name
        assert payload["issues"] and all(i["kind"] == "integrity" for i in payload["issues"]), name
    # 重签 help_digest 改 what：digest 复算通过但重建不一致 → invalid
    d = copy.deepcopy(rec)
    d["what"] = "手写的独立帮助文案（篡改）"
    d["help_digest"] = digest({k: x for k, x in d.items() if k != "help_digest"})
    p = tmp_path / "tamper_resigned.json"
    p.write_bytes(_help_json(d))
    payload = _fail(_ih("verify", "--help-file", str(p), root=root), "NF-IHL-003", 3)
    assert payload["state"] == "invalid" and any("重建" in i["message"] or "不一致" in i["message"] for i in payload["issues"])
    # 坏 JSON help-file -> invalid 003，而非崩溃
    p = tmp_path / "bad_help.json"
    p.write_bytes(b"{broken\n")
    payload = _fail(_ih("verify", "--help-file", str(p), root=root), "NF-IHL-003", 3)
    assert payload["state"] == "invalid"
    # --expect-digest：hint 与 verify
    wrong = "0" * 64
    _fail(_ih("hint", "--object", "window-object", "--expect-digest", wrong, root=root), "NF-IHL-004", 3)
    same = _ok(_ih("hint", "--object", "window-object", "--expect-digest", rec["help_digest"], root=root))
    assert same == rec
    _fail(_ih("hint", "--object", "window-object", "--expect-digest", "not-a-hex", root=root), "NF-IHL-001", 2)
    base = _ok(_ih("verify", root=root))
    payload = _fail(_ih("verify", "--expect-digest", wrong, root=root), "NF-IHL-004", 3)
    _validate("nf-inline-help-verify.schema.json", payload)
    assert payload["state"] == "stale" and payload["verified"] is False and payload["counts"]["stale"] >= 1
    assert any(i["code"] == "NF-IHL-004" and i["kind"] == "stale" for i in payload["issues"])
    good = _ok(_ih("verify", "--expect-digest", base["verify_digest"], root=root))
    assert good == base
    # TARGET scope=one；未知 TARGET not_found；TARGET 与 --help-file 互斥
    for target in ("window-object", "NF-WOB-006"):
        r = _ok(_ih("verify", target, root=root))
        _validate("nf-inline-help-verify.schema.json", r)
        assert r["scope"] == "one" and r["target"] == target and r["state"] == "current" and r["verified"] is True
    res = _ih("verify", "no-such-target", root=root)
    payload = _fail(res, "NF-IHL-002", 3)
    _validate("nf-inline-help-not-found.schema.json", payload)
    assert payload["context"] == {"kind": "topic", "key": "no-such-target"}
    _fail(_ih("verify", "window-object", "--help-file", str(hp), root=root), "NF-IHL-001", 2)
    # 参数互斥：TARGET 与 --object 同给 / 多个上下文 flag -> 001
    _fail(_ih("hint", "window-object", "--object", "window-object", root=root), "NF-IHL-001", 2)
    _fail(_ih("hint", "--object", "window-object", "--topic", "inline-help", root=root), "NF-IHL-001", 2)


# ---------------------------------------------------------------- T14
def test_t14_perf_hygiene_regression_and_14_tests() -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    t0 = time.perf_counter()
    rep = ih.verify(repo=REPO)
    dt_verify = time.perf_counter() - t0
    assert rep["state"] == "current" and rep["verified"] is True
    t0 = time.perf_counter()
    rec = ih.build_help("object", "window-object", repo=REPO)
    dt_help = time.perf_counter() - t0
    _validate("nf-inline-help.schema.json", rec)
    perf_results.append(perf_gate.check_samples("v7_72_e2e.dt_verify.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_72_e2e.dt_help.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_help) * 1000.0], environment=_perf_env))
    # 新写/修改文本 LF 无 BOM（含 fixtures、schema、docs、plan、tests、CLI/error_codes）
    files = [MODULE, CMD_MODULE, CLI_FILE, CODES_FILE, TEST_FILE, CLI_DOC, PLAN_DOC, FX / "bindings.json", FX / "examples.json"]
    files += sorted(SCHEMA_ROOT.glob("*.schema.json"))
    for p in files:
        data = p.read_bytes()
        assert not data.startswith(BOM), str(p)
        assert b"\r\n" not in data, str(p)
        data.decode("utf-8")
    # 无临时残留
    assert not [p for p in FX.iterdir() if "tmp" in p.name.lower()]
    assert not (REPO / "app" / "fixtures" / "inline_help" / "__pycache__").exists()
    # 回归：既有 V7 子命令仍在，parser 仍可构建
    parser = nf_cli.build_parser()
    for path in (["window-object"], ["side-by-side"], ["workspace-layout"], ["permission"], ["inline-help"]):
        assert ih._find_action(parser, path) is not None, path
    wo = next(a for a in ih._find_action(parser, ["window-object"])._actions if isinstance(a, argparse._SubParsersAction))
    assert {"init", "open", "get", "commit", "conflicts", "show-conflict", "resolve", "verify", "list"} <= set(wo.choices)
    assert len(re.findall(r"^def test_t\d+_\w+\(", TEST_FILE.read_text(encoding="utf-8"), re.M)) == 14
    # 人类模式可读（非 JSON 不崩溃）
    human = run_cli("inline-help", "hint", "--object", "window-object", "--root", str(REPO / "app" / "tests" / "_no_root_t14"))
    assert human.returncode == 0 and "下一步" in human.stdout and "help_digest" in human.stdout
    perf_gate.enforce(perf_results)
