"""MCP ops 工具声明（inputSchema / outputSchema / annotations）：`core.mcp_ops` 的静态数据面。

从 `core.mcp_ops` 拆出的纯数据模块（无 import 副作用、无运行时依赖）；`mcp_ops` 原样重导出
`OPS_TOOL_DEFS`，工具名、schema、描述与既有调用面保持不变。
"""
from __future__ import annotations

from typing import Any


OPS_TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "nf_op",
        "title": "Run a read-only core op",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Run one op from app/nf-tools.json through the local nf-app-core binary and "
            "return its envelope ({ok, exit, result, error}). Only ops whose side_effect is "
            "'none' are allowed: the allowlist is the generated manifest, so a write op "
            "(assemble-run/export/import/…) is rejected here and must go through a dedicated "
            "consented tool. Use it for canonical, *-validate, graph-compile, prompt-compile, "
            "plan-solve and the rest of the pure toolchain; do not use it to write files. "
            "payload is the op's request body (same shape as app/docs/CLI.md §3)."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "op": {"type": "string", "minLength": 1,
                       "description": "Op name from app/nf-tools.json."},
                "payload": {"type": "object", "additionalProperties": True,
                            "description": "Request body for the op (default {})."},
            },
            "required": ["op"]},
        "outputSchema": {
            "type": "object",
            "properties": {"ok": {"type": "boolean"}, "exit": {"type": "integer"},
                           "result": {}, "error": {}},
            "required": ["ok", "exit"],
            "additionalProperties": False},
    },
    {
        "name": "nf_status",
        "title": "Repository status",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Read the repository's own state: CLI version, git HEAD and uncommitted file "
            "count, the committed conformance verdict, and how many tools each MCP surface "
            "publishes. Use it as the first call of a session to confirm which tree you are "
            "editing; it does not run gates and does not write. Errors are reported as "
            "values (empty head, null dirty count), never as a fabricated green."),
        "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
        "outputSchema": {
            "type": "object",
            "properties": {
                "version": {"type": "string"},
                "root": {"type": "string"},
                "git": {"type": "object"},
                "conformance": {"type": "object"},
                "mcp": {"type": "object"}},
            "required": ["version", "git", "conformance", "mcp"],
            "additionalProperties": False},
    },
    {
        "name": "nf_verify",
        "title": "Run repository gates",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Run the repository's migrated gate checks through the single-process engine "
            "(same judgments as bash verify.sh, no rewritten criteria) and return a "
            "structured verdict: ok/fail/warn counts, failed check numbers, per-check status, "
            "and the checks that are still pending (not migrated into the engine). pending is "
            "reported, never dropped: complete=false means this result is NOT the full gate "
            "— the gate of record remains bash verify.sh. Pass only=\"1,3,23\" to run a "
            "subset. Read-only: no file is written."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "only": {"type": "string",
                         "description": ("Comma-separated migrated check numbers, e.g. \"1,3,23\"; "
                                         "omit to run every migrated check.")},
                "use_cache": {"type": "boolean",
                              "description": "Reuse the cross-process sub-check cache."},
            }},
        "outputSchema": {
            "type": "object",
            "properties": {"ok": {"type": "boolean"}, "ran": {"type": "integer"},
                           "fail": {"type": "integer"}, "warn": {"type": "integer"},
                           "failed_checks": {"type": "array", "items": {"type": "integer"}},
                           "warned_checks": {"type": "array", "items": {"type": "integer"}},
                           "pending": {"type": "array", "items": {"type": "integer"}},
                           "complete": {"type": "boolean"},
                           "gate_of_record": {"type": "string"},
                           "checks": {"type": "array", "items": {"type": "object"}}},
            "required": ["ok", "ran", "fail", "warn", "pending", "complete", "checks"],
            "additionalProperties": False},
    },
    {
        "name": "nf_assemble_plan",
        "title": "Plan a world assembly",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Turn one sentence of requirement into an assembly plan: matched preset "
            "package/pipeline, fetch list, allowed module ids and status (preset|custom). "
            "Use it before nf_assemble_build to see what the requirement resolves to; it "
            "writes nothing. Unknown requirements fall back to custom mode with the full "
            "registered module set — that is reported as status=custom, not as an error."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {"requirement": {"type": "string",
                                           "description": "One-line assembly requirement."}},
            "required": ["requirement"]},
        "outputSchema": {"type": "object", "properties": {
            "requirement": {"type": "string"}, "matched": {"type": "boolean"},
            "package": {"type": ["string", "null"]},
            "pipeline": {"type": ["string", "null"]},
            "status": {"type": "string"}},
            "required": ["requirement", "matched", "status"],
            "additionalProperties": False},
    },
    {
        "name": "nf_assemble_build",
        "title": "Build the complete edition",
        "annotations": {"readOnlyHint": False, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Build the reference-style complete edition (eight-section skeleton + contract "
            "and source list) and write it to a repository-relative directory as "
            "完整版_<package>.md. Write tool: requires params._meta.consent=true and an "
            "ingress policy with require_consent_for_effects, otherwise denied. dest must be "
            "relative (absolute paths rejected) and must not fall inside a protected source "
            "tier (protocol/, 03_管线库/, 04_模块库/, 05_资产库/, community/, library/ …); "
            "there is no allow-protected-dest bypass on this surface. Same input yields the "
            "same bytes (no date stamped). Returns the self-check result (ok/issues) along "
            "with the written path."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "requirement": {"type": "string",
                                "description": "One-line assembly requirement."},
                "dest": {"type": "string",
                         "description": "Repository-relative output directory (default out)."}},
            "required": ["requirement"]},
        "outputSchema": {"type": "object", "properties": {
            "ok": {"type": "boolean"}, "path": {"type": "string"},
            "bytes": {"type": "integer"}, "modules": {"type": "integer"},
            "segments": {"type": "integer"},
            "issues": {"type": "array", "items": {"type": "string"}}},
            "required": ["ok", "path"], "additionalProperties": False},
    },
    {
        "name": "nf_order",
        "title": "Read production orders (V6-01)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Read the local production-order store (nf-production-order/1) through the same "
            "order_cmd + order-check path as the CLI: action=list returns summaries "
            "(with invalid files reported, never silently skipped); action=show returns "
            "one order with next_action, latest_run, canonical_digest and frozen_digest. "
            "action=dry_run takes order_id + plan (nf-assembly-plan/2 object) and returns the "
            "nf-dry-run/1 forecast from the same core op as `nf_app order dry-run` (no writes, "
            "no lock, no run created; order_ref/plan_digest/dry_run_digest identical to CLI). "
            "action=explain reads the run provenance via order_cmd.cmd_explain and returns the same "
            "nf-source-card/1 / nf-explain-coverage/1 (same provenance_digest as the CLI); "
            "run_id/fragment_id/list/state/explain_check map to the CLI order explain flags. "
            "Read-only; no write/run actions here (write tools still need the consent gate). "
            "Data root comes from NFSTUDIO_HOME / platform default, not an argument."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "action": {"enum": ["list", "show", "dry_run", "explain", "can_build", "from_goal"]},
                "order_id": {"type": "string",
                              "pattern": "^po_[a-z0-9][a-z0-9-]{1,62}$"},
                "revision": {"type": "integer", "minimum": 1},
                "state": {"enum": ["draft", "released", "closed", "archived"]},
                "plan": {"type": "object", "additionalProperties": True,
                          "description": "nf-assembly-plan/2 object (required for action=dry_run)."},
                "run_id": {"type": "string", "description": "run_id or latest (action=explain)."},
                "fragment_id": {"type": "string", "description": "fragment id for a source card (action=explain)."},
                "list": {"type": "boolean", "description": "coverage list for action=explain."},
                "state": {"type": "boolean", "description": "gate/failed state explanation for action=explain."},
                "explain_check": {"type": "boolean", "description": "independent explain-check for action=explain."},
                "inventory": {"type": "object", "additionalProperties": True,
                              "description": "nf-can-build-inventory/1 snapshot for action=can_build; omit → verdict=unknown."},
                "max_nodes": {"type": "integer", "minimum": 1,
                              "description": "search node limit for action=can_build (default 200000; hit → verdict=unknown)."},
                "stale": {"type": "boolean",
                          "description": "V6-24: for action=can_build, compute nf-data-stale/1 from the data root and count stale/unknown as blockers (same report_digest as nf stale check / nf order can-build --stale)."},
                "length": {"type": "object", "additionalProperties": True,
                           "description": "V6-25: for action=can_build, nf-length-check/1 or nf-length-verify/1 object (same check_digest as `nf length check` / `nf length verify`). violations/unknown/stale/invalid → length blockers (cannot_build); state=na (no budget) does not block."},
                "sample": {"type": "string",
                           "description": "markdown sample text for action=from_goal (V6-06)."},
                "sample_name": {"type": "string"},
                "spec": {"type": "object", "additionalProperties": True,
                          "description": "nf-md-spec/1 delivery spec for action=from_goal."},
                "candidates": {"type": "array", "items": {"type": "object"}},
                "form": {"enum": ["longform", "cards", "qa", "custom"]},
                "format": {"type": "string"},
                "profile": {"type": "string"},
                "title": {"type": "string"},
            },
            "required": ["action"]},
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_order_from_proposal",
        "title": "Create a draft production order from a confirmed goal proposal (V6-06)",
        "annotations": {"readOnlyHint": False, "destructiveHint": False,
                        "idempotentHint": False, "openWorldHint": False},
        "description": (
            "V6-06 write tool: create ONE nf-production-order/1 DRAFT in the local order store "
            "from a confirmed nf-order-proposal/1 (same order-from-proposal core op + store write "
            "as `nf_app order from-proposal`). Only builds a draft: never releases, never runs. "
            "Requires ingress consent (side_effect=fs_write) and explicit consent; the ingress "
            "policy must allow the call. Returns {order, view, canonical_digest, frozen_digest, "
            "proposal_digest, path} identical to the CLI result. Data root comes from NFSTUDIO_HOME."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "required": ["proposal"],
            "properties": {
                "proposal": {"type": "object", "additionalProperties": True},
                "order_id": {"type": "string", "pattern": "^po_[a-z0-9][a-z0-9-]{1,62}$"},
                "title": {"type": "string"},
                "at": {"type": "string"},
                "actor": {"type": "string"},
                "sample": {"type": "string"},
                "spec": {"type": "object", "additionalProperties": True},
            },
        },
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_address_resolve",
        "title": "Resolve an nf:// object address (V6-07)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "V6-07 read-only address resolver: nf://order/<id>[@rev][/slot/<s>|/run/<key>], "
            "nf://document/<id>[/block/<b>], nf://module/<id>[@ver], nf://asset/<id>. "
            "Returns nf-address-result/1 (state resolved|moved|missing|retired|forbidden|invalid, "
            "object, successor, message, fix, code) from the same core op as `nf_app address resolve`. "
            "Never falls back from a missing pin to head; alias returns moved + successor."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "required": ["address"],
            "properties": {"address": {"type": "string", "minLength": 1}},
        },
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_recipe_card",
        "title": "Derive an nf-recipe-card/1 view (V6-08)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": (
            "V6-08 read-only recipe card: nf-recipe/1 + resolved refs (spec/graph) -> nf-recipe-card/1 "
            "with source_digest/card_digest, inputs/outputs/constraints/gates, example status, "
            "signals (or no_data) and gaps. Same core op and same result as `nf_app recipe card`; "
            "does not write store, does not run. A blocked/stale card is never runnable."),
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "required": ["recipe"],
            "properties": {
                "recipe": {"type": "object"},
                "spec": {"type": "object"}, "graph": {"type": "object"},
                "runs": {"type": "array"}, "example": {"type": "object"},
                "example_results": {"type": "array"}, "owner": {"type": "object"},
                "now": {"type": "string"}, "expected_source_digest": {"type": "string"},
            },
        },
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_param_table",
        "title": "Derive an nf-param-table/1 from a recipe parameter_schema (V6-09)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": ("V6-09 read-only parameter table: recipe.parameter_schema -> nf-param-table/1 "
            "(schema_digest, rows with type/required/default/enum/constraints/title/description). "
            "Same core op as `nf-app-core param-table`; does not write state. Use param-validate via nf_op for values."),
        "inputSchema": {"type": "object", "additionalProperties": False, "required": ["recipe"],
            "properties": {"recipe": {"type": "object"}}},
        "outputSchema": {"type": "object"},
    },
    {
        "name": "nf_repro_verify",
        "title": "Verify an nf-repro-bundle/1 bag (V6-10, read-only)",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "description": ("V6-10 read-only repro-bundle verification: BagIt manifests/tagmanifest/bag-info + "
            "RO-Crate metadata closure + nf-repro.json digests/references -> nf-repro-verify/1 "
            "{ok, verdict, bag_valid, crate_valid, bundle_valid, bundle_id, repro_digest, state, "
            "missing[], outputs[], divergences[]}. Same core op and same report as nf_app bundle verify; "
            "ok=false is returned as a result (never a fake pass). Does not write, import, or rebuild; "
            "write/rebuild stay behind the consent-gated repro-export/import/rebuild tools."),
        "inputSchema": {"type": "object", "additionalProperties": False, "required": ["dir"],
            "properties": {"dir": {"type": "string", "minLength": 1,
                "description": "Repro bundle directory (validated by the read-only core walker)."}}},
        "outputSchema": {"type": "object"},
    },
]
