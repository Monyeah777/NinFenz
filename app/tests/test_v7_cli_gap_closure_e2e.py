"""V7 CLI 局部缺口闭环（2026-12-20 debt-microcli）：form-a11y list / export-checksum list /
delivery-spec source-create / card-writeback unit-create / multiform source-create+item-create / outline create。

覆盖：新 closed schema 与 fixtures、读命令只读零写且坏列 invalid、写命令 confirm 闸/坏草稿零写/
规范原子写/幂等/冲突不覆盖、与既有 verify/derive/build/generate 的真实端到端衔接、docs §10/CLI、LF hygiene。
"""
from __future__ import annotations

import ast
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
from nf_app import card_writeback as cw  # noqa: E402
from nf_app import delivery_spec as dsp  # noqa: E402
from nf_app import delivery_spec_source as dss  # noqa: E402
from nf_app import export_checksum as xc  # noqa: E402
from nf_app import form_a11y as fa  # noqa: E402
from nf_app import form_a11y_list as fl  # noqa: E402
from nf_app import multiform as mf  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402

FX = REPO / "app" / "fixtures" / "v7_cli_gaps"
DRAFTS = FX / "drafts"
EX = loads_strict((FX / "examples.json").read_bytes())
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLANS = REPO / ".nf-logs" / "plans"
AT = "2026-12-19T12:00:00Z"
EXP = "2026-12-19T13:00:00Z"
AT2 = "2026-12-19T12:30:00Z"
BY = "王敏"
REASON = "补齐局部缺口回归：仅修 alt 并保留旧值"

NEW_SCHEMAS = {
    "form_a11y": ["nf-a11y-list.schema.json"],
    "export_checksum": ["nf-export-checksum-list.schema.json"],
    "delivery_spec": ["nf-delivery-source-create-result.schema.json"],
    "card_writeback": ["nf-writeback-unit-create-result.schema.json"],
    "multiform": ["nf-multiform-source-create-result.schema.json", "nf-multiform-item-create-result.schema.json"],
    "outline": ["nf-outline-doc-create-result.schema.json"],
}
NEW_MODULES = [
    "app/cli/nf_app/form_a11y_list.py",
    "app/cli/nf_app/commands/form_a11y_list_cmd.py",
    "app/cli/nf_app/delivery_spec_source.py",
    "app/cli/nf_app/commands/delivery_spec_source_cmd.py",
    "app/cli/nf_app/multiform_create.py",
    "app/cli/nf_app/commands/multiform_create_cmd.py",
]
TOUCHED_MODULES = NEW_MODULES + [
    "app/cli/nf_app/outline.py",
    "app/cli/nf_app/commands/outline_cmd.py",
]
FORBIDDEN = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib"}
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


def _draft(name: str) -> dict:
    return json.loads((DRAFTS / name).read_text(encoding="utf-8"))


def _write_canonical(path: Path, obj) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = canonical_bytes(obj) + b"\n"
    path.write_bytes(raw)
    return raw


