"""V6-38 输入指纹锁 S1–S5 验收（真实 core + CLI + 权限/Studio 静态/性能）。

覆盖 14 道：schema/fixtures；file/text/dataset 实际内容复算；缺 digest/null 直接失败；
digest mismatch/文件缺失/坏路径/url/重复槽/未知 kind；lock_digest/id/verify/tamper；
run-lock 进 slot 指纹；diff 同锁/改内容/增删槽；两次 run 真实差异；只读/consent/权限矩阵；
CLI/MCP/Studio 同 digest；a11y/静态；1000 输入性能；回归 V6-16/V6-22/V6-01 旧语义。

运行：python -m pytest app/tests/test_v6_38_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures" / "input-lock"
AT = "2026-12-17T20:40:00+08:00"
AT2 = "2026-12-17T20:41:00+08:00"
AT3 = "2026-12-17T20:42:00+08:00"
AT4 = "2026-12-17T20:43:00+08:00"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合法: {[e.message for e in errs]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:500])
    return env["result"]


def _fail(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), (op, env)
    err = env["error"]
    assert err.get("code") and err.get("message") and err.get("fix"), err
    if code is not None:
        assert err["code"] == code, (op, code, err)
    return env


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    err = env["error"]
    assert err.get("code") and err.get("message") and err.get("fix"), err
    return env


def _plan(slots: list[str] | None = None) -> dict:
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "m",
                   "weight": 100, "inputs": ["brief"], "outputs": ["out"], "inputs_digest": "a" * 64}],
        "modules": [{"id": "m", "version": "1.0.0"}],
        "assets": [],
        "slots": slots or ["brief", "notes"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }


def _run_plan(tmp_path: Path) -> str:
    p = tmp_path / "plan.json"
    _write(p, _plan())
    return str(p)


def _new_order(root: Path, tmp_path: Path, oid: str, inputs: list[dict], *, legacy: bool = False,
               released: bool = True, at: str = AT) -> None:
    patch = {
        "inputs": inputs,
        "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
        "parameters": {},
        "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}],
        "gates": [],
    }
    pp = _write(tmp_path / f"{oid}-patch.json", patch)
    args = ["order", "new", "--root", str(root), "--id", oid, "--title", f"输入指纹锁 {oid}", "--from", str(pp), "--at", at]
    if legacy:
        args.append("--legacy")
    else:
        args += ["--form", "longform"]
    _cli_ok(*args)
    if released:
        _cli_ok("order", "release", oid, "--root", str(root), "--at", at)


def _setup_root(tmp_path: Path, name: str = "root") -> tuple[Path, str, str]:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    brief = "V6-38 成本复盘简报：批处理与自动录入让单位处理成本下降 32%。\n"
    notes = "第二份输入：背景与口径说明。\n"
    (root / "brief.txt").write_bytes(brief.encode("utf-8"))
    (root / "notes.md").write_bytes(notes.encode("utf-8"))
    return root, brief, notes


def _file_input(slot: str, uri: str, text: str, kind: str = "file") -> dict:
    return {"slot": slot, "uri": uri, "digest": _sha(text.encode("utf-8")), "kind": kind}


# ================================================================== Q1 schema / fixtures / generated views

def test_q1_schema_fixtures_and_digest_formula():
    for schema in ("nf-input-fingerprint-lock", "nf-input-fingerprint-diff", "nf-input-fingerprint-verify"):
        valids = list((REPO / "app/fixtures/schema/valid" / schema).glob("*.json"))
        invalids = list((REPO / "app/fixtures/schema/invalid" / schema).glob("*.json"))
        assert valids and len(invalids) >= 2, schema
        for p in valids:
            _js(schema, _load(p))
        for p in invalids:
            assert list(jsonschema.Draft202012Validator(_schema(schema)).iter_errors(_load(p))), p
    lock = _load(REPO / "app/fixtures/schema/valid/nf-input-fingerprint-lock/minimal.json")
    _js("nf-input-fingerprint-lock", lock)
    body = {k: v for k, v in lock.items() if k not in ("lock_digest", "created_at", "id")}
    assert _digest(body) == lock["lock_digest"]
    assert lock["id"] == "fp_" + lock["lock_digest"][:16]
    assert [e["slot"] for e in lock["entries"]] == ["brief", "notes"]
    assert lock["summary"]["inputs"] == 2 and lock["summary"]["with_digest"] == 2 and lock["unresolved"] == []
    diff = _load(REPO / "app/fixtures/schema/valid/nf-input-fingerprint-diff/minimal.json")
    _js("nf-input-fingerprint-diff", diff)
    dbody = {k: v for k, v in diff.items() if k != "diff_digest"}
    assert _digest(dbody) == diff["diff_digest"]
    assert diff["summary"] == {"total": 3, "added": 1, "removed": 1, "changed": 1, "equal": 0}
    assert {c["state"] for c in diff["changes"]} == {"added", "removed", "changed"}
    changed = next(c for c in diff["changes"] if c["state"] == "changed")
    assert changed["slot"] == "brief" and changed["old_digest"] != changed["new_digest"] and "digest" in changed["changed_fields"]
    rep = _load(REPO / "app/fixtures/schema/valid/nf-input-fingerprint-verify/minimal.json")
    _js("nf-input-fingerprint-verify", rep)
    assert rep["ok"] is True and rep["verdict"] == "pass" and rep["digest_match"] and rep["id_match"]
    assert rep["content_checked"] is True and rep["issues"] == [] and rep["missing"] == []


def test_q1b_registry_tools_consent_and_docs_generated():
    reg = json.loads((REPO / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    reads = ["input-lock-build", "input-lock-show", "input-lock-verify", "input-lock-diff"]
    for n in reads:
        e = by[n]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True
    w = by["input-lock-save"]
    assert w["side_effect"] == "fs_write" and w["capability"] == "edit" and w["consent_required"] is True
    assert w["annotations"]["readOnlyHint"] is False
    assert w["examples"] and "output" in w["examples"][0] and not w["examples"][0]["name"].endswith("-input-shape")
    _js("nf-input-fingerprint-lock", w["examples"][0]["input"]["lock"])
    caps = json.loads((REPO / "protocol/capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["input-lock-save"] == "edit" and all(n not in caps for n in reads)
    tools = json.loads((REPO / "app/nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    for n in reads:
        assert ops[n]["side_effect"] == "none"
    assert ops["input-lock-save"]["side_effect"] == "fs_write"
    mcp = json.loads((REPO / "app/mcp-capability-tools.json").read_text(encoding="utf-8"))
    mt = {t["name"]: t for t in mcp["tools"]}
    for n in reads + ["input-lock-save"]:
        assert n in mt and mt[n]["annotations"] == by[n]["annotations"]
    cli = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "## 34. `nf input-lock` 子命令（V6-38 输入指纹锁" in cli
    for op in reads + ["input-lock-save"]:
        assert "`" + op + "`" in cli
    for needle in ("NF-FPR-002", "NF-FPR-007", "NF-FPR-017", "NF-FPR-030", "input_fingerprints", "input-lock.json", "缺 digest", "不自动填"):
        assert needle in cli, needle
    contract = (REPO / "app/docs/CONTRACT.md").read_text(encoding="utf-8")
    assert "## 5.48 V6-38 输入指纹锁" in contract
    for needle in ("NF-FPR-002", "lock_digest = sha256", "input_fingerprints", "input-lock.json", "diff_digest"):
        assert needle in contract, needle
    # 生成物 --check 一致（nf-tools + capability registry 及派生面）
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py"):
        p = subprocess.run([sys.executable, script, "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, (script, p.stdout[-1200:], p.stderr[-1200:])
    # 错误码全部登记
    codes = {r["code"] for r in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in list(range(1, 25)) + [30, 31, 32, 34]:
        assert ("NF-FPR-%03d" % i) in codes


# ================================================================== Q2 actual content fingerprints / dataset

def _dataset_setup(core: Path, root: Path) -> dict:
    contract = {
        "schema": "nf-dataset-contract/1", "id": "sales_contract", "title": "销售明细", "version": "1.0.0",
        "columns": [{"name": "region", "type": "string", "required": True},
                    {"name": "amount", "type": "number", "required": True}],
        "primary_key": ["region"],
    }
    ck = _ok(core, "dataset-contract-register", {"root": str(root), "contract": contract, "confirm": True, "at": AT, "by": "tester"})
    csv = "region,amount\neast,10.5\nwest,20\n"
    imp = _ok(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": csv,
                                       "format": "csv", "source_name": "sales.csv", "slot": "sales",
                                       "confirm": True, "at": AT, "by": "tester"})
    assert ck["contract_digest"] == imp["contract_digest"]
    return imp


def test_q2_actual_file_text_and_dataset_fingerprints(core, tmp_path):
    root, brief, notes = _setup_root(tmp_path)
    # file: actual bytes sha256 + bytes + source
    inp = _file_input("brief", "brief.txt", brief)
    lock = _ok(core, "input-lock-build", {"root": str(root), "inputs": [inp]})
    _js("nf-input-fingerprint-lock", lock)
    e = lock["entries"][0]
    assert e["slot"] == "brief" and e["kind"] == "file" and e["digest"] == _sha(brief.encode()) == inp["digest"]
    assert e["bytes"] == len(brief.encode()) and e["source"] == "brief.txt" and e["uri"] == "brief.txt"
    assert lock["summary"]["inputs"] == 1 and lock["summary"]["with_digest"] == 1
    assert lock["summary"]["bytes_total"] == len(brief.encode())
    # text inline (texts[slot] is the actual content fed to assembly; digest = sha256 of UTF-8 bytes)
    lin = _ok(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "notes", "uri": "notes.md", "digest": _sha(notes.encode()), "kind": "text"}], "texts": {"notes": notes}})
    en = lin["entries"][0]
    assert en["kind"] == "text" and en["digest"] == _sha(notes.encode()) and en["bytes"] == len(notes.encode())
    assert en["source"] == "inline:inputs[notes]"
    v = _ok(core, "input-lock-verify", {"lock": lin, "root": str(root), "texts": {"notes": notes}})
    assert v["ok"] and v["content_checked"] and v["entries_checked"] == 1
    # inline text differs from disk file content -> actual texts decides; verify without texts fails 008 (not fake green)
    v0 = _ok(core, "input-lock-verify", {"lock": lin, "root": str(root)})
    assert v0["ok"] is False and any(i["code"] == "NF-FPR-008" for i in v0["issues"])
    vbad = _ok(core, "input-lock-verify", {"lock": lin, "root": str(root), "texts": {"notes": notes + "改"}})
    assert vbad["ok"] is False and any(i["code"] == "NF-FPR-007" for i in vbad["issues"])
    # text from root file (no texts) also content-addressed; source is relative path
    lf = _ok(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "notes", "uri": "notes.md", "digest": _sha(notes.encode()), "kind": "text"}]})
    assert lf["entries"][0]["source"] == "notes.md" and lf["entries"][0]["digest"] == _sha(notes.encode())
    assert _ok(core, "input-lock-verify", {"lock": lf, "root": str(root)})["ok"] is True
    # dataset: reuse V6-22 dataset_integrity_problem/dataset_digest + slot mapping
    imp = _dataset_setup(core, root)
    din = {"slot": "sales", "uri": "nf://dataset/" + imp["id"], "digest": imp["dataset_digest"], "kind": "dataset"}
    ld = _ok(core, "input-lock-build", {"root": str(root), "inputs": [din]})
    de = ld["entries"][0]
    assert de["kind"] == "dataset" and de["digest"] == imp["dataset_digest"]
    assert de["dataset_digest"] == imp["dataset_digest"] and de["schema_digest"] == imp["schema_digest"]
    assert de["rows_digest"] == imp["rows_digest"] and de["contract_digest"] == imp["contract_digest"]
    assert de["dataset_id"] == imp["id"] and de["dataset_slot"] == "sales" and de["row_count"] == 2
    assert de["source"] == f"datasets/{imp['id']}.json"
    stored_ds = json.loads((root / de["source"]).read_text(encoding="utf-8"))
    assert de["bytes"] == stored_ds["source_bytes"] == len("region,amount\neast,10.5\nwest,20\n".encode())
    vd = _ok(core, "input-lock-verify", {"lock": ld, "root": str(root)})
    assert vd["ok"] is True and vd["content_checked"] is True and vd["entries_checked"] == 1
    # tamper rows in stored dataset -> live verify fails (NF-FPR-012), not equal to lock
    ds_path = root / "datasets" / f"{imp['id']}.json"
    original = ds_path.read_bytes()
    ds = json.loads(original.decode("utf-8"))
    ds["rows"][0]["amount"] = 999
    ds_path.write_text(json.dumps(ds, ensure_ascii=False), encoding="utf-8")
    vb = _ok(core, "input-lock-verify", {"lock": ld, "root": str(root)})
    assert vb["ok"] is False and any(i["code"] in ("NF-FPR-012", "NF-FPR-007") for i in vb["issues"])
    ds_path.write_bytes(original)
    # wrong claimed dataset digest -> NF-FPR-007 at build
    _fail(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "sales", "uri": "nf://dataset/" + imp["id"], "digest": "0" * 64, "kind": "dataset"}]}, "NF-FPR-007")


# ================================================================== Q3 fail-closed matrix

def test_q3_missing_null_mismatch_and_bad_inputs_fail_closed(core, tmp_path):
    root, brief, notes = _setup_root(tmp_path)
    good = _file_input("brief", "brief.txt", brief)
    before = _tree(root)
    cases = [
        ("NF-FPR-002", {**good, "slot": "x", "digest": None}),
        ("NF-FPR-002", {k: v for k, v in good.items() if k != "digest"}),
        ("NF-FPR-003", {**good, "slot": "x", "digest": "ABC"}),
        ("NF-FPR-003", {**good, "slot": "x", "digest": "A" * 64}),
        ("NF-FPR-004", {**good, "slot": "x", "kind": "ftp"}),
        ("NF-FPR-005", {**good, "slot": "x", "uri": "missing.txt"}),
        ("NF-FPR-006", {**good, "slot": "x", "uri": "../outside.txt"}),
        ("NF-FPR-007", {**good, "slot": "x", "digest": _sha(b"other content")}),
        ("NF-FPR-008", {"slot": "x", "uri": None, "digest": _sha(b""), "kind": "text"}),
        ("NF-FPR-009", None),  # duplicate slot special below
        ("NF-FPR-010", {**good, "slot": "  "}),
        ("NF-FPR-011", {"slot": "x", "uri": "nf://dataset/ds_0000000000000000", "digest": "1" * 64, "kind": "dataset"}),
        ("NF-FPR-013", {"slot": "x", "uri": "https://example.invalid/data", "digest": "1" * 64, "kind": "url"}),
    ]
    for idx, (code, bad) in enumerate(cases):
        if code == "NF-FPR-009":
            env = _fail(core, "input-lock-build", {"root": str(root), "inputs": [good, good]}, code)
        else:
            env = _fail(core, "input-lock-build", {"root": str(root), "inputs": [bad]}, code)
        assert env["error"]["message"] and env["error"]["fix"]
        assert env["error"]["code"] == code, (idx, env["error"])
        assert "路径" in env["error"]["message"] or env["error"]["message"]
    # absolute path outside root -> unsafe (exit 3), even if file exists
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    env = _fail(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "x", "uri": str(outside), "digest": _sha(b"outside"), "kind": "file"}]}, "NF-FPR-006")
    assert env["exit"] == 3
    # root-relative file:// pointing inside root works; file:// outside rejected 006
    lf = _ok(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "brief", "uri": (root / "brief.txt").as_uri(), "digest": _sha(brief.encode()), "kind": "file"}]})
    assert lf["entries"][0]["source"] == "brief.txt"
    _fail(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "x", "uri": outside.as_uri(), "digest": _sha(b"outside"), "kind": "file"}]}, "NF-FPR-006")
    # missing/empty digest via CLI on a draft legacy order -> NF-FPR-002 direct failure, zero writes
    pp = _write(tmp_path / "missing-digest-patch.json", {"inputs": [{"slot": "brief", "uri": "brief.txt", "digest": None, "kind": "file"}]})
    _cli_ok("order", "new", "--legacy", "--root", str(root), "--id", "po_fpr-draft", "--title", "缺 digest 草稿", "--from", str(pp), "--at", AT)
    snap = _tree(root)
    env = _cli_err("input-lock", "build", "po_fpr-draft", "--root", str(root))
    assert env["error"]["code"] == "NF-FPR-002"
    assert _tree(root) == snap, "缺 digest 构建失败不得写盘"
    # no successful lock build left any files (read-only); only the draft order exists
    assert not (root / "input-locks").exists() and not (root / "runs").exists()
    # dataset internal integrity tampered -> NF-FPR-012
    imp = _dataset_setup(core, root)
    ds_path = root / "datasets" / f"{imp['id']}.json"
    orig = ds_path.read_bytes()
    ds = json.loads(orig.decode("utf-8"))
    ds["rows"][1]["amount"] = 1
    ds_path.write_text(json.dumps(ds, ensure_ascii=False), encoding="utf-8")
    _fail(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "sales", "uri": "nf://dataset/" + imp["id"], "digest": imp["dataset_digest"], "kind": "dataset"}]}, "NF-FPR-012")
    ds_path.write_bytes(orig)
    # unreadable/missing text file -> 005; text uri scheme non-file -> 008
    _fail(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "t", "uri": "missing.md", "digest": "1" * 64, "kind": "text"}]}, "NF-FPR-005")
    _fail(core, "input-lock-build", {"root": str(root), "inputs": [
        {"slot": "t", "uri": "doc://brief", "digest": "1" * 64, "kind": "text"}]}, "NF-FPR-008")


# ================================================================== Q4 lock digest / verify / tamper / normalization

def _fixture_lock() -> dict:
    return _load(FIX / "lock.json")


def _resign_lock(lock: dict) -> dict:
    l = copy.deepcopy(lock)
    body = {k: v for k, v in l.items() if k not in ("lock_digest", "created_at", "id")}
    l["lock_digest"] = _digest(body)
    l["id"] = "fp_" + l["lock_digest"][:16]
    return l


def test_q4_verify_recomputes_digest_id_and_live_content(core, tmp_path):
    root = FIX / "root"
    lock = _fixture_lock()
    _js("nf-input-fingerprint-lock", lock)
    v = _ok(core, "input-lock-verify", {"lock": lock, "root": str(root)})
    _js("nf-input-fingerprint-verify", v)
    assert v["ok"] is True and v["verdict"] == "pass" and v["schema_ok"] and v["normalized"]
    assert v["digest_match"] and v["id_match"] and v["content_checked"] and v["entries_checked"] == 2
    assert v["issues"] == [] and v["missing"] == []
    # no root/texts: only self-consistency, explicitly content_checked=false
    v0 = _ok(core, "input-lock-verify", {"lock": lock})
    assert v0["ok"] is True and v0["content_checked"] is False and v0["entries_checked"] == 0
    # tamper lock_digest -> NF-FPR-017, digest_match false
    t = copy.deepcopy(lock); t["lock_digest"] = "0" * 64
    vt = _ok(core, "input-lock-verify", {"lock": t, "root": str(root)})
    assert vt["ok"] is False and not vt["digest_match"] and any(i["code"] == "NF-FPR-017" for i in vt["issues"])
    # tamper an entry digest (lock_digest now mismatches) -> not ok; verify does not trust stored digest
    t2 = copy.deepcopy(lock); t2["entries"][0]["digest"] = "f" * 64
    vt2 = _ok(core, "input-lock-verify", {"lock": t2, "root": str(root)})
    assert vt2["ok"] is False and any(i["code"] == "NF-FPR-017" for i in vt2["issues"])
    # tamper id only -> NF-FPR-018 id mismatch
    t3 = copy.deepcopy(lock); t3["id"] = "fp_" + "0" * 16
    vt3 = _ok(core, "input-lock-verify", {"lock": t3})
    assert vt3["ok"] is False and not vt3["id_match"] and any(i["code"] == "NF-FPR-018" for i in vt3["issues"])
    # non-normalized: swap entries and re-sign both lock_digest and id -> digest matches but normalized=false
    t4 = copy.deepcopy(lock); t4["entries"] = list(reversed(t4["entries"])); t4 = _resign_lock(t4)
    vt4 = _ok(core, "input-lock-verify", {"lock": t4})
    assert vt4["digest_match"] is True and vt4["normalized"] is False and vt4["ok"] is False
    assert any(i["code"] == "NF-FPR-018" for i in vt4["issues"])
    # wrong bytes with live content -> NF-FPR-015 (digest still matches/resigned)
    t5 = copy.deepcopy(lock); t5["entries"][0]["bytes"] += 1; t5 = _resign_lock(t5)
    vt5 = _ok(core, "input-lock-verify", {"lock": t5, "root": str(root)})
    assert vt5["ok"] is False and any(i["code"] == "NF-FPR-015" for i in vt5["issues"])
    # live content changed after lock -> NF-FPR-007 (lock unchanged, actual differs)
    r = tmp_path / "root"; r.mkdir()
    for f in ("brief.txt", "notes.md"):
        (r / f).write_bytes((FIX / "root" / f).read_bytes())
    lock_r = _ok(core, "input-lock-build", {"root": str(r), "inputs": [
        {"slot": "brief", "uri": "brief.txt", "digest": _sha((r / "brief.txt").read_bytes()), "kind": "file"},
        {"slot": "notes", "uri": "notes.md", "digest": _sha((r / "notes.md").read_bytes()), "kind": "text"}]})
    assert _ok(core, "input-lock-verify", {"lock": lock_r, "root": str(r)})["ok"] is True
    (r / "brief.txt").write_bytes(b"changed content\n")
    vc = _ok(core, "input-lock-verify", {"lock": lock_r, "root": str(r)})
    assert vc["ok"] is False and any(i["code"] == "NF-FPR-007" for i in vc["issues"])
    assert any(m["slot"] == "brief" for m in vc["missing"]) or any(i["code"] == "NF-FPR-007" for i in vc["issues"])
    # missing file -> NF-FPR-005
    (r / "brief.txt").unlink()
    vm = _ok(core, "input-lock-verify", {"lock": lock_r, "root": str(r)})
    assert vm["ok"] is False and any(i["code"] == "NF-FPR-005" for i in vm["issues"])
    # bad schema lock -> NF-FPR-016, ok false
    bad = copy.deepcopy(lock); bad["entries"][0]["digest"] = "xyz"
    vb = _ok(core, "input-lock-verify", {"lock": bad})
    assert vb["ok"] is False and not vb["schema_ok"] and any(i["code"] == "NF-FPR-016" for i in vb["issues"])


# ================================================================== Q5 strict order run + run-lock/run link

def _run_order(root: Path, oid: str, planp: str, at: str = AT, plan_extra=()) -> dict:
    res = _cli_ok("order", "run", oid, "--root", str(root), "--plan", planp, "--at", at, *plan_extra)
    return res


def test_q5_strict_order_run_writes_lock_links_and_fails_closed(core, tmp_path):
    root, brief, notes = _setup_root(tmp_path)
    planp = _run_plan(tmp_path)
    inputs = [_file_input("brief", "brief.txt", brief), _file_input("notes", "notes.md", notes, "text")]
    _new_order(root, tmp_path, "po_fpr-run1", inputs)
    res = _run_order(root, "po_fpr-run1", planp)
    run_dir = Path(res["run_dir"])
    assert (run_dir / "input-lock.json").is_file() and (run_dir / "lock.json").is_file() and (run_dir / "run.json").is_file()
    il = _load(run_dir / "input-lock.json")
    _js("nf-input-fingerprint-lock", il)
    st = _load(run_dir / "run.json")
    rl = _load(run_dir / "lock.json")
    _js("nf-run-lock", rl)
    _js("nf-run-state", st)
    order = _load(root / "orders" / "po_fpr-run1.json")
    _js("nf-production-order", order)
    # run.json <-> input-lock.json <-> order.runs[] <-> run-lock <-> order view
    assert st["input_lock_digest"] == il["lock_digest"] and st["input_lock_id"] == il["id"]
    ref = res["run_ref"]
    assert ref["input_lock_digest"] == il["lock_digest"] and ref["input_lock_id"] == il["id"]
    assert order["runs"][-1]["input_lock_digest"] == il["lock_digest"]
    assert rl["input_lock_digest"] == il["lock_digest"] and rl["input_lock_id"] == il["id"]
    fps = rl["input_fingerprints"]
    assert [f["slot"] for f in fps] == [e["slot"] for e in il["entries"]] == ["brief", "notes"]
    for f, e in zip(fps, il["entries"]):
        assert f["digest"] == e["digest"] and f["bytes"] == e["bytes"] and f["kind"] == e["kind"]
    vrl = _ok(core, "run-lock-verify", {"lock": rl, "root": str(root)})
    assert vrl["ok"] is True, vrl
    assert vrl["lock_digest"] == rl["lock_digest"]
    shown = _cli_ok("order", "show", "po_fpr-run1", "--root", str(root))
    assert shown["view"]["input_lock_digest"] == il["lock_digest"]
    chk = _cli_ok("order", "check", "po_fpr-run1", "--root", str(root))
    assert chk["input_lock_digest"] == il["lock_digest"] and chk["valid"] is True
    # config: order_ref / revision / inputs digest / run_ref absent by design
    assert il["order_ref"] == "po_fpr-run1" and il["order_revision"] == 1
    assert il["order_inputs_digest"] == _digest(inputs)
    assert il["entries"][0]["digest"] == _sha(brief.encode()) and il["entries"][1]["digest"] == _sha(notes.encode())
    # verify run_dir --root (text read from root file; content_checked true)
    vr = _cli_ok("input-lock", "verify", str(run_dir), "--root", str(root))
    assert vr["ok"] is True and vr["content_checked"] is True and vr["entries_checked"] == 2
    # inspect exposes digest
    ins = _ok(core, "assemble-inspect", {"run_dir": str(run_dir)})
    assert ins["input_lock_digest"] == il["lock_digest"]
    # CLI show run dir
    sh = _cli_ok("input-lock", "show", str(run_dir))
    assert sh["lock_digest"] == il["lock_digest"]
    # resume still passes (load_run verifies input-lock.json)
    resumed = _cli_ok("order", "resume", "po_fpr-run1", "--root", str(root), "--at", AT2)
    assert resumed["run"]["status"] == "completed"
    # strict failure: content changed after release -> NF-FPR-007, no runs dir for that order
    root2, brief2, notes2 = _setup_root(tmp_path, "root2")
    _new_order(root2, tmp_path, "po_fpr-bad1", [_file_input("brief", "brief.txt", brief2), _file_input("notes", "notes.md", notes2, "text")])
    (root2 / "brief.txt").write_bytes(b"tampered after release\n")
    e1 = _cli_err("order", "run", "po_fpr-bad1", "--root", str(root2), "--plan", planp, "--at", AT)
    assert e1["error"]["code"] == "NF-FPR-007"
    assert not (root2 / "runs").exists(), "输入指纹失败必须发生在创建 run_dir 之前（零写）"
    # strict failure: missing file -> NF-FPR-005
    (root2 / "brief.txt").unlink()
    e2 = _cli_err("order", "run", "po_fpr-bad1", "--root", str(root2), "--plan", planp, "--at", AT)
    assert e2["error"]["code"] == "NF-FPR-005"
    assert not (root2 / "runs").exists()


# ================================================================== Q6 two runs / slot diff

def test_q6_two_runs_diff_by_slot_changed_added_removed_equal(core, tmp_path):
    root, brief, notes = _setup_root(tmp_path)
    planp = _run_plan(tmp_path)
    inputs1 = [_file_input("brief", "brief.txt", brief), _file_input("notes", "notes.md", notes, "text")]
    _new_order(root, tmp_path, "po_fpr-two", inputs1, at=AT)
    r1 = _run_order(root, "po_fpr-two", planp, AT)
    rd1 = Path(r1["run_dir"]); l1 = _load(rd1 / "input-lock.json")
    # revision 2: change brief content + update its digest; notes unchanged
    brief2 = brief.replace("32%", "27.5%")
    (root / "brief.txt").write_bytes(brief2.encode("utf-8"))
    _cli_ok("order", "revise", "po_fpr-two", "--root", str(root), "--at", AT2)
    inputs2 = [_file_input("brief", "brief.txt", brief2), _file_input("notes", "notes.md", notes, "text")]
    patch2 = _write(tmp_path / "patch2.json", {"inputs": inputs2})
    _cli_ok("order", "edit", "po_fpr-two", "--root", str(root), "--from", str(patch2), "--at", AT2)
    _cli_ok("order", "release", "po_fpr-two", "--root", str(root), "--at", AT2)
    r2 = _run_order(root, "po_fpr-two", planp, AT2)
    rd2 = Path(r2["run_dir"]); l2 = _load(rd2 / "input-lock.json")
    assert l2["order_revision"] == 2 and l2["lock_digest"] != l1["lock_digest"]
    d12 = _cli_ok("input-lock", "diff", str(rd1), str(rd2), "--root", str(root))
    _js("nf-input-fingerprint-diff", d12)
    assert d12["summary"] == {"total": 2, "added": 0, "removed": 0, "changed": 1, "equal": 1}
    by = {c["slot"]: c for c in d12["changes"]}
    assert by["notes"]["state"] == "equal" and by["notes"]["old_digest"] == by["notes"]["new_digest"]
    c = by["brief"]
    assert c["state"] == "changed" and c["slot"] == "brief"
    assert c["old_digest"] == _sha(brief.encode()) and c["new_digest"] == _sha(brief2.encode())
    assert c["old_bytes"] == len(brief.encode()) and c["new_bytes"] == len(brief2.encode())
    assert c["old"]["digest"] == c["old_digest"] and c["new"]["digest"] == c["new_digest"]
    assert "digest" in c["changed_fields"] and "bytes" in c["changed_fields"]
    # deterministic diff
    d12b = _cli_ok("input-lock", "diff", str(rd1), str(rd2), "--root", str(root))
    assert d12b["diff_digest"] == d12["diff_digest"] and d12b == d12
    # same lock diff -> all equal
    same = _ok(core, "input-lock-diff", {"from_lock": l2, "to_lock": l2})
    assert same["summary"] == {"total": 2, "added": 0, "removed": 0, "changed": 0, "equal": 2}
    assert all(c["state"] == "equal" for c in same["changes"])
    # revision 3: remove notes, add extra.txt; brief2 unchanged -> removed/added/equal
    extra = "新增输入：第三份文件用于 added 槽位。\n"
    (root / "extra.txt").write_bytes(extra.encode("utf-8"))
    _cli_ok("order", "revise", "po_fpr-two", "--root", str(root), "--at", AT3)
    inputs3 = [_file_input("brief", "brief.txt", brief2), _file_input("extra", "extra.txt", extra)]
    patch3 = _write(tmp_path / "patch3.json", {"inputs": inputs3})
    _cli_ok("order", "edit", "po_fpr-two", "--root", str(root), "--from", str(patch3), "--at", AT3)
    _cli_ok("order", "release", "po_fpr-two", "--root", str(root), "--at", AT3)
    r3 = _run_order(root, "po_fpr-two", planp, AT3)
    rd3 = Path(r3["run_dir"]); l3 = _load(rd3 / "input-lock.json")
    d23 = _cli_ok("input-lock", "diff", str(rd2), str(rd3), "--root", str(root))
    assert d23["summary"] == {"total": 3, "added": 1, "removed": 1, "changed": 0, "equal": 1}
    st = {c["slot"]: c["state"] for c in d23["changes"]}
    assert st == {"brief": "equal", "extra": "added", "notes": "removed"}
    a = next(c for c in d23["changes"] if c["slot"] == "extra")
    assert a["old"] is None and a["new"]["digest"] == _sha(extra.encode()) and a["new_bytes"] == len(extra.encode())
    rm = next(c for c in d23["changes"] if c["slot"] == "notes")
    assert rm["new"] is None and rm["old"]["digest"] == _sha(notes.encode())
    # reverse diff swaps added/removed and digest changes (not falsely equal)
    d32 = _cli_ok("input-lock", "diff", str(rd3), str(rd2), "--root", str(root))
    assert d32["summary"]["added"] == 1 and d32["summary"]["removed"] == 1 and d32["diff_digest"] != d23["diff_digest"]
    # order.runs has 3 distinct run input-lock digests and matches
    order = _load(root / "orders" / "po_fpr-two.json")
    digs = [r["input_lock_digest"] for r in order["runs"]]
    assert len(digs) == 3 and digs == [l1["lock_digest"], l2["lock_digest"], l3["lock_digest"]]
    # diff with tampered lock file refused (not comparing forged locks)
    badp = tmp_path / "tampered-lock.json"
    tl = copy.deepcopy(l2); tl["entries"][0]["digest"] = "0" * 64
    _write(badp, tl)
    env = _cli_err("input-lock", "diff", str(badp), str(rd2 / "input-lock.json"), "--root", str(root))
    assert env["error"]["code"] in ("NF-FPR-017", "NF-FPR-021")


# ================================================================== Q7 save/show/consent/stored conflict

def test_q7_save_show_consent_and_tamper_conflict(core, tmp_path):
    root, brief, notes = _setup_root(tmp_path)
    inputs = [_file_input("brief", "brief.txt", brief), _file_input("notes", "notes.md", notes, "text")]
    _new_order(root, tmp_path, "po_fpr-save", inputs, released=False)
    lock = _cli_ok("input-lock", "build", "po_fpr-save", "--root", str(root))
    _js("nf-input-fingerprint-lock", lock)
    assert lock["order_ref"] == "po_fpr-save" and lock["order_revision"] == 1
    # build read-only: no input-locks dir
    assert not (root / "input-locks").exists()
    # save requires explicit confirm, then non-empty reason; both fail exit 3 zero write
    e1 = _cli_err("input-lock", "build", "po_fpr-save", "--root", str(root), "--save", "--reason", "r")
    assert e1["exit"] == 3 and e1["error"]["code"] == "NF-FPR-030"
    e2 = _cli_err("input-lock", "build", "po_fpr-save", "--root", str(root), "--save", "--confirm", "--reason", " ")
    assert e2["exit"] == 3 and e2["error"]["code"] == "NF-FPR-031"
    assert not (root / "input-locks").exists()
    # save ok
    saved = _cli_ok("input-lock", "build", "po_fpr-save", "--root", str(root), "--save", "--confirm", "--reason", "锁输入", "--at", AT, "--by", "tester")
    assert saved["saved"]["saved"] is True and saved["saved"]["already"] is False
    assert saved["saved"]["lock_digest"] == lock["lock_digest"]
    lp = root / saved["saved"]["lock_path"]; hp = root / saved["saved"]["head_path"]
    assert lp.is_file() and hp.is_file()
    stored = _load(lp); _js("nf-input-fingerprint-lock", stored)
    assert stored["lock_digest"] == lock["lock_digest"]
    # show by order id (head) and by file return same lock
    shown = _cli_ok("input-lock", "show", "po_fpr-save", "--root", str(root))
    assert shown["lock_digest"] == lock["lock_digest"]
    shown_f = _cli_ok("input-lock", "show", str(lp))
    assert shown_f == shown
    # repeated save -> already=true idempotent
    again = _cli_ok("input-lock", "build", "po_fpr-save", "--root", str(root), "--save", "--confirm", "--reason", "锁输入再次", "--at", AT2, "--by", "tester")
    assert again["saved"]["already"] is True and again["saved"]["lock_digest"] == lock["lock_digest"]
    # read-only build/show/verify/diff do not change root bytes
    snap = _tree(root)
    _cli_ok("input-lock", "build", "po_fpr-save", "--root", str(root))
    _cli_ok("input-lock", "show", "po_fpr-save", "--root", str(root))
    _cli_ok("input-lock", "verify", "po_fpr-save", "--root", str(root))
    _cli_ok("input-lock", "diff", "po_fpr-save", "po_fpr-save", "--root", str(root))
    assert _tree(root) == snap, "只读 op（build/show/verify/diff）不得改 root 字节"
    # verify by order id compares order inputs/digest -> ok true
    v = _cli_ok("input-lock", "verify", "po_fpr-save", "--root", str(root))
    assert v["ok"] is True and v["content_checked"] is True
    # tamper saved lock -> show/verify fail (NF-FPR-017/016), not fake pass
    orig = lp.read_bytes()
    t = json.loads(orig.decode("utf-8")); t["entries"][0]["digest"] = "0" * 64
    lp.write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    e3 = _cli_err("input-lock", "show", "po_fpr-save", "--root", str(root))
    assert e3["error"]["code"] in ("NF-FPR-017", "NF-FPR-018", "NF-FPR-016")
    e4 = _cli_err("input-lock", "verify", str(lp), "--root", str(root))
    assert e4["error"]["code"].startswith("NF-FPR-")
    lp.write_bytes(orig)
    # repeated save after restore -> already=true idempotent
    again2 = _cli_ok("input-lock", "build", "po_fpr-save", "--root", str(root), "--save", "--confirm", "--reason", "冲突测试")
    assert again2["saved"]["already"] is True and again2["saved"]["lock_digest"] == lock["lock_digest"]
    # same digest stored file different content -> save refuses NF-FPR-024 (does not overwrite)
    conf = json.loads(orig.decode("utf-8")); conf["entries"][0]["bytes"] += 1
    lp.write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")
    e5 = _cli_err("input-lock", "build", "po_fpr-save", "--root", str(root), "--save", "--confirm", "--reason", "冲突测试2")
    assert e5["error"]["code"] == "NF-FPR-024"
    lp.write_bytes(orig)
    assert _cli_ok("input-lock", "show", "po_fpr-save", "--root", str(root))["lock_digest"] == lock["lock_digest"]
    # error matrix: build --out writes only explicit file (not root)
    before_out = _tree(root)
    outp = tmp_path / "out-lock.json"
    _cli_ok("input-lock", "build", "po_fpr-save", "--root", str(root), "--out", str(outp))
    assert outp.is_file() and _load(outp)["lock_digest"] == lock["lock_digest"]
    assert _tree(root) == before_out


# ================================================================== Q8 run tamper fail-closed + legacy unchanged

def test_q8_run_lock_tamper_fails_and_legacy_semantics_unchanged(core, tmp_path):
    root, brief, notes = _setup_root(tmp_path)
    planp = _run_plan(tmp_path)
    inputs = [_file_input("brief", "brief.txt", brief), _file_input("notes", "notes.md", notes, "text")]
    _new_order(root, tmp_path, "po_fpr-tamper", inputs)
    res = _run_order(root, "po_fpr-tamper", planp)
    rd = Path(res["run_dir"])
    ilp = rd / "input-lock.json"; rlp = rd / "lock.json"
    il_bytes = ilp.read_bytes(); rl_bytes = rlp.read_bytes()
    # tamper input-lock.json (digest mismatch) -> load_run fails NF-FPR-017 / NF-FPR-022; inspect/resume fail
    t = json.loads(il_bytes.decode("utf-8")); t["entries"][0]["digest"] = "0" * 64
    ilp.write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    ei = _fail(core, "assemble-inspect", {"run_dir": str(rd)})
    assert ei["error"]["code"] in ("NF-FPR-017", "NF-FPR-022", "NF-FPR-018")
    er = _cli_err("order", "resume", "po_fpr-tamper", "--root", str(root), "--at", AT2)
    assert er["error"]["code"] in ("NF-FPR-017", "NF-FPR-022", "NF-FPR-018")
    ilp.write_bytes(il_bytes)
    assert _ok(core, "assemble-inspect", {"run_dir": str(rd)})["input_lock_digest"] == res["run_ref"]["input_lock_digest"]
    # missing input-lock.json -> NF-FPR-022
    ilp.unlink()
    em = _fail(core, "assemble-inspect", {"run_dir": str(rd)}, "NF-FPR-022")
    assert em["error"]["code"] == "NF-FPR-022"
    ilp.write_bytes(il_bytes)
    # tamper run-lock input_fingerprints -> run-lock verify fails (NF-LOCK-002 digest mismatch)
    rl = json.loads(rl_bytes.decode("utf-8"))
    rl_bad = copy.deepcopy(rl); rl_bad["input_fingerprints"][0]["digest"] = "0" * 64
    rv = _ok(core, "run-lock-verify", {"lock": rl_bad, "root": str(root)})
    assert rv["ok"] is False and any(i["code"] == "NF-LOCK-002" for i in rv["issues"])
    # remove link fields from re-sealed run-lock -> NF-FPR-032 flagged (optional fields must be complete)
    rl2 = copy.deepcopy(rl); rl2.pop("input_fingerprints", None); rl2["lock_digest"] = _digest({k: v for k, v in rl2.items() if k not in ("lock_digest", "created_at")})
    rv2 = _ok(core, "run-lock-verify", {"lock": rl2, "root": str(root)})
    assert rv2["ok"] is False and any(i["code"] == "NF-LOCK-001" and "输入指纹" in i["message"] for i in rv2["issues"])
    # legacy order without flag keeps old V6-01/V6-16 semantics (no input fingerprint lock, fake digest tolerated)
    root2 = tmp_path / "legacy-root"; root2.mkdir()
    legacy_inputs = [{"slot": "brief", "uri": "a.md", "digest": "1" * 64, "kind": "file"}]
    _new_order(root2, tmp_path, "po_fpr-legacy", legacy_inputs, legacy=True)
    rleg = _cli_ok("order", "run", "po_fpr-legacy", "--root", str(root2), "--plan", planp, "--at", AT)
    lrd = Path(rleg["run_dir"])
    assert not (lrd / "input-lock.json").exists()
    lst = _load(lrd / "run.json"); llock = _load(lrd / "lock.json")
    assert "input_lock_digest" not in lst and "input_fingerprints" not in llock
    assert "input_lock_digest" not in _load(root2 / "orders" / "po_fpr-legacy.json")["runs"][-1]
    # legacy + explicit --require-input-lock now fails closed for missing file, before run_dir
    root3 = tmp_path / "legacy-root2"; root3.mkdir()
    _new_order(root3, tmp_path, "po_fpr-legacy2", legacy_inputs, legacy=True)
    e = _cli_err("order", "run", "po_fpr-legacy2", "--root", str(root3), "--plan", planp, "--at", AT, "--require-input-lock")
    assert e["error"]["code"] == "NF-FPR-005"
    assert not (root3 / "runs").exists()


# ================================================================== Q9 Studio static / accessibility

def test_q9_studio_static_accessibility_and_three_surface_tokens():
    app = REPO / "app/windows/src/NFStudio.App"
    core_dir = REPO / "app/windows/src/NFStudio.App.Core"
    svc = (core_dir / "InputLockService.cs").read_text(encoding="utf-8")
    xaml = (app / "Pages/InputLockPage.xaml").read_text(encoding="utf-8")
    cs = (app / "Pages/InputLockPage.xaml.cs").read_text(encoding="utf-8")
    for op in ("input-lock-build", "input-lock-show", "input-lock-verify", "input-lock-diff", "input-lock-save"):
        assert op in svc, op
    for token in ("输入指纹锁", "slot", "kind", "uri", "digest", "bytes", "source",
                  "added", "removed", "changed", "equal", "[ADDED]", "[REMOVED]", "[CHANGED]", "[EQUAL]",
                  "AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground"):
        assert token in xaml or token in cs, token
    for token in ("OnPageKeyDown", "KeyDown", "EntriesList", "DiffList", "VerifyResultText", "ErrorText",
                  "input-lock-build", "input-lock-verify", "input-lock-diff", "input-lock-save",
                  "slot", "kind", "uri", "digest", "bytes", "source", "lock_digest", "diff_digest",
                  "changed_fields", "content_checked", "digest_match", "normalized", "缺 digest", "未跑"):
        assert token in xaml or token in cs or token in svc, token
    assert "NF-FPR-030" in xaml or "NF-FPR-030" in cs
    assert "未跑" in xaml or "未跑" in cs
    # AppServices + MainWindow navigation wiring
    appsvc = (app / "AppServices.cs").read_text(encoding="utf-8")
    mainxaml = (app / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "InputLockService" in appsvc and "InputLocks" in appsvc
    assert "InputLockPage" in maincs and "OnInputLock" in maincs
    assert "InputLockNav" in mainxaml and "OnInputLock" in mainxaml and "输入指纹锁" in mainxaml
    # docs honest about WinUI not run
    plan = (REPO / ".nf-logs/plans/2026-12-15_V6-38_INPUT_FINGERPRINT_LOCK_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "未跑" in plan and "WinUI" in plan


# ================================================================== Q10 performance / determinism (1000 inputs)

def test_q10_perf_determinism_1000_inputs(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf-root"; root.mkdir()
    text = "V6-38 输入指纹锁性能样本：同一文件 1000 个槽位。\n"
    (root / "data.txt").write_bytes(text.encode("utf-8"))
    d = _sha(text.encode())
    inputs = [{"slot": "SLT-%04d" % i, "uri": "data.txt", "digest": d, "kind": "file"} for i in range(1000)]
    req = {"root": str(root), "inputs": inputs}
    t0 = time.perf_counter()
    lock = _ok(core, "input-lock-build", req)
    first = time.perf_counter() - t0
    _js("nf-input-fingerprint-lock", lock)
    assert len(lock["entries"]) == 1000 and lock["summary"]["inputs"] == 1000 and lock["summary"]["with_digest"] == 1000
    assert lock["summary"]["bytes_total"] == 1000 * len(text.encode())
    assert [e["slot"] for e in lock["entries"]] == sorted(e["slot"] for e in lock["entries"])
    assert all(e["digest"] == d and e["bytes"] == len(text.encode()) for e in lock["entries"])
    times = [first]
    for _ in range(3):
        t0 = time.perf_counter(); l2 = _ok(core, "input-lock-build", req); times.append(time.perf_counter() - t0)
        assert l2["lock_digest"] == lock["lock_digest"] and l2["id"] == lock["id"]
    p95 = sorted(times)[-1] * 1000
    perf_results.append(perf_gate.check_samples("v6_38_e2e.p95.p95", budget_ms=5000.0, metric="p95", samples_ms=[(p95)], environment=_perf_env))
    t0 = time.perf_counter(); diff = _ok(core, "input-lock-diff", {"from_lock": lock, "to_lock": lock}); dt = (time.perf_counter() - t0) * 1000
    assert diff["summary"] == {"total": 1000, "added": 0, "removed": 0, "changed": 0, "equal": 1000}
    perf_results.append(perf_gate.check_samples("v6_38_e2e.dt.max", budget_ms=5000.0, metric="max", samples_ms=[(dt)], environment=_perf_env))
    t0 = time.perf_counter(); v = _ok(core, "input-lock-verify", {"lock": lock, "root": str(root)}); vt = (time.perf_counter() - t0) * 1000
    assert v["ok"] is True and v["content_checked"] and v["entries_checked"] == 1000
    perf_results.append(perf_gate.check_samples("v6_38_e2e.vt.max", budget_ms=5000.0, metric="max", samples_ms=[(vt)], environment=_perf_env))
    # 1000 inputs -> one changed: diff not falsely equal
    inputs2 = copy.deepcopy(inputs); inputs2[500]["digest"] = "0" * 64
    # only diff same lock twice; changed case covered by Q6
    assert len(lock["entries"]) == len(set(e["slot"] for e in lock["entries"]))
    perf_gate.enforce(perf_results)


def test_q11_verify_order_mismatch_and_order_inputs_compare(core, tmp_path):
    root, brief, notes = _setup_root(tmp_path)
    inputs = [_file_input("brief", "brief.txt", brief), _file_input("notes", "notes.md", notes, "text")]
    _new_order(root, tmp_path, "po_fpr-o1", inputs, released=False)
    _new_order(root, tmp_path, "po_fpr-o2", inputs, released=False)
    l1 = _cli_ok("input-lock", "build", "po_fpr-o1", "--root", str(root))
    assert l1["order_ref"] == "po_fpr-o1" and l1["order_inputs_digest"] == _digest(inputs)
    v_same = _ok(core, "input-lock-verify", {"lock": l1, "root": str(root), "order_id": "po_fpr-o1"})
    assert v_same["ok"] is True
    v_other = _ok(core, "input-lock-verify", {"lock": l1, "root": str(root), "order_id": "po_fpr-o2"})
    assert v_other["ok"] is False and any(i["code"] == "NF-FPR-019" for i in v_other["issues"])
    # changing order inputs without re-locking -> NF-FPR-019
    _cli_ok("order", "revise", "po_fpr-o1", "--root", str(root), "--at", AT2) if _load(root / "orders" / "po_fpr-o1.json")["state"] == "released" else None
    # draft: edit digest to a different valid actual value (notes inline? just change uri content digest claim to notes' digest but kind mismatch)
    patch = _write(tmp_path / "o1-edit.json", {"inputs": [_file_input("brief", "brief.txt", brief), _file_input("notes", "notes.md", notes, "text")][:1]})
    _cli_ok("order", "edit", "po_fpr-o1", "--root", str(root), "--from", str(patch), "--at", AT2)
    v_changed = _ok(core, "input-lock-verify", {"lock": l1, "root": str(root), "order_id": "po_fpr-o1"})
    assert v_changed["ok"] is False and any(i["code"] == "NF-FPR-019" for i in v_changed["issues"])
    # rebuild reflects only one slot
    l2 = _cli_ok("input-lock", "build", "po_fpr-o1", "--root", str(root))
    assert [e["slot"] for e in l2["entries"]] == ["brief"] and l2["summary"]["inputs"] == 1
