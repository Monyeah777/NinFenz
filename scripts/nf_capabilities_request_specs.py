"""能力注册表请求字段补录数据（CLI.md 未登记、按 core handler 实读的 op 字段/必填/类型）。

从 scripts/nf_capabilities.py 拆出的纯数据面；nf_capabilities 原样重导出 EXTRA_REQUEST_SPECS
与 _V7_ROOT_LIST_OPS，生成结果与既有调用面不变。
"""
from __future__ import annotations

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
                       "include_evidence": {"type": "boolean"}, "granularity": {"type": "string"},
                       "modules": {"type": "array"}, "artifacts": {"type": "array"}},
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
                       "claims": {"type": "array"},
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
    "refactor-list",
    "term-change-list",
    "length-variant-list",
    "multiform-list",
    "repro-failure-list",
    "compare-version-list",
    "action-chain-list",
    "ai-retry-list",
    "collab-edit-list",
    "session-snapshot-list",
    "side-by-side-list",
    "window-object-list",
    "plugin-lifecycle-list",
    "memory-list",
    "extension-source-list",
    "extension-source-list-updates",
    "slot-template-list",
    "form-pack-list",
    "domain-scaffold-links",
    "context-action-bar-list",
    "card-writeback-verify",
)
for _v7_op in _V7_ROOT_LIST_OPS:
    EXTRA_REQUEST_SPECS[_v7_op] = {"required": ["root"],
                                   "properties": {"root": {"type": "string", "minLength": 1}}}
#: Phase1 第四批：3 个无 root 参数的只读 op（schema 只收各自可选 flag；仍 typed closed）。
EXTRA_REQUEST_SPECS["work-mode-modes"] = {"required": [], "properties": {
    "definitions_file": {"type": "string"}, "expect_digest": {"type": "string"}}}
EXTRA_REQUEST_SPECS["adapter-matrix-list"] = {"required": [], "properties": {
    "matrix": {"type": "string"}, "samples": {"type": "string"}, "expect_digest": {"type": "string"}}}
EXTRA_REQUEST_SPECS["domain-scaffold-templates"] = {"required": [], "properties": {
    "templates_dir": {"type": "string"}}}
#: Phase1 第五批：需要 root 种子/必填参数的只读 op（typed closed，全部字符串路径/ID）。
_V7_PARAM_OPS = {
    "order-handoff-verify": ("root", "file_path"),
    "order-timeline-show": ("root", "order_id"),
    "order-timeline-verify": ("root", "order_id"),
    "debug-session-show": ("root", "ref"),
    "debug-session-verify": ("root", "ref"),
    "tbd-draft-show": ("root", "target"),
    "live-lint-rules": ("root",),
    "live-lint-verify": ("root",),
    "form-consistency-show": ("root",),
    "form-consistency-receipts": ("root",),
    "form-a11y-verify": ("root", "artifact_ref"),
    "export-checksum-list": ("directory",),
    "export-checksum-verify": ("directory",),
    "cost-limit-status": ("root", "ref"),
    "cost-limit-verify": ("root", "ref"),
    "drag-drop-list-windows": ("root",),
    "drag-drop-list-transfers": ("root",),
    "drag-drop-verify": ("root",),
    "a11y-route-status": ("root",),
    "a11y-route-view": ("root",),
    "a11y-route-verify": ("root",),
    "schema-gen-verify": ("project",),
}
for _v7_name, _v7_keys in _V7_PARAM_OPS.items():
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": list(_v7_keys),
                                   "properties": {k: {"type": "string", "minLength": 1} for k in _v7_keys}}
# inline-help：root 可选（不给则读仓库默认 inline-help/bindings）；只读 list_view/verify。
for _v7_name in ("inline-help-list", "inline-help-verify"):
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": [],
                                   "properties": {"root": {"type": "string", "minLength": 1}}}

