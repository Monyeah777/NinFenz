"""V6-63 协议版本与能力协商（nf-compat-manifest/1 / nf-consumer-profile/1 / nf-compat-result/1）e2e。

运行：python -X utf8 -m pytest app/tests/test_v6_63_e2e.py -q
覆盖 S1–S5：schema/夹具、semver/range、逐条 requires、显式 adapter、load-gate blocked 零加载、
旧版只读 warning、digest/tamper、CLI/同意/路径安全、性能。
"""
from __future__ import annotations

import copy
import functools
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parents[2]
CLI_DIR = REPO / "app" / "cli"
SCHEMA_DIR = REPO / "app" / "schema"
FIXTURES = REPO / "app" / "fixtures"
FX = FIXTURES / "compat"
sys.path.insert(0, str(CLI_DIR))

from nf_app import compat  # noqa: E402
from nf_app.canonical import digest_excluding  # noqa: E402
import perf_gate


def fixture(name: str) -> dict:
    return json.loads((FX / "manifests" / name).read_text(encoding="utf-8"))


def profile(name: str = "profile.json") -> dict:
    return json.loads((FX / name).read_text(encoding="utf-8"))


def result_schema() -> dict:
    return json.loads((SCHEMA_DIR / "nf-compat-result.schema.json").read_text(encoding="utf-8"))


def assert_valid_result(doc: dict) -> None:
    errs = list(jsonschema.Draft202012Validator(result_schema()).iter_errors(doc))
    assert errs == [], [(list(e.absolute_path), e.message) for e in errs][:5]


def run_cli(*args: str, cwd: Path | None = None) -> tuple[subprocess.CompletedProcess, dict | None]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CLI_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", *args, "--json"],
                          cwd=str(cwd or REPO), capture_output=True, text=True, encoding="utf-8", env=env)
    try:
        envl = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        envl = None
    return proc, envl


def err_of(envl: dict | None) -> dict:
    assert envl is not None and envl.get("ok") is False and envl.get("error"), envl
    e = envl["error"]
    assert e.get("code") and e.get("message") and e.get("fix"), e
    return e


# 1 schema/fixtures/CLI help
def test_q01_schema_closed_fixtures_help_and_negative():
    for stem in ("nf-compat-manifest", "nf-consumer-profile", "nf-compat-result"):
        schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
        assert schema["$schema"].endswith("2020-12/schema") and schema["additionalProperties"] is False
        docs = list((FIXTURES / "schema" / "valid" / stem).glob("*.json"))
        assert docs, stem
        for p in docs:
            errs = list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(p.read_text(encoding="utf-8"))))
            assert errs == [], (p.name, [e.message for e in errs])
    exp = json.loads((FIXTURES / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    codes = {r["code"] for r in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for rel, meta in exp.items():
        if "nf-compat-" not in rel:
            continue
        p = FIXTURES / "schema" / rel
        stem = meta["schema"]
        schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(p.read_text(encoding="utf-8")))), rel
        assert all(c in codes for c in meta["codes"])
    seen = set()
    for stem in ("nf-compat-manifest", "nf-consumer-profile", "nf-compat-result"):
        for p in (FIXTURES / "schema" / "invalid" / stem).glob("*.json"):
            seen.add(f"invalid/{stem}/{p.name}")
    assert len(seen) == 6
    assert all(k in exp for k in seen)
    proc, _ = run_cli("compat", "--help")
    assert proc.returncode == 0
    for verb in ("manifest", "list", "show", "negotiate", "load-gate"):
        assert verb in proc.stdout


# 2 semver parse / precedence / invalid
def test_q02_semver_parse_precedence_invalid():
    v = compat.parse_semver("1.2.3-alpha.1+build.5")
    assert (v.major, v.minor, v.patch) == (1, 2, 3)
    assert v.prerelease == ("alpha", "1") and v.build == ("build", "5")
    order = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
             "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"]
    parsed = [compat.parse_semver(x) for x in order]
    assert sorted(parsed, key=functools.cmp_to_key(compat.compare_semver)) == parsed
    assert compat.compare_semver(compat.parse_semver("1.0.0+a"), compat.parse_semver("1.0.0+b")) == 0
    assert compat.compare_semver(compat.parse_semver("1.0.0"), compat.parse_semver("1.0.1")) < 0
    for bad in ["2.1", "01.0.0", "1.0.0-01", "1.0.0-", "v1.0.0", "1.0.0.0", "1.0.0-alpha..1", "", "1.0.0-"]:
        with pytest.raises(compat.CompatError) as ei:
            compat.parse_semver(bad, "$.spec_version")
        assert ei.value.code == "NF-CMPAT-003" and ei.value.path == "$.spec_version", bad


