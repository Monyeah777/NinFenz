#!/usr/bin/env python
"""V6-04 统一能力注册表生成器（nf-capability-registry/1）。

源：dispatch（经 scripts/nf_tools.py 读）+ protocol/capabilities.json（授权桶）+ CLI 文档。
`--write` 写 app/capability-registry.json 及派生面（nf-tools / CLI help / MCP tools /
TUI 能力目录）；`--check` 逐文件重算挡漂移；`--show NAME` 打一条能力。

单一真源纪律：registry 是契约源；生成面不得手改。registry_digest = 除该字段外
整对象的 canonical sha256（app/cli/nf_app/canonical.py）。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import pprint
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "scripts", ROOT / "app" / "cli"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import nf_tools  # noqa: E402
try:
    from nf_app.canonical import canonical_bytes  # noqa: E402
    from nf_app.capability_contract import validate_instance  # noqa: E402
except ImportError as exc:
    raise SystemExit("缺少 nf_app（app/cli 控制面）；请确认 app/cli/nf_app 在场并可通过 PYTHONPATH 导入后重试") from exc

OUT = ROOT / "app" / "capability-registry.json"
CAPS = ROOT / "protocol" / "capabilities.json"
HELP_OUT = ROOT / "app" / "cli" / "nf_app" / "capability_help_generated.py"
MCP_OUT = ROOT / "app" / "mcp-capability-tools.json"
TUI_OUT = ROOT / "tui" / "_capability_catalog.py"
GOLDEN_WRITE_EXAMPLES = ROOT / "app" / "fixtures" / "capability-golden" / "write-examples.json"
VERSION = "cap-reg-2026-12-20.15"

#: S5：examples 是契约（能过自身 schema；有 output 的会同时过 output schema）。
#: 写入能力的例子要真实执行成本/落盘风险，未核实前留空，由 warnings 明示欠账。
EXAMPLES = {
    "canonical": [{
        "name": "canonical-basic",
        "input": {"value": {"a": 1}},
        "output": {
            "canonical": '{"a":1}',
            "digest": "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862",
        },
    }],
    "capability-get": [{
        "name": "capability-get-assemble-run",
        "input": {"name": "assemble-run"},
    }],
    "capability-registry": [{"name": "capability-registry-all", "input": {}}],
    "capability-list": [{"name": "capability-list-all", "input": {}}],
}

#: CLI 文档里的 "同 X" 继承说明（生成侧只复用登记过的字段，不凭想象补字段）。
REQUEST_ALIASES = nf_tools.REQUEST_ALIASES

#: CLI.md §3 未登记、但 core handler 所需的请求字段（逐条读 Rust 入口得到）。
#: 这里只补字段/必填/类型；不把内部 schema 展开成第二份业务定义。
EXTRA_REQUEST_SPECS = {
    "agent-policy-resolve": {
        "required": ["policy"],
        "properties": {"policy": {"type": "object"}, "profile": {"type": "string"},
                       "session": {"type": "string"}},
    },
    "agent-report-v2": {
        "required": ["draft"],
        "properties": {"draft": {"type": "object"}, "policy": {"type": "object"},
                       "profile": {"type": "string"}, "out_dir": {"type": "string"},
                       "title": {"type": "string"},
                       "module": {"type": "object",
                                  "properties": {"id": {"type": "string"},
                                                 "version": {"type": "string"}}},
                       "inputs": {"type": "object"}},
    },
    "ai-plan": {
        "required": ["project_id", "sections"],
        "properties": {"project_id": {"type": "string"},
                       "sections": {"type": "array", "minItems": 1, "items": {}},
                       "id": {"type": "string"}, "model": {"type": "string"},
                       "params": {"type": "object"}, "seed": {"type": "integer"}},
    },
    "ai-run-verify": {"required": ["run"], "properties": {"run": {"type": "object"}}},
    "build-journal": {
        "required": [],
        "anyOf": [{"required": ["journal"]}, {"required": ["result"]}],
        "properties": {"journal": {"type": "object"}, "result": {"type": "object"}},
    },
    "build-why": {
        "required": ["old_graph", "new_graph"],
        "properties": {"old_graph": {"type": "object"}, "new_graph": {"type": "object"}},
    },
    "compose-render": {
        "required": ["composition"],
        "properties": {"composition": {"type": "object"}, "fragments": {"type": "array"},
                       "values": {"type": "object"}},
    },
    "compose-validate": {
        "required": ["composition"],
        "properties": {"composition": {"type": "object"}, "fragments": {"type": "array"}},
    },
    "contract-compile": {
        "required": ["spec"],
        "properties": {"spec": {"type": "object"}, "protocol": {"type": "object"}},
    },
    "contract-explain": {
        "required": [],
        "anyOf": [{"required": ["result"]}, {"required": ["contract"]}],
        "properties": {"result": {"type": "object"}, "contract": {"type": "object"},
                       "values": {"type": "object"}},
    },
    "contract-solve": {
        "required": ["contract"],
        "properties": {"contract": {"type": "object"}, "values": {"type": "object"}},
    },
    "fragment-validate": {"required": ["fragment"], "properties": {"fragment": {"type": "object"}}},
    "iade-claim-create": {
        "required": ["home", "document_id", "block_id", "text"],
        "properties": {"home": {"type": "string"}, "document_id": {"type": "string"},
                       "block_id": {"type": "string"}, "text": {"type": "string"},
                       "evidence_refs": {"type": "array", "items": {"type": "string"}},
                       "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                       "created_at": {"type": "string"}},
    },
    "iade-claim-list": {
        "required": ["home"],
        "properties": {"home": {"type": "string"}, "document_id": {"type": "string"}},
    },
    "iade-claim-update": {
        "required": ["home", "id"],
        "properties": {"home": {"type": "string"}, "id": {"type": "string"},
                       "text": {"type": "string"},
                       "status": {"type": "string", "enum": ["candidate", "supported",
                                                              "disputed", "rejected"]},
                       "evidence_refs": {"type": "array", "items": {"type": "string"}},
                       "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                       "created_at": {"type": "string"}},
    },
    "iade-rename-document": {
        "required": ["home", "document_id", "name"],
        "properties": {"home": {"type": "string"}, "document_id": {"type": "string"},
                       "name": {"type": "string"}, "created_at": {"type": "string"}},
    },
    "iade-workbench-graph": {
        "required": ["home"],
        "properties": {"home": {"type": "string"}, "created_at": {"type": "string"},
                       "include_evidence": {"type": "boolean"}},
    },
    "macro-plan": {"required": ["macro"], "properties": {"macro": {"type": "object"}}},
    "macro-validate": {"required": ["macro"], "properties": {"macro": {"type": "object"}}},
    "source-add": {
        "required": ["text"],
        "properties": {"text": {"type": "string"}, "id": {"type": "string"},
                       "title": {"type": "string"}, "fetched_at": {"type": "integer"},
                       "status": {"type": "string"}, "url": {"type": "string"},
                       "license": {"type": "string"}},
    },
    "source-chain-build": {
        "required": ["sources"],
        "properties": {"sources": {"type": "array", "items": {"type": "object"}}},
    },
    "source-chain-verify": {"required": ["chain"], "properties": {"chain": {"type": "object"}}},
    "source-verify": {"required": ["source"], "properties": {"source": {"type": "object"}}},
    "workbench-assemble-v2": {
        "required": ["draft"],
        "properties": {"draft": {"type": "object"},
                       "module": {"type": "object",
                                  "properties": {"id": {"type": "string"},
                                                 "version": {"type": "string"}}},
                       "inputs": {"type": "object"}},
    },
    "workbench-graph": {
        "required": ["home"],
        "properties": {"home": {"type": "string"}, "created_at": {"type": "string"},
                       "include_evidence": {"type": "boolean"}},
    },
    # V6-21 对象类型可视化建模器（Rust op，object_type.rs）：字段按 core handler 实读。
    "object-type-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1}},
    },
    "object-type-show": {
        "required": ["root", "id"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "minLength": 1},
                       "version": {"type": "string"}},
    },
    "object-type-validate": {
        "required": ["type"],
        "properties": {"type": {"type": "object"}},
    },
    "object-type-register": {
        "required": ["root", "type", "confirm"],
        "properties": {"root": {"type": "string", "minLength": 1}, "type": {"type": "object"},
                       "confirm": {"type": "boolean"}, "at": {"type": "string"},
                       "by": {"type": "string"}},
    },
    "object-instance-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1}, "type_id": {"type": "string"}},
    },
    "object-instance-show": {
        "required": ["root", "id"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "minLength": 1}},
    },
    "object-instance-validate": {
        "required": ["fields"],
        "anyOf": [{"required": ["type"]}, {"required": ["type_id"]}],
        "properties": {"root": {"type": "string"}, "type": {"type": "object"},
                       "type_id": {"type": "string"}, "type_version": {"type": "string"},
                       "fields": {"type": "object"}, "id": {"type": "string"},
                       "defer_refs": {"type": "boolean"}},
    },
    "object-instance-save": {
        "required": ["root", "type_id", "fields", "confirm"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "type_id": {"type": "string", "minLength": 1},
                       "fields": {"type": "object"}, "id": {"type": "string"},
                       "type_version": {"type": "string"}, "upgrade": {"type": "boolean"},
                       "if_match_digest": {"type": "string"}, "defer_refs": {"type": "boolean"},
                       "seed": {"type": "string"}, "confirm": {"type": "boolean"},
                       "at": {"type": "string"}, "by": {"type": "string"}},
    },
    "object-instance-export": {
        "required": ["root", "id", "out", "confirm"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "minLength": 1},
                       "out": {"type": "string", "minLength": 1},
                       "confirm": {"type": "boolean"}, "at": {"type": "string"},
                       "by": {"type": "string"}},
    },
    "object-instance-delete": {
        "required": ["root", "id", "confirm"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "minLength": 1},
                       "confirm": {"type": "boolean"}, "if_match_digest": {"type": "string"},
                       "at": {"type": "string"}, "by": {"type": "string"}},
    },
    "object-instance-search": {
        "required": ["root", "query"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "query": {"type": "string", "minLength": 1},
                       "type_id": {"type": "string"}, "field": {"type": "string"},
                       "limit": {"type": "integer", "minimum": 1, "maximum": 1000}},
    },
    "object-instance-revalidate": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1}, "type_id": {"type": "string"}},
    },
    "object-export-verify": {
        "required": ["export"],
        "properties": {"export": {"type": "object"}, "type": {"type": "object"},
                       "root": {"type": "string"}},
    },
    # V6-22 数据槽位（Dataset Slot）：字段按 core dataset.rs handler 实读。
    "dataset-contract-validate": {"required": ["contract"], "properties": {"contract": {"type": "object"}}},
    "dataset-contract-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "dataset-contract-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "version": {"type": "string"}}},
    "dataset-validate": {"required": ["text"], "anyOf": [{"required": ["contract"]}, {"required": ["contract_id"]}], "properties": {"root": {"type": "string"}, "contract": {"type": "object"}, "contract_id": {"type": "string"}, "contract_version": {"type": "string"}, "text": {"type": "string"}, "format": {"enum": ["csv", "json"]}, "source_name": {"type": "string"}, "slot": {"type": "string"}}},
    "dataset-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "dataset-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string"}, "contract_id": {"type": "string"}}},
    "dataset-verify": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "text": {"type": "string"}}},
    "dataset-slot-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "dataset-slot-show": {"required": ["root", "slot"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string", "minLength": 1}}},
    "dataset-binding-validate": {"required": ["root", "binding"], "properties": {"root": {"type": "string", "minLength": 1}, "binding": {"type": "object"}, "dataset_id": {"type": "string"}}},
    "dataset-binding-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string"}}},
    "dataset-binding-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "dataset-swap-preview": {"required": ["root", "slot", "dataset_id"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string", "minLength": 1}, "dataset_id": {"type": "string", "minLength": 1}}},
    "dataset-reassemble": {"required": ["root", "slot"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string", "minLength": 1}, "dataset_id": {"type": "string"}, "binding_ids": {"type": "array", "items": {"type": "string"}}, "compare_to_dataset_id": {"type": "string"}}},
    "dataset-manifest": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "dataset-order-view": {"required": ["root", "order"], "properties": {"root": {"type": "string", "minLength": 1}, "order": {"type": "object"}}},
    "dataset-output-show": {"required": ["root", "output_digest"], "properties": {"root": {"type": "string", "minLength": 1}, "output_digest": {"type": "string", "minLength": 1}}},
    "dataset-contract-register": {"required": ["root", "contract", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "contract": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "dataset-import": {"required": ["root", "contract_id", "text", "slot", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "contract_id": {"type": "string", "minLength": 1}, "contract_version": {"type": "string"}, "text": {"type": "string"}, "format": {"enum": ["csv", "json"]}, "source_name": {"type": "string"}, "slot": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "mapping-validate": {"required": ["mapping"], "properties": {"mapping": {"type": "object"}, "root": {"type": "string"}, "contract_id": {"type": "string"}, "contract_version": {"type": "string"}, "contract": {"type": "object"}}},
    "mapping-save": {"required": ["root", "mapping", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "mapping": {"type": "object"}, "confirm": {"type": "boolean"}, "contract_id": {"type": "string"}, "contract_version": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "mapping-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "contract_id": {"type": "string"}}},
    "mapping-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "version": {"type": "integer"}}},
    "mapping-preview": {"required": ["root", "text"], "properties": {"root": {"type": "string", "minLength": 1}, "text": {"type": "string"}, "format": {"type": "string"}, "source_name": {"type": "string"}, "slot": {"type": "string"}, "mapping_id": {"type": "string"}, "mapping_version": {"type": "integer"}, "mapping": {"type": "object"}, "recipe": {"type": "object"}, "template": {"type": "object"}, "default_mapping": {"type": "object"}}},
    "mapping-apply": {"required": ["root", "text", "slot", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "text": {"type": "string"}, "format": {"type": "string"}, "source_name": {"type": "string"}, "slot": {"type": "string", "minLength": 1}, "mapping_id": {"type": "string"}, "mapping_version": {"type": "integer"}, "recipe": {"type": "object"}, "template": {"type": "object"}, "default_mapping": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "mapping-archive": {"required": ["root", "order", "mapping_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "order": {"type": "object"}, "mapping_id": {"type": "string", "minLength": 1}, "mapping_version": {"type": "integer"}, "slot": {"type": "string"}, "dataset_id": {"type": "string"}, "source_header_digest": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "mapping-order-view": {"required": ["root", "order"], "properties": {"root": {"type": "string", "minLength": 1}, "order": {"type": "object"}}},
    # V6-29 交付形态注册表（nf-delivery-form/1 · nf-delivery-form-check/1）：只读 4 op，字段按 core delivery_form.rs handler 实读（无写 op）。
    "form-list": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}}},
    "form-show": {"required": ["id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "version": {"type": "string"}}},
    "form-validate": {"required": ["form"], "properties": {"form": {"type": "object"}}},
    "form-check": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}, "form": {"type": "object"}, "id": {"type": "string", "minLength": 1}, "version": {"type": "string"}, "delivery": {"type": "object"}, "units": {"type": "array"}, "formats": {"type": "array", "items": {"type": "string"}}}},
    # V6-30 同源多形投影（nf-projection-graph/1 · nf-projection-impact/1）：字段按 core projection_graph.rs handler 实读。
    "projection-validate": {"required": ["graph"], "properties": {"graph": {"type": "object"}, "root": {"type": "string", "minLength": 1}}},
    "projection-create": {"required": ["root", "graph", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "graph": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "projection-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "digest": {"type": "string"}}},
    "projection-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "projection-history": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "projection-impact": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "projection-reproject": {"required": ["root", "id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "expect_projection_digest": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "projection-tweak": {"required": ["root", "id", "placement_id", "tweak", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "placement_id": {"type": "string", "minLength": 1}, "tweak": {"type": "object"}, "prefix": {"type": "string"}, "suffix": {"type": "string"}, "label": {"type": "string"}, "emphasis": {"type": "string"}, "confirm": {"type": "boolean"}, "expect_projection_digest": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "projection-reset": {"required": ["root", "id", "placement_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "placement_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "expect_projection_digest": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-35 形态投影声明（nf-projection-spec/1）：字段按 core projection_spec.rs handler 实读。
    "projection-spec-validate": {"required": ["spec"], "properties": {"spec": {"type": "object"}, "root": {"type": "string", "minLength": 1}}},
    "projection-spec-show": {"required": [], "anyOf": [{"required": ["spec"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "spec": {"type": "object"}}},
    "projection-spec-list": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}}},
    "projection-spec-preview": {"required": ["root", "spec"], "properties": {"root": {"type": "string", "minLength": 1}, "spec": {"type": "object"}, "sources": {"type": "array", "items": {"type": "object"}}, "source_graph": {"type": "string", "minLength": 1}, "title": {"type": "string"}, "graph_id": {"type": "string"}}},
    "projection-spec-apply": {"required": ["root", "spec", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "spec": {"type": "object"}, "sources": {"type": "array", "items": {"type": "object"}}, "source_graph": {"type": "string", "minLength": 1}, "graph_id": {"type": "string"}, "title": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "dataset-slot-save": {"required": ["root", "slot", "contract_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string", "minLength": 1}, "contract_id": {"type": "string", "minLength": 1}, "contract_version": {"type": "string"}, "dataset_id": {"type": "string"}, "title": {"type": "string"}, "required": {"type": "boolean"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "dataset-binding-save": {"required": ["root", "binding", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "binding": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "dataset-swap": {"required": ["root", "slot", "dataset_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string", "minLength": 1}, "dataset_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "dataset-output-save": {"required": ["root", "slot", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string", "minLength": 1}, "dataset_id": {"type": "string"}, "binding_ids": {"type": "array", "items": {"type": "string"}}, "out": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "number-validate": {"required": [], "anyOf": [{"required": ["formula"]}, {"required": ["node"]}], "properties": {"root": {"type": "string"}, "formula": {"type": "object"}, "node": {"type": "object"}, "name": {"type": "string"}, "slot": {"type": "string"}, "dataset_id": {"type": "string"}}},
    "number-eval": {"required": ["root"], "anyOf": [{"required": ["formula"]}, {"required": ["node"]}], "properties": {"root": {"type": "string", "minLength": 1}, "formula": {"type": "object"}, "node": {"type": "object"}, "name": {"type": "string"}, "description": {"type": "string"}, "slot": {"type": "string"}, "dataset_id": {"type": "string"}}},
    "number-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "number-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "slot": {"type": "string"}}},
    "number-trace": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "value_digest": {"type": "string"}, "computed_digest": {"type": "string"}}},
    "number-save": {"required": ["root", "confirm"], "anyOf": [{"required": ["formula"]}, {"required": ["node"]}], "properties": {"root": {"type": "string", "minLength": 1}, "formula": {"type": "object"}, "node": {"type": "object"}, "name": {"type": "string"}, "description": {"type": "string"}, "slot": {"type": "string"}, "dataset_id": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "number-render": {"required": ["root", "out_dir", "markdown", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "out_dir": {"type": "string", "minLength": 1}, "markdown": {"type": "string"}, "formats": {"type": "array", "items": {"enum": ["md", "html", "docx"]}}, "title": {"type": "string"}, "dataset_id": {"type": "string"}, "manifest": {"type": "boolean"}, "confirm": {"type": "boolean"}}},
    # V6-24 数据陈旧标记（nf-data-stale/1）：字段按 core data_stale.rs handler 实读。
    "stale-check": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "outputs": {"type": "array", "items": {"type": "string", "minLength": 1}}}},
    "stale-preflight": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "outputs": {"type": "array", "items": {"type": "string", "minLength": 1}}}},
    "stale-show": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string"}}},
    "stale-recompute": {"required": ["root", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "outputs": {"type": "array", "items": {"type": "string", "minLength": 1}}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}, "expect_report_digest": {"type": "string"}}},
    "stale-ignore": {"required": ["root", "confirm", "by"], "properties": {"root": {"type": "string", "minLength": 1}, "outputs": {"type": "array", "items": {"type": "string", "minLength": 1}}, "confirm": {"type": "boolean"}, "by": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "note": {"type": "string"}}},
    # V6-26 要点单元（nf-point-unit/1 · nf-point-view/1 · nf-point-usage/1）：字段按 core point_unit.rs handler 实读。
    "point-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "query": {"type": "string"}, "label": {"type": "string"}}},
    "point-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "version": {"type": "integer", "minimum": 1}}},
    "point-usage": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "point_id": {"type": "string", "minLength": 1}}},
    "point-view-show": {"required": ["root"], "anyOf": [{"required": ["id"]}, {"required": ["point_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "point_id": {"type": "string", "minLength": 1}}},
    "point-create": {"required": ["root", "title", "statement", "source", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "title": {"type": "string", "minLength": 1}, "statement": {"type": "string", "minLength": 1}, "labels": {"type": "array", "items": {"type": "string", "minLength": 1}}, "source": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}, "note": {"type": "string"}}},
    "point-edit": {"required": ["root", "id", "if_match_digest", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "if_match_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"}, "title": {"type": "string", "minLength": 1}, "statement": {"type": "string", "minLength": 1}, "labels": {"type": "array", "items": {"type": "string", "minLength": 1}}, "source": {"type": "object"}, "note": {"type": "string"}, "rerender": {"type": "boolean"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "point-view-create": {"required": ["root", "form", "point_id", "bind", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "form": {"enum": ["longform", "card", "qa"]}, "point_id": {"type": "string", "minLength": 1}, "bind": {"type": "object"}, "view_template": {"type": "object"}, "question": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "point-render": {"required": ["root", "confirm"], "anyOf": [{"required": ["view_id"]}, {"required": ["point_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "view_id": {"type": "string", "minLength": 1}, "point_id": {"type": "string", "minLength": 1}, "form": {"enum": ["longform", "card", "qa"]}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-25 长度预算槽位（nf-length-budget/1 + nf-length-check/1）：字段按 core length_budget.rs handler 实读。
    "length-budget-build": {"anyOf": [{"required": ["budget"]}, {"required": ["spec"]}], "properties": {"budget": {"type": "object"}, "spec": {"type": "object"}}},
    "length-check": {"anyOf": [{"required": ["budget"]}, {"required": ["spec"]}], "properties": {"budget": {"type": "object"}, "spec": {"type": "object"}, "contents": {"type": "object"}, "target": {"type": "object"}}},
    "length-verify": {"required": ["report"], "anyOf": [{"required": ["budget"]}, {"required": ["spec"]}], "properties": {"report": {"type": "object"}, "budget": {"type": "object"}, "spec": {"type": "object"}, "contents": {"type": "object"}, "target": {"type": "object"}}},
    "length-budget-save": {"required": ["root", "confirm"], "anyOf": [{"required": ["budget"]}, {"required": ["spec"]}], "properties": {"root": {"type": "string", "minLength": 1}, "budget": {"type": "object"}, "spec": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "length-spec-budget-set": {"required": ["root", "spec_path", "patch", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "spec_path": {"type": "string", "minLength": 1}, "patch": {"type": "array", "items": {"type": "object"}}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-27 量纲与数值格式（nf-quantity/1）：字段按 core quantity.rs handler 实读（只读 validate/parse/units/locales/date；render 可落盘归写面）。
    "quantity-validate": {"required": [], "anyOf": [{"required": ["quantity"]}, {"required": ["value", "unit", "precision", "locale"]}, {"required": ["items"]}], "properties": {"value": {"description": "canonical decimal 字符串；非法类型由 core 拒 NF-QTY-018"}, "unit": {"type": "string", "minLength": 1}, "precision": {"type": "object"}, "locale": {"type": "string", "minLength": 1}, "dimension": {"type": "string"}, "quantity": {"type": "object"}, "items": {"type": "array", "items": {"type": "object"}}}},
    "quantity-parse": {"required": ["display", "locale"], "properties": {"display": {"type": "string", "minLength": 1}, "locale": {"type": "string", "minLength": 1}, "rounding": {"enum": ["half_up", "half_even", "half_down", "truncate"]}, "scale": {"enum": ["decimal", "percent"]}, "batch": {"type": "integer", "minimum": 1, "maximum": 10000}}},
    "quantity-units": {"required": [], "properties": {"dimension": {"type": "string", "minLength": 1, "description": "可选：只回该量纲的单位（如 mass/length/force）"}}},
    "quantity-locales": {"required": [], "properties": {"locale": {"type": "string", "minLength": 1, "description": "可选：只回该 locale 的格式表"}}},
    "quantity-date": {"required": ["value", "locale"], "properties": {"value": {"type": "string", "minLength": 1}, "locale": {"type": "string", "minLength": 1}}},
    "quantity-render": {"required": [], "anyOf": [{"required": ["quantity"]}, {"required": ["value", "unit", "precision", "locale"]}], "properties": {"quantity": {"type": "object"}, "value": {"type": "string"}, "unit": {"type": "string"}, "precision": {"type": "object"}, "locale": {"type": "string"}, "dimension": {"type": "string"}, "targets": {"type": "array", "items": {"enum": ["md", "html", "docx", "pdf", "card", "qa"]}}, "title": {"type": "string"}, "out_dir": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}}},
    # Phase1 V7 只读垂直切片（desktop/src/core/v7_readonly_ops.py；CLI.md §3 未登记，
    # 字段按 nf_app 引擎函数实读 + handler；全部 side_effect=none；root 为数据根路径）。
    "production-template-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "status": {"type": "string", "enum": ["draft", "locked"]},
                       "name": {"type": "string"}},
    },
    "production-series-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "name": {"type": "string"}},
    },
    "order-batch-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1}},
    },
    "order-branch-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "main": {"type": "string"},
                       "state": {"type": "string",
                                 "enum": ["active", "adopted", "discarded", "superseded"]}},
    },
    "delivery-receipt-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "order": {"type": "string"}},
    },
    "delivery-spec-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1}},
    },
    "plugin-debug-capabilities": {
        "required": [],
        "properties": {"root": {"type": "string",
                                   "description": "可选：兼容同族 --root 选项；capabilities 为静态清单，不读盘"}},
    },
    "plugin-debug-sessions": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1}},
    },
}
#: Phase1 第二批 V7 只读 root-only list op（handler: desktop/src/core/v7_readonly_ops.py::_ROOT_LIST_OPS）。
_V7_ROOT_LIST_OPS = (
    "multiform-export-list",
    "failure-diagnose-list",
    "human-log-list",
    "verify-only-list",
    "build-receipt-list",
    "saved-view-list",
    "task-thread-list",
    "undo-tree-list",
    "workspace-layout-list",
    "source-coloring-list",
    "context-budget-list",
    "handoff-list",
    "permission-list",
    "provider-trial-list",
    "clarification-box-list",
    "ai-task-board-list",
    "assembly-report-list",
    "preservation-archive-list",
    "release-note-list",
    "evidence-snapshot-list",
    "recipe-pack-list",
    "review-pack-list",
    "style-pack-list",
    "data-source-list",
    "slot-candidates-list",
    "version-matrix-list",
    "fact-conflict-list",
    "recipe-composition-list",
    "recipe-variant-list",
    "conditional-route-list",
    "repair-list",
    "recipe-change-impact-list",
    "run-replay-list",
    "recipe-standoff-list",
    "param-snippet-list",
    "shared-block-list",
    "content-branch-list",
    "outline-list",
    "duplicate-list",
    "order-merge-list",
    "order-freeze-list",
    "watch-list",
    "i18n-list",
    "change-set-list",
)
for _v7_op in _V7_ROOT_LIST_OPS:
    EXTRA_REQUEST_SPECS[_v7_op] = {"required": ["root"],
                                   "properties": {"root": {"type": "string", "minLength": 1}}}
#: 已登记 op 中，CLI.md 的简写（斜杠备选、对象字面量、+ 继承）不能由通用解析器
#: 精确还原的：按 core handler 的实读补正。仍以 registry 为唯一输出源。
DOCUMENTED_SCHEMA_OVERRIDES = {
    # V6-22 数据槽位互操作：order-can-build / run-lock-build 可选 datasets[]（nf-dataset/1 对象 → 摘要进报告/锁）
    "order-can-build": {
        "required": ["order", "plan"],
        "properties": {
            "order": {"type": "object"},
            "plan": {"type": "object"},
            "inventory": {"type": "object"},
            "max_nodes": {"type": "integer"},
            "datasets": {"type": "array", "items": {"type": "object"}},
            "stale": {"type": "object", "description": "V6-24 nf-data-stale/1 报告：stale/unknown 计入 blockers（verdict=cannot_build）"},
            "length": {"type": "object", "description": "V6-25 nf-length-check/1 或 nf-length-verify/1：violations/unknown/stale/invalid 计入 blockers；na（无预算）不拦"},
            "root": {"type": "string", "minLength": 1, "description": "V6-29 数据根：用于解析订单 delivery_form 的注册表/snapshot（缺省用归档 snapshot）"},
            "delivery": {"type": "object", "description": "V6-29 交付单元清单 {units:[id|{id,kind?}], formats:[...]}；订单已选 delivery_form 而缺它 → blocker delivery_form_missing；违规逐条 blocker；修后 can_build"},
        },
    },
    # V6-29 交付形态必选：order-new 新增 delivery_form/root/legacy（缺 delivery_form 且非 legacy → NF-DF-007）
    "order-new": {
        "required": ["id", "title", "at"],
        "properties": {
            "id": {"type": "string"}, "title": {"type": "string"}, "at": {"type": "string"},
            "actor": {"type": "string"}, "patch": {"type": "object"},
            "root": {"type": "string", "minLength": 1, "description": "V6-29 数据根：按注册表解析 delivery_form"},
            "delivery_form": {"type": ["string", "object"], "description": "V6-29 必选：已注册 form id 或 {id,version?,form_digest?}；归档 id/version/form_digest/source/snapshot"},
            "legacy": {"type": "boolean", "description": "仅兼容旧调用方：显式创建无 delivery_form 的 legacy 单（预检保持旧语义）"},
        },
    },
    # V6-29 from-proposal 可选 delivery_form（--form）与 root
    "order-from-proposal": {
        "required": ["proposal", "id", "at"],
        "properties": {
            "proposal": {"type": "object"}, "id": {"type": "string"}, "at": {"type": "string"},
            "actor": {"type": "string"}, "title": {"type": "string"}, "sample": {"type": "string"},
            "spec": {"type": "object"},
            "root": {"type": "string", "minLength": 1},
            "delivery_form": {"type": ["string", "object"], "description": "V6-29：已注册 form 选择（归档 id/version/form_digest/snapshot）；缺省=旧调用方显式 legacy"},
        },
    },
    # V6-30 同源多形投影：projection-tweak 的 tweak 是对象（CLI.md 行内 {..} 说明会被文档解析误当 string）→ 按 core handler 补正。
    "projection-tweak": {
        "required": ["root", "id", "placement_id", "tweak", "confirm"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1},
            "placement_id": {"type": "string", "minLength": 1},
            "tweak": {"type": "object", "description": "tweak 对象：prefix?/suffix?/label?/emphasis?(strong|em)；非空；不允许其他字段（NF-PRJ-010）"},
            "prefix": {"type": "string"}, "suffix": {"type": "string"}, "label": {"type": "string"},
            "emphasis": {"enum": ["strong", "em"]},
            "confirm": {"type": "boolean"}, "expect_projection_digest": {"type": "string"},
            "at": {"type": "string"}, "by": {"type": "string"},
        },
    },
    # V6-31 长文→图文卡片（nf-card-rule/deck/diff/operation）：字段按 core card_deck.rs handler 实读；tweak 是对象不是 string。
    "card-rule-list": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}}},
    "card-rule-show": {"required": ["id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "card-rule-validate": {"required": ["rule"], "properties": {"rule": {"type": "object"}, "root": {"type": "string", "minLength": 1}}},
    "card-rule-save": {"required": ["root", "rule", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "rule": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "card-validate": {"required": ["deck"], "properties": {"deck": {"type": "object"}, "root": {"type": "string", "minLength": 1}}},
    "card-project": {"required": ["root", "graph_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "graph_id": {"type": "string", "minLength": 1}, "rule_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "card-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "digest": {"type": "string"}}},
    "card-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "card-history": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "card-diff": {"required": ["root", "from_id", "to_id"], "properties": {"root": {"type": "string", "minLength": 1}, "from_id": {"type": "string", "minLength": 1}, "from_digest": {"type": "string"}, "to_id": {"type": "string", "minLength": 1}, "to_digest": {"type": "string"}}},
    "card-reproject": {"required": ["root", "id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "rule_id": {"type": "string", "minLength": 1}, "expect_deck_digest": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "card-tweak": {"required": ["root", "id", "card_id", "tweak", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "card_id": {"type": "string", "minLength": 1}, "tweak": {"type": "object", "description": "tweak 对象：title?(≤160)/body?(≤4000)/prefix?/suffix?(≤200)/emphasis?(strong|em)；非空；不允许其他字段（NF-CDR-010）"}, "title": {"type": "string"}, "body": {"type": "string"}, "prefix": {"type": "string"}, "suffix": {"type": "string"}, "emphasis": {"enum": ["strong", "em"]}, "confirm": {"type": "boolean"}, "expect_deck_digest": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "card-reset": {"required": ["root", "id", "card_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "card_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "expect_deck_digest": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-32 长文→问答（nf-qa-rule/set/source-map/operation）：字段按 core qa_set.rs handler 实读。
    "qa-rule-list": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}}},
    "qa-rule-show": {"required": ["id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "qa-rule-validate": {"required": ["rule"], "properties": {"rule": {"type": "object"}, "root": {"type": "string", "minLength": 1}}},
    "qa-rule-save": {"required": ["root", "rule", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "rule": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "qa-validate": {"required": ["set"], "properties": {"set": {"type": "object"}, "root": {"type": "string", "minLength": 1}}},
    "qa-generate": {"required": ["root", "graph_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "graph_id": {"type": "string", "minLength": 1}, "rule_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "qa-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "digest": {"type": "string"}}},
    "qa-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "qa-history": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "qa-source-map": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "digest": {"type": "string"}}},
    "qa-confirm": {"required": ["root", "id", "item_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "item_id": {"type": "string", "minLength": 1}, "note": {"type": "string"}, "expect_set_digest": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "qa-edit": {"required": ["root", "id", "item_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "item_id": {"type": "string", "minLength": 1}, "question": {"type": "string"}, "answer": {"type": "string"}, "note": {"type": "string"}, "expect_set_digest": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "qa-delete": {"required": ["root", "id", "item_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "item_id": {"type": "string", "minLength": 1}, "note": {"type": "string"}, "expect_set_digest": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "qa-reproject": {"required": ["root", "id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "rule_id": {"type": "string", "minLength": 1}, "expect_set_digest": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-33 形态间一致性检查（nf-consistency-policy/report）：字段按 core consistency.rs handler 实读。
    "consistency-policy-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "consistency-policy-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "consistency-policy-validate": {"required": ["policy"], "properties": {"root": {"type": "string", "minLength": 1}, "policy": {"type": "object"}}},
    "consistency-policy-save": {"required": ["root", "policy", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "policy": {"type": "object"}, "confirm": {"type": "boolean"}, "replace": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "consistency-check": {"required": ["root", "policy_id"], "properties": {"root": {"type": "string", "minLength": 1}, "policy_id": {"type": "string", "minLength": 1}, "artifacts": {"type": "object"}}},
    "consistency-report-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "consistency-report-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "consistency-report-verify": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "report": {"type": "object"}}},
    "consistency-report-save": {"required": ["root", "report", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-34 形态模板与样例（nf-form-template/1 · nf-form-sample/1）：字段按 core form_templates.rs handler 实读。
    "form-template-list": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}}},
    "form-template-show": {"required": ["id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "version": {"type": "string"}}},
    "form-template-validate": {"required": ["template"], "properties": {"root": {"type": "string", "minLength": 1}, "template": {"type": "object"}}},
    "form-template-start": {"required": ["root", "template_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "template_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "id": {"type": "string", "minLength": 1}, "title": {"type": "string"}, "at": {"type": "string"}, "actor": {"type": "string"}, "version": {"type": "string"}}},
    "form-sample-list": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}}},
    "form-sample-show": {"required": ["id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "form-sample-validate": {"required": ["sample"], "properties": {"root": {"type": "string", "minLength": 1}, "sample": {"type": "object"}}},
    "form-sample-verify": {"required": ["id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "form-sample-open": {"required": ["root", "id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}}},
    "form-sample-export": {"required": ["id", "format", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "format": {"type": "string", "minLength": 1}, "out_dir": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "title": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-36 按形态起步（nf-start-state/1）：字段按 core start_state.rs handler 实读；options 只读；new/choose/back/start 写需 confirm。
    "start-options": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}}},
    "start-show": {"required": ["root", "id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "start-new": {"required": ["root", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "id": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "actor": {"type": "string"}}},
    "start-choose": {"required": ["root", "id", "form_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "form_id": {"type": "string", "minLength": 1}, "form_version": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "actor": {"type": "string"}}},
    "start-back": {"required": ["root", "id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "actor": {"type": "string"}}},
    "start-start": {"required": ["root", "id", "kind", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "kind": {"type": "string", "enum": ["sample", "template", "blank"]}, "sample_id": {"type": "string", "minLength": 1}, "template_id": {"type": "string", "minLength": 1}, "title": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "at": {"type": "string"}, "actor": {"type": "string"}}},
    # V6-37 形态专用预览（nf-form-preview/1 · verify/source）：字段按 core preview.rs handler 实读；4 op 全只读（side_effect=none、免 consent）。
    "preview-build": {"required": [], "anyOf": [{"required": ["artifact"]}, {"required": ["artifact_kind", "artifact_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "artifact": {"type": "object"}, "artifact_kind": {"enum": ["projection_graph", "card_deck", "qa_set"]}, "artifact_id": {"type": "string", "minLength": 1}, "artifact_digest": {"type": "string"}, "form_id": {"type": "string", "minLength": 1}, "format": {"enum": ["md", "html", "json"]}, "page_capacity": {"type": "integer", "minimum": 1, "maximum": 50}}},
    "preview-show": {"required": [], "anyOf": [{"required": ["artifact"]}, {"required": ["root", "artifact_kind", "artifact_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "artifact": {"type": "object"}, "artifact_kind": {"enum": ["projection_graph", "card_deck", "qa_set"]}, "artifact_id": {"type": "string", "minLength": 1}, "artifact_digest": {"type": "string"}, "form_id": {"type": "string", "minLength": 1}, "format": {"enum": ["md", "html", "json"]}, "page_capacity": {"type": "integer", "minimum": 1, "maximum": 50}}},
    "preview-verify": {"required": ["preview"], "properties": {"preview": {"type": "object"}, "root": {"type": "string", "minLength": 1}, "artifact": {"type": "object"}, "artifact_kind": {"enum": ["projection_graph", "card_deck", "qa_set"]}, "artifact_id": {"type": "string", "minLength": 1}, "artifact_digest": {"type": "string"}}},
    "preview-source": {"required": ["preview"], "anyOf": [{"required": ["item_id"]}, {"required": ["anchor"]}], "properties": {"preview": {"type": "object"}, "root": {"type": "string", "minLength": 1}, "item_id": {"type": "string", "minLength": 1}, "anchor": {"type": "string", "minLength": 1}}},
    # V6-38 输入指纹锁（nf-input-fingerprint-lock/1 · diff · verify）：字段按 core input_lock.rs handler 实读；read 4 + write save 1。
    "input-lock-build": {"required": [], "anyOf": [{"required": ["order"]}, {"required": ["order_id"]}, {"required": ["inputs"]}], "properties": {"root": {"type": "string", "minLength": 1}, "order": {"type": "object"}, "order_id": {"type": "string", "minLength": 1}, "inputs": {"type": "array", "items": {"type": "object"}}, "texts": {"type": "object"}, "run_ref": {"type": "string"}, "at": {"type": "string"}, "order_ref": {"type": "string"}, "order_revision": {"type": "integer"}}},
    "input-lock-show": {"required": [], "anyOf": [{"required": ["lock"]}, {"required": ["order_id"]}, {"required": ["run_dir"]}, {"required": ["lock_path"]}], "properties": {"root": {"type": "string", "minLength": 1}, "lock": {"type": "object"}, "order_id": {"type": "string", "minLength": 1}, "run_dir": {"type": "string", "minLength": 1}, "lock_path": {"type": "string", "minLength": 1}, "lock_digest": {"type": "string"}}},
    "input-lock-verify": {"required": ["lock"], "properties": {"lock": {"type": "object"}, "root": {"type": "string", "minLength": 1}, "order": {"type": "object"}, "order_id": {"type": "string", "minLength": 1}, "texts": {"type": "object"}}},
    "input-lock-diff": {"required": ["from_lock", "to_lock"], "properties": {"from_lock": {"type": "object"}, "to_lock": {"type": "object"}}},
    "input-lock-save": {"required": ["root", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "lock": {"type": "object"}, "order": {"type": "object"}, "order_id": {"type": "string", "minLength": 1}, "texts": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-39 重建验证（nf-rebuild-report/1 · verify · save · list）：字段按 core rebuild.rs handler 实读；read 4 + write save 1。
    "rebuild-verify": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "order_id": {"type": "string", "minLength": 1}, "run_dir": {"type": "string", "minLength": 1}, "run_id": {"type": "string", "minLength": 1}, "run_index": {"type": "integer", "minimum": 0}, "max_preview_bytes": {"type": "integer", "minimum": 16, "maximum": 4096}, "temp_dir": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "locale": {"type": "string", "minLength": 1}, "timezone": {"type": "string", "minLength": 1}, "align_baseline": {"type": "boolean"}, "runtime_variables": {"type": ["object", "null"]}}},
    "rebuild-report-show": {"required": [], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "rebuild-report-verify": {"required": [], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "rebuild-report-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "rebuild-report-save": {"required": ["root", "report", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},
    # V6-40 输入→产物影响面（nf-change-impact/1 · nf-impact-rebuild-result/1）：字段按 core change_impact.rs 实读；read 4 + write 2。
    "impact-analyze": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "change": {"type": "object"}, "changes": {"type": "array", "items": {"type": "object"}}, "diff": {"type": "object"}, "kind": {"type": "string"}, "target": {"type": "string"}, "old_digest": {"type": "string"}, "new_digest": {"type": "string"}, "source": {"type": "string"}, "mode": {"enum": ["proposed", "applied"]}, "at": {"type": "string"}}},
    "impact-report-show": {"required": [], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "impact-report-verify": {"required": [], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "impact-report-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "impact-report-save": {"required": ["root", "report", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "impact-apply": {"required": ["root", "confirm", "reason"], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},

    # V6-41 环境指纹（nf-environment-fingerprint/1 · nf-environment-diff/1 · list/1 · save/1）：字段按 core environment.rs 实读；read 5 + write 1。
    "environment-capture": {"required": [], "properties": {"locale": {"type": "string", "minLength": 1}, "timezone": {"type": "string", "minLength": 1}, "fonts_limit": {"type": "integer", "minimum": 1, "maximum": 2000}, "fonts_dir": {"type": "string", "minLength": 1}, "at": {"type": "string", "minLength": 1}}},
    "environment-diff": {"required": ["old", "new"], "properties": {"old": {"type": "object"}, "new": {"type": "object"}}},
    "environment-show": {"required": [], "anyOf": [{"required": ["fingerprint"]}, {"required": ["id"]}, {"required": ["path"]}], "properties": {"fingerprint": {"type": "object"}, "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}}},
    "environment-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "environment-save": {"required": ["root", "fingerprint", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "fingerprint": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "environment-rebuild": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "order_id": {"type": "string", "minLength": 1}, "run_dir": {"type": "string", "minLength": 1}, "run_id": {"type": "string", "minLength": 1}, "run_index": {"type": "integer", "minimum": 0}, "max_preview_bytes": {"type": "integer", "minimum": 16, "maximum": 4096}, "temp_dir": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "locale": {"type": "string", "minLength": 1}, "timezone": {"type": "string", "minLength": 1}, "align_baseline": {"type": "boolean"}, "runtime_variables": {"type": ["object", "null"]}}},
    # V6-44 可变项声明（nf-runtime-variables/1 · -diff/-list/-operation · nf-variable-usage/-audit）：字段按 core runtime_variables.rs handler 实读；read 6 + write 2。
    "var-resolve": {"required": [], "properties": {"variables": {"type": "array", "items": {"type": "object"}}, "root": {"type": "string", "minLength": 1}, "at": {"type": "string", "minLength": 1}}},
    "var-show": {"required": [], "anyOf": [{"required": ["manifest"]}, {"required": ["id"]}, {"required": ["path"]}, {"required": ["lock"]}, {"required": ["run_dir"]}], "properties": {"manifest": {"type": "object"}, "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "lock": {"type": "object"}, "run_dir": {"type": "string", "minLength": 1}}},
    "var-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "var-usage": {"required": [], "properties": {"manifest": {"type": "object"}, "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "lock": {"type": "object"}, "run_dir": {"type": "string", "minLength": 1}}},
    "var-audit": {"required": [], "properties": {"manifest": {"type": "object"}, "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "lock": {"type": "object"}, "run_dir": {"type": "string", "minLength": 1}}},
    "var-diff": {"required": ["old", "new"], "properties": {"old": {"type": "object"}, "new": {"type": "object"}}},
    "var-freeze": {"required": ["root", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "variables": {"type": "array", "items": {"type": "object"}}, "at": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "by": {"type": "string"}}},
    "var-refresh": {"required": ["root", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "variables": {"type": "array", "items": {"type": "object"}}, "at": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "by": {"type": "string"}}},
    # V6-45 槽位任务合同（nf-slot-task/1 + submission/acceptance/validate/slots/list/verify/chain/operation）：字段按 core slot_task.rs handler 实读；read 7 + write 2。
    "slot-task-slots": {"required": [], "properties": {"root": {"type": "string", "minLength": 1}, "graph_id": {"type": "string", "minLength": 1}}},
    "slot-task-validate": {"required": ["task"], "properties": {"task": {"type": "object"}, "root": {"type": "string", "minLength": 1}}},
    "slot-task-show": {"required": ["id"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}}},
    "slot-task-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "slot-task-submit": {"required": ["output"], "anyOf": [{"required": ["task_id"]}, {"required": ["task"]}], "properties": {"root": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}, "task": {"type": "object"}, "output": {"type": ["object", "array", "string", "integer", "number", "boolean", "null"]}, "model": {"type": ["object", "null"]}, "at": {"type": "string", "minLength": 1}}},
    "slot-task-accept": {"required": ["root", "task_id", "output", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}, "output": {"type": ["object", "array", "string", "integer", "number", "boolean", "null"]}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string", "minLength": 1}, "model": {"type": ["object", "null"]}}},
    "slot-task-verify": {"required": [], "anyOf": [{"required": ["task"]}, {"required": ["submission"]}, {"required": ["acceptance"]}, {"required": ["task_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}, "task": {"type": "object"}, "submission": {"type": "object"}, "acceptance": {"type": "object"}}},
    "slot-task-chain": {"required": ["root", "task_id"], "properties": {"root": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}}},
    "slot-task-create": {"required": ["root", "task", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "task": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string", "minLength": 1}}},
    # V6-46 候选区与真源隔离（nf-candidate-batch/1 · nf-candidate-item/1 · nf-candidate-acceptance/1）：字段按 core candidate.rs handler 实读；read 4 + write 5。
    "candidate-submit": {"required": ["root", "target", "origin"], "anyOf": [{"required": ["outputs"]}, {"required": ["output"]}], "properties": {"root": {"type": "string", "minLength": 1}, "target": {"type": "string", "minLength": 1}, "outputs": {"type": "array", "items": {}, "minItems": 1, "maxItems": 16}, "output": {"type": ["object", "array", "string", "integer", "number", "boolean", "null"], "description": "单个候选输出（任意 JSON；有效输出为含非空 text 的对象）"}, "labels": {"type": "array", "items": {"type": ["string", "null"]}}, "task_id": {"type": ["string", "null"]}, "origin": {"type": "object", "required": ["actor", "context_digest"], "properties": {"actor": {"type": "string", "minLength": 1}, "provider": {"type": ["string", "null"]}, "model": {"type": ["object", "null"]}, "context_digest": {"type": "string"}, "context": {}, "input_refs": {"type": "array"}, "session": {"type": ["string", "null"]}}}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "candidate-accept": {"required": ["root", "candidate_id", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}, "batch_id": {"type": "string"}}},
    "candidate-reject": {"required": ["root", "candidate_id", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}, "batch_id": {"type": "string"}}},
    "candidate-revise": {"required": ["root", "candidate_id", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "reason": {"type": "string"}, "output": {"type": ["object", "array", "string", "integer", "number", "boolean", "null"], "description": "修订后的候选输出（任意 JSON；有效输出为含非空 text 的对象）"}, "by": {"type": "string"}, "at": {"type": "string"}, "batch_id": {"type": "string"}}},
    "candidate-discard": {"required": ["root", "batch_id", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "batch_id": {"type": "string", "minLength": 1}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "candidate-show": {"required": ["root"], "anyOf": [{"required": ["candidate_id"]}, {"required": ["batch_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "batch_id": {"type": "string", "minLength": 1}}},
    "candidate-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "candidate-diff": {"required": ["root", "candidate_id"], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "batch_id": {"type": "string"}}},
    "candidate-verify": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "batch_id": {"type": "string"}}},
    # V6-47 AI 动作 = 类型化操作（nf-ai-action/1 · nf-action-journal/1 · nf-ai-doc/1）：字段按 core ai_action.rs handler 实读；read 6 + write 6。
    "action-kinds": {"required": [], "properties": {}},
    "action-show": {"required": ["root"], "anyOf": [{"required": ["action_id"]}, {"required": ["session_id", "seq"]}], "properties": {"root": {"type": "string", "minLength": 1}, "action_id": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1}, "seq": {"type": "integer", "minimum": 1}}},
    "action-journal": {"required": ["root", "session_id"], "properties": {"root": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1}}},
    "action-sessions": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "action-replay": {"required": ["root", "session_id"], "properties": {"root": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1}, "to_seq": {"type": "integer", "minimum": 0}}},
    "action-verify": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1}}},
    "action-preview": {"required": ["root", "kind", "target", "args", "actor"], "properties": {"root": {"type": "string", "minLength": 1}, "kind": {"type": "string", "minLength": 1}, "target": {"type": "string", "minLength": 1}, "args": {"type": "object"}, "actor": {"type": "object", "required": ["agent"], "properties": {"agent": {"type": "string", "minLength": 1}, "model": {}, "provider": {"type": ["string", "null"]}, "note": {"type": "string"}}}, "session_id": {"type": "string", "minLength": 1}, "goal": {"type": "string"}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "action-apply": {"required": ["root", "action_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "action_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "session_id": {"type": "string", "minLength": 1}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "action-undo": {"required": ["root", "confirm"], "anyOf": [{"required": ["action_id"]}, {"required": ["session_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "action_id": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "action-redo": {"required": ["root", "confirm"], "anyOf": [{"required": ["action_id"]}, {"required": ["session_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "action_id": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "action-reject": {"required": ["root", "action_id", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "action_id": {"type": "string", "minLength": 1}, "reason": {"type": "string"}, "session_id": {"type": "string", "minLength": 1}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "action-session-undo": {"required": ["root", "session_id", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1}, "to_seq": {"type": "integer", "minimum": 0}, "confirm": {"type": "boolean"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    # V6-48 上下文装配单（nf-context-manifest/1 · nf-context-list/1 · nf-context-verify/1）：字段按 core context_manifest.rs handler 实读；read 3 + write 1。
    "context-assemble": {"required": ["root", "call_id", "token_budget"], "anyOf": [{"required": ["task_id"]}, {"required": ["task"]}], "properties": {"root": {"type": "string", "minLength": 1}, "call_id": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}, "task": {"type": "object"}, "token_budget": {"type": "integer", "minimum": 0, "maximum": 2000000}, "strategy": {"enum": ["priority-v1"]}, "refs": {"type": "array", "items": {"type": "object"}}, "at": {"type": "string", "minLength": 1}, "by": {"type": "string", "minLength": 1}}},
    "context-show": {"required": ["root", "call_id"], "properties": {"root": {"type": "string", "minLength": 1}, "call_id": {"type": "string", "minLength": 1}}},
    "context-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "context-verify": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "call_id": {"type": "string", "minLength": 1}}},
    # V6-49 约束包（nf-constraint-pack/1 · nf-constraint-report/1 · nf-constraint-list/1 · nf-constraint-validate/1 · nf-constraint-attachment/1）：字段按 core constraint_pack.rs handler 实读；read 4 + write 2。
    "constraint-pack-save": {"required": ["root", "pack"], "properties": {"root": {"type": "string", "minLength": 1}, "pack": {"type": "object"}}},
    "constraint-pack-show": {"required": ["root", "pack_id"], "properties": {"root": {"type": "string", "minLength": 1}, "pack_id": {"type": "string", "minLength": 1}, "version": {"type": "string", "minLength": 1}}},
    "constraint-pack-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "constraint-pack-validate": {"required": [], "anyOf": [{"required": ["pack"]}, {"required": ["root", "pack_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "pack": {"type": "object"}, "pack_id": {"type": "string", "minLength": 1}, "version": {"type": "string", "minLength": 1}}},
    "constraint-eval": {"required": [], "anyOf": [{"required": ["pack", "text"]}, {"required": ["pack", "output"]}, {"required": ["pack_id", "text"]}, {"required": ["pack_id", "output"]}, {"required": ["packs", "text"]}, {"required": ["packs", "output"]}], "properties": {"root": {"type": "string", "minLength": 1}, "pack": {"type": "object"}, "pack_id": {"type": "string", "minLength": 1}, "version": {"type": "string", "minLength": 1}, "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"}, "packs": {"type": "array", "items": {"type": "object"}}, "output": {"type": ["object", "array", "string", "number", "boolean", "null"], "description": "任意 JSON 输出（候选通常 {text:str}）"}, "text": {"type": "string"}, "disabled_rules": {"type": "array", "items": {"type": "string", "minLength": 1}}}},
    "constraint-attach": {"required": ["root", "target", "pack_id", "confirm", "reason"], "anyOf": [{"required": ["task_id"]}, {"required": ["recipe_path"]}], "properties": {"root": {"type": "string", "minLength": 1}, "target": {"enum": ["task", "recipe"]}, "task_id": {"type": "string", "minLength": 1}, "recipe_path": {"type": "string", "minLength": 1}, "pack_id": {"type": "string", "minLength": 1}, "version": {"type": "string", "minLength": 1}, "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"}, "disabled_rules": {"type": "array", "items": {"type": "string", "minLength": 1}}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "by": {"type": "string", "minLength": 1}, "at": {"type": "string", "minLength": 1}}},
    # V6-51 本地模型接入（nf-local-provider/1 · nf-local-check/1 · nf-local-run/1 等 6 schema）：字段按 core local_model.rs handler 实读；只读 6 + 写 2。
    "local-provider-save": {"required": ["root", "config", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "config": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "local-provider-show": {"required": ["root", "provider_id"], "properties": {"root": {"type": "string", "minLength": 1}, "provider_id": {"type": "string", "minLength": 1}}},
    "local-provider-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "local-model-check": {"required": ["root", "provider_id"], "properties": {"root": {"type": "string", "minLength": 1}, "provider_id": {"type": "string", "minLength": 1}, "at": {"type": "string"}}},
    "local-model-run": {"required": ["root", "provider_id", "task_id", "call_id", "confirm", "reason"], "properties": {"reading_set_id": {"type": "string", "minLength": 1}, "root": {"type": "string", "minLength": 1}, "provider_id": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}, "call_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "local-model-show": {"required": ["root", "run_id"], "properties": {"root": {"type": "string", "minLength": 1}, "run_id": {"type": "string", "minLength": 1}}},
    "local-model-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "local-model-verify": {"required": ["root"], "anyOf": [{"required": ["run_id"]}, {"required": ["run"]}], "properties": {"root": {"type": "string", "minLength": 1}, "run_id": {"type": "string", "minLength": 1}, "run": {"type": "object"}}},
    # V6-52 AI 运行史料（nf-ai-provenance/1 · nf-ai-ledger/1 · nf-ai-history/1 · nf-ai-trace/1 · nf-ai-ledger-verify/1 · nf-ai-ledger-export/1 · nf-ai-ledger-export-manifest/1）：字段按 core ai_provenance.rs handler 实读；只读 3 + 写 2。
    "ai-ledger-append": {"required": ["root", "source_kind", "source_id", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "source_kind": {"enum": ["candidate", "action", "local-run"]}, "source_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "ai-ledger-history": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "kind": {"type": "string"}, "id": {"type": "string"}, "path": {"type": "string"}, "path_prefix": {"type": "string"}, "digest": {"type": "string"}, "task_id": {"type": "string"}, "candidate_id": {"type": "string"}, "action_id": {"type": "string"}}},
    "ai-ledger-trace": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "record_id": {"type": "string"}, "kind": {"type": "string"}, "id": {"type": "string"}, "path": {"type": "string"}, "path_prefix": {"type": "string"}, "digest": {"type": "string"}, "task_id": {"type": "string"}, "candidate_id": {"type": "string"}, "action_id": {"type": "string"}}},
    "ai-ledger-verify": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "ai-ledger-export": {"required": ["root", "out", "format", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "out": {"type": "string", "minLength": 1}, "format": {"enum": ["json", "csv"]}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}, "kind": {"type": "string"}, "id": {"type": "string"}, "path": {"type": "string"}, "path_prefix": {"type": "string"}, "digest": {"type": "string"}, "task_id": {"type": "string"}, "candidate_id": {"type": "string"}, "action_id": {"type": "string"}}},
    # V6-53 CCOS 离线任务包（nf-offline-task-package/1 · nf-task-profile/1 · nf-task-result/1 等 12 schema）：字段按 core offline_task_package.rs handler 实读；只读 7 + 写 3。
    "task-package-export": {"required": ["root", "task_id", "call_id", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}, "call_id": {"type": "string", "minLength": 1}, "inputs": {"type": "array"}, "profile": {"type": ["object", "null"]}, "out": {"type": "string"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "task-package-inspect": {"required": [], "anyOf": [{"required": ["zip"]}, {"required": ["package_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "zip": {"type": "string", "minLength": 1}, "package_id": {"type": "string", "minLength": 1}}},
    "task-package-verify": {"required": [], "anyOf": [{"required": ["zip"]}, {"required": ["package_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "zip": {"type": "string", "minLength": 1}, "package_id": {"type": "string", "minLength": 1}}},
    "task-package-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "task-package-run-result": {"required": ["root", "run_id"], "anyOf": [{"required": ["zip"]}, {"required": ["package_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "zip": {"type": "string", "minLength": 1}, "package_id": {"type": "string", "minLength": 1}, "run_id": {"type": "string", "minLength": 1}}},
    "task-package-import-result": {"required": ["root", "confirm", "reason"], "anyOf": [{"required": ["zip"]}, {"required": ["package_id"]}, {"required": ["result"]}, {"required": ["result_file"]}], "properties": {"root": {"type": "string", "minLength": 1}, "zip": {"type": "string", "minLength": 1}, "package_id": {"type": "string", "minLength": 1}, "result": {"type": "object"}, "result_file": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "task-package-confirm": {"required": ["root", "result_id", "by", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "result_id": {"type": "string", "minLength": 1}, "by": {"type": "string", "minLength": 1}, "confirmed_by": {"type": "string"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "at": {"type": "string"}}},
    "task-package-result-show": {"required": ["root", "result_id"], "properties": {"root": {"type": "string", "minLength": 1}, "result_id": {"type": "string", "minLength": 1}}},
    "task-package-result-verify": {"required": [], "anyOf": [{"required": ["result"]}, {"required": ["result_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "result_id": {"type": "string", "minLength": 1}, "result": {"type": "object"}, "result_file": {"type": "string", "minLength": 1}}},
    "task-package-result-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    # V6-54 最小读集路由（nf-reading-set/1 · nf-reading-route-index/1 · verify/gate/cites/list/operation/attachment 8 schema）：字段按 core reading_set.rs handler 实读；只读 6 + 写 2。
    "reading-set-build": {"required": ["root"], "anyOf": [{"required": ["task_id"]}, {"required": ["task"]}], "properties": {"root": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}, "task": {"type": "object"}, "needs": {"type": "object"}, "index": {"type": "object"}, "index_path": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "reading-set-show": {"required": ["root", "reading_set_id"], "properties": {"root": {"type": "string", "minLength": 1}, "reading_set_id": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "reading-set-verify": {"required": [], "anyOf": [{"required": ["reading_set"]}, {"required": ["reading_set_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "reading_set": {"type": "object"}, "reading_set_id": {"type": "string", "minLength": 1}}},
    "reading-set-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "reading-set-gate": {"required": ["root"], "anyOf": [{"required": ["reading_set"]}, {"required": ["reading_set_id"]}, {"required": ["task_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "reading_set": {"type": "object"}, "reading_set_id": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}}},
    "reading-set-cites": {"required": ["root"], "anyOf": [{"required": ["reading_set", "output"]}, {"required": ["reading_set", "citations"]}, {"required": ["reading_set_id", "output"]}, {"required": ["reading_set_id", "citations"]}], "properties": {"root": {"type": "string", "minLength": 1}, "reading_set": {"type": "object"}, "reading_set_id": {"type": "string", "minLength": 1}, "output": {"type": ["object", "array", "string", "number", "boolean", "null"]}, "citations": {"type": "array"}}},
    "reading-set-save": {"required": ["root", "reading_set", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "reading_set": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "reading-set-attach": {"required": ["root", "task_id", "reading_set_id", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "task_id": {"type": "string", "minLength": 1}, "reading_set_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    # V6-55 证据缺口提示（nf-evidence-gap-report/1 · link/list/operation 4 schema）：字段按 core evidence_gap.rs handler 实读；只读 3 + 写 1。
    "evidence-gap-audit": {"required": ["root"], "anyOf": [{"required": ["candidate_id"]}, {"required": ["submission_id"]}, {"required": ["output"]}, {"required": ["text"]}], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "submission_id": {"type": "string", "minLength": 1}, "output": {"type": "object"}, "text": {"type": "string"}, "subject_id": {"type": "string", "minLength": 1}}},
    "evidence-gap-show": {"required": ["root", "report_id"], "properties": {"root": {"type": "string", "minLength": 1}, "report_id": {"type": "string", "pattern": "^egr_[0-9a-f]{16}$"}}},
    "evidence-gap-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "subject_id": {"type": "string", "minLength": 1}, "subject_kind": {"type": "string", "minLength": 1}, "status": {"type": "string", "minLength": 1}}},
    "evidence-gap-link": {"required": ["root", "gap_id", "claim_id", "confirm", "reason"], "anyOf": [{"required": ["candidate_id"]}, {"required": ["submission_id"]}, {"required": ["output"]}, {"required": ["text"]}], "properties": {"root": {"type": "string", "minLength": 1}, "candidate_id": {"type": "string", "minLength": 1}, "submission_id": {"type": "string", "minLength": 1}, "output": {"type": "object"}, "text": {"type": "string"}, "subject_id": {"type": "string", "minLength": 1}, "gap_id": {"type": "string", "minLength": 1}, "claim_id": {"type": "string", "minLength": 1}, "ledger_id": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    # V6-56 人工确认点（恒真）（nf-human-confirmation/1 · batch · operation · list · verify · gate · gate-action 7 schema）：字段按 core human_confirmation.rs handler 实读；只读 4 + 写 3。
    "human-confirm": {"required": ["root", "subject", "principal", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "subject": {"type": "object"}, "principal": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "at": {"type": "string"}}},
    "human-confirm-batch": {"required": ["root", "subjects", "subject_digests", "principal", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "subjects": {"type": "array"}, "subject_digests": {"type": "array"}, "principal": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "at": {"type": "string"}}},
    "human-confirm-show": {"required": ["root", "confirmation_id"], "properties": {"root": {"type": "string", "minLength": 1}, "confirmation_id": {"type": "string", "pattern": "^hc_[0-9a-f]{16}$"}}},
    "human-confirm-verify": {"required": ["root", "confirmation_id"], "properties": {"root": {"type": "string", "minLength": 1}, "confirmation_id": {"type": "string", "pattern": "^hc_[0-9a-f]{16}$"}}},
    "human-confirm-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "subject_id": {"type": "string", "minLength": 1}, "subject_kind": {"type": "string", "minLength": 1}, "subject_digest": {"type": "string", "minLength": 1}, "principal_id": {"type": "string", "minLength": 1}, "batch_id": {"type": "string", "minLength": 1}, "method": {"type": "string", "minLength": 1}}},
    "human-gate": {"required": ["root", "action"], "anyOf": [{"required": ["subject"]}, {"required": ["subjects"]}], "properties": {"root": {"type": "string", "minLength": 1}, "action": {"type": "string", "enum": ["export", "deliver", "mark-reviewed"]}, "subject": {"type": "object"}, "subjects": {"type": "array"}}},
    "human-gate-apply": {"required": ["root", "action", "confirm", "reason"], "anyOf": [{"required": ["subject"]}, {"required": ["subjects"]}], "properties": {"root": {"type": "string", "minLength": 1}, "action": {"type": "string", "enum": ["export", "deliver", "mark-reviewed"]}, "subject": {"type": "object"}, "subjects": {"type": "array"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    # V6-50 供应商能力卡 / 模型无关路由（nf-provider-capability/1 · nf-routing-request/1 · nf-route-plan/1 等 8 schema）：字段按 core provider_capability.rs handler 实读；只读 7 + 写 3。
    "provider-card-save": {"required": ["root", "card"], "properties": {"root": {"type": "string", "minLength": 1}, "card": {"type": "object"}}},
    "provider-card-show": {"required": ["root", "provider_id"], "properties": {"root": {"type": "string", "minLength": 1}, "provider_id": {"type": "string", "minLength": 1}}},
    "provider-card-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "provider-card-validate": {"required": [], "anyOf": [{"required": ["card"]}, {"required": ["root", "provider_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "card": {"type": "object"}, "provider_id": {"type": "string", "minLength": 1}}},
    "route-plan": {"required": ["root"], "anyOf": [{"required": ["needs"]}, {"required": ["request"]}, {"required": ["task_id"]}, {"required": ["recipe_path"]}], "properties": {"root": {"type": "string", "minLength": 1}, "needs": {"type": "object"}, "request": {"type": "object"}, "task_id": {"type": "string", "minLength": 1}, "recipe_path": {"type": "string", "minLength": 1}}},
    "route-save": {"required": ["root"], "anyOf": [{"required": ["needs"]}, {"required": ["request"]}, {"required": ["task_id"]}, {"required": ["recipe_path"]}], "properties": {"root": {"type": "string", "minLength": 1}, "needs": {"type": "object"}, "request": {"type": "object"}, "task_id": {"type": "string", "minLength": 1}, "recipe_path": {"type": "string", "minLength": 1}}},
    "route-show": {"required": ["root", "plan_id"], "properties": {"root": {"type": "string", "minLength": 1}, "plan_id": {"type": "string", "minLength": 1}}},
    "route-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "route-verify": {"required": ["root"], "anyOf": [{"required": ["plan"]}, {"required": ["plan_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "plan": {"type": "object"}, "plan_id": {"type": "string", "minLength": 1}}},
    "provider-needs-attach": {"required": ["root", "target", "needs", "confirm", "reason"], "anyOf": [{"required": ["task_id"]}, {"required": ["recipe_path"]}], "properties": {"root": {"type": "string", "minLength": 1}, "target": {"enum": ["task", "recipe"]}, "task_id": {"type": "string", "minLength": 1}, "recipe_path": {"type": "string", "minLength": 1}, "needs": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "by": {"type": "string", "minLength": 1}, "at": {"type": "string", "minLength": 1}}},
    # V6-42 样例回归集（nf-regression-suite/1 · nf-regression-report/1）：字段按 core regression.rs handler 实读；read 8 + write 2。
    "regression-suite-validate": {"required": ["suite"], "properties": {"suite": {"type": "object"}}},
    "regression-suite-show": {"required": [], "anyOf": [{"required": ["suite"]}, {"required": ["id"]}, {"required": ["path"]}], "properties": {"root": {"type": "string", "minLength": 1}, "suite": {"type": "object"}, "id": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}}},
    "regression-suite-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "regression-suite-save": {"required": ["root", "suite", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "suite": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "regression-run": {"required": ["root"], "anyOf": [{"required": ["suite"]}, {"required": ["suite_id"]}, {"required": ["suite_path"]}], "properties": {"root": {"type": "string", "minLength": 1}, "suite": {"type": "object"}, "suite_id": {"type": "string", "minLength": 1}, "suite_path": {"type": "string", "minLength": 1}, "base_dir": {"type": "string", "minLength": 1}, "changed": {"type": "array", "items": {"type": "string", "minLength": 1}}, "case_ids": {"type": "array", "items": {"type": "string", "minLength": 1}}, "timeout_ms": {"type": "integer", "minimum": 1}, "at": {"type": "string", "minLength": 1}}},
    "regression-report-show": {"required": [], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "regression-report-verify": {"required": [], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "regression-report-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "regression-report-save": {"required": ["root", "report", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "regression-deliverable": {"required": ["root"], "anyOf": [{"required": ["pack_id"]}, {"required": ["recipe_id"]}, {"required": ["suite_id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "pack_id": {"type": "string", "minLength": 1}, "pack_version": {"type": "string", "minLength": 1}, "recipe_id": {"type": "string", "minLength": 1}, "recipe_version": {"type": "string", "minLength": 1}, "suite_id": {"type": "string", "minLength": 1}}},
    # V6-43 产物 diff / 两次装配对照（nf-assembly-diff/1）：字段按 core assembly_diff.rs handler 实读；read 7 + write 2。
    "diff-build": {"required": ["root", "from", "to"], "properties": {"root": {"type": "string", "minLength": 1}, "from": {"type": "object"}, "to": {"type": "object"}, "context": {"type": "integer", "minimum": 0, "maximum": 10}, "at": {"type": "string", "minLength": 1}}},
    "diff-show": {"required": [], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "diff-verify": {"required": [], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}}},
    "diff-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "diff-save": {"required": ["root", "report", "confirm", "reason"], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "confirm": {"type": "boolean"}, "reason": {"type": "string", "minLength": 1}, "at": {"type": "string"}, "by": {"type": "string"}}},
    "diff-accept": {"required": ["root", "id", "side", "confirm"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "side": {"type": "string", "enum": ["from", "to"]}, "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"}}},
    "diff-acceptance-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "diff-acceptance-show": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string"}}},
    "diff-source": {"required": ["root"], "anyOf": [{"required": ["report"]}, {"required": ["report_path"]}, {"required": ["path"]}, {"required": ["id"]}], "properties": {"root": {"type": "string", "minLength": 1}, "report": {"type": "object"}, "report_path": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}, "change_id": {"type": "string", "minLength": 1}, "change_path": {"type": "string", "minLength": 1}, "side": {"type": "string", "enum": ["both", "before", "after"]}}},


    "run-lock-build": {
        "required": [],
        "properties": {
            "order": {"type": "object"},
            "recipe": {"type": "object"},
            "plan": {"type": "object"},
            "catalog": {"type": "object"},
            "used": {"type": "array", "items": {"type": "string"}},
            "input_lock": {"type": "object"},
            "at": {"type": "string"},
            "datasets": {"type": "array", "items": {"type": "object"}},
            "environment": {"type": "object"},
            "runtime_variables": {"type": "object"},
        },
    },
    "export": {
        "required": ["format", "out_dir"],
        "anyOf": [{"required": ["markdown"]}, {"required": ["result"]}],
        "properties": {
            "markdown": {"type": "string"}, "result": {"type": "object"},
            "plan_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "spec_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "project_id": {"type": "string"}, "title": {"type": "string"},
            "format": {"type": "string", "enum": ["md", "zip", "json", "docx", "html",
                                                   "epub", "pdf", "skill"]},
            "out_dir": {"type": "string"}, "manifest": {"type": "boolean"},
            "sources": {"type": "array", "items": {"type": "object"}},
            "quantities": {"type": "array", "items": {"type": "object"}, "description": "V6-27：本次导出引用的 typed quantity 节点/请求；校验后摘要写入 nf-export-manifest.quantities，markdown 派生 target 正文必须含同一 canonical display"},
        },
    },
    "sdir-import": {
        "required": ["created_at"],
        "anyOf": [{"required": ["markdown"]}, {"required": ["doc"]},
                  {"required": ["docx_path"]}, {"required": ["epub_path"]}],
        "properties": {
            "markdown": {"type": "string"}, "doc": {"type": "object"},
            "docx_path": {"type": "string"}, "epub_path": {"type": "string"},
            "source": {"type": "object"}, "created_at": {"type": "string"},
            "title": {"type": "string"}, "lang": {"type": "string"},
        },
    },
    "claim-add": {
        "required": ["claim", "created_at"],
        "properties": {
            "claim": {"type": "object"}, "created_at": {"type": "string"},
            "ledger_id": {"type": "string"}, "ledger": {"type": "object"},
            "evidence_dir": {"type": "string"},
        },
    },
    "migrate-apply": {
        "required": ["plan", "doc"],
        "properties": {
            "plan": {"type": "object"}, "doc": {"type": "object"},
            "created_at": {"type": "string"}, "confirm": {"type": "boolean"},
            "from_schema": {"type": "string"}, "to_schema": {"type": "string"},
        },
    },
    "migrate-plan": {
        "required": ["from_schema", "to_schema"],
        "properties": {
            "from_schema": {"type": "string"}, "to_schema": {"type": "string"},
            "plan": {"type": "object"}, "doc": {"type": "object"},
            "created_at": {"type": "string"}, "confirm": {"type": "boolean"},
        },
    },
    "extension-apply": {
        "required": ["manifest"],
        "properties": {
            "manifest": {"type": "object"}, "dir": {"type": "string"},
            "strict": {"type": "boolean"},
        },
    },
    "preset-apply": {
        "required": ["preset"],
        "properties": {
            "preset": {"type": "object"}, "prefs": {"type": "object"},
            "presets": {"type": "array", "items": {"type": "object"}},
        },
    },
    "portable-import": {
        "required": [],
        "anyOf": [{"required": ["portable"]}, {"required": ["zip_path"]}],
        "properties": {"portable": {"type": "object"}, "zip_path": {"type": "string"}},
    },
    "trust-root-add": {
        "required": ["root"],
        "properties": {"trust": {"type": "object"}, "root": {"type": "object"}},
    },
    "trust-root-revoke": {
        "required": ["trust", "fingerprint"],
        "properties": {
            "trust": {"type": "object"}, "root": {"type": "object"},
            "fingerprint": {"type": "string"}, "old_id": {"type": "string"},
        },
    },
    "trust-root-rotate": {
        "required": ["trust", "root", "old_id"],
        "properties": {
            "trust": {"type": "object"}, "root": {"type": "object"},
            "fingerprint": {"type": "string"}, "old_id": {"type": "string"},
        },
    },
    "trust-root-verify": {
        "required": ["trust"],
        "properties": {
            "trust": {"type": "object"}, "root": {"type": "object"},
            "fingerprint": {"type": "string"}, "old_id": {"type": "string"},
            "payload": {"type": ["object", "string", "array", "integer", "number",
                                  "boolean", "null"], "description": "待验签 JSON 载荷"},
            "signature": {"type": "string"},
        },
    },
    "evidence-keygen": {
        "required": ["seed"],
        "properties": {"seed": {"type": "string"}},
    },
    "pack-update": {
        "required": ["release", "base_root", "new_root", "out_dir", "update"],
        "properties": {
            "release": {"type": "object"}, "trust_path": {"type": "string"},
            "pack_root": {"type": "string"}, "base_root": {"type": "string"},
            "new_root": {"type": "string"}, "out_dir": {"type": "string"},
            "update": {"type": "object"}, "overlay": {"type": "object"},
            "decisions": {"type": "object"},
        },
    },
    # V6-10 一键复现包：字段按 core handler 入口逐个核对（run 是字符串选择器，不是对象）。
    "repro-export": {
        "required": ["root", "order_id", "out_dir"],
        "properties": {
            "root": {"type": "string"}, "order_id": {"type": "string"}, "out_dir": {"type": "string"},
            "run": {"type": "string"}, "recipe_path": {"type": "string"},
            "spec_path": {"type": "string"}, "graph_path": {"type": "string"},
            "inputs_path": {"type": "string"}, "inventory_path": {"type": "string"},
            "include_inputs": {"type": "boolean"}, "digest_only": {"type": "boolean"},
            "source_date_epoch": {"type": "integer", "minimum": 0},
        },
    },
    "repro-verify": {
        "required": ["dir"],
        "properties": {"dir": {"type": "string"}},
    },
    "repro-import": {
        "required": ["bundle_dir", "root"],
        "properties": {"bundle_dir": {"type": "string"}, "root": {"type": "string"}},
    },
    "repro-rebuild": {
        "required": ["bundle_dir", "out"],
        "properties": {
            "bundle_dir": {"type": "string"}, "out": {"type": "string"},
            "confirm_gates": {"type": "boolean"},
        },
    },
}

#: V6-11 回槽：按 core reflow_* 入口实读字段/必填（对象是大文档，不用通用字符串猜测）。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "reflow-start": {
        "required": ["order", "run", "provenance", "artifact_text", "document"],
        "properties": {
            "order": {"type": "object"}, "run": {"type": "object"}, "provenance": {"type": "object"},
            "artifact_text": {"type": "string"},
            "document": {"type": "object"},
            "iade_blocks": {"type": "array", "items": {"type": "object"}},
            "compare_rule": {"type": "string", "enum": ["exact_bytes", "canonical_json"]},
            "pack_ref": {"type": "object"},
        },
    },
    "reflow-select": {
        "required": ["blocks"],
        "properties": {
            "blocks": {"type": "array", "items": {"type": "object"}},
            "selector": {"type": "object"}, "block_id": {"type": "string"},
            "start": {"type": "integer", "minimum": 0}, "end": {"type": "integer", "minimum": 1},
        },
    },
    "reflow-decide": {
        "required": ["reflow"],
        "properties": {
            "reflow": {"type": "object"}, "decision": {"type": "object"},
            "remove_block": {"type": "string"},
            "mode": {"type": "string", "enum": ["replace", "append"]},
        },
    },
    "reflow-check": {
        "required": ["reflow", "order", "run", "provenance", "artifact_text", "document"],
        "properties": {
            "reflow": {"type": "object"}, "order": {"type": "object"}, "run": {"type": "object"},
            "provenance": {"type": "object"}, "artifact_text": {"type": "string"},
            "document": {"type": "object"},
            "iade_blocks": {"type": "array", "items": {"type": "object"}},
            "template_text": {"type": "string"},
        },
    },
    "reflow-apply": {
        "required": ["root", "reflow", "order", "run", "provenance", "artifact_text", "document", "confirm"],
        "properties": {
            "root": {"type": "string"}, "reflow": {"type": "object"},
            "order": {"type": "object"}, "run": {"type": "object"},
            "provenance": {"type": "object"}, "artifact_text": {"type": "string"},
            "document": {"type": "object"},
            "iade_blocks": {"type": "array", "items": {"type": "object"}},
            "template_text": {"type": "string"},
            "confirm": {"type": "boolean"},
            "expect_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        },
    },
    "reflow-show": {
        "required": ["root", "reflow_id"],
        "properties": {"root": {"type": "string"}, "reflow_id": {"type": "string"}},
    },
    "induction-start": {
        "required": ["samples"],
        "properties": {
            "samples": {"type": "array", "items": {"type": "object"}},
            "title": {"type": "string"},
        },
    },
    "induction-decide": {
        "required": ["draft", "cid"],
        "properties": {
            "draft": {"type": "object"}, "cid": {"type": "string"},
            "action": {"type": "string", "enum": ["accept", "reject", "edit", "propose"]},
            "proposal": {"type": "object"},
        },
    },
    "induction-check": {
        "required": ["draft"],
        "properties": {
            "draft": {"type": "object"},
            "current_samples": {"type": "array", "items": {"type": "object"}},
            "template_text": {"type": "string"},
        },
    },
    "induction-apply": {
        "required": ["root", "draft", "confirm"],
        "properties": {
            "root": {"type": "string"}, "draft": {"type": "object"}, "confirm": {"type": "boolean"},
            "expect_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "current_samples": {"type": "array", "items": {"type": "object"}},
        },
    },
    "induction-show": {
        "required": ["root", "induction_id"],
        "properties": {"root": {"type": "string"}, "induction_id": {"type": "string"}},
    },
})


#: V6-13 录制为做法：按 core recording_* 入口实读字段/必填（对象是草案，不用通用字符串猜测）。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "recording-start": {
        "required": ["root", "at"],
        "properties": {
            "root": {"type": "string"}, "at": {"type": "string"},
            "title": {"type": "string"}, "nonce": {"type": "string"},
            "order": {"type": "object"}, "order_ref": {"type": "object"},
            "recipe": {"type": "object"}, "slots": {"type": "object"},
            "parameters": {"type": "object"}, "actor": {"type": ["object", "string"]},
        },
    },
    "recording-step": {
        "required": ["root", "recording_id", "action", "input"],
        "properties": {
            "root": {"type": "string"}, "recording_id": {"type": "string"},
            "action": {"type": "string", "enum": ["slot.set", "slot.edit", "param.set", "assemble", "export"]},
            "input": {"type": "object"}, "label": {"type": "string"},
        },
    },
    "recording-stop": {
        "required": ["root", "recording_id"],
        "properties": {"root": {"type": "string"}, "recording_id": {"type": "string"}, "at": {"type": "string"}},
    },
    "recording-cancel": {
        "required": ["root", "recording_id"],
        "properties": {"root": {"type": "string"}, "recording_id": {"type": "string"}},
    },
    "recording-decide": {
        "required": ["root", "recording_id", "seq", "action"],
        "properties": {
            "root": {"type": "string"}, "recording_id": {"type": "string"},
            "seq": {"type": "integer", "minimum": 1},
            "action": {"type": "string", "enum": ["edit", "remove", "restore"]},
            "label": {"type": "string"},
            "value": {"description": "slot 值（string）或 param 值（任意 JSON）；敏感字段由核心脱敏为 value_digest"},
            "format": {"type": "string", "enum": ["md", "json"]},
        },
    },
    "recording-recompile": {
        "required": ["root", "recording_id"],
        "properties": {"root": {"type": "string"}, "recording_id": {"type": "string"}},
    },
    "recording-check": {
        "required": [],
        "properties": {
            "root": {"type": "string"}, "recording_id": {"type": "string"},
            "draft": {"type": "object"},
        },
    },
    "recording-replay": {
        "required": [],
        "properties": {
            "root": {"type": "string"}, "recording_id": {"type": "string"},
            "draft": {"type": "object"},
        },
    },
    "recording-show": {
        "required": ["root", "recording_id"],
        "properties": {"root": {"type": "string"}, "recording_id": {"type": "string"}},
    },
    "recording-save": {
        "required": ["root", "recording_id", "confirm"],
        "properties": {
            "root": {"type": "string"}, "recording_id": {"type": "string"},
            "confirm": {"type": "boolean"},
            "expect_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        },
    },})

#: V6-14 组合工作台（Python 面 op，combo-workbench-*）：字段按 desktop/src/core/combo_workbench.py
#: run_op / 各公开函数实读；workbench_id 只做类型约束（形如 cwb_<16hex> 由 Python 侧 NF-CWB-011 判）。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "combo-workbench-catalog": {
        "required": [],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"}, "query": {"type": "string"}},
    },
    "combo-workbench-list": {
        "required": [],
        "properties": {"root": {"type": "string"}},
    },
    "combo-workbench-show": {
        "required": ["workbench_id"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "workbench_id": {"type": "string", "minLength": 1},
                       "revision": {"type": "integer", "minimum": 1}},
    },
    "combo-workbench-solve": {
        "required": [],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "workbench_id": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "minLength": 1},
                       "revision": {"type": "integer", "minimum": 1},
                       "packs": {"type": "array", "items": {"type": "string"}},
                       "modules": {"type": "array", "items": {"type": "string"}},
                       "assets": {"type": "array", "items": {"type": "string"}},
                       "at": {"type": "string"}},
    },
    "combo-workbench-materialize-preview": {
        "required": ["workbench_id"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "workbench_id": {"type": "string", "minLength": 1},
                       "expected_revision": {"type": "integer", "minimum": 1},
                       "package_name": {"type": "string"}, "category": {"type": "string"}},
    },
    "combo-workbench-save": {
        "required": ["confirm"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "workbench_id": {"type": "string"}, "id": {"type": "string"},
                       "expected_revision": {"type": "integer", "minimum": 1},
                       "name": {"type": "string"},
                       "packs": {"type": "array", "items": {"type": "string"}},
                       "modules": {"type": "array", "items": {"type": "string"}},
                       "assets": {"type": "array", "items": {"type": "string"}},
                       "add": {"type": "object"}, "remove": {"type": "object"},
                       "at": {"type": "string"}, "actor": {"type": "string"},
                       "nonce": {"type": "string"}, "action": {"type": "string"},
                       "confirm": {"type": "boolean"}},
    },
    "combo-workbench-materialize": {
        "required": ["workbench_id", "confirm"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "workbench_id": {"type": "string", "minLength": 1},
                       "expected_revision": {"type": "integer", "minimum": 1},
                       "package_name": {"type": "string"}, "category": {"type": "string"},
                       "report_id": {"type": "string", "pattern": "^ccp_[0-9a-f]{16}$"},
                       "at": {"type": "string"}, "actor": {"type": "string"},
                       "confirm": {"type": "boolean"}},
    },
    "combo-workbench-create-order": {
        "required": ["workbench_id", "confirm"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "workbench_id": {"type": "string", "minLength": 1},
                       "expected_revision": {"type": "integer", "minimum": 1},
                       "order_id": {"type": "string"}, "title": {"type": "string"},
                       "patch": {"type": "object"},
                       "report_id": {"type": "string", "pattern": "^ccp_[0-9a-f]{16}$"},
                       "at": {"type": "string"}, "actor": {"type": "string"},
                       "confirm": {"type": "boolean"}},
    },
    # V6-15 组合相容性报告（Python 面 op，combo-workbench-compat*）：字段按 desktop/src/core/combo_compat.py 实读。
    "combo-workbench-compat": {
        "required": ["workbench_id"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "workbench_id": {"type": "string", "minLength": 1},
                       "revision": {"type": "integer", "minimum": 1}},
    },
    "combo-workbench-compat-list": {
        "required": [],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"}},
    },
    "combo-workbench-compat-show": {
        "required": ["report_id"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "report_id": {"type": "string", "minLength": 1}},
    },
    "combo-workbench-compat-save": {
        "required": ["workbench_id", "confirm"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "workbench_id": {"type": "string", "minLength": 1},
                       "revision": {"type": "integer", "minimum": 1},
                       "at": {"type": "string"}, "actor": {"type": "string"},
                       "confirm": {"type": "boolean"}},
    },
    "combo-workbench-compat-ack": {
        "required": ["report_id", "finding_id", "confirm"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "report_id": {"type": "string", "minLength": 1},
                       "finding_id": {"type": "string", "pattern": "^F-[0-9]{3,}$"},
                       "by": {"type": "string"}, "note": {"type": "string"},
                       "at": {"type": "string"},
                       "confirm": {"type": "boolean"}},
    },
})

#: V6-17 域包制作向导（Python 面 op，domain-pack-*）：字段按 desktop/src/core/domain_pack_wizard.py run_op 实读。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "domain-pack-templates": {
        "required": [],
        "properties": {},
    },
    "domain-pack-list": {
        "required": [],
        "properties": {"root": {"type": "string"}},
    },
    "domain-pack-show": {
        "required": ["draft_id"],
        "properties": {"root": {"type": "string"}, "draft_id": {"type": "string", "minLength": 1}},
    },
    "domain-pack-check": {
        "required": ["params"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "params": {"type": "object"}},
    },
    "domain-pack-new": {
        "required": ["params"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "params": {"type": "object"}, "at": {"type": "string"}},
    },
    "domain-pack-copy": {
        "required": ["source_pack"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "source_pack": {"type": "string", "minLength": 1},
                       "pack_id": {"type": "string"}, "title": {"type": "string"},
                       "category": {"type": "string"}, "version": {"type": "string"},
                       "license": {"type": "string"}, "language": {"type": "string"},
                       "description": {"type": "string"}, "at": {"type": "string"}},
    },
    "domain-pack-edit": {
        "required": ["draft_id"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "draft_id": {"type": "string", "minLength": 1},
                       "params": {"type": "object"}, "file_path": {"type": "string"},
                       "content": {"type": "string"}, "at": {"type": "string"}},
    },
    "domain-pack-validate": {
        "required": ["draft_id"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "draft_id": {"type": "string", "minLength": 1}, "at": {"type": "string"}},
    },
    "domain-pack-install": {
        "required": ["draft_id", "confirm"],
        "properties": {"root": {"type": "string"}, "repo": {"type": "string"},
                       "draft_id": {"type": "string", "minLength": 1},
                       "confirm": {"type": "boolean"}, "at": {"type": "string"}},
    },
})

#: V6-18 做法升级与迁移（Rust op，recipe_upgrade.rs）：字段按 core handler 实读。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "recipe-diff": {
        "required": ["from", "to"],
        "properties": {"from": {"type": "object"}, "to": {"type": "object"}},
    },
    "recipe-upgrades": {
        "required": ["root"],
        "properties": {"root": {"type": "string"}, "recipe_id": {"type": "string"}},
    },
    "recipe-migration-preview": {
        "required": ["root"],
        "properties": {"root": {"type": "string"}, "order_id": {"type": "string"},
                       "revision": {"type": "integer", "minimum": 1}, "new_recipe": {"type": "object"},
                       "parameters": {"type": "object"}, "plan": {"type": "object"},
                       "inventory": {"type": "object"}, "at": {"type": "string"},
                       "migration_id": {"type": "string", "pattern": "^rmg_[0-9a-f]{16}$"}},
    },
    "recipe-migration-migrate": {
        "required": ["root", "order_id", "new_recipe", "expected_preview_digest", "confirm", "reason", "at"],
        "properties": {"root": {"type": "string"}, "order_id": {"type": "string"},
                       "new_recipe": {"type": "object"}, "expected_preview_digest": {"type": "string"},
                       "confirm": {"type": "boolean"}, "reason": {"type": "string"},
                       "at": {"type": "string"}, "by": {"type": "string"},
                       "revision": {"type": "integer", "minimum": 1}, "parameters": {"type": "object"},
                       "plan": {"type": "object"}, "inventory": {"type": "object"}},
    },
    "recipe-migration-stay": {
        "required": ["root", "order_id", "new_recipe", "expected_preview_digest", "confirm", "reason", "at"],
        "properties": {"root": {"type": "string"}, "order_id": {"type": "string"},
                       "new_recipe": {"type": "object"}, "expected_preview_digest": {"type": "string"},
                       "confirm": {"type": "boolean"}, "reason": {"type": "string"},
                       "at": {"type": "string"}, "by": {"type": "string"},
                       "revision": {"type": "integer", "minimum": 1}, "parameters": {"type": "object"},
                       "plan": {"type": "object"}, "inventory": {"type": "object"}},
    },
    "recipe-migration-rollback": {
        "required": ["root", "migration_id", "confirm", "reason", "at"],
        "properties": {"root": {"type": "string"},
                       "migration_id": {"type": "string", "pattern": "^rmg_[0-9a-f]{16}$"},
                       "confirm": {"type": "boolean"}, "reason": {"type": "string"},
                       "at": {"type": "string"}, "by": {"type": "string"},
                       "expected_preview_digest": {"type": "string"},
                       "plan": {"type": "object"}, "inventory": {"type": "object"}},
    },
    "recipe-migration-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string"}, "order_id": {"type": "string"}},
    },
    "recipe-migration-show": {
        "required": ["root", "migration_id"],
        "properties": {"root": {"type": "string"},
                       "migration_id": {"type": "string", "pattern": "^rmg_[0-9a-f]{16}$"}},
    },
    "recipe-migration-verify": {
        "required": ["root", "migration_id"],
        "properties": {"root": {"type": "string"},
                       "migration_id": {"type": "string", "pattern": "^rmg_[0-9a-f]{16}$"}},
    },
    # V6-19 引用影响面（Rust op，reference_impact.rs）：字段按 core handler 实读。
    "reference-impact": {
        "required": ["root", "target"],
        "properties": {"root": {"type": "string"}, "target": {"type": "object", "required": ["kind"]},
                       "at": {"type": "string"}},
    },
    "reference-impact-verify": {
        "required": ["root"],
        "properties": {"root": {"type": "string"},
                       "report_id": {"type": "string", "pattern": "^ref_[0-9a-f]{16}$"},
                       "report": {"type": "object"}},
    },
    "reference-impact-locate": {
        "required": ["root"],
        "properties": {"root": {"type": "string"}, "locator": {"type": "string"},
                       "location": {"type": "object"}},
    },
    "reference-impact-save": {
        "required": ["root", "target", "confirm"],
        "properties": {"root": {"type": "string"}, "target": {"type": "object", "required": ["kind"]},
                       "confirm": {"type": "boolean"}, "out_path": {"type": "string"},
                       "at": {"type": "string"}},
    },
    # V6-20 离线包源（Rust op，package_source.rs）：字段按 core handler 实读。
    "package-source-list": {
        "required": ["source"],
        "properties": {"source": {"type": "string", "minLength": 1},
                       "trust_path": {"type": "string"}, "trust": {"type": "object"},
                       "root": {"type": "string"}},
    },
    "package-source-show": {
        "required": ["source", "id"],
        "properties": {"source": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{1,63}$"},
                       "version": {"type": "string"}, "trust_path": {"type": "string"},
                       "trust": {"type": "object"}, "root": {"type": "string"}},
    },
    "package-installed-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "source": {"type": "string"}, "trust_path": {"type": "string"},
                       "trust": {"type": "object"}},
    },
    "package-installed-show": {
        "required": ["root", "id"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{1,63}$"},
                       "version": {"type": "string"}, "trust_path": {"type": "string"},
                       "trust": {"type": "object"}},
    },
    "package-verify": {
        "required": ["id"],
        "properties": {"id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{1,63}$"},
                       "version": {"type": "string"}, "source": {"type": "string"},
                       "root": {"type": "string"}, "trust_path": {"type": "string"},
                       "trust": {"type": "object"}, "at": {"type": "string"}},
    },
    "package-install": {
        "required": ["root", "source", "id", "confirm"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "source": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{1,63}$"},
                       "version": {"type": "string"}, "confirm": {"type": "boolean"},
                       "trust_path": {"type": "string"}, "trust": {"type": "object"},
                       "at": {"type": "string"}, "by": {"type": "string"},
                       "repo": {"type": "string"}},
    },
    "package-upgrade": {
        "required": ["root", "source", "id", "confirm"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "source": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{1,63}$"},
                       "version": {"type": "string"}, "confirm": {"type": "boolean"},
                       "trust_path": {"type": "string"}, "trust": {"type": "object"},
                       "at": {"type": "string"}, "by": {"type": "string"},
                       "repo": {"type": "string"}},
    },
    "package-uninstall": {
        "required": ["root", "id", "confirm"],
        "properties": {"root": {"type": "string", "minLength": 1},
                       "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{1,63}$"},
                       "version": {"type": "string"}, "confirm": {"type": "boolean"},
                       "ack_dependents": {"type": "boolean"},
                       "at": {"type": "string"}, "by": {"type": "string"},
                       "repo": {"type": "string"}},
    },
    "package-audit-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1}},
    },
})


#: 弃用传递：旧名保留，replaced_by 必须是真实 entry。当前只登记 dispatch 里已确认的别名。
DEPRECATED = {
    # dispatch 的 `"iade-workbench-graph" | "workbench-graph"` 是同一实现的别名；
    # 新名 workbench-graph 作为替代者，旧名保留可定位。
    "iade-workbench-graph": {"status": "deprecated", "replaced_by": "workbench-graph"},
}

#: 字段名 → JSON Schema type 的保守映射（只做字段名/文档明确可支撑的判定；
#: 模糊字段用联合类型或留空，不把未知值猜成 string）。
INT_FIELDS = frozenset({
    "app_major", "expected_revision", "limit", "max_sections", "max_steps",
    "min_support", "offset", "release_version", "seed", "start_at_ms",
})
BOOL_FIELDS = frozenset({
    "allow_rollback", "confirm", "confirm_gate", "manifest", "recursive",
    "recompute", "reorder", "strict", "with_provenance", "with_spans",
})
STRING_FIELDS = frozenset({
    "action", "actor", "artifact_path", "at", "base_digest", "base_markdown",
    "base_root", "bytes_path", "capability", "catalog_path", "channel", "code",
    "conflict", "created_at", "decision", "device_id", "dir", "doc",
    "document_id", "docx_path", "epub_path", "evidence_dir", "field", "file",
    "fingerprint", "format", "fragment_id", "from_schema", "history", "home",
    "id", "kind", "lang", "level", "locale", "manifest_path", "markdown",
    "mime", "mode", "name", "need", "new_root",
    "old_id", "old_root", "op", "operation", "out_dir", "out_path",
    "output_preset", "pack_root", "package_path", "path", "pipeline",
    "plan_digest", "plan_sha", "preflight_digest", "preset", "private_key",
    "project_id", "query", "ranker_version", "reason", "recipe_id",
    "root", "run_dir", "sort", "spec_digest",
    "stage", "subject_digest", "subject_sha256", "task_id", "text",
    "title", "to_schema", "trust", "trust_path", "until", "zip_path",
})
ARRAY_FIELDS = frozenset({
    "assets", "available", "block_ids", "blocks", "changed", "docs", "documents",
    "font_hashes", "formats", "forms", "jobs", "local", "log", "modules", "objects",
    "old_blocks", "outline", "outputs", "pages", "packs", "presets", "projects",
    "remote", "resolutions", "slots", "sources", "tombstones", "variables",
})
OBJECT_FIELDS = frozenset({
    "audit", "claim", "decisions", "draft", "dry_run", "edit", "evidence",
    "grant", "granularity", "graph", "import", "ledger", "lock", "order",
    "order_ref", "overlay", "pack", "patch", "plan", "prefs", "project",
    "provenance", "receipt", "recipe", "release", "result", "run", "run_ref",
    "spec", "state", "style", "suggestion", "task", "trace", "update", "values",
    "source", "sdir", "new_graph", "old_graph", "template",
})
UNION_FIELDS = {
    "inputs": ["object", "array"],
    "index": ["integer", "object"],
    "budget": ["object", "integer", "number"],
    "profile": ["string", "object"],
    "from": ["object", "string"],
    "to": ["object", "string"],
    "base": ["object", "string"],
    "ours": ["object", "string"],
    "theirs": ["object", "string"],
    "artifact": ["object", "string"],
    "contents": ["object", "array"],
    "archive": ["object", "string"],
    "old": ["object", "string"],
    "new": ["object", "string"],
    "edited": ["object", "string"],
}
STRING_ARRAY_FIELDS = frozenset({
    "available", "block_ids", "changed", "docs", "font_hashes", "formats", "local",
    "log", "modules", "packs", "presets", "projects", "remote",
    "resolutions", "slots", "tombstones", "variables",
})
OBJECT_ARRAY_FIELDS = frozenset({
    "blocks", "documents", "jobs", "objects", "old_blocks", "outline", "outputs",
    "pages", "sources",
})
ANY_FIELDS = frozenset({"value"})
DIGEST_FIELDS = frozenset({
    "base_digest", "bytes_sha", "digest", "plan_digest", "plan_sha",
    "preflight_digest", "sha256", "spec_digest", "subject_digest",
    "subject_sha256",
})


def _split_segments(text: str) -> list[str]:
    """按顶层逗号/分号切段；括号/反引号里的逗号不切（保留默认值、范围说明）。"""
    segs: list[str] = []
    buf: list[str] = []
    depth = 0
    in_tick = False
    for ch in text:
        if ch == "`":
            in_tick = not in_tick
            buf.append(ch)
            continue
        if not in_tick:
            if ch in "([{（":
                depth += 1
            elif ch in ")]}）":
                depth = max(0, depth - 1)
            elif ch in ",，;；" and depth == 0:
                segs.append("".join(buf))
                buf = []
                continue
        buf.append(ch)
    if buf:
        segs.append("".join(buf))
    return segs


def _field_specs(request: str) -> dict[str, dict]:
    """解析请求字段说明 → {field: {optional, array, contexts}}（字段名只来自反引号）。"""
    out: dict[str, dict] = {}
    for seg in _split_segments(request or ""):
        for m in re.finditer(r"`([^`]+)`", seg):
            raw = m.group(1).strip()
            if "{" in raw.split(":", 1)[0] or "}" in raw.split(":", 1)[0]:
                continue
            after = seg[m.end():m.end() + 1].strip()
            head = raw.split(":", 1)[0]
            for part in re.split(r"[/,+]", head):
                part = part.strip()
                if not part:
                    continue
                optional = part.endswith("?") or after == "?"
                array = part.endswith("[]")
                name = part.rstrip("?").removesuffix("[]").strip()
                if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
                    continue
                ctx = seg[m.end():].lstrip("? ").strip(" :：")
                slot = out.setdefault(name, {"optional": False, "array": False, "contexts": []})
                slot["optional"] = slot["optional"] or optional
                slot["array"] = slot["array"] or array
                if ctx and ctx not in slot["contexts"]:
                    slot["contexts"].append(ctx[:500])
    return out


def _enum_values(ctx: str) -> list[str]:
    """从说明里抽 slash 枚举（如 insert/update/delete/move），拒绝 schema 名。"""
    candidates: list[str] = []
    candidates.extend(re.findall(r"[（(]([^）)]*)[）)]", ctx))
    bare = re.sub(r"^[:：]\s*", "", ctx)
    bare = re.sub(r"^\[([^\]]+)\]", r"\1", bare)
    candidates.insert(0, bare.split("（", 1)[0].strip())
    for cand in candidates:
        s = cand.replace("**", "").strip().strip("`[]")
        if not s or "nf-" in s or " " in s or len(s) > 120:
            continue
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9][A-Za-z0-9_.-]*)+", s):
            continue
        vals = [v.strip() for v in s.split("/")]
        if all(v and len(v) <= 24 and v.lower() not in ("true", "false") for v in vals):
            return vals
    return []


def _explicit_type(ctx: str) -> str | None:
    m = re.match(r"^\s*(int|integer|str|string|bool|boolean|object|array|dir)\b", ctx)
    if not m:
        return None
    return {"int": "integer", "integer": "integer", "str": "string", "string": "string",
            "dir": "string", "bool": "boolean", "boolean": "boolean",
            "object": "object", "array": "array"}[m.group(1)]


def _default_value(ctx: str) -> object | None:
    m = re.search(r"默认\s*([^\s，,）)]+)", ctx)
    if not m:
        return None
    raw = m.group(1).strip("`").strip()
    if raw in ("true", "false"):
        return raw == "true"
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if re.fullmatch(r'"[^"]*"', raw):
        return raw[1:-1]
    if re.fullmatch(r"[A-Za-z0-9_.-]+", raw):
        return raw
    return None


def _property_schema(name: str, spec: dict) -> dict:
    ctx = " ".join(spec.get("contexts") or []).strip()
    enum = _enum_values(ctx)
    explicit = _explicit_type(ctx)
    schema: dict = {}
    if ctx:
        schema["description"] = ctx[:240]
    if name in ANY_FIELDS and explicit is None and not enum:
        return schema
    if enum:
        typ: object = "array" if (spec.get("array") or (name in ARRAY_FIELDS)) else "string"
    elif explicit:
        typ = explicit
    elif spec.get("array"):
        typ = "array"
    elif name in INT_FIELDS:
        typ = "integer"
    elif name in BOOL_FIELDS:
        typ = "boolean"
    elif name in OBJECT_FIELDS:
        typ = "object"
    elif name == "inputs" and (spec.get("array") or name in UNION_FIELDS and "array" in UNION_FIELDS[name]):
        typ = "array" if spec.get("array") else UNION_FIELDS[name]
    elif name in UNION_FIELDS:
        typ = list(UNION_FIELDS[name])
    elif name in ARRAY_FIELDS:
        typ = "array"
    elif name in STRING_FIELDS:
        typ = "string"
    else:
        typ = "string"
    schema["type"] = typ
    if typ == "array" or (isinstance(typ, list) and "array" in typ):
        if enum:
            schema["items"] = {"type": "string", "enum": enum}
        elif name in STRING_ARRAY_FIELDS or name == "inputs":
            schema["items"] = {"type": "string"}
        elif name in OBJECT_ARRAY_FIELDS:
            schema["items"] = {"type": "object"}
        else:
            schema["items"] = {}
    if enum and typ != "array":
        schema["enum"] = enum
    default = _default_value(ctx)
    if default is not None and typ in ("integer", "boolean", "string"):
        if (typ == "integer" and isinstance(default, int) and not isinstance(default, bool)) \
                or (typ == "boolean" and isinstance(default, bool)) \
                or (typ == "string" and isinstance(default, str) and not enum or enum and default in enum):
            schema["default"] = default
    if typ == "integer" or typ == "number" or (isinstance(typ, list) and ("integer" in typ or "number" in typ)):
        if "≥" in ctx or ">=" in ctx:
            m = re.search(r"(?:≥|>=)\s*(\d+)", ctx)
            if m:
                schema["minimum"] = int(m.group(1))
        if "≤" in ctx or "<=" in ctx:
            m = re.search(r"(?:≤|<=)\s*(\d+)", ctx)
            if m:
                schema["maximum"] = int(m.group(1))
        m = re.search(r"(\d+)\s*[–—\-~]\s*(\d+)", ctx)
        if m:
            schema["minimum"] = int(m.group(1))
            schema["maximum"] = int(m.group(2))
    if name in DIGEST_FIELDS and (name.endswith("_digest") or name.endswith("_sha256")
                                  or name in ("digest", "sha256", "bytes_sha")
                                  or "64" in ctx):
        schema["pattern"] = "^[0-9a-f]{64}$"
    return schema


#: V6-58 统一任务中心（Rust task_center.rs；nf-task-center/1 + operation/list/log/verify）：字段按 core handler 实读。
#: 读 4：show/list/logs/verify；写 4：submit/run/cancel/retry（fs_write + edit + consent + confirm + reason）。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "task-center-submit": {
        "required": ["root", "kind", "confirm", "reason"],
        "anyOf": [{"required": ["input"]}, {"required": ["content"]}],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "kind": {"type": "string", "enum": ["import", "assemble", "export", "ccos", "ai"]},
            "title": {"type": "string"}, "input": {"type": "string"}, "content": {"type": "string"},
            "pace_ms": {"type": "integer", "minimum": 0, "maximum": 60000},
            "idempotency_key": {"type": "string", "minLength": 1, "maxLength": 128},
            "submitted_via": {"type": "string", "enum": ["cli", "mcp", "studio"]},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"},
            "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "task-center-run": {
        "required": ["root", "id", "confirm", "reason"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1},
            "resume": {"type": "boolean"}, "confirm": {"type": "boolean"}, "reason": {"type": "string"},
            "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "task-center-cancel": {
        "required": ["root", "id", "confirm", "reason"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"},
            "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "task-center-retry": {
        "required": ["root", "id", "confirm", "reason"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1},
            "retry_key": {"type": "string", "minLength": 1, "maxLength": 128},
            "submitted_via": {"type": "string", "enum": ["cli", "mcp", "studio"]},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"},
            "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "task-center-show": {
        "required": ["root", "id"],
        "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}},
    },
    "task-center-list": {
        "required": ["root"],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "kind": {"type": "string", "enum": ["import", "assemble", "export", "ccos", "ai"]},
            "status": {"type": "string", "enum": ["queued", "running", "succeeded", "failed", "cancelled"]},
            "submitted_via": {"type": "string", "enum": ["cli", "mcp", "studio"]},
        },
    },
    "task-center-logs": {
        "required": ["root", "id"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1},
            "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
            "level": {"type": "string", "enum": ["info", "warn", "error"]},
        },
    },
    "task-center-verify": {
        "required": ["root", "id"],
        "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}},
    },
})

#: V6-59 工作区可携带包（Rust workspace_bundle.rs；nf-workspace-bundle/1 + export/import/verify/show/list）：字段按 core handler 实读。
#: 读 3：show/verify/list；写 2：export/import（fs_write + edit + consent + confirm + reason）。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "workspace-bundle-export": {
        "required": ["root", "order_id", "confirm", "reason"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "order_id": {"type": "string", "minLength": 1},
            "out": {"type": "string", "minLength": 1},
            "project_id": {"type": "string", "minLength": 1}, "project_name": {"type": "string", "minLength": 1},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"},
            "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "workspace-bundle-import": {
        "required": ["root", "zip", "confirm", "reason"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "zip": {"type": "string", "minLength": 1},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"},
            "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "workspace-bundle-verify": {
        "required": [],
        "anyOf": [{"required": ["zip"]}, {"required": ["bundle_id"]}],
        "properties": {
            "zip": {"type": "string", "minLength": 1}, "bundle_id": {"type": "string", "minLength": 1},
            "root": {"type": "string", "minLength": 1},
        },
    },
    "workspace-bundle-show": {
        "required": [],
        "anyOf": [{"required": ["zip"]}, {"required": ["bundle_id"]}],
        "properties": {
            "zip": {"type": "string", "minLength": 1}, "bundle_id": {"type": "string", "minLength": 1},
            "root": {"type": "string", "minLength": 1},
        },
    },
    "workspace-bundle-list": {
        "required": ["root"],
        "properties": {"root": {"type": "string", "minLength": 1}},
    },
})


#: V6-60 我的动作（Rust my_action.rs；nf-my-action/1 + operation/list/show/run）：字段按 core handler 实读。
#: 读 2：list/show；写 3：save/update/run（fs_write；save/update capability edit，run capability run 且逐步骤再判写门）。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "my-action-save": {
        "required": ["root", "action", "confirm", "reason"],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "action": {"type": "object"},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"},
            "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "my-action-update": {
        "required": ["root", "action", "confirm", "reason"],
        "anyOf": [{"required": ["id"]}, {"required": ["name"]}],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "id": {"type": "string", "minLength": 1}, "name": {"type": "string", "minLength": 1},
            "action": {"type": "object"},
            "expected_version": {"type": "integer", "minimum": 1},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"},
            "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "my-action-list": {"required": ["root"], "properties": {"root": {"type": "string", "minLength": 1}}},
    "my-action-show": {
        "required": ["root"],
        "anyOf": [{"required": ["id"]}, {"required": ["name"]}],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "id": {"type": "string", "minLength": 1}, "name": {"type": "string", "minLength": 1},
            "version": {"type": "integer", "minimum": 1},
            "params": {"type": "object"},
        },
    },
    "my-action-run": {
        "required": ["root"],
        "anyOf": [{"required": ["id"]}, {"required": ["name"]}],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "id": {"type": "string", "minLength": 1}, "name": {"type": "string", "minLength": 1},
            "version": {"type": "integer", "minimum": 1},
            "params": {"type": "object"},
            "approve_steps": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            "at": {"type": "string"}, "by": {"type": "string"},
        },
    },
})

#: V6-61 锁定槽位/保护对象（Rust protection_lock.rs；nf-protection-lock/1 + operation/list/show/digest/guard）：
#: 只读 4（list/show/digest/check-change 零写 root）；写 2（create/release：fs_write + edit + consent + confirm/reason + 具名人类 by）。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "protection-lock-create": {
        "required": ["root", "target", "digest", "reason", "confirm"],
        "anyOf": [{"required": ["locked_by"]}, {"required": ["by"]}],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "target": {"type": "object"},
            "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "reason": {"type": "string", "minLength": 1},
            "locked_by": {"type": "object"},
            "by": {"type": "string"}, "by_name": {"type": "string"}, "name": {"type": "string"},
            "role": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"},
        },
    },
    "protection-lock-release": {
        "required": ["root", "id", "reason", "confirm"],
        "anyOf": [{"required": ["released_by"]}, {"required": ["by"]}],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "id": {"type": "string", "pattern": "^pl_[0-9a-f]{16}$"},
            "reason": {"type": "string", "minLength": 1}, "release_reason": {"type": "string", "minLength": 1},
            "released_by": {"type": "object"},
            "by": {"type": "string"}, "by_name": {"type": "string"}, "name": {"type": "string"},
            "role": {"type": "string"}, "confirm": {"type": "boolean"}, "at": {"type": "string"},
        },
    },
    "protection-lock-list": {
        "required": ["root"],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "status": {"enum": ["active", "released"]},
            "kind": {"enum": ["path", "field", "block", "slot"]},
            "path": {"type": "string", "minLength": 1},
        },
    },
    "protection-lock-show": {
        "required": ["root", "id"],
        "properties": {"root": {"type": "string", "minLength": 1}, "id": {"type": "string", "minLength": 1}},
    },
    "protection-lock-digest": {
        "required": ["root", "target"],
        "properties": {"root": {"type": "string", "minLength": 1}, "target": {"type": "object"}},
    },
    "protection-lock-check-change": {
        "required": ["root"],
        "anyOf": [{"required": ["changes"]}, {"required": ["path", "before", "after"]}],
        "properties": {
            "root": {"type": "string", "minLength": 1},
            "changes": {"type": "array", "items": {"type": "object"}},
            "path": {"type": "string", "minLength": 1},
            "before": {"type": "string"}, "after": {"type": "string"},
        },
    },
})

#: V6-62 装配视图（Rust assembly_view.rs；nf-assembly-view/1 + selection/actions/operation）：字段按 core handler 实读。
#: 读 3：show/select/actions；写 2：submit-task/execute（fs_write + edit + consent + confirm + reason）。
DOCUMENTED_SCHEMA_OVERRIDES.update({
    "assembly-view-show": {
        "required": ["root", "order_id"],
        "properties": {"root": {"type": "string", "minLength": 1}, "order_id": {"type": "string", "minLength": 1}},
    },
    "assembly-view-select": {
        "required": ["root", "order_id", "node_id"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "order_id": {"type": "string", "minLength": 1}, "node_id": {"type": "string", "minLength": 1},
            "against": {"type": "string", "minLength": 1}, "expected_view_digest": {"type": "string"}, "expected_node_digest": {"type": "string"},
        },
    },
    "assembly-view-actions": {
        "required": ["root", "order_id"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "order_id": {"type": "string", "minLength": 1},
            "node_id": {"type": "string", "minLength": 1},
        },
    },
    "assembly-view-submit-task": {
        "required": ["root", "order_id", "node_id", "confirm", "reason"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "order_id": {"type": "string", "minLength": 1}, "node_id": {"type": "string", "minLength": 1},
            "kind": {"type": "string", "enum": ["import", "assemble", "export", "ccos", "ai"]}, "title": {"type": "string"},
            "input": {"type": "string"}, "content": {"type": "string"}, "idempotency_key": {"type": "string"},
            "submitted_via": {"type": "string", "enum": ["cli", "mcp", "studio"]},
            "expected_view_digest": {"type": "string"}, "expected_node_digest": {"type": "string"},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
    "assembly-view-execute": {
        "required": ["root", "order_id", "node_id", "confirm", "reason"],
        "properties": {
            "root": {"type": "string", "minLength": 1}, "order_id": {"type": "string", "minLength": 1}, "node_id": {"type": "string", "minLength": 1},
            "expected_view_digest": {"type": "string"}, "expected_node_digest": {"type": "string"},
            "confirm": {"type": "boolean"}, "reason": {"type": "string"}, "by": {"type": "string"}, "at": {"type": "string"},
        },
    },
})

def _input_schema(o: dict, doc: dict) -> dict:
    name = o["name"]
    if not o.get("documented"):
        extra = EXTRA_REQUEST_SPECS.get(name)
        if extra:
            schema = {
                "type": "object",
                "properties": copy.deepcopy(extra.get("properties") or {}),
                "required": list(extra.get("required") or []),
                "additionalProperties": False,
                "description": "CLI.md §3 未登记；字段按 core handler 静态核对补录",
                "x-schema-source": "core-handler",
            }
            if extra.get("anyOf"):
                schema["anyOf"] = copy.deepcopy(extra["anyOf"])
            return schema
        return {
            "type": "object",
            "properties": {},
            "additionalProperties": True,
            "description": "未文档化 op：字段尚未从 CLI.md §3 取得，按核心实现校验",
        }
    request = o.get("request") or ""
    specs = _field_specs(request)
    if not specs and name in REQUEST_ALIASES:
        alias, omit = REQUEST_ALIASES[name]
        specs = _field_specs((doc.get(alias) or {}).get("request", ""))
        for key in omit:
            specs.pop(key, None)
    props = {field: _property_schema(field, spec) for field, spec in sorted(specs.items())}
    required = sorted(field for field, spec in specs.items() if not spec.get("optional"))
    if name.startswith("iade-"):
        # core 里所有 iade-* 入口都走 now(req)，可接可选的确定性 created_at（CLI.md 个别行省略）。
        props.setdefault("created_at", {"type": "string"})
    override = DOCUMENTED_SCHEMA_OVERRIDES.get(name)
    if override:
        schema = {
            "type": "object",
            "properties": copy.deepcopy(override.get("properties") or {}),
            "required": list(override.get("required") or []),
            "additionalProperties": False,
            "description": "CLI.md 简写按 core handler 补正（斜杠备选/对象类型）",
            "x-schema-source": "cli-doc+core-handler",
        }
        if override.get("anyOf"):
            schema["anyOf"] = copy.deepcopy(override["anyOf"])
        return schema
    # 已文档化 op 一律封闭（无字段即不接受额外字段）；未文档 op 在 build 开头已用开放对象。
    ap = False
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": ap,
        **({"x-request-alias": REQUEST_ALIASES[name][0]} if not specs and name in REQUEST_ALIASES else {}),
    }


def _output_schema(o: dict) -> dict:
    name = o["name"]
    if name == "canonical":
        return {
            "type": "object",
            "properties": {
                "canonical": {"type": "string"},
                "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            },
            "required": ["canonical", "digest"],
            "additionalProperties": False,
            "description": "规范 JSON 文本与其 sha256 digest",
        }
    result = (o.get("result") or "").strip()
    return {
        "type": "object",
        "description": (result[:500] if result else "输出以核心信封 result 为准"),
        "additionalProperties": True,
    }


def _errors(o: dict) -> list[str]:
    found = re.findall(r"NF-[A-Z]+-\d+", (o.get("request") or "") + " " + (o.get("result") or "")
                       + " " + (o.get("exit") or ""))
    return sorted(set(found))


def _replace_fixture_paths(value: object) -> object:
    """golden 请求里的 $fixtures/ / fixtures/ 改成仓库相对路径（只用于 examples 文档）。"""
    if isinstance(value, str):
        if value.startswith("$fixtures/"):
            return "app/fixtures/" + value[len("$fixtures/"):]
        if value.startswith("fixtures/"):
            return "app/fixtures/golden/" + value
        return value
    if isinstance(value, list):
        return [_replace_fixture_paths(x) for x in value]
    if isinstance(value, dict):
        return {k: _replace_fixture_paths(v) for k, v in value.items()}
    return value


def _golden_examples() -> dict[str, list[dict]]:
    """从既有协议 golden 夹具收 examples（只在 input/output 都过自身 schema 时收）。

    不是新造成功样例：只搬运仓库里已经存在的请求/期望结果；失败样例不收，
    过不了当前 schema 的样例也不收（由 warnings 保留欠账）。
    """
    out: dict[str, list[dict]] = {}
    ops_dir = ROOT / "app" / "fixtures" / "golden" / "ops"
    if ops_dir.is_dir():
        for f in sorted(ops_dir.glob("*/*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(d, dict) or "request" not in d:
                continue
            if (d.get("expect") or {}).get("ok") is not True:
                continue
            exp = d.get("expected") or {}
            if exp.get("ok") is not True or "result" not in exp:
                continue
            out.setdefault(f.parent.name, []).append({
                "name": "%s-%s" % (f.parent.name, f.stem),
                "input": _replace_fixture_paths(d["request"]),
                "output": exp["result"],
            })
    golden_dir = ROOT / "app" / "fixtures" / "golden" / "golden"
    if golden_dir.is_dir():
        for case in sorted(golden_dir.iterdir()):
            meta_p, req_p, exp_p = case / "meta.json", case / "request.json", case / "expected.json"
            if not (meta_p.is_file() and req_p.is_file() and exp_p.is_file()):
                continue
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
                req = json.loads(req_p.read_text(encoding="utf-8"))
                exp = json.loads(exp_p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            op = meta.get("op")
            if not isinstance(op, str) or exp.get("ok") is not True or "result" not in exp:
                continue
            out.setdefault(op, []).append({
                "name": "%s-%s" % (op, case.name),
                "input": _replace_fixture_paths(req),
                "output": exp["result"],
            })
    return out


def _load_captured_write_examples() -> dict[str, list[dict]]:
    """V6-04 S5：临时沙箱实跑 core 捕获的写能力 golden（输入/输出，路径已归一化）。

    只在 curated/golden-fixture 没有 examples 时作为 fallback 使用；captured 是实跑结果，
    不是 schema 骨架。
    """
    if not GOLDEN_WRITE_EXAMPLES.is_file():
        return {}
    try:
        doc = json.loads(GOLDEN_WRITE_EXAMPLES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if doc.get("schema") != "nf-capability-golden/1":
        return {}
    out = doc.get("examples")
    return out if isinstance(out, dict) else {}


def _examples_for(name: str, inp: dict, out: dict, golden: dict[str, list[dict]],
                  captured: dict[str, list[dict]] | None = None) -> list[dict]:
    result = copy.deepcopy(EXAMPLES.get(name, []))
    seen = {x.get("name") for x in result}
    for ex in golden.get(name, []):
        if ex.get("name") in seen:
            continue
        if validate_instance(ex.get("input"), inp):
            continue
        if "output" in ex and validate_instance(ex["output"], out):
            continue
        result.append(ex)
        seen.add(ex.get("name"))
    if not result:
        for ex in (captured or {}).get(name, []):
            if validate_instance(ex.get("input"), inp):
                continue
            if "output" in ex and validate_instance(ex["output"], out):
                continue
            result.append(copy.deepcopy(ex))
            break
    return result


def _shape_value(name: str, schema: dict) -> object:
    """为一个 input_schema 字段造最小的合法占位值（只用于 input-shape 例，不声称可执行成功）。"""
    if not isinstance(schema, dict):
        return {}
    if "enum" in schema and schema["enum"]:
        return copy.deepcopy(schema["enum"][0])
    if "default" in schema:
        return copy.deepcopy(schema["default"])
    typ = schema.get("type")
    if isinstance(typ, list):
        typ = next((t for t in typ if t != "null"), None)
    if typ == "string":
        if name in DIGEST_FIELDS or schema.get("pattern") == "^[0-9a-f]{64}$":
            return "0" * 64
        return "example-" + name
    if typ in ("integer", "number"):
        return int(schema.get("minimum", 1))
    if typ == "boolean":
        return False
    if typ == "array":
        min_items = int(schema.get("minItems", 0))
        if min_items <= 0:
            return []
        item = schema.get("items") if isinstance(schema.get("items"), dict) else {}
        return [_shape_value(name, item) for _ in range(min_items)]
    if typ == "object":
        return {}
    if isinstance(schema.get("allOf"), list):
        return {}
    return {}


def _shape_example(name: str, schema: dict) -> dict:
    """写能力缺 golden 示例时的最小 input-shape（无 output，不是成功回执）。

    名称固定带 `-input-shape` 后缀，warnings() 会把它单列为「契约通过、未实跑」的
    欠账；validate() 只按 input_schema 验证，不伪造 output。
    """
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = list(schema.get("required") or [])
    payload = {field: _shape_value(field, props.get(field) or {}) for field in required}
    if isinstance(schema.get("anyOf"), list):
        for alt in schema["anyOf"]:
            if not isinstance(alt, dict) or not alt.get("required"):
                continue
            need = list(alt["required"])
            if not any(k in payload for k in need):
                for field in need:
                    payload.setdefault(field, _shape_value(field, props.get(field) or {}))
                break
    return {"name": name + "-input-shape", "input": payload}


def _bucket_names() -> set[str]:
    caps = json.loads(CAPS.read_text(encoding="utf-8")).get("capabilities", {})
    return {v for v in caps.values() if isinstance(v, str)}


def build() -> dict:
    payload = nf_tools.build(ROOT)
    caps = json.loads(CAPS.read_text(encoding="utf-8")).get("capabilities", {})
    doc = nf_tools.parse_doc(ROOT)
    golden = _golden_examples()
    captured = _load_captured_write_examples()
    entries = []
    for o in sorted(payload["ops"], key=lambda x: x["name"]):
        name = o["name"]
        se = o.get("side_effect") or "unknown"
        if se not in ("none", "fs_write"):
            raise SystemExit("op %s 的 side_effect 未分类（unknown 不入场）" % name)
        # 只读 = 无能力桶 + side_effect none。带 capability 桶的 op 是需授权动作
        #（如 order-release 是纯内存变换 side_effect=none，但属于 run 能力 → 不是 read-only）。
        cap = caps.get(name)
        read_only = se == "none" and not cap
        if se == "fs_write" and not cap:
            raise SystemExit("写 op %s 没有 capability 桶（风险/授权不可缺席）" % name)
        dep = DEPRECATED.get(name) or {}
        summary = "%s（%s）" % (name, (o.get("request") or "")[:120])
        inp = _input_schema(o, doc)
        out = _output_schema(o)
        examples = _examples_for(name, inp, out, golden, captured)
        if not read_only and not examples:
            examples = [_shape_example(name, inp)]
        entries.append({
            "name": name,
            "title": name,
            "summary": summary,
            "input_schema": inp,
            "output_schema": out,
            "annotations": {
                "readOnlyHint": read_only,
                "destructiveHint": False,
                "idempotentHint": read_only,
                "openWorldHint": False,
            },
            "side_effect": se,
            "capability": cap,
            "consent_required": not read_only,
            "status": dep.get("status", "active"),
            "deprecated": bool(dep),
            "replaced_by": dep.get("replaced_by"),
            "surfaces": {
                "cli": {"command": name} if o.get("documented") else None,
                # 每个能力发布独立 MCP 工具（名字 = op 名，参数 = input_schema）；
                # 写工具的 ingress consent + capability grant 闸在 OpsRuntime 执行前判。
                "mcp": {"tool": name},
                "ui": {"catalog": "studio-command-palette", "kind": "inspect"},
                "tui": {"catalog": "nf-tui --capabilities", "kind": "inspect"},
                "nf_tools": True,
            },
            "examples": examples,
            "errors": _errors(o),
        })
    doc = {"schema": "nf-capability-registry/1", "version": VERSION, "entries": entries}
    d = hashlib.sha256(canonical_bytes(doc)).hexdigest()
    doc["registry_digest"] = d
    return doc


def render(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def _help_lines(doc: dict) -> list[str]:
    lines = []
    for e in doc["entries"]:
        risk = "读" if e["annotations"]["readOnlyHint"] else "写"
        bits = [risk]
        if e["capability"]:
            bits.append(e["capability"])
        if e["deprecated"]:
            bits.append("deprecated%s" % ("→" + str(e["replaced_by"]) if e["replaced_by"] else ""))
        lines.append("  %-28s %s" % (e["name"], "[" + "/".join(bits) + "] " + e["summary"][:92]))
    return lines


def help_module_text(doc: dict) -> str:
    lines = _help_lines(doc)
    payload = "\n".join(lines)
    return (
        '"""生成物 · 请勿手改；生成：python scripts/nf_capabilities.py --write。\n'
        'CLI help 的注册表视图（registry_digest 与 app/capability-registry.json 同源）。"""\n'
        "REGISTRY_SCHEMA = %r\n" % doc["schema"]
        + "REGISTRY_VERSION = %r\n" % doc["version"]
        + "REGISTRY_DIGEST = %r\n" % doc["registry_digest"]
        + "TEXT = %r\n" % payload
    )


