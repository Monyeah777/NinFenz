"""A-02：TaskCenterPage 接入 typed Domain/TaskCenter 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. TaskCenterPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/JsonElement/
   GetValue</System.Text.Json/JsonSerializer 全 0），旧 _taskIds 字段与 S/Truth 边已退场。
2. submit/run/cancel/retry/show/list/logs/verify 全部经 Domain/TaskCenter 的 typed view + parser +
   TaskCenterPageViewModel；页面保留全部 TaskCenterService 调用形态与 confirm/reason 入参。
3. Domain/TaskCenter 无 UI 依赖、无旧节点类型；文本助手只用 JsonElement，S/Truth/as 对象/is 数组/
   Count/prop is null 语义保留。
4. XAML 控件名、事件处理器、旧文案、键盘/读屏锚点保留（XAML 未改），v6_58 静态 op 锚点仍在。
5. parser 保留旧页对缺失/非对象字段、retry_of null 与空串区分、数组原样遍历（含非对象项为空格）、
   invalid 原始 Count、verify ok 的文本/Truth 双语义。
6. Core 测试接线与覆盖存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "TaskCenter"
PAGE = SRC / "NFStudio.App" / "Pages" / "TaskCenterPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "TaskCenterPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "TaskCenterService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
DOMAIN_FILES = ("TaskCenterText.cs", "TaskCenterViews.cs", "TaskCenterViewParser.cs", "TaskCenterPageViewModel.cs")
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 造兼容视图；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_copy(page: str) -> str:
    """P1-4：页面经 UxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    keys = UX_REF.findall(page)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 TaskCenterPage 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_taskcenter_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 TaskCenter typed 领域文件 {name}"
    assert (TESTS / "TaskCenterViewTests.cs").is_file(), "缺少 TaskCenterViewTests"


