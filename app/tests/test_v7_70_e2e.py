"""V7-70 并排对比视图（nf-side-by-side-view/1）e2e（14 道）。

T01 8 份 closed schema / NF-SBS-001..005 注册+exit / 7 子命令 / 纯 Python AST / docs §132 / plan §10 / 恰好 14 道 / 无睡眠；
T02 fixtures 按最终 LF 磁盘字节摘要 + examples 自洽 + verify/list 全 current + 固定 --at 重建字节一致；
T03 create 真实左右源：两文档 / 两版本 / 两形态，ref label/kind/path/sha256/bytes/digest 与源字节一致；
T04 对齐 rows：equal/changed/added/removed 四类齐全、左右行号严格递增且覆盖全部源行、counts/row_count 正确、highlight 文本 label/mark/kind 固定表不只靠色；
T05 窗口化只读双列：offset/limit 与全量 --all，同一绝对 row index，左右两列同步切片，has_prev/has_next；
T06 越界/非法参数拒（offset/limit/ratio/to-row/ROW/side/expect-digest/--all 同用/空视图）；
T07 scroll --to-row/--offset/--ratio：左右 anchors 同 row、同行号来源、同 percent；首尾边界与四舍五入；缺失侧 present=false；
T08 jump 各 side：真实 source path/pointer(/lines/N)/line/quote/source_digest/ref_digest/quote_digest；added 无 left、removed 无 right → 005；
T09 只读零写：show/view/scroll/jump/verify/list 前后整树字节一致、不建目录、无 temp/undefined；缺 root 不创建；
T10 tamper：rows/left/right/highlight/op/index/counts/row_count/refs/source/id/by/created_at/digest/多字段/缺字段 → invalid 003，重签后语义/重算不符仍 003，show/view/scroll/jump/verify 全 fail-closed；
T11 stale：源改/删/同长改 → source_changed/source_missing，verify/show/view/scroll/jump 004，list 标 stale，其余视图仍 current；--expect-digest 不符 004；
T12 create 幂等/冲突/零写/源路径逃逸/BOM/NUL/非 UTF-8/目录/缺 root/同源全 equal；
T13 真实 CLI 子进程：--json 单行信封、人类输出含标签/符号/两列、--root 位置、错误信封 code/fix/exit；
T14 性能 + LF/无 BOM hygiene + 无临时残留 + V7-64/66/67/68/69 回归子命令仍在。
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
from nf_app import side_by_side as sb  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "side_by_side"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "side_by_side"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-70_SIDE_BY_SIDE_COMPARE_VIEW_TOP_BENCHMARK.md"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
MODULE = CLI_DIR / "nf_app" / "side_by_side.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "side_by_side_cmd.py"
CLI_FILE = CLI_DIR / "nf_app" / "cli.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SPECS = {s["key"]: s for s in EX["specs"]}
VIEWS = {v["key"]: v for v in EX["views"]}
CODES = {c["code"]: c for c in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
SBS_CODES = ["NF-SBS-%03d" % i for i in range(1, 6)]
SBS_EXITS = {"NF-SBS-001": 1, "NF-SBS-002": 2, "NF-SBS-003": 3, "NF-SBS-004": 3, "NF-SBS-005": 1}
SUBS = ["create", "show", "view", "scroll", "jump", "verify", "list"]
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
    base = ["side-by-side"] if human else ["--json", "side-by-side"]
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == SBS_EXITS[code], (code, env, res.stderr[:800])
    assert env["error"]["code"] == code, env["error"]
    return env


def _raises(code: str, fn) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.exit == SBS_EXITS[code]
    return ei.value


def _v(key: str) -> Draft202012Validator:
    v = VALIDATORS.get(key)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / sb.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: [str(x) for x in e.absolute_path])
    assert not errs, (key, [(list(map(str, e.absolute_path)), e.message[:240]) for e in errs[:5]])


def _snap(root: Path) -> dict:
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


def _fresh_root(tmp_path: Path, name: str = "root", *, keep_views: bool = False) -> Path:
    root = tmp_path / name
    shutil.copytree(ROOT_FX, root)
    views = root / sb.VIEWS_REL
    if not keep_views and views.exists():
        shutil.rmtree(views)
    return root


def _dump(doc: dict) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _doc(key: str) -> dict:
    v = VIEWS[key]
    return loads_strict((ROOT_FX / v["view_path"]).read_bytes())


def _resign(doc: dict) -> None:
    doc["view_digest"] = digest({k: v for k, v in doc.items() if k != "view_digest"})


# --------------------------------------------------------------------------- T01
def test_t01_schema_codes_cli_docs_ast_count() -> None:
    assert len(sb.SCHEMA_FILES) == 8
    for key, name in sb.SCHEMA_FILES.items():
        assert name == "nf-side-by-side-%s.schema.json" % ("view" if key == "view" else key)
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert schema["required"]
    view_schema = json.loads((SCHEMA_ROOT / sb.SCHEMA_FILES["view"]).read_text(encoding="utf-8"))
    assert set(view_schema["required"]) == {"schema", "id", "version", "created_at", "by", "left_ref", "right_ref", "rows", "counts", "row_count", "view_digest"}
    assert set(view_schema["$defs"]["ref"]["required"]) == {"label", "kind", "path", "sha256", "bytes", "digest"}
    assert view_schema["$defs"]["ref"]["additionalProperties"] is False
    assert view_schema["$defs"]["highlight"]["properties"]["label"]["enum"] == ["相同", "改动", "新增", "删除"]
    assert view_schema["$defs"]["highlight"]["properties"]["mark"]["enum"] == ["=", "~", "+", "-"]
    for code in SBS_CODES:
        assert code in CODES, code
        assert CODES[code]["severity"] == "error" and CODES[code]["exit"] == SBS_EXITS[code]
        assert CODES[code]["message"] and CODES[code]["fix"]
    parser = nf_cli.build_parser()
    main_sub = parser._subparsers._group_actions[0].choices
    assert "side-by-side" in main_sub
    sbp = main_sub["side-by-side"]
    leaf_choices = sbp._subparsers._group_actions[0].choices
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
    assert "## 132. `nf side-by-side`" in cli_text
    assert "nf-side-by-side-view/1" in cli_text and "nf-side-by-side-window/1" in cli_text and "nf-side-by-side-jump/1" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-70" in plan_text
    test_src = TEST_FILE.read_text(encoding="utf-8")
    tree = ast.parse(test_src)
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    assert ("sle" + "ep(") not in test_src
    assert ("time" + "out=300") not in test_src


# --------------------------------------------------------------------------- T02
def test_t02_fixtures_digests_verify_list_and_reconstruction(tmp_path: Path) -> None:
    assert EX["schema"] == "nf-side-by-side-examples/1"
    assert [v["key"] for v in EX["views"]] == ["docs", "versions", "forms"]
    assert {s["left_kind"] for s in EX["specs"]} == {"doc", "version", "form"}
    assert {s["right_kind"] for s in EX["specs"]} == {"doc", "version", "form"}
    assert len(EX["files"]) == 9
    for rel, meta in EX["files"].items():
        raw = (ROOT_FX / rel).read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, rel
        raw.decode("utf-8")
        assert meta == {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}, rel
    for v in EX["views"]:
        raw = (ROOT_FX / v["view_path"]).read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw and raw.endswith(b"\n")
        rec = loads_strict(raw)
        _validate("view", rec)
        assert raw == canonical_bytes(rec) + b"\n"
        assert rec["id"] == v["id"] and rec["view_digest"] == v["view_digest"]
        assert rec["row_count"] == v["row_count"] and rec["counts"] == v["counts"]
        assert (ROOT_FX / v["view_path"]).name == v["id"] + ".json"
    rep = sb.verify(ROOT_FX)
    _validate("verify", rep)
    assert rep["state"] == "current" and rep["verified"] is True and rep["scope"] == "all"
    assert rep["counts"] == {"items": 3, "current": 3, "stale": 0, "invalid": 0}
    assert len({i["view_digest"] for i in rep["items"]}) == 3
    lst = sb.list_views(ROOT_FX)
    _validate("list", lst)
    assert lst["count"] == 3 and lst["counts"] == {"views": 3, "current": 3, "stale": 0, "invalid": 0}
    assert {e["id"] for e in lst["views"]} == {v["id"] for v in EX["views"]}
    # 固定 --at/--by 在干净 root 重建：id、view_digest、整份 canonical 字节与 fixture 完全一致
    root = _fresh_root(tmp_path)
    for spec in EX["specs"]:
        out = sb.create(
            root, spec["left"], spec["right"], left_kind=spec["left_kind"], right_kind=spec["right_kind"],
            left_label=spec["left_label"], right_label=spec["right_label"], by=EX["by"], at=spec["at"],
        )
        _validate("operation", out)
        v = VIEWS[spec["key"]]
        assert out["action"] == "created" and out["changed"] is True and out["written"] is True
        assert out["id"] == v["id"] and out["view_digest"] == v["view_digest"]
        assert out["view_path"] == v["view_path"]
        assert (root / v["view_path"]).read_bytes() == (ROOT_FX / v["view_path"]).read_bytes()
    assert sb.verify(root)["counts"] == {"items": 3, "current": 3, "stale": 0, "invalid": 0}


# --------------------------------------------------------------------------- T03
def test_t03_create_three_real_pairs_refs_and_record(tmp_path: Path) -> None:
    root = _fresh_root(tmp_path)
    for key, spec in SPECS.items():
        out = sb.create(
            root, spec["left"], spec["right"], left_kind=spec["left_kind"], right_kind=spec["right_kind"],
            left_label=spec["left_label"], right_label=spec["right_label"], by=EX["by"], at=spec["at"],
        )
        _validate("operation", out)
        rec = out["view"]
        _validate("view", rec)
        v = VIEWS[key]
        assert rec["id"] == v["id"] and out["view_path"] == "side-by-side-views/%s.json" % v["id"]
        assert rec["schema"] == "nf-side-by-side-view/1" and rec["version"] == 1
        assert rec["created_at"] == spec["at"] and rec["by"] == EX["by"] == "nf-side-by-side"
        assert set(rec) == {"schema", "id", "version", "created_at", "by", "left_ref", "right_ref", "rows", "counts", "row_count", "view_digest"}
        for side in ("left", "right"):
            ref = rec[side + "_ref"]
            assert set(ref) == {"label", "kind", "path", "sha256", "bytes", "digest"}
            assert ref["path"] == spec[side] and ref["kind"] == spec[side + "_kind"] and ref["label"] == spec[side + "_label"]
            raw = (root / ref["path"]).read_bytes()
            assert (root / ref["path"]).is_file(), "左/右必须是真实存在的源文件"
            assert ref["sha256"] == sha256_hex(raw) and ref["bytes"] == len(raw)
            assert ref["digest"] == digest({"schema": sb.REF_SCHEMA, "label": ref["label"], "kind": ref["kind"], "path": ref["path"], "sha256": ref["sha256"], "bytes": ref["bytes"]})
            assert "\n" in raw.decode("utf-8")
        assert rec["left_ref"]["path"] != rec["right_ref"]["path"]
        assert rec["left_ref"]["digest"] != rec["right_ref"]["digest"]
        assert rec["id"] == "sbs_" + digest({"schema": sb.ID_SCHEMA, "left_ref": rec["left_ref"]["digest"], "right_ref": rec["right_ref"]["digest"], "by": rec["by"], "created_at": rec["created_at"]})[:16]
        assert rec["view_digest"] == digest({k: vv for k, vv in rec.items() if k != "view_digest"})
        assert out["operation_digest"] == digest({k: vv for k, vv in out.items() if k != "operation_digest"})
        path = root / "side-by-side-views" / (rec["id"] + ".json")
        raw = path.read_bytes()
        assert raw.endswith(b"\n") and b"\r\n" not in raw and not raw.startswith(BOM)
        assert raw == canonical_bytes(rec) + b"\n"
        shown = _ok(_cli(root, "show", rec["id"]))
        _validate("show", shown)
        assert shown["verified"] is True and shown["state"] == "current" and shown["view"] == rec
        assert shown["show_digest"] == digest({k: vv for k, vv in shown.items() if k != "show_digest"})
    kinds = {(s["left_kind"], s["right_kind"]) for s in EX["specs"]}
    assert kinds == {("doc", "doc"), ("version", "version"), ("form", "form")}


# --------------------------------------------------------------------------- T04
def test_t04_rows_alignment_four_ops_counts_and_text_highlights() -> None:
    all_labels: set[str] = set()
    all_marks: set[str] = set()
    for key, v in VIEWS.items():
        rec = _doc(key)
        rows = rec["rows"]
        assert rec["row_count"] == len(rows) == v["row_count"]
        tally = {"equal": 0, "changed": 0, "added": 0, "removed": 0, "total": len(rows)}
        for i, row in enumerate(rows):
            assert row["index"] == i
            op = row["op"]
            tally[op] += 1
            assert row["highlight"] == sb.HIGHLIGHTS[op] == {"kind": op, "label": {"equal": "相同", "changed": "改动", "added": "新增", "removed": "删除"}[op], "mark": {"equal": "=", "changed": "~", "added": "+", "removed": "-"}[op]}
            hl = row["highlight"]
            assert isinstance(hl["label"], str) and hl["label"] and isinstance(hl["mark"], str) and hl["mark"] and hl["kind"] == op
            all_labels.add(hl["label"])
            all_marks.add(hl["mark"])
            assert ("left" in row) == (op in ("equal", "changed", "removed"))
            assert ("right" in row) == (op in ("equal", "changed", "added"))
            for side in ("left", "right"):
                if side in row:
                    cell = row[side]
                    assert set(cell) == {"line", "text"}
                    assert isinstance(cell["line"], int) and cell["line"] >= 1 and isinstance(cell["text"], str)
            if op == "equal":
                assert row["left"]["text"] == row["right"]["text"]
            if op == "changed":
                assert row["left"]["text"] != row["right"]["text"]
        assert rec["counts"] == tally == v["counts"]
        assert all(rec["counts"][o] >= 1 for o in ("equal", "changed", "added", "removed")), (key, rec["counts"])
        assert rec["counts"]["total"] == rec["row_count"] == rec["counts"]["equal"] + rec["counts"]["changed"] + rec["counts"]["added"] + rec["counts"]["removed"]
        # 行号在各自的源里严格递增，并且恰好覆盖全部源行（每个源行只出现一次）
        for side in ("left", "right"):
            src_lines = (ROOT_FX / rec[side + "_ref"]["path"]).read_text(encoding="utf-8").splitlines()
            cells = [r[side] for r in rows if side in r]
            lines = [c["line"] for c in cells]
            assert lines == sorted(set(lines)) and lines == list(range(1, len(src_lines) + 1)), (key, side)
            for c in cells:
                assert src_lines[c["line"] - 1] == c["text"]
        # 人类渲染：每个差异/相同行都有文字 label、符号、kind 与左右两列行号/文本，不只靠颜色
        shown = _ok(_cli(ROOT_FX, "show", v["id"]))
        human = shown["human"]
        for label in ("相同", "改动", "新增", "删除"):
            assert label in human
        for mark, label, kind in (("=", "相同", "equal"), ("~", "改动", "changed"), ("+", "新增", "added"), ("-", "删除", "removed")):
            assert "[%s] %s(%s)" % (mark, label, kind) in human
        for row in rows:
            if "left" in row:
                assert "L%d:" % row["left"]["line"] in human
            if "right" in row:
                assert "R%d:" % row["right"]["line"] in human
            assert "#%d [%s]" % (row["index"], row["highlight"]["mark"]) in human
        win = _ok(_cli(ROOT_FX, "view", v["id"], "--limit", "1"))
        _validate("window", win)
        assert win["legend"] == [sb.HIGHLIGHTS[o] for o in sb.OPS]
        assert len({(h["kind"], h["label"], h["mark"]) for h in win["legend"]}) == 4
        assert [h["kind"] for h in win["legend"]] == ["equal", "changed", "added", "removed"]
    assert all_labels == {"相同", "改动", "新增", "删除"}
    assert all_marks == {"=", "~", "+", "-"}


# --------------------------------------------------------------------------- T05
def test_t05_windowed_readonly_two_columns_and_all_rows() -> None:
    snap = _snap(ROOT_FX)
    for key, v in VIEWS.items():
        rec = _doc(key)
        total = rec["row_count"]
        full = sb.view(ROOT_FX, v["id"], all_rows=True)
        _validate("window", full)
        assert full["all"] is True and full["offset"] == 0 and full["limit"] == total
        assert full["total_rows"] == total and full["row_count"] == total
        assert full["rows"] == rec["rows"]
        assert [r["index"] for r in full["rows"]] == list(range(total))
        assert full["has_prev"] is False and full["has_next"] is False
        assert full["counts"] == rec["counts"] and full["view_digest"] == rec["view_digest"]
        # 缺省窗口 offset=0 limit=20
        default = sb.view(ROOT_FX, v["id"])
        _validate("window", default)
        assert default["offset"] == 0 and default["limit"] == 20 and default["all"] is False
        assert default["rows"] == rec["rows"][:20] and default["row_count"] == min(20, total)
        assert default["has_prev"] is False and default["has_next"] is (total > 20)
        # 同一窗口里左右两列共享同一批绝对 row index；与全量切片逐字段相同
        for off, lim in ((0, 1), (0, 5), (2, 5), (6, 3), (total - 3, 3), (total - 1, 1), (total - 5, 50)):
            w = sb.view(ROOT_FX, v["id"], offset=off, limit=lim)
            _validate("window", w)
            expect_idx = list(range(off, min(off + lim, total)))
            assert [r["index"] for r in w["rows"]] == expect_idx
            assert w["rows"] == rec["rows"][off:off + lim]
            assert w["row_count"] == len(expect_idx) and w["total_rows"] == total
            assert w["offset"] == off and w["limit"] == lim and w["all"] is False
            assert w["has_prev"] is (off > 0) and w["has_next"] is (off + lim < total)
            assert w["window_digest"] == digest({k: vv for k, vv in w.items() if k not in ("window_digest", "human")})
            assert w["left_ref"] == rec["left_ref"] and w["right_ref"] == rec["right_ref"]
            assert w["human"] == sb.render_window(w)
            for r in w["rows"]:
                assert r == rec["rows"][r["index"]]
                assert w["human"].count("#%d [%s]" % (r["index"], r["highlight"]["mark"])) == 1
            for r in w["rows"]:
                if "left" in r:
                    assert ("L%d:%s" % (r["left"]["line"], sb._text_preview(r["left"]["text"]))) in w["human"]
                if "right" in r:
                    assert ("R%d:%s" % (r["right"]["line"], sb._text_preview(r["right"]["text"]))) in w["human"]
        # CLI 同参等价
        cli_w = _ok(_cli(ROOT_FX, "view", v["id"], "--offset", "2", "--limit", "5"))
        _validate("window", cli_w)
        assert cli_w["rows"] == rec["rows"][2:7] and [r["index"] for r in cli_w["rows"]] == [2, 3, 4, 5, 6]
        cli_all = _ok(_cli(ROOT_FX, "view", v["id"], "--all"))
        assert cli_all["rows"] == rec["rows"] and cli_all["all"] is True
    assert _snap(ROOT_FX) == snap


# --------------------------------------------------------------------------- T06
def test_t06_out_of_bounds_and_invalid_window_scroll_args_rejected(tmp_path: Path) -> None:
    snap = _snap(ROOT_FX)
    vid = VIEWS["docs"]["id"]
    total = VIEWS["docs"]["row_count"]
    bad_cases = [
        ("view", vid, "--offset", str(total)),
        ("view", vid, "--offset", "-1"),
        ("view", vid, "--offset", "abc"),
        ("view", vid, "--limit", "0"),
        ("view", vid, "--limit", "501"),
        ("view", vid, "--limit", "-3"),
        ("view", vid, "--limit", "1.5"),
        ("view", vid, "--all", "--limit", "2"),
        ("view", vid, "--all", "--offset", "1"),
        ("view", "not-an-id"),
        ("view", "../outside.json"),
        ("scroll", vid),
        ("scroll", vid, "--to-row", str(total)),
        ("scroll", vid, "--to-row", "-1"),
        ("scroll", vid, "--to-row", "x"),
        ("scroll", vid, "--offset", str(total)),
        ("scroll", vid, "--ratio", "1.1"),
        ("scroll", vid, "--ratio", "-0.1"),
        ("scroll", vid, "--ratio", "abc"),
        ("scroll", vid, "--ratio", "0.1234567"),
        ("scroll", vid, "--ratio", "1e-1"),
        ("scroll", vid, "--to-row", "1", "--ratio", "0.5"),
        ("scroll", vid, "--to-row", "1", "--offset", "1"),
        ("jump", vid, str(total), "--side", "left"),
        ("jump", vid, "-1", "--side", "left"),
        ("jump", vid, "abc", "--side", "left"),
        ("verify", "--expect-digest", "0" * 64),
        ("verify", vid, "--expect-digest", "zz"),
        ("show", vid, "--expect-digest", "ABC"),
    ]
    for case in bad_cases:
        _err(_cli(ROOT_FX, *case), "NF-SBS-001")
    _raises("NF-SBS-001", lambda: sb.jump(ROOT_FX, vid, 0, "middle"))
    _raises("NF-SBS-001", lambda: sb.jump(ROOT_FX, vid, True, "left"))
    _raises("NF-SBS-001", lambda: sb.view(ROOT_FX, vid, offset=True))
    _raises("NF-SBS-001", lambda: sb.view(ROOT_FX, vid, limit=1.0))
    assert _snap(ROOT_FX) == snap, "非法参数必须零写"
    # 空视图边界：offset 只允许 0；scroll 无行可滚 → 001；--all 返回空行窗口
    root = _fresh_root(tmp_path)
    (root / "sources" / "empty-left.md").write_bytes(b"")
    (root / "sources" / "empty-right.md").write_bytes(b"")
    out = sb.create(root, "sources/empty-left.md", "sources/empty-right.md", left_label="空左", right_label="空右", at="2026-12-19T12:30:00Z")
    empty_id = out["id"]
    assert out["row_count"] == 0 and out["counts"] == {"equal": 0, "changed": 0, "added": 0, "removed": 0, "total": 0}
    w = sb.view(root, empty_id)
    _validate("window", w)
    assert w["rows"] == [] and w["row_count"] == 0 and w["offset"] == 0 and w["limit"] == 20 and w["has_prev"] is False and w["has_next"] is False
    wa = sb.view(root, empty_id, all_rows=True)
    _validate("window", wa)
    assert wa["rows"] == [] and wa["limit"] == 0 and wa["all"] is True
    assert "窗口无行" in w["human"]
    _err(_cli(root, "view", empty_id, "--offset", "1"), "NF-SBS-001")
    _err(_cli(root, "view", empty_id, "--offset", "-1"), "NF-SBS-001")
    _err(_cli(root, "scroll", empty_id, "--to-row", "0"), "NF-SBS-001")
    _err(_cli(root, "scroll", empty_id, "--ratio", "0"), "NF-SBS-001")
    _err(_cli(root, "jump", empty_id, "0", "--side", "left"), "NF-SBS-001")
    assert sb.verify(root, empty_id)["state"] == "current"


# --------------------------------------------------------------------------- T07
def test_t07_scroll_sync_anchors_rows_lines_percent_and_boundaries() -> None:
    snap = _snap(ROOT_FX)
    for key, v in VIEWS.items():
        rec = _doc(key)
        vid = v["id"]
        total = rec["row_count"]
        prev_percent = -1
        for r in range(total):
            sc = sb.scroll(ROOT_FX, vid, to_row=r)
            _validate("scroll", sc)
            assert sc["mode"] == "to-row" and sc["requested"] == {"mode": "to-row", "to_row": r}
            assert sc["row_index"] == r and sc["row_count"] == total
            assert sc["row"] == rec["rows"][r]
            assert sc["same_row"] is True
            la, ra = sc["left_anchor"], sc["right_anchor"]
            assert la["row"] == ra["row"] == r and la["row_count"] == ra["row_count"] == total
            assert la["percent"] == ra["percent"] == sc["percent"]
            assert la["side"] == "left" and ra["side"] == "right"
            assert la["label"] == rec["left_ref"]["label"] and ra["label"] == rec["right_ref"]["label"]
            expect_percent = 100 if total == 1 else (r * 200 + (total - 1)) // (2 * (total - 1))
            assert sc["percent"] == expect_percent
            assert sc["percent"] >= prev_percent
            prev_percent = sc["percent"]
            assert sc["at_top"] is (r == 0) and sc["at_bottom"] is (r == total - 1)
            for side, anchor in (("left", la), ("right", ra)):
                cell = rec["rows"][r].get(side)
                assert anchor["present"] is (cell is not None)
                if cell is not None:
                    assert anchor["line"] == cell["line"] and anchor["text"] == cell["text"]
                    assert anchor["pointer"] == "/lines/%d" % cell["line"]
                    srclines = (ROOT_FX / rec[side + "_ref"]["path"]).read_text(encoding="utf-8").splitlines()
                    assert srclines[anchor["line"] - 1] == anchor["text"] == cell["text"]
                else:
                    assert anchor["line"] is None and anchor["pointer"] is None and anchor["text"] is None
            assert sc["scroll_digest"] == digest({k: vv for k, vv in sc.items() if k not in ("scroll_digest", "human")})
            assert sc["human"] == sb.render_scroll(sc)
        # --offset 与 --to-row 结果一致（仅 mode/requested/digest 字段不同）
        for r in (0, total // 2, total - 1):
            a = sb.scroll(ROOT_FX, vid, to_row=r)
            b = sb.scroll(ROOT_FX, vid, offset=r)
            _validate("scroll", b)
            assert b["mode"] == "offset" and b["requested"] == {"mode": "offset", "offset": r}
            for field in ("row_index", "row_count", "percent", "row", "left_anchor", "right_anchor", "same_row", "at_top", "at_bottom"):
                assert a[field] == b[field], field
            c = _ok(_cli(ROOT_FX, "scroll", vid, "--offset", str(r)))
            assert c["row_index"] == r and c["left_anchor"] == a["left_anchor"]
        # --ratio：0→首行，1→末行，四舍五入到最近行
        for ratio_text, expect_row in (("0", 0), ("0.0", 0), ("1", total - 1), ("1.0", total - 1), ("0.5", (total - 1 + 1) // 2), ("0.25", (total - 1) // 4)):
            from fractions import Fraction
            frac = Fraction(ratio_text)
            expect_row = (frac.numerator * (total - 1) * 2 + frac.denominator) // (2 * frac.denominator)
            sc = sb.scroll(ROOT_FX, vid, ratio=ratio_text)
            _validate("scroll", sc)
            assert sc["mode"] == "ratio" and sc["row_index"] == expect_row
            assert sc["left_anchor"]["row"] == sc["right_anchor"]["row"] == expect_row
            assert sc["left_anchor"]["percent"] == sc["right_anchor"]["percent"] == sc["percent"]
            assert sc["at_top"] is (expect_row == 0) and sc["at_bottom"] is (expect_row == total - 1)
            assert sc["requested"]["mode"] == "ratio" and isinstance(sc["requested"]["ratio"], str)
        top = sb.scroll(ROOT_FX, vid, ratio="0")
        bottom = sb.scroll(ROOT_FX, vid, ratio="1")
        assert top["at_top"] is True and top["row_index"] == 0 and top["percent"] == 0
        assert bottom["at_bottom"] is True and bottom["row_index"] == total - 1 and bottom["percent"] == 100
        assert sb.scroll(ROOT_FX, vid, ratio="0.50")["requested"]["ratio"] == "0.5"
        assert sb.scroll(ROOT_FX, vid, ratio="1.0")["requested"]["ratio"] == "1"
        # 缺失侧：added 行左 anchor 缺失（仍同 row/percent）；removed 行右 anchor 缺失
        added = next(r for r in rec["rows"] if r["op"] == "added")
        sc = sb.scroll(ROOT_FX, vid, to_row=added["index"])
        assert sc["left_anchor"]["row"] == sc["right_anchor"]["row"] == added["index"]
        assert sc["left_anchor"]["present"] is False and sc["left_anchor"]["line"] is None and sc["right_anchor"]["present"] is True
        assert sc["left_anchor"]["percent"] == sc["right_anchor"]["percent"] == sc["percent"]
        removed = next(r for r in rec["rows"] if r["op"] == "removed")
        sc = sb.scroll(ROOT_FX, vid, to_row=removed["index"])
        assert sc["right_anchor"]["present"] is False and sc["right_anchor"]["line"] is None and sc["left_anchor"]["present"] is True
        assert sc["left_anchor"]["row"] == sc["right_anchor"]["row"] == removed["index"]
    assert _snap(ROOT_FX) == snap


# --------------------------------------------------------------------------- T08
def test_t08_jump_each_side_to_real_source_pointer_quote_digest_and_missing_side() -> None:
    snap = _snap(ROOT_FX)
    for key, v in VIEWS.items():
        rec = _doc(key)
        vid = v["id"]
        for i, row in enumerate(rec["rows"]):
            for side in ("left", "right"):
                other = "right" if side == "left" else "left"
                if side not in row:
                    assert row["op"] in ("added", "removed")
                    err = _raises("NF-SBS-005", lambda: sb.jump(ROOT_FX, vid, i, side))
                    assert "无源块" in err.message and side in err.message
                    env = _err(_cli(ROOT_FX, "jump", vid, str(i), "--side", side), "NF-SBS-005")
                    assert env["ok"] is False and env["exit"] == 1
                    continue
                j = sb.jump(ROOT_FX, vid, i, side)
                _validate("jump", j)
                cell = row[side]
                ref = rec[side + "_ref"]
                raw = (ROOT_FX / ref["path"]).read_bytes()
                src_lines = raw.decode("utf-8").splitlines()
                assert j["schema"] == "nf-side-by-side-jump/1"
                assert j["view_id"] == vid and j["view_digest"] == rec["view_digest"]
                assert j["row_index"] == i and j["op"] == row["op"] and j["side"] == side
                assert j["source"] == ref
                assert j["path"] == ref["path"] == v[side]
                assert j["pointer"] == "/lines/%d" % cell["line"] and j["line"] == cell["line"]
                assert j["quote"] == cell["text"] == src_lines[cell["line"] - 1]
                assert j["quote_digest"] == digest(j["quote"]) == digest(cell["text"])
                assert j["digest"] == j["source_digest"] == ref["sha256"] == sha256_hex(raw)
                assert j["ref_digest"] == ref["digest"]
                assert j["located"] == {"path": j["path"], "pointer": j["pointer"], "line": j["line"], "quote": j["quote"]}
                assert j["source_status"] == "ok" and j["state"] == "current" and j["verified"] is True
                assert j["jump_digest"] == digest({k: vv for k, vv in j.items() if k not in ("jump_digest", "human")})
                assert j["human"] == sb._human_jump(j)
                assert j["path"] in j["human"] and j["pointer"] in j["human"]
                # CLI 同参等价（抽查两侧首个可跳行）
                if i == 0:
                    cj = _ok(_cli(ROOT_FX, "jump", vid, str(i), "--side", side))
                    _validate("jump", cj)
                    assert cj == j
        # 明确覆盖 added 行（right 可跳、left 缺）与 removed 行（left 可跳、right 缺）
        added = next(r for r in rec["rows"] if r["op"] == "added")
        ar = sb.jump(ROOT_FX, vid, added["index"], "right")
        assert ar["line"] == added["right"]["line"] == ar["line"] and ar["quote"] == added["right"]["text"]
        _raises("NF-SBS-005", lambda: sb.jump(ROOT_FX, vid, added["index"], "left"))
        removed = next(r for r in rec["rows"] if r["op"] == "removed")
        rm = sb.jump(ROOT_FX, vid, removed["index"], "left")
        assert rm["line"] == removed["left"]["line"] and rm["quote"] == removed["left"]["text"]
        _raises("NF-SBS-005", lambda: sb.jump(ROOT_FX, vid, removed["index"], "right"))
    assert _snap(ROOT_FX) == snap


# --------------------------------------------------------------------------- T09
def test_t09_readonly_zero_write_missing_root_no_create_no_temp(tmp_path: Path) -> None:
    before = _snap(ROOT_FX)
    ids = [v["id"] for v in EX["views"]]
    for vid in ids:
        _ok(_cli(ROOT_FX, "show", vid))
        _ok(_cli(ROOT_FX, "view", vid, "--offset", "1", "--limit", "3"))
        _ok(_cli(ROOT_FX, "view", vid))
        _ok(_cli(ROOT_FX, "scroll", vid, "--ratio", "0.5"))
        _ok(_cli(ROOT_FX, "scroll", vid, "--to-row", "0"))
        _ok(_cli(ROOT_FX, "jump", vid, "0", "--side", "left"))
        _ok(_cli(ROOT_FX, "verify", vid))
        _ok(_cli(ROOT_FX, "verify", vid, "--expect-digest", VIEWS[["docs", "versions", "forms"][ids.index(vid)]]["view_digest"]))
    _ok(_cli(ROOT_FX, "verify"))
    _ok(_cli(ROOT_FX, "list"))
    assert _snap(ROOT_FX) == before, "只读命令不得修改任何源/视图/目录"
    for p in ROOT_FX.rglob("*"):
        assert ".tmp." not in p.name and not p.name.startswith("undefined")
        assert p.name not in ("temp", "tmp", "temp.json", "undefined.json")
    # 缺失 root：list / verify 返回空清单 exit0，不创建目录；show 002 也不创建
    missing = tmp_path / "missing-root"
    assert not missing.exists()
    lst = _ok(_cli(missing, "list"))
    _validate("list", lst)
    assert lst["count"] == 0 and lst["counts"] == {"views": 0, "current": 0, "stale": 0, "invalid": 0}
    rep = _ok(_cli(missing, "verify"))
    _validate("verify", rep)
    assert rep["scope"] == "all" and rep["verified"] is True and rep["state"] == "current" and rep["counts"]["items"] == 0
    _err(_cli(missing, "show", "sbs_0000000000000000"), "NF-SBS-002")
    _err(_cli(missing, "verify", "sbs_0000000000000000"), "NF-SBS-002")
    _err(_cli(missing, "view", "sbs_0000000000000000"), "NF-SBS-002")
    assert not missing.exists(), "读命令不得创建缺失 root"
    # 同根目录里没有多余临时文件
    assert not any(p.name.startswith(".tmp") or ".tmp." in p.name for p in ROOT_FX.rglob("*"))


# --------------------------------------------------------------------------- T10
def test_t10_tamper_every_field_invalid_003_and_resigned_still_invalid(tmp_path: Path) -> None:
    root = _fresh_root(tmp_path, keep_views=True)
    v = VIEWS["docs"]
    vid = v["id"]
    path = root / v["view_path"]
    orig = _doc("docs")
    orig_bytes = path.read_bytes()
    changed_i = next(r["index"] for r in orig["rows"] if r["op"] == "changed")
    def mutation_rows_left_text(d):
        d["rows"][changed_i]["left"]["text"] = d["rows"][changed_i]["left"]["text"] + "!"
    def mutation_rows_right_text(d):
        d["rows"][changed_i]["right"]["text"] = d["rows"][changed_i]["right"]["text"] + "!"
    def mutation_highlight_label(d):
        d["rows"][changed_i]["highlight"]["label"] = "新增"
    def mutation_highlight_mark(d):
        d["rows"][changed_i]["highlight"]["mark"] = "+"
    def mutation_highlight_kind(d):
        d["rows"][changed_i]["highlight"]["kind"] = "added"
    def mutation_equal_row_text(d):
        d["rows"][0]["right"]["text"] = "被改的标题"
    def mutation_row_op(d):
        d["rows"][changed_i]["op"] = "equal"
    def mutation_rows_delete(d):
        d["rows"].pop(changed_i)
    def mutation_row_index(d):
        d["rows"][0]["index"] = 99
    def mutation_cell_line(d):
        d["rows"][changed_i]["left"]["line"] = 1
    def mutation_extra_row_field(d):
        d["rows"][changed_i]["injected"] = True
    mutations = [
        ("rows.left.text", mutation_rows_left_text),
        ("rows.right.text", mutation_rows_right_text),
        ("rows.highlight.label", mutation_highlight_label),
        ("rows.highlight.mark", mutation_highlight_mark),
        ("rows.highlight.kind", mutation_highlight_kind),
        ("rows.equal.right.text", mutation_equal_row_text),
        ("rows.op", mutation_row_op),
        ("rows.delete", mutation_rows_delete),
        ("rows.index", mutation_row_index),
        ("rows.cell.line", mutation_cell_line),
        ("rows.extra_field", mutation_extra_row_field),
        ("left_ref.label", lambda d: d["left_ref"].__setitem__("label", "假标签")),
        ("left_ref.kind", lambda d: d["left_ref"].__setitem__("kind", "form")),
        ("left_ref.path", lambda d: d["left_ref"].__setitem__("path", d["right_ref"]["path"])),
        ("left_ref.sha256", lambda d: d["left_ref"].__setitem__("sha256", "0" * 64)),
        ("left_ref.bytes", lambda d: d["left_ref"].__setitem__("bytes", d["left_ref"]["bytes"] + 1)),
        ("left_ref.digest", lambda d: d["left_ref"].__setitem__("digest", "f" * 64)),
        ("right_ref.label", lambda d: d["right_ref"].__setitem__("label", "假标签")),
        ("right_ref.kind", lambda d: d["right_ref"].__setitem__("kind", "version")),
        ("right_ref.path", lambda d: d["right_ref"].__setitem__("path", d["left_ref"]["path"])),
        ("right_ref.sha256", lambda d: d["right_ref"].__setitem__("sha256", "f" * 64)),
        ("right_ref.bytes", lambda d: d["right_ref"].__setitem__("bytes", 0)),
        ("right_ref.digest", lambda d: d["right_ref"].__setitem__("digest", "0" * 64)),
        ("counts.equal", lambda d: d["counts"].__setitem__("equal", d["counts"]["equal"] + 1)),
        ("counts.added", lambda d: d["counts"].__setitem__("added", 0)),
        ("counts.total", lambda d: d["counts"].__setitem__("total", 99)),
        ("row_count", lambda d: d.__setitem__("row_count", d["row_count"] + 1)),
        ("view_digest", lambda d: d.__setitem__("view_digest", "0" * 64)),
        ("id", lambda d: d.__setitem__("id", "sbs_0000000000000000")),
        ("by", lambda d: d.__setitem__("by", "someone-else")),
        ("created_at", lambda d: d.__setitem__("created_at", "2026-12-20T00:00:00Z")),
        ("schema", lambda d: d.__setitem__("schema", "nf-side-by-side-view/2")),
        ("extra_top_field", lambda d: d.__setitem__("injected", True)),
        ("missing_rows", lambda d: d.pop("rows")),
        ("missing_left_ref", lambda d: d.pop("left_ref")),
    ]
    for name, mutate in mutations:
        doc = copy.deepcopy(orig)
        mutate(doc)
        path.write_bytes(_dump(doc))
        rep = sb.verify(root, vid)
        _validate("verify", rep)
        assert rep["state"] == "invalid", (name, rep["items"][0]["issues"][:3])
        assert rep["verified"] is False and rep["items"][0]["valid"] is False
        assert rep["counts"] == {"items": 1, "current": 0, "stale": 0, "invalid": 1}, name
        env = _err(_cli(root, "verify", vid), "NF-SBS-003")
        assert env["result"]["state"] == "invalid", name
        _err(_cli(root, "show", vid), "NF-SBS-003")
        _err(_cli(root, "view", vid), "NF-SBS-003")
        _err(_cli(root, "scroll", vid, "--to-row", "0"), "NF-SBS-003")
        _err(_cli(root, "jump", vid, "0", "--side", "left"), "NF-SBS-003")
        lst = sb.list_views(root)
        entry = next(x for x in lst["views"] if x["view_path"] == v["view_path"])
        assert lst["counts"]["invalid"] == 1 and entry["state"] == "invalid", name
        # 未篡改的另外两个视图仍 current
        others = [sb.verify(root, VIEWS[k]["id"])["state"] for k in ("versions", "forms")]
        assert others == ["current", "current"], name
    # 重签 view_digest 后仍被语义/重算抓住（不是只比摘要）
    resigned = []
    d = copy.deepcopy(orig)
    d["rows"][changed_i]["left"]["text"] += " resigned"
    _resign(d)
    resigned.append(("resigned.left.text", d))
    d = copy.deepcopy(orig)
    d["rows"][changed_i]["highlight"] = {"kind": "added", "label": "新增", "mark": "+"}
    _resign(d)
    resigned.append(("resigned.highlight", d))
    d = copy.deepcopy(orig)
    d["counts"]["changed"] += 1
    _resign(d)
    resigned.append(("resigned.counts", d))
    d = copy.deepcopy(orig)
    d["id"] = "sbs_0000000000000000"
    _resign(d)
    resigned.append(("resigned.id", d))
    d = copy.deepcopy(orig)
    d["left_ref"]["sha256"] = "0" * 64
    _resign(d)
    resigned.append(("resigned.left_ref.sha256", d))
    for name, doc in resigned:
        path.write_bytes(_dump(doc))
        rep = sb.verify(root, vid)
        _validate("verify", rep)
        assert rep["state"] == "invalid", (name, rep["items"][0]["issues"][:5])
        codes = {i["code"] for i in rep["items"][0]["issues"]}
        if name == "resigned.highlight":
            assert "highlight_mismatch" in codes and "view_recompute_mismatch" in codes
        if name == "resigned.left.text":
            assert "view_recompute_mismatch" in codes
        if name == "resigned.counts":
            assert "counts_mismatch" in codes
        if name == "resigned.id":
            assert "view_id_mismatch" in codes or "view_filename_mismatch" in codes
        if name == "resigned.left_ref.sha256":
            assert "ref_digest_mismatch" in codes
        _err(_cli(root, "view", vid), "NF-SBS-003")
    # 还原原始字节 → current
    path.write_bytes(orig_bytes)
    assert sb.verify(root, vid)["state"] == "current"


# --------------------------------------------------------------------------- T11
def test_t11_stale_source_changed_deleted_missing_and_expect_digest(tmp_path: Path) -> None:
    root = _fresh_root(tmp_path, keep_views=True)
    v = VIEWS["docs"]
    vid = v["id"]
    lpath = root / v["left"]
    rpath = root / v["right"]
    orig_l, orig_r = lpath.read_bytes(), rpath.read_bytes()
    def issue_codes(rep):
        return {i["code"] for it in rep["items"] for i in it["issues"]}
    # 改写左源 → stale source_changed
    lpath.write_bytes(orig_l + "追加一行：源已变化\n".encode("utf-8"))
    rep = sb.verify(root, vid)
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["verified"] is False
    assert "source_changed" in issue_codes(rep)
    assert all(i["kind"] == "stale" for it in rep["items"] for i in it["issues"])
    assert rep["items"][0]["valid"] is True and rep["counts"] == {"items": 1, "current": 0, "stale": 1, "invalid": 0}
    env = _err(_cli(root, "verify", vid), "NF-SBS-004")
    assert env["result"]["state"] == "stale"
    _err(_cli(root, "show", vid), "NF-SBS-004")
    _err(_cli(root, "view", vid, "--limit", "3"), "NF-SBS-004")
    _err(_cli(root, "scroll", vid, "--to-row", "0"), "NF-SBS-004")
    _err(_cli(root, "jump", vid, "0", "--side", "left"), "NF-SBS-004")
    _err(_cli(root, "jump", vid, "0", "--side", "right"), "NF-SBS-004")
    _err(_cli(root, "verify"), "NF-SBS-004")
    assert sb.verify(root, VIEWS["versions"]["id"])["state"] == "current"
    assert sb.verify(root, VIEWS["forms"]["id"])["state"] == "current"
    lst = sb.list_views(root)
    _validate("list", lst)
    assert lst["counts"] == {"views": 3, "current": 2, "stale": 1, "invalid": 0}
    stale_entry = next(e for e in lst["views"] if e["id"] == vid)
    assert stale_entry["state"] == "stale" and stale_entry["valid"] is True and "source_changed" in stale_entry["issue_codes"]
    # 还原 → current；删除右源 → stale source_missing
    lpath.write_bytes(orig_l)
    assert sb.verify(root, vid)["state"] == "current"
    rpath.unlink()
    rep = sb.verify(root, vid)
    _validate("verify", rep)
    assert rep["state"] == "stale" and "source_missing" in issue_codes(rep)
    _err(_cli(root, "jump", vid, "16", "--side", "left"), "NF-SBS-004")
    _err(_cli(root, "show", vid), "NF-SBS-004")
    _err(_cli(root, "verify", vid), "NF-SBS-004")
    rpath.write_bytes(orig_r)
    assert sb.verify(root, vid)["state"] == "current"
    # 同长度改一个字节（sha256 变、bytes 不变）仍 stale
    lpath.write_bytes(b"@" + orig_l[1:])
    rep = sb.verify(root, vid)
    assert len(lpath.read_bytes()) == len(orig_l) and rep["state"] == "stale" and "source_changed" in issue_codes(rep)
    lpath.write_bytes(orig_l)
    # 右源改 → source_changed
    rpath.write_bytes(orig_r + b"extra\n")
    rep = sb.verify(root, vid)
    assert rep["state"] == "stale" and "source_changed" in issue_codes(rep)
    rpath.write_bytes(orig_r)
    # --expect-digest 不符 → stale 004；正确 → current；格式错 → 001
    good = v["view_digest"]
    bad = "0" * 64
    assert good != bad
    okrep = sb.verify(root, vid, expect_digest=good)
    _validate("verify", okrep)
    assert okrep["state"] == "current" and okrep["verified"] is True
    rep = sb.verify(root, vid, expect_digest=bad)
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["verified"] is False and "expected_digest_mismatch" in issue_codes(rep)
    assert rep["items"][0]["valid"] is True
    _err(_cli(root, "verify", vid, "--expect-digest", bad), "NF-SBS-004")
    for case in (("show", vid, "--expect-digest", bad), ("view", vid, "--expect-digest", bad), ("scroll", vid, "--to-row", "1", "--expect-digest", bad), ("jump", vid, "0", "--side", "left", "--expect-digest", bad)):
        _err(_cli(root, *case), "NF-SBS-004")
    _ok(_cli(root, "show", vid, "--expect-digest", good))
    _ok(_cli(root, "verify", vid, "--expect-digest", good))
    _ok(_cli(root, "view", vid, "--limit", "2", "--expect-digest", good))
    _ok(_cli(root, "scroll", vid, "--to-row", "1", "--expect-digest", good))
    _ok(_cli(root, "jump", vid, "0", "--side", "left", "--expect-digest", good))
    _err(_cli(root, "verify", "--expect-digest", good), "NF-SBS-001")
    _err(_cli(root, "verify", vid, "--expect-digest", "ZZ"), "NF-SBS-001")
    _err(_cli(root, "show", vid, "--expect-digest", "0" * 63), "NF-SBS-001")


# --------------------------------------------------------------------------- T12
def test_t12_create_idempotent_conflict_errors_zero_write_and_path_safety(tmp_path: Path) -> None:
    root = _fresh_root(tmp_path)
    spec = SPECS["docs"]
    kwargs = dict(left_kind=spec["left_kind"], right_kind=spec["right_kind"], left_label=spec["left_label"], right_label=spec["right_label"], by=EX["by"], at=spec["at"])
    first = sb.create(root, spec["left"], spec["right"], **kwargs)
    _validate("operation", first)
    assert first["action"] == "created" and first["written"] is True and first["changed"] is True
    path = root / first["view_path"]
    raw0 = path.read_bytes()
    second = sb.create(root, spec["left"], spec["right"], **kwargs)
    _validate("operation", second)
    assert second["action"] == "already" and second["written"] is False and second["changed"] is False
    assert second["view"] == first["view"] and second["operation_digest"] == second_digest(second)
    assert path.read_bytes() == raw0, "already 幂等不得重写"
    # 既有同 id 文件被改成不同内容的合法记录 → NF-SBS-005 零写，不覆盖
    doc = loads_strict(raw0)
    doc["by"] = "tampered-owner"
    changed_bytes = _dump(doc)
    path.write_bytes(changed_bytes)
    _raises("NF-SBS-005", lambda: sb.create(root, spec["left"], spec["right"], **kwargs))
    assert path.read_bytes() == changed_bytes
    env = _err(_cli(root, "create", "--left", spec["left"], "--right", spec["right"], "--left-kind", spec["left_kind"], "--right-kind", spec["right_kind"], "--left-label", spec["left_label"], "--right-label", spec["right_label"], "--at", spec["at"], "--by", EX["by"]), "NF-SBS-005")
    assert path.read_bytes() == changed_bytes
    # 既有同 id 文件损坏 → 005 零写不覆盖
    path.write_bytes(b"{broken-json")
    _raises("NF-SBS-005", lambda: sb.create(root, spec["left"], spec["right"], **kwargs))
    assert path.read_bytes() == b"{broken-json"
    path.write_bytes(raw0)
    # 同源（左=右）：全部 equal，无 changed/added/removed
    same = sb.create(root, "sources/project-brief-draft.md", "sources/project-brief-draft.md", left_label="同文左", right_label="同文右", at="2026-12-19T12:40:00Z")
    _validate("operation", same)
    src_lines = (root / "sources/project-brief-draft.md").read_text(encoding="utf-8").splitlines()
    assert same["row_count"] == len(src_lines) == same["counts"]["equal"]
    assert same["counts"]["changed"] == same["counts"]["added"] == same["counts"]["removed"] == 0
    assert all(r["op"] == "equal" and r["highlight"] == sb.HIGHLIGHTS["equal"] and r["left"] == r["right"] for r in same["view"]["rows"])
    # 无效 create：参数/源路径/编码问题 → 001/002，且零写（视图目录不变）
    views_dir = root / sb.VIEWS_REL
    before = _snap(views_dir)
    def bad_create(*case, code="NF-SBS-001"):
        env2 = _err(_cli(root, "create", *case), code)
        assert _snap(views_dir) == before, ("零写", case, env2["error"])
        return env2
    lt, rt = spec["left"], spec["right"]
    bad_create("--left", "sources/nope.md", "--right", rt, code="NF-SBS-002")
    bad_create("--left", lt, "--right", "sources/nope.md", code="NF-SBS-002")
    bad_create("--left", "sources", "--right", rt, code="NF-SBS-002")
    for badpath in ("../outside.md", "/abs.md", "sources\\project-brief-draft.md", "sources/../sources/project-brief-draft.md", "./sources/project-brief-draft.md", "", "sources//project-brief-draft.md", "C:/Windows/win.ini", "sources/project-brief-draft.md\x00"):
        _raises("NF-SBS-001", lambda p=badpath: sb.create(root, p, rt))
        _raises("NF-SBS-001", lambda p=badpath: sb.create(root, lt, p))
    bad_create("--left", lt, "--right", rt, "--left-kind", "html")
    bad_create("--left", lt, "--right", rt, "--right-kind", "docx")
    bad_create("--left", lt, "--right", rt, "--left-label", "")
    bad_create("--left", lt, "--right", rt, "--left-label", "  x")
    bad_create("--left", lt, "--right", rt, "--right-label", "a" + chr(10) + "b")
    bad_create("--left", lt, "--right", rt, "--left-label", "字" * 81)
    bad_create("--left", lt, "--right", rt, "--at", "2026-13-40T00:00:00Z")
    bad_create("--left", lt, "--right", rt, "--at", "yesterday")
    bad_create("--left", lt, "--right", rt, "--by", "")
    bad_create("--left", lt, "--right", rt, "--by", " leading")
    bad_create("--left", lt, "--right", rt, "--by", "a" * 81)
    # 非法源文件内容：BOM / NUL / 非 UTF-8 → 001；缺失源 → 002
    (root / "sources" / "bom.md").write_bytes(BOM + b"# bom\n")
    (root / "sources" / "nul.md").write_bytes(b"a\x00b\n")
    (root / "sources" / "bad.md").write_bytes(b"\xff\xfe\x00bad")
    (root / "sources" / "adir").mkdir()
    for badname in ("sources/bom.md", "sources/nul.md", "sources/bad.md"):
        bad_create("--left", badname, "--right", rt)
        bad_create("--left", lt, "--right", badname)
    bad_create("--left", "sources/adir", "--right", rt, code="NF-SBS-002")
    # 缺 root 的 create 不创建 root
    missing = tmp_path / "missing-root"
    assert not missing.exists()
    _err(_cli(missing, "create", "--left", "a.md", "--right", "b.md"), "NF-SBS-002")
    assert not missing.exists()
    # 既有无 .tmp. 残留
    assert not any(".tmp." in p.name for p in root.rglob("*"))


def second_digest(doc: dict) -> str:
    return digest({k: vv for k, vv in doc.items() if k != "operation_digest"})


# --------------------------------------------------------------------------- T13
def test_t13_cli_subprocess_envelopes_human_output_root_positions_and_errors(tmp_path: Path) -> None:
    vid = VIEWS["docs"]["id"]
    # --json 子进程：单行信封 result 通过 closed schema
    r = run_cli("--json", "side-by-side", "list", "--root", str(ROOT_FX))
    env = r.envelope()
    assert env["ok"] is True and env["exit"] == 0
    _validate("list", env["result"])
    assert env["result"]["count"] == 3
    r = run_cli("--json", "side-by-side", "view", vid, "--root", str(ROOT_FX), "--offset", "2", "--limit", "3")
    env = r.envelope()
    _validate("window", env["result"])
    assert [row["index"] for row in env["result"]["rows"]] == [2, 3, 4]
    # --root 放在子命令前也可以
    r = run_cli("--json", "side-by-side", "--root", str(ROOT_FX), "scroll", vid, "--to-row", "3")
    env = r.envelope()
    _validate("scroll", env["result"])
    assert env["result"]["row_index"] == 3 and env["result"]["same_row"] is True
    r = run_cli("--json", "side-by-side", "jump", vid, "0", "--side", "right", "--root", str(ROOT_FX))
    env = r.envelope()
    _validate("jump", env["result"])
    assert env["result"]["source"]["kind"] == "doc" and env["result"]["source"]["path"] == SPECS["docs"]["right"]
    r = run_cli("--json", "side-by-side", "verify", vid, "--root", str(ROOT_FX))
    env = r.envelope()
    _validate("verify", env["result"])
    assert env["result"]["state"] == "current"
    r = run_cli("--json", "side-by-side", "show", vid, "--root", str(ROOT_FX))
    env = r.envelope()
    _validate("show", env["result"])
    # 人类输出：多行，含文本 label、符号、kind、左右行号/文本、图例、digest
    r = run_cli("side-by-side", "view", vid, "--offset", "0", "--limit", "20", "--root", str(ROOT_FX))
    assert r.returncode == 0 and r.stderr == ""
    text = r.stdout
    assert "\n" in text.strip()
    for token in ("改动", "新增", "删除", "相同", "[~] 改动(changed)", "[+] 新增(added)", "[-] 删除(removed)", "[=] 相同(equal)", "图例 legend:", "L4:", "R4:", "offset=0", "limit=20", "window_digest=", "view_digest="):
        assert token in text, token
    assert "改动(changed)" in text and "\x1b[" not in text, "高亮不靠 ANSI 颜色，文字标签必须可见"
    r = run_cli("side-by-side", "scroll", vid, "--to-row", "3", "--root", str(ROOT_FX))
    assert r.returncode == 0 and "mode=to-row" in r.stdout and "left_anchor:" in r.stdout and "right_anchor:" in r.stdout
    assert "row=3" in r.stdout and "percent=" in r.stdout and "same_row=true" in r.stdout
    r = run_cli("side-by-side", "jump", vid, "0", "--side", "left", "--root", str(ROOT_FX))
    assert r.returncode == 0 and "path=sources/project-brief-draft.md" in r.stdout and "pointer=/lines/1" in r.stdout and "quote_digest=" in r.stdout
    r = run_cli("side-by-side", "show", vid, "--root", str(ROOT_FX))
    assert r.returncode == 0 and "并排对比视图 " + vid in r.stdout and "show_digest=" in r.stdout and "改动(changed)" in r.stdout
    r = run_cli("side-by-side", "verify", vid, "--root", str(ROOT_FX))
    assert r.returncode == 0 and "current" in r.stdout and "verified=true" in r.stdout and "verify_digest=" in r.stdout
    r = run_cli("side-by-side", "list", "--root", str(ROOT_FX))
    assert r.returncode == 0 and "current=3" in r.stdout and "list_digest=" in r.stdout
    # 错误信封：code/fix/exit 清晰；越界 offset 1；坏 --side 由 argparse 统一 NF-E-003 exit2；human 错误写到 stderr
    r = run_cli("--json", "side-by-side", "view", vid, "--offset", "999", "--root", str(ROOT_FX))
    env = r.envelope()
    assert env["ok"] is False and env["exit"] == 1 and env["error"]["code"] == "NF-SBS-001" and env["error"]["fix"]
    r = run_cli("--json", "side-by-side", "jump", vid, "0", "--side", "middle", "--root", str(ROOT_FX))
    env = r.envelope()
    assert env["ok"] is False and env["exit"] == 2 and env["error"]["code"] == "NF-E-003"
    r = run_cli("side-by-side", "view", vid, "--limit", "0", "--root", str(ROOT_FX))
    assert r.returncode == 1 and "NF-SBS-001" in r.stderr and r.stdout == ""
    # 子进程 create → show 往返（真实写盘 + 新进程读回）
    root = _fresh_root(tmp_path, "cliroot")
    spec = SPECS["forms"]
    r = run_cli("--json", "side-by-side", "create", "--left", spec["left"], "--right", spec["right"], "--left-kind", spec["left_kind"], "--right-kind", spec["right_kind"], "--left-label", spec["left_label"], "--right-label", spec["right_label"], "--at", spec["at"], "--by", EX["by"], "--root", str(root))
    env = r.envelope()
    _validate("operation", env["result"])
    assert env["result"]["action"] == "created" and env["result"]["id"] == VIEWS["forms"]["id"]
    r2 = run_cli("--json", "side-by-side", "verify", VIEWS["forms"]["id"], "--root", str(root))
    env2 = r2.envelope()
    assert env2["ok"] is True and env2["result"]["state"] == "current"
    raw = (root / VIEWS["forms"]["view_path"]).read_bytes()
    assert b"\r\n" not in raw and not raw.startswith(BOM) and raw.endswith(b"\n")


# --------------------------------------------------------------------------- T14
def test_t14_perf_hygiene_no_temp_regression_subcommands(tmp_path: Path) -> None:
    # 性能：240 行级源 create + 60 次窗口 + 60 次同步滚动 + 10 次 jump + 6 次 verify 在宽松预算内
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf-root"
    (root / "big").mkdir(parents=True)
    left = ["第%03d行 公共内容 %d" % (i, i % 7) for i in range(240)]
    right = list(left)
    for i in range(0, 240, 10):
        right[i] = "第%03d行 改动内容 %d" % (i, i % 11)
    del right[63:66]
    right[120:120] = ["新增行 A", "新增行 B", "新增行 C"]
    (root / "big" / "left.md").write_bytes(("\n".join(left) + "\n").encode("utf-8"))
    (root / "big" / "right.md").write_bytes(("\n".join(right) + "\n").encode("utf-8"))
    t0 = time.perf_counter()
    out = sb.create(root, "big/left.md", "big/right.md", left_kind="version", right_kind="form", left_label="大左", right_label="大右", at="2026-12-19T13:00:00Z")
    _validate("operation", out)
    assert all(out["counts"][o] >= 1 for o in ("equal", "changed", "added", "removed")), out["counts"]
    big_id = out["id"]
    total = out["row_count"]
    changed_i = next(r["index"] for r in out["view"]["rows"] if r["op"] == "changed")
    for k in range(60):
        off = (k * 17) % max(1, total - 20)
        w = sb.view(root, big_id, offset=off, limit=20)
        assert len(w["rows"]) == min(20, total - off) and w["rows"][0]["index"] == off
    for k in range(60):
        sc = sb.scroll(root, big_id, to_row=(k * 23) % total)
        assert sc["same_row"] is True and sc["left_anchor"]["row"] == sc["right_anchor"]["row"] == sc["row_index"]
    for _ in range(10):
        j = sb.jump(root, big_id, changed_i, "left")
        assert j["quote"] == out["view"]["rows"][changed_i]["left"]["text"]
    for _ in range(6):
        assert sb.verify(root, big_id)["state"] == "current"
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_70_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert not any(".tmp." in p.name for p in root.rglob("*")), "无临时残留"
    # hygiene：新写/修改文本全部 UTF-8 无 BOM + LF（app 下本任务全部文件 + docs/plan/cli/error_codes）
    app_files = [
        MODULE, CMD_MODULE, CLI_FILE, TEST_FILE, CLI_DOC, PLAN_DOC, CODES_FILE,
        FX / "examples.json",
    ]
    app_files += sorted(SCHEMA_ROOT.glob("*.json"))
    app_files += sorted(p for p in ROOT_FX.rglob("*") if p.is_file())
    for path in app_files:
        data = path.read_bytes()
        assert not data.startswith(BOM), "%s 带 BOM" % path
        assert b"\r\n" not in data, "%s 用了 CRLF" % path
        data.decode("utf-8")
        assert b"\r" not in data, "%s 含裸 CR" % path
    # 无 undefined/temp 残留
    for path in list(FX.rglob("*")) + sorted(SCHEMA_ROOT.glob("*")):
        assert "undefined" not in path.name.lower() and path.name not in ("temp.json", "temp", "tmp", "undefined.json")
        assert ".tmp." not in path.name
    # 回归：既有 V7-64/66/67/68/69 等子命令仍在同一 parser；fixture root 仍全 current
    main_sub = nf_cli.build_parser()._subparsers._group_actions[0].choices
    for name in ("source-coloring", "task-thread", "undo-tree", "session-snapshot", "workspace-layout", "compare-version", "side-by-side"):
        assert name in main_sub, name
    assert sb.verify(ROOT_FX)["state"] == "current"
    assert sb.list_views(ROOT_FX)["count"] == 3
    # 本任务 e2e 恰好 14 道
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    perf_gate.enforce(perf_results)
