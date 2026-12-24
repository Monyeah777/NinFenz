"""第二批 V7 CLI 局部缺口闭环（2026-12-20 debt-microcli）：V7-38 i18n source/termbase/TM 创建、
V7-44 verify-only manifest-generate/manifest-import、V7-81 schema-gen form-html、V7-78 adapter-matrix test-report。

覆盖：closed schema/fixtures、写闸/坏草稿零写/幂等/冲突不覆盖、读/写边界、与既有 build/verify/import 的真实衔接、docs/plan/LF hygiene。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import adapter_matrix as am  # noqa: E402
from nf_app import i18n as i18n  # noqa: E402
from nf_app import schema_gen as sg  # noqa: E402
from nf_app import schema_gen_html as sgh  # noqa: E402
from nf_app import verify_only as vo  # noqa: E402
from nf_app import verify_only_manifest as vom  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

FX2 = REPO / "app" / "fixtures" / "v7_cli_gaps_batch2"
DRAFTS2 = FX2 / "i18n-drafts"
I18N_FX = REPO / "app" / "fixtures" / "i18n" / "root"
SG_FX = REPO / "app" / "fixtures" / "schema_gen" / "release_note"
AMX_FX = REPO / "app" / "fixtures" / "adapter_matrix"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLANS = REPO / ".nf-logs" / "plans"

NEW_SCHEMAS = {
    "i18n": ["nf-i18n-asset-create-result.schema.json"],
    "adapter_matrix": ["nf-adapter-matrix-test-report.schema.json"],
    "schema_gen": ["nf-schema-gen-form-html.schema.json"],
}
NEW_MODULES = [
    "app/cli/nf_app/i18n_create.py",
    "app/cli/nf_app/commands/i18n_create_cmd.py",
    "app/cli/nf_app/verify_only_manifest.py",
    "app/cli/nf_app/commands/verify_only_manifest_cmd.py",
    "app/cli/nf_app/schema_gen_html.py",
    "app/cli/nf_app/commands/schema_gen_html_cmd.py",
]
VALIDATORS: dict[str, Draft202012Validator] = {}


def _v(path: Path) -> Draft202012Validator:
    key = str(path)
    if key not in VALIDATORS:
        schema = loads_strict(path.read_bytes())
        Draft202012Validator.check_schema(schema)
        VALIDATORS[key] = Draft202012Validator(schema)
    return VALIDATORS[key]


def _validate(rel_schema: str, obj) -> None:
    path = SCHEMA_DIR / rel_schema
    errs = sorted(_v(path).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (rel_schema, [(list(e.absolute_path), e.message[:200]) for e in errs][:5])


def _run(*args: str, stdin: bytes | None = None):
    r = run_cli(*args, "--json", stdin=stdin)
    return r, r.envelope()


def _snap(root: Path) -> dict:
    if not root.exists():
        return {}
    out: dict = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = ("dir",) if p.is_dir() else ("file", p.read_bytes())
    return out


def _draft(name: str) -> dict:
    return json.loads((DRAFTS2 / name).read_text(encoding="utf-8"))


def _write_canonical(path: Path, obj) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = canonical_bytes(obj) + b"\n"
    path.write_bytes(raw)
    return raw


def _closed(node, path: str = "#", cond: bool = False) -> None:
    if isinstance(node, dict):
        if not cond and (node.get("type") == "object" or "properties" in node):
            ap = node.get("additionalProperties")
            assert ap is False or isinstance(ap, dict), "open object at " + path
        for k, v in node.items():
            _closed(v, path + "/" + str(k), cond or k in {"$defs"})
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _closed(v, path + "/" + str(i), cond)


# --------------------------------------------------------------------------- T01
def test_b2_t01_schemas_docs_plan_pure_and_help() -> None:
    for sub, names in NEW_SCHEMAS.items():
        for name in names:
            p = SCHEMA_DIR / sub / name
            raw = p.read_bytes()
            assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n"), p
            schema = json.loads(raw.decode("utf-8"))
            Draft202012Validator.check_schema(schema)
            assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema", name
            _closed(schema)
    amx = json.loads((SCHEMA_DIR / "adapter_matrix" / "nf-adapter-matrix-test-report.schema.json").read_text(encoding="utf-8"))
    assert set(amx["required"]) == set(amx["properties"]) and amx["additionalProperties"] is False
    clips = {
        "i18n": "nf-i18n-asset-create-result/1",
        "verify-only": "manifest-generate",
        "schema-gen": "nf-schema-gen-form-html/1",
        "adapter-matrix": "nf-adapter-matrix-test-report/1",
    }
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    for cmd, token in clips.items():
        assert token in cli_text, (cmd, token)
    assert "manifest-import" in cli_text and "source-create" in cli_text and "termbase-create" in cli_text
    assert "tm-create" in cli_text and "form-html" in cli_text and "test-report" in cli_text
    for fname in ["2026-12-15_V7-38_MULTILINGUAL_SAME_SOURCE_TOP_BENCHMARK.md",
                  "2026-12-15_V7-44_VERIFY_ONLY_TOP_BENCHMARK.md",
                  "2026-12-15_V7-81_DECLARATIVE_SCHEMA_GENERATOR_TOP_BENCHMARK.md",
                  "2026-12-15_V7-78_ADAPTER_COMPATIBILITY_MATRIX_TOP_BENCHMARK.md"]:
        plan = (PLANS / fname).read_text(encoding="utf-8")
        assert "10.1 局部缺口补齐（2026-12-20，debt-microcli 第二批）" in plan, fname
    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in ec["codes"]]
    assert len(codes) == len(set(codes))
    for cmd, verb in [("i18n", "source-create"), ("i18n", "termbase-create"), ("i18n", "tm-create"),
                      ("verify-only", "manifest-generate"), ("verify-only", "manifest-import"),
                      ("schema-gen", "form-html"), ("adapter-matrix", "test-report")]:
        r = run_cli(cmd, verb, "--help")
        assert r.returncode == 0, (cmd, verb, r.stderr)
    for rel in NEW_MODULES + [
        "app/generic_does_not_exist"
    ][:-1]:
        data = (REPO / rel).read_bytes()
        assert data and not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data and data.endswith(b"\n"), rel
    for p in sorted(DRAFTS2.glob("*.json")):
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n"), p


# --------------------------------------------------------------------------- T02
def test_b2_t02_i18n_asset_create_gate_validation_idempotent_conflict_and_build(tmp_path: Path) -> None:
    root = tmp_path / "root"
    src_path = DRAFTS2 / "source.json"
    tb_path = DRAFTS2 / "termbase.json"
    tm_path = DRAFTS2 / "tm.json"
    src_draft = _draft("source.json")
    r, env = _run("i18n", "source-create", str(src_path), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-I18N-004" and not root.exists()
    r, env = _run("i18n", "source-create", str(src_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    res = env["result"]
    _validate("i18n/nf-i18n-asset-create-result.schema.json", res)
    assert res["action"] == "source-create" and res["kind"] == "source" and res["id"] == "isrc_intro"
    assert res["written"] is True and res["idempotent"] is False and res["items"] == len(src_draft["segments"])
    assert res["digest"] == i18n._source_digest(src_draft) == res["digest"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    spath = root / "i18n-sources" / "isrc_intro.json"
    doc = loads_strict(spath.read_bytes())
    _validate("i18n/nf-i18n-source.schema.json", doc)
    assert spath.read_bytes() == canonical_bytes(doc) + b"\n"
    assert doc["source_digest"] == digest({k: v for k, v in doc.items() if k != "source_digest"})
    before = _snap(root)
    r, env = _run("i18n", "source-create", str(src_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["idempotent"] is True and env["result"]["written"] is False
    assert _snap(root) == before
    # conflict (same id/different source) → NF-I18N-007 zero write
    d = copy.deepcopy(src_draft)
    d["segments"][0]["text"] = d["segments"][0]["text"] + "（改）"
    d["source_digest"] = i18n._source_digest(d)
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    p = bad_dir / "conflict.json"
    _write_canonical(p, d)
    r, env = _run("i18n", "source-create", str(p), "--root", str(root), "--confirm")
    assert r.returncode == 3 and env["error"]["code"] == "NF-I18N-007" and _snap(root) == before
    # bad drafts → NF-I18N-001 zero write
    cases = []
    d = copy.deepcopy(src_draft); d.pop("segments"); cases.append(("missing", d))
    d = copy.deepcopy(src_draft); d["extra"] = 1; cases.append(("extra", d))
    d = copy.deepcopy(src_draft); d["source_digest"] = "0" * 64; cases.append(("digest", d))
    d = copy.deepcopy(src_draft); d["segments"][0]["id"] = d["segments"][1]["id"]; d["source_digest"] = i18n._source_digest(d); cases.append(("dup-seg", d))
    for name, obj in cases:
        p = bad_dir / (name + ".json")
        _write_canonical(p, obj)
        r, env = _run("i18n", "source-create", str(p), "--root", str(root), "--confirm")
        assert r.returncode == 1 and env["error"]["code"] == "NF-I18N-001", (name, r.stdout)
        assert _snap(root) == before, name
    (bad_dir / "broken.json").write_bytes(b"{bad")
    r, env = _run("i18n", "source-create", str(bad_dir / "broken.json"), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-I18N-001" and _snap(root) == before
    r, env = _run("i18n", "source-create", str(tmp_path / "nope.json"), "--root", str(root), "--confirm")
    assert r.returncode == 2 and env["error"]["code"] == "NF-I18N-002" and _snap(root) == before
    # termbase + tm via file/stdin, auto digest, idempotent, conflict, bad digest
    r, env = _run("i18n", "termbase-create", str(tb_path), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-I18N-004"
    r, env = _run("i18n", "termbase-create", str(tb_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["kind"] == "termbase" and env["result"]["locale"] == "en-US"
    _validate("i18n/nf-i18n-asset-create-result.schema.json", env["result"])
    tb = loads_strict((root / "i18n-terms" / "en-US.json").read_bytes())
    _validate("i18n/nf-i18n-termbase.schema.json", tb)
    assert tb["termbase_digest"] == i18n._termbase_digest(tb) == env["result"]["digest"]
    before2 = _snap(root)
    r, env = _run("i18n", "termbase-create", str(tb_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["idempotent"] is True and _snap(root) == before2
    tm_draft = _draft("tm.json")
    r, env = _run("i18n", "tm-create", str(tm_path), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-I18N-004"
    r, env = _run("i18n", "tm-create", "-", "--root", str(root), "--confirm",
                  stdin=(json.dumps(tm_draft, ensure_ascii=False) + "\n").encode("utf-8"))
    assert r.returncode == 0 and env["result"]["kind"] == "tm" and env["result"]["locale"] == "en-US", r.stdout
    _validate("i18n/nf-i18n-asset-create-result.schema.json", env["result"])
    tm = loads_strict((root / "i18n-tm" / "en-US.json").read_bytes())
    _validate("i18n/nf-i18n-tm.schema.json", tm)
    assert tm["tm_digest"] == i18n._tm_digest(tm) == env["result"]["digest"]
    d = copy.deepcopy(tm_draft); d["entries"][0]["target_text"] = "changed"; d["tm_digest"] = i18n._tm_digest(d)
    p = bad_dir / "tm_conflict.json"; _write_canonical(p, d)
    before3 = _snap(root)
    r, env = _run("i18n", "tm-create", str(p), "--root", str(root), "--confirm")
    assert r.returncode == 3 and env["error"]["code"] == "NF-I18N-007" and _snap(root) == before3
    d = copy.deepcopy(_draft("termbase.json")); d["termbase_digest"] = "0" * 64
    p = bad_dir / "tb_bad_digest.json"; _write_canonical(p, d)
    r, env = _run("i18n", "termbase-create", str(p), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-I18N-001" and _snap(root) == before3
    # existing translation import + verify against created assets
    tr_path = I18N_FX / "i18n-translations" / "isrc_intro.en-US.json"
    r, env = _run("i18n", "import", str(tr_path), "--root", str(root), "--confirm")
    assert r.returncode == 0, r.stdout
    r, env = _run("i18n", "verify", "isrc_intro", "en-US", "--root", str(root))
    assert r.returncode in (0, 1) and env["result"]["verified"] is True, r.stdout
    assert env["result"]["counts"]["sources"] == 1 and env["result"]["counts"]["termbases"] == 1
    assert env["result"]["counts"]["tms"] == 1 and env["result"]["counts"]["translations"] == 1
    if r.returncode == 1:
        assert env["error"]["code"] == "NF-I18N-005" and env["result"]["complete"] is False
    r, env = _run("i18n", "status", "isrc_intro", "en-US", "--root", str(root))
    assert r.returncode == 0 and env["result"]["state"] in ("current", "missing", "stale")


# --------------------------------------------------------------------------- T03
def test_b2_t03_verify_only_manifest_generate_import_and_verify(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "pack").mkdir(parents=True)
    (root / "other").mkdir()
    (root / "pack" / "a.txt").write_bytes(b"hello")
    (root / "pack" / "b.txt").write_bytes(b"world")
    (root / "other" / "c.txt").write_bytes(b"skip me")
    before = _snap(root)
    r, env = _run("verify-only", "manifest-generate", "--root", str(root), "--scope", "pack")
    assert r.returncode == 1 and env["error"]["code"] == "NF-VFY-001" and _snap(root) == before
    r, env = _run("verify-only", "manifest-generate", "--root", str(root), "--scope", "pack", "--confirm")
    assert r.returncode == 0, r.stdout
    m1 = env["result"]
    _validate("verify_only/nf-verify-only-manifest.schema.json", m1)
    assert m1["schema"] == "nf-verify-only-manifest/1" and m1["scope"] == "pack"
    assert [f["path"] for f in m1["files"]] == ["pack/a.txt", "pack/b.txt"]
    assert m1["files"][0]["sha256"] == sha256_hex(b"hello") and m1["files"][0]["bytes"] == 5
    assert m1["id"] == vo.manifest_id(m1) and m1["manifest_digest"] == vo.manifest_digest(m1)
    mp = root / "verify-only" / "manifests" / (m1["id"] + ".json")
    assert mp.is_file() and mp.read_bytes() == canonical_bytes(m1) + b"\n"
    r, env = _run("verify-only", "verify", m1["id"], "--root", str(root))
    assert r.returncode == 0 and env["result"]["overall"] == "valid", r.stdout
    assert [it["path"] for it in env["result"]["items"]] == ["pack/a.txt", "pack/b.txt"]
    # root scope auto-excludes verify-only store; --exclude other
    r, env = _run("verify-only", "manifest-generate", "--root", str(root), "--exclude", "other", "--confirm")
    assert r.returncode == 0, r.stdout
    m2 = env["result"]
    _validate("verify_only/nf-verify-only-manifest.schema.json", m2)
    assert m2["scope"] == "." and m2["exclude"] == ["other", "verify-only"]
    assert [f["path"] for f in m2["files"]] == ["pack/a.txt", "pack/b.txt"]
    r, env = _run("verify-only", "verify", m2["id"], "--root", str(root))
    assert r.returncode == 0 and env["result"]["overall"] == "valid", r.stdout
    # --out explicit file is written, outside root does not pollute manifest
    outp = tmp_path / "explicit-manifest.json"
    r, env = _run("verify-only", "manifest-generate", "--root", str(root), "--scope", "other", "--out", str(outp), "--confirm")
    assert r.returncode == 0 and outp.is_file()
    assert loads_strict(outp.read_bytes()) == env["result"] and outp.read_bytes() == canonical_bytes(env["result"]) + b"\n"
    # failures: missing root, bad scope
    r, env = _run("verify-only", "manifest-generate", "--root", str(tmp_path / "no-root"), "--confirm")
    assert r.returncode == 2 and env["error"]["code"] == "NF-VFY-002"
    r, env = _run("verify-only", "manifest-generate", "--root", str(root), "--scope", "../x", "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-VFY-001"
    # import: gate, stdin, verify against matching files, tamper/unsafe fail-closed
    root2 = tmp_path / "root2"
    raw = canonical_bytes(m1) + b"\n"
    r, env = _run("verify-only", "manifest-import", "-", "--root", str(root2), "--confirm", stdin=raw)
    assert r.returncode == 0 and env["result"] == m1, r.stdout
    assert (root2 / "verify-only" / "manifests" / (m1["id"] + ".json")).read_bytes() == raw
    r, env = _run("verify-only", "verify", m1["id"], "--root", str(root2))
    assert r.returncode == 1 and env["error"]["code"] == "NF-VFY-004"
    shutil.copytree(root / "pack", root2 / "pack")
    r, env = _run("verify-only", "verify", m1["id"], "--root", str(root2))
    assert r.returncode == 0 and env["result"]["overall"] == "valid", r.stdout
    root3 = tmp_path / "root3"
    r, env = _run("verify-only", "manifest-import", "-", "--root", str(root3), "--confirm", stdin=raw)
    assert r.returncode == 0
    before_import = _snap(root3)
    r, env = _run("verify-only", "manifest-import", "-", "--root", str(root3), "--confirm", stdin=raw)
    assert r.returncode == 0 and _snap(root3) == before_import
    bad = copy.deepcopy(m1); bad["manifest_digest"] = "0" * 64
    badp = tmp_path / "bad-manifest.json"; _write_canonical(badp, bad)
    r, env = _run("verify-only", "manifest-import", str(badp), "--root", str(root3), "--confirm")
    assert r.returncode == 3 and env["error"]["code"] == "NF-VFY-003" and _snap(root3) == before_import
    bad = copy.deepcopy(m1); bad["files"][0]["path"] = "../evil.txt"; bad = vo.seal_manifest(bad)
    _write_canonical(badp, bad)
    r, env = _run("verify-only", "manifest-import", str(badp), "--root", str(root3), "--confirm")
    assert r.returncode == 3 and env["error"]["code"] == "NF-VFY-003" and _snap(root3) == before_import
    r, env = _run("verify-only", "manifest-import", str(tmp_path / "nope.json"), "--root", str(root3), "--confirm")
    assert r.returncode == 2 and env["error"]["code"] == "NF-VFY-002" and _snap(root3) == before_import
    r, env = _run("verify-only", "manifest-import", str(badp), "--root", str(tmp_path / "root4"))
    assert r.returncode == 1 and env["error"]["code"] == "NF-VFY-001" and not (tmp_path / "root4").exists()


# --------------------------------------------------------------------------- T04
def test_b2_t04_schema_gen_form_html_deterministic_escaped_out_and_regressions(tmp_path: Path) -> None:
    before = _snap(SG_FX)
    r, env = _run("schema-gen", "form-html", "--project", str(SG_FX))
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    res = env["result"]
    _validate("schema_gen/nf-schema-gen-form-html.schema.json", res)
    assert res["schema"] == "nf-schema-gen-form-html/1" and res["id"] == sg._load_inputs(str(SG_FX), None, None)[4]["id"]
    html = res["html"]
    assert html.startswith("<!DOCTYPE html>\n<!-- nf-schema-gen-form-html/1 source_digest=")
    assert 'data-nf-no-backend="true"' in html and "静态 HTML 表单" in html
    assert "<fieldset>" in html and "<legend>" in html and 'type="checkbox"' in html
    assert "<textarea" in html or "<select" in html
    assert res["html_sha256"] == sha256_hex(html.encode("utf-8")) and res["html_bytes"] == len(html.encode("utf-8"))
    assert "out" not in res
    assert res["result_digest"] == sg._digest_lf({k: v for k, v in res.items() if k != "result_digest"})
    r2, env2 = _run("schema-gen", "form-html", "--project", str(SG_FX))
    assert r2.returncode == 0 and env2["result"] == res
    assert _snap(SG_FX) == before, "form-html 只读时不得写 fixture/generated"
    outp = tmp_path / "form.html"
    r, env = _run("schema-gen", "form-html", "--project", str(SG_FX), "--out", str(outp))
    assert r.returncode == 0 and env["result"]["out"] == str(outp.resolve())
    assert outp.read_bytes() == html.encode("utf-8")
    r, env = _run("schema-gen", "form-html", "--project", str(SG_FX), "--out", str(tmp_path))
    assert r.returncode == 2 and env["error"]["code"] == "NF-SCG-001"
    # 静态 HTML 转义 + 已存在 generated 时不影响结果
    obj = json.loads((SG_FX / "schema.json").read_text(encoding="utf-8"))
    obj["description"] = '说明 <script>alert("x")</script> & 更多'
    src2 = tmp_path / "schema.json"
    _write_canonical(src2, obj)
    res2 = sgh.form_html(source=str(src2))
    _validate("schema_gen/nf-schema-gen-form-html.schema.json", res2)
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; 更多" in res2["html"]
    assert "<script>" not in res2["html"]
    assert res2["source_digest"] == sha256_hex(src2.read_bytes())
    # generated/ 仍可正常 check（不改已有语义）
    chk = sg.check(project=str(SG_FX))
    assert chk["schema"] == "nf-schema-gen-check/1"


# --------------------------------------------------------------------------- T05
def test_b2_t05_adapter_matrix_test_report_evidence_digest_and_tamper(tmp_path: Path) -> None:
    before = _snap(AMX_FX)
    rep = am.test_report()
    _validate("adapter_matrix/nf-adapter-matrix-test-report.schema.json", rep)
    assert rep["schema"] == "nf-adapter-matrix-test-report/1" and rep["execution"] == "real_adapter"
    assert rep["checks"] == ["matrix-integrity", "sample-digests", "adapter-execution"]
    assert rep["cases"] == {"total": 8, "passed": 6, "failed": 1, "not_tested": 1}
    assert rep["summary"] == {"pass": 4, "fail": 1, "not_tested": 2}
    # 默认夹具无匹配 markdown/docx/html 的真 adapter：诚实 not_tested，不再按声明伪造 passed
    assert rep["verdict"] == "not_tested" and len(rep["adapters"]) == 7
    assert rep["real"] == {"total": 8, "executed": 0, "passed": 0, "failed": 0, "not_tested": 8}
    rows = {r["id"]: r for r in rep["adapters"]}
    assert rows["md-export"]["tested_status"] == "pass" and rows["docx-export"]["tested_status"] == "fail"
    assert all(r["adapter_package_id"] is None for r in rep["adapters"])
    cases = {c["case_id"]: c for r in rep["adapters"] for c in r["cases"]}
    assert cases["md-export-basic"]["verdict"] == "not_tested" and cases["md-export-basic"]["executed"] is False
    assert cases["docx-export-tables"]["verdict"] == "not_tested"
    assert cases["md-import-basic"]["verdict"] == "not_tested"
    sample = AMX_FX / cases["md-export-basic"]["sample"]
    assert cases["md-export-basic"]["sample_sha256"] == sha256_hex(sample.read_bytes())
    assert cases["md-export-basic"]["sample_bytes"] == len(sample.read_bytes())
    assert rep["test_report_digest"] == digest({k: v for k, v in rep.items() if k != "test_report_digest"})
    r, env = _run("adapter-matrix", "test-report")
    assert r.returncode == 0 and env["result"] == rep
    assert _snap(AMX_FX) == before
    # tampered sample / matrix → verify-equivalent fail closed, zero write
    copy_dir = tmp_path / "amx"
    shutil.copytree(AMX_FX, copy_dir)
    target = copy_dir / "samples" / "md_export_basic.md"
    target.write_bytes(target.read_bytes() + b"x")
    snap = _snap(copy_dir)
    r, env = _run("adapter-matrix", "test-report", "--matrix", str(copy_dir / "matrix.json"), "--samples", str(copy_dir))
    assert r.returncode == 3 and env["error"]["code"] in ("NF-AMX-004", "NF-AMX-003")
    assert _snap(copy_dir) == snap
    r, env = _run("adapter-matrix", "test-report", "--expect-digest", "0" * 64)
    assert r.returncode == 3 and env["error"]["code"] == "NF-AMX-004"


# --------------------------------------------------------------------------- T06
def test_b2_t06_text_hygiene_and_existing_assets_untouched() -> None:
    rels = NEW_MODULES + [
        "app/cli/nf_app/adapter_matrix.py", "app/cli/nf_app/commands/adapter_matrix_cmd.py",
        "app/cli/nf_app/cli.py", "app/docs/CLI.md",
        "app/tests/test_v7_cli_gap_closure_batch2_e2e.py",
        "app/tests/test_v7_38_e2e.py", "app/tests/test_v7_44_e2e.py", "app/tests/test_v7_78_e2e.py",
        "app/tests/test_v7_81_e2e.py",
    ]
    for sub, names in NEW_SCHEMAS.items():
        rels += ["app/schema/" + sub + "/" + n for n in names]
    rels += sorted("app/fixtures/v7_cli_gaps_batch2/i18n-drafts/" + p.name for p in DRAFTS2.glob("*.json"))
    for rel in rels:
        p = REPO / rel
        if not p.exists():
            continue
        data = p.read_bytes()
        assert data and not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data, rel
        if rel.endswith((".py", ".json", ".md")):
            assert data.endswith(b"\n"), rel
            data.decode("utf-8")
    # i18n.py / verify_only.py 既有模块未改；schema_gen.py 后续 V7-81 完整方言（debt-schema-full）按授权扩展，不再钉不可变
    import subprocess
    p = subprocess.run(["git", "-C", str(REPO), "diff", "--name-only", "HEAD", "--",
                        "app/cli/nf_app/i18n.py", "app/cli/nf_app/verify_only.py",
                        "app/cli/nf_app/commands/verify_only_cmd.py"],
                       capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0 and p.stdout.strip() == "", p.stdout
    # 新增 fixture 无无关键，i18n drafts 仍可去 digest 且为 canonical
    for p in DRAFTS2.glob("*.json"):
        obj = loads_strict(p.read_bytes())
        assert p.read_bytes() == canonical_bytes(obj) + b"\n"