# --------------------------------------------------------------------------- T01
def test_t01_new_schemas_fixtures_docs_plan_and_pure_python() -> None:
    for sub, names in NEW_SCHEMAS.items():
        for name in names:
            p = SCHEMA_DIR / sub / name
            raw = p.read_bytes()
            assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n"), p
            schema = json.loads(raw.decode("utf-8"))
            Draft202012Validator.check_schema(schema)
            assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema", name
            _closed(schema)
    assert EX["schema"] == "nf-v7-cli-gaps-examples/1"
    for name, meta in EX["docs"].items():
        p = DRAFTS / name
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n"), p
        assert meta["sha256"] == hashlib.sha256(raw).hexdigest() and meta["bytes"] == len(raw), name
    assert sorted(q.name for q in DRAFTS.glob("*.json")) == sorted(EX["docs"])
    for rel in NEW_MODULES:
        src = (REPO / rel).read_text(encoding="utf-8")
        tree = ast.parse(src)
        mods: set[str] = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module:
                mods.add(n.module.split(".")[0])
        assert not (mods & FORBIDDEN), rel
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    for token in ["nf-a11y-list/1", "nf-export-checksum-list/1", "nf-delivery-source-create-result/1",
                  "nf-writeback-unit-create-result/1", "nf-multiform-source-create-result/1",
                  "nf-multiform-item-create-result/1", "nf-outline-doc-create-result/1", "source-create", "unit-create",
                  "MCP/Studio 如实未做"]:
        assert token in cli_text, token
    for fname, task in [("2026-12-15_V7-42_FORM_ACCESSIBILITY_CHECK_TOP_BENCHMARK.md", "task-110"),
                        ("2026-12-15_V7-52_EXPORT_CHECKSUM_MANIFEST_TOP_BENCHMARK.md", "task-120"),
                        ("2026-12-15_V7-37_DELIVERY_SPEC_PACK_TOP_BENCHMARK.md", "task-105"),
                        ("2026-12-15_V7-35_CARD_WRITEBACK_SOURCE_TOP_BENCHMARK.md", "task-103"),
                        ("2026-12-15_V7-36_MULTIFORM_BIDIRECTIONAL_LINKS_TOP_BENCHMARK.md", "task-104"),
                        ("2026-12-15_V7-30_OUTLINE_DRAG_SYNC_TOP_BENCHMARK.md", "task-98")]:
        plan = (PLANS / fname).read_text(encoding="utf-8")
        assert "10.1 局部缺口补齐" in plan and task in plan, fname
    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in ec["codes"]]
    assert len(codes) == len(set(codes))
    for code in ("NF-FAA-001", "NF-XCS-002", "NF-DSP-004", "NF-WBS-001", "NF-MFM-004"):
        assert code in codes, code


# --------------------------------------------------------------------------- T02
def test_t02_form_a11y_list_readonly_valid_stale_invalid_and_empty(tmp_path: Path) -> None:
    empty = tmp_path / "not-created"
    assert fl.list_artifacts(empty)["ok"] is True
    assert not empty.exists(), "list 不应创建 root/store"
    r, env = _run("form-a11y", "list", "--root", str(empty))
    assert r.returncode == 0 and env["ok"] is True
    res = env["result"]
    _validate("form_a11y/nf-a11y-list.schema.json", res)
    assert res["counts"] == {"artifacts": 0, "valid": 0, "invalid": 0, "stale": 0} and res["items"] == []
    assert not empty.exists()

    root = tmp_path / "root"
    (root / "forms").mkdir(parents=True)
    names = ("fix_long.json", "fix_card.json", "fix_qa.json")
    for n in names:
        shutil.copyfile(REPO / "app" / "fixtures" / "form_a11y" / "forms" / n, root / "forms" / n)
    docs = [str(root / "forms" / n) for n in names]
    rep = fa.check(docs, root, at=AT)
    rep_path = root / "form-a11y" / "reports" / (rep["id"] + ".json")
    _write_canonical(rep_path, rep)
    pv = fa.fix_preview(docs, root, at=AT, expires_at=EXP)
    pv_path = root / "form-a11y" / "previews" / (pv["id"] + ".json")
    _write_canonical(pv_path, pv)
    res1 = fl.list_artifacts(root)
    _validate("form_a11y/nf-a11y-list.schema.json", res1)
    assert res1["ok"] is True and res1["counts"] == {"artifacts": 2, "valid": 2, "invalid": 0, "stale": 0}
    assert {it["artifact"] for it in res1["items"]} == {"report", "preview"}
    assert all(it["valid"] is True and it["stale"] is False for it in res1["items"])
    assert fl.list_artifacts(root) == res1

    # 真实应用修复 → 旧报告/预览 stale、复检报告与回执 current；再塞一个坏 JSON 产物
    ar = fa.apply_fix(pv_path, root, confirm=True, by=BY, reason=REASON, at=AT2)
    assert ar["overall"] == "pass"
    broken = root / "form-a11y" / "reports" / "zzz_broken.json"
    broken.write_bytes(b"{not-json")
    before = _snap(root)
    res2 = fl.list_artifacts(root)
    _validate("form_a11y/nf-a11y-list.schema.json", res2)
    assert _snap(root) == before, "list 必须只读零写"
    assert res2["counts"] == {"artifacts": 5, "valid": 2, "invalid": 1, "stale": 2}, res2["counts"]
    assert res2["ok"] is False
    invalid = [it for it in res2["items"] if not it["valid"] and not it["stale"]]
    assert len(invalid) == 1 and invalid[0]["artifact"] == "unknown" and invalid[0]["path"].endswith("zzz_broken.json")
    assert invalid[0]["id"] is None and invalid[0]["issues"][0]["code"] == "artifact_unreadable"
    stale = [it for it in res2["items"] if it["stale"]]
    assert sorted(it["artifact"] for it in stale) == ["preview", "report"]
    valid = [it for it in res2["items"] if it["valid"]]
    assert sorted(it["artifact"] for it in valid) == ["receipt", "report"]
    assert res2["list_digest"] == digest({k: v for k, v in res2.items() if k != "list_digest"})
    assert fl.list_artifacts(root) == res2
    r, env = _run("form-a11y", "list", "--root", str(root))
    assert r.returncode == 0 and env["ok"] is True and env["exit"] == 0
    assert env["result"] == res2
    rh = run_cli("form-a11y", "list", "--root", str(root))
    assert rh.returncode == 0 and "form-a11y list" in rh.stdout and "list_digest=" + res2["list_digest"] in rh.stdout
    assert _snap(root) == before


