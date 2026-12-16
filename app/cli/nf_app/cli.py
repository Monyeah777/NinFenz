"""nf_app 命令行入口：按用户流组织子命令；全部支持 --json（单行 JSON 信封）。

用法（仓库根，app/cli 在 PYTHONPATH）：
    set PYTHONPATH=app/cli   # Windows
    export PYTHONPATH=app/cli
    python -m nf_app --help
"""

from __future__ import annotations

import argparse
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
    cap_cmd,
    agent_cmd,
    address_cmd,
    ccos_cmd,
    param_cmd,
    recipe_card_cmd,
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

    def leaf(parent, name: str, help_text: str, func):
        sp = parent.add_parser(name, help=help_text, description=help_text)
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
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("revise", "released→draft：revision+1（旧 revision 留在旧文件，后续 S3 接快照）", order_cmd.cmd_revise)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("close", "released→closed：必须给 --reason", order_cmd.cmd_close)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--reason", required=True, help="关闭理由（显式记录）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("archive", "closed→archived（或 draft→archived）；不删除内容", order_cmd.cmd_archive)
    p.add_argument("order_id", metavar="po_id")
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
    p.add_argument("--spec", help="(V6-03) nf-md-spec/1 JSON：带它则构建时生成 markdown + provenance")
    p.add_argument("--inputs", help="(V6-03) {slot: text} JSON（配合 --spec）")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("resume", "按最新 run 引用继续 nf-run/1（含 gate 确认）", order_cmd.cmd_resume)
    p.add_argument("order_id", metavar="po_id")
    p.add_argument("--confirm-gate", action="store_true", help="人工确认 gate（显式 true，端壳不得自动置）")
    p.add_argument("--recompute", action="store_true", help="计划变更时确认重算 stale 步")
    p.add_argument("--if-match-revision", type=int, dest="expected_revision")
    p.add_argument("--at", help="ISO8601 时间（确定性测试用；缺省当前 UTC）")
    p.add_argument("--actor", default="user")

    p = _order_leaf("recover-runs", "扫 runs/<id>/*/run.json，将已落盘未入单的 run 对账回当前 released revision", order_cmd.cmd_recover_runs)
    p.add_argument("order_id", metavar="po_id")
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

    # ---------------------------------------------------------------- selftest
    leaf(sub, "selftest", "核心 op 冒烟（输出 nf-app-selftest/1；exit 0/1）", selftest_cmd.cmd_selftest)

    return parser


def _print_json(obj) -> None:
    sys.stdout.write(canonical_text(obj) + "\n")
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
