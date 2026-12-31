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
import hashlib
import json
import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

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
VERSION = "cap-reg-2026-12-29.47"


from nf_capabilities_request_specs import _V7_ROOT_LIST_OPS, EXTRA_REQUEST_SPECS  # noqa: F401
from nf_capabilities_schema import (  # noqa: F401 - schema 构建子域，保持既有调用面
    _default_value,
    _enum_values,
    _errors,
    _examples_for,
    _explicit_type,
    _field_specs,
    _golden_examples,
    _input_schema,
    _load_captured_write_examples,
    _output_schema,
    _property_schema,
    _replace_fixture_paths,
    _shape_example,
    _shape_value,
    _split_segments,
)
from nf_capabilities_schema_overrides_a import DOCUMENTED_SCHEMA_OVERRIDES as _OVERRIDES_A
from nf_capabilities_schema_overrides_b import DOCUMENTED_SCHEMA_OVERRIDES as _OVERRIDES_B
from nf_capabilities_tables import (  # noqa: F401 - 拆出数据表，保持既有调用面
    ANY_FIELDS,
    ARRAY_FIELDS,
    BOOL_FIELDS,
    DIGEST_FIELDS,
    EXAMPLES,
    GOLDEN_WRITE_EXAMPLES,
    INT_FIELDS,
    OBJECT_ARRAY_FIELDS,
    OBJECT_FIELDS,
    STRING_ARRAY_FIELDS,
    STRING_FIELDS,
    UNION_FIELDS,
)
from nf_capabilities_views import (  # noqa: F401 - 视图渲染子域，保持既有调用面
    _help_lines,
    help_module_text,
    mcp_payload,
    mcp_text,
    mcp_tool_defs,
    tui_catalog_text,
)

#: 拆出的 schema override 两段按原顺序合并（后段覆盖同键，不改键序）。
DOCUMENTED_SCHEMA_OVERRIDES = dict(_OVERRIDES_A)
DOCUMENTED_SCHEMA_OVERRIDES.update(_OVERRIDES_B)
#: CLI 文档里的 "同 X" 继承说明（生成侧只复用登记过的字段，不凭想象补字段）。
REQUEST_ALIASES = nf_tools.REQUEST_ALIASES