# --------------------------------------------------------------------------- T03
def test_t03_export_checksum_list_readonly_discovery_and_invalid_rows(tmp_path: Path) -> None:
    parent = tmp_path / "exports"
    shutil.copytree(REPO / "app" / "fixtures" / "export_checksum" / "root", parent / "one")
    shutil.copytree(REPO / "app" / "fixtures" / "export_checksum" / "root", parent / "two")
    shutil.copytree(REPO / "app" / "fixtures" / "export_checksum" / "root", parent / "three")
    (parent / "empty").mkdir()
    # two: 只改导出文件，不改清单 → list 只做清单自校验仍 valid；verify 才能发现导出文件被改
    target = parent / "two" / "build-receipt" / "artifacts" / "final.md"
    target.write_bytes(target.read_bytes() + b"x")
    assert xc.verify(parent / "two")["valid"] is False
    # three: 改清单字段不重算 → manifest_digest_mismatch（invalid 行，不抛错）
    mp = parent / "three" / "checksums.nf-export-checksum.json"
    doc = loads_strict(mp.read_bytes())
    doc["by"] = "tampered"
    _write_canonical(mp, doc)
    res = xc.list_manifests(parent)
    _validate("export_checksum/nf-export-checksum-list.schema.json", res)
    assert res["counts"] == {"manifests": 3, "valid": 2, "invalid": 1}
    rows = {r["dir"]: r for r in res["manifests"]}
    assert list(rows) == ["one", "three", "two"]
    assert rows["one"]["state"] == "valid" and rows["one"]["valid"] is True and rows["one"]["detached_valid"] is True
    assert rows["one"]["manifest_path"] == "one/checksums.nf-export-checksum.json"
    assert rows["one"]["id"] == "xcs_c5e5c1484db58a89" and rows["one"]["counts"] == {"files": 2, "bytes": 346}
    assert rows["two"]["state"] == "valid", "list 不重读导出文件，不能替代 verify"
    assert rows["three"]["state"] == "invalid" and rows["three"]["valid"] is False
    assert "manifest_digest_mismatch" in [i["code"] for i in rows["three"]["issues"]]
    assert res["list_digest"] == digest({k: v for k, v in res.items() if k != "list_digest"})
    before = _snap(parent)
    assert xc.list_manifests(parent) == res
    r, env = _run("export-checksum", "list", str(parent))
    assert r.returncode == 0 and env["ok"] is True and env["result"] == res
    assert _snap(parent) == before
    rh = run_cli("export-checksum", "list", str(parent))
    assert rh.returncode == 0 and "导出校验清单 list" in rh.stdout and "list_digest=" + res["list_digest"] in rh.stdout
    # 坏 JSON 清单 → invalid 行（issues 带 NF-XCS-002），不抛错
    (parent / "three" / "checksums.nf-export-checksum.json").write_bytes(b"{bad")
    res_bad = xc.list_manifests(parent)
    _validate("export_checksum/nf-export-checksum-list.schema.json", res_bad)
    row3 = next(r for r in res_bad["manifests"] if r["dir"] == "three")
    assert row3["state"] == "invalid" and any(i["code"] == "NF-XCS-002" for i in row3["issues"])
    # 空 root / 缺失 root
    empty = tmp_path / "empty_root"
    empty.mkdir()
    r, env = _run("export-checksum", "list", str(empty))
    assert r.returncode == 0 and env["result"]["counts"] == {"manifests": 0, "valid": 0, "invalid": 0}
    _validate("export_checksum/nf-export-checksum-list.schema.json", env["result"])
    r, env = _run("export-checksum", "list", str(tmp_path / "nope"))
    assert r.returncode == 2 and env["error"]["code"] == "NF-XCS-002"


