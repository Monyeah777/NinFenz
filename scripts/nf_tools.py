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

#: 纯计算 / 校验 / 只读渲染：无落盘、无网络、无子进程。
READ_OPS = frozenset({
    "ai-plan", "ai-run-verify",
    "audit-verify", "block-plan", "budget-check", "build-plan", "build-why",
    "canonical", "claim-verify", "compose-validate", "contract-compile", "draft-create", "draft-block-op", "draft-diff", "draft-to-spec", "quick-assemble", "suggestion-apply",
    "outline-suggest", "outline-apply", "variant-build", "draft-merge", "quality-lite", "reader-render", "series-plan", "fulltext-search", "agent-trace-check", "agent-plan-check", "agent-plan-execute",
    "contract-explain", "contract-solve",
    "evidence-verify", "evidence-verify-package",
    "extension-list", "extension-verify", "fragment-validate",
    "graph-compile", "graph-typecheck", "graph-validate", "recipe-compile", "recipe-validate",
    "import-sniff", "license-verify", "macro-plan", "macro-validate",
    "map-suggest", "migrate-plan", "pack-diff", "pack-hash", "pack-release-verify",
    "pack-verify", "plan-explain", "plan-solve", "portable-exit", "preset-list",
    "project-validate", "order-check", "order-list", "order-new", "order-edit", "order-release", "order-revise", "order-close", "order-archive", "order-record-run",
    "prompt-compile", "protocol-render", "protocol-validate",
    "report-a11y", "report-fidelity", "reuse-impact", "reuse-index",
    "schema-induce", "sdir-diff", "sdir-validate", "export-accessible", "compose-render",
    "source-chain-verify", "source-verify", "spec-validate",
    "template-induce", "trust-root-verify", "validate", "zero-slice",
    "assemble-dry-run", "order-can-build", "order-from-goal", "order-proposal-edit", "order-proposal-check", "order-from-proposal", "address-parse", "address-resolve", "address-alias-add", "address-index", "recipe-card", "param-validate", "param-table", "param-diff", "dry-run-compare", "assemble-explain", "assemble-explain-check", "assemble-explain-state", "assemble-inspect", "module-recall", "plan-replace", "edit-append", "edit-replay", "pack-resolve", "pack-lock-verify", "capability-list", "capability-registry", "capability-get", "cap-check",
    "sync-status", "sync-export", "sync-merge", "sync-apply",
    "repro-verify",
    "run-lock-build", "run-lock-verify", "run-lock-upgrades", "run-lock-apply-upgrades",
    # V6-18 做法升级与迁移（纯读：diff/升级候选/预览/记录列表/展示/复核；写面见 WRITE_OPS）
    "recipe-diff", "recipe-upgrades", "recipe-migration-preview", "recipe-migration-list", "recipe-migration-show", "recipe-migration-verify",
    # V6-19 引用影响面（谁在用）：只读查询/复核/定位；保存报告是显式写 op（见 WRITE_OPS）
    "reference-impact", "reference-impact-verify", "reference-impact-locate",
    # V6-20 离线包源：只读源视图/已装列表/详情/验签/审计；写面 install/upgrade/uninstall 见 WRITE_OPS
    "package-source-list", "package-source-show", "package-installed-list",
    "package-installed-show", "package-verify", "package-audit-list",
    # V6-21 对象类型可视化建模器：只读（类型/实例列表/详情/校验/搜索/重验/导出核验）；写面见 WRITE_OPS
    "object-type-list", "object-type-show", "object-type-validate",
    "object-instance-list", "object-instance-show", "object-instance-validate",
    "object-instance-search", "object-instance-revalidate", "object-export-verify",
    # V6-22 数据槽位（Dataset Slot）：契约/数据校验/清单/绑定解析/换数据预览/重装配/产物查询（只读）；写面见 WRITE_OPS
    "dataset-contract-validate", "dataset-contract-list", "dataset-contract-show",
    "dataset-validate", "dataset-show", "dataset-list", "dataset-verify",
    "dataset-slot-list", "dataset-slot-show", "dataset-binding-validate", "dataset-binding-list", "dataset-binding-show",
    "dataset-swap-preview", "dataset-reassemble", "dataset-manifest", "dataset-order-view", "dataset-output-show",
    # V6-23 可复算数字（nf-computed-number/1）：校验/求值/展示/列表/回溯（只读）；写面见 WRITE_OPS
    "number-validate", "number-eval", "number-show", "number-list", "number-trace",
    # V6-24 数据陈旧标记（nf-data-stale/1）：只读 check/preflight/show；写面 recompute/ignore 见 WRITE_OPS
    "stale-check", "stale-preflight", "stale-show",
    # V6-26 要点单元（nf-point-unit/1）：只读 list/show/usage/view-show；写面 point-create/edit/view-create/render 见 WRITE_OPS
    "point-list", "point-show", "point-usage", "point-view-show",
    # V6-25 长度预算槽位（nf-length-budget/1 + nf-length-check/1）：只读 build/check/verify；写面 save/set 见 WRITE_OPS
    "length-budget-build", "length-check", "length-verify",
    # V6-27 量纲与数值格式：只读 validate/parse/locales/units/date；render 可带 out_dir 落盘 → 归 WRITE_OPS（consent）
    "quantity-validate", "quantity-parse", "quantity-locales", "quantity-units", "quantity-date",
    # V6-28 数据输入映射表：只读 validate/list/show/preview/order-view；写面 save/apply/archive 见 WRITE_OPS
    "mapping-validate", "mapping-list", "mapping-show", "mapping-preview", "mapping-order-view",
    "form-list", "form-show", "form-validate", "form-check",
    # V6-34 形态模板与样例（nf-form-template/1 · nf-form-sample/1）：只读 template list/show/validate、sample list/show/validate/verify；写面见 WRITE_OPS
    "form-template-list", "form-template-show", "form-template-validate",
    "form-sample-list", "form-sample-show", "form-sample-validate", "form-sample-verify",
    # V6-36 按形态起步（nf-start-state/1）：只读 options/show/resume(=show)；写面 new/choose/back/start 见 WRITE_OPS
    "start-options", "start-show",
    # V6-37 形态专用预览（nf-form-preview/1）：4 op 全只读（build/show/verify/source；export parity 只在系统临时目录，结束清理）；写面无新增。
    "preview-build", "preview-show", "preview-verify", "preview-source",
    # V6-38 输入指纹锁（nf-input-fingerprint-lock/1）：只读 build/show/verify/diff；写面 save 见 WRITE_OPS。
    "input-lock-build", "input-lock-show", "input-lock-verify", "input-lock-diff",
    # V6-39 重建验证（nf-rebuild-report/1）：只读 verify/show/verify-report/list（隔离临时目录重建结束清理，不写 root）；写面 save 见 WRITE_OPS。
    "rebuild-verify", "rebuild-report-show", "rebuild-report-verify", "rebuild-report-list",
    # V6-40 输入→产物影响面（nf-change-impact/1）：只读预演/报告 show/verify/list（analyze 只扫 root 不写字节；给 root 的 verify 只重扫证据快照）；写面 save/apply 见 WRITE_OPS。
    "impact-analyze", "impact-report-show", "impact-report-verify", "impact-report-list",
    # V6-41 环境指纹（nf-environment-fingerprint/1）：只读 capture/diff/show/list/rebuild（rebuild 基于 V6-39 隔离重建，只在系统临时目录，结束清理，不写 root）；写面 save 见 WRITE_OPS。
    "environment-capture", "environment-diff", "environment-show", "environment-list", "environment-rebuild",
    # V6-44 可变项声明（nf-runtime-variables/1）：只读 resolve/show/list/usage/audit/diff；写面 freeze/refresh 见 WRITE_OPS。
    "var-resolve", "var-show", "var-list", "var-usage", "var-audit", "var-diff",
    # V6-45 槽位任务合同（nf-slot-task/1）：只读 7（slots/validate/show/list/submit/verify/chain 不写 root）；写面 create/accept 见 WRITE_OPS。
    "slot-task-slots", "slot-task-validate", "slot-task-show", "slot-task-list", "slot-task-submit", "slot-task-verify", "slot-task-chain",
    # V6-46 候选区与真源隔离（nf-candidate-batch/1）：只读 4（show/list/diff/verify 零写 root）；写面 submit/accept/reject/revise/discard 见 WRITE_OPS。
    "candidate-show", "candidate-list", "candidate-diff", "candidate-verify",
    # V6-47 AI 动作 = 类型化操作（nf-ai-action/1 · nf-action-journal/1 · nf-ai-doc/1）：只读 6（kinds/show/journal/sessions/replay/verify 零写 root）；写 6（preview 只写 journal 不写 target；apply/undo/redo/session-undo 写 journal+target；reject 只写 journal）见 WRITE_OPS。
    "action-kinds", "action-show", "action-journal", "action-sessions", "action-replay", "action-verify",
    # V6-48 上下文装配单（nf-context-manifest/1 · nf-context-list/1 · nf-context-verify/1）：只读 3（show/list/verify 零写 root）；写 1（assemble 保存 <root>/context-manifests/<call_id>.json）见 WRITE_OPS。
    "context-show", "context-list", "context-verify",
    # V6-49 约束包（nf-constraint-pack/1 等）：只读 4（pack-show/pack-list/pack-validate/eval 零写 root）；写 2（constraint-pack-save 保存 constraint-packs/<id>/<version>.json；constraint-attach 写新 task 版本或 recipe）见 WRITE_OPS。
    "constraint-pack-show", "constraint-pack-list", "constraint-pack-validate", "constraint-eval",
    # V6-50 供应商能力卡 / 模型无关路由：只读 7（provider-card-show/list/validate、route-plan/show/list/verify 零写 root）；写 3（provider-card-save 存 provider-cards/<id>.json；route-save 存 route-plans/<id>.json；provider-needs-attach 写新 task 版本或 recipe.provider_needs）见 WRITE_OPS。
    "provider-card-show", "provider-card-list", "provider-card-validate", "route-plan", "route-show", "route-list", "route-verify",
    # V6-51 本地模型接入：只读 6（local-provider-show/list、local-model-check/show/list/verify 零写 root；check 只跑本地命令 --version 或连 localhost Ollama，无外部网络）；写 2（local-provider-save 存 local-providers/<id>.json；local-model-run 写 local-runs/<run_id>.json）见 WRITE_OPS。
    "local-provider-show", "local-provider-list", "local-model-check", "local-model-show", "local-model-list", "local-model-verify",
    # V6-52 AI 运行史料只读 3：ai-ledger-history/trace/verify 零写 root（先复核账本）；写 2（ai-ledger-append 写 <root>/ai-ledger/ledger.json；ai-ledger-export 写显式 out + .manifest.json）见 WRITE_OPS。
    "ai-ledger-history", "ai-ledger-trace", "ai-ledger-verify",
    # V6-53 CCOS 离线任务包：只读 7（task-package-inspect/verify/list、task-package-run-result、task-package-result-show/verify/list 零写 root）；写 3（task-package-export 写 zip；task-package-import-result 存 task-results/<id>.json；task-package-confirm 写 task-confirmations/<id>.json + 结果 confirmed）见 WRITE_OPS。
    "task-package-inspect", "task-package-verify", "task-package-list", "task-package-run-result", "task-package-result-show", "task-package-result-verify", "task-package-result-list",
    # V6-58 统一任务中心（nf-task-center/1）：只读 4（show/list/logs/verify 零写 root）；写面 submit/run/cancel/retry 见 WRITE_OPS。
    "task-center-show", "task-center-list", "task-center-logs", "task-center-verify",
    # V6-60 我的动作（nf-my-action/1）：只读 2（list/show 零写 root）；写面 save/update/run 见 WRITE_OPS。
    "my-action-list", "my-action-show",
    # V6-61 锁定槽位/保护对象（nf-protection-lock/1）：只读 4（list/show/digest/check-change 零写 root）；写面 create/release 见 WRITE_OPS。
    "protection-lock-list", "protection-lock-show", "protection-lock-digest", "protection-lock-check-change",
    # V6-59 工作区可携带包（nf-workspace-bundle/1）：只读 3（show/verify/list 零写 root）；写面 export/import 见 WRITE_OPS。
    "workspace-bundle-show", "workspace-bundle-verify", "workspace-bundle-list",
    # V6-62 装配视图（nf-assembly-view/1）：只读 3（show/select/actions 零写 root）；写面 submit-task/execute 见 WRITE_OPS。
    "assembly-view-show", "assembly-view-select", "assembly-view-actions",
    # V6-54 最小读集路由（nf-reading-set/1）：只读 6（build/show/verify/list/gate/cites 零写 root）；写面 save/attach 见 WRITE_OPS。
    "reading-set-build", "reading-set-show", "reading-set-verify", "reading-set-list", "reading-set-gate", "reading-set-cites",
    # V6-55 证据缺口提示（nf-evidence-gap-report/1）：只读 3（audit/show/list 零写 root；audit 确定性报告）；写面 evidence-gap-link 见 WRITE_OPS。
    "evidence-gap-audit", "evidence-gap-show", "evidence-gap-list",
    # V6-56 人工确认点（恒真）：只读 4（human-gate 恒真门 / show / verify / list 零写 root）；写面 confirm / confirm-batch / gate-apply 见 WRITE_OPS。
    "human-gate", "human-confirm-show", "human-confirm-list", "human-confirm-verify",
    # V6-42 样例回归集（nf-regression-suite/1 · nf-regression-report/1）：只读 validate/show/list/run/report show/verify/list/deliverable（run 仅在系统临时目录写并清理；写 root 只走显式 save 写面）
    "regression-suite-validate", "regression-suite-show", "regression-suite-list", "regression-run",
    "regression-report-show", "regression-report-verify", "regression-report-list", "regression-deliverable",
    # V6-43 产物 diff（nf-assembly-diff/1）：只读 build/show/verify/list/source/acceptance-list/acceptance-show（build/show/verify 不写 root；写 root 只走显式 diff-save/diff-accept 与交付指针）
    "diff-build", "diff-show", "diff-verify", "diff-list", "diff-source",
    "diff-acceptance-list", "diff-acceptance-show",
    # V6-30 同源多形投影（nf-projection-graph/1 · nf-projection-impact/1）：只读 validate/show/list/history/impact；写面见 WRITE_OPS
    "projection-validate", "projection-show", "projection-list", "projection-history", "projection-impact",
    # V6-35 形态投影声明（nf-projection-spec/1）：只读 validate/show/list/preview；写面见 WRITE_OPS
    "projection-spec-validate", "projection-spec-show", "projection-spec-list", "projection-spec-preview",
    # V6-31 长文→图文卡片（nf-card-rule/1 · nf-card-deck/1 · nf-card-diff/1）：只读 rule-list/rule-show/rule-validate/validate/show/list/history/diff；写面见 WRITE_OPS
    "card-rule-list", "card-rule-show", "card-rule-validate", "card-validate", "card-show", "card-list", "card-history", "card-diff",
    # V6-32 长文→问答（nf-qa-rule/1 · nf-qa-set/1 · nf-qa-source-map/1）：只读 rule-list/rule-show/rule-validate/validate/show/list/history/source-map；写面见 WRITE_OPS
    "qa-rule-list", "qa-rule-show", "qa-rule-validate", "qa-validate", "qa-show", "qa-list", "qa-history", "qa-source-map",
    # V6-33 形态间一致性检查（nf-consistency-policy/1 · nf-consistency-report/1）：只读 policy list/show/validate、check、report list/show/verify；写面见 WRITE_OPS
    "consistency-policy-list", "consistency-policy-show", "consistency-policy-validate", "consistency-check",
    "consistency-report-list", "consistency-report-show", "consistency-report-verify",
    "recording-show", "recording-check", "recording-replay",
    "reflow-start", "reflow-select", "reflow-decide", "reflow-check", "reflow-show",
    "induction-start", "induction-decide", "induction-check", "induction-show",
    # IADE 工作台只读面（app/core/src/ops/mod.rs 的 iade-*；逐条读过实现不落盘）
    "iade-annotations", "iade-asset-verify", "iade-catalog-verify", "iade-claim-list",
    "iade-list", "iade-open", "iade-receipt-verify", "iade-search", "iade-stats",
    "agent-policy-resolve",
    # 图投影（别名对同一实现；只读，不落盘）
    "iade-workbench-graph", "workbench-graph",
})

