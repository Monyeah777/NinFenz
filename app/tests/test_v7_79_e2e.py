"""V7-79 做法包（nf-recipe-pack/1）e2e（14 道）。

覆盖：10 份 closed schema / 7 错误码 / 7 子命令 / 纯 Python / docs §141 / plan §10；
fixtures 最终 LF 字节摘要与 examples 重放；manifest closed schema 与 digest 规则；
SemVer 比较与 range、依赖自动安装、最高版/指定版/幂等；缺依赖/无满足版本/item requires 缺失零写；
同 item 异 digest 冲突详情+原子零写（含带新依赖不 partial）；依赖约束冲突/已装版本冲突说明；
list/show/search/过滤/只读不建 root；四类 run 确定性与失败校验；同 id 同 digest 共享 providers；
反向依赖阻断、先卸依赖后整包清、无关 pack/items 字节保持与共享 item 安全；
store tamper 变体 invalid、manifest tamper 001、source stale/恢复、expect-digest；CLI 子进程/human/性能/hygiene/回归。

全程 in-process CLI（仅 T14 少量子进程），无 sleep/重试/长等待。
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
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
from nf_app import recipe_pack as rp  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "recipe_pack"
BUNDLES = FX / "bundles"
SCHEMA_ROOT = SCHEMA_DIR / "recipe_pack"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-79_RECIPE_PACK_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "recipe_pack.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "recipe_pack_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = bytes([0xEF, 0xBB, 0xBF])
NL = bytes([10])
NL_S = chr(10)
RPL = "rpk_"

SCHEMA_NAMES = [
    "nf-recipe-pack.schema.json",
    "nf-recipe-pack-store.schema.json",
    "nf-recipe-pack-install.schema.json",
    "nf-recipe-pack-list.schema.json",
    "nf-recipe-pack-show.schema.json",
    "nf-recipe-pack-search.schema.json",
    "nf-recipe-pack-run.schema.json",
    "nf-recipe-pack-uninstall.schema.json",
    "nf-recipe-pack-conflict.schema.json",
    "nf-recipe-pack-verify.schema.json",
]
RESULT_SCHEMAS = {
    "nf-recipe-pack-install/1": "nf-recipe-pack-install.schema.json",
    "nf-recipe-pack-list/1": "nf-recipe-pack-list.schema.json",
    "nf-recipe-pack-show/1": "nf-recipe-pack-show.schema.json",
    "nf-recipe-pack-search/1": "nf-recipe-pack-search.schema.json",
    "nf-recipe-pack-run/1": "nf-recipe-pack-run.schema.json",
    "nf-recipe-pack-uninstall/1": "nf-recipe-pack-uninstall.schema.json",
    "nf-recipe-pack-conflict/1": "nf-recipe-pack-conflict.schema.json",
    "nf-recipe-pack-verify/1": "nf-recipe-pack-verify.schema.json",
}
ERROR_CODES = ["NF-RPK-001", "NF-RPK-002", "NF-RPK-003", "NF-RPK-004", "NF-RPK-005", "NF-RPK-006", "NF-RPK-007"]
SUBCOMMANDS = ["install", "list", "show", "search", "run", "uninstall", "verify"]
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python",
    "test_t02_fixtures_lf_bytes_examples_replay",
    "test_t03_manifest_schema_closed_and_digest_rules",
    "test_t04_semver_ranges_and_dependency_auto_install",
    "test_t05_missing_or_unsatisfied_dependency_zero_write",
    "test_t06_same_item_diff_digest_conflict_details_zero_atomic",
    "test_t07_incompatible_dependency_constraints_explained",
    "test_t08_installed_visible_list_show_search",
    "test_t09_run_all_four_kinds_deterministic_results",
    "test_t10_same_item_same_digest_shared_allowed",
    "test_t11_uninstall_whole_pack_and_reverse_dependency_block",
    "test_t12_unrelated_pack_untouched_and_shared_item_safety",
    "test_t13_tamper_store_invalid_and_source_stale",
    "test_t14_cli_human_help_readonly_perf_hygiene_regression_exactly_14",
]
VALIDATORS: dict = {}
PARSER = None


# ---------------------------------------------------------------- schema / CLI helpers
def _v(name: str):
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(loads_strict((SCHEMA_ROOT / name).read_bytes()))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    errs = sorted(_v(name).iter_errors(value), key=lambda e: list(e.path))
    assert not errs, "%s 校验失败: %s" % (name, "; ".join(str(e.message) + " at /" + "/".join(str(p) for p in e.path) for e in errs[:4]))


def _invalid(name: str, value: object) -> None:
    assert not _v(name).is_valid(value), "schema %s 不应接受该坏形状: %s" % (name, str(value)[:300])


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert NL_S not in text, "--json 必须是单行 JSON: %r" % text[:300]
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


def _rp_argv(args: tuple, root) -> list[str]:
    argv = ["--json", "recipe-pack", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return argv


def _ok(*args: str, root=None) -> dict:
    env = _run_raw(_rp_argv(args, root)).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    r = env["result"]
    if isinstance(r, dict) and r.get("schema") in RESULT_SCHEMAS:
        _validate(RESULT_SCHEMAS[r["schema"]], r)
        _check_result_digest(r)
    return r


def _rej(code: str, *args: str, root=None, exit_code: int | None = None, verify_state: str | None = None) -> dict:
    env = _run_raw(_rp_argv(args, root)).envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    assert env["error"]["code"] == code, (args, env["error"])
    assert env["error"]["message"] and env["error"]["fix"]
    if exit_code is not None:
        assert env["exit"] == exit_code, (args, env["exit"], exit_code)
    res = env["result"]
    if code in ("NF-RPK-005", "NF-RPK-006", "NF-RPK-007"):
        assert isinstance(res, dict) and res.get("schema") == "nf-recipe-pack-conflict/1", res
        _validate("nf-recipe-pack-conflict.schema.json", res)
        _check_result_digest(res)
        assert res["blocked"] is True and res["conflicts"], res
    if code in ("NF-RPK-003", "NF-RPK-004"):
        assert isinstance(res, dict) and res.get("schema") == "nf-recipe-pack-verify/1", res
        _validate("nf-recipe-pack-verify.schema.json", res)
        _check_result_digest(res)
        assert res["verified"] is False and res["issues"], res
        if verify_state is not None:
            assert res["state"] == verify_state, res["state"]
    return env


def _check_result_digest(r: dict) -> None:
    body = {k: v for k, v in r.items() if k != "result_digest"}
    assert r.get("result_digest") == sha256_hex(canonical_bytes(body) + NL), r.get("schema")


def _assert_closed(node: object) -> None:
    if isinstance(node, dict):
        if node.get("type") == "object" and "properties" in node:
            assert node.get("additionalProperties") is False, node
            props = set(node["properties"])
            req = set(node.get("required", []))
            assert req <= props, (req - props)
        for v in node.values():
            _assert_closed(v)
    elif isinstance(node, list):
        for v in node:
            _assert_closed(v)


def _import_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                out.add("__relative__")
            elif node.module:
                out.add(node.module.split(".")[0])
    return out


def _test_names() -> list[str]:
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    return [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]


# ---------------------------------------------------------------- data helpers
def _manifest(rel: str) -> dict:
    return loads_strict((BUNDLES / rel / "pack.json").read_bytes())


def _copy_bundle(tmp_path: Path, name: str = "bundle") -> Path:
    dst = tmp_path / name
    shutil.copytree(BUNDLES, dst)
    return dst


def _write_pack_file(bundle: Path, rel: str, manifest: dict) -> None:
    (bundle / rel / "pack.json").write_bytes(canonical_bytes(manifest) + NL)


def _resign_item(manifest: dict, iid: str) -> None:
    for it in manifest["items"]:
        if it["id"] == iid:
            it["digest"] = rp.compute_item_digest(it["id"], it["kind"], it["name"], it["version"], it["payload"])


def _store_path(root: Path) -> Path:
    return root / "recipe-pack" / "store.json"


def _store(root: Path) -> dict:
    return loads_strict(_store_path(root).read_bytes())


def _write_store_raw(root: Path, state: dict) -> None:
    _store_path(root).write_bytes(canonical_bytes(state) + NL)


def _reseal(st: dict) -> dict:
    out = copy.deepcopy(st)
    out["state_digest"] = rp.compute_state_digest(out)
    return out


def _files(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): sha256_hex(p.read_bytes()) for p in sorted(root.rglob("*")) if p.is_file()}


def _vars_file(tmp_path: Path, name: str, obj: object) -> Path:
    p = tmp_path / name
    p.write_bytes(canonical_bytes(obj) + NL)
    return p


def _install(root, pack: str, *extra: str) -> dict:
    return _ok("install", pack, "--source", str(BUNDLES), *extra, root=root)


# ================================================================ T01
def test_t01_schemas_errorcodes_cli_docs_pure_python() -> None:
    assert len(SCHEMA_NAMES) == 10
    for name in SCHEMA_NAMES:
        p = SCHEMA_ROOT / name
        assert p.is_file(), name
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), name
        obj = loads_strict(raw)
        assert obj.get("$schema") == "https://json-schema.org/draft/2020-12/schema", name
        Draft202012Validator.check_schema(obj)
        _assert_closed(obj)
    # 4 top-level manifest/store + result schemas are all registered in module constants
    schema_consts = {rp.PACK_SCHEMA, rp.STORE_SCHEMA, rp.INSTALL_SCHEMA, rp.LIST_SCHEMA, rp.SHOW_SCHEMA, rp.SEARCH_SCHEMA,
                     rp.RUN_SCHEMA, rp.UNINSTALL_SCHEMA, rp.VERIFY_SCHEMA, rp.CONFLICT_SCHEMA}
    assert len(schema_consts) == 10
    assert {v for v in RESULT_SCHEMAS} == schema_consts - {rp.PACK_SCHEMA, rp.STORE_SCHEMA}

    codes = {c["code"]: c for c in loads_strict(CODES_FILE.read_bytes())["codes"]}
    exits = {"NF-RPK-001": 2, "NF-RPK-002": 3, "NF-RPK-003": 3, "NF-RPK-004": 3, "NF-RPK-005": 3, "NF-RPK-006": 3, "NF-RPK-007": 3}
    for code in ERROR_CODES:
        assert code in codes, code
        assert codes[code]["severity"] == "error" and codes[code]["exit"] == exits[code], (code, codes[code]["exit"])
        assert codes[code]["message"] and codes[code]["fix"]
        assert code in MODULE.read_text(encoding="utf-8"), code
    assert isinstance(codes["NF-RPK-001"]["message"], str) and "recipe-pack" in codes["NF-RPK-003"]["message"]

    # CLI help registers 7 subcommands
    h = _run_raw(["recipe-pack", "--help"])
    assert h.returncode == 0, h.stderr[:300]
    for sub in SUBCOMMANDS:
        assert sub in h.stdout, sub
    assert "nf-recipe-pack/1" in h.stdout
    # parser accepts each subcommand and attaches a handler
    parser = PARSER or nf_cli.build_parser()
    samples = [
        ["recipe-pack", "install", "rpk_x", "--source", "s"],
        ["recipe-pack", "list"],
        ["recipe-pack", "show", "x"],
        ["recipe-pack", "search", "q"],
        ["recipe-pack", "run", "x"],
        ["recipe-pack", "uninstall", "rpk_x"],
        ["recipe-pack", "verify"],
    ]
    for argv in samples:
        ns = parser.parse_args(argv)
        assert callable(ns.func), argv

    # docs §141 / plan §10 (LF)
    cli_doc_raw = CLI_DOC.read_bytes()
    plan_raw = PLAN_DOC.read_bytes()
    assert b"\r" not in cli_doc_raw and b"\r" not in plan_raw
    cli_doc = cli_doc_raw.decode("utf-8")
    plan = plan_raw.decode("utf-8")
    assert "## 141. `nf recipe-pack`" in cli_doc
    for sub in SUBCOMMANDS:
        assert ("recipe-pack " + sub) in cli_doc or ("`" + sub) in cli_doc
    for needle in ["nf-recipe-pack/1", "nf-recipe-pack-store/1", "NF-RPK-001", "NF-RPK-007", "item_digest_conflict", "reverse_dependency", "stale"]:
        assert needle in cli_doc, needle
    assert "## 10." in plan and "V7-79 收口" in plan
    assert "S1" in plan and "S5" in plan

    # pure Python: allowed imports only (stdlib + relative)
    assert _import_roots(MODULE) <= {"__future__", "__relative__", "copy", "os", "re", "datetime", "pathlib", "typing"}, _import_roots(MODULE)
    assert _import_roots(CMD_MODULE) <= {"__future__", "os", "pathlib", "__relative__"}, _import_roots(CMD_MODULE)
    mod_text = MODULE.read_text(encoding="utf-8")
    for banned in ["import requests", "subprocess", "urllib", "socket", "import jsonschema", "openai", "anthropic"]:
        assert banned not in mod_text, banned
    for honest in ["real_ai", "real_conversion", "未接 Rust op", "未做"]:
        assert honest in mod_text or honest in cli_doc, honest

    names = _test_names()
    assert names == EXPECTED_TESTS and len(names) == 14, (names, len(names))


# ================================================================ T02
def test_t02_fixtures_lf_bytes_examples_replay(tmp_path: Path) -> None:
    ex_raw = (FX / "examples.json").read_bytes()
    assert not ex_raw.startswith(BOM) and b"\r" not in ex_raw and ex_raw.endswith(NL)
    ex = loads_strict(ex_raw)
    assert canonical_bytes(ex) + NL == ex_raw
    assert ex["schema"] == rp.EXAMPLES_SCHEMA and ex["bundle"] == "bundles"
    assert ex["expected"]["pack_count"] == len(ex["packs"]) == 15
    disk = sorted(BUNDLES.glob("*/*/pack.json"))
    assert len(disk) == 15
    rows = {row["path"]: row for row in ex["packs"]}
    assert set(rows) == {p.relative_to(FX).as_posix() for p in disk}
    pack_ids = set()
    item_files = {}
    for p in disk:
        rel = p.relative_to(FX).as_posix()
        raw = p.read_bytes()
        row = rows[rel]
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), rel
        assert row["sha256"] == sha256_hex(raw) and row["bytes"] == len(raw), rel
        m = loads_strict(raw)
        assert canonical_bytes(m) + NL == raw, rel
        _validate("nf-recipe-pack.schema.json", m)
        assert m["pack_digest"] == rp.compute_pack_digest(m) == row["pack_digest"], rel
        assert rel == "bundles/%s/%s/pack.json" % (m["id"], m["version"]), rel
        pack_ids.add(m["id"])
        # items sorted by id; digests recomputed from final LF disk bytes / payload files
        assert [it["id"] for it in m["items"]] == sorted(it["id"] for it in m["items"]), rel
        assert [d["pack"] for d in m["dependencies"]] == sorted(d["pack"] for d in m["dependencies"]), rel
        for it in m["items"]:
            if "path" in it:
                f = p.parent / it["path"]
                frel = f.relative_to(FX).as_posix()
                fraw = f.read_bytes()
                assert fraw.startswith(b"{") and fraw.endswith(NL) and b"\r" not in fraw, frel
                payload = loads_strict(fraw)
                assert canonical_bytes(payload) + NL == fraw, frel
                item_files[frel] = {"sha256": sha256_hex(fraw), "bytes": len(fraw)}
                assert it["digest"] == rp.compute_item_digest(it["id"], it["kind"], it["name"], it["version"], payload), frel
            else:
                assert it["digest"] == rp.compute_item_digest(it["id"], it["kind"], it["name"], it["version"], it["payload"]), (rel, it["id"])
        kinds = {it["kind"] for it in m["items"]}
        assert kinds <= set(rp.KINDS)
    assert len(pack_ids) == 12
    assert pack_ids == set(ex["expected"]["pack_ids"])
    assert {r["path"] for r in ex["item_files"]} == set(item_files) and len(item_files) == 2
    for row in ex["item_files"]:
        assert row["sha256"] == item_files[row["path"]]["sha256"] and row["bytes"] == item_files[row["path"]]["bytes"]
    # all four kinds present across fixture bundle
    every_kind = {it["kind"] for m in [loads_strict(p.read_bytes()) for p in disk] for it in m["items"]}
    assert every_kind == set(rp.KINDS)

    # examples replay: install review → 3 packs auto, 16 items, shared 2
    root = tmp_path / "root"
    inst = _ok("install", "rpk_review", "--source", str(BUNDLES), "--at", "2026-12-19T16:10:00Z", "--by", "fixture", root=root)
    exp = ex["expected"]
    ri = exp["review_install"]
    assert [p["id"] for p in inst["new_packs"]] == ri["new_packs"] == ["rpk_base", "rpk_publish", "rpk_review"]
    assert inst["items"]["shared"] == ri["shared_items"] == ["c_len", "rcp_outline"]
    assert len(inst["items"]["added"]) == ri["added_count"]
    for np in inst["new_packs"]:
        assert np["role"] == ("requested" if np["id"] == "rpk_review" else "dependency")
    lst = _ok("list", root=root)
    assert lst["item_count"] == ri["item_count"] == 16 and lst["count"] == ri["pack_count_installed"] == 3
    for iid, want in exp["run_status"].items():
        r = _ok("run", iid, root=root)
        assert r["status"] == want, (iid, r["status"], want)
        assert r["mode"] == exp["run_modes"][iid], iid
    tr = _ok("run", "tpl_outline", root=root)
    assert tr["status"] == exp["tpl_outline"]["status"] == "passed"
    assert tr["mode"] == exp["tpl_outline"]["mode"] == "render"
    assert tr["output"]["rendered_chars"] == exp["tpl_outline"]["rendered_chars"] == 102
    assert [c["item"] for c in tr["output"]["checks"]] == exp["tpl_outline"]["check_items"] == ["c_len"]
    assert tr["result_digest"] == exp["tpl_outline"]["result_digest"]
    assert _ok("run", "c_len", "--text", "超" * 1201, root=root)["status"] == exp["constraint_fail_status"] == "failed"
    vf = _vars_file(tmp_path, "vars_fail.json", {"title": "长提纲", "author": "NF 团队", "tone": "formal", "sections": "长" * 1201})
    assert _ok("run", "tpl_outline", "--vars", str(vf), root=root)["status"] == exp["template_check_fail_status"] == "failed"
    v = _ok("verify", root=root)
    assert v["state"] == "current" and v["verified"] is True and v["issues"] == []
    assert v["state_digest"] == inst["state_digest"] and v["counts"]["packs"] == 3 and v["counts"]["items"] == 16
    # conflict example
    _rej("NF-RPK-005", "install", "rpk_altbase", "--source", str(BUNDLES), root=root)


# ================================================================ T03
def test_t03_manifest_schema_closed_and_digest_rules(tmp_path: Path) -> None:
    base = _manifest("rpk_base/1.2.0")
    _validate("nf-recipe-pack.schema.json", base)
    pub = _manifest("rpk_publish/1.2.0")
    _validate("nf-recipe-pack.schema.json", pub)
    # bad shapes rejected by closed schema
    for key in ["schema", "id", "name", "version", "items", "dependencies", "created_at", "by", "pack_digest"]:
        b = copy.deepcopy(base)
        b.pop(key)
        _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["unexpected"] = True; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["schema"] = "nf-recipe-pack/2"; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["id"] = "base"; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["version"] = "1.2"; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["items"] = []; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["items"][0]["kind"] = "tool"; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["items"][0]["extra"] = 1; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); del b["items"][0]["digest"]; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["items"][0]["path"] = "items/x.json"; _invalid("nf-recipe-pack.schema.json", b)  # payload+path 同时
    b = copy.deepcopy(base); del b["items"][0]["payload"]; _invalid("nf-recipe-pack.schema.json", b)  # 两者都无
    b = copy.deepcopy(base); b["items"][0]["path"] = "../evil.json"; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["items"][0]["requires"] = []; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(pub); b["dependencies"][0]["range"] = ""; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(pub); b["dependencies"][0]["extra"] = 1; _invalid("nf-recipe-pack.schema.json", b)
    b = copy.deepcopy(base); b["description"] = ""; _invalid("nf-recipe-pack.schema.json", b)

    # digest formulas: payload path item digest == canonical payload loaded from final LF file
    style_file = BUNDLES / "rpk_base" / "1.2.0" / "items" / "rcp_style.json"
    style_item = next(it for it in base["items"] if it["id"] == "rcp_style")
    style_payload = loads_strict(style_file.read_bytes())
    assert style_item["path"] == "items/rcp_style.json"
    assert style_item["digest"] == rp.compute_item_digest("rcp_style", "recipe", style_item["name"], style_item["version"], style_payload)
    assert style_file.read_bytes() == canonical_bytes(style_payload) + NL
    clen = next(it for it in base["items"] if it["id"] == "c_len")
    assert clen["digest"] == rp.compute_item_digest("c_len", "constraint", clen["name"], "1.2.0", clen["payload"])
    assert base["pack_digest"] == rp.compute_pack_digest(base) == sha256_hex(canonical_bytes({k: v for k, v in base.items() if k != "pack_digest"}) + NL)

    # engine-level semantic rejections from a mutated temp bundle (each mutation on distinct pack files)
    bundle = _copy_bundle(tmp_path)

    def rejects(rel: str, mutate, raw: bytes | None = None) -> None:
        m = _manifest(rel)
        mutate(m)
        if raw is None:
            _write_pack_file(bundle, rel, m)
        else:
            (bundle / rel / "pack.json").write_bytes(raw(m))
        with pytest.raises(AppError) as ei:
            rp.load_bundle(bundle)
        assert ei.value.code == "NF-RPK-001", (rel, ei.value.code, ei.value.message)

    # 1. item payload changed without item digest → digest mismatch
    rejects("rpk_base/1.0.0", lambda m: m["items"][0]["payload"].__setitem__("limit", 999))
    # 2. description changed without pack_digest → pack_digest mismatch
    rejects("rpk_base/2.0.0", lambda m: m.__setitem__("description", "未重签描述"))
    # 3. items not sorted by id (+ resealed)
    def swap_items(m):
        m["items"][0], m["items"][1] = m["items"][1], m["items"][0]
        m["pack_digest"] = rp.compute_pack_digest(m)
    rejects("rpk_extra/1.0.0", swap_items)
    # 4. duplicate item id (+ resealed)
    def dup_id(m):
        m["items"][1]["id"] = m["items"][0]["id"]
        m["pack_digest"] = rp.compute_pack_digest(m)
    rejects("rpk_altbase/1.0.0", dup_id)
    # 5. self dependency (+ resealed)
    def self_dep(m):
        m["dependencies"].append({"pack": "rpk_modern", "range": "*"})
        m["pack_digest"] = rp.compute_pack_digest(m)
    rejects("rpk_modern/1.0.0", self_dep)
    # 6. invalid SemVer range (+ resealed)
    def bad_range(m):
        m["dependencies"][0]["range"] = ">=1.0.0 <"
        m["pack_digest"] = rp.compute_pack_digest(m)
    rejects("rpk_missing_dep/1.0.0", bad_range)
    # 7. CRLF raw
    rejects("rpk_news_a/1.0.0", lambda m: None, raw=lambda m: (canonical_bytes(m) + NL).replace(NL, b"\r\n"))
    # 8. non-canonical pretty JSON
    rejects("rpk_news_a/1.1.0", lambda m: None, raw=lambda m: (json.dumps(m, ensure_ascii=False, indent=2) + NL_S).encode("utf-8"))
    # 9. extra field inside item (+ resealed)
    def extra_item_key(m):
        m["items"][0]["extra"] = 1
        m["pack_digest"] = rp.compute_pack_digest(m)
    rejects("rpk_bad_range_dep/1.0.0", extra_item_key)
    # 10. recipe payload semantic invalid (steps empty) with item digest + pack digest resealed
    def bad_recipe(m):
        m["items"][0]["payload"] = {"steps": []}
        _resign_item(m, m["items"][0]["id"])
        m["pack_digest"] = rp.compute_pack_digest(m)
    rejects("rpk_bad_item_req/1.0.0", bad_recipe)
    # 11. template placeholders mismatch with item digest + pack digest resealed
    def bad_template(m):
        it = next(x for x in m["items"] if x["id"] == "tpl_outline")
        it["payload"]["placeholders"] = ["title"]
        it["digest"] = rp.compute_item_digest(it["id"], it["kind"], it["name"], it["version"], it["payload"])
        m["pack_digest"] = rp.compute_pack_digest(m)
    rejects("rpk_publish/1.2.0", bad_template)

    # CLI install with invalid manifest → NF-RPK-001 zero write (root not created)
    bad_root = tmp_path / "badroot"
    _rej("NF-RPK-001", "install", "rpk_base", "--version", "1.0.0", "--source", str(bundle), root=bad_root)
    assert not bad_root.exists()
    assert not list(tmp_path.rglob("*.tmp"))


# ================================================================ T04
def test_t04_semver_ranges_and_dependency_auto_install(tmp_path: Path) -> None:
    # SemVer 2.0.0 precedence & validation
    assert rp.compare_versions("1.0.0", "1.0.0") == 0
    assert rp.compare_versions("1.0.0-alpha", "1.0.0") == -1
    order = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"]
    for a, b in zip(order, order[1:]):
        assert rp.compare_versions(a, b) == -1, (a, b)
        assert rp.compare_versions(b, a) == 1
    assert rp.compare_versions("1.0.0+abc", "1.0.0+xyz") == 0
    assert rp.compare_versions("2.0.0", "10.0.0") == -1
    for good in ["0.0.0", "1.2.3", "1.2.3-alpha.1", "1.2.3+build.5", "1.2.3-beta.2+exp"]:
        assert rp.semver_valid(good), good
    for bad in ["1.2", "01.2.3", "1.02.3", "1.2.03", "1.2.3-01", "v1.2.3", "1.2.3.4", "", None]:
        assert not rp.semver_valid(bad), bad

    # ranges
    yes = [("1.2.0", ">=1.0.0 <2.0.0"), ("1.0.0", ">=1.0.0 <2.0.0"), ("1.9.9", ">=1.0.0 <2.0.0"),
           ("1.2.0", "^1.2.0"), ("1.9.9", "^1.2.0"), ("0.2.5", "^0.2.3"), ("0.0.3", "^0.0.3"),
           ("1.2.5", "~1.2.3"), ("5.0.0", "*"), ("2.0.0", ">=2.0.0"), ("0.9.0", "<1.0.0 || >=2.0.0"),
           ("2.1.0", "<1.0.0 || >=2.0.0"), ("1.2.0", ">=1.0.0 <=1.2.0"), ("1.5.0-beta", ">=1.0.0 <2.0.0")]
    for ver, rng in yes:
        assert rp.range_satisfies(ver, rng) is True, (ver, rng)
    no = [("2.0.0", ">=1.0.0 <2.0.0"), ("0.9.9", ">=1.0.0 <2.0.0"), ("2.0.0", "^1.2.0"), ("1.3.0", "~1.2.3"),
          ("1.0.0", ">1.0.0"), ("0.3.0", "^0.2.3"), ("0.0.4", "^0.0.3"), ("1.2.0", ">=2.0.0"),
          ("1.9.0", "<1.0.0 || >=2.0.0"), ("1.3.0", ">=1.0.0 <=1.2.0")]
    for ver, rng in no:
        assert rp.range_satisfies(ver, rng) is False, (ver, rng)
    for bad_range in ["", ">=1.0.0 <=", "1.2", ">=1.0.0 ||", "|| >=1.0.0", ">=1.0.0  >=2.0.0 x", ">=1.0.0-01"]:
        with pytest.raises(ValueError):
            rp.parse_range(bad_range)

    # install publish → auto installs base 1.2.0 (not 2.0.0)
    root = tmp_path / "r1"
    r = _ok("install", "rpk_publish", "--source", str(BUNDLES), "--at", "2026-12-20T01:30:00Z", "--by", "tester", root=root)
    assert [p["id"] for p in r["new_packs"]] == ["rpk_base", "rpk_publish"]
    by = {p["id"]: p for p in r["new_packs"]}
    assert by["rpk_base"]["version"] == "1.2.0" and by["rpk_base"]["role"] == "dependency"
    assert by["rpk_publish"]["version"] == "1.2.0" and by["rpk_publish"]["role"] == "requested"
    assert r["changed"] is True and r["written"] is True and r["already"] is False
    assert r["items"]["shared"] == ["c_len"]
    assert r["installed_total"] == 2 and r["history_count"] == 2
    lst = _ok("list", root=root)
    assert [(p["id"], p["version"]) for p in lst["packs"]] == [("rpk_base", "1.2.0"), ("rpk_publish", "1.2.0")]
    assert all(p["installed_at"] == "2026-12-20T01:30:00Z" and p["by"] == "tester" for p in lst["packs"])
    assert lst["state_digest"] == r["state_digest"]
    assert "rpk_base@2.0.0" not in json.dumps(lst, ensure_ascii=False)

    # no --version → highest SemVer (base 2.0.0); same pack other version blocked 005
    root2 = tmp_path / "r2"
    r2 = _install(root2, "rpk_base")
    assert [p["id"] for p in r2["new_packs"]] == ["rpk_base"] and r2["new_packs"][0]["version"] == "2.0.0"
    before = _store_path(root2).read_bytes()
    env = _rej("NF-RPK-005", "install", "rpk_base", "--version", "1.0.0", "--source", str(BUNDLES), root=root2)
    c0 = env["result"]["conflicts"][0]
    assert c0["kind"] == "pack_version_conflict" and c0["installed_version"] == "2.0.0" and c0["requested_version"] == "1.0.0"
    assert _store_path(root2).read_bytes() == before

    # explicit --version 1.0.0 then no-version repeat stays 1.0.0 (already idempotent, no upgrade)
    root3 = tmp_path / "r3"
    r3 = _ok("install", "rpk_base", "--version", "1.0.0", "--source", str(BUNDLES), root=root3)
    assert r3["new_packs"][0]["version"] == "1.0.0"
    before3 = _store_path(root3).read_bytes()
    r3b = _ok("install", "rpk_base", "--source", str(BUNDLES), root=root3)
    assert r3b["already"] is True and r3b["changed"] is False and r3b["written"] is False and r3b["new_packs"] == []
    assert r3b["state_digest"] == r3["state_digest"] and _store_path(root3).read_bytes() == before3

    # news_a: highest 1.1.0 with base 1.2.0
    root4 = tmp_path / "r4"
    r4 = _install(root4, "rpk_news_a")
    assert [(p["id"], p["version"]) for p in r4["new_packs"]] == [("rpk_base", "1.2.0"), ("rpk_news_a", "1.1.0")]

    # bad tokens / unknown pack / unknown version / missing source → zero write
    root5 = tmp_path / "r5"
    _rej("NF-RPK-002", "install", "rpk_nope", "--source", str(BUNDLES), root=root5)
    _rej("NF-RPK-002", "install", "rpk_base", "--version", "9.9.9", "--source", str(BUNDLES), root=root5)
    _rej("NF-RPK-001", "install", "Base", "--source", str(BUNDLES), root=root5)
    _rej("NF-RPK-001", "install", "rpk_base", "--version", "1.2", "--source", str(BUNDLES), root=root5)
    _rej("NF-RPK-001", "install", "rpk_base", "--source", str(tmp_path / "no-such-bundle"), root=root5)
    assert not root5.exists()


# ================================================================ T05
def test_t05_missing_or_unsatisfied_dependency_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "r_missing"
    env = _rej("NF-RPK-006", "install", "rpk_missing_dep", "--source", str(BUNDLES), root=root)
    c = env["result"]["conflicts"][0]
    assert c["kind"] == "dependency_missing" and c["pack"] == "rpk_ghost"
    assert c["constraints"] == [{"from": "rpk_missing_dep", "range": "^1.0.0"}]
    assert env["result"]["state_digest"] is None and "rpk_ghost" in env["error"]["message"]
    assert not root.exists(), "失败安装不得创建 root"

    env = _rej("NF-RPK-006", "install", "rpk_bad_range_dep", "--source", str(BUNDLES), root=root)
    c = env["result"]["conflicts"][0]
    assert c["kind"] == "dependency_version_unavailable" and c["pack"] == "rpk_base"
    assert c["available_versions"] == ["2.0.0", "1.2.0", "1.0.0"]
    assert c["constraints"] == [{"from": "rpk_bad_range_dep", "range": ">=9.0.0"}]
    assert not root.exists()

    # resolvable new dependency rpk_extra but item.requires missing → 006 AND extra must NOT be installed
    env = _rej("NF-RPK-006", "install", "rpk_bad_item_req", "--source", str(BUNDLES), root=root)
    c = env["result"]["conflicts"][0]
    assert c["kind"] == "item_requires_missing" and c["item"] == "rcp_bad_item_req" and c["requires_item"] == "rcp_absent"
    assert env["result"]["pack"] == "rpk_bad_item_req" and not root.exists()
    empty = _ok("list", root=root)
    assert empty["count"] == 0 and empty["item_count"] == 0 and empty["state_digest"] is None
    assert not root.exists() and not list(tmp_path.rglob("*.tmp"))

    # installed base 1.2.0 then a consumer needing base >=2.0.0 → 005 installed conflict, bytes unchanged
    root2 = tmp_path / "r_installed"
    inst = _ok("install", "rpk_base", "--version", "1.2.0", "--source", str(BUNDLES), root=root2)
    before = _store_path(root2).read_bytes()
    env = _rej("NF-RPK-005", "install", "rpk_modern", "--source", str(BUNDLES), root=root2)
    c = env["result"]["conflicts"][0]
    assert c["kind"] == "dependency_installed_conflict" and c["pack"] == "rpk_base"
    assert c["installed_version"] == "1.2.0"
    assert c["constraints"] == [{"from": "rpk_modern", "range": ">=2.0.0 <3.0.0"}]
    assert "2.0.0" in c["available_versions"] and env["result"]["state_digest"] == inst["state_digest"]
    assert "rpk_modern" in env["error"]["message"] and ">=2.0.0 <3.0.0" in env["error"]["message"]
    assert _store_path(root2).read_bytes() == before
    lst = _ok("list", root=root2)
    assert [p["id"] for p in lst["packs"]] == ["rpk_base"] and lst["state_digest"] == inst["state_digest"]
    assert _ok("verify", root=root2)["state"] == "current"


# ================================================================ T06
def test_t06_same_item_diff_digest_conflict_details_zero_atomic(tmp_path: Path) -> None:
    root = tmp_path / "r_conflict"
    _install(root, "rpk_publish")
    before = _store_path(root).read_bytes()
    st_before = _store(root)
    alt = _manifest("rpk_altbase/1.0.0")
    alt_digest = next(it["digest"] for it in alt["items"] if it["id"] == "c_len")
    cur_digest = next(it["digest"] for it in st_before["items"] if it["id"] == "c_len")
    env = _rej("NF-RPK-005", "install", "rpk_altbase", "--source", str(BUNDLES), root=root,
               exit_code=3)
    res = env["result"]
    assert res["reason"] == "item_digest_conflict" and res["action"] == "install" and res["pack"] == "rpk_altbase"
    assert res["state_digest"] == st_before["state_digest"]
    c = res["conflicts"][0]
    assert c["kind"] == "item_digest_conflict" and c["item"] == "c_len"
    assert c["existing_pack"] == "rpk_base" and c["existing_version"] == "1.2.0"
    assert c["new_pack"] == "rpk_altbase" and c["new_version"] == "1.0.0"
    assert c["existing_digest"] == cur_digest and c["new_digest"] == alt_digest != cur_digest
    assert c["existing"] == {"pack": "rpk_base", "version": "1.2.0", "digest": cur_digest}
    assert c["new"] == {"pack": "rpk_altbase", "version": "1.0.0", "digest": alt_digest}
    assert c["reason"] and "冲突" in env["error"]["message"]
    assert _store_path(root).read_bytes() == before, "冲突必须原子零写"
    lst = _ok("list", root=root)
    assert [p["id"] for p in lst["packs"]] == ["rpk_base", "rpk_publish"]
    assert "smp_altbase" not in [i["id"] for i in lst["items"]]
    assert _ok("verify", root=root)["state"] == "current"

    # pack with a NEW resolvable dependency + conflicting item → 005, extra must NOT be partially installed
    snap = _store_path(root).read_bytes()
    env = _rej("NF-RPK-005", "install", "rpk_item_conflict_dep", "--source", str(BUNDLES), root=root)
    c = env["result"]["conflicts"][0]
    assert c["kind"] == "item_digest_conflict" and c["item"] == "c_len"
    assert c["existing_pack"] == "rpk_base" and c["new_pack"] == "rpk_item_conflict_dep" and c["new_version"] == "1.0.0"
    new_digest = next(it["digest"] for it in _manifest("rpk_item_conflict_dep/1.0.0")["items"] if it["id"] == "c_len")
    assert c["new_digest"] == new_digest and c["existing_digest"] == cur_digest
    assert _store_path(root).read_bytes() == snap
    lst = _ok("list", root=root)
    ids = [i["id"] for i in lst["items"]]
    assert "rcp_notes" not in ids and "smp_notes" not in ids and "rcp_mixed" not in ids
    assert [p["id"] for p in lst["packs"]] == ["rpk_base", "rpk_publish"]
    assert not list(root.rglob("*.tmp"))

    # reverse direction: altbase first, then base 1.2.0 conflicts (existing altbase / new base)
    root2 = tmp_path / "r_reverse"
    r = _install(root2, "rpk_altbase")
    st2 = _store(root2)
    before2 = _store_path(root2).read_bytes()
    env = _rej("NF-RPK-005", "install", "rpk_base", "--version", "1.2.0", "--source", str(BUNDLES), root=root2)
    c = env["result"]["conflicts"][0]
    assert c["kind"] == "item_digest_conflict" and c["item"] == "c_len"
    assert c["existing_pack"] == "rpk_altbase" and c["existing_version"] == "1.0.0"
    assert c["new_pack"] == "rpk_base" and c["new_version"] == "1.2.0"
    base_digest = next(it["digest"] for it in _manifest("rpk_base/1.2.0")["items"] if it["id"] == "c_len")
    assert c["existing_digest"] == next(it["digest"] for it in st2["items"] if it["id"] == "c_len") != base_digest
    assert c["new_digest"] == base_digest
    assert _store_path(root2).read_bytes() == before2
    assert env["result"]["state_digest"] == r["state_digest"]


# ================================================================ T07
def test_t07_incompatible_dependency_constraints_explained(tmp_path: Path) -> None:
    root = tmp_path / "r_depconflict"
    env = _rej("NF-RPK-005", "install", "rpk_conflict_consumer", "--source", str(BUNDLES), root=root)
    res = env["result"]
    assert res["reason"] == "dependency_constraint_conflict"
    assert res["state_digest"] is None and not root.exists(), "约束冲突必须零写且不创建 root"
    cands = [c for c in res["conflicts"] if c["kind"] == "dependency_constraint_conflict" and c.get("pack") == "rpk_base"]
    assert cands, res["conflicts"]
    c = cands[0]
    triples = {(x["from"], x["range"]) for x in c["constraints"]}
    assert ("rpk_conflict_consumer", ">=2.0.0 <3.0.0") in triples
    assert ("rpk_news_a", ">=1.0.0 <2.0.0") in triples
    assert c["available_versions"] == ["2.0.0", "1.2.0", "1.0.0"]
    assert ">=2.0.0 <3.0.0" in c["reason"] and ">=1.0.0 <2.0.0" in c["reason"]
    assert "rpk_base" in env["error"]["message"] and "零写" in env["error"]["message"]

    # no alternative candidate can satisfy both: base 2.0.0 satisfies direct but not news_a, 1.2.0/1.0.0 vice versa
    assert rp.range_satisfies("2.0.0", ">=2.0.0 <3.0.0") and not rp.range_satisfies("2.0.0", ">=1.0.0 <2.0.0")
    for v in ("1.2.0", "1.0.0"):
        assert rp.range_satisfies(v, ">=1.0.0 <2.0.0") and not rp.range_satisfies(v, ">=2.0.0 <3.0.0")

    # installed base 1.2.0 (via news_a) → modern needs >=2.0.0: explained installed conflict, zero write
    root2 = tmp_path / "r_installed"
    r = _install(root2, "rpk_news_a")
    assert {p["id"]: p["version"] for p in r["new_packs"]} == {"rpk_base": "1.2.0", "rpk_news_a": "1.1.0"}
    before = _store_path(root2).read_bytes()
    env = _rej("NF-RPK-005", "install", "rpk_modern", "--source", str(BUNDLES), root=root2)
    c = env["result"]["conflicts"][0]
    assert c["kind"] == "dependency_installed_conflict" and c["pack"] == "rpk_base" and c["installed_version"] == "1.2.0"
    assert c["constraints"] == [{"from": "rpk_modern", "range": ">=2.0.0 <3.0.0"}]
    assert "rpk_base" in c["reason"] and "1.2.0" in c["reason"] and ">=2.0.0 <3.0.0" in c["reason"]
    assert _store_path(root2).read_bytes() == before
    # conflict_consumer on installed news_a also refused with installed-base explanation
    before = _store_path(root2).read_bytes()
    env = _rej("NF-RPK-005", "install", "rpk_conflict_consumer", "--source", str(BUNDLES), root=root2)
    kinds = {c["kind"] for c in env["result"]["conflicts"]}
    assert "dependency_installed_conflict" in kinds, kinds
    installed_entries = [c for c in env["result"]["conflicts"] if c["kind"] == "dependency_installed_conflict"]
    assert any(c.get("installed_version") == "1.2.0" and c.get("pack") == "rpk_base" for c in installed_entries)
    assert _store_path(root2).read_bytes() == before
    assert _ok("verify", root=root2)["state"] == "current"


# ================================================================ T08
def test_t08_installed_visible_list_show_search(tmp_path: Path) -> None:
    # empty root: list/search/verify/show do not create root
    er = tmp_path / "emptyroot"
    el = _ok("list", root=er)
    assert el["count"] == 0 and el["item_count"] == 0 and el["packs"] == [] and el["items"] == [] and el["state_digest"] is None
    es = _ok("search", "提纲", root=er)
    assert es["count"] == 0 and es["matches"] == [] and es["state_digest"] is None
    ev = _ok("verify", root=er)
    assert ev["state"] == "current" and ev["verified"] is True and ev["state_digest"] is None and ev["counts"]["packs"] == 0
    _rej("NF-RPK-002", "show", "rpk_base", root=er)
    assert not er.exists(), "只读命令不得创建 root"

    root = tmp_path / "root"
    _install(root, "rpk_review")
    _install(root, "rpk_extra")
    before = _files(root)

    lst = _ok("list", root=root)
    assert lst["count"] == 4 and [p["id"] for p in lst["packs"]] == ["rpk_base", "rpk_extra", "rpk_publish", "rpk_review"]
    assert lst["item_count"] == len(lst["items"]) == 18
    byid = {i["id"]: i for i in lst["items"]}
    assert set(byid) == {
        "c_len", "c_max_words", "c_min_chars", "c_min_words", "c_pattern_title", "c_required_title", "c_review_verdict", "c_tone",
        "rcp_notes", "rcp_outline", "rcp_review", "rcp_style", "smp_base", "smp_notes", "smp_outline", "smp_review", "tpl_outline", "tpl_title",
    }
    assert [p["pack"] for p in byid["c_len"]["providers"]] == ["rpk_base", "rpk_publish"]
    assert [p["pack"] for p in byid["rcp_outline"]["providers"]] == ["rpk_publish", "rpk_review"]
    assert "payload" not in byid["c_len"]
    assert byid["tpl_outline"]["requires"] == ["c_len"] and byid["tpl_outline"]["kind"] == "template"
    for it in lst["items"]:
        assert it["kind"] in rp.KINDS and rp._hex64(it["digest"])
        for p in it["providers"]:
            assert len(p["pack_digest"]) == 64

    # filters
    lk = _ok("list", "--kind", "sample", root=root)
    assert lk["count"] == 4 and all(i["kind"] == "sample" for i in lk["items"])
    assert {i["id"] for i in lk["items"]} == {"smp_base", "smp_notes", "smp_outline", "smp_review"}
    lp = _ok("list", "--pack", "rpk_extra", root=root)
    assert lp["count"] == 1 and lp["packs"][0]["id"] == "rpk_extra" and lp["item_count"] == 2
    assert {i["id"] for i in lp["items"]} == {"rcp_notes", "smp_notes"}
    lpub = _ok("list", "--pack", "rpk_publish", root=root)
    assert lpub["count"] == 1 and lpub["packs"][0]["id"] == "rpk_publish" and lpub["item_count"] == 8
    assert "rcp_style" not in {i["id"] for i in lpub["items"]}
    lmiss = _ok("list", "--pack", "rpk_absent", root=root)
    assert lmiss["count"] == 0 and lmiss["item_count"] == 0

    # show pack
    sp = _ok("show", "rpk_base", root=root)
    assert sp["target_kind"] == "pack" and sp["target"] == "rpk_base"
    assert sp["pack"]["item_count"] == 4 and sp["pack"]["dependencies"] == []
    assert [i["id"] for i in sp["items"]] == ["c_len", "rcp_style", "smp_base", "tpl_title"]
    clen = next(i for i in sp["items"] if i["id"] == "c_len")
    assert clen["payload"]["limit"] == 1200 and [p["pack"] for p in clen["providers"]] == ["rpk_base", "rpk_publish"]
    style = next(i for i in sp["items"] if i["id"] == "rcp_style")
    assert style["payload"]["steps"][0]["action"] == "read_brief" and len(style["payload"]["steps"]) == 4
    # show item
    si = _ok("show", "c_len", root=root)
    assert si["target_kind"] == "item" and si["target"] == "c_len" and si["item"]["payload"]["kind"] == "max_chars"
    assert [p["pack"] for p in si["item"]["providers"]] == ["rpk_base", "rpk_publish"]
    so = _ok("show", "smp_outline", root=root)
    assert so["target_kind"] == "item" and "一、背景与目标" in so["item"]["payload"]["text"]
    sr = _ok("show", "rcp_outline", root=root)
    assert [p["pack"] for p in sr["item"]["providers"]] == ["rpk_publish", "rpk_review"] and len(sr["item"]["payload"]["steps"]) == 4
    _rej("NF-RPK-002", "show", "not_a_pack_or_item", root=root)

    # search
    s1 = _ok("search", "提纲", "--kind", "recipe", root=root)
    assert s1["count"] == 1 and s1["matches"][0]["item"]["id"] == "rcp_outline"
    assert "name" in s1["matches"][0]["matched_fields"]
    s2 = _ok("search", "审阅", root=root)
    assert {m["item"]["id"] for m in s2["matches"]} == {"c_max_words", "c_min_chars", "c_review_verdict", "rcp_review", "smp_review"}
    s3 = _ok("search", "rpk_publish", root=root)
    assert s3["count"] == 8 and all("pack:rpk_publish" in m["matched_fields"] for m in s3["matches"])
    tplm = next(m for m in s3["matches"] if m["item"]["id"] == "tpl_outline")
    assert "payload" in tplm["matched_fields"] and "pack:rpk_publish" in tplm["matched_fields"]
    s4 = _ok("search", "没有这个关键词xyz", root=root)
    assert s4["count"] == 0 and s4["matches"] == []
    # case-insensitive
    s5 = _ok("search", "RPK_EXTRA", root=root)
    assert {m["item"]["id"] for m in s5["matches"]} == {"rcp_notes", "smp_notes"}
    _rej("NF-RPK-001", "search", "   ", root=root)
    _rej("NF-RPK-001", "search", "x", "--kind", "bad", root=root)
    _rej("NF-RPK-001", "list", "--kind", "bad", root=root)
    _rej("NF-RPK-001", "list", "--pack", "NotAPack", root=root)

    # readonly commands leave store bytes untouched
    assert _files(root) == before


# ================================================================ T09
def test_t09_run_all_four_kinds_deterministic_results(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _install(root, "rpk_review")
    # recipe → dry-run plan
    rcp = _ok("run", "rcp_outline", root=root)
    assert rcp["mode"] == "dry_run" and rcp["status"] == "ok" and rcp["dry_run"] is True
    assert rcp["real_ai"] is False and rcp["real_conversion"] is False
    assert rcp["item"]["id"] == "rcp_outline" and rcp["item"]["kind"] == "recipe" and rcp["item"]["version"] == "1.2.0"
    assert [p["pack"] for p in rcp["providers"]] == ["rpk_publish", "rpk_review"]
    steps = rcp["output"]["steps"]
    assert rcp["output"]["step_count"] == len(steps) == 4 and rcp["output"]["executed"] is False
    assert [s["index"] for s in steps] == [0, 1, 2, 3] and all(s["would_execute"] is False for s in steps)
    assert steps[0]["action"] == "read_brief" and "dry-run" in rcp["summary"]
    assert rcp == _ok("run", "rcp_outline", root=root)

    # template → render + constraint check passed
    tr = _ok("run", "tpl_outline", root=root)
    assert tr["mode"] == "render" and tr["status"] == "passed" and tr["passed"] is True
    assert tr["real_ai"] is False and tr["real_conversion"] is False
    rendered = tr["output"]["rendered"]
    assert "# 发布提纲样例" in rendered and "作者：NF 团队" in rendered and "语气：formal" in rendered
    assert "{{" not in rendered and tr["output"]["rendered_chars"] == len(rendered)
    assert tr["output"]["placeholders"] == ["author", "sections", "title", "tone"]
    checks = tr["output"]["checks"]
    assert len(checks) == 1 and checks[0]["item"] == "c_len" and checks[0]["passed"] is True and checks[0]["issues"] == []
    assert tr == _ok("run", "tpl_outline", root=root)

    # constraint → validate (default sample passes; --text too long fails with details, still exit 0)
    cl = _ok("run", "c_len", root=root)
    assert cl["mode"] == "validate" and cl["status"] == "passed" and cl["passed"] is True and cl["output"]["issues"] == []
    longr = _ok("run", "c_len", "--text", "超" * 1201, root=root)
    assert longr["status"] == "failed" and longr["passed"] is False and longr["mode"] == "validate"
    iss = longr["output"]["issues"][0]
    assert iss["rule"] == "max_chars" and iss["actual"] == 1201 and iss["expected"] == 1200 and iss["constraint_id"] == "c_len"
    assert longr["summary"] and "未通过" in longr["summary"]
    # other constraint kinds via args / --vars
    assert _ok("run", "c_min_chars", "--text", "短", root=root)["passed"] is False
    assert _ok("run", "c_min_chars", "--text", "审阅通过", root=root)["passed"] is True
    assert _ok("run", "c_min_words", "--text", "aa bb", root=root)["status"] == "failed"
    assert _ok("run", "c_min_words", root=root)["passed"] is True
    assert _ok("run", "c_max_words", "--text", " ".join(["w"] * 51), root=root)["status"] == "failed"
    assert _ok("run", "c_max_words", root=root)["passed"] is True
    assert _ok("run", "c_tone", root=root)["passed"] is True
    bad_tone = _vars_file(tmp_path, "tone_bad.json", {"tone": "angry"})
    bt = _ok("run", "c_tone", "--vars", str(bad_tone), root=root)
    assert bt["status"] == "failed" and bt["output"]["issues"][0]["rule"] == "enum" and bt["output"]["issues"][0]["actual"] == "angry"
    assert _ok("run", "c_required_title", root=root)["passed"] is True
    empty_vars = _vars_file(tmp_path, "empty_vars.json", {})
    assert _ok("run", "c_required_title", "--vars", str(empty_vars), root=root)["status"] == "failed"
    bad_title = _vars_file(tmp_path, "bad_title.json", {"title": "#坏标题"})
    assert _ok("run", "c_pattern_title", "--vars", str(bad_title), root=root)["status"] == "failed"
    assert _ok("run", "c_pattern_title", root=root)["passed"] is True
    verdict = _vars_file(tmp_path, "verdict.json", {"verdict": "maybe"})
    assert _ok("run", "c_review_verdict", "--vars", str(verdict), root=root)["status"] == "failed"
    assert _ok("run", "c_review_verdict", root=root)["passed"] is True

    # sample → analyze text stats
    sr = _ok("run", "smp_outline", root=root)
    sample_text = "一、背景与目标\n二、核心做法\n三、验证与样例"
    assert sr["mode"] == "analyze" and sr["status"] == "ok"
    assert sr["output"]["chars"] == len(sample_text) and sr["output"]["words"] == len(sample_text.split())
    assert sr["output"]["lines"] == 3 and sr["output"]["text_digest"] == sha256_hex(sample_text.encode("utf-8"))
    assert sr["output"]["full_text_included"] is False and sr["output"]["excerpt"].startswith("一、背景与目标")
    alt = _ok("run", "smp_outline", "--text", "自适应样例文本", root=root)
    assert alt["output"]["text_digest"] == sha256_hex("自适应样例文本".encode("utf-8")) and alt["result_digest"] != sr["result_digest"]

    # template failing check via --vars (all placeholders given, sections too long) → exit0 status failed passed false
    long_vars = _vars_file(tmp_path, "vars_long.json", {"title": "长提纲", "author": "NF 团队", "tone": "formal", "sections": "长" * 1201})
    tf = _ok("run", "tpl_outline", "--vars", str(long_vars), root=root)
    assert tf["status"] == "failed" and tf["passed"] is False and tf["output"]["checks"][0]["passed"] is False
    assert tf["output"]["checks"][0]["issues"][0]["rule"] == "max_chars"
    # template full --vars override passing and formulaic (same vars twice → same digest)
    ok_vars = _vars_file(tmp_path, "vars_ok.json", {"title": "自定义标题", "author": "A", "tone": "casual", "sections": "短"})
    tv = _ok("run", "tpl_outline", "--vars", str(ok_vars), root=root)
    assert tv["status"] == "passed" and "自定义标题" in tv["output"]["rendered"] and tv == _ok("run", "tpl_outline", "--vars", str(ok_vars), root=root)

    # determinism independent of root/time: fresh root2 install review, same digest for tpl_outline
    root2 = tmp_path / "root2"
    _install(root2, "rpk_review")
    assert _ok("run", "tpl_outline", root=root2)["result_digest"] == tr["result_digest"]
    _check_result_digest(tr)

    # invalid inputs / missing items
    bad_vars = _vars_file(tmp_path, "bad_vars.json", {"bogus": "x"})
    _rej("NF-RPK-001", "run", "tpl_outline", "--vars", str(bad_vars), root=root)
    nonstr = _vars_file(tmp_path, "nonstr.json", {"title": 3})
    _rej("NF-RPK-001", "run", "tpl_outline", "--vars", str(nonstr), root=root)
    _rej("NF-RPK-001", "run", "tpl_outline", "--vars", str(tmp_path / "missing_vars.json"), root=root)
    _rej("NF-RPK-001", "run", "rcp_outline", "--text", "x", root=root)
    _rej("NF-RPK-001", "run", "rcp_outline", "--vars", str(ok_vars), root=root)
    _rej("NF-RPK-001", "run", "smp_review", "--vars", str(ok_vars), root=root)
    _rej("NF-RPK-001", "run", "tpl_outline", "--text", "x", root=root)
    _rej("NF-RPK-002", "run", "item_not_installed", root=root)
    _rej("NF-RPK-001", "run", "Bad-Id", root=root)


# ================================================================ T10
def test_t10_same_item_same_digest_shared_allowed(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = _install(root, "rpk_review")
    assert r["items"]["shared"] == ["c_len", "rcp_outline"]
    assert len(r["items"]["added"]) == 16
    st = _store(root)
    items = {i["id"]: i for i in st["items"]}
    assert [p["pack"] for p in items["c_len"]["providers"]] == ["rpk_base", "rpk_publish"]
    assert [p["pack"] for p in items["rcp_outline"]["providers"]] == ["rpk_publish", "rpk_review"]
    pub_rcp = next(it for it in _manifest("rpk_publish/1.2.0")["items"] if it["id"] == "rcp_outline")
    rev_rcp = next(it for it in _manifest("rpk_review/1.0.0")["items"] if it["id"] == "rcp_outline")
    assert pub_rcp["digest"] == rev_rcp["digest"] == items["rcp_outline"]["digest"]
    # providers carry pack/version/pack_digest and point at installed packs
    inst = {e["id"]: e for e in st["installed"]}
    for it in st["items"]:
        for p in it["providers"]:
            e = inst[p["pack"]]
            assert p["version"] == e["version"] and p["pack_digest"] == e["pack_digest"]
    # item is one merged record, not duplicated provider copies
    assert len([i for i in st["items"] if i["id"] == "rcp_outline"]) == 1
    # show / run expose multiple providers for shared item
    sr = _ok("show", "rcp_outline", root=root)
    assert [p["pack"] for p in sr["item"]["providers"]] == ["rpk_publish", "rpk_review"]
    rr = _ok("run", "rcp_outline", root=root)
    assert [p["pack"] for p in rr["providers"]] == ["rpk_publish", "rpk_review"] and rr["status"] == "ok"
    # idempotent reinstall: already=true, zero write
    before = _store_path(root).read_bytes()
    again = _install(root, "rpk_review")
    assert again["already"] is True and again["changed"] is False and again["written"] is False
    assert again["new_packs"] == [] and again["items"] == {"added": [], "shared": []}
    assert again["state_digest"] == r["state_digest"] and _store_path(root).read_bytes() == before
    # direct install of already installed dep version is already=true; other version conflict
    b = _ok("install", "rpk_base", "--version", "1.2.0", "--source", str(BUNDLES), root=root)
    assert b["already"] is True and b["new_packs"] == [] and _store_path(root).read_bytes() == before
    env = _rej("NF-RPK-005", "install", "rpk_base", "--version", "2.0.0", "--source", str(BUNDLES), root=root)
    assert env["result"]["conflicts"][0]["kind"] == "pack_version_conflict"
    assert _store_path(root).read_bytes() == before
    # publish alone shares c_len with auto-installed base
    root2 = tmp_path / "root2"
    r2 = _install(root2, "rpk_publish")
    assert r2["items"]["shared"] == ["c_len"] and len(r2["items"]["added"]) == 11
    st2 = _store(root2)
    assert [p["pack"] for p in next(i for i in st2["items"] if i["id"] == "c_len")["providers"]] == ["rpk_base", "rpk_publish"]
    assert _ok("verify", root=root)["state"] == "current"


# ================================================================ T11
def test_t11_uninstall_whole_pack_and_reverse_dependency_block(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _install(root, "rpk_publish")
    _install(root, "rpk_extra")
    st = _store(root)
    pre_items = {i["id"]: copy.deepcopy(i) for i in st["items"]}
    pre_extra = copy.deepcopy(next(e for e in st["installed"] if e["id"] == "rpk_extra"))
    assert [e["id"] for e in st["installed"]] == ["rpk_base", "rpk_extra", "rpk_publish"]

    # uninstall base blocked by publish (reverse dependency) → 007, explanation, zero write
    before = _store_path(root).read_bytes()
    env = _rej("NF-RPK-007", "uninstall", "rpk_base", root=root, exit_code=3)
    res = env["result"]
    assert res["action"] == "uninstall" and res["pack"] == "rpk_base" and res["reason"] == "reverse_dependency"
    assert res["state_digest"] == st["state_digest"]
    deps = [c for c in res["conflicts"] if c["kind"] == "reverse_dependency"]
    assert len(deps) == 1
    assert deps[0]["dependant_pack"] == "rpk_publish" and deps[0]["dependant_version"] == "1.2.0"
    assert deps[0]["requires_range"] == ">=1.0.0 <2.0.0"
    assert "rpk_publish" in env["error"]["message"]
    assert _store_path(root).read_bytes() == before

    # uninstall publish (dependent) → whole pack removed except shared c_len provider
    u = _ok("uninstall", "rpk_publish", "--at", "2026-12-20T01:40:00Z", "--by", "tester", root=root)
    assert u["action"] == "uninstall" and u["pack"] == "rpk_publish" and u["version"] == "1.2.0"
    assert u["changed"] is True and u["written"] is True and u["blocked"] is False
    assert u["removed_items"] == ["c_min_words", "c_pattern_title", "c_required_title", "c_tone", "rcp_outline", "smp_outline", "tpl_outline"]
    assert u["retained_shared_items"] == [{"item": "c_len", "remaining_providers": [{"pack": "rpk_base", "version": "1.2.0", "pack_digest": next(e["pack_digest"] for e in st["installed"] if e["id"] == "rpk_base")}]}]
    assert u["remaining_packs"] == ["rpk_base", "rpk_extra"] and u["history_count"] == 4
    lst = _ok("list", root=root)
    assert lst["count"] == 2 and lst["item_count"] == 6 and lst["state_digest"] == u["state_digest"]
    byid = {i["id"]: i for i in lst["items"]}
    assert set(byid) == {"c_len", "rcp_notes", "rcp_style", "smp_base", "smp_notes", "tpl_title"}
    assert [p["pack"] for p in byid["c_len"]["providers"]] == ["rpk_base"]
    assert _ok("show", "c_len", root=root)["item"]["payload"]["limit"] == 1200
    # remaining base items untouched (payload/digest identical to before); extra untouched
    st2 = _store(root)
    post_items = {i["id"]: i for i in st2["items"]}
    for iid in ["rcp_style", "smp_base", "tpl_title"]:
        assert canonical_bytes(post_items[iid]) == canonical_bytes(pre_items[iid]), iid
    assert canonical_bytes(next(e for e in st2["installed"] if e["id"] == "rpk_extra")) == canonical_bytes(pre_extra)
    for iid in ["rcp_notes", "smp_notes"]:
        assert canonical_bytes(post_items[iid]) == canonical_bytes(pre_items[iid]), iid
    assert _ok("verify", root=root)["state"] == "current"

    # uninstall extra → empty own items; uninstall base → empty entirely, history retained
    ue = _ok("uninstall", "rpk_extra", root=root)
    assert ue["removed_items"] == ["rcp_notes", "smp_notes"] and ue["retained_shared_items"] == []
    assert ue["remaining_packs"] == ["rpk_base"] and ue["history_count"] == 5
    ub = _ok("uninstall", "rpk_base", root=root)
    assert ub["removed_items"] == ["c_len", "rcp_style", "smp_base", "tpl_title"]
    assert ub["retained_shared_items"] == [] and ub["remaining_packs"] == [] and ub["history_count"] == 6
    lst3 = _ok("list", root=root)
    assert lst3["count"] == 0 and lst3["item_count"] == 0 and lst3["packs"] == [] and lst3["items"] == []
    assert lst3["state_digest"] == ub["state_digest"], "history retained so store still exists with same state_digest"
    v = _ok("verify", root=root)
    assert v["state"] == "current" and v["counts"] == {"packs": 0, "items": 0, "history": 6, "issues": 0, "invalid": 0, "stale": 0}
    assert _store(root)["history"] and len(_store(root)["history"]) == 6
    # uninstalling again / unknown pack → 002; bad token → 001
    _rej("NF-RPK-002", "uninstall", "rpk_base", root=root)
    _rej("NF-RPK-002", "uninstall", "rpk_nope", root=root)
    _rej("NF-RPK-001", "uninstall", "bad", root=root)
    # reinstall after clean uninstall works
    re = _install(root, "rpk_publish")
    assert [p["id"] for p in re["new_packs"]] == ["rpk_base", "rpk_publish"] and re["changed"] is True
    assert _ok("list", root=root)["count"] == 2 and _ok("verify", root=root)["state"] == "current"


# ================================================================ T12
def test_t12_unrelated_pack_untouched_and_shared_item_safety(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _install(root, "rpk_review")
    _install(root, "rpk_extra")
    st = _store(root)
    pre_inst = {e["id"]: copy.deepcopy(e) for e in st["installed"]}
    pre_items = {i["id"]: copy.deepcopy(i) for i in st["items"]}
    extra_items = ["rcp_notes", "smp_notes"]
    untouched_ids = [iid for iid, it in pre_items.items() if not any(p["pack"] == "rpk_review" for p in it["providers"])]
    assert "rcp_outline" not in untouched_ids and "rcp_notes" in untouched_ids and len(untouched_ids) == 12

    u = _ok("uninstall", "rpk_review", root=root)
    assert u["removed_items"] == ["c_max_words", "c_min_chars", "c_review_verdict", "rcp_review", "smp_review"]
    assert [x["item"] for x in u["retained_shared_items"]] == ["rcp_outline"]
    assert [p["pack"] for p in u["retained_shared_items"][0]["remaining_providers"]] == ["rpk_publish"]
    assert u["remaining_packs"] == ["rpk_base", "rpk_extra", "rpk_publish"]
    st2 = _store(root)
    post_inst = {e["id"]: e for e in st2["installed"]}
    post_items = {i["id"]: i for i in st2["items"]}
    # unrelated pack records and every untouched item record remain canonical-byte identical
    assert canonical_bytes(post_inst["rpk_extra"]) == canonical_bytes(pre_inst["rpk_extra"])
    for eid in ["rpk_base", "rpk_publish"]:
        assert canonical_bytes(post_inst[eid]) == canonical_bytes(pre_inst[eid]), eid
    for iid in untouched_ids:
        assert canonical_bytes(post_items[iid]) == canonical_bytes(pre_items[iid]), iid
    assert [iid for iid in extra_items if canonical_bytes(post_items[iid]) != canonical_bytes(pre_items[iid])] == []
    # shared item survives with publish provider only; digest/payload unchanged
    ro = post_items["rcp_outline"]
    assert [p["pack"] for p in ro["providers"]] == ["rpk_publish"]
    assert ro["digest"] == pre_items["rcp_outline"]["digest"] and canonical_bytes(ro["payload"]) == canonical_bytes(pre_items["rcp_outline"]["payload"])
    assert "rcp_review" not in post_items and _ok("show", "rcp_outline", root=root)["item"]["providers"] == ro["providers"]
    assert _ok("verify", root=root)["state"] == "current"

    # uninstall publish → its only shared item c_len retained via base; rcp_outline removed; extra still untouched
    extra_entry_bytes = canonical_bytes(post_inst["rpk_extra"])
    extra_item_bytes = {iid: canonical_bytes(post_items[iid]) for iid in extra_items}
    up = _ok("uninstall", "rpk_publish", root=root)
    assert [x["item"] for x in up["retained_shared_items"]] == ["c_len"]
    assert [p["pack"] for p in up["retained_shared_items"][0]["remaining_providers"]] == ["rpk_base"]
    assert "rcp_outline" in up["removed_items"] and up["remaining_packs"] == ["rpk_base", "rpk_extra"]
    st3 = _store(root)
    post3 = {i["id"]: i for i in st3["items"]}
    assert canonical_bytes(next(e for e in st3["installed"] if e["id"] == "rpk_extra")) == extra_entry_bytes
    for iid in extra_items:
        assert canonical_bytes(post3[iid]) == extra_item_bytes[iid]
    # uninstall base → extra survives byte-identical, all base items gone
    ub = _ok("uninstall", "rpk_base", root=root)
    assert ub["remaining_packs"] == ["rpk_extra"] and ub["retained_shared_items"] == []
    assert ub["removed_items"] == ["c_len", "rcp_style", "smp_base", "tpl_title"]
    st4 = _store(root)
    assert [e["id"] for e in st4["installed"]] == ["rpk_extra"]
    assert canonical_bytes(st4["installed"][0]) == extra_entry_bytes
    assert {i["id"] for i in st4["items"]} == set(extra_items)
    for i in st4["items"]:
        assert canonical_bytes(i) == extra_item_bytes[i["id"]]
    # finally uninstall extra → empty, verify current
    ue = _ok("uninstall", "rpk_extra", root=root)
    assert ue["remaining_packs"] == [] and ue["removed_items"] == sorted(extra_items)
    assert _ok("list", root=root)["count"] == 0
    assert _ok("verify", root=root)["state"] == "current"


# ================================================================ T13
def test_t13_tamper_store_invalid_and_source_stale(tmp_path: Path) -> None:
    root = tmp_path / "root"
    install = _ok("install", "rpk_publish", "--source", str(BUNDLES), "--at", "2026-12-20T02:00:00Z", "--by", "tamper-base", root=root)
    st0 = _store(root)
    base_bytes = _store_path(root).read_bytes()
    assert _ok("verify", root=root)["state"] == "current"

    def tamper(name: str, mutate) -> dict:
        r = tmp_path / name
        shutil.copytree(root, r)
        st = copy.deepcopy(st0)
        mutate(st)
        _write_store_raw(r, st)
        raw_before = _store_path(r).read_bytes()
        env = _rej("NF-RPK-003", "verify", root=r, verify_state="invalid")
        codes = {i["code"] for i in env["result"]["issues"]}
        _rej("NF-RPK-003", "list", root=r)
        _rej("NF-RPK-003", "run", "c_len", root=r)
        _rej("NF-RPK-003", "install", "rpk_extra", "--source", str(BUNDLES), root=r)
        assert _store_path(r).read_bytes() == raw_before, "tamper 后不得自动修复/重写: " + name
        return codes

    # a. state_digest mismatch (not re-sealed)
    codes = tamper("a_digest", lambda s: s.__setitem__("state_digest", "0" * 64))
    assert "state_digest_mismatch" in codes, codes
    # b. CRLF raw store
    rc = tmp_path / "b_crlf"
    shutil.copytree(root, rc)
    _store_path(rc).write_bytes(base_bytes.replace(NL, b"\r\n"))
    env = _rej("NF-RPK-003", "verify", root=rc, verify_state="invalid")
    assert "store_crlf" in {i["code"] for i in env["result"]["issues"]}
    _rej("NF-RPK-003", "list", root=rc)
    # c. non-canonical pretty JSON (same semantics)
    rp_dir = tmp_path / "c_pretty"
    shutil.copytree(root, rp_dir)
    _store_path(rp_dir).write_bytes((json.dumps(st0, ensure_ascii=False, indent=2) + NL_S).encode("utf-8"))
    env = _rej("NF-RPK-003", "verify", root=rp_dir, verify_state="invalid")
    assert "store_not_canonical" in {i["code"] for i in env["result"]["issues"]}
    # d. item payload changed and state re-sealed but item digest stale
    def d_item_payload(s):
        it = next(i for i in s["items"] if i["id"] == "c_tone")
        it["payload"]["values"].append("angry")
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("d_item_digest", d_item_payload)
    assert "item_digest_mismatch" in codes, codes
    # e. history entry deleted + re-sealed → replay final state mismatch
    def e_history_drop(s):
        s["history"] = s["history"][:-1]
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("e_history_drop", e_history_drop)
    assert any(c.startswith("history_") for c in codes), codes
    # f. installed dependency range changed + re-sealed → replay/dependency mismatch
    def f_dep_change(s):
        e = next(x for x in s["installed"] if x["id"] == "rpk_publish")
        e["dependencies"][0]["range"] = ">=1.0.0 <1.1.0"
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("f_dep_change", f_dep_change)
    assert ("history_final_packs_mismatch" in codes) or ("installed_dependency_unsatisfied" in codes), codes
    # g. item digest replaced + re-sealed
    def g_item_digest(s):
        next(i for i in s["items"] if i["id"] == "c_len")["digest"] = "0" * 64
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("g_item_digest", g_item_digest)
    assert "item_digest_mismatch" in codes, codes
    # h. installed pack removed but items/providers left + re-sealed
    def h_drop_installed(s):
        s["installed"] = [e for e in s["installed"] if e["id"] != "rpk_publish"]
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("h_drop_installed", h_drop_installed)
    assert any(c in codes for c in ("provider_unknown_pack", "installed_items_mismatch", "history_final_packs_mismatch")), codes
    # i. provider pack_digest changed + re-sealed
    def i_provider(s):
        it = next(x for x in s["items"] if x["id"] == "c_len")
        for p in it["providers"]:
            if p["pack"] == "rpk_base":
                p["pack_digest"] = "f" * 64
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("i_provider", i_provider)
    assert "provider_unknown_pack" in codes, codes
    # j. payload goes semantically invalid with item digest & state re-sealed
    def j_bad_payload(s):
        it = next(x for x in s["items"] if x["id"] == "c_tone")
        it["payload"] = {}
        it["digest"] = rp.compute_item_digest(it["id"], it["kind"], it["name"], it["version"], it["payload"])
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("j_bad_payload", j_bad_payload)
    assert "item_payload_invalid" in codes, codes
    # k. history seq gap + re-sealed
    def k_seq(s):
        s["history"][1]["seq"] = 3
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("k_seq", k_seq)
    assert "history_seq_invalid" in codes, codes
    # l. history items_added partition forged (swap added/shared for c_len) + re-sealed
    def l_partition(s):
        h = next(x for x in s["history"] if x["pack"] == "rpk_publish")
        assert "c_len" in h["items_shared"]
        h["items_shared"] = [x for x in h["items_shared"] if x != "c_len"]
        h["items_added"] = sorted(h["items_added"] + ["c_len"])
        s["state_digest"] = rp.compute_state_digest(s)
    codes = tamper("l_partition", l_partition)
    assert any(c in codes for c in ("history_replay_invalid", "history_entry_invalid")), codes

    # manifest tamper before install → 001 zero write
    bad_bundle = _copy_bundle(tmp_path, "badbundle")
    m = _manifest("rpk_base/1.2.0")
    next(it for it in m["items"] if it["id"] == "c_len")["payload"]["limit"] = 1300
    _write_pack_file(bad_bundle, "rpk_base/1.2.0", m)
    br = tmp_path / "badroot"
    _rej("NF-RPK-001", "install", "rpk_publish", "--source", str(bad_bundle), root=br)
    assert not br.exists()
    _resign_item(m, "c_len")
    _write_pack_file(bad_bundle, "rpk_base/1.2.0", m)
    _rej("NF-RPK-001", "install", "rpk_publish", "--source", str(bad_bundle), root=br)
    assert not br.exists()
    m["pack_digest"] = rp.compute_pack_digest(m)
    m["dependencies"].append({"pack": "rpk_publish", "range": ">=1.0.0 <"})
    m["pack_digest"] = rp.compute_pack_digest(m)
    _write_pack_file(bad_bundle, "rpk_base/1.2.0", m)
    _rej("NF-RPK-001", "install", "rpk_publish", "--source", str(bad_bundle), root=br)
    assert not br.exists()

    # source bundle staleness: copy bundle, install from copy, then mutate/delete source files
    src = _copy_bundle(tmp_path, "src")
    sroot = tmp_path / "stale_root"
    _ok("install", "rpk_publish", "--source", str(src), "--at", "2026-12-20T02:10:00Z", root=sroot)
    assert _ok("verify", root=sroot)["state"] == "current"
    store_before = _store_path(sroot).read_bytes()
    style_src = src / "rpk_base" / "1.2.0" / "items" / "rcp_style.json"
    style_orig = style_src.read_bytes()
    style_src.write_bytes(style_orig + b" ")
    env = _rej("NF-RPK-004", "verify", root=sroot, verify_state="stale")
    assert "source_item_changed" in {i["code"] for i in env["result"]["issues"]}
    assert _store_path(sroot).read_bytes() == store_before
    # stale only affects verify freshness; self-contained reads still work
    assert _ok("list", root=sroot)["count"] == 2 and _ok("run", "c_len", root=sroot)["status"] == "passed"
    style_src.write_bytes(style_orig)
    assert _ok("verify", root=sroot)["state"] == "current"
    pub_src = src / "rpk_publish" / "1.2.0" / "pack.json"
    pub_orig = pub_src.read_bytes()
    pub_src.write_bytes(pub_orig + NL)
    env = _rej("NF-RPK-004", "verify", root=sroot, verify_state="stale")
    assert "source_pack_changed" in {i["code"] for i in env["result"]["issues"]}
    pub_src.write_bytes(pub_orig)
    style_src.unlink()
    env = _rej("NF-RPK-004", "verify", root=sroot, verify_state="stale")
    assert "source_item_missing" in {i["code"] for i in env["result"]["issues"]}
    style_src.write_bytes(style_orig)
    shutil.rmtree(src / "rpk_publish")
    env = _rej("NF-RPK-004", "verify", root=sroot, verify_state="stale")
    assert "source_missing" in {i["code"] for i in env["result"]["issues"]}
    assert _ok("list", root=sroot)["count"] == 2
    shutil.copytree(BUNDLES / "rpk_publish", src / "rpk_publish")
    assert _ok("verify", root=sroot)["state"] == "current"

    # --expect-digest
    cur = _ok("verify", root=sroot)
    assert _ok("verify", "--expect-digest", cur["state_digest"], root=sroot)["state"] == "current"
    env = _rej("NF-RPK-004", "verify", "--expect-digest", "0" * 64, root=sroot, verify_state="stale")
    assert "expected_digest_mismatch" in {i["code"] for i in env["result"]["issues"]}
    _rej("NF-RPK-001", "verify", "--expect-digest", "nothex", root=sroot)
    # empty root verify: current with null digest; expect mismatch stale
    er = tmp_path / "emptyroot"
    ev = _ok("verify", root=er)
    assert ev["state"] == "current" and ev["state_digest"] is None and not er.exists()
    _rej("NF-RPK-004", "verify", "--expect-digest", "0" * 64, root=er, verify_state="stale")
    # original root still current and unchanged
    assert _store_path(root).read_bytes() == base_bytes and _ok("verify", root=root)["state"] == "current"
    assert install["state_digest"] == st0["state_digest"]


# ================================================================ T14
def test_t14_cli_human_help_readonly_perf_hygiene_regression_exactly_14(tmp_path: Path) -> None:
    # --- subprocess CLI: --json envelope, human output, help, exit codes ---
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "cli_root"
    empty = run_cli("--json", "recipe-pack", "list", "--root", str(root))
    e = empty.envelope()
    assert e["ok"] is True and e["result"]["count"] == 0 and not root.exists()
    _validate("nf-recipe-pack-list.schema.json", e["result"])
    inst = run_cli("--json", "recipe-pack", "install", "rpk_publish", "--source", str(BUNDLES), "--root", str(root))
    env = inst.envelope()
    assert env["ok"] is True and env["result"]["changed"] is True
    _validate("nf-recipe-pack-install.schema.json", env["result"])
    lst = run_cli("--json", "recipe-pack", "list", "--root", str(root)).envelope()
    assert lst["ok"] is True and lst["result"]["count"] == 2 and lst["result"]["item_count"] == 11
    runenv = run_cli("--json", "recipe-pack", "run", "tpl_outline", "--root", str(root)).envelope()
    assert runenv["ok"] is True and runenv["result"]["status"] == "passed"
    _validate("nf-recipe-pack-run.schema.json", runenv["result"])
    conflict = run_cli("recipe-pack", "install", "rpk_altbase", "--source", str(BUNDLES), "--root", str(root))
    assert conflict.returncode == 3 and "NF-RPK-005" in conflict.stderr
    human_list = run_cli("recipe-pack", "list", "--root", str(root))
    assert human_list.returncode == 0 and "recipe-pack list" in human_list.stdout and "rpk_publish" in human_list.stdout
    assert "state_digest" in human_list.stdout and "result_digest" in human_list.stdout
    human_run = run_cli("recipe-pack", "run", "rcp_outline", "--root", str(root))
    assert human_run.returncode == 0 and "recipe-pack run" in human_run.stdout and "dry_run" in human_run.stdout
    human_verify = run_cli("recipe-pack", "verify", "--root", str(root))
    assert human_verify.returncode == 0 and "state=current" in human_verify.stdout
    help_r = run_cli("recipe-pack", "--help")
    assert help_r.returncode == 0
    for sub in SUBCOMMANDS:
        assert sub in help_r.stdout
    assert "nf-recipe-pack/1" in help_r.stdout

    # --- performance (in-process, generous thresholds; no sleep/retry) ---
    perf_root = tmp_path / "perf_root"
    t0 = time.perf_counter()
    _ok("install", "rpk_review", "--source", str(BUNDLES), root=perf_root)
    d_install = time.perf_counter() - t0
    t0 = time.perf_counter()
    _ok("list", root=perf_root)
    d_list = time.perf_counter() - t0
    t0 = time.perf_counter()
    for _ in range(5):
        _ok("run", "tpl_outline", root=perf_root)
    d_run = (time.perf_counter() - t0) / 5
    perf_results.append(perf_gate.check_samples("v7_79_e2e.d_install.max", budget_ms=2000.0, metric="max", samples_ms=[(d_install) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_79_e2e.d_list.max", budget_ms=500.0, metric="max", samples_ms=[(d_list) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_79_e2e.d_run.max", budget_ms=500.0, metric="max", samples_ms=[(d_run) * 1000.0], environment=_perf_env))
    assert _ok("verify", root=perf_root)["state"] == "current"
    assert not list(perf_root.rglob("*.tmp")), "无 .tmp 残留"

    # --- hygiene: all new/modified text is UTF-8 no BOM + LF, decoded and newline-terminated ---
    new_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DIR / "nf_app" / "cli.py", CODES_FILE, CLI_DOC, PLAN_DOC]
    new_files += sorted(p for p in SCHEMA_ROOT.glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    assert len(new_files) >= 10 + 15 + 2 + 7
    for p in new_files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), "带 BOM: %s" % p
        assert b"\r" not in raw, "含 CR/CRLF: %s" % p
        assert raw.endswith(NL), "未以 LF 结尾: %s" % p
        raw.decode("utf-8")
    assert MODULE.read_bytes().endswith(NL) and b"\r" not in MODULE.read_bytes()

    # --- old command regression (untouched semantics) ---
    amx = _run_raw(["--json", "adapter-matrix", "verify"]).envelope()
    assert amx["ok"] is True and amx["result"]["state"] == "current"
    pl = _run_raw(["--json", "plugin-lifecycle", "list", "--root", str(tmp_path / "pl_root")]).envelope()
    assert pl["ok"] is True and pl["result"]["count"] == 0
    stt_help = _run_raw(["--help"])
    assert stt_help.returncode == 0 and "recipe-pack" in stt_help.stdout

    # --- exactly 14 tests, names exactly as declared ---
    names = _test_names()
    assert names == EXPECTED_TESTS and len(names) == 14 and len(set(names)) == 14
    perf_gate.enforce(perf_results)
