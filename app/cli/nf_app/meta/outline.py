"""6.4 大纲语法 / 结构求解：约束、候选、可解释评分与逐条接受。

边界：只建议，不自动改用户大纲；`apply` 必须由调用方显式选择候选后走 core
`outline-apply`（真实落盘路径），不在这里重排草稿。
"""

from __future__ import annotations

from typing import Any

from .. import core as nf_core
from ..errors import AppError


def _spec_of(spec: dict[str, Any]) -> dict[str, Any]:
    return spec.get("spec") if spec.get("schema") == "nf-meta-compiled/1" else spec


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    spec = _spec_of(spec)
    types = spec.get("chapter_types") or []
    names: list[str] = []
    for i, item in enumerate(types):
        name = str(item.get("name") or "")
        if not name:
            raise AppError("NF-E-002", message=f"chapter_types[{i}].name 缺失", path=f"$.chapter_types[{i}]")
        if name in names:
            raise AppError("NF-E-002", message=f"chapter type 重复: {name}", path=f"$.chapter_types[{i}].name")
        lo = int(item.get("min") or 0)
        hi = int(item.get("max") or 0)
        if hi < lo:
            raise AppError("NF-E-002", message=f"{name}: max < min", path=f"$.chapter_types[{i}]")
        names.append(name)
    order = list(spec.get("order") or names)
    unknown = [n for n in order if n not in names]
    if unknown:
        raise AppError("NF-E-002", message=f"order 引用了未定义类型: {', '.join(unknown)}", path="$.order")
    bounds = spec.get("bounds") or {}
    min_chapters = int(bounds.get("min_chapters") or 1)
    max_chapters = int(bounds.get("max_chapters") or 99)
    if max_chapters < min_chapters:
        raise AppError("NF-E-002", message="bounds.max_chapters < min_chapters", path="$.bounds")
    required = [str(t.get("name")) for t in types if t.get("required")]
    return {
        "schema": "nf-outline-grammar-compiled/1",
        "type_names": names,
        "order": order,
        "required": required,
        "bounds": {"min_chapters": min_chapters, "max_chapters": max_chapters, "min_coverage": int(bounds.get("min_coverage") or 80)},
        "rules": [
            "章节只取 order 中的类型",
            "required 类型必须出现",
            f"章节数 {min_chapters}..{max_chapters}",
            f"覆盖率 ≥ {int(bounds.get('min_coverage') or 80)}%",
        ],
    }


def _sections(draft: dict[str, Any], max_sections: int) -> list[dict[str, Any]]:
    result = nf_core.call_ok("outline-suggest", {"draft": draft, "max_sections": max_sections})
    sections = result.get("outline") or result.get("sections") or []
    if not isinstance(sections, list) or not sections:
        raise AppError("NF-E-003", message="outline-suggest 没有产出章节", fix="草稿需要可切分的正文块")
    return sections


def _text_of(draft: dict[str, Any], ids: list[str]) -> str:
    by_id = {b.get("id"): b for b in draft.get("blocks") or []}
    return "".join(str((by_id.get(i) or {}).get("text") or "") for i in ids)


def _match_type(grammar: dict[str, Any], section: dict[str, Any], draft: dict[str, Any], used: dict[str, int]) -> str:
    text = str(section.get("title") or "") + _text_of(draft, list(section.get("block_ids") or []))
    best_name, best_score = "", -1
    for item in grammar.get("_types") or []:
        name = str(item.get("name"))
        if used.get(name, 0) >= int(item.get("max") or 99):
            continue
        score = 0
        for kw in item.get("keywords") or []:
            if kw and str(kw) in text:
                score += 2
        score += 1 if name in grammar.get("order") else 0
        score -= used.get(name, 0)
        if score > best_score:
            best_name, best_score = name, score
    return best_name or (grammar.get("order") or ["chapter"])[0]


