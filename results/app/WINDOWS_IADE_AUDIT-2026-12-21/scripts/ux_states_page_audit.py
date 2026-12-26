#!/usr/bin/env python3
"""UX P0-5/P0-6 audit: every Pages/*.xaml H1, buttons, primary-CTA candidates, state surfaces."""
from __future__ import annotations
import json, re, sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"
X_NS = "{http://schemas.microsoft.com/winfx/2006/xaml}"
TERM = re.compile(r"V6-\d+|nf-[a-z0-9-]+|digest|schema|next[-_]action[-_]id", re.I)
ACCENT = "AccentButtonStyle"
STYLE_HINT = re.compile(r"(Accent|Primary|DefaultButton)", re.I)


def is_h1(el):
    if el.tag.split("}")[-1] not in ("TextBlock", "RichTextBlock"):
        return False
    return "TitleTextBlockStyle" in (el.get("Style") or "") or el.get("AutomationProperties.HeadingLevel") == "Level1"


def content_of(el):
    for prop in ("Text", "Content", "Header"):
        v = el.get(prop)
        if v is not None:
            return v
    return ""


def audit_page(path):
    root = ET.parse(path).getroot()
    h1 = []
    buttons = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if is_h1(el):
            h1.append(content_of(el))
        if tag in ("Button", "HyperlinkButton", "ToggleButton", "SplitButton", "DropDownButton"):
            buttons.append({
                "tag": tag,
                "text": content_of(el),
                "name": el.get(f"{X_NS}Name") or "",
                "style": el.get("Style") or "",
                "accent": ACCENT in (el.get("Style") or "") or STYLE_HINT.search(el.get("Style") or "") is not None,
                "click": el.get("Click") or "",
            })
    text = path.read_text(encoding="utf-8", errors="ignore")
    empty_names = sorted(set(re.findall(r'x:Name="([^"]*(?:Empty|empty|NoData|State|state)[^"]*)"', text)))
    has_progress = "ProgressRing" in text or "LoadingState" in text
    return {
        "page": path.stem,
        "h1": h1,
        "h1_terms": [h for h in h1 if TERM.search(h)],
        "buttons": buttons,
        "button_count": len(buttons),
        "accent_candidates": [b["text"] for b in buttons if b["accent"]],
        "empty_names": empty_names,
        "has_progress": has_progress,
    }


def main():
    rows = [audit_page(p) for p in sorted(PAGES.glob("*.xaml"))]
    out_md = []
    out_md.append("# Windows IADE 逐页 H1 / 主 CTA / 状态面审计（2026-12-26 复跑）\n")
    out_md.append("> 生成脚本：\`results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/ux_states_page_audit.py\`；可复跑：\`python <script> --write\`。只读扫描 \`app/windows/src/NFStudio.App/Pages/*.xaml\`。\n")
    out_md.append("## 汇总\n")
    out_md.append(f"- 页面数：{len(rows)}")
    out_md.append(f"- 有 TitleTextBlockStyle / HeadingLevel=Level1 H1 的页面：{sum(1 for r in rows if r['h1'])}")
    out_md.append(f"- H1 含内部术语（V6-/nf-/digest/schema/next_action_id）的页面：{sum(1 for r in rows if r['h1_terms'])}")
    out_md.append(f"- 有 AccentButtonStyle（主色主 CTA 候选）的页面：{sum(1 for r in rows if r['accent_candidates'])}")
    out_md.append(f"- 按钮数 >= 2 的页面：{sum(1 for r in rows if r['button_count'] >= 2)}；按钮总数：{sum(r['button_count'] for r in rows)}")
    out_md.append(f"- 有 ProgressRing/加载命名锚点的页面：{sum(1 for r in rows if r['has_progress'])}；有 Empty*/State* 命名锚点的页面：{sum(1 for r in rows if r['empty_names'])}")
    out_md.append("")
    out_md.append("## 逐页（H1 / 按钮数 / 主 CTA 候选 / 状态锚点）\n")
    out_md.append("| 页面 | H1（用户看到的标题） | 按钮数 | Accent 主 CTA 候选 | 空状态/加载命名锚点 | H1 含内部术语 |")
    out_md.append("|---|---|---:|---|---|---|")
    for r in rows:
        h1 = " / ".join(x.replace("|", "\\|") for x in r["h1"]) or "（无 Title H1）"
        acc = " / ".join(x.replace("|", "\\|") for x in r["accent_candidates"]) or "—"
        names = " / ".join(r["empty_names"][:5]) or "—"
        terms = "是" if r["h1_terms"] else ""
        out_md.append(f"| {r['page']} | {h1} | {r['button_count']} | {acc} | {names} | {terms} |")
    out_md.append("")
    out_md.append("## 待办口径\n")
    out_md.append("- 本审计只记录现状，不改任何页面。第一批修正在 SUBAGENT-UX-STATES-REPORT.md 列明。")
    out_md.append("- H1 用户语言规则：不含 V6-xx / nf-* / digest / schema / next-action-id（UX review §4.2）。")
    out_md.append("- 每页只允许 1 个主色实心主 CTA；其余用 Secondary/Ghost。")
    md = "\n".join(out_md) + "\n"
    if "--write" in sys.argv:
        target = ROOT / "results/app/WINDOWS_IADE_AUDIT-2026-12-21/UX-P0-5-P0-6-PAGE-AUDIT.md"
        target.write_text(md, encoding="utf-8")
        print("wrote " + str(target))
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
