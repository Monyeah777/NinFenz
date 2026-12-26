"""A-02：DomainPackWizardPage 接入 typed DomainPackWizardPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. DomainPackWizardPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json）。
2. 草案列表/模板/查重/新建/复制/编辑文件/改标题/校验/安装/仓库全部经 Domain/DomainPackWizard 的 typed view model 与 parser。
3. Domain/DomainPackWizard 无 UI 依赖，边界解析只在 App.Core 内做；页面保留 XAML 控件名/事件/旧文案。
4. A-05 取消 token 与第二批 StateView 接线不被回退（PageOps.RunAsync(lease…svc.List(ct)…ShowDraftsLoading）。
5. core 测试接线存在。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "DomainPackWizard"
PAGE = SRC / "NFStudio.App" / "Pages" / "DomainPackWizardPage.xaml.cs"
STATES = SRC / "NFStudio.App" / "Pages" / "DomainPackWizardPage.States.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "DomainPackWizardPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw_text() -> str:
    import xml.etree.ElementTree as ET
    root = ET.parse(RESW_ZH).getroot()
    values = []
    for data in root.findall("data"):
        node = data.find("value")
        if node is not None and node.text:
            values.append(node.text.replace("\r", "").replace("\n", "\\n"))
    return "\n".join(values)


def test_domainpack_wizard_domain_files_exist() -> None:
    for name in (
        "DomainPackViews.cs",
        "DomainPackText.cs",
        "DomainPackViewParser.cs",
        "DomainPackWizardPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 DomainPackWizard typed 领域文件 {name}"
    assert (TESTS / "DomainPackWizardViewTests.cs").is_file(), "缺少 DomainPackWizardViewTests"


def test_domainpack_wizard_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in (
        "System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
        "JsonException", "GetValue<",
    ):
        assert forbidden not in page, f"DomainPackWizardPage.xaml.cs 仍含 {forbidden}"
    for old_edge in ("Truth(", ".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", " as JsonObject", "[\"drafts\"]"):
        assert old_edge not in page, f"DomainPackWizardPage.xaml.cs 仍含旧本地解析边 {old_edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "DomainPackWizardPage.xaml.cs 仍出现 JSON 类型名"


def test_domainpack_wizard_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "DomainPackWizardPageViewModel",
        "new DomainPackWizardPageViewModel(svc)",
        "vm.ParseList(r)",
        "vm.Templates()",
        "vm.Show(_ids[i])",
        "vm.Repo()",
        "vm.Check(",
        "vm.New(",
        "vm.Copy(",
        "vm.EditFile(",
        "vm.EditParams(",
        "vm.Validate(",
        "vm.Install(",
        "DomainPackDraftView",
        "DomainPackFileView",
        "ApplyDoc(doc,",
    ):
        assert needle in page, f"DomainPackWizardPage 未接 typed view model：{needle}"
    assert "_doc.Params" in page, "DomainPackWizardPage OnEditTitle 未经 typed draft.Params 读参数"
    assert "call.Response" in page, "DomainPackWizardPage 未用保留的 CoreResponse 走旧 Err 文案"
    assert "Err(" in page and "PageUi" not in page, "DomainPackWizardPage 旧 Err 文案锚点缺失"

    vm = _read(DOMAIN / "DomainPackWizardPageViewModel.cs")
    for needle in (
        "DomainPackCall<T>", "DomainPackWizardPageViewModel", "DomainPackWizardService", "CoreResponse",
        "DomainPackCall<DomainPackListView> ParseList(CoreResponse response)",
        "DomainPackCall<DomainPackTemplateView> Templates()",
        "DomainPackCall<DomainPackDraftView> Show(string id)",
        "DomainPackCall<DomainPackRepoView> Repo()",
        "DomainPackCall<DomainPackCheckView> Check(",
        "DomainPackCall<DomainPackDraftView> New(",
        "DomainPackCall<DomainPackDraftView> Copy(",
        "DomainPackCall<DomainPackDraftView> EditParams(",
        "DomainPackCall<DomainPackDraftView> EditFile(",
        "DomainPackCall<DomainPackDraftView> Validate(string id)",
        "DomainPackCall<DomainPackDraftView> Install(string id, bool confirmed = false)",
    ):
        assert needle in vm, f"DomainPackWizardPageViewModel 缺 {needle}"
    for call in (
        "_service.Templates()", "_service.Show(id)", "_service.Repo()",
        "_service.Check(", "_service.New(", "_service.Copy(", "_service.EditParams(",
        "_service.EditFile(", "_service.Validate(id)", "_service.Install(id, confirmed)",
    ):
        assert call in vm, f"DomainPackWizardPageViewModel 未保留服务调用 {call}"
    assert "Microsoft.UI.Xaml" not in vm
    assert "DomainPackViewParser." in vm


def test_domainpack_wizard_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/DomainPackWizard 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        code = "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith("//"))
        assert "JsonObject" not in code and "JsonNode" not in code, f"{name} 应只读 JsonElement，不碰旧 JSON 节点树"
    views = texts["DomainPackViews.cs"]
    for name in (
        "DomainPackTemplateRefView", "DomainPackBasisView", "DomainPackAllocationView",
        "DomainPackDerivedFromView", "DomainPackParamsView", "DomainPackCheckItemView", "DomainPackIssueView",
        "DomainPackValidationView", "DomainPackFileView", "DomainPackInstallView", "DomainPackDraftView",
        "DomainPackDraftRowView", "DomainPackListView", "DomainPackConflictView", "DomainPackSuggestionsView",
        "DomainPackCheckView", "DomainPackTemplateView", "DomainPackRepoView",
    ):
        assert name in views, f"DomainPackViews 缺 typed view {name}"
    parser = texts["DomainPackViewParser.cs"]
    for needle in (
        "DomainPackViewParser", "DomainPackListView? List(CoreResponse response)",
        "DomainPackDraftView? Draft(CoreResponse response)", "DomainPackCheckView? Check(CoreResponse response)",
        "DomainPackTemplateView? Templates(CoreResponse response)", "DomainPackRepoView? Repo(CoreResponse response)",
        "DomainPackText.Root(response)", "DomainPackText.ObjectItems", "DomainPackText.Truth",
        "ParseValidation", "ParseBasis", "ParseAllocation", "ParseInstall", "ParseParams",
    ):
        assert needle in parser, f"DomainPackViewParser 缺 {needle}"
    text = texts["DomainPackText.cs"]
    for needle in (
        "DomainPackText", "Root(CoreResponse response)", "JsonSerializer.SerializeToElement(result)",
        "NodeText(", "Truth(", "ObjectItems(", "ArrayCount(", "ValueKind == JsonValueKind.Object",
        "string.Equals(value.GetString(), \"true\", StringComparison.OrdinalIgnoreCase)",
    ):
        assert needle in text, f"DomainPackText 缺 {needle}"


def test_domainpack_wizard_page_keeps_handlers_old_copy_and_a05_stateview_wiring() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    states = _read(STATES)
    all_handlers = page + "\n" + states + "\n" + _read(PAGE_BACK)
    for handler in (
        "OnBack", "OnCheck", "OnNew", "OnTemplates", "OnCopy", "OnEditTitle", "OnEditFile", "OnValidate",
        "OnInstall", "OnRepo", "OnRefreshList", "OnFileSelected", "OnDraftSelected", "OnDraftsAction",
    ):
        assert handler in xaml or handler in states, f"DomainPackWizardPage 的事件接线缺失 {handler}"
        assert handler in all_handlers, f"DomainPackWizardPage 缺处理器 {handler}"
    for control in (
        "BackButton", "RootText", "StatusText", "ErrorText", "DomainBox", "CategoryBox", "PackIdBox",
        "TitleBox", "ModulePrefixBox", "VersionBox", "LicenseBox", "LanguageBox", "DescriptionBox",
        "ModuleCountBox", "PipelineCountBox", "AssetCountBox", "SampleCountBox", "CheckButton", "NewButton",
        "TemplatesButton", "CheckResultText", "TemplatesText", "SourcePackBox", "CopyPackIdBox",
        "CopyCategoryBox", "CopyTitleBox", "CopyButton", "DraftIdText", "StateText", "DigestText",
        "TemplateText", "AllocationText", "ProvenanceText", "FilesList", "EditTitleBox", "EditTitleButton",
        "FilePathBox", "FileContentBox", "EditFileButton", "ValidateButton", "CheckSummaryText",
        "IssuesList", "InstallConfirmCheck", "InstallButton", "InstalledText", "RepoButton", "RepoText",
        "RefreshListButton", "DraftsList", "DraftsState",
    ):
        assert 'x:Name="' + control + '"' in xaml, f"DomainPackWizardPage.xaml 缺控件 {control}"
    copy_text = page + "\n" + _resw_text()
    for anchor in (
        "数据根：", "草案存 domain_packs/drafts/<dpd_id>.json", "本地仓库视图 domain_packs/local_repo",
        "community/* 源包只读", "正在刷新已保存草案列表", "已重开草案 ", "state=", "draft_digest=",
        "validated_digest=", "(未校验)", "(无：未通过)", "模板：", "分配：模块 ", "provenance：params_digest=",
        "tree_digest=", "校验：", "尚未校验：点「实跑校验」", "修复指引：", "已安装到本地库：",
        "nf combine workbench catalog --repo ", "参数错误： ", "查重通过（可生成）：",
        "编号查重通过：无冲突，可生成完整草案。", "查重未通过：",
        "编号冲突：不可继续生成；请按冲突项与候选改号后重试。", "内置模板 ",
        "已生成完整草案（6 类文件）", "正在从现有包复制：", "已复制为新 id 草案", "已载入文件 ",
        "已保存文件修改：旧 validation 已失效（state=stale）", "已改标题并重新渲染（→ stale）",
        "正在运行内置校验…", "校验通过（validated）：ok=true，可勾选确认后安装。",
        "校验未通过（invalid）：ok=false，issues 已列出 path 与修复指引；修正后须重新校验。",
        "安装被拒：请先勾选「我确认…」再点安装（无确认零副作用）。", "已安装：",
        "安装失败（不覆盖/已回滚）：", "本地仓库视图失败：",
    ):
        assert anchor in copy_text, f"DomainPackWizardPage 缺旧文案锚点（页面或 zh resw） {anchor!r}"
    for anchor in ("IsEnabled = state == \"validated\"", "InstallConfirmCheck.IsChecked != true", "不只靠颜色", "读屏"):
        assert anchor in page, f"DomainPackWizardPage 缺行为锚点 {anchor}"
    # A-05：取消 token 仍从页面经 BackgroundWork 进入 Core 服务（经 typed VM.List(ct)）。
    assert "PageOps.RunAsync(lease" in page, "A-05 PageOps.RunAsync(lease 被回退"
    assert "BackgroundWork.Run(" in page, "A-05 BackgroundWork.Run( 被回退"
    assert "svc.List(ct)" in page, "A-05 svc.List(ct) 取消 token 锚点被回退"
    assert "PageOps.IsCurrent(lease)" in page, "A-05 stale 判定被回退"
    assert 'App.ReportUiException(ex, "DomainPackWizardPage.LoadDrafts")' in page, "A-05 UI 异常上报被回退"
    assert page.index("ShowDraftsLoading();") < page.index("svc.List("), "加载态必须先于核心列表调用"
    # UX P0-5 第二批 StateView 接线仍是 States 分部里的共享状态。
    for needle in ("PageStates.DomainPackDraftsLoading()", "PageStates.DomainPackDraftsEmpty()",
                   "PageStates.DomainPackDraftsFailed(detail)", "PageStates.DomainPackServiceUnavailable(_svc.Error)",
                   "DraftsState.Show(", "DraftsState.Hide()"):
        assert needle in states, f"DomainPackWizardPage.States.cs 缺 StateView 接线 {needle}"


def test_domainpack_wizard_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "DomainPackWizardViewTests.Run(Check)" in program, "Program.cs 未接 DomainPackWizardViewTests"
    tests = _read(TESTS / "DomainPackWizardViewTests.cs")
    for needle in (
        "DomainPackText.Read", "DomainPackText.Truth", "DomainPackText.ObjectItems", "DomainPackText.ArrayCount",
        "DomainPackText.Root", "DomainPackViewParser.List", "DomainPackViewParser.Draft",
        "DomainPackViewParser.Check", "DomainPackViewParser.Templates", "DomainPackViewParser.Repo",
        "wizard draft copied_from", "wizard check conflict", "wizard list typed parsed",
    ):
        assert needle in tests, f"DomainPackWizardViewTests 未覆盖 {needle}"
