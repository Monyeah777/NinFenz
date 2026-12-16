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
from nf_app.canonical import canonical_bytes  # noqa: E402
from nf_app.capability_contract import validate_instance  # noqa: E402

OUT = ROOT / "app" / "capability-registry.json"
CAPS = ROOT / "protocol" / "capabilities.json"
HELP_OUT = ROOT / "app" / "cli" / "nf_app" / "capability_help_generated.py"
MCP_OUT = ROOT / "app" / "mcp-capability-tools.json"
TUI_OUT = ROOT / "tui" / "_capability_catalog.py"
GOLDEN_WRITE_EXAMPLES = ROOT / "app" / "fixtures" / "capability-golden" / "write-examples.json"
VERSION = "cap-reg-2026-12-15.2"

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
}

#: 已登记 op 中，CLI.md 的简写（斜杠备选、对象字面量、+ 继承）不能由通用解析器
#: 精确还原的：按 core handler 的实读补正。仍以 registry 为唯一输出源。
DOCUMENTED_SCHEMA_OVERRIDES = {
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
        dispatch = set(nf_tools.parse_dispatch(ROOT))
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