# 3 range subset
def test_q03_range_subset_and_invalid_operator():
    assert compat.satisfies("1.5.0", ">=1.0.0 <2.0.0")
    assert not compat.satisfies("2.0.0", ">=1.0.0 <2.0.0")
    assert compat.satisfies("1.5.0", ">=1.0.0, <2.0.0")
    assert compat.satisfies("1.5.0", "<1.0.0 || >=1.4.0")
    assert compat.satisfies("1.2.3", "=1.2.3") and not compat.satisfies("1.2.4", "=1.2.3")
    assert compat.satisfies("9.9.9", "*")
    assert not compat.satisfies("2.0.0-rc.1", ">=1.0.0 <2.0.0")
    assert compat.satisfies("2.0.0-rc.1", ">=2.0.0-rc.1 <2.0.0")
    for bad in ["^1.0.0", "~1.2.3", "1.x", ">=1.0", "", ">=1.0.0 ||"]:
        with pytest.raises(compat.CompatError) as ei:
            compat.satisfies("1.0.0", bad)
        assert ei.value.code == "NF-CMPAT-003", bad
    assert compat.ranges_overlap(">=1.0.0 <2.0.0", ">=1.0.0 <2.0.0")
    assert compat.ranges_overlap(">=1.2.0 <2.0.0", ">=1.0.0 <1.5.0")
    assert not compat.ranges_overlap(">=2.0.0 <3.0.0", ">=1.0.0 <2.0.0")
    assert not compat.ranges_overlap(">=1.5.0 <2.0.0", ">=1.0.0 <1.5.0")


# 4 compatible current + deterministic digest
def test_q04_current_compatible_and_deterministic_digest():
    r1 = compat.negotiate(fixture("slot-task-protocol.json"), profile())
    r2 = compat.negotiate(fixture("slot-task-protocol.json"), profile())
    assert r1 == r2
    assert r1["verdict"] == "compatible" and r1["compatible"] is True and r1["load_allowed"] is True
    assert r1["legacy"] is False and r1["missing"] == [] and r1["warnings"] == []
    assert r1["reasons"][0]["code"] == "COMPATIBLE" and r1["reasons"][0]["blocking"] is False
    assert r1["manifest_digest"] == compat.make_manifest_digest(fixture("slot-task-protocol.json"))
    assert r1["result_digest"] == digest_excluding(r1, ["result_digest", "gate"])
    assert len(r1["result_digest"]) == 64
    assert_valid_result(r1)
    for c in r1["checks"]:
        assert c["ok"] is True and c["id"] and c["detail"]
    # all three kinds declared
    assert {fixture(n)["kind"] for n in ("slot-task-protocol.json", "run-record-domain-pack.json", "studio-plugin.json")} == {"protocol", "domain_pack", "plugin"}


# 5 major incompatible with readable reason; load-gate blocked zero load
def test_q05_major_incompatible_reason_and_gate_blocked_zero_load():
    r = compat.negotiate(fixture("future-protocol-v3.json"), profile())
    assert r["verdict"] == "incompatible" and r["compatible"] is False and r["load_allowed"] is False
    assert r["adaptations"] == []
    blocker = [x for x in r["reasons"] if x["blocking"]]
    assert len(blocker) == 1 and blocker[0]["code"] == "SPEC_UNSUPPORTED"
    b = blocker[0]
    assert "3.0.0" in b["message"] and b["requirement"] and b["actual"] == "3.0.0" and b["fix"]
    assert any(c["id"] == "spec_range" and c["ok"] is False for c in r["checks"])
    assert_valid_result(r)
    g = compat.load_gate(fixture("future-protocol-v3.json"), profile())
    assert g["gate"]["decision"] == "blocked" and g["gate"]["load_allowed"] is False
    assert g["gate"]["loaded"] is False and g["gate"]["payload_returned"] is False
    assert "SPEC_UNSUPPORTED" in g["gate"]["explanation"] and "3.0.0" in g["gate"]["explanation"]
    assert "payload" not in g
    assert g["result_digest"] == r["result_digest"]  # gate does not change judgement digest
    assert_valid_result(g)