def mcp_tool_defs(doc: dict) -> list[dict]:
    tools = []
    for e in doc["entries"]:
        surf = e.get("surfaces") or {}
        mcp = surf.get("mcp")
        if not isinstance(mcp, dict) or not mcp.get("tool"):
            continue
        desc = e["summary"]
        if not e["annotations"]["readOnlyHint"]:
            desc += " [写能力：需 params._meta.consent=true + 会话 capability 授权]"
        if e.get("deprecated"):
            desc += " [deprecated%s]" % ("，替代：" + str(e["replaced_by"]) if e.get("replaced_by") else "")
        tools.append({
            "name": e["name"],
            "title": e["title"],
            "description": desc,
            "inputSchema": e["input_schema"],
            "outputSchema": e["output_schema"],
            "annotations": e["annotations"],
            "registry_digest": doc["registry_digest"],
        })
    return tools


def mcp_payload(doc: dict) -> dict:
    return {
        "schema": "nf-mcp-capability-tools/1",
        "registry_schema": doc["schema"],
        "registry_version": doc["version"],
        "registry_digest": doc["registry_digest"],
        "tools": mcp_tool_defs(doc),
    }


def mcp_text(doc: dict) -> str:
    return json.dumps(mcp_payload(doc), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def tui_catalog_text(doc: dict) -> str:
    keep = []
    for e in doc["entries"]:
        surf = e.get("surfaces") or {}
        tui = surf.get("tui")
        if not isinstance(tui, dict):
            continue
        keep.append({
            "name": e["name"], "title": e["title"], "summary": e["summary"],
            "risk": "read" if e["annotations"]["readOnlyHint"] else "write",
            "side_effect": e["side_effect"], "capability": e["capability"],
            "read_only": e["annotations"]["readOnlyHint"],
            "consent_required": e["consent_required"], "status": e["status"],
            "deprecated": e["deprecated"], "replaced_by": e["replaced_by"],
            "required": list((e["input_schema"] or {}).get("required") or []),
            "input_fields": sorted((e["input_schema"] or {}).get("properties") or {}),
            "output_fields": sorted((e["output_schema"] or {}).get("properties") or {}),
            "input_schema": e["input_schema"],
            "output_schema": e["output_schema"],
            "surfaces": surf,
            "examples": len(e.get("examples") or []),
            "errors": list(e.get("errors") or []),
        })
    return (
        '"""生成物 · 请勿手改；生成：python scripts/nf_capabilities.py --write。"""\n'
        "REGISTRY_VERSION = %r\n" % doc["version"]
        + "REGISTRY_DIGEST = %r\n" % doc["registry_digest"]
        + "CAPABILITIES = " + pprint.pformat(keep, width=96, sort_dicts=False) + "\n"
    )


def validate(doc: dict) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict) or doc.get("schema") != "nf-capability-registry/1":
        return ["顶层 schema 必须是 nf-capability-registry/1"]
    names = [e.get("name") for e in doc.get("entries", [])]
    if len(names) != len(set(names)):
        errs.append("entries[].name 重复")
    try:
        dispatch = set(nf_tools.parse_dispatch(ROOT)) | set(nf_tools.PY_OPS)
    except Exception:  # noqa: BLE001 - 缺 dispatch 时由 --check 的其它面报告，不在这里吞掉
        dispatch = set()
    if dispatch:
        missing = sorted(dispatch - set(names))
        ghost = sorted(set(names) - dispatch)
        if missing:
            errs.append("dispatch 有 op 无 registry entry：%s" % ", ".join(missing[:5]))
        if ghost:
            errs.append("registry entry 无 dispatch handler：%s" % ", ".join(ghost[:5]))
    body = {k: v for k, v in doc.items() if k != "registry_digest"}
    want = hashlib.sha256(canonical_bytes(body)).hexdigest()
    if doc.get("registry_digest") != want:
        errs.append("registry_digest 不符：%s != %s" % (doc.get("registry_digest"), want))
    buckets = _bucket_names()
    by_name = {e.get("name"): e for e in doc.get("entries", [])}
    for e in doc.get("entries", []):
        name = e.get("name")
        se = e.get("side_effect")
        cap = e.get("capability")
        ann = e.get("annotations") or {}
        read_only = ann.get("readOnlyHint") is True
        if se not in ("none", "fs_write"):
            errs.append("%s：side_effect 必须是 none|fs_write" % name)
        if cap is not None and cap not in buckets:
            errs.append("%s：capability 桶不在 protocol/capabilities.json：%s" % (name, cap))
        if se == "fs_write" and not cap:
            errs.append("%s：写能力缺 capability 桶" % name)
        if (cap or se == "fs_write") and not e.get("consent_required"):
            errs.append("%s：需授权动作 consent_required 必须 true" % name)
        if read_only != (se == "none" and not cap):
            errs.append("%s：readOnlyHint 与 side_effect/capability 不一致" % name)
        if read_only:
            if e.get("consent_required"):
                errs.append("%s：只读能力不得要求 consent" % name)
            if ann.get("idempotentHint") is not True:
                errs.append("%s：只读能力 idempotentHint 必须 true" % name)
        if not read_only and not e.get("examples"):
            errs.append("%s：写能力必须至少有 1 个 example" % name)
        if ann.get("destructiveHint") is not False or ann.get("openWorldHint") is not False:
            errs.append("%s：destructive/openWorld 必须按当前本地能力标 false" % name)
        if e.get("deprecated") != (e.get("status") == "deprecated"):
            errs.append("%s：deprecated 与 status=deprecated 必须同真同假" % name)
        if e.get("deprecated"):
            rep = e.get("replaced_by")
            if not rep or rep not in by_name:
                errs.append("%s：弃用能力必须指向真实 replaced_by（%r）" % (name, rep))
        elif e.get("replaced_by") is not None:
            errs.append("%s：未弃用能力 replaced_by 必须 null" % name)
        inp = e.get("input_schema")
        out = e.get("output_schema")
        if not isinstance(inp, dict) or inp.get("type") != "object":
            errs.append("%s：input_schema 必须是 type=object 的 JSON Schema" % name)
        else:
            props = inp.get("properties")
            req = inp.get("required") or []
            if not isinstance(props, dict):
                errs.append("%s：input_schema.properties 必须是对象" % name)
            elif not set(req) <= set(props):
                errs.append("%s：input_schema.required 含未声明字段" % name)
            if inp.get("additionalProperties") not in (True, False, None) and not isinstance(inp.get("additionalProperties"), dict):
                errs.append("%s：additionalProperties 必须是 bool/schema" % name)
        if not isinstance(out, dict):
            errs.append("%s：output_schema 必须补齐为 JSON Schema 对象" % name)
        surf = e.get("surfaces") or {}
        if not any(surf.get(k) for k in ("cli", "mcp", "ui", "tui", "nf_tools")):
            errs.append("%s：每个能力至少有一个面" % name)
        if not (surf.get("mcp") or {}).get("tool") == name:
            errs.append("%s：MCP tool 名必须等于能力名（同参同 id）" % name)
        for i, ex in enumerate(e.get("examples") or []):
            if not isinstance(ex, dict) or "input" not in ex:
                errs.append("%s：examples[%d] 缺 input" % (name, i)); continue
            if isinstance(inp, dict):
                for issue in validate_instance(ex.get("input"), inp):
                    errs.append("%s：examples[%d].input %s %s" % (name, i, issue["path"], issue["message"]))
            if "output" in ex and isinstance(out, dict):
                for issue in validate_instance(ex.get("output"), out):
                    errs.append("%s：examples[%d].output %s %s" % (name, i, issue["path"], issue["message"]))
    return errs


