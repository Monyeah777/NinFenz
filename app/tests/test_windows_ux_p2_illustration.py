"""UX P2-3 静态契约：空态轻量矢量插画系统（ThemeResource 主题色 + StateView 装饰 + 现有空态接入）。

只读源码；不依赖 dotnet/Windows；不修改 baseline/threshold；不改变既有 StateView CTA/文字/门计数。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
CONTROLS = APP / "Controls"
PAGES = APP / "Pages"
DOMAIN = CORE / "Domain"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
P = "{http://schemas.microsoft.com/winfx/2006/xaml/presentation}"
X = "{http://schemas.microsoft.com/winfx/2006/xaml}"
SCENES = ("EmptyScene", "EmptyLibraryScene", "EmptySearchScene", "EmptySearchNoHitsScene")


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _local(el: ET.Element) -> str:
    return el.tag.split("}")[-1]


def _strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def _by_name(root: ET.Element, name: str) -> ET.Element:
    for el in root.iter():
        if el.get(X + "Name") == name:
            return el
    raise AssertionError("missing x:Name=" + name)


def _block(core: str, marker: str) -> str:
    start = core.index(marker)
    nxt = core.find("public static PageStateView ", start + len(marker))
    return core[start : nxt if nxt != -1 else len(core)]


def test_illustration_is_a_lightweight_themed_vector_control() -> None:
    xaml = _read(CONTROLS / "StateIllustration.xaml")
    root = ET.fromstring(xaml)
    assert root.tag == P + "UserControl"
    assert root.get("IsHitTestVisible") == "False"
    assert root.get("IsTabStop") == "False"
    assert root.get("AutomationProperties.AccessibilityView") == "Raw"
    assert root.get("Visibility") == "Collapsed"
    viewboxes = list(root.iter(P + "Viewbox"))
    assert len(viewboxes) == 1 and viewboxes[0].get("Stretch") == "Uniform"
    canvas = [el for el in root.iter() if _local(el) == "Canvas" and el is not None]
    assert len(canvas) == 5, "一个 200x140 画布 + 四个场景画布"
    outer = next(el for el in canvas if el.get("Width") == "200" and el.get("Height") == "140" and el.get(X + "Name") is None)
    assert outer is not None
    for scene in SCENES:
        el = _by_name(root, scene)
        assert _local(el) == "Canvas" and el.get("Visibility") == "Collapsed"
    # 纯装饰：插画里不出现文字 / 图片 / 交互控件（CTA 仍只由 StateView 持有）。
    tags = {_local(el) for el in root.iter()}
    assert {"Path", "Ellipse", "Rectangle"} <= tags, "必须由轻量矢量形状绘制"
    assert not (tags & {"TextBlock", "Button", "HyperlinkButton", "Image", "TextBox"}), tags
    # 颜色只允许 ThemeResource 语义画笔：没有硬编码色值，浅/深主题随系统切换。
    for el in root.iter():
        for attr in ("Fill", "Stroke"):
            value = el.get(attr)
            if value is not None:
                assert re.fullmatch(r"\{ThemeResource\s+[A-Za-z0-9_]+Brush\}", value), f"{attr}={value}"
        assert el.get("Background") is None and el.get("Foreground") is None and el.get("Color") is None
    source = _strip_comments(xaml)
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", source), "插画不得硬编码 hex 颜色"
    keys = set(re.findall(r"\{ThemeResource\s+([A-Za-z0-9_]+)\}", source))
    assert {"AccentFillColorDefaultBrush", "TextFillColorSecondaryBrush"} <= keys
    assert any(key.startswith("Control") for key in keys), "缺少控件/表面主题色"
    assert any(key.startswith("Card") for key in keys), "缺少卡片主题色"
    # 非 Pages 控件：不带 x:Uid，也不复制任何用户文案 / 可读文字（避免动 i18n 计数）。
    assert "x:Uid=" not in source
    assert not re.search(r"[\u4e00-\u9fff]", source), "插画 XAML 不应有中文可见文案"
    cs = _read(CONTROLS / "StateIllustration.xaml.cs")
    assert "InitializeComponent();" in cs and "public sealed partial class StateIllustration : UserControl" in cs


def test_illustration_scenes_are_all_switched_explicitly() -> None:
    cs = _read(CONTROLS / "StateIllustration.xaml.cs")
    for token in (
        "public StateIllustrationKind Kind { get; private set; } = StateIllustrationKind.None;",
        "public void Show(StateIllustrationKind kind)",
        "public void Hide()",
        "Kind = kind;",
        "Kind = StateIllustrationKind.None;",
        "var empty = kind == StateIllustrationKind.Empty;",
        "var library = kind == StateIllustrationKind.EmptyLibrary;",
        "var search = kind == StateIllustrationKind.EmptySearch;",
        "var noHits = kind == StateIllustrationKind.EmptySearchNoHits;",
        "EmptyScene.Visibility = Visible(empty);",
        "EmptyLibraryScene.Visibility = Visible(library);",
        "EmptySearchScene.Visibility = Visible(search);",
        "EmptySearchNoHitsScene.Visibility = Visible(noHits);",
        "Visibility = empty || library || search || noHits ? Visibility.Visible : Visibility.Collapsed;",
    ):
        assert token in cs, token


def test_empty_states_map_to_illustration_keys_and_keep_ctas() -> None:
    core = _read(DOMAIN / "Ui" / "PageStateView.cs")
    for token in (
        "public enum StateIllustrationKind",
        "public StateIllustrationKind Illustration { get; init; }",
        "Illustration = StateIllustrationKind.Empty,",
    ):
        assert token in core, token
    empty = _block(core, "public static PageStateView Empty(")
    assert "Illustration = StateIllustrationKind.Empty," in empty
    for name, key in (
        ("LibraryEmpty", "EmptyLibrary"),
        ("SearchInitial", "EmptySearch"),
        ("SearchNoHits", "EmptySearchNoHits"),
    ):
        body = _block(core, f"public static PageStateView {name}()")
        assert f"StateIllustrationKind.{key}" in body, name
        assert body.count("Empty(") >= 1, name
    # Loading / Error 不放空态插画：既有 ◌ / ⚠ glyph 与文案保持原样。
    for name in ("Loading", "Error"):
        body = _block(core, f"public static PageStateView {name}(")
        assert "Illustration" not in body, name
    # 既有三条空态文案与 CTA 仍然逐字存在（P0-5/P0-6 合同不回归）；旧中文经 zh-CN resw 读回。
    zh_values = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(APP / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    for factory, triples in (
        ("LibraryEmpty", (
            ("UxCode_PageState_LibraryEmptyHeadline", "还没有项目"),
            ("UxCode_PageState_LibraryEmptyMessage", "导入一份 Markdown 并装配后，项目会出现在这里。"),
            ("UxCode_PageState_LibraryEmptyAction", "去导入资料"),
        )),
        ("SearchInitial", (
            ("UxCode_PageState_SearchInitialHeadline", "从本机资料里找"),
            ("UxCode_PageState_SearchInitialMessage", "输入项目名、资料包名称或关键词；搜索只查这台机器，不联网。"),
            ("UxCode_PageState_SearchInitialAction", "输入关键词"),
        )),
        ("SearchNoHits", (
            ("UxCode_PageState_SearchNoHitsHeadline", "没有找到匹配项"),
            ("UxCode_PageState_SearchNoHitsMessage", "换一个更短的关键词，或清空后重新输入。"),
            ("UxCode_PageState_SearchNoHitsAction", "重新输入"),
        )),
    ):
        body = _block(core, f"public static PageStateView {factory}()")
        for key, old in triples:
            assert f'CoreUxText.Get("{key}")' in body, key
            assert zh_values[key] == old, key


def test_state_view_hosts_art_without_changing_cta_or_text_contract() -> None:
    xaml = _read(CONTROLS / "StateView.xaml")
    root = ET.fromstring(xaml)
    art = _by_name(root, "StateArt")
    assert _local(art) == "StateIllustration"
    for name in ("StateGlyph", "StateHeadline", "StateMessage", "StateAction"):
        _by_name(root, name)
    assert xaml.index('x:Name="StateArt"') < xaml.index('x:Name="StateGlyph"'), "插画必须位于文字上方"
    # CTA 仍是 StateView 唯一的交互控件，且仍带 Click。
    hyper = [el for el in root.iter() if _local(el) in ("HyperlinkButton", "Button")]
    assert len(hyper) == 1 and hyper[0].get(X + "Name") == "StateAction" and hyper[0].get("Click") == "OnActionClick"
    cs = _read(CONTROLS / "StateView.xaml.cs")
    for token in (
        "event EventHandler? ActionInvoked",
        "public PageStateView? State",
        "public void Show(PageStateView state)",
        "public void Hide()",
        "StateArt.Show(state.Illustration);",
        "StateGlyph.Text = state.Glyph;",
        "StateGlyph.Visibility = state.Illustration == StateIllustrationKind.None ? Visibility.Visible : Visibility.Collapsed;",
        "StateHeadline.Text = state.Headline;",
        "StateMessage.Text = state.Message;",
        "StateAction.Content = state.ActionLabel;",
        "StateAction.Visibility = state.HasAction ? Visibility.Visible : Visibility.Collapsed;",
        "AutomationProperties.SetName(StateHeadline, state.Headline)",
        "ActionInvoked?.Invoke(this, EventArgs.Empty)",
        "StateArt.Hide();",
        "StateGlyph.Visibility = Visibility.Visible;",
    ):
        assert token in cs, token


def test_existing_state_view_empty_states_reach_the_illustration_layer() -> None:
    # 现有 5 个 StateView 实例保持接线；空态经 StateView 自动进入插画层，不在 Pages 直接拼插画。
    views = 0
    for p in sorted(PAGES.glob("*.xaml")):
        root = ET.parse(p).getroot()
        for el in root.iter():
            if _local(el) != "StateView":
                continue
            views += 1
            assert el.get("ActionInvoked"), f"{p.name} StateView 丢了 CTA 接线"
    assert views >= 5, f"StateView 实例过少：{views}"
    page_xaml = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in sorted(PAGES.glob("*.xaml")))
    assert "StateIllustration" not in page_xaml, "插画应只在 StateView 内部使用，页面不要复制装饰层"
    lib = _read(PAGES / "LibraryPage.xaml.cs")
    assert "EmptyState.Show(PageStates.LibraryEmpty())" in lib
    search = _read(PAGES / "SearchPage.xaml.cs")
    assert "PageStates.SearchInitial()" in search and "PageStates.SearchNoHits()" in search
    assert "EmptyState.Show(state)" in search
    # StateView 展示空态时隐藏旧 ◇ glyph，空态不再出现 glyph 与插画同时展示的重复装饰；加载/错误保留 glyph。
    cs = _read(CONTROLS / "StateView.xaml.cs")
    assert cs.index("StateArt.Show(state.Illustration);") < cs.index("StateGlyph.Visibility = state.Illustration")


def test_illustration_core_tests_are_registered() -> None:
    tests = _read(TESTS / "UxIllustrationTests.cs")
    for token in (
        "PageStates.Empty(\"h\", \"m\", \"a\")",
        "StateIllustrationKind.EmptyLibrary",
        "StateIllustrationKind.EmptySearch",
        "StateIllustrationKind.EmptySearchNoHits",
        "StateIllustrationKind.None",
        "library.HasAction",
        "initial.HasAction",
        "noHits.HasAction",
    ):
        assert token in tests, token
    states = _read(TESTS / "UxStatesTests.cs")
    assert "UxIllustrationTests.Run(check);" in states, "新 Core 测试必须由已注册的 UxStatesTests 调用"
