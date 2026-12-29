"""Optional typed ports on nf-plugin-bundle/1; legacy manifests remain valid."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from nf_app import plugin_lifecycle as pl

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "app/schema/plugin_lifecycle/nf-plugin-bundle.schema.json"
BASE = ROOT / "app/fixtures/plugin_lifecycle/bundles/com.nf.export-assistant/1.2.0/plugin.json"


def _base():
    return json.loads(BASE.read_text(encoding="utf-8"))


def _ports():
    return {"provides":[{"port":"out","contract":"nf.test.exported@1","cardinality":"one"}],
            "requires":[{"port":"in","contract":"nf.test.document@1","required":True}]}


def test_legacy_plugin_manifest_still_valid():
    m = _base(); assert not pl.validate_manifest(m)
    assert list(Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).iter_errors(m)) == []


def test_plugin_manifest_with_ports_passes_schema_and_runtime_validator():
    m = _base(); m["ports"] = _ports()
    assert pl.validate_manifest(m) == []
    assert list(Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).iter_errors(m)) == []


def test_plugin_ports_reject_bad_contract_duplicate_and_missing_provides():
    for mutate in (
        lambda m: m["ports"]["provides"][0].__setitem__("contract", "not-a-contract"),
        lambda m: m["ports"]["requires"].append(dict(m["ports"]["requires"][0])),
        lambda m: m["ports"].__setitem__("provides", []),
        lambda m: m["ports"]["requires"][0].__setitem__("cardinality", "sometimes"),
    ):
        m = _base(); m["ports"] = _ports(); mutate(m)
        assert pl.validate_manifest(m)
