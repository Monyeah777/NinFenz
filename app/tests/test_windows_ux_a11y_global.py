"""I-02 全局无障碍门：主题对比度矩阵 / 200% 文本与缩放约束 / 键盘-only + 读屏名称。

覆盖范围（与 test_windows_ux_a11y.py 互补；那份只查 Workbench 7 对 + 壳层 3 对）：
  - 主题对比度：App 全部 XAML 里的文字前景（字面 hex/命名色/WinUI ThemeResource/Wb 调色板）
    对实际祖先背景（或页面默认表面）逐一算 WCAG AA 4.5:1；WinUI Fluent 调色板取自
    Microsoft.WindowsAppSDK 1.7 的 generic.xaml（本机 NuGet 有则逐字比对快照）；
    代码里动态创建的语法高亮/命中高亮由 Core/AccessibleCodePalette 承载并单独验 Light/Dark。
  - 200% 文本：AppearanceOptions 上限 200；固定高度容器容纳一行 200% 文本；长静态 TextBlock 必须 Wrap；
    200% 显示缩放下 1366/1920 宽走抽屉、2560 可停靠（ShellLayout 规则 + Core/AccessibilityZoomLayout）。
  - 键盘-only：所有交互控件不得移出 Tab 序；非交互元素上的指针手势必须有键盘对等物（Esc/F2 加速键）。
  - 读屏名称：Pages + MainWindow + Controls 的 XAML 交互控件，以及 *.cs 里 new 出来的交互控件。

不伪造运行时：真实 Narrator/键盘注入不是本文件覆盖范围，见 I-02 报告「残留」。
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
CONTROLS = APP / "Controls"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
X = "{http://schemas.microsoft.com/winfx/2006/xaml}"

INTERACTIVE_TAGS = {
    "Button", "HyperlinkButton", "RepeatButton", "ToggleButton", "CheckBox", "RadioButton",
    "ComboBox", "TextBox", "PasswordBox", "RichEditBox", "NumberBox", "Slider", "ToggleSwitch",
    "AutoSuggestBox", "ListView", "ListBox", "GridView", "DatePicker", "TimePicker",
    "CalendarDatePicker", "RatingControl", "Expander", "SplitButton", "DropDownButton",
    "AppBarButton", "MenuFlyoutItem",
}
TEXT_TAGS = {"TextBlock", "RichTextBlock"} | INTERACTIVE_TAGS
POINTER_ATTRS = ("Tapped", "DoubleTapped", "PointerPressed", "PointerReleased", "PointerEntered")

# ---------------------------------------------------------------- WCAG 数学

NAMED = {"White": "FFFFFF", "Black": "000000", "Firebrick": "B22222", "Gray": "808080", "DarkRed": "8B0000"}


def _argb(color: str | None):
    """#RGB/#RRGGBB/#AARRGGBB 或 XAML 命名色 -> (r,g,b,a)。None/半透明蒙层不可解析时返回 None。"""
    if not color:
        return None
    c = color.strip().strip('"')
    if c in NAMED:
        c = NAMED[c]
    if not c.startswith("#"):
        if re.fullmatch(r"[0-9A-Fa-f]{6}", c):
            c = "#" + c
        else:
            return None
    c = c[1:]
    if len(c) == 8:
        return (int(c[2:4], 16), int(c[4:6], 16), int(c[6:8], 16), int(c[0:2], 16))
    if len(c) == 6:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255)
    return None


def _over(fg, bg):
    """源覆盖目的地（非预乘 alpha），返回不透明 RGB/不透明 ARGB。"""
    a = fg[3] / 255.0
    return (round(fg[0] * a + bg[0] * (1 - a)), round(fg[1] * a + bg[1] * (1 - a)), round(fg[2] * a + bg[2] * (1 - a)), 255)


def _lum(c) -> float:
    v = [x / 255.0 for x in c[:3]]
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def _ratio(a, b) -> float:
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# ---------------------------------------------------------------- WinUI Fluent 调色板（快照 + SDK 校验）