#: Phase1 自动化只读批次（64）：CLI parser 子命令经空 root 实跑成功且零写；当前 schema 仅开放 root（默认参数面，closed）。
_V7_CLI_AUTO_READ_OPS = (
    "a11y-route-landmarks",
    "a11y-route-shortcuts",
    "a11y-route-show",
    "assembly-report-verify",
    "build-receipt-verify",
    "change-set-verify",
    "collab-edit-verify",
    "compare-version-verify",
    "content-branch-verify",
    "context-action-bar-verify",
    "data-source-verify",
    "delivery-receipt-verify",
    "delivery-spec-outputs",
    "delivery-spec-verify",
    "domain-scaffold-verify",
    "duplicate-verify",
    "evidence-snapshot-verify",
    "extension-source-scan",
    "extension-source-verify",
    "fact-conflict-verify",
    "form-a11y-list",
    "form-pack-verify",
    "i18n-verify",
    "inline-help-do",
    "inline-help-hint",
    "inline-help-show",
    "length-variant-verify",
    "memory-conflict-check",
    "memory-context",
    "memory-verify",
    "multiform-check",
    "multiform-export-verify",
    "multiform-verify",
    "order-branch-tree",
    "outline-verify",
    "permission-audit",
    "permission-verify",
    "plugin-debug-verify",
    "preservation-archive-verify",
    "recipe-pack-verify",
    "refactor-verify",
    "release-note-verify",
    "review-pack-verify",
    "saved-view-sidebar",
    "saved-view-verify",
    "session-snapshot-verify",
    "shared-block-notifications",
    "shared-block-verify",
    "side-by-side-verify",
    "slot-template-instances",
    "slot-template-verify",
    "source-coloring-verify",
    "style-pack-verify",
    "task-thread-verify",
    "term-change-verify",
    "undo-tree-verify",
    "version-matrix-verify",
    "watch-events",
    "watch-pending",
    "window-object-conflicts",
    "window-object-verify",
    "workspace-layout-current",
    "workspace-layout-resolve",
    "workspace-layout-verify",
)
for _v7_name in _V7_CLI_AUTO_READ_OPS:
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": ["root"],
                                   "properties": {"root": {"type": "string", "minLength": 1}}}


#: Phase2 V7 写能力垂直切片（4 op）：typed closed schema；fs_write + capability bucket + consent。
EXTRA_REQUEST_SPECS["saved-view-create"] = {
    "required": ["root", "name", "query", "confirm", "by", "at"],
    "properties": {
        "root": {"type": "string", "minLength": 1},
        "name": {"type": "string", "minLength": 1},
        "query": {"type": "object"},
        "description": {"type": "string"},
        "confirm": {"type": "boolean"},
        "by": {"type": "string", "minLength": 1},
        "at": {"type": "string", "minLength": 1},
    },
}
EXTRA_REQUEST_SPECS["saved-view-pin"] = {
    "required": ["root", "target", "confirm"],
    "properties": {
        "root": {"type": "string", "minLength": 1},
        "target": {"type": "string", "minLength": 1},
        "confirm": {"type": "boolean"},
        "expect_sidebar_digest": {"type": "string"},
    },
}
EXTRA_REQUEST_SPECS["cost-limit-raise"] = {
    "required": ["root", "ref", "order_tokens", "confirm", "by", "reason", "at"],
    "properties": {
        "root": {"type": "string", "minLength": 1},
        "ref": {"type": "string", "minLength": 1},
        "order_tokens": {"type": "integer", "minimum": 1},
        "confirm": {"type": "boolean"},
        "by": {"type": "string", "minLength": 1},
        "reason": {"type": "string", "minLength": 1},
        "at": {"type": "string", "minLength": 1},
    },
}
EXTRA_REQUEST_SPECS["watch-add"] = {
    "required": ["root", "name", "action", "watches", "confirm", "by", "at"],
    "properties": {
        "root": {"type": "string", "minLength": 1},
        "name": {"type": "string", "minLength": 1},
        "action": {"type": "string", "minLength": 1},
        "watches": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}},
        "watch_id": {"type": "string", "minLength": 1},
        "confirm": {"type": "boolean"},
        "by": {"type": "string", "minLength": 1},
        "at": {"type": "string", "minLength": 1},
    },
}

