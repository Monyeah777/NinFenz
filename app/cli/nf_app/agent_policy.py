"""Agent 工具与权限策略（Daily 30 / Pro 全量）。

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


def _t(name: str, ops: tuple[str, ...], effect: str, risk: str, scopes: tuple[str, ...], reversible: bool, title: str) -> Tool:
    return Tool(name, ops, effect, risk, scopes, reversible, title)


DAILY_TOOLS: dict[str, Tool] = {
    "read_draft": _t("read_draft", (), "read", "R0", ("draft",), True, "读取草稿"),
    "list_drafts": _t("list_drafts", (), "read", "R0", ("draft",), True, "列出草稿"),
    "search": _t("search", (), "read", "R0", ("library",), True, "搜索"),
    "read_asset": _t("read_asset", (), "read", "R0", ("library",), True, "读取素材"),
    "inspect_pack": _t("inspect_pack", ("pack-verify",), "read", "R0", ("pack",), True, "检查 Pack"),
    "validate": _t("validate", ("validate",), "read", "R0", ("draft",), True, "校验"),
    "diff": _t("diff", ("draft-diff",), "read", "R0", ("draft",), True, "对比版本"),
    "create_draft": _t("create_draft", ("draft-create",), "write", "R1", ("draft",), True, "新建草稿"),
    "edit_block": _t("edit_block", ("draft-block-op",), "write", "R1", ("draft",), True, "编辑块"),
    "apply_suggestion": _t("apply_suggestion", ("suggestion-apply",), "write", "R1", ("draft",), True, "应用建议"),
    "draft_to_spec": _t("draft_to_spec", ("draft-to-spec",), "write", "R1", ("draft",), True, "生成结构"),
    "quick_assemble": _t("quick_assemble", ("quick-assemble",), "write", "R2", ("draft", "export"), True, "一键装配"),
    "import_asset": _t("import_asset", ("import",), "write", "R1", ("library",), True, "导入素材"),
    "map_suggest": _t("map_suggest", ("map-suggest",), "read", "R0", ("library",), True, "映射建议"),
    "compile_recipe": _t("compile_recipe", ("recipe-compile",), "write", "R2", ("draft", "pack"), True, "编译配方"),
    "validate_recipe": _t("validate_recipe", ("recipe-validate",), "read", "R0", ("pack",), True, "校验配方"),
    "assemble": _t("assemble", ("assemble",), "write", "R2", ("draft", "export"), True, "装配"),
    "export": _t("export", ("export",), "write", "R2", ("export",), True, "导出"),
    "export_all": _t("export_all", ("export",), "write", "R3", ("export",), True, "导出全部"),
    "recall_modules": _t("recall_modules", ("module-recall",), "read", "R0", ("pack",), True, "召回模块"),
    "replace_step": _t("replace_step", ("plan-replace",), "write", "R1", ("draft",), True, "替换步骤"),
    "resume_job": _t("resume_job", ("assemble-resume",), "write", "R2", ("draft",), True, "续跑"),
    "inspect_run": _t("inspect_run", ("assemble-inspect",), "read", "R0", ("draft",), True, "查看运行"),
    "rollback_run": _t("rollback_run", ("assemble-rollback",), "write", "R3", ("draft",), True, "回滚"),
    "share_text": _t("share_text", (), "write", "R1", ("export",), True, "分享文本"),
    "tag_asset": _t("tag_asset", (), "write", "R1", ("library",), True, "素材标签"),
    "pause_job": _t("pause_job", (), "write", "R1", ("draft",), True, "暂停任务"),
    "quality_check": _t("quality_check", (), "read", "R1", ("draft",), True, "质量建议"),
    "outline_suggest": _t("outline_suggest", (), "network", "R4", ("draft", "network"), True, "大纲建议"),
    "text_suggest": _t("text_suggest", (), "network", "R4", ("draft", "network"), True, "文本建议"),
}

AUDIT_PREFIXES = ("audit-", "evidence-", "claim-", "trust-root-", "contract-", "ccos-")


def _pro_tool(name: str, side_effect: str) -> Tool:
    if name.startswith(AUDIT_PREFIXES):
        risk = "R3"
    elif side_effect == "fs_write":
        risk = "R2"
    else:
        risk = "R0"
    return Tool(name, (name,), "write" if side_effect == "fs_write" else "read", risk, ("project", "pack", "export"), True, name)


def all_ops() -> dict[str, str]:
    raw = json.loads((app_dir() / "nf-tools.json").read_text(encoding="utf-8"))
    return {o["name"]: o.get("side_effect", "unknown") for o in raw.get("ops", [])}


def pro_tools() -> dict[str, Tool]:
    tools = dict(DAILY_TOOLS)
    for name, side in all_ops().items():
        tools.setdefault(name, _pro_tool(name, side))
    return tools


def evaluate(tool: str, edition: str = "daily", scopes: tuple[str, ...] = (), approved: bool = False) -> str:
    table = pro_tools() if edition == "pro" else DAILY_TOOLS
    spec = table.get(tool)
    if spec is None:
        return DENY
    if edition != "pro" and tool not in DAILY_TOOLS:
        return DENY
    if not set(spec.scopes).issubset(set(scopes)):
        return ASK if spec.risk in ("R2",) else DENY
    if spec.risk in ("R0", "R1"):
        return ALLOW
    return ALLOW if approved else ASK
