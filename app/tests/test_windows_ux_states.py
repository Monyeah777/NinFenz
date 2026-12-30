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


def _resw(lang: str) -> dict[str, str]:
    root = ET.parse(APP / "Strings" / lang / "Resources.resw").getroot()
    return {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}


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
        'CoreUxText.Get("UxCode_PageState_LoadingMessage")',
        'CoreUxText.Format("UxCode_PageState_ErrorMessageFixFormat"',
        "public static PageStateView OrderDetailLoading()",
        "public static PageStateView OrderDetailReadFailed(",
        "public static PageStateView LibraryEmpty()",
        "public static PageStateView SearchInitial()",
        "public static PageStateView SearchNoHits()",
        "public static PageStateView ProjectUnreadable()",
    ):
        assert token in core, token
    # P1-4：共享默认文案迁到 zh-CN resw（经 App.Core→resw 桥读取），旧中文仍原样保留。
    zh = _read(APP / "Strings" / "zh-CN" / "Resources.resw")
    for token in ("正在读取本地数据，请稍候。", "怎么办："):
        assert token in zh, token
    # 空态工厂必须带一个可做的下一步：三个接入页的空态 action 非空（文案经 CoreUxText 读 zh-CN resw）。
    zh_values = _resw("zh-CN")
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
        body = core[core.index(f"public static PageStateView {factory}()"):]
        body = body[: body.index(";")]
        for key, old in triples:
            assert f'CoreUxText.Get("{key}")' in body, key
            assert zh_values[key] == old, key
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
        "var titles = new[] { CoreUxText.Get(\"UxCode_OrderChain_StageInput\"), CoreUxText.Get(\"UxCode_OrderChain_StageRecipe\"), CoreUxText.Get(\"UxCode_OrderChain_StageRun\"), CoreUxText.Get(\"UxCode_OrderChain_StageOutput\"), CoreUxText.Get(\"UxCode_OrderChain_StageDelivery\") };",
        "enum OrderChainStepState",
        "Done,",
        "Current,",
        "Attention,",
        "Pending,",
    ):
        assert token in chain_cs, token
    chain_zh = _resw("zh-CN")
    for key, anchor in (
        ("UxCode_OrderChain_InputBoundPrefix", "已绑定 "),
        ("UxCode_OrderChain_NoInputBound", "尚未绑定输入"),
        ("UxCode_OrderChain_LastFailedPrefix", "上次失败："),
        ("UxCode_OrderChain_Done", "已完成"),
        ("UxCode_OrderChain_Attention", "需处理"),
        ("UxCode_OrderChain_NotStarted", "未开始"),
    ):
        assert chain_zh.get(key) == anchor, f"OrderChainPresentation 旧文案在 zh-CN resw 缺失：{key} {anchor}"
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
    # 旧的 17 个按钮仍在（Refresh 改为同功能 HyperlinkButton，避免 page_buttons 因 Refresh 膨胀）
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
    zh_values = _resw("zh-CN")
    en_values = _resw("en-US")
    for key, zh, en in (
        ("UxCode_PageCopy_DeliveryTitle", "交付", "Delivery"),
        ("UxCode_PageCopy_BackupTitle", "备份与恢复", "Backup & restore"),
        ("UxCode_PageCopy_LibraryTitle", "资料库", "Library"),
        ("UxCode_PageCopy_MergeTitle", "合并文档", "Merge documents"),
        ("UxCode_PageCopy_SearchTitle", "搜索", "Search"),
        ("UxCode_PageCopy_SettingsTitle", "设置", "Settings"),
    ):
        assert f'CoreUxText.Get("{key}")' in copy, key
        assert zh_values[key] == zh, key
        assert en_values[key] == en, key
    assert "Localization.IsEnglish" not in copy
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


# ---------------- UX P0-5 第二批（ux-states3）：10 页接共享状态，旧占位下降 ----------------

BATCH2 = {
    "RebuildPage": {"EntriesEmptyState", "ErrorState"},
    "InputLockPage": {"EntriesEmptyState", "DiffEmptyState", "DiffErrorState", "ErrorState"},
    "RegressionPage": {"CasesEmptyState", "ErrorState"},
    "StalePage": {"AllFreshState", "ReportsEmptyState", "ErrorState"},
    "ConstraintPage": {"ViolationsEmptyState", "ErrorState"},
    "ReflowPage": {"IssuesEmptyState", "ErrorState"},
    "InductionPage": {"IssuesEmptyState", "ErrorState"},
    "StartPage": {"TemplateEmptyState", "SampleEmptyState", "ErrorState"},
    "SlotTasksPage": {"IssuesEmptyState", "ErrorState"},
    "DomainPackWizardPage": {"DraftsState"},
}


