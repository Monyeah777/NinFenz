"""UX P0-1 静态设计门：用户可见的 H1 标题 / 按钮 / 复选项 / 纯字面 StatusText 不得含内部术语。

依据 results/app/WINDOWS_IADE_UX_REVIEW-2026-12-22.md §4.2 硬规则与 §5 P0-1：
  - V6-xx / nf-* / digest / schema / next-action-id 不得出现在 H1（TitleTextBlockStyle / Level1）、
    按钮与复选项的可见文案、标题的读屏名称，以及纯字面的状态提示；
  - 其余页面正文与动态状态行里保留的证据文本按棘轮只许下降（不允许新增内部术语）。

本门不修改任何基线文件；三项预算已收紧为 0：用户可见文案、读屏名与 *StatusText 字面量都不再允许内部术语。
技术证据仍在可折叠 EvidenceDrawer 中可查看（不是删除证据）。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
X_NS = "{http://schemas.microsoft.com/winfx/2006/xaml}"

INNER_TERM = re.compile(r"V6-\d+|nf-[a-z0-9-]+|digest|schema|next[-_]action[-_]id", re.I)
VISIBLE_TEXT_PROPS = ("Text", "Content", "Header", "PlaceholderText", "ToolTipService.ToolTip", "ToolTip")
TITLE_STYLE_MARKER = "TitleTextBlockStyle"
LABEL_TAGS = {"Button", "CheckBox", "RadioButton", "ToggleSwitch"}

# 2026-12-26 UX P0-1 收口：三项预算全部收紧为 0（只许更严，不再调松）。
VISIBLE_TEXT_TERM_BUDGET = 0  # Pages/*.xaml 的 Text/Content/Header/PlaceholderText/ToolTip 含术语的属性数
AUTOMATION_NAME_TERM_BUDGET = 0  # Pages/*.xaml 的 AutomationProperties.Name 含术语的属性数
STATUS_TERM_LITERAL_BUDGET = 0  # Pages/*.xaml.cs 的 *StatusText.Text 赋值里含术语的字符串字面量片段数


def _is_static(value: str | None) -> bool:
    return bool(value) and not value.startswith("{")


def _resw(lang: str) -> dict[str, str]:
    tree = ET.parse(APP / "Strings" / lang / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def _pages() -> list[Path]:
    return sorted(PAGES.glob("*.xaml"))


def _is_title(el: ET.Element) -> bool:
    return TITLE_STYLE_MARKER in (el.get("Style") or "") or el.get("AutomationProperties.HeadingLevel") == "Level1"


def _title_elements() -> list[tuple[str, ET.Element]]:
    return [(p.name, el) for p in _pages() for el in ET.parse(p).getroot().iter() if _is_title(el)]


def _static_titles() -> list[tuple[str, str, str, str]]:
    """(page, uid, prop, text) for every static title text/name value."""
    rows: list[tuple[str, str, str, str]] = []
    for page, el in _title_elements():
        uid = el.get(f"{X_NS}Uid") or ""
        for prop in ("Text", "AutomationProperties.Name"):
            value = el.get(prop)
            if _is_static(value):
                rows.append((page, uid, prop, value or ""))
    return rows


def _static_labels() -> list[tuple[str, str, str, str]]:
    """(page, uid, prop, text) for every visible button / checkbox-like label."""
    rows: list[tuple[str, str, str, str]] = []
    for p in _pages():
        for el in ET.parse(p).getroot().iter():
            if el.tag.split("}")[-1] not in LABEL_TAGS:
                continue
            uid = el.get(f"{X_NS}Uid") or ""
            for prop in ("Content", "Header"):
                value = el.get(prop)
                if _is_static(value):
                    rows.append((p.name, uid, prop, value or ""))
    return rows


def _xaml_term_attrs() -> list[tuple[str, str, str, str]]:
    """(page, prop, value, element tag) for visible attrs and AutomationProperties.Name containing a term."""
    rows: list[tuple[str, str, str, str]] = []
    for p in _pages():
        for el in ET.parse(p).getroot().iter():
            tag = el.tag.split("}")[-1]
            for k, v in el.attrib.items():
                name = k.split("}")[-1]
                if name in VISIBLE_TEXT_PROPS and INNER_TERM.search(v):
                    rows.append((p.name, name, v, tag))
                if name == "AutomationProperties.Name" and INNER_TERM.search(v):
                    rows.append((p.name, name, v, tag))
    return rows


_STATUS_ASSIGN = re.compile(r"(\w*StatusText)\s*\.\s*Text\s*=")
_STRING_LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


def _status_assignments(text: str):
    """Yield (control, expr, line) for every *StatusText.Text = ...; assignment."""
    for m in _STATUS_ASSIGN.finditer(text):
        i = m.end()
        depth = 0
        in_str = False
        esc = False
        while i < len(text):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c in "([{":
                    depth += 1
                elif c in ")]}":
                    if depth == 0:
                        break
                    depth -= 1
                elif c == ";" and depth == 0:
                    break
            i += 1
        yield m.group(1), text[m.end():i], text[:m.start()].count("\n") + 1


def _is_pure_literal(expr: str) -> bool:
    """True when the whole expression is a string literal (optionally a ternary of two literals)."""
    masked = _STRING_LITERAL.sub("S", expr).strip()
    return re.fullmatch(r"S(?:\s*\?\s*S\s*:\s*S)?", masked) is not None


def _status_term_literals(text: str) -> list[tuple[int, str, str]]:
    """(line, control, literal) for StatusText literals containing an internal term."""
    out: list[tuple[int, str, str]] = []
    for control, expr, line in _status_assignments(text):
        for lit in _STRING_LITERAL.findall(expr):
            if INNER_TERM.search(lit):
                out.append((line, control, lit))
    return out


def _pure_literal_status_violations(text: str) -> list[tuple[int, str, str]]:
    out: list[tuple[int, str, str]] = []
    for control, expr, line in _status_assignments(text):
        if _is_pure_literal(expr) and INNER_TERM.search(expr):
            out.append((line, control, expr.strip()[:120]))
    return out


def test_page_titles_have_no_internal_terms() -> None:
    """H1（TitleTextBlockStyle / HeadingLevel=Level1）与标题读屏名：零内部术语，zh/en 资源同样干净。"""
    titles = _title_elements()
    assert len(titles) >= 60, f"标题门找不到 TitleTextBlockStyle/Level1 标题（只找到 {len(titles)} 个）"
    zh, en = _resw("zh-CN"), _resw("en-US")
    bad: list[str] = []
    for page, uid, prop, value in _static_titles():
        if INNER_TERM.search(value):
            bad.append(f"{page}:{prop}={value[:80]}")
        if prop == "Text" and uid:
            for lang, res in (("zh-CN", zh), ("en-US", en)):
                rv = res.get(f"{uid}.Text", "")
                if not rv or INNER_TERM.search(rv):
                    bad.append(f"{page}:{uid}.Text[{lang}]={rv[:80]}")
    assert not bad, "H1/标题读屏名仍含内部术语：" + " | ".join(bad[:6])


def test_buttons_and_checkboxes_have_no_internal_terms() -> None:
    """按钮与复选项的静态可见文案（Content/Header）及 zh/en 资源：零内部术语。"""
    labels = _static_labels()
    assert sum(1 for p in _pages() for el in ET.parse(p).getroot().iter() if el.tag.split("}")[-1] == "Button") >= 600
    zh, en = _resw("zh-CN"), _resw("en-US")
    bad: list[str] = []
    for page, uid, prop, value in labels:
        if INNER_TERM.search(value):
            bad.append(f"{page}:{prop}={value[:80]}")
        if uid:
            for lang, res in (("zh-CN", zh), ("en-US", en)):
                rv = res.get(f"{uid}.{prop}", "")
                if rv and INNER_TERM.search(rv):
                    bad.append(f"{page}:{uid}.{prop}[{lang}]={rv[:80]}")
    assert not bad, "按钮/复选项文案仍含内部术语：" + " | ".join(bad[:6])


def test_pure_literal_status_text_has_no_internal_terms() -> None:
    """纯字面的 *StatusText.Text 提示必须是用户语言：零 V6/nf-/digest/schema/next-action-id。"""
    bad: list[str] = []
    for p in sorted(PAGES.glob("*.xaml.cs")):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for line, control, expr in _pure_literal_status_violations(text):
            bad.append(f"{p.name}:{line}:{control}={expr}")
    assert not bad, "纯字面 StatusText 仍含内部术语：" + " | ".join(bad[:8])


def test_remaining_visible_terms_are_ratchet_only_down() -> None:
    """剩余证据面也只许为零：可见属性 0、读屏名 0、动态状态字面量 0。"""
    attrs = _xaml_term_attrs()
    visible = [r for r in attrs if r[1] in VISIBLE_TEXT_PROPS]
    automations = [r for r in attrs if r[1] == "AutomationProperties.Name"]
    assert len(visible) <= VISIBLE_TEXT_TERM_BUDGET, (
        f"Pages/*.xaml 可见文案内部术语涨到 {len(visible)}（上限 {VISIBLE_TEXT_TERM_BUDGET}）："
        + " | ".join(f"{p}:{prop}={v[:50]}" for p, prop, v, _ in visible[:6]),
    )
    assert len(automations) <= AUTOMATION_NAME_TERM_BUDGET, (
        f"Pages/*.xaml 读屏名内部术语涨到 {len(automations)}（上限 {AUTOMATION_NAME_TERM_BUDGET}）："
        + " | ".join(f"{p}:{v[:50]}" for p, _, v, _ in automations[:6]),
    )
    fragments = 0
    for p in sorted(PAGES.glob("*.xaml.cs")):
        fragments += len(_status_term_literals(p.read_text(encoding="utf-8", errors="ignore")))
    assert fragments <= STATUS_TERM_LITERAL_BUDGET, (
        f"*StatusText 动态字面量内部术语片段涨到 {fragments}（上限 {STATUS_TERM_LITERAL_BUDGET}）",
    )


def test_gate_counterexamples_are_red() -> None:
    """反例自测：每类违规样本必须被本门的判定函数抓出，干净样本放行。"""
    for bad in ("装配视图（V6-62 · nf-assembly-view/1）", "查看摘要 digest", "预览 schema", "next-action-id"):
        assert INNER_TERM.search(bad), f"术语正则漏掉：{bad}"
    assert not INNER_TERM.search("装配视图：一屏看全输入、做法、运行、产物与交付")
    dirty_cs = 'StatusText.Text = "报告保存失败（NF-AB-001）见 schema_digest";'
    assert _status_term_literals(dirty_cs), "动态状态行的内部术语没被抓到"
    assert _pure_literal_status_violations(dirty_cs), "纯字面状态文案的内部术语没被抓到"
    clean_cs = 'StatusText.Text = "报告保存完成：可点「复核报告」确认报告是否仍然有效。";'
    assert not _status_term_literals(clean_cs) and not _pure_literal_status_violations(clean_cs)
    mixed_cs = 'StatusText.Text = "已保存：" + path + " · report_digest=" + d;'
    assert _status_term_literals(mixed_cs) and not _pure_literal_status_violations(mixed_cs)
    other_cs = 'ErrorText.Text = "V6-01 / digest";'
    assert not _status_term_literals(other_cs), "只检查 *StatusText，不误伤错误区证据文本"

def test_evidence_drawer_is_collapsible_and_keeps_evidence_reachable() -> None:
    """P0-1：清掉的状态证据放入共享可折叠 EvidenceDrawer，可展开、可选择、可复制（不是删除证据）。"""
    drawer = APP / "Controls" / "EvidenceDrawer.xaml"
    drawer_code = APP / "Controls" / "EvidenceDrawer.xaml.cs"
    assert drawer.is_file() and drawer_code.is_file()
    root = ET.parse(drawer).getroot()
    expander = next(el for el in root.iter() if el.tag.split("}")[-1] == "Expander")
    assert expander.get(f"{X_NS}Uid"), "EvidenceDrawer 的开关标题必须走 x:Uid 资源"
    assert expander.get("Header"), "EvidenceDrawer 必须有可读的开关标题"
    assert (expander.get("IsExpanded") or "false").lower() != "true", "EvidenceDrawer 默认必须折叠"
    texts = [el for el in expander.iter() if el.tag.split("}")[-1] == "TextBlock"]
    assert any(el.get(f"{X_NS}Name") == "EvidenceText" and el.get("IsTextSelectionEnabled") == "True" for el in texts), \
        "EvidenceDrawer 的证据文本必须可选中复制"
    src = drawer_code.read_text(encoding="utf-8", errors="ignore")
    for token in (
        "Show(string evidence)",
        "_evidence = evidence ?? string.Empty;",
        "EvidenceText.Text = _evidence;",
        "Drawer.IsExpanded = false;",
        "Visibility = has ? Visibility.Visible : Visibility.Collapsed;",
        "Clipboard.SetContent(package);",
        "UxCode_EvidenceDrawer_Copied",
    ):
        assert token in src, f"EvidenceDrawer 契约缺 {token!r}"
    kept_terms = {
        "ComboWorkbenchPage": ("selection_digest=", "combo_digest=", "package_digest="),
        "ConsistencyPage": ("report_digest=",),
        "DomainPackWizardPage": ("tree_digest=",),
        "ObjectModelerPage": ("schema_digest=", "instance_digest="),
        "QaPage": ("map_digest=", "set_digest="),
        "RecordingPage": ("recording_digest=",),
    }
    for stem, tokens in kept_terms.items():
        page_xaml = (PAGES / f"{stem}.xaml").read_text(encoding="utf-8")
        page_code = (PAGES / f"{stem}.xaml.cs").read_text(encoding="utf-8", errors="ignore")
        assert '<controls:EvidenceDrawer x:Name="EvidenceDrawer" />' in page_xaml, f"{stem} 未接入 EvidenceDrawer"
        assert "EvidenceDrawer.Show(" in page_code, f"{stem} 没有把证据交给抽屉"
        for token in tokens:
            assert token in page_code, f"{stem} 删除了证据 {token!r}，应保留在抽屉中"