# 6 minor / patch additions compatible
def test_q06_minor_patch_compatible():
    m = fixture("slot-task-protocol.json")
    for ver in ("1.0.0", "1.9.9", "2.0.0", "2.99.1"):
        m2 = copy.deepcopy(m)
        m2["spec_version"] = ver
        r = compat.negotiate(m2, profile())
        assert r["verdict"] == "compatible" and r["load_allowed"] is True, ver
    m3 = copy.deepcopy(m)
    m3["spec_version"] = "3.0.0"
    assert compat.negotiate(m3, profile())["verdict"] == "incompatible"


# 7 capability range satisfied via overlap
def test_q07_capability_range_satisfied_by_overlap():
    m = fixture("slot-task-protocol.json")
    m["requires"] = [{"name": "slot-task", "range": ">=1.2.0 <2.0.0"}]
    p = profile()
    p["capabilities"]["slot-task"] = ">=1.0.0 <1.5.0"
    r = compat.negotiate(m, p)
    assert r["verdict"] == "compatible" and r["missing"] == [] and r["unsupported"] == []
    assert any(c["id"] == "requires:slot-task" and c["ok"] for c in r["checks"])


# 8 missing required capability
def test_q08_missing_required_capability_reason():
    m = fixture("slot-task-protocol.json")
    m["requires"] = m["requires"] + [{"name": "nonexistent-cap", "range": ">=1.0.0 <2.0.0"}]
    r = compat.negotiate(m, profile())
    assert r["verdict"] == "incompatible" and r["load_allowed"] is False
    assert r["missing"] == ["nonexistent-cap"]
    b = [x for x in r["reasons"] if x["code"] == "CAPABILITY_MISSING"]
    assert len(b) == 1 and b[0]["blocking"] is True
    assert "nonexistent-cap" in b[0]["message"] and ">=1.0.0 <2.0.0" in b[0]["requirement"]
    assert b[0]["actual"] == "missing" and b[0]["fix"]
    assert_valid_result(r)


# 9 unsupported capability version
def test_q09_unsupported_capability_version():
    m = fixture("slot-task-protocol.json")
    m["requires"] = [{"name": "slot-task", "range": ">=2.0.0 <3.0.0"}]
    r = compat.negotiate(m, profile())
    assert r["verdict"] == "incompatible"
    assert r["unsupported"] == [{"name": "slot-task", "required": ">=2.0.0 <3.0.0", "supported": ">=1.0.0 <2.0.0", "optional": False}]
    b = [x for x in r["reasons"] if x["code"] == "CAPABILITY_UNSUPPORTED"]
    assert len(b) == 1 and b[0]["blocking"] is True and ">=1.0.0 <2.0.0" in b[0]["message"]
    assert b[0]["fix"] and b[0]["requirement"] == "slot-task >=2.0.0 <3.0.0"
    assert_valid_result(r)


# 10 optional missing / unsupported = warning only, not blocking
def test_q10_optional_missing_warning_not_blocking():
    r = compat.negotiate(fixture("studio-plugin.json"), profile())
    assert r["verdict"] == "compatible" and r["load_allowed"] is True
    assert r["optional_missing"] == ["telemetry"] and r["missing"] == []
    w = [x for x in r["warnings"] if x["code"] == "OPTIONAL_CAPABILITY_MISSING"]
    assert len(w) == 1 and "telemetry" in w[0]["message"] and w[0]["fix"]
    assert_valid_result(r)
    m = fixture("slot-task-protocol.json")
    m["requires"] = [{"name": "slot-task", "range": ">=2.0.0 <3.0.0", "optional": True}]
    r2 = compat.negotiate(m, profile())
    assert r2["verdict"] == "compatible" and r2["load_allowed"] is True
    assert any(x["code"] == "OPTIONAL_CAPABILITY_UNSUPPORTED" for x in r2["warnings"])
    assert r2["unsupported"][0]["optional"] is True
    assert not any(x["blocking"] for x in r2["reasons"])