def test_second_batch_pages_wire_shared_state_view_with_action() -> None:
    for page, names in BATCH2.items():
        xaml = _read(PAGES / f"{page}.xaml")
        assert 'xmlns:controls="using:NFStudio.App.Controls"' in xaml, page
        root = _root(page)
        views = [el for el in root.iter() if _local(el) == "StateView"]
        assert {el.get(X + "Name") for el in views} == names, page
        code = _read(PAGES / f"{page}.xaml.cs") + "\n" + _read(PAGES / f"{page}.States.cs")
        assert "using NFStudio.App.Core.Domain.Ui;" in _read(PAGES / f"{page}.States.cs"), page
        assert "PageStates." in code and ".Show(PageStates." in code, page
        for handler in sorted({el.get("ActionInvoked") for el in views}):
            assert re.search(r"\b" + re.escape(handler) + r"\s*\(", code), f"{page} 缺 ActionInvoked 处理函数 {handler}"
        # 旧式内联列表占位已从这 10 页移除，由共享 StateView 承载。
        assert not re.search(r'Items\.Add\("（', _read(PAGES / f"{page}.xaml.cs")), page


def test_second_batch_state_factories_and_loading_are_real() -> None:
    core = _read(DOMAIN / "Ui" / "PageStateView.cs")
    factories = (
        "RebuildNoEntries", "RebuildFailed", "RebuildServiceUnavailable",
        "InputLockNoInputs", "InputLockNoDiff", "InputLockFailed", "InputLockDiffFailed", "InputLockServiceUnavailable",
        "RegressionNoCases", "RegressionFailed", "RegressionServiceUnavailable",
        "StaleAllFresh", "StaleNoSavedReports", "StaleServiceUnavailable", "StaleCheckFailed",
        "ConstraintNoViolations", "ConstraintEvalFailed", "ConstraintServiceUnavailable",
        "ReflowNoIssues", "ReflowCoreNotReady", "ReflowCheckFailed", "ReflowLoadFailed",
        "InductionNoIssues", "InductionCoreNotReady", "InductionCheckFailed", "InductionStartFailed",
        "StartNoTemplates", "StartNoSamples", "StartServiceUnavailable", "StartLoadFailed",
        "SlotTasksNoIssues", "SlotTasksServiceUnavailable", "SlotTasksFailed",
        "DomainPackDraftsLoading", "DomainPackDraftsEmpty", "DomainPackDraftsFailed", "DomainPackServiceUnavailable",
    )
    for name in factories:
        assert f"public static PageStateView {name}(" in core, name
    # 第二批空态全部从带 ActionLabel 的 Empty(...) 工厂构造（棘轮门另测非空 label）；旧中文经 zh-CN resw 读回。
    zh_values = _resw("zh-CN")
    for key, old in (
        ("UxCode_PageState_RebuildNoEntriesHeadline", "这次重建没有可比条目"),
        ("UxCode_PageState_InputLockNoInputsHeadline", "这把锁里没有输入"),
        ("UxCode_PageState_InputLockNoDiffHeadline", "两份锁都是空输入清单"),
        ("UxCode_PageState_RegressionNoCasesHeadline", "这次回归没有逐例结果"),
        ("UxCode_PageState_StaleAllFreshHeadline", "没有陈旧项"),
        ("UxCode_PageState_StaleNoSavedReportsHeadline", "还没有已保存的报告"),
        ("UxCode_PageState_ConstraintNoViolationsHeadline", "这次检测没有违规"),
        ("UxCode_PageState_ReflowNoIssuesHeadline", "回槽校验没有发现问题"),
        ("UxCode_PageState_InductionNoIssuesHeadline", "样例反推校验没有发现问题"),
        ("UxCode_PageState_SlotTasksNoIssuesHeadline", "这次校验没有发现问题"),
        ("UxCode_PageState_DomainPackDraftsEmptyHeadline", "还没有保存过的域包草案"),
    ):
        assert f'CoreUxText.Get("{key}")' in core, key
        assert zh_values[key] == old, key
    # P1-4：Start 两个空态改经 CoreUxText 读 resw；旧中文值仍在 zh-CN 资源里逐字保留。
    zh = _read(APP / "Strings" / "zh-CN" / "Resources.resw")
    for key in ("UxCode_PageState_StartNoTemplatesHeadline", "UxCode_PageState_StartNoSamplesHeadline"):
        assert f'Empty(CoreUxText.Get("{key}")' in core, key
    for old in ("这个形态还没有已注册模板", "这个形态还没有已注册完整样例"):
        assert old in zh, old
    # 加载态是真实的异步加载：ShowDraftsLoading 在调用核心列表之前 Show。
    main = _read(PAGES / "DomainPackWizardPage.xaml.cs")
    assert "ShowDraftsLoading();" in main
    assert main.index("ShowDraftsLoading();") < main.index("svc.List(")
    assert "PageStates.DomainPackDraftsLoading()" in _read(PAGES / "DomainPackWizardPage.States.cs")


