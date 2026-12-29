"""Generated all-op port catalog: coverage, schema validity and drift."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
CATALOG = APP / "port-capability-catalog.json"


def _doc():
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def test_generated_catalog_is_current():
    r = subprocess.run([sys.executable, str(ROOT / "scripts/nf_port_catalog.py"), "--check"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_all_865_capabilities_have_opaque_in_out_ports():
    d = _doc(); reg = json.loads((APP / "capability-registry.json").read_text(encoding="utf-8"))
    assert d["schema"] == "nf-port-capability-catalog/1"
    assert d["counts"] == {"entries":865,"providers":865,"contracts":1757,"opaque":1740,"semantic":17,"missing":0}
    assert len(d["providers"]) == len(reg["entries"]) == 865
    assert {p["adapter"]["registry_name"] for p in d["providers"]} == {e["name"] for e in reg["entries"]}
    ids = {c["id"] for c in d["contracts"]}
    assert len(ids) == 1757
    for p in d["providers"]:
        assert p["kind"] == "core_op" and p["id"].startswith("core_op:")
        assert len(p["provides"]) == 1 and len(p["requires"]) == 1
        assert p["provides"][0]["contract"] in ids and p["requires"][0]["contract"] in ids


def test_generated_contracts_and_providers_pass_new_schemas():
    d = _doc()
    vc = Draft202012Validator(json.loads((APP / "schema/port/nf-port-contract.schema.json").read_text(encoding="utf-8")))
    vp = Draft202012Validator(json.loads((APP / "schema/port/nf-port-provider.schema.json").read_text(encoding="utf-8")))
    assert not any(True for c in d["contracts"] for _ in vc.iter_errors(c))
    assert not any(True for p in d["providers"] for _ in vp.iter_errors(p))


def test_deprecated_capability_is_visible_but_unavailable():
    deprecated = {e["name"] for e in json.loads((APP / "capability-registry.json").read_text(encoding="utf-8"))["entries"] if e["status"] == "deprecated"}
    for p in _doc()["providers"]:
        if p["adapter"]["registry_name"] in deprecated:
            assert p["availability"] == "unavailable"


def test_catalog_digest_is_self_consistent():
    import hashlib
    sys.path.insert(0, str(APP / "cli"))
    from nf_app.canonical import canonical_bytes
    d = _doc(); got = d.pop("catalog_digest")
    assert hashlib.sha256(canonical_bytes(d)).hexdigest() == got