# 11 explicit adapter allowed -> adapt, transformation valid, payload preserved
def test_q11_explicit_adapter_allowed_and_target_valid():
    m = fixture("legacy-v1-protocol.json")
    p = profile("profile-v2-only.json")
    r = compat.negotiate(m, p)
    assert r["verdict"] == "adapt" and r["compatible"] is True and r["load_allowed"] is True
    assert r["spec_version"] == "1.0.0" and r["effective_spec_version"] == "2.0.0"
    a = r["adaptations"][0]
    assert a["adapter_id"] == "v1to2" and a["from_spec_version"] == "1.0.0" and a["to_spec_version"] == "2.0.0"
    assert a["target_valid"] is True and a["payload_transformed"] is True
    assert r["payload_digest"] != digest_excluding(m["payload"], [])
    assert a["target_manifest_digest"] == digest_excluding({"schema": "nf-compat-manifest/1", "kind": "protocol",
        "id": m["id"], "name": m["name"], "spec_version": "2.0.0",
        "requires": [{"name": "slot-task", "range": ">=1.0.0 <2.0.0", "optional": False}],
        "payload": {**m["payload"], "migrated_from": "1.0.0"}}, [])
    assert any(x["code"] == "SPEC_ADAPTED" and x["blocking"] is False for x in r["reasons"])
    assert r["result_digest"] == digest_excluding(r, ["result_digest", "gate"])
    assert_valid_result(r)
    # gated: allow, but gate never executes load nor returns payload
    g = compat.load_gate(m, p)
    assert g["gate"]["decision"] == "allow" and g["gate"]["loaded"] is False and g["gate"]["payload_returned"] is False
    assert "v1to2" in g["gate"]["explanation"] and "payload" in g["gate"]["explanation"]
    assert "payload" not in r


def test_q11b_adapter_not_allowed_and_invalid_target():
    m = fixture("legacy-v1-protocol.json")
    p = profile("profile-v2-only.json")
    p["supports_adapters"] = []
    r = compat.negotiate(m, p)
    assert r["verdict"] == "incompatible" and r["adaptations"] == []
    b = [x for x in r["reasons"] if x["code"] == "ADAPTER_NOT_ALLOWED"]
    assert len(b) == 1 and "v1to2" in b[0]["message"] and b[0]["fix"]
    m2 = fixture("legacy-v1-protocol.json")
    m2["adapters"][0]["add_requires"] = [{"name": "missing-cap", "range": ">=1.0.0"}]
    r2 = compat.negotiate(m2, profile("profile-v2-only.json"))
    assert r2["verdict"] == "incompatible" and r2["adaptations"] == []
    b2 = [x for x in r2["reasons"] if x["code"] == "ADAPTER_TARGET_INVALID"]
    assert len(b2) == 1 and "missing-cap" in b2[0]["message"]


# 12 unknown major / no explicit adapter is never auto-adapted
def test_q12_no_auto_adapt_for_unknown_or_unregistered_major():
    p = profile("profile-v2-only.json")
    r = compat.negotiate(fixture("legacy-domain-pack.json"), p)
    assert r["verdict"] == "incompatible" and r["adaptations"] == [] and r["load_allowed"] is False
    assert any(x["code"] == "SPEC_UNSUPPORTED" for x in r["reasons"])
    assert any(x["code"] == "LEGACY_NOT_ACCEPTED" for x in r["reasons"])
    r3 = compat.negotiate(fixture("future-protocol-v3.json"), p)
    assert r3["verdict"] == "incompatible" and r3["adaptations"] == [] and r3["load_allowed"] is False
    # adapter declared but from_major doesn't match spec major -> not applied
    m = fixture("legacy-v1-protocol.json")
    m["spec_version"] = "2.5.0"
    p2 = profile("profile-v2-only.json")
    p2["supported_spec"] = ">=1.0.0 <2.0.0"
    r4 = compat.negotiate(m, p2)
    assert r4["verdict"] == "incompatible" and r4["adaptations"] == []


