"""V7-83 样式包（nf-style-pack/1）e2e（14 道）。

覆盖 S1–S5：pack/doc/doc-state/show/preview/apply/diff/export/import/verify/list
11 份 closed schema + NF-SPK-001..005；三格式真实内容文档（markdown / 真实 OOXML docx zip / html）；
show/preview 输出真实 tokens + 精确 CSS + HTML 样张（封面/标题/正文/段落）；apply 只变
style_ref/tokens/CSS/render，正文 content_digest 逐字节保持且 A→B→A 稳定、源文档不改、状态 history 链；
diff 只读列 changed token paths old→new + 左右 preview，无差异 no_changes；export/import checksum/新 root/
幂等/冲突/tamper；verify 全量/单样式 fail-closed、tamper invalid、源变/旧绑定/expect-digest stale；
CLI --json/human/help/退出码/性能/回归/hygiene。全程 isolated tmp_path，无 sleep/重试/网络。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import io
import json
import os
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import style_pack as eu  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "style_pack"
SCHEMA_ROOT = SCHEMA_DIR / "style_pack"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-83_STYLE_PACK_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "style_pack.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "style_pack_cmd.py"
TEST_FILE = Path(__file__).resolve()
CODES_FILE = SCHEMA_DIR / "error_codes.json"
NL = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
FORMAL = "sty_formal_paper"
MODERN = "sty_modern_brief"
AT1 = "2026-12-20T03:00:00Z"
AT2 = "2026-12-20T03:10:00Z"
AT3 = "2026-12-20T03:20:00Z"
AT4 = "2026-12-20T03:30:00Z"
DOC_FILES = ["doc_release_notes.md", "doc_release_notes.html", "doc_release_notes.docx"]
ZIP_DATE = (2026, 12, 19, 8, 0, 0)

SCHEMA_FILES = [
    "nf-style-pack.schema.json",
    "nf-style-pack-doc.schema.json",
    "nf-style-pack-doc-state.schema.json",
    "nf-style-pack-show.schema.json",
    "nf-style-pack-preview.schema.json",
    "nf-style-pack-render-docx.schema.json",
    "nf-style-pack-apply.schema.json",
    "nf-style-pack-diff.schema.json",
    "nf-style-pack-export.schema.json",
    "nf-style-pack-import.schema.json",
    "nf-style-pack-verify.schema.json",
    "nf-style-pack-list.schema.json",
]
SUBCOMMANDS = ["apply", "diff", "export", "import", "list", "preview", "render-docx", "show", "verify"]
ERROR_CODES = {"NF-SPK-001": 2, "NF-SPK-002": 3, "NF-SPK-003": 3, "NF-SPK-004": 3, "NF-SPK-005": 3}
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14",
    "test_t02_fixtures_lf_pins_examples_replay_content_and_diff",
    "test_t03_pack_schema_semantics_validation_matrix",
    "test_t04_preview_show_tokens_css_html_samples_exact_and_readonly",
    "test_t05_apply_three_formats_preserves_content_and_source",
    "test_t06_apply_a_to_b_to_a_content_stable_history_and_idempotent",
    "test_t07_doc_models_bad_docs_and_bad_inputs_zero_write",
    "test_t08_diff_changed_paths_old_new_side_by_side_readonly",
    "test_t09_diff_no_changes_and_unknown_notfound",
    "test_t10_export_checksum_import_new_root_idempotent_expect_digest",
    "test_t11_import_tamper_matrix_and_conflict_zero_write",
    "test_t12_verify_tamper_state_pack_source_stale_and_expect_digest",
    "test_t13_cross_root_list_invalid_apply_expect_stale_readonly",
    "test_t14_cli_subprocess_json_human_help_exit_perf_regression_hygiene",
]
VALIDATORS: dict = {}
PARSER = None


# ---------------------------------------------------------------- helpers
def _v(name: str):
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(loads_strict((SCHEMA_ROOT / name).read_bytes()))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value) -> None:
    errs = sorted(_v(name).iter_errors(value), key=lambda e: list(e.path))
    assert not errs, "%s 校验失败: %s" % (
        name, "; ".join(str(e.message) + " at /" + "/".join(str(p) for p in e.path) for e in errs[:5]))


def _invalid(name: str, value) -> None:
    assert not _v(name).is_valid(value), "schema %s 不应接受: %s" % (name, str(value)[:240])


def _docx_bytes() -> bytes:
    xml = (FX / "docs" / "doc_release_notes.document.xml").read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zi = zipfile.ZipInfo("word/document.xml", date_time=ZIP_DATE)
        zi.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(zi, xml)
    return buf.getvalue()


def _seed(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX / "packs", root / "style-packs")
    shutil.copytree(FX / "docs", root / "docs")
    (root / "docs" / "doc_release_notes.docx").write_bytes(_docx_bytes())
    return root


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _examples() -> dict:
    return loads_strict((FX / "examples.json").read_bytes())


def _pack(name: str) -> dict:
    return loads_strict((FX / "packs" / (name + ".json")).read_bytes())


def _reseal(p: dict) -> dict:
    p = copy.deepcopy(p)
    p.pop("pack_digest", None)
    p["pack_digest"] = digest(p)
    return p


def _pack_bytes(p: dict) -> bytes:
    return canonical_bytes(p) + NL


def _write_pack(root: Path, p: dict) -> None:
    d = root / "style-packs"
    d.mkdir(parents=True, exist_ok=True)
    (d / (p["id"] + ".json")).write_bytes(_pack_bytes(p))


def _expect(fn, code: str, msg: str = "") -> AppError:
    try:
        fn()
    except AppError as exc:
        assert exc.code == code, (exc.code, exc.message, msg)
        return exc
    raise AssertionError("期望 %s 但未抛错: %s" % (code, msg))


def _apply(root: Path, doc: Path, style: str, at: str = AT1, by: str = "alice", **kw) -> dict:
    return eu.apply(root, doc, style, at=at, by=by, **kw)


def _res(d: dict) -> dict:
    body = {k: v for k, v in d.items() if k != "result_digest"}
    return body


class _InProc:
    def __init__(self, code: int, out: str, err: str):
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:800]
        assert chr(10) not in text, "--json 必须单行: %r" % text[:200]
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_inproc(argv: list) -> _InProc:
    global PARSER
    out, err = io.StringIO(), io.StringIO()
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
    return _InProc(int(code or 0), out.getvalue(), err.getvalue())


def _ok(*args: str) -> dict:
    env = _run_inproc(["--json", "style-pack", *args]).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    return env["result"]


def _reexpect(code: str, *args: str) -> dict:
    env = _run_inproc(["--json", "style-pack", *args]).envelope()
    assert env["ok"] is False and env["exit"] != 0 and env["error"]["code"] == code, (args, env.get("error"), env.get("result"))
    return env


# ---------------------------------------------------------------- T01
def test_t01_schemas_errorcodes_cli_docs_pure_python_exactly_14() -> None:
    files = sorted(p.name for p in SCHEMA_ROOT.glob("*.json"))
    assert files == sorted(SCHEMA_FILES), files
    for name in SCHEMA_FILES:
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), name
        obj = loads_strict(raw)
        assert obj.get("$schema") == "https://json-schema.org/draft/2020-12/schema", name
        assert obj.get("additionalProperties") is False, name
        Draft202012Validator.check_schema(obj)

        def _closed(node, path="/"):
            if isinstance(node, dict):
                if node.get("type") == "object" and "properties" in node:
                    assert "additionalProperties" in node, (name, path)
                for k, v in node.items():
                    _closed(v, path + "/" + str(k))
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    _closed(v, path + "/" + str(i))
        _closed(obj)
    _invalid("nf-style-pack.schema.json", {"schema": "nf-style-pack/1", "id": "sty_x", "extra": 1})
    _invalid("nf-style-pack.schema.json", {"schema": "nf-style-pack/1", "id": "sty_ok", "name": "x", "version": "1.0", "formats": ["markdown", "docx", "html"], "tokens": {}, "created_at": "2026-12-19T08:00:00Z", "created_by": "human:a", "pack_digest": "0" * 64})
    _invalid("nf-style-pack-doc.schema.json", {"schema": "nf-style-pack-doc/1", "format": "pdf", "blocks": []})
    _invalid("nf-style-pack-doc-state.schema.json", {"schema": "nf-style-pack-doc-state/1", "doc_id": "x", "extra": 1})
    _invalid("nf-style-pack-import.schema.json", {"schema": "nf-style-pack-import/1", "action": "nope"})
    _invalid("nf-style-pack-verify.schema.json", {"schema": "nf-style-pack-verify/1", "state": "weird"})

    codes = {row["code"]: row for row in loads_strict(CODES_FILE.read_bytes())["codes"]}
    for code, exit_code in ERROR_CODES.items():
        assert code in codes, code
        assert codes[code]["exit"] == exit_code, code
        assert codes[code]["message"] and codes[code]["fix"], code

    # 纯 Python：核心模块仅标准库 + canonical/errors
    allowed = {"__future__", "datetime", "io", "html", "os", "re", "tempfile", "zipfile", "pathlib", "typing", "xml", "canonical", "errors"}
    tree = ast.parse(MODULE.read_bytes())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in allowed, alias.name
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            assert root in allowed, node.module
    src_text = MODULE.read_text(encoding="utf-8")
    for banned in ("jsonschema", "pydantic", "yaml", "requests", "urllib", "http.client", "socket", "subprocess", "flask"):
        assert banned not in src_text, banned
    assert "urllib" not in CMD_MODULE.read_text(encoding="utf-8")

    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, __import__("argparse")._SubParsersAction))
    assert "style-pack" in sub.choices
    stp = sub.choices["style-pack"]
    stsub = next(a for a in stp._actions if isinstance(a, __import__("argparse")._SubParsersAction))
    assert sorted(stsub.choices) == sorted(SUBCOMMANDS), sorted(stsub.choices)
    for old in ("extension-source", "schema-gen", "review-pack", "recipe-pack", "side-by-side", "source-coloring"):
        assert old in sub.choices, old

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 145." in doc and "nf style-pack" in doc and "NF-SPK-001" in doc and "nf-style-pack/1" in doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan or "§10" in plan
    assert "V7-83" in plan and "NF-SPK-001" in plan
    names = [n.name for n in ast.parse(TEST_FILE.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == EXPECTED_TESTS, names
    assert len(names) == 14


# ---------------------------------------------------------------- T02
def test_t02_fixtures_lf_pins_examples_replay_content_and_diff(tmp_path: Path) -> None:
    examples = _examples()
    pins = examples["pins"]
    actual = {}
    for p in sorted(FX.rglob("*")):
        if p.is_file() and p.name != "examples.json":
            rel = p.relative_to(FX).as_posix()
            data = p.read_bytes()
            assert not data.startswith(BOM) and b"\r" not in data, rel
            assert data.endswith(NL), rel
            data.decode("utf-8")
            if p.suffix == ".json":
                loads_strict(data)
            actual[rel] = {"bytes": len(data), "sha256": sha256_hex(data)}
    assert actual == pins, (set(actual) ^ set(pins))
    assert len(pins) == 5
    raw_ex = (FX / "examples.json").read_bytes()
    assert not raw_ex.startswith(BOM) and b"\r" not in raw_ex and raw_ex.endswith(NL)
    for name in (FORMAL, MODERN):
        pack = _pack(name)
        _validate("nf-style-pack.schema.json", pack)
        exp = examples["packs"][name]
        assert pack["pack_digest"] == exp["pack_digest"] and digest(_res_digest_pack(pack)) == exp["pack_digest"]
        raw = (FX / "packs" / (name + ".json")).read_bytes()
        assert len(raw) == exp["bytes"] and sha256_hex(raw) == exp["pack_sha256"]
        assert raw == canonical_bytes(pack) + NL

    root = _seed(tmp_path)
    before = _tree(root / "docs")
    digs = []
    for fn in DOC_FILES:
        r = _apply(root, root / "docs" / fn, FORMAL)
        _validate("nf-style-pack-apply.schema.json", r)
        key = fn if fn != "doc_release_notes.docx" else "doc_release_notes.docx"
        exp = examples["docs"][key]
        assert r["doc_format"] == exp["format"]
        assert r["content_digest"] == exp["content_digest"], (fn, r["content_digest"], exp["content_digest"])
        assert (r["words"], r["chars"], r["blocks_count"], r["headings_count"]) == (
            exp["words"], exp["chars"], exp["blocks_count"], exp["headings_count"])
        assert r["title"] == exp["title"]
        assert r["source_sha256"] == exp["sha256"] and r["source_bytes"] == exp["bytes"]
        digs.append(r["content_digest"])
    assert len(set(digs)) == 1
    assert _tree(root / "docs") == before
    df = eu.diff(root, FORMAL, MODERN)
    _validate("nf-style-pack-diff.schema.json", df)
    ed = examples["expected_diff"]
    assert [c["path"] for c in df["changed"]] == ed["changed_paths"]
    assert df["changed_count"] == ed["changed_count"]
    assert df["meta_changes"] == ed["meta_changes"]
    assert df["no_changes"] is False


def _res_digest_pack(pack: dict) -> dict:
    return {k: v for k, v in pack.items() if k != "pack_digest"}


# ---------------------------------------------------------------- T03
def test_t03_pack_schema_semantics_validation_matrix() -> None:
    good = _pack(FORMAL)
    eu.validate_pack(good)
    _validate("nf-style-pack.schema.json", good)

    def bad(mutator, label="", reseal=False):
        p = copy.deepcopy(good)
        mutator(p)
        if reseal:
            p = _reseal(p)
        with pytest.raises(ValueError):
            eu.validate_pack(p)

    bad(lambda p: p.pop("name"), "missing name")
    bad(lambda p: p.update(extra=1), "extra")
    bad(lambda p: p.update(schema="nf-style-pack/2"))
    bad(lambda p: p.update(id="formal_paper"))
    bad(lambda p: p.update(id="sty_a"))
    bad(lambda p: p.update(id="sty_Bad"))
    bad(lambda p: p.update(name=""))
    bad(lambda p: p.update(name="  padded"))
    bad(lambda p: p.update(name="line" + chr(10) + "break"))
    bad(lambda p: p.update(name="x" * 121))
    bad(lambda p: p.update(description="x" * 501))
    bad(lambda p: p.update(description="x" + chr(10) + "y"))
    for v in ("1.0", "v1.0.0", "01.0.0", "1.0.0.0", "1.0.x", ""):
        bad(lambda p, v=v: p.update(version=v), "version " + v)
    bad(lambda p: p.update(formats=["markdown", "docx"]), "formats missing")
    bad(lambda p: p.update(formats=["docx", "markdown", "html"]), "formats order")
    bad(lambda p: p.update(formats=["markdown", "docx", "html", "pdf"]), "formats extra")
    bad(lambda p: p["tokens"].pop("colors"))
    bad(lambda p: p["tokens"].update(extra=1))
    bad(lambda p: p["tokens"].update(font_family=""))
    bad(lambda p: p["tokens"].update(font_family="  Arial"))
    bad(lambda p: p["tokens"].update(font_family='Bad"Font'))
    bad(lambda p: p["tokens"].update(font_family="Bad;Font"))
    bad(lambda p: p["tokens"].update(font_family="x" * 129))
    for v in (5, 73, 0, -1, 11.0, "11", True):
        bad(lambda p, v=v: p["tokens"].update(font_size_pt=v), "font_size " + repr(v))
    bad(lambda p: p["tokens"].update(heading_sizes_pt=[28, 20]))
    bad(lambda p: p["tokens"].update(heading_sizes_pt=[20, 20, 15]))
    bad(lambda p: p["tokens"].update(heading_sizes_pt=[28, 20, 21]))
    bad(lambda p: p["tokens"].update(heading_sizes_pt=[8, 7, 6]))
    bad(lambda p: p["tokens"].update(font_size_pt=30))
    bad(lambda p: p["tokens"].update(line_height=99))
    bad(lambda p: p["tokens"].update(line_height=301))
    bad(lambda p: p["tokens"].update(paragraph_spacing_pt=-1))
    bad(lambda p: p["tokens"].update(paragraph_spacing_pt=73))
    bad(lambda p: p["tokens"]["margins_pt"].pop("left"))
    bad(lambda p: p["tokens"]["margins_pt"].update(top=11))
    bad(lambda p: p["tokens"]["margins_pt"].update(bottom=201))
    bad(lambda p: p["tokens"]["cover"].update(title_size_pt=15))
    bad(lambda p: p["tokens"]["cover"].update(subtitle_size_pt=34))
    bad(lambda p: p["tokens"]["cover"].update(footer_size_pt=18))
    bad(lambda p: p["tokens"]["cover"].update(rule="yes"))
    for c in ("#fff", "#GGGGGG", "#0B5D4B", "111111", "#1234567"):
        bad(lambda p, c=c: p["tokens"]["colors"].update(accent=c), "color " + c)
    bad(lambda p: p["tokens"]["colors"].pop("background"))
    bad(lambda p: p.update(created_at="2026-12-19 08:00:00"))
    bad(lambda p: p.update(created_at="2026-13-19T08:00:00Z"))
    bad(lambda p: p.update(created_by="ai:bot"))
    bad(lambda p: p.update(created_by="designer"))
    bad(lambda p: p.update(pack_digest="0" * 64))
    bad(lambda p: p.update(pack_digest="A" * 64))
    bad(lambda p: p.update(pack_digest="0" * 63))

    # 合法变体（重签后）通过语义校验与 closed schema
    p2 = copy.deepcopy(good)
    p2["tokens"]["font_size_pt"] = 12
    p2["tokens"]["heading_sizes_pt"] = [30, 21, 16]
    p2 = _reseal(p2)
    eu.validate_pack(p2)
    _validate("nf-style-pack.schema.json", p2)
    assert p2["pack_digest"] != good["pack_digest"]

    # 字节层：BOM / CRLF / pretty / 重复键 / 浮点都拒绝
    raw = (FX / "packs" / (FORMAL + ".json")).read_bytes()
    for label, data in (
        ("bom", BOM + raw), ("crlf", raw.replace(NL, bytes([13, 10]))),
        ("pretty", json.dumps(good, ensure_ascii=False, indent=2).encode("utf-8") + NL),
        ("nonewline", raw[:-1]),
        ("trailing-space", raw + b" "),
    ):
        with pytest.raises(ValueError):
            eu._parse_pack_bytes(data, expected_id=FORMAL)
    with pytest.raises(ValueError):
        eu._parse_pack_bytes(canonical_bytes(good).replace(b'"font_size_pt":11', b'"font_size_pt":12') + NL, expected_id=FORMAL)
    with pytest.raises(ValueError):
        eu._parse_pack_bytes(raw, expected_id=MODERN)
    dup = b'{"schema":"nf-style-pack/1","schema":"nf-style-pack/1"}'
    with pytest.raises(ValueError):
        eu._parse_pack_bytes(dup)


# ---------------------------------------------------------------- T04
def test_t04_preview_show_tokens_css_html_samples_exact_and_readonly(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    before = _tree(root)
    pv = eu.preview(root, FORMAL)
    _validate("nf-style-pack-preview.schema.json", pv)
    pack = _pack(FORMAL)
    t = pack["tokens"]
    assert pv["tokens"] == t
    assert pv["formats"] == ["markdown", "docx", "html"]
    assert pv["style"] == {"id": FORMAL, "name": pack["name"], "version": pack["version"], "pack_digest": pack["pack_digest"]}
    css, html = pv["css"], pv["html"]
    assert 'font-family: "Noto Serif SC", serif' in css
    assert "font-size: 11pt" in css
    assert "line-height: 1.6" in css
    assert "margin: 80pt 72pt 80pt 72pt" in css
    assert "h1 { font-size: 28pt; }" in css and "h2 { font-size: 20pt; }" in css and "h3 { font-size: 15pt; }" in css
    assert "margin: 0 0 8pt 0" in css
    assert ".nf-cover-title" in css and "font-size: 34pt" in css
    assert ".nf-cover-subtitle" in css and "font-size: 18pt" in css
    assert ".nf-cover-footer" in css and "font-size: 9pt" in css
    assert "border-top: 1.5pt solid #0b5d4b" in css
    for c in ("#111111", "#0b5d4b", "#ffffff"):
        assert c in css, c
    assert "<!doctype html>" in html and "<style>" in html and css.rstrip(chr(10)) in html
    assert 'class="nf-cover-title"' in html and 'class="nf-cover-subtitle"' in html and 'class="nf-cover-footer"' in html
    assert 'class="nf-cover-rule"' in html
    for tag in ("<h1>", "<h2>", "<h3>", "<p>"):
        assert tag in html, tag
    s = pv["samples"]
    assert s["cover"]["title"]["font_size_pt"] == t["cover"]["title_size_pt"] == 34
    assert s["cover"]["title"]["color"] == t["colors"]["heading"]
    assert s["cover"]["subtitle"]["font_size_pt"] == t["cover"]["subtitle_size_pt"] == 18
    assert s["cover"]["subtitle"]["color"] == t["colors"]["accent"]
    assert s["cover"]["footer"]["font_size_pt"] == t["cover"]["footer_size_pt"] == 9
    assert s["cover"]["rule"] is True
    for i in range(3):
        h = s["headings"][i]
        assert h["level"] == i + 1 and h["font_size_pt"] == t["heading_sizes_pt"][i]
        assert h["color"] == t["colors"]["heading"] and h["text"] in html
    b = s["body"]
    assert b["font_family"] == t["font_family"] and b["font_size_pt"] == t["font_size_pt"] == 11
    assert b["line_height"] == t["line_height"] == 160 and b["line_height_css"] == "1.6"
    assert b["color"] == t["colors"]["text"] and b["background"] == t["colors"]["background"]
    assert b["text"] in html
    assert len(s["paragraphs"]) == 3
    for i, para in enumerate(s["paragraphs"]):
        assert para["index"] == i + 1
        assert para["font_size_pt"] == t["font_size_pt"]
        assert para["paragraph_spacing_pt"] == t["paragraph_spacing_pt"] == 8
        assert para["line_height"] == t["line_height"]
        assert para["text"] in html, para["text"]
    assert pv["preview_digest"] == digest({k: v for k, v in pv.items() if k not in ("preview_digest", "result_digest")})
    assert pv["result_digest"] == digest(_res(pv))

    pv2 = eu.preview(root, MODERN)
    _validate("nf-style-pack-preview.schema.json", pv2)
    t2 = _pack(MODERN)["tokens"]
    assert pv2["tokens"] == t2
    assert 'font-family: "Noto Sans SC", serif' in pv2["css"]
    assert "font-size: 10pt" in pv2["css"] and "line-height: 1.5" in pv2["css"]
    assert "h1 { font-size: 24pt; }" in pv2["css"] and "h3 { font-size: 13pt; }" in pv2["css"]
    assert "margin: 64pt 64pt 64pt 64pt" in pv2["css"]
    assert "font-size: 30pt" in pv2["css"] and "font-size: 15pt" in pv2["css"] and "font-size: 8pt" in pv2["css"]
    assert ".nf-cover-rule { display: none; }" in pv2["css"]
    assert "border-top: 1.5pt solid" not in pv2["css"]
    assert "#d97706" in pv2["css"] and "#1f2933" in pv2["css"] and "margin: 0 0 5pt 0" in pv2["css"]
    assert pv2["css"] != pv["css"] and pv2["html"] != pv["html"]

    sh = eu.show(root, FORMAL)
    _validate("nf-style-pack-show.schema.json", sh)
    assert sh["state"] == "current" and sh["pack"] == pack and sh["tokens"] == t
    assert sh["formats"] == ["markdown", "docx", "html"] and sh["preview"] == pv
    assert sh["result_digest"] == digest(_res(sh))

    lst = eu.list_packs(root)
    _validate("nf-style-pack-list.schema.json", lst)
    assert lst["count"] == 2 and lst["invalid_count"] == 0 and lst["invalid"] == []
    assert [p["id"] for p in lst["packs"]] == [FORMAL, MODERN]
    assert lst["packs"][0]["font_family"] == "Noto Serif SC" and lst["packs"][1]["line_height"] == 150
    assert lst["list_digest"] == digest({"packs": lst["packs"], "invalid": lst["invalid"]})
    assert lst["result_digest"] == digest(_res(lst))

    empty = tmp_path / "empty-root"
    assert eu.list_packs(empty)["count"] == 0
    assert not empty.exists()
    assert _tree(root) == before


# ---------------------------------------------------------------- T05
def test_t05_apply_three_formats_preserves_content_and_source(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    examples = _examples()
    pack = _pack(FORMAL)
    pv = eu.preview(root, FORMAL)
    originals = {fn: (root / "docs" / fn).read_bytes() for fn in DOC_FILES}
    root_before = _tree(root / "docs")
    texts = ["星桥 3.0 发布说明", "离线优先的协作发布进入正式版，团队可以在没有网络的现场稳定交付。",
             "一、离线可用", "断网时仍可编辑、审阅与导出，恢复连接后再同步变更。", "二、发布节奏",
             "正式版每两周发布一次，安全修复随到随发。", "回退保障", "每次升级前自动保留上一版本，可一键回退且不丢内容。"]
    seen_formats = []
    for fn in DOC_FILES:
        doc = root / "docs" / fn
        r = _apply(root, doc, FORMAL)
        _validate("nf-style-pack-apply.schema.json", r)
        exp = examples["docs"][fn]
        seen_formats.append(r["doc_format"])
        assert r["doc_format"] == exp["format"]
        assert r["content_preserved"] is True and r["source_modified"] is False
        assert r["content_digest"] == exp["content_digest"]
        assert r["title"] == exp["title"]
        assert (r["words"], r["chars"], r["blocks_count"], r["headings_count"]) == (
            exp["words"], exp["chars"], exp["blocks_count"], exp["headings_count"])
        assert r["source_sha256"] == exp["sha256"] == sha256_hex(originals[fn])
        assert r["source_bytes"] == exp["bytes"] == len(originals[fn])
        assert r["style_ref"] == {"id": FORMAL, "version": pack["version"], "pack_digest": pack["pack_digest"]}
        assert r["tokens"] == pack["tokens"] and r["css"] == pv["css"]
        assert r["applied_at"] == AT1 and r["applied_by"] == "human:alice"
        assert r["already"] is False and r["changed"] is True and r["style_changed"] is True
        assert r["previous_style_ref"] is None and r["history_count"] == 1
        assert r["doc_source"] == "docs/" + fn
        assert r["state_path"] == "style-pack-state/docs/" + r["doc_id"] + ".json"
        for tx in texts:
            assert tx in r["styled_html"], (fn, tx)
            assert tx in r["styled_markdown"], (fn, tx)
        assert 'data-style-id="' + FORMAL + '"' in r["styled_html"]
        assert 'data-pack-digest="' + pack["pack_digest"] + '"' in r["styled_html"]
        assert 'data-content-digest="' + r["content_digest"] + '"' in r["styled_html"]
        assert "<h1>" in r["styled_html"] and "<h2>" in r["styled_html"] and "<h3>" in r["styled_html"]
        proj = r["docx_projection"]
        _validate("nf-style-pack-apply.schema.json", r)
        assert proj["format"] == "docx"
        assert [p["text"] for p in proj["paragraphs"]] == texts
        assert [p["style"] for p in proj["paragraphs"]] == [
            "Heading1", "Normal", "Heading2", "Normal", "Heading2", "Normal", "Heading3", "Normal"]
        assert proj["paragraphs"][0]["font_size_pt"] == 28 and proj["paragraphs"][0]["color"] == "#111111"
        assert proj["paragraphs"][1]["font_size_pt"] == 11 and proj["paragraphs"][1]["color"] == "#111111"
        assert proj["paragraphs"][2]["font_size_pt"] == 20 and proj["paragraphs"][6]["font_size_pt"] == 15
        assert proj["paragraphs"][1]["space_after_pt"] == 8 and proj["paragraphs"][1]["line_height"] == 160
        assert proj["paragraphs"][2]["level"] == 2 and proj["paragraphs"][1]["level"] is None
        assert proj["page"]["margins_pt"] == pack["tokens"]["margins_pt"]
        assert proj["defaults"]["font_family"] == "Noto Serif SC" and proj["colors"] == pack["tokens"]["colors"]
        assert proj["cover"] == pack["tokens"]["cover"]
        assert proj["style_ref"] == r["style_ref"]
        assert r["render_digest"] == eu._render_digest(r["css"], r["styled_html"], r["styled_markdown"], proj)
        assert r["result_digest"] == digest(_res(r))
        # 状态落盘：canonical LF、schema 合法、摘要重算、未存正文
        state_raw = (root / r["state_path"]).read_bytes()
        assert state_raw == canonical_bytes(loads_strict(state_raw)) + NL
        assert "星桥" not in state_raw.decode("utf-8")
        st = loads_strict(state_raw)
        _validate("nf-style-pack-doc-state.schema.json", st)
        assert st["doc_id"] == r["doc_id"] and st["doc_format"] == r["doc_format"]
        assert st["source_sha256"] == r["source_sha256"] and st["source_bytes"] == r["source_bytes"]
        assert st["content_digest"] == r["content_digest"] and st["style_ref"] == r["style_ref"]
        assert st["previous_style_ref"] is None and len(st["history"]) == 1
        assert st["history"][0]["seq"] == 1 and st["history"][0]["prev_history_digest"] is None
        hb = {k: v for k, v in st["history"][0].items() if k != "history_digest"}
        assert st["history"][0]["history_digest"] == digest(hb)
        assert st["state_digest"] == digest({k: v for k, v in st.items() if k != "state_digest"})
        assert st["state_digest"] == r["state_digest"] and st["history"][0]["history_digest"] == r["history_digest"]
        # 源文档零修改
        assert doc.read_bytes() == originals[fn] == root_before[fn]
    assert sorted(seen_formats) == ["docx", "html", "markdown"]
    assert _tree(root / "docs") == root_before
    assert len({_apply(root, root / "docs" / fn, FORMAL)["content_digest"] for fn in DOC_FILES}) == 1
    v = eu.verify(root)
    _validate("nf-style-pack-verify.schema.json", v)
    assert v["state"] == "current" and v["counts"]["docs"] == 3 and v["counts"]["valid_docs"] == 3


# ---------------------------------------------------------------- T06
def test_t06_apply_a_to_b_to_a_content_stable_history_and_idempotent(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    doc = root / "docs" / "doc_release_notes.md"
    orig = doc.read_bytes()
    r1 = _apply(root, doc, FORMAL, at=AT1, by="alice")
    base = r1["content_digest"]
    st1_raw = (root / r1["state_path"]).read_bytes()
    r2 = _apply(root, doc, MODERN, at=AT2, by="bob")
    _validate("nf-style-pack-apply.schema.json", r2)
    assert r2["doc_id"] == r1["doc_id"]
    assert r2["content_digest"] == base == r1["content_digest"]
    assert r2["source_sha256"] == r1["source_sha256"] and r2["source_bytes"] == r1["source_bytes"]
    assert (r2["words"], r2["chars"], r2["blocks_count"]) == (r1["words"], r1["chars"], r1["blocks_count"])
    assert r2["tokens"] == _pack(MODERN)["tokens"]
    assert r2["css"] == eu.preview(root, MODERN)["css"]
    assert r2["styled_html"] != r1["styled_html"] and r2["css"] != r1["css"]
    assert r2["style_ref"] == {"id": MODERN, "version": "2.0.0", "pack_digest": _pack(MODERN)["pack_digest"]}
    assert r2["previous_style_ref"] == r1["style_ref"] and r2["style_changed"] is True
    assert r2["history_count"] == 2 and r2["already"] is False and r2["changed"] is True
    assert r2["applied_at"] == AT2 and r2["applied_by"] == "human:bob"
    st2_raw = (root / r2["state_path"]).read_bytes()
    st2 = loads_strict(st2_raw)
    _validate("nf-style-pack-doc-state.schema.json", st2)
    assert [h["style_id"] for h in st2["history"]] == [FORMAL, MODERN]
    assert [h["seq"] for h in st2["history"]] == [1, 2]
    assert st2["history"][1]["prev_history_digest"] == st2["history"][0]["history_digest"] == r1["history_digest"]
    assert st2["history"][1]["history_digest"] == r2["history_digest"]
    assert st2["previous_style_ref"] == r1["style_ref"]
    assert st2["state_digest"] == digest({k: v for k, v in st2.items() if k != "state_digest"}) == r2["state_digest"]

    # B 再应用一次：幂等（零写、history 不增）
    r2b = _apply(root, doc, MODERN, at=AT3, by="carol")
    _validate("nf-style-pack-apply.schema.json", r2b)
    assert r2b["already"] is True and r2b["changed"] is False and r2b["style_changed"] is False
    assert r2b["history_count"] == 2 and r2b["content_digest"] == base
    assert (root / r2b["state_path"]).read_bytes() == st2_raw
    assert r2b["applied_at"] == AT2 and r2b["applied_by"] == "human:bob"

    # 换回 A：正文摘要仍逐字节相同，渲染回到与首次 A 完全相同
    r3 = _apply(root, doc, FORMAL, at=AT3, by="carol")
    _validate("nf-style-pack-apply.schema.json", r3)
    assert r3["content_digest"] == base
    assert r3["styled_html"] == r1["styled_html"] and r3["styled_markdown"] == r1["styled_markdown"]
    assert r3["css"] == r1["css"] and r3["render_digest"] == r1["render_digest"]
    assert r3["previous_style_ref"] == r2["style_ref"] and r3["style_changed"] is True
    assert r3["history_count"] == 3 and r3["already"] is False and r3["changed"] is True
    st3 = loads_strict((root / r3["state_path"]).read_bytes())
    _validate("nf-style-pack-doc-state.schema.json", st3)
    assert [h["style_id"] for h in st3["history"]] == [FORMAL, MODERN, FORMAL]
    assert st3["history"][2]["prev_history_digest"] == st2["history"][1]["history_digest"]
    assert st3["previous_style_ref"] == r2["style_ref"]

    # A 幂等：状态字节不变
    st3_raw = (root / r3["state_path"]).read_bytes()
    r3b = _apply(root, doc, FORMAL, at=AT4, by="dave")
    assert r3b["already"] is True and r3b["changed"] is False and r3b["style_changed"] is False
    assert r3b["history_count"] == 3 and r3b["content_digest"] == base
    assert (root / r3["state_path"]).read_bytes() == st3_raw

    # 再次切到 B：history 4，内容摘要不变
    r4 = _apply(root, doc, MODERN, at=AT4, by="dave")
    assert r4["content_digest"] == base and r4["history_count"] == 4
    assert r4["previous_style_ref"] == r3["style_ref"] and r4["styled_html"] == r2["styled_html"]
    st4 = loads_strict((root / r4["state_path"]).read_bytes())
    _validate("nf-style-pack-doc-state.schema.json", st4)
    assert [h["style_id"] for h in st4["history"]] == [FORMAL, MODERN, FORMAL, MODERN]

    assert doc.read_bytes() == orig
    v = eu.verify(root)
    _validate("nf-style-pack-verify.schema.json", v)
    assert v["state"] == "current" and v["counts"]["docs"] == 1 and v["counts"]["valid_docs"] == 1
    assert v["docs"][0]["style_id"] == MODERN and v["docs"][0]["state_digest"] == r4["state_digest"]


# ---------------------------------------------------------------- T07
def test_t07_doc_models_bad_docs_and_bad_inputs_zero_write(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    docs = root / "docs"
    blocks = [{"kind": "heading", "level": 1, "text": "模型标题"}, {"kind": "paragraph", "text": "模型正文一段。"}]
    model_md = docs / "model_md.json"
    model_md.write_text(json.dumps({"schema": "nf-style-pack-doc/1", "format": "markdown", "blocks": blocks}, ensure_ascii=False), encoding="utf-8")
    r = _apply(root, model_md, FORMAL)
    _validate("nf-style-pack-apply.schema.json", r)
    assert r["doc_format"] == "markdown" and r["blocks_count"] == 2 and r["content_preserved"] is True
    exp_digest = digest({"schema": "nf-style-pack-content/1", "title": "模型标题", "blocks": blocks,
                         "plain_text": "模型标题" + chr(10) + "模型正文一段。",
                         "structure": {"blocks": 2, "headings": 1, "heading_levels": [1], "paragraphs": 1,
                                       "words": 2, "chars": 12, "non_space_chars": 11}})
    assert r["content_digest"] == exp_digest
    model_docx = docs / "model_docx.json"
    model_docx.write_text(json.dumps({"schema": "nf-style-pack-doc/1", "format": "docx", "blocks": blocks}, ensure_ascii=False), encoding="utf-8")
    r2 = _apply(root, model_docx, MODERN)
    assert r2["doc_format"] == "docx" and r2["content_digest"] == exp_digest and r2["styled_html"] != r["styled_html"]
    _validate("nf-style-pack-apply.schema.json", r2)

    before_docs = _tree(docs)
    state_dir = root / "style-pack-state" / "docs"
    before_states = _tree(state_dir)

    bad_cases = {
        "empty.md": b"",
        "blank.md": b"   " + NL + NL,
        "deep.md": b"#### too deep" + NL,
        "emptyhead.md": b"# #" + NL,
        "no_block.html": b"<html><body><p></p></body></html>",
        "h4.html": b"<html><body><h4>only h4</h4></body></html>",
        "notzip.docx": b"not a zip at all",
        "badutf.md": bytes([0xFF, 0xFE, 0x00]),
        "plain.txt": b"hello world",
    }
    for fn, data in bad_cases.items():
        (docs / fn).write_bytes(data)
        _expect(lambda fn=fn: _apply(root, docs / fn, FORMAL), "NF-SPK-001", fn)
    z = docs / "nodoc.docx"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("other.txt", b"x")
    _expect(lambda: _apply(root, z, FORMAL), "NF-SPK-001", "docx missing word/document.xml")
    z2 = docs / "badxml.docx"
    with zipfile.ZipFile(z2, "w") as zf:
        zf.writestr("word/document.xml", b"<w:document><broken")
    _expect(lambda: _apply(root, z2, FORMAL), "NF-SPK-001", "docx bad xml")

    bad_models = [
        {"schema": "nf-style-pack-doc/2", "format": "markdown", "blocks": blocks},
        {"schema": "nf-style-pack-doc/1", "format": "pdf", "blocks": blocks},
        {"schema": "nf-style-pack-doc/1", "format": "markdown", "blocks": []},
        {"schema": "nf-style-pack-doc/1", "format": "markdown", "blocks": blocks, "extra": 1},
        {"schema": "nf-style-pack-doc/1", "format": "markdown", "blocks": [{"kind": "heading", "level": 4, "text": "x"}]},
        {"schema": "nf-style-pack-doc/1", "format": "markdown", "blocks": [{"kind": "quote", "text": "x"}]},
        {"schema": "nf-style-pack-doc/1", "format": "markdown", "blocks": [{"kind": "paragraph", "text": "   "}]},
        {"schema": "nf-style-pack-doc/1", "format": "markdown", "blocks": [{"kind": "paragraph", "text": "a" + chr(10) + "b"}]},
        {"schema": "nf-style-pack-doc/1", "format": "markdown", "blocks": [{"kind": "paragraph", "text": "a", "extra": 1}]},
    ]
    for i, bm in enumerate(bad_models):
        p = docs / ("bad_model_%d.json" % i)
        p.write_text(json.dumps(bm, ensure_ascii=False), encoding="utf-8")
        _expect(lambda p=p: _apply(root, p, FORMAL), "NF-SPK-001", "bad model %d" % i)
    (docs / "badjson.json").write_text("{not json", encoding="utf-8")
    _expect(lambda: _apply(root, docs / "badjson.json", FORMAL), "NF-SPK-001", "bad json")
    _expect(lambda: _apply(root, docs / "missing.md", FORMAL), "NF-SPK-002", "missing doc")
    _expect(lambda: _apply(root, docs, FORMAL), "NF-SPK-001", "dir doc")
    _expect(lambda: _apply(root, model_md, "not a style id"), "NF-SPK-001", "bad style id")
    _expect(lambda: _apply(root, model_md, "sty_not_exist"), "NF-SPK-002", "unknown style")
    _expect(lambda: _apply(root, model_md, FORMAL, at="2026-12-20 03:00:00"), "NF-SPK-001", "bad at")
    for by in ("ai:bot", "gpt-4", "human:", "", "auto", "agent:writer", "bob smith", "x" * 70):
        _expect(lambda by=by: _apply(root, model_md, FORMAL, by=by), "NF-SPK-001", "bad by " + by)
    _expect(lambda: _apply(root, model_md, FORMAL, expect_digest="0" * 63), "NF-SPK-001", "bad hex")
    _expect(lambda: _apply(root, model_md, FORMAL, expect_digest="0" * 64), "NF-SPK-004", "stale expect")
    # 以上失败均零写：只有前面两次合法 apply 的状态
    assert _tree(state_dir) == before_states
    # 默认 --at/--by
    r3 = eu.apply(root, model_md, MODERN)
    _validate("nf-style-pack-apply.schema.json", r3)
    assert r3["applied_by"] == "human:local" and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", r3["applied_at"])
    assert r3["previous_style_ref"]["id"] == FORMAL and r3["style_changed"] is True and r3["history_count"] == 2


# ---------------------------------------------------------------- T08
def test_t08_diff_changed_paths_old_new_side_by_side_readonly(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    before = _tree(root)
    df = eu.diff(root, FORMAL, MODERN)
    _validate("nf-style-pack-diff.schema.json", df)
    fa = eu._flatten_tokens(_pack(FORMAL)["tokens"])
    fb = eu._flatten_tokens(_pack(MODERN)["tokens"])
    exp = _examples()["expected_diff"]
    assert df["left"] == {"id": FORMAL, "name": "正式皮书风", "version": "1.0.0", "pack_digest": _pack(FORMAL)["pack_digest"]}
    assert df["right"] == {"id": MODERN, "name": "现代简报风", "version": "2.0.0", "pack_digest": _pack(MODERN)["pack_digest"]}
    assert df["no_changes"] is False
    assert [c["path"] for c in df["changed"]] == exp["changed_paths"]
    assert df["changed_count"] == len(df["changed"]) == exp["changed_count"] == 16
    for ch in df["changed"]:
        assert set(ch) == {"path", "old", "new"}
        assert ch["old"] == fa[ch["path"]] and ch["new"] == fb[ch["path"]], ch
        assert ch["old"] != ch["new"], ch
    byp = {c["path"]: c for c in df["changed"]}
    assert byp["tokens.font_family"]["old"] == "Noto Serif SC" and byp["tokens.font_family"]["new"] == "Noto Sans SC"
    assert byp["tokens.font_size_pt"]["old"] == 11 and byp["tokens.font_size_pt"]["new"] == 10
    assert byp["tokens.heading_sizes_pt"]["old"] == [28, 20, 15] and byp["tokens.heading_sizes_pt"]["new"] == [24, 17, 13]
    assert byp["tokens.line_height"]["old"] == 160 and byp["tokens.line_height"]["new"] == 150
    assert byp["tokens.paragraph_spacing_pt"]["old"] == 8 and byp["tokens.paragraph_spacing_pt"]["new"] == 5
    for k, oldv in (("top", 80), ("right", 72), ("bottom", 80), ("left", 72)):
        c = byp["tokens.margins_pt." + k]
        assert c["old"] == _pack(FORMAL)["tokens"]["margins_pt"][k] == oldv
        assert c["new"] == _pack(MODERN)["tokens"]["margins_pt"][k] == 64
    assert byp["tokens.cover.title_size_pt"]["old"] == 34 and byp["tokens.cover.title_size_pt"]["new"] == 30
    assert byp["tokens.cover.subtitle_size_pt"]["old"] == 18 and byp["tokens.cover.subtitle_size_pt"]["new"] == 15
    assert byp["tokens.cover.footer_size_pt"]["old"] == 9 and byp["tokens.cover.footer_size_pt"]["new"] == 8
    assert byp["tokens.cover.rule"]["old"] is True and byp["tokens.cover.rule"]["new"] is False
    assert byp["tokens.colors.text"]["old"] == "#111111" and byp["tokens.colors.text"]["new"] == "#1f2933"
    assert byp["tokens.colors.heading"]["old"] == "#111111" and byp["tokens.colors.heading"]["new"] == "#0b5d4b"
    assert byp["tokens.colors.accent"]["old"] == "#0b5d4b" and byp["tokens.colors.accent"]["new"] == "#d97706"
    assert "tokens.colors.background" not in byp
    assert df["meta_changes"] == exp["meta_changes"] == [
        {"path": "name", "old": "正式皮书风", "new": "现代简报风"},
        {"path": "version", "old": "1.0.0", "new": "2.0.0"},
    ]

    left, right = df["preview"]["left"], df["preview"]["right"]
    _validate("nf-style-pack-preview.schema.json", left)
    _validate("nf-style-pack-preview.schema.json", right)
    assert left == eu.preview(root, FORMAL) and right == eu.preview(root, MODERN)
    assert left["css"] != right["css"] and left["html"] != right["html"]
    assert 'font-family: "Noto Serif SC", serif' in left["css"] and "font-size: 34pt" in left["css"]
    assert 'font-family: "Noto Sans SC", serif' in right["css"] and "font-size: 30pt" in right["css"]
    assert "border-top: 1.5pt solid #0b5d4b" in left["css"] and ".nf-cover-rule { display: none; }" in right["css"]
    assert 'class="nf-cover-title"' in left["html"] and 'class="nf-cover-title"' in right["html"]
    assert left["style"]["id"] == FORMAL and right["style"]["id"] == MODERN
    assert df["diff_digest"] == digest({"left": df["left"], "right": df["right"], "changed": df["changed"],
                                        "meta_changes": df["meta_changes"]})
    assert df["result_digest"] == digest(_res(df))

    rev = eu.diff(root, MODERN, FORMAL)
    _validate("nf-style-pack-diff.schema.json", rev)
    assert rev["left"]["id"] == MODERN and rev["right"]["id"] == FORMAL
    rby = {c["path"]: c for c in rev["changed"]}
    assert rby["tokens.font_size_pt"]["old"] == 10 and rby["tokens.font_size_pt"]["new"] == 11
    assert rby["tokens.cover.rule"]["old"] is False and rby["tokens.cover.rule"]["new"] is True
    assert rev["meta_changes"][1] == {"path": "version", "old": "2.0.0", "new": "1.0.0"}
    assert rev["preview"]["left"] == right and rev["preview"]["right"] == left
    assert _tree(root) == before


# ---------------------------------------------------------------- T09
def test_t09_diff_no_changes_and_unknown_notfound(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    before = _tree(root)
    for sid in (FORMAL, MODERN):
        df = eu.diff(root, sid, sid)
        _validate("nf-style-pack-diff.schema.json", df)
        assert df["no_changes"] is True and df["changed"] == [] and df["changed_count"] == 0
        assert df["meta_changes"] == []
        assert df["left"] == df["right"]
        assert df["preview"]["left"] == df["preview"]["right"]
        assert df["preview"]["left"]["style"]["id"] == sid
        assert df["result_digest"] == digest(_res(df))
        assert df["diff_digest"] == digest({"left": df["left"], "right": df["right"], "changed": [],
                                            "meta_changes": []})
    _expect(lambda: eu.diff(root, "sty_ghost", FORMAL), "NF-SPK-002")
    _expect(lambda: eu.diff(root, FORMAL, "sty_ghost"), "NF-SPK-002")
    _expect(lambda: eu.diff(root, "sty_ghost", "sty_ghost2"), "NF-SPK-002")
    _expect(lambda: eu.diff(root, "Bad Id", FORMAL), "NF-SPK-001")
    _expect(lambda: eu.diff(root, FORMAL, "Bad Id"), "NF-SPK-001")
    _expect(lambda: eu.show(root, "sty_ghost"), "NF-SPK-002")
    _expect(lambda: eu.preview(root, "sty_ghost"), "NF-SPK-002")
    _expect(lambda: eu.export(root, "sty_ghost", tmp_path / "x.json"), "NF-SPK-002")
    _expect(lambda: eu.verify(root, "sty_ghost"), "NF-SPK-002")
    _expect(lambda: eu.show(root, "Bad Id"), "NF-SPK-001")
    doc = root / "docs" / "doc_release_notes.md"
    _expect(lambda: _apply(root, doc, "sty_ghost"), "NF-SPK-002")
    assert not (root / "style-pack-state").exists()
    assert not (tmp_path / "x.json").exists()
    assert _tree(root) == before


# ---------------------------------------------------------------- T10
def test_t10_export_checksum_import_new_root_idempotent_expect_digest(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    exp = _examples()["packs"][FORMAL]
    out = tmp_path / "share" / "formal.json"
    assert not out.parent.exists()
    ex = eu.export(root, FORMAL, out)
    _validate("nf-style-pack-export.schema.json", ex)
    assert out.is_file()
    data = out.read_bytes()
    assert data == (FX / "packs" / (FORMAL + ".json")).read_bytes() == canonical_bytes(_pack(FORMAL)) + NL
    assert ex["style_id"] == FORMAL and ex["style_version"] == "1.0.0"
    assert ex["pack_digest"] == exp["pack_digest"] and ex["pack_sha256"] == exp["pack_sha256"] == sha256_hex(data)
    assert ex["bytes"] == len(data) == exp["bytes"]
    assert ex["out"] == out.resolve().as_posix()
    assert ex["export_digest"] == digest({"style_id": FORMAL, "style_version": "1.0.0", "pack_digest": exp["pack_digest"],
                                          "pack_sha256": exp["pack_sha256"], "bytes": exp["bytes"]})
    assert ex["result_digest"] == digest(_res(ex))

    tree_before = _tree(root)
    _expect(lambda: eu.export(root, FORMAL, out), "NF-SPK-005", "no overwrite")
    assert out.read_bytes() == data
    _expect(lambda: eu.export(root, FORMAL, tmp_path), "NF-SPK-001", "out dir")
    _expect(lambda: eu.export(root, "sty_ghost", tmp_path / "y.json"), "NF-SPK-002")
    assert _tree(root) == tree_before

    root2 = tmp_path / "root2"
    assert not root2.exists()
    im = eu.import_pack(root2, out)
    _validate("nf-style-pack-import.schema.json", im)
    assert im["action"] == "import" and im["style_id"] == FORMAL and im["style_version"] == "1.0.0"
    assert im["pack_digest"] == exp["pack_digest"] and im["pack_sha256"] == exp["pack_sha256"]
    assert im["bytes"] == exp["bytes"] and im["source_file"] == out.resolve().as_posix()
    assert im["source_sha256"] == exp["pack_sha256"]
    assert im["already"] is False and im["written"] == ["style-packs/" + FORMAL + ".json"]
    assert im["result_digest"] == digest(_res(im))
    dest = root2 / "style-packs" / (FORMAL + ".json")
    assert dest.read_bytes() == data
    assert sorted(_tree(root2)) == ["style-packs/" + FORMAL + ".json"]
    im2 = eu.import_pack(root2, out)
    _validate("nf-style-pack-import.schema.json", im2)
    assert im2["already"] is True and im2["written"] == [] and im2["pack_digest"] == im["pack_digest"]
    assert im2["result_digest"] == digest(_res(im2))
    assert dest.read_bytes() == data

    assert eu.list_packs(root2)["count"] == 1
    assert eu.show(root2, FORMAL)["pack"] == eu.show(root, FORMAL)["pack"]
    assert eu.preview(root2, FORMAL) == eu.preview(root, FORMAL)
    assert eu.verify(root2)["state"] == "current"
    assert eu.verify(root2)["counts"] == {"packs": 1, "valid_packs": 1, "invalid_packs": 0, "docs": 0,
                                          "valid_docs": 0, "stale_docs": 0, "invalid_docs": 0, "issues": 0}

    out_m = tmp_path / "share" / "modern.json"
    exm = eu.export(root, MODERN, out_m)
    assert exm["pack_sha256"] == _examples()["packs"][MODERN]["pack_sha256"]
    imm = eu.import_pack(root2, out_m)
    assert imm["already"] is False and imm["written"] == ["style-packs/" + MODERN + ".json"]
    assert eu.verify(root2)["counts"]["packs"] == 2

    root3 = tmp_path / "root3"
    im3 = eu.import_pack(root3, out, expect_digest=exp["pack_digest"])
    assert im3["already"] is False and (root3 / "style-packs" / (FORMAL + ".json")).is_file()
    root4 = tmp_path / "root4"
    _expect(lambda: eu.import_pack(root4, out, expect_digest="0" * 64), "NF-SPK-004", "stale expect import")
    assert not root4.exists()
    before2 = _tree(root2)
    _expect(lambda: eu.import_pack(root2, out_m, expect_digest="f" * 64), "NF-SPK-004")
    assert _tree(root2) == before2
    _expect(lambda: eu.import_pack(root2, tmp_path / "nope.json"), "NF-SPK-002")
    _expect(lambda: eu.import_pack(root2, tmp_path), "NF-SPK-001")
    _expect(lambda: eu.import_pack(root2, out, expect_digest="XYZ"), "NF-SPK-001")
    assert _tree(root2) == before2


# ---------------------------------------------------------------- T11
def test_t11_import_tamper_matrix_and_conflict_zero_write(tmp_path: Path) -> None:
    good = _pack(FORMAL)
    raw = (FX / "packs" / (FORMAL + ".json")).read_bytes()

    def try_bytes(data: bytes, label: str, expect_code: str = "NF-SPK-003"):
        root = tmp_path / ("case_" + re.sub(r"[^a-zA-Z0-9_]", "_", label))
        src = tmp_path / ("src_" + re.sub(r"[^a-zA-Z0-9_]", "_", label) + ".json")
        src.write_bytes(data)
        before = _tree(root)
        _expect(lambda: eu.import_pack(root, src), expect_code, label)
        assert _tree(root) == before, label
        assert not root.exists(), label

    variants = []
    p = copy.deepcopy(good); p["name"] = "被篡改"; variants.append(("name_no_reseal", _pack_bytes(p)))
    p = copy.deepcopy(good); p["tokens"]["font_size_pt"] = 12; variants.append(("tokens_font_no_reseal", _pack_bytes(p)))
    p = copy.deepcopy(good); p["tokens"]["cover"]["rule"] = False; variants.append(("tokens_cover_no_reseal", _pack_bytes(p)))
    p = copy.deepcopy(good); p["tokens"]["colors"]["accent"] = "#000000"; variants.append(("tokens_color_no_reseal", _pack_bytes(p)))
    p = copy.deepcopy(good); p["formats"] = ["markdown", "docx"]; variants.append(("formats_removed_no_reseal", _pack_bytes(p)))
    p = copy.deepcopy(good); p["version"] = "1.0"; variants.append(("version_bad_no_reseal", _pack_bytes(p)))
    p = copy.deepcopy(good); p["version"] = "9.9.9"; variants.append(("version_changed_no_reseal", _pack_bytes(p)))
    p = copy.deepcopy(good); p["pack_digest"] = "0" * 64; variants.append(("digest_zeroed", _pack_bytes(p)))
    p = copy.deepcopy(good); p.pop("pack_digest"); variants.append(("digest_removed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["extra"] = 1; variants.append(("extra_key", _pack_bytes(p)))
    variants.append(("pretty", json.dumps(good, ensure_ascii=False, indent=2).encode("utf-8") + NL))
    variants.append(("crlf", raw.replace(NL, bytes([13, 10]))))
    variants.append(("bom", BOM + raw))
    variants.append(("bad_json", b"{not-json"))
    variants.append(("empty", b""))
    variants.append(("non_utf8", bytes([0xFF, 0xFE, 0x00, 0x01])))
    variants.append(("dup_keys", b'{"schema":"nf-style-pack/1","schema":"nf-style-pack/1"}'))
    p = copy.deepcopy(good); p["formats"] = ["markdown", "docx"]; p = _reseal(p); variants.append(("formats_removed_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["version"] = "1.0"; p = _reseal(p); variants.append(("version_bad_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["tokens"]["line_height"] = 999; p = _reseal(p); variants.append(("line_height_999_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["tokens"]["colors"]["accent"] = "#fff"; p = _reseal(p); variants.append(("color_short_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["tokens"]["extra"] = 1; p = _reseal(p); variants.append(("token_extra_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["tokens"]["heading_sizes_pt"] = [20, 20, 15]; p = _reseal(p); variants.append(("heading_not_desc_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["id"] = "not_sty"; p = _reseal(p); variants.append(("id_bad_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["created_by"] = "ai:bot"; p = _reseal(p); variants.append(("by_machine_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["created_at"] = "yesterday"; p = _reseal(p); variants.append(("at_bad_resealed", _pack_bytes(p)))
    p = copy.deepcopy(good); p["tokens"]["font_family"] = "Bad;Font"; p = _reseal(p); variants.append(("font_css_inject_resealed", _pack_bytes(p)))
    for label, data in variants:
        try_bytes(data, label)

    # 同 id 异内容 → 冲突 005，零写
    root = _seed(tmp_path, "conflict_root")
    before = _tree(root)
    changed = copy.deepcopy(good)
    changed["name"] = "正式皮书风·改版"
    changed = _reseal(changed)
    assert changed["pack_digest"] != good["pack_digest"]
    src = tmp_path / "changed_formal.json"
    src.write_bytes(_pack_bytes(changed))
    _validate("nf-style-pack.schema.json", changed)
    _expect(lambda: eu.import_pack(root, src), "NF-SPK-005", "same id different digest")
    assert _tree(root) == before
    assert loads_strict((root / "style-packs" / (FORMAL + ".json")).read_bytes()) == good

    # 同 id 同摘要但未知字段/字节不同已由 tamper 覆盖；store 中已有包损坏时导回好包也 fail-closed
    dest = root / "style-packs" / (FORMAL + ".json")
    dest.write_bytes(b"{broken")
    before_broken = _tree(root)
    _expect(lambda: eu.import_pack(root, FX / "packs" / (FORMAL + ".json")), "NF-SPK-003", "corrupt existing")
    assert _tree(root) == before_broken

    # 新 id 合法变体可导入（重签 + 新 id）
    p = copy.deepcopy(good)
    p["id"] = "sty_formal_alt"
    p["name"] = "正式皮书风·暖色版"
    p["tokens"]["colors"]["accent"] = "#7c3aed"
    p = _reseal(p)
    src2 = tmp_path / "alt.json"
    src2.write_bytes(_pack_bytes(p))
    im = eu.import_pack(root, src2)
    _validate("nf-style-pack-import.schema.json", im)
    assert im["already"] is False and im["written"] == ["style-packs/sty_formal_alt.json"]
    assert eu.list_packs(root)["count"] == 2  # formal 仍损坏；modern 与 alt 合法
    assert eu.list_packs(root)["invalid_count"] == 1


# ---------------------------------------------------------------- T12
def test_t12_verify_tamper_state_pack_source_stale_and_expect_digest(tmp_path: Path) -> None:
    root = _seed(tmp_path)
    r_md = _apply(root, root / "docs" / "doc_release_notes.md", FORMAL, at=AT1, by="alice")
    r_html = _apply(root, root / "docs" / "doc_release_notes.html", MODERN, at=AT2, by="bob")
    r_docx = _apply(root, root / "docs" / "doc_release_notes.docx", FORMAL, at=AT3, by="carol")
    v = eu.verify(root)
    _validate("nf-style-pack-verify.schema.json", v)
    assert v["state"] == "current" and v["verified"] is True
    assert v["scope"] == {"kind": "all", "target": None}
    assert v["counts"] == {"packs": 2, "valid_packs": 2, "invalid_packs": 0, "docs": 3, "valid_docs": 3,
                           "stale_docs": 0, "invalid_docs": 0, "issues": 0}
    assert sorted(d["doc_id"] for d in v["docs"]) == sorted([r_md["doc_id"], r_html["doc_id"], r_docx["doc_id"]])
    assert all(d["state"] == "valid" for d in v["docs"]) and all(p["state"] == "valid" for p in v["packs"])
    assert v["state_digest"] == digest({"schema": "nf-style-pack-verify-state/1", "scope": v["scope"],
                                        "packs": v["packs"], "docs": v["docs"]})
    assert v["result_digest"] == digest(_res(v))
    assert eu.verify(root) == v

    vs = eu.verify(root, FORMAL)
    _validate("nf-style-pack-verify.schema.json", vs)
    assert vs["state"] == "current" and vs["scope"] == {"kind": "style", "target": FORMAL}
    assert vs["counts"]["packs"] == 1 and vs["counts"]["docs"] == 0
    assert vs["state_digest"] != v["state_digest"]
    assert vs["result_digest"] == digest(_res(vs))

    assert eu.verify(root, None, v["state_digest"]) == v
    exc = _expect(lambda: eu.verify(root, None, "0" * 64), "NF-SPK-004")
    rep = exc.result
    _validate("nf-style-pack-verify.schema.json", rep)
    assert rep["state"] == "stale" and rep["verified"] is False
    assert rep["issues"][-1]["code"] == "expect_digest_mismatch" and rep["issues"][-1]["kind"] == "stale"
    assert rep["state_digest"] == v["state_digest"]
    assert rep["result_digest"] == digest(_res(rep))
    exc2 = _expect(lambda: eu.verify(root, FORMAL, "f" * 64), "NF-SPK-004")
    _validate("nf-style-pack-verify.schema.json", exc2.result)
    assert exc2.result["state"] == "stale" and exc2.result["scope"]["kind"] == "style"

    # ---- pack tamper（无重签）→ invalid 003，所有使用该 pack 的命令 fail-closed 零写
    pformal = root / "style-packs" / (FORMAL + ".json")
    original_formal_raw = pformal.read_bytes()
    tampered = copy.deepcopy(_pack(FORMAL))
    tampered["tokens"]["font_size_pt"] = 12
    pformal.write_bytes(_pack_bytes(tampered))
    tree_before = _tree(root)
    exc3 = _expect(lambda: eu.verify(root), "NF-SPK-003")
    rt = exc3.result
    _validate("nf-style-pack-verify.schema.json", rt)
    assert rt["state"] == "invalid" and rt["verified"] is False
    assert rt["counts"]["packs"] == 2 and rt["counts"]["valid_packs"] == 1 and rt["counts"]["invalid_packs"] == 1
    assert rt["counts"]["invalid_docs"] == 0 and rt["counts"]["stale_docs"] == 2 and rt["counts"]["valid_docs"] == 1
    assert any(i["kind"] == "invalid" and i["code"] == "pack_invalid" and i["target"] == "pack:" + FORMAL for i in rt["issues"])
    assert any(i["code"] == "style_missing" and i["target"] == "doc:" + r_md["doc_id"] for i in rt["issues"])
    assert rt["result_digest"] == digest(_res(rt))
    _expect(lambda: eu.show(root, FORMAL), "NF-SPK-003")
    _expect(lambda: eu.preview(root, FORMAL), "NF-SPK-003")
    _expect(lambda: eu.diff(root, FORMAL, MODERN), "NF-SPK-003")
    _expect(lambda: eu.diff(root, MODERN, FORMAL), "NF-SPK-003")
    _expect(lambda: eu.verify(root, FORMAL), "NF-SPK-003")
    _expect(lambda: eu.export(root, FORMAL, tmp_path / "tampered_out.json"), "NF-SPK-003")
    _expect(lambda: _apply(root, root / "docs" / "doc_release_notes.md", FORMAL, at=AT4), "NF-SPK-003")
    assert not (tmp_path / "tampered_out.json").exists()
    assert _tree(root) == tree_before
    # modern 包仍可只读
    assert eu.show(root, MODERN)["pack"]["id"] == MODERN
    lst = eu.list_packs(root)
    assert lst["count"] == 1 and lst["invalid_count"] == 1 and lst["invalid"][0]["file"] == "style-packs/" + FORMAL + ".json"

    # ---- pack 缺失（store 中移除）→ 旧绑定 stale 004（报告）；verify STYLE → 002
    pformal.unlink()
    exc4 = _expect(lambda: eu.verify(root), "NF-SPK-004")
    _validate("nf-style-pack-verify.schema.json", exc4.result)
    assert exc4.result["state"] == "stale" and exc4.result["counts"]["stale_docs"] == 2
    assert all(i["code"] == "style_missing" for i in exc4.result["issues"])
    _expect(lambda: eu.verify(root, FORMAL), "NF-SPK-002")
    _expect(lambda: eu.show(root, FORMAL), "NF-SPK-002")
    pformal.write_bytes(original_formal_raw)
    assert eu.verify(root)["state"] == "current"

    # ---- 重签后的不同样式包（同 id 新摘要）→ 旧绑定 stale 004，pack 本身 valid
    resealed = copy.deepcopy(_pack(FORMAL))
    resealed["tokens"]["font_size_pt"] = 12
    resealed = _reseal(resealed)
    _validate("nf-style-pack.schema.json", resealed)
    pformal.write_bytes(_pack_bytes(resealed))
    exc5 = _expect(lambda: eu.verify(root), "NF-SPK-004")
    _validate("nf-style-pack-verify.schema.json", exc5.result)
    assert exc5.result["state"] == "stale" and exc5.result["counts"]["valid_packs"] == 2
    assert exc5.result["counts"]["stale_docs"] == 2 and exc5.result["counts"]["valid_docs"] == 1
    assert all(i["code"] == "style_binding_stale" for i in exc5.result["issues"])
    sh = eu.show(root, FORMAL)
    assert sh["pack"]["pack_digest"] == resealed["pack_digest"] and sh["tokens"]["font_size_pt"] == 12
    pformal.write_bytes(original_formal_raw)
    assert eu.verify(root)["state"] == "current"

    # ---- 状态记录篡改 → invalid 003；同样式 re-apply 也 003 零写
    st_path = root / r_md["state_path"]
    st_orig = st_path.read_bytes()
    st_obj = loads_strict(st_orig)

    def try_state(obj_or_bytes, label: str):
        data = obj_or_bytes if isinstance(obj_or_bytes, bytes) else _pack_bytes(obj_or_bytes)
        st_path.write_bytes(data)
        before = _tree(root)
        exc_ = _expect(lambda: eu.verify(root), "NF-SPK-003", label)
        _validate("nf-style-pack-verify.schema.json", exc_.result)
        assert exc_.result["state"] == "invalid" and exc_.result["counts"]["invalid_docs"] == 1, label
        assert any(i["kind"] == "invalid" and i["code"] == "doc_state_invalid" for i in exc_.result["issues"]), label
        _expect(lambda: _apply(root, root / "docs" / "doc_release_notes.md", FORMAL, at=AT4), "NF-SPK-003", label)
        assert _tree(root) == before, label
        st_path.write_bytes(st_orig)
        assert eu.verify(root)["state"] == "current", label

    o = copy.deepcopy(st_obj); o["style_ref"]["id"] = MODERN; try_state(o, "style_ref_id")
    o = copy.deepcopy(st_obj); o["state_digest"] = "0" * 64; try_state(o, "state_digest")
    o = copy.deepcopy(st_obj); o["history"][0]["seq"] = 9; try_state(o, "history_seq")
    o = copy.deepcopy(st_obj); o["history"][0]["history_digest"] = "a" * 64; try_state(o, "history_digest")
    o = copy.deepcopy(st_obj); o["history"][0]["content_digest"] = "b" * 64; try_state(o, "history_content")
    o = copy.deepcopy(st_obj); o["content_digest"] = "c" * 64; try_state(o, "content_digest")
    o = copy.deepcopy(st_obj); o["doc_source"] = "docs/other.md"; try_state(o, "doc_source")
    o = copy.deepcopy(st_obj); o["extra"] = 1; try_state(o, "extra_key")
    o = copy.deepcopy(st_obj); o["history"] = []; try_state(o, "history_empty")
    o = copy.deepcopy(st_obj); o["previous_style_ref"] = {"id": MODERN, "version": "2.0.0", "pack_digest": _pack(MODERN)["pack_digest"]}; try_state(o, "previous_ref_wrong")
    try_state(st_orig.replace(NL, bytes([13, 10])), "state_crlf")
    try_state(json.dumps(st_obj, ensure_ascii=False, indent=2).encode("utf-8") + NL, "state_pretty")
    try_state(BOM + st_orig, "state_bom")
    try_state(b"{broken", "state_bad_json")
    try_state(st_orig[:-1], "state_no_newline")

    # ---- 源文档字节变/缺失 → stale 004；恢复 current
    doc_md = root / "docs" / "doc_release_notes.md"
    orig_md = doc_md.read_bytes()
    doc_md.write_bytes(orig_md + "追加一行".encode("utf-8"))
    exc6 = _expect(lambda: eu.verify(root), "NF-SPK-004")
    _validate("nf-style-pack-verify.schema.json", exc6.result)
    assert exc6.result["state"] == "stale" and exc6.result["counts"]["stale_docs"] == 1
    codes = [i["code"] for i in exc6.result["issues"]]
    assert codes == ["doc_source_changed"], codes
    assert exc6.result["docs"] and any(d["doc_id"] == r_md["doc_id"] and d["state"] == "stale" for d in exc6.result["docs"])
    doc_md.write_bytes(orig_md)
    assert eu.verify(root)["state"] == "current"
    orig_md = doc_md.read_bytes()
    doc_md.unlink()
    exc7 = _expect(lambda: eu.verify(root), "NF-SPK-004")
    assert [i["code"] for i in exc7.result["issues"]] == ["doc_source_missing"]
    doc_md.write_bytes(orig_md)
    assert eu.verify(root)["state"] == "current"

    # 空 root
    empty = tmp_path / "never_created"
    ve = eu.verify(empty)
    _validate("nf-style-pack-verify.schema.json", ve)
    assert ve["state"] == "current" and ve["counts"]["packs"] == 0 and ve["counts"]["docs"] == 0
    assert not empty.exists()


# ---------------------------------------------------------------- T13
def test_t13_cross_root_list_invalid_apply_expect_stale_readonly(tmp_path: Path) -> None:
    root_a = _seed(tmp_path, "root_a")
    doc_rel = "docs/doc_release_notes.md"
    ra = _apply(root_a, root_a / doc_rel, FORMAL, at=AT1, by="alice")
    out = tmp_path / "share.json"
    ex = eu.export(root_a, FORMAL, out)
    _validate("nf-style-pack-export.schema.json", ex)

    root_b = tmp_path / "root_b"
    im = eu.import_pack(root_b, out)
    _validate("nf-style-pack-import.schema.json", im)
    (root_b / "docs").mkdir(parents=True)
    shutil.copy2(root_a / doc_rel, root_b / doc_rel)
    before_b = _tree(root_b)

    # apply --expect-digest stale：零写
    _expect(lambda: _apply(root_b, root_b / doc_rel, FORMAL, expect_digest="0" * 64), "NF-SPK-004")
    assert _tree(root_b) == before_b
    assert not (root_b / "style-pack-state").exists()
    rb = _apply(root_b, root_b / doc_rel, FORMAL, at=AT1, by="alice", expect_digest=ex["pack_digest"])
    _validate("nf-style-pack-apply.schema.json", rb)
    assert rb["doc_id"] == ra["doc_id"] and rb["content_digest"] == ra["content_digest"]
    assert rb["source_sha256"] == ra["source_sha256"] and rb["style_ref"] == ra["style_ref"]
    assert rb["render_digest"] == ra["render_digest"] and rb["state_digest"] == ra["state_digest"]
    assert rb["styled_html"] == ra["styled_html"] and rb["styled_markdown"] == ra["styled_markdown"]
    assert rb["doc_source"] == doc_rel
    vb = eu.verify(root_b)
    _validate("nf-style-pack-verify.schema.json", vb)
    assert vb["state"] == "current" and vb["counts"]["docs"] == 1
    before_state = _tree(root_b)
    _expect(lambda: _apply(root_b, root_b / doc_rel, FORMAL, at=AT2, expect_digest="f" * 64), "NF-SPK-004")
    assert _tree(root_b) == before_state
    _expect(lambda: _apply(root_b, root_b / doc_rel, MODERN, at=AT2), "NF-SPK-002")
    assert _tree(root_b) == before_state

    # list：坏包/篡改包列出 invalid 不崩，好包仍列出；只读
    root_d = _seed(tmp_path, "root_d")
    packs = root_d / "style-packs"
    (packs / "sty_broken.json").write_bytes(b"{not-json")
    bad = copy.deepcopy(_pack(MODERN))
    bad["tokens"]["font_size_pt"] = 11
    (packs / "sty_tampered.json").write_bytes(_pack_bytes(bad))
    before_d = _tree(root_d)
    lst = eu.list_packs(root_d)
    _validate("nf-style-pack-list.schema.json", lst)
    assert lst["count"] == 2 and [p["id"] for p in lst["packs"]] == [FORMAL, MODERN]
    assert lst["invalid_count"] == 2
    assert [i["file"] for i in lst["invalid"]] == ["style-packs/sty_broken.json", "style-packs/sty_tampered.json"]
    assert all(i["code"] == "NF-SPK-003" and i["message"] for i in lst["invalid"])
    assert lst["list_digest"] == digest({"packs": lst["packs"], "invalid": lst["invalid"]})
    assert lst["result_digest"] == digest(_res(lst))
    assert _tree(root_d) == before_d
    exc = _expect(lambda: eu.verify(root_d), "NF-SPK-003")
    _validate("nf-style-pack-verify.schema.json", exc.result)
    assert exc.result["counts"]["invalid_packs"] == 2 and exc.result["counts"]["valid_packs"] == 2
    assert _tree(root_d) == before_d
    _expect(lambda: eu.show(root_d, "sty_tampered"), "NF-SPK-003")

    # 空 root / 不存在 root 只读零写
    empty = tmp_path / "empty_root"
    le = eu.list_packs(empty)
    _validate("nf-style-pack-list.schema.json", le)
    assert le["count"] == 0 and le["invalid_count"] == 0 and le["packs"] == [] and le["invalid"] == []
    assert not empty.exists()
    ve = eu.verify(empty)
    _validate("nf-style-pack-verify.schema.json", ve)
    assert ve["state"] == "current" and ve["counts"]["docs"] == 0
    assert not empty.exists()
    _expect(lambda: eu.show(empty, FORMAL), "NF-SPK-002")
    _expect(lambda: eu.preview(empty, FORMAL), "NF-SPK-002")
    _expect(lambda: eu.diff(empty, FORMAL, MODERN), "NF-SPK-002")


# ---------------------------------------------------------------- T14
def test_t14_cli_subprocess_json_human_help_exit_perf_regression_hygiene(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _seed(tmp_path)
    fx_formal = str(FX / "packs" / (FORMAL + ".json"))
    # in-process CLI JSON 全链路
    r = _ok("import", fx_formal, "--root", str(root))
    _validate("nf-style-pack-import.schema.json", r)
    lst = _ok("list", "--root", str(root))
    _validate("nf-style-pack-list.schema.json", lst)
    assert lst["count"] == 2
    sh = _ok("show", FORMAL, "--root", str(root))
    _validate("nf-style-pack-show.schema.json", sh)
    pv = _ok("preview", FORMAL, "--root", str(root))
    _validate("nf-style-pack-preview.schema.json", pv)
    doc = str(root / "docs" / "doc_release_notes.md")
    ap = _ok("apply", "--doc", doc, "--style", FORMAL, "--root", str(root), "--at", AT1, "--by", "human:alice")
    _validate("nf-style-pack-apply.schema.json", ap)
    assert ap["content_preserved"] is True and ap["applied_by"] == "human:alice"
    ap2 = _ok("apply", "--doc", doc, "--style", MODERN, "--root", str(root), "--at", AT2, "--by", "bob")
    assert ap2["content_digest"] == ap["content_digest"] and ap2["history_count"] == 2
    df = _ok("diff", FORMAL, MODERN, "--root", str(root))
    _validate("nf-style-pack-diff.schema.json", df)
    assert any(c["path"] == "tokens.font_size_pt" and c["old"] == 11 and c["new"] == 10 for c in df["changed"])
    out = str(tmp_path / "cli-export.json")
    ex = _ok("export", FORMAL, "--out", out, "--root", str(root))
    _validate("nf-style-pack-export.schema.json", ex)
    assert Path(out).read_bytes() == (FX / "packs" / (FORMAL + ".json")).read_bytes()
    vf = _ok("verify", "--root", str(root))
    _validate("nf-style-pack-verify.schema.json", vf)
    assert vf["state"] == "current" and vf["counts"]["docs"] == 1
    vfs = _ok("verify", FORMAL, "--root", str(root), "--expect-digest", eu.verify(root, FORMAL)["state_digest"])
    assert vfs["scope"]["kind"] == "style"

    # human 输出：tokens / CSS / HTML 样张可见；diff 左右并排；apply 摘要
    hp = _run_inproc(["style-pack", "preview", FORMAL, "--root", str(root)])
    assert hp.returncode == 0 and not hp.stderr
    for needle in ("font-size: 11pt", "line-height: 1.6", "<!doctype html>", "nf-cover-title", "font-size: 34pt", "margin: 0 0 8pt 0"):
        assert needle in hp.stdout, needle
    hs_ = _run_inproc(["style-pack", "show", FORMAL, "--root", str(root)])
    assert hs_.returncode == 0 and "font_family: Noto Serif SC" in hs_.stdout and "<style>" in hs_.stdout
    hd = _run_inproc(["style-pack", "diff", FORMAL, MODERN, "--root", str(root)])
    assert hd.returncode == 0
    assert "tokens.font_size_pt: 11 -> 10" in hd.stdout and "--- LEFT preview" in hd.stdout and "--- RIGHT preview" in hd.stdout
    assert 'font-family: "Noto Serif SC", serif' in hd.stdout and 'font-family: "Noto Sans SC", serif' in hd.stdout
    ha = _run_inproc(["style-pack", "apply", "--doc", doc, "--style", FORMAL, "--root", str(root)])
    assert ha.returncode == 0 and "preserved=true" in ha.stdout and "source_modified=false" in ha.stdout
    assert "content_digest" in ha.stdout

    # 退出码：001→2 / 002→3 / 003→3 / 004→3 / 005→3
    e1 = _reexpect("NF-SPK-001", "show", "Bad Id", "--root", str(root))
    assert e1["exit"] == 2
    e2 = _reexpect("NF-SPK-002", "show", "sty_ghost", "--root", str(root))
    assert e2["exit"] == 3
    e4 = _reexpect("NF-SPK-004", "verify", "--root", str(root), "--expect-digest", "0" * 64)
    assert e4["exit"] == 3 and e4["result"]["state"] == "stale"
    _validate("nf-style-pack-verify.schema.json", e4["result"])
    e5 = _reexpect("NF-SPK-005", "export", FORMAL, "--out", out, "--root", str(root))
    assert e5["exit"] == 3
    badp = tmp_path / "badpack.json"
    badp.write_bytes(b"{bad")
    e3 = _reexpect("NF-SPK-003", "import", str(badp), "--root", str(root))
    assert e3["exit"] == 3

    # 子进程 CLI：--json 信封单行、human、help
    proc = run_cli("--json", "style-pack", "preview", FORMAL, "--root", str(root))
    env = proc.envelope()
    assert env["ok"] is True and env["exit"] == 0
    _validate("nf-style-pack-preview.schema.json", env["result"])
    assert env["result"]["css"] == pv["css"]
    proc_h = run_cli("style-pack", "preview", MODERN, "--root", str(root))
    assert proc_h.returncode == 0 and "font-size: 10pt" in proc_h.stdout and "<!doctype html>" in proc_h.stdout
    for argv in (("style-pack", "--help"), ("style-pack", "preview", "--help"), ("style-pack", "apply", "--help")):
        h = run_cli(*argv)
        assert h.returncode == 0 and "style-pack" in h.stdout, (argv, h.returncode, h.stderr[:300])
    help_all = run_cli("--help")
    assert help_all.returncode == 0 and "style-pack" in help_all.stdout and "extension-source" in help_all.stdout
    hp2 = run_cli("style-pack", "--help")
    for sub in SUBCOMMANDS:
        assert sub in hp2.stdout, sub

    # 性能：preview/apply 多次在宽松阈值内（无 sleep/重试）
    t0 = time.perf_counter()
    for _ in range(20):
        assert eu.preview(root, FORMAL)["preview_digest"] == pv["preview_digest"]
    for i in range(10):
        style = FORMAL if i % 2 == 0 else MODERN
        rr = _apply(root, root / "docs" / "doc_release_notes.md", style, at=AT3, by="perf")
        assert rr["content_digest"] == ap["content_digest"]
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_83_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert eu.verify(root)["state"] == "current"

    # 前序回归：旧命令仍在 parser；extension-source list 空 root 仍可跑
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, __import__("argparse")._SubParsersAction))
    for old in ("extension-source", "schema-gen", "review-pack", "recipe-pack", "side-by-side", "source-coloring", "style-pack"):
        assert old in sub.choices, old
    es = _run_inproc(["--json", "extension-source", "list", "--root", str(tmp_path / "es-empty")]).envelope()
    assert es["ok"] is True and es["exit"] == 0

    # hygiene：新写/修改文本均 UTF-8 无 BOM + LF；schema/fixture JSON 可严格解析
    text_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, PLAN_DOC]
    text_files += sorted(SCHEMA_ROOT.glob("*.json"))
    text_files += sorted(p for p in FX.rglob("*") if p.is_file())
    for p in text_files:
        data = p.read_bytes()
        assert not data.startswith(BOM), p
        assert b"\r" not in data, p
        data.decode("utf-8")
        if p.suffix == ".py" or p.name.endswith(".md") or p.name.startswith("doc_release_notes"):
            assert data.endswith(NL), p
    for p in sorted(SCHEMA_ROOT.glob("*.json")) + sorted(FX.rglob("*.json")):
        loads_strict(p.read_bytes())
    assert len([n for n in ast.parse(TEST_FILE.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]) == 14
    perf_gate.enforce(perf_results)

