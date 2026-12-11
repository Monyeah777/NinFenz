"""6.2 Transform DSL：声明式变换的编译、dry-run、diff 与 suggestion 生成。

边界：
- 变换只产出 `nf-suggestion/1`；应用仍走 core `suggestion-apply`，不新增落盘路径。
- 规则模式离线可用（字面替换/模板/句长约束）；模型模式只声明 prompt，运行时必须有
  调用方给的结果，不在这里联网。
- 链式变换按 registry 顺序组合；缺失引用 fail-closed。
"""

from __future__ import annotations

import difflib
import hashlib
import re
from typing import Any

from ..errors import AppError

_TEXT_PLACEHOLDER = re.compile(r"\{\{\s*text\s*\}\}")
_ANY_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_SENTENCE = re.compile(r"[^。！？；!?;\n]+[。！？；!?;]?")

_SUGGESTION_KIND = {
    "rewrite": "rewrite",
    "expand": "expand",
    "shorten": "shorten",
    "polish": "polish",
    "tone": "tone",
    "translate": "translate",
    "summarize": "summarize",
}


def _spec_of(spec: dict[str, Any]) -> dict[str, Any]:
    return spec.get("spec") if spec.get("schema") == "nf-meta-compiled/1" else spec


def _constraints(spec: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "forbid": list(spec.get("forbid") or []),
        "require": list(spec.get("require") or []),
        "max_sentence_chars": spec.get("max_sentence_chars"),
    }
    for raw in spec.get("constraints") or []:
        text = str(raw).strip()
        if text.startswith("forbid:"):
            out["forbid"].append(text[len("forbid:"):].strip())
        elif text.startswith("require:"):
            out["require"].append(text[len("require:"):].strip())
        elif text.startswith("max_sentence_chars<="):
            out["max_sentence_chars"] = int(text[len("max_sentence_chars<="):].strip())
    return out


def _mode(spec: dict[str, Any]) -> str:
    if spec.get("replacements") or spec.get("template") or spec.get("chain") or spec.get("max_sentence_chars"):
        return "rules"
    if spec.get("prompt_id"):
        return "model"
    raise AppError(
        "NF-E-002",
        message="变换没有可执行部分：需要 template/replacements/chain/max_sentence_chars 或 prompt_id",
        path="$",
        fix="加规则字段，或加 prompt_id 声明为模型变换",
    )


def compile(spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    if spec.get("output") != "suggestion":
        raise AppError("NF-E-002", message="变换只能输出 suggestion", path="$.output")
    template = spec.get("template")
    if template:
        for name in _ANY_PLACEHOLDER.findall(str(template)):
            if name != "text":
                raise AppError(
                    "NF-E-002",
                    message=f"transform.template 只允许 {{{{text}}}}，发现 {name}",
                    path="$.template",
                    fix="模板只做文本包裹，不做任意变量/表达式",
                )
    replacements = spec.get("replacements") or {}
    if replacements and not isinstance(replacements, dict):
        raise AppError("NF-E-002", message="replacements 必须是对象", path="$.replacements")
    chain = list(spec.get("chain") or [])
    if registry is not None:
        for rid in chain:
            try:
                registry.resolve("transform", rid)
            except AppError as exc:
                raise AppError(
                    "NF-E-002",
                    message=f"chain 引用的变换未安装: {rid}",
                    path="$.chain",
                    fix="先安装该 transform，或删掉链引用",
                ) from exc
    mode = _mode(spec)
    constraints = _constraints(spec)
    preview_text = "这个事儿挺好的，但是我觉得吧，咱们得再琢磨琢磨。"
    after = apply_rules(
        spec,
        preview_text,
        registry=registry,
        model_text="（模型模式：由调用方提供）" if mode == "model" else None,
    )["text"]
    return {
        "schema": "nf-transform-compiled/1",
        "mode": mode,
        "kind": spec.get("kind"),
        "steps": [s for s in (["replacements"] if replacements else []) + (["template"] if template else []) + (["sentence"] if constraints.get("max_sentence_chars") else []) + (["chain"] if chain else [])],
        "constraints": constraints,
        "chain": chain,
        "preview": {"before": preview_text, "after": after, "diff": unified_diff(preview_text, after)},
    }


def _split_sentence(sentence: str, limit: int) -> list[str]:
    if len(sentence) <= limit:
        return [sentence]
    # 优先在逗号/顿号/空格处断开，找不超过 limit 的最后一个断点。
    cut = -1
    for i, ch in enumerate(sentence[:limit]):
        if ch in "，、, ":
            cut = i + 1
    if cut <= 0:
        cut = limit
    head = sentence[:cut]
    tail = sentence[cut:]
    return [head] + _split_sentence(tail, limit)


def _split_long_sentences(text: str, limit: int) -> str:
    out: list[str] = []
    for match in _SENTENCE.finditer(text):
        chunk = match.group(0)
        if len(chunk) > limit:
            out.extend(_split_sentence(chunk, limit))
        else:
            out.append(chunk)
    return "".join(out)


def _apply_one(spec: dict[str, Any], text: str, *, registry: Any, model_text: str | None) -> tuple[str, list[dict[str, str]]]:
    changes: list[dict[str, str]] = []
    out = text
    for old, new in (spec.get("replacements") or {}).items():
        if old and old in out:
            count = out.count(old)
            out = out.replace(old, str(new))
            changes.append({"op": "replace", "from": str(old), "to": str(new), "count": str(count)})
    template = spec.get("template")
    if template:
        before = out
        out = str(template).replace("{{text}}", out)
        # 允许 {{ text }} 带空格
        out = _TEXT_PLACEHOLDER.sub(lambda _m: before, out)
        if out != before:
            changes.append({"op": "template", "from": before[:80], "to": out[:80], "count": "1"})
    limit = _constraints(spec).get("max_sentence_chars")
    if limit:
        before = out
        out = _split_long_sentences(out, int(limit))
        if out != before:
            changes.append({"op": "split", "from": str(limit), "to": str(limit), "count": "1"})
    for rid in spec.get("chain") or []:
        if registry is None:
            raise AppError("NF-E-003", message=f"chain 需要 registry: {rid}", fix="用 --root 指定 registry")
        child = registry.resolve("transform", rid)
        out, child_changes = _apply_one(child.get("spec") or {}, out, registry=registry, model_text=model_text)
        changes.extend(child_changes)
    return out, changes


def apply_rules(spec: dict[str, Any], text: str, *, registry: Any = None, model_text: str | None = None) -> dict[str, Any]:
    spec = _spec_of(spec)
    if _mode(spec) == "model":
        if model_text is None:
            raise AppError(
                "NF-E-003",
                message=f"变换 {spec.get('id')} 是模型模式，需要调用方提供 model_text",
                fix="离线时用规则变换；在线时先取得模型建议再走 suggestion-apply",
            )
        out = str(model_text)
        changes = [{"op": "model", "from": text[:80], "to": out[:80], "count": "1"}]
    else:
        out, changes = _apply_one(spec, text, registry=registry, model_text=model_text)
    constraints = _constraints(spec)
    violations: list[str] = []
    for term in constraints["forbid"]:
        if term and term in out:
            violations.append(f"forbid:{term}")
    for term in constraints["require"]:
        if term and term not in out:
            violations.append(f"require:{term}")
    limit = constraints.get("max_sentence_chars")
    if limit:
        for sentence in _SENTENCE.findall(out):
            if len(sentence) > int(limit):
                violations.append(f"max_sentence_chars:{len(sentence)}>{limit}")
                break
    return {
        "schema": "nf-transform-apply/1",
        "id": spec.get("id"),
        "kind": spec.get("kind"),
        "before": text,
        "text": out,
        "changed": out != text,
        "changes": changes,
        "constraints": constraints,
        "violations": violations,
        "ok": not violations,
    }


def unified_diff(before: str, after: str) -> str:
    return "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile="before",
            tofile="after",
            n=2,
        )
    )


