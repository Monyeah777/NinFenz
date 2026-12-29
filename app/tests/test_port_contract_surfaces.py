"""Optional port-contract surfaces on existing production-template and pipeline-graph v2."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]


def _template_doc():
    return json.loads((ROOT / "app/fixtures/production-template/valid/nf-production-template.json").read_text(encoding="utf-8"))


def test_production_template_slot_accepts_optional_contract_and_rejects_bad_id():
    schema = json.loads((ROOT / "app/schema/production-template/nf-production-template.schema.json").read_text(encoding="utf-8"))
    v = Draft202012Validator(schema)
    doc = _template_doc(); doc["slots"][0]["contract"] = "nf.content.brief@1"
    assert list(v.iter_errors(doc)) == []
    bad = copy.deepcopy(doc); bad["slots"][0]["contract"] = "brief"
    assert list(v.iter_errors(bad)) != []


def test_old_template_without_contract_is_still_valid():
    schema = json.loads((ROOT / "app/schema/production-template/nf-production-template.schema.json").read_text(encoding="utf-8"))
    assert list(Draft202012Validator(schema).iter_errors(_template_doc())) == []


def test_graph_v2_optional_port_contract_fields_are_schema_accepted():
    schema = json.loads((ROOT / "app/schema/nf-pipeline-graph-v2.schema.json").read_text(encoding="utf-8"))
    fixture = json.loads((ROOT / "app/fixtures/schema/valid/nf-pipeline-graph-v2/minimal.json").read_text(encoding="utf-8"))
    node = fixture["nodes"][0]; node["provider_ref"] = {"id":"core_op:test"}; node["port_contracts"] = {"in":{},"out":{}}
    assert list(Draft202012Validator(schema).iter_errors(fixture)) == []
