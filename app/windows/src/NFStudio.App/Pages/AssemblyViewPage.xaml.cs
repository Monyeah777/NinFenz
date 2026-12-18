using System;
using System.Collections.Generic;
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

/// <summary>V6-62 装配视图 Studio 页（静态面）：五段链（输入槽→做法→运行→产物→交付）左列，
/// 选中节点详情的 detail/preview/diff 中列（同一 view_digest/node_digest），actions 右列。
/// 经 AssemblyViewService 调同一核心 op：assembly-view-show / select / actions / submit-task / execute。
/// 写动作不绕过既有门：submit-task 真写 V6-58 task-center，execute 经 V6-56 human-gate-apply（blocked 原因显示 why）。
/// rollback 只展示既有 V6-47 action-undo 资格/命令，不发明新 undo 后门。
/// 本机 WinUI 构建/UI smoke/读屏器未跑（§10 如实登记）。</summary>
public sealed partial class AssemblyViewPage : Page
{
    private readonly string[] _stageList = new[] { "input", "recipe", "run", "artifact", "delivery" };
    private string _order = "";
    private string _viewDigest = "";
    private string _selectedId = "";
    private JsonNode? _view;
    private JsonNode? _selection;
    private bool _loadingLists;

    public AssemblyViewPage() { InitializeComponent(); }

