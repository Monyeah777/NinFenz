"""6.9 Eval Harness：本地离线评估、指标、基线对比与回滚判定。

边界：不联网、不做用户遥测；任务/样本都在本地。模型输出由调用方提供
（例如先跑 transform/skill），本模块只负责可复算的指标与比较。
"""

from __future__ import annotations

import difflib
from typing import Any, Callable

from ..errors import AppError

_METRICS = {"contains", "not_contains", "exact", "min_chars", "max_chars", "term_coverage", "similarity", "nonempty"}


def _spec_of(spec: dict[str, Any]) -> dict[str, Any]:
    return spec.get("spec") if spec.get("schema") == "nf-meta-compiled/1" else spec


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    spec = _spec_of(spec)
    ids = [str(t.get("id")) for t in spec.get("tasks") or []]
    if len(ids) != len(set(ids)):
        raise AppError("NF-E-002", message="task id 重复", path="$.tasks")
    metrics = [str(m) for m in spec.get("metrics") or []]
    unknown = [m for m in metrics if m not in _METRICS]
    if unknown:
        raise AppError(
            "NF-E-002",
            message=f"未知指标: {', '.join(unknown)}",
            path="$.metrics",
            fix="可用: " + ", ".join(sorted(_METRICS)),
        )
    return {
        "schema": "nf-eval-compiled/1",
        "tasks": [{"id": str(t.get("id")), "input": str(t.get("input")), "expected": t.get("expected")} for t in spec.get("tasks") or []],
        "metrics": metrics,
        "pass_threshold": int(spec.get("pass_threshold") or 80),
        "baseline": spec.get("baseline"),
        "task_count": len(ids),
    }


def _task_score(task: dict[str, Any], output: str, metrics: list[str]) -> dict[str, Any]:
    expected = task.get("expected")
    detail: dict[str, Any] = {}
    scores: list[int] = []
    for metric in metrics:
        if metric == "contains":
            ok = bool(expected) and str(expected) in output
            scores.append(100 if ok else 0)
            detail[metric] = ok
        elif metric == "not_contains":
            ok = not expected or str(expected) not in output
            scores.append(100 if ok else 0)
            detail[metric] = ok
        elif metric == "exact":
            ok = output == str(expected or "")
            scores.append(100 if ok else 0)
            detail[metric] = ok
        elif metric == "min_chars":
            ok = len(output) >= int((task.get("detail") or {}).get("min_chars") or 1)
            scores.append(100 if ok else 0)
            detail[metric] = ok
        elif metric == "max_chars":
            ok = len(output) <= int((task.get("detail") or {}).get("max_chars") or 100000)
            scores.append(100 if ok else 0)
            detail[metric] = ok
        elif metric == "term_coverage":
            terms = [t for t in str(expected or "").replace("，", "|").replace(",", "|").split("|") if t.strip()]
            if not terms:
                scores.append(0)
                detail[metric] = False
            else:
                hit = sum(1 for t in terms if t.strip() in output)
                scores.append(round(100 * hit / len(terms)))
                detail[metric] = f"{hit}/{len(terms)}"
        elif metric == "similarity":
            ratio = round(100 * difflib.SequenceMatcher(None, output, str(expected or "")).ratio())
            scores.append(ratio)
            detail[metric] = ratio
        elif metric == "nonempty":
            ok = bool(output.strip())
            scores.append(100 if ok else 0)
            detail[metric] = ok
    score = round(sum(scores) / max(1, len(scores)))
    return {"task_id": task.get("id"), "ok": score >= 80, "score": score, "output": output, "detail": detail}


def run(spec: dict[str, Any], outputs: dict[str, str] | Callable[[dict[str, Any]], str]) -> dict[str, Any]:
    compiled = compile(spec)
    rows = []
    for task in compiled["tasks"]:
        output = outputs(task) if callable(outputs) else outputs.get(str(task["id"]), "")
        rows.append(_task_score(task, str(output), compiled["metrics"]))
    score = round(sum(r["score"] for r in rows) / max(1, len(rows)))
    return {
        "schema": "nf-eval-result/1",
        "eval": (_spec_of(spec)).get("id"),
        "version": (_spec_of(spec)).get("version"),
        "score": score,
        "pass": score >= compiled["pass_threshold"],
        "threshold": compiled["pass_threshold"],
        "baseline": compiled.get("baseline"),
        "results": rows,
    }


def run_transform(spec: dict[str, Any], transform_spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    from . import transform

    def produce(task: dict[str, Any]) -> str:
        return transform.apply_rules(transform_spec, str(task.get("input") or ""), registry=registry)["text"]

    return run(spec, produce)


def compare(result: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    a = {r["task_id"]: r for r in baseline.get("results") or []}
    regressions = []
    improvements = []
    for row in result.get("results") or []:
        old = a.get(row["task_id"])
        if not old:
            continue
        if old["score"] > row["score"]:
            regressions.append({"task_id": row["task_id"], "from": old["score"], "to": row["score"]})
        elif old["score"] < row["score"]:
            improvements.append({"task_id": row["task_id"], "from": old["score"], "to": row["score"]})
    delta = int(result.get("score", 0)) - int(baseline.get("score", 0))
    return {
        "schema": "nf-eval-compare/1",
        "candidate": {"score": result.get("score"), "pass": result.get("pass")},
        "baseline": {"score": baseline.get("score"), "pass": baseline.get("pass")},
        "delta": delta,
        "regressions": regressions,
        "improvements": improvements,
        "no_regression": not regressions,
        "better_or_equal": delta >= 0 and not regressions,
    }


def decide(result: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    cmp = compare(result, baseline)
    return {
        **cmp,
        "action": "keep" if cmp["better_or_equal"] else "rollback",
        "reason": "不低于基线且无回归" if cmp["better_or_equal"] else "低于基线或出现回归",
    }


def preview(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    return {
        "schema": "nf-eval-preview/1",
        "id": envelope.get("id"),
        "tasks": compiled.get("task_count"),
        "metrics": compiled.get("metrics"),
        "pass_threshold": compiled.get("pass_threshold"),
        "baseline": compiled.get("baseline"),
    }
