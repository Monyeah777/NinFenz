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
        RootText.Text = UxText.Format("UxCode_ReadingSet_RootTextFormat",
            _svc.ReadingSet?.Root ?? UxText.Get("UxCode_ReadingSet_NotReadyParen"));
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
        var text = UxText.Format("UxCode_ReadingSet_FailureReasonFormat", msg);
        FailureReasonText.Text = text;
        AutomationProperties.SetName(FailureReasonText, text);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, UxText.Get("UxCode_ReadingSet_HelpText"));
    }

    // ---------------------------------------------------------------- build

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }
        var r = _svc.ReadingSet.Build(TaskIdBox.Text ?? "", NeedsBox.Text ?? "", IndexPathBox.Text ?? "");
        if (!r.Ok) { BuildSummaryText.Text = UxText.Format("UxCode_ReadingSet_BuildFailedFormat", Err(r)); ShowError(r); return; }
        var c = ReadingSetViewParser.Set(r) ?? new ReadingSetView();
        _vm.AcceptSet(c);
        var id = c.Id;
        SetIdInputBox.Text = id;
        SetIdBox.Text = id;
        var te = c.TokenEstimate;
        BuildSummaryText.Text = UxText.Format("UxCode_ReadingSet_BuiltSummaryFormat",
            id, c.TaskId, c.ReadingSetDigest, te?.Required ?? "", te?.Optional ?? "", te?.Total ?? "",
            c.RouteIndex?.Id ?? "", c.MatchedRoutes, c.Items.Count, c.Optional.Count, c.Skipped.Count);
        ReadSetItems.Items.Clear();
        foreach (var node in c.Items) AddItemLine("REQUIRED", node);
        foreach (var node in c.Optional) AddItemLine("optional", node);
        foreach (var node in c.Skipped)
            ReadSetItems.Items.Add("skipped " + node.Field + " id=" + node.Id + " kind=" + node.Kind + " path=" + node.Path + " reason=" + node.Reason);
        ClearErrors();
        AutomationProperties.SetName(ReadSetItems, UxText.Format("UxCode_ReadingSet_ItemsListNameFormat", ReadSetItems.Items.Count));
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
        if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }
        var r = _svc.ReadingSet.Show(SetIdInputBox.Text ?? "");
        if (!r.Ok) { VerifyText.Text = UxText.Format("UxCode_ReadingSet_SetUnavailableFormat", Err(r)); ShowError(r); return; }
        var c = ReadingSetViewParser.Set(r) ?? new ReadingSetView();
        _vm.AcceptSet(c);
        VerifyText.Text = UxText.Format("UxCode_ReadingSet_ShowSummaryFormat",
            c.Id, c.ReadingSetDigest, c.TaskId, c.TaskDigest, c.MatchedRoutes, c.TokenEstimate?.Total ?? "");
        ReadSetItems.Items.Clear();
        foreach (var node in c.Items) AddItemLine("REQUIRED", node);
        foreach (var node in c.Optional) AddItemLine("optional", node);
        ClearErrors();
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }
        var r = _svc.ReadingSet.Verify(SetIdInputBox.Text ?? "");
        if (!r.Ok) { VerifyText.Text = UxText.Format("UxCode_ReadingSet_VerifyFailedFormat", Err(r)); ShowError(r); return; }
        var c = ReadingSetViewParser.Verify(r) ?? new ReadingSetVerifyView();
        _vm.AcceptVerify(c);
        VerifyText.Text = UxText.Format("UxCode_ReadingSet_VerifySummaryFormat",
            c.Ok, c.ReadingSetId, c.ReadingSetDigest, c.RecomputedDigest, c.VerifyDigest);
        SetList.Items.Clear();
        foreach (var node in c.Issues)
            SetList.Items.Add("[ISSUE] " + node.Code + " @ " + node.Path + ": " + node.Message + " · fix: " + node.Fix);
        ClearErrors();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }
        var r = _svc.ReadingSet.List();
        if (!r.Ok) { VerifyText.Text = UxText.Format("UxCode_ReadingSet_ListFailedFormat", Err(r)); ShowError(r); return; }
        var c = ReadingSetViewParser.Listing(r) ?? new ReadingSetListView();
        _vm.AcceptList(c);
        SetList.Items.Clear();
        foreach (var s in c.Sets)
            SetList.Items.Add(s.Id + " · task=" + s.TaskId + " · digest=" + s.ReadingSetDigest +
                " · items=" + s.ItemCount + " · optional=" + s.OptionalCount + " · tokens=" + s.TotalTokens + " · path=" + s.Path);
        foreach (var i in c.Invalid)
            SetList.Items.Add("[INVALID] " + i.Path + " id=" + i.Id + " " + i.Code + ": " + i.Message + " · fix: " + i.Fix);
        VerifyText.Text = UxText.Format("UxCode_ReadingSet_ListStatusFormat", c.Count, c.InvalidCount, c.ListDigest);
        ClearErrors();
        AutomationProperties.SetName(SetList, UxText.Format("UxCode_ReadingSet_ListNameFormat", SetList.Items.Count));
    }

    // ---------------------------------------------------------------- gate

    private void OnGate(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }
        var task = (TaskIdBox.Text ?? "").Trim();
        var set = (SetIdInputBox.Text ?? "").Trim();
        var r = _svc.ReadingSet.Gate(task, set);
        if (!r.Ok) { GateStatusText.Text = UxText.Format("UxCode_ReadingSet_GateFailedFormat", Err(r)); ShowError(r); return; }
        var c = ReadingSetViewParser.Gate(r) ?? new ReadingSetGateView();
        _vm.AcceptGate(c);
        var allowed = c.AllowedValue;
        GateStatusText.Text = UxText.Format("UxCode_ReadingSet_GateSummaryFormat",
            c.Allowed, c.Status, c.Reason, c.Source, c.ReadingSetId, c.ReadingSetDigest,
            c.Counts?.Required ?? "", c.Counts?.RequiredOk ?? "", c.Counts?.RequiredBad ?? "",
            c.Counts?.Optional ?? "", c.Counts?.OptionalOk ?? "", c.Counts?.OptionalBad ?? "",
            c.GateDigest) + (allowed ? UxText.Get("UxCode_ReadingSet_GateAllowedSuffix") : UxText.Get("UxCode_ReadingSet_GateBlockedSuffix"));
        MissingText.Text = "";
        var lines = new System.Collections.Generic.List<string>();
        foreach (var m in c.Missing)
            lines.Add("[MISSING] id=" + m.Id + " path=" + m.Path + " reason=" + m.Reason + ": " + m.Message + " · fix: " + m.Fix);
        foreach (var i in c.Issues)
            lines.Add("[ISSUE] " + i.Code + " @ " + i.Path + ": " + i.Message + " · fix: " + i.Fix);
        if (lines.Count == 0) lines.Add(UxText.Get("UxCode_ReadingSet_GateNoMissing"));
        MissingText.Text = string.Join("\n", lines);
        AutomationProperties.SetName(MissingText, UxText.Format("UxCode_ReadingSet_GateMissingNameFormat", MissingText.Text));
        if (allowed) ClearErrors(); else ShowError(r);
    }

    // ---------------------------------------------------------------- cites

    private void OnCites(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }
        var raw = (CitesBox.Text ?? "").Trim();
        var isArr = raw.StartsWith("[");
        var r = _svc.ReadingSet.Cites(SetIdInputBox.Text ?? "", isArr ? "" : raw, isArr ? raw : "");
        if (!r.Ok) { CitesResultText.Text = UxText.Format("UxCode_ReadingSet_CitesFailedFormat", Err(r)); ShowError(r); return; }
        var c = ReadingSetViewParser.Cites(r) ?? new ReadingSetCitesView();
        _vm.AcceptCites(c);
        CitesResultText.Text = UxText.Format("UxCode_ReadingSet_CitesSummaryFormat",
            c.Ok, c.Cited, c.Unused, c.Counts, c.CitesDigest);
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
        if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }
        var r = _svc.ReadingSet.Save(SavePathBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { BuildSummaryText.Text = UxText.Format("UxCode_ReadingSet_SaveFailedFormat", Err(r)); ShowError(r); return; }
        var c = ReadingSetViewParser.Operation(r) ?? new ReadingSetOperationView();
        _vm.AcceptOperation(c);
        BuildSummaryText.Text = UxText.Format("UxCode_ReadingSet_SaveSuccessFormat",
            c.ReadingSetId, c.Path, c.Already, c.Changed, c.ReadingSetDigest, c.ReceiptDigest);
        SetIdInputBox.Text = c.ReadingSetId;
        ClearErrors();
        AutomationProperties.SetName(BuildSummaryText, UxText.Format("UxCode_ReadingSet_SaveResultNameFormat", BuildSummaryText.Text));
    }

    private void OnAttach(object sender, RoutedEventArgs e)
    {
        if (_svc.ReadingSet is null) { ErrorText.Text = UxText.Get("UxCode_ReadingSet_ServiceNotReady"); return; }
        var r = _svc.ReadingSet.Attach(TaskIdBox.Text ?? "", SetIdInputBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { GateStatusText.Text = UxText.Format("UxCode_ReadingSet_AttachFailedFormat", Err(r)); ShowError(r); return; }
        var c = ReadingSetViewParser.Operation(r) ?? new ReadingSetOperationView();
        _vm.AcceptOperation(c);
        GateStatusText.Text = UxText.Format("UxCode_ReadingSet_AttachSuccessFormat",
            c.ReadingSetId, c.TaskId, c.AttachmentPath, c.AttachmentDigest, c.Already, c.Changed,
            c.PreviousReadingSetId, c.ReceiptDigest);
        ClearErrors();
        AutomationProperties.SetName(GateStatusText, UxText.Format("UxCode_ReadingSet_AttachResultNameFormat", GateStatusText.Text));
    }
}