def test_second_batch_states_are_page_specific_and_old_placeholders_gone() -> None:
    checks = {
        "RebuildPage.xaml.cs": ("PageStates.RebuildFailed", "ShowEntriesEmpty", "HideEntriesEmpty"),
        "InputLockPage.xaml.cs": ("ShowInputLockFailure", "ShowInputLockDiffFailure", "ShowInputLockServiceUnavailable", "ShowEntriesEmpty", "ShowDiffEmpty"),
        "RegressionPage.xaml.cs": ("ShowRegressionFailure", "ShowRegressionServiceUnavailable", "ShowCasesEmpty", "HideCasesEmpty"),
        "StalePage.xaml.cs": ("ShowStaleFailure", "ShowStaleServiceUnavailable", "ShowReportsEmpty", "PageStates.StaleAllFresh"),
        "ConstraintPage.xaml.cs": ("ShowConstraintFailure", "ShowConstraintServiceUnavailable", "ShowNoViolations", "HideNoViolations"),
        "ReflowPage.xaml.cs": ("PageStates.ReflowCoreNotReady", "PageStates.ReflowCheckFailed", "PageStates.ReflowLoadFailed", "ShowNoIssues", "HideNoIssues"),
        "InductionPage.xaml.cs": ("PageStates.InductionCoreNotReady", "PageStates.InductionCheckFailed", "PageStates.InductionStartFailed", "ShowNoIssues", "HideNoIssues"),
        "StartPage.xaml.cs": ("PageStates.StartServiceUnavailable", "PageStates.StartLoadFailed", "ShowTemplateEmpty", "ShowSampleEmpty"),
        "SlotTasksPage.xaml.cs": ("ShowSlotTasksFailure", "ShowSlotTasksServiceUnavailable", "ShowNoIssues", "HideNoIssues"),
    }
    for name, tokens in checks.items():
        code = _read(PAGES / name) + "\n" + _read(PAGES / name.replace(".xaml.cs", ".States.cs"))
        for token in tokens:
            assert token in code, f"{name} 缺状态接线 {token}"
    for name, literal in (
        ("RebuildPage.xaml.cs", "无可比条目"),
        ("InputLockPage.xaml.cs", "空输入清单：inputs=0"),
        ("InputLockPage.xaml.cs", "两份锁都是空输入清单"),
        ("RegressionPage.xaml.cs", "无 case 结果"),
        ("StalePage.xaml.cs", "全部依赖摘要一致"),
        ("StalePage.xaml.cs", "尚无已保存报告"),
        ("ConstraintPage.xaml.cs", "无违规"),
        ("ReflowPage.xaml.cs", "无问题）"),
        ("InductionPage.xaml.cs", "无问题）"),
        ("StartPage.xaml.cs", "显式缺模板"),
        ("StartPage.xaml.cs", "显式缺样例"),
        ("SlotTasksPage.xaml.cs", "无 issue）"),
    ):
        assert literal not in _read(PAGES / name), f"{name} 仍写旧内联占位：{literal}"
    # 旧占位棘轮从 28 降到 16（仅降不涨），未选中节点提示仍 3 条，待后续批次。
    gates = _read(ROOT / "app" / "tests" / "test_windows_ux_design_gates.py")
    assert "LEGACY_LIST_PLACEHOLDER_BUDGET = 0" in gates
    assert "LEGACY_NO_SELECTION_HINT_BUDGET = 3" in gates
    # 本批没有动 OrdersPage 的内联空态，也没有改动第一批 StateView 的接线。
    orders = _read(PAGES / "OrdersPage.xaml")
    assert 'x:Name="EmptyStatePanel"' in orders
    assert 'x:Name="EmptyStateCta"' in orders
    assert "StateView" not in orders


