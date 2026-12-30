"""nf_app 命令行入口：按用户流组织子命令；全部支持 --json（单行 JSON 信封）。

用法（仓库根，app/cli 在 PYTHONPATH）：
    set PYTHONPATH=app/cli   # Windows
    export PYTHONPATH=app/cli
    python -m nf_app --help
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .canonical import canonical_text
from .capability_help_generated import (
    REGISTRY_DIGEST as CAPABILITY_HELP_DIGEST,
    REGISTRY_VERSION as CAPABILITY_HELP_VERSION,
    TEXT as CAPABILITY_HELP_TEXT,
)
from .commands import (
    author_cmd,
    bundle_cmd,
    lock_cmd,
    input_lock_cmd,
    rebuild_cmd,
    impact_cmd,
    environment_cmd,
    var_cmd,
    slot_task_cmd,
    candidate_cmd,
    ai_action_cmd,
    context_cmd,
    constraint_cmd,
    provider_cmd,
    local_model_cmd,
    ai_ledger_cmd,
    task_package_cmd,
    task_center_cmd,
    workspace_bundle_cmd,
    assembly_view_cmd,
    compat_cmd,
    adapter_cmd,
    plugin_permissions_cmd,
    external_command_cmd,
    domain_pack_test_cmd,
    capability_index_cmd,
    my_action_cmd,
    protection_lock_cmd,
    production_template_cmd,
    production_series_cmd,
    order_batch_cmd,
    order_branch_cmd,
    watch_cmd,
    watch_admin_cmd,
    order_merge_cmd,
    order_freeze_cmd,
    delivery_receipt_cmd,
    order_handoff_cmd,
    order_timeline_cmd,
    recipe_composition_cmd,
    recipe_composition_upgrade_cmd,
    recipe_variant_cmd,
    conditional_route_cmd,
    debug_session_cmd,
    repair_cmd,
    recipe_change_impact_cmd,
    slot_candidates_cmd,
    tbd_draft_cmd,
    run_replay_cmd,
    recipe_standoff_cmd,
    failure_diagnosis_cmd,
    failure_diagnosis_exec_cmd,
    human_log_cmd,
    param_snippet_cmd,
    shared_block_cmd,
    content_branch_cmd,
    refactor_cmd,
    saved_view_cmd,
    live_lint_cmd,
    term_change_cmd,
    outline_cmd,
    duplicate_cmd,
    fact_conflict_cmd,
    version_matrix_cmd,
    length_variant_cmd,
    card_writeback_cmd,
    multiform_cmd,
    multiform_create_cmd,
    delivery_spec_cmd,
    delivery_spec_source_cmd,
    i18n_cmd,
    i18n_create_cmd,
    form_consistency_cmd,
    form_pack_cmd,
    multiform_export_cmd,
    form_a11y_cmd,
    form_a11y_list_cmd,
    build_receipt_cmd,
    verify_only_cmd,
    verify_only_manifest_cmd,
    repro_failure_cmd,
    change_set_cmd,
    release_note_cmd,
    compare_version_cmd,
    evidence_snapshot_cmd,
    assembly_report_cmd,
    preservation_archive_cmd,
    export_checksum_cmd,
    ai_task_board_cmd,
    clarification_box_cmd,
    action_chain_cmd,
    ai_retry_cmd,
    project_memory_cmd,
    context_budget_cmd,
    cost_limit_cmd,
    handoff_cmd,
    permission_request_cmd,
    collab_edit_cmd,
    source_coloring_cmd,
    slot_task_template_cmd,
    provider_trial_cmd,
    provider_http_cmd,
    integrity_cmd,
    task_thread_cmd,
    undo_tree_cmd,
    session_snapshot_cmd,
    workspace_layout_cmd,
    side_by_side_cmd,
    window_object_cmd,
    inline_help_cmd,
    context_action_bar_cmd,
    drag_drop_cmd,
    work_mode_cmd,
    a11y_route_cmd,
    plugin_lifecycle_cmd,
    adapter_matrix_cmd,
    recipe_pack_cmd,
    review_pack_cmd,
    schema_gen_cmd,
    schema_gen_html_cmd,
    extension_update_cmd,
    style_pack_cmd,
    data_source_cmd,
    domain_scaffold_cmd,
    plugin_debug_cmd,
    reading_set_cmd,
    evidence_gap_cmd,
    human_confirm_cmd,
    regression_cmd,
    diff_cmd,
    cap_cmd,
    surface_matrix_cmd,
    agent_cmd,
    address_cmd,
    ccos_cmd,
    param_cmd,
    recipe_card_cmd,
    recipe_upgrade_cmd,
    refs_cmd,
    package_cmd,
    object_cmd,
    dataset_cmd,
    mapping_cmd,
    form_cmd,
    form_template_cmd,
    start_cmd,
    preview_cmd,
    projection_cmd,
    projection_spec_cmd,
    card_cmd,
    qa_cmd,
    consistency_cmd,
    number_cmd,
    quantity_cmd,
    stale_cmd,
    pt_cmd,
    length_cmd,
    reflow_cmd,
    induce_cmd,
    record_cmd,
    dev_cmd,
    draft_cmd,
    edit_cmd,
    flow_cmd,
    import_cmd,
    meta_cmd,
    order_cmd,
    pack_cmd,
    project_cmd,
    quick_cmd,
    selftest_cmd,
    share_cmd,
    sync_cmd,
)
from .commands.common import STATE_ORDER, json_pretty
from .errors import AppError, ok_envelope
from .io_utils import configure_stdio


class NfParser(argparse.ArgumentParser):
    """用法错误统一为 NF-E-003（exit 2），不再让 argparse 直接 sys.exit。"""

    def error(self, message: str):  # type: ignore[override]
        raise AppError("NF-E-003", message=f"用法错误: {message}", fix="运行 nf-app --help 查看用法")


def _add_json_flag(parser: argparse.ArgumentParser) -> None:
    # default=SUPPRESS：子命令未显式给 --json 时不覆盖父级（根）的 --json 取值
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)


def build_parser() -> argparse.ArgumentParser:
    parser = NfParser(prog="nf-app", description="NF APP 控制面（Python nf_app）；内部统一调 nf-app-core")
    parser.add_argument("--json", action="store_true", default=False, help="输出单行 JSON 信封 {ok,exit,result,error}")
    parser.add_argument("--version", action="version", version=f"nf-app {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=NfParser)

    def leaf(parent, name: str, help_text: str, func, aliases=()):
        sp = parent.add_parser(name, help=help_text, description=help_text, aliases=list(aliases))
        _add_json_flag(sp)
        sp.set_defaults(func=func)
        return sp

    # ---------------------------------------------------------------- import / map
    p = leaf(sub, "import", "导入文件或 stdin（剪贴板文本）→ nf-import/1", import_cmd.cmd_import)
    p.add_argument("file", help="输入文件路径；- 表示 stdin")
    p.add_argument("--name", help="来源名（默认文件名；stdin 默认 clipboard.md）")
    p.add_argument("--source-kind", choices=import_cmd.SOURCE_KINDS, help="来源类型（默认 file / clipboard）")
    p.add_argument("--out", help="输出 *.nfimport.json")

    p = leaf(sub, "map", "补映射建议（供映射向导）", import_cmd.cmd_map)
    p.add_argument("import_path", metavar="import.json")
    p.add_argument("--spec", help="nf-md-spec/1（补槽位候选）")
    p.add_argument("--out")

    # ---------------------------------------------------------------- project
    project = sub.add_parser("project", help="项目引用 + 状态机（draft→authoring→assembled→validated→exported→reviewed）")
    _add_json_flag(project)
    project_sub = project.add_subparsers(dest="project_cmd", required=True, parser_class=NfParser)
    p = leaf(project_sub, "init", "初始化 nf-project/1（只存引用）", project_cmd.cmd_project_init)
    p.add_argument("project_file", metavar="project.nfproject.json")
    p.add_argument("--id", help="项目 id（小写字母开头；默认取文件名）")
    p.add_argument("--title")
    p.add_argument("--base-pack", help="基础 pack 根目录或 nf-pack.json")
    p.add_argument("--overlay", help="nf-overlay/1")
    p.add_argument("--protocol", help="nf-protocol-pack/1")
    p.add_argument("--graph", help="nf-pipeline-graph/1")
    p.add_argument("--spec", help="nf-md-spec/1")
    p.add_argument("--force", action="store_true", help="覆盖已存在的项目文件 / 刷新引用（保留状态与 history）")
    p.add_argument("--at", help="history 时间（确定性测试用）")
    p = leaf(project_sub, "status", "查看项目状态与校验报告", project_cmd.cmd_project_status)
    p.add_argument("project_file", metavar="project.nfproject.json")
    p = leaf(project_sub, "set", "改项目状态（回退必须 --force 且写 history）", project_cmd.cmd_project_set)
    p.add_argument("project_file", metavar="project.nfproject.json")
    p.add_argument("--status", required=True, choices=STATE_ORDER)
    p.add_argument("--force", action="store_true", help="允许状态回退（写 history）")
    p.add_argument("--at", help="history 时间（确定性测试用；默认当前 UTC）")

    # ---------------------------------------------------------------- order (V6-01)
    order = sub.add_parser("order", help="跨域生产单 nf-production-order/1（new/show/list/edit/release/revise/close/archive）")
    _add_json_flag(order)
    order.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根：--root > NFSTUDIO_HOME > LOCALAPPDATA/NFStudio")
    order_sub = order.add_subparsers(dest="order_cmd", required=True, parser_class=NfParser)

    def _order_leaf(name: str, help_text: str, func):
        p = leaf(order_sub, name, help_text, func)
        # 允许 --root 放在子命令后；SUPPRESS 不覆盖父命令已解析的值。
        p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return p

    p = _order_leaf("new", "新建生产单（draft）；可 --from 给初始字段", order_cmd.cmd_new)
    p.add_argument("--id", dest="order_id", help="po_...（缺省自动生成）")
    p.add_argument("--title", help="标题（--from 里已有 title 时可省）")
    p.add_argument("--from", dest="from_file", help="初始字段 JSON：inputs/recipe/parameters/targets/gates/tags/intent")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user", help="操作者（默认 user）")
    p.add_argument("--form", dest="delivery_form", help="V6-29 必选：已注册交付形态 id（nf form list；builtin longform/cards/qa 或已装域包 forms）")
    p.add_argument("--form-version", dest="form_version", help="可选：指定 form version（缺省注册表当前版本）")
    p.add_argument("--legacy", action="store_true", help="仅兼容旧调用方：显式创建无 delivery_form 的 legacy 单（预检保持旧语义；新单不要用）")

    p = _order_leaf("check", "V6-29 只读校验生产单：schema + 不变量 + delivery_form 归档（legacy 旧单标 legacy=true）", order_cmd.cmd_check)
    p.add_argument("order_id", metavar="po_id")

    p = _order_leaf("show", "查看一个生产单：order + view + digest", order_cmd.cmd_show)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--revision", type=int, help="看被 revise 留档的旧 revision 快照（orders/revisions/<id>/rN.json）")

    p = _order_leaf("list", "列出生产单（含坏文件报告，不静默跳过）", order_cmd.cmd_list)
    p.add_argument("--state", choices=["draft", "released", "closed", "archived"])

    p = _order_leaf("dry-run", "只读干跑：逐槽来源/候选/缺失 + 步骤/gate + 可复算 digest（不写盘）", order_cmd.cmd_dry_run)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--plan", required=True, help="nf-assembly-plan/2 JSON 文件")
    p.add_argument("--compare", help="和正式 run_dir（含 run.json）对照 plan_digest/步骤/gate/产物 digest")
    p.add_argument("--inventory", help="V6-05 nf-can-build-inventory/1 快照（缺省 <root>/inventory.json；都没有 → 预检 unknown）")
    p.add_argument("--from-can-build", dest="from_can_build", help="V6-05 预检闸：can_build_digest 必须与当前重算一致（否则 NF-CAN-004）；verdict 非 can_build → NF-CAN-005")

    p = _order_leaf("can-build", "V6-05 可满足性预检：order × plan × inventory → nf-can-build/1（只读；不建 run、不写盘）", order_cmd.cmd_can_build)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--plan", required=True, help="nf-assembly-plan/2 JSON 文件")
    p.add_argument("--inventory", help="nf-can-build-inventory/1 快照 JSON（缺省 <root>/inventory.json；都没有 → verdict=unknown）")
    p.add_argument("--max-nodes", dest="max_nodes", type=int, help="搜索节点上限（缺省 200000；触顶 → verdict=unknown，不是 cannot_build）")
    p.add_argument("--stale", action="store_true", help="V6-24：从 --root 计算数据陈旧报告并计入预检（stale/unknown → blocker，不得当新数交付）")
    p.add_argument("--length", action="store_true", help="V6-25：按 --length-spec/--length-budget + --contents 计算长度检查并计入预检（超限/不足/unknown → length blocker）")
    p.add_argument("--length-spec", dest="length_spec", help="V6-25 配合 --length：nf-md-spec/1（slot.budget/section.budget/spec.budget 为长度预算）")
    p.add_argument("--length-budget", dest="length_budget", help="V6-25 配合 --length：nf-length-budget/1 或 {slots,sections,totals} 预算")
    p.add_argument("--contents", help="V6-25 配合 --length/--length-check：{slot_id:text} JSON 文件")
    p.add_argument("--length-check", dest="length_check", help="V6-25 旧长度检查报告（必须同时给当前 --length-spec/--length-budget 与 --contents 复核 stale；过期/被改 → blocker）")
    p.add_argument("--delivery", dest="delivery", help="V6-29 交付单元清单 JSON：{units:[id|{id,kind?}], formats:[...]}（订单已选 delivery_form 时缺它 → blocker）")

    p = _order_leaf("from-goal", "V6-06 从目标倒推：样张/交付规格 → nf-order-proposal/1（只读；不写 store）", order_cmd.cmd_from_goal)
    p.add_argument("--sample", help="目标样张 markdown 文件")
    p.add_argument("--spec", help="nf-md-spec/1 交付规格 JSON 文件")
    p.add_argument("--candidates", help="候选路径 JSON 数组（recipe/pipeline/template）")
    p.add_argument("--form", choices=["longform", "cards", "qa", "custom"], help="目标形态（缺省 longform）")
    p.add_argument("--format", help="目标格式（缺省 md）")
    p.add_argument("--profile", help="目标 profile（缺省 standard）")
    p.add_argument("--title", help="可选：覆盖 goal.statement")
    p.add_argument("--out", help="把 proposal 写到这个文件（可编辑后 proposal-edit / from-proposal）")

    p = _order_leaf("proposal-edit", "V6-06 逐条改/确认提案：accept/reject/改字段/选路径 → 新 proposal_digest", order_cmd.cmd_proposal_edit)
    p.add_argument("proposal", help="nf-order-proposal/1 JSON 文件")
    p.add_argument("--edits", help="edits JSON 数组文件（op: accept/reject/reopen/set_requirement/set_evidence/set_input/set_slot/select_path/remove_gap/confirm_all）")
    p.add_argument("--accept", action="append", default=None, metavar="REQ_ID", help="确认一条 requirement（status=confirmed）")
    p.add_argument("--reject", action="append", default=None, metavar="REQ_ID", help="拒绝一条 requirement（status=rejected）")
    p.add_argument("--confirm-all", dest="confirm_all", action="store_true", help="把所有 proposed 且有 evidence 的 requirement 置 confirmed")
    p.add_argument("--select-path", dest="select_path", type=int, default=None, metavar="INDEX", help="选中一条候选路径（index）")
    p.add_argument("--clear-path", dest="clear_path", action="store_true", help="清空候选路径选择")
    p.add_argument("--out", help="把更新后的 proposal 写到这个文件")

    p = _order_leaf("from-proposal", "V6-06 一键建单：已确认 proposal → nf-production-order/1 draft（不 release、不 run）", order_cmd.cmd_from_proposal)
    p.add_argument("proposal", help="nf-order-proposal/1 JSON 文件")
    p.add_argument("--id", dest="order_id", help="po_...（缺省自动生成）")
    p.add_argument("--title", help="可选：草稿标题（缺省 goal.statement）")
    p.add_argument("--sample", help="可选：当前样张，用于过期校验（digest 不变才可以建单）")
    p.add_argument("--spec", help="可选：当前 spec，用于过期校验")
    p.add_argument("--plan", help="可选：建单后顺手对照 preflight（order-can-build + order dry-run）的 nf-assembly-plan/2")
    p.add_argument("--inventory", help="可选：配合 --plan 的 nf-can-build-inventory/1 快照")
    p.add_argument("--form", dest="delivery_form", help="V6-29：所选交付形态 id（注册表；省略=显式 legacy 兼容旧调用方）")
    p.add_argument("--form-version", dest="form_version")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("stale", "检查绑定输入文件 sha256 是否变化（派生，不自动重跑）", order_cmd.cmd_stale)
    p.add_argument("order_id", metavar="po_id")

    p = _order_leaf("export", "导出一张生产单的 canonical JSON", order_cmd.cmd_export)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--out", required=True, help="导出文件路径（canonical JSON）")

    p = _order_leaf("import", "导入一张生产单；id 已存在则 NF-ORD-009", order_cmd.cmd_import)
    p.add_argument("file", help="order export 产生的 JSON 文件")

    p = _order_leaf("edit", "改 draft 字段（released 后先 revise）", order_cmd.cmd_edit)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--from", dest="from_file", required=True, help="字段补丁 JSON")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision", help="若 revision 不符则 NF-ORD-004")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    oparams = order_sub.add_parser("params", help="V6-09 装配参数：show / set / diff（按 recipe.parameter_schema 校验）")
    _add_json_flag(oparams)
    oparams.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    oparams_sub = oparams.add_subparsers(dest="params_cmd", required=True, parser_class=NfParser)
    p = leaf(oparams_sub, "show", "显示显式/effective 参数、参数表、digest（只读）", param_cmd.cmd_params_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p = leaf(oparams_sub, "set", "设 draft 的参数（按 schema 校验后写 order.parameters）", param_cmd.cmd_params_set)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--file", help="完整 parameters JSON 对象文件")
    p.add_argument("--set", dest="set_pairs", action="append", default=[], metavar="KEY=VALUE", help="逐项设（VALUE 先按 JSON 解析，否则字符串）")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用）")
    p.add_argument("--actor", default="user")
    p = leaf(oparams_sub, "diff", "两单/两 revision 的 effective 参数差异（nf-param-diff/1）", param_cmd.cmd_params_diff)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("left", metavar="po_id")
    p.add_argument("right", nargs="?", default=None, metavar="po_id")
    p.add_argument("--left-revision", type=int, dest="left_revision", default=None)
    p.add_argument("--right-revision", type=int, dest="right_revision", default=None)

    p = _order_leaf("release", "draft→released：前置不满足 NF-ORD-003，释放即冻结", order_cmd.cmd_release)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("revise", "released→draft：revision+1（旧 revision 留在旧文件，后续 S3 接快照）", order_cmd.cmd_revise)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("close", "released→closed：必须给 --reason", order_cmd.cmd_close)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--reason", required=True, help="关闭理由（显式记录）")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("archive", "closed→archived（或 draft→archived）；不删除内容", order_cmd.cmd_archive)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("run", "released 单跑一次装配：order_ref → nf-run/1；成功后登记 run_ref", order_cmd.cmd_run)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--plan", required=True, help="nf-assembly-plan/2 JSON 文件")
    p.add_argument("--mode", choices=["all", "step", "until"], default="all")
    p.add_argument("--until", help="mode=until 时要跑到哪个 step（Sxx）")
    p.add_argument("--from-dry-run", dest="from_dry_run", help="干跑 dry_run_digest 预检闸：与当前 order+plan 不符 → NF-DRY-004；blocked → NF-DRY-005")
    p.add_argument("--inventory", help="V6-05 nf-can-build-inventory/1 快照（配合 --from-can-build / --require-can-build；缺省 <root>/inventory.json）")
    p.add_argument("--from-can-build", dest="from_can_build", help="V6-05 可满足性预检闸：can_build_digest 与当前重算不符 → NF-CAN-004；verdict 非 can_build → NF-CAN-005")
    p.add_argument("--require-can-build", dest="require_can_build", action="store_true", help="V6-05：开跑前必须 verdict=can_build，否则 NF-CAN-006")
    p.add_argument("--require-input-lock", "--input-lock", dest="require_input_lock", action="store_true", help="V6-38：旧式 legacy 单也强制输入指纹锁（缺 digest/内容不符/文件缺失 → NF-FPR-* 失败，不建 run）；带 delivery_form 的新单默认强制")
    p.add_argument("--spec", help="(V6-03) nf-md-spec/1 JSON：带它则构建时生成 markdown + provenance")
    p.add_argument("--inputs", help="(V6-03) {slot: text} JSON（配合 --spec）")
    p.add_argument("--reenter-asset", dest="reenter_asset", metavar="CONTRACT", help="显式 opt-in：run 成功并登记后，把本次 provenance 回灌为候选资产（只写 candidate，不自动 accept）")
    p.add_argument("--reenter-from-order", dest="reenter_from_order", action="store_true", help="显式 opt-in：按该单 inputs 中唯一声明的 contract 回灌本次 provenance 为候选资产（只 candidate，不自动 accept）")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("resume", "按最新 run 引用继续 nf-run/1（含 gate 确认）", order_cmd.cmd_resume)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--confirm-gate", action="store_true", help="人工确认 gate（显式 true，端壳不得自动置）")
    p.add_argument("--recompute", action="store_true", help="计划变更时确认重算 stale 步")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("recover-runs", "扫 runs/<id>/*/run.json，将已落盘未入单的 run 对账回当前 released revision", order_cmd.cmd_recover_runs)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision", help="若 revision 不符则 NF-ORD-004（对账前不写）")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("explain", "V6-03 装配解释：从 run_dir/provenance.json 取来源卡 / coverage / 状态解释（只读）", order_cmd.cmd_explain)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--run", default="latest", help="run_id 或 latest（默认）")
    p.add_argument("--fragment", help="fragment_id：给则返回 nf-source-card/1")
    p.add_argument("--list", action="store_true", help="返回 coverage（全部 fragment_id + unexplained=0）")
    p.add_argument("--state", action="store_true", help="失败/门停状态解释（读 run state + plan）")

    p = _order_leaf("explain-check", "V6-03 独立校验 provenance（覆盖/闭包/digest/stale）", order_cmd.cmd_explain_check)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--run", default="latest", help="run_id 或 latest（默认）")

    # ---------------------------------------------------------------- author
    author = sub.add_parser("author", help="受控编辑作者对象（编辑后跑核心校验，失败不落盘）")
    _add_json_flag(author)
    author_sub = author.add_subparsers(dest="author_cmd", required=True, parser_class=NfParser)
    p = leaf(author_sub, "protocol", "协议包：条款开关 / 字段默认值", author_cmd.cmd_author_protocol)
    p.add_argument("file", help="nf-protocol-pack/1")
    p.add_argument("--clause", help="条款 id（C-###）")
    toggle = p.add_mutually_exclusive_group()
    toggle.add_argument("--enable", action="store_true", help="启用条款")
    toggle.add_argument("--disable", action="store_true", help="停用条款")
    p.add_argument("--field", help="字段 id（F-###）")
    p.add_argument("--default", help="字段默认值（JSON 字面量；解析失败按字符串）")
    required_group = p.add_mutually_exclusive_group()
    required_group.add_argument("--required", dest="required", action="store_const", const=True, default=None)
    required_group.add_argument("--optional", dest="required", action="store_const", const=False)
    p.add_argument("--out", help="输出文件（默认原地写 canonical JSON）")

    p = leaf(author_sub, "graph", "管线图：节点/边/权重增删改（拓扑重排）", author_cmd.cmd_author_graph)
    p.add_argument("file", help="nf-pipeline-graph/1")
    p.add_argument("--mode", choices=["simple", "pro", "expert"])
    p.add_argument("--add-node", action="append", metavar="N##:kind:标题[:module_ref]")
    p.add_argument("--del-node", action="append", metavar="N##")
    p.add_argument("--add-edge", action="append", metavar="E##:from:to:from_port:to_port[:type]")
    p.add_argument("--del-edge", action="append", metavar="E##")
    p.add_argument("--weight", action="append", metavar="N##=0..100")
    p.add_argument("--del-weight", action="append", metavar="N##")
    p.add_argument("--required-stage", action="append", metavar="N##")
    p.add_argument("--out")

    p = leaf(author_sub, "spec", "md spec：槽位约束/必填/预算", author_cmd.cmd_author_spec)
    p.add_argument("file", help="nf-md-spec/1")
    p.add_argument("--slot", metavar="SLT-##")
    required_group = p.add_mutually_exclusive_group()
    required_group.add_argument("--required", dest="required", action="store_const", const=True, default=None)
    required_group.add_argument("--optional", dest="required", action="store_const", const=False)
    p.add_argument("--min-chars", type=int)
    p.add_argument("--max-chars", type=int)
    p.add_argument("--max-tokens", type=int)
    p.add_argument("--add-constraint", action="append", metavar="op[:value]")
    p.add_argument("--remove-constraint", action="append", metavar="op")
    p.add_argument("--out")

    # ---------------------------------------------------------------- assemble / validate / export
    p = leaf(sub, "assemble", "编译 plan 并装配（写 result.md + result.meta.json）", flow_cmd.cmd_assemble)
    p.add_argument("project", metavar="project.nfproject.json")
    p.add_argument("--inputs", help="槽位取值 JSON：{slot: 字符串}")
    p.add_argument("--out", help="输出目录（默认项目目录/out）")
    p.add_argument("--stage", metavar="N##", help="只渲染该阶段（OPEN：核心按 step stage 过滤）")
    p.add_argument("--block", metavar="SEC-##", help="块级编辑（OPEN：核心返回该节片段）")
    p.add_argument("--at", help="history 时间（确定性测试用）")

    p = leaf(sub, "validate", "校验 L0/L1（写 nf-validate-report/1）", flow_cmd.cmd_validate)
    p.add_argument("project", metavar="project.nfproject.json")
    p.add_argument("--level", required=True, choices=flow_cmd.VALID_LEVELS)
    p.add_argument("--markdown", help="待校验 Markdown（默认项目 out/result.md）")
    p.add_argument("--out", help="报告输出路径（默认项目目录 report-<level>.nfreport.json）")
    p.add_argument("--record", action="store_true", help="通过时把项目状态推进到 validated 并写 history")

    p = leaf(sub, "export", "导出 md/zip/json（docx/pdf → NF-EXP-004 exit 4，OPEN）", flow_cmd.cmd_export)
    p.add_argument("project", metavar="project.nfproject.json")
    p.add_argument("--format", required=True, choices=flow_cmd.EXPORT_FORMATS)
    p.add_argument("--out", help="导出目录（默认项目目录/export）")
    p.add_argument("--markdown", help="待导出 Markdown（默认项目 out/result.md）")
    p.add_argument("--quantities", help="可选：nf-quantity/1 节点或请求 JSON 文件（单节点或数组）；写入 nf-export-manifest.quantities 并校验正文含同一 display")

    # ---------------------------------------------------------------- share
    share = sub.add_parser("share", help="生成脱敏分享文本/文件（绝对路径/用户名/邮箱/密钥全遮）")
    _add_json_flag(share)
    share_sub = share.add_subparsers(dest="share_cmd", required=True, parser_class=NfParser)
    for kind, help_text in (
        ("prompt", "分享给执行面的任务提示词"),
        ("markdown", "分享用 Markdown（含结果时脱敏后内嵌）"),
        ("json", "分享用 JSON 包"),
    ):
        p = leaf(share_sub, kind, help_text, share_cmd.cmd_share)
        p.set_defaults(share_kind=kind)
        p.add_argument("--project", help="project.nfproject.json")
        p.add_argument("--result", help="result.md（脱敏后内嵌）")
        p.add_argument("--text", help="补充说明文本")
        p.add_argument("--out", help="输出文件（默认 stdout）")

    # ---------------------------------------------------------------- pack
    pack = sub.add_parser("pack", help="Pack 更新：diff → 冲突裁决 → 应用/备份/回滚（base 只读）")
    _add_json_flag(pack)
    pack_sub = pack.add_subparsers(dest="pack_cmd", required=True, parser_class=NfParser)
    p = leaf(pack_sub, "update", "生成 nf-pack-update/1（base vs new）", pack_cmd.cmd_pack_update)
    p.add_argument("--base", required=True, help="旧 pack 根目录")
    p.add_argument("--new", required=True, help="新 pack 根目录")
    p.add_argument("--projects", action="append", metavar="project.json", help="受影响项目（impact.projects）")
    p.add_argument("--out", help="输出 *.nfupdate.json（默认 update.nfupdate.json）")
    p = leaf(pack_sub, "apply", "应用更新（冲突未裁决 → NF-PCK-006 exit 1）", pack_cmd.cmd_pack_apply)
    p.add_argument("update", metavar="*.nfupdate.json")
    p.add_argument("--base", required=True)
    p.add_argument("--new", required=True)
    p.add_argument("--out", required=True, help="应用目标目录")
    p.add_argument("--overlay", help="nf-overlay/1")
    p.add_argument("--decisions", help="冲突裁决 JSON：{CFL-01: keep_mine|take_new|defer}")
    p.add_argument("--backup", help="应用前快照到该目录（本地备份指针）")
    p = leaf(pack_sub, "rollback", "从本地备份回滚（摘要不符 → NF-PCK-010 exit 2）", pack_cmd.cmd_pack_rollback)
    p.add_argument("--backup", required=True, help="备份目录（含 nf-backup.json）")
    p.add_argument("--target", required=True, help="回滚目标目录（必须与备份记录一致）")
    p = leaf(pack_sub, "test", "V6-68 域包契约测试（只读，目录或 zip）：pack.json=nf-domain-pack-draft/1 草案记录 + 可选 contract.json=nf-domain-pack-contract/1；跑 schema/样例/断言/可达性/引用/兼容，逐项 pass|fail|skip + location/reason/fix + report_digest；失败 NF-DPT-001 exit 1（result=report）", domain_pack_test_cmd.cmd_test)
    p.add_argument("target", help="域包目录或 .zip（与向导同判据：V6-17 domain_pack_wizard + nf-domain-pack-draft/sample schema + V6-63 compat.negotiate）")
    p.add_argument("--profile", default=None, help="可选消费方 profile（nf-consumer-profile/1 JSON）；缺省内置 nf-pack-test/1（spec 1.x + 三项内置能力）")
    p = leaf(pack_sub, "verify-report", "只读：校验一份 nf-domain-pack-test-report/1（schema + report_digest 复算 + summary/ok/唯一 id/失败必带 fix）；不符 NF-DPT-005 exit 1", domain_pack_test_cmd.cmd_verify_report)
    p.add_argument("--file", required=True, help="已保存的 nf-domain-pack-test-report/1 JSON 文件")

    # ---------------------------------------------------------------- ccos
    ccos = sub.add_parser("ccos", help="CCOS 交接：task / import-result / review（人审恒必需）")
    _add_json_flag(ccos)
    ccos_sub = ccos.add_subparsers(dest="ccos_cmd", required=True, parser_class=NfParser)
    p = leaf(ccos_sub, "task", "生成 ccos-task/1（项目必须 validated）", ccos_cmd.cmd_ccos_task)
    p.add_argument("project", metavar="project.nfproject.json")
    p.add_argument("--task-id", required=True, help="调用方生成（确定性；小写字母数字-，长度>=8）")
    p.add_argument("--created-at", help="创建时间（确定性测试用；默认当前 UTC）")
    p.add_argument("--max-tokens", type=int, default=1000)
    p.add_argument("--max-chars", type=int, default=4000)
    p.add_argument("--max-seconds", type=int, default=600)
    p.add_argument("--variables", help="变量 JSON 文件")
    p.add_argument("--out", help="输出 *.ccos-task.json")
    p = leaf(ccos_sub, "import-result", "导入 CCOS 回传结果（回钉 task_digest）", ccos_cmd.cmd_ccos_import_result)
    p.add_argument("--task", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--project", help="更新项目 review.state=pending")
    p.add_argument("--out", help="结果落盘路径")
    p = leaf(ccos_sub, "review", "人审状态机：approve/reject（必须 reviewer + note）", ccos_cmd.cmd_ccos_review)
    p.add_argument("result", metavar="*.ccos-result.json")
    decision = p.add_mutually_exclusive_group()
    decision.add_argument("--approve", action="store_true")
    decision.add_argument("--reject", action="store_true")
    p.add_argument("--reviewer")
    p.add_argument("--note")
    p.add_argument("--project")
    p.add_argument("--task", help="给定时校验 task_digest 回钉")
    p.add_argument("--force", action="store_true", help="已审过再改判")

    # ---------------------------------------------------------------- sync
    sync = sub.add_parser("sync", help="同步包：status/export/import/merge/resolve（v1 显式包，无云）")
    _add_json_flag(sync)
    sync_sub = sync.add_subparsers(dest="sync_cmd", required=True, parser_class=NfParser)
    p = leaf(sync_sub, "status", "比较 sync-state 与当前对象", sync_cmd.cmd_sync_status)
    p.add_argument("--state", required=True, help="nf-sync-state/1")
    p.add_argument("--objects", required=True, help="对象数组 JSON（或含 objects 的对象）")
    p.add_argument("--out")
    p = leaf(sync_sub, "export", "生成同步包目录或 zip", sync_cmd.cmd_sync_export)
    p.add_argument("--input", required=True, help="sync-export 请求 JSON（project_id/device_id/created_at/objects/state?）")
    p.add_argument("--out", required=True, help="输出目录；--zip 时为 .zip 路径（不得已存在）")
    p.add_argument("--zip", action="store_true")
    p = leaf(sync_sub, "import", "校验同步包（目录或 zip），输出 bundle", sync_cmd.cmd_sync_import)
    p.add_argument("bundle", help="同步包目录或 zip")
    p.add_argument("--out")
    p = leaf(sync_sub, "merge", "三路合并（base/local/remote）", sync_cmd.cmd_sync_merge)
    p.add_argument("--project-id", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--local", required=True)
    p.add_argument("--remote", required=True)
    p.add_argument("--out")
    p = leaf(sync_sub, "resolve", "应用冲突选择（local/remote/merge）", sync_cmd.cmd_sync_resolve)
    p.add_argument("--project-id", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--local", required=True)
    p.add_argument("--remote", required=True)
    p.add_argument("--choose", action="append", default=[], help="kind:id=local|remote|merge，可重复")
    p.add_argument("--out")

    # ---------------------------------------------------------------- cap
    cap = sub.add_parser(
        "cap",
        help="能力注册表与会话授权判定（D3）；不含隐式默认授权",
        description="能力注册表（nf-capability-registry/1）与会话授权判定",
        epilog=(
            "能力目录（CLI help 由 registry 生成 · %s · digest %s）:\n%s\n"
            "用 nf-app cap show <name> --json 取单条契约。"
            % (CAPABILITY_HELP_VERSION, CAPABILITY_HELP_DIGEST[:16], CAPABILITY_HELP_TEXT)
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_json_flag(cap)
    cap_sub = cap.add_subparsers(dest="cap_cmd", required=True, parser_class=NfParser)
    leaf(cap_sub, "list", "列出注册表（op → 能力）与版本/摘要", cap_cmd.cmd_list)
    p = leaf(cap_sub, "show", "V6-04 单条能力卡：参数 schema / 风险 / 授权 / 出现面 / 弃用", cap_cmd.cmd_show)
    p.add_argument("name", help="能力/op 名（capability-registry 的 entries[].name）")
    p = leaf(cap_sub, "check", "判定一个会话能否使用某能力（未授权 exit 1）", cap_cmd.cmd_check)
    p.add_argument("--grant", required=True, help="nf-capability-grant/1 文件")
    p.add_argument("--capability", required=True, help="能力名（cap list 里列出的）")

    # ---------------------------------------------------------------- surface-matrix (V6-57)
    sm = sub.add_parser("surface-matrix", help="V6-57 能力×五面一致性矩阵（只读：show/verify/coverage）",
                        description="能力×Studio/CLI/MCP/TUI/Android 五面矩阵（nf-surface-consistency-matrix/1，只读）")
    _add_json_flag(sm)
    sm_sub = sm.add_subparsers(dest="surface_matrix_cmd", required=True, parser_class=NfParser)
    p = leaf(sm_sub, "show", "显示矩阵或单 op 行（present 有 evidence；缺位有 reason）", surface_matrix_cmd.cmd_show)
    p.add_argument("--op", help="只显示该 op 的行")
    p.add_argument("--file", help="矩阵文件路径（缺省 app/capability-consistency-matrix.json）")
    p = leaf(sm_sub, "verify", "校验 schema/summary/digest 并与真源重算比对（篡改/过期→exit 1）", surface_matrix_cmd.cmd_verify)
    p.add_argument("--file", help="矩阵文件路径（缺省 app/capability-consistency-matrix.json）")
    p = leaf(sm_sub, "coverage", "各面 present/missing/not_applicable 与覆盖率、reason_codes", surface_matrix_cmd.cmd_coverage)
    p.add_argument("--file", help="矩阵文件路径（缺省 app/capability-consistency-matrix.json）")

    # ---------------------------------------------------------------- edit
    edit = sub.add_parser("edit", help="块级编辑：追加日志 / 重放（nf-edit/1，链与 basis 由核心校验）")
    _add_json_flag(edit)
    edit_sub = edit.add_subparsers(dest="edit_cmd", required=True, parser_class=NfParser)
    p = leaf(edit_sub, "append", "追加一条编辑到 JSONL 日志（seq/prev 由核心校验）", edit_cmd.cmd_append)
    p.add_argument("--log", required=True, help="日志路径（JSONL，不存在则新建）")
    p.add_argument("--edit", required=True, help="一条 nf-edit/1 的 JSON 文件")
    p = leaf(edit_sub, "replay", "按日志重放到文档（缺省写回 --doc）", edit_cmd.cmd_replay)
    p.add_argument("--doc", required=True, help="nf-sdir/1 文档")
    p.add_argument("--log", required=True, help="日志路径（JSONL）")
    p.add_argument("--out", help="重放结果落点（缺省覆盖 --doc）")
    p.add_argument("--dry-run", action="store_true", help="只验不写：确认日志能重放，不改文档")

    # ---------------------------------------------------------------- draft
    draft = sub.add_parser("draft", help="草稿：创建/块操作/索引重建（正文投影，不改 Spec 结构）")
    _add_json_flag(draft)
    draft_sub = draft.add_subparsers(dest="draft_cmd", required=True, parser_class=NfParser)
    p = leaf(draft_sub, "create", "从 text/blocks 创建 nf-draft/1（不写盘）", draft_cmd.cmd_create)
    p.add_argument("--title")
    p.add_argument("--project", help="project_id（可选；Quick 信封）")
    p.add_argument("--lang", default="zh")
    p.add_argument("--text", help="正文文本（Markdown）")
    p.add_argument("--file", help="从文件读正文；- 表示 stdin")
    p.add_argument("--blocks", help="显式块 JSON 数组（与 --text/--file 二选一）")
    p.add_argument("--out", help="把 nf-draft/1 写到文件（缺省只输出）")
    p = leaf(draft_sub, "block", "块操作：insert/update/delete/move", draft_cmd.cmd_block)
    p.add_argument("--draft", required=True, help="nf-draft/1 文件")
    p.add_argument("--op", required=True, choices=["insert", "update", "delete", "move"])
    p.add_argument("--block", help="块 JSON（insert/update）")
    p.add_argument("--block-id", help="目标块 id（update/delete/move）")
    p.add_argument("--index", type=int, help="insert/move 的目标下标")
    p.add_argument("--out", help="结果落点（缺省只输出）")
    p = leaf(draft_sub, "assemble", "Quick 闭环：draft → spec 投影 → plan → assemble", draft_cmd.cmd_assemble)
    p.add_argument("--draft", required=True, help="nf-draft/1 文件")
    p.add_argument("--out", help="Markdown 输出文件（缺省只输出 JSON）")
    p = leaf(draft_sub, "spec", "草稿 → nf-md-spec/1（按标题分节、按块建槽）", draft_cmd.cmd_spec)
    p.add_argument("--draft", required=True, help="nf-draft/1 文件")
    p.add_argument("--out", help="spec 输出文件（缺省只输出）")
    p = leaf(draft_sub, "index", "重建 drafts/index.json（可重建；不改 project）", draft_cmd.cmd_index)
    p.add_argument("--root", required=True, help="数据目录（包含 drafts/）")

    # ---------------------------------------------------------------- agent
    agent = sub.add_parser("agent", help="Agent 白箱计划：检查 schema/权限，不执行工具")
    _add_json_flag(agent)
    agent_sub = agent.add_subparsers(dest="agent_cmd", required=True, parser_class=NfParser)
    p = leaf(agent_sub, "check", "检查 nf-agent-plan/1 的逐步决策", agent_cmd.cmd_check)
    p.add_argument("--plan", required=True, help="nf-agent-plan/1 文件")
    p.add_argument("--edition", choices=["daily", "pro"], default="daily")
    p.add_argument("--approve", help="已批准的步骤 id，逗号分隔（R2–R4）")
    p.add_argument("--policy", help="nf-policy/1（只能收紧）")
    p.add_argument("--meta-root", help="已安装自定义工具的 registry 根（默认 ~/.ninfenz/meta）")
    p = leaf(agent_sub, "run", "执行 allow 步骤；ask 停等批准；deny 拒绝", agent_cmd.cmd_run)
    p.add_argument("--plan", required=True, help="nf-agent-plan/1 文件")
    p.add_argument("--edition", choices=["daily", "pro"], default="daily")
    p.add_argument("--approve", help="已批准的步骤 id，逗号分隔（R2–R4）")
    p.add_argument("--dry-run", action="store_true", help="只判定，不调用 op")
    p.add_argument("--policy", help="nf-policy/1（只能收紧）")
    p.add_argument("--max-steps", type=int, help="本次最多执行几步（默认取计划预算，硬上限 50）")
    p.add_argument("--stop-after", type=int, help="执行若干步后暂停（断点续跑用）")
    p.add_argument("--resume-from", type=int, default=0, help="从第 N 步继续（0 基）")
    p.add_argument("--meta-root", help="已安装自定义工具的 registry 根（默认 ~/.ninfenz/meta）")

    # ---------------------------------------------------------------- meta (v5)
    meta = sub.add_parser("meta", help="v5 元能力：定义/编译/预览/安装/回滚/运行（离线；数据不是代码）")
    _add_json_flag(meta)
    meta_sub = meta.add_subparsers(dest="meta_cmd", required=True, parser_class=NfParser)

    def add_root(p):
        p.add_argument("--root", help="registry 根目录（默认 NF_META_ROOT 或 ~/.ninfenz/meta）")
        return p

    p = add_root(leaf(meta_sub, "validate", "校验并编译一个元对象", meta_cmd.cmd_validate))
    p.add_argument("--kind", required=True, choices=["block", "transform", "recipe", "tool", "layout", "policy", "eval", "skill", "outline"])
    p.add_argument("--spec", required=True)

    p = add_root(leaf(meta_sub, "compile", "编译并输出 nf-meta-compiled/1", meta_cmd.cmd_compile))
    p.add_argument("--kind", required=True, choices=["block", "transform", "recipe", "tool", "layout", "policy", "eval", "skill", "outline"])
    p.add_argument("--spec", required=True)
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "preview", "编译并输出预览", meta_cmd.cmd_preview))
    p.add_argument("--kind", required=True, choices=["block", "transform", "recipe", "tool", "layout", "policy", "eval", "skill", "outline"])
    p.add_argument("--spec", required=True)
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "install", "编译并安装到本地 registry（版本化）", meta_cmd.cmd_install))
    p.add_argument("--kind", required=True, choices=["block", "transform", "recipe", "tool", "layout", "policy", "eval", "skill", "outline"])
    p.add_argument("--spec", required=True)

    p = add_root(leaf(meta_sub, "list", "列出 registry 对象/版本/active", meta_cmd.cmd_list))
    p.add_argument("--kind", choices=["block", "transform", "recipe", "tool", "layout", "policy", "eval", "skill", "outline"])

    p = add_root(leaf(meta_sub, "show", "查看一个已安装对象", meta_cmd.cmd_show))
    p.add_argument("--kind", required=True, choices=["block", "transform", "recipe", "tool", "layout", "policy", "eval", "skill", "outline"])
    p.add_argument("--id", required=True)
    p.add_argument("--version")

    p = add_root(leaf(meta_sub, "rollback", "回滚到上一个/指定版本", meta_cmd.cmd_rollback))
    p.add_argument("--kind", required=True, choices=["block", "transform", "recipe", "tool", "layout", "policy", "eval", "skill", "outline"])
    p.add_argument("--id", required=True)
    p.add_argument("--to")

    p = add_root(leaf(meta_sub, "remove", "删除一个版本（active 自动回退）", meta_cmd.cmd_remove))
    p.add_argument("--kind", required=True, choices=["block", "transform", "recipe", "tool", "layout", "policy", "eval", "skill", "outline"])
    p.add_argument("--id", required=True)
    p.add_argument("--version")

    p = add_root(leaf(meta_sub, "verify", "复核 registry 内 spec/compiled digest", meta_cmd.cmd_verify))
    p = add_root(leaf(meta_sub, "rebuild", "从 objects/ 重建 index", meta_cmd.cmd_rebuild))

    p = add_root(leaf(meta_sub, "pack", "导出 nf-meta-pack/1", meta_cmd.cmd_pack))
    p.add_argument("--id", required=True)
    p.add_argument("--version", default="1.0.0")
    p.add_argument("--only", action="append", help="只打包指定 id 或 kind/id（可多次）")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "import", "导入 nf-meta-pack/1（逐项验 digest）", meta_cmd.cmd_import))
    p.add_argument("--pack", required=True)
    p.add_argument("--no-activate", action="store_true")

    p = add_root(leaf(meta_sub, "block-render", "渲染一个块实例（md/html/docx 模板）", meta_cmd.cmd_block_render))
    p.add_argument("--spec", required=True)
    p.add_argument("--values", help="JSON object")
    p.add_argument("--values-file")
    p.add_argument("--blocks", action="store_true", help="输出展开后的内置块")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "block-expand", "把草稿里的自定义块展开成内置块", meta_cmd.cmd_block_expand))
    p.add_argument("--draft", required=True)
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "transform-apply", "生成 suggestion；--apply 走 core suggestion-apply", meta_cmd.cmd_transform_apply))
    p.add_argument("--spec", required=True)
    p.add_argument("--draft", required=True)
    p.add_argument("--block", required=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "recipe-preview", "编译配方为 plan 并给 digest/步骤", meta_cmd.cmd_recipe_preview))
    p.add_argument("--spec", required=True)
    p.add_argument("--graph", required=True)
    p.add_argument("--artifact", help="可选 spec 产物")
    p.add_argument("--plan", action="store_true", help="附带完整 plan")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "recipe-ab", "同一 graph/spec 下两版配方 A/B", meta_cmd.cmd_recipe_ab))
    p.add_argument("--a", required=True)
    p.add_argument("--b", required=True)
    p.add_argument("--graph", required=True)
    p.add_argument("--artifact")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "outline-solve", "按大纲语法生成候选/评分；--apply N 应用候选", meta_cmd.cmd_outline_solve))
    p.add_argument("--spec", required=True)
    p.add_argument("--draft", required=True)
    p.add_argument("--max-candidates", type=int, default=3)
    p.add_argument("--apply", type=int, help="应用第 N 个候选（1 基）")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "layout-render", "同一布局树 → html/print 输入", meta_cmd.cmd_layout_render))
    p.add_argument("--spec", required=True)
    p.add_argument("--draft", required=True)
    p.add_argument("--format", choices=["tree", "html", "print"], default="tree")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "eval-run", "按 nf-eval/1 跑离线指标；可对比基线", meta_cmd.cmd_eval_run))
    p.add_argument("--spec", required=True)
    p.add_argument("--target", help="transform spec（任务 input → 变换输出）")
    p.add_argument("--outputs", help="task_id→文本 JSON")
    p.add_argument("--baseline", help="nf-eval-result/1")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "policy-check", "在基础决策上应用 nf-policy/1（只收紧）", meta_cmd.cmd_policy_check))
    p.add_argument("--spec", required=True)
    p.add_argument("--tool", required=True)
    p.add_argument("--ops", help="逗号分隔")
    p.add_argument("--scopes", help="逗号分隔")
    p.add_argument("--risk", default="R0", choices=["R0", "R1", "R2", "R3", "R4"])
    p.add_argument("--base", default="allow", choices=["allow", "ask", "deny"])
    p.add_argument("--log", help="追加一行 JSON 日志")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "skill-check", "按 skill.output_schema 校验输出", meta_cmd.cmd_skill_check))
    p.add_argument("--spec", required=True)
    p.add_argument("--output", help="JSON object")
    p.add_argument("--output-file")

    p = add_root(leaf(meta_sub, "skill-port-route", "只读：读取 skill 包的 nf-provider.json contracts+provider，交给 core port-route 路由（不执行技能代码）", meta_cmd.cmd_skill_port_route))
    p.add_argument("--pack", required=True, metavar="FILE", help="export format=skill 生成的 skill zip")
    p.add_argument("--contract", required=True, metavar="CONTRACT", help="要验证可路由到的结果合同")
    p.add_argument("--available", default=None, metavar="C1,C2", help="可选：已可用的合同（逗号分隔），用于满足 provider.requires")

    p = add_root(leaf(meta_sub, "tool-dry-run", "逐 op 判定 allow/ask/deny，不执行", meta_cmd.cmd_tool_dry_run))
    p.add_argument("--spec", required=True)
    p.add_argument("--input")
    p.add_argument("--input-file")
    p.add_argument("--approve", action="store_true")
    p.add_argument("--out")

    p = add_root(leaf(meta_sub, "tool-run", "执行 nf-tool-spec（逐 op；R2+ 需 --approve）", meta_cmd.cmd_tool_run))
    p.add_argument("--spec", required=True)
    p.add_argument("--input")
    p.add_argument("--input-file")
    p.add_argument("--approve", action="store_true")
    p.add_argument("--out")

    # ---------------------------------------------------------------- dev (Pro)
    dev = sub.add_parser("dev", help="Pro 开发者面：Op Explorer / run_op（Daily 不显示）")
    _add_json_flag(dev)
    dev_sub = dev.add_subparsers(dest="dev_cmd", required=True, parser_class=NfParser)
    p = leaf(dev_sub, "ops", "列出全部 op（可按 side_effect/名称过滤）", dev_cmd.cmd_ops)
    p.add_argument("--side-effect", choices=["none", "fs_write", "unknown"])
    p.add_argument("--grep", help="op 名包含")
    p = leaf(dev_sub, "run", "执行一个 op（R3/R4 需 --approve）", dev_cmd.cmd_run)
    p.add_argument("--op", required=True)
    p.add_argument("--input", help="请求 JSON 字符串")
    p.add_argument("--input-file", help="请求 JSON 文件")
    p.add_argument("--approve", action="store_true", help="本次批准 R3/R4")
    p = leaf(dev_sub, "plan-exec", "执行 closure 计划：core_op 步骤顺序执行；写步骤需逐桶 --allow-bucket + --approve + capability grant；stale 计划拒绝执行", dev_cmd.cmd_plan_exec)
    p.add_argument("--plan", required=True, help="nf-port-closure-plan/1 JSON 文件")
    p.add_argument("--requests", required=True, help="按 step id 键控的请求 JSON 文件")
    p.add_argument("--resume-from", dest="resume_from", metavar="RESULT", help="上次 plan-exec 的结果 JSON（nf-port-plan-exec/1 或其信封）：校验 plan_digest 与请求摘要后跳过已成功步骤，只重跑停止步骤与剩余步骤")
    p.add_argument("--root", help="资产账本根（可选）")
    p.add_argument("--providers", help="额外 provider JSON 文件（可选，数组）")
    p.add_argument("--contracts", help="额外 contract JSON 文件（可选，数组）")
    p.add_argument("--allow-bucket", action="append", default=[], metavar="BUCKET", help="允许执行的写能力桶（可重复，逐桶显式）")
    p.add_argument("--approve", action="store_true", help="本次显式批准写步骤")
    p.add_argument("--bundles", help="插件 bundle 根（默认 plugin_lifecycle 默认目录）")
    p.add_argument("--plugin-dir", action="append", default=[], metavar="STEP=DIR", help="插件步骤的沙箱目录（可重复）")
    p.add_argument("--skill-command", action="append", default=[], metavar="STEP=COMMAND_ID", help="skill 步骤映射到数据根下已声明并 enable 的 nf-external-command/1 外部命令（可重复；stdin/stdout schema 与超时由该清单约束，run 记录留痕；仍需 --approve）")
    p.add_argument("--plugin-contract", action="append", default=[], metavar="STEP=CONTRACT", help="插件步骤使用的合同（可选；缺省要求唯一交集）")
    p.add_argument("--granted-permissions", dest="granted_permissions", default=None, metavar="P1,P2", help="已授权权限（逗号分隔，用于插件可用性判定）")
    p.add_argument("--reenter-asset", action="append", default=[], metavar="STEP", help="显式 opt-in：把该插件步骤成功结果回灌为 candidate 资产（需 --allow-bucket edit + --approve + edit grant；可重复）")
    p = leaf(dev_sub, "plan-sweep", "只读：失效扫描：扫描目录内保存的路由计划（closure/template/order/batch），按当前 provider/台账重算并报告 stale 与 refreshed_plan；--repeat N --interval S 有界轮询（不写回、不常驻）", dev_cmd.cmd_plan_sweep)
    p.add_argument("--dir", required=True, help="保存路由 plan JSON 的目录（非递归）")
    p.add_argument("--root", help="资产账本根（可选）")
    p.add_argument("--providers", help="额外 provider JSON 文件（可选，数组）")
    p.add_argument("--contracts", help="额外 contract JSON 文件（可选，数组）")
    p.add_argument("--inputs", help="模板/订单/批次计划输入映射 JSON 文件（{文件名: {template|order|batch+orders}}）")
    p.add_argument("--cache", metavar="FILE", help="可选：stale 结果缓存文件（加速重复/轮询 sweep；键含 plan、root、providers、contracts、inputs 与 core 二进制/accepted+canonical 台账指纹，运行态变化即重算）")
    p.add_argument("--repeat", type=int, default=1, help="重复扫描次数（默认 1；0=持续轮询直到 Ctrl+C；!=1 输出 nf-port-plan-sweep-batch/1）")
    p.add_argument("--interval", type=float, default=0.0, help="两次扫描之间等待秒数（默认 0）")
    p = leaf(dev_sub, "plan-refresh", "写：把陈旧路由计划的 refreshed_plan 落盘（需 --approve；不覆盖既有文件）", dev_cmd.cmd_plan_refresh)
    p.add_argument("--dir", required=True, help="保存路由 plan JSON 的目录（非递归）")
    p.add_argument("--out", required=True, help="输出目录（写 <文件名>.refreshed.json）")
    p.add_argument("--approve", action="store_true", help="显式同意写入刷新后的计划文件")
    p.add_argument("--root", help="资产账本根（可选）")
    p.add_argument("--providers", help="额外 provider JSON 文件（可选，数组）")
    p.add_argument("--contracts", help="额外 contract JSON 文件（可选，数组）")
    p.add_argument("--inputs", help="模板/订单/批次计划输入映射 JSON 文件（可选）")
    p.add_argument("--cache", metavar="FILE", help="可选：stale 结果缓存文件（复用/更新 sweep 结果；命中时不重算 port-plan-stale）")
    pw = dev_sub.add_parser("plan-watch", help="后台 stale 监听守护（nf-port-plan-watch/1）：start 启动 detached worker 周期 sweep（--approve+--out 时把 stale 计划的 refreshed_plan 写入不存在的文件）、status 只读查看、stop 通过停止旗标退出；状态/日志/缓存落在 --state 目录")
    _add_json_flag(pw)
    pw_sub = pw.add_subparsers(dest="plan_watch_cmd", required=True, parser_class=NfParser)
    p = leaf(pw_sub, "start", "写：启动 detached 守护进程，周期扫描路由计划目录；--approve --out OUT 时写 refreshed_plan（不覆盖既有文件）；返回 pid 与初始状态", dev_cmd.cmd_plan_watch_start)
    p.add_argument("--dir", required=True, help="保存路由 plan JSON 的目录（非递归）")
    p.add_argument("--state", required=True, help="守护状态目录（state.json/request.json/watch.log/stale-cache.json/stop）")
    p.add_argument("--out", help="刷新计划输出目录（写 <stem>.refreshed.json；需同时 --approve）")
    p.add_argument("--approve", action="store_true", help="显式同意守护进程把 stale 计划的 refreshed_plan 写入 --out（不覆盖既有文件）")
    p.add_argument("--interval", type=float, default=1.0, help="两轮扫描间隔秒数（必须 > 0）")
    p.add_argument("--cycles", type=int, default=0, help="扫描轮数（默认 0 = 直到 stop）")
    p.add_argument("--root", help="资产账本根（可选）")
    p.add_argument("--providers", help="额外 provider JSON 文件（可选，数组）")
    p.add_argument("--contracts", help="额外 contract JSON 文件（可选，数组）")
    p.add_argument("--inputs", help="模板/订单/批次计划输入映射 JSON 文件（可选）")
    p.add_argument("--execute", action="store_true", help="显式 opt-in：每轮刷新后执行 stale 计划的 refreshed_plan 一次（需 --approve --out --requests-dir；写步骤需逐桶 --allow-bucket + 启动进程的 NF_CAPABILITY_GRANT；每个 (刷新计划+请求) 摘要只执行一次，结果与错误存 <state>/executions）")
    p.add_argument("--requests-dir", dest="requests_dir", metavar="DIR", help="每个计划文件对应 <stem>.requests.json 的请求映射目录（需 --execute）")
    p.add_argument("--allow-bucket", action="append", default=[], metavar="BUCKET", help="自动执行允许的写能力桶（可重复；需 --execute；缺授权就失败并记录，不静默跳过）")
    p = leaf(pw_sub, "status", "只读：查看守护状态（nf-port-plan-watch-status/1：alive + state.json 内容）", dev_cmd.cmd_plan_watch_status)
    p.add_argument("--state", required=True, help="守护状态目录")
    p = leaf(pw_sub, "stop", "写：写停止旗标等待守护退出（超时后强制终止），返回 was_alive/forced/state", dev_cmd.cmd_plan_watch_stop)
    p.add_argument("--state", required=True, help="守护状态目录")
    p.add_argument("--timeout", type=float, default=5.0, help="等待优雅退出秒数（默认 5）")
    p = leaf(pw_sub, "run", "内部：前台运行守护循环（由 start 以 detached 进程调用；也可手工前景运行）", dev_cmd.cmd_plan_watch_run)
    p.add_argument("--state", required=True, help="守护状态目录（需已有 start 写入的 request.json）")
    p.add_argument("--once", action="store_true", help="只执行一轮后退出（OS 计划任务触发用；清理残留 stop 旗标并保留执行去重记忆）")
    p.add_argument("--forever", action="store_true", help="忽略 request 的 cycles 持续轮询直到 stop（logon/boot 自启动任务用；清理残留 stop 旗标，保留执行去重记忆与缓存）")
    p = leaf(pw_sub, "task", "周期任务描述符：从 <state>/request.json 生成 nf-port-plan-watch-task/1（每次触发运行 plan-watch run --state DIR --once）；--write 写启动脚本与 task.json，--apply 再调用 schtasks（Windows）或 crontab（POSIX）注册", dev_cmd.cmd_plan_watch_task)
    p.add_argument("--state", required=True, help="已有 request.json 的守护状态目录")
    p.add_argument("--every", type=int, default=10, help="周期数（默认 10；minute 1..59，hour 1..23；logon/boot 忽略）")
    p.add_argument("--unit", choices=["minute", "hour", "logon", "startup", "boot"], default="minute", help="周期单位（默认 minute；logon=Windows ONLOGON 任务（需权限），startup=Windows 启动文件夹（无需提权），boot=POSIX @reboot；后三者用 run --forever 常驻）")
    p.add_argument("--name", help="任务名（默认 NFPortWatch-<state 路径 hash12>；只允许字母数字 _ . -）")
    p.add_argument("--write", action="store_true", help="写启动脚本到 <state>/run-watch.cmd|.sh 与 task.json（不注册 OS 任务）")
    p.add_argument("--apply", action="store_true", help="写启动脚本并调用 schtasks（Windows）/crontab（POSIX）注册；会修改当前用户的 OS 计划任务")
    p.add_argument("--remove", action="store_true", help="从 <state>/task.json 读取已保存描述符并移除 OS 任务（schtasks /Delete 或删除 crontab 标记行）；找不到任务时 already_absent=true")
    tool = dev_sub.add_parser("tool", help="Pro 自定义工具声明：校验（不执行）")
    _add_json_flag(tool)
    tool_sub = tool.add_subparsers(dest="tool_cmd", required=True, parser_class=NfParser)
    p = leaf(tool_sub, "validate", "校验 nf-tool-spec/1（ops 必须已登记）", dev_cmd.cmd_tool_validate)
    p.add_argument("--spec", required=True)
    p = leaf(tool_sub, "run", "执行一个 nf-tool-spec（逐 op；R2+ 需 --approve）", dev_cmd.cmd_tool_run)
    p.add_argument("--spec", required=True)
    p.add_argument("--input", help="请求 JSON（所有 op 共用）")
    p.add_argument("--approve", action="store_true")
    block = dev_sub.add_parser("block", help="Pro 自定义块声明：校验（不执行）")
    _add_json_flag(block)
    block_sub = block.add_subparsers(dest="block_cmd", required=True, parser_class=NfParser)
    p = leaf(block_sub, "validate", "校验 nf-block-spec/1（不覆盖内置块）", dev_cmd.cmd_block_validate)
    p.add_argument("--spec", required=True)
    trans = dev_sub.add_parser("transform", help="Pro 文本变换声明：校验（不执行）")
    _add_json_flag(trans)
    trans_sub = trans.add_subparsers(dest="transform_cmd", required=True, parser_class=NfParser)
    p = leaf(trans_sub, "validate", "校验 nf-transform/1（只产 suggestion）", dev_cmd.cmd_transform_validate)
    p.add_argument("--spec", required=True)
    policy = dev_sub.add_parser("policy", help="Pro 策略声明：校验（不提权）")
    _add_json_flag(policy)
    policy_sub = policy.add_subparsers(dest="policy_cmd", required=True, parser_class=NfParser)
    p = leaf(policy_sub, "validate", "校验 nf-policy/1（规则不重复）", dev_cmd.cmd_policy_validate)
    p.add_argument("--spec", required=True)
    layout = dev_sub.add_parser("layout", help="布局声明：校验（页面/边距/字体）")
    _add_json_flag(layout)
    layout_sub = layout.add_subparsers(dest="layout_cmd", required=True, parser_class=NfParser)
    p = leaf(layout_sub, "validate", "校验 nf-layout-spec/1", dev_cmd.cmd_layout_validate)
    p.add_argument("--spec", required=True)
    ev = dev_sub.add_parser("eval", help="评估集：校验（任务/指标/通过线）")
    _add_json_flag(ev)
    ev_sub = ev.add_subparsers(dest="eval_cmd", required=True, parser_class=NfParser)
    p = leaf(ev_sub, "validate", "校验 nf-eval/1", dev_cmd.cmd_eval_validate)
    p.add_argument("--spec", required=True)
    audit = dev_sub.add_parser("audit", help="Audit Console：审计 op 列表/执行（Pro）")
    _add_json_flag(audit)
    audit_sub = audit.add_subparsers(dest="audit_cmd", required=True, parser_class=NfParser)
    leaf(audit_sub, "list", "列出 audit/evidence/claim/trust/contract/ccos op", dev_cmd.cmd_audit_ops)
    p = leaf(audit_sub, "run", "执行审计 op（R3/R4 需 --approve）", dev_cmd.cmd_audit_run)
    p.add_argument("--op", required=True)
    p.add_argument("--input", help="请求 JSON 字符串")
    p.add_argument("--input-file", help="请求 JSON 文件")
    p.add_argument("--approve", action="store_true")
    schema = dev_sub.add_parser("schema", help="Schema Browser：列出/查看契约")
    _add_json_flag(schema)
    schema_sub = schema.add_subparsers(dest="schema_cmd", required=True, parser_class=NfParser)
    leaf(schema_sub, "list", "列出全部 schema", dev_cmd.cmd_schema_list)
    p = leaf(schema_sub, "show", "输出一个 schema 的 JSON", dev_cmd.cmd_schema_show)
    p.add_argument("--name", required=True)

    # ---------------------------------------------------------------- quick
    p = leaf(sub, "quick", "一句话/素材 → 草稿 → Markdown（无 AI，离线）", quick_cmd.cmd_quick)
    p.add_argument("--text", help="素材文本")
    p.add_argument("--file", help="素材文件；- 表示 stdin")
    p.add_argument("--title", help="草稿标题")
    p.add_argument("--out", help="Markdown 输出文件")

    # ---------------------------------------------------------------- address (V6-07)
    address = sub.add_parser("address", help="V6-07 对象地址：resolve / alias-add / index（只读；nf://…）")
    _add_json_flag(address)
    address.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根：--root > NFSTUDIO_HOME > LOCALAPPDATA/NFStudio")
    address_sub = address.add_subparsers(dest="address_cmd", required=True, parser_class=NfParser)
    p = leaf(address_sub, "resolve", "按 nf:// 地址解析对象（只读；state 六态 result）", address_cmd.cmd_address_resolve)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("address", metavar="nf_uri")
    p = leaf(address_sub, "alias-add", "登记地址别名（只增不删；旧→新 moved successor）", address_cmd.cmd_address_alias_add)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--from", dest="from_address", required=True, metavar="NF_URI")
    p.add_argument("--to", dest="to_address", required=True, metavar="NF_URI")
    p.add_argument("--reason", default="identity moved")
    p.add_argument("--at", default=None)
    p.add_argument("--by", default="user")
    p = leaf(address_sub, "index", "列出 store 中全部可寻址地址（只读）", address_cmd.cmd_address_index)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # ---------------------------------------------------------------- recipe card (V6-08)
    recipe = sub.add_parser("recipe", help="V6-08 做法卡：recipe card（只读派生）/ recipe start（走 order-new 建 draft）")
    _add_json_flag(recipe)
    recipe.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    recipe_sub = recipe.add_subparsers(dest="recipe_cmd", required=True, parser_class=NfParser)
    p = leaf(recipe_sub, "card", "只读做法卡（nf-recipe-card/1，含 digest/gaps/signals）", recipe_card_cmd.cmd_recipe_card)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recipe", metavar="recipe.json|recipe_id")
    p.add_argument("--spec", help="nf-md-spec/1 路径（解析 refs.spec）")
    p.add_argument("--graph", help="nf-pipeline-graph/2 路径（解析 refs.graph）")
    p.add_argument("--runs", help="运行记录 JSON 数组 [{run_id, ok, duration_ms, error_code}]")
    p.add_argument("--example", help="example JSON {name, input:{slot:text}, expected_output_digest}")
    p.add_argument("--example-results", dest="example_results", help="example 结果证据 JSON 数组")
    p.add_argument("--owner", help="owner JSON {team, contact}")
    p.add_argument("--now", default=None)
    p.add_argument("--expected-source-digest", dest="expected_source_digest", default=None)
    p = leaf(recipe_sub, "start", "「跑这个」正门：recipe → order-new 建 draft（不 release/run）", recipe_card_cmd.cmd_recipe_start)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recipe", metavar="recipe.json|recipe_id")
    p.add_argument("--spec", help="nf-md-spec/1（带上则按 slots 预填 inputs，digest=null 待准备）")
    p.add_argument("--title")
    p.add_argument("--order-id", dest="order_id")
    p.add_argument("--at")
    p.add_argument("--actor", default="user")
    p.add_argument("--form", dest="delivery_form", help="V6-29：所选交付形态 id（注册表；省略=显式 legacy 兼容旧调用方）")
    p.add_argument("--form-version", dest="form_version")

    # ---------------------------------------------------------------- recipe reflow (V6-11)
    rf = recipe_sub.add_parser("reflow", help="V6-11 产出→做法回槽向导：start / show / decide / select / check / apply / list（同 core reflow-*）")
    _add_json_flag(rf)
    rf.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    rf_sub = rf.add_subparsers(dest="reflow_cmd", required=True, parser_class=NfParser)
    p = leaf(rf_sub, "start", "从 completed run 的块化真实交付物起步：源门 + 块快照 + 新草案（draft 存 <root>/reflows）", reflow_cmd.cmd_reflow_start)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--run", default="latest", help="latest | run_id | run_dir（缺省最新 completed run）")
    p.add_argument("--sdir", help="显式 nf-sdir/1 块文档（缺省把交付物正文 sdir-import 成块源）")
    p.add_argument("--iade-home", dest="iade_home", help="IADE 数据根（与 --document 一起用 iade-open 取块）")
    p.add_argument("--document", help="IADE 文档 id（配 --iade-home）")
    p.add_argument("--compare-rule", dest="compare_rule", choices=["exact_bytes", "canonical_json"], default=None, help="回放比对规则（缺省 exact_bytes）")
    p = leaf(rf_sub, "show", "查看已保存回槽草案（同 core reflow-show；只读）", reflow_cmd.cmd_reflow_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("reflow_id", metavar="rfl_id")
    p = leaf(rf_sub, "select", "解析选区：block → 原文/hash；range（UTF-16 start..end）→ 精确切片（只读）", reflow_cmd.cmd_reflow_select)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("reflow_id", metavar="rfl_id")
    p.add_argument("--block", help="源块 block_id")
    p.add_argument("--start", type=int, help="范围选区起点（UTF-16，含）")
    p.add_argument("--end", type=int, help="范围选区终点（UTF-16，不含）")
    p.add_argument("--selector", help="完整 selector JSON（block/range）")
    p = leaf(rf_sub, "decide", "给一个源块定角色（slot/fixed/asset/rule/omit）与定义 → 新 draft digest", reflow_cmd.cmd_reflow_decide)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("reflow_id", metavar="rfl_id")
    p.add_argument("--block", help="源块 block_id")
    p.add_argument("--selector", help="完整 selector JSON（缺省用 --block 的整块选择器；范围用 --start/--end）")
    p.add_argument("--start", type=int, help="范围选区起点（UTF-16）")
    p.add_argument("--end", type=int, help="范围选区终点（UTF-16）")
    p.add_argument("--role", help="slot/fixed/asset/rule/omit（别名 variable/constant/reuse/constraint/discard 会归一）")
    p.add_argument("--append", action="store_true", help="保留同块其它选区（range 分区时用）；缺省替换该块全部决定")
    p.add_argument("--remove-block", dest="remove_block", help="移除该块的全部决定")
    p.add_argument("--slot-id", dest="slot_id", help="slot: SLT-xx（缺省取下一个未用编号）")
    p.add_argument("--name", help="slot: 名称（必填；重名拒）")
    p.add_argument("--kind", help="slot: text/list/table/code/json（缺省 text）")
    p.add_argument("--required", choices=["true", "false"], default=None, help="slot: 是否必填（缺省 true）")
    p.add_argument("--example", help="slot: 样例（必须等于原片段文本；缺省取原片段）")
    p.add_argument("--constraints", help="slot: 约束 JSON 数组 [{op,value}]")
    p.add_argument("--budget-max-chars", dest="budget_max_chars", type=int, help="slot: budget.max_chars")
    p.add_argument("--asset-kind", dest="asset_kind", help="asset: text/file/image/fragment/quote")
    p.add_argument("--asset-name", dest="asset_name", help="asset: 名称")
    p.add_argument("--license", default=None, help="asset: 许可（可空但显式，缺省空串）")
    p.add_argument("--source-label", dest="source_label", default=None, help="asset: 来源标签（可空但显式，缺省空串）")
    p.add_argument("--landing", choices=["slot_constraint", "slot_acceptance", "spec_acceptance"], help="rule: 落点")
    p.add_argument("--applies-to", dest="applies_to", help="rule: SLT-xx 或 *")
    p.add_argument("--constraint", help="rule: 可验约束 JSON {op,value}（slot_constraint 必填）")
    p.add_argument("--constraint-op", dest="constraint_op", help="rule: 约束 op（配 --constraint-value）")
    p.add_argument("--constraint-value", dest="constraint_value", help="rule: 约束 value（先按 JSON 解析，否则字符串）")
    p.add_argument("--severity", choices=["error", "warn"], help="rule: acceptance 严重级（缺省 error）")
    p.add_argument("--reason", help="omit: 丢弃原因（必填）")
    p = leaf(rf_sub, "check", "校验覆盖/角色/槽位/资产/规则/provenance + 用原样例输入回放比 digest；verified 才可 apply", reflow_cmd.cmd_reflow_check)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("reflow_id", metavar="rfl_id")
    p.add_argument("--from-library", dest="from_library", action="store_true", help="用库里已保存的 template.md 回放（改固定原文 → differs）")
    p = leaf(rf_sub, "apply", "显式确认后把 verified 草案落成新 recipe/spec/template/graph/asset/rules（不覆盖旧对象；幂等）", reflow_cmd.cmd_reflow_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("reflow_id", metavar="rfl_id")
    p.add_argument("--confirm", action="store_true", help="显式确认写库（缺则不写，NF-RFL-009）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, help="只落盘与 check 同一 reflow_digest 的 verified 草案")
    p = leaf(rf_sub, "list", "列出 <root>/reflows 下的回槽草案（只读）", reflow_cmd.cmd_reflow_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # ---------------------------------------------------------------- recipe induce (V6-12)
    ind = recipe_sub.add_parser("induce", help="V6-12 样例→做法反推向导：start / show / accept / reject / edit / check / apply / list（同 core induction-*）")
    _add_json_flag(ind)
    ind.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    ind_sub = ind.add_subparsers(dest="induce_cmd", required=True, parser_class=NfParser)
    p = leaf(ind_sub, "start", "从 1–N 份样张（Markdown / nf-sdir）归一 AST 并生成候选草案（存 <root>/inductions）", induce_cmd.cmd_induce_start)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("samples", nargs="+", metavar="sample.md|sample.json")
    p.add_argument("--title", default=None, help="草案标题（缺省取首份样例名）")
    p = leaf(ind_sub, "show", "查看已保存样例反推草案（只读，同 core induction-show）", induce_cmd.cmd_induce_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("induction_id", metavar="rind_id")
    p = leaf(ind_sub, "accept", "接受候选（可多个 cid）；状态 accepted（已编辑的保持 edited）", induce_cmd.cmd_induce_accept)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("induction_id", metavar="rind_id")
    p.add_argument("cids", nargs="+", metavar="cid")
    p = leaf(ind_sub, "reject", "丢弃候选（保留在草案审计、不进 final）", induce_cmd.cmd_induce_reject)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("induction_id", metavar="rind_id")
    p.add_argument("cids", nargs="+", metavar="cid")
    p = leaf(ind_sub, "edit", "编辑候选 proposal 字段（kind 不可改；保留 original_proposal + diff）", induce_cmd.cmd_induce_edit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("induction_id", metavar="rind_id")
    p.add_argument("cid", metavar="cid")
    p.add_argument("--proposal", default=None, help="完整 proposal 对象 JSON（替换当前 proposal）")
    p.add_argument("--name", default=None, help="slot/term: 名称/label")
    p.add_argument("--kind", default=None, help="slot: text/list/table/code/json")
    p.add_argument("--required", choices=["true", "false"], default=None, help="slot: required")
    p.add_argument("--examples", default=None, help='slot: JSON 数组，如 \'["示例A","示例B"]\'')
    p.add_argument("--slot-id", dest="slot_id", default=None, help="slot: SLT-xx")
    p.add_argument("--label", default=None, help="term: label")
    p.add_argument("--level", type=int, default=None, help="structure Header: level")
    p.add_argument("--item-count", dest="item_count", type=int, default=None, help="structure 列表: item_count")
    p.add_argument("--rows", type=int, default=None, help="structure 表格: rows")
    p.add_argument("--cols", type=int, default=None, help="structure 表格: cols")
    p.add_argument("--on", default=None, help="constraint: 目标槽位 SLT-xx")
    p.add_argument("--op", default=None, help="constraint: non_empty/max_chars/min_chars/max_tokens/pattern/starts_with/ends_with")
    p.add_argument("--value", default=None, help="constraint: value（先按 JSON 解析，否则字符串）")
    p.add_argument("--why", default=None, help="constraint/term: 观察理由")
    p.add_argument("--variants", default=None, help='term: 同义词 JSON 数组，如 \'["NSM"]\'')
    p.add_argument("--count", type=int, default=None, help="term: 出现次数（正整数）")
    p = leaf(ind_sub, "check", "复算 digest/候选语义 + 空/占位输入同形预览（shape_digest）；verified 才可 apply", induce_cmd.cmd_induce_check)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("induction_id", metavar="rind_id")
    p.add_argument("--from-library", dest="from_library", action="store_true", help="用库里已保存 template.md 重算同形（篡改 → 不一致）")
    p = leaf(ind_sub, "apply", "显式确认后把 verified 草案落成新 recipe/spec/template/graph（新 id，不覆盖旧对象；幂等）", induce_cmd.cmd_induce_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("induction_id", metavar="rind_id")
    p.add_argument("--confirm", action="store_true", help="显式确认写库（缺则不写，NF-IND-009）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, help="只落盘与 check 同一 induction_digest 的 verified 草案")
    p = leaf(ind_sub, "list", "列出 <root>/inductions 下的样例反推草案（只读）", induce_cmd.cmd_induce_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # ---------------------------------------------------------------- record (V6-13)
    rec = sub.add_parser("record", help="V6-13 录制为做法：start / step / stop / cancel / status / show / list / edit / remove / restore / recompile / check / replay / save（同 core recording-*）")
    _add_json_flag(rec)
    rec.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    rec_sub = rec.add_subparsers(dest="record_cmd", required=True, parser_class=NfParser)
    p = leaf(rec_sub, "start", "显式开启一次录制（新 recording id；基准快照入 source.base_snapshot；存 <root>/recordings/<rec_id>.json）", record_cmd.cmd_record_start)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--title", default=None, help="做法/录制标题")
    p.add_argument("--order", default=None, help="可选：关联生产单 po_...（记 source.order_ref；旧 order 不被修改）")
    p.add_argument("--revision", type=int, default=None, help="可选：读 orders/revisions/<id>/r<N>.json 快照")
    p.add_argument("--recipe", default=None, help="可选：recipe 文件或 <root>/recipes 里的 id（快照 parameter_schema）")
    p.add_argument("--slot", action="append", default=[], metavar="NAME=VALUE", help="基准槽位初值（可多次；敏感名只记 redacted 承诺）")
    p.add_argument("--param", action="append", default=[], metavar="KEY=VALUE", help="基准参数初值（VALUE 先按 JSON 解析）")
    p.add_argument("--at", default=None, help="ISO8601（确定性测试用；缺省当前 UTC）")
    p.add_argument("--nonce", default=None, help="id 种子的一部分（确定性测试用；缺省随机，重开即新 recording id）")
    p = leaf(rec_sub, "step", "执行并录制一个语义白名单动作（slot.set/slot.edit/param.set/assemble/export）；敏感字段只记 redacted", record_cmd.cmd_record_step)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p.add_argument("--action", required=True, choices=["slot.set", "slot.edit", "param.set", "assemble", "export"])
    p.add_argument("--slot", default=None, help="slot.set/slot.edit: 槽位名 [a-z0-9_-]")
    p.add_argument("--param", default=None, help="param.set: 参数名")
    p.add_argument("--value", default=None, help="slot/param 的值（param 先按 JSON 解析，否则字符串）")
    p.add_argument("--format", choices=["md", "json"], default=None, help="export: md|json（缺省 md）")
    p.add_argument("--label", default=None, help="可读 label（缺省按动作生成）")
    p = leaf(rec_sub, "status", "查看录制状态（缺省读 <root>/recordings/active.json）：● 录制中 · N 步", record_cmd.cmd_record_status)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", nargs="?", default=None, metavar="rec_id")
    p = leaf(rec_sub, "stop", "停止录制（recording → stopped，步骤冻结；清 active）", record_cmd.cmd_record_stop)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p.add_argument("--at", default=None)
    p = leaf(rec_sub, "cancel", "取消/丢弃录制（→ rejected；保留审计，不参与回放/保存）", record_cmd.cmd_record_cancel)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p = leaf(rec_sub, "show", "查看录制的步骤/脱敏登记/回放结果（只读，同 core recording-show）", record_cmd.cmd_record_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p = leaf(rec_sub, "list", "列出 <root>/recordings 下的录制草案（只读）", record_cmd.cmd_record_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(rec_sub, "edit", "改某步 label / 允许的 value（槽位值、参数值）或 export format；保留 original + diff；需重新 recompile/replay", record_cmd.cmd_record_edit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p.add_argument("seq", type=int, metavar="SEQ")
    p.add_argument("--label", default=None)
    p.add_argument("--value", default=None)
    p.add_argument("--format", choices=["md", "json"], default=None)
    p = leaf(rec_sub, "remove", "标记某步 removed（保留记录、不参与回放；必须重新校验/回放）", record_cmd.cmd_record_remove)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p.add_argument("seq", type=int, metavar="SEQ")
    p = leaf(rec_sub, "restore", "恢复被 removed 的步骤（edited 的恢复为 edited）", record_cmd.cmd_record_restore)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p.add_argument("seq", type=int, metavar="SEQ")
    p = leaf(rec_sub, "recompile", "按当前 kept 步骤/编辑后的值从基准重算期望 before/after digest 与链（显式 recompile；旧 replay 结果作废）", record_cmd.cmd_record_recompile)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p = leaf(rec_sub, "check", "只读完整性校验：digest 复算 / seq-prev-entry_digest 链 / 白名单 / 敏感脱敏 / 删除后依赖", record_cmd.cmd_record_check)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p = leaf(rec_sub, "replay", "从干净 base_snapshot 逐步重放 kept 步骤并对账 expected vs actual；最终 digest 一致才 replay_ok", record_cmd.cmd_record_replay)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p = leaf(rec_sub, "save", "显式确认后把 replay_ok 的录制保存成新 nf-recipe（新 id/version；derived_from{kind:recipe-recording}；旧对象不变；幂等）", record_cmd.cmd_record_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recording_id", metavar="rec_id")
    p.add_argument("--confirm", action="store_true", help="显式确认写库（缺省不写，NF-REC-009）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, help="只保存与 replay 同一 recording_digest 的草案")

    # ---------------------------------------------------------------- bundle (V6-10)
    bundle = sub.add_parser("bundle", help="V6-10 一键复现包：export / verify / import / rebuild（BagIt + RO-Crate + 声明式比对）")
    _add_json_flag(bundle)
    bundle.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    bundle_sub = bundle.add_subparsers(dest="bundle_cmd", required=True, parser_class=NfParser)
    p = leaf(bundle_sub, "export", "把 released 单的最新 completed run 打成 BagIt 复现包（确定性、缺件列清）", bundle_cmd.cmd_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--out", required=True, help="新包目录（必须为空或不存在；不覆盖）")
    p.add_argument("--run", default="latest", help="latest | run_id | run_dir | r1-01（v1 只支持最新 run）")
    p.add_argument("--recipe", help="显式 recipe JSON（缺省 <root>/recipes/*.json 按 order.recipe 查找）")
    p.add_argument("--spec", help="显式 nf-md-spec/1（缺省 <root>/specs/*.json 按 digest 查找）")
    p.add_argument("--graph", help="可选 nf-pipeline-graph/2（按 recipe.refs.graph.digest 核对）")
    p.add_argument("--inputs", help="order run --inputs 用过的 {slot:text} JSON")
    p.add_argument("--inventory", help="nf-can-build-inventory/1 快照（依赖闭包核对 + can_build_digest 复核）")
    p.add_argument("--include-inputs", dest="include_inputs", action="store_true", help="带上可解析的输入内容（默认行为）")
    p.add_argument("--digest-only", dest="digest_only", action="store_true", help="只记输入 digest、不装输入（进 missing[] → incomplete）")
    p.add_argument("--source-date-epoch", dest="source_date_epoch", type=int, default=None, help="R38 统一时间源（秒）；缺省取 order.updated_at 的 logical 时间")
    p = leaf(bundle_sub, "verify", "只读校验 bagit/manifest/tagmanifest/bag-info + RO-Crate + nf-repro 引用与摘要", bundle_cmd.cmd_verify)
    p.add_argument("dir", metavar="bundle_dir")
    p = leaf(bundle_sub, "import", "校验后把一单快照导入全新 data_root（幂等、冲突拒绝、绝不改包）", bundle_cmd.cmd_import)
    p.add_argument("bundle_dir", metavar="bundle_dir")
    p.add_argument("--root", required=True, help="新鲜 data_root（与包目录互不包含）")
    p = leaf(bundle_sub, "rebuild", "另一台干净 root 上一键重建：真实 assemble + assemble-run，逐输出按规则比对 digest", bundle_cmd.cmd_rebuild)
    p.add_argument("bundle_dir", metavar="bundle_dir")
    p.add_argument("--out", required=True, help="新鲜 data_root（与包目录互不包含）")
    p.add_argument("--root", dest="out", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm-gates", dest="confirm_gates", action="store_true", help="人显式确认计划里的 gate 步（不确认则停在 awaiting_gate 并失败）")

    # ---------------------------------------------------------------- lock (V6-16)
    lock = sub.add_parser("lock", help="V6-16 能力快照/依赖锁：show / verify / upgrades / change（nf-run-lock/1）")
    _add_json_flag(lock)
    lock.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    lock_sub = lock.add_subparsers(dest="lock_cmd", required=True, parser_class=NfParser)
    p = leaf(lock_sub, "show", "显示当前运行锁（packages/能力快照/lock_digest）+ 只读可用升级；旧锁不被修改", lock_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--catalog", default=None, help="nf-run-lock-catalog/1（缺省 <root>/catalog.json）")
    p.add_argument("order_id", metavar="po_id")
    p = leaf(lock_sub, "verify", "校验运行锁：digest 复算、规范化、registry/能力契约、catalog/旧内容；缺件/异内容/篡改 fail-closed", lock_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--catalog", default=None, help="nf-run-lock-catalog/1（缺省 <root>/catalog.json）")
    p.add_argument("target", metavar="po_id|lock.json", help="生产单 id（校验其当前锁）或直接给 lock.json 路径")
    p = leaf(lock_sub, "upgrades", "只读可用升级：old→new + semver（major 标 incompatible）；不改旧锁，新单才用新版本", lock_cmd.cmd_upgrades)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--catalog", default=None, help="nf-run-lock-catalog/1（缺省 <root>/catalog.json）")
    p.add_argument("order_id", metavar="po_id")
    p = leaf(lock_sub, "change", "显式换锁：--to-latest/--to-lock + --confirm + --reason；记录 old→new diff，旧锁/旧 run 保留", lock_cmd.cmd_change)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--catalog", default=None, help="nf-run-lock-catalog/1（--to-latest 用；缺省 <root>/catalog.json）")
    p.add_argument("order_id", metavar="po_id")
    lg = p.add_mutually_exclusive_group(required=True)
    lg.add_argument("--to-latest", action="store_true", help="按 catalog 最高可用版本生成新锁（只应用 semver 升级；同版本异内容拒绝自动换）")
    lg.add_argument("--to-lock", dest="to_lock", default=None, help="显式给出目标 nf-run-lock/1 JSON（order_ref 必须绑定当前生产单摘要）")
    p.add_argument("--confirm", action="store_true", help="显式确认换锁（缺省拒绝 NF-LOCK-020）")
    p.add_argument("--reason", default="", help="换锁原因（非空；写入 change 记录审计）")
    p.add_argument("--by", default="user", help="操作者（写入 change 记录）")
    p.add_argument("--at", default=None, help="ISO8601 时间（确定性测试用）")
    p.add_argument("--expected-digest", dest="expected_digest", default=None, help="可选并发保护：旧锁必须等于该 lock_digest，否则 NF-LOCK-027")

    # ---------------------------------------------------------------- recipe upgrade (V6-18)
    p = leaf(recipe_sub, "diff", "V6-18 做法版本差异（nf-recipe-diff/1）：字段/refs/parameter_schema/presets/overrides 的 path/old/new/breaking + 可复算 diff_digest", recipe_upgrade_cmd.cmd_recipe_diff)
    p.add_argument("old", metavar="old_recipe.json")
    p.add_argument("new", metavar="new_recipe.json")
    p = leaf(recipe_sub, "upgrades", "V6-18 只读升级候选 + 受影响旧单（nf-recipe-upgrades/1；旧单不自动升级，新单才用新版）", recipe_upgrade_cmd.cmd_recipe_upgrades)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--recipe", default=None, help="只看某个 recipe id")
    mig = recipe_sub.add_parser("migrate", help="V6-18 做法迁移：preview（只读）/ apply / stay / rollback-preview / rollback / list / show / verify（nf-recipe-migration/1）")
    _add_json_flag(mig)
    mig.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    mig_sub = mig.add_subparsers(dest="migrate_cmd", required=True, parser_class=NfParser)
    p = leaf(mig_sub, "preview", "只读迁移预览：impact/param_issues/blockers/can_build 预判 + 可复算 migration_digest；不写盘", recipe_upgrade_cmd.cmd_migrate_preview)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--to", required=True, help="新 recipe JSON（须已显式登记在 <root>/recipes/ 且 digest 精确一致）")
    p.add_argument("--revision", type=int, default=None, help="可选：预览指定旧 revision 快照（非当前 head 会被 blocker 拒迁移）")
    p.add_argument("--parameters", default=None, help="可选：显式新参数 JSON 或 @file（不传=沿用旧单参数；不静默丢参数）")
    p.add_argument("--plan", default=None, help="可选：nf-assembly-plan/2；给了才做 can_build + dry-run 预判")
    p.add_argument("--inventory", default=None, help="可选：nf-can-build-inventory/1（缺省 <root>/inventory.json）")
    p.add_argument("--at", default=None)
    p = leaf(mig_sub, "apply", "显式确认迁移：旧 revision 保留为快照，产新 revision（新 recipe+参数）+ applied 记录；须 --expected-preview-digest --confirm --reason", recipe_upgrade_cmd.cmd_migrate_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--to", required=True, help="新 recipe JSON（已登记快照）")
    p.add_argument("--expected-preview-digest", dest="expected_preview_digest", default=None, help="preview 返回的 migration_digest；源/单/plan 变了则 NF-MIG-013 拒应用")
    p.add_argument("--confirm", action="store_true", help="显式确认迁移（缺省 NF-MIG-014）")
    p.add_argument("--reason", default="", help="非空迁移理由（写入记录审计）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", default=None)
    p.add_argument("--revision", type=int, default=None)
    p.add_argument("--parameters", default=None, help="可选：显式新参数 JSON 或 @file（与 preview 相同才行）")
    p.add_argument("--plan", default=None, help="可选：迁移后重算 can_build/dry-run 的计划")
    p.add_argument("--inventory", default=None)
    p = leaf(mig_sub, "stay", "显式继续旧版：只写 rejected(stay) 记录；旧单/旧 recipe 零改，不写新 revision，绝不自动升级", recipe_upgrade_cmd.cmd_migrate_stay)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--to", required=True, help="新 recipe JSON（被拒绝的目标版本）")
    p.add_argument("--expected-preview-digest", dest="expected_preview_digest", default=None)
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--reason", default="")
    p.add_argument("--by", default="user")
    p.add_argument("--at", default=None)
    p.add_argument("--revision", type=int, default=None)
    p.add_argument("--parameters", default=None)
    p.add_argument("--plan", default=None)
    p.add_argument("--inventory", default=None)
    p = leaf(mig_sub, "rollback-preview", "只读回滚预览：对已 applied 的迁移记录给出反向 diff/恢复后的参数/impact + migration_digest", recipe_upgrade_cmd.cmd_migrate_rollback_preview)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("migration_id", metavar="rmg_id")
    p.add_argument("--plan", default=None)
    p.add_argument("--inventory", default=None)
    p.add_argument("--at", default=None)
    p = leaf(mig_sub, "rollback", "显式回滚：追加 reverse record + 新 revision（恢复旧 recipe/参数/refs/release_digest）；旧迁移记录保留；须 --confirm --reason", recipe_upgrade_cmd.cmd_migrate_rollback)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("migration_id", metavar="rmg_id")
    p.add_argument("--expected-preview-digest", dest="expected_preview_digest", default=None, help="可选：rollback-preview 的 migration_digest（给了就校验未过期）")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--reason", default="")
    p.add_argument("--by", default="user")
    p.add_argument("--at", default=None)
    p.add_argument("--plan", default=None)
    p.add_argument("--inventory", default=None)
    p = leaf(mig_sub, "list", "列出迁移/继续/回滚记录（只读；坏记录列 invalid）", recipe_upgrade_cmd.cmd_migrate_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order-id", dest="order_id", default=None)
    p = leaf(mig_sub, "show", "读一条迁移记录（只读；校验 schema/id/migration_digest 可复算）", recipe_upgrade_cmd.cmd_migrate_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("migration_id", metavar="rmg_id")
    p = leaf(mig_sub, "verify", "只读复核迁移记录：digest 复算、diff 重算、旧/新 order revision、回滚链与旧基线一致", recipe_upgrade_cmd.cmd_migrate_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("migration_id", metavar="rmg_id")

    # ---------------------------------------------------------------- refs (V6-19)
    refs = sub.add_parser("refs", help="V6-19 引用影响面（谁在用）：who-uses / verify / locate / save（nf-reference-impact/1）")
    _add_json_flag(refs)
    refs.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    refs_sub = refs.add_subparsers(dest="refs_cmd", required=True, parser_class=NfParser)
    p = leaf(refs_sub, "who-uses", "谁在用 target：只读扫描数据根全部已知引用来源，返回 nf-reference-impact/1（受影响列表/数量/证据/位置/coverage/unresolved）", refs_cmd.cmd_who_uses)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", default=None, metavar="kind:id", help="target（如 module:mod-x / asset:pack:key / template:tpl-x / constraint:A-01）；也可用 --kind/--id")
    p.add_argument("--kind", default=None, help="target kind（module/asset/template/constraint/recipe/spec/graph/pack/protocol/...）")
    p.add_argument("--id", dest="id", default=None, help="target id（asset 可用 --digest 单独查）")
    p.add_argument("--version", default=None, help="可选：只匹配该版本/该 revision")
    p.add_argument("--digest", default=None, help="可选：按 64hex 内容摘要匹配（asset 可按 digest 反查）")
    p.add_argument("--scope", default=None, help="constraint 作用域（spec id）；同名 acceptance 跨 spec 时必须给")
    p.add_argument("--at", default=None, help="ISO8601 时间（只回显到 generated_at，不进 report_digest）")
    p = leaf(refs_sub, "verify", "复核已保存报告：report_digest 复算 + 当前 index_digest 比对（stale 返回当前重算结果）", refs_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("report_id", nargs="?", default=None, metavar="ref_id")
    p.add_argument("--file", dest="report_file", default=None, help="直接给报告 JSON 文件（不要求已在 reference-reports）")
    p = leaf(refs_sub, "locate", "定位报告 location：V6-07 地址#指针 或 path:<root相对文件>#/<JSON Pointer>（只读，不改对象）", refs_cmd.cmd_locate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("locator", metavar="locator", help="nf://order/<id>@<rev>#/recipe 或 path:recipes/x.json#/refs/modules/0")
    p = leaf(refs_sub, "save", "把当前 fresh 报告保存到 root/reference-reports/<ref_id>.json（显式 --confirm；写 op 走 consent/capability）", refs_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", default=None, metavar="kind:id")
    p.add_argument("--kind", default=None)
    p.add_argument("--id", dest="id", default=None)
    p.add_argument("--version", default=None)
    p.add_argument("--digest", default=None)
    p.add_argument("--scope", default=None)
    p.add_argument("--out", default=None, help="可选：root 内相对路径（缺省 reference-reports/<ref_id>.json；越界 NF-REF-011）")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-REF-006）")
    p.add_argument("--at", default=None, help="ISO8601 时间（写入 saved.saved_at）")

    # ---------------------------------------------------------------- package (V6-20)
    pkg = sub.add_parser("package", help="V6-20 离线包源：source list/show · installed · show · verify · install · upgrade · uninstall · audit（nf-package-source/1）")
    _add_json_flag(pkg)
    pkg.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    pkg_sub = pkg.add_subparsers(dest="package_cmd", required=True, parser_class=NfParser)
    pk_src = pkg_sub.add_parser("source", help="本地源只读视图：list / show（folder | zip | installed[:root]）")
    _add_json_flag(pk_src)
    pk_src.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    pk_src_sub = pk_src.add_subparsers(dest="package_source_cmd", required=True, parser_class=NfParser)
    p = leaf(pk_src_sub, "list", "列本地源包：只读 folder/zip/installed；每包 id/kind/version/digest/tree/source_path/签名状态（--trust-root 复核）", package_cmd.cmd_source_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--trust-root", dest="trust_root", default=None, help="nf-trust-root/1 JSON 路径（验签/信任根）")
    p.add_argument("source", metavar="source", help="本地 folder 或 zip 路径；或 installed（配 --root 列已装区作为源）")
    p = leaf(pk_src_sub, "show", "看源内某个包详情：manifest/files/digest/signature/状态/来源；只读", package_cmd.cmd_source_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--trust-root", dest="trust_root", default=None, help="nf-trust-root/1 JSON 路径")
    p.add_argument("--version", default=None, help="包版本（缺省唯一候选或最高版本）")
    p.add_argument("source", metavar="source", help="本地 folder / zip，或 installed（配 --root）")
    p.add_argument("id", metavar="id", help="包 id")
    p = leaf(pkg_sub, "installed", "列已装包（V6-20 安装库 + V6-17 已装域包）：version/来源/签名/state；带 --source 列可用升级（只提示，不自动安装）", package_cmd.cmd_installed)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--trust-root", dest="trust_root", default=None, help="nf-trust-root/1 路径：按当前信任根重验已装签名（吊销后不再 verified）")
    p.add_argument("--source", default=None, help="可选：本地 folder/zip 源，计算 available upgrades（只读，不自动安装）")
    p = leaf(pkg_sub, "show", "看已装包详情：来源/签名/版本/digest/文件/安装记录；只读", package_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--trust-root", dest="trust_root", default=None, help="nf-trust-root/1 路径")
    p.add_argument("--version", default=None, help="已装版本（缺省当前 state=installed）")
    p.add_argument("id", metavar="id", help="包 id")
    p = leaf(pkg_sub, "verify", "验签+完整性复核：候选需要 --source；已装缺省查 --root。报告 verdict=verified|unverified|failed（只读，exit 0）", package_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--trust-root", dest="trust_root", default=None, help="nf-trust-root/1 路径（缺省则签名 unknown，不冒充 verified）")
    p.add_argument("--source", default=None, help="候选源（folder/zip）；不给则复核已装")
    p.add_argument("--version", default=None, help="版本（缺省候选唯一/已装当前）")
    p.add_argument("--at", default=None, help="checked_at 时间（只读回显）")
    p.add_argument("id", metavar="id", help="包 id")
    p = leaf(pkg_sub, "install", "从本地源验签→显式安装到本地库（--confirm；写 op：fs_write + edit + consent）；坏签/未知根/吊销/回滚/同版本异内容拒绝", package_cmd.cmd_install)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--trust-root", dest="trust_root", default=None, help="nf-trust-root/1 路径（缺省签名 unknown→拒装）")
    p.add_argument("--version", default=None, help="版本（源内唯一候选可省）")
    p.add_argument("--confirm", action="store_true", help="显式确认写安装库（缺省 NF-PKG-010）")
    p.add_argument("--at", default=None, help="ISO8601 时间（记录 installed.at/audit.at）")
    p.add_argument("--by", default=None, help="操作者（缺省 local-user）")
    p.add_argument("--repo", default=None, help="NF 仓库根（重建派生视图 packages/local_repo 供 workbench 消费；缺省 cwd）")
    p.add_argument("source", metavar="source", help="本地 folder / zip 路径")
    p.add_argument("id", metavar="id", help="包 id")
    p = leaf(pkg_sub, "upgrade", "显式升级已装包到本地源里的更高版本（--confirm）；保留旧版本与旧安装记录；旧单/旧锁不变（需显式 nf lock change）", package_cmd.cmd_upgrade)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--trust-root", dest="trust_root", default=None, help="nf-trust-root/1 路径")
    p.add_argument("--version", default=None, help="目标版本（缺省取源内高于当前版本的最高候选）")
    p.add_argument("--source", required=True, default=None, help="本地 folder / zip 源（含更高版本候选）")
    p.add_argument("--confirm", action="store_true", help="显式确认升级（缺省 NF-PKG-010）")
    p.add_argument("--at", default=None, help="ISO8601 时间")
    p.add_argument("--by", default=None, help="操作者（缺省 local-user）")
    p.add_argument("--repo", default=None, help="NF 仓库根（重建派生视图 packages/local_repo）")
    p.add_argument("id", metavar="id", help="已装包 id")
    p = leaf(pkg_sub, "uninstall", "只卸载该包/版本的安装记录与它自己的文件（--confirm）；不调用全库回滚、不动其它已装包/源/旧单/旧锁；有依赖者需 --ack-dependents", package_cmd.cmd_uninstall)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--version", default=None, help="要卸载的已装版本（缺省当前 state=installed）")
    p.add_argument("--confirm", action="store_true", help="显式确认卸载（缺省 NF-PKG-010）")
    p.add_argument("--ack-dependents", dest="ack_dependents", action="store_true", help="有已装依赖者时显式确认继续（只删本包，不动依赖者）")
    p.add_argument("--at", default=None, help="ISO8601 时间")
    p.add_argument("--by", default=None, help="操作者（缺省 local-user）")
    p.add_argument("--repo", default=None, help="NF 仓库根（重建派生视图 packages/local_repo）")
    p.add_argument("id", metavar="id", help="包 id")
    p = leaf(pkg_sub, "audit", "列安装/升级/卸载审计事件（event_digest 可复算：源路径/digest/签名者/前后状态/by/at）", package_cmd.cmd_audit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # ---------------------------------------------------------------- object-type / object (V6-21)
    ot = sub.add_parser("object-type", help="V6-21 对象类型：list / show / validate / register（nf-object-type/1 → JSON Schema/自动表单）")
    _add_json_flag(ot)
    ot.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    ot_sub = ot.add_subparsers(dest="object_type_cmd", required=True, parser_class=NfParser)
    p = leaf(ot_sub, "list", "列对象类型（本地库 + 已装域包 + 已装离线包；每 id 活动版本；坏文件进 invalid）", object_cmd.cmd_type_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(ot_sub, "show", "看类型定义 + 编译 JSON Schema/自动表单 + 来源/版本/digest（只读）", object_cmd.cmd_type_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--version")
    p.add_argument("id", metavar="id")
    p = leaf(ot_sub, "validate", "校验类型草稿并编译：字段名/类型/required/default/enum/ref/约束 + type_digest/schema_digest（只读）", object_cmd.cmd_type_validate)
    p.add_argument("file", metavar="type.json", help="nf-object-type/1 JSON 草稿（- 表示 stdin）")
    p = leaf(ot_sub, "register", "注册类型（写 op：需 --confirm；新版本必须更高；同 version 异 digest 拒）", object_cmd.cmd_type_register)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true", help="显式确认写类型库（缺省 NF-OBJ-036）")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("file", metavar="type.json")

    obj = sub.add_parser("object", help="V6-21 对象实例：list/show/validate/save/search/revalidate/export/delete/verify-export（nf-object-instance/1）")
    _add_json_flag(obj)
    obj.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    obj_sub = obj.add_subparsers(dest="object_cmd", required=True, parser_class=NfParser)
    p = leaf(obj_sub, "list", "列对象实例（自动识别自定义类型；state=current/stale/missing_type/invalid）", object_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--type", dest="type_id")
    p = leaf(obj_sub, "show", "看对象实例（按自身 type_version 重验；报告 stale 与 latest issues）", object_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="obj_id")
    p = leaf(obj_sub, "validate", "校验字段：required/type/enum/约束/ref/未知字段（默认值应用并记 defaulted；不隐式转换）", object_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--type", dest="type_id", help="已注册类型 id（配 --root）")
    p.add_argument("--type-file", dest="type_file", help="inline nf-object-type/1 JSON 文件（未注册草稿）")
    p.add_argument("--type-version", dest="type_version")
    p.add_argument("--file", help="fields JSON 文件（{字段:值}；缺省空对象；- 表示 stdin）")
    p.add_argument("--id", help="可选：候选实例 id（给则算 instance_digest）")
    p.add_argument("--defer-refs", dest="defer_refs", action="store_true", help="显式延后 ref 目标校验（仅校验阶段；不静默）")
    p = leaf(obj_sub, "save", "保存/编辑实例（写 op：--confirm；缺省自动应用 default 并记 defaulted；无默认值的必填缺失拒）", object_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--type", dest="type_id", required=True)
    p.add_argument("--file", help="fields JSON 文件（- 表示 stdin）")
    p.add_argument("--id", help="实例 id（obj_…；编辑已有实例给同 id；缺省自动 obj_<16hex>）")
    p.add_argument("--type-version", dest="type_version")
    p.add_argument("--upgrade", action="store_true", help="显式把已有实例切到 --type-version（不悄悄改旧数据）")
    p.add_argument("--if-match-digest", dest="if_match_digest", help="乐观并发：与当前 instance_digest 不符 → NF-OBJ-032")
    p.add_argument("--defer-refs", dest="defer_refs", action="store_true", help="显式延后 ref 目标校验（存为 deferred，不静默通过）")
    p.add_argument("--seed", help="自动 id 的确定性 seed")
    p.add_argument("--confirm", action="store_true", help="显式确认写实例（缺省 NF-OBJ-036）")
    p.add_argument("--at")
    p.add_argument("--by")
    p = leaf(obj_sub, "search", "搜索：实例 type 元数据 + fields 字段名/值（子串、不区分大小写；可按 --type/--field 过滤）", object_cmd.cmd_search)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("query", metavar="query")
    p.add_argument("--type", dest="type_id")
    p.add_argument("--field")
    p.add_argument("--limit", type=int)
    p = leaf(obj_sub, "revalidate", "重验全部实例：valid/stale/invalid/missing_type + latest_issues（旧实例不自动改）", object_cmd.cmd_revalidate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--type", dest="type_id")
    p = leaf(obj_sub, "export", "导出实例为可独立校验的 JSON（写 op：--confirm + --out 相对 root 路径）", object_cmd.cmd_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="obj_id")
    p.add_argument("--out", required=True, help="数据根内相对路径（如 exports/obj_x.json）")
    p.add_argument("--confirm", action="store_true", help="显式确认写导出物（缺省 NF-OBJ-036）")
    p.add_argument("--at")
    p.add_argument("--by")
    p = leaf(obj_sub, "delete", "删除实例（写 op：--confirm；只删 object-instances/<id>.json）", object_cmd.cmd_delete)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="obj_id")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--if-match-digest", dest="if_match_digest")
    p.add_argument("--at")
    p.add_argument("--by")
    p = leaf(obj_sub, "verify-export", "独立核验导出物：结构 + instance_digest 重算 + 类型 schema（给 --type-file 或 --root）", object_cmd.cmd_verify_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--type-file", dest="type_file")
    p.add_argument("file", metavar="export.json")

    # ---------------------------------------------------------------- dataset (V6-22)
    ds = sub.add_parser("dataset", help="V6-22 数据槽位：contract/validate/import/show/list/verify/slot/bind/swap/reassemble/output/manifest/order-view")
    _add_json_flag(ds)
    ds.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    dsub = ds.add_subparsers(dest="dataset_cmd", required=True, parser_class=NfParser)

    dct = dsub.add_parser("contract", help="数据契约：validate / save / list / show（nf-dataset-contract/1）")
    _add_json_flag(dct)
    dct.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    dctsub = dct.add_subparsers(dest="dataset_contract_cmd", required=True, parser_class=NfParser)
    p = leaf(dctsub, "validate", "校验契约草稿：列名唯一/类型/约束/主键 + contract_digest/schema_digest（只读）", dataset_cmd.cmd_contract_validate)
    p.add_argument("file", metavar="contract.json", help="nf-dataset-contract/1 JSON 草稿（- 表示 stdin）")
    p = leaf(dctsub, "save", "注册契约（写 op：需 --confirm；同 version 同 digest 幂等；新版本必须更高）", dataset_cmd.cmd_contract_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true", help="显式确认写契约库（缺省 NF-DS-012）")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("file", metavar="contract.json")
    p = leaf(dctsub, "list", "列已注册契约（坏文件进 invalid）", dataset_cmd.cmd_contract_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(dctsub, "show", "看契约列/约束/主键/版本/digest（只读）", dataset_cmd.cmd_contract_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--version")
    p.add_argument("id", metavar="contract_id")

    p = leaf(dsub, "validate", "按契约校验 CSV/JSON（只读、不落盘）：错误 issues 定位到列/行/字段 + fix", dataset_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--contract", help="已注册契约 id（配 --root）")
    p.add_argument("--contract-version", dest="contract_version")
    p.add_argument("--contract-file", dest="contract_file", help="inline nf-dataset-contract/1 JSON（草稿）")
    p.add_argument("--format", choices=["csv", "json"])
    p.add_argument("--source-name", dest="source_name")
    p.add_argument("--slot", help="可选：预览会落到的槽位（用于算 dataset id）")
    p.add_argument("file", metavar="data.csv|data.json")

    p = leaf(dsub, "import", "导入 CSV/JSON 为 nf-dataset/1（写 op：需 --confirm；不合 schema 拒且定位到列/行）", dataset_cmd.cmd_import)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--contract", required=True, help="已注册契约 id")
    p.add_argument("--contract-version", dest="contract_version")
    p.add_argument("--slot", required=True, help="数据槽位 id（首次导入自动建槽位；已存在槽位不自动换数据）")
    p.add_argument("--format", choices=["csv", "json"])
    p.add_argument("--source-name", dest="source_name")
    p.add_argument("--confirm", action="store_true", help="显式确认导入落盘（缺省 NF-DS-012）")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("file", metavar="data.csv|data.json")

    p = leaf(dsub, "show", "看数据集记录/行/摘要复核（只读）", dataset_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="dataset_id")
    p = leaf(dsub, "list", "列数据集与摘要状态（state=pass/failed/stale；坏文件进 invalid）", dataset_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot")
    p.add_argument("--contract", help="按 contract_id 过滤")
    p = leaf(dsub, "verify", "复算 rows/dataset/contract/schema/id 摘要 + 可选源字节 → pass/failed/stale（只读）", dataset_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", help="可选：当前源 CSV/JSON 文件，核对 source_digest（变了→stale）")
    p.add_argument("id", metavar="dataset_id")

    dst = dsub.add_parser("slot", help="数据槽位：save / list / show（nf-dataset-slot/1）")
    _add_json_flag(dst)
    dst.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    dstsub = dst.add_subparsers(dest="dataset_slot_cmd", required=True, parser_class=NfParser)
    p = leaf(dstsub, "save", "声明/更新槽位（写 op：--confirm；槽位不能静默改契约或换数据）", dataset_cmd.cmd_slot_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot", required=True)
    p.add_argument("--contract", required=True, help="契约 id")
    p.add_argument("--contract-version", dest="contract_version")
    p.add_argument("--dataset", dest="dataset_id", help="可选：指向已导入数据集（须同契约且 verify 通过）")
    p.add_argument("--title")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")
    p.add_argument("--by")
    p = leaf(dstsub, "list", "列槽位（dataset/bindings/stale）", dataset_cmd.cmd_slot_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(dstsub, "show", "看槽位 + 绑定摘要", dataset_cmd.cmd_slot_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("slot", metavar="slot")

    dbt = dsub.add_parser("bind", help="数据绑定：validate / save / list / show（nf-dataset-binding/1，正文/表格/图表按列名/行键/范围）")
    _add_json_flag(dbt)
    dbt.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    dbtsub = dbt.add_subparsers(dest="dataset_bind_cmd", required=True, parser_class=NfParser)
    p = leaf(dbtsub, "validate", "校验草稿绑定并解析（只读）：列存在/行键/范围/角色类型/模板占位符 + 解析值", dataset_cmd.cmd_bind_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--dataset-id", dest="dataset_id", help="可选：用指定数据集解析（缺省用槽位当前数据集）")
    p.add_argument("file", metavar="binding.json")
    p = leaf(dbtsub, "save", "保存绑定（写 op：--confirm；绑定对新数据解析失败拒）", dataset_cmd.cmd_bind_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("file", metavar="binding.json")
    p = leaf(dbtsub, "list", "列绑定（--slot 过滤）", dataset_cmd.cmd_bind_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot")
    p = leaf(dbtsub, "show", "看绑定 + 保存时的 sample_rendering", dataset_cmd.cmd_bind_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="binding_id")

    dsw = dsub.add_parser("swap", help="同 schema 换数据：preview / apply（异 schema 拒绝并定位到列）")
    _add_json_flag(dsw)
    dsw.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    dswsub = dsw.add_subparsers(dest="dataset_swap_cmd", required=True, parser_class=NfParser)
    p = leaf(dswsub, "preview", "预览换数据：契约一致 + 绑定在新数据上解析全部通过才 can_swap（只读）", dataset_cmd.cmd_swap_preview)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot", required=True)
    p.add_argument("--dataset", dest="dataset_id", required=True)
    p = leaf(dswsub, "apply", "应用换数据（写 op：--confirm；绑定失败/异 schema 拒；旧 dataset/产物保留）", dataset_cmd.cmd_swap_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot", required=True)
    p.add_argument("--dataset", dest="dataset_id", required=True)
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")
    p.add_argument("--by")

    p = leaf(dsub, "reassemble", "按槽位当前绑定从数据集重装配正文/表格/图表 + output_digest（只读 dry-run；可 compare 旧 dataset）", dataset_cmd.cmd_reassemble)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot", required=True)
    p.add_argument("--dataset", dest="dataset_id", help="缺省：槽位当前数据集；可指定旧/新 dataset 做 dry-run")
    p.add_argument("--binding-ids", dest="binding_ids", help="逗号分隔；缺省该槽位全部绑定")
    p.add_argument("--compare-to", dest="compare_to", help="可选：用另一份 dataset 计算 previous output_digest（验证换数据产物变/旧可追）")

    dot = dsub.add_parser("output", help="产物：save / show（nf-dataset-output/1，可追 dataset/binding/output 链）")
    _add_json_flag(dot)
    dot.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    dotsub = dot.add_subparsers(dest="dataset_output_cmd", required=True, parser_class=NfParser)
    p = leaf(dotsub, "save", "保存重装配产物记录（写 op：--confirm；按 output_digest 命名，旧产物不被覆盖）", dataset_cmd.cmd_output_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot", required=True)
    p.add_argument("--dataset", dest="dataset_id")
    p.add_argument("--binding-ids", dest="binding_ids")
    p.add_argument("--out", help="可选：数据根内相对路径（把 rendered JSON 写出；已有不同内容拒）")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")
    p.add_argument("--by")
    p = leaf(dotsub, "show", "看已保存产物记录（output_digest → dataset/binding/output 链）", dataset_cmd.cmd_output_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("output_digest", metavar="output_digest")

    p = leaf(dsub, "manifest", "数据槽位清单：contracts/datasets/slots/bindings/outputs + schema/rows/dataset digest + manifest_digest（只读）", dataset_cmd.cmd_manifest)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(dsub, "order-view", "order inputs 视图：kind=dataset 的输入解析到 dataset/schema/rows digest；非 dataset 明确 n/a（只读）", dataset_cmd.cmd_order_view)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="order.json")

    # ---------------------------------------------------------------- mapping (V6-28)
    mp = sub.add_parser("mapping", help="V6-28 数据输入映射表：validate/save/list/show/preview/apply/archive/order-view（nf-input-mapping/1）")
    _add_json_flag(mp)
    mp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    mpsub = mp.add_subparsers(dest="mapping_cmd", required=True, parser_class=NfParser)

    p = leaf(mpsub, "validate", "校验映射草稿（只读）：target 属于契约 / required 全映射 / source,target 唯一 / digest", mapping_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--contract", help="已注册契约 id（也可在 mapping.contract_id 给）")
    p.add_argument("--contract-version", dest="contract_version")
    p.add_argument("--contract-file", dest="contract_file", help="内联契约草稿 JSON")
    p.add_argument("file", metavar="mapping.json", help="nf-input-mapping/1 草稿（- 表示 stdin）")

    p = leaf(mpsub, "save", "保存命名映射预设（写 op：--confirm；version 不可变，改映射自动升版或显式升 version）", mapping_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true", help="显式确认写映射库（缺省拒绝）")
    p.add_argument("--contract")
    p.add_argument("--contract-version", dest="contract_version")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("file", metavar="mapping.json")

    p = leaf(mpsub, "list", "列出映射预设（含全部版本/digest_ok/contract）", mapping_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--contract", help="按契约 id 过滤")

    p = leaf(mpsub, "show", "看预设：source→target 表/类型/required/版本历史/digest", mapping_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--version", type=int)
    p.add_argument("mapping_id", metavar="map_id")

    def _mapping_source_args(p):
        p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        p.add_argument("--mapping", help="已保存预设 id（显式选择，优先于模板默认）")
        p.add_argument("--mapping-version", dest="mapping_version", type=int)
        p.add_argument("--mapping-file", dest="mapping_file", help="内联 mapping JSON（仅 validate/preview 草稿）")
        p.add_argument("--recipe", help="nf-recipe/1 JSON（其 default_mapping 作默认映射）")
        p.add_argument("--template", help="nf-template/1 JSON（其 default_mapping 作默认映射）")
        p.add_argument("--default-mapping-id", dest="default_mapping_id", help="直接声明默认映射 id（等价模板默认）")
        p.add_argument("--default-mapping-version", dest="default_mapping_version", type=int)
        p.add_argument("--format", choices=["csv", "json"])
        p.add_argument("--source-name", dest="source_name")
        p.add_argument("--slot")

    p = leaf(mpsub, "preview", "选预设预览：CSV/JSON 源表头→target，V6-22 校验+digest；错列带 source/target/path/fix/suggestion（只读）", mapping_cmd.cmd_preview)
    _mapping_source_args(p)
    p.add_argument("file", metavar="data.csv|data.json|-")

    p = leaf(mpsub, "apply", "按预设应用并导入数据集（写 op：--confirm；V6-22 校验/digest；映射快照归档到 dataset.input_mapping）", mapping_cmd.cmd_apply)
    _mapping_source_args(p)
    p.add_argument("--confirm", action="store_true", help="显式确认落盘数据集/归档映射（缺省拒绝）")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("file", metavar="data.csv|data.json|-")

    p = leaf(mpsub, "archive", "把映射快照/digest 归档到生产单 input_mappings（写 op：--confirm；仅 draft；旧单不变）", mapping_cmd.cmd_archive)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--mapping", required=True, help="已保存预设 id")
    p.add_argument("--mapping-version", dest="mapping_version", type=int)
    p.add_argument("--slot")
    p.add_argument("--dataset-id", dest="dataset_id", help="用该数据集归档的映射来源/header（推荐；与所选 preset 一致性校验）")
    p.add_argument("--source-header-digest", dest="source_header_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写生产单（缺省拒绝）")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("--if-match-digest", dest="expected_digest", help="若当前 canonical_digest 不符则 NF-ORD-004（内容 CAS，零写）")
    p.add_argument("order_id", metavar="po_...")

    p = leaf(mpsub, "order-view", "看生产单归档的映射快照并复核 digest（只读；旧无映射单 legacy=true）", mapping_cmd.cmd_order_view)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...")

    # ---------------------------------------------------------------- form (V6-29)
    fm = sub.add_parser("form", help="V6-29 交付形态注册表：list/show/validate/check（nf-delivery-form/1；builtin longform/cards/qa + 已装域包 forms；只读，无写 op）")
    _add_json_flag(fm)
    fm.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root；用于扫描已装域包 forms）")
    fmsub = fm.add_subparsers(dest="form_cmd", required=True, parser_class=NfParser)

    p = leaf(fmsub, "list", "只读：列注册表合并结果（builtin + 已装域包 forms；source/version/form_digest/摘要；冲突/坏数据 fail-closed 列出）", form_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(fmsub, "show", "只读：看一个已注册形态（units/required_units/order/target_formats/checks/source/form_digest）", form_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--version", help="可选：指定 form version（缺省当前）")
    p.add_argument("--form-digest", dest="form_digest", help="可选：要求 digest 与注册表一致（不符 NF-DF-003）")
    p.add_argument("form_id", metavar="form_id")

    p = leaf(fmsub, "validate", "只读：校验 nf-delivery-form/1 草稿（schema + required_units/order 一致 + target_formats/checks 白名单 + form_digest）", form_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="form.json", help="nf-delivery-form/1 草稿（- 表示 stdin）")

    p = leaf(fmsub, "check", "只读：按已注册/内联形态校验交付单元 → nf-delivery-form-check/1（必备单元/顺序/目标格式；issues code/path/unit_id/fix）", form_cmd.cmd_check)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--form", help="已注册形态 id（如 longform/cards/qa 或域包 forms 的新形态）")
    p.add_argument("--form-file", dest="form_file", help="内联 nf-delivery-form/1 草稿（只读校验；不注册）")
    p.add_argument("--version", help="可选：form version")
    p.add_argument("--form-digest", dest="form_digest")
    p.add_argument("--delivery", help="交付清单 JSON：{units:[id|{id,kind?}], formats:[...]}")
    p.add_argument("--units", help="units JSON 数组（或 {units:[...]}）")
    p.add_argument("--formats", help="逗号分隔目标格式，如 md,html")

    # ---------------------------------------------------------------- form-template (V6-34)
    ft = sub.add_parser("form-template", help="V6-34 形态模板：list/show/validate（只读）· start（写 --confirm：按模板开新 nf-production-order/1，带 delivery_form + form_origin；不改模板）")
    _add_json_flag(ft)
    ft.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（扫描已装域包 templates；start 写 orders/）")
    ftsub = ft.add_subparsers(dest="form_template_cmd", required=True, parser_class=NfParser)

    p = leaf(ftsub, "list", "只读：列模板注册表（builtin + 已装域包 templates；source/version/template_digest/form_digest；forms_without_template/冲突/坏数据显式列出）", form_template_cmd.cmd_template_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(ftsub, "show", "只读：看一个已注册模板（units 填写提示/starter/template_digest/form 引用/form_check/关联样例）", form_template_cmd.cmd_template_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--version", help="可选：模板 version")
    p.add_argument("template_id", metavar="template_id")

    p = leaf(ftsub, "validate", "只读：校验 nf-form-template/1 草稿（schema + form 引用 version/digest + units 覆盖/顺序 + starter 与 form-check/order 不变量）", form_template_cmd.cmd_template_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="template.json", help="nf-form-template/1 草稿（- 表示 stdin）")

    p = leaf(ftsub, "start", "写 op（--confirm）：以模板创建新 nf-production-order/1（delivery_form 归档 + starter fields + form_origin 来源链；不修改模板/样例；不覆盖已有单）", form_template_cmd.cmd_template_start)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺省拒，NF-FT-007）")
    p.add_argument("--id", dest="id", help="新订单 id（缺省自动 po_ft-<template>-NNN）")
    p.add_argument("--title", help="覆盖 starter.title")
    p.add_argument("--at", help="时间戳（确定性测试用）")
    p.add_argument("--by", dest="actor", help="操作者（缺省 user）")
    p.add_argument("template_id", metavar="template_id")

    # ---------------------------------------------------------------- form-sample (V6-34)
    fs = sub.add_parser("form-sample", help="V6-34 完整样例：list/show/validate/verify（只读；verify 真实临时 export 校验）· open/export（写 --confirm：写入 store/产出文件+manifest）")
    _add_json_flag(fs)
    fs.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（扫描已装域包 samples；verify/open/export 用）")
    fssub = fs.add_subparsers(dest="form_sample_cmd", required=True, parser_class=NfParser)

    p = leaf(fssub, "list", "只读：列样例注册表（builtin + 已装域包 samples；source/sample_digest/form/template/order/export_formats；forms_without_sample/templates_without_sample/冲突/坏数据显式列出）", form_template_cmd.cmd_sample_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(fssub, "show", "只读：看一个已注册样例（内嵌 order/delivery_form/form_origin/文档/expected outputs/template/form）", form_template_cmd.cmd_sample_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("sample_id", metavar="sample_id")

    p = leaf(fssub, "validate", "只读：校验 nf-form-sample/1 草稿（schema + template/form 引用一致 + order 不变量/form_origin + 文档输入绑定 + form-check + 真实 can-build + expected 形状/digest）", form_template_cmd.cmd_sample_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="sample.json", help="nf-form-sample/1 草稿（- 表示 stdin）")

    p = leaf(fssub, "verify", "只读：打开（order 不变量）+ 真实 can-build + 临时目录真实 export 并比对 expected sha256/bytes/name → nf-form-sample-verify/1（不写用户数据根）", form_template_cmd.cmd_sample_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("sample_id", metavar="sample_id")

    p = leaf(fssub, "open", "写 op（--confirm）：把样例内嵌 nf-production-order 写入 <root>/orders/（不覆盖内容不同的旧单；同内容幂等 already=true），之后可 nf order show/can-build", form_template_cmd.cmd_sample_open)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺省拒，NF-FT-013）")
    p.add_argument("sample_id", metavar="sample_id")

    p = leaf(fssub, "export", "写 op（--confirm）：真实走 V6-10 export 产出声明格式文件 + manifest.json（out_dir 缺省 <root>/form-sample-exports/<id>/<format>）；校验文件非空/与 manifest sha 一致/expected_matches", form_template_cmd.cmd_sample_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--format", required=True, help="目标导出格式（必须在 form.target_formats 与样例 expected.export_formats 内，如 md/html/docx）")
    p.add_argument("--out", dest="out_dir", help="导出目录（缺省 <root>/form-sample-exports/<id>/<format>）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺省拒，NF-FT-010）")
    p.add_argument("--title", help="导出标题（缺省 document.title）")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("sample_id", metavar="sample_id")

    # ---------------------------------------------------------------- start (V6-36)
    st = sub.add_parser("start", help="V6-36 按形态起步：options/new/choose/back/start/show/resume（首问来自 V6-29 registry 的交付形态；选后给该形态 templates/samples/blank；三步内到真实订单；写面 --confirm）")
    _add_json_flag(st)
    st.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（state 存 <root>/start-states/，订单写 <root>/orders/；扫描已装域包 forms/templates/samples）")
    stsub = st.add_subparsers(dest="start_cmd", required=True, parser_class=NfParser)

    p = leaf(stsub, "options", "只读：首问=交付形态，全部来自 V6-29 registry（builtin + 域包 forms）；每项带 source/template_count/sample_count（无 persona/行业分组）", start_cmd.cmd_options)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(stsub, "new", "写 op（--confirm）：创建 start state（step 1/3, step_count=1）；options 快照来自 registry；之后 choose 选形态", start_cmd.cmd_new)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺省拒，NF-ST-007）")
    p.add_argument("--id", dest="id", help="可选 state id（start_...；缺省自动 start_<16hex>）")
    p.add_argument("--at", help="时间戳（确定性测试用）")
    p.add_argument("--by", dest="actor", help="操作者（缺省 user）")

    p = leaf(stsub, "choose", "写 op（--confirm）：只能选 registry 已注册形态；记录 chosen_form(version/form_digest)；展示该形态 templates/samples/blank 与显式 missing；未创建前可重选（记录 replaced）", start_cmd.cmd_choose)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--form", required=True, help="已注册交付形态 form id（来自 nf start options）")
    p.add_argument("--form-version", dest="form_version", help="可选 form version（缺省注册表当前版本）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺省拒，NF-ST-007）")
    p.add_argument("--at")
    p.add_argument("--by", dest="actor")
    p.add_argument("state_id", metavar="state_id")

    p = leaf(stsub, "back", "写 op（--confirm）：未创建（step2）可退回 step1 重选形态；原选择 replaced 记入 history；已创建拒绝（不静默改单）", start_cmd.cmd_back)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺省拒，NF-ST-007）")
    p.add_argument("--at")
    p.add_argument("--by", dest="actor")
    p.add_argument("state_id", metavar="state_id")

    p = leaf(stsub, "start", "写 op（--confirm）：第三步到真实 nf-production-order。sample→form-sample-open+真实 can-build；template→form-template-start；blank→order-new+delivery_form（缺 plan 明示 not_evaluated）；已创建同参数重复=already 同 order_id", start_cmd.cmd_start)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--kind", required=True, choices=["sample", "template", "blank"], help="起点：sample 样例 | template 模板 | blank 空白开单")
    p.add_argument("--sample", dest="sample_id", help="sample 起点必填：该形态 choices.samples[].id（不静默默认）")
    p.add_argument("--template", dest="template_id", help="template 起点必填：该形态 choices.templates[].id")
    p.add_argument("--title", help="blank 起点必填（非空）；template 可选覆盖 starter.title")
    p.add_argument("--confirm", action="store_true", help="显式确认写入/建单（缺省拒，NF-ST-007）")
    p.add_argument("--at")
    p.add_argument("--by", dest="actor")
    p.add_argument("state_id", metavar="state_id")

    p = leaf(stsub, "show", "只读：读当前 state（step/step_count/chosen_form/choices/order_id/can_build/state_digest）与 next[] 继续指引", start_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("state_id", metavar="state_id")

    p = leaf(stsub, "resume", "只读：中断后按当前 state 恢复（= show + next[] 继续指引；不写盘）", start_cmd.cmd_resume)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("state_id", metavar="state_id")

    # ---------------------------------------------------------------- preview (V6-37)
    pv = sub.add_parser("preview", help="V6-37 形态专用预览：build/show/verify/source（全部只读；nf-form-preview/1：longform blocks / cards pages / qa list；与真实 export 可见文本 parity；source anchor 回源）")
    _add_json_flag(pv)
    pv.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（scan artifact 与 point/computed 来源；预览不写 root）")
    pvsub = pv.add_subparsers(dest="preview_cmd", required=True, parser_class=NfParser)

    p = leaf(pvsub, "build", "只读：从 artifact 生成形态专用预览（longform=blocks / cards=pages 分页 / qa=list）；每项 source_links 锚点；真实 export 可见文本 parity aligned + preview_digest", preview_cmd.cmd_build)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--form", help="longform|cards|qa（缺省由 artifact schema 推断：projection_graph→longform、card_deck→cards、qa_set→qa）")
    p.add_argument("--format", choices=["md", "html", "json"], default="md", help="parity 用真实导出格式（默认 md）")
    p.add_argument("--page-capacity", dest="page_capacity", type=int, default=None, help="cards 每页卡片数 1..50（默认 3）；其它形态忽略")
    p.add_argument("file", metavar="artifact.json", help="nf-projection-graph/1 | nf-card-deck/1 | nf-qa-set/1（- 表示 stdin）")

    p = leaf(pvsub, "show", "只读：按 root 中真实 artifact（--graph/--deck/--qaset，可选 --digest 历史快照）或内联文件生成同一预览（同 preview_digest/export parity）", preview_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--form", help="可选 form id（缺省由 artifact 推断；与 artifact 不匹配 NF-PRV-003）")
    p.add_argument("--format", choices=["md", "html", "json"], default="md")
    p.add_argument("--page-capacity", dest="page_capacity", type=int, default=None)
    p.add_argument("--graph", help="V6-30 projection_graph id（root/projections/<id>.json）")
    p.add_argument("--deck", help="V6-31 card_deck id（root/card-decks/<id>.json）")
    p.add_argument("--qaset", help="V6-32 qa_set id（root/qa-sets/<id>.json）")
    p.add_argument("--digest", help="按历史快照 digest 读取（projection-history/card-deck-history/qa-set-history）；默认当前 head")
    p.add_argument("file", nargs="?", metavar="artifact.json", help="可选内联 artifact 文件（- 表 stdin）；给了就不按 root 查")

    p = leaf(pvsub, "verify", "只读：复算 preview_digest/html_digest/id + 重跑真实 export 可见文本 parity + 来源锚点/stale 检查 → valid/stale/issues（valid=false 也返回报告）", preview_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--artifact", help="当前 artifact JSON 文件（对照 preview 检查 stale/重建；- 表 stdin）")
    p.add_argument("--graph", help="按 root 当前 projection_graph id 对照（需 --root）")
    p.add_argument("--deck", help="按 root 当前 card_deck id 对照（需 --root）")
    p.add_argument("--qaset", help="按 root 当前 qa_set id 对照（需 --root）")
    p.add_argument("file", metavar="preview.json", help="nf-form-preview/1（- 表 stdin）")

    p = leaf(pvsub, "source", "只读：按 --item/--anchor 回源（ref/path/locator/digest/excerpt；给 root 时真实读源文件复算 digest → fresh/stale/missing，不造假链接）", preview_cmd.cmd_source)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--item", dest="item", help="preview.items[].id")
    p.add_argument("--anchor", help="preview.source_links[].anchor（src_NNNN）")
    p.add_argument("file", metavar="preview.json", help="nf-form-preview/1（- 表 stdin）")

    # ---------------------------------------------------------------- input-lock (V6-38)
    il = sub.add_parser("input-lock", help="V6-38 输入指纹锁：build/show/verify/diff（nf-input-fingerprint-lock/1；按 order 槽位内容寻址 digest；缺 digest 直接失败；两次 run 按 slot diff；verify 复算/tamper fail）")
    _add_json_flag(il)
    il.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    ils = il.add_subparsers(dest="input_lock_cmd", required=True, parser_class=NfParser)

    p = leaf(ils, "build", "只读：按 order.inputs 每槽位实际内容算指纹（file 字节 sha256 / text 实际 UTF-8 / dataset digest+rows/schema/contract）；缺 digest/不符/缺文件/url 未抓取 → NF-FPR-* 直接失败，不自动填", input_lock_cmd.cmd_build)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--inputs", help="可选 {slot: text} JSON（kind=text 的实际文本；与 order run --inputs 同形；给定则改写/决定 text digest）")
    p.add_argument("--out", help="可选：把锁 JSON 写到本地文件（canonical；不写数据根）")
    p.add_argument("--save", action="store_true", help="写 op：锁存 <root>/input-locks/<order>/<lock_digest>.json + head（需 --confirm 与 --reason）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存输入指纹锁（缺省 NF-FPR-030，exit 3）")
    p.add_argument("--reason", help="保存原因（非空；写入 head，空 → NF-FPR-031）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", help="ISO8601（created_at；不进 lock_digest）")

    p = leaf(ils, "show", "只读：显示输入指纹锁（order id → head/最新 run 的 input-lock.json；或锁 JSON 文件 / run 目录）；复算 lock_digest/id", input_lock_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="order_id|lock.json|run_dir")

    p = leaf(ils, "verify", "只读：复核输入指纹锁（复算 lock_digest/id/规范化；给 --root 逐条现场重算实际内容；内联 text 给 --inputs；order id 目标对比 order 槽位/声明 digest）→ ok/verdict/issues；tamper/过期 exit 非零", input_lock_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--inputs", help="可选 {slot: text} JSON（复核内联 text 条目的实际内容；不给则内联 text 报 NF-FPR-008）")
    p.add_argument("--order", help="可选：对照当前 order id（目标为文件/run 目录时用）")
    p.add_argument("target", metavar="order_id|lock.json|run_dir")

    p = leaf(ils, "diff", "只读：两份输入指纹锁按 slot 主键 diff → added/removed/changed/equal，old/new 完整 entry（digest/bytes/source）与 summary/diff_digest；复算两份锁摘要防止拿被改锁比较", input_lock_cmd.cmd_diff)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("from_target", metavar="runA|lockA.json|orderA")
    p.add_argument("to_target", metavar="runB|lockB.json|orderB")

    # ---------------------------------------------------------------- rebuild (V6-39)
    rb = sub.add_parser("rebuild", help="V6-39 重建验证：verify / show / list / verify-report / save（nf-rebuild-report/1；隔离临时目录同输入真重建，逐 slot/file/output 比 digest/bytes + first_diff；不改原交付；旧报告不覆盖）")
    _add_json_flag(rb)
    rb.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    rbs = rb.add_subparsers(dest="rebuild_cmd", required=True, parser_class=NfParser)

    p = leaf(rbs, "verify", "一键重建验证（只读，不写数据根）：读已交付 order/run/lock/input-lock → 隔离临时目录真重建 → 逐 slot/file/output old/new digest/bytes + first_diff；identical 才 exit 0；different→NF-RB-030、blocked→blocker 码且报告仍在 result；--save --confirm --reason 存报告", rebuild_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--run", help="可选 run 选择：run_id / run_dir / 0-based index；缺省=order.runs 最新 run")
    p.add_argument("--save", action="store_true", help="把本次报告存到 <root>/rebuild-reports/<id>.json（写 op：需 --confirm 与 --reason）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存报告（缺省 NF-RB-021，exit 3，零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-RB-022）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", help="ISO8601（report.created_at，不进 report_digest；亦作保存时间）")
    p.add_argument("--entry", help="只展开一个 entry：key (kind:path/slot) / path / relative_path / slot 精确匹配；未找到→NF-RB-026")
    p.add_argument("--max-preview-bytes", dest="max_preview_bytes", type=int, help="first_diff 文本预览上限（16..4096，缺省 240）")
    p.add_argument("--temp-dir", dest="temp_dir", help="可选：临时隔离目录的父目录（缺省系统临时目录；重建结束清理，不写 root）")

    p = leaf(rbs, "show", "只读：显示已保存/给定的 nf-rebuild-report/1（复算 report_digest/id 与 summary/verdict 自洽；被改/不自洽拒绝）；--entry 展开一项 first_diff", rebuild_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="rb_id|report.json|-")
    p.add_argument("--entry", help="展开单个 entry（key/path/relative_path/slot 精确匹配）")

    p = leaf(rbs, "verify-report", "只读：复核报告（schema/report_digest/id/summary/verdict 自洽；给 --root 时核对当前基线文件 old 侧 digest/bytes，已变→NF-RB-025 stale）→ nf-rebuild-verify/1", rebuild_cmd.cmd_verify_report)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="rb_id|report.json|-")

    p = leaf(rbs, "list", "只读：列出 <root>/rebuild-reports/ 已保存报告（坏/被改报告列 invalid 不静默跳过）", rebuild_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(rbs, "save", "写 op：保存给定/已有 nf-rebuild-report/1 到 <root>/rebuild-reports/<id>.json（需 --confirm --reason；同 id 同内容幂等，异内容 NF-RB-023 不覆盖旧报告）", rebuild_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="rb_id|report.json|-")
    p.add_argument("--confirm", action="store_true", help="显式确认保存报告（缺省 NF-RB-021，exit 3）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-RB-022）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", help="ISO8601（保存时间，进保存回执不进 report_digest）")

    # ---------------------------------------------------------------- impact (V6-40)
    im = sub.add_parser("impact", help="V6-40 输入→产物影响面：analyze/apply/rebuild/save/show/verify/list（nf-change-impact/1；只读预演 slot/段/卡/QA/preview/consistency/output 全量影响；confirm+reason 只重建受影响项 projection→card→qa，失败整体回滚）")
    _add_json_flag(im)
    im.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    ims = im.add_subparsers(dest="impact_cmd", required=True, parser_class=NfParser)

    p = leaf(ims, "analyze", "只读预演（不写任何字节）：给定 proposed change / changes / input-lock diff，按 input-lock/dataset/computed/point/graph/deck/qa-set/consistency/preview/run-output 的真实引用按 digest/id 建依赖，输出 nf-change-impact/1（跨形态 affected + form/path/unit/source/old→new digest/reason/rebuild_op + 仅受影响 rebuild_plan；unaffected 不列；unknown/坏制品显式 blockers）", impact_cmd.cmd_analyze)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--change", help="change JSON（{kind,target,old_digest,new_digest,source?}）；内联 JSON 或 @文件/文件路径")
    p.add_argument("--changes", help="changes JSON array（多变更）；内联 JSON 或 @文件/文件路径")
    p.add_argument("--diff", help="input-lock diff 文件（nf-input-fingerprint-diff/1）或 - 表 stdin")
    p.add_argument("--kind", help="change kind：input|dataset|point|computed|quantity|recipe|asset|form（与 --target/--old-digest/--new-digest 合用）")
    p.add_argument("--target", help="change target：slot 名 / ds_… / pt_… / num_… / recipe id 等")
    p.add_argument("--old-digest", dest="old_digest", help="变更前 digest（64hex）")
    p.add_argument("--new-digest", dest="new_digest", help="提案的新 digest（64hex；改前预演）")
    p.add_argument("--source", help="change.source 备注（可选）")
    p.add_argument("--mode", choices=["proposed", "applied"], help="报告 mode（缺省 proposed）")
    p.add_argument("--at", help="ISO8601 报告 created_at（不进 report_digest）")

    for _im_name in ("apply", "rebuild"):
        p = leaf(ims, _im_name, "写 op（--confirm --reason）：按报告 rebuild_plan 只执行 auto=true 的既有 projection-reproject→card-reproject→qa-reproject（仅受影响项；未受影响不重写）；任一失败按快照整体回滚（NF-CI-025，原子失败）；返回 nf-impact-rebuild-result/1（before/after digest、changed_artifacts、reanalysis 剩余 affected）", impact_cmd.cmd_apply)
        p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        p.add_argument("target", metavar="imp_id|report.json|-", nargs="?", help="报告 id / 报告 JSON 文件 / -（stdin）")
        p.add_argument("--report-id", dest="report_id", help="已保存报告 id（等价于位置参数 imp_id）")
        p.add_argument("--confirm", action="store_true", help="显式确认只重建受影响项（缺省 NF-CI-019，exit 3，零写）")
        p.add_argument("--reason", help="apply 原因（非空；空 → NF-CI-020）")
        p.add_argument("--by", default="user")
        p.add_argument("--at", help="ISO8601（结果时间，不进 result_digest）")

    p = leaf(ims, "save", "写 op（--confirm --reason）：校验报告自洽后存 <root>/impact-reports/<id>.json（canonical 原子写）；同 id 同内容幂等 already=true；同 id 异内容 NF-CI-017 不覆盖旧报告", impact_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="report.json|-", help="nf-change-impact/1 报告 JSON 文件 / -（stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存（缺省 NF-CI-015，exit 3，零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-CI-016）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", help="ISO8601（保存时间，进回执不进 report_digest）")

    p = leaf(ims, "show", "只读：显示已保存/给定的 nf-change-impact/1（复算 report_digest/id/summary/rebuild_plan 自洽；被改/不自洽拒绝展示为有效）", impact_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="imp_id|report.json|-", nargs="?")
    p.add_argument("--report-id", dest="report_id", help="已保存报告 id")

    p = leaf(ims, "verify", "只读：复核报告（schema/report_digest/id/summary/by_kind/by_form/unaffected/rebuild_plan 自洽）；给 --root 时重扫当前证据快照比对（已变→stale=true + NF-CI-026，不假绿）→ nf-impact-report-verify/1", impact_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="imp_id|report.json|-", nargs="?")
    p.add_argument("--report-id", dest="report_id", help="已保存报告 id")

    p = leaf(ims, "list", "只读：列出 <root>/impact-reports/ 已保存报告（坏/被改/非法文件名列 invalid，不静默跳过）", impact_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # ---------------------------------------------------------------- environment (V6-41)
    ev = sub.add_parser("environment", help="V6-41 环境指纹：capture/show/diff/list/save/rebuild（nf-environment-fingerprint/1 · nf-environment-diff/1；OS/arch/core/locale/timezone/fonts[] 清单 + digest；可调 locale/timezone 重跑并归类 environment_difference vs content_difference；旧语义不破）")
    _add_json_flag(ev)
    ev.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    evs = ev.add_subparsers(dest="environment_cmd", required=True, parser_class=NfParser)

    p = leaf(evs, "capture", "只读采集环境指纹：OS family/version、arch、core/runtime、locale、timezone、fonts[]（排序/上限/可读清单）、overrides、captured_at → nf-environment-fingerprint/1（environment_digest 可复算；不 dump 完整环境变量/密钥）；--locale/--timezone 覆盖；--save --confirm --reason 存快照", environment_cmd.cmd_capture)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--locale", help="覆盖 locale（如 de-DE）；记录在 overrides.locale 并进 digest")
    p.add_argument("--timezone", help="覆盖时区（如 UTC/Asia/Shanghai）；记录在 overrides.timezone 并进 digest")
    p.add_argument("--fonts-limit", dest="fonts_limit", type=int, help="字体清单上限 1..2000（默认 500；超出 truncated=true）")
    p.add_argument("--fonts-dir", dest="fonts_dir", help="可选：字体目录（测试/自定义；默认系统字体目录，不可读时 fonts_info.available=false）")
    p.add_argument("--at", help="ISO8601 captured_at（不进 environment_digest）")
    p.add_argument("--save", action="store_true", help="保存快照到 <root>/environment-snapshots/<env_id>.json（写 op：需 --confirm --reason）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存快照（缺省 NF-ENV-005 exit 3 零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-ENV-006）")
    p.add_argument("--by", default="user")

    p = leaf(evs, "show", "只读：显示环境指纹（env_id / 指纹 JSON / run 目录 / lock.json / -）或 --run 读该 run lock.json.environment；复算 digest/id 自洽，被改拒绝", environment_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="env_id|fingerprint.json|run_dir|-")
    p.add_argument("--run", help="从 <root>/<run_dir>/lock.json 的 environment 字段读环境指纹")

    p = leaf(evs, "diff", "只读：两份环境指纹（env_id / JSON 文件 / run 目录 / -）字段级 old/new/equal/diff + fonts added/removed/changed + summary；同环境 equal=true", environment_cmd.cmd_diff)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("old", metavar="old_env_id|old.json|run_dir")
    p.add_argument("new", metavar="new_env_id|new.json|run_dir")

    p = leaf(evs, "list", "只读：列出 <root>/environment-snapshots/ 快照 + runs/*/*/lock.json 记录的环境摘要（坏/被改/非法文件名列 invalid 或 valid=false，不静默跳过）", environment_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(evs, "save", "写 op：保存 nf-environment-fingerprint/1 到 <root>/environment-snapshots/<env_id>.json（需 --confirm --reason；同摘要 already=true；同 id 异内容/损坏 NF-ENV-007 不覆盖）", environment_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="env_id|fingerprint.json|-")
    p.add_argument("--confirm", action="store_true", help="显式确认保存快照（缺省 NF-ENV-005 exit 3）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-ENV-006）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", help="ISO8601 保存时间（进回执不进指纹）")

    p = leaf(evs, "rebuild", "基于 V6-39 隔离重建，以 --locale/--timezone/--align-baseline 显式覆盖环境重跑 → 报告含新环境指纹、环境差异与 classification（environment_difference vs content_difference）；different 仍 exit 0 供归类（blocked exit 1）；--save --confirm --reason 存报告", environment_cmd.cmd_rebuild)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--run", help="run 选择：run_id / run_dir / 0-based index；缺省=最新 run")
    p.add_argument("--locale", help="覆盖 locale 重跑（声明为 overrides.locale 并进新环境 digest）")
    p.add_argument("--timezone", help="覆盖时区重跑（声明为 overrides.timezone 并进新环境 digest）")
    p.add_argument("--align-baseline", dest="align_baseline", action="store_true", help="用基线 run 的 locale/timezone 作为覆盖值重跑（环境对齐后再看内容差异）")
    p.add_argument("--entry", help="只展开一个重建报告 entry：key / path / relative_path / slot 精确匹配")
    p.add_argument("--max-preview-bytes", dest="max_preview_bytes", type=int, help="first_diff 预览上限（16..4096，缺省 240）")
    p.add_argument("--temp-dir", dest="temp_dir", help="可选：临时隔离目录父目录（缺省系统临时目录；结束清理，不写 root）")
    p.add_argument("--save", action="store_true", help="把本次重建报告存到 <root>/rebuild-reports/<id>.json（写 op：需 --confirm 与 --reason）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存报告（缺省 NF-RB-021 exit 3）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-RB-022）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", help="ISO8601（report.created_at，不进 report_digest）")

    # ---------------------------------------------------------------- var (V6-44)
    vp = sub.add_parser("var", help="V6-44 可变项声明（确定性开关）：resolve/show/list/usage/audit/diff/freeze/refresh（nf-runtime-variables/1；date/time/random/machine/env 显式值/时区/seed/frozen/source + used_by 使用位置；freeze/refresh 显式写入需 --confirm --reason；同输入同设置→同 digest；重建 old/new 变量不同→variable_drift）")
    _add_json_flag(vp)
    vp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    vps = vp.add_subparsers(dest="var_cmd", required=True, parser_class=NfParser)

    p = leaf(vps, "resolve", "只读：按变量声明解析当前值（--vars 文件或 --root 的 runtime-variables/declaration.json；--at 作为显式时钟）→ nf-runtime-variables/1（variables_digest 可复算；date/time canonical RFC3339；random 由 seed+draw 确定；不隐式随机）", var_cmd.cmd_resolve)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--vars", help="变量声明 JSON（数组或 {variables:[...]}）；缺省读 <root>/runtime-variables/declaration.json")
    p.add_argument("--at", help="RFC3339 时钟（显式，用于 date/time 解析；缺省系统时钟 UTC）")

    p = leaf(vps, "show", "只读：显示运行时变量清单（rv_id / active / 清单 JSON / run 目录 / lock.json / - / --run）并复算 variables_digest/id；被改→NF-VAR-002；逐变量显示值、frozen、timezone/seed 与 used_by（哪里用了「今天」）", var_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="rv_id|active|manifest.json|run_dir|-")
    p.add_argument("--run", help="读该 run 目录 lock.json.runtime_variables")

    p = leaf(vps, "list", "只读：列 <root>/runtime-variables/ 快照 + active 摘要 + runs/*/*/lock.json.runtime_variables；坏文件/被改不静默跳过", var_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(vps, "usage", "只读：每个变量用于哪些 slot/path/artifact/anchor；给 --run 或 run 目录目标时核验 artifact 是否存在（resolved=true/false）；用户可见「哪里用了今天」", var_cmd.cmd_usage)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="rv_id|active|manifest.json|run_dir|-")
    p.add_argument("--run", help="用该 run 目录核验 used_by.artifact 是否存在")

    p = leaf(vps, "audit", "只读：读 run 内容产物（result.md/result.meta.json/result.html/provenance.json + used_by artifact），按变量值实际出现位置对照 used_by：未声明→NF-VAR-020；声明 artifact 缺失→NF-VAR-021；声明了但未出现→NF-VAR-022；verdict=pass|warn|not_checked", var_cmd.cmd_audit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="rv_id|active|manifest.json|run_dir|-")
    p.add_argument("--run", help="要审计的 run 目录（缺省为目录目标；都没有→not_checked）")

    p = leaf(vps, "diff", "只读：两份清单变量级 diff（old/new）：equal/changed fields/added/removed + diff_digest；同变量→equal=true", var_cmd.cmd_diff)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("old", metavar="rv_id|old.json|run_dir")
    p.add_argument("new", metavar="rv_id|new.json|run_dir")

    p = leaf(vps, "freeze", "写 op：冻结当前值为 active（需 --confirm --reason；fs_write+edit+consent）：同配置重复 freeze 幂等同值同 digest；写 <root>/runtime-variables/{active,declaration,<rv_id>}.json；之后 order run 自动把冻结清单挂进 run-lock/run.json", var_cmd.cmd_freeze)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--vars", help="变量声明 JSON（缺省读 <root>/runtime-variables/declaration.json）")
    p.add_argument("--at", help="RFC3339 显式时钟（captured_at 与 date/time 值；不进 digest）")
    p.add_argument("--confirm", action="store_true", help="显式确认冻结（缺省 NF-VAR-005 exit 3 零写）")
    p.add_argument("--reason", help="冻结原因（非空；空 → NF-VAR-006）")
    p.add_argument("--by", default="user")

    p = leaf(vps, "refresh", "写 op：显式刷新（需 --confirm --reason）：date/time 按 --at 重算、random draw+1（seed 确定，非自动随机）、env/machine 重采；值变化→新 rv id/新 variables_digest 快照并切 active；值相同→changed=false 不伪造；旧快照保留", var_cmd.cmd_refresh)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--vars", help="变量声明 JSON（缺省读 <root>/runtime-variables/declaration.json）")
    p.add_argument("--at", help="RFC3339 显式时钟（如次日 2026-12-19T09:00:00+08:00）")
    p.add_argument("--confirm", action="store_true", help="显式确认刷新（缺省 NF-VAR-005 exit 3 零写）")
    p.add_argument("--reason", help="刷新原因（非空；空 → NF-VAR-006）")
    p.add_argument("--by", default="user")

    # ---------------------------------------------------------------- slot-task (V6-45)
    stp = sub.add_parser("slot-task", help="V6-45 槽位任务合同（nf-slot-task/1）：slots/validate/create/show/list/submit/accept/verify/chain。一个 AI 任务 = 给某个已声明槽位填一份可验收输出：slot(form_id/unit_id/path/template_id) 必须解析到 V6-34 真实模板单元或 V6-30 真实 placement；input_refs/context_refs 带 digest；output_schema 是封闭 JSON Schema 子集；constraints/acceptance 数据白名单（无 eval/脚本）；任务不含 model/provider（换模型不改任务）；submission 只有 schema+constraints+acceptance 全过才 accepted，否则 rejected + issues(path/fix) 不能入稿；入稿=slot-task accept 写出的 acceptance 记录（confirm+reason，缺→exit 3 零写）")
    _add_json_flag(stp)
    stp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    stps = stp.add_subparsers(dest="slot_task_cmd", required=True, parser_class=NfParser)

    p = leaf(stps, "slots", "只读：列可声明槽位 —— V6-34 模板单元（mode=template_unit，path=units.<unit_id>）+ <root>/projections 下真实 placement（mode=placement，逐字匹配 form/unit_id/path）；每项带 template_digest/form_digest/slot_digest；坏 projection graph 列 invalid 不静默跳过", slot_task_cmd.cmd_slots)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--graph", help="只看某个 projection graph id 的 placement 槽位")

    p = leaf(stps, "validate", "只读：校验 nf-slot-task/1 草稿（不写盘）—— slot 解析、refs digest、output_schema 封闭子集、constraints/acceptance 定义、task_digest/id；valid=false → exit 1 + issues(path/fix)，report 在 result", slot_task_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("task_file", metavar="task.json|-", help="nf-slot-task/1 草稿 JSON（或 - 读 stdin）")

    p = leaf(stps, "create", "写 op：校验后保存任务到 <root>/slot-tasks/<task_id>.json（fs_write+edit+consent；需 --confirm --reason；无槽位/未知槽位/output_schema 非法→拒；同合同幂等 already=true；不可变）", slot_task_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("task_file", metavar="task.json|-", help="nf-slot-task/1 草稿 JSON（id/task_digest 可省略，自动派生）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存（缺省 NF-STASK-030 exit 3 零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-STASK-031）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", help="ISO8601（created_at，不进 task_digest）")

    p = leaf(stps, "show", "只读：按 task_id 读已存任务并复核（schema/slot/refs/digest）；被改→NF-STASK-012/009，槽位失效→013；返回校验报告含 task 与已解析 slot", slot_task_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("task_id", metavar="st_<16hex>")

    p = leaf(stps, "list", "只读：列 <root>/slot-tasks/*.json 并复核；汇总 submissions_count/accepted/acceptance_id；坏/被改文件进 invalid 不静默跳过", slot_task_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(stps, "submit", "只读判定：按已存任务校验 output → nf-slot-task-submission/1（status accepted|rejected + checks + issues path/fix）；不写 root；rejected → exit 1；--model-* 是 submission 独立元数据（不进 task_digest）", slot_task_cmd.cmd_submit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("task_id", metavar="st_<16hex>")
    p.add_argument("output_file", metavar="output.json|-", help="AI 输出 JSON（或 - 读 stdin）")
    p.add_argument("--model-provider", dest="model_provider", help="模型供应方（submission 元数据；不进 task_digest）")
    p.add_argument("--model-name", dest="model_name", help="模型名（submission 元数据；不进 task_digest）")
    p.add_argument("--model-id", dest="model_id", help="模型 id/版本（可审计）")
    p.add_argument("--model-note", dest="model_note", help="模型备注")
    p.add_argument("--at", help="submitted_at（不进 submission_digest）")

    p = leaf(stps, "accept", "写门（入稿）：重新校验 output，只有 schema+constraints+acceptance 全过才写 <root>/slot-task-submissions/<sub_id>.json + <root>/slot-task-acceptances/<acc_id>.json（唯一入稿凭证）；无效→exit 1 零写返回 rejected submission；缺 --confirm→NF-STASK-032，空 --reason→033 零写", slot_task_cmd.cmd_accept)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("task_id", metavar="st_<16hex>")
    p.add_argument("output_file", metavar="output.json|-", help="AI 输出 JSON（或 - 读 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认入稿（缺省 NF-STASK-032 exit 3 零写）")
    p.add_argument("--reason", help="入稿原因（非空；空 → NF-STASK-033）")
    p.add_argument("--by", default="user")
    p.add_argument("--at", help="accepted_at/submitted_at（provenance，不进摘要）")
    p.add_argument("--model-provider", dest="model_provider", help="模型供应方（submission 元数据；不进 task_digest）")
    p.add_argument("--model-name", dest="model_name", help="模型名（submission 元数据；不进 task_digest）")
    p.add_argument("--model-id", dest="model_id", help="模型 id/版本（可审计）")
    p.add_argument("--model-note", dest="model_note", help="模型备注")

    p = leaf(stps, "verify", "只读复核：<task_id> 复核整条链（task+submissions+acceptances 重算）；--task-file / --submission-file / --acceptance-file 复核单条记录；ok=false → exit 1 + issues", slot_task_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="st_<16hex>")
    p.add_argument("--task-file", help="复核 task JSON 文件")
    p.add_argument("--submission-file", help="复核 submission JSON 文件（需 --root 找任务）")
    p.add_argument("--acceptance-file", help="复核 acceptance JSON 文件（需 --root 找任务与 submission）")

    p = leaf(stps, "chain", "只读追溯：task → slot → submission → acceptance 链；submission 逐条重算 status，acceptance 重算通过才 accepted=true；坏/被改记录进 issues（exit 1）", slot_task_cmd.cmd_chain)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("task_id", metavar="st_<16hex>")

    # ---------------------------------------------------------------- candidate (V6-46)
    cdp = sub.add_parser("candidate", help="V6-46 候选区与真源隔离（nf-candidate-batch/1）：submit/list/show/diff/verify/accept/reject/revise/discard。Agent 输出先落候选区 candidates/batches（不改目标、不写 source），候选保留 target+baseline_digest、task_id、来源 actor/model/provider/context_digest/input_refs 与相对目标的 Myers 行级 diff；accept 需 --confirm --reason 且 target baseline 仍匹配 + 输出校验通过，才写 candidates/acceptances 并把 output.text 应用到 target；reject 不进源；revise 留历史（revision+1）；discard 整批 pending/needs_revision 一次丢弃，accepted 保留；stale/tamper 拒绝")
    _add_json_flag(cdp)
    cdp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    cdps = cdp.add_subparsers(dest="candidate_cmd", required=True, parser_class=NfParser)

    p = leaf(cdps, "submit", "写候选区（不改 target）：把 1..16 个 Agent 输出 JSON（{\"text\": \"...\"}，可带额外字段）写入 <root>/candidates/batches/<batch_id>.json；保留 target+baseline_digest+快照、task_id?、origin{actor,model/provider,context_digest,context?,input_refs}、diff（before/after/stats/hunks）、pending 状态与摘要；缺 --actor/上下文摘要/坏 target→拒；同请求幂等 already=true；只写 candidates/", candidate_cmd.cmd_submit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", help="root 内相对文本目标路径（如 drafts/article.md；必须已存在；不得位于 candidates/）")
    p.add_argument("outputs", nargs="+", metavar="output.json", help="候选输出 JSON（对象，output.text 为替换目标正文的文本；至少 1 个，最多 16 个）")
    p.add_argument("--task-id", dest="task_id", help="可选：V6-45 已存槽位任务 st_<16hex>（用它复核 output_schema/constraints/acceptance）")
    p.add_argument("--label", dest="labels", action="append", help="候选标签（与输出顺序对应；可重复）")
    p.add_argument("--evidence-gap", dest="evidence_gap", action="store_true", help="V6-55：accept 前强制证据缺口审计（nf-evidence-gap-report/1）；正文无 [claim: 标记且有 gaps 时 accept→needs_evidence、不入稿；不传且无标记的旧候选行为不变")
    p.add_argument("--actor", required=True, help="来源 actor（如 agent:v646 / human:alice）")
    p.add_argument("--model-provider", dest="model_provider", help="来源模型供应方（origin.model.provider）")
    p.add_argument("--model-name", dest="model_name", help="来源模型名（origin.model.name）")
    p.add_argument("--model-id", dest="model_id", help="来源模型 id/版本")
    p.add_argument("--model-note", dest="model_note", help="模型备注")
    p.add_argument("--context-digest", dest="context_digest", help="上下文摘要（64hex；=sha256(canonical(context))）")
    p.add_argument("--context-file", dest="context_file", help="模型上下文快照 JSON 文件（给了则自动算 context_digest；须与 --context-digest 一致）")
    p.add_argument("--context-json", dest="context_json", help="模型上下文快照 JSON 字符串")
    p.add_argument("--input-ref", dest="input_ref", action="append", help="输入引用 kind:id:digest[:note]（可重复）")
    p.add_argument("--by", default="user", help="提交人（provenance）")
    p.add_argument("--at", help="ISO8601 提交时间（provenance，不进 batch_id）")

    p = leaf(cdps, "list", "只读：扫 <root>/candidates/batches/*.json 列候选/批次（状态计数、目标、模型、actor）；坏/被改文件进 invalid 不静默跳过", candidate_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(cdps, "show", "只读：显示候选 cd_<16hex>（状态/revision/validation/diff/history/接受记录/当前 target 摘要）或整批 cb_<16hex>；被改→NF-CAND-007", candidate_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="candidate_id|batch_id", help="cd_<16hex> 或 cb_<16hex>")

    p = leaf(cdps, "diff", "只读：候选 output.text 对 target baseline 快照的对照 diff（before/after 全文 + Myers 行级 hunks/stats + baseline/after/current 摘要 + stale）；不写盘", candidate_cmd.cmd_diff)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("candidate_id", metavar="cd_<16hex>")

    p = leaf(cdps, "verify", "只读复核：全部批次或指定 candidate_id/batch_id —— batch_digest/item_digest/派生 id/diff 复算、接受记录摘要与绑定、accepted 目标是否等于 applied_digest；ok=false→exit 1 + issues", candidate_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="candidate_id|batch_id", help="省略=全部批次")

    p = leaf(cdps, "accept", "写门（入稿）：需 --confirm --reason；重读 target 确认 baseline 仍匹配（改过→NF-CAND-020 stale 零写）；重算输出校验（无效→rejected 只写候选区，exit 1 零改 target）；通过才写 candidates/acceptances/<candidate_id>.json 并把 output.text 原子应用到 target；同候选重放幂等 already=true", candidate_cmd.cmd_accept)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("candidate_id", metavar="cd_<16hex>")
    p.add_argument("--confirm", action="store_true", help="显式确认接受入稿（缺省 NF-CAND-030 exit 3 零写）")
    p.add_argument("--reason", help="接受原因（非空；空→NF-CAND-031）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")
    p.add_argument("--batch-id", dest="batch_id", help="可选：批次 id（加速定位/校验候选属于该批）")

    p = leaf(cdps, "reject", "显式拒绝：候选→rejected（不进源、不改 target）；需 --reason；已 rejected 幂等 already=true；accepted/discarded 不能再 reject（NF-CAND-009）", candidate_cmd.cmd_reject)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("candidate_id", metavar="cd_<16hex>")
    p.add_argument("--reason", help="拒绝原因（非空；空→NF-CAND-031）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")
    p.add_argument("--batch-id", dest="batch_id", help=argparse.SUPPRESS)

    p = leaf(cdps, "revise", "再改/要求修改：给 output JSON → revision+1，旧 revision（output/diff/validation）归档进 history，status→pending；不给 output → status=needs_revision（须再 revise 出新 output 才能 accept）；accepted/discarded 终态不可 revise；需 --reason", candidate_cmd.cmd_revise)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("candidate_id", metavar="cd_<16hex>")
    p.add_argument("output_file", nargs="?", metavar="output.json|-", help="修订后的输出 JSON（省略=仅标记 needs_revision）")
    p.add_argument("--reason", help="再改/要求修改原因（非空；空→NF-CAND-031）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")
    p.add_argument("--batch-id", dest="batch_id", help=argparse.SUPPRESS)

    p = leaf(cdps, "discard", "整批丢弃：把该批所有 pending/needs_revision 候选一次置 discarded（不改 target；accepted 保留；rejected 保留）；需 --reason；无可丢→already=true 幂等", candidate_cmd.cmd_discard)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("batch_id", metavar="cb_<16hex>")
    p.add_argument("--reason", help="丢弃原因（非空；空→NF-CAND-031）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    # ---------------------------------------------------------------- evidence-gap (V6-55)
    egp = sub.add_parser("evidence-gap", help="V6-55 证据缺口提示（nf-evidence-gap-report/1 · link/operation/list）：audit/show/list/link。对候选/提交正文逐句/数字审计 citations/claims：无引用→needs_evidence（不自动当事实）；引用未知/claim 未核验→invalid_evidence；source→claim→evidence 全链 valid→supported；gaps 带 path/offset/line/span + fix/fix_target 可一键跳补来源；link 把 gap 显式绑定真实 verified claim（claim-ledgers + claim-evidence 同链）后重检；candidate accept 在 evidence_gap=true 或正文含 [claim: 标记时以本审计为门，有 gaps 只能 needs_evidence（status=needs_evidence、target 不变、不入稿）")
    _add_json_flag(egp)
    egp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（candidates/ claim-ledgers/ claim-evidence/ evidence-gap-reports/ evidence-gap-links/）")
    egps = egp.add_subparsers(dest="evidence_gap_cmd", required=True, parser_class=NfParser)

    p = leaf(egps, "audit", "只读零写：审计 candidate（--candidate-id）/ 已存 submission（--submission-id）/ 内联输出（--output-file 或 --text-file/--text）的 output.text → nf-evidence-gap-report/1；逐句/数字：无引用→needs_evidence/no_source；引用未知/claim 缺/未核验→invalid_evidence/claim_missing；ledger/evidence 被改或缺失→invalid_evidence/evidence_mismatch；仅 source→claim→evidence 全链 valid→supported；纯标题/分隔线/代码块不当作可断言句；gaps[].fix_target 带 line/span/path/link_cmd/recheck_cmd；同输入同 report_digest/id；有无缺口 audit 都 exit 0", evidence_gap_cmd.cmd_audit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--candidate-id", dest="candidate_id", help="候选 id cd_<16hex>（审计其 output.text）")
    p.add_argument("--submission-id", dest="submission_id", help="已存 slot-task-submission id（审计其 output.text）")
    p.add_argument("--output-file", dest="output_file", help="内联输出 JSON 文件（含 text；- 为 stdin）")
    p.add_argument("--text-file", dest="text_file", help="内联纯文本文件（- 为 stdin）")
    p.add_argument("--text", help="内联文本字符串")
    p.add_argument("--subject-id", dest="subject_id", help="内联对象 id（默认 inline；仅字母数字 . _ -）")

    p = leaf(egps, "show", "只读：按 report_id 取回 <root>/evidence-gap-reports/<id>.json 并复核 schema/report_digest/id；缺→NF-EG-004；被改/改名→NF-EG-040", evidence_gap_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--report-id", "--report", dest="report_id", required=True, help="egr_<16hex>")

    p = leaf(egps, "list", "只读：列已存证据缺口报告与 link 记录（可 --candidate-id / --subject-id / --subject-kind / --status 过滤）；坏/被改善件进 invalid 不静默跳过；list_digest 可复算", evidence_gap_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--candidate-id", dest="candidate_id", help="只看该候选的报告/链接")
    p.add_argument("--subject-id", dest="subject_id", help="按 subject.id 过滤")
    p.add_argument("--subject-kind", dest="subject_kind", help="candidate|submission")
    p.add_argument("--status", help="按报告 status 过滤：all_supported|needs_evidence|invalid_evidence")

    p = leaf(egps, "link", "写 op（fs_write + capability edit + consent；需 --confirm --reason）：把 gap 显式绑定到真实 verified claim（claim-ledgers/<ledger_id>.json + claim-evidence/<evidence_sha256>.json 实链校验；伪造/未知/未核验/缺 evidence→NF-EG-030/031/032 零写）；写 <root>/evidence-gap-links/<kind>-<id>-<digest16>.json 并重检 report 返回（status/gap_count/report_id 可追）；同 gap 同 claim 幂等 already=true", evidence_gap_cmd.cmd_link)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--candidate-id", dest="candidate_id", help="候选 id cd_<16hex>")
    p.add_argument("--submission-id", dest="submission_id", help="已存 submission id")
    p.add_argument("--output-file", dest="output_file", help="内联输出 JSON 文件（- 为 stdin）")
    p.add_argument("--text-file", dest="text_file", help="内联纯文本文件（- 为 stdin）")
    p.add_argument("--text", help="内联文本字符串")
    p.add_argument("--subject-id", dest="subject_id", help="内联对象 id（默认 inline）")
    p.add_argument("--gap-id", dest="gap_id", required=True, help="evidence-gap audit 报告的 gaps[].id（如 gap_2）")
    p.add_argument("--claim-id", dest="claim_id", required=True, help="claim-ledgers 中已登记且 verified 的 claim id（不能用伪造/未知 id）")
    p.add_argument("--ledger-id", dest="ledger_id", help="可选：ledger id（省略则跨 claim-ledgers/*.json 找唯一 claim）")
    p.add_argument("--confirm", action="store_true", help="显式确认补源（缺省 NF-EG-012 exit 3 零写）")
    p.add_argument("--reason", default="", help="补源原因（必填非空；空→NF-EG-013 零写）")
    p.add_argument("--by", default="local", help="操作人")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    # ---------------------------------------------------------------- human-confirm (V6-56)
    hcp = sub.add_parser("human-confirm", help="V6-56 人工确认点（恒真）：confirm/batch/show/list/verify/gate/gate-apply。具名人类 principal{id,kind:human,name,role?} 对 subject{kind,id,digest,path?} 写 nf-human-confirmation/1（confirmation_digest 可复算）；机器/模型身份、空 reason、无 digest 拒；batch 必须显式列全每个 subject digest（缺项/计数/一键全选拒）；human-gate 恒真门：AI-origin 内容没有匹配 digest 的具名人类确认→blocked（export/deliver/mark-reviewed 不可；accepted=true 不能绕过），非 AI（显式 ai_origin=false）免确认给理由；human-gate-apply 仅 gate=allow 写回执；确认只增不改不覆盖，show/verify/list 可追到人，被改 tamper fail")
    _add_json_flag(hcp)
    hcp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（human-confirmations/ human-confirmation-batches/ human-gate-actions/）")
    hcps = hcp.add_subparsers(dest="human_confirm_cmd", required=True, parser_class=NfParser)

    def _hc_principal(p):
        p.add_argument("--principal-id", dest="principal_id", help="人类 principal id（如 human:alice / user:alice；机器身份拒）")
        p.add_argument("--principal-name", dest="principal_name", help="人类姓名（具名；必填）")
        p.add_argument("--principal-role", dest="principal_role", help="可选：角色（如 editor/approver）")
        p.add_argument("--principal-json", dest="principal_json", help="可选：principal JSON 文件（- 为 stdin）{id,kind:\"human\",name,role?}")

    def _hc_subject(p, for_gate=False):
        p.add_argument("--subject-kind", dest="subject_kind", help="subject 类型（candidate|task-result|local-run|ai-action|artifact|deliverable|…）")
        p.add_argument("--subject-id", dest="subject_id", help="subject id")
        p.add_argument("--subject-digest", dest="subject_digest", help="被确认内容 sha256（64 位小写 hex；确认必须有 digest；gate 的 task-result 可省略从 result_digest 推导）")
        p.add_argument("--subject-path", dest="subject_path", help="可选：subject root 相对路径")
        if for_gate:
            p.add_argument("--ai-origin", dest="ai_origin", action="store_true", help="显式声明 AI-origin（需人类确认）")
            p.add_argument("--non-ai", dest="non_ai", action="store_true", help="显式声明非 AI（ai_origin=false；免确认但给理由）")
            p.add_argument("--subject-json", dest="subject_json", help="subject JSON 文件（对象或数组；- 为 stdin），可含 ai_origin")
            p.add_argument("--subjects-file", dest="subjects_file", help="多个 subject 的 JSON 数组文件（- 为 stdin）")

    p = leaf(hcps, "confirm", "写 op（fs_write + capability edit + consent；需 --confirm、非空 --reason、具名人类 --principal-id/--principal-name）：对单个 subject 写 <root>/human-confirmations/hc_<16hex>.json（nf-human-confirmation/1）；kind!=human/机器身份→NF-HC-002；空 reason→NF-HC-003；无 digest→NF-HC-004；同内容幂等 already=true；只增不改不覆盖；拒绝 batch_id/method=batch", human_confirm_cmd.cmd_confirm)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    _hc_subject(p)
    _hc_principal(p)
    p.add_argument("--reason", default="", help="确认原因（必填非空；空→NF-HC-003 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认（缺省 NF-HC-003 零写；不是默认选中/点击计数）")
    p.add_argument("--at", help="ISO8601 时间（可选；进凭证与 confirmation_digest）")

    p = leaf(hcps, "batch", "写 op（fs_write + capability edit + consent；需 --confirm、非空 --reason、具名人类）：批量显式确认 → 写每项 nf-human-confirmation/1（method=batch、batch_id）+ <root>/human-confirmation-batches/hcb_<16hex>.json；必须显式给 --subjects-file/--subjects-json（每项 kind/id/digest）且 --subject-digest 逐项列全或 --subject-digests-file；缺项/多项/重复/仅计数/一键全选→NF-HC-020/021 零写；同输入幂等 already=true", human_confirm_cmd.cmd_batch)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--subjects-file", dest="subjects_file", help="subjects JSON 数组文件（- 为 stdin）")
    p.add_argument("--subjects-json", dest="subjects_json", help="subjects JSON 数组字符串")
    p.add_argument("--subject-digest", dest="subject_digest", action="append", help="显式逐项列出每个 subject 的 digest（可重复；必须与 subjects 的 digest 一一对应）")
    p.add_argument("--subject-digests-file", dest="subject_digests_file", help="digest JSON 数组文件（- 为 stdin）")
    p.add_argument("--subject-digests-json", dest="subject_digests_json", help="digest JSON 数组字符串")
    _hc_principal(p)
    p.add_argument("--reason", default="", help="批量确认原因（必填非空）")
    p.add_argument("--confirm", action="store_true", help="显式确认（缺省 NF-HC-003 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(hcps, "show", "只读：按 confirmation_id 取回并复核 <root>/human-confirmations/<id>.json（schema/人类身份/confirmed_by/subject_digest/confirmation_digest/id）；被改→NF-HC-040；含 human id/name/role/at/reason（可追到人）", human_confirm_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirmation-id", "--confirmation", dest="confirmation_id", required=True, help="hc_<16hex>")

    p = leaf(hcps, "verify", "只读：复核单条确认 → nf-human-confirm-verify/1（ok,confirmation_digest,recomputed_digest,subject,principal,issues,verify_digest）；被改/缺→ok=false + issues（NF-HC-040/005），exit 0", human_confirm_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirmation-id", "--confirmation", dest="confirmation_id", required=True, help="hc_<16hex>")

    p = leaf(hcps, "list", "只读：列已存确认凭证/批次（可按 --subject-id/--subject-kind/--subject-digest/--principal-id/--batch-id/--method 过滤）；坏或被改记录进 invalid 不静默跳过（ok=false）；list_digest 可复算", human_confirm_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--subject-id", dest="subject_id", help="按 subject.id 过滤")
    p.add_argument("--subject-kind", dest="subject_kind", help="按 subject.kind 过滤")
    p.add_argument("--subject-digest", dest="subject_digest", help="按 subject.digest 过滤")
    p.add_argument("--principal-id", dest="principal_id", help="按 human principal.id 过滤")
    p.add_argument("--batch-id", dest="batch_id", help="按 batch_id 过滤")
    p.add_argument("--method", choices=["single", "batch"], help="按 method 过滤")

    p = leaf(hcps, "gate", "只读零写：恒真人工确认门 → nf-human-gate/1。对 subject(s) 判定 ai_origin（显式 ai_origin、已知 AI kind candidate/task-result/local-run/ai-action/ai-output/ai-proposal、未知默认 fail-closed）；AI-origin 必须有匹配 kind+id+digest 的具名人类确认（或 V6-53 合法 legacy task-confirmation）否则 state=missing→decision=blocked；显式 --non-ai/ai_origin=false 免确认并给理由；accepted=true 旧接受不能绕过；确认记录被改→blocked；gate_digest 可复算", human_confirm_cmd.cmd_gate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--action", required=True, choices=["export", "deliver", "mark-reviewed"], help="被检查的动作")
    _hc_subject(p, for_gate=True)

    p = leaf(hcps, "gate-apply", "写 op（fs_write + capability edit + consent；需 --confirm、非空 --reason）：执行受恒真门保护的 export/deliver/mark-reviewed。gate=blocked → NF-HC-030 零写（accepted=true 不能绕过）；allow → 写 <root>/human-gate-actions/hga_<16hex>.json（nf-human-gate-action/1，含 subjects/确认人/legacy/non_ai/gate_digest）；同内容幂等 already=true", human_confirm_cmd.cmd_gate_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--action", required=True, choices=["export", "deliver", "mark-reviewed"], help="要放行的动作")
    _hc_subject(p, for_gate=True)
    p.add_argument("--reason", default="", help="动作原因（必填非空）")
    p.add_argument("--confirm", action="store_true", help="显式确认执行（缺省 NF-HC-003 零写）")
    p.add_argument("--by", help="操作人（默认 local）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    # ---------------------------------------------------------------- projection (V6-30)
    # ---------------------------------------------------------------- action (V6-47)
    atp = sub.add_parser("action", help="V6-47 AI 动作 = 类型化操作（nf-ai-action/1 · nf-action-journal/1 · nf-ai-doc/1）：kinds/preview/show/journal/sessions/replay/verify/apply/undo/redo/reject/session-undo。AI 只能调已注册类型化 op（slot-edit/block-rewrite/suggestion-insert/query/validate）；append-text 等未注册 kind 拒；mutating 先 preview（不写 target）→ apply（--confirm，校验 before_digest/契约）→ undo/redo；session-undo 整会话回滚到初始/指定 seq；replay 从 journal 重建状态 digest 与执行一致；journal 只追加、seq/prev/entry_digest 断链或篡改拒")
    _add_json_flag(atp)
    atp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    atps = atp.add_subparsers(dest="action_cmd", required=True, parser_class=NfParser)

    p = leaf(atps, "kinds", "只读：已注册 AI 动作 kind 白名单（slot-edit/block-rewrite/suggestion-insert/query/validate）+ mutating + arg_schema + kinds_digest；没有 append-text/直接写文本 op", ai_action_cmd.cmd_kinds)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(atps, "preview", "注册 kind 的 preview：mutating kind 只写 journal 的 preview 事件（不写 target；before_digest/after_digest/diff/affected/before_text/after_text）；query/validate 只读零写（root 零变化）；缺失/未注册 kind→NF-ACT-002；参数/槽位/块不存在→NF-ACT-006", ai_action_cmd.cmd_preview)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--kind", required=True, help="注册 kind：slot-edit|block-rewrite|suggestion-insert|query|validate（append-text 等未注册 kind→NF-ACT-002 拒）")
    p.add_argument("--target", required=True, help="root 内相对路径的 nf-ai-doc/1 文档（如 drafts/doc.json）；不得位于 agent-sessions/")
    p.add_argument("--args", help="类型化参数 JSON（如 slot-edit 的 {\"slot\":\"SLT-01\",\"text\":\"新文本\"}；query {\"query\":\"x\"}；validate {\"required_terms\":[\"x\"]}）")
    p.add_argument("--args-file", dest="args_file", help="参数 JSON 文件路径（- 表示 stdin）")
    p.add_argument("--actor", required=True, help="来源 actor（如 agent:v647 / human:alice）")
    p.add_argument("--model", help="可选：模型名（actor.model）")
    p.add_argument("--provider", help="可选：供应方（actor.provider）")
    p.add_argument("--session", help="可选：已有会话 as_<16hex>；省略则按 actor/goal/at 派生新会话")
    p.add_argument("--goal", help="可选：会话目标（首次 preview 时写入 journal）")
    p.add_argument("--at", help="ISO8601 时间（进 action_id/journal；测试可固定）")
    p.add_argument("--by", help="操作人（默认 actor.agent）")

    p = leaf(atps, "show", "只读：按 action_id 或 session_id+--seq 显示动作（status/events/preview.before/after/diff/affected/result_digest/actor）；被改 journal→NF-ACT-040/041/042", ai_action_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("action_id", nargs="?", metavar="aa_<16hex>", help="动作 id（省略则需 --session + --seq）")
    p.add_argument("--session", help="可选：会话 as_<16hex>（加速定位/限定）")
    p.add_argument("--seq", type=int, help="可选：事件序号（按 session+seq 找动作）")

    p = leaf(atps, "journal", "只读：显示完整 nf-action-journal/1（entries seq/event/action_id/at/by/prev_digest/payload/entry_digest + head_digest + journal_digest）；复算摘要链，篡改→NF-ACT-040，seq/prev 断链→NF-ACT-041", ai_action_cmd.cmd_journal)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="as_<16hex>")

    p = leaf(atps, "sessions", "只读：扫 <root>/agent-sessions/as_*/journal.json 列会话（entry/action 计数、previewed/applied/undone/rejected、head_digest）；坏/被改/缺 journal 进 invalid 不静默跳过", ai_action_cmd.cmd_sessions)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(atps, "replay", "只读：从 journal 事件重建每个 target 的 canonical 文本/digest（--to-seq 默认全部 seq）；steps 逐事件 state_digest；states replayed_digest vs live_digest（matches_live/matches_journal）；ok=issues 为空；replay_digest 可复算", ai_action_cmd.cmd_replay)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="as_<16hex>")
    p.add_argument("--to-seq", dest="to_seq", type=int, default=None, help="可选：回放到该事件序号（默认全部事件）")

    p = leaf(atps, "verify", "只读：复核 all/--session 的 journal 链（entry_digest/head_digest/journal_digest/seq/prev）、preview 快照自洽与 live target 摘要；issues 逐条带 code/path/message/fix；ok=issues 为空；verify_digest 可复算", ai_action_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--session", help="可选：只核对该会话 as_<16hex>")

    p = leaf(atps, "apply", "写门：需 --confirm（缺→NF-ACT-030 零写）；只接受 previewed（其他→NF-ACT-005）；重读 target 校验 before_digest（变→NF-ACT-020 stale 零写）+ 按 args 重算 after_digest 契约复核；通过才原子写 target 并追加 apply 事件；已 applied 幂等 already=true", ai_action_cmd.cmd_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("action_id", metavar="aa_<16hex>")
    p.add_argument("--confirm", action="store_true", help="显式确认应用（缺省 NF-ACT-030 exit 3 零写）")
    p.add_argument("--session", help="可选：会话 as_<16hex>（限定定位）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    p = leaf(atps, "undo", "写门：需 --confirm；撤销 applied 动作（默认取 --session 中最近 applied；或给 action_id）——校验 live==after_digest 后把 target 恢复到 before_digest 并追加 undo 事件；同一 target 必须先撤销更晚应用（否则 NF-ACT-005）；已 undone 幂等 already=true", ai_action_cmd.cmd_undo)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("action_id", nargs="?", metavar="aa_<16hex>", help="省略则需 --session（取最近 applied）")
    p.add_argument("--session", help="会话 as_<16hex>（省略 action_id 时必填）")
    p.add_argument("--confirm", action="store_true", help="显式确认撤销（缺省 NF-ACT-030 exit 3 零写）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    p = leaf(atps, "redo", "写门：需 --confirm；重做 undone 动作（默认取 --session 最近 undone；或给 action_id）——live 必须等于 before_digest（否则 NF-ACT-020），写回 after_text 并追加 redo 事件（redo_count++）；已 applied 幂等 already=true", ai_action_cmd.cmd_redo)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("action_id", nargs="?", metavar="aa_<16hex>", help="省略则需 --session（取最近 undone）")
    p.add_argument("--session", help="会话 as_<16hex>（省略 action_id 时必填）")
    p.add_argument("--confirm", action="store_true", help="显式确认重做（缺省 NF-ACT-030 exit 3 零写）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    p = leaf(atps, "reject", "拒绝 preview（不改 target；只追加 reject 事件）：需 --reason（空→NF-ACT-031 零写）；只接受 previewed（其他→NF-ACT-005）；已 rejected 幂等 already=true", ai_action_cmd.cmd_reject)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("action_id", metavar="aa_<16hex>")
    p.add_argument("--reason", help="拒绝原因（非空；空→NF-ACT-031）")
    p.add_argument("--session", help="可选：会话 as_<16hex>（限定定位）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    p = leaf(atps, "session-undo", "写门（整会话撤销）：需 --confirm；to_seq（默认 0=初始）及以前状态保留，之后 applied 的动作按 apply/redo 序号倒序逐条追加 undo 事件并把每个 target 恢复到该 seq 的 journal 状态；journal 永不删旧事件；live 漂移→NF-ACT-020 零写；无动作可撤→already=true", ai_action_cmd.cmd_session_undo)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="as_<16hex>")
    p.add_argument("--to-seq", dest="to_seq", type=int, default=0, help="目标事件序号（默认 0=初始状态；保留 seq<=to_seq 的效果）")
    p.add_argument("--confirm", action="store_true", help="显式确认整会话撤销（缺省 NF-ACT-030 exit 3 零写）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    # ---------------------------------------------------------------- context (V6-48)
    ctp = sub.add_parser("context", help="V6-48 上下文装配单（nf-context-manifest/1 · nf-context-list/1 · nf-context-verify/1）：assemble/show/list/verify。每次 AI 调用生成并保存「所见清单」：纳入的文档/块/约束/证据、token 预算与估算口径、裁剪决定、context_digest；按 call_id 可查 AI 当时看到什么；同输入/预算/策略同 digest；超预算按确定顺序截断/丢弃并记录 before/after/reason；被改校验拒绝")
    _add_json_flag(ctp)
    ctp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    ctps = ctp.add_subparsers(dest="context_cmd", required=True, parser_class=NfParser)

    p = leaf(ctps, "assemble", "写 op（fs_write + capability edit + consent）：从 V6-45 槽位任务（--task-id / --task-file）的 constraints/acceptance/file refs + 显式 --refs/--refs-file 收集 document|block|constraint|evidence，按 token_budget 用 priority-v1（constraint→evidence→block→document）裁剪，生成 nf-context-manifest/1 并保存 <root>/context-manifests/<call_id>.json；缺/坏 ref、digest 不符→NF-CTX-010/014 带 path/fix；token_budget 必填（缺/负→NF-CTX-001）；同 call_id 同 digest 幂等，不同→NF-CTX-005 冲突", context_cmd.cmd_assemble)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--call-id", dest="call_id", required=True, help="调用 id（每次 AI 调用唯一；^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$；清单按它保存/查询）")
    p.add_argument("--task-id", dest="task_id", help="V6-45 已存任务 st_<16hex>（与 --task-file 二选一）")
    p.add_argument("--task-file", dest="task_file", help="V6-45 nf-slot-task/1 JSON 文件（- 表示 stdin；与 --task-id 二选一）")
    p.add_argument("--token-budget", dest="token_budget", type=int, required=True, help="显式 token 预算（非负整数；0 合法=全部 dropped；无默认无界预算）")
    p.add_argument("--refs", help="显式 refs JSON 数组（每项 {kind:document|block|constraint|evidence, ref, path?|text?, digest?, start_line?, end_line?}）")
    p.add_argument("--refs-file", dest="refs_file", help="显式 refs JSON 文件（- 表示 stdin）")
    p.add_argument("--strategy", help="选择策略（只支持 priority-v1；缺省即它）")
    p.add_argument("--at", help="ISO8601 装配时间（可选；不进 context_digest）")
    p.add_argument("--by", default="local", help="装配人（可选；不进 context_digest）")

    p = leaf(ctps, "show", "只读：按 call_id 取回 nf-context-manifest/1 = 「AI 当时看到什么」：items（kind/ref/path/digest/text_digest/tokens/full_tokens/included/truncated/order/reason/source）、decisions（included|truncated|dropped,before/after,reason）、skipped、context_text、token_budget/tokens_used、token_estimate、context_digest；被改→NF-CTX-040/041/042，缺→NF-CTX-004", context_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("call_id", metavar="call_id")

    p = leaf(ctps, "list", "只读：扫 <root>/context-manifests/*.json 列每份清单摘要（call_id/id/task_id/tokens_used/token_budget/items 计数/context_digest/at）；坏/被改/文件名与 call_id 不符进 invalid（不静默跳过）", context_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(ctps, "verify", "只读：复核全部或 --call 的清单：schema、context_digest/id 复算、tokens_used==estimate(context_text)<=token_budget、items/decisions 对齐与 tokens/before/after 一致；issues 逐条 code/path/message/fix；ok=issues 为空；verify_digest 可复算", context_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--call", help="可选：只核对该 call_id（缺省核对全部）")

    # ---------------------------------------------------------------- constraint (V6-49)
    cpt = sub.add_parser("constraint", help="V6-49 约束包（nf-constraint-pack/1 · nf-constraint-report/1 · nf-constraint-list/1 · nf-constraint-validate/1 · nf-constraint-attachment/1）：save/show/list/validate/eval/attach。可复用约束包（必须/禁止词、必含字段、字数、语气、引用要求）；违规带 rule_id/path/offset/line/column/context；版本化/id+version 不可变；按 rule 启用/禁用；挂到 task/recipe 并在 candidate 接受门判定；随 V6-48 context assemble 注入规则文本")
    _add_json_flag(cpt)
    cpt.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（constraint-packs/ 所在）")
    cps = cpt.add_subparsers(dest="constraint_cmd", required=True, parser_class=NfParser)

    p = leaf(cps, "save", "写 op（capability edit + consent）：校验并归一化 nf-constraint-pack/1（rules 数据白名单 required_terms/forbidden_terms/required_fields/length/tone/citation + level must|must_not|should + params + enabled/message/fix；无 eval/脚本/正则），计算 pack_digest，保存 <root>/constraint-packs/<id>/<version>.json；同 id+version 同 digest 幂等，不同 digest→NF-CPT-005 不可覆盖（改包=新 version）；schema/语义错→NF-CPT-002/003/006 带 path", constraint_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--pack", required=True, help="nf-constraint-pack/1 JSON 文件（- 表示 stdin；pack_digest 可省略由核心计算，给了必须一致→NF-CPT-014）")

    p = leaf(cps, "show", "只读：取已存约束包（--id [+--version]；缺省取最高 semver），复核 schema/路径 id+version/pack_digest 复算；被改/伪造→NF-CPT-014，缺→NF-CPT-004", constraint_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="pack_id", required=True, help="约束包 id（cp_*）")
    p.add_argument("--version", help="semver 版本（缺省=最高有效版本）")

    p = leaf(cps, "list", "只读：扫 <root>/constraint-packs/<id>/<version>.json 列出 pack id/version/title/pack_digest/rule_count/enabled_rule_count；坏/被改/改名进 invalid 不静默跳过；list_digest 可复算", constraint_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(cps, "validate", "只读：校验约束包（--pack file.json 内联，或 --root D --id cp_* [--version] 已存）：schema + 规则语义（未知 kind/未知参数/缺参/范围/重复 id/非法 path/非法引用语法）→ nf-constraint-validate/1（ok/issues[code,severity,path,message,fix]/pack 归一化含 pack_digest/validate_digest）；不写盘", constraint_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--pack", help="内联 nf-constraint-pack/1 JSON 文件（- 表示 stdin）")
    p.add_argument("--id", dest="pack_id", help="已存约束包 id（需 --root）")
    p.add_argument("--version", help="已存包版本（缺省=最高）")

    p = leaf(cps, "eval", "只读：按包判定输出/文本 → nf-constraint-report/1（passed/violations[]{code,rule_id,pack_id,pack_version,pack_digest,rule_kind,level,severity,path,message,expected,found,fix,offset,line,column,match,context,details}/rules 状态/counts/target/report_digest）。必需词缺失→rule_id+path+expected；禁止词/语气禁用标记出现→offset(0-based Unicode 标量)/line(1-based)/column/match/context；必含字段/长度(Unicode 标量 CRLF→LF 同 V6-25 chars)/语气必需标记/引用语法与指定 refs；多规则多违规全列（≤2000，truncated）；disabled_rules 显式关闭规则（未知 rule→NF-CPT-006）；passed=violations 为空（should 为 warning 仍阻断）", constraint_cmd.cmd_eval)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="pack_id", help="已存约束包 id（需 --root；与 --pack 二选一）")
    p.add_argument("--version", help="已存包版本（缺省=最高）")
    p.add_argument("--digest", help="期望的 pack_digest（给了必须与当前一致→否则 NF-CPT-014）")
    p.add_argument("--pack", help="内联 nf-constraint-pack/1 JSON 文件（- 表示 stdin；与 --id 二选一）")
    p.add_argument("--output", help="候选输出 JSON 文件（任意 JSON，约束 path 相对它；候选通常 {\"text\":\"...\"}；- 表示 stdin）")
    p.add_argument("--text", help="纯文本（核心按 {\"text\": text} 判；与 --output/--text-file 互斥）")
    p.add_argument("--text-file", dest="text_file", help="纯文本 UTF-8 文件（- 表示 stdin；大文本≤8MiB）")
    p.add_argument("--disable", action="append", metavar="RULE_ID", help="可重复：本次判定关闭该 rule（仅本次，不改包；必须存在于所选包）")

    p = leaf(cps, "attach", "写 op（需 --confirm --reason；capability edit + consent）：把 pinned 约束包 {id,version,digest,disabled_rules?} 挂到 --target task（--task-id：生成新 task_digest/id 的新任务版本，旧任务文件不变=旧引用 pinned；新 task_id 用于后续 candidate submit）或 --target recipe（--recipe-path root 内相对路径：写 recipe.constraint_packs，同 id 替换/新增；写回前校验 nf-recipe/1）；--disable-rule 可重复（规则级禁用，未知 rule→NF-CPT-006）；缺 confirm→NF-CPT-032，空 reason→NF-CPT-033，digest 不符→NF-CPT-014，包不存在→NF-CPT-004", constraint_cmd.cmd_attach)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--target", choices=["task", "recipe"], required=True, help="挂接目标类型")
    p.add_argument("--task-id", dest="task_id", help="target=task：已存槽位任务 st_<16hex>")
    p.add_argument("--recipe-path", dest="recipe_path", help="target=recipe：root 内相对 recipe JSON 路径（如 recipes/rcp-demo.json）")
    p.add_argument("--id", dest="pack_id", required=True, help="约束包 id（cp_*）")
    p.add_argument("--version", help="要钉住的版本（缺省=最高有效版本）")
    p.add_argument("--digest", help="可选：期望 pack_digest（不一致→NF-CPT-014）")
    p.add_argument("--disable-rule", action="append", dest="disable_rule", metavar="RULE_ID", help="可重复：挂接处关闭该 rule（存于 disabled_rules；重挂时给完整列表=可重新启用）")
    p.add_argument("--confirm", action="store_true", help="显式确认挂接（缺省 NF-CPT-032 exit 3 零写）")
    p.add_argument("--reason", default="", help="挂接原因（必填非空；空→NF-CPT-033）")
    p.add_argument("--by", default="user", help="挂接人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    # ---------------------------------------------------------------- provider / route (V6-50)
    prv = sub.add_parser("provider", help="V6-50 供应商能力卡（nf-provider-capability/1 · nf-provider-list/1 · nf-provider-validate/1）：save/show/list/validate。provider 声明 kind local|online、capabilities、context_limit(tokens)、cost{amount,unit:usd_per_1k_tokens}、privacy_level(public<organization<private<local_only)、offline、availability、limits、stats；provider_digest 可复算；卡不含密钥、不联网")
    _add_json_flag(prv)
    prv.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（provider-cards/ 所在）")
    prvs = prv.add_subparsers(dest="provider_cmd", required=True, parser_class=NfParser)

    p = leaf(prvs, "save", "写 op（capability edit + consent）：归一化 nf-provider-capability/1 + provider_digest，保存 <root>/provider-cards/<id>.json（canonical 原子写）；缺省 version=1.0.0/limits=[]/availability=available/stats={}；同摘要幂等；同 id 新内容覆盖为新 digest（旧 route plan 复核→stale）；schema/枚举/负数/重复能力→NF-RTE-002/003；声明 provider_digest 不符→NF-RTE-014", provider_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--card", required=True, help="nf-provider-capability/1 JSON 文件（- 表示 stdin；provider_digest 可省略由核心计算）")

    p = leaf(prvs, "show", "只读：取已存 provider 能力卡（复核 schema/id/文件名/provider_digest 复算）；缺→NF-RTE-004；被改/改名/摘要不符→NF-RTE-014", provider_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="provider id（^[a-z][a-z0-9_-]{1,63}$）")

    p = leaf(prvs, "list", "只读：扫 <root>/provider-cards/*.json 列出全部能力卡（含 kind local/online、capabilities、context_limit、cost、privacy_level、offline、availability、limits、stats、provider_digest）；坏/被改/改名/摘要不符进 invalid 不静默跳过；list_digest 可复算", provider_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(prvs, "validate", "只读：校验能力卡（--card file.json 内联，或 --root D --id ID 已存）→ nf-provider-validate/1（ok/source/card 归一化/provider_digest/issues[code,path,message,fix]/validate_digest）；不写盘", provider_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--card", help="内联 nf-provider-capability/1 JSON 文件（- 表示 stdin）")
    p.add_argument("--id", help="已存 provider id")

    rt = sub.add_parser("route", help="V6-50 模型无关路由（nf-routing-request/1 · nf-route-plan/1 · nf-route-list/1 · nf-route-verify/1 · nf-provider-needs-attachment/1）：plan/save/show/list/verify/attach-needs。needs 只声明能力/上下文/隐私/离线/成本，不写 provider/model 名；候选列全部 local+online 并给 eligible/missing/score/why；无合格→chosen=null 不静默 fallback；换 provider 不改 task/recipe 做法")
    _add_json_flag(rt)
    rt.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（provider-cards/ route-plans/ slot-tasks/ recipes/ 所在）")
    rts = rt.add_subparsers(dest="route_cmd", required=True, parser_class=NfParser)

    for nm, hlp, fn in [
        ("plan", "只读：按模型无关 needs 计算路由计划 → nf-route-plan/1；--needs file.json（needs 对象）/ --request file.json（nf-routing-request/1）/ --task-id st_…（task.provider_needs）/ --recipe-path rel（recipe.provider_needs）四选一；candidates 永远列全部 local+online（不合格也列并给 missing{need,value,required,actual,message} + met + score + why）；chosen=最高分合格卡，无合格→null、routable=false；任一能力卡无效/被改→blocked=true、chosen=null（fail-closed）、invalid_providers 列出", provider_cmd.cmd_route_plan),
        ("save", "写 op（capability edit + consent）：同 plan 计算并保存 <root>/route-plans/rp_<plan_digest[:16]>.json（canonical 原子写）；同 id 同 digest 幂等；已存在但被改/不一致→NF-RTE-014 拒覆盖", provider_cmd.cmd_route_save),
    ]:
        p = leaf(rts, nm, hlp, fn)
        p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        p.add_argument("--needs", help="needs 对象 JSON 文件（- 表示 stdin）")
        p.add_argument("--request", help="nf-routing-request/1 JSON 文件（- 表示 stdin）")
        p.add_argument("--task-id", dest="task_id", help="已存槽位任务 st_…（读 task.provider_needs）")
        p.add_argument("--recipe-path", dest="recipe_path", help="root 内相对 recipe JSON 路径（读 recipe.provider_needs）")

    p = leaf(rts, "show", "只读：取已存路线计划（复核 schema/id/plan_digest 复算；被改/改名→NF-RTE-014；缺→NF-RTE-004）；过期检查用 route verify", provider_cmd.cmd_route_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="路线计划 id（rp_<16hex>）")

    p = leaf(rts, "list", "只读：扫 <root>/route-plans/*.json 列出计划摘要（id/plan_digest/needs_digest/chosen_provider_id/candidate_count/eligible_count/routable/blocked）；坏/被改/改名进 invalid 不静默跳过；list_digest 可复算", provider_cmd.cmd_route_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(rts, "verify", "只读：复核路线计划（--id rp_… 已存 或 --plan file.json 内联）→ nf-route-verify/1：plan_digest 复算（被改→NF-RTE-014）、catalog_digest 与当前能力卡目录比对（变化→stale=true/NF-RTE-014 过期）、按 needs+当前能力卡重算比对 plan_digest/id（候选/chosen/缺项/理由被改→NF-RTE-020）；ok=issues 为空；verify_digest 可复算", provider_cmd.cmd_route_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", help="已存路线计划 id（rp_<16hex>）")
    p.add_argument("--plan", help="内联 nf-route-plan/1 JSON 文件（- 表示 stdin）")

    p = leaf(rts, "attach-needs", "写 op（需 --confirm --reason；capability edit + consent）：把模型无关 needs 挂到 --target task（--task-id：生成新 task_digest/id 的新任务版本，旧任务文件不变；provider_needs 进 task_digest）或 --target recipe（--recipe-path：写 recipe.provider_needs，canonical 写回；recipe digest 随之变化，调用方升 version）；needs 不含 provider/model 名；换 provider 不改 provider_needs/target_digest；缺 confirm→NF-RTE-032、空 reason→NF-RTE-033、target 坏→NF-RTE-021/022 零写", provider_cmd.cmd_attach_needs)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--target", choices=["task", "recipe"], required=True, help="挂接目标类型")
    p.add_argument("--task-id", dest="task_id", help="target=task：已存槽位任务 st_<16hex>")
    p.add_argument("--recipe-path", dest="recipe_path", help="target=recipe：root 内相对 recipe JSON 路径")
    p.add_argument("--needs", required=True, help="needs 对象 JSON 文件（- 表示 stdin；只含 required_capabilities/min_context_tokens/min_privacy_level/requires_offline/max_cost）")
    p.add_argument("--confirm", action="store_true", help="显式确认挂接（缺省 NF-RTE-032 exit 3 零写）")
    p.add_argument("--reason", default="", help="挂接原因（必填非空；空→NF-RTE-033）")
    p.add_argument("--by", default="user", help="挂接人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    # ---------------------------------------------------------------- local-model (V6-51)
    lm = sub.add_parser("local-model", help="V6-51 本地模型接入（nf-local-provider/1 · nf-local-check/1 · nf-local-run/1）：config/show/list/check/run/runs/run-show/verify。本地配置 mode=command（command+args，stdio JSON）或 mode=ollama_http（仅 localhost/127.0.0.1/[::1]），network_policy 固定 local_only，拒绝远端 URL/密钥字段；check 跑本地命令 --version 或本地 Ollama 健康检查（无服务→unavailable 原因）；run 取 V6-45 任务 + V6-48 context manifest（精确 context_text/digest）→ 本地 provider → 校验 output_schema/acceptance/约束包 → 全过才写 run 记录；缺命令/超时/nonzero/坏 JSON/schema 不过→fail-closed 带 reason+fix，零写不入稿、无外发")
    _add_json_flag(lm)
    lm.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（local-providers/ local-runs/ slot-tasks/ context-manifests/ provider-cards/ 所在）")
    lms = lm.add_subparsers(dest="local_model_cmd", required=True, parser_class=NfParser)

    p = leaf(lms, "config", "写 op（capability edit + consent；需 --confirm --reason）：归一化 nf-local-provider/1 + config_digest 保存 <root>/local-providers/<id>.json；mode=command 给 command+args（不允许 endpoint）；mode=ollama_http 只允许 http://localhost / http://127.0.0.1 / http://[::1] endpoint（不允许 command/args）；network_policy=local_only；拒绝未知字段、api_key/token/secret 等密钥字段、远端 URL、密钥类 env_allowlist 名；provider_card_id 指向已存 kind=local/offline=true 能力卡则校验其摘要", local_model_cmd.cmd_config)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--config", required=True, help="nf-local-provider/1 JSON 文件（- 表示 stdin；config_digest 可省略由核心计算）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存（缺省 NF-LMP-031 exit 3 零写）")
    p.add_argument("--reason", default="", help="保存原因（必填非空；空→NF-LMP-033）")
    p.add_argument("--by", default="user", help="保存人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(lms, "show", "只读：取已存本地 provider 配置（复核 schema/id/文件名/config_digest；缺→NF-LMP-004；被改/损坏→NF-LMP-011；关联能力卡失效→NF-LMP-046）", local_model_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="本地 provider id（^[a-z][a-z0-9_-]{1,63}$）")

    p = leaf(lms, "list", "只读：扫 <root>/local-providers/*.json 列出全部本地 provider 配置（mode/model/timeout/env_allowlist/network_policy/config_digest）；坏/被改/摘要不符/关联能力卡失效进 invalid 不静默跳过；list_digest 可复算", local_model_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(lms, "check", "只读（零写）：本地连通检查 → nf-local-check/1。command 跑 <command> <args...> --version：缺 exe/不可执行→NF-LMP-020、超时→NF-LMP-021、非零→NF-LMP-022、无输出→NF-LMP-023（reason+fix）；ollama_http GET 本地 /api/tags：连不上/非 2xx→NF-LMP-024 unavailable、模型未拉取→NF-LMP-025；成功给 version/detail/latency_ms/config_digest/provider_card_digest/check_digest；不访问任何外部网络", local_model_cmd.cmd_check)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="本地 provider id")
    p.add_argument("--at", help="ISO8601 时间（可选，写进 checked_at）")

    p = leaf(lms, "run", "写 op（fs_write + capability edit + consent；需 --confirm --reason）：取已存 V6-45 任务（--task-id）与 V6-48 context manifest（--call-id；要求 task_id/task_digest 一致）→ 把 {schema,provider_id,model,task,context{call_id,context_digest,context_text}} 经 stdio JSON 交给本地命令（stdout 须为 {\"output\": <槽位输出>, \"usage\"?: {...}}）或本地 Ollama /api/chat → 输出经 output_schema/constraints/acceptance + 挂接约束包全过才写 <root>/local-runs/lr_<run_digest[:16]>.json（status=accepted，含 provider/model/task_digest/context_digest/output_digest/usage/network）；无效→NF-LMP-042 零写未写 acceptance 不入稿；缺命令→020、超时→021、nonzero→022、坏 JSON→023、Ollama unavailable→024/025、任务/上下文不匹配→034；回退无、不外发", local_model_cmd.cmd_run)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--provider", required=True, help="已存本地 provider id（local-provider-save 的 id）")
    p.add_argument("--task-id", dest="task_id", required=True, help="V6-45 已存槽位任务 st_<16hex>")
    p.add_argument("--call-id", dest="call_id", required=True, help="V6-48 已存 context manifest 的 call_id（须属于同一 task）")
    p.add_argument("--reading-set-id", dest="reading_set_id", help="V6-54 可选：指定读集 rd_<16hex>；给了则运行前必须过 reading-set-gate（allowed=true 且属于本任务），否则 NF-LMP-047 零写不调用 provider；任务已有 attach 读集时自动 gate（无需重复传）")
    p.add_argument("--confirm", action="store_true", help="显式确认运行并允许写 run 记录（缺省 NF-LMP-031 exit 3 零写）")
    p.add_argument("--reason", default="", help="运行原因（必填非空；空→NF-LMP-033）")
    p.add_argument("--by", default="user", help="运行人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选；同 task/context/output/reason/at 幂等）")

    p = leaf(lms, "run-show", "只读：按 run_id 取回 nf-local-run/1 并复核（schema/run_digest/run_id/output_digest/status/validation；缺→NF-LMP-045；被改/改名/复核不过→NF-LMP-044）", local_model_cmd.cmd_run_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--run-id", dest="run_id", required=True, help="运行记录 run_id（lr_<16hex>）")

    p = leaf(lms, "runs", "只读：扫 <root>/local-runs/*.json 列出运行记录摘要（run_id/provider_id/mode/model/task_id/task_digest/context_call_id/context_digest/output_digest/status/run_digest）；坏/被改/摘要不符/改名进 invalid 不静默跳过；list_digest 可复算", local_model_cmd.cmd_runs)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(lms, "verify", "只读：复核 nf-local-run/1（--run-id 已存 或 --run-file 内联）→ nf-local-run-verify/1（ok/run_id/run_digest/recomputed_run_digest/issues[code,path,message,fix]/verify_digest）；run_digest/run_id/output_digest/status/validation 任一不符→ok=false 带 issues", local_model_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--run-id", dest="run_id", help="已存运行记录 run_id（lr_<16hex>）")
    p.add_argument("--run-file", dest="run_file", help="内联 nf-local-run/1 JSON 文件（- 表示 stdin）")

    # ---------------------------------------------------------------- ai-ledger (V6-52)
    al = sub.add_parser("ai-ledger", help="V6-52 AI 运行史料（nf-ai-provenance/1 · nf-ai-ledger/1 · nf-ai-history/1 · nf-ai-trace/1 · nf-ai-ledger-verify/1）：append/history/trace/verify/export。对象中心 provenance：subject{kind,id,path,digest_before,digest_after} + provider/model/prompt_version + context manifest/digest + usage token/cost + output_digest + task_id + candidate_id/action_ids + acceptance{accepted_by,accepted_at,acceptance_digest} + record_digest；append-only 链式账本；按对象/路径/digest 筛选；一跳回查 task/context/provider/candidate/action/acceptance；JSON/CSV 导出含 manifest/digest；tamper 复核；不改原对象")
    _add_json_flag(al)
    al.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（ai-ledger/ 所在；读取 candidates/ agent-sessions/ local-runs/ 等真实记录）")
    als = al.add_subparsers(dest="ai_ledger_cmd", required=True, parser_class=NfParser)

    def _ai_filter_args(parser, with_record: bool = False):
        parser.add_argument("--kind", help="subject kind 过滤：slot|block|card|qa|document")
        parser.add_argument("--id", dest="id", help="subject id 过滤")
        parser.add_argument("--object", help="对象过滤 KIND:ID（如 document:drafts/article.md；等价 --kind + --id）")
        parser.add_argument("--path", help="subject 路径精确过滤（root 内相对 POSIX 路径）")
        parser.add_argument("--path-prefix", dest="path_prefix", help="subject 路径前缀过滤")
        parser.add_argument("--digest", help="摘要过滤（64 位小写 hex；匹配 subject.digest_before/digest_after/output_digest/context_digest/record_digest）")
        parser.add_argument("--task-id", dest="task_id", help="task_id 过滤")
        parser.add_argument("--candidate-id", dest="candidate_id", help="candidate_id 过滤")
        parser.add_argument("--action-id", dest="action_id", help="action_id 过滤（action_ids 包含）")
        if with_record:
            parser.add_argument("--record", dest="record", help="追源指定记录：aip_<16hex> 或 record_digest（64hex）；与过滤同时给时以 --record 为准")

    p = leaf(als, "append", "写 op（fs_write + capability edit + consent；需 --confirm --reason）：从真实来源构建 nf-ai-provenance/1 并 append 到 <root>/ai-ledger/ledger.json：candidate=accepted 候选+acceptance+批次（subject=目标文档 baseline→applied 实际字节 sha256）；action=journal apply 事件+preview 快照（subject=目标文档 before→after）；local-run=accepted run+V6-48 manifest（context_digest 复算）+V6-45 task+provider 配置/能力卡（subject=槽位任务文件）；复核来源摘要/交叉引用/对象实际 sha256；缺对象/被改/矛盾/未接受→fail-closed (NF-AIL-005/006/007/008/009) 零写；同来源同内容幂等 already；同源不同内容→NF-AIL-013；缺 confirm→NF-AIL-030 空 reason→NF-AIL-031；账本被改→NF-AIL-004 拒绝续写", ai_ledger_cmd.cmd_append)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--source-kind", dest="source_kind", required=True, choices=["candidate", "action", "local-run"], help="真实来源种类（candidate=accepted 候选；action=已 apply 且未撤销；local-run=accepted 本地运行）")
    p.add_argument("--source-id", dest="source_id", required=True, help="来源记录 id：cd_… / aa_… / lr_…")
    p.add_argument("--confirm", action="store_true", help="显式确认写账（缺省 NF-AIL-030 exit 3 零写）")
    p.add_argument("--reason", default="", help="写账原因（必填非空；空→NF-AIL-031）")
    p.add_argument("--by", default="user", help="记账人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(als, "history", "只读：按对象筛史料 → nf-ai-history/1（selection,total,count,records[nf-ai-provenance/1 全量,按 at 时序],ledger_digest,head_digest,list_digest）。过滤：--object KIND:ID / --kind / --id / --path / --path-prefix / --digest / --task-id / --candidate-id / --action-id；同对象多记录按 at+seq 时序；--digest 匹配 subject before/after、output_digest、context_digest、record_digest；账本缺失→NF-AIL-003，被改→NF-AIL-004", ai_ledger_cmd.cmd_history)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    _ai_filter_args(p)

    p = leaf(als, "trace", "只读：追源 → nf-ai-trace/1（selection,count,items[{record,ledger,subject_live,task,context,provider,candidate,action,acceptance,trace_digest}]）。--record aip_…|record_digest 或过滤条件；每条一跳回查：活 subject 文件 sha256 是否仍等于 digest_after；V6-45 task_digest 复算；V6-48 context manifest 复算 context_digest/id 并给 proof（V6-46 candidate 为 origin.context 复算 + no_manifest；V6-47 action 为 not_recorded，不伪造）；V6-50 provider 能力卡 digest；V6-46 candidate/acceptance；V6-47 action/apply entry 与 acceptance。账号缺失/矛盾给 status missing/mismatch/no_card/no_manifest/not_recorded；无匹配→NF-AIL-011", ai_ledger_cmd.cmd_trace)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    _ai_filter_args(p, with_record=True)

    p = leaf(als, "verify", "只读：复核账本 → nf-ai-ledger-verify/1（ok,count,ledger_digest,recomputed_ledger_digest,head_digest,recomputed_head_digest,issues[code,path,message,fix],verify_digest）。复算每条 record_digest（record 去掉 record_digest/id）、record.id=aip_<digest[:16]>、record.ledger_seq/prev_digest、entry_digest（entry 去掉 entry_digest）、prev_digest 链、seq 1..n、count、head_digest、ledger_digest=sha256(canonical({schema,entries}))、重复 record.id；任一不符→ok=false + issues（NF-AIL-004）；坏 JSON 也出 report；账本不存在→NF-AIL-003", ai_ledger_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(als, "export", "写 op（fs_write + capability edit + consent；需 --confirm --reason）：按当前过滤把史料导出到实际文件 --format json|csv --out FILE，并写 FILE.manifest.json → nf-ai-ledger-export-manifest/1（file,file_sha256,count,record_digests,filters,ledger_digest,head_digest,export_digest,manifest_digest）。JSON 文件=nf-ai-ledger-export/1（records 全量可与 history 对照）；CSV 36 列（extract 全部字段，records 条数/内容一致）。过滤生效；export_digest=sha256(canonical({count,record_digests,ledger_digest,head_digest,filters})) 可复算；--out 不得落入 root 制品目录（AI 不改原对象）→NF-AIL-012；缺 confirm→NF-AIL-032 空 reason→NF-AIL-033；账本被改→NF-AIL-004", ai_ledger_cmd.cmd_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    _ai_filter_args(p)
    p.add_argument("--format", required=True, choices=["json", "csv"], help="导出格式：json（含 records+export_digest）或 csv（36 列；摘要/清单在 .manifest.json）")
    p.add_argument("--out", required=True, help="导出文件路径（必须是 root 制品目录之外的普通文件路径，如 D:/exports/ledger.csv）")
    p.add_argument("--confirm", action="store_true", help="显式确认写导出文件（缺省 NF-AIL-032 exit 3 零写）")
    p.add_argument("--reason", default="", help="导出原因（必填非空；空→NF-AIL-033）")
    p.add_argument("--by", default="user", help="导出人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    pj = sub.add_parser("projection", help="V6-30 同源多形投影：validate/create/show/list/history/impact/reproject/tweak/reset（nf-projection-graph/1 · nf-projection-impact/1；同源三形态，改 source 只重投影 affected，per-placement tweak 保留来源链）")
    # ---------------------------------------------------------------- task-package (V6-53)
    tp = sub.add_parser("task-package", help="V6-53 CCOS 离线任务包（nf-offline-task-package/1 · nf-task-profile/1 · nf-task-result/1 · nf-task-confirmation/1）：export/inspect/verify/list/run-result/import-result/confirm/result-show/result-verify/result-list。导出含任务/画像/上下文/输入文件/payload+manifest sha256 的确定性 zip；在另一机/外部 CCOS 跑后导回 result 校验 package/task/context/output digest；错包/篡改/错摘要拒收零写；人的确认只能独立显式 confirm（机器/任务结果不能自确认；确认永久保留）")
    _add_json_flag(tp)
    tp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（slot-tasks/ context-manifests/ task-packages/ task-results/ task-confirmations/ 所在）")
    tps = tp.add_subparsers(dest="task_package_cmd", required=True, parser_class=NfParser)

    p = leaf(tps, "export", "写 op（capability edit + consent；需 --confirm --reason）：从已复核 V6-45 任务（--task-id）+ V6-48 context manifest（--call-id）+ 画像（--profile，可省略用默认）+ 输入（--input FILE 可重复；默认自动收集 task 的 file refs 并按摘要校验）构建确定性 zip：manifest.json + payload/task.json + payload/profile.json + payload/context.json + payload/context.txt + payload/inputs/<name>；manifest.files 含 sha256/bytes/role、package_digest=sha256(canonical(manifest 去掉 package_digest/package_id))、package_id=otp_<digest[:16]>；默认 <root>/task-packages/<id>.zip，同内容幂等 already=true，异内容拒覆盖 NF-OTP-011", task_package_cmd.cmd_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--task-id", dest="task_id", required=True, help="V6-45 已存槽位任务 st_<16hex>（必须复核通过）")
    p.add_argument("--call-id", dest="call_id", required=True, help="V6-48 已存上下文清单 call_id（必须属于同一 task_id/task_digest）")
    p.add_argument("--profile", help="可选 nf-task-profile/1 草稿 JSON 文件（- 为 stdin；可省 schema/id/profile_digest，由核心归一化/计算）")
    p.add_argument("--input", action="append", default=[], help="显式输入文件路径（可重复；只收原始非 zip 文件，不跟随目录）；省略则自动用 task.input_refs/context_refs 的 file 引用")
    p.add_argument("--input-name", dest="input_name", help="显式输入的逻辑名（仅恰好一个 --input 时可用；默认取文件名）")
    p.add_argument("--out", help="输出 zip 路径（可省，默认 <root>/task-packages/<package_id>.zip；已存在同 sha 幂等、不同 sha 拒覆盖）")
    p.add_argument("--confirm", action="store_true", help="显式确认写 zip（缺省 NF-OTP-060 exit 3 零写）")
    p.add_argument("--reason", default="", help="导出原因（必填非空；空→NF-OTP-061）")
    p.add_argument("--by", default="user", help="导出人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（进 created_at 与 package_digest；同 at/by 同输入→同 zip 字节）")

    p = leaf(tps, "inspect", "只读：安全解包并返回包 manifest 与 zip entries 列表（nf-offline-task-package-inspect/1）；manifest schema/package_digest/package_id 复算通过才显示；路径穿越/重名/symlink/嵌套 zip/超限→NF-OTP-022/023/024", task_package_cmd.cmd_inspect)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--zip", help="离线任务包 zip 文件路径")
    p.add_argument("--package-id", dest="package_id", help="已存包 id otp_<16hex>（需 --root；读取 <root>/task-packages/<id>.zip）")

    p = leaf(tps, "verify", "只读：完整复核离线任务包 → nf-offline-task-package-verify/1（ok,package_digest 复算,files 逐文件 sha256/bytes,task_digest,profile_digest,context_digest/task 绑定/context.txt,inputs 双向一致,issues[code,path,message,fix],verify_digest）。内容无效时 ok=false + issues 但仍 exit 0；路径穿越/重名/symlink/嵌套/zip bomb/超 cap 逐项报 NF-OTP-022/023/024", task_package_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--zip", help="离线任务包 zip 文件路径")
    p.add_argument("--package-id", dest="package_id", help="已存包 id otp_<16hex>（需 --root）")

    p = leaf(tps, "list", "只读：扫 <root>/task-packages/*.zip 逐包复核并列出摘要；坏/被改/摘要不符进 invalid 不静默跳过；list_digest 可复算", task_package_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(tps, "run-result", "只读（不写盘）：用已复核的 V6-51 本机 local-run（--run-id；须属于该包 task/context 摘要）生成 nf-task-result/1 机器结果（status=completed、human_confirm=null、result_digest=sha256(canonical(去掉 id/result_digest/status/human_confirm))、id=otr_<digest[:16]>）；输出经 output_schema/constraints/acceptance 复核；本 op 不确认任何结果", task_package_cmd.cmd_run_result)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--zip", help="离线任务包 zip 路径")
    p.add_argument("--package-id", dest="package_id", help="已存包 id（需 --root）")
    p.add_argument("--run-id", dest="run_id", required=True, help="V6-51 已存 local-run 记录 id（lr_<16hex>，status=accepted）")

    p = leaf(tps, "import-result", "写 op（fs_write + capability edit + consent；需 --confirm --reason）：读取包 zip（--zip 或 --root + --package-id）+ 外部 result（--result-file FILE|- 或 --result JSON）→ 复核包/任务/上下文摘要 + result_digest/id + output_digest + output_schema/constraints/acceptance/约束包；错包/错任务/错上下文/摘要不符/无效输出→拒收 error 零写；机器自带 confirmed 或 human_confirm 非空→NF-OTP-050 零写；通过才存 <root>/task-results/<result_id>.json，归一 status=pending_confirmation（不是 confirmed）", task_package_cmd.cmd_import_result)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--zip", help="离线任务包 zip 路径（可由另一机/另一 root 携带而来）")
    p.add_argument("--package-id", dest="package_id", help="已存包 id（需 --root）")
    p.add_argument("--result", help="nf-task-result/1 JSON 字符串")
    p.add_argument("--result-file", dest="result_file", help="外部 runner 写出的 nf-task-result/1 JSON 文件（- 为 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认写结果记录（缺省 NF-OTP-060 exit 3 零写）")
    p.add_argument("--reason", default="", help="导入原因（必填非空；空→NF-OTP-061）")
    p.add_argument("--by", default="user", help="导入人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(tps, "confirm", "写 op（fs_write + capability edit + consent；需 --confirm、--reason 非空、--by 必填）：独立显式人工确认结果 → 写 <root>/task-confirmations/<result_id>.json（nf-task-confirmation/1，confirm_digest 可复算）+ 结果 status=confirmed/human_confirm；拒绝 machine/model/ai/bot/auto/system/ccos/agent/automation/assistant/provider/local 等机器身份（NF-OTP-052）；已确认只能同人同因幂等，改签/覆盖→NF-OTP-047；确认永久保留", task_package_cmd.cmd_confirm)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--result-id", dest="result_id", required=True, help="已导入结果 otr_<16hex>（status 必须 pending_confirmation 或已 confirmed 同人同因）")
    p.add_argument("--by", required=True, help="确认人（必填；人的姓名/标识，不接受 machine/model/ai/bot/auto/system/... 等机器身份）")
    p.add_argument("--reason", default="", help="确认原因/依据（必填非空；空→NF-OTP-061）")
    p.add_argument("--confirm", action="store_true", help="显式确认（人的确认必须显式；缺省 NF-OTP-060 exit 3 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选；进确认记录与 confirm_digest）")

    p = leaf(tps, "result-show", "只读：取回已存结果并复核（schema/result_digest/id/output_digest/状态与独立确认记录）；缺→NF-OTP-046；被改/损坏/确认不一致→NF-OTP-048", task_package_cmd.cmd_result_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--result-id", dest="result_id", required=True, help="结果 id otr_<16hex>")

    p = leaf(tps, "result-verify", "只读：复核结果 → nf-task-result-verify/1（ok,result_digest 复算,id,output_digest 复算,status,human_confirmed,confirmation_path,confirm_digest 复算,issues,verify_digest）；--result-file/--result 复核内联机器结果（不能自 confirmed）；--root + --result-id 复核已存结果与独立确认记录；ok=false 仍 exit 0 + issues", task_package_cmd.cmd_result_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--result-id", dest="result_id", help="已存结果 otr_<16hex>")
    p.add_argument("--result", help="内联 nf-task-result/1 JSON 字符串")
    p.add_argument("--result-file", dest="result_file", help="内联 nf-task-result/1 JSON 文件（- 为 stdin）")

    p = leaf(tps, "result-list", "只读：扫 <root>/task-results/*.json 列出结果摘要与确认状态（status/human_confirmed/confirmed_by/confirmed_at）；坏/被改/摘要不符/确认不一致进 invalid 不静默跳过；list_digest 可复算", task_package_cmd.cmd_result_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)


    # ---------------------------------------------------------------- reading-set (V6-54)
    rs = sub.add_parser("reading-set", help="V6-54 最小读集路由（nf-reading-set/1 · nf-reading-route-index/1 · gate/cites/verify/list/operation/attachment）：build/show/verify/list/gate/cites/save/attach。按任务/槽位 needs 与声明路由索引选最小必备文档与资产读集（非全仓）：每项 id/kind/path/digest/why/required/role/source，逐项 why 写明哪条需求→哪项；同输入同策略同 digest；gate 校验 required 存在/可读/digest 匹配/路径安全，缺/坏/stale/无挂接读集→allowed=false blocked+missing+fix 不放行；cites 只允许引用读集 item id 并报告 cited/unused；save/attach 需 confirm+reason（fs_write+edit+consent）")
    _add_json_flag(rs)
    rs.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（slot-tasks/ inputs/ guides/ reading-index.json；输出 reading-sets/ reading-set-attachments/）")
    rss = rs.add_subparsers(dest="reading_set_cmd", required=True, parser_class=NfParser)

    p = leaf(rss, "build", "只读零写：按 V6-45 任务（--task-id 或 --task-file）的 file refs/pinned 约束包 + 声明路由索引（<root>/reading-index.json 或 --index/--index-file/--index-path）与 needs（task_kind/capabilities/route_ids/include_optional/max_tokens）生成 nf-reading-set/1：items（required）+ optional，每项 id/kind/path/digest/why/required/role/source/tokens；why 逐项对应 task.input_refs[i]/context_refs[i]/constraint_packs[i]/route rid；同输入同索引同 needs→同 reading_set_digest/id；缺 required 文件/digest 不符/重复 id/重复 path/越界路径/空读集→fail-closed 带 fix；非 file refs 进 skipped（不假装文本）", reading_set_cmd.cmd_build)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--task-id", dest="task_id", help="V6-45 已存槽位任务 st_<16hex>（与 --task-file 二选一）")
    p.add_argument("--task-file", dest="task_file", help="内联 nf-slot-task/1 JSON 文件（- 为 stdin）")
    p.add_argument("--needs", help="needs JSON 字符串（或 --needs-file）；键：task_kind/capabilities/route_ids/include_optional/max_tokens")
    p.add_argument("--needs-file", dest="needs_file", help="needs JSON 文件（- 为 stdin）")
    p.add_argument("--index", help="内联 nf-reading-route-index/1 JSON 字符串（或 --index-file）")
    p.add_argument("--index-file", dest="index_file", help="nf-reading-route-index/1 JSON 文件（- 为 stdin）")
    p.add_argument("--index-path", dest="index_path", help="root 相对的路由索引路径（省略则尝试 <root>/reading-index.json；没有索引时仅用 task refs/约束包）")
    p.add_argument("--at", help="ISO8601 生成时间（不进 reading_set_digest）")
    p.add_argument("--by", default="local", help="生成人（不进 reading_set_digest）")

    p = leaf(rss, "show", "只读：按 --set-id 取回已存 nf-reading-set/1 并复核 schema/digest/id；缺→NF-RDS-004；被改/改名→NF-RDS-040；返回完整 items/optional/skipped/why/token_estimate", reading_set_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--set-id", "--reading-set-id", dest="set_id", required=True, help="已存读集 id rd_<16hex>")

    p = leaf(rss, "verify", "只读：复核内联（--set-file）或已存（--root+--set-id）读集 → nf-reading-set-verify/1（ok/reading_set_id/reading_set_digest/recomputed_digest/issues[code,path,message,fix]/verify_digest）；ok=false 仍 exit 0 + issues；schema/id 不符/重复 item id/required 标志错/path 不安全/token 求和不符均列 issue", reading_set_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--set-id", "--reading-set-id", dest="set_id", help="已存读集 id")
    p.add_argument("--set-file", dest="set_file", help="内联 nf-reading-set/1 JSON 文件（- 为 stdin）")

    p = leaf(rss, "list", "只读：扫 <root>/reading-sets/*.json 列摘要（id/task_id/digest/items/optional/tokens）；坏/被改/改名进 invalid 不静默跳过；list_digest 可复算", reading_set_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(rss, "gate", "只读门禁（放行判定）：--task-id（按任务挂接指针；未挂接/缺读集→blocked）/--set-id/--set-file 三选一 → nf-reading-set-gate/1（allowed,status,reason,source,counts,items[status ok|missing|stale|unreadable|invalid,recorded/actual digest],optional,missing[blocker→fix],issues,gate_digest）；required 项必须存在/可读/sha256 digest 匹配/路径安全且至少 1 required 项；缺/坏/stale/无读集/无效→allowed=false+blocked+missing+fix 且 CLI exit 1；全过→allowed=true exit 0", reading_set_cmd.cmd_gate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--task-id", dest="task_id", help="按任务放行：要求已 reading-set attach；无挂接→blocked no_reading_set")
    p.add_argument("--set-id", "--reading-set-id", dest="set_id", help="按已存读集放行")
    p.add_argument("--set-file", dest="set_file", help="按内联读集放行（- 为 stdin）")

    p = leaf(rss, "cites", "只读：校验输出引用只可来自读集 item id（--output-file 取 output.citations[]；或 --citations/--citations-file 显式数组；元素为 item id 字符串或 {item_id} 对象）→ nf-reading-set-cites/1（ok,citations[item_id,status valid|unknown|not_included],cited 去重,unused,by_item,issues,counts,cites_digest）；unknown→NF-RDS-045 与 not_included→NF-RDS-046 为 issue（ok=false CLI exit 1）；空引用合法并标 unused；output_digest 绑定被校验输出", reading_set_cmd.cmd_cites)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--set-id", "--reading-set-id", dest="set_id", help="已存读集 id（配 --root）")
    p.add_argument("--set-file", dest="set_file", help="内联读集 JSON 文件（- 为 stdin）")
    p.add_argument("--output-file", dest="output_file", help="AI 输出 JSON 文件（- 为 stdin；校验其中 citations[]）")
    p.add_argument("--citations", help="显式 citations JSON 数组字符串")
    p.add_argument("--citations-file", dest="citations_file", help="显式 citations JSON 数组文件（- 为 stdin）")

    p = leaf(rss, "save", "写 op（fs_write+capability edit+consent；需 --confirm --reason）：复核 nf-reading-set/1 后保存 <root>/reading-sets/<id>.json（canonical，不可变；同 id 同摘要幂等 already=true，异内容/被改 NF-RDS-043 拒绝覆盖）；返回 nf-reading-set-operation/1 + receipt_digest", reading_set_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--set-file", dest="set_file", required=True, help="nf-reading-set/1 JSON 文件（build 的输出；- 为 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-RDS-012 exit 3 零写）")
    p.add_argument("--reason", default="", help="保存原因（必填非空；空→NF-RDS-013 零写）")
    p.add_argument("--by", default="local", help="操作人")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(rss, "attach", "写 op（fs_write+capability edit+consent；需 --confirm --reason）：复核 V6-45 任务与已存读集（task_id/task_digest 必须一致，否则 NF-RDS-042）后写 <root>/reading-set-attachments/<task_id>.json（任务→读集指针；attachment_digest 可复算；同读集幂等 already=true；换读集需再次显式 confirm+reason 并记录 previous_reading_set_id）；返回 nf-reading-set-operation/1 + receipt_digest", reading_set_cmd.cmd_attach)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--task-id", dest="task_id", required=True, help="V6-45 已存槽位任务 st_<16hex>")
    p.add_argument("--set-id", "--reading-set-id", dest="set_id", required=True, help="已存读集 id rd_<16hex>（须属于该任务/当前 task_digest）")
    p.add_argument("--confirm", action="store_true", help="显式确认挂接/换读集（缺省 NF-RDS-012 exit 3 零写）")
    p.add_argument("--reason", default="", help="挂接原因（必填非空；空→NF-RDS-013 零写）")
    p.add_argument("--by", default="local", help="操作人")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    _add_json_flag(pj)
    pj.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root；sources 在 point-units/computed-numbers 下）")
    pjsub = pj.add_subparsers(dest="projection_cmd", required=True, parser_class=NfParser)

    p = leaf(pjsub, "validate", "只读：校验来源图（schema + source ref + 已注册 form/unit + 唯一性 + projection_digest 复算）→ issues(code/path/message/fix)", projection_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="graph.json", help="nf-projection-graph/1（或草稿）；- 表示 stdin")

    p = leaf(pjsub, "create", "写 op（--confirm）：从 sources+placements 草稿生成来源图并投影三形态（source 本体不复制；rendered/render_digest/projection_digest 可复算；同 graph/source/tweak 幂等）", projection_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--graph", required=True, help="草稿 JSON：{title?, delivery_form_ids, sources:[{id,kind,ref}], placements:[{id,form,unit_id,path,source_id,tweak?}]}（- 表示 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认落盘（缺省 NF-PRJ-006）")
    p.add_argument("--at")
    p.add_argument("--by", default="local")

    p = leaf(pjsub, "show", "只读：看投影图/三形态 placements（fresh/affected/invalid/source_error 状态、来源链、history 旧快照；--digest 读旧快照）", projection_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--digest", help="可选：读 projection-history 里的旧快照（64hex）")
    p.add_argument("id", metavar="proj_id")

    p = leaf(pjsub, "list", "只读：列出 root/projections/*.json 及 fresh/affected 摘要", projection_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(pjsub, "history", "只读：列出该 projection 的旧版本快照（projection-history/<id>/<digest>.json）", projection_cmd.cmd_history)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="proj_id")

    p = leaf(pjsub, "impact", "只读：改 source 后的影响面 → nf-projection-impact/1（changed_sources/affected 逐条 form/unit_id/path old→new digest/summary=列表/impact_digest）", projection_cmd.cmd_impact)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="proj_id")

    p = leaf(pjsub, "reproject", "写 op（--confirm）：只重投影 affected（fresh 字节不变）；新 projection_digest；旧快照保留；坏 source/无效 placement → 失败零写入", projection_cmd.cmd_reproject)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--expect-projection-digest", dest="expect_projection_digest", help="可选：乐观并发，当前 projection_digest 必须等于它（否则 NF-PRJ-007）")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-PRJ-006）")
    p.add_argument("--at")
    p.add_argument("--by", default="local")
    p.add_argument("id", metavar="proj_id")

    p = leaf(pjsub, "tweak", "写 op（--confirm）：只给一个 placement 加本地展示修饰（prefix/suffix/label/emphasis），保留 source_id/source_digest/tweak_digest；其他 placement 不动", projection_cmd.cmd_tweak)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--placement", required=True, metavar="pl_id", help="placement id")
    p.add_argument("--prefix"); p.add_argument("--suffix"); p.add_argument("--label")
    p.add_argument("--emphasis", choices=["strong", "em"])
    p.add_argument("--tweak", help="可选：tweak JSON 文件（{prefix?,suffix?,label?,emphasis?}）；与单项参数互斥")
    p.add_argument("--expect-projection-digest", dest="expect_projection_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-PRJ-006）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="proj_id")

    p = leaf(pjsub, "reset", "写 op（--confirm）：清除该 placement 的 tweak，按所钉 source_digest 的 canonical 文本还原（source_id/digest 来源链不变；其他 placement 不动）", projection_cmd.cmd_reset)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--placement", required=True, metavar="pl_id", help="placement id")
    p.add_argument("--expect-projection-digest", dest="expect_projection_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-PRJ-006）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="proj_id")

    # ---------------------------------------------------------------- projection-spec (V6-35)
    ps = sub.add_parser("projection-spec", help="V6-35 形态投影声明（无代码）：validate/show/list/preview/apply（nf-projection-spec/1 纯数据声明；只改声明换投影；预览零写盘；apply 走 V6-30 projection-create 生成 graph）")
    _add_json_flag(ps)
    ps.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（root/projection-specs 与 sources/forms 所在）")
    pssub = ps.add_subparsers(dest="projection_spec_cmd", required=True, parser_class=NfParser)

    p = leaf(pssub, "validate", "只读：校验 nf-projection-spec/1（schema + spec_digest 复算 + form 注册表 + unit 归属 + path 含 {index} + 占位符白名单/禁 eval + 重复/冲突）→ issues(code/path/message/fix)", projection_spec_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("spec_file", metavar="spec.json", help="nf-projection-spec/1；- 表示 stdin")

    p = leaf(pssub, "show", "只读：看一个投影声明（--id 读 builtin/root projection-specs；或给 spec.json 校验并返回 digest/rules）", projection_spec_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", help="声明 id（builtin spec_core_three/spec_longform_compact 或 root/projection-specs/<id>.json）")
    p.add_argument("spec_file", nargs="?", metavar="spec.json", help="nf-projection-spec/1 文件；与 --id 二选一")

    p = leaf(pssub, "list", "只读：列 builtin + root/projection-specs 声明（valid/spec_digest/rules/source）；坏文件显式列 invalid", projection_spec_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(pssub, "preview", "只读零写盘：按声明 + sources（或 --source-graph）算 would-be placements/rendered/render_digest/graph_digest/preview_digest（同输入同 digest）", projection_spec_cmd.cmd_preview)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--sources", help="sources JSON 文件（[{id?,kind,ref,title?,order?}] 或 {sources:[...]} 或 {source_graph:id}）；- 表示 stdin")
    p.add_argument("--source-graph", dest="source_graph", help="可选：取已存 projection graph 的 sources（不改该图）")
    p.add_argument("--title", help="可选：覆盖 graph title（apply 缺省用 spec.title/spec.id）")
    p.add_argument("--graph-id", dest="graph_id", help="可选：显式 graph id（缺省按 spec_digest 派生 proj_<16hex>）")
    p.add_argument("spec_file", metavar="spec.json", help="nf-projection-spec/1；- 表示 stdin")

    p = leaf(pssub, "apply", "写 op（--confirm）：校验通过后经 V6-30 projection-create 真实生成 nf-projection-graph/1（新 spec_digest → 新派生 graph id，旧 graph 不重写；模板仅白名单占位符）", projection_spec_cmd.cmd_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--sources", help="sources JSON 文件（同 preview）；- 表示 stdin")
    p.add_argument("--source-graph", dest="source_graph", help="可选：取已存 projection graph 的 sources（不改该图）")
    p.add_argument("--graph-id", dest="graph_id", help="可选：显式 graph id（已存在且内容不同 → NF-PSPEC-018，不覆盖）")
    p.add_argument("--title", help="可选：覆盖 graph title")
    p.add_argument("--confirm", action="store_true", help="显式确认落盘（缺省 NF-PSPEC-011，零写入）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("spec_file", metavar="spec.json", help="nf-projection-spec/1；- 表示 stdin")

    # ---------------------------------------------------------------- number (V6-23)
    # ---------------------------------------------------------------- card (V6-31)
    cd = sub.add_parser("card", help="V6-31 长文→图文卡片：rule-list/rule-show/rule-validate/rule-save/project/show/list/history/diff/validate/reproject/tweak/reset（nf-card-rule/1 · nf-card-deck/1 · nf-card-diff/1；封面/一卡一点/来源脚注，逐卡 tweak 保源，改源后 reproject + diff）")
    _add_json_flag(cd)
    cd.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root；card-rules/card-decks/card-deck-history 与 V6-30 projections 在此 root 下）")
    cdsub = cd.add_subparsers(dest="card_cmd", required=True, parser_class=NfParser)

    p = leaf(cdsub, "rule-list", "只读：列出内置 one_point_cards 与 root/card-rules 自定义规则（order/max_cards/rule_digest）", card_cmd.cmd_rule_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(cdsub, "rule-show", "只读：看一条 nf-card-rule/1（cover/body/source_footnote/order/digest）", card_cmd.cmd_rule_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="rule_id")

    p = leaf(cdsub, "rule-validate", "只读：校验 nf-card-rule/1 草稿（schema + order + cards form 可用 + rule_digest 复算）→ issues", card_cmd.cmd_rule_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="rule.json", help="nf-card-rule/1；- 表示 stdin")

    p = leaf(cdsub, "rule-save", "写 op（--confirm）：保存自定义 nf-card-rule/1 到 root/card-rules/<id>.json（内置不可覆盖；同 digest 幂等）", card_cmd.cmd_rule_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="rule.json", help="nf-card-rule/1 草稿（- 表示 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认落盘（缺省 NF-CDR-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")

    p = leaf(cdsub, "project", "写 op（--confirm）：从 V6-30 来源图的 point_unit sources 按 rule 生成 deck（封面→一卡一点→来源脚注；每卡 source_refs/rationale；cards form-check 通过才 ready）", card_cmd.cmd_project)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--graph-id", dest="graph_id", required=True, metavar="proj_id", help="V6-30 nf-projection-graph id（proj_...）")
    p.add_argument("--rule-id", dest="rule_id", default=None, help="rule id（缺省 one_point_cards；自定义见 root/card-rules/<id>.json）")
    p.add_argument("--confirm", action="store_true", help="显式确认落盘（缺省 NF-CDR-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")

    p = leaf(cdsub, "show", "只读：看 deck 卡片序列（state fresh/outdated/invalid、每卡 source_refs/rationale/tweak、pending diff、history；--digest 读旧快照）", card_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--digest", help="可选：读 card-deck-history 里的旧快照（64hex）")
    p.add_argument("id", metavar="deck_id")

    p = leaf(cdsub, "list", "只读：列出 root/card-decks/*.json 及 fresh/outdated/pending 摘要", card_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(cdsub, "history", "只读：列出该 deck 的旧版本快照（card-deck-history/<id>/<digest>.json）", card_cmd.cmd_history)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="deck_id")

    p = leaf(cdsub, "diff", "只读：按 card id 对齐两个 deck（可带 @digest 读历史快照）→ nf-card-diff/1（changed before/after + source path、added、removed、unchanged）", card_cmd.cmd_diff)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("from_ref", metavar="from_deck[@digest]", help="旧 deck：deck_id 或 deck_id@<64hex>（旧快照）")
    p.add_argument("to_ref", metavar="to_deck[@digest]", help="新 deck：deck_id 或 deck_id@<64hex>；缺省取当前 head")

    p = leaf(cdsub, "validate", "只读：校验 nf-card-deck/1（schema + 一卡一点/顺序/来源链/rationale + 摘要复算 + V6-29 cards form-check 重算）→ issues", card_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="deck.json", help="nf-card-deck/1；- 表示 stdin")

    p = leaf(cdsub, "reproject", "写 op（--confirm）：source/rule 变后重算 deck（保留 tweak；只更新 changed/added/removed；fresh 字节不变；旧 deck 进 history；坏 source → NF-CDR-011 零写入）", card_cmd.cmd_reproject)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--rule-id", dest="rule_id", default=None, help="可选：换用另一条 rule（改 rule → 新 rule_digest/deck_digest；tweak 保留）")
    p.add_argument("--expect-deck-digest", dest="expect_deck_digest", help="可选：乐观并发，当前 deck_digest 必须等于它（否则 NF-CDR-009）")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-CDR-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="deck_id")

    p = leaf(cdsub, "tweak", "写 op（--confirm）：只改一张卡（title/body/prefix/suffix/emphasis），保留 source_refs/source_digest/rule；其他卡不动；旧 deck 进 history", card_cmd.cmd_tweak)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--card", required=True, metavar="card_id", help="card id（card_cover / card_<point_id> / card_sources）")
    p.add_argument("--title"); p.add_argument("--body"); p.add_argument("--prefix"); p.add_argument("--suffix")
    p.add_argument("--emphasis", choices=["strong", "em"])
    p.add_argument("--tweak", help="可选：tweak JSON 文件（{title?,body?,prefix?,suffix?,emphasis?}）；与单项参数互斥")
    p.add_argument("--expect-deck-digest", dest="expect_deck_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-CDR-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="deck_id")

    p = leaf(cdsub, "reset", "写 op（--confirm）：清除该卡 tweak，按所钉 source_digest 的 canonical 文本还原（source_refs/rule 不变；其他卡不动；旧 tweak 在 history）", card_cmd.cmd_reset)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--card", required=True, metavar="card_id", help="card id")
    p.add_argument("--expect-deck-digest", dest="expect_deck_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-CDR-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="deck_id")

    # ---------------------------------------------------------------- qa (V6-32)
    qd = sub.add_parser("qa", help="V6-32 长文→问答：rule-list/rule-show/rule-validate/rule-save/generate/show/list/history/source-map/validate/confirm/edit/delete/reproject（nf-qa-rule/1 · nf-qa-set/1 · nf-qa-source-map/1；候选 Q/A 逐条带 source_refs、互跳、confirmed 门槛、改/删留痕、outdated/reproject）")
    _add_json_flag(qd)
    qd.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（qa-rules/qa-sets/qa-set-history 与 V6-30 projections 在此 root 下）")
    qdsub = qd.add_subparsers(dest="qa_cmd", required=True, parser_class=NfParser)

    p = leaf(qdsub, "rule-list", "只读：列出内置 qa_one_per_point 与 root/qa-rules 自定义规则（one_per_source/max_items/rule_digest）", qa_cmd.cmd_rule_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(qdsub, "rule-show", "只读：看一条 nf-qa-rule/1（question/answer/source_kind/status/max_items/digest）", qa_cmd.cmd_rule_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="rule_id")

    p = leaf(qdsub, "rule-validate", "只读：校验 nf-qa-rule/1 草稿（schema + target_form=qa + 模板/variants + qa form 可用 + rule_digest 复算）→ issues", qa_cmd.cmd_rule_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="rule.json", help="nf-qa-rule/1；- 表示 stdin")

    p = leaf(qdsub, "rule-save", "写 op（--confirm）：保存自定义 nf-qa-rule/1 到 root/qa-rules/<id>.json（内置不可覆盖；同 digest 幂等）", qa_cmd.cmd_rule_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="rule.json", help="nf-qa-rule/1 草稿（- 表示 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认落盘（缺省 NF-QA-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")

    p = leaf(qdsub, "generate", "写 op（--confirm）：从 V6-30 来源图的 point_unit sources 按 rule 生成候选问答集（每条 A 必带 source_refs + quote；初始 candidate；qa form-check 通过才 ready）", qa_cmd.cmd_generate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--graph-id", dest="graph_id", required=True, metavar="proj_id", help="V6-30 nf-projection-graph id（proj_...）")
    p.add_argument("--rule-id", dest="rule_id", default=None, help="rule id（缺省 qa_one_per_point；自定义见 root/qa-rules/<id>.json）")
    p.add_argument("--confirm", action="store_true", help="显式确认落盘（缺省 NF-QA-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")

    p = leaf(qdsub, "show", "只读：看 set（state fresh/outdated/invalid、逐条 status/effective_status、source_refs 可跳原块、pending diff、history；--digest 读旧快照）", qa_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--digest", help="可选：读 qa-set-history 里的旧快照（64hex）")
    p.add_argument("id", metavar="set_id")

    p = leaf(qdsub, "list", "只读：列出 root/qa-sets/*.json 及 fresh/outdated/invalid、状态计数、pending 摘要", qa_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(qdsub, "history", "只读：列出该 set 的旧版本快照（qa-set-history/<id>/<digest>.json）", qa_cmd.cmd_history)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="set_id")

    p = leaf(qdsub, "source-map", "只读：双向 qa-source-map（每个 source→items 列表/计数/path，零项明确，坏 source 标 invalid，missing 列已删来源；item→source 看 show 的 source_refs）", qa_cmd.cmd_source_map)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--digest", help="可选：按 qa-set-history 里的旧快照建图（64hex）")
    p.add_argument("id", metavar="set_id")

    p = leaf(qdsub, "validate", "只读：校验 nf-qa-set/1（schema + Q/A 成对 + source_refs 解析 + status gate + 摘要复算 + V6-29 qa form-check 重算）→ issues", qa_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="set.json", help="nf-qa-set/1；- 表示 stdin")

    p = leaf(qdsub, "confirm", "写 op（--confirm）：显式确认一条 item→confirmed；门槛：source_refs 存在且有效、digest/path/quote 对、非 outdated、非 deleted；不满足→NF-QA-018 零写入", qa_cmd.cmd_confirm)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--item", required=True, metavar="qa_id", help="qa item id（qa_...）")
    p.add_argument("--note", default=None, help="审阅注记（入 history）")
    p.add_argument("--expect-set-digest", dest="expect_set_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认（缺省 NF-QA-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="set_id")

    p = leaf(qdsub, "edit", "写 op（--confirm）：改一条 item 的 question/answer（至少一项，非空/限长），保留 source_refs/derived_from，追加 edits/history；status→needs_review 且同 id", qa_cmd.cmd_edit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--item", required=True, metavar="qa_id", help="qa item id（qa_...）")
    p.add_argument("--question", default=None, help="新问题（≤500 字符，非空）")
    p.add_argument("--answer", default=None, help="新答案（≤8000 字符，非空）")
    p.add_argument("--note", default=None)
    p.add_argument("--expect-set-digest", dest="expect_set_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-QA-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="set_id")

    p = leaf(qdsub, "delete", "写 op（--confirm）：删一条 item→deleted tombstone（不消失；保留来源/编辑/历史；其它 item 不动；旧 set 入 history）", qa_cmd.cmd_delete)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--item", required=True, metavar="qa_id", help="qa item id（qa_...）")
    p.add_argument("--note", default=None)
    p.add_argument("--expect-set-digest", dest="expect_set_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-QA-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="set_id")

    p = leaf(qdsub, "reproject", "写 op（--confirm）：source/rule 变后重算 set（保留 edits；只更新 changed/added/removed；fresh 字节不变；旧 set 进 history；confirmed 遇源改版→needs_review；坏 source→NF-QA-011 零写入）", qa_cmd.cmd_reproject)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--rule-id", dest="rule_id", default=None, help="可选：换用另一条 rule（改 rule → 新 rule_digest/set_digest）")
    p.add_argument("--expect-set-digest", dest="expect_set_digest", help="可选：乐观并发，当前 set_digest 必须等于它（否则 NF-QA-009）")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺省 NF-QA-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("id", metavar="set_id")

    num = sub.add_parser("number", help="V6-23 可复算数字：validate/eval/show/list/trace/save/render（nf-computed-number/1，受限公式 AST，不执行脚本）")
    _add_json_flag(num)
    num.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    # ---------------------------------------------------------------- consistency (V6-33)
    cd = sub.add_parser("consistency", help="V6-33 形态间一致性检查：policy list/show/validate/save · check · list/show/verify（nf-consistency-policy/1 · nf-consistency-report/1）")
    _add_json_flag(cd)
    cd.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（consistency-policies/consistency-reports 与 V6-30/31/32 产物在此 root 下）")
    cdsub = cd.add_subparsers(dest="consistency_cmd", required=True, parser_class=NfParser)

    pol = cdsub.add_parser("policy", help="一致性策略：list/show/validate/save（显式声明共享单元；canonical 不落第二份）")
    _add_json_flag(pol)
    pol.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    polsub = pol.add_subparsers(dest="consistency_policy_cmd", required=True, parser_class=NfParser)

    p = leaf(polsub, "list", "只读：列出 root/consistency-policies/*.json（valid/units_count/policy_digest/source_graph）", consistency_cmd.cmd_policy_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(polsub, "show", "只读：看一条 nf-consistency-policy/1（units/forms/field/match/normalize/source_graph/policy_digest + issues）", consistency_cmd.cmd_policy_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="policy_id")

    p = leaf(polsub, "validate", "只读：校验 nf-consistency-policy/1 草稿（schema + 非空/唯一 id/kind/form/field/source 存在/field 与 source kind 匹配 + policy_digest 复算）→ issues path/fix", consistency_cmd.cmd_policy_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="policy.json", help="nf-consistency-policy/1；- 表示 stdin")

    p = leaf(polsub, "save", "写 op（--confirm）：保存 nf-consistency-policy/1 到 root/consistency-policies/<id>.json（校验不过拒写；同 digest 幂等；同 id 异内容需 --replace --confirm，不静默覆盖）", consistency_cmd.cmd_policy_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="policy.json", help="nf-consistency-policy/1（- 表示 stdin）")
    p.add_argument("--replace", action="store_true", help="显式覆盖同 id 但内容不同的旧 policy（旧 report 仍保留）")
    p.add_argument("--confirm", action="store_true", help="显式确认落盘（缺省 NF-CONS-009）")
    p.add_argument("--at"); p.add_argument("--by", default="local")

    p = leaf(cdsub, "check", "只读：按 policy 从 V6-30 graph(longform)、V6-31 deck(cards)、V6-32 qa set(qa) 收集观察并与当前 source canonical 比较 → nf-consistency-report/1；不改任何内容；--save 需再给 --confirm（另存报告，不覆盖旧报告）", consistency_cmd.cmd_check)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--deck", default=None, metavar="deck_id", help="可选：显式指定 cards 形态的 deck（缺省用 policy.artifacts.cards 或自动发现唯一 deck）")
    p.add_argument("--qa-set", dest="qa_set", default=None, metavar="qaset_id", help="可选：显式指定 qa 形态的 qa set（缺省用 policy.artifacts.qa 或自动发现唯一 set）")
    p.add_argument("--save", action="store_true", help="除只读 check 外，另把报告存入 root/consistency-reports/<id>.json（需 --confirm；输出 {report, save}）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存报告（缺省 NF-CONS-009，零写入）")
    p.add_argument("--at"); p.add_argument("--by", default="local")
    p.add_argument("policy_id", metavar="policy_id", help="已保存的 nf-consistency-policy/1 id")

    p = leaf(cdsub, "list", "只读：列出 root/consistency-reports/*.json（valid/passed/mismatch/missing/unknown/policy/report_digest/created_at）", consistency_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(cdsub, "show", "只读：看一份已保存的 nf-consistency-report/1（逐 unit/形态/路径 found/expected、mismatches、repairs、issues、valid、current/stale）", consistency_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="report_id", help="cr_<16hex>")

    p = leaf(cdsub, "verify", "只读：复算 report_digest/id/summary/mismatches 一致性；带 --root 时再对当前 policy/inputs 复核 current/stale（旧报告仍可验完整性但不冒充当前）", consistency_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", default=None, metavar="report.json", help="校验一份未保存的 report JSON（- 表示 stdin）")
    p.add_argument("id", metavar="report_id", nargs="?", default=None)

    nsub = num.add_subparsers(dest="number_cmd", required=True, parser_class=NfParser)

    p = leaf(nsub, "validate", "校验公式/节点（只读）：schema + op 白名单 + 列/类型/where/期间；给 --root+--slot 可求值预览", number_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot")
    p.add_argument("--dataset-id", dest="dataset_id")
    p.add_argument("--name")
    p.add_argument("file", metavar="formula.json", help="受限 formula AST JSON（或 nf-computed-number/1 节点草稿；- 表示 stdin）")

    p = leaf(nsub, "eval", "按数据集求值（只读、不落盘）：返回 node(result/value_digest/formula_digest/computed_digest) + trace", number_cmd.cmd_eval)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot")
    p.add_argument("--dataset-id", dest="dataset_id")
    p.add_argument("--name")
    p.add_argument("--description")
    p.add_argument("file", metavar="formula.json")

    p = leaf(nsub, "show", "看已保存的可复算数字节点（只读；stale 标记当前槽位数据集是否变过）", number_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", metavar="num_id")

    p = leaf(nsub, "list", "列可复算数字节点（--slot 过滤；stale 标记）", number_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot")

    p = leaf(nsub, "trace", "回溯证据：公式/列/过滤/期间/行计数/dataset digest/结果/digests（只读；可指定旧 value_digest/computed_digest）", number_cmd.cmd_trace)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--value-digest", dest="value_digest", help="可选：history 中的旧 value_digest（取对应旧 trace）")
    p.add_argument("--computed-digest", dest="computed_digest", help="可选：旧 computed_digest 快照")
    p.add_argument("id", metavar="num_id")

    p = leaf(nsub, "save", "保存可复算数字（写 op：需 --confirm；幂等 already；旧 trace 快照保留）", number_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--slot")
    p.add_argument("--dataset-id", dest="dataset_id")
    p.add_argument("--name", help="指标名（进 id 派生与回溯；缺省取节点草稿里的 name）")
    p.add_argument("--description")
    p.add_argument("--confirm", action="store_true", help="显式确认落盘（缺省 NF-CALC-011）")
    p.add_argument("--at")
    p.add_argument("--by")
    p.add_argument("file", metavar="formula.json")

    p = leaf(nsub, "render", "把含 {{num:<id>}} 占位符的 markdown 一次渲染成 md/html/docx（写 op：需 --confirm；同一 AST 同显示串；manifest 记 value_digest/display）", number_cmd.cmd_render)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--out", required=True, help="输出目录")
    p.add_argument("--formats", help="逗号分隔：md,html,docx（缺省三种全导）")
    p.add_argument("--title")
    p.add_argument("--dataset-id", dest="dataset_id", help="可选：用该数据集重新求值（不落盘节点），拒绝 stale/跨契约")
    p.add_argument("--manifest", action="store_true", help="另写 <out>/manifest.json")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("file", metavar="template.md", help="markdown 模板（可含 {{num:<id>}} 占位符）")

    # ---------------------------------------------------------------- quantity (V6-27)
    qty = sub.add_parser("quantity", help="V6-27 量纲与数值格式：validate/render/parse/locales/units/date（nf-quantity/1，UCUM 子集+locale 显示+round-trip，只读）")
    _add_json_flag(qty)
    qsub = qty.add_subparsers(dest="quantity_cmd", required=True, parser_class=NfParser)
    _qf = lambda sp: (  # noqa: E731
        sp.add_argument("--input", help="quantity JSON（value/unit/precision/locale 或 nf-quantity/1 节点；- 表示 stdin）"),
        sp.add_argument("--value", help="canonical decimal 字符串（不接受 JSON number/NaN/Inf）"),
        sp.add_argument("--unit", help="UCUM 子集 canonical/别名码（kg、m/s、%、...）"),
        sp.add_argument("--locale", help="en-US/de-DE/zh-CN/fr-FR/ja-JP（未知 locale 报 NF-QTY-009）"),
        sp.add_argument("--dimension", help="可选：期望量纲（与 unit 不一致报 NF-QTY-006）"),
        sp.add_argument("--decimals", type=int, help="precision.decimals 0..12"),
        sp.add_argument("--rounding", choices=["half_up", "half_even", "half_down", "truncate"]),
        sp.add_argument("--scale", choices=["decimal", "percent"]),
    )
    p = leaf(qsub, "validate", "校验并返回 nf-quantity/1（canonical value/unit/dimension/precision/locale/display/digests；非法单位/精度/locale 报 NF-QTY-*）", quantity_cmd.cmd_validate)
    _qf(p)
    p = leaf(qsub, "render", "六 target 同 display（md/html/docx/pdf/card/qa）；只读内存；--out+--confirm 落盘并写 manifest（value/display/digests/locale/precision）", quantity_cmd.cmd_render)
    _qf(p)
    p.add_argument("--targets", help="逗号分隔 md,html,docx,pdf,card,qa（缺省全部）")
    p.add_argument("--title", help="导出文档标题")
    p.add_argument("--out", help="导出目录（配合 --confirm）")
    p.add_argument("--confirm", action="store_true", help="确认落盘导出（缺省 NF-QTY-013）")
    p = leaf(qsub, "parse", "round-trip：locale display → 同 value/unit/precision 的 nf-quantity/1（非 canonical/非法分组报 NF-QTY-010）", quantity_cmd.cmd_parse)
    p.add_argument("--display", required=True, help="canonical display 串（如 12,345.68 kg / 12.345,68 kg / 12,345.68%）")
    p.add_argument("--locale", required=True)
    p.add_argument("--rounding", choices=["half_up", "half_even", "half_down", "truncate"], help="保留原节点 rounding（缺省 half_up）")
    p.add_argument("--scale", choices=["decimal", "percent"], help="保留原节点 scale（缺省 decimal；percent 需显式）")
    p = leaf(qsub, "locales", "locale 数字/百分号/日期格式表（version=%s）" % "nf-quantity-format/1", quantity_cmd.cmd_locales)
    p.add_argument("--locale", help="可选：只回该 locale（未知 NF-QTY-009）")
    p = leaf(qsub, "units", "UCUM 子集单位/量纲/别名/前缀表（不做换算）", quantity_cmd.cmd_units)
    p.add_argument("--dimension", help="可选：只回该量纲的单位（如 mass/length/force）")
    p = leaf(qsub, "date", "locale 日期显示（ISO 8601 子集，不改时区；同族 nf-quantity-date/1）", quantity_cmd.cmd_date)
    p.add_argument("--value", required=True, help="YYYY-MM-DD 或 YYYY-MM-DDTHH:MM:SS[Z|±HH:MM]")
    p.add_argument("--locale", required=True)

    # ---------------------------------------------------------------- stale (V6-24)
    st = sub.add_parser("stale", help="V6-24 数据陈旧标记：check / preflight / show / recompute / ignore（nf-data-stale/1；旧稿可看但标 stale；一键只重算受影响项）")
    _add_json_flag(st)
    st.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    ssub = st.add_subparsers(dest="stale_cmd", required=True, parser_class=NfParser)

    p = leaf(ssub, "check", "只读：数据陈旧检查（computed node / dataset output heads / number-render manifests）→ nf-data-stale/1（无需 consent）", stale_cmd.cmd_check)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--output", action="append", default=[], metavar="MANIFEST", help="可选：数据根内的 number-render manifest.json 或 out_dir（可多次）")

    p = leaf(ssub, "preflight", "只读：交付前预检 — stale/unknown 计入 blockers，can_deliver 仅在全 fresh 时为 true", stale_cmd.cmd_preflight)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--output", action="append", default=[], metavar="MANIFEST", help="可选：数据根内的 number-render manifest.json 或 out_dir")

    p = leaf(ssub, "show", "只读：列已保存 stale 报告；给 id 取回并复算 report_digest（被改 → NF-STALE-005）", stale_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("id", nargs="?", metavar="dst_id", help="可选：已保存报告 id（dst_<16hex>）")

    p = leaf(ssub, "recompute", "一键重算受影响部分（写 op：需 --confirm；只重算 stale node/输出；fresh 不动；旧值/旧 trace/旧 report 保留；失败整次回滚）", stale_cmd.cmd_recompute)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--output", action="append", default=[], metavar="MANIFEST", help="可选：数据根内的 number-render manifest.json 或 out_dir")
    p.add_argument("--expect-report-digest", dest="expect_report_digest", help="可选：乐观并发 — 当前 stale report_digest 必须等于它（否则 NF-STALE-005）")
    p.add_argument("--confirm", action="store_true", help="显式确认重算写入（缺省 NF-STALE-003 零写入）")
    p.add_argument("--at")
    p.add_argument("--by", default="local-user")

    p = leaf(ssub, "ignore", "显式记录「暂不重算」（写 op：需 --confirm 与 --by；只追加 ack，仍 stale、不解除交付阻断）", stale_cmd.cmd_ignore)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--output", action="append", default=[], metavar="MANIFEST", help="可选：数据根内的 number-render manifest.json 或 out_dir")
    p.add_argument("--by", required=True, help="谁（必填：ignore 必须显式记录记录人）")
    p.add_argument("--note")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")


    # ---------------------------------------------------------------- point (V6-26)
    pt = sub.add_parser("point", help="V6-26 要点单元（Point Unit）：list/show/create/edit/usage/view-show/view-create/render（nf-point-unit/1 · nf-point-view/1 · nf-point-usage/1；单一 statement 三形态引用，改一处全同步）")
    _add_json_flag(pt)
    pt.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（同 order --root）")
    psub = pt.add_subparsers(dest="point_cmd", required=True, parser_class=NfParser)

    p = leaf(psub, "list", "只读：要点库列表（--query 搜索 / --label 过滤；含 state 与 usage 计数）", pt_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--query", help="标题/statement/labels 子串（大小写不敏感）")
    p.add_argument("--label", dest="label_filter", help="按 label 精确过滤")

    p = leaf(psub, "show", "只读：要点详情（statement/来源/证据状态/版本/digest/usage 摘要；--version 看旧版）", pt_cmd.cmd_show)
    p.add_argument("id", metavar="pt_id", help="要点 id（pt_<16hex>）")
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--version", type=int, help="可选：读指定旧版本（历史保留）")

    p = leaf(psub, "usage", "只读：谁在用（by_form/used_by 清单/count/locator 跳转/stale；nf-point-usage/1）", pt_cmd.cmd_usage)
    p.add_argument("id", metavar="pt_id", help="要点 id")
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(psub, "create", "写 op（--confirm）：创建要点单元（statement 单一真源 + 真实 claim/input 来源校验）", pt_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--title", required=True)
    p.add_argument("--statement", required=True)
    p.add_argument("--label", action="append", default=[], help="可多次：标签")
    p.add_argument("--source-json", dest="source_json", help="source JSON：{claim_refs:[{ledger_id,claim_id,evidence_sha256,ledger_sha256,ledger_path?}],input_refs:[{kind,id,digest,locator}]}")
    p.add_argument("--source-file", dest="source_file", metavar="FILE", help="source JSON 文件（- 表示 stdin）")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")
    p.add_argument("--by", default="local")
    p.add_argument("--note")

    p = leaf(psub, "edit", "写 op（--confirm + --if-match-digest）：改 statement/title/labels/source → version++/digest 变；默认立即重渲染三形态同步（--no-rerender 则旧 view 保持 stale）；旧版本保留", pt_cmd.cmd_edit)
    p.add_argument("id", metavar="pt_id", help="要点 id")
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--if-match-digest", dest="if_match_digest", required=True, help="乐观并发：当前 point_digest（冲突 NF-PT-010）")
    p.add_argument("--statement")
    p.add_argument("--title")
    p.add_argument("--label", action="append", default=[], help="可多次：整体替换 labels")
    p.add_argument("--source-json", dest="source_json")
    p.add_argument("--source-file", dest="source_file", metavar="FILE")
    p.add_argument("--no-rerender", dest="no_rerender", action="store_true", help="只保存新版本、不重渲染（保留旧 view 为 stale，之后用 nf point render 同步）")
    p.add_argument("--rerender", action="store_true", help="（默认行为）保存后立即把该点全部 view 重渲染同步；显式给出亦可")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")
    p.add_argument("--by", default="local")
    p.add_argument("--note")

    p = leaf(psub, "view-show", "只读：三形态 view（--id 单条 / --point-id 列该点全部；从 point 重算 rendered_text，旧 view 标 stale）", pt_cmd.cmd_view_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", metavar="ptv_id")
    p.add_argument("--point-id", dest="point_id", metavar="pt_id")

    p = leaf(psub, "view-create", "写 op（--confirm）：绑定 longform/card/qa view 到 point（只存 point_id/version/digest + 模板 + bind，不复制正文）", pt_cmd.cmd_view_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--form", required=True, choices=["longform", "card", "qa"])
    p.add_argument("--point-id", dest="point_id", required=True, metavar="pt_id")
    p.add_argument("--doc", required=True, help="引用落入的文档/卡片/问答 id")
    p.add_argument("--path", required=True, help="引用位置（如 body/0、cards[0].line、qa[0].answer）")
    p.add_argument("--slot", help="view_template.slot（缺省 body/card/qa）")
    p.add_argument("--wraps", choices=["paragraph", "one_line", "qa_answer"], help="缺省 longform→paragraph、card→one_line、qa→qa_answer")
    p.add_argument("--question", help="仅 qa：问题（答案引用 point）")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")
    p.add_argument("--by", default="local")

    p = leaf(psub, "render", "写 op（--confirm）：从当前 point 重渲染 view（--point-id 同步三形态，可选 --form；--view-id 单条）；旧 render 进 history", pt_cmd.cmd_render)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--view-id", dest="view_id", metavar="ptv_id")
    p.add_argument("--point-id", dest="point_id", metavar="pt_id")
    p.add_argument("--form", choices=["longform", "card", "qa"])
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--at")
    p.add_argument("--by", default="local")

    # ---------------------------------------------------------------- selftest
    leaf(sub, "selftest", "核心 op 冒烟（输出 nf-app-selftest/1；exit 0/1）", selftest_cmd.cmd_selftest)

    # ---------------------------------------------------------------- length (V6-25)
    ln = sub.add_parser("length", help="V6-25 长度预算槽位：budget show/validate/save/set · check · verify（nf-length-budget/1 + nf-length-check/1；只读 check 免 consent；写预算 --confirm）")
    _add_json_flag(ln)
    ln.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（budget save/set 用；同 order --root）")
    lsub = ln.add_subparsers(dest="length_cmd", required=True, parser_class=NfParser)

    def _add_length_source(p):
        p.add_argument("--budget", help="nf-length-budget/1 或原始 {slots,sections,totals} JSON 文件")
        p.add_argument("--spec", help="nf-md-spec/1 JSON（slot.budget / section.budget / spec.budget；schema 可缺省）")
        p.add_argument("--template", help="nf-template/1 模板包目录或 template.json（自动取其内嵌 spec）")
        p.add_argument("--recipe", help="nf-recipe/1 JSON（自动取 refs.spec.path；或用 --spec 指定）")

    def _add_length_contents(p):
        p.add_argument("--contents", help="{slot_id: text} JSON 文件；缺省槽位=unknown（阻断）")
        p.add_argument("--text", action="append", default=[], metavar="SLOT=PATH", help="直接给槽位内容文件（UTF-8 保留原换行；可多次；与 --contents 合并）")
        p.add_argument("--target-kind", dest="target_kind", choices=["contents", "spec", "budget", "template", "recipe", "draft", "order"], help="目标类型标签（进 target，不进 check_digest）")
        p.add_argument("--target-ref", dest="target_ref", help="目标引用标签（进 target，不进 check_digest）")

    lbd = lsub.add_parser("budget", help="长度预算声明：show / validate / save（需 --confirm）/ set（改 spec 的 slot.budget，需 --confirm）")
    _add_json_flag(lbd)
    lbd.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    lbd_sub = lbd.add_subparsers(dest="length_budget_cmd", required=True, parser_class=NfParser)

    p = leaf(lbd_sub, "show", "只读：从 budget/spec/template/recipe 取并规范化长度预算 → nf-length-budget/1（id/budget_digest 可复算）", length_cmd.cmd_budget_show)
    _add_length_source(p)

    p = leaf(lbd_sub, "validate", "只读：校验长度预算声明（min<=max、未知单位、重复 slot+unit 等）；valid=false 不冒充通过", length_cmd.cmd_budget_validate)
    _add_length_source(p)

    p = leaf(lbd_sub, "save", "写：保存规范化预算到 <root>/length/budgets/<lb_id>.json（需 --confirm；缺省 NF-LEN-011 零写入）", length_cmd.cmd_budget_save)
    _add_length_source(p)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺省 NF-LEN-011）")
    p.add_argument("--at")
    p.add_argument("--by", default="local-user")

    p = leaf(lbd_sub, "set", "写：在 --root 内按槽位改 spec 的 slot.budget（保持槽位正文与其他字段；同步 template.json 的 spec.sha256/hashes；需 --confirm）", length_cmd.cmd_budget_set)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--spec-path", dest="spec_path", required=True, help="root 内相对 spec 路径，如 templates/demo/spec.json")
    p.add_argument("--slot", required=True, help="要改预算的槽位 id（如 SLT-01）")
    p.add_argument("--unit", choices=["chars", "words", "tokens"], default="chars")
    p.add_argument("--min", type=int, help="下限（>=0）；不给则保留原下限")
    p.add_argument("--max", type=int, help="上限（>=1）；不给则保留原上限")
    p.add_argument("--clear", action="store_true", help="清除该槽位在该 unit 的 min/max 键（不清正文）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺省 NF-LEN-011）")
    p.add_argument("--at")
    p.add_argument("--by", default="local-user")

    p = leaf(lsub, "check", "只读：对真实槽位内容按固定口径计数 → nf-length-check/1（used/min/max/remaining/over_by/under_by/status/path/fix；不改内容）", length_cmd.cmd_check)
    _add_length_source(p)
    _add_length_contents(p)

    p = leaf(lsub, "verify", "只读：把已保存检查与当前预算+内容复算 → nf-length-verify/1（fresh / stale / invalid；旧检查不得冒充通过）", length_cmd.cmd_verify)
    p.add_argument("report", metavar="check.json", help="已保存的 nf-length-check/1（或 CLI --json 信封文件）")
    _add_length_source(p)
    _add_length_contents(p)

    # ---------------------------------------------------------------- regression (V6-42)
    rg = sub.add_parser("regression", help="V6-42 样例回归集：suite validate/save/list/show · run · report show/verify/list/save · deliverable（nf-regression-suite/1 · nf-regression-report/1；每 case 真实执行既有 op，逐例 pass/fail + expected/actual/path/first_diff；--changed 只重跑受影响样例；无 suite / 0 case / 不可执行 → deliverable=false）")
    _add_json_flag(rg)
    rg.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    rgsub = rg.add_subparsers(dest="regression_cmd", required=True, parser_class=NfParser)

    rgs = rgsub.add_parser("suite", help="样例回归 suite：validate / save / list / show（nf-regression-suite/1；绑定 pack/recipe 版本 + cases 输入 digest + expected digest/断言 + covers）")
    _add_json_flag(rgs)
    rgs.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    rgssub = rgs.add_subparsers(dest="regression_suite_cmd", required=True, parser_class=NfParser)

    p = leaf(rgssub, "validate", "只读：校验 nf-regression-suite/1 草稿（schema + 绑定 + input_digest/input.files digest + expected digest/value/assertions path/op + covers + suite_digest 复算）→ valid/issues(path,code,message,fix,expected,actual)", regression_cmd.cmd_suite_validate)
    p.add_argument("file", metavar="suite.json", help="nf-regression-suite/1 草稿（- 表示 stdin）")

    p = leaf(rgssub, "save", "写 op（--confirm --reason）：校验通过后存 <root>/regression-suites/<suite_id>.json（canonical 原子写）；同 id 同内容 already=true；同 id 异内容 NF-REG-007 不覆盖旧 suite", regression_cmd.cmd_suite_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="suite.json", help="nf-regression-suite/1（- 表示 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存（缺省 NF-REG-005 exit 3，零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-REG-006）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    p = leaf(rgssub, "list", "只读：列出 <root>/regression-suites/*.json（valid/issues_count/case_count/version/pack/recipe/suite_digest/path；坏文件列 invalid 不静默跳过）", regression_cmd.cmd_suite_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(rgssub, "show", "只读：显示 suite（suite_id 从 root 读；或给 suite.json / -）；复算校验不过 → NF-REG-003", regression_cmd.cmd_suite_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="suite_id|suite.json|-", help="suite_id（rs_...）/ suite 文件 / -（stdin）")

    p = leaf(rgsub, "run", "只读执行（不写 root；写仅发生在系统临时目录并清理）：按 suite 逐 case 真实调用既有 op（form-sample-verify/export、rebuild-verify、order-can-build、impact-analyze 等白名单），产出 nf-regression-report/1；失败 exit 1 但 result 仍带完整报告；--changed 只重跑 covers/输入文件匹配的 case，未选显式 skipped；无 covers 标 unknown 并 fail-safe 重跑；verdict=failed → NF-REG-015 exit 1", regression_cmd.cmd_run)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("suite", metavar="suite_id|suite.json|-", help="suite_id（root/regression-suites/）/ suite 文件 / -（stdin）")
    p.add_argument("--base-dir", dest="base_dir", help="输入文件 base_dir（缺省：suite 文件所在目录；suite_id → root）；input.files 路径必须落在 base_dir 内")
    p.add_argument("--changed", action="append", default=[], metavar="ASSET_OR_PATH", help="受影响资产/模块/路径（可多次，如 asset:KEY / module:m / app/core/src/form_templates.rs）；只重跑 covers 或 input.files[].path 匹配的 case")
    p.add_argument("--case", action="append", default=[], metavar="CASE_ID", help="只跑指定 case id（可多次；与 --changed 交集）；未选 case 显式 skipped")
    p.add_argument("--timeout-ms", dest="timeout_ms", type=int, help="每 case 墙钟上限（毫秒；超时 → fail + case_timeout issue，事后判定不抢占）")
    p.add_argument("--at", help="ISO8601 created_at（不进 report_digest）")
    p.add_argument("--save", action="store_true", help="另把报告存入 <root>/regression-reports/<id>.json（写 op：需 --confirm 与 --reason）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存报告（缺省 NF-REG-008 exit 3 零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-REG-009）")
    p.add_argument("--by", default="user")

    rgr = rgsub.add_parser("report", help="样例回归报告：show / verify / list / save（nf-regression-report/1；被改/不自洽不得冒充有效；给 --root 时核对当前 suite 是否仍同 digest → stale）")
    _add_json_flag(rgr)
    rgr.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    rgrsub = rgr.add_subparsers(dest="regression_report_cmd", required=True, parser_class=NfParser)

    p = leaf(rgrsub, "show", "只读：显示已保存/给定 nf-regression-report/1（复算 report_digest/id/summary 自洽；被改/不自洽 → NF-REG-011；不存在 → NF-REG-012）", regression_cmd.cmd_report_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="report_id|report.json|-", help="report_id（rr_...）/ 报告文件 / -（stdin）")

    p = leaf(rgrsub, "verify", "只读：复核报告（schema/report_digest/id/summary 复算自洽）；给 --root 时核对当前 suite 是否仍在且 digest 相同 → current/stale（旧报告不冒充当前）→ nf-regression-report-verify/1", regression_cmd.cmd_report_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="report_id|report.json|-", help="report_id / 报告文件 / -（stdin）")

    p = leaf(rgrsub, "list", "只读：列出 <root>/regression-reports/*.json（valid/issues_count/verdict/passed/failed/skipped/report_digest/created_at/path；坏文件列 invalid 不静默跳过）", regression_cmd.cmd_report_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(rgrsub, "save", "写 op（--confirm --reason）：保存前复核报告完整性（被改/不自洽 → NF-REG-011 零写）后存 <root>/regression-reports/<id>.json；同 id 同内容 already=true；同 id 异内容 NF-REG-010 不覆盖", regression_cmd.cmd_report_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="report.json|-", help="nf-regression-report/1（- 表示 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存（缺省 NF-REG-008 exit 3，零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-REG-009）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    p = leaf(rgsub, "deliverable", "只读交付门：给 pack/recipe（版本取自请求或 root 的 domain_packs/catalog.json / packages/installed / recipes）或 suite_id → nf-regression-deliverable/1：无 suite / 0 case / 不可执行（缺输入、摘要不符、无期望）/ 版本不符 → deliverable=false + reason/fix（新包不配样例不算可交付）", regression_cmd.cmd_deliverable)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--pack-id", dest="pack_id", help="pack id（V6-17 域包 / V6-20 离线包）")
    p.add_argument("--pack-version", "--version", dest="pack_version", help="pack 版本（缺省从 root 的安装登记解析）")
    p.add_argument("--recipe-id", dest="recipe_id", help="recipe id（root/recipes/<id>.json）")
    p.add_argument("--recipe-version", dest="recipe_version", help="recipe 版本（缺省从 root/recipes/<id>.json 读取）")
    p.add_argument("--suite-id", dest="suite_id", help="直接以某 suite 为目标（从 suite 的绑定解析 pack/recipe 版本）")

    # ---------------------------------------------------------------- diff (V6-43)
    df = sub.add_parser("diff", help="V6-43 产物 diff / 两次装配对照：两次 run / 两套做法 / 两个产物按 section/块/card/qa 对齐 + 行级 Myers diff + 回源；nf-assembly-diff/1；accept 需显式 --side + --confirm")
    _add_json_flag(df)
    df.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根")
    dfsub = df.add_subparsers(dest="diff_cmd", required=True, parser_class=NfParser)

    p = leaf(dfsub, "build", "只读比较两次装配：--from/--to 形如 run:runs/<order>/<run> / output:out/a.md / assembly:card-decks/x.json（或 artifact id）；markdown 按标题+块、preview/graph 按 block id、card-deck 按 card id、qa-set 按 qa id 对齐；changed 给 before/after + Myers +/- hunks + source_refs；identical / added / removed；输出 nf-assembly-diff/1（report_digest 同输入同 digest）；--save 走显式写（--confirm --reason），比较默认零写、绝不改交付指针", diff_cmd.cmd_build)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--from", dest="from_spec", required=True, metavar="KIND:REF", help="from 输入：run:runs/<order>/<run> / output:<root 内相对路径> / assembly:<root 内相对路径或 artifact id>（无前缀按形状猜）")
    p.add_argument("--to", dest="to_spec", required=True, metavar="KIND:REF", help="to 输入（同 --from）")
    p.add_argument("--from-form", dest="from_form", choices=["longform", "cards", "qa"], help="from 期望形态（缺省按输入内容判定；与内容不符 → NF-AD-004）")
    p.add_argument("--to-form", dest="to_form", choices=["longform", "cards", "qa"], help="to 期望形态")
    p.add_argument("--context", type=int, help="行级 diff 上下文行数 0..10（缺省 3；进 line_diff.context 与 report_digest）")
    p.add_argument("--at", help="ISO8601 created_at（不进 report_digest）")
    p.add_argument("--save", action="store_true", help="另把报告存入 <root>/assembly-diffs/<id>.json（写 op：需 --confirm --reason）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存报告（缺省 NF-AD-007，零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-AD-008）")
    p.add_argument("--by", default="user")

    p = leaf(dfsub, "show", "只读：显示已保存/给定 nf-assembly-diff/1（复算 schema/report_digest/id/summary/changes 行级 diff；被改/不自洽 → NF-AD-005）", diff_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="report_id|report.json|-", help="report_id（ad_...）/ 报告文件 / -（stdin）")

    p = leaf(dfsub, "verify", "只读：复核报告（schema/report_digest/id/summary/changes id/unit digest/line_diff 复算）；给 --root 时重读当前 from/to 输入核对 digest → current/stale（旧报告不冒充当前）→ nf-assembly-diff-verify/1", diff_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="report_id|report.json|-", help="report_id / 报告文件 / -（stdin）")

    p = leaf(dfsub, "list", "只读：列出 <root>/assembly-diffs/*.json（valid/issues_count/from/to/summary/report_digest/created_at/path；坏文件列 invalid 不静默跳过）", diff_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(dfsub, "save", "写 op（--confirm --reason）：保存前复核报告完整性（被改 → NF-AD-005 零写）后存 <root>/assembly-diffs/<id>.json（canonical 原子写）；同 id 同内容 already=true，同 id 异内容 NF-AD-009 不覆盖旧报告；不写交付指针", diff_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("file", metavar="report.json|-", help="nf-assembly-diff/1（- 表示 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认保存（缺省 NF-AD-007，零写）")
    p.add_argument("--reason", help="保存原因（非空；空 → NF-AD-008）")
    p.add_argument("--by", default="user")
    p.add_argument("--at")

    p = leaf(dfsub, "accept", "写 op：显式接受某次 diff 的 from|to 一侧为交付版（需 --side from|to + --confirm；MCP 还需 consent+edit grant）→ 写单独 nf-diff-accept/1 记录 <root>/delivery-acceptances/<ac_id>.json 并把 current.json 指针指向它；缺 side→NF-AD-011，缺 confirm→NF-AD-012，stale→NF-AD-013，被改→NF-AD-005；同 report+side 重复 accept 幂等；旧记录保留", diff_cmd.cmd_accept)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("report_id", metavar="report_id", help="已保存 diff 报告 id（ad_...）")
    p.add_argument("--side", required=True, choices=["from", "to"], help="接受哪一侧为交付版（必填；绝不默认选边/自动选新）")
    p.add_argument("--confirm", action="store_true", help="显式确认接受（缺省 NF-AD-012，零写）")
    p.add_argument("--reason", help="接受原因（记录里保存）")
    p.add_argument("--by", default="user", help="接受人 accepted_by（默认 user）")
    p.add_argument("--at", help="ISO8601 at（确定性测试用）")

    p = leaf(dfsub, "acceptances", "只读：列出 <root>/delivery-acceptances/*.json 接受记录 + current.json 当前交付版指针（valid/issues；坏文件/坏指针不静默跳过）→ nf-diff-acceptance-list/1", diff_cmd.cmd_acceptances)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(dfsub, "acceptance", "只读：显示当前交付版接受记录（current）或按 ac_id 显示一条 nf-diff-accept/1（被改 → NF-AD-014；不存在 → NF-AD-015）", diff_cmd.cmd_acceptance)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("acceptance_id", nargs="?", metavar="ac_id|current", help="ac_...（缺省 current → 读交付指针指向的记录）")

    p = leaf(dfsub, "source", "只读：把某条 change 的 before/after source_refs 回钉到当前源（run provenance fragment / output 文件行段 / point_unit / computed_number / deck / qa / graph）；状态 fresh|stale|missing，不伪造链接 → nf-assembly-diff-source/1", diff_cmd.cmd_source)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="report_id|report.json|-", help="报告 id / 文件 / -")
    p.add_argument("--change", help="change id（report.changes[].id）")
    p.add_argument("--change-path", dest="change_path", help="或按 change.path 选（如 sections/h_xxx/blocks/0）")
    p.add_argument("--side", choices=["both", "before", "after"], default="both", help="回源哪一侧（默认 both）")

    # ---------------------------------------------------------------- task-center (V6-58)
    tc = sub.add_parser("task-center", help="V6-58 统一任务中心（nf-task-center/1）：持久化任务台账 + 受控长任务 runner；kind import|assemble|export|ccos|ai；CLI/MCP/Studio 同一列表；进度每步持久化、取消立即生效、失败原因+重试 attempt、产物 path+sha256、重启恢复、tamper fail-closed")
    _add_json_flag(tc)
    tc.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（<root>/task-center/ 所在；缺省 cwd）")
    tcsub = tc.add_subparsers(dest="task_center_cmd", required=True, parser_class=NfParser)

    p = leaf(tcsub, "submit", "写 op（--confirm --reason）：提交受控任务 kind=import|assemble|export|ccos|ai（--input FILE 绝对化后入请求，或 --content TEXT；--pace-ms 每步节流便于观察/取消；--idempotency-key 幂等防重）→ nf-task-center-operation/1（status=queued，progress/steps/logs 已落盘）", task_center_cmd.cmd_submit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--kind", required=True, choices=["import", "assemble", "export", "ccos", "ai"], help="任务类型：import=JSON 规范化；assemble=sections→markdown；export=UTF-8 文本→导出 JSON；ccos=本地 CCOS 载荷；ai=确定性本地抽取草稿（不调模型/不联网）")
    p.add_argument("--title", help="任务标题（缺省 <kind> task）")
    p.add_argument("--input", help="输入文件路径（相对当前目录解析为绝对路径；可先指向不存在的文件，run 时失败给 NF-TC-101，补文件后 retry）")
    p.add_argument("--content", help="内联输入内容（与 --input 二选一）")
    p.add_argument("--pace-ms", dest="pace_ms", type=int, help="每步完成后节流毫秒数（0..60000；取消在节流期立即生效）")
    p.add_argument("--idempotency-key", dest="idempotency_key", help="幂等键：同键同请求返回原任务 already=true；同键异请求 NF-TC-010")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-TC-004 exit 3 零写）")
    p.add_argument("--reason", default="", help="写盘原因（非空；空→NF-TC-005 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签（默认 local）")
    p.add_argument("--at", help="ISO8601 时间（可选；进 created_at/updated_at/事件）")

    p = leaf(tcsub, "run", "写 op（--confirm --reason）：同步执行 queued/running 任务的剩余步骤并每步落盘；每步前后锁内检查取消标记（取消后不再写产物/不再推进）；succeeded 幂等不变；failed 用 retry；崩溃遗留 run lock 用 --resume 显式接管 → nf-task-center-operation/1（任务失败 exit 1 且 error 带 code/message/fix，result.task.error 同）", task_center_cmd.cmd_run)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="任务 id：tc_<16hex>")
    p.add_argument("--resume", action="store_true", help="接管崩溃遗留 run lock 并从未完成步骤继续（已 done 步骤跳过；已记录产物 sha256 匹配则跳过重写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-TC-004 exit 3 零写）")
    p.add_argument("--reason", default="", help="写盘原因（非空；空→NF-TC-005 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签（默认 local）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(tcsub, "show", "只读：按 id 读磁盘任务记录并复核 schema/task_digest/id（缺→NF-TC-002；被改/坏→NF-TC-003 fail-closed）→ nf-task-center/1（progress/steps/logs/error/artifacts/retry_of/attempt）", task_center_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="任务 id：tc_<16hex>")

    p = leaf(tcsub, "list", "只读：扫 <root>/task-center/tasks/*.json 全量统一列表（CLI/MCP/Studio 提交同列），可按 kind/status/submitted-via 过滤；坏/被改记录进 invalid 不静默跳过 → nf-task-center-list/1", task_center_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--kind", choices=["import", "assemble", "export", "ccos", "ai"], help="按 kind 过滤")
    p.add_argument("--status", choices=["queued", "running", "succeeded", "failed", "cancelled"], help="按 status 过滤")
    p.add_argument("--submitted-via", dest="submitted_via", choices=["cli", "mcp", "studio"], help="按来源面过滤")

    p = leaf(tcsub, "logs", "只读：读任务日志切片（--level info|warn|error 过滤后取末尾 --limit 条，默认 200，上限 1000）→ nf-task-center-log/1（total/count/truncated/log_digest）", task_center_cmd.cmd_logs)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="任务 id：tc_<16hex>")
    p.add_argument("--limit", type=int, help="返回末尾条数（1..1000；默认 200）")
    p.add_argument("--level", choices=["info", "warn", "error"], help="只返回该级别日志")

    p = leaf(tcsub, "cancel", "写 op（--confirm --reason）：queued/running → 立即 cancelled（写取消标记+改记录并落盘；runner 下一步前/提交前见标记即停，不再写产物/不推进）；已 cancelled 幂等；succeeded/failed 拒绝且不改结果（refused=true, exit 1, result 带原任务）→ nf-task-center-operation/1", task_center_cmd.cmd_cancel)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="任务 id：tc_<16hex>")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-TC-004 exit 3 零写）")
    p.add_argument("--reason", default="", help="取消原因（非空；空→NF-TC-005 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签（默认 local）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(tcsub, "retry", "写 op（--confirm --reason）：仅对 failed 任务生成新 attempt（新 tc_ id，retry_of=父 id，attempt=父+1，旧失败记录+日志原样保留）；同请求重跑；--retry-key 幂等返回已有 attempt；非 failed 拒绝且不改（refused=true, exit 1）→ nf-task-center-operation/1", task_center_cmd.cmd_retry)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="失败任务 id：tc_<16hex>")
    p.add_argument("--retry-key", dest="retry_key", help="重试幂等键：同父同键返回已有 attempt（already=true）；缺省每次新建 attempt")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-TC-004 exit 3 零写）")
    p.add_argument("--reason", default="", help="重试原因（非空；空→NF-TC-005 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签（默认 local）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(tcsub, "verify", "只读：复核 task_digest/schema/id、每个产物 path（root 相对）存在且 sha256==digest、事件链 seq/prev_digest/event_digest → nf-task-center-verify/1（ok=false 仍 exit 0 + issues；被改 fail 指出处）", task_center_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="任务 id：tc_<16hex>")

    # ---------------------------------------------------------------- workspace-bundle (V6-59)
    wb = sub.add_parser("workspace-bundle", help="V6-59 工作区可携带包（nf-workspace-bundle/1）：单项目确定性 zip — export/import/list/show/verify；按生产单依赖闭包收集生产单/做法/输入/run/锁/历史报告，排除无关项目数据；另一 root 导入后校验逐文件 sha256/manifest_digest；缺件清楚列且不声称 ready；导入后可继续既有 rebuild verify / impact analyze 等操作")
    _add_json_flag(wb)
    wb.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/ recipes/ runs/ input-locks/ locks/ 所在；缺省 cwd）")
    wbsub = wb.add_subparsers(dest="workspace_bundle_cmd", required=True, parser_class=NfParser)

    p = leaf(wbsub, "export", "写 op（--confirm --reason）：按 --root + ORDER_ID 收集该项目生产单依赖闭包（生产单/做法/可解析 spec/graph/template/输入/run/锁/历史报告）→ manifest.json + payload/… 确定性 zip；默认 <root>/workspace-bundles/<bundle_id>.zip；同内容幂等 already=true，异内容不覆盖；缺件列 manifest.missing 且 complete/ready_for_continue=false → nf-workspace-bundle-export/1", workspace_bundle_cmd.cmd_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="ORDER_ID", help="锚定的已存生产单 id（<root>/orders/<order_id>.json，po_…）")
    p.add_argument("--out", help="输出 zip 路径（可省；默认 <root>/workspace-bundles/<bundle_id>.zip；已存在同内容幂等、异内容 NF-WSB-006 不覆盖）")
    p.add_argument("--project-id", dest="project_id", help="可选项目 id（模式 ^[a-z0-9][a-z0-9._-]{0,63}$；缺省 prj-<order 后缀>）")
    p.add_argument("--project-name", dest="project_name", help="可选项目名（缺省生产单 title）")
    p.add_argument("--confirm", action="store_true", help="显式确认写盘（缺→NF-WSB-004 exit 3 零写）")
    p.add_argument("--reason", default="", help="导出原因（非空；空→NF-WSB-005 exit 3 零写）")
    p.add_argument("--by", default="local", help="操作人/来源标签")
    p.add_argument("--at", help="ISO8601 时间（可选；进 manifest.created_at，同 at/by 同内容 → 同 bundle_id/同 zip 字节）")

    p = leaf(wbsub, "import", "写 op（--confirm --reason）：校验 zip（路径穿越/symlink/重名/zip bomb/清单外文件/缺 payload/manifest_digest/逐文件 sha256/bytes）→ 按 root_path 恢复到目标 root；同内容幂等 already=true；不同内容冲突 NF-WSB-021 拒收零写；missing 非空 → status=incomplete、ready_for_continue=false、continuable=false（不冒充 ready）→ nf-workspace-bundle-import/1", workspace_bundle_cmd.cmd_import)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("zip", metavar="ZIP", help="另一机带来的工作区包 zip（nf workspace-bundle export 输出）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-WSB-022 exit 3 零写）")
    p.add_argument("--reason", default="", help="导入原因（非空；空→NF-WSB-023 exit 3 零写）")
    p.add_argument("--by", default="local", help="操作人/来源标签")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(wbsub, "verify", "只读：复核外部 zip（--zip）或已导入 root 的包（--root + --bundle-id，同时复核恢复后的文件与 manifest 一致）→ nf-workspace-bundle-verify/1（ok, manifest_digest 复算, files_checked, restored_files_checked/restored_ok, missing, complete, ready_for_continue, issues[code,path,message,fix], verify_digest）；ok=false 仍 exit 0 + issues", workspace_bundle_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（仅 --bundle-id 需要）")
    p.add_argument("--zip", help="外部 zip 路径（与 --bundle-id 二选一）")
    p.add_argument("--bundle-id", dest="bundle_id", help="已存/已导入 bundle id（wsb_<16hex>；配 --root；与 --zip 二选一）")

    p = leaf(wbsub, "show", "只读：看外部 zip（--zip）或已导入 root 的包（--root + --bundle-id）manifest 全量/文件 role+sha256+bytes/缺失/外部依赖/历史摘要/import_status → nf-workspace-bundle-show/1；坏包/被改 manifest 直接拒（issues 码）", workspace_bundle_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（仅 --bundle-id 需要）")
    p.add_argument("--zip", help="外部 zip 路径（与 --bundle-id 二选一）")
    p.add_argument("--bundle-id", dest="bundle_id", help="已存/已导入 bundle id（wsb_<16hex>；配 --root）")

    p = leaf(wbsub, "list", "只读：扫 <root>/workspace-bundles/*.zip 逐包复核并列出（含导入回执 imported/import_status）；坏/被改/文件名不符进 invalid 不静默跳过 → nf-workspace-bundle-list/1", workspace_bundle_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # ---------------------------------------------------------------- assembly-view (V6-62)
    av = sub.add_parser("assembly-view", help="V6-62 装配视图（nf-assembly-view/1）：一个屏看全一条链——输入槽→做法→运行→产物→交付；同快照 digest 选中任意节点看 detail/preview/diff，并给 view/diff/submit-task/execute/rollback 动作（写经 V6-58 task-center 与 V6-56 human gate）")
    _add_json_flag(av)
    av.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/ recipes/ runs/ delivery-acceptances/ 所在；缺省 cwd）")
    avsub = av.add_subparsers(dest="assembly_view_cmd", required=True, parser_class=NfParser)
    p = leaf(avsub, "show", "只读：按生产单聚合真实五段链（输入槽→做法→运行→产物→交付），每节点 id/kind/title/path/sha256 digest/state/links/actions，缺段 not_available+reason，稳定 view_digest → nf-assembly-view/1", assembly_view_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order", required=True, help="已存生产单 id（nf-production-order/1）")
    p = leaf(avsub, "select", "只读：选任意节点 → 同一 snapshot digest 的 detail+preview+确定性 diff（可选 --against 另一节点）；--expect-view/--expect-node 与当前不符报 NF-AV-010 stale；未知选择 NF-AV-004 → nf-assembly-view-selection/1", assembly_view_cmd.cmd_select)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order", required=True, help="生产单 id")
    p.add_argument("--node", required=True, help="要选中的节点 id（show 的 nodes_index）")
    p.add_argument("--against", help="同快照内的对照节点 id（与选中节点做逐行确定性 diff）")
    p.add_argument("--expect-view", dest="expect_view", help="期望 view_digest；外部变更后报 NF-AV-010 stale")
    p.add_argument("--expect-node", dest="expect_node", help="期望节点 digest；不符报 NF-AV-010 stale")
    p = leaf(avsub, "actions", "只读：列节点的 view/diff/submit-task/execute/rollback descriptors（available/why/input_template；execute 的真实 V6-56 gate 状态、rollback 的 V6-47 undo 资格）；省略 --node 列全部节点 → nf-assembly-view-actions/1", assembly_view_cmd.cmd_actions)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order", required=True, help="生产单 id")
    p.add_argument("--node", help="节点 id（省略=全部节点）")
    p = leaf(avsub, "submit-task", "写 op（fs_write + edit + consent；--confirm --reason）：为节点提交 V6-58 task-center 任务（kind 缺省 input→import/recipe|run→assemble/artifact|delivery→export）并写 <root>/assembly-view/links/<task_id>.json 回链；未知节点拒绝、stale 拒绝 → nf-assembly-view-operation/1", assembly_view_cmd.cmd_submit_task)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order", required=True, help="生产单 id")
    p.add_argument("--node", required=True, help="节点 id")
    p.add_argument("--kind", choices=["import", "assemble", "export", "ccos", "ai"], help="任务类型（缺省按节点阶段映射）")
    p.add_argument("--title", help="任务标题（缺省带生产单/节点上下文）")
    p.add_argument("--input", help="输入文件路径（与 --content 二选一；都不给则自动附节点上下文 JSON 为 content）")
    p.add_argument("--content", help="内联任务内容（与 --input 二选一）")
    p.add_argument("--idempotency-key", dest="idempotency_key", help="幂等键（透传 V6-58）")
    p.add_argument("--submitted-via", dest="submitted_via", choices=["cli", "mcp", "studio"], help="来源面（缺省 cli）")
    p.add_argument("--expect-view", dest="expect_view", help="期望 view_digest；不符 NF-AV-010 stale 零写")
    p.add_argument("--expect-node", dest="expect_node", help="期望节点 digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-AV-020 exit 3 零写）")
    p.add_argument("--reason", default="", help="写入原因（非空；空→NF-AV-021 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p = leaf(avsub, "execute", "写 op（fs_write + edit + consent；--confirm --reason）：经既有 V6-56 human-gate-apply 对节点主体执行对应闸门动作（run→mark-reviewed / artifact→export / delivery→deliver）；缺具名人类确认→原样 NF-HC-030 零写，无绕过参数 → nf-assembly-view-operation/1", assembly_view_cmd.cmd_execute)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order", required=True, help="生产单 id")
    p.add_argument("--node", required=True, help="run/artifact/delivery 节点 id")
    p.add_argument("--expect-view", dest="expect_view", help="期望 view_digest；不符 NF-AV-010 stale 零写")
    p.add_argument("--expect-node", dest="expect_node", help="期望节点 digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-AV-020 exit 3 零写）")
    p.add_argument("--reason", default="", help="执行原因（非空；空→NF-AV-021 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    # ---------------------------------------------------------------- my-action (V6-60)
    ma = sub.add_parser("my-action", help="V6-60 我的动作（用户组合，nf-my-action/1）：把已注册 op 组合成命名动作并复用——save/list/show/update/run；每步仅引用统一能力注册表真实 op（禁 my-action-* 递归）；params 声明 + {{param}} 文本占位（无脚本/eval）；show 预览有效参数与每步是否写；update 生成新版本保留历史；run 逐步走同一 core op 分派层，只读步骤直接、写步骤缺 --approve/grant/显式 confirm/非空 reason 即在该步 blocked 不继续；失败定位 step/op/code/message/fix + 已完成/未执行")
    _add_json_flag(ma)
    ma.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（<root>/my-actions/ 所在；缺省 cwd）")
    masub = ma.add_subparsers(dest="my_action_cmd", required=True, parser_class=NfParser)

    p = leaf(masub, "save", "写 op（--confirm --reason）：保存命名组合动作（--file 规格 {name,description?,params?,steps}）→ 校验 op 在注册表/参数声明/{{param}} 占位/禁 script-shellevall 后写 <root>/my-actions/actions/<id>.json + versions/<id>/v1.json；同名已存在→NF-MA-003（改动用 update）；同规格重存 already=true → nf-my-action-operation/1", my_action_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", required=True, help="动作规格 JSON 文件（{name,description?,params?,steps}；- 表示 stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-MA-004 exit 3 零写）")
    p.add_argument("--reason", default="", help="写盘原因（非空；空→NF-MA-005 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签（默认 local）")
    p.add_argument("--at", help="ISO8601 时间（可选；进 created_at/updated_at/action_digest）")

    p = leaf(masub, "update", "写 op（--confirm --reason）：用新完整规格更新已有动作 → version+1 写新版本文件并更新最新记录（旧版本保留可 show --version 查看）；改名也不能撞已有 name；expected_version 不符→NF-MA-009 零写；同规格→already=true 不升版 → nf-my-action-operation/1（history/previous_version）", my_action_cmd.cmd_update)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("name", nargs="?", help="要更新的动作 name（与 --id 二选一）")
    p.add_argument("--id", help="要更新的动作 id（ma_<16hex>；与 name 二选一）")
    p.add_argument("--file", required=True, help="新的完整规格 JSON 文件（{name,description?,params?,steps}）")
    p.add_argument("--expected-version", dest="expected_version", type=int, help="乐观锁：必须等于当前最新 version，否则 NF-MA-009 零写")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-MA-004 exit 3 零写）")
    p.add_argument("--reason", default="", help="更新原因（非空；空→NF-MA-005 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签（默认 local）")
    p.add_argument("--at", help="ISO8601 时间（可选）")

    p = leaf(masub, "list", "只读：扫 <root>/my-actions/actions/*.json 列出我的动作（id/name/version/param_count/step_count/write_step_count/digest/path）；坏/被改记录进 invalid 不静默跳过 → nf-my-action-list/1", my_action_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(masub, "show", "只读：按 name 或 --id 展示动作（可 --version 看历史版本），每步可见 op/label/why/是否写/所需能力/args/effective_args/摘要；给 --params JSON 或 --param k=v 预览有效参数与 unresolved；缺必填→all_valid=false + missing（不执行）→ nf-my-action-show/1", my_action_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("name", nargs="?", help="动作 name（与 --id 二选一）")
    p.add_argument("--id", help="动作 id（ma_<16hex>；与 name 二选一）")
    p.add_argument("--version", type=int, help="查看历史版本 v<N>（默认最新）")
    p.add_argument("--params", help="参数 JSON object（预览有效值/类型校验）")
    p.add_argument("--param", action="append", default=[], metavar="NAME=VALUE", help="单个参数（可多次；VALUE 先按 JSON 解析，失败当字符串；如 --param topic=hello --param limit=3）")

    p = leaf(masub, "run", "按序执行已保存动作：每步走同一 core op 分派层（同一参数化替换/错误码）；只读步骤直接执行；写步骤必须显式 --approve <step_id>（可多次/逗号分隔）+ NF_CAPABILITY_GRANT 会话 grant 允许该步 op 的能力桶 + 有效参数已显式 confirm=true/非空 reason（op 契约要求时）——缺任一则该步 blocked、不继续、不自动补 consent/confirm；失败定位 step id/op/code/message/fix + completed_steps/pending_steps/run_digest；成功/被挡/失败都落 <root>/my-actions/runs/<run_id>.json；blocked/failed 时 CLI exit 1 且 result 保留 nf-my-action-run/1", my_action_cmd.cmd_run)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("name", nargs="?", help="动作 name（与 --id 二选一）")
    p.add_argument("--id", help="动作 id（ma_<16hex>；与 name 二选一）")
    p.add_argument("--version", type=int, help="运行历史版本 v<N>（默认最新）")
    p.add_argument("--params", help="参数 JSON object")
    p.add_argument("--param", action="append", default=[], metavar="NAME=VALUE", help="单个参数（可多次；VALUE 先按 JSON 解析，失败当字符串）")
    p.add_argument("--approve", action="append", default=[], metavar="STEP_ID", help="显式批准执行该写步骤（可多次或逗号分隔；只针对写步骤，不会被自动添加或继承给其它步骤）")
    p.add_argument("--by", help="执行人/来源标签（默认 local）")
    p.add_argument("--at", help="ISO8601 时间（可选；进 run record/run_digest）")

    # ---------------------------------------------------------------- protection-lock (V6-61)
    pl = sub.add_parser("protection-lock", help="V6-61 锁定槽位/保护对象（nf-protection-lock/1）：create/list/show/digest/release/check-change；锁定 root 内 path 整文件 / field JSON Pointer 值 / block 行区间 / slot 集合项，记录 digest/原因/具名人类锁定人；active 锁在 candidate accept / ai-action apply / projection reproject 等写入前由公共 guard 拦截 → 阻塞零写并给锁 id/原因/路径/fix；release 具名+原因、保留释放历史；tamper/stale fail-closed")
    _add_json_flag(pl)
    pl.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（<root>/protection-locks/ 所在；缺省 cwd）")
    plsub = pl.add_subparsers(dest="protection_lock_cmd", required=True, parser_class=NfParser)

    def _pl_target_args(pp):
        pp.add_argument("--kind", required=True, choices=["path", "field", "block", "slot"], help="保护对象类型：path=整文件；field=JSON Pointer 值；block=1-based 闭区间行；slot=JSON 集合数组里 id 相等的项")
        pp.add_argument("--path", required=True, help="root 内相对 POSIX 路径（如 result.md 或 projections/g.json）")
        pp.add_argument("--pointer", help="kind=field 必填：JSON Pointer（/ 开头，如 /slots/0/text）")
        pp.add_argument("--line-start", dest="line_start", type=int, help="kind=block 必填：起始行（1-based）")
        pp.add_argument("--line-end", dest="line_end", type=int, help="kind=block 必填：结束行（含）")
        pp.add_argument("--collection", choices=["slots", "placements", "blocks", "sections"], help="kind=slot 必填：集合字段名（数组项以 id 标识）")
        pp.add_argument("--selector-id", dest="selector_id", help="kind=slot 必填：集合项的 id（如 SLT-01 或 pl_long_body）")

    p = leaf(plsub, "create", "写 op（--confirm --reason --by）：创建 active 保护锁；省略 --digest 时先只读复算当前受保护区域 digest；校验 digest=当下内容、reason 非空、locked_by 为具名人类；同目标已有 active 锁→NF-PLC-003（同参数幂等 already），digest 不符→NF-PLC-004，缺 confirm/reason/by→NF-PLC-009/007/008 均零写；写 <root>/protection-locks/pl_<16hex>.json → nf-protection-lock-operation/1", protection_lock_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    _pl_target_args(p)
    p.add_argument("--digest", help="当前受保护内容的 sha256（64hex）；省略则先只读调 protection-lock-digest 取当前摘要")
    p.add_argument("--by", help="具名人类锁定人 id（必填；如 human:alice）")
    p.add_argument("--by-name", dest="by_name", help="锁定人显示名（可选；缺省同 --by）")
    p.add_argument("--role", help="锁定人角色（可选）")
    p.add_argument("--reason", default="", help="锁定原因（必填非空；空→NF-PLC-007 exit 3 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-PLC-009 exit 3 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选；进 locked_at 与锁 id）")

    p = leaf(plsub, "list", "只读：扫 <root>/protection-locks/*.json 逐条复核并列出锁（含 released 释放历史）；可按 --status/--kind/--path 过滤；坏/被改记录进 invalid 不静默跳过；每项带 stale/current_digest → nf-protection-lock-list/1", protection_lock_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--status", choices=["active", "released"], help="只列该 status")
    p.add_argument("--kind", choices=["path", "field", "block", "slot"], help="只列该 target.kind")
    p.add_argument("--path", help="只列 target.path 等于该 root 相对路径的锁")

    p = leaf(plsub, "show", "只读：按 id 展示保护锁记录与当下复核（stale/current_digest）；记录被改/坏/文件名不符/lock_digest 或 id 复算不符 → NF-PLC-005 fail-closed；→ nf-protection-lock-show/1", protection_lock_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="保护锁 id（pl_<16hex>）")

    p = leaf(plsub, "digest", "只读：按 target 复算当前受保护区域摘要（与 create --digest 同算法：path=整文件字节 sha256；field=JSON Pointer 值 canonical；block=行区间文本；slot=集合项 canonical）→ nf-protection-lock-digest/1", protection_lock_cmd.cmd_digest)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    _pl_target_args(p)

    p = leaf(plsub, "release", "写 op（--confirm --reason --by）：具名人类+原因释放保护锁；记录不删除（status=released + released_by/at/release_reason + previous_lock_digests 保留原封存链）；同释放人同原因重放 already=true；他人/其它原因→NF-PL-012 不覆盖历史；→ nf-protection-lock-operation/1", protection_lock_cmd.cmd_release)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="保护锁 id（pl_<16hex>）")
    p.add_argument("--by", help="具名人类释放人 id（必填；如 human:alice）")
    p.add_argument("--by-name", dest="by_name", help="释放人显示名（可选；缺省同 --by）")
    p.add_argument("--role", help="释放人角色（可选）")
    p.add_argument("--reason", default="", help="释放原因（必填非空；空→NF-PLC-007 exit 3 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-PLC-009 exit 3 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选；进 released_at）")

    p = leaf(plsub, "check-change", "只读公共 guard：before/after 字节比对全部 active 锁；path 整文件 digest 变→block；field JSON Pointer 值变→block（无关字段变允许）；block 行 span 内容变→block；slot 集合项变→block；命中→NF-PL-030（锁 stale 且拟改→NF-PL-020；目标不可复算→NF-PL-021）并给锁 id/原因/路径/fix；锁外已 stale 但本次不触碰→warnings 且 allow；→ nf-protection-guard/1", protection_lock_cmd.cmd_check_change)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", help="changes JSON 文件路径（- 表示 stdin）：{changes:[{path,before,after}]} 或 {path,before,after}")
    p.add_argument("--path", help="单条变更路径（配 --before-file/--after-file）")
    p.add_argument("--before-file", dest="before_file", help="变更前 UTF-8 文本文件")
    p.add_argument("--after-file", dest="after_file", help="变更后 UTF-8 文本文件")


    # ---------------------------------------------------------------- production-template (V7-01)
    ptp = sub.add_parser("production-template", help="V7-01 生产模板（nf-production-template/1）：把跑通的生产单另存为可复用模板（只捕获 recipe/goal/fixed_params/targets/gates/槽位规格；不含源 inputs 原文/uri、runs、history、产物）；版本只增、锁版不可静默改、tamper 摘要 fail；instantiate 只填新 inputs/params 生成全新 order draft，缺必填/未知/类型错零写。纯 Python CLI，未接 Rust op/MCP")
    _add_json_flag(ptp)
    ptp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、production-templates/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    ptsub = ptp.add_subparsers(dest="production_template_cmd", required=True, parser_class=NfParser)
    p = leaf(ptsub, "save", "写（--confirm）：从跑通的源生产单（released/closed 且最新记录 run completed 且 order_ref 对齐当前 revision）按白名单捕获 v1 draft 模板 + template_digest；源 inputs uri/digest、runs、history、产物绝不入模板 → nf-production-template/1", production_template_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--from-order", dest="from_order", required=True, help="源生产单 id（po_...）")
    p.add_argument("--name", required=True, help="模板名（非空）")
    p.add_argument("--id", dest="template_id", help="模板 id（pt_...；省略自动生成 pt_<16hex>）")
    p.add_argument("--by", help="操作人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-PTM-006 exit 3 零写）")
    p = leaf(ptsub, "update", "写（--confirm）：草稿→新版本 v(N+1) 保留旧版；锁版拒绝（NF-PTM-007），改版用 --new-version 生成新草稿版本；--patch-file 只允许 name/goal/fixed_params/slots/targets/gates；--if-match-version 冲突→NF-PTM-009 零写", production_template_cmd.cmd_update)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="template_id", required=True, help="模板 id")
    p.add_argument("--name", help="新 name")
    p.add_argument("--goal", help="新 goal")
    p.add_argument("--patch-file", dest="patch_file", help="JSON object 补丁文件（仅 name/goal/fixed_params/slots/targets/gates）")
    p.add_argument("--new-version", dest="new_version", action="store_true", help="锁版不可原地改；显式生成新草稿版本（旧锁版保留）")
    p.add_argument("--by", help="操作人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--if-match-version", dest="expected_version", type=int, help="仅当最新版等于该整数才更新（冲突 NF-PTM-009）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-PTM-006 零写）")
    p = leaf(ptsub, "list", "只读：列出模板最新版（id/name/version/status/digest/slot_count/versions）；可按 --status draft|locked、--name 过滤；坏/被改版本记 invalid 不静默跳过", production_template_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--status", choices=["draft", "locked"], help="按最新版 status 过滤")
    p.add_argument("--name", help="按 name 子串（大小写不敏感）过滤")
    p = leaf(ptsub, "show", "只读：显示模板（默认最新版，或 --version N）：有效 status/locked 字段、versions、lock/unlock 回执、digest 复算；内容被改/摘要不符→NF-PTM-008 fail-closed", production_template_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="template_id", required=True, help="模板 id")
    p.add_argument("--version", type=int, help="版本号（省略=最新版）")
    p = leaf(ptsub, "lock", "写（--confirm --by）：锁定最新版（写独立 locks/vN.json 回执带 lock_digest；版本文件不改）；已锁同参幂等 already；非最新版/已解锁再锁→NF-PTM-014；缺 confirm/by→NF-PTM-006 零写", production_template_cmd.cmd_lock)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="template_id", required=True, help="模板 id")
    p.add_argument("--version", type=int, help="要锁定的版本（只允许最新版；省略=最新版）")
    p.add_argument("--by", help="具名锁定人（必填；如 human:alice）")
    p.add_argument("--reason", default="", help="锁定原因（可选）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--if-match-version", dest="expected_version", type=int, help="仅当最新版等于该整数才锁（冲突 NF-PTM-009）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-PTM-006 零写）")
    p = leaf(ptsub, "unlock", "写（--confirm --by --reason）：显式解锁最新已锁版（写 independent unlocks/vN.json 留痕含 previous lock_digest；版本文件不改）；未锁→NF-PTM-014；缺 confirm/by/reason→NF-PTM-006 零写", production_template_cmd.cmd_unlock)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="template_id", required=True, help="模板 id")
    p.add_argument("--version", type=int, help="要解锁的版本（只允许最新版；省略=最新版）")
    p.add_argument("--by", help="具名解锁人（必填）")
    p.add_argument("--reason", default="", help="解锁原因（必填非空）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--if-match-version", dest="expected_version", type=int, help="仅当最新版等于该整数才解锁（冲突 NF-PTM-009）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-PTM-006 零写）")
    p = leaf(ptsub, "instantiate", "写（--confirm）：用模板 id+version + 新 --inputs {slot:非空字符串} + 可选 --params 生成全新 order draft（新 id/state=draft；recipe/fixed_params/goal/targets/gates 继承；tags/history 带 source_template ref/version/digest）；缺必填→NF-PTM-010 列 slot/path/fix、未知→011、类型错→012、覆盖固定参数→013，全部零写不生成 order 文件；新单过原有 order-check", production_template_cmd.cmd_instantiate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="template_id", required=True, help="模板 id")
    p.add_argument("--version", type=int, help="模板版本（省略=最新版）")
    p.add_argument("--inputs", help="新输入 JSON：内联、@文件 或 .json 路径（{slot: 非空字符串}）")
    p.add_argument("--params", help="补充参数 JSON object（不能覆盖 fixed_params；省略={})；内联/@文件/路径")
    p.add_argument("--title", help="新 order 标题（缺省=模板 name）")
    p.add_argument("--order-id", dest="order_id", help="新 order id（po_...；缺省自动生成）")
    p.add_argument("--by", help="建单人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入新 order（缺→NF-PTM-006 零写）")


    # ---------------------------------------------------------------- production-series (V7-02)
    psp = sub.add_parser("production-series", help="V7-02 生产系列/生产链（nf-production-series/1）：命名系列保存一棵 order 关系树（root/parent/seq/version/label，append-only）；create 从 root order 建系列；next --from <order> --overrides 继承 inputs/recipe/parameters/goal(intent)/targets/gates/title/tags 并整字段覆盖，生成全新 draft order（新 id/revision=1/runs=[]，父单永不改）；tree/ancestors 追前序与分支；diff 字段级 old/new + 继承/覆盖说明；tamper 摘要 fail-closed。纯 Python CLI，未接 Rust op/MCP")
    _add_json_flag(psp)
    psp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、production-series/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    pssub = psp.add_subparsers(dest="production_series_cmd", required=True, parser_class=NfParser)
    p = leaf(pssub, "create", "写（--confirm）：从已有订单建命名系列（root 节点 seq=1/version=1/label=第1期，series_digest）；订单不存在/不合格/已在别的系列/系列 id 已存在均零写拒绝", production_series_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--from-order", dest="from_order", required=True, help="作为系列根的生产单 id（po_...）")
    p.add_argument("--name", required=True, help="系列名（非空，<=200 字符）")
    p.add_argument("--id", dest="series_id", help="系列 id（ps_...；省略自动生成 ps_<16hex>）")
    p.add_argument("--by", help="操作人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-PSR-006 exit 3 零写）")
    p = leaf(pssub, "next", "写（--confirm）：从系列内任一订单续作 —— 未指定字段逐值继承父单（inputs/recipe/parameters/intent/targets/gates/title/tags），--overrides 整字段替换（goal→intent、params→parameters）；生成全新 order draft（新 id/revision=1/runs=[]），追加节点并记录 inherits_from+delta_summary；父单字节/digest 不变；未知键/类型错/order-check 失败零写", production_series_cmd.cmd_next)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--from", dest="from_order", required=True, help="继承源订单 id（系列内任一节点，允许分支）")
    p.add_argument("--overrides", help="差异覆盖 JSON object：内联、@文件、-（stdin）或 .json 路径；键 inputs/recipe/parameters(params)/goal(intent)/targets/gates/title/tags，值为整字段新值")
    p.add_argument("--order-id", dest="order_id", help="新 order id（po_...；省略自动生成）")
    p.add_argument("--label", help="新节点标签（缺省 第N期）")
    p.add_argument("--by", help="操作人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-PSR-006 exit 3 零写）")
    p = leaf(pssub, "list", "只读：列出系列（id/name/root/node_count/head/series_digest；--name 子串）；坏/被改系列列入 invalid 不静默跳过", production_series_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--name", help="按系列名子串过滤（大小写不敏感）")
    p = leaf(pssub, "show", "只读：显示系列（传 ps_... 或 po_... 任一成员订单）—— 全部节点/delta_summary/继承源/实时 order 摘要/摘要复算；digest 不符→NF-PSR-003 fail-closed", production_series_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="ps_...|po_...", help="系列 id 或系列内任一订单 id")
    p = leaf(pssub, "tree", "只读：展示系列树/边（传 ps_... 或 po_...）：节点 label/seq/version/depth/path/children + edges + branches（同一父多个子）+ leaves + tree_digest；结构坏/环/孤儿/引用订单缺失 fail-closed", production_series_cmd.cmd_tree)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="ps_...|po_...", help="系列 id 或系列内任一订单 id")
    p = leaf(pssub, "ancestors", "只读：按序（root → … → 自身）返回该订单的前序链 chain/chain_ids，并给 ancestors（不含自身）、depth、series_id；未知/不在系列→NF-PSR-002", production_series_cmd.cmd_ancestors)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="系列内订单 id")
    p = leaf(pssub, "diff", "只读：同一系列内任意两单的结构化字段差异（旧单在前）—— 逐路径 old/new（inputs/recipe/parameters/intent(goal)/targets/gates/title/tags），相同→changes=[]；field_status+lineage 说明继承 vs 覆盖；diff_digest 去掉自身后 canonical sha256 可复算；跨系列→NF-PSR-011", production_series_cmd.cmd_diff)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("old_order", metavar="po_old", help="旧单（diff 基准）")
    p.add_argument("new_order", metavar="po_new", help="新单（对比对象）")


    # ---------------------------------------------------------------- order-batch (V7-03)
    obp = sub.add_parser("order-batch", help="V7-03 数据驱动批量生产单（nf-order-batch/1）：CSV/JSON 表一行数据→一单；table_schema+mapping 映射到 V7-01 production-template slot；plan 只读预检；run 逐行隔离实例化独立 order（失败行记 error/零订单，其余继续，状态持久化）；retry --row N 只重试失败行（新 attempt，其他行不变）；show/list/export 汇总与 row→order_id/order_path/order_digest 回链；batch_digest/template/source 摘要 tamper fail-closed。纯 Python CLI，未接 Rust op/MCP")
    _add_json_flag(obp)
    obp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、production-templates/、order-batches/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    obsub = obp.add_subparsers(dest="order_batch_cmd", required=True, parser_class=NfParser)
    p = leaf(obsub, "plan", "只读：解析真实 CSV/JSON 源表 + table_schema + mapping + templates slots，逐行校验类型/必填/key 唯一并返回 plan 报告（含每行 inputs/valid/issues）；不写任何文件/订单；有 invalid 行→NF-OBD-015 exit 1 且 result 为完整报告；坏表头/坏 CSV/坏 JSON/坏 schema/mapping→NF-OBD-002/003/004 带位置", order_batch_cmd.cmd_plan)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--template", dest="template_id", required=True, help="V7-01 生产模板 id（pt_...）")
    p.add_argument("--version", type=int, help="模板版本（省略=最新版）")
    p.add_argument("--source", required=True, help="CSV/JSON 源表路径（.csv/.json；否则 --format）")
    p.add_argument("--format", choices=["csv", "json"], help="源表格式（省略按扩展名）")
    p.add_argument("--mapping", required=True, help="column→slot 映射 JSON 数组 [{column,slot},...]：内联、@文件 或 .json 路径")
    p.add_argument("--schema", help="table_schema JSON {fields:[{name,type(string|integer|number|boolean),required}]}：内联、@文件 或 .json 路径（省略=全列 string 非必填）")
    p.add_argument("--key-column", dest="key_column", help="可选唯一键列（--row 仍用 1-based 数据行号）；重复/空 key→NF-OBD-012")
    p.add_argument("--params", help="每行统一补充 params JSON object（不能覆盖模板 fixed_params；不可 canonical→NF-OBD-014）：内联、@文件 或 .json 路径")
    p = leaf(obsub, "run", "写（--confirm）：逐行用真实 V7-01 instantiate 建独立 order draft；任一行缺必填/类型错/instantiate 失败只记该行 error(code/path) 且零订单，其余行继续；每行处理完原子写批次状态；summary/exit：全部成功 exit 0；有 failed 行→NF-OBD-015 exit 1 且 result 含已持久化 batch/summary；缺 confirm→NF-OBD-006 零写；batch id 已存在→NF-OBD-008 零写", order_batch_cmd.cmd_run)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--template", dest="template_id", required=True, help="V7-01 生产模板 id（pt_...）")
    p.add_argument("--version", type=int, help="模板版本（省略=最新版）")
    p.add_argument("--source", required=True, help="CSV/JSON 源表路径")
    p.add_argument("--format", choices=["csv", "json"], help="源表格式（省略按扩展名）")
    p.add_argument("--mapping", required=True, help="column→slot 映射 JSON 数组：内联、@文件 或 .json 路径")
    p.add_argument("--schema", help="table_schema JSON：内联、@文件 或 .json 路径（省略=全列 string 非必填）")
    p.add_argument("--key-column", dest="key_column", help="可选唯一键列（重复/空 key→NF-OBD-012）")
    p.add_argument("--params", help="每行统一补充 params JSON object（内联/@文件/路径）")
    p.add_argument("--id", dest="batch_id", help="批次 id（ob_...；省略自动生成 ob_<16hex>）")
    p.add_argument("--by", help="建批/建单人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-OBD-006 exit 3 零写）")
    p = leaf(obsub, "show", "只读：显示批次 rows/summary/history + batch_digest 复算；校验模板/源表摘要仍与记录一致（缺/被改→NF-OBD-007 exit 3）；orders[] 给每行 order_id/order_path/order_digest 及实时 exists/current_digest/digest_matches 回链", order_batch_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="batch_id", required=True, help="批次 id（ob_...）")
    p = leaf(obsub, "list", "只读：列出所有批次（id/template/source/summary/created_at/batch_digest/path）；坏/被改批次进 invalid[]{file,error{code,message,fix}} 不静默跳过；list_digest 确定性", order_batch_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(obsub, "retry", "写（--confirm --row N）：只重试第 N 行（1-based 数据行号，status 必须 failed，否则 NF-OBD-010；越界→NF-OBD-009）；读原源表或 --source <修正表>，新源表只允许目标行变化（其他行 row_digest/columns/行数变动→NF-OBD-013 零写）；新 attempt 递增、其他行状态/订单/order_digest 不变；成功写新 order 并更新该行回链；仍失败→NF-OBD-015 exit 1 且 attempts 已持久化", order_batch_cmd.cmd_retry)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="batch_id", required=True, help="批次 id（ob_...）")
    p.add_argument("--row", type=int, required=True, help="要重试的失败行（1-based 数据行号，见 batch show rows[].row）")
    p.add_argument("--source", help="修正后的 CSV/JSON 源表（省略=原 source.path；只允许 --row 行变化）")
    p.add_argument("--by", help="操作人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-OBD-006 exit 3 零写）")
    p = leaf(obsub, "export", "写（--confirm）：把批次汇总导出为 JSON（nf-order-batch-export/1 含 rows/summary/export_digest）或 CSV（row,key,status,attempts,order_id,order_path,order_digest,error_code/path/message,...）；--status 过滤行；返回文件路径/file_digest/export_digest；模板/源表/批次被改→NF-OBD-007 零写；--out 撞源表/模板/批次/订单目录→NF-OBD-008 零写", order_batch_cmd.cmd_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", dest="batch_id", required=True, help="批次 id（ob_...）")
    p.add_argument("--format", required=True, choices=["json", "csv"], help="导出格式")
    p.add_argument("--out", required=True, help="导出文件路径（独立文件；不得覆盖源表/模板/批次/订单）")
    p.add_argument("--status", choices=["all", "succeeded", "failed", "queued"], help="只导出行状态过滤（省略=all）")
    p.add_argument("--by", help="导出人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认写导出文件（缺→NF-OBD-006 exit 3 零写）")

    # ---------------------------------------------------------------- order-branch (V7-04)
    obp = sub.add_parser("order-branch", help="V7-04 生产单分支 what-if（nf-order-branch/1 + nf-order-branchset/1）：从主线 order 复制可复用字段并整字段套 --overrides 生成全新独立 draft order（主线/父单字节与 digest 永不变）；同一主线可并行多条支线；diff 字段级 old/new；adopt 显式 --confirm --reason --by 把选中支线标 adopted 并把 main/current_main 指针移到支线（旧主线文件保留，前任支线 superseded，adoptions[] 只追加）；discard 只标支线、主线指针不动；show/list/tree/lineage 查来源/采纳/丢弃；摘要 tamper fail-closed。纯 Python CLI，未接 Rust op/MCP")
    _add_json_flag(obp)
    obp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、order-branches/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    obsub = obp.add_subparsers(dest="order_branch_cmd", required=True, parser_class=NfParser)
    p = leaf(obsub, "create", "写（--confirm）：从主线订单派生 what-if 支线 —— 复制可复用字段（title/intent/inputs/recipe/parameters/targets/gates/tags）并整字段套 --overrides（goal→intent、params→parameters），生成全新独立 draft order（新 po_ id/revision=1/runs=[]）；父单/主线字节与 digest 不变；可并存多条支线；--from 必须是主线订单（当前/初始/历史主线）；未知主线/非法 override/非法 id/已存在全部零写", order_branch_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--from", dest="from_order", required=True, help="主线订单 id（po_...；当前/初始/曾被采纳的历史主线）")
    p.add_argument("--overrides", help="整字段替换 JSON object：内联、@文件、-（stdin）或 .json 路径；键 inputs/recipe/parameters(params)/goal(intent)/targets/gates/title/tags")
    p.add_argument("--order-id", dest="order_id", help="新支线订单 id（po_...；省略自动生成 po_<UTC>-<6hex>）")
    p.add_argument("--id", dest="branch_id", help="支线 id（obr_...；省略自动生成 obr_<16hex>）")
    p.add_argument("--by", help="建支线人（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-OBR-006 exit 3 零写）")
    p = leaf(obsub, "list", "只读：列出支线摘要（id/main/parent/branch_order/state/index/adopted/discarded/branch_digest）+ main_pointers（current_main_order_id/current_main_branch_id/adoptions_count）；可按 --main、--state 过滤；坏/被改支线与台账进 invalid[] 不静默跳过；list_digest 确定性", order_branch_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--main", help="按主线根订单 id（po_...）过滤")
    p.add_argument("--state", choices=["active", "adopted", "discarded", "superseded"], help="按支线状态过滤")
    p = leaf(obsub, "show", "只读：显示支线记录（nf-order-branch-show/1）—— 来源 parent/base_digest/base_revision/branch_order_digest、overrides/delta、state、采纳/丢弃字段、当前主线指针、实时 branch_order/base 摘要；branch_digest/台账/交叉校验不符→NF-OBR-003/011 fail-closed", order_branch_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("branch_id", metavar="obr_...", help="支线 id")
    p = leaf(obsub, "diff", "只读：字段级结构化 diff —— diff <obr_A> 默认对比该主线集当前 current_main；diff <obr_A> <obr_B|po_X> 或 diff <po_X> <po_Y> 显式左右；逐路径 changes[]{path,field,kind(changed|added|removed),old,new}（inputs/recipe/parameters/intent(goal)/targets/gates/title/tags）；digests + diff_digest 可复算", order_branch_cmd.cmd_diff)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("left", metavar="obr_...|po_...", help="左侧引用（diff 基准）")
    p.add_argument("right", metavar="obr_...|po_...", nargs="?", help="右侧引用（省略且左侧为 obr_ 时=该主线集当前 current_main）")
    p = leaf(obsub, "adopt", "写（--confirm --reason 非空 --by 具名）：把 active/superseded 支线标 adopted 并把台账 current_main_order_id/current_main_branch_id 指向它；旧 main 与支线订单文件保留不改；前任 adopted 支线→superseded（保留其 adoption 记录）；adoptions[] 只追加带 adoption_digest 的采纳记录；重复采纳当前主线→action=already 幂等；discarded→NF-OBR-009；缺 confirm/reason/by→NF-OBR-006 零写", order_branch_cmd.cmd_adopt)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("branch_id", metavar="obr_...", help="要采纳的支线 id")
    p.add_argument("--reason", default="", help="采纳原因（必填非空；空→NF-OBR-006 exit 3 零写）")
    p.add_argument("--by", help="具名采纳人（必填；如 human:alice；缺→NF-OBR-006 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认采纳（缺→NF-OBR-006 exit 3 零写）")
    p = leaf(obsub, "discard", "写（--confirm --reason 非空 --by 具名）：只把 active 支线标 discarded 并记录 discarded_at/by/reason；主线指针、台账、主线订单、其它支线全部不变；已 discarded 重复→action=already 幂等；adopted/superseded 主线支线不可丢弃→NF-OBR-009；缺 confirm/reason/by→NF-OBR-006 零写", order_branch_cmd.cmd_discard)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("branch_id", metavar="obr_...", help="要丢弃的支线 id")
    p.add_argument("--reason", default="", help="丢弃原因（必填非空；空→NF-OBR-006 exit 3 零写）")
    p.add_argument("--by", help="具名操作人（必填；缺→NF-OBR-006 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认丢弃（缺→NF-OBR-006 exit 3 零写）")
    p = leaf(obsub, "tree", "只读：主线分支树（nf-order-branch-tree/1）—— 每条主线集给 initial_main→…→current_main 的 mainline（来自 adoptions 追加链）、mainline_edges、branches[]（来源/state/index/采纳/丢弃/摘要）、edges[]、order_ids、tree_digest；引用可省（全部）或 po_.../obr_...；环/断链/交叉不一致 fail-closed", order_branch_cmd.cmd_tree)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="po_...|obr_...", nargs="?", help="主线订单/支线 id（省略=全部主线集）")
    p = leaf(obsub, "lineage", "只读：血缘/审计（nf-order-branch-lineage/1）—— 传 obr_... 或 po_...：mainline 采纳链、branches[]（来源 parent/base_digest/base_revision/branch_order_digest、采纳/丢弃/被替代与摘要）、events[]（created/adopted/superseded/discarded 按时间）、orders[] 实时状态/digest、branchset、verified、lineage_digest；tamper/断裂 fail-closed", order_branch_cmd.cmd_lineage)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="obr_...|po_...", help="支线 id 或主线/支线/历史订单 id")

    # ---------------------------------------------------------------- watch (V7-05)
    wp = sub.add_parser("watch", help="V7-05 触发式重跑（nf-watch/1 + nf-watch-event/1 + nf-watch-pending/1）：声明看哪些 source（input_file|template|dataset|order_param）与动作 mark_pending|auto_rerun；add 记真实 baseline digest；scan 对比真实当前 digest：无变化无事件，有变化按真实订单 inputs uri / template tags+history / dataset uri 解析相关单，每个变化 source 写一条事件（old/new digest + triggered[] 含 reason/action/new_order_id）；mark_pending 只写事件+pending 标记绝不改订单；auto_rerun 只给 draft 派生全新 draft 子单（父单字节永不变），released/closed/archived/带 release_digest 单一律只 pending 不覆盖；pause/resume 持久状态（paused scan skipped 不写事件 baseline 不变）；tamper watch/event/pending fail-closed。纯 Python CLI，未接 Rust op/MCP；2026-12-20 第三批补 edit/delete（edit 可改 name/action/watches 并记 activity=edited；delete 归档到 watches/archive/ 并移除活动规则，事件/pending/订单不动）")
    _add_json_flag(wp)
    wp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、watches/、watch-events/、watch-pending/、production-templates/、datasets/、dataset-slots/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    wps = wp.add_subparsers(dest="watch_cmd", required=True, parser_class=NfParser)
    p = leaf(wps, "add", "写（--confirm）：新建 watch 规则并立即读取每个 source 的真实当前 digest 作为 baseline。--watch KIND:VALUE 可重复（input_file:<数据根内相对路径>、template:<pt_...>、dataset:<ds_<16hex>|slot:<槽位>|槽位名>、order_param:<po_...>）；也可 --watches <JSON数组|@file|->（对象 {kind,path/ref} 或 \"kind:value\" 字符串）。--action mark_pending（默认）|auto_rerun [--id wt_...] [--by] [--at] --confirm；缺 confirm→NF-WCH-006 零写；source 缺失→005 零写", watch_cmd.cmd_add)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--name", required=True, help="规则可读名称（非空）")
    p.add_argument("--action", choices=["mark_pending", "auto_rerun"], default="mark_pending", help="mark_pending（默认，只写事件+pending 标记不改单）|auto_rerun（draft 派生新 draft 子单；已交付/冻结/非 draft 只 pending）")
    p.add_argument("--watch", action="append", default=[], metavar="KIND:VALUE", help="受 watch 的 source 规格，可重复：input_file:inputs/brief.md / template:pt_x / dataset:slot:sales / dataset:ds_<16hex> / order_param:po_x")
    p.add_argument("--watches", help="JSON 数组（每项 object {kind,path/ref} 或字符串 \"kind:value\"）；也支持 @文件、-（stdin）或存在的 .json 路径")
    p.add_argument("--id", dest="id", help="watch id（wt_...；省略自动生成 wt_<16hex>）")
    p.add_argument("--by", help="创建者（默认 user）")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-WCH-006 exit 3 零写）")
    p = leaf(wps, "list", "只读：列 <root>/watches/*.json 规则摘要（id/name/action/paused/watch_count/sources/created/updated/created_by/last_scanned_at/scan_count/watch_digest）；坏/被改规则进 invalid[] 不静默跳过；list_digest 确定性", watch_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(wps, "show", "只读：显示 watch 规则（nf-watch-show/1）— 完整规则、sources 与 baseline digest、paused/activity、事件摘要与 pending 标记；watch_digest 不符→NF-WCH-003 fail-closed", watch_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("watch_id", metavar="wt_...", help="watch id")
    p = leaf(wps, "pause", "写（--confirm --reason 非空 --by 具名）：暂停 watch（paused=true + paused_at/by/pause_reason + activity 追加 paused）并重算 watch_digest；paused 时 scan 返回 skipped，不写事件/pending/子单，baseline 不变。缺 confirm/reason/by→NF-WCH-006 exit 3 零写；已 paused 重复→action=already 幂等无改写", watch_cmd.cmd_pause)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("watch_id", metavar="wt_...", help="要暂停的 watch id")
    p.add_argument("--reason", default="", help="暂停原因（必须非空；缺失→NF-WCH-006 零写）")
    p.add_argument("--by", help="具名操作者（必须非空，如 human:alice；缺失→NF-WCH-006 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认（缺失→NF-WCH-006 exit 3 零写）")
    p = leaf(wps, "resume", "写（--confirm --reason 非空 --by 具名）：恢复 watch（paused=false，清 paused_* 字段，activity 追加 resumed）并重算 watch_digest；暂停期间 baseline 未变，resume 后下次 scan 会检测到暂停期间的变化并触发。缺 confirm/reason/by→NF-WCH-006 零写；未 paused 重复→action=already 幂等无改写", watch_cmd.cmd_resume)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("watch_id", metavar="wt_...", help="要恢复的 watch id")
    p.add_argument("--reason", default="", help="恢复原因（必须非空；缺失→NF-WCH-006 零写）")
    p.add_argument("--by", help="具名操作者（必须非空；缺失→NF-WCH-006 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认（缺失→NF-WCH-006 exit 3 零写）")
    p = leaf(wps, "scan", "写（--confirm）：真实读取每个受 watch source 的当前 digest 对比 baseline；无变化→events=[]；有变化→每个 source 一条 nf-watch-event/1（old/new digest/states + triggered[] 相关单）；相关单由真实 order inputs[].uri(file/dataset)、tags/history 的 production-template 引用、order_param 解析，不写无关单；mark_pending 只写事件+pending 标记不改订单；auto_rerun 仅 draft 派生全新 draft 子单，released/closed/archived/release_digest 单只 pending 并给 protected_reason，原单字节永不变；baseline 仅在全部写入成功后更新；paused→skipped 零写；缺 confirm→NF-WCH-006 零写", watch_cmd.cmd_scan)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("watch_id", metavar="wt_...", help="watch id")
    p.add_argument("--by", help="本次 scan 操作者（事件/子单 history 的 actor，默认 user）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认（会写事件/pending/子单并更新 baseline；缺失→NF-WCH-006 exit 3 零写）")
    p = leaf(wps, "events", "只读：列 watch-events（nf-watch-event-list/1），可按 --watch wt_... / --order po_...（匹配 triggered[].order_id 或 new_order_id）/ --source 子串 / --kind input_file|template|dataset|order_param 过滤；坏/被改事件进 invalid[] 不静默跳过；list_digest 确定性", watch_cmd.cmd_events)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--watch", help="按 watch id（wt_...）过滤")
    p.add_argument("--order", help="按相关订单 id（po_...）过滤（父单或 new_order_id）")
    p.add_argument("--source", help="按 source 子串过滤（如 brief.md / template:pt_x / dataset:slot:sales）")
    p.add_argument("--kind", choices=["input_file", "template", "dataset", "order_param"], help="按 source_kind 过滤")
    p = leaf(wps, "event-show", "只读：显示一条事件（nf-watch-event-show/1）— 完整 nf-watch-event/1、event_digest 复算、所引用订单实时状态/digest、watch 当前 paused 摘要、该事件的 pending 标记；event_digest 不符→NF-WCH-003 fail-closed，不存在→002", watch_cmd.cmd_event_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("event_id", metavar="we_...", help="事件 id")
    p = leaf(wps, "pending", "只读：列 watch-pending 标记（nf-watch-pending-list/1），可按 --order po_... 过滤；每单 append-only entries（watch_id/event_id/source/reason/action/at/by/old_digest/new_digest/protected_reason），pending_digest tamper→invalid[] NF-WCH-010", watch_cmd.cmd_pending)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order", help="按订单 id（po_...）过滤")

    p = leaf(wps, "edit", "写（须 --confirm --reason 非空 --by 具名）：edit <wt_...> [--name NAME] [--action mark_pending|auto_rerun] [--watch KIND:VALUE ...] [--watches JSON|@file|-] [--by NAME] [--reason TEXT] [--at ISO8601] → 读取并校验现有 watch（缺失 NF-WCH-002、tamper NF-WCH-003）；至少给一项变更；--name/action 改字段；给 --watch/--watches 时重新规范化并读取每个新 source 当前真实 digest 作为新 baseline（source 缺失→NF-WCH-005 零写；不重扫事件/订单）；无法解析/空/未知 action→NF-WCH-007；缺 confirm/by/reason→NF-WCH-006 零写；无实际变化→action=already 零写；成功则 updated_at=at、activity 追加 {action:edited,at,by,reason}、重算 watch_digest，单文件 canonical 原子写，事件/pending/订单不动 → nf-watch-edit/1 {schema,action:edited|already,watch_id,changed_fields[],written,idempotent,watch,watch_digest,recomputed_digest,path}", watch_admin_cmd.cmd_edit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("watch_id", metavar="wt_...", help="要编辑的 watch id")
    p.add_argument("--name", default=None, metavar="NAME", help="可选：新名称（非空）")
    p.add_argument("--action", default=None, metavar="ACTION", help="可选：新动作 mark_pending|auto_rerun")
    p.add_argument("--watch", action="append", default=None, metavar="KIND:VALUE", help="可选（可重复）：替换全部受 watch source（与 --watches 二选一）")
    p.add_argument("--watches", default=None, help="可选：替换全部受 watch source 的 JSON 数组（@文件/-/路径）")
    p.add_argument("--by", default="", metavar="NAME", help="必须：具名操作者（非空）")
    p.add_argument("--reason", default="", metavar="TEXT", help="必须：非空原因（写入 activity）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：更新时间（确定性测试用）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-WCH-006 零写）")

    p = leaf(wps, "delete", "写（须 --confirm --reason 非空 --by 具名）：delete <wt_...> → 校验现有 watch；把规则原样归档到 watches/archive/<id>.<watch_digest前8位>.json（已存在须内容相同否则 NF-WCH-004）并移除活动 watches/<id>.json；事件 watch-events/、pending watch-pending/、订单文件全部不动；缺 confirm/by/reason→NF-WCH-006 零写，缺失 watch→NF-WCH-002；返回 nf-watch-delete/1 {schema,action:deleted,watch_id,watch_digest,archived_path,path,deleted_at,by,reason}", watch_admin_cmd.cmd_delete)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("watch_id", metavar="wt_...", help="要删除的 watch id")
    p.add_argument("--by", default="", metavar="NAME", help="必须：具名操作者（非空）")
    p.add_argument("--reason", default="", metavar="TEXT", help="必须：非空删除原因")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：删除时间（确定性测试用）")
    p.add_argument("--confirm", action="store_true", help="显式确认归档并删除活动规则（缺→NF-WCH-006 零写）")

    # ---------------------------------------------------------------- order-merge (V7-06)
    omp = sub.add_parser("order-merge", help="V7-06 生产单合并（nf-order-merge-plan/1 + nf-order-merge-receipt/1）：plan 只读字段级 diff/冲突明示（两路或 --base/V7-02 系列 LCA 三路）；apply 必须每个 conflict 在 --choices 显式逐项选择（缺失/未知/重复/类型错→NF-OMG-006 零写零新单），成功创建全新 merged draft（新 po_ id/revision=1/state=draft/runs=[]），父母单字节与 digest 永不变，持久化计划+回执并可由 show/list/verify 追溯；plan_digest/receipt_digest tamper fail-closed。纯 Python CLI，未接 Rust op/MCP")
    _add_json_flag(omp)
    omp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、order-merges/、production-series/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    oms = omp.add_subparsers(dest="order_merge_cmd", required=True, parser_class=NfParser)
    p = leaf(oms, "plan", "只读零写：比较两张真实 nf-production-order/1 订单的 8 个可复用字段（title/intent/inputs/recipe/parameters/targets/gates/tags），输出 nf-order-merge-plan/1（changes[]{path,field,state:only_left|only_right|conflict,left/right/base,left_present/right_present/base_present}、conflicts[]、unchanged_fields、summary、plan_digest、确定性 omp_ id）；相同字段省略；两路时仅单边存在→only_left/only_right，两边都有不同值→conflict；传 --base po_... 做三路（单边改 auto，两边改成不同值 conflict）；未传 --base 且两单同属一个 V7-02 系列时自动取系列祖先 LCA 作为 base（source=series_lca），--no-base 强制两路；不写任何文件", order_merge_cmd.cmd_plan)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--left", required=True, help="左侧生产单 id（po_...；diff 基准）")
    p.add_argument("--right", required=True, help="右侧生产单 id（po_...；对比对象）")
    p.add_argument("--base", help="可选共同 base 订单 id（po_...；显式三路判定）")
    p.add_argument("--no-base", action="store_true", help="禁用 V7-02 系列祖先自动 base（强制两路 diff）")
    p = leaf(oms, "apply", "写（--confirm）：按当前订单复算同一 plan（确定性），必须对每个 conflict 在 --choices 中逐项显式选择 path→\"left\"|\"right\"|{\"manual\":<整字段新值>}；缺失/未知/重复键/类型错/manual 套用后过不了 order-check 一律 NF-OMG-006 exit 1，result 给 unresolved/missing/unknown/invalid/duplicate，零写零新单；单边 auto 字段按规则自动取；成功后创建全新 nf-production-order/1 draft（新 po_ id/revision=1/state=draft/runs=[]/release_digest=null，history 记 created+merged，含 merge_id/plan_digest/父母 id+digest/choices/auto_fields），持久化 <root>/order-merges/plans/<omp_id>.json 与 <root>/order-merges/<om_id>.json 回执（receipt_digest）；left/right/base 订单字节与 digest 永不改写；缺 --confirm/空白 --by→NF-OMG-007 exit 3；id 已存在/锁占用→NF-OMG-008；--choices 支持内联 JSON/@文件/-（stdin）/存在的 .json 路径", order_merge_cmd.cmd_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--left", required=True, help="左侧生产单 id（po_...）")
    p.add_argument("--right", required=True, help="右侧生产单 id（po_...）")
    p.add_argument("--base", help="可选共同 base 订单 id（po_...；必须与 plan 时一致）")
    p.add_argument("--no-base", action="store_true", help="禁用 V7-02 系列祖先自动 base（必须与 plan 时一致）")
    p.add_argument("--choices", help='conflict 逐项显式选择 JSON object：{"$.intent":"left"|"right"|{"manual":<整字段新值>}}；支持内联 JSON、@文件、-（stdin）或存在的 .json 路径；无冲突可省略')
    p.add_argument("--order-id", dest="order_id", help="新 merged 订单 id（po_...；省略自动生成 po_<UTC>-<6hex>；不得等于父单）")
    p.add_argument("--id", dest="merge_id", help="合并回执 id（om_...；省略自动生成 om_<16hex>）")
    p.add_argument("--by", help="合并操作人（进入回执 by 与 merged history actor；省略默认 user；显式空白→NF-OMG-007）")
    p.add_argument("--at", help="ISO8601 时间（可选；确定性测试用）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（会新建 merged 订单、计划与回执；缺→NF-OMG-007 exit 3 零写）")
    p = leaf(oms, "show", "只读：传 om_... 显示合并回执+计划+实时血缘（nf-order-merge-show/1）：完整 receipt/plan、receipt_digest/plan_digest 复算、choices/auto_fields、left/right/base 当前订单是否有效/unchanged、merged 订单 exists/valid/state/revision/current_digest/digest_matches_created、plan_current_match（用当前父母单复算计划摘要）、checks、verified、path；传 omp_... 显示已持久化计划（nf-order-merge-plan-show/1）；receipt_digest/plan_digest 不符、坏 JSON、文件名与 id 不符→NF-OMG-003 exit 3 fail-closed；计划与回执交叉不一致→NF-OMG-010；不存在→NF-OMG-002", order_merge_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="om_...|omp_...", help="合并回执 id 或已持久化计划 id")
    p = leaf(oms, "list", "只读：列出 <root>/order-merges/om_*.json 合并回执摘要（merge_id/plan/merged_order/left+right+base id+digest/choices/auto_fields/at/by/receipt_digest/path）；每条回执同时校验其计划摘要与交叉一致性；坏/被改回执或计划进 invalid[]{file,error{code,message,fix}} 不静默跳过；list_digest 确定性；空列表 total=0", order_merge_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(oms, "verify", "只读验证：回执/计划摘要复算、交叉一致性、choices 与 conflicts 一一对应、父母单当前 digest 与记录一致且当前计划复算一致、merged 订单存在且通过 order-check；通过→nf-order-merge-verify/1 verified=true + checks；已合法 release 的 merged 单仍 verified=true（lifecycle_changed_since_merge=true，merged_order_current_digest 与记录不同仅表示继续走了既有生命周期）；receipt/plan 被改→NF-OMG-003；交叉不一致/父母单漂移→NF-OMG-010；merged 缺失/无效→NF-OMG-011；不存在→NF-OMG-002", order_merge_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("merge_id", metavar="om_...", help="合并回执 id")

    # ---------------------------------------------------------------- order-freeze (V7-07)
    ofp = sub.add_parser("order-freeze", help="V7-07 生产单冻结与解冻（nf-order-freeze/1）：已交付/已审（released|closed）生产单可由具名人类以原因冻结，记录 order_digest/revision/state/artifacts_digest 基线、frozen_by/at/reason、status active|released、history、previous_freeze_id/digest 链与 freeze_digest；active 冻结期间 guard 拒绝改变同一订单 digest 的写入并返回冻结 id/人/reason + 派生新版本替代动作（V7-04 order-branch create / V7-02 production-series next）；解冻必须 owner|release_manager 角色 + 具名人类 + 非空原因 + --confirm，追加 history 不删旧；旧 freeze 记录保留可查；tamper/drift fail-closed；可继续从冻结单派生新 draft 且原冻结单不变。纯 Python CLI，未接 Rust op/MCP/Studio")
    _add_json_flag(ofp)
    ofp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、order-freezes/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    ofsub = ofp.add_subparsers(dest="order_freeze_cmd", required=True, parser_class=NfParser)
    p = leaf(ofsub, "freeze", "写（--confirm）：冻结 released|closed 生产单 → nf-order-freeze/1（status=active）；必须 --confirm + 非空 --reason + 具名人类 --by（可为 --name/--role）；记录 order_digest/order_revision/order_state_at_freeze/artifacts（targets+runs）摘要、frozen_by/at、history[frozen]、previous_freeze_id/digest 与 freeze_digest；draft/archived 拒绝（NF-FRZ-005）；同一订单已有 active 冻结/写锁→NF-FRZ-007；缺 confirm/reason/by 或机器身份→NF-FRZ-006 exit 3 零写；tamper fail-closed", order_freeze_cmd.cmd_freeze)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="要冻结的生产单 id（须 state=released 或 closed）")
    p.add_argument("--reason", default="", help="冻结原因（必填非空；空→NF-FRZ-006 exit 3 零写）")
    p.add_argument("--by", help="具名人类 principal id（必填；如 human:alice / user:alice；ai:/bot:/agent: 等机器身份拒绝）")
    p.add_argument("--name", "--by-name", dest="principal_name", help="人类姓名（省略取 id 冒号后的名字；写入 frozen_by.name）")
    p.add_argument("--role", "--by-role", dest="role", help="可选声明式角色（如 owner/release_manager/editor；写入 frozen_by.role）")
    p.add_argument("--id", dest="freeze_id", help="冻结 id（of_...；省略自动生成 of_<creation digest 前16位>）")
    p.add_argument("--at", help="ISO8601 时间（可选；缺省当前时间）")
    p.add_argument("--confirm", action="store_true", help="显式确认冻结（缺→NF-FRZ-006 exit 3 零写）")
    p = leaf(ofsub, "unfreeze", "写（--confirm）：解冻 active 冻结记录 → status=released；必须 owner|release_manager 角色 + 具名人类 --by + 非空 --reason + --confirm；缺角色/未授权/非人类→NF-FRZ-009 exit 3 零写；缺 confirm/reason/by→NF-FRZ-006 exit 3 零写；追加 history[unfrozen] 不覆盖旧事件，旧记录保留可查；已 released→NF-FRZ-010；active 期间订单 drift→NF-FRZ-012 零写", order_freeze_cmd.cmd_unfreeze)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("freeze_id", metavar="of_...", help="要解冻的冻结记录 id")
    p.add_argument("--reason", default="", help="解冻原因（必填非空；空→NF-FRZ-006 exit 3 零写）")
    p.add_argument("--by", help="具名人类 principal id（必填；如 human:bob）")
    p.add_argument("--name", "--by-name", dest="principal_name", help="人类姓名（省略取 id 冒号后的名字）")
    p.add_argument("--role", "--by-role", dest="role", help="解冻授权角色（必填；允许表 owner|release_manager；其它/缺→NF-FRZ-009 零写）")
    p.add_argument("--at", help="ISO8601 时间（可选）")
    p.add_argument("--confirm", action="store_true", help="显式确认解冻（缺→NF-FRZ-006 exit 3 零写）")
    p = leaf(ofsub, "show", "只读：传 of_... 显示冻结记录（record/history/unfreeze/实时 order/checks/verified/chain prev+next）；传 po_... 显示该订单全部冻结（含 active_freeze、live order、drift）；record tamper/坏 JSON/文件名或目录不符→NF-FRZ-003 fail-closed；不存在→NF-FRZ-002", order_freeze_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="of_...|po_...", help="冻结记录 id 或生产单 id")
    p = leaf(ofsub, "list", "只读：列出全部冻结记录（可用 --order 过滤订单、--status active|released 过滤状态）；每条校验 freeze_digest/链一致性；坏/被改记录或链问题进 invalid[] 不静默跳过；list_digest 确定性；空列表 total=0", order_freeze_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order", help="按生产单 id（po_...）过滤")
    p.add_argument("--status", choices=["active", "released"], help="按冻结状态过滤（省略=全部）")
    p = leaf(ofsub, "check-change", "只读 guard：传 --proposed-digest <64hex> 或 --fields <JSON|@file|-|path>（二选一）；无 active 冻结→allowed=true；active 冻结且拟议 digest 等于基线→allowed=true（no-op）；active 且改变→NF-FRZ-008 exit 3（message/result 含 freeze_id/frozen_by/frozen_at/reason/baseline+proposed digest 与 alternatives：V7-04 nf order-branch create / V7-02 nf production-series next，另给合规解冻命令）；不受冻结影响的其它订单允许；active 期间订单已被改→NF-FRZ-012；冻结记录 tamper→NF-FRZ-003", order_freeze_cmd.cmd_check_change)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="要评估写入的生产单 id")
    p.add_argument("--proposed-digest", "--new-digest", dest="proposed_digest", help="拟议订单 canonical digest（64 位小写 hex）")
    p.add_argument("--fields", help="拟议整字段替换 JSON object（内联、@文件、- stdin 或存在的 .json 路径；不写盘）")
    p = leaf(ofsub, "verify", "只读验证：传 of_... 校验单条冻结记录摘要/历史/链/live order（active 必须仍匹配基线；released 记录仍 verified=true 并报告 lifecycle_changed_since_freeze）；传 po_... 校验订单整条冻结链与当前 active 基线；记录 tamper→NF-FRZ-003；链断裂/多 active→NF-FRZ-013；active 订单 drift/缺失→NF-FRZ-012；不存在→NF-FRZ-002", order_freeze_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="of_...|po_...", help="冻结记录 id 或生产单 id")

    # ---------------------------------------------------------------- delivery-receipt (V7-08)
    dlt = "V7-08 交付回执与再交付（nf-delivery-receipt/1 + nf-delivery-status/1）：每次交付按有效生产单（released|closed）绑定 order_id/order_digest/order_revision/order_state_at_delivery + order_snapshot 与真实交付文件 path/sha256/bytes/role + files_digest、delivered_at、具名人类 delivered_by、reason、receiver/note、redelivery_of、receipt_digest，append-only 存 delivery-receipts/<order_id>/<dr_id>.json（同一订单 seq 1..N，最新=max seq）；redeliver 同一回执/版本只新增 seq 且 redelivery_of=旧回执，同 order_digest/files_digest/order_snapshot，旧回执/文件/订单不改；status 比最新回执与当前稿（含 V7-04 分支采纳后的当前主线）→up_to_date|stale+字段 diff(path/kind/old/new)|not_delivered；verify 校验回执摘要/链/文件实际 sha256+bytes/订单绑定（同 revision 内容被改→NF-DLR-009，文件被改/缺失→NF-DLR-008，回执被改→NF-DLR-003）；deliver/redeliver 必须 --confirm+非空 --reason+具名人类 --by 且缺文件/digest 不符拒绝零写。纯 Python CLI，未接 Rust op/MCP/Studio"
    drp = sub.add_parser("delivery-receipt", help=dlt)
    _add_json_flag(drp)
    drp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、delivery-receipts/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    drsub = drp.add_subparsers(dest="delivery_receipt_cmd", required=True, parser_class=NfParser)
    p = leaf(drsub, "deliver", "写（--confirm）：按 released|closed 有效生产单交付真实文件 → nf-delivery-receipt/1（初始/下一 seq，redelivery_of=null）。--dir <目录> 递归计算真实文件 sha256/bytes，或 --manifest <JSON|@file|-|path>（[path,digest?,bytes?,role?]，默认同目录 base，@/-/内联须 --base-dir）。绑定 order_id/order_digest/order_revision/order_state_at_delivery/order_snapshot、files/files_digest/source_root、delivered_at、具名人类 delivered_by、reason、receiver/note、receipt_digest；必须 --confirm+非空 --reason+具名人类 --by（机器身份拒绝）；缺文件/空目录/清单 digest 或 bytes 不符/路径越界/重复→NF-DLR-008 exit 3 零写；draft/archived→NF-DLR-005；缺网关→NF-DLR-006 exit 3 零写；不修改 source order（order_written=false）", delivery_receipt_cmd.cmd_deliver)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="要交付的生产单 id（须 state=released|closed 且过 order-check）")
    p.add_argument("--dir", help="真实交付文件目录（递归纳入所有文件；相对 POSIX 路径 + 实际 sha256/bytes）")
    p.add_argument("--manifest", help="交付清单 JSON（[{path,digest?,bytes?,role?}] 或 {files:[...]}）：内联、@文件、- stdin 或存在的 .json 文件")
    p.add_argument("--base-dir", dest="base_dir", help="--manifest 的基准目录（清单文件路径默认其所在目录；@/-/内联必须显式给）")
    p.add_argument("--reason", default="", help="交付原因（必填非空；空→NF-DLR-006 exit 3 零写）")
    p.add_argument("--by", help="具名人类 principal id（必填；如 human:alice；ai:/bot:/agent: 等机器身份拒绝）")
    p.add_argument("--name", "--by-name", dest="principal_name", help="人类姓名（省略取 id 冒号后的名字；写入 delivered_by.name）")
    p.add_argument("--role", "--by-role", dest="role", help="可选声明式角色（如 owner/editor；写入 delivered_by.role）")
    p.add_argument("--receiver", help="可选接收方（如 客户A / team:design；写入 receiver）")
    p.add_argument("--note", help="可选交付备注（写入 note）")
    p.add_argument("--id", dest="receipt_id", help="回执 id dr_...（省略自动生成 dr_<creation digest 前16位>）")
    p.add_argument("--at", help="ISO8601 时间（可选；缺省当前时间）")
    p.add_argument("--confirm", action="store_true", help="显式确认交付（缺→NF-DLR-006 exit 3 零写）")
    p = leaf(drsub, "redeliver", "写（--confirm）：同一回执/订单版本重发 → 新回执（seq 递增，redelivery_of=旧回执 id）；order_id/order_digest/order_revision/order_state_at_delivery/order_snapshot/files/files_digest/source_root 与旧回执逐字段一致，delivered_at/delivered_by/reason 可不同（receiver 省略继承旧回执；note 为本次备注）；旧回执、交付文件、source order 一律不改（old_receipt_written=false/order_written=false/files_written=false）；重发前校验旧回执与文件仍与摘要相符：文件缺失/被改→NF-DLR-008 exit 3 零写；缺 confirm/reason/by→NF-DLR-006 exit 3 零写；不存在→NF-DLR-002", delivery_receipt_cmd.cmd_redeliver)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("receipt_id", metavar="dr_...", help="要重发的旧交付回执 id")
    p.add_argument("--reason", default="", help="重发原因（必填非空；空→NF-DLR-006 exit 3 零写）")
    p.add_argument("--by", help="本次重发的具名人类 principal id（必填；可与旧回执不同）")
    p.add_argument("--name", "--by-name", dest="principal_name", help="人类姓名（省略取 id 冒号后的名字）")
    p.add_argument("--role", "--by-role", dest="role", help="可选声明式角色")
    p.add_argument("--receiver", help="本次接收方（省略继承旧回执 receiver）；可不同")
    p.add_argument("--note", help="本次重发备注（可选；不继承旧回执 note）")
    p.add_argument("--id", dest="new_receipt_id", help="新回执 id dr_...（省略自动生成）")
    p.add_argument("--at", help="ISO8601 时间（可选；可与旧回执不同；缺省当前时间）")
    p.add_argument("--confirm", action="store_true", help="显式确认重发（缺→NF-DLR-006 exit 3 零写）")
    p = leaf(drsub, "list", "只读：列出交付回执摘要（可按 --order po_... 过滤）：receipt_id/seq/order_id/order_digest/order_revision/order_state_at_delivery/files_count/files_digest/total_bytes/delivered_at/delivered_by/reason/receiver/note/redelivery_of/receipt_digest；坏/被改回执与链问题进 invalid[] 不静默跳过；list_digest 确定性；空列表 total=0 不建目录", delivery_receipt_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order", help="按生产单 id（po_...）过滤")
    p = leaf(drsub, "show", "只读：传 dr_... 显示单条回执（record/files_check/order_check/checks/verified/previous+next_receipt_id/chain_length）；传 po_... 显示该订单全部回执摘要 + latest_receipt_id + status（含 stale diff）。回执自身被改（receipt_digest/files_digest/order_snapshot/文件名或目录不符/链断）→NF-DLR-003 fail-closed；不存在→NF-DLR-002；外部文件被改或订单被改只报 verified=false + checks（verify 才是强门）。可选 --dir 覆盖交付文件目录", delivery_receipt_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="dr_...|po_...", help="回执 id 或生产单 id")
    p.add_argument("--dir", dest="base_dir", help="可选：覆盖回执内 source_root 重新校验文件摘要")
    p = leaf(drsub, "status", "只读 nf-delivery-status/1：比较最新交付回执（主线含 V7-04 分支采纳后的当前主线）与当前稿 → up_to_date（digest 一致）| stale（changes[] 从交付版 order_snapshot 到当前稿的字段级 diff：path/kind/old/new，含 revision/digest/branch adoption 等变化）| not_delivered（无回执：latest_receipt=null + explain，不把未交付稿当已交付）；回执被改/链断→NF-DLR-003；当前订单不可读→004/005；分支台账不一致→NF-DLR-010", delivery_receipt_cmd.cmd_status)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="要比较最新交付与当前稿的生产单 id")
    p = leaf(drsub, "verify", "只读强校验：省略 ref 校验全部回执；dr_... 校验该回执所在订单全部回执（含链）；po_... 校验该订单全部回执。逐条校验 receipt_digest/files_digest/order_snapshot=order_digest、seq 连续与 redelivery_of 链、实际交付文件 sha256+bytes（缺失/被改→NF-DLR-008 exit 3）、当前订单绑定（同 revision 内容被改写/历史 revision 快照被改/订单无效→NF-DLR-009 exit 3）。成功 verified=true；失败抛首个 issue 码并带完整 report（receipts[].checks/issues）。可选 --dir 覆盖交付文件目录", delivery_receipt_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="dr_...|po_...", help="可选：省略=全部；dr_...；po_...")
    p.add_argument("--dir", dest="base_dir", help="可选：覆盖各回执 source_root 重新校验文件摘要")
    p = sub.add_parser("delivery-status", help="V7-08 别名：nf delivery-receipt status <po_...> 的只读状态（nf-delivery-status/1：up_to_date|stale+diff|not_delivered）")
    _add_json_flag(p)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="要比较最新交付与当前稿的生产单 id")
    p.set_defaults(func=delivery_receipt_cmd.cmd_status)

    # ---------------------------------------------------------------- order-handoff (V7-09)
    ohp = sub.add_parser("order-handoff", help="V7-09 人读读集/接手包（nf-order-handoff/1）：从真实 nf-production-order/1 + 真实输入文件摘要 + V7-05 watch-pending + V7-07 active 冻结状态自动生成一页接手要读什么（目标/当前状态/缺件与关键缺口/关键输入/做法与约束/下一步）；每条 item 带 nf://order/<id>@<rev>[/slot/<slot>] ref + 根相对 path + JSON pointer 可跳对象；word_count 按实际 Markdown 文本（200 词/分钟，≤1000 词/300 秒），超长只截非关键细节并标 truncated/omitted，所有 critical 缺口与 next_steps 永不省；handoff_digest 确定性可复算可 verify（tamper/过期 fail-closed）；generate/show/verify 只读零写，export 带 --out 须 --confirm。纯 Python CLI，未接 Rust op/MCP/Studio")
    _add_json_flag(ohp)
    ohp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、watch-pending/、order-freezes/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    ohsub = ohp.add_subparsers(dest="order_handoff_cmd", required=True, parser_class=NfParser)
    p = leaf(ohsub, "generate", "只读零写：从真实有效 nf-production-order/1 确定性生成 nf-order-handoff/1（order_id/order_digest/source_digest/title/order_state/order_revision/next_action/sections[goal|state|gaps|inputs|recipe|next_steps]/word_count/estimated_read_seconds/truncated/[omitted]/handoff_digest）；不从参数手写正文、不复制整单/巨大正文/敏感参数值；缺输入摘要/缺输入文件/输入摘要变/缺 recipe/缺必需 target/pending 待重跑/冻结记录损坏或基线漂移等关键缺口逐条 critical=true；无缺口写 gap-none；超预算只裁非关键并保留全部 critical 缺口与 next_steps；坏单/未知单 fail-closed（NF-OCH-004/005）", order_handoff_cmd.cmd_generate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="真实 nf-production-order/1 id")
    p = leaf(ohsub, "show", "只读：生成并返回 nf-order-handoff-show/1（handoff + markdown 页面 + verified/checks/refs_checked/word_count/estimated_read_seconds/truncated）；所有 ref 用既有 V6-07 address-resolve 真实 store 验证 resolved；human 模式输出一页 Markdown（非 --json）", order_handoff_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="真实 nf-production-order/1 id")
    p = leaf(ohsub, "verify", "只读强校验：verify po_... 重新生成并校验（digest/word_count/read_time/截断语义/全部 ref 可解析）；verify --file <handoff.json>（或位置参数 .json）校验 schema/handoff_digest/计数/截断/refs 语法；若数据根内存在该 order 则自动 live 复算（过期→NF-OCH-007 exit 3，非确定性生成/被改→NF-OCH-003 exit 3，refs 不可解析→NF-OCH-001）；tamper/坏 JSON/不存在 fail-closed", order_handoff_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="po_...|handoff.json", help="可选：订单 id 或导出的接手包 JSON 文件路径")
    p.add_argument("--file", help="接手包 JSON 文件路径（与 ref 二选一）")
    p = leaf(ohsub, "export", "只读/导出：把 nf-order-handoff/1 导出为可读 Markdown（--format md/markdown）或规范 JSON（--format json）；不带 --out 只在结果返回 content 零写；带 --out <路径> 必须显式 --confirm（缺→NF-OCH-008 exit 3 零写）；格式非法/参数非法→NF-OCH-006", order_handoff_cmd.cmd_export)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="真实 nf-production-order/1 id")
    p.add_argument("--format", default="md", help="导出格式：md|markdown|json（默认 md）")
    p.add_argument("--out", help="导出文件路径（给了必须 --confirm）")
    p.add_argument("--confirm", action="store_true", help="显式确认写导出文件（无 --out 时不需要）")

    # ---------------------------------------------------------------- order-timeline (V7-10)
    otp = sub.add_parser("order-timeline", help="V7-10 生产单时间线（nf-order-timeline/1）：只读聚合一个真实生产单的 order.history / order.runs(run.json) / revision 快照、V7-08 交付回执、V7-07 冻结/解冻、V7-04 分支/采纳/取代/丢弃、V7-05 watch 事件/pending、V7-06 合并回执，按 ISO 时间稳定排序（同时间按 kind 序 + object_ref 决定），每项带 seq/at/kind/by?/summary/revision?/object_ref/path/pointer/digest/details? 可跳可验；kind 只取真实记录（created/edited/param_changed/revised/released/closed/archived/run/delivered/merged/frozen/unfrozen/branched/adopted/superseded/discarded/watch_event/watch_pending），不伪造 accepted/rolled_back；缺失/损坏来源进 generated_from(issues) 显式可见；timeline_digest 可复算、来源变则变；show/verify 均只读零写，没有写入命令/参数。纯 Python CLI，未接 Rust op/MCP/Studio")
    _add_json_flag(otp)
    otp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、delivery-receipts/、order-freezes/、order-branches/、order-merges/、watch-events/、watch-pending/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    otsub = otp.add_subparsers(dest="order_timeline_cmd", required=True, parser_class=NfParser)
    p = leaf(otsub, "show", "只读零写：nf order-timeline show <po_...> [--kind <k>]... [--failed] [--delivered] → nf-order-timeline/1（order_id/current_order_digest/generated_from[{kind,path,digest,status,id?}]/entries[{seq,at,kind,by?,summary,revision?,object_ref,path,pointer,digest,details?}]/counts_by_kind/filter{active,kinds,failed,delivered}/issues[{source,path,code,message}]/sources[...]/timeline_digest）；--kind 可多次/逗号分隔，--failed 只看 details.failed=true 的失败事件（如 run_failed），--delivered 只看交付；过滤条件按 AND 组合，seq 在结果内 1 基重排、counts_by_kind 与 timeline_digest 均按过滤后结果复算；缺/坏订单 NF-OTL-004/006，未知 kind NF-OTL-005；human 输出逐条可读时间线", order_timeline_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("order_id", metavar="po_...", help="真实 nf-production-order/1 id")
    p.add_argument("--kind", action="append", metavar="KIND", help="只保留指定 kind（可多次或逗号分隔）")
    p.add_argument("--failed", action="store_true", help="只保留失败事件（details.failed=true，如 run_failed）")
    p.add_argument("--delivered", action="store_true", help="只保留交付事件（kind=delivered）")
    p = leaf(otsub, "verify", "只读强校验：verify <po_...> 重新生成并校验 schema/digest/排序唯一/计数/filter 一致 + 每条 path+pointer+digest 可解析匹配（引用失败→NF-OTL-008 exit 3）；verify --file <timeline.json>（或位置参数 .json）校验快照 schema/timeline_digest（被改→NF-OTL-003 exit 3）并在数据根内 live 复算（来源/订单已变→NF-OTL-007 stale exit 3，含 snapshot_digest/live_digest；订单缺失亦报 stale）；快照不存在→NF-OTL-002 exit 2；不允许 --file 同时带过滤参数（NF-OTL-005）", order_timeline_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="po_...|timeline.json", help="可选：订单 id 或保存的时间线 JSON 快照路径")
    p.add_argument("--file", help="时间线 JSON 快照路径（与 ref 二选一）")
    p.add_argument("--kind", action="append", metavar="KIND", help="live verify 时按与 show 相同的 kind 过滤复算（--file 时不可给）")
    p.add_argument("--failed", action="store_true", help="live verify 时只复算失败事件（--file 时不可给）")
    p.add_argument("--delivered", action="store_true", help="live verify 时只复算交付事件（--file 时不可给）")

    # ---------------------------------------------------------------- recipe-composition (V7-11)
    rcp = sub.add_parser("recipe-composition", help="V7-11 做法组合器（nf-recipe-composition/1）：把真实 nf-recipe/1（id+version+canonical digest 钉住）当组件，声明组件输入/输出端口与连线；validate 合成前逐项报未知 recipe/version/digest 不符/未知端口/类型不匹配/必填输入未接/重复写入/自环/环/坏 schema，每项 path+reason+fix；expand 只读展平带 qualified_id 步骤+边+接口+recipe 派生元数据（不执行）；upgrades 对照 <root>/recipes store 最新版本/digest 提示 upgrade_available/old vs new/接口兼容影响（parameter_schema/output_presets/form 派生），不自动升级；verify 复算摘要+钉住 recipe digest；save 需 --confirm 且 invalid 零写。纯 Python CLI，未接 Rust op/MCP/Studio")
    _add_json_flag(rcp)
    rcp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（recipes/、recipe-compositions/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    rcpsub = rcp.add_subparsers(dest="recipe_composition_cmd", required=True, parser_class=NfParser)
    p = leaf(rcpsub, "save", "写（--confirm）：校验合法的 nf-recipe-composition/1 存到 <root>/recipe-compositions/<id>.json；invalid 按首个 issue code 拒绝并零写（不建目录/不写文件）；同 id 同内容幂等 already，同 id 不同内容 NF-RCP-012 零写不覆盖", recipe_composition_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="composition.json", help="组合 JSON 文件路径（与 --file 二选一）")
    p.add_argument("--file", help="组合 JSON 文件路径")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 recipe-compositions store")
    p = leaf(rcpsub, "list", "只读：列出 <root>/recipe-compositions/*.json 摘要（id/name/version/digest/components/edges/valid/issue_count/codes/path）+ list_digest；坏文件显示 invalid 不静默跳过", recipe_composition_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(rcpsub, "show", "只读：显示保存的组合（<id> 或 --file）；composition_digest 不符→NF-RCP-009 tamper exit 3；语义问题仍在 valid/issues 可见", recipe_composition_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rcpcomp-...|composition.json", help="组合 id 或 JSON 文件路径")
    p.add_argument("--file", help="组合 JSON 文件路径")
    p = leaf(rcpsub, "validate", "只读零写：schema + 语义接口校验 → nf-recipe-composition-validation/1 {valid,issues[{code,path,reason,fix}],summary,validation_digest}；未知 recipe/version NF-RCP-002、钉住 digest 不符 003、未知端口 004、类型不匹配 005、必填未接 006、重复写入 007、自环/环 008、摘要不符 009、坏 schema 001；invalid exit 1（results 仍带完整 issues）", recipe_composition_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rcpcomp-...|composition.json", help="组合 id 或 JSON 文件路径")
    p.add_argument("--file", help="组合 JSON 文件路径")
    p = leaf(rcpsub, "expand", "只读零写：合法组合展开成 nf-recipe-composition-expanded/1：steps[{qualified_id=<composition_id>.<step_id>,recipe{id,version,digest,title,form,output_presets,parameters},inputs,outputs,recipe_steps}]、edges（含 composition_input/component_output 种类）、inputs consumed_by、outputs 解析来源；executes=false 不执行；expanded_digest 稳定可复算；invalid→首 issue code", recipe_composition_cmd.cmd_expand)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rcpcomp-...|composition.json", help="组合 id 或 JSON 文件路径")
    p.add_argument("--file", help="组合 JSON 文件路径")
    p = leaf(rcpsub, "upgrades", "只读零写：对照 <root>/recipes store 最新版本 -> nf-recipe-composition-upgrades/1：每组件 status=ok|upgrade_available、pinned vs latest version/digest、interface{compatible,breaking,changes[{code,path,reason,impact,old?,new?}]}（从真实 parameter_schema/output_presets/form 派生，因 nf-recipe/1 无显式 ports/steps）；summary/up_to_date/auto_upgrade=false；不写/不自动升级组件或 recipe", recipe_composition_cmd.cmd_upgrades)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rcpcomp-...|composition.json", help="组合 id 或 JSON 文件路径")
    p.add_argument("--file", help="组合 JSON 文件路径")
    p = leaf(rcpsub, "apply-upgrade", "写（须 --confirm）：apply-upgrade <rcpcomp-...|composition.json> [--file FILE] [--new-id ID] [--version N] [--step STEP_ID ...] [--allow-breaking] → 先做完整组合校验/upgrades 分析；默认只升级 interface 非 breaking 且有 upgrade_available 的组件到 store 最新 recipe_version+recipe_digest，breaking 组件跳过并列入 skipped_breaking（--allow-breaking 才升级）；新 id 缺省 <old-id>-v<新version>、新 version 缺省 old+1；重算 composition_digest 并复验新组合；写 <root>/recipe-compositions/<new-id>.json（旧组合文件保留作回退）；无升级项→action=noop 零写；同一目标已存在等价→action=already idempotent 零写；目标存在不同→NF-RCP-012 零写；缺 confirm→NF-RCP-011；坏参数→NF-RCP-001；结果 closed nf-recipe-composition-apply-upgrade/1", recipe_composition_upgrade_cmd.cmd_apply_upgrade)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rcpcomp-...|composition.json", help="组合 id 或 JSON 文件路径")
    p.add_argument("--file", help="组合 JSON 文件路径")
    p.add_argument("--new-id", dest="new_id", default=None, metavar="ID", help="可选：新版组合 id（缺省 <old-id>-v<新version>；须 rcpcomp-...）")
    p.add_argument("--version", dest="version", default=None, metavar="N", help="可选：新版 version（缺省 old+1，必须更大）")
    p.add_argument("--step", action="append", default=None, metavar="STEP_ID", help="可选（可重复）：只升级指定组件 step_id")
    p.add_argument("--allow-breaking", dest="allow_breaking", action="store_true", help="显式允许升级 interface.breaking 的组件（默认跳过）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入新版组合文件（缺→NF-RCP-011 零写）")

    p = leaf(rcpsub, "verify", "只读强校验：重新校验 schema + composition_digest 复算 + 语义接口 + 每个组件钉住 recipe digest 对 store 真实文件 canonical digest → nf-recipe-composition-verify/1 {verified,checks,issues,pinned_recipes_checked,verify_digest}；摘要被改 NF-RCP-009 exit 3、钉住 recipe digest 不符 NF-RCP-003 exit 3、其余首 issue code", recipe_composition_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rcpcomp-...|composition.json", help="组合 id 或 JSON 文件路径")
    p.add_argument("--file", help="组合 JSON 文件路径")

    # ---------------------------------------------------------------- recipe-variant (V7-12)
    rvp = sub.add_parser("recipe-variant", help="V7-12 做法变体（nf-recipe-variant/1）：只存 base recipe{recipe_id,version,digest} + RFC6901 JSON Pointer overrides + append-only history，不复制基础全文；effective 由 pinned base + overrides 派生有效做法视图（不写回）；impact 对照 <root>/recipes 最新版本展示 pinned/latest version+digest、changed_paths、与 overrides 重叠 conflicts；decide 必须 --confirm --reason --by：--action adopt 逐冲突 keep_variant|take_base 更新 pin/overrides/history，--action keep_pin 留痕保持旧 pin，未解决冲突零写拒绝；revert 清空 overrides 回落基础（有效=base）并保留旧 history/decision；verify 复算 variant_digest/history/base pin/effective；基础 recipe 与其它变体不被修改。纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-12 做法变体 nf-recipe-variant/1：create|list|show|effective|impact|decide|revert|verify；只存 base 引用+差异 overrides+history，基础不改、可显式决定/回落")
    _add_json_flag(rvp)
    rvp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（recipes/、recipe-variants/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    rvpsub = rvp.add_subparsers(dest="recipe_variant_cmd", required=True, parser_class=NfParser)
    p = leaf(rvpsub, "create", "写（--confirm）：从 <root>/recipes 真实 nf-recipe/1 派生变体并保存到 <root>/recipe-variants/<id>.json；只存 base 引用+差异 overrides（默认零 override→有效=base）+history，不复制基础全文；--from <recipe_id> [--version X] --name ... [--overrides JSON|@file] [--id rv_...] [--notes ...] [--by ...] [--reason ...] [--at ...]；坏 path/类型不符/不可覆盖身份字段/effective 不满足 nf-recipe/1 → NF-RV-002 零写；同 id 同内容幂等 already、不同内容 NF-RV-008 拒绝覆盖", recipe_variant_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--from", dest="base_recipe_id", required=True, metavar="RECIPE_ID", help="base 真实 recipe id（rcp-...；必须存在于 <root>/recipes）")
    p.add_argument("--version", dest="base_version", default=None, help="钉住 base 版本（缺省取 store 最新版本）")
    p.add_argument("--name", required=True, help="变体名")
    p.add_argument("--overrides", default=None, help='RFC6901 JSON Pointer -> 整值替换，JSON 对象字符串或 @file.json；如 {"/title":"新标题"}')
    p.add_argument("--id", dest="variant_id", default=None, help="显式 variant id（rv_...）；缺省自动生成")
    p.add_argument("--notes", default=None, help="备注（可选）")
    p.add_argument("--by", default=None, help="创建人（history.created.by；缺省 user）")
    p.add_argument("--reason", default=None, help="创建原因（history.created.reason，可选）")
    p.add_argument("--at", default=None, help="时间戳（ISO；缺省当前时间）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 recipe-variants store")
    p = leaf(rvpsub, "list", "只读零写：列 <root>/recipe-variants/*.json 摘要（id/name/base/variant_digest/override_count/override_paths/history_count/upgrade_available/valid/issue_count/codes/path）+ list_digest；坏文件显示 invalid 不静默跳过", recipe_variant_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(rvpsub, "show", "只读零写：显示保存的变体（<id> 或 --file）；variant_digest 不符→NF-RV-003 tamper exit 3；语义问题仍在 valid/issues 可见；含 base/overrides/history", recipe_variant_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rv_...|variant.json", help="变体 id 或 JSON 文件路径")
    p.add_argument("--file", help="变体 JSON 文件路径")
    p = leaf(rvpsub, "effective", "只读零写：把 pinned base recipe + overrides 派生为 nf-recipe-variant-effective/1 {effective_recipe,effective_digest,equals_base,applied[{path,old,new}],override_paths,effective_report_digest,...}；空 overrides → equals_base=true 且 effective_digest==base.digest；不写回、不升级、不改 base；invalid/tamper/base digest 不符→对应 code 拒绝", recipe_variant_cmd.cmd_effective)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rv_...|variant.json", help="变体 id 或 JSON 文件路径")
    p.add_argument("--file", help="变体 JSON 文件路径")
    p = leaf(rvpsub, "impact", "只读零写：对照 <root>/recipes 最新版本 → nf-recipe-variant-impact/1 {pinned,latest,status=ok|upgrade_available,upgrade_available,version_changed,digest_changed,changed_paths[{path,kind,old?,new?}],conflicts[{path,override_value,base_changes,resolution_options:[keep_variant,take_base]}],unaffected_overrides,summary,auto_applied=false,base_modified=false,impact_digest}；无升级 ok 且无 changed_paths/conflicts；不自动改变体/base；base 被改/缺失→NF-RV-004 exit 3", recipe_variant_cmd.cmd_impact)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rv_...|variant.json", help="变体 id 或 JSON 文件路径")
    p.add_argument("--file", help="变体 JSON 文件路径")
    p = leaf(rvpsub, "decide", "写（--confirm --reason --by）：nf-recipe-variant-decision/1；--action adopt 接受 store 最新 base 并逐冲突 --choices '{\"<override path>\":\"keep_variant\"|\"take_base\"}'（缺任一冲突/未知 path/非法值/keep_variant 在新 base 不可套用→NF-RV-005 零写）；接受后更新 base pin/digest/overrides 并 append history（旧决定保留）；--action keep_pin 显式保持旧 pin 只追加 history 不改 base/overrides；无升级→NF-RV-009 零写；tamper→NF-RV-003", recipe_variant_cmd.cmd_decide)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="rv_...", help="store 中已保存变体 id（decide/revert 只接受 store id）")
    p.add_argument("--action", required=True, help="adopt（接受新 base + 逐冲突选择）| keep_pin（保持旧 pin 留痕）")
    p.add_argument("--choices", default=None, help='冲突路径 -> keep_variant|take_base 的 JSON 对象/@file，如 {"/title":"keep_variant"}')
    p.add_argument("--confirm", action="store_true", help="显式确认写入（必须）")
    p.add_argument("--reason", default=None, help="决定原因（必须非空）")
    p.add_argument("--by", default=None, help="决定人（必须非空）")
    p.add_argument("--at", default=None, help="时间戳（ISO；缺省当前时间）")
    p = leaf(rvpsub, "revert", "写（--confirm --reason --by）：回落基础——清空 overrides（保留当前 pinned base 与全部旧 history/decision 留痕），effective 重新=base；返回 nf-recipe-variant-decision/1 {action=revert,status=reverted,fallback_to_base=true,removed_overrides,effective_equals_base}；overrides 已空→NF-RV-009 零写；base recipe 不改", recipe_variant_cmd.cmd_revert)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", metavar="rv_...", help="store 中已保存变体 id")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（必须）")
    p.add_argument("--reason", default=None, help="回落原因（必须非空）")
    p.add_argument("--by", default=None, help="决定人（必须非空）")
    p.add_argument("--at", default=None, help="时间戳（ISO；缺省当前时间）")
    p = leaf(rvpsub, "verify", "只读强校验：nf-recipe-variant-verify/1 {verified,checks{schema,digest,history,base_pin,overrides,effective_recipe},pinned_base,issues,verify_digest}；复算 variant_digest、history 链接、钉住 base digest 对 store 真实 recipe canonical digest、overrides 套用、effective 满足 nf-recipe/1；摘要被改 NF-RV-003 exit 3、base 被改/缺失 NF-RV-004 exit 3、history 非法 NF-RV-010、override 语义非法 NF-RV-002、结构 NF-RV-001", recipe_variant_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rv_...|variant.json", help="变体 id 或 JSON 文件路径")
    p.add_argument("--file", help="变体 JSON 文件路径")

    # ---------------------------------------------------------------- conditional-route (V7-13)
    crp = sub.add_parser("conditional-route", help="V7-13 条件路由（nf-conditional-route/1）：可配有序 rules（when 条件 AST：all/any/not + 字段比较 eq/ne/in/not_in/gt/gte/lt/lte/contains/exists，facts 含 language/length/domain/has_data/custom.*）→ choose 目标（branch 和/或真实 recipe_id+可选 version/digest）；按 order 升序首个匹配；trace 逐条显示 matched/reason/condition_results；无命中用 default 兜底，否则明确 no_match 失败（NF-CR-008）；test 按 cases expected_choice 逐例 pass/fail；validate 报未知 field/op/类型错/矛盾/不可达/坏 choose 的 path+fix；save 需 --confirm、坏零写、同 id 同内容幂等、不同内容拒绝覆盖；tamper route_digest 不符 NF-CR-003；只读 evaluate/test/validate/show/list/verify 零写；只决定目标不执行。纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-13 条件路由 nf-conditional-route/1：save|list|show|validate|evaluate|test|verify；按语言/长度/领域/有无数据选分支并解释；default 或明确 no_match")
    _add_json_flag(crp)
    crp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（recipes/、conditional-routes/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    crpsub = crp.add_subparsers(dest="conditional_route_cmd", required=True, parser_class=NfParser)
    p = leaf(crpsub, "save", "写（--confirm）：把合法 nf-conditional-route/1 存到 <root>/conditional-routes/<id>.json；closed schema + 语义 + route_digest + choose 真实 recipe 引用全部通过才写；非法按首个 issue code 拒绝并零写（不建目录/不写文件）；同 id 同内容幂等 already（written=false），同 id 不同内容 NF-CR-007 拒绝覆盖", conditional_route_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="route.json", help="route JSON 文件路径")
    p.add_argument("--file", help="route JSON 文件路径（与位置参数二选一）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 conditional-routes store（缺 → NF-CR-006 零写）")
    p = leaf(crpsub, "list", "只读零写：列 <root>/conditional-routes/*.json 摘要（id/name/version/rules_count/route_digest/valid/issue_count/codes/path）+ list_digest；坏文件显示 invalid 不静默跳过", conditional_route_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(crpsub, "show", "只读零写：显示保存的 route（<id> 或 --file route.json）；route_digest 不符 → NF-CR-003 tamper exit 3；语义问题在 valid/issues 可见", conditional_route_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="cr_...|route.json", help="route id 或 JSON 文件路径")
    p.add_argument("--file", help="route JSON 文件路径")
    p = leaf(crpsub, "validate", "只读零写：closed schema + 语义校验（rule id/order 唯一、未知 field/op、operator 字段类型、空 all/any、条件矛盾、不可达同 when、choose recipe 存在/版本/digest、default）→ nf-conditional-route-validation/1 {valid,issues[{code,path,reason,fix}],summary,validation_digest}；invalid 按首 issue code 拒绝（result 带完整 issues）；未知 field/op/类型错/矛盾/坏 choose → NF-CR-002 path/fix", conditional_route_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="cr_...|route.json", help="route id 或 JSON 文件路径")
    p.add_argument("--file", help="route JSON 文件路径")
    p = leaf(crpsub, "evaluate", "只读零写：对 facts（language/length/domain/has_data/custom.*）按 order 升序求值 → nf-conditional-route-decision/1 {status:matched|default|no_match,chosen,resolved_target,matched_rule_id,matched,default_used,no_match,reason,trace[{rule_id,rule_order,matched,reason,condition_results[],condition_tree}],decision_digest}；首个匹配即选中；无命中且有 default → default_used=true；无命中且 default=null → NF-CR-008 exit 2 明确 no_match 失败（result 带完整 trace，不静默选第一条）", conditional_route_cmd.cmd_evaluate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="cr_...|route.json", help="route id 或 JSON 文件路径")
    p.add_argument("--file", help="route JSON 文件路径")
    p.add_argument("--facts-json", default=None, help="事实 JSON 对象字符串或 @file.json")
    p.add_argument("--facts-file", default=None, help="事实 JSON 对象文件路径（与 --facts-json 二选一）")
    p = leaf(crpsub, "test", "只读零写试跑：cases[{name,facts,expected_choice}]（--cases JSON 或 @file/cases.json）逐例求值 → nf-conditional-route-test-report/1 {total,passed,failed,all_passed,failed_cases,cases[{passed,expected_choice,actual_choice,actual_rule_id,default_used,no_match,status,reason,mismatch_path,trace}],report_digest}；漏分支用例 actual=no_match 判 fail（不选第一）；任一 fail → NF-CR-009 exit 1（result 带报告）", conditional_route_cmd.cmd_test)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="cr_...|route.json", help="route id 或 JSON 文件路径")
    p.add_argument("--file", help="route JSON 文件路径")
    p.add_argument("--cases", required=True, help="cases JSON 数组或 {cases:[...]}；内联、@file.json 或文件路径")
    p = leaf(crpsub, "verify", "只读强校验：nf-conditional-route-verify/1 {verified,checks{schema,digest,rules,conditions,choose,default},issues,rules_checked,recipes_checked,verify_digest}；复算 route_digest、rule id/order、条件语义、choose recipe 存在/digest 与 default；摘要被改 NF-CR-003 exit 3；结构 NF-CR-001；语义 NF-CR-002", conditional_route_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="cr_...|route.json", help="route id 或 JSON 文件路径")
    p.add_argument("--file", help="route JSON 文件路径")

    # ---------------------------------------------------------------- debug-session (V7-14)
    dsp = sub.add_parser("debug-session", help="V7-14 逐步执行/调试装配（nf-debug-session/1）：从真实 nf-assembly-plan/2 步骤定义（与 V6-36 assemble-run 同一份计划/schema）创建独立调试会话，source.plan 快照+digest 钉住；start 后暂停在 cursor=0；step 只执行 cursor 指向的下一步并按同一 artifact_for/step_inputs_digest 规则写 nf-step-artifact/1 投影，立刻暂停，不跳步不并发（O_EXCL 锁 + --expect-revision）；show 只读列当前步/下一步/每步 inputs/outputs+digests/槽位值（含中间产物）/history；skip 标 skipped 不执行并前进；edit 改 params/槽位值后从该步重置并重走（旧 attempt/输出/历史保留）；abort 终态；verify 复算 digest/步骤/history/槽位重放；只写 <root>/debug-sessions/，正式 orders/runs/artifacts 与源计划字节不变；纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-14 逐步执行/调试装配 nf-debug-session/1：start|step|show|skip|edit|abort|verify")
    _add_json_flag(dsp)
    dsp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（debug-sessions/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    dspsub = dsp.add_subparsers(dest="debug_session_cmd", required=True, parser_class=NfParser)
    p = leaf(dspsub, "start", "写（--confirm）：从真实 nf-assembly-plan/2 源计划创建独立调试会话 → <root>/debug-sessions/<id>.json；status=active、cursor=0、all steps pending、attempt=0；source{kind,id,digest,schema,path,inputs,plan} 快照钉住；default id=dbg_<plan_digest[:16]>；--inputs {槽名:值} 绑定初始 slot_values（只接受 plan.slots 声明的槽）；同来源同 inputs 幂等 already(written=false)，同 id 不同来源/inputs 拒绝覆盖；gate 步/坏计划/坏 executor/paragraph|slot 粒度 → NF-DBG-002 零写；只写 debug-sessions/", debug_session_cmd.cmd_start)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("plan", metavar="plan.json", help="真实 nf-assembly-plan/2 JSON 路径（与 V6-36 assemble-run 同一份计划）")
    p.add_argument("--id", dest="session_id", help="显式会话 id（dbg_...；缺省 dbg_<plan_digest 前16位>）")
    p.add_argument("--inputs", help="初始槽位值 JSON 对象、@file.json 或文件；键必须是 plan.slots 声明的 SLT-xx")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 debug-sessions/（缺 → NF-DBG-006 零写）")
    p = leaf(dspsub, "step", "写（--confirm）：只执行 cursor 指向的下一步（pending/failed），按同一 step_inputs_digest/artifact_for 规则产生 nf-step-artifact/1 outputs 与 outputs_digest，绑定产出的槽位值，advance cursor 到下一个待执行步并立即暂停；全部 done|skipped → status=completed、cursor=len；step.inputs 未在 slot_values 绑定 → 该步 failed（NF-DBG-007 exit 1，会话/历史仍持久化，可 edit 后重走）；completed/aborted → NF-DBG-009；--expect-revision 不符 → NF-DBG-008 exit 3", debug_session_cmd.cmd_step)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="dbg_...", help="调试会话 id")
    p.add_argument("--expect-revision", type=int, default=None, help="乐观并发保护：与当前 revision 不符 → NF-DBG-008 exit 3 零写")
    p.add_argument("--confirm", action="store_true", help="显式确认推进调试会话（缺 → NF-DBG-006 零写）")
    p = leaf(dspsub, "show", "只读零写：显示会话 status/cursor/revision、当前步 current、下一步 next_step（retry）、每步 inputs/outputs/inputs_digest/outputs_digest/error/skip_reason、槽位值 slot_values（step 来源的中间产物含 artifact{result_digest}）、上一步输出 last_output、progress、history、show_digest；tamper → NF-DBG-003 exit 3；源计划 stale → NF-DBG-004 exit 3", debug_session_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="dbg_...|session.json", help="调试会话 id 或 JSON 文件路径")
    p.add_argument("--file", help="会话 JSON 文件路径（与位置参数二选一）")
    p = leaf(dspsub, "skip", "写（--confirm）：把 cursor 当前步（pending/failed）标 status=skipped + skip_reason（不执行、attempt 不变、无 outputs），前进 cursor 到下一个 pending；全部步骤 done|skipped → completed；--reason 非空 ≤500（缺省 user_skipped）；completed/aborted → NF-DBG-009", debug_session_cmd.cmd_skip)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="dbg_...", help="调试会话 id")
    p.add_argument("--reason", default=None, help="跳过原因（非空 ≤500；缺省 user_skipped）")
    p.add_argument("--expect-revision", type=int, default=None, help="乐观并发保护：不符 → NF-DBG-008 exit 3")
    p.add_argument("--confirm", action="store_true", help="显式确认标记跳过（缺 → NF-DBG-006 零写）")
    p = leaf(dspsub, "edit", "写（--confirm）：改 --params（整对象替换该步生效 params）与/或 --slot 名=JSON（可重复；须 plan.slots 槽名）→ 从 --at <step_id|下标>（缺省 cursor；completed 必须显式 --at）起重置该步及之后步为 pending（attempt 保留）并清掉其产出槽位，随即用新值重走该步一次后暂停；旧 attempt/outputs 保留在 history（旧 step 事件 + edit.reset 快照）；不能越过 cursor；未知槽/坏 JSON/无改动/缺 confirm → 校验失败零写；bad edit 后会话字节不变", debug_session_cmd.cmd_edit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="dbg_...", help="调试会话 id")
    p.add_argument("--at", default=None, help="重走起点 step_id（S01）或 0 基下标；缺省当前 cursor 步；不能越过 cursor")
    p.add_argument("--params", default=None, help="该步生效 params 的完整 JSON 对象（@file 或内联）")
    p.add_argument("--slot", action="append", default=None, metavar="NAME=JSON", help="改槽位值（可重复），如 --slot SLT-01=\"新输入\" 或 --slot SLT-01=42")
    p.add_argument("--expect-revision", type=int, default=None, help="乐观并发保护：不符 → NF-DBG-008 exit 3")
    p.add_argument("--confirm", action="store_true", help="显式确认修改并重走（缺 → NF-DBG-006 零写）")
    p = leaf(dspsub, "abort", "写（--confirm）：active → aborted 终态（cursor 保持、历史追加 abort）；完成未完成均可留下中间态供回查，但之后不得再 step/skip/edit/abort（NF-DBG-009）；completed/aborted 不能再 abort", debug_session_cmd.cmd_abort)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="dbg_...", help="调试会话 id")
    p.add_argument("--reason", default=None, help="中止原因（≤500，可选）")
    p.add_argument("--expect-revision", type=int, default=None, help="乐观并发保护：不符 → NF-DBG-008 exit 3")
    p.add_argument("--confirm", action="store_true", help="显式确认中止（缺 → NF-DBG-006 零写）")
    p = leaf(dspsub, "verify", "只读强校验：nf-debug-session-verify/1 {schema,verified,checks{schema,digest,source,cursor_status,steps,digests,artifacts,slots,history},issues,steps_checked,attempts_checked,session_digest,verify_digest}；复算 closed schema、debug_digest、源计划新鲜度、每步 digest/inputs 快照/artifact_for、attempt 与 history 事件数、按 history 重放 slot_values；tamper debug_digest → NF-DBG-003 exit 3；源 stale → NF-DBG-004 exit 3；结构 → NF-DBG-001；语义 → NF-DBG-002；只读零写", debug_session_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="dbg_...|session.json", help="调试会话 id 或 JSON 文件路径")
    p.add_argument("--file", help="会话 JSON 文件路径（与位置参数二选一）")

    # ---------------------------------------------------------------- repair (V7-15)
    rpp = sub.add_parser("repair", help="V7-15 自动修复候选（nf-repair-session/1 + nf-repair-candidate/1）：目标 JSON 文档 + 门 issues → 确定性生成可解释候选（add_alt/fix_link/adjust_length/fill_required），含 issue_ref/target_path/operation/why/basis/minimal preview+digests；plan 只写 <root>/repair-sessions/（目标字节不变）；accept 逐条 --confirm 只改 target_path 一处并写 receipt/digest；reject 留 reason 不改目标；unapplicable 无来源不编造不可接受；undo 恢复原快照字节保留 history；verify 复算候选/preview/digests/history/receipts；tamper→NF-RPR-003、stale→NF-RPR-004 fail-closed；纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-15 自动修复候选 nf-repair-session/1：plan|list|show|accept|reject|undo|verify")
    _add_json_flag(rpp)
    rpp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（repair-sessions/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    rppsub = rpp.add_subparsers(dest="repair_cmd", required=True, parser_class=NfParser)
    p = leaf(rppsub, "plan", "写（--confirm）：目标 JSON 文档 + 门 issues（nf-repair-issues/1 数组或 V6-49 constraint-report 带 details.repair）→ 确定性候选（add_alt/fix_link/adjust_length/fill_required）+ why/basis + preview{before,after,diff,digests}；无来源/无匹配/无默认/无上限→unapplicable；只写 <root>/repair-sessions/<id>.json + snapshots/<id>.orig.json；目标字节不变；同目标同 issues 幂等 already；同 id 不同内容 NF-RPR-007 零写", repair_cmd.cmd_plan)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", metavar="target.json", help="目标 JSON 文档（对象）")
    p.add_argument("--issues", required=True, help="门 issues JSON 数组 / {schema:nf-repair-issues/1,issues:[...]} / nf-constraint-report/1（violations[].details.repair）；内联、@file.json 或文件路径")
    p.add_argument("--id", dest="id", help="显式会话 id（rps_...；缺省 rps_<target+issues digest16>）")
    p.add_argument("--by", default=None, help="操作者（缺省 local，≤100）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now；测试可固定）")
    p.add_argument("--confirm", action="store_true", help="显式确认写会话/快照（缺 → NF-RPR-006 零写）")
    p = leaf(rppsub, "list", "只读零写：扫 <root>/repair-sessions/*.json 摘要（id/revision/candidates_count/states/target/valid/codes）；坏文件显示 invalid 不静默跳过；不建目录", repair_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(rppsub, "show", "只读零写：显示会话（候选 state/issue_ref/target_path/operation/why/basis/preview+digests/receipt/rejection、history、summary）；tamper→NF-RPR-003 exit 3；目标 stale→NF-RPR-004 exit 3；重签语义篡改→NF-RPR-002 exit 1", repair_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rps_...|session.json", help="会话 id 或 JSON 文件路径")
    p.add_argument("--file", help="会话 JSON 文件路径（与位置参数二选一）")
    p = leaf(rppsub, "accept", "写（--confirm）：逐条应用 proposed 候选 → 只改该候选 target_path 一处（diff 校验变更集合=={target_path}、结果==preview.after），目标写后更新候选 state=applied + receipt{digests/snapshot} + history accepted/applied + recheck；其余字段不变；缺 confirm→006 零写；unapplicable/rejected→008；已 applied 幂等 already；目标/候选被外部改→004/003 零写；--expect-revision 不符→009", repair_cmd.cmd_accept)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="rps_...", help="修复会话 id")
    p.add_argument("candidate_id", metavar="rpc_...", help="候选 id")
    p.add_argument("--by", default=None, help="操作者（缺省 local）")
    p.add_argument("--reason", default=None, help="接受原因（可选 ≤500）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now）")
    p.add_argument("--expect-revision", type=int, default=None, help="乐观并发：不符 → NF-RPR-009 exit 3 零写")
    p.add_argument("--confirm", action="store_true", help="显式确认应用该候选（缺 → NF-RPR-006 零写）")
    p = leaf(rppsub, "reject", "写（--confirm --reason）：proposed 候选 → rejected + rejection{at,by,reason} + history rejected；不改目标字节；缺 reason/confirm→NF-RPR-006 零写；applied/unapplicable→008；同 by/reason 重复幂等 already", repair_cmd.cmd_reject)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="rps_...", help="修复会话 id")
    p.add_argument("candidate_id", metavar="rpc_...", help="候选 id")
    p.add_argument("--reason", default=None, help="拒绝原因（必填非空 ≤500）")
    p.add_argument("--by", default=None, help="操作者（缺省 local）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now）")
    p.add_argument("--expect-revision", type=int, default=None, help="乐观并发：不符 → NF-RPR-009 exit 3 零写")
    p.add_argument("--confirm", action="store_true", help="显式确认记录拒绝（缺 → NF-RPR-006 零写）")
    p = leaf(rppsub, "undo", "写（--confirm）：把全部 applied 候选恢复为 proposed（清 receipt）、追加 undone history、目标写回原快照原始字节（original_sha256 校验）；无 applied→NF-RPR-008；缺 confirm→006；目标 stale→004；历史保留（可再次 accept）", repair_cmd.cmd_undo)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("session_id", metavar="rps_...", help="修复会话 id")
    p.add_argument("--by", default=None, help="操作者（缺省 local）")
    p.add_argument("--reason", default=None, help="回退原因（可选 ≤500，缺省 undo）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now）")
    p.add_argument("--expect-revision", type=int, default=None, help="乐观并发：不符 → NF-RPR-009 exit 3 零写")
    p.add_argument("--confirm", action="store_true", help="显式确认回退（缺 → NF-RPR-006 零写）")
    p = leaf(rppsub, "verify", "只读强校验：nf-repair-verify/1 {verified,checks{schema,digest,target_freshness,candidates,previews,history,receipts,states},issues,candidates_checked,applied_checked,current_digest,session_digest,verify_digest}；复算 session_digest、快照字节摘要、候选由 snapshot+issues 确定性重算、preview digests/diff、history 状态机/digest 链/revision、receipt 与当前目标值；tamper→NF-RPR-003 exit 3（result 带报告）；stale→NF-RPR-004 exit 3；语义→NF-RPR-002 exit 1；结构→NF-RPR-001；只读零写", repair_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("ref", nargs="?", metavar="rps_...|session.json", help="会话 id 或 JSON 文件路径")
    p.add_argument("--file", help="会话 JSON 文件路径（与位置参数二选一）")

    # ---------------------------------------------------------------- recipe-change-impact (V7-16)
    rcip = sub.add_parser("recipe-change-impact", help="V7-16 改做法前的影响预演（nf-recipe-change-impact/1）：现有 recipe@from + 拟议新 recipe 文件/字段 patch → 只读扫描真实 orders/组合·变体·路由/产物/回归样例 → 受影响范围 + path/digest/reason/ref + before/after 样张差异（preview_only 不伪造新输出）+ unresolved + impact_digest；preview 默认零写；apply 须显式 --confirm --reason --by 且当前 store 与 preview 完全一致才写新 recipe 版本（旧原文保留）+ <root>/recipe-change-impacts/<rci>.json 记录；stale/tamper/未确认→零写；rerun-plan 只列受影响 orders/samples 及命令（不执行/不写 pending）；verify/show/list 只读；纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-16 改做法前的影响预演 nf-recipe-change-impact/1：preview|show|list|apply|rerun-plan|verify")
    _add_json_flag(rcip)
    rcip.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（recipes/ orders/ recipe-compositions/ recipe-variants/ conditional-routes/ regression-suites/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    rcisub = rcip.add_subparsers(dest="recipe_change_impact_cmd", required=True, parser_class=NfParser)

    p = leaf(rcisub, "preview", "只读（默认零写）：现有 recipe（--recipe，缺省 from=store 最新版本）→ 校验 --proposal（完整 nf-recipe/1 新版本，id 不变）+ 或 --patch（merge patch 对象，或 JSON Patch 数组 add/remove/replace/test；--to-version 可补版本）→ 新版本必须大于 from、与旧版不同、目标版本/路径未被占用；只读扫 orders（order.recipe 钉住 from version+digest）、recipe-compositions/variants/conditional-routes（引用目标 recipe → 经订单全文引用链连受影响订单；连不到进 unresolved）、订单 targets+runs 真实文件（sha256）、regression-suites（recipe_id+recipe_version 绑定的 cases）；无关不列；sample_diffs 含 recipe 字段 diff + 各产物/样例 before/after preview 摘要（preview_only=true 不伪造新输出）；impact_digest 确定；--out 是唯一可选写（只写该文件，store 仍零改）", recipe_change_impact_cmd.cmd_preview)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("recipe_pos", nargs="?", metavar="RECIPE_ID", help="现有 recipe id（等同 --recipe；二者给其一）")
    p.add_argument("--recipe", "--recipe-id", dest="recipe", default=None, metavar="RECIPE_ID", help="现有 recipe id（<root>/recipes/*.json 中的 nf-recipe/1；也可作为位置参数给）")
    p.add_argument("--from-version", "--from", dest="from_version", default=None, metavar="X.Y.Z", help="现有 recipe 版本（缺省取 store 中同 id 的最大 semver）")
    p.add_argument("--proposal", "--new-recipe", dest="proposal", default=None, metavar="FILE|JSON", help="拟议完整新 recipe（nf-recipe/1）：文件路径 / @file / 内联 JSON；与 --patch 二选一")
    p.add_argument("--patch", default=None, metavar="FILE|JSON", help="字段 patch：RFC7386 merge patch 对象（null 删除键）或 JSON Patch 数组（add/remove/replace/test，path 为 RFC6901）；与 --proposal 二选一")
    p.add_argument("--to-version", "--to", dest="to_version", default=None, metavar="X.Y.Z", help="patch 的目标新版本（patch 已写 version 时须一致；都没有则报 NF-RCI-002）")
    p.add_argument("--out", default=None, metavar="FILE", help="可选：显式把预演 JSON 写到该文件（供 apply --file 使用）；默认不写任何文件")

    p = leaf(rcisub, "show", "只读零写：显示一份预演 JSON（--file/路径/stdin）或已落改记录（rci_... 或记录文件）：复算 impact_digest/id/proposal_digest/receipt_digest 完整性 → nf-recipe-change-impact-show/1；tamper→NF-RCI-003 exit 3；不存在→NF-RCI-005 exit 2", recipe_change_impact_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="rci_...|preview.json|record.json|-", help="rci_<16hex> 记录 id、预览/记录 JSON 文件路径，或 -（stdin）")
    p.add_argument("--file", "--preview", dest="file", default=None, metavar="JSON", help="预览/记录 JSON 文件路径（与位置参数二选一）")

    p = leaf(rcisub, "list", "只读零写：扫 <root>/recipe-change-impacts/*.json 已落改记录摘要（impact_id/recipe/from→to/affected counts/by/at/reason/receipt_digest/valid）+ invalid（坏文件列 code 不静默跳过）；空 store 不建目录；不建目录不改任何文件", recipe_change_impact_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(rcisub, "apply", "写 op：仅显式 --confirm 且 --reason/--by 非空 + 当前 store 重算与 preview 完全一致（逐个 digest/内容比对，stale→NF-RCI-004 exit 3 零写；tamper→NF-RCI-003 exit 3 零写；目标版本/路径被占用或异内容→NF-RCI-007 exit 3 零写）才落改：写 <root>/recipes/<id>.<to_version>.json（canonical，拟议新版本；旧 recipe 原文保留且字节校验未变）+ <root>/recipe-change-impacts/<rci_id>.json 记录（嵌入预览+decision+receipt_digest）；其它 store 零改；同 preview 重复 apply → already written=false 幂等；落改后旧版本仍可查、可再 preview 下一步", recipe_change_impact_cmd.cmd_apply)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="preview.json|rci_...|-", help="要审阅落改的 preview JSON 文件路径（见 preview --out），或已落改 rci_ 记录 id（幂等 already），或 -（stdin）")
    p.add_argument("--file", "--preview", dest="file", default=None, metavar="JSON", help="预览/记录 JSON 文件路径（与位置参数二选一）")
    p.add_argument("--confirm", action="store_true", help="显式确认落改（缺 → NF-RCI-006 exit 1 零写）")
    p.add_argument("--reason", default=None, help="落改原因（非空；缺/空 → NF-RCI-006 零写）")
    p.add_argument("--by", default=None, help="操作者（非空；缺/空 → NF-RCI-006 零写）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now）")

    p = leaf(rcisub, "rerun-plan", "只读零写：对当前仍有效的 preview/已落改记录（rci_... 或预览文件）→ nf-recipe-change-impact-rerun-plan/1：to_rerun.orders 只列受影响订单（含命令 nf order run <id> --plan <plan.json>、requires_plan=true、affected_artifact_ids）、to_rerun.samples 只列受影响回归 case（命令 nf regression run <suite> --case <id> 可直接执行）；非受影响只给 excluded 计数不列 id；pending.written=false（未写 V7-05 watch-pending、未执行任何重跑）；stale→NF-RCI-004 exit 3", recipe_change_impact_cmd.cmd_rerun_plan)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="rci_...|preview.json|-", help="已落改记录 id、预览 JSON 文件路径，或 -（stdin）")
    p.add_argument("--file", "--preview", dest="file", default=None, metavar="JSON", help="预览/记录 JSON 文件路径（与位置参数二选一）")
    p.add_argument("--only-affected", action="store_true", help="默认且始终只列受影响 orders/samples（兼容显式写法；非受影响只给计数）")

    p = leaf(rcisub, "verify", "只读零写：复算预演/落改记录完整性（schema/impact_digest/id/proposal_digest/receipt_digest）→ verified；按当前 store 重算 → current/stale 与 old_preserved/to_recipe_present（旧 recipe 仍在且 digest 未变、新 recipe 在且 digest 一致）；tamper→NF-RCI-003 exit 3；stale 如实标 stale=true current=false（不冒充当前，apply/rerun-plan 会拒绝）→ nf-recipe-change-impact-verify/1", recipe_change_impact_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("target", nargs="?", metavar="rci_...|preview.json|record.json|-", help="已落改记录 id、预览/记录 JSON 文件路径，或 -（stdin）")
    p.add_argument("--file", "--preview", dest="file", default=None, metavar="JSON", help="预览/记录 JSON 文件路径（与位置参数二选一）")

    # ---------------------------------------------------------------- slot-candidates (V7-17)
    scp = sub.add_parser("slot-candidates", help="V7-17 槽位多候选比较（nf-slot-candidate-set/1 + selection ledger）：一个槽位并列多来源候选（asset/input/ai_task/manual，source 必填可追）→ show/compare 同维度并排视图 + 逐对 old/new 差异 + 文本行 diff（不评分、不自动选最高；未选 state=tie）→ candidate-select 显式 confirm+human by+reason 只选一个并追加 selection（previous=旧 selection_digest，改选保留 history 旧选，其他候选不删）→ verify/history/list 只读；tamper→NF-SCS-003 exit 3；纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-17 槽位多候选比较 nf-slot-candidate-set/1：create|add-candidates|compare|show|verify|history|list|candidate-select")
    _add_json_flag(scp)
    scp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（slot-candidate-sets/ slot-tasks/ assets/ inputs/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    scsub = scp.add_subparsers(dest="slot_candidates_cmd", required=True, parser_class=NfParser)

    p = leaf(scsub, "create", "写 op：从草稿 {slot,candidates}（--file/位置参数草稿 JSON，或 --slot + --candidates）创建 nf-slot-candidate-set/1 到 <root>/slot-candidate-sets/<scs_id>.json；至少 2 个候选且至少 2 种来源 kind（asset/input/ai_task/manual）；source 必填 ref+digest（asset/input 的 ref 为 root 内真实文件且 digest=文件 bytes sha256；ai_task 必带 digest；manual digest 可选）；slot.task_id 若给必须绑定真实 <root>/slot-tasks/<st_id>.json；--by 必须具名人类；id=scs_<digest(seed)[:16]> 确定；同内容重复 create 幂等 already=true；非法输入零写", slot_candidates_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("draft_file", nargs="?", metavar="draft.json", help="草稿文件路径 {slot,candidates}（等同 --file；也可 - 读 stdin）")
    p.add_argument("--file", "--draft", dest="file", default=None, metavar="FILE", help="草稿 JSON 文件路径（与位置参数二选一；- 为 stdin）")
    p.add_argument("--slot", default=None, metavar="FILE|JSON", help="slot 对象（文件路径 / @file / 内联 JSON）；与 --candidates 同时给（替代草稿文件）")
    p.add_argument("--candidates", default=None, metavar="FILE|JSON", help="候选数组（文件路径 / @file / 内联 JSON）；与 --slot 同时给")
    p.add_argument("--by", default=None, metavar="HUMAN", help="创建者具名人类（必填；机器/模型/自动身份拒绝 NF-SCS-006）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="创建者 human principal 对象 {id,kind:'human',name,role?}（与 --by 二选一）")
    p.add_argument("--at", default=None, help="创建时间戳（缺省 UTC now；确定性测试可给固定值）")

    p = leaf(scsub, "add-candidates", "写 op：向已有 set（scs_<16hex>）只追加候选（--candidates 单个对象/数组，文件/@file/内联 JSON）；不删旧候选、不改 current_selection/history、不改原来源；重复 candidate id 拒 NF-SCS-004 exit 3 零写；追加前先复算 set 完整性（tamper→NF-SCS-003 零写）；追加后重算 set_digest 并只重写该 set 文件", slot_candidates_cmd.cmd_add)
    p.set_defaults(set=None)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("set", nargs="?", metavar="scs_...", help="候选集合 id（写操作只接受 set id，不接受外部文件）")
    p.add_argument("--set", dest="set_opt", default=None, metavar="scs_...", help="候选集合 id（等同位置参数；二者给其一）")
    p.add_argument("--candidates", required=True, metavar="FILE|JSON", help="要追加的候选对象或数组（文件路径 / @file / 内联 JSON）")

    def _sc_read_args(pp):
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        pp.add_argument("target", nargs="?", metavar="scs_...|set.json|-", help="set id、set JSON 文件路径，或 -（stdin）")
        pp.add_argument("--file", dest="file", default=None, metavar="JSON", help="set JSON 文件路径（与位置参数二选一；- 为 stdin）")
        return pp

    p = leaf(scsub, "compare", "只读零写：复算 set 完整性（tamper→NF-SCS-003 exit 3）→ nf-slot-candidate-comparison/1：同一维度 columns（label/source/source_check/summary/text/length/word_count/value/notes/checks/checks_summary/selected）；differences 逐对 old/new 字段差异 + text_diff 行级 diff；agreement_fields；no_scores=true/auto_select=false（不排名不评分）；未选 state=tie（并列未选），选中后 state=selected/selected_candidate_id；comparison_digest 确定；不写文件", slot_candidates_cmd.cmd_compare)
    _sc_read_args(p)

    p = leaf(scsub, "show", "只读零写：显示完整候选集合 + 同一维度并排比较视图（set 原样 + comparison）→ nf-slot-candidate-show/1；复算 set 完整性/tamper→NF-SCS-003；候选 value/source/notes/checks 可读，原来源文件只读校验；不评分不自动选最高", slot_candidates_cmd.cmd_show)
    _sc_read_args(p)

    p = leaf(scsub, "verify", "只读零写：复算 closed schema/set_digest/候选 id 唯一/selection_digest 与 previous 链/current=history 末条且 candidate_digest 匹配（tamper→NF-SCS-003 exit 3）→ nf-slot-candidate-verify/1；source_checks 如实列出（asset/input 对照真实文件 bytes sha256；ai_task/manual 仅声明）；source_mismatch_count 可见但不改候选", slot_candidates_cmd.cmd_verify)
    _sc_read_args(p)

    p = leaf(scsub, "history", "只读零写：选择历史（append-only）→ nf-slot-candidate-history/1：history 全部 selection 记录（旧选保留，previous 指向旧 selection_digest）+ entries（sequence/candidate_label/is_current/superseded_by）；未选时 history=[] 且明确 unselected/tie；history_digest 确定", slot_candidates_cmd.cmd_history)
    _sc_read_args(p)

    p = leaf(scsub, "list", "只读零写：扫 <root>/slot-candidate-sets/*.json → nf-slot-candidate-list/1 摘要（set_id/候选数/来源 kinds/selection_status/current/history_count/by/created/valid/invalid）；坏 JSON 或完整性失败列 invalid 带 code 不静默跳过；空 store 不建目录", slot_candidates_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    p = leaf(scsub, "candidate-select", "写 op：显式选定一个候选（别名 select）→ 必须 --confirm + 具名人类 --by/--by-json + 非空 --reason（缺→NF-SCS-006 exit 1 零写）+ candidate_id 必须存在于 set（不存在→NF-SCS-005 零写）；首次写 selection{candidate_id,candidate_digest,by human,at,reason,previous:null,selection_digest} 并置 current_selection/selection_status=selected；改选另一个追加新记录（previous=旧 selection_digest，history 保留旧选，current 更新，其他候选不删）；重选当前同一 id 幂等 already=true written=false changed=false；不自动选最高分", slot_candidates_cmd.cmd_select)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("set", nargs="?", metavar="scs_...", help="候选集合 id（写操作只接受 set id）")
    p.add_argument("--set", dest="set_opt", default=None, metavar="scs_...", help="候选集合 id（等同位置参数）")
    p.add_argument("--candidate", "--candidate-id", dest="candidate", required=True, metavar="sc_...", help="要选定的候选 id（必须存在于该 set）")
    p.add_argument("--confirm", action="store_true", help="显式确认选择（缺→NF-SCS-006 exit 1 零写）")
    p.add_argument("--reason", default=None, help="显式选择原因（非空；缺/空→NF-SCS-006 零写）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类选择者（必填；机器/模型/自动身份拒绝 NF-SCS-006）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="human principal 对象 {id,kind:'human',name,role?}（与 --by 二选一）")
    p.add_argument("--at", default=None, help="选择时间戳（缺省 UTC now）")

    # ---------------------------------------------------------------- tbd-draft (V7-18)
    tbp = sub.add_parser("tbd-draft", help="V7-18 空槽草稿（TBD，nf-tbd-draft/1）：从 nf-tbd-template/1 模板 + 部分值创建草稿——未填槽 state=tbd/value=null/placeholder='[TBD:<slot>]' 在 rendered_text 明文可见，draft=true/status=draft，缺槽列入 missing_slots；空字符串/纯空白/含 [TBD: 的值拒绝（不能伪装 filled）。gate：任一 tbd 或未 finalize → deliverable=false/blocked=true + missing_slots/reason/fix；全部 filled 后仍需显式 finalize（--confirm + 具名人类 --by + 非空 --reason）→ draft=false/status=finalized 才 deliverable=true，并附 V7-08 delivery-receipt 清单（manifest_interface_checked 真实核对，不签发回执）。fill 一次一槽、增量只重渲染该槽 token（其余槽值/渲染段不变，返回 incremental 证据），revision+1/history 追加；reopen 回 draft 保留历史；tamper→NF-TBD-003 exit 3。纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-18 空槽草稿（TBD）nf-tbd-draft/1：create|show|fill|gate|finalize|reopen|verify")
    _add_json_flag(tbp)
    tbp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（tbd-drafts/ tbd-templates/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    tbsub = tbp.add_subparsers(dest="tbd_draft_cmd", required=True, parser_class=NfParser)

    p = leaf(tbsub, "create", "写 op：从草稿 {template,values?}（--file/位置参数 draft.json，或 --template + --values）创建 nf-tbd-draft/1 到 <root>/tbd-drafts/<tbd_id>.json + <id>.rendered.txt；template 可为内联 nf-tbd-template/1 {id,body,slots[{name,required}]} 或 {ref: root 相对模板文件}；未给值/值为 null 的槽 state=tbd、value=null、placeholder=[TBD:<slot>] 且渲染稿明文可见；空字符串/纯空白/含 [TBD: 或坏值/未知槽/模板非法一律拒（NF-TBD-001/002，零写）；--by 必须具名人类（NF-TBD-006）；id=tbd_<digest(seed)[:16]> 确定；同内容重复 create 幂等 already=true 不重写，异内容同 id → NF-TBD-008；返回 action 结果（slots/rendered_text/gate）", tbd_draft_cmd.cmd_create)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("draft_file", nargs="?", metavar="draft.json", help="草稿 {template,values?} 文件路径（等同 --file；也可 - 读 stdin）")
    p.add_argument("--file", "--draft", dest="file", default=None, metavar="FILE", help="草稿 JSON 文件路径（与位置参数二选一；- 为 stdin）")
    p.add_argument("--template", default=None, metavar="FILE|JSON", help="模板：内联 JSON / {ref: root 相对路径} / 文件路径 / @file（替代草稿文件，可与 --values 配）")
    p.add_argument("--values", default=None, metavar="FILE|JSON", help="部分值 {槽名: 非空字符串|null}（文件路径 / @file / 内联 JSON；省略=全部 TBD）；配 --template 用")
    p.add_argument("--by", default=None, metavar="HUMAN", help="创建者具名人类（必填；机器/模型/自动身份拒绝 NF-TBD-006）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="创建者 human principal 对象 {id,kind:'human',name,role?}（与 --by 二选一）")
    p.add_argument("--at", default=None, help="创建时间戳（缺省 UTC now；确定性/幂等测试可给固定值）")

    def _tbd_read_args(pp):
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        pp.add_argument("target", nargs="?", metavar="tbd_...|draft.json|-", help="draft id、草稿 JSON 文件路径，或 -（stdin）")
        pp.add_argument("--file", dest="file", default=None, metavar="JSON", help="草稿 JSON 文件路径（与位置参数二选一；- 为 stdin）")
        return pp

    p = leaf(tbsub, "show", "只读零写：复算完整性（closed schema/draft_digest/模板/槽状态/渲染复算/历史链/渲染产物；tamper→NF-TBD-003 exit 3）→ nf-tbd-draft-show/1 {draft_id,draft_digest,revision,document(nf-tbd-draft/1),gate(nf-tbd-draft-gate/1),verify(nf-tbd-draft-verify/1),show_digest}；TBD 占位在 rendered_text 明文可见、draft 标记/缺槽/历史可读；支持 id / 文件 / --file / -", tbd_draft_cmd.cmd_show)
    _tbd_read_args(p)

    p = leaf(tbsub, "gate", "只读零写：复算完整性 → 交付门 nf-tbd-draft-gate/1 {draft_id,draft_digest,revision,draft,status,deliverable,blocked,missing_slots,required_missing,optional_missing,reason,fix,delivery_manifest,delivery_receipt,gate_digest}；任一 state=tbd 或 draft=true（含全部 filled 但未显式 finalize）→ deliverable=false/blocked=true + 原因/修复；仅 finalized+draft=false+missing=[] → deliverable=true，附 delivery_manifest（V7-08 delivery_receipt 清单解析器按真实 .rendered.txt bytes 核对 manifest_interface_checked=true；gate 只读不签发回执 receipt_issued=false）", tbd_draft_cmd.cmd_gate)
    _tbd_read_args(p)

    p = leaf(tbsub, "verify", "只读零写：复算 closed schema/Schema 语义/template.digest/slots 与 missing_slots 一致/rendered_text 与 rendered_digest 重算/draft↔status 一致/history entry_digest+previous 链+每步槽值与渲染重算/draft_digest/渲染产物 .rendered.txt 字节 → nf-tbd-draft-verify/1 {verified,issues:[],checks,rendered_artifact,verify_digest}；任一不符→NF-TBD-003 exit 3 不自动修复；坏 JSON/额外字段同样拒绝", tbd_draft_cmd.cmd_verify)
    _tbd_read_args(p)

    p = leaf(tbsub, "fill", "写 op：只填/改一个槽（--slot 必须模板已定义，--value 必须非空真实字符串；空/纯空白/含 [TBD: → NF-TBD-002 零写；未知槽/坏值→NF-TBD-001；未知 id→NF-TBD-007）→ 仅重渲染该槽 token，其余槽值/渲染段字节不变（返回 incremental 证据：changes 列出各变化 render segment 的 before→after、literal_segments_unchanged/non_target_slots_unchanged=true、slots/rendered digest before→after）；state→filled、missing_slots 更新、revision+1、history 追加 fill（slot/old_value/new_value）；同值重填幂等 already=true 不写；finalized 后须先 reopen（否则 NF-TBD-005 零写）；tamper→NF-TBD-003", tbd_draft_cmd.cmd_fill)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("draft_id", nargs="?", metavar="tbd_...", help="草稿 id（写操作只接受 store 中的 id）")
    p.add_argument("--id", dest="id_opt", default=None, metavar="tbd_...", help="草稿 id（等同位置参数）")
    p.add_argument("--slot", required=True, metavar="NAME", help="要填/改的单个槽名（模板已定义）")
    p.add_argument("--value", required=True, metavar="TEXT", help="非空真实文本值（空/纯空白/含 [TBD: 拒；数值等非字符串经 CLI 均为字符串）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="操作者具名人类（必填；机器/模型/自动身份拒绝 NF-TBD-006）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="human principal 对象 {id,kind:'human',name,role?}（与 --by 二选一）")
    p.add_argument("--reason", default=None, help="可选原因（<=500 字符）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now）")

    p = leaf(tbsub, "finalize", "写 op：显式收尾（真实改名 draft-finalize）→ 必须 --confirm + 具名人类 --by/--by-json + 非空 --reason（缺→NF-TBD-006 exit 1 零写）；复算完整性后若仍有任一 state=tbd 空槽→NF-TBD-004 exit 3 零写（不把草稿标成品）；已 finalized 且无缺槽→幂等 already=true 不写；成功→draft=false/status=finalized/missing=[]/revision+1/history 追加 finalize（保留全部旧历史与槽值/rendered_text 不变）；gate 此后 deliverable=true 并给 delivery_manifest", tbd_draft_cmd.cmd_finalize)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("draft_id", nargs="?", metavar="tbd_...", help="草稿 id（写操作只接受 store 中的 id）")
    p.add_argument("--id", dest="id_opt", default=None, metavar="tbd_...", help="草稿 id（等同位置参数）")
    p.add_argument("--confirm", action="store_true", help="显式确认收尾（缺→NF-TBD-006 零写）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类收尾者（必填；机器/模型/自动身份拒）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="human principal 对象（与 --by 二选一）")
    p.add_argument("--reason", default=None, help="显式收尾原因（非空；缺/空→NF-TBD-006 零写）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now）")

    p = leaf(tbsub, "reopen", "写 op：把 finalized 稿件重新打开为 draft（必须 --confirm + 具名人类 --by/--by-json + 非空 --reason，缺→NF-TBD-006 零写）；仅 status=finalized 可 reopen（已是 draft→NF-TBD-005 零写）；成功→draft=true/status=draft/revision+1/history 追加 reopen，旧历史全部保留、槽值/rendered_text 不变，gate 重新 blocked（需再次显式 finalize）；之后可 fill 改值再 finalize", tbd_draft_cmd.cmd_reopen)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("draft_id", nargs="?", metavar="tbd_...", help="草稿 id（写操作只接受 store 中的 id）")
    p.add_argument("--id", dest="id_opt", default=None, metavar="tbd_...", help="草稿 id（等同位置参数）")
    p.add_argument("--confirm", action="store_true", help="显式确认重新打开（缺→NF-TBD-006 零写）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类操作者（必填；机器/模型/自动身份拒）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="human principal 对象（与 --by 二选一）")
    p.add_argument("--reason", default=None, help="显式 reopen 原因（非空；缺/空→NF-TBD-006 零写）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now）")

    # ---------------------------------------------------------------- run-replay (V7-19)
    rrp = sub.add_parser("run-replay", help="V7-19 运行重放（改一处再跑，nf-run-replay/1）：从真实已有 run（runs/ 下 nf-run/1 + 关联 plan.json + 槽位输入）只改一处 slot/param；校验 parent digest、exactly-one change、old 严格等于源当前值；用 V7-14/Rust 同源 artifact_for/step_inputs_digest 公式生成全新 child run（replayed-runs/<rr_...>/，带 parent_run_id/parent_run_digest/change/replay_id，原 run 与 artifacts 字节始终不变）；只读 diff old/new 输出/槽值字段/步骤摘要；promote 须 --confirm + 具名人类 --by(+--by-json) + 非空 --reason，写 append-only promotion 记录与 official-runs/<scope>.json 正式指针，旧 run/旧 promotion 保留可查，重复 promote 幂等，stale/tamper fail-closed；纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-19 运行重放 nf-run-replay/1：replay|show|list|diff|promote|verify")
    _add_json_flag(rrp)
    rrp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（runs/ run-replays/ replayed-runs/ run-promotions/ official-runs/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    rrsub = rrp.add_subparsers(dest="run_replay_cmd", required=True, parser_class=NfParser)

    def _rr_leaf(name: str, help_text: str, func):
        pp = leaf(rrsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _rr_leaf("replay", "写 op：从真实已有 run 只改一处创建重放 → <root>/run-replays/<rrp_...>.json + <root>/replayed-runs/<rr_...>/；--run <run_id|runs/...> 定位源（只读 <root>/runs 内 nf-run/1 completed，关联 plan.json 与 inputs.json/rebuild-source/inputs.json、result.md、Sxx/artifact.json、provenance 全部复算校验）；change 仅 {kind,path,old,new}：kind=slot 时 path=$.slot_values.<槽> old/new 须字符串且 old 严格等于源当前值（new 不同、非空），kind=param 时 path=$.steps[<idx>].params.<key> old 须严格等于源当前值；多 change/坏路径/旧值不符/no-op/digest 不符/gate 步/缺输入→NF-RRP-002/003 零写；成功新 replay id=rrp_<16hex> 确定性、child run id=rr_<16hex> 全新、child.run.json 带 parent_run_id/parent_run_digest/parent_path/replay_id/change；每步 artifact=debug_session.artifact_for(child plan_digest, effective step)（slot 仅注入消费槽步骤的 resolved inputs_digest，未消费步骤不变）；child result.md=源 result 的 old→new 确定性替换（occurrences 记录）；源 run 目录与 artifacts 字节始终不改；同 parent+change 重复 replay 幂等 already=true", run_replay_cmd.cmd_replay)
    p.add_argument("--run", required=True, metavar="RUN_ID|PATH", help="源 run：<root>/runs 下的 run_id 或 runs/... 相对路径/绝对路径（须在 root/runs 内）")
    p.add_argument("--change", default=None, metavar="FILE|JSON", help="单个 change 对象 {kind,path,old,new}（文件、@file 或内联 JSON）；与 --kind/--path/--old/--new 二选一")
    p.add_argument("--kind", choices=["slot", "param"], help="change 类型（配 --path/--old/--new）")
    p.add_argument("--path", default=None, metavar="PATH", help="change path：$.slot_values.<槽> 或 $.steps[<idx>].params.<key>")
    p.add_argument("--old", default=None, metavar="JSON|TEXT", help="旧值：严格 JSON（字符串用双引号/字符串字面量）或原始文本；须严格等于源当前值")
    p.add_argument("--new", default=None, metavar="JSON|TEXT", help="新值：严格 JSON 或原始文本；必须与 old 不同")
    p.add_argument("--parent-digest", dest="parent_digest", default=None, metavar="HEX64", help="可选：期望的源 run bundle digest；与真实源不符→NF-RRP-003 零写")
    p.add_argument("--by", default=None, metavar="NAME", help="replay 操作者（可选，缺省 user；字符串 <=120）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now；确定性测试用）")

    p = _rr_leaf("show", "只读零写：完整核验后显示 replay（document/change/parent/child 父链与 change/lineage/official 指针状态/promotions/verify）；tamper→NF-RRP-003，源 stale→NF-RRP-004，缺失→NF-RRP-005；校验任一失败不自动修复", run_replay_cmd.cmd_show)
    p.add_argument("replay_id", metavar="rrp_...", help="replay id（rrp_<16hex>）")

    p = _rr_leaf("list", "只读零写：扫 <root>/run-replays/*.json 与 <root>/official-runs/*.json 列摘要（id/parent_run_id/child_run_id/change/at/by/replay_digest；official scope/run_id/replay_id/promotion_id/previous_run_id/history_count）；每个 replay 都做完整校验，坏文件/stale/tamper 进 invalid* 带 code 不静默跳过；空 store 不建目录；--order 过滤", run_replay_cmd.cmd_list)
    p.add_argument("--order", default=None, metavar="ORDER_ID", help="可选：只列该 order_id 的 replay 与 official 指针")

    p = _rr_leaf("diff", "只读零写：新旧差异 nf-run-replay-diff/1：slot_changes/param_changes 给 path/old/new；outputs.result 给 old/new digest、changed、occurrences 与非 equal 文本块 text_diff（old_lines/new_lines）；outputs.steps.changed 只列受影响步骤的字段 path/old/new，unchanged_count 只计数不列；old/new outputs_digest；diff_digest 可复算；tamper/stale 拒绝", run_replay_cmd.cmd_diff)
    p.add_argument("replay_id", metavar="rrp_...", help="replay id")

    p = _rr_leaf("promote", "写 op（显式正式提升）：必须 --confirm + 具名人类 --by <人> 或 --by-json {id,kind:'human',name,role?} + 非空 --reason（缺/空/机器身份→NF-RRP-006 零写，门禁先于读）；先完整校验 replay/child 与源 parent.digest 未 stale，再核现有 official 指向的 run 未变；写 <root>/run-promotions/<rpm_...>.json（append-only）+ <root>/official-runs/<scope>.json 正式指针（scope=order_id 或 parent run_id；history 追加、旧 promotion/旧 run 保留）；同 replay 已是当前 official 重复 promote 幂等 already=true 不写；promote 另一 replay→previous_run_id=旧 official、旧 promotion 保留；改回旧 replay 追加新记录；stale/tamper 拒绝零写", run_replay_cmd.cmd_promote)
    p.add_argument("replay_id", metavar="rrp_...", help="replay id")
    p.add_argument("--confirm", action="store_true", help="显式确认提升为正式（缺→NF-RRP-006 零写）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类批准者（必填；机器/模型/自动身份拒）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="human principal 对象 {id,kind:'human',name,role?}（与 --by 二选一）")
    p.add_argument("--reason", default=None, help="显式提升原因（非空；缺/空→NF-RRP-006 零写）")
    p.add_argument("--at", default=None, help="时间戳（缺省 UTC now）")

    p = _rr_leaf("verify", "只读零写：强校验 nf-run-replay-verify/1——schema/replay_digest/parent bundle digest/parent run+plan+artifacts+provenance/child bundle digest/child lineage(parent_run_id,parent_run_digest,change,replay_id)/child plan+inputs/child artifacts 按 artifact_for 重算/child result/result/ outputs_digest/artifacts manifest/lineage/child_bundle_files(no extra)/official pointer/promotions；任一不符→NF-RRP-003 或 004 exit 3 零写、不自动修复；成功 verified=true issues=[] checks 全 true verify_digest 可复算", run_replay_cmd.cmd_verify)
    p.add_argument("replay_id", metavar="rrp_...", help="replay id")

    # ---------------------------------------------------------------- recipe-standoff (V7-20)
    rso = sub.add_parser("recipe-standoff", help="V7-20 多做法并排对照（nf-recipe-standoff/1）：同一订单同一 base inputs 的 >=2 套做法/运行结果并排对照步骤与输出（只摆事实 scoring=false/ranking=false，不评分不排名不自动选优）；每行（含 equal）带可回查 source_refs；显式 select（confirm+具名人类 by+reason）记录 selection 并追加 history/previous，其他备选保留；tamper→NF-RSO-003、stale→NF-RSO-004；纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-20 多做法并排对照 nf-recipe-standoff/1：create|show|list|compare|select|verify")
    _add_json_flag(rso)
    rso.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（runs/ replayed-runs/ recipes/ recipe-standoffs/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    rsosub = rso.add_subparsers(dest="recipe_standoff_cmd", required=True, parser_class=NfParser)

    def _rso_leaf(name: str, help_text: str, func):
        pp = leaf(rsosub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _rso_leaf("create", "写 op：从 draft {order_id?,alternatives:[{id,label,run,recipe}]}（位置参数 draft.json / --file / - stdin）读 >=2 个同订单同 base inputs 的备选：run 须 <root>/runs 下 completed nf-run/1 或 V7-19 <root>/replayed-runs 下 nf-run-replay-child/1（全量复算 run_digest/plan/inputs/artifact_for/outputs/provenance/bundle digest）；recipe 须 <root>/recipes 下真实 nf-recipe/1（id@version、id、recipes/...json 或 {id,version}）；核验摘要后逐步骤/输出/元数据对齐生成 comparison（每行含 equal 行均带 source_refs 可回查；只摆事实 scoring=false/ranking=false，不评分不排名不自动选）；id=rso_<确定性16hex> 写入 <root>/recipe-standoffs/<id>.json；同内容重复 create 幂等 already=true；不同单/重复 alt/同 run 重复/base inputs 不同/缺来源拒绝零写", recipe_standoff_cmd.cmd_create)
    p.add_argument("draft_file", nargs="?", metavar="draft.json", help="draft 文件路径 {order_id?,alternatives:[{id,label,run,recipe}]}；也可用 --file；- 读 stdin")
    p.add_argument("--file", "--draft", dest="file", default=None, metavar="FILE", help="draft JSON 文件路径（与位置参数二选一；- 为 stdin）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="创建者具名人类（必填；缺/机器身份→NF-RSO-006 零写）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="human principal 对象 {id,kind:'human',name,role?}（与 --by 二选一）")
    p.add_argument("--at", default=None, help="创建时间戳（缺省 UTC now；确定性测试可给固定值）")

    p = _rso_leaf("show", "只读零写：完整核验后显示 standoff（记录原样 + verify 结果）→ nf-recipe-standoff-show/1；tamper→NF-RSO-003，来源 stale→NF-RSO-004，缺失→NF-RSO-005", recipe_standoff_cmd.cmd_show)
    p.add_argument("standoff_id", metavar="rso_...", help="standoff id（rso_<16hex>）")

    p = _rso_leaf("list", "只读零写：扫 <root>/recipe-standoffs/*.json 列摘要（id/order/columns/rows/different/selection_status/selected_alt/history/by/at）；每个记录做完整校验，坏文件/stale/tamper 进 invalid 带 code 不静默跳过；空 store 不建目录", recipe_standoff_cmd.cmd_list)

    p = _rso_leaf("compare", "只读零写：复算核验后输出并排对照视图 nf-recipe-standoff-compare/1：columns（按 draft 顺序稳定）+ rows（逐元数据/recipe/run/步骤字段/输出）；每行 values per alt、equal、diff（value/text/missing/unresolved）、status、source_refs（alt/run_id/step/path/pointer/file_digest/value_digest）；明确 scoring=false/ranking=false 无分数无排名无最高分；不自动选择", recipe_standoff_cmd.cmd_compare)
    p.add_argument("standoff_id", metavar="rso_...", help="standoff id（rso_<16hex>）")

    p = _rso_leaf("select", "写 op（显式选一套）：必须 --confirm + 具名人类 --by/--by-json + 非空 --reason（缺/空/机器身份→NF-RSO-006 exit 1 零写）；alt 必须存在于 alternatives（不存在→NF-RSO-005 零写）；先完整核验（tamper 003/stale 004 零写）；追加 selection{alt_id,alt_digest,by human,at,reason,previous:null|旧 selection_digest,selection_digest} 与 history；重选当前同一 alt 幂等 already=true written=false changed=false 字节不变；改选另一 alt 追加新记录（previous 链、旧选保留、其他备选全部保留）；不自动选优", recipe_standoff_cmd.cmd_select)
    p.add_argument("standoff_id", metavar="rso_...", help="standoff id（rso_<16hex>）")
    p.add_argument("--alt", "--alt-id", dest="alt_id", required=True, metavar="ALT_ID", help="要选定的备选 id（必须存在于该 standoff 的 alternatives）")
    p.add_argument("--confirm", action="store_true", help="显式确认选择（缺→NF-RSO-006 exit 1 零写）")
    p.add_argument("--reason", default=None, help="显式选择原因（非空；缺/空→NF-RSO-006 零写）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类选择者（必填；机器/模型/自动身份拒绝 NF-RSO-006）")
    p.add_argument("--by-json", dest="by_json", default=None, metavar="JSON", help="human principal 对象 {id,kind:'human',name,role?}（与 --by 二选一）")
    p.add_argument("--at", default=None, help="选择时间戳（缺省 UTC now；确定性测试可给固定值）")

    p = _rso_leaf("verify", "只读零写：强校验 nf-recipe-standoff/1——closed schema/standoff_digest/id 派生/scoring=false/ranking=false/alternatives 与当前 run(bundle digest+全量重算)+recipe 一致/comparison 逐行重算一致/每个 source_ref 实际解析(file_digest+pointer+value_digest)/selection 与 history(previous 链+alt 在 alternatives+alt_digest+human by)/scoring/ranking；任一不符 tamper→NF-RSO-003 或 stale→NF-RSO-004 exit 3 零写不自动修复；成功 verified=true issues=[] checks 全 true verify_digest 可复算", recipe_standoff_cmd.cmd_verify)
    p.add_argument("standoff_id", metavar="rso_...", help="standoff id（rso_<16hex>）")

    # ---------------------------------------------------------------- failure-diagnose (V7-21)
    fdp = sub.add_parser("failure-diagnose", help="V7-21 失败诊断（nf-failure-diagnosis/1）：从真实 V7-14 debug_session 的 failed 步骤只读提取 failed_step/failure{class,missing,expected,actual,path}/当时 inputs+params+slots 快照/基于真实 code+message 的 suggestions/object_refs（debug_session:<id>#<pointer> 可解析）/copy_text/retry（只生成命令不自动执行）；分类只依据记录，证据不足→unknown 不编造；来源改/缺失→stale NF-FD-004，诊断或来源 tamper→NF-FD-003；纯 Python CLI，未接 Rust op/MCP/Studio", description="V7-21 失败诊断 nf-failure-diagnosis/1：diagnose|show|list|verify|execute|retry")
    _add_json_flag(fdp)
    fdp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（debug-sessions/ 与 failure-diagnoses/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    fdsub = fdp.add_subparsers(dest="failure_diagnose_cmd", required=True, parser_class=NfParser)

    def _fd_leaf(name: str, help_text: str, func):
        pp = leaf(fdsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _fd_leaf("diagnose", "写 op（只新增诊断文件）：--session <dbg_...> 读 <root>/debug-sessions/<id>.json 真实失败会话（严格 JSON/closed schema/debug_digest/源计划新鲜度全过；无 failed 步骤→NF-FD-002 拒绝；缺失→005；坏源/tamper→003；stale→004）；提取 failed_step{id,index,name,attempt}、failure{code,message,class:missing_input|invalid_schema|invalid_input|timeout|unknown,class_basis,missing[],expected,actual,path,fix}、context{当时 inputs 快照/params/slots 全量快照及 digest}、suggestions（missing_input→补槽 edit 命令；invalid_*→按记录 path/期望修正；timeout→重试+缩小；unknown→只读查看+不编造）、object_refs、copy_text、retry；id=fd_<确定性16hex> 写 <root>/failure-diagnoses/<id>.json（canonical）；同源重复 diagnose 幂等 already=true；同 id 异内容→NF-FD-006 拒绝覆盖；不改源、不执行 retry；--copy 只输出可复制文本", failure_diagnosis_cmd.cmd_diagnose)
    p.add_argument("--session", "--session-id", dest="session_id", required=True, metavar="dbg_...", help="真实 V7-14 debug 会话 id（<root>/debug-sessions/<id>.json，须含 status=failed 步骤）")
    p.add_argument("--copy", action="store_true", help="human 模式只输出 copy_text（便于复制）")

    p = _fd_leaf("show", "只读零写：完整核验（closed schema/diagnosis_digest/id/source digest/按来源重算/copy_text/object_refs）后显示 nf-failure-diagnosis-show/1 {id,diagnosis_digest,diagnosis 原样,copy_text,verify,show_digest}；tamper→NF-FD-003 exit 3，来源 stale/缺失→NF-FD-004 exit 3，诊断不存在→NF-FD-005 exit 2；--copy 只输出 copy_text", failure_diagnosis_cmd.cmd_show)
    p.add_argument("diagnosis_id", metavar="fd_...", help="诊断 id（fd_<16hex>）")
    p.add_argument("--copy", action="store_true", help="human 模式只输出 copy_text（便于复制）")

    p = _fd_leaf("list", "只读零写：扫 <root>/failure-diagnoses/*.json 列摘要（source/step/failure class+code/retry/suggestions_count/digest）；每个记录完整核验，坏文件/tamper/stale 进 invalid 带 code 不静默跳过；空 store 不建目录", failure_diagnosis_cmd.cmd_list)

    p = _fd_leaf("verify", "只读零写：强校验 nf-failure-diagnosis/1——closed schema/diagnosis_digest/id 确定性派生/source 文件 sha256 与 digest 一致（变化→stale 004）/来源 debug 会话 debug_digest+源计划新鲜度/按当前来源重新构建诊断逐字段一致/context+suggestions+retry 一致/copy_text 重算 parity/每个 object_ref 实际解析到 debug_session 的 session/step/error/inputs/params/slot_values/history JSON Pointer；任一不符 tamper→NF-FD-003 或 stale→NF-FD-004 exit 3 零写、不自动修复；成功 verified=true issues=[] checks 全 true verify_digest 可复算", failure_diagnosis_cmd.cmd_verify)
    p.add_argument("diagnosis_id", metavar="fd_...", help="诊断 id（fd_<16hex>）")

    p = _fd_leaf("execute", "写（须 --confirm；真实执行，非 echo）：execute <fd_...> (--slot NAME=JSON ... | --params JSON) --confirm → 先 _check_diagnosis 完整核验（tamper 003/stale 004/缺失 005 零写）；仅当 failure 诊断有可用修复建议（provide_slot/fix_schema/fix_input/reduce_scope）才允许；missing_input 只允许 --slot 且名字必须是 failure.missing 列出的缺失槽位、不接受 --params；然后真实调用 V7-14 debug_session.edit_session(root, source.id, at=failed_step.id, params, slots, confirm=True) 重设该步并立即重走一次（真实状态机/attempt+1/history 保留旧 attempt）；结果即 nf-debug-session-operation/1；debug_session 失败按原错误码（如 NF-DBG-007 已记 failed attempt）；旧诊断随会话字节变化而 stale", failure_diagnosis_exec_cmd.cmd_execute)
    p.add_argument("diagnosis_id", metavar="fd_...", help="当前有效的 failure diagnosis id")
    p.add_argument("--slot", action="append", default=None, metavar="NAME=JSON", help="可重复：修正的槽位真实值（JSON；missing_input 必填且仅限 failure.missing）")
    p.add_argument("--params", default=None, metavar="JSON", help="修正后的完整 params JSON 对象（内联 JSON/@文件/路径/- 从 stdin；由用户提供）")
    p.add_argument("--confirm", action="store_true", help="显式确认真实修改调试会话并重走该步（缺→NF-FD-001 零写）")

    p = _fd_leaf("retry", "写（须 --confirm；真实执行，非 echo）：retry <fd_...> --confirm → _check_diagnosis 核验当前有效；仅当 diagnosis.retry.available=true（timeout/unknown 且会话 active 且 cursor 指向失败步）才真实调用 V7-14 debug_session.step_session(root, source.id, confirm=True) 重试该步一次（attempt+1、旧失败记录保留 history，不保证成功；失败沿用 debug_session 错误码/结果）；不可重试（missing_input/invalid_schema/invalid_input/aborted/completed）→NF-FD-002 零写；结果即 nf-debug-session-operation/1；旧诊断随会话字节变化而 stale", failure_diagnosis_exec_cmd.cmd_retry)
    p.add_argument("diagnosis_id", metavar="fd_...", help="当前有效的 failure diagnosis id")
    p.add_argument("--confirm", action="store_true", help="显式确认真实重试失败步骤（缺→NF-FD-001 零写）")

    # ---------------------------------------------------------------- human-log (V7-22)
    hlp = sub.add_parser("human-log", help="V7-22 人话日志（nf-human-log/1）：从真实来源（V7-10 order timeline 的真实订单事件 / V7-14 debug session 的真实 history）只读生成一条事件一句人话 {seq,at,who,kind,what,used[],next?,details_ref,related_refs[]}——何时/谁/做了什么/用了哪些对象/基于真实状态的下一步；对象/时间/人取自真实记录（缺→null，不编造）；details_ref 带 path+JSON Pointer+canonical digest 可展开可复算（show --expand）；默认对人读输出脱敏（Authorization/Bearer/api_key/token/password/secret/查询串敏感值/敏感键→***），源文件只读不改；human_log_digest/id 确定性可复算；export --out <新目录|.zip> --confirm 写诊断包 manifest+log.json+README.md(+source-summary) 逐文件 sha256+manifest_digest，verify 支持 live/快照/--pack，tamper→NF-HL-003、stale→NF-HL-004、越界→NF-HL-007；纯 Python CLI/模块，未接 Rust op/MCP/Studio", description="V7-22 人话日志 nf-human-log/1：show|export|verify|list（默认人话、可展开细节、可导出诊断包、不泄密钥）")
    _add_json_flag(hlp)
    hlp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（orders/、debug-sessions/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    hlsub = hlp.add_subparsers(dest="human_log_cmd", required=True, parser_class=NfParser)

    def _hl_leaf(name: str, help_text: str, func):
        pp = leaf(hlsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _hl_leaf("show", "只读零写：show <po_...|dbg_...> [--kind <k>]... [--limit N] [--expand|--details] [--copy] → nf-human-log-show/1 {schema,id,human_log_digest,document(nf-human-log/1),expand,expanded[{seq,refs[{role,kind,path,pointer,digest,code,message,verified,resolved}]}],checks,refs_checked,show_digest}；默认 human 输出简洁人话（每条：何时·谁·做了什么·用了哪些对象·下一步），--expand 才展开原始技术 details（path#pointer+digest+code/message+已脱敏的 source 对象），--copy 只输出 copy_text；--kind 可重复/逗号分隔（timeline kind + debug_*），--limit N 在 kind 过滤后保留最近 N 条并重排 seq；来源变化则 digest/id 变；来源坏/缺→NF-HL-005/002；纯 Python", human_log_cmd.cmd_show)
    p.add_argument("target", metavar="po_...|dbg_...", help="真实来源 id：po_... 生产单（V7-10 timeline）或 dbg_... 调试会话（V7-14 history）")
    p.add_argument("--kind", action="append", default=None, metavar="KIND", help="只看某类事件（可重复或逗号分隔）；例如 --kind run --kind delivered")
    p.add_argument("--limit", type=int, default=None, metavar="N", help="只保留最近 N 条（kind 过滤后从后取，seq 1 基重排）")
    p.add_argument("--expand", "--details", dest="expand", action="store_true", help="展开每条原始技术细节（details_ref/related_refs 的 path+pointer+digest 解析，resolved 已脱敏）")
    p.add_argument("--copy", action="store_true", help="human 模式只输出 copy_text（已脱敏，不含技术细节）")

    p = _hl_leaf("export", "写（必须 --confirm + 显式 --out）：把当前来源的人话日志导出为只读诊断包 —— <out>/ 或 <out>.zip 含 manifest.json + log.json + README.md (+ --with-source-summary 的 source-summary.json)；每文件 sha256/bytes、manifest_digest、pack_id 可复算；manifest.redactions 报告 count/report/leak_scan(findings=0)；默认已脱敏，pack 任何文本残留敏感值则拒绝导出；--out 必须是数据根之外的新目录/.zip（已存在/在 root 内/含 .. → NF-HL-006 零写），不覆盖、不改源；写后立即 --pack 自验，verified=true；结果 nf-human-log-export/1", human_log_cmd.cmd_export)
    p.add_argument("target", metavar="po_...|dbg_...", help="真实来源 id（po_... 生产单 / dbg_... 调试会话）")
    p.add_argument("--out", default=None, metavar="DIR|ZIP", help="新输出目录或 .zip 路径（必须在来源数据根之外且不存在）")
    p.add_argument("--kind", action="append", default=None, metavar="KIND", help="导出前只看某类事件（同 show --kind）")
    p.add_argument("--limit", type=int, default=None, metavar="N", help="只导出最近 N 条（同 show --limit）")
    p.add_argument("--with-source-summary", action="store_true", help="额外写 source-summary.json（来源摘要/过滤/条目 what+next/来源 issues，已脱敏）")
    p.add_argument("--confirm", action="store_true", help="显式确认写诊断包到 --out（缺→NF-HL-006 零写）")

    p = _hl_leaf("verify", "只读零写强校验：verify <po_...|dbg_...> [--kind/--limit]（live 重新生成并对照）| verify --file <log.json>（快照自洽+与当前来源重算对照：来源变/缺→NF-HL-004 stale，快照被改→NF-HL-003）| verify --pack <目录|zip>（自包含：manifest schema/manifest_digest/逐文件 sha256+bytes/文件集合/log.json 的 human_log_digest+copy_text+脱敏残留扫描/README parity/manifest↔log 一致/路径穿越与 symlink→NF-HL-007）→ nf-human-log-verify/1 {schema,verified:true,issues:[],id,mode:live|snapshot|pack,human_log_digest,source_digest,entries_checked,refs_checked,redaction_count,checks{全 true},verify_digest}；任一不符 fail-closed 零写、不自动修复", human_log_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="po_...|dbg_...|log.json", help="来源 id（live）或人话日志快照 .json 路径")
    p.add_argument("--file", default=None, metavar="log.json", help="人话日志快照 JSON（nf human-log show --json 的 document）")
    p.add_argument("--pack", default=None, metavar="DIR|ZIP", help="export 生成的诊断包目录或 .zip")
    p.add_argument("--kind", action="append", default=None, metavar="KIND", help="仅 live verify 的 kind 过滤")
    p.add_argument("--limit", type=int, default=None, metavar="N", help="仅 live verify 的最近 N 条过滤")

    p = _hl_leaf("list", "只读零写：扫 <root>/orders/po_*.json 与 <root>/debug-sessions/dbg_*.json 列出可用真实来源（订单 id+标题[脱敏]/调试会话 id+status）→ nf-human-log-list/1 {schema,orders,sessions,count,list_digest}；空 root 返回空列表且不建目录", human_log_cmd.cmd_list)

    # ---------------------------------------------------------------- param-snippet (V7-23)
    psn = sub.add_parser("param-snippet", help="V7-23 带参片段库（nf-param-snippet/1）：共享片段声明 params[{name,required,type,default?}] + body（{{param}} 占位 / {{>child key=value}} 嵌套调用）；create|update|show|list|render|expand|insert|export|verify|references。render/expand 给值递归展开为最终文本，值只当数据、绝不二次解析（含 {{ / }} 的值直接拒绝）；缺必填/未知参数/类型错逐条 path+missing+hint 且零写不出半成品；嵌套缺子片段/缺参/超深/循环（精确链 A -> B -> A）报错零写；update 需 --confirm（可选 --revision 乐观锁）追加新版本、保留旧版本文件与 history；父片段只存子片段引用、子片段更新后所有父下次 render/expand/export 自动取新内容；export --confirm --out 受控目录 <root>/snippet-exports/...（manifest.json+expansion.json+sources.json+text.txt，展开文本无 {{/}} 残留、带 trace/used/digests），旧 export 原样保留、自包含 verify（含按冻结 sources 重放展开），源更新后默认 verify 仍自包含通过且 stale=true，--current 报 stale；tamper 一律 fail-closed；insert 写 <root>/snippet-inserts/ 受控新文件。纯 Python CLI/模块，未接 Rust op/MCP/Studio", description="V7-23 带参片段库 nf-param-snippet/1：create|update|show|list|render|expand|insert|export|verify|references（共享、带参、嵌套、循环检测、一处改处处改、展开导出可验）")
    _add_json_flag(psn)
    psn.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（<root>/param-snippets/ 与 snippet-exports/ 所在；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    pssub = psn.add_subparsers(dest="param_snippet_cmd", required=True, parser_class=NfParser)

    def _ps_leaf(name: str, help_text: str, func):
        pp = leaf(pssub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _ps_leaf("create", "写（同内容幂等）：create --file <snippet.json|-> 仅接受 {schema?,name,params?,body}；params 项 {name,required,type,default?}（type=string|integer|boolean；required=true 不得有 default；默认值不得含 {{ 或 }}）；body 只支持 {{param}}（必须是已声明参数）与 {{>child key=val ...}}（child=snp id 或 name；val=不带空格的裸字面量/单双引号字面量/{{parent_param}} 转发）；id=snp_<digest(name) 16hex> 确定性、rev=1；写 <root>/param-snippets/<id>.json canonical + versions/<id>/v1.json；同名异内容→NF-PSN-010 零写；自循环/可达循环→NF-PSN-005 精确链零写 → nf-param-snippet-create/1", param_snippet_cmd.cmd_create)
    p.add_argument("--file", required=True, metavar="JSON", help="片段输入 JSON（{name,params?,body[,schema]}；- 读 stdin）")
    p.add_argument("--by", default="user", metavar="WHO", help="首版 history.by（默认 user；非空 1..80 字符）")

    p = _ps_leaf("update", "写（必须 --confirm；可选 --revision <N> 乐观锁）：update <id|name> --file <patch.json> [--revision N] --confirm [--by WHO]；patch 仅接受 params 和/或 body（不支持改名）；与当前 revision 不符→NF-PSN-007 stale 零写；无变化幂等 already=true；有变化 revision+1 追加 history（revision/by/changed/previous_digest 链）并保留旧 versions/<id>/vN.json 与旧 current 字节；父片段不复制正文，下次 render/expand/export 自动取新内容 → nf-param-snippet-update/1", param_snippet_cmd.cmd_update)
    p.add_argument("target", metavar="SNIPPET", help="snp_<16hex> 或片段 name")
    p.add_argument("--file", required=True, metavar="JSON", help="patch JSON：{params? , body?}（- 读 stdin）")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="期望当前 revision（不符→stale NF-PSN-007 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入新版本（缺→NF-PSN-010 零写）")
    p.add_argument("--by", default="user", metavar="WHO", help="本次 update 的 history.by（默认 user）")

    p = _ps_leaf("show", "只读零写：show <id|name> [--revision N] 完整校验存储（closed 记录/digest/id/history 链/versions 当前与历史）→ nf-param-snippet-show/1 {snippet,requested_revision,current_revision,history,versions,checks,missing_children,show_digest}；--revision N 取保留的旧版本（旧版本仍可读）", param_snippet_cmd.cmd_show)
    p.add_argument("target", metavar="SNIPPET", help="snp_<16hex> 或片段 name")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="查看指定旧版本（1..current）")

    p = _ps_leaf("list", "只读零写：list 扫 <root>/param-snippets/*.json 逐条完整校验列出 {id,name,revision,param_count,reference_count,snippet_digest}；坏/被改文件进 invalid（带 code/message，不静默跳过）；空 root 返回空列表且不建目录 → nf-param-snippet-list/1", param_snippet_cmd.cmd_list)

    p = _ps_leaf("render", "只读零写：render <id|name> [--values JSON|@file|-] [--param NAME=VALUE]... 给根参数值→递归展开（含嵌套默认/转发）→ nf-param-snippet-expansion/1 {root,values,provided,defaults_used,missing:[],unknown:[],type_errors:[],text,unresolved:[],trace[{seq,snippet_id,name,revision,snippet_digest,depth,parent_seq,call_path,values,args,defaults_used,unused_params,output_digest,children}],used,node_count,depth,params_digest,text_digest,expansion_digest}；human 模式只输出最终文本；缺必填→NF-PSN-002（result.missing/missing_details/hint，零写、text=null）；未知参数→NF-PSN-003；类型错→NF-PSN-004；缺子片段/超深→NF-PSN-006；循环→NF-PSN-005 精确链；值含 {{/}} 拒绝注入（NF-PSN-001）", param_snippet_cmd.cmd_render)
    p.add_argument("target", metavar="SNIPPET", help="snp_<16hex> 或片段 name")
    p.add_argument("--values", default=None, metavar="JSON|@file|-", help="根参数 JSON 对象（严格类型：string/integer/boolean），或 @文件 / - stdin")
    p.add_argument("--param", action="append", default=None, metavar="NAME=VALUE", help="单个参数（可重复；integer/boolean 按声明类型解析；与 --values 重复→NF-PSN-001）")

    p = _ps_leaf("expand", "同 render 的展开（JSON 相同 nf-param-snippet-expansion/1，含完整 trace/used/digest）；human 模式额外打印逐节点 trace（seq/depth/snippet/values/defaults）与最终文本；--copy 只输出最终文本", param_snippet_cmd.cmd_expand)
    p.add_argument("target", metavar="SNIPPET", help="snp_<16hex> 或片段 name")
    p.add_argument("--values", default=None, metavar="JSON|@file|-", help="根参数 JSON 对象（同 render --values）")
    p.add_argument("--param", action="append", default=None, metavar="NAME=VALUE", help="单个参数（可重复，同 render --param）")
    p.add_argument("--copy", action="store_true", help="human 只输出最终文本")

    p = _ps_leaf("insert", "写（必须 --confirm + 受控 --out）：insert <id|name> --values... --out <相对路径> --confirm；完整展开（任何缺参/循环/注入等错误零写）后把最终文本原样写入 <root>/snippet-inserts/ 下的新文件（--out 简单名自动加 snippet-inserts/ 前缀；禁止绝对/盘符/../反斜杠/符号链接/越界）；已存在且字节相同→幂等 already=true，已存在内容不同→NF-PSN-010 拒绝覆盖；片段更新后旧插入文件保留，新内容用新 --out → nf-param-snippet-insert/1", param_snippet_cmd.cmd_insert)
    p.add_argument("target", metavar="SNIPPET", help="snp_<16hex> 或片段 name")
    p.add_argument("--values", default=None, metavar="JSON|@file|-", help="根参数 JSON 对象（同 render --values）")
    p.add_argument("--param", action="append", default=None, metavar="NAME=VALUE", help="单个参数（可重复，同 render --param）")
    p.add_argument("--out", default=None, metavar="REL", help="受控相对输出路径（位于 snippet-inserts/ 下，新文件）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 --out（缺→NF-PSN-010 零写）")

    p = _ps_leaf("export", "写（必须 --confirm + 受控 --out）：export <id|name> --values... --out <相对路径> --confirm；完整展开后把只读快照写 <root>/snippet-exports/<dir>/：manifest.json+expansion.json+sources.json+text.txt（canonical；逐文件 sha256/bytes；manifest_digest/export_id 可复算；sources 为冻结片段副本仅供自包含校验；最终文本无 {{/}} 残留且 unresolved=[]，带 trace/used/params_digest/text_digest/expansion_digest）；--out 简单名自动加 snippet-exports/ 前缀，禁止绝对/盘符/../反斜杠/符号链接/越界，已存在同内容幂等、异内容拒绝覆盖；写后立即自验 verified=true；旧 export 永不改写 → nf-param-snippet-export/1", param_snippet_cmd.cmd_export)
    p.add_argument("target", metavar="SNIPPET", help="snp_<16hex> 或片段 name")
    p.add_argument("--values", default=None, metavar="JSON|@file|-", help="根参数 JSON 对象（同 render --values）")
    p.add_argument("--param", action="append", default=None, metavar="NAME=VALUE", help="单个参数（可重复，同 render --param）")
    p.add_argument("--out", default=None, metavar="REL", help="受控相对输出目录（位于 snippet-exports/ 下，新目录）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 --out（缺→NF-PSN-010 零写）")

    p = _ps_leaf("verify", "只读零写：verify <snp id|name | pex_<16hex> | 导出目录 | manifest.json> [--current]；live：完整重算 snippet 存储（closed/digest/id/history/versions/引用一致性/无环）；export：自包含校验 manifest_digest/文件集合/逐文件 sha256+bytes/expansion_digest/text 无 {{/}}/sources 记录/按冻结 sources 重放展开与 expansion.json 逐字段一致，并报告 sources 对当前 live 是否仍一致（stale）；默认快照完整性通过 verified=true（源更新后仍可验、stale=true）；--current 且 stale→NF-PSN-007 exit 3 零写；任何篡改→NF-PSN-008 exit 3 零写、不自动修复 → nf-param-snippet-verify/1", param_snippet_cmd.cmd_verify)
    p.add_argument("target", metavar="TARGET", help="片段 id/name（live）或导出 id/导出目录/manifest.json（export 快照）")
    p.add_argument("--current", action="store_true", help="verify 导出时要求冻结 sources 仍等于当前 live（源更新/缺失→stale NF-PSN-007 exit 3）")

    p = _ps_leaf("references", "只读零写：references <id|name> 扫描库中所有片段（逐条校验，坏文件进 invalid）→ nf-param-snippet-references/1 {target,children[{snippet_id,name,revision,snippet_digest,exists}],missing_children,direct_parents[{snippet_id,name,revision,snippet_digest}],transitive_parents,invalid,count,references_digest}；用于看一处改会波及哪些父/引用者（父只存引用不复制正文）", param_snippet_cmd.cmd_references)
    p.add_argument("target", metavar="SNIPPET", help="snp_<16hex> 或片段 name")

    # ---------------------------------------------------------------- shared-block (V7-24)
    shb = sub.add_parser("shared-block", help="V7-24 跨文档共享块（nf-shared-block/1 + use registry + notifications）：共享库块（id/title/body/revision/digest/history/versions）可被多个文档/订单以 use 引用；use 绑定 id、target{kind document|order,id,path,pointer}（登记时真实解析目标文件定位并记 target_digest）、mode latest|pinned（跟最新/锁版本 pinned_revision+pinned_digest）、created_by/at、use_digest；update --confirm（可选 --revision 乐观锁）追加新 revision、旧版本/history 保留；latest use 解析新版本、pinned use 仍解析旧版本；refs 列出全部引用方（doc/order/mode/当前解析 revision）；notify --confirm 生成不可变通知事件（受影响 latest uses old->new、pinned unaffected、at/by/reason/registry_digest；同 block+new_revision+registry 幂等）；目标文档/订单绝不自动改写；tamper/stale fail-closed。纯 Python CLI/模块，未接 Rust op/MCP/Studio", description="V7-24 跨文档共享块 nf-shared-block/1：create|update|show|list|use|refs|resolve|notify|notifications|notification|verify（共享块、多文档/订单引用、latest/pinned、变更通知与影响、tamper/stale）")
    _add_json_flag(shb)
    shb.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 shared-blocks/、shared-block-uses/、shared-block-notifications/ 与真实目标文档/订单；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    shbsub = shb.add_subparsers(dest="shared_block_cmd", required=True, parser_class=NfParser)

    def _sb_leaf(name: str, help_text: str, func):
        pp = leaf(shbsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _sb_leaf("create", "写（同 title+body 幂等）：create --file <block.json|-> 仅接受 {schema?,title,body}；id=sbl_<digest({kind:'nf-shared-block/1',title})[:16]>；写 shared-blocks/<id>.json canonical + shared-blocks/versions/<id>/v1.json；同 title 异 body→NF-SB-004 零写 → nf-shared-block-create/1", shared_block_cmd.cmd_create)
    p.add_argument("--file", required=True, metavar="JSON", help="共享块输入 JSON {title,body[,schema]}（- 读 stdin）")
    p.add_argument("--by", default=None, metavar="WHO", help="首版 history.by（默认 user）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="首版 history.at（缺省当前 UTC；两副本确定性可传固定值）")

    p = _sb_leaf("update", "写（必须 --confirm；可选 --revision 乐观锁）：update <id|title> --file <patch.json> [--revision N] --confirm [--by WHO] [--reason R] [--at T]；patch 仅接受 {body}（title/id 不可改）；--revision 不符→NF-SB-005 零写；同 body 幂等 already=true 不涨版；有变化 revision+1 追加 history（revision/previous_digest/by/at/changed/reason），旧版本文件保留；改前先完整校验 uses/targets；不修改任何目标文档/订单 → nf-shared-block-update/1", shared_block_cmd.cmd_update)
    p.add_argument("target", metavar="BLOCK", help="sbl_<16hex> 或块 title")
    p.add_argument("--file", required=True, metavar="JSON", help="patch JSON：{body}（- 读 stdin）")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="期望当前 revision（不符→stale NF-SB-005 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入新版本（缺→NF-SB-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="本次 history.by（默认 user）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="本次 history.reason（可选）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="本次 history.at（缺省当前 UTC）")

    p = _sb_leaf("show", "只读零写：show <id|title> [--revision N] 完整校验块存储（closed/digest/id/history/versions 字节一致）→ nf-shared-block-show/1 {block,requested_revision,current_revision,history,versions,checks,use_count,show_digest}；--revision N 取保留的旧版本", shared_block_cmd.cmd_show)
    p.add_argument("target", metavar="BLOCK", help="sbl_<16hex> 或块 title")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="查看指定旧版本（1..current）")

    p = _sb_leaf("list", "只读零写：list 扫 shared-blocks/*.json 逐条完整校验并统计 uses/notifications；坏/被改文件进 invalid（带 code/message，不静默跳过）；空 root 返回空列表且不建目录 → nf-shared-block-list/1", shared_block_cmd.cmd_list)

    p = _sb_leaf("use", "写（必须 --confirm）：use <block> --kind document|order --target-id ID --path <root 内相对路径> --pointer <JSON Pointer|line:N> [--mode latest|pinned] [--revision N] [--use-id sbu_...] [--by WHO] [--at T] --confirm；登记前真实解析目标文件/pointer 并核 id 与 target_digest；mode=latest 跟最新；mode=pinned 锁 revision（缺省当前 revision，pinned_digest 取该版 digest）；未知块/缺目标文件→NF-SB-002；pointer/id 不符→NF-SB-001；重复 use id 或同身份重复→NF-SB-004；不改块/目标 → nf-shared-block-use-create/1", shared_block_cmd.cmd_use)
    p.add_argument("target", metavar="BLOCK", help="sbl_<16hex> 或块 title")
    p.add_argument("--mode", default="latest", metavar="latest|pinned", help="latest=跟最新（默认）；pinned=锁 --revision（缺省当前版本）")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="pinned 锁定的 revision（latest 不接受）")
    p.add_argument("--kind", required=True, metavar="document|order", help="引用方目标类型（order 必须 JSON + JSON Pointer；document 可 JSON Pointer 或 line:N）")
    p.add_argument("--target-id", dest="target_id", required=True, metavar="ID", help="引用方目标 id（order 文件根 id / document 根 id；文本文档为逻辑 id）")
    p.add_argument("--path", required=True, metavar="REL", help="目标真实文件（root 内相对安全 POSIX 路径，无 ..、无反斜杠、无 symlink）")
    p.add_argument("--pointer", default="", metavar="PTR", help="JSON Pointer（'' 或 '/...'，order 必须）或文本文档 line:<N>")
    p.add_argument("--use-id", dest="use_id", default=None, metavar="sbu_...", help="显式 use id（缺省由块+target+mode+pinned_revision 派生；重复拒绝）")
    p.add_argument("--confirm", action="store_true", help="显式确认登记 use（缺→NF-SB-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="created_by（默认 user）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="登记时间 at（缺省当前 UTC）")

    p = _sb_leaf("refs", "只读零写：refs <id|title> 列出全部真实引用方 → nf-shared-block-refs/1 {block,uses[{use_id,use_digest,mode,pinned_revision,target,target_verified,created_by,at,resolved_revision,resolved_digest,resolved_title,resolved_body,is_current,up_to_date}],count,latest_count,pinned_count,notification_coverage,refs_digest}；每个 use 校验 target 仍与登记 digest 一致（变→NF-SB-003 stale）；一处改后看各引用方当前解析 revision", shared_block_cmd.cmd_refs)
    p.add_argument("target", metavar="BLOCK", help="sbl_<16hex> 或块 title")

    p = _sb_leaf("resolve", "只读零写：resolve <sbu_...> 解析单个 use：latest 取块当前 revision，pinned 取 pinned_revision 旧版（pinned_digest 校验）；校验 target 仍与 target_digest 一致；→ nf-shared-block-resolve/1 {use,requested,resolved{block_id,revision,digest,title,body,is_current,version_source},target{...,verified},checks,resolve_digest}", shared_block_cmd.cmd_resolve)
    p.add_argument("use_id", metavar="sbu_...", help="use id")

    p = _sb_leaf("notify", "写（必须 --confirm；同 block+new_revision+registry_digest 幂等）：notify <id|title> [--revision N] --confirm [--by WHO] [--reason R] [--at T]；校验块/全部 uses/targets 后生成不可变通知 shared-block-notifications/<sbn_id>.json：受影响 latest uses old_revision/old_digest -> new_revision/new_digest（repointed）、pinned uses 原版本原 digest（unchanged_pinned/affected=false）；--revision 非当前→NF-SB-005；不写目标文档/订单 → nf-shared-block-notify/1 {notification,path,written,already,impact{affected,unaffected,...},notification_digest,notify_digest}", shared_block_cmd.cmd_notify)
    p.add_argument("target", metavar="BLOCK", help="sbl_<16hex> 或块 title")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="期望当前 revision（不是当前→stale NF-SB-005 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写通知事件（缺→NF-SB-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="通知 by（默认 user）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="通知 reason（可选）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="通知 at（缺省当前 UTC）")

    p = _sb_leaf("notifications", "只读零写：notifications [<block>] 列出通知事件与各块当前 revision/registry 的 coverage（notified=true 表示已有一个覆盖当前 revision+当前引用注册表的通知；否则是证据缺口）→ nf-shared-block-notifications/1 {block_id,notifications[...],coverage[...],count,invalid,list_digest}", shared_block_cmd.cmd_notifications)
    p.add_argument("target", nargs="?", default=None, metavar="BLOCK", help="只看某个块（sbl_ 或 title）的通知与 coverage；缺省全部")

    p = _sb_leaf("notification", "只读零写：notification <sbn_...> 显示单条通知并校验：自身 closed/digest/id、块版本/版本链、所列 use 当前 use_digest 与条目（缺失/变化→NF-SB-007 stale；记录被改→NF-SB-006）；给出 current_revision/registry_current/coverage_notification_id/stale_reasons 供查证据 → nf-shared-block-notification-show/1", shared_block_cmd.cmd_notification)
    p.add_argument("notification_id", metavar="sbn_...", help="通知 id")

    p = _sb_leaf("verify", "只读零写 fail-closed：verify [<sbl_..|title|sbu_..|sbn_..>] [--current]；全量/按块/按 use/按通知重算存储：块 closed/digest/id/history/versions 字节与链、use closed/digest/块/pinned 版本/target 定位与 target_digest、通知 closed/digest/块版本/use 引用/registry；tamper→NF-SB-006 exit 3；target 文件字节已变→NF-SB-003 stale exit 3；缺失→NF-SB-002 exit 2；verify --current 还要求每个已更新（rev>1）且有 latest 引用的块有覆盖当前 revision+registry 的通知，否则→NF-SB-007 stale exit 3；不自动修复 → nf-shared-block-verify/1", shared_block_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="缺省全量；或块 id/title、use id、通知 id")
    p.add_argument("--current", action="store_true", help="要求通知覆盖当前 revision+当前引用注册表（不满足→NF-SB-007 exit 3 零写）")

    # ---------------------------------------------------------------- content-branch (V7-25)
    cbp = sub.add_parser("content-branch", help="V7-25 内容分叉与合并（nf-content-doc/1 + nf-content-branch/1 + nf-content-merge-preview/1 + nf-content-merge-receipt/1 + nf-content-merge-undo/1）：真实文档 blocks（id/type/text/attrs）→ 从基线快照创建支线 → 支线 update（--confirm、--revision 乐观锁、history）→ merge-preview 三路 base/ours/theirs 自动合非重叠块/字段、同块/字段两侧不同值→冲突（baseline/changes/conflicts/auto_merges，只读零写，确定 preview_digest）→ merge-apply 必须 --confirm + --by + --reason + 每个冲突 path 的 choices accept_theirs|keep_ours（缺失/未知/非法→NF-CBM-004 零写；写新 revision + receipt，branch 标 merged，base/其他支线不改，旧版本保留）→ merge-undo 精确恢复合并前文档字节（receipt/undo 记录/归档合并版本保留；重复/过期/冲突→NF-CBM-003 零写）→ verify tamper/stale。纯 Python CLI/模块；未接 Rust op/MCP/Studio", description="V7-25 内容分叉与合并（nf-content-doc/1 + nf-content-branch/1 + nf-content-merge-preview/1 + nf-content-merge-receipt/1）：doc-create|doc-update|doc-show|create|update|show|merge-preview|merge-apply|merge-show|undo|list|verify（三路块/字段级冲突、逐冲突 choices、receipt、undo、tamper/stale）")
    _add_json_flag(cbp)
    cbp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 content-docs/、content-branches/、content-merges/、content-merge-undos/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    cbsub = cbp.add_subparsers(dest="content_branch_cmd", required=True, parser_class=NfParser)

    def _cbm_leaf(name: str, help_text: str, func):
        pp = leaf(cbsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _cbm_leaf("doc-create", "写（同内容幂等）：doc-create --file <doc.json|-> 仅接受 {schema?,id?,title,blocks[{id,type,text,attrs?}]}；id 缺省 doc_<digest(title,blocks)[:16]>；写 content-docs/<id>.json canonical + content-docs/versions/<id>/v1.json；同 id 异内容→NF-CBM-004 零写 → nf-content-doc-create/1", content_branch_cmd.cmd_doc_create)
    p.add_argument("--file", required=True, metavar="JSON", help="文档 JSON {title,blocks}（- 读 stdin）")
    p.add_argument("--by", default=None, metavar="WHO", help="首版 history.by（默认 user）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="首版 history.at（缺省当前 UTC；确定性测试可传固定值）")

    p = _cbm_leaf("doc-update", "写（必须 --confirm；可选 --revision 乐观锁）：doc-update <doc_id|title> --file <patch.json> [--revision N] --confirm [--by WHO] [--reason R] [--at T]；patch 只接受 {title?,blocks?}（blocks 为完整新列表）；--revision 不符→NF-CBM-003 零写；同内容幂等 already=true；有变化 revision+1 追加 history 并保留旧版本 v<N>.json；mainline 改动不改任何支线 base_snapshot → nf-content-doc-update/1", content_branch_cmd.cmd_doc_update)
    p.add_argument("target", metavar="DOC", help="doc_<16hex> 或文档 title")
    p.add_argument("--file", required=True, metavar="JSON", help="patch JSON {title?,blocks?}（- 读 stdin）")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="期望当前 revision（不符→stale NF-CBM-003 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入新 revision（缺→NF-CBM-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="本次 history.by（默认 user）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="本次 history.reason（可选）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="本次 history.at（缺省当前 UTC）")

    p = _cbm_leaf("doc-show", "只读零写：doc-show <doc_id|title> [--revision N] 完整校验文档当前记录 + 版本链（canonical/closed/id/doc_digest/content_digest/history/版本字节）→ nf-content-doc-show/1 {doc,requested_revision,current_revision,history,versions,checks,show_digest}；--revision N 查保留的基线/旧版本", content_branch_cmd.cmd_doc_show)
    p.add_argument("target", metavar="DOC", help="doc_<16hex> 或文档 title")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="查看指定版本（1..current）")

    p = _cbm_leaf("create", "写（重复 branch 一律拒绝）：create <doc_id|title> [--name NAME] [--branch-id brc_...] [--by WHO] [--at T]；从文档当前 revision 的真实内容复制 base_snapshot + base_digest，working=base，status=open，history[0]；id 缺省 brc_<digest(doc_id,base_digest,name)[:16]>；重复 id/name→NF-CBM-004 零写；base 文档/版本不改 → nf-content-branch-create/1", content_branch_cmd.cmd_create)
    p.add_argument("--doc", required=True, metavar="DOC", help="基线文档 doc_<16hex> 或 title")
    p.add_argument("--name", default="main", metavar="NAME", help="支线名（1..80 字符；参与 id 派生；默认 main）")
    p.add_argument("--branch-id", dest="branch_id", default=None, metavar="brc_...", help="显式支线 id（缺省按 doc+base_digest+name 派生）")
    p.add_argument("--by", default=None, metavar="WHO", help="created_by/history.by（默认 user）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="created_at/history.at（缺省当前 UTC）")

    p = _cbm_leaf("update", "写（必须 --confirm；可选 --revision 乐观锁）：update <brc_id|name> --file <patch.json> [--revision N] --confirm [--by WHO] [--reason R] [--at T]；仅 open 支线；patch 只接受 {title?,blocks?}；--revision 不符/非 open→NF-CBM-003 零写；同内容幂等不涨版；有变化 revision+1 追加 history（digest/previous_digest/by/at/changed/reason），working_digest 更新；base_snapshot 与其他支线不变 → nf-content-branch-update/1", content_branch_cmd.cmd_update)
    p.add_argument("target", metavar="BRANCH", help="brc_<16hex> 或支线 name")
    p.add_argument("--file", required=True, metavar="JSON", help="patch JSON {title?,blocks?}（- 读 stdin）")
    p.add_argument("--revision", type=int, default=None, metavar="N", help="期望当前 working revision（不符→stale NF-CBM-003 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入支线（缺→NF-CBM-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="本次 history.by（默认 user）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="本次 history.reason（可选）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="本次 history.at（缺省当前 UTC）")

    p = _cbm_leaf("show", "只读零写：show <brc_id|name> 完整校验支线（closed/branch_digest/id/working_digest/history/base_snapshot 与文档基线版本一致）→ nf-content-branch-show/1 {branch,base_snapshot,base_digest,working,working_digest,history,current_doc_revision,current_doc_content_digest,status,merge_id,checks,show_digest}", content_branch_cmd.cmd_show)
    p.add_argument("target", metavar="BRANCH", help="brc_<16hex> 或支线 name")

    p = _cbm_leaf("merge-preview", "只读零写：merge-preview <brc_id|name>；base=branch.base_snapshot、ours=branch.working、theirs=当前主线文档；三路块/字段级合并：单边改动/不重叠块自动合（auto_merges，含 title/type/text/attrs 字段），同块/字段两侧改成不同值→conflicts（path/block_id/kind=field|delete_modify/base/ours/theirs）；changes 列全部路径差异；输出含 base/ours/theirs 快照与 digests、summary、确定 preview_digest → nf-content-merge-preview/1；不写任何文件；merged/preview 不可用→003 零写", content_branch_cmd.cmd_preview)
    p.add_argument("target", metavar="BRANCH", help="brc_<16hex> 或支线 name")

    p = _cbm_leaf("merge-apply", "写（必须 --confirm + --by + --reason + 完整 --choices）：merge-apply <brc_id|name> [--preview <preview.json|preview_digest|->] --choices <{path:accept_theirs|keep_ours}|@file|-> --confirm --by WHO --reason R [--at T]；缺失/未知/非法 choices、缺 confirm/by/reason→NF-CBM-004 零写；--preview 被改→NF-CBM-005，preview_digest 过期→NF-CBM-003；按 choices 逐 path 生成合并内容（auto_merges 保留），写新 doc revision（history 追加 merge_id）、receipt content-merges/<mrg_id>.json（merged_doc/choices/by/at/reason/base/ours/theirs/result digests/preview）、支线标 merged；父母/base/其他支线不改，旧版本保留；重复合并→003 零写 → nf-content-merge-apply/1", content_branch_cmd.cmd_apply)
    p.add_argument("target", metavar="BRANCH", help="brc_<16hex> 或支线 name")
    p.add_argument("--preview", default=None, metavar="JSON|HEX|FILE", help="合并预览 JSON 对象/文件（- 读 stdin）或 64 位 preview_digest；给定时校验摘要并按当前状态判过期")
    p.add_argument("--choices", required=True, metavar="JSON|FILE", help="冲突 path→accept_theirs|keep_ours 的 JSON 映射（- 读 stdin；内联 JSON 或文件）")
    p.add_argument("--confirm", action="store_true", help="显式确认合并写入（缺→NF-CBM-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="必填：批准/执行本次合并的人（缺→NF-CBM-004 零写）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="必填：本次合并理由（缺→NF-CBM-004 零写）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="合并时间（缺省当前 UTC；两副本确定性可传固定值）")

    p = _cbm_leaf("merge-show", "只读零写：merge-show <mrg_id> 校验回执/支线/当前文档并给出 status=applied|undone、receipt、undo、current；合并后文档又被改写为不一致状态→NF-CBM-003 stale；tamper→NF-CBM-005 → nf-content-merge-show/1", content_branch_cmd.cmd_merge_show)
    p.add_argument("target", metavar="mrg_...", help="合并回执 id")

    p = _cbm_leaf("undo", "写（必须 --confirm）：undo <mrg_id> --confirm [--by WHO] [--reason R] [--at T] [--expect-receipt-digest HEX]；仅当当前文档精确等于该合并写入的 merged_doc 时允许，恢复合并前文档当前文件精确字节（revision 回退），合并版本归档到 content-docs/versions/<doc>/undone/<mrg_id>.json，写 content-merge-undos/<mrg_id>.json，receipt/支线/旧版本保留可追；已撤销（重复）或合并后又有编辑/新合并→NF-CBM-003 零写；tamper→005 → nf-content-merge-undo-result/1", content_branch_cmd.cmd_undo)
    p.add_argument("target", metavar="mrg_...", help="合并回执 id")
    p.add_argument("--confirm", action="store_true", help="显式确认撤销合并（缺→NF-CBM-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="undo.by（默认 user）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="undo.reason（可选）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="undo.at（缺省当前 UTC）")
    p.add_argument("--expect-receipt-digest", dest="expect_receipt_digest", default=None, metavar="HEX", help="期望回执 receipt_digest（不符→stale NF-CBM-003 零写）")

    p = _cbm_leaf("list", "只读零写：list 扫 docs/branches/merges/undos 逐条校验（坏对象进 invalid 带 code/message，不静默跳过）→ nf-content-branch-list/1 {docs,branches,merges,undos,invalid,counts,list_digest}；空 root 返回空列表且不建目录", content_branch_cmd.cmd_list)

    p = _cbm_leaf("verify", "只读零写 fail-closed：verify [<doc_..|brc_..|mrg_..|title/name>]；全量校验 docs/version 链、branches 基线快照与文档基线版本、receipt（preview_digest/changes/conflicts/auto_merges 三路复算、choices 对应、merge_id 派生、merged_doc/result_digest、receipt_digest）、undos/归档版本与当前文档状态；tamper→NF-CBM-005 exit 3；合并后状态被改成非其后代→NF-CBM-003 stale exit 3；缺失→002；通过→nf-content-branch-verify/1 {verified:true,scope,counts,checks,verify_digest}；不自动修复", content_branch_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="缺省全量；或 doc/brc/mrg id 或文档 title/支线 name")

    # ---------------------------------------------------------------- refactor (V7-26)
    rfp = sub.add_parser("refactor", help="V7-26 引用重构（重命名/重编号）：nf-refactor-doc/1 内容根（refactor-docs/*.json）→ nf-refactor-plan/1：改一个主题 ID / 章节号 / 术语，扫描定义+全部 xref/章节引用/索引/术语引用，预览逐 path/pointer old→new（只读零写，确定 plan_digest）；new 已存在→NF-RF-004 冲突；external URL / 无法解析引用列 external[]/broken[] 不改；apply 必须 --confirm + --by + 非空 --reason，plan_digest/root_digest 不符→003/005 零写，全部命中改写（old 残留 0）+ receipt/pre_state 精确字节快照；undo 一键恢复应用前内容树全部字节（receipt/plan/undo 记录保留，重复/已变更→003）；show/list/verify fail-closed。纯 Python CLI/模块；未接 Rust op/MCP/Studio", description="V7-26 引用重构（nf-refactor-doc/1 + nf-refactor-plan/1 + nf-refactor-receipt/1 + nf-refactor-undo/1）：preview|apply|show|list|undo|verify（主题 ID/术语/章节号重命名/重编号、全引用与索引更新、external/broken、冲突/过期/篡改、精确字节 undo）")
    _add_json_flag(rfp)
    rfp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 refactor-docs/、refactor-plans/、refactor-receipts/、refactor-undos/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    rfsub = rfp.add_subparsers(dest="refactor_cmd", required=True, parser_class=NfParser)

    def _rf_leaf(name: str, help_text: str, func):
        pp = leaf(rfsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _rf_leaf("preview", "只读零写：preview <kind> <old> <new>；kind=id（topics[].id 定义 + xrefs.from/to、section_refs.from、index[].topics[]、termrefs.topic、topics[].see_also[]）/section（topics[].section 定义 + section_refs.to、index[].sections[]）/term（terms[].term 定义 + index[].term、termrefs.term；正文 blocks[].text 永不盲改）；逐 target path/before_digest/after_digest/occurrences[{pointer,role,old,new,before,after}]、definition_refs、indexes、external[]（http/https 只列不改）、broken[]（预先存在的断链也列）、summary、root_digest、确定 plan_digest 与 id=rfp_<plan_digest[:16]>；old 无定义→NF-RF-002；new 已存在/被引用→NF-RF-004 冲突；不写任何文件 → nf-refactor-plan/1", refactor_cmd.cmd_preview)
    p.add_argument("kind", metavar="KIND", help="id|section|term")
    p.add_argument("old", metavar="OLD", help="现有定义（主题 ID / 章节号 / 术语）")
    p.add_argument("new", metavar="NEW", help="新值（不得与已有定义/引用冲突）")

    p = _rf_leaf("apply", "写（必须 --confirm + --by + 非空 --reason）：apply --plan <plan.json|-> 或 --plan <64hex plan_digest> --kind/--old/--new 或 --kind/--old/--new（现场复算当前计划）；先校验 plan closed/plan_digest/id、存档 receipt 是否已存在（重复→003）、root_digest 与当前源复算（preview 后源变→NF-RF-003 stale；摘要自洽但与源不符→NF-RF-005 篡改）全部零写；按计划把所有命中改写为 canonical JSON 并校验 before/after digest、old 残留 0、new 引用数一致；写 refactor-plans/<rfp>.json、refactor-receipts/<rfa>.json（pre_state 全部内容文件 base64 精确字节 + post_state 树摘要 + result_digest/receipt_digest）、全部目标文件 → nf-refactor-apply-result/1", refactor_cmd.cmd_apply)
    p.add_argument("--plan", default=None, metavar="JSON|FILE|HEX", help="preview 输出的 nf-refactor-plan/1（文件/-/内联 JSON）或 64 位 plan_digest（需 --kind/--old/--new 复算）")
    p.add_argument("--kind", default=None, metavar="KIND", help="id|section|term（缺 --plan 或 --plan 为 plan_digest 时给出）")
    p.add_argument("--old", default=None, metavar="OLD", help="现有定义")
    p.add_argument("--new", default=None, metavar="NEW", help="新值")
    p.add_argument("--confirm", action="store_true", help="显式确认应用全部命中（缺→NF-RF-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="必填：批准/执行本次引用重构的人（缺→NF-RF-004 零写）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="必填非空：本次引用重构理由（缺→NF-RF-004 零写）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="应用时间（缺省当前 UTC；两副本确定性可传固定值）")

    p = _rf_leaf("show", "只读零写：show <rfp_...|rfa_...> 显示存档 plan 或 receipt 并校验 closed/canonical/digest/存档 plan 与 pre_state 复算/receipt post_state/undo 绑定，给 status=planned|applied|undone|stale 与当前内容树摘要；tamper→NF-RF-005；缺失→NF-RF-002 → nf-refactor-show/1", refactor_cmd.cmd_show)
    p.add_argument("target", metavar="rfp_|rfa_", help="存档计划 id 或应用回执 id")

    p = _rf_leaf("list", "只读零写：list 扫描 refactor-docs/refactor-plans/refactor-receipts/refactor-undos；坏对象进 invalid（code/message，不静默跳过）；每 receipt 给 status=applied|undone|stale；空 root 返回空列表且不建目录 → nf-refactor-list/1", refactor_cmd.cmd_list)

    p = _rf_leaf("undo", "写（必须 --confirm）：undo <rfa_...|rfp_...> --confirm [--by WHO] [--reason R] [--at T] [--expect-receipt-digest HEX]；仅当当前内容树精确等于该 receipt.post_state 时允许，把 pre_state 全部内容文件恢复为应用前原始字节（含空白/非 canonical 差异，树摘要 == pre_state.tree_digest），写 refactor-undos/<rfa>.json；receipt/plan/undo 记录保留可追；重复 undo / 应用后又被改动或叠加其他重构→NF-RF-003 stale 零写；tamper→NF-RF-005 零写 → nf-refactor-undo-result/1", refactor_cmd.cmd_undo)
    p.add_argument("target", metavar="rfa_|rfp_", help="receipt id 或 plan id")
    p.add_argument("--confirm", action="store_true", help="显式确认一键撤销（缺→NF-RF-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="undo.by（默认 user）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="undo.reason（可选）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="undo.at（缺省当前 UTC）")
    p.add_argument("--expect-receipt-digest", dest="expect_receipt_digest", default=None, metavar="HEX", help="期望 receipt_digest（不符→NF-RF-003 stale 零写）")

    p = _rf_leaf("verify", "只读零写 fail-closed：verify [<rfp_...|rfa_...>]；全量校验源文档 closed/唯一性、全部 receipt（自身摘要/id/result_digest、pre_state 解码与 tree_digest、存档 plan 与 pre_state 源复算一致、按 plan 应用 pre_state 后 post_state/result_tree_digest 一致、undo 绑定）与当前内容树状态（applied/undone；被改动→NF-RF-003 stale）；tamper→NF-RF-005 exit 3；缺失→002；通过→nf-refactor-verify/1 {verified:true,scope,counts,checks,verify_digest}；不自动修复", refactor_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="缺省全量；或 rfp_/rfa_ id")

    # ---------------------------------------------------------------- saved-view (V7-27)
    svp = sub.add_parser("saved-view", help="V7-27 保存查询/智能视图（nf-saved-view/1 + nf-view-result/1 + nf-view-sidebar/1）：把条件 AST（all|any|not + {field,op,value}：eq/ne/in/gt/gte/lt/lte/contains/exists）命名保存到 saved-views/<vw_...>.json；run 每次对当前真实 view-items/*.json 动态求值（不缓存），返回匹配项/每项 explain 命中树/total/view_digest/dataset_digest/result_digest，每条含 object_ref(nf://view-item/<id>)/path/pointer/digest 可 resolve 跳转；pin/unpin --confirm 追加/移除侧栏 view-sidebar.json 的 pinned 顺序（不重复、未知视图拒）；create 需 --confirm + --by、同名同 query 幂等、同名异 query 冲突；tamper/stale fail-closed（NF-SV-001..005）；纯 Python CLI/模块，未接 Rust op/MCP/Studio", description="V7-27 保存查询/智能视图（nf-saved-view/1 + nf-view-item/1 + nf-view-result/1 + nf-view-sidebar/1）：create|list|show|run|pin|unpin|sidebar|verify|resolve（可组合条件 all/any/not + 字段比较、三个示例视图 未签字需求/缺来源论断/过期术语、随数据实时刷新、结果可跳、固定侧栏顺序、篡改/过期拒绝）")
    _add_json_flag(svp)
    svp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 view-items/、saved-views/、view-sidebar.json；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    svsub = svp.add_subparsers(dest="saved_view_cmd", required=True, parser_class=NfParser)

    def _sv_leaf(name: str, help_text: str, func):
        pp = leaf(svsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _sv_leaf("create", "写（必须 --confirm + --by）：create --name NAME --query <JSON|FILE|-> [--description TEXT] --confirm --by WHO [--at T]；query 为条件 AST：{all:[...]}|{any:[...]}|{not:node}|{field,op,value}（接受 {compare:leaf} 语法糖，规范化后存储）；校验未知 field/未知 op/类型错/空 all|any/空 not/超深/超多节点→NF-SV-001；name 1..80、description <=300、by/at 格式错→001；缺 confirm 或 by→NF-SV-004；同名同 query+description 幂等 already=true 不重写；同名但 query/description 不同→NF-SV-004 冲突零写；id=vw_<digest({name,query,description})[:16]>，view_digest=digest(去 view_digest)，canonical 字节写 saved-views/<id>.json → nf-saved-view-create/1", saved_view_cmd.cmd_create)
    p.add_argument("--name", required=True, metavar="NAME", help="视图名（唯一；1..80 字符；不得形似 vw_<16hex>）")
    p.add_argument("--query", required=True, metavar="JSON|FILE", help="条件 AST：内联 JSON / 文件路径（@ 前缀可）/ - 读 stdin")
    p.add_argument("--description", default=None, metavar="TEXT", help="可选描述（<=300 字符；参与 id 派生与幂等判定）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入新视图（缺→NF-SV-004 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="必填：创建人（1..80 字符；缺→NF-SV-004）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="created/updated 时间（缺省当前 UTC；确定性可传固定值）")

    p = _sv_leaf("list", "只读零写：list 扫 saved-views/*.json，逐条校验 closed/canonical/view_digest/id 派生/id=文件名；坏对象进 invalid[{file,code,message}] 不静默跳过；valid 摘要按 created,id 排序 → nf-saved-view-list/1 {views,total,invalid,list_digest}；空 root 返回空列表且不建目录", saved_view_cmd.cmd_list)

    p = _sv_leaf("show", "只读零写：show <vw_id|NAME> 完整校验视图并给 pinned/pinned_index 与 sidebar_digest → nf-saved-view-show/1 {view,pinned,pinned_index,sidebar_digest,show_digest}；缺失→NF-SV-002；视图或 sidebar 被改→NF-SV-005", saved_view_cmd.cmd_show)
    p.add_argument("target", metavar="VIEW", help="视图 id vw_<16hex> 或名称")

    p = _sv_leaf("run", "只读零写、不缓存：run <vw_id|NAME> [--expect-view-digest HEX] [--expect-dataset-digest HEX]；每次重新读取当前 view-items/*.json 并对保存的 query 动态求值（修改/删/增 item 后同一视图下次 run 立即反映）；校验 items closed/canonical/类型/文件名=id/唯一；空匹配 ok（total=0）；缺 view-items→002；坏 dataset→005；expect 不符→NF-SV-003 stale；每条 item 含 id/kind/object_ref(nf://view-item/<id>)/path(view-items/<id>.json)/pointer($)/digest(sha256 文件字节)/matched/explain（all/any/not/compare 命中树）→ nf-view-result/1 {view_id,view_name,view_digest,dataset_digest,dataset_count,items,total,result_digest}", saved_view_cmd.cmd_run)
    p.add_argument("target", metavar="VIEW", help="视图 id 或名称")
    p.add_argument("--expect-view-digest", dest="expect_view_digest", default=None, metavar="HEX", help="期望当前视图 view_digest（不符→NF-SV-003 stale）")
    p.add_argument("--expect-dataset-digest", dest="expect_dataset_digest", default=None, metavar="HEX", help="期望当前 dataset_digest（不符→NF-SV-003 stale）")

    p = _sv_leaf("pin", "写（必须 --confirm）：pin <vw_id|NAME> --confirm [--expect-sidebar-digest HEX]；把视图追加到 view-sidebar.json 的 pinned 末尾（已有→already=true 不重复不重写）；未知视图→NF-SV-002；缺 confirm→NF-SV-004；侧栏被改/固定了不存在视图→NF-SV-005；expect 不符→NF-SV-003 零写；写 canonical sidebar（sidebar_digest=digest(去 sidebar_digest)）→ nf-view-pin-result/1", saved_view_cmd.cmd_pin)
    p.add_argument("target", metavar="VIEW", help="视图 id 或名称")
    p.add_argument("--confirm", action="store_true", help="显式确认修改侧栏（缺→NF-SV-004 零写）")
    p.add_argument("--expect-sidebar-digest", dest="expect_sidebar_digest", default=None, metavar="HEX", help="期望当前 sidebar_digest（不符→NF-SV-003 stale 零写）")

    p = _sv_leaf("unpin", "写（必须 --confirm）：unpin <vw_id|NAME> --confirm [--expect-sidebar-digest HEX]；从 view-sidebar.json 的 pinned 删除并保持其余相对顺序（未固定→already=true 幂等不重写）；未知视图→NF-SV-002；缺 confirm→NF-SV-004；侧栏被改→005；expect 不符→NF-SV-003 零写 → nf-view-pin-result/1", saved_view_cmd.cmd_unpin)
    p.add_argument("target", metavar="VIEW", help="视图 id 或名称")
    p.add_argument("--confirm", action="store_true", help="显式确认修改侧栏（缺→NF-SV-004 零写）")
    p.add_argument("--expect-sidebar-digest", dest="expect_sidebar_digest", default=None, metavar="HEX", help="期望当前 sidebar_digest（不符→NF-SV-003 stale 零写）")

    p = _sv_leaf("sidebar", "只读零写：sidebar 读取 view-sidebar.json（缺省为空 pinned=[]）并逐条解析固定视图的 name/view_digest，顺序即 pinned 顺序；侧栏/被固定的视图被改或缺失→NF-SV-005；→ nf-view-sidebar-show/1 {pinned,count,entries[{index,id,name,description?,view_digest}],sidebar_digest,show_digest}", saved_view_cmd.cmd_sidebar)

    p = _sv_leaf("verify", "只读零写 fail-closed：verify [TARGET] [--result <JSON|FILE|->]；无 --result：全量校验全部 saved-views（closed/canonical/view_digest/id 派生/文件名）、view-sidebar.json（digest/canonical/pinned 都指向存在视图）、view-items 数据集（closed/canonical/类型/唯一）并对每个视图重算 run（runs 给 result_digest）；给 TARGET 则额外解析该视图命中项 refs_resolved；给 --result（之前 run 的输出）先校验其 closed/result_digest/每项 object_ref/path/pointer/digest 自洽（不符→005），再对当前视图与数据集：视图/数据集/条目摘要不符或重算 result_digest 不符→NF-SV-003 stale；--result 与 TARGET 不属于同一视图→NF-SV-004；未知视图→002；通过→nf-saved-view-verify/1 {verified,scope,counts,checks,dataset_digest,runs,resolved,result,verify_digest}；不自动修复", saved_view_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="缺省全量；或视图 id/名称")
    p.add_argument("--result", default=None, metavar="JSON|FILE", help="要核验的 nf-view-result/1（内联 JSON / 文件 / - 读 stdin）")

    p = _sv_leaf("resolve", "只读零写：resolve <nf://view-item/<id>|view-items/<id>.json|id> [--pointer $]；按结果里的 object_ref/path 解析当前真实 item，校验 item closed/canonical 并返回实际 item 内容、path、pointer($)、digest(sha256 文件字节)、dataset_digest → nf-view-resolve/1；未知 item→NF-SV-002；非法 ref/pointer→NF-SV-001；坏 dataset→005", saved_view_cmd.cmd_resolve)
    p.add_argument("target", metavar="OBJECT_REF", help="nf://view-item/<id>、view-items/<id>.json 或 <id>")
    p.add_argument("--pointer", default="$", metavar="PTR", help="结果 pointer（只支持 $：整个 item 文档根）")

    # ---------------------------------------------------------------- live-lint (V7-28)
    llp = sub.add_parser("live-lint", help="V7-28 实时结构提示（live lint）：nf-live-lint/1 + nf-live-ruleset/1 + nf-live-doc/1：对 live-lint-docs/<id>.json 即时检查 schema/必填/块类型/image alt/xref 断链/规范词；每条 issue 带 rule_id/severity/path/pointer/range?/message/why/fix?/doc_ref；error 才阻断保存 can_save=false/save_blocked_by，warn/info 只提醒；explain 规则/issue 完整说明+例子；resolve 按 doc_ref/pointer 点击定位到文档块/字段；check/explain/rules/verify/resolve 全部只读零写；verify --result 校验 digest/id/counts 自洽 + 当前 doc/ruleset 摘要（变了→stale NF-LL-003；篡改→NF-LL-004）；纯 Python CLI/模块，未接 Rust op/MCP/Studio", description="V7-28 实时结构提示（live lint）：check|explain|rules|verify|resolve（结构/必填/alt/xref/规范词逐处 range+fix、error 阻断 warn 不阻断、悬停 explain、点击 resolve、stale/tamper fail-closed）")
    _add_json_flag(llp)
    llp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 live-lint-docs/、live-lint-rules/ruleset.json；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    llsub = llp.add_subparsers(dest="live_lint_cmd", required=True, parser_class=NfParser)

    def _ll_leaf(name: str, help_text: str, func):
        pp = leaf(llsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _ll_leaf("check", "只读零写：check <DOC> [--all] [--limit N]；DOC 为 doc id / live-lint-docs/<id>.json / nf://live-lint-doc/<id>（或存在的 JSON 文件路径）；读当前 live-lint-docs/<id>.json 与 live-lint-rules/ruleset.json 即时检查（不保存结果）：非法 JSON→doc-json error；doc 根 schema/id/title/blocks、块 id/type/text/attrs 必填与未知字段→error 带 pointer；title 空→title-empty；blocks 空→blocks-empty；未知 block 类型→invalid-block-type；image 无/空 alt→image-alt；xref 无 target→required-field，target 不存在（同文档块 id/live-lint-docs 文档 id）→broken-xref；block 正文每处 deprecated term（如 登陆→登录、帐号→账号、单击→点击）→preferred-term warn + 精确 range(line/column/end_line/end_column 基于原始磁盘文本)+fix.suggestion+why；每条 issue 有 id/rule_id/severity/path/pointer/range?/message/why/fix?/doc_ref(nf://live-lint-doc/<id>#<pointer>)；counts{error,warn,info}；只有 error 使 can_save=false 且 save_blocked_by=排序去重 rule_id 列表；warn/info→can_save=true；report id=lint_<16hex>，digest=digest(去 digest)，返回 nf-live-lint/1。人读默认摘要+计数+前 --limit(默认3) 条 issue+剩余数量提示，--all 展开全部（JSON 始终全量 issues 不刷屏）", live_lint_cmd.cmd_check)
    p.add_argument("doc", metavar="DOC", help="文档 id（如 guide）、live-lint-docs/<id>.json、nf://live-lint-doc/<id> 或已存在的 JSON 文件路径")
    p.add_argument("--all", dest="show_all", action="store_true", help="人读输出展开全部 issue（默认只显示前 --limit 条 + 摘要计数）")
    p.add_argument("--limit", type=int, default=3, metavar="N", help="人读默认显示的 issue 条数（默认 3；--all 忽略）")

    p = _ll_leaf("rules", "只读零写：rules 读取当前 live-lint-rules/ruleset.json 并逐条校验 closed/必填/唯一/覆盖全部规则 id，返回 nf-live-lint-rules/1 {ruleset{id,version,digest},rules[{id,title,description,why,severity,blocking,category,examples[{bad,good}]}],terms[{term,preferred,why}],count,rules_digest}；规则集缺失→NF-LL-002；结构非法→NF-LL-001", live_lint_cmd.cmd_rules)

    p = _ll_leaf("explain", "只读零写：explain <rule_id|iss_...> [--result <JSON|FILE|->]；规则 id → 规则标题/完整说明/why/例子/success/severity/blocking/是否阻断（nf-live-lint-explain/1）；issue id → 规则说明 + 该 issue 现场（path/pointer/range/message/why/fix/doc_ref）优先从 --result 取（先校验 closed/digest/id/counts 自洽，篡改→NF-LL-004），不给 --result 时扫描当前全部 live-lint-docs（不保存）；未知规则/issue→NF-LL-002；当前规则集缺失/非法→NF-LL-002/001", live_lint_cmd.cmd_explain)
    p.add_argument("target", metavar="TARGET", help="规则 id（如 preferred-term）或 issue id（iss_<16hex>）")
    p.add_argument("--result", default=None, metavar="JSON|FILE", help="此前 check 的 nf-live-lint/1（内联 JSON / 文件 / - 读 stdin）；用于 explain issue 并避免扫全部文档")

    p = _ll_leaf("verify", "只读零写 fail-closed：verify [TARGET] [--result <JSON|FILE|->]；无 --result：扫当前 live-lint-docs/*.json（或只验 TARGET）按当前 ruleset 重算并给 reports 摘要 + counts{docs,errors,warnings,infos} + verify_digest → nf-live-lint-verify/1；给 --result：先校验 report closed/字段类型/issue/path/doc_ref/range/fix/counts 与 issues 一致/can_save/save_blocked_by/digest 复算/id 派生（不符→NF-LL-004 tamper exit3），再核对当前文档 digest 与 ruleset digest（文档或规则集自 check 后已变→NF-LL-003 stale exit3），最后重算 report.digest（同源摘要仍不符→NF-LL-004 tamper）；TARGET 只允许与 --result 同一文档（不同→NF-LL-001）；通过→verified:true + checks + result{id,digest,doc_id,can_save}；缺失文档/ruleset→NF-LL-002；坏 --result JSON→NF-LL-001；不自动修复", live_lint_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：限定某个文档 id/路径；或与 --result 一起校验同一文档")
    p.add_argument("--result", default=None, metavar="JSON|FILE", help="此前 check 的 nf-live-lint/1（内联 JSON / 文件 / - 读 stdin）")

    p = _ll_leaf("resolve", "只读零写：resolve <nf://live-lint-doc/<id>#<pointer>|doc_ref 或 doc id> [--pointer P]；按 doc_ref 片段或 --pointer（根为 /，其余 /blocks/2/text 形式）在真实文档 JSON 上遍历并解引用（~1→/、~0→~、数组下标）；返回 nf-live-lint-resolve/1 {resolved:true,doc_ref,doc_id,path,pointer,digest(文件 sha256),value,block?{index,id,type},resolve_digest}；指针落在 /blocks/<i>/… 时回传 block 的 index/id/type 供点击定位；非法 ref/pointer→NF-LL-001；文档/指针/下标不存在→NF-LL-002", live_lint_cmd.cmd_resolve)
    p.add_argument("ref", metavar="DOC_REF", help="nf://live-lint-doc/<doc_id>#<pointer>、live-lint-docs/<id>.json 或 <doc_id>")
    p.add_argument("--pointer", default=None, metavar="PTR", help="可选 JSON pointer（根为 /，如 /blocks/2/text）；与 doc_ref 片段同时给出必须一致")

    # ---------------------------------------------------------------- term-change (V7-29)
    tcp = sub.add_parser("term-change", help="V7-29 术语替换影响预检：nf-term-change-plan/1 全量扫描 term-docs 中旧术语每一处出现（path/pointer/range line/col/start/end/context/before→after）；protected 分类（proper_name/locked_term/code_block/code_span/reference/identifier，带 reason）绝不改；preview 只读零写；apply 需 --confirm+具名 --by+非空 --reason+逐处 decisions replace|keep（缺/未知/对 protected 给 replace 均拒且零写），只改 replaceable+replace，写 receipt/pre_state/base64 快照；undo 精确恢复字节；show/list/verify；tamper→NF-TCP-004、stale→NF-TCP-005；纯 Python CLI/模块，未接 Rust op/MCP/Studio", description="V7-29 术语替换影响预检（term change impact preflight）：preview|apply|show|list|undo|verify（逐处 occurrence+受保护分类、逐处 decisions、批量替换可撤销、禁改项被排除）")
    _add_json_flag(tcp)
    tcp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 term-docs/、term-protection.json、term-change-plans|receipts|undos/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    tcsub = tcp.add_subparsers(dest="term_change_cmd", required=True, parser_class=NfParser)

    def _tc_leaf(name: str, help_text: str, func):
        pp = leaf(tcsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _tc_leaf("preview", "只读零写：preview --old OLD --new NEW；扫描 term-docs/**/*.md|txt 中旧术语每一处字面出现（非重叠、从左到右、多次不漏），返回 closed nf-term-change-plan/1 {schema,id:tcp_<16hex>,old_term,new_term,root_digest,inputs{docs[{path,sha256,bytes}],protection{path,sha256,bytes}},occurrences[{id:occ_0001按序,path,pointer:/text,range{line,column,end_line,end_column,start,end},context,before,after,classification,protected_kind?,reason?}],protected[occ ids],summary{docs,occurrences,replaceable,protected,protected_by_kind},plan_digest}；line/column 为 1-based、end 排他、start/end 为解码后 Unicode 字符偏移（text[start:end]==old_term）；context 为所在整行（>240 字符取出现位置两侧窗口带…）；分类：term-protection.json protected_phrases→proper_name、locked_terms→locked_term，围栏代码块→code_block、行内反引号→code_span、[[...]]→reference、紧邻 ASCII 字母数字下划线→identifier；任一受保护 span 与出现相交即 protected（fail-safe）；old==new/空/多行→NF-TCP-001；无命中 occurrences=[] 合法 no-op；缺 term-docs/protection→NF-TCP-002；同输入 plan_digest 确定、只读零写", term_change_cmd.cmd_preview)
    p.add_argument("--old", required=True, metavar="TERM", help="旧术语（单行、非空、≤120 字符；与 --new 不同）")
    p.add_argument("--new", required=True, metavar="TERM", help="新术语/新译名（单行、非空、≤120 字符）")

    p = _tc_leaf("apply", "写操作（须 --confirm + 具名 --by + 非空 --reason）：apply (--plan <JSON|FILE|-> | --old OLD --new NEW) --decisions <JSON|FILE|-> [--expect-plan-digest HEX] [--at T]；decisions 为 {occ_id:replace|keep}：每个 replaceable 必给（缺/未知 id/非法值→NF-TCP-003 零写）；protected 自动 keep、可省略或显式 keep，给 replace→NF-TCP-003 零写（protected 绝不改）；仅 replaceable+replace 的 occurrence 按 range 从后往前替换为 new_term，keep、未选中项、protected 与其他文本字节保持；校验 plan closed/digest/id（tamper→NF-TCP-004）→ 该计划已有回执重复 apply→NF-TCP-003 → root_digest 与当前不符/expect 不符→NF-TCP-005 stale → 按当前源重算计划比对（不符→NF-TCP-004）；通过才写：term-change-plans/<tcp>.json、逐文件原子写回、term-change-receipts/<tcr>.json（decisions[{occurrence,path,range,classification,decision,applied,protected_kind?,reason?}]/applied/kept/changes/pre_state{root_digest,docs[base64 全部文档],protection[base64]}/post_state/by/at/reason/receipt_digest）；返回 nf-term-change-apply-result/1；无可替换项→NF-TCP-003", term_change_cmd.cmd_apply)
    p.add_argument("--plan", default=None, metavar="JSON|FILE", help="preview 生成的 nf-term-change-plan/1（内联 JSON / 文件 / - stdin）；与 --old/--new 二选一")
    p.add_argument("--old", default=None, metavar="TERM", help="不给 --plan 时按当前文档重算 plan 的旧术语")
    p.add_argument("--new", default=None, metavar="TERM", help="不给 --plan 时按当前文档重算 plan 的新术语")
    p.add_argument("--decisions", default=None, metavar="JSON|FILE", help="逐处决定 {occ_id:replace|keep}（内联 JSON / 文件 / - stdin）；replaceable 每处必须给；protected 可省略（自动 keep）")
    p.add_argument("--confirm", action="store_true", help="显式确认已逐处审核 decisions 并允许批量替换（缺→NF-TCP-003 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="具名操作人/批准人（必填，1..80 字符；缺→NF-TCP-003 零写）")
    p.add_argument("--reason", default=None, metavar="WHY", help="本次术语替换的理由（必填非空，1..300 字符；缺→NF-TCP-003 零写）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="带时区时间（缺省当前 UTC）")
    p.add_argument("--expect-plan-digest", dest="expect_plan_digest", default=None, metavar="HEX", help="期望的 plan_digest（不符→NF-TCP-005 stale 零写）")

    p = _tc_leaf("show", "只读：show <tcp_...|tcr_...|tcu_...>；返回 nf-term-change-show/1 {target,target_kind:plan|receipt|undo,status:preview|applied|undone|stale,plan?,receipt?,undo?,current_root_digest,show_digest}；存档/证据被篡改→NF-TCP-004；未知 id→NF-TCP-002；非法 id→NF-TCP-001", term_change_cmd.cmd_show)
    p.add_argument("target", metavar="ID", help="计划 tcp_... / 回执 tcr_... / 撤销 tcu_... 的 16 位 hex id")

    p = _tc_leaf("list", "只读：list 汇总 term-change-plans|receipts|undos 全部归档（id/digest/old→new/status/...），坏存档列入 invalid[] 不静默跳过；返回 nf-term-change-list/1 + list_digest；空 root 返回空清单", term_change_cmd.cmd_list)

    p = _tc_leaf("undo", "写操作（须 --confirm）：undo <tcr_...> [--by WHO] [--at T] [--reason TEXT]；校验回执/计划/证据（tamper→NF-TCP-004）、已有撤销→NF-TCP-003、当前 root_digest 与 receipt.post_state 不符（apply 后又被改）→NF-TCP-005 stale 零写；通过则把 receipt.pre_state 里全部文档按原字节精确写回（含非 canonical 空白与换行），receipt/plan 存档保留不变，写 term-change-undos/<tcr>.json（nf-term-change-undo/1 tcu_...），返回 nf-term-change-undo-result/1；重复 undo 拒绝零写；undo 后再改文档→verify/undo stale", term_change_cmd.cmd_undo)
    p.add_argument("target", metavar="RECEIPT", help="要撤销的回执 id（tcr_...）")
    p.add_argument("--confirm", action="store_true", help="显式确认把 receipt.pre_state 字节恢复回文档（缺→NF-TCP-003 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="谁执行撤销（缺省 user）")
    p.add_argument("--reason", default=None, metavar="WHY", help="撤销理由（缺省 undo <receipt_id>）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="带时区时间（缺省当前 UTC）")

    p = _tc_leaf("verify", "只读 fail-closed：verify [TARGET] [--plan <JSON|FILE|->]；无目标=校验全部归档完整性/交叉引用/证据（tamper→NF-TCP-004，stale 计入 counts.stale 不报错）；TARGET=tcp_/tcr_/tcu_：存档自洽+证据+当前状态（计划未应用且 root 不符→NF-TCP-005；回执/撤销当前既不等于 post_state 也不等于 pre_state→NF-TCP-005）；--plan：校验外部计划 closed/digest/id、root_digest 是否仍等于当前、按当前源重算一致（stale→NF-TCP-005，伪造/篡改→NF-TCP-004）；返回 nf-term-change-verify/1 {verified:true,scope{kind:all|plan|receipt|undo|plan_input,target?},counts{plans,receipts,undos,stale,invalid},items[{kind,id,digest,state:current|applied|undone|stale}],checks[],current_root_digest,verify_digest}；不自动修复", term_change_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="可选：tcp_/tcr_/tcu_ id（不给则全量校验归档）")
    p.add_argument("--plan", default=None, metavar="JSON|FILE", help="校验外部 nf-term-change-plan/1（内联 JSON / 文件 / - stdin）")

    # ---------------------------------------------------------------- outline (V7-30)
    olp = sub.add_parser("outline", help="V7-30 大纲拖拽双向同步（确定性 move 原子动作）：nf-outline-doc/1 有序章节树（id/number/title/children/blocks）+ xrefs + history；move-preview 只读零写重算层级编号/派生 ID/全部 xref to+label/正文 heading，给出 before/after 树与逐项 changes、content_hash 前后一致；非法 move（环/坏 parent/越界 index/no-op）拒；move-apply 须 --confirm+具名 --by+非空 --reason 且计划仍对应当前文档字节，写新 revision+history+旧版本归档+receipt(pre_state 原始字节 base64)；undo 精确恢复移动前字节/revision，receipt/plan 保留，改后再 undo→stale；tamper→NF-OL-004、stale→NF-OL-005；show/list/verify；纯 Python CLI/模块，未接 Rust op/MCP/Studio（真实 GUI 拖拽未做）", description="V7-30 大纲拖拽双向同步（outline move sync）：create|move-preview|move-apply|show|list|undo|verify（草稿创建文档；章节树移动、层级编号/派生 ID/xref/正文 heading 同步、内容不丢、可撤销）")
    _add_json_flag(olp)
    olp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 outline-docs/、outline-plans|receipts|undos/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    olsub = olp.add_subparsers(dest="outline_cmd", required=True, parser_class=NfParser)

    def _ol_leaf(name: str, help_text: str, func):
        pp = leaf(olsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _ol_leaf("create", "写（须 --confirm）：create <DRAFT.json|-> → 读 nf-outline-doc/1 草稿（closed；必需 schema,id,title,sections；xrefs? 缺省 []；revision 必须省略或为 1；history 必须省略或为 []；doc_digest 可省略由本命令按内容计算，给出须复算一致）→ 复用既有文档结构校验（编号 sec-<number>/首块 heading 文本/xref 解析/长度限制；非法→NF-OL-001 零写）→ 写 outline-docs/<outl_id>.json（canonical JSON+LF 原子写；已存在相同内容→idempotent 不写；已有不同内容→NF-OL-001 零写不覆盖；缺 --confirm→NF-OL-003 零写）→ nf-outline-doc-create-result/1 {schema,action:doc-create,doc_id,idempotent,doc_digest,revision:1,sections,xrefs,path,result_digest}；之后可 outline move-preview/show/verify", outline_cmd.cmd_create)
    p.add_argument("file", metavar="DRAFT.json", help="nf-outline-doc/1 草稿路径、内联 JSON、@文件或 -（stdin）")
    p.add_argument("--confirm", action="store_true", help="显式确认写大纲文档（缺→NF-OL-003 零写）")

    p = _ol_leaf("move-preview", "只读零写：move-preview --id <sec-id> [--parent <sec-id|root>] --index N [--doc <outl_...>]；从 outline-docs/*.json 当前 nf-outline-doc/1 计算一次确定性 move（先 detach 再 insert，index 为 detach 后父 children 的 0 基插入位置；parent 缺省/root=顶层；from 与 to.parent 均为移动前命名空间）：重算整棵树层级编号 1,1.1,1.1.1… → ID 派生 sec-<number>（id_changes old→new）→ 全部 xref.to 更新到新 ID、xref.label 更新为新编号+标题 → 各正文 heading 块 text 同步；返回 closed nf-outline-move-preview/1 {schema,id:omp_<16hex>,doc_id,base_revision,base_doc_digest,base_doc_sha256,from,from_after,to{parent,parent_after,index},before_tree,after_tree,numbering_changes[{id_before,id_after,title,number_before,number_after}],id_changes,id_changes,xref_changes[{id,from,to_before,to_after,label_before,label_after}],body_heading_changes[{block_id,section_before,section_after,text_before,text_after}],content_hash_before,content_hash_after,block_counts_before,block_counts_after,summary,preview_digest}；非法 move（from/parent 不存在、移入自身或后代成环、index 越界或负、no-op）→NF-OL-001 零写；同输入 preview_digest 确定、不写任何文件", outline_cmd.cmd_move_preview)
    p.add_argument("--id", required=True, metavar="SEC_ID", help="要移动的章节 id（移动前命名空间，sec-<编号>，如 sec-1.2）")
    p.add_argument("--parent", default=None, metavar="SEC_ID|root", help="新父章节 id（移动前命名空间）；root 或缺省=顶层")
    p.add_argument("--index", required=True, type=int, metavar="N", help="插入位置（0 基；先 detach 源节点后计；0..父 children 长度）")
    p.add_argument("--doc", default=None, metavar="OUTL_ID", help="大纲文档 id（outline-docs/<id>.json）；目录只有 1 个文档时可省略")

    p = _ol_leaf("move-apply", "写操作（须 --confirm + 具名 --by + 非空 --reason）：move-apply (--plan <JSON|FILE|-> | --id <sec-id> [--parent <sec-id|root>] --index N [--doc <outl_...>]) [--expect-plan-digest HEX] [--at T]；校验 plan closed/preview_digest/id（tamper→NF-OL-004）→ 该计划已有回执/重复 apply→NF-OL-003 零写 → 当前文档字节 != plan.base_doc_sha256 或 --expect-plan-digest 不符→NF-OL-005 stale 零写 → 按当前文档重算 preview 与传入比对（不符→NF-OL-004）；通过才写：outline-plans/<omp>.json、旧版本归档 outline-docs/versions/<doc>/v<旧rev>.json（原样字节）、outline-docs/<doc>.json 新 revision（canonical+LF，history 追加 move 条目：plan/receipt/from→from_after/parent_before→parent_after/index/by/at/reason/previous_digest；编号/ID/heading/xref 全部同步；旧版本保留）、outline-receipts/<omr>.json（内嵌 preview、pre_state 旧原文 base64+sha、post_state sha/doc_digest/revision、old_version_path、changes、by/at/reason、receipt_digest）；返回 nf-outline-move-apply-result/1 {applied:true,...,apply_digest}", outline_cmd.cmd_move_apply)
    p.add_argument("--plan", default=None, metavar="JSON|FILE", help="move-preview 输出的 nf-outline-move-preview/1（内联 JSON / 文件 / - stdin）；与 --id/--parent/--index/--doc 二选一")
    p.add_argument("--id", default=None, metavar="SEC_ID", help="不给 --plan 时：要移动的章节 id")
    p.add_argument("--parent", default=None, metavar="SEC_ID|root", help="不给 --plan 时：新父章节 id；root 或缺省=顶层")
    p.add_argument("--index", default=None, type=int, metavar="N", help="不给 --plan 时：插入位置（0 基，先 detach 再 insert）")
    p.add_argument("--doc", default=None, metavar="OUTL_ID", help="不给 --plan 时：大纲文档 id（缺省目录只有 1 个文档时自动取）")
    p.add_argument("--confirm", action="store_true", help="显式确认已审核 preview 并允许改写大纲文档/写回执（缺→NF-OL-003 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="具名操作人/批准人（必填 1..200 字符；缺→NF-OL-003 零写）")
    p.add_argument("--reason", default=None, metavar="WHY", help="本次大纲移动的理由（必填非空 1..300；缺→NF-OL-003 零写）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="带时区时间（缺省当前 UTC）")
    p.add_argument("--expect-plan-digest", dest="expect_plan_digest", default=None, metavar="HEX", help="期望的 preview_digest（不符→NF-OL-005 stale 零写）")

    p = _ol_leaf("show", "只读：show <outl_...|omp_...|omr_...|omu_...>；返回 nf-outline-show/1 {target,target_kind:doc|plan|receipt|undo,status:current|preview|applied|undone|stale,doc?,plan?,receipt?,undo?,current_doc_digest,current_doc_sha256,show_digest}；存档/证据被篡改→NF-OL-004；未知 id→NF-OL-002；非法 id→NF-OL-001", outline_cmd.cmd_show)
    p.add_argument("target", metavar="ID", help="文档 outl_... / 计划 omp_... / 回执 omr_... / 撤销 omu_...")

    p = _ol_leaf("list", "只读：list 汇总 outline-docs/outline-plans/outline-receipts/outline-undos（docs/plans/receipts/undos + status），坏存档列入 invalid[] 不静默跳过；返回 nf-outline-list/1 + counts + list_digest；空 root 返回空清单且不建目录", outline_cmd.cmd_list)

    p = _ol_leaf("undo", "写操作（须 --confirm）：undo <omr_...|omp_...> [--by WHO] [--at T] [--reason TEXT] [--expect-receipt-digest HEX]；校验回执/计划/证据（tamper→NF-OL-004）、已有撤销→NF-OL-003、当前文档字节必须等于 receipt.post_state（apply 后又被改/叠加其他 move→NF-OL-005 stale 零写）；通过则按 receipt.pre_state base64 精确写回移动前原始字节（含空白/格式差异），恢复 revision/history；receipt/plan/旧版本归档保留不变，写 outline-undos/<omr>.json（nf-outline-move-undo/1 omu_...），返回 nf-outline-move-undo-result/1；重复 undo 拒绝零写；undo 后再改文档→verify/undo stale", outline_cmd.cmd_undo)
    p.add_argument("target", metavar="RECEIPT|PLAN", help="要撤销的回执 id（omr_...）或已应用的计划 id（omp_...）")
    p.add_argument("--confirm", action="store_true", help="显式确认把 receipt.pre_state 原始字节恢复回大纲文档（缺→NF-OL-003 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="谁执行撤销（缺省 user）")
    p.add_argument("--reason", default=None, metavar="WHY", help="撤销理由（缺省 undo <receipt_id>）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="带时区时间（缺省当前 UTC）")
    p.add_argument("--expect-receipt-digest", dest="expect_receipt_digest", default=None, metavar="HEX", help="期望的 receipt_digest（不符→NF-OL-005 stale 零写）")

    p = _ol_leaf("verify", "只读 fail-closed：verify [TARGET] [--plan <JSON|FILE|->]；无目标=校验全部归档完整性/交叉引用/证据（tamper→NF-OL-004；stale 计入 counts.stale 不报错）；TARGET=outl_/omp_/omr_/omu_：存档自洽+证据+当前状态（计划未应用而文档不符、回执/撤销当前状态不符→NF-OL-005）；--plan：校验外部 preview 计划 closed/digest/id、当前文档字节仍等于 base_doc_sha256、按当前文档重算一致（stale→NF-OL-005，伪造/篡改→NF-OL-004）；返回 nf-outline-verify/1 {verified:true,scope{kind:all|doc|plan|receipt|undo|plan_input,target?},counts{docs,plans,receipts,undos,stale,invalid},items[{kind,id,digest,state:current|applied|undone|stale}],checks[],verify_digest}；不自动修复", outline_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="可选：outl_/omp_/omr_/omu_ id（不给则全量校验归档）")
    p.add_argument("--plan", default=None, metavar="JSON|FILE", help="校验外部 nf-outline-move-preview/1（内联 JSON / 文件 / - stdin）")

    # ---------------------------------------------------------------- duplicate (V7-31)
    dpp = sub.add_parser("duplicate", help="V7-31 重复内容合并（nf-duplicate-scan/1 + merge-to-shared）：扫描 duplicate-docs/*.json 的真实 blocks（regularized exact + shingle/Jaccard near 相似组，每条 path/pointer/block_id 可定位、similarity/explain 可复算）→ 只读提示零写、永不阻断保存/不自动改；merge 需 --group + --confirm + 具名 --by + 非空 --reason，创建 V7-24 兼容 shared-blocks/<sbl>（id/body/revision/digest/history）并把组内出现块替换为 shared_block_ref，其他块不变，写 scan/plan/receipt（pre_state 原始字节快照）与历史；undo 精确恢复合并前全部文档字节并把新建共享块归档到 duplicate-undos/<drc>/；tamper→NF-DUP-004、stale→NF-DUP-005；show/list/verify fail-closed；纯 Python CLI")
    _add_json_flag(dpp)
    dpp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 duplicate-docs/、duplicate-scans|plans|receipts|undos/、shared-blocks/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    dpsub = dpp.add_subparsers(dest="duplicate_cmd", required=True, parser_class=NfParser)

    def _dp_leaf(name: str, help_text: str, func):
        pp = leaf(dpsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    def _dp_scan_args(pp):
        pp.add_argument("--threshold", default=None, metavar="0..1", help="near 组的 Jaccard 阈值（0..1，最多 6 位小数；缺省 0.6）；低于阈值的对不组")
        pp.add_argument("--shingle", type=int, default=3, metavar="K", help="shingle 长度 K（2..8；缺省 3）")
        pp.add_argument("--min-tokens", dest="min_tokens", type=int, default=6, metavar="N", help="参与分组的最少 token 数（2..200 且 >= shingle；缺省 6；更短的 tiny 文本不计入分组）")

    p = _dp_leaf("scan", "只读零写：scan [--threshold 0.6] [--shingle 3] [--min-tokens 6]；扫描 duplicate-docs/*.json 全部 nf-duplicate-doc/1 文档的可扫描文本块（para/note/quote；heading 跳过；shared_block_ref 跳过），返回 nf-duplicate-scan/1 {schema,id:dup_<16hex>,root_digest,method{normalization,tokenization,shingle,threshold,threshold_ppm,min_tokens,exact,near,score},inputs[],groups[{id:dg_<16hex>,kind:exact|near,similarity(0..1),similarity_ppm,occurrences[{id,doc_id,path,pointer:/blocks/N,block_id,digest,text,preview}],explain{members[{occurrence,digest,tokens,shingles}],pairs[{a,b,intersection,union,jaccard_ppm}]}}],counts{documents,blocks,groups,groups_exact,groups_near,occurrences,skipped_tiny,skipped_refs},scan_digest}；exact=正规化后文本相同 similarity=1；near=贪心 complete-linkage 每对 Jaccard>=threshold，组分数=两两最小值；不建目录/不改任何文件/不阻断保存", duplicate_cmd.cmd_scan)
    _dp_scan_args(p)

    p = _dp_leaf("merge", "写操作（须 --confirm + 具名 --by + 非空 --reason）：merge (--group dg_... | --plan <JSON|FILE|->) [--expect-scan-digest HEX] [--at T] [--threshold/--shingle/--min-tokens]；按当前文档重算扫描/计划并核对摘要（tamper→NF-DUP-004；root/expect 不符→NF-DUP-005 stale 零写），创建 V7-24 兼容共享块（shared-blocks/<sbl>.json + versions/<sbl>/v1.json，id 由 title 派生、body=组内首个出现原文、revision=1、digest、history[{revision,previous_digest:null,by,at,changed:['body'],reason}]），把组内所有出现块替换为 {id,type:shared_block_ref,block_id,revision,digest}，其他块原样不变，文档 revision+1 + 重算 doc_digest（canonical JSON + LF）；写 duplicate-scans/<dup>.json、duplicate-plans/<dpl>.json、duplicate-receipts/<drc>.json（内嵌组原文/共享块记录/pre_state base64 原字节快照/post_state/changes 逐路径 old/new sha+doc_digest）；返回 nf-duplicate-merge-result/1；缺 confirm/by/reason→NF-DUP-003 零写；同计划重复 merge→NF-DUP-003", duplicate_cmd.cmd_merge)
    p.add_argument("--group", default=None, metavar="DG_ID", help="要合并的重复组 id（dg_...，来自当前 scan）")
    p.add_argument("--plan", default=None, metavar="JSON|FILE", help="merge 计划 nf-duplicate-plan/1（内联 JSON / 文件 / - stdin）；与 --group 二选一")
    p.add_argument("--confirm", action="store_true", help="显式确认已审核该组并允许创建共享块/改写 duplicate-docs/写回执（缺→NF-DUP-003 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="具名操作人/批准人（必填 1..80 字符；缺→NF-DUP-003 零写）")
    p.add_argument("--reason", default=None, metavar="WHY", help="本次合并的理由（必填非空 1..200；缺→NF-DUP-003 零写）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="带时区时间（缺省当前 UTC）")
    p.add_argument("--expect-scan-digest", dest="expect_scan_digest", default=None, metavar="HEX", help="期望的 scan_digest（不符→NF-DUP-005 stale 零写）")
    _dp_scan_args(p)

    p = _dp_leaf("show", "只读：show <dup_...|dpl_...|drc_...|dru_...>；返回 nf-duplicate-show/1 {schema,target,target_kind:scan|plan|receipt|undo,status:current|preview|applied|undone|stale,scan?,plan?,receipt?,undo?,current_root_digest,show_digest}；tamper→NF-DUP-004；stale 只作 status 返回", duplicate_cmd.cmd_show)
    p.add_argument("target", metavar="ID", help="扫描 dup_ / 计划 dpl_ / 回执 drc_ / 撤销 dru_")

    p = _dp_leaf("list", "只读：list 汇总 duplicate-scans|plans|receipts|undos，坏存档列入 invalid[{kind,file,message}] 不静默跳过；返回 nf-duplicate-list/1 + counts + list_digest；空 root 返回空清单且不建目录", duplicate_cmd.cmd_list)

    p = _dp_leaf("undo", "写操作（须 --confirm）：undo <drc_...> [--by WHO] [--at T] [--reason TEXT] [--expect-receipt-digest HEX]；校验回执/计划/扫描/共享块证据（tamper→NF-DUP-004）、已有撤销→NF-DUP-003、当前文档 root_digest 必须等于 receipt.post_state.root_digest（合并后又被改→NF-DUP-005 stale 零写）、共享块被 uses 引用→NF-DUP-005；通过则按 receipt.pre_state 精确恢复全部文档原始字节，把新建共享块的当前/版本字节归档到 duplicate-undos/<drc>/shared-block.json|shared-block-v1.json 并从 shared-blocks/ 移除（store 回到合并前）；receipt/plan/scan 保留；返回 nf-duplicate-undo-result/1", duplicate_cmd.cmd_undo)
    p.add_argument("target", metavar="RECEIPT", help="要撤销的合并回执 id（drc_...）")
    p.add_argument("--confirm", action="store_true", help="显式确认把 receipt.pre_state 原始字节恢复回文档并归档新建共享块（缺→NF-DUP-003 零写）")
    p.add_argument("--by", default=None, metavar="WHO", help="谁执行撤销（缺省 user）")
    p.add_argument("--reason", default=None, metavar="WHY", help="撤销理由（缺省 undo <receipt_id>）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="带时区时间（缺省当前 UTC）")
    p.add_argument("--expect-receipt-digest", dest="expect_receipt_digest", default=None, metavar="HEX", help="期望的 receipt_digest（不符→NF-DUP-005 stale 零写）")

    p = _dp_leaf("verify", "只读 fail-closed：verify [TARGET] [--scan <JSON|FILE|->] [--plan <JSON|FILE|->]；无目标=校验全部归档 closed/digest/证据/交叉引用/共享块与撤销归档（tamper→NF-DUP-004；历史/当前不一致计入 counts.stale 不报错）；TARGET=dup_/dpl_/drc_/dru_：校验存档自洽+证据+当前状态（计划未应用而文档不符、回执/撤销当前状态不符→NF-DUP-005）；--scan/--plan：校验外部 nf-duplicate-scan/1 / nf-duplicate-plan/1 closed/digest/id，root_digest 仍等当前且重算一致（stale→005、伪造→004）；返回 nf-duplicate-verify/1 {schema,verified,scope{kind,target},counts,items,checks,current_root_digest,verify_digest}", duplicate_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="可选：dup_/dpl_/drc_/dru_ id（不给则全量校验归档）")
    p.add_argument("--scan", default=None, metavar="JSON|FILE", help="校验外部 nf-duplicate-scan/1（内联 JSON / 文件 / - stdin）")
    p.add_argument("--plan", default=None, metavar="JSON|FILE", help="校验外部 nf-duplicate-plan/1（内联 JSON / 文件 / - stdin）")

    # ---------------------------------------------------------------- fact-conflict (V7-32)
    fcp = sub.add_parser("fact-conflict", help="V7-32 冲突内容并列对照（nf-fact-claims/1 → nf-fact-conflict/1 + nf-fact-resolution/1）：同一 fact_key 下把不同来源的 claim 版本（数字/文字表述可能矛盾）并列，comparison rows 逐 claim values/equal/distinct + differences，conflict 可见；每条 claim 带 source{kind,ref,path,pointer,quote,digest}（root 下 fact-sources/ 真实文档：.json 用 RFC6901 pointer、.txt|.md 用 /lines/N；quote 必须是该处原文子串；digest=来源原始字节 sha256；不符→source_status=stale）；show/build 只读零写、不自动采信；select 仅在 --confirm + 具名 human:<name> --by + 非空 --reason + 存在 --claim 下写 fact-resolutions/<fct>.json（receipt claim_id/by/at/reason/previous/conflict_digest/resolution_digest；不删其他 claims、不改 claims/来源文档；同 claim 幂等不写，换选/内容已变再确认追加 history[[previous 链]]），未选 state=unresolved，内容已变 state=stale；tamper→NF-FCT-004、stale→NF-FCT-005、写闸→NF-FCT-003；show/list/history/verify fail-closed；纯 Python CLI")
    _add_json_flag(fcp)
    fcp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 fact-claims/、fact-sources/、fact-resolutions/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    fcsub = fcp.add_subparsers(dest="fact_conflict_cmd", required=True, parser_class=NfParser)

    def _fc_leaf(name: str, help_text: str, func):
        pp = leaf(fcsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _fc_leaf("build", "只读零写：build <fact_key>；按当前 fact-claims/*.json + fact-sources/ 重算 nf-fact-conflict/1 {schema,id:fct_<16hex>,fact_key,label,claims[{id,value{number}|{text},display,source{kind,ref,path,pointer,quote,digest},by?,at?,stance?,source_status:ok|stale,source_issue}],comparison{columns,values(逐claim value),rows[{path:display|value.number|value.text,values(逐claim),equal,distinct}],differences,equal,why},conflict,conflict_digest,resolution(current receipt|null),history[],state:unresolved|resolved|stale,report_digest}；不自动选权威、不建目录不改任何文件", fact_conflict_cmd.cmd_build)
    p.add_argument("fact_key", metavar="FACT_KEY", help="事实键（如 limit.daily）")

    p = _fc_leaf("show", "只读：show <fct_...|fact_key> → nf-fact-conflict/1；有 resolution 存档则校验 closed/digest/history 链（tamper→NF-FCT-004）；当前内容 conflict_digest 与 current.conflict_digest 不符→state=stale（不报错，仍并列显示/可追引文）；未选→state=unresolved", fact_conflict_cmd.cmd_show)
    p.add_argument("target", metavar="ID|FACT_KEY", help="冲突 id fct_<16hex> 或 fact_key")

    p = _fc_leaf("list", "只读：列出全部 fact_key 的并列摘要（conflict_id/fact_key/label/claims/conflict/state/current_claim_id/current_by/history/conflict_digest）+ counts + list_digest；坏 resolution 存档/孤立存档进 invalid[{kind,file,message}] 不静默跳过；空 root 返回空清单且不建目录", fact_conflict_cmd.cmd_list)

    p = _fc_leaf("select", "写操作（须 --confirm + 具名 human:<name> --by + 非空 --reason + 存在的 --claim）：select <fct_...|fact_key> --claim <cl_...> [--expect-conflict-digest HEX] [--at T]；缺 confirm/by/reason/claim 或非 human by→NF-FCT-003 零写；未知 claim→NF-FCT-002 零写；expect/当前内容 stale→NF-FCT-005 零写；选定的 claim 记为权威写 fact-resolutions/<fct>.json（receipt claim_id/by/at/reason/previous/conflict_digest/resolution_digest，report 内容快照，history previous 链）；其他 claims 全部保留、fact-claims/fact-sources 不改；同一 claim 且内容未变→幂等不写；换选或内容已变后再确认→追加 history；返回 nf-fact-select-result/1", fact_conflict_cmd.cmd_select)
    p.add_argument("target", metavar="ID|FACT_KEY", help="冲突 id fct_<16hex> 或 fact_key")
    p.add_argument("--claim", default=None, metavar="CLAIM_ID", help="要选为权威的 claim id（cl_...；必填，缺→NF-FCT-003 零写）")
    p.add_argument("--confirm", action="store_true", help="显式确认以该 claim 为权威版本（缺→NF-FCT-003 零写）")
    p.add_argument("--by", default=None, metavar="human:NAME", help="具名人类决定者（必须 human:<name>；非 human/缺→NF-FCT-003 零写）")
    p.add_argument("--reason", default=None, metavar="WHY", help="为何以该版本为准（必填非空 1..300；缺→NF-FCT-003 零写）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="带时区时间（缺省当前 UTC）")
    p.add_argument("--expect-conflict-digest", dest="expect_conflict_digest", default=None, metavar="HEX", help="期望的当前 conflict_digest（不符→NF-FCT-005 stale 零写）")

    p = _fc_leaf("history", "只读：history <fct_...|fact_key> → nf-fact-history/1 {schema,conflict_id,fact_key,state,current(null|receipt),history[receipt...](previous 链),current_conflict_digest(null|hex),history_digest}；有效/过期不报错（state=resolved|stale|unresolved）；tamper→NF-FCT-004", fact_conflict_cmd.cmd_history)
    p.add_argument("target", metavar="ID|FACT_KEY", help="冲突 id fct_<16hex> 或 fact_key")

    p = _fc_leaf("verify", "只读 fail-closed：verify [TARGET] [--report <JSON|FILE|->]；无目标=校验全部 claims 文档/resolution 存档 closed+digest+history 链+可复算（tamper→NF-FCT-004；stale 计入 counts.stale 不报错）；TARGET=<fct_...|fact_key> 要求当前内容与 current 一致（stale→NF-FCT-005）；--report 校验外部 nf-fact-conflict/1 closed/digest/可复算，并与当前事实/存档一致（tamper→004；stale→005）；返回 nf-fact-verify/1 {schema,verified,scope{kind:all|fact|report_input,target},counts{facts,resolutions,conflicts,resolved,stale,invalid},items[{kind,id,digest,state}],checks[],verify_digest}", fact_conflict_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="ID|FACT_KEY", help="可选：fct_<16hex> 或 fact_key（不给则全量校验）")
    p.add_argument("--report", default=None, metavar="JSON|FILE", help="校验外部 nf-fact-conflict/1（内联 JSON / 文件 / - stdin）")

    # ---------------------------------------------------------------- version-matrix (V7-33)
    vmp = sub.add_parser("version-matrix", help="V7-33 版本矩阵（受众 × 语言 × 篇幅）：matrix-sources/<src>.json（nf-matrix-source/1：dimensions{audience[],language[],length[]} + units[{id,audiences[],lengths[],texts{lang:text},...}]）→ 按笛卡尔积逐格确定性派生 version-matrices/<vmt>.json（nf-version-matrix/1）：每格 status done|failed、text/summary 或 error{code,message}、source_unit_ids/depends_on、conditions[{dimension,value,rule}]、cell_digest；单格缺译文/无支持 locale/无单元仅该格 failed，其他格仍 done，build 不整体抛错；show 一眼看全（grid 行=audience×length 列=language，每格 conditions/units/digest/summary/error）；源变未重建→state=stale；impact 对当前源重算 affected（旧/新 cell_digest、reasons、changed_unit_ids）与 unaffected；rebuild --affected-only --confirm 只替换 affected 格、保留 unaffected cell/cell_digest、更新 source digest/revision/history/matrix_digest；tamper→NF-VM-003、stale→NF-VM-005、写闸→NF-VM-004；build|show|list|impact|rebuild|verify 纯 Python CLI；未接 Rust op/MCP/Studio")
    _add_json_flag(vmp)
    vmp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 matrix-sources/、version-matrices/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    vmsub = vmp.add_subparsers(dest="version_matrix_cmd", required=True, parser_class=NfParser)

    def _vm_leaf(name: str, help_text: str, func):
        pp = leaf(vmsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _vm_leaf("build", "写（须 --confirm）：build <src_...|matrix-sources/*.json> → 校验 nf-matrix-source/1 closed/doc_digest，按 audience×language×length 全笛卡尔积确定性派生每格（audience/length 选 units；language 取 unit.texts[language] 原文逐字选择、绝不翻译；full 用空行连接、其它用换行），单格失败写入该格 error 不影响其他格；写 version-matrices/<vmt>.json（canonical + LF；含 source{id,digest,path}、source_snapshot、cells、counts、revision/mode/affected_keys/history、matrix_digest）；已存在且内容等价→幂等不写，源已变→按 full 重建 revision+1；缺 --confirm→NF-VM-004 零写", version_matrix_cmd.cmd_build)
    p.add_argument("source", metavar="SOURCE", help="源文档：src_<id> 或 <root>/matrix-sources/<id>.json（须在 root 下）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入矩阵存档（缺→NF-VM-004 零写）")

    p = _vm_leaf("show", "只读：show [vmt_<16hex>|src_<...>] [--matrix ID] → nf-version-matrix-show/1 {state:current|stale, stale, stale_reasons, matrix(完整 nf-version-matrix/1), impact(可能 null), grid{columns,rows[{audience,length,cells[{language,key,status,conditions,source_unit_ids,depends_on,cell_digest,error?}]}]}, show_digest}；失败格原样显示不拖累；源变未重建→state=stale 不报错；tamper→NF-VM-003；不存在→NF-VM-002", version_matrix_cmd.cmd_show)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="vmt_<16hex> 或 src_<...>（也可用 --matrix）")
    p.add_argument("--matrix", default=None, metavar="ID", help="矩阵 id vmt_<16hex> 或源 id src_<...>")

    p = _vm_leaf("impact", "只读：impact [ID] [--matrix ID] → nf-version-matrix-impact/1 {matrix_id,source_id,old/current_source_digest,source_changed,dimensions_changed,changed_units[{id,kind:added|removed|changed,old_digest,new_digest}],changed_unit_ids,added_keys,removed_keys,affected[{key,old_digest,new_digest,old_status,new_status,reasons[cell_added|cell_removed|dependency_changed|digest_changed|conditions_changed],changed_unit_ids}],unaffected_keys,counts,stale,impact_digest}；按当前源重算全部格：依赖变更 unit / 条件变化 / 重算摘要变 / 增删格→affected，其余 unaffected 且 old_digest==new_digest；tamper→NF-VM-003；源缺失→NF-VM-002", version_matrix_cmd.cmd_impact)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="vmt_<16hex> 或 src_<...>（也可用 --matrix）")
    p.add_argument("--matrix", default=None, metavar="ID", help="矩阵 id vmt_<16hex> 或源 id src_<...>")

    p = _vm_leaf("list", "只读：扫描 version-matrices/*.json → nf-version-matrix-list/1 {matrices[{matrix_id,source_id,title,revision,mode,state:current|stale,stale_reasons,counts,affected,unaffected,matrix_digest}], invalid[{kind:matrix|source,file,message}], counts{matrices,current,stale,invalid}, list_digest}；坏存档/被篡改进 invalid 不静默跳过；空 root 返回空清单且不建目录", version_matrix_cmd.cmd_list)

    p = _vm_leaf("rebuild", "写（须 --confirm）：rebuild [ID] [--matrix ID] [--affected-only] --confirm → 取当前源重算 impact；--affected-only 只替换 affected 格（含新增/移除/条件变化），unaffected 的 cell 对象与 cell_digest 原样保留（重算相等才保留，否则 NF-VM-003 零写）；更新 source digest/source_snapshot/dimensions/title/counts/revision/mode/affected_keys/history/matrix_digest；未带 --affected-only 为 full 全量重算；源未变→幂等不写；缺 --confirm→NF-VM-004 零写；tamper→NF-VM-003；不存在的矩阵/源→NF-VM-002；返回 nf-version-matrix-build-result/1", version_matrix_cmd.cmd_rebuild)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="vmt_<16hex> 或 src_<...>（也可用 --matrix）")
    p.add_argument("--matrix", default=None, metavar="ID", help="矩阵 id vmt_<16hex> 或源 id src_<...>")
    p.add_argument("--affected-only", dest="affected_only", action="store_true", help="只重算 affected 格并保留 unaffected 的 cell/cell_digest")
    p.add_argument("--confirm", action="store_true", help="显式确认写入矩阵存档（缺→NF-VM-004 零写）")

    p = _vm_leaf("verify", "只读 fail-closed：verify [ID] [--matrix ID]；无目标=全量扫描 version-matrices/*.json，校验 closed/各层 digest/cell_digest/counts/history/基于 source_snapshot 可复算 + 源 doc_digest（tamper→NF-VM-003；源缺失/source digest 变化计入 counts.stale 不报错）；TARGET/--matrix 要求矩阵 current（stale→NF-VM-005）；返回 nf-version-matrix-verify/1 {schema,verified,scope{kind:all|matrix,target},counts{matrices,sources,cells,done,failed,stale,invalid},items[{kind,id,digest,state}],checks[],verify_digest}", version_matrix_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="可选：vmt_<16hex> 或 src_<...>（不给则全量校验）")
    p.add_argument("--matrix", default=None, metavar="ID", help="矩阵 id vmt_<16hex> 或源 id src_<...>")

    # ---------------------------------------------------------------- length-variant (V7-34)
    lvp = sub.add_parser("length-variant", help="V7-34 长短版派生：length-sources/<ls>.json（nf-length-source/1：units[{id,order,priority,text}]，order 文档顺序，priority 越小越优先）→ 抽取式派生 length-variants/<lvs>.json（nf-length-variant-set/1）：short=200 字 / long=800 字 / full 全版 / custom=N（--targets 可改）；按 (priority,order) 取整段 unit，放不下仅在 unit 内取不超过剩余预算的最长句末/换行（优先）或从句标点（回退）安全前缀并记 unit_refs.range；text 逐字由源切片空行连接（不新增句子/token，不需 LLM）；字数=非空白 Unicode 码点数；target 放不下任何整段/安全前缀→status=failed+error（不编造填充）；各长度 variant 双向 links；源改→impact changed_units/affected/reasons 与 reproject --affected-only --confirm 只更 affected、unaffected 对象/digest 原样保留；stale/tamper/verify；纯 Python CLI；未接 Rust op/MCP/Studio")
    _add_json_flag(lvp)
    lvp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 length-sources/、length-variants/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    lvsub = lvp.add_subparsers(dest="length_variant_cmd", required=True, parser_class=NfParser)

    def _lv_leaf(name: str, help_text: str, func):
        pp = leaf(lvsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _lv_leaf("build", "写（须 --confirm）：build <ls_...|length-sources/*.json> [--targets SPEC] → 校验 nf-length-source/1 closed/doc_digest；默认 target 200/800/full；按 (priority 升序, order 升序) 取整段 unit，放不下取最长安全句末/从句前缀（记 range/excerpted）并停止，text 逐字由源切片空行连接；full 取全部 unit（order 序）target=actual；不编造事实，放不下→failed error{no_units|target_too_small}；各 variant links 双向；写 length-variants/<lvs>.json（canonical+LF）；已有等价→幂等不写，变化→full 重建 revision+1；缺 --confirm→NF-LV-004 零写", length_variant_cmd.cmd_build)
    p.add_argument("source", metavar="SOURCE", help="源文档：ls_<id> 或 <root>/length-sources/<id>.json（须在 root 下）")
    p.add_argument("--targets", default=None, metavar="SPEC", help="目标配置（缺省 short=200,long=800,full）：逗号分隔 short=N|long=N|custom=N|full")
    p.add_argument("--confirm", action="store_true", help="显式确认写入变体组存档（缺→NF-LV-004 零写）")

    p = _lv_leaf("show", "只读：show [TARGET] [--set ID] → nf-length-variant-show/1 {state:current|stale, stale, stale_reasons, set(完整 nf-length-variant-set/1), impact(可能 null), show_digest}；TARGET/--set 接受 lvs_<16hex> 或 ls_<...>；stale 不报错；tamper→NF-LV-003；不存在→NF-LV-002", length_variant_cmd.cmd_show)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="lvs_<16hex> 或 ls_<...>（也可用 --set）")
    p.add_argument("--set", dest="set_id", default=None, metavar="ID", help="变体组 id lvs_<16hex> 或源 id ls_<...>")

    p = _lv_leaf("links", "只读：links [TARGET] [--set ID] → nf-length-variant-links/1 {set_id,source_id,state,nodes[{id,kind,target,status,links}],edges[{from,from_kind,to,to_kind,bidirectional}],all_bidirectional,counts{variants,edges},links_digest}；检查同 source group 各长度 variant 双向互链", length_variant_cmd.cmd_links)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="lvs_<16hex> 或 ls_<...>（也可用 --set）")
    p.add_argument("--set", dest="set_id", default=None, metavar="ID", help="变体组 id lvs_<16hex> 或源 id ls_<...>")

    p = _lv_leaf("impact", "只读：impact [TARGET] [--set ID] [--targets SPEC] → nf-length-variant-impact/1 {set_id,source_id,old/current_source_digest,source_changed,targets_changed,changed_units[{id,kind:added|removed|changed,old_digest,new_digest}],changed_unit_ids,added_ids,removed_ids,affected[{variant_id,kind,old_digest,new_digest,old_status,new_status,old_target,new_target,reasons[variant_added|variant_removed|dependency_changed|target_changed|digest_changed],changed_unit_ids}],unaffected_ids,counts,stale,impact_digest}；按当前源/目标重算并与存档比较；源缺失→NF-LV-002", length_variant_cmd.cmd_impact)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="lvs_<16hex> 或 ls_<...>（也可用 --set）")
    p.add_argument("--set", dest="set_id", default=None, metavar="ID", help="变体组 id lvs_<16hex> 或源 id ls_<...>")
    p.add_argument("--targets", default=None, metavar="SPEC", help="预览目标配置变化（缺省用存档 targets）")

    p = _lv_leaf("list", "只读：扫描 length-variants/*.json → nf-length-variant-list/1 {sets[{set_id,source_id,title,revision,mode,state,stale_reasons,counts,affected,unaffected,set_digest}],invalid[{kind:set|source,file,message}],counts{sets,current,stale,invalid},list_digest}；坏存档/被篡改进 invalid；空 root 返回空清单且不写", length_variant_cmd.cmd_list)

    p = _lv_leaf("reproject", "写（须 --confirm）：reproject [TARGET] [--set ID] [--affected-only] [--targets SPEC] --confirm → 取当前源重算 impact；--affected-only 只替换 affected variants，unaffected variant 对象与 variant_digest 原样保留（并断言与重算相等，否则 NF-LV-003 零写）；--affected-only 不能增删 variant 种类；可 --targets 改现有目标值；更新 source digest/source_snapshot/title/targets/counts/revision/mode/affected_ids/history/set_digest；源未变且 targets 未变→幂等不写；缺 --confirm→NF-LV-004 零写；返回 nf-length-variant-build-result/1", length_variant_cmd.cmd_reproject)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="lvs_<16hex> 或 ls_<...>（也可用 --set）")
    p.add_argument("--set", dest="set_id", default=None, metavar="ID", help="变体组 id lvs_<16hex> 或源 id ls_<...>")
    p.add_argument("--affected-only", dest="affected_only", action="store_true", help="只重投影 affected variants 并保留 unaffected 对象/variant_digest")
    p.add_argument("--targets", default=None, metavar="SPEC", help="可选：重投影使用的目标配置（缺省沿用存档 targets）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入变体组存档（缺→NF-LV-004 零写）")

    p = _lv_leaf("verify", "只读 fail-closed：verify [TARGET] [--set ID]；无目标=全量扫描 length-variants/*.json，校验 closed/各层 digest/variant_digest/links 双向/抽取式可追（text==切片拼接）/基于 source_snapshot 可复算/counts/history + 源 doc_digest（tamper→NF-LV-003；源缺失/source digest 变化计入 counts.stale 不报错）；TARGET/--set 要求 current（stale→NF-LV-005）；返回 nf-length-variant-verify/1 {schema,verified,scope{kind:all|set,target},counts{sets,sources,variants,done,failed,stale,invalid},items[{kind,id,digest,state}],checks[],verify_digest}", length_variant_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="ID", help="可选：lvs_<16hex> 或 ls_<...>（不给则全量校验）")
    p.add_argument("--set", dest="set_id", default=None, metavar="ID", help="变体组 id lvs_<16hex> 或源 id ls_<...>")

    # ---------------------------------------------------------------- card-writeback (V7-35)
    cwp = sub.add_parser("card-writeback", help="V7-35 卡片回写源：writeback-units/<wu>.json（nf-writeback-unit/1；unit-create 从草稿创建 revision=1 要点单元，写须 --confirm）→ writeback-cards/<wc>.json（nf-writeback-card/1，初始 text==unit.text，provenance 解析到真实 unit id/digest/revision，可多卡同源）。编辑卡显式选两条路：writeback=先只读 preview 给卡片 old→new diff + 源 unit old→new diff + 同源其他卡 affected → apply 须 preview_digest+--confirm+human:<name> --by+非空 --reason，升源 revision 并把旧 text/旧 digest 留在 unit.history，原卡 rebased；only_card=仅卡本地 override（only_this_form=true + override.local_override），源文件字节/digest/revision/history 绝对不变；改卡/改源后旧预览 stale→NF-CWB-005 零写；reproject 只刷新受影响的非本地覆盖卡；undo 撤销最近回执（writeback/only_card 均可，恢复前态，追加历史，回执/撤销记录保留）；tamper→NF-CWB-003；缺 confirm→NF-CWB-004 零写；verify 校验摘要链/回执/撤销/来源；纯 Python CLI；未接 Rust op/MCP/Studio")
    _add_json_flag(cwp)
    cwp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 writeback-units/writeback-cards/writeback-receipts/writeback-undos；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    cwsub = cwp.add_subparsers(dest="card_writeback_cmd", required=True, parser_class=NfParser)

    def _cw_leaf(name: str, help_text: str, func):
        pp = leaf(cwsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _cw_leaf("unit-create", "写（须 --confirm）：unit-create <DRAFT.json|-> → 读 nf-writeback-unit/1 草稿 {schema,id,title,text,unit_digest?}（closed；revision=1/history=[] 由系统生成，草稿带 revision/history 或额外字段→NF-WBS-001 零写；unit_digest 可省由内容计算，给出则须复算一致）→ 写 writeback-units/<wu_id>.json（canonical JSON+LF 原子写；已有相同内容→idempotent 不写；已有不同内容→NF-WBS-001 零写不覆盖）→ nf-writeback-unit-create-result/1 {schema,action:unit-create,unit_id,idempotent,unit_digest,revision:1,path,result_digest}；缺 --confirm→NF-WBS-004 零写；坏 JSON→NF-WBS-001", card_writeback_cmd.cmd_unit_create)
    p.add_argument("file", metavar="UNIT.json", help="nf-writeback-unit/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写要点单元文件（缺→NF-WBS-004 零写）")

    p = _cw_leaf("derive", "写（须 --confirm）：derive <wu_...> --card wc_... --confirm → 从真实要点单元 text 派生初始卡片：text==unit.text、only_this_form=false、provenance{derived_from_unit:true,unit_id,unit_digest,revision}、history=[]；多张卡可源自同一 unit；写 writeback-cards/<wc>.json（canonical+LF，原子写）；同 id 已存在且等价→idempotent 不写，不同→NF-CWB-001 不覆盖；缺 --confirm→NF-CWB-004 零写", card_writeback_cmd.cmd_derive)
    p.add_argument("unit", metavar="UNIT", help="源要点单元 id wu_<小写标识符>（writeback-units/<id>.json 必须存在且 closed/digest 有效）")
    p.add_argument("--card", required=True, metavar="CARD", help="新卡片 id wc_<小写标识符>")
    p.add_argument("--confirm", action="store_true", help="显式确认写卡片文件（缺→NF-CWB-004 零写）")

    p = _cw_leaf("show", "只读：show <wc_...|wu_...> → nf-writeback-show/1 {target,target_kind,state:current|stale,stale,stale_reasons,card(完整卡或 null),unit(完整 nf-writeback-unit/1),cards[{card_id,text,only_this_form,state,card_digest}],show_digest}；卡片来源 unit_id/provenance 可解析；only_this_form=true 的本地覆盖卡始终 current（不随源变更 stale）；非本地覆盖卡 provenance 落后→stale(source-unit-changed)；tamper→NF-CWB-003；不存在→NF-CWB-002", card_writeback_cmd.cmd_show)
    p.add_argument("target", metavar="TARGET", help="wc_<卡片> 或 wu_<要点单元>")

    def _cw_edit_args(pp, *, with_preview: bool):
        pp.add_argument("card", metavar="CARD", help="卡片 id wc_<...>")
        pp.add_argument("--mode", required=True, metavar="MODE", help="writeback（回写源）| only_card（仅改此卡）")
        pp.add_argument("--text", default=None, metavar="TEXT", help="卡片新文本（须非空非纯空白；与 --text-file 二选一）")
        pp.add_argument("--text-file", dest="text_file", default=None, metavar="FILE", help="从 UTF-8 文件读卡片新文本")
        if with_preview:
            pp.add_argument("--preview", action="store_true", help="必须给出：edit 只提供只读预览（等价 preview）")

    p = _cw_leaf("preview", "只读零写：preview <CARD> --mode writeback|only_card --text TEXT|--text-file FILE → nf-writeback-preview/1 {card_id,unit_id,mode,old_text,new_text,card_diff{old_text,new_text,old_card_digest,changed},source_diff(writeback: {unit_id,old_text,new_text,old_unit_digest,new_unit_digest,old_revision,new_revision}; only_card: null),affected[{card_id,only_this_form,action:reproject_after_writeback|keep_local_override,current_text,projected_text,would_change}],expected{only_this_form,source_changed,other_cards_stale_after_apply},base{card_digest,unit_digest,unit_revision},preview_digest}；不改任何文件/不建目录；同输入同 preview_digest；卡片 stale→NF-CWB-005；新文本与现文本相同/空→NF-CWB-001", card_writeback_cmd.cmd_preview)
    _cw_edit_args(p, with_preview=False)

    p = _cw_leaf("edit", "只读零写：edit <CARD> --preview --mode writeback|only_card --text TEXT|--text-file FILE → 与 preview 相同（卡片 old→new diff + writeback 的源 diff + affected；only_card 的 source_diff=null）；缺 --preview→NF-CWB-001（写请用 apply）", card_writeback_cmd.cmd_edit)
    _cw_edit_args(p, with_preview=True)

    p = _cw_leaf("apply", "写（须 --confirm+human:<name> --by+非空 --reason+--preview-digest）：apply <CARD> --mode writeback|only_card --text TEXT|--text-file FILE --preview-digest HEX64 [--confirm --by human:<name> --reason TEXT] → 先按当前状态重算 preview，digest 不符→NF-CWB-005 零写；writeback：unit.text=new、revision+1、旧 text/digest 追加进 unit.history（旧版保留）、unit_digest 重算，被编辑卡 rebased 到新源并清 override，其他非本地覆盖同源卡列入 affected_card_ids 且变 stale 待 reproject；only_card：只写卡 text/only_this_form=true/override.local_override，unit 文件字节/digest/revision/history 绝对不变；写 writeback-receipts/<wr>.json（closed）与卡片；返回 nf-writeback-apply-result/1；缺 confirm→NF-CWB-004 零写；by/reason/preview-digest 非法→NF-CWB-001 零写", card_writeback_cmd.cmd_apply)
    p.add_argument("card", metavar="CARD", help="卡片 id wc_<...>")
    p.add_argument("--mode", required=True, metavar="MODE", help="writeback | only_card")
    p.add_argument("--text", default=None, metavar="TEXT", help="卡片新文本（与 preview 时相同）")
    p.add_argument("--text-file", dest="text_file", default=None, metavar="FILE", help="从 UTF-8 文件读卡片新文本")
    p.add_argument("--preview-digest", dest="preview_digest", default=None, metavar="HEX64", help="preview 返回的 preview_digest（防旧预览/改卡改源后误写）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-CWB-004 零写）")
    p.add_argument("--by", default=None, metavar="ACTOR", help="具名操作者 human:<name>（如 human:editor）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空原因（1..300 字符）")

    p = _cw_leaf("reproject", "写（须 --confirm+human:<name> --by+非空 --reason）：reproject <wc_...|wu_...> → 取当前 unit，把引用它且 provenance 落后的非 only_this_form 卡片 text 刷新为 unit.text、provenance 更新为当前 revision/digest、history 追加 action=reproject；only_this_form=true 的本地覆盖卡不动；无受影响→idempotent 不写；返回 nf-writeback-reproject-result/1；缺 confirm→NF-CWB-004 零写", card_writeback_cmd.cmd_reproject)
    p.add_argument("target", metavar="TARGET", help="wu_<要点单元> 或任一 wc_<卡片>（按其 unit_id）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-CWB-004 零写）")
    p.add_argument("--by", default=None, metavar="ACTOR", help="具名操作者 human:<name>")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空原因")

    p = _cw_leaf("undo", "写（须 --confirm+human:<name> --by+非空 --reason）：undo <wr_回执id> → 仅当卡片与源单元当前摘要仍等于回执 applied 快照时撤销：writeback 恢复旧源 text（revision 再 +1，当前态追加进 unit.history，旧历史不丢）并把卡片恢复为回执前 text/only_this_form/override/provenance；only_card 只恢复卡片前态、源 unit 文件不写；卡片 history 追加 action=undo；写 writeback-undos/<wru>.json；回执/撤销记录保留；之后再改→NF-CWB-005 零写；缺 confirm→NF-CWB-004 零写", card_writeback_cmd.cmd_undo)
    p.add_argument("receipt", metavar="RECEIPT", help="要撤销的回执 id wr_<16hex>")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-CWB-004 零写）")
    p.add_argument("--by", default=None, metavar="ACTOR", help="具名操作者 human:<name>")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空原因")

    p = _cw_leaf("verify", "只读 fail-closed：verify [TARGET]；无目标=全量扫描校验 unit closed/digest 与 history 摘要链、card closed/digest/history 链/provenance 可解析、receipt closed/digest/id 派生、undo closed/digest 与回执一致、history 引用回执存在；tamper→NF-CWB-003；stale 卡只计入 counts.stale；TARGET（wc_/wu_）要求其 current（stale→NF-CWB-005）；返回 nf-writeback-verify/1 {verified,scope{kind:all|card|unit,target},counts{units,cards,receipts,undos,stale,invalid},items[{kind,id,digest,state}],checks[],verify_digest}", card_writeback_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：wc_<卡片> 或 wu_<要点单元>（不给则全量校验）")

    # ---------------------------------------------------------------- multiform (V7-36)
    # ---------------------------------------------------------------- multiform (V7-36)
    mfp = sub.add_parser("multiform", help="V7-36 多形互链：multiform-sources/<src>.json（nf-multiform-source/1 原文 paragraphs=unit）→ multiform-items/<it>.json（nf-multiform-item/1 long|card|qa，projects 指向 unit）→ build 编译 multiform-maps/<mfm>.json（nf-multiform-map/1 快照：units+ref{path,pointer,quote,digest}/items/forms/graph/links/broken_links/map_digest）。show/links/trace/graph/check/verify/list 全部只读零写：links <unit|item> 返回同一 unit 的全部 long/card/qa 形态项及可解析 source_ref；trace <item> 走 item→unit→其他形态→回原 item（同 unit 链接对称双向、edge 可逆）；graph 展示 source→unit→form→item 投影；源文件被删/改字节→broken_links 明确 source_missing|digest_mismatch 与 affected_items，不静默；item 改动→stale；tamper map/items→fail-closed；纯 Python CLI；未接 Rust op/MCP/Studio", description="V7-36 多形互链 nf-multiform-source/1 + nf-multiform-item/1 + nf-multiform-map/1：source-create|item-create|build|show|links|trace|graph|check|verify|list；只读不改源，断链/篡改/stale 显式提示")
    _add_json_flag(mfp)
    mfp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 multiform-sources/multiform-items/multiform-maps；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    mfsub = mfp.add_subparsers(dest="multiform_cmd", required=True, parser_class=NfParser)

    def _mf_leaf(name: str, help_text: str, func):
        pp = leaf(mfsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _mf_leaf("source-create", "写（须 --confirm）：source-create <DRAFT.json|-> → 读 nf-multiform-source/1 草稿 {schema,id,title,paragraphs[{id,text}]}（closed；paragraphs 1..300，unit id 唯一，text 1..4000 非空原文）→ 复用 multiform 源形状校验 → 写 multiform-sources/<src_id>.json（canonical JSON+LF 原子写；已有相同字节→idempotent 不写；已有不同内容→NF-MFM-001 零写不覆盖）→ nf-multiform-source-create-result/1 {schema,action:source-create,source_id,idempotent,paragraphs,path,raw_digest,result_digest}；坏 JSON/形状→NF-MFM-001 零写；缺 --confirm→NF-MFM-004 零写；不写 items/maps", multiform_create_cmd.cmd_source_create)
    p.add_argument("file", metavar="SOURCE.json", help="nf-multiform-source/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写源文档（缺→NF-MFM-004 零写）")

    p = _mf_leaf("item-create", "写（须 --confirm）：item-create <DRAFT.json|-> → 读 nf-multiform-item/1 草稿 {schema,id,form:long|card|qa,title/text 或 question/answer,projects[1..8],item_digest?}（closed；item_digest 可省略由内容计算，给出则须复算一致）→ 复用 multiform 形态项形状校验（id/projects 唯一/文本非空）→ 写 multiform-items/<it_id>.json（canonical JSON+LF 原子写；已有相同字节→idempotent 不写；已有不同内容→NF-MFM-001 零写不覆盖）→ nf-multiform-item-create-result/1 {schema,action:item-create,item_id,form,idempotent,item_digest,path,result_digest}；坏 JSON/形状→NF-MFM-001 零写；缺 --confirm→NF-MFM-004 零写；不写 sources/maps", multiform_create_cmd.cmd_item_create)
    p.add_argument("file", metavar="ITEM.json", help="nf-multiform-item/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写形态项（缺→NF-MFM-004 零写）")

    p = _mf_leaf("build", "写（须 --confirm）：build <src_...> → 读取 multiform-sources/<src>.json 原文段落（units，ref 钉住源文件原始字节 sha256/path/pointer/quote）+ 全部 multiform-items/*.json（形状/digest 校验，坏→003/001）→ 选 projects 指向本源 units 的项（long/card/qa）编译 nf-multiform-map/1：units、items(source_refs)、forms、links(same_unit 双向)、graph(nodes/edges 全可逆)、broken_links=[]、map_digest；确定性 map id mfm_<16hex>；写 multiform-maps/<id>.json（canonical+LF 原子写）；同 id 等价→idempotent 不写；缺 --confirm→NF-MFM-004 零写；不写/不改源与 items；投影含未知 unit→NF-MFM-005 零写", multiform_cmd.cmd_build)
    p.add_argument("source", metavar="SRC", help="源文档 id src_<小写标识符>（multiform-sources/<id>.json）")
    p.add_argument("--confirm", action="store_true", help="显式确认写 map 文件（缺→NF-MFM-004 零写）")

    p = _mf_leaf("show", "只读零写：show [MAP] [--map MAP]；默认=唯一 current map（多候选歧义→001 请 --map）→ nf-multiform-show/1 {schema,map_id,source_id,title,source_digest,state:current|stale|broken,stale,stale_reasons,broken,broken_links[],affected_items[],units[{id,paragraph,ref}],items[编译投影项+source_refs],forms,links,graph,counts,map_digest,show_digest}；实时解析每个 ref；源缺失/改字节→broken_links 列出；item 变动→stale；map/items 篡改→003", multiform_cmd.cmd_show)
    p.add_argument("map_pos", nargs="?", default=None, metavar="MAP", help="可选 map id mfm_<16hex>（等价 --map）")
    p.add_argument("--map", dest="map_id", default=None, metavar="MAP", help="可选：明确指定 map id")

    p = _mf_leaf("links", "只读零写：links <UNIT|ITEM> [--map MAP] → nf-multiform-links/1 {target,target_kind:unit|item,state,unit,item,units,items(同 unit 全部形态项 long/card/qa，含 source_ref{path,pointer,quote,digest,status,reason,detail} 与 source_refs/is_self/link_status),neighbors,links(同 unit 对称有向链接),counts{长/卡/问/total},broken_links[],affected_items[],links_digest}；UNIT=u<...> 返回投影到该 unit 的所有形态项；ITEM=it_<...> 返回其 unit 的全部形态项（含自身 is_self）；断链仍列出项并标 broken，不静默漏项；未知→002；歧义→001", multiform_cmd.cmd_links)
    p.add_argument("target", metavar="TARGET", help="unit id u<...> 或形态项 id it_<...>")
    p.add_argument("--map", dest="map_id", default=None, metavar="MAP", help="可选：明确指定 map id")

    p = _mf_leaf("trace", "只读零写：trace <it_...> [--map MAP] → nf-multiform-trace/1 {item_id,state,start,units,other_items,groups{long/card/qa},steps[item→unit→other_forms→return],return_paths[{via_item,via_form,unit_id,path[item,unit,other,item],closed,forward_edge,reverse_edge}],broken_links,affected_items,trace_digest}；item→unit→其他形态项→回原 item，逐条验证正向/逆向 edge 均存在且闭合；同 unit 链接对称双向", multiform_cmd.cmd_trace)
    p.add_argument("item", metavar="ITEM", help="形态项 id it_<...>")
    p.add_argument("--map", dest="map_id", default=None, metavar="MAP", help="可选：明确指定 map id")

    p = _mf_leaf("graph", "只读零写：graph [MAP] [--map MAP] → nf-multiform-graph/1 {source_id,state,nodes(source|unit|form|item),edges(contains/projects_form/has_item/projected_to/projects/same_unit 及各自反向边),projections[{unit_id,forms{long/card/qa},item_ids,ref}],forms,counts,broken_links,affected_items,graph_digest}；展示 源→unit→形态→形态项 投影关系与同 unit 双向边；每条 edge from/to 均解析到真实 node", multiform_cmd.cmd_graph)
    p.add_argument("map_pos", nargs="?", default=None, metavar="MAP", help="可选 map id mfm_<16hex>（等价 --map）")
    p.add_argument("--map", dest="map_id", default=None, metavar="MAP", help="可选：明确指定 map id")

    p = _mf_leaf("check", "只读 fail-closed：check [MAP] [--map MAP] → nf-multiform-check/1 {ok,state:current|stale|broken,scope,maps[{map_id,source_id,state,stale,stale_reasons,broken_count}],broken_links[],affected_items[],stale_maps[],checks[],check_digest}；无 MAP=检查全部 map + 孤儿 item（projects 指向任何源都不存在的 unit→unit_missing）；broken→NF-MFM-005 exit1（result 仍带 broken_links/affected_items）；stale→NF-MFM-006 exit3；全 current→exit0；不写任何文件", multiform_cmd.cmd_check)
    p.add_argument("map_pos", nargs="?", default=None, metavar="MAP", help="可选 map id（不给=全部）")
    p.add_argument("--map", dest="map_id", default=None, metavar="MAP", help="可选：明确指定 map id")

    p = _mf_leaf("verify", "只读 fail-closed：verify [MAP] [--map MAP] → nf-multiform-verify/1 {verified,scope{kind:all|map,map_id},counts{maps,sources,units,items,long,card,qa,links,broken,stale,invalid},items[{kind:map|source|item,id,digest,state}],checks[],broken_links[],affected_items[],stale_maps[],verify_digest}；校验 map closed/digest/id/graph 可逆/links 对称/source refs 实时解析/item digest；任何断链→NF-MFM-005 exit1（带 result）；目标 MAP stale→NF-MFM-006 exit3；全量 verify 的 stale 只计 counts.stale；tamper→003；不写任何文件", multiform_cmd.cmd_verify)
    p.add_argument("map_pos", nargs="?", default=None, metavar="MAP", help="可选 map id（不给=全量）")
    p.add_argument("--map", dest="map_id", default=None, metavar="MAP", help="可选：明确指定 map id")

    p = _mf_leaf("list", "只读零写：list → nf-multiform-list/1 {maps[{map_id,source_id,valid,state,map_digest,counts,broken_count,stale,stale_reasons,issues}],sources[{id,title,paragraphs,raw_digest,path}],items[{id,form,item_digest,projects}],invalid[{path,code,message}],counts,list_digest}；坏 map/源/item 列 invalid 不静默跳过；实时评估每张 map 的 state", multiform_cmd.cmd_list)


    # ---------------------------------------------------------------- delivery-spec (V7-37)
    dsp = sub.add_parser("delivery-spec", help="V7-37 交付规格包：nf-delivery-spec/1 可加多规格（card|qa|long × 多目标：card_size/max_chars/min_chars/max_words/max_lines/required_field）→ 同一真实源 delivery-sources/<dsrc>.json 针对每个规格各 generate 一份独立 nf-delivery-output/1（钉 spec_id/spec_version/spec_digest + source{id,digest} + content + source_refs + status + issues[{rule_id,path,actual,limit,message}] + output_digest）→ outputs <source> 同源查全部输出/规格；不合规定位到 /content/<field> 不假 pass；规格 update 写新版本保留旧版本与旧输出；源/规格变→旧输出 stale；tamper fail-closed；纯 Python CLI；未接 MCP/Studio", description="V7-37 交付规格包 nf-delivery-spec/1 + nf-delivery-output/1：add|update|source-create|list|show|generate|outputs|check|verify；多规格同源各出一份；违规 actual/limit/path 定位；stale/tamper；写须 --confirm")
    _add_json_flag(dsp)
    dsp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 delivery-sources/delivery-specs/delivery-spec-outputs；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    dspsub = dsp.add_subparsers(dest="delivery_spec_cmd", required=True, parser_class=NfParser)

    def _dsp_leaf(name: str, help_text: str, func):
        pp = leaf(dspsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _dsp_leaf("add", "写（须 --confirm）：add <draft.json|-> 读 nf-delivery-spec/1 草稿（schema/id/name/form/version?/rules；spec_digest 可省略由 add 计算，version 缺省 1）→ 校验 closed 形状/规则/唯一 rule_id/spec_digest → 写 delivery-specs/<id>.v<version>.json（canonical+LF 原子写）；同一 id 已存在任意版本→NF-DSP-007 请改 update；缺 --confirm→NF-DSP-004 零写；坏规则/重复/缺字段→NF-DSP-001 零写；结果 nf-delivery-spec-write-result/1", delivery_spec_cmd.cmd_add)
    p.add_argument("file", metavar="SPEC.json", help="nf-delivery-spec/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-DSP-004 零写）")

    p = _dsp_leaf("update", "写（须 --confirm）：update <SPEC> <draft.json|-> → 在现有最新版本上递增新版本（旧版本文件保留、旧输出不覆盖；draft.version/spec_digest 被系统覆盖）→ 写 delivery-specs/<id>.v<新版本>.json；草稿 id 须等于 SPEC；不存在→NF-DSP-002；缺 --confirm→NF-DSP-004 零写；结果 nf-delivery-spec-write-result/1（action=update, previous_version）；更新后旧输出 state=stale（spec_superseded）", delivery_spec_cmd.cmd_update)
    p.add_argument("spec", metavar="SPEC", help="目标规格 id ds_<小写标识符>")
    p.add_argument("file", metavar="SPEC.json", help="新版本规格草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-DSP-004 零写）")

    p = _dsp_leaf("source-create", "写（须 --confirm）：source-create <SOURCE_DRAFT.json|-> → 读 nf-delivery-source/1 草稿 {schema,id,title,fields,width,height,source_digest?}（closed；source_digest 可省略，由本命令按内容计算；给出则须复算一致）→ 复用 _validate_source_doc 校验（坏 JSON/schema/字段/尺寸/digest 不符→NF-DSP-001 零写）→ 写 delivery-sources/<id>.json（canonical JSON+LF 原子写，不覆盖已存在→NF-DSP-007 零写；缺 confirm→NF-DSP-004 零写）→ nf-delivery-source-create-result/1 {schema,action:create,source,id,title,fields_count,source_digest,path,result_digest}；之后可 delivery-spec generate <SPEC> <SOURCE>", delivery_spec_source_cmd.cmd_source_create)
    p.add_argument("file", metavar="SOURCE.json", help="nf-delivery-source/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-DSP-004 零写）")

    p = _dsp_leaf("list", "只读零写：list → nf-delivery-spec-list/1 {specs[{id,version,name,form,rules_count,spec_digest,path,latest}],sources[{id,title,fields_count,source_digest,path}],invalid[{path,code,message}],counts{specs,versions,sources,invalid},list_digest}；坏规格/源列 invalid 不静默跳过", delivery_spec_cmd.cmd_list)

    p = _dsp_leaf("show", "只读零写：show <SPEC> [--version V] → nf-delivery-spec-show/1 {id,version,latest_version,is_latest,versions,spec,path,show_digest}；缺省=最新版本；--version 可查看 update 保留的旧版本；未知 id/版本→NF-DSP-002；篡改→NF-DSP-003", delivery_spec_cmd.cmd_show)
    p.add_argument("spec", metavar="SPEC", help="规格 id ds_<小写标识符>")
    p.add_argument("--version", type=int, default=None, metavar="V", help="可选：指定历史版本号")

    p = _dsp_leaf("generate", "写（须 --confirm）：generate <SPEC> <SOURCE> → 取 SPEC 最新版本规则 + 真实源 delivery-sources/<SOURCE>.json 投影（card→title/text/width/height；qa→question/answer；long→title/text）→ 评估规则 → 写独立输出 delivery-spec-outputs/<output_id>.json（nf-delivery-output/1：spec_id/spec_version/spec_digest/source{id,digest}/content/source_refs/status compliant|violated/issues[{rule_id,path,actual,limit,message}]/output_digest）；violated 也诚实落盘并定位；同 spec+source 幂等不重写；不覆盖任何旧输出；缺 --confirm→NF-DSP-004 零写；结果 nf-delivery-generate-result/1", delivery_spec_cmd.cmd_generate)
    p.add_argument("spec", metavar="SPEC", help="规格 id ds_<小写标识符>（取最新版本）")
    p.add_argument("source", metavar="SOURCE", help="交付源 id dsrc_<小写标识符>")
    p.add_argument("--confirm", action="store_true", help="显式确认写入输出（缺→NF-DSP-004 零写）")

    p = _dsp_leaf("outputs", "只读零写：outputs [SOURCE] → nf-delivery-outputs/1 {source_id,source{id,source_digest,raw_digest,path,state current|missing}|null,outputs[{output_id,output_digest,path,source_id,spec_id,spec_version,spec_digest,spec_name,form,status,compliant,issues[],state current|stale,stale,stale_reasons}],specs[{spec_id,spec_version,name,form,spec_digest,resolved,latest_version,is_latest,output_ids}],counts{outputs,compliant,violated,current,stale,specs},outputs_digest}；给 SOURCE=同源查全部输出/规格（含 stale 旧输出，不静默）；源缺失但仍有输出→source.state=missing 并列出；无 SOURCE=全部输出", delivery_spec_cmd.cmd_outputs)
    p.add_argument("source", nargs="?", default=None, metavar="SOURCE", help="可选：交付源 id（不给=全部输出）")

    p = _dsp_leaf("check", "只读 fail-closed：check <OUTPUT> → 对已落盘输出实时校验 integrity/current/合规：compliant→exit0 nf-delivery-spec-check/1 {mode:stored,state:current,compliant:true,status:compliant,issues:[]...}；violated→NF-DSP-005 exit1（result 仍带 issues[{rule_id,path,actual,limit,message}] 与 output）；stale→NF-DSP-006 exit3（result.state=stale, stale_reasons）；tamper→NF-DSP-003；另 check <SPEC> <SOURCE> 为不落盘实时预览（同样违规→005，result.mode=live）", delivery_spec_cmd.cmd_check)
    p.add_argument("target", metavar="TARGET", help="输出 id dso_<16hex>；或实时预览时的规格 id ds_<...>")
    p.add_argument("source", nargs="?", default=None, metavar="SOURCE", help="可选：实时预览的源 id（与 TARGET=SPEC 配对）")

    p = _dsp_leaf("verify", "只读 fail-closed：verify [OUTPUT] → nf-delivery-spec-verify/1 {verified,scope{kind all|output,output_id},counts{sources,spec_ids,spec_versions,outputs,compliant,violated,stale,invalid},items[{kind source|spec|output,id,digest,version,state current|stale|superseded}],stale_outputs,checks,verify_digest}；全量=校验 sources/specs/outputs closed+digest+派生一致（自洽重签伪造也 003）；stale 旧输出只计入 counts.stale/stale_outputs；指定 OUTPUT 且 stale→NF-DSP-006 exit3；任何篡改→NF-DSP-003；不写任何文件", delivery_spec_cmd.cmd_verify)
    p.add_argument("output", nargs="?", default=None, metavar="OUTPUT", help="可选：输出 id dso_<16hex>（不给=全量校验）")


    # ---------------------------------------------------------------- compat (V6-63)
    cp = sub.add_parser("compat", help="V6-63 协议版本与能力协商（nf-compat-manifest/1 + nf-consumer-profile/1 → nf-compat-result/1）：声明 spec_version/requires/adapters，消费方声明 supported_spec/capabilities/legacy_read，逐条可读 reason/fix，显式 adapter 才 adapt，不兼容 load-gate blocked 零加载；旧无 spec_version 清单只读+warning。只读；--record 写回执须 --confirm --reason")
    _add_json_flag(cp)
    cp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio/task 数据根（含 compat/manifests、compat/profile.json；缺省 cwd）")
    cpsub = cp.add_subparsers(dest="compat_cmd", required=True, parser_class=NfParser)
    p = leaf(cpsub, "manifest", "只读：校验并归一化一份 nf-compat-manifest/1（--file）：kind/id/name/spec_version/requires/adapters；非法 semver/未知字段→NF-CMP-001/003 带 path；manifest_digest 不符→NF-CMP-005；无 spec_version 旧清单→legacy/1.0.0 + LEGACY_MANIFEST warning（原文保留 payload）", compat_cmd.cmd_manifest)
    p.add_argument("--file", required=True, help="清单 JSON 路径（nf-compat-manifest/1 或旧版无 spec_version 清单）")
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(cpsub, "list", "只读：扫 <root>/compat/manifests/*.json 列出清单摘要；有 profile（--profile 或 <root>/compat/profile.json）时逐条给 verdict/load_allowed/reasons/warnings；确定性 list_digest → nf-compat-list/1", compat_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--profile", help="消费方 profile 路径（缺省 <root>/compat/profile.json）")
    p = leaf(cpsub, "show", "只读：显示单清单（--file <path> 或 --id <id> --root <r>）：requires/adapters/payload_digest/manifest_digest/legacy/warnings；未知 id→NF-CMP-004，id 含路径字符拒绝", compat_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", help="清单 JSON 路径")
    p.add_argument("--id", help="<root>/compat/manifests/ 内清单 id（安全文件名，不允许 / ..）")
    p = leaf(cpsub, "negotiate", "只读：清单 × 消费方 profile → nf-compat-result/1：verdict=compatible|adapt|incompatible（compatible/adapt 才 load_allowed）；逐条 reasons{code,message,requirement,actual,fix,blocking}/missing/optional_missing/unsupported/adaptations/warnings/checks + digest；optional missing→warning 不 block；未知 major 不自动 adapt", compat_cmd.cmd_negotiate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", help="清单 JSON 路径")
    p.add_argument("--id", help="<root>/compat/manifests/ 内清单 id")
    p.add_argument("--profile", help="消费方 profile 路径（缺省 <root>/compat/profile.json）")
    p = leaf(cpsub, "load-gate", "只读门禁：= negotiate + gate{decision:allow|blocked, loaded:false, payload_returned:false, explanation}；incompatible→load_allowed=false/blocked 零加载零动作并给可读 reason/fix；allow 仅表示可加载、本判定不执行不回传 payload；--record 写 <root>/compat/gate-receipts/<digest16>.json 必须 --confirm + 非空 --reason（缺→NF-CMP-006 exit 3 零写）", compat_cmd.cmd_load_gate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", help="清单 JSON 路径")
    p.add_argument("--id", help="<root>/compat/manifests/ 内清单 id")
    p.add_argument("--profile", help="消费方 profile 路径（缺省 <root>/compat/profile.json）")
    p.add_argument("--record", action="store_true", help="写门禁回执到 root/compat/gate-receipts/（须 --confirm --reason）")
    p.add_argument("--confirm", action="store_true", help="显式确认写回执（缺→NF-CMP-006 exit 3 零写）")
    p.add_argument("--reason", default="", help="写回执原因（非空；空→NF-CMP-006 exit 3 零写）")
    p.add_argument("--by", help="操作人/来源标签（回执）")
    p.add_argument("--at", help="ISO8601 时间（回执，可选）")

    # ---------------------------------------------------------------- adapter (V6-64)
    ap = sub.add_parser("adapter", help="V6-64 适配器契约（nf-adapter-package/1）：声明式适配器包（input/output JSON Schema、样例、round_trip、受限安全 transform）；从 <root>/adapters/<id>/package.json 发现；list/show/add/run/test/verify/remove；写操作须 --confirm；不改核心新增一种格式")
    _add_json_flag(ap)
    ap.add_argument("--root", default=argparse.SUPPRESS, help="数据根（含 <root>/adapters/<id>/package.json；缺省 cwd）")
    apsub = ap.add_subparsers(dest="adapter_cmd", required=True, parser_class=NfParser)
    p = leaf(apsub, "list", "只读：扫 <root>/adapters/*/package.json 列出适配器（valid/invalid + digest + error.path），坏包不静默跳过", adapter_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(apsub, "show", "只读：显示适配器包 manifest/schemas/transform/examples/round_trip/digest（非法→NF-ADP-* + path/fix）", adapter_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="adapter id（^[a-z0-9][a-z0-9_.-]*$）")
    p = leaf(apsub, "add", "写操作（须 --confirm）：从外部目录/package.json/zip 校验并试跑（examples+round_trip 全过）后安装到 <root>/adapters/<id>/package.json；坏包/坏测试拒绝且零写；同摘要幂等", adapter_cmd.cmd_add)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--from", dest="source", required=True, help="适配器包目录（含 package.json）、package.json 或 .zip")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-ADP-010 exit 3 零写）")
    p = leaf(apsub, "run", "只读：input 过 input_schema → 受限安全 transform → 输出过 output_schema → nf-adapter-run/1（output/output_digest/run_digest）；坏输入/未知 id/未知 op/坏输出给 code+path+fix", adapter_cmd.cmd_run)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="adapter id")
    p.add_argument("--direction", required=True, choices=["import", "export"], help="import: input_schema→output_schema；export: output_schema→input_schema")
    p.add_argument("--input", help="输入 JSON 文件路径，或 - 从 stdin 读")
    p.add_argument("--input-json", dest="input_json", help="输入 JSON 内联文本（CSV 文本作为 JSON 字符串）")
    p = leaf(apsub, "test", "只读：跑全部 examples（input schema→transform→输出 schema→期望输出比对）+ round_trip（import→export→import 等价断言）→ nf-adapter-test-report/1；失败 NF-ADP-009 exit 1，issues 带 check_id/example/index/stage/path/reason/fix", adapter_cmd.cmd_test)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="adapter id")
    p = leaf(apsub, "verify", "只读：校验 adapter manifest/摘要/契约版本/JSON Schema/transform 白名单/样例静态 schema → nf-adapter-verify/1（不执行 transform）", adapter_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="adapter id")
    p = leaf(apsub, "remove", "写操作（须 --confirm）：卸载 <root>/adapters/<id>（只允许该目录且必须含 package.json）；缺 --confirm→NF-ADP-010 exit 3 零写", adapter_cmd.cmd_remove)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="adapter id")
    p.add_argument("--confirm", action="store_true", help="显式确认删除（缺→NF-ADP-010 exit 3 零写）")

    # ---------------------------------------------------------------- capability-index (V6-65)
    cip = sub.add_parser("capability-index", help="V6-65 能力索引（nf-capability-index/1）：从 app/capability-registry.json 自动生成的全量机器可读索引 + 可跑例子 + digest；show/search/verify 只读（verify 发现 registry 变化/索引被改/新增 op 未重生成）；重建用 python scripts/nf_capability_index.py --write")
    _add_json_flag(cip)
    cip.add_argument("--repo", default=argparse.SUPPRESS, help="仓库根（含 app/capability-registry.json 与 app/capability-index.json；缺省 cwd 或本仓库）")
    cisub = cip.add_subparsers(dest="capability_index_cmd", required=True, parser_class=NfParser)
    p = leaf(cisub, "show", "只读：显示能力索引摘要/域目录/ops（--op <name> 单个 op；--domain <d> 域；--summary 只摘要）", capability_index_cmd.cmd_show)
    p.add_argument("--repo", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--op", help="只显示该 op（name 必须匹配 ^[a-z][a-z0-9-]{1,63}$）")
    p.add_argument("--domain", help="只显示该域（op 名首段，如 capability/agent/action）")
    p.add_argument("--summary", action="store_true", help="--json 时只返回摘要/域目录，不返回全量 ops")
    p = leaf(cisub, "search", "只读：在能力索引里按关键词搜索 op（name/title/summary/capability/domain/kind；空格分隔=AND）；返回 name/kind/read_write/domain/description/example 指针", capability_index_cmd.cmd_search)
    p.add_argument("--repo", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("query", help="搜索关键词（非空）")
    p.add_argument("--limit", type=int, default=20, help="最多返回条数（1..200，默认 20）")
    p = leaf(cisub, "verify", "只读：验证能力索引 schema/index_digest/逐 op digest/与当前 registry 一致性/llms.txt 与 AGENT_START 生成区摘要；过期或被改→NF-CIDX-001 exit 1（result=report 带 issues[code,path,message,fix]）", capability_index_cmd.cmd_verify)
    p.add_argument("--repo", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # ---------------------------------------------------------------- plugin-permissions (V6-66)
    ppm = sub.add_parser("plugin-permissions", help="V6-66 插件权限清单（nf-plugin-manifest/1）：manifest 声明 read/write/exec/network 权限（缺省 [] 默认全拒）；validate 闭合校验+digest+路径报错；save 写 <root>/plugins/<id>.json（须 --confirm）；list/show 查看权限（空显式 []）；check 统一 guard（路径 canonicalize root 内且匹配白名单/traversal·目录·越界拒；exec 精确 command+args 不许 shell；network 精确 host:port；allow 给 matched_rule，deny 给 reason/fix，allow+deny 都写 plugin-audit）；audit 查询；verify 校验 append-only 链（tamper/断链拒）")
    _add_json_flag(ppm)
    ppm.add_argument("--root", default=argparse.SUPPRESS, help="数据根（含 <root>/plugins/<id>.json 与 <root>/plugin-audit/events.jsonl；缺省 cwd）")
    ppmsub = ppm.add_subparsers(dest="plugin_permissions_cmd", required=True, parser_class=NfParser)
    p = leaf(ppmsub, "validate", "只读：校验一份 nf-plugin-manifest/1（--file）：闭合字段/未知权限类别/坏 pattern/'*' 全盘/绝对/traversal/坏 exec·network/semver/default_policy/digest；错误 NF-PLGM-001/003/004 带 path+fix；返回归一化 manifest（permissions 四类显式，exec.args 缺省 []）", plugin_permissions_cmd.cmd_validate)
    p.add_argument("--file", required=True, help="manifest JSON 路径（nf-plugin-manifest/1）")
    p = leaf(ppmsub, "save", "写操作（须 --confirm）：读 --file → 校验/归一化/算 manifest_digest → 写 <root>/plugins/<id>.json（确定性原子写、同摘要幂等 already=true）；缺 --confirm→NF-PLGM-010 exit 3 零写；id 正则白名单禁止路径穿越", plugin_permissions_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", required=True, help="manifest JSON 路径（可无 manifest_digest，save 会计算并写入）")
    p.add_argument("--confirm", action="store_true", help="显式确认写清单（缺→NF-PLGM-010 exit 3 零写）")
    p = leaf(ppmsub, "list", "只读：扫 <root>/plugins/*.json 列出全部插件权限（valid 给出 read/write/exec/network 四类显式数组含 []；invalid 不静默跳过，列 code/path/message/fix）→ nf-plugin-permission-list/1", plugin_permissions_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p = leaf(ppmsub, "show", "只读：显示单个插件清单与权限（id 白名单；未知→NF-PLGM-002；坏清单→NF-PLGM-001/003）；permissions 四类显式（空=[]）；返回 normalized manifest+digest", plugin_permissions_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="插件 id（^[a-z0-9][a-z0-9_.-]{0,63}$）")
    p = leaf(ppmsub, "check", "统一 guard（写操作：每次判定都 append 审计，须 --confirm）：--action read|write 目标 canonicalize 后必须 root 内且匹配清单白名单（traversal/绝对越界/目录/非普通文件拒）；exec 目标为 argv JSON 数组，必须精确匹配某条 {command,args}（不经过 shell）；network 必须精确 host:port；allow 返回 matched_rule；deny→NF-PLGM-020 exit 3（result=decision 带 manifest_digest/action/target/reason_code/reason/fix/matched_rule/audit_seq）；未知插件/缺清单/坏清单/未知 action 均 deny+留痕；审计链坏→NF-PLGM-030 fail-closed", plugin_permissions_cmd.cmd_check)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--plugin", required=True, help="插件 id")
    p.add_argument("--action", required=True, help="权限动作：read | write | exec | network（未知 action 由 guard deny+留痕，不做静默放行）")
    p.add_argument("--target", help="目标：read/write 为 root 相对或 root 内绝对文件路径；network 为精确 host:port；exec 也可用 --argv")
    p.add_argument("--argv", help="exec 专用：argv JSON 字符串数组，如 '[\"python\",\"tools/x.py\"]'（精确匹配，不经过 shell）")
    p.add_argument("--confirm", action="store_true", help="显式确认追加本次审计记录（缺→NF-PLGM-010 exit 3 零写、不判 allow）")
    p.add_argument("--by", default="", help="操作人/调用方标签（写入 decision/audit，缺省 cli）")
    p.add_argument("--at", default="", help="时间（ISO8601，可选；缺省当前 UTC）")
    p = leaf(ppmsub, "audit", "只读：校验审计链后列出/查看 plugin-audit 记录（--seq N 单条；--plugin/--action/--decision 过滤；--limit/--offset 分页；链坏/被改→NF-PLGM-030 拒绝读取；参数非法/查无 seq→NF-PLGM-040）→ nf-plugin-audit-list/1", plugin_permissions_cmd.cmd_audit)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--plugin", help="只显示该插件 id 的记录")
    p.add_argument("--action", help="只显示该 action 的记录（read/write/exec/network 等）")
    p.add_argument("--decision", help="allow|deny 过滤")
    p.add_argument("--seq", type=int, help="按 seq 查看单条记录")
    p.add_argument("--limit", type=int, default=0, help="最多返回条数（0=全部，默认 0）")
    p.add_argument("--offset", type=int, default=0, help="偏移（默认 0）")
    p = leaf(ppmsub, "verify", "只读：全量校验 <root>/plugin-audit/events.jsonl 链（seq 连续/prev_digest 链接/record_digest 复算/闭合形状）；ok→verify_digest；被改/断链/坏记录→NF-PLGM-030 exit 1（result=report 带 issues[line,seq,code,path,message,fix]）", plugin_permissions_cmd.cmd_verify)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    # ---------------------------------------------------------------- external-command (V6-67)
    excm = sub.add_parser("external-command", help="V6-67 外部命令步骤桥（nf-external-command/1）：外部命令声明为管线步骤——argv 数组（直接 Popen，shell=False，不拼 shell 字符串）、cwd、stdin_schema/stdout_schema、timeout_ms、allowed_paths 路径边界、confirmation_level、order_ids、默认 enabled=false；validate 闭合校验+command_digest；save 写 <root>/external-commands/<id>.json（须 --confirm）；enable/disable 显式开关（须 --confirm + 非空 --reason + --by，写 <root>/external-command-state/<id>.json 并绑定 command_digest；改命令/参数/schema 须重新 enable）；list/show 可见声明/启用状态/所属 order_ids（list --order-id 过滤；order show 只读派生 external_commands）；run：disabled 拒绝→stdin JSON 过 schema→--path 白名单（traversal/绝对越界先拒，不 spawn）→cwd 边界→argv 直接 spawn→超时 kill→stdout JSON 过 schema→结果记录 <root>/external-command-runs/<run_id>.json（command_id/exit/duration/stdout_digest/stderr 摘要/ok/error）；失败带 code/path/fix")
    _add_json_flag(excm)
    excm.add_argument("--root", default=argparse.SUPPRESS, help="数据根（含 external-commands/、external-command-state/、external-command-runs/；缺省 cwd）")
    excmsub = excm.add_subparsers(dest="external_command_cmd", required=True, parser_class=NfParser)
    p = leaf(excmsub, "validate", "只读：校验并归一化一份 nf-external-command/1（--file）：闭合字段/argv 数组（拒 shell 字符串/控制字符/带路径的 argv[0]）/cwd 与 allowed_paths 根内边界/stdin·stdout JSON Schema/timeout_ms 1..600000/confirmation_level/order_ids/enabled=false/command_digest 复算；错误 NF-EXTC-001/003/004 带 path+fix", external_command_cmd.cmd_validate)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", required=True, help="manifest JSON 路径（nf-external-command/1）")
    p = leaf(excmsub, "save", "写操作（须 --confirm）：读 --file → 校验/归一化/算 command_digest → 写 <root>/external-commands/<id>.json（确定性原子写、同内容幂等 already=true）；缺 --confirm→NF-EXTC-010 exit 3 零写；改 argv/cwd/schema/timeout/allowed_paths/confirmation_level 使旧启用失效（须重新 enable）", external_command_cmd.cmd_save)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--file", required=True, help="manifest JSON 路径（可无 command_digest，save 会计算并写入）")
    p.add_argument("--confirm", action="store_true", help="显式确认写清单（缺→NF-EXTC-010 exit 3 零写）")
    p = leaf(excmsub, "enable", "写状态（须 --confirm + 非空 --reason + --by）：显式启用已声明外部命令，写 <root>/external-command-state/<id>.json（enabled=true/enabled_by/enabled_at/enable_reason + 绑定 command_digest + state_digest）；缺 confirm→NF-EXTC-010 / 空 reason→NF-EXTC-011 / 缺 by→NF-EXTC-012 均 exit 3 零写", external_command_cmd.cmd_enable)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="外部命令 id")
    p.add_argument("--by", default="", help="操作人/调用方标签（必填，写入 enabled_by）")
    p.add_argument("--reason", default="", help="启用原因（必填非空，写入 enable_reason）")
    p.add_argument("--at", default=None, help="时间（ISO8601；缺省当前 UTC）")
    p.add_argument("--confirm", action="store_true", help="显式确认启用（缺→NF-EXTC-010 exit 3 零写）")
    p = leaf(excmsub, "disable", "写状态（须 --confirm + 非空 --reason + --by）：显式停用外部命令，写 enabled=false/disabled_by/disabled_at/disable_reason（保留原 enabled_by/at/reason 审计字段）；缺 confirm/reason/by 零写；停用后 run→NF-EXTC-020 拒绝且不 spawn", external_command_cmd.cmd_disable)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="外部命令 id")
    p.add_argument("--by", default="", help="操作人/调用方标签（必填，写入 disabled_by）")
    p.add_argument("--reason", default="", help="停用原因（必填非空，写入 disable_reason）")
    p.add_argument("--at", default=None, help="时间（ISO8601；缺省当前 UTC）")
    p.add_argument("--confirm", action="store_true", help="显式确认停用（缺→NF-EXTC-010 exit 3 零写）")
    p = leaf(excmsub, "list", "只读：扫 <root>/external-commands/*.json 合并启用状态列出全部（valid 给 id/name/argv/cwd/timeout_ms/allowed_paths/confirmation_level/order_ids/enabled/enable_status/enabled_by/enabled_at/enable_reason/command_digest/path；invalid 列出不跳过）；--order-id 只列声明关联该生产单的命令；enabled=false 含 command_changed_re_enable_required → nf-external-command-list/1", external_command_cmd.cmd_list)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--order-id", default=None, help="只列 order_ids 包含该生产单 id 的外部命令")
    p = leaf(excmsub, "show", "只读：显示单个外部命令声明 + 启用状态（enabled/enable_status/enabled_by/enabled_at/enable_reason/state_digest/command_path）→ nf-external-command-show/1；未知/非法 id→NF-EXTC-002/001 exit 2/1", external_command_cmd.cmd_show)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="外部命令 id")
    p = leaf(excmsub, "run", "受控运行：默认 disabled→NF-EXTC-020 不 spawn；confirmation_level=explicit 须 --confirm --reason（缺→NF-EXTC-021/022）；--stdin JSON 过 stdin_schema（坏 JSON→023；不符→024 带 path，不 spawn）；--path 参数先拒 traversal/绝对/盘符（030）再拒越 root/不在 allowed_paths（031），cwd 运行时边界（032）；argv[0] 在 PATH 解析（缺→040 exit 4）；subprocess.Popen(argv, shell=False) 直启不经 shell；超时 kill→NF-EXTC-045；非零→NF-EXTC-042；stdout 坏 JSON→NF-EXTC-043；输出不符 stdout_schema→NF-EXTC-044 带 path；每次真实 spawn 的成败都写 <root>/external-command-runs/<run_id>.json（command_id/argv/cwd/exit_code/duration_ms/stdout_digest/stderr_excerpt/ok/status/output/error/run_digest）", external_command_cmd.cmd_run)
    p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--id", required=True, help="外部命令 id")
    p.add_argument("--stdin", default=None, help='stdin JSON 字面量（缺省 {}），如 \'{"value":"hi"}\'；运行前先过 stdin_schema')
    p.add_argument("--path", action="append", default=[], help="可重复：root 相对路径参数；先拒 traversal/绝对/盘符，再要求 canonical 在 allowed_paths 内，否则不 spawn")
    p.add_argument("--confirm", action="store_true", help="确认本次运行（confirmation_level=explicit 必填）")
    p.add_argument("--reason", default="", help="本次运行原因（confirmation_level=explicit 必填非空，写入 run 记录）")
    p.add_argument("--by", default="cli", help="调用方标签（写入 run 记录，默认 cli）")
    p.add_argument("--at", default=None, help="时间（ISO8601；缺省当前 UTC）")

    # ---------------------------------------------------------------- i18n (V7-38)
    i18n = sub.add_parser("i18n", help="V7-38 多语言同源版本：nf-i18n-source/1 + nf-i18n-translation/1 + 术语表 + 翻译记忆 → 源 segment 结构（id/parent/order/kind）↔ 译文同构对齐；TM 精确复用带 provenance tm_id；术语表 required 校验/命中；translated/missing/stale 可见；源段改→旧译 stale 且保留旧 target/旧源句 diff；每段 source_ref 可回原句；tamper fail-closed；纯 Python CLI，未接 MCP/Studio", description="V7-38 多语言同源版本 nf-i18n-source/1 + nf-i18n-translation/1：build|retranslate|import|status|lookup|trace|verify|list；结构对齐；TM/术语复用 provenance；缺译/旧译可见；源改→stale；回原句 source_ref；写须 --confirm")
    _add_json_flag(i18n)
    i18n.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 i18n-sources/i18n-translations/i18n-terms/i18n-tm；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    i18nsub = i18n.add_subparsers(dest="i18n_cmd", required=True, parser_class=NfParser)

    def _i18n_leaf(name: str, help_text: str, func):
        pp = leaf(i18nsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _i18n_leaf("build", "写（须 --confirm）：build <SOURCE> <LOCALE> → 读 i18n-sources/<isrc>.json（closed/digest/结构校验）+ 术语表 + TM + 已有译文 → 按源 segment 顺序同构生成译文段：新鲜已有译文保留；stale/missing 用 TM source_text 精确匹配填充（provenance kind=tm, tm_id, term_ids）；整句等于术语表 source_term 时用它填充（kind=term, term_ids）；无命中保持 missing（target=null，不假翻）；已有旧译且无新 TM 命中时保留旧 target 并标 state=stale（旧 source_segment_digest/source_ref 保留，结构对齐到当前源）→ 写 i18n-translations/<SOURCE>.<LOCALE>.json（canonical+LF 原子写；同内容幂等不写）；缺 --confirm→NF-I18N-004 零写；结果 nf-i18n-build-result/1", i18n_cmd.cmd_build)
    p.add_argument("source", metavar="SOURCE", help="多语言源 id isrc_<小写标识符>")
    p.add_argument("locale", metavar="LOCALE", help="目标 locale（BCP-47，如 en-US/ja-JP）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 translation 文件（缺→NF-I18N-004 零写）")

    p = _i18n_leaf("retranslate", "写（须 --confirm）：retranslate <SOURCE> <LOCALE> → 与 build 同一确定性合并：源改后旧译 stale；补齐/更新 TM 后把 stale 段用新的精确 TM 匹配重译为 translated（provenance tm_id 更新，source_ref/pinned digest 重新钉当前源）；无 TM 命中仍保留旧 target 为 stale（不编造）；idempotent 不重写；结果 nf-i18n-build-result/1（action=retranslate）", i18n_cmd.cmd_retranslate)
    p.add_argument("source", metavar="SOURCE", help="多语言源 id isrc_<小写标识符>")
    p.add_argument("locale", metavar="LOCALE", help="目标 locale（BCP-47）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 translation 文件（缺→NF-I18N-004 零写）")

    p = _i18n_leaf("import", "写（须 --confirm）：import <translation.json|-> 读 nf-i18n-translation/1 草稿（closed/schema/id 派生/摘要校验；可省略 translation_digest 由系统计算）→ 允许导入人工/import 种子或故意错位的草稿（结构对齐/术语一致性留待 status/verify 判定）→ 写 i18n-translations/<source_id>.<locale>.json；已存在且不同→NF-I18N-007 零写不覆盖；源不存在→NF-I18N-002；结果 nf-i18n-import-result/1", i18n_cmd.cmd_import)
    p.add_argument("file", metavar="translation.json", help="nf-i18n-translation/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写入 translation 文件（缺→NF-I18N-004 零写）")

    p = _i18n_leaf("source-create", "写（须 --confirm）：source-create <DRAFT.json|-> → 读 nf-i18n-source/1 草稿 {schema,id,source_locale,segments,source_digest?}（closed；source_digest 可省略由本命令按内容计算，给出须复算一致）→ 复用 i18n 源校验（坏 JSON/形状/digest 不符→NF-I18N-001 零写）→ 写 i18n-sources/<isrc_id>.json（canonical+LF 原子写；同字节→idempotent 不写；已存在不同内容→NF-I18N-007 零写不覆盖；缺 --confirm→NF-I18N-004）→ nf-i18n-asset-create-result/1 {schema,action:source-create,kind:source,id,locale,path,written,idempotent,items,digest,result_digest}", i18n_create_cmd.cmd_source_create)
    p.add_argument("file", metavar="SOURCE.json", help="nf-i18n-source/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-I18N-004 零写）")

    p = _i18n_leaf("termbase-create", "写（须 --confirm）：termbase-create <DRAFT.json|-> → 读 nf-i18n-termbase/1 草稿 {schema,locale,terms,termbase_digest?}（closed；termbase_digest 可省略由本命令计算，给出须一致；term_id 唯一、source_term 唯一、required 为 bool）→ 复用 i18n 术语表校验 → 写 i18n-terms/<locale>.json（canonical+LF 原子写；同字节幂等；不同内容→NF-I18N-007 零写；缺 confirm→NF-I18N-004；坏草稿→NF-I18N-001）→ nf-i18n-asset-create-result/1 {schema,action:termbase-create,kind:termbase,id:null,locale,path,written,idempotent,items,digest,result_digest}", i18n_create_cmd.cmd_termbase_create)
    p.add_argument("file", metavar="TERMBASE.json", help="nf-i18n-termbase/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-I18N-004 零写）")

    p = _i18n_leaf("tm-create", "写（须 --confirm）：tm-create <DRAFT.json|-> → 读 nf-i18n-tm/1 草稿 {schema,locale,entries, tm_digest?}（closed；tm_digest 可省略由本命令计算，给出须一致；tm_id/source_text 唯一）→ 复用 i18n TM 校验 → 写 i18n-tm/<locale>.json（canonical+LF 原子写；同字节幂等；不同内容→NF-I18N-007 零写；缺 confirm→NF-I18N-004；坏草稿→NF-I18N-001）→ nf-i18n-asset-create-result/1 {schema,action:tm-create,kind:tm,id:null,locale,path,written,idempotent,items,digest,result_digest}", i18n_create_cmd.cmd_tm_create)
    p.add_argument("file", metavar="TM.json", help="nf-i18n-tm/1 草稿路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-I18N-004 零写）")

    p = _i18n_leaf("status", "只读：status <SOURCE> <LOCALE> → nf-i18n-status/1 {state:current|stale|missing|misaligned, ready, aligned, alignment{aligned,issues[{kind,path,segment_id,message,expected,actual}]}, counts{source_segments,translated,missing,stale,alignment_issues,term_violations,provenance_violations}, translated_ids/missing_ids/stale_ids, segments[{id,parent,order,kind,source_text,source_segment_digest,state,target,provenance,source_ref,current_source_ref,pinned_source_segment_digest,stale_reason,diff{old_source_text,new_source_text,old_source_segment_digest,new_source_segment_digest},term_hits,stored_state}], term_violations[{term_id,source_term,expected_target_term,segment_id,path,kind:term_untranslated|term_wrong,actual_target,message}], provenance_violations, status_digest}；无 translation 文件→全部 missing（不报错）；tamper→NF-I18N-003", i18n_cmd.cmd_status)
    p.add_argument("source", metavar="SOURCE", help="多语言源 id")
    p.add_argument("locale", metavar="LOCALE", help="目标 locale")

    p = _i18n_leaf("lookup", "只读：lookup <LOCALE> <TEXT> → nf-i18n-lookup/1 {locale,text,tm:{tm_id,source_text,target_text}|null,terms[{term_id,source_term,target_term,required}],tm_matched,term_matched,matched,lookup_digest}；TM 仅 source_text 精确相等；terms 为 source_term 出现在 TEXT 的术语表命中；无 store/无命中返回 null/空不编造", i18n_cmd.cmd_lookup)
    p.add_argument("locale", metavar="LOCALE", help="目标 locale")
    p.add_argument("text", metavar="TEXT", help="待查源文本（单参数，shell 中加引号）")

    p = _i18n_leaf("trace", "只读：trace <LOCALE> <SEGMENT> [--source SOURCE] → nf-i18n-trace/1 {source,segment,translation{id,path,translation_digest,aligned,state},state,target,provenance,stored_source_ref,stored_ref_resolves,current_source{path,pointer,quote,digest},stale_reason,diff,term_hits,term_violations,provenance_violations,alignment_issues,trace_digest}；按当前源文件实际解析 source_ref/current_source 回原句；stale 段保留旧 target/旧源句 quote 并与当前源句 diff；缺 --source 且多源同含 segment→NF-I18N-001，找不到→NF-I18N-002", i18n_cmd.cmd_trace)
    p.add_argument("locale", metavar="LOCALE", help="目标 locale")
    p.add_argument("segment", metavar="SEGMENT", help="segment id（如 s2）")
    p.add_argument("--source", default=None, metavar="SOURCE", help="可选：明确指定源 id（缺省在 locale 内查找唯一含该 segment 的译文）")

    p = _i18n_leaf("verify", "只读 fail-closed：verify [SOURCE LOCALE] → nf-i18n-verify/1 {verified,complete,scope{kind:all|translation,source_id,locale},counts{sources,translations,termbases,tms,segments,translated,missing,stale,misaligned,alignment_issues,term_violations,provenance_violations,issues},items[{kind,id,digest,locale,source_id,state}],issues[{kind,translation_id,locale,segment_id,path,message,term_id,tm_id,expected,actual}],checks,verify_digest}；校验 closed/digest/id、结构对齐、source_ref 实时解析、provenance（TM/term 实际一致）、required 术语一致性；任何结构/术语/provenance issue→NF-I18N-005 exit1（result 仍带完整 issues）；指定 SOURCE LOCALE 且 stale→NF-I18N-006 exit3，缺译→NF-I18N-005 exit1；全量 verify 的 stale/missing 只进 counts（verified=true 表示档案/结构/术语自洽，complete 表示全 fresh 且无缺译）；tamper→NF-I18N-003；不写任何文件", i18n_cmd.cmd_verify)
    p.add_argument("source", nargs="?", default=None, metavar="SOURCE", help="可选：目标源 id（与 LOCALE 成对；都不给=全量校验）")
    p.add_argument("locale", nargs="?", default=None, metavar="LOCALE", help="可选：目标 locale（与 SOURCE 成对）")

    p = _i18n_leaf("list", "只读零写：list → nf-i18n-list/1 {sources[{id,source_locale,segments,source_digest,path}],translations[{id,locale,source_id,translation_digest,path,state,aligned,counts{translated,missing,stale},stale,missing}],termbases[{locale,terms,termbase_digest,path}],tms[{locale,entries,tm_digest,path}],invalid[{kind,path,code,message}],counts{sources,translations,termbases,tms,invalid},list_digest}；坏源/译文/术语表/TM 列 invalid 不静默跳过；空 root 返回空清单且不建目录", i18n_cmd.cmd_list)

    # ---------------------------------------------------------------- form-consistency (V7-39)
    fcons = sub.add_parser("form-consistency", help="V7-39 多形态一致性修复：consistency-docs/{source,long,card,qa}.json facts 键值（doc_digest）→ check 定位 value_mismatch/missing → fix-preview 两路（authority 以某形态为准重投影其它形态 / manual 同时改全部形态为同一新值）看 changes+diff → fix-apply（--confirm + --by human:<name> + 非空 --reason + preview digest）只改目标 facts/写 receipt 留旧值/写后复检 issue 消除 → stale/tamper fail-closed；receipts 历史；verify 全量或核验 report/preview 产物；纯 Python CLI，未接 MCP/Studio", description="V7-39 多形态一致性修复 nf-consistency-doc/1 + report/preview/receipt：check|show|fix-preview|fix-apply|receipts|verify；只读零写预览；只应用 preview changes；旧值留痕；stale/tamper")
    _add_json_flag(fcons)
    fcons.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 consistency-docs/consistency-receipts；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    fconssub = fcons.add_subparsers(dest="form_consistency_cmd", required=True, parser_class=NfParser)

    def _fcons_leaf(name: str, help_text: str, func):
        pp = leaf(fconssub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _fcons_leaf("check", "只读零写：check → nf-consistency-report/1 {id,checked_docs[{form,path,id,doc_digest}],facts{fact:{consistent,values{source,long,card,qa}}},issues[{id:csi_<fact>,fact,kind:value_mismatch|missing,forms[{form,path,pointer,value,digest}],distinct_values}],consistent,counts,docs,report_digest}；按 facts 逐键比较四形态，值不同→value_mismatch，某形态缺键→missing，全部一致→consistent=true issues=[]；文档坏/closed/digest 不符→NF-FCO-003", form_consistency_cmd.cmd_check)

    p = _fcons_leaf("show", "只读零写：show [RECEIPT_ID] → 省略=当前 nf-consistency-report/1；给 cfr_<16hex> 回执 id=核验后返回该 nf-consistency-receipt/1（旧值/前后 digest/复检）；回执不存在→NF-FCO-002，回执被改→NF-FCO-003", form_consistency_cmd.cmd_show)
    p.add_argument("target", nargs="?", default=None, metavar="RECEIPT_ID", help="可选：回执 id（cfr_...）；省略显示当前检查报告")

    p = _fcons_leaf("fix-preview", "只读零写：fix-preview ISSUE_ID --mode authority --authority-form FORM | --mode manual --manual FORM=VALUE（四次覆盖 source/long/card/qa，全部新值须一致）→ nf-consistency-fix-preview/1 {report_id,report_digest,issue_id,fact,mode,authority_form|null,manual|null,base[{form,path,doc_digest}],changes[{form,path,pointer,fact,old,new}],affected,diff,preview_digest}；authority 以该形态现有值为准重投影其它形态（authority 缺值/非法→001）；manual 同时改全部形态（缺目标/新值不一致→001）；只读不写任何文件", form_consistency_cmd.cmd_fix_preview)
    p.add_argument("issue_id", metavar="ISSUE_ID", help="issue id（csi_<fact>，来自 check）")
    p.add_argument("--mode", required=True, choices=("authority", "manual"), help="authority=以某形态为准重投影；manual=同时改全部形态为同一新值")
    p.add_argument("--authority-form", default=None, metavar="FORM", help="authority 模式：source|long|card|qa")
    p.add_argument("--manual", action="append", default=None, metavar="FORM=VALUE", help="manual 模式：可重复，须覆盖 source/long/card/qa 且新值一致")

    p = _fcons_leaf("fix-apply", "写（须 --confirm + 具名 --by human:<name> + 非空 --reason + 匹配的预览摘要）：fix-apply ISSUE_ID --mode ... --preview-digest HEX64 [--authority-form FORM | --manual FORM=VALUE ...] | fix-apply --preview preview.json → 只应用该预览 changes 的 /facts/<fact>（其它 facts/title/文档不动），写前后 doc_digest、旧值、preview/report digest、by/reason 进 nf-consistency-receipt/1（consistency-receipts/<id>.json，保留历史），写后复检 consistent/target issue 消除 → nf-consistency-apply-result/1；过期/重复/文档变形→NF-FCO-006 零写；被改 preview→NF-FCO-003 零写；缺 --confirm→NF-FCO-004 零写；by/reason 非法→NF-FCO-001 零写", form_consistency_cmd.cmd_fix_apply)
    p.add_argument("issue_id", nargs="?", default=None, metavar="ISSUE_ID", help="issue id（--preview 时可省略）")
    p.add_argument("--mode", default=None, choices=("authority", "manual"), help="authority|manual（--preview 时可省略）")
    p.add_argument("--authority-form", default=None, metavar="FORM", help="authority 模式：source|long|card|qa")
    p.add_argument("--manual", action="append", default=None, metavar="FORM=VALUE", help="manual 模式：可重复，须覆盖四形态且新值一致")
    p.add_argument("--preview-digest", default=None, metavar="HEX64", help="fix-preview 输出的 preview_digest")
    p.add_argument("--preview", default=None, metavar="preview.json", help="可选：fix-preview 保存的 nf-consistency-fix-preview/1 文件（closed/digest/base 校验）")
    p.add_argument("--confirm", action="store_true", help="显式确认写入（缺→NF-FCO-004 零写）")
    p.add_argument("--by", default=None, metavar="human:NAME", help="操作人，须 human:<name>")
    p.add_argument("--reason", default=None, help="非空原因（写入回执）")
    p.add_argument("--at", default=None, help="可选：ISO8601 时间（确定性测试用；缺省当前 UTC）")

    p = _fcons_leaf("receipts", "只读零写：receipts → nf-consistency-receipts/1 {receipts[{id,schema,preview_digest,report_id,report_digest,issue_id,fact,mode,authority_form,manual,by,reason,applied_at,changes[{form,path,pointer,fact,old,new}],diff,before,after,recheck,receipt_digest}],counts{receipts},receipts_digest}；每条回执 closed+digest+id 派生复核，坏回执→NF-FCO-003", form_consistency_cmd.cmd_receipts)

    p = _fcons_leaf("verify", "只读 fail-closed：verify [--report report.json | --preview preview.json] → nf-consistency-verify/1 {verified,scope{kind:all|report|preview,target},consistent,report_id,report_digest,artifact_digest,counts{docs,facts,issues,receipts},checks,items,issue_ids,verify_digest}；默认全量=docs closed/digest + 一致性 + receipts 校验，仍有 issues→NF-FCO-005（result 带完整 verify）；--report/--preview 复核保存产物：摘要不符/伪造→NF-FCO-003，文档已变→NF-FCO-006 stale；不写任何文件", form_consistency_cmd.cmd_verify)
    p.add_argument("--report", default=None, metavar="report.json", help="可选：check 保存的 nf-consistency-report/1 产物")
    p.add_argument("--preview", default=None, metavar="preview.json", help="可选：fix-preview 保存的 nf-consistency-fix-preview/1 产物")

    # ---------------------------------------------------------------- form-pack (V7-40)
    fpack = sub.add_parser("form-pack", help="V7-40 形态包：nf-form-pack/1 自包含声明（id/name/semver/form_kind/publisher/description/JSON Schema output_schema/声明式 projection declarative-v1/可验 samples/preview template/pack_digest）→ validate 校验 schema+projection+样例可复现+摘要 → preview 只读零写投射新形态与预览 → install --confirm 按 pack_digest 入 form-packs/installed 库 → enable/disable 维护 form-packs/enabled.json（同 form_kind 冲突拒绝）→ project --kind 只对已启用形态投射（改 manifest 不改 Python 核心）→ list/show/verify；tamper/冲突/未启用 fail-closed；纯 Python CLI，未接 MCP/Studio", description="V7-40 形态包 nf-form-pack/1：validate|preview|install|enable|disable|list|show|project|verify；第三方声明式新形态安装即用、带可验样例、从形态库启用；不改核心；纯 Python")
    _add_json_flag(fpack)
    fpack.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 form-packs/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    fpacksub = fpack.add_subparsers(dest="form_pack_cmd", required=True, parser_class=NfParser)

    def _fpack_leaf(name: str, help_text: str, func):
        pp = leaf(fpacksub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _fpack_leaf("validate", "只读零写：validate PACK_DIR|manifest.json → 校验 manifest closed schema、semver/core_min、output_schema 合法 Draft2020-12(=object/本地 $ref)、projection 仅 declarative-v1 合法 op、preview 模板、每个样例 projection(input)==expected_output 且 output_schema 通过且 expected_digest==digest(expected_output) → nf-form-pack-validation/1 {valid,pack_id,name,version,form_kind,pack_digest,sample_count,samples[{id,actual_digest,expected_digest,schema_valid}],checks,validation_digest}；坏 manifest/schema/projection/样例→NF-FPK-001 exit1；缺文件→NF-FPK-002 exit2；manifest.pack_digest 不符→NF-FPK-003 exit3", form_pack_cmd.cmd_validate)
    p.add_argument("pack", metavar="PACK_DIR|MANIFEST", help="形态包目录（含 manifest.json）或 manifest.json 路径")

    p = _fpack_leaf("preview", "只读零写、不安装不启用：preview PACK_DIR|manifest.json [--sample SAMPLE_ID | --input INPUT.json|-] → 整包先过 validate，再对样例或给定输入运行声明式 projection 投射出该包声明的 form_kind 输出（过 output_schema）并渲染 preview template → nf-form-pack-preview/1 {pack_id,name,version,form_kind,pack_digest,source{kind:sample|input,sample_id|null},input,output,output_digest,preview{title,text},preview_digest}；缺省用首个样例；--sample 与 --input 互斥；不写任何文件/不建目录", form_pack_cmd.cmd_preview)
    p.add_argument("pack", metavar="PACK_DIR|MANIFEST", help="形态包目录（含 manifest.json）或 manifest.json 路径")
    p.add_argument("--sample", default=None, metavar="SAMPLE_ID", help="可选：包内样例 id（缺省首个样例）")
    p.add_argument("--input", default=None, metavar="INPUT.json|-", help="可选：输入 JSON 对象文件（- 为 stdin）；与 --sample 互斥")

    p = _fpack_leaf("install", "写（须 --confirm，否则 NF-FPK-004 exit1 零写）：install PACK_DIR|manifest.json --confirm [--at ISO8601] → 整包 validate 后按 pack_digest 写入 --root/form-packs/installed/<pack_id>@<version>.json（nf-form-pack-installed/1：记录 manifest+installed_at+record_digest，canonical+LF 原子写）；同 id+version 同 digest 幂等（不重写、idempotent=true）；同 id+version 异 digest→NF-FPK-005 exit3 零写；不改核心；安装不自动启用 → nf-form-pack-install-result/1", form_pack_cmd.cmd_install)
    p.add_argument("pack", metavar="PACK_DIR|MANIFEST", help="形态包目录（含 manifest.json）或 manifest.json 路径")
    p.add_argument("--confirm", action="store_true", help="显式确认写入形态库（缺→NF-FPK-004 零写）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：安装时间（确定性测试用；缺省当前 UTC）")

    p = _fpack_leaf("enable", "写（幂等）：enable PACK_ID [--version V] → 复核已安装记录 closed/record_digest/manifest/samples 后把 {pack_id,version,form_kind,pack_digest} 加入 --root/form-packs/enabled.json（nf-form-pack-enabled/1 + enabled_digest，按 form_kind/pack_id/version 排序）；启用后 project --kind <form_kind> 可用；同一 form_kind 已被其它包/版本启用→NF-FPK-005 exit3 零写（先 disable）；已启用再 enable→changed=false；未安装→NF-FPK-002；已装记录被改→NF-FPK-003 → nf-form-pack-operation/1", form_pack_cmd.cmd_enable)
    p.add_argument("pack_id", metavar="PACK_ID", help="已安装形态包 id（fpk_...，来自 list）")
    p.add_argument("--version", default=None, metavar="SEMVER", help="可选：已安装版本（同 id 多版本时必填）")

    p = _fpack_leaf("disable", "写（幂等）：disable PACK_ID [--version V] → 从 enabled.json 移除该包版本条目并重算 enabled_digest；之后 project --kind <其 form_kind>→NF-FPK-006 exit1（未启用）零写；未启用再 disable→changed=false；未安装→NF-FPK-002；注册表/已装记录被改→NF-FPK-003 → nf-form-pack-operation/1", form_pack_cmd.cmd_disable)
    p.add_argument("pack_id", metavar="PACK_ID", help="已安装形态包 id")
    p.add_argument("--version", default=None, metavar="SEMVER", help="可选：已安装版本（同 id 多版本时必填）")

    p = _fpack_leaf("list", "只读零写：list → 形态库全部已安装与已启用 → nf-form-pack-library/1 {packs[{pack_id,name,version,form_kind,publisher,pack_digest,installed_at,sample_count,enabled}],enabled[{pack_id,version,form_kind,pack_digest}],counts{installed,enabled},library_digest}；空/缺 root 返回空清单且不建目录；任何记录/注册表被改→NF-FPK-003", form_pack_cmd.cmd_list)

    p = _fpack_leaf("show", "只读零写：show PACK_ID [--version V] → 核验后返回该已安装包完整 manifest+启用状态 → nf-form-pack-show/1 {pack_id,version,form_kind,name,publisher,pack_digest,installed_at,record_digest,enabled,sample_count,manifest,show_digest}；未安装→NF-FPK-002；多版本须 --version（否则 NF-FPK-001）；被改→NF-FPK-003", form_pack_cmd.cmd_show)
    p.add_argument("pack_id", metavar="PACK_ID", help="已安装形态包 id")
    p.add_argument("--version", default=None, metavar="SEMVER", help="可选：已安装版本（同 id 多版本时必填）")

    p = _fpack_leaf("project", "只读零写：project --kind FORM_KIND [--sample SAMPLE_ID | --input INPUT.json|-] → 仅当该 form_kind 在 enabled.json 中启用：核验 enabled→installed→manifest 摘要链与样例后，用包内声明式 projection 投射 → nf-form-pack-projection/1 {pack_id,name,version,form_kind,pack_digest,source{kind,sample_id|null},input,output,output_digest,preview{title,text},projection_digest}；未启用/不存在→NF-FPK-006 exit1 零写；被改→NF-FPK-003；缺省用该包首个样例", form_pack_cmd.cmd_project)
    p.add_argument("--kind", required=True, metavar="FORM_KIND", help="已启用的新形态名（如 faq_list / flashcard）")
    p.add_argument("--sample", default=None, metavar="SAMPLE_ID", help="可选：该包样例 id（缺省首个样例）")
    p.add_argument("--input", default=None, metavar="INPUT.json|-", help="可选：输入 JSON 对象文件（- 为 stdin）；与 --sample 互斥")

    p = _fpack_leaf("verify", "只读 fail-closed：verify → 全量核验形态库 closed store（无未知条目/符号链接）、全部 installed 记录 closed/record_digest/文件名、manifest closed+pack_digest、output_schema/projection/preview、全部样例投射==expected_output+expected_digest、enabled 注册表 closed/enabled_digest/唯一 form_kind、enabled 条目与已装 pack_digest/form_kind 一致 → nf-form-pack-verify/1 {verified:true,counts{installed,enabled,checked_samples},checks,packs[{pack_id,version,form_kind,pack_digest,enabled}],issues:[],verify_digest}；任何 tamper/坏档→NF-FPK-003 exit3 且 result 为 verified=false 的 verify 报告（issues 列原因）；空库/缺 root 通过且不建目录", form_pack_cmd.cmd_verify)

    # ---------------------------------------------------------------- multiform-export (V7-41)
    mfexp = sub.add_parser("multiform-export", help="V7-41 一次性多形导出：nf-multiform-export/1（同一真实源一次导出 long|card|qa × md|json|html|docx|pdf|epub 到 --root/multiform-exports/<id>/，一份 manifest 清单列出全部产出：每项 target_id/form/format/path/status done|failed/error?/bytes/sha256/output_digest/attempt；一项失败只标该 entry failed、其他照常 done、整体 complete|partial|failed 诚实；retry --failed-only --confirm 只重试 failed、成功项文件/字节/sha/attempt 原样不动、history 追加；verify/show/list fail-closed：tamper→NF-MFX-003、源变→NF-MFX-006 stale；docx 为真实 OOXML zip（固定 ZIP 元数据无时间戳）；pdf 为真实分页 PDF（reportlab 软依赖，嵌入可用 CJK TrueType 字体，invariant 无时间戳）；epub 为真实 EPUB3（mimetype stored first + container/OPF/NAV/章节 XHTML/CSS）；其他合法格式（odt/rtf 等）仍诚实 unsupported；纯 Python（reportlab 为可选软依赖），未接 MCP/Studio；富块增强：DOCX image(data_hex PNG/JPEG→media+drawing)/hyperlink/comment(comments.xml+commentsExtended+commentsIds)/table colspan·rowspan(gridSpan/vMerge)/page_break/section_break + --style V7-83 tokens 真实写 styles.xml/sectPr；PDF outline 书签/超链接/图片/元数据/可选加密；EPUB images/超链接；波次4增强：DOCX embed_font 嵌入 TrueType(fontTable.xml+odttf GUID XOR+settings)、批注线程回复/已解决(commentsExtended paraIdParent/done+commentsIds)、修订跟踪 w:ins/w:del、内部书签 bookmark/w:anchor；不支持块显式 ValueError）", description="V7-41 一次性多形导出 nf-multiform-export/1：run|show|list|retry|verify；多形态×多格式（md/json/html/docx/pdf/epub）单清单、失败隔离、只重试失败、digest/bytes/verify/tamper/stale；富 DOCX 图片/批注/超链接/表格/样式 tokens；PDF 书签/链接/图片/加密；EPUB 图片；纯 Python")
    _add_json_flag(mfexp)
    mfexp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 multiform-exports/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    mfxsub = mfexp.add_subparsers(dest="multiform_export_cmd", required=True, parser_class=NfParser)

    def _mfx_leaf(name: str, help_text: str, func, aliases: list[str] | None = None):
        pp = mfxsub.add_parser(name, aliases=aliases or [], help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _mfx_leaf("run", "写（一次导出）：run --source SOURCE.json --targets targets.json [--order-id ID] [--at ISO8601] → 校验 nf-multiform-export-source/1 + nf-multiform-export-request/1（targets[{id,form:long|card|qa,format}]，格式 md|json|html|docx|pdf|epub 有内置确定性 renderer（docx=真实 OOXML zip：[Content_Types].xml/_rels/.rels/word/document.xml/word/styles.xml/word/numbering.xml；标题 Title/Heading1-3、段落 Normal/Subtitle、列表 ListParagraph+w:numPr；XML 转义；ZIP 元数据固定 1980-01-01、无时间戳；无复杂分页/嵌入字体/宏；pdf=真实分页 PDF（reportlab 软依赖，嵌入候选 CJK TrueType 字体 simhei/msyh 等，invariant 无时间戳，页脚页码；无加密/表单/批注）；epub=真实 EPUB3 zip（mimetype stored first、META-INF/container.xml、OEBPS/content.opf、OEBPS/nav.xhtml、每章节 XHTML+CSS，固定 dcterms:modified；无 DRM/媒体））；块级 API 支持 image(data_hex/data_b64 PNG/JPEG→word/media+rels+drawing)、hyperlink(外部 rel)、comment(comments.xml+commentsExtended+commentsIds+commentRangeStart/End/Reference)、table(colspan/rowspan→gridSpan/vMerge)、page_break/section_break(landscape)；PDF 另有 outline 书签/超链接/图片/可选加密；EPUB 支持 images/超链接；--style STYLE 用 V7-83 tokens 真实写 styles.xml+sectPr 页边距（内容 output_digest 不变）；其他合法格式（如 odt/rtf）该目标 failed unsupported_format 隔离）→ 读源但只读不改；写 --root/multiform-exports/<mfx_id>/<form>-<target_id>.<format>（md/json/html 为 UTF-8 + LF，json 为 canonical+LF，docx 为确定性 OOXML zip 字节，pdf 为确定性分页 PDF 字节，epub 为确定性 EPUB3 zip 字节）与一份 --root/multiform-exports/manifests/<mfx_id>.json（nf-multiform-export/1：source{id,digest=源文件原始字节 sha256,path}/targets/manifest 条目[{target_id,form,format,path,status:done|failed,error?,bytes,sha256=输出文件字节 sha256,output_digest=digest(形态投射对象),attempt}]/counts{targets,done,failed}/status:complete|partial|failed/attempt/history/manifest_digest=digest(去 manifest_digest)）→ nf-multiform-export-run-result/1 {schema,action:run,manifest_path,idempotent,changed,status,counts,manifest_digest,manifest,run_digest}；全部 done→exit0；任一 failed→整体 partial|failed、exit1 NF-MFX-005 且 error 信封 result 仍带完整 manifest；同请求重复 run→idempotent=true 不重写（partial 不重跑，用 retry）；无效 target/form/schema→NF-MFX-001 exit1 零写；缺文件→NF-MFX-002 exit2；源被改→NF-MFX-003", multiform_export_cmd.cmd_run)
    p.add_argument("--source", required=True, metavar="SOURCE.json", help="只读真实源：nf-multiform-export-source/1（id/title/units[]/cards[]?/qa[]?/source_digest）")
    p.add_argument("--targets", required=True, metavar="TARGETS.json", help="请求：nf-multiform-export-request/1（schema/targets[{id,form:long|card|qa,format}]/order_id?）")
    p.add_argument("--order-id", default=None, metavar="ID", help="可选：订单 id（覆盖请求内 order_id；参与确定导出 id）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：history.at 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--style", default=None, metavar="STYLE", help="可选：V7-83 样式包 id（sty_...；从 --style-root/--root 的 style-packs/ 读取）；仅 docx 目标真实应用 tokens 到 word/styles.xml 与 sectPr 页边距，内容 output_digest 不变；manifest.style 记录 {id,version,pack_digest,tokens}，导出 id 含 style ref（与无 style 导出不同）")
    p.add_argument("--style-root", default=None, metavar="DIR", help="可选：样式包 store 根（含 style-packs/；缺省同 --root）")

    p = _mfx_leaf("show", "只读 fail-closed：show MANIFEST（路径或 mfx id）[--root ROOT] → 核验 manifest closed/摘要/语义/产物字节/源新鲜度后 → nf-multiform-export-show/1 {manifest_path,state:current|stale,status,counts,manifest,issues[],show_digest}；结构/摘要/产物被改→NF-MFX-003 exit3；源变→NF-MFX-006 exit3 且 result 带 state=stale 报告；缺失→NF-MFX-002 exit2；零写", multiform_export_cmd.cmd_show)
    p.add_argument("manifest", metavar="MANIFEST", help="清单路径或 multiform-exports/manifests 下的 mfx_<16hex> id")

    p = _mfx_leaf("list", "只读零写：list [--root ROOT] → nf-multiform-export-list/1 {exports[{id,manifest_path,source_id,status,counts,attempt,manifest_digest,stale}],invalid[{path,code,message}],counts{exports,complete,partial,failed,stale,invalid},list_digest}；逐清单纯校验（tamper 归 invalid 不静默；源变标 stale）；空 root 返回空清单且不建目录", multiform_export_cmd.cmd_list)

    p = _mfx_leaf("retry", "写（须 --failed-only --confirm，否则 NF-MFX-004 exit1 零写）：retry MANIFEST --failed-only --confirm [--root ROOT] [--at ISO8601] → 先整份 verify（tamper→NF-MFX-003、源变 stale→NF-MFX-006，零写）→ 仅重试 status=failed 的 target：成功项的文件/bytes/sha256/output_digest/attempt 原样不动，只重写失败 target 输出并更新其 entry（done 后带新 attempt），整体 attempt+1、history 追加 retry_failed 记录、status/counts/manifest_digest 重算并原子写回原 manifest；无 failed→already=true changed=false 幂等零写 exit0；重试后仍 failed→exit1 NF-MFX-005 且 result 给新 manifest；全部 done→exit0 → nf-multiform-export-retry-result/1", multiform_export_cmd.cmd_retry, aliases=["export-retry"])
    p.add_argument("manifest", metavar="MANIFEST", help="清单路径或 mfx id")
    p.add_argument("--failed-only", action="store_true", help="必须显式给出：只重试 failed 项（成功项绝不重跑/覆盖）")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：确认写入（缺→NF-MFX-004 零写）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：追加 history.at 时间（确定性测试用）")

    p = _mfx_leaf("verify", "只读 fail-closed：verify [MANIFEST] [--root ROOT] → 核验单个 MANIFEST（路径或 id）或 --root 下全部清单：closed schema/manifest_digest/id 派生/受控路径/targets 条目对齐/counts/status/history attempt/路径逃逸与符号链接/每个 done 输出存在且 bytes+sha256 对/按源重投射 output_digest 与重渲染字节对/源原始字节摘要新鲜；failed 项 error 与原因自洽 → nf-multiform-export-verify/1 {verified,scope{kind:manifest|root,target},counts{manifests,valid,invalid,stale,targets,done,failed,checked_outputs},checks[],items[],issues[],verify_digest}；integrity→NF-MFX-003 exit3 且 result 为 verified=false 报告；源变→NF-MFX-006 exit3 报告；诚实 partial 清单的完整性可 verified=true exit0（status 仍 partial）；空 root→verified=true 零写", multiform_export_cmd.cmd_verify)
    p.add_argument("manifest", nargs="?", default=None, metavar="MANIFEST", help="可选：清单路径或 mfx id；缺省=核验 --root 下全部清单")

    # V7-43：生产证明等价入口（与 nf build-receipt verify 同一实现；不改已有 order 命令语义）
    p = _order_leaf("verify-receipt", "V7-43 生产证明等价入口：verify-receipt --receipt FILE [--root ROOT] → 与 nf build-receipt verify 同一独立只读校验（重算 receipt_digest/id/human/步骤派生 + 重读实际 order/inputs/outputs/recipe lock/gate 报告/受控目录集合）；篡改→NF-BRC-003 exit3、stale/不符→NF-BRC-004 exit3、成功 exit0；不写盘、不改已有 order 命令语义", build_receipt_cmd.cmd_verify)
    p.add_argument("--receipt", required=True, metavar="FILE", help="生产证明 nf-build-receipt/1 JSON 文件路径（或 root/build-receipt/receipts 下的 brc id）")

    # ---------------------------------------------------------------- form-a11y (V7-42)
    faa = sub.add_parser("form-a11y", help="V7-42 形态可访问性检查 nf-form-a11y/1：长文/卡片/问答同一套 a11y 规则集（图片缺 alt/alt 空、标题多 h1/跳级、阅读顺序缺失/非法/异常、卡片/问答必填为空）；每条 violation 带 id/rule_id/severity/form/path/pointer/message/why/fix；per_form pass/errors/warns + overall pass|fail；fix-preview 给 changes[{issue_id,rule_id,form,path,pointer,old,new}]/diff/preview_digest 且不可修列 unrepairable；fix-apply 须 --confirm --by 具名人类 --reason 只改目标 alt 并写复检报告+receipt（保留 old/digests）；show/verify/check 只读（check/fix-preview 的 --out 只写该报告/预览文件）；tamper→NF-FAA-003、源变/过期→NF-FAA-006；纯 Python，未接 MCP/Studio）", description="V7-42 形态可访问性检查：check|show|fix-preview|fix-apply|verify|list；三形态同一规则集、per-form+overall 状态、违规定位、修复预览/确认应用/复检、tamper/stale、只读清单；纯 Python")
    _add_json_flag(faa)
    faa.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 form-a11y/reports|receipts；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    faasub = faa.add_subparsers(dest="form_a11y_cmd", required=True, parser_class=NfParser)

    def _faa_leaf(name: str, help_text: str, func):
        pp = faasub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _faa_leaf("check", "只读（--out 只写该报告文件，不写 store、不改文档）：check DOC DOC DOC [--root ROOT] [--at ISO8601] [--out REPORT.json] → DOC 须恰好为 long/card/qa 三形态各一份 nf-a11y-doc/1（closed schema + doc_digest）→ nf-a11y-result/1 {schema,id,at,ruleset{id,version,digest},docs[{form,path,sha256,doc_digest,doc_id}],issues[{id,rule_id,severity,form,doc_id,path,pointer,message,why,fix{repairable,suggested_alt?,from?,reason?}}],per_form{long|card|qa:{pass,errors,warns}},counts{issues,errors,warns,forms_checked,forms_passed},overall:pass|fail,result_digest}；任一 error→该形态 fail→overall fail；坏 schema→NF-FAA-001、缺文件→002、doc_digest 被改→003；overall 为状态不改变 exit0", form_a11y_cmd.cmd_check)
    p.add_argument("docs", nargs="+", metavar="DOC", help="恰好三份形态文档（long/card/qa 各一份；nf-a11y-doc/1）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：报告时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--out", default=None, metavar="REPORT.json", help="可选：把 nf-a11y-result/1 报告写到该路径（canonical JSON+LF；只写报告，不写 store、不改文档）；缺省完全零写")

    p = _faa_leaf("fix-preview", "只读零写（--out 只写预览文件，不改文档/不写 store）：fix-preview DOC DOC DOC [--report REPORT] [--root ROOT] [--at ISO8601] [--expires-at ISO8601] [--out PREVIEW.json] → 校验三形态文档；给了 --report 时先核验其未篡改且不过期/不过时 → nf-a11y-fix-preview/1 {schema,id,at,expires_at?,ruleset,result{id,result_digest,at},docs[...],changes[{issue_id,rule_id,form,path,pointer,old:null|string,new}],unrepairable[{issue_id,rule_id,form,path,pointer,reason}],counts{changes,unrepairable},diff,preview_digest}；只有 alt 缺/空且能从 title→caption→alt_hints→文件名主干 得到候选才进 changes（old=null 表示 alt 原缺失）；标题/阅读顺序/卡片/问答结构等列入 unrepairable 不假装可修", form_a11y_cmd.cmd_fix_preview)
    p.add_argument("docs", nargs="+", metavar="DOC", help="恰好三份形态文档（long/card/qa 各一份）")
    p.add_argument("--report", default=None, metavar="REPORT", help="可选：check --out 保存的报告路径或 root/form-a11y/reports 下的 id；须与当前三份文档一致（否则 NF-FAA-006 stale）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：预览时间（缺省当前 UTC）")
    p.add_argument("--expires-at", default=None, metavar="ISO8601", help="可选：过期时间（须晚于 --at；fix-apply 的 --at 晚于它→NF-FAA-006 零写）")
    p.add_argument("--out", default=None, metavar="PREVIEW.json", help="可选：把预览写到该路径；缺省完全零写")

    p = _faa_leaf("fix-apply", "写（须 --confirm --by 具名人类 --reason，缺/占位名→NF-FAA-004 exit1 零写）：fix-apply PREVIEW.json --confirm --by NAME --reason TEXT [--root ROOT] [--at ISO8601] → 核验预览 closed/id/preview_digest/与当前文档重算一致、未过期、源未变（tamper→003、stale/过期→006 零写；changes 为空→005 exit1 零写）→ 仅把 changes 指向的 alt 字段写入对应形态文档（top-level image 的 /items/i/alt 或 card/qa 嵌入图的 /items/i/image/alt），重算 doc_digest，其他字段逐字节语义不变；重算复检结果并写 root/form-a11y/reports/<id>.json，写 receipt root/form-a11y/receipts/<id>.json（保留 changes.old/docs_before/预览 digest）→ nf-a11y-fix-apply-result/1 {schema,action,changed,at,receipt_path,receipt,recheck,resolved_issue_ids,remaining_issues,all_applied_resolved,overall,apply_digest}；复检通过→overall=pass，尚有不可修违规→overall=fail 且 remaining_issues 诚实列出", form_a11y_cmd.cmd_fix_apply)
    p.add_argument("preview", metavar="PREVIEW", help="fix-preview --out 保存的预览路径（或 root/form-a11y/previews 下的 id）")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：确认应用预览中的目标修复")
    p.add_argument("--by", default=None, metavar="NAME", help="必须：具名人类批准人（非空、非 ai/agent/bot/system 等占位名）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="必须：修复理由（非空，写入 receipt）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：应用时间（缺省当前 UTC；晚于 preview.expires_at→NF-FAA-006）")

    p = _faa_leaf("show", "只读 fail-closed：show REPORT [--root ROOT] → 报告路径或 root/form-a11y/reports 下的 id → 核验 closed schema/result_digest/id/规则集/逐 issue 派生/per_form/overall 与按文档重算，再核验 docs 原始字节 sha256 新鲜度 → nf-a11y-show/1 {report_path,state:current|stale,overall,per_form,counts,issues,problems[],report,show_digest}；篡改→NF-FAA-003 exit3；源变/缺失 stale→NF-FAA-006 exit3 且 result.state=stale；零写", form_a11y_cmd.cmd_show)
    p.add_argument("report", metavar="REPORT", help="报告路径或 root/form-a11y/reports 下的 id")

    p = _faa_leaf("verify", "只读 fail-closed：verify [ARTIFACT] [--root ROOT] → 自动识别 report(nf-a11y-result/1)/preview(nf-a11y-fix-preview/1)/receipt(nf-a11y-receipt/1) 或 args 缺省时扫描 root/form-a11y/{reports,receipts,previews}/*.json → 核验 closed schema/digest/id/规则集/docs 新鲜（sha256）/按当前文档重算报告与预览/由当前文档回退 receipt.changes 旧值得到 docs_before 并重算修复前结果/复检报告一致 → nf-a11y-verify/1 {verified,scope{kind:artifact|root,artifact,target},counts{artifacts,valid,invalid,stale},checks[],items[{artifact,path,id,valid,stale,overall?,issues[{code,message,path?}]}],verify_digest}；篡改/损坏→NF-FAA-003 exit3 且 result.verified=false；仅源变/缺失 stale→NF-FAA-006 exit3 报告；空 root→verified=true counts 0 零写", form_a11y_cmd.cmd_verify)
    p.add_argument("artifact", nargs="?", default=None, metavar="ARTIFACT", help="可选：report/preview/receipt 路径或 store 下 id；缺省=核验 --root 下全部产物")

    p = _faa_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/form-a11y/{reports,receipts,previews}/*.json，逐项复用 verify 的核验（closed schema/digest/id/规则集/源文档 sha256 新鲜/按当前文档重算）→ nf-a11y-list/1 {schema,items[{artifact,path,id,valid,stale,overall?,issues[{code,message,path?}]}],counts{artifacts,valid,invalid,stale},ok,checks,list_digest}；坏/被改产物标 valid=false、源变/缺失标 stale，均列入 items 不抛错、不静默、不修复（exit0，ok=false）；空/缺失 root→空清单 counts 0 且不建目录；零写", form_a11y_list_cmd.cmd_list)

    # ---------------------------------------------------------------- build-receipt (V7-43)
    brc = sub.add_parser("build-receipt", help="V7-43 生产证明（Build Receipt）nf-build-receipt/1：从真实订单/源文件/做法锁/步骤/门报告生成每单一份自包含证明（输入 sha256+bytes、recipe lock、steps input/output digest、输出 sha256+bytes、已过 gates report digest、human 可读摘要、receipt_digest 可复算）；独立只读 verify 重读实际文件逐项比对（被改/缺/多具体 path 定位）、tamper→NF-BRC-003/stale→NF-BRC-004、恢复通过；generate|show|list|verify|render；另提供等价入口 nf order verify-receipt；本地 canonical sha256 链非签名；纯 Python，未接 MCP/Studio", description="V7-43 生产证明：generate|show|list|verify|render；真实文件 digests、做法锁、步骤、门、human 可读、独立只读校验、tamper/stale 定位；纯 Python")
    _add_json_flag(brc)
    brc.add_argument("--root", default=argparse.SUPPRESS, help="构建根（含 orders/ 与 build-receipt/{inputs,artifacts,recipe.lock.json,gates,records,receipts}；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio）")
    brcsub = brc.add_subparsers(dest="build_receipt_cmd", required=True, parser_class=NfParser)

    def _brc_leaf(name: str, help_text: str, func):
        pp = brcsub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _brc_leaf("generate", "写：generate RECORD [--root ROOT] [--out FILE] [--by NAME] [--at ISO8601] → 读真实构建记录 nf-build-record/1（root/build-receipt/records 下的 id 或 JSON 文件路径）→ 校验真实 nf-production-order/1 订单、做法锁 nf-build-recipe-lock/1（lock_digest 复算且与订单 recipe 绑定）、gate 报告 nf-build-gate-report/1（gate_digest 复算且 status 必须 passed，否则 NF-BRC-005）→ 重新量实际 inputs/outputs sha256+bytes 并与记录声明比对（不符→NF-BRC-004 stale，拒绝编造）；受控目录出现记录未声明文件→NF-BRC-001；steps input_digest/output_digest 由实际输入/输出清单派生（digest([{path,sha256,bytes}]))；写 nf-build-receipt/1（id=brc_*、human=确定性可读摘要、receipt_digest=digest(去 receipt_digest)）到 root/build-receipt/receipts/<id>.json 或 --out（canonical JSON+LF）→ nf-build-receipt-generate-result/1；缺文件→NF-BRC-002", build_receipt_cmd.cmd_generate)
    p.add_argument("record", metavar="RECORD", help="构建记录：nf-build-record/1 JSON 文件路径，或 root/build-receipt/records 下的 brd id")
    p.add_argument("--out", default=None, metavar="FILE", help="可选：证明输出文件（缺省 root/build-receipt/receipts/<brc_id>.json）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：证明人 by（1..80 字符；缺省 nf-build-receipt）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：created_at 时间（确定性测试用；缺省当前 UTC）")

    p = _brc_leaf("verify", "只读 fail-closed（零写）：verify --receipt FILE [--root ROOT]（或省略 --receipt 扫描 root/build-receipt/receipts/*.json）→ 独立重算 receipt_digest/id/human/步骤派生摘要（receipt closed/schema/重复路径/步骤覆盖），再重新读实际 order 文件（sha256/bytes/schema/id/revision/recipe 绑定）、inputs/outputs（sha256+bytes）、recipe lock 文件（sha256/bytes/schema/lock_digest/id/version）、gate 报告（report_digest/bytes/schema/gate_digest/id/status）、受控目录集合（多余文件 unexpected）逐项比对 → nf-build-receipt-verify/1 {scope,verified,state:current|stale|invalid,checks,counts,issues[{code,kind,message,path,file?}],items,receipt_digest,verify_digest}；篡改/坏 JSON→NF-BRC-003 exit3，stale/文件被改/缺/多→NF-BRC-004 exit3（JSON 信封带 verified=false 完整报告），全部通过 exit0；--root 缺省从 root/build-receipt/receipts/<id>.json 推断", build_receipt_cmd.cmd_verify)
    p.add_argument("--receipt", default=None, metavar="FILE", help="可选：nf-build-receipt/1 证明文件路径或 root/build-receipt/receipts 下的 brc id；省略=校验 --root 下全部证明")

    p = _brc_leaf("show", "只读 fail-closed：show RECEIPT [--root ROOT] → 与 verify 同一套校验，再给可读证明 → nf-build-receipt-show/1 {receipt_path,root,state,verified,id,receipt_digest,receipt,checks,issues,verify,show_digest}；human 输出=receipt.human + receipt_digest；篡改→NF-BRC-003 exit3、stale→NF-BRC-004 exit3、通过 exit0；零写", build_receipt_cmd.cmd_show)
    p.add_argument("receipt", metavar="RECEIPT", help="证明文件路径或 root/build-receipt/receipts 下的 brc id")

    p = _brc_leaf("render", "只读（可选 --out 只写可读文本文件）：render RECEIPT [--root ROOT] [--out FILE.md] → 先跑与 verify 相同校验（篡改→003、stale→004，exit3 不输出可读文本），通过后给 receipt.human 可读 Markdown（订单/输入/做法锁/步骤/输出/门 + digests）→ nf-build-receipt-render/1 {id,receipt_digest,text,out?,render_digest}；非 JSON 输出=可读文本 + receipt_digest 尾注", build_receipt_cmd.cmd_render)
    p.add_argument("receipt", metavar="RECEIPT", help="证明文件路径或 root/build-receipt/receipts 下的 brc id")
    p.add_argument("--out", default=None, metavar="FILE.md", help="可选：把可读摘要（UTF-8 LF）写到该文本文件")

    p = _brc_leaf("list", "只读零写：list [--root ROOT] → 逐份校验 root/build-receipt/receipts/*.json → nf-build-receipt-list/1 {root,receipts[{receipt_path,id,state,valid,receipt_digest,order_id,created_at,by,counts,issues}],counts{receipts,valid,invalid,stale},list_digest}；坏/被改证明标 invalid、stale 标 stale 不静默；空 root→空清单 counts 0 exit0", build_receipt_cmd.cmd_list)

    # ---------------------------------------------------------------- verify-only (V7-44)
    vfy = sub.add_parser("verify-only", help="V7-44 只验不建（verify-only）nf-verify-only-manifest/1：读复现包/证明清单，对当前根下现物逐项只读比对 sha256+bytes（ok|missing|mismatch|unexpected|invalid，expected/actual 均给出），scope/exclude 清晰；不运行生成器、不解压、不重建、不修复、不写任何文件（无缓存/无 temp）；human 逐项可读 + --json parity；manifest_digest/id/tamper/不安全路径 fail-closed；verify|show|list；本地 canonical sha256 链非签名；纯 Python，未接 MCP/Studio", description="V7-44 只验不建：verify|show|list；只读逐项比对现物 digest/bytes、缺件可读、多出 unexpected、零写不重建；纯 Python")
    _add_json_flag(vfy)
    vfy.add_argument("--root", default=argparse.SUPPRESS, help="验证根（含清单声明的根相对路径；缺省由 <root>/verify-only/manifests 布局推断，否则 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio；缺根→NF-VFY-002，不创建）")
    vfysub = vfy.add_subparsers(dest="verify_only_cmd", required=True, parser_class=NfParser)

    def _vfy_leaf(name: str, help_text: str, func):
        pp = vfysub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _vfy_leaf("verify", "只读零写：verify MANIFEST [--root ROOT] → 读 nf-verify-only-manifest/1（严格 JSON+closed schema+manifest_digest/id 复算+重复路径/scope/exclude 校验），对根下现物逐条 lstat（拒绝符号链接/绝对路径/../越界）并只读流式复量 sha256+bytes，对比清单 expected → nf-verify-only-result/1 {manifest{id,digest,computed_digest,path},root,scope,exclude,items[{path,status,role,required,expected,actual,reason_code,reason}],issues,counts{files,ok,missing,mismatch,unexpected,invalid},overall:valid|invalid,verify_digest}；scope 内 exclude 外未声明文件→unexpected，scope 外与 exclude 忽略；required=false 缺失仍列 missing 但不拉低 overall；缺/改/多→NF-VFY-004 exit1（result 带完整报告），清单篡改/坏 JSON/schema/不安全路径→NF-VFY-003 exit3，缺清单/缺根→NF-VFY-002 exit2；不写盘/不重建/不执行任何生成器；--json 信封 ok=false 仍带完整 result", verify_only_cmd.cmd_verify)
    p.add_argument("manifest", metavar="MANIFEST", help="nf-verify-only-manifest/1 清单文件路径，或 --root 下 verify-only/manifests 的 vfy_... id（可省 .json）")

    p = _vfy_leaf("show", "只读零写：show MANIFEST [--root ROOT] → 与 verify 同一套核验 + 逐项 human 摘要 → nf-verify-only-show/1 {manifest_path,root,overall,verify(=nf-verify-only-result/1),show_digest}；篡改/不安全→NF-VFY-003 exit3、缺/改/多→NF-VFY-004 exit1，JSON 信封带完整报告；通过 exit0", verify_only_cmd.cmd_show)
    p.add_argument("manifest", metavar="MANIFEST", help="清单文件路径或 root/verify-only/manifests 下的 vfy_ id")

    p = _vfy_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/verify-only/manifests/*.json 逐份只读校验 → nf-verify-only-list/1 {root,manifests[{manifest_path,id,digest,overall,valid,counts}],counts{manifests,valid,invalid},list_digest}；坏/被改清单标 INVALID 不静默、不自动修复；缺失/空 root→空清单 counts 0 exit0 且不建目录", verify_only_cmd.cmd_list)

    p = _vfy_leaf("manifest-generate", "写（须 --confirm；只写单个派生清单文件）：manifest-generate [--root ROOT] [--scope DIR] [--exclude REL]... [--out FILE] [--confirm] → 读当前根 scope（缺省 .）内普通文件（不跟随/拒绝符号链接；跳过 --exclude 与自动排除的 verify-only store 及 scope 内 --out 目标；不执行/不解压/不重建）逐个只读流式 sha256+bytes → 生成并封签 nf-verify-only-manifest/1 {schema,id:vfy_<16hex>,tool{name,version},files[{path,sha256,bytes}],scope?,exclude?,manifest_digest}（files 按 path 升序；canonical JSON+LF 原子写）→ 缺省写 root/verify-only/manifests/<id>.json（或 --out FILE，相对 cwd）→ --json 的 result 即该 closed 清单本身（可直接 verify/show）；缺 --confirm/坏 scope/坏 exclude/符号链接→NF-VFY-001 零写；根不存在→NF-VFY-002", verify_only_manifest_cmd.cmd_manifest_generate)
    p.add_argument("--scope", default=None, metavar="DIR", help="可选：根相对 POSIX 目录（缺省 . 整根）")
    p.add_argument("--exclude", action="append", default=None, metavar="REL", help="可重复：忽略的根相对路径/前缀")
    p.add_argument("--out", default=None, metavar="FILE", help="可选：清单输出文件（缺省 root/verify-only/manifests/<id>.json）")
    p.add_argument("--confirm", action="store_true", help="显式确认写清单文件（缺→NF-VFY-001 零写）")

    p = _vfy_leaf("manifest-import", "写（须 --confirm；只写静态清单 store）：manifest-import <MANIFEST.json|-> [--root ROOT] [--confirm] → 严格读已封签的 nf-verify-only-manifest/1（禁 BOM/重复键/浮点；closed schema；manifest_digest/id 复算；重复 path/不安全 path/scope 外声明/exclude 非法→NF-VFY-003 零写；文件不存在或过大→NF-VFY-002/001）→ canonical JSON+LF 原子写 root/verify-only/manifests/<id>.json（不验证当前根现物，导入后由 verify 逐项只读比对）→ --json 的 result 即该 closed 清单本身；缺 --confirm→NF-VFY-001 零写", verify_only_manifest_cmd.cmd_manifest_import)
    p.add_argument("file", metavar="MANIFEST.json", help="nf-verify-only-manifest/1 文件路径；- 表示 stdin")
    p.add_argument("--confirm", action="store_true", help="显式确认写清单文件（缺→NF-VFY-001 零写）")

    # ---------------------------------------------------------------- repro-failure (V7-45)
    rfr = sub.add_parser("repro-failure", help="V7-45 复现失败归因（repro-failure）nf-repro-failure-report/1：读预期快照 nf-repro-expectation/1（预期 Build Receipt 的 inputs/recipe lock/outputs + 环境指纹）与实际重建记录 nf-repro-actual/1（actual inputs/recipe lock/environment/outputs，可选 repeat_builds），逐维 checks{inputs,recipe_lock,environment,outputs,repeat_builds} 比较 sha256/bytes/fingerprint/fields 并归类 input_changed>recipe_lock_changed>environment_different>nondeterministic，证据不足→unknown 不猜判；每类 basis 带具体 diff path/旧值/新值 + evidence_refs(JSON Pointer) + 对应 actions；环境不同不称内容损坏；只读零写，tamper/stale fail-closed；classify|show|verify|list；纯 Python，未接 MCP/Studio", description="V7-45 复现失败归因：classify|show|verify|list；逐维证据、优先级分类、contributors、basis/evidence_refs/actions、只读零写；纯 Python")
    _add_json_flag(rfr)
    rfr.add_argument("--root", default=argparse.SUPPRESS, help="归因根（含 repro-failure/{expected,actual,reports}/；缺省由 <root>/repro-failure/... 布局推断，否则 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio；缺根不创建）")
    rfrsub = rfr.add_subparsers(dest="repro_failure_cmd", required=True, parser_class=NfParser)

    def _rfr_leaf(name: str, help_text: str, func):
        pp = rfrsub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _rfr_leaf("classify", "只读零写：classify EXPECTED ACTUAL [--root ROOT] → 加载 nf-repro-expectation/1 与 nf-repro-actual/1（严格 JSON+closed schema+expectation_digest/actual_digest+id 复算+重复路径校验），逐维比较 inputs(sha256/bytes)/recipe_lock(id,version,digest,sha256,bytes)/environment(fingerprint,fields)/outputs(sha256/bytes)+repeat_builds → nf-repro-failure-report/1 {id,state:reproduced|attributed|unknown,expected,actual,checks,classification,primary,contributors,basis,evidence_refs,actions,summary,report_digest}；优先级 input_changed>recipe_lock_changed>environment_different>nondeterministic；证据不足（unobserved）→unknown；exit0 始终给报告（归因不是报错）；expected/actual 被改→NF-RFR-003 exit3、坏 JSON/schema→NF-RFR-002 exit2、缺失→002/001", repro_failure_cmd.cmd_classify)
    p.add_argument("expected", metavar="EXPECTED", help="nf-repro-expectation/1 文件路径，或 --root 下 repro-failure/expected 的 rfe_... id（可省 .json）")
    p.add_argument("actual", metavar="ACTUAL", help="nf-repro-actual/1 文件路径，或 --root 下 repro-failure/actual 的 rfa_... id（可省 .json）")

    p = _rfr_leaf("verify", "只读零写：verify REPORT [--root ROOT] [--expected FILE] [--actual FILE] → 严格解析+closed schema+report_digest/id 复算+按报告内嵌 expected/actual 复算 checks/classification/primary/contributors/basis/evidence_refs/actions/summary/state 是否与存储一致（篡改→NF-RFR-003 exit3）；evidence_refs 必须指向报告内真实 diff；可选 --expected/--actual 重读证据文件与报告 observation_digest 比较，变了→stale NF-RFR-004 exit1；通过 exit0 → nf-repro-failure-verify/1 {report_path,id,verified,report_digest,computed_report_digest,classification,recomputed_classification,checks,issues[{code,kind,message,path?}],verify_digest}", repro_failure_cmd.cmd_verify)
    p.add_argument("report", metavar="REPORT", help="nf-repro-failure-report/1 报告文件路径，或 --root 下 repro-failure/reports 的 rfr_... id（可省 .json）")
    p.add_argument("--expected", default=None, metavar="FILE", help="可选：重读当前预期快照，与报告记录摘要比较；不同→stale NF-RFR-004")
    p.add_argument("--actual", default=None, metavar="FILE", help="可选：重读当前实际重建记录，与报告记录摘要比较；不同→stale NF-RFR-004")

    p = _rfr_leaf("show", "只读零写：show REPORT [--root ROOT] [--expected FILE] [--actual FILE] → 与 verify 同一套校验 + 报告 human 可读（分类/摘要/每维 diff basis/贡献者/动作/报告摘要）→ nf-repro-failure-show/1 {report_path,verified,id,report,verify,human,show_digest}；篡改→NF-RFR-003 exit3、stale→NF-RFR-004 exit1，--json 信封带完整 show 结果；通过 exit0", repro_failure_cmd.cmd_show)
    p.add_argument("report", metavar="REPORT", help="报告文件路径，或 --root 下 repro-failure/reports 的 rfr_ id")
    p.add_argument("--expected", default=None, metavar="FILE", help="可选：重读当前预期快照检查 stale")
    p.add_argument("--actual", default=None, metavar="FILE", help="可选：重读当前实际重建记录检查 stale")

    p = _rfr_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/repro-failure/reports/*.json 逐份校验 → nf-repro-failure-list/1 {root,reports[{report_path,id,valid,state,classification,receipt_id,report_digest,issue_codes}],counts{reports,valid,invalid},list_digest}；坏/被改报告标 valid=false 不静默、不自动修复；空/缺失 root→空清单 counts 0 exit0 且不建目录", repro_failure_cmd.cmd_list)

    # ---------------------------------------------------------------- change-set (V7-46)
    chs = sub.add_parser("change-set", help="V7-46 变更集（Change Set）nf-change-set/1：两版真实快照 nf-change-set-source/1 逐 JSON Pointer 差异（added/removed/changed 精确 path+old/new+summary）→ create 持久化待审 pending → 具名审阅人逐条 review 显式 accept/reject（记录 reviewed_by/reviewed_at/reason）→ accepted 必带 why/impact/category（feat|fix|docs|refactor|perf|test|chore|build|ci|style|revert），rejected 保留审阅但排除于变更说明 → export 仅列 accepted 的 JSON/Markdown（按 category 分组）→ search 仅在 accepted 中按 term/path/category/kind 过滤 → link-release 显式 --confirm --by --version --release-id 记录关联并封存 → verify/show/list 重算 set_digest/id/counts/change id/summary 与两版 diff、审阅/发布审计、重读源快照字节+version；tamper→NF-CHS-003 exit3、stale→NF-CHS-004 exit1、未决定/缺必填→NF-CHS-005 exit1；纯 Python，未接 MCP/Studio", description="V7-46 变更集：diff|create|update|review|show|list|search|export|link-release|verify；accepted-only 变更说明；tamper/stale；纯 Python")
    _add_json_flag(chs)
    chs.add_argument("--root", default=argparse.SUPPRESS, help="变更集根（含 change-set/{sources,sets}/；缺省由 <root>/change-set/sets 布局推断，否则 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio；缺根不创建）")
    chssub = chs.add_subparsers(dest="change_set_cmd", required=True, parser_class=NfParser)

    def _chs_leaf(name: str, help_text: str, func):
        pp = chssub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _chs_leaf("diff", "只读零写：diff OLD NEW [--root ROOT] → 读两份 nf-change-set-source/1（version+content）逐 JSON Pointer 比较（对象按键排序、数组按索引、严格值比较区分 bool/int/null）→ nf-change-set-diff/1 {schema,from{version,digest,path},to,changes[{id:chg_*,path,kind:added|removed|changed,old,new,summary}],counts{added,removed,changed,total},diff_digest}；新增→old=null，移除→new=null，修改→old!=new；change id=chg_+digest(path/kind/old/new)[:16]；不改写任何文件", change_set_cmd.cmd_diff)
    p.add_argument("old", metavar="OLD", help="旧版快照 nf-change-set-source/1：文件路径或 --root 下 change-set/sources 的文件名")
    p.add_argument("new", metavar="NEW", help="新版快照 nf-change-set-source/1：文件路径或 --root 下 change-set/sources 的文件名")

    p = _chs_leaf("create", "写：create OLD NEW [--root ROOT] [--title TEXT] [--by NAME] [--at ISO8601] → 差异全部进入 pending（待审 proposals），changes=[]；写 <root>/change-set/sets/<chs_id>.json（nf-change-set/1 canonical JSON+LF）→ nf-change-set-write-result/1 {action:created,changed,set_path,id,set_digest,set,result_digest}；id=chs_+digest(from/to/by/at)[:16]；两版无差异→NF-CHS-005；同 id 同内容幂等（changed=false），同 id 不同内容拒绝覆盖；源快照字节不变", change_set_cmd.cmd_create)
    p.add_argument("old", metavar="OLD", help="旧版快照路径或 --root 下 change-set/sources 的文件名")
    p.add_argument("new", metavar="NEW", help="新版快照路径或 --root 下 change-set/sources 的文件名")
    p.add_argument("--title", default=None, metavar="TEXT", help="可选：变更集标题（缺省 'from → to 变更集'）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：创建人 by（缺省 nf-change-set 生成器）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：创建时间（确定性测试用；缺省当前 UTC）")

    p = _chs_leaf("update", "写：update SET [--root ROOT] [--title TEXT] [--by NAME] [--at ISO8601] → 先校验集合完整+源快照 current（tamper→003、stale→004 零写）→ 重读两版源快照重算 diff 并核对 changes+pending 逐条一致（不一致→003）→ 允许改 --title 并追加 history updated 审计；无变化 changed=false 零写；已关联发布封存→005", change_set_cmd.cmd_update)
    p.add_argument("set", metavar="SET", help="变更集文件路径，或 --root 下 change-set/sets 的 chs_ id（可省 .json）")
    p.add_argument("--title", default=None, metavar="TEXT", help="可选：新标题（1..120 字符）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：更新人（缺省 nf-change-set）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：更新时间")

    p = _chs_leaf("review", "写（须具名人类 --by）：review SET --id chg_* (--accept|--reject) --by human:NAME [--at ISO8601] [--why TEXT --impact TEXT --category feat|fix|docs|refactor|perf|test|chore|build|ci|style|revert] [--reason TEXT] → 只处理 pending 中该条；accept 必须 --why/--impact/--category 齐全（缺→NF-CHS-005 零写），reject 可只给 --reason；记录 decision/reviewed_by/reviewed_at/reason 并追加 history reviewed；已审阅/已关联发布/不存在→005 零写；写回同一 set 文件并返回 write-result", change_set_cmd.cmd_review)
    p.add_argument("set", metavar="SET", help="变更集文件路径或 chs_ id")
    p.add_argument("--id", required=True, metavar="CHG", help="待审条目 chg_... id（待审 pending 中的一条）")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--accept", action="store_true", help="接受该条：必须同时给 --why --impact --category；进入 accepted 列表与变更说明")
    g.add_argument("--reject", action="store_true", help="拒绝该条：保留审阅记录（--reason 可选），不进入 accepted 列表/导出/变更说明/检索")
    p.add_argument("--by", required=True, metavar="NAME", help="必须：具名审阅人（human:<name>；占位名/非人类→NF-CHS-001）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：审阅时间（缺省当前 UTC）")
    p.add_argument("--why", default=None, metavar="TEXT", help="接受必填：为什么改（1..1000 字符）")
    p.add_argument("--impact", default=None, metavar="TEXT", help="接受必填：影响面（1..1000 字符）")
    p.add_argument("--category", default=None, choices=list(["feat", "fix", "docs", "refactor", "perf", "test", "chore", "build", "ci", "style", "revert"]), help="接受必填：Conventional 类别 feat/fix/docs/refactor/perf/test/chore/build/ci/style/revert")
    p.add_argument("--reason", default=None, metavar="TEXT", help="可选：审阅理由/拒绝原因（1..1000 字符，写入记录）")

    p = _chs_leaf("show", "只读 fail-closed：show SET [--root ROOT] → 与 verify 同一套完整性/新鲜度校验 + 可读视图 → nf-change-set-show/1 {set_path,id,state:current|stale|invalid,verified,set,accepted,rejected,pending,accepted_count,rejected_count,pending_count,release,issues,human,show_digest}；accepted 含 why/impact/category/reviewed_by/reviewed_at，rejected 保留审阅但标明不进变更说明；human 含 accepted/rejected/pending/history；tamper→NF-CHS-003 exit3、stale→NF-CHS-004 exit1、通过 exit0，--json 信封带完整结果；零写", change_set_cmd.cmd_show)
    p.add_argument("set", metavar="SET", help="变更集文件路径或 chs_ id")

    p = _chs_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/change-set/sets/*.json 逐份校验 → nf-change-set-list/1 {sets[{set_path,id,title,valid,state,set_digest,accepted_count,rejected_count,pending_count,released,issue_codes}],counts{sets,valid,invalid,stale},list_digest}；坏/被篡改标 invalid、源变标 stale 不静默；空/缺失 root→空清单 counts 0 exit0 且不建目录", change_set_cmd.cmd_list)

    p = _chs_leaf("search", "只读零写：search SET [--term TEXT] [--path TEXT] [--category CAT] [--kind added|removed|changed] [--root ROOT] → 只在 accepted 中过滤（rejected/pending 永不返回）；term 大小写不敏感匹配 path/summary/why/impact/category/old/new 文本；path 为 path 子串；多个过滤 AND → nf-change-set-search/1 {set_id,set_digest,query,total_accepted,count,matches[{id,path,kind,category,summary,why,impact,reviewed_by,reviewed_at}],search_digest}；tamper→003、stale→004、非法 category/kind→001", change_set_cmd.cmd_search)
    p.add_argument("set", metavar="SET", help="变更集文件路径或 chs_ id")
    p.add_argument("--term", default=None, metavar="TEXT", help="可选：文本关键词（匹配 accepted 的 path/summary/why/impact/category/old/new）")
    p.add_argument("--path", default=None, metavar="TEXT", help="可选：path 子串（如 /features 或 features/search）")
    p.add_argument("--category", default=None, choices=list(["feat", "fix", "docs", "refactor", "perf", "test", "chore", "build", "ci", "style", "revert"]), help="可选：Conventional 类别")
    p.add_argument("--kind", default=None, choices=["added", "removed", "changed"], help="可选：差异类型")

    p = _chs_leaf("export", "写（仅 --out 时写该文件）：export SET --format json|md [--out FILE] [--root ROOT] → 集合须 current 且 pending=0 且有 accepted（否则 005/004/003）；只列 accepted（rejected/pending 不出现）→ 按 category 固定顺序 feat→fix→docs→refactor→perf→test→chore→build→ci→style→revert 分组的变更说明（JSON 文档或 Markdown：改了什么/为什么/影响/审阅）；nf-change-set-export/1 {format,set_id,set_digest,title,from,to,accepted_count,entry_count,categories,content,content_digest,export_digest}；--out json 写 canonical export 文档+LF，--out md 写 Markdown+尾注 digest+LF；无 --out 零写仅返回结果；可 verify --export FILE", change_set_cmd.cmd_export)
    p.add_argument("set", metavar="SET", help="变更集文件路径或 chs_ id")
    p.add_argument("--format", required=True, choices=["json", "md"], help="导出格式：json（canonical 导出文档）或 md（按 category 分组的变更说明）")
    p.add_argument("--out", default=None, metavar="FILE", help="可选：写入文件（.json / .md，UTF-8 无 BOM + LF）；缺省只读不写")

    p = _chs_leaf("link-release", "写（须显式 --confirm + 具名 --by + --version + --release-id）：link-release SET --version V --release-id ID --by human:NAME --confirm [--at ISO8601] [--root ROOT] → 集合须 current、pending=0、accepted>=1 且 accepted 全带 why/impact/category；在 nf-change-set/1 记录 release{version,release_id,linked_by,linked_at} 并追加 history linked 审计、重算 set_digest；已关联同发布同人幂等（changed=false），不同发布/改绑/封存后 review/update→005；未确认/有 pending/空 accepted→005 零写；源快照不变；返回 write-result", change_set_cmd.cmd_link_release)
    p.add_argument("set", metavar="SET", help="变更集文件路径或 chs_ id")
    p.add_argument("--version", required=True, metavar="VERSION", help="必须：关联的发布版本（如 v1.2.0）")
    p.add_argument("--release-id", required=True, metavar="ID", help="必须：发布记录 id（如 rel-xingqiao-1.2.0）")
    p.add_argument("--by", required=True, metavar="NAME", help="必须：具名关联人（human:<name>）")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：确认把已审阅变更集关联到该发布记录")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：关联时间（缺省当前 UTC）")

    p = _chs_leaf("verify", "只读 fail-closed（零写）：verify [SET] [--export FILE] [--root ROOT] → 省略 SET 扫描 root/change-set/sets/*.json；独立重算 set_digest/id/counts/逐条 change id/summary/kind 派生，重读 from/to 源快照原始字节 sha256 与 version、重算两版 diff 与 changes+pending 逐条比对，审阅/发布审计（history created/reviewed/linked）与封存策略，导出物（--export）重算 export_digest/content 与 accepted-only 一致 → nf-change-set-verify/1 {scope:set|root|export,verified,state:current|stale|invalid,counts{items,current,invalid,stale},items[{kind,path,id,valid,state,set_digest,format?,export_digest?,issues[{code,kind,message,path?}]}],verify_digest}；tamper/坏 JSON/schema→NF-CHS-003/002，stale→NF-CHS-004 exit1；全部通过 exit0", change_set_cmd.cmd_verify)
    p.add_argument("set", nargs="?", default=None, metavar="SET", help="可选：变更集文件路径或 chs_ id；省略=核验 --root 下全部集合")
    p.add_argument("--export", default=None, metavar="FILE", help="可选：核验 export --out 产出的 JSON/Markdown 导出物（须能按其中 set id 找到 --root 下集合）")

    # ---------------------------------------------------------------- release-note (V7-47)
    rln = sub.add_parser("release-note", help="V7-47 发布说明自动草稿（Release Note Draft）nf-release-note/1：读取 V7-46 change set 仅 accepted changes 按 category 自动起草 sections/items（带 change_ids + evidence_refs 指回 accepted change 的 path/kind/summary/why/impact/digest）→ 具名人类 edit 标题/条目文字/小节标题或追加绑定 accepted change 的条目，保留 original 初版与 history diff → finalize 显式 --confirm + human:<name> --by + 非空 --reason，写 final_digest 与 receipt 并封存禁改 → export Markdown → verify 重算 note/final/receipt/证据/历史回放，change set 变或源快照变 stale、任何篡改 fail-closed；纯 Python，未接 MCP/Studio", description="V7-47 发布说明自动草稿：draft|show|list|edit|finalize|export|verify；accepted-only；人改保留初版+history；证据引用/定稿回执/stale/tamper；纯 Python")
    _add_json_flag(rln)
    rln.add_argument("--root", default=argparse.SUPPRESS, help="根（含 change-set/{sources,sets}/ 与 release-note/{notes,receipts}/；缺省由路径布局推断，否则 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio；缺根不创建）")
    rlnsub = rln.add_subparsers(dest="release_note_cmd", required=True, parser_class=NfParser)

    def _rln_leaf(name: str, help_text: str, func):
        pp = rlnsub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _rln_leaf("draft", "写：draft CHANGE_SET [--title TEXT] [--version V] [--by NAME] [--at ISO8601] [--root ROOT] → 读取 V7-46 真实 change set（必须 current 且 pending=0、accepted>=1，否则 NF-RLN-005/004/003 零写）→ 仅 accepted changes 按 category 固定顺序 feat→fix→docs→refactor→perf→test→chore→build→ci→style→revert 分 sections（heading Added/Fixed/Docs/...）；每条 item text=summary+why+impact，带 change_ids[chg_] / source_text / edited=false / evidence_refs[{change_id,path,kind,summary,why,impact,digest=digest(accepted entry)}]；保留 original 初版；写 <root>/release-note/notes/<rnd_id>.json（canonical JSON+LF）→ nf-release-note-write-result/1；同参幂等 changed=false、同 id 不同内容拒绝覆盖；rejected/pending 永不进入", release_note_cmd.cmd_draft)
    p.add_argument("set", metavar="CHANGE_SET", help="V7-46 变更集文件路径，或 --root 下 change-set/sets 的 chs_ id（可省 .json）")
    p.add_argument("--title", default=None, metavar="TEXT", help="可选：发布说明标题（1..120 字符；缺省 from → to 发布说明）")
    p.add_argument("--version", default=None, metavar="VERSION", help="可选：发布版本（如 v1.2.0，1..80 字符，写入 version）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：起草人（缺省 nf-release-note 生成器；给则须非占位名）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：起草时间（确定性测试用；缺省当前 UTC）")

    p = _rln_leaf("show", "只读 fail-closed：show NOTE [--root ROOT] → 与 verify 同一套校验 + 可读视图 → nf-release-note-show/1 {note_path,id,state:current|stale|invalid,verified,note,issues,human,show_digest}；human 含标题/状态/sections/items/证据/history/final；tamper→NF-RLN-003 exit3、坏 JSON→002、stale→004 exit1，--json 信封带完整结果；零写", release_note_cmd.cmd_show)
    p.add_argument("note", metavar="NOTE", help="发布说明文件路径，或 --root 下 release-note/notes 的 rnd_ id（可省 .json）")

    p = _rln_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/release-note/notes/*.json 逐份校验 → nf-release-note-list/1 {notes[{note_path,id,title,status,valid,state,note_digest,change_set_id,issue_codes}],counts{notes,current,invalid,stale},list_digest}；坏/被改标 invalid、change set 变标 stale 不静默；空/缺失 root→空清单 exit0 不建目录", release_note_cmd.cmd_list)

    p = _rln_leaf("edit", "写（须具名人类 --by）：edit NOTE [--title TEXT] [--item ITEM_ID --text TEXT] [--section SEC_ID --heading TEXT] [--add-change-id chg_* --add-text TEXT] [--reason TEXT] [--at ISO8601] [--root ROOT] → 先校验/新鲜度（tamper→003、stale→004 零写）；已 final 封存→005；改标题/小节标题/条目文字时保留 source_text、把 edited 置为 text!=source_text，追加 history edit{by,at,reason,diff:[{op,before,after,...}]}（原文字/标题/heading 的 before 全留档）；--add-change-id 只接受当前 change set 中 accepted 的 change_id（unknown/rejected/pending→NF-RLN-005 零写），新增 item 仍由 accepted entry 派生 source_text/evidence_refs/item id；original 初版永不改；写回同文件并重算 note_digest", release_note_cmd.cmd_edit)
    p.add_argument("note", metavar="NOTE", help="发布说明文件路径或 rnd_ id")
    p.add_argument("--title", default=None, metavar="TEXT", help="改发布说明标题（1..120 字符）")
    p.add_argument("--item", default=None, metavar="ITEM_ID", help="要改文字的条目 rni_ id（须与 --text 成对）")
    p.add_argument("--text", default=None, metavar="TEXT", help="条目新文字（1..4000 字符；须与 --item 成对）")
    p.add_argument("--section", default=None, metavar="SEC_ID", help="要改小节标题的 sec_ id（须与 --heading 成对）")
    p.add_argument("--heading", default=None, metavar="TEXT", help="小节新标题（1..80 字符；须与 --section 成对）")
    p.add_argument("--add-change-id", default=None, metavar="CHG", help="追加条目绑定的 accepted change_id（unknown/rejected/pending 拒绝；须与 --add-text 成对）")
    p.add_argument("--add-text", default=None, metavar="TEXT", help="追加条目的文字（1..4000 字符）")
    p.add_argument("--by", required=True, metavar="NAME", help="必须：具名人类编辑者（human:<name>；占位名/非人类→NF-RLN-001）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="可选：编辑理由（1..500 字符，缺省 人工编辑，写入 history）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：编辑时间（缺省当前 UTC）")

    p = _rln_leaf("finalize", "写（须显式 --confirm + 具名人类 --by + 非空 --reason）：finalize NOTE --by human:NAME --reason TEXT --confirm [--at ISO8601] [--root ROOT] → 先校验/新鲜度（tamper→003、stale→004 零写）；缺 confirm/空 reason/已 final→NF-RLN-005，占位 by→001；status=draft→final，写 final{by,at,reason,final_digest=digest(title,version?,sections)}、追加 history finalize、重算 note_digest 并封存（之后 edit/finalize→005）；写 <root>/release-note/receipts/<rnd_id>.json（nf-release-note-receipt/1，含 note_id/change_set/status=final/by/at/reason/final_digest/note_digest/receipt_digest，canonical JSON+LF）→ 返回 write-result（含 note 与 receipt）", release_note_cmd.cmd_finalize)
    p.add_argument("note", metavar="NOTE", help="发布说明文件路径或 rnd_ id")
    p.add_argument("--by", required=True, metavar="NAME", help="必须：具名人类定稿人（human:<name>）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="必须：非空定稿理由（1..500 字符）")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：确认定稿并封存（之后禁改）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：定稿时间（缺省当前 UTC）")

    p = _rln_leaf("export", "写（仅 --out 时写该文件）：export NOTE [--format md] [--out FILE] [--root ROOT] → NOTE 须 current（tamper→003、stale→004 零写）→ nf-release-note-export/1 {format:md,note_id,note_digest,status,title,content,content_digest,export_digest}；content 为可读 Markdown（标题/状态/版本/变更集/各 section heading 与 item 文字/每条证据 change_id+path+kind+summary+digest；草稿/定稿均标状态）；--out 写 content+尾注 <!-- nf-release-note-export: digest=<export_digest> note=<rnd> note_digest=<note_digest> --> +LF；无 --out 零写仅返回并可 verify --export FILE", release_note_cmd.cmd_export)
    p.add_argument("note", metavar="NOTE", help="发布说明文件路径或 rnd_ id")
    p.add_argument("--format", default="md", choices=["md"], help="导出格式（仅 md）")
    p.add_argument("--out", default=None, metavar="FILE", help="可选：写入 Markdown 文件（UTF-8 无 BOM + LF）")

    p = _rln_leaf("verify", "只读 fail-closed（零写）：verify [NOTE] [--export FILE] [--root ROOT] → 省略 NOTE 扫描 root/release-note/notes/*.json；独立重算 note_digest/id，按绑定 change_set{id,digest} 重读 V7-46 change set（源快照 stale→stale；set_digest 变→stale；篡改→invalid）；核对 original==自动初稿、每条 item 只引当前 accepted change 且 evidence_refs(path/kind/summary/why/impact/digest) 能解析回该条、source_text/edited/item id 复算、accepted 全覆盖；从 original 逐条重放 history.diff 必须等于当前 title/sections；final 状态必须 final_digest 复算 + finalize history 一致 + receipt 存在且 receipt_digest/字段一致；--export 校验 Markdown 尾注/正文/note_digest（导出后 NOTE 变→stale）→ nf-release-note-verify/1 {scope:note|root|export,verified,state:current|stale|invalid,counts,items[{kind,path,id,valid,state,status,note_digest,export_digest,issues[{code,kind,message,path?}]}],verify_digest}；tamper→NF-RLN-003 exit3、坏 JSON/缺文件→002、stale→004 exit1；全部 current exit0", release_note_cmd.cmd_verify)
    p.add_argument("note", nargs="?", default=None, metavar="NOTE", help="可选：发布说明文件路径或 rnd_ id；省略=核验 --root 下全部发布说明")
    p.add_argument("--export", default=None, metavar="FILE", help="可选：核验 export --out 产出的 Markdown 导出物（按尾注 note id 找到 --root 下发布说明）")

    # ---------------------------------------------------------------- compare-version (V7-48)
    cpv = sub.add_parser("compare-version", help="V7-48 任意两版比较（Compare any two named versions）nf-compare-report/1：在 compare-versions/catalog.json 登记的命名版本中任取 A/B（不要求相邻）→ 四维比较 text 行级 diff、structure JSON Pointer diff、references targets、manifest files sha256/bytes；每行 path/pointer/old/new + 两侧 source_ref{side,path,pointer,digest,value_digest}；默认 --only-changes 只列变化项（counts 仍按全量）；缺维度如实 available=false；save 落 compare-reports/<cmp_id>.json → list/show/verify/jump；源变 stale、篡改 invalid；纯 Python，未接 MCP/Studio", description="V7-48 任意两版比较：versions|diff|save|jump|list|show|verify；四维 diff/only-changes/两侧 source_ref 可跳回/stale/tamper；纯 Python")
    _add_json_flag(cpv)
    cpv.add_argument("--root", default=argparse.SUPPRESS, help="根（含 compare-versions/catalog.json 与命名版本目录、compare-reports/；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio；缺根不创建）")
    cpvsub = cpv.add_subparsers(dest="compare_version_cmd", required=True, parser_class=NfParser)

    def _cpv_leaf(name: str, help_text: str, func):
        pp = cpvsub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _cpv_leaf("versions", "只读零写：versions [--root ROOT] → 读 compare-versions/catalog.json 并逐个计算命名版本快照 → nf-compare-versions/1 {versions[{schema:nf-version-ref/1,name,version,kind,path,digest,dimensions,sources{dim{path,sha256,bytes}}}],counts{versions},versions_digest}；catalog/版本目录缺失或源不合格→NF-CPV-002；零写", compare_version_cmd.cmd_versions)

    p = _cpv_leaf("diff", "只读零写（--save 时才写 store）：diff A B [--only-changes] [--all-rows] [--save] [--by NAME] [--at ISO8601] [--root ROOT] → A/B 为 catalog 中命名版本 name（任意两版，不要求相邻）→ nf-compare-report/1：dimensions{text?,structure?,references?,manifest?} 各维 available/changed/counts{added,removed,changed,equal,compared,total_changes}/rows[{dimension,op:added|removed|changed|equal,path,pointer,old,new,old_line?,new_line?,a_ref?,b_ref?}]；source_ref={side,path,pointer,digest(sha256 源文件),value_digest(digest 原值)} 可 jump 回原值；默认 --only-changes 只列变化项（equal 省略、counts 仍按全量），--all-rows 完整视图；缺维度 available=false + reason=missing_in_a|missing_in_b|missing_in_both 不伪造；summary{changed,total_changes,available_dimensions,unavailable_dimensions,changed_dimensions,changes_by_dimension}；id=cmp_+digest(a,b,view,by,created_at)[:16]；report_digest=digest(去 report_digest)；--save 同 save 落盘返回 nf-compare-write-result/1", compare_version_cmd.cmd_diff)
    p.add_argument("a", metavar="A", help="命名版本 A 的 name（catalog 登记，如 xingqiao-1.0）")
    p.add_argument("b", metavar="B", help="命名版本 B 的 name（catalog 登记，如 xingqiao-2.0；可与 A 不相邻）")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--only-changes", action="store_true", help="只列变化项（默认即是；equal 行省略，counts 仍按全量统计）")
    g.add_argument("--all-rows", action="store_true", help="完整视图：同时列出 equal 行（view.only_changes=false）")
    p.add_argument("--save", action="store_true", help="写：把报告保存到 <root>/compare-reports/<cmp_id>.json（canonical JSON+LF）并返回 nf-compare-write-result/1")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：报告 by（缺省 nf-compare-version；给则须 1..80 字符非占位名）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：created_at（确定性测试用；缺省当前 UTC）")

    p = _cpv_leaf("save", "写：save A B [--only-changes|--all-rows] [--by NAME] [--at ISO8601] [--root ROOT] → 重新从当前源比较并写 <root>/compare-reports/<cmp_id>.json（canonical JSON + LF，UTF-8 无 BOM）→ nf-compare-write-result/1 {schema,action:saved,changed,report_path,id,report_digest,report,result_digest}；同 id 同内容幂等 changed=false 零写，同 id 不同内容拒绝覆盖→NF-CPV-005；id/摘要确定；源目录只读", compare_version_cmd.cmd_save)
    p.add_argument("a", metavar="A", help="命名版本 A 的 name")
    p.add_argument("b", metavar="B", help="命名版本 B 的 name")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--only-changes", action="store_true", help="只列变化项（默认）")
    g.add_argument("--all-rows", action="store_true", help="保存完整视图（含 equal 行）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：报告 by（缺省 nf-compare-version）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：created_at（确定性测试用）")

    p = _cpv_leaf("jump", "只读 fail-closed（零写）：jump REPORT ROW --side a|b [--root ROOT] → REPORT 为 compare-reports 的 cmp_ id 或文件路径；ROW 为报告按维度 text→structure→references→manifest 展平后 0-based 行号；先校验 report_digest/id/重算（invalid→NF-CPV-003），再按该行 a_ref/b_ref 的 source_ref{path,pointer,digest,value_digest} 重读当前源文件核对 sha256、解析 pointer（text 为 /lines/N 1-based 行；structure 为 JSON Pointer；references 为 /references/i/target；manifest 为 /files/i 返回整条 entry）→ 值摘要须等于 value_digest 且等于该行 old/new；源文件已变/缺失→NF-CPV-004 stale 不返回旧值；该侧无源值（added 只有 b / removed 只有 a）→NF-CPV-005 → nf-compare-jump/1 {report_id,report_digest,row_index,dimension,op,path,pointer,side,ref,value,value_digest,verified:true,state:current,human,jump_digest}", compare_version_cmd.cmd_jump)
    p.add_argument("report", metavar="REPORT", help="比较报告文件路径，或 --root 下 compare-reports 的 cmp_ id（可省 .json）")
    p.add_argument("row", type=int, metavar="ROW", help="0-based 行号：报告维度按 text→structure→references→manifest 展平后的行索引")
    p.add_argument("--side", required=True, choices=["a", "b"], help="跳转侧：a 取该行 old / b 取该行 new")

    p = _cpv_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/compare-reports/*.json 逐份校验（同 verify）→ nf-compare-list/1 {reports[{report_path,id,a_name,b_name,created_at,only_changes,changed,total_changes,valid,state,report_digest,issue_codes}],counts{reports,current,invalid,stale},list_digest}；stale/invalid 如实标出不静默；空/缺失 root→空清单 exit0 不建目录", compare_version_cmd.cmd_list)

    p = _cpv_leaf("show", "只读 fail-closed：show REPORT [--root ROOT] → 与 verify 同一套校验 + 可读视图 → nf-compare-show/1 {report_path,id,state:current|stale|invalid,verified,report,issues,human,show_digest}；human 含 A/B 名称与摘要、每维 counts、每行 old/new 与两侧 source_ref；tamper→NF-CPV-003 exit3、坏 JSON→002、stale→004 exit1；零写", compare_version_cmd.cmd_show)
    p.add_argument("report", metavar="REPORT", help="比较报告文件路径，或 --root 下 compare-reports 的 cmp_ id（可省 .json）")

    p = _cpv_leaf("verify", "只读 fail-closed（零写）：verify [REPORT] [--root ROOT] → 省略 REPORT 扫描 root/compare-reports/*.json；独立重算 report_digest 与 id，校验 closed schema；重读当前 catalog 与 side a/b 命名版本源文件（缺失/不可解析/快照 digest 或元数据变→stale source_unavailable/source_changed/catalog_unavailable），源新鲜时由当前源重算整份报告逐字段对比（rows/old/new/counts/summary/view 被改→invalid report_recompute_mismatch）；→ nf-compare-verify/1 {scope:report|root,verified,state:current|stale|invalid,counts{items,current,invalid,stale},items[{kind:report,path,id,valid,state,report_digest,issues[{code,kind,message,path?}]}],verify_digest}；tamper→NF-CPV-003 exit3、坏 JSON/缺文件→002、stale→NF-CPV-004 exit1；全部 current exit0", compare_version_cmd.cmd_verify)
    p.add_argument("report", nargs="?", default=None, metavar="REPORT", help="可选：比较报告文件路径或 cmp_ id；省略=核验 --root 下全部报告")

    # ---------------------------------------------------------------- evidence-snapshot (V7-49)
    evs = sub.add_parser("evidence-snapshot", help="V7-49 证据快照（as-of）nf-evidence-snapshot/1：把 --root 内真实本地来源在显式 --as-of 时点冻结成快照（每条 source{path,role?}+captured{sha256,bytes,path} 原始字节副本存 evidence-snapshots/blobs/<id>/、清单存 evidence-snapshots/<id>.json canonical+LF、snapshot_digest 含 as_of、created_at/created_by）；源后改/删后 open 仍返回冻结旧内容（只读副本不读现源）；compare 逐项对比现源 same|changed(old/new sha256+bytes+可读 unified diff)|missing，可 --save 到 evidence-compares/<evc_id>.json；show|list|open|compare|verify；篡改快照/副本/digest/as_of/报告→invalid，报告绑定快照缺失或当前源漂移→stale；纯 Python，未接 MCP/Studio", description="V7-49 证据快照（as-of）nf-evidence-snapshot/1 + nf-evidence-compare-report/1：capture|show|list|open|compare|verify；把 --root 内真实本地来源在显式 --as-of 时点冻结成受控副本（sha256/bytes/as_of/snapshot_digest），源改/删后 open 仍返回旧内容；compare-current 逐项 same|changed+可读 diff|missing；tamper/stale；纯 Python，MCP/Studio 如实未做")
    _add_json_flag(evs)
    evs.add_argument("--root", default=argparse.SUPPRESS, help="根（含 evidence-sources/ 来源、evidence-snapshots/ 快照清单与 blobs/ 受控副本、evidence-compares/ 已存对比报告；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio；缺根不创建）")
    evssub = evs.add_subparsers(dest="evidence_snapshot_cmd", required=True, parser_class=NfParser)

    def _evs_leaf(name: str, help_text: str, func):
        pp = evssub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _evs_leaf("capture", "写一次（同内容幂等、不覆盖）：capture --source PATH [--source PATH ...] --as-of ISO [--by NAME] [--at ISO] [--item-id ID] [--role ROLE] [--root ROOT] → 读 --root 内真实本地来源当前字节，逐来源 items[{id,kind:file,source{path,role?},captured{sha256,bytes,path}}]，副本原样写 <root>/evidence-snapshots/blobs/<evs_id>/<item_id>.bin，快照写 <root>/evidence-snapshots/<evs_id>.json（nf-evidence-snapshot/1，canonical JSON+LF）→ nf-evidence-capture-result/1 {action:captured,changed,snapshot_path,id,snapshot_digest,as_of,snapshot,result_digest}；as_of 必填合法 ISO 日期/带时区时间并进入 id+snapshot_digest；id=evs_+digest({as_of,created_at,created_by,items 摘要})[:16]；snapshot_digest=digest(去 snapshot_digest)；同 id 同内容 changed=false 零写，同 id 不同内容/已有副本字节不同拒绝覆盖→NF-EVS-005；缺来源→002、非法输入→001", evidence_snapshot_cmd.cmd_capture)
    p.add_argument("--source", action="append", default=[], metavar="PATH", help="真实本地来源文件（--root 内相对路径或 root 内绝对路径；可重复多次；每个来源一个 item，缺省 id evi_01..；不接受符号链接/root 外路径/受控目录内路径）")
    p.add_argument("--as-of", default=None, metavar="ISO", help="必填：快照时点 as_of（合法 ISO 日期 YYYY-MM-DD 或带时区时间如 2026-12-19T08:00:00Z；进入 id/snapshot_digest；缺省/空/非法→NF-EVS-001）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：created_by（缺省 nf-evidence-snapshot；须 1..80 字符非占位名）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：created_at（缺省当前 UTC；须带时区 ISO8601）")
    p.add_argument("--item-id", default=None, metavar="ID", help="可选：仅单个 --source 时指定 item id（缺省 evi_01）")
    p.add_argument("--role", default=None, metavar="ROLE", help="可选：来源角色（写入每个 item.source.role）")

    p = _evs_leaf("show", "只读 fail-closed（零写）：show SNAPSHOT [--root ROOT] → 对证据快照做完整性校验（closed schema、canonical 字节、snapshot_digest、id、as_of、counts、受控副本 sha256/bytes/路径）并给可读视图 → nf-evidence-show/1 {snapshot_path,id,state:valid|invalid,verified,as_of?,snapshot?,issues[{code,kind,message,path?}],human,show_digest}；human 列 id/as_of/created_at/created_by/snapshot_digest/每条 source+captured；篡改/副本不符→NF-EVS-003 exit3（--json 信封带完整 show 结果），缺文件/坏 JSON→002；不读现源、不因源改删而失败", evidence_snapshot_cmd.cmd_show)
    p.add_argument("snapshot", metavar="SNAPSHOT", help="快照 evs_ id 或证据快照 JSON 文件路径（相对 root 或绝对）")

    p = _evs_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/evidence-snapshots/*.json 逐份完整性校验 → nf-evidence-list/1 {snapshots[{snapshot_path,id,state:valid|invalid,valid,as_of?,created_at?,created_by?,items,bytes,snapshot_digest?,issue_codes[]}],counts{snapshots,valid,invalid},list_digest}；invalid 如实标出不静默；空/缺失 root→空清单 exit0 不建目录", evidence_snapshot_cmd.cmd_list)

    p = _evs_leaf("open", "只读 fail-closed（零写、只读冻结副本不读现源）：open SNAPSHOT [ITEM] [--root ROOT] → 先校验快照完整性与副本 sha256/bytes，再返回冻结时原始内容 → nf-evidence-open/1 {snapshot_id,snapshot_digest,as_of,item,encoding:utf-8|binary,text?(utf-8 时),verified:true,sha256,bytes,open_digest}；源文件之后被改/删除不影响返回的旧 text/sha256/bytes；单 item 可省略 ITEM，多 item 必须给出 ITEM（缺省→001，未知→002）；篡改快照/副本→003", evidence_snapshot_cmd.cmd_open)
    p.add_argument("snapshot", metavar="SNAPSHOT", help="快照 evs_ id 或证据快照 JSON 文件路径")
    p.add_argument("item", nargs="?", default=None, metavar="ITEM", help="可选 item id（单 item 快照可省略；多 item 必给）")

    p = _evs_leaf("compare", "只读（--save 才写报告）：compare SNAPSHOT [--save] [--by NAME] [--at ISO8601] [--root ROOT] → 以快照冻结副本为旧值、当前源文件为新值逐项对比：status same（未改，new==old）/changed（old/new sha256+bytes 与可读 diff{kind:text,unified,added,removed} 或 binary）/missing（当前源缺失，仅 old）→ nf-evidence-compare-report/1 {snapshot_id,snapshot_digest,as_of,checked_at,by,items[{id,source_path,status,old{sha256,bytes},new?,diff?}],summary{items,same,changed,missing,drifted},id:evc_*,compare_digest}；--save 写 <root>/evidence-compares/<evc_id>.json（canonical JSON+LF；同 id 不同内容→005）；不修改快照/副本/当前源；快照篡改→003", evidence_snapshot_cmd.cmd_compare)
    p.add_argument("snapshot", metavar="SNAPSHOT", help="快照 evs_ id 或证据快照 JSON 文件路径")
    p.add_argument("--save", action="store_true", help="写：把对比报告保存到 <root>/evidence-compares/<evc_id>.json（canonical JSON+LF）；缺省零写")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：报告 by（缺省 nf-evidence-compare）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：checked_at（缺省当前 UTC）")

    p = _evs_leaf("verify", "只读 fail-closed（零写）：verify [TARGET] [--root ROOT] → TARGET 可为 evs_ 快照（校验 schema/canonical/digest/id/as_of/counts/副本 sha256+bytes）、evc_ 报告（再校验 digest/id/summary/old 绑定/重算：快照缺失→stale snapshot_missing、快照损坏→invalid snapshot_invalid、当前源漂移→stale source_changed/source_missing/source_appeared、当前源未变但报告被改→invalid report_recompute_mismatch）；省略 TARGET 扫描 root/evidence-snapshots/*.json 与 root/evidence-compares/*.json → nf-evidence-verify/1 {scope:snapshot|report|root,verified,state:valid|current|stale|invalid,counts{items,valid,current,stale,invalid},items[{kind,path,id,valid,state,digest?,issues[]}],verify_digest}；invalid→NF-EVS-003 exit3、stale→NF-EVS-004 exit1、通过 exit0；空/缺失 root→空清单 exit0 不建目录", evidence_snapshot_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：evs_ 快照 id、evc_ 报告 id 或文件路径；省略=核验 --root 下全部快照与对比报告")


    # ---------------------------------------------------------------- assembly-report (V7-50)
    asr = sub.add_parser("assembly-report", help="V7-50 装配说明报告 nf-assembly-report/1：可选附随交付的装配与检查说明，由真实记录自动生成（V7-43 生产证明/真实门报告/可选真实缺口台账）——输入 sha256+bytes、做法锁、步骤、仅实际 status=passed 的门（report_digest/rule/summary/at/by）、已知缺口逐条列出（无台账→gaps_state=not_recorded 明确未登记不假称全清）；optional=true、audit_certification=false、disclaimer 不是审计或认证结论；generate 默认 omit，--include 附着、--omit/--no-report 关闭（不报错不阻交付），attach/omit 可重新附并追加 attachment_history（prev_report_digest 链）；verify 重读 receipt/gaps/门报告/实际文件并重算整份报告与 report_digest：来源变/缺→stale、报告/attached/历史/digest 被改→invalid；show|list|verify；纯 Python，未接 MCP/Studio", description="V7-50 装配说明报告 nf-assembly-report/1：generate|show|list|attach|omit|verify；由真实 V7-43 receipt/门报告/gaps 台账自动生成（不手写）；可选附随可关闭；非审计/认证声明；report_digest/verify/stale/tamper；纯 Python，MCP/Studio 如实未做")
    _add_json_flag(asr)
    asr.add_argument("--root", default=argparse.SUPPRESS, help="根（含 build-receipt/ 生产证明与真实文件、assembly-gaps/ 缺口台账、assembly-reports/ 报告；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio；缺根不创建）")
    asrsub = asr.add_subparsers(dest="assembly_report_cmd", required=True, parser_class=NfParser)

    def _asr_leaf(name: str, help_text: str, func):
        pp = asrsub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _asr_leaf("generate", "写（同 id 同内容幂等、不覆盖）：generate RECEIPT [--gaps FILE] [--deliverable ID] [--include|--omit|--no-report] [--omit-reason TEXT] [--by NAME] [--at ISO8601] [--root ROOT] → 读真实 V7-43 生产证明 nf-build-receipt/1（并跑其独立只读 verify 确认订单/输入/输出/做法锁/门报告/受控目录当前一致；invalid→NF-ASR-003、stale→NF-ASR-004、门非 passed→NF-ASR-005）→ 自动派生 nf-assembly-report/1：sources.receipt{id,receipt_digest,path,sha256,bytes}、可选 sources.gaps_ledger{id,ledger_digest,path,sha256,bytes}、inputs、recipe_lock、steps、gates_passed（只列真实门报告 status=passed 且 report_digest 与原始字节一致的门，含 rule/summary/at/by）、gaps_state(recorded|not_recorded)、gaps_note、known_gaps（真实 nf-assembly-gaps/1 台账逐条含 open/resolved 不隐藏）、counts、optional=true、audit_certification=false、disclaimer、attached、attach_policy、omit_reason?、attachment_history、human（确定性可读说明）、report_digest；id=asr_+digest(receipt 绑定 + gaps 绑定 + deliverable)[:16]，报告写 root/assembly-reports/<id>.json（canonical JSON+LF）→ nf-assembly-report-generate-result/1；默认 omit（可选说明默认不附随，omit_reason=not_included_by_default）；--include 附着 attached=true；--omit/--no-report 关闭 attached=false+omit_reason 不报错不阻交付；无 --gaps → gaps_state=not_recorded 不假称全清；同 id 不同内容→NF-ASR-005 拒绝覆盖", assembly_report_cmd.cmd_generate)
    p.add_argument("receipt", metavar="RECEIPT", help="真实 V7-43 生产证明：nf-build-receipt/1 JSON 文件路径（须在 --root 内）或 --root 下 build-receipt/receipts 的 brc id")
    p.add_argument("--gaps", default=None, metavar="FILE", help="可选：真实缺口台账 nf-assembly-gaps/1 JSON（--root 内路径，或 --root 下 assembly-gaps/ 的台账 id）；缺省=未登记（gaps_state=not_recorded，不假称无缺口）")
    p.add_argument("--deliverable", default=None, metavar="ID", help="可选：交付物标识（1..120 字符，进入 id 派生；缺省只用订单 order_id）")
    _asr_attach_mode = p.add_mutually_exclusive_group()
    _asr_attach_mode.add_argument("--include", action="store_true", help="把本可选说明附加到交付（attached=true，attach_policy=include，写入首条 include 历史）")
    _asr_attach_mode.add_argument("--omit", action="store_true", help="关闭本可选说明：attached=false + omit_reason（缺省 not_included_by_default），不报错不阻交付（--omit-reason 可给明确理由）")
    _asr_attach_mode.add_argument("--no-report", dest="no_report", action="store_true", help="同 --omit：不附随本报告，deliverable 无需带报告；attached=false + omit_reason")
    p.add_argument("--omit-reason", default=None, metavar="TEXT", help="可选：关闭/未附随理由（1..300 字符；仅非 --include 时可用；缺省 not_included_by_default）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：generated_at 的生成者/历史 by（1..80 字符；缺省 nf-assembly-report）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：生成时间 generated_at（带时区 ISO8601；缺省当前 UTC）")

    p = _asr_leaf("show", "只读 fail-closed（零写）：show REPORT [--root ROOT] → 对装配说明报告做完整性/来源新鲜度/重算校验并给可读说明 → nf-assembly-report-show/1 {report_path,root,state:current|stale|invalid,verified,id,report_digest,attached,issues[{code,kind,message,path?,file?}],human,show_digest}；human=报告生成的可读 Markdown 说明；tamper→NF-ASR-003 exit3、stale→NF-ASR-004 exit1；--json 信封带完整结果", assembly_report_cmd.cmd_show)
    p.add_argument("report", metavar="REPORT", help="装配说明报告文件路径，或 --root 下 assembly-reports 的 asr_ id（可省 .json）")

    p = _asr_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/assembly-reports/*.json 逐份校验（同 verify）→ nf-assembly-report-list/1 {root,reports[{report_path,id,state,valid,report_digest,attached,order_id,omit_reason,issue_codes[]}],counts{reports,current,invalid,stale,attached,omitted},list_digest}；invalid/stale 如实标出不静默；空/缺失 root→空清单 exit0 不建目录", assembly_report_cmd.cmd_list)

    p = _asr_leaf("attach", "写（仅改附随状态与历史）：attach REPORT [--reason TEXT] [--by NAME] [--at ISO8601] [--root ROOT] → 先按 verify 校验报告（tamper→NF-ASR-003、stale→NF-ASR-004 零写）→ attached=true、attach_policy=include、移除 omit_reason，追加 attachment_history{seq,action:attach,attached:true,at,by,reason?,prev_report_digest=旧 report_digest}，重算 human 与 report_digest（id 不变）→ nf-assembly-report-attach-result/1 {action:attach,changed,report_path,id,report_digest,prev_report_digest,attached,report,result_digest}；已 attached→幂等 changed=false 零写；可重新附（omit 后再 attach）", assembly_report_cmd.cmd_attach)
    p.add_argument("report", metavar="REPORT", help="装配说明报告文件路径，或 --root 下 assembly-reports 的 asr_ id")
    p.add_argument("--reason", default=None, metavar="TEXT", help="可选：重新附随理由（1..300 字符，写入历史 reason）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：历史 by（1..80 字符；缺省 nf-assembly-report）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：历史 at（带时区 ISO8601；缺省当前 UTC）")

    p = _asr_leaf("omit", "写（仅改附随状态与历史）：omit REPORT [--reason TEXT] [--by NAME] [--at ISO8601] [--root ROOT] → 先按 verify 校验报告（tamper→NF-ASR-003、stale→NF-ASR-004 零写）→ attached=false、attach_policy=omit、omit_reason=reason（缺省 omitted_by_request），追加 attachment_history{seq,action:omit,attached:false,at,by,reason,prev_report_digest=旧 report_digest}，重算 human 与 report_digest（id 不变）→ nf-assembly-report-attach-result/1 {action:omit,changed,report_digest,prev_report_digest,attached:false,omit_reason,report,result_digest}；已 omitted→幂等 changed=false 零写；关闭可选说明不报错不阻交付", assembly_report_cmd.cmd_omit)
    p.add_argument("report", metavar="REPORT", help="装配说明报告文件路径，或 --root 下 assembly-reports 的 asr_ id")
    p.add_argument("--reason", default=None, metavar="TEXT", help="可选：关闭理由（1..300 字符；缺省 omitted_by_request；写入 omit_reason 与历史）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：历史 by（1..80 字符；缺省 nf-assembly-report）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：历史 at（带时区 ISO8601；缺省当前 UTC）")

    p = _asr_leaf("verify", "只读 fail-closed（零写）：verify [REPORT] [--root ROOT] → 省略 REPORT 扫描 root/assembly-reports/*.json；独立重算 report_digest/id/schema/human，并重读来源：sources.receipt 原始字节 sha256+bytes 必须与记录一致且跑 V7-43 verify（订单/输入/输出/做法锁/门报告/实际文件）；sources.gaps_ledger 原始字节与 ledger_digest；gates_passed 的 report_digest 与真实门报告原始字节；再按当前记录重算整份报告逐字段（inputs/recipe_lock/steps/gates_passed/known_gaps/counts 等）比对；附随状态校验 attached/attach_policy/omit_reason 与 attachment_history 的 prev_report_digest 链 → nf-assembly-report-verify/1 {scope{kind,report},root,verified,state:current|stale|invalid,counts{reports,current,invalid,stale,issues},items[{kind:assembly_report,report_path,id,state,valid,report_digest,attached,order_id,issues[]}],verify_digest}；来源 receipt/gaps/门报告/实际文件 变或缺（source_receipt_changed/gaps_ledger_changed/gate_report_changed/source_receipt_stale/source_receipt_missing）→stale→NF-ASR-004 exit1；报告字段/human/attached/历史/digest 被改（report_recompute_mismatch/human_recompute_mismatch/attachment_history_prev_mismatch）→invalid→NF-ASR-003 exit3；全部 current exit0；空/缺失 root→空清单 exit0 不建目录", assembly_report_cmd.cmd_verify)
    p.add_argument("report", nargs="?", default=None, metavar="REPORT", help="可选：装配说明报告文件路径或 asr_ id；省略=核验 --root 下全部报告")

    # ---------------------------------------------------------------- preservation-archive (V7-51)
    par = sub.add_parser("preservation-archive", help="V7-51 长期复现档案（preservation archive）nf-preservation-archive/1：不可变档案包归档旧版 core/protocol/lock/other 原始 bytes（sha256/bytes/kind/name/version/path/captured_at/blob + archive_digest）；create/add 只追加新 archive pack（旧档/旧 blobs 永不改写；同版本同字节幂等，不同字节冲突拒绝 NF-PAR-004）；lookup 缺档 found=false + reason(missing_kind|missing_name|missing_version|version_not_specified|ambiguous|archive_invalid) + available_versions/available；open 只读归档副本，原源改/删仍返回旧内容/字节/hash；list/show/verify 只读；verify 重读全部 blobs 校验 sha256/bytes/archive_digest/id/counts，检出篡改 tamper/缺/多/坏；source_check 仅供参考。纯 Python，未接 MCP/Studio", description="V7-51 长期复现档案 nf-preservation-archive/1：create|add|list|show|open|lookup|verify；不可变 archive pack + 受控 blobs；缺档有说明；tamper 可检出；纯 Python，MCP/Studio 如实未做")
    _add_json_flag(par)
    par.add_argument("--root", default=argparse.SUPPRESS, help="根（含 preservation-archives/ 档案清单与 blobs/ 受控副本、preservation-sources/ 等来源；缺省 NFSTUDIO_HOME / LOCALAPPDATA/NFStudio；缺根不创建）")
    parsub = par.add_subparsers(dest="preservation_archive_cmd", required=True, parser_class=NfParser)

    def _par_leaf(name: str, help_text: str, func):
        pp = parsub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _par_leaf("create", "写（只追加，不覆盖）：create --source PATH --kind KIND --name NAME --version VER [--source ... --kind ... --name ... --version ...] [--title TEXT] [--by NAME] [--at ISO8601] [--root ROOT] → 读 --root 内真实来源字节，逐项 kind(core|protocol|lock|other)/name/version/sha256/bytes/path/captured_at/blob；新内容写全新 archive pack <root>/preservation-archives/<par_id>.json（nf-preservation-archive/1，canonical JSON+LF）与受控副本 preservation-archives/blobs/<par_id>/<pai_XX>.bin；archive_digest=digest(去 archive_digest)，id=par_+digest(title/created_at/by/items 摘要)[:16]；counts{items,bytes}；→ nf-preservation-create-result/1 {action:archived|unchanged,changed,archive_path,id,archive_digest,archive,added,duplicates,result_digest}；同 kind/name/version 同 sha256 幂等返回已有档案 changed=false 零写；不同 sha256 → NF-PAR-004 拒绝；幂等已归档项不重复写入新 pack", preservation_archive_cmd.cmd_create)
    p.add_argument("--source", action="append", default=[], metavar="PATH", help="真实本地来源文件（--root 内相对路径或 root 内绝对路径；可重复多次，与 --kind/--name/--version 一一对应；不接受符号链接/root 外路径/受控目录内路径）")
    p.add_argument("--kind", action="append", default=[], metavar="KIND", help="归档项种类：core|protocol|lock|other（可重复，与 --source 一一对应）")
    p.add_argument("--name", action="append", default=[], metavar="NAME", help="归档项名（如 nf-core；1..80 字符 [A-Za-z0-9][A-Za-z0-9_.+-]*；可重复）")
    p.add_argument("--version", action="append", default=[], metavar="VERSION", help="归档项版本（如 1.0.0；1..40 字符 [A-Za-z0-9][A-Za-z0-9_.+-]*；可重复）")
    p.add_argument("--title", default=None, metavar="TEXT", help="可选：档案标题（1..120 字符，进入 id 与 archive_digest）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：归档人 by（缺省 nf-preservation-archive；须 1..80 字符非占位名）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：created_at（带时区 ISO8601；缺省当前 UTC；captured_at 缺省同 created_at）")

    p = _par_leaf("add", "写（只追加，不覆盖）：add --kind KIND --name NAME --version VER --source PATH [--title TEXT] [--by NAME] [--at ISO8601] [--root ROOT] → 把新版本作为全新 archive pack 追加（旧 archive/旧 blobs 字节不变）；同 kind/name/version 同 sha256 幂等 changed=false；不同 sha256 → NF-PAR-004 冲突拒绝零写；→ nf-preservation-create-result/1", preservation_archive_cmd.cmd_add)
    p.add_argument("--kind", required=True, metavar="KIND", help="归档项种类：core|protocol|lock|other")
    p.add_argument("--name", required=True, metavar="NAME", help="归档项名（如 nf-core）")
    p.add_argument("--version", required=True, metavar="VERSION", help="归档项版本（如 2.1.0）")
    p.add_argument("--source", required=True, metavar="PATH", help="真实本地来源文件（--root 内）")
    p.add_argument("--title", default=None, metavar="TEXT", help="可选：新档案标题（1..120 字符）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：归档人 by（缺省 nf-preservation-archive）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：created_at（带时区 ISO8601；缺省当前 UTC）")

    p = _par_leaf("list", "只读零写：list [--root ROOT] → 扫描 root/preservation-archives/*.json 逐份校验 → nf-preservation-list/1 {archives[{archive_path,id,state:valid|invalid,valid,title?,created_at?,by?,items,bytes,archive_digest?,issue_codes[]}],counts{archives,valid,invalid,items,bytes},list_digest}；invalid 如实标出不静默；空/缺失 root→空清单 exit0 不建目录", preservation_archive_cmd.cmd_list)

    p = _par_leaf("show", "只读 fail-closed（零写）：show ARCHIVE [--root ROOT] → 对长期复现档案做完整性校验（closed schema、canonical 字节、archive_digest、id、filename、created_at、counts、重复、blob 路径/sha256/bytes/缺失/多余）并给可读视图 → nf-preservation-show/1 {archive_path,id?,archive_digest?,state:valid|invalid,verified,archive?,issues[],human,show_digest}；tamper/invalid→NF-PAR-003 exit3，缺文件/坏 JSON→NF-PAR-002 exit2；stale 仅 source_check 参考不使档案失效", preservation_archive_cmd.cmd_show)
    p.add_argument("archive", metavar="ARCHIVE", help="档案 par_ id 或档案 JSON 文件路径（相对 root 或绝对）")

    p = _par_leaf("open", "只读 fail-closed（零写、只读归档副本不读现源）：open ARCHIVE [ITEM] [--root ROOT] → 先校验整份档案（archive_digest/id/counts/全部 blobs sha256+bytes），再返回归档时原始内容 → nf-preservation-open/1 {archive_id,archive_path,archive_digest,item,blob,encoding:utf-8|binary,text?(utf-8 时),verified:true,sha256,bytes,open_digest}；原来源之后被改/删除不影响返回的旧 text/bytes/sha256（读档可用）；单 item 可省略 ITEM，多 item 必须给出 ITEM（缺→NF-PAR-001，未知→NF-PAR-002）；篡改档案/副本→NF-PAR-003", preservation_archive_cmd.cmd_open)
    p.add_argument("archive", metavar="ARCHIVE", help="档案 par_ id 或档案 JSON 文件路径")
    p.add_argument("item", nargs="?", default=None, metavar="ITEM", help="可选 item id（pai_XX；单 item 档案可省略；多 item 必给）")

    p = _par_leaf("lookup", "只读零写：lookup --kind KIND [--name NAME] [--version VERSION] [--root ROOT] → 扫描有效档案按 kind/name/version 查找 → nf-preservation-lookup/1 {query{kind,name?,version?},found:true,archive{id,archive_path,archive_digest},item,available[],available_total,available_versions[],available_kinds[],available_names[],invalid_archives[],lookup_digest}；缺档不编造：found:false + reason(missing_kind|missing_name|missing_version|version_not_specified|ambiguous|archive_invalid) + available_versions/available（缺版本给同 kind+name 可用版本列表）；被篡改档案不参与命中并列入 invalid_archives；found:false 仍 exit0", preservation_archive_cmd.cmd_lookup)
    p.add_argument("--kind", default=None, metavar="KIND", help="必给：查找的 kind（core|protocol|lock|other 或任意值；未知 kind→found:false reason=missing_kind）")
    p.add_argument("--name", default=None, metavar="NAME", help="可选：查找的 name（如 nf-core）")
    p.add_argument("--version", default=None, metavar="VERSION", help="可选：查找的 version（如 1.0.0；缺版本→found:false reason=missing_version + available_versions）")

    p = _par_leaf("verify", "只读 fail-closed（零写）：verify [TARGET] [--root ROOT] → TARGET 为 par_ id 或档案文件路径；省略 TARGET 扫描 root/preservation-archives/*.json 与全部 blobs。独立重算 archive_digest/id 与 closed schema，校验 filename/created_at/counts/重复版本，重读每个受控 blob 校验 sha256+bytes：blob_missing/缺失、unexpected_blob/多余、blob_sha256_mismatch/blob_bytes_mismatch/坏、archive_digest_mismatch/archive_not_canonical/manifest 被篡改 tamper、version_digest_conflict；→ nf-preservation-verify/1 {scope{kind:archive|root,archive_path?},root,verified,state:valid|invalid,counts{archives,valid,invalid,items,issues},items[{kind:archive|unexpected_blob,path,id,valid,state,archive_digest?,issues[]}],source_check{items[{archive_id,item_id,kind,name,version,path,status:same|changed|missing,current_sha256?,current_bytes?}],same,changed,missing},verify_digest}；source_check 仅参考（现源 stale/drift 即变/删不改档案有效性/不阻断 open）；invalid→NF-PAR-003 exit3、缺档案→NF-PAR-002 exit2、通过 exit0；空/缺失 root→空清单 exit0 不建目录", preservation_archive_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：档案 par_ id 或文件路径；省略=核验 --root 下全部档案与 blobs")

    # ---------------------------------------------------------------- export-checksum (V7-52)
    xcs = sub.add_parser("export-checksum", help="V7-52 导出校验清单（export checksum manifest）nf-export-checksum/1：对真实导出目录递归普通文件生成 checksums.nf-export-checksum.json（files[{path,role?,sha256,bytes}]/exclude/counts/manifest_digest/id）+ detached 摘要 checksums.nf-export-checksum.digest（manifest/manifest_digest/manifest_sha256/bytes/algorithm=sha256）；verify 只读零写重算清单自校验并逐项重读导出文件 sha256+bytes、扫额外文件：缺 missing/改 mismatch/多 unexpected/清单或 detached 被篡改全部列出；generate --from-receipt 与 verify --receipt 读 V7-43 nf-build-receipt/1 outputs 与真实导出文件互通；show 只读查看清单自校验；list 只读递归发现 root 下全部校验清单并列出各自自校验状态（不重读导出文件、坏清单列入不抛错）。纯 Python，未接 MCP/Studio", description="V7-52 导出校验清单 nf-export-checksum/1：generate|verify|show|list；真实 sha256/bytes 清单 + detached 自校验；改一字即失败并定位 path；缺/多/多问题全列；--from-receipt/--receipt 与 V7-43 证明互通；list 只读清单发现；纯 Python，MCP/Studio 如实未做")
    _add_json_flag(xcs)
    xcssub = xcs.add_subparsers(dest="export_checksum_cmd", required=True, parser_class=NfParser)

    def _xcs_leaf(name: str, help_text: str, func):
        pp = xcssub.add_parser(name, help=help_text, description=help_text)
        _add_json_flag(pp)
        pp.set_defaults(func=func)
        return pp

    p = _xcs_leaf("generate", "写（仅写本工具自有产物）：generate DIR [--from-receipt RECEIPT] [--at ISO8601] [--by NAME] → 递归读取 DIR 普通文件（跳过根下 checksums.nf-export-checksum.json/.digest 自身；符号链接不跟），逐项 sha256/bytes；写 canonical JSON+LF 清单 checksums.nf-export-checksum.json（nf-export-checksum/1：schema,id(xcs_),created_at,by,tool,files,exclude,counts{files,bytes},manifest_digest=digest(去 manifest_digest)）与 detached checksums.nf-export-checksum.digest（nf-export-checksum-digest/1：manifest,manifest_digest,manifest_sha256=清单原始字节 sha256,bytes,algorithm:sha256）；--from-receipt 读 V7-43 receipt（校验 receipt_digest/id）以 outputs 为准（保留 role），实际文件与声明不符→NF-XCS-003 零写；字节相同幂等 changed=false → nf-export-checksum-generate-result/1", export_checksum_cmd.cmd_generate)
    p.add_argument("dir", nargs="?", default=None, metavar="DIR", help="真实导出目录（也接受 --dir DIR；不存在→NF-XCS-002）")
    p.add_argument("--dir", dest="dir_opt", default=None, metavar="DIR", help="真实导出目录（与位置参数 DIR 等价）")
    p.add_argument("--from-receipt", default=None, metavar="RECEIPT", help="可选：V7-43 nf-build-receipt/1 文件路径；据 receipt.outputs（path/role/sha256/bytes）生成同结构清单；实际文件不符→NF-XCS-003 拒写")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选：created_at（带时区 ISO8601；缺省当前 UTC）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：生成人 by（缺省 nf-export-checksum；1..80 字符非占位名）")

    p = _xcs_leaf("verify", "只读 fail-closed（零写）：verify DIR [--receipt RECEIPT] → 默认读 DIR/checksums.nf-export-checksum.json：重算 schema/canonical/manifest_digest/id/counts/exclude/重复/排序，重读 detached 摘要（manifest_digest/manifest_sha256/bytes/canonical；缺失或篡改→detached_* issues），再逐项重读导出文件比较 sha256+bytes（ok|missing|mismatch，sha256_mismatch/bytes_mismatch/missing，带 path 与期望/实际值），并扫描目录中未在清单内且非校验产物自身的额外普通文件（unexpected/unexpected_file）；全部问题列出不短路；--receipt 改为独立读 V7-43 receipt.outputs（校验 receipt_digest/id）对照真实导出文件（mode=receipt）→ nf-export-checksum-verify/1 {mode,dir,state:valid|invalid,valid,counts,manifest_check?,items[],unexpected[],issues[],human,verify_digest}；invalid→NF-XCS-003 exit3（--json 信封带完整结果），通过 exit0；只读零写不修复", export_checksum_cmd.cmd_verify)
    p.add_argument("dir", nargs="?", default=None, metavar="DIR", help="真实导出目录（也接受 --dir DIR）")
    p.add_argument("--dir", dest="dir_opt", default=None, metavar="DIR", help="真实导出目录（与位置参数 DIR 等价）")
    p.add_argument("--receipt", default=None, metavar="RECEIPT", help="可选：V7-43 nf-build-receipt/1 文件路径；按 receipt.outputs 直接对照真实导出文件（不依赖清单）")

    p = _xcs_leaf("show", "只读（零写）：show DIR → 仅做清单自身校验（closed schema/canonical/manifest_digest/id/counts/exclude/重复/排序 + detached manifest_digest/manifest_sha256/bytes/canonical），不重读导出文件；返回清单摘要与 detached 状态 → nf-export-checksum-show/1 {dir,manifest_path,state:valid|invalid,valid,id?,...,counts?,files?,detached{present,valid,issues,...},issues[],human,show_digest}；invalid→NF-XCS-003 exit3；缺清单/坏 JSON→NF-XCS-002 exit2", export_checksum_cmd.cmd_show)
    p.add_argument("dir", nargs="?", default=None, metavar="DIR", help="真实导出目录（也接受 --dir DIR）")
    p.add_argument("--dir", dest="dir_opt", default=None, metavar="DIR", help="真实导出目录（与位置参数 DIR 等价）")

    p = _xcs_leaf("list", "只读零写：list ROOT [--dir ROOT] → 递归扫描 ROOT 下所有含 checksums.nf-export-checksum.json 的导出目录（ROOT 自身可就是导出目录；不跟随符号链接），对每份清单做与 show 相同的清单+detached 自校验（不重读导出文件）→ nf-export-checksum-list/1 {schema,root,manifests[{dir,manifest_path,state:valid|invalid,valid,detached_valid,id?,manifest_digest?,counts?,issues[{code,message,path?}]}],counts{manifests,valid,invalid},list_digest}；坏 JSON/缺清单的导出目录列入 invalid 不抛错、不静默、不修复；ROOT 不存在→NF-XCS-002；空/无清单→空清单 exit0；不写任何文件、不建目录", export_checksum_cmd.cmd_list)
    p.add_argument("dir", nargs="?", default=None, metavar="ROOT", help="要扫描的根目录（也接受 --dir ROOT；不存在→NF-XCS-002）")
    p.add_argument("--dir", dest="dir_opt", default=None, metavar="ROOT", help="与位置参数 ROOT 等价")

    # ---------------------------------------------------------------- ai-task-board (V7-53)
    atbp = sub.add_parser("ai-task-board", help="V7-53 AI 任务计划板（nf-ai-task-board/1）：从 --root 内真实 nf-production-order/1 的输入槽位派生每槽位一个 AI 任务（att_ 确定性 id；slot{slot_id,path,pointer} 指回真实订单 input 对象）；plan 声明 depends_on → 未完成依赖进 blocked_by（todo），依赖全 done 自动 ready；summary{todo,ready,running,done,failed,blocked} 一眼看阻塞多少/谁；start 仅 ready→running；complete 仅 running，且给定候选必须真实存在于 V7-17 slot-candidate-sets store（nf-slot-candidate-set/1，完整性复算）且 source.kind=ai_task、source.ref=ai-task-board:<board_id>:<task_id>、候选集合 slot_id/path/object_ref 与本任务槽位匹配，写 result{candidate_id,candidate_set_id,candidate_path,digest} 标 done，不自动 select；fail 仅 running→failed+reason；retry 仅 failed→attempt+1（新 attempt 必须 < max_attempts，用尽拒绝）后回 ready/todo，history 全保留；verify 只读复算 board_digest/id/summary/blocked_by/状态/attempt/history/order+slot stale/候选缺失或改/候选集合 tamper；show/list/blockers 只读。纯 Python，不调用 AI/LLM/provider，无调度 daemon；未接 Rust op / MCP / Studio / TUI（MCP/Studio 如实未做）", description="V7-53 AI 任务计划板 nf-ai-task-board/1：derive|show|list|blockers|start|complete|fail|retry|verify；真实生产单槽位派生 + 依赖阻塞 + 状态机/重试上限/history + 结果入 V7-17 候选区 + tamper/stale；纯 Python")
    _add_json_flag(atbp)
    atbp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（ai-task-boards/ orders/ slot-candidate-sets/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    atbsub = atbp.add_subparsers(dest="ai_task_board_cmd", required=True, parser_class=NfParser)

    def _atb_leaf(name: str, help_text: str, func):
        pp = leaf(atbsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _atb_leaf("derive", "写（仅写自有产物）：derive ORDER [--plan PLAN] [--at ISO8601] → 读 --root 内真实 nf-production-order/1（校验 closed schema；至少一个不重名输入槽位）与可选 nf-ai-task-plan/1（dependencies 按 slot_id、instructions、max_attempts 1..10 缺省 3；未知槽位/自依赖/重复/环拒绝）；每个 input 槽位派生一个 task（id=att_<16hex> 确定性；slot{slot_id,path,pointer=/inputs/i} 指回真实 input 对象）；无依赖 ready，有未完成依赖 todo+blocked_by；写 canonical JSON+LF <root>/ai-task-boards/<atb_id>.json（board_digest 覆盖全文，history 每任务一条 derive seq）；同 order/plan/at 幂等 written=false,already=true，目标 id 已存在不同内容拒绝零写 → nf-ai-task-board-derive/1", ai_task_board_cmd.cmd_derive)
    p.add_argument("order", metavar="ORDER", help="生产单 JSON 路径（必须在 --root 内；nf-production-order/1）")
    p.add_argument("--plan", default=None, metavar="PLAN", help="可选任务计划 JSON（必须在 --root 内；nf-ai-task-plan/1：dependencies/instructions/max_attempts）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选创建时间戳（缺省 UTC now；确定性/幂等测试给固定值）")

    p = _atb_leaf("show", "只读零写：show BOARD（atb_ id 或 board 文件路径）→ 复算完整性 + 返回 order/tasks/summary/issues/human（human 每任务一行：状态、attempt、阻塞于谁/结果候选/错误）→ nf-ai-task-board-show/1；board tamper/invalid→NF-ATB-003 exit3；order/slot 已变 stale 仍返回 state=stale 并明示 exit0", ai_task_board_cmd.cmd_show)
    p.add_argument("board", metavar="BOARD", help="board id（atb_<16hex>）或 board JSON 文件路径")

    p = _atb_leaf("list", "只读零写：扫 <root>/ai-task-boards/*.json → nf-ai-task-board-list/1：每条 board_id/board_path/order_id/state(valid|invalid|stale)/summary/task_count/issues_count；坏 JSON/被改/过期不静默跳过", ai_task_board_cmd.cmd_list)

    p = _atb_leaf("blockers", "只读零写：blockers BOARD → 一眼看阻塞多少/谁：summary.blocked + blocked[{task_id,slot_id,blocked_by[{task_id,slot_id,status}]}] + todo/ready/running/done/failed 任务 id 分组 + human「槽位 ← 阻塞者(slot_id(task_id status))」→ nf-ai-task-board-blockers/1；invalid→NF-ATB-003 exit3；stale 仍返回并明示 exit0", ai_task_board_cmd.cmd_blockers)
    p.add_argument("board", metavar="BOARD", help="board id（atb_<16hex>）或 board JSON 文件路径")

    p = _atb_leaf("verify", "只读零写 fail-closed：verify BOARD → 独立复算 closed schema/board_digest/board_id/task ids+slot.path/depends_on(未知/自身/环)/status+blocked_by/attempt<max_attempts/result-error 一致性/summary/history seq 与末条状态/order 字节 sha256+slot pointer 解析（stale）/每个 done 结果候选：候选集合存在+完整性+候选存在+内容 digest+source.kind=ai_task+ref provenance+slot_id/path/object_ref 匹配；全部问题一次列全 → nf-ai-task-board-verify/1 {state:valid|invalid|stale, valid, stale, issues[{code,path,reason}], checks, counts, summary, verify_digest}；valid exit0；invalid→NF-ATB-003 exit3；stale→NF-ATB-004 exit3（--json 信封带完整结果）；不修复不重建", ai_task_board_cmd.cmd_verify)
    p.add_argument("board", metavar="BOARD", help="board id（atb_<16hex>）或 board JSON 文件路径")

    p = _atb_leaf("start", "写：start BOARD TASK [--at ISO8601] → TASK=att_ id 或 slot_id；仅 status=ready 可 → running（blocked_by 清空），history 追加 start seq，summary/board_digest 重算后 canonical 写回；非 ready（todo 有阻塞/已 running/done/failed）→NF-ATB-005 exit1 零写 → nf-ai-task-board-operation/1", ai_task_board_cmd.cmd_start)
    p.add_argument("board", metavar="BOARD", help="board id（atb_<16hex>）或 board JSON 文件路径")
    p.add_argument("task", metavar="TASK", help="任务 att_<16hex> id 或唯一 slot_id")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now）")

    p = _atb_leaf("complete", "写：complete BOARD TASK --set scs_... --candidate sc_... [--at ISO8601] → 仅 status=running；候选集合必须真实存在于 <root>/slot-candidate-sets/<scs_id>.json 且 V7-17 完整性复算通过；候选必须存在；source.kind=ai_task 且 source.ref=ai-task-board:<board_id>:<task_id>；候选集合 slot.slot_id/slot.path 与本任务一致（若带 slot.object_ref 必须 kind=production-order-input/id=<order_id>#<pointer>/digest=<order digest>）；写 result{candidate_id,candidate_set_id,candidate_path,digest=canonical(candidate)} 标 done，依赖它的任务自动 todo→ready 并追加 refresh history；不改候选区、不自动 select；失败零写（候选缺失/被改/provenance 或槽位不符→NF-ATB-003 exit3；非 running/候选集合不存在→相应拒绝）→ nf-ai-task-board-operation/1", ai_task_board_cmd.cmd_complete)
    p.add_argument("board", metavar="BOARD", help="board id（atb_<16hex>）或 board JSON 文件路径")
    p.add_argument("task", metavar="TASK", help="任务 att_<16hex> id 或唯一 slot_id")
    p.add_argument("--set", "--candidate-set", dest="candidate_set", required=True, metavar="scs_...", help="V7-17 候选集合 id（slot-candidate-sets/<scs_id>.json）")
    p.add_argument("--candidate", required=True, metavar="sc_...", help="该集合内真实候选 id（source.kind=ai_task 且 provenance 指向本 board+task）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now）")

    p = _atb_leaf("fail", "写：fail BOARD TASK --reason TEXT [--at ISO8601] → 仅 status=running → failed；--reason 必填非空（<=1000）写 error{reason,at} 与 history.fail；result 保持 null；summary/board_digest 重算写回；非 running 或缺 reason 拒绝零写 → nf-ai-task-board-operation/1", ai_task_board_cmd.cmd_fail)
    p.add_argument("board", metavar="BOARD", help="board id（atb_<16hex>）或 board JSON 文件路径")
    p.add_argument("task", metavar="TASK", help="任务 att_<16hex> id 或唯一 slot_id")
    p.add_argument("--reason", required=True, metavar="TEXT", help="失败原因（必填非空；进 error.reason 与 history）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now）")

    p = _atb_leaf("retry", "写：retry BOARD TASK [--reason TEXT] [--at ISO8601] → 仅 status=failed；attempt+1 必须 < max_attempts（用尽→NF-ATB-005 exit1 零写，不自动重试）；清 error/result，按依赖未完成情况回 todo（blocked_by 保留）或 ready，history 追加 retry{from:failed,to,attempt}（旧 history 全保留），之后需再次 start；非 failed 拒绝零写 → nf-ai-task-board-operation/1", ai_task_board_cmd.cmd_retry)
    p.add_argument("board", metavar="BOARD", help="board id（atb_<16hex>）或 board JSON 文件路径")
    p.add_argument("task", metavar="TASK", help="任务 att_<16hex> id 或唯一 slot_id")
    p.add_argument("--reason", default=None, metavar="TEXT", help="可选重试原因（<=1000；进 history.detail）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now）")


    # ---------------------------------------------------------------- clarification-box (V7-54)
    clbp = sub.add_parser("clarification-box", help="V7-54 澄清问题箱（nf-clarification-box/1 + nf-clarification-context/1）：为 V7-53 ai-task-board 的真实任务/槽位挂结构化澄清问题（choice 至少 2 个唯一非空 --option；fill 多行/文本填空，prompt 非空<=1000）；open 的 blocking 问题未答时 context.complete=false 且 blocking_questions 列 clq_ id（不猜默认值/不返回猜测值）；answer 由具名 human（--by human:alice 或 alice；拒绝 ai/bot/auto 等）给 option 之一或非空填空 -> status=answered+answer{value,by,at,answer_digest}+history，并写 clarification-answers/<task_id>/<question_id>.json 与 clarification-context/<task_id>.json（source_ref 可追 answer->question->task->slot->board）；只有 open 可答；close：answered->closed（resolved 保留 answer）、open->withdrawn（必须 --reason）；closed/withdrawn 不可再答不可重关；verify 复算 closed schema/box_digest/id/questions/history/answer 档案/上下文投影/V7-53 board+task+slot（board 或 slot 变更 -> stale）；show/list/context 只读。纯 Python，不调用 AI/LLM/provider，未接 Rust op / MCP / Studio / TUI（MCP/Studio 如实未做）", description="V7-54 澄清问题箱 nf-clarification-box/1：ask|show|list|answer|close|context|verify；结构化 choice/fill 挂真实 V7-53 任务/槽位 + 具名人类回答 + 上下文档案与来源追溯 + open blocking 阻塞不猜 + closed/withdrawn 关闭 + tamper/stale")
    _add_json_flag(clbp)
    clbp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（clarification-boxes/ clarification-context/ clarification-answers/ ai-task-boards/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    clbsub = clbp.add_subparsers(dest="clarification_box_cmd", required=True, parser_class=NfParser)

    def _clb_leaf(name: str, help_text: str, func):
        pp = leaf(clbsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _clb_leaf("ask", "写：ask TASK --kind choice|fill --prompt TEXT [--option OPT ...] [--optional] [--board BOARD] [--at ISO8601] → TASK=真实 V7-53 att_ id 或唯一 slot_id（须在 --root/ai-task-boards/*.json 中存在且 board 完整性 valid；否则 002/003/004 零写）；choice 需 2..20 个唯一非空 --option；fill 不得带 option；prompt 非空<=1000；blocking 默认 true（--optional 设 false）；同 box 同题同 blocking 幂等 written=false,already=true，同题不同 blocking 拒绝；写 canonical JSON+LF clarification-boxes/<clb_id>.json + clarification-context/<task_id>.json → nf-clarification-box-operation/1", clarification_box_cmd.cmd_ask)
    p.add_argument("task", metavar="TASK", help="V7-53 任务 att_<16hex> id 或唯一 slot_id（如 outline）")
    p.add_argument("--kind", required=True, choices=["choice", "fill"], help="问题类型：choice（选项）| fill（填空文本）")
    p.add_argument("--prompt", required=True, metavar="TEXT", help="问题文本（非空，<=1000 字符）")
    p.add_argument("--option", action="append", default=None, metavar="OPT", help="choice 选项（重复给至少 2 个，唯一非空 <=100 字符）；fill 不可给")
    p.add_argument("--blocking", dest="blocking", action="store_true", default=True, help="必答阻塞（缺省 true）：open 时 context.complete=false 且 blocking_questions 列 id")
    p.add_argument("--optional", dest="blocking", action="store_false", help="可选非阻塞：open 时仍列 open_questions 但不使 complete=false")
    p.add_argument("--board", default=None, metavar="BOARD", help="可选：指定 V7-53 board（atb_ id 或路径）；缺省在 root/ai-task-boards/*.json 中解析唯一有效任务")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now；确定性/幂等测试给固定值）")

    p = _clb_leaf("show", "只读零写：show BOX（clb_ id 或 clarification-boxes/*.json 路径）→ 复算完整性 + 返回 task_ref/questions/history/context/summary/issues/human → nf-clarification-box-show/1；invalid→NF-CLB-003 exit3；stale（V7-53 board/task/slot 已变）仍返回 state=stale exit0 并明示", clarification_box_cmd.cmd_show)
    p.add_argument("box", metavar="BOX", help="box id（clb_<16hex>）或 clarification-boxes/<id>.json 文件路径")

    p = _clb_leaf("list", "只读零写：扫 <root>/clarification-boxes/*.json → nf-clarification-box-list/1：每条 box_id/box_path/task_id/slot_id/state(valid|invalid|stale)/summary{questions,open,blocking_open,answered,closed,withdrawn,context_items}/issues_count/error；坏 JSON/被改/过期不静默跳过", clarification_box_cmd.cmd_list)

    p = _clb_leaf("answer", "写：answer BOX QUESTION --by NAME (--value TEXT | --text TEXT) [--at ISO8601] → 仅 status=open 可答（answered/closed/withdrawn→NF-CLB-005 exit1 零写）；--by 必填具名人类（alice→human:alice；拒绝空/占位/ai:/bot: 等）；choice --value 必须是 options 之一，fill --value/--text 非空<=4000；写 answer{value,by,at,answer_digest=digest(value/by/at)}，status=answered，history 追加 answer；写 clarification-answers/<task_id>/<question_id>.json（record_digest）+ 刷新 clarification-context/<task_id>.json + 写回 box → nf-clarification-box-operation/1", clarification_box_cmd.cmd_answer)
    p.add_argument("box", metavar="BOX", help="box id（clb_<16hex>）或 box JSON 文件路径")
    p.add_argument("question", metavar="QUESTION", help="问题 clq_<16hex> id")
    p.add_argument("--by", required=True, metavar="NAME", help="具名人类（如 alice 或 human:alice）；拒绝 ai/bot/auto/无具名")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--value", default=None, metavar="TEXT", help="答案值：choice 必须为 option 之一；fill 为文本（非空<=4000）")
    g.add_argument("--text", default=None, metavar="TEXT", help="--value 的别名（填空文本）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now）")

    p = _clb_leaf("close", "写：close BOX QUESTION --by NAME --reason TEXT [--at ISO8601] → 仅 status=open|answered 可关（已成 closed/withdrawn→NF-CLB-005 exit1 零写）；answered→closed（resolved：保留 answer 与已归档上下文 item，history 追加 close answered->closed，detail=reason）；open→withdrawn（不产生 answer/context item，history close open->withdrawn）；closed{by=human:<name>,at,reason}；刷新 context 并写回 box → nf-clarification-box-operation/1", clarification_box_cmd.cmd_close)
    p.add_argument("box", metavar="BOX", help="box id（clb_<16hex>）或 box JSON 文件路径")
    p.add_argument("question", metavar="QUESTION", help="问题 clq_<16hex> id")
    p.add_argument("--by", required=True, metavar="NAME", help="具名人类（如 alice 或 human:alice）")
    p.add_argument("--reason", required=True, metavar="TEXT", help="关闭理由（必填非空<=1000；写 closed.reason 与 history.detail）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now）")

    p = _clb_leaf("context", "只读零写 fail-closed：context TASK（--task 的等价位置参数；TASK=att_ id / 唯一 slot_id / clb_ id / box 路径）→ 校验 box+上下文+答案档案+V7-53 任务引用后返回上下文档案 nf-clarification-context/1 {task_id,slot_id,task_ref,box_id,box_path,box_digest,items[{id,question_id,question_kind,prompt,answer_digest,value,by,at,task_id,slot_id,board_id,board_digest,source_ref}],open_questions[],blocking_questions[],complete,context_digest}；items 只含已确认 answer（不猜、无默认值）；open blocking 存在→complete=false；invalid/被改→NF-CLB-003 exit3；stale→NF-CLB-004 exit3", clarification_box_cmd.cmd_context)
    p.add_argument("task", nargs="?", default=None, metavar="TASK", help="V7-53 任务 att_<16hex> id、唯一 slot_id 或 clb_<16hex> id / box 路径（亦可用 --task TASK）")
    p.add_argument("--task", dest="task_alias", default=None, metavar="TASK", help="与位置参数 TASK 等价（二选一）")

    p = _clb_leaf("verify", "只读零写 fail-closed：verify BOX → 独立复算 closed schema/box_digest/box_id/questions(kind/options/id 公式/status-answer-closed 一致)/question id 重复/history seq+状态转移/每个 answer.answer_digest+by human+choice option 合法/answer 档案存在+closed schema+record_digest+字段对应/context 档案存在+closed schema+context_digest+与 box 投影逐字段一致/V7-53 board 完整性+board_digest+task+slot 匹配（缺失/被改→stale）；全部问题一次列全 → nf-clarification-box-verify/1 {state:valid|invalid|stale,valid,stale,summary,counts,checks,issues,verify_digest}；valid exit0；invalid→NF-CLB-003 exit3；stale→NF-CLB-004 exit3；不修复不重建", clarification_box_cmd.cmd_verify)
    p.add_argument("box", metavar="BOX", help="box id（clb_<16hex>）或 box JSON 文件路径")

    # ---------------------------------------------------------------- action-chain (V7-55)
    aclp = sub.add_parser("action-chain", help="V7-55 任务链（多步类型化动作，nf-action-chain/1）：一个任务由 1..20 个有序类型化步骤组成（query|draft|edit|verify|custom，每步有 name）；create 声明步骤与初始输入，首步 ready 其余 pending，status=paused、cursor=0；step/resume 只执行 cursor 当前 ready 一步（内置确定性纯函数：输出 {type,result}，verify 另带 ok=true），记录每步 input/input_digest、output/output_digest、attempt、step.history 与 chain.history 后 cursor+1 立刻暂停（下一步 input=上一步 output）；fail 仅当前 ready 步 -> failed+error{reason,at}，chain status=failed；rollback 只回退当前 failed 步（清 output/output_digest/error 恢复 ready，保留 input/attempt/history），前序 done 步对象/摘要/history 原样不动，再 step/resume 重试；completed 后拒绝 step/resume/fail/rollback；--step 只能指 cursor 当前步（不可越步/不可重跑已完成前序）；每步后 canonical JSON+chain_digest 落盘 action-chains/<acl_id>.json，新进程可 resume 不重跑前序；--expect-digest 乐观并发前置条件不符 -> stale NF-ACL-004 exit3 零写；verify 只读复算 schema/chain_digest/chain_id/steps（id/seq/摘要/连续输入链/attempt/history）/history（[create]+各步 history 投影/seq/updated_at）/state（cursor 与状态机）检出 tamper；show/list 只读；纯 Python，不调用 AI/LLM/provider/外部工具，未接 Rust op / MCP / Studio / TUI（MCP/Studio 如实未做）", description="V7-55 任务链（多步）nf-action-chain/1：create|show|list|step|fail|rollback|resume|verify；类型化步骤逐步执行并暂停、每步输入输出+摘要、失败只回退该步、断点持久 resume 不重跑前序、expect-digest stale、tamper 检出")
    _add_json_flag(aclp)
    aclp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（action-chains/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    aclsub = aclp.add_subparsers(dest="action_chain_cmd", required=True, parser_class=NfParser)

    def _acl_leaf(name: str, help_text: str, func):
        pp = leaf(aclsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    def _acl_write_args(pp, *, with_step: bool = True) -> None:
        if with_step:
            pp.add_argument("--step", default=None, metavar="STEP", help="可选：必须等于 cursor 当前步（acs_<16hex> id 或 seq）；指向已完成前序/后续步 -> NF-ACL-005 零写")
        pp.add_argument("--expect-digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：必须等于当前存储 chain_digest，否则 stale NF-ACL-004 exit3 零写")
        pp.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now；确定性测试给固定值）")

    p = _acl_leaf("create", "写（仅写自有产物）：create TITLE --step TYPE:NAME [--step ...] (--input JSON | --input-file FILE) [--task-ref REF] [--at ISO8601] → 1..20 步有序类型化声明（TYPE=query|draft|edit|verify|custom，NAME 非空<=120）；初始输入合法严格 JSON（禁浮点，可为 null）；id=acl_+digest({title,task_ref,步骤声明,初始输入})[:16] 确定性；steps[0] ready+input/input_digest、其余 pending；status=paused、cursor=0、history=[create]；写 canonical JSON+LF action-chains/<acl_id>.json（chain_digest 覆盖全文）；同 id 已存在且 valid -> 幂等 written=false,already=true 不重写（不重置进度）；已存在但被改 -> NF-ACL-003 零写 → nf-action-chain-operation/1", action_chain_cmd.cmd_create)
    p.add_argument("title", metavar="TITLE", help="任务链标题（非空，<=200 字符）")
    p.add_argument("--step", action="append", required=True, metavar="TYPE:NAME", help="步骤声明（按执行顺序重复给 1..20 个）：如 query:查来源、draft:拟稿、edit:改稿、verify:校验")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--input", dest="input_json", default=None, metavar="JSON", help="初始输入（严格 JSON 文本，如 {\"topic\":\"V7-55\"}；禁浮点，可为 null）")
    g.add_argument("--input-file", dest="input_file", default=None, metavar="FILE", help="初始输入 JSON 文件（严格 JSON、UTF-8 无 BOM）")
    p.add_argument("--task-ref", default=None, metavar="REF", help="可选关联任务引用（自由字符串<=200，如 V7-53 att_ id；仅登记，不做 stale 外部解析）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选创建时间戳（缺省 UTC now；确定性/幂等测试给固定值）")

    p = _acl_leaf("show", "只读零写：show CHAIN（acl_ id 或 action-chains/<id>.json 路径）→ 复算完整性 + 返回每步 status/input/output/input_digest/output_digest/attempt/error/history、cursor、next（当前 cursor 步摘要，completed 为 null）、summary、issues、chain、human → nf-action-chain-show/1；invalid->NF-ACL-003 exit3（不修复）", action_chain_cmd.cmd_show)
    p.add_argument("chain", metavar="CHAIN", help="任务链 id（acl_<16hex>）或 action-chains/<id>.json 路径")

    p = _acl_leaf("list", "只读零写：扫 <root>/action-chains/*.json → nf-action-chain-list/1：每条 chain_id/chain_path/title/task_ref/state(valid|invalid)/valid/status/cursor/summary{steps,pending,ready,done,failed}/issues_count/error；坏 JSON/被改不静默跳过", action_chain_cmd.cmd_list)

    p = _acl_leaf("step", "写：step CHAIN [--step STEP] [--expect-digest HEX64] [--at ISO8601] → 只执行 cursor 当前 ready 一步并立刻暂停：内置确定性纯函数输出 output（{type,result}，verify 另带 ok=true）；记录该步 input/output/output_digest/attempt+1/step.history 与 chain.history；cursor+1，下一步 ready 且 input=上一步 output；全部完成 -> status=completed。不能越步（--step 非当前 -> NF-ACL-005 零写）；completed/failed 拒绝 step（005 零写）；stale -> NF-ACL-004 零写；invalid -> NF-ACL-003 零写 → nf-action-chain-operation/1", action_chain_cmd.cmd_step)
    p.add_argument("chain", metavar="CHAIN", help="任务链 id（acl_<16hex>）或 JSON 路径")
    _acl_write_args(p)

    p = _acl_leaf("resume", "写（断点续跑）：resume CHAIN [--step STEP] [--expect-digest HEX64] [--at ISO8601] → 从磁盘存储状态继续 cursor 当前 ready 一步（与 step 同为一步一停，不重跑已完成前序：前序 step 对象/history/digest 原样不变），history 的 step 事件 detail=resume；completed/failed 拒绝（005 零写）→ nf-action-chain-operation/1", action_chain_cmd.cmd_resume)
    p.add_argument("chain", metavar="CHAIN", help="任务链 id（acl_<16hex>）或 JSON 路径")
    _acl_write_args(p)

    p = _acl_leaf("fail", "写：fail CHAIN --reason TEXT [--step STEP] [--expect-digest HEX64] [--at ISO8601] → 仅当前 ready 步 -> failed + error{reason,at}，attempt+1，step.history/chain.history 追加 fail；chain status=failed、cursor 不动；前序 done 步对象/摘要/history 原样；reason 非空<=1000；非 ready/failed/completed -> NF-ACL-005 零写 → nf-action-chain-operation/1", action_chain_cmd.cmd_fail)
    p.add_argument("chain", metavar="CHAIN", help="任务链 id（acl_<16hex>）或 JSON 路径")
    p.add_argument("--reason", required=True, metavar="TEXT", help="失败原因（必填非空，<=1000；进 error.reason 与 history.detail）")
    _acl_write_args(p)

    p = _acl_leaf("rollback", "写：rollback CHAIN [--step STEP] [--expect-digest HEX64] [--at ISO8601] → 仅当前 failed 步：清 output/output_digest/error 恢复 ready（保留 input/input_digest/attempt 与全部 history），chain 回 paused；前序 done 步对象/摘要/history 原样不动；非 failed 链/-非当前步/已完成前序 -> NF-ACL-005 零写 → nf-action-chain-operation/1", action_chain_cmd.cmd_rollback)
    p.add_argument("chain", metavar="CHAIN", help="任务链 id（acl_<16hex>）或 JSON 路径")
    _acl_write_args(p)

    p = _acl_leaf("verify", "只读零写 fail-closed：verify CHAIN [--expect-digest HEX64] → 独立复算 closed schema/chain_digest/chain_id（title+task_ref+步骤声明+初始输入）/steps（seq/id 公式/重复/input_digest/output_digest/attempt 与 history 计数/status 与末条 history/error 与 fail history 一致/后续 input 必须等于前序 done output）/history（[create]+各步 history 按 seq 精确投影/seq 连续/updated_at）/state（cursor 前全 done、cursor 当前 ready|failed、之后全 pending、chain status 对应）/expected_digest（给 --expect-digest 时与 chain_digest 不符 -> stale）；全部问题一次列全 → nf-action-chain-verify/1 {state:valid|invalid|stale,valid,stale,summary,counts,checks,issues,verify_digest}；valid exit0；invalid->NF-ACL-003 exit3；stale->NF-ACL-004 exit3；不修复不重建", action_chain_cmd.cmd_verify)
    p.add_argument("chain", metavar="CHAIN", help="任务链 id（acl_<16hex>）或 JSON 路径")
    p.add_argument("--expect-digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前存储 chain_digest 不符 -> state=stale（NF-ACL-004 exit3）")

    # ---------------------------------------------------------------- ai-retry (V7-56)
    rtp = sub.add_parser("ai-retry", help="V7-56 重试与反馈（nf-retry-run/1）：对任务目标 JSON Schema+约束做有界重试——start 登记 target{schema_id,schema_digest,schema,constraints}+policy.max_attempts(1..10，默认3)；submit 校验候选：不合 schema/约束 -> attempt invalid，issues 带 rule/path/expected/actual/message/hint（约束失败另带 constraint_id/limit/feedback），feedback_text 可读供下次重试，status 仍 running 且 attempt_count<max 时 next_action=retry_with_feedback；通过 -> attempt valid、status=succeeded/stop_reason=valid_candidate/next_action=stop，valid 即停不再接受尝试；达 max_attempts 仍 invalid -> status=exhausted、needs_human=true、next_action=human_review、stop_reason=max_attempts_reached，拒绝再 submit/run（不无限重试）；run 自动按顺序消费候选文件序列（--candidates 或 --candidates-file JSON 数组），一轮直到 valid 或耗尽上限，停止/耗尽后不消费剩余候选，多次 run 可续跑同一 running；每次写 canonical JSON+LF ai-retry-runs/<rty_id>.json（run_digest 覆盖全文）；--expect-digest 不符 -> stale NF-RTY-004 exit3 零写；verify 只读复算 schema/run_digest/run_id/target/attempts（逐份重新校验候选、比对 issues/output_digest/status）/feedback_text/状态机，tamper 检出；show/list 只读；纯 Python，不调用真实 LLM/provider/外部工具，未接 Rust op / MCP / Studio / TUI（MCP/Studio 如实未做）", description="V7-56 重试与反馈 nf-retry-run/1：start|submit|run|show|list|verify；schema+约束失败带 issues/feedback 自动有界重试，valid 即停，耗尽 exhausted/needs_human 不再自动调用，expect-digest stale，tamper 检出")
    _add_json_flag(rtp)
    rtp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（ai-retry-runs/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    rtsub = rtp.add_subparsers(dest="ai_retry_cmd", required=True, parser_class=NfParser)

    def _rty_leaf(name: str, help_text: str, func):
        pp = leaf(rtsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _rty_leaf("start", "写（仅写自有产物）：start --schema FILE [--constraints FILE] [--schema-id ID] [--task-ref REF] [--max-attempts N] [--at ISO8601] → 读严格 JSON 的目标 JSON Schema（Draft 2020-12）+可选约束数组（max_chars/min_chars/max_words/min_words/required_field/pattern/enum；schema 通过后才检查）；id=rty_+digest({task_ref,schema_id,schema_digest,constraints,max_attempts})[:16] 确定性；status=running、attempt_count=0、next_action=submit、needs_human=false、stop_reason=null；写 canonical JSON+LF ai-retry-runs/<id>.json；同种子已存在且 valid -> 幂等 written=false,already=true 不重写；已存在但被改 -> NF-RTY-003 零写 → nf-retry-operation/1", ai_retry_cmd.cmd_start)
    p.add_argument("--schema", required=True, metavar="FILE", help="目标 JSON Schema 文件（Draft 2020-12 合法、严格 JSON、禁浮点；嵌入 run 并记 schema_digest）")
    p.add_argument("--schema-id", default=None, metavar="ID", help="目标 schema 标识（非空<=120；缺省取 schema 文件名去后缀）")
    p.add_argument("--constraints", default=None, metavar="FILE", help="可选约束数组 JSON 文件：每项 {id,kind,field,limit|pattern|values}；field 为顶层键名或 / 开头 JSON Pointer；type 含长度/字数/必填/正则/枚举")
    p.add_argument("--task-ref", default=None, metavar="REF", help="可选关联任务引用（自由字符串<=200，仅登记）")
    p.add_argument("--max-attempts", dest="max_attempts", type=int, default=3, metavar="N", help="总尝试上限 1..10（默认 3；达到仍 invalid -> exhausted/needs_human，不再自动调用）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选创建时间戳（缺省 UTC now）")

    p = _rty_leaf("submit", "写：submit RUN (--candidate JSON | --candidate-file FILE) [--expect-digest HEX64] [--at ISO8601] → 仅 status=running 且 attempt_count<max_attempts 可提交（succeeded/exhausted -> NF-RTY-005 零写）；追加 attempt{seq,status,candidate,output_digest,issues,feedback_text?,at}：schema 或约束失败 -> invalid + issues(rule/path/expected/actual/message/hint；约束另带 constraint_id/limit/feedback) + 可读 feedback_text，仍 running 且 next_action=retry_with_feedback；通过 -> valid、succeeded、stop_reason=valid_candidate、next_action=stop；第 max_attempts 次仍 invalid -> exhausted、needs_human=true、next_action=human_review、stop_reason=max_attempts_reached；canonical 写回 → nf-retry-operation/1", ai_retry_cmd.cmd_submit)
    p.add_argument("run", metavar="RUN", help="重试运行 id（rty_<16hex>）或 ai-retry-runs/<id>.json 路径")
    p.add_argument("--candidate", dest="candidate_json", default=None, metavar="JSON", help="候选 JSON 文本（严格 canonical JSON 值，禁浮点/重复键/BOM；与 --candidate-file 二选一，缺/同时给 -> NF-RTY-001）")
    p.add_argument("--candidate-file", dest="candidate_file", default=None, metavar="FILE", help="候选 JSON 文件（严格 JSON；一个完整候选值；与 --candidate 二选一）")
    p.add_argument("--expect-digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：必须等于当前存储 run_digest，否则 stale NF-RTY-004 exit3 零写")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now；同次 run 的多个 attempt 共用）")

    p = _rty_leaf("run", "写（有界自动重试）：run RUN (--candidates FILE [FILE ...] | --candidates-file SEQ [SEQ ...]) [--expect-digest HEX64] [--at ISO8601] → 按给出顺序自动逐个校验候选：每次失败即记录 attempt invalid+issues+feedback_text 并按该反馈继续下一个；遇到 valid 立刻 succeeded/stop 不再消费剩余候选；第 max_attempts 次仍 invalid -> exhausted/needs_human/human_review 不再消费；候选用完仍 running -> 保留状态与 next_action=retry_with_feedback，可再次 run 续跑；结果含 attempts_added/consumed/unused_candidates（停止/上限后未消费数）；终态再 run -> NF-RTY-005 零写；不调用真实 LLM，候选由调用方提供 → nf-retry-operation/1", ai_retry_cmd.cmd_run)
    p.add_argument("run", metavar="RUN", help="重试运行 id（rty_<16hex>）或 ai-retry-runs/<id>.json 路径")
    p.add_argument("--candidates", nargs="+", default=None, metavar="FILE", help="候选文件序列：每个文件一个候选 JSON 值，按给出顺序消费")
    p.add_argument("--candidates-file", dest="candidates_file", action="append", default=None, metavar="SEQ", help="候选序列 JSON 数组文件（可重复；每项一个候选）；与 --candidates 可混用（先 --candidates 后数组）")
    p.add_argument("--expect-digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：必须等于当前存储 run_digest，否则 stale NF-RTY-004 exit3 零写")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now；同次 run 的多个 attempt 共用）")

    p = _rty_leaf("show", "只读零写：show RUN → 复算完整性 + 返回 attempts（每份候选、output_digest、issues、feedback_text）、attempt_count/max_attempts、next_action、stop_reason、needs_human、summary{attempts,invalid,valid}、issues、run、human → nf-retry-show/1；invalid -> NF-RTY-003 exit3（不修复）", ai_retry_cmd.cmd_show)
    p.add_argument("run", metavar="RUN", help="重试运行 id（rty_<16hex>）或 ai-retry-runs/<id>.json 路径")

    p = _rty_leaf("list", "只读零写：扫 <root>/ai-retry-runs/*.json → nf-retry-list/1：每条 run_id/run_path/task_ref/state(valid|invalid)/valid/status/attempt_count/max_attempts/next_action/needs_human/stop_reason/summary{attempts,invalid,valid}/issues_count/error；坏 JSON/被改不静默跳过", ai_retry_cmd.cmd_list)

    p = _rty_leaf("verify", "只读零写 fail-closed：verify RUN [--expect-digest HEX64] → 独立复算 closed schema/run_digest/run_id（task_ref+schema_id+schema_digest+constraints+max_attempts 种子）/target（schema_digest、嵌入 schema 合法、constraints 规范化）/attempts（seq 连续、output_digest 复算、逐份按目标重新校验候选并与记录 status/issues 精确比对）/feedback_text（由重新校验 issues 确定性生成比对）/state（attempt_count、max_attempts 一致、running/succeeded/exhausted 对应 needs_human/stop_reason/next_action、valid 后无 attempt、exhausted 恰好用满上限、updated_at）/expected_digest（不符 -> stale）；全部问题一次列全 → nf-retry-verify/1 {state:valid|invalid|stale,valid,stale,summary,counts,checks,issues,verify_digest}；valid exit0；invalid -> NF-RTY-003 exit3；stale -> NF-RTY-004 exit3；不修复不重建", ai_retry_cmd.cmd_verify)
    p.add_argument("run", metavar="RUN", help="重试运行 id（rty_<16hex>）或 ai-retry-runs/<id>.json 路径")
    p.add_argument("--expect-digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前存储 run_digest 不符 -> state=stale（NF-RTY-004 exit3）")

    # ---------------------------------------------------------------- memory (V7-57 project memory)
    memp = sub.add_parser("memory", help="V7-57 项目记忆（nf-project-memory-entry/1）：add|propose|accept|list|show|search|conflict-check|resolve|refresh|revalidate|context|verify；accepted 需真实本地 source（path/pointer/quote/digest）与具名 human accepted_by/at；proposed 永不入 context；context --as-of 仅 accepted 且有效期内的条目带来源/有效期/entry_digest/context_digest；过期→stale；同 key 不同值自动 disputed+conflict_group、resolve 选权威 loser superseded/history；verify/tamper；纯 Python，未接 MCP/Studio", description="V7-57 项目记忆 nf-project-memory-entry/1：可追溯的事实/术语/决定；accepted 需真实来源+具名人类；proposed 不当事实；context --as-of 按有效期过滤并带来源；冲突 disputed/resolve；过期 stale/revalidate；search/verify/tamper")
    _add_json_flag(memp)
    memp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（project-memory/entries/ 与 project-memory-sources/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    memsub = memp.add_subparsers(dest="memory_cmd", required=True, parser_class=NfParser)

    def _mem_leaf(name: str, help_text: str, func):
        pp = leaf(memsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    def _mem_source_args(pp, required_hint: str = "") -> None:
        pp.add_argument("--source-path", dest="source_path", default=None, metavar="REL", help="本地来源相对路径（project-memory-sources/...；须在 --root 下真实存在、非符号链接）" + required_hint)
        pp.add_argument("--pointer", default=None, metavar="PTR", help="JSON 源为 / 开头 JSON Pointer（如 /limits/daily）；文本源为 /lines/<n>（0 基）")
        pp.add_argument("--quote", default=None, metavar="TEXT", help="来源原文子串（单行非空；必须能在 pointer 定位的文本中找到）")
        pp.add_argument("--digest", default=None, metavar="HEX64", help="可选来源文件 sha256（给则必须等于真实文件字节摘要；缺省按文件实际字节计算）")

    p = _mem_leaf("add", "写（accepted 事实）：add KIND KEY --value TEXT --statement TEXT --source-path REL --pointer PTR --quote TEXT [--digest HEX64] --by NAME [--at ISO] [--valid-from ISO] [--valid-until ISO] → add 直接登记 accepted：缺/坏 source（不存在/越界/--digest 与文件 sha256 不符/pointer 或 quote 定位失败）一律 NF-PMEM-001 零写；--by 必填具名 human（alice→human:alice；拒绝 ai:/bot:/auto 等）；id=pme_+digest({kind,key,value,statement})[:16] 确定性；entry_digest 覆盖除自身外全文；写 canonical JSON+LF project-memory/entries/<id>.json；同种子同内容幂等 written=false,already=true；同 id 不同内容 NF-PMEM-005 不覆盖；接受后自动扫描同 key 冲突：不同 value 的 accepted 全部标 disputed+pmc_ group 并写 history；返回 nf-project-memory-operation/1", project_memory_cmd.cmd_add)
    p.add_argument("kind", metavar="KIND", help="记忆类型 fact|term|decision")
    p.add_argument("key", metavar="KEY", help="记忆键（小写字母开头 [a-z0-9_.-]，1..64；如 limit.daily / term.context-window / decision.storage）")
    p.add_argument("--value", required=True, metavar="TEXT", help="记忆值（非空<=2000；同 key 不同 value 即冲突）")
    p.add_argument("--statement", required=True, metavar="TEXT", help="可读陈述（非空<=4000）")
    _mem_source_args(p)
    p.add_argument("--by", required=True, metavar="NAME", help="具名 human（如 alice 或 human:alice）；写 accepted_by=human:<name>")
    p.add_argument("--at", default=None, metavar="ISO8601", help="接受时间（缺省 UTC now；accepted_at 与 history.at）")
    p.add_argument("--valid-from", dest="valid_from", default=None, metavar="ISO8601", help="可选生效起点（含）；日期按 UTC 00:00:00 规范化")
    p.add_argument("--valid-until", dest="valid_until", default=None, metavar="ISO8601", help="可选失效终点（含）；context as_of 超过即过期排除")

    p = _mem_leaf("propose", "写（推测/待确认，不当作事实）：propose KIND KEY --value TEXT --statement TEXT [--source-path ... --pointer ... --quote ... [--digest]] [--by NAME] [--at ISO] [--valid-from] [--valid-until] → 登记 status=proposed（source 可省略；若给则须真实可解析）；accepted_by/accepted_at=null；永不进入 context.items（只在 excluded.proposed 列出）；同种子幂等；不触发冲突标记；→ nf-project-memory-operation/1", project_memory_cmd.cmd_propose)
    p.add_argument("kind", metavar="KIND", help="记忆类型 fact|term|decision")
    p.add_argument("key", metavar="KEY", help="记忆键（小写字母开头 [a-z0-9_.-]）")
    p.add_argument("--value", required=True, metavar="TEXT", help="提议值（非空<=2000）")
    p.add_argument("--statement", required=True, metavar="TEXT", help="可读陈述（非空<=4000）")
    _mem_source_args(p, "（可选）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选提议人（具名 human；缺省 null）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now）")
    p.add_argument("--valid-from", dest="valid_from", default=None, metavar="ISO8601", help="可选生效起点")
    p.add_argument("--valid-until", dest="valid_until", default=None, metavar="ISO8601", help="可选失效终点")

    p = _mem_leaf("accept", "写：accept ENTRY --by NAME [--at ISO] [--source-path ... --pointer ... --quote ... [--digest]] → 仅 status=proposed 可 accept（其他 NF-PMEM-005 零写）；需具名 human --by 与真实可解析 source：proposed 已带 source 则 accept 时不可再给（重校验 digest/pointer/quote）；proposed 无 source 时必须在 accept 给全套 --source-path/--pointer/--quote；缺/坏 source NF-PMEM-001 零写；proposed→accepted，accepted_by/at=本次，history 追加 accept，再自动冲突扫描（同 key 不同 value → 双方 disputed+conflict_group）→ nf-project-memory-operation/1", project_memory_cmd.cmd_accept)
    p.add_argument("entry", metavar="ENTRY", help="条目 pme_<16hex> id 或路径")
    p.add_argument("--by", required=True, metavar="NAME", help="具名 human（如 alice 或 human:alice）")
    _mem_source_args(p, "（仅当条目无 source 时必填）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选接受时间（缺省 UTC now）")

    p = _mem_leaf("list", "只读零写：list [--kind fact|term|decision] [--status accepted|proposed|disputed|stale|superseded] [--key KEY] → 扫 <root>/project-memory/entries/*.json：每条 id/entry_path/kind/key/value/statement/status/valid_from/valid_until/accepted_by/conflict_group/state(valid|invalid|stale)/issues_count + summary；坏 JSON/被改条目标 invalid 不静默跳过 → nf-project-memory-list/1", project_memory_cmd.cmd_list)
    p.add_argument("--kind", default=None, help="按 kind 过滤")
    p.add_argument("--status", default=None, help="按 status 过滤")
    p.add_argument("--key", default=None, help="按 key 精确过滤")

    p = _mem_leaf("show", "只读零写：show ENTRY → 复算完整性并返回 entry（含 source/validity/accepted_by/at/supersedes/conflict_group/history/entry_digest）、state、issues、checks、verify_digest → nf-project-memory-show/1；invalid/被改 → NF-PMEM-003 exit3（不修复）；source 文件缺失/被改 → state=stale exit0 并明示（NF-PMEM-004 仅 verify/写操作）", project_memory_cmd.cmd_show)
    p.add_argument("entry", metavar="ENTRY", help="条目 pme_<16hex> id 或路径")

    p = _mem_leaf("search", "只读零写：search QUERY [--kind] [--status] [--key] → 在 key/value/statement/id 中大小写不敏感子串检索（key 精确/包含得分更高），返回命中行 + state/issues_count；含 proposed/disputed/stale/superseded（以 status 标注）；坏 JSON 条目如命中路径会以 state=invalid 标出不静默跳过 → nf-project-memory-search/1", project_memory_cmd.cmd_search)
    p.add_argument("query", metavar="QUERY", help="检索词（非空<=200）")
    p.add_argument("--kind", default=None, help="按 kind 过滤")
    p.add_argument("--status", default=None, help="按 status 过滤")
    p.add_argument("--key", default=None, help="按 key 精确过滤")

    p = _mem_leaf("conflict-check", "只读零写：conflict-check → 扫描同 key 的 accepted/disputed 条目：若存在 >1 个不同 value → conflicts[{key,conflict_group,entry_ids,values,flagged}]；已全部 disputed 且同 pmc_ 组则 flagged=true；未标冲突（accepted 并存）flagged=false 且 clean=false；invalid 坏 JSON 计数；→ nf-project-memory-conflict-check/1", project_memory_cmd.cmd_conflict_check)

    p = _mem_leaf("resolve", "写：resolve --winner ENTRY --by NAME --reason TEXT [--at ISO] → 仅 accepted|disputed 的 winner 可 resolve（proposed/stale/superseded → NF-PMEM-005；winner source stale → NF-PMEM-004）；必须存在同 key 冲突条目（同 conflict_group 或不同 value 的 accepted/disputed），否则 NF-PMEM-005 零写；winner→accepted（conflict_group=null，supersedes 追加败者 id，history 追加 resolve by/reason）；其余冲突条目→superseded（history 保留并追加 superseded 含 winner/reason）；具名 human --by 与 --reason 必填 → nf-project-memory-operation/1", project_memory_cmd.cmd_resolve)
    p.add_argument("--winner", required=True, metavar="ENTRY", help="胜出条目 pme_<16hex> id 或路径（须为 accepted|disputed）")
    p.add_argument("--by", required=True, metavar="NAME", help="具名 human（如 alice 或 human:alice）")
    p.add_argument("--reason", required=True, metavar="TEXT", help="解决理由（非空<=300；写 winner history.detail 与败者 detail）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="可选时间戳（缺省 UTC now）")

    p = _mem_leaf("refresh", "写：refresh [ENTRY] --at ISO → 扫描 accepted 条目：valid_until < at 的过期条目→stale（history expire，by system:refresh）+ source 缺失/被改/quote 不符→stale（history source_stale）；只标 stale 不删除；已 stale/disputed/proposed/superseded 不改；指定 ENTRY 只刷新该条；写前存储 invalid → NF-PMEM-003 零写；无变更 written=false → nf-project-memory-operation/1", project_memory_cmd.cmd_refresh)
    p.add_argument("entry", nargs="?", default=None, metavar="ENTRY", help="可选：只刷新该条目（pme_ id 或路径）；缺省全量 refresh")
    p.add_argument("--at", required=True, metavar="ISO8601", help="刷新基准时间（判断 valid_until < at 过期；缺省不取 now 以保证确定性）")

    p = _mem_leaf("revalidate", "写：revalidate ENTRY --by NAME --at ISO [--valid-until ISO] → 仅 status=stale 可 revalidate（其他 NF-PMEM-005）；具名 human 必填；重新校验 source（digest/pointer/quote 必须仍一致，否则 NF-PMEM-005 零写）；at 须 <= 有效 valid_until：已过期须用 --valid-until 延长（或省略有效期末尾=不限期），未到 valid_from 拒绝；通过后 stale→accepted（history revalidate by/at，保留原 accepted_by/at），并重新做同 key 冲突扫描 → nf-project-memory-operation/1", project_memory_cmd.cmd_revalidate)
    p.add_argument("entry", metavar="ENTRY", help="stale 条目 pme_<16hex> id 或路径")
    p.add_argument("--by", required=True, metavar="NAME", help="具名 human（如 alice 或 human:alice）")
    p.add_argument("--at", required=True, metavar="ISO8601", help="重新校验基准时间")
    p.add_argument("--valid-until", dest="valid_until", default=None, metavar="ISO8601", help="可选新的失效终点（延长有效期；须 >= --at 且 >= valid_from）")

    p = _mem_leaf("context", "只读零写 fail-closed：context [--as-of ISO] → 仅 status=accepted 且 source 仍可解析、valid_from<=as_of<=valid_until 的条目进入 items（每项 id/kind/key/value/statement/source{path,pointer,quote,digest}/valid_from/valid_until/accepted_by/accepted_at/entry_digest）；proposed/disputed/stale/superseded 及未生效(not_yet_valid)/已过期(expired) 全部排除并分列 excluded（带 reason）；context_digest=digest({schema,as_of,items,excluded})；存储被改 invalid → NF-PMEM-003 exit3；--as-of 缺省 now → nf-project-memory-context/1", project_memory_cmd.cmd_context)
    p.add_argument("--as-of", dest="as_of", default=None, metavar="ISO8601", help="上下文基准时间（缺省 UTC now；有效区间为闭区间 valid_from<=as_of<=valid_until）")

    p = _mem_leaf("verify", "只读零写 fail-closed：verify [ENTRY] [--expect-digest HEX64] → 无 ENTRY 校验全 store（store_digest），有 ENTRY 校验单条（entry_digest）：独立复算 closed schema/entry_digest/entry id 公式与文件名/history seq+状态机转移+by 人机制/accepted_by-at 与首个 add|accept 事件一致/conflict_group 派生与末条 conflict/accepted|disputed 的 source 文件 digest+pointer+quote 可解析（失效→stale）；全 store 检查同 key 不同值未标 conflict_not_flagged；--expect-digest 不符 → state=stale（唯一 expected_digest_mismatch）；全问题一次列全 → nf-project-memory-verify/1；valid exit0；invalid → NF-PMEM-003 exit3；stale → NF-PMEM-004 exit3；不修复不重建", project_memory_cmd.cmd_verify)
    p.add_argument("entry", nargs="?", default=None, metavar="ENTRY", help="可选：条目 pme_<16hex> id 或路径；缺省校验全 store")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：ENTRY 时为 entry_digest，全 store 时为 store_digest（在 verify 结果 target_digest）；不符 → state=stale NF-PMEM-004 exit3")

    # ---------------------------------------------------------------- context-budget (V7-58 context budget allocation)
    cbp = sub.add_parser("context-budget", help="V7-58 上下文预算分配（nf-context-budget/1）：plan|show|list|adjust|verify；按 sections（constraints/evidence/instructions/slots/history/optional, text, priority）以明文 nf_tokens_v1 确定性估算 token，生成每任务一份预算表（requested/allocated/used/dropped/status）；超预算先裁 optional 再 history/slots/instructions（同等级低 priority 先），constraints/evidence 受保护永不裁；预算容不下受保护段 → NF-CTB-005 budget_too_small 零写；裁剪报告列被裁 section/dropped/摘要/规则；adjust --budget / --section --tokens / --section --priority 重plan 并保留 history 旧设置；input/plan tamper/stale；纯 Python，未接 MCP/Studio", description="V7-58 上下文预算分配 nf-context-budget/1：每任务一份预算表、明文 token 估算、按优先级裁剪并报告裁了谁/多少/摘要、手工调预算/额度/优先级、预算不足明确报错、tamper/stale")
    _add_json_flag(cbp)
    cbp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（context-budgets/ 与 context-inputs/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    cbsub = cbp.add_subparsers(dest="context_budget_cmd", required=True, parser_class=NfParser)

    def _cb_leaf(name: str, help_text: str, func):
        pp = leaf(cbsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _cb_leaf("plan", "写：plan INPUT [--budget N] [--at ISO8601] → 读严格 JSON nf-context-input/1（task_id att_<16hex>，sections[{id,kind,priority,text,ref?}]）；把规范化输入副本写到 <root>/context-inputs/<task_id>.json，plan id=ctb_+digest({task_id,input_digest})[:16]；按明文 nf_tokens_v1 估算 tokens_requested 并确定性分配：先为 constraints+evidence（受保护）预留；若 total_budget 容不下 → NF-CTB-005 budget_too_small 零写不硬塞；超预算按 kind 等级 optional<history<slots<instructions、同等级 priority 升序、id 升序裁剪（constraints/evidence 永不裁），0=excluded、部分=trimmed（按 token 边界保留前缀+trimmed_preview）、全部保留=full；summary 汇总 requested/allocated/used/dropped/trimmed_ids/excluded_ids/budget_remaining/counts；每任务一份预算表（同 input 幂等 already）；同 input 不同 --budget 视为调整并追加 history；→ nf-context-budget-operation/1（含 plan/report/human）", context_budget_cmd.cmd_plan)
    p.add_argument("input", metavar="INPUT", help="nf-context-input/1 JSON 文件路径（真实任务 context sections；须严格 JSON 无浮点/重复键/BOM）")
    p.add_argument("--budget", default=None, metavar="N", help="总 token 预算（0..1000000 整数，不可负；缺省用 input.budget 或 200）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（缺省 now；固定可重放）")

    p = _cb_leaf("show", "只读零写：show PLAN → 读 ctb_<16hex> id 或路径，独立 verify 后返回 state(valid|invalid|stale)/total_budget/estimate/summary/sections（每段 requested/allocated/used/dropped/status/reason/trimmed_text/trimmed_preview/token_cap）/rules/history/plan/report/human；invalid → NF-CTB-003 exit3；stale（输入副本被改/缺失）只读返回 state=stale exit0 并明示；human 逐段列出 + 裁剪报告（被裁 section/dropped/摘要）+ 规则 → nf-context-budget-show/1", context_budget_cmd.cmd_show)
    p.add_argument("plan", metavar="PLAN", help="预算表 ctb_<16hex> id 或 context-budgets/<id>.json 路径")

    p = _cb_leaf("list", "只读零写：list → 扫 <root>/context-budgets/*.json，每行 plan_id/plan_path/task_id/total_budget/state(valid|invalid|stale)/valid/summary/issues_count/error；坏 JSON/被改条目标 invalid 不静默跳过 → nf-context-budget-list/1（含 lock 不计；list_digest）", context_budget_cmd.cmd_list)

    p = _cb_leaf("adjust", "写：adjust PLAN [--budget N] [--section ID [--tokens N] [--priority N]] [--expect-digest HEX64] [--at ISO8601] → 先复算完整性（invalid→NF-CTB-003；输入 stale 或 --expect-digest 不符→NF-CTB-004；均零写）；--budget 改总预算；--section 必须存在，--tokens 设该段额度上限 token_cap（0..1000000，0=额度 0）；--priority 改优先级（0..1000）；未知 section/负值/无任何调整→NF-CTB-001；按新设置重算分配并追加 history（保留旧 settings 与 changes from/to；旧条不改）；新预算容不下受保护段→NF-CTB-005 budget_too_small 零写；无变化 already=true 零写；写入后自检 verify valid → nf-context-budget-operation/1", context_budget_cmd.cmd_adjust)
    p.add_argument("plan", metavar="PLAN", help="预算表 ctb_<16hex> id 或路径")
    p.add_argument("--budget", default=None, metavar="N", help="新总预算（0..1000000 整数；调大增预算可恢复 full）")
    p.add_argument("--section", default=None, metavar="ID", help="要手工调的 section id（必须存在）")
    p.add_argument("--tokens", default=None, metavar="N", help="该 section 的额度上限 token_cap（0..1000000；与 --section 同用）")
    p.add_argument("--priority", default=None, metavar="N", help="该 section 的新优先级（0..1000；与 --section 同用；同 kind 等级内更低 priority 先裁）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 plan_digest 不符 → NF-CTB-004 exit3 零写")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（缺省 now）")

    p = _cb_leaf("verify", "只读零写 fail-closed：verify PLAN [--expect-digest HEX64] → 独立复算 closed schema/plan_digest/plan_id(task_id+input_digest)/estimate 明文口径/rules/逐 section 分配（从内嵌 text/kind/priority/token_cap 与 total_budget 重算 requested/allocated/used/dropped/status/reason/trimmed_text/trimmed_preview 并逐字段比对）/summary 总量/history seq+action+changes from-to 状态链+末条 settings==当前设置/输入副本 sha256 与内嵌 sections 一致（被改/缺失→stale）；--expect-digest 不符→stale（expected_digest_mismatch）；全部问题一次列全 → nf-context-budget-verify/1；valid exit0；invalid→NF-CTB-003 exit3；stale→NF-CTB-004 exit3；不修复不重建", context_budget_cmd.cmd_verify)
    p.add_argument("plan", metavar="PLAN", help="预算表 ctb_<16hex> id 或路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 plan_digest 不符 → state=stale NF-CTB-004 exit3")

    # ---------------------------------------------------------------- provider-trial (V7-59 multi-provider trial)
    ptp = sub.add_parser("provider-trial", help="V7-59 多 provider 对照试跑（nf-provider-trial/1）：record|show|list|compare|choose|verify；同一 task_id/slot_id/input_digest 对 >=2 个不同 provider 各记录一份 trial（provider/id,name,model?,version?；status done|failed；output{text?,structure?}|error；cost{input_tokens,output_tokens,total_tokens?,amount_micro?,currency?}；source_ref/source_digest/source_bytes；started_at?/duration_ms?；digest），只记录/对照不调用任何 provider/LLM/网络；compare/show 并排 columns/rows/长度/diff/状态/成本表（含 failed 已花成本）且 scoring=false/ranking=false 不评分不排名不自动选优、保留全部 trial；summary 按 provider 与总成本可回看；choose 需 --confirm+具名人类 --by+--reason，仅 done trial，把选中 trial 作为真实 V7-17 候选（source.kind=ai_task、ref=provider-trial:<id>:<trial>、digest=trial.digest）追加进同槽位且完整性通过的 slot-candidate-set（保留其他候选/trial，不调用 V7-17 select），同 trial 幂等；重复 provider/trial id 与冲突明确拒绝；verify 复算 trial_digest/id/trial digest/summary/history receipt/候选链接/来源工件，tamper→invalid、来源或候选区漂移→stale；纯 Python，未接 MCP/Studio", description="V7-59 多 provider 对照试跑 nf-provider-trial/1：同任务同输入 >=2 provider 试跑记录、并排事实不评分、成本照记含 failed、显式 choose 进真实 V7-17 候选区；纯 Python")
    _add_json_flag(ptp)
    ptp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（provider-trials/ 与 slot-candidate-sets/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    ptsub = ptp.add_subparsers(dest="provider_trial_cmd", required=True, parser_class=NfParser)

    def _pt_leaf(name: str, help_text: str, func):
        pp = leaf(ptsub, name, help_text, func)
        pp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return pp

    p = _pt_leaf("record", "写：record DRAFT → 读严格 JSON nf-provider-trial-draft/1 {task_id att_|st_<16hex>, slot_id, input_digest HEX64, trials[2..16]（id tr_..., provider{id,name,model?,version?}, status done|failed, output{text?,structure?}|error, cost{input_tokens,output_tokens,total_tokens?,amount_micro?,currency?}, started_at?, duration_ms?）}；>=2 个不同 provider.id、每 provider 恰一份、trial id 唯一；同 prt id=prt_+digest({task_id,slot_id,input_digest})[:16] 重复且内容相同幂等 already、内容不同 NF-PRT-006 冲突零写；record 逐 trial 把 provider 结果写成真实来源工件 provider-trials/sources/<prt>/<trial>.json（canonical JSON，sha256=source_digest/bytes），派生每 trial digest 与 trial_digest、summary（按 provider/总成本）；同 input 同 trial 内容幂等零写；不调任何 provider/LLM → nf-provider-trial-operation/1", provider_trial_cmd.cmd_record)
    p.add_argument("draft", metavar="DRAFT", help="nf-provider-trial-draft/1 严格 JSON 文件路径（无浮点/重复键/BOM）")

    p = _pt_leaf("show", "只读零写：show PTR → 读 prt_<16hex> id 或路径，独立 verify 后返回 state(valid|invalid|stale)/valid/stale/issues/checks/verify_digest/chosen_trial_id/history_count/summary；非 invalid 时含完整 doc 与 comparison（并排 columns/rows/cost_table/differences/text_diff，scoring=false/ranking=false）与 human；invalid → NF-PRT-003 exit3；stale（来源工件被改/缺失或候选区漂移）只读返回 state=stale exit0 并明示；不修复不重建", provider_trial_cmd.cmd_show)
    p.add_argument("record", metavar="PTR", help="provider-trial 记录 prt_<16hex> id 或 provider-trials/<id>.json 路径")

    p = _pt_leaf("list", "只读零写：list → 扫 <root>/provider-trials/*.json，每条 id/path/task_id/slot_id/input_digest/state(valid|invalid|stale)/valid/trial_count/done_count/failed_count/trial_digest/chosen_trial_id/history_count/providers/issues_count/error；坏 JSON/非普通文件/被改条目标 invalid 不静默跳过（invalid[] 另列）→ nf-provider-trial-list/1（含 list_digest）", provider_trial_cmd.cmd_list)

    p = _pt_leaf("compare", "只读零写：compare PTR [--expect-digest HEX64] → 并排事实（不评分/不排名/不自动选优、无分数/最优字段、全部 trial 保留）：columns 每 provider 一列（provider/model/version/status/output_kind/text/structure/summary/text_chars/text_bytes/text_lines/structure_fields/error/cost/source_ref/source_digest/digest）、rows 对齐事实（provider/model/version/status/长度/tokens/金额/币种，all_equal）、cost_table（含 failed 已花成本与 priced 标志）、status_counts、differences 逐对 fields+text_diff（difflib opcodes）、agreement_fields、summary；scoring=false/ranking=false；invalid → NF-PRT-003 exit3；stale 返回 state=stale + issues（外部来源/候选区漂移）；--expect-digest 不符 → state=stale；不写任何文件 → nf-provider-trial-compare/1", provider_trial_cmd.cmd_compare)
    p.add_argument("record", metavar="PTR", help="provider-trial 记录 prt_<16hex> id 或路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 trial_digest 不符 → state=stale（expected_digest_mismatch）")

    p = _pt_leaf("choose", "写：choose PTR TRIAL [--set SCS_ID] --confirm --by NAME --reason TEXT [--at ISO] [--expect-digest HEX64] [--expect-set-digest HEX64] → 先查人工闸（缺 --confirm/具名人类 --by/非空 --reason → NF-PRT-005 exit1 零写；机器/模型样身份拒绝）；读并 verify 记录（invalid→003、stale→004 零写）；TRIAL 必须存在且 status=done（failed 不可选 → NF-PRT-005 零写）；目标 V7-17 slot-candidate-set 必须完整性通过且 slot 匹配（slot.slot_id 相同；trial task_id 为 st_ 时还要求 slot.task_id 相同；--set 缺省自动发现唯一匹配 valid set，0 个→005、多个→001）；把 done trial 的真实候选（id=sc_prt_<16hex>_<trial>；source{kind:ai_task,ref:provider-trial:<prt>:<trial>,digest:trial.digest}；value/summary/notes）经 V7-17 add 追加（保留全部其他候选/其他 trial，不改 V7-17 selection/history；同 id/同 provenance 不同内容冲突→NF-PRT-006 零写）；追加 receipt{seq,trial_id,trial_digest,candidate_id,candidate_set_id,candidate_digest,by(human),at,reason,entry_digest}、chosen_trial_id=trial、重算 trial_digest；同 trial 且同 set 重复 choose 幂等 already 零写；choose 另一 trial 追加新候选与 receipt、旧候选/旧 receipt 保留；→ nf-provider-trial-choose/1（含 receipt/doc/candidate/human）", provider_trial_cmd.cmd_choose)
    p.add_argument("record", metavar="PTR", help="provider-trial 记录 prt_<16hex> id 或路径")
    p.add_argument("trial", metavar="TRIAL", help="要显式选入候选区的 done trial id（tr_...）")
    p.add_argument("--set", dest="set_id", default=None, metavar="SCS_ID", help="目标 V7-17 slot-candidate-set 的 scs_<16hex> id；缺省在 <root>/slot-candidate-sets 自动发现唯一同 slot 且完整性通过的集合")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：确认由具名人类把该 done trial 加入候选区（不自动选优）")
    p.add_argument("--by", default=None, metavar="NAME", help="具名人类操作者（非空 <=120；机器/模型样身份拒绝）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空选择原因（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（缺省 now；固定可重放）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 trial_digest 不符 → NF-PRT-004 exit3 零写")
    p.add_argument("--expect-set-digest", dest="expect_set_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与目标 V7-17 候选集合 set_digest 不符 → NF-PRT-004 exit3 零写")

    p = _pt_leaf("verify", "只读零写 fail-closed：verify PTR [--expect-digest HEX64] → 独立复算 closed schema/trial_digest/id 公式(prt_+digest({task_id,slot_id,input_digest})[:16])/>=2 不同 provider/逐 trial id+provider 唯一+digest+cost.total_tokens+status 对应 output/error/summary 按 provider 与总量复算/history seq+receipt entry_digest+trial_digest 链+chosen=末条/每 receipt 的 V7-17 候选链接（set 文件存在+id 匹配+_integrity_report 通过+candidate 存在且等于按 trial 复算的候选+source kind=ai_task/ref=provider-trial:<id>:<trial>/digest=trial.digest+slot 匹配）/source 工件字节 sha256+长度+内容==内嵌 trial（缺失/被改→stale）；--expect-digest 不符→stale；全部问题一次列全 → nf-provider-trial-verify/1；valid exit0；invalid→NF-PRT-003 exit3；stale→NF-PRT-004 exit3；不修复不重建", provider_trial_cmd.cmd_verify)
    p.add_argument("record", metavar="PTR", help="provider-trial 记录 prt_<16hex> id 或路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 trial_digest 不符 → state=stale NF-PRT-004 exit3")

    # ---------------------------------------------------------------- provider-http (V7-59/60 real OpenAI-compatible HTTP)
    php = sub.add_parser("provider-http", help="V7-59/60 真实 provider HTTP 适配器（nf-provider-http/1）：显式 --base-url 才发起 OpenAI-compatible POST /v1/chat/completions；api key 仅 env:VAR 引用并从环境读入内存，不打印/不落盘/错误脱敏；无内置生产端点", description="V7-59/60 真实 provider HTTP：provider-http chat --base-url URL --model MODEL (--messages JSON|@FILE|- | --message ROLE:TEXT ...) [--api-key-ref env:VAR]；真实请求本地/自建 mock 端点，返回 text/usage/finish_reason 或脱敏错误")
    _add_json_flag(php)
    phpsub = php.add_subparsers(dest="provider_http_cmd", required=True, parser_class=NfParser)

    def _php_leaf(name, help_text, func):
        pp = leaf(phpsub, name, help_text, func)
        return pp

    p = _php_leaf("chat", "真实网络请求（opt-in：只调用你显式给出的 --base-url；无内置生产端点）→ POST {base-url}/v1/chat/completions（base-url 以 /v1 结尾则 append /chat/completions；禁止 userinfo/query/fragment；仅 http/https；默认不跟随重定向，max_redirects=0）：--messages JSON 数组（1..200 项，role system|user|assistant|tool|developer，content 字符串或片段数组）或可重复 --message ROLE:TEXT（普通文本=user）二选一；--api-key-ref 只接受 env:VAR（值仅从环境读入 Authorization: Bearer，绝不回显/落盘）；--timeout/--max-bytes/--max-tokens/--temperature 显式控制；成功返回 nf-provider-http/1 {schema,ok:true,status,endpoint,model,response_model?,response_id?,text,finish_reason?,usage{input_tokens,output_tokens,total_tokens},error:null}；参数非法/缺 env key→NF-E-003，HTTP/网络/provider 错→NF-E-004（result 带脱敏 error{reason,message,provider_error}）；human/JSON 均不打印 secret", provider_http_cmd.cmd_chat)
    p.add_argument("--base-url", required=True, metavar="URL", help="OpenAI-compatible base URL（如 http://127.0.0.1:PORT 或 http://host/v1；仅 http/https；禁止 userinfo/query/fragment）")
    p.add_argument("--model", required=True, metavar="MODEL", help="模型名（1..200 非空字符串）")
    p.add_argument("--messages", default=None, metavar="JSON|@FILE|-", help="messages JSON 数组（内联 JSON、@文件、文件路径或 - stdin）；与 --message 二选一")
    p.add_argument("--message", action="append", default=None, metavar="ROLE:TEXT", help="可重复：便捷消息；普通文本=user，或 role:文本（role∈system|user|assistant|tool|developer）")
    p.add_argument("--api-key-ref", dest="api_key_ref", default=None, metavar="env:VAR", help="可选：环境变量引用名（仅 env:[A-Z_][A-Z0-9_]*；不接收明文 key；缺省不带 Authorization）")
    p.add_argument("--timeout", type=float, default=None, metavar="SEC", help="可选：超时秒数 (0,60]，缺省 10")
    p.add_argument("--max-bytes", dest="max_bytes", type=int, default=None, metavar="N", help="可选：响应体最大字节数（默认 1000000）")
    p.add_argument("--max-tokens", dest="max_tokens", type=int, default=None, metavar="N", help="可选：max_tokens 正整数")
    p.add_argument("--temperature", type=float, default=None, metavar="X", help="可选：0..2")

    # ---------------------------------------------------------------- cost-limit (V7-60 single-run cost limit)
    clp = sub.add_parser("cost-limit", help="V7-60 单次成本上限（nf-cost-ledger/1）：create|authorize|record|status|bill|raise|raise-limit|verify；生产单(order)级与任务级 token/amount_micro 预算；authorize 只读预检（allowed / denied 具明 which/kind/limit/used/remaining/projected/over_by/reason），record 记录实际 usage（含 failed 的 tokens+成本）累计 per-task/order totals，达到→limit_reached/超过→stopped+stop 说明，之后 authorize/record 一律拒绝零写；raise 需 --confirm+具名人类 --by+--reason 只提高既有额度并留 history 旧值，提高后 used<新 limit 恢复 active；status/bill 回看逐次 usage/subtotal/totals/remaining/overage/stop/history；verify 复算 ledger_digest/id/limits/usage entry_digest/totals/state/stop/history，tamper→invalid、--expect-digest 不符→stale；纯 Python，未接 Rust op/MCP/Studio/TUI", description="V7-60 单次成本上限 nf-cost-ledger/1：order/task 预算、authorize 预检、record 实际消耗含失败、达线停手说明+后续拒零写、bill 回看、raise 人工闸与 history、verify tamper/stale；纯 Python")
    _add_json_flag(clp)
    clp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（cost-ledgers/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    clsub = clp.add_subparsers(dest="cost_limit_cmd", required=True, parser_class=NfParser)

    def _cl_leaf(name: str, help_text: str, func):
        cp = leaf(clsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _cl_leaf("create", "写：create --order ORDER_ID --currency USD [--order-token-limit N] [--order-cost-limit N] [--task TASK ...] [--task-token-limit TASK=N ...] [--task-cost-limit TASK=N ...] [--by NAME] [--at ISO] → 创建 nf-cost-ledger/1（id=cst_+digest({order_id,currency})[:16]）；限额非负整数且至少一个非空；声明了任务限额/--task 时 limits.tasks 为已声明任务集（authorize/record 拒绝未知 task），未声明任何任务则订单级账本接受任意 att_|st_ 任务；同 order+currency 同限额重复 create 幂等 already，限额不同 NF-CST-007 冲突零写；非法/负值/非法 task id 零写 NF-CST-001 → nf-cost-create/1", cost_limit_cmd.cmd_create)
    p.add_argument("--order", required=True, metavar="ORDER_ID", help="生产单 id（po_[a-z0-9][a-z0-9-]{1,62}）")
    p.add_argument("--currency", required=True, metavar="CUR", help="3 位大写币种（如 USD）；一个账本一种 currency，amount_micro 为其微单位")
    p.add_argument("--order-token-limit", dest="order_token_limit", type=int, default=None, metavar="N", help="订单级 token 上限（非负整数）")
    p.add_argument("--order-cost-limit", dest="order_cost_limit", type=int, default=None, metavar="N", help="订单级费用上限（amount_micro 微单位，非负整数）")
    p.add_argument("--task", action="append", default=None, metavar="TASK", help="声明参与任务（att_|st_<16hex>，可重复）；声明后 authorize/record 仅接受已声明任务")
    p.add_argument("--task-token-limit", dest="task_token_limit", action="append", default=None, metavar="TASK=N", help="任务级 token 上限（可重复；并声明该任务）")
    p.add_argument("--task-cost-limit", dest="task_cost_limit", action="append", default=None, metavar="TASK=N", help="任务级费用上限 amount_micro（可重复；并声明该任务）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选 create 操作者（具名人类；缺省 system actor）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（缺省 now；固定可重放）")

    p = _cl_leaf("authorize", "只读零写预检：authorize LEDGER --task TASK [--estimated-tokens N] [--estimated-cost-micro M] [--at ISO] [--expect-digest HEX64] → 预计用量 + 已用 与 order 及该 task 的限额逐项比较：未超过剩余 → allowed（reason=within_limits；恰好等于 limit 仍 allowed，record 后达线停手）；超过 → denied（reason=projected_exceeds_limit），limit/breaches 逐条给 which/scope/task_id/kind/limit/used/remaining/estimated/projected/over_by/reason；账本非 active → denied already_stopped 并附现存 stop/breach；不写账本 → nf-cost-authorize/1（CLI denied → NF-CST-006 exit1，result 为完整 authorize 文档）", cost_limit_cmd.cmd_authorize)
    p.add_argument("ledger", metavar="LEDGER", help="成本账本 cst_<16hex> id 或 cost-ledgers/<id>.json 路径")
    p.add_argument("--task", required=True, metavar="TASK", help="任务 id（att_|st_<16hex>；订单级账本任意合法 id，声明式账本仅已声明任务）")
    p.add_argument("--estimated-tokens", dest="estimated_tokens", type=int, default=0, metavar="N", help="预计调用 tokens（tokens_in+tokens_out，非负整数，缺省 0）")
    p.add_argument("--estimated-cost-micro", dest="estimated_cost", type=int, default=0, metavar="M", help="预计调用费用（amount_micro 微单位，非负整数，缺省 0）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间（checked_at；缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 ledger_digest 不符 → NF-CST-004 stale 零写/拒绝")

    p = _cl_leaf("record", "写：record LEDGER --task TASK --purpose TEXT [--tokens-in N] [--tokens-out N] [--amount-micro M] [--status succeeded|failed] [--provider ID] [--ref TEXT] [--error TEXT] [--usage-id cus_...] [--at ISO] [--expect-digest HEX64] → 记录一次实际消耗（tokens=tokens_in+tokens_out；失败调用 failed 必带 error 且 tokens/成本照记；零消耗拒绝）；追加 usage{id,task_id,purpose,ref?,provider?,status,error?,tokens_in,tokens_out,tokens,amount_micro,at,entry_digest}，重算 totals/by_task；达到任一适用限额 → limit_reached（恰好）或 stopped（超额）并写 stop{which,scope,task_id,kind,limit,used,over_by,at,breaches,message}；已达线/已停止时 record 一律 NF-CST-006 零写；相同 --usage-id 同内容幂等 already，不同内容 NF-CST-007；写入前校验 invalid→003、stale→004 → nf-cost-record/1", cost_limit_cmd.cmd_record)
    p.add_argument("ledger", metavar="LEDGER", help="成本账本 cst_<16hex> id 或 cost-ledgers/<id>.json 路径")
    p.add_argument("--task", required=True, metavar="TASK", help="任务 id（att_|st_<16hex>）")
    p.add_argument("--purpose", required=True, metavar="TEXT", help="用途/阶段（如 outline / draft / trial:provider-a；非空<=120）")
    p.add_argument("--tokens-in", dest="tokens_in", type=int, default=0, metavar="N", help="输入 tokens（非负整数，缺省 0）")
    p.add_argument("--tokens-out", dest="tokens_out", type=int, default=0, metavar="N", help="输出 tokens（非负整数，缺省 0）")
    p.add_argument("--amount-micro", dest="amount_micro", type=int, default=0, metavar="M", help="实际费用（amount_micro 微单位，非负整数，缺省 0）")
    p.add_argument("--status", choices=["succeeded", "failed"], default="succeeded", help="调用结果（缺省 succeeded；failed 必带 --error 且成本照记）")
    p.add_argument("--provider", default=None, metavar="ID", help="可选 provider id（<=80）")
    p.add_argument("--ref", dest="ref", default=None, metavar="TEXT", help="可选来源引用（trial id / run id / 证据 ref，<=500）")
    p.add_argument("--error", default=None, metavar="TEXT", help="status=failed 时的非空错误（<=2000）；succeeded 不得带")
    p.add_argument("--usage-id", dest="usage_id", default=None, metavar="CUS_ID", help="可选幂等 usage id（cus_...）；同 id 同内容 already 零写，不同内容 NF-CST-007")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（缺省 now；固定可重放）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 ledger_digest 不符 → NF-CST-004 stale 零写")

    p = _cl_leaf("status", "只读零写：status LEDGER [--expect-digest HEX64] → 先 verify（invalid→NF-CST-003 exit3；stale→NF-CST-004 exit3），返回 nf-cost-status/1：state(active|limit_reached|stopped)/active/accepts_spend/stop/limits/totals/remaining/overage/by_task subtotal(limits/remaining/overage/effective_remaining/own_state/can_spend)/usage_count/failed_usage_count/history(create+raise 旧值 retention)/human/status_digest", cost_limit_cmd.cmd_status)
    p.add_argument("ledger", metavar="LEDGER", help="成本账本 cst_<16hex> id 或 cost-ledgers/<id>.json 路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 ledger_digest 不符 → NF-CST-004 stale")

    p = _cl_leaf("bill", "只读零写账单回看：bill LEDGER [--expect-digest HEX64] → 先 verify；返回 nf-cost-bill/1：usage 逐次明细（按入账顺序，含 failed 的 error+tokens+amount_micro+entry_digest）/by_task 每任务 subtotal（usage_count/failed_count/tokens_in/out/tokens/amount_micro/limits/remaining/overage/effective_remaining/own_state/can_spend）/totals/limits/remaining/overage/stop/history/human/bill_digest；无当前时间，同账本多次回看逐字节一致（bill_digest 相同）；invalid→003、stale→004", cost_limit_cmd.cmd_bill)
    p.add_argument("ledger", metavar="LEDGER", help="成本账本 cst_<16hex> id 或 cost-ledgers/<id>.json 路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 ledger_digest 不符 → NF-CST-004 stale")

    def _add_raise_args(pp):
        pp.add_argument("ledger", metavar="LEDGER", help="成本账本 cst_<16hex> id 或 cost-ledgers/<id>.json 路径")
        pp.add_argument("--order-token-limit", dest="order_token_limit", type=int, default=None, metavar="N", help="把既有订单 tokens 限额提高到 N（必须严格大于旧值）")
        pp.add_argument("--order-cost-limit", dest="order_cost_limit", type=int, default=None, metavar="N", help="把既有订单 amount_micro 限额提高到 N（必须严格大于旧值）")
        pp.add_argument("--task-token-limit", dest="task_token_limit", action="append", default=None, metavar="TASK=N", help="把既有任务 tokens 限额提高到 N（必须已声明且已配置，严格大于旧值）")
        pp.add_argument("--task-cost-limit", dest="task_cost_limit", action="append", default=None, metavar="TASK=N", help="把既有任务 amount_micro 限额提高到 N（必须已声明且已配置，严格大于旧值）")
        pp.add_argument("--confirm", action="store_true", help="必须显式给出：确认由具名人类提高成本限额")
        pp.add_argument("--by", default=None, metavar="NAME", help="具名人类操作者（非空<=120；机器/模型样身份拒绝）")
        pp.add_argument("--reason", default=None, metavar="TEXT", help="非空提高限额原因（<=1000）")
        pp.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（缺省 now；固定可重放）")
        pp.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 ledger_digest 不符 → NF-CST-004 stale 零写")

    raise_help = "写（人工闸）：raise LEDGER [--order-token-limit N] [--order-cost-limit N] [--task-token-limit TASK=N ...] [--task-cost-limit TASK=N ...] --confirm --by NAME --reason TEXT [--at ISO] [--expect-digest HEX64] → 缺 --confirm/具名人类 --by/非空 --reason 或机器样身份 → NF-CST-005 零写；只提高既有 order/task 限额且新值必须严格大于旧值（降低/不变/低于已用均拒绝 NF-CST-005；未配置/未声明任务 NF-CST-001）；追加 history{seq,action:raise,at,by(human),reason,changes[{scope,task_id,kind,from,to}],limits_before,limits_after,totals_at,state_before,state_after,entry_digest} 旧值保留；按新限额+当前 totals 重算：used<新 limit 恢复 active(resumed=true)，否则仍 limit_reached/stopped(resumed=false,still_stopped=true) 并更新 stop；写入前 invalid→003、stale→004 → nf-cost-raise/1（别名 raise-limit）"
    p = _cl_leaf("raise", raise_help, cost_limit_cmd.cmd_raise)
    _add_raise_args(p)
    p = _cl_leaf("raise-limit", raise_help, cost_limit_cmd.cmd_raise)
    _add_raise_args(p)

    p = _cl_leaf("verify", "只读零写 fail-closed：verify LEDGER [--expect-digest HEX64] → 独立复算 closed schema/ledger_digest/id 公式(cst_+digest({order_id,currency})[:16])/limits 非空与取值/逐 usage id 唯一+entry_digest+tokens=in+out+failed error 规则/totals 按 usage 重算/state+stop 由 limits+totals 重算/stop.at 为触发 usage 或 raise/history seq 连续+entry_digest+首条 create 其余 raise+limits_before/after 链+changes==diff+by(human for raise)+reason+totals_at 快照下 state_before/after 复算+末条 limits_after==limits；--expect-digest 不符→stale（expected_digest_mismatch）；全部问题一次列全 → nf-cost-verify/1；valid exit0；invalid→NF-CST-003 exit3；stale→NF-CST-004 exit3；不修复不重建", cost_limit_cmd.cmd_verify)
    p.add_argument("ledger", metavar="LEDGER", help="成本账本 cst_<16hex> id 或 cost-ledgers/<id>.json 路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 ledger_digest 不符 → state=stale NF-CST-004 exit3")

    # ---------------------------------------------------------------- handoff (V7-61 AI handoff continue)
    hlp = sub.add_parser("handoff", help="V7-61 AI 交接续跑（nf-handoff-pack/1）：export|show|list|brief|import|accept|resume|verify；export 从未完成 action chain（paused+cursor）只读导出便携 pack（state 原样字节+manifest sha256/bytes+pack_digest+自动派生 SBAR 已完成步骤/outputs/当前/blockers/next，可 --attach ROLE=PATH 附上下文）；import 到另一 root handoffs/<id>/ 先校完整包，状态 awaiting_acceptance，原 root 零改动，同 id 同内容幂等/异内容冲突，tamper/missing 零写；accept 需 --confirm+具名人类 --by+非空 --reason，accept 前 resume 拒；accept 后 resume 调 V7-55 action_chain.resume 从导入 cursor 只做下一步、不重跑已完成前序、原 chain history 保留并追加、record.history 追加；brief/show 看之前做过什么/当前/next；verify 复算 pack/record/work state tamper→invalid、--expect-digest 或 work state 漂移→stale；纯 Python，未接 Rust op/MCP/Studio/TUI", description="V7-61 AI 交接续跑 nf-handoff-pack/1：未完成 AI 任务便携导出+SBAR、校验导入新 root、awaiting、人工确认 accept、cursor 续跑不重跑、日志保留、brief/show、tamper/stale；纯 Python")
    _add_json_flag(hlp)
    hlp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（handoffs/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    hlsub = hlp.add_subparsers(dest="handoff_cmd", required=True, parser_class=NfParser)

    def _hl_leaf(name: str, help_text: str, func):
        cp = leaf(hlsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _hl_leaf("export", "只读导出：export CHAIN --out DIR [--root ROOT] [--by NAME] [--at ISO] [--attach ROLE=PATH ...] → 从来源 root 的未完成 action chain（paused 且 cursor 指向 ready 步；completed/failed 拒绝 NF-HND-007）原样复制 state/action-chains/<acl>.json 字节 + 可选上下文原样字节；生成 handoff.json：nf-handoff-pack/1 {schema,id(hfp_+digest(source+files)[:16]),created_at,by,source{kind,chain_id,chain_digest},task{...},sbar{situation,background.completed[已完成步骤 id/type/attempt/input_digest/output_digest/output_summary],assessment{status,cursor,current_step,remaining_count,blockers,open_questions,blocking_questions,contexts},recommendation},files[{path,role,sha256,bytes}],manifest_digest,pack_digest}；来源 root 零改动；出目录已存在同一有效包→already，否则 NF-HND-006 零写 → nf-handoff-export/1", handoff_cmd.cmd_export)
    p.add_argument("chain", metavar="CHAIN", help="来源 action chain acl_<16hex> id 或相对/绝对路径（在 --root 内）")
    p.add_argument("--out", required=True, metavar="DIR", help="交接包输出目录（新目录或空目录；已存在同一有效 pack 时幂等 already）")
    p.add_argument("--by", default="agent:relay", metavar="NAME", help="导出者/交接人（非空<=120；缺省 agent:relay；可为人或 agent）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（created_at；缺省 now）")
    p.add_argument("--attach", action="append", default=None, metavar="ROLE=PATH", help="可选附加真实上下文原样字节（可重复；ROLE 小写 [a-z][a-z0-9_]{0,31}，如 clarification_context=...；放进 context/<role>/<basename>）")

    p = _hl_leaf("show", "只读零写：show TARGET [--expect-digest HEX64] → TARGET 为导入 handoff id（--root 下）、交接包目录/handoff.json、或 record.json；先 fail-closed verify（invalid→NF-HND-003；stale→NF-HND-004）；返回 nf-handoff-show/1：source/task/sbar（按当前 work state 实时派生：已完成步骤+outputs/current/blockers/next）/files/state/steps/chain_history/record_history/acceptance/human/show_digest", handoff_cmd.cmd_show)
    p.add_argument("target", metavar="TARGET", help="hfp_<16hex> 导入 id（配 --root）或交接包目录/handoff.json/record.json 路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 pack_digest（pack）或 record_digest（imported）不符 → stale NF-HND-004")

    p = _hl_leaf("list", "只读零写：list [--root ROOT] → 列出 --root/handoffs/*/record.json：nf-handoff-list/1 {handoffs[{id,status,source_kind,title,task_ref,chain_status,cursor,total_steps,done,pack_digest,record_digest,imported_at,history_count,accepted_by}],count,invalid[{id,path,reason}],human,list_digest}；坏 record 收进 invalid 不静默跳过", handoff_cmd.cmd_list)

    p = _hl_leaf("brief", "只读零写交接简报：brief TARGET [--expect-digest HEX64] → 先 verify（invalid→NF-HND-003；stale→NF-HND-004）；返回 nf-handoff-brief/1：source/task/sbar（之前做过什么：background.completed 逐 done 步骤 seq/name/type/input_digest/output_digest/output_summary；assessment.blockers/open_questions/blocking_questions/current_step；recommendation=下一步）/progress{cursor,total_steps,done,remaining,chain_status}/steps/blockers/next/acceptance/history_counts/can_resume/human（逐行 done/current/blockers/next/acceptance）/brief_digest", handoff_cmd.cmd_brief)
    p.add_argument("target", metavar="TARGET", help="hfp_<16hex> 导入 id（配 --root）或交接包目录/handoff.json/record.json 路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：不符 → stale NF-HND-004")

    p = _hl_leaf("import", "写（仅新 root）：import PACK --root NEWROOT [--at ISO] [--by NAME] → 先校验整包（handoff.json closed schema/files sha256+bytes/counts/no-extra/pack_digest/manifest_digest/id/state 语义/SBAR 复算）失败→NF-HND-003 零写、缺失/坏 JSON→NF-HND-002 零写；把 pack 快照复制到 NEWROOT/handoffs/<id>/pack/ 与可续跑 work 副本 work/，写 record.json（nf-handoff-import-record/1：status=awaiting_acceptance，accepted_by/at/reason=null，history=[import]，state_digests，record_digest）；原 root 零字节改动；同 id 同 pack_digest 且有效→already 幂等零写；同 id 异内容→NF-HND-006 零写 → nf-handoff-import/1", handoff_cmd.cmd_import)
    p.add_argument("pack", metavar="PACK", help="交接包目录或 handoff.json 路径")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（imported_at；缺省 now）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选导入记录人（缺省 system: nf handoff import）")

    p = _hl_leaf("accept", "写（人工闸）：accept HANDOFF --confirm --by NAME --reason TEXT [--at ISO] [--expect-digest HEX64] → 必须显式 --confirm + 具名人类 --by（拒绝机器/模型/自动样身份）+ 非空 --reason；accept 前先 verify（invalid→NF-HND-003；stale→NF-HND-004 零写）；仅 awaiting_acceptance 可 accept；追加 history{seq,action:accept,at,by(human),confirm:true,reason,status_before:awaiting_acceptance,status_after:accepted,state_digests,chain_digest_after,entry_digest} 旧事件保留；记录 accepted_by/accepted_at/reason 并重签 record_digest；不改 work state；同人同 reason 重复 accept→already，否则 NF-HND-005 零写 → nf-handoff-accept/1（accept 前 resume/step 一律 NF-HND-005 零写）", handoff_cmd.cmd_accept)
    p.add_argument("handoff", metavar="HANDOFF", help="导入的 handoff id hfp_<16hex>")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：确认由具名人类接受交接并在之后续跑")
    p.add_argument("--by", default=None, metavar="NAME", help="具名人类操作者（非空<=120；机器/模型样身份拒绝）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空接受原因（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（accepted_at；缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 record_digest 不符 → NF-HND-004 stale 零写")

    p = _hl_leaf("resume", "写（人工确认后）：resume HANDOFF [--step SEQ|STEP_ID] [--by NAME] [--at ISO] [--expect-digest HEX64] → 先 verify（invalid→NF-HND-003；stale→NF-HND-004 零写）；仅 status=accepted 可 resume（awaiting_acceptance→NF-HND-005 零写；completed→NF-HND-005）；调用 V7-55 action_chain.resume 从导入 work chain 的 cursor 当前 ready 步只执行下一步（--step 只能指当前步，否则 NF-HND-005），不重跑已完成前序；原 chain history 保留并追加 step 事件；record.history 追加 resume{seq,action:resume,step,cursor_before/after,status_before/after,chain_digest_before/after,state_digests,by,at,entry_digest}、更新 state_digests/chain_digest/record_digest；不清空日志 → nf-handoff-resume/1（含 step/next/record/实时 sbar）", handoff_cmd.cmd_resume)
    p.add_argument("handoff", metavar="HANDOFF", help="已 accept 的导入 handoff id hfp_<16hex>")
    p.add_argument("--step", dest="step_ref", default=None, metavar="REF", help="可选当前步 seq 或 acs_ id；只能指 cursor 当前步（不可越步/不可重跑已完成前序，NF-HND-005）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选续跑执行者（缺省 agent:handoff）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间 YYYY-MM-DDTHH:MM:SSZ（缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 record_digest 不符 → NF-HND-004 stale 零写")

    p = _hl_leaf("verify", "只读零写 fail-closed：verify TARGET [--expect-digest HEX64] → 复算 pack（closed schema/pack_digest/manifest_digest/id=公式/files sha256+bytes+counts+无额外文件/state action-chain 语义/state 必须未完成/SBAR 由 state+context 复算/task/source）或导入 record（record_digest/pack 快照/record与pack一致/history seq+entry_digest+import→accept→resume 状态链+state_digests 衔接/acceptance 人工闸/work 文件 sha+bytes 与 record.state_digests/无额外 work 文件/work action chain 语义与 cursor 一致）；--expect-digest 不符或 work state 相对 record 漂移→stale（expected_digest_mismatch/state_digest_mismatch）；其余篡改→invalid；全部问题列全 → nf-handoff-verify/1；valid exit0；invalid→NF-HND-003 exit3；stale→NF-HND-004 exit3；不修复不重建", handoff_cmd.cmd_verify)
    p.add_argument("target", metavar="TARGET", help="交接包目录/handoff.json 或 hfp_<16hex> 导入 id（配 --root）/record.json")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发前置条件：与当前 pack_digest/record_digest 不符 → state=stale NF-HND-004 exit3")

    # ---------------------------------------------------------------- permission (V7-62)
    plp = sub.add_parser("permission", help="V7-62 权限升级请求（nf-permission-request/1 + grants/audit）：request|show|list|approve|deny|revoke|execute|audit|verify；AI/agent 对未授予的写操作只能 request（requester/op=write/class/targets[]/reason/scope once|class，可选 payload_digest），状态 pending 零写受保护资源；approve/deny 必须 --confirm+具名人类 --by+非空 --reason，requester 自批/机器身份拒，deny 无 grant，批准不得宽于请求（once 不可批 class、class 必须 --expires-at、allowed_targets 为请求 targets 子集），class 可缩窄；revoke 撤销 approved grant；execute 受保护写前检查有效 grant（class+target+payload_digest+时间窗），未批/denied/used/expired/revoked/越界一律拒且受保护资源零写但追加 execute_denied 审计；once 首次成功即消耗第二次拒、class 在 allowed_targets+expires_at 内可多次；request/approve/deny/revoke/execute_success/execute_denied 每次留审计（actor/at/reason/request_digest/grant_digest），request.history+uses 逐条摘要链，verify 复算 tamper→invalid、expect-digest→stale；纯 Python，未接 Rust op/MCP/Studio/TUI", description="V7-62 权限升级请求：AI 只发明确申请、人类确认批准/驳回、once/class+targets+expiry 有限授权、execute 强校验零写、使用消耗、审计留痕、tamper/stale；纯 Python")
    _add_json_flag(plp)
    plp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（permission-* 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    plsub = plp.add_subparsers(dest="permission_cmd", required=True, parser_class=NfParser)

    def _pm_leaf(name: str, help_text: str, func):
        cp = leaf(plsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _pm_leaf("request", "写（AI 申请）：request --agent NAME --op write --class CLASS --target REF ... --reason TEXT --scope once|class [--payload-digest HEX64] [--at ISO] → 明确申请：requester/agent、动作 class、目标 targets（非空安全 root 相对引用）、目的 reason、请求范围 once|class；状态 pending；只写 permission-requests/<prq>+audit，绝不触碰受保护资源；同参数同 at 幂等 already；非法输入 NF-PRM-001 零写 → nf-permission-request-result/1", permission_request_cmd.cmd_request)
    p.add_argument("--agent", default=None, metavar="NAME", help="申请者 agent id（必填，如 agent:writer）")
    p.add_argument("--op", default="write", metavar="OP", help="操作类型（仅支持 write）")
    p.add_argument("--class", dest="action_class", default=None, metavar="CLASS", help="动作类别（^[a-z][a-z0-9_]{1,63}$，必填）")
    p.add_argument("--target", dest="targets", action="append", default=None, metavar="REF", help="要碰的目标对象（安全 root 相对引用；可重复，至少一个）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="申请目的/理由（必填 <=1000）")
    p.add_argument("--scope", default=None, choices=["once", "class"], help="请求授权范围 once|class（必填）")
    p.add_argument("--payload-digest", dest="payload_digest", default=None, metavar="HEX64", help="可选：预承诺 execute payload 的 canonical sha256")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（缺省 now）")

    p = _pm_leaf("show", "只读：show REQUEST [--at ISO] [--expect-digest HEX64] → 先 fail-closed verify（invalid→003；stale→004）；返回 nf-permission-show/1：request/decision/grant/uses/history/effective_status（approved 且 at>=expires_at 时为 expired）/audit_entries/show_digest", permission_request_cmd.cmd_show)
    p.add_argument("request", metavar="REQUEST", help="权限申请 id prq_<16hex>")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间（计算 effective_status；缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 request_digest 不符→stale NF-PRM-004")

    p = _pm_leaf("list", "只读：list [--at ISO] → 列出 permission-requests/*.json：nf-permission-list/1 {requests[{id,requester,action_class,targets,requested_scope,status,effective_status,grant_id,grant_status,uses_count,created_at,request_digest}],count,invalid[{id,path,reason}],human,list_digest}；坏申请/失配 grant 收进 invalid 不静默跳过", permission_request_cmd.cmd_list)
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC 时间（计算 effective_status；缺省 now）")

    p = _pm_leaf("approve", "写（人工闸）：approve REQUEST --confirm --by NAME --reason TEXT [--scope once|class] [--class CLASS] [--allow-target REF ...] [--expires-at ISO] [--at ISO] [--expect-digest HEX64] → 必须显式 --confirm + 具名人类 --by（拒绝机器/模型/自动样身份与 requester 本人自批）+ 非空 --reason；仅 pending；批准范围不得宽于请求（requested once 不能批 class；allowed_class 必须等于请求 class；allowed_targets 必须为请求 targets 的非空精确子集，无通配符）；class 必须 --expires-at 且晚于 --at；写 permission-grants/<pgr>（scope/class/allowed_targets/expires_at/status active/uses_count 0）+ request status approved/decision + history/audit 重签 → nf-permission-decision/1", permission_request_cmd.cmd_approve)
    p.add_argument("request", metavar="REQUEST", help="权限申请 id prq_<16hex>")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：具名人类确认该决定")
    p.add_argument("--by", default=None, metavar="NAME", help="具名人类操作者（非空<=120；机器/模型/自动身份拒绝）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空批准原因（<=1000）")
    p.add_argument("--scope", default=None, choices=["once", "class"], help="批准范围（缺省=请求范围；class 请求可缩窄为 once；once 请求不可放宽为 class）")
    p.add_argument("--class", dest="allowed_class", default=None, metavar="CLASS", help="允许的 class（缺省=请求 class；必须等于请求 class）")
    p.add_argument("--allow-target", dest="allow_targets", action="append", default=None, metavar="REF", help="允许的目标（可重复；缺省=请求全部 targets；必须为请求 targets 的非空子集）")
    p.add_argument("--expires-at", dest="expires_at", default=None, metavar="ISO8601", help="授权到期时间（UTC；scope=class 必填且晚于 --at；once 可选）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（决定时间；缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 request_digest 不符→stale NF-PRM-004 零写")

    p = _pm_leaf("deny", "写（人工闸）：deny REQUEST --confirm --by NAME --reason TEXT [--at ISO] [--expect-digest HEX64] → 必须显式 --confirm + 具名人类 --by（拒绝机器身份/自决）+ 非空 --reason；仅 pending；status=denied + decision{outcome:denied,...}；不产生任何 grant；execute 之后拒且审计 → nf-permission-decision/1", permission_request_cmd.cmd_deny)
    p.add_argument("request", metavar="REQUEST", help="权限申请 id prq_<16hex>")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：具名人类确认驳回")
    p.add_argument("--by", default=None, metavar="NAME", help="具名人类操作者（非空<=120；机器/模型/自动身份拒绝）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空驳回原因（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（决定时间；缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 request_digest 不符→stale NF-PRM-004 零写")

    p = _pm_leaf("revoke", "写：revoke REQUEST --by NAME --reason TEXT [--at ISO] [--expect-digest HEX64] → 仅 approved 可撤销；写 request status=revoked/revoked{by,at,reason} + grant status=revoked + history/audit（保留既有 uses/history）；之后 execute 一律拒绝零写并审计 → nf-permission-decision/1", permission_request_cmd.cmd_revoke)
    p.add_argument("request", metavar="REQUEST", help="已批准的权限申请 id prq_<16hex>")
    p.add_argument("--by", default=None, metavar="NAME", help="撤销操作者（缺省 agent:permission）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空撤销原因（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 request_digest 不符→stale NF-PRM-004 零写")

    p = _pm_leaf("execute", "写（受保护）：execute REQUEST --target REF --value JSON [--by NAME] [--class CLASS] [--at ISO] [--expect-digest HEX64] → 受保护写操作前检查有效 grant：request 必须 approved、grant active、目标在 allowed_targets、操作 class 匹配 grant.action_class、payload sha256 匹配请求 payload_digest（若已承诺）、at 在 [approval.at, expires_at) 内；pending/denied/used/expired/revoked/越界/无请求→NF-PRM-007 且受保护资源零字节改动，但追加 execute_denied 审计+history（expired 同时标记 grant/request expired）；成功写 permission-protected/<target>.json（revision+1, content_digest）+ uses+history+audit；once 用一次即消耗（status=used），第二次拒；class 在有效期内可多次；→ nf-permission-execute/1", permission_request_cmd.cmd_execute)
    p.add_argument("request", metavar="REQUEST", help="权限申请 id prq_<16hex>")
    p.add_argument("--target", required=True, metavar="REF", help="本次要写的受保护对象（必须已在 grant allowed_targets 内）")
    p.add_argument("--value", required=True, metavar="JSON", help="写入 payload（严格 JSON，禁浮点）")
    p.add_argument("--by", default=None, metavar="NAME", help="执行者（缺省 agent:executor）")
    p.add_argument("--class", dest="action_class", default=None, metavar="CLASS", help="可选：本次操作声明的动作 class（缺省=请求 class；与 grant class 不符即 class_mismatch 拒）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（执行时间，用于时间窗判断；缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 request_digest 不符→stale NF-PRM-004 零写")

    p = _pm_leaf("audit", "只读：audit [--request REQUEST] → 先 verify（invalid→003）；返回 nf-permission-audit-view/1：全部或按 request 过滤的 entries（每次 request/approve/deny/revoke/execute_success/execute_denied 含 actor/at/reason/request_id/request_digest/grant_id/grant_digest/action_class/targets/detail/prev_digest/entry_digest）、count/total_count/head_digest/audit_digest/human/view_digest", permission_request_cmd.cmd_audit)
    p.add_argument("--request", dest="request_id", default=None, metavar="REQUEST", help="可选：只列该 prq_ id 的审计条目")

    p = _pm_leaf("verify", "只读零写 fail-closed：verify [REQUEST] [--expect-digest HEX64] → 独立复算全部或指定 request：closed schema/request id 公式/request_digest/grant id 公式/grant_digest/decision 人工闸（confirm+human 且非本人/非机器）/grant 绑定不宽于请求/uses+history 链与状态机/audit 链 seq+prev+entry_digest+audit_digest+head/audit 与 request.history 逐条及最新 request_digest+grant_digest 快照/resource content_digest+revision+use 链；tamper→invalid NF-PRM-003；--expect-digest 不符→stale NF-PRM-004；不修复不重建 → nf-permission-verify/1", permission_request_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="REQUEST", help="可选：只校验指定 prq_<16hex>（缺省校验全部）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 request_digest 不符→state=stale NF-PRM-004 exit3")

    # ---------------------------------------------------------------- collab-edit (V7-63)
    cep = sub.add_parser("collab-edit", help="V7-63 人机协作编辑（nf-collab-edit/1）：create|show|list|edit|ai-edit|rollback|accept|verify；真源 base 与 AI 候选 working 分离，show 并排 base/working+段落 diff+逐段 attribution；具名 human --by 可改 AI 候选段，AI --agent 编辑同样署名 revision{seq,id,paragraph_id,actor{kind ai|human,id},at,reason,op edit|rollback,before,after,before_digest,after_digest,rollback_to}；接受前真源字节不变；accept 必须 --confirm+具名人类 --by+非空 --reason 才把 working 写入真实 source 并记 accepted_digest；接受后编辑/回退拒绝 006；外部改真源→stale 004 拒覆盖不自动 merge；rollback 整段回 base 或 prior revision 恢复精确文字/digest、只影响该段、追加 rollback revision+history 不删、可再编辑；verify 复算 closed schema/id/edit_digest/base/revisions/rollback 目标/working/attribution/history/accept/source，tamper→invalid 003，expect-digest 不符→stale 004；纯 Python，未接 Rust op / MCP / Studio / TUI", description="V7-63 人机协作编辑：候选与正文并排、双方编辑有来源署名、接受闸写真实源、整段回退留史、tamper/stale；纯 Python")
    _add_json_flag(cep)
    cep.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（collab-edits/ 与 source/candidate 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home）")
    cesub = cep.add_subparsers(dest="collab_edit_cmd", required=True, parser_class=NfParser)

    def _ce_leaf(name, help_text, func, aliases=None):
        cp = leaf(cesub, name, help_text, func, aliases=aliases or ())
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _ce_leaf("create", "写（AI 起草）：create --source REF --candidate REF --task TASK --slot SLOT --agent agent:<id> [--at ISO] → 读真实 source 按空行分段作 base（base_digest=sha256(source bytes)），AI 候选按同段数初始化 working（段落 p1..pN 对齐），initial_actor=agent；写 collab-edits/<ced_id>.json（status=editing，revisions=[]，history[create]，每段 attribution=initial AI draft）绝不动 source；id=ced_+digest(task,slot,source,base_digest,candidate_digest,agent,created_at)[:16]；同参数同 at 幂等 already；同 id 异内容 006；非法输入 001 零写 → nf-collab-edit-result/1", collab_edit_cmd.cmd_create)
    p.add_argument("--source", default=None, metavar="REF", help="真源文档安全 root 相对路径（如 collab-sources/brief.md；必须存在、UTF-8/LF、非空、无首尾/连续空行）")
    p.add_argument("--candidate", default=None, metavar="REF", help="AI 起草候选文档安全 root 相对路径（如 collab-candidates/brief.ai.md；段落数必须与真源一致）")
    p.add_argument("--task", dest="task_id", default=None, metavar="TASK", help="任务 id（非空<=120）")
    p.add_argument("--slot", dest="slot_id", default=None, metavar="SLOT", help="槽位 id（非空<=120）")
    p.add_argument("--agent", default=None, metavar="AGENT", help="初始 AI 起草者 agent:<小写字母数字._->（不能 human）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（created_at；缺省 now）")

    p = _ce_leaf("show", "只读 fail-closed：show COLLAB [--expect-digest HEX64] → 先 verify（invalid→NF-CED-003；stale→NF-CED-004）；返回 nf-collab-edit-show/1：base/working 并排段落 paragraphs[{paragraph_id,base,working,changed,base_digest,current_digest}]、diff{changed,unchanged,entries[{paragraph_id,changed,unified}]}、attribution 逐段{last_actor,last_seq,last_op,contributors,human_edited,ai_edited,changed_from_base,base/current_digest}、revisions、history、accept、source_digest、edit_digest、human 并排名单、show_digest", collab_edit_cmd.cmd_show)
    p.add_argument("collab", metavar="COLLAB", help="协作记录 id ced_<16hex>（--root/collab-edits/<id>.json）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 edit_digest 不符→stale NF-CED-004")

    p = _ce_leaf("list", "只读：list → 列出 --root/collab-edits/*.json → nf-collab-edit-list/1 {collabs[{id,task_id,slot_id,source_path,status,base_digest,edit_digest,paragraphs,revisions,changed_paragraphs,human_edited,ai_edited,acceptance}],count,invalid[{id,path,reason}],stale[{id,path,reason}],human,list_digest}；坏记录/被篡改进 invalid、真源被外部改动进 stale，不静默跳过", collab_edit_cmd.cmd_list)

    p = _ce_leaf("edit", "写（具名人类）：edit COLLAB --paragraph pN --by human:<name> --text TEXT --reason TEXT [--at ISO] [--expect-digest HEX64] → 先 verify（tamper 003 / stale 004 零写）；仅 editing（accepted→006）；--by 机器/模型/agent 身份拒 005；人类可编辑 AI 候选任意段（含清空空文本、与原文相同也记事件）；生成 revision{seq,id,paragraph_id,actor{kind:human,id:human:<name>},at,reason,op:edit,before,after,before_digest,after_digest,rollback_to:null}，working 更新，attribution 实时重算（last_actor=human、contributors 保留 AI+human），追加 history(edit) 并重签 edit_digest；绝不写 source → nf-collab-edit-result/1", collab_edit_cmd.cmd_edit)
    p.add_argument("collab", metavar="COLLAB", help="协作记录 id ced_<16hex>")
    p.add_argument("--paragraph", default=None, metavar="pN", help="目标段落 p1..pN（必须存在，否则 NF-CED-007）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类编辑者 human:<name> 或 <name>（机器/模型/agent 身份拒 NF-CED-005）")
    p.add_argument("--text", default=None, metavar="TEXT", help="整段新文本（允许空字符串=显式清空；禁 CR/NUL/连续空行；<=20000）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空编辑原因（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 edit_digest 不符→NF-CED-004 零写")

    p = _ce_leaf("ai-edit", "写（AI 编辑）：ai-edit COLLAB --paragraph pN --agent agent:<id> --text TEXT --reason TEXT [--at ISO] [--expect-digest HEX64] → 与 edit 同一闸/同一 revision 结构，actor{kind:ai,id:agent:<id>} 署名；attribution last_actor=agent、ai_edited=true、contributors 保留历史参与者；--agent 使用 human 身份→NF-CED-005（AI 不能冒充 human）；仅 editing；绝不写 source → nf-collab-edit-result/1", collab_edit_cmd.cmd_ai_edit)
    p.add_argument("collab", metavar="COLLAB", help="协作记录 id ced_<16hex>")
    p.add_argument("--paragraph", default=None, metavar="pN", help="目标段落 p1..pN（必须存在，否则 NF-CED-007）")
    p.add_argument("--agent", default=None, metavar="AGENT", help="AI 编辑者 agent:<小写字母数字._->（不能 human）")
    p.add_argument("--text", default=None, metavar="TEXT", help="整段新文本（允许空字符串；禁 CR/NUL/连续空行；<=20000）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空编辑原因（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 edit_digest 不符→NF-CED-004 零写")

    p = _ce_leaf("rollback", "写（具名人类整段回退）：rollback COLLAB --paragraph pN --to base|revision:<seq> --by human:<name> --reason TEXT [--at ISO] [--expect-digest HEX64]（别名 rollback-paragraph）→ 先 verify；仅 editing；--by 必须具名人类；把该段恢复到 base 原文或指定 prior revision 的 after 精确文字/digest，其他段原样；追加 op:rollback revision（含 rollback_to{kind:base|revision,seq}、before/after/digests、actor/at/reason）与 history，不删除任何既有 revision/history；可继续 edit/ai-edit；同样不写 source → nf-collab-edit-result/1", collab_edit_cmd.cmd_rollback, aliases=["rollback-paragraph"])
    p.add_argument("collab", metavar="COLLAB", help="协作记录 id ced_<16hex>")
    p.add_argument("--paragraph", default=None, metavar="pN", help="目标段落 p1..pN")
    p.add_argument("--to", default=None, metavar="TARGET", help="回退目标：base 或 revision:<seq>（该段之前某条 revision 的序号；不存在/属于他段→NF-CED-007）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类回退者（机器/模型/agent 身份拒 NF-CED-005）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空回退原因（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 edit_digest 不符→NF-CED-004 零写")

    p = _ce_leaf("accept", "写（人工闸，唯一写真源操作）：accept COLLAB --confirm --by human:<name> --reason TEXT [--at ISO] [--expect-digest HEX64] → 先 verify（invalid 003 / stale 004 零写）；必须显式 --confirm + 具名人类 --by（拒机器/模型/自动样身份）+ 非空 --reason（缺/机器 by/空 reason→NF-CED-005 零写）；仅 editing（accepted→006）；accept 前真源字节/digest 与 base_digest 不符→NF-CED-004 stale 拒覆盖不自动 merge；成功把 working 按段落以空行 join 的字节写入真实 source，记录 accept{by{kind:human,id:human:<name>,name},at,reason,confirm:true,accepted_digest}、status=accepted，追加 history(accept)，重签 edit_digest；返回 source_written=true/accepted_digest/source_digest → nf-collab-edit-result/1", collab_edit_cmd.cmd_accept)
    p.add_argument("collab", metavar="COLLAB", help="协作记录 id ced_<16hex>")
    p.add_argument("--confirm", action="store_true", help="必须显式给出：确认由具名人类把 working 接受写入真实 source")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类接受者 human:<name> 或 <name>（机器/模型/agent 身份拒 NF-CED-005）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空接受原因（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（accept.at；缺省 now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 edit_digest 不符→NF-CED-004 零写")

    p = _ce_leaf("verify", "只读零写 fail-closed：verify [COLLAB] [--expect-digest HEX64] → 独立复算全部或指定记录：closed schema/id 公式/edit_digest/base 由 base 段落重算摘要/revisions seq+id 公式+actor 身份（human:*/agent:*）+before/after 摘要+before 链+op/rollback_to 回退目标精确匹配+after 链/working==base+revisions 终态/attribution 逐段由 base+revisions 重算/initial_actor 身份/history seq+prev_digest+entry_digest+create/edit|rollback/accept 逐条/accept confirm=true+具名 human+非空 reason+accepted_digest==working 字节/真实 source 摘要（editing 不符→stale source_changed/missing；accepted 不符→invalid accepted_source_mismatch）；tamper→invalid NF-CED-003；--expect-digest 不符→stale NF-CED-004；不修复不重建 → nf-collab-edit-verify/1", collab_edit_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="COLLAB", help="可选：只校验指定 ced_<16hex>（缺省校验 collab-edits/ 全部）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 edit_digest 不符→state=stale NF-CED-004 exit3")

    # ---------------------------------------------------------------- source-coloring (V7-64)
    scp = sub.add_parser("source-coloring", help="V7-64 AI 来源着色（nf-source-coloring/1）：create|show(view)|list|jump|export|verify；正文 spans 区分 human_written|ai_candidate|ai_accepted|source_quote，四类各自 label/symbol/color/pattern/aria_label（不只靠颜色）+ legend；show --color on|off / --no-color 只读开关颜色（关闭仍保留正文/文字标签/符号/pattern/aria-label 且无颜色）；jump SPAN_ID 回真实来源 path/pointer/quote/digest+actor/accepted_by；export --with-provenance HTML/JSON 带标签+图例+provenance 元数据，--without-provenance 纯正文与原文完全一致；verify 重算 schema/id/coloring_digest/正文/spans 精确连续覆盖/legend/actor/quote_digest/真实来源，tamper→invalid 003、来源或原文变化/expect-digest 不符→stale 004；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI", description="V7-64 AI 来源着色：四类来源可访问着色、可开关、可跳真实来源、导出可选带/不带 provenance、tamper/stale；纯 Python")
    _add_json_flag(scp)
    scp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 source-coloring-docs/、source-coloring-inputs/、source-colorings/ 等；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；缺根不创建）")
    scsub = scp.add_subparsers(dest="source_coloring_cmd", required=True, parser_class=NfParser)

    def _sc_leaf(name, help_text, func, aliases=None):
        cp = leaf(scsub, name, help_text, func, aliases=aliases or ())
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _sc_leaf("create", "唯一写命令（不覆盖）：create --input source-coloring-inputs/<plan>.json [--root ROOT] → 读 root 内真实原文（document 在 source-coloring-docs/，UTF-8/LF/无 BOM）与 plan spans（sp1..spN，start/end 从 0 连续覆盖全文无空隙无重叠，text=精确切片）；每 span 声明 kind + actor（human_written→human:<name>；ai_candidate/ai_accepted→agent:<id>；source_quote→source:<slug>；ai_accepted 另需 accepted_by human:<name>+accepted_at UTC）+ source{path 在 source-coloring-docs|sources|candidates/，pointer=/lines/N 或 JSON Pointer}；引擎确认 quote=span.text 能在真实来源定位、计算 source.digest=sha256(来源原字节)、quote_digest=sha256(quote)、固定四类 legend（label/symbol/color/pattern 互异）与逐 span aria_label、counts；id=scl_+digest(core)[:16]、coloring_digest=digest(core)，写 source-colorings/<id>.json（canonical JSON+LF，原子写）；四类须各出现≥1；同内容幂等 already 不重写，同 id 异内容/损坏→NF-SCL-006 不覆盖 → nf-source-coloring-create-result/1", source_coloring_cmd.cmd_create)
    p.add_argument("--input", default=None, metavar="PLAN", help="输入计划安全 root 相对路径（source-coloring-inputs/<name>.json；nf-source-coloring-input/1）")

    p = _sc_leaf("show", "只读 fail-closed：show COLORING [--color on|off] [--no-color] [--expect-digest HEX64] → 先 verify（invalid→NF-SCL-003；stale→NF-SCL-004）；--color on（默认）或 --color off / --no-color 控制颜色（两者冲突→001），--no-color 等价 --color off；返回 nf-source-coloring-view/1 {schema,id,doc_id,title,color_mode,uses_color,text,segments[{span_id,kind,label,symbol,start,end,text,pattern,aria_label,css_class,style{pattern,aria_label,color?}}],legend,annotated_text,rendered_text,html,coloring_digest,view_digest}；on：segments.style.color/legend.color/ANSI rendered_text/HTML style=color；off：全文不含颜色值/ANSI/内联 color，正文、文字标签、符号、pattern、aria_label、legend、HTML 可见标签仍在；只读零写", source_coloring_cmd.cmd_show, aliases=["view"])
    p.add_argument("coloring", metavar="COLORING", help="着色记录 id scl_<16hex>（--root/source-colorings/<id>.json）")
    p.add_argument("--color", default=None, choices=["on", "off"], metavar="on|off", help="颜色开关：on（默认）带颜色值/ANSI/HTML style；off 无色但正文+标签+符号+pattern+aria_label 仍在；只读零写")
    p.add_argument("--no-color", dest="no_color", action="store_true", help="等价 --color off（关闭颜色，不隐藏标签/符号）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 coloring_digest 不符→stale NF-SCL-004")

    p = _sc_leaf("list", "只读：list → 扫描 --root/source-colorings/*.json 逐份重算校验 → nf-source-coloring-list/1 {schema,colorings[{id,path,state:valid|invalid|stale,valid,issues[],doc_id?,title?,spans?,coloring_digest?}],count,counts{valid,invalid,stale},invalid:[ids],stale:[ids],list_digest}；坏记录/被篡改进 invalid，原文/来源外部变化进 stale，不静默跳过；空/缺失 root→空清单 exit0 不建目录", source_coloring_cmd.cmd_list)

    p = _sc_leaf("jump", "只读 fail-closed：jump COLORING SPAN_ID [--expect-digest HEX64] → 先 verify；SPAN_ID 必须在 spans 中（否则 NF-SCL-005 exit1）；返回 nf-source-coloring-jump/1 {schema,span_id,coloring_id,doc_id,kind,label,symbol,text,start,end,actor,accepted_by?,accepted_at?,source{path,pointer,quote,digest},quote_digest,source_status:ok,located{path,pointer,node 定位到的真实原文整行/节点,quote_offset},trace{kind,actor,source,quote_digest},jump_digest}；四类都可追 actor/ref；实时重读来源文件校验 sha256+pointer+quote，来源变化→NF-SCL-004", source_coloring_cmd.cmd_jump)
    p.add_argument("coloring", metavar="COLORING", help="着色记录 id scl_<16hex>")
    p.add_argument("span_id", metavar="SPAN_ID", help="span id sp1..spN")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 coloring_digest 不符→stale NF-SCL-004")

    p = _sc_leaf("export", "只读 fail-closed：export COLORING (--with-provenance|--without-provenance) [--format html|json|text] [--expect-digest HEX64] → 先 verify；两种模式必选其一。--with-provenance：默认 --format html（或 json），输出含逐 span 可见标签/符号/style 颜色+aria-label+data-actor/data-source-path/pointer/digest/data-quote-digest、legend、provenance 列表与 metadata（doc_id/title/coloring_digest）→ nf-source-coloring-export/1 {schema,id,mode,format,text,text_digest,legend,spans[{id,kind,label,symbol,aria_label,start,end,text,actor,accepted_by?,accepted_at?,source,quote_digest}],metadata,html,export_digest}。--without-provenance：默认 --format text（或 json），纯正文与原文源文件字节完全一致，结果仅 {schema,id,mode,format,text,text_digest,export_digest} 无 legend/spans/metadata/html；两模式 text 字段相同、逐 span 不丢字；非 --json 时 stdout 直接输出 HTML 或纯正文（纯正文不加尾换行），--json 时输出信封", source_coloring_cmd.cmd_export)
    p.add_argument("coloring", metavar="COLORING", help="着色记录 id scl_<16hex>")
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("--with-provenance", dest="with_provenance", action="store_true", help="导出带 provenance：HTML/JSON 含 span 标签、图例、actor/来源/摘要元数据")
    grp.add_argument("--without-provenance", dest="without_provenance", action="store_true", help="导出纯正文：与文档原文完全一致，不带任何标注/图例/元数据（text 或 json）")
    p.add_argument("--format", default=None, choices=["html", "json", "text"], metavar="html|json|text", help="with→html（默认）|json；without→text（默认）|json；不匹配组合→NF-SCL-001")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 coloring_digest 不符→stale NF-SCL-004")

    p = _sc_leaf("verify", "只读零写 fail-closed：verify [COLORING] [--expect-digest HEX64] → 独立复算指定记录或全部 source-colorings/*.json：closed schema、id=scl_+digest(core)[:16]、coloring_digest、text_digest、原文文档真实字节/摘要==text、spans id 顺序 sp1..spN+start/end 从 0 连续无隙无叠覆盖全文+span.text 精确切片、legend 四类 label/symbol/color/pattern 固定且互异、逐 span label/symbol/style.color/style.pattern/aria_label（含可见标签+正文）、counts、actor 身份规则（human_written→human:*；AI→agent:*；source_quote→source:*；ai_accepted 另需 human accepted_by+UTC accepted_at）、quote_digest、source.quote==span.text、source.kind 独立来源规则、真实来源 sha256+pointer+quote 定位；tamper（text/kind/source/quote digest/label/aria/color/pattern/legend/counts/digest 任一被改或重签）→invalid NF-SCL-003；--expect-digest 不符或原文/来源被外部改动/缺失/定位失败→stale NF-SCL-004；不修复不重建 → nf-source-coloring-verify/1 {schema,scope,target,state,valid,counts,items[{id,path,state,issues,coloring_digest}],issues,verify_digest}", source_coloring_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="COLORING", help="可选：只校验指定 scl_<16hex>（缺省校验 source-colorings/ 全部）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 coloring_digest 不符→state=stale NF-SCL-004 exit3（只能与 COLORING 同用）")
    # ---------------------------------------------------------------- slot-template (V7-65)
    stp = sub.add_parser("slot-template", help="V7-65 槽位任务模板（nf-slot-task-template/1 + nf-slot-task-instance/1）：publish|list|show|diff|instantiate(render)|instances|verify；publish 从 closed 定义发布可复用槽位任务模板（只存任务定义：prompt 文本+版本+占位、constraints、真实 output_schema，不接受文档正文/候选/旧输出字段）；SemVer 多版本可辨、旧版字节不可变、同版同内容幂等/异内容冲突；diff 结构化列 prompt/constraints/schema 变化；instantiate 用 NAME@VERSION 换 --doc 新文档与 --variables 只替换新变量生成不同实例（同一模板版本+digest pin、constraints/output_schema 原样、不带旧内容；缺/未知/残留占位拒绝）；verify 重算模板/实例+模板与文档 stale、tamper invalid；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI", description="V7-65 槽位任务模板：可复用任务定义（提示版本+约束+真实 schema）、SemVer 不可变多版本、换文档实例化、diff/verify/tamper/stale；纯 Python")
    _add_json_flag(stp)
    stp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（含 slot-task-templates/、slot-task-instances/、slot-task-docs/ 与定义/变量文件；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；缺根不创建）")
    stsub = stp.add_subparsers(dest="slot_template_cmd", required=True, parser_class=NfParser)

    def _st_leaf(name, help_text, func, aliases=None):
        cp = leaf(stsub, name, help_text, func, aliases=aliases or ())
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _st_leaf("publish", "写（同版不可变）：publish --input DEFINITION [--root ROOT] → 读 nf-slot-task-template-publish/1 定义（closed：schema,name,template_version SemVer,slot_kind,prompt{version?,text,placeholders[]},constraints[],output_schema,by,created_at?；不接受 document/content/body/candidate/output 等正文/候选/旧输出字段，CLI 无正文参数）→ 校验 name/slot_kind/by/created_at、prompt {{name}} 占位与 placeholders 精确一致、constraints 复用 V7-56 7 类 kind、output_schema 为 Draft 2020-12 合法 object schema（check_schema）→ 写 slot-task-templates/<name>/<version>.json（canonical JSON+LF 原子写）。id=stt_+digest(core)[:16]、template_digest=digest(core)，core=记录去 id/template_digest。同 name@version 同内容幂等 already；异内容/损坏→NF-STT-005 不覆盖；新版本另写文件旧版字节不改 → nf-slot-task-template-publish-result/1", slot_task_template_cmd.cmd_publish)
    p.add_argument("--input", default=None, metavar="DEFINITION", help="模板发布定义文件（root 相对或绝对路径；nf-slot-task-template-publish/1；只含任务定义）")

    p = _st_leaf("list", "只读：list [--name NAME] → 扫描 --root/slot-task-templates/*/*.json 逐份重算校验，按 name+SemVer 排序 → nf-slot-task-template-list/1 {schema,filter{name},templates[{name,version,path,state:valid|invalid,valid,issues[],id?,template_digest?,slot_kind?,prompt_version?,created_at?,by?}],names[{name,versions[],latest}],count,counts{valid,invalid},invalid:[name@version],list_digest}；坏/被篡改进 invalid 不静默跳过；空/缺失 root→空清单 exit0 不建目录", slot_task_template_cmd.cmd_list)
    p.add_argument("--name", default=None, metavar="NAME", help="只列指定模板 name 的版本（缺省全部）")

    p = _st_leaf("show", "只读 fail-closed：show NAME@VERSION [--expect-digest HEX64] → 先 verify（invalid→NF-STT-003；stale→NF-STT-004）；返回 nf-slot-task-template-show/1 {schema,name,version,template_digest,template(完整 nf-slot-task-template/1),show_digest}；含 prompt 文本/版本/占位、constraints、output_schema、created_at/by", slot_task_template_cmd.cmd_show)
    p.add_argument("template_ref", metavar="NAME@VERSION", help="模板引用，如 outline-slot@1.1.0")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 template_digest 不符→stale NF-STT-004")

    p = _st_leaf("diff", "只读 fail-closed：diff NAME OLD NEW → 两版本各自 verify 后结构化 diff → nf-slot-task-template-diff/1 {schema,name,from{version,template_digest,id},to{...},same,changed_fields[slot_kind|prompt|constraints|output_schema],changes{slot_kind{changed,from,to},prompt{changed,text_changed,version_changed,placeholders_changed,from,to},constraints{changed,from,to,added,removed,modified},output_schema{changed,from,to,added_properties,removed_properties,changed_properties,required_added,required_removed,other_changes}},diff_digest}；版本须合法 SemVer 且不同", slot_task_template_cmd.cmd_diff)
    p.add_argument("name", metavar="NAME", help="模板 name")
    p.add_argument("old", metavar="OLD", help="旧版本 SemVer（如 1.0.0）")
    p.add_argument("new", metavar="NEW", help="新版本 SemVer（如 1.1.0）")

    p = _st_leaf("instantiate", "写（生成新实例，不覆盖）：instantiate NAME@VERSION --doc DOC --slot-id SLOT_ID --variables FILE --by human:<name> [--at ISO]（别名 render；也可用 --template NAME@VERSION）→ 先 verify 模板（invalid→003；缺→002）→ 读 --root 相对真实新文档 slot-task-docs/...md|txt（UTF-8/LF/无 BOM/非空）并算 sha256 → variables 对象键集必须恰好等于模板 prompt.placeholders（slot_id 由 --slot-id 填入；缺/未知变量/值含 {{ 或 }}/残留占位/冲突→NF-STT-001 零写）→ 替换 prompt.text 占位，constraints/output_schema 原样复制，template_ref 钉 name/version/digest、doc_ref 只记新文档 path/digest、variables 只记新变量 → 写 slot-task-instances/<sti_id>.json（canonical JSON+LF 原子写；id=sti_+digest(core)[:16]、instance_digest=digest(core)）；同输入幂等 already，同 id 异内容→005 → nf-slot-task-instance-create-result/1", slot_task_template_cmd.cmd_instantiate, aliases=["render"])
    p.add_argument("template_ref", nargs="?", default=None, metavar="NAME@VERSION", help="模板引用 NAME@VERSION（与 --template 二选一）")
    p.add_argument("--template", dest="template_opt", default=None, metavar="NAME@VERSION", help="模板引用 NAME@VERSION（与位置参数二选一）")
    p.add_argument("--doc", default=None, metavar="DOC", help="--root 相对的真实新文档 slot-task-docs/...md|txt（只记 path/digest，不存正文）")
    p.add_argument("--slot-id", dest="slot_id", default=None, metavar="SLOT_ID", help="新文档槽位 id（替换 {{slot_id}} 并作为实例 slot_id）")
    p.add_argument("--variables", default=None, metavar="FILE", help="变量 JSON 文件（对象 {变量名:字符串}；键集须恰好等于模板 prompt.placeholders）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类 human:<name>")
    p.add_argument("--at", default=None, metavar="ISO8601", help="UTC YYYY-MM-DDTHH:MM:SSZ（缺省 now；相同输入+--at 幂等）")

    p = _st_leaf("instances", "只读：instances → 扫描 --root/slot-task-instances/*.json 逐份重算校验（含 pin 模板/文档 stale 检查）→ nf-slot-task-instance-list/1 {schema,instances[{id,path,state:valid|invalid|stale,valid,issues[],name?,version?,template_digest?,slot_id?,doc_ref?,instance_digest?}],count,counts{valid,invalid,stale},invalid:[ids],stale:[ids],list_digest}；坏/被篡改进 invalid、模板/文档变化进 stale 不静默；空/缺失 root→空清单 exit0 不建目录", slot_task_template_cmd.cmd_instances)

    p = _st_leaf("verify", "只读零写 fail-closed：verify [TARGET] [--expect-digest HEX64] → TARGET=NAME@VERSION（模板）或 sti_<16hex>（实例）或缺省校验全部模板+实例 → nf-slot-task-template-verify/1 {schema,scope,target,kind,state,valid,counts{records,templates,instances,valid,invalid,stale},items[{kind,id,path,state,valid,issues[{state,code,path,reason}],digest}],issues,verify_digest}。模板独立复算：closed schema、路径 name/version 一致、id=stt_+digest(core)[:16]、template_digest、SemVer/name/slot_kind/by/created_at、prompt 占位声明与文本一致且无畸形占位、constraints、output_schema 真实 Draft 2020-12；实例复算：closed schema、id=sti_+digest(core)[:16]、instance_digest、variables 键集/prompt 渲染/版本/constraints/output_schema 与所 pin 模板原样成套、slot_id。tamper（改模板/版本/prompt/约束/schema/digest，改实例/template_ref/variables/digest，含重签后语义不合法）→invalid NF-STT-003；--expect-digest 不符或 pin 模板文件缺失/被改/坏、doc_ref 文档缺失/被改→stale NF-STT-004；不修复不重建", slot_task_template_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：NAME@VERSION 模板或 sti_<16hex> 实例（缺省校验全部）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 template_digest/instance_digest 不符→stale NF-STT-004（只能与 TARGET 同用）")

    # ---------------------------------------------------------------- task-thread (V7-66)
    ttp = sub.add_parser("task-thread", help="V7-66 任务线程（nf-task-thread/1）：每个真实 V7-53 槽位任务一个 thread（绑定 board/task/slot）；append-only entries 按 seq 记 instruction|question|answer|candidate|result|decision（actor/at/text/refs/by/reason/prev_digest/entry_digest）；show/context 按时间线看且可按 kind 过滤；search 只在本线程；candidate/result/decision 必须引用真实 V7-17 slot-candidate-set 候选且 slot 匹配、thread task 一致；外 task/错 slot/不存在/伪造 digest 拒；answer 关联本线程 question；decision 需具名人类 by+reason 选本线程已有候选，不删其他候选/记录，精确重复幂等；verify 复算 tamper→invalid 003、board/候选漂移或 --expect-digest 不符→stale 004；无全局不绑定 post/feed；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）", description="V7-66 任务线程 nf-task-thread/1：create|show|context|list|append|search|decide|verify；真 task/slot 绑定 + append-only 六类时间线 + 本线程上下文/搜索 + 真实候选引用与人类决策 + tamper/stale")
    _add_json_flag(ttp)
    ttp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（task-threads/、ai-task-boards/、slot-candidate-sets/、orders/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；缺根不创建）")
    ttsub = ttp.add_subparsers(dest="task_thread_cmd", required=True, parser_class=NfParser)

    def _tt_leaf(name, help_text, func, aliases=None):
        cp = leaf(ttsub, name, help_text, func, aliases=aliases or ())
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    def _tt_kinds(cp):
        cp.add_argument("--kind", action="append", default=None, metavar="KIND", help="可选 kind 过滤（可重复或逗号分隔）：instruction|question|answer|candidate|result|decision；只过滤展示/搜索的 entries，不改线程、counts 仍为全线程")

    p = _tt_leaf("create", "写（从真实 V7-53 board task 派生唯一线程）：create BOARD TASK [--at ISO8601] [--root ROOT] → BOARD=--root/ai-task-boards 内真实 atb_ id 或 root 内路径；TASK=att_ id 或本 board 唯一 slot_id；先复算 board 完整性（invalid→NF-THR-003；stale→NF-THR-004；缺失→002 零写）与 task/slot 存在；id=thr_+digest({schema:'nf-task-thread-id/1',board_id,task_id,slot_id})[:16]；写 canonical JSON <root>/task-threads/<id>.json，task_ref{board_id,board_path,board_digest,task_id,slot_id}；同 board/task/slot/at 同内容幂等 written=false already=true；同一任务已有线程但内容不同/另一线程文件→NF-THR-006 零写；无全局不绑定线程 → nf-task-thread-operation/1", task_thread_cmd.cmd_create)
    p.add_argument("board", metavar="BOARD", help="真实 V7-53 board：atb_<16hex> id（在 --root/ai-task-boards/）或 --root 内 board 文件路径")
    p.add_argument("task", metavar="TASK", help="任务：att_<16hex> id 或本 board 唯一 slot_id")
    p.add_argument("--at", default=None, metavar="ISO8601", help="创建/更新时间（<=64；缺省 UTC now；相同输入+--at 幂等）")

    p = _tt_leaf("show", "只读 fail-closed：show THREAD [--kind KIND ...] [--expect-digest HEX64] → 先 verify（invalid→NF-THR-003；stale/expect 不符→NF-THR-004）；返回 nf-task-thread-show/1 {schema,id,state:'valid',task_ref,created_at,updated_at,entries(按 seq 时间线，可过滤),shown,kinds,counts,questions[{question_id,seq,text,asked_by,asked_at,answer_ids,answer_count,answered}],decisions[{entry_id,seq,candidate_id,candidate_set_id,candidate_digest,by,reason,at}],current_decision,thread_digest,show_digest}；零写", task_thread_cmd.cmd_show)
    p.add_argument("thread", metavar="THREAD", help="thr_<16hex> id（--root/task-threads/<id>.json）或线程文件路径")
    _tt_kinds(p)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 thread_digest 不符→stale NF-THR-004")

    p = _tt_leaf("context", "只读 fail-closed（本任务上下文，不跨 task）：context THREAD [--kind KIND ...] [--expect-digest HEX64] → 先 verify；返回 nf-task-thread-context/1 {schema,id,state:'valid',task_ref,board_task{task_id,slot_id,slot{slot_id,path,pointer},instruction,status,attempt,max_attempts,blocked_by,result,error},entries(时间线，可过滤),shown,kinds,counts,instructions,questions(含 answer_ids),answers,candidates,results,decisions,current_decision,open_questions,thread_digest,context_digest}；只含本线程与本任务，不是全局聊天", task_thread_cmd.cmd_context)
    p.add_argument("thread", metavar="THREAD", help="thr_<16hex> id 或线程文件路径")
    _tt_kinds(p)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 thread_digest 不符→stale NF-THR-004")

    p = _tt_leaf("list", "只读：list → 扫描 --root/task-threads/*.json 逐份复算 verify → nf-task-thread-list/1 {schema,root,threads[{id,path,state:valid|invalid|stale,valid,issues[],thread_digest,entry_count,task_ref?}],count,counts{valid,invalid,stale},invalid:[id|path],stale:[id|path],list_digest}；坏 JSON/被篡改进 invalid、board/候选漂移进 stale 不静默跳过；空/缺失 root→空清单 exit0 不建目录", task_thread_cmd.cmd_list)

    p = _tt_leaf("append", "写（append-only，只增不改旧条目）：append THREAD --kind instruction|question|answer|candidate|result|decision --actor KIND:ID (ai|human|system) [--text TEXT] [--set SCS] [--candidate sc_...] [--candidate-digest HEX64] [--question-id the_...] [--answer-id the_...] [--by HUMAN] [--reason TEXT] [--at ISO8601] [--expect-digest HEX64] → 先 verify；seq=N+1、prev_digest=上条 entry_digest、entry_digest 覆盖本条、thread_digest 重算；instruction/question/answer 必填非空 --text（<=4000，无 CR/NUL）；answer 必填 --question-id（本线程更早 question）；candidate 必填 --candidate 与真实 V7-17 --set（缺省自动发现唯一同槽有效集合；集合完整性/槽位/候选 digest/外 task provenance 实时校验；--candidate-digest 可作断言，伪造不符拒）；result 的候选必须已作为 candidate 条目记在本线程且真实存在，可加 --text；decision 必须具名人类 --by（actor 同人）+非空 --reason，候选必须已在本线程候选记录，精确相同 decision（候选+by.id+reason）重复→already 零写，不同决定追加新条目（旧决定/候选/记录全保留）；末尾同内容（含 --at）append 幂等 already；--expect-digest 不符→NF-THR-004 零写；任何拒绝零写 → nf-task-thread-operation/1（含 entry/thread）", task_thread_cmd.cmd_append)
    p.add_argument("thread", metavar="THREAD", help="thr_<16hex> id 或线程文件路径")
    p.add_argument("--kind", required=True, metavar="KIND", help="instruction|question|answer|candidate|result|decision")
    p.add_argument("--actor", default=None, metavar="KIND:ID", help="ai:<id>|human:<id>|system:<id>（decision 可省略，默认 human:<by.id>；若给必须与 --by 同一人类）")
    p.add_argument("--text", default=None, metavar="TEXT", help="文本（instruction/question/answer 必填；candidate/result/decision 可选说明；<=4000，禁 CR/NUL）")
    p.add_argument("--set", dest="set_id", default=None, metavar="SCS", help="V7-17 候选集合 scs_<16hex>（candidate 必须；result/decision 可选消歧）")
    p.add_argument("--candidate", default=None, metavar="SC_ID", help="V7-17 候选 sc_...（candidate/result/decision 必填）")
    p.add_argument("--candidate-digest", dest="candidate_digest", default=None, metavar="HEX64", help="可选断言：必须等于引擎从真实候选复算的 digest（伪造不符→NF-THR-005 零写）")
    p.add_argument("--question-id", dest="question_id", default=None, metavar="THE_ID", help="answer 必填：本线程更早的 question entry id the_<16hex>")
    p.add_argument("--answer-id", dest="answer_id", default=None, metavar="THE_ID", help="保留参数：当前仅用于显式拒绝不支持的 answer 引用组合")
    p.add_argument("--by", default=None, metavar="HUMAN", help="decision 必填：具名人类（alice / human:alice；拒机器/模型样身份）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="decision 必填：非空选择理由（<=1000）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="条目时间（<=64；缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 thread_digest 不符→stale NF-THR-004 零写")

    p = _tt_leaf("search", "只读 fail-closed（只搜本线程，无全局搜索）：search THREAD QUERY [--kind KIND ...] [--expect-digest HEX64] → 先 verify；在指定线程的 entries 中大小写不敏感子串匹配 text/kind/at/id/actor.id/refs.*/by.id/by.name/reason；返回 nf-task-thread-search/1 {schema,scope:'thread',thread_id,query,kinds,matches[entry+matched_fields[]],match_count,scanned,thread_digest,search_digest}；其它线程同词不会出现；零写", task_thread_cmd.cmd_search)
    p.add_argument("thread", metavar="THREAD", help="thr_<16hex> id 或线程文件路径")
    p.add_argument("query", metavar="QUERY", help="搜索词（非空 <=200，无换行/NUL）")
    _tt_kinds(p)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 thread_digest 不符→stale NF-THR-004")

    p = _tt_leaf("decide", "写（=append --kind decision 的便捷命令）：decide THREAD --candidate sc_... --by HUMAN --reason TEXT [--set SCS] [--actor human:NAME] [--text TEXT] [--at ISO8601] [--expect-digest HEX64] → 具名人类 --by 必填（拒 ai/bot/model/auto 等机器样身份）、--reason 非空；候选必须已作为 candidate 条目记在本线程（否则 NF-THR-005 零写）；decision entry actor=human:<by.id>、by={id,kind:'human',name[,role]}、refs 钉真实候选 candidate_id/candidate_set_id/candidate_digest；不删其他候选/旧 decision/任何条目；精确相同（同候选+同 by.id+同 reason）重复提交幂等 already 零写；不同候选/理由追加新 decision（current_decision=最新，历史保留） → nf-task-thread-operation/1", task_thread_cmd.cmd_decide)
    p.add_argument("thread", metavar="THREAD", help="thr_<16hex> id 或线程文件路径")
    p.add_argument("--candidate", required=True, metavar="SC_ID", help="已在本线程候选记录中的 sc_... 候选 id")
    p.add_argument("--set", dest="set_id", default=None, metavar="SCS", help="候选集合（候选在本线程多集合出现时消歧）")
    p.add_argument("--candidate-digest", dest="candidate_digest", default=None, metavar="HEX64", help="可选断言：必须等于本线程候选真实 digest")
    p.add_argument("--by", required=True, metavar="HUMAN", help="具名人类（alice / human:alice；拒机器/模型样身份）")
    p.add_argument("--reason", required=True, metavar="TEXT", help="非空选择理由（<=1000）")
    p.add_argument("--actor", default=None, metavar="KIND:ID", help="可选：必须为 human:<by.id>（同人）；缺省自动 human:<by.id>")
    p.add_argument("--text", default=None, metavar="TEXT", help="可选说明文本")
    p.add_argument("--at", default=None, metavar="ISO8601", help="决策时间（<=64；缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 thread_digest 不符→stale NF-THR-004 零写")

    p = _tt_leaf("verify", "只读零写 fail-closed：verify [THREAD] [--expect-digest HEX64] → 指定线程或缺省校验全部 task-threads/*.json：closed schema/id 公式/thread_digest/task_ref/逐条 entry_digest/prev 链/seq 连续/entry id/kind 语义/actor/by 具名人类与 reason/refs（answer→本线程更早 question、result/decision→本线程更早 candidate、candidate/result/decision→真实 V7-17 候选且 digest 与槽位 object_ref 匹配、外 task provenance 拒）/counts/真实 board 完整性+board_digest+task+slot；tamper→invalid NF-THR-003（exit3）；board 缺失/变/坏、候选集合缺/坏/槽位变/候选缺或被改、--expect-digest 不符→stale NF-THR-004（exit3）；全部问题一次列全 → nf-task-thread-verify/1；不修复不重建", task_thread_cmd.cmd_verify)
    p.add_argument("thread", nargs="?", default=None, metavar="THREAD", help="可选：只验指定 thr_<16hex> id 或线程文件路径（缺省全部）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 thread_digest 不符→stale NF-THR-004（只能与 THREAD 同用）")

    # ---------------------------------------------------------------- undo-tree (V7-67)
    utp = sub.add_parser("undo-tree", help="V7-67 全局撤销树（nf-undo-tree/1）：手工 manual / 批量 batch（单节点多页原子）/ AI ai / 重跑 rerun 变更接入一棵全局树；节点 {id,seq,parent,children,kind,actor,at,label,changes[{path,pointer?,before,after,before_digest,after_digest}],state_digest,node_digest}；root_state={pages,objects} 共享多页状态；commit 从当前 head 建子节点，change.before 必须等于当前值否则冲突 NF-UTR-005 零写；undo 回父/redo 进子（多分支需 --child）/goto 跳任意祖先或分支 tip 并恢复完整多页状态；undo 后新 commit 保留旧分支；undoredo 只改 head+history 不改 nodes；verify 重算全树并重放状态，tamper→NF-UTR-003，--expect-digest 不符→NF-UTR-004；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）", description="V7-67 全局撤销树 nf-undo-tree/1：init|commit|undo|redo|goto|show|tree|branches|list|verify；manual/batch/ai/rerun 同树 + 跨页 change 原子 + before precondition + 50+ 步 undo/redo + 分支保留 goto 各自状态 + tamper/stale")
    _add_json_flag(utp)
    utp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（undo-trees/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；缺根不创建）")
    utsub = utp.add_subparsers(dest="undo_tree_cmd", required=True, parser_class=NfParser)

    def _ut_leaf(name, help_text, func):
        cp = leaf(utsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _ut_leaf("init", "写：init --title TITLE --state STATE.json [--at ISO8601] [--root ROOT] → STATE 为严格 JSON {pages:{页名:文本,...}(非空),objects?:{名:JSON值,...}}（页名/对象名 [A-Za-z0-9][A-Za-z0-9_.-]{0,63}；禁浮点）；id=utr_+digest({schema:nf-undo-tree-id/1,title,root_state,created_at})[:16]；写 canonical JSON <root>/undo-trees/<id>.json，nodes[0]=root init（seq=0,parent=null,changes=[],state_digest=digest(root_state)），head=root；同 title/root_state/--at 重复 init 幂等 already；同 id 异内容拒 NF-UTR-006 零写 → nf-undo-tree-operation/1", undo_tree_cmd.cmd_init)
    p.add_argument("--title", required=True, metavar="TITLE", help="树标题（非空 <=200，无控制字符/换行）")
    p.add_argument("--state", required=True, metavar="STATE.json|-", help="初始多页状态严格 JSON 文件（或 - 读 stdin）：{pages:{...},objects?:{...}}")
    p.add_argument("--at", default=None, metavar="ISO8601", help="创建时间（<=64；缺省 UTC now；相同输入+--at 幂等）")

    p = _ut_leaf("commit", "写：commit TREE --kind manual|batch|ai|rerun --actor KIND:ID --label LABEL --changes CHANGES.json [--at ISO] [--expect-digest HEX64] → 先 verify（invalid 003 / expect 不符 stale 004 零写）；CHANGES 为 JSON 数组或 {changes:[...]}，每项 {path:/pages/<name>|/objects/<name>, pointer?:RFC6901, before, after, before_digest?, after_digest?}（缺 digest 自动算；给了必须等于复算值）；before 必须等于当前状态该目标值（否则 NF-UTR-005 冲突零写）；manual 恰好 1 条、batch 至少 2 条（单节点多页/多目标原子）、ai/rerun 至少 1 条，<=50 条且同节点不得重复 target；manual actor 需 human、batch 需 human|system、ai 需 ai、rerun 任意；新节点 {id:un_...,seq,parent:旧 head,children:[],kind,actor,at,label,changes,before_digest/after_digest,state_digest:digest(新状态),node_digest}；旧父节点 children 追加新 id；head=新节点；history 追加 commit 事件；拒绝零写 → nf-undo-tree-operation/1", undo_tree_cmd.cmd_commit)
    p.add_argument("tree", metavar="TREE", help="utr_<16hex> id（--root/undo-trees/<id>.json）或树文件路径")
    p.add_argument("--kind", required=True, metavar="KIND", help="manual|batch|ai|rerun")
    p.add_argument("--actor", required=True, metavar="KIND:ID", help="human:<id>|ai:<id>|system:<id>")
    p.add_argument("--label", required=True, metavar="LABEL", help="节点标签（非空 <=200，无控制字符/换行）")
    p.add_argument("--changes", required=True, metavar="CHANGES.json|-", help="changes 严格 JSON 文件（数组或 {changes:[...]}；- 读 stdin）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="提交时间（<=64；缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 tree_digest 不符→stale NF-UTR-004 零写")

    p = _ut_leaf("undo", "写（只移动 head，不改 nodes）：undo TREE [--at ISO] [--expect-digest HEX64] → 先 verify；head 回 parent 并恢复该祖先完整多页状态；history 追加 undo{from,to}；已在根节点→NF-UTR-005 零写；旧子分支节点原样保留可 redo/goto → nf-undo-tree-operation/1", undo_tree_cmd.cmd_undo)
    p.add_argument("tree", metavar="TREE", help="utr_<16hex> id 或树文件路径")
    p.add_argument("--at", default=None, metavar="ISO8601", help="操作时间（<=64；缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 tree_digest 不符→stale NF-UTR-004 零写")

    p = _ut_leaf("redo", "写（只移动 head，不改 nodes）：redo TREE [--child NODE] [--at ISO] [--expect-digest HEX64] → 先 verify；head 进入子节点并恢复其完整多页状态；head 恰有一个子节点时自动选择，多子分支必须显式 --child NODE（否则 NF-UTR-001）；无子节点/--child 不是当前 head 的子节点→NF-UTR-005；history 追加 redo{from,to} → nf-undo-tree-operation/1", undo_tree_cmd.cmd_redo)
    p.add_argument("tree", metavar="TREE", help="utr_<16hex> id 或树文件路径")
    p.add_argument("--child", default=None, metavar="NODE", help="可选：redo 进入的子节点 un_<16hex>（head 多子分支时必填）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="操作时间（<=64；缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 tree_digest 不符→stale NF-UTR-004 零写")

    p = _ut_leaf("goto", "写（切到任意祖先或分支 tip，只改 head+history）：goto TREE NODE [--at ISO] [--expect-digest HEX64] → 先 verify；NODE 为树内 un_<16hex>；重放 root→NODE 的 changes 恢复其完整 pages/objects 状态；不删不改任何节点；NODE==head 幂等 already 不写；NODE 不存在→NF-UTR-005；history 追加 goto{from,to} → nf-undo-tree-operation/1", undo_tree_cmd.cmd_goto)
    p.add_argument("tree", metavar="TREE", help="utr_<16hex> id 或树文件路径")
    p.add_argument("node", metavar="NODE", help="目标节点 un_<16hex>（任意祖先/分支节点/tip）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="操作时间（<=64；缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 tree_digest 不符→stale NF-UTR-004 零写")

    p = _ut_leaf("show", "只读 fail-closed：show TREE [--expect-digest HEX64] → 先 verify（invalid 003 / stale 004）；返回 nf-undo-tree-show/1 {schema,id,title,state:valid,created_at,head,head_seq,head_state(当前完整多页状态),head_path,root_state,node_count,commit_count,branch_count,history_count,tips,nodes(完整节点),history,tree_digest,show_digest}；零写", undo_tree_cmd.cmd_show)
    p.add_argument("tree", metavar="TREE", help="utr_<16hex> id 或树文件路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 tree_digest 不符→stale NF-UTR-004")

    p = _ut_leaf("tree", "只读 fail-closed：tree TREE [--expect-digest HEX64] → 先 verify；返回 nf-undo-tree-tree/1 {schema,id,title,state,head,head_seq,root,node_count,commit_count,branch_count,max_depth,head_path,tips,branches[{tip,fork,fork_seq,path,depth,is_head,kind,label}],nodes(摘要含 children/actor/at/label/change_count/depth/is_head/on_head_path),head_state,tree_digest,view_digest}；人类输出缩进拓扑", undo_tree_cmd.cmd_tree)
    p.add_argument("tree", metavar="TREE", help="utr_<16hex> id 或树文件路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 tree_digest 不符→stale NF-UTR-004")

    p = _ut_leaf("branches", "只读 fail-closed（分支/children 视图）：branches TREE [--expect-digest HEX64] → 先 verify；返回 nf-undo-tree-branches/1 {schema,id,title,state,head,head_seq,head_path,branches[{tip,fork,fork_seq,path,depth,is_head,kind,label}],children{node_id:[child ids]},count,node_count,tree_digest,view_digest}；旧分支与新分支都列出且各自节点保留", undo_tree_cmd.cmd_branches)
    p.add_argument("tree", metavar="TREE", help="utr_<16hex> id 或树文件路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 tree_digest 不符→stale NF-UTR-004")

    p = _ut_leaf("list", "只读：list → 扫描 --root/undo-trees/*.json 逐份复算 → nf-undo-tree-list/1 {schema,root,trees[{id,path,state:valid|invalid|stale,valid,stale,issues,tree_digest,head,node_count,title}],count,counts{valid,invalid,stale},invalid,stale,list_digest}；坏 JSON/被篡改进 invalid 不静默跳过；空/缺失 root→空清单 exit0 不建目录", undo_tree_cmd.cmd_list)

    p = _ut_leaf("verify", "只读零写 fail-closed：verify [TREE] [--expect-digest HEX64] → 指定树或缺省校验全部 undo-trees/*.json：closed schema、id 公式、tree_digest、root_state、nodes（id/seq/parent/children/tree_shape/kind/actor 策略/label/at/node_digest）、逐节点重放 changes（before 必须等于父状态当前值、before_digest/after_digest、无重复 target、kind 数量策略）、state_digest 复算、head、history 事件链与动作语义（commit 顺序/undo 父/redo 子/goto/最终= head）；tamper→invalid NF-UTR-003（exit3）；--expect-digest 不符→stale NF-UTR-004（exit3）；一次列全 issues → nf-undo-tree-verify/1；不修复不重建", undo_tree_cmd.cmd_verify)
    p.add_argument("tree", nargs="?", default=None, metavar="TREE", help="可选：只验指定 utr_<16hex> id 或树文件路径（缺省全部）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 tree_digest 不符→stale NF-UTR-004（只能与 TREE 同用）")

    # ---------------------------------------------------------------- session-snapshot (V7-68)
    ssp = sub.add_parser("session-snapshot", help="V7-68 会话快照（nf-session-snapshot/1）：保存/恢复整个工作现场 scene——tabs 顺序/id/title?/object_ref?/active?/selected_ids[]/scroll{top,left?,anchor?}、active_tab、panels[{id,open,width?,collapsed?}]、expanded_nodes[]、selected_ids?、workspace_id?；scene_digest/snapshot_digest/id；save --name 命名多份（安全名）；重名且内容不同默认 NF-SSN-005 零写，--overwrite 归档旧字节到 session-snapshot-history 后写新快照；restore 新进程原样返回完整 scene；坏 JSON/坏 schema/摘要不符→corrupt NF-SSN-003 不返回半残，restore --fallback NAME|default 返回已知好快照或内建安全默认现场并警告、原坏文件不删；list 标 corrupt；verify/tamper；--expect-digest 不符→stale NF-SSN-004；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）", description="V7-68 会话快照 nf-session-snapshot/1：save|restore|list|show|verify；完整 tabs/选中/滚动/面板/展开态保存 + 新进程精确恢复 + 命名多份独立 + 重名冲突/--overwrite 归档历史 + 坏文件 corrupt/--fallback good|default 兜底 + tamper/stale")
    _add_json_flag(ssp)
    ssp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（session-snapshots/ 与 session-snapshot-history/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；缺根不创建）")
    sssub = ssp.add_subparsers(dest="session_snapshot_cmd", required=True, parser_class=NfParser)

    def _ss_leaf(name, help_text, func):
        cp = leaf(sssub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _ss_leaf("save", "写：save NAME --scene SCENE.json|- [--at ISO8601] [--workspace-id ID] [--overwrite] → 读严格 JSON scene（closed schema：tabs[1..64]{id,title?,object_ref?,active?,selected_ids[],scroll{top,left?,anchor?}},active_tab,panels[{id,open,width?,collapsed?}],expanded_nodes[],selected_ids?；整数 top/left/width，禁浮点/未知键/重复 id；active_tab 必须是 tab id；tab.active 若给出必须与 active_tab 一致）；snapshot={schema,id:ssn_<16hex>,name,created_at,version:1,workspace_id?,scene,scene_digest:digest(scene),snapshot_digest:digest(记录去 snapshot_digest)}；id=ssn_+digest({schema:nf-session-snapshot-id/1,name,created_at,scene_digest})[:16]；写 canonical JSON <root>/session-snapshots/<name>.json；同名同 scene_digest+workspace_id 幂等 already（不重写）；同名不同内容默认 NF-SSN-005 零写，--overwrite 先把旧字节归档到 <root>/session-snapshot-history/<name>/ 再写；非法 scene/name/at → NF-SSN-001 零写 → nf-session-snapshot-operation/1", session_snapshot_cmd.cmd_save)
    p.add_argument("name", metavar="NAME", help="快照名（安全文件名：[A-Za-z0-9][A-Za-z0-9_.-]{0,63}；不得 ..、末尾 .、Windows 保留名、保留字 default）")
    p.add_argument("--scene", required=True, metavar="SCENE.json|-", help="完整工作现场 scene 严格 JSON 文件（或 - 读 stdin）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="创建时间（<=64；缺省 UTC now；参与 id 与 snapshot_digest）")
    p.add_argument("--workspace-id", dest="workspace_id", default=None, metavar="ID", help="可选 workspace_id（1..200 字符，无控制字符）")
    p.add_argument("--overwrite", action="store_true", help="显式覆盖同名快照：旧文件字节先归档到 session-snapshot-history/<name>/，再写新快照")

    p = _ss_leaf("restore", "只读 fail-closed：restore NAME [--fallback NAME|default] [--expect-digest HEX64] → 独立复算快照（closed schema/scene 语义/id/scene_digest/snapshot_digest）；valid 时原样返回完整 scene（tabs 顺序/active/selected_ids/scroll top-left-anchor/panels open-width-collapsed/expanded_nodes/selected_ids 逐字段等价）→ nf-session-snapshot-restore/1 {schema,name,requested,restored,state:restored|fallback,fallback_used,fallback_for,fallback_source,warnings,primary_state:valid|corrupt|missing,primary_issues,id,created_at,version,workspace_id,scene,scene_digest,snapshot_digest,restore_digest}；坏 JSON/坏 schema/摘要不符 → NF-SSN-003 corrupt 且不返回任何 scene；带 --fallback NAME|default 时返回已知 good 快照/内建安全默认现场（fallback_used=true,fallback_for,警告），坏原文件不删；NAME=default 直接返回内建安全默认现场；--expect-digest 不符→NF-SSN-004 stale", session_snapshot_cmd.cmd_restore)
    p.add_argument("name", metavar="NAME", help="要恢复的快照名（或 default 取内建安全默认现场）")
    p.add_argument("--fallback", default=None, metavar="NAME|default", help="可选：原快照缺失/损坏(corrupt)时回退到的已知 good 快照名，或 default 内置安全默认现场")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与返回快照的 snapshot_digest 不符→stale NF-SSN-004")

    p = _ss_leaf("list", "只读：list → 扫描 <root>/session-snapshots/*.json 逐份复算 → nf-session-snapshot-list/1 {schema,root,snapshots[{name,file,path,state:valid|corrupt,valid,issues,id,created_at,version,workspace_id,snapshot_digest,scene_digest,tab_count,panel_count,expanded_count,history_count}],count,counts{snapshots,valid,corrupt},corrupt,list_digest}；坏 JSON/坏 schema/被篡改/文件名非法一律标 corrupt 不静默跳过；空/缺失 root → 空清单 exit0 不建目录", session_snapshot_cmd.cmd_list)

    p = _ss_leaf("show", "只读 fail-closed：show NAME [--expect-digest HEX64] → 先复算（corrupt→NF-SSN-003 带 verify 报告；stale→NF-SSN-004）；返回 nf-session-snapshot-show/1 {schema,name,id,created_at,version,workspace_id,snapshot_digest,scene_digest,summary{tab_count,selected_total,panel_count,open_panel_count,expanded_count,history_count},snapshot(完整记录),history_files[],show_digest}", session_snapshot_cmd.cmd_show)
    p.add_argument("name", metavar="NAME", help="快照名")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 snapshot_digest 不符→stale NF-SSN-004")

    p = _ss_leaf("verify", "只读零写 fail-closed：verify [NAME] [--expect-digest HEX64] → 指定快照或缺省校验全部 session-snapshots/*.json：closed schema、name 与文件名一致、安全名、created_at ISO、version=1、id 公式、scene 语义（tabs 非空/id 唯一/active_tab 在 tabs/tab.active 一致/panel id 唯一）、scene_digest 复算、snapshot_digest 复算；tamper→corrupt NF-SSN-003（exit3）；--expect-digest 不符→stale NF-SSN-004（exit3）；全部问题一次列全 → nf-session-snapshot-verify/1 {schema,scope:one|all,target,state:valid|corrupt|stale,valid,stale,counts{snapshots,valid,corrupt,stale},items[{name,file,path,state,valid,stale,issues,snapshot_digest,scene_digest,id}],issues,checks,verify_digest}；不修复不重建", session_snapshot_cmd.cmd_verify)
    p.add_argument("name", nargs="?", default=None, metavar="NAME", help="可选：只验指定快照名（缺省全部）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 snapshot_digest 不符→stale NF-SSN-004（只能与 NAME 同用）")

    # ---------------------------------------------------------------- workspace-layout (V7-69)
    wlp = sub.add_parser(
        "workspace-layout",
        help="V7-69 布局保存（nf-workspace-layout/1）：命名保存/切换面板布局——内置 writing|review|assembly 三套预设 + 自定义布局 save/list/show + switch/current 持久化 active/history（新进程一致）+ resolve --viewport WxH 换屏几何（整数、非负、在界内、互不重叠；空间不足次要面板进 overflow 带 reason，editor 仍可见）+ reset-default 恢复默认并持久化 + verify/tamper/stale；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-69 布局保存 nf-workspace-layout/1：list|show|save|switch|current|resolve|reset-default|verify；三内置预设 distinct + 自定义命名保存 + active 持久新进程一致 + 换屏 resolve 合法矩形/overflow reason + reset-default 保留 custom + tamper 003/stale 004",
    )
    _add_json_flag(wlp)
    wlp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（workspace-layouts/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；读命令缺根不创建）")
    wlsub = wlp.add_subparsers(dest="workspace_layout_cmd", required=True, parser_class=NfParser)

    def _wl_leaf(name, help_text, func):
        cp = leaf(wlsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _wl_leaf("list", "只读：list → 内置 writing/review/assembly + 扫描 <root>/workspace-layouts/layouts/*.json 逐份复算 → nf-workspace-layout-list/1 {schema,root,active,active_state:valid|default|corrupt,layouts[{name,kind:builtin|custom,builtin,state:valid|corrupt,valid,issues,id,layout_digest,panel_count,panel_ids,path}],count,counts{layouts,builtin,custom,valid,corrupt},corrupt,list_digest}；坏 JSON/摘要不符/文件名非法标 corrupt 不静默跳过；空/缺失 root → 3 个内置预设 + 隐式 active writing（active_state=default），exit0 不建目录", workspace_layout_cmd.cmd_list)

    p = _wl_leaf("show", "只读 fail-closed：show NAME [--expect-digest HEX64] → 复算布局（corrupt→NF-WLT-003 带 verify 报告；stale→NF-WLT-004）；返回 nf-workspace-layout-show/1 {schema,name,kind:builtin|custom,layout(完整 nf-workspace-layout/1 记录),layout_digest,panel_count,panel_ids,show_digest}", workspace_layout_cmd.cmd_show)
    p.add_argument("name", metavar="NAME", help="布局名：writing|review|assembly 或已保存自定义名")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 layout_digest 不符→stale NF-WLT-004")

    p = _wl_leaf("save", "写（零写校验）：save NAME (--from PRESET|--layout FILE|-) [--at ISO8601] [--by WHO] → 自定义布局；NAME 为 [a-z0-9][a-z0-9_-]{0,31} 且不得为 writing/review/assembly/default/Windows 保留设备名；--from 复制内置预设（或已保存有效自定义布局）；--layout 读严格 JSON 定义（至少 panels，可带 schema/version/name/builtin/created_at/by/id/layout_digest；只取 panels，name/at/by 以命令行为准）；panel={id(outline|editor|inspector|review|preview|assets|timeline),region(left|center|right|bottom),order>=0,visible,flex1..12?,width?,height?,min_width?,max_width?,min_height?,max_height?,collapsible?}；必须恰好一个 visible=true、region=center、不可折叠的 editor；未知 panel/region、负数、min>max、重复 panel id、同 region order 重复、缺 editor → NF-WLT-001 零写；记录=canonical nf-workspace-layout/1 {schema,id:wlt_<16hex>,name,builtin:false,version:1,panels,created_at,by,layout_digest}，id=wlt_+digest({schema:nf-workspace-layout-id/1,name,created_at,builtin,panels})[:16]，layout_digest=digest(记录去 layout_digest)；写 <root>/workspace-layouts/layouts/<name>.json；同名同 panels 同 by 幂等 already，否则 NF-WLT-005 重名冲突零写；内置名/保留名 NF-WLT-001；不改 active → nf-workspace-layout-operation/1", workspace_layout_cmd.cmd_save)
    p.add_argument("name", metavar="NAME", help="自定义布局名（小写安全名；不得为内置 writing/review/assembly 或保留 default）")
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("--from", dest="from_layout", default=None, metavar="PRESET", help="从内置预设 writing|review|assembly（或已保存有效自定义布局）复制 panels")
    grp.add_argument("--layout", dest="layout_file", default=None, metavar="FILE|-", help="布局定义严格 JSON 文件（或 - 读 stdin），至少含 panels")
    p.add_argument("--at", default=None, metavar="ISO8601", help="创建时间（<=64；缺省 UTC now；参与 id 与 layout_digest）")
    p.add_argument("--by", default=None, metavar="WHO", help="作者标识（1..120 字符无控制符；缺省 human:local）")

    p = _wl_leaf("switch", "写（校验后写）：switch NAME [--at ISO8601] → 目标须为内置或有效自定义布局（缺失 NF-WLT-002 / corrupt NF-WLT-003 零写）；current=active 且已持久 → 幂等 already 不写；否则把 {seq,action:switch,name,from,at} 追加到 history（保留既有事件）写 <root>/workspace-layouts/current.json → nf-workspace-layout-operation/1；重复 switch 同一目标不重复追加历史；current 损坏拒绝切换", workspace_layout_cmd.cmd_switch)
    p.add_argument("name", metavar="NAME", help="要切换到的布局名（writing|review|assembly 或自定义名）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="历史事件时间（缺省 UTC now）")

    p = _wl_leaf("current", "只读：current → 读 <root>/workspace-layouts/current.json 独立复算 active/history/state_digest 并复算 active 布局；缺 current 返回隐式默认 writing（persisted=false, history=[init writing], active_state 为 default）不建目录；corrupt→NF-WLT-003 带 verify 报告；→ nf-workspace-layout-current/1 {schema,active,source:builtin|custom,persisted,layout(完整记录),layout_digest,history,state_digest,current_digest}", workspace_layout_cmd.cmd_current)

    p = _wl_leaf("resolve", "只读：resolve [NAME] [--viewport WxH=1440x900] → NAME 缺省用 current.active；viewport 160..16384 x 120..16384；按 flex/min/max 求解：bottom 先按 height/desired 预留（不足则 overflow insufficient_height），横向按列分配宽度（空间不足按优先级折叠次要列 → overflow insufficient_width），再在列内按 min/max 分配高度（不足 → insufficient_height）；布局 visible=false 的面板 → overflow hidden_in_layout；editor 必须始终有可见 rect；rects 全为整数、非负、在 viewport 内、互不重叠，所有 panel 恰好归属 rect 或 overflow reason → nf-workspace-layout-resolved/1 {schema,name,layout_digest,viewport{width,height},rects[{id,x,y,w,h,visible}],overflow[{id,reason}],panel_count,visible_count,resolved_digest}", workspace_layout_cmd.cmd_resolve)
    p.add_argument("name", nargs="?", default=None, metavar="NAME", help="可选：布局名（缺省 current.active）")
    p.add_argument("--viewport", default="1440x900", metavar="WxH", help="目标屏幕逻辑像素，如 1440x900/1024x768/800x600/480x360")

    p = _wl_leaf("reset-default", "写：reset-default [--at ISO8601] → active 恢复内置默认 writing 并持久化 current.json；原 active 非 writing 时向 history 追加 {action:reset,name:writing,from:旧 active,at}；custom 布局文件原样保留；已持久且已是 writing → already 零写；current 缺失（隐式默认）→ 写入 current.json 持久化且不追加历史；current 损坏拒绝 → nf-workspace-layout-operation/1", workspace_layout_cmd.cmd_reset_default)
    p.add_argument("--at", default=None, metavar="ISO8601", help="历史事件时间（缺省 UTC now）")

    p = _wl_leaf("verify", "只读零写 fail-closed：verify [NAME] [--expect-digest HEX64] | verify --resolved FILE|- → 指定布局/全部（内置+custom+current）/resolved 几何：closed schema、name/builtin 标志、created_at、by、panels 语义（已知 panel/region、id 唯一、同 region order 唯一、min<=max、列约束、恰好一个不可折叠 center editor）、id 公式、layout_digest 复算；active：schema、history 链/seq/action/from、active==末条 name、state_digest、active 指向布局存在且有效；resolved：schema、resolved_digest、独立几何不变量（整数非负、界内、无重叠、min/max、editor 可见、panel 全归属/overflow reason）并与按布局+viewport 复算逐字段等价；tamper→corrupt NF-WLT-003（exit3）；--expect-digest 不符→stale NF-WLT-004（exit3）；一次列全 issues；不修复不重建 → nf-workspace-layout-verify/1", workspace_layout_cmd.cmd_verify)
    p.add_argument("name", nargs="?", default=None, metavar="NAME", help="可选：只验指定布局（缺省验内置+custom+current）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 layout_digest 不符→stale NF-WLT-004（只能与 NAME 同用）")
    p.add_argument("--resolved", default=None, metavar="FILE|-", help="校验一份 nf-workspace-layout-resolved/1（如 resolve 输出；篡改 rects/digest/重签后几何不符→corrupt NF-WLT-003）")

    # ---------------------------------------------------------------- side-by-side (V7-70)
    sbp = sub.add_parser(
        "side-by-side",
        help="V7-70 并排对比视图（nf-side-by-side-view/1）：给定左右两个真实文本源（kind doc|version|form）生成对齐行 rows equal|changed|added|removed，每行带 highlight{kind,label,mark} 文本标签/符号；view --offset --limit [--all] 窗口化只读双列；scroll --to-row|--offset|--ratio 返回左右同步 anchors（同 row、line numbers、percent）；jump ROW --side left|right 回真实源 path/pointer/quote/digest，缺侧 005；verify 复算 schema/id/ref digest/view_digest/rows，tamper 003、stale 004；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-70 并排对比视图 nf-side-by-side-view/1：create|show|view|scroll|jump|verify|list；两文档/两版本/两形态并排对齐、差异文本高亮、同步滚动 anchors、只读窗口化、jump 回原对象、tamper/stale",
    )
    _add_json_flag(sbp)
    sbp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（side-by-side-views/ 与左右源文件所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；读命令缺根不创建）")
    sbsub = sbp.add_subparsers(dest="side_by_side_cmd", required=True, parser_class=NfParser)

    def _sb_leaf(name, help_text, func):
        cp = leaf(sbsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _sb_leaf("create", "唯一写命令（不覆盖）：create --left PATH --right PATH [--left-kind doc|version|form] [--right-kind doc|version|form] [--left-label LABEL] [--right-label LABEL] [--at ISO8601] [--by WHO] → 读 --root 内两个真实 UTF-8 源（禁 BOM/NUL，<=1MiB），SequenceMatcher 按行对齐 rows（equal/changed/added/removed；replace 逐行配对 changed，余下 removed/added），每行带固定 highlight{kind,label,mark}：equal=相同/=/changed=改动/~ / added=新增/+ / removed=删除/-；left_ref/right_ref{label,kind,path,sha256,bytes,digest} 摘要基于源原始字节；id=sbs_+digest(...)[:16]、view_digest 复算；写 <root>/side-by-side-views/<id>.json（canonical+LF 原子写）；同内容幂等 already，同 id 异内容/损坏拒绝 NF-SBS-005 → nf-side-by-side-operation/1", side_by_side_cmd.cmd_create)
    p.add_argument("--left", required=True, metavar="PATH", help="左侧真实源文件（--root 内相对 POSIX 路径，如 sources/draft.md 或 versions/v1/text.md）")
    p.add_argument("--right", required=True, metavar="PATH", help="右侧真实源文件（--root 内相对 POSIX 路径）")
    p.add_argument("--left-kind", dest="left_kind", default="doc", help="左源类别 doc|version|form（缺省 doc）")
    p.add_argument("--right-kind", dest="right_kind", default="doc", help="右源类别 doc|version|form（缺省 doc）")
    p.add_argument("--left-label", dest="left_label", default=None, metavar="LABEL", help="左源标签（1..80 字符；缺省文件名）")
    p.add_argument("--right-label", dest="right_label", default=None, metavar="LABEL", help="右源标签（1..80 字符；缺省文件名）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="创建时间（缺省 UTC now；参与 id/view_digest）")
    p.add_argument("--by", default=None, metavar="WHO", help="作者标识（1..80 字符；缺省 nf-side-by-side）")

    p = _sb_leaf("show", "只读 fail-closed：show VIEW [--expect-digest HEX64] → 复算（篡改→NF-SBS-003；源变/缺或 expect 不符→NF-SBS-004）→ nf-side-by-side-show/1 {schema,id,view_path,state:current,verified:true,view(完整 nf-side-by-side-view/1 记录),human,show_digest}", side_by_side_cmd.cmd_show)
    p.add_argument("view", metavar="VIEW", help="并排视图 id sbs_<16hex> 或 --root 内视图路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 view_digest 不符→stale NF-SBS-004")

    p = _sb_leaf("view", "只读窗口化双列：view VIEW [--offset N=0] [--limit N=20(1..500)] [--all] [--expect-digest HEX64] → 先复算 fail-closed；返回 nf-side-by-side-window/1 {schema,id,view_path,view_digest,left_ref,right_ref,offset,limit,all,total_rows,row_count,has_prev,has_next,counts,legend,rows(每行保留绝对 index、op、left?/right?{line,text}、highlight{kind,label,mark}),human,window_digest}；左右两列共享同一 rows 索引；--offset<0/--limit<1 或 >500/--offset>=total_rows/--all 与 --offset|--limit 同用→NF-SBS-001；--all 返回全量（offset=0,limit=total_rows）；只读零写", side_by_side_cmd.cmd_view)
    p.add_argument("view", metavar="VIEW", help="并排视图 id 或 --root 内视图路径")
    p.add_argument("--offset", default=None, metavar="N", help="0-based 起始行（缺省 0；须 < total_rows）")
    p.add_argument("--limit", default=None, metavar="N", help="窗口行数 1..500（缺省 20）")
    p.add_argument("--all", action="store_true", help="返回全量 rows（不能与 --offset/--limit 同用）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 view_digest 不符→stale NF-SBS-004")

    p = _sb_leaf("scroll", "只读同步滚动：scroll VIEW (--to-row ROW | --offset ROW | --ratio R) [--expect-digest HEX64] → 先复算 fail-closed；ROW 0-based 须 < row_count、--ratio 0..1（<=6 位小数，四舍五入到最近 row，0→首行、1→末行），三选一否则 NF-SBS-001；percent=round(100*row/(row_count-1))（单行 100）→ nf-side-by-side-scroll/1 {schema,id,view_path,view_digest,mode:to-row|offset|ratio,requested,row_index,row_count,percent,same_row:true,at_top,at_bottom,row,left_anchor,right_anchor,left_ref,right_ref,legend,human,scroll_digest}；anchor={side,label,row,row_count,present,line|null,pointer|null,percent,text|null}：左右 anchors 的 row 均等于 row_index 且 percent 相同；added 行左 anchor present=false（line/pointer/text null），removed 行右 anchor present=false，定位行号仍来自对应源行；只读零写", side_by_side_cmd.cmd_scroll)
    p.add_argument("view", metavar="VIEW", help="并排视图 id 或 --root 内视图路径")
    p.add_argument("--to-row", dest="to_row", default=None, metavar="ROW", help="滚到指定 0-based 行索引（越界拒）")
    p.add_argument("--offset", default=None, metavar="ROW", help="同 --to-row：绝对行偏移（0-based）")
    p.add_argument("--ratio", default=None, metavar="R", help="0..1 比例：0→首行，1→末行，四舍五入到最近行")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 view_digest 不符→stale NF-SBS-004")

    p = _sb_leaf("jump", "只读 fail-closed：jump VIEW ROW --side left|right [--expect-digest HEX64] → 先复算视图；ROW 0-based 须在 rows 范围；请求侧无源块→NF-SBS-005（added 只有 right / removed 只有 left）；实时重读该侧真实源文件校验 sha256+bytes 后解析 /lines/<line> 整行：quote 必须等于视图 cell.text，否则 NF-SBS-003；源变/缺→NF-SBS-004 → nf-side-by-side-jump/1 {schema,view_id,view_digest,row_index,op,side,source(ref),path,pointer:/lines/N,line,quote,quote_digest:digest(quote),digest:sha256(源原始字节),source_digest,ref_digest,located{path,pointer,line,quote},source_status:ok,state:current,verified:true,human,jump_digest}", side_by_side_cmd.cmd_jump)
    p.add_argument("view", metavar="VIEW", help="并排视图 id 或 --root 内视图路径")
    p.add_argument("row", metavar="ROW", help="0-based 对齐行索引")
    p.add_argument("--side", required=True, choices=["left", "right"], help="跳回左列 left 或右列 right 的原始 source")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 view_digest 不符→stale NF-SBS-004")

    p = _sb_leaf("verify", "只读零写 fail-closed：verify [VIEW] [--expect-digest HEX64] → 指定视图或缺省扫描 <root>/side-by-side-views/*.json 全部：严格解析、closed schema、id 公式、left_ref/right_ref.digest、view_digest、created_at/by、行语义（index 连续、op/单元格存在规则、equal 左右文本相同、行号严格递增、highlight 固定文本标签表、counts/row_count 与 rows 一致）、文件名与 id；由当前左右源重算 rows/counts 逐字段等价，源 sha256/bytes 必须与 ref 相同（源变/缺→stale）；tamper（任一字段/rows/highlight/left/right/ref/digest 被改，含重签后语义或重算不符）→invalid NF-SBS-003 exit3；--expect-digest 不符或源变/缺→stale NF-SBS-004 exit3；空/缺目录空清单 verified=true exit0 不建目录；不修复不重建 → nf-side-by-side-verify/1 {schema,scope:one|all,target,state:current|stale|invalid,verified,counts{items,current,stale,invalid},items[{kind,path,id,valid,state,view_digest,issues[{code,kind,message,path?}]}],verify_digest}", side_by_side_cmd.cmd_verify)
    p.add_argument("view", nargs="?", default=None, metavar="VIEW", help="可选：只验指定视图 id 或路径（缺省验全部）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 view_digest 不符→stale NF-SBS-004（只能与 VIEW 同用）")

    p = _sb_leaf("list", "只读：list → 扫描 --root/side-by-side-views/*.json 逐份复算（invalid/stale 不静默跳过）→ nf-side-by-side-list/1 {schema,root,count,counts{views,current,stale,invalid},views[{id,view_path,state,valid,view_digest,left_label,left_kind,right_label,right_kind,row_count,change_count,issue_codes,issues}],list_digest}；空/缺失 root→空清单 exit0 不建目录", side_by_side_cmd.cmd_list)


    # ---------------------------------------------------------------- window-object (V7-71)
    wop = sub.add_parser(
        "window-object",
        help="V7-71 多窗口冲突锁（nf-window-object/1 + nf-window-conflict/1）：对象 fields 快照版本 v1..+history；窗口 open 取 base_version/object_digest；commit 用 compare-and-swap：基于当前版本→写新版本，基于旧 base（stale base）→绝不覆盖当前对象，只创建 open conflict（保存 base/current/proposed 三份内容+逐差异字段 path/行范围定位）并提示 NF-WOB-006；resolve 必须具名人类 --by + 非空 --reason：choice current 保持对象字节不变并标记 resolved，choice proposed 把 proposed 原样写成新版本并追加 history/resolution.result_version；旧版本可 get --version N 查；tamper→NF-WOB-003、--expect-digest 不符/过期冲突→NF-WOB-004；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-71 多窗口冲突锁 nf-window-object/1 + nf-window-conflict/1：init|open|get|commit|conflicts|show-conflict|resolve|verify|list；乐观锁 CAS + 冲突记录 + 人工选择，不静默覆盖旧值，冲突有定位，选后写回一致",
    )
    _add_json_flag(wop)
    wop.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（window-objects/、window-conflicts/、window-sessions/ 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；读命令缺根不创建）")
    wosub = wop.add_subparsers(dest="window_object_cmd", required=True, parser_class=NfParser)

    def _wo_leaf(name, help_text, func):
        cp = leaf(wosub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _wo_leaf("init", "写：init --name NAME --content FILE|- [--at ISO8601] → 读严格 JSON content（非空对象：字段名 [A-Za-z0-9][A-Za-z0-9_.-]{0,31} → 文本字符串；1..32 字段、每字段 <=20000 字符、<=1MiB、禁 CR/NUL/BOM/浮点/未知类型）建对象 v1：id=wob_+digest({schema:nf-window-object-id/1,name,created_at,content_digest})[:16]；history[0]={version:1,window:init,base_version:0,at,content,content_digest,prev_digest:null,source:init,conflict_id:null,change_digest=digest({schema:nf-window-history-entry/1,...条目去 change_digest})}；object_digest=digest(对象去 object_digest)；写 <root>/window-objects/objects/<id>.json（canonical+LF 原子写）；同 id 已存在且字节相同→already 零写，内容不同/损坏→NF-WOB-005 拒绝覆盖；其余非法→NF-WOB-001、输入文件缺失→NF-WOB-002 → nf-window-object-operation/1", window_object_cmd.cmd_init)
    p.add_argument("--name", required=True, metavar="NAME", help="对象名（1..80 字符，无首尾空白/控制字符）")
    p.add_argument("--content", required=True, metavar="FILE|-", help="内容 JSON 文件或 - (stdin)：字段名 → 文本字符串的非空对象")
    p.add_argument("--at", default=None, metavar="ISO8601", help="创建时间（缺省 UTC now；参与 id/change_digest）")

    p = _wo_leaf("open", "写：open --window WIN --object OBJ [--at ISO8601] [--expect-digest HEX64] → 先验对象（invalid 003 / 缺 002 / expect 不符 004 零写）；记录窗口 base：<root>/window-sessions/<window>.json（nf-window-session/1 {schema,window,opens:{wob_id:{object_id,base_version,content_digest,object_digest,opened_at}},updated_at,session_digest}）；同一窗口可打开多对象；同对象已是当前 base 且摘要一致→already 零写，否则刷新 base=当前 version 并写会话 → nf-window-object-open/1 {schema,action,changed,written,window,object_id,object_path,session_path,base_version,content_digest,object_digest,opened_at,session,human,open_digest}", window_object_cmd.cmd_open)
    p.add_argument("--window", required=True, metavar="WIN", help="窗口 id（[A-Za-z0-9][A-Za-z0-9_.-]{0,31}；不得为 init）")
    p.add_argument("--object", required=True, metavar="OBJ", help="对象 id wob_<16hex> 或 --root 内对象记录路径")
    p.add_argument("--at", default=None, metavar="ISO8601", help="打开时间（缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 object_digest 不符→stale NF-WOB-004")

    p = _wo_leaf("get", "只读 fail-closed：get OBJ [--version N] [--expect-digest HEX64] → 先验对象（篡改→NF-WOB-003）；--version 1..当前 version：返回历史任意版本完整 content 与 view_record（旧版本可查）；--expect-digest 与当前 object_digest 不符→NF-WOB-004；另返回完整 object/history → nf-window-object-show/1 {schema,id,name,object_path,state:current,verified:true,current_version,current_digest,selected_version,is_current,content,content_digest,view_record,object,human,show_digest}", window_object_cmd.cmd_get)
    p.add_argument("object", metavar="OBJ", help="对象 id wob_<16hex> 或 --root 内对象记录路径")
    p.add_argument("--version", default=None, metavar="N", help="查看指定版本 1..当前 version（缺省当前版本）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 object_digest 不符→stale NF-WOB-004")

    p = _wo_leaf("commit", "写：commit --window WIN --object OBJ --proposed FILE|- [--at ISO8601] [--base-version N] [--expect-digest HEX64] → 先验对象（003/002）与 expect（与当前 object_digest 不符→004 零写）；读窗口会话 base（无会话须显式 --base-version，且给 --base-version 时必须等于会话 base），提议 content 严格校验（非法→001 零写）；base==当前 version：同内容→005 零写；否则追加新版本（history {version=old+1,window,base_version=old,at,content=proposed,content_digest,prev_digest=旧 change_digest,source:commit,conflict_id:null,change_digest}，version/object_digest 一致重算）并推进该窗口会话 base→新 version；base<当前 version（stale base）：绝不写对象，创建/复用 open conflict（seq 递增、id 确定、保存 base/current/proposed 与逐差异字段 locations），对象字节与 object_digest 原样不动，窗口会话不前进；返回失败 NF-WOB-006（exit1）且 result 为带 conflict+prompt 的 nf-window-object-operation/1（action:conflict）；成功→action:commit", window_object_cmd.cmd_commit)
    p.add_argument("--window", required=True, metavar="WIN", help="提交窗口 id")
    p.add_argument("--object", required=True, metavar="OBJ", help="对象 id 或 --root 内对象记录路径")
    p.add_argument("--proposed", required=True, metavar="FILE|-", help="提议内容 JSON 文件或 - (stdin)：字段名 → 文本字符串")
    p.add_argument("--at", default=None, metavar="ISO8601", help="提交时间（缺省 UTC now）")
    p.add_argument("--base-version", dest="base_version", default=None, metavar="N", help="显式 base 版本（可选；须与会话 base 一致）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 object_digest 不符→NF-WOB-004 零写（不建冲突）")

    p = _wo_leaf("conflicts", "只读：conflicts [OBJECT] [--object OBJ] [--status all|open|resolved] [--expect-digest HEX64] → 扫描 --root/window-conflicts/*.json（或指定对象）逐份复算：invalid 不静默跳过；open 且对象已前进→state:stale；返回每条完整 conflict 与 open 的冲突提示 prompt → nf-window-object-conflicts/1 {schema,root,object_id,status_filter,count,counts{total,open,resolved,stale,invalid},conflicts[{id,conflict_path,object_id,object_name,window,base_version,current_version,conflict_status,state,created_at,conflict_digest,issues,conflict,prompt}],human,conflicts_digest}", window_object_cmd.cmd_conflicts)
    p.add_argument("object", nargs="?", default=None, metavar="OBJECT", help="可选：只看该对象的冲突（wob_ id 或 --root 内路径）")
    p.add_argument("--object", dest="object_opt", default=None, metavar="OBJ", help="同上（--object 别名；与位置参数同时给须一致）")
    p.add_argument("--status", default="all", metavar="all|open|resolved", help="按冲突 status 过滤（缺省 all；open 含过期 open 的 stale 条目）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="仅与对象同用：与 object_digest 不符→NF-WOB-004")

    p = _wo_leaf("show-conflict", "只读 fail-closed：show-conflict CONFLICT [--expect-digest HEX64] → 复算冲突（closed schema/id/各 digest/locations 由 base/current/proposed 重建/status+resolution 语义/与对象 history/当前版本关联）；篡改→NF-WOB-003；对象已前进使 open 冲突过期→NF-WOB-004；--expect-digest 与 conflict_digest 不符→004；提示含 what/who/when/逐字段定位/解决指引 → nf-window-object-conflict-show/1 {schema,id,conflict_path,state:current,verified:true,conflict,object_version,conflict_status,human,show_digest}", window_object_cmd.cmd_show_conflict)
    p.add_argument("conflict", metavar="CONFLICT", help="冲突 id wcf_<16hex> 或 --root 内冲突记录路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 conflict_digest 不符→stale NF-WOB-004")

    p = _wo_leaf("resolve", "写（人工选择写回）：resolve CONFLICT --choice current|proposed --by HUMAN --reason TEXT [--at ISO8601] [--expect-digest HEX64] → 先验冲突（003；过期→004）与 expect（与 conflict_digest 不符→004 零写）；--by 必须具名人类（human:<name> 或普通名字；拒空、裸 human、ai/bot/model/gpt/llm/agent/machine/auto/system 等机器样身份）且 --reason 非空（否则 NF-WOB-005 零写）；仅 open 可 resolve（重复/已解决→NF-WOB-005 零写）；对象当前 version/content 必须等于冲突 current_version/current_content（否则 004 零写）；choice=current：对象字节与 object_digest 完全不变，冲突 status:resolved, resolution{choice:current,by,at,reason,result_version:current_version,result_digest:current_digest}；choice=proposed：对象写新版本 v=current+1（content 精确等于 proposed_content，追加 history{window:冲突窗口,base_version:旧 version,at,source:resolve,conflict_id,prev_digest:旧 change_digest}，version/history/object_digest 一致重算），冲突 resolution{choice:proposed,...,result_version:v,result_digest:proposed_digest}，旧版本全部保留；两选择都写回冲突 resolved 并重算 conflict_digest → nf-window-object-operation/1 {schema,action:resolved,...}", window_object_cmd.cmd_resolve)
    p.add_argument("conflict", metavar="CONFLICT", help="冲突 id wcf_<16hex> 或 --root 内冲突记录路径")
    p.add_argument("--choice", required=True, metavar="current|proposed", help="保留当前版本 current（不写对象）或采纳提议 proposed（写新版本）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类解决者（必填；如 human:alice；机器/模型样身份拒）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空解决原因（必填，1..500 字符）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="解决时间（缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与当前 conflict_digest 不符→stale NF-WOB-004")

    p = _wo_leaf("verify", "只读零写 fail-closed：verify [TARGET] [--expect-digest HEX64] → 指定 wob_ 对象 / wcf_ 冲突 / --root 内记录路径，或缺省扫描全部 window-objects/objects/*.json、window-conflicts/*.json、window-sessions/*.json：严格解析、closed schema、id 公式、object_digest/conflict_digest/session_digest、对象 history/version/content/change_digest 链/prev_digest、conflict 各 content digest/locations 重建/status+resolution（人类 by/非空 reason/result_version/result_digest）/与对象 history 关联/open 冲突对象前进→stale、session digest/opens base 与对象 history 一致；tamper（含重签后语义不合法）→invalid NF-WOB-003 exit3；--expect-digest 不符或 open 冲突对象已前进/引用对象缺失→stale NF-WOB-004 exit3；一次列全 issues；空/缺 root→空清单 current exit0 不建目录；不修复不重建 → nf-window-object-verify/1 {schema,scope:one|all,target,state:current|stale|invalid,verified,counts{items,current,stale,invalid},items[{kind:object|conflict|session,path,id,valid,state,digest,issues[{code,kind:integrity|stale,message,path?}],object_id?}],verify_digest}", window_object_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：wob_/wcf_ id 或 --root 内记录路径（缺省全部对象+冲突+会话）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选乐观并发：与指定目标的 object_digest/conflict_digest/session_digest 不符→stale NF-WOB-004（只能与 TARGET 同用）")

    p = _wo_leaf("list", "只读：list → 扫描 --root/window-objects/objects/*.json 逐份复算（invalid 不静默跳过）→ nf-window-object-list/1 {schema,root,count,counts{objects,current,invalid},objects[{id,name,path,state,valid,version,object_digest,updated_at,issue_codes,issues}],list_digest}；空/缺失 root→空清单 exit0 不建目录", window_object_cmd.cmd_list)

    # ---------------------------------------------------------------- inline-help (V7-72)
    ihp = sub.add_parser(
        "inline-help",
        help="V7-72 就地帮助（nf-inline-help/1）：按当前对象/话题或错误码从权威数据（真实 parser help、schema title/description、error_codes.json message/fix、bindings 示例）生成小把手 what/next_steps/example_command，带 sources digest；hint|show 输出帮助，--error 给错误码 message+fix，未登记/未绑定 NF-IHL-002 not_found 不编造；example 必须被真实 build_parser().parse_args 接受且属于只读白名单，verify 复算 parser/schema/error/bindings digest，tamper→NF-IHL-003、stale→NF-IHL-004；do 通过真实 nf_app 子进程执行白名单只读示例并返回命令/exit/result摘要，零业务写入；enable|disable 持久 inline-help/settings.json 开关（digest 防篡改），关闭后 hint 返回 enabled=false/hidden=true exit0 不报错，enable 恢复；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-72 就地帮助 nf-inline-help/1：hint|show|do|enable|disable|list|verify；按对象/错误码数据驱动 what/next/example + sources digest，一键只读照做，可关，tamper/stale",
    )
    _add_json_flag(ihp)
    ihp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（inline-help/settings.json 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；读命令不创建目录）")
    ihp.add_argument("--bindings", default=argparse.SUPPRESS, metavar="FILE", help="可选：替代 bindings JSON（默认 app/fixtures/inline_help/bindings.json；须 bindings_digest 自洽且源摘要钉住）")
    ihsub = ihp.add_subparsers(dest="inline_help_cmd", required=True, parser_class=NfParser)

    def _ih_leaf(name, help_text, func):
        cp = leaf(ihsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--bindings", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    def _ih_context_args(cp):
        cp.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：topic 名（如 window-object / inline-help）或错误码（NF-...）；缺省 topic inline-help；与 --topic/--object/--error 互斥")
        cp.add_argument("--topic", dest="topic_opt", default=None, metavar="TOPIC", help="上下文：kind=topic 的绑定话题（如 inline-help）")
        cp.add_argument("--object", dest="object_opt", default=None, metavar="OBJECT", help="上下文：object 类型/对象话题（如 window-object / side-by-side / workspace-layout / permission）")
        cp.add_argument("--error", dest="error_code", default=None, metavar="CODE", help="上下文：error_codes.json 中真实错误码（如 NF-WOB-006）；help 的 what=message、next_steps[0]=fix")

    p = _ih_leaf("hint", "只读：hint [TARGET] [--topic T|--object O|--error CODE] [--expect-digest HEX64] → 读 settings（缺失=默认开启；损坏/篡改→NF-IHL-003）；关闭时返回 nf-inline-help-hidden/1 {schema,context,enabled:false,hidden:true,hidden_digest} exit0 不报错不泄露帮助；开启时按上下文从真实 parser help/schema/error_codes.json/bindings 生成 nf-inline-help/1 {schema,context{kind object|error|topic,key},title,what,next_steps[],example_command|null,example_argv[],example_available,enabled:true,hidden:false,sources[{type,path,pointer,digest}],help_digest}；未登记错误码/未绑定话题→NF-IHL-002 且 result nf-inline-help-not-found/1 不编造；无示例→example_command:null 明说无；示例被真实 parser 解析且只读白名单；--expect-digest 与 help_digest 不符→NF-IHL-004", inline_help_cmd.cmd_hint)
    _ih_context_args(p)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 help_digest 不符→stale NF-IHL-004")

    p = _ih_leaf("show", "只读：show 同 hint（显式查看当前上下文帮助；仍尊重持久开关：关闭时 hidden exit0 不报错）→ nf-inline-help/1 | nf-inline-help-hidden/1", inline_help_cmd.cmd_show)
    _ih_context_args(p)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 help_digest 不符→stale NF-IHL-004")

    p = _ih_leaf("do", "一键照做（只读）：do [TARGET] [--topic T|--object O|--error CODE] → 开关关闭时返回 nf-inline-help-do/1 {executed:false,enabled:false,hidden:true,reason:disabled} exit0 不执行；无示例→NF-IHL-006（reason:no_example，不编命令）；开启且有示例：用真实 python -m nf_app 子进程执行 bindings 的 example_argv（仅安全只读白名单：window-object list/verify、side-by-side list、workspace-layout list、permission list、inline-help list/verify/hint/show；自动注入当前 --root，禁 --root 在绑定 argv 中），捕获真实 stdout 信封 → nf-inline-help-do/1 {schema,executed:true,enabled:true,hidden:false,reason:ok,context,title,example_command,example_argv,executed_argv,exit_code,ok,result_summary{schema,kind,keys,digest},result_digest,stdout_digest,do_digest}；子进程失败→NF-IHL-005 且 result 为完整 do 记录；不写业务数据、不绕过同意", inline_help_cmd.cmd_do)
    _ih_context_args(p)

    p = _ih_leaf("enable", "写（持久开关）：enable [--at ISO8601] → 读/验证 inline-help/settings.json（缺失=默认开启；损坏/篡改→NF-IHL-003 不覆盖）；写入 canonical+LF {schema:nf-inline-help-settings/1,enabled:true,updated_at,digest}；已开启且已持久→already 零写；返回 nf-inline-help-toggle/1 {schema,action:enable,changed,already,enabled:true,settings, toggle_digest}", inline_help_cmd.cmd_enable)
    p.add_argument("--at", default=None, metavar="ISO8601", help="切换时间（缺省 UTC now；须带时区 ISO8601）")

    p = _ih_leaf("disable", "写（持久开关）：disable [--at ISO8601] → 写入 settings enabled=false（新进程 hint 返回 enabled:false/hidden:true exit0，do 不执行，不报错）；已关闭且已持久→already 零写；返回 nf-inline-help-toggle/1 {schema,action:disable,changed,already,enabled:false,settings,toggle_digest}", inline_help_cmd.cmd_disable)
    p.add_argument("--at", default=None, metavar="ISO8601", help="切换时间（缺省 UTC now；须带时区 ISO8601）")

    p = _ih_leaf("list", "只读：list → 读 settings 与 bindings，逐 topic/error 绑定检查 parser_digest/schema_digest/error_digests/示例 parse+白名单；返回 nf-inline-help-list/1 {schema,enabled,count,topics[{topic,kind,title,help_command,schema_path,error_codes,example_available,example_command,state:current|stale|invalid,issues}],errors[{error_code,topic,example_available,example_command,state,issues}],list_digest}；bindings/settings 无效→NF-IHL-003", inline_help_cmd.cmd_list)

    p = _ih_leaf("verify", "只读零写 fail-closed：verify [TARGET] [--expect-digest HEX64] | verify --help-file FILE|- [--expect-digest HEX64] → 校验 settings closed schema/digest；bindings_digest/字段/引用；每 topic 的 parser_digest（命令缺失或 help/description/subcommands 变化→stale）/schema 文件缺失或 digest 变化→stale/error_codes 绑定码缺失或 message/fix 变化→stale/example 在白名单且被真实 parser 接受（否则 invalid）；bound error 同样校验；--help-file 校验 nf-inline-help/1 closed 结构、help_digest 复算、与当前权威源重建逐字节一致（tamper→invalid，源漂移→stale）；--expect-digest 与 verify_digest 不符→stale；返回 nf-inline-help-verify/1 {schema,state:current|stale|invalid,verified,enabled,scope:all|one|help,target,counts{topics,errors,issues,invalid,stale},issues[{code,kind:integrity|stale,message,path?}],bindings_digest,settings_digest,verify_digest}；invalid→NF-IHL-003 exit3 带 report，stale→NF-IHL-004 exit3 带 report；不修复不重建", inline_help_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：topic 名或错误码（缺省校验全部 topic+error 绑定及 settings）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 verify_digest 不符→stale NF-IHL-004")
    p.add_argument("--help-file", dest="help_file", default=None, metavar="FILE|-", help="校验一份 nf-inline-help/1 记录（篡改→invalid；源漂移→stale）；与 TARGET 不可同给")

    # ---------------------------------------------------------------- context-action-bar (V7-73)
    cabp = sub.add_parser(
        "context-action-bar",
        help="V7-73 上下文动作条（nf-context-action-bar/1）：选中对象(kind/id/digest)持久到 <root>/context-action-bar/selection.json；bar/actions/show 只返回该 object kind 可用的动作（来自 V6-04 能力注册表 app/capability-registry.json + 真实 CLI parser 叶子命令 + bindings 的 shortcut/title/command_template/object_kinds 数据绑定；description 取注册表 summary）；search 只在当前对象可用动作内按 id/title/description/shortcut 大小写不敏感子串匹配；未知 kind 返回空动作诚实说明；actions 含快捷键(bar 内唯一)、requires(consent)、enabled、command_path；verify 复算 bindings/registry/parser 摘要与模板 parse、selection/bar tamper→NF-CAB-003、stale→NF-CAB-004；纯 Python，未接 Rust op / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-73 上下文动作条 nf-context-action-bar/1：select|bar|actions|search|show|verify|list；按选中对象过滤注册表动作 + 快捷键 + 范围内搜索 + tamper/stale",
    )
    _add_json_flag(cabp)
    cabp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（context-action-bar/selection.json 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；读命令缺根不创建）")
    cabp.add_argument("--bindings", default=argparse.SUPPRESS, metavar="FILE", help="可选：替代 bindings JSON（默认 app/fixtures/context_action_bar/bindings.json；须 bindings_digest 自洽且 registry/parser 摘要 pin 住）")
    cabp.add_argument("--registry", default=argparse.SUPPRESS, metavar="FILE", help="可选：替代能力注册表 JSON（默认 app/capability-registry.json；须 registry_digest 自洽）")
    cabsub = cabp.add_subparsers(dest="context_action_bar_cmd", required=True, parser_class=NfParser)

    def _cab_leaf(name, help_text, func):
        cp = leaf(cabsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--bindings", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--registry", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    def _cab_context(cp):
        cp.add_argument("--kind", dest="kind_opt", default=None, metavar="KIND", help="可选：显式对象 kind（与 --id 同给；缺省用持久 selection）")
        cp.add_argument("--id", dest="id_opt", default=None, metavar="ID", help="可选：显式对象 id（与 --kind 同给；不写 selection）")
        cp.add_argument("--digest", dest="digest_opt", default=None, metavar="HEX64", help="可选：显式对象 digest（必须配 --kind --id；不写 selection）")

    p = _cab_leaf("select", "写（持久选择）：select --kind KIND --id ID [--digest HEX64] [--at ISO8601] → 校验 bindings，读/验 <root>/context-action-bar/selection.json（损坏/篡改→NF-CAB-003 不覆盖）；写入 canonical+LF {schema:nf-context-action-bar-selection/1,selection{kind,id,digest?},updated_at,selection_digest}；同选择幂等 already=true changed=false 零写；未知 kind 也合法持久（bar 将空动作诚实说明）；返回 nf-context-action-bar-select/1 {schema,action:select,changed,already,state,state_path,select_digest}", context_action_bar_cmd.cmd_select)
    p.add_argument("--kind", required=True, metavar="KIND", help="选中对象类型（如 slot_task / task_center_task / candidate / reading_set；未登记 kind 也接受→空动作）")
    p.add_argument("--id", required=True, metavar="ID", help="选中对象 id（1..160 字符，无首尾空白/控制字符）")
    p.add_argument("--digest", default=None, metavar="HEX64", help="可选：对象内容摘要（64 位小写 hex）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="选择时间（缺省 UTC now；须带时区 ISO8601）")

    p = _cab_leaf("bar", "只读：bar [--kind KIND --id ID [--digest HEX64]] [--expect-digest HEX64] [--root] → 读持久 selection（缺失→NF-CAB-002 无选择）；从能力注册表+真实 parser+bindings 生成 nf-context-action-bar/1 {schema,selection,actions[{id,title,description,shortcut,command_template,command_path,object_kinds,requires,enabled,read_only,consent_required,capability}],count,known_kind,message,registry_digest,registry_version,bindings_digest,sources,bar_digest}；只含该 kind 可用动作；未知 kind→count:0,known_kind:false 空动作 exit0；tamper→003、源漂移→004；--expect-digest 与 bar_digest 不符→stale 004", context_action_bar_cmd.cmd_bar)
    _cab_context(p)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 bar_digest 不符→stale NF-CAB-004")

    p = _cab_leaf("actions", "只读：actions 同 bar（显式动作列表视图，仍返回 nf-context-action-bar/1 相同记录与 bar_digest）", context_action_bar_cmd.cmd_actions)
    _cab_context(p)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 bar_digest 不符→stale NF-CAB-004")

    p = _cab_leaf("show", "只读：show 同 bar（显式查看当前对象动作条）", context_action_bar_cmd.cmd_show)
    _cab_context(p)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 bar_digest 不符→stale NF-CAB-004")

    p = _cab_leaf("search", "只读范围内搜：search [QUERY] [--query QUERY] [--kind KIND --id ID] [--expect-digest HEX64] → 只在当前对象可用动作内按 id/title/description/shortcut 大小写不敏感子串匹配；空/纯空白 query 按设计返回空 matches（不返回全部）；其它对象专属动作搜不到；返回 nf-context-action-bar-search/1 {schema,selection,query,matches,count,total_available,bar_digest,search_digest}", context_action_bar_cmd.cmd_search)
    _cab_context(p)
    p.add_argument("query_pos", nargs="?", default=None, metavar="QUERY", help="搜索词（0..200 字符；与 --query 二选一）")
    p.add_argument("--query", dest="query_opt", default=None, metavar="QUERY", help="搜索词（与位置参数 QUERY 二选一；空串→空结果）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 search_digest 不符→stale NF-CAB-004")

    p = _cab_leaf("verify", "只读零写 fail-closed：verify [TARGET_KIND] [--expect-digest HEX64] | verify --bar FILE|- [--expect-digest HEX64] → 复算 bindings closed schema/bindings_digest、能力注册表 registry_digest/原始字节 sha256、每个 action 的 registry_entry_digest/parser_digest（命令缺失/描述参数变化/模板不被 parser 接受→stale 004）、selection 状态 closed schema/digest；verify --bar 复算 bar closed schema/bar_digest 并与当前权威源重建逐字节比较（篡改/重签→invalid 003；源漂移→stale 004）；返回 nf-context-action-bar-verify/1 {schema,state:current|stale|invalid,verified,scope:all|one|bar,target,counts{kinds,actions,issues,invalid,stale},issues[{code,kind,message,path?}],bindings_digest,registry_digest,verify_digest}；invalid→NF-CAB-003 exit3 带报告；stale→NF-CAB-004 exit3 带报告；--expect-digest 与 verify_digest 不符→stale；未知 TARGET kind→NF-CAB-002", context_action_bar_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET_KIND", help="可选：只校验该 object kind 的 action 绑定（scope=one）；缺省校验全部")
    p.add_argument("--bar", dest="bar_file", default=None, metavar="FILE|-", help="校验一份 nf-context-action-bar/1 记录（篡改→invalid；源漂移→stale）；与 TARGET 不可同给")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 verify_digest 不符→stale NF-CAB-004")

    p = _cab_leaf("list", "只读目录：list → 读取 bindings/注册表/parser 并列出已登记 object kinds 与各自可用动作（id,title,shortcut）+当前 selection（缺失为 null）；返回 nf-context-action-bar-list/1 {schema,selection,kinds[{kind,title,description,action_count,actions}],bindings_digest,registry_digest,list_digest}", context_action_bar_cmd.cmd_list)

    # ---------------------------------------------------------------- drag-drop (V7-74)
    dndp = sub.add_parser(
        "drag-drop",
        help="V7-74 窗口间拖对象（nf-dnd-workspace/1 + nf-dnd-transfer/1）：纯 Python 工作区 <root>/drag-drop/workspace.json 有 windows(objects/assignments) + objects 注册表(asset|block|slot 带 type/digest/metadata，容器 slot/block 带 accepts/capacity=1) + transfers + history + workspace_digest。preview 只读判定 allowed/conflict/reasons(same_window/unsupported_type/source_missing/source_not_in_window/target_missing/target_kind_mismatch/target_not_in_window/stale_digest/window_missing)并给 effect；drop 合法无冲突才移动落位并写 before/after/state digest/tx_digest；目标占用→conflict 需 --confirm --by 具名人类 --reason，未确认零写，确认覆盖记录 previous_occupant/confirmation；undo TX 只恢复该次 placement 影响的切片，重复 undo/目标已被后来 transfer 改变则拒零写，历史保留、其他 transfer 不受影响；verify/tamper→NF-DND-003 invalid、--digest/--expect-digest 过期→NF-DND-004 stale；未接 Rust op / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-74 窗口间拖对象 nf-drag-drop-transfer/1：init|windows|preview|drop|undo|transfers|show|verify；跨窗口资产/块/槽位落位 + 合法/非法提示 + 冲突确认 + 可撤销 + tamper/stale",
    )
    _add_json_flag(dndp)
    dndp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（drag-drop/workspace.json 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；读命令缺根不创建）")
    dndsub = dndp.add_subparsers(dest="drag_drop_cmd", required=True, parser_class=NfParser)

    def _dnd_leaf(name, help_text, func):
        cp = leaf(dndsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _dnd_leaf("init", "写（初始化）：init --from FILE|- → 读取严格 JSON 种子并完整验 closed schema/摘要/语义；写 <root>/drag-drop/workspace.json（canonical+LF）；同内容重复 init 幂等 already 零写；已有不同内容或损坏→NF-DND-005/003 不覆盖；返回 nf-dnd-init/1", drag_drop_cmd.cmd_init)
    p.add_argument("--from", dest="from_file", required=True, metavar="FILE|-", help="种子 workspace JSON（nf-dnd-workspace/1，最终 LF，摘要自洽）")

    p = _dnd_leaf("windows", "只读：windows → 列两窗口 objects/assignments 与对象注册表（kind/type/digest/metadata/container/accepts/capacity）；返回 nf-dnd-windows/1；不创建 root", drag_drop_cmd.cmd_windows)

    def _dnd_args(cp, *, with_drop: bool = False):
        cp.add_argument("--from-window", required=True, metavar="WIN", help="源窗口（必须 != --to-window）")
        cp.add_argument("--object", required=True, metavar="KIND:ID", help="源对象引用，如 asset:asset_hero / block:block_intro / slot:slot_task_a")
        cp.add_argument("--to-window", required=True, metavar="WIN", help="目标窗口")
        cp.add_argument("--target", required=True, metavar="OBJECT", help="目标容器对象 id（注册表 slot/block 且声明 accepts）")
        cp.add_argument("--field", default=None, metavar="FIELD", help="目标槽位字段（缺省 slot；键 TARGET 或 TARGET#FIELD）")
        cp.add_argument("--digest", default=None, metavar="HEX64", help="可选：调用方持有的源对象摘要；过期/不符→stale_digest（preview invalid；drop NF-DND-004 零写）")
        if with_drop:
            cp.add_argument("--confirm", action="store_true", help="覆盖已占用目标必须显式确认（冲突时必须与 --by --reason 同用；未给则零写拒绝）")
            cp.add_argument("--by", default=None, metavar="HUMAN", help="确认/撤销人：具名人类（机器/模型样 token 被拒）")
            cp.add_argument("--reason", default=None, metavar="TEXT", help="确认覆盖原因（非空 <=500，无 CR/NUL）")
            cp.add_argument("--at", default=None, metavar="ISO8601", help="记录时间（缺省 UTC now）")

    p = _dnd_leaf("preview", "只读零写：preview --from-window W --object KIND:ID --to-window W --target OBJECT [--field FIELD] [--digest HEX64] → 返回 nf-dnd-preview/1 {allowed,conflict,requires_confirmation,already,reasons[{code,message}],effect|null,from_window,to_window,target_key,workspace_digest,state_digest,preview_digest}；reason 覆盖 window_missing/same_window/unsupported_type/source_missing/source_not_in_window/target_missing/target_kind_mismatch/target_not_in_window/stale_digest；合法给 effect（assign 的源/目标/accepts/previous_occupant/unassign_from）；非法 allowed=false 且不写", drag_drop_cmd.cmd_preview)
    _dnd_args(p)

    p = _dnd_leaf("drop", "写（提交放置）：drop --from-window W --object KIND:ID --to-window W --target OBJECT [--field] [--digest] [--confirm --by HUMAN --reason TEXT] [--at ISO] → 合法无冲突：把 source 从源窗口移到目标窗口并占目标槽，写 transfer（before/after 两窗口精确快照、before_digest/after_digest/state_digest/tx_digest、id dnt_<16hex>）+ history；非法→NF-DND-005（stale→004）result 为 nf-dnd-drop/1 rejected 零写；目标已占用→conflict，无 --confirm 零写 NF-DND-005；有 --confirm 必须 --by 具名人类 --reason，覆盖并记录 previous_occupant/confirmation；重复 drop 源已不在源窗口→005 零写", drag_drop_cmd.cmd_drop)
    _dnd_args(p, with_drop=True)

    p = _dnd_leaf("undo", "写（撤销单次放置）：undo TX [--at ISO] [--by HUMAN] [--reason TEXT] → 校验 workspace，仅 committed 可撤销；恢复该 transfer before 的目标占位/源窗口成员与原 assignment（隔离场景 restored_before=true 且 state==before_digest），transfer.status=undone + undo 信息、追加 undo 历史并保留全部 transfer/history；重复 undo→NF-DND-005 零写；目标已被后续 transfer 改变/占用、旧占位/原槽冲突→NF-DND-005 零写不动其他；返回 nf-dnd-undo/1", drag_drop_cmd.cmd_undo)
    p.add_argument("tx", metavar="TX", help="要撤销的 transfer id（dnt_<16hex>）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="撤销时间（缺省 UTC now）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="可选：撤销人（具名人类）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="可选：撤销原因")

    p = _dnd_leaf("transfers", "只读：transfers [--status all|committed|undone] → 列全部/过滤后的 nf-dnd-transfer/1 + counts{total,committed,undone}; 返回 nf-dnd-transfers/1", drag_drop_cmd.cmd_transfers)
    p.add_argument("--status", default="all", choices=["all", "committed", "undone"], help="按 status 过滤")

    p = _dnd_leaf("show", "只读：show [TX] → 返回 nf-dnd-show/1 {workspace(完整),transfer(指定或 null),workspace_digest,state_digest,show_digest}", drag_drop_cmd.cmd_show)
    p.add_argument("tx", nargs="?", default=None, metavar="TX", help="可选 transfer id")

    p = _dnd_leaf("verify", "只读零写 fail-closed：verify [TX] [--expect-digest HEX64] → 复算 workspace closed schema、objects 内容 digest、windows 成员/占位、transfers before/after 快照/digest/语义/id/tx_digest、history 链/尾摘要、workspace_digest；tamper→NF-DND-003 exit3 result 为 nf-dnd-verify/1 报告；--expect-digest 与 workspace_digest（或指定 TX 的 tx_digest）不符→NF-DND-004 stale exit3；current exit0", drag_drop_cmd.cmd_verify)
    p.add_argument("tx", nargs="?", default=None, metavar="TX", help="可选：以该 transfer 的 tx_digest 为 --expect-digest 基准（scope=transfer）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="期望当前摘要（不符→stale NF-DND-004）")

    # ---------------------------------------------------------------- work-mode (V7-75)
    wmp = sub.add_parser(
        "work-mode",
        help="V7-75 工作模式切换（nf-work-mode/1）：内置 gathering|writing|review|delivery|all，数据源 app/fixtures/work_mode/modes.json（--definitions/--modes-file 可覆盖）。universe.panels/actions 为全集，各模式 visible_panels/visible_actions 必须是子集且两两 distinct；required_entries 必要入口（mode:all/help:inline-help/undo/save + editor 面板）每模式必须包含，缺任一/universe 未声明 id/重复/all 非全量/非 all 未收窄/单模式削弱 required_entries/摘要不符 → 定义无效 NF-WM-003 拒（零写）。init --workspace FILE|- 把任意 JSON 工作现场（docs/drafts/selection/unsaved 等）原样写入 <root>/work-mode/state.json（workspace_digest=digest(workspace_state)）；switch 只改 active_mode/updated_at 并追加 history，workspace_state/workspace_digest 不变；view 给 visible/hidden 面板动作 + essential_entries_visible；current 新进程记住上次 mode；modes 只读定义全集；history 追加不覆盖；verify/tamper→NF-WM-003 invalid、定义源漂移/pin 不符或 --expect-digest 过期→NF-WM-004 stale；unknown switch → NF-WM-005 exit1 零写；already 同模式成功零写；未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-75 工作模式切换 nf-work-mode/1：init|switch|current|view|modes|history|verify；按阶段收窄可见面板与动作、切换保留 workspace_state、必要入口始终可见、随时回 all、记上次选择、tamper/stale",
    )
    _add_json_flag(wmp)
    wmp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（work-mode/state.json 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；只读/校验命令缺根不创建）")
    wmp.add_argument("--definitions", "--modes-file", dest="definitions", default=None, metavar="FILE", help="可选：模式定义源 JSON（缺省 app/fixtures/work_mode/modes.json）；源字节漂移→stale NF-WM-004")
    wmsub = wmp.add_subparsers(dest="work_mode_cmd", required=True, parser_class=NfParser)

    def _wm_leaf(name, help_text, func):
        cp = leaf(wmsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--definitions", "--modes-file", dest="definitions", default=None, metavar="FILE", help=argparse.SUPPRESS)
        return cp

    p = _wm_leaf("init", "写（初始化）：init --workspace FILE|- [--mode gathering|writing|review|delivery|all] [--at ISO8601] → 严格 JSON 读工作现场（任意 JSON：docs/drafts/selection/unsaved/tabs 等），写 <root>/work-mode/state.json（canonical+LF）：active_mode=--mode（缺省 gathering）、workspace_state 原样、workspace_digest=digest(workspace_state)、history=[]、definitions pin、state_digest；同内容重复 init 幂等 already 零写；已有不同内容/损坏→NF-WM-005/003 不覆盖；未知 mode→NF-WM-005 零写；返回 nf-work-mode-init/1", work_mode_cmd.cmd_init)
    p.add_argument("--workspace", required=True, metavar="FILE|-", help="工作现场 JSON 种子（任意 JSON；- 读 stdin）")
    p.add_argument("--mode", default="gathering", metavar="MODE", help="初始模式（gathering|writing|review|delivery|all；缺省 gathering）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="记录时间（缺省 UTC now）")

    p = _wm_leaf("switch", "写（切换模式）：switch MODE [--at ISO8601] [--expect-digest HEX64] → 校验定义/state/源 pin；只把 active_mode 改到 MODE、updated_at 更新、history 追加 {seq,from,to,at,workspace_digest}；workspace_state/workspace_digest 原样不变（workspace_preserved=true）；同模式→action=already 成功零写不追加 history；未知 MODE→NF-WM-005 exit1 零写；--expect-digest 与切换前 state_digest 不符→NF-WM-004 stale 零写；返回 nf-work-mode-switch/1 含完整 view；每次切换后随时可 switch all 回全量", work_mode_cmd.cmd_switch)
    p.add_argument("mode", metavar="MODE", help="目标模式 gathering|writing|review|delivery|all")
    p.add_argument("--at", default=None, metavar="ISO8601", help="记录时间（缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：调用方持有的切换前 state_digest；不符→stale NF-WM-004 零写")

    p = _wm_leaf("current", "只读：current [--expect-digest HEX64] → 新进程读持久 state，返回 nf-work-mode-current/1 {schema,initialized:true,active_mode,mode,title,state(完整含 workspace_state/workspace_digest/history),workspace_digest,history_count,last_switch,definitions_digest,definitions_sha256,state_digest,current_digest}；未初始化→NF-WM-002；tamper→NF-WM-003、源漂移/expect 不符→NF-WM-004", work_mode_cmd.cmd_current)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 current_digest 不符→stale NF-WM-004")

    p = _wm_leaf("view", "只读投影：view [MODE] [--mode MODE] [--expect-digest HEX64] → 按 active_mode（或 MODE 只读预览，不改 state）给 nf-work-mode-view/1 {schema,active_mode,mode,title,description,universe,visible_panels,visible_actions,hidden_panels,hidden_actions,counts,essential_entries{panels,actions},essential_entries_visible,mode_digest,definitions_digest,workspace_digest,state_digest,view_digest}；隐藏面板/动作仍存在（hidden_* 列出，全集-可见），切回 all 全量恢复；未知 MODE→NF-WM-005 零写；--expect-digest 与 view_digest 不符→stale NF-WM-004", work_mode_cmd.cmd_view)
    p.add_argument("mode_pos", nargs="?", default=None, metavar="MODE", help="可选：只读投影该模式（不改 active_mode）")
    p.add_argument("--mode", dest="mode_opt", default=None, metavar="MODE", help="可选：同位置参数 MODE（两者都给须一致）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 view_digest 不符→stale NF-WM-004")

    p = _wm_leaf("modes", "只读目录：modes [--expect-digest HEX64] → 读并校验定义源，返回 nf-work-mode-modes/1 {schema,count:5,universe,required_entries,modes[{id,mode,title,description,visible_panels,visible_actions,hidden_panels,hidden_actions,counts,mode_digest}],definitions_digest,definitions_sha256,modes_digest}；不读/不写 root，不需要初始化", work_mode_cmd.cmd_modes)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 modes_digest 不符→stale NF-WM-004")

    p = _wm_leaf("history", "只读：history [--expect-digest HEX64] → 返回 nf-work-mode-history/1 {schema,active_mode,count,history[{seq,from,to,at,workspace_digest}],workspace_digest,state_digest,definitions_digest,history_digest}；历史追加不覆盖；未初始化→NF-WM-002", work_mode_cmd.cmd_history)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 history_digest 不符→stale NF-WM-004")

    p = _wm_leaf("verify", "只读零写 fail-closed：verify [--expect-digest HEX64] → 复算定义源（closed schema/5 内置模式 distinct/每模式含必要入口/可见 id 均在 universe 无重复/all 全量/非 all 真收窄/mode_digest/definitions_digest）、state（closed schema/active/workspace_digest=digest(workspace_state)/history seq 链尾与 workspace_digest/definitions pin/state_digest）；定义源漂移→stale NF-WM-004；篡改（含重签后语义不自洽）→invalid NF-WM-003；--expect-digest 不符→stale NF-WM-004；返回 nf-work-mode-verify/1 报告（失败时 error.result 为完整报告）；current exit0；未初始化→NF-WM-002", work_mode_cmd.cmd_verify)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 verify_digest 不符→stale NF-WM-004")

    # ---------------------------------------------------------------- a11y-route (V7-76)
    arp = sub.add_parser(
        "a11y-route",
        help="V7-76 无障碍导航路由（nf-accessibility-route/1）：纯 Python 键盘/读屏全流程路由。landmarks(banner/navigation/main/complementary/contentinfo+name)、skip_links(必须至少一条跳 main)、nodes(role/label/description/shortcut/action/required；required 不可 aria-hidden)、focus_order(全部交互节点恰一次)、shortcuts 清单与节点 shortcut 一致覆盖、steps 键盘状态机。init 写 <root>/a11y-route/state.json 并 pin route/order 摘要；start→press/run 仅接受键盘键 Tab/Shift+Tab/Enter/Escape/Alt+A..Z|0..9，按定义状态机推进 current/step，完整序列到 completed_order=true；每步 announcement 含读屏角色名+名称+说明+状态；invalid key/错误激活/未 start 零进展零写；history 可追。view --theme default|high-contrast --zoom 100|200|400：节点/actions/shortcuts 全保留不截断(clipped=false/wrap=true)，WCAG 对比度 ratio 计算 default 达 AA(4.50)、high-contrast 达 AAA(7.00)，state_text 不只靠颜色。verify 复算 route/order/state/pins；tamper→NF-AR-003 invalid；order/route 漂移或 --expect-digest 过期→NF-AR-004 stale；未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-76 无障碍导航路由 nf-accessibility-route/1：init|show|landmarks|shortcuts|start|press|run|status|view|verify；landmarks/skip_links/焦点顺序/快捷键清单/逐步 announce/仅键盘完成一单/高对比与缩放不丢/对比度/tamper/stale",
    )
    _add_json_flag(arp)
    arp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（a11y-route/state.json 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；只读目录命令不创建）")
    arp.add_argument("--route", default=None, metavar="FILE", help="可选：无障碍导航路由定义 JSON（缺省 app/fixtures/a11y_route/route.json）；源字节漂移→stale NF-AR-004")
    arp.add_argument("--order", default=None, metavar="FILE", help="可选：生产单 order JSON（缺省 app/fixtures/a11y_route/order.json，V7-53 真实订单夹具快照）；order 漂移→stale NF-AR-004")
    arsub = arp.add_subparsers(dest="a11y_route_cmd", required=True, parser_class=NfParser)

    def _ar_leaf(name, help_text, func):
        cp = leaf(arsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--route", default=None, metavar="FILE", help=argparse.SUPPRESS)
        cp.add_argument("--order", default=None, metavar="FILE", help=argparse.SUPPRESS)
        return cp

    p = _ar_leaf("init", "写（初始化）：init [--at ISO8601] → 校验 route/order 后写 <root>/a11y-route/state.json（canonical+LF）：session/route_digest/route_sha256/order_digest/order_sha256/pins、started=false、current=null、step=null、history=[]、state_digest；同内容未开始重复 init 幂等 already 零写；已开始/不同内容/损坏不覆盖（NF-AR-005/003）；返回 nf-accessibility-route-init/1", a11y_route_cmd.cmd_init)
    p.add_argument("--at", default=None, metavar="ISO8601", help="记录时间（缺省 UTC now）")

    p = _ar_leaf("show", "只读目录（不读/不写 root）：show → 校验并返回完整 route、route_digest、route_sha256、counts、show_digest（nf-accessibility-route-show/1）；tamper→NF-AR-003", a11y_route_cmd.cmd_show)

    p = _ar_leaf("landmarks", "只读目录：landmarks → nf-accessibility-route-landmarks/1 {route_id,route_digest,landmarks[{id,role,name}],skip_links[{id,target,label}],counts,landmarks_digest}；校验唯一合法 role+name（banner/navigation/main/complementary/contentinfo）、恰一 main、跳过区目标存在且至少一条跳 main", a11y_route_cmd.cmd_landmarks)

    p = _ar_leaf("shortcuts", "只读目录：shortcuts → nf-accessibility-route-shortcuts/1 {route_id,route_digest,count,shortcuts[{key,node_id,description,label}],focus_order,coverage{nodes_total,nodes_with_shortcut,shortcuts_count,covered},shortcuts_digest}；清单与节点 shortcut 一致覆盖", a11y_route_cmd.cmd_shortcuts)

    p = _ar_leaf("start", "写（开始会话）：start [--at ISO8601] [--expect-digest HEX64] → 读 route/order/state（stale/tamper fail-closed）；把 started=true、current=focus_order[0]、focus_index=0、step=steps[0].id、step_index=0、history=[]；已开始→already 幂等零写不重置；返回 nf-accessibility-route-start/1 含首步 announcement/next_key", a11y_route_cmd.cmd_start)
    p.add_argument("--at", default=None, metavar="ISO8601", help="记录时间（缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 state_digest 不符→stale NF-AR-004 零写")

    p = _ar_leaf("press", "写（按一个键盘键）：press --key KEY [--at ISO8601] [--expect-digest HEX64] → 仅接受 Tab/Shift+Tab/Enter/Escape/Alt+A..Z|0..9（鼠标/点击/F5 等→NF-AR-005 exit1 result 为 rejected 记录，零进展零写）；Tab/Shift+Tab 移动焦点并环绕、Escape 回焦点序首、Alt+.. 跳到 shortcut 节点（若该节点是当前步骤节点且步骤键就是它则同时推进）、Enter 仅在当前步骤节点且步骤键为 Enter 时推进；推进后焦点自动到下一步节点，最后一步完成→complete=completed_order=true；返回 nf-accessibility-route-press/1 含 action/accepted/advanced/progress/reason/announcement/hint/history_entry/state/press_digest；未 start/非法键→NF-AR-005 零写", a11y_route_cmd.cmd_press)
    p.add_argument("--key", required=True, metavar="KEY", help="键盘键：Tab|Shift+Tab|Enter|Escape|Alt+<字母或数字>")
    p.add_argument("--at", default=None, metavar="ISO8601", help="记录时间（缺省 UTC now）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 state_digest 不符→stale NF-AR-004 零写")

    p = _ar_leaf("run", "写（按一段键盘序列）：run --keys 'Enter,Enter,Enter,Alt+P,Enter' [--at ISO8601] [--expect-digest HEX64] → 逗号分隔键盘键；先整段校验语法（含鼠标样键→NF-AR-005 exit1 result 为 rejected run 记录且整段零写）；在 start 后从当前状态连续应用并一次原子写；返回 nf-accessibility-route-run/1 {action,keys,count,accepted,advanced_count,focus_moves,completed_order,completed_now,partial,changed,written,results[press记录],initial,final,state,state_digest,announcement,run_digest}；部分执行后 partial=true 保留 current/step", a11y_route_cmd.cmd_run)
    p.add_argument("--keys", required=True, metavar="KEYS", help="逗号分隔键盘键序列，如 Enter,Enter,Enter,Alt+P,Enter")
    p.add_argument("--at", default=None, metavar="ISO8601", help="记录时间（缺省 UTC now；同一 run 的各 history 项共用）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 state_digest 不符→stale NF-AR-004 零写")

    p = _ar_leaf("status", "只读：status [--expect-digest HEX64] → nf-accessibility-route-status/1 {route_id,route_digest,session,status:ready|active|complete,started,step,step_index,steps_total,steps_done,steps_remaining,current,focus_index,current_label,next_key,complete,completed_order,history_count,last_history,announcement,hint,state,state_digest,status_digest}；未初始化→NF-AR-002；--expect-digest 与 status_digest 不符→stale NF-AR-004", a11y_route_cmd.cmd_status)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 status_digest 不符→stale NF-AR-004")

    p = _ar_leaf("view", "只读投影：view [--theme default|high-contrast] [--zoom 100|200|400] [--expect-digest HEX64] → nf-accessibility-route-view/1：landmarks/skip_links/nodes/actions/shortcuts/focus_order 全保留（clipped=false、wrap=true、rendered_label==label、rendered_description==description、label_lines 随 zoom 增加、columns 缩小但仍有滚动/换行）；每节点 state_text 只用文本线索（非仅颜色）；palette 用 WCAG 相对亮度公式算 body/accent/focus/muted 四对 fg/bg 的 ratio（两位小数字符串）、passes_aa/passes_aaa/level，default 全对≥AA(4.50)，high-contrast 全对≥AAA(7.00)；返回 view_digest；--expect-digest 与 view_digest 不符→stale NF-AR-004", a11y_route_cmd.cmd_view)
    p.add_argument("--theme", default="default", metavar="THEME", help="主题 default|high-contrast（缺省 default；其它→NF-AR-001 exit2）")
    p.add_argument("--zoom", type=int, default=100, metavar="PCT", help="文本缩放百分比 100|200|400（缺省 100；200/400 重排换行不截断；其它→NF-AR-001 exit2）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 view_digest 不符→stale NF-AR-004")

    p = _ar_leaf("verify", "只读零写 fail-closed：verify [--expect-digest HEX64] → 复算 route（closed/route_digest/landmarks 唯一合法 role+name+main+navigation/skip target 存在且至少一条跳 main/nodes role+label+description+required 不可 aria-hidden/focus_order 恰覆盖全部节点一次/shortcuts 清单一致覆盖/steps 链+步骤键合法+announce 等于读屏播报/themes 对比度达 AA 或 AAA/non_color_cues）、order 引用、state（closed/state_digest/history 链与尾/pins）；返回 nf-accessibility-route-verify/1 {state:current|stale|invalid,verified,scope,counts{...},checks[{name,pass,issue_count}],issues[...],...,verify_digest}；任一篡改（含重签后语义不自洽）→NF-AR-003 exit3 result 为完整报告；route/order 漂移或 --expect-digest 不符→NF-AR-004 exit3 报告；未初始化→NF-AR-002", a11y_route_cmd.cmd_verify)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与 verify_digest 不符→stale NF-AR-004")

    # ---------------------------------------------------------------- plugin-lifecycle (V7-77)
    # ---------------------------------------------------------------- plugin-lifecycle (V7-77)
    plp = sub.add_parser(
        "plugin-lifecycle",
        help="V7-77 插件生命周期（nf-plugin-lifecycle/1，纯 Python）：bundle manifest nf-plugin-bundle/1{id,name,version SemVer,permissions[],capabilities?,entry?} + 安装记录 nf-plugin-installed/1（status installed|enabled|disabled|pending_permission|uninstalled、config/config_digest、consent、versions、history、pending_upgrade、tombstone、record_digest）。install→enabled（可带 --config/--config-json 初始 config）；disable 必须 --reason 且只改状态保留 config 原样；enable 恢复同一 config；重复 enable/disable 幂等零写。upgrade --to VERSION：若目标 manifest.permissions 相对当前 consent 有 added/removed→permission_notice 权限提醒、status pending_permission、active_version/config/consent/versions 不变（不静默扩权）；必须 ack --confirm --by 具名人类 --reason 才应用新版本并更新 consent/history；无权限变化直接升级。rollback 回退到已安装的较旧版本（config 保留、consent 收敛到旧版本权限、权限收回记 history permission_delta），重复 rollback/repeat 无旧版拒。uninstall 需 --confirm + 具名人类 --by + --reason：status=uninstalled、active_version=null、tombstone 归档 history/config/versions，此后不可 enable/ack/rollback/upgrade。verify 复算 record/config/history/consent/pending/tombstone 与 bundle 原始字节 sha256/manifest digest pin：篡改→NF-PLC-003 invalid，bundle 变/缺或 --expect-digest 过期→NF-PLC-004 stale，零写不修复；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-77 插件生命周期 nf-plugin-lifecycle/1：install|enable|disable|upgrade|ack|rollback|uninstall|show|list|history|verify；配置保留/tombstone/权限重配提醒/回退/integrity/stale",
    )
    _add_json_flag(plp)
    plp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（plugin-lifecycle/store/<id>.json 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；只读命令不创建）")
    plp.add_argument("--bundles", default=None, metavar="DIR", help="可选：bundle 根目录（<DIR>/<id>/<version>/plugin.json；缺省 app/fixtures/plugin_lifecycle/bundles）；bundle 文件变化/缺失→stale NF-PLC-004")
    plsub = plp.add_subparsers(dest="plugin_lifecycle_cmd", required=True, parser_class=NfParser)

    def _pl_leaf(name, help_text, func):
        cp = leaf(plsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--bundles", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _pl_leaf("install", "写：install ID [--version VERSION] [--config FILE|--config-json JSON] [--by NAME] [--reason TEXT] [--at ISO8601] → 校验 SemVer/permissions 唯一/closed manifest 后写 <root>/plugin-lifecycle/store/<ID>.json：status=enabled（首次授权 consent.permissions=manifest.permissions、granted_by/by、granted_at/at）；--version 缺省取 bundle 根下最高 SemVer；config 缺省 {}；返回 nf-plugin-lifecycle-action/1；重复 install/坏 semver/重复 permissions/未知 bundle→拒且零写", plugin_lifecycle_cmd.cmd_install)
    p.add_argument("id", metavar="ID", help="插件 id（小写字母开头，仅小写字母/数字/._-；<=64）")
    p.add_argument("--version", default=None, metavar="VERSION", help="要安装的 SemVer（缺省：bundle 根下最高版本）")
    p.add_argument("--config", default=None, metavar="FILE", help="初始 config JSON 对象文件（严格 JSON；缺省 {}）；此后 disable/enable/upgrade/rollback 原样保留")
    p.add_argument("--config-json", dest="config_json", default=None, metavar="JSON", help="初始 config 内联 JSON 对象（与 --config 二选一）")
    p.add_argument("--by", default=None, metavar="NAME", help="具名人类（缺省 human:local；机器/模型样身份拒）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="原因（缺省 install_requested）")
    p.add_argument("--at", default=None, metavar="ISO8601", help="记录时间（缺省 UTC now）")

    p = _pl_leaf("enable", "写：enable ID [--by NAME] [--reason TEXT] [--at ISO8601] [--expect-digest HEX64] → 仅 disabled→enabled，config/config_digest 原样保留；已 enabled→幂等 already=true changed=false 零写；其它状态（pending_permission 需 ack；uninstalled 不可恢复）拒 NF-PLC-005；返回 nf-plugin-lifecycle-action/1", plugin_lifecycle_cmd.cmd_enable)
    p.add_argument("id", metavar="ID")
    p.add_argument("--by", default=None, metavar="NAME")
    p.add_argument("--reason", default=None, metavar="TEXT", help="原因（缺省 enable_requested）")
    p.add_argument("--at", default=None, metavar="ISO8601")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 record_digest 不符→stale NF-PLC-004 零写")

    p = _pl_leaf("disable", "写：disable ID --reason TEXT [--by NAME] [--at ISO8601] [--expect-digest HEX64] → 必须给出非空 --reason（缺→NF-PLC-005 零写）；仅 enabled→disabled；config 字节与 config_digest 完整保留；已 disabled→幂等 already=true changed=false 零写；其它状态拒；返回 nf-plugin-lifecycle-action/1", plugin_lifecycle_cmd.cmd_disable)
    p.add_argument("id", metavar="ID")
    p.add_argument("--reason", default=None, metavar="TEXT", help="禁用原因（必填；缺→NF-PLC-005 零写）")
    p.add_argument("--by", default=None, metavar="NAME")
    p.add_argument("--at", default=None, metavar="ISO8601")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _pl_leaf("upgrade", "写：upgrade ID --to VERSION [--by NAME] [--reason TEXT] [--at ISO8601] [--expect-digest HEX64] → 目标必须比 active_version 新且 bundle 合法；若目标 manifest.permissions 相对当前 consent 有 added/removed：返回 permission_notice{required,added,removed,status:pending_permission,message}，status→pending_permission，active_version/config/consent/versions 不变（不静默扩权），history 追加 upgrade_requested；须随后 ack。若权限无变化：直接升级（status 仍 enabled，consent 不变，history 追加 upgrade，versions 追加/保留目标版本）。拒绝 pending_permission/disabled/uninstalled/非更新版本/缺 bundle，零写", plugin_lifecycle_cmd.cmd_upgrade)
    p.add_argument("id", metavar="ID")
    p.add_argument("--to", required=True, metavar="VERSION", help="目标 SemVer（必须 > active_version）")
    p.add_argument("--by", default=None, metavar="NAME")
    p.add_argument("--reason", default=None, metavar="TEXT", help="原因（缺省 upgrade_requested）")
    p.add_argument("--at", default=None, metavar="ISO8601")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _pl_leaf("ack", "写（人工确认权限重配）：ack ID --confirm --by HUMAN --reason TEXT [--at ISO8601] [--expect-digest HEX64] → 仅 status=pending_permission；必须 --confirm + 具名人类 --by（缺/机器样身份拒 NF-PLC-005）+ 非空 --reason；复验待确认目标 bundle pin 后应用：active_version→pending.to_version、status=enabled、consent.permissions=目标 manifest.permissions、granted_by=--by、granted_at=--at、versions 追加目标、pending_upgrade=null、history 追加 ack（带 added/removed permission_delta）；未确认/缺人类/缺原因/无 pending→拒且零写；目标 bundle 变/缺→stale", plugin_lifecycle_cmd.cmd_ack)
    p.add_argument("id", metavar="ID")
    p.add_argument("--confirm", action="store_true", help="显式人工确认（ack/uninstall 必填）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类（必填；拒绝机器/模型/自动身份）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="确认原因（必填）")
    p.add_argument("--at", default=None, metavar="ISO8601")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _pl_leaf("rollback", "写：rollback ID [--to VERSION] [--by NAME] [--reason TEXT] [--at ISO8601] [--expect-digest HEX64] → 仅 enabled；回退到已安装的较旧 SemVer（缺省最高旧版；--to 必须是更旧已安装版本）；active_version 变旧、config/config_digest 原样保留、consent 收敛到旧版本 manifest.permissions（被收回的权限记 history.permission_delta.removed；旧授权记录留在 history）；versions 保留新版本；重复 rollback 无更旧版本→NF-PLC-005 零写；uninstalled/disabled/pending 拒", plugin_lifecycle_cmd.cmd_rollback)
    p.add_argument("id", metavar="ID")
    p.add_argument("--to", default=None, metavar="VERSION", help="可选：回退目标（已安装且比当前旧的 SemVer）")
    p.add_argument("--by", default=None, metavar="NAME")
    p.add_argument("--reason", default=None, metavar="TEXT", help="原因（缺省 rollback_requested）")
    p.add_argument("--at", default=None, metavar="ISO8601")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _pl_leaf("uninstall", "写（卸载归档）：uninstall ID --confirm --by HUMAN --reason TEXT [--at ISO8601] [--expect-digest HEX64] → 必须 --confirm + 具名人类 --by + 非空 --reason；status=uninstalled、active_version=null、pending_upgrade=null，tombstone{previous_status,previous_version,reason,by,at}，config/config_digest、consent、versions、history 全部归档保留（删除配置不等于卸载、卸载不等于抹审计）；此后 enable/ack/rollback/upgrade/重复 uninstall 拒；返回 nf-plugin-lifecycle-action/1", plugin_lifecycle_cmd.cmd_uninstall)
    p.add_argument("id", metavar="ID")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--by", default=None, metavar="HUMAN")
    p.add_argument("--reason", default=None, metavar="TEXT")
    p.add_argument("--at", default=None, metavar="ISO8601")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _pl_leaf("show", "只读：show ID [--expect-digest HEX64] → 验证 record/bundle 完整性与新鲜度后返回 nf-plugin-lifecycle-show/1 {schema,plugin(完整 nf-plugin-installed/1 记录),show_digest}；record 篡改→NF-PLC-003，bundle 变/缺→NF-PLC-004；未安装→NF-PLC-002；不写不修复", plugin_lifecycle_cmd.cmd_show)
    p.add_argument("id", metavar="ID")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _pl_leaf("list", "只读：list → 返回 nf-plugin-lifecycle-list/1 {schema,count,plugins[{id,status,active_version,pending_to_version,config_digest,history_count,record_digest}],list_digest}；store 不存在→count=0 不创建 root；任一记录篡改→NF-PLC-003 / bundle 变缺 stale→NF-PLC-004（fail-closed）；不写不修复", plugin_lifecycle_cmd.cmd_list)

    p = _pl_leaf("providers", "只读：providers [--granted-permissions P1,P2] → 返回 nf-plugin-provider-list/1 {schema,providers[nf-port-provider/1],unported[],invalid[]}；由已安装插件生命周期记录生成端口 provider（enabled→available、disabled→unavailable、缺权限→unavailable 且列 missing_permissions）；无 ports 的旧插件进 unported 不造端口；不安装/不授权/不写", plugin_lifecycle_cmd.cmd_providers)
    p.add_argument("--granted-permissions", dest="granted_permissions", default=None, metavar="P1,P2", help="可选：当前已授权权限（逗号分隔）；缺省不评估权限，enabled 即 available")

    p = _pl_leaf("port-exec", "写：port-exec --plugin-id ID --contract ID --plugin-dir DIR --request JSON|@FILE|- [--available C1,C2] [--consent] [--reenter-asset] [--granted-permissions P1,P2] → 用已安装插件的 provider 自动路由校验合同并真实执行沙箱；可选把成功结果回灌为 candidate 资产", plugin_lifecycle_cmd.cmd_port_exec)
    p.add_argument("--plugin-id", required=True, metavar="ID", help="已安装插件 id")
    p.add_argument("--contract", required=True, metavar="CONTRACT", help="要满足/声明的合同 id")
    p.add_argument("--plugin-dir", required=True, metavar="DIR", help="插件代码目录（含 manifest.json 与 entry）")
    p.add_argument("--request", required=True, help="请求 JSON：内联 JSON、@FILE 或 -（stdin）")
    p.add_argument("--available", default=None, metavar="C1,C2", help="可选：已可用的合同（逗号分隔），用于满足 provider.requires")
    p.add_argument("--consent", action="store_true", help="显式同意执行插件代码")
    p.add_argument("--reenter-asset", action="store_true", help="显式 opt-in：成功结果按选中合同回灌为 candidate 资产")
    p.add_argument("--granted-permissions", dest="granted_permissions", default=None, metavar="P1,P2", help="可选：当前已授权权限（逗号分隔）")

    p = _pl_leaf("history", "只读：history ID [--expect-digest HEX64] → 返回 nf-plugin-lifecycle-history/1 {schema,id,status,active_version,count,history[...],record_digest,history_digest}；history seq 从 1 连续、from/to 状态链与版本链一致；tamper→NF-PLC-003、stale→NF-PLC-004；不写不修复", plugin_lifecycle_cmd.cmd_history)
    p.add_argument("id", metavar="ID")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _pl_leaf("verify", "只读零写 fail-closed：verify ID [--expect-digest HEX64] → 返回 nf-plugin-lifecycle-verify/1 报告 {schema,id,state:current|stale|invalid,verified,scope,counts{issues,invalid,stale,versions,history},issues[{code,kind,message,path}],record_digest,verify_digest}；复算 record_digest/config_digest/canonical 字节/history 状态与版本链/consent 与活动 manifest 权限一致/pending_upgrade/tombstone/bundle manifest 原始字节 sha256+digest+id+version pin；语义不一致→NF-PLC-003 invalid；bundle 变/缺或 --expect-digest 不符→NF-PLC-004 stale（error.result=完整报告）；current→exit0；未安装→NF-PLC-002；不修复不重建", plugin_lifecycle_cmd.cmd_verify)
    p.add_argument("id", metavar="ID")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    # ---------------------------------------------------------------- adapter-matrix (V7-78)
    amp = sub.add_parser(
        "adapter-matrix",
        help="V7-78 适配器兼容矩阵（nf-adapter-matrix/1，纯 Python）：登记多个 import|export|both 适配器的 format/adapter_version SemVer/supported_fields/lossy_fields(field,loss,reason,impact,severity?)/tested_cases(case_id,sample,sample_digest,status passed|failed|not_tested)。show/list/query --format [--direction import|export] 按格式查支持能力、会丢字段与 tested_status（任一样例 failed→fail；否则至少一个 passed→pass；无样例或仅 not_tested→not_tested，绝不无样例写 pass）；loss-check --format [--direction] --fields a,b,c 在转换前先告知将丢失字段+原因/影响/严重度、supported_fields、unknown_fields（多适配器未指定 direction 按最坏情况聚合并给逐适配器明细；无丢声明 lost_fields=[]）；report 按适配器列样例证据与状态计数；verify 复算 matrix_digest/canonical 字节/closed schema/counts/summary/全部样例 sha256：矩阵篡改或语义不自洽→NF-AMX-003 invalid，样例文件变/缺或 --expect-digest 过期→NF-AMX-004 stale；未知 format→NF-AMX-002 not_found；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-78 适配器兼容矩阵 nf-adapter-matrix/1：show|list|query|loss-check|report|test-report|verify；按格式查支持/丢失字段/样例状态，丢字段先告知，未测不写通过；test-report 逐 case 样例回执",
    )
    _add_json_flag(amp)
    amp.add_argument("--matrix", default=argparse.SUPPRESS, help="可选：矩阵 JSON（缺省 app/fixtures/adapter_matrix/matrix.json；须 canonical JSON+LF）")
    amp.add_argument("--samples", default=argparse.SUPPRESS, metavar="DIR", help="可选：样例相对路径的基准目录（缺省 matrix.json 所在目录；样例写 samples/<file>）")
    amsub = amp.add_subparsers(dest="adapter_matrix_cmd", required=True, parser_class=NfParser)

    def _am_leaf(name, help_text, func):
        cp = leaf(amsub, name, help_text, func)
        cp.add_argument("--matrix", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--samples", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _am_leaf("show", "只读：show [--expect-digest HEX64] → 校验矩阵与全部样例后返回完整 nf-adapter-matrix/1 {schema,id,version,generated_at,adapters[{id,format,formats?,adapter_version,direction,supported_fields,lossy_fields,tested_cases}],counts,summary,matrix_digest}；tamper→NF-AMX-003、样例变缺→NF-AMX-004、--expect-digest 不符→NF-AMX-004；零写不修复", adapter_matrix_cmd.cmd_show)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 matrix_digest 不符→stale NF-AMX-004")

    p = _am_leaf("list", "只读：list [--expect-digest HEX64] → nf-adapter-matrix-list/1 {schema,id,version,generated_at,count,adapters[{id,format,formats,adapter_version,direction,supported_count,lossy_count,case_counts{passed,failed,not_tested,total},tested_status}],summary{pass,fail,not_tested},counts,matrix_digest,list_digest}；按 id 排序；tamper/stale fail-closed", adapter_matrix_cmd.cmd_list)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _am_leaf("query", "只读：query --format FORMAT [--direction import|export] [--expect-digest HEX64] → nf-adapter-matrix-query/1 {schema,query{format,direction},count,adapters[完整 adapter+tested_status+case_counts],matrix_digest,query_digest}；按主 format 或 formats 别名匹配；direction=both 同时匹配 import/export；未知 format/direction 无结果→NF-AMX-002 not_found；非法 token→NF-AMX-001", adapter_matrix_cmd.cmd_query)
    p.add_argument("--format", required=True, metavar="FORMAT", help="要查询的格式，如 markdown|docx|html|json|ndjson")
    p.add_argument("--direction", default=None, metavar="import|export", help="可选：只返回支持该方向的适配器（both 同时算 import 与 export）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _am_leaf("loss-check", "只读（转换前先告知）：loss-check --format FORMAT [--direction import|export] --fields a,b,c [--expect-digest HEX64] → nf-adapter-matrix-loss-check/1 {schema,format,direction,adapter_ids,requested_fields,supported_fields,lost_fields[{field,loss,reason,impact,severity?,adapter}],unknown_fields,has_loss,warning,safe,message,adapters[逐适配器明细],matrix_digest,loss_check_digest}；丢字段明确先警告（message 以『丢字段先告知：将丢失』开头）不静默；无丢声明 lost_fields=[] 并说明无丢字段；未知字段单列不冒充支持；多适配器未给 direction 按最坏情况聚合；未知 format→NF-AMX-002", adapter_matrix_cmd.cmd_loss_check)
    p.add_argument("--format", required=True, metavar="FORMAT")
    p.add_argument("--direction", default=None, metavar="import|export")
    p.add_argument("--fields", required=True, metavar="A,B,C", help="逗号分隔的待转换字段名（小写字母/数字/下划线）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _am_leaf("report", "只读：report（测试报告）[--expect-digest HEX64] → nf-adapter-matrix-report/1 {schema,id,version,generated_at,count,adapters[完整 adapter+tested_status+case_counts],summary{pass,fail,not_tested},counts,cases{total,passed,failed,not_tested},matrix_digest,report_digest}；写明每个适配器通过/失败/未测的样例与 sample_digest；tamper/stale fail-closed", adapter_matrix_cmd.cmd_report)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _am_leaf("test-report", "只读测试报告回执：test-report [--expect-digest HEX64] → 先按 verify 同一套校验矩阵/样例/样例摘要（invalid→NF-AMX-003，stale→NF-AMX-004），再逐 adapter 逐 case 重读样例原始字节确认 sha256+bytes 并与声明的 tested 状态对照 → nf-adapter-matrix-test-report/1 {schema,id,version,generated_at,matrix_digest,execution:evidence_only,checks[matrix-integrity,sample-digests,case-declarations],adapters[{id,format,direction,adapter_version,tested_status,counts{total,passed,failed,not_tested},cases[{case_id,sample,sample_sha256,sample_bytes,declared_status,verdict:confirmed_pass|declared_failure|not_tested|sample_mismatch}]}],cases{total,passed,failed,not_tested},summary,verdict:passed|failed|not_tested,test_report_digest}；不执行适配器转换、零写不修复", adapter_matrix_cmd.cmd_test_report)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    p = _am_leaf("verify", "只读零写 fail-closed：verify [--expect-digest HEX64] → nf-adapter-matrix-verify/1 {schema,id,state:current|stale|invalid,verified,scope:\"adapter-matrix\",counts{adapters,formats,cases,passed,failed,not_tested,lossy_fields,issues,invalid,stale},issues[{code,kind,message,path}],matrix_digest,verify_digest}；复算 canonical 字节/closed schema/matrix_digest/counts/summary/重复 id/版本 SemVer/字段排序与 supported-lossy 不重叠/样例路径安全与每个样例原始字节 sha256；篡改→NF-AMX-003 invalid；样例变缺或 --expect-digest 与 matrix_digest 不符→NF-AMX-004 stale（error.result=完整报告）；current→exit0；不修复不重建", adapter_matrix_cmd.cmd_verify)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64")

    rpp = sub.add_parser(
        "recipe-pack",
        help="V7-79 做法包（nf-recipe-pack/1，纯 Python）：本地 bundle 多 pack 的 recipe/template/constraint/sample 四类 item 打成可安装包；manifest{id,name,version SemVer,description?,items[{id,kind,name,version,digest,payload|path,requires?}],dependencies[{pack,range}],created_at,by,pack_digest} canonical JSON+LF（item/pack/result 摘要均 sha256(canonical JSON+LF 字节)）。install PACK --source DIR [--version] 递归解析 SemVer 区间依赖自动装依赖，全部预检通过才一次原子写；同 item id 异 digest→NF-RPK-005 给 existing/new pack+version+digest+reason 零写；依赖约束不兼容/已安装版本冲突→NF-RPK-005 说明各约束 from/range 与候选/已装版本；缺依赖/无可用版本→NF-RPK-006；同 id 同 digest 允许共享（providers 多来源）；list/show/search 可见 items+来源 pack/version/digest；run ITEM 确定性纯 Python dry-run（recipe 步骤计划）/render（template 占位渲染+validate_with 约束校验）/validate（constraint）/analyze（sample 统计），不调用 AI、非真实格式转换，返回 summary+result_digest；uninstall PACK 整包卸载，有反向依赖→NF-RPK-007 列出 dependant，先卸依赖方后整包清、共享 item 仅在最后 provider 移除时删除、无关 pack/items 不变；verify 复算 store canonical/state_digest/items digest/providers/history 重放/依赖满足：篡改→NF-RPK-003 invalid，source bundle 改/缺或 --expect-digest 过期→NF-RPK-004 stale；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-79 做法包 nf-recipe-pack/1：install|list|show|search|run|uninstall|verify；依赖自动装、冲突说明零写、装后可见可跑、整包安全卸载、tamper/stale",
    )
    _add_json_flag(rpp)
    rpp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（recipe-pack/store.json 所在；缺省 NFSTUDIO_HOME/LOCALAPPDATA/XDG/home；只读命令不创建 root）")
    rpsub = rpp.add_subparsers(dest="recipe_pack_cmd", required=True, parser_class=NfParser)

    def _rp_leaf(name, help_text, func):
        cp = leaf(rpsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _rp_leaf("install", "写（全量预检后单次原子写）：install PACK --source DIR [--version SEMVER] [--at UTC] [--by NAME] → 读 <DIR>/<pack_id>/<version>/pack.json 多 pack bundle（或单包目录），校验 canonical JSON+LF/closed schema/SemVer/items 四类 payload/item digest/pack_digest/dependencies range → 解析依赖（>= <= > < = ^ ~ *，空格 AND、|| OR），自动一并安装依赖；同 id 同 digest 共享允许，同 id 异 digest 给冲突详情（item/existing/new pack+version+digest/reason）→NF-RPK-005 零写；依赖约束冲突/已安装版本不满足→NF-RPK-005 说明各约束 from/range/候选版本；缺依赖/无匹配版本→NF-RPK-006 零写；metadata 或 item requires 缺失→006；重复安装同 pack@version 同 digest 幂等 already=true 零写；同 pack 不同版本/不同 digest→005。→ nf-recipe-pack-install/1", recipe_pack_cmd.cmd_install)
    p.add_argument("pack", metavar="PACK", help="要安装的 pack id（rpk_...）")
    p.add_argument("--source", required=True, metavar="DIR", help="本地 bundle 目录（含多 pack：<DIR>/<pack_id>/<version>/pack.json；或单包目录含 pack.json）")
    p.add_argument("--version", default=None, metavar="SEMVER", help="可选：指定 pack 版本（缺省取 bundle 中最高 SemVer；依赖按 range 取满足的最高已安装/可用版本）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：UTC 安装时间 YYYY-MM-DDTHH:MM:SSZ（缺省当前 UTC）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：安装人/来源标记（缺省 cli）")

    p = _rp_leaf("list", "只读：list [--pack PACK] [--kind recipe|template|constraint|sample] → nf-recipe-pack-list/1 {schema,count,packs[{id,name,version,pack_digest,installed_at,by,source,dependencies,item_ids,item_count}],items[{id,kind,name,version,digest,requires,providers[{pack,version,pack_digest}]}],item_count,filters,state_digest,result_digest}；store 缺失→空清单 count=0 不创建 root；tamper→NF-RPK-003", recipe_pack_cmd.cmd_list)
    p.add_argument("--pack", default=None, metavar="PACK", help="可选：只看该已安装 pack 及其提供的 items")
    p.add_argument("--kind", default=None, metavar="KIND", help="可选：按 item kind 过滤 items")

    p = _rp_leaf("show", "只读：show TARGET → TARGET=已安装 pack id 返回 target_kind=pack（pack 详情 + 该包提供的 items 含完整 payload/providers）；TARGET=item id 返回 target_kind=item（item 完整记录+providers 来源 pack/version/digest）；未找到→NF-RPK-002；tamper→NF-RPK-003；→ nf-recipe-pack-show/1", recipe_pack_cmd.cmd_show)
    p.add_argument("target", metavar="TARGET", help="已安装 pack id 或 item id")

    p = _rp_leaf("search", "只读：search QUERY [--kind KIND] → 在已安装 items 的 id/name/kind/version/payload canonical 文本与来源 pack id 中大小写不敏感子串搜索（QUERY 1..100 字符）；→ nf-recipe-pack-search/1 {schema,query,kind,count,matches[{item,matched_fields}],state_digest,result_digest}；无匹配 count=0 exit0；非法→NF-RPK-001", recipe_pack_cmd.cmd_search)
    p.add_argument("query", metavar="QUERY", help="搜索子串（大小写不敏感）")
    p.add_argument("--kind", default=None, metavar="KIND", help="可选：按 item kind 过滤")

    p = _rp_leaf("run", "确定性纯 Python dry-run（不调用 AI、不做真实格式转换）：run ITEM [--text TEXT] [--vars FILE] → recipe：输出 steps 计划（would_execute=false）；template：用 defaults+--vars 渲染 {{name}}，并对 validate_with 的已安装 constraint items 校验（candidate={...vars,text:rendered}）；constraint：对 --text（candidate={text}）或 --vars 对象或 payload.sample 执行 7 类约束校验（max_chars/min_chars/max_words/min_words/required_field/pattern/enum）；sample：统计 chars/words/lines/text_digest；→ nf-recipe-pack-run/1 {schema,item,providers,mode,dry_run:true,real_ai:false,real_conversion:false,status ok|passed|failed,passed?,summary,output,result_digest}；校验未过仍 exit0 在 status=passed/failed 与 passed 字段体现；item 未安装→NF-RPK-002；输入非法→NF-RPK-001", recipe_pack_cmd.cmd_run)
    p.add_argument("item", metavar="ITEM", help="已安装 item id")
    p.add_argument("--text", default=None, metavar="TEXT", help="可选：constraint 待校验文本 / sample 待分析文本")
    p.add_argument("--vars", default=None, metavar="FILE", help="可选：template 占位变量或 constraint 候选对象（严格 JSON 对象文件）")

    p = _rp_leaf("uninstall", "写：uninstall PACK [--at UTC] [--by NAME] → 整包卸载自身；若有其他已安装 pack 的 dependencies 指向它→NF-RPK-007 并返回 dependants（dependant_pack/version/requires_range），零写；先卸载依赖方后允许；共享 item 只移除本包 provider，仍有其他 provider 时保留并报 retained_shared_items；最后一个 provider 移除才删除 item；无关 pack/items 字节与 digest 保持；→ nf-recipe-pack-uninstall/1 {schema,action,pack,version,pack_digest,changed,written,blocked:false,removed_items,retained_shared_items[{item,remaining_providers}],remaining_packs,history_count,state_digest,at,by,result_digest}", recipe_pack_cmd.cmd_uninstall)
    p.add_argument("pack", metavar="PACK", help="要卸载的已安装 pack id")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：UTC 卸载时间（缺省当前 UTC）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：操作人/来源标记（缺省 cli）")

    p = _rp_leaf("verify", "只读零写 fail-closed：verify [--expect-digest HEX64] → nf-recipe-pack-verify/1 {schema,scope:\"recipe-pack-store\",state current|stale|invalid,verified,counts{packs,items,history,issues,invalid,stale},issues[{code,kind,message,path}],state_digest,result_digest}；复算 store 原始字节 canonical JSON+LF/closed schema/state_digest、每个 item digest 与 payload 语义、providers↔installed.item_ids↔items 双向一致、history seq 连续与完整重放（install/uninstall/items_added/items_shared/removed/retained_shared）、已装依赖范围满足；篡改/语义不自洽→NF-RPK-003 invalid；source bundle 目录/pack.json/item 文件变/缺→stale（source_missing/source_pack_missing/source_pack_changed/source_item_missing/source_item_changed）；--expect-digest 不符→stale；stale→NF-RPK-004（error.result=完整报告）；空 root→state=current 空报告 exit0；不自动修复", recipe_pack_cmd.cmd_verify)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 state_digest 不符→stale NF-RPK-004")

    rvp = sub.add_parser(
        "review-pack",
        help="V7-80 外部审阅包（nf-review-package/1，纯 Python）：真源文档 nf-review-source-doc/1 blocks[{id,text,digest}]+doc_digest → export 只读审阅包 review-packages/<rvp_*>/package.json（readonly:true/source_editable:false/blocks/pack_digest/source pin）+ index.html 自包含可读视图（浏览器直接打开，无需应用；不改真源字节）→ annotate 只写 sidecar annotations.json（nf-review-annotation-return/1，不改 package blocks/digest/源）→ import 校验包完整性/readonly/source_editable/源新鲜度与 return_digest，逐批注按 block_id+block_digest+quote 精确匹配 resolved 锚点{block_id,offset(首次出现位置),quote_digest,block_digest,occurrences}；缺块/摘要不符/quote 不在块中 → unresolved{reason, 无 offset/quote_digest/block_digest} 不乱挂；源 doc 变/包变 → stale → merge 必须 --confirm + 具名 human:<name> --by + 非空 --reason（缺→NF-RVP-006 零写），只把 resolved 批注合并到独立 review-annotations/<doc_id>.json（记录 merged_at/merged_by/merge_reason/merge_digest/anchor/import_id/return_digest；不改真源/不改包；同 id 同内容重复 import/merge 幂等零写；同 id 异内容→NF-RVP-005 冲突零写；unresolved 只列 skipped_unresolved 不合并）→ list/verify；export|show|read|annotate|import|merge|list|verify；tamper（包/blocks/digest/readonly/source_editable/视图/return/anchors/store）→NF-RVP-003 invalid，源变/包变/--expect-digest 过期→NF-RVP-004 stale；纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-80 外部审阅包 nf-review-package/1：export|show|read|annotate|import|merge|list|verify；只读真源不变、回传按块+摘要+quote 定位、resolved 才合并到独立批注 store、tamper/stale fail-closed",
    )
    _add_json_flag(rvp)
    rvp.add_argument("--root", default=argparse.SUPPRESS, help="NF Studio 数据根（review-packages/、review-imports/、review-annotations/、review-docs/ 所在；只读命令不创建 root）")
    rvpsub = rvp.add_subparsers(dest="review_pack_cmd", required=True, parser_class=NfParser)

    def _rvp_leaf(name, help_text, func):
        cp = leaf(rvpsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _rvp_leaf("export", "写（只写审阅包目录，绝不改真源）：export DOC [--at UTC] [--by NAME] → 读真源 nf-review-source-doc/1（路径或 rvd_ id → --root/review-docs/<id>.json；canonical JSON+LF/closed schema/块与 doc_digest 复算）→ 写 <root>/review-packages/<rvp_*>/package.json（nf-review-package/1：id=rvp_+digest(doc_id,doc_digest)[:16]、doc pin、readonly:true、source_editable:false、blocks[{id,text,digest}]、source{path,file_sha256}、created_at/by、pack_digest）+ index.html 确定性自包含只读视图（无脚本/无外链，转义块文本，明确只读）；同一真源重复 export 幂等 already=true 零写；源文件字节/摘要导出前后不变 → nf-review-export/1 {schema,action,package_id,doc_id,doc_digest,pack_digest,package_path,html_path,blocks_count,source{...unchanged:true},created_at,by,changed,written,already,package_sha256,html_sha256,result_digest}；源非法→NF-RVP-001，缺源→NF-RVP-002", review_pack_cmd.cmd_export)
    p.add_argument("doc", metavar="DOC", help="真源文档 nf-review-source-doc/1：文件路径，或 rvd_ id（--root/review-docs/<id>.json）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：创建时间 YYYY-MM-DDTHH:MM:SSZ（缺省当前 UTC）")
    p.add_argument("--by", default=None, metavar="NAME", help="可选：导出人/来源标记（缺省 cli）")

    p = _rvp_leaf("show", "只读：show PACKAGE（rvp_id 或 package.json/目录路径）→ 校验包完整性/视图（tamper→NF-RVP-003）；源变/包变以 state=stale + issues 如实报告（exit0 不静默）；不要求源新鲜；→ nf-review-show/1 {schema,action,package_id,state current|stale,package,issues,sidecar{present,annotations_count,return_digest,state},show_digest}；缺包→NF-RVP-002", review_pack_cmd.cmd_show)
    p.add_argument("package", metavar="PACKAGE", help="审阅包 rvp_id，或 package.json / 包目录路径")

    p = _rvp_leaf("read", "只读：read PACKAGE [--block ID] [--format text|html] → 文本视图（每块含 id/block_digest/正文，明确只读）或 --format html 输出整份自包含只读 HTML（与 index.html 相同）；tamper→NF-RVP-003；源变标 state=stale；块不存在→NF-RVP-002；→ nf-review-read/1 {schema,action,package_id,format,state,title,blocks,text,readonly:true,source_editable:false,issues,read_digest}", review_pack_cmd.cmd_read)
    p.add_argument("package", metavar="PACKAGE", help="审阅包 rvp_id，或 package.json / 包目录路径")
    p.add_argument("--block", default=None, metavar="ID", help="可选：只读指定块（text 格式）")
    p.add_argument("--format", default="text", choices=["text", "html"], help="输出视图格式（缺省 text）")

    p = _rvp_leaf("annotate", "写（只写包目录 sidecar annotations.json，绝不改 package.json/index.html/真源）：annotate PACKAGE --block ID --quote TEXT --comment TEXT --by NAME [--id RVA] [--at UTC] → 校验包完整性/quote 必须是该块文本精确子串 → 生成/追加 nf-review-annotation-return/1 的 annotation{id,package_id,block_id,block_digest,quote,comment,by,at}；id 缺省 = rva_+digest(annotation 去 id)[:16]；同 id 同内容 already=true 零写、同 id 异内容→NF-RVP-005 零写；已有 sidecar 绑定旧 pack_digest→NF-RVP-004 stale；块不存在→NF-RVP-002；→ nf-review-annotate/1 {schema,action,package_id,annotation_id,annotation,return_path,annotations_count,changed,written,already,return_digest,result_digest}", review_pack_cmd.cmd_annotate)
    p.add_argument("package", metavar="PACKAGE", help="审阅包 rvp_id，或 package.json / 包目录路径")
    p.add_argument("--block", required=True, metavar="ID", help="被批注块 id（必须真实存在于包内）")
    p.add_argument("--quote", required=True, metavar="TEXT", help="块内原文精确子串（锚点依据，必须出现在该块文本中）")
    p.add_argument("--comment", required=True, metavar="TEXT", help="批注/修改建议（非空）")
    p.add_argument("--by", required=True, metavar="NAME", help="批注人（如 reviewer:bob / bob@example.com，必填）")
    p.add_argument("--id", default=None, metavar="RVA", help="可选：显式 rva_ annotation id（缺省按内容派生）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：批注时间（缺省当前 UTC）")

    p = _rvp_leaf("import", "写（只写 <root>/review-imports/<rvi_*>.json；不改包/真源）：import PACKAGE [--return FILE] [--at UTC] → --return 缺省为包目录 annotations.json；校验包完整性/readonly/source_editable/视图/真源新鲜度（tamper→NF-RVP-003；源变→NF-RVP-004）、回传 canonical/LF/closed schema/return_digest/package_id/doc pin、pack_digest（包在批注后变→NF-RVP-004 stale）；逐批注精确解析 block_id+block_digest+quote：resolved→anchor{annotation_id,block_id,block_digest,quote,quote_digest,offset(quote 首次出现位置),occurrences,status}；缺 block→unresolved block_missing、块摘要不符→block_digest_mismatch、quote 不在块中→quote_mismatch（offset/quote_digest/block_digest 为 null，不乱挂）；重复 import 同 return 幂等 already=true 零写；同 import id 异内容→NF-RVP-005 → nf-review-import/1 {schema,id,package_id,pack_digest,doc_id,doc_digest,return_digest,imported_at,annotations,anchors,counts{annotations,resolved,unresolved},already,written,result_digest}；unresolved 不报错，如实计数 exit0", review_pack_cmd.cmd_import)
    p.add_argument("package", metavar="PACKAGE", help="审阅包 rvp_id，或 package.json / 包目录路径")
    p.add_argument("--return", dest="return_file", default=None, metavar="FILE", help="可选：回传批注 annotations.json 路径（缺省用包目录 sidecar annotations.json）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：导入时间（缺省当前 UTC）")

    p = _rvp_leaf("merge", "写（须显式 --confirm + 具名 human:<name> --by + 非空 --reason，缺任一→NF-RVP-006 exit1 零写）：merge IMPORT [--confirm --by HUMAN --reason TEXT] [--at UTC] → IMPORT 为 rvi_ id 或导入记录路径；校验导入记录/包/真源/锚点复算（tamper→NF-RVP-003；源变/包变→NF-RVP-004 stale）；只把 resolved 批注合并到独立 store <root>/review-annotations/<doc_id>.json（每条含 merged_at/merged_by/merge_reason/merge_digest/anchor{block_id,offset,block_digest,quote_digest,occurrences,status:resolved}/import_id/return_digest；history 追加），真源字节与 package 原样不变；同 id 同内容重复 merge 幂等 already=true 零写；同 id 异内容→NF-RVP-005 零写；unresolved 不合并只列 skipped_unresolved{annotation_id,block_id,reason}；→ nf-review-merge/1 {schema,action,import_id,package_id,doc_id,store_path,changed,written,already,merged,already_merged,skipped_unresolved,counts,merged_at,merge_by,reason,store_digest,merge_digest,result_digest}", review_pack_cmd.cmd_merge)
    p.add_argument("import_ref", metavar="IMPORT", help="导入记录 rvi_id 或 review-imports/<id>.json 路径")
    p.add_argument("--confirm", action="store_true", help="显式确认合并（缺→NF-RVP-006 零写）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类合并人 human:<name>（或 <name> → human:<name>；拒绝机器/占位名）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空合并原因（1..1000 字符）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：合并时间（缺省当前 UTC）")

    p = _rvp_leaf("list", "只读：list → 扫描 <root>/review-packages|review-imports|review-annotations；包逐份校验并标 state current|stale，坏包列 invalid_packages{path,code,message}；imports/stores 列状态与计数；空 root→counts 0 不建目录；→ nf-review-list/1 {schema,packages,invalid_packages,imports,stores,counts{packages,current,stale,invalid_packages,imports,stores,merged_annotations,sidecar_annotations},list_digest}", review_pack_cmd.cmd_list)

    p = _rvp_leaf("verify", "只读零写 fail-closed：verify [PACKAGE|IMPORT] [--expect-digest HEX64] → 无目标扫描全 root；复算 package 原始字节/closed schema/pack_digest/id/块摘要/readonly/source_editable、index.html 重渲染、sidecar return_digest、回传与导入记录（result_digest/id/counts/anchors 与包复算一致）、合并 store（store_digest/merge_digest/history_digest/anchor offset 与包复算一致）、真源源文件 sha256/doc_digest/blocks 仍与包 pin 一致；tamper/语义不自洽→NF-RVP-003 invalid，源/包变或 --expect-digest 不一致→NF-RVP-004 stale（error.result=完整 nf-review-verify/1 报告）；空 root→state=current exit0；不自动修复 → nf-review-verify/1 {schema,scope{kind,target},state,verified,counts,packages,imports,stores,issues[{code,kind,message,path}],state_digest,result_digest}", review_pack_cmd.cmd_verify)
    p.add_argument("target", nargs="?", default=None, metavar="TARGET", help="可选：只核验某审阅包（rvp_id/路径）或某导入记录（rvi_id）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 state_digest 不符→stale NF-RVP-004")

    # ---------------------------------------------------------------- schema-gen (V7-81)
    sgp = sub.add_parser(
        "schema-gen",
        help="V7-81 声明式 schema 生成器（nf-declarative-schema/1，纯 Python）：唯一真源 source schema（canonical JSON+LF 的 JSON Schema Draft 2020-12 子集 + x-form：顶层 $schema/$id nf-generated:<slug>/title/version/description?/type object/properties/required?/additionalProperties:false/examples；字段 type string|integer|boolean 与 title/description/pattern/minLength/maxLength/minimum/maximum/enum/default、x-form widget(text|textarea|email|select|radio|checkbox|number)/label/options[{value,label}]/section/order；未知/不支持关键字明确 NF-SCG-001 拒绝）→ generate [--write] 确定性生成四件 types.py（TypedDict total=False + Required/NotRequired/Literal，__required_keys__/__optional_keys__ 反映必填/可选）+ validator.py（自包含可导入 validate(obj) 返回 [] 或 [{path,keyword,message}]，合法接受、required 缺失/类型/pattern/enum/min/max/minLength/maxLength/额外字段给 JSON Pointer path）+ form.json（fields 按有效顺序含 label/type/required/widget/options/section/constraints/default，sections 分组，与 schema 一致）+ docs.md（标题/字段表/类型/必填/分组/约束/示例）及 manifest.json{source_sha256,source_digest,artifacts[{kind types|validator|form|docs,path,sha256,bytes}],manifest_digest}；每产物头 GENERATED from digest <source_digest> DO NOT EDIT；无时间戳/随机，重复 generate 幂等。check 只读重算对比逐 artifact 报 artifact/path/mismatch/line；verify 校验 manifest/marker/摘要/缺多文件，--expect-digest；篡改→NF-SCG-003 invalid，改 schema 未重生成/漂移/缺件/多件→NF-SCG-004 drift（error.result=完整报告）；regen 后四件全同步。show 只读；validate --data FILE 跑生成器校验（不过→NF-SCG-005 exit1）；init NAME 写 starter schema.json。纯 Python，未接 Rust op / capability-registry / MCP / Studio / TUI（MCP/Studio 如实未做）",
        description="V7-81 声明式 schema 生成器 nf-declarative-schema/1：init|generate [--write]|check|verify|show|validate|form-html；一份 schema 生成类型/校验器/表单/文档四件，deterministic+marker+drift/tamper；form-html 额外只生成静态 HTML 表单（无提交后端）",
    )
    _add_json_flag(sgp)
    sgp.add_argument("--project", default=argparse.SUPPRESS, help="schema 项目目录（内含 schema.json 与 generated/；缺省当前目录）")
    sgp.add_argument("--source", default=argparse.SUPPRESS, help="可选：source schema 文件路径（缺省 <project>/schema.json；必须 canonical JSON+LF）")
    sgp.add_argument("--out", default=argparse.SUPPRESS, help="可选：生成物目录（缺省 <project>/generated）")
    sgsub = sgp.add_subparsers(dest="schema_gen_cmd", required=True, parser_class=NfParser)

    def _sg_leaf(name, help_text, func):
        cp = leaf(sgsub, name, help_text, func)
        cp.add_argument("--project", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--source", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--out", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _sg_leaf("init", "写：init NAME [--project DIR] [--title TITLE] → 在 <project>/schema.json 写 canonical JSON+LF starter source schema（$id=nf-generated:<NAME>，单字段 name 必填，含示例）；已存在拒绝覆盖→NF-SCG-001；不自动 generate → nf-schema-gen-init/1 {schema,action,project_dir,source_path,source_sha256,source_digest,id,title,version,written,changed,result_digest}", schema_gen_cmd.cmd_init)
    p.add_argument("name", metavar="NAME", help="schema slug（^[a-z][a-z0-9-]{1,47}$，用于 $id=nf-generated:<NAME> 与 TypedDict 类名）")
    p.add_argument("--title", default=None, metavar="TITLE", help="可选：表单标题（缺省 NAME）")

    p = _sg_leaf("generate", "写/预演：generate [--write] → 从唯一 source 确定性重算四件 {types.py,validator.py,form.json,docs.md} 与 manifest.json（GENERATED from digest <source_digest> DO NOT EDIT；artifacts sha256/bytes；manifest_digest=sha256(canonical manifest 去 manifest_digest + LF)）；不带 --write 为 dry-run 零写；--write 原子写全部（同源重复幂等 changed=false/written=[]，不删额外文件）；源非法→NF-SCG-001，缺源→NF-SCG-002 → nf-schema-gen-generate/1 {schema,action,dry_run,written,changed,already,source{path,name,sha256,digest,bytes,id,title,version,field_count},out_dir,artifacts[{kind,path,sha256,bytes,status}],manifest{path,name,sha256,bytes,manifest_digest,changed},result_digest}", schema_gen_cmd.cmd_generate)
    p.add_argument("--write", action="store_true", help="写入四件与 manifest.json（缺省仅预演，不创建目录/不写文件）")

    p = _sg_leaf("check", "只读零写：check [--expect-digest HEX64] → 从 source 重算四件+manifest 并与磁盘逐字节比较，报逐 artifact expected/actual sha256/bytes/status 与 issues[{code,kind invalid|drift,artifact,path,mismatch,message,line?,expected_sha256?,actual_sha256?}]；current→exit0 返回 nf-schema-gen-check/1；生成物任一人为改动/陈旧、缺 manifest/生成物、多余文件、manifest 摘要不符→NF-SCG-004 drift（error.result=完整报告）；check 是纯重算对比器，不做完整性 invalid 分类（篡改/marker/manifest 完整性 invalid 003 由 verify 负责）；不修复不写", schema_gen_cmd.cmd_check)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 manifest_digest 不符→drift NF-SCG-004")

    p = _sg_leaf("verify", "只读零写 fail-closed：verify [--expect-digest HEX64] → 同 check 重算对比，并校验 manifest closed 字段/canonical+LF/manifest_digest/_generated marker/source 绑定、每生成物首行或 _generated 的 GENERATED from digest marker 与 manifest.source_digest、manifest 记录的各 artifact sha256/bytes 与实际文件；tamper（改生成物/marker/digest/manifest/缺件重签）→NF-SCG-003 invalid，改 source 未 regen/artifacts 旧/额外文件/缺 manifest→NF-SCG-004 drift，--expect-digest 过期→NF-SCG-004；current→exit0 返回 nf-schema-gen-verify/1；不修复不重建", schema_gen_cmd.cmd_verify)
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：与当前 manifest_digest 不符→drift NF-SCG-004")

    p = _sg_leaf("show", "只读：show → 编译 source 返回 nf-schema-gen-show/1 {schema,id,title,version,description,project_dir,source{path,sha256,digest,bytes,field_count},fields[{name,label,type,required,widget,section,order,options,constraints,description?,default?}],sections[],examples[],state current|stale|ungenerated,generated{present,manifest_digest,artifact_status},issues[],show_digest}；源非法→NF-SCG-001；manifest/生成物 invalid→NF-SCG-003；drift 仍 exit0 标 state=stale", schema_gen_cmd.cmd_show)

    p = _sg_leaf("validate", "只读：validate --data FILE|- → 用当前 source 编译的校验规则校验待校验对象（与生成 validator.py 相同规则）；合法→exit0 返回 nf-schema-gen-validate/1 {schema,valid:true,error_count:0,errors:[],source_digest,data_sha256,result_digest}；非法→NF-SCG-005 exit1（error.result=完整 nf-schema-gen-validate/1，errors[{path,keyword,message}] 给 JSON Pointer）；数据文件缺失→NF-SCG-002，非法 JSON→NF-SCG-001", schema_gen_cmd.cmd_validate)
    p.add_argument("--data", required=True, metavar="FILE", help="待校验 JSON 对象文件路径；- 表示从 stdin 读取")

    p = leaf(sgsub, "form-html", "只读（可选 --out 只写该 HTML 文件）：form-html [--project DIR] [--source FILE] [--out FILE.html] → 编译当前 source schema（canonical JSON+LF；不要求已 generate/不读 generated/）并按编译后的 form 字段/分组/默认值/约束生成确定性静态 HTML 表单（html.escape 转义；textarea/select/radio/checkbox/number/email/text 控件；required/pattern/minlength/maxlength/min/max 属性；明确 data-nf-no-backend=true 不含提交后端/JS/网络）→ nf-schema-gen-form-html/1 {schema,id,title,version,source_digest,html,html_sha256,html_bytes,out?,result_digest}；html 为 UTF-8 LF；--out 只写该文件（目录→NF-SCG-001）；source 非法/缺失→NF-SCG-001/002；不改 generated/、不写 store", schema_gen_html_cmd.cmd_form_html)
    p.add_argument("--project", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--source", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    p.add_argument("--out", dest="html_out", default=None, metavar="FILE.html", help="可选：把 HTML 写到该文件（UTF-8 LF）；缺省只在结果/摘要中返回")

    # ---------------------------------------------------------------- extension-source (V7-82)
    esp = sub.add_parser(
        "extension-source",
        help="V7-82 扩展源与更新通道（nf-extension-update/1，纯 Python）：登记多个扩展源（本地 folder|zip|intranet-mirror 与真实 HTTP http-index|intranet-http：仅 http/https，std-lib net_http；显式 URL 才联网）→ scan/list-updates 只读列可用更新（SemVer current→available、source、candidate_digest；不写 installed 不自动升级；坏源 state=invalid+reason 不崩；多源/多版本/同版不同摘要冲突列出并须 --source）→ diff-update 升级前看 version/metadata/permissions/files added removed changed(path/sha256/bytes)/digest 与新增权限提醒、plan_digest（只读零写）→ upgrade 必须 --confirm + 具名人类 --by + 非空 --reason（歧义须 --source；可选 --plan-digest/--expect-digest 钉住 diff 防 stale）才重验源/摘要/文件 bytes 并复制 payload 到 store，写 active_version+previous_version+history（原子记录/版本快照）；未确认/非人类/空原因/冲突/tamper/stale 零写；install 首装同闸；rollback 同样需 --confirm+--by+--reason，回上一已装版本 exact 旧 files/permissions/digest（验证快照）并留 history，无 previous 拒，rollback 后可再升级；show 只读校验已装记录；verify 只读全量/单扩展 fail-closed。错误码 NF-EXTU-001..008。未接 Rust op/capability-registry/MCP/Studio/TUI",
        description="V7-82 扩展源与更新通道 nf-extension-update/1：extension-source add|list|remove|scan|list-updates|diff-update|install|upgrade|rollback|show|verify；多源只读列更新、显式确认升级、diff、回退",
    )
    _add_json_flag(esp)
    esp.add_argument("--root", default=argparse.SUPPRESS, help="扩展源数据根目录（extension-sources.json 与 extension-store/ 所在；缺省当前目录；只读命令不创建目录）")
    essub = esp.add_subparsers(dest="extension_source_cmd", required=True, parser_class=NfParser)

    def _es_leaf(name, help_text, func):
        cp = leaf(essub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _es_leaf("add", "写源注册表：add ID --kind folder|zip|intranet-mirror|http-index|intranet-http --path PATH [--priority 0..999] → 校验 id/kind（本地 folder/intranet-mirror=目录、zip=文件，路径解析为绝对路径；HTTP http-index/intranet-http 的 --path 必须是 http/https 绝对 URL，禁 userinfo/query/fragment，仅显式 URL 才联网、不发明端点）；重复 id 拒 NF-EXTU-001 零写；写 <root>/extension-sources.json（canonical LF + registry_digest）→ nf-extension-source-result/1 action=add", extension_update_cmd.cmd_add)
    p.add_argument("id", metavar="ID", help="源 id（^[a-z][a-z0-9_-]{1,31}$）")
    p.add_argument("--kind", required=True, choices=["folder", "zip", "intranet-mirror", "http-index", "intranet-http"], help="源类型：folder/zip/intranet-mirror 本地；http-index/intranet-http 为真实 HTTP GET index.json/payloads 源（仅 http/https 绝对 URL，不联网其他地址）")
    p.add_argument("--path", required=True, metavar="PATH", help="源路径（folder/intranet-mirror 为目录，zip 为 .zip 文件；相对路径相对 --root）")
    p.add_argument("--priority", type=int, default=100, help="优先级 0..999（大者优先；同内容多源未 --source 时取高优先级，缺省 100）")

    p = _es_leaf("list", "只读：list 已登记源 → nf-extension-source-result/1 action=list（sources/count/registry_digest）；注册表缺失=空；注册表被改→NF-EXTU-003", extension_update_cmd.cmd_list)

    p = _es_leaf("remove", "写源注册表：remove ID → 仅移出注册表，不删源文件、不删已安装扩展/历史；未知 id→NF-EXTU-002 零写 → nf-extension-source-result/1 action=remove", extension_update_cmd.cmd_remove)
    p.add_argument("id", metavar="ID", help="已登记源 id")

    p = _es_leaf("scan", "只读零写：scan → 逐个读取已登记源 index.json 与 payload 字节（本地 folder/intranet 目录、真实 zip 用 zipfile 只读解压到内存，拒绝 ../绝对路径/反斜杠/符号链接/重复条目/加密/过大 zip；http-index/intranet-http 用 net_http 真实 GET 同一 origin 下的 index.json 与 payloads/<ext>/<version>/<rel>，超时/过大/重定向限制/非 2xx→state=invalid 不崩），校验 index_digest/manifest_digest/candidate_digest 与每文件 sha256/bytes；坏源 state=invalid+reason 不崩；→ nf-extension-scan/1 {schema,sources[{id,kind,path,priority,state,reason,detail,index_digest,candidates[{id,version,manifest_digest,candidate_digest}]}],counts,scan_digest}", extension_update_cmd.cmd_scan)

    p = _es_leaf("list-updates", "只读零写：list-updates →（含本地与 http-index/intranet-http 源，HTTP 只读 GET）读取每个已安装扩展 active_version（SemVer 2.0.0 比较），列所有来自有效源的新版本候选（不写 installed、不自动升级）；→ nf-extension-update-list/1 {schema,sources,updates[{extension,current_version,available_version,source,source_kind,priority,candidate_digest,manifest_digest,conflict,selected}],conflicts[{extension,current_version,candidates[],reason,message}],up_to_date,counts,list_digest}；同 id 多个不同候选（版本或摘要）标 conflict 并在 conflicts 列出、不静默选；坏源 state=invalid 不崩；已装被篡改→NF-EXTU-003", extension_update_cmd.cmd_list_updates)

    p = _es_leaf("diff-update", "只读零写（升级前看 diff）：diff-update EXT [--source SRC] [--version VER] → 解析候选（歧义/冲突未 --source→NF-EXTU-006）→ nf-extension-diff/1 {schema,extension,from{version,manifest,permissions,files,manifest_digest,digest},to{version,manifest,permissions,files,manifest_digest,candidate_digest},version_change,metadata{added,removed,changed},permissions{added,removed},files{added[{path,sha256,bytes}],removed[...],changed[{path,from{sha256,bytes},to{...},sha256{from,to},bytes{from,to}}]},digest{from,to,changed},source,candidate_digest,manifest_digest{from,to},warnings(新增权限/文件变化提醒),diff_digest,plan,schema plan_digest=plan.plan_digest,plan_digest,result_digest}；不写任何文件；无更新→NF-EXTU-008", extension_update_cmd.cmd_diff)
    p.add_argument("extension", metavar="EXT", help="扩展 id（如 com.nf.export）")
    p.add_argument("--source", default=None, metavar="SRC", help="明确候选来源 id（多源/多版本/同版不同摘要冲突时必须；只有一个来源提供可省略）")
    p.add_argument("--version", default=None, metavar="VER", help="可选：明确候选 SemVer 版本（同源多版本候选时用）")

    p = _es_leaf("install", "写（首装；同闸同校验）：install EXT [--source SRC] [--version VER] --confirm --by HUMAN --reason TEXT [--at UTC] [--expect-digest HEX64] → 缺 --confirm 或 --by 非具名人类或 --reason 空→NF-EXTU-005 exit1 零写；仅从源读取候选（--version 缺省时须无歧义），重验源/index/payload 后写 store 版本快照 + installed record（active_version=version, previous_version=null, history action=install）；已安装拒→NF-EXTU-006；→ nf-extension-upgrade/1 action=install", extension_update_cmd.cmd_install)
    p.add_argument("extension", metavar="EXT", help="扩展 id")
    p.add_argument("--source", default=None, metavar="SRC", help="明确候选来源 id（歧义时必填）")
    p.add_argument("--version", default=None, metavar="VER", help="可选：明确候选 SemVer 版本")
    p.add_argument("--confirm", action="store_true", help="显式人工确认（缺省 NF-EXTU-005 零写）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类（human:<name> 或 <name>；拒绝机器/自动身份）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空原因（<=1000）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：UTC ISO YYYY-MM-DDTHH:MM:SSZ（缺省当前时间）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：期望候选 candidate_digest；不符→NF-EXTU-004 stale 零写")

    p = _es_leaf("upgrade", "写（升级；先 diff 再确认）：upgrade EXT [--source SRC] [--version VER] --confirm --by HUMAN --reason TEXT [--at UTC] [--plan-digest HEX64] [--expect-digest HEX64] → 写闸先判（缺 --confirm/非具名人类 --by/空 --reason→NF-EXTU-005 exit1 零写）；歧义/冲突未 --source（或同源多版本未 --version）→NF-EXTU-006 零写；仅接受比 active_version 更新的 SemVer；重验源 index_digest/候选摘要/payload sha256+bytes（写前再次重读）；--plan-digest 与当前重算 plan_digest 不符或 --expect-digest 不符→NF-EXTU-004 stale 零写；源已损坏/被改→NF-EXTU-003 零写；通过后复制候选 payload 到 extension-store/<id>/<version>/、写 active_version 新版本 + previous_version=旧 active + versions 快照 + 追加 history（prev_history_digest 链）并重算 state_digest；旧版本快照保留供 rollback → nf-extension-upgrade/1 action=upgrade", extension_update_cmd.cmd_upgrade)
    p.add_argument("extension", metavar="EXT", help="扩展 id")
    p.add_argument("--source", default=None, metavar="SRC", help="明确候选来源 id（歧义时必填）")
    p.add_argument("--version", default=None, metavar="VER", help="可选：明确候选 SemVer 版本")
    p.add_argument("--confirm", action="store_true", help="显式人工确认（缺省 NF-EXTU-005 零写）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="具名人类（human:<name> 或 <name>；拒绝机器/自动身份）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="非空原因（<=1000）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：UTC ISO YYYY-MM-DDTHH:MM:SSZ")
    p.add_argument("--plan-digest", dest="plan_digest", default=None, metavar="HEX64", help="可选：diff-update 返回的 plan_digest；源/已装在此期间变化→NF-EXTU-004 stale 零写")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：期望候选 candidate_digest；不符→NF-EXTU-004 stale 零写")

    p = _es_leaf("rollback", "写（回退一步）：rollback EXT [--confirm] [--by HUMAN] [--reason TEXT] [--at UTC] → 回退是恢复性写操作，不强制 --confirm；--by 缺省 human:local、--reason 缺省固定原因，显式给出时严格校验（非具名人类/空白/超长→NF-EXTU-005 零写）；无 previous_version→NF-EXTU-007 零写；重验目标版本快照全部文件 sha256/bytes 与记录完全一致（被篡改/缺失→NF-EXTU-003 零写）后切 active_version=previous_version、previous_version=null、追加 history action=rollback（versions 快照保留；旧 files/permissions/digest exact 仍是该版本记录）→ 再次 rollback 因无 previous 拒；rollback 后可再 upgrade 同一候选；→ nf-extension-rollback/1", extension_update_cmd.cmd_rollback)
    p.add_argument("extension", metavar="EXT", help="扩展 id")
    p.add_argument("--confirm", action="store_true", help="可选：人工确认标记（兼容统一写闸；rollback 不强制）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="可选：具名人类（缺省 human:local；显式给出时拒绝机器/自动身份）")
    p.add_argument("--reason", default=None, metavar="TEXT", help="可选：原因（缺省 rollback to previous version；显式给出时须非空 <=1000）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：UTC ISO YYYY-MM-DDTHH:MM:SSZ")

    p = _es_leaf("show", "只读：show EXT → 完整重验已装记录 closed schema/state_digest/versions digest/history 链/state_digest 与磁盘快照每个文件 sha256/bytes，再返回 nf-extension-installed/1 {schema,id,active_version,previous_version,versions[{version,manifest,permissions,files,manifest_digest,candidate_digest,digest,source_id,installed_at,installed_by,reason}],history[{seq,action,from_version,to_version,...,prev_history_digest,history_digest}],state_digest}；未装→NF-EXTU-002；被改→NF-EXTU-003；不读不写源", extension_update_cmd.cmd_show)
    p.add_argument("extension", metavar="EXT", help="扩展 id")

    p = _es_leaf("verify", "只读零写 fail-closed：verify [EXT] [--expect-digest HEX64] → 无 EXT 校验注册表全部源（index/payload/digest）与全部已装记录（record/history/state_digest + store 快照文件 sha/bytes）；有 EXT 只核验该扩展的已装记录；任一处 invalid→NF-EXTU-003（error.result=完整 nf-extension-verify/1 报告）；--expect-digest 与 state_digest 不符→NF-EXTU-004 stale（error.result 报告）；current→exit0 → nf-extension-verify/1 {schema,scope,state,verified,counts,sources,installed,issues[{code,kind,message,target?}],state_digest,result_digest}；不修复不写", extension_update_cmd.cmd_verify)
    p.add_argument("extension", nargs="?", default=None, metavar="EXT", help="可选：只核验该扩展的已装记录")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：期望当前 state_digest；不符→NF-EXTU-004 stale")

    # ---------------------------------------------------------------- style-pack (V7-83)
    stp = sub.add_parser(
        "style-pack",
        help="V7-83 样式包（nf-style-pack/1，纯 Python）：可分享样式包 manifest{id,name,version SemVer,formats[markdown,docx,html]三格式通用,tokens(font_family/font_size_pt/heading_sizes_pt/line_height(百分比整数,160=1.6)/paragraph_spacing_pt/margins_pt/cover/colors),created_at,created_by,pack_digest} → list/show/preview 只读（show/preview 输出真实 tokens + 由 tokens 精确生成的 CSS + HTML 样张：封面/标题/正文/段落；样式可见即可用）→ apply --doc DOC --style STYLE 把样式应用到真实内容文档（.md/.html/.docx/.json 文档模型）：只变 style_ref/tokens/CSS/render，正文 text/structure/words/content_digest 逐字节保持，content_preserved=true、source_modified=false、源文档不改，状态写 style-pack-state/docs/<doc_id>.json（A→B→A 多次换样式内容摘要稳定，history 留痕）→ diff A B 只读列 changed token paths old→new + 左右 CSS/样张并排预览，无差异 no_changes=true → export STYLE --out FILE 写可分享 canonical pack+LF 并给 pack_sha256/pack_digest；import FILE 到新 root 校验 closed schema/SemVer/formats/tokens/pack_digest/摘要（篡改→NF-SPK-003、旧绑定或 --expect-digest 不符→NF-SPK-004 stale、同 id 异内容→NF-SPK-005）；verify [STYLE] 只读重验全部 pack 与 apply 状态（tamper→NF-SPK-003、源变/缺失/旧绑定/--expect-digest 过期→NF-SPK-004）；错误码 NF-SPK-001..005。render-docx STYLE --doc DOC.docx --out FILE：加载校验样式包+源 docx 真实 OOXML 提取正文块（Title/Subtitle/Heading1..3/段落/列表，表格内段落也不丢字）→ 生成真实 .docx（word/styles.xml 映射 font/size/color/heading/行高/段距，sectPr pgMar 映射 margins；固定 ZIP 元数据+pack.created_at 的 docProps，字节确定；正文只来自源、不增造）写成新文件（不覆盖已存在→NF-SPK-005；--expect-digest 不符→NF-SPK-004 stale；源文档不改）。未接 Rust op/capability-registry/MCP/Studio/TUI",
        description="V7-83 样式包 nf-style-pack/1：style-pack list|show|preview|apply|diff|export|import|verify|render-docx；三格式通用 tokens、可见 CSS/HTML 样张、换样式不丢内容、差异预览、可分享导入、真实 OOXML .docx 样式渲染",
    )
    _add_json_flag(stp)
    stp.add_argument("--root", default=argparse.SUPPRESS, help="样式包数据根目录（style-packs/ 与 style-pack-state/ 所在；缺省当前目录；只读命令不创建目录）")
    stpsub = stp.add_subparsers(dest="style_pack_cmd", required=True, parser_class=NfParser)

    def _stp_leaf(name, help_text, func):
        cp = leaf(stpsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    _stp_leaf("list", "只读零写：list → nf-style-pack-list/1 {schema,packs[{id,name,version,pack_digest,formats,font_family,font_size_pt,heading_sizes_pt,line_height,paragraph_spacing_pt,created_at,created_by,state}],invalid[{file,code,message}],count,invalid_count,list_digest,result_digest}；空 root count=0 不建目录；坏包列 invalid 不崩、不静默", style_pack_cmd.cmd_list)

    p = _stp_leaf("show", "只读：show STYLE → 校验 store 样式包（closed schema/语义/pack_digest/canonical+LF）并返回 nf-style-pack-show/1 {schema,state:\"current\",pack,tokens,formats,preview(nf-style-pack-preview/1 含真实 tokens/CSS/HTML 样张),result_digest}；未找到→NF-SPK-002；被篡改/非法→NF-SPK-003", style_pack_cmd.cmd_show)
    p.add_argument("style", metavar="STYLE", help="样式 id（^sty_[a-z0-9][a-z0-9_-]{2,47}$）")

    p = _stp_leaf("preview", "只读零写：preview STYLE → nf-style-pack-preview/1 {schema,style{id,name,version,pack_digest},tokens(原样),formats,css,html,samples{cover{title,subtitle,footer,rule},headings[3],body,paragraphs[3]},preview_digest,result_digest}；CSS/HTML 数值与 tokens 逐项一致（font_family/font_size_pt/heading_sizes_pt/line_height/paragraph_spacing_pt/margins_pt/cover/colors），HTML 样张含封面/一~三级标题/正文/段落；纯内存零写", style_pack_cmd.cmd_preview)
    p.add_argument("style", metavar="STYLE", help="样式 id")

    p = _stp_leaf("apply", "写（只写样式状态，不改源文档）：apply --doc DOC --style STYLE [--at UTC] [--by HUMAN] [--expect-digest HEX64] → 解析 .md/.html/.docx（真实 OOXML zip）/json(nf-style-pack-doc/1) 为内容块 → 校验样式包/expect-digest（不符→NF-SPK-004 stale 零写）→ 渲染 CSS/HTML/Markdown/docx JSON 投影 → 只变 style_ref/tokens/CSS/render，正文 blocks/plain_text/words/chars/content_digest 与原文档一致且多次换样式稳定，content_preserved=true、source_modified=false；写 style-pack-state/docs/<doc_id>.json（history 链/state_digest；A→B→A 留 3 条；同样式重复 apply 幂等 already=true changed=false）；→ nf-style-pack-apply/1 {schema,doc_id,doc_format,doc_source,source_sha256,source_bytes,content_digest,content_preserved,source_modified,title,words,chars,blocks_count,headings_count,style_ref,previous_style_ref,style_changed,tokens,css,styled_html,styled_markdown,docx_projection,render_digest,applied_at,applied_by,already,changed,state_path,state_digest,history_digest,history_count,result_digest}；bad --at/--by/坏文档→NF-SPK-001；文档/样式未找到→NF-SPK-002；包或已存状态被篡改→NF-SPK-003 零写", style_pack_cmd.cmd_apply)
    p.add_argument("--doc", required=True, metavar="DOC", help="源文档路径（.md/.markdown/.html/.htm/.docx/.json 文档模型）；只读，绝不修改源文档")
    p.add_argument("--style", required=True, metavar="STYLE", help="要应用的样式 id")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：UTC ISO YYYY-MM-DDTHH:MM:SSZ（缺省当前时间）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="可选：具名人类（缺省 human:local；拒绝机器/占位身份）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：期望样式包 pack_digest；不符→NF-SPK-004 stale 零写")

    p = _stp_leaf("diff", "只读零写（换样式前预览差异）：diff STYLE_A STYLE_B → nf-style-pack-diff/1 {schema,left{id,name,version,pack_digest},right{...},no_changes,changed[{path:\"tokens.<...>\",old,new}],changed_count,meta_changes[{path:name|version,old,new}],preview{left:nf-style-pack-preview/1,right:nf-style-pack-preview/1},diff_digest,result_digest}；changed 列出字号/行高/段距/页边距/封面/颜色/字体等全部变化（old→new），preview 含左右各自 CSS+HTML 样张；同内容→no_changes=true；未知样式→NF-SPK-002；零写", style_pack_cmd.cmd_diff)
    p.add_argument("style_a", metavar="STYLE_A", help="左侧/原样式 id")
    p.add_argument("style_b", metavar="STYLE_B", help="右侧/目标样式 id")

    p = _stp_leaf("export", "写文件（不覆盖已有文件）：export STYLE --out FILE → 校验样式包后把 canonical JSON+LF 的 nf-style-pack/1 写到 FILE（可分享包）；目标已存在→NF-SPK-005 零写；→ nf-style-pack-export/1 {schema,style_id,style_version,pack_digest,pack_sha256(导出文件字节 sha256),bytes,out,export_digest,result_digest}；未找到→NF-SPK-002", style_pack_cmd.cmd_export)
    p.add_argument("style", metavar="STYLE", help="要导出的样式 id")
    p.add_argument("--out", required=True, metavar="FILE", help="导出文件路径（必须不存在；父目录自动创建）")

    p = _stp_leaf("import", "写（导入到当前 --root）：import FILE [--expect-digest HEX64] → 读取待导入 pack：必须 canonical JSON+LF、closed schema、id/name/SemVer/formats 三格式/tokens 语义/created_at/by/pack_digest 全部校验（篡改/非法→NF-SPK-003 零写）；--expect-digest 与 pack_digest 不符→NF-SPK-004 stale 零写；同 id 同摘要幂等（already=true 零写）；同 id 异摘要→NF-SPK-005 冲突零写；写入 style-packs/<id>.json 原子；→ nf-style-pack-import/1 {schema,action:\"import\",style_id,style_version,pack_digest,pack_sha256,bytes,source_file,source_sha256,already,written[],result_digest}；文件缺失→NF-SPK-002", style_pack_cmd.cmd_import)
    p.add_argument("file", metavar="FILE", help="待导入的样式包 JSON 文件路径")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：期望 pack_digest；不符→NF-SPK-004 stale 零写")

    p = _stp_leaf("verify", "只读零写 fail-closed：verify [STYLE] [--expect-digest HEX64] → 无 STYLE 全量核验 style-packs/*.json（canonical+LF/closed schema/语义/pack_digest/文件名=id）与 style-pack-state/docs/*.json（state_digest/history 链/末条一致/引用样式包摘要绑定/源文档 sha256+bytes 仍一致）；有 STYLE 只核验该样式包；→ nf-style-pack-verify/1 {schema,scope{kind:all|style,target},state:current|stale|invalid,verified,counts{packs,valid_packs,invalid_packs,docs,valid_docs,stale_docs,invalid_docs,issues},packs[{id,version,pack_digest,state}],docs[{doc_id,doc_format,style_id,style_version,pack_digest,state,state_digest}],issues[{code,kind:invalid|stale,message,target}],state_digest,result_digest}；任一篡改→NF-SPK-003（error.result=完整报告）；源变/缺失/旧绑定/--expect-digest 不符→NF-SPK-004（error.result=报告）；current exit0；不修复不写；verify STYLE 未找到→NF-SPK-002", style_pack_cmd.cmd_verify)
    p.add_argument("style", nargs="?", default=None, metavar="STYLE", help="可选：只核验该样式包")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：期望当前 state_digest；不符→NF-SPK-004 stale")

    p = _stp_leaf("render-docx", "写文件（不覆盖已有文件）：render-docx STYLE --doc DOC.docx --out FILE [--at UTC] [--by HUMAN] [--expect-digest HEX64] → 校验样式包/expect-digest（不符→NF-SPK-004 stale 零写）→ 读取源 .docx 真实 OOXML（word/document.xml 的 Title/Subtitle/Heading1..3/段落/列表；表格内段落也按顺序抽取，不丢字）→ 计算 content_digest/words/chars/blocks/headings（与 apply 同口径）→ 渲染真实 .docx zip：word/styles.xml 映射 font_family/字号(半磅)/正文·标题·强调色/Heading1..3/行高(240=单倍)/段距/Title·Subtitle·Footer 字号/cover.rule 边框，sectPr pgMar=页边距×20，pgSz=A4；固定 ZIP 元数据 (1980-01-01) + docProps title/created/modified=pack.created_at、creator=nf-style-pack/1（无当前时间/随机量，字节确定）；回读重验正文摘要一致否则内部失败零写；输出 O_EXCL 新建绝不覆盖已有文件/目录/符号链接（已存在→NF-SPK-005，--out 为目录→NF-SPK-001）；源文档只读不改 → nf-style-pack-render-docx/1 {schema,action,style_ref,tokens,doc_source,source_sha256,source_bytes,source_modified:false,content_digest,content_preserved:true,title,words,chars,blocks_count,headings_count,out,bytes,sha256,docx_parts,zip_timestamp,rendered_at,rendered_by,result_digest}", style_pack_cmd.cmd_render_docx)
    p.add_argument("style", metavar="STYLE", help="要渲染的样式 id")
    p.add_argument("--doc", required=True, metavar="DOCX", help="源 .docx 路径（真实 OOXML zip；只读，绝不修改源文档）")
    p.add_argument("--out", required=True, metavar="FILE", help="输出 .docx 文件路径（必须不存在；父目录自动创建；不覆盖已有文件）")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：UTC ISO YYYY-MM-DDTHH:MM:SSZ（记入结果 rendered_at，不进入 docx 字节）")
    p.add_argument("--by", default=None, metavar="HUMAN", help="可选：具名人类（缺省 human:local；拒绝机器/占位身份）")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：期望样式包 pack_digest；不符→NF-SPK-004 stale 零写")

    # ---------------------------------------------------------------- data-source (V7-84)
    dsp = sub.add_parser(
        "data-source",
        help="V7-84 数据源适配器（nf-data-source/1，纯 Python）：数据槽位接本地 CSV/JSON/SQLite 或真实 HTTP http-json|http-csv（locator 为 http/https URL，net_http GET；credential_ref 仅 env:VAR 引用，secret 不落盘/不输出）：配置 {schema_version:\"nf-data-source/1\",id ds_*,name,slot_id,kind csv|json|sqlite|http-json|http-csv,locator,table|query?(只读 SELECT),schema{fields[{name,type string|integer|number|boolean,required?}],primary?},refresh{policy manual|on_open|ttl_seconds?},credential_ref? env:VAR 仅引用名,created_at,created_by,config_digest} → add --config FILE（closed 校验；inline password/token/api_key/secret/dsn 明文键拒；同 id 同内容幂等，异内容冲突）→ list/show/remove → refresh 离线解析 CSV 表头+typed rows / JSON 对象数组 / SQLite 只读查询，按 schema 校验类型/必填，写 data-source-cache/<id>.json {state connected|invalid_schema|disconnected,rows,row_count,rows_digest,rows_seen,issue_count,issues,reason,refreshed_at,expires_at,source_sha256,source_bytes,cache_digest} → read 仅 current 返回 typed rows/fields/rows_digest（manual 只读缓存；on_open 每次读取刷新；ttl 过期 status=stale、read NF-DSA-004 要求 refresh，不静默旧数据；源文件变了 stale；缺文件/坏 CSV/坏 JSON/DB 缺表/查询错误 disconnected+reason，不崩不返回假数据）→ status/verify（tamper config/cache/schema/rows/digest/refresh 时间/policy 失败；verify 全量/单源，--expect-digest；无效 NF-DSA-003、stale/未刷新/断连 NF-DSA-004）；credential_ref env:VAR 只存引用名，环境变量值永不写入 config/cache/status/error/output；错误码 NF-DSA-001..007。未接 Rust op/capability-registry/MCP/Studio/TUI",
        description="V7-84 数据源适配器 nf-data-source/1：data-source add|list|show|remove|refresh|read|status|verify；本地 CSV/JSON/SQLite 离线可用 + 真实 HTTP http-json|http-csv（仅显式 URL 联网、env:VAR 凭据引用、超时/大小上限/脱敏）、声明 schema 与刷新方式、断连清晰提示",
    )
    _add_json_flag(dsp)
    dsp.add_argument("--root", default=argparse.SUPPRESS, help="数据源数据根目录（data-sources/ 与 data-source-cache/ 所在；源 locator 相对此 root；缺省当前目录；只读命令不创建目录）")
    dspsub = dsp.add_subparsers(dest="data_source_cmd", required=True, parser_class=NfParser)

    def _dsp_leaf(name, help_text, func):
        cp = leaf(dspsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _dsp_leaf("add", "写：add --config FILE [--at UTC] [--by HUMAN] → 读取 nf-data-source/1 配置草稿（可带/不带 created_at/created_by/config_digest）：closed 结构+语义校验（id/name/slot_id/kind/locator/schema.fields 名唯一且 type 已知/refresh policy/query 只读 SELECT），拒绝 inline password/token/api_key/secret/dsn 明文键（NF-DSA-001）；credential_ref 仅 env:VAR 引用名；补全 created_at/by/config_digest 后写 data-sources/<id>.json（canonical JSON+LF 原子）；同 id 同字节幂等 already=true，异内容 NF-DSA-007 零写 → nf-data-source-add/1", data_source_cmd.cmd_add)
    p.add_argument("--config", required=True, metavar="FILE", help="nf-data-source/1 配置草稿 JSON 文件")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：created_at（草稿未给时）；UTC YYYY-MM-DDTHH:MM:SSZ")
    p.add_argument("--by", default=None, metavar="HUMAN", help="可选：created_by（草稿未给时；缺省 human:local；拒绝机器/占位身份）")

    _dsp_leaf("list", "只读零写：list → nf-data-source-list/1 {schema,sources[{id,name,slot_id,kind,locator,policy,ttl_seconds,config_digest,state,connected,refreshed_at,expires_at,row_count,rows_digest,reason}],invalid[{file,code,message}],count,invalid_count,list_digest,result_digest}；空 root count=0 不建目录；坏配置/坏缓存列 invalid 不崩", data_source_cmd.cmd_list)

    p = _dsp_leaf("show", "只读：show ID → 校验配置（canonical+LF/closed/语义/config_digest）并返回 nf-data-source-show/1 {schema,config,status(nf-data-source-status/1),result_digest}；未找到 NF-DSA-002；被篡改 NF-DSA-003", data_source_cmd.cmd_show)
    p.add_argument("source_id", metavar="ID", help="数据源 id（^ds_[a-z0-9][a-z0-9_-]{2,47}$）")

    p = _dsp_leaf("remove", "写：remove ID → 删除 data-sources/<id>.json 与 data-source-cache/<id>.json（不存在缓存则不删）→ nf-data-source-remove/1 {schema,id,removed_config,removed_cache,result_digest}；未找到 NF-DSA-002", data_source_cmd.cmd_remove)
    p.add_argument("source_id", metavar="ID", help="要移除的数据源 id")

    p = _dsp_leaf("refresh", "写缓存（离线零网络）：refresh ID [--at UTC] → 重新读取本地源：CSV（表头+行宽/类型解析）、JSON（对象数组）、SQLite（只读 URI mode=ro；table 选择声明字段或只读 SELECT query）；按 schema 校验必填/类型（CSV 解析 int/number/true|false，JSON 原生类型，SQLite 0/1→bool）→ 写 data-source-cache/<id>.json（canonical JSON+LF，cache_digest/rows_digest/expires_at）：state connected（rows/row_count/rows_digest）| invalid_schema（issues[{row,field,code,message}]，rows=[] 不返回假数据）| disconnected（reason 如 source_missing/csv_invalid/json_invalid/table_missing/query_error，不崩）→ nf-data-source-refresh/1 {schema,source_id,state,connected,reason,issues,issue_count,rows_seen,row_count,rows_digest,refreshed_at,expires_at,policy,ttl_seconds,source_sha256,source_bytes,credential_ref,config_digest,cache_digest,cache_path,result_digest}；状态为 disconnected/invalid_schema 时命令仍 exit0 并给 connected=false+reason/issues（read 才拒绝）；--at 为刷新时间也是 TTL 起点", data_source_cmd.cmd_refresh)
    p.add_argument("source_id", metavar="ID", help="数据源 id")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：刷新时间（TTL 起点）；UTC YYYY-MM-DDTHH:MM:SSZ")

    p = _dsp_leaf("read", "读（返回真实 typed rows）：read ID [--at UTC] → manual：只读经完整性校验的缓存，current 才返回；on_open：每次 read 先重新解析本地源（并写缓存）；ttl：过期/源文件 sha256 变化（覆盖 CSV/JSON/SQLite 文件字节）/配置变化→stale 拒绝旧数据；缓存缺失 not_refreshed→NF-DSA-004；断连→NF-DSA-005；行 schema 未过→NF-DSA-006；错误 result 均为 nf-data-source-status/1（不含 rows）→ 成功 nf-data-source-read/1 {schema,source_id,name,slot_id,kind,locator,policy,ttl_seconds,state:\"connected\",connected:true,fields,primary,rows,row_count,rows_digest,refreshed_at,expires_at,source_sha256,credential_ref,config_digest,cache_digest,result_digest}", data_source_cmd.cmd_read)
    p.add_argument("source_id", metavar="ID", help="数据源 id")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：评估时间（TTL 过期判断）；UTC YYYY-MM-DDTHH:MM:SSZ")

    p = _dsp_leaf("status", "只读：status ID [--at UTC] → 核验配置与缓存完整性，按当前时间/源文件 sha256 判定 state connected|stale（ttl_expired/source_changed/config_changed）|disconnected（source_missing 等）|invalid_schema|not_refreshed，connected/needs_refresh/reason/issues/row_count/rows_digest/refreshed_at/expires_at/source_sha256/cache_digest/evaluated_at → nf-data-source-status/1；不写缓存不返回 rows；缓存被篡改 NF-DSA-003", data_source_cmd.cmd_status)
    p.add_argument("source_id", metavar="ID", help="数据源 id")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：评估时间（TTL 过期判断）；UTC YYYY-MM-DDTHH:MM:SSZ")

    p = _dsp_leaf("verify", "只读零写 fail-closed：verify [ID] [--expect-digest HEX64] [--at UTC] → 全量或单源核验 data-sources/*.json（canonical JSON+LF/closed/语义/config_digest/文件名=id）与 data-source-cache/*.json（canonical/closed/cache_digest/rows_digest/row_count/类型/schema 绑定/expires_at=refreshed_at+ttl/源文件 sha256+bytes）；孤儿缓存/坏配置/篡改→invalid；未刷新/TTL 过期/源变/源缺失/配置变更/断连/invalid_schema→stale；--expect-digest 不符→stale；→ nf-data-source-verify/1 {schema,scope{kind:all|source,target},state:current|stale|invalid,verified,counts{configs,valid_configs,invalid_configs,caches,valid_caches,current,stale,invalid,issues},sources[...],issues[{code,kind:invalid|stale,message,target}],issue_count,state_digest,verified_at,result_digest}；invalid→NF-DSA-003（error.result=报告）；stale→NF-DSA-004（error.result=报告）；current exit0；空 root current 不建目录；单源未找到 NF-DSA-002", data_source_cmd.cmd_verify)
    p.add_argument("source_id", nargs="?", default=None, metavar="ID", help="可选：只核验该数据源")
    p.add_argument("--expect-digest", dest="expect_digest", default=None, metavar="HEX64", help="可选：期望当前 state_digest；不符→NF-DSA-004 stale")
    p.add_argument("--at", default=None, metavar="UTC", help="可选：评估时间（TTL 过期判断）；UTC YYYY-MM-DDTHH:MM:SSZ")

    # ---------------------------------------------------------------- domain-scaffold (V7-85)
    dscp = sub.add_parser(
        "domain-scaffold",
        help="V7-85 域包脚手架（nf-domain-scaffold/1，纯 Python）：版本化模板 registry（nf-scaffold-template/1：name/version SemVer/description/parameters/files/managed_paths/template_digest）→ templates/show-template/diff-template 只读列多版本、digest 与差异 → new NAME --template NAME[@X.Y.Z] --out DIR 生成域包骨架（nf-domain-package/1：manifest + schema/domain.schema.json + examples/sample.json + tests/test_contract.py + README.md，pin template name/version/digest，固定变量与摘要可复现；已有 out 拒绝零写）→ validate DIR 生成即 current（canonical+LF/closed/package_digest/files_manifest/schema/样例/模板 pin 与源重渲染）；模板源被改→stale；篡改 manifest/schema/sample/contracts/files/pin/摘要→invalid fail-closed → test DIR 实际运行生成的契约测试（pass/fail）→ upgrade DIR --to-template X.Y.Z [--dry-run|--confirm] 预览 managed changed/added/removed 零写；--confirm 只更新 managed 文件并重 pin，保留自定义 authored 文件，冲突则 NF-DSC-005 零写 → dev-link DIR 在 <root>/dev-links.json（nf-dev-links/1）本地登记 name/path/package_digest，不改 PATH/PYTHONPATH/site-packages/全局环境 → links 列链接并校验 target（移走/篡改/摘要变→stale+reason+hint）→ unlink NAME 只删本地链接不动包文件与其他链接 → verify 全量核验注册表与链接目标。错误码 NF-DSC-001..007。未接 Rust op/capability-registry/MCP/Studio/TUI",
        description="V7-85 域包脚手架 nf-domain-scaffold/1：版本化模板、生成含样例与契约测试的域包骨架、生成即校验/测试、模板升级 dry-run/confirm、本地 dev-link/unlink/links/verify；不改全局环境",
    )
    _add_json_flag(dscp)
    dscp.add_argument("--root", default=argparse.SUPPRESS, help="本地 dev-link 注册表根目录（dev-links.json 所在；缺省当前目录；不改全局环境）")
    dscp.add_argument("--templates", default=argparse.SUPPRESS, metavar="DIR", help="脚手架模板目录（<name>/<version>/template.json + files/；缺省内置 app/fixtures/domain_scaffold/templates）")
    dscsub = dscp.add_subparsers(dest="domain_scaffold_cmd", required=True, parser_class=NfParser)

    def _dsc_leaf(name, help_text, func):
        cp = leaf(dscsub, name, help_text, func)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        cp.add_argument("--templates", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    _dsc_leaf("templates", "只读零写：templates → nf-domain-scaffold-templates/1 {schema,templates_dir,templates[{name,description,latest_version,version_count,versions[{version,digest,description,change_summary,file_count,managed_paths,latest}]}],count,version_count,names,list_digest,result_digest}；多 SemVer 版本 distinct digest；模板源被改（template_digest 不符）→NF-DSC-007；模板目录缺失→NF-DSC-002", domain_scaffold_cmd.cmd_templates)

    p = _dsc_leaf("show-template", "只读：show-template TEMPLATE[@VERSION]（缺省 latest）→ nf-domain-scaffold-show-template/1 {schema,state:current,template{name,version,description,change_summary,parameters,managed_paths,files[{path,role,sha256,bytes}],template_digest},available_versions,latest_version,result_digest}；未找到→NF-DSC-002；模板被篡改→NF-DSC-007", domain_scaffold_cmd.cmd_show_template)
    p.add_argument("template", metavar="NAME[@VERSION]", help="模板名，可选 @SemVer 版本（缺省取最新版本）")

    p = _dsc_leaf("diff-template", "只读：diff-template NAME VERSION_A VERSION_B → nf-domain-scaffold-diff/1 {schema,template,from{version,digest},to{version,digest},changes{changed[{path,role,old_sha256,new_sha256,old_bytes,new_bytes}],added[...],removed[...],unchanged[]},counts,identical,diff_digest,result_digest}；两个模板版本 distinct digest + 逐文件 diff；模板被篡改→NF-DSC-007", domain_scaffold_cmd.cmd_diff_template)
    p.add_argument("name", metavar="NAME", help="模板名")
    p.add_argument("version_a", metavar="VERSION_A", help="源版本 SemVer")
    p.add_argument("version_b", metavar="VERSION_B", help="目标版本 SemVer")

    p = _dsc_leaf("new", "写：new NAME [--template NAME[@X.Y.Z]] --out DIR → 先在内存校验名字/模板（缺省 nf-domain-basic@latest）并渲染全部文件，再一次性写出 DIR（manifest.json + schema/domain.schema.json + examples/sample.json + tests/test_contract.py + README.md）；pin template name/version/digest；固定变量 name/id/title/version 与摘要可复现（无时间戳）；out 已存在→NF-DSC-005 零写；名字非法/版本非 SemVer→NF-DSC-001 零写；模板缺失→NF-DSC-002 零写 → nf-domain-scaffold-new/1 {schema,action,name,id,title,version,out,template_ref,files,managed_paths,manifest_path,package_digest,validation{state:current,valid:true,current:true},result_digest}", domain_scaffold_cmd.cmd_new)
    p.add_argument("name", metavar="NAME", help="域包名（^[a-z][a-z0-9][a-z0-9-]{1,38}$）")
    p.add_argument("--template", default="nf-domain-basic", metavar="NAME[@X.Y.Z]", help="脚手架模板（缺省 nf-domain-basic@latest）")
    p.add_argument("--out", required=True, metavar="DIR", help="输出目录（必须不存在；拒绝覆盖，坏输入零写）")

    p = _dsc_leaf("validate", "只读零写：validate DIR → nf-domain-scaffold-validate/1 {schema,package_dir,state:current|stale|invalid,valid,current,package{name,id,title,version,package_digest,template_ref},template{name,version,digest,present,recorded_digest,actual_digest,checked},issues[{kind:invalid|stale,code,message,path?}],issue_count,checks{manifest,files_checked,files_ok,schema,examples_checked,examples_ok,contract_tests},result_digest}；重验 canonical JSON+LF/closed manifest/package_digest/files_manifest 字节/schema 子集/样例对 schema/模板 pin 与模板源真实 digest 及重渲染一致性；篡改 manifest/schema/sample/contracts/受管文件/pin/摘要→NF-DSC-003（模板源本身非法→NF-DSC-007）；模板源被改/缺模板→stale NF-DSC-004；生成后即 current exit0；缺失目录→NF-DSC-002", domain_scaffold_cmd.cmd_validate)
    p.add_argument("package_dir", metavar="DIR", help="域包目录（含 manifest.json）")

    p = _dsc_leaf("test", "只读（运行契约测试）：test DIR → 先 validate current（否则 003/004/007），再以当前 Python 解释器 -I 实际运行 manifest.contract_tests[]（如 tests/test_contract.py），解析其 JSON 输出并核对 ok=true/checks → nf-domain-scaffold-test/1 {schema,package_dir,package,state:passed|failed,passed,passed_count,failed_count,tests[{path,ok,returncode,checks?,contract_digest?,error?}],result_digest}；失败→NF-DSC-006（error.result=报告）", domain_scaffold_cmd.cmd_test)
    p.add_argument("package_dir", metavar="DIR", help="域包目录")

    p = _dsc_leaf("upgrade", "写（预览零写/确认才写）：upgrade DIR --to-template X.Y.Z [--dry-run|--confirm] → 先 validate current；目标模板必须是同模板名的 SemVer 版本且源完整；按当前包 name/title/version 重渲染目标模板 → nf-domain-scaffold-upgrade/1 {schema,mode:dry-run|confirm,dry_run,confirmed,package_dir,from{name,version,digest},to{...},already_current,changes{changed[{path,role,old_sha256,new_sha256,old_bytes,new_bytes}],added,removed,unchanged},counts,conflicts[{code:locally_modified_managed|authored_path_collision,path,message}],authored_preserved[],would_write[],would_remove[],plan_digest,applied,changed,written[],removed[],state_before,state_after,validation?,result_digest}；缺省/dry-run 零写只列 managed 变化；--confirm 重验后只写 changed+added 与 manifest（重 pin template_ref/digest）并删 removed，保留全部自定义 authored 文件，若有冲突→NF-DSC-005 零写；应用后 state_after=current", domain_scaffold_cmd.cmd_upgrade)
    p.add_argument("package_dir", metavar="DIR", help="域包目录")
    p.add_argument("--to-template", dest="to_template", required=True, metavar="X.Y.Z", help="目标模板版本 SemVer（或 NAME@X.Y.Z，仅允许同模板名）")
    p.add_argument("--dry-run", dest="dry_run", action="store_true", help="只预览变化（缺省行为），零写")
    p.add_argument("--confirm", dest="confirm", action="store_true", help="真正应用 managed 文件升级与重 pin（冲突时零写）")

    p = _dsc_leaf("dev-link", "写本地：dev-link DIR [--root ROOT] → 先 validate DIR current，再把域包登记到 <root>/dev-links.json（nf-dev-links/1：links[{name,path,package_id,package_version,package_digest}],registry_digest；canonical JSON+LF），name=manifest.name，DIR 在 root 内时存相对 POSIX 路径，否则存绝对路径；同 name 同 path 同 digest 幂等 already=true，同 name 异目标→NF-DSC-005 零写；全程不写 PATH/PYTHONPATH/site-packages/任何全局环境 → nf-domain-scaffold-dev-link/1 {schema,action,root,registry_path,link,target,already,written,link_count,registry_digest,global_env_modified:false,result_digest}", domain_scaffold_cmd.cmd_dev_link)
    p.add_argument("package_dir", metavar="DIR", help="要登记的本地域包目录")

    p = _dsc_leaf("unlink", "写本地：unlink NAME [--root ROOT] → 只从 <root>/dev-links.json 删除该链接项并重算 registry_digest；不删除/不改动任何域包文件，不动其他 links；name 未登记→NF-DSC-002（零写）；注册表缺失→NF-DSC-002 → nf-domain-scaffold-unlink/1 {schema,action,root,registry_path,name,removed,remaining,registry_digest,package_files_touched:false,result_digest}", domain_scaffold_cmd.cmd_unlink)
    p.add_argument("name", metavar="NAME", help="要移除的本地链接名（即域包 manifest.name）")

    p = _dsc_leaf("links", "只读零写：links [--root ROOT] → 读取并校验 dev-links.json（registry_digest/closed），对每条链接重验目标：目标缺失→state=stale reason=target_missing+hint；目标被篡改/过期→stale reason=target_invalid|target_stale+issue_codes+hint；域包摘要/版本变→stale reason=package_changed+hint；路径换成另一个包→stale reason=target_replaced+hint；current 才 state=current → nf-domain-scaffold-links/1 {schema,root,registry_path,registry_present,registry_digest,links[{name,path,target,package_id,package_version,package_digest,state,reason,hint,target_state,actual_package_digest,issue_codes?}],count,current_count,stale_count,list_digest,result_digest}；注册表被篡改→NF-DSC-003；links 本身 exit0 并如实列出 stale+hint（verify 才非零）", domain_scaffold_cmd.cmd_links)

    _dsc_leaf("verify", "只读零写 fail-closed：verify [--root ROOT] → 全量核验 dev-links.json 与全部链接目标；空 root/无注册表→state=current counts 0 不建文件；任一链接 stale（target_missing/target_invalid/target_stale/package_changed/target_replaced）→state=stale 并 NF-DSC-004（error.result=完整报告）；注册表非 canonical/closed/digest 不符→state=invalid 并 NF-DSC-003（error.result=报告）；current exit0 → nf-domain-scaffold-verify/1 {schema,root,registry_path,registry_present,registry_digest,state:current|stale|invalid,valid,current,verified,links[],counts{links,current,stale,invalid},issues[{kind,code,message,target?}],issue_count,state_digest,result_digest}；不修复不写", domain_scaffold_cmd.cmd_verify)


    # ---------------------------------------------------------------- plugin-debug (V7-86)
    pdbgp = sub.add_parser(
        "plugin-debug",
        help="V7-86 插件调试台（nf-plugin-debug-trace/1，纯 Python）：record/capture 记录插件 capability 调用 trace（plugin id/version、events[{id,seq,capability,status ok|error,input,output|error,duration_ms,at,input_digest}]、created_at/created_by/trace_digest，落盘 <root>/plugin-debug/traces/<id>.json + index.json，全部默认脱敏、明文不落盘）→ show/timeline 逐 seq 看能力/脱敏入参/错误/耗时 → export [--format json|jsonl] --out 导出脱敏日志带 marker/count/export_digest 可 verify --export → replay EVENT 仅重放已注册只读纯函数 handler（capabilities 可见），在隔离 scratch 以同一入参执行并记录 replay_digest/duration/record_digest；产品数据摘要 before/after 相同（排除 plugin-debug）；写能力/未知 capability/含脱敏占位入参明确拒绝 → sessions/verify 全量核验 trace/index/export/replay 篡改与 stale。错误码 NF-PDBG-001..007。未接 Rust op / MCP / Studio",
        description="V7-86 插件调试台 nf-plugin-debug-trace/1：能力调用 trace 记录/时间线/默认递归脱敏/导出/只读隔离重放/篡改与 stale 校验；不提供 --reveal",
    )
    _add_json_flag(pdbgp)
    pdbgp.add_argument("--root", default=argparse.SUPPRESS, metavar="DIR", help="产品 root（debug 日志落 <root>/plugin-debug/；缺省当前目录；replay 排除该目录核对产品摘要）")
    pdbsub = pdbgp.add_subparsers(dest="plugin_debug_cmd", required=True, parser_class=NfParser)

    def _pdbg_leaf(name, help_text, func, aliases=()):
        cp = leaf(pdbsub, name, help_text, func, aliases=aliases)
        cp.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        return cp

    p = _pdbg_leaf("record", "写：record --plugin ID --plugin-version SEMVER --capability NAME [--status ok|error] [--input JSON|@FILE|-] [--output JSON|@FILE|-] [--error TEXT] [--duration-ms N] [--session ID] [--event-id ID] [--at UTC] [--created-at UTC] [--by NAME] → 新会话或向已有 current 会话 append 一个事件；input/output/error 先递归脱敏（敏感键 → ***、内嵌 Bearer/JWT/api_key=/sk-…/URL 凭据遮蔽）再落盘，input_digest 为脱敏 input 的 sha256；同会话可继续 record 多事件；--payload FILE 等价 capture 整会话草稿 → nf-plugin-debug-record/1 {schema,action:record|append|capture,root,session_id,trace_path,trace_digest,event_count,ok_count,error_count,event,written,redacted,redaction,result_digest}；坏 id/JSON/status/duration→NF-PDBG-001 零写；已有会话冲突→NF-PDBG-007；append 到被篡改/trace 缺失→NF-PDBG-003/004", plugin_debug_cmd.cmd_record)
    p.add_argument("--payload", default=None, metavar="FILE", help="整会话 capture 草稿 JSON（{id?,plugin{id,version},created_at?,created_by?,events:[...]}；明文输入会被脱敏后落盘）")
    p.add_argument("--session", default=None, metavar="ID", help="会话 id pdbg_...（新会话省略则自动生成；已有 current 会话则 append）")
    p.add_argument("--plugin", default=None, metavar="ID", help="插件 id（新会话必填；append 时若给必须一致）")
    p.add_argument("--plugin-version", dest="plugin_version", default=None, metavar="SEMVER", help="插件版本 SemVer（新会话必填）")
    p.add_argument("--capability", default=None, metavar="NAME", help="被调用 capability（如 text.stats、data-source.read）")
    p.add_argument("--status", default="ok", choices=("ok", "error"), help="事件状态 ok|error（缺省 ok）")
    p.add_argument("--input", default=None, metavar="JSON|@FILE|-", help="入参 JSON 对象（内联 / @文件 / - stdin）；脱敏后保存")
    p.add_argument("--output", default=None, metavar="JSON|@FILE|-", help="status=ok 的输出 JSON（必填；脱敏后保存）")
    p.add_argument("--error", default=None, metavar="TEXT", help="status=error 的错误文本（必填；内嵌敏感模式脱敏）")
    p.add_argument("--duration-ms", dest="duration_ms", type=int, default=0, metavar="N", help="耗时毫秒整数（0..86400000）")
    p.add_argument("--at", default=None, metavar="UTC", help="事件时间 UTC YYYY-MM-DDTHH:MM:SSZ（缺省当前）")
    p.add_argument("--created-at", dest="created_at", default=None, metavar="UTC", help="新会话 created_at（缺省=事件 at）")
    p.add_argument("--by", default=None, metavar="NAME", help="created_by（缺省 cli）")
    p.add_argument("--event-id", dest="event_id", default=None, metavar="ID", help="事件 id evt_...（缺省 evt_<seq 4 位>）")

    p = _pdbg_leaf("capture", "写：capture FILE [--session ID] — 从整会话草稿 {id?,plugin{id,version},created_at?,created_by?,events:[{id?,seq?,capability,status,input?,output?,error?,duration_ms,at?}]} 脱敏后写入新会话（不覆盖已有 trace；events 严格 seq 1..N；ok 必须有 output/不得有 error，error 反之）→ nf-plugin-debug-record/1（action=capture）；payload 含未知字段/坏 JSON→NF-PDBG-001 零写；会话已存在→NF-PDBG-007", plugin_debug_cmd.cmd_capture)
    p.add_argument("payload", metavar="FILE", help="capture 草稿 JSON 文件（可含明文敏感测试值，落盘前脱敏）")
    p.add_argument("--session", dest="session_opt", default=None, metavar="ID", help="覆盖 payload 的会话 id")

    p = _pdbg_leaf("timeline", "只读：timeline SESSION（或 --session ID）→ nf-plugin-debug-timeline/1 {schema,trace_id,plugin,created_at,created_by,trace_digest,redacted:true,redaction,count,ok_count,error_count,total_duration_ms,entries[按 seq 的脱敏事件: id,seq,capability,status,input,input_digest,output|error,duration_ms,at?],state:current,root,session_path,result_digest}；逐 seq 可见能力/脱敏入参/错误/耗时；trace/index 被篡改→NF-PDBG-003；stale/未登记→NF-PDBG-004；未找到→NF-PDBG-002", plugin_debug_cmd.cmd_timeline)
    p.add_argument("session", nargs="?", default=None, metavar="SESSION", help="会话 id pdbg_...")
    p.add_argument("--session", dest="session_opt", default=None, metavar="ID", help=argparse.SUPPRESS)

    p = _pdbg_leaf("show", "只读：show SESSION → nf-plugin-debug-view/1 脱敏视图 {schema,trace_id,plugin,created_at,created_by,trace_digest,redacted:true,redaction,count,ok_count,error_count,total_duration_ms,events[脱敏事件: id,seq,capability,status,input,input_digest,output|error,duration_ms,at?],state:current,root,session_path,view_digest,result_digest}；默认脱敏（敏感键递归 ***、字符串内敏感模式遮蔽；明文不落盘；无 --reveal）；篡改→NF-PDBG-003；stale→NF-PDBG-004；未找到→NF-PDBG-002", plugin_debug_cmd.cmd_show)
    p.add_argument("session", metavar="SESSION", help="会话 id pdbg_...")

    p = _pdbg_leaf("export", "写（导出日志，脱敏）：export SESSION [--out FILE] [--format json|jsonl] [--jsonl] → 默认 <root>/plugin-debug/exports/<SESSION>.json|.jsonl；JSON 导出 nf-plugin-debug-export-log/1 {schema,marker:NF-PLUGIN-DEBUG-EXPORT/1,trace_id,plugin,created_at,created_by,trace_digest,count,ok_count,error_count,total_duration_ms,redacted:true,redaction,events[脱敏],export_digest}；JSONL 为 header 行 + 每事件 {record_type:event,event} 行 + footer 行（nf-plugin-debug-export-line/1）；export_digest=digest({trace_digest,count,events})；命令结果 nf-plugin-debug-export/1 {schema,format,out,bytes,marker,trace_id,trace_digest,count,ok_count,error_count,total_duration_ms,export_digest,redacted,redaction,events,result_digest}；导出文件只含已脱敏内容；verify --export FILE 独立校验 canonical/marker/count/event/export_digest", plugin_debug_cmd.cmd_export)
    p.add_argument("session", metavar="SESSION", help="会话 id pdbg_...")
    p.add_argument("--out", default=None, metavar="FILE", help="导出文件路径（缺省 plugin-debug/exports/<SESSION>.json[jsonl]；原子覆盖）")
    p.add_argument("--format", default=None, choices=("json", "jsonl"), help="导出格式（缺省 json）")
    p.add_argument("--jsonl", action="store_true", help="等价 --format jsonl")

    p = _pdbg_leaf("replay", "只读重放：replay EVENT | replay SESSION EVENT | replay EVENT --session ID | replay SESSION --event EVENT（也接受 SESSION:EVENT） [--by NAME] [--at UTC] → 仅已注册只读纯函数 capability（capabilities 可见: debug.echo/text.stats/json.canonicalize/collection.filter）在新建系统临时 scratch 目录 cwd 中以同一脱敏入参执行；返回 status/output|error、replay_digest、duration_ms、handler{name,read_only:true,handler_digest,version}、product_digest_before/after（排除 plugin-debug）、product_unchanged:true、record_digest；写 replay record 到 <root>/plugin-debug/replays/<pdr>.json → nf-plugin-debug-replay/1（记录字段 + root,record_path,written,result_digest）；写能力/未知 capability/入参含 *** 占位→NF-PDBG-005 明确拒绝零写；产品摘要变化→NF-PDBG-006 零写；error 事件若 capability 已注册只读也可重放（handler 确定性入参错误→status=error 并记录，或现逻辑成功→status=ok）", plugin_debug_cmd.cmd_replay)
    p.add_argument("target", metavar="EVENT|SESSION", help="事件 id evt_...（单参数自动在 current 会话中查找唯一匹配）或会话 id（配 EVENT 位置参数/--event）")
    p.add_argument("event", nargs="?", default=None, metavar="EVENT", help="事件 id（两个位置参数形式 replay SESSION EVENT）")
    p.add_argument("--session", dest="session_opt", default=None, metavar="ID", help="显式会话 id（replay EVENT --session ID 或 replay SESSION --event EVENT）")
    p.add_argument("--event", dest="event_opt", default=None, metavar="EVENT", help="显式事件 id（replay SESSION --event EVENT）")
    p.add_argument("--by", default=None, metavar="NAME", help="重放操作者（缺省 cli）")
    p.add_argument("--at", default=None, metavar="UTC", help="重放时间 UTC YYYY-MM-DDTHH:MM:SSZ（缺省当前；不参与 replay_digest）")

    _pdbg_leaf("sessions", "只读：sessions [--root ROOT] → nf-plugin-debug-sessions/1 {schema,root,index_path,index_present,index_digest,sessions[{id,state:current|stale|invalid,reason,trace_digest,event_count,ok_count,error_count,plugin,created_at,created_by,path}],count,current_count,stale_count,invalid_count,list_digest,result_digest}；逐会话核对 trace canonical/schema/digest/seq/input_digest 与 index.json 登记；trace 被改→invalid；index 缺失/未登记/重签后摘要不符/trace 缺失→stale；index.json 自身损坏→NF-PDBG-003；空 root count=0 不建文件", plugin_debug_cmd.cmd_sessions)

    p = _pdbg_leaf("verify", "只读 fail-closed：verify [SESSION] [--all] [--replays] [--replay ID] [--export FILE] → 无参数/--all 全量核验 trace+index、replays、exports；SESSION 只核验该会话；--replays 全部 replay record；--replay ID 单条；--export FILE 独立校验导出文件（无需 root）。检出 trace/index 非 canonical/closed/摘要/seq/input_digest 篡改、index 与 trace 不符 stale、trace 缺失、export marker/count/digest/事件篡改、replay record_digest/replay_digest/handler/trace 引用篡改 → nf-plugin-debug-verify/1 {schema,root,scope{kind,target},state:current|stale|invalid,valid,current,verified,counts{sessions,current_sessions,stale_sessions,invalid_sessions,replays,current_replays,stale_replays,invalid_replays,exports,current_exports,stale_exports,invalid_exports},sessions[],replays[],exports[],issues[{kind,code,message,target}],issue_count,state_digest,result_digest}；invalid→NF-PDBG-003（error.result=报告）；stale→NF-PDBG-004（error.result=报告）；current exit0；空 root current counts 0；不修复不写", plugin_debug_cmd.cmd_verify)
    p.add_argument("session", nargs="?", default=None, metavar="SESSION", help="可选：只核验该会话 id")
    p.add_argument("--all", action="store_true", help="全量核验（缺省行为）")
    p.add_argument("--replays", action="store_true", help="只核验全部 replay records")
    p.add_argument("--replay", default=None, metavar="ID", help="只核验一条 replay record pdr_...")
    p.add_argument("--export", default=None, metavar="FILE", help="只校验一个导出的 JSON/JSONL 文件")

    _pdbg_leaf("capabilities", "只读：capabilities → nf-plugin-debug-capabilities/1 {schema,capabilities[{capability,read_only:true,version,description,handler_digest}],count,list_digest,result_digest}；列出已注册的确定性只读纯函数 replay handlers（debug.echo/text.stats/json.canonicalize/collection.filter）；写能力/未知 capability 不在列且 replay 拒绝", plugin_debug_cmd.cmd_capabilities)

    # ---------------------------------------------------------------- integrity (Ed25519/WORM/multi-file txn)
    igp = sub.add_parser("integrity", help="真实签名/WORM 账本/多文件事务/跨进程锁：转发到独立入口 nf_app.integrity_cli（Ed25519 keygen|sign|verify、ledger-init|append|verify、checkpoint-create|verify、anchor-append|verify|pin、txn-apply|recover|list）；独立入口 python -m nf_app.integrity_cli 保持可用", description="nf integrity ... → integrity_cli（真实 Ed25519 签名、WORM 哈希链、签名 checkpoint/外部锚点 pin、多文件事务 journal/recover/list）；参数原样透传，--json 可放 nf 全局或子命令后")
    _add_json_flag(igp)
    igp.add_argument("rest", nargs=argparse.REMAINDER, metavar="INTEGRITY_ARGS", help="透传给 integrity_cli 的参数，例：keygen --private priv.bin --public pub.json；sign --input FILE --key priv.bin；verify --input FILE --signature FILE.sig --public pub.json；ledger-init --ledger L.json；txn-list --journal-root DIR")
    igp.set_defaults(func=integrity_cmd.cmd_integrity)

    return parser


def _print_json(obj) -> None:
    try:
        text = canonical_text(obj)
    except Exception:
        # V6-21：对象类型/实例带 number 字段时，信封里允许浮点；非浮点输出与 canonical 逐字节一致。
        text = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def _emit_error(exc: AppError, json_mode: bool) -> int:
    if json_mode:
        _print_json(exc.to_envelope())
    else:
        sys.stderr.write(f"错误 {exc.code}: {exc.message}\n")
        if exc.fix:
            sys.stderr.write(f"修复: {exc.fix}\n")
        if exc.path:
            sys.stderr.write(f"位置: {exc.path}\n")
        if getattr(exc, "address", None):
            sys.stderr.write(f"地址: {exc.address}\n")
        if exc.result is not None:
            sys.stdout.write(json_pretty(exc.result) + "\n")
    return int(exc.exit or 0)


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    try:
        args = parser.parse_args(raw_argv)
    except AppError as exc:
        return _emit_error(exc, "--json" in raw_argv)
    try:
        outcome = args.func(args)
    except AppError as exc:
        if getattr(exc, "address", None) is None:
            oid = getattr(args, "order_id", None)
            if isinstance(oid, str) and oid:
                exc.address = f"nf://order/{oid}"
        return _emit_error(exc, bool(args.json))
    envelope = ok_envelope(outcome.result, int(outcome.exit or 0))
    if args.json:
        _print_json(envelope)
    elif outcome.human:
        sys.stdout.write(outcome.human + "\n")
    return int(outcome.exit or 0)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
