"""V7-80 外部审阅包（nf-review-package/1）e2e（14 道）。

覆盖：13 份 closed schema / 6 错误码 NF-RVP-001..006 / 8 子命令 / 纯 Python / docs §142 / plan §10；
fixtures 最终 LF 字节摘要与 examples 重放；source doc/package/annotation/return 的 closed schema 与摘要规则；
export 只读包 + 自包含 index.html（转义、无脚本/外链、明确只读）+ 真源字节不变 + 重复导出幂等；
annotate 只写 sidecar annotations.json（不改 package/index.html/真源）、幂等/冲突、坏块/坏 quote 拒绝零写；
import 校验包完整性/readonly/source_editable/return_digest/源新鲜度，逐批注按 block_id+block_digest+quote
精确解析 offset/quote_digest/block_digest/occurrences；缺块/摘要不符/quote 不符 -> unresolved 不乱挂；
源变/包变 -> stale；merge 写闸（--confirm+具名 human --by+非空 --reason）零写；resolved 才合并到独立
review-annotations store，保留 merged_at/merge_digest/anchor provenance，真源/包不变；重复幂等零写、同 id
异内容冲突拒；package/view/return/import/store 篡改 invalid；CLI/human/help/性能/回归/hygiene。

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
from nf_app import review_pack as rvp  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "review_pack"
SCHEMA_ROOT = SCHEMA_DIR / "review_pack"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-80_EXTERNAL_REVIEW_PACKAGE_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "review_pack.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "review_pack_cmd.py"
TEST_FILE = Path(__file__).resolve()
NL = bytes([10])
NL_S = chr(10)
BOM = bytes([0xEF, 0xBB, 0xBF])

AT = "2026-12-20T01:30:00Z"
BY = "human:author"
IMPORT_AT = "2026-12-20T01:45:00Z"
MERGE_AT = "2026-12-20T01:50:00Z"
MERGE_BY = "human:alice"
MERGE_REASON = "采纳已定位的外部审阅批注"

SCHEMA_NAMES = [
    "nf-review-source-doc.schema.json",
    "nf-review-package.schema.json",
    "nf-review-annotation.schema.json",
    "nf-review-annotation-return.schema.json",
    "nf-review-export.schema.json",
    "nf-review-show.schema.json",
    "nf-review-read.schema.json",
    "nf-review-annotate.schema.json",
    "nf-review-import.schema.json",
    "nf-review-merge.schema.json",
    "nf-review-list.schema.json",
    "nf-review-verify.schema.json",
    "nf-review-annotations-store.schema.json",
]
RESULT_SCHEMAS = {
    "nf-review-export/1": "nf-review-export.schema.json",
    "nf-review-show/1": "nf-review-show.schema.json",
    "nf-review-read/1": "nf-review-read.schema.json",
    "nf-review-annotate/1": "nf-review-annotate.schema.json",
    "nf-review-import/1": "nf-review-import.schema.json",
    "nf-review-merge/1": "nf-review-merge.schema.json",
    "nf-review-list/1": "nf-review-list.schema.json",
    "nf-review-verify/1": "nf-review-verify.schema.json",
}
ERROR_CODES = ["NF-RVP-001", "NF-RVP-002", "NF-RVP-003", "NF-RVP-004", "NF-RVP-005", "NF-RVP-006"]
ERR_EXITS = {"NF-RVP-001": 2, "NF-RVP-002": 3, "NF-RVP-003": 3, "NF-RVP-004": 3, "NF-RVP-005": 3, "NF-RVP-006": 1}
SUBCOMMANDS = ["export", "show", "read", "annotate", "import", "merge", "list", "verify"]
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python",
    "test_t02_fixtures_lf_bytes_examples_replay",
    "test_t03_schema_semantics_and_digest_rules",
    "test_t04_export_readonly_view_source_unchanged",
    "test_t05_annotate_sidecar_only_idempotent_conflict",
    "test_t06_import_exact_anchor_offsets_multiple_idempotent",
    "test_t07_unresolved_missing_digest_quote_no_misanchor",
    "test_t08_stale_source_changed_package_changed_expect_digest",
    "test_t09_merge_gate_confirm_human_reason_zero_write",
    "test_t10_merge_resolved_into_independent_store_provenance",
    "test_t11_merge_idempotent_conflict_unresolved_not_merged",
    "test_t12_tamper_package_blocks_digest_readonly_view",
    "test_t13_tamper_return_import_anchors_store",
    "test_t14_cli_human_help_perf_hygiene_regression_exactly_14",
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
    argv = ["--json", "review-pack", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return argv


DIGEST_FIELD = {"nf-review-show/1": "show_digest", "nf-review-read/1": "read_digest", "nf-review-list/1": "list_digest"}


def _check_result_digest(r: dict) -> None:
    field = DIGEST_FIELD.get(r.get("schema"), "result_digest")
    body = {k: v for k, v in r.items() if k != field}
    assert r.get(field) == sha256_hex(canonical_bytes(body) + NL), r.get("schema")


def _ok(*args: str, root=None) -> dict:
    env = _run_raw(_rp_argv(args, root)).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    r = env["result"]
    if isinstance(r, dict) and r.get("schema") in RESULT_SCHEMAS:
        _validate(RESULT_SCHEMAS[r["schema"]], r)
        _check_result_digest(r)
        if "annotation" in r:
            _validate("nf-review-annotation.schema.json", r["annotation"])
        if "package" in r:
            _validate("nf-review-package.schema.json", r["package"])
    return r


def _rej(code: str, *args: str, root=None, exit_code: int | None = None, verify_state: str | None = None) -> dict:
    env = _run_raw(_rp_argv(args, root)).envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    assert env["error"]["code"] == code, (args, env["error"])
    assert env["error"]["message"] and env["error"]["fix"]
    if exit_code is not None:
        assert env["exit"] == exit_code, (args, env["exit"], exit_code)
    res = env["result"]
    if isinstance(res, dict) and res.get("schema") in RESULT_SCHEMAS:
        _validate(RESULT_SCHEMAS[res["schema"]], res)
        _check_result_digest(res)
        if verify_state is not None:
            assert res["state"] == verify_state, (res["state"], res.get("issues"))
    return env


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
def _doc() -> dict:
    return loads_strict((FX / "source_doc.json").read_bytes())


def _examples() -> dict:
    return loads_strict((FX / "examples.json").read_bytes())


def _setup(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    rd = root / "review-docs"
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "rvd_launch_notes.json").write_bytes((FX / "source_doc.json").read_bytes())
    return root


def _export(root: Path, *extra: str) -> dict:
    return _ok("export", "rvd_launch_notes", "--at", AT, "--by", BY, *extra, root=root)


def _pkg_path(root: Path, pid: str | None = None) -> Path:
    pid = pid or _examples()["package"]["id"]
    return root / "review-packages" / pid / "package.json"


def _pkg(root: Path, pid: str | None = None) -> dict:
    return loads_strict(_pkg_path(root, pid).read_bytes())


def _files(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): sha256_hex(p.read_bytes()) for p in sorted(root.rglob("*")) if p.is_file()}


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + NL)


def _resign_return(ret: dict) -> dict:
    out = copy.deepcopy(ret)
    out.pop("return_digest", None)
    out["return_digest"] = rvp._digest_obj(out)
    return out


def _resign_package(pkg: dict) -> dict:
    out = copy.deepcopy(pkg)
    out.pop("pack_digest", None)
    out["pack_digest"] = rvp._digest_obj(out)
    return out


def _write_pkg(root: Path, pkg: dict, *, html: bool = True) -> None:
    pdir = root / "review-packages" / pkg["id"]
    pdir.mkdir(parents=True, exist_ok=True)
    _write_json(pdir / "package.json", pkg)
    if html:
        (pdir / "index.html").write_bytes(rvp.render_html(pkg).encode("utf-8"))


def _fixture_return(name: str) -> dict:
    return loads_strict((FX / name).read_bytes())


def _write_return(path: Path, ret: dict) -> str:
    path.write_bytes(canonical_bytes(ret) + NL)
    return str(path)


# ================================================================ T01
def test_t01_schemas_errorcodes_cli_docs_pure_python() -> None:
    assert len(SCHEMA_NAMES) == 13
    assert set(rvp.SCHEMA_FILES.values()) == set(SCHEMA_NAMES)
    assert len(rvp.SCHEMA_FILES) == 13
    for name in SCHEMA_NAMES:
        p = SCHEMA_ROOT / name
        assert p.is_file(), name
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), name
        obj = loads_strict(raw)
        assert obj.get("$schema") == "https://json-schema.org/draft/2020-12/schema", name
        Draft202012Validator.check_schema(obj)
        _assert_closed(obj)
    schema_consts = {rvp.SOURCE_SCHEMA, rvp.PACKAGE_SCHEMA, rvp.RETURN_SCHEMA, rvp.EXPORT_SCHEMA, rvp.SHOW_SCHEMA,
                     rvp.READ_SCHEMA, rvp.ANNOTATE_SCHEMA, rvp.IMPORT_SCHEMA, rvp.MERGE_SCHEMA, rvp.LIST_SCHEMA,
                     rvp.VERIFY_SCHEMA, rvp.STORE_SCHEMA}
    assert len(schema_consts) == 12
    assert set(RESULT_SCHEMAS) == {rvp.EXPORT_SCHEMA, rvp.SHOW_SCHEMA, rvp.READ_SCHEMA, rvp.ANNOTATE_SCHEMA,
                                   rvp.IMPORT_SCHEMA, rvp.MERGE_SCHEMA, rvp.LIST_SCHEMA, rvp.VERIFY_SCHEMA}

    codes = {c["code"]: c for c in loads_strict(CODES_FILE.read_bytes())["codes"]}
    module_text = MODULE.read_text(encoding="utf-8")
    for code in ERROR_CODES:
        assert code in codes, code
        assert codes[code]["severity"] == "error" and codes[code]["exit"] == ERR_EXITS[code], (code, codes[code]["exit"])
        assert codes[code]["message"] and codes[code]["fix"]
        assert code in module_text, code
    assert "review-pack" in codes["NF-RVP-003"]["message"] and "review-pack" in codes["NF-RVP-004"]["message"]
    assert "human" in codes["NF-RVP-006"]["message"]

    h = _run_raw(["review-pack", "--help"])
    assert h.returncode == 0, h.stderr[:300]
    for sub in SUBCOMMANDS:
        assert sub in h.stdout, sub
    assert "nf-review-package/1" in h.stdout
    parser = PARSER or nf_cli.build_parser()
    samples = [
        ["review-pack", "export", "rvd_x"],
        ["review-pack", "show", "rvp_x"],
        ["review-pack", "read", "rvp_x", "--block", "b1"],
        ["review-pack", "annotate", "rvp_x", "--block", "b1", "--quote", "q", "--comment", "c", "--by", "bob"],
        ["review-pack", "import", "rvp_x", "--return", "a.json"],
        ["review-pack", "merge", "rvi_x", "--confirm", "--by", "human:a", "--reason", "r"],
        ["review-pack", "list"],
        ["review-pack", "verify"],
    ]
    for argv in samples:
        ns = parser.parse_args(argv)
        assert callable(ns.func), argv
        assert ns.review_pack_cmd == argv[1], argv

    roots = _import_roots(MODULE)
    allowed = {"__future__", "copy", "html", "re", "datetime", "functools", "pathlib", "typing", "jsonschema", "__relative__"}
    assert roots <= allowed, sorted(roots - allowed)
    for banned in ("subprocess", "socket", "urllib", "requests", "http"):
        assert banned not in module_text, banned
    cmd_roots = _import_roots(CMD_MODULE)
    assert cmd_roots <= {"__future__", "os", "pathlib", "__relative__"}, sorted(cmd_roots)

    doc_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 142. " in doc_text and "nf review-pack" in doc_text and "nf-review-package/1" in doc_text
    for sub in SUBCOMMANDS:
        assert "review-pack " + sub in doc_text or "nf review-pack" + " " + sub in doc_text, sub
    assert "NF-RVP-006" in doc_text and "§142" in doc_text or "## 142." in doc_text
    assert "V7-80" in plan_text and "## 10." in plan_text
    for marker in ("S1", "S2", "S3", "S4", "S5"):
        assert marker in plan_text, marker
    assert "task-148" in plan_text


# ================================================================ T02
def test_t02_fixtures_lf_bytes_examples_replay(tmp_path: Path) -> None:
    ex = _examples()
    assert ex["schema"] == "nf-review-package-examples/1"
    for p in sorted(FX.iterdir()):
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), p.name
        raw.decode("utf-8")
        loads_strict(raw)
    doc = _doc()
    src_raw = (FX / "source_doc.json").read_bytes()
    assert rvp.inspect_doc_obj(doc) == []
    assert len(src_raw) == ex["source"]["bytes"] and sha256_hex(src_raw) == ex["source"]["sha256"]
    assert doc["doc_digest"] == ex["source"]["doc_digest"]
    assert [(b["id"], b["digest"]) for b in doc["blocks"]] == [(b["id"], b["digest"]) for b in ex["source"]["blocks"]]
    for b in doc["blocks"]:
        assert b["digest"] == sha256_hex(canonical_bytes({"id": b["id"], "text": b["text"]}) + NL)

    root = _setup(tmp_path)
    src_before = (root / "review-docs" / "rvd_launch_notes.json").read_bytes()
    exp = _export(root)
    assert exp["package_id"] == ex["package"]["id"] and exp["pack_digest"] == ex["package"]["pack_digest"]
    assert exp["blocks_count"] == ex["package"]["blocks_count"] == len(doc["blocks"])
    assert exp["package_sha256"] == ex["package"]["package_sha256"]
    assert exp["html_sha256"] == ex["package"]["html_sha256"]
    assert (root / "review-packages" / exp["package_id"] / "index.html").stat().st_size == ex["package"]["html_bytes"]
    assert (root / "review-docs" / "rvd_launch_notes.json").read_bytes() == src_before
    pkg = _pkg(root)
    _validate("nf-review-package.schema.json", pkg)
    assert pkg["pack_digest"] == rvp._digest_obj(rvp._without(pkg, "pack_digest"))

    # fixtures returns: LF bytes sha256 + return_digest match examples; import replay gives pinned anchors
    for name in ("annotations_return.json", "annotations_partial.json"):
        fx = _fixture_return(name)
        info = ex["returns"][name]
        raw = (FX / name).read_bytes()
        assert sha256_hex(raw) == info["sha256"]
        assert fx["return_digest"] == info["return_digest"] == rvp._digest_obj(rvp._without(fx, "return_digest"))
        assert fx["package_id"] == pkg["id"] and fx["pack_digest"] == pkg["pack_digest"]
        for a in fx["annotations"]:
            _validate("nf-review-annotation.schema.json", a)
        assert len(fx["annotations"]) == info["counts"]["annotations"]
        r = _ok("import", pkg["id"], "--return", str(FX / name), "--at", IMPORT_AT, root=root)
        assert r["id"] == info["import_id"]
        assert r["counts"] == info["counts"]
        assert r["already"] is False and r["written"] is True
        brief = []
        for g in r["anchors"]:
            if g["status"] == "resolved":
                brief.append({k: g[k] for k in ("annotation_id", "status", "block_id", "offset", "occurrences", "quote_digest", "block_digest")})
            else:
                brief.append({"annotation_id": g["annotation_id"], "status": g["status"], "block_id": g["block_id"],
                              "reason": g["reason"], "offset": None, "quote_digest": None, "block_digest": None})
        assert brief == info["anchors"], name
        stored = loads_strict((root / "review-imports" / (r["id"] + ".json")).read_bytes())
        assert stored == r
        _validate("nf-review-import.schema.json", stored)

    # merge replay (fixed at/by/reason) matches examples store/merge digests
    m = _ok("merge", ex["merge"]["import_id"], "--confirm", "--by", ex["merge"]["by"], "--reason", ex["merge"]["reason"], "--at", MERGE_AT, root=root)
    assert m["merged"] == ex["merge"]["merged"] and m["already_merged"] == ex["merge"]["already_merged"]
    assert m["skipped_unresolved"] == ex["merge"]["skipped_unresolved"]
    assert m["store_digest"] == ex["merge"]["store_digest"] and m["merge_digest"] == ex["merge"]["merge_digest"]
    assert m["counts"]["merged_total"] == ex["merge"]["merged_annotations"] == 3
    store = loads_strict((root / "review-annotations" / "rvd_launch_notes.json").read_bytes())
    _validate("nf-review-annotations-store.schema.json", store)
    assert store["store_digest"] == ex["merge"]["store_digest"]
    v = _ok("verify", root=root)
    assert v["state"] == "current" and v["verified"] is True
    assert v["counts"]["packages"] == 1 and v["counts"]["imports"] == 2 and v["counts"]["stores"] == 1
    assert v["counts"]["merged_annotations"] == 3 and v["counts"]["annotations_resolved"] == 4 and v["counts"]["annotations_unresolved"] == 3


# ================================================================ T03
def test_t03_schema_semantics_and_digest_rules() -> None:
    doc = _doc()
    _validate("nf-review-source-doc.schema.json", doc)
    _invalid("nf-review-source-doc.schema.json", {k: v for k, v in doc.items() if k != "doc_digest"})
    _invalid("nf-review-source-doc.schema.json", dict(doc, extra=1))
    _invalid("nf-review-source-doc.schema.json", dict(doc, blocks=[]))
    _invalid("nf-review-source-doc.schema.json", dict(doc, id="doc1"))
    bad = copy.deepcopy(doc)
    bad["blocks"][0]["text"] = "变了"
    assert "block_digest_mismatch" in {i["code"] for i in rvp.inspect_doc_obj(bad)}
    bad2 = copy.deepcopy(doc)
    bad2["title"] = "改了标题"
    assert "doc_digest_mismatch" in {i["code"] for i in rvp.inspect_doc_obj(bad2)}
    bad3 = copy.deepcopy(doc)
    bad3["blocks"][1]["id"] = bad3["blocks"][0]["id"]
    assert "block_id_duplicate" in {i["code"] for i in rvp.inspect_doc_obj(bad3)}

    # digest rules: digest == sha256(canonical JSON + LF)
    b0 = doc["blocks"][0]
    assert rvp.block_digest(b0["id"], b0["text"]) == sha256_hex(canonical_bytes({"id": b0["id"], "text": b0["text"]}) + NL)
    assert rvp._digest_obj(doc) == sha256_hex(canonical_bytes(doc) + NL)
    pid = rvp.package_id_for(doc["id"], doc["doc_digest"])
    assert pid == rvp.package_id_for(doc["id"], doc["doc_digest"]) and pid.startswith("rvp_") and len(pid) == 20
    a = {"id": "", "package_id": pid, "block_id": "b1", "block_digest": b0["digest"], "quote": "离线优先", "comment": "c", "by": "bob", "at": AT}
    aid = rvp.annotation_id_for(a)
    a["id"] = aid
    assert aid == rvp.annotation_id_for(a) and aid.startswith("rva_") and len(aid) == 20
    _validate("nf-review-annotation.schema.json", a)
    _invalid("nf-review-annotation.schema.json", {k: v for k, v in a.items() if k != "quote"})
    _invalid("nf-review-annotation.schema.json", dict(a, block_digest="xyz"))
    _invalid("nf-review-annotation.schema.json", dict(a, extra="no"))

    # package schema closed: readonly/source_editable const + additionalProperties
    pkg = {"schema": "nf-review-package/1", "id": pid, "title": doc["title"], "doc_id": doc["id"], "doc_digest": doc["doc_digest"],
           "readonly": True, "source_editable": False,
           "blocks": [{"id": b["id"], "text": b["text"], "digest": b["digest"]} for b in doc["blocks"]],
           "source": {"path": "review-docs/rvd_launch_notes.json", "file_sha256": "0" * 64},
           "created_at": AT, "by": BY, "pack_digest": "0" * 64}
    _validate("nf-review-package.schema.json", pkg)
    _invalid("nf-review-package.schema.json", dict(pkg, readonly=False))
    _invalid("nf-review-package.schema.json", dict(pkg, source_editable=True))
    _invalid("nf-review-package.schema.json", dict(pkg, extra=1))
    _invalid("nf-review-package.schema.json", {k: v for k, v in pkg.items() if k != "pack_digest"})

    # semantic tamper codes via _inspect_package_raw (resealed where needed)
    sealed = _resign_package(pkg)
    obj, issues = rvp._inspect_package_raw(canonical_bytes(sealed) + NL)
    assert issues == [], issues
    obj, issues = rvp._inspect_package_raw(canonical_bytes(dict(sealed, readonly=False)) + NL)
    assert {"readonly_invalid"} <= {i["code"] for i in issues}
    obj, issues = rvp._inspect_package_raw(canonical_bytes(_resign_package(dict(sealed, source_editable=True))) + NL)
    assert {"source_editable_invalid"} <= {i["code"] for i in issues}
    obj, issues = rvp._inspect_package_raw(canonical_bytes(_resign_package(dict(sealed, id="rvp_" + "0" * 16))) + NL)
    assert {"package_id_mismatch"} <= {i["code"] for i in issues}
    obj, issues = rvp._inspect_package_raw(canonical_bytes(dict(sealed, pack_digest="0" * 64)) + NL)
    assert {"pack_digest_mismatch"} <= {i["code"] for i in issues}
    tmpblk = copy.deepcopy(sealed)
    tmpblk["blocks"][0]["digest"] = "0" * 64
    obj, issues = rvp._inspect_package_raw(canonical_bytes(_resign_package(tmpblk)) + NL)
    assert {"block_digest_mismatch"} <= {i["code"] for i in issues}
    obj, issues = rvp._inspect_package_raw(canonical_bytes(_resign_package(dict(sealed, extra=1))) + NL)
    assert {"schema_invalid"} <= {i["code"] for i in issues}

    # compute_anchor unit: offsets / first occurrence / occurrences / unresolved reasons
    blocks = {b["id"]: {"id": b["id"], "text": b["text"], "digest": b["digest"]} for b in doc["blocks"]}
    quote = "审阅"
    an = {"id": "rva_unit", "block_id": "b3", "block_digest": blocks["b3"]["digest"], "quote": quote}
    g = rvp.compute_anchor(an, blocks)
    assert g["status"] == "resolved" and g["offset"] == blocks["b3"]["text"].find(quote) and g["occurrences"] == blocks["b3"]["text"].count(quote) >= 2
    assert g["quote_digest"] == sha256_hex(quote.encode("utf-8")) and g["block_digest"] == blocks["b3"]["digest"]
    miss = rvp.compute_anchor(dict(an, block_id="nope"), blocks)
    dg = rvp.compute_anchor(dict(an, block_id="b2"), blocks)
    qt = rvp.compute_anchor(dict(an, block_id="b2", block_digest=blocks["b2"]["digest"], quote="不存在"), blocks)
    assert [miss["reason"], dg["reason"], qt["reason"]] == ["block_missing", "block_digest_mismatch", "quote_mismatch"]
    for u in (miss, dg, qt):
        assert u["status"] == "unresolved" and u["offset"] is None and u["quote_digest"] is None and u["block_digest"] is None


# ================================================================ T04
def test_t04_export_readonly_view_source_unchanged(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    doc = _doc()
    src_path = root / "review-docs" / "rvd_launch_notes.json"
    src_raw = src_path.read_bytes()
    exp = _export(root)
    pid = exp["package_id"]
    pdir = root / "review-packages" / pid
    pkg = _pkg(root)
    _validate("nf-review-package.schema.json", pkg)
    assert pkg["schema"] == "nf-review-package/1"
    assert pkg["readonly"] is True and pkg["source_editable"] is False
    assert pkg["doc_id"] == doc["id"] and pkg["doc_digest"] == doc["doc_digest"] and pkg["title"] == doc["title"]
    assert pkg["blocks"] == [{"id": b["id"], "text": b["text"], "digest": b["digest"]} for b in doc["blocks"]]
    assert pkg["source"] == {"path": "review-docs/rvd_launch_notes.json", "file_sha256": sha256_hex(src_raw)}
    assert pkg["created_at"] == AT and pkg["by"] == BY
    assert pkg["pack_digest"] == rvp._digest_obj(rvp._without(pkg, "pack_digest"))
    assert exp["package_path"] == "review-packages/%s/package.json" % pid and exp["html_path"] == "review-packages/%s/index.html" % pid
    assert exp["source"]["unchanged"] is True and exp["source"]["bytes"] == len(src_raw)
    assert exp["changed"] is True and exp["written"] is True and exp["already"] is False
    # source bytes unchanged; only the two package files were created
    assert src_path.read_bytes() == src_raw and sha256_hex(src_path.read_bytes()) == sha256_hex(src_raw)
    assert sorted(_files(root)) == sorted([
        "review-docs/rvd_launch_notes.json", "review-packages/%s/package.json" % pid, "review-packages/%s/index.html" % pid])

    # HTML: self-contained readable, readonly labels, escaped block text, no scripts/links
    html_raw = (pdir / "index.html").read_bytes()
    assert html_raw == rvp.render_html(pkg).encode("utf-8")
    assert sha256_hex(html_raw) == exp["html_sha256"]
    html_text = html_raw.decode("utf-8")
    for marker in ("只读审阅包", "READONLY", "readonly=true", "source_editable=false", "不可编辑真源", "<!doctype html>", "<style>"):
        assert marker in html_text, marker
    for b in doc["blocks"]:
        assert 'data-block-id="' + b["id"] + '"' in html_text and b["digest"] in html_text
        if b["id"] != "b4":
            assert b["text"] in html_text
    assert "<script" not in html_text.lower() and "alert('review')</script>" not in html_text
    assert "&lt;script&gt;alert(&#x27;review&#x27;)&lt;/script&gt;" in html_text
    for banned in ("http://", "https://", "<link", " src=", "javascript:", "@import"):
        assert banned not in html_text, banned

    # show / read
    sh = _ok("show", pid, root=root)
    assert sh["state"] == "current" and sh["package"] == pkg and sh["issues"] == []
    assert sh["sidecar"] == {"present": False, "annotations_count": 0, "return_digest": None, "state": "absent"}
    rd = _ok("read", pid, root=root)
    assert rd["format"] == "text" and rd["state"] == "current" and rd["readonly"] is True and rd["source_editable"] is False
    assert rd["blocks"] == pkg["blocks"] and rd["title"] == pkg["title"]
    for b in doc["blocks"]:
        assert b["text"] in rd["text"] and "=== 块 " + b["id"] + " " in rd["text"]
    assert "只读审阅包" in rd["text"] and "READONLY" in rd["text"]
    rb = _ok("read", pid, "--block", "b2", root=root)
    assert rb["blocks"] == [pkg["blocks"][1]] and doc["blocks"][1]["text"] in rb["text"]
    assert doc["blocks"][0]["text"] not in rb["text"]
    rh = _ok("read", pid, "--format", "html", root=root)
    assert rh["text"] == html_text and rh["blocks"] == pkg["blocks"]
    _rej("NF-RVP-002", "read", pid, "--block", "b_missing", root=root)
    _rej("NF-RVP-001", "read", pid, "--format", "html", "--block", "b2", root=root)

    # repeated export -> already, zero write; different --at/--by still reuses existing valid package
    snap = _files(root)
    again = _export(root)
    assert again["already"] is True and again["changed"] is False and again["written"] is False
    assert again["package_id"] == pid and again["package_sha256"] == exp["package_sha256"]
    assert _files(root) == snap
    again2 = _ok("export", "rvd_launch_notes", "--at", "2026-12-21T00:00:00Z", "--by", "human:other", root=root)
    assert again2["already"] is True and again2["created_at"] == AT and again2["by"] == BY
    assert _files(root) == snap
    # no edit / write-block command exists: review-pack has no edit/patch/update subcommand
    help_text = _run_raw(["review-pack", "--help"]).stdout
    for badcmd in (" edit", " update", " patch", " write-block"):
        assert badcmd not in help_text
    assert not list(root.rglob("*.tmp")) and not list(root.rglob(".nf-tmp-*"))


# ================================================================ T05
def test_t05_annotate_sidecar_only_idempotent_conflict(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    pdir = root / "review-packages" / pid
    pkg = _pkg(root)
    protected = {rel: sha256_hex((root / rel).read_bytes()) for rel in (
        "review-packages/%s/package.json" % pid, "review-packages/%s/index.html" % pid, "review-docs/rvd_launch_notes.json")}
    b2 = next(b for b in pkg["blocks"] if b["id"] == "b2")
    b3 = next(b for b in pkg["blocks"] if b["id"] == "b3")

    r1 = _ok("annotate", pid, "--block", "b2", "--quote", "更清晰的版本差异", "--comment", "建议补充示例截图。",
             "--by", "reviewer:bob", "--at", "2026-12-20T01:40:00Z", "--id", "rva_t05_bob", root=root)
    assert r1["annotation_id"] == "rva_t05_bob" and r1["changed"] is True and r1["written"] is True and r1["already"] is False
    assert r1["return_path"] == "review-packages/%s/annotations.json" % pid
    assert r1["annotations_count"] == 1
    ann = r1["annotation"]
    _validate("nf-review-annotation.schema.json", ann)
    assert ann["package_id"] == pid and ann["block_id"] == "b2" and ann["block_digest"] == b2["digest"]
    assert ann["quote"] == "更清晰的版本差异" and ann["comment"] == "建议补充示例截图。" and ann["by"] == "reviewer:bob" and ann["at"] == "2026-12-20T01:40:00Z"
    side = pdir / "annotations.json"
    assert side.exists()
    ret = loads_strict(side.read_bytes())
    _validate("nf-review-annotation-return.schema.json", ret)
    assert ret["return_digest"] == rvp._digest_obj(rvp._without(ret, "return_digest")) == r1["return_digest"]
    assert ret["package_id"] == pid and ret["pack_digest"] == pkg["pack_digest"] and ret["doc_id"] == pkg["doc_id"] and ret["doc_digest"] == pkg["doc_digest"]
    assert ret["annotations"] == [ann]
    assert side.read_bytes() == canonical_bytes(ret) + NL

    # package/HTML/source remain byte-identical (only sidecar created)
    for rel, sha in protected.items():
        assert sha256_hex((root / rel).read_bytes()) == sha, rel
    snap_after_first = _files(root)
    assert set(snap_after_first) == set(protected) | {"review-packages/%s/annotations.json" % pid}

    # second annotation with auto id; quote "审阅" occurs multiple times in b3
    r2 = _ok("annotate", pid, "--block", "b3", "--quote", "审阅", "--comment", "保留审阅约定。",
             "--by", "reviewer:carol", "--at", "2026-12-20T01:41:00Z", root=root)
    assert r2["annotation_id"].startswith("rva_") and len(r2["annotation_id"]) == 20
    assert r2["annotations_count"] == 2 and r2["annotation"]["block_digest"] == b3["digest"]
    assert r2["annotation_id"] == rvp.annotation_id_for(r2["annotation"])
    for rel, sha in protected.items():
        assert sha256_hex((root / rel).read_bytes()) == sha, rel
    ret2 = loads_strict(side.read_bytes())
    assert [a["id"] for a in ret2["annotations"]] == ["rva_t05_bob", r2["annotation_id"]]

    # idempotent re-annotate: same content -> already=true zero write
    snap2 = _files(root)
    same = _ok("annotate", pid, "--block", "b2", "--quote", "更清晰的版本差异", "--comment", "建议补充示例截图。",
               "--by", "reviewer:bob", "--at", "2026-12-20T01:40:00Z", "--id", "rva_t05_bob", root=root)
    assert same["already"] is True and same["changed"] is False and same["written"] is False
    assert same["annotations_count"] == 2 and same["annotation"] == ann
    assert _files(root) == snap2

    # same id different content -> conflict NF-RVP-005 zero write
    _rej("NF-RVP-005", "annotate", pid, "--block", "b2", "--quote", "更清晰的版本差异", "--comment", "不同意见",
         "--by", "reviewer:bob", "--at", "2026-12-20T01:40:00Z", "--id", "rva_t05_bob", root=root, exit_code=3)
    assert _files(root) == snap2

    # bad block / bad quote / empty comment / missing by / bad at -> rejected zero write
    _rej("NF-RVP-002", "annotate", pid, "--block", "b_missing", "--quote", "x", "--comment", "c", "--by", "bob", root=root)
    _rej("NF-RVP-001", "annotate", pid, "--block", "b2", "--quote", "不在块里的话", "--comment", "c", "--by", "bob", root=root, exit_code=2)
    _rej("NF-RVP-001", "annotate", pid, "--block", "b2", "--quote", "更快的检索", "--comment", "  ", "--by", "bob", root=root, exit_code=2)
    _rej("NF-RVP-001", "annotate", pid, "--block", "b2", "--quote", "更快的检索", "--comment", "c", "--by", " ", root=root, exit_code=2)
    _rej("NF-RVP-001", "annotate", pid, "--block", "b2", "--quote", "更快的检索", "--comment", "c", "--by", "bob", "--at", "2026-12-20 01:00", root=root, exit_code=2)
    _rej("NF-RVP-001", "annotate", pid, "--block", "b2", "--quote", "更快的检索", "--comment", "c", "--by", "bob", "--id", "bad_id", root=root, exit_code=2)
    assert _files(root) == snap2
    # source still matches doc, verify current
    assert sha256_hex((root / "review-docs" / "rvd_launch_notes.json").read_bytes()) == sha256_hex((FX / "source_doc.json").read_bytes())
    assert _ok("verify", root=root)["state"] == "current"


# ================================================================ T06
def test_t06_import_exact_anchor_offsets_multiple_idempotent(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    pkg = _pkg(root)
    bmap = {b["id"]: b for b in pkg["blocks"]}
    _ok("annotate", pid, "--block", "b2", "--quote", "更快的检索", "--comment", "第一条：b2 唯一子串。",
        "--by", "reviewer:bob", "--at", "2026-12-20T01:40:00Z", "--id", "rva_t06_one", root=root)
    _ok("annotate", pid, "--block", "b3", "--quote", "审阅", "--comment", "第二条：b3 重复子串取首次出现。",
        "--by", "reviewer:carol", "--at", "2026-12-20T01:41:00Z", "--id", "rva_t06_two", root=root)
    side = loads_strict((root / "review-packages" / pid / "annotations.json").read_bytes())
    assert side["pack_digest"] == pkg["pack_digest"]

    imp = _ok("import", pid, "--at", IMPORT_AT, root=root)
    assert imp["schema"] == "nf-review-import/1" and imp["already"] is False and imp["written"] is True
    assert imp["package_id"] == pid and imp["pack_digest"] == pkg["pack_digest"] and imp["doc_digest"] == pkg["doc_digest"]
    assert imp["return_digest"] == side["return_digest"] and imp["imported_at"] == IMPORT_AT
    assert imp["counts"] == {"annotations": 2, "resolved": 2, "unresolved": 0}
    assert imp["annotations"] == side["annotations"]
    assert imp["id"] == rvp.import_id_for(pid, pkg["pack_digest"], side["return_digest"])
    for g in imp["anchors"]:
        ann = next(a for a in side["annotations"] if a["id"] == g["annotation_id"])
        blk = bmap[ann["block_id"]]
        assert g["status"] == "resolved" and "reason" not in g
        assert g["block_id"] == ann["block_id"] and g["block_digest"] == blk["digest"] == ann["block_digest"]
        assert g["quote"] == ann["quote"]
        assert g["offset"] == blk["text"].find(ann["quote"])
        assert g["occurrences"] == blk["text"].count(ann["quote"])
        assert g["quote_digest"] == sha256_hex(ann["quote"].encode("utf-8"))
        assert blk["text"][g["offset"]: g["offset"] + len(ann["quote"])] == ann["quote"]
    a2 = next(g for g in imp["anchors"] if g["annotation_id"] == "rva_t06_two")
    assert a2["offset"] == bmap["b3"]["text"].find("审阅") and a2["occurrences"] >= 2
    rec_path = root / "review-imports" / (imp["id"] + ".json")
    assert rec_path.read_bytes() == canonical_bytes(imp) + NL
    _validate("nf-review-import.schema.json", loads_strict(rec_path.read_bytes()))

    # repeated import of the same return: idempotent already, zero write, first imported_at preserved
    imp_snap = rec_path.read_bytes()
    imp2 = _ok("import", pid, "--at", "2026-12-20T02:00:00Z", root=root)
    assert imp2["already"] is True and imp2["written"] is False and imp2["id"] == imp["id"]
    assert imp2["imported_at"] == IMPORT_AT and imp2["counts"] == imp["counts"]
    assert rec_path.read_bytes() == imp_snap
    assert _validate("nf-review-import.schema.json", imp2) is None

    # verify root / package / import scopes + expect-digest
    v = _ok("verify", root=root)
    assert v["state"] == "current" and v["verified"] is True and v["scope"] == {"kind": "root", "target": None}
    assert v["counts"]["packages"] == 1 and v["counts"]["imports"] == 1 and v["counts"]["stores"] == 0
    assert v["counts"]["annotations_resolved"] == 2 and v["counts"]["annotations_unresolved"] == 0
    assert v["issues"] == [] and v["state_digest"] is not None
    vp = _ok("verify", pid, root=root)
    assert vp["scope"]["kind"] == "package" and vp["state"] == "current" and vp["state_digest"] == v["state_digest"]
    vi = _ok("verify", imp["id"], root=root)
    assert vi["scope"]["kind"] == "import" and vi["scope"]["target"] == imp["id"] and vi["state"] == "current"
    assert [r["id"] for r in vi["imports"]] == [imp["id"]] and [r["id"] for r in vi["packages"]] == [pid]
    vd = _ok("verify", "--expect-digest", v["state_digest"], root=root)
    assert vd["state"] == "current" and vd["state_digest"] == v["state_digest"]
    env = _rej("NF-RVP-004", "verify", "--expect-digest", "0" * 64, root=root, exit_code=3, verify_state="stale")
    assert "expected_digest_mismatch" in {i["code"] for i in env["result"]["issues"]}
    _rej("NF-RVP-001", "verify", "--expect-digest", "zz", root=root, exit_code=2)
    _rej("NF-RVP-002", "verify", "rvp_" + "0" * 16, root=root, exit_code=3)
    _rej("NF-RVP-002", "verify", "rvi_" + "0" * 16, root=root, exit_code=3)
    # empty root: current with zero counts, no directory created
    empty = tmp_path / "empty_root"
    ev = _ok("verify", root=empty)
    assert ev["state"] == "current" and ev["verified"] is True and ev["counts"]["packages"] == 0 and ev["counts"]["stores"] == 0
    assert ev["state_digest"] is None and not empty.exists()
    le = _ok("list", root=empty)
    assert le["counts"]["packages"] == 0 and le["packages"] == [] and not empty.exists()
    # import with no sidecar -> not found
    root_no = _setup(tmp_path, "root_no_sidecar")
    e_no = _export(root_no)
    _rej("NF-RVP-002", "import", e_no["package_id"], root=root_no, exit_code=3)


# ================================================================ T07
def test_t07_unresolved_missing_digest_quote_no_misanchor(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    pkg = _pkg(root)
    b3 = next(b for b in pkg["blocks"] if b["id"] == "b3")
    imp = _ok("import", pid, "--return", str(FX / "annotations_partial.json"), "--at", IMPORT_AT, root=root)
    assert imp["counts"] == {"annotations": 4, "resolved": 1, "unresolved": 3}
    assert imp["already"] is False and imp["written"] is True
    by_id = {g["annotation_id"]: g for g in imp["anchors"]}
    g1 = by_id["rva_fixture_p1_resolved"]
    quote = "审阅意见只写在 sidecar 批注里"
    assert g1["status"] == "resolved" and "reason" not in g1
    assert g1["block_id"] == "b3" and g1["offset"] == b3["text"].find(quote) and g1["occurrences"] == b3["text"].count(quote)
    assert g1["quote_digest"] == sha256_hex(quote.encode("utf-8")) and g1["block_digest"] == b3["digest"]
    assert b3["text"][g1["offset"]: g1["offset"] + len(quote)] == quote
    for aid, reason in (("rva_fixture_p2_missing", "block_missing"),
                        ("rva_fixture_p3_digest", "block_digest_mismatch"),
                        ("rva_fixture_p4_quote", "quote_mismatch")):
        g = by_id[aid]
        assert g["status"] == "unresolved" and g["reason"] == reason, (aid, g)
        assert g["offset"] is None and g["quote_digest"] is None and g["block_digest"] is None, "unresolved 不得带锚点: " + aid
        assert "occurrences" not in g
    # stored anchors exactly match; no bogus anchor in the import record
    rec = loads_strict((root / "review-imports" / (imp["id"] + ".json")).read_bytes())
    assert rec["anchors"] == imp["anchors"] and rec["counts"] == imp["counts"]
    assert sum(1 for g in rec["anchors"] if g["status"] == "resolved") == 1
    assert sum(1 for g in rec["anchors"] if g["offset"] is not None) == 1
    assert _ok("verify", root=root)["state"] == "current"

    # binding checks with crafted returns (never silently anchored)
    valid = _fixture_return("annotations_return.json")
    snap = _files(root)
    wrong_pkg = copy.deepcopy(valid)
    wrong_pkg["package_id"] = "rvp_" + "0" * 16
    for a in wrong_pkg["annotations"]:
        a["package_id"] = "rvp_" + "0" * 16
    _rej("NF-RVP-003", "import", pid, "--return", _write_return(tmp_path / "wrong_pkg.json", _resign_return(wrong_pkg)), root=root, exit_code=3)
    wrong_doc = copy.deepcopy(valid)
    wrong_doc["doc_digest"] = "0" * 64
    _rej("NF-RVP-003", "import", pid, "--return", _write_return(tmp_path / "wrong_doc.json", _resign_return(wrong_doc)), root=root, exit_code=3)
    wrong_ret_pack = copy.deepcopy(valid)
    wrong_ret_pack["pack_digest"] = "0" * 64
    _rej("NF-RVP-004", "import", pid, "--return", _write_return(tmp_path / "wrong_pack.json", _resign_return(wrong_ret_pack)), root=root, exit_code=3)
    tam = copy.deepcopy(valid)
    tam["annotations"][0]["comment"] += "（改）"
    _rej("NF-RVP-003", "import", pid, "--return", _write_return(tmp_path / "tampered_return.json", tam), root=root, exit_code=3)
    dup = copy.deepcopy(valid)
    dup["annotations"].append(copy.deepcopy(dup["annotations"][0]))
    _rej("NF-RVP-005", "import", pid, "--return", _write_return(tmp_path / "dup_same.json", _resign_return(dup)), root=root, exit_code=3)
    dup2 = copy.deepcopy(valid)
    ex = copy.deepcopy(dup2["annotations"][0])
    ex["comment"] = "同 id 不同内容"
    dup2["annotations"].append(ex)
    _rej("NF-RVP-005", "import", pid, "--return", _write_return(tmp_path / "dup_diff.json", _resign_return(dup2)), root=root, exit_code=3)
    _rej("NF-RVP-003", "import", pid, "--return", _write_return(tmp_path / "bad_ann_pkg.json", _resign_return(dict(copy.deepcopy(valid), package_id=pid, annotations=[dict(copy.deepcopy(valid["annotations"][0]), package_id="rvp_" + "1" * 16)]))), root=root, exit_code=3)
    _rej("NF-RVP-002", "import", pid, "--return", str(tmp_path / "no_such_return.json"), root=root, exit_code=3)
    assert _files(root) == snap, "rejected imports must be zero-write"


# ================================================================ T08
def test_t08_stale_source_changed_package_changed_expect_digest(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    src = root / "review-docs" / "rvd_launch_notes.json"
    orig = src.read_bytes()
    imp = _ok("import", pid, "--return", str(FX / "annotations_return.json"), "--at", IMPORT_AT, root=root)
    assert _ok("verify", root=root)["state"] == "current"

    # a. source bytes changed (extra trailing newline) -> stale, fail-closed for verify/import/merge
    src.write_bytes(orig + NL)
    env = _rej("NF-RVP-004", "verify", root=root, exit_code=3, verify_state="stale")
    codes = {i["code"] for i in env["result"]["issues"]}
    assert "source_changed" in codes, codes
    _rej("NF-RVP-004", "import", pid, "--return", str(FX / "annotations_partial.json"), root=root, exit_code=3)
    _rej("NF-RVP-004", "merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", MERGE_REASON, root=root, exit_code=3)
    sh = _ok("show", pid, root=root)
    assert sh["state"] == "stale" and "source_changed" in {i["code"] for i in sh["issues"]}
    rd = _ok("read", pid, root=root)
    assert rd["state"] == "stale" and "source_changed" in {i["code"] for i in rd["issues"]}
    lst = _ok("list", root=root)
    assert lst["packages"][0]["state"] == "stale" and lst["imports"][0]["state"] == "stale"
    src.write_bytes(orig)
    assert _ok("verify", root=root)["state"] == "current"

    # b. source properly edited + re-sealed: still stale against old package pins
    doc = _doc()
    doc["blocks"][1]["text"] = doc["blocks"][1]["text"] + "（修订）"
    doc["blocks"][1]["digest"] = rvp.block_digest("b2", doc["blocks"][1]["text"])
    doc["doc_digest"] = rvp._digest_obj(rvp._without(doc, "doc_digest"))
    assert rvp.inspect_doc_obj(doc) == []
    src.write_bytes(canonical_bytes(doc) + NL)
    env = _rej("NF-RVP-004", "verify", root=root, exit_code=3, verify_state="stale")
    codes = {i["code"] for i in env["result"]["issues"]}
    assert {"source_changed", "source_doc_digest_mismatch", "source_block_mismatch"} <= codes, codes
    _rej("NF-RVP-004", "import", pid, "--return", str(FX / "annotations_return.json"), root=root, exit_code=3)
    _rej("NF-RVP-004", "merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", MERGE_REASON, root=root, exit_code=3)
    assert _ok("show", pid, root=root)["state"] == "stale"
    # re-export edited source -> new package id (derived from new doc_digest); new package is current, old stays stale
    exp2 = _ok("export", "rvd_launch_notes", "--at", AT, "--by", BY, root=root)
    pid2 = exp2["package_id"]
    assert pid2 != pid and exp2["already"] is False and exp2["changed"] is True
    assert _pkg(root, pid2)["doc_digest"] == doc["doc_digest"]
    assert _ok("verify", pid2, root=root)["state"] == "current"
    env = _rej("NF-RVP-004", "verify", pid, root=root, exit_code=3, verify_state="stale")
    assert "source_changed" in {i["code"] for i in env["result"]["issues"]}
    # restore original source -> old package/import current again; new package now stale
    src.write_bytes(orig)
    assert _ok("verify", pid, root=root)["state"] == "current"
    _rej("NF-RVP-004", "verify", pid2, root=root, exit_code=3, verify_state="stale")

    # c. package changed after annotation/import: still self-valid but pack_digest differs from bindings -> stale
    root2 = _setup(tmp_path, "root2")
    e = _export(root2)
    p2 = e["package_id"]
    imp2 = _ok("import", p2, "--return", str(FX / "annotations_return.json"), "--at", IMPORT_AT, root=root2)
    _ok("annotate", p2, "--block", "b1", "--quote", "离线优先", "--comment", "先批注，再变包。", "--by", "reviewer:bob", root=root2)
    pkg = _pkg(root2)
    changed = _resign_package(dict(pkg, by="human:someone-else"))
    _write_pkg(root2, changed, html=True)
    assert rvp._inspect_package_raw(_pkg_path(root2).read_bytes())[1] == []
    env = _rej("NF-RVP-004", "verify", root=root2, exit_code=3, verify_state="stale")
    codes = {i["code"] for i in env["result"]["issues"]}
    assert "package_changed" in codes and "source_changed" not in codes, codes
    assert _ok("show", p2, root=root2)["state"] == "stale"
    _rej("NF-RVP-004", "import", p2, "--return", str(FX / "annotations_return.json"), root=root2, exit_code=3)
    _rej("NF-RVP-004", "merge", imp2["id"], "--confirm", "--by", MERGE_BY, "--reason", MERGE_REASON, root=root2, exit_code=3)
    _rej("NF-RVP-004", "annotate", p2, "--block", "b1", "--quote", "离线优先", "--comment", "旧 sidecar 绑旧包", "--by", "bob", root=root2, exit_code=3)
    # verify scope package: still stale report
    env2 = _rej("NF-RVP-004", "verify", p2, root=root2, exit_code=3, verify_state="stale")
    assert "package_changed" in {i["code"] for i in env2["result"]["issues"]}
    assert not (root2 / "review-annotations").exists(), "stale merge must be zero-write"


# ================================================================ T09
def test_t09_merge_gate_confirm_human_reason_zero_write(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    imp = _ok("import", pid, "--return", str(FX / "annotations_return.json"), "--at", IMPORT_AT, root=root)
    iid = imp["id"]
    snap = _files(root)
    bad_argvs = [
        ["merge", iid],
        ["merge", iid, "--confirm"],
        ["merge", iid, "--confirm", "--by", "human:alice"],
        ["merge", iid, "--confirm", "--by", "human:alice", "--reason", ""],
        ["merge", iid, "--confirm", "--by", "human:alice", "--reason", "   "],
        ["merge", iid, "--confirm", "--by", "cli", "--reason", "ok"],
        ["merge", iid, "--confirm", "--by", "auto", "--reason", "ok"],
        ["merge", iid, "--confirm", "--by", "ai:bot", "--reason", "ok"],
        ["merge", iid, "--confirm", "--by", "bot", "--reason", "ok"],
        ["merge", iid, "--confirm", "--by", "system", "--reason", "ok"],
        ["merge", iid, "--confirm", "--by", "agent", "--reason", "ok"],
        ["merge", iid, "--confirm", "--by", "human:", "--reason", "ok"],
        ["merge", iid, "--confirm", "--by", "human:al ice", "--reason", "ok"],
        ["merge", iid, "--confirm", "--by", "human:alice", "--reason", "x" * 1001],
        ["merge", iid, "--by", "human:alice", "--reason", "no confirm"],
    ]
    for argv in bad_argvs:
        _rej("NF-RVP-006", *argv, root=root, exit_code=1)
        assert _files(root) == snap, argv
    assert not (root / "review-annotations").exists(), "gate rejection must not create store"
    assert _ok("verify", root=root)["state"] == "current"
    assert _ok("list", root=root)["stores"] == []
    # gate passes with confirm + named human (no human: prefix) + non-empty reason
    ok = _ok("merge", iid, "--confirm", "--by", "alice", "--reason", "同意合并", "--at", MERGE_AT, root=root)
    assert ok["changed"] is True and ok["merge_by"] == "human:alice" and ok["merged"]
    assert (root / "review-annotations" / "rvd_launch_notes.json").exists()


# ================================================================ T10
def test_t10_merge_resolved_into_independent_store_provenance(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    src = root / "review-docs" / "rvd_launch_notes.json"
    src_before = src.read_bytes()
    pkg_before = _pkg_path(root).read_bytes()
    html_path = root / "review-packages" / pid / "index.html"
    html_before = html_path.read_bytes()
    pkg = _pkg(root)
    imp = _ok("import", pid, "--return", str(FX / "annotations_return.json"), "--at", IMPORT_AT, root=root)
    ex = _examples()["merge"]
    m = _ok("merge", imp["id"], "--confirm", "--by", "alice", "--reason", MERGE_REASON, "--at", MERGE_AT, root=root)
    assert m["changed"] is True and m["written"] is True and m["already"] is False
    assert m["import_id"] == imp["id"] and m["package_id"] == pid and m["doc_id"] == "rvd_launch_notes"
    assert m["merged"] == ex["merged"] and m["already_merged"] == [] and m["skipped_unresolved"] == []
    assert m["store_path"] == "review-annotations/rvd_launch_notes.json"
    assert m["store_digest"] == ex["store_digest"] and m["merge_digest"] == ex["merge_digest"]
    assert m["counts"] == {"annotations": 3, "resolved": 3, "unresolved": 0, "merged": 3, "already_merged": 0, "merged_total": 3}
    assert m["merged_at"] == MERGE_AT and m["merge_by"] == "human:alice" and m["reason"] == MERGE_REASON

    store_file = root / m["store_path"]
    store = loads_strict(store_file.read_bytes())
    _validate("nf-review-annotations-store.schema.json", store)
    assert store["schema"] == "nf-review-annotations-store/1" and store["doc_id"] == "rvd_launch_notes"
    assert store["store_digest"] == m["store_digest"] == rvp._digest_obj(rvp._without(store, "store_digest"))
    assert store_file.read_bytes() == canonical_bytes(store) + NL
    assert [r["id"] for r in store["annotations"]] == sorted(ex["merged"])
    for rec in store["annotations"]:
        ann = next(a for a in imp["annotations"] if a["id"] == rec["id"])
        anchor = next(g for g in imp["anchors"] if g["annotation_id"] == rec["id"])
        assert rec["package_id"] == pid and rec["pack_digest"] == pkg["pack_digest"]
        assert rec["doc_id"] == pkg["doc_id"] and rec["doc_digest"] == pkg["doc_digest"]
        assert rec["block_id"] == ann["block_id"] and rec["block_digest"] == ann["block_digest"]
        assert rec["quote"] == ann["quote"] and rec["quote_digest"] == sha256_hex(ann["quote"].encode("utf-8"))
        assert rec["comment"] == ann["comment"] and rec["by"] == ann["by"] and rec["at"] == ann["at"]
        assert rec["status"] == "merged"
        assert rec["merged_at"] == MERGE_AT and rec["merged_by"] == "human:alice" and rec["merge_reason"] == MERGE_REASON
        assert rec["import_id"] == imp["id"] and rec["return_digest"] == imp["return_digest"]
        for k in ("block_id", "offset", "block_digest", "quote_digest", "occurrences"):
            assert rec["anchor"][k] == anchor[k], (rec["id"], k)
        assert rec["anchor"]["status"] == "resolved"
        assert rec["merge_digest"] == rvp._digest_obj(rvp._without(rec, "merge_digest"))
    assert len(store["history"]) == 1
    h = store["history"][0]
    assert h["import_id"] == imp["id"] and h["merged"] == ex["merged"] and h["already_merged"] == [] and h["skipped_unresolved"] == []
    assert h["at"] == MERGE_AT and h["by"] == "human:alice" and h["reason"] == MERGE_REASON
    assert h["history_digest"] == rvp._digest_obj(rvp._without(h, "history_digest"))

    # independent store: source doc and package bytes/HTML are untouched, store comments not in source
    assert src.read_bytes() == src_before and sha256_hex(src.read_bytes()) == exp["source"]["file_sha256"]
    assert _pkg_path(root).read_bytes() == pkg_before and html_path.read_bytes() == html_before
    assert pkg["readonly"] is True and pkg["source_editable"] is False
    merged_comments = [r["comment"] for r in store["annotations"]]
    assert all(c.encode("utf-8") not in src_before for c in merged_comments)
    assert all(c not in html_before.decode("utf-8") for c in merged_comments)

    v = _ok("verify", root=root)
    assert v["state"] == "current" and v["counts"]["stores"] == 1 and v["counts"]["merged_annotations"] == 3
    assert v["stores"] == [{"doc_id": "rvd_launch_notes", "state": "current", "annotations": 3}]
    lst = _ok("list", root=root)
    assert lst["counts"]["merged_annotations"] == 3 and lst["counts"]["stores"] == 1
    assert lst["stores"][0]["doc_id"] == "rvd_launch_notes" and lst["stores"][0]["annotations"] == 3 and lst["stores"][0]["state"] == "current"
    assert lst["imports"][0]["state"] == "current" and lst["imports"][0]["resolved"] == 3


# ================================================================ T11
def test_t11_merge_idempotent_conflict_unresolved_not_merged(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    imp = _ok("import", pid, "--return", str(FX / "annotations_return.json"), "--at", IMPORT_AT, root=root)
    m1 = _ok("merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", MERGE_REASON, "--at", MERGE_AT, root=root)
    store_path = root / "review-annotations" / "rvd_launch_notes.json"
    store_bytes = store_path.read_bytes()
    snap = _files(root)
    m2 = _ok("merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", MERGE_REASON, "--at", MERGE_AT, root=root)
    assert m2["already"] is True and m2["changed"] is False and m2["written"] is False
    assert m2["merged"] == [] and sorted(m2["already_merged"]) == sorted(m1["merged"])
    assert m2["skipped_unresolved"] == [] and m2["counts"]["merged"] == 0 and m2["counts"]["merged_total"] == 3
    assert m2["store_digest"] == m1["store_digest"] and m2["merge_digest"] == m1["merge_digest"]
    assert store_path.read_bytes() == store_bytes and _files(root) == snap
    m3 = _ok("merge", imp["id"], "--confirm", "--by", "human:bob", "--reason", "换一个原因重试", "--at", "2026-12-20T02:10:00Z", root=root)
    assert m3["already"] is True and m3["changed"] is False and m3["written"] is False and m3["merge_by"] == "human:bob"
    assert store_path.read_bytes() == store_bytes and _files(root) == snap

    # same annotation id with different content -> conflict NF-RVP-005 zero write
    valid = _fixture_return("annotations_return.json")
    ret2 = copy.deepcopy(valid)
    ret2["annotations"][0]["comment"] = "冲突意见：同一个 id 但内容不同。"
    ret2 = _resign_return(ret2)
    imp2 = _ok("import", pid, "--return", _write_return(tmp_path / "conflict_return.json", ret2), "--at", IMPORT_AT, root=root)
    assert imp2["id"] != imp["id"] and imp2["counts"] == {"annotations": 3, "resolved": 3, "unresolved": 0}
    _rej("NF-RVP-005", "merge", imp2["id"], "--confirm", "--by", MERGE_BY, "--reason", "尝试合并冲突批注", root=root, exit_code=3)
    assert store_path.read_bytes() == store_bytes, "conflict must be zero-write"
    assert _ok("verify", root=root)["state"] == "current"
    # a second distinct annotation id with new content is fine (append, no overwrite)
    ret3 = copy.deepcopy(valid)
    ret3["annotations"] = [dict(copy.deepcopy(valid["annotations"][0]), id="rva_t11_extra", comment="新增意见：另起一个 id。")]
    ret3 = _resign_return(ret3)
    imp3 = _ok("import", pid, "--return", _write_return(tmp_path / "extra_return.json", ret3), "--at", IMPORT_AT, root=root)
    m4 = _ok("merge", imp3["id"], "--confirm", "--by", MERGE_BY, "--reason", "合并新增意见", "--at", MERGE_AT, root=root)
    assert m4["merged"] == ["rva_t11_extra"] and m4["changed"] is True
    store4 = loads_strict(store_path.read_bytes())
    assert len(store4["annotations"]) == 4 and [h["merged"] for h in store4["history"]] == [m1["merged"], ["rva_t11_extra"]]
    _validate("nf-review-annotations-store.schema.json", store4)
    assert _ok("verify", root=root)["state"] == "current"

    # unresolved annotations are never merged silently: only resolved p1 enters the store
    root2 = _setup(tmp_path, "root2")
    e2 = _export(root2)
    pid2 = e2["package_id"]
    impP = _ok("import", pid2, "--return", str(FX / "annotations_partial.json"), "--at", IMPORT_AT, root=root2)
    assert impP["counts"] == {"annotations": 4, "resolved": 1, "unresolved": 3}
    mP = _ok("merge", impP["id"], "--confirm", "--by", MERGE_BY, "--reason", "只合并已定位批注", "--at", MERGE_AT, root=root2)
    assert mP["changed"] is True and mP["merged"] == ["rva_fixture_p1_resolved"]
    assert [(x["annotation_id"], x["reason"]) for x in mP["skipped_unresolved"]] == [
        ("rva_fixture_p2_missing", "block_missing"),
        ("rva_fixture_p3_digest", "block_digest_mismatch"),
        ("rva_fixture_p4_quote", "quote_mismatch")]
    st2 = loads_strict((root2 / "review-annotations" / "rvd_launch_notes.json").read_bytes())
    _validate("nf-review-annotations-store.schema.json", st2)
    assert [r["id"] for r in st2["annotations"]] == ["rva_fixture_p1_resolved"]
    merged_ids = {r["id"] for r in st2["annotations"]}
    assert all(x["annotation_id"] not in merged_ids for x in mP["skipped_unresolved"])
    assert st2["history"][0]["skipped_unresolved"] == [x["annotation_id"] for x in mP["skipped_unresolved"]]
    assert mP["counts"] == {"annotations": 4, "resolved": 1, "unresolved": 3, "merged": 1, "already_merged": 0, "merged_total": 1}
    store_bytes2 = (root2 / "review-annotations" / "rvd_launch_notes.json").read_bytes()
    mP2 = _ok("merge", impP["id"], "--confirm", "--by", MERGE_BY, "--reason", "重复合并", "--at", "2026-12-20T02:00:00Z", root=root2)
    assert mP2["already"] is True and mP2["changed"] is False and mP2["written"] is False and mP2["merged"] == []
    assert mP2["already_merged"] == ["rva_fixture_p1_resolved"] and len(mP2["skipped_unresolved"]) == 3
    assert (root2 / "review-annotations" / "rvd_launch_notes.json").read_bytes() == store_bytes2
    impP2 = _ok("import", pid2, "--return", str(FX / "annotations_partial.json"), "--at", "2026-12-20T02:01:00Z", root=root2)
    assert impP2["already"] is True and impP2["written"] is False and impP2["id"] == impP["id"]
    assert _ok("verify", root=root2)["state"] == "current"


# ================================================================ T12
def test_t12_tamper_package_blocks_digest_readonly_view(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    pkg0 = _pkg(root)
    base_pkg = _pkg_path(root).read_bytes()
    base_html = (root / "review-packages" / pid / "index.html").read_bytes()
    assert _ok("verify", root=root)["state"] == "current"

    def case(name: str, *, pkg_mut=None, raw_writer=None, expect: str) -> set:
        r = tmp_path / ("tamper_" + name)
        shutil.copytree(root, r)
        pf = r / "review-packages" / pid / "package.json"
        hf = r / "review-packages" / pid / "index.html"
        if pkg_mut is not None:
            newp = _resign_package(pkg_mut(copy.deepcopy(pkg0)))
            _write_pkg(r, newp, html=True)
        if raw_writer is not None:
            raw_writer(pf, hf)
        pf_after = pf.read_bytes() if pf.exists() else None
        hf_after = hf.read_bytes() if hf.exists() else None
        env = _rej("NF-RVP-003", "verify", root=r, exit_code=3, verify_state="invalid")
        res = env["result"]
        codes = {i["code"] for i in res["issues"]}
        assert expect in codes, (name, expect, sorted(codes))
        assert res["verified"] is False and res["counts"]["invalid"] >= 1
        _rej("NF-RVP-003", "show", pid, root=r, exit_code=3)
        _rej("NF-RVP-003", "read", pid, root=r, exit_code=3)
        _rej("NF-RVP-003", "import", pid, "--return", str(FX / "annotations_return.json"), root=r, exit_code=3)
        _rej("NF-RVP-003", "annotate", pid, "--block", "b1", "--quote", "离线优先", "--comment", "x", "--by", "bob", root=r, exit_code=3)
        _rej("NF-RVP-003", "verify", pid, root=r, exit_code=3, verify_state="invalid")
        if pf_after is not None:
            assert pf.read_bytes() == pf_after, "verify 不得自动修复 package.json: " + name
        if hf_after is not None:
            assert hf.read_bytes() == hf_after, "verify 不得自动修复 index.html: " + name
        return codes

    def raw_pack_digest(pf, hf):
        p = loads_strict(pf.read_bytes())
        p["pack_digest"] = "0" * 64
        pf.write_bytes(canonical_bytes(p) + NL)

    case("pack_digest_field", raw_writer=raw_pack_digest, expect="pack_digest_mismatch")

    def raw_block_text(pf, hf):
        p = loads_strict(pf.read_bytes())
        p["blocks"][0]["text"] = "离线优先被篡改"
        pf.write_bytes(canonical_bytes(p) + NL)

    codes = case("block_text", raw_writer=raw_block_text, expect="block_digest_mismatch")
    assert "pack_digest_mismatch" in codes

    def raw_crlf(pf, hf):
        pf.write_bytes(base_pkg.replace(NL, b"\r\n"))

    case("crlf", raw_writer=raw_crlf, expect="crlf")

    def raw_pretty(pf, hf):
        pf.write_bytes((json.dumps(pkg0, ensure_ascii=False, indent=2) + NL_S).encode("utf-8"))

    case("pretty", raw_writer=raw_pretty, expect="not_canonical")

    def raw_extra_resealed(pf, hf):
        p = loads_strict(pf.read_bytes())
        p["extra"] = 1
        pf.write_bytes(canonical_bytes(_resign_package(p)) + NL)

    case("extra_field", raw_writer=raw_extra_resealed, expect="schema_invalid")

    def raw_id_resealed(pf, hf):
        p = loads_strict(pf.read_bytes())
        p["id"] = "rvp_" + "0" * 16
        pf.write_bytes(canonical_bytes(_resign_package(p)) + NL)

    case("package_id", raw_writer=raw_id_resealed, expect="package_id_mismatch")

    def raw_doc_digest_resealed(pf, hf):
        p = loads_strict(pf.read_bytes())
        p["doc_digest"] = "0" * 64
        pf.write_bytes(canonical_bytes(_resign_package(p)) + NL)

    case("doc_digest", raw_writer=raw_doc_digest_resealed, expect="package_id_mismatch")

    case("readonly_false", pkg_mut=lambda p: dict(p, readonly=False), expect="readonly_invalid")
    case("source_editable_true", pkg_mut=lambda p: dict(p, source_editable=True), expect="source_editable_invalid")

    def blk_digest(p):
        p["blocks"][1]["digest"] = "0" * 64
        return p

    case("block_digest_resealed", pkg_mut=blk_digest, expect="block_digest_mismatch")

    def raw_html_changed(pf, hf):
        hf.write_bytes(base_html + b"<p>tampered</p>\n")

    case("view_mismatch", raw_writer=raw_html_changed, expect="view_mismatch")

    def raw_html_missing(pf, hf):
        hf.unlink()

    case("view_missing", raw_writer=raw_html_missing, expect="view_missing")
    # original root untouched and still current
    assert _pkg_path(root).read_bytes() == base_pkg and (root / "review-packages" / pid / "index.html").read_bytes() == base_html
    assert _ok("verify", root=root)["state"] == "current"


# ================================================================ T13
def test_t13_tamper_return_import_anchors_store(tmp_path: Path) -> None:
    root = _setup(tmp_path)
    exp = _export(root)
    pid = exp["package_id"]
    side = root / "review-packages" / pid / "annotations.json"
    side.write_bytes((FX / "annotations_return.json").read_bytes())
    imp = _ok("import", pid, "--at", IMPORT_AT, root=root)
    m = _ok("merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", MERGE_REASON, "--at", MERGE_AT, root=root)
    store_path = root / "review-annotations" / "rvd_launch_notes.json"
    imp_path = root / "review-imports" / (imp["id"] + ".json")
    good_side, good_imp, good_store = side.read_bytes(), imp_path.read_bytes(), store_path.read_bytes()
    assert _ok("verify", root=root)["state"] == "current"

    # A. return/annotation tamper: comment changed without re-sealing -> return_digest mismatch
    ret = loads_strict(good_side)
    ret["annotations"][0]["comment"] += "（被改）"
    side.write_bytes(canonical_bytes(ret) + NL)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "return_digest_mismatch" in {i["code"] for i in env["result"]["issues"]}
    _rej("NF-RVP-003", "import", pid, root=root, exit_code=3)
    _rej("NF-RVP-003", "annotate", pid, "--block", "b1", "--quote", "离线优先", "--comment", "c", "--by", "bob", root=root, exit_code=3)
    _rej("NF-RVP-003", "show", pid, root=root, exit_code=3)
    side.write_bytes(good_side)
    assert _ok("verify", root=root)["state"] == "current"

    # duplicate annotation ids (resealed) -> conflict 005 on import via --return; sidecar -> invalid
    base = _fixture_return("annotations_return.json")
    dup = copy.deepcopy(base)
    dup["annotations"].append(copy.deepcopy(dup["annotations"][0]))
    p_dup = tmp_path / "dup_same.json"
    p_dup.write_bytes(canonical_bytes(_resign_return(dup)) + NL)
    _rej("NF-RVP-005", "import", pid, "--return", str(p_dup), root=root, exit_code=3)
    dup2 = copy.deepcopy(base)
    extra = copy.deepcopy(dup2["annotations"][0])
    extra["comment"] = "同 id 不同内容"
    dup2["annotations"].append(extra)
    p_dup2 = tmp_path / "dup_diff.json"
    p_dup2.write_bytes(canonical_bytes(_resign_return(dup2)) + NL)
    _rej("NF-RVP-005", "import", pid, "--return", str(p_dup2), root=root, exit_code=3)
    side.write_bytes(p_dup.read_bytes())
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "annotation_id_duplicate" in {i["code"] for i in env["result"]["issues"]}
    side.write_bytes(p_dup2.read_bytes())
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "annotation_id_conflict" in {i["code"] for i in env["result"]["issues"]}
    side.write_bytes(good_side)
    assert _ok("verify", root=root)["state"] == "current"

    # B. import record tamper: anchors offset changed without re-seal -> result_digest mismatch
    imp_obj = loads_strict(good_imp)
    bad = copy.deepcopy(imp_obj)
    bad["anchors"][0]["offset"] += 1
    _write_json(imp_path, bad)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "result_digest_mismatch" in {i["code"] for i in env["result"]["issues"]}
    _rej("NF-RVP-003", "merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", "r", root=root, exit_code=3)
    # re-sealed but anchors no longer reproduce from package -> invalid anchors_mismatch
    bad_re = copy.deepcopy(bad)
    bad_re["result_digest"] = rvp._digest_obj(rvp._without(bad_re, "result_digest"))
    _write_json(imp_path, bad_re)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "anchors_mismatch" in {i["code"] for i in env["result"]["issues"]}
    _rej("NF-RVP-003", "merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", "r", root=root, exit_code=3)
    # import id tamper resealed -> import_id_mismatch
    bad_id = copy.deepcopy(imp_obj)
    bad_id["id"] = "rvi_" + "0" * 16
    bad_id["result_digest"] = rvp._digest_obj(rvp._without(bad_id, "result_digest"))
    _write_json(imp_path, bad_id)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "import_id_mismatch" in {i["code"] for i in env["result"]["issues"]}
    imp_path.write_bytes(good_imp)
    assert _ok("verify", root=root)["state"] == "current"

    # C. store tamper: comment changed without re-seal -> store_digest mismatch; merge refuses and does not repair
    st = loads_strict(good_store)
    bad_st = copy.deepcopy(st)
    bad_st["annotations"][0]["comment"] += "（被改）"
    _write_json(store_path, bad_st)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "store_digest_mismatch" in {i["code"] for i in env["result"]["issues"]}
    _rej("NF-RVP-003", "merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", "r", root=root, exit_code=3)
    assert store_path.read_bytes() != good_store
    # anchor offset changed and merge_digest/store_digest re-sealed: internally sealed but drifts from package -> verify invalid
    drifted = copy.deepcopy(st)
    rec0 = drifted["annotations"][0]
    rec0["anchor"]["offset"] += 1
    rec0["merge_digest"] = rvp._digest_obj(rvp._without(rec0, "merge_digest"))
    drifted["store_digest"] = rvp._digest_obj(rvp._without(drifted, "store_digest"))
    _write_json(store_path, drifted)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "merged_anchor_mismatch" in {i["code"] for i in env["result"]["issues"]}
    env2 = _run_raw(_rp_argv(("merge", imp["id"], "--confirm", "--by", MERGE_BY, "--reason", "r"), root)).envelope()
    assert env2["ok"] is False and env2["error"]["code"] in ("NF-RVP-005", "NF-RVP-003"), env2["error"]
    # history tamper -> history_digest_mismatch
    hist_bad = copy.deepcopy(st)
    hist_bad["history"][0]["reason"] = "被改的原因"
    _write_json(store_path, hist_bad)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "history_digest_mismatch" in {i["code"] for i in env["result"]["issues"]}
    # merge_digest tamper -> merge_digest_mismatch
    md_bad = copy.deepcopy(st)
    md_bad["annotations"][0]["merge_digest"] = "0" * 64
    _write_json(store_path, md_bad)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "merge_digest_mismatch" in {i["code"] for i in env["result"]["issues"]}
    # store_digest field tamper
    sd_bad = copy.deepcopy(st)
    sd_bad["store_digest"] = "0" * 64
    _write_json(store_path, sd_bad)
    env = _rej("NF-RVP-003", "verify", root=root, exit_code=3, verify_state="invalid")
    assert "store_digest_mismatch" in {i["code"] for i in env["result"]["issues"]}
    # restore: no silent repair happened, now current again
    store_path.write_bytes(good_store)
    assert _ok("verify", root=root)["state"] == "current"
    lst = _ok("list", root=root)
    assert lst["counts"]["merged_annotations"] == 3 and lst["stores"][0]["state"] == "current"


# ================================================================ T14
def test_t14_cli_human_help_perf_hygiene_regression_exactly_14(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _setup(tmp_path, "cli_root")
    exp = run_cli("--json", "review-pack", "export", "rvd_launch_notes", "--at", AT, "--by", BY, "--root", str(root))
    env = exp.envelope()
    assert env["ok"] is True and env["result"]["changed"] is True
    _validate("nf-review-export.schema.json", env["result"])
    _check_result_digest(env["result"])
    pid = env["result"]["package_id"]
    ann = run_cli("--json", "review-pack", "annotate", pid, "--block", "b2", "--quote", "更快的检索",
                  "--comment", "子进程批注。", "--by", "reviewer:bob", "--at", "2026-12-20T01:40:00Z", "--root", str(root)).envelope()
    assert ann["ok"] is True and ann["result"]["changed"] is True
    _validate("nf-review-annotate.schema.json", ann["result"])
    _check_result_digest(ann["result"])
    imp = run_cli("--json", "review-pack", "import", pid, "--at", IMPORT_AT, "--root", str(root)).envelope()
    assert imp["ok"] is True and imp["result"]["counts"] == {"annotations": 1, "resolved": 1, "unresolved": 0}
    _validate("nf-review-import.schema.json", imp["result"])
    _check_result_digest(imp["result"])
    rid = imp["result"]["id"]
    mer = run_cli("--json", "review-pack", "merge", rid, "--confirm", "--by", "human:alice", "--reason", "子进程合并", "--at", MERGE_AT, "--root", str(root)).envelope()
    assert mer["ok"] is True and mer["result"]["changed"] is True and mer["result"]["merged"] == [ann["result"]["annotation_id"]]
    _validate("nf-review-merge.schema.json", mer["result"])
    _check_result_digest(mer["result"])
    for argv, schema_name in [
        (("show", pid), "nf-review-show.schema.json"),
        (("read", pid), "nf-review-read.schema.json"),
        (("list",), "nf-review-list.schema.json"),
        (("verify",), "nf-review-verify.schema.json"),
    ]:
        r = run_cli("--json", "review-pack", *argv, "--root", str(root))
        e = r.envelope()
        assert e["ok"] is True, e
        _validate(schema_name, e["result"])
        _check_result_digest(e["result"])
        assert e["result"].get("state", "current") == "current"
    # human output (no --json)
    hl = run_cli("review-pack", "list", "--root", str(root))
    assert hl.returncode == 0 and "review-pack list" in hl.stdout and "merged_annotations=1" in hl.stdout
    hv = run_cli("review-pack", "verify", "--root", str(root))
    assert hv.returncode == 0 and "state=current" in hv.stdout and "state_digest" in hv.stdout
    hr = run_cli("review-pack", "read", pid, "--root", str(root))
    assert hr.returncode == 0 and "只读审阅包" in hr.stdout and "更快的检索" in hr.stdout and "READONLY" in hr.stdout
    hs = run_cli("review-pack", "show", pid, "--root", str(root))
    assert hs.returncode == 0 and "review-pack show" in hs.stdout and "readonly=true" in hs.stdout
    hi = run_cli("review-pack", "import", pid, "--root", str(root))
    assert hi.returncode == 0 and "already=true" in hi.stdout and "resolved=1" in hi.stdout
    hm = run_cli("review-pack", "merge", rid, "--confirm", "--by", "human:alice", "--reason", "子进程合并", "--root", str(root))
    assert hm.returncode == 0 and "already=true" in hm.stdout and "merged_total=1" in hm.stdout
    ha = run_cli("review-pack", "annotate", pid, "--block", "b2", "--quote", "更快的检索",
                 "--comment", "子进程批注。", "--by", "reviewer:bob", "--at", "2026-12-20T01:40:00Z", "--root", str(root))
    assert ha.returncode == 0 and "already=true" in ha.stdout and "review-pack annotate" in ha.stdout
    hx = run_cli("review-pack", "export", "rvd_launch_notes", "--at", AT, "--by", BY, "--root", str(root))
    assert hx.returncode == 0 and "already=true" in hx.stdout and "只读" not in hx.stderr
    # merge gate through subprocess: exit 1 + NF-RVP-006 on stderr, zero write
    gate = run_cli("review-pack", "merge", rid, "--root", str(root))
    assert gate.returncode == 1 and "NF-RVP-006" in gate.stderr, (gate.returncode, gate.stderr[:300])
    help_r = run_cli("review-pack", "--help")
    assert help_r.returncode == 0
    for sub in SUBCOMMANDS:
        assert sub in help_r.stdout, sub
    assert "nf-review-package/1" in help_r.stdout and "human" in help_r.stdout

    # performance (in-process, generous thresholds; no sleep/retry)
    proot = _setup(tmp_path, "perf_root")
    t0 = time.perf_counter()
    pe = _export(proot)
    d_export = time.perf_counter() - t0
    t0 = time.perf_counter()
    _ok("annotate", pe["package_id"], "--block", "b2", "--quote", "更快的检索", "--comment", "perf 批注。", "--by", "reviewer:bob", "--at", "2026-12-20T01:40:00Z", root=proot)
    d_annotate = time.perf_counter() - t0
    t0 = time.perf_counter()
    pi = _ok("import", pe["package_id"], "--at", IMPORT_AT, root=proot)
    d_import = time.perf_counter() - t0
    t0 = time.perf_counter()
    pm = _ok("merge", pi["id"], "--confirm", "--by", MERGE_BY, "--reason", "perf", "--at", MERGE_AT, root=proot)
    d_merge = time.perf_counter() - t0
    t0 = time.perf_counter()
    pv = _ok("verify", root=proot)
    d_verify = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_80_e2e.d_export.max", budget_ms=2500.0, metric="max", samples_ms=[(d_export) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_80_e2e.d_annotate.max", budget_ms=1000.0, metric="max", samples_ms=[(d_annotate) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_80_e2e.d_import.max", budget_ms=1500.0, metric="max", samples_ms=[(d_import) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_80_e2e.d_merge.max", budget_ms=1500.0, metric="max", samples_ms=[(d_merge) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_80_e2e.d_verify.max", budget_ms=1500.0, metric="max", samples_ms=[(d_verify) * 1000.0], environment=_perf_env))
    assert pv["state"] == "current" and pm["changed"] is True
    assert not list(proot.rglob("*.tmp")) and not list(proot.rglob(".nf-tmp-*")), "无临时文件残留"

    # old command regression (untouched semantics)
    rr = _run_raw(["--json", "recipe-pack", "list", "--root", str(tmp_path / "rpk_root")]).envelope()
    assert rr["ok"] is True and rr["result"]["count"] == 0
    amx = _run_raw(["--json", "adapter-matrix", "verify"]).envelope()
    assert amx["ok"] is True and amx["result"]["state"] == "current"
    th = _run_raw(["task-thread", "--help"])
    assert th.returncode == 0 and "task-thread" in th.stdout
    top = _run_raw(["--help"])
    assert top.returncode == 0 and "review-pack" in top.stdout
    assert _run_raw(["--json", "review-pack", "list", "--root", str(tmp_path / "nope")]).envelope()["result"]["counts"]["packages"] == 0

    # hygiene: all new/modified text is UTF-8 no BOM + LF + LF-terminated, no post-hoc conversion
    new_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DIR / "nf_app" / "cli.py", CODES_FILE, CLI_DOC, PLAN_DOC]
    new_files += sorted(SCHEMA_ROOT.glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    assert len(new_files) >= 7 + 13 + 4
    for p in new_files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), "带 BOM: %s" % p
        assert b"\r" not in raw, "含 CR/CRLF: %s" % p
        assert raw.endswith(NL), "未以 LF 结尾: %s" % p
        raw.decode("utf-8")
        if p.suffix in (".json",):
            loads_strict(raw)
    for p in sorted(FX.iterdir()):
        assert loads_strict(p.read_bytes())
    assert "V7-80" in PLAN_DOC.read_text(encoding="utf-8") and "## 142." in CLI_DOC.read_text(encoding="utf-8")

    # exactly 14 tests, names exactly as declared
    names = _test_names()
    assert names == EXPECTED_TESTS and len(names) == 14 and len(set(names)) == 14
    perf_gate.enforce(perf_results)
