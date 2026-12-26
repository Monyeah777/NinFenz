"""UX P2-1 静态契约：外观偏好（主题 / 密度 / 字体缩放 / reduced-motion）持久化 + Settings 切换 + MainWindow 套用。

断言对象：NFStudio.App.Core/AppearanceOptions.cs、AppSettings.cs、StyleSettings.cs、
Pages/SettingsPage.xaml(.cs)、MainWindow.Appearance.cs 与其接线、Strings/{zh-CN,en-US}/Resources.resw。
不新增 Page、不改 Pages x:Uid / 静态文本 / Button 基线（外观区在代码里构建并用 UxText 双语）。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
CORE_TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
CJK = re.compile(r"[\u4e00-\u9fff]")
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')

APPEARANCE_KEYS = (
    "UxCode_Settings_AppearanceHeading",
    "UxCode_Settings_AppearanceHint",
    "UxCode_Settings_DensityLabel",
    "UxCode_Settings_DensityComfortable",
    "UxCode_Settings_DensityCompact",
    "UxCode_Settings_DensityHint",
    "UxCode_Settings_FontScaleLabel",
    "UxCode_Settings_FontScaleDecrease",
    "UxCode_Settings_FontScaleIncrease",
    "UxCode_Settings_FontScaleHint",
    "UxCode_Settings_FontScaleReadout",
    "UxCode_Settings_MotionLabel",
    "UxCode_Settings_MotionSystem",
    "UxCode_Settings_MotionReduce",
    "UxCode_Settings_MotionFull",
    "UxCode_Settings_MotionHint",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _resw(lang: str) -> dict[str, str]:
    tree = ET.parse(APP / "Strings" / lang / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def test_app_settings_persists_appearance_and_keeps_legacy_fields() -> None:
    src = _read(CORE / "AppSettings.cs")
    for token in (
        "public static string Theme",
        "public static string InterfaceDensity",
        "public static int FontScalePercent",
        "public static string Motion",
        "public static void SetTheme(string? value)",
        "public static void SetInterfaceDensity(string? value)",
        "public static void SetFontScalePercent(int value)",
        "public static void SetMotion(string? value)",
        "_theme = AppearanceOptions.NormalizeTheme(doc.Theme)",
        "_density = AppearanceOptions.NormalizeDensity(doc.Density)",
        "_fontScalePercent = AppearanceOptions.NormalizeFontScalePercent(doc.FontScalePercent ?? AppearanceOptions.DefaultFontScalePercent)",
        "_motion = AppearanceOptions.NormalizeMotion(doc.Motion)",
        "Theme = _theme, Density = _density, FontScalePercent = _fontScalePercent, Motion = _motion",
        "public string? Theme { get; set; }",
        "public string? Density { get; set; }",
        "public int? FontScalePercent { get; set; }",
        "public string? Motion { get; set; }",
    ):
        assert token in src, f"AppSettings 缺外观持久化片段: {token}"
    for setter in ("SetTheme", "SetInterfaceDensity", "SetFontScalePercent", "SetMotion"):
        block = re.search(r"public static void " + setter + r"\(.*?\n    \}", src, re.S)
        assert block, f"缺 setter: {setter}"
        assert "Save();" in block.group(0) and "Changed?.Invoke();" in block.group(0), f"{setter} 需先持久化再通知"
    for token in ("_theme = AppearanceOptions.ThemeSystem;", "_density = AppearanceOptions.DensityComfortable;",
                  "_fontScalePercent = AppearanceOptions.DefaultFontScalePercent;", "_motion = AppearanceOptions.MotionSystem;"):
        assert src.count(token) >= 2, f"默认/重置/坏文件回落需要同一套外观默认值: {token}"
    style = _read(CORE / "StyleSettings.cs")
    assert "get => AppSettings.Theme;" in style and "set => AppSettings.SetTheme(value);" in style, "StyleSettings.Theme 必须委托持久化层"
    assert "appearance:" in _read(CORE_TESTS / "AppearanceSettingsTests.cs")
    assert "AppearanceSettingsTests.Run(Check);" in _read(CORE_TESTS / "Program.cs"), "Core tests 需注册外观单测"


def test_appearance_options_define_safe_ranges_and_motion_policy() -> None:
    src = _read(CORE / "AppearanceOptions.cs")
    for token in (
        "MinFontScalePercent = 90", "MaxFontScalePercent = 200", "FontScaleStepPercent = 10",
        "DenseFontScaleCutoffPercent = 130", "OverlayRevealDurationMs = 150",
        "NormalizeTheme", "NormalizeDensity", "NormalizeMotion", "NormalizeFontScalePercent",
        "PreviousFontScalePercent", "NextFontScalePercent", "ScaleFontSize",
        "EffectiveDensityForFontScale", "EffectiveReducedMotion", "MotionDurationMs", "ShouldAnimate",
    ):
        assert token in src, f"AppearanceOptions 缺: {token}"
    assert "MotionReduce => true" in src and "MotionAllow => false" in src, "Reduce/Allow 必须是显式偏好"
    assert "_ => !systemAnimationsEnabled" in src, "System 必须跟随 Windows 的动画开关"
    assert "? DensityComfortable" in src and "DenseFontScaleCutoffPercent" in src, "大字回退舒适的规则要可读"
    assert "0 : baseMilliseconds" in src, "reduced-motion 时长必须归零"


def test_settings_page_exposes_appearance_without_new_page_or_xuid_churn() -> None:
    pages = sorted((APP / "Pages").glob("*.xaml"))
    assert len(pages) == 82, f"Pages 数变了（不得新增 Page）: {len(pages)}"
    xaml = _read(APP / "Pages" / "SettingsPage.xaml")
    code = _read(APP / "Pages" / "SettingsPage.xaml.cs")
    assert 'x:Name="SettingsRoot"' in xaml, "外观区需要一个命名根面板"
    assert "ScrollViewer" in xaml, "Settings 页需可滚动，否则底部的外观区在 768 高度窗口里不可达"
    assert xaml.count("x:Uid=") == 16, "SettingsPage x:Uid 基线保持不变（新文案走 UxText）"
    assert len(re.findall(r"<Button\b", xaml)) == 3, "SettingsPage <Button> 基线保持不变"
    assert xaml.count("<ComboBoxItem") == 3, "主题仍是 XAML 里的 3 项 System/Light/Dark"
    for token in (
        "AppSettings.SetTheme(", "AppSettings.SetInterfaceDensity(",
        "AppSettings.SetFontScalePercent(", "AppSettings.SetMotion(",
        "AutomationProperties.SetName(_densityBox, densityLabel)",
        "AutomationHeadingLevel.Level2",
    ):
        assert token in code, f"SettingsPage 缺外观接线: {token}"
    assert "_appearanceLoading" in code, "初始化回填选项时不能把默认值写回设置"
    assert "AppearanceOptions.PreviousFontScalePercent" in code and "AppearanceOptions.NextFontScalePercent" in code
    refs = set(UX_REF.findall(code))
    missing_refs = [k for k in APPEARANCE_KEYS if k not in refs]
    assert not missing_refs, f"外观 resw 键未被 UxText 引用: {missing_refs}"
    zh, en = _resw("zh-CN"), _resw("en-US")
    for key in APPEARANCE_KEYS:
        assert key in zh and key in en, f"缺双语资源: {key}"
        assert zh[key].strip() and en[key].strip(), f"空值: {key}"
        assert not CJK.search(en[key]), f"英文仍含中文: {key}"
        assert zh[key] != en[key], f"英文未翻译/与中文相同: {key}"


def test_main_window_applies_appearance_at_startup_and_on_settings_change() -> None:
    cs = _read(APP / "MainWindow.xaml.cs")
    assert "InitializeHelp();\n        InitializeAppearance();" in cs, "构造必须在首帧前套用持久化外观"
    block = re.search(r"_onSettingsChanged\s*=\s*\(\)\s*=>\s*\{(.*?)\}\;", cs, re.S)
    assert block, "_onSettingsChanged 应是代码块（ApplyMode + ApplyAppearance）"
    assert "ApplyMode(_mode);" in block.group(1) and "ApplyAppearance();" in block.group(1), "设置变化需同时重排模式与外观"
    ap = _read(APP / "MainWindow.Appearance.cs")
    for token in (
        "ApplyThemePreference", "ApplyDensityPreference", "ApplyMotionPreference", "ApplyFontScaleToTree",
        "RootGrid.RequestedTheme = AppSettings.Theme switch", "ElementTheme.Light", "ElementTheme.Dark", "ElementTheme.Default",
    ):
        assert token in ap, f"MainWindow.Appearance 缺: {token}"
    xaml = _read(APP / "MainWindow.xaml")
    assert len(re.findall(r"<Button\b", xaml)) == 77, "MainWindow <Button> 77 基线不变"
    for name in ("NavHeaderPanel", "NavScrollPanel", "NavFooterPanel"):
        assert f'x:Name="{name}"' in xaml and name in ap, f"密度需要命名面板并实际套用: {name}"
    assert "ClearValue(FrameworkElement.MinHeightProperty)" in ap, "舒适态要还原样式默认项高"


def test_font_scale_uses_baselines_and_rescans_dynamic_content() -> None:
    ap = _read(APP / "MainWindow.Appearance.cs")
    assert "ConditionalWeakTable<DependencyObject, FontScaleBaseline>" in ap, "字号基线必须按元素只记一次"
    assert "AppearanceOptions.ScaleFontSize(baseline.Size, percent)" in ap, "缩放必须基于基线（不叠乘）"
    for case in ("case TextBlock text:", "case RichTextBlock rich:", "case Control control:"):
        assert case in ap, f"字体缩放需覆盖: {case}"
    assert "VisualTreeHelper.GetChildrenCount" in ap and "VisualTreeHelper.GetChild" in ap
    assert "percent == AppearanceOptions.DefaultFontScalePercent && _appliedFontScalePercent == percent" in ap, "100% 且已还原时不得再改元素字号"
    assert "RootGrid.LayoutUpdated += OnRootLayoutUpdated" in ap, "异步加入的内容要靠 LayoutUpdated 补扫"
    assert "DispatcherQueue.TryEnqueue" in ap and "OnFontScaleSettleTick" in ap
    nav = _read(APP / "MainWindow.Navigation.cs")
    assert "ScheduleAppearanceRefresh();" in nav, "页面导航后要补扫字体缩放"
    assert "ApplyFontScaleToTree(GlobalSearchList);" in nav, "全局搜索动态行也要缩放"
    assert "ApplyFontScaleToTree(HelpOverlay);" in _read(APP / "MainWindow.Help.cs"), "帮助内容首次构建后也要缩放"


def test_reduced_motion_reads_system_and_skips_overlay_fade() -> None:
    ap = _read(APP / "MainWindow.Appearance.cs")
    assert "Windows.UI.ViewManagement.UISettings().AnimationsEnabled" in ap, "跟随系统必须读 Windows 显示动画"
    assert "AppearanceOptions.EffectiveReducedMotion(AppSettings.Motion, SystemAnimationsEnabled())" in ap
    assert "AppearanceOptions.ShouldAnimate(AppearanceOptions.OverlayRevealDurationMs, _reduceMotion)" in ap, "reduced-motion 时不建 Storyboard"
    assert 'Storyboard.SetTargetProperty(animation, "Opacity")' in ap and "DoubleAnimation" in ap
    assert "_overlayReveal?.Stop();" in ap
    for panel in ("ExpertWorkbenchPanel", "CommandSearchOverlay", "HelpOverlay"):
        assert f"{panel}.Opacity = 1;" in ap, f"已打开的覆盖层在切到 reduced-motion 时直接落终态: {panel}"
    nav = _read(APP / "MainWindow.Navigation.cs")
    for call in ("PlayOverlayEntrance(ExpertWorkbenchPanel);", "PlayOverlayEntrance(CommandSearchOverlay);"):
        assert call in nav, f"覆盖层打开需经动效入口: {call}"
    assert "PlayOverlayEntrance(HelpOverlay);" in _read(APP / "MainWindow.Help.cs")
