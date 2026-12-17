using System;
using System.Linq;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-54 最小读集路由 Studio 页（静态面）：经 ReadingSetService 调同一核心 op：
/// reading-set-build / reading-set-show / reading-set-verify / reading-set-list /
/// reading-set-gate / reading-set-cites / reading-set-save / reading-set-attach。
/// 页面展示：最小读集项与逐项 why、token_estimate、digest；复核 issues；gate allowed/blocked + missing/fix；
/// 引用校验 cited/unused/issues；保存/挂接（confirm+reason+edit grant+consent）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class ReadingSetPage : Page
{
    public ReadingSetPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; }
        catch { return n.ToJsonString(); }
    }

    private static string Arr(JsonNode? n)
    {
        if (n is null) return "[]";
        try { return n.ToJsonString(); }
        catch { return "[]"; }
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.ReadingSet?.Root ?? "(未就绪)") +
            " · build/show/verify/list/gate/cites 只读零写；save/attach 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · gate 缺挂接读集 / 缺文件 / digest stale → allowed=false blocked + missing/fix（不放行，CLI exit 1）；cites 只可引用读集 items/optional item id";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnTaskKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnBuild(sender, e); e.Handled = true; }
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        FailureReasonText.Text = "失败原因与修复：" + msg;
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：" + msg);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换；最小读集不是全仓；why 逐项；缺读集或 stale 不放行；cites 只引用读集项；WinUI 构建/UI smoke/读屏器未跑");
    }

    // ---------------------------------------------------------------- build

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (AppServices.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.ReadingSet.Build(TaskIdBox.Text ?? "", NeedsBox.Text ?? "", IndexPathBox.Text ?? "");
        if (!r.Ok) { BuildSummaryText.Text = "生成读集失败（零写）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var id = S(c?["id"]);
        SetIdInputBox.Text = id;
        SetIdBox.Text = id;
        var te = c?["token_estimate"] as JsonObject;
        BuildSummaryText.Text = "已生成最小读集（只读，不落盘）：id=" + id +
            " · task_id=" + S(c?["task_id"]) + " · reading_set_digest=" + S(c?["reading_set_digest"]) +
            " · required_tokens=" + S(te?["required"]) + " · optional_tokens=" + S(te?["optional"]) + " · total=" + S(te?["total"]) +
            " · route_index=" + S(c?["route_index"]?["id"]) + " · matched_routes=" + Arr(c?["matched_routes"]) +
            " · items=" + (c?["items"]?.AsArray().Count ?? 0) + " · optional=" + (c?["optional"]?.AsArray().Count ?? 0) +
            " · skipped=" + (c?["skipped"]?.AsArray().Count ?? 0);
        ReadSetItems.Items.Clear();
        foreach (var node in (c?["items"]?.AsArray() ?? new JsonArray())) AddItemLine("REQUIRED", node);
        foreach (var node in (c?["optional"]?.AsArray() ?? new JsonArray())) AddItemLine("optional", node);
        foreach (var node in (c?["skipped"]?.AsArray() ?? new JsonArray()))
            ReadSetItems.Items.Add("skipped " + S(node?["field"]) + " id=" + S(node?["id"]) + " kind=" + S(node?["kind"]) + " path=" + S(node?["path"]) + " reason=" + S(node?["reason"]));
        ClearErrors();
        AutomationProperties.SetName(ReadSetItems, "最小读集项列表（" + ReadSetItems.Items.Count + " 项）：每项含 required/optional、id、path、digest、why、tokens；空列表表示读集未生成");
    }

    private void AddItemLine(string label, JsonNode? node)
    {
        ReadSetItems.Items.Add("[" + label + "] " + S(node?["id"]) + " · " + S(node?["kind"]) + " · " + S(node?["path"]) +
            " · tokens=" + S(node?["tokens"]) + " · digest=" + S(node?["digest"]) + " · role=" + S(node?["role"]) + " · source=" + S(node?["source"]) +
            " · why=" + S(node?["why"]));
    }

    // ---------------------------------------------------------------- show / verify / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.ReadingSet.Show(SetIdInputBox.Text ?? "");
        if (!r.Ok) { VerifyText.Text = "读集不可用（被改/缺/改名）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        VerifyText.Text = "读集 " + S(c?["id"]) + " · reading_set_digest=" + S(c?["reading_set_digest"]) + " · task_id=" + S(c?["task_id"]) +
            " · task_digest=" + S(c?["task_digest"]) + " · matched_routes=" + Arr(c?["matched_routes"]) +
            " · tokens=" + S(c?["token_estimate"]?["total"]);
        ReadSetItems.Items.Clear();
        foreach (var node in (c?["items"]?.AsArray() ?? new JsonArray())) AddItemLine("REQUIRED", node);
        foreach (var node in (c?["optional"]?.AsArray() ?? new JsonArray())) AddItemLine("optional", node);
        ClearErrors();
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.ReadingSet.Verify(SetIdInputBox.Text ?? "");
        if (!r.Ok) { VerifyText.Text = "复核失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        VerifyText.Text = "读集复核 ok=" + S(c?["ok"]) + " · id=" + S(c?["reading_set_id"]) + " · reading_set_digest=" + S(c?["reading_set_digest"]) +
            " · recomputed_digest=" + S(c?["recomputed_digest"]) + " · verify_digest=" + S(c?["verify_digest"]);
        SetList.Items.Clear();
        foreach (var node in (c?["issues"]?.AsArray() ?? new JsonArray()))
            SetList.Items.Add("[ISSUE] " + S(node?["code"]) + " @ " + S(node?["path"]) + ": " + S(node?["message"]) + " · fix: " + S(node?["fix"]));
        ClearErrors();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.ReadingSet.List();
        if (!r.Ok) { VerifyText.Text = "列表失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        SetList.Items.Clear();
        foreach (var s in (c?["sets"]?.AsArray() ?? new JsonArray()))
            SetList.Items.Add(S(s?["id"]) + " · task=" + S(s?["task_id"]) + " · digest=" + S(s?["reading_set_digest"]) +
                " · items=" + S(s?["item_count"]) + " · optional=" + S(s?["optional_count"]) + " · tokens=" + S(s?["total_tokens"]) + " · path=" + S(s?["path"]));
        foreach (var i in (c?["invalid"]?.AsArray() ?? new JsonArray()))
            SetList.Items.Add("[INVALID] " + S(i?["path"]) + " id=" + S(i?["id"]) + " " + S(i?["code"]) + ": " + S(i?["message"]) + " · fix: " + S(i?["fix"]));
        VerifyText.Text = "已存读集 " + S(c?["count"]) + " 份 · invalid=" + (c?["invalid"]?.AsArray().Count ?? 0) + " · list_digest=" + S(c?["list_digest"]);
        ClearErrors();
        AutomationProperties.SetName(SetList, "已存读集列表（" + SetList.Items.Count + " 行）：含摘要、items/optional 数、tokens 与 invalid 修复");
    }

    // ---------------------------------------------------------------- gate

    private void OnGate(object sender, RoutedEventArgs e)
    {
        if (AppServices.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var task = (TaskIdBox.Text ?? "").Trim();
        var set = (SetIdInputBox.Text ?? "").Trim();
        var r = AppServices.ReadingSet.Gate(task, set);
        if (!r.Ok) { GateStatusText.Text = "门禁执行失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var allowed = S(c?["allowed"]) == "True" || S(c?["allowed"]) == "true";
        GateStatusText.Text = "门禁 allowed=" + S(c?["allowed"]) + " · status=" + S(c?["status"]) + " · reason=" + S(c?["reason"]) +
            " · source=" + S(c?["source"]) + " · reading_set_id=" + S(c?["reading_set_id"]) + " · reading_set_digest=" + S(c?["reading_set_digest"]) +
            " · required=" + S(c?["counts"]?["required"]) + " ok=" + S(c?["counts"]?["required_ok"]) + " bad=" + S(c?["counts"]?["required_bad"]) +
            " · optional=" + S(c?["counts"]?["optional"]) + " ok=" + S(c?["counts"]?["optional_ok"]) + " bad=" + S(c?["counts"]?["optional_bad"]) +
            " · gate_digest=" + S(c?["gate_digest"]) + (allowed ? " · 放行" : " · 不放行（blocked）");
        MissingText.Text = "";
        var lines = new System.Collections.Generic.List<string>();
        foreach (var m in (c?["missing"]?.AsArray() ?? new JsonArray()))
            lines.Add("[MISSING] id=" + S(m?["id"]) + " path=" + S(m?["path"]) + " reason=" + S(m?["reason"]) + ": " + S(m?["message"]) + " · fix: " + S(m?["fix"]));
        foreach (var i in (c?["issues"]?.AsArray() ?? new JsonArray()))
            lines.Add("[ISSUE] " + S(i?["code"]) + " @ " + S(i?["path"]) + ": " + S(i?["message"]) + " · fix: " + S(i?["fix"]));
        if (lines.Count == 0) lines.Add("无 missing · required 项全部存在/可读/digest 匹配/路径安全");
        MissingText.Text = string.Join("\n", lines);
        AutomationProperties.SetName(MissingText, "门禁缺失与修复：" + MissingText.Text);
        if (allowed) ClearErrors(); else ShowError(r);
    }

    // ---------------------------------------------------------------- cites

    private void OnCites(object sender, RoutedEventArgs e)
    {
        if (AppServices.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var raw = (CitesBox.Text ?? "").Trim();
        var isArr = raw.StartsWith("[");
        var r = AppServices.ReadingSet.Cites(SetIdInputBox.Text ?? "", isArr ? "" : raw, isArr ? raw : "");
        if (!r.Ok) { CitesResultText.Text = "引用校验失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        CitesResultText.Text = "引用校验 ok=" + S(c?["ok"]) + " · cited=" + Arr(c?["cited"]) + " · unused=" + Arr(c?["unused"]) +
            " · counts=" + Arr(c?["counts"]) + " · cites_digest=" + S(c?["cites_digest"]);
        SetList.Items.Clear();
        foreach (var ci in (c?["citations"]?.AsArray() ?? new JsonArray()))
            SetList.Items.Add("citation " + S(ci?["item_id"]) + ": " + S(ci?["status"]) + " path=" + S(ci?["path"]) + " kind=" + S(ci?["kind"]) + " required=" + S(ci?["required"]));
        foreach (var i in (c?["issues"]?.AsArray() ?? new JsonArray()))
            SetList.Items.Add("[ISSUE] " + S(i?["code"]) + " @ " + S(i?["path"]) + ": " + S(i?["message"]) + " · fix: " + S(i?["fix"]));
        if (S(c?["ok"]) == "True" || S(c?["ok"]) == "true") ClearErrors(); else ShowError(r);
    }

    // ---------------------------------------------------------------- save / attach

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (AppServices.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.ReadingSet.Save(SavePathBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { BuildSummaryText.Text = "保存失败（零写或拒绝覆盖）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        BuildSummaryText.Text = "已保存读集 " + S(c?["reading_set_id"]) + " → " + S(c?["path"]) + " · already=" + S(c?["already"]) + " · changed=" + S(c?["changed"]) +
            " · reading_set_digest=" + S(c?["reading_set_digest"]) + " · receipt_digest=" + S(c?["receipt_digest"]);
        SetIdInputBox.Text = S(c?["reading_set_id"]);
        ClearErrors();
        AutomationProperties.SetName(BuildSummaryText, "读集保存结果：" + BuildSummaryText.Text);
    }

    private void OnAttach(object sender, RoutedEventArgs e)
    {
        if (AppServices.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.ReadingSet.Attach(TaskIdBox.Text ?? "", SetIdInputBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { GateStatusText.Text = "挂接失败（零写）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        GateStatusText.Text = "已挂接读集 " + S(c?["reading_set_id"]) + " → 任务 " + S(c?["task_id"]) + " · attachment_path=" + S(c?["attachment_path"]) +
            " · attachment_digest=" + S(c?["attachment_digest"]) + " · already=" + S(c?["already"]) + " · changed=" + S(c?["changed"]) +
            " · previous_reading_set_id=" + S(c?["previous_reading_set_id"]) + " · receipt_digest=" + S(c?["receipt_digest"]) + " · 下一步点 gate 判定";
        ClearErrors();
        AutomationProperties.SetName(GateStatusText, "读集挂接结果：" + GateStatusText.Text);
    }
}
