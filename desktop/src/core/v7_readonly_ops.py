"""V7 只读纯 Python op 的注册 + 执行（Phase1 垂直切片）。

每个 op 都对应 V7 CLI 中已确认只读的子命令，直接调用 app/cli/nf_app 的既有引擎
（不复制业务规则、不 echo、不写盘）；`PY_OPS` 的副作用全部 none。由 core.py_ops
统一并入 Python 面路由：nf dev run / MCP generated tool / nf_op 走同一实现。
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parents[3]

#: op 名 → side_effect（只读切片，一律 none；写能力后续分批另立闸）。
PY_OPS: Dict[str, str] = {
    "production-template-list": "none",
    "production-series-list": "none",
    "order-batch-list": "none",
    "order-branch-list": "none",
    "delivery-receipt-list": "none",
    "delivery-spec-list": "none",
    "plugin-debug-capabilities": "none",
    "plugin-debug-sessions": "none",
}

#: Phase1 第二批：root-only 只读列表 op → (nf_app 模块, 引擎函数)；一律 side_effect=none。
_ROOT_LIST_OPS: Dict[str, tuple] = {
    "multiform-export-list": ("multiform_export", "list_exports"),
    "failure-diagnose-list": ("failure_diagnosis", "list_diagnoses"),
    "human-log-list": ("human_log", "list_sources"),
    "verify-only-list": ("verify_only", "list_manifests"),
    "build-receipt-list": ("build_receipt", "list_receipts"),
    "saved-view-list": ("saved_view", "list_views"),
    "task-thread-list": ("task_thread", "list_threads"),
    "undo-tree-list": ("undo_tree", "list_trees"),
    "workspace-layout-list": ("workspace_layout", "list_layouts"),
    "source-coloring-list": ("source_coloring", "list_colorings"),
    "context-budget-list": ("context_budget", "list_plans"),
    "handoff-list": ("handoff_pack", "list_handoffs"),
    "permission-list": ("permission_request", "list_requests"),
    "provider-trial-list": ("provider_trial", "list_records"),
    "clarification-box-list": ("clarification_box", "list_boxes"),
    "ai-task-board-list": ("ai_task_board", "list_boards"),
    "assembly-report-list": ("assembly_report", "list_reports"),
    "preservation-archive-list": ("preservation_archive", "list_archives"),
    "release-note-list": ("release_note", "list_notes"),
    "evidence-snapshot-list": ("evidence_snapshot", "list_snapshots"),
    "recipe-pack-list": ("recipe_pack", "list_packs"),
    "review-pack-list": ("review_pack", "list_packs"),
    "style-pack-list": ("style_pack", "list_packs"),
    "data-source-list": ("data_source", "list_sources"),
    "slot-candidates-list": ("slot_candidates", "list_sets"),
    "version-matrix-list": ("version_matrix", "list_all"),
    "fact-conflict-list": ("fact_conflict", "list_all"),
    "recipe-composition-list": ("recipe_composition", "list_compositions"),
    "recipe-variant-list": ("recipe_variant", "list_variants"),
    "conditional-route-list": ("conditional_route", "list_routes"),
    "repair-list": ("repair", "list_sessions"),
    "recipe-change-impact-list": ("recipe_change_impact", "list_impacts"),
    "run-replay-list": ("run_replay", "list_replays"),
    "recipe-standoff-list": ("recipe_standoff", "list_standoffs"),
    "param-snippet-list": ("param_snippet", "list_snippets"),
    "shared-block-list": ("shared_block", "list_blocks"),
    "content-branch-list": ("content_branch", "list_all"),
    "outline-list": ("outline", "list_all"),
    "duplicate-list": ("duplicate", "list_all"),
    "order-merge-list": ("order_merge", "list_merges"),
    "order-freeze-list": ("order_freeze", "list_freezes"),
    "watch-list": ("watch", "list_watches"),
    "i18n-list": ("i18n", "list_all"),
    "change-set-list": ("change_set", "list_sets"),
    "refactor-list": ("refactor", "list_all"),
    "term-change-list": ("term_change", "list_all"),
    "length-variant-list": ("length_variant", "list_all"),
    "multiform-list": ("multiform", "list_multiform"),
    "repro-failure-list": ("repro_failure", "list_reports"),
    "compare-version-list": ("compare_version", "list_reports"),
    "action-chain-list": ("action_chain", "list_chains"),
    "ai-retry-list": ("ai_retry", "list_runs"),
    "collab-edit-list": ("collab_edit", "list_collabs"),
    "session-snapshot-list": ("session_snapshot", "list_snapshots"),
    "side-by-side-list": ("side_by_side", "list_views"),
    "window-object-list": ("window_object", "list_objects"),
    "plugin-lifecycle-list": ("plugin_lifecycle", "list_plugins"),
    "memory-list": ("project_memory", "list_entries"),
    "extension-source-list": ("extension_update", "list_sources"),
    "extension-source-list-updates": ("extension_update", "list_updates"),
    "slot-template-list": ("slot_task_template", "list_templates"),
    "form-pack-list": ("form_pack", "list_library"),
    "domain-scaffold-links": ("domain_scaffold", "list_links"),
    "context-action-bar-list": ("context_action_bar", "list_view"),
    "card-writeback-verify": ("card_writeback", "verify"),
}
#: Phase1 第四批：无 root 参数的只读 op → (module, function, allowed kwarg fields)。
_KW_NO_ROOT_OPS: Dict[str, tuple] = {
    "work-mode-modes": ("work_mode", "list_modes", ("definitions_file", "expect_digest")),
    "adapter-matrix-list": ("adapter_matrix", "list_adapters", ("matrix", "samples", "expect_digest")),
    "domain-scaffold-templates": ("domain_scaffold", "list_templates", ("templates_dir",)),
}
PY_OPS.update({_name: "none" for _name in _ROOT_LIST_OPS})
PY_OPS.update({_name: "none" for _name in _KW_NO_ROOT_OPS})

#: Phase1 第五批：带 root 种子/必填参数的只读 op → (module, fn, 与引擎入参同名的 req key)。
#: inline-help 的 root 可选；其余 required 由 typed schema 保证；全部 side_effect=none。
_PARAM_OPS: Dict[str, tuple] = {
    "order-handoff-verify": ("order_handoff", "verify_handoff", ("root", "file_path")),
    "order-timeline-show": ("order_timeline", "show_timeline", ("root", "order_id")),
    "order-timeline-verify": ("order_timeline", "verify_timeline", ("root", "order_id")),
    "debug-session-show": ("debug_session", "show_session", ("root", "ref")),
    "debug-session-verify": ("debug_session", "verify_session", ("root", "ref")),
    "tbd-draft-show": ("tbd_draft", "show_draft", ("root", "target")),
    "live-lint-rules": ("live_lint", "rules", ("root",)),
    "live-lint-verify": ("live_lint", "verify", ("root",)),
    "form-consistency-show": ("form_consistency", "show", ("root",)),
    "form-consistency-receipts": ("form_consistency", "receipts", ("root",)),
    "form-a11y-verify": ("form_a11y", "verify", ("root", "artifact_ref")),
    "export-checksum-list": ("export_checksum", "list_manifests", ("directory",)),
    "export-checksum-verify": ("export_checksum", "verify", ("directory",)),
    "cost-limit-status": ("cost_limit", "status", ("root", "ref")),
    "cost-limit-verify": ("cost_limit", "verify", ("root", "ref")),
    "inline-help-list": ("inline_help", "list_view", ("root",)),
    "inline-help-verify": ("inline_help", "verify", ("root",)),
    "drag-drop-list-windows": ("drag_drop", "list_windows", ("root",)),
    "drag-drop-list-transfers": ("drag_drop", "list_transfers", ("root",)),
    "drag-drop-verify": ("drag_drop", "verify", ("root",)),
    "a11y-route-status": ("a11y_route", "status", ("root",)),
    "a11y-route-view": ("a11y_route", "view", ("root",)),
    "a11y-route-verify": ("a11y_route", "verify", ("root",)),
    "schema-gen-verify": ("schema_gen", "verify", ("project",)),
}
PY_OPS.update({_name: "none" for _name in _PARAM_OPS})


def _ensure_nf_app() -> None:
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)


def _root(req: Dict[str, Any]) -> Path:
    return Path(str(req.get("root"))).expanduser()


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    """执行一个 V7 只读 op；业务错误保留 nf_app 的 code/message/fix，由 core.py_ops 转 PyOpError。"""
    if name not in PY_OPS:
        raise ValueError("未知 V7 只读 op：%r" % (name,))
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    _ensure_nf_app()
    if name == "production-template-list":
        try:
            from nf_app import production_template as pt
        except ImportError as exc:
            raise ValueError("缺少 nf_app.production_template（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return pt.list_templates(_root(req), status=req.get("status"), name=req.get("name"))
    if name == "production-series-list":
        try:
            from nf_app import production_series as ps
        except ImportError as exc:
            raise ValueError("缺少 nf_app.production_series（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return ps.list_series(_root(req), name=req.get("name"))
    if name == "order-batch-list":
        try:
            from nf_app import order_batch as ob
        except ImportError as exc:
            raise ValueError("缺少 nf_app.order_batch（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return ob.list_batches(_root(req))
    if name == "order-branch-list":
        try:
            from nf_app import order_branch as ob
        except ImportError as exc:
            raise ValueError("缺少 nf_app.order_branch（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return ob.list_branches(_root(req), main=req.get("main"), state=req.get("state"))
    if name == "delivery-receipt-list":
        try:
            from nf_app import delivery_receipt as dr
        except ImportError as exc:
            raise ValueError("缺少 nf_app.delivery_receipt（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return dr.list_receipts(_root(req), order_id=req.get("order"))
    if name == "delivery-spec-list":
        try:
            from nf_app import delivery_spec as ds
        except ImportError as exc:
            raise ValueError("缺少 nf_app.delivery_spec（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return ds.list_specs(_root(req))
    if name == "plugin-debug-capabilities":
        try:
            from nf_app import plugin_debug as pd
        except ImportError as exc:
            raise ValueError("缺少 nf_app.plugin_debug（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return pd.list_capabilities()
    if name == "plugin-debug-sessions":
        try:
            from nf_app import plugin_debug as pd
        except ImportError as exc:
            raise ValueError("缺少 nf_app.plugin_debug（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试") from exc
        return pd.sessions_list(_root(req))
    spec = _ROOT_LIST_OPS.get(name)
    if spec is not None:
        mod_name, fn_name = spec
        try:
            mod = importlib.import_module("nf_app." + mod_name)
        except ImportError as exc:
            raise ValueError("缺少 nf_app.%s（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试" % mod_name) from exc
        return getattr(mod, fn_name)(_root(req))
    spec = _KW_NO_ROOT_OPS.get(name)
    if spec is not None:
        mod_name, fn_name, fields = spec
        try:
            mod = importlib.import_module("nf_app." + mod_name)
        except ImportError as exc:
            raise ValueError("缺少 nf_app.%s（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试" % mod_name) from exc
        return getattr(mod, fn_name)(**{k: req[k] for k in fields if k in req})
    spec = _PARAM_OPS.get(name)
    if spec is not None:
        mod_name, fn_name, fields = spec
        try:
            mod = importlib.import_module("nf_app." + mod_name)
        except ImportError as exc:
            raise ValueError("缺少 nf_app.%s（app/cli 控制面）；请确认 app/cli/nf_app 在场后重试" % mod_name) from exc
        return getattr(mod, fn_name)(**{k: req[k] for k in fields if k in req})
    raise ValueError("未知 V7 只读 op：%r" % (name,))


__all__ = ["PY_OPS", "run_op"]