def preview(envelope: dict[str, Any]) -> dict[str, Any]:
    compiled = envelope.get("compiled") or {}
    return {
        "schema": "nf-transform-preview/1",
        "id": envelope.get("id"),
        "mode": compiled.get("mode"),
        "kind": compiled.get("kind"),
        **(compiled.get("preview") or {}),
    }


def _suggestion_id(spec: dict[str, Any], draft_id: str, block_id: str, after: str) -> str:
    raw = f"{spec.get('id')}|{draft_id}|{block_id}|{after}".encode("utf-8")
    return "s_" + hashlib.sha256(raw).hexdigest()[:20]


def suggestion(spec: dict[str, Any], draft: dict[str, Any], block_id: str, *, registry: Any = None, model_text: str | None = None) -> dict[str, Any]:
    spec = _spec_of(spec)
    draft_id = str(draft.get("id") or "")
    blocks = draft.get("blocks") or []
    block = next((b for b in blocks if b.get("id") == block_id), None)
    if block is None:
        raise AppError("NF-E-002", message=f"草稿里没有块: {block_id}", path="$.block_id")
    result = apply_rules(spec, str(block.get("text") or ""), registry=registry, model_text=model_text)
    patch_block = {k: v for k, v in block.items() if k in ("id", "type", "level", "slot_ref")}
    patch_block["id"] = block_id
    patch_block["type"] = block.get("type")
    patch_block["text"] = result["text"]
    return {
        "schema": "nf-suggestion/1",
        "id": _suggestion_id(spec, draft_id, block_id, result["text"]),
        "kind": _SUGGESTION_KIND.get(str(spec.get("kind")), "polish"),
        "target": {"draft_id": draft_id, "block_ids": [block_id]},
        "patch": {"op": "replace", "block_id": block_id, "block": patch_block},
        "rationale": f"transform {spec.get('id')}@{spec.get('version')}；约束 {'通过' if result['ok'] else '未通过'}",
        "confidence": 90 if result["ok"] else 50,
        "source": {"prompt_id": str(spec.get("prompt_id") or spec.get("id") or "")},
        "_result": result,
    }


def apply_to_draft(
    spec: dict[str, Any],
    draft: dict[str, Any],
    block_id: str,
    *,
    registry: Any = None,
    model_text: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    sug = suggestion(spec, draft, block_id, registry=registry, model_text=model_text)
    result = sug.pop("_result")
    if not apply:
        return {"suggestion": sug, "result": result}
    from .. import core as nf_core

    applied = nf_core.call_ok("suggestion-apply", {"draft": draft, "suggestion": sug})
    return {"suggestion": sug, "result": result, "draft": applied}
