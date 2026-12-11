"""6.3 Recipe / Plan 编译器：引用校验、参数覆盖、编译预览与 A/B。

core `recipe-compile` 仍是唯一计划编译器；这里做编译前的引用/摘要检查、
`overrides.params` 合并（core 当前只合并 weights，Python 侧补齐并记录）、以及 A/B。
"""

from __future__ import annotations

from typing import Any

from .. import core as nf_core
from ..canonical import digest, digest_excluding
from ..errors import AppError

_ZERO = "0" * 64


def _spec_of(spec: dict[str, Any]) -> dict[str, Any]:
    return spec.get("spec") if spec.get("schema") == "nf-meta-compiled/1" else spec


def _check_id(recipe: dict[str, Any], key: str, artifact: dict[str, Any]) -> None:
    ref = (recipe.get("refs") or {}).get(key)
    if not isinstance(ref, dict):
        raise AppError("NF-E-002", message=f"recipe.refs.{key} 缺失", path=f"$.refs.{key}")
    if ref.get("id") != artifact.get("id"):
        raise AppError(
            "NF-E-002",
            message=f"recipe.refs.{key}.id={ref.get('id')} 与实际 {artifact.get('id')} 不一致",
            path=f"$.refs.{key}.id",
            fix="让配方引用当前产物，或重新导出配方",
        )


def _check_digest(recipe: dict[str, Any], key: str, artifact: dict[str, Any]) -> None:
    ref = (recipe.get("refs") or {}).get(key) or {}
    want = str(ref.get("digest") or "")
    if not want or want == _ZERO:
        return
    got = digest_excluding(artifact, ["digest"])
    if got != want:
        raise AppError(
            "NF-E-003",
            message=f"recipe.refs.{key}.digest 不匹配（配方引用的产物已变化）",
            path=f"$.refs.{key}.digest",
            fix="重新编译/重新导出配方，或恢复被引用的产物",
        )


def merge_overrides(recipe: dict[str, Any], graph: dict[str, Any]) -> dict[str, Any]:
    """把 overrides.weights/params 合进 graph 的副本；不改输入。"""
    out = {**graph}
    overrides = recipe.get("overrides") or {}
    if overrides.get("weights"):
        weights = dict(graph.get("weights") or {})
        weights.update(overrides["weights"])
        out["weights"] = weights
    if overrides.get("params"):
        params = dict(graph.get("params") or {})
        params.update(overrides["params"])
        out["params"] = params
    return out


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    """对象级编译：引用形状 + 预设 + 参数键；不要求 caller 此刻给 graph。"""
    spec = _spec_of(spec)
    refs = spec.get("refs") or {}
    for key in ("graph", "spec"):
        if not isinstance(refs.get(key), dict):
            raise AppError("NF-E-002", message=f"recipe.refs.{key} 缺失", path=f"$.refs.{key}")
    presets = list(spec.get("output_presets") or [])
    if not presets:
        raise AppError("NF-E-002", message="output_presets 不能为空", path="$.output_presets")
    overrides = spec.get("overrides") or {}
    params = overrides.get("params") or {}
    weights = overrides.get("weights") or {}
    for key, value in weights.items():
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100:
            raise AppError("NF-E-002", message=f"overrides.weights.{key} 必须是 0..100 整数", path=f"$.overrides.weights.{key}")
    return {
        "schema": "nf-recipe-compiled/1",
        "form": spec.get("form"),
        "refs": refs,
        "output_presets": presets,
        "params_keys": sorted(params),
        "weight_keys": sorted(weights),
        "compiled_params_digest": digest(params),
        "compiled_weights_digest": digest(weights),
    }


def preview(recipe: dict[str, Any], graph: dict[str, Any], spec: dict[str, Any] | None = None) -> dict[str, Any]:
    """把配方编译成 plan/1|2；返回 plan 摘要 + 可复现 digest。"""
    recipe = _spec_of(recipe)
    _check_id(recipe, "graph", graph)
    _check_digest(recipe, "graph", graph)
    if spec is not None:
        _check_id(recipe, "spec", spec)
        _check_digest(recipe, "spec", spec)
    merged = merge_overrides(recipe, graph)
    req = {"recipe": recipe, "graph": merged}
    if spec is not None:
        req["spec"] = spec
    plan = nf_core.call_ok("recipe-compile", req)
    steps = plan.get("steps") or []
    return {
        "schema": "nf-recipe-preview/1",
        "id": recipe.get("id"),
        "version": recipe.get("version"),
        "plan_schema": plan.get("schema"),
        "plan_digest": plan.get("digest"),
        "pipeline": plan.get("pipeline"),
        "steps": [{"id": s.get("id"), "node": s.get("node"), "module": s.get("module") if isinstance(s.get("module"), str) else (s.get("module") or {}).get("id")} for s in steps],
        "params": merged.get("params"),
        "weights": merged.get("weights"),
        "output_presets": recipe.get("output_presets"),
        "plan": plan,
    }


def ab(
    recipe_a: dict[str, Any],
    recipe_b: dict[str, Any],
    graph: dict[str, Any],
    spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A/B：同一 graph/spec 下两版配方的 plan digest 与参数差异。"""
    a = preview(recipe_a, graph, spec)
    b = preview(recipe_b, graph, spec)
    return {
        "schema": "nf-recipe-ab/1",
        "a": {"id": a["id"], "version": a["version"], "plan_digest": a["plan_digest"]},
        "b": {"id": b["id"], "version": b["version"], "plan_digest": b["plan_digest"]},
        "same_plan": a["plan_digest"] == b["plan_digest"],
        "params": {"a": a.get("params"), "b": b.get("params")},
        "weights": {"a": a.get("weights"), "b": b.get("weights")},
    }


def preview_envelope(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    return {
        "schema": "nf-recipe-preview/1",
        "id": envelope.get("id"),
        "form": compiled.get("form"),
        "refs": compiled.get("refs"),
        "output_presets": compiled.get("output_presets"),
        "params_keys": compiled.get("params_keys"),
    }