# 13 load-gate blocked: zero load, record requires consent + reason, path safe
def test_q13_load_gate_blocked_zero_load_and_record_consent_path(tmp_path):
    root = tmp_path / "root"
    shutil.copytree(FX, root / "compat")
    # read-only gate: no receipts dir created
    proc, envl = run_cli("compat", "load-gate", "--root", str(root), "--id", "future-protocol-v3")
    assert proc.returncode == 0 and envl and envl["ok"] is True, (proc.stdout, proc.stderr)
    res = envl["result"]
    assert res["gate"]["decision"] == "blocked" and res["load_allowed"] is False
    assert res["gate"]["loaded"] is False and res["gate"]["payload_returned"] is False
    assert "SPEC_UNSUPPORTED" in res["gate"]["explanation"]
    assert not (root / "compat" / "gate-receipts").exists()
    # --record without --confirm -> exit 3, zero write
    proc, envl = run_cli("compat", "load-gate", "--root", str(root), "--id", "future-protocol-v3",
                         "--record", "--reason", "要留痕")
    assert proc.returncode == 3 and err_of(envl)["code"] == "NF-CMPAT-006"
    assert not (root / "compat" / "gate-receipts").exists()
    # --record without reason -> exit 3, zero write
    proc, envl = run_cli("compat", "load-gate", "--root", str(root), "--id", "future-protocol-v3",
                         "--record", "--confirm")
    assert proc.returncode == 3 and err_of(envl)["code"] == "NF-CMPAT-006"
    assert not (root / "compat" / "gate-receipts").exists()
    # explicit consent + reason -> exactly one receipt inside root
    proc, envl = run_cli("compat", "load-gate", "--root", str(root), "--id", "future-protocol-v3",
                         "--record", "--confirm", "--reason", "记录 blocked 判定", "--by", "test")
    assert proc.returncode == 0 and envl["ok"] is True, (proc.stdout, proc.stderr)
    gate = envl["result"]["gate"]
    assert gate["recorded"] is True and gate["decision"] == "blocked" and gate["loaded"] is False
    rp = (root / gate["receipt_path"]).resolve()
    assert rp.is_file() and rp.is_relative_to(root.resolve())
    assert rp.parent.name == "gate-receipts" and rp.name == envl["result"]["result_digest"][:16] + ".json"
    receipt = json.loads(rp.read_text(encoding="utf-8"))
    assert receipt["result"]["gate"]["decision"] == "blocked" and receipt["reason"] == "记录 blocked 判定"
    assert len(list((root / "compat" / "gate-receipts").iterdir())) == 1
    # replay is idempotent (same path, same digest)
    proc2, envl2 = run_cli("compat", "load-gate", "--root", str(root), "--id", "future-protocol-v3",
                           "--record", "--confirm", "--reason", "记录 blocked 判定", "--by", "test")
    assert envl2["result"]["result_digest"] == envl["result"]["result_digest"]
    assert len(list((root / "compat" / "gate-receipts").iterdir())) == 1
    # id path traversal rejected (exit 2) and nothing written
    for bad in ("../profile", "..\\profile", "a/b", "x" * 3 + "/../../evil"):
        proc, envl = run_cli("compat", "show", "--root", str(root), "--id", bad)
        assert proc.returncode == 2 and err_of(envl)["code"] == "NF-CMPAT-004", bad


