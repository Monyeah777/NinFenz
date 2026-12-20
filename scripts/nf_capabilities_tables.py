"""能力注册表的静态表：examples、字段名→JSON Schema 类型映射、golden 写例路径。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_WRITE_EXAMPLES = ROOT / "app" / "fixtures" / "capability-golden" / "write-examples.json"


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
