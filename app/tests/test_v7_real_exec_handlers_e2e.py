"""真实执行闭环（2026-12-20 task-187）：V7-78 adapter-matrix 真实 adapter 执行、V7-44 BagIt/build-receipt 适配、
V7-55 action-chain 与 V7-86 plugin-debug 受控真实只读能力（非 echo）。"""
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
from nf_app import action_chain as ac  # noqa: E402
from nf_app import adapter as adp  # noqa: E402
from nf_app import adapter_matrix as am  # noqa: E402
from nf_app import plugin_debug as pdbg  # noqa: E402
from nf_app import schema_gen as sg  # noqa: E402
from nf_app import verify_only as vo  # noqa: E402
from nf_app import verify_only_manifest as vom  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

AMX_FX = REPO / "app" / "fixtures" / "adapter_matrix"
ADAPTER_FX = REPO / "app" / "fixtures" / "adapters"
SG_SOURCE = REPO / "app" / "fixtures" / "schema_gen" / "release_note" / "schema.json"
BR_ROOT = REPO / "app" / "fixtures" / "build_receipt" / "root"
AT = "2026-12-19T12:00:00Z"


def _validate(rel_schema: str, obj) -> None:
    schema = loads_strict((SCHEMA_DIR / rel_schema).read_bytes())
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(obj)


def _snap(root: Path) -> dict:
    if not root.exists():
        return {}
    out: dict = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = ("dir",) if p.is_dir() else ("file", p.read_bytes())
    return out


def _src() -> dict:
    return loads_strict(SG_SOURCE.read_bytes())


# --------------------------------------------------------------------------- A
def test_real_adapter_test_report_executes_v6_64_adapter(tmp_path: Path) -> None:
    work = tmp_path / "work"
    (work / "samples").mkdir(parents=True)
    shutil.copytree(ADAPTER_FX / "csv-json", work / "adapters" / "csv-json")
    good = b"id,name,age\n1,Alice,30\n"
    bad = b"\xff\xfe"
    (work / "samples" / "good.csv").write_bytes(good)
    (work / "samples" / "bad.bin").write_bytes(bad)
    m = loads_strict((AMX_FX / "matrix.json").read_bytes())
    ad = copy.deepcopy(m["adapters"][0])
    ad.update({"id": "csv-json", "format": "csv", "direction": "both", "adapter_version": "1.0.0",
               "lossy_fields": [], "supported_fields": ["age", "id", "name"],
               "tested_cases": [
                   {"case_id": "csv-import-basic", "feature": "basic", "sample": "samples/good.csv",
                    "sample_digest": sha256_hex(good), "status": "passed", "tested_at": AT},
                   {"case_id": "csv-bad-bytes", "feature": "bad", "sample": "samples/bad.bin",
                    "sample_digest": sha256_hex(bad), "status": "failed", "tested_at": AT},
               ]})
    m["adapters"] = [ad]
    m["counts"] = am._expected_counts([ad])
    m["summary"] = am._expected_summary([ad])
    m["matrix_digest"] = digest({k: v for k, v in m.items() if k != "matrix_digest"})
    mp = work / "matrix.json"
    mp.write_bytes(canonical_bytes(m) + b"\n")
    before = _snap(work)
    rep = am.test_report(matrix=str(mp), samples=str(work))
    _validate("adapter_matrix/nf-adapter-matrix-test-report.schema.json", rep)
    assert rep["execution"] == "real_adapter" and rep["checks"] == ["matrix-integrity", "sample-digests", "adapter-execution"]
    assert rep["verdict"] == "failed" and rep["real"] == {"total": 2, "executed": 2, "passed": 1, "failed": 1, "not_tested": 0}
    row = rep["adapters"][0]
    assert row["adapter_package_id"] == "csv-json"
    cs = {c["case_id"]: c for c in row["cases"]}
    assert cs["csv-import-basic"]["executed"] is True and cs["csv-import-basic"]["verdict"] == "passed"
    assert cs["csv-import-basic"]["adapter_package_id"] == "csv-json"
    assert cs["csv-import-basic"]["error"] is None and len(cs["csv-import-basic"]["output_digest"]) == 64
    assert cs["csv-bad-bytes"]["executed"] is True and cs["csv-bad-bytes"]["verdict"] == "failed"
    assert cs["csv-bad-bytes"]["error"]["code"] == "sample_decode_error"
    assert rep["test_report_digest"] == digest({k: v for k, v in rep.items() if k != "test_report_digest"})
    assert _snap(work) == before, "真实执行只读，不得写工作区/适配器"
    # 默认夹具无匹配 markdown/docx/html 真 adapter → 诚实 not_tested（不再伪造 confirmed_pass）
    d = am.test_report()
    _validate("adapter_matrix/nf-adapter-matrix-test-report.schema.json", d)
    assert d["execution"] == "real_adapter" and d["verdict"] == "not_tested"
    assert d["real"] == {"total": 8, "executed": 0, "passed": 0, "failed": 0, "not_tested": 8}
    assert all(c["verdict"] == "not_tested" and c["executed"] is False and c["error"] is None
               for a in d["adapters"] for c in a["cases"])