# 14 legacy readable with warning, never silently compatible
def test_q14_legacy_readable_with_warning():
    doc = fixture("legacy-domain-pack.json")
    assert "spec_version" not in doc
    proc, envl = run_cli("compat", "manifest", "--file", str(FX / "manifests" / "legacy-domain-pack.json"))
    assert proc.returncode == 0 and envl["ok"] is True, proc.stderr
    m = envl["result"]
    assert m["legacy"] is True and m["spec_version"] == "1.0.0" and m["kind"] == "domain_pack"
    assert m["warnings"][0]["code"] == "LEGACY_MANIFEST" and m["warnings"][0]["fix"]
    assert m["payload"] == doc and m["manifest_digest"] == digest_excluding(doc, [])
    assert m["requires"] == [{"name": "export-render", "range": ">=1.0.0", "optional": False}]
    r = compat.negotiate(doc, profile())
    assert r["verdict"] == "compatible" and r["legacy"] is True
    assert [w["code"] for w in r["warnings"]] == ["LEGACY_MANIFEST"]
    assert r["legacy"] is True and r["manifest_digest"] == digest_excluding(doc, [])
    assert_valid_result(r)
    p = profile()
    p["legacy_read"] = False
    r2 = compat.negotiate(doc, p)
    assert r2["verdict"] == "incompatible" and r2["load_allowed"] is False
    assert any(x["code"] == "LEGACY_NOT_ACCEPTED" and x["blocking"] for x in r2["reasons"])
    assert_valid_result(r2)
    # a real repo old protocol JSON (no spec_version) is readable read-only with warning
    old = REPO / "protocol" / "capabilities.json"
    proc, envl = run_cli("compat", "manifest", "--file", str(old))
    assert proc.returncode == 0 and envl["ok"] is True, (proc.stdout[:500], proc.stderr[:500])
    assert envl["result"]["legacy"] is True and envl["result"]["warnings"][0]["code"] == "LEGACY_MANIFEST"
    assert len(envl["result"]["manifest_digest"]) == 64


# 15 tamper / digest / invalid path
def test_q15_tamper_digest_and_invalid_paths(tmp_path):
    doc = fixture("slot-task-protocol.json")
    doc["manifest_digest"] = compat.make_manifest_digest(doc)
    norm, info = compat.normalize_manifest(doc)
    assert info["digest"] == doc["manifest_digest"]
    tampered = copy.deepcopy(doc)
    tampered["payload"]["fields"].append("evil")
    p = tmp_path / "tampered.json"
    p.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    proc, envl = run_cli("compat", "manifest", "--file", str(p))
    assert proc.returncode == 3, (proc.stdout, proc.stderr)
    e = err_of(envl)
    assert e["code"] == "NF-CMPAT-005" and e["path"] == "$.manifest_digest" and e["fix"]
    # structural errors carry readable path/code
    for broken, code, path in [
        ({"schema": "nf-compat-manifest/1", "kind": "protocol", "id": "x", "name": "x"}, "NF-CMPAT-001", "$.spec_version"),
        ({**doc, "kind": "bogus"}, "NF-CMPAT-001", "$.kind"),
        ({**doc, "extra": 1}, "NF-CMPAT-001", "$.extra"),
        ({**doc, "spec_version": "2.1"}, "NF-CMPAT-003", "$.spec_version"),
        ({**doc, "requires": [{"name": "a", "range": "^1.0.0"}]}, "NF-CMPAT-003", "$.requires[0].range"),
    ]:
        with pytest.raises(compat.CompatError) as ei:
            compat.normalize_manifest(broken, "$")
        assert (ei.value.code, ei.value.path) == (code, path), broken
        assert ei.value.message and ei.value.fix
    pdoc = profile()
    pdoc["legacy_read"] = "yes"
    with pytest.raises(compat.CompatError) as pe:
        compat.validate_profile(pdoc, "$")
    assert pe.value.code == "NF-CMPAT-002" and pe.value.path == "$.legacy_read"
    pdoc = profile()
    del pdoc["legacy_read"]
    with pytest.raises(compat.CompatError) as pe2:
        compat.validate_profile(pdoc, "$")
    assert pe2.value.code == "NF-CMPAT-002" and pe2.value.path == "$.legacy_read"


