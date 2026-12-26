using System;
using System.Collections.Generic;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.AssemblyView;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>V6-62 装配视图 Studio 页（静态面）：五段链（输入槽→做法→运行→产物→交付）左列，
/// 选中节点详情的 detail/preview/diff 中列（同一 view_digest/node_digest），actions 右列。
/// 经 AssemblyViewService 调同一核心 op：assembly-view-show / select / actions / submit-task / execute。
/// 写动作不绕过既有门：submit-task 真写 V6-58 task-center，execute 经 V6-56 human-gate-apply（blocked 原因显示 why）。
/// rollback 只展示既有 V6-47 action-undo 资格/命令，不发明新 undo 后门。
/// A-02：JSON 读面与状态迁到 Domain/AssemblyView 的 typed view / parser / text / view model；
/// 页面只留 UI、XAML 事件与服务调用。
/// 本机 WinUI 构建/UI smoke/读屏器未跑（§10 如实登记）。</summary>
public sealed partial class AssemblyViewPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly string[] _stageList = new[] { "input", "recipe", "run", "artifact", "delivery" };
    private readonly AssemblyViewPageViewModel _vm = new();

    public AssemblyViewPage() { InitializeComponent(); }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_AssemblyView_RootTextFormat",
            _svc.AssemblyViews?.Root ?? UxText.Get("UxCode_AssemblyView_RootNotReady"));
        if (e.Parameter is string order && order.Length > 0) { OrderIdBox.Text = order; OnShow(this, new RoutedEventArgs()); }
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e) { if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; } }
    private void OnOrderKeyDown(object sender, KeyRoutedEventArgs e) { if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; } }
    private void OnAgainstKeyDown(object sender, KeyRoutedEventArgs e) { if (e.Key == VirtualKey.Enter) { OnDiff(sender, e); e.Handled = true; } }

    private ListBox BoxFor(string stage) => stage switch { "input" => InputList, "recipe" => RecipeList, "run" => RunList, "artifact" => ArtifactList, _ => DeliveryList };

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.AssemblyViews is null) { ErrorText.Text = UxText.Get("UxCode_AssemblyView_CoreServiceNotReady"); return; }
        ErrorText.Text = ""; _vm.SetOrder((OrderIdBox.Text ?? "").Trim());
        var r = _svc.AssemblyViews.Show(_vm.Order);
        if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); return; }
        var view = AssemblyViewViewParser.Show(r);
        if (view is null) { ErrorText.Text = Err(r); return; }
        _vm.AcceptView(view);
        ViewDigestText.Text = "view=" + view.Id + " · order=" + _vm.Order + " · view_digest=" + _vm.ViewDigest + " · summary=" + view.SummaryText;
        _vm.BeginLoading();
        foreach (var stage in _stageList) { var lb = BoxFor(stage); lb.Items.Clear(); lb.SelectedItem = null; }
        foreach (var st in view.Stages)
        {
            var sk = st.Kind; var lb = BoxFor(sk);
            foreach (var node in st.Nodes)
            {
                var id = node.Id; var state = node.State; var digest = node.Digest;
                var item = new ListBoxItem { Content = state + " · " + node.Title + "\n" + id + " · " + (digest.Length > 16 ? digest.Substring(0, 16) : ("-" + digest)).PadRight(2) + " …", Tag = id };
                AutomationProperties.SetName(item, UxText.Format("UxCode_AssemblyView_NodeAutomationNameFormat", id, state, digest));
                lb.Items.Add(item);
            }
        }
        var missing = new List<string>();
        foreach (var m in view.Missing) missing.Add(m.Stage + "/" + m.NodeId + ": " + m.Reason);
        MissingText.Text = missing.Count == 0
            ? UxText.Format("UxCode_AssemblyView_MissingNoneFormat", view.SummaryAvailable, view.SummaryMissing)
            : UxText.Format("UxCode_AssemblyView_MissingListFormat", string.Join("\n", missing), view.SummaryAvailable, view.SummaryMissing);
        _vm.EndLoading();
        var first = view.FirstNode;
        if (first is not null) { SelectNode(first.Id); }
        else { SelectedNodeText.Text = UxText.Get("UxCode_AssemblyView_FiveStageChainEmpty"); DetailBox.Text = ""; PreviewBox.Text = ""; DiffBox.Text = ""; ActionsList.Items.Clear(); }
    }

    private void OnNodeSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_vm.Loading) return;
        if (sender is ListBox lb && lb.SelectedItem is ListBoxItem item && item.Tag is string id) SelectNode(id);
    }

    private void SelectNode(string id)
    {
        if (_svc.AssemblyViews is null) return;
        if (_vm.IsCurrentSelection(id)) return;
        var r = _svc.AssemblyViews.Select(_vm.Order, id, "", _vm.ViewDigest);
        if (!r.Ok || r.Result is null) { _vm.DropSelection(); ErrorText.Text = Err(r); return; }
        var selection = AssemblyViewViewParser.Select(r);
        if (selection is null) { _vm.DropSelection(); ErrorText.Text = Err(r); return; }
        ErrorText.Text = ""; _vm.AcceptSelection(id, selection);
        SelectedNodeText.Text = UxText.Format("UxCode_AssemblyView_SelectionSummaryFormat", selection.NodeId, selection.NodeDigest, selection.ViewDigest, selection.DetailDigest);
        DetailBox.Text = selection.Detail.Text;
        PreviewBox.Text = selection.PreviewContent;
        ShowDiff(selection.Diff);
        ActionsList.Items.Clear();
        foreach (var act in selection.Detail.Actions)
        {
            var text = act.Action + " · available=" + act.Available + " · " + act.Why;
            var li = new ListBoxItem { Content = text, Tag = act };
            AutomationProperties.SetName(li, UxText.Format("UxCode_AssemblyView_ActionAutomationNameFormat", text));
            ActionsList.Items.Add(li);
        }
        UpdateActionHints();
        _ = _svc.AssemblyViews.Actions(_vm.Order, id); // 动作和选中来自同一核心逻辑；这里仅刷新静态面板不执行写
    }

    private void ShowDiff(AssemblyViewDiffView? diff)
    {
        if (diff is null) { DiffBox.Text = ""; return; }
        var lines = new List<string>();
        foreach (var l in diff.Lines) lines.Add(l.Op + " " + l.Text);
        DiffBox.Text = "available=" + diff.Available + " · kind=" + diff.Kind + " · digest=" + diff.Digest + "\n" + (diff.Summary.Length > 0 ? diff.Summary + "\n" : "") + (diff.Reason.Length > 0 ? "reason=" + diff.Reason : "") + "\n" + string.Join("\n", lines);
    }

    private void OnSelect(object sender, RoutedEventArgs e) { if (_vm.SelectedId.Length > 0) SelectNode(_vm.SelectedId); }
    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (_svc.AssemblyViews is null || _vm.SelectedId.Length == 0) { ErrorText.Text = UxText.Get("UxCode_AssemblyView_SelectNodeFirstError"); return; }
        var against = (AgainstBox.Text ?? "").Trim();
        var r = _svc.AssemblyViews.Select(_vm.Order, _vm.SelectedId, against, _vm.ViewDigest);
        if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); return; }
        var selection = AssemblyViewViewParser.Select(r);
        if (selection is null) { ErrorText.Text = Err(r); return; }
        _vm.AcceptSelection(_vm.SelectedId, selection); ErrorText.Text = ""; ShowDiff(selection.Diff);
        SelectedNodeText.Text = UxText.Format("UxCode_AssemblyView_DiffSelectionSummaryFormat", selection.NodeId, selection.NodeDigest, selection.ViewDigest, selection.DiffDigest, against);
    }

    private AssemblyViewActionView? ActionNode(string action) => _vm.Action(action);
    private void UpdateActionHints()
    {
        var exec = ActionNode("execute"); var rb = ActionNode("rollback");
        ExecuteButton.IsEnabled = exec?.AvailableTruth ?? false;
        AutomationProperties.SetName(ExecuteButton, UxText.Format("UxCode_AssemblyView_ExecuteAutomationNameFormat", exec?.Available ?? "", exec?.Why ?? ""));
        RollbackButton.Content = UxText.Format("UxCode_AssemblyView_RollbackEligibilityFormat", (rb?.AvailableTruth ?? false) ? "eligible" : "disabled");
        AutomationProperties.SetName(RollbackButton, UxText.Format("UxCode_AssemblyView_RollbackAutomationNameFormat", rb?.Why ?? ""));
    }

    private void OnRollbackHint(object sender, RoutedEventArgs e)
    {
        var rb = ActionNode("rollback");
        ActionTemplateText.Text = rb is null
            ? UxText.Get("UxCode_AssemblyView_NoRollbackDescription")
            : UxText.Format("UxCode_AssemblyView_RollbackDescriptionFormat", rb.Available, rb.Why, rb.InputTemplate);
    }

    private void OnSubmitTask(object sender, RoutedEventArgs e)
    {
        if (_svc.AssemblyViews is null || _vm.SelectedId.Length == 0) { ErrorText.Text = UxText.Get("UxCode_AssemblyView_SelectNodeFirstError"); return; }
        var r = _svc.AssemblyViews.SubmitTask(_vm.Order, _vm.SelectedId, (TaskKindBox.Text ?? "").Trim(), "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); return; }
        var result = AssemblyViewViewParser.SubmitTask(r);
        if (result is null) { ErrorText.Text = Err(r); return; }
        ErrorText.Text = ""; ActionResultText.Text = "task_id=" + result.TaskId + " · digest=" + result.TaskDigest + " · link=" + result.LinkPath + " · already=" + result.Already;
        var vid = result.TaskId;
        OnShow(this, new RoutedEventArgs()); // 新 view 的节点 links 已含 task 回链
        ActionResultText.Text = "task_id=" + vid + " · link=" + result.LinkPath;
    }

    private void OnExecute(object sender, RoutedEventArgs e)
    {
        if (_svc.AssemblyViews is null || _vm.SelectedId.Length == 0) { ErrorText.Text = UxText.Get("UxCode_AssemblyView_SelectNodeFirstError"); return; }
        var r = _svc.AssemblyViews.Execute(_vm.Order, _vm.SelectedId, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); ActionResultText.Text = UxText.Format("UxCode_AssemblyView_ExecuteRejectedFormat", Err(r)); return; }
        var result = AssemblyViewViewParser.Execute(r);
        if (result is null) { ErrorText.Text = Err(r); ActionResultText.Text = UxText.Format("UxCode_AssemblyView_ExecuteRejectedFormat", Err(r)); return; }
        ErrorText.Text = ""; ActionResultText.Text = "gate_action=" + result.GateAction + " · gate_record=" + result.RecordId + " · already=" + result.Already;
        SelectNode(_vm.SelectedId);
    }
}
