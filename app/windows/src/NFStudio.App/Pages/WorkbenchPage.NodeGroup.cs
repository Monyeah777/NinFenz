using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private readonly HashSet<string> _group = new();
    private readonly Dictionary<(string? Document, string Id, string Version), string> _questions = new();
    private Border? _groupFrame;
    private bool _changingNote;

    private void InitializeGroup()
    {
        NodeGroup.Header = UxText.Get("UxCode_Polish_Group");
        GroupName.Header = UxText.Get("UxCode_Polish_GroupName");
        GroupPreview.Content = UxText.Get("UxCode_Polish_Boundary");
        GroupClear.Content = UxText.Get("UxCode_Polish_GroupClear");
        NodeQuestion.Header = UxText.Get("UxCode_Polish_Question");
        GroupReport.Header = UxText.Get("UxCode_Polish_GraphOnly");
        AutomationProperties.SetName(NodeQuestion, (string)NodeQuestion.Header);
        AutomationProperties.SetName(GroupReport, (string)GroupReport.Header);
        AutomationProperties.SetName(GroupName, (string)GroupName.Header);
    }

    private void ClearGroupView()
    {
        _group.Clear();
        GroupName.Text = "";
        GroupReport.Visibility = Visibility.Collapsed;
        GroupReport.Text = "";
        DrawGroup();
    }

    private void ShowGroup()
    {
        var node = SelectedNode;
        NodeGroup.Header = UxText.Get("UxCode_Polish_Group") + " · " + _group.Count;
        GroupToggle.IsEnabled = NodeQuestion.IsEnabled = node != null;
        GroupPreview.IsEnabled = GroupClear.IsEnabled = _group.Count > 0;
        GroupToggle.Content = node != null && _group.Contains(node.NodeId)
            ? UxText.Get("UxCode_Polish_Remove") : UxText.Get("UxCode_Polish_Add");
        _changingNote = true;
        NodeQuestion.Text = node == null ? "" : _questions.GetValueOrDefault((_graphDocument, node.NodeId, node.Digest), "");
        _changingNote = false;
    }

    private void OnNodeQuestion(object sender, TextChangedEventArgs e)
    {
        if (_changingNote || SelectedNode is not { } node) return;
        var key = (_graphDocument, node.NodeId, node.Digest);
        if (NodeQuestion.Text.Length == 0) _questions.Remove(key);
        else _questions[key] = NodeQuestion.Text;
    }

    private void OnGroupName(object sender, TextChangedEventArgs e) => DrawGroup();

    private void OnGroupToggle(object sender, RoutedEventArgs e)
    {
        if (SelectedNode is not { } node) return;
        if (!_group.Add(node.NodeId)) _group.Remove(node.NodeId);
        GroupReport.Visibility = Visibility.Collapsed;
        ShowGroup();
        DrawGroup();
        PaintNode(node.NodeId, true, false);
    }

    private void OnGroupClear(object sender, RoutedEventArgs e)
    {
        var old = _group.ToArray();
        ClearGroupView();
        foreach (var id in old) PaintNode(id, id == SelectedNode?.NodeId, false);
        ShowGroup();
        UpdateAdeCanvasSelection();
    }

    private void DrawGroup()
    {
        if (_groupFrame != null && _groupFrame.Parent == AdeGraphCanvas) AdeGraphCanvas.Children.Remove(_groupFrame);
        _groupFrame = null;
        var visible = _group.Where(_adeButtonById.ContainsKey).Select(id => _adeButtonById[id]).ToArray();
        if (visible.Length == 0) return;
        var left = visible.Min(b => Canvas.GetLeft(b)) - 7;
        var top = visible.Min(b => Canvas.GetTop(b)) - 7;
        var width = visible.Max(b => Canvas.GetLeft(b) + b.Width) + 7 - left;
        var height = visible.Max(b => Canvas.GetTop(b) + b.Height) + 7 - top;
        _groupFrame = new Border { BorderBrush = NodeBrush("WbNodeAccent"), BorderThickness = new Thickness(2),
            Width = width, Height = height, IsHitTestVisible = false, CornerRadius = new CornerRadius(14) };
        AutomationProperties.SetName(_groupFrame, GroupName.Text + " · " + visible.Length + "/" + _group.Count);
        Canvas.SetLeft(_groupFrame, left);
        Canvas.SetTop(_groupFrame, top);
        AdeGraphCanvas.Children.Add(_groupFrame);
    }

    private void OnGroupPreview(object sender, RoutedEventArgs e)
    {
        var view = NodeBoundary.Inspect(_adeNodes, _adeEdges, _group);
        string Label(string id) => (_nodeById.GetValueOrDefault(id)?.Label ?? "?") + " [" + id + "]";
        string Describe(WorkbenchGraphEdgeView edge) => Label(edge.From) + " → " + Label(edge.To) + " · " + AdeRelationText(edge.Kind);
        var lines = new List<string>
        {
            GroupName.Text + " · " + _group.Count,
            UxText.Format("UxCode_Polish_Flows", view.Inputs.Count, view.Outputs.Count, view.Shared.Count, view.Missing.Count),
            view.HasCycle ? UxText.Get("UxCode_Polish_Cycle") : UxText.Get("UxCode_Polish_Acyclic")
        };
        lines.AddRange(_group.Select(id => "▣ " + Label(id)));
        lines.AddRange(view.Inputs.Select(edge => "→ ▣  " + Describe(edge)));
        lines.AddRange(view.Outputs.Select(edge => "▣ →  " + Describe(edge)));
        lines.AddRange(view.Shared.Select(id => "⇄ " + Label(id)));
        lines.AddRange(view.Missing.Select(id => "? " + Label(id)));
        GroupReport.Text = string.Join(Environment.NewLine, lines);
        GroupReport.Visibility = Visibility.Visible;
        GroupReport.Focus(FocusState.Programmatic);
        GroupReport.Select(0, 0);
    }
}
