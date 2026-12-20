"""DOCUMENTED_SCHEMA_OVERRIDES 数据（第一段：基线 + 早期版本补正）。

从 scripts/nf_capabilities.py 拆出的纯数据面；与 b 段按原顺序合并（见 nf_capabilities）。
"""
from __future__ import annotations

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