#: Phase1 自动化只读批次 B（51）：fixture root + 单一 required 参数（自动发现成功且零写）。
_V7_CLI_SEEDED_AUTO_OPS = (
    ("action-chain-show", "chain"),
    ("action-chain-verify", "chain"),
    ("ai-retry-show", "run"),
    ("ai-retry-verify", "run"),
    ("assembly-report-show", "report"),
    ("card-writeback-show", "target"),
    ("change-set-search", "set"),
    ("change-set-show", "set"),
    ("collab-edit-show", "collab"),
    ("compare-version-show", "report"),
    ("content-branch-doc-show", "target"),
    ("content-branch-merge-preview", "target"),
    ("content-branch-show", "target"),
    ("context-budget-show", "plan"),
    ("context-budget-verify", "plan"),
    ("cost-limit-bill", "ledger"),
    ("delivery-spec-check", "target"),
    ("delivery-spec-show", "spec"),
    ("evidence-snapshot-compare", "snapshot"),
    ("evidence-snapshot-show", "snapshot"),
    ("fact-conflict-history", "target"),
    ("fact-conflict-show", "target"),
    ("human-log-show", "target"),
    ("live-lint-check", "doc"),
    ("live-lint-explain", "target"),
    ("memory-search", "query"),
    ("memory-show", "entry"),
    ("multiform-links", "target"),
    ("multiform-trace", "item"),
    ("param-snippet-references", "target"),
    ("param-snippet-show", "target"),
    ("param-snippet-verify", "target"),
    ("permission-show", "request"),
    ("preservation-archive-show", "archive"),
    ("provider-trial-compare", "record"),
    ("provider-trial-show", "record"),
    ("provider-trial-verify", "record"),
    ("saved-view-show", "target"),
    ("session-snapshot-show", "name"),
    ("shared-block-refs", "target"),
    ("shared-block-show", "target"),
    ("side-by-side-show", "view"),
    ("side-by-side-view", "view"),
    ("source-coloring-show", "coloring"),
    ("source-coloring-view", "coloring"),
    ("undo-tree-branches", "tree"),
    ("undo-tree-show", "tree"),
    ("undo-tree-tree", "tree"),
    ("verify-only-show", "manifest"),
    ("verify-only-verify", "manifest"),
    ("workspace-layout-show", "name"),
)
for _v7_name, _v7_arg in _V7_CLI_SEEDED_AUTO_OPS:
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": ["root", _v7_arg],
                                   "properties": {"root": {"type": "string", "minLength": 1},
                                                  _v7_arg: {"type": "string", "minLength": 1}}}


#: Phase1 自动只读批次 C（5）：fixture root 种子 + 零参成功且零写。
_V7_CLI_FIXTURE_ZERO_AUTO_OPS = (
    "compare-version-versions",
    "duplicate-scan",
    "form-consistency-check",
    "multiform-graph",
    "multiform-show",
)
for _v7_name in _V7_CLI_FIXTURE_ZERO_AUTO_OPS:
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": ["root"],
                                   "properties": {"root": {"type": "string", "minLength": 1}}}

#: Phase2 自动写批次（4）：零参 root-only 实跑成功且写临时 root；fs_write + edit bucket + consent。
_V7_CLI_WRITE_AUTO_OPS = (
    "workspace-layout-reset-default",
    "inline-help-enable",
    "inline-help-disable",
    "a11y-route-init",
)
for _v7_name in _V7_CLI_WRITE_AUTO_OPS:
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": ["root"],
                                   "properties": {"root": {"type": "string", "minLength": 1}}}


#: Phase1 自动只读批次 B2（12）：更大的 fixture 字符串候选值集下 one-required 成功且零写。
_V7_CLI_SEEDED_AUTO_OPS_B2 = (
    ("build-receipt-render", "receipt"),
    ("build-receipt-show", "receipt"),
    ("clarification-box-show", "box"),
    ("clarification-box-verify", "box"),
    ("outline-show", "target"),
    ("preservation-archive-open", "archive"),
    ("release-note-show", "note"),
    ("repro-failure-show", "report"),
    ("repro-failure-verify", "report"),
    ("shared-block-notification", "notification_id"),
    ("task-thread-context", "thread"),
    ("task-thread-show", "thread"),
)
for _v7_name, _v7_arg in _V7_CLI_SEEDED_AUTO_OPS_B2:
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": ["root", _v7_arg],
                                   "properties": {"root": {"type": "string", "minLength": 1},
                                                  _v7_arg: {"type": "string", "minLength": 1}}}


#: Phase2 写批次 B（2）：saved-view-unpin(root+target+confirm)、verify-only-manifest-generate(root+confirm)。
EXTRA_REQUEST_SPECS["saved-view-unpin"] = {"required": ["root", "target", "confirm"],
    "properties": {"root": {"type": "string", "minLength": 1}, "target": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}}}
EXTRA_REQUEST_SPECS["verify-only-manifest-generate"] = {"required": ["root", "confirm"],
    "properties": {"root": {"type": "string", "minLength": 1}, "confirm": {"type": "boolean"}}}

#: Phase1 optional flags：auto64 + seeded63 的 argparse 推断 schema（app/fixtures/v7_cli_auto_flags.json）。
#: 覆盖此前 root-only/root+arg 的 schema；新增 optional 属性，required 不变，closed 仍 closed。
import json as _v7_auto_json  # noqa: E402
from pathlib import Path as _v7_auto_path  # noqa: E402

