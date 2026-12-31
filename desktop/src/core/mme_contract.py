"""MME 公开契约（`nf-mme-contract/1`）：定位/边界/接口的机读真源。

N51（计划 v5 §3.6）：MME 属于 CCOS 的认知层（与 meta-cockpit 并列），
必须有公开的定位/边界/接口文档与可复核的机读真源，否则「AI 主引擎」的叙事无法对外自证。

本模块只做**契约形状与诚实性**校验：status 限定、position 指向 CCOS/cognition、
接口带 readonly/executes 标记、gaps 逐条带 owner+next。
它不读本地原型文件、不冒充原型已公开提交、不宣称未跑过的数字。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

SCHEMA = "nf-mme-contract/1"
REPORT_SCHEMA = "nf-mme-contract-report/1"
REL = "protocol/mme_contract.json"
DOC_REL = "docs/ccos/mme-v0.md"
STATUSES = ("local-prototype", "public-preview", "stable")
GUIDE = "修复指引："
_REQUIRED = ("id", "title", "status", "position", "source", "interfaces", "gaps")


def load(root: str = ".") -> Dict[str, Any]:
    """读 MME 契约 → doc；缺件/非法/schema 不符 → ValueError（带修复指引）。"""
    path = Path(root) / REL
    if not path.is_file():
        raise ValueError("缺 MME 公开契约 %s（%s 恢复该契约文件）" % (REL, GUIDE))
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("%s 不是合法 JSON：%s（%s 修正语法）" % (REL, exc, GUIDE)) from exc
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise ValueError("%s schema 不匹配（%s 需要 %s）" % (REL, GUIDE, SCHEMA))
    return doc


def _interface_issues(ifaces: Any) -> List[str]:
    issues: List[str] = []
    if not isinstance(ifaces, list) or not ifaces:
        return ["MME 契约缺 interfaces（%s 至少登记 mme-plan 只读桥）" % GUIDE]
    for item in ifaces:
        if not isinstance(item, dict) or not item.get("id"):
            issues.append("MME 契约 interfaces 条目缺 id（%s 逐条补 id）" % GUIDE)
            continue
        for key in ("direction", "entry"):
            if not str(item.get(key) or "").strip():
                issues.append("MME 接口 %s 缺 %s（%s 形状必须可复核）"
                              % (item.get("id"), key, GUIDE))
        if item.get("id") == "mme-plan":
            for key in ("schema_in", "schema_out", "readonly", "executes",
                        "writes_episode"):
                if key not in item:
                    issues.append("MME 只读桥接口缺 %s（%s 不得省略只读语义）"
                                  % (key, GUIDE))
            if item.get("readonly") is not True or item.get("executes") is not False:
                issues.append("MME 只读桥必须 readonly=true 且 executes=false"
                              "（%s 不得把只读桥写成执行面）" % GUIDE)
    return issues


def _gap_issues(gaps: Any) -> List[str]:
    issues: List[str] = []
    if not isinstance(gaps, list) or not gaps:
        return ["MME 契约缺 gaps（%s 未闭环项必须逐条携带）" % GUIDE]
    for g in gaps:
        if not isinstance(g, dict) or not g.get("id"):
            issues.append("MME gaps 条目缺 id（%s 逐条补 id）" % GUIDE)
            continue
        if not str(g.get("owner") or "").strip() or not str(g.get("next") or "").strip():
            issues.append("MME gap %s 缺 owner/next（%s 缺口不得静默挂空）"
                          % (g.get("id"), GUIDE))
    return issues


def validate(doc: Dict[str, Any], root: str = ".") -> List[str]:
    """契约形状与诚实性 → issues（空 = 契约可复核）。"""
    issues: List[str] = []
    if not isinstance(doc, dict):
        return ["MME 契约必须是 JSON 对象（%s 检查顶层形状）" % GUIDE]
    for key in _REQUIRED:
        if key not in doc:
            issues.append("MME 契约缺字段 %s（%s 按 nf-mme-contract/1 补齐）" % (key, GUIDE))
    if doc.get("status") not in STATUSES:
        issues.append("MME 契约 status 非法：%r（%s 允许 %s）"
                      % (doc.get("status"), GUIDE, "/".join(STATUSES)))
    pos = doc.get("position") or {}
    if not isinstance(pos, dict) or pos.get("belongs_to") != "CCOS":
        issues.append("MME 契约 position.belongs_to 必须是 CCOS（%s MME 属于 CCOS，"
                      "不是独立产品）" % GUIDE)
    if not isinstance(pos, dict) or pos.get("layer") != "cognition":
        issues.append("MME 契约 position.layer 必须是 cognition（%s 认知层）" % GUIDE)
    issues += _interface_issues(doc.get("interfaces"))
    issues += _gap_issues(doc.get("gaps"))
    doc_path = Path(root) / DOC_REL
    if not doc_path.is_file():
        issues.append("缺 MME 公开文档 %s（%s 恢复文档）" % (DOC_REL, GUIDE))
    return issues


def check(root: str = ".") -> List[str]:
    """Load + validate → issues（契约读不出时把异常转成 issues，不另抛）。"""
    try:
        doc = load(root)
    except ValueError as exc:
        return [str(exc)]
    return validate(doc, root)


def build_report(root: str = ".") -> Dict[str, Any]:
    issues = check(root)
    status = ""
    gaps: List[str] = []
    try:
        doc = load(root)
        status = str(doc.get("status") or "")
        gaps = [str(g.get("id")) for g in (doc.get("gaps") or []) if isinstance(g, dict)]
    except ValueError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
        pass
    return {"schema": REPORT_SCHEMA, "ok": not issues, "status": status,
            "gaps": len(gaps), "findings": issues}