def _score(grammar: dict[str, Any], draft: dict[str, Any], chapters: list[dict[str, Any]]) -> dict[str, Any]:
    total_ids = {b.get("id") for b in draft.get("blocks") or []}
    assigned = [i for c in chapters for i in c.get("block_ids") or []]
    coverage = round(100 * len(set(assigned)) / max(1, len(total_ids)))
    lengths = [sum(len(_text_of(draft, [i])) for i in c.get("block_ids") or []) for c in chapters]
    avg = sum(lengths) / max(1, len(lengths))
    spread = (max(lengths) - min(lengths)) / avg if avg else 1
    balance = max(0, min(100, round(100 - spread * 100)))
    present = {c.get("type") for c in chapters}
    required = 100 if all(t in present for t in grammar.get("required") or []) else 50
    bounds = grammar.get("bounds") or {}
    count = len(chapters)
    count_ok = 100 if int(bounds.get("min_chapters", 1)) <= count <= int(bounds.get("max_chapters", 99)) else 40
    order_ok = 100 if [c.get("type") for c in chapters] == sorted([c.get("type") for c in chapters], key=lambda t: (grammar.get("order") or []).index(t) if t in (grammar.get("order") or []) else 99) else 60
    total = round(coverage * 0.5 + balance * 0.15 + required * 0.15 + count_ok * 0.1 + order_ok * 0.1)
    return {
        "coverage": coverage,
        "balance": balance,
        "required": required,
        "count": count_ok,
        "order": order_ok,
        "total": total,
        "pass": coverage >= int(bounds.get("min_coverage", 80)) and required == 100 and count_ok == 100,
    }


def _build(grammar: dict[str, Any], draft: dict[str, Any], sections: list[dict[str, Any]], *, reverse: bool = False) -> list[dict[str, Any]]:
    used: dict[str, int] = {}
    chapters: list[dict[str, Any]] = []
    for section in sections:
        if len(chapters) >= int((grammar.get("bounds") or {}).get("max_chapters", 99)):
            break
        ctype = _match_type(grammar, section, draft, used)
        used[ctype] = used.get(ctype, 0) + 1
        chapters.append({
            "type": ctype,
            "title": str(section.get("title") or ctype),
            "level": int(section.get("level") or 1),
            "block_ids": list(section.get("block_ids") or []),
            "reasons": [f"匹配类型 {ctype}", f"来源章节 {section.get('title') or '-'}", f"块数 {len(section.get('block_ids') or [])}"],
        })
    if reverse:
        chapters.reverse()
    return chapters


def solve(grammar: dict[str, Any], draft: dict[str, Any], *, max_candidates: int = 3) -> dict[str, Any]:
    grammar = _spec_of(grammar)
    compiled = compile(grammar)
    types = grammar.get("chapter_types") or []
    work = dict(compiled)
    work["_types"] = types
    bounds = compiled["bounds"]
    sections = _sections(draft, max_sections=int(bounds["max_chapters"]))
    candidates = []
    for i, reverse in enumerate((False, True, False)):
        chapters = _build(work, draft, sections, reverse=reverse)
        score = _score(work, draft, chapters)
        candidates.append({
            "id": f"cand-{i + 1}",
            "strategy": ["order", "reverse", "balanced"][i],
            "chapters": chapters,
            "score": score,
            "ok": score["pass"],
        })
    candidates.sort(key=lambda c: (-int(c["score"]["total"]), c["id"]))
    return {
        "schema": "nf-outline-solve/1",
        "grammar": grammar.get("id"),
        "version": grammar.get("version"),
        "candidates": candidates[:max_candidates],
        "best": candidates[0]["id"],
        "pass": any(c["ok"] for c in candidates[:max_candidates]),
    }


def apply(grammar: dict[str, Any], draft: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    items = []
    for chapter in candidate.get("chapters") or []:
        ids = list(chapter.get("block_ids") or [])
        if not ids:
            continue
        items.append({"title": chapter.get("title"), "level": chapter.get("level") or 1, "block_ids": ids})
    if not items:
        raise AppError("NF-E-003", message="候选没有可应用的章节", fix="换一个候选或先补正文")
    return nf_core.call_ok("outline-apply", {"draft": draft, "outline": items, "reorder": True})


def preview(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    return {
        "schema": "nf-outline-preview/1",
        "id": envelope.get("id"),
        "types": compiled.get("type_names"),
        "order": compiled.get("order"),
        "required": compiled.get("required"),
        "rules": compiled.get("rules"),
    }
