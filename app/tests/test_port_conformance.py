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
    assert any("plan-watch" in x and "no OS scheduled task" in x and "does not automatically retry failed runs" in x and "--execute" in x for x in d["limitations"])
    assert any("Studio UI" in x for x in d["limitations"])


def test_report_digest_is_self_consistent():
    import hashlib
    sys.path.insert(0, str(ROOT / "app/cli"))
    from nf_app.canonical import canonical_bytes
    d = json.loads(REPORT.read_text(encoding="utf-8")); got = d.pop("report_digest")
    assert hashlib.sha256(canonical_bytes(d)).hexdigest() == got