def test_taskcenter_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonException", "GetValue<", "GetValue(", "JsonSerializer", "JsonDocument", "Newtonsoft"):
        assert forbidden not in page, f"TaskCenterPage.xaml.cs 仍含 {forbidden}"
    for edge in (".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", "PageUi.S(", "PageUi.Truth(",
                 "private static string S(", "private static bool Truth("):
        assert edge not in page, f"TaskCenterPage.xaml.cs 仍含旧 JSON 边 {edge}"
    assert len(re.findall(r"\bJson[A-Z]", page)) == 0, "TaskCenterPage.xaml.cs 仍出现 JSON 类型名"
    assert "using System.Text.Json" not in page
    assert "_taskIds" not in page, "旧 _taskIds JSON 状态字段应已迁入 TaskCenterPageViewModel"
    assert re.search(r"(?<![A-Za-z])S\(", page) is None, "页面不应再调用旧 S() 文本助手"
    assert "Truth(" not in page, "页面不应再调用旧 Truth() 布尔助手"
    assert 'node["' not in page and "node?[" not in page, "页面仍按 JSON 节点下标取值"


def test_taskcenter_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.TaskCenter;",
        "private ServiceGraph _svc = ServiceGraph.Current;",
        "private readonly TaskCenterPageViewModel _vm = new();",
        "TaskCenterViewParser.Operation(r)", "TaskCenterViewParser.Operation(r)?.Task",
        "TaskCenterViewParser.Task(r)", "TaskCenterViewParser.Listing(r)",
        "TaskCenterViewParser.Logs(r)", "TaskCenterViewParser.Verify(r)",
        "_vm.AcceptTask(task)", "_vm.AcceptList(res)", "_vm.AcceptLogs(res)", "_vm.AcceptVerify(res)",
        "_vm.TaskIds.Count", "_vm.TaskIds[i]",
        "Err(r)",
        "if (e.Key == VirtualKey.Escape && Frame.CanGoBack)",
        "private void RenderTask(TaskCenterTaskView? task, string prefix)",
        'AutomationProperties.SetName(StatusText, UxText.Format("UxCode_TaskCenter_TaskStatusAutomationFormat", status))',
        'AutomationProperties.SetName(StepsText, UxText.Format("UxCode_TaskCenter_TaskStepsAutomationFormat", string.Join(" | ", lines.Take(2))))',
    ):
        assert needle in page, f"TaskCenterPage 未接 typed parser/VM 或丢了旧行为锚点：{needle}"
    assert page.count("var res = TaskCenterViewParser.Operation(r);") == 4, "4 个写 op 成功路径应各解析 operation 一次"
    assert page.count("TaskCenterViewParser.Operation(r)?.Task") == 3, "run/cancel/retry 失败路径应取 operation.task"
    assert page.count("TaskCenterViewParser.Task(r)") == 1, "show 成功路径应解析 task"
    assert page.count("TaskCenterViewParser.Listing(r)") == 1
    assert page.count("TaskCenterViewParser.Logs(r)") == 1
    assert page.count("TaskCenterViewParser.Verify(r)") == 1
    assert page.count("_vm.AcceptTask(") == 1 and page.count("_vm.AcceptList(") == 1
    assert page.count("_vm.AcceptLogs(") == 1 and page.count("_vm.AcceptVerify(") == 1
    unavailable = 'if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }'
    assert page.count(unavailable) == 8, "8 个操作入口都应保留 TaskCenterService 未就绪分支"
    for service_call in (
        'var r = svc.Submit(SelectedKind(), TitleBox.Text ?? "", InputBox.Text ?? "", ContentBox.Text ?? "", PaceMs(), IdempotencyBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");',
        'var r = svc.List("", FilterStatusBox.Text ?? "", "");',
        'var resume = ResumeCheck.IsChecked == true;',
        'var confirm = ConfirmCheck.IsChecked == true;',
        'var reason = ReasonBox.Text ?? "";',
        'await PageOps.RunAsync(lease,',
        'BackgroundWork.Run(() => svc.Run(id, resume, confirm, reason), ct)',
        'if (TaskIdBox.Text.Trim() == id) RenderRun(result)',
        'var r = svc.Cancel(id, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");',
        'var r = svc.Retry(id, RetryKeyBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");',
        'var r = svc.Show(id);',
        'var r = svc.Logs(id, LogLimit(), LevelBox.Text ?? "");',
        'var r = svc.Verify(id);',
    ):
        assert service_call in page, f"TaskCenterPage 未保留同一 TaskCenterService 调用：{service_call}"
    for gate in (
        'if (!r.Ok) { ShowError(r); return; }',
        'if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, UxText.Get("UxCode_TaskCenter_RunFailed")); return; }',
        'if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, UxText.Get("UxCode_TaskCenter_CancelFailed")); return; }',
        'if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, UxText.Get("UxCode_TaskCenter_RetryRejected")); return; }',
    ):
        assert gate in page, f"TaskCenterPage 失败分支口径丢失：{gate}"