#: Rust dispatch 读写 op 的静态名册（与 nf_tools.READ_OPS ∪ WRITE_OPS 同源；validate() 交叉核对防漂移）。
_REGISTERED_OPS = (
    "action-apply", "action-journal", "action-kinds", "action-preview", "action-redo", "action-reject", "action-replay", "action-session-undo", "action-sessions", "action-show", "action-undo", "action-verify", "address-alias-add", "address-index", "address-parse", "address-resolve", "agent-plan-check", "agent-plan-execute", "agent-policy-resolve", "agent-report-v2", "agent-trace-check", "ai-ledger-append", "ai-ledger-export", "ai-ledger-history", "ai-ledger-trace", "ai-ledger-verify", "ai-plan", "ai-run-verify",
    "assemble", "assemble-dry-run", "assemble-explain", "assemble-explain-check", "assemble-explain-state", "assemble-inspect", "assemble-resume", "assemble-rollback", "assemble-run", "assembly-view-actions", "assembly-view-execute", "assembly-view-select", "assembly-view-show", "assembly-view-submit-task", "audit-append", "audit-verify", "block-incremental", "block-plan", "budget-check", "build-incremental", "build-journal", "build-plan", "build-run", "build-why", "candidate-accept", "candidate-diff",
    "candidate-discard", "candidate-list", "candidate-reject", "candidate-revise", "candidate-show", "candidate-submit", "candidate-verify", "canonical", "cap-check", "capability-get", "capability-list", "capability-registry", "card-diff", "card-history", "card-list", "card-project", "card-reproject", "card-reset", "card-rule-list", "card-rule-save", "card-rule-show", "card-rule-validate", "card-show", "card-tweak", "card-validate", "ccos-build-task", "ccos-import-result", "claim-add", "claim-verify",
    "compose-render", "compose-run", "compose-validate", "consistency-check", "consistency-policy-list", "consistency-policy-save", "consistency-policy-show", "consistency-policy-validate", "consistency-report-list", "consistency-report-save", "consistency-report-show", "consistency-report-verify", "constraint-attach", "constraint-eval", "constraint-pack-list", "constraint-pack-save", "constraint-pack-show", "constraint-pack-validate", "context-assemble", "context-list", "context-show", "context-verify",
    "contract-compile", "contract-explain", "contract-solve", "dataset-binding-list", "dataset-binding-save", "dataset-binding-show", "dataset-binding-validate", "dataset-contract-list", "dataset-contract-register", "dataset-contract-show", "dataset-contract-validate", "dataset-import", "dataset-list", "dataset-manifest", "dataset-order-view", "dataset-output-save", "dataset-output-show", "dataset-reassemble", "dataset-show", "dataset-slot-list", "dataset-slot-save", "dataset-slot-show", "dataset-swap",
    "dataset-swap-preview", "dataset-validate", "dataset-verify", "diff-accept", "diff-acceptance-list", "diff-acceptance-show", "diff-build", "diff-list", "diff-save", "diff-show", "diff-source", "diff-verify", "draft-block-op", "draft-create", "draft-diff", "draft-merge", "draft-to-spec", "dry-run-compare", "edit-append", "edit-replay", "environment-capture", "environment-diff", "environment-list", "environment-rebuild", "environment-save", "environment-show", "evidence-create", "evidence-freeze",
    "evidence-gap-audit", "evidence-gap-link", "evidence-gap-list", "evidence-gap-show", "evidence-keygen", "evidence-pack", "evidence-verify", "evidence-verify-package", "export", "export-accessible", "export-preset", "export-profile", "extension-apply", "extension-list", "extension-verify", "form-check", "form-list", "form-sample-export", "form-sample-list", "form-sample-open", "form-sample-show", "form-sample-validate", "form-sample-verify", "form-show", "form-template-list", "form-template-show",
    "form-template-start", "form-template-validate", "form-validate", "fragment-validate", "fulltext-search", "graph-compile", "graph-typecheck", "graph-validate", "human-confirm", "human-confirm-batch", "human-confirm-list", "human-confirm-show", "human-confirm-verify", "human-gate", "human-gate-apply", "iade-annotate", "iade-annotations", "iade-asset-create", "iade-asset-verify", "iade-backup", "iade-catalog-export", "iade-catalog-verify", "iade-ccos-import-result", "iade-ccos-task", "iade-claim-create",
    "iade-claim-list", "iade-claim-update", "iade-delete-annotation", "iade-delete-document", "iade-export-annotations", "iade-import-file", "iade-import-folder", "iade-import-text", "iade-list", "iade-open", "iade-receipt-create", "iade-receipt-verify", "iade-rename-document", "iade-repair", "iade-restore", "iade-review-annotation", "iade-search", "iade-stats", "iade-sync-export", "iade-sync-import", "iade-update-annotation", "iade-update-block", "iade-workbench-graph", "impact-analyze", "impact-apply",
    "impact-report-list", "impact-report-save", "impact-report-show", "impact-report-verify", "import", "import-sniff", "induction-apply", "induction-check", "induction-decide", "induction-show", "induction-start", "input-lock-build", "input-lock-diff", "input-lock-save", "input-lock-show", "input-lock-verify", "layout-import", "length-budget-build", "length-budget-save", "length-check", "length-spec-budget-set", "length-verify", "license-verify", "local-model-check", "local-model-list", "local-model-run",
    "local-model-show", "local-model-verify", "local-provider-list", "local-provider-save", "local-provider-show", "macro-plan", "macro-validate", "map-suggest", "mapping-apply", "mapping-archive", "mapping-list", "mapping-order-view", "mapping-preview", "mapping-save", "mapping-show", "mapping-validate", "migrate-apply", "migrate-plan", "module-recall", "my-action-list", "my-action-run", "my-action-save", "my-action-show", "my-action-update", "number-eval", "number-list", "number-render", "number-save",
    "number-show", "number-trace", "number-validate", "object-export-verify", "object-instance-delete", "object-instance-export", "object-instance-list", "object-instance-revalidate", "object-instance-save", "object-instance-search", "object-instance-show", "object-instance-validate", "object-type-list", "object-type-register", "object-type-show", "object-type-validate", "order-archive", "order-can-build", "order-check", "order-close", "order-edit", "order-from-goal", "order-from-proposal", "order-list",
    "order-new", "order-proposal-check", "order-proposal-edit", "order-record-run", "order-release", "order-revise", "outline-apply", "outline-suggest", "overlay-apply", "pack-diff", "pack-hash", "pack-lock-verify", "pack-merge", "pack-release-create", "pack-release-freeze", "pack-release-verify", "pack-resolve", "pack-update", "pack-verify", "package-audit-list", "package-install", "package-installed-list", "package-installed-show", "package-source-list", "package-source-show", "package-uninstall",
    "package-upgrade", "package-verify", "param-diff", "param-table", "param-validate", "plan-explain", "plan-replace", "plan-solve", "point-create", "point-edit", "point-list", "point-render", "point-show", "point-usage", "point-view-create", "point-view-show", "portable-exit", "portable-export", "portable-import", "preset-apply", "preset-list", "preview-build", "preview-show", "preview-source", "preview-verify", "project-validate", "projection-create", "projection-history", "projection-impact",
    "projection-list", "projection-reproject", "projection-reset", "projection-show", "projection-spec-apply", "projection-spec-list", "projection-spec-preview", "projection-spec-show", "projection-spec-validate", "projection-tweak", "projection-validate", "prompt-compile", "protection-lock-check-change", "protection-lock-create", "protection-lock-digest", "protection-lock-list", "protection-lock-release", "protection-lock-show", "protocol-render", "protocol-validate", "provider-card-list", "provider-card-save",
    "provider-card-show", "provider-card-validate", "provider-needs-attach", "qa-confirm", "qa-delete", "qa-edit", "qa-generate", "qa-history", "qa-list", "qa-reproject", "qa-rule-list", "qa-rule-save", "qa-rule-show", "qa-rule-validate", "qa-show", "qa-source-map", "qa-validate", "quality-lite", "quantity-date", "quantity-locales", "quantity-parse", "quantity-render", "quantity-units", "quantity-validate", "quick-assemble", "reader-render", "reading-set-attach", "reading-set-build", "reading-set-cites",
    "reading-set-gate", "reading-set-list", "reading-set-save", "reading-set-show", "reading-set-verify", "rebuild-report-list", "rebuild-report-save", "rebuild-report-show", "rebuild-report-verify", "rebuild-verify", "recipe-card", "recipe-compile", "recipe-diff", "recipe-migration-list", "recipe-migration-migrate", "recipe-migration-preview", "recipe-migration-rollback", "recipe-migration-show", "recipe-migration-stay", "recipe-migration-verify", "recipe-upgrades", "recipe-validate", "recording-cancel",
    "recording-check", "recording-decide", "recording-recompile", "recording-replay", "recording-save", "recording-show", "recording-start", "recording-step", "recording-stop", "reference-impact", "reference-impact-locate", "reference-impact-save", "reference-impact-verify", "reflow-apply", "reflow-check", "reflow-decide", "reflow-select", "reflow-show", "reflow-start", "regression-deliverable", "regression-report-list", "regression-report-save", "regression-report-show", "regression-report-verify",
    "regression-run", "regression-suite-list", "regression-suite-save", "regression-suite-show", "regression-suite-validate", "report-a11y", "report-fidelity", "repro-export", "repro-import", "repro-rebuild", "repro-verify", "reuse-impact", "reuse-index", "route-list", "route-plan", "route-save", "route-show", "route-verify", "run-lock-apply-upgrades", "run-lock-build", "run-lock-change", "run-lock-upgrades", "run-lock-verify", "schema-induce", "sdir-diff", "sdir-export", "sdir-fuse", "sdir-import", "sdir-load",
    "sdir-merge", "sdir-repair", "sdir-validate", "series-plan", "slot-task-accept", "slot-task-chain", "slot-task-create", "slot-task-list", "slot-task-show", "slot-task-slots", "slot-task-submit", "slot-task-validate", "slot-task-verify", "source-add", "source-chain-build", "source-chain-verify", "source-verify", "spec-validate", "stale-check", "stale-ignore", "stale-preflight", "stale-recompute", "stale-show", "start-back", "start-choose", "start-new", "start-options", "start-show", "start-start",
    "suggestion-apply", "sync-apply", "sync-export", "sync-merge", "sync-status", "task-center-cancel", "task-center-list", "task-center-logs", "task-center-retry", "task-center-run", "task-center-show", "task-center-submit", "task-center-verify", "task-package-confirm", "task-package-export", "task-package-import-result", "task-package-inspect", "task-package-list", "task-package-result-list", "task-package-result-show", "task-package-result-verify", "task-package-run-result", "task-package-verify",
    "template-induce", "template-migrate", "trust-root-add", "trust-root-revoke", "trust-root-rotate", "trust-root-verify", "validate", "var-audit", "var-diff", "var-freeze", "var-list", "var-refresh", "var-resolve", "var-show", "var-usage", "variant-build", "workbench-assemble-v2", "workbench-graph", "workspace-bundle-export", "workspace-bundle-import", "workspace-bundle-list", "workspace-bundle-show", "workspace-bundle-verify", "zero-slice",
)


