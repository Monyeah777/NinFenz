using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private readonly Dictionary<string, AdeNodeDraft> _nodeDrafts = new();
    private AdeNodeDraft? _preview;
    private bool _readingPreview;
    private sealed record PreviewPosition(string? Document, string Digest, int Start, int Length, bool ReadOnly);
    private readonly Dictionary<string, PreviewPosition> _previewPositions = new();
    private sealed record DiscardedDraft(AdeNodeDraft Draft, PreviewPosition? Position);
    private DiscardedDraft? _discarded;

    private IEnumerable<AdeGraphNode> OtherDrafts()
    {
        foreach (var (id, draft) in _nodeDrafts)
            if (draft.Text != draft.Before && id != SelectedNode?.NodeId && _nodeById.TryGetValue(id, out var node)
                && node.Type == draft.Node.Type && node.Ref == draft.Node.Ref && OwnerDocument(node) == draft.Document)
                yield return node;
    }

    private void UpdateDraftNavigation()
    {
        var count = OtherDrafts().Count();
        NodeNavigation.Visibility = count > 0 || HasNodeHistory ? Visibility.Visible : Visibility.Collapsed;
        NodeDraftJump.Visibility = count > 0 ? Visibility.Visible : Visibility.Collapsed;
        NodeDraftJump.Content = UxText.Format("UxCode_Workbench_NodeDraftJump", count);
        NodeUndoReload.Content = UxText.Get("UxCode_Workbench_NodeUndoReload");
        NodeUndoReload.Visibility = CanUndoReload() ? Visibility.Visible : Visibility.Collapsed;
    }

    private void OnDraftJump(object sender, RoutedEventArgs e)
    {
        var drafts = OtherDrafts().ToArray();
        if (drafts.Length == 1) { VisitNode(drafts[0].NodeId); return; }
        if (drafts.Length == 0) return;
        var menu = new MenuFlyout();
        foreach (var draft in drafts)
        {
            var item = new MenuFlyoutItem { Text = TargetName(draft) };
            AutomationProperties.SetName(item, item.Text);
            AutomationProperties.SetAutomationId(item, "JumpDraft_" + draft.NodeId);
            item.Click += (_, _) =>
            {
                if (OtherDrafts().Any(n => n == draft)) VisitNode(draft.NodeId);
            };
            menu.Items.Add(item);
        }
        menu.ShowAt(NodeDraftJump);
    }

    private void RememberPreviewPosition()
    {
        if (_preview is not { } draft) return;
        if (NodePreview.SelectionStart == 0 && NodePreview.SelectionLength == 0 && !_nodeDrafts.ContainsKey(draft.Node.NodeId))
        {
            _previewPositions.Remove(draft.Node.NodeId);
            return;
        }
        _previewPositions[draft.Node.NodeId] = new(draft.Document, draft.Node.Digest,
            NodePreview.SelectionStart, NodePreview.SelectionLength, NodePreview.IsReadOnly);
    }

    private string? OwnerDocument(AdeGraphNode node)
    {
        if (node.Type is "annotation" or "claim")
        {
            var edge = _links[node.NodeId].FirstOrDefault(e => e.From == node.NodeId && e.Kind is "annotates" or "derived_from");
            if (edge is not null && _nodeById.GetValueOrDefault(edge.To) is { Type: "block" } block) return OwnerDocument(block);
        }
        if (node.Type != "block") return _graphDocument;
        return _links[node.NodeId].Where(e => e.To == node.NodeId && e.Kind == "contains")
            .Select(e => _nodeById.GetValueOrDefault(e.From)).FirstOrDefault(n => n?.Type == "artifact")?.Ref;
    }

    private IReadOnlyList<WorkbenchBlockView> CurrentBlocks(string? doc)
    {
        if (doc is null) return Array.Empty<WorkbenchBlockView>();
        var response = _svc.IadeWorkspace.Require().Open(doc);
        return response.Ok ? WorkbenchViewParser.Open(response)?.Blocks ?? Array.Empty<WorkbenchBlockView>() : Array.Empty<WorkbenchBlockView>();
    }

    private AdeNodeDraft? ReadNode(AdeGraphNode node)
    {
        if (!_nodeDrafts.TryGetValue(node.NodeId, out var cached)) return ReadCurrentNode(node);
        if (cached.Graph == _adeGraphDigest) return cached;
        // A sibling write changes the graph. Only reconnect an unchanged source, never a queued snapshot.
        if (node.Type != "block" || cached.Document == null || string.IsNullOrEmpty(_adeGraphDigest)
            || !cached.Matches(node, OwnerDocument(node), cached.Graph)) return cached;
        var current = ReadCurrentNode(node);
        if (current == null || current.Before != cached.Before || current.Kind != cached.Kind) return cached;
        return _nodeDrafts[node.NodeId] = current with { Text = cached.Text };
    }

    private AdeNodeDraft? ReadCurrentNode(AdeGraphNode node)
    {
        var doc = OwnerDocument(node);
        var gateway = new AdeServiceGateway(_svc);
        string? text = null, kind = null;
        switch (node.Type)
        {
            case "block":
                text = CurrentBlocks(doc).FirstOrDefault(b => b.Id == node.Ref)?.Text;
                break;
            case "annotation" when doc != null:
                var note = gateway.Annotations(doc).FirstOrDefault(a => a.Id == node.Ref);
                text = note?.Text;
                kind = note?.Kind;
                break;
            case "claim":
                text = gateway.Claims().FirstOrDefault(c => c.Id == node.Ref)?.Text;
                break;
            case "artifact" when _documents.Any(d => d.Id == node.Ref):
                text = string.Join(Environment.NewLine, CurrentBlocks(node.Ref).Take(12).Select(b => b.Text));
                break;
            case "artifact" or "code" or "dataset" or "table":
                text = AdeNodeDraft.ReadText(HomePaths.DataHome(), node.Ref);
                break;
        }
        return text is null ? null : new(node, doc, _adeGraphDigest, text, text, kind);
    }

    private void ShowNodeSelection(NodeView? restore = null, AdeNodeDraft? fresh = null)
    {
        RememberPreviewPosition();
        var same = _preview != null && _preview.Node.NodeId == SelectedNode?.NodeId;
        var query = restore?.LinkQuery ?? (same ? NodeLinkSearch.Text : "");
        var limit = restore?.LinkLimit ?? (same ? _nodeLinkLimit : 12);
        NodeLinks.Children.Clear();
        NodeLinksTitle.Text = NodeIdentity.Text = NodeMode.Text = AdeDiffText.Text = "";
        NodeTitle.Text = UxText.Get("UxCode_Workbench_NodeReselect");
        NodeMode.Text = UxText.Get("UxCode_Workbench_NodeNothing");
        NodePreview.Visibility = NodePreviewActions.Visibility = SelectedNode != null ? Visibility.Visible : Visibility.Collapsed;
        NodeEnter.Visibility = _focusedNode == null && SelectedNode != null && _adeChildren.ContainsKey(SelectedNode.NodeId) ? Visibility.Visible : Visibility.Collapsed;
        UpdateHiddenSelection();
        ShowGroup();
        NodeFocus.Content = _beforeFocus == null ? UxText.Get("UxCode_Workbench_NodeFocus") : UxText.Get("UxCode_Workbench_NodeUnfocus");
        NodeFocus.IsEnabled = _beforeFocus != null || (SelectedNode != null && _links[SelectedNode.NodeId].Count != 0);
        NodePrevious.IsEnabled = HasNodeHistory;
        NodeFull.Visibility = _adeScope != null ? Visibility.Visible : Visibility.Collapsed;
        NodeLinkBack.Visibility = HasNodeHistory ? Visibility.Visible : Visibility.Collapsed;
        _preview = null;
        _readingPreview = true;
        _appliedLinkQuery = NodeLinkSearch.Text = query;
        NodeLinkSearch.Visibility = NodeMore.Visibility = Visibility.Collapsed;
        _nodeLinkLimit = limit;
        if (!same)
        {
            NodePreview.IsReadOnly = true;
            NodePreview.Text = "";
        }
        NodeMove.IsEnabled = NodeReload.IsEnabled = SelectedNode != null;
        NodePaper.Visibility = _nodeAccessibility.HighContrast ? Visibility.Collapsed : Visibility.Visible;
        NodeEdit.IsEnabled = NodeChanges.IsEnabled = false;
        if (SelectedNode is { } node)
        {
            NodeTitle.Text = node.Label;
            ToolTipService.SetToolTip(NodeTitle, node.Label);
            var depthText = UxText.Format("UxCode_Workbench_AdeDepthFormat", node.Depth + 1);
            NodeIdentity.Text = NodeCaption(node) + " · " + depthText + " · " + UxText.Format("UxCode_Workbench_NodeCardCount", _links[node.NodeId].Count);
            ToolTipService.SetToolTip(NodeIdentity, node.Ref + Environment.NewLine + node.NodeId + " · " + node.Digest[..Math.Min(12, node.Digest.Length)]);
            AdeStatus.Text = UxText.Format("UxCode_Workbench_NodeNodeState", AdeGraphList.SelectedIndex + 1, _adeView.Count, NodeCaption(node), node.Label);
            AutomationProperties.SetItemStatus(NodeLocate, UxText.Format("UxCode_Workbench_NodeNodePosition", AdeGraphList.SelectedIndex + 1, _adeView.Count));
            ShowNodeLinks(node);
            FillNodePreview(node, fresh);
        }
        _readingPreview = false;
        UpdateDraftNavigation();
        UpdateTaskControls();
        if (!same && restore == null) NodeInfoPane.ChangeView(null, 0, null, true);
    }

    private void FillNodePreview(AdeGraphNode node, AdeNodeDraft? fresh)
    {
        bool writable = node.Type is "annotation" or "claim" or "block" or "code" or "dataset"
            || node.Type == "artifact" && !_documents.Any(d => d.Id == node.Ref);
        try { _preview = fresh ?? ReadNode(node); }
        catch (Exception ex)
        {
            _preview = _nodeDrafts.GetValueOrDefault(node.NodeId);
            AdeStatus.Text = UxText.Get("UxCode_Workbench_AgentLoadIntoEditorFailedPrefix") + ex.Message;
        }
        var text = _preview?.Text ?? node.Label;
        if (NodePreview.Text != text) NodePreview.Text = text;
        NodeEdit.IsEnabled = writable && _preview != null;
        NodeEdit.Visibility = NodeEdit.IsEnabled ? Visibility.Visible : Visibility.Collapsed;
        NodeChanges.Visibility = NodeEdit.Visibility;
        var position = _previewPositions.GetValueOrDefault(node.NodeId);
        if (position?.Document != _preview?.Document || position?.Digest != _preview?.Node.Digest) position = null;
        var editing = NodeEdit.IsEnabled && _nodeDrafts.ContainsKey(node.NodeId) && position?.ReadOnly != true;
        SetPreviewMode(node, writable, editing);
        if (position != null)
        {
            var start = Math.Min(position.Start, NodePreview.Text.Length);
            NodePreview.Select(start, Math.Min(position.Length, NodePreview.Text.Length - start));
        }
    }

    private void SetPreviewMode(AdeGraphNode node, bool writable, bool editing)
    {
        NodePreview.IsReadOnly = !editing;
        NodeChanges.IsEnabled = editing || (_preview is { } draft && draft.Before != draft.Text);
        NodeEdit.Content = editing ? UxText.Get("UxCode_Workbench_NodeReadMode") : UxText.Get("UxCode_Workbench_NodeEdit");
        NodeMode.Text = !writable ? UxText.Get("UxCode_Workbench_NodePlain")
            : _preview is null ? UxText.Get("UxCode_Workbench_NodeUnavailable")
            : editing ? UxText.Get("UxCode_Workbench_NodeDraft") : UxText.Get("UxCode_Workbench_NodeRead");
        if (!editing && NodeChanges.IsEnabled) NodeMode.Text += " · " + UxText.Get("UxCode_Workbench_NodeDraftSaved");
        if (_preview is not null && !_preview.Matches(node, OwnerDocument(node), _adeGraphDigest))
            NodeMode.Text = UxText.Get("UxCode_Workbench_NodeConflict");
        if (node.Type == "artifact" && _documents.Any(d => d.Id == node.Ref))
            NodeMode.Text = UxText.Get("UxCode_Workbench_NodePreviewLimit");
    }

    private void OnNodeEdit(object sender, RoutedEventArgs e)
    {
        if (_preview is not { } draft) return;
        if (!NodePreview.IsReadOnly)
        {
            SetPreviewMode(SelectedNode ?? draft.Node, true, false);
            UpdateTaskControls();
            return;
        }
        _nodeDrafts[draft.Node.NodeId] = draft;
        SetPreviewMode(SelectedNode ?? draft.Node, true, true);
        UpdateTaskControls();
        AdeStatus.Text = draft.Node.Label + UxText.Get("UxCode_Workbench_AgentLoadedIntoEditor");
        NodePreview.Focus(FocusState.Programmatic);
    }

    private void OnNodeTextChanged(object sender, TextChangedEventArgs e)
    {
        if (_readingPreview || _preview is not { } draft || NodePreview.IsReadOnly) return;
        _preview = draft with { Text = AdeNodeDraft.EditedText(draft.Before, NodePreview.Text) };
        _nodeDrafts[draft.Node.NodeId] = _preview;
        if ((draft.Before == draft.Text) != (_preview.Before == _preview.Text))
        {
            if (_discarded?.Draft.Node.NodeId == draft.Node.NodeId) _discarded = null;
            PaintNode(draft.Node.NodeId, true, false);
            UpdateDraftNavigation();
        }
        AdeDiffText.Text = "";
        UpdateTaskControls();
    }

    private void OnNodeChanges(object sender, RoutedEventArgs e)
    {
        if (_preview is not { } draft) return;
        if (SelectedNode is { } node && !draft.Matches(node, OwnerDocument(node), _adeGraphDigest))
        {
            try
            {
                var current = ReadCurrentNode(node);
                AdeDiffText.Text = current == null ? UxText.Get("UxCode_Workbench_NodeUnavailable")
                    : UxText.Get("UxCode_Workbench_NodeSourceDiff") + Environment.NewLine
                    + WorkbenchCodeOps.DiffLines(current.Before, draft.Text);
            }
            catch (Exception ex) { AdeStatus.Text = ex.Message; return; }
        }
        else AdeDiffText.Text = draft.Text == draft.Before ? UxText.Get("UxCode_Workbench_NodeNoChange")
            : WorkbenchCodeOps.DiffLines(draft.Before, draft.Text);
        AdeDiffText.StartBringIntoView();
    }

    private async void OnNodeReload(object sender, RoutedEventArgs e)
    {
        try { await ReloadPreviewAsync(); }
        catch (Exception ex) { App.ReportUiException(ex, "OnNodeReload"); }
    }

    private async Task ReloadPreviewAsync()
    {
        if (SelectedNode is not { } node) return;
        AdeNodeDraft? fresh = null;
        if (_nodeDrafts.TryGetValue(node.NodeId, out var draft) && draft.Before != draft.Text)
        {
            var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Workbench_NodeDiscard"),
                Content = TargetName(node) + Environment.NewLine + UxText.Get("UxCode_Workbench_NodeDiscardHint"),
                PrimaryButtonText = UxText.Get("UxCode_Workbench_NodeConfirm"), CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"),
                DefaultButton = ContentDialogButton.Close };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary || node != SelectedNode
                || _nodeDrafts.GetValueOrDefault(node.NodeId) != draft) return;
            fresh = ReadCurrentNode(node);
            if (fresh == null)
            {
                AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeUnavailable");
                return;
            }
            RememberPreviewPosition();
            _discarded = new(draft, _previewPositions.GetValueOrDefault(node.NodeId));
        }
        _nodeDrafts.Remove(node.NodeId);
        PaintNode(node.NodeId, true, false);
        ShowNodeSelection(fresh: fresh);
    }

    private bool CanUndoReload() => _discarded is { Draft: var saved } && _preview is { } current
        && saved.Node.NodeId == SelectedNode?.NodeId && saved.Node.Ref == current.Node.Ref
        && saved.Node.Type == current.Node.Type && current.Document == saved.Document
        && current.Text == current.Before;

    private void OnUndoReload(object sender, RoutedEventArgs e)
    {
        if (!CanUndoReload() || _discarded is not { } saved || _reviewing) return;
        var id = saved.Draft.Node.NodeId;
        _discarded = null;
        _nodeDrafts[id] = saved.Draft;
        if (saved.Position != null) _previewPositions[id] = saved.Position;
        _preview = null;
        PaintNode(id, true, false);
        ShowNodeSelection();
        NodePreview.Focus(FocusState.Programmatic);
        if (saved.Position is { } position)
        {
            var start = Math.Min(position.Start, NodePreview.Text.Length);
            NodePreview.Select(start, Math.Min(position.Length, NodePreview.Text.Length - start));
        }
        AdeStatus.Text = UxText.Format("UxCode_Workbench_NodeRecovered", TargetName(saved.Draft.Node));
    }
}