def warnings(doc: dict) -> list[str]:
    """不阻断 --check 的契约欠账：缺失 examples，或只有未实跑的 input-shape。"""
    out = []
    for e in doc.get("entries", []):
        exs = e.get("examples") or []
        if not exs:
            out.append("%s：无 examples" % e.get("name"))
        elif all(str(x.get("name", "")).endswith("-input-shape") for x in exs):
            out.append("%s：examples 仅 input-shape（契约通过、未实跑）" % e.get("name"))
    return out


def drift(doc: dict) -> list[str]:
    """registry ↔ 各生成面漂移检查（同 digest、同 schema、同风险、同面）。"""
    errs: list[str] = []

    def shown(path: Path) -> str:
        try:
            return path.relative_to(ROOT).as_posix()
        except ValueError:
            return str(path)
    nft_path = ROOT / "app" / "nf-tools.json"
    if not nft_path.is_file():
        return ["缺 app/nf-tools.json（先跑 scripts/nf_capabilities.py --write）"]
    nft_text = nft_path.read_text(encoding="utf-8")
    try:
        nft = json.loads(nft_text)
    except ValueError:
        return ["app/nf-tools.json 不是合法 JSON"]
    if nft.get("registry_digest") != doc.get("registry_digest"):
        errs.append("nf-tools.registry_digest != registry_digest")
    if nft.get("registry_version") != doc.get("version"):
        errs.append("nf-tools.registry_version != registry_version")
    ops = {o["name"]: o for o in nft.get("ops", [])}
    names = {e["name"] for e in doc.get("entries", [])}
    for e in doc.get("entries", []):
        name = e["name"]
        o = ops.get(name)
        if o is None:
            errs.append("registry entry 无 nf-tools op 行：%s" % name); continue
        if o.get("side_effect") != e.get("side_effect"):
            errs.append("%s: side_effect drift" % name)
        props = set((e.get("input_schema") or {}).get("properties", {}))
        if props != set(o.get("request_fields") or []):
            errs.append("%s: input_schema.properties != request_fields" % name)
        if bool(e.get("surfaces", {}).get("cli")) != bool(o.get("documented")):
            errs.append("%s: surfaces.cli drift vs documented" % name)
    for name in sorted(set(ops) - names):
        errs.append("nf-tools op 无 registry entry：%s" % name)
    # CLI help 模块
    help_path = HELP_OUT
    if not help_path.is_file() or help_path.read_text(encoding="utf-8") != help_module_text(doc):
        errs.append("CLI help 快照不同步：%s（跑 --write）" % shown(help_path))
    # MCP 生成面
    mcp_path = MCP_OUT
    if not mcp_path.is_file() or mcp_path.read_text(encoding="utf-8") != mcp_text(doc):
        errs.append("MCP 工具快照不同步：%s（跑 --write）" % shown(mcp_path))
    # TUI 能力目录投影
    tui_path = TUI_OUT
    if not tui_path.is_file() or tui_path.read_text(encoding="utf-8") != tui_catalog_text(doc):
        errs.append("TUI 能力目录不同步：%s（跑 --write）" % shown(tui_path))
    return errs