def test_taskcenter_domain_is_ui_free_and_typed_boundary() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "NFStudio.App.Pages" not in text, f"{name} 不应依赖页面"
        assert "System.Text.Json.Nodes" not in text, f"{name} 不应引用 JSON 节点命名空间"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "JsonDocument" not in text, f"{name} 不应使用 JsonDocument"
        assert "TaskCenterService" not in text, f"{name} 不应调用服务"
        assert not re.search(r"\bJson(?:Object|Node|Array|Value)\b", text), f"{name} 仍含旧 JSON 节点类型"
    assert texts["TaskCenterPageViewModel.cs"].count("Microsoft.UI") == 0

    helper = texts["TaskCenterText.cs"]
    for needle in (
        "public static class TaskCenterText", "Root(CoreResponse response)",
        "JsonSerializer.SerializeToElement(result)", "Text(JsonElement? node)",
        "Text(JsonElement parent, string name)", "Truth(JsonElement? node)",
        "Truth(JsonElement parent, string name)",
        'string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase)',
        "Object(JsonElement parent, string name)", "IsNull(JsonElement parent, string name)",
        "ArrayItems(JsonElement parent, string name)", "ArrayCount(JsonElement parent, string name)",
        "item.Clone()", "EnumerateArray()",
        "JsonValueKind.String", "JsonValueKind.True", "JsonValueKind.Null", "JsonValueKind.Array", "JsonValueKind.Object",
    ):
        assert needle in helper, f"TaskCenterText 缺 {needle}"

    views = texts["TaskCenterViews.cs"]
    for name in (
        "TaskCenterProgressView", "TaskCenterStepView", "TaskCenterErrorView", "TaskCenterArtifactView",
        "TaskCenterLogView", "TaskCenterTaskView", "TaskCenterSummaryView", "TaskCenterIssueView",
        "TaskCenterListView", "TaskCenterOperationView", "TaskCenterLogsView", "TaskCenterVerifyArtifactView",
        "TaskCenterVerifyView",
    ):
        assert f"public sealed record {name}" in views, f"TaskCenterViews 缺 typed record {name}"
    for needle in (
        "public TaskCenterProgressView? Progress { get; init; }",
        "public TaskCenterErrorView? Error { get; init; }",
        "public bool RetryOfIsNull { get; init; }",
        'public string RetryOf { get; init; } = "";',
        'public string CancelRequested { get; init; } = "";',
        "public IReadOnlyList<TaskCenterStepView> Steps { get; init; } = Array.Empty<TaskCenterStepView>();",
        "public IReadOnlyList<TaskCenterArtifactView> Artifacts { get; init; } = Array.Empty<TaskCenterArtifactView>();",
        "public IReadOnlyList<TaskCenterLogView> Logs { get; init; } = Array.Empty<TaskCenterLogView>();",
        "public IReadOnlyList<TaskCenterSummaryView> Tasks { get; init; } = Array.Empty<TaskCenterSummaryView>();",
        "public IReadOnlyList<TaskCenterIssueView> Invalid { get; init; } = Array.Empty<TaskCenterIssueView>();",
        "public int InvalidCount { get; init; }",
        "public TaskCenterTaskView? Task { get; init; }",
        "public bool OkValue { get; init; }",
        'public string ReceiptDigest { get; init; } = "";',
        "public IReadOnlyList<TaskCenterVerifyArtifactView> Artifacts { get; init; } = Array.Empty<TaskCenterVerifyArtifactView>();",
        "public IReadOnlyList<TaskCenterIssueView> Issues { get; init; } = Array.Empty<TaskCenterIssueView>();",
        'public string RecomputedTaskDigest { get; init; } = "";',
        'public string ActualDigest { get; init; } = "";',
    ):
        assert needle in views, f"TaskCenterViews 缺 {needle}"

    parser = texts["TaskCenterViewParser.cs"]
    for needle in (
        "public static class TaskCenterViewParser",
        "public static TaskCenterTaskView? Task(CoreResponse response)",
        "public static TaskCenterOperationView? Operation(CoreResponse response)",
        "public static TaskCenterListView? Listing(CoreResponse response)",
        "public static TaskCenterLogsView? Logs(CoreResponse response)",
        "public static TaskCenterVerifyView? Verify(CoreResponse response)",
        "TaskCenterText.Root(response)", "catch (InvalidOperationException)", "catch (NotSupportedException)",
        'RetryOf = TaskCenterText.Text(m, "retry_of")',
        'RetryOfIsNull = TaskCenterText.IsNull(m, "retry_of")',
        'Progress = TaskCenterText.Object(m, "progress") is { } p ? ParseProgress(p) : null',
        'Error = TaskCenterText.Object(m, "error") is { } e ? ParseError(e) : null',
        'Steps = TaskCenterText.ArrayItems(m, "steps").Select(ParseStep).ToList()',
        'Artifacts = TaskCenterText.ArrayItems(m, "artifacts").Select(ParseArtifact).ToList()',
        'Logs = TaskCenterText.ArrayItems(m, "logs").Select(ParseLog).ToList()',
        'InvalidCount = TaskCenterText.ArrayCount(r, "invalid")',
        'Tasks = TaskCenterText.ArrayItems(r, "tasks").Select(ParseSummary).ToList()',
        'Invalid = TaskCenterText.ArrayItems(r, "invalid").Select(ParseIssue).ToList()',
        'Task = TaskCenterText.Object(m, "task") is { } t ? ParseTask(t) : null',
        'Ok = TaskCenterText.Text(r, "ok")',
        'OkValue = TaskCenterText.Truth(r, "ok")',
        'Artifacts = TaskCenterText.ArrayItems(r, "artifacts").Select(ParseVerifyArtifact).ToList()',
        'Issues = TaskCenterText.ArrayItems(r, "issues").Select(ParseIssue).ToList()',
        ".Select(ParseStep).ToList()", ".Select(ParseArtifact).ToList()", ".Select(ParseLog).ToList()",
        ".Select(ParseSummary).ToList()", ".Select(ParseVerifyArtifact).ToList()", ".Select(ParseIssue).ToList()",
    ):
        assert needle in parser, f"TaskCenterViewParser 缺 {needle}"

    vm = texts["TaskCenterPageViewModel.cs"]
    for needle in (
        "public sealed class TaskCenterPageViewModel",
        "public IReadOnlyList<string> TaskIds => _taskIds;",
        "public TaskCenterTaskView? CurrentTask { get; private set; }",
        "public TaskCenterListView? Listing { get; private set; }",
        "public TaskCenterLogsView? CurrentLogs { get; private set; }",
        "public TaskCenterVerifyView? Verification { get; private set; }",
        "public void AcceptTask(TaskCenterTaskView task)",
        "public void AcceptList(TaskCenterListView view)",
        'public string TaskIdAt(int index) => index >= 0 && index < _taskIds.Count ? _taskIds[index] : "";',
        "public void AcceptLogs(TaskCenterLogsView logs)",
        "public void AcceptVerify(TaskCenterVerifyView verify)",
        "public void Clear()",
        "ArgumentNullException.ThrowIfNull(view)",
        "foreach (var task in view.Tasks) _taskIds.Add(task.Id);",
        "_taskIds.Clear();",
    ):
        assert needle in vm, f"TaskCenterPageViewModel 缺 {needle}"
    assert "Json" not in vm, "ViewModel 不应接触 JSON 类型"