# --------------------------------------------------------------------------- B
def test_bagit_and_build_receipt_auto_adapt_to_verify_only_manifest(tmp_path: Path) -> None:
    root = tmp_path / "root"
    bundle = root / "bundle"
    (bundle / "data").mkdir(parents=True)
    (bundle / "data" / "a.txt").write_bytes(b"hello\n")
    (bundle / "data" / "b.txt").write_bytes(b"world\n")
    (bundle / "bagit.txt").write_text("BagIt-Version: 1.0\nTag-File-Character-Encoding: UTF-8\n", encoding="utf-8", newline="\n")
    lines = []
    for rel in ("data/a.txt", "data/b.txt"):
        lines.append(sha256_hex((bundle / rel).read_bytes()) + "  " + rel)
    (bundle / "manifest-sha256.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    tag = [sha256_hex((bundle / "bagit.txt").read_bytes()) + "  bagit.txt",
           sha256_hex((bundle / "manifest-sha256.txt").read_bytes()) + "  manifest-sha256.txt"]
    (bundle / "tagmanifest-sha256.txt").write_text("\n".join(tag) + "\n", encoding="utf-8", newline="\n")
    before = _snap(root)
    r = run_cli("verify-only", "manifest-import", str(bundle), "--root", str(root), "--confirm", "--json")
    assert r.returncode == 0, r.stdout
    res = r.envelope()["result"]
    _validate("verify_only/nf-verify-only-manifest.schema.json", res)
    assert res["scope"] == "bundle"
    paths = [f["path"] for f in res["files"]]
    assert paths == ["bundle/bagit.txt", "bundle/data/a.txt", "bundle/data/b.txt", "bundle/manifest-sha256.txt", "bundle/tagmanifest-sha256.txt"]
    assert {f["path"]: f["sha256"] for f in res["files"]}["bundle/data/a.txt"] == sha256_hex(b"hello\n")
    # only verify-only store manifest file added; bundle files untouched
    after = _snap(root)
    assert {k: v for k, v in after.items() if k != "verify-only" and not k.startswith("verify-only/")} == before
    # imported manifest verifies clean
    vr = run_cli("verify-only", "verify", res["id"], "--root", str(root), "--json")
    assert vr.returncode == 0, vr.stdout
    assert vr.envelope()["result"]["overall"] == "valid"
    # missing declared file -> NF-VFY-003 zero write (no fabricated bytes)
    (bundle / "data" / "b.txt").unlink()
    r2 = run_cli("verify-only", "manifest-import", str(bundle), "--root", str(root), "--confirm", "--json")
    assert r2.returncode == 3 and r2.envelope()["error"]["code"] == "NF-VFY-003"
    # V7-43 build-receipt adaptation into clean root containing only receipt-declared files
    br = tmp_path / "br"
    br.mkdir()
    rec_src = BR_ROOT / "build-receipt" / "receipts" / "brc_c1798144e642efb7.json"
    rec = loads_strict(rec_src.read_bytes())
    refs: list[str] = []
    for it in rec["inputs"] + rec["outputs"]:
        refs.append(it["path"])
    refs += [rec["recipe_lock"]["path"], rec["order"]["path"]] + [g["path"] for g in rec["gates"]]
    for rel in refs:
        dst = br / Path(*rel.split("/"))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BR_ROOT / rel, dst)
    recp = tmp_path / "receipt.json"
    recp.write_bytes(canonical_bytes(rec) + b"\n")
    b4 = _snap(br)
    r3 = run_cli("verify-only", "manifest-import", str(recp), "--root", str(br), "--confirm", "--json")
    assert r3.returncode == 0, r3.stdout
    mres = r3.envelope()["result"]
    _validate("verify_only/nf-verify-only-manifest.schema.json", mres)
    assert mres["scope"] == "." and mres["exclude"] == ["verify-only"]
    got = {f["path"]: f for f in mres["files"]}
    assert set(refs) <= set(got)
    for it in rec["inputs"] + rec["outputs"]:
        assert got[it["path"]]["sha256"] == it["sha256"] and got[it["path"]]["bytes"] == it["bytes"]
    assert got[rec["recipe_lock"]["path"]]["sha256"] == rec["recipe_lock"]["sha256"]
    assert got[rec["order"]["path"]]["sha256"] == rec["order"]["digest"]
    for g in rec["gates"]:
        assert got[g["path"]]["sha256"] == g["report_digest"]
    vr3 = run_cli("verify-only", "verify", mres["id"], "--root", str(br), "--json")
    assert vr3.returncode == 0 and vr3.envelope()["result"]["overall"] == "valid", vr3.stdout
    def _strip_store(d):
        return {k: v for k, v in d.items() if k != "verify-only" and not k.startswith("verify-only/")}
    assert _strip_store(_snap(br)) == _strip_store(b4)