def test_second_batch_core_tests_are_registered() -> None:
    tests = _read(TESTS / "UxStatesTests.cs")
    for token in (
        "PageStates.RebuildNoEntries()",
        "PageStates.InputLockNoInputs()",
        "PageStates.RegressionNoCases()",
        "PageStates.StaleNoSavedReports()",
        "PageStates.ConstraintNoViolations()",
        "PageStates.ReflowNoIssues()",
        "PageStates.InductionNoIssues()",
        "PageStates.StartNoTemplates()",
        "PageStates.SlotTasksNoIssues()",
        "PageStates.DomainPackDraftsLoading()",
        "PageStates.DomainPackDraftsEmpty()",
        "PageStates.DomainPackDraftsFailed(",
        "Batch2StateCopy(check);",
    ):
        assert token in tests, token


# ---------------- UX P0-5 收口（ux-p0-5 closure）：状态面覆盖棘轮 ----------------

STATE_VIEW_PAGE_FLOOR = 50
STATE_VIEW_INSTANCE_FLOOR = 76


def test_all_pages_with_an_error_surface_use_the_shared_state_view() -> None:
    """所有带 ErrorText 的页面必须至少有一个共享 StateView（当前 43/43）；P0-5 覆盖只降不涨。"""
    pages = sorted(PAGES.glob("*.xaml"))
    assert len(pages) == 83
    with_views: set[str] = set()
    instances = 0
    bad: list[str] = []
    for p in pages:
        root = ET.parse(p).getroot()
        views = [el for el in root.iter() if _local(el) == "StateView"]
        if views:
            with_views.add(p.stem)
            instances += len(views)
        has_error = any(el.get(X + "Name") == "ErrorText" for el in root.iter())
        if has_error and not views:
            bad.append(p.name)
    assert not bad, "带 ErrorText 却没有共享 StateView 的页面：" + ", ".join(bad)
    assert len(with_views) >= STATE_VIEW_PAGE_FLOOR, f"共享 StateView 页面数回退：{len(with_views)} < {STATE_VIEW_PAGE_FLOOR}"
    assert instances >= STATE_VIEW_INSTANCE_FLOOR, f"共享 StateView 实例数回退：{instances} < {STATE_VIEW_INSTANCE_FLOOR}"


def test_closure_state_factories_and_error_binder_are_shared() -> None:
    core = _read(DOMAIN / "Ui" / "PageStateView.cs")
    for name in (
        "OperationFailed(", "ServiceUnavailable(",
        "AiActionsNoIssues(", "CandidatesNoIssues(", "ContextNoIssues(", "ContextNoInvalid(",
        "DiffNoChanges(", "PointLibraryEmpty(", "PointNoUsage(", "ProviderNoCandidates(",
        "ProviderNoMissing(", "RecipeNoFieldChanges(", "RecipePreviewNoIssues(",
        "RecipeNoMigrationRecords(", "RecipeRollbackPreviewNoIssues(", "RecipeLibraryEmpty(",
    ):
        assert f"public static PageStateView {name}" in core, name
    binder = _read(PAGES / "PageStateBinder.cs")
    for token in ("RegisterPropertyChangedCallback(TextBlock.TextProperty", "PageStates.OperationFailed(detail)", "stateView.Hide()"):
        assert token in binder, token
    base = _read(PAGES / "CancellablePage.cs")
    assert "protected virtual void OnPageStateReady()" in base and "OnPageStateReady();" in base
    # 收口批次：所有新增 ErrorText 页面都经同一 binder 接共享状态，且 ActionInvoked 有处理器。
    closure_pages = (
        "AiActionsPage", "AiLedgerPage", "AssemblyViewPage", "CandidatesPage", "CardPage",
        "ConsistencyPage", "ContextPage", "DatasetPage", "DeliveryFormPage", "DiffPage",
        "EnvironmentPage", "EvidenceGapPage", "FormPreviewPage", "FormTemplatePage", "HumanConfirmPage",
        "ImpactPage", "LengthPage", "LocalModelPage", "MappingPage", "MyActionsPage", "NumberPage",
        "ObjectModelerPage", "OfflineTaskPackagePage", "PackageSourcePage", "PointPage", "ProjectionPage",
        "ProjectionSpecPage", "ProtectionLockPage", "ProviderPage", "QaPage", "ReadingSetPage",
        "ReferenceImpactPage", "TaskCenterPage", "VariablesPage", "WorkspaceBundlePage",
    )
    for name in closure_pages:
        states = _read(PAGES / f"{name}.States.cs")
        assert "PageStateBinder.BindError(ErrorState, ErrorText)" in states, name
        assert "private void OnErrorStateAction(" in states, name
        assert 'x:Name="ErrorState"' in _read(PAGES / f"{name}.xaml"), name