def test_taskcenter_page_keeps_handlers_xaml_controls_old_copy_and_a11y() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    copy = _zh_copy(page)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown|ActionInvoked)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnErrorStateAction",
        "OnArtifactSelected", "OnBack", "OnCancel", "OnHelp", "OnList", "OnLogs", "OnOpenArtifact",
        "OnPageKeyDown", "OnRetry", "OnRun", "OnShow", "OnSubmit", "OnTaskSelected", "OnVerify",
    }), f"TaskCenterPage.xaml 事件集合变了：{handlers}"
    page_code = page + "\n" + _read(PAGE.with_name(PAGE.name.replace(".xaml.cs", ".States.cs")))
    for handler in handlers:
        if handler == "OnBack":
            continue
        assert f"private void {handler}(" in page_code or f"private async void {handler}(" in page, f"TaskCenterPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "HelpButton", "RootText", "HelpText", "TitleBox", "KindBox", "InputBox", "ContentBox",
        "PaceBox", "IdempotencyBox", "ReasonBox", "ConfirmCheck", "SubmitButton", "ListButton",
        "FilterStatusBox", "StatusText", "TasksList", "TaskIdBox", "ResumeCheck", "RunButton", "CancelButton",
        "RetryKeyBox", "RetryButton", "ShowButton", "LogsButton", "VerifyButton", "ErrorText", "StepsText",
        "ArtifactsList", "ArtifactPathText", "OpenArtifactButton", "LevelBox", "LimitBox", "LogsSummaryText",
        "LogsList",
    ):
        assert f'x:Name="{control}"' in xaml, f"TaskCenterPage XAML 缺控件 {control}"
    for token in ("AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex=",
                  "V6-58", "TasksList", "ArtifactsList", "LogsList", "OnCancel", "OnRetry", "OnVerify"):
        assert token in xaml or token in page, f"TaskCenterPage 缺 v6_58 契约锚点 {token}"
    assert "AutomationProperties.Name" in page and "AutomationProperties.LiveSetting" in xaml
    for anchor in (
        "V6-58 统一任务中心 Studio 页（静态面）：经 TaskCenterService 调同一核心 op：",
        "task-center-submit / run / cancel / retry / show / list / logs / verify。",
        "数据根：",
        " · show/list/logs/verify 只读零写；submit/run/cancel/retry 写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）",
        " · 所有面同一 <root>/task-center/ 存储，同一 id/task_digest；进度每步落盘；取消立即生效；失败给 error+fix；retry 新 attempt 保留旧记录；产物 root 相对 path+sha256",
        "TaskCenterService 未就绪",
        "[NF-TC-001] 缺少任务 id · 修复：先“刷新统一列表”并选中一个任务，或提交后自动回填 tc_<16hex>",
        "帮助已切换；只读无需确认；写操作需 confirm 与 reason；取消立即生效且已完成拒绝；失败可重试保留历史；产物可跳转；WinUI 构建/UI smoke/读屏器未跑",
        "错误与修复提示：", "结果为空", "任务状态：", "任务步骤与错误：",
        " · attempt=", " · retry_of=", " · progress=", " · digest=",
        "title: ", "created=", " · updated=", " · cancel_requested=",
        "step ", " · started=", " · finished=",
        "error.code=", " · message=", " · fix=", " · step=",
        " · sha256=", " · bytes=", " · step=",
        "内嵌日志条数=", "（更多用 logs 切片读取）",
        "已提交（", "，already=", "）",
        "统一任务列表：legal_total=", " · list_digest=",
        " · 坏/被改任务列 invalid 不静默跳过（tamper fail-closed）", "统一任务列表刷新：",
        " · receipt=", "运行结束（", "，changed=", "，cancelled=", "，refused=", "运行失败",
        "取消结果（cancelled=", "取消失败",
        "重试结果（attempt=", "；父失败记录保留）", "重试被拒绝",
        "任务详情（已复核 task_digest）",
        "task_id=", " · level=", "(all)", " · total=", " · count=", " · truncated=", " · log_digest=",
        "日志切片：",
        "ok=", " · task_digest=", " · recomputed=", " · events_checked=", " · events_ok=", " · verify_digest=",
        "artifact ", " · exists=", " · ok=", " · digest=", " · actual=",
        "ISSUE ", " @ ", " · fix：", "复核结果：", "通过（摘要/产物/事件链一致）", "未通过（失败/被改，看下方 issues）",
        "[NF-TC-001] 未选中产物 · 修复：先运行或在 show 详情后从产物列表选中一项",
        "[NF-TC-032] 产物文件不存在（",
        "）· 修复：不要移动/删除 task-center/artifacts/**；用 verify 复核，必要时 retry 生成新 attempt",
        "已请求打开产物：", "（root=", "打开产物失败：", " · 路径=",
        "选中产物完整路径：", " (", "%) ",
        "未跑",
    ):
        assert anchor in page or anchor in copy, f"TaskCenterPage 缺旧文案/行为锚点 {anchor}"
    for method in ("OnPageKeyDown", "OnHelp", "ShowError", "ClearErrors", "SelectedKind", "PaceMs", "LogLimit",
                   "TaskIdOrEmpty", "RenderTask", "OnSubmit", "OnList", "OnTaskSelected", "OnRun", "OnCancel",
                   "OnRetry", "OnShow", "OnLogs", "OnVerify", "OnArtifactSelected", "OnOpenArtifact"):
        assert method in page, f"TaskCenterPage 缺旧方法锚点 {method}"
    for anchor in (
        "VirtualKey.Escape", "Frame.CanGoBack", "ErrorText.Text", "StatusText.Text", "StepsText.Text",
        "LogsSummaryText.Text", "ArtifactPathText.Text", "ArtifactsList.Items", "LogsList.Items", "TasksList.Items",
        "KindBox.SelectedItem is ComboBoxItem", "ResumeCheck.IsChecked == true", "ConfirmCheck.IsChecked == true",
        'RetryKeyBox.Text ?? ""', 'LevelBox.Text ?? ""', 'FilterStatusBox.Text ?? ""',
        "Path.Combine(root, rel.Replace('/', System.IO.Path.DirectorySeparatorChar))",
        "Launcher.LaunchUriAsync(uri)", 'App.ReportUiException(uiEx, "OnOpenArtifact")',
    ):
        assert anchor in page, f"TaskCenterPage 缺旧行为锚点 {anchor}"


