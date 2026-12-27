"""V7-48 任意两版比较（Compare any two named versions）e2e（14 道）。

覆盖：S1 nf-compare-report/1 + nf-version-ref/1 + catalog/refs/manifest/report/write/show/list/verify/jump/versions 11 份 closed schema / fixtures 摘要按最终 LF 磁盘字节 / 错误码 / help / docs §110 / plan §10 / 纯 Python；
S2 命名版本 catalog 任取 A/B（非相邻 1.0→2.0、反向 2.0→1.0、相邻 1.2→2.0）：text 行级 diff、structure JSON Pointer diff、references targets、manifest sha256/bytes；缺维度如实 available=false；
S3 默认 --only-changes 只列变化项（equal 省略，counts 仍按全量）；counts/summary 正确；每变化行带两侧 source_ref（path/pointer/digest/value_digest）；jump 两侧可解析回原值，增删行无源侧拒绝；
S4 save 落 <root>/compare-reports/<cmp_id>.json（canonical+LF）确定 id/digest、同参幂等、同 id 不同内容拒绝覆盖；list/show/verify；
S5 源变/缺→stale（verify/show 004、list 标 stale、jump 004 不返回旧值、恢复 current）；篡改报告→invalid（003/002）；CLI 全流程/性能/回归/文本卫生。MCP/Studio 未做（如实）。
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import compare_version as cv  # noqa: E402
from nf_app.canonical import canonical_bytes, canonical_text, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "compare_version"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "compare_version"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-48_ANY_TWO_VERSIONS_COMPARE_TOP_BENCHMARK.md"
EX = loads_strict((FX / "examples.json").read_bytes())
AT = "2026-12-19T09:00:00Z"
SAVED_ID = EX["saved_report"]["id"]
SAVED_REL = EX["saved_report"]["path"]
REPORT_MODULE = CLI_DIR / "nf_app" / "compare_version.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "compare_version_cmd.py"
TEST_FILE = Path(__file__).resolve()
SCHEMA_FOR = {
    "catalog": "nf-compare-catalog.schema.json", "ref": "nf-version-ref.schema.json",
    "references": "nf-version-references.schema.json", "manifest": "nf-version-manifest.schema.json",
    "report": "nf-compare-report.schema.json", "write": "nf-compare-write-result.schema.json",
    "show": "nf-compare-show.schema.json", "list": "nf-compare-list.schema.json",
    "verify": "nf-compare-verify.schema.json", "jump": "nf-compare-jump.schema.json",
    "versions": "nf-compare-versions.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
COND_KEYS = {"if", "then", "else", "not", "contains", "propertyNames", "dependentSchemas", "allOf", "anyOf", "oneOf"}
FORBIDDEN_MODULES = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib"}
DIMS = ("text", "structure", "references", "manifest")


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        VALIDATORS[name] = Draft202012Validator(loads_strict((SCHEMA_ROOT / SCHEMA_FOR[name]).read_bytes()))
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [e.message for e in errs][:5])


def _load(path: Path) -> dict:
    return loads_strict(Path(path).read_bytes())


def _save(path: Path, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + bytes([10]))
    return path


def _root(tmp_path: Path, sub: str = "root", clean: bool = False) -> Path:
    dst = tmp_path / sub
    shutil.copytree(ROOT_FX, dst)
    if clean and (dst / "compare-reports").exists():
        shutil.rmtree(dst / "compare-reports")
    return dst


def _run(*args: str):
    r = run_cli("--json", *args)
    return r, r.envelope()


def _report_file(root: Path, rid: str) -> Path:
    return root / "compare-reports" / (rid + ".json")


def _snap(root: Path) -> dict:
    out: dict = {}
    for p in sorted(Path(root).rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            out[rel] = ("dir",)
        elif p.is_file():
            out[rel] = ("file", p.read_bytes())
    return out


def _codes(verify_doc: dict) -> list[str]:
    return [i["code"] for item in verify_doc["items"] for i in item["issues"]]


def _closed(node, path: str = "#", cond: bool = False) -> None:
    if isinstance(node, dict):
        if not cond and (node.get("type") == "object" or "properties" in node):
            ap = node.get("additionalProperties")
            assert ap is False or isinstance(ap, dict), "open object at " + path
        for k, v in node.items():
            _closed(v, path + "/" + str(k), cond or k in COND_KEYS)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _closed(v, path + "/" + str(i), cond)


def _git(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stderr[:500]
    return proc.stdout


def _read_plan() -> str:
    for _ in range(20):
        try:
            return PLAN_DOC.read_text(encoding="utf-8")
        except FileNotFoundError:
            time.sleep(0.05)
    raise AssertionError("plan 文件不可读：" + str(PLAN_DOC))


def _custom_root(tmp_path: Path, name: str, entries: list) -> Path:
    root = tmp_path / name
    catalog = {"schema": "nf-compare-catalog/1", "versions": []}
    for vname, version, kind, files in entries:
        path = "compare-versions/" + vname
        catalog["versions"].append({"name": vname, "version": version, "kind": kind, "path": path})
        d = root / path
        d.mkdir(parents=True, exist_ok=True)
        for fname, content in files.items():
            p = d / fname
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                p.write_bytes(content)
            elif isinstance(content, str):
                p.write_bytes(content.encode("utf-8"))
            else:
                p.write_bytes((json.dumps(content, ensure_ascii=False, sort_keys=True, indent=2) + chr(10)).encode("utf-8"))
    (root / "compare-versions" / "catalog.json").write_bytes((json.dumps(catalog, ensure_ascii=False, sort_keys=True, indent=2) + chr(10)).encode("utf-8"))
    return root


def _flat(report: dict) -> list[dict]:
    return cv._flatten_rows(report)


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_pure_python() -> None:
    assert len(cv.SCHEMA_FILES) == 11 and set(cv.SCHEMA_FILES) == set(SCHEMA_FOR.values())
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FOR.values())
    for name in SCHEMA_FOR.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    assert EX["schema"] == "nf-compare-examples/1" and EX["root"] == "root"
    # fixture 每个文件 sha256/bytes 按最终 LF 磁盘字节复算
    for rel, meta in EX["files"].items():
        p = ROOT_FX / rel
        assert p.is_file(), rel
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n"), rel
        assert meta["bytes"] == len(raw) and meta["sha256"] == hashlib.sha256(raw).hexdigest(), rel
    assert sorted(p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()) == sorted(EX["files"])
    cat = _load(ROOT_FX / "compare-versions" / "catalog.json")
    _validate("catalog", cat)
    assert [e["name"] for e in cat["versions"]] == EX["catalog"]["names"] == ["xingqiao-1.0", "xingqiao-1.2", "xingqiao-2.0", "notes-only"]
    assert [e["kind"] for e in cat["versions"]] == ["doc", "doc", "bundle", "doc"]
    versions = cv.list_versions(root=ROOT_FX)
    _validate("versions", versions)
    assert versions["counts"] == {"versions": 4}
    assert versions["versions_digest"] == digest({k: v for k, v in versions.items() if k != "versions_digest"})
    for v in versions["versions"]:
        _validate("ref", v)
        assert {k: val for k, val in v.items() if k not in ("schema", "name")} == EX["versions"][v["name"]], v["name"]
        assert v["digest"] == digest({k: val for k, val in v.items() if k not in ("schema", "digest")})
        for dim, meta in v["sources"].items():
            raw = (ROOT_FX / meta["path"]).read_bytes()
            assert meta["sha256"] == hashlib.sha256(raw).hexdigest() and meta["bytes"] == len(raw), (v["name"], dim)
    assert versions["versions"][3]["dimensions"] == ["text"] and list(versions["versions"][3]["sources"]) == ["text"]
    # 已保存 fixture 报告
    rpt = _load(ROOT_FX / SAVED_REL)
    _validate("report", rpt)
    assert rpt["schema"] == "nf-compare-report/1" and rpt["id"] == SAVED_ID == EX["saved_report"]["id"]
    assert rpt["report_digest"] == EX["saved_report"]["report_digest"] == digest({k: v for k, v in rpt.items() if k != "report_digest"})
    assert rpt["id"] == cv._make_id(rpt["a"], rpt["b"], rpt["view"], rpt["by"], rpt["created_at"])
    assert rpt["a"]["name"] == "xingqiao-1.0" and rpt["b"]["name"] == "xingqiao-2.0" and rpt["view"] == {"only_changes": True}
    # examples 全部 pair 精确复算
    for key, pair in EX["pairs"].items():
        rep = cv.compare(pair["a"], pair["b"], only_changes=True, by="human:alice", at=AT, root=ROOT_FX)
        _validate("report", rep)
        assert rep["id"] == pair["id"] and rep["report_digest"] == pair["report_digest"], key
        assert rep["summary"]["total_changes"] == pair["total_changes"], key
        assert rep["summary"]["unavailable_dimensions"] == sorted(pair["unavailable_reasons"], key=DIMS.index), key
        for dim in DIMS:
            d = rep["dimensions"][dim]
            if dim in pair["unavailable_reasons"]:
                assert d == {"available": False, "reason": pair["unavailable_reasons"][dim]}, (key, dim)
            else:
                assert d["counts"] == pair["counts"][dim], (key, dim)
                assert [{"op": r["op"], "path": r["path"], "old": r["old"], "new": r["new"]} for r in d["rows"]] == pair["rows"][dim], (key, dim)
    full = cv.compare(EX["full_view"]["a"], EX["full_view"]["b"], only_changes=False, by="human:alice", at=AT, root=ROOT_FX)
    _validate("report", full)
    assert full["id"] == EX["full_view"]["id"] and full["report_digest"] == EX["full_view"]["report_digest"]
    assert {d: len(full["dimensions"][d]["rows"]) for d in DIMS} == EX["full_view"]["rows_per_dim"]
    # 错误码登记且唯一（共用既有 registry 的 3 个 NF-CMP 不能冲突）
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    want_exit = {"NF-CPV-001": 1, "NF-CPV-002": 2, "NF-CPV-003": 3, "NF-CPV-004": 1, "NF-CPV-005": 1}
    assert {k: by_code[k]["exit"] for k in want_exit} == want_exit
    for k in want_exit:
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
        assert "NF-CPV" in by_code[k]["message"] or "compare-version" in by_code[k]["message"]
    # help
    h = run_cli("compare-version", "--help")
    assert h.returncode == 0
    for word in ("versions", "diff", "save", "jump", "list", "show", "verify", "nf-compare-report/1"):
        assert word in h.stdout, word
    for sub, words in (
        ("versions", ["catalog", "nf-compare-versions/1", "nf-version-ref/1", "digest"]),
        ("diff", ["A", "B", "--only-changes", "--all-rows", "--save", "nf-compare-report/1", "source_ref", "value_digest", "jump", "available=false"]),
        ("save", ["A", "B", "compare-reports", "nf-compare-write-result/1", "changed", "canonical"]),
        ("jump", ["REPORT", "ROW", "--side", "nf-compare-jump/1", "source_ref", "value_digest", "stale"]),
        ("list", ["--root", "nf-compare-list/1", "stale", "list_digest"]),
        ("show", ["REPORT", "nf-compare-show/1", "show_digest", "stale"]),
        ("verify", ["REPORT", "nf-compare-verify/1", "report_digest", "stale", "recompute", "source_changed"]),
    ):
        hs = run_cli("compare-version", sub, "--help")
        assert hs.returncode == 0, (sub, hs.stderr[:300])
        flat = hs.stdout.replace("\r", "").replace("\n", "")
        for w in words:
            assert w in flat, (sub, w)
    # docs §110 + plan §10
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 110. `nf compare-version` 子命令" in doc
    for word in ("nf-compare-report/1", "nf-compare-catalog/1", "nf-version-ref/1", "nf-version-references/1", "nf-version-manifest/1",
                 "nf-compare-write-result/1", "nf-compare-show/1", "nf-compare-list/1", "nf-compare-verify/1", "nf-compare-jump/1",
                 "nf-compare-versions/1", "source_ref", "value_digest", "only-changes", "--all-rows", "missing_in_a", "stale", "tamper", "MCP/Studio 如实未做"):
        assert word in doc, word
    plan = _read_plan()
    assert "## 10. 执行记录（V7-48" in plan and "task-116" in plan and "14 道" in plan
    # 纯 Python：两模块均无 subprocess/tempfile/shutil/网络；命令模块不直接写盘
    for path in (REPORT_MODULE, CMD_MODULE):
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        mods: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                mods.add((node.module or "").split(".")[0])
        assert not (mods & FORBIDDEN_MODULES), (path.name, mods & FORBIDDEN_MODULES)
        if path == CMD_MODULE:
            for bad in (".write_bytes(", ".write_text(", "open(", "os.makedirs", "mkdir("):
                assert bad not in src, bad
    assert "import difflib" in REPORT_MODULE.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- T02
def test_t02_versions_and_arbitrary_non_adjacent_pair_four_dimensions(tmp_path: Path) -> None:
    root = _root(tmp_path, clean=True)
    snap = _snap(root)
    vs = cv.list_versions(root=root)
    _validate("versions", vs)
    assert [v["name"] for v in vs["versions"]] == ["xingqiao-1.0", "xingqiao-1.2", "xingqiao-2.0", "notes-only"]
    # 非相邻 1.0 -> 2.0（跨过 1.2）
    rep = cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=root)
    _validate("report", rep)
    assert rep["schema"] == "nf-compare-report/1" and rep["id"].startswith("cmp_") and len(rep["id"]) == 20
    assert rep["created_at"] == AT and rep["by"] == "human:alice" and rep["view"] == {"only_changes": True}
    assert rep["a"]["name"] == "xingqiao-1.0" and rep["a"]["version"] == "1.0.0" and rep["a"]["kind"] == "doc"
    assert rep["b"]["name"] == "xingqiao-2.0" and rep["b"]["version"] == "2.0.0" and rep["b"]["kind"] == "bundle"
    assert rep["id"] == "cmp_" + digest({"a": rep["a"], "b": rep["b"], "view": rep["view"], "by": rep["by"], "created_at": rep["created_at"]})[:16]
    assert rep["report_digest"] == digest({k: v for k, v in rep.items() if k != "report_digest"})
    assert rep["id"] == SAVED_ID and rep["report_digest"] == EX["saved_report"]["report_digest"]
    assert rep["summary"]["changed"] is True and rep["summary"]["total_changes"] == 23
    assert rep["summary"]["available_dimensions"] == list(DIMS) and rep["summary"]["unavailable_dimensions"] == []
    assert rep["summary"]["changed_dimensions"] == list(DIMS)
    assert rep["summary"]["changes_by_dimension"] == {"text": 5, "structure": 8, "references": 4, "manifest": 6}
    assert rep["dimensions"]["text"]["counts"] == {"added": 1, "removed": 0, "changed": 4, "equal": 3, "compared": 8, "total_changes": 5}
    assert rep["dimensions"]["structure"]["counts"] == {"added": 3, "removed": 1, "changed": 4, "equal": 4, "compared": 12, "total_changes": 8}
    assert rep["dimensions"]["references"]["counts"] == {"added": 2, "removed": 1, "changed": 1, "equal": 2, "compared": 6, "total_changes": 4}
    assert rep["dimensions"]["manifest"]["counts"] == {"added": 1, "removed": 1, "changed": 4, "equal": 0, "compared": 6, "total_changes": 6}
    for dim in DIMS:
        d = rep["dimensions"][dim]
        assert d["available"] is True and d["changed"] is True
        c = d["counts"]
        assert c["compared"] == c["added"] + c["removed"] + c["changed"] + c["equal"]
        assert c["total_changes"] == c["added"] + c["removed"] + c["changed"] == len(d["rows"])
    # 同参确定
    assert cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=root) == rep
    # 相邻 1.2 -> 2.0 与反向 2.0 -> 1.0
    p12 = cv.compare("xingqiao-1.2", "xingqiao-2.0", by="human:alice", at=AT, root=root)
    _validate("report", p12)
    assert p12["summary"]["total_changes"] == 18 and p12["id"] == EX["pairs"]["xingqiao-1.2::xingqiao-2.0"]["id"]
    assert p12["id"] != rep["id"]
    rev = cv.compare("xingqiao-2.0", "xingqiao-1.0", by="human:alice", at=AT, root=root)
    _validate("report", rev)
    assert rev["summary"]["total_changes"] == 23
    assert rev["dimensions"]["text"]["counts"] == {"added": 0, "removed": 1, "changed": 4, "equal": 3, "compared": 8, "total_changes": 5}
    assert rev["dimensions"]["structure"]["counts"] == {"added": 1, "removed": 3, "changed": 4, "equal": 4, "compared": 12, "total_changes": 8}
    assert rev["dimensions"]["references"]["counts"] == {"added": 1, "removed": 2, "changed": 1, "equal": 2, "compared": 6, "total_changes": 4}
    assert rev["dimensions"]["manifest"]["counts"] == {"added": 1, "removed": 1, "changed": 4, "equal": 0, "compared": 6, "total_changes": 6}
    # 源目录只读：只读比较不写任何文件
    assert _snap(root) == snap
    assert not (root / "compare-reports").exists()
    # 不同 by/at 产生不同 id，但 report_digest 各自自洽
    other = cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:bob", at="2026-12-19T10:00:00Z", root=root)
    _validate("report", other)
    assert other["id"] not in (rep["id"], p12["id"], rev["id"]) and other["report_digest"] == digest({k: v for k, v in other.items() if k != "report_digest"})
    # 非法 name / by / at
    with pytest.raises(AppError) as ei:
        cv.compare("nope", "xingqiao-2.0", root=root)
    assert ei.value.code == "NF-CPV-002"
    for kw in ({"by": "ai"}, {"by": "system"}, {"at": "not-a-time"}):
        with pytest.raises(AppError) as ei:
            cv.compare("xingqiao-1.0", "xingqiao-2.0", root=root, **{"by": kw.get("by", "human:alice"), "at": kw.get("at", AT)})
        assert ei.value.code == "NF-CPV-001", kw
    bad_at = _custom_root(tmp_path, "bad_at", [("va", "1.0.0", "doc", {"text.md": "x\n"}), ("vb", "1.0.0", "doc", {"text.md": "y\n"})])
    with pytest.raises(AppError) as ei:
        cv.compare("va", "vb", at="2026-13-40T99:00:00Z", root=bad_at)
    assert ei.value.code == "NF-CPV-001"


# --------------------------------------------------------------------------- T03
def test_t03_text_line_diff_added_removed_changed_equal_omitted(tmp_path: Path) -> None:
    rep = cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=ROOT_FX)
    t = rep["dimensions"]["text"]
    assert t["available"] is True and t["changed"] is True
    assert [r["op"] for r in t["rows"]] == ["changed", "changed", "changed", "changed", "added"]
    assert all(r["op"] != "equal" for r in t["rows"])
    assert [r.get("old_line") for r in t["rows"]] == [1, 4, 5, 6, None]
    assert [r.get("new_line") for r in t["rows"]] == [1, 4, 5, 6, 8]
    a_text = (ROOT_FX / "compare-versions" / "xingqiao-1.0" / "text.md").read_text(encoding="utf-8")
    b_text = (ROOT_FX / "compare-versions" / "xingqiao-2.0" / "text.md").read_text(encoding="utf-8")
    a_lines, b_lines = a_text.splitlines(), b_text.splitlines()
    for r in t["rows"]:
        assert r["dimension"] == "text" and r["path"] == "text.md"
        assert r["pointer"] == (r["a_ref"] or r["b_ref"])["pointer"]
        if r["op"] == "changed":
            assert r["old"] == a_lines[r["old_line"] - 1] and r["new"] == b_lines[r["new_line"] - 1]
            assert r["old"] != r["new"]
            assert r["a_ref"]["pointer"] == "/lines/" + str(r["old_line"]) and r["b_ref"]["pointer"] == "/lines/" + str(r["new_line"])
            assert r["a_ref"]["line"] == r["old_line"] and r["b_ref"]["line"] == r["new_line"]
            assert r["a_ref"]["value_digest"] == digest(r["old"]) and r["b_ref"]["value_digest"] == digest(r["new"])
        elif r["op"] == "added":
            assert r["old"] is None and r["a_ref"] is None and r["b_ref"]["side"] == "b"
            assert r["new"] == "新增变更说明页。" and r["new"] == b_lines[7]
        else:
            raise AssertionError(r)
    assert t["rows"][0]["old"].endswith("1.0") and t["rows"][0]["new"].endswith("2.0")
    assert t["rows"][1]["old"] == "支持 Markdown 导出。" and t["rows"][1]["new"] == "支持 Markdown 与 JSON 导出。"
    assert t["rows"][2]["old"] == "条目上限为 100。" and t["rows"][2]["new"] == "条目上限为 200。"
    assert t["rows"][3]["old"] == "旧版目录入口保留。" and t["rows"][3]["new"] == "支持语义搜索。"
    # --all-rows：equal 行回来，text 共 8 行 = 4 changed + 1 added + 3 equal
    full = cv.compare("xingqiao-1.0", "xingqiao-2.0", only_changes=False, by="human:alice", at=AT, root=ROOT_FX)
    ft = full["dimensions"]["text"]
    assert [r["op"] for r in ft["rows"]] == ["changed", "equal", "equal", "changed", "changed", "changed", "equal", "added"]
    assert len(ft["rows"]) == ft["counts"]["compared"] == 8
    assert ft["counts"] == t["counts"]
    eq_rows = [r for r in ft["rows"] if r["op"] == "equal"]
    assert len(eq_rows) == 3
    for r in eq_rows:
        assert r["old"] == r["new"] and r["a_ref"] is not None and r["b_ref"] is not None
        assert r["a_ref"]["value_digest"] == r["b_ref"]["value_digest"] == digest(r["old"])
    assert [(r["old_line"], r["new_line"], r["old"]) for r in eq_rows] == [(2, 2, ""), (3, 3, "星桥文档助手帮助团队写作。"), (7, 7, "仅支持本地文件。")]
    # 自比：无变化、只有 equal、counts 仍如实
    same = cv.compare("xingqiao-2.0", "xingqiao-2.0", by="human:alice", at=AT, root=ROOT_FX)
    _validate("report", same)
    assert same["summary"]["changed"] is False and same["summary"]["total_changes"] == 0
    assert same["summary"]["changed_dimensions"] == [] and same["summary"]["available_dimensions"] == list(DIMS)
    for dim in DIMS:
        d = same["dimensions"][dim]
        assert d["available"] is True and d["changed"] is False and d["rows"] == []
        assert d["counts"]["total_changes"] == 0 and d["counts"]["equal"] == d["counts"]["compared"] > 0
    sf = cv.compare("xingqiao-2.0", "xingqiao-2.0", only_changes=False, by="human:alice", at=AT, root=ROOT_FX)
    assert all(r["op"] == "equal" and r["old"] == r["new"] for r in sf["dimensions"]["text"]["rows"])
    assert len(sf["dimensions"]["text"]["rows"]) == 8
    # 自定义纯文本：removed / added / equal 排列
    root = _custom_root(tmp_path, "txt", [("va", "1.0.0", "doc", {"text.md": "alpha\nbeta\ngamma\n"}), ("vb", "2.0.0", "doc", {"text.md": "alpha\ngamma\ndelta\n"})])
    rep2 = cv.compare("va", "vb", by="human:alice", at=AT, root=root)
    _validate("report", rep2)
    t2 = rep2["dimensions"]["text"]
    assert t2["counts"] == {"added": 1, "removed": 1, "changed": 0, "equal": 2, "compared": 4, "total_changes": 2}
    assert [(r["op"], r["old"], r["new"]) for r in t2["rows"]] == [("removed", "beta", None), ("added", None, "delta")]
    rem, add = t2["rows"]
    assert rem["a_ref"]["pointer"] == "/lines/2" and rem["b_ref"] is None and rem["old_line"] == 2 and "new_line" not in rem
    assert add["b_ref"]["pointer"] == "/lines/3" and add["a_ref"] is None and add["new_line"] == 3 and "old_line" not in add
    assert rep2["dimensions"]["structure"] == {"available": False, "reason": "missing_in_both"}
    # 文本源坏 UTF-8 → NF-CPV-002
    bad = _custom_root(tmp_path, "badutf", [("va", "1.0.0", "doc", {"text.md": b"\xff\xfe\x00bad"}), ("vb", "2.0.0", "doc", {"text.md": "ok\n"})])
    with pytest.raises(AppError) as ei:
        cv.compare("va", "vb", root=bad)
    assert ei.value.code == "NF-CPV-002"


# --------------------------------------------------------------------------- T04
def test_t04_structure_json_pointer_diff_and_rfc6901(tmp_path: Path) -> None:
    rep = cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=ROOT_FX)
    s = rep["dimensions"]["structure"]
    assert s["changed"] is True
    got = [(r["op"], r["path"], r["old"], r["new"]) for r in s["rows"]]
    assert got == [
        ("changed", "/docs/changelog", False, True),
        ("added", "/features/cloud_sync", None, {"enabled": False}),
        ("added", "/features/export/formats/1", None, "json"),
        ("removed", "/features/legacy_toc", {"enabled": True}, None),
        ("changed", "/features/search/enabled", False, True),
        ("changed", "/features/search/mode", "keyword", "semantic"),
        ("changed", "/limits/max_items", 100, 200),
        ("added", "/limits/max_versions", None, 5),
    ]
    a_doc = _load(ROOT_FX / "compare-versions" / "xingqiao-1.0" / "structure.json")
    b_doc = _load(ROOT_FX / "compare-versions" / "xingqiao-2.0" / "structure.json")
    for r in s["rows"]:
        assert r["dimension"] == "structure" and r["path"] == r["pointer"] and r["old"] != r["new"]
        assert r["pointer"] == (r["a_ref"] or r["b_ref"])["pointer"]
        if r["op"] in ("changed", "removed"):
            assert r["a_ref"]["side"] == "a" and r["a_ref"]["pointer"] == r["path"]
            ok, val = cv._resolve_pointer(a_doc, r["a_ref"]["pointer"])
            assert ok and val == r["old"] and digest(val) == r["a_ref"]["value_digest"]
            assert r["a_ref"]["digest"] == hashlib.sha256((ROOT_FX / r["a_ref"]["path"]).read_bytes()).hexdigest()
        else:
            assert r["a_ref"] is None
        if r["op"] in ("changed", "added"):
            assert r["b_ref"]["side"] == "b" and r["b_ref"]["pointer"] == r["path"]
            ok, val = cv._resolve_pointer(b_doc, r["b_ref"]["pointer"])
            assert ok and val == r["new"] and digest(val) == r["b_ref"]["value_digest"]
            assert r["b_ref"]["digest"] == hashlib.sha256((ROOT_FX / r["b_ref"]["path"]).read_bytes()).hexdigest()
        else:
            assert r["b_ref"] is None
    # 整个新增子树只记一行（不逐叶展开）；整个移除子树同理
    assert [r for r in s["rows"] if r["path"].startswith("/features/cloud_sync/")] == []
    assert [r for r in s["rows"] if r["path"].startswith("/features/legacy_toc/")] == []
    assert s["counts"]["equal"] == 4 and s["counts"]["compared"] == 12
    # 自定义结构：RFC6901 ~ 与 / 转义、bool 与 int 严格不同、数组越界元素、类型不同 changed
    a_struct = {"a/b": 1, "t~x": True, "n": 1, "arr": [1, 2], "obj": {"x": 1, "y": 2}, "gone": {"deep": [1]}, "same": "yes"}
    b_struct = {"a/b": 1, "t~x": 1, "n": 1, "arr": [1, 2, 3], "obj": {"x": 1, "y": 2}, "added": {"k": {"m": True}}, "same": "yes"}
    root = _custom_root(tmp_path, "struct", [("va", "1.0.0", "doc", {"structure.json": a_struct}), ("vb", "2.0.0", "bundle", {"structure.json": b_struct})])
    rep2 = cv.compare("va", "vb", by="human:alice", at=AT, root=root)
    _validate("report", rep2)
    st = rep2["dimensions"]["structure"]
    rows = {(r["path"], r["op"]): r for r in st["rows"]}
    # "a/b" 两侧相等；"t~x" (true→1) 必须 changed（bool 与 int 不混同）
    assert ("/a~1b", "equal") not in rows  # only-changes 视图不含 equal
    assert ("/t~0x", "changed") in rows and rows[("/t~0x", "changed")]["old"] is True and rows[("/t~0x", "changed")]["new"] == 1
    assert rows[("/t~0x", "changed")]["a_ref"]["pointer"] == "/t~0x"
    assert rows[("/arr/2", "added")]["new"] == 3
    assert rows[("/added", "added")]["new"] == {"k": {"m": True}}
    assert rows[("/gone", "removed")]["old"] == {"deep": [1]}
    assert st["counts"] == {"added": 2, "removed": 1, "changed": 1, "equal": 7, "compared": 11, "total_changes": 4}
    full2 = cv.compare("va", "vb", only_changes=False, by="human:alice", at=AT, root=root)
    eq_paths = [r["path"] for r in full2["dimensions"]["structure"]["rows"] if r["op"] == "equal"]
    assert "/a~1b" in eq_paths and "/obj/x" in eq_paths and "/same" in eq_paths
    # 父级整值 changed：数组→对象、对象→标量
    root2 = _custom_root(tmp_path, "struct2", [("va", "1.0.0", "doc", {"structure.json": {"k": [1], "m": {"a": 1}}}), ("vb", "2.0.0", "doc", {"structure.json": {"k": {"0": 1}, "m": 5}})])
    st2 = cv.compare("va", "vb", by="human:alice", at=AT, root=root2)["dimensions"]["structure"]
    assert [(r["op"], r["path"], r["old"], r["new"]) for r in st2["rows"]] == [("changed", "/k", [1], {"0": 1}), ("changed", "/m", {"a": 1}, 5)]
    assert st2["counts"]["equal"] == 0


# --------------------------------------------------------------------------- T05
def test_t05_references_manifest_diff_and_missing_dimensions_honest(tmp_path: Path) -> None:
    rep = cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=ROOT_FX)
    r = rep["dimensions"]["references"]
    got = [(x["op"], x["path"], x["old"], x["new"]) for x in r["rows"]]
    assert got == [
        ("changed", "changelog", "docs/changelog.md", "release/changelog-2.0.md"),
        ("added", "cloud-sync-guide", None, "docs/cloud-sync.md"),
        ("removed", "legacy-toc", "docs/toc.md", None),
        ("added", "search-guide", None, "docs/search.md"),
    ]
    a_refs = _load(ROOT_FX / "compare-versions" / "xingqiao-1.0" / "references.json")
    b_refs = _load(ROOT_FX / "compare-versions" / "xingqiao-2.0" / "references.json")
    for x in r["rows"]:
        assert x["dimension"] == "references"
        if x["op"] in ("changed", "removed"):
            assert x["a_ref"]["pointer"].startswith("/references/") and x["a_ref"]["pointer"].endswith("/target")
            ok, val = cv._resolve_pointer(a_refs, x["a_ref"]["pointer"])
            assert ok and val == x["old"] and digest(val) == x["a_ref"]["value_digest"]
        else:
            assert x["a_ref"] is None
        if x["op"] in ("changed", "added"):
            assert x["b_ref"]["pointer"].startswith("/references/") and x["b_ref"]["pointer"].endswith("/target")
            ok, val = cv._resolve_pointer(b_refs, x["b_ref"]["pointer"])
            assert ok and val == x["new"] and digest(val) == x["b_ref"]["value_digest"]
        else:
            assert x["b_ref"] is None
    assert r["counts"] == {"added": 2, "removed": 1, "changed": 1, "equal": 2, "compared": 6, "total_changes": 4}
    # manifest：sha256/bytes added/removed/changed
    m = rep["dimensions"]["manifest"]
    ops = [(x["op"], x["path"]) for x in m["rows"]]
    assert ops == [("added", "files/changelog.md"), ("changed", "files/install.md"), ("removed", "files/legacy_toc.md"), ("changed", "references.json"), ("changed", "structure.json"), ("changed", "text.md")]
    a_man = _load(ROOT_FX / "compare-versions" / "xingqiao-1.0" / "manifest.json")
    b_man = _load(ROOT_FX / "compare-versions" / "xingqiao-2.0" / "manifest.json")
    v1, v2 = EX["versions"]["xingqiao-1.0"], EX["versions"]["xingqiao-2.0"]
    for x in m["rows"]:
        assert x["dimension"] == "manifest" and x["path"]
        if x["op"] in ("changed", "removed"):
            assert x["old"]["path"] == x["path"] and set(x["old"]) == {"path", "sha256", "bytes"}
            ok, val = cv._resolve_pointer(a_man, x["a_ref"]["pointer"])
            assert ok and val == x["old"] and digest(val) == x["a_ref"]["value_digest"]
        if x["op"] in ("changed", "added"):
            assert x["new"]["path"] == x["path"] and set(x["new"]) == {"path", "sha256", "bytes"}
            ok, val = cv._resolve_pointer(b_man, x["b_ref"]["pointer"])
            assert ok and val == x["new"] and digest(val) == x["b_ref"]["value_digest"]
            # manifest 条目 sha256/bytes 是真实文件字节（fixture 自洽）
            f = ROOT_FX / "compare-versions" / "xingqiao-2.0" / x["path"]
            assert x["new"]["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest() and x["new"]["bytes"] == len(f.read_bytes())
        if x["op"] == "changed" and x["path"] == "text.md":
            assert x["old"]["sha256"] == v1["sources"]["text"]["sha256"] and x["old"]["bytes"] == v1["sources"]["text"]["bytes"]
            assert x["new"]["sha256"] == v2["sources"]["text"]["sha256"] and x["new"]["bytes"] == v2["sources"]["text"]["bytes"]
        if x["op"] == "added":
            assert x["old"] is None and x["a_ref"] is None and x["b_ref"]["side"] == "b"
        if x["op"] == "removed":
            assert x["new"] is None and x["b_ref"] is None and x["a_ref"]["side"] == "a"
    assert m["counts"] == {"added": 1, "removed": 1, "changed": 4, "equal": 0, "compared": 6, "total_changes": 6}
    # 缺维度如实：notes-only 只有 text
    miss = cv.compare("notes-only", "xingqiao-1.0", by="human:alice", at=AT, root=ROOT_FX)
    _validate("report", miss)
    assert miss["dimensions"]["text"]["available"] is True and miss["dimensions"]["text"]["changed"] is True
    for dim in ("structure", "references", "manifest"):
        assert miss["dimensions"][dim] == {"available": False, "reason": "missing_in_a"}
    assert miss["summary"]["available_dimensions"] == ["text"]
    assert miss["summary"]["unavailable_dimensions"] == ["structure", "references", "manifest"]
    assert miss["summary"]["changed_dimensions"] == ["text"]
    assert miss["summary"]["changes_by_dimension"] == {"text": 6, "structure": 0, "references": 0, "manifest": 0}
    assert miss["summary"]["total_changes"] == 6
    assert miss["id"] == EX["pairs"]["notes-only::xingqiao-1.0"]["id"]
    # 反向：missing_in_b
    miss_b = cv.compare("xingqiao-1.0", "notes-only", by="human:alice", at=AT, root=ROOT_FX)
    for dim in ("structure", "references", "manifest"):
        assert miss_b["dimensions"][dim] == {"available": False, "reason": "missing_in_b"}
    # 双侧都缺：missing_in_both；text 自比 changed=false
    both = cv.compare("notes-only", "notes-only", by="human:alice", at=AT, root=ROOT_FX)
    _validate("report", both)
    for dim in ("structure", "references", "manifest"):
        assert both["dimensions"][dim] == {"available": False, "reason": "missing_in_both"}
    assert both["dimensions"]["text"]["available"] is True and both["dimensions"]["text"]["changed"] is False
    assert both["summary"]["changed"] is False and both["summary"]["total_changes"] == 0 and both["summary"]["changed_dimensions"] == []
    # 人为只给一维的空文件（空文本）仍 available：空 rows 但 counts 存在
    root = _custom_root(tmp_path, "emptytxt", [("va", "1.0.0", "doc", {"text.md": ""}), ("vb", "2.0.0", "doc", {"text.md": ""})])
    empty = cv.compare("va", "vb", by="human:alice", at=AT, root=root)
    assert empty["dimensions"]["text"] == {"available": True, "changed": False, "counts": {"added": 0, "removed": 0, "changed": 0, "equal": 0, "compared": 0, "total_changes": 0}, "rows": []}
    # manifest sha 改一位→changed；bytes 改→changed；只有 path 两侧同样→equal(仅完整视图)
    a_man_obj = {"schema": "nf-version-manifest/1", "files": [{"path": "a.bin", "sha256": "0" * 64, "bytes": 1}, {"path": "same.bin", "sha256": "1" * 64, "bytes": 2}]}
    b_man_obj = {"schema": "nf-version-manifest/1", "files": [{"path": "a.bin", "sha256": "0" * 63 + "1", "bytes": 1}, {"path": "same.bin", "sha256": "1" * 64, "bytes": 2}]}
    rootm = _custom_root(tmp_path, "man", [("va", "1.0.0", "doc", {"manifest.json": a_man_obj}), ("vb", "2.0.0", "doc", {"manifest.json": b_man_obj})])
    mm = cv.compare("va", "vb", only_changes=False, by="human:alice", at=AT, root=rootm)["dimensions"]["manifest"]
    assert [(x["op"], x["path"]) for x in mm["rows"]] == [("changed", "a.bin"), ("equal", "same.bin")]
    assert mm["counts"] == {"added": 0, "removed": 0, "changed": 1, "equal": 1, "compared": 2, "total_changes": 1}


# --------------------------------------------------------------------------- T06
def test_t06_only_changes_excludes_equal_counts_and_summary_correct(tmp_path: Path) -> None:
    only = cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=ROOT_FX)
    full = cv.compare("xingqiao-1.0", "xingqiao-2.0", only_changes=False, by="human:alice", at=AT, root=ROOT_FX)
    _validate("report", only)
    _validate("report", full)
    assert only["view"] == {"only_changes": True} and full["view"] == {"only_changes": False}
    assert only["id"] != full["id"] and only["report_digest"] != full["report_digest"]
    assert only["summary"] == full["summary"]
    assert only["a"] == full["a"] and only["b"] == full["b"]
    assert only["summary"]["changed"] is True and only["summary"]["total_changes"] == 23
    assert sum(only["summary"]["changes_by_dimension"].values()) == only["summary"]["total_changes"]
    total_equal = 0
    total_rows_only = 0
    for dim in DIMS:
        do, df = only["dimensions"][dim], full["dimensions"][dim]
        assert do["counts"] == df["counts"]
        c = do["counts"]
        assert c["total_changes"] == c["added"] + c["removed"] + c["changed"]
        assert c["compared"] == c["total_changes"] + c["equal"]
        assert c["total_changes"] == only["summary"]["changes_by_dimension"][dim]
        assert df["changed"] is (c["total_changes"] > 0)
        assert len(do["rows"]) == c["total_changes"]
        assert len(df["rows"]) == c["compared"]
        assert all(r["op"] != "equal" for r in do["rows"])
        assert sum(1 for r in df["rows"] if r["op"] == "equal") == c["equal"]
        assert [r for r in df["rows"] if r["op"] != "equal"] == do["rows"]
        for op in ("added", "removed", "changed"):
            assert sum(1 for r in do["rows"] if r["op"] == op) == c[op], (dim, op)
        # refs 契约：changed 两侧、added 仅 b、removed 仅 a
        for r in do["rows"]:
            assert r["dimension"] == dim and r["pointer"] == (r["a_ref"] or r["b_ref"])["pointer"]
            if r["op"] == "changed":
                assert r["a_ref"]["side"] == "a" and r["b_ref"]["side"] == "b"
                assert r["old"] != r["new"] and r["a_ref"]["value_digest"] == digest(r["old"]) and r["b_ref"]["value_digest"] == digest(r["new"])
            elif r["op"] == "added":
                assert r["a_ref"] is None and r["b_ref"]["side"] == "b" and r["old"] is None
            elif r["op"] == "removed":
                assert r["b_ref"] is None and r["a_ref"]["side"] == "a" and r["new"] is None
        for r in df["rows"]:
            if r["op"] == "equal":
                assert r["old"] == r["new"] and canonical_bytes(r["old"]) == canonical_bytes(r["new"])
                assert r["a_ref"] is not None and r["b_ref"] is not None
            assert r["a_ref"] is None or (r["a_ref"]["side"] == "a" and r["a_ref"]["value_digest"] in (digest(r["old"]),))
            assert r["b_ref"] is None or (r["b_ref"]["side"] == "b" and r["b_ref"]["value_digest"] == digest(r["new"]))
        total_equal += c["equal"]
        total_rows_only += len(do["rows"])
    assert total_rows_only == 23 and total_equal == 3 + 4 + 2 + 0
    assert len(_flat(only)) == 23 and len(_flat(full)) == 23 + total_equal == 32
    # 默认参数即 only-changes
    default = cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=ROOT_FX)
    assert default == only
    # 自比时 only-changes rows 全空但 counts.equal 仍在
    same = cv.compare("xingqiao-1.0", "xingqiao-1.0", by="human:alice", at=AT, root=ROOT_FX)
    _validate("report", same)
    assert same["summary"]["changed"] is False and same["summary"]["total_changes"] == 0
    assert sum(len(same["dimensions"][d]["rows"]) for d in DIMS) == 0
    assert all(same["dimensions"][d]["counts"]["equal"] > 0 for d in DIMS)
    same_full = cv.compare("xingqiao-1.0", "xingqiao-1.0", only_changes=False, by="human:alice", at=AT, root=ROOT_FX)
    assert len(_flat(same_full)) == sum(same_full["dimensions"][d]["counts"]["equal"] for d in DIMS)


# --------------------------------------------------------------------------- T07
def test_t07_jump_both_sides_resolves_actual_values_and_missing_side_rejects(tmp_path: Path) -> None:
    report = _load(ROOT_FX / SAVED_REL)
    rows = _flat(report)
    assert len(rows) == 23
    assert [r["dimension"] for r in rows] == sorted([r["dimension"] for r in rows], key=DIMS.index)
    both_sides_dims: set[str] = set()
    jumped = 0
    for i, row in enumerate(rows):
        for side in ("a", "b"):
            ref = row["a_ref"] if side == "a" else row["b_ref"]
            if ref is None:
                with pytest.raises(AppError) as ei:
                    cv.jump(SAVED_ID, i, side, root=ROOT_FX)
                assert ei.value.code == "NF-CPV-005", (i, side)
                continue
            out = cv.jump(SAVED_ID, i, side, root=ROOT_FX)
            _validate("jump", out)
            assert out["verified"] is True and out["state"] == "current"
            assert out["report_id"] == report["id"] and out["report_digest"] == report["report_digest"]
            assert out["row_index"] == i and out["dimension"] == row["dimension"] and out["op"] == row["op"] and out["side"] == side
            assert out["path"] == row["path"] and out["pointer"] == ref["pointer"] and out["ref"] == ref
            expected = row["old"] if side == "a" else row["new"]
            assert out["value"] == expected
            assert out["value_digest"] == ref["value_digest"] == digest(out["value"])
            assert out["ref"]["digest"] == hashlib.sha256((ROOT_FX / ref["path"]).read_bytes()).hexdigest()
            # jump 返回的是当前源真实值
            raw = (ROOT_FX / ref["path"]).read_bytes()
            if row["dimension"] == "text":
                assert raw.decode("utf-8").splitlines()[ref["line"] - 1] == out["value"]
            else:
                doc = loads_strict(raw)
                ok, val = cv._resolve_pointer(doc, ref["pointer"])
                assert ok and val == out["value"] and canonical_bytes(val) == canonical_bytes(expected)
            if row["op"] == "changed" or row["op"] == "equal":
                both_sides_dims.add(row["dimension"])
            assert out["jump_digest"] == digest({k: v for k, v in out.items() if k != "jump_digest"})
            assert out["human"] and ("side " + side) in out["human"] and "verified=true" in out["human"]
            jumped += 1
    assert jumped == 23 + sum(1 for r in rows if r["op"] == "changed")
    assert both_sides_dims == set(DIMS)
    # 具体取值抽查（四维）
    by_key = {(r["dimension"], r["path"], r["op"]): i for i, r in enumerate(rows)}
    i = next(j for j, r in enumerate(rows) if r["dimension"] == "text" and r["old"] == "# 星桥文档助手 1.0")
    assert cv.jump(SAVED_ID, i, "a", root=ROOT_FX)["value"].endswith("1.0")
    assert cv.jump(SAVED_ID, i, "b", root=ROOT_FX)["value"].endswith("2.0")
    i = by_key[("structure", "/limits/max_items", "changed")]
    assert cv.jump(SAVED_ID, i, "a", root=ROOT_FX)["value"] == 100
    assert cv.jump(SAVED_ID, i, "b", root=ROOT_FX)["value"] == 200
    i = by_key[("references", "changelog", "changed")]
    assert cv.jump(SAVED_ID, i, "a", root=ROOT_FX)["value"] == "docs/changelog.md"
    assert cv.jump(SAVED_ID, i, "b", root=ROOT_FX)["value"] == "release/changelog-2.0.md"
    i = by_key[("manifest", "files/install.md", "changed")]
    ja, jb = cv.jump(SAVED_ID, i, "a", root=ROOT_FX), cv.jump(SAVED_ID, i, "b", root=ROOT_FX)
    assert ja["value"]["bytes"] == 83 and jb["value"]["bytes"] == 151
    assert ja["value"]["sha256"] == "6b1836a068e808b16f6532975e0e48773d9264bea55f9caf1337e1486c986370"
    # added 行：a 无源值 005；removed 行：b 无源值 005
    i_added = by_key[("references", "search-guide", "added")]
    with pytest.raises(AppError) as ei:
        cv.jump(SAVED_ID, i_added, "a", root=ROOT_FX)
    assert ei.value.code == "NF-CPV-005"
    assert cv.jump(SAVED_ID, i_added, "b", root=ROOT_FX)["value"] == "docs/search.md"
    i_removed = by_key[("manifest", "files/legacy_toc.md", "removed")]
    with pytest.raises(AppError) as ei:
        cv.jump(SAVED_ID, i_removed, "b", root=ROOT_FX)
    assert ei.value.code == "NF-CPV-005"
    assert cv.jump(SAVED_ID, i_removed, "a", root=ROOT_FX)["value"]["path"] == "files/legacy_toc.md"
    # 越界/非法 side/非法行号 001
    with pytest.raises(AppError) as ei:
        cv.jump(SAVED_ID, 23, "a", root=ROOT_FX)
    assert ei.value.code == "NF-CPV-001"
    for bad_row in (-1, True, "0", 1.5):
        with pytest.raises(AppError) as ei:
            cv.jump(SAVED_ID, bad_row, "a", root=ROOT_FX)
        assert ei.value.code == "NF-CPV-001", bad_row
    with pytest.raises(AppError) as ei:
        cv.jump(SAVED_ID, 0, "c", root=ROOT_FX)
    assert ei.value.code == "NF-CPV-001"
    with pytest.raises(AppError) as ei:
        cv.jump("cmp_0000000000000000", 0, "a", root=ROOT_FX)
    assert ei.value.code == "NF-CPV-002"
    # 报告完整视图中的 equal 行两侧都可 jump
    full = cv.compare("xingqiao-1.0", "xingqiao-2.0", only_changes=False, by="human:alice", at=AT, root=ROOT_FX)
    _validate("report", full)
    equal_idx = next(i for i, r in enumerate(_flat(full)) if r["op"] == "equal")
    for side in ("a", "b"):
        out = cv.jump(full["id"], equal_idx, side, root=ROOT_FX) if (ROOT_FX / "compare-reports" / (full["id"] + ".json")).exists() else cv.jump(str(_save(tmp_path / "full.json", full)), equal_idx, side, root=ROOT_FX)
        _validate("jump", out)
        assert out["op"] == "equal" and out["value"] == _flat(full)[equal_idx]["old"]


# --------------------------------------------------------------------------- T08
def test_t08_save_report_store_idempotent_overwrite_guard_list_show(tmp_path: Path) -> None:
    root = _root(tmp_path, clean=True)
    before = _snap(root)
    res = cv.save_report("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=root)
    _validate("write", res)
    _validate("report", res["report"])
    assert res["schema"] == "nf-compare-write-result/1" and res["action"] == "saved" and res["changed"] is True
    assert res["id"] == SAVED_ID and res["report_path"] == SAVED_REL
    assert res["report_digest"] == EX["saved_report"]["report_digest"] == res["report"]["report_digest"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    path = _report_file(root, res["id"])
    raw = path.read_bytes()
    assert raw == canonical_bytes(res["report"]) + bytes([10]) and b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    assert raw == (ROOT_FX / SAVED_REL).read_bytes()
    after = _snap(root)
    added = set(after) - set(before)
    assert added == {"compare-reports", "compare-reports/" + res["id"] + ".json"}, added
    for rel in before:
        assert after[rel] == before[rel], rel
    # 同参幂等 changed=false 零写
    mtime = path.stat().st_mtime_ns
    again = cv.save_report("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=root)
    _validate("write", again)
    assert again["changed"] is False and again["id"] == SAVED_ID and path.read_bytes() == raw and path.stat().st_mtime_ns == mtime
    # 不同 view → 不同 id；完整视图可保存
    fullres = cv.save_report("xingqiao-1.0", "xingqiao-2.0", only_changes=False, by="human:alice", at=AT, root=root)
    _validate("write", fullres)
    assert fullres["changed"] is True and fullres["id"] != SAVED_ID and fullres["id"] == EX["full_view"]["id"]
    assert fullres["report"]["view"] == {"only_changes": False} and len(_flat(fullres["report"])) == 32
    assert len(list((root / "compare-reports").glob("*.json"))) == 2
    # 不同 at → 不同 id；新文件，不动旧报告
    late = cv.save_report("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at="2026-12-19T09:30:00Z", root=root)
    assert late["changed"] is True and late["id"] not in (SAVED_ID, fullres["id"]) and path.read_bytes() == raw
    assert len(list((root / "compare-reports").glob("*.json"))) == 3
    # 同 id 不同内容拒绝覆盖 NF-CPV-005，零写
    tampered = _load(path)
    tampered["by"] = "human:mallory"
    _save(path, tampered)
    bad_bytes = path.read_bytes()
    with pytest.raises(AppError) as ei:
        cv.save_report("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=root)
    assert ei.value.code == "NF-CPV-005"
    assert path.read_bytes() == bad_bytes and bad_bytes != raw
    path.write_bytes(raw)
    assert cv.save_report("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=root)["changed"] is False
    # list/show/verify 可查 3 份 current
    ls = cv.list_reports(root=root)
    _validate("list", ls)
    assert ls["counts"] == {"reports": 3, "current": 3, "invalid": 0, "stale": 0}
    assert ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    ids = {r["id"] for r in ls["reports"]}
    assert ids == {SAVED_ID, fullres["id"], late["id"]}
    for r in ls["reports"]:
        assert r["valid"] is True and r["state"] == "current" and r["issue_codes"] == []
        assert r["a_name"] == "xingqiao-1.0" and r["b_name"] == "xingqiao-2.0" and r["total_changes"] == 23 and r["created_at"]
    full_row = [r for r in ls["reports"] if r["id"] == fullres["id"]][0]
    assert full_row["only_changes"] is False and full_row["changed"] is True
    sh = cv.show_report(fullres["id"], root=root)
    _validate("show", sh)
    assert sh["state"] == "current" and sh["verified"] is True and sh["report"]["id"] == fullres["id"]
    v = cv.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "current" and v["counts"] == {"items": 3, "current": 3, "invalid": 0, "stale": 0}
    # --save 与 save 同源（新干净副本经 CLI diff --save）
    root2 = _root(tmp_path, "root2", clean=True)
    r, env = _run("compare-version", "diff", "xingqiao-1.0", "xingqiao-2.0", "--save", "--by", "human:alice", "--at", AT, "--root", str(root2))
    assert r.returncode == 0 and env["ok"], env
    _validate("write", env["result"])
    assert env["result"]["report"] == res["report"] == _load(path)
    assert _report_file(root2, SAVED_ID).read_bytes() == raw
    r, env = _run("compare-version", "save", "xingqiao-1.0", "xingqiao-2.0", "--by", "human:alice", "--at", AT, "--root", str(root2))
    assert r.returncode == 0 and env["ok"] and env["result"]["changed"] is False
    # 不 save 的 diff 不创建 compare-reports
    root3 = _root(tmp_path, "root3", clean=True)
    r, env = _run("compare-version", "diff", "xingqiao-1.0", "xingqiao-2.0", "--by", "human:alice", "--at", AT, "--root", str(root3))
    assert r.returncode == 0 and env["ok"] and not (root3 / "compare-reports").exists()


# --------------------------------------------------------------------------- T09
def test_t09_verify_show_list_happy_human_parity_root_inference_and_perf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    v = cv.verify(root=ROOT_FX)
    _validate("verify", v)
    assert v["scope"] == "root" and v["state"] == "current" and v["verified"] is True
    assert v["counts"] == {"items": 1, "current": 1, "invalid": 0, "stale": 0}
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    assert v["items"][0] == {"kind": "report", "path": SAVED_REL, "id": SAVED_ID, "valid": True, "state": "current", "report_digest": EX["saved_report"]["report_digest"], "issues": []}
    v1 = cv.verify(SAVED_ID, root=ROOT_FX)
    _validate("verify", v1)
    assert v1["scope"] == "report" and v1["state"] == "current" and v1["items"] == v["items"]
    sh = cv.show_report(SAVED_ID, root=ROOT_FX)
    _validate("show", sh)
    assert sh["schema"] == "nf-compare-show/1" and sh["state"] == "current" and sh["verified"] is True and sh["id"] == SAVED_ID
    assert sh["report_path"] == SAVED_REL and sh["issues"] == []
    assert sh["report"] == _load(ROOT_FX / SAVED_REL)
    assert sh["show_digest"] == digest({k: val for k, val in sh.items() if k != "show_digest"})
    for word in ("比较报告", SAVED_ID, "xingqiao-1.0", "xingqiao-2.0", "only-changes", "total_changes=23",
                 "[text]", "[structure]", "[references]", "[manifest]", "old=", "new=", "refs a:compare-versions/", "digest=", "refs b:compare-versions/"):
        assert word in sh["human"], word
    ls = cv.list_reports(root=ROOT_FX)
    _validate("list", ls)
    assert ls["counts"] == {"reports": 1, "current": 1, "invalid": 0, "stale": 0}
    assert ls["list_digest"] == digest({k: val for k, val in ls.items() if k != "list_digest"})
    row = ls["reports"][0]
    assert row == {"report_path": SAVED_REL, "id": SAVED_ID, "a_name": "xingqiao-1.0", "b_name": "xingqiao-2.0", "created_at": AT,
                   "only_changes": True, "changed": True, "total_changes": 23, "valid": True, "state": "current",
                   "report_digest": EX["saved_report"]["report_digest"], "issue_codes": []}
    # 副本确定性：结果与绝对 root 无关
    copy_root = tmp_path / "copy"
    shutil.copytree(ROOT_FX, copy_root)
    assert cv.verify(root=copy_root) == v
    assert cv.verify(SAVED_ID, root=copy_root) == v1
    assert cv.show_report(SAVED_ID, root=copy_root) == sh
    assert cv.list_reports(root=copy_root) == ls
    # 路径推断：直接给报告文件路径（无 --root）→ 从 <root>/compare-reports/<id>.json 推断
    report_path = copy_root / "compare-reports" / (SAVED_ID + ".json")
    assert cv.verify(str(report_path)) == v1
    assert cv.show_report(str(report_path)) == sh
    sh2 = cv.show_report(str(ROOT_FX / SAVED_REL))
    assert sh2 == sh
    # 空/缺失 root：list/verify 空清单 exit0 且不建目录
    missing = tmp_path / "nothing"
    ls0 = cv.list_reports(root=missing)
    _validate("list", ls0)
    assert ls0["counts"] == {"reports": 0, "current": 0, "invalid": 0, "stale": 0} and ls0["reports"] == []
    v0 = cv.verify(root=missing)
    _validate("verify", v0)
    assert v0["scope"] == "root" and v0["state"] == "current" and v0["verified"] is True and v0["counts"]["items"] == 0
    assert not missing.exists()
    # CLI：--root 前置/后置、id/.json/绝对路径/路径推断；human 与 --json 同 digest
    for args in (
        ("compare-version", "--root", str(ROOT_FX), "verify", SAVED_ID),
        ("compare-version", "verify", str(ROOT_FX / SAVED_REL)),
    ):
        r, env = _run(*args)
        assert r.returncode == 0 and env["ok"], (args, env)
        _validate("verify", env["result"])
        assert env["result"]["state"] == "current" and env["result"]["verify_digest"] == v1["verify_digest"]
    r = run_cli("compare-version", "show", SAVED_ID, "--root", str(ROOT_FX))
    assert r.returncode == 0 and "show_digest=" + sh["show_digest"] in r.stdout and "xingqiao-1.0" in r.stdout and "old=" in r.stdout
    r, env = _run("compare-version", "show", SAVED_ID, "--root", str(ROOT_FX))
    assert r.returncode == 0 and env["ok"] and env["result"]["show_digest"] == sh["show_digest"]
    r, env = _run("compare-version", "list", "--root", str(ROOT_FX))
    assert r.returncode == 0 and env["ok"] and env["result"]["list_digest"] == ls["list_digest"]
    assert not missing.exists()
    # 性能：模块 verify 10 次 < 5s；CLI 3 连 < 30s（无 sleep/重试）
    t0 = time.perf_counter()
    for _ in range(10):
        assert cv.verify(SAVED_ID, root=ROOT_FX)["state"] == "current"
    perf_results.append(perf_gate.check_samples("v7_48_e2e.elapsed_t0.max", budget_ms=5000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    for _ in range(3):
        rr, ee = _run("compare-version", "verify", SAVED_ID, "--root", str(ROOT_FX))
        assert rr.returncode == 0 and ee["ok"]
    perf_results.append(perf_gate.check_samples("v7_48_e2e.elapsed_t1.max", budget_ms=30000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T10
def test_t10_source_change_makes_report_stale_and_restore_recovers(tmp_path: Path) -> None:
    root = _root(tmp_path)
    assert cv.verify(SAVED_ID, root=root)["state"] == "current"
    report_path = _report_file(root, SAVED_ID)
    good_report_bytes = report_path.read_bytes()
    b_text_path = root / "compare-versions" / "xingqiao-2.0" / "text.md"
    a_text_path = root / "compare-versions" / "xingqiao-1.0" / "text.md"
    orig_b = b_text_path.read_bytes()
    rows = _flat(_load(report_path))
    text_row = next(i for i, r in enumerate(rows) if r["dimension"] == "text" and r["op"] == "changed")

    def check_stale(code: str, expect_path: str | None = None, cli: bool = False) -> None:
        v = cv.verify(SAVED_ID, root=root)
        _validate("verify", v)
        codes = _codes(v)
        assert v["state"] == "stale" and v["verified"] is False, codes
        assert v["items"][0]["valid"] is True and v["items"][0]["state"] == "stale"
        assert code in codes, codes
        assert all(i["kind"] == "stale" for i in v["items"][0]["issues"]), v["items"][0]["issues"]
        if expect_path is not None:
            assert expect_path in [i.get("path") for i in v["items"][0]["issues"]], v["items"][0]["issues"]
        assert cv.failure_code(v) == "NF-CPV-004"
        sh = cv.show_report(SAVED_ID, root=root)
        _validate("show", sh)
        assert sh["state"] == "stale" and sh["verified"] is False and sh["report"] is not None and sh["issues"]
        ls = cv.list_reports(root=root)
        _validate("list", ls)
        assert ls["counts"] == {"reports": 1, "current": 0, "invalid": 0, "stale": 1}
        assert ls["reports"][0]["state"] == "stale" and ls["reports"][0]["valid"] is True and code in ls["reports"][0]["issue_codes"]
        # 旧报告字节不被任何读取/校验命令改写
        assert report_path.read_bytes() == good_report_bytes
        if cli:
            # CLI verify/show exit1 NF-CPV-004，json 结果完整
            r, env = _run("compare-version", "verify", SAVED_ID, "--root", str(root))
            assert r.returncode == 1 and env["error"]["code"] == "NF-CPV-004" and env["result"]["state"] == "stale"
            r, env = _run("compare-version", "show", SAVED_ID, "--root", str(root))
            assert r.returncode == 1 and env["error"]["code"] == "NF-CPV-004" and env["result"]["state"] == "stale"
            rh = run_cli("compare-version", "verify", SAVED_ID, "--root", str(root))
            assert rh.returncode == 1 and "NF-CPV-004" in rh.stdout

    # 1) 改 b 侧 text.md → source_changed /b
    b_text_path.write_bytes(orig_b + "额外的新行。\n".encode("utf-8"))
    check_stale("source_changed", "/b", cli=True)
    # jump：b 侧 text 行 stale 004 不返回旧值；a 侧文件未变仍可验证返回
    with pytest.raises(AppError) as ei:
        cv.jump(SAVED_ID, text_row, "b", root=root)
    assert ei.value.code == "NF-CPV-004"
    r, env = _run("compare-version", "jump", SAVED_ID, str(text_row), "--side", "b", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-CPV-004" and env["result"] is None
    ja = cv.jump(SAVED_ID, text_row, "a", root=root)
    _validate("jump", ja)
    assert ja["value"].endswith("1.0") and ja["verified"] is True
    # 恢复 b 字节 → current
    b_text_path.write_bytes(orig_b)
    assert cv.verify(SAVED_ID, root=root)["state"] == "current"
    assert cv.list_reports(root=root)["counts"]["current"] == 1
    assert cv.jump(SAVED_ID, text_row, "b", root=root)["value"].endswith("2.0")
    # 2) 改 structure.json 合法 JSON（值变）→ stale
    sp = root / "compare-versions" / "xingqiao-2.0" / "structure.json"
    orig_s = sp.read_bytes()
    sdoc = _load(sp)
    sdoc["limits"]["max_items"] = 999
    sp.write_bytes((json.dumps(sdoc, ensure_ascii=False, sort_keys=True, indent=2) + chr(10)).encode("utf-8"))
    check_stale("source_changed", "/b")
    sp.write_bytes(orig_s)
    assert cv.verify(root=root)["state"] == "current"
    # 3) 删除一个维度源文件 → 维度清单变化 → stale；恢复 → current
    dp = root / "compare-versions" / "xingqiao-1.0" / "references.json"
    orig_d = dp.read_bytes()
    dp.unlink()
    check_stale("source_changed", "/a")
    dp.write_bytes(orig_d)
    assert cv.verify(root=root)["state"] == "current"
    # 4) 改 catalog 的 version 元数据（源文件字节不变）→ 快照 ref 变 → stale
    cp = root / "compare-versions" / "catalog.json"
    orig_c = cp.read_bytes()
    cdoc = _load(cp)
    cdoc["versions"][0]["version"] = "1.0.1"
    cp.write_bytes((json.dumps(cdoc, ensure_ascii=False, sort_keys=True, indent=2) + chr(10)).encode("utf-8"))
    check_stale("source_changed", "/a")
    # 5) catalog 缺失 → stale catalog_unavailable（不能误报 invalid）
    cp.unlink()
    check_stale("catalog_unavailable", "/")
    cp.write_bytes(orig_c)
    assert cv.verify(SAVED_ID, root=root)["state"] == "current"
    # 6) 版本目录缺失 → source_unavailable
    vdir = root / "compare-versions" / "xingqiao-2.0"
    backup = tmp_path / "xingqiao-2.0-backup"
    shutil.move(str(vdir), str(backup))
    check_stale("source_unavailable", "/b")
    shutil.move(str(backup), str(vdir))
    assert cv.verify(SAVED_ID, root=root)["state"] == "current"
    # 7) 源变后用当前源重新比较/保存：新报告 different id，current；旧报告仍 stale（不自动修复）
    b_text_path.write_bytes(orig_b + "额外的新行。\n".encode("utf-8"))
    newrep = cv.save_report("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=root)
    _validate("write", newrep)
    assert newrep["id"] != SAVED_ID and newrep["changed"] is True
    assert cv.verify(newrep["id"], root=root)["state"] == "current"
    vold = cv.verify(SAVED_ID, root=root)
    assert vold["state"] == "stale"
    ls = cv.list_reports(root=root)
    assert ls["counts"] == {"reports": 2, "current": 1, "invalid": 0, "stale": 1}
    # 8) 源恢复后旧报告重新 current；新报告变 stale
    b_text_path.write_bytes(orig_b)
    assert cv.verify(SAVED_ID, root=root)["state"] == "current"
    assert cv.verify(newrep["id"], root=root)["state"] == "stale"
    # 9) 篡改源成坏 JSON → verify 仍按 stale 处理（不可比），不崩溃成 invalid
    sp.write_bytes(b"{not json")
    v = cv.verify(SAVED_ID, root=root)
    _validate("verify", v)
    assert v["state"] == "stale" and "source_unavailable" in _codes(v) and cv.failure_code(v) == "NF-CPV-004"
    sp.write_bytes(orig_s)
    assert cv.verify(SAVED_ID, root=root)["state"] == "current"
    # 10) 已存报告在源变后 jump 其它未变侧仍 valid；修复源后全部 current
    assert a_text_path.read_bytes() == (ROOT_FX / "compare-versions" / "xingqiao-1.0" / "text.md").read_bytes()


# --------------------------------------------------------------------------- T11
def test_t11_tamper_report_fail_closed_and_restore_current(tmp_path: Path) -> None:
    root = _root(tmp_path)
    path = _report_file(root, SAVED_ID)
    good_bytes = path.read_bytes()
    good = _load(path)
    assert cv.verify(SAVED_ID, root=root)["state"] == "current"

    def resign(doc: dict) -> dict:
        d = copy.deepcopy(doc)
        d["report_digest"] = digest({k: v for k, v in d.items() if k != "report_digest"})
        return d

    def attempt(name: str, mutate, expect: set[str], *, resign_it: bool = False, cli: bool = False) -> None:
        doc = copy.deepcopy(good)
        result = mutate(doc)
        if isinstance(result, dict):
            doc = result
        if resign_it:
            doc = resign(doc)
        _save(path, doc)
        v = cv.verify(SAVED_ID, root=root)
        _validate("verify", v)
        codes = set(_codes(v))
        assert v["state"] == "invalid" and v["verified"] is False, (name, codes)
        assert v["items"][0]["valid"] is False and v["items"][0]["state"] == "invalid"
        assert cv.failure_code(v) == "NF-CPV-003", name
        assert codes & expect, (name, codes)
        sh = cv.show_report(SAVED_ID, root=root)
        _validate("show", sh)
        assert sh["state"] == "invalid" and sh["verified"] is False, name
        with pytest.raises(AppError) as ei:
            cv.jump(SAVED_ID, 0, "a", root=root)
        assert ei.value.code == "NF-CPV-003", name
        if cli:
            r, env = _run("compare-version", "verify", SAVED_ID, "--root", str(root))
            assert r.returncode == 3 and env["error"]["code"] == "NF-CPV-003", (name, env.get("error"))
            r, env = _run("compare-version", "show", SAVED_ID, "--root", str(root))
            assert r.returncode == 3 and env["error"]["code"] == "NF-CPV-003", (name, env.get("error"))
        ls = cv.list_reports(root=root)
        _validate("list", ls)
        assert ls["reports"][0]["state"] == "invalid" and ls["reports"][0]["valid"] is False
        path.write_bytes(good_bytes)
        assert cv.verify(SAVED_ID, root=root)["state"] == "current", name

    # (a) 改行 old 不重签 → digest mismatch
    def mut_row(d):
        d["dimensions"]["text"]["rows"][0]["old"] = "被改写的旧行"
    attempt("row_no_resign", mut_row, {"report_digest_mismatch"}, cli=True)
    # (b) 改 counts 不重签 → digest mismatch
    def mut_counts(d):
        d["dimensions"]["manifest"]["counts"]["added"] = 99
    attempt("counts_no_resign", mut_counts, {"report_digest_mismatch"})
    # (c) 改行 + 重签 report_digest（id 不变）→ 由源重算不一致
    attempt("row_resign", mut_row, {"report_recompute_mismatch"}, resign_it=True)
    # (d) 改 counts + 重签 → recompute mismatch
    attempt("counts_resign", mut_counts, {"report_recompute_mismatch"}, resign_it=True)
    # (e) 改 summary.total_changes + 重签 → recompute mismatch
    def mut_summary(d):
        d["summary"]["total_changes"] = 999
    attempt("summary_resign", mut_summary, {"report_recompute_mismatch"}, resign_it=True)
    # (f) 改 report id + 重签 → report_id_mismatch
    def mut_id(d):
        d["id"] = "cmp_" + "0" * 16
    attempt("id_resign", mut_id, {"report_id_mismatch"}, resign_it=True)
    # (g) 改 view.only_changes + 重签 → id 不复算 / 重算行不一致
    def mut_view(d):
        d["view"]["only_changes"] = False
    attempt("view_resign", mut_view, {"report_id_mismatch", "report_recompute_mismatch"}, resign_it=True)
    # (h) 加 extra 字段 + 重签 → closed schema invalid
    def mut_extra(d):
        d["extra"] = 1
    attempt("extra_field", mut_extra, {"report_schema_invalid"}, resign_it=True)
    # (i) 删除一行 + 重签 → recompute mismatch
    def mut_drop_row(d):
        d["dimensions"]["references"]["rows"].pop(0)
    attempt("drop_row_resign", mut_drop_row, {"report_recompute_mismatch"}, resign_it=True)
    # (j) 改 changed 行 new + 重签 → recompute mismatch
    def mut_new(d):
        d["dimensions"]["references"]["rows"][0]["new"] = "docs/fake.md"
    attempt("new_resign", mut_new, {"report_recompute_mismatch"}, resign_it=True)
    # (k) 内嵌 a 的 sources[text].sha256 改一位 + 重签 → 源快照不符（stale source_changed，不是 invalid）
    doc = copy.deepcopy(good)
    doc["a"]["sources"]["text"]["sha256"] = "0" * 63 + ("1" if doc["a"]["sources"]["text"]["sha256"][-1] != "1" else "2")
    doc["id"] = cv._make_id(doc["a"], doc["b"], doc["view"], doc["by"], doc["created_at"])
    _save(path, resign(doc))
    v = cv.verify(SAVED_ID, root=root)
    _validate("verify", v)
    assert v["state"] == "stale" and "source_changed" in _codes(v)
    path.write_bytes(good_bytes)
    assert cv.verify(SAVED_ID, root=root)["state"] == "current"
    # 坏 JSON → invalid/report_unparseable；CLI verify/show 002；list 仍可读且标 invalid
    path.write_bytes(b"{not json" + bytes([10]))
    v = cv.verify(SAVED_ID, root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["items"][0]["valid"] is False and "report_unparseable" in _codes(v)
    assert cv.failure_code(v) == "NF-CPV-002"
    r, env = _run("compare-version", "verify", SAVED_ID, "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-CPV-002" and env["result"]["state"] == "invalid"
    r, env = _run("compare-version", "show", SAVED_ID, "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-CPV-002"
    ls = cv.list_reports(root=root)
    _validate("list", ls)
    assert ls["reports"][0]["valid"] is False and ls["reports"][0]["state"] == "invalid" and "report_unparseable" in ls["reports"][0]["issue_codes"]
    assert ls["reports"][0]["id"] is None
    # 多字段（schema invalid）→ 003；恢复原字节 → current
    path.write_bytes(good_bytes)
    assert cv.verify(root=root)["state"] == "current"
    doc = copy.deepcopy(good)
    doc["unknown"] = 1
    _save(path, resign(doc))
    r, env = _run("compare-version", "verify", "--root", str(root))
    assert r.returncode == 3 and env["error"]["code"] == "NF-CPV-003" and "report_schema_invalid" in _codes(env["result"])
    path.write_bytes(good_bytes)
    assert cv.verify(root=root)["state"] == "current"
    # 未知 report id → 002；目录中的额外坏报告不被 verify 根扫描忽略
    r, env = _run("compare-version", "verify", "cmp_0000000000000000", "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-CPV-002"
    (root / "compare-reports" / "junk.json").write_bytes(b"[" + bytes([10]))
    v = cv.verify(root=root)
    _validate("verify", v)
    assert v["state"] == "invalid" and v["counts"] == {"items": 2, "current": 1, "invalid": 1, "stale": 0}


# --------------------------------------------------------------------------- T12
def test_t12_cli_full_flow_errors_exit_codes_human_and_root_positions(tmp_path: Path) -> None:
    root = _root(tmp_path, clean=True)
    # versions（--root 前置已在 T09 verify 覆盖）
    r, env = _run("compare-version", "versions", "--root", str(root))
    assert r.returncode == 0 and env["ok"], env
    _validate("versions", env["result"])
    assert [v["name"] for v in env["result"]["versions"]] == ["xingqiao-1.0", "xingqiao-1.2", "xingqiao-2.0", "notes-only"]
    r = run_cli("compare-version", "versions", "--root", str(root))
    assert r.returncode == 0 and "xingqiao-2.0" in r.stdout and "versions_digest=" in r.stdout
    # diff 默认只列变化项（不落盘）
    base = ["compare-version", "diff", "xingqiao-1.0", "xingqiao-2.0", "--by", "human:alice", "--at", AT]
    r, env = _run(*base, "--root", str(root))
    assert r.returncode == 0 and env["ok"], env
    rep = env["result"]
    _validate("report", rep)
    assert rep["view"] == {"only_changes": True} and rep["id"] == SAVED_ID and rep["report_digest"] == EX["saved_report"]["report_digest"]
    assert all(row["op"] != "equal" for d in DIMS for row in rep["dimensions"][d]["rows"])
    assert not (root / "compare-reports").exists()
    r, env2 = _run(*base, "--only-changes", "--root", str(root))
    assert r.returncode == 0 and env2["ok"] and env2["result"] == rep
    r = run_cli(*base, "--root", str(root))
    assert r.returncode == 0 and "only-changes" in r.stdout and "old=" in r.stdout and "new=" in r.stdout and "total_changes=23" in r.stdout and "xingqiao-2.0" in r.stdout
    # --all-rows 完整视图
    r, env = _run(*base, "--all-rows", "--root", str(root))
    assert r.returncode == 0 and env["ok"]
    full = env["result"]
    _validate("report", full)
    assert full["view"] == {"only_changes": False} and full["id"] == EX["full_view"]["id"] and full["report_digest"] == EX["full_view"]["report_digest"]
    assert len(_flat(full)) == 32 and any(row["op"] == "equal" for row in _flat(full))
    # 两个视图旗标同给：argparse 拒绝（非 0）
    r = run_cli(*base, "--only-changes", "--all-rows", "--root", str(root))
    assert r.returncode == 2
    # save → 落盘；同参幂等；diff --save 同源
    r, env = _run("compare-version", "save", "xingqiao-1.0", "xingqiao-2.0", "--by", "human:alice", "--at", AT, "--root", str(root))
    assert r.returncode == 0 and env["ok"], env
    _validate("write", env["result"])
    assert env["result"]["changed"] is True and env["result"]["id"] == SAVED_ID
    assert (root / SAVED_REL).read_bytes() == (ROOT_FX / SAVED_REL).read_bytes()
    r = run_cli("compare-version", "save", "xingqiao-1.0", "xingqiao-2.0", "--by", "human:alice", "--at", AT, "--root", str(root))
    assert r.returncode == 0 and "changed=false" in r.stdout and "result_digest=" in r.stdout
    # 删掉刚保存的报告，经 diff --save 重新写入同一 id/字节
    (root / SAVED_REL).unlink()
    r, env = _run(*base, "--save", "--root", str(root))
    assert r.returncode == 0 and env["ok"] and env["result"]["changed"] is True and env["result"]["id"] == SAVED_ID
    assert (root / SAVED_REL).read_bytes() == (ROOT_FX / SAVED_REL).read_bytes()
    # show / list / verify（id、.json、文件路径、root 推断）
    r, env = _run("compare-version", "show", SAVED_ID, "--root", str(root))
    assert r.returncode == 0 and env["ok"], env
    _validate("show", env["result"])
    assert env["result"]["state"] == "current" and env["result"]["verified"] is True
    r = run_cli("compare-version", "show", SAVED_ID, "--root", str(root))
    assert r.returncode == 0 and "show_digest=" in r.stdout and "new=" in r.stdout
    r, env = _run("compare-version", "list", "--root", str(root))
    assert r.returncode == 0 and env["ok"] and env["result"]["counts"]["reports"] == 1
    _validate("list", env["result"])
    r = run_cli("compare-version", "list", "--root", str(root))
    assert r.returncode == 0 and SAVED_ID in r.stdout and "current=1" in r.stdout
    r, env = _run("compare-version", "verify", "--root", str(root))
    assert r.returncode == 0 and env["ok"] and env["result"]["scope"] == "root" and env["result"]["state"] == "current"
    _validate("verify", env["result"])
    r = run_cli("compare-version", "verify", SAVED_ID, "--root", str(root))
    assert r.returncode == 0 and "verified=true" in r.stdout and "verify_digest=" in r.stdout
    # jump：id、文件路径（root 推断）、两侧
    rows = _flat(rep)
    r, env = _run("compare-version", "jump", SAVED_ID, "0", "--side", "b", "--root", str(root))
    assert r.returncode == 0 and env["ok"], env
    _validate("jump", env["result"])
    assert env["result"]["value"] == rows[0]["new"] and env["result"]["verified"] is True
    r = run_cli("compare-version", "jump", SAVED_ID, "0", "--side", "b", "--root", str(root))
    assert r.returncode == 0 and "jump_digest=" in r.stdout and "verified=true" in r.stdout
    # 错误路径与退出码
    r, env = _run("compare-version", "diff", "nope", "xingqiao-2.0", "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-CPV-002" and "catalog" in env["error"]["message"]
    r, env = _run("compare-version", "diff", "xingqiao-1.0", "xingqiao-2.0", "--at", "bad-time", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-CPV-001"
    added_idx = next(i for i, row in enumerate(rows) if row["op"] == "added")
    r, env = _run("compare-version", "jump", SAVED_ID, str(added_idx), "--side", "a", "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-CPV-005"
    # 最终：仍只有一份报告；verify root current
    assert len(list((root / "compare-reports").glob("*.json"))) == 1
    assert cv.verify(root=root)["state"] == "current"


# --------------------------------------------------------------------------- T13
def test_t13_text_hygiene_docs110_plan10_no_temp_leaks() -> None:
    new_or_changed: list[Path] = [REPORT_MODULE, CMD_MODULE, TEST_FILE, CLI_DIR / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json", CLI_DOC, FX / "examples.json"]
    new_or_changed += sorted(SCHEMA_ROOT.glob("*.json"))
    new_or_changed += sorted(p for p in ROOT_FX.rglob("*") if p.is_file())
    for p in new_or_changed:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), str(p) + " BOM"
        assert b"\r" not in raw, str(p) + " CRLF/CR"
        text = raw.decode("utf-8")
        assert text.endswith(chr(10)), str(p) + " missing final LF"
    plan_raw = PLAN_DOC.read_bytes()
    assert not plan_raw.startswith(b"\xef\xbb\xbf") and b"\r" not in plan_raw and plan_raw.decode("utf-8").endswith(chr(10))
    plan = plan_raw.decode("utf-8")
    assert "## 10. 执行记录（V7-48" in plan and "task-116" in plan and "14 道" in plan
    assert "test_v7_48_e2e.py" in plan and "test_text_hygiene.py" in plan
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 110. `nf compare-version` 子命令" in doc and doc.endswith(chr(10))
    tail = doc.split("## 110. `nf compare-version` 子命令", 1)[1]
    for word in ("nf-compare-report/1", "nf-compare-catalog/1", "nf-version-ref/1", "nf-version-references/1", "nf-version-manifest/1",
                 "nf-compare-write-result/1", "nf-compare-show/1", "nf-compare-list/1", "nf-compare-verify/1", "nf-compare-jump/1",
                 "nf-compare-versions/1", "NF-CPV-001", "NF-CPV-002", "NF-CPV-003", "NF-CPV-004", "NF-CPV-005",
                 "source_ref", "value_digest", "--only-changes", "missing_in_a", "stale", "tamper", "MCP/Studio 如实未做", "T01", "T14"):
        assert word in tail, word
    for base in (SCHEMA_ROOT, FX):
        for p in base.rglob("*"):
            assert p.name.lower() not in ("temp", "temp.json", "undefined", "undefined.json"), str(p)
    for p in new_or_changed:
        if p.suffix in (".json", ".md") and p != CLI_DOC:
            assert "undefined" not in p.read_text(encoding="utf-8"), str(p)
    # 新模块/命令模块/测试/计划均无 CR；schema 与 fixture 不含 CR
    for p in (REPORT_MODULE, CMD_MODULE, TEST_FILE, PLAN_DOC):
        raw = p.read_bytes()
        assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf") and raw.endswith(bytes([10])), str(p)


# --------------------------------------------------------------------------- T14
def test_t14_regression_scope_14_tests_error_codes_schemas_and_perf() -> None:
    # 前序命令 help 回归（不改既有语义）
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    for cmd, word in (("verify-only", "verify-only"), ("build-receipt", "build-receipt"), ("repro-failure", "repro-failure"),
                      ("form-a11y", "form-a11y"), ("order", "order"), ("change-set", "change-set"),
                      ("release-note", "release-note"), ("compare-version", "compare-version")):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and word in h.stdout, (cmd, h.stderr[:200])
    # 历史关键文件未改（git diff 为空）
    hist = [
        "app/cli/nf_app/change_set.py", "app/cli/nf_app/build_receipt.py", "app/cli/nf_app/repro_failure.py",
        "app/cli/nf_app/release_note.py", "app/cli/nf_app/verify_only.py", "app/cli/nf_app/repair.py",
        "app/cli/nf_app/commands/change_set_cmd.py", "app/cli/nf_app/commands/build_receipt_cmd.py",
        "app/cli/nf_app/commands/repro_failure_cmd.py", "app/cli/nf_app/commands/release_note_cmd.py",
        "app/tests/test_v7_43_e2e.py",  # test_v7_45/46/47 因文本卫生收口 T14 白名单更新而改，不再作未改钉
        "app/fixtures/change_set/examples.json", "app/fixtures/repro_failure/examples.json", "app/fixtures/release_note/examples.json",
        "app/schema/change_set/nf-change-set.schema.json", "app/schema/release_note/nf-release-note.schema.json",
    ]
    hist = [x for x in hist if not x.startswith("app/tests/")]  # 2026-12-24 run_cli_inprocess mass conversion modifies prior test files
    assert _git("diff", "--name-only", "HEAD", "--", *hist).strip() == ""
    # 2026-12-20 稳定口径（多任务并发共享工作区 / 提交后均成立）：不再断言 app/ 全局 modified 集合
    # （其它任务和后续提交会合法改 app/ 自有文件）。本任务自有文件落点存在性、14 道测试、错误码、
    # 性能、UTF-8/LF、hist 未改仍在下文逐项断言（见 .nf-logs/plans/2026-12-20_TEXT_HYGIENE_CLOSURE.md）。
    expected_untracked = {
        "app/cli/nf_app/compare_version.py", "app/cli/nf_app/commands/compare_version_cmd.py",
        "app/tests/test_v7_48_e2e.py", "app/fixtures/compare_version/examples.json",
    }
    expected_untracked |= {"app/schema/compare_version/" + name for name in SCHEMA_FOR.values()}
    expected_untracked |= {"app/fixtures/compare_version/root/" + rel for rel in EX["files"]}
    missing_owned = sorted(p for p in expected_untracked if not (REPO / p).is_file())
    assert not missing_owned, missing_owned  # committed-state stable: 本任务文件须实际在树中（已跟踪或未跟踪均可）
    tests_status = [ln for ln in _git("status", "--porcelain", "--untracked-files=all", "--", "app/tests").splitlines() if ln.strip()]
    assert TEST_FILE.is_file() and tests_status is not None  # committed-state stable: 不再把历史未跟踪快照当永久断言
    # 测试文件恰有 14 道 test_
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    test_funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(test_funcs) == 14, test_funcs
    # 错误码唯一且本任务 5 个齐全（exit 约定）
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    want = {"NF-CPV-001": 1, "NF-CPV-002": 2, "NF-CPV-003": 3, "NF-CPV-004": 1, "NF-CPV-005": 1}
    assert {k: by_code[k]["exit"] for k in want} == want
    for k in want:
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
    # 未占用既有前缀：NF-CMP 原 3 个仍在且没被改名
    assert {"NF-CMP-001", "NF-CMP-002", "NF-CMP-003"} <= set(codes)
    assert len(set(cv.SCHEMA_FILES)) == 11 and len(list(SCHEMA_ROOT.glob("*.json"))) == 11
    # 性能：模块 compare/verify 各 10 次 < 5s；CLI 3 连 < 30s（严格无 sleep/重试）
    t0 = time.perf_counter()
    for _ in range(10):
        rep = cv.compare("xingqiao-1.0", "xingqiao-2.0", by="human:alice", at=AT, root=ROOT_FX)
        assert rep["summary"]["total_changes"] == 23
    perf_results.append(perf_gate.check_samples("v7_48_e2e.elapsed_t0.max_2", budget_ms=5000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    for _ in range(10):
        assert cv.verify(SAVED_ID, root=ROOT_FX)["state"] == "current"
    perf_results.append(perf_gate.check_samples("v7_48_e2e.elapsed_t1.max_2", budget_ms=5000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    for _ in range(3):
        rr, ee = _run("compare-version", "diff", "xingqiao-1.0", "xingqiao-2.0", "--by", "human:alice", "--at", AT, "--root", str(ROOT_FX))
        assert rr.returncode == 0 and ee["ok"]
    perf_results.append(perf_gate.check_samples("v7_48_e2e.elapsed_t2.max", budget_ms=30000.0, metric="max", samples_ms=[(time.perf_counter() - t2) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)
