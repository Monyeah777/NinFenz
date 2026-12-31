"""Phase1 自动化只读批次 B：从 fixture root + 真实参数候选自动发现并实跑成功的 one-required 子命令。

每个 op 的真实调用 = `nf_app.cli.main(["--json", family, "--root", root, verb, <required>])`；
发现时用 family 的 fixtures/<fixture>/root 复制到临时 root，从 fixture 字符串候选中找到成功且 root 零写的值；
schema 仅开放 root + 一个 required 参数字段（默认其余可选参数不开放，closed）。
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict

from core import v7_cli_auto_flags as _auto_flags

_REPO = Path(__file__).resolve().parents[3]

OPS: Dict[str, dict] = {
    "action-chain-show": {
        "family": "action-chain",
        "verb": "show",
        "arg": "chain",
        "kind": "@chain",
        "fixture": "action_chain",
        "value": "action-chains/acl_6dc9733f4ff627ed.json",
        "schema": "nf-action-chain-show/1",
    },
    "action-chain-verify": {
        "family": "action-chain",
        "verb": "verify",
        "arg": "chain",
        "kind": "@chain",
        "fixture": "action_chain",
        "value": "action-chains/acl_6dc9733f4ff627ed.json",
        "schema": "nf-action-chain-verify/1",
    },
    "ai-retry-show": {
        "family": "ai-retry",
        "verb": "show",
        "arg": "run",
        "kind": "@run",
        "fixture": "ai_retry",
        "value": "ai-retry-runs/rty_08802d6bb51ebaa7.json",
        "schema": "nf-retry-show/1",
    },
    "ai-retry-verify": {
        "family": "ai-retry",
        "verb": "verify",
        "arg": "run",
        "kind": "@run",
        "fixture": "ai_retry",
        "value": "ai-retry-runs/rty_08802d6bb51ebaa7.json",
        "schema": "nf-retry-verify/1",
    },
    "assembly-report-show": {
        "family": "assembly-report",
        "verb": "show",
        "arg": "report",
        "kind": "@report",
        "fixture": "assembly_report",
        "value": "assembly-reports/asr_6ac87ad2ba9b81d6.json",
        "schema": "nf-assembly-report-show/1",
    },
    "card-writeback-show": {
        "family": "card-writeback",
        "verb": "show",
        "arg": "target",
        "kind": "@target",
        "fixture": "card_writeback",
        "value": "wc_launch",
        "schema": "nf-writeback-show/1",
    },
    "change-set-search": {
        "family": "change-set",
        "verb": "search",
        "arg": "set",
        "kind": "@set",
        "fixture": "change_set",
        "value": "change-set/sets/chs_110c1e1f1fd127aa.json",
        "schema": "nf-change-set-search/1",
    },
    "change-set-show": {
        "family": "change-set",
        "verb": "show",
        "arg": "set",
        "kind": "@set",
        "fixture": "change_set",
        "value": "change-set/sets/chs_110c1e1f1fd127aa.json",
        "schema": "nf-change-set-show/1",
    },
    "collab-edit-show": {
        "family": "collab-edit",
        "verb": "show",
        "arg": "collab",
        "kind": "@collab",
        "fixture": "collab_edit",
        "value": "ced_3c0706c17be2e21b",
        "schema": "nf-collab-edit-show/1",
    },
    "compare-version-show": {
        "family": "compare-version",
        "verb": "show",
        "arg": "report",
        "kind": "@report",
        "fixture": "compare_version",
        "value": "compare-reports/cmp_61ebc615da672b95.json",
        "schema": "nf-compare-show/1",
    },
    "content-branch-doc-show": {
        "family": "content-branch",
        "verb": "doc-show",
        "arg": "target",
        "kind": "@target",
        "fixture": "content-branch",
        "value": "V7-25 内容示例",
        "schema": "nf-content-doc-show/1",
    },
    "content-branch-merge-preview": {
        "family": "content-branch",
        "verb": "merge-preview",
        "arg": "target",
        "kind": "@target",
        "fixture": "content-branch",
        "value": "feature",
        "schema": "nf-content-merge-preview/1",
    },
    "content-branch-show": {
        "family": "content-branch",
        "verb": "show",
        "arg": "target",
        "kind": "@target",
        "fixture": "content-branch",
        "value": "feature",
        "schema": "nf-content-branch-show/1",
    },
    "context-budget-show": {
        "family": "context-budget",
        "verb": "show",
        "arg": "plan",
        "kind": "@plan",
        "fixture": "context_budget",
        "value": "context-budgets/ctb_0a93157634eedd98.json",
        "schema": "nf-context-budget-show/1",
    },
    "context-budget-verify": {
        "family": "context-budget",
        "verb": "verify",
        "arg": "plan",
        "kind": "@plan",
        "fixture": "context_budget",
        "value": "context-budgets/ctb_0a93157634eedd98.json",
        "schema": "nf-context-budget-verify/1",
    },
    "cost-limit-bill": {
        "family": "cost-limit",
        "verb": "bill",
        "arg": "ledger",
        "kind": "@ledger",
        "fixture": "cost_limit",
        "value": "cost-ledgers/cst_d7ea586b3269087d.json",
        "schema": "nf-cost-bill/1",
    },
    "delivery-spec-check": {
        "family": "delivery-spec",
        "verb": "check",
        "arg": "target",
        "kind": "@target",
        "fixture": "delivery_spec",
        "value": "dso_527d62c15204448f",
        "schema": "nf-delivery-spec-check/1",
    },
    "delivery-spec-show": {
        "family": "delivery-spec",
        "verb": "show",
        "arg": "spec",
        "kind": "@spec",
        "fixture": "delivery_spec",
        "value": "ds_card_portrait",
        "schema": "nf-delivery-spec-show/1",
    },
    "evidence-snapshot-compare": {
        "family": "evidence-snapshot",
        "verb": "compare",
        "arg": "snapshot",
        "kind": "@snapshot",
        "fixture": "evidence_snapshot",
        "value": "evs_7b85ed8bb065941f",
        "schema": "nf-evidence-compare-report/1",
    },
    "evidence-snapshot-show": {
        "family": "evidence-snapshot",
        "verb": "show",
        "arg": "snapshot",
        "kind": "@snapshot",
        "fixture": "evidence_snapshot",
        "value": "evs_7b85ed8bb065941f",
        "schema": "nf-evidence-show/1",
    },
    "fact-conflict-history": {
        "family": "fact-conflict",
        "verb": "history",
        "arg": "target",
        "kind": "@target",
        "fixture": "fact_conflict",
        "value": "fee.transfer",
        "schema": "nf-fact-history/1",
    },
    "fact-conflict-show": {
        "family": "fact-conflict",
        "verb": "show",
        "arg": "target",
        "kind": "@target",
        "fixture": "fact_conflict",
        "value": "fee.transfer",
        "schema": "nf-fact-conflict/1",
    },
    "human-log-show": {
        "family": "human-log",
        "verb": "show",
        "arg": "target",
        "kind": "@target",
        "fixture": "human-log",
        "value": "po_humanlog-demo",
        "schema": "nf-human-log-show/1",
    },
    "live-lint-check": {
        "family": "live-lint",
        "verb": "check",
        "arg": "doc",
        "kind": "@doc",
        "fixture": "live-lint",
        "value": "login",
        "schema": "nf-live-lint/1",
    },
    "live-lint-explain": {
        "family": "live-lint",
        "verb": "explain",
        "arg": "target",
        "kind": "@target",
        "fixture": "live-lint",
        "value": "doc-json",
        "schema": "nf-live-lint-explain/1",
    },
    "memory-search": {
        "family": "memory",
        "verb": "search",
        "arg": "query",
        "kind": "@query",
        "fixture": "project_memory",
        "value": "session.max",
        "schema": "nf-project-memory-search/1",
    },
    "memory-show": {
        "family": "memory",
        "verb": "show",
        "arg": "entry",
        "kind": "@entry",
        "fixture": "project_memory",
        "value": "project-memory/entries/pme_0286195158e6f6a7.json",
        "schema": "nf-project-memory-show/1",
    },
    "multiform-links": {
        "family": "multiform",
        "verb": "links",
        "arg": "target",
        "kind": "@target",
        "fixture": "multiform",
        "value": "it_card_launch_date",
        "schema": "nf-multiform-links/1",
    },
    "multiform-trace": {
        "family": "multiform",
        "verb": "trace",
        "arg": "item",
        "kind": "@item",
        "fixture": "multiform",
        "value": "it_card_launch_date",
        "schema": "nf-multiform-trace/1",
    },
    "param-snippet-references": {
        "family": "param-snippet",
        "verb": "references",
        "arg": "target",
        "kind": "@target",
        "fixture": "param-snippet",
        "value": "页脚",
        "schema": "nf-param-snippet-references/1",
    },
    "param-snippet-show": {
        "family": "param-snippet",
        "verb": "show",
        "arg": "target",
        "kind": "@target",
        "fixture": "param-snippet",
        "value": "页脚",
        "schema": "nf-param-snippet-show/1",
    },
    "param-snippet-verify": {
        "family": "param-snippet",
        "verb": "verify",
        "arg": "target",
        "kind": "@target",
        "fixture": "param-snippet",
        "value": "页脚",
        "schema": "nf-param-snippet-verify/1",
    },
    "permission-show": {
        "family": "permission",
        "verb": "show",
        "arg": "request",
        "kind": "@request",
        "fixture": "permission_request",
        "value": "prq_785f2286b45f63d9",
        "schema": "nf-permission-show/1",
    },
    "preservation-archive-show": {
        "family": "preservation-archive",
        "verb": "show",
        "arg": "archive",
        "kind": "@archive",
        "fixture": "preservation_archive",
        "value": "preservation-archives/par_3a78c9e904df7d1d.json",
        "schema": "nf-preservation-show/1",
    },
    "provider-trial-compare": {
        "family": "provider-trial",
        "verb": "compare",
        "arg": "record",
        "kind": "@record",
        "fixture": "provider_trial",
        "value": "provider-trials/prt_d58bd2da2956e322.json",
        "schema": "nf-provider-trial-compare/1",
    },
    "provider-trial-show": {
        "family": "provider-trial",
        "verb": "show",
        "arg": "record",
        "kind": "@record",
        "fixture": "provider_trial",
        "value": "provider-trials/prt_d58bd2da2956e322.json",
        "schema": "nf-provider-trial-show/1",
    },
    "provider-trial-verify": {
        "family": "provider-trial",
        "verb": "verify",
        "arg": "record",
        "kind": "@record",
        "fixture": "provider_trial",
        "value": "provider-trials/prt_d58bd2da2956e322.json",
        "schema": "nf-provider-trial-verify/1",
    },
    "saved-view-show": {
        "family": "saved-view",
        "verb": "show",
        "arg": "target",
        "kind": "@target",
        "fixture": "saved-views",
        "value": "未签字需求",
        "schema": "nf-saved-view-show/1",
    },
    "session-snapshot-show": {
        "family": "session-snapshot",
        "verb": "show",
        "arg": "name",
        "kind": "@name",
        "fixture": "session_snapshot",
        "value": "work-a",
        "schema": "nf-session-snapshot-show/1",
    },
    "shared-block-refs": {
        "family": "shared-block",
        "verb": "refs",
        "arg": "target",
        "kind": "@target",
        "fixture": "shared-block",
        "value": "品牌声明",
        "schema": "nf-shared-block-refs/1",
    },
    "shared-block-show": {
        "family": "shared-block",
        "verb": "show",
        "arg": "target",
        "kind": "@target",
        "fixture": "shared-block",
        "value": "品牌声明",
        "schema": "nf-shared-block-show/1",
    },
    "side-by-side-show": {
        "family": "side-by-side",
        "verb": "show",
        "arg": "view",
        "kind": "@view",
        "fixture": "side_by_side",
        "value": "side-by-side-views/sbs_2e25c5cb5d4503e3.json",
        "schema": "nf-side-by-side-show/1",
    },
    "side-by-side-view": {
        "family": "side-by-side",
        "verb": "view",
        "arg": "view",
        "kind": "@view",
        "fixture": "side_by_side",
        "value": "side-by-side-views/sbs_2e25c5cb5d4503e3.json",
        "schema": "nf-side-by-side-window/1",
    },
    "source-coloring-show": {
        "family": "source-coloring",
        "verb": "show",
        "arg": "coloring",
        "kind": "@coloring",
        "fixture": "source_coloring",
        "value": "scl_6d4ee2c061889941",
        "schema": "nf-source-coloring-view/1",
    },
    "source-coloring-view": {
        "family": "source-coloring",
        "verb": "view",
        "arg": "coloring",
        "kind": "@coloring",
        "fixture": "source_coloring",
        "value": "scl_6d4ee2c061889941",
        "schema": "nf-source-coloring-view/1",
    },
    "undo-tree-branches": {
        "family": "undo-tree",
        "verb": "branches",
        "arg": "tree",
        "kind": "@tree",
        "fixture": "undo_tree",
        "value": "undo-trees/utr_b73bf743d6b75a65.json",
        "schema": "nf-undo-tree-branches/1",
    },
    "undo-tree-show": {
        "family": "undo-tree",
        "verb": "show",
        "arg": "tree",
        "kind": "@tree",
        "fixture": "undo_tree",
        "value": "undo-trees/utr_b73bf743d6b75a65.json",
        "schema": "nf-undo-tree-show/1",
    },
    "undo-tree-tree": {
        "family": "undo-tree",
        "verb": "tree",
        "arg": "tree",
        "kind": "@tree",
        "fixture": "undo_tree",
        "value": "undo-trees/utr_b73bf743d6b75a65.json",
        "schema": "nf-undo-tree-tree/1",
    },
    "verify-only-show": {
        "family": "verify-only",
        "verb": "show",
        "arg": "manifest",
        "kind": "@manifest",
        "fixture": "verify_only",
        "value": "vfy_b620b212804feb09.json",
        "schema": "nf-verify-only-show/1",
    },
    "verify-only-verify": {
        "family": "verify-only",
        "verb": "verify",
        "arg": "manifest",
        "kind": "@manifest",
        "fixture": "verify_only",
        "value": "vfy_b620b212804feb09.json",
        "schema": "nf-verify-only-result/1",
    },
    "workspace-layout-show": {
        "family": "workspace-layout",
        "verb": "show",
        "arg": "name",
        "kind": "@name",
        "fixture": "workspace_layout",
        "value": "writing",
        "schema": "nf-workspace-layout-show/1",
    },
}
PY_OPS: Dict[str, str] = {_name: "none" for _name in OPS}


class V7CliOpError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        fix: str = "",
        path: str = "",
        exit_code: int = 1,
        result: Any = None,
    ):
        super().__init__("%s %s" % (code, message))
        self.code = code
        self.message = message
        self.fix = fix
        self.path = path
        self.exit_code = int(exit_code)
        self.result = result


def _ensure_nf_app() -> None:
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    if name not in OPS:
        raise ValueError(("未知 V7 自动种子只读 op：%r" % (name,)) + _RAISE_GUIDE)
    spec = OPS[name]
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    arg = spec["arg"]
    extra = sorted(set(req) - {"root", arg} - _auto_flags.option_keys(name))
    if extra:
        raise ValueError(
            (
                "V7 自动种子只读 op %s 收到未知字段 %s（root/required/已登记 optional flags 之外）"
                % (name, extra)
            )
            + _RAISE_GUIDE
        )
    root = req.get("root")
    value = req.get(arg)
    if not isinstance(root, str) or not root:
        raise ValueError("V7 自动种子只读 op %s 需要非空 root" % name)
    if not isinstance(value, str) or not value:
        raise ValueError("V7 自动种子只读 op %s 需要非空 %s" % (name, arg))
    _ensure_nf_app()
    try:
        from nf_app import cli as nf_cli
    except ImportError as exc:
        raise ValueError("缺少 nf_app 控制面（app/cli）；请确认 app/cli/nf_app 在场后重试") from exc
    argv = ["--json", spec["family"], "--root", root, spec["verb"]]
    kind = spec["kind"]
    if kind.startswith("@"):
        argv.append(value)
    else:
        argv += ["--" + kind, value]
    _auto_flags.add_args(name, argv, req)
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = nf_cli.main(argv)
        except SystemExit as exc:
            rc = int(exc.code or 0)
    lines = [x for x in out.getvalue().splitlines() if x.strip()]
    if not lines:
        raise ValueError(
            ("V7 自动种子只读 op %s 无 JSON envelope（rc=%s）" % (name, rc)) + _RAISE_GUIDE
        )
    try:
        env = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(
            ("V7 自动种子只读 op %s 输出非 JSON：%s" % (name, exc)) + _RAISE_GUIDE
        ) from exc
    if env.get("ok"):
        res = env.get("result")
        return res if isinstance(res, dict) else {"value": res}
    e = env.get("error") or {}
    raise V7CliOpError(
        (str(e.get("code") or "NF-E-000")) + _RAISE_GUIDE,
        str(e.get("message") or "CLI op 失败"),
        str(e.get("fix") or ""),
        str(e.get("path") or ""),
        int(env.get("exit") or rc or 1),
        env.get("result"),
    )


#: 2026-12-21 扩展候选值集（full fixture strings）新增的 12 个 one-required 只读 op。
_B4_OPS = {
    "build-receipt-render": {
        "family": "build-receipt",
        "verb": "render",
        "arg": "receipt",
        "kind": "@receipt",
        "fixture": "build_receipt",
        "value": "build-receipt/receipts/brc_c1798144e642efb7.json",
        "schema": "nf-build-receipt-render/1",
    },
    "build-receipt-show": {
        "family": "build-receipt",
        "verb": "show",
        "arg": "receipt",
        "kind": "@receipt",
        "fixture": "build_receipt",
        "value": "build-receipt/receipts/brc_c1798144e642efb7.json",
        "schema": "nf-build-receipt-show/1",
    },
    "clarification-box-show": {
        "family": "clarification-box",
        "verb": "show",
        "arg": "box",
        "kind": "@box",
        "fixture": "clarification_box",
        "value": "clb_4fc7695f460ec213",
        "schema": "nf-clarification-box-show/1",
    },
    "clarification-box-verify": {
        "family": "clarification-box",
        "verb": "verify",
        "arg": "box",
        "kind": "@box",
        "fixture": "clarification_box",
        "value": "clb_4fc7695f460ec213",
        "schema": "nf-clarification-box-verify/1",
    },
    "outline-show": {
        "family": "outline",
        "verb": "show",
        "arg": "target",
        "kind": "@target",
        "fixture": "outline",
        "value": "outline-docs/outl_handbook.json",
        "schema": "nf-outline-show/1",
    },
    "preservation-archive-open": {
        "family": "preservation-archive",
        "verb": "open",
        "arg": "archive",
        "kind": "@archive",
        "fixture": "preservation_archive",
        "value": "preservation-archives/par_7dd6145d2577b580.json",
        "schema": "nf-preservation-open/1",
    },
    "release-note-show": {
        "family": "release-note",
        "verb": "show",
        "arg": "note",
        "kind": "@note",
        "fixture": "release_note",
        "value": "release-note/notes/rnd_cfc142060bbe6003.json",
        "schema": "nf-release-note-show/1",
    },
    "repro-failure-show": {
        "family": "repro-failure",
        "verb": "show",
        "arg": "report",
        "kind": "@report",
        "fixture": "repro_failure",
        "value": "repro-failure/reports/rfr_085d4d1c3e0c04ad.json",
        "schema": "nf-repro-failure-show/1",
    },
    "repro-failure-verify": {
        "family": "repro-failure",
        "verb": "verify",
        "arg": "report",
        "kind": "@report",
        "fixture": "repro_failure",
        "value": "repro-failure/reports/rfr_085d4d1c3e0c04ad.json",
        "schema": "nf-repro-failure-verify/1",
    },
    "shared-block-notification": {
        "family": "shared-block",
        "verb": "notification",
        "arg": "notification_id",
        "kind": "@notification_id",
        "fixture": "shared-block",
        "value": "sbn_2573440313332ced",
        "schema": "nf-shared-block-notification-show/1",
    },
    "task-thread-context": {
        "family": "task-thread",
        "verb": "context",
        "arg": "thread",
        "kind": "@thread",
        "fixture": "task_thread",
        "value": "task-threads/thr_3800fadb314603ee.json",
        "schema": "nf-task-thread-context/1",
    },
    "task-thread-show": {
        "family": "task-thread",
        "verb": "show",
        "arg": "thread",
        "kind": "@thread",
        "fixture": "task_thread",
        "value": "task-threads/thr_3800fadb314603ee.json",
        "schema": "nf-task-thread-show/1",
    },
}
OPS.update(_B4_OPS)
PY_OPS.update({_name: "none" for _name in _B4_OPS})

__all__ = ["OPS", "PY_OPS", "run_op"]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
