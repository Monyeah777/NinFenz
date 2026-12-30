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


def test_all_867_capabilities_have_opaque_in_out_ports():
    d = _doc(); reg = json.loads((APP / "capability-registry.json").read_text(encoding="utf-8"))
    assert d["schema"] == "nf-port-capability-catalog/1"
    assert d["counts"] == {"entries":885,"providers":885,"contracts":1797,"opaque":1780,"semantic":17,"missing":0}
    assert len(d["providers"]) == len(reg["entries"]) == 885
    assert {p["adapter"]["registry_name"] for p in d["providers"]} == {e["name"] for e in reg["entries"]}
    ids = {c["id"] for c in d["contracts"]}
    assert len(ids) == 1797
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


def test_semantic_binding_overlay_application_and_validation():
    sys.path.insert(0, str(ROOT / "scripts"))
    import nf_port_catalog as c
    base = [{"id": "nf.op.canonical.in@1", "implements": []},
            {"id": "nf.op.canonical.out@1", "implements": []},
            {"id": "nf.asset.text@1", "implements": []},
            {"id": "nf.asset.legacy.text@1", "implements": ["nf.asset.text@1"]}]
    contracts = [dict(x) for x in base]
    n = c.apply_semantic_bindings(contracts, {"nf.op.canonical.out@1": ["nf.asset.text@1"]})
    assert n == 1
    assert next(x for x in contracts if x["id"] == "nf.op.canonical.out@1")["implements"] == ["nf.asset.text@1"]
    assert next(x for x in contracts if x["id"] == "nf.op.canonical.in@1")["implements"] == []
    bad = [{"nf.op.missing.in@1": ["nf.asset.text@1"]},
           {"nf.asset.text@1": ["nf.asset.text@1"]},
           {"nf.op.canonical.in@1": ["nf.asset.legacy.text@1"]},
           {"nf.op.canonical.in@1": []},
           {"nf.op.canonical.in@1": ["nf.asset.text@1", "nf.asset.text@1"]}]
    for bindings in bad:
        try:
            c.apply_semantic_bindings([dict(x) for x in base], bindings)
            raise AssertionError("expected ValueError for %r" % bindings)
        except ValueError:
            pass
    try:
        c.apply_semantic_bindings([dict(x) for x in base], {"nf.op.canonical.in@1": ["nf.asset.nope@1"]})
        raise AssertionError("expected ValueError for unknown semantic base")
    except ValueError:
        pass


def test_semantic_binding_file_matches_catalog():
    sys.path.insert(0, str(ROOT / "scripts"))
    import nf_port_catalog as c
    bindings = c.load_semantic_bindings()
    d = _doc()
    declared = d.get("semantic_bindings") or {}
    assert declared.get("schema") == "nf-port-semantic-bindings/1"
    assert declared.get("declared") == len(bindings)
    op_typed = {x["id"]: x["implements"] for x in d["contracts"] if x["id"].startswith("nf.op.") and x.get("implements")}
    assert op_typed == bindings
    for cid, targets in bindings.items():
        assert cid.startswith("nf.op.") and targets
        assert all(t.startswith("nf.asset.") or t.startswith("nf.block.") for t in targets)