#: 落盘 / 生成件 / 改状态：调用即可能写文件（含 out_dir、append、apply、import 一族）。
WRITE_OPS = frozenset({
    "assemble", "assemble-run", "assemble-resume", "assemble-rollback", "audit-append", "block-incremental", "build-incremental", "build-journal",
    "build-run", "ccos-build-task", "ccos-import-result", "claim-add",
    "compose-run", "evidence-create", "evidence-freeze",
    "evidence-keygen", "evidence-pack", "export",
    "extension-apply", "import", "layout-import", "migrate-apply",
    "overlay-apply", "pack-merge", "pack-release-create", "pack-release-freeze", "export-preset",
    "pack-update", "portable-export", "portable-import", "preset-apply", "export-profile",
    "sdir-export", "sdir-fuse", "sdir-import", "sdir-load", "sdir-merge",
    "sdir-repair", "source-add", "source-chain-build", "template-migrate",
    "trust-root-add", "trust-root-revoke", "trust-root-rotate",
    # IADE 工作台写面（落 SQLite/CAS、导出/同步/修复；按 fail-closed 归写面）
    "iade-annotate", "iade-asset-create", "iade-backup", "iade-catalog-export",
    "iade-ccos-import-result", "iade-ccos-task", "iade-claim-create", "iade-claim-update",
    "iade-delete-annotation", "iade-delete-document", "iade-export-annotations",
    "iade-import-file", "iade-import-folder", "iade-import-text", "iade-receipt-create",
    "iade-repair", "iade-restore", "iade-review-annotation", "iade-sync-export",
    "iade-sync-import", "iade-update-annotation", "iade-update-block", "iade-rename-document",
    "agent-report-v2", "workbench-assemble-v2",
    "repro-export", "repro-import", "repro-rebuild",
    # V6-16 运行锁：显式换锁是唯一改 head 的写 op（fs_write + capability edit + consent）
    "run-lock-change",
    # V6-18 做法升级与迁移：显式 confirm+reason 的 migrate/stay/rollback（fs_write + capability edit + consent；旧单/旧 recipe 不原地改）
    "recipe-migration-migrate", "recipe-migration-stay", "recipe-migration-rollback",
    # V6-19 引用影响面：保存报告写 root/reference-reports/<ref_id>.json（fs_write + edit + consent；--confirm）
    "reference-impact-save",
    # V6-20 离线包源：显式 --confirm 安装/升级/卸载本地包库（fs_write + edit + consent；旧单/旧锁不变）
    "package-install", "package-upgrade", "package-uninstall",
    # V6-21 对象类型建模器：显式 confirm 的类型注册/实例保存/导出/删除（fs_write + capability edit + consent）
    "object-type-register", "object-instance-save", "object-instance-export", "object-instance-delete",
    # V6-22 数据槽位：显式 confirm 的契约注册/数据集导入/槽位/绑定/换数据/产物保存（fs_write + capability edit + consent）
    "dataset-contract-register", "dataset-import", "dataset-slot-save", "dataset-binding-save", "dataset-swap", "dataset-output-save",
    # V6-23 可复算数字：显式 confirm 的节点保存/三格式渲染（fs_write + capability edit + consent）
    "number-save", "number-render",
    # V6-24 数据陈旧标记：显式 confirm 的只重算 stale 受影响项 / 记录 ignore ack（fs_write + capability edit + consent）
    "stale-recompute", "stale-ignore",
    # V6-26 要点单元：显式 confirm 的要点创建/编辑/三形态绑定/重渲染（fs_write + capability edit + consent）
    "point-create", "point-edit", "point-view-create", "point-render",
    # V6-25 长度预算槽位：显式 confirm 的预算保存 / 改 spec 的 slot.budget（fs_write + capability edit + consent）
    "length-budget-save", "length-spec-budget-set",
    # V6-27 量纲与数值格式：render 可 --out --confirm 落盘六 target+manifest（内存模式不传 out_dir 不写盘；按 fail-closed 归写面）
    "quantity-render",
    # V6-28 输入映射：save/apply/archive 必须 confirm（fs_write + capability edit + consent；旧单/旧 dataset 不变）
    "mapping-save", "mapping-apply", "mapping-archive",
    "reflow-apply",
    "induction-apply",
    # V6-13 录制为做法：start/step/stop/cancel/decide/recompile/save 是 fs_write（写 <root>/recordings 与 save 入库）；
    # show/check/replay 是 above READ_OPS 的纯只读 op。
    "recording-start", "recording-step", "recording-stop", "recording-cancel", "recording-decide",
    "recording-recompile", "recording-save",
    # V6-30 同源多形投影：显式 confirm 的 create/reproject/tweak/reset（fs_write + capability edit + consent；旧 projection 快照保留）
    "projection-create", "projection-reproject", "projection-tweak", "projection-reset",
    # V6-35 形态投影声明：显式 confirm 的 apply（fs_write + capability edit + consent；经 V6-30 projection-create 生成 graph）
    "projection-spec-apply",
    # V6-31 长文→图文卡片：显式 confirm 的 rule-save/project/reproject/tweak/reset（fs_write + capability edit + consent；旧 deck 快照保留）
    "card-rule-save", "card-project", "card-reproject", "card-tweak", "card-reset",
    # V6-32 长文→问答：显式 confirm 的 rule-save/generate/confirm/edit/delete/reproject（fs_write + capability edit + consent；旧 set 快照保留）
    "qa-rule-save", "qa-generate", "qa-confirm", "qa-edit", "qa-delete", "qa-reproject",
    # V6-33 形态间一致性检查：显式 confirm 的 policy-save / report-save（fs_write + capability edit + consent；旧 report 不覆盖）
    "consistency-policy-save", "consistency-report-save",
    # V6-34 形态模板与样例：显式 confirm 的模板起手/样例打开/样例导出（fs_write + capability edit + consent）
    "form-template-start", "form-sample-open", "form-sample-export",
    # V6-36 按形态起步：显式 confirm 的 state new/choose/back 与 start 建单/开样例单（fs_write + capability edit + consent）
    "start-new", "start-choose", "start-back", "start-start",
    # V6-38 输入指纹锁：显式 confirm+reason 保存输入锁到 root/input-locks（fs_write + capability edit + consent）
    "input-lock-save",
    # V6-39 重建验证：显式 confirm+reason 保存报告到 root/rebuild-reports/<id>.json（fs_write + capability edit + consent；旧报告不覆盖）
    "rebuild-report-save",
    # V6-40 影响面写面：save 存报告到 root/impact-reports/；apply 只执行报告 rebuild_plan 的 auto reproject（confirm+reason；失败回滚）
    "impact-report-save", "impact-apply",
    # V6-41 环境指纹保存：显式 confirm+reason 存 root/environment-snapshots/<env_id>.json（fs_write + capability edit + consent；同摘要幂等，不覆盖异内容）
    "environment-save",
    # V6-44 可变项声明：显式 confirm+reason 冻结/刷新 <root>/runtime-variables/{active,declaration,<rv_id>}.json（fs_write + capability edit + consent）
    "var-freeze", "var-refresh",
    # V6-45 槽位任务合同写面：create 存 <root>/slot-tasks/<task_id>.json；accept 仅在全过时写 submission+acceptance（fs_write + capability edit + consent）
    "slot-task-create", "slot-task-accept",
    # V6-46 候选区写面：submit 只写 <root>/candidates/batches/<batch_id>.json（不改 target）；accept 写 candidates/acceptances + 应用 accepted output.text 到 target；reject/revise/discard 只改候选区（fs_write + capability edit + consent）
    "candidate-submit", "candidate-accept", "candidate-reject", "candidate-revise", "candidate-discard",
    # V6-47 AI 动作写面（fs_write + capability edit + consent）：preview 只写 <root>/agent-sessions/<sid>/journal.json 的 preview 事件（不改 target）；apply/undo/redo/session-undo 写 journal + 原子写 target；reject 只追加 reject 事件
    "action-preview", "action-apply", "action-undo", "action-redo", "action-reject", "action-session-undo",
    # V6-48 上下文装配单写面：context-assemble 原子写 <root>/context-manifests/<call_id>.json（同 call_id 同 context_digest 幂等；不同内容 NF-CTX-005 冲突零写；fs_write + capability edit + consent）
    "context-assemble",
    # V6-49 约束包写面：constraint-pack-save 原子写 <root>/constraint-packs/<id>/<version>.json（同 id+version 同 digest 幂等，不同→NF-CPT-005 零写）；constraint-attach 写新 task 版本（slot-tasks/）或写回 recipe（recipe_path）；均 fs_write + capability edit + consent
    "constraint-pack-save", "constraint-attach",
    # V6-50 能力卡/路由写面：provider-card-save 原子写 <root>/provider-cards/<id>.json；route-save 原子写 <root>/route-plans/<id>.json；provider-needs-attach 写新 task 版本（slot-tasks/）或写回 recipe.provider_needs；均 fs_write + capability edit + consent
    "provider-card-save", "route-save", "provider-needs-attach",
    # V6-51 本地模型接入写面：local-provider-save 原子写 <root>/local-providers/<id>.json（config_digest 可复算）；local-model-run 仅在校验全过后写 <root>/local-runs/<run_id>.json；均 fs_write + capability edit + consent
    "local-provider-save", "local-model-run",
    # V6-52 AI 运行史料写面：ai-ledger-append 原子追加 <root>/ai-ledger/ledger.json（复核来源+对象实际摘要；同来源幂等）；ai-ledger-export 原子写 out 与 out.manifest.json（不改原对象、out 不落制品目录）；均 fs_write + capability edit + consent + confirm + reason
    "ai-ledger-append", "ai-ledger-export",
    # V6-53 CCOS 离线任务包写面：task-package-export 原子写确定性 zip（默认 <root>/task-packages/<id>.zip；同 sha 幂等/异 sha 拒覆盖）；task-package-import-result 校验全过后写 <root>/task-results/<id>.json（status=pending_confirmation，不自动确认）；task-package-confirm 独立显式人工确认（写 task-confirmations/<id>.json + 结果 confirmed，需人 by）；均 fs_write + capability edit + consent + confirm + reason
    "task-package-export", "task-package-import-result", "task-package-confirm",
    # V6-54 最小读集路由写面：reading-set-save 保存 <root>/reading-sets/<id>.json（不可变，同摘要幂等）；reading-set-attach 写 <root>/reading-set-attachments/<task_id>.json（任务→读集指针，换读集需再次 confirm+reason）；均 fs_write + capability edit + consent + confirm + reason
    "reading-set-save", "reading-set-attach",
    # V6-55 证据缺口提示写面：evidence-gap-link 把 gap 显式绑定真实 verified claim（实链校验）后写 <root>/evidence-gap-links/<kind>-<id>-<digest16>.json 并重检；fs_write + capability edit + consent + confirm + reason
    "evidence-gap-link",
    # V6-58 统一任务中心写面：submit/run/cancel/retry 写 <root>/task-center/**（tasks/events/artifacts/control）；fs_write + capability edit + consent + confirm + reason
    "task-center-submit", "task-center-run", "task-center-cancel", "task-center-retry",
    # V6-59 工作区可携带包写面：export 写 <root>/workspace-bundles/<bundle_id>.zip；import 恢复 root_path 文件并写 workspace-bundles/**；fs_write + capability edit + consent + confirm + reason
    "workspace-bundle-export", "workspace-bundle-import",
    # V6-62 装配视图写面：submit-task（V6-58 task-center + 回链）/ execute（V6-56 human-gate-apply）。
    "assembly-view-submit-task", "assembly-view-execute",
    # V6-60 我的动作写面：save/update 写 <root>/my-actions/actions/** + versions/**；run 逐步经同一 op 分派落 runs/<run_id>.json（每步写门在 core 内再判 approve_steps+grant+confirm/reason；外层 fs_write + run 能力 + consent）
    "my-action-save", "my-action-update", "my-action-run",
    # V6-61 保护锁写面：create/release 写 <root>/protection-locks/<id>.json（create 亦可由只读 digest 取摘要）；fs_write + capability edit + consent + confirm + reason + 具名人类 by。
    "protection-lock-create", "protection-lock-release",
    # V6-56 人工确认点写面：human-confirm 写单条 nf-human-confirmation/1；human-confirm-batch 显式列全每项写确认+批次；human-gate-apply 仅门 allow 写受保护动作回执；均 fs_write + capability edit + consent + confirm + reason
    "human-confirm", "human-confirm-batch", "human-gate-apply",
    # V6-42 样例回归集写面：save 显式 confirm+reason 存 root/regression-suites/<id>.json 与 root/regression-reports/<rr_id>.json（同摘要幂等、不覆盖异内容）
    "regression-suite-save", "regression-report-save",
    # V6-43 产物 diff 写面：diff-save 存 root/assembly-diffs/<ad_id>.json；diff-accept 显式 --side + --confirm 写 root/delivery-acceptances/<ac_id>.json + current.json 指针
    "diff-save", "diff-accept",
})

