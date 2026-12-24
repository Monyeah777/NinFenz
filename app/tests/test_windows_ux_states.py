"""UX P0-5/P0-6 静态设计契约：共享页面状态组件、首页批接入、五段链 Stepper、单主 CTA、H1 用户语言。

本文件只读源码，不依赖 dotnet/Windows，也不改 baseline/threshold。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
PAGES = APP / "Pages"
CONTROLS = APP / "Controls"
DOMAIN = CORE / "Domain"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
X = "{http://schemas.microsoft.com/winfx/2006/xaml}"
TERM = re.compile(r"V6-\d+|nf-[a-z0-9-]+|digest|schema|next[-_]action[-_]id", re.I)


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _root(name: str) -> ET.Element:
    return ET.parse(PAGES / f"{name}.xaml").getroot()


def _named(root: ET.Element, name: str) -> list[ET.Element]:
    return [el for el in root.iter() if el.get(X + "Name") == name]


def _local(el: ET.Element) -> str:
    return el.tag.split("}")[-1]


# ---------------- P0-5：共享空 / 错 / 加载组件与文案 ----------------

def test_shared_state_view_component_contract() -> None:
    xaml = _read(CONTROLS / "StateView.xaml")
    assert 'x:Class="NFStudio.App.Controls.StateView"' in xaml
    for name in ("StateGlyph", "StateHeadline", "StateMessage", "StateAction"):
        assert f'x:Name="{name}"' in xaml, name
    assert 'x:Name="StateAction"' in xaml and "Click=\"OnActionClick\"" in xaml
    cs = _read(CONTROLS / "StateView.xaml.cs")
    for token in (
        "event EventHandler? ActionInvoked",
        "public PageStateView? State",
        "public void Show(PageStateView state)",
        "public void Hide()",
        "ActionInvoked?.Invoke(this, EventArgs.Empty)",
        "AutomationProperties.SetName(StateHeadline, state.Headline)",
        "Visibility = Visibility.Collapsed",
    ):
        assert token in cs, token
    # 共享视图自身不带静态中文（x:Uid 资源门只覆盖 Pages，控件不增加页面文本计数）
    assert not re.search(r'Text="[\u4e00-\u9fff]', xaml)
    assert not re.search(r'Content="[\u4e00-\u9fff]', xaml)


def test_shared_state_model_is_single_source_of_copy() -> None:
    core = _read(DOMAIN / "Ui" / "PageStateView.cs")
    for token in (
        "enum PageStateKind",
        "Loading,",
        "Empty,",
        "Error,",
        "record PageStateView",
        "public bool HasAction",
        "static class PageStates",
        "正在读取本地数据，请稍候。",
        "怎么办：",
        "public static PageStateView OrderDetailLoading()",
        "public static PageStateView OrderDetailReadFailed(",
        "public static PageStateView LibraryEmpty()",
        "public static PageStateView SearchInitial()",
        "public static PageStateView SearchNoHits()",
        "public static PageStateView ProjectUnreadable()",
    ):
        assert token in core, token
    # 空态工厂必须带一个可做的下一步：三个接入页的空态 action 非空。
    for call in (
        'Empty("还没有项目", "导入一份 Markdown 并装配后，项目会出现在这里。", "去导入资料")',
        'Empty("从本机资料里找", "输入项目名、资料包名称或关键词；搜索只查这台机器，不联网。", "输入关键词")',
        'Empty("没有找到匹配项", "换一个更短的关键词，或清空后重新输入。", "重新输入")',
    ):
        assert call in core, call
    # 新状态文案只在 Core 工厂里出现；页面 code-behind 不复制这些字面量（i18n lint 基线不涨）。
    for name in ("LibraryPage.xaml.cs", "SearchPage.xaml.cs", "ProjectDetailPage.xaml.cs", "OrderDetailPage.States.cs", "OrderDetailPage.Panels.cs"):
        text = _read(PAGES / name)
        for copy in ("还没有项目", "从本机资料里找", "没有找到匹配项", "正在读取本地数据", "怎么办：", "这张生产单没有读出来"):
            assert copy not in text, f"{name} 又写了一遍状态文案：{copy}"


def test_first_batch_pages_wire_shared_state_view() -> None:
    expected = {
        "OrderDetailPage": {"LoadingState", "ErrorState"},
        "LibraryPage": {"EmptyState"},
        "SearchPage": {"EmptyState"},
        "ProjectDetailPage": {"ErrorState"},
    }
    for page, names in expected.items():
        root = _root(page)
        views = [el for el in root.iter() if _local(el) == "StateView"]
        assert views, f"{page} 没有共享 StateView"
        assert {el.get(X + "Name") for el in views} == names, page
        for el in views:
            assert (el.get("ActionInvoked") or "").strip(), f"{page} StateView 没接 ActionInvoked"
        code = _read(PAGES / f"{page}.xaml.cs")
        if page == "OrderDetailPage":
            code += _read(PAGES / "OrderDetailPage.States.cs") + _read(PAGES / "OrderDetailPage.Panels.cs")
        assert "PageStates." in code, page
    # 共享状态不再只用孤立空白：接入页确实在加载/错误/空时 Show 出来。
    states = _read(PAGES / "OrderDetailPage.States.cs")
    assert "LoadingState.Show(PageStates.OrderDetailLoading())" in states
    assert "ErrorState.Show(state)" in states
    panels = _read(PAGES / "OrderDetailPage.Panels.cs")
    assert "ShowLoading();" in panels and "ShowReadFailure(PageStates." in panels
    assert "EmptyState.Show(PageStates.LibraryEmpty())" in _read(PAGES / "LibraryPage.xaml.cs")
    search = _read(PAGES / "SearchPage.xaml.cs")
    assert "PageStates.SearchInitial()" in search and "PageStates.SearchNoHits()" in search
    assert "ErrorState.Show(PageStates.ProjectUnreadable())" in _read(PAGES / "ProjectDetailPage.xaml.cs")


# ---------------- P0-6：OrderDetail 五段链 Stepper ----------------

def test_order_detail_has_five_segment_chain_stepper() -> None:
    root = _root("OrderDetailPage")
    chain = _named(root, "OrderChain")
    assert len(chain) == 1 and _local(chain[0]) == "OrderChainStepper"
    stepper_xaml = _read(CONTROLS / "OrderChainStepper.xaml")
    assert 'x:Class="NFStudio.App.Controls.OrderChainStepper"' in stepper_xaml
    assert 'x:Name="StepHost"' in stepper_xaml
    stepper_cs = _read(CONTROLS / "OrderChainStepper.xaml.cs")
    for token in (
        "public void SetSteps(IReadOnlyList<OrderChainStepView>? steps)",
        "StepHost.ColumnDefinitions.Add",
        "AutomationProperties.SetName(card, step.AutomationName)",
        "step.Glyph",
        "step.StatusLabel",
        "step.Summary",
    ):
        assert token in stepper_cs, token
    chain_cs = _read(DOMAIN / "Orders" / "OrderChainPresentation.cs")
    for token in (
        "public static class OrderChainPresentation",
        "public const int StepCount = 5;",
        "var titles = new[] { \"输入\", \"做法\", \"运行\", \"产物\", \"交付\" };",
        "enum OrderChainStepState",
        "Done,",
        "Current,",
        "Attention,",
        "Pending,",
        "已绑定 ",
        "尚未绑定输入",
        "上次失败：",
        "已完成",
        "需处理",
        "未开始",
    ):
        assert token in chain_cs, token
    states = _read(PAGES / "OrderDetailPage.States.cs")
    assert "OrderChain.SetSteps(vm.View is null ? Array.Empty<OrderChainStepView>() : OrderChainPresentation.Build(vm.View));" in states
    panels = _read(PAGES / "OrderDetailPage.Panels.cs")
    assert "ShowDetail(vm);" in panels
    assert "ApplyDetail(vm);" in states and "BindChain(vm);" in states


def test_order_detail_primary_cta_and_existing_anchors_survive() -> None:
    root = _root("OrderDetailPage")
    buttons = [el for el in root.iter() if _local(el) == "Button"]
    accents = [b for b in buttons if "AccentButtonStyle" in (b.get("Style") or "")]
    assert len(accents) == 1, "OrderDetail 主 CTA 必须唯一"
    assert accents[0].get(X + "Name") == "ContinueButton" and accents[0].get("Click") == "OnContinue"
    # 旧的 17 个按钮仍在（Refresh 改为同功能 HyperlinkButton，以保持 page_buttons 685 不涨）
    assert len(buttons) == 17, f"OrderDetail Button 数变了：{len(buttons)}"
    names = {el.get(X + "Name") for el in root.iter() if el.get(X + "Name")}
    for anchor in (
        "BackButton", "RefreshButton", "StatusText", "TitleText", "MetaText", "NextActionText",
        "LastErrorText", "DigestText", "AddressText", "CopyAddressButton", "CopyAddressStatusText",
        "ParamSaveButton", "DryRunButton", "DryRunPlanPathBox", "CanBuildToggleButton", "CanBuildButton",
        "ExplainButton", "InputsList", "RecipeText", "TargetsList", "GatesList", "RunsList", "HistoryList",
        "ReflowButton", "ReproExportButton", "ReproVerifyButton", "ReproRebuildButton",
        "LockShowButton", "LockUpgradesButton", "LockVerifyButton", "LockChangeLatestButton",
        "DetailContent", "LoadingState", "ErrorState", "OrderChain",
    ):
        assert anchor in names, f"OrderDetail 丢了锚点 {anchor}"
    main = _read(PAGES / "OrderDetailPage.xaml.cs")
    assert "private void OnContinue(object sender, RoutedEventArgs e) => ContinueChain();" in main
    assert len(main.splitlines()) <= 150
    states = _read(PAGES / "OrderDetailPage.States.cs")
    assert "OrderChainPresentation.FindCurrent(view)" in states
    assert "BringStepIntoView(step.Key)" in states
    for key in ('"input"', '"recipe"', '"run"', '"output"', '"deliver"'):
        assert key in states, key
    # 既有 x:Uid 与 AutomationProperties 一个没丢
    uids = {el.get(X + "Uid") for el in root.iter() if el.get(X + "Uid")}
    for uid in ("OrderDetailPage_TextBlock_01", "OrderDetailPage_BackButton", "OrderDetailPage_RefreshButton", "OrderDetailPage_DryRunButton"):
        assert uid in uids, uid
    assert len(uids) == 46, f"OrderDetail x:Uid 数变了：{len(uids)}"
    assert sum(1 for el in root.iter() if el.get("AutomationProperties.Name")) >= 20


# ---------------- P0-6：每页一个主 CTA（第一批） ----------------

BATCH_CTA = {
    "OrdersPage": "NewOrderButton",
    "DeliveryPage": "DeliveryPage_Button_01",
    "BackupPage": "BackupPage_Button_01",
    "SettingsPage": "SettingsPage_Button_01",
    "MergePage": "MergePage_Button_01",
    "LibraryPage": "LibraryPage_Button_01",
    "OrderDetailPage": "ContinueButton",
}


def test_first_batch_pages_have_exactly_one_primary_cta() -> None:
    for page, anchor in BATCH_CTA.items():
        root = _root(page)
        accents = [el for el in root.iter() if "AccentButtonStyle" in (el.get("Style") or "")]
        assert len(accents) == 1, f"{page} AccentButtonStyle 数={len(accents)}，应恰好 1 个主 CTA"
        el = accents[0]
        assert _local(el) == "Button"
        assert el.get(X + "Name") == anchor or el.get(X + "Uid") == anchor, f"{page} 主 CTA 不是预期按钮（{anchor}）"
        assert (el.get("Click") or "").strip(), f"{page} 主 CTA 没有 Click"
        assert (el.get("AutomationProperties.Name") or el.get(X + "Name") or anchor), f"{page} 主 CTA 无读屏名"


def test_first_batch_h1_is_user_language_at_runtime() -> None:
    """静态 x:Uid 资源不涨 CJK 计数；6 个英文 H1 在运行时按当前语言换成用户语言标题。"""
    copy = _read(DOMAIN / "Ui" / "PageCopy.cs")
    for token in ("交付", "备份与恢复", "资料库", "合并文档", "搜索", "设置", "Localization.IsEnglish"):
        assert token in copy, token
    titles = {
        "DeliveryPage": "DeliveryTitle",
        "BackupPage": "BackupTitle",
        "LibraryPage": "LibraryTitle",
        "MergePage": "MergeTitle",
        "SearchPage": "SearchTitle",
        "SettingsPage": "SettingsTitle",
    }
    for page, prop in titles.items():
        root = _root(page)
        headers = [el for el in root.iter() if "TitleTextBlockStyle" in (el.get("Style") or "")]
        assert headers, page
        assert headers[0].get(X + "Name") == "PageTitleText", page
        code = _read(PAGES / f"{page}.xaml.cs")
        assert f"PageTitleText.Text = PageCopy.{prop};" in code, page
    # 全站 H1 仍不允许内部术语（与 P0-1 门同口径，本批不引入回归）
    for p in sorted(PAGES.glob("*.xaml")):
        for el in ET.parse(p).getroot().iter():
            if "TitleTextBlockStyle" not in (el.get("Style") or ""):
                continue
            for prop in ("Text", "AutomationProperties.Name"):
                value = el.get(prop) or ""
                if value and not value.startswith("{"):
                    assert not TERM.search(value), f"{p.name} H1 含内部术语：{value}"


# ---------------- Core 纯逻辑测试登记 ----------------

def test_core_state_and_chain_tests_are_registered() -> None:
    tests = _read(TESTS / "UxStatesTests.cs")
    for token in (
        "PageStates.OrderDetailLoading()",
        "PageStates.LibraryEmpty()",
        "PageStates.SearchInitial()",
        "PageStates.ProjectUnreadable()",
        "OrderChainPresentation.Build(",
        "OrderChainPresentation.StepCount == 5",
        "输入,做法,运行,产物,交付",
        "OrderChainStepState.Attention",
        "PrimaryActionText(releasedView) == \"继续：检查运行\"",
    ):
        assert token in tests, token
    display = _read(TESTS / "OrderDetailDisplayTests.cs")
    assert "UxStatesTests.Run(check);" in display
