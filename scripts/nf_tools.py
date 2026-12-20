#!/usr/bin/env python3
"""`nf-tools.json` 单一工具清单：把 op 面从「三处各自描述」收敛成一份可复算的清单。

为什么（2026-11-29，整合执行包 W1 路线乙）：0.3.7 A 收口缺 `nf-tools.json`——CLI 文档一份表、
`dispatch` 一份 match、MCP/安卓/JNA 各接一份，谁新增 op 都可能漏改一处。本脚本把
`app/core/src/ops/mod.rs` 的 `dispatch` 作为**唯一权威**（代码里真有的 op），
`app/docs/CLI.md` §3 作为**文档面**交叉核对，产出 `app/nf-tools.json`：

    python scripts/nf_tools.py --write   # 生成/更新
    python scripts/nf_tools.py --check   # 与现盘逐字节比对（漂移即 exit 1）

纪律：
- 生成物确定性：op 按名字排序、无时间戳、LF 行尾；同输入两次生成逐字节一致。
- 不伪造契约：文档没写请求字段的 op 标 `documented=false`、`request_fields=[]`，
  并把名字列进 `undocumented`（当前欠账如实上报，不补想象值）。
- 副作用只认显式集：`READ_OPS`（纯计算/校验）与 `WRITE_OPS`（落盘/生成件）之外的
  op 一律 `unknown`——宁可少放行，不把写 op 误标成只读。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop" / "src"))

from core import atomic_write  # noqa: E402

DISPATCH = "app/core/src/ops/mod.rs"
CLI_DOC = "app/docs/CLI.md"
OUT_REL = "app/nf-tools.json"
SCHEMA = "nf-tools/1"
ABI = "nf-app-core/1"
ENDS = ["cli", "android", "desktop-jna"]

#: 纯计算 / 校验 / 只读渲染：无落盘、无网络、无子进程（条目按名排序，一行多列）。
READ_OPS = frozenset({
    "action-journal", "action-kinds", "action-replay", "action-sessions", "action-show", "action-verify", "address-alias-add", "address-index", "address-parse", "address-resolve", "agent-plan-check", "agent-plan-execute", "agent-policy-resolve", "agent-trace-check", "ai-ledger-history", "ai-ledger-trace", "ai-ledger-verify", "ai-plan", "ai-run-verify", "assemble-dry-run", "assemble-explain", "assemble-explain-check", "assemble-explain-state", "assemble-inspect", "assembly-view-actions",
    "assembly-view-select", "assembly-view-show", "audit-verify", "block-plan", "budget-check", "build-plan", "build-why", "candidate-diff", "candidate-list", "candidate-show", "candidate-verify", "canonical", "cap-check", "capability-get", "capability-list", "capability-registry", "card-diff", "card-history", "card-list", "card-rule-list", "card-rule-show", "card-rule-validate", "card-show", "card-validate", "claim-verify", "compose-render", "compose-validate", "consistency-check",
    "consistency-policy-list", "consistency-policy-show", "consistency-policy-validate", "consistency-report-list", "consistency-report-show", "consistency-report-verify", "constraint-eval", "constraint-pack-list", "constraint-pack-show", "constraint-pack-validate", "context-list", "context-show", "context-verify", "contract-compile", "contract-explain", "contract-solve", "dataset-binding-list", "dataset-binding-show", "dataset-binding-validate", "dataset-contract-list",
    "dataset-contract-show", "dataset-contract-validate", "dataset-list", "dataset-manifest", "dataset-order-view", "dataset-output-show", "dataset-reassemble", "dataset-show", "dataset-slot-list", "dataset-slot-show", "dataset-swap-preview", "dataset-validate", "dataset-verify", "diff-acceptance-list", "diff-acceptance-show", "diff-build", "diff-list", "diff-show", "diff-source", "diff-verify", "draft-block-op", "draft-create", "draft-diff", "draft-merge", "draft-to-spec", "dry-run-compare",
    "edit-append", "edit-replay", "environment-capture", "environment-diff", "environment-list", "environment-rebuild", "environment-show", "evidence-gap-audit", "evidence-gap-list", "evidence-gap-show", "evidence-verify", "evidence-verify-package", "export-accessible", "extension-list", "extension-verify", "form-check", "form-list", "form-sample-list", "form-sample-show", "form-sample-validate", "form-sample-verify", "form-show", "form-template-list", "form-template-show",
    "form-template-validate", "form-validate", "fragment-validate", "fulltext-search", "graph-compile", "graph-typecheck", "graph-validate", "human-confirm-list", "human-confirm-show", "human-confirm-verify", "human-gate", "iade-annotations", "iade-asset-verify", "iade-catalog-verify", "iade-claim-list", "iade-list", "iade-open", "iade-receipt-verify", "iade-search", "iade-stats", "iade-workbench-graph", "impact-analyze", "impact-report-list", "impact-report-show", "impact-report-verify",
    "import-sniff", "induction-check", "induction-decide", "induction-show", "induction-start", "input-lock-build", "input-lock-diff", "input-lock-show", "input-lock-verify", "length-budget-build", "length-check", "length-verify", "license-verify", "local-model-check", "local-model-list", "local-model-show", "local-model-verify", "local-provider-list", "local-provider-show", "macro-plan", "macro-validate", "map-suggest", "mapping-list", "mapping-order-view", "mapping-preview", "mapping-show",
    "mapping-validate", "migrate-plan", "module-recall", "my-action-list", "my-action-show", "number-eval", "number-list", "number-show", "number-trace", "number-validate", "object-export-verify", "object-instance-list", "object-instance-revalidate", "object-instance-search", "object-instance-show", "object-instance-validate", "object-type-list", "object-type-show", "object-type-validate", "order-archive", "order-can-build", "order-check", "order-close", "order-edit", "order-from-goal",
    "order-from-proposal", "order-list", "order-new", "order-proposal-check", "order-proposal-edit", "order-record-run", "order-release", "order-revise", "outline-apply", "outline-suggest", "pack-diff", "pack-hash", "pack-lock-verify", "pack-release-verify", "pack-resolve", "pack-verify", "package-audit-list", "package-installed-list", "package-installed-show", "package-source-list", "package-source-show", "package-verify", "param-diff", "param-table", "param-validate", "plan-explain",
    "plan-replace", "plan-solve", "point-list", "point-show", "point-usage", "point-view-show", "portable-exit", "preset-list", "preview-build", "preview-show", "preview-source", "preview-verify", "project-validate", "projection-history", "projection-impact", "projection-list", "projection-show", "projection-spec-list", "projection-spec-preview", "projection-spec-show", "projection-spec-validate", "projection-validate", "prompt-compile", "protection-lock-check-change", "protection-lock-digest",
    "protection-lock-list", "protection-lock-show", "protocol-render", "protocol-validate", "provider-card-list", "provider-card-show", "provider-card-validate", "qa-history", "qa-list", "qa-rule-list", "qa-rule-show", "qa-rule-validate", "qa-show", "qa-source-map", "qa-validate", "quality-lite", "quantity-date", "quantity-locales", "quantity-parse", "quantity-units", "quantity-validate", "quick-assemble", "reader-render", "reading-set-build", "reading-set-cites", "reading-set-gate",
    "reading-set-list", "reading-set-show", "reading-set-verify", "rebuild-report-list", "rebuild-report-show", "rebuild-report-verify", "rebuild-verify", "recipe-card", "recipe-compile", "recipe-diff", "recipe-migration-list", "recipe-migration-preview", "recipe-migration-show", "recipe-migration-verify", "recipe-upgrades", "recipe-validate", "recording-check", "recording-replay", "recording-show", "reference-impact", "reference-impact-locate", "reference-impact-verify", "reflow-check",
    "reflow-decide", "reflow-select", "reflow-show", "reflow-start", "regression-deliverable", "regression-report-list", "regression-report-show", "regression-report-verify", "regression-run", "regression-suite-list", "regression-suite-show", "regression-suite-validate", "report-a11y", "report-fidelity", "repro-verify", "reuse-impact", "reuse-index", "route-list", "route-plan", "route-show", "route-verify", "run-lock-apply-upgrades", "run-lock-build", "run-lock-upgrades", "run-lock-verify",
    "schema-induce", "sdir-diff", "sdir-validate", "series-plan", "slot-task-chain", "slot-task-list", "slot-task-show", "slot-task-slots", "slot-task-submit", "slot-task-validate", "slot-task-verify", "source-chain-verify", "source-verify", "spec-validate", "stale-check", "stale-preflight", "stale-show", "start-options", "start-show", "suggestion-apply", "sync-apply", "sync-export", "sync-merge", "sync-status", "task-center-list", "task-center-logs", "task-center-show", "task-center-verify",
    "task-package-inspect", "task-package-list", "task-package-result-list", "task-package-result-show", "task-package-result-verify", "task-package-run-result", "task-package-verify", "template-induce", "trust-root-verify", "validate", "var-audit", "var-diff", "var-list", "var-resolve", "var-show", "var-usage", "variant-build", "workbench-graph", "workspace-bundle-list", "workspace-bundle-show", "workspace-bundle-verify", "zero-slice",
})

#: 落盘 / 生成件 / 改状态：调用即可能写文件（含 out_dir、append、apply、import 一族）。
WRITE_OPS = frozenset({
    "action-apply", "action-preview", "action-redo", "action-reject", "action-session-undo", "action-undo", "agent-report-v2", "ai-ledger-append", "ai-ledger-export", "assemble", "assemble-resume", "assemble-rollback", "assemble-run", "assembly-view-execute", "assembly-view-submit-task", "audit-append", "block-incremental", "build-incremental", "build-journal", "build-run", "candidate-accept", "candidate-discard", "candidate-reject", "candidate-revise", "candidate-submit", "card-project",
    "card-reproject", "card-reset", "card-rule-save", "card-tweak", "ccos-build-task", "ccos-import-result", "claim-add", "compose-run", "consistency-policy-save", "consistency-report-save", "constraint-attach", "constraint-pack-save", "context-assemble", "dataset-binding-save", "dataset-contract-register", "dataset-import", "dataset-output-save", "dataset-slot-save", "dataset-swap", "diff-accept", "diff-save", "environment-save", "evidence-create", "evidence-freeze", "evidence-gap-link",
    "evidence-keygen", "evidence-pack", "export", "export-preset", "export-profile", "extension-apply", "form-sample-export", "form-sample-open", "form-template-start", "human-confirm", "human-confirm-batch", "human-gate-apply", "iade-annotate", "iade-asset-create", "iade-backup", "iade-catalog-export", "iade-ccos-import-result", "iade-ccos-task", "iade-claim-create", "iade-claim-update", "iade-delete-annotation", "iade-delete-document", "iade-export-annotations", "iade-import-file",
    "iade-import-folder", "iade-import-text", "iade-receipt-create", "iade-rename-document", "iade-repair", "iade-restore", "iade-review-annotation", "iade-sync-export", "iade-sync-import", "iade-update-annotation", "iade-update-block", "impact-apply", "impact-report-save", "import", "induction-apply", "input-lock-save", "layout-import", "length-budget-save", "length-spec-budget-set", "local-model-run", "local-provider-save", "mapping-apply", "mapping-archive", "mapping-save", "migrate-apply",
    "my-action-run", "my-action-save", "my-action-update", "number-render", "number-save", "object-instance-delete", "object-instance-export", "object-instance-save", "object-type-register", "overlay-apply", "pack-merge", "pack-release-create", "pack-release-freeze", "pack-update", "package-install", "package-uninstall", "package-upgrade", "point-create", "point-edit", "point-render", "point-view-create", "portable-export", "portable-import", "preset-apply", "projection-create",
    "projection-reproject", "projection-reset", "projection-spec-apply", "projection-tweak", "protection-lock-create", "protection-lock-release", "provider-card-save", "provider-needs-attach", "qa-confirm", "qa-delete", "qa-edit", "qa-generate", "qa-reproject", "qa-rule-save", "quantity-render", "reading-set-attach", "reading-set-save", "rebuild-report-save", "recipe-migration-migrate", "recipe-migration-rollback", "recipe-migration-stay", "recording-cancel", "recording-decide",
    "recording-recompile", "recording-save", "recording-start", "recording-step", "recording-stop", "reference-impact-save", "reflow-apply", "regression-report-save", "regression-suite-save", "repro-export", "repro-import", "repro-rebuild", "route-save", "run-lock-change", "sdir-export", "sdir-fuse", "sdir-import", "sdir-load", "sdir-merge", "sdir-repair", "slot-task-accept", "slot-task-create", "source-add", "source-chain-build", "stale-ignore", "stale-recompute", "start-back", "start-choose",
    "start-new", "start-start", "task-center-cancel", "task-center-retry", "task-center-run", "task-center-submit", "task-package-confirm", "task-package-export", "task-package-import-result", "template-migrate", "trust-root-add", "trust-root-revoke", "trust-root-rotate", "var-freeze", "var-refresh", "workbench-assemble-v2", "workspace-bundle-export", "workspace-bundle-import",
})

#: Python 面 op（组合工作台 / 域包向导 / V7 只读切片）的副作用表：
#: 不经 Rust dispatch，仍进同一 registry / MCP / capability / consent 面。
PY_OPS = {
    "action-chain-list": "none", "adapter-matrix-list": "none", "ai-retry-list": "none", "ai-task-board-list": "none", "assembly-report-list": "none", "build-receipt-list": "none", "card-writeback-verify": "none", "change-set-list": "none", "clarification-box-list": "none", "collab-edit-list": "none", "combo-workbench-catalog": "none", "combo-workbench-compat": "none", "combo-workbench-compat-ack": "fs_write", "combo-workbench-compat-list": "none", "combo-workbench-compat-save": "fs_write",
    "combo-workbench-compat-show": "none", "combo-workbench-create-order": "fs_write", "combo-workbench-list": "none", "combo-workbench-materialize": "fs_write", "combo-workbench-materialize-preview": "none", "combo-workbench-save": "fs_write", "combo-workbench-show": "none", "combo-workbench-solve": "none", "compare-version-list": "none", "conditional-route-list": "none", "content-branch-list": "none", "context-action-bar-list": "none", "context-budget-list": "none",
    "data-source-list": "none", "delivery-receipt-list": "none", "delivery-spec-list": "none", "domain-pack-check": "none", "domain-pack-copy": "fs_write", "domain-pack-edit": "fs_write", "domain-pack-install": "fs_write", "domain-pack-list": "none", "domain-pack-new": "fs_write", "domain-pack-show": "none", "domain-pack-templates": "none", "domain-pack-validate": "fs_write", "domain-scaffold-links": "none", "domain-scaffold-templates": "none", "duplicate-list": "none",
    "evidence-snapshot-list": "none", "extension-source-list": "none", "extension-source-list-updates": "none", "fact-conflict-list": "none", "failure-diagnose-list": "none", "form-pack-list": "none", "handoff-list": "none", "human-log-list": "none", "i18n-list": "none", "length-variant-list": "none", "memory-list": "none", "multiform-export-list": "none", "multiform-list": "none", "order-batch-list": "none", "order-branch-list": "none", "order-freeze-list": "none", "order-merge-list": "none",
    "outline-list": "none", "param-snippet-list": "none", "permission-list": "none", "plugin-debug-capabilities": "none", "plugin-debug-sessions": "none", "plugin-lifecycle-list": "none", "preservation-archive-list": "none", "production-series-list": "none", "production-template-list": "none", "provider-trial-list": "none", "recipe-change-impact-list": "none", "recipe-composition-list": "none", "recipe-pack-list": "none", "recipe-standoff-list": "none", "recipe-variant-list": "none",
    "refactor-list": "none", "release-note-list": "none", "repair-list": "none", "repro-failure-list": "none", "review-pack-list": "none", "run-replay-list": "none", "saved-view-list": "none", "session-snapshot-list": "none", "shared-block-list": "none", "side-by-side-list": "none", "slot-candidates-list": "none", "slot-template-list": "none", "source-coloring-list": "none", "style-pack-list": "none", "task-thread-list": "none", "term-change-list": "none", "undo-tree-list": "none",
    "verify-only-list": "none", "version-matrix-list": "none", "watch-list": "none", "window-object-list": "none", "work-mode-modes": "none", "workspace-layout-list": "none",
    "a11y-route-status": "none",
    "a11y-route-verify": "none",
    "a11y-route-view": "none",
    "cost-limit-status": "none",
    "cost-limit-verify": "none",
    "debug-session-show": "none",
    "debug-session-verify": "none",
    "drag-drop-list-transfers": "none",
    "drag-drop-list-windows": "none",
    "drag-drop-verify": "none",
    "export-checksum-list": "none",
    "export-checksum-verify": "none",
    "form-a11y-verify": "none",
    "form-consistency-receipts": "none",
    "form-consistency-show": "none",
    "inline-help-list": "none",
    "inline-help-verify": "none",
    "live-lint-rules": "none",
    "live-lint-verify": "none",
    "order-handoff-verify": "none",
    "order-timeline-show": "none",
    "order-timeline-verify": "none",
    "schema-gen-verify": "none",
    "tbd-draft-show": "none",
}

SIDE_EFFECTS = ("none", "fs_write", "unknown")
GUIDE = "修复指引："
#: CLI.md 里以「同 X」继承字段说明的行（只继承登记字段，不猜）。值为 (目标, 排除字段)。
REQUEST_ALIASES = {
    "assemble-explain-check": ("assemble-explain", frozenset({"fragment_id"})),
}


def _rel(root: Path, rel: str) -> Path:
    return root / rel


def parse_dispatch(root: Path) -> list[str]:
    """从 `dispatch` 的 match arm 取 op 名（代码面权威）。"""
    src = _rel(root, DISPATCH).read_text(encoding="utf-8")
    # 一条 arm 可能是 `"a" | "b" => ...`；两个名字都要登记，否则别名进不了 graph/2 白名单。
    names: list[str] = []
    for m in re.finditer(r'^[ \t]*((?:"[a-z0-9-]+"[ \t]*\|[ \t]*)*"[a-z0-9-]+")[ \t]*=>', src, re.M):
        names.extend(re.findall(r'"([a-z0-9-]+)"', m.group(1)))
    return sorted(set(names))


def _expand_cell(text: str) -> list[str]:
    """展开 `` `a` / `b` `` 与 `` `trust-root-add/rotate/verify` `` 两种写法。"""
    out: list[str] = []
    for span in re.findall(r"`([^`]+)`", text):
        parts = [p.strip() for p in span.split("/")]
        first = parts[0]
        prefix = first[: first.rfind("-") + 1] if "-" in first else ""
        for i, part in enumerate(parts):
            if not part:
                continue
            if i and ("-" not in part) and prefix:
                part = prefix + part
            if re.fullmatch(r"[a-z0-9-]+", part):
                out.append(part)
    return out


def parse_doc(root: Path) -> dict[str, dict]:
    """解析 CLI.md §3 的 op 表 → {op: {request, result, exit}}（文档面，可能不全）。"""
    txt = _rel(root, CLI_DOC).read_text(encoding="utf-8")
    m = re.search(r"^## 3\. Op 表.*?$(.*?)(?=^## )", txt, re.S | re.M)
    if not m:
        return {}
    found: dict[str, dict] = {}
    for line in m.group(1).splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or "`" not in cells[0]:
            continue
        names = _expand_cell(cells[0])
        if not names:
            continue
        for name in names:
            found.setdefault(name, {"request": cells[1] if len(cells) > 1 else "",
                                    "result": cells[2] if len(cells) > 2 else "",
                                    "exit": cells[3] if len(cells) > 3 else ""})
    return found


def parse_fields(request_cell: str) -> list[str]:
    """从请求字段说明里取字段名（`name` / `name?` / `a?/b?` / `items[]`）。

    同一反引号里用 `/`、`,`、`+` 并列字段（如 `trust,root,fingerprint?`）时逐个取；
    `[]` 只是数组标记，登记字段名本身（`outline`）。嵌套对象字面量（含 `{}`）跳过，
    其中的键属于另一个对象，不冒充顶层请求字段。
    """
    names: list[str] = []
    for span in re.findall(r"`([^`]+)`", request_cell):
        if "{" in span.split(":", 1)[0] or "}" in span.split(":", 1)[0]:
            continue
        head = span.split(":", 1)[0]
        for part in re.split(r"[/,+]", head):
            part = part.strip().rstrip("?").strip()
            if part.endswith("[]"):
                part = part[:-2]
            if re.fullmatch(r"[a-z_][a-z0-9_]*", part) and part not in names:
                names.append(part)
    return names


def classify(name: str) -> str:
    if name in READ_OPS:
        return "none"
    if name in WRITE_OPS:
        return "fs_write"
    return "unknown"


def _request_fields(name: str, d: dict | None, doc: dict,
                    reg_entries: dict[str, dict]) -> list[str]:
    """请求字段：文档解析 → 同 X 继承 → registry input_schema 投影（V6-04 能力契约源优先）。"""
    fields = parse_fields(d["request"]) if d else []
    if d and not fields and name in REQUEST_ALIASES:
        target, omit = REQUEST_ALIASES[name]
        td = doc.get(target) or {}
        fields = [f for f in parse_fields(td.get("request", "")) if f not in omit]
    # V6-04：registry 是能力契约源。CLI.md 未登记的 op 已由 core-handler 静态补录时，
    # nf-tools 的 request_fields 投影它（不再假装未文档 = 无字段）。
    re_ = reg_entries.get(name)
    if isinstance(re_, dict):
        props = (re_.get("input_schema") or {}).get("properties")
        if isinstance(props, dict) and props:
            fields = list(props.keys())
    return fields


def build(root: Path) -> dict:
    ops = parse_dispatch(root)
    doc = parse_doc(root)
    reg = root / "app" / "capability-registry.json"
    reg_entries: dict[str, dict] = {}
    if reg.is_file():
        try:
            reg_doc = json.loads(reg.read_text(encoding="utf-8"))
            reg_entries = {e.get("name"): e for e in reg_doc.get("entries", [])
                           if isinstance(e, dict)}
        except Exception:
            reg_entries = {}
    all_ops = READ_OPS | WRITE_OPS
    names = sorted(set(ops) | set(PY_OPS))
    extra = sorted(all_ops - set(names))
    rows = []
    for name in names:
        d = doc.get(name)
        fields = _request_fields(name, d, doc, reg_entries)
        rows.append({
            "name": name,
            "documented": bool(d),
            "request_fields": fields,
            "request": d["request"] if d else "",
            "result": d["result"] if d else "",
            "exit": d["exit"] if d else "",
            "side_effect": PY_OPS.get(name) or classify(name),
            "ends": list(ENDS),
        })
    payload = {
        "schema": SCHEMA,
        "abi": {"name": ABI},
        "source": {"dispatch": DISPATCH, "doc": CLI_DOC + " §3"},
        "count": len(rows),
        "documented_count": sum(1 for r in rows if r["documented"]),
        "undocumented": [r["name"] for r in rows if not r["documented"]],
        "side_effects": {k: sum(1 for r in rows if r["side_effect"] == k)
                         for k in SIDE_EFFECTS},
        "ops": rows,
    }
    # V6-04：nf-tools 是 registry 的 op 台账视图——顶部带同一 registry 身份（可在 --check 里对照）。
    if reg.is_file():
        try:
            r = json.loads(reg.read_text(encoding="utf-8"))
            payload["registry_digest"] = r.get("registry_digest")
            payload["registry_version"] = r.get("version")
        except Exception:
            pass
    if extra:
        payload["stale_annotations"] = extra
    payload["digest"] = hashlib.sha256(
        json.dumps(payload["ops"], ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return payload


def render(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def write(root: Path) -> int:
    payload = build(root)
    out = _rel(root, OUT_REL)
    atomic_write.write_text(out, render(payload))
    print("== nf-tools --write ==")
    print("  产物：%s（op %d · 文档覆盖 %d · 未文档 %d）"
          % (OUT_REL, payload["count"], payload["documented_count"],
             len(payload["undocumented"])))
    print("  副作用：%s" % payload["side_effects"])
    if payload.get("stale_annotations"):
        print("  ⚠ 注解里有代码中不存在的 op：%s" % ", ".join(payload["stale_annotations"]),
              file=sys.stderr)
        return 1
    if payload["side_effects"]["unknown"]:
        print("  ⚠ 未分类副作用的 op：%s（修复指引：在 scripts/nf_tools.py 的 READ_OPS/"
              "WRITE_OPS 显式归类；不许默认只读）"
              % ", ".join(r["name"] for r in payload["ops"] if r["side_effect"] == "unknown"),
              file=sys.stderr)
        return 1
    return 0


def check(root: Path) -> int:
    payload = build(root)
    out = _rel(root, OUT_REL)
    if not out.is_file():
        print("  ✗ 缺 %s（%s 先跑 --write）" % (OUT_REL, GUIDE), file=sys.stderr)
        return 1
    want = render(payload)
    got = out.read_text(encoding="utf-8")
    if got != want:
        print("  ✗ %s 与生成结果不一致（%s 重新 --write 并复核 diff，勿手改清单）"
              % (OUT_REL, GUIDE), file=sys.stderr)
        return 1
    print("== nf-tools --check == 一致（op %d · digest %s…）"
          % (payload["count"], payload["digest"][:12]))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="nf-tools.json 生成/校验（单一工具清单）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="生成/更新 app/nf-tools.json")
    g.add_argument("--check", action="store_true", help="与现盘逐字节比对")
    g.add_argument("--json", action="store_true", help="只打印清单 JSON（不落盘）")
    args = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    if args.write:
        return write(ROOT)
    if args.check:
        return check(ROOT)
    print(render(build(ROOT)), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