def test_taskcenter_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.TaskCenterViewTests.Run(Check);" in program, "Program.cs 未接 TaskCenterViewTests"
    tests = _read(TESTS / "TaskCenterViewTests.cs")
    for needle in (
        "TaskCenterViewTests", "LegacyS", "LegacyTruth",
        "TaskCenterText.Text", "TaskCenterText.Truth", "TaskCenterText.Object", "TaskCenterText.IsNull",
        "TaskCenterText.ArrayItems", "TaskCenterText.ArrayCount", "TaskCenterText.Root",
        "TaskCenterViewParser.Task", "TaskCenterViewParser.Operation", "TaskCenterViewParser.Listing",
        "TaskCenterViewParser.Logs", "TaskCenterViewParser.Verify",
        "TaskCenterPageViewModel", "AcceptTask", "AcceptList", "AcceptTask(null!)", "AcceptList(null!)",
        "AcceptLogs", "AcceptVerify", "TaskIdAt", "Clear()",
        "taskcenter text matches legacy S", "taskcenter text json null empty",
        "taskcenter truth matches legacy", "taskcenter object helper",
        "taskcenter is null json null true", "taskcenter is null empty string false",
        "taskcenter array count raw", "taskcenter array items keeps all elements",
        "taskcenter array items scalar reads empty", "taskcenter array items non-array empty",
        "taskcenter root object element", "taskcenter root array null", "taskcenter root error envelope null",
        "taskcenter task parsed", "taskcenter task progress parsed", "taskcenter task step fields",
        "taskcenter task error parsed", "taskcenter task artifact bytes step text", "taskcenter task log step text",
        "taskcenter task missing retry_of null", "taskcenter task empty retry_of not null",
        "taskcenter task number retry_of text", "taskcenter task non-object progress null",
        "taskcenter task steps keep non-object entries", "taskcenter task non-array lists empty",
        "taskcenter operation parsed", "taskcenter operation ok text and truth",
        "taskcenter operation string truth true", "taskcenter operation number ok text not truth",
        "taskcenter operation non-object task null", "taskcenter operation defaults empty",
        "taskcenter list parsed", "taskcenter list invalid count raw", "taskcenter list invalid keeps all entries",
        "taskcenter list entry id kind title", "taskcenter list entry via status", "taskcenter list entry progress", "taskcenter list entry retry_of text",
        "taskcenter list tasks keep non-object entries", "taskcenter list non-array zero",
        "taskcenter logs parsed", "taskcenter logs entry fields", "taskcenter logs null level non-array empty",
        "taskcenter verify parsed", "taskcenter verify ok text truth", "taskcenter verify artifacts count",
        "taskcenter verify issue message fix", "taskcenter verify string truth case insensitive",
        "taskcenter verify number ok text not truth", "taskcenter verify lists keep non-object entries",
        "taskcenter vm starts empty", "taskcenter vm accepts list", "taskcenter vm accept list resets ids",
        "taskcenter vm accepts task", "taskcenter vm rejects null task", "taskcenter vm accepts logs",
        "taskcenter vm accepts verify", "taskcenter vm clear resets state",
        "taskcenter parser error envelope null", "taskcenter parser null result null",
        "taskcenter task non-object result null",
    ):
        assert needle in tests, f"TaskCenterViewTests 未覆盖 {needle}"


def test_taskcenter_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_ZH).getroot().findall("data")}
    en = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(RESW_EN).getroot().findall("data")}
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 30, f"TaskCenterPage UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"TaskCenter 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"TaskCenter 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not re.search(r"[\u4e00-\u9fff]", en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Get("UxCode_TaskCenter_ServiceNotReady")' in page
    assert 'UxText.Format("UxCode_TaskCenter_TaskStatusFormat"' in page