# 16 CLI manifest/list/show/negotiate/load-gate + human output + a11y-ish readable text
def test_q16_cli_list_show_negotiate_and_human_reasons():
    proc, envl = run_cli("compat", "list", "--root", str(FIXTURES))
    assert proc.returncode == 0 and envl["ok"] is True, (proc.stdout[:500], proc.stderr[:500])
    lst = envl["result"]
    assert lst["schema"] == "nf-compat-list/1" and lst["count"] == 6
    byid = {m["id"]: m for m in lst["manifests"]}
    assert byid["slot-task-protocol"]["verdict"] == "compatible" and byid["slot-task-protocol"]["load_allowed"] is True
    assert byid["studio-plugin"]["verdict"] == "compatible" and "OPTIONAL_CAPABILITY_MISSING" in byid["studio-plugin"]["warnings"]
    assert byid["future-protocol-v3"]["verdict"] == "incompatible" and byid["future-protocol-v3"]["load_allowed"] is False
    assert byid["legacy-domain-pack"]["legacy"] is True
    proc2, envl2 = run_cli("compat", "list", "--root", str(FIXTURES))
    assert envl2["result"]["list_digest"] == lst["list_digest"]
    proc3, envl3 = run_cli("compat", "list", "--root", str(FIXTURES), "--profile", str(FX / "profile-v2-only.json"))
    m3 = {m["id"]: m for m in envl3["result"]["manifests"]}
    assert m3["legacy-v1-protocol"]["verdict"] == "adapt" and m3["legacy-v1-protocol"]["load_allowed"] is True
    assert m3["legacy-domain-pack"]["verdict"] == "incompatible"
    # show by id under root/compat/manifests
    proc, envl = run_cli("compat", "show", "--root", str(FIXTURES), "--id", "slot-task-protocol")
    assert proc.returncode == 0 and envl["result"]["id"] == "slot-task-protocol" and envl["result"]["legacy"] is False
    proc, envl = run_cli("compat", "show", "--root", str(FIXTURES), "--id", "does-not-exist")
    assert proc.returncode == 2 and err_of(envl)["code"] == "NF-CMPAT-004"
    # negotiate human output has readable verdict/missing/fix/warning
    env = dict(os.environ, PYTHONPATH=str(CLI_DIR), PYTHONIOENCODING="utf-8")
    human = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "compat", "negotiate",
                            "--file", str(FX / "manifests" / "future-protocol-v3.json"),
                            "--profile", str(FX / "profile.json")], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", env=env)
    assert human.returncode == 0 and "verdict=incompatible" in human.stdout
    assert "SPEC_UNSUPPORTED" in human.stdout and "fix:" in human.stdout and "load_allowed=False" in human.stdout
    # optional warning + legacy warning are surfaced in human view
    h2 = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "compat", "negotiate",
                         "--file", str(FX / "manifests" / "studio-plugin.json"),
                         "--profile", str(FX / "profile.json")], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", env=env)
    assert "OPTIONAL_CAPABILITY_MISSING" in h2.stdout and "warning" in h2.stdout.lower()
    h3 = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "compat", "negotiate",
                         "--file", str(FX / "manifests" / "legacy-domain-pack.json"),
                         "--profile", str(FX / "profile.json")], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", env=env)
    assert "LEGACY_MANIFEST" in h3.stdout and "legacy" in h3.stdout.lower()


# 17 allowed gate keeps payload digest, not silent load; perf
def test_q17_allowed_gate_payload_retained_not_loaded_and_perf():
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    m = fixture("slot-task-protocol.json")
    r = compat.negotiate(m, profile())
    g = compat.load_gate(m, profile())
    assert g["gate"]["decision"] == "allow" and g["gate"]["loaded"] is False and g["gate"]["payload_returned"] is False
    assert g["payload_digest"] == r["payload_digest"] == digest_excluding(m["payload"], [])
    assert "payload" not in g and g["effective_spec_version"] == "2.1.0"
    assert_valid_result(g)
    t0 = time.perf_counter()
    for _ in range(300):
        compat.negotiate(m, profile())
    dt = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_63_e2e.dt.max", budget_ms=3000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))
    print("perf: 300 negotiations", round(dt, 4), "s")
    perf_gate.enforce(perf_results)
