"""6.6 Tool Builder：把已登记 op 组合成工具；风险由 op 派生，不能自报降低。

边界：
- 只能调用 nf-tools.json 已登记 op；不执行任意脚本。
- R3/R4 仍需要审批；dry-run 先判定再执行。
- 组合的参数映射只支持 `input` 里的 JSON Pointer（`$` / `$.x`），不做表达式。
"""

from __future__ import annotations

from typing import Any

from .. import core as nf_core
from ..agent_policy import ALLOW, ASK, DENY, all_ops, evaluate
from ..errors import AppError

_RISK_ORDER = {"R0": 0, "R1": 1, "R2": 2, "R3": 3, "R4": 4}
_HIGH_RISK_PREFIX = ("audit-", "evidence-", "claim-", "trust-root-", "pack-release-", "pack-update", "delete", "rollback")


def _spec_of(spec: dict[str, Any]) -> dict[str, Any]:
    return spec.get("spec") if spec.get("schema") == "nf-meta-compiled/1" else spec


def _ops_of(spec: dict[str, Any]) -> list[dict[str, Any]]:
    if spec.get("steps"):
        return [dict(step) for step in spec["steps"]]
    return [{"op": str(op)} for op in spec.get("ops") or []]


def _derived_risk(op: str, side_effect: str) -> str:
    if op.startswith(_HIGH_RISK_PREFIX):
        return "R3"
    if side_effect == "fs_write":
        return "R2"
    if side_effect == "none":
        return "R0"
    return "R3"


def _resolve_pointer(payload: Any, pointer: str) -> Any:
    if pointer in ("$", ""):
        return payload
    if not pointer.startswith("$."):
        raise AppError("NF-E-002", message=f"input 映射只支持 $ / $.path: {pointer}", path="$.steps")
    value = payload
    for part in pointer[2:].split("."):
        if not part:
            continue
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise AppError("NF-E-003", message=f"input 映射找不到 {pointer}", fix="检查共享输入字段")
    return value


def _input_for(step: dict[str, Any], payload: dict[str, Any], outputs: dict[str, Any]) -> dict[str, Any]:
    mapping = step.get("input") or {}
    if not mapping:
        return payload
    out: dict[str, Any] = {}
    for key, pointer in mapping.items():
        if isinstance(pointer, str) and pointer.startswith("$out."):
            out[key] = _resolve_pointer(outputs, "$." + pointer[len("$out."):])
        else:
            out[key] = _resolve_pointer(payload, str(pointer))
    return out


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    spec = _spec_of(spec)
    if bool(spec.get("ops")) == bool(spec.get("steps")):
        raise AppError("NF-E-002", message="ops 与 steps 必须且只能给一个", path="$", fix="旧工具用 ops；带参数映射用 steps")
    steps = _ops_of(spec)
    known = all_ops()
    effect = "read"
    risk = "R0"
    for i, step in enumerate(steps):
        op = str(step.get("op") or "")
        if op not in known:
            raise AppError("NF-E-002", message=f"未知 op: {op}", path=f"$.steps[{i}].op" if spec.get("steps") else "$.ops", fix="只用 nf-tools.json 已登记 op")
        side = known[op]
        derived = _derived_risk(op, side)
        if _RISK_ORDER[derived] > _RISK_ORDER[risk]:
            risk = derived
        if side == "fs_write":
            effect = "write"
        if derived == "R4":
            effect = "network"
    declared = str(spec.get("risk") or "R0")
    if _RISK_ORDER.get(declared, 3) < _RISK_ORDER[risk]:
        raise AppError(
            "NF-E-002",
            message=f"声明 risk={declared} 低于 ops 派生风险 {risk}（不能自报降低）",
            path="$.risk",
            fix=f"把 risk 改为 {risk} 或更高",
        )
    declared_effect = str(spec.get("effect") or "read")
    if declared_effect == "read" and effect != "read":
        raise AppError("NF-E-002", message=f"声明 effect=read 但 ops 有 {effect} 副作用", path="$.effect", fix=f"把 effect 改为 {effect}")
    if not spec.get("reversible") and risk in ("R3", "R4"):
        # 不可逆高风险不是禁止，但必须显式声明；审批仍由 evaluate 决定。
        pass
    return {
        "schema": "nf-tool-compiled/1",
        "steps": steps,
        "derived_risk": risk,
        "declared_risk": declared,
        "effect": effect,
        "scopes": list(spec.get("scopes") or []),
        "reversible": bool(spec.get("reversible")),
        "dry_run": True,
    }


def evaluate_spec(
    spec: dict[str, Any],
    *,
    edition: str = "pro",
    scopes: tuple[str, ...] = (),
    approved: bool = False,
) -> tuple[str, str]:
    """Agent 计划对自定义工具的决策：只读也可被范围拒；写/高风险要审批。"""
    if edition != "pro":
        return DENY, "M3/M4 自定义工具只在 Pro"
    compiled = compile(spec)
    if not set(compiled["scopes"]).issubset(set(scopes)):
        return (DENY if compiled["effect"] == "read" else ASK), "超出权限范围"
    risk = compiled["derived_risk"]
    if risk in ("R3", "R4"):
        return (ALLOW if approved and compiled["reversible"] else ASK), f"高风险（{risk}）需要审批"
    if risk == "R2":
        return (ALLOW if approved else ASK), "写操作需要审批"
    return ALLOW, "低风险工具"


def dry_run(spec: dict[str, Any], payload: dict[str, Any] | None = None, *, approved: bool = False) -> dict[str, Any]:
    spec = _spec_of(spec)
    compiled = compile(spec)
    scopes = tuple(compiled["scopes"])
    rows = []
    for step in compiled["steps"]:
        op = str(step.get("op"))
        decision = evaluate(op, "pro", scopes, approved=approved)
        rows.append({"op": op, "decision": decision, "risk": compiled["derived_risk"], "would_run": decision == ALLOW})
    return {
        "schema": "nf-tool-dry-run/1",
        "tool": spec.get("id"),
        "risk": compiled["derived_risk"],
        "steps": rows,
        "allow": all(r["decision"] == ALLOW for r in rows),
        "needs_approval": any(r["decision"] == ASK for r in rows),
        "denied": any(r["decision"] == DENY for r in rows),
    }


def run(spec: dict[str, Any], payload: dict[str, Any], *, approved: bool = False) -> dict[str, Any]:
    spec = _spec_of(spec)
    plan = dry_run(spec, payload, approved=approved)
    if plan["denied"]:
        raise AppError("NF-E-003", message=f"工具 {spec.get('id')} 含被拒绝步骤", fix="检查 op 风险/范围；Daily 不能用 Pro op")
    if plan["needs_approval"] and not approved:
        raise AppError("NF-E-003", message=f"工具 {spec.get('id')} 需要审批（{plan['risk']}）", fix="确认后加 --approve")
    outputs: dict[str, Any] = {}
    rows = []
    for step in compile(spec)["steps"]:
        op = str(step.get("op"))
        req = _input_for(step, payload, outputs)
        result = nf_core.call_ok(op, req)
        if step.get("as"):
            outputs[str(step["as"])] = result
        rows.append({"op": op, "result": result})
    return {"schema": "nf-tool-run/1", "tool": spec.get("id"), "ok": True, "risk": plan["risk"], "steps": rows, "outputs": outputs}


def preview(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    return {
        "schema": "nf-tool-preview/1",
        "id": envelope.get("id"),
        "steps": compiled.get("steps"),
        "risk": compiled.get("derived_risk"),
        "effect": compiled.get("effect"),
        "scopes": compiled.get("scopes"),
    }