_V7_AUTO_FLAG_DOC = _v7_auto_json.loads((_v7_auto_path(__file__).resolve().parents[1] / "app" / "fixtures" / "v7_cli_auto_flags.json").read_text(encoding="utf-8"))
for _v7_name, _v7_doc in _V7_AUTO_FLAG_DOC["ops"].items():
    EXTRA_REQUEST_SPECS[_v7_name] = _v7_doc["schema"]

#: Phase2 写自动发现 B（12）：one-required 无 --confirm 但真实写临时 root；root+required 参数 typed closed。
_V7_CLI_WRITE_DISCOVERED_OPS = (
    ("action-chain-resume", "chain"),
    ("action-chain-step", "chain"),
    ("ai-task-board-derive", "order"),
    ("assembly-report-attach", "report"),
    ("assembly-report-generate", "receipt"),
    ("assembly-report-omit", "report"),
    ("build-receipt-generate", "record"),
    ("content-branch-create", "doc"),
    ("memory-refresh", "at"),
    ("release-note-draft", "set"),
    ("undo-tree-undo", "tree"),
    ("workspace-layout-switch", "name"),
)
for _v7_name, _v7_arg in _V7_CLI_WRITE_DISCOVERED_OPS:
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": ["root", _v7_arg],
                                   "properties": {"root": {"type": "string", "minLength": 1},
                                                  _v7_arg: {"type": "string", "minLength": 1}}}


#: Phase2 写自动发现 B2（2）：required 为 $TMP/root 路径占位的 ai-retry-start、context-budget-plan。
for _v7_name, _v7_arg in (("ai-retry-start", "schema"), ("context-budget-plan", "input")):
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": ["root", _v7_arg],
                                   "properties": {"root": {"type": "string", "minLength": 1},
                                                  _v7_arg: {"type": "string", "minLength": 1}}}


#: 阶段9 通用多 required 自动发现（5 读 + 3 写）。
_V7_MULTI_AUTO_SPECS = {
    "term-change-preview": (["old", "new"], {"old": "string", "new": "string"}, False),
    "outline-move-preview": (["id", "index"], {"id": "string", "index": "integer"}, False),
    "i18n-status": (["source", "locale"], {"source": "string", "locale": "string"}, False),
    "i18n-lookup": (["locale", "text"], {"locale": "string", "text": "string"}, False),
    "compare-version-diff": (["a", "b"], {"a": "string", "b": "string"}, False),
    "i18n-build": (["source", "locale"], {"source": "string", "locale": "string"}, True),
    "i18n-retranslate": (["source", "locale"], {"source": "string", "locale": "string"}, True),
    "compare-version-save": (["a", "b"], {"a": "string", "b": "string"}, False),
}
for _v7_name, (_v7_args, _v7_types, _v7_conf) in _V7_MULTI_AUTO_SPECS.items():
    _props = {"root": {"type": "string", "minLength": 1}}
    for _v7_arg in _v7_args:
        _props[_v7_arg] = {"type": _v7_types[_v7_arg], "minLength": 1} if _v7_types[_v7_arg] == "string" else {"type": "integer"}
    _req = ["root"] + list(_v7_args)
    if _v7_conf:
        _props["confirm"] = {"type": "boolean"}
        _req.append("confirm")
    EXTRA_REQUEST_SPECS[_v7_name] = {"required": _req, "properties": _props}
#: 阶段10 3-required 写：clarification-box-ask（kind 带 choices）。
EXTRA_REQUEST_SPECS["clarification-box-ask"] = {"required": ["root", "task", "kind", "prompt"],
    "properties": {"root": {"type": "string", "minLength": 1}, "task": {"type": "string", "minLength": 1},
                   "kind": {"type": "string", "enum": ["choice", "fill"]}, "prompt": {"type": "string", "minLength": 1}}}

