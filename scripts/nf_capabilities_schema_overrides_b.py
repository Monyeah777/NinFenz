"""DOCUMENTED_SCHEMA_OVERRIDES 数据（第二段：后续版本补正，按原顺序覆盖合并）。"""
from __future__ import annotations

DOCUMENTED_SCHEMA_OVERRIDES = {}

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
