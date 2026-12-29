"""Root-level port-contract kernel: schemas and Rust registry wiring."""
from __future__ import annotations

import json
from pathlib import Path
import jsonschema

ROOT = Path(__file__).resolve().parents[2]
PORT = ROOT / "app" / "schema" / "port"
RUST = ROOT / "app" / "core" / "src"


def _validator(stem: str):
    doc = json.loads((PORT / f"{stem}.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(doc)
    return jsonschema.Draft202012Validator(doc)


def _contract(identity="nf.test.a@1", implements=None):
    return {"schema": "nf-port-contract/1", "id": identity, "title": "A", "description": "d", "value_schema": {"type": "object"}, "implements": implements or []}


def _provider():
    return {"schema": "nf-port-provider/1", "id": "op:test", "kind": "core_op", "version": "1",
            "provides": [{"port": "out", "contract": "nf.test.a@1", "required": True, "cardinality": "one"}],
            "requires": []}


def test_port_contract_schema_rejects_bad_identity_and_unknown_field():
    v = _validator("nf-port-contract")
    assert v.is_valid(_contract())
    assert not v.is_valid(_contract("Not-A-Contract"))
    bad = _contract(); bad["extra"] = 1
    assert not v.is_valid(bad)
    bad_desc = _contract(); bad_desc["description"] = ""
    assert not v.is_valid(bad_desc)


def test_port_provider_schema_requires_provides_and_contract_shape():
    v = _validator("nf-port-provider")
    assert v.is_valid(_provider())
    bad = _provider(); bad["provides"] = []
    assert not v.is_valid(bad)
    bad2 = _provider(); bad2["provides"][0]["contract"] = "nf.test.a"
    assert not v.is_valid(bad2)


def test_port_contract_kernel_is_registered_in_core_schema_registry():
    src = (RUST / "schema.rs").read_text(encoding="utf-8")
    for name in ("nf-port-contract", "nf-port-provider"):
        assert f'"{name}"'.strip("'") in src  # name embedded
        assert f'{name}.schema.json' in src
        assert f'../../schema/port/{name}.schema.json' in src
    assert "pub mod port_contract;" in (RUST / "lib.rs").read_text(encoding="utf-8")
    assert "pub fn validate_contract(doc: &Value)" in (RUST / "port_contract.rs").read_text(encoding="utf-8")
    assert "pub fn validate_provider_descriptor(doc: &Value)" in (RUST / "port_contract.rs").read_text(encoding="utf-8")