#: V6-14 组合工作台（combo-workbench-*）是 Python 面 op（desktop/src/core/combo_workbench.py），
#: 不经 Rust dispatch 但走同一 registry / MCP / capability / consent 面：在这里登记副作用，
#: 由 app/mcp-capability-tools.json 与 scripts/nf_capabilities.py 生成同一份能力契约。
PY_OPS = {
    "combo-workbench-catalog": "none",
    "combo-workbench-list": "none",
    "combo-workbench-show": "none",
    "combo-workbench-solve": "none",
    "combo-workbench-materialize-preview": "none",
    "combo-workbench-save": "fs_write",
    "combo-workbench-materialize": "fs_write",
    "combo-workbench-create-order": "fs_write",
    # V6-15 组合相容性报告（desktop/src/core/combo_compat.py；只读生成/list/show，写 save/ack）。
    "combo-workbench-compat": "none",
    "combo-workbench-compat-list": "none",
    "combo-workbench-compat-show": "none",
    "combo-workbench-compat-save": "fs_write",
    "combo-workbench-compat-ack": "fs_write",
    # V6-17 域包制作向导（desktop/src/core/domain_pack_wizard.py；只读 templates/list/show/check，
    # 写 new/copy/edit/validate/install——写经 registry capability + consent）。
    "domain-pack-templates": "none",
    "domain-pack-list": "none",
    "domain-pack-show": "none",
    "domain-pack-check": "none",
    "domain-pack-new": "fs_write",
    "domain-pack-copy": "fs_write",
    "domain-pack-edit": "fs_write",
    "domain-pack-validate": "fs_write",
    "domain-pack-install": "fs_write",
    # Phase1 V7 只读垂直切片（desktop/src/core/v7_readonly_ops.py；直调既有 nf_app 读函数，
    # 全部 side_effect=none，不写盘）。
    "production-template-list": "none",
    "production-series-list": "none",
    "order-batch-list": "none",
    "order-branch-list": "none",
    "delivery-receipt-list": "none",
    "delivery-spec-list": "none",
    "plugin-debug-capabilities": "none",
    "plugin-debug-sessions": "none",
    # Phase1 第二批：20 个 V7 只读 root-only 列表 op（desktop/src/core/v7_readonly_ops.py::_ROOT_LIST_OPS）。
    "multiform-export-list": "none",
    "failure-diagnose-list": "none",
    "human-log-list": "none",
    "verify-only-list": "none",
    "build-receipt-list": "none",
    "saved-view-list": "none",
    "task-thread-list": "none",
    "undo-tree-list": "none",
    "workspace-layout-list": "none",
    "source-coloring-list": "none",
    "context-budget-list": "none",
    "handoff-list": "none",
    "permission-list": "none",
    "provider-trial-list": "none",
    "clarification-box-list": "none",
    "ai-task-board-list": "none",
    "assembly-report-list": "none",
    "preservation-archive-list": "none",
    "release-note-list": "none",
    "evidence-snapshot-list": "none",
    "recipe-pack-list": "none",
    "review-pack-list": "none",
    "style-pack-list": "none",
    "data-source-list": "none",
    "slot-candidates-list": "none",
    "version-matrix-list": "none",
    "fact-conflict-list": "none",
    "recipe-composition-list": "none",
    "recipe-variant-list": "none",
    "conditional-route-list": "none",
    "repair-list": "none",
    "recipe-change-impact-list": "none",
    "run-replay-list": "none",
    "recipe-standoff-list": "none",
    "param-snippet-list": "none",
    "shared-block-list": "none",
    "content-branch-list": "none",
    "outline-list": "none",
    "duplicate-list": "none",
    "order-merge-list": "none",
    "order-freeze-list": "none",
    "watch-list": "none",
    "i18n-list": "none",
    "change-set-list": "none",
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
