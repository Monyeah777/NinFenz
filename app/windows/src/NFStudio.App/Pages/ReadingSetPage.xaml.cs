using System;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.ReadingSet;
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
/// A-02：JSON 读取全部经 Domain/ReadingSet 的 typed view / parser / ViewModel。
/// </summary>
public sealed partial class ReadingSetPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly ReadingSetPageViewModel _vm = new();
    public ReadingSetPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.ReadingSet?.Root ?? "(未就绪)") +
            " · build/show/verify/list/gate/cites 只读零写；save/attach 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · gate 缺挂接读集 / 缺文件 / digest stale → allowed=false blocked + missing/fix（不放行，CLI exit 1）；cites 只可引用读集 items/optional item id";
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
        if (_svc.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.ReadingSet.Build(TaskIdBox.Text ?? "", NeedsBox.Text ?? "", IndexPathBox.Text ?? "");
        if (!r.Ok) { BuildSummaryText.Text = "生成读集失败（零写）：" + Err(r); ShowError(r); return; }
        var c = ReadingSetViewParser.Set(r) ?? new ReadingSetView();
        _vm.AcceptSet(c);
        var id = c.Id;
        SetIdInputBox.Text = id;
        SetIdBox.Text = id;
        var te = c.TokenEstimate;
        BuildSummaryText.Text = "已生成最小读集（只读，不落盘）：id=" + id +
            " · task_id=" + c.TaskId + " · reading_set_digest=" + c.ReadingSetDigest +
            " · required_tokens=" + (te?.Required ?? "") + " · optional_tokens=" + (te?.Optional ?? "") + " · total=" + (te?.Total ?? "") +
            " · route_index=" + (c.RouteIndex?.Id ?? "") + " · matched_routes=" + c.MatchedRoutes +
            " · items=" + c.Items.Count + " · optional=" + c.Optional.Count +
            " · skipped=" + c.Skipped.Count;
        ReadSetItems.Items.Clear();
        foreach (var node in c.Items) AddItemLine("REQUIRED", node);
        foreach (var node in c.Optional) AddItemLine("optional", node);
        foreach (var node in c.Skipped)
            ReadSetItems.Items.Add("skipped " + node.Field + " id=" + node.Id + " kind=" + node.Kind + " path=" + node.Path + " reason=" + node.Reason);
        ClearErrors();
        AutomationProperties.SetName(ReadSetItems, "最小读集项列表（" + ReadSetItems.Items.Count + " 项）：每项含 required/optional、id、path、digest、why、tokens；空列表表示读集未生成");
    }

    private void AddItemLine(string label, ReadingSetItemView node)
    {
        ReadSetItems.Items.Add("[" + label + "] " + node.Id + " · " + node.Kind + " · " + node.Path +
            " · tokens=" + node.Tokens + " · digest=" + node.Digest + " · role=" + node.Role + " · source=" + node.Source +
            " · why=" + node.Why);
    }

    // ---------------------------------------------------------------- show / verify / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.ReadingSet.Show(SetIdInputBox.Text ?? "");
        if (!r.Ok) { VerifyText.Text = "读集不可用（被改/缺/改名）：" + Err(r); ShowError(r); return; }
        var c = ReadingSetViewParser.Set(r) ?? new ReadingSetView();
        _vm.AcceptSet(c);
        VerifyText.Text = "读集 " + c.Id + " · reading_set_digest=" + c.ReadingSetDigest + " · task_id=" + c.TaskId +
            " · task_digest=" + c.TaskDigest + " · matched_routes=" + c.MatchedRoutes +
            " · tokens=" + (c.TokenEstimate?.Total ?? "");
        ReadSetItems.Items.Clear();
        foreach (var node in c.Items) AddItemLine("REQUIRED", node);
        foreach (var node in c.Optional) AddItemLine("optional", node);
        ClearErrors();
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.ReadingSet.Verify(SetIdInputBox.Text ?? "");
        if (!r.Ok) { VerifyText.Text = "复核失败：" + Err(r); ShowError(r); return; }
        var c = ReadingSetViewParser.Verify(r) ?? new ReadingSetVerifyView();
        _vm.AcceptVerify(c);
        VerifyText.Text = "读集复核 ok=" + c.Ok + " · id=" + c.ReadingSetId + " · reading_set_digest=" + c.ReadingSetDigest +
            " · recomputed_digest=" + c.RecomputedDigest + " · verify_digest=" + c.VerifyDigest;
        SetList.Items.Clear();
        foreach (var node in c.Issues)
            SetList.Items.Add("[ISSUE] " + node.Code + " @ " + node.Path + ": " + node.Message + " · fix: " + node.Fix);
        ClearErrors();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.ReadingSet.List();
        if (!r.Ok) { VerifyText.Text = "列表失败：" + Err(r); ShowError(r); return; }
        var c = ReadingSetViewParser.Listing(r) ?? new ReadingSetListView();
        _vm.AcceptList(c);
        SetList.Items.Clear();
        foreach (var s in c.Sets)
            SetList.Items.Add(s.Id + " · task=" + s.TaskId + " · digest=" + s.ReadingSetDigest +
                " · items=" + s.ItemCount + " · optional=" + s.OptionalCount + " · tokens=" + s.TotalTokens + " · path=" + s.Path);
        foreach (var i in c.Invalid)
            SetList.Items.Add("[INVALID] " + i.Path + " id=" + i.Id + " " + i.Code + ": " + i.Message + " · fix: " + i.Fix);
        VerifyText.Text = "已存读集 " + c.Count + " 份 · invalid=" + c.InvalidCount + " · list_digest=" + c.ListDigest;
        ClearErrors();
        AutomationProperties.SetName(SetList, "已存读集列表（" + SetList.Items.Count + " 行）：含摘要、items/optional 数、tokens 与 invalid 修复");
    }

    // ---------------------------------------------------------------- gate

    private void OnGate(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var task = (TaskIdBox.Text ?? "").Trim();
        var set = (SetIdInputBox.Text ?? "").Trim();
        var r = _svc.ReadingSet.Gate(task, set);
        if (!r.Ok) { GateStatusText.Text = "门禁执行失败：" + Err(r); ShowError(r); return; }
        var c = ReadingSetViewParser.Gate(r) ?? new ReadingSetGateView();
        _vm.AcceptGate(c);
        var allowed = c.AllowedValue;
        GateStatusText.Text = "门禁 allowed=" + c.Allowed + " · status=" + c.Status + " · reason=" + c.Reason +
            " · source=" + c.Source + " · reading_set_id=" + c.ReadingSetId + " · reading_set_digest=" + c.ReadingSetDigest +
            " · required=" + (c.Counts?.Required ?? "") + " ok=" + (c.Counts?.RequiredOk ?? "") + " bad=" + (c.Counts?.RequiredBad ?? "") +
            " · optional=" + (c.Counts?.Optional ?? "") + " ok=" + (c.Counts?.OptionalOk ?? "") + " bad=" + (c.Counts?.OptionalBad ?? "") +
            " · gate_digest=" + c.GateDigest + (allowed ? " · 放行" : " · 不放行（blocked）");
        MissingText.Text = "";
        var lines = new System.Collections.Generic.List<string>();
        foreach (var m in c.Missing)
            lines.Add("[MISSING] id=" + m.Id + " path=" + m.Path + " reason=" + m.Reason + ": " + m.Message + " · fix: " + m.Fix);
        foreach (var i in c.Issues)
            lines.Add("[ISSUE] " + i.Code + " @ " + i.Path + ": " + i.Message + " · fix: " + i.Fix);
        if (lines.Count == 0) lines.Add("无 missing · required 项全部存在/可读/digest 匹配/路径安全");
        MissingText.Text = string.Join("\n", lines);
        AutomationProperties.SetName(MissingText, "门禁缺失与修复：" + MissingText.Text);
        if (allowed) ClearErrors(); else ShowError(r);
    }

    // ---------------------------------------------------------------- cites

    private void OnCites(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var raw = (CitesBox.Text ?? "").Trim();
        var isArr = raw.StartsWith("[");
        var r = _svc.ReadingSet.Cites(SetIdInputBox.Text ?? "", isArr ? "" : raw, isArr ? raw : "");
        if (!r.Ok) { CitesResultText.Text = "引用校验失败：" + Err(r); ShowError(r); return; }
        var c = ReadingSetViewParser.Cites(r) ?? new ReadingSetCitesView();
        _vm.AcceptCites(c);
        CitesResultText.Text = "引用校验 ok=" + c.Ok + " · cited=" + c.Cited + " · unused=" + c.Unused +
            " · counts=" + c.Counts + " · cites_digest=" + c.CitesDigest;
        SetList.Items.Clear();
        foreach (var ci in c.Citations)
            SetList.Items.Add("citation " + ci.ItemId + ": " + ci.Status + " path=" + ci.Path + " kind=" + ci.Kind + " required=" + ci.Required);
        foreach (var i in c.Issues)
            SetList.Items.Add("[ISSUE] " + i.Code + " @ " + i.Path + ": " + i.Message + " · fix: " + i.Fix);
        if (c.OkValue) ClearErrors(); else ShowError(r);
    }

    // ---------------------------------------------------------------- save / attach

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.ReadingSet.Save(SavePathBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { BuildSummaryText.Text = "保存失败（零写或拒绝覆盖）：" + Err(r); ShowError(r); return; }
        var c = ReadingSetViewParser.Operation(r) ?? new ReadingSetOperationView();
        _vm.AcceptOperation(c);
        BuildSummaryText.Text = "已保存读集 " + c.ReadingSetId + " → " + c.Path + " · already=" + c.Already + " · changed=" + c.Changed +
            " · reading_set_digest=" + c.ReadingSetDigest + " · receipt_digest=" + c.ReceiptDigest;
        SetIdInputBox.Text = c.ReadingSetId;
        ClearErrors();
        AutomationProperties.SetName(BuildSummaryText, "读集保存结果：" + BuildSummaryText.Text);
    }

    private void OnAttach(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = _svc.ReadingSet.Attach(TaskIdBox.Text ?? "", SetIdInputBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { GateStatusText.Text = "挂接失败（零写）：" + Err(r); ShowError(r); return; }
        var c = ReadingSetViewParser.Operation(r) ?? new ReadingSetOperationView();
        _vm.AcceptOperation(c);
        GateStatusText.Text = "已挂接读集 " + c.ReadingSetId + " → 任务 " + c.TaskId + " · attachment_path=" + c.AttachmentPath +
            " · attachment_digest=" + c.AttachmentDigest + " · already=" + c.Already + " · changed=" + c.Changed +
            " · previous_reading_set_id=" + c.PreviousReadingSetId + " · receipt_digest=" + c.ReceiptDigest + " · 下一步点 gate 判定";
        ClearErrors();
        AutomationProperties.SetName(GateStatusText, "读集挂接结果：" + GateStatusText.Text);
    }
}
