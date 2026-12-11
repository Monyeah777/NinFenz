"""防漂移：`nf-agent-execute` 内联的 trace 定义必须与 `nf-agent-trace` 保持同一语义面。

本仓库的 schema 验证器不支持跨文件 `$ref`，所以 execute 结果把轨迹结构复制进了
自己的 `$defs.trace` / `$defs.event`。复制会漂移：改了一边忘了另一边，就会出现
「轨迹 schema 收紧了，但执行器结果仍按旧结构自检」这种静默不一致。

这里只比**语义面**（必填、属性集合、pattern/enum/类型），不比对 title/description
之类的注释字段——注释不同不算漂移。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"
TRACE_SCHEMA = SCHEMA_DIR / "nf-agent-trace.schema.json"
EXECUTE_SCHEMA = SCHEMA_DIR / "nf-agent-execute.schema.json"

TRACE_SCHEMA_ID = "nf-agent-trace/1"


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _exec_trace() -> dict[str, Any]:
    """取 execute 结果里的 trace 定义；结构变了就明确失败，而不是 KeyError。"""
    schema = _load(EXECUTE_SCHEMA)
    ref = schema.get("properties", {}).get("trace", {}).get("$ref")
    assert ref == "#/$defs/trace", (
        f"{EXECUTE_SCHEMA.name} 的 properties.trace 不再是 '#/$defs/trace'（实际 {ref!r}）。"
        "若改成内联或换了位置，请同步更新本测试的定位方式，并确认与 "
        f"{TRACE_SCHEMA.name} 仍然语义一致。"
    )
    trace = schema.get("$defs", {}).get("trace")
    assert isinstance(trace, dict), f"{EXECUTE_SCHEMA.name} 缺 $defs.trace"
    return trace


def _event_of(schema: dict[str, Any], source: str) -> dict[str, Any]:
    event = schema.get("$defs", {}).get("event")
    assert isinstance(event, dict), f"{source} 缺 $defs.event"
    return event


def _surface(prop: dict[str, Any]) -> dict[str, Any]:
    """一个属性定义里「会改变校验结果」的那些键。"""
    keys = ("type", "pattern", "enum", "const", "minLength", "minimum", "maximum", "items")
    return {k: prop[k] for k in keys if k in prop}


def _diff(left_name: str, left: dict[str, Any], right_name: str, right: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for key in sorted(set(left) | set(right)):
        if key not in left:
            problems.append(f"{key}: 只在 {right_name} 有（{right[key]!r}），{left_name} 缺")
        elif key not in right:
            problems.append(f"{key}: 只在 {left_name} 有（{left[key]!r}），{right_name} 缺")
        elif left[key] != right[key]:
            problems.append(f"{key}: {left_name}={left[key]!r} ≠ {right_name}={right[key]!r}")
    return problems


def _assert_aligned(problems: list[str], headline: str, hint: str) -> None:
    assert not problems, (
        f"{headline}\n"
        + "\n".join(f"  - {p}" for p in problems)
        + f"\n修复：同步 {TRACE_SCHEMA.name} 与 {EXECUTE_SCHEMA.name}（{hint}）。"
    )


def test_trace_schema_const_matches() -> None:
    """两边的轨迹结构都必须声明同一个 schema 常量。"""
    trace_root = _load(TRACE_SCHEMA)
    exec_trace = _exec_trace()
    left = trace_root["properties"]["schema"]["const"]
    right = exec_trace["properties"]["schema"]["const"]
    assert left == right == TRACE_SCHEMA_ID, (
        f"轨迹 schema 常量不一致：{TRACE_SCHEMA.name}={left!r}，"
        f"{EXECUTE_SCHEMA.name} 内联={right!r}（期望都是 {TRACE_SCHEMA_ID!r}）"
    )


def test_trace_top_level_required_and_properties_align() -> None:
    """轨迹的必填集合、属性集合、additionalProperties 必须一致。"""
    trace_root = _load(TRACE_SCHEMA)
    exec_trace = _exec_trace()

    problems = _diff(
        TRACE_SCHEMA.name,
        {"required": sorted(trace_root["required"]), "additionalProperties": trace_root["additionalProperties"]},
        f"{EXECUTE_SCHEMA.name} 内联",
        {"required": sorted(exec_trace["required"]), "additionalProperties": exec_trace["additionalProperties"]},
    )
    problems += _diff(
        "properties",
        {"names": sorted(trace_root["properties"])},
        "properties",
        {"names": sorted(exec_trace["properties"])},
    )
    _assert_aligned(problems, "轨迹顶层结构漂移：", "required / properties / additionalProperties")


def test_trace_property_surfaces_align() -> None:
    """plan_digest 与 events 的校验面必须一致。"""
    trace_root = _load(TRACE_SCHEMA)
    exec_trace = _exec_trace()

    problems: list[str] = []
    for name in ("plan_digest", "events"):
        problems += _diff(
            f"{TRACE_SCHEMA.name}.{name}",
            _surface(trace_root["properties"][name]),
            f"{EXECUTE_SCHEMA.name}.{name}",
            _surface(exec_trace["properties"][name]),
        )
    _assert_aligned(problems, "轨迹属性漂移：", "plan_digest / events")


def test_trace_event_definition_aligns() -> None:
    """事件定义的必填、属性、pattern/enum 必须一致。"""
    trace_event = _event_of(_load(TRACE_SCHEMA), TRACE_SCHEMA.name)
    exec_event = _event_of(_load(EXECUTE_SCHEMA), f"{EXECUTE_SCHEMA.name} 内联")

    problems = _diff(
        TRACE_SCHEMA.name,
        {"required": sorted(trace_event["required"]), "additionalProperties": trace_event["additionalProperties"]},
        f"{EXECUTE_SCHEMA.name} 内联",
        {"required": sorted(exec_event["required"]), "additionalProperties": exec_event["additionalProperties"]},
    )
    problems += _diff(
        "properties",
        {"names": sorted(trace_event["properties"])},
        "properties",
        {"names": sorted(exec_event["properties"])},
    )
    for name in ("step_id", "tool", "status", "at", "error"):
        if name in trace_event["properties"] and name in exec_event["properties"]:
            problems += _diff(
                f"{TRACE_SCHEMA.name}.events.{name}",
                _surface(trace_event["properties"][name]),
                f"{EXECUTE_SCHEMA.name}.events.{name}",
                _surface(exec_event["properties"][name]),
            )
    _assert_aligned(problems, "事件定义漂移：", "$defs.event")