#: 弃用传递：旧名保留，replaced_by 必须是真实 entry。当前只登记 dispatch 里已确认的别名。
DEPRECATED = {
    # dispatch 的 `"iade-workbench-graph" | "workbench-graph"` 是同一实现的别名；
    # 新名 workbench-graph 作为替代者，旧名保留可定位。
    "iade-workbench-graph": {"status": "deprecated", "replaced_by": "workbench-graph"},
}



_REGISTERED_OPS = _REGISTERED_OPS + ("port-route", "port-plan", "port-graph-check", "port-stale-diff", "template-port-requirements", "template-port-plan", "order-port-plan", "order-batch-port-plan", "port-plan-stale", "asset-ledger-list", "asset-ledger-verify", "port-call", "port-plan-call", "asset-ledger-propose", "asset-ledger-import", "asset-ledger-reenter", "asset-ledger-review", "asset-ledger-promote", "asset-ledger-deprecate", "asset-ledger-mark-stale", "asset-ledger-refresh", "port-invoke", "port-run", "port-export", "port-audit", "port-pack", "port-import", "port-evidence", "port-ccos", "port-trust")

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
            raise SystemExit(("op %s 的 side_effect 未分类（unknown 不入场）" % name)
                         + _RAISE_GUIDE)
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



def _validate_identity(doc: dict, errs: list[str], names: list) -> None:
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