    private static string S(JsonNode? n) { if (n is null) return ""; try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); } }
    private static string Err(CoreResponse r) => "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") + (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.AssemblyViews?.Root ?? "(未就绪)") + " · show/select/actions 只读零写 · submit-task/execute 是写 op（fs_write + edit + consent + confirm + 非空 reason）· execute 经 V6-56 human gate · rollback 只指既有 V6-47 undo";
        if (e.Parameter is string order && order.Length > 0) { OrderIdBox.Text = order; OnShow(this, new RoutedEventArgs()); }
    }

    private void OnBack(object sender, RoutedEventArgs e) { if (Frame.CanGoBack) Frame.GoBack(); }
    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e) { if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; } }
    private void OnOrderKeyDown(object sender, KeyRoutedEventArgs e) { if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; } }
    private void OnAgainstKeyDown(object sender, KeyRoutedEventArgs e) { if (e.Key == VirtualKey.Enter) { OnDiff(sender, e); e.Handled = true; } }

    private ListBox BoxFor(string stage) => stage switch { "input" => InputList, "recipe" => RecipeList, "run" => RunList, "artifact" => ArtifactList, _ => DeliveryList };

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.AssemblyViews is null) { ErrorText.Text = "核心服务未就绪"; return; }
        ErrorText.Text = ""; _order = (OrderIdBox.Text ?? "").Trim();
        var r = AppServices.AssemblyViews.Show(_order);
        if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); return; }
        _view = r.Result; _viewDigest = S(_view["view_digest"]); _selection = null; _selectedId = "";
        ViewDigestText.Text = "view=" + _view["id"] + " · order=" + _order + " · view_digest=" + _viewDigest + " · summary=" + S(_view["summary"]);
        _loadingLists = true;
        foreach (var stage in _stageList) { var lb = BoxFor(stage); lb.Items.Clear(); lb.SelectedItem = null; }
        var summary = _view["summary"];
        foreach (var stage in _view["stages"]!.AsArray())
        {
            var sk = S(stage["kind"]); var lb = BoxFor(sk);
            foreach (var n in stage["nodes"]!.AsArray())
            {
                var id = S(n["id"]); var state = S(n["state"]); var digest = S(n["digest"]);
                var item = new ListBoxItem { Content = state + " · " + S(n["title"]) + "\n" + id + " · " + (digest.Length > 16 ? digest.Substring(0, 16) : ("-" + digest)).PadRight(2) + " …", Tag = id };
                AutomationProperties.SetName(item, "节点 " + id + "，状态 " + state + "，digest " + digest + "，回车查看详情预览差异动作");
                lb.Items.Add(item);
            }
        }
        var missing = new List<string>();
        if (_view["missing"] is JsonArray ma) foreach (var m in ma) missing.Add(S(m["stage"]) + "/" + S(m["node_id"]) + ": " + S(m["reason"]));
        MissingText.Text = (missing.Count == 0 ? "无缺段" : "缺段/缺件（not_available，不伪造）：\n" + string.Join("\n", missing)) + "\n产物 " + S(summary?["available"]) + " 可用 / " + S(summary?["missing"]) + " 缺";
        _loadingLists = false;
        var first = _view["stages"]![0]!["nodes"]!.AsArray().FirstOrDefault();
        if (first is not null) { var id = S(first["id"]); SelectNode(id); }
        else { SelectedNodeText.Text = "该生产单五段链为空（缺段原因见左列）"; DetailBox.Text = ""; PreviewBox.Text = ""; DiffBox.Text = ""; ActionsList.Items.Clear(); }
    }

    private void OnNodeSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loadingLists) return;
        if (sender is ListBox lb && lb.SelectedItem is ListBoxItem item && item.Tag is string id) SelectNode(id);
    }

    private void SelectNode(string id)
    {
        if (AppServices.AssemblyViews is null) return;
        if (id == _selectedId && _selection is not null && S(_selection["view_digest"]) == _viewDigest) return;
        var r = AppServices.AssemblyViews.Select(_order, id, "", _viewDigest);
        if (!r.Ok || r.Result is null) { _selection = null; ErrorText.Text = Err(r); return; }
        ErrorText.Text = ""; _selection = r.Result; _selectedId = id;
        var sel = _selection["selection"];
        SelectedNodeText.Text = "选中 " + S(_selection["node_id"]) + " · digest=" + S(_selection["node_digest"]) + " · view_digest=" + S(_selection["view_digest"]) + "（详情/预览/diff 同 digest=" + S(sel?["detail_digest"]) + "）";
        DetailBox.Text = _selection["detail"]?.ToJsonString() ?? "";
        PreviewBox.Text = S(_selection["preview"]?["content"]);
        ShowDiff(_selection["diff"]);
        ActionsList.Items.Clear();
        if (_selection["detail"]?["actions"] is JsonArray acts)
            foreach (var a in acts)
            {
                var text = S(a["action"]) + " · available=" + S(a["available"]) + " · " + S(a["why"]);
                var li = new ListBoxItem { Content = text, Tag = a };
                AutomationProperties.SetName(li, "动作 " + text);
                ActionsList.Items.Add(li);
            }
        UpdateActionHints();
        _ = AppServices.AssemblyViews.Actions(_order, id); // 动作和选中来自同一核心逻辑；这里仅刷新静态面板不执行写
    }

    private void ShowDiff(JsonNode? diff)
    {
        if (diff is null) { DiffBox.Text = ""; return; }
        var lines = new List<string>();
        foreach (var l in diff["lines"]?.AsArray() ?? new JsonArray()) lines.Add(S(l["op"]) + " " + S(l["text"]));
        DiffBox.Text = "available=" + S(diff["available"]) + " · kind=" + S(diff["kind"]) + " · digest=" + S(diff["digest"]) + "\n" + (S(diff["summary"]).Length > 0 ? S(diff["summary"]) + "\n" : "") + (S(diff["reason"]).Length > 0 ? "reason=" + S(diff["reason"]) : "") + "\n" + string.Join("\n", lines);
    }

    private void OnSelect(object sender, RoutedEventArgs e) { if (_selectedId.Length > 0) SelectNode(_selectedId); }
    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (AppServices.AssemblyViews is null || _selectedId.Length == 0) { ErrorText.Text = "先选一个节点"; return; }
        var against = (AgainstBox.Text ?? "").Trim();
        var r = AppServices.AssemblyViews.Select(_order, _selectedId, against, _viewDigest);
        if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); return; }
        _selection = r.Result; ErrorText.Text = ""; ShowDiff(_selection["diff"]);
        var sel = _selection["selection"];
        SelectedNodeText.Text = "选中 " + S(_selection["node_id"]) + " · digest=" + S(_selection["node_digest"]) + " · view_digest=" + S(_selection["view_digest"]) + "（diff digest=" + S(sel?["diff_digest"]) + "；对照 " + against + "）";
    }

    private JsonNode? ActionNode(string action)
    {
        if (_selection?["detail"]?["actions"] is not JsonArray acts) return null;
        return acts.FirstOrDefault(a => S(a?["action"]) == action);
    }
    private void UpdateActionHints()
    {
        var exec = ActionNode("execute"); var rb = ActionNode("rollback");
        ExecuteButton.IsEnabled = S(exec?["available"]) == "true" || S(exec?["available"]) == "True";
        AutomationProperties.SetName(ExecuteButton, "执行节点闸门动作，available=" + S(exec?["available"]) + "，why=" + S(exec?["why"]));
        RollbackButton.Content = "回滚资格：" + (S(rb?["available"]) == "true" || S(rb?["available"]) == "True" ? "eligible" : "disabled");
        AutomationProperties.SetName(RollbackButton, "回滚动作：" + S(rb?["why"]));
    }

    private void OnRollbackHint(object sender, RoutedEventArgs e)
    {
        var rb = ActionNode("rollback");
        ActionTemplateText.Text = rb is null ? "无回滚描述" : "available=" + S(rb["available"]) + " · why=" + S(rb["why"]) + "\n" + rb["input_template"]?.ToJsonString() + "\n（由既有 V6-47 action-undo 重验后执行；此按钮不发写请求）";
    }

    private void OnSubmitTask(object sender, RoutedEventArgs e)
    {
        if (AppServices.AssemblyViews is null || _selectedId.Length == 0) { ErrorText.Text = "先选一个节点"; return; }
        var r = AppServices.AssemblyViews.SubmitTask(_order, _selectedId, (TaskKindBox.Text ?? "").Trim(), "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); return; }
        ErrorText.Text = ""; ActionResultText.Text = "task_id=" + S(r.Result["task_id"]) + " · digest=" + S(r.Result["task_digest"]) + " · link=" + S(r.Result["link_path"]) + " · already=" + S(r.Result["already"]);
        var vid = S(r.Result["task_id"]);
        OnShow(this, new RoutedEventArgs()); // 新 view 的节点 links 已含 task 回链
        ActionResultText.Text = "task_id=" + vid + " · link=" + S(r.Result["link_path"]);
    }

    private void OnExecute(object sender, RoutedEventArgs e)
    {
        if (AppServices.AssemblyViews is null || _selectedId.Length == 0) { ErrorText.Text = "先选一个节点"; return; }
        var r = AppServices.AssemblyViews.Execute(_order, _selectedId, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok || r.Result is null) { ErrorText.Text = Err(r); ActionResultText.Text = "被拒（零写，尊重 V6-56 gate）：" + Err(r); return; }
        ErrorText.Text = ""; ActionResultText.Text = "gate_action=" + S(r.Result["gate_action"]) + " · gate_record=" + S(r.Result["record_id"]) + " · already=" + S(r.Result["already"]);
        SelectNode(_selectedId);
    }
}
