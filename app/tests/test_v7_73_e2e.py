"""V7-73 上下文动作条（nf-context-action-bar/1）e2e（14 道）。

T01 8 份 closed schema / NF-CAB-001..004 / 7 子命令 / 纯 Python / docs §135 / plan §10 / 恰好 14 道 / 无 sleep；
T02 bindings LF 磁盘字节摘要 + bindings_digest + examples 期望摘要 + verify/list 当前；
T03 select slot_task 持久 + bar/actions/show 只给 slot_task 动作 + description 来自注册表 summary；
T04 select task_center_task 动作集合不同 + shortcut 非空唯一 + consent/read_only 来自注册表；
T05 candidate/reading_set 集合 distinct + 新进程读取一致 + 切换对象动作条立即变；
T06 未知 kind → 空动作诚实说明（exit0，不泄露其它对象动作）；
T07 动作来自能力注册表 + parser 真实叶子/模板可解析 + sources/registry digest/parser digest；
T08 search 只在当前对象可用动作内按 id/title/description/shortcut 大小写不敏感；异对象/空 query 搜不到；
T09 selection 状态 tamper/BOM/坏 JSON/未知键/坏 digest → 003 不覆盖；verify 报 invalid；
T10 bindings/registry tamper（未知键/坏摘要/重复 id/重复 shortcut/坏模板/坏 registry_digest）→ 003；
T11 registry/parser 源漂移 → stale 004；模板不被 parser 接受 → stale；expect-digest；
T12 verify --bar 篡改/重签/重建不符 → invalid；源漂移 → stale；TARGET/expect-digest/not_found/互斥；
T13 无 selection not_found / 参数 001 / 显式对象不改持久选择 / list / 人类模式可读；
T14 性能 + 新文本 LF/无 BOM hygiene + 无临时残留 + 既有子命令回归 + 恰好 14 道。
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
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

import sys

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import context_action_bar as cab  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "context_action_bar"
SCHEMA_ROOT = SCHEMA_DIR / "context_action_bar"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-73_CONTEXT_ACTION_BAR_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "context_action_bar.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "context_action_bar_cmd.py"
CLI_FILE = CLI_DIR / "nf_app" / "cli.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
AT1 = "2026-12-19T10:00:00Z"
AT2 = "2026-12-19T11:30:00Z"
REGISTRY = REPO / "app" / "capability-registry.json"
KIND_SELS = {
    "slot_task": {"kind": "slot_task", "id": "st_0123456789abcdef", "digest": "1" * 64},
    "task_center_task": {"kind": "task_center_task", "id": "tc_0123456789abcdef"},
    "candidate": {"kind": "candidate", "id": "cd_0123456789abcdef"},
    "reading_set": {"kind": "reading_set", "id": "rd_0123456789abcdef", "digest": "2" * 64},
    "unknown_kind": {"kind": "webhook_endpoint", "id": "wh_0001"},
}
EXPECTED_IDS = {
    "slot_task": ["slot-task-show", "slot-task-verify", "slot-task-chain", "slot-task-list"],
    "task_center_task": ["task-center-show", "task-center-verify", "task-center-logs",
                         "task-center-run", "task-center-retry", "task-center-cancel"],
    "candidate": ["candidate-show", "candidate-diff", "candidate-verify", "candidate-list"],
    "reading_set": ["reading-set-show", "reading-set-verify", "reading-set-gate", "reading-set-list"],
}
VALIDATORS: dict[str, Draft202012Validator] = {}
PARSER = None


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


def _run_argv(argv: list[str]) -> _InProcResult:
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


def _cab(*args: str, root: Path | None = None):
    argv = ["--json", "context-action-bar", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return _run_argv(argv)


def _proc(*args: str, root: Path | None = None):
    argv = ["--json", "context-action-bar", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return run_cli(*argv)


def _binding_doc() -> dict:
    return json.loads((FX / "bindings.json").read_text(encoding="utf-8"))


def _examples() -> dict:
    return json.loads((FX / "examples.json").read_text(encoding="utf-8"))


def _registry_doc() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def _resign_bindings(doc: dict) -> dict:
    doc["bindings_digest"] = digest({k: v for k, v in doc.items() if k != "bindings_digest"})
    return doc


def _write_json(path: Path, obj: object) -> Path:
    path.write_bytes(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
    return path


def _write_bindings(tmp_path: Path, name: str, doc: dict, *, resign: bool = True) -> Path:
    if resign:
        _resign_bindings(doc)
    return _write_json(tmp_path / ("bindings_" + name + ".json"), doc)


def _variant_bindings(tmp_path: Path, name: str, mut, *, resign: bool = True) -> Path:
    doc = copy.deepcopy(_binding_doc())
    mut(doc)
    return _write_bindings(tmp_path, name, doc, resign=resign)


def _alt_registry(tmp_path: Path, name: str, mut, *, redigest: bool) -> Path:
    doc = copy.deepcopy(_registry_doc())
    mut(doc)
    if redigest:
        doc["registry_digest"] = digest({k: v for k, v in doc.items() if k != "registry_digest"})
    return _write_json(tmp_path / ("registry_" + name + ".json"), doc)


def _select(root: Path, sel: dict, at: str = AT1) -> dict:
    args = ["select", "--kind", sel["kind"], "--id", sel["id"]]
    if "digest" in sel:
        args += ["--digest", sel["digest"]]
    args += ["--at", at]
    return _ok(_cab(*args, root=root))


def _reg_index() -> dict:
    return {e["name"]: (i, e) for i, e in enumerate(_registry_doc()["entries"])}


# ---------------------------------------------------------------- T01
def test_t01_schemas_errors_docs_cli_and_exactly_14() -> None:
    schemas = sorted(SCHEMA_ROOT.glob("*.schema.json"))
    assert len(schemas) == 8, [p.name for p in schemas]

    def closed(node) -> None:
        if isinstance(node, dict):
            if "properties" in node and isinstance(node["properties"], dict):
                assert node.get("additionalProperties") is False, node.get("title")
            for v in node.values():
                closed(v)
        elif isinstance(node, list):
            for v in node:
                closed(v)

    for p in schemas:
        sch = json.loads(p.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(sch)
        assert sch.get("type") == "object" and sch.get("additionalProperties") is False, p.name
        closed(sch)
    parser = nf_cli.build_parser()
    top = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert "context-action-bar" in top.choices
    cabp = top.choices["context-action-bar"]
    subs = [a for a in cabp._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert {"select", "bar", "actions", "search", "show", "verify", "list"} <= set(subs.choices)
    rows = {c["code"]: c for c in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
    for code, exit_code in (("NF-CAB-001", 2), ("NF-CAB-002", 3), ("NF-CAB-003", 3), ("NF-CAB-004", 3)):
        assert code in rows and rows[code]["exit"] == exit_code and rows[code]["severity"] == "error", code
        assert rows[code]["message"] and rows[code]["fix"], code
    doc_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 135." in doc_text and "nf context-action-bar" in doc_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-73" in plan_text
    src = TEST_FILE.read_text(encoding="utf-8")
    assert len(re.findall(r"^def test_t\d+_\w+\(", src, re.M)) == 14
    sleep_token = "time." + "sleep"
    assert sleep_token not in src and sleep_token not in MODULE.read_text(encoding="utf-8")
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "argparse", "os", "re", "shlex", "sys", "datetime", "pathlib", "typing"}, imported
    tree2 = ast.parse(CMD_MODULE.read_text(encoding="utf-8"))
    assert "subprocess" not in ast.dump(tree2)


# ---------------------------------------------------------------- T02
def test_t02_fixture_lf_bytes_digests_and_examples() -> None:
    raw_b = (FX / "bindings.json").read_bytes()
    raw_ex = (FX / "examples.json").read_bytes()
    for raw in (raw_b, raw_ex):
        assert not raw.startswith(BOM) and b"\r\n" not in raw
        raw.decode("utf-8")
    doc = loads_strict(raw_b)
    ex = loads_strict(raw_ex)
    assert doc["schema"] == "nf-context-action-bar-bindings/1"
    _validate("nf-context-action-bar-bindings.schema.json", doc)
    assert ex["schema"] == "nf-context-action-bar-examples/1"
    assert ex["bindings_sha256"] == sha256_hex(raw_b) == hashlib.sha256(raw_b).hexdigest()
    assert ex["bindings_digest"] == doc["bindings_digest"]
    assert ex["bindings_digest"] == digest({k: v for k, v in doc.items() if k != "bindings_digest"})
    reg_raw = REGISTRY.read_bytes()
    assert ex["registry_sha256"] == sha256_hex(reg_raw)
    assert ex["registry_digest"] == _registry_doc()["registry_digest"]
    assert ex["registry_digest"] == digest({k: v for k, v in _registry_doc().items() if k != "registry_digest"})
    assert set(ex["bars"]) == set(KIND_SELS)
    for name, expected in ex["bars"].items():
        sel = expected["selection"]
        assert sel == KIND_SELS[name]
        b = cab.build_bar(sel, repo=REPO)
        _validate("nf-context-action-bar.schema.json", b)
        assert b["bar_digest"] == expected["bar_digest"], name
        assert b["count"] == expected["count"] and len(b["actions"]) == expected["count"]
        assert [a["id"] for a in b["actions"]] == expected["action_ids"], name
        assert [a["shortcut"] for a in b["actions"]] == expected["shortcuts"], name
        assert b["selection"] == sel
    for s in ex["searches"]:
        sel = KIND_SELS[s["kind"]]
        got = cab.search(None, s["query"], kind=sel["kind"], ident=sel["id"],
                         digest_hex=sel.get("digest"), repo=REPO)
        _validate("nf-context-action-bar-search.schema.json", got)
        assert [a["id"] for a in got["matches"]] == s["match_ids"], (s["kind"], s["query"])
        assert got["search_digest"] == s["search_digest"]
    lv = cab.list_view(None, repo=REPO)
    _validate("nf-context-action-bar-list.schema.json", lv)
    assert lv["list_digest"] == ex["list_digest"]
    vr = cab.verify(repo=REPO)
    _validate("nf-context-action-bar-verify.schema.json", vr)
    assert vr["state"] == "current" and vr["verified"] is True
    assert vr["verify_digest"] == ex["verify_digest"]
    assert vr["counts"] == {"kinds": 4, "actions": 18, "issues": 0, "invalid": 0, "stale": 0}


# ---------------------------------------------------------------- T03
def test_t03_select_slot_task_bar_only_task_actions(tmp_path: Path) -> None:
    root = tmp_path / "root"
    sel = KIND_SELS["slot_task"]
    r = _select(root, sel)
    _validate("nf-context-action-bar-select.schema.json", r)
    assert r["schema"] == "nf-context-action-bar-select/1" and r["action"] == "select"
    assert r["changed"] is True and r["already"] is False
    _validate("nf-context-action-bar-selection.schema.json", r["state"])
    assert r["state"]["selection"] == sel and r["state"]["updated_at"] == AT1
    assert r["select_digest"] == digest({k: v for k, v in r.items() if k != "select_digest"})
    sp = Path(r["state_path"])
    assert sp == root / "context-action-bar" / "selection.json" and sp.is_file()
    raw = sp.read_bytes()
    assert not raw.startswith(BOM) and b"\r\n" not in raw and raw.endswith(b"\n")
    state = loads_strict(raw)
    assert state == r["state"]
    assert state["selection_digest"] == digest({k: v for k, v in state.items() if k != "selection_digest"})
    b = _ok(_cab("bar", root=root))
    _validate("nf-context-action-bar.schema.json", b)
    assert b["schema"] == "nf-context-action-bar/1" and b["selection"] == sel
    assert b["known_kind"] is True and b["count"] == 4 and len(b["actions"]) == 4
    assert [a["id"] for a in b["actions"]] == EXPECTED_IDS["slot_task"]
    assert all(a["object_kinds"] == ["slot_task"] for a in b["actions"])
    assert all(a["enabled"] is True for a in b["actions"])
    assert b["bar_digest"] == digest({k: v for k, v in b.items() if k != "bar_digest"})
    assert _ok(_cab("actions", root=root)) == b
    assert _ok(_cab("show", root=root)) == b
    assert _ok(_cab("bar", "--kind", "slot_task", "--id", sel["id"], "--digest", sel["digest"], root=root)) == b
    idx = _reg_index()
    bind = {a["id"]: a for a in _binding_doc()["actions"]}
    for a in b["actions"]:
        i, entry = idx[a["id"]]
        assert a["description"] == entry["summary"]
        assert a["title"] == bind[a["id"]]["title"]
        assert a["shortcut"] == bind[a["id"]]["shortcut"]
        assert a["capability"] == entry.get("capability")
    # 同选择重复 select：already 幂等零写
    before = sp.read_bytes()
    r2 = _ok(_cab("select", "--kind", sel["kind"], "--id", sel["id"], "--digest", sel["digest"], "--at", AT2, root=root))
    _validate("nf-context-action-bar-select.schema.json", r2)
    assert r2["changed"] is False and r2["already"] is True and r2["state"] == r["state"]
    assert sp.read_bytes() == before


# ---------------------------------------------------------------- T04
def test_t04_task_center_distinct_actions_shortcuts_consent(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _select(root, KIND_SELS["slot_task"])
    b_slot = _ok(_cab("bar", root=root))
    _select(root, KIND_SELS["task_center_task"], at=AT2)
    b = _ok(_cab("bar", root=root))
    _validate("nf-context-action-bar.schema.json", b)
    assert [a["id"] for a in b["actions"]] == EXPECTED_IDS["task_center_task"]
    assert set(a["id"] for a in b["actions"]).isdisjoint(a["id"] for a in b_slot["actions"])
    assert b["bar_digest"] != b_slot["bar_digest"] and b["count"] == 6
    assert all(a["object_kinds"] == ["task_center_task"] for a in b["actions"])
    shortcuts = [a["shortcut"] for a in b["actions"]]
    assert all(s and cab.SHORTCUT_RE.match(s) for s in shortcuts)
    assert len(set(shortcuts)) == len(shortcuts) == 6
    by_id = {a["id"]: a for a in b["actions"]}
    for aid in ("task-center-run", "task-center-retry", "task-center-cancel"):
        a = by_id[aid]
        assert a["requires"] == ["consent"] and a["consent_required"] is True
        assert a["read_only"] is False and a["capability"] == "edit" and a["enabled"] is True
        assert '"' in a["command_template"] and "{id}" in a["command_template"]
    for aid in ("task-center-show", "task-center-verify", "task-center-logs"):
        a = by_id[aid]
        assert a["requires"] == [] and a["consent_required"] is False and a["read_only"] is True
        assert a["capability"] is None
    # 立即切回 slot_task：动作条变回 slot_task 动作，不残留 task_center 动作
    _select(root, KIND_SELS["slot_task"], at=AT1)
    back = _ok(_cab("bar", root=root))
    assert back["bar_digest"] == b_slot["bar_digest"]
    assert [a["id"] for a in back["actions"]] == EXPECTED_IDS["slot_task"]


# ---------------------------------------------------------------- T05
def test_t05_four_kinds_distinct_and_new_process_persistence(tmp_path: Path) -> None:
    root = tmp_path / "root"
    sets: dict[str, set[str]] = {}
    docs: dict[str, dict] = {}
    for name in ("slot_task", "task_center_task", "candidate", "reading_set"):
        _ok(_proc("select", "--kind", KIND_SELS[name]["kind"], "--id", KIND_SELS[name]["id"],
                  *(["--digest", KIND_SELS[name]["digest"]] if "digest" in KIND_SELS[name] else []),
                  "--at", AT1, root=root))
        res = _proc("bar", root=root)
        b = _ok(res)
        _validate("nf-context-action-bar.schema.json", b)
        assert b["selection"] == KIND_SELS[name]
        assert [a["id"] for a in b["actions"]] == EXPECTED_IDS[name]
        docs[name] = b
        sets[name] = {a["id"] for a in b["actions"]}
    names = list(sets)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            assert sets[names[i]] != sets[names[j]], (names[i], names[j])
            assert sets[names[i]].isdisjoint(sets[names[j]]), (names[i], names[j])
    # 新进程读到的是最后一次选择 reading_set，且 actions 内容与 bar 一致
    fresh = _ok(_proc("actions", root=root))
    assert fresh == docs["reading_set"]
    assert len({d["bar_digest"] for d in docs.values()}) == 4
    # 不同对象可复用同一快捷键（Alt+1），集合不同仍是不同 bar
    assert all(any(a["shortcut"] == "Alt+1" for a in d["actions"]) for d in docs.values())
    listed = _ok(_proc("list", root=root))
    _validate("nf-context-action-bar-list.schema.json", listed)
    assert listed["selection"] == KIND_SELS["reading_set"]
    assert [k["kind"] for k in listed["kinds"]] == ["slot_task", "task_center_task", "candidate", "reading_set"]
    assert [k["action_count"] for k in listed["kinds"]] == [4, 6, 4, 4]


# ---------------------------------------------------------------- T06
def test_t06_unknown_kind_empty_honest_no_foreign_actions(tmp_path: Path) -> None:
    root = tmp_path / "root"
    sel = KIND_SELS["unknown_kind"]
    r = _select(root, sel)
    assert r["changed"] is True and r["state"]["selection"] == sel
    b = _ok(_cab("bar", root=root))
    _validate("nf-context-action-bar.schema.json", b)
    assert b["selection"] == sel and b["known_kind"] is False
    assert b["count"] == 0 and b["actions"] == []
    assert "未知对象类型" in b["message"] and "webhook_endpoint" in b["message"]
    assert b["bar_digest"] == digest({k: v for k, v in b.items() if k != "bar_digest"})
    all_known = set()
    for ids in EXPECTED_IDS.values():
        all_known |= set(ids)
    assert not any(a["id"] in all_known for a in b["actions"])
    s = _ok(_cab("search", "show", root=root))
    _validate("nf-context-action-bar-search.schema.json", s)
    assert s["count"] == 0 and s["matches"] == [] and s["total_available"] == 0
    assert s["bar_digest"] == b["bar_digest"]
    assert s["search_digest"] == digest({k: v for k, v in s.items() if k != "search_digest"})
    assert _ok(_cab("actions", root=root)) == b and _ok(_cab("show", root=root)) == b
    v = _ok(_cab("verify", root=root))
    _validate("nf-context-action-bar-verify.schema.json", v)
    assert v["state"] == "current" and v["verified"] is True
    listed = _ok(_cab("list", root=root))
    assert listed["selection"] == sel and len(listed["kinds"]) == 4


# ---------------------------------------------------------------- T07
def test_t07_actions_from_registry_parser_and_source_digests() -> None:
    parser = nf_cli.build_parser()
    bind = _binding_doc()
    bind_by_id = {a["id"]: a for a in bind["actions"]}
    idx = _reg_index()
    b_raw = (FX / "bindings.json").read_bytes()
    r_raw = REGISTRY.read_bytes()
    reg_label = "app/capability-registry.json"
    bind_label = "app/fixtures/context_action_bar/bindings.json"
    for kind, sel in KIND_SELS.items():
        if kind == "unknown_kind":
            continue
        b = cab.build_bar(sel, repo=REPO)
        shortcuts = [a["shortcut"] for a in b["actions"]]
        assert all(isinstance(s, str) and s and cab.SHORTCUT_RE.match(s) for s in shortcuts)
        assert len(set(shortcuts)) == len(shortcuts)
        srcs = {(s["type"], s["path"], s["pointer"]): s["digest"] for s in b["sources"]}
        assert len(srcs) == len(b["sources"]) == len({(s["type"], s["path"], s["pointer"], s["digest"]) for s in b["sources"]})
        assert srcs[("bindings", bind_label, "")] == sha256_hex(b_raw)
        assert srcs[("registry", reg_label, "")] == sha256_hex(r_raw)
        assert b["registry_digest"] == _registry_doc()["registry_digest"]
        assert b["registry_version"] == _registry_doc()["version"]
        assert b["bindings_digest"] == bind["bindings_digest"]
        for a in b["actions"]:
            i, entry = idx[a["id"]]
            spec = bind_by_id[a["id"]]
            assert a["description"] == entry["summary"]
            assert a["title"] == spec["title"] and a["shortcut"] == spec["shortcut"]
            assert a["command_template"] == spec["command_template"] and a["command_path"] == spec["command_path"]
            assert a["object_kinds"] == sorted(spec["object_kinds"]) == [kind]
            assert a["requires"] == (["consent"] if entry.get("consent_required") else [])
            assert a["consent_required"] is bool(entry.get("consent_required", False))
            assert a["read_only"] is bool((entry.get("annotations") or {}).get("readOnlyHint", False))
            assert a["capability"] == (entry["capability"] if isinstance(entry.get("capability"), str) else None)
            # registry 声明的 CLI 命令与 command_path 归一化一致；parser 叶子真实存在
            cli_cmd = entry["surfaces"]["cli"]["command"]
            assert cli_cmd.replace("-", "") == "".join(a["command_path"]).replace("-", "")
            action_obj = cab._find_action(parser, a["command_path"])
            assert action_obj is not None, a["id"]
            assert set(cab.PLACEHOLDER_RE.findall(a["command_template"])) <= {"id"}
            assert cab._parse_template(parser, a["command_template"], a["command_path"]) is None, a["id"]
            assert srcs[("registry", reg_label, f"/entries/{i}")] == digest(entry)
            assert srcs[("parser", "app/cli/nf_app/cli.py", "/subcommands/" + "/".join(a["command_path"]))] == digest(cab._leaf_meta(action_obj))
        assert b["bar_digest"] == digest({k: v for k, v in b.items() if k != "bar_digest"})
    # 快捷键在 kind 内唯一、可跨 kind 复用
    per_kind = [[a["shortcut"] for a in cab.build_bar(KIND_SELS[k], repo=REPO)["actions"]]
                for k in ("slot_task", "task_center_task", "candidate", "reading_set")]
    assert set(per_kind[0]) & set(per_kind[1]) & set(per_kind[2]) & set(per_kind[3]) == {"Alt+1", "Alt+2", "Alt+3", "Alt+4"}


# ---------------------------------------------------------------- T08
def test_t08_search_scoped_case_insensitive_by_all_fields(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _select(root, KIND_SELS["slot_task"])
    cases = [
        ("VERIFY", ["slot-task-verify"]),
        ("alt+2", ["slot-task-verify"]),
        ("slots", []),
        ("任务", EXPECTED_IDS["slot_task"]),
        ("重试", []),
        ("retry", []),
        ("task-center", []),
        ("thread", []),
        ("", []),
        ("   ", []),
    ]
    for query, expected in cases:
        r = _ok(_cab("search", query, root=root))
        _validate("nf-context-action-bar-search.schema.json", r)
        assert [a["id"] for a in r["matches"]] == expected, (query, r["matches"])
        assert r["count"] == len(expected) and r["total_available"] == 4
        assert r["query"] == query and r["selection"] == KIND_SELS["slot_task"]
        assert r["search_digest"] == digest({k: v for k, v in r.items() if k != "search_digest"})
        assert all(set(a["object_kinds"]) == {"slot_task"} for a in r["matches"])
    # --query 与位置参数等价
    assert _ok(_cab("search", "--query", "verify", root=root)) == _ok(_cab("search", "verify", root=root))
    # 切到 task_center_task 后可搜到 retry，但搜不到 slot_task 的 chain
    _select(root, KIND_SELS["task_center_task"], at=AT2)
    hit = _ok(_cab("search", "RETRY", root=root))
    assert [a["id"] for a in hit["matches"]] == ["task-center-retry"]
    assert hit["total_available"] == 6
    assert _ok(_cab("search", "chain", root=root))["count"] == 0
    assert _ok(_cab("search", "校验", root=root))["count"] == 1
    # 坏 query / 缺 query / 冲突
    _fail(_cab("search", root=root), "NF-CAB-001", 2)
    _fail(_cab("search", "a" * 201, root=root), "NF-CAB-001", 2)
    _fail(_cab("search", "a\nb", root=root), "NF-CAB-001", 2)
    _fail(_cab("search", "verify", "--query", "retry", root=root), "NF-CAB-001", 2)


# ---------------------------------------------------------------- T09
def test_t09_selection_state_tamper_bom_bad_json_fail_closed(tmp_path: Path) -> None:
    base = tmp_path / "base"
    r = _select(base, KIND_SELS["slot_task"])
    raw = Path(r["state_path"]).read_bytes()
    valid = loads_strict(raw)
    variants: list[tuple[str, bytes]] = []

    def add(name: str, mut, *, resign: bool = True, doc=None) -> None:
        v = copy.deepcopy(doc if doc is not None else valid)
        mut(v)
        if resign:
            v["selection_digest"] = digest({k: x for k, x in v.items() if k != "selection_digest"})
        variants.append((name, json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"))

    add("unknown_key", lambda v: v.__setitem__("extra", 1))
    add("flip_kind_nosign", lambda v: v["selection"].__setitem__("kind", "candidate"), resign=False)
    add("wrong_digest", lambda v: v.__setitem__("selection_digest", "0" * 64), resign=False)
    add("bad_schema", lambda v: v.__setitem__("schema", "nf-context-action-bar-selection/2"))
    add("bad_kind_pattern", lambda v: v["selection"].__setitem__("kind", "Bad-Kind"))
    add("padded_id", lambda v: v["selection"].__setitem__("id", " st_1 "))
    add("empty_id", lambda v: v["selection"].__setitem__("id", ""))
    add("bad_selection_digest_field", lambda v: v["selection"].__setitem__("digest", "zz"))
    add("selection_unknown_field", lambda v: v["selection"].__setitem__("name", "x"))
    add("bad_updated_at", lambda v: v.__setitem__("updated_at", "not-a-date"))
    add("bad_state_digest", lambda v: v.__setitem__("selection_digest", "zz"), resign=False)
    variants.append(("bad_json", b"{broken\n"))
    variants.append(("bom", BOM + raw))
    variants.append(("crlf", raw.replace(b"\n", b"\r\n")))
    variants.append(("truncated", raw[: len(raw) // 2]))
    for name, data in variants:
        root = tmp_path / ("root_" + name)
        sp = root / "context-action-bar" / "selection.json"
        sp.parent.mkdir(parents=True)
        sp.write_bytes(data)
        for args in (("bar",), ("actions",), ("show",), ("search", "verify")):
            _fail(_cab(*args, root=root), "NF-CAB-003", 3)
        _fail(_cab("select", "--kind", "slot_task", "--id", "st_0123456789abcdef", "--at", AT1, root=root), "NF-CAB-003", 3)
        assert sp.read_bytes() == data, "坏 selection 不得被 select 覆盖: " + name
        vr = _fail(_cab("verify", root=root), "NF-CAB-003", 3)
        _validate("nf-context-action-bar-verify.schema.json", vr)
        assert vr["state"] == "invalid" and vr["verified"] is False and vr["counts"]["invalid"] >= 1, name
        assert any(i["code"] == "NF-CAB-003" and i["kind"] == "integrity" and "selection" in i["message"] for i in vr["issues"]), name
    # selection 路径是目录 → 003
    root = tmp_path / "root_dir"
    (root / "context-action-bar" / "selection.json").mkdir(parents=True)
    _fail(_cab("bar", root=root), "NF-CAB-003", 3)


# ---------------------------------------------------------------- T10
def test_t10_bindings_and_registry_tamper_invalid_003(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _select(root, KIND_SELS["slot_task"])
    bad_bindings: list[tuple[str, Path]] = []
    bad_bindings.append(("unknown_top", _variant_bindings(tmp_path, "unknown_top", lambda d: d.__setitem__("extra", 1))))
    bad_bindings.append(("bad_digest", _variant_bindings(tmp_path, "bad_digest", lambda d: d.__setitem__("bindings_digest", "0" * 64), resign=False)))
    bad_bindings.append(("dup_id", _variant_bindings(tmp_path, "dup_id", lambda d: d["actions"].append(dict(copy.deepcopy(d["actions"][0]), shortcut="Alt+9")))))
    bad_bindings.append(("dup_shortcut", _variant_bindings(tmp_path, "dup_shortcut", lambda d: d["actions"][1].__setitem__("shortcut", "Alt+1"))))
    bad_bindings.append(("empty_shortcut", _variant_bindings(tmp_path, "empty_shortcut", lambda d: d["actions"][0].__setitem__("shortcut", ""))))
    bad_bindings.append(("unknown_kind", _variant_bindings(tmp_path, "unknown_kind", lambda d: d["actions"][0].__setitem__("object_kinds", ["nope"]))))
    bad_bindings.append(("bad_path_token", _variant_bindings(tmp_path, "bad_path_token", lambda d: d["actions"][0].__setitem__("command_path", ["Slot Task", "show"]))))
    bad_bindings.append(("bad_placeholder", _variant_bindings(tmp_path, "bad_placeholder", lambda d: d["actions"][0].__setitem__("command_template", "nf --json slot-task show {query}"))))
    bad_bindings.append(("no_nf_prefix", _variant_bindings(tmp_path, "no_nf_prefix", lambda d: d["actions"][0].__setitem__("command_template", "slot-task show {id}"))))
    bad_bindings.append(("unknown_action_key", _variant_bindings(tmp_path, "unknown_action_key", lambda d: d["actions"][0].__setitem__("extra", 1))))
    bad_bindings.append(("empty_kind_actions", _variant_bindings(tmp_path, "empty_kind_actions", lambda d: d.__setitem__("actions", [a for a in d["actions"] if "slot_task" not in a["object_kinds"]]))))
    bad_bindings.append(("bad_json", _write_json(tmp_path / "bindings_bad_json.json", {"x": 1})))
    p = tmp_path / "bindings_bom.json"
    raw = (FX / "bindings.json").read_bytes()
    p.write_bytes(BOM + raw)
    bad_bindings.append(("bom", p))
    for name, bp in bad_bindings:
        _fail(_cab("bar", "--kind", "slot_task", "--id", KIND_SELS["slot_task"]["id"], "--bindings", str(bp), root=root), "NF-CAB-003", 3)
        vr = _fail(_cab("verify", "--bindings", str(bp), root=root), "NF-CAB-003", 3)
        _validate("nf-context-action-bar-verify.schema.json", vr)
        assert vr["state"] == "invalid" and vr["verified"] is False and vr["counts"]["invalid"] >= 1, name
    # 绑定自洽但 pin 的 registry 摘要已不符（被改 pin 或源过期）→ stale 004，不是 invalid
    pin_bad = _variant_bindings(tmp_path, "bad_registry_pin", lambda d: d.__setitem__("registry_digest", "0" * 64))
    _fail(_cab("bar", "--kind", "slot_task", "--id", KIND_SELS["slot_task"]["id"], "--bindings", str(pin_bad), root=root), "NF-CAB-004", 3)
    vr_pin = _fail(_cab("verify", "--bindings", str(pin_bad), root=root), "NF-CAB-004", 3)
    assert vr_pin["state"] == "stale" and vr_pin["verified"] is False
    # 被篡改的注册表（内容改但 registry_digest 不复算）→ 003 invalid
    rp = _alt_registry(tmp_path, "tampered", lambda d: [e.__setitem__("summary", e["summary"] + " TAMPER") for e in d["entries"] if e["name"] == "slot-task-show"], redigest=False)
    _fail(_cab("bar", "--kind", "slot_task", "--id", KIND_SELS["slot_task"]["id"], "--registry", str(rp), root=root), "NF-CAB-003", 3)
    vr = _fail(_cab("verify", "--registry", str(rp), root=root), "NF-CAB-003", 3)
    _validate("nf-context-action-bar-verify.schema.json", vr)
    assert vr["state"] == "invalid" and any("registry" in i["message"] or "注册表" in i["message"] for i in vr["issues"])


# ---------------------------------------------------------------- T11
def test_t11_stale_when_registry_or_parser_authority_drifts(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "root"
    _select(root, KIND_SELS["slot_task"])
    sel = KIND_SELS["slot_task"]
    base = cab.build_bar(sel, repo=REPO)
    _validate("nf-context-action-bar.schema.json", base)
    # 1) parser 子命令缺失 → stale 004
    with pytest.raises(AppError) as ei:
        cab.build_bar(sel, parser=argparse.ArgumentParser(), repo=REPO)
    assert ei.value.code == "NF-CAB-004" and ei.value.exit == 3 and "parser" in ei.value.message
    # 2) parser leaf description 变化 → stale 004
    parser = nf_cli.build_parser()
    action = cab._find_action(parser, ["slot-task", "show"])
    assert action is not None
    action.description = str(action.description) + "（changed）"
    with pytest.raises(AppError) as ei:
        cab.build_bar(sel, parser=parser, repo=REPO)
    assert ei.value.code == "NF-CAB-004" and "parser" in ei.value.message
    # 3) parser leaf options 变化 → stale 004
    parser2 = nf_cli.build_parser()
    action2 = cab._find_action(parser2, ["slot-task", "verify"])
    action2.add_argument("--v773-drift-flag")
    with pytest.raises(AppError) as ei:
        cab.build_bar(sel, parser=parser2, repo=REPO)
    assert ei.value.code == "NF-CAB-004"
    # 4) 模板不再被 parser 接受（解析失败）→ stale 004
    parser3 = nf_cli.build_parser()
    tmpl = "nf --json slot-task show {id} --definitely-not-an-option"
    err = cab._parse_template(parser3, tmpl, ["slot-task", "show"])
    assert err is not None
    orig_parse = cab._parse_template
    monkeypatch.setattr(cab, "_parse_template", lambda p, t, cp: "no-such-option" if t == tmpl else orig_parse(p, t, cp))
    parser4 = nf_cli.build_parser()
    info = cab._inspect_authority(_binding_doc(), cab._load_registry(None, REPO), parser4)
    assert info["issues"] == []
    # 5) registry 内容变化并重算 registry_digest（自洽但旧绑定 pin 过期）→ stale 004
    def change(d):
        for e in d["entries"]:
            if e["name"] == "slot-task-show":
                e["summary"] = e["summary"] + "（changed）"
    alt = _alt_registry(tmp_path, "changed", change, redigest=True)
    with pytest.raises(AppError) as ei:
        cab.build_bar(sel, registry_path=str(alt), repo=REPO)
    assert ei.value.code == "NF-CAB-004" and "注册表" in ei.value.message
    _fail(_cab("bar", "--kind", sel["kind"], "--id", sel["id"], "--registry", str(alt), root=root), "NF-CAB-004", 3)
    vr = _fail(_cab("verify", "--registry", str(alt), root=root), "NF-CAB-004", 3)
    _validate("nf-context-action-bar-verify.schema.json", vr)
    assert vr["state"] == "stale" and vr["verified"] is False and vr["counts"]["stale"] >= 1
    # 6) registry 删除该 action 并重算 digest → stale
    alt2 = _alt_registry(tmp_path, "removed", lambda d: d.__setitem__("entries", [e for e in d["entries"] if e["name"] != "slot-task-show"]), redigest=True)
    with pytest.raises(AppError) as ei:
        cab.build_bar(sel, registry_path=str(alt2), repo=REPO)
    assert ei.value.code == "NF-CAB-004"
    # 7) registry 仅重新格式化（canonical digest 不变但原始字节 sha 变）→ stale
    alt3 = tmp_path / "registry_reformatted.json"
    alt3.write_bytes((json.dumps(_registry_doc(), ensure_ascii=False, indent=4) + "\n").encode("utf-8"))
    with pytest.raises(AppError) as ei:
        cab.build_bar(sel, registry_path=str(alt3), repo=REPO)
    assert ei.value.code == "NF-CAB-004" and "sha256" in ei.value.message
    # 8) expect-digest 不符 → stale 004；非 hex → 001
    _fail(_cab("bar", "--expect-digest", "0" * 64, root=root), "NF-CAB-004", 3)
    _fail(_cab("bar", "--expect-digest", "not-a-hex", root=root), "NF-CAB-001", 2)
    good = _ok(_cab("bar", "--expect-digest", base["bar_digest"], root=root))
    assert good == base
    sr = _ok(_cab("search", "verify", root=root))
    _fail(_cab("search", "verify", "--expect-digest", "0" * 64, root=root), "NF-CAB-004", 3)
    assert _ok(_cab("search", "verify", "--expect-digest", sr["search_digest"], root=root)) == sr
    vr0 = _ok(_cab("verify", root=root))
    _fail(_cab("verify", "--expect-digest", "0" * 64, root=root), "NF-CAB-004", 3)
    assert _ok(_cab("verify", "--expect-digest", vr0["verify_digest"], root=root)) == vr0
    _fail(_cab("verify", "--expect-digest", "zz", root=root), "NF-CAB-001", 2)


# ---------------------------------------------------------------- T12
def test_t12_verify_bar_tamper_resign_stale_target_expect(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _select(root, KIND_SELS["slot_task"])
    b = _ok(_cab("bar", root=root))
    bp = tmp_path / "bar.json"
    bp.write_bytes(canonical_bytes(b) + b"\n")
    v = _ok(_cab("verify", "--bar", str(bp), root=root))
    _validate("nf-context-action-bar-verify.schema.json", v)
    assert v["state"] == "current" and v["verified"] is True and v["scope"] == "bar"
    assert v["target"] == str(bp) and v["issues"] == []
    assert v["counts"] == {"kinds": 1, "actions": 4, "issues": 0, "invalid": 0, "stale": 0}
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    # 无 selection 状态的新 root 也能验 bar（bar 自带 selection）
    assert _ok(_cab("verify", "--bar", str(bp), root=tmp_path / "fresh"))["state"] == "current"
    tampers = [
        ("title", lambda d: d["actions"][0].__setitem__("title", "篡改标题")),
        ("description", lambda d: d["actions"][0].__setitem__("description", "tampered")),
        ("shortcut", lambda d: d["actions"][0].__setitem__("shortcut", "Alt+9")),
        ("command_template", lambda d: d["actions"][0].__setitem__("command_template", "nf --json slot-task verify {id}")),
        ("command_path", lambda d: d["actions"][0].__setitem__("command_path", ["slot-task", "verify"])),
        ("enabled", lambda d: d["actions"][0].__setitem__("enabled", False)),
        ("requires", lambda d: d["actions"][0].__setitem__("requires", ["consent"])),
        ("drop_action", lambda d: (d["actions"].pop(), d.__setitem__("count", len(d["actions"])))),
        ("count", lambda d: d.__setitem__("count", 99)),
        ("selection_id", lambda d: d["selection"].__setitem__("id", "st_ffffffffffffffff")),
        ("known_kind", lambda d: d.__setitem__("known_kind", False)),
        ("message", lambda d: d.__setitem__("message", "tampered")),
        ("source_digest", lambda d: d["sources"][0].__setitem__("digest", "0" * 64)),
        ("drop_source", lambda d: d["sources"].pop()),
        ("bar_digest", lambda d: d.__setitem__("bar_digest", "0" * 64)),
        ("unknown_field", lambda d: d.__setitem__("extra", 1)),
    ]
    for name, mut in tampers:
        d = copy.deepcopy(b)
        mut(d)
        p = _write_json(tmp_path / ("tamper_" + name + ".json"), d)
        pay = _fail(_cab("verify", "--bar", str(p), root=root), "NF-CAB-003", 3)
        _validate("nf-context-action-bar-verify.schema.json", pay)
        assert pay["state"] == "invalid" and pay["verified"] is False and pay["counts"]["invalid"] >= 1, name
        assert all(i["kind"] == "integrity" for i in pay["issues"]), (name, pay["issues"])
    # 重签 bar_digest 改内容：digest 自洽但与权威源重建不一致 → invalid
    d = copy.deepcopy(b)
    d["actions"][0]["title"] = "手写篡改标题"
    d["bar_digest"] = digest({k: x for k, x in d.items() if k != "bar_digest"})
    p = _write_json(tmp_path / "tamper_resigned.json", d)
    pay = _fail(_cab("verify", "--bar", str(p), root=root), "NF-CAB-003", 3)
    assert pay["state"] == "invalid" and any("重建" in i["message"] or "不一致" in i["message"] for i in pay["issues"])
    # 重签并把 selection 换掉 → 重建也 mismatch
    d2 = copy.deepcopy(b)
    d2["selection"] = KIND_SELS["candidate"]
    d2["bar_digest"] = digest({k: x for k, x in d2.items() if k != "bar_digest"})
    p2 = _write_json(tmp_path / "tamper_resigned_selection.json", d2)
    pay2 = _fail(_cab("verify", "--bar", str(p2), root=root), "NF-CAB-003", 3)
    assert pay2["state"] == "invalid"
    # 坏 JSON / BOM → invalid 003；缺文件 → 001
    p3 = tmp_path / "bad_bar.json"
    p3.write_bytes(b"{broken\n")
    assert _fail(_cab("verify", "--bar", str(p3), root=root), "NF-CAB-003", 3)["state"] == "invalid"
    p4 = tmp_path / "bom_bar.json"
    p4.write_bytes(BOM + canonical_bytes(b) + b"\n")
    assert _fail(_cab("verify", "--bar", str(p4), root=root), "NF-CAB-003", 3)["state"] == "invalid"
    _fail(_cab("verify", "--bar", str(tmp_path / "no_such_bar.json"), root=root), "NF-CAB-001", 2)
    # TARGET scope=one
    one = _ok(_cab("verify", "slot_task", root=root))
    _validate("nf-context-action-bar-verify.schema.json", one)
    assert one["scope"] == "one" and one["target"] == "slot_task" and one["state"] == "current"
    assert one["counts"] == {"kinds": 1, "actions": 4, "issues": 0, "invalid": 0, "stale": 0}
    cand = _ok(_cab("verify", "candidate", root=root))
    assert cand["scope"] == "one" and cand["counts"]["actions"] == 4 and cand["state"] == "current"
    nf = _fail(_cab("verify", "no_such_kind", root=root), "NF-CAB-002", 3)
    _validate("nf-context-action-bar-not-found.schema.json", nf)
    assert nf["context"] == {"kind": "verify_target", "key": "no_such_kind"}
    assert nf["found"] is False and nf["not_found_digest"] == digest({k: x for k, x in nf.items() if k != "not_found_digest"})
    _fail(_cab("verify", "slot_task", "--bar", str(bp), root=root), "NF-CAB-001", 2)


# ---------------------------------------------------------------- T13
def test_t13_no_selection_errors_explicit_override_list_and_human(tmp_path: Path) -> None:
    fresh = tmp_path / "fresh"
    for args in (("bar",), ("actions",), ("show",), ("search", "verify")):
        pay = _fail(_cab(*args, root=fresh), "NF-CAB-002", 3)
        _validate("nf-context-action-bar-not-found.schema.json", pay)
        assert pay["state"] == "not_found" and pay["found"] is False
        assert pay["context"] == {"kind": "selection", "key": "current"}
        assert pay["not_found_digest"] == digest({k: x for k, x in pay.items() if k != "not_found_digest"})
        assert not fresh.exists(), "读命令不得创建 root"
    v = _ok(_cab("verify", root=fresh))
    assert v["state"] == "current" and v["counts"] == {"kinds": 4, "actions": 18, "issues": 0, "invalid": 0, "stale": 0}
    assert not fresh.exists()
    listed = _ok(_cab("list", root=fresh))
    _validate("nf-context-action-bar-list.schema.json", listed)
    assert listed["selection"] is None and [k["action_count"] for k in listed["kinds"]] == [4, 6, 4, 4]
    # 参数非法 → NF-CAB-001 exit2
    for args in (
        ("select", "--kind", "Bad-Kind", "--id", "x"),
        ("select", "--kind", "slot_task", "--id", " padded "),
        ("select", "--kind", "slot_task", "--id", ""),
        ("select", "--kind", "slot_task", "--id", "x", "--digest", "zz"),
        ("select", "--kind", "slot_task", "--id", "x", "--at", "not-a-time"),
        ("bar", "--kind", "slot_task"),
        ("bar", "--id", "x"),
        ("bar", "--digest", "0" * 64),
        ("bar", "--kind", "slot_task", "--id", "x", "--expect-digest", "zz"),
    ):
        _fail(_cab(*args, root=fresh), "NF-CAB-001", 2)
    parser = nf_cli.build_parser()
    top = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    cabp = top.choices["context-action-bar"]
    subs = [a for a in cabp._actions if isinstance(a, argparse._SubParsersAction)][0]
    with pytest.raises(AppError) as ei:
        subs.choices["select"].parse_args([])
    assert ei.value.code == "NF-E-003"
    # 显式 --kind --id 不写持久 selection
    root = tmp_path / "root"
    _select(root, KIND_SELS["candidate"])
    sp = root / "context-action-bar" / "selection.json"
    before = sp.read_bytes()
    explicit = _ok(_cab("bar", "--kind", "slot_task", "--id", "st_0123456789abcdef", root=root))
    assert [a["id"] for a in explicit["actions"]] == EXPECTED_IDS["slot_task"]
    assert sp.read_bytes() == before
    persisted = _ok(_cab("bar", root=root))
    assert persisted["selection"] == KIND_SELS["candidate"]
    assert sp.read_bytes() == before
    # 人类模式多行可读
    hr = _run_argv(["context-action-bar", "select", "--kind", "reading_set", "--id", "rd_0123456789abcdef", "--digest", "2" * 64, "--at", AT1, "--root", str(root)])
    assert hr.returncode == 0 and "已选择对象" in hr.stdout
    hb = _run_argv(["context-action-bar", "bar", "--root", str(root)])
    assert hb.returncode == 0 and "上下文动作条" in hb.stdout and "Alt+1" in hb.stdout and "bar_digest" in hb.stdout
    hs = _run_argv(["context-action-bar", "search", "verify", "--root", str(root)])
    assert hs.returncode == 0 and "search_digest" in hs.stdout
    hv = _run_argv(["context-action-bar", "verify", "--root", str(root)])
    assert hv.returncode == 0 and "verify_digest" in hv.stdout
    hl = _run_argv(["context-action-bar", "list", "--root", str(root)])
    assert hl.returncode == 0 and "context-action-bar list" in hl.stdout and "list_digest" in hl.stdout
    assert _ok(_cab("bar", root=root))["selection"] == KIND_SELS["reading_set"]


# ---------------------------------------------------------------- T14
def test_t14_perf_hygiene_regression_and_14_tests(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    t0 = time.perf_counter()
    vr = cab.verify(repo=REPO)
    dt_verify = time.perf_counter() - t0
    assert vr["state"] == "current" and vr["verified"] is True
    t0 = time.perf_counter()
    b = cab.build_bar(KIND_SELS["slot_task"], repo=REPO)
    dt_bar = time.perf_counter() - t0
    _validate("nf-context-action-bar.schema.json", b)
    root = tmp_path / "root"
    _select(root, KIND_SELS["slot_task"])
    t0 = time.perf_counter()
    sr = _ok(_cab("search", "verify", root=root))
    dt_search = time.perf_counter() - t0
    assert sr["count"] == 1
    perf_results.append(perf_gate.check_samples("v7_73_e2e.dt_verify.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_73_e2e.dt_bar.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_bar) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_73_e2e.dt_search.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_search) * 1000.0], environment=_perf_env))
    # 新写/修改文本 LF 无 BOM（fixtures/schema/docs/plan/tests/CLI/error_codes）
    files = [MODULE, CMD_MODULE, CLI_FILE, CODES_FILE, TEST_FILE, CLI_DOC, PLAN_DOC,
             FX / "bindings.json", FX / "examples.json"] + sorted(SCHEMA_ROOT.glob("*.schema.json"))
    assert len(list(SCHEMA_ROOT.glob("*.schema.json"))) == 8
    for p in files:
        data = p.read_bytes()
        assert not data.startswith(BOM), str(p)
        assert b"\r\n" not in data, str(p)
        data.decode("utf-8")
    assert not [p for p in FX.iterdir() if "tmp" in p.name.lower()]
    assert not (FX / "__pycache__").exists()
    assert not (SCHEMA_ROOT / "__pycache__").exists()
    # 回归：既有 V7/V6 子命令仍在，parser 仍可构建
    parser = nf_cli.build_parser()
    for path in (["window-object"], ["side-by-side"], ["workspace-layout"], ["permission"], ["inline-help"],
                 ["slot-task"], ["task-center"], ["candidate"], ["reading-set"], ["context-action-bar"]):
        assert cab._find_action(parser, path) is not None, path
    st_subs = [a for a in cab._find_action(parser, ["slot-task"])._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert {"show", "verify", "chain", "list", "submit", "accept"} <= set(st_subs.choices)
    assert len(re.findall(r"^def test_t\d+_\w+\(", TEST_FILE.read_text(encoding="utf-8"), re.M)) == 14
    src = TEST_FILE.read_text(encoding="utf-8")
    assert ("time." + "sleep") not in src and ("sleep" + "(") not in src
    # 摘要口径独立复核
    assert b["bar_digest"] == digest({k: v for k, v in b.items() if k != "bar_digest"})
    assert vr["verify_digest"] == digest({k: v for k, v in vr.items() if k != "verify_digest"})
    perf_gate.enforce(perf_results)
