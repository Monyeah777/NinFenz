"""UX P1-4：代码后置真资源化门（UxText -> Strings/{zh-CN,en-US}/Resources.resw）。"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
CORE_CLIENT = ROOT / "app" / "windows" / "src" / "NFStudio.CoreClient"
PAGES = APP / "Pages"
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')
RES_REF = re.compile(r'(?:UxText|CoreUxText|CoreClientText)\.(?:Get|Format)\("([^"]+)"')
MIGRATED = (
    "WorkbenchPage.xaml.cs", "ComboWorkbenchPage.xaml.cs",
    "DomainPackWizardPage.xaml.cs", "ObjectModelerPage.xaml.cs", "RecipePage.xaml.cs",
    "DatasetPage.xaml.cs", "IadePage.xaml.cs", "CandidatesPage.xaml.cs",
    "AiActionsPage.xaml.cs", "HumanConfirmPage.xaml.cs",
    "DiffPage.xaml.cs", "StartPage.xaml.cs",
    "WorkbenchPage.Agent.cs", "ConsistencyPage.xaml.cs",
    "NumberPage.xaml.cs", "TaskCenterPage.xaml.cs",
    "ReadingSetPage.xaml.cs", "PackageSourcePage.xaml.cs", "OfflineTaskPackagePage.xaml.cs",
    "RecordingPage.xaml.cs", "ImpactPage.xaml.cs",
    "RegressionPage.xaml.cs", "RegressionPage.States.cs",
    "QaPage.xaml.cs", "EvidenceGapPage.xaml.cs", "FormTemplatePage.xaml.cs",
    "ContextPage.xaml.cs", "EnvironmentPage.xaml.cs", "WorkbenchPage.Assemble.cs",
    "AssemblyViewPage.xaml.cs", "VariablesPage.xaml.cs", "CardPage.xaml.cs",
    "SlotTasksPage.xaml.cs", "ProviderPage.xaml.cs", "ConstraintPage.xaml.cs",
    "InputLockPage.xaml.cs", "InputLockPage.States.cs", "LocalModelPage.xaml.cs", "ReflowPage.xaml.cs",
    "InductionPage.xaml.cs", "FormPreviewPage.xaml.cs", "ReferenceImpactPage.xaml.cs",
    "ProjectionPage.xaml.cs", "MyActionsPage.xaml.cs", "RebuildPage.xaml.cs",
    "MappingPage.xaml.cs", "LengthPage.xaml.cs", "WorkspaceBundlePage.xaml.cs",
    "WorkbenchPage.Ade.cs", "CommandPalettePage.xaml.cs", "AiLedgerPage.xaml.cs",
    "PointPage.xaml.cs", "TranslatePage.xaml.cs",
    "ProjectionSpecPage.xaml.cs", "AiPage.xaml.cs", "DeliveryFormPage.xaml.cs", "SharePage.xaml.cs",
    "OrdersPage.xaml.cs",
    "MigrationPage.xaml.cs",
    "ImportPage.xaml.cs",
    "WorkbenchPage.Code.cs",
    "ValidationPage.xaml.cs",
    "SettingsPage.xaml.cs",
    "ReviewPage.xaml.cs",
    "PageUi.cs",
    "DeliveryPage.xaml.cs",
    "StalePage.States.cs",
    "SlotTasksPage.States.cs",
    "RebuildPage.States.cs",
    "ProjectDetailPage.xaml.cs",
    "MergePage.xaml.cs",
    "LibraryPage.xaml.cs",
    "ExportPage.xaml.cs",
    "ConstraintPage.States.cs",
    "SecurityPage.xaml.cs",
    "SearchPage.xaml.cs",
    "BlocksPage.xaml.cs",
    "AgentPage.xaml.cs",
    "ProtectionLockPage.xaml.cs",
    "StylePage.xaml.cs",
    "PortablePage.xaml.cs",
    "ReaderPage.xaml.cs",
    "BoardPage.xaml.cs",
    "EditorPage.xaml.cs",
    "CcosPage.xaml.cs",
    "BatchPage.xaml.cs",
    "BackupPage.xaml.cs",
    "PackPage.xaml.cs",
    "OutlinePage.xaml.cs",
)


def _resw(lang: str) -> dict[str, str]:
    tree = ET.parse(APP / "Strings" / lang / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def _ux_code_keys() -> set[str]:
    zh = _resw("zh-CN")
    return {k for k in zh if k.startswith("UxCode_")}


def _code_refs() -> set[str]:
    refs: set[str] = set()
    for base in (APP, CORE, CORE_CLIENT):
        for p in sorted(base.rglob("*.cs")):
            if any(part in ("bin", "obj") for part in p.parts):
                continue
            refs.update(RES_REF.findall(p.read_text(encoding="utf-8", errors="ignore")))
    # AppNavigation keeps resource keys as data (NavItem resolves Title/Area/Keywords
    # lazily through CoreUxText.Get), so its key literals are references too.
    nav = (CORE / "AppNavigation.cs").read_text(encoding="utf-8")
    refs.update(re.findall(r'"(UxCode_Nav_[A-Za-z0-9_]+)"', nav))
    # EvidenceDrawer resolves GuideKey through UxText when the control is loaded.
    for path in PAGES.glob("*.xaml"):
        for element in ET.parse(path).getroot().iter():
            key = element.get("GuideKey")
            if key:
                assert element.tag.endswith("EvidenceDrawer"), path
                assert key.startswith("UxCode_"), (path, key)
                refs.add(key)
    return refs


def test_ux_text_helper_uses_windows_app_sdk_resource_loader() -> None:
    src = (APP / "UxText.cs").read_text(encoding="utf-8")
    assert "Microsoft.Windows.ApplicationModel.Resources" in src
    assert "new ResourceLoader()" in src
    assert "GetString(key)" in src


def test_ux_code_keys_exist_in_both_languages_and_are_all_referenced() -> None:
    zh = _resw("zh-CN")
    en = _resw("en-US")
    keys = _ux_code_keys()
    assert len(keys) >= 274, f"UxCode_ 资源 key 数量异常: {len(keys)}"
    assert all(k in zh and k in en for k in keys), "UxCode_ key 未同时存在于 zh-CN/en-US"
    for k in sorted(keys):
        assert zh[k], f"zh-CN 值为空: {k}"
        assert en[k], f"en-US 值为空: {k}"
        assert not CJK.search(en[k]), f"en-US 仍含中文: {k}"
        assert zh[k] != en[k], f"en-US 与 zh-CN 完全相同（未翻译？）: {k}"
    refs = _code_refs()
    assert keys == refs, f"UxCode_ 资源与代码引用不一致: 资源多 {sorted(keys - refs)[:5]}, 代码多 {sorted(refs - keys)[:5]}"


def test_ux_code_keys_stay_out_of_page_uid_namespace() -> None:
    stems = {p.stem for p in PAGES.glob("*.xaml")}
    for k in _ux_code_keys():
        assert not any(k.startswith(stem + "_") for stem in stems), f"UxCode_ key 落入页面 x:Uid 命名空间: {k}"
        assert k.startswith("UxCode_")


def test_migrated_pages_have_no_cjk_string_literal_in_code_behind() -> None:
    for name in MIGRATED:
        text = (PAGES / name).read_text(encoding="utf-8")
        left = [m.group(0) for m in LITERAL.finditer(text) if CJK.search(m.group(0))]
        assert not left, f"{name} 仍含 CJK 字符串字面量（前 5 个）：{left[:5]}"
        assert "UxText." in text, f"{name} 未接入 UxText"


def test_migrated_pages_still_route_resource_text_through_code_behind() -> None:
    wb = (PAGES / "WorkbenchPage.xaml.cs").read_text(encoding="utf-8")
    cb = (PAGES / "ComboWorkbenchPage.xaml.cs").read_text(encoding="utf-8")
    assert "UxCode_Workbench_CoreNotLoaded" in wb
    assert "UxCode_Workbench_AdeEntered" in wb
    assert "UxCode_Combo_CompatReportTitle" in cb
    assert 'UxText.Format("UxCode_Workbench_DocumentOpened"' in wb
    assert 'UxText.Get("UxCode_Combo_SepModules")' in cb
    dw = (PAGES / "DomainPackWizardPage.xaml.cs").read_text(encoding="utf-8")
    om = (PAGES / "ObjectModelerPage.xaml.cs").read_text(encoding="utf-8")
    rc = (PAGES / "RecipePage.xaml.cs").read_text(encoding="utf-8")
    assert 'UxText.Get("UxCode_DomainPackWizard_ServiceNotReady")' in dw
    assert 'UxText.Get("UxCode_ObjectModeler_ServiceNotReady")' in om
    assert 'UxText.Get("UxCode_Recipe_CoreNotReady")' in rc


def test_migrated_object_modeler_domain_uses_core_ux_text_bridge() -> None:
    vm = (CORE / "Domain" / "ObjectModeler" / "ObjectModelerViewModel.cs").read_text(encoding="utf-8")
    results = (CORE / "Domain" / "ObjectModeler" / "ObjectModelerResults.cs").read_text(encoding="utf-8")
    service = (CORE / "Domain" / "ObjectModeler" / "ObjectTypeModelerService.cs").read_text(encoding="utf-8")
    assert 'CoreUxText.Get("UxCode_ObjectModeler_DomainDuplicateFieldPrefix")' in vm
    assert 'CoreUxText.Get("UxCode_ObjectModeler_DomainMinLengthNonNegative")' in vm
    assert 'CoreUxText.Get("UxCode_ObjectModeler_ErrorLineFixSep")' in results
    assert 'CoreUxText.Get("UxCode_ObjectModeler_DomainCoreCallFailed")' in service
    assert "字段名重复" not in vm


def test_migrated_start_and_diff_copy_routes_through_ux_text() -> None:
    dp = (PAGES / "DiffPage.xaml.cs").read_text(encoding="utf-8")
    sp = (PAGES / "StartPage.xaml.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Diff_RootTextFormat"' in dp
    assert 'UxText.Get("UxCode_Diff_NeedsFromToError")' in dp
    assert 'UxText.Format("UxCode_Diff_ExplicitlyAcceptedFormat"' in dp
    assert 'UxText.Format("UxCode_Start_RootTextFormat"' in sp
    assert 'UxText.Get("UxCode_Start_Step1Text")' in sp
    assert 'UxText.Format("UxCode_Start_OptionsLoadedFormat"' in sp
    states = (CORE / "Domain" / "Ui" / "PageStateView.cs").read_text(encoding="utf-8")
    assert 'CoreUxText.Get("UxCode_PageState_StartNoTemplatesHeadline")' in states
    assert 'CoreUxText.Get("UxCode_PageState_StartLoadFailedHeadline")' in states
    assert 'CoreUxText.Format("UxCode_PageState_ErrorMessageFixFormat"' in states


def test_migrated_workbench_agent_and_consistency_copy_routes_through_ux_text() -> None:
    wb = (PAGES / "WorkbenchPage.Agent.cs").read_text(encoding="utf-8")
    cp = (PAGES / "ConsistencyPage.xaml.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Workbench_AgentPlanCheckedWriteFormat"' in wb
    assert 'UxText.Get("UxCode_Workbench_AgentPlanNotGenerated")' in wb
    assert 'UxText.Get("UxCode_Workbench_CoreNotLoaded")' in wb
    assert 'UxText.Format("UxCode_Consistency_PolicyCountFormat"' in cp
    assert 'UxText.Get("UxCode_Consistency_ConfirmWriteRequired")' in cp
    assert 'UxText.Format("UxCode_Consistency_RepairAppliedFormat"' in cp
    domain = CORE / "Domain" / "Workbench"
    for name, needle in (
        ("AdeApplyCoordinator.cs", 'CoreUxText.Format("UxCode_Workbench_DomainAdeClaimPatchAppliedFormat"'),
        ("AdeArtifactApplier.cs", 'CoreUxText.Format("UxCode_Workbench_DomainAdeArtifactPathInvalidFormat"'),
        ("WorkbenchAssembleFlow.cs", 'CoreUxText.Get("UxCode_Workbench_DomainAssembleAllSourcesTitle")'),
        ("WorkbenchAssembleFlow.cs", 'CoreUxText.Get("UxCode_Workbench_NoDocTitlePlaceholder")'),
        ("WorkbenchJsonBoundary.cs", 'CoreUxText.Get("UxCode_Workbench_DomainExportGoal")'),
        ("WorkbenchModels.cs", 'CoreUxText.Get("UxCode_Workbench_DomainAdeExpectedText")'),
    ):
        assert needle in (domain / name).read_text(encoding="utf-8"), f"{name} 缺资源路由 {needle}"


def test_migrated_number_and_taskcenter_copy_routes_through_ux_text() -> None:
    np = (PAGES / "NumberPage.xaml.cs").read_text(encoding="utf-8")
    tp = (PAGES / "TaskCenterPage.xaml.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Number_RootTextFormat"' in np
    assert 'UxText.Get("UxCode_Number_StatusReady")' in np
    assert 'UxText.Format("UxCode_Number_EvalSuccessStatusFormat"' in np
    assert 'UxText.Get("UxCode_Number_QuantitySameSummaryLabel")' in np
    assert 'UxText.Format("UxCode_TaskCenter_RootTextFormat"' in tp
    assert 'UxText.Get("UxCode_TaskCenter_ServiceNotReady")' in tp
    assert 'UxText.Format("UxCode_TaskCenter_TaskStatusFormat"' in tp
    assert 'UxText.Get("UxCode_TaskCenter_VerifyPassed")' in tp
    formula = (CORE / "Domain" / "Number" / "NumberFormula.cs").read_text(encoding="utf-8")
    text = (CORE / "Domain" / "Number" / "NumberText.cs").read_text(encoding="utf-8")
    vm = (CORE / "Domain" / "Number" / "NumberPageViewModel.cs").read_text(encoding="utf-8")
    assert 'CoreUxText.Format("UxCode_Number_FormulaWhereInvalidFormat"' in formula
    assert 'CoreUxText.Get("UxCode_Number_FormulaWhereSecondLabel")' in formula
    assert 'CoreUxText.Format("UxCode_Number_IssueLineFormat"' in text
    assert 'CoreUxText.Get("UxCode_Number_QuantitySameSummaryLabel")' in text
    assert 'CoreUxText.Get("UxCode_Number_RenderTitle")' in vm
    assert "未知 op" not in formula and "公式未通过校验" not in text


def test_migrated_readingset_packagesource_offlinetaskpackage_copy_routes_through_ux_text() -> None:
    rs = (PAGES / "ReadingSetPage.xaml.cs").read_text(encoding="utf-8")
    ps = (PAGES / "PackageSourcePage.xaml.cs").read_text(encoding="utf-8")
    ot = (PAGES / "OfflineTaskPackagePage.xaml.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_ReadingSet_RootTextFormat"' in rs
    assert 'UxText.Get("UxCode_ReadingSet_ServiceNotReady")' in rs
    assert 'UxText.Format("UxCode_ReadingSet_BuiltSummaryFormat"' in rs
    assert 'UxText.Get("UxCode_ReadingSet_GateAllowedSuffix")' in rs
    assert 'UxText.Format("UxCode_PackageSource_RootTextFormat"' in ps
    assert 'UxText.Get("UxCode_PackageSource_ConfirmRequired")' in ps
    assert 'UxText.Format("UxCode_PackageSource_VerifyResultFormat"' in ps
    assert 'UxText.Format("UxCode_OfflineTaskPackage_RootTextFormat"' in ot
    assert 'UxText.Get("UxCode_OfflineTaskPackage_ServiceNotReady")' in ot
    assert 'UxText.Format("UxCode_OfflineTaskPackage_ExportResultFormat"' in ot
    assert 'UxText.Format("UxCode_OfflineTaskPackage_IssueLineFormat"' in ot
    assert "数据根：" not in rs and "数据根：" not in ps and "数据根：" not in ot
    assert "已生成最小读集" not in rs and "离线包源就绪：" not in ps and "已导出离线任务包：" not in ot


def test_migrated_recording_impact_regression_copy_routes_through_ux_text() -> None:
    rp = (PAGES / "RecordingPage.xaml.cs").read_text(encoding="utf-8")
    ip = (PAGES / "ImpactPage.xaml.cs").read_text(encoding="utf-8")
    gp = (PAGES / "RegressionPage.xaml.cs").read_text(encoding="utf-8")
    gs = (PAGES / "RegressionPage.States.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Recording_RootTextFormat"' in rp
    assert 'UxText.Format("UxCode_Recording_EditDoneFormat"' in rp
    assert 'UxText.Get("UxCode_Recording_ReplayNoReport")' in rp
    assert 'UxText.Format("UxCode_Impact_RootTextFormat"' in ip
    assert 'UxText.Get("UxCode_Impact_SourceSelectFirstError")' in ip
    assert 'UxText.Format("UxCode_Impact_ServiceNotReadyFormat"' in ip
    assert 'UxText.Format("UxCode_Regression_RootTextFormat"' in gp
    assert 'UxText.Format("UxCode_Regression_RunFinishedStatusFormat"' in gp
    assert 'UxText.Format("UxCode_Regression_ServiceNotReadyFormat"' in gs
    rec = (CORE / "Domain" / "Recording" / "RecordingText.cs").read_text(encoding="utf-8")
    imp = (CORE / "Domain" / "Impact" / "ImpactText.cs").read_text(encoding="utf-8")
    assert 'CoreUxText.Format("UxCode_Recording_StepLineFormat"' in rec
    assert 'CoreUxText.Get("UxCode_Recording_CheckPassed")' in rec
    assert 'CoreUxText.Format("UxCode_Impact_SummaryFormat"' in imp
    assert 'CoreUxText.Get("UxCode_Impact_NoAffected")' in imp
    assert 'CoreUxText.Get("UxCode_Impact_RebuildPlanEmpty")' in imp
    assert "● 录制中 · " not in rec and "敏感脱敏登记" not in rec
    assert "影响面报告 " not in imp and "保存回执 " not in imp



def test_migrated_qa_evidencegap_formtemplate_copy_routes_through_ux_text() -> None:
    qa = (PAGES / "QaPage.xaml.cs").read_text(encoding="utf-8")
    eg = (PAGES / "EvidenceGapPage.xaml.cs").read_text(encoding="utf-8")
    ft = (PAGES / "FormTemplatePage.xaml.cs").read_text(encoding="utf-8")
    ftt = (CORE / "Domain" / "FormTemplates" / "FormTemplateText.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Qa_RootTextFormat"' in qa
    assert 'UxText.Format("UxCode_Qa_RuleStatusFormat"' in qa
    assert 'UxText.Get("UxCode_Qa_ConfirmWriteRequired")' in qa
    assert 'UxText.Format("UxCode_EvidenceGap_RootTextFormat"' in eg
    assert 'UxText.Format("UxCode_EvidenceGap_AuditSummaryFormat"' in eg
    assert 'UxText.Get("UxCode_EvidenceGap_CoreServiceNotReady")' in eg
    assert 'UxText.Format("UxCode_FormTemplate_ServiceNotReadyFormat"' in ft
    assert 'UxText.Get("UxCode_FormTemplate_RootSourceSuffix")' in ft
    assert 'UxText.Format("UxCode_FormTemplate_ConfirmRequiredFormat"' in ft
    assert 'CoreUxText.Format("UxCode_FormTemplate_ConflictLineFormat"' in ftt
    assert 'CoreUxText.Format("UxCode_FormTemplate_TemplateDetailHeaderFormat"' in ftt
    assert 'CoreUxText.Get("UxCode_FormTemplate_VerifyPassedStatus")' in ftt
    for src in (qa, eg, ft, ftt):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "问答服务未就绪" not in qa and "一键跳转补来源" not in eg
    assert "缺模板：形态 " not in ftt and "样例导出成功：" not in ftt


def test_migrated_context_environment_workbench_assemble_copy_routes_through_ux_text() -> None:
    ct = (PAGES / "ContextPage.xaml.cs").read_text(encoding="utf-8")
    ev = (PAGES / "EnvironmentPage.xaml.cs").read_text(encoding="utf-8")
    wa = (PAGES / "WorkbenchPage.Assemble.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Context_RootTextFormat"' in ct
    assert 'UxText.Format("UxCode_Context_SummaryFormat"' in ct
    assert 'UxText.Get("UxCode_Context_BudgetInvalidError")' in ct
    assert 'UxText.Get("UxCode_Context_NoIssues")' in ct
    assert 'UxText.Format("UxCode_Environment_RootTextFormat"' in ev
    assert 'UxText.Get("UxCode_Environment_SaveConfirmRequiredError")' in ev
    assert 'UxText.Get("UxCode_Environment_ClassEnvironmentDifference")' in ev
    assert 'UxText.Get("UxCode_Environment_RebuildReasonPrefix")' in ev
    assert 'UxText.Format("UxCode_Workbench_AssembleAssetInsertedFormat"' in wa
    assert 'UxText.Get("UxCode_Workbench_AssembleCheckpointNeedsPlan")' in wa
    assert 'UxText.Get("UxCode_Workbench_CoreNotLoaded")' in wa
    assert 'UxText.Get("UxCode_Workbench_Cancel")' in wa
    ent = (CORE / "Domain" / "Environment" / "EnvironmentText.cs").read_text(encoding="utf-8")
    assert 'CoreUxText.Format("UxCode_Environment_FingerprintFormat"' in ent
    assert 'CoreUxText.Format("UxCode_Environment_DiffHeaderFormat"' in ent
    assert 'CoreUxText.Get("UxCode_Environment_FontsEmpty")' in ent
    assert "上下文服务未就绪" not in ct and "环境指纹服务未就绪" not in ev and "没有可装配正文" not in wa
    assert "环境指纹 " not in ent and "（无环境差异字段 / 基线无环境可比较）" not in ent


def test_migrated_assemblyview_variables_card_copy_routes_through_ux_text() -> None:
    av = (PAGES / "AssemblyViewPage.xaml.cs").read_text(encoding="utf-8")
    vp = (PAGES / "VariablesPage.xaml.cs").read_text(encoding="utf-8")
    cp = (PAGES / "CardPage.xaml.cs").read_text(encoding="utf-8")
    vt = (CORE / "Domain" / "Variables" / "VariablesText.cs").read_text(encoding="utf-8")
    ct = (CORE / "Domain" / "Card" / "CardPageText.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_AssemblyView_RootTextFormat"' in av
    assert 'UxText.Get("UxCode_AssemblyView_CoreServiceNotReady")' in av
    assert 'UxText.Format("UxCode_AssemblyView_NodeAutomationNameFormat"' in av
    assert 'UxText.Format("UxCode_AssemblyView_RollbackDescriptionFormat"' in av
    assert 'UxText.Format("UxCode_AssemblyView_ExecuteRejectedFormat"' in av
    assert 'UxText.Format("UxCode_Variables_RootTextFormat"' in vp
    assert 'UxText.Format("UxCode_Variables_ServiceNotReadyFormat"' in vp
    assert 'UxText.Get("UxCode_Variables_NfVar005ConfirmRequiredError")' in vp
    assert 'UxText.Get("UxCode_Variables_NfVar006ReasonRequiredError")' in vp
    assert 'UxText.Format("UxCode_Card_RootTextFormat"' in cp
    assert 'UxText.Get("UxCode_Card_TweakEmptyError")' in cp
    assert 'UxText.Format("UxCode_Card_TweakedMessageFormat"' in cp
    assert 'CoreUxText.Format("UxCode_Variables_ManifestHeaderFormat"' in vt
    assert 'CoreUxText.Get("UxCode_Variables_NoLocator")' in vt
    assert 'CoreUxText.Format("UxCode_Variables_ReceiptFormat"' in vt
    assert 'CoreUxText.Format("UxCode_Card_DomainRuleStatusFormat"' in ct
    assert 'CoreUxText.Get("UxCode_Card_DomainAlreadySuffix")' in ct
    for src in (av, vp, cp, vt, ct):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "核心服务未就绪" not in av and "运行时变量服务未就绪" not in vp and "卡片服务未就绪" not in cp
    assert "变量摘要 variables_digest=" not in vt and "卡片组数：" not in ct
    for p in (CORE / "Domain" / "AssemblyView").glob("*.cs"):
        src = p.read_text(encoding="utf-8")
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"


def test_migrated_slottasks_provider_constraint_copy_routes_through_ux_text() -> None:
    st = (PAGES / "SlotTasksPage.xaml.cs").read_text(encoding="utf-8")
    stt = (CORE / "Domain" / "SlotTasks" / "SlotTaskText.cs").read_text(encoding="utf-8")
    pv = (PAGES / "ProviderPage.xaml.cs").read_text(encoding="utf-8")
    pvt = (CORE / "Domain" / "Provider" / "ProviderText.cs").read_text(encoding="utf-8")
    cn = (PAGES / "ConstraintPage.xaml.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_SlotTasks_RootTextFormat"' in st
    assert 'UxText.Get("UxCode_SlotTasks_CreateConfirmRequiredError")' in st
    assert 'UxText.Format("UxCode_SlotTasks_AcceptSucceededVerdictFormat"' in st
    assert 'UxText.Get("UxCode_SlotTasks_ChainCompleteNotAccepted")' in st
    assert 'CoreUxText.Format("UxCode_SlotTasks_TaskCardHeaderFormat"' in stt
    assert 'CoreUxText.Format("UxCode_SlotTasks_AcceptDigestFormat"' in stt
    assert 'CoreUxText.Get("UxCode_SlotTasks_ChainNoAcceptance")' in stt
    assert 'UxText.Format("UxCode_Provider_RootTextFormat"' in pv
    assert 'UxText.Format("UxCode_Provider_ServiceNotReadyFormat"' in pv
    assert 'UxText.Get("UxCode_Provider_HelpText")' in pv
    assert 'CoreUxText.Format("UxCode_Provider_CardHeaderFormat"' in pvt
    assert 'CoreUxText.Get("UxCode_Provider_KindLocal")' in pvt
    assert 'CoreUxText.Get("UxCode_Provider_AttachFooter")' in pvt
    assert 'UxText.Format("UxCode_Constraint_RootTextFormat"' in cn
    assert 'UxText.Get("UxCode_Constraint_RootTextSuffix")' in cn
    assert 'UxText.Format("UxCode_Constraint_AttachSummaryFormat"' in cn
    assert 'UxText.Get("UxCode_Constraint_HelpText")' in cn
    for src in (st, stt, pv, pvt, cn):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "槽位清单（只读）" not in st and "任务卡 " not in stt
    assert "能力卡服务未就绪" not in pv and "provider 能力卡 " not in pvt
    assert "约束包已挂接" not in cn



def test_migrated_inputlock_localmodel_reflow_copy_routes_through_ux_text() -> None:
    ip = (PAGES / "InputLockPage.xaml.cs").read_text(encoding="utf-8")
    ist = (PAGES / "InputLockPage.States.cs").read_text(encoding="utf-8")
    lmp = (PAGES / "LocalModelPage.xaml.cs").read_text(encoding="utf-8")
    rp = (PAGES / "ReflowPage.xaml.cs").read_text(encoding="utf-8")
    ilt = (CORE / "Domain" / "InputLock" / "InputLockText.cs").read_text(encoding="utf-8")
    rft = (CORE / "Domain" / "Reflow" / "ReflowText.cs").read_text(encoding="utf-8")
    rfd = (CORE / "Domain" / "Reflow" / "ReflowDecision.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_InputLock_RootTextFormat"' in ip
    assert 'UxText.Get("UxCode_InputLock_BuildNeedsOrderIdError")' in ip
    assert 'UxText.Format("UxCode_InputLock_ReadLockFileFailedFormat"' in ip
    assert 'UxText.Format("UxCode_InputLock_ServiceNotReadyFormat"' in ist
    assert 'UxText.Get("UxCode_InputLock_TryAgainLater")' in ist
    assert 'CoreUxText.Format("UxCode_InputLock_LockHeaderFormat"' in ilt
    assert 'CoreUxText.Format("UxCode_InputLock_SaveStatusFormat"' in ilt
    assert 'CoreUxText.Format("UxCode_InputLock_IssueLineFormat"' in ilt
    assert 'UxText.Format("UxCode_LocalModel_RootTextFormat"' in lmp
    assert 'UxText.Get("UxCode_LocalModel_CoreServiceNotReady")' in lmp
    assert 'UxText.Format("UxCode_LocalModel_CheckSummaryFormat"' in lmp
    assert 'UxText.Format("UxCode_LocalModel_RunRecordSummaryFormat"' in lmp
    assert 'UxText.Format("UxCode_LocalModel_VerifySummaryFormat"' in lmp
    assert 'UxText.Format("UxCode_Reflow_RootTextFormat"' in rp
    assert 'UxText.Get("UxCode_Reflow_LoadDraftFirst")' in rp
    assert 'UxText.Format("UxCode_Reflow_DecisionRecordedFormat"' in rp
    assert 'UxText.Get("UxCode_Reflow_ConfirmApplyRequired")' in rp
    assert 'CoreUxText.Get("UxCode_Reflow_Unanchored")' in rft
    assert 'CoreUxText.Format("UxCode_Reflow_SourceAddressFormat"' in rft
    assert 'CoreUxText.Get("UxCode_Reflow_RangeSelectionNeedsIntegers")' in rfd
    assert 'CoreUxText.Format("UxCode_Reflow_ConstraintsInvalidJsonFormat"' in rfd
    for src in (ip, ist, lmp, rp, ilt, rft, rfd):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "输入指纹锁服务未就绪" not in ist
    assert "核心服务未就绪" not in lmp
    assert "先载入回槽草案" not in rp and "未锚定" not in rft



def test_migrated_induction_formpreview_referenceimpact_copy_routes_through_ux_text() -> None:
    ind = (PAGES / "InductionPage.xaml.cs").read_text(encoding="utf-8")
    indt = (CORE / "Domain" / "Induction" / "InductionText.cs").read_text(encoding="utf-8")
    indp = (CORE / "Domain" / "Induction" / "InductionProposal.cs").read_text(encoding="utf-8")
    fp = (PAGES / "FormPreviewPage.xaml.cs").read_text(encoding="utf-8")
    fpt = (CORE / "Domain" / "FormPreview" / "FormPreviewText.cs").read_text(encoding="utf-8")
    ri = (PAGES / "ReferenceImpactPage.xaml.cs").read_text(encoding="utf-8")
    rit = (CORE / "Domain" / "ReferenceImpact" / "ReferenceImpactText.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Induction_RootTextFormat"' in ind
    assert 'UxText.Get("UxCode_Induction_LoadSamplesFirst")' in ind
    assert 'UxText.Format("UxCode_Induction_DecideFailedFormat"' in ind
    assert 'UxText.Get("UxCode_Induction_ConfirmApplyRequired")' in ind
    assert 'CoreUxText.Format("UxCode_Induction_StartStatusFormat"' in indt
    assert 'CoreUxText.Format("UxCode_Induction_CandidateDetailFormat"' in indt
    assert 'CoreUxText.Get("UxCode_Induction_EvidenceHeader")' in indt
    assert 'CoreUxText.Get("UxCode_Induction_ExamplesMustBeStringArray")' in indp
    assert 'CoreUxText.Format("UxCode_Induction_ExamplesInvalidJsonFormat"' in indp
    assert 'UxText.Format("UxCode_FormPreview_RootTextFormat"' in fp
    assert 'UxText.Get("UxCode_FormPreview_FileNotAnObject")' in fp
    assert 'UxText.Format("UxCode_FormPreview_PageNavStatusFormat"' in fp
    assert 'CoreUxText.Get("UxCode_FormPreview_StatusConfirmed")' in fpt
    assert 'CoreUxText.Format("UxCode_FormPreview_QaLineFormat"' in fpt
    assert 'CoreUxText.Format("UxCode_FormPreview_VerifyResultHeaderFormat"' in fpt
    assert 'CoreUxText.Get("UxCode_FormPreview_NotAlignedSuffix")' in fpt
    assert 'UxText.Format("UxCode_ReferenceImpact_RootTextFormat"' in ri
    assert 'UxText.Get("UxCode_ReferenceImpact_LookupHint")' in ri
    assert 'UxText.Format("UxCode_ReferenceImpact_LocatorCopiedFormat"' in ri
    assert 'CoreUxText.Get("UxCode_ReferenceImpact_SaveStatus")' in rit
    assert 'CoreUxText.Get("UxCode_ReferenceImpact_StaleRefreshedStatus")' in rit
    assert 'CoreUxText.Get("UxCode_ReferenceImpact_LocatePathFallbackSuffix")' in rit
    assert 'CoreUxText.Format("UxCode_ReferenceImpact_SummaryFormat"' in rit
    for src in (ind, indt, indp, fp, fpt, ri, rit):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "数据根：" not in ind and "数据根：" not in fp and "数据根：" not in ri
    assert "已打开反推草案（state=" not in indt and "examples 必须是 JSON 字符串数组" not in indp
    assert "已加载卡片专用预览：" not in fpt and "旧报告 stale：" not in rit
    for d in ("Induction", "FormPreview", "ReferenceImpact"):
        for p in (CORE / "Domain" / d).glob("*.cs"):
            src = p.read_text(encoding="utf-8")
            assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"


def test_migrated_projection_myactions_rebuild_copy_routes_through_ux_text() -> None:
    pp = (PAGES / "ProjectionPage.xaml.cs").read_text(encoding="utf-8")
    pt = (CORE / "Domain" / "Projection" / "ProjectionText.cs").read_text(encoding="utf-8")
    mp = (PAGES / "MyActionsPage.xaml.cs").read_text(encoding="utf-8")
    mpd = (CORE / "Domain" / "MyActions" / "MyActionsPayloads.cs").read_text(encoding="utf-8")
    rp = (PAGES / "RebuildPage.xaml.cs").read_text(encoding="utf-8")
    rt = (CORE / "Domain" / "Rebuild" / "RebuildText.cs").read_text(encoding="utf-8")
    assert 'UxText.Get("UxCode_Projection_EmphasisNone")' in pp
    assert 'UxText.Format("UxCode_Projection_RootTextFormat"' in pp
    assert 'UxText.Format("UxCode_Projection_ServiceNotReadyFormat"' in pp
    assert 'UxText.Format("UxCode_Projection_TweakedFormat"' in pp
    assert 'CoreUxText.Format("UxCode_Projection_ListStatusFormat"' in pt
    assert 'CoreUxText.Format("UxCode_Projection_IssueLineFormat"' in pt
    assert 'CoreUxText.Get("UxCode_Projection_AlreadyNote")' in pt
    assert 'UxText.Format("UxCode_MyActions_RootTextFormat"' in mp
    assert 'UxText.Format("UxCode_MyActions_ListStatusFormat"' in mp
    assert 'UxText.Get("UxCode_MyActions_StepWrite")' in mp
    assert 'UxText.Format("UxCode_MyActions_RunResultAutomationFormat"' in mp
    assert 'CoreUxText.Get("UxCode_MyActions_SpecEmptyError")' in mpd
    assert 'CoreUxText.Format("UxCode_MyActions_SpecParseFailedFormat"' in mpd
    assert 'CoreUxText.Get("UxCode_MyActions_ParamsNotObjectError")' in mpd
    assert 'UxText.Format("UxCode_Rebuild_RootTextFormat"' in rp
    assert 'UxText.Get("UxCode_Rebuild_OrderIdRequiredError")' in rp
    assert 'UxText.Get("UxCode_Rebuild_SaveConfirmRequiredError")' in rp
    assert 'CoreUxText.Format("UxCode_Rebuild_ReportVerdictFormat"' in rt
    assert 'CoreUxText.Get("UxCode_Rebuild_EntryEqualNoDiffNote")' in rt
    assert 'CoreUxText.Format("UxCode_Rebuild_SavedStatusFormat"' in rt
    for src in (pp, pt, mp, mpd, rp, rt):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "数据根：" not in pp and "投影图数：" not in pt
    assert "数据根：" not in mp and "动作规格为空" not in mpd
    assert "数据根：" not in rp and "已保存重建报告 " not in rt
    for d in ("Projection", "MyActions", "Rebuild"):
        for p in sorted((CORE / "Domain" / d).glob("*.cs")):
            src = p.read_text(encoding="utf-8")
            assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"


def test_migrated_mapping_length_workspacebundle_copy_routes_through_ux_text() -> None:
    mp = (PAGES / "MappingPage.xaml.cs").read_text(encoding="utf-8")
    lp = (PAGES / "LengthPage.xaml.cs").read_text(encoding="utf-8")
    wp = (PAGES / "WorkspaceBundlePage.xaml.cs").read_text(encoding="utf-8")
    mt = (CORE / "Domain" / "Mapping" / "MappingText.cs").read_text(encoding="utf-8")
    mpd = (CORE / "Domain" / "Mapping" / "MappingPayloads.cs").read_text(encoding="utf-8")
    lt = (CORE / "Domain" / "Length" / "LengthText.cs").read_text(encoding="utf-8")
    lv = (CORE / "Domain" / "Length" / "LengthPageViewModel.cs").read_text(encoding="utf-8")
    wt = (CORE / "Domain" / "WorkspaceBundle" / "WorkspaceBundleText.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Mapping_RootTextFormat"' in mp
    assert 'UxText.Get("UxCode_Mapping_SampleJson")' in mp
    assert 'UxText.Format("UxCode_Mapping_ReadOrderFailedFormat"' in mp
    assert 'CoreUxText.Format("UxCode_Mapping_ListStatusFormat"' in mt
    assert 'CoreUxText.Format("UxCode_Mapping_IssueLineWithSuggestionFormat"' in mt
    assert 'CoreUxText.Get("UxCode_Mapping_DraftMustBeJsonObject")' in mpd
    assert 'CoreUxText.Format("UxCode_Mapping_ParseFailedFormat"' in mpd
    assert 'UxText.Format("UxCode_Length_SlotHeaderFormat"' in lp
    assert 'UxText.Get("UxCode_Length_LoadBeforeSave")' in lp
    assert 'CoreUxText.Format("UxCode_Length_UsagePieceFormat"' in lt
    assert 'CoreUxText.Get("UxCode_Length_StatusAfterCheckOk")' in lt
    assert 'CoreUxText.Format("UxCode_Length_SpecNotFoundFormat"' in lv
    assert 'CoreUxText.Get("UxCode_Length_MinMustBeNonNegative")' in lv
    assert 'UxText.Format("UxCode_WorkspaceBundle_RootTextFormat"' in wp
    assert 'UxText.Get("UxCode_WorkspaceBundle_CoreServiceNotReady")' in wp
    assert 'CoreUxText.Format("UxCode_WorkspaceBundle_ExportSummaryFormat"' in wt
    assert 'CoreUxText.Format("UxCode_WorkspaceBundle_ImportContinueReadyFormat"' in wt
    assert 'CoreUxText.Get("UxCode_WorkspaceBundle_VerifyFailureNote")' in wt
    assert 'CoreUxText.Format("UxCode_WorkspaceBundle_ShowHeaderFormat"' in wt
    for src in (mp, lp, wp, mt, mpd, lt, lv, wt):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "数据根：" not in mp and "数据根：" not in wp
    assert "输入映射服务未就绪：" not in mp and "映射预设列表：count=" not in mt
    assert "mapping 草稿必须是 JSON object" not in mpd and "mapping JSON 解析失败：" not in mpd
    assert "长度服务未就绪。" not in lp and "▲ OVER（超限）" not in lt
    assert "spec 文件不存在：" not in lv and "min 必须是 >=0 的整数。" not in lv
    assert "核心服务未就绪" not in wp and "失败原因与修复：" not in wp
    assert "工作区包：" not in wt and "缺件列表，共 " not in wt and "复核结果：" not in wt
    for d in ("Mapping", "Length", "WorkspaceBundle"):
        for p in sorted((CORE / "Domain" / d).glob("*.cs")):
            src = p.read_text(encoding="utf-8")
            assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"
    zh = _resw("zh-CN")
    en = _resw("en-US")
    for prefix in ("UxCode_Mapping_", "UxCode_Length_", "UxCode_WorkspaceBundle_"):
        keys = sorted(k for k in zh if k.startswith(prefix))
        assert len(keys) >= 20, f"{prefix} 资源 key 数量异常: {len(keys)}"
        for k in keys:
            assert k in en and zh[k] and en[k], k
            assert not CJK.search(en[k]) and en[k] != zh[k], k
            assert sorted(re.findall(r"\{\d+\}", zh[k])) == sorted(re.findall(r"\{\d+\}", en[k])), f"占位符不一致: {k}"

def test_migrated_workbench_ade_commandpalette_ailedger_copy_routes_through_ux_text() -> None:
    wb = (PAGES / "WorkbenchPage.Ade.cs").read_text(encoding="utf-8")
    cp = (PAGES / "CommandPalettePage.xaml.cs").read_text(encoding="utf-8")
    ap = (PAGES / "AiLedgerPage.xaml.cs").read_text(encoding="utf-8")
    at = (CORE / "Domain" / "AiLedger" / "AiLedgerText.cs").read_text(encoding="utf-8")
    assert 'UxText.Get("UxCode_Workbench_SelectAdeNodeFirst")' in wb
    assert 'UxText.Get("UxCode_Workbench_RollbackFailed")' in wb
    assert 'UxText.Format("UxCode_Workbench_AdeTaskCreatedFormat"' in wb
    assert 'UxText.Get("UxCode_Workbench_AdeTaskNotGenerated")' in wb
    assert 'UxText.Format("UxCode_Workbench_AdeTaskStepAddedFormat"' in wb
    assert 'UxText.Get("UxCode_Workbench_AdeTaskStale")' in wb
    assert 'UxText.Format("UxCode_Workbench_AdeMultiStepAppliedFormat"' in wb
    assert 'UxText.Get("UxCode_Workbench_AdeNothingToRollback")' in wb
    assert 'UxText.Format("UxCode_Workbench_AdeArtifactRolledBackFormat"' in wb
    assert 'UxText.Format("UxCode_Workbench_AdeRolledBackFormat"' in wb
    assert 'UxText.Format("UxCode_CommandPalette_RecentFormat"' in cp
    assert 'UxText.Format("UxCode_CommandPalette_CatalogMetaFormat"' in cp
    assert 'UxText.Format("UxCode_CommandPalette_CatalogUnavailableFormat"' in cp
    assert 'UxText.Get("UxCode_CommandPalette_CatalogNotLoaded")' in cp
    assert 'UxText.Get("UxCode_CommandPalette_CapabilityReadOnlyNoBucket")' in cp
    assert 'UxText.Format("UxCode_CommandPalette_CapabilitySearchMetaFormat"' in cp
    assert 'UxText.Get("UxCode_CommandPalette_PlanGeneratedNotExecuted")' in cp
    assert 'UxText.Get("UxCode_CommandPalette_PlanNotGenerated")' in cp
    assert 'UxText.Get("UxCode_CommandPalette_PlanValidated")' in cp
    assert 'UxText.Get("UxCode_CommandPalette_PlanParseFailedPrefix")' in cp
    assert 'UxText.Get("UxCode_CommandPalette_MyActionsUnavailablePrefix")' in cp
    assert 'UxText.Format("UxCode_CommandPalette_MyActionRowFormat"' in cp
    assert 'UxText.Format("UxCode_CommandPalette_MyActionsMetaFormat"' in cp
    assert 'UxText.Format("UxCode_CommandPalette_CommandCountFormat"' in cp
    assert 'UxText.Format("UxCode_CommandPalette_RouteNotWiredFormat"' in cp
    assert 'UxText.Format("UxCode_AiLedger_RootTextFormat"' in ap
    assert 'UxText.Get("UxCode_AiLedger_RootNotReady")' in ap
    assert 'UxText.Get("UxCode_AiLedger_FailureReasonPrefix")' in ap
    assert 'UxText.Get("UxCode_AiLedger_ClearedFailureNote")' in ap
    assert 'UxText.Get("UxCode_AiLedger_HelpToggledNote")' in ap
    assert 'UxText.Get("UxCode_AiLedger_ServiceNotReady")' in ap
    assert 'UxText.Get("UxCode_AiLedger_AppendFailedPrefix")' in ap
    assert 'UxText.Get("UxCode_AiLedger_HistoryFailedPrefix")' in ap
    assert 'UxText.Get("UxCode_AiLedger_TraceFailedPrefix")' in ap
    assert 'UxText.Get("UxCode_AiLedger_VerifyFailedPrefix")' in ap
    assert 'UxText.Get("UxCode_AiLedger_ExportFailedPrefix")' in ap
    assert 'CoreUxText.Format("UxCode_AiLedger_HistorySummaryFormat"' in at
    assert 'CoreUxText.Get("UxCode_AiLedger_AppendAlready")' in at
    assert 'CoreUxText.Get("UxCode_AiLedger_AppendAdded")' in at
    assert 'CoreUxText.Get("UxCode_AiLedger_AppendReceipt")' in at
    assert 'CoreUxText.Format("UxCode_AiLedger_AppendReceiptFormat"' in at
    assert 'CoreUxText.Format("UxCode_AiLedger_TraceSummaryFormat"' in at
    assert 'CoreUxText.Format("UxCode_AiLedger_TraceRecordLineFormat"' in at
    assert 'CoreUxText.Format("UxCode_AiLedger_VerifySummaryFormat"' in at
    assert 'CoreUxText.Format("UxCode_AiLedger_ExportSummaryFormat"' in at
    for src in (wb, cp, ap, at):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "先选 ADE 节点" not in wb and "先生成 ADE 任务" not in wb and "没有可回滚的 patch" not in wb
    assert "最近：" not in cp and "我的动作不可用：" not in cp and "只读/无桶" not in cp
    assert "核心服务未就绪" not in ap and "失败原因与修复：" not in ap
    assert "数据根：" not in ap and "已生成计划；未执行" not in cp
    assert "史料 " not in at and "已导出史料 " not in at and "账本复核 ok=" not in at
    zh = _resw("zh-CN")
    en = _resw("en-US")
    for prefix in ("UxCode_CommandPalette_", "UxCode_AiLedger_"):
        keys = sorted(k for k in zh if k.startswith(prefix))
        assert len(keys) >= 9, f"{prefix} 资源 key 数量异常: {len(keys)}"
        for k in keys:
            assert k in en and zh[k] and en[k], k
            assert not CJK.search(en[k]) and en[k] != zh[k], k
            assert sorted(re.findall(r"\{\d+\}", zh[k])) == sorted(re.findall(r"\{\d+\}", en[k])), f"占位符不一致: {k}"
    for k in (
        "UxCode_Workbench_AdeTaskCreatedFormat", "UxCode_Workbench_AdeTaskNotGenerated",
        "UxCode_Workbench_AdeTaskStepAddedFormat", "UxCode_Workbench_AdeTaskStale",
        "UxCode_Workbench_AdeMultiStepAppliedFormat", "UxCode_Workbench_AdeNothingToRollback",
        "UxCode_Workbench_AdeArtifactRolledBackFormat", "UxCode_Workbench_AdeRolledBackFormat",
    ):
        assert k in en and zh[k] and en[k], k
        assert not CJK.search(en[k]) and en[k] != zh[k], k
        assert sorted(re.findall(r"\{\d+\}", zh[k])) == sorted(re.findall(r"\{\d+\}", en[k])), f"占位符不一致: {k}"


def test_migrated_point_translate_mainwindow_copy_routes_through_ux_text() -> None:
    pp = PAGES / "PointPage.xaml.cs"
    tp = PAGES / "TranslatePage.xaml.cs"
    mw = APP / "MainWindow.xaml.cs"
    pt = CORE / "Domain" / "Point" / "PointText.cs"
    pv = CORE / "Domain" / "Point" / "PointPageViewModel.cs"
    ts = CORE / "TranslationService.cs"
    bs = CORE / "BatchTranslationService.cs"
    ba = CORE / "BilingualAligner.cs"
    pp_src = pp.read_text(encoding="utf-8")
    tp_src = tp.read_text(encoding="utf-8")
    mw_src = mw.read_text(encoding="utf-8")
    pt_src = pt.read_text(encoding="utf-8")
    pv_src = pv.read_text(encoding="utf-8")
    ts_src = ts.read_text(encoding="utf-8")
    bs_src = bs.read_text(encoding="utf-8")
    ba_src = ba.read_text(encoding="utf-8")
    for needle in (
        'UxText.Format("UxCode_Point_RootTextFormat"',
        'UxText.Get("UxCode_Point_RootNotInitialized")',
        'UxText.Get("UxCode_Point_EmptyLibraryHint")',
        'UxText.Get("UxCode_Point_CreateConfirmRequired")',
        'UxText.Get("UxCode_Point_SourceLocatedStatus")',
        'UxText.Get("UxCode_Point_NoUsageRowsHint")',
        'UxText.Get("UxCode_Point_SelectPointFirst")',
        'UxText.Get("UxCode_Point_BindViewsConfirmRequired")',
        'UxText.Get("UxCode_Point_DefaultQaQuestion")',
        'UxText.Format("UxCode_Point_BoundViewsStatusFormat"',
        'UxText.Get("UxCode_Point_EditConfirmRequired")',
        'UxText.Get("UxCode_Point_RerenderConfirmRequired")',
    ):
        assert needle in pp_src, f"PointPage 缺资源路由 {needle}"
    for needle in (
        'CoreUxText.Format("UxCode_Point_LibraryStatusFormat"',
        'CoreUxText.Format("UxCode_Point_CreatedFormat"',
        'CoreUxText.Format("UxCode_Point_CreatedAlreadyFormat"',
        'CoreUxText.Format("UxCode_Point_DetailFormat"',
        'CoreUxText.Format("UxCode_Point_IssueLineFormat"',
        'CoreUxText.Get("UxCode_Point_IssuesHeader")',
        'CoreUxText.Get("UxCode_Point_SourceSummaryHeader")',
        'CoreUxText.Get("UxCode_Point_SourceSummaryNone")',
        'CoreUxText.Format("UxCode_Point_SourceSummaryCountFormat"',
        'CoreUxText.Format("UxCode_Point_SourceJumpClaimFormat"',
        'CoreUxText.Format("UxCode_Point_SourceJumpInputFormat"',
        'CoreUxText.Get("UxCode_Point_VersionsHeader")',
        'CoreUxText.Get("UxCode_Point_ListSeparator")',
        'CoreUxText.Format("UxCode_Point_HistoryFormat"',
        'CoreUxText.Format("UxCode_Point_UsageSummaryFormat"',
        'CoreUxText.Get("UxCode_Point_UsageLineStale")',
        'CoreUxText.Get("UxCode_Point_UsageInvalidHeader")',
        'CoreUxText.Format("UxCode_Point_InvalidViewItemFormat"',
        'CoreUxText.Format("UxCode_Point_UsageJumpFormat"',
        'CoreUxText.Format("UxCode_Point_PreviewFromUsageFormat"',
        'CoreUxText.Format("UxCode_Point_PreviewFromUsageStaleSuffixFormat"',
        'CoreUxText.Get("UxCode_Point_UnboundLongformView")',
        'CoreUxText.Get("UxCode_Point_UnboundCardView")',
        'CoreUxText.Get("UxCode_Point_UnboundQaView")',
        'CoreUxText.Format("UxCode_Point_StateItemFormat"',
        'CoreUxText.Format("UxCode_Point_StaleHintFormat"',
        'CoreUxText.Format("UxCode_Point_PreviewStateFormat"',
        'CoreUxText.Get("UxCode_Point_NoViews")',
        'CoreUxText.Format("UxCode_Point_EditAlreadyFormat"',
        'CoreUxText.Format("UxCode_Point_EditSavedFormat"',
        'CoreUxText.Format("UxCode_Point_RerenderFormat"',
        'CoreUxText.Get("UxCode_Point_AlreadySyncedSuffix")',
    ):
        assert needle in pt_src, f"PointText 缺资源路由 {needle}"
    assert 'CoreUxText.Get("UxCode_Point_SourceMustBeJsonObjectError")' in pv_src
    assert 'CoreUxText.Format("UxCode_Point_SourceJsonParseFailedFormat"' in pv_src
    for needle in (
        'UxText.Get("UxCode_Translate_WholeDocument")',
        'UxText.Get("UxCode_Translate_OfflineNotConfigured")',
        'UxText.Get("UxCode_Translate_MemoryHit")',
        'UxText.Get("UxCode_Translate_TranslatedStatus")',
        'UxText.Get("UxCode_Translate_BlockTranslatedStatus")',
        'UxText.Get("UxCode_Translate_OfflineBatchNotConfigured")',
        'UxText.Format("UxCode_Translate_BatchTranslatedFormat"',
        'UxText.Format("UxCode_Translate_BilingualSummaryFormat"',
        'UxText.Get("UxCode_Translate_GlossaryPassedSuffix")',
        'UxText.Get("UxCode_Translate_GlossaryIssueSeparator")',
        'UxText.Format("UxCode_Translate_MemoryCountFormat"',
    ):
        assert needle in tp_src, f"TranslatePage 缺资源路由 {needle}"
    assert 'CoreUxText.Get("UxCode_Translate_EmptyInputError")' in ts_src
    assert 'CoreUxText.Get("UxCode_Translate_EmptySectionsError")' in bs_src
    assert 'CoreUxText.Format("UxCode_Translate_GlossaryTermMissingFormat"' in ba_src
    for needle in (
        'UxText.Get("UxCode_MainWindow_CoreDegradedTitle")',
        'UxText.Get("UxCode_MainWindow_CoreLoadFailedFallback")',
        'UxText.Get("UxCode_MainWindow_RecoveryTitle")',
        'UxText.Get("UxCode_MainWindow_RecoveryMessage")',
        'UxText.Get("UxCode_MainWindow_CoreTimeoutTitle")',
        'UxText.Get("UxCode_MainWindow_CoreTimeoutMessage")',
        'UxText.Get("UxCode_MainWindow_DataRootNoticeTitle")',
        'UxText.Format("UxCode_MainWindow_StartupFailedTitleFormat"',
        'UxText.Get("UxCode_MainWindow_Retry")',
        'UxText.Format("UxCode_MainWindow_ActivationImportedFormat"',
        'UxText.Format("UxCode_MainWindow_ActivationImportFailedFormat"',
        'UxText.Get("UxCode_MainWindow_ModeSuffix")',
        'UxText.Get("UxCode_MainWindow_ModeLoading")',
        'UxText.Get("UxCode_MainWindow_ModeAbiSuffix")',
        'UxText.Get("UxCode_MainWindow_ModeDegraded")',
        'UxText.Get("UxCode_MainWindow_ModeIdle")',
    ):
        assert needle in mw_src, f"MainWindow 缺资源路由 {needle}"
    for src in (pp_src, tp_src, mw_src, pt_src, pv_src):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "UxText." in pp_src and "UxText." in tp_src and "UxText." in mw_src
    assert "CoreUxText." in pt_src and "CoreUxText." in pv_src
    assert "数据根：" not in pp_src and "先在要点库中选择一个要点。" not in pp_src
    assert "整篇" not in tp_src and "命中翻译记忆" not in tp_src
    assert "恢复模式" not in mw_src and "核心不可用（Degraded）" not in mw_src and "main.mode" not in mw_src
    assert "来源/证据问题" not in pt_src and "尚无 view" not in pt_src
    assert "source 必须是 JSON 对象" not in pv_src
    assert "没有可翻译的正文。" not in ts_src and "没有章节。" not in bs_src and "未出现在译文中" not in ba_src
    for p in sorted((CORE / "Domain" / "Point").glob("*.cs")):
        src = p.read_text(encoding="utf-8")
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"
    zh = _resw("zh-CN")
    en = _resw("en-US")
    for prefix, minimum in (("UxCode_Point_", 46), ("UxCode_Translate_", 14), ("UxCode_MainWindow_", 16)):
        keys = sorted(k for k in zh if k.startswith(prefix))
        assert len(keys) >= minimum, f"{prefix} 资源 key 数量异常: {len(keys)}"
        for k in keys:
            assert k in en and zh[k] and en[k], k
            assert not CJK.search(en[k]) and en[k] != zh[k], k
            assert sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", zh[k])) == sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", en[k])), f"占位符不一致: {k}"


def test_migrated_orders_migration_import_validation_settings_review_delivery_copy_routes_through_ux_text() -> None:
    page_routes = {
        "OrdersPage.xaml.cs": (
            'UxText.Format("UxCode_Orders_CoreNotReadyFormat"',
            'UxText.Get("UxCode_Orders_GoalCollapse")',
            'UxText.Get("UxCode_Orders_GoalExpand")',
        ),
        "MigrationPage.xaml.cs": (
            'UxText.Get("UxCode_Migration_PlanGenerated")',
            'UxText.Get("UxCode_Migration_GeneratePlanFirst")',
            'UxText.Get("UxCode_Migration_Completed")',
            'UxText.Get("UxCode_Migration_Failed")',
        ),
        "ImportPage.xaml.cs": (
            'UxText.Get("UxCode_Import_IadeOnlyFormat")',
            'UxText.Format("UxCode_Import_SelectedFormat"',
            'UxText.Get("UxCode_Import_SelectFileFirst")',
        ),
        "WorkbenchPage.Code.cs": (
            'UxText.Format("UxCode_WorkbenchCode_CheckFormat"',
            'UxText.Get("UxCode_WorkbenchCode_FormattedJson")',
            'UxText.Format("UxCode_WorkbenchCode_FormatFailedFormat"',
        ),
        "ValidationPage.xaml.cs": (
            'UxText.Format("UxCode_Validation_ScoreReportFormat"',
            'UxText.Get("UxCode_Validation_FixedSpacingStatus")',
            'UxText.Get("UxCode_Validation_AiNotConfigured")',
            'UxText.Get("UxCode_Validation_SystemPrompt")',
            'UxText.Format("UxCode_Validation_ReviewPromptFormat"',
            'UxText.Format("UxCode_Validation_TermVariantsFormat"',
            'UxText.Get("UxCode_Validation_Passed")',
        ),
        "SettingsPage.xaml.cs": (
            'UxText.Get("UxCode_Settings_DefaultOfflineNote")',
            'UxText.Get("UxCode_Settings_NetworkEnabledNote")',
            'UxText.Get("UxCode_Settings_NetworkDisabledNote")',
        ),
        "ReviewPage.xaml.cs": (
            'UxText.Get("UxCode_Review_Approved")',
            'UxText.Get("UxCode_Review_Rejected")',
        ),
        "PageUi.cs": (
            'UxText.Format("UxCode_PageUi_ErrorFormat"',
            'UxText.Get("UxCode_PageUi_CoreCallFailed")',
            'UxText.Get("UxCode_PageUi_CheckInput")',
        ),
        "DeliveryPage.xaml.cs": (
            'UxText.Format("UxCode_Delivery_GeneratedFormat"',
            'UxText.Format("UxCode_Delivery_IncompleteFormat"',
            'UxText.Format("UxCode_Delivery_HistoryFormat"',
        ),
        "StalePage.States.cs": ('UxText.Format("UxCode_Stale_ServiceNotReadyFormat"',),
        "SlotTasksPage.States.cs": ('UxText.Format("UxCode_SlotTasks_ServiceNotReadyFormat"',),
        "RebuildPage.States.cs": ('UxText.Format("UxCode_Rebuild_ServiceNotReadyFormat"',),
        "ConstraintPage.States.cs": ('UxText.Format("UxCode_Constraint_ServiceNotReadyFormat"',),
        "ProjectDetailPage.xaml.cs": ('UxText.Format("UxCode_ProjectDetail_StatusFormat"',),
        "MergePage.xaml.cs": (
            'UxText.Format("UxCode_Merge_MergedToFormat"',
            'UxText.Format("UxCode_Merge_FailedFormat"',
        ),
        "LibraryPage.xaml.cs": (
            'UxText.Get("UxCode_Library_NoProjects")',
            'UxText.Format("UxCode_Library_ProjectCountFormat"',
        ),
        "ExportPage.xaml.cs": (
            'UxText.Format("UxCode_Export_SectionCountFormat"',
            'UxText.Get("UxCode_Export_NoHistory")',
            'UxText.Get("UxCode_Export_Missing")',
            'UxText.Get("UxCode_Export_OutputDirRequired")',
            'UxText.Format("UxCode_Export_OutputDirUnavailableFormat"',
            'UxText.Get("UxCode_Export_FailedFallback")',
            'UxText.Format("UxCode_Export_ExportedFormatsFormat"',
        ),
        "SecurityPage.xaml.cs": ('UxText.Get("UxCode_Security_NoInjectionFound")',),
        "SearchPage.xaml.cs": ('UxText.Format("UxCode_Search_ResultCountFormat"',),
        "BlocksPage.xaml.cs": ('UxText.Format("UxCode_Blocks_SummaryFormat"',),
        "AgentPage.xaml.cs": (
            'UxText.Get("UxCode_Agent_ReadOnlyExecuted")',
            'UxText.Get("UxCode_Agent_PlanValidated")',
        ),
    }
    for name, needles in page_routes.items():
        src = (PAGES / name).read_text(encoding="utf-8")
        assert "UxText." in src, name
        for needle in needles:
            assert needle in src, f"{name} 缺资源路由 {needle}"
    appsvc = (APP / "AppServices.cs").read_text(encoding="utf-8")
    for needle in (
        'CoreUxText.Format("UxCode_AppServices_CoreLoadFailedFormat"',
        'CoreUxText.Format("UxCode_AppServices_CoreMissingFormat"',
        'CoreUxText.Format("UxCode_AppServices_AttemptedPathFormat"',
        'CoreUxText.Format("UxCode_AppServices_AbiMismatchFormat"',
    ):
        assert needle in appsvc, f"AppServices 缺资源路由 {needle}"
    for old in ("加载核心失败：", "找不到 nf_app_core.dll；请设置", "核心 ABI 不匹配："):
        assert old not in appsvc, f"AppServices 仍含旧中文 {old}"
    states = (CORE / "Domain" / "Ui" / "PageStateView.cs").read_text(encoding="utf-8")
    pagecopy = (CORE / "Domain" / "Ui" / "PageCopy.cs").read_text(encoding="utf-8")
    for needle in (
        'CoreUxText.Get("UxCode_PageState_LibraryEmptyHeadline")',
        'CoreUxText.Get("UxCode_PageState_SearchNoHitsAction")',
        'CoreUxText.Get("UxCode_PageState_ProjectUnreadableMessage")',
        'CoreUxText.Get("UxCode_PageState_RebuildServiceUnavailableHeadline")',
        'CoreUxText.Get("UxCode_PageState_StaleNoSavedReportsAction")',
        'CoreUxText.Get("UxCode_PageState_ConstraintEvalFailedFix")',
        'CoreUxText.Get("UxCode_PageState_SlotTasksNoIssuesMessage")',
        'CoreUxText.Get("UxCode_PageState_DomainPackDraftsEmptyHeadline")',
    ):
        assert needle in states, f"PageStateView 缺资源路由 {needle}"
    for prop in ("DeliveryTitle", "BackupTitle", "LibraryTitle", "MergeTitle", "SearchTitle", "SettingsTitle"):
        assert f'CoreUxText.Get("UxCode_PageCopy_{prop}")' in pagecopy, prop
    assert "Localization.IsEnglish" not in pagecopy
    for name, src in (("PageStateView.cs", states), ("PageCopy.cs", pagecopy), ("AppServices.cs", appsvc)):
        left = [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
        assert not left, f"{name} 仍含 CJK 字面量：{left[:5]}"
    for old in ("还没有项目", "从本机资料里找", "没有找到匹配项", "回到资料库"):
        assert old not in states, f"PageStateView 仍含旧中文 {old}"
    zh = _resw("zh-CN")
    en = _resw("en-US")
    for prefix, minimum in (
        ("UxCode_Orders_", 3), ("UxCode_Migration_", 4), ("UxCode_Import_", 3),
        ("UxCode_Validation_", 8), ("UxCode_Review_", 2), ("UxCode_Delivery_", 3),
        ("UxCode_ProjectDetail_", 1), ("UxCode_Merge_", 2), ("UxCode_Library_", 2),
        ("UxCode_Export_", 7), ("UxCode_Search_", 1), ("UxCode_Security_", 1),
        ("UxCode_Blocks_", 1), ("UxCode_Agent_", 2), ("UxCode_PageUi_", 6),
        ("UxCode_WorkbenchCode_", 3), ("UxCode_AppServices_", 4), ("UxCode_PageCopy_", 6),
        ("UxCode_PageState_", 121), ("UxCode_Stale_", 1),
    ):
        keys = sorted(k for k in zh if k.startswith(prefix))
        assert len(keys) >= minimum, f"{prefix} 资源 key 数量异常: {len(keys)}"
        for k in keys:
            assert k in en and zh[k] and en[k], k
            assert not CJK.search(en[k]) and en[k] != zh[k], k
            assert sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", zh[k])) == sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", en[k])), f"占位符不一致: {k}"


def test_migrated_last_round_pages_and_shared_shell_copy_routes_through_ux_text() -> None:
    """I-02 最后一轮：ProtectionLock/Style/Portable/Reader/Board/Editor/Ccos/Batch/Backup/Pack/Outline
    + 壳层/App 与对应 Core 服务文案，旧 zh 文案读真实 zh-CN resw。"""
    page_routes = {
        "ProtectionLockPage.xaml.cs": (
            "UxCode_ProtectionLock_RootPrefix", "UxCode_ProtectionLock_RootNotReady",
            "UxCode_ProtectionLock_RootOpsNote", "UxCode_ProtectionLock_RootGuardNote",
            "UxCode_ProtectionLock_HelpAnnouncement", "UxCode_ProtectionLock_ErrorPrefix",
            "UxCode_ProtectionLock_DetailPrefix", "UxCode_ProtectionLock_CreatePrefix",
            "UxCode_ProtectionLock_ReleasePrefix", "UxCode_ProtectionLock_CheckPrefix",
        ),
        "StylePage.xaml.cs": (
            "UxCode_Style_ExtractedFormat", "UxCode_Style_ExtractFirst", "UxCode_Style_Saved",
            "UxCode_Style_ScoreFormat", "UxCode_Style_PassedSuffix", "UxCode_Style_IssueJoinSeparator",
            "UxCode_Style_OfflineNotConfigured", "UxCode_Style_ReaderFontSizeFormat",
        ),
        "PortablePage.xaml.cs": (
            "UxCode_Portable_LabelExport", "UxCode_Portable_LabelImport", "UxCode_Portable_LabelMerge",
            "UxCode_Portable_ExportedFormat", "UxCode_Portable_ConflictsSuffixFormat",
            "UxCode_Portable_OverwrittenSuffixFormat", "UxCode_Portable_Busy",
            "UxCode_Portable_RunningFormat", "UxCode_Portable_FailedFormat",
        ),
        "ReaderPage.xaml.cs": (
            "UxCode_Reader_EmptyHint", "UxCode_Reader_BookmarkPositionFormat",
            "UxCode_Reader_PrintDialogClosed", "UxCode_Reader_PrintFailedFormat",
            "UxCode_Reader_CoreNotLoaded", "UxCode_Reader_NoWindowHandle", "UxCode_Reader_PrintPreviewFormat",
        ),
        "BoardPage.xaml.cs": (
            "UxCode_Board_SummaryFormat", "UxCode_Board_NoInputFiles", "UxCode_Board_SelectJobFirst",
            "UxCode_Board_RetryStatusFormat", "UxCode_Board_ReplayStatusFormat",
        ),
        "EditorPage.xaml.cs": (
            "UxCode_Editor_MatchCountFormat", "UxCode_Editor_SelectMatchFirst",
            "UxCode_Editor_ReplacedLineFormat", "UxCode_Editor_ReplacedCountFormat",
        ),
        "CcosPage.xaml.cs": (
            "UxCode_Ccos_ImportValidated", "UxCode_Ccos_ImportFirst", "UxCode_Ccos_ReviewApproved",
            "UxCode_Ccos_ReviewRejected", "UxCode_Ccos_InvalidMaxSeconds", "UxCode_Ccos_TaskBuilt",
        ),
        "BatchPage.xaml.cs": (
            "UxCode_Batch_Replaying", "UxCode_Batch_CancelledPrefix",
            "UxCode_Batch_ReplayResultFormat", "UxCode_Batch_RunSummaryFormat",
        ),
        "BackupPage.xaml.cs": (
            "UxCode_Backup_RestoredFormat", "UxCode_Backup_RestoreFailedFormat",
            "UxCode_Backup_InProgress", "UxCode_Backup_BackedUpFormat", "UxCode_Backup_CreateFailedFormat",
        ),
        "PackPage.xaml.cs": (
            "UxCode_Pack_Installed", "UxCode_Pack_InstallFailedFormat",
            "UxCode_Pack_None", "UxCode_Pack_CountFormat",
        ),
        "OutlinePage.xaml.cs": (
            "UxCode_Outline_AssembleFirst", "UxCode_Outline_HeadingCountFormat",
            "UxCode_Outline_StatsFormat", "UxCode_Outline_UpdatedNote",
            "UxCode_Outline_BudgetFormat", "UxCode_Outline_RhythmFormat", "UxCode_Outline_ReasonsSeparator",
        ),
    }
    for name, keys in page_routes.items():
        src = (PAGES / name).read_text(encoding="utf-8")
        assert "UxText." in src, name
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{name} 仍含 CJK 字面量"
        for key in keys:
            assert f'UxText.Get("{key}")' in src or f'UxText.Format("{key}"' in src, f"{name} 缺资源路由 {key}"

    app_routes = {
        "MainWindow.Screenshot.cs": (
            "UxCode_MainWindowShot_ExitLabel", "UxCode_MainWindowShot_EnterLabel",
            "UxCode_MainWindowShot_ExitAutomation", "UxCode_MainWindowShot_EnterAutomation",
            "UxCode_MainWindowShot_MaskTitle", "UxCode_MainWindowShot_MaskAutomation",
            "UxCode_MainWindowShot_MaskBody", "UxCode_MainWindowShot_MaskExitLabel",
            "UxCode_MainWindowShot_MaskExitAutomation", "UxCode_MainWindowShot_MaskHint",
        ),
        "MainWindow.Responsive.cs": (
            "UxCode_MainWindowResponsive_NavCollapse", "UxCode_MainWindowResponsive_NavExpand",
            "UxCode_MainWindowResponsive_NavCollapseTip", "UxCode_MainWindowResponsive_NavExpandTip",
            "UxCode_MainWindowResponsive_NavCloseDrawer", "UxCode_MainWindowResponsive_NavOpenDrawer",
            "UxCode_MainWindowResponsive_NavCloseDrawerTip", "UxCode_MainWindowResponsive_NavDrawerTip",
        ),
        "App.xaml.cs": (
            "UxCode_App_StartupPreflightFailedFormat", "UxCode_App_RootLockHeldFormat",
            "UxCode_App_NewInstanceUnlockedNotice", "UxCode_App_UnhandledTitle",
            "UxCode_App_UnhandledBodySuffix", "UxCode_App_UnhandledClose",
            "UxCode_App_StartupFailedTitle", "UxCode_App_FallbackBodyFormat",
        ),
    }
    for name, keys in app_routes.items():
        src = (APP / name).read_text(encoding="utf-8")
        assert "UxText." in src, name
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{name} 仍含 CJK 字面量"
        for key in keys:
            assert f'UxText.Get("{key}")' in src or f'UxText.Format("{key}"' in src, f"{name} 缺资源路由 {key}"

    core_zero_literals = (
        "Domain/ProtectionLock/ProtectionLockText.cs", "PortableService.cs", "SafeZip.cs",
        "MarkdownBlocks.cs", "CcosService.cs", "BatchJobService.cs", "JobStore.cs",
        "PackInstaller.cs", "OutlineSolver.cs", "OutlineService.cs", "OutlineStats.cs",
        "Sharing/ShareSafeText.cs",
    )
    for rel in core_zero_literals:
        src = (CORE / rel).read_text(encoding="utf-8")
        assert "CoreUxText." in src, rel
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{rel} 仍含 CJK 字面量"

    core_routes = {
        "Domain/ProtectionLock/ProtectionLockText.cs": (
            "UxCode_ProtectionLock_StaleSuffix", "UxCode_ProtectionLock_ReleasedByPrefix",
            "UxCode_ProtectionLock_ReasonInlinePrefix", "UxCode_ProtectionLock_ReasonDotPrefix",
            "UxCode_ProtectionLock_LockedByPrefix", "UxCode_ProtectionLock_ListTotalPrefix",
            "UxCode_ProtectionLock_ShowLockPrefix", "UxCode_ProtectionLock_RecordKeptPrefix",
            "UxCode_ProtectionLock_BlockedLockInfix", "UxCode_ProtectionLock_PathPrefix",
            "UxCode_ProtectionLock_FixPrefix",
        ),
        "PortableService.cs": (
            "UxCode_Portable_RejectOutsidePath", "UxCode_Portable_ImportOverwritten",
            "UxCode_Portable_ImportConflictsSkipped", "UxCode_Portable_MergeDone",
        ),
        "SafeZip.cs": (
            "UxCode_Portable_ZipTooManyEntriesFormat", "UxCode_Portable_ZipPathEscapeFormat",
            "UxCode_Portable_ZipDuplicateEntryFormat", "UxCode_Portable_ZipTotalSizeExceededFormat",
            "UxCode_Portable_ZipCompressionRatioExceededFormat",
        ),
        "MarkdownBlocks.cs": (
            "UxCode_Editor_DefaultHeading", "UxCode_Editor_DefaultListItem", "UxCode_Editor_DefaultQuote",
        ),
        "CcosService.cs": (
            "UxCode_Ccos_TaskParseFailedFormat", "UxCode_Ccos_FixCheckJson", "UxCode_Ccos_TaskNotJsonObject",
            "UxCode_Ccos_ReviewFieldsRequired", "UxCode_Ccos_FixFillFields",
            "UxCode_Ccos_ProjectParseFailedFormat", "UxCode_Ccos_ProjectNotJsonObject", "UxCode_Ccos_FixCheckProject",
        ),
        "BatchJobService.cs": ("UxCode_Batch_CancelledUnprocessed",),
        "JobStore.cs": (
            "UxCode_Board_JobsTopLevelNotArray", "UxCode_Board_JobsCorruptFormat",
            "UxCode_Board_JobsCorruptQuarantinedFormat", "UxCode_Board_UserCancelledMessage",
        ),
        "PackInstaller.cs": (
            "UxCode_Pack_SourceDirMissing", "UxCode_Pack_FixChoosePackDir", "UxCode_Pack_MissingManifest",
            "UxCode_Pack_FixChooseManifestDir", "UxCode_Pack_NotJsonObject", "UxCode_Pack_ParseFailedFormat",
            "UxCode_Pack_FixSchema", "UxCode_Pack_MissingId", "UxCode_Pack_AlreadyExistsFormat",
            "UxCode_Pack_FixUninstallOrRoot", "UxCode_Pack_CopyFailedFormat", "UxCode_Pack_FixPermissionsSpace",
        ),
        "OutlineSolver.cs": (
            "UxCode_Outline_SolveAddSectionsFormat", "UxCode_Outline_SolveDistributeFormat",
            "UxCode_Outline_NoSections", "UxCode_Outline_MeanStdFormat", "UxCode_Outline_TooShort",
            "UxCode_Outline_TooLong", "UxCode_Outline_Balanced",
        ),
        "OutlineService.cs": ("UxCode_Outline_DefaultSectionTitle",),
        "OutlineStats.cs": ("UxCode_Outline_DefaultSectionTitle", "UxCode_Outline_ArgumentTemplate"),
        "Sharing/ShareSafeText.cs": ("UxCode_MainWindowShot_HiddenPlaceholder",),
    }
    for rel, keys in core_routes.items():
        src = (CORE / rel).read_text(encoding="utf-8")
        for key in keys:
            assert f'CoreUxText.Get("{key}")' in src or f'CoreUxText.Format("{key}"' in src, f"{rel} 缺资源路由 {key}"

    style = (CORE / "StyleProfileService.cs").read_text(encoding="utf-8")
    for key in (
        "UxCode_Style_IssueDoubleSpace", "UxCode_Style_IssueSentenceLengthFormat",
        "UxCode_Style_IssueBannedFormat", "UxCode_Style_IssueTermVariantFormat", "UxCode_Style_TermSeparator",
    ):
        assert f'CoreUxText.Get("{key}")' in style or f'CoreUxText.Format("{key}"' in style, f"StyleProfileService 缺资源路由 {key}"
    for old in ("连续空格", "句长偏差过大", "禁词：", "术语变体："):
        assert old not in style, f"StyleProfileService 仍含 UI 中文 {old}"
    fingerprint = (CORE / "StyleFingerprintService.cs").read_text(encoding="utf-8")
    for key in (
        "UxCode_Style_FingerprintAvgFormat", "UxCode_Style_FingerprintFirstPersonFormat",
        "UxCode_Style_FingerprintPassiveFormat", "UxCode_Style_FingerprintPunctuationFormat",
    ):
        assert f'CoreUxText.Format("{key}"' in fingerprint, f"StyleFingerprintService 缺资源路由 {key}"
    for old in ("平均句长 ", "第一人称 ", "被动标记 ", "标点 "):
        assert old not in fingerprint, f"StyleFingerprintService 仍含 UI 中文 {old}"
    safe = (CORE / "Sharing" / "ShareSafeText.cs").read_text(encoding="utf-8")
    assert "public static string Hidden" in safe and "CoreUxText" in safe

    zh = _resw("zh-CN")
    en = _resw("en-US")
    for prefix, minimum in (
        ("UxCode_ProtectionLock_", 21), ("UxCode_MainWindowShot_", 11),
        ("UxCode_MainWindowResponsive_", 8), ("UxCode_Style_", 17), ("UxCode_Portable_", 18),
        ("UxCode_Reader_", 7), ("UxCode_Board_", 9), ("UxCode_App_", 8), ("UxCode_Editor_", 7),
        ("UxCode_Ccos_", 14), ("UxCode_Batch_", 5), ("UxCode_Backup_", 5), ("UxCode_Pack_", 16),
        ("UxCode_Outline_", 16),
    ):
        keys = sorted(k for k in zh if k.startswith(prefix))
        assert len(keys) >= minimum, f"{prefix} 资源 key 数量异常: {len(keys)}"
        for k in keys:
            assert k in en and zh[k] and en[k], k
            assert not CJK.search(en[k]) and en[k] != zh[k], k
            assert sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", zh[k])) == sorted(re.findall(r"\{(\d+)(?::[^}]*)?\}", en[k])), f"占位符不一致: {k}"