def _entry_flag_issues(e: dict, name: object, buckets: set) -> list[str]:
    out: list[str] = []
    se = e.get("side_effect")
    cap = e.get("capability")
    ann = e.get("annotations") or {}
    read_only = ann.get("readOnlyHint") is True
    if se not in ("none", "fs_write"):
        out.append("%s：side_effect 必须是 none|fs_write" % name)
    if cap is not None and cap not in buckets:
        out.append("%s：capability 桶不在 protocol/capabilities.json：%s" % (name, cap))
    if se == "fs_write" and not cap:
        out.append("%s：写能力缺 capability 桶" % name)
    if (cap or se == "fs_write") and not e.get("consent_required"):
        out.append("%s：需授权动作 consent_required 必须 true" % name)
    if read_only != (se == "none" and not cap):
        out.append("%s：readOnlyHint 与 side_effect/capability 不一致" % name)
    if read_only:
        if e.get("consent_required"):
            out.append("%s：只读能力不得要求 consent" % name)
        if ann.get("idempotentHint") is not True:
            out.append("%s：只读能力 idempotentHint 必须 true" % name)
    if not read_only and not e.get("examples"):
        out.append("%s：写能力必须至少有 1 个 example" % name)
    if ann.get("destructiveHint") is not False or ann.get("openWorldHint") is not False:
        out.append("%s：destructive/openWorld 必须按当前本地能力标 false" % name)
    return out


