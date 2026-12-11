"""6.7 Prompt / Skill Studio：prompt + 工具白名单 + 输出 schema，版本/A-B 由 registry+eval 提供。

边界：prompt 不能提权（白名单外的工具一律拒绝）；输出必须过 output_schema 的
结构自检（只做本仓支持的 JSON Schema 子集）；不在这里联网。
"""

from __future__ import annotations

from typing import Any

from ..agent_policy import all_ops, pro_tools
from ..errors import AppError


def _spec_of(spec: dict[str, Any]) -> dict[str, Any]:
    return spec.get("spec") if spec.get("schema") == "nf-meta-compiled/1" else spec


def _known_tools() -> set[str]:
    names = set(pro_tools())
    names |= set(all_ops())
    return names


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    spec = _spec_of(spec)
    prompt = str(spec.get("prompt") or "")
    if not prompt.strip():
        raise AppError("NF-E-002", message="prompt 不能为空", path="$.prompt")
    known = _known_tools()
    tools = [str(t) for t in spec.get("tools") or []]
    unknown = [t for t in tools if t not in known]
    if unknown:
        raise AppError(
            "NF-E-002",
            message=f"工具白名单含未知工具: {', '.join(unknown)}",
            path="$.tools",
            fix="只用 nf-tools.json / agent 工具表已登记的名字",
        )
    output_schema = spec.get("output_schema") or {}
    if not isinstance(output_schema, dict):
        raise AppError("NF-E-002", message="output_schema 必须是对象", path="$.output_schema")
    return {
        "schema": "nf-skill-compiled/1",
        "prompt": prompt,
        "prompt_id": spec.get("prompt_id") or spec.get("id"),
        "tools": tools,
        "output_schema": output_schema,
        "model_policy": spec.get("model_policy") or {},
        "eval": spec.get("eval"),
        "tool_count": len(tools),
    }


def check_output(spec: dict[str, Any], output: dict[str, Any]) -> dict[str, Any]:
    """按 output_schema 的 required/properties 做最小结构校验；不执行任意 schema 逻辑。"""
    spec = _spec_of(spec)
    schema = spec.get("output_schema") or {}
    issues: list[str] = []
    if schema.get("type") == "object" and not isinstance(output, dict):
        issues.append("输出必须是 object")
    for key in schema.get("required") or []:
        if not isinstance(output, dict) or key not in output:
            issues.append(f"缺少必填字段 {key}")
    props = schema.get("properties") or {}
    if isinstance(output, dict):
        for key, rule in props.items():
            if key in output and isinstance(rule, dict):
                want = rule.get("type")
                value = output[key]
                if want == "string" and not isinstance(value, str):
                    issues.append(f"{key} 必须是 string")
                if want == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
                    issues.append(f"{key} 必须是 integer")
                if want == "array" and not isinstance(value, list):
                    issues.append(f"{key} 必须是 array")
    return {"schema": "nf-skill-output-check/1", "ok": not issues, "issues": issues}


def ab(
    skill_a: dict[str, Any],
    skill_b: dict[str, Any],
    eval_spec: dict[str, Any],
    outputs_a: dict[str, str],
    outputs_b: dict[str, str],
) -> dict[str, Any]:
    from . import eval as eval_mod

    a = eval_mod.run(eval_spec, outputs_a)
    b = eval_mod.run(eval_spec, outputs_b)
    return {
        "schema": "nf-skill-ab/1",
        "a": {"id": _spec_of(skill_a).get("id"), "version": _spec_of(skill_a).get("version"), "score": a["score"], "pass": a["pass"]},
        "b": {"id": _spec_of(skill_b).get("id"), "version": _spec_of(skill_b).get("version"), "score": b["score"], "pass": b["pass"]},
        "compare": eval_mod.compare(b, a),
        "decision": eval_mod.decide(b, a),
    }


def preview(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    return {
        "schema": "nf-skill-preview/1",
        "id": envelope.get("id"),
        "prompt": compiled.get("prompt"),
        "tools": compiled.get("tools"),
        "output_schema": compiled.get("output_schema"),
        "eval": compiled.get("eval"),
    }