EXTRA_REQUEST_SPECS["port-route"] = {"required":["requirements"],"properties":{"requirements":{"type":"array","minItems":1,"items":{"type":"object"}},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}
EXTRA_REQUEST_SPECS["port-graph-check"] = {"required":["graph"],"properties":{"graph":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}
EXTRA_REQUEST_SPECS["port-stale-diff"] = {"required":["previous","current"],"properties":{"previous":{"type":"object"},"current":{"type":"object"}}}
EXTRA_REQUEST_SPECS["asset-ledger-list"] = {"required":["root"],"properties":{"root":{"type":"string"},"status":{"enum":["candidate","accepted","canonical","deprecated","rejected"]},"contract":{"type":"string"},"route_eligible":{"type":"boolean"}}}

EXTRA_REQUEST_SPECS["asset-ledger-propose"] = {"required":["root","asset"],"properties":{"root":{"type":"string"},"asset":{"type":"object"}}}
EXTRA_REQUEST_SPECS["asset-ledger-review"] = {"required":["root","id","decision","reviewer","at"],"properties":{"root":{"type":"string"},"id":{"type":"string"},"decision":{"enum":["accept","reject"]},"reviewer":{"type":"string"},"at":{"type":"string"},"note":{"type":"string"}}}

EXTRA_REQUEST_SPECS["port-plan"] = {"required":["goal"],"properties":{"goal":{"type":"string"},"seeds":{"type":"array","items":{"type":"string"}},"allow_write":{"type":"boolean"},"allow_degraded":{"type":"boolean"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["template-port-requirements"] = {"required":["template"],"properties":{"template":{"type":"object"}}}

EXTRA_REQUEST_SPECS["template-port-plan"] = {"required":["template"],"properties":{"template":{"type":"object"},"seeds":{"type":"array","items":{"type":"string"}},"allow_write":{"type":"boolean"},"allow_degraded":{"type":"boolean"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["asset-ledger-import"] = {"required":["root","source","source_root","at"],"properties":{"root":{"type":"string"},"source":{"enum":["iade","reflow","desktop"]},"source_root":{"type":"string"},"at":{"type":"string"}}}

EXTRA_REQUEST_SPECS["asset-ledger-reenter"] = {"required":["root","provenance","content_len","contract","at"],"properties":{"root":{"type":"string"},"provenance":{"type":"object"},"content_len":{"type":"integer","minimum":0},"contract":{"type":"string"},"at":{"type":"string"}}}

EXTRA_REQUEST_SPECS["order-port-plan"] = {"required":["order"],"properties":{"order":{"type":"object"},"seeds":{"type":"array","items":{"type":"string"}},"allow_write":{"type":"boolean"},"allow_degraded":{"type":"boolean"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["order-batch-port-plan"] = {"required":["batch"],"properties":{"batch":{"type":"object"},"orders":{"type":"array","items":{"type":"object"}},"seeds":{"type":"array","items":{"type":"string"}},"allow_write":{"type":"boolean"},"allow_degraded":{"type":"boolean"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-plan-stale"] = {"required":["previous"],"properties":{"previous":{"type":"object"},"template":{"type":"object"},"order":{"type":"object"},"batch":{"type":"object"},"orders":{"type":"array","items":{"type":"object"}},"seeds":{"type":"array","items":{"type":"string"}},"allow_write":{"type":"boolean"},"allow_degraded":{"type":"boolean"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["asset-ledger-promote"] = {"required":["root","id","reviewer","at"],"properties":{"root":{"type":"string"},"id":{"type":"string"},"reviewer":{"type":"string"},"at":{"type":"string"},"note":{"type":"string"}}}

EXTRA_REQUEST_SPECS["asset-ledger-deprecate"] = {"required":["root","id","reviewer","at"],"properties":{"root":{"type":"string"},"id":{"type":"string"},"reviewer":{"type":"string"},"at":{"type":"string"},"note":{"type":"string"},"replaced_by":{"type":"object"}}}

EXTRA_REQUEST_SPECS["asset-ledger-mark-stale"] = {"required":["root","id","reviewer","at","reason"],"properties":{"root":{"type":"string"},"id":{"type":"string"},"reviewer":{"type":"string"},"at":{"type":"string"},"reason":{"type":"string"}}}
EXTRA_REQUEST_SPECS["asset-ledger-refresh"] = {"required":["root","id","reviewer","at"],"properties":{"root":{"type":"string"},"id":{"type":"string"},"reviewer":{"type":"string"},"at":{"type":"string"},"note":{"type":"string"}}}

EXTRA_REQUEST_SPECS["asset-ledger-verify"] = {"required":["root"],"properties":{"root":{"type":"string"}}}

EXTRA_REQUEST_SPECS["port-call"] = {"required":["requirements","request"],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-invoke"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-run"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-export"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-audit"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-pack"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-import"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-evidence"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-ccos"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-trust"] = {"required":[],"properties":{"requirements":{"type":"array","items":{"type":"object"}},"request":{"type":"object"},"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}

EXTRA_REQUEST_SPECS["port-plan-call"] = {"required":["plan","requests"],"properties":{"plan":{"type":"object"},"requests":{"type":"object"},"root":{"type":"string"},"providers":{"type":"array","items":{"type":"object"}},"contracts":{"type":"array","items":{"type":"object"}}}}
