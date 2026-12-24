"""UX P1-3 无障碍静态门：全 Tab 顺序 / 焦点陷阱 / 读屏标题 H1→H2 真实 / 对比度审计。

依据 results/app/WINDOWS_IADE_UX_REVIEW-2026-12-22.md §6 P1「无障碍」：
  - 读屏标题层级：82 个 Page 每个恰好一个真实 H1（TitleTextBlockStyle + HeadingLevel=Level1）；
    小节标题（SubtitleTextBlockStyle 或 FontWeight=Bold 的静态小节标题，LiveSetting 状态行除外）必须是
    HeadingLevel=Level2；每页文档序不能跳级、只能有一个 H1；
  - 全 Tab 顺序：声明了显式 TabIndex 的 Page，其全部交互控件都必须有唯一、非负、随文档序严格递增的
    TabIndex（没有显式 TabIndex 的 Page 走默认文档序）；代码里动态创建的按钮不得与静态 TabIndex 撞号；
  - 焦点陷阱：主窗两个自绘覆盖层（专家工作台 / 全局搜索）用 PreviewKeyDown 捕获 Tab / Shift+Tab，
    把焦点回卷到覆盖层边界；关闭/Esc 时把焦点还给打开者；Core 的纯策略 FocusTrapPolicy 有单测；
  - 对比度：Workbench 调色板 7 对 + 主窗壳层硬编码深色面（#111820 等）上的文字 ≥ WCAG AA 4.5:1；
    硬编码深色背景若依赖主题前景色，必须 RequestedTheme="Dark"（本轮修 NavHost 在浅色主题下
    主题文字刷落到 #111820 深底上的低对比）；
  - 可访问名称：每个交互控件必须有 AutomationProperties.Name / Content / Header，或代码里 SetName/赋 Content。

只读 Pages/*.xaml、MainWindow*.xaml、MainWindow*.cs、Core/AccessibilitySemantics.cs；不改任何 baseline/threshold。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
X_NS = "{http://schemas.microsoft.com/winfx/2006/xaml}"
PAGE_COUNT = 82

INTERACTIVE_TAGS = {
    "Button", "HyperlinkButton", "RepeatButton", "ToggleButton", "CheckBox", "RadioButton",
    "ComboBox", "TextBox", "PasswordBox", "RichEditBox", "NumberBox", "Slider", "ToggleSwitch",
    "AutoSuggestBox", "ListView", "ListBox", "GridView", "DatePicker", "TimePicker",
    "CalendarDatePicker", "RatingControl", "Expander", "SplitButton", "DropDownButton",
    "AppBarButton", "MenuFlyoutItem",
}
TEXT_BEARING_TAGS = {
    "TextBlock", "TextBox", "RichEditBox", "Button", "HyperlinkButton", "CheckBox", "RadioButton",
    "ComboBox", "AutoSuggestBox", "ListView", "ListBox", "NumberBox", "Slider", "ToggleSwitch",
    "PasswordBox", "RepeatButton", "ToggleButton",
}
HEADING_LEVELS = {"Level1": 1, "Level2": 2, "Level3": 3, "Level4": 4, "Level5": 5, "Level6": 6}
NAMED_COLORS = {"White": "FFFFFF", "Black": "000000"}

WB_PAIRS = [
    ("WbText", "WbSurface"), ("WbSecondary", "WbSurface"),
    ("WbText", "WbSurfaceCard"), ("WbSecondary", "WbSurfaceCard"),
    ("WbText", "WbSurfaceVariant"), ("WbSecondary", "WbSurfaceVariant"),
    ("WbInkText", "WbInk"),
]


def _pages() -> list[Path]:
    return sorted(PAGES.glob("*.xaml"))


def _local(el: ET.Element) -> str:
    return el.tag.split("}")[-1] if isinstance(el.tag, str) else ""


def _static_text(el: ET.Element) -> bool:
    text = el.get("Text") or ""
    return bool(text) and not text.startswith("{")


# ---------------------------------------------------------------- 读屏标题层级

def _is_section_heading_candidate(el: ET.Element) -> bool:
    """Subtitle 样式或显式 Bold 的静态小节标题（LiveSetting 状态行不算标题）。"""
    if _local(el) != "TextBlock":
        return False
    style = el.get("Style") or ""
    if "TitleTextBlockStyle" in style:
        return False
    if "SubtitleTextBlockStyle" in style:
        return True
    if (el.get("FontWeight") or "") != "Bold":
        return False
    if el.get("AutomationProperties.LiveSetting") is not None:
        return False
    return bool(el.get(X_NS + "Uid")) or _static_text(el)


def _outline_problems(levels: list[int]) -> list[str]:
    """文档序标题级别：从 H1 开始、不跳级、只有一个 H1。"""
    problems: list[str] = []
    if not levels:
        return problems
    if levels[0] != 1:
        problems.append("first heading is not H1")
    h1 = sum(1 for x in levels if x == 1)
    if h1 != 1:
        problems.append("expected exactly one H1, got " + str(h1))
    for i, level in enumerate(levels):
        if level < 1 or level > 9:
            problems.append(f"heading level out of range at {i}: {level}")
        elif i and level > levels[i - 1] + 1:
            problems.append(f"heading skipped at {i}: {levels[i - 1]}->{level}")
    return problems


def test_every_page_has_exactly_one_real_h1() -> None:
    pages = _pages()
    assert len(pages) == PAGE_COUNT, f"Pages 数变了：{len(pages)}"
    bad: list[str] = []
    total = 0
    for p in pages:
        root = ET.parse(p).getroot()
        titles = [e for e in root.iter() if "TitleTextBlockStyle" in (e.get("Style") or "")]
        h1 = [e for e in root.iter() if e.get("AutomationProperties.HeadingLevel") == "Level1"]
        total += len(h1)
        if len(titles) != 1:
            bad.append(f"{p.name}: TitleTextBlockStyle={len(titles)}")
        if len(h1) != 1:
            bad.append(f"{p.name}: Level1={len(h1)}")
        elif "TitleTextBlockStyle" not in (h1[0].get("Style") or ""):
            bad.append(f"{p.name}: Level1 不是 PageHeader(TitleTextBlockStyle)")
    assert total == PAGE_COUNT, f"真实 H1 数 {total} != {PAGE_COUNT}"
    assert not bad, "真实 H1 违规：" + " | ".join(bad[:10])


def test_section_headings_are_real_h2_and_outline_never_skips() -> None:
    candidates = 0
    h2 = 0
    pages_with_h2 = 0
    bad: list[str] = []
    for p in _pages():
        root = ET.parse(p).getroot()
        levels: list[int] = []
        page_h2 = 0
        for el in root.iter():
            raw = el.get("AutomationProperties.HeadingLevel")
            if raw is not None:
                if raw not in HEADING_LEVELS:
                    bad.append(f"{p.name}: 未知 HeadingLevel={raw}")
                    continue
                levels.append(HEADING_LEVELS[raw])
                if raw == "Level2":
                    h2 += 1
                    page_h2 += 1
                    if _local(el) != "TextBlock":
                        bad.append(f"{p.name}: Level2 不是 TextBlock")
                if raw == "Level1" and _local(el) != "TextBlock":
                    bad.append(f"{p.name}: Level1 不是 TextBlock")
            if _is_section_heading_candidate(el):
                candidates += 1
                if raw != "Level2":
                    label = str(el.get("Text") or "")[:40]
                    bad.append(f"{p.name}: 小节标题未标 Level2: {label}")
        pages_with_h2 += 1 if page_h2 else 0
        problems = _outline_problems(levels)
        if problems:
            bad.append(f"{p.name}: {problems[0]}")
    assert candidates >= 230, f"小节标题候选过少（防空跑）：{candidates}"
    assert h2 >= candidates, f"Level2={h2} 小于候选 {candidates}"
    assert pages_with_h2 >= 50, f"有 H2 的页面过少：{pages_with_h2}"
    assert not bad, "H1→H2 真实层级违规：" + " | ".join(bad[:10])


# ---------------------------------------------------------------- 全 Tab 顺序

def _interactive(root: ET.Element) -> list[ET.Element]:
    return [el for el in root.iter() if _local(el) in INTERACTIVE_TAGS]


def _tab_issues(root: ET.Element) -> list[str]:
    controls = _interactive(root)
    tabbed = [el for el in controls if el.get("TabIndex") is not None]
    if not tabbed:
        return []
    issues: list[str] = []
    if len(tabbed) != len(controls):
        missing = [(_local(e) + ":" + (e.get(X_NS + "Name") or "?")) for e in controls if e.get("TabIndex") is None]
        issues.append("交互控件混合显式/默认 TabIndex，缺：" + ",".join(missing[:4]))
    values: list[int] = []
    for el in tabbed:
        try:
            values.append(int(el.get("TabIndex") or ""))
        except ValueError:
            issues.append("非整数 TabIndex=" + str(el.get("TabIndex")))
    if any(v < 0 for v in values):
        issues.append("负 TabIndex")
    if len(set(values)) != len(values):
        issues.append("重复 TabIndex")
    if any(b <= a for a, b in zip(values, values[1:])):
        issues.append("TabIndex 未随文档序严格递增（焦点跳序）")
    return issues


def test_explicit_tabindex_is_complete_unique_and_follows_document_order() -> None:
    explicit_pages: list[str] = []
    total = 0
    bad: list[str] = []
    for p in _pages():
        root = ET.parse(p).getroot()
        tabbed = [e for e in _interactive(root) if e.get("TabIndex") is not None]
        if not tabbed:
            continue
        explicit_pages.append(p.name)
        total += len(tabbed)
        issues = _tab_issues(root)
        if issues:
            bad.append(p.name + ": " + issues[0])
    assert len(explicit_pages) >= 27, f"显式 TabIndex 页过少：{len(explicit_pages)}"
    assert total >= 540, f"显式 TabIndex 过少：{total}"
    assert not bad, "Tab 顺序违规：" + " | ".join(bad[:10])


DYNAMIC_TAB = re.compile(r"\bTabIndex\s*=\s*(\d+)\s*(\+\s*\w+\+\+)?")


def test_code_created_tabindex_does_not_collide_with_static_page_indices() -> None:
    bad: list[str] = []
    matches = 0
    for p in _pages():
        root = ET.parse(p).getroot()
        static_values = {int(e.get("TabIndex")) for e in _interactive(root) if e.get("TabIndex") is not None}
        code_files = sorted(PAGES.glob(p.stem + "*.cs"))
        for c in code_files:
            text = c.read_text(encoding="utf-8", errors="ignore")
            for m in DYNAMIC_TAB.finditer(text):
                matches += 1
                base = int(m.group(1))
                if base in static_values:
                    bad.append(f"{c.name}: 动态 TabIndex 基值 {base} 与静态 TabIndex 撞号")
                elif static_values and base <= max(static_values):
                    bad.append(f"{c.name}: 动态 TabIndex 基值 {base} 未排在静态最大值 {max(static_values)} 之后")
    assert matches >= 1, "找不到动态 TabIndex 创建点（FormPreview 分页导航）"
    assert not bad, "动态 TabIndex 撞号：" + " | ".join(bad[:6])
    form = (PAGES / "FormPreviewPage.xaml.cs").read_text(encoding="utf-8")
    assert "TabIndex = 15 + pageNavIndex++" in form, "分页导航每个按钮必须拿到不同 TabIndex"


# ---------------------------------------------------------------- 焦点陷阱（自绘覆盖层）

def test_custom_overlays_trap_tab_and_restore_focus_to_the_opener() -> None:
    root = ET.parse(APP / "MainWindow.xaml").getroot()
    by_name = {el.get(X_NS + "Name"): el for el in root.iter() if el.get(X_NS + "Name")}
    for name, esc_handler in (("ExpertWorkbenchPanel", "OnExpertWorkbenchKeyDown"), ("CommandSearchOverlay", "OnGlobalSearchKeyDown")):
        el = by_name.get(name)
        assert el is not None, f"MainWindow.xaml 缺覆盖层 {name}"
        assert el.get("Visibility") == "Collapsed", f"{name} 初始必须隐藏"
        assert el.get("PreviewKeyDown") == "OnOverlayPreviewKeyDown", f"{name} 未接 Tab 焦点陷阱"
        assert el.get("KeyDown") == esc_handler, f"{name} 的 Esc 既有语义被改"
    nav = (APP / "MainWindow.Navigation.cs").read_text(encoding="utf-8")
    for token in (
        "private void OnOverlayPreviewKeyDown(object sender, KeyRoutedEventArgs e)",
        "FocusTrapPolicy.ShouldEnterScope(",
        "FocusTrapPolicy.ShouldWrap(true, ",
        "FocusManager.FindNextFocusableElement(",
        "FocusManager.FindFirstFocusableElement(",
        "FocusManager.FindLastFocusableElement(",
        "private static bool IsWithinScope(",
        "private Control? _overlayOpener;",
        "FocusManager.GetFocusedElement(xamlRoot) as Control",
        "restoreFocus: true",
    ):
        assert token in nav, f"MainWindow.Navigation.cs 缺焦点陷阱接线：{token}"
    responsive = (APP / "MainWindow.Responsive.cs").read_text(encoding="utf-8")
    assert "CloseOverlays(restoreFocus: true);" in responsive, "根 Esc 关闭覆盖层后未归还焦点"
    core = (CORE / "AccessibilitySemantics.cs").read_text(encoding="utf-8")
    for token in ("public static class FocusTrapPolicy", "ShouldWrap", "ShouldEnterScope", "NextIndex"):
        assert token in core, f"Core/FocusTrapPolicy 缺 {token}"
    # 平台 ContentDialog 自带模态焦点圈：不得被本轮的自绘 trap 改写（只在 MainWindow 两个覆盖层接线）。
    assert "PreviewKeyDown=\"OnOverlayPreviewKeyDown\"" in (APP / "MainWindow.xaml").read_text(encoding="utf-8")
    assert "OnOverlayPreviewKeyDown" not in "\n".join(
        p.read_text(encoding="utf-8", errors="ignore") for p in PAGES.glob("*.cs")
    ), "页面 ContentDialog 的模态语义不应被改写"


# ---------------------------------------------------------------- 对比度（WCAG AA）

def _hex6(color: str | None) -> str | None:
    if not color:
        return None
    c = color.strip().strip('"')
    if c in NAMED_COLORS:
        return NAMED_COLORS[c]
    c = c.lstrip("#")
    if len(c) == 8:
        if c[:2].upper() != "FF":
            return None  # 半透明蒙层不是文字底色表面
        c = c[2:]
    if len(c) != 6 or not re.fullmatch(r"[0-9A-Fa-f]{6}", c):
        return None
    return c.upper()


def _lum(hex6: str) -> float:
    vals = [int(hex6[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in vals]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _ratio(fg: str, bg: str) -> float:
    a, b = _lum(fg), _lum(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def _workbench_palettes() -> dict[str, dict[str, str]]:
    xaml = (PAGES / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    palettes: dict[str, dict[str, str]] = {}
    for theme in ("Light", "Dark"):
        block = xaml.split(f'x:Key="{theme}">', 1)[1].split("</ResourceDictionary>", 1)[0]
        palettes[theme] = dict(re.findall(r'x:Key="(Wb\w+)" Color="#([0-9A-Fa-f]{6})"', block))
    return palettes


def _dark_gaps(root: ET.Element, source: str) -> list[str]:
    """硬编码深色背景若依赖主题前景刷且没有 RequestedTheme=Dark → 浅色主题下会低对比。"""
    parent = {child: p for p in root.iter() for child in p}
    gaps: list[str] = []

    def dark_between(el: ET.Element, stop: ET.Element) -> bool:
        cur = el
        while cur is not None and cur is not stop:
            if cur.get("RequestedTheme") == "Dark":
                return True
            cur = parent.get(cur)
        return False

    def walk(el: ET.Element, dark_inherited: bool) -> None:
        for child in list(el):
            dark_here = dark_inherited or child.get("RequestedTheme") == "Dark"
            bg = _hex6(child.get("Background"))
            if bg and _lum(bg) < 0.2 and not dark_here:
                for d in child.iter():
                    if d is child or _local(d) not in TEXT_BEARING_TAGS:
                        continue
                    if dark_between(d, child):
                        continue
                    fg = d.get("Foreground")
                    if fg is None or fg.strip().startswith("{ThemeResource"):
                        label = (d.get(X_NS + "Name") or d.get("Text") or _local(d))[:30]
                        gaps.append(f"{source}:{child.get(X_NS + 'Name') or '?'}: 深色面 #{bg} 上的 {label} 依赖主题前景但未 RequestedTheme=Dark")
            walk(child, dark_here)

    walk(root, root.get("RequestedTheme") == "Dark")
    return gaps


def _dark_surface_text_gaps(xaml_path: Path) -> list[str]:
    return _dark_gaps(ET.parse(xaml_path).getroot(), xaml_path.name)


def _literal_fg_bg_pairs(root: ET.Element) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    for el in root.iter():
        bg = _hex6(el.get("Background"))
        fg = _hex6(el.get("Foreground"))
        if bg and fg:
            out.append((fg, bg, el.get(X_NS + "Name") or _local(el)))
    return out


def test_shell_and_workbench_palettes_meet_wcag_aa_text_contrast() -> None:
    palettes = _workbench_palettes()
    bad: list[str] = []
    for theme, pal in palettes.items():
        for fg_key, bg_key in WB_PAIRS:
            assert fg_key in pal and bg_key in pal, f"Workbench {theme} 调色板缺 {fg_key}/{bg_key}"
            r = _ratio(pal[fg_key], pal[bg_key])
            if r < 4.5:
                bad.append(f"Workbench {theme}:{fg_key}/{bg_key}={r:.2f}")
    assert not bad, "Workbench AA 对比度失败：" + ", ".join(bad)

    root = ET.parse(APP / "MainWindow.xaml").getroot()
    by_name = {el.get(X_NS + "Name"): el for el in root.iter() if el.get(X_NS + "Name")}
    titlebar = by_name["AppTitleBar"]
    title_text = next(c for c in titlebar if _local(c) == "TextBlock" and c.get("Text") == "NF Studio")
    shellbar = by_name["ShellBar"]
    shell_pairs = [
        ("主标题", title_text.get("Foreground"), titlebar.get("Background")),
        ("壳层位置", by_name["ShellContextText"].get("Foreground"), shellbar.get("Background")),
        ("导航开关", by_name["NavToggleButton"].get("Foreground"), shellbar.get("Background")),
    ]
    shell_bad = []
    for label, fg, bg in shell_pairs:
        fhex, bhex = _hex6(fg), _hex6(bg)
        assert fhex and bhex, f"主窗壳层 {label} 颜色不是硬编码 hex：{fg} / {bg}"
        r = _ratio(fhex, bhex)
        if r < 4.5:
            shell_bad.append(f"{label}:{fg}/{bg}={r:.2f}")
    assert not shell_bad, "主窗壳层 AA 对比度失败：" + ", ".join(shell_bad)
    assert by_name["NavHost"].get("RequestedTheme") == "Dark", "NavHost 深底必须 RequestedTheme=Dark（浅色主题下主题文字刷会低对比）"
    for name in ("ExpertWorkbenchPanel", "CommandSearchOverlay"):
        assert by_name[name].get("RequestedTheme") == "Dark", f"{name} 深底必须 RequestedTheme=Dark"

    gaps: list[str] = []
    literal_bad: list[str] = []
    for xaml in [APP / "MainWindow.xaml", APP / "App.xaml"] + sorted((APP / "Pages").glob("*.xaml")) + sorted((APP / "Controls").glob("*.xaml")):
        gaps += _dark_surface_text_gaps(xaml)
        for fg, bg, who in _literal_fg_bg_pairs(ET.parse(xaml).getroot()):
            r = _ratio(fg, bg)
            if r < 4.5:
                literal_bad.append(f"{xaml.name}:{who}:{fg}/{bg}={r:.2f}")
    assert not gaps, "深色面主题前景对比度风险：" + " | ".join(gaps[:8])
    assert not literal_bad, "硬编码前景/背景对比度失败：" + " | ".join(literal_bad[:8])


# ---------------------------------------------------------------- 可访问名称

def _has_name_source(el: ET.Element, code: str) -> bool:
    if (el.get("AutomationProperties.Name") or "").strip():
        return True
    if (el.get("Content") or "").strip() or (el.get("Header") or "").strip():
        return True
    name = el.get(X_NS + "Name") or ""
    if not name:
        return False
    pattern = re.escape(name) + r"\s*\??\.\s*(Content|Header)\s*="
    return f"AutomationProperties.SetName({name}," in code or bool(re.search(pattern, code))


def test_every_interactive_control_has_an_accessible_name_source() -> None:
    total = 0
    bad: list[str] = []
    for p in _pages():
        root = ET.parse(p).getroot()
        code = "\n".join(c.read_text(encoding="utf-8", errors="ignore") for c in sorted(PAGES.glob(p.stem + "*.cs")))
        for el in _interactive(root):
            total += 1
            if not _has_name_source(el, code):
                bad.append(f"{p.name}:{_local(el)}:{el.get(X_NS + 'Name') or '?'}")
    assert total >= 1400, f"交互控件过少（防空跑）：{total}"
    assert not bad, "交互控件缺可访问名称：" + " | ".join(bad[:12])


# ---------------------------------------------------------------- 门自测：反例必须红、干净样本放行

def _x(markup: str) -> ET.Element:
    return ET.fromstring(markup)


def test_a11y_gate_counterexamples_are_classified() -> None:
    assert _outline_problems([1, 2, 2, 3, 2]) == []
    assert _outline_problems([1, 3]), "H1→H3 跳级必须红"
    assert _outline_problems([2, 2]), "首标题不是 H1 必须红"
    assert _outline_problems([1, 2, 1]), "第二个 H1 必须红"

    ns = 'xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
    good = _x(f'<Page {ns}><Button TabIndex="0"/><Button TabIndex="1"/></Page>')
    assert _tab_issues(good) == []
    mixed = _x(f'<Page {ns}><Button TabIndex="0"/><Button/></Page>')
    assert _tab_issues(mixed), "混合显式/默认 TabIndex 必须红"
    dup = _x(f'<Page {ns}><Button TabIndex="0"/><Button TabIndex="0"/></Page>')
    assert _tab_issues(dup), "重复 TabIndex 必须红"
    unordered = _x(f'<Page {ns}><Button TabIndex="2"/><Button TabIndex="1"/></Page>')
    assert _tab_issues(unordered), "TabIndex 与文档序相反必须红"

    bold = _x(f'<Page {ns}><TextBlock Text="1) 小节" FontWeight="Bold" x:Uid="P_One"/></Page>').find("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}TextBlock")
    assert bold is not None and _is_section_heading_candidate(bold)
    live = _x(f'<Page {ns}><TextBlock Text="● 录制中" FontWeight="Bold" x:Uid="P_Two" AutomationProperties.LiveSetting="Polite"/></Page>').find("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}TextBlock")
    assert live is not None and not _is_section_heading_candidate(live), "LiveSetting 状态行不是标题"
    subtitle = _x(f'<Page {ns}><TextBlock Text="文档" Style="{{StaticResource SubtitleTextBlockStyle}}"/></Page>').find("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}TextBlock")
    assert subtitle is not None and _is_section_heading_candidate(subtitle)

    assert abs(_ratio("000000", "FFFFFF") - 21.0) < 0.01
    assert _ratio("777777", "FFFFFF") < 4.5 and _ratio("C9D3DD", "111820") >= 4.5
    assert _hex6("#FFC9D3DD") == "C9D3DD" and _hex6("#99000000") is None

    named = _x(f'<Page {ns}><Button AutomationProperties.Name="打开"/></Page>').find("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}Button")
    assert named is not None and _has_name_source(named, "")
    unnamed = _x(f'<Page {ns}><Button/></Page>').find("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}Button")
    assert unnamed is not None and not _has_name_source(unnamed, "")
    code_named = _x(f'<Page {ns}><Button x:Name="Go"/></Page>').find("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}Button")
    assert code_named is not None and _has_name_source(code_named, 'AutomationProperties.SetName(Go, "打开");')
    code_content = _x(f'<Page {ns}><HyperlinkButton x:Name="Go"/></Page>').find("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}HyperlinkButton")
    assert code_content is not None and _has_name_source(code_content, "Go.Content = text;")

    dark = _x(f'<Page {ns}><Grid x:Name="Dark" Background="#111820"><TextBlock Text="x" Foreground="{{ThemeResource TextFillColorSecondaryBrush}}"/></Grid></Page>')
    assert _dark_gaps(dark, "P.xaml"), "深色面依赖主题前景（无 RequestedTheme=Dark）必须红"
    dark_theme = _x(f'<Page {ns}><Grid x:Name="Dark" Background="#111820" RequestedTheme="Dark"><TextBlock x:Name="T" Text="x" Foreground="{{ThemeResource TextFillColorSecondaryBrush}}"/></Grid></Page>')
    assert not _dark_gaps(dark_theme, "P.xaml"), "RequestedTheme=Dark 深色面放行"
    explicit = _x(f'<Page {ns}><Grid x:Name="Dark" Background="#111820"><TextBlock Text="x" Foreground="White"/></Grid></Page>')
    assert not _dark_gaps(explicit, "P.xaml"), "显式浅色前景放行"
    assert _ratio("5D5D5D", "111820") < 4.5, "浅色主题次要文字落在 #111820 深底上必须低对比（NavHost 已显式 Dark）"