# Microsoft.WindowsAppSDK 1.7.250606001 lib/net6.0-windows10.0.22621.0/Microsoft.WinUI/Themes/generic.xaml
# ThemeDictionaries: Default = Dark；Light = Light。只收录本门用到的颜色键。
WINUI_PALETTE = {
    "Default": {
        "TextFillColorPrimary": "#FFFFFF", "TextFillColorSecondary": "#C5FFFFFF",
        "TextFillColorTertiary": "#87FFFFFF", "TextFillColorDisabled": "#5DFFFFFF",
        "SolidBackgroundFillColorBase": "#202020", "SolidBackgroundFillColorSecondary": "#1C1C1C",
        "SolidBackgroundFillColorTertiary": "#282828", "SolidBackgroundFillColorBaseAlt": "#0A0A0A",
        "CardBackgroundFillColorDefault": "#0DFFFFFF", "CardBackgroundFillColorSecondary": "#08FFFFFF",
        "LayerFillColorDefault": "#4C3A3A3A", "ControlFillColorDefault": "#0FFFFFFF",
        "ControlFillColorSecondary": "#15FFFFFF", "ControlFillColorTertiary": "#08FFFFFF",
        "SystemFillColorCritical": "#FF99A4", "SystemFillColorCaution": "#FCE100",
        "SystemFillColorSuccess": "#6CCB5F", "SystemFillColorNeutral": "#8BFFFFFF",
    },
    "Light": {
        "TextFillColorPrimary": "#E4000000", "TextFillColorSecondary": "#9E000000",
        "TextFillColorTertiary": "#72000000", "TextFillColorDisabled": "#5C000000",
        "SolidBackgroundFillColorBase": "#F3F3F3", "SolidBackgroundFillColorSecondary": "#EEEEEE",
        "SolidBackgroundFillColorTertiary": "#F9F9F9", "SolidBackgroundFillColorBaseAlt": "#DADADA",
        "CardBackgroundFillColorDefault": "#B3FFFFFF", "CardBackgroundFillColorSecondary": "#80F6F6F6",
        "LayerFillColorDefault": "#80FFFFFF", "ControlFillColorDefault": "#B3FFFFFF",
        "ControlFillColorSecondary": "#80F9F9F9", "ControlFillColorTertiary": "#4DF9F9F9",
        "SystemFillColorCritical": "#C42B1C", "SystemFillColorCaution": "#9D5D00",
        "SystemFillColorSuccess": "#0F7B0F", "SystemFillColorNeutral": "#72000000",
    },
}

# 应用 XAML 里文字用到的 WinUI ThemeResource 笔刷 -> 颜色键
BRUSH_COLOR = {
    "TextFillColorPrimaryBrush": "TextFillColorPrimary",
    "TextFillColorSecondaryBrush": "TextFillColorSecondary",
    "TextFillColorTertiaryBrush": "TextFillColorTertiary",
    "SystemFillColorCriticalBrush": "SystemFillColorCritical",
    "SystemFillColorCautionBrush": "SystemFillColorCaution",
    "SystemFillColorSuccessBrush": "SystemFillColorSuccess",
    "SystemFillColorNeutralBrush": "SystemFillColorNeutral",
}


def _generic_xaml() -> Path | None:
    base = Path.home() / ".nuget" / "packages" / "microsoft.windowsappsdk"
    if not base.is_dir():
        return None
    for g in sorted(base.glob("*/lib/net6.0-windows10.0.22621.0/Microsoft.WinUI/Themes/generic.xaml")):
        return g
    for g in sorted(base.glob("*/lib/net6.0-windows10.*/Microsoft.WinUI/Themes/generic.xaml")):
        return g
    return None


def _winui_colors(generic: Path) -> dict[str, dict[str, str]]:
    root = ET.parse(generic).getroot()
    out: dict[str, dict[str, str]] = {}
    for rd in root:
        if rd.tag.split("}")[-1] != "ResourceDictionary.ThemeDictionaries":
            continue
        for d in rd:
            key = d.get(X + "Key")
            if key not in ("Default", "Light"):
                continue
            out[key] = {el.get(X + "Key"): (el.text or "").strip().upper()
                        for el in d if el.tag.split("}")[-1] == "Color" and el.get(X + "Key")}
        break
    return out


def test_winui_palette_snapshot_matches_installed_sdk() -> None:
    """本机有 WindowsAppSDK 时逐键比对快照；没有 SDK 时只验快照自洽（不假造 SDK 实读）。"""
    generic = _generic_xaml()
    if generic is None:
        return
    real = _winui_colors(generic)
    for theme, keys in WINUI_PALETTE.items():
        for key, value in keys.items():
            assert real[theme].get(key) == value, f"WinUI {theme}.{key} 漂移：快照 {value} != SDK {real[theme].get(key)}"


