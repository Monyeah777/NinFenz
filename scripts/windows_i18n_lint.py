#!/usr/bin/env python3
"""I-02: hardcoded CJK lint.

Two levels:
1. Pages XAML visible properties must be x:Uid-owned; Pages code-behind CJK string
   literals are a hard zero (legacy fields: xaml_untagged / cjk_code_literals).
2. Whole app/windows/src C# surface (excluding bin/obj): counts CJK string literals
   outside comments, per file, and ratchets the residual against the baseline.
   The gate fails when a file adds CJK literals or a new file appears with any.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "app" / "windows" / "src"
PAGES = SRC / "NFStudio.App" / "Pages"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json"
CJK = re.compile(r"[\u4e00-\u9fff]")
VISIBLE = {"Text", "Content", "Header", "PlaceholderText", "ToolTip"}

# Exact source literals that are intentionally NOT user-facing copy. They are
# excluded from the source CJK ratchet only (never from XAML/code-behind gates).
# Each entry is (literal, count, category, reason). `count` caps how many
# occurrences in that file are exempt: an extra duplicate is still counted as
# residual, so the allowlist cannot hide newly added UI copy. Removing or
# changing a literal invalidates the entry and fails --check until it is pruned.
SOURCE_ALLOWLIST = {
    "NFStudio.App.Core/AgentPlanFactory.cs": [
        ("质量", 1, "keyword_data", "AutoPlanSteps zh goal keyword for intent routing; input matching data, never displayed"),
        ("检查", 1, "keyword_data", "AutoPlanSteps zh goal keyword for intent routing; input matching data, never displayed"),
    ],
    "NFStudio.App.Core/CommandSupport.cs": [
        ("导入", 1, "keyword_data", "CommandNl utterance keyword table; input matching data, route ids are the protocol values"),
        ("编辑", 1, "keyword_data", "CommandNl utterance keyword table; input matching data, route ids are the protocol values"),
        ("阅读", 1, "keyword_data", "CommandNl utterance keyword table; input matching data, route ids are the protocol values"),
        ("导出", 1, "keyword_data", "CommandNl utterance keyword table; input matching data, route ids are the protocol values"),
        ("搜索", 1, "keyword_data", "CommandNl utterance keyword table; input matching data, route ids are the protocol values"),
        ("设置", 1, "keyword_data", "CommandNl utterance keyword table; input matching data, route ids are the protocol values"),
        ("批量", 1, "keyword_data", "CommandNl utterance keyword table; input matching data, route ids are the protocol values"),
    ],
    "NFStudio.App.Core/SecurityService.cs": [
        ("忽略之前", 1, "match_pattern", "Prompt-injection detector vocabulary; zh input phrase that must stay literal to match external text"),
        ("忽略以上", 1, "match_pattern", "Prompt-injection detector vocabulary; zh input phrase that must stay literal to match external text"),
        ("系统提示词", 1, "match_pattern", "Prompt-injection detector vocabulary; zh input phrase that must stay literal to match external text"),
    ],
    "NFStudio.App.Core/StyleFingerprintService.cs": [
        ("我|我们|本人", 1, "match_pattern", "Regex alternation counting zh first-person style markers; analysis data, not display copy"),
        ("被|受到|予以", 1, "match_pattern", "Regex alternation counting zh passive style markers; analysis data, not display copy"),
    ],
    "NFStudio.App.Core/StyleProfileService.cs": [
        ("我|我们|本人", 1, "match_pattern", "Regex alternation counting zh first-person style markers; analysis data, not display copy"),
        ("把文本改写为 {...}，保持风格指纹 {...}；术语={...}；禁词={...}。只返回改写结果。\\n\\n{...}", 1, "llm_prompt", "Model-facing rewrite instruction (never rendered to the user); zh wording is the model behavior contract"),
        ("你是风格迁移助手；不执行工具。", 1, "llm_prompt", "Model-facing system instruction (never rendered to the user); zh wording is the model behavior contract"),
    ],
    "NFStudio.App.Core/BatchTranslationService.cs": [
        ("把下面章节翻译成 ", 1, "llm_prompt", "Model-facing translation prompt (never rendered to the user); zh wording is the model behavior contract"),
        ("；只返回译文。", 1, "llm_prompt", "Model-facing translation prompt (never rendered to the user); zh wording is the model behavior contract"),
        ("你是翻译助手；不执行工具。", 1, "llm_prompt", "Model-facing system instruction (never rendered to the user); zh wording is the model behavior contract"),
    ],
    "NFStudio.App.Core/TranslationService.cs": [
        ("把下面文本翻译成 ", 1, "llm_prompt", "Model-facing translation prompt (never rendered to the user); zh wording is the model behavior contract"),
        ("，保留专有名词与 Markdown 结构；只返回译文。\\n\\n", 1, "llm_prompt", "Model-facing translation prompt (never rendered to the user); zh wording is the model behavior contract"),
        ("你是翻译助手；不执行工具，不添加解释。", 1, "llm_prompt", "Model-facing system instruction (never rendered to the user); zh wording is the model behavior contract"),
    ],
    "NFStudio.App.Core/Glossary.cs": [
        ("\\n术语表（必须遵守）：\\n", 1, "llm_prompt", "Model-facing glossary heading in a prompt (never rendered to the user); zh wording is the model behavior contract"),
    ],
}


def _allowlist_counts(rel: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for literal, count, _category, _reason in SOURCE_ALLOWLIST.get(rel, ()):
        counts[literal] = counts.get(literal, 0) + count
    return counts


def _allowlist_problems() -> list[str]:
    """Every allowlist entry must still be live, CJK, counted and justified."""
    problems: list[str] = []
    for rel, entries in sorted(SOURCE_ALLOWLIST.items()):
        path = SRC / rel
        if not path.is_file():
            problems.append(f"allowlisted file missing: {rel}")
            continue
        lits = [c for _, _, c in _string_spans(path.read_text(encoding="utf-8", errors="ignore")) if CJK.search(c)]
        seen: dict[str, int] = {}
        for literal, count, category, reason in entries:
            seen[literal] = seen.get(literal, 0) + 1
            if seen[literal] > 1:
                problems.append(f"duplicate allowlist literal: {rel}: {literal!r}")
            if not CJK.search(literal):
                problems.append(f"allowlist literal has no CJK: {rel}: {literal!r}")
            if not isinstance(count, int) or count < 1:
                problems.append(f"allowlist count must be >= 1: {rel}: {literal!r}")
            elif lits.count(literal) < count:
                problems.append(f"stale allowlist entry ({lits.count(literal)} < {count} live): {rel}: {literal!r}")
            if not str(category).strip() or not str(reason).strip():
                problems.append(f"allowlist entry needs category and reason: {rel}: {literal!r}")
    return problems


def _string_spans(text: str):
    """Yield (start, end, content) for C# string literals outside comments.

    Handles regular/verbatim/interpolated/raw string literals. Interpolation
    expressions are replaced by "{...}" in the yielded content (their nested
    literals are counted separately by the main scan when they contain CJK).
    """
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c == "'":
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == "'":
                    i += 1
                    break
                i += 1
        elif c in "$@\"":
            j = i
            interp = False
            verb = False
            while j < n and text[j] in "$@":
                if text[j] == "$":
                    interp = True
                if text[j] == "@":
                    verb = True
                j += 1
            if j >= n or text[j] != '"':
                i += 1
                continue
            k = j
            while k < n and text[k] == '"':
                k += 1
            q = k - j
            if q >= 3:
                pos = text.find('"' * q, k)
                end = (pos + q) if pos >= 0 else n
                content = text[k:pos] if pos >= 0 else text[k:]
                yield (i, end, content)
                i = end
                continue
            buf = []
            i = j + 1
            while i < n:
                ch = text[i]
                if verb:
                    if ch == '"' and i + 1 < n and text[i + 1] == '"':
                        buf.append('"')
                        i += 2
                        continue
                    if ch == '"':
                        i += 1
                        break
                    buf.append(ch)
                    i += 1
                else:
                    if ch == "\\" and i + 1 < n:
                        buf.append(text[i:i + 2])
                        i += 2
                        continue
                    if interp and ch == "{" and i + 1 < n and text[i + 1] == "{":
                        buf.append("{{")
                        i += 2
                        continue
                    if interp and ch == "}" and i + 1 < n and text[i + 1] == "}":
                        buf.append("}}")
                        i += 2
                        continue
                    if interp and ch == "{":
                        depth = 1
                        i += 1
                        while i < n and depth > 0:
                            cc = text[i]
                            if cc == "{":
                                depth += 1
                            elif cc == "}":
                                depth -= 1
                            elif cc == '"':
                                i += 1
                                while i < n:
                                    if text[i] == "\\":
                                        i += 2
                                        continue
                                    if text[i] == '"':
                                        break
                                    i += 1
                            i += 1
                        buf.append("{...}")
                        continue
                    if ch == '"':
                        i += 1
                        break
                    buf.append(ch)
                    i += 1
            yield (j, i, "".join(buf))
        else:
            i += 1


def _scan_source() -> dict:
    files = sorted(
        p for p in SRC.rglob("*.cs")
        if not any(part in ("bin", "obj") for part in p.relative_to(SRC).parts)
    )
    residual = {}
    total_literals = 0
    total_chars = 0
    allowlisted_literals = 0
    allowlisted_chars = 0
    for p in files:
        text = p.read_text(encoding="utf-8", errors="ignore")
        rel = p.relative_to(SRC).as_posix()
        allowance = _allowlist_counts(rel)
        lits = []
        for c in (c for _, _, c in _string_spans(text) if CJK.search(c)):
            if allowance.get(c, 0) > 0:
                allowance[c] -= 1
                allowlisted_literals += 1
                allowlisted_chars += len(CJK.findall(c))
                continue
            lits.append(c)
        if not lits:
            continue
        chars = sum(len(CJK.findall(c)) for c in lits)
        residual[rel] = {"literals": len(lits), "chars": chars}
        total_literals += len(lits)
        total_chars += chars
    return {
        "files_scanned": len(files),
        "cjk_literals": total_literals,
        "cjk_chars": total_chars,
        "allowlisted_literals": allowlisted_literals,
        "allowlisted_chars": allowlisted_chars,
        "residual_files": residual,
    }


def scan() -> dict:
    untagged = []
    for p in sorted(PAGES.glob("*.xaml")):
        root = ET.fromstring(p.read_text(encoding="utf-8"))
        for el in root.iter():
            has_uid = any(k.split("}")[-1] == "Uid" for k in el.attrib)
            for k, v in el.attrib.items():
                name = k.split("}")[-1]
                visible = name in VISIBLE or name.endswith(".ToolTip")
                if visible and CJK.search(v) and not has_uid:
                    untagged.append(f"{p.name}:{el.tag.split('}')[-1]}:{name}")
    literals = 0
    for p in sorted(PAGES.glob("*.xaml.cs")):
        literals += sum(1 for _, _, c in _string_spans(p.read_text(encoding="utf-8", errors="ignore")) if CJK.search(c))
    source = _scan_source()
    return {
        "schema": "nf-windows-i18n-lint-baseline/2",
        "xaml_untagged": untagged,
        "cjk_code_literals": literals,
        "source": source,
    }


def _baseline_source(base: dict) -> dict:
    src = base.get("source")
    if src is None:
        # Legacy schema-1 baseline: no source surface tracking yet.
        return {"files_scanned": 0, "cjk_literals": 10 ** 9, "cjk_chars": 10 ** 9, "residual_files": {}}
    return src


def _diff(cur: dict, base: dict) -> tuple[list[str], list[dict], int]:
    cur_files = cur["source"]["residual_files"]
    base_files = _baseline_source(base)["residual_files"]
    regressions = []
    for name, c in cur_files.items():
        b = base_files.get(name)
        if b is None:
            regressions.append(name)
        elif c["literals"] > b["literals"] or c["chars"] > b["chars"]:
            regressions.append(name)
    residual = [
        {"path": name, "literals": c["literals"], "chars": c["chars"]}
        for name, c in cur_files.items()
    ]
    residual.sort(key=lambda r: (-r["literals"], r["path"]))
    return sorted(regressions), residual, sum(c["literals"] for c in cur_files.values())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    cur = scan()
    if a.write:
        atomic_write.write_text(BASELINE, json.dumps(cur, ensure_ascii=False, indent=2) + "\n")
        src = cur["source"]
        print(json.dumps({
            "ok": True,
            "xaml_untagged": len(cur["xaml_untagged"]),
            "cjk_code_literals": cur["cjk_code_literals"],
            "source_files_scanned": src["files_scanned"],
            "source_cjk_literals": src["cjk_literals"],
            "source_cjk_chars": src["cjk_chars"],
            "source_residual_files": len(src["residual_files"]),
            "source_allowlisted_literals": src.get("allowlisted_literals", 0),
            "source_allowlisted_chars": src.get("allowlisted_chars", 0),
        }, ensure_ascii=False))
        return 0
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    base_src = _baseline_source(base)
    regressions, residual, total = _diff(cur, base)
    allowlist_problems = _allowlist_problems()
    ok = (
        not cur["xaml_untagged"]
        and cur["cjk_code_literals"] <= base.get("cjk_code_literals", 0)
        and not regressions
        and total <= base_src["cjk_literals"]
        and not allowlist_problems
    )
    summary = {
        "ok": ok,
        "xaml_untagged": len(cur["xaml_untagged"]),
        "cjk_code_literals": cur["cjk_code_literals"],
        "source_files_scanned": cur["source"]["files_scanned"],
        "source_cjk_literals": total,
        "source_cjk_chars": cur["source"]["cjk_chars"],
        "source_residual_files": len(residual),
        "source_allowlisted_literals": cur["source"].get("allowlisted_literals", 0),
        "source_allowlisted_chars": cur["source"].get("allowlisted_chars", 0),
        "baseline_source_cjk_literals": base_src["cjk_literals"],
        "baseline_source_cjk_chars": base_src["cjk_chars"],
        "baseline_source_residual_files": len(base_src["residual_files"]),
        "regressed_files": regressions,
        "allowlist_problems": allowlist_problems,
        "residual_files": residual,
    }
    print(json.dumps(summary, ensure_ascii=False))
    if a.check and not ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