# --------------------------------------------------------------------------- T04
def test_t04_delivery_spec_source_create_gate_validation_and_generate(tmp_path: Path) -> None:
    root = tmp_path / "root"
    draft_path = DRAFTS / "delivery_source.json"
    draft = _draft("delivery_source.json")
    r, env = _run("delivery-spec", "source-create", str(draft_path), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-DSP-004" and not root.exists()
    r, env = _run("delivery-spec", "source-create", str(draft_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    res = env["result"]
    _validate("delivery_spec/nf-delivery-source-create-result.schema.json", res)
    src = res["source"]
    _validate("delivery_spec/nf-delivery-source.schema.json", src)
    assert res["action"] == "create" and res["id"] == "dsrc_gap_demo" and res["fields_count"] == 4
    assert src["source_digest"] == digest({k: v for k, v in src.items() if k != "source_digest"}) == res["source_digest"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    out_file = root / "delivery-sources" / "dsrc_gap_demo.json"
    assert out_file.read_bytes() == canonical_bytes(src) + b"\n" and out_file.read_bytes().endswith(b"\n")
    # 重复 create 不覆盖 → NF-DSP-007 零写
    before = _snap(root)
    r, env = _run("delivery-spec", "source-create", str(draft_path), "--root", str(root), "--confirm")
    assert r.returncode == 3 and env["error"]["code"] == "NF-DSP-007" and _snap(root) == before
    # 坏草稿：缺字段/多字段/摘要不符/坏 JSON → NF-DSP-001 exit1 零写
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    bads = []
    d = copy.deepcopy(draft); d.pop("fields"); bads.append(("missing", d))
    d = copy.deepcopy(draft); d["extra"] = 1; bads.append(("extra", d))
    d = copy.deepcopy(draft); d["source_digest"] = "0" * 64; bads.append(("bad-digest", d))
    d = copy.deepcopy(draft); d["fields"] = {}; bads.append(("empty-fields", d))
    d = copy.deepcopy(draft); d["width"] = 0; bads.append(("bad-width", d))
    for name, obj in bads:
        p = bad_dir / (name + ".json")
        _write_canonical(p, obj)
        r, env = _run("delivery-spec", "source-create", str(p), "--root", str(root), "--confirm")
        assert r.returncode == 1 and env["error"]["code"] == "NF-DSP-001", (name, r.stdout)
        assert _snap(root) == before, name
    bad_json = bad_dir / "broken.json"
    bad_json.write_bytes(b"{bad")
    r, env = _run("delivery-spec", "source-create", str(bad_json), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-DSP-001" and _snap(root) == before
    # 正确提供 source_digest 且走 stdin 也可创建
    d2 = copy.deepcopy(draft); d2["id"] = "dsrc_gap_stdin"
    d2["source_digest"] = digest(d2)
    r, env = _run("delivery-spec", "source-create", "-", "--root", str(root), "--confirm",
                  stdin=(json.dumps(d2, ensure_ascii=False) + "\n").encode("utf-8"))
    assert r.returncode == 0 and env["result"]["id"] == "dsrc_gap_stdin", r.stdout
    # 真实夹具根中新增源后可直接 generate / outputs / verify
    real = tmp_path / "delivery"
    shutil.copytree(REPO / "app" / "fixtures" / "delivery_spec" / "root", real)
    created = dss.create_source(real, str(draft_path), confirm=True)
    assert created["id"] == "dsrc_gap_demo"
    gen = dsp.generate(real, "ds_card_standard", "dsrc_gap_demo", confirm=True)
    assert gen["output"]["status"] == "compliant" and gen["written"] is True
    outs = dsp.outputs(real, "dsrc_gap_demo")
    assert outs["counts"]["outputs"] == 1 and outs["outputs"][0]["compliant"] is True
    ver = dsp.verify(real)
    assert ver["verified"] is True and ver["counts"]["sources"] == 2
    assert dsp.list_specs(real)["counts"]["sources"] == 2


# --------------------------------------------------------------------------- T05
def test_t05_card_writeback_unit_create_gate_idempotent_conflict_and_derive(tmp_path: Path) -> None:
    root = tmp_path / "root"
    draft_path = DRAFTS / "writeback_unit.json"
    r, env = _run("card-writeback", "unit-create", str(draft_path), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-WBS-004" and not root.exists()
    r, env = _run("card-writeback", "unit-create", str(draft_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    res = env["result"]
    _validate("card_writeback/nf-writeback-unit-create-result.schema.json", res)
    assert res["action"] == "unit-create" and res["unit_id"] == "wu_gap_demo" and res["idempotent"] is False
    assert res["revision"] == 1 and res["unit_digest"] == EX["writeback_unit_digest"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    upath = root / "writeback-units" / "wu_gap_demo.json"
    unit = loads_strict(upath.read_bytes())
    _validate("card_writeback/nf-writeback-unit.schema.json", unit)
    assert upath.read_bytes() == canonical_bytes(unit) + b"\n"
    assert unit["revision"] == 1 and unit["history"] == [] and unit["unit_digest"] == EX["writeback_unit_digest"]
    assert cw.show(root, "wu_gap_demo")["state"] == "current"
    before = _snap(root)
    r, env = _run("card-writeback", "unit-create", str(draft_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["idempotent"] is True and _snap(root) == before
    # 已存在不同内容 → NF-WBS-001 零写；坏草稿/多字段/摘要不符 → NF-WBS-001 零写
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    d = _draft("writeback_unit.json"); d["text"] = "不同文本"
    p = bad_dir / "conflict.json"; _write_canonical(p, d)
    r, env = _run("card-writeback", "unit-create", str(p), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-WBS-001" and _snap(root) == before
    for name, mut in [("extra", lambda x: x.update(revision=2)), ("digest", lambda x: x.update(unit_digest="0" * 64)),
                      ("missing", lambda x: x.pop("title")), ("empty-text", lambda x: x.update(text="  "))]:
        d = _draft("writeback_unit.json"); d["id"] = "wu_bad_" + name; mut(d)
        p = bad_dir / (name + ".json"); _write_canonical(p, d)
        r, env = _run("card-writeback", "unit-create", str(p), "--root", str(root), "--confirm")
        assert r.returncode == 1 and env["error"]["code"] == "NF-WBS-001", (name, r.stdout)
        assert _snap(root) == before, name
    (bad_dir / "broken.json").write_bytes(b"{bad")
    r, env = _run("card-writeback", "unit-create", str(bad_dir / "broken.json"), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-WBS-001" and _snap(root) == before
    r, env = _run("card-writeback", "unit-create", str(tmp_path / "nope.json"), "--root", str(root), "--confirm")
    assert r.returncode == 2 and env["error"]["code"] == "NF-WBS-002" and _snap(root) == before
    # 与既有 derive 真实衔接；stdin 新建第二个 unit
    r, env = _run("card-writeback", "derive", "wu_gap_demo", "--card", "wc_gap_demo", "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["unit_digest"] == EX["writeback_unit_digest"]
    assert cw.show(root, "wc_gap_demo")["state"] == "current"
    d = _draft("writeback_unit.json"); d["id"] = "wu_gap_stdin"
    r, env = _run("card-writeback", "unit-create", "-", "--root", str(root), "--confirm",
                  stdin=(json.dumps(d, ensure_ascii=False) + "\n").encode("utf-8"))
    assert r.returncode == 0 and env["result"]["unit_id"] == "wu_gap_stdin"


# --------------------------------------------------------------------------- T06
def test_t06_multiform_source_item_create_gate_conflict_and_build(tmp_path: Path) -> None:
    root = tmp_path / "root"
    src_path = DRAFTS / "multiform_source.json"
    r, env = _run("multiform", "source-create", str(src_path), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFM-004" and not root.exists()
    r, env = _run("multiform", "source-create", str(src_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    res = env["result"]
    _validate("multiform/nf-multiform-source-create-result.schema.json", res)
    assert res["action"] == "source-create" and res["source_id"] == "src_gap_demo" and res["paragraphs"] == 2
    assert res["idempotent"] is False and res["raw_digest"] == sha256_hex((root / "multiform-sources" / "src_gap_demo.json").read_bytes())
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    spath = root / "multiform-sources" / "src_gap_demo.json"
    src = loads_strict(spath.read_bytes())
    _validate("multiform/nf-multiform-source.schema.json", src)
    assert spath.read_bytes() == canonical_bytes(src) + b"\n"
    before = _snap(root)
    r, env = _run("multiform", "source-create", str(src_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["idempotent"] is True and _snap(root) == before
    # item-create：缺 confirm 零写；省 item_digest 自动计算；qa 形态也支持；重复幂等
    long_path = DRAFTS / "multiform_item_long.json"
    r, env = _run("multiform", "item-create", str(long_path), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFM-004" and _snap(root) == before
    r, env = _run("multiform", "item-create", str(long_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    ires = env["result"]
    _validate("multiform/nf-multiform-item-create-result.schema.json", ires)
    assert ires["item_id"] == "it_gap_long" and ires["form"] == "long" and ires["idempotent"] is False
    assert ires["item_digest"] == EX["multiform_item_long_digest"]
    ipath = root / "multiform-items" / "it_gap_long.json"
    item = loads_strict(ipath.read_bytes())
    _validate("multiform/nf-multiform-item.schema.json", item)
    assert ipath.read_bytes() == canonical_bytes(item) + b"\n" and item["item_digest"] == EX["multiform_item_long_digest"]
    before2 = _snap(root)
    r, env = _run("multiform", "item-create", str(long_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["idempotent"] is True and _snap(root) == before2
    r, env = _run("multiform", "item-create", str(DRAFTS / "multiform_item_qa.json"), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["form"] == "qa" and env["result"]["item_digest"] == EX["multiform_item_qa_digest"]
    # 坏草稿/已存在不同内容/摘要不符 → NF-MFM-001 零写
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    before3 = _snap(root)
    d = _draft("multiform_item_long.json"); d["text"] = "不同文本"
    p = bad_dir / "conflict.json"; _write_canonical(p, d)
    r, env = _run("multiform", "item-create", str(p), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFM-001" and _snap(root) == before3
    for name, mut in [("digest", lambda x: x.update(item_digest="0" * 64)), ("extra", lambda x: x.update(answer="x")),
                      ("form", lambda x: x.update(form="poster")), ("projects", lambda x: x.update(projects=[])),
                      ("empty", lambda x: x.update(text="   "))]:
        d = _draft("multiform_item_long.json"); d["id"] = "it_bad_" + name; mut(d)
        p = bad_dir / (name + ".json"); _write_canonical(p, d)
        r, env = _run("multiform", "item-create", str(p), "--root", str(root), "--confirm")
        assert r.returncode == 1 and env["error"]["code"] == "NF-MFM-001", (name, r.stdout)
        assert _snap(root) == before3, name
    (bad_dir / "broken.json").write_bytes(b"{bad")
    r, env = _run("multiform", "item-create", str(bad_dir / "broken.json"), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFM-001" and _snap(root) == before3
    r, env = _run("multiform", "source-create", str(tmp_path / "nope.json"), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFM-001" and _snap(root) == before3
    # 真实 build/check/verify 衔接；stdin 创建第三项（card）
    r, env = _run("multiform", "build", "src_gap_demo", "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["counts"]["units"] == 2 and env["result"]["counts"]["items"] == 2
    r, env = _run("multiform", "check", "--root", str(root))
    assert r.returncode == 0 and env["result"]["state"] == "current"
    r, env = _run("multiform", "verify", "--root", str(root))
    assert r.returncode == 0 and env["result"]["verified"] is True and env["result"]["counts"]["sources"] == 1
    assert env["result"]["counts"]["items"] == 2
    lst = mf.list_multiform(root)
    assert lst["counts"] == {"maps": 1, "sources": 1, "items": 2}
    d = {"schema": "nf-multiform-item/1", "id": "it_gap_card", "form": "card", "title": "收口卡片",
         "text": "局部缺口补齐要沿用真实校验与原子写。", "projects": ["u_gap_one"]}
    r, env = _run("multiform", "item-create", "-", "--root", str(root), "--confirm",
                  stdin=(json.dumps(d, ensure_ascii=False) + "\n").encode("utf-8"))
    assert r.returncode == 0 and env["result"]["item_id"] == "it_gap_card" and env["result"]["form"] == "card"


# --------------------------------------------------------------------------- T07
def test_t07_cli_help_registration_and_text_hygiene() -> None:
    for cmd, verb in [("form-a11y", "list"), ("export-checksum", "list"), ("delivery-spec", "source-create"),
                      ("outline", "create"),
                      ("card-writeback", "unit-create"), ("multiform", "source-create"), ("multiform", "item-create")]:
        r = run_cli(cmd, "--help")
        assert r.returncode == 0 and verb in r.stdout, (cmd, verb, r.stderr)
        hv = run_cli(cmd, verb, "--help")
        assert hv.returncode == 0, (cmd, verb, hv.stderr)
    root_help = run_cli("--help")
    assert root_help.returncode == 0
    for word in ("form-a11y", "export-checksum", "delivery-spec", "card-writeback", "multiform"):
        assert word in root_help.stdout, word
    rels = TOUCHED_MODULES + [
        "app/cli/nf_app/export_checksum.py", "app/cli/nf_app/commands/export_checksum_cmd.py",
        "app/cli/nf_app/card_writeback.py", "app/cli/nf_app/commands/card_writeback_cmd.py",
        "app/cli/nf_app/cli.py", "app/docs/CLI.md",
        "app/fixtures/v7_cli_gaps/examples.json",
        "app/tests/test_v7_cli_gap_closure_e2e.py",
    ]
    for sub, names in NEW_SCHEMAS.items():
        rels += ["app/schema/" + sub + "/" + n for n in names]
    rels += ["app/fixtures/v7_cli_gaps/drafts/" + p.name for p in sorted(DRAFTS.glob("*.json"))]
    for rel in rels:
        data = (REPO / rel).read_bytes()
        assert data and not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data, rel
        if rel.endswith((".py", ".json", ".md")):
            assert data.endswith(b"\n"), rel
            data.decode("utf-8")
    for base in (DRAFTS, FX, SCHEMA_DIR / "form_a11y", SCHEMA_DIR / "export_checksum",
                 SCHEMA_DIR / "delivery_spec", SCHEMA_DIR / "card_writeback", SCHEMA_DIR / "multiform", SCHEMA_DIR / "outline"):
        bad = [p.name for p in base.iterdir() if ".tmp-" in p.name or p.name == "undefined" or p.name == "temp"]
        assert not bad, (base, bad)
    # 读命令不得引入写文件 import（只用标准库纯读）
    assert "write_bytes" not in (CLI_DIR / "nf_app" / "form_a11y_list.py").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- T08
def test_t08_outline_create_gate_validation_idempotent_conflict_and_move_preview(tmp_path: Path) -> None:
    root = tmp_path / "root"
    draft_path = DRAFTS / "outline_doc.json"
    draft = _draft("outline_doc.json")
    r, env = _run("outline", "create", str(draft_path), "--root", str(root))
    assert r.returncode == 1 and env["error"]["code"] == "NF-OL-003" and not root.exists()
    r, env = _run("outline", "create", str(draft_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["ok"] is True, (r.stdout, r.stderr)
    res = env["result"]
    _validate("outline/nf-outline-doc-create-result.schema.json", res)
    assert res["action"] == "doc-create" and res["doc_id"] == "outl_gap_demo" and res["idempotent"] is False
    assert res["revision"] == 1 and res["sections"] == 3 and res["xrefs"] == 1
    assert res["doc_digest"] == EX["outline_doc_digest"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    dpath = root / "outline-docs" / "outl_gap_demo.json"
    doc = loads_strict(dpath.read_bytes())
    _validate("outline/nf-outline-doc.schema.json", doc)
    assert dpath.read_bytes() == canonical_bytes(doc) + b"\n"
    assert doc["revision"] == 1 and doc["history"] == [] and doc["doc_digest"] == EX["outline_doc_digest"]
    assert digest({k: v for k, v in doc.items() if k != "doc_digest"}) == doc["doc_digest"]
    before = _snap(root)
    r, env = _run("outline", "create", str(draft_path), "--root", str(root), "--confirm")
    assert r.returncode == 0 and env["result"]["idempotent"] is True and _snap(root) == before
    r, env = _run("outline", "show", "outl_gap_demo", "--root", str(root))
    assert r.returncode == 0 and env["result"]["status"] == "current" and env["result"]["current_doc_digest"] == EX["outline_doc_digest"]
    r, env = _run("outline", "verify", "--root", str(root))
    assert r.returncode == 0 and env["result"]["verified"] is True and env["result"]["counts"]["docs"] == 1
    # 与既有 move-preview 真实衔接
    r, env = _run("outline", "move-preview", "--id", "sec-2", "--parent", "sec-1", "--index", "0",
                  "--doc", "outl_gap_demo", "--root", str(root))
    assert r.returncode == 0 and env["result"]["summary"]["sections"] == 3, r.stdout
    assert env["result"]["content_hash_before"] == env["result"]["content_hash_after"]
    assert _snap(root) == before, "move-preview 读命令零写"
    # 冲突与坏草稿全部零写
    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    d = copy.deepcopy(draft); d["title"] = "另一个标题"
    p = bad_dir / "conflict.json"; _write_canonical(p, d)
    r, env = _run("outline", "create", str(p), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-OL-001" and _snap(root) == before
    cases = []
    d = copy.deepcopy(draft); d["id"] = "outl_bad_num"; d["sections"][0]["number"] = "9"; cases.append(("bad-number", d))
    d = copy.deepcopy(draft); d["id"] = "outl_bad_head"; d["sections"][0]["blocks"][0]["text"] = "1 错标题"; cases.append(("bad-heading", d))
    d = copy.deepcopy(draft); d["id"] = "outl_bad_extra"; d["extra"] = 1; cases.append(("extra", d))
    d = copy.deepcopy(draft); d["id"] = "outl_bad_rev"; d["revision"] = 2; d["history"] = [{"x": 1}]; cases.append(("rev2", d))
    d = copy.deepcopy(draft); d["id"] = "outl_bad_hist"; d["history"] = [{"x": 1}]; cases.append(("history", d))
    d = copy.deepcopy(draft); d["id"] = "outl_bad_digest"; d["doc_digest"] = "0" * 64; cases.append(("digest", d))
    d = copy.deepcopy(draft); d["id"] = "outl_bad_xref"; d["xrefs"][0]["to"] = "sec-9"; cases.append(("xref", d))
    for name, obj in cases:
        p = bad_dir / (name + ".json"); _write_canonical(p, obj)
        r, env = _run("outline", "create", str(p), "--root", str(root), "--confirm")
        assert r.returncode == 1 and env["error"]["code"] == "NF-OL-001", (name, r.stdout)
        assert _snap(root) == before, name
    (bad_dir / "broken.json").write_bytes(b"{bad")
    r, env = _run("outline", "create", str(bad_dir / "broken.json"), "--root", str(root), "--confirm")
    assert r.returncode == 1 and env["error"]["code"] == "NF-OL-001" and _snap(root) == before
    r, env = _run("outline", "create", str(tmp_path / "nope.json"), "--root", str(root), "--confirm")
    assert r.returncode == 2 and env["error"]["code"] == "NF-OL-002" and _snap(root) == before
    # stdin 创建第二个文档（正确给出 doc_digest）
    d2 = copy.deepcopy(draft); d2["id"] = "outl_gap_stdin"; d2["doc_digest"] = digest(d2)
    r, env = _run("outline", "create", "-", "--root", str(root), "--confirm",
                  stdin=(json.dumps(d2, ensure_ascii=False) + "\n").encode("utf-8"))
    assert r.returncode == 0 and env["result"]["doc_id"] == "outl_gap_stdin", r.stdout