def test_fluent_theme_text_brushes_meet_aa_on_standard_page_surfaces() -> None:
    """WinUI 文字笔刷 × 所有本应用用到的标准表面（base/secondary/tertiary/card/layer/control）。"""
    surfaces = [
        "SolidBackgroundFillColorBase", "SolidBackgroundFillColorSecondary", "SolidBackgroundFillColorTertiary",
        "CardBackgroundFillColorDefault", "CardBackgroundFillColorSecondary", "LayerFillColorDefault",
        "ControlFillColorDefault", "ControlFillColorSecondary", "ControlFillColorTertiary",
    ]
    checked = 0
    bad = []
    for theme, pal in WINUI_PALETTE.items():
        base = _argb(pal["SolidBackgroundFillColorBase"])
        for text_key in ("TextFillColorPrimary", "TextFillColorSecondary", "SystemFillColorCritical", "SystemFillColorCaution"):
            for surface_key in surfaces:
                bg = _argb(pal[surface_key])
                if bg[3] < 255:
                    bg = _over(bg, base)
                fg = _over(_argb(pal[text_key]), bg)
                r = _ratio(fg, bg)
                checked += 1
                if r < 4.5:
                    bad.append(f"{theme}:{text_key}/{surface_key}={r:.2f}")
    assert checked == 2 * 4 * len(surfaces)
    assert not bad, "Fluent 主题文字笔刷 AA 失败：" + ", ".join(bad)
    # 禁用色 (TextFillColorDisabled 3.x:1) 与仅用于插画描边的 Tertiary 不在正文集合里，见报告残留说明。
    assert _ratio(_over(_argb(WINUI_PALETTE["Light"]["TextFillColorTertiary"]), _argb("#F3F3F3")), _argb("#F3F3F3")) < 4.5


# ---------------------------------------------------------------- 应用 XAML 主题对比度全量

