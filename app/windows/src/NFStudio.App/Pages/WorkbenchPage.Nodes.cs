using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private string? _selectedNodeId, _graphDocument;
    private bool _nodeFiltering;
    private int _nodePane = 1;
    private readonly Stack<(string? Id, string? Scope, int Filter, string Search)> _nodeBack = new();
    private readonly Dictionary<string, AdeGraphNode> _nodeById = new();
    private readonly Dictionary<string, List<WorkbenchGraphEdgeView>> _links = new();
    private AdeGraphNode? SelectedNode => AdeGraphList.SelectedIndex is var i && i >= 0 && i < _adeView.Count ? _adeView[i] : null;

    private void OnFloatCenter(object sender, RoutedEventArgs e)
    {
        if (_floatCenterWindow is not null) { _floatCenterWindow.Activate(); return; }
        if (_body is not { } origin) { SetStatus(UxText.Get("UxCode_Workbench_SelectDocumentAndBlock")); return; }
        var title = DocTitleText.Text + UxText.Get("UxCode_Workbench_CanvasCurrentBlock") + origin.Block;
        var baseline = BlockText.Text;
        var status = new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 12 };
        var editor = new TextBox
        {
            Text = BlockText.Text,
            AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap,
            MinHeight = 320
        };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(editor, UxText.Get("UxCode_Workbench_FloatCanvasTitle"));
        var sync = new Button { Content = UxText.Get("UxCode_Workbench_SyncBackToEditor") + " · " + origin.Block };
        sync.Click += (_, _) =>
        {
            if (SelectedDocId != origin.Document || SelectedBlockId != origin.Block ||
                _body?.Before != origin.Before || BlockText.Text != baseline)
            {
                status.Text = title + Environment.NewLine + UxText.Get("UxCode_Workbench_NodeConflict");
                return;
            }
            BlockText.Text = editor.Text;
            baseline = BlockText.Text;
            status.Text = title + Environment.NewLine + UxText.Get("UxCode_Workbench_FloatEditorSynced");
            SetStatus(UxText.Get("UxCode_Workbench_FloatEditorSynced"));
        };
        var panel = new StackPanel { Spacing = 8, Padding = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Workbench_FloatCanvasTitle"), FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        panel.Children.Add(status);
        panel.Children.Add(editor);
        panel.Children.Add(sync);
        var window = new Window { Title = UxText.Get("UxCode_Workbench_FloatCanvasWindowTitle"), Content = new ScrollViewer { Content = panel } };
        status.Text = title;
        GuardFloatingDraft(window, editor, () => baseline);
        CenterLane.Visibility = Visibility.Collapsed;
        LaneGrid.ColumnDefinitions[2].Width = new GridLength(0);
        _floatCenterHidden = true;
        window.Closed += (_, _) =>
        {
            _floatCenterWindow = null;
            if (_floatCenterHidden) { CenterLane.Visibility = Visibility.Visible; LaneGrid.ColumnDefinitions[2].Width = new GridLength(1, GridUnitType.Star); _floatCenterHidden = false; }
        };
        _floatCenterWindow = window;
        window.Activate();
        SetStatus(UxText.Get("UxCode_Workbench_FloatCanvasStatus"));
    }

    private static void GuardFloatingDraft(Window window, TextBox editor, Func<string> baseline)
    {
        bool discard = false, asking = false;
        window.AppWindow.Closing += (sender, args) =>
        {
            if (discard || editor.Text == baseline()) return;
            args.Cancel = true;
            if (asking) return;
            asking = true;
            _ = ConfirmCloseAsync();
        };

        async Task ConfirmCloseAsync()
        {
            try
            {
                var dialog = new ContentDialog { XamlRoot = editor.XamlRoot, Title = UxText.Get("UxCode_Workbench_NodeUnsynced"),
                    PrimaryButtonText = UxText.Get("UxCode_Workbench_NodeConfirm"), CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"),
                    DefaultButton = ContentDialogButton.Close };
                if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
                discard = true;
                window.Close();
            }
            catch (Exception ex) { App.ReportUiException(ex, "ConfirmCloseAsync"); }
            finally { asking = false; }
        }
    }

    private string NodeTypeLabel(AdeGraphNode node) => node.Type switch
    {
        "workspace" => UxText.Get("UxCode_Workbench_NodeWorkspace"),
        "artifact" when _documents.Any(d => d.Id == node.Ref) => UxText.Get("UxCode_Workbench_NodeDocument"),
        "artifact" => UxText.Get("UxCode_Workbench_NodeArtifact"),
        "block" => UxText.Get("UxCode_Workbench_NodeBlock"),
        "module" => UxText.Get("UxCode_Workbench_NodeModule"),
        "code" => UxText.Get("UxCode_Workbench_NodeCode"),
        "dataset" => UxText.Get("UxCode_Workbench_NodeData"),
        "table" => UxText.Get("UxCode_Workbench_NodeTable"),
        "claim" => UxText.Get("UxCode_Workbench_NodeClaim"),
        "annotation" => UxText.Get("UxCode_Workbench_NodeNote"),
        "asset" => UxText.Get("UxCode_Workbench_NodeAsset"),
        _ => node.Type,
    };

    private void InitializeNodeWorkspace()
    {
        NodeOpen.Content = UxText.Get("UxCode_Workbench_NodeOpen");
        AutomationProperties.SetHelpText(NodeOpen, UxText.Get("UxCode_Workbench_NodeOpenHelp"));
        NodeReturn.Content = UxText.Get("UxCode_Workbench_NodeReturn");
        NodeShowList.Content = UxText.Get("UxCode_Workbench_NodeShowList");
        NodeShowMap.Content = UxText.Get("UxCode_Workbench_NodeShowMap");
        NodeShowInfo.Content = UxText.Get("UxCode_Workbench_NodeShowInfo");
        AutomationProperties.SetHelpText(NodeShowList, UxText.Get("UxCode_Workbench_NodeShowListHelp"));
        AutomationProperties.SetHelpText(NodeShowMap, UxText.Get("UxCode_Workbench_NodeShowMapHelp"));
        AutomationProperties.SetHelpText(NodeShowInfo, UxText.Get("UxCode_Workbench_NodeShowInfoHelp"));
        NodeClear.Content = UxText.Get("UxCode_Workbench_NodeClear");
        NodePrevious.Content = UxText.Get("UxCode_Workbench_NodePrevious");
        NodeMove.Label = UxText.Get("UxCode_Workbench_NodeMove");
        AutomationProperties.SetName(NodeMove, NodeMove.Label);
        var nodeMoveHelp = UxText.Get("UxCode_Workbench_NodeMoveHelp");
        AutomationProperties.SetHelpText(NodeMove, nodeMoveHelp);
        ToolTipService.SetToolTip(NodeMove, nodeMoveHelp);
        NodeArrange.Label = UxText.Get("UxCode_Workbench_NodeArrange");
        AutomationProperties.SetName(NodeArrange, NodeArrange.Label);
        var nodeArrangeHelp = UxText.Get("UxCode_Workbench_NodeArrangeHelp");
        AutomationProperties.SetHelpText(NodeArrange, nodeArrangeHelp);
        ToolTipService.SetToolTip(NodeArrange, nodeArrangeHelp);
        NodeEdit.Content = UxText.Get("UxCode_Workbench_NodeEdit");
        NodeChanges.Content = UxText.Get("UxCode_Workbench_NodeChanges");
        NodeReload.Content = UxText.Get("UxCode_Workbench_NodeReload");
        NodeEndTask.Content = UxText.Get("UxCode_Workbench_NodeEndTask");
        NodeSideOpen.Content = UxText.Get("UxCode_Workbench_NodeOpen");
        NodeEmptyAction.Content = UxText.Get("UxCode_Workbench_NodeClear");
        NodeSearch.PlaceholderText = UxText.Get("UxCode_Workbench_NodeSearch");
        AutomationProperties.SetName(NodeSearch, NodeSearch.PlaceholderText);
        AutomationProperties.SetName(NodePreview, UxText.Get("UxCode_Workbench_NodePreview"));
        NodeMoveHint.Text = UxText.Get("UxCode_Workbench_NodeCanvasKeyboardHint");
        Unloaded += (_, _) => CancelAdeMove();
    }

    private void UpdateBodyAnchor()
    {
        if (NodeAnchor is null) return;
        ToolTipService.SetToolTip(NodeAnchor, string.IsNullOrWhiteSpace(ResultBox.Text)
            ? UxText.Get("UxCode_Workbench_NoAssemblyResult") : UxText.Get("UxCode_Workbench_HasAssemblyResult"));
        if (_body is not { } draft) { NodeAnchor.Text = UxText.Get("UxCode_Workbench_NotSelected"); return; }
        var key = (draft.Document, draft.Block);
        var dirty = draft.Text != draft.Before;
        if (dirty) _bodyDrafts[key] = draft;
        else _bodyDrafts.Remove(key);
        BlockMetaText.Text = draft.Block + " · " + (dirty ? UxText.Get("UxCode_Workbench_NodeDirty") : UxText.Get("UxCode_Workbench_NodeClean"));
        NodeAnchor.Text = DocTitleText.Text + " / " + UxText.Format("UxCode_Workbench_NodeLocation", BlockList.SelectedIndex + 1)
            + " · " + (dirty ? UxText.Get("UxCode_Workbench_NodeDirty") : UxText.Get("UxCode_Workbench_NodeClean"));
        AutomationProperties.SetName(NodeAnchor, NodeAnchor.Text);
    }

    private void OnToggleNodes(object sender, RoutedEventArgs e)
    {
        if (NodeWorkspace.Visibility == Visibility.Visible) { CloseNodeWorkspace(); return; }
        LaneGrid.Visibility = Visibility.Collapsed;
        NodeWorkspace.Visibility = Visibility.Visible;
        EditorToolbar.Visibility = Visibility.Collapsed;
        AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeZoom");
        AutomationProperties.SetName(NodeOpen, (string)NodeOpen.Content);
        UpdateBodyAnchor();
        if (_adeNodes.Count == 0) RefreshFormalModule();
        ApplyAdeFilter();
        DispatcherQueue.TryEnqueue(() =>
        {
            LayoutNodes();
            if (NodeListPane.Visibility == Visibility.Visible) NodeSearch.Focus(FocusState.Programmatic);
            else NodeShowList.Focus(FocusState.Programmatic);
            RevealSelection();
        });
    }

    private void CloseNodeWorkspace()
    {
        CancelAdeMove();
        NodeWorkspace.Visibility = Visibility.Collapsed;
        LaneGrid.Visibility = Visibility.Visible;
        EditorToolbar.Visibility = Visibility.Visible;
        AutomationProperties.SetName(NodeOpen, (string)NodeOpen.Content);
        if (_floatCenterHidden) NodeOpen.Focus(FocusState.Programmatic);
        else BlockText.Focus(FocusState.Programmatic);
    }

    private void OnNodeWidthChanged(object sender, SizeChangedEventArgs e) => LayoutNodes();

    private void OnNodePane(object sender, RoutedEventArgs e)
    {
        _nodePane = ReferenceEquals(sender, NodeShowList) ? 0 : ReferenceEquals(sender, NodeShowInfo) ? 2 : 1;
        LayoutNodes();
        if (_nodePane == 0) NodeSearch.Focus(FocusState.Programmatic);
        else if (_nodePane == 2) NodePreview.Focus(FocusState.Programmatic);
        else RevealSelection(true);
    }

    private void LayoutNodes()
    {
        var width = NodeWorkspace.ActualWidth;
        if (width <= 0 || NodeInfoPane is null) return;
        bool wide = width >= 1040, split = width >= 740;
        var list = wide || _nodePane == 0;
        var info = wide || _nodePane == 2 || (split && !list);
        var map = split || _nodePane == 1;
        NodeListColumn.Width = !list ? new(0) : split ? new(240) : new(1, GridUnitType.Star);
        NodeInfoColumn.Width = !info ? new(0) : split ? new(344) : new(1, GridUnitType.Star);
        NodeMapColumn.Width = map ? new(1, GridUnitType.Star) : new(0);
        NodeListPane.Visibility = list ? Visibility.Visible : Visibility.Collapsed;
        NodeMapPane.Visibility = map ? Visibility.Visible : Visibility.Collapsed;
        NodeInfoPane.Visibility = info ? Visibility.Visible : Visibility.Collapsed;
        NodeShowList.Visibility = NodeShowMap.Visibility = NodeShowInfo.Visibility = wide ? Visibility.Collapsed : Visibility.Visible;
        NodeShowMap.Visibility = split ? Visibility.Collapsed : Visibility.Visible;
        NodeShowList.IsChecked = !wide && list;
        NodeShowMap.IsChecked = !split && map;
        NodeShowInfo.IsChecked = !wide && info;
    }

    private void IndexNodeRelations()
    {
        _nodeById.Clear();
        _links.Clear();
        foreach (var n in _adeNodes)
        {
            _nodeById[n.NodeId] = n;
            _links[n.NodeId] = new();
        }
        foreach (var e in _adeEdges)
        {
            _links.GetValueOrDefault(e.From)?.Add(e);
            if (e.From != e.To) _links.GetValueOrDefault(e.To)?.Add(e);
        }
        UpdateInheritedLayout();
    }

    private void UpdateNodeCounts()
    {
        var scope = _adeScope is null ? UxText.Get("UxCode_Workbench_NodeWhole") : _nodeById.GetValueOrDefault(_adeScope)?.Label;
        NodeCount.Text = UxText.Format("UxCode_Workbench_NodeCount", _adeView.Count, _adeNodes.Count, scope);
        NodeEmpty.Visibility = _adeView.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        NodeEmptyText.Text = _adeNodes.Count == 0 ? UxText.Get("UxCode_Workbench_NodeNoGraph") : UxText.Get("UxCode_Workbench_NodeEmpty");
        NodeEmptyAction.Visibility = _adeNodes.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
        NodePrevious.IsEnabled = _nodeBack.Count > 0;
    }

    private void OnNodeSearch(object sender, TextChangedEventArgs e)
    {
        if (!_nodeFiltering && _initialized) ApplyAdeFilter(true);
    }

    private void SelectNextNode(int delta)
    {
        var count = _adeView.Count;
        if (count == 0) return;
        var current = AdeGraphList.SelectedIndex;
        if (current < 0 && delta < 0) current = 0;
        AdeGraphList.SelectedIndex = (current + delta + count) % count;
    }

    private void OnNodeClear(object sender, RoutedEventArgs e) => SetNodeView(_selectedNodeId, null, 0, "");

    private void OnNodePrevious(object sender, RoutedEventArgs e)
    {
        if (_nodeBack.TryPop(out var view)) SetNodeView(view.Id, view.Scope, view.Filter, view.Search);
    }

    private void RememberNodeView() => _nodeBack.Push((_selectedNodeId, _adeScope, GranularityBox.SelectedIndex, NodeSearch.Text));

    private void SetNodeView(string? id, string? scope, int filter, string search)
    {
        _nodeFiltering = true;
        _selectedNodeId = id;
        _adeScope = scope;
        GranularityBox.SelectedIndex = filter;
        NodeSearch.Text = search;
        _nodeFiltering = false;
        ApplyAdeFilter(true);
        DispatcherQueue.TryEnqueue(() => RevealSelection());
    }

    private void VisitNode(string id)
    {
        RememberNodeView();
        if (!_adeButtonById.ContainsKey(id)) SetNodeView(id, null, 0, "");
        else AdeGraphList.SelectedIndex = _adeView.FindIndex(n => n.NodeId == id);
    }

    private void RevealSelection(bool focus = false)
    {
        if (SelectedNode is not { } node || !_adeButtonById.TryGetValue(node.NodeId, out var button)) return;
        AdeGraphList.ScrollIntoView(AdeGraphList.SelectedItem);
        if (focus) button.Focus(FocusState.Keyboard);
        button.StartBringIntoView();
    }

    private void ShowNodeLinks(AdeGraphNode node)
    {
        int hidden = 0;
        if (!_links.TryGetValue(node.NodeId, out var links)) return;
        foreach (var edge in links)
        {
            var outgoing = edge.From == node.NodeId;
            var id = outgoing ? edge.To : edge.From;
            var label = _nodeById.GetValueOrDefault(id)?.Label ?? id;
            var title = (outgoing ? "→ " : "← ") + AdeRelationText(edge.Kind) + " · " + label;
            if (!_adeButtonById.ContainsKey(id)) { hidden++; title += " · " + UxText.Get("UxCode_Workbench_NodeHidden"); }
            var link = new Button { Content = new TextBlock { Text = title, TextWrapping = TextWrapping.Wrap },
                HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Left,
                IsEnabled = _nodeById.ContainsKey(id) };
            AutomationProperties.SetName(link, title + " · " + id);
            link.Click += (_, _) => VisitNode(id);
            NodeLinks.Children.Add(link);
        }
        NodeLinksTitle.Text = UxText.Format("UxCode_Workbench_NodeLinks", links.Count, hidden);
    }
}
