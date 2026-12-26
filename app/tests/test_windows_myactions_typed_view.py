"""A-02：MyActionsPage 接入 typed MyActions domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. MyActionsPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/GetValue</System.Text.Json/ToJsonString）。
2. 读/展示路径全部经 Domain/MyActions 的 MyActionsViewParser + typed view + MyActionsPageViewModel；
   写/查找请求经 MyActionSpecPayload / MyActionParamsPayload 边界原样转发 MyActionsService。
3. typed domain 不依赖 XAML；除 payloads 请求边界外 0 节点类型；parser/text 只用 JsonElement/JsonSerializer。
4. 页面保留 XAML 控件名/事件/旧文案与 V6-60 页面契约锚点（approve_steps / ApprovedSteps / NF-MA-）。
5. Core 测试接线存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "MyActions"
PAGE = SRC / "NFStudio.App" / "Pages" / "MyActionsPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "MyActionsPage.xaml"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')
DOMAIN_FILES = (
    "MyActionsViews.cs",
    "MyActionsText.cs",
    "MyActionsViewParser.cs",
    "MyActionsPayloads.cs",
    "MyActionsPageViewModel.cs",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：旧中文锚点改从 zh-CN resw 读回；resw 实际换行还原为旧 C# 字面量的 \\n 转义形式。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 MyActions 引用的 key: {missing}"
    return "\n".join(resw[key].replace("\n", "\\n") for key in keys)


def test_myactions_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 MyActions typed 领域文件 {name}"


def test_myactions_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"MyActionsPage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", "PageUi.S(", "PageUi.Truth(", "AsObject(", "NodeText("):
        assert edge not in page, f"MyActionsPage.xaml.cs 仍含旧 JSON 边 {edge}"


def test_myactions_domain_is_ui_free_and_only_payloads_touch_nodes() -> None:
    for name in DOMAIN_FILES:
        text = _read(DOMAIN / name)
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        if name == "MyActionsPayloads.cs":
            # 唯一写请求边界：MyActionsService.Save/Update/Show/Run 既有签名要求 JSON object 入参，服务不在 A-02 可改面。
            assert "System.Text.Json.Nodes" in text, name
            assert "MyActionSpecPayload" in text and "MyActionParamsPayload" in text, name
            assert "JsonObject" in text and "JsonNode.Parse" in text and "out string error" in text, name
            assert "JsonArray" not in text and "GetValue<" not in text, name
            continue
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 仍含旧 JSON 节点类型 {forbidden}"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"


def test_myactions_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.MyActions;",
        "private MyActionsPageViewModel ViewModel() => new(_svc.MyActions.Require());",
        "ViewModel().List()",
        "ViewModel().Show(TargetName(), TargetId(), version, parameters)",
        "ViewModel().Save(spec, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? \"\")",
        "ViewModel().Update(TargetName(), TargetId(), spec, expected, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? \"\")",
        "ViewModel().Run(TargetName(), TargetId(), version, parameters, approve.ToArray())",
        "call.Response.Ok", "ShowError(call.Response)",
        "call.Response.Error?.Code ?? \"\"",
        "RenderShow(call.Value)", "RenderOperation(call.Value)", "RenderRun(call.Value)",
        "ShellActivity.ReportSaved(call.Value.Name)",
        "MyActionSpecPayload? ParseSpec()", "MyActionSpecPayload.Parse(SpecBox.Text, out var error)",
        "MyActionParamsPayload? ParseParams()", "MyActionParamsPayload.Parse(ParamsBox.Text, out var error)",
        "RenderShow(MyActionsShowView res)", "RenderOperation(MyActionsOperationView res)", "RenderRun(MyActionsRunView res)",
        "List<MyActionIssueView> issues", "List<MyActionShowStepView> steps",
        "res.HasAction", "res.ActionSpecJson", "res.ActionName", "res.ActionId",
        "res.HasParams", "res.ParamsProvidedJson", "res.ParamsEffectiveJson", "res.ParamsMissingJson", "res.ParamsUnknownJson",
        "res.Steps", "res.ParamIssues", "res.Version", "res.Source", "res.AllValid", "res.ShowDigest",
        "st.Index", "st.Id", "st.Op", "st.IsWrite", "st.Capability", "st.Valid", "st.Label",
        "st.ArgsJson", "st.EffectiveArgsJson", "st.EffectiveArgsDigest", "st.HasUnresolved", "st.UnresolvedJson", "st.Issues",
        "res.Record", "rec.Name", "rec.Description", "rec.By", "rec.CreatedAt", "rec.UpdatedAt", "rec.Steps", "st.ArgsJson",
        "res.Status", "res.RunId", "res.RunDigest", "res.ActionVersion", "res.CompletedStepsJson", "res.PendingStepsJson", "res.ApproveStepsJson",
        "res.Error is not null", "err.StepId", "err.StepIndex", "err.Op", "err.Code", "err.Message", "err.Fix",
        "st.Error is not null", "st.Error.Code", "st.Error.Message", "st.Error.Fix", "st.Status", "st.ResultDigest",
    ):
        assert needle in page, f"MyActionsPage 未接 typed 域：{needle}"

    parser = _read(DOMAIN / "MyActionsViewParser.cs")
    for name in (
        "public static MyActionsListView List(CoreResponse response)",
        "public static MyActionsShowView Show(CoreResponse response)",
        "public static MyActionsOperationView Operation(CoreResponse response)",
        "public static MyActionsRunView Run(CoreResponse response)",
        "MyActionsText.Root(response)", "MyActionsText.ObjectItems(", "MyActionsText.RawOr(", "MyActionsText.RawOrNull(",
        "MyActionsText.RawValue(", "MyActionsText.HasNonEmptyArray(", "BuildSpecJson(",
    ):
        assert name in parser, f"MyActionsViewParser 缺 {name}"

    views = _read(DOMAIN / "MyActionsViews.cs")
    for name in (
        "MyActionsListView", "MyActionListItemView", "MyActionInvalidView", "MyActionIssueView",
        "MyActionsShowView", "MyActionShowStepView", "MyActionsOperationView", "MyActionRecordView",
        "MyActionRecordStepView", "MyActionsRunView", "MyActionRunErrorView", "MyActionRunStepView", "MyActionStepErrorView",
        "ActionSpecJson", "ParamsProvidedJson", "HasUnresolved", "IsWrite", "WriteText",
    ):
        assert name in views, f"MyActionsViews 缺 typed 成员 {name}"

    vm = _read(DOMAIN / "MyActionsPageViewModel.cs")
    for name in (
        "MyActionsCall<T>", "MyActionsPageViewModel", "MyActionsService",
        "_service.List()",
        "_service.Show(name, id, version, parameters.Value)",
        "_service.Save(action.Value, confirm, reason)",
        "_service.Update(name, id, action.Value, expectedVersion, confirm, reason)",
        "_service.Run(name, id, version, parameters.Value, approveSteps)",
        "MyActionsViewParser.List(response)", "MyActionsViewParser.Show(response)",
        "MyActionsViewParser.Operation(response)", "MyActionsViewParser.Run(response)",
        "public MyActionsCall<MyActionsShowView> Show(string? name, string? id, int? version, MyActionParamsPayload parameters)",
        "public MyActionsCall<MyActionsOperationView> Save(MyActionSpecPayload action, bool confirm, string reason)",
        "public MyActionsCall<MyActionsOperationView> Update(string? name, string? id, MyActionSpecPayload action,",
        "public MyActionsCall<MyActionsRunView> Run(string? name, string? id, int? version, MyActionParamsPayload parameters,",
    ):
        assert name in vm, f"MyActionsPageViewModel 缺 {name}"
    assert "System.Text.Json" not in vm and "JsonObject" not in vm and "JsonNode" not in vm

    text = _read(DOMAIN / "MyActionsText.cs")
    for name in (
        "Root(", "Text(", "Raw(", "RawValue(", "RawOr(", "RawOrNull(", "Property(", "Object(",
        "ObjectItems(", "HasNonEmptyArray(", "JsonValueKind.String", "JsonSerializer.SerializeToElement",
    ):
        assert name in text, f"MyActionsText 缺 {name}"

    payloads_src = _read(DOMAIN / "MyActionsPayloads.cs")
    payloads = payloads_src + "\n" + _zh_copy(payloads_src)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for name in (
        "MyActionSpecPayload", "MyActionParamsPayload", "JsonNode.Parse(raw)",
        "动作规格为空", "动作规格顶层必须是 JSON object", "动作规格 JSON 解析失败：",
        "参数必须是 JSON object", "参数 JSON 解析失败：", "new JsonObject()",
    ):
        assert name in payloads, f"MyActionsPayloads 缺 {name}"


def test_myactions_page_keeps_v6_anchors_handlers_controls_and_copy() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    domain = "".join(_read(DOMAIN / name) for name in DOMAIN_FILES)
    combined = page + domain + "\n" + _zh_copy(page, domain)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({"OnPageKeyDown", "OnBack", "OnHelp", "OnList", "OnActionSelected", "OnSave",
                              "OnUpdate", "OnShow", "OnRun", "OnClearApproval"}), f"MyActionsPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        if handler == "OnBack":
            continue
        assert f"private void {handler}(" in page, f"MyActionsPage 缺 XAML 事件处理器 {handler}"
    assert "SpecBox.TextChanged += OnSpecTextChanged;" in page
    assert "private void OnSpecTextChanged(object sender, TextChangedEventArgs e)" in page
    for control in (
        "BackButton", "HelpButton", "RootText", "HelpText", "ListButton", "NameBox", "IdBox", "VersionBox",
        "ActionsList", "StatusText", "SpecBox", "ExpectedVersionBox", "ReasonBox", "ConfirmCheck",
        "SaveButton", "UpdateButton", "ParamsBox", "ShowButton", "StepsText", "StepsList",
        "ApproveNoteText", "RunButton", "ClearApprovalButton", "ResultText", "StepResultText", "ErrorText",
    ):
        assert f'x:Name="{control}"' in xaml, f"MyActionsPage XAML 缺控件 {control}"
    for control in (
        "RootText", "HelpText", "SpecBox", "NameBox", "IdBox", "VersionBox", "ActionsList", "StatusText",
        "ExpectedVersionBox", "ReasonBox", "ConfirmCheck", "ParamsBox", "StepsList", "StepsText",
        "ApproveNoteText", "ResultText", "StepResultText", "ErrorText",
    ):
        assert control in page, f"MyActionsPage 代码未使用控件 {control}"
    for token in ("approve_steps", "ApprovedSteps", "NF-MA-", "OnPageKeyDown", "VirtualKey.Escape"):
        assert token.lower() in combined.lower(), f"MyActionsPage 缺 V6-60 契约锚点 {token}"
    for anchor in (
        # 解析 / 校验文案（Page 或 payload 边界）
        "动作规格为空", "动作规格顶层必须是 JSON object", "动作规格 JSON 解析失败：",
        "参数必须是 JSON object", "参数 JSON 解析失败：", "version 必须是 ≥1 的整数",
        "expected_version 必须是 ≥1 的整数", " · 修复：检查 JSON 语法",
        # 页面常驻文案
        "数据根：", " · list/show 只读零写；save/update 写 op（fs_write + capability edit + consent + confirm + 非空 reason）",
        " · run 每步经同一 core op 分派层：只读步骤直接；写步骤必须显式选中该步骤作为 approve_steps + 会话 grant 允许该 op 能力桶 + 该步有效参数显式 confirm=true/reason；缺任一该步 blocked 并停",
        "帮助已切换；写步骤必须逐个显式选中批准；缺 grant 或显式 confirm/reason 会在该步 blocked 并停；不会自动补 consent/confirm",
        "错误与修复提示：",
        # 列表
        " · steps=", " · write=", " · params=", " · digest=", "列表：count=", " total=", " invalid=",
        " list_digest=", " · INVALID ", "我的动作列表状态：",
        # show
        "action=", " name=", " version=", " source=", " all_valid=", " show_digest=",
        "params provided=", " effective=", " missing=", " unknown=", "  PARAM ISSUE ", " @ ",
        " capability=", " valid=", " label=", " · effective_args=", "    args=", "    effective_args=",
        " digest=", "    unresolved=", "    ISSUE ", "我的动作步骤详情：",
        "本次显式批准（approve_steps）：", "（无；写步骤会 blocked）", "；每次运行都需重新显式选择",
        # operation
        "my-action ", " action_id=", " previous_version=", " already=", " changed=", "action_digest=",
        " receipt_digest=", "saved=", " history=", " description=", " by=", " created_at=", " updated_at=",
        "  step id=", " op=", " args=", "保存或更新结果：",
        # run
        "status=", " run_id=", " run_digest=", " completed_steps=", " pending_steps=", " approve_steps=",
        "ERROR step=", " index=", " · FIX：", "    ERROR ", "运行结果：", "逐步运行结果：",
        "运行被挡或失败：见上方 ERROR 的 step_id/op/code/message/fix；completed/pending 与 run_digest 保留在运行结果中",
    ):
        assert anchor in combined, f"MyActionsPage 缺旧文案 {anchor}"


def test_myactions_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.MyActionsViewTests.Run(Check);" in program
    tests = _read(TESTS / "MyActionsViewTests.cs")
    for needle in (
        "MyActionsViewParser.List(", "MyActionsViewParser.Show(", "MyActionsViewParser.Operation(", "MyActionsViewParser.Run(",
        "MyActionSpecPayload.Parse(", "MyActionParamsPayload.Parse(",
        "MyActionsText.Text(", "MyActionsText.RawValue(", "MyActionsText.RawOr(", "MyActionsText.RawOrNull(",
        "MyActionsText.ObjectItems(", "MyActionsText.HasNonEmptyArray(", "CoreResponse.Parse(",
    ):
        assert needle in tests, f"MyActionsViewTests 未覆盖 {needle}"



def test_myactions_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    payloads = _read(DOMAIN / "MyActionsPayloads.cs")
    keys = set(UX_REF.findall(page)) | set(UX_REF.findall(payloads))
    assert len(keys) >= 23, f"MyActions UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"MyActions 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"MyActions 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
        assert sorted(re.findall(r"\{\d+\}", zh[key])) == sorted(re.findall(r"\{\d+\}", en[key])), f"占位符不一致: {key}"
    for needle in (
        'UxText.Format("UxCode_MyActions_RootTextFormat"',
        'UxText.Get("UxCode_MyActions_RootNotReady")',
        'UxText.Get("UxCode_MyActions_HelpToggledName")',
        'UxText.Format("UxCode_MyActions_ErrorFixFormat"',
        'UxText.Get("UxCode_MyActions_VersionInvalidError")',
        'UxText.Format("UxCode_MyActions_ListStatusFormat"',
        'UxText.Format("UxCode_MyActions_ListStatusAutomationFormat"',
        'UxText.Format("UxCode_MyActions_StepsDetailAutomationFormat"',
        'UxText.Get("UxCode_MyActions_StepWrite")',
        'UxText.Get("UxCode_MyActions_StepReadOnly")',
        'UxText.Format("UxCode_MyActions_ApproveNoteFormat"',
        'UxText.Get("UxCode_MyActions_ApproveNone")',
        'UxText.Get("UxCode_MyActions_ApproveResetHint")',
        'UxText.Get("UxCode_MyActions_ExpectedVersionInvalidError")',
        'UxText.Format("UxCode_MyActions_SaveResultAutomationFormat"',
        'UxText.Format("UxCode_MyActions_RunResultAutomationFormat"',
        'UxText.Format("UxCode_MyActions_StepResultAutomationFormat"',
        'UxText.Get("UxCode_MyActions_RunBlockedStatus")',
    ):
        assert needle in page, f"MyActionsPage 缺资源路由: {needle}"
    for needle in (
        'CoreUxText.Get("UxCode_MyActions_SpecEmptyError")',
        'CoreUxText.Get("UxCode_MyActions_SpecTopLevelNotObjectError")',
        'CoreUxText.Format("UxCode_MyActions_SpecParseFailedFormat"',
        'CoreUxText.Get("UxCode_MyActions_ParamsNotObjectError")',
        'CoreUxText.Format("UxCode_MyActions_ParamsParseFailedFormat"',
    ):
        assert needle in payloads, f"MyActionsPayloads 缺资源路由: {needle}"
    for src in (page, payloads):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    for p in sorted(DOMAIN.glob("*.cs")):
        src = _read(p)
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"
    assert "数据根：" not in page and "我的动作列表状态：" not in page
    assert "动作规格为空" not in payloads and "参数必须是 JSON object" not in payloads