def _entry_lifecycle_issues(e: dict, name: object, by_name: dict) -> list[str]:
    out: list[str] = []
    if e.get("deprecated") != (e.get("status") == "deprecated"):
        out.append("%s：deprecated 与 status=deprecated 必须同真同假" % name)
    if e.get("deprecated"):
        rep = e.get("replaced_by")
        if not rep or rep not in by_name:
            out.append("%s：弃用能力必须指向真实 replaced_by（%r）" % (name, rep))
    elif e.get("replaced_by") is not None:
        out.append("%s：未弃用能力 replaced_by 必须 null" % name)
    return out


def _entry_schema_issues(e: dict, name: object) -> list[str]:
    out: list[str] = []
    inp = e.get("input_schema")
    out_schema = e.get("output_schema")
    if not isinstance(inp, dict) or inp.get("type") != "object":
        out.append("%s：input_schema 必须是 type=object 的 JSON Schema" % name)
    else:
        props = inp.get("properties")
        req = inp.get("required") or []
        if not isinstance(props, dict):
            out.append("%s：input_schema.properties 必须是对象" % name)
        elif not set(req) <= set(props):
            out.append("%s：input_schema.required 含未声明字段" % name)
        if inp.get("additionalProperties") not in (True, False, None) and not isinstance(inp.get("additionalProperties"), dict):
            out.append("%s：additionalProperties 必须是 bool/schema" % name)
    if not isinstance(out_schema, dict):
        out.append("%s：output_schema 必须补齐为 JSON Schema 对象" % name)
    return out


def _entry_surface_issues(e: dict, name: object) -> list[str]:
    out: list[str] = []
    surf = e.get("surfaces") or {}
    if not any(surf.get(k) for k in ("cli", "mcp", "ui", "tui", "nf_tools")):
        out.append("%s：每个能力至少有一个面" % name)
    if not (surf.get("mcp") or {}).get("tool") == name:
        out.append("%s：MCP tool 名必须等于能力名（同参同 id）" % name)
    return out


def _entry_example_issues(e: dict, name: object) -> list[str]:
    out: list[str] = []
    inp = e.get("input_schema")
    out_schema = e.get("output_schema")
    for i, ex in enumerate(e.get("examples") or []):
        if not isinstance(ex, dict) or "input" not in ex:
            out.append("%s：examples[%d] 缺 input" % (name, i)); continue
        if isinstance(inp, dict):
            for issue in validate_instance(ex.get("input"), inp):
                out.append("%s：examples[%d].input %s %s" % (name, i, issue["path"], issue["message"]))
        if "output" in ex and isinstance(out_schema, dict):
            for issue in validate_instance(ex.get("output"), out_schema):
                out.append("%s：examples[%d].output %s %s" % (name, i, issue["path"], issue["message"]))
    return out


def validate(doc: dict) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict) or doc.get("schema") != "nf-capability-registry/1":
        return ["顶层 schema 必须是 nf-capability-registry/1"]
    entries = doc.get("entries", [])
    names = [e.get("name") for e in entries]
    if len(names) != len(set(names)):
        errs.append("entries[].name 重复")
    _validate_identity(doc, errs, names)
    buckets = _bucket_names()
    by_name = {e.get("name"): e for e in entries}
    for e in entries:
        name = e.get("name")
        errs += _entry_flag_issues(e, name, buckets)
        errs += _entry_lifecycle_issues(e, name, by_name)
        errs += _entry_schema_issues(e, name)
        errs += _entry_surface_issues(e, name)
        errs += _entry_example_issues(e, name)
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
    if set(_REGISTERED_OPS) != (set(nf_tools.READ_OPS) | set(nf_tools.WRITE_OPS)):
        errs.append("nf_capabilities 的 _REGISTERED_OPS 与 nf_tools.READ_OPS/WRITE_OPS 不一致"
                    "（修复指引：同步静态名册）")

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
    atomic_write.write_text(HELP_OUT, help_module_text(doc))
    atomic_write.write_text(MCP_OUT, mcp_text(doc))
    atomic_write.write_text(TUI_OUT, tui_catalog_text(doc))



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
        atomic_write.write_text(OUT, render(doc))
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



#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
if __name__ == "__main__":
    raise SystemExit(main())