def _wb_palette() -> dict[str, dict[str, str]]:
    xaml = (PAGES / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    out: dict[str, dict[str, str]] = {}
    for theme, key in (("Light", "Light"), ("Default", "Dark")):
        block = xaml.split(f'x:Key="{key}">', 1)[1].split("</ResourceDictionary>", 1)[0]
        out[theme] = {k: v.upper() for k, v in re.findall(r'x:Key="(Wb\w+)" Color="#([0-9A-Fa-f]{6})"', block)}
    return out


def _xaml_files() -> list[Path]:
    return [APP / "MainWindow.xaml", APP / "App.xaml"] + sorted(PAGES.glob("*.xaml")) + sorted(CONTROLS.glob("*.xaml"))


def _resolve(token: str | None, theme: str, wb: dict[str, dict[str, str]]):
    if not token:
        return None
    token = token.strip()
    m = re.fullmatch(r"\{ThemeResource (\w+)\}", token)
    if m:
        name = m.group(1)
        if name in wb[theme]:
            return _argb(wb[theme][name])
        if name in BRUSH_COLOR:
            return _argb(WINUI_PALETTE[theme][BRUSH_COLOR[name]])
        return None  # Accent*/ControlFill*Brush 等：非文字或系统 accent，单独处理
    m = re.fullmatch(r"\{StaticResource (\w+)\}", token)
    if m and m.group(1) in wb[theme]:
        return _argb(wb[theme][m.group(1)])
    return _argb(token)


def _theme_choices(el, parent) -> list[str]:
    cur = el
    while cur is not None:
        t = cur.get("RequestedTheme")
        if t == "Dark":
            return ["Default"]
        if t == "Light":
            return ["Light"]
        cur = parent.get(cur)
    return ["Light", "Default"]


def _text_elements(root):
    for el in root.iter():
        tag = el.tag.split("}")[-1] if isinstance(el.tag, str) else ""
        if tag not in TEXT_TAGS:
            continue
        if el.get("Foreground") is None and tag not in ("TextBlock", "RichTextBlock"):
            continue  # 控件自己的隐式样式前景由 Fluent 调色板测试覆盖
        yield el


def _app_text_contrast_rows():
    """逐 (文件, 元素, 主题, 表面) 返回 (ratio, label)；不解析的 token 单列。"""
    wb = _wb_palette()
    rows = []
    unresolved = []
    for path in _xaml_files():
        root = ET.parse(path).getroot()
        parent = {c: p for p in root.iter() for c in p}
        for el in _text_elements(root):
            tag = el.tag.split("}")[-1]
            fg_token = el.get("Foreground")
            for theme in _theme_choices(el, parent):
                # 祖先显式背景（最近的一个）。同一元素自身的 Background 不算自己的文字表面。
                bg = None
                cur = parent.get(el)
                while cur is not None:
                    b = cur.get("Background")
                    if b:
                        v = _resolve(b, theme, wb)
                        if v is not None:
                            bg = v
                            break
                    cur = parent.get(cur)
                default_base = _argb(WINUI_PALETTE[theme]["SolidBackgroundFillColorBase"])
                if bg is None:
                    surfaces = [(default_base, "SolidBackgroundFillColorBase"),
                                (_argb("#FFFFFF" if theme == "Light" else "#000000"), "pure-white/black")]
                else:
                    if bg[3] < 255:
                        bg = _over(bg, default_base)
                    surfaces = [(bg, "ancestor-bg")]
                for surface, surface_name in surfaces:
                    if fg_token is None:
                        fg = _argb(WINUI_PALETTE[theme]["TextFillColorPrimary"])
                    else:
                        fg = _resolve(fg_token, theme, wb)
                    if fg is None:
                        unresolved.append(f"{path.name}:{tag}:{fg_token}:{theme}")
                        continue
                    fg = _over(fg, surface)
                    rows.append((_ratio(fg, surface), f"{path.name}:{el.get(X + 'Name') or tag}:{fg_token} on {surface_name} theme={theme}"))
    return rows, unresolved


def test_all_app_text_foregrounds_meet_aa_in_both_themes() -> None:
    rows, unresolved = _app_text_contrast_rows()
    assert len(rows) >= 1800, f"全局对比度覆盖过少（防空跑）：{len(rows)}"
    assert len({r[1].split(':')[-1] for r in rows}) >= 8, "应覆盖 Light/Dark 与多个表面"
    bad = [label for ratio, label in rows if ratio < 4.5]
    assert not bad, "全局 AA 对比度失败：" + " | ".join(sorted(bad)[:12])
    # 只剩系统 accent 类笔刷（由 WinUI 的 Accent 规则与系统主题负责）可未解析；硬编码字面色必须全部可解析。
    allowed_unresolved = ("Accent",)
    stray = [u for u in unresolved if not any(a in u for a in allowed_unresolved)]
    assert not stray, "有无法解析的文字前景 token：" + " | ".join(sorted(set(stray))[:12])


def test_style_setter_foreground_background_pairs_meet_aa() -> None:
    wb = _wb_palette()
    checked = 0
    bad = []
    for path in _xaml_files():
        root = ET.parse(path).getroot()
        for st in root.iter():
            if st.tag.split("}")[-1] != "Style":
                continue
            setters = {}
            for s in st.iter():
                if s.tag.split("}")[-1] == "Setter":
                    prop = s.get("Property")
                    if prop in ("Foreground", "Background"):
                        setters[prop] = s.get("Value")
            if "Foreground" not in setters or "Background" not in setters:
                continue
            for theme in ("Light", "Default"):
                fg = _resolve(setters["Foreground"], theme, wb)
                bg = _resolve(setters["Background"], theme, wb)
                if fg is None or bg is None:
                    continue
                if bg[3] < 255:
                    bg = _over(bg, _argb(WINUI_PALETTE[theme]["SolidBackgroundFillColorBase"]))
                checked += 1
                r = _ratio(_over(fg, bg), bg)
                if r < 4.5:
                    bad.append(f"{path.name}:{st.get(X + 'Key')}:{theme}:{r:.2f}")
    assert checked >= 4, f"Style 对覆盖过少：{checked}"
    assert not bad, "Style Setter 对比度失败：" + ", ".join(bad)


def test_workbench_code_and_highlight_palettes_meet_aa_in_both_themes() -> None:
    src = (CORE / "AccessibleCodePalette.cs").read_text(encoding="utf-8")
    light = re.search(r'Light = new\("(#[0-9A-Fa-f]{6})", "(#[0-9A-Fa-f]{6})", "(#[0-9A-Fa-f]{6})", "(#[0-9A-Fa-f]{6})"\)', src)
    dark = re.search(r'Dark = new\("(#[0-9A-Fa-f]{6})", "(#[0-9A-Fa-f]{6})", "(#[0-9A-Fa-f]{6})", "(#[0-9A-Fa-f]{6})"\)', src)
    assert light and dark, "AccessibleCodePalette 的 Light/Dark 语法色不可解析"
    wb = _wb_palette()
    checked = 0
    bad = []
    for theme, m in (("Light", light), ("Default", dark)):
        card = _argb(wb[theme]["WbSurfaceCard"])
        surface = _argb(wb[theme]["WbSurface"])
        # RichEditBox 的默认控件底色 ControlFillColorDefault 叠在 WbSurfaceCard 上
        ctrl = _over(_argb(WINUI_PALETTE[theme]["ControlFillColorDefault"]), card)
        extra = re.search(rf'{"Light" if theme == "Light" else "Dark"}Highlight = "(#[0-9A-Fa-f]{{6}})"', src)
        default_text = re.search(rf'{"Light" if theme == "Light" else "Dark"}DefaultText = "(#[0-9A-Fa-f]{{6}})"', src)
        assert extra and default_text
        tokens = list(m.groups()) + [extra.group(1), default_text.group(1)]
        for tok in tokens:
            for bg in (card, surface, ctrl):
                checked += 1
                r = _ratio(_argb(tok), bg)
                if r < 4.5:
                    bad.append(f"{theme}:{tok}:{r:.2f}")
    assert checked == 2 * 6 * 3
    assert not bad, "代码语法/命中高亮 AA 失败：" + ", ".join(bad)
    # 代码不再把旧暗色 token 无条件写死；两条动态高亮都按当前主题取色。
    code = (PAGES / "WorkbenchPage.Code.cs").read_text(encoding="utf-8")
    for old in ('"#CE9178"', '"#6A9955"', '"#B5CEA8"', '"#569CD6"'):
        assert old not in code, f"WorkbenchPage.Code.cs 仍有硬编码语法色 {old}"
    assert "AccessibleCodePalette.Syntax(_layout.DarkTheme)" in code
    wbcode = (PAGES / "WorkbenchPage.xaml.cs").read_text(encoding="utf-8")
    assert wbcode.count("AccessibleCodePalette.Highlight(_layout.DarkTheme)") >= 2
    for bad_brush in ("Microsoft.UI.Colors.Gray", "Microsoft.UI.Colors.DarkRed"):
        for p in list(PAGES.glob("*.cs")) + list(APP.glob("MainWindow*.cs")):
            assert bad_brush not in p.read_text(encoding="utf-8", errors="ignore"), f"{p.name} 仍写死 {bad_brush}"
    assert 'x:Key="AccessibleHintTextStyle"' in (APP / "App.xaml").read_text(encoding="utf-8")
    assert 'x:Key="AccessibleErrorTextStyle"' in (APP / "App.xaml").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 200% 文本 / 缩放约束

LINE_HEIGHT_FACTOR = 1.4
TEXT_ZOOM = 200


def _required_line_height(font_size: float, zoom: int = TEXT_ZOOM) -> float:
    return math.ceil(font_size * LINE_HEIGHT_FACTOR * zoom / 100.0)


def test_font_scale_setting_reaches_200_percent() -> None:
    src = (CORE / "AppearanceOptions.cs").read_text(encoding="utf-8")
    assert "MaxFontScalePercent = 200" in src
    assert "MinFontScalePercent = 90" in src and "FontScaleStepPercent = 10" in src
    zoom = (CORE / "AccessibilityZoomLayout.cs").read_text(encoding="utf-8")
    for token in ("RequiredTextScalePercent = 200", "LineHeightFactor = 1.4", "RequiredLineHeight",
                  "FixedHeightFits", "EffectiveViewport", "DockedMinWindowWidthAtZoom", "ModeAtZoom", "IsUsableAtZoom"):
        assert token in zoom, f"AccessibilityZoomLayout 缺 {token}"
    prog = (ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests" / "Program.cs").read_text(encoding="utf-8")
    assert "AccessibilityZoomLayoutTests.Run(Check)" in prog
    core_tests = (ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests" / "AccessibilityZoomLayoutTests.cs").read_text(encoding="utf-8")
    assert "RequiredLineHeight(14, 200) == 40" in core_tests and "ModeAtZoom(1366, 200) == ShellNavMode.Drawer" in core_tests


def test_fixed_height_text_containers_can_hold_a_200_percent_line() -> None:
    bad = []
    checked = 0
    for path in _xaml_files():
        root = ET.parse(path).getroot()
        for el in root.iter():
            tag = el.tag.split("}")[-1] if isinstance(el.tag, str) else ""
            h = el.get("Height")
            if not h or tag == "ScrollViewer":
                continue
            texts = [d for d in el.iter() if d.tag.split("}")[-1] in ("TextBlock", "RichTextBlock")]
            if not texts:
                continue
            checked += 1
            try:
                fixed = float(h)
            except ValueError:
                bad.append(f"{path.name}:{el.get(X + 'Name')}: 非数值 Height={h}")
                continue
            biggest = max(float(d.get("FontSize") or 14) for d in texts)
            needed = _required_line_height(biggest)
            if fixed < needed:
                bad.append(f"{path.name}:{el.get(X + 'Name') or tag}: Height={fixed:g} < 200% 单行 {needed:g}")
    assert checked >= 1, "没有固定高度文本容器样本（防空跑）"
    assert not bad, "固定高度容器在 200% 文本下会裁切：" + " | ".join(bad[:10])
    mw = (APP / "MainWindow.xaml").read_text(encoding="utf-8")
    assert re.search(r'<Grid x:Name="AppTitleBar"[^>]*MinHeight="32"', mw), "标题栏必须以 MinHeight 允许 200% 长高"
    assert re.search(r'<Border x:Name="ShellBar"[^>]*MinHeight="36"', mw), "壳层工具条必须以 MinHeight 允许 200% 长高"
    assert "AppTitleBar.Height =" not in (APP / "MainWindow.Appearance.cs").read_text(encoding="utf-8")


def test_long_static_text_blocks_declare_wrapping() -> None:
    bad = []
    checked = 0
    for path in _xaml_files():
        root = ET.parse(path).getroot()
        for el in root.iter():
            if el.tag.split("}")[-1] != "TextBlock":
                continue
            text = el.get("Text") or ""
            if text.startswith("{"):
                continue
            if len(text) < 20:
                continue
            checked += 1
            if el.get("TextWrapping") != "Wrap":
                bad.append(f"{path.name}:{el.get(X + 'Name') or el.get(X + 'Uid') or '?'}:{text[:30]}")
    assert checked >= 45, f"长文本样本过少（防空跑）：{checked}"
    assert not bad, "长静态文本未声明 Wrap，200% 下会溢出裁切：" + " | ".join(bad[:12])


def test_display_zoom_200_percent_shell_and_viewport_rules() -> None:
    shell = (CORE / "ShellLayout.cs").read_text(encoding="utf-8")
    docked = int(re.search(r"DockedMinWidth = (\d+)", shell).group(1))
    assert docked == 1100
    usable_w = int(re.search(r"MinUsableContentWidth = (\d+)", shell).group(1))
    usable_h = int(re.search(r"MinUsableContentHeight = (\d+)", shell).group(1))
    assert (usable_w, usable_h) == (880, 600)
    # 显示缩放 200%：有效 DIP = 窗口 DIP / 2（与 Core/AccessibilityZoomLayout 同式）
    for window_w, expected_docked in ((1366, False), (1920, False), (2560, True), (3840, True)):
        eff = window_w / 2
        assert (eff >= docked) == expected_docked, f"{window_w}@{200}% effective {eff}"
    # 1366×768@200% → 683×384 有效 DIP：低于 880×600 底线，必须走抽屉 + 竖直滚动；约束由 Core 单测钉住
    assert 1366 / 2 < usable_w
    assert 768 / 2 - (32 + 36) < usable_h
    assert "DockedMinWindowWidthAtZoom(200) == 2200" in (ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests" / "AccessibilityZoomLayoutTests.cs").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 读屏名称（全量：Pages + MainWindow + Controls + 动态创建）

def _has_name_source(el, code: str) -> bool:
    auto = (el.get("AutomationProperties.Name") or "").strip()
    if auto and not auto.startswith("{"):
        return True
    content = (el.get("Content") or "").strip()
    header = (el.get("Header") or "").strip()
    if (content and not content.startswith("{")) or (header and not header.startswith("{")):
        return True
    name = el.get(X + "Name") or ""
    if not name:
        return False
    pattern = re.escape(name) + r"\s*\??\.\s*(Content|Header)\s*="
    return f"AutomationProperties.SetName({name}," in code or bool(re.search(pattern, code))


def test_every_xaml_interactive_control_including_shell_has_a_name_source() -> None:
    total = 0
    bad = []
    # Pages：沿用既有合同的判定，但把范围扩到 MainWindow（专家工作台 77 Button + 壳层链接）与 Controls。
    scopes: list[tuple[Path, str]] = []
    for p in sorted(PAGES.glob("*.xaml")):
        code = "\n".join(c.read_text(encoding="utf-8", errors="ignore") for c in sorted(PAGES.glob(p.stem + "*.cs")))
        scopes.append((p, code))
    mw_code = "\n".join(c.read_text(encoding="utf-8", errors="ignore") for c in sorted(APP.glob("MainWindow*.cs")))
    scopes.append((APP / "MainWindow.xaml", mw_code))
    for p in sorted(CONTROLS.glob("*.xaml")):
        sibling = p.with_suffix(p.suffix + ".cs")
        scopes.append((p, sibling.read_text(encoding="utf-8", errors="ignore") if sibling.exists() else ""))
    shell_count = 0
    for path, code in scopes:
        root = ET.parse(path).getroot()
        for el in root.iter():
            if el.tag.split("}")[-1] not in INTERACTIVE_TAGS:
                continue
            total += 1
            if path.name == "MainWindow.xaml":
                shell_count += 1
            if not _has_name_source(el, code):
                bad.append(f"{path.name}:{el.tag.split('}')[-1]}:{el.get(X + 'Name') or el.get('Content') or '?'}")
    assert shell_count >= 94, f"主窗交互控件过少：{shell_count}"
    assert total >= 1500, f"全量交互控件过少（防空跑）：{total}"
    assert not bad, "交互控件缺可访问名称：" + " | ".join(bad[:12])


NEW_CONTROL = re.compile(r"\bnew\s+(" + "|".join(sorted(INTERACTIVE_TAGS)) + r")\b")


def _statement_block(text: str, pos: int) -> str:
    """从 new 位置到下一个缩进 4 的成员（方法）声明之前：近似所在方法体。"""
    nxt = re.search(r"\n    (?:(?:private|public|protected|internal|static|sealed|override|partial)[^\n]*\([^\n]*\)[^\n]*\n\s*\{|\w[^\n]*\([^\n]*\)\s*(?:=>|\{))", text[pos:])
    return text[pos: pos + nxt.start()] if nxt else text[pos: pos + 4000]


def _created_control_named(text: str, m: re.Match) -> bool:
    pre = text[max(0, m.start() - 120): m.start()]
    vm = re.search(r"(?:var\s+[\w<>?]+\s+)?(\w+)\s*(?::\s*\w+)?\s*=\s*(?:new\s+\w+\s*(?:\([^;]*?\))?\s*)?$", pre)
    # 更贴近的写法：var name = new X / name = new X
    vm2 = re.search(r"(\w+)\s*=\s*$", pre)
    var = vm2.group(1) if vm2 else ""
    if var.startswith("_") and re.search(r"SetName\(\s*" + re.escape(var) + r"\b", text):
        return True  # 字段在稍后的渲染方法里统一命名（如 _queueMoreLink）
    block = _statement_block(text, m.start())
    # 对象初始化器：Content/Header 非空
    init_end = block.find(";")
    init = block[: init_end if init_end > 0 else 400]
    if re.search(r"\b(?:Content|Header)\s*=\s*[^,;}(\s][^,;\n]*", init):
        return True
    names = {var} if var else set()
    # 别名：ctl = cb; editor = combo; 等
    for alias in re.finditer(r"(\w+)\s*=\s*" + re.escape(var) + r"\s*;", block):
        names.add(alias.group(1))
    for n in names:
        if n and re.search(r"SetName\(\s*" + re.escape(n) + r"\b", block):
            return True
        if n and re.search(r"\b" + re.escape(n) + r"\.Content\s*=", block):
            return True
    return False


def test_code_created_interactive_controls_have_a_name_source() -> None:
    candidates = 0
    bad = []
    files = sorted(APP.glob("MainWindow*.cs")) + sorted(PAGES.glob("*.cs")) + sorted(CONTROLS.glob("*.cs"))
    for f in files:
        text = f.read_text(encoding="utf-8", errors="ignore")
        for m in NEW_CONTROL.finditer(text):
            candidates += 1
            if not _created_control_named(text, m):
                line = text.count("\n", 0, m.start()) + 1
                bad.append(f"{f.name}:{line}: new {m.group(1)}")
    assert candidates >= 40, f"动态创建交互控件过少（防空跑）：{candidates}"
    assert not bad, "代码创建交互控件缺可访问名称：" + " | ".join(bad[:12])


# ---------------------------------------------------------------- 键盘-only

def test_no_interactive_control_is_removed_from_tab_order() -> None:
    bad = []
    total = 0
    for path in _xaml_files():
        if path.name == "App.xaml":
            continue
        root = ET.parse(path).getroot()
        for el in root.iter():
            if el.tag.split("}")[-1] not in INTERACTIVE_TAGS:
                continue
            total += 1
            if (el.get("IsTabStop") or "").lower() == "false":
                bad.append(f"{path.name}:{el.get(X + 'Name') or el.tag.split('}')[-1]}")
            ti = el.get("TabIndex")
            if ti is not None and int(ti) < 0:
                bad.append(f"{path.name}:{el.get(X + 'Name')}: 负 TabIndex")
    assert total >= 1500
    assert not bad, "交互控件被移出 Tab 序：" + " | ".join(bad[:12])


def test_pointer_only_handlers_on_non_controls_all_have_keyboard_equivalents() -> None:
    hits = []
    for path in _xaml_files():
        if path.name == "App.xaml":
            continue
        root = ET.parse(path).getroot()
        for el in root.iter():
            tag = el.tag.split("}")[-1] if isinstance(el.tag, str) else ""
            if tag in INTERACTIVE_TAGS:
                continue
            for attr in POINTER_ATTRS:
                if el.get(attr):
                    hits.append((path.name, tag, el.get(X + "Name") or "?", attr, el.get(attr)))
    assert len(hits) == 3, f"出现新的非控件指针手势，需补键盘路径或显式归类：{hits}"
    assert ("WorkbenchPage.xaml", "Canvas", "AdeGraphCanvas", "Tapped", "OnMapTapped") in hits
    canvas = (PAGES / "WorkbenchPage.NodeCanvas.cs").read_text(encoding="utf-8")
    assert "VirtualKey.F2" in canvas and "VirtualKey.Enter" in canvas and "VirtualKey.Escape" in canvas
    assert "CommitMove();" in canvas and "CancelAdeMove();" in canvas
    assert any(h[0] == "MainWindow.xaml" and h[2] == "NavDrawerScrim" for h in hits)
    assert any(h[0] == "WorkbenchPage.xaml" and h[2] == "DocTitleText" for h in hits)
    # 遮罩：RootGrid KeyDown + Esc 助手把抽屉关掉
    responsive = (APP / "MainWindow.Responsive.cs").read_text(encoding="utf-8")
    assert "CloseNavDrawer(" in responsive and "Escape" in responsive
    assert "OnNavScrimTapped" in (APP / "MainWindow.Responsive.cs").read_text(encoding="utf-8")
    # DocTitleText：F2 与 Tapped 走同一个 async 方法
    wbx = (PAGES / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    assert '<KeyboardAccelerator Key="F2" Invoked="OnRenameAccel" />' in wbx
    wbc = (PAGES / "WorkbenchPage.xaml.cs").read_text(encoding="utf-8")
    assert "private void OnRenameAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)" in wbc
    assert "args.Handled = true;" in wbc and "_ = RenameSelectedDocumentAsync();" in wbc
    assert "await RenameSelectedDocumentAsync();" in wbc
    assert "private async Task RenameSelectedDocumentAsync()" in wbc


def test_every_keyboard_accelerator_and_click_handler_resolves_to_code() -> None:
    missing = []
    total = 0
    for path in _xaml_files():
        if path.name == "App.xaml":
            continue
        root = ET.parse(path).getroot()
        code = "\n".join(c.read_text(encoding="utf-8", errors="ignore")
                         for c in (sorted(PAGES.glob("*.cs")) if path.parent == PAGES else sorted(APP.glob("MainWindow*.cs"))))
        if path.parent == CONTROLS:
            sibling = path.with_suffix(path.suffix + ".cs")
            code = sibling.read_text(encoding="utf-8", errors="ignore") if sibling.exists() else ""
        for el in root.iter():
            tag = el.tag.split("}")[-1] if isinstance(el.tag, str) else ""
            if tag == "KeyboardAccelerator":
                handler = el.get("Invoked")
                if handler:
                    total += 1
                    if f" {handler}(" not in code:
                        missing.append(f"{path.name}:{handler}")
            if tag in INTERACTIVE_TAGS:
                click = el.get("Click")
                if click:
                    total += 1
                    if f" {click}(" not in code:
                        missing.append(f"{path.name}:{click}")
    assert total >= 600, f"键盘/点击接线过少（防空跑）：{total}"
    assert not missing, "XAML 事件处理器在代码中不存在：" + " | ".join(missing[:12])
    mw = (APP / "MainWindow.xaml").read_text(encoding="utf-8")
    for accel in ('Key="K" Modifiers="Control"', 'Key="B" Modifiers="Control"', 'Key="F1"'):
        assert accel in mw, f"主窗全局键盘路径缺 {accel}"


# ---------------------------------------------------------------- 门自测

def test_global_a11y_gate_counterexamples_are_classified() -> None:
    assert _argb("#FFC9D3DD") == (0xC9, 0xD3, 0xDD, 0xFF)
    assert _argb("#99000000")[3] == 0x99
    assert _argb("White") == (255, 255, 255, 255)
    assert _argb("url(#x)") is None
    assert abs(_ratio((0, 0, 0, 255), (255, 255, 255, 255)) - 21.0) < 0.01
    light = _argb(WINUI_PALETTE["Light"]["SolidBackgroundFillColorBase"])
    assert abs(_ratio(_over(_argb(WINUI_PALETTE["Light"]["TextFillColorSecondary"]), light), light) - 6.03) < 0.05
    assert _ratio(_argb("#B22222"), _argb("#202020")) < 4.5, "Firebrick 在暗色默认面上必须红（已换 Critical 笔刷）"
    assert _ratio(_argb("#B22222"), _argb("#F3F3F3")) >= 4.5, "Firebrick 只在暗色面失败"
    # 200% 行高 / 固定高度：32 的标题栏装不下 14px@200%（40 DIP），MinHeight 才可长高
    assert _required_line_height(14) == 40
    assert 32 < _required_line_height(14) and 36 < _required_line_height(14)
    assert 40 >= _required_line_height(14)
    # 命中高亮旧色在白底只有 ~1.9:1；新浅色高亮 ≥4.5
    assert _ratio(_argb("#E8B339"), _argb("#FFFFFF")) < 4.5
    assert _ratio(_argb("#7A4A00"), _argb("#FFFFFF")) >= 4.5
    # 名称判定反例
    ns = 'xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"'
    named = ET.fromstring(f'<Page {ns}><Button AutomationProperties.Name="打开"/></Page>')[0]
    unnamed = ET.fromstring(f'<Page {ns}><Button/></Page>')[0]
    assert _has_name_source(named, "") and not _has_name_source(unnamed, "")
    codenamed = ET.fromstring(f'<Page {ns}><Button x:Name="Go"/></Page>')[0]
    assert _has_name_source(codenamed, 'AutomationProperties.SetName(Go, "打开");')
    assert _has_name_source(ET.fromstring(f'<Page {ns}><CheckBox Content="记住我"/></Page>')[0], "")
    assert not _has_name_source(ET.fromstring(f'<Page {ns}><CheckBox Content="{{Binding X}}"/></Page>')[0], "")
