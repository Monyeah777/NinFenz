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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "desktop" / "src"))

from core import atomic_write  # noqa: E402
from nf_tools_build import (
    ABI as ABI, CLI_DOC as CLI_DOC, DISPATCH as DISPATCH, ENDS as ENDS, GUIDE as GUIDE,
    OUT_REL as OUT_REL, REQUEST_ALIASES as REQUEST_ALIASES, SCHEMA as SCHEMA,
    SIDE_EFFECTS as SIDE_EFFECTS, _expand_cell as _expand_cell, _rel as _rel,
    _request_fields as _request_fields, build_payload as _build_payload, classify as _classify_impl,
    parse_dispatch as parse_dispatch, parse_doc as parse_doc, parse_fields as parse_fields,
    render as render,
    )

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
    "saved-view-create": "fs_write",
    "saved-view-pin": "fs_write",
    "cost-limit-raise": "fs_write",
    "watch-add": "fs_write",
}

PY_OPS.update({
    "a11y-route-landmarks": "none",
    "a11y-route-shortcuts": "none",
    "a11y-route-show": "none",
    "assembly-report-verify": "none",
    "build-receipt-verify": "none",
    "change-set-verify": "none",
    "collab-edit-verify": "none",
    "compare-version-verify": "none",
    "content-branch-verify": "none",
    "context-action-bar-verify": "none",
    "data-source-verify": "none",
    "delivery-receipt-verify": "none",
    "delivery-spec-outputs": "none",
    "delivery-spec-verify": "none",
    "domain-scaffold-verify": "none",
    "duplicate-verify": "none",
    "evidence-snapshot-verify": "none",
    "extension-source-scan": "none",
    "extension-source-verify": "none",
    "fact-conflict-verify": "none",
    "form-a11y-list": "none",
    "form-pack-verify": "none",
    "i18n-verify": "none",
    "inline-help-do": "none",
    "inline-help-hint": "none",
    "inline-help-show": "none",
    "length-variant-verify": "none",
    "memory-conflict-check": "none",
    "memory-context": "none",
    "memory-verify": "none",
    "multiform-check": "none",
    "multiform-export-verify": "none",
    "multiform-verify": "none",
    "order-branch-tree": "none",
    "outline-verify": "none",
    "permission-audit": "none",
    "permission-verify": "none",
    "plugin-debug-verify": "none",
    "preservation-archive-verify": "none",
    "recipe-pack-verify": "none",
    "refactor-verify": "none",
    "release-note-verify": "none",
    "review-pack-verify": "none",
    "saved-view-sidebar": "none",
    "saved-view-verify": "none",
    "session-snapshot-verify": "none",
    "shared-block-notifications": "none",
    "shared-block-verify": "none",
    "side-by-side-verify": "none",
    "slot-template-instances": "none",
    "slot-template-verify": "none",
    "source-coloring-verify": "none",
    "style-pack-verify": "none",
    "task-thread-verify": "none",
    "term-change-verify": "none",
    "undo-tree-verify": "none",
    "version-matrix-verify": "none",
    "watch-events": "none",
    "watch-pending": "none",
    "window-object-conflicts": "none",
    "window-object-verify": "none",
    "workspace-layout-current": "none",
    "workspace-layout-resolve": "none",
    "workspace-layout-verify": "none",
})


PY_OPS.update({
    "action-chain-show": "none",
    "action-chain-verify": "none",
    "ai-retry-show": "none",
    "ai-retry-verify": "none",
    "assembly-report-show": "none",
    "card-writeback-show": "none",
    "change-set-search": "none",
    "change-set-show": "none",
    "collab-edit-show": "none",
    "compare-version-show": "none",
    "content-branch-doc-show": "none",
    "content-branch-merge-preview": "none",
    "content-branch-show": "none",
    "context-budget-show": "none",
    "context-budget-verify": "none",
    "cost-limit-bill": "none",
    "delivery-spec-check": "none",
    "delivery-spec-show": "none",
    "evidence-snapshot-compare": "none",
    "evidence-snapshot-show": "none",
    "fact-conflict-history": "none",
    "fact-conflict-show": "none",
    "human-log-show": "none",
    "live-lint-check": "none",
    "live-lint-explain": "none",
    "memory-search": "none",
    "memory-show": "none",
    "multiform-links": "none",
    "multiform-trace": "none",
    "param-snippet-references": "none",
    "param-snippet-show": "none",
    "param-snippet-verify": "none",
    "permission-show": "none",
    "preservation-archive-show": "none",
    "provider-trial-compare": "none",
    "provider-trial-show": "none",
    "provider-trial-verify": "none",
    "saved-view-show": "none",
    "session-snapshot-show": "none",
    "shared-block-refs": "none",
    "shared-block-show": "none",
    "side-by-side-show": "none",
    "side-by-side-view": "none",
    "source-coloring-show": "none",
    "source-coloring-view": "none",
    "undo-tree-branches": "none",
    "undo-tree-show": "none",
    "undo-tree-tree": "none",
    "verify-only-show": "none",
    "verify-only-verify": "none",
    "workspace-layout-show": "none",
})


def classify(name: str) -> str:
    return _classify_impl(name, READ_OPS, WRITE_OPS)


def build(root: Path) -> dict:
    return _build_payload(root, READ_OPS, WRITE_OPS, PY_OPS)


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
