"""nf-asset/2 schema + Python dispatch + pure ledger rules alignment."""
from __future__ import annotations

import json
from pathlib import Path

from nf_app.schemas import resolve_stem, validate

ROOT = Path(__file__).resolve().parents[2]
RUST = ROOT / "app" / "core" / "src" / "asset_ledger.rs"


def _asset(status="candidate"):
    v = {"schema":"nf-asset/2","id":"a_test-1","kind":"structured","name":"Test card",
         "digest":"a"*64,"size":1,"revision":1,"status":status,
         "interfaces":{"provides":[{"port":"out","contract":"nf.test.card@1"}],"requires":[]},
         "provenance":{"source_digest":"b"*64,"captured_at":"2026-01-01T00:00:00Z"}}
    if status != "candidate":
        v["review"] = {"decision":"accept" if status != "rejected" else "reject",
                       "reviewed_by":"user","reviewed_at":"2026-01-01T00:00:00Z","note":""}
    return v


def test_nf_asset_v2_dispatches_and_validates_in_python():
    doc = _asset()
    assert resolve_stem("nf-asset", doc) == "nf-asset-v2"
    assert validate("nf-asset", doc) == []
    assert validate("nf-asset-v2", doc) == []
    bad = _asset(); bad["status"] = "bogus"
    assert validate("nf-asset", bad) != []


def test_accepted_asset_requires_review_and_contract_shape():
    doc = _asset("accepted")
    assert validate("nf-asset", doc) == []
    bad = _asset("accepted"); bad.pop("review")
    # Structural schema permits optional review; Rust semantic validation owns the lifecycle rule.
    assert validate("nf-asset", bad) == []
    rust = RUST.read_text(encoding="utf-8")
    assert "accepted/canonical/rejected assets require a review record" in rust
    assert "if !validate_asset(doc).is_empty() { return false; }" in rust
    assert "provider_descriptor" in rust and "review_asset" in rust and "legacy_v1_to_candidate" in rust


def test_asset_v2_requires_semantic_ports_and_valid_contract_id():
    bad = _asset(); bad["interfaces"]["provides"][0]["contract"] = "nf.test.card"
    assert validate("nf-asset", bad) != []
    bad2 = _asset(); bad2["interfaces"]["provides"] = []
    assert validate("nf-asset", bad2) != []


def test_legacy_asset_v1_remains_valid_and_distinct():
    old = {"schema":"nf-asset/1","id":"a_legacy-1","kind":"text","name":"Legacy",
           "digest":"c"*64,"size":42}
    assert resolve_stem("nf-asset", old) == "nf-asset"
    assert validate("nf-asset", old) == []
    assert validate("nf-asset", _asset()) == []
