"""A-02：WorkbenchPage 全组 partial 接入 typed Domain/Workbench 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. WorkbenchPage.xaml.cs / .Ade.cs / .Agent.cs / .Assemble.cs / .Code.cs 不再直接接触 JSON
   （System.Text.Json / JsonObject / JsonNode / JsonArray / JsonValue / GetValue< / JsonElement / JsonDocument / JsonSerializer）。
2. 所有读写路径经 Domain/Workbench 的 typed view / parser / JsonObject 边界 / 文本助手；
   既有 IadeWorkspace / Agent / Production / ProductionWorkbench 调用与旧文案锚点仍在页面。
3. 旧 JSON 节点类型只允许出现在 WorkbenchJsonBoundary.cs（服务签名要求 JsonObject 的唯一薄边界）；
   Domain 其它文件 UI-free，且不使用 GetValue<。
4. XAML 控件名 / 事件处理器 / 旧方法体锚点不变。
5. Core 单测已接线并覆盖 parser / boundary parity / typed display。
6. WorkbenchPage.xaml.cs 保持 UxCode 资源化（CJK 字面量为 0）。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Workbench"
PAGES = SRC / "NFStudio.App" / "Pages"
XAML = PAGES / "WorkbenchPage.xaml"
PAGE_BACK = PAGES / "PageBack.g.cs"
SERVICE_IADE = SRC / "NFStudio.App.Core" / "IadeWorkspaceService.cs"
SERVICE_AGENT = SRC / "NFStudio.App.Core" / "AgentService.cs"
SERVICE_PROD = SRC / "NFStudio.App.Core" / "ProductionService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"

PAGE_FILES = (
    "WorkbenchPage.xaml.cs",
    "WorkbenchPage.Ade.cs",
    "WorkbenchPage.Agent.cs",
    "WorkbenchPage.Assemble.cs",
    "WorkbenchPage.Code.cs",
    "WorkbenchPage.NodeCanvas.cs",
    "WorkbenchPage.NodeMoves.cs",
    "WorkbenchPage.Nodes.cs",
    "WorkbenchPage.NodeReview.cs",
    "WorkbenchPage.NodeInspector.cs",
    "WorkbenchPage.NodeGroup.cs",
    "WorkbenchPage.NodeRoutes.cs",
)
DOMAIN_FILES = (
    "WorkbenchViews.cs",
    "WorkbenchJson.cs",
    "WorkbenchViewParser.cs",
    "WorkbenchModels.cs",
    "WorkbenchDisplay.cs",
    "WorkbenchJsonBoundary.cs",
    "AdePathPolicy.cs",
    "AdeArtifactApplier.cs",
    "AdeApplyCoordinator.cs",
    "WorkbenchAssembleFlow.cs",
    "AdeGraphProjector.cs",
)
JSON_NODE_FILES = tuple(n for n in DOMAIN_FILES if n != "WorkbenchJsonBoundary.cs")
CJK = re.compile(r"[\u4e00-\u9fff]")
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _pages_text() -> str:
    return "\n".join(_read(PAGES / name) for name in PAGE_FILES)


def _domain_text() -> str:
    return "\n".join(_read(DOMAIN / name) for name in DOMAIN_FILES)


def _zh_copy(*sources: str) -> str:
    """P1-4：页面/Domain 经 UxText/CoreUxText 引用的 zh-CN 文案；旧中文锚点从真实 resw 读回。"""
    resw = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Workbench 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def test_workbench_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Workbench typed 领域文件 {name}"


def test_workbench_pages_have_zero_json_types_or_parser_edges() -> None:
    for name in PAGE_FILES:
        text = _read(PAGES / name)
        for forbidden in (
            "System.Text.Json",
            "JsonObject",
            "JsonNode",
            "JsonArray",
            "JsonValue",
            "GetValue<",
            "JsonElement",
            "JsonDocument",
            "JsonSerializer",
            ".ToJsonString(",
            ".DeepClone(",
        ):
            assert forbidden not in text, f"{name} 仍含 {forbidden}"
        assert "using System.Text.Json" not in text, f"{name} 仍有 System.Text.Json using"


def test_workbench_page_resource_text_stays_in_main_partial() -> None:
    main = _read(PAGES / "WorkbenchPage.xaml.cs")
    left = [m.group(0) for m in re.finditer(r'"(?:[^"\\]|\\.)*"', main) if CJK.search(m.group(0))]
    assert not left, f"WorkbenchPage.xaml.cs 含 CJK 字面量：{left[:5]}"
    assert "UxText." in main
    for key in (
        "UxCode_Workbench_CoreNotLoaded",
        "UxCode_Workbench_AdeEntered",
        "UxCode_Workbench_DocumentOpened",
        "UxCode_Workbench_ImportFolderSummary",
        "UxCode_Workbench_RepairSummary",
        "UxCode_Workbench_Status_DocumentStats",
        "UxCode_Workbench_ModuleSchemaRequired",
        "UxCode_Workbench_ClaimNoSpan",
    ):
        assert key in main, f"WorkbenchPage.xaml.cs 缺 UxCode 资源锚点 {key}"

    agent = _read(PAGES / "WorkbenchPage.Agent.cs")
    agent_left = [m.group(0) for m in re.finditer(r'"(?:[^"\\]|\\.)*"', agent) if CJK.search(m.group(0))]
    assert not agent_left, f"WorkbenchPage.Agent.cs 含 CJK 字面量：{agent_left[:5]}"
    assert "UxText." in agent
    for key in (
        "UxCode_Workbench_AgentPlanCheckedWriteFormat",
        "UxCode_Workbench_AgentPlanNotGenerated",
        "UxCode_Workbench_AgentStepProgressFormat",
        "UxCode_Workbench_AgentAdeFilterSummaryFormat",
        "UxCode_Workbench_AgentCcosImportedFormat",
    ):
        assert key in agent, f"WorkbenchPage.Agent.cs 缺 UxCode 资源锚点 {key}"

    assemble = _read(PAGES / "WorkbenchPage.Assemble.cs")
    assemble_left = [m.group(0) for m in re.finditer(r'"(?:[^"\\]|\\.)*"', assemble) if CJK.search(m.group(0))]
    assert not assemble_left, f"WorkbenchPage.Assemble.cs 含 CJK 字面量：{assemble_left[:5]}"
    assert "UxText." in assemble
    for key in (
        "UxCode_Workbench_AssembleNoText",
        "UxCode_Workbench_AssembleAssetInsertedFormat",
        "UxCode_Workbench_AssembleCheckpointStatusFormat",
        "UxCode_Workbench_AssembleExportedFormat",
        "UxCode_Workbench_CoreNotLoaded",
        "UxCode_Workbench_Cancel",
    ):
        assert key in assemble, f"WorkbenchPage.Assemble.cs 缺 UxCode 资源锚点 {key}"

    ade = _read(PAGES / "WorkbenchPage.Ade.cs")
    ade_left = [m.group(0) for m in re.finditer(r'"(?:[^"\\]|\\.)*"', ade) if CJK.search(m.group(0))]
    assert not ade_left, f"WorkbenchPage.Ade.cs 含 CJK 字面量：{ade_left[:5]}"
    assert "UxText." in ade
    for key in (
        "UxCode_Workbench_SelectAdeNodeFirst",
        "UxCode_Workbench_RollbackFailed",
        "UxCode_Workbench_AdeTaskCreatedFormat",
        "UxCode_Workbench_AdeTaskNotGenerated",
        "UxCode_Workbench_AdeTaskStepAddedFormat",
        "UxCode_Workbench_AdeTaskStale",
        "UxCode_Workbench_AdeMultiStepAppliedFormat",
        "UxCode_Workbench_AdeNothingToRollback",
        "UxCode_Workbench_AdeArtifactRolledBackFormat",
        "UxCode_Workbench_AdeRolledBackFormat",
    ):
        assert key in ade, f"WorkbenchPage.Ade.cs 缺 UxCode 资源锚点 {key}"


def test_workbench_pages_use_typed_domain_for_every_path() -> None:
    text = _pages_text()
    # A-04：ADE 选节点写路径的 WorkbenchAdePatch / AdePatchCompact / AdePatchJson 搬进 Core Domain/Workbench。
    combined = text + "\n" + _domain_text()
    assert "using NFStudio.App.Core.Domain.Workbench;" in text
    for needle in (
        "WorkbenchDocumentView",
        "WorkbenchBlockView",
        "WorkbenchAnnotationView",
        "WorkbenchClaimView",
        "WorkbenchSearchHitView",
        "WorkbenchModule",
        "WorkbenchAgentPlan",
        "WorkbenchAgentStep",
        "WorkbenchArtifact",
        "WorkbenchAssembleInputs",
        "WorkbenchAdeTask",
        "WorkbenchAdePatch",
        "WorkbenchGraphView",
        "WorkbenchViewParser.",
        "WorkbenchJsonBoundary.",
        "WorkbenchDisplay.StepLine(",
    ):
        haystack = combined if needle == "WorkbenchAdePatch" else text
        assert needle in haystack, f"Workbench pages 未接 typed 域：{needle}"

    for parser in (
        "AgentExecute", "AgentReport", "Annotations", "Asset", "Checkpoint", "Claims", "DocumentId",
        "Documents", "FirstBlockId", "Graph", "ImportFolder", "ImportedCount", "Open", "Path", "Repair",
        "Search", "Stats", "Status", "Validation", "Verdict",
    ):
        assert f"WorkbenchViewParser.{parser}(" in text, f"Workbench pages 未用 WorkbenchViewParser.{parser}"

    for boundary in (
        "AdePatchCompact", "AdePatchJson", "AdeTaskJson", "AgentPlanObject", "AgentRunJson", "ArtifactObjects",
        "AssembleInputsObject", "AttachAssetProvenance", "AutoAgentSteps", "BuiltinAgentPlan", "ClaimObjects",
        "CreateAgentStep", "CustomAgentPlan", "ExportAgentPlan", "FormatJson", "MetaDigest", "ModuleIndented",
        "ModuleObject", "ModuleRunJson", "NormalizeAgentArgs", "ParseAgentRun", "ParseModule",
        "ParseModuleRunBlocksBefore", "ParseSearchHistory", "PlanSchema", "PlanView", "ProvenanceFor",
        "ProvenanceIndented", "SerializeSearchHistory", "SingleAgentStep",
    ):
        # SR-24：ModuleRunJson / SerializeSearchHistory 的调用随 WorkbenchPersistence 下沉到 Domain/Workbench（同一 typed 边界）。
        haystack = combined if boundary in ("AdePatchCompact", "AdePatchJson", "ModuleRunJson", "SerializeSearchHistory") else text
        if boundary == "ParseAgentRun":
            assert "_progress.Load()" in text and "AgentProgress.Accepted(" in text
            haystack = _read(DOMAIN / "AgentProgress.cs")
        assert f"WorkbenchJsonBoundary.{boundary}(" in haystack, f"Workbench pages 未走 JsonObject 边界 {boundary}"


def test_workbench_original_service_calls_and_workbench_flows_remain() -> None:
    text = _pages_text()
    for call in (
        "_svc.IadeWorkspace.Require().List()",
        "_svc.IadeWorkspace.Require().Stats()",
        "_svc.IadeWorkspace.Require().Open(",
        "_svc.IadeWorkspace.Require().ClaimList(",
        "_svc.IadeWorkspace.Require().ClaimCreate(",
        "_svc.IadeWorkspace.Require().ClaimUpdate(",
        "_svc.IadeWorkspace.Require().UpdateBlock(",
        "_svc.IadeWorkspace.Require().Annotate(",
        "_svc.IadeWorkspace.Require().Annotations(",
        "_svc.IadeWorkspace.Require().UpdateAnnotation(",
        "_svc.IadeWorkspace.Require().Repair()",
        "_svc.IadeWorkspace.Require().Search(",
        "_svc.IadeWorkspace.Require().ImportFile(",
        "_svc.IadeWorkspace.Require().ImportFolder(",
        "_svc.IadeWorkspace.Require().ImportText(",
        "_svc.IadeWorkspace.Require().RenameDocument(",
        "_svc.IadeWorkspace.Require().CreateAsset(",
        "_svc.IadeWorkspace.Require().VerifyAsset(",
        "_svc.IadeWorkspace.Require().WorkbenchGraph(",
        "_svc.IadeWorkspace.Require().CreateCcosTask(",
        "_svc.IadeWorkspace.Require().ImportCcosResult(",
        "_svc.Agent.Require().CheckPlanObject(",
        "_svc.Agent.Require().ExecutePlanObject(",
        "_svc.Production.Require().Validate(",
        "_svc.Production.Require().RunAssemble(",
        "_svc.Production.Require().ResumeAssemble(",
        "_svc.Production.Require().RollbackAssemble(",
        "_svc.Production.Require().AgentReport(",
        "workbench.Build(",
        "workbench.SetText(",
        "workbench.Export(",
        "workbench.Title = title",
        "workbench.LastUncited.Count",
        "AgentPolicyStore.ToGrant(_policy)",
        "AgentPolicyStore.ToJson(_policy)",
        "AgentPolicyStore.Resolve(_policy)",
        "WorkbenchLayoutStore.Normalize(_layout)",
        "WorkbenchSessionStore",
        "WorkbenchCodeOps.DiffLines(",
        "WorkbenchCodeOps.Check(",
    ):
        assert call in text, f"Workbench pages 缺既有服务/工作流调用：{call}"

    for method in (
        "OnLoaded", "OnNavigatedTo", "OnNavigatedFrom", "SaveSession", "RestoreSession", "Refresh",
        "OnDocSelected", "RefreshFormalModule", "FillAdeNodes", "OnAgentPlan", "OnAgentStep",
        "OnAgentLoadRun", "SaveAgentRun", "OnAgentExecute", "RunAssemble", "OnAdeTask",
        "OnAdeAddTaskStep", "OnAdeApply", "ApplyAdeTaskSteps", "ApplyAdeSelectedNode",
        "OnAdeRollback", "OnFormatCode", "RenderClaimPreview", "OnSelectClaimText", "OnClaimSelected",
        "ReviewClaim", "LoadSearchHistory", "PersistSearchHistory", "LoadSearchPage", "OnHitSelected",
    ):
        assert method in text, f"Workbench pages 缺旧方法锚点 {method}"

    # A05 / PageBase 取消契约与 StateView 等既有锚点不由本迁移改动
    for name in PAGE_FILES:
        assert "CancellationToken" not in _read(PAGES / name) or name == "WorkbenchPage.xaml.cs"
    assert "class WorkbenchPage : CancellablePage" in _read(PAGES / "WorkbenchPage.xaml.cs")


def test_workbench_domain_is_ui_free_and_json_nodes_only_in_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert not re.search(r"(?<!Core)UxText\.", text), f"{name} 不应直接读 App 的 UxText（Domain 走 CoreUxText 桥）"
        assert "PageUi." not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "GetValue<" not in text, f"{name} 不应使用 GetValue<"
        assert "System.Text.Json.Nodes" not in text or name == "WorkbenchJsonBoundary.cs", \
            f"{name} 的节点类型越界"
    for name in JSON_NODE_FILES:
        text = texts[name]
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应使用旧 JSON 节点类型：{forbidden}"

    boundary = texts["WorkbenchJsonBoundary.cs"]
    assert "using System.Text.Json.Nodes;" in boundary
    for contract in (
        "public static class WorkbenchJsonBoundary",
        "public static WorkbenchModule? ParseModule(string text)",
        "public static string ModuleIndented(WorkbenchModule module)",
        "public static JsonObject ModuleObject(WorkbenchModule module)",
        "public static WorkbenchPlanView? PlanView(JsonObject? plan)",
        "public static string MetaDigest(JsonObject? meta)",
        "public static List<JsonObject> ClaimObjects(IReadOnlyList<WorkbenchClaimView> claims)",
        "public static JsonObject AssembleInputsObject(WorkbenchAssembleInputs inputs)",
        "public static List<JsonObject> ArtifactObjects(IReadOnlyList<WorkbenchArtifact> artifacts)",
        "public static WorkbenchProvenanceView ProvenanceFor(",
        "public static void AttachAssetProvenance(ProductionWorkbench workbench, WorkbenchProvenanceView provenance)",
        "public static string ProvenanceIndented(WorkbenchProvenanceView provenance)",
        "public static List<string> ParseSearchHistory(string text)",
        "public static string SerializeSearchHistory(IReadOnlyList<string> queries)",
        "public static WorkbenchAgentPlan BuiltinAgentPlan(",
        "public static IReadOnlyList<WorkbenchAgentStep> AutoAgentSteps(",
        "public static string NormalizeAgentArgs(string raw)",
        "public static WorkbenchAgentStep CreateAgentStep(",
        "public static WorkbenchAgentPlan CustomAgentPlan(",
        "public static WorkbenchAgentPlan ExportAgentPlan(string markdown, string outDir)",
        "public static JsonObject AgentPlanObject(WorkbenchAgentPlan plan)",
        "public static JsonObject SingleAgentStep(WorkbenchAgentPlan plan, int cursor)",
        "public static string AgentRunJson(",
        "public static WorkbenchAgentRun? ParseAgentRun(string text)",
        "public static string ModuleRunJson(",
        "public static IReadOnlyList<WorkbenchBlockView>? ParseModuleRunBlocksBefore(string text)",
        "public static string AdeTaskJson(WorkbenchAdeTask task)",
        "public static string AdePatchCompact(WorkbenchAdePatch patch)",
        "public static string AdePatchJson(WorkbenchAdePatch patch, string digest)",
        "public static string? FormatJson(string text)",
    ):
        assert contract in boundary, f"WorkbenchJsonBoundary 缺 {contract}"

    views = texts["WorkbenchViews.cs"]
    for name in (
        "WorkbenchDocumentView", "WorkbenchBlockView", "WorkbenchAnnotationView", "WorkbenchSearchHitView",
        "WorkbenchSearchPageView", "WorkbenchDocumentOpenView", "WorkbenchClaimView", "WorkbenchAnchorView",
        "WorkbenchPlanStepView", "WorkbenchPlanView", "WorkbenchGraphView", "WorkbenchGraphNodeView",
        "WorkbenchGraphEdgeView", "WorkbenchAgentExecuteView", "WorkbenchAgentReportView",
        "WorkbenchCheckpointView", "WorkbenchAssetView", "WorkbenchValidationView",
    ):
        assert name in views, f"WorkbenchViews 缺 typed view {name}"

    parser = texts["WorkbenchViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    assert "class WorkbenchViewParser" in parser
    for name in (
        "Documents(CoreResponse", "Stats(CoreResponse", "Open(CoreResponse", "Claims(CoreResponse",
        "Annotations(CoreResponse", "Search(CoreResponse", "ImportFolder(CoreResponse", "Repair(CoreResponse",
        "Graph(CoreResponse", "Validation(CoreResponse", "Checkpoint(CoreResponse", "AgentExecute(CoreResponse",
        "AgentReport(CoreResponse", "AgentPlan(JsonElement", "PlanView(JsonElement?", "MetaDigest(JsonElement?",
    ):
        assert name in parser, f"WorkbenchViewParser 缺 {name}"

    helper = texts["WorkbenchJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper
    assert "ValueKind == JsonValueKind.Object" in helper
    assert "ValueKind == JsonValueKind.Array" in helper
    assert "ValueKind == JsonValueKind.String" in helper
    assert "class WorkbenchJson" in helper

    models = texts["WorkbenchModels.cs"]
    for name in (
        "class WorkbenchModule", "class WorkbenchAgentStep", "class WorkbenchAgentPlan",
        "record WorkbenchAgentRun", "record WorkbenchArtifact", "class WorkbenchAssembleInputs",
        "class WorkbenchProvenanceView", "class WorkbenchAdeTask", "record WorkbenchAdePlanStep",
        "record WorkbenchAdePatch",
    ):
        assert name in models, f"WorkbenchModels 缺 {name}"
    display = texts["WorkbenchDisplay.cs"]
    assert "class WorkbenchDisplay" in display and "StepLine(" in display and '" · "' in display


def test_workbench_xaml_controls_events_and_old_copy_anchors_unchanged() -> None:
    xaml = _read(XAML)
    text = _pages_text()
    back = _read(PAGE_BACK)
    events = sorted(set(re.findall(
        r'(?:Click|SelectionChanged|TextChanged|Tapped|Loaded|Checked|Unchecked|DragStarting|Drop|DragOver|'
        r'ManipulationDelta|ManipulationCompleted|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    events = [e for e in events if e not in ("True", "False")]
    assert len(events) >= 90, f"Workbench XAML 事件数异常：{len(events)}"
    for handler in events:
        assert re.search(r"\b" + re.escape(handler) + r"\s*\(", text), f"WorkbenchPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "DocList", "BlockList", "BlockText", "AnnotationList", "AnnotationBox", "ClaimList", "ClaimEvidenceList",
        "ClaimPreview", "DocTitleText", "ModuleTitle", "ModuleMeta", "FormalModuleTitle", "FormalModuleMeta",
        "ResultBox", "PlanList", "PlanStatus", "AssembleStatus", "AdeStatus", "AdeGraphList", "AdeTaskList",
        "AdeDiffText", "AgentStatus", "AgentGoalBox", "AgentArgsBox", "AgentToolBox", "AgentPlanList",
        "AgentStepList", "SearchBox", "SearchHistoryBox", "HitsList", "CodeRich", "CodePreview",
        "CodeLanguageText", "BlockMetaText", "CodeLineNumbers",
    ):
        assert f'x:Name="{control}"' in xaml, f"WorkbenchPage.xaml 缺控件名 {control}"
    for anchor in (
        "AutomationProperties.Name", "AccessKey", "KeyboardAccelerator",
        "WorkbenchPage.xaml.cs",  # no-op token marker for clarity
    ):
        if anchor == "WorkbenchPage.xaml.cs":
            continue
        assert anchor in xaml, f"WorkbenchPage.xaml 缺既有可访问性/快捷键锚点 {anchor}"

    # A-04：claim/annotation/block 应用文案与回滚条目搬进 Core 的 AdeApplyCoordinator，锚点在 pages+domain 合并面校验。
    # P1-4：页面与 Domain 的中文 UI 文案迁入 zh-CN resw（经 UxText/CoreUxText 读取）；旧文案锚点合并真实资源值检查。
    combined = text + "\n" + _domain_text() + "\n" + _zh_copy(text, _domain_text())
    for anchor in (
        "先选 ADE 节点", "先生成 ADE 任务", "ADE 任务 ", "待应用", "已加入任务步骤", "图或文档已变化",
        "已应用 {0}/{1}", "待处理 {2}", "找不到 claim", "claim patch 已应用", "annotation patch 已应用",
        "patch 已应用", "已回滚", "没有可回滚的 patch", "挂 artifact 失败", "先选文档",
        "计划校验失败", "计划已校验", "先生成计划", "所有步骤已执行", "步骤格式错误", "Agent 已取消",
        "Agent 运行文件损坏", "已恢复：游标", "已继续；下一步", "执行失败", "自动编排", "参数不是 JSON",
        "已加步骤", "移除最后一步", "没有可生成正文", "Agent 生成报告", "Agent 导出",
        "CCOS 任务", "CCOS 派单失败", "CCOS 结果已导入", "CCOS 导入失败",
        "没有可装配正文", "三源合并报告", "Workbench 报告", "装配失败", "L0 失败", "未返回 spec/plan",
        "先装配生成 plan/spec，再跑 L1", "L1 校验通过", "先装配生成 plan/2", "当前不是 plan/2",
        "检查点", "检查点恢复", "检查点回滚", "先运行检查点", "恢复失败", "回滚失败",
        "先装配", "已导出", "资产库为空", "先填槽位 id", "资产校验失败", "资产正文为空", "已入槽",
        "代码已格式化（JSON）", "格式化失败", "代码检查", "先写目标", "没有可生成正文",
    ):
        assert anchor in combined, f"Workbench pages+domain 缺旧文案/行为锚点 {anchor!r}"

    for anchor in (
        "编辑所选对象", "导出当前工作台结果", "块正文被替换", "Workbench result", "nf-artifact-task/1",
        "nf-artifact-patch/1", "nf-agent-plan/1", "nf-module/1", "nf-assembly-plan/2",
        "agent-reports", "agent-exports", "workbench-provenance.json", "search-history.json",
        "module-runs", "last-asset.txt", "iade", "ade",
    ):
        assert anchor in combined, f"Workbench pages+domain 缺旧业务锚点 {anchor!r}"


def test_workbench_core_tests_wired_and_cover_parity() -> None:
    program = _read(TESTS / "Program.cs")
    assert "WorkbenchViewTests.Run(Check)" in program
    tests = _read(TESTS / "WorkbenchViewTests.cs")
    for needle in (
        "WorkbenchViewParser.Documents", "WorkbenchViewParser.Stats", "WorkbenchViewParser.Open",
        "WorkbenchViewParser.Claims", "WorkbenchViewParser.Annotations", "WorkbenchViewParser.Search",
        "WorkbenchViewParser.ImportFolder", "WorkbenchViewParser.Repair", "WorkbenchViewParser.Graph",
        "WorkbenchViewParser.Validation", "WorkbenchViewParser.Checkpoint", "WorkbenchViewParser.AgentExecute",
        "WorkbenchViewParser.AgentReport", "WorkbenchViewParser.PlanView", "WorkbenchViewParser.DocumentId",
        "WorkbenchViewParser.FirstBlockId", "WorkbenchViewParser.Asset",
        "WorkbenchJsonBoundary.ParseModule", "WorkbenchJsonBoundary.ModuleIndented",
        "WorkbenchJsonBoundary.ModuleObject", "WorkbenchJsonBoundary.PlanView",
        "WorkbenchJsonBoundary.MetaDigest", "WorkbenchJsonBoundary.AssembleInputsObject",
        "WorkbenchJsonBoundary.ArtifactObjects", "WorkbenchJsonBoundary.ProvenanceFor",
        "WorkbenchJsonBoundary.ProvenanceIndented", "WorkbenchJsonBoundary.ParseSearchHistory",
        "WorkbenchJsonBoundary.SerializeSearchHistory", "WorkbenchJsonBoundary.BuiltinAgentPlan",
        "WorkbenchJsonBoundary.AutoAgentSteps", "WorkbenchJsonBoundary.NormalizeAgentArgs",
        "WorkbenchJsonBoundary.CreateAgentStep", "WorkbenchJsonBoundary.CustomAgentPlan",
        "WorkbenchJsonBoundary.ExportAgentPlan", "WorkbenchJsonBoundary.AgentPlanObject",
        "WorkbenchJsonBoundary.SingleAgentStep", "WorkbenchJsonBoundary.AgentRunJson",
        "WorkbenchJsonBoundary.ParseAgentRun", "WorkbenchJsonBoundary.ModuleRunJson",
        "WorkbenchJsonBoundary.ParseModuleRunBlocksBefore", "WorkbenchJsonBoundary.AdeTaskJson",
        "WorkbenchJsonBoundary.AdePatchCompact", "WorkbenchJsonBoundary.AdePatchJson",
        "WorkbenchJsonBoundary.FormatJson", "WorkbenchDisplay.StepLine", "WorkbenchPlanText.StepLine",
        "WorkbenchPlanText.ProvenanceFor", "AgentPlanFactory.BuiltinPlan", "AgentPlanFactory.AutoPlanSteps",
        "JsonNode.DeepEquals", "ToJsonString", "ToJsonString(Indented)",
        "编辑所选对象", "导出当前工作台结果", "块正文被替换", "Workbench result",
        "sentence_span", "non-object", "parity",
    ):
        assert needle in tests, f"WorkbenchViewTests 未覆盖 {needle}"

    assert "AdeApplyTests.Run(Check)" in program
    ade_tests = _read(TESTS / "AdeApplyTests.cs")
    for needle in (
        "AdePathPolicy.IsWritableRef", "AdePathPolicy.ResolveWritableRef", "AdeArtifactApplier.Apply",
        "AdeApplyCoordinator.TryApply", "AdeApplyOutcome", "AdeRollbackEntry", "IAdeApplyGateway",
        "claim patch 已应用", "annotation patch 已应用", "找不到 claim", "先选文档",
    ):
        assert needle in ade_tests, f"AdeApplyTests 未覆盖 {needle}"

    assert "A04BlockHelperTests.Run(Check)" in program
    block_tests = _read(TESTS / "A04BlockHelperTests.cs")
    for needle in (
        "WorkbenchAssembleFlow.ComposeSourceText", "WorkbenchAssembleFlow.ResolveTitle",
        "WorkbenchAssembleFlow.DescribePlan", "WorkbenchAssembleFlow.DescribeMissingPlan",
        "WorkbenchAssembleFlow.DescribeAssembled", "AdeGraphProjector.Project", "AdeGraphNode",
        "PrintPaginator.TaskTitle",
    ):
        assert needle in block_tests, f"A04BlockHelperTests 未覆盖 {needle}"


def test_workbench_domain_ui_copy_is_resourced_through_core_ux_text() -> None:
    for name in DOMAIN_FILES:
        text = _read(DOMAIN / name)
        left = [m.group(0) for m in re.finditer(r'"(?:[^"\\]|\\.)*"', text) if CJK.search(m.group(0))]
        assert not left, f"{name} 仍含 CJK 字符串字面量：{left[:5]}"
    for name, key in (
        ("AdeApplyCoordinator.cs", "UxCode_Workbench_DomainAdeClaimPatchAppliedFormat"),
        ("AdeArtifactApplier.cs", "UxCode_Workbench_DomainAdeArtifactPathInvalidFormat"),
        ("WorkbenchAssembleFlow.cs", "UxCode_Workbench_DomainAssembleAllSourcesTitle"),
        ("WorkbenchJsonBoundary.cs", "UxCode_Workbench_DomainExportGoal"),
        ("WorkbenchModels.cs", "UxCode_Workbench_DomainAdeExpectedText"),
    ):
        assert 'CoreUxText.' in _read(DOMAIN / name), f"{name} 未接 CoreUxText 桥"
        assert f'"{key}"' in _read(DOMAIN / name), f"{name} 缺资源 key {key}"
