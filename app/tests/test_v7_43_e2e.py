"""V7-43 生产证明（Build Receipt）e2e（14 道）。

S1 closed schema / fixtures / errors / docs / help；S2 从真实 order/源文件/做法锁/步骤/门报告 generate（actual sha256+bytes）；
S3 独立只读 verify 重算 receipt_digest/id/human/步骤派生并重读实际文件逐项比对；S4 human 可读 render/show；
S5 tamper / stale / 缺 / 多 / 重签但文件不符 / gate status / 坏 JSON 全部 fail-closed 定位、恢复通过；
CLI 纯 Python、nf order verify-receipt 等价入口、性能/回归/LF hygiene；MCP/Studio 如实未做。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re as _re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import build_receipt as br  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "build_receipt"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "build_receipt"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-43_BUILD_RECEIPT_TOP_BENCHMARK.md"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
AT = EX["at"]
BY = EX["by"]
RID = EX["receipt"]["id"]
RECEIPT_REL = EX["receipt"]["path"]
RECORD_ID = EX["record"]["id"]
P_TYPES = ["nf-build-receipt.schema.json", "nf-build-record.schema.json", "nf-build-recipe-lock.schema.json",
           "nf-build-gate-report.schema.json", "nf-build-receipt-verify.schema.json",
           "nf-build-receipt-generate-result.schema.json", "nf-build-receipt-show.schema.json",
           "nf-build-receipt-render.schema.json", "nf-build-receipt-list.schema.json"]
SCHEMA_FOR = {
    "receipt": "nf-build-receipt.schema.json", "record": "nf-build-record.schema.json",
    "lock": "nf-build-recipe-lock.schema.json", "gate": "nf-build-gate-report.schema.json",
    "verify": "nf-build-receipt-verify.schema.json", "generate": "nf-build-receipt-generate-result.schema.json",
    "show": "nf-build-receipt-show.schema.json", "render": "nf-build-receipt-render.schema.json",
    "list": "nf-build-receipt-list.schema.json",
}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
FIXTURE_RECEIPT = json.loads((ROOT_FX / RECEIPT_REL).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_ROOT / SCHEMA_FOR[name]).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [str(e.message) for e in errs][:5])


def _load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + b"\n")
    return path


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if root.is_dir():
        for p in sorted(root.rglob("*")):
            if p.is_file():
                out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _root(tmp_path: Path, sub: str = "root") -> Path:
    root = tmp_path / sub
    shutil.copytree(ROOT_FX, root)
    return root


def _receipt_path(root: Path) -> Path:
    return root / RECEIPT_REL


def _run(*args: str):
    r = run_cli("--json", *args)
    return r, r.json()


def _generate(root: Path, *extra: str):
    return _run("build-receipt", "generate", RECORD_ID, "--root", str(root), "--by", BY, "--at", AT, *extra)


def _verify(root: Path, receipt=None, json_mode: bool = True):
    args = ["build-receipt", "verify", "--root", str(root)]
    if receipt is not None:
        args += ["--receipt", str(receipt)]
    if not json_mode:
        return run_cli(*args)
    r = run_cli("--json", *args)
    return r, r.json()


def _show(root: Path, receipt=None):
    return _run("build-receipt", "show", str(receipt or _receipt_path(root)), "--root", str(root))


def _render(root: Path, receipt=None, out: Path | None = None):
    args = ["build-receipt", "render", str(receipt or _receipt_path(root)), "--root", str(root)]
    if out is not None:
        args += ["--out", str(out)]
    return _run(*args)


def _list(root: Path):
    return _run("build-receipt", "list", "--root", str(root))


def _err_code(env: dict) -> str | None:
    return (env.get("error") or {}).get("code")


def _issues(env: dict) -> list[dict]:
    res = env.get("result")
    return (res or {}).get("issues") or [] if isinstance(res, dict) else []


def _find(issues: list[dict], code: str | None = None, path: str | None = None) -> list[dict]:
    return [i for i in issues if (code is None or i["code"] == code) and (path is None or i["path"] == path)]


def _reseal(receipt: dict, *, fix_steps: bool = True) -> dict:
    r = copy.deepcopy(receipt)
    if fix_steps:
        table = {e["path"]: e for e in r["inputs"] + r["outputs"]}
        for s in r["steps"]:
            s["input_digest"] = digest(br._file_refs(s["inputs"], table))
            s["output_digest"] = digest(br._file_refs(s["outputs"], table))
    r["id"] = "brc_" + digest({k: v for k, v in r.items() if k not in ("id", "human", "receipt_digest")})[:16]
    r.pop("human", None)
    r.pop("receipt_digest", None)
    r["human"] = br.render_receipt(r)
    r["receipt_digest"] = digest({k: v for k, v in r.items() if k != "receipt_digest"})
    return r


def _rewrite(root: Path, mutate, *, reseal: bool = True, fix_steps: bool = True) -> dict:
    p = _receipt_path(root)
    r = _load(p)
    mutate(r)
    if reseal:
        r = _reseal(r, fix_steps=fix_steps)
    _write_json(p, r)
    return r


def _restore_receipt(root: Path, orig: bytes) -> None:
    _receipt_path(root).write_bytes(orig)


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_docs_help(tmp_path):
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(P_TYPES) and len(P_TYPES) == 9
    for name in P_TYPES:
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert raw and not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["additionalProperties"] is False
        assert "V7-43" in schema["title"] and "build_receipt/" in schema["$id"]

    brd = ROOT_FX / "build-receipt"
    assert sorted(p.name for p in (brd / "inputs").iterdir()) == ["brief.md", "source-notes.md"]
    assert sorted(p.name for p in (brd / "artifacts").iterdir()) == ["final.md", "outline.md"]
    assert sorted(p.name for p in (brd / "gates").iterdir()) == ["evidence.json", "style.json"]
    assert sorted(p.name for p in (brd / "records").iterdir()) == ["brd_buildreceipt-demo.json"]
    assert sorted(p.name for p in (brd / "receipts").iterdir()) == [RID + ".json"]
    order = _load(ROOT_FX / EX["order"]["path"])
    Draft202012Validator(json.loads((SCHEMA_DIR / "nf-production-order.schema.json").read_text(encoding="utf-8"))).validate(order)
    assert order["schema"] == "nf-production-order/1" and order["id"] == "po_buildreceipt-demo"
    assert order["state"] == "released" and order["revision"] == 1
    lock = _load(brd / "recipe.lock.json")
    _validate("lock", lock)
    assert lock["lock_digest"] == digest({k: v for k, v in lock.items() if k != "lock_digest"})
    record = _load(brd / "records" / "brd_buildreceipt-demo.json")
    _validate("record", record)
    for g in record["gates"]:
        rep = _load(ROOT_FX / g["path"])
        _validate("gate", rep)
        assert rep["id"] == g["id"] and rep["status"] == "passed"
        assert rep["gate_digest"] == digest({k: v for k, v in rep.items() if k != "gate_digest"})
    for section in ("inputs", "outputs"):
        for e in record[section]:
            raw = (ROOT_FX / e["path"]).read_bytes()
            assert e["sha256"] == sha256_hex(raw) and e["bytes"] == len(raw)

    rraw = (ROOT_FX / RECEIPT_REL).read_bytes()
    assert rraw == canonical_bytes(FIXTURE_RECEIPT) + b"\n"
    _validate("receipt", FIXTURE_RECEIPT)
    rec = FIXTURE_RECEIPT
    assert rec["id"] == RID == EX["receipt"]["id"]
    assert rec["receipt_digest"] == EX["receipt"]["receipt_digest"]
    assert rec["receipt_digest"] == digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    assert rec["id"] == "brc_" + digest({k: v for k, v in rec.items() if k not in ("id", "human", "receipt_digest")})[:16]
    assert rec["human"] == br.render_receipt(rec)
    assert EX["receipt"]["sha256"] == sha256_hex(rraw) and EX["receipt"]["bytes"] == len(rraw)
    assert EX["receipt"]["human_sha256"] == sha256_hex(rec["human"].encode("utf-8"))
    assert EX["record"]["sha256"] == sha256_hex((ROOT_FX / EX["record"]["path"]).read_bytes())
    assert EX["record"]["bytes"] == (ROOT_FX / EX["record"]["path"]).stat().st_size
    assert EX["order"]["digest"] == rec["order"]["digest"] == sha256_hex((ROOT_FX / rec["order"]["path"]).read_bytes())
    assert EX["order"]["bytes"] == rec["order"]["bytes"] == (ROOT_FX / rec["order"]["path"]).stat().st_size
    assert EX["recipe_lock"] == rec["recipe_lock"]
    assert EX["inputs"] == rec["inputs"] and EX["outputs"] == rec["outputs"] and EX["gates"] == rec["gates"]
    assert EX["steps"] == rec["steps"]
    assert rec["recipe_lock"]["sha256"] == sha256_hex((brd / "recipe.lock.json").read_bytes())
    assert rec["recipe_lock"]["digest"] == lock["lock_digest"] == order["recipe"]["digest"]
    for g in rec["gates"]:
        assert g["report_digest"] == sha256_hex((ROOT_FX / g["path"]).read_bytes())
        assert g["bytes"] == (ROOT_FX / g["path"]).stat().st_size
    for e in rec["inputs"] + rec["outputs"]:
        raw = (ROOT_FX / e["path"]).read_bytes()
        assert e["sha256"] == sha256_hex(raw) and e["bytes"] == len(raw)

    for p in sorted(FX.rglob("*")):
        if p.is_file():
            raw = p.read_bytes()
            assert raw and not raw.startswith(b"\xef\xbb\xbf"), p
            assert b"\r" not in raw, p
            raw.decode("utf-8")

    for code, exit_code in [("NF-BRC-001", 1), ("NF-BRC-002", 2), ("NF-BRC-003", 3), ("NF-BRC-004", 3),
                            ("NF-BRC-005", 1)]:
        assert code in ALL_CODES and ALL_CODES[code]["exit"] == exit_code, code
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]
    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in ec["codes"]]
    assert len(codes) == len(set(codes))

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 105.") == 1
    for word in ["nf build-receipt", "nf-build-receipt/1", "NF-BRC-004", "nf order verify-receipt",
                 "MCP/Studio 如实未做", "receipt_digest", "recipe_lock", "human"]:
        assert word in doc, word
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_43_e2e" in plan and "task-111" in plan

    h = run_cli("build-receipt", "--help")
    assert h.returncode == 0
    for verb in ["generate", "show", "list", "verify", "render"]:
        assert verb in h.stdout, verb
        hv = run_cli("build-receipt", verb, "--help")
        assert hv.returncode == 0, (verb, hv.stderr)
    oh = run_cli("order", "verify-receipt", "--help")
    assert oh.returncode == 0 and "--receipt" in oh.stdout
    vh = run_cli("build-receipt", "verify", "--help")
    assert "--receipt" in vh.stdout and "--root" in vh.stdout


# --------------------------------------------------------------------------- T02
def test_t02_generate_from_real_includes_all_fields_and_is_deterministic(tmp_path):
    root = _root(tmp_path, "t02root")
    out1 = tmp_path / "out1.json"
    out2 = tmp_path / "out2.json"
    r, env = _generate(root, "--out", str(out1))
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert r.stdout.count("\n") == 1 and "\n" not in r.stdout.strip()
    assert env["ok"] is True and env["exit"] == 0 and env["error"] is None
    res = env["result"]
    _validate("generate", res)
    assert res["generate_digest"] == digest({k: v for k, v in res.items() if k != "generate_digest"})
    rec = res["receipt"]
    _validate("receipt", rec)
    assert rec == FIXTURE_RECEIPT
    assert rec["id"] == RID and rec["receipt_digest"] == EX["receipt"]["receipt_digest"]
    assert res["receipt_path"] == str(out1.resolve())
    assert out1.read_bytes() == (ROOT_FX / RECEIPT_REL).read_bytes()
    assert rec["schema"] == "nf-build-receipt/1"
    assert rec["created_at"] == AT and rec["by"] == BY and rec["generator"] == {"name": "nf-build-receipt", "version": "1"}
    assert rec["order"] == {"id": "po_buildreceipt-demo", "revision": 1, "digest": EX["order"]["digest"],
                            "path": EX["order"]["path"], "bytes": EX["order"]["bytes"]}
    assert rec["order"]["digest"] == sha256_hex((root / rec["order"]["path"]).read_bytes())
    assert [e["path"] for e in rec["inputs"]] == ["build-receipt/inputs/brief.md", "build-receipt/inputs/source-notes.md"]
    assert [e["role"] for e in rec["inputs"]] == ["brief", "source"]
    for e in rec["inputs"] + rec["outputs"]:
        raw = (root / e["path"]).read_bytes()
        assert e["sha256"] == sha256_hex(raw) and e["bytes"] == len(raw)
    assert [e["path"] for e in rec["outputs"]] == ["build-receipt/artifacts/outline.md", "build-receipt/artifacts/final.md"]
    assert [e["role"] for e in rec["outputs"]] == ["outline", "final"]
    assert rec["recipe_lock"]["id"] == "rcp-star-bridge-release" and rec["recipe_lock"]["version"] == "1.0.0"
    assert rec["recipe_lock"]["path"] == "build-receipt/recipe.lock.json"
    assert rec["recipe_lock"]["sha256"] == sha256_hex((root / rec["recipe_lock"]["path"]).read_bytes())
    lock = _load(root / rec["recipe_lock"]["path"])
    assert rec["recipe_lock"]["digest"] == lock["lock_digest"] == _load(root / rec["order"]["path"])["recipe"]["digest"]
    assert [(s["seq"], s["id"], s["name"]) for s in rec["steps"]] == [(1, "S01", "outline"), (2, "S02", "draft")]
    assert all(s["input_digest"] and s["output_digest"] and s["params_digest"] for s in rec["steps"])
    table = {e["path"]: e for e in rec["inputs"] + rec["outputs"]}
    for s in rec["steps"]:
        assert s["input_digest"] == digest([{"path": p, "sha256": table[p]["sha256"], "bytes": table[p]["bytes"]} for p in s["inputs"]])
        assert s["output_digest"] == digest([{"path": p, "sha256": table[p]["sha256"], "bytes": table[p]["bytes"]} for p in s["outputs"]])
    assert rec["steps"][1]["inputs"] == ["build-receipt/inputs/brief.md", "build-receipt/inputs/source-notes.md", "build-receipt/artifacts/outline.md"]
    assert [(g["id"], g["status"]) for g in rec["gates"]] == [("evidence", "passed"), ("style", "passed")]
    for g in rec["gates"]:
        assert g["report_digest"] == sha256_hex((root / g["path"]).read_bytes()) and g["bytes"] == (root / g["path"]).stat().st_size
    assert rec["receipt_digest"] == digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    assert rec["id"] == "brc_" + digest({k: v for k, v in rec.items() if k not in ("id", "human", "receipt_digest")})[:16]
    h = rec["human"]
    for word in ["po_buildreceipt-demo", "build-receipt/inputs/brief.md", "build-receipt/inputs/source-notes.md",
                 "build-receipt/artifacts/outline.md", "build-receipt/artifacts/final.md", "rcp-star-bridge-release", "1.0.0",
                 "S01", "S02", "evidence", "style", rec["recipe_lock"]["digest"]]:
        assert word in h, word

    r2, env2 = _generate(root, "--out", str(out2))
    assert r2.returncode == 0
    assert env2["result"]["receipt"] == rec and env2["result"]["receipt_digest"] == rec["receipt_digest"]
    assert out2.read_bytes() == out1.read_bytes()

    shutil.rmtree(root / "build-receipt" / "receipts")
    r3, env3 = _generate(root)
    assert r3.returncode == 0, r3.stdout
    saved = root / "build-receipt" / "receipts" / (RID + ".json")
    assert saved.is_file() and saved.read_bytes() == out1.read_bytes()
    assert env3["result"]["receipt_path"] == str(saved.resolve())

    missing_out = tmp_path / "must_not_exist.json"
    r4, env4 = _run("build-receipt", "generate", "no-such-record", "--root", str(root), "--out", str(missing_out))
    assert r4.returncode == 2 and _err_code(env4) == "NF-BRC-002"
    bad_rec = tmp_path / "bad_record.json"
    bad_rec.write_bytes(b"{not-json")
    r5, env5 = _run("build-receipt", "generate", str(bad_rec), "--root", str(root), "--out", str(missing_out))
    assert r5.returncode == 1 and _err_code(env5) == "NF-BRC-001"
    src = root / "build-receipt/inputs/source-notes.md"
    orig = src.read_bytes()
    src.unlink()
    r6, env6 = _run("build-receipt", "generate", RECORD_ID, "--root", str(root), "--out", str(missing_out))
    assert r6.returncode == 2 and _err_code(env6) == "NF-BRC-002"
    src.write_bytes(orig)
    rec2 = _load(root / "build-receipt/records/brd_buildreceipt-demo.json")
    rec2["gates"] = []
    bad2 = tmp_path / "bad2.json"
    _write_json(bad2, rec2)
    r7, env7 = _run("build-receipt", "generate", str(bad2), "--root", str(root), "--out", str(missing_out))
    assert r7.returncode == 1 and _err_code(env7) == "NF-BRC-001"
    rec3 = _load(root / "build-receipt/records/brd_buildreceipt-demo.json")
    rec3["order"]["id"] = "po_other"
    bad3 = tmp_path / "bad3.json"
    _write_json(bad3, rec3)
    r8, env8 = _run("build-receipt", "generate", str(bad3), "--root", str(root), "--out", str(missing_out))
    assert r8.returncode == 1 and _err_code(env8) == "NF-BRC-001"
    gate_path = root / "build-receipt/gates/evidence.json"
    gorig = gate_path.read_bytes()
    g = _load(gate_path)
    g["status"] = "failed"
    g["gate_digest"] = digest({k: v for k, v in g.items() if k != "gate_digest"})
    _write_json(gate_path, g)
    r9, env9 = _run("build-receipt", "generate", RECORD_ID, "--root", str(root), "--out", str(missing_out))
    assert r9.returncode == 1 and _err_code(env9) == "NF-BRC-005", (r9.stdout, r9.stderr)
    assert not missing_out.exists()
    gate_path.write_bytes(gorig)
    extra = root / "build-receipt/inputs/extra.txt"
    extra.write_bytes(b"extra")
    r10, env10 = _run("build-receipt", "generate", RECORD_ID, "--root", str(root), "--out", str(missing_out))
    assert r10.returncode == 1 and _err_code(env10) == "NF-BRC-001"
    extra.unlink()
    assert not missing_out.exists()


# --------------------------------------------------------------------------- T03
def test_t03_independent_verify_passes_readonly_and_external_recompute(tmp_path):
    root = _root(tmp_path, "t03root")
    before = _tree(root)
    receipt = _receipt_path(root)
    r, env = _verify(root, receipt)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "\n" not in r.stdout.strip()
    v = env["result"]
    _validate("verify", v)
    assert env["ok"] is True and v["verified"] is True and v["state"] == "current"
    assert v["scope"] == {"kind": "receipt", "receipt": str(receipt.resolve())}
    assert v["id"] == RID and v["receipt_digest"] == EX["receipt"]["receipt_digest"]
    assert v["counts"] == {"receipts": 1, "valid": 1, "invalid": 0, "stale": 0, "inputs": 2, "outputs": 2,
                           "steps": 2, "gates": 2, "issues": 0}
    assert v["issues"] == [] and len(v["items"]) == 1
    it = v["items"][0]
    assert it["valid"] is True and it["state"] == "current" and it["receipt_digest"] == v["receipt_digest"]
    assert it["receipt_path"] == str(receipt.resolve())
    for check in ["receipt_closed", "receipt_digest", "receipt_id", "human_render", "steps_recompute",
                  "order_fresh", "inputs_fresh", "outputs_fresh", "recipe_lock_fresh", "gates_fresh", "sets_complete"]:
        assert check in v["checks"], check
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    assert _tree(root) == before

    r2, env2 = _verify(root)
    v2 = env2["result"]
    assert r2.returncode == 0 and v2["verified"] is True and v2["scope"] == {"kind": "root", "receipt": None}
    assert v2["counts"]["receipts"] == 1 and v2["counts"]["valid"] == 1 and len(v2["items"]) == 1
    assert v2["issues"] == [] and v2["id"] is None and v2["receipt_digest"] is None
    r3, env3 = _run("build-receipt", "verify", "--receipt", str(receipt))
    assert r3.returncode == 0 and env3["result"]["verified"] is True and env3["result"]["root"] == str(root.resolve())
    r4, env4 = _verify(root, RID)
    assert r4.returncode == 0 and env4["result"]["id"] == RID and env4["result"]["verified"] is True

    raw = receipt.read_bytes()
    obj = json.loads(raw.decode("utf-8"))
    assert obj["schema"] == "nf-build-receipt/1"
    body = {k: v for k, v in obj.items() if k != "receipt_digest"}
    canon = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    assert hashlib.sha256(canon).hexdigest() == obj["receipt_digest"]
    for e in obj["inputs"] + obj["outputs"]:
        actual = (root / e["path"]).read_bytes()
        assert hashlib.sha256(actual).hexdigest() == e["sha256"] and len(actual) == e["bytes"]
    assert hashlib.sha256((root / obj["order"]["path"]).read_bytes()).hexdigest() == obj["order"]["digest"]
    assert hashlib.sha256((root / obj["recipe_lock"]["path"]).read_bytes()).hexdigest() == obj["recipe_lock"]["sha256"]
    for g in obj["gates"]:
        assert hashlib.sha256((root / g["path"]).read_bytes()).hexdigest() == g["report_digest"]
    assert _tree(root) == before, "verify 必须完全只读零写"


# --------------------------------------------------------------------------- T04
def test_t04_changed_input_fails_located_and_restore_passes(tmp_path):
    root = _root(tmp_path, "t04root")
    receipt = _receipt_path(root)
    inp = root / "build-receipt/inputs/brief.md"
    orig = inp.read_bytes()
    inp.write_bytes(orig + b"x")
    r, env = _verify(root, receipt)
    assert r.returncode == 3 and env["ok"] is False and _err_code(env) == "NF-BRC-004"
    v = env["result"]
    assert v["verified"] is False and v["state"] == "stale" and v["id"] == RID
    ch = _find(v["issues"], "input_changed")
    assert len(ch) == 1 and ch[0]["kind"] == "stale" and ch[0]["path"] == "/inputs/0/sha256"
    assert ch[0]["file"] == "build-receipt/inputs/brief.md"
    assert EX["inputs"][0]["sha256"] in ch[0]["message"]
    assert _find(v["issues"], "input_bytes_mismatch", "/inputs/0/bytes")
    inp.write_bytes(orig)
    r2, env2 = _verify(root, receipt)
    assert r2.returncode == 0 and env2["result"]["verified"] is True and env2["result"]["issues"] == []

    inp2 = root / "build-receipt/inputs/source-notes.md"
    orig2 = inp2.read_bytes()
    changed = orig2.replace("离线协作".encode("utf-8"), "在线协作".encode("utf-8"))
    assert len(changed) == len(orig2) and changed != orig2
    inp2.write_bytes(changed)
    r3, env3 = _verify(root, receipt)
    assert r3.returncode == 3 and _err_code(env3) == "NF-BRC-004"
    ch2 = _find(env3["result"]["issues"], "input_changed", "/inputs/1/sha256")
    assert len(ch2) == 1 and ch2[0]["file"] == "build-receipt/inputs/source-notes.md"
    assert not _find(env3["result"]["issues"], "input_bytes_mismatch", "/inputs/1/bytes")

    stale_out = tmp_path / "stale.json"
    r4, env4 = _run("build-receipt", "generate", RECORD_ID, "--root", str(root), "--by", BY, "--at", AT,
                    "--out", str(stale_out))
    assert r4.returncode == 3 and _err_code(env4) == "NF-BRC-004"
    assert (env4.get("error") or {}).get("path") == "/inputs/1/sha256"
    assert not stale_out.exists()
    inp2.write_bytes(orig2)
    r5, env5 = _verify(root, receipt)
    assert r5.returncode == 0 and env5["result"]["verified"] is True
    r6, env6 = _generate(root, "--out", str(stale_out))
    assert r6.returncode == 0 and env6["result"]["receipt"] == FIXTURE_RECEIPT


# --------------------------------------------------------------------------- T05
def test_t05_changed_or_missing_output_fails_located_and_restore_passes(tmp_path):
    root = _root(tmp_path, "t05root")
    receipt = _receipt_path(root)
    out = root / "build-receipt/artifacts/final.md"
    orig = out.read_bytes()
    out.write_bytes(orig + "（补一句）".encode("utf-8"))
    r, env = _verify(root, receipt)
    assert r.returncode == 3 and _err_code(env) == "NF-BRC-004"
    v = env["result"]
    assert v["verified"] is False and v["state"] == "stale"
    ch = _find(v["issues"], "output_changed")
    assert len(ch) == 1 and ch[0]["path"] == "/outputs/1/sha256" and ch[0]["file"] == "build-receipt/artifacts/final.md"
    assert ch[0]["kind"] == "stale"
    assert _find(v["issues"], "output_bytes_mismatch", "/outputs/1/bytes")
    assert not [i for i in v["issues"] if i["path"].startswith("/inputs/")]

    rs, envs = _show(root, receipt)
    assert rs.returncode == 3 and _err_code(envs) == "NF-BRC-004" and envs["result"]["verified"] is False
    rr, envr = _render(root, receipt)
    assert rr.returncode == 3 and _err_code(envr) == "NF-BRC-004" and envr["result"]["verified"] is False
    out.write_bytes(orig)
    r2, env2 = _verify(root, receipt)
    assert r2.returncode == 0 and env2["result"]["verified"] is True and env2["result"]["issues"] == []

    out0 = root / "build-receipt/artifacts/outline.md"
    orig0 = out0.read_bytes()
    out0.unlink()
    r3, env3 = _verify(root, receipt)
    assert r3.returncode == 3 and _err_code(env3) == "NF-BRC-004"
    v3 = env3["result"]
    miss = _find(v3["issues"], "output_missing")
    assert len(miss) == 1 and miss[0]["path"] == "/outputs/0/path" and miss[0]["file"] == "build-receipt/artifacts/outline.md"
    assert miss[0]["kind"] == "stale"
    out0.write_bytes(orig0)
    r4, env4 = _verify(root, receipt)
    assert r4.returncode == 0 and env4["result"]["verified"] is True


# --------------------------------------------------------------------------- T06
def test_t06_missing_and_unexpected_files_fail_with_specific_paths(tmp_path):
    root = _root(tmp_path, "t06root")
    receipt = _receipt_path(root)
    inp = root / "build-receipt/inputs/brief.md"
    orig = inp.read_bytes()
    inp.unlink()
    r, env = _verify(root, receipt)
    assert r.returncode == 3 and _err_code(env) == "NF-BRC-004"
    assert _find(env["result"]["issues"], "input_missing", "/inputs/0/path")
    assert env["result"]["issues"][0]["file"] == "build-receipt/inputs/brief.md"
    inp.write_bytes(orig)
    r0, env0 = _verify(root, receipt)
    assert r0.returncode == 0 and env0["result"]["issues"] == []

    extras = [root / "build-receipt/inputs/extra.txt",
              root / "build-receipt/artifacts/extra.md",
              root / "build-receipt/gates/extra.json"]
    for i, p in enumerate(extras):
        p.write_bytes(b"extra-" + str(i).encode("ascii"))
    r2, env2 = _verify(root, receipt)
    assert r2.returncode == 3 and _err_code(env2) == "NF-BRC-004"
    v2 = env2["result"]
    for code, path, frel in [("input_unexpected", "/inputs", "build-receipt/inputs/extra.txt"),
                             ("output_unexpected", "/outputs", "build-receipt/artifacts/extra.md"),
                             ("gate_unexpected", "/gates", "build-receipt/gates/extra.json")]:
        got = _find(v2["issues"], code, path)
        assert len(got) == 1 and got[0]["file"] == frel and got[0]["kind"] == "stale", code
    for p in extras:
        p.unlink()
    r3, env3 = _verify(root, receipt)
    assert r3.returncode == 0 and env3["result"]["issues"] == []


# --------------------------------------------------------------------------- T07
def test_t07_recipe_lock_changed_tampered_or_resealed_fails_located(tmp_path):
    root = _root(tmp_path, "t07root")
    receipt = _receipt_path(root)
    lock_path = root / "build-receipt/recipe.lock.json"
    orig_lock = lock_path.read_bytes()
    orig_receipt = receipt.read_bytes()

    mutated = orig_lock.replace(b'"version": "1.0.0"', b'"version": "1.0.1"')
    assert mutated != orig_lock
    lock_path.write_bytes(mutated)
    r, env = _verify(root, receipt)
    assert r.returncode == 3 and _err_code(env) == "NF-BRC-003" and env["result"]["verified"] is False
    issues = env["result"]["issues"]
    assert _find(issues, "recipe_lock_changed", "/recipe_lock/sha256")
    assert _find(issues, "recipe_lock_digest_mismatch", "/recipe_lock/digest")
    assert _find(issues, "recipe_lock_version_mismatch", "/recipe_lock/version")
    assert all(i["file"] == "build-receipt/recipe.lock.json" for i in issues if i["path"].startswith("/recipe_lock"))
    lock_path.write_bytes(orig_lock)
    r0, env0 = _verify(root, receipt)
    assert r0.returncode == 0 and env0["result"]["verified"] is True

    _rewrite(root, lambda x: x["recipe_lock"].__setitem__("digest", "0" * 64), reseal=False)
    r2, env2 = _verify(root, receipt)
    assert r2.returncode == 3 and _err_code(env2) == "NF-BRC-003"
    assert _find(env2["result"]["issues"], "receipt_digest_mismatch", "/receipt_digest")
    assert _find(env2["result"]["issues"], "recipe_lock_digest_mismatch", "/recipe_lock/digest")
    _restore_receipt(root, orig_receipt)

    _rewrite(root, lambda x: x["recipe_lock"].__setitem__("sha256", "0" * 64), reseal=True, fix_steps=True)
    r3, env3 = _verify(root, receipt)
    assert r3.returncode == 3 and _err_code(env3) == "NF-BRC-004" and env3["result"]["state"] == "stale"
    assert _find(env3["result"]["issues"], "recipe_lock_changed", "/recipe_lock/sha256")
    _restore_receipt(root, orig_receipt)
    r4, env4 = _verify(root, receipt)
    assert r4.returncode == 0 and env4["result"]["verified"] is True


# --------------------------------------------------------------------------- T08
def test_t08_gate_report_and_status_changes_fail_located(tmp_path):
    root = _root(tmp_path, "t08root")
    receipt = _receipt_path(root)
    gate_path = root / "build-receipt/gates/evidence.json"
    orig_gate = gate_path.read_bytes()
    orig_receipt = receipt.read_bytes()

    g = _load(gate_path)
    g["summary"] = g["summary"] + "（改）"
    _write_json(gate_path, g)
    r, env = _verify(root, receipt)
    assert r.returncode == 3 and _err_code(env) == "NF-BRC-003"
    issues = env["result"]["issues"]
    changed = _find(issues, "gate_report_changed", "/gates/0/report_digest")
    assert len(changed) == 1 and changed[0]["file"] == "build-receipt/gates/evidence.json"
    assert _find(issues, "gate_report_digest_mismatch", "/gates/0/path")
    gate_path.write_bytes(orig_gate)
    r0, env0 = _verify(root, receipt)
    assert r0.returncode == 0 and env0["result"]["verified"] is True

    g = _load(gate_path)
    g["status"] = "failed"
    g["gate_digest"] = digest({k: v for k, v in g.items() if k != "gate_digest"})
    _write_json(gate_path, g)
    r2, env2 = _verify(root, receipt)
    assert r2.returncode == 3 and _err_code(env2) == "NF-BRC-003" and env2["result"]["state"] == "invalid"
    iss2 = env2["result"]["issues"]
    assert _find(iss2, "gate_report_changed", "/gates/0/report_digest")
    assert _find(iss2, "gate_status_mismatch", "/gates/0/status")
    assert _find(iss2, "gate_report_not_passed", "/gates/0/status")
    gate_path.write_bytes(orig_gate)

    gate_path.unlink()
    r3, env3 = _verify(root, receipt)
    assert r3.returncode == 3 and _err_code(env3) == "NF-BRC-004" and env3["result"]["state"] == "stale"
    miss = _find(env3["result"]["issues"], "gate_report_missing", "/gates/0/path")
    assert len(miss) == 1 and miss[0]["file"] == "build-receipt/gates/evidence.json"
    gate_path.write_bytes(orig_gate)

    _rewrite(root, lambda x: x["gates"][0].__setitem__("status", "failed"), reseal=False)
    r4, env4 = _verify(root, receipt)
    assert r4.returncode == 3 and _err_code(env4) == "NF-BRC-003"
    assert _find(env4["result"]["issues"], "receipt_schema_invalid", "/gates/0/status")
    _restore_receipt(root, orig_receipt)
    r5, env5 = _verify(root, receipt)
    assert r5.returncode == 0 and env5["result"]["verified"] is True


# --------------------------------------------------------------------------- T09
def test_t09_tampered_receipt_bad_json_and_missing_receipt(tmp_path):
    root = _root(tmp_path, "t09root")
    receipt = _receipt_path(root)
    orig = receipt.read_bytes()
    tamper_fns = [
        lambda x: x["order"].__setitem__("digest", "0" * 64),
        lambda x: x["inputs"][0].__setitem__("sha256", "1" * 64),
        lambda x: x["outputs"][0].__setitem__("bytes", x["outputs"][0]["bytes"] + 1),
        lambda x: x["recipe_lock"].__setitem__("id", "rcp-other"),
        lambda x: x["steps"][0].__setitem__("output_digest", "2" * 64),
        lambda x: x["gates"][0].__setitem__("report_digest", "3" * 64),
        lambda x: x.__setitem__("by", "someone-else"),
        lambda x: x.__setitem__("created_at", "2026-12-19T13:59:00Z"),
    ]
    for i, fn in enumerate(tamper_fns):
        _rewrite(root, fn, reseal=False)
        r, env = _verify(root, receipt)
        assert r.returncode == 3 and _err_code(env) == "NF-BRC-003", (i, r.stdout[:300])
        v = env["result"]
        assert v["verified"] is False and v["state"] == "invalid"
        assert _find(v["issues"], "receipt_digest_mismatch", "/receipt_digest"), i
        _restore_receipt(root, orig)

    receipt.write_bytes(b"{bad json")
    r2, env2 = _verify(root, receipt)
    assert r2.returncode == 3 and _err_code(env2) == "NF-BRC-003"
    assert _find(env2["result"]["issues"], "receipt_unparseable", "/")
    assert env2["result"]["items"][0]["state"] == "invalid"

    receipt.write_bytes(orig.replace(b'"schema":"nf-build-receipt/1"', b'"schema":"nf-build-receipt/1","schema":"nf-build-receipt/1"'))
    r3, env3 = _verify(root, receipt)
    assert r3.returncode == 3 and _err_code(env3) == "NF-BRC-003"
    assert _find(env3["result"]["issues"], "receipt_unparseable", "/")
    receipt.write_bytes(b"\xef\xbb\xbf" + orig)
    r4, env4 = _verify(root, receipt)
    assert r4.returncode == 3 and _err_code(env4) == "NF-BRC-003"
    assert _find(env4["result"]["issues"], "receipt_unparseable", "/")
    _restore_receipt(root, orig)

    _rewrite(root, lambda x: x.__setitem__("extra", 1), reseal=False)
    r5, env5 = _verify(root, receipt)
    assert r5.returncode == 3 and _err_code(env5) == "NF-BRC-003"
    assert _find(env5["result"]["issues"], "receipt_schema_invalid")

    r6 = json.loads(orig.decode("utf-8"))
    r6["human"] = "# 伪造的可读摘要\n" + "伪造内容" * 20
    r6["receipt_digest"] = digest({k: v for k, v in r6.items() if k != "receipt_digest"})
    _write_json(receipt, r6)
    r7, env7 = _verify(root, receipt)
    assert r7.returncode == 3 and _err_code(env7) == "NF-BRC-003"
    assert _find(env7["result"]["issues"], "human_mismatch", "/human")
    _restore_receipt(root, orig)

    r8, env8 = _verify(root, tmp_path / "no_such_receipt.json")
    assert r8.returncode == 2 and _err_code(env8) == "NF-BRC-002"
    r9, env9 = _verify(root, receipt)
    assert r9.returncode == 0 and env9["result"]["verified"] is True


# --------------------------------------------------------------------------- T10
def test_t10_resealed_proof_with_mismatched_files_still_fails(tmp_path):
    root = _root(tmp_path, "t10root")
    receipt = _receipt_path(root)
    orig = receipt.read_bytes()
    orig_obj = _load(receipt)

    def bad_input_sha(x):
        x["inputs"][0]["sha256"] = "0" * 64

    rr = _rewrite(root, bad_input_sha, reseal=True, fix_steps=True)
    assert rr["id"] != orig_obj["id"], "input 参与 id 派生，重签会换新 id"
    assert rr["receipt_digest"] != orig_obj["receipt_digest"]
    r, env = _verify(root, receipt)
    assert r.returncode == 3 and _err_code(env) == "NF-BRC-004", (r.stdout[:500], r.stderr[:300])
    v = env["result"]
    assert v["state"] == "stale" and v["verified"] is False
    assert {i["kind"] for i in v["issues"]} == {"stale"}, v["issues"]
    assert [i["code"] for i in v["issues"]] == ["input_changed"]
    assert v["issues"][0]["path"] == "/inputs/0/sha256" and v["issues"][0]["file"] == "build-receipt/inputs/brief.md"
    _restore_receipt(root, orig)

    _rewrite(root, lambda x: x["outputs"][1].__setitem__("bytes", x["outputs"][1]["bytes"] + 1), reseal=True)
    r2, env2 = _verify(root, receipt)
    assert r2.returncode == 3 and _err_code(env2) == "NF-BRC-004"
    assert _find(env2["result"]["issues"], "output_bytes_mismatch", "/outputs/1/bytes")
    _restore_receipt(root, orig)

    _rewrite(root, bad_input_sha, reseal=True, fix_steps=False)
    r3, env3 = _verify(root, receipt)
    assert r3.returncode == 3 and _err_code(env3) == "NF-BRC-003"
    v3 = env3["result"]
    assert _find(v3["issues"], "step_input_digest_mismatch", "/steps/0/input_digest")
    assert _find(v3["issues"], "step_input_digest_mismatch", "/steps/1/input_digest")
    assert _find(v3["issues"], "input_changed", "/inputs/0/sha256")
    _restore_receipt(root, orig)

    def bad_step(x):
        x["steps"][0]["input_digest"] = "f" * 64

    _rewrite(root, bad_step, reseal=True, fix_steps=False)
    r4, env4 = _verify(root, receipt)
    assert r4.returncode == 3 and _err_code(env4) == "NF-BRC-003"
    assert _find(env4["result"]["issues"], "step_input_digest_mismatch", "/steps/0/input_digest")
    assert env4["result"]["state"] == "invalid"
    _restore_receipt(root, orig)

    _rewrite(root, lambda x: x["gates"][0].__setitem__("report_digest", "0" * 64), reseal=True)
    r5, env5 = _verify(root, receipt)
    assert r5.returncode == 3 and _err_code(env5) == "NF-BRC-004"
    assert _find(env5["result"]["issues"], "gate_report_changed", "/gates/0/report_digest")
    _restore_receipt(root, orig)
    r6, env6 = _verify(root, receipt)
    assert r6.returncode == 0 and env6["result"]["verified"] is True and env6["result"]["issues"] == []


# --------------------------------------------------------------------------- T11
def test_t11_order_verify_receipt_entry_and_stale_order(tmp_path):
    root = _root(tmp_path, "t11root")
    receipt = _receipt_path(root)
    before = _tree(root)
    oc = run_cli("--json", "order", "check", "--root", str(root), "po_buildreceipt-demo")
    assert oc.returncode == 0 and oc.json()["result"]["valid"] is True
    r1, env1 = _run("order", "verify-receipt", "--receipt", str(receipt), "--root", str(root))
    r0, env0 = _verify(root, receipt)
    assert r1.returncode == 0 and env1["result"]["verified"] is True
    assert env1["result"]["verify_digest"] == env0["result"]["verify_digest"]
    assert env1["result"]["receipt_digest"] == EX["receipt"]["receipt_digest"]
    assert _tree(root) == before
    r2, env2 = _run("order", "verify-receipt", "--receipt", RID, "--root", str(root))
    assert r2.returncode == 0 and env2["result"]["id"] == RID
    r3 = run_cli("--json", "order", "verify-receipt", "--root", str(root))
    assert r3.returncode != 0
    r4, env4 = _run("order", "verify-receipt", "--receipt", str(tmp_path / "nope.json"), "--root", str(root))
    assert r4.returncode == 2 and _err_code(env4) == "NF-BRC-002"

    op = root / "orders/po_buildreceipt-demo.json"
    orig = op.read_bytes()
    changed = orig.replace("星桥 3.0 发布说明生产单".encode("utf-8"), "星桥 3.0 发布说明生产单（改）".encode("utf-8"))
    assert changed != orig
    op.write_bytes(changed)
    r5, env5 = _run("order", "verify-receipt", "--receipt", str(receipt), "--root", str(root))
    assert r5.returncode == 3 and _err_code(env5) == "NF-BRC-004"
    v5 = env5["result"]
    assert v5["state"] == "stale" and v5["verified"] is False
    ch = _find(v5["issues"], "order_changed", "/order/digest")
    assert len(ch) == 1 and ch[0]["file"] == "orders/po_buildreceipt-demo.json"
    assert _find(v5["issues"], "order_bytes_mismatch", "/order/bytes")
    r6, env6 = _verify(root, receipt)
    assert r6.returncode == 3 and _err_code(env6) == "NF-BRC-004"
    assert _find(env6["result"]["issues"], "order_changed", "/order/digest")
    op.unlink()
    r7, env7 = _verify(root, receipt)
    assert r7.returncode == 3 and _err_code(env7) == "NF-BRC-004"
    assert _find(env7["result"]["issues"], "order_missing", "/order/path")
    op.write_bytes(orig)
    r8, env8 = _run("order", "verify-receipt", "--receipt", str(receipt), "--root", str(root))
    assert r8.returncode == 0 and env8["result"]["verified"] is True
    oh = run_cli("order", "--help")
    assert oh.returncode == 0
    for verb in ["new", "show", "list", "check", "release", "revise", "close", "archive", "run"]:
        assert verb in oh.stdout, verb
    assert "verify-receipt" in oh.stdout
    oc2 = run_cli("--json", "order", "check", "--root", str(root), "po_buildreceipt-demo")
    assert oc2.returncode == 0 and oc2.json()["result"]["valid"] is True
    assert oc2.json()["result"]["state"] == "released"


# --------------------------------------------------------------------------- T12
def test_t12_human_render_show_and_verify_consistency(tmp_path):
    root = _root(tmp_path, "t12root")
    receipt = _receipt_path(root)
    rec = _load(receipt)
    htext = rec["human"]
    assert htext.count("\r") == 0 and len(htext) > 300

    r, env = _render(root, receipt)
    assert r.returncode == 0, (r.stdout, r.stderr)
    res = env["result"]
    _validate("render", res)
    assert res["schema"] == "nf-build-receipt-render/1" and res["id"] == RID
    assert res["receipt_digest"] == rec["receipt_digest"] and res["text"] == htext
    assert res["render_digest"] == digest({k: v for k, v in res.items() if k != "render_digest"})
    for word in ["# 生产证明 · po_buildreceipt-demo", "证明 id：" + RID, "格式：nf-build-receipt/1",
                 "生成时间：" + AT, "证明人：" + BY, "生成器：nf-build-receipt 1",
                 "订单 id：po_buildreceipt-demo · revision 1", rec["order"]["path"], rec["order"]["digest"],
                 "做法 id：rcp-star-bridge-release · version 1.0.0", rec["recipe_lock"]["digest"],
                 rec["recipe_lock"]["sha256"], "## 输入（2）", "## 做法锁（recipe lock）", "## 步骤（2）",
                 "## 输出（2）", "## 门（2）", "nf build-receipt verify", "非密码学签名"]:
        assert word in htext, word
    for e in rec["inputs"] + rec["outputs"]:
        assert e["path"] in htext and e["sha256"] in htext and ("bytes " + str(e["bytes"])) in htext
    for s in rec["steps"]:
        assert s["id"] + " · " + s["name"] in htext
        assert "input_digest: " + s["input_digest"] in htext and "output_digest: " + s["output_digest"] in htext
        assert s["input_digest"] in res["text"] and s["output_digest"] in res["text"]
    for g in rec["gates"]:
        assert g["id"] + " · status=" + g["status"] + " · report_digest=" + g["report_digest"] in htext
        assert g["path"] in htext
    known = {rec["receipt_digest"], rec["order"]["digest"], rec["recipe_lock"]["digest"], rec["recipe_lock"]["sha256"]}
    known |= {e["sha256"] for e in rec["inputs"] + rec["outputs"]}
    known |= {s["input_digest"] for s in rec["steps"]} | {s["output_digest"] for s in rec["steps"]}
    known |= {s.get("params_digest") for s in rec["steps"] if s.get("params_digest")}
    known |= {g["report_digest"] for g in rec["gates"]}
    shown = set(_re.findall(r"[0-9a-f]{64}", htext))
    assert shown and shown <= known, shown - known

    md = tmp_path / "receipt.md"
    r2, env2 = _render(root, receipt, out=md)
    assert r2.returncode == 0 and env2["result"]["out"] == str(md.resolve())
    assert md.read_bytes() == (htext + "\n").encode("utf-8") and b"\r" not in md.read_bytes()
    rh = run_cli("build-receipt", "render", str(receipt), "--root", str(root))
    assert rh.returncode == 0 and htext in rh.stdout.replace("\r\n", "\n")
    assert ("receipt_digest=" + rec["receipt_digest"]) in rh.stdout

    rs, envs = _show(root, receipt)
    assert rs.returncode == 0, (rs.stdout, rs.stderr)
    sres = envs["result"]
    _validate("show", sres)
    assert sres["verified"] is True and sres["state"] == "current" and sres["id"] == RID
    assert sres["receipt"] == rec and sres["receipt_digest"] == rec["receipt_digest"]
    assert sres["verify"]["verified"] is True and sres["issues"] == []
    assert sres["show_digest"] == digest({k: v for k, v in sres.items() if k != "show_digest"})
    assert sres["receipt"]["human"] == res["text"]
    sh = run_cli("build-receipt", "show", str(receipt), "--root", str(root))
    assert sh.returncode == 0 and htext in sh.stdout.replace("\r\n", "\n")
    assert ("receipt_digest=" + rec["receipt_digest"]) in sh.stdout
    vh = run_cli("build-receipt", "verify", "--receipt", str(receipt), "--root", str(root))
    assert vh.returncode == 0
    for word in ["verified=true", "state=current", "checks:", "receipt_digest=" + rec["receipt_digest"],
                 "inputs=2", "outputs=2", "gates=2"]:
        assert word in vh.stdout, word

    orig = receipt.read_bytes()
    _rewrite(root, lambda x: x.__setitem__("receipt_digest", "0" * 64), reseal=False)
    rv, envv = _verify(root, receipt)
    rsh, envsh = _show(root, receipt)
    rrd, envrd = _render(root, receipt)
    assert rv.returncode == rsh.returncode == rrd.returncode == 3
    assert _err_code(envv) == _err_code(envsh) == _err_code(envrd) == "NF-BRC-003"
    assert _find(envv["result"]["issues"], "receipt_digest_mismatch", "/receipt_digest")
    assert envrd["result"]["verified"] is False
    assert envsh["result"]["receipt"] is None
    _restore_receipt(root, orig)
    rv2, envv2 = _verify(root, receipt)
    assert rv2.returncode == 0 and envv2["result"]["verified"] is True


# --------------------------------------------------------------------------- T13
def test_t13_list_empty_root_perf_determinism_independence_and_pure_python(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path, "t13root")
    before = _tree(root)
    r, env = _list(root)
    assert r.returncode == 0, (r.stdout, r.stderr)
    res = env["result"]
    _validate("list", res)
    assert res["schema"] == "nf-build-receipt-list/1"
    assert res["counts"] == {"receipts": 1, "valid": 1, "invalid": 0, "stale": 0}
    row = res["receipts"][0]
    assert row["id"] == RID and row["state"] == "current" and row["valid"] is True
    assert row["order_id"] == "po_buildreceipt-demo" and row["created_at"] == AT and row["by"] == BY
    assert row["receipt_digest"] == EX["receipt"]["receipt_digest"] and row["issues"] == []
    assert res["list_digest"] == digest({k: v for k, v in res.items() if k != "list_digest"})
    assert _tree(root) == before

    inp = root / "build-receipt/inputs/brief.md"
    orig = inp.read_bytes()
    inp.write_bytes(orig + b"x")
    r2, env2 = _list(root)
    assert r2.returncode == 0
    c2 = env2["result"]["counts"]
    assert c2 == {"receipts": 1, "valid": 0, "invalid": 0, "stale": 1}
    assert env2["result"]["receipts"][0]["state"] == "stale" and env2["result"]["receipts"][0]["valid"] is False
    inp.write_bytes(orig)
    badp = root / "build-receipt/receipts/bad.json"
    badp.write_bytes(b"{oops")
    r3, env3 = _list(root)
    assert r3.returncode == 0 and env3["result"]["counts"] == {"receipts": 2, "valid": 1, "invalid": 1, "stale": 0}
    badrow = [x for x in env3["result"]["receipts"] if x["receipt_path"].endswith("bad.json")][0]
    assert badrow["state"] == "invalid" and badrow["id"] is None and badrow["issues"][0]["code"] == "receipt_unparseable"
    badp.unlink()

    empty = tmp_path / "empty_root"
    r4, env4 = _list(empty)
    assert r4.returncode == 0, (r4.stdout, r4.stderr)
    assert env4["result"]["counts"] == {"receipts": 0, "valid": 0, "invalid": 0, "stale": 0}
    assert env4["result"]["receipts"] == []
    assert not empty.exists() or _tree(empty) == {}
    r5, env5 = _verify(empty)
    assert r5.returncode == 0 and env5["result"]["verified"] is True
    assert env5["result"]["counts"]["receipts"] == 0 and env5["result"]["items"] == []
    assert not empty.exists() or _tree(empty) == {}

    shutil.rmtree(root / "build-receipt/records")
    r6, env6 = _verify(root, _receipt_path(root))
    assert r6.returncode == 0 and env6["result"]["verified"] is True
    r7, env7 = _generate(root, "--out", str(tmp_path / "nope.json"))
    assert r7.returncode == 2 and _err_code(env7) == "NF-BRC-002"

    ra = _root(tmp_path, "det_a")
    rb = _root(tmp_path, "det_b")
    for x in (ra, rb):
        shutil.rmtree(x / "build-receipt/receipts")
    oa, ob = tmp_path / "a.json", tmp_path / "b.json"
    g1, ge1 = _generate(ra, "--out", str(oa))
    g2, ge2 = _generate(rb, "--out", str(ob))
    assert g1.returncode == 0 and g2.returncode == 0
    assert ge1["result"]["id"] == ge2["result"]["id"] == RID
    assert ge1["result"]["receipt_digest"] == ge2["result"]["receipt_digest"] == EX["receipt"]["receipt_digest"]
    assert oa.read_bytes() == ob.read_bytes() == (ROOT_FX / RECEIPT_REL).read_bytes()

    t0 = time.perf_counter()
    gp, _ = _generate(ra, "--out", str(tmp_path / "perf.json"))
    t1 = time.perf_counter()
    assert gp.returncode == 0, t1 - t0
    perf_results.append(perf_gate.check_samples("v7_43_e2e.t1_minus_t0.max", budget_ms=10000.0, metric="max", samples_ms=[(t1 - t0) * 1000.0], environment=_perf_env))
    vp, _ = _run("build-receipt", "verify", "--receipt", str(tmp_path / "perf.json"), "--root", str(ra))
    t2 = time.perf_counter()
    assert vp.returncode == 0, t2 - t1
    perf_results.append(perf_gate.check_samples("v7_43_e2e.t2_minus_t1.max", budget_ms=10000.0, metric="max", samples_ms=[(t2 - t1) * 1000.0], environment=_perf_env))
    rp, _ = _run("build-receipt", "render", str(tmp_path / "perf.json"), "--root", str(ra))
    t3 = time.perf_counter()
    assert rp.returncode == 0, t3 - t2
    perf_results.append(perf_gate.check_samples("v7_43_e2e.t3_minus_t2.max", budget_ms=10000.0, metric="max", samples_ms=[(t3 - t2) * 1000.0], environment=_perf_env))

    rr = run_cli("--json", "build-receipt", "--root", str(ra), "list")
    assert rr.returncode == 0 and "\n" not in rr.stdout.strip() and rr.json()["result"]["counts"]["receipts"] == 0

    src = (REPO / "app" / "cli" / "nf_app" / "build_receipt.py").read_text(encoding="utf-8")
    for bad_mod in ("subprocess", "requests", "urllib", "socket", "httpx", "core.call"):
        assert bad_mod not in src, bad_mod
    assert "from .canonical import" in src and "jsonschema" in src
    cmdsrc = (REPO / "app" / "cli" / "nf_app" / "commands" / "build_receipt_cmd.py").read_text(encoding="utf-8")
    for bad_mod in ("subprocess", "requests", "urllib", "socket", "httpx"):
        assert ("import " + bad_mod) not in cmdsrc and ("from " + bad_mod) not in cmdsrc
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_regression_hygiene_docs_and_no_temp_leaks():
    for cmd, words in [("multiform-export", ["run", "show", "verify"]),
                       ("form-a11y", ["check", "show", "verify", "fix-preview", "fix-apply"]),
                       ("multiform", ["build", "show", "verify"]),
                       ("delivery-spec", ["generate", "outputs", "verify"]),
                       ("run-replay", ["replay", "verify"]),
                       ("live-lint", ["check", "verify"]),
                       ("order", ["new", "show", "list", "check", "release", "revise", "close", "archive", "run", "verify-receipt"])]:
        r = run_cli(cmd, "--help")
        assert r.returncode == 0, (cmd, r.stderr)
        for word in words:
            assert word in r.stdout, (cmd, word)
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "build-receipt" in root_help.stdout and "form-a11y" in root_help.stdout

    git = shutil.which("git")
    if git:
        paths = ["app/cli/nf_app/form_a11y.py", "app/cli/nf_app/commands/form_a11y_cmd.py",
                 "app/cli/nf_app/multiform_export.py", "app/cli/nf_app/delivery_receipt.py",
                 "app/cli/nf_app/delivery_spec.py", "app/cli/nf_app/run_replay.py",
                 "app/cli/nf_app/commands/order_cmd.py", "app/cli/nf_app/canonical.py", "app/cli/nf_app/errors.py",
                 "app/cli/nf_app/paths.py"]
        p = subprocess.run([git, "-C", str(REPO), "diff", "--name-only", "--", *paths],
                           capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0 and p.stdout.strip() == "", p.stdout

    files = [
        REPO / "app/cli/nf_app/build_receipt.py",
        REPO / "app/cli/nf_app/commands/build_receipt_cmd.py",
        REPO / "app/cli/nf_app/cli.py",
        REPO / "app/schema/error_codes.json",
        REPO / "app/docs/CLI.md",
        REPO / "app/tests/test_v7_43_e2e.py",
        PLAN_DOC,
    ]
    files += sorted(SCHEMA_ROOT.glob("*.json")) + sorted(p for p in FX.rglob("*") if p.is_file())
    for f in files:
        data = f.read_bytes()
        assert data, f
        assert not data.startswith(b"\xef\xbb\xbf"), f
        assert b"\r" not in data, f
        data.decode("utf-8")
        if f.suffix == ".json":
            json.loads(data.decode("utf-8"))
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 9
    assert len([p for p in ROOT_FX.rglob("*") if p.is_file()]) == 10

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 105.") == 1 and "nf build-receipt" in doc
    assert "NF-BRC-004" in doc and "nf order verify-receipt" in doc and "MCP/Studio 如实未做" in doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_43_e2e" in plan and "task-111" in plan

    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in ec["codes"]]
    assert len(codes) == len(set(codes))
    for code in ("NF-BRC-001", "NF-BRC-002", "NF-BRC-003", "NF-BRC-004", "NF-BRC-005",
                 "NF-FAA-006", "NF-FAA-003", "NF-ORD-001"):
        assert code in codes, code

    for base in (REPO / "app" / "cli" / "nf_app", REPO / "app" / "tests", FX, SCHEMA_ROOT):
        bad = [p.name for p in base.iterdir() if ".tmp-" in p.name or p.name.startswith("undefined") or p.name == "temp"]
        assert not bad, (base, bad)
    for p in sorted((REPO / "app" / "tests").glob("*v7_43*")):
        assert p.name == "test_v7_43_e2e.py"
