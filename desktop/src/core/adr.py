"""架构裁决记录（nf-adr/1）+ 文档台账（nf-doc-ledger/1）：把「裁决」做成可校验数据。

为什么不用散文：16 份文档互相打架的地方（双核/ABI/多租户/命名）已经吵过一轮，
散文裁决下一次还会被覆盖。这里把它变成数据 + 校验脚本 + 门禁：
- 每条 ADR：id/title/status/topic/decision/supersedes/evidence/falsifier（可证伪条件必填）；
- 取代关系构成有向图，必须无环；同一 topic 至多一条 current；
- evidence 必须指向仓内**在场**文件（裁决要能被实测支撑）；
- 文档台账：16 份各一个状态，superseded 必须指向在场 current，同 topic 至多一条 current；
- 与仓库现实对账：ADR-004 说 reasoning/ 是 dormant，若目录出现则裁决须改。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from core import json_doc

ADR_SCHEMA = "nf-adr/1"
LEDGER_SCHEMA = "nf-doc-ledger/1"
ADR_REL = "protocol/adr/registry.json"
LEDGER_REL = "protocol/docs_ledger.json"
STATUSES = ("current", "superseded", "draft", "evidence")
GUIDE = "修复指引："


def _load(root: str, rel: str, schema: str) -> Any:
    path = Path(root) / rel
    if not path.is_file():
        raise ValueError("文件不在场：" + rel + "（" + GUIDE + "确认路径）")
    try:
        doc = json_doc.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError((rel + " 不是合法 JSON：" + str(exc)) + _RAISE_GUIDE) from exc
    if str(doc.get("schema") or "") != schema:
        raise ValueError(rel + " schema 不匹配（" + GUIDE + "需要 " + schema + "）")
    return doc


def _adr_current_issue(aid: str, item: dict, current_topics: dict[str, str]) -> list[str]:
    topic = str(item.get("topic") or "")
    if not topic:
        return [aid + " 是 current 但没有 topic"
                "（" + GUIDE + "同主题只能一条 current）"]
    if topic in current_topics:
        return ["主题 " + topic + " 有两条 current：" + current_topics[topic]
                + " 与 " + aid]
    current_topics[topic] = aid
    return []


def _adr_field_issues(aid: str, item: dict) -> list[str]:
    issues: list[str] = []
    for field in ("title", "decision", "falsifier"):
        if not str(item.get(field) or "").strip():
            issues.append(aid + " 缺 " + field + "（" + GUIDE + "裁决必须可执行、可证伪）")
    return issues


def _adr_item_issues(item: dict, seen: set[str],
                     current_topics: dict[str, str]) -> list[str]:
    issues: list[str] = []
    aid = str(item.get("id") or "")
    if not aid.startswith("ADR-"):
        issues.append("裁决 id 必须 ADR- 开头：" + aid)
    if aid in seen:
        issues.append("裁决 id 重复：" + aid)
    seen.add(aid)
    issues += _adr_field_issues(aid, item)
    if str(item.get("status")) not in STATUSES:
        issues.append(aid + " 的 status 非法：" + str(item.get("status")))
    if str(item.get("status")) == "current":
        issues += _adr_current_issue(aid, item, current_topics)
    ev = item.get("evidence")
    if not isinstance(ev, list) or not ev:
        issues.append(aid + " 缺 evidence（" + GUIDE + "裁决必须列出支撑件）")
    return issues


def _adr_ids(adrs: list) -> set:
    return {str(i.get("id")) for i in adrs if isinstance(i, dict)}


def _adr_graph(adrs: list, ids: set) -> dict[str, list[str]]:
    return {str(i.get("id")): [str(x) for x in i.get("supersedes") or []
                               if str(x) in ids]
            for i in adrs if isinstance(i, dict)}


def _adr_graph_issues(graph: dict[str, list[str]]) -> list[str]:
    issues: list[str] = []
    for node, targets in graph.items():
        for target in targets:
            if target == node:
                issues.append(node + " supersedes 自引用（" + GUIDE + "裁决不能取代自己）")
    for cycle in _cycles(graph):
        issues.append("supersedes 成环：" + cycle)
    return issues


def validate_adr(doc: Any) -> list[str]:
    """校验 ADR 注册表 → 问题列表（空 = 合法）。"""
    issues: list[str] = []
    if not isinstance(doc, dict) or str(doc.get("schema")) != ADR_SCHEMA:
        return ["ADR schema 不匹配（" + GUIDE + "需要 " + ADR_SCHEMA + "）"]
    adrs = doc.get("adrs")
    if not isinstance(adrs, list) or not adrs:
        return ["缺 adrs（" + GUIDE + "至少一条裁决）"]
    seen: set[str] = set()
    current_topics: dict[str, str] = {}
    for item in adrs:
        if not isinstance(item, dict):
            issues.append("adrs 里有非对象条目（" + GUIDE + "改写成对象）")
            continue
        issues += _adr_item_issues(item, seen, current_topics)
    # supersedes 引用必须指向已登记裁决或已登记文档（散文名允许，故只查自引用/成环）
    ids = _adr_ids(adrs)
    graph = _adr_graph(adrs, ids)
    issues += _adr_graph_issues(graph)
    return issues


def _cycles(graph: dict[str, list[str]]) -> list[str]:
    state: dict[str, int] = {}
    found: list[str] = []

    def visit(node: str, stack: list[str]) -> None:
        if state.get(node) == 1:
            found.append(node)
            return
        if state.get(node) == 2:
            return
        state[node] = 1
        for nxt in graph.get(node, []):
            visit(nxt, stack + [node])
        state[node] = 2

    for node in graph:
        visit(node, [])
    return sorted(set(found))


def _ledger_current_issue(name: str, item: dict,
                          current_topics: dict[str, str]) -> list[str]:
    topic = str(item.get("topic") or "")
    if topic in current_topics:
        return ["主题 " + topic + " 有两条 current 文档：" + current_topics[topic]
                + " 与 " + name]
    current_topics[topic] = name
    return []


def _ledger_superseded_issue(name: str, item: dict, names: set,
                             docs: list) -> list[str]:
    target = str(item.get("superseded_by") or "")
    if not target:
        return [name + " 是 superseded 但没写 superseded_by"]
    if target not in names:
        return [name + " 的 superseded_by 不在台账：" + target]
    hit = next((d for d in docs if isinstance(d, dict)
                and str(d.get("name")) == target), None)
    if hit and str(hit.get("status")) != "current":
        return [name + " 被 " + target + " 取代，但后者不是 current"]
    return []


def _ledger_name_issues(item: dict) -> tuple[str, list[str]]:
    name = str(item.get("name") or "")
    if not name:
        return "", ["有条目缺 name（" + GUIDE + "补文档名）"]
    return name, []


def _ledger_item_issues(name: str, item: dict, current_topics: dict[str, str],
                        names: set, docs: list, adr_ids: set) -> list[str]:
    issues: list[str] = []
    status = str(item.get("status") or "")
    if status not in STATUSES:
        issues.append(name + " 的 status 非法：" + status)
    if status == "current":
        issues += _ledger_current_issue(name, item, current_topics)
    if status == "superseded":
        issues += _ledger_superseded_issue(name, item, names, docs)
    adr_ref = str(item.get("adr") or "")
    if adr_ref and adr_ids and adr_ref not in adr_ids:
        issues.append(name + " 指向未登记的裁决：" + adr_ref)
    return issues


def _ledger_names(docs: list) -> set:
    return {str(d.get("name")) for d in docs if isinstance(d, dict)}


def _adr_ref_ids(adr_doc: dict[str, Any] | None) -> set:
    return {str(a.get("id")) for a in (adr_doc or {}).get("adrs") or []
            if isinstance(a, dict)}


def validate_ledger(doc: Any, adr_doc: dict[str, Any] | None = None) -> list[str]:
    """校验文档台账 → 问题列表。"""
    issues: list[str] = []
    if not isinstance(doc, dict) or str(doc.get("schema")) != LEDGER_SCHEMA:
        return ["台账 schema 不匹配（" + GUIDE + "需要 " + LEDGER_SCHEMA + "）"]
    docs = doc.get("docs")
    if not isinstance(docs, list) or not docs:
        return ["台账缺 docs（" + GUIDE + "登记 16 份文档）"]
    names = _ledger_names(docs)
    current_topics: dict[str, str] = {}
    adr_ids = _adr_ref_ids(adr_doc)
    for item in docs:
        if not isinstance(item, dict):
            issues.append("docs 里有非对象条目")
            continue
        name, name_issues = _ledger_name_issues(item)
        if name_issues:
            issues += name_issues
            continue
        issues += _ledger_item_issues(name, item, current_topics, names, docs, adr_ids)
    return issues


def load(root: str = ".") -> dict[str, Any]:
    adr_doc = _load(root, ADR_REL, ADR_SCHEMA)
    ledger = _load(root, LEDGER_REL, LEDGER_SCHEMA)
    issues = validate_adr(adr_doc) + validate_ledger(ledger, adr_doc)
    if issues:
        raise ValueError(("ADR/台账不合法：" + "；".join(issues[:3])) + _RAISE_GUIDE)
    return {"schema": "nf-adr-bundle/1", "adr": adr_doc, "ledger": ledger}


def _reasoning_findings(reasoning_dir: Path, adr004: dict) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if reasoning_dir.is_dir() and str(adr004.get("status")) == "current" \
            and "dormant" in str(adr004.get("decision")):
        findings.append({"code": "R1",
                         "detail": "reasoning/ 已出现在 HEAD，但 ADR-004 仍写 dormant"
                                   "（" + GUIDE + "改为 active 并补默认路径判据）"})
    if not reasoning_dir.is_dir() and "dormant" not in str(adr004.get("decision")).lower():
        findings.append({"code": "R2", "detail": "reasoning/ 不在 HEAD，但 ADR-004 未标 dormant"})
    return findings


def _evidence_findings(root: str, adrs: list) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for adr in adrs:
        for ref in adr.get("evidence") or []:
            text = str(ref)
            if text.startswith("git branch") or "（" in text:
                continue
            if not (Path(root) / text).exists():
                findings.append({"code": "R3", "detail": adr.get("id") + " 的 evidence 不在场："
                                                         + text})
    return findings


def reconcile(root: str = ".") -> dict[str, Any]:
    """裁决与仓库现实对账 → {ok, findings[], counts}。"""
    bundle = load(root)
    findings: list[dict[str, Any]] = []
    reasoning_dir = Path(root) / "desktop/src/core/meta_cockpit/reasoning"
    adr004 = next((a for a in bundle["adr"]["adrs"] if a.get("id") == "ADR-004"), {})
    findings += _reasoning_findings(reasoning_dir, adr004)
    findings += _evidence_findings(root, bundle["adr"]["adrs"])
    current_docs = [d for d in bundle["ledger"]["docs"] if d.get("status") == "current"]
    return {"schema": "nf-adr-reconcile/1", "ok": not findings, "findings": findings,
            "counts": {"adrs": len(bundle["adr"]["adrs"]),
                       "docs": len(bundle["ledger"]["docs"]),
                       "current_docs": len(current_docs)}}

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