def _write_views(doc: dict) -> None:
    HELP_OUT.write_text(help_module_text(doc), encoding="utf-8", newline="\n")
    MCP_OUT.write_text(mcp_text(doc), encoding="utf-8", newline="\n")
    TUI_OUT.write_text(tui_catalog_text(doc), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--show", metavar="NAME")
    a = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    doc = build()
    errs = validate(doc)
    if errs:
        print("registry 自检失败：" + "; ".join(errs[:5])); return 3
    if a.show:
        for e in doc["entries"]:
            if e["name"] == a.show:
                print(json.dumps(e, ensure_ascii=False, indent=1)); return 0
        print("未知条目：" + a.show); return 2
    if a.write:
        OUT.write_text(render(doc), encoding="utf-8", newline="\n")
        nf_rc = nf_tools.write(ROOT)
        _write_views(doc)
        print("wrote %s (%d entries, digest %s) + CLI help/MCP/TUI/nf-tools 视图"
              % (OUT.name, len(doc["entries"]), doc["registry_digest"][:16]))
        if nf_rc != 0:
            return nf_rc
    if a.check:
        if not OUT.is_file():
            print("missing %s; run --write" % OUT); return 1
        if OUT.read_text(encoding="utf-8") != render(doc):
            print("%s 与真源不一致；跑 --write" % OUT); return 1
        derrs = drift(doc)
        if derrs:
            print("registry drift：" + "; ".join(derrs[:8])); return 1
        warns = warnings(doc)
        print("registry --check ok (%d entries, digest %s; warnings=%d%s)"
              % (len(doc["entries"]), doc["registry_digest"][:16], len(warns),
                 (" sample=" + ",".join(w.split("：", 1)[0] for w in warns[:5])) if warns else ""))
        return 0
    if not a.write and not a.check:
        print("entries=%d digest=%s warnings=%d" % (len(doc["entries"]), doc["registry_digest"], len(warnings(doc))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
