"""Agent 工具与权限策略（Daily 30 / Pro 全量）。

真源：v2 §3 工具目录。Daily 30 = 目录 32 行减去 `run_op`/`set_permission`（只给 Pro 逃生口）。
策略是数据 + 纯函数：不执行工具，只判定 allow/ask/deny。
风险：R0 读、R1 草稿写、R2 装配/导出、R3 破坏/批量/回滚、R4 网络/密钥。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from .paths import app_dir

ALLOW = "allow"
ASK = "ask"
DENY = "deny"


@dataclass(frozen=True)
class Tool:
    name: str
    ops: tuple[str, ...]
    effect: str
    risk: str
    scopes: tuple[str, ...]
    reversible: bool
    title: str
    default: str = ALLOW


def _t(
    name: str,
    ops: tuple[str, ...],
    effect: str,
    risk: str,
    scopes: tuple[str, ...],
    reversible: bool,
    title: str,
    default: str = ALLOW,
) -> Tool:
    return Tool(name, ops, effect, risk, scopes, reversible, title, default)


#: 旧工具名 → 新工具名（只保留参数语义完全一致的两个 AI 工具）。
ALIASES: dict[str, str] = {
    "outline_suggest": "suggest_outline",
    "text_suggest": "suggest_text",
}

DAILY_TOOLS: dict[str, Tool] = {
    # 读 7
    "list_drafts": _t("list_drafts", (), "read", "R0", ("draft",), True, "列出草稿"),
    "read_draft": _t("read_draft", (), "read", "R0", ("draft",), True, "读取草稿"),
    "search": _t("search", (), "read", "R0", ("library",), True, "搜索"),
    "read_asset": _t("read_asset", (), "read", "R0", ("library",), True, "读取素材"),
    "inspect_pack": _t("inspect_pack", ("pack-verify",), "read", "R0", ("pack",), True, "检查 Pack"),
    "validate": _t("validate", ("validate",), "read", "R0", ("draft",), True, "校验"),
    "diff": _t("diff", ("draft-diff",), "read", "R0", ("draft",), True, "对比版本"),
    # 草稿写 5
    "create_draft": _t("create_draft", ("draft-create",), "write", "R1", ("draft",), True, "新建草稿"),
    "apply_outline": _t("apply_outline", ("outline-apply",), "write", "R1", ("draft",), True, "应用大纲"),
    "edit_block": _t("edit_block", ("draft-block-op",), "write", "R1", ("draft",), True, "编辑块"),
    "apply_suggestion": _t("apply_suggestion", ("suggestion-apply",), "write", "R1", ("draft",), True, "应用建议"),
    "set_meta": _t("set_meta", (), "write", "R1", ("draft",), True, "设置元信息"),
    # 素材 2
    "import_asset": _t("import_asset", ("import",), "write", "R1", ("library",), True, "导入素材", ASK),
    "tag_asset": _t("tag_asset", (), "write", "R1", ("library",), True, "素材标签"),
    # 装配 5
    "compile_recipe": _t("compile_recipe", ("recipe-compile",), "write", "R2", ("draft", "pack"), True, "编译配方", ASK),
    "recall_modules": _t("recall_modules", ("module-recall",), "read", "R0", ("pack",), True, "召回模块"),
    "replace_step": _t("replace_step", ("plan-replace",), "write", "R1", ("draft",), True, "替换步骤"),
    "assemble": _t("assemble", ("assemble",), "write", "R2", ("draft", "export"), True, "装配", ASK),
    "resume_job": _t("resume_job", ("assemble-resume",), "write", "R2", ("draft",), True, "续跑", ASK),
    # 导出 2
    "export": _t("export", ("export",), "write", "R2", ("export",), True, "导出", ASK),
    "export_all": _t("export_all", ("export",), "write", "R3", ("export",), True, "导出全部", ASK),
    # 批量 3
    "plan_series": _t("plan_series", ("series-plan",), "write", "R2", ("draft",), True, "系列计划", ASK),
    "run_series": _t("run_series", (), "write", "R3", ("draft", "export"), True, "运行系列", ASK),
    "pause_job": _t("pause_job", (), "write", "R1", ("draft",), True, "暂停任务"),
    # AI 4
    "suggest_outline": _t("suggest_outline", (), "network", "R4", ("draft", "network"), True, "大纲建议", ASK),
    "suggest_text": _t("suggest_text", (), "network", "R4", ("draft", "network"), True, "文本建议", ASK),
    "translate": _t("translate", (), "network", "R4", ("draft", "network"), True, "翻译", ASK),
    "quality_check": _t("quality_check", ("quality-lite",), "read", "R2", ("draft",), True, "质量建议"),
    # 系统 2（默认拒绝/需显式授权）
    "delete_draft": _t("delete_draft", (), "write", "R3", ("draft",), False, "删除草稿", DENY),
    "restore_version": _t("restore_version", (), "write", "R3", ("draft",), True, "恢复版本", ASK),
}

#: 只给 Pro 的旧友好工具（Daily 不再暴露；参数语义保留，供已存 Pro 流程复用）。
PRO_EXTRA: dict[str, Tool] = {
    "draft_to_spec": _t("draft_to_spec", ("draft-to-spec",), "write", "R1", ("draft",), True, "生成结构"),
    "quick_assemble": _t("quick_assemble", ("quick-assemble",), "write", "R2", ("draft", "export"), True, "一键装配", ASK),
    "map_suggest": _t("map_suggest", ("map-suggest",), "read", "R0", ("library",), True, "映射建议"),
    "validate_recipe": _t("validate_recipe", ("recipe-validate",), "read", "R0", ("pack",), True, "校验配方"),
    "inspect_run": _t("inspect_run", ("assemble-inspect",), "read", "R0", ("draft",), True, "查看运行"),
    "rollback_run": _t("rollback_run", ("assemble-rollback",), "write", "R3", ("draft",), True, "回滚", ASK),
    "share_text": _t("share_text", (), "write", "R1", ("export",), True, "分享文本"),
}

AUDIT_PREFIXES = ("audit-", "evidence-", "claim-", "trust-root-", "contract-", "ccos-")


def _pro_tool(name: str, side_effect: str) -> Tool:
    if name.startswith(AUDIT_PREFIXES):
        risk = "R3"
    elif side_effect == "fs_write":
        risk = "R2"
    else:
        risk = "R0"
    return Tool(
        name,
        (name,),
        "write" if side_effect == "fs_write" else "read",
        risk,
        ("project", "pack", "export"),
        True,
        name,
        ASK if risk in ("R2", "R3") else ALLOW,
    )


def all_ops() -> dict[str, str]:
    raw = json.loads((app_dir() / "nf-tools.json").read_text(encoding="utf-8"))
    return {o["name"]: o.get("side_effect", "unknown") for o in raw.get("ops", [])}


def pro_tools() -> dict[str, Tool]:
    tools = dict(DAILY_TOOLS)
    tools.update(PRO_EXTRA)
    for alias, target in ALIASES.items():
        tools[alias] = DAILY_TOOLS[target]
    for name, side in all_ops().items():
        tools.setdefault(name, _pro_tool(name, side))
    return tools


def canonical(tool: str) -> str:
    return ALIASES.get(tool, tool)


def evaluate(
    tool: str,
    edition: str = "daily",
    scopes: tuple[str, ...] = (),
    approved: bool = False,
    profile: str = "co_pilot",
    approval: str | None = None,
) -> str:
    """v2 决策表：scope → suggest → deny → default → 审批 → 风险。

    `approved` 是「本步已批准」的旧入口（等价 once）；`approval` 是 once/session/always/deny。
    两者都只是放宽 ASK，不能开启 default=deny 的工具。
    """
    name = canonical(tool)
    table = pro_tools() if edition == "pro" else DAILY_TOOLS
    spec = table.get(name)
    if spec is None:
        return DENY
    if edition != "pro" and name not in DAILY_TOOLS:
        return DENY
    in_scope = set(spec.scopes).issubset(set(scopes))
    if not in_scope:
        return DENY if spec.effect == "read" else ASK
    if profile == "suggest" and spec.effect != "read":
        return DENY
    if approval == "deny":
        return DENY
    if spec.default == DENY:
        return DENY
    if spec.effect == "read":
        return ALLOW
    if approval in ("once", "session", "always") or approved:
        return ALLOW if spec.reversible else ASK
    if spec.default == ASK:
        if profile == "autopilot" and spec.risk == "R2" and spec.reversible:
            return ALLOW
        return ASK
    return ALLOW if spec.reversible else ASK