# --------------------------------------------------------------------------- C1
def test_action_chain_real_readonly_op_and_write_rejected(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    pkg = loads_strict((ADAPTER_FX / "csv-json" / "package.json").read_bytes())
    inp = {"op": "adapter.validate-package", "input": {"package": pkg}}
    c = ac.create(root, "真实只读链", ["verify:真实V6契约校验", "custom:兼容直通"], inp, at=AT)
    cid = c["chain"]["id"]
    r1 = ac.step(root, cid, at=AT)
    out = r1["step"]["output"]
    assert out["mode"] == "real_readonly_op" and out["op"] == "adapter.validate-package"
    assert out["engine"] == "nf_app.adapter.validate_package (V6-64 契约引擎)"
    assert out["result"]["valid"] is True and out["result"]["id"] == "csv_json"
    assert out["result"]["format"] == "csv" and out["result"]["adapter_digest"] == pkg["adapter_digest"]
    assert out["result"]["transform_ops"] == ["export", "import"]
    assert out["result"] != inp["input"], "必须返回真实引擎结果而非 echo"
    assert out["input_digest"] == digest(inp["input"]) and out["result_digest"] == digest(out["result"])
    assert out["ok"] is True and r1["chain"]["steps"][0]["output_digest"] == digest(out)
    # second step receives the first real output and remains legacy-compatible passthrough
    r2 = ac.step(root, cid, at=AT)
    assert r2["step"]["output"] == {"type": "custom", "result": out}
    v = ac.verify(root, cid)
    assert v["state"] == "valid"
    # adapter.transform real V6-64 conversion primitive (csv_to_records)
    tin = {"op": "adapter.transform", "input": {"transform": pkg["transform"]["import"],
                                               "value": "id,name,age\n1,Alice,30\n"}}
    c2 = ac.create(root, "真实转换链", ["draft:csv_to_records"], tin, at=AT)
    rv = ac.step(root, c2["chain"]["id"], at=AT)
    o2 = rv["step"]["output"]
    assert o2["mode"] == "real_readonly_op" and o2["result"]["output"] == [{"id": 1, "name": "Alice", "age": 30}]
    assert o2["result"]["output_digest"] == digest([{"id": 1, "name": "Alice", "age": 30}])
    # write / unknown capability rejected zero write
    c3 = ac.create(root, "写能力拒绝", ["custom:doc.write"], {"op": "doc.write", "input": {"path": "x"}}, at=AT)
    cid3 = c3["chain"]["id"]
    before = _snap(root)
    with pytest.raises(AppError) as ei:
        ac.step(root, cid3, at=AT)
    assert ei.value.code == "NF-ACL-005" and _snap(root) == before
    # legacy plain input remains exact echo (old compatibility)
    c4 = ac.create(root, "兼容链", ["query:旧"], {"x": [1, 2]}, at=AT)
    r4 = ac.step(root, c4["chain"]["id"], at=AT)
    assert r4["step"]["output"] == {"type": "query", "result": {"x": [1, 2]}}


# --------------------------------------------------------------------------- C2
def test_plugin_debug_real_handlers_replay_and_product_untouched(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "product.dat").write_bytes(b"product-keep")
    product_before = {k: v for k, v in _snap(root).items() if k != "plugin-debug" and not k.startswith("plugin-debug/")}
    pkg = loads_strict((ADAPTER_FX / "csv-json" / "package.json").read_bytes())
    inp = {"package": pkg}
    rec = pdbg.record_event(root, capability="adapter.validate-package", status="ok", input_value=inp,
                            output_value={"placeholder": True}, duration_ms=2,
                            plugin_id="com.nf.realtest", plugin_version="1.0.0", at=AT)
    eid = rec["event"]["id"]
    rr = pdbg.replay_event(root, eid)
    assert rr["status"] == "ok" and rr["capability"] == "adapter.validate-package"
    assert rr["output"]["valid"] is True and rr["output"]["id"] == "csv_json"
    assert rr["output"]["format"] == "csv" and rr["output"]["adapter_digest"] == pkg["adapter_digest"]
    assert rr["output"]["transform_ops"] == ["export", "import"] and rr["output"] != {"placeholder": True}
    assert rr["replay_digest"] == digest(
        {"capability": "adapter.validate-package", "input": rr["input"], "status": "ok", "output": rr["output"]})
    assert rr["product_unchanged"] is True and rr["product_digest_before"] == rr["product_digest_after"]
    assert {k: v for k, v in _snap(root).items() if k != "plugin-debug" and not k.startswith("plugin-debug/")} == product_before
    # second handler appears in capabilities list; old handlers still present (old tests compatible)
    caps = pdbg.list_capabilities() if hasattr(pdbg, "list_capabilities") else pdbg.capabilities()
    names = [c["capability"] for c in caps["capabilities"]]
    assert "schema-gen.validate" in names and "adapter.validate-package" in names and len(names) == 6
    for old in ("collection.filter", "debug.echo", "json.canonicalize", "text.stats"):
        assert old in names
    assert pdbg.capability_kind("doc.write") == "write" and pdbg.capability_kind("adapter.validate-package") == "read_only"
    # input error recorded as replay error, not fabricated output
    rec3 = pdbg.record_event(root, capability="adapter.validate-package", status="ok",
                             input_value={"package": "not-object"}, output_value={"x": 1},
                             duration_ms=1, session_id=rec["session_id"], at=AT)
    rr3 = pdbg.replay_event(root, rec3["event"]["id"])
    assert rr3["status"] == "error" and "adapter.validate-package" in rr3["error"] and "output" not in rr3
    assert {k: v for k, v in _snap(root).items() if k != "plugin-debug" and not k.startswith("plugin-debug/")} == product_before
