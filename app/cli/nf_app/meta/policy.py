"""6.10 Policy / Capability Kernel：声明式规则、冲突检测、默认拒绝、可查日志。

规则只能收紧，不能提权：
- 基础决策来自 agent_policy（工具表/范围/风险/模式）；
- nf-policy 规则对 allow 只能升级为 ask/deny；对 deny 不能放宽；
- 同优先级冲突 = 编译失败；高优先级规则可覆盖低优先级（deny 永远最严）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..agent_policy import ALLOW, ASK, DENY
from ..errors import AppError

_RISK_ORDER = {"R0": 0, "R1": 1, "R2": 2, "R3": 3, "R4": 4}
_DECISION_ORDER = {ALLOW: 0, ASK: 1, DENY: 2}


def _spec_of(spec: dict[str, Any]) -> dict[str, Any]:
    return spec.get("spec") if spec.get("schema") == "nf-meta-compiled/1" else spec


def _rule_id(rule: dict[str, Any], index: int) -> str:
    return f"r{index + 1}:{rule.get('subject')}/{rule.get('name')}"


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    spec = _spec_of(spec)
    rules = []
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for i, raw in enumerate(spec.get("rules") or []):
        rule = {
            "id": _rule_id(raw, i),
            "subject": str(raw.get("subject")),
            "name": str(raw.get("name")),
            "decision": str(raw.get("decision")),
            "risk": str(raw.get("risk")),
            "scopes": list(raw.get("scopes") or []),
            "priority": int(raw.get("priority") or 50),
            "description": str(raw.get("description") or ""),
        }
        if rule["decision"] not in _DECISION_ORDER:
            raise AppError("NF-E-002", message=f"未知 decision: {rule['decision']}", path=f"$.rules[{i}].decision")
        key = (rule["subject"], rule["name"])
        prior = by_key.get(key)
        if prior is not None:
            if prior["decision"] != rule["decision"] and prior["priority"] == rule["priority"]:
                raise AppError(
                    "NF-E-002",
                    message=f"策略冲突：{key[0]}/{key[1]} 在优先级 {prior['priority']} 同时有 {prior['decision']} 与 {rule['decision']}",
                    path=f"$.rules[{i}]",
                    fix="统一 decision，或用 priority 明确覆盖顺序",
                )
            if rule["priority"] > prior["priority"]:
                by_key[key] = rule
        else:
            by_key[key] = rule
        rules.append(rule)
    return {
        "schema": "nf-policy-compiled/1",
        "default": str(spec.get("default") or DENY),
        "rules": rules,
        "effective": [by_key[k] for k in sorted(by_key)],
        "rule_count": len(rules),
        "requires_priority": False,
    }


def _match(rule: dict[str, Any], subject: str, name: str, ops: list[str], scopes: list[str], risk: str) -> bool:
    if rule.get("scopes") and not set(rule["scopes"]).issubset(set(scopes)):
        return False
    if _RISK_ORDER.get(str(rule.get("risk") or "R0"), 0) > _RISK_ORDER.get(risk, 0):
        return False
    if rule["subject"] == "tool" and rule["name"] == name:
        return True
    if rule["subject"] == "op" and rule["name"] in ops:
        return True
    if rule["subject"] == "feature" and rule["name"] == name:
        return True
    return False


def apply_policy(
    base: str,
    policy: dict[str, Any] | None,
    *,
    tool: str,
    ops: list[str] | None = None,
    scopes: list[str] | None = None,
    risk: str = "R0",
) -> dict[str, Any]:
    """在基础决策上应用规则；返回 decision/rule_id/reason，绝不把 deny 放宽。"""
    if not policy:
        return {"decision": base, "rule_id": None, "reason": "无自定义策略", "base": base, "applied": []}
    spec = compile(policy)
    ops = ops or []
    scopes = scopes or []
    matches = [r for r in spec.get("effective") or [] if _match(r, "tool", tool, ops, scopes, risk)]
    if not matches:
        return {"decision": base, "rule_id": None, "reason": "没有命中规则", "base": base, "applied": []}
    # 最高优先级；同优先级取最严（deny > ask > allow）。
    top = max(int(r.get("priority") or 50) for r in matches)
    candidates = [r for r in matches if int(r.get("priority") or 50) == top]
    winner = max(candidates, key=lambda r: _DECISION_ORDER.get(str(r.get("decision")), 2))
    want = str(winner.get("decision"))
    decision = base
    if base == DENY:
        decision = DENY
    elif want == DENY:
        decision = DENY
    elif want == ASK and base == ALLOW:
        decision = ASK
    elif want == ALLOW:
        decision = base  # allow 不能放宽
    return {
        "decision": decision,
        "rule_id": winner.get("id"),
        "reason": winner.get("description") or f"规则 {winner.get('id')}",
        "base": base,
        "applied": [r.get("id") for r in matches],
    }


def check(
    policy: dict[str, Any],
    *,
    tool: str,
    base: str = ALLOW,
    ops: list[str] | None = None,
    scopes: list[str] | None = None,
    risk: str = "R0",
) -> dict[str, Any]:
    return apply_policy(base, policy, tool=tool, ops=ops, scopes=scopes, risk=risk)


def log(path: str | Path, row: dict[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return target


def preview(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    return {
        "schema": "nf-policy-preview/1",
        "id": envelope.get("id"),
        "default": compiled.get("default"),
        "rules": compiled.get("effective"),
    }
