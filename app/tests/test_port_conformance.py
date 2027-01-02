"""Structural Port Graph conformance report checks (scope is explicitly not product acceptance)."""
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "app/port-conformance-report.json"


def test_report_is_current_and_required_checks_pass():
    r = subprocess.run([sys.executable, str(ROOT / "scripts/nf_port_conformance.py"), "--check"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr + r.stdout
    d = json.loads(REPORT.read_text(encoding="utf-8"))
    assert d["schema"] == "nf-port-conformance-report/1"
    assert d["summary"]["required_failed"] == 0
    assert d["summary"]["required_passed"] >= 30
    assert any(c["id"] == "post-run-reentry-opt-in-wired" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "port-execution-bucket-boundaries" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "write-plan-mode-wired" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "template-capture-preserves-slot-contract" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "order-reenter-from-order-wired" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "plugin-port-runtime-gated" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "installed-plugin-provider-discovery" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "plugin-port-exec-wired" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "skill-pack-port-route-wired" and c["ok"] for c in d["checks"])
    assert any(c["id"] == "studio-port-page-wired" and c["ok"] for c in d["checks"])


def test_report_is_honest_about_semantic_and_product_gaps():
    d = json.loads(REPORT.read_text(encoding="utf-8"))
    assert d["counts"]["semantic_contracts"] == 17
    assert "semantic-bindings-present" not in d["summary"]["advisory_open"]
    assert "all-capabilities-typed-in-semantic-domain" in d["summary"]["advisory_open"]
    assert d["scope"].startswith("structural port-contract coverage only")
    assert any("port-plan-call" in x and "mixed-bucket write plans" in x and "plugin-lifecycle port-exec" in x and "skill-port-route" in x and "--reenter-asset" in x and "no background listener" in x for x in d["limitations"])
    assert any("plan-watch" in x and "no OS scheduled task" in x and "retry_failed" in x and "does not execute fresh plans" in x for x in d["limitations"])
    assert any("Studio UI" in x for x in d["limitations"])


REVIEW = ROOT / "results/port/binding-review.json"
CATALOG = ROOT / "app/port-capability-catalog.json"


def test_binding_review_covers_every_op_contract_with_evidence_buckets():
    d = json.loads(REVIEW.read_text(encoding="utf-8"))
    assert d["schema"] == "nf-port-binding-review/1"
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    op_ids = {c["id"] for c in cat["contracts"] if str(c["id"]).startswith("nf.op.")}
    ids = [r["contract"] for r in d["rows"]]
    assert len(ids) == len(set(ids)) == d["contracts_total"] == len(op_ids)
    assert set(ids) == op_ids
    assert sum(d["counts"].values()) == d["contracts_total"]
    assert set(d["counts"]) == {"examples-payload", "schema-structure",
                                "envelope-description-only", "no-evidence"}
    assert all(r["semantic_verdict"] == "unknown-needs-evidence" for r in d["rows"])
    assert len(str(d["review_digest"])) == 64


def test_binding_review_keeps_real_payload_evidence_for_chain_ops():
    d = json.loads(REVIEW.read_text(encoding="utf-8"))
    rows = {r["contract"]: r for r in d["rows"]}
    out = rows["nf.op.assemble.out@1"]
    assert out["evidence"] == "examples-payload"
    assert "markdown" in out["example_payloads"][0]["keys"]
    assert out["semantic_verdict"] == "unknown-needs-evidence"


def test_binding_review_check_is_current():
    import subprocess
    p = subprocess.run([sys.executable, str(ROOT / "scripts/nf_port_catalog.py"),
                        "--review-check"], cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr


def test_report_digest_is_self_consistent():
    import hashlib
    sys.path.insert(0, str(ROOT / "app/cli"))
    from nf_app.canonical import canonical_bytes
    d = json.loads(REPORT.read_text(encoding="utf-8")); got = d.pop("report_digest")
    assert hashlib.sha256(canonical_bytes(d)).hexdigest() == got
