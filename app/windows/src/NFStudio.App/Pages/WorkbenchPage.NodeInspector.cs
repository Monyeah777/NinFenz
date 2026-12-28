using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private readonly Dictionary<string, AdeNodeDraft> _nodeDrafts = new();
    private AdeNodeDraft? _preview;
    private bool _readingPreview;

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
        if (_nodeDrafts.TryGetValue(node.NodeId, out var cached)) return cached;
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

    private void ShowNodeSelection()
    {
        NodeLinks.Children.Clear();
        NodeLinksTitle.Text = NodeIdentity.Text = NodeMode.Text = AdeDiffText.Text = "";
        NodeTitle.Text = UxText.Get("UxCode_Workbench_NodeReselect");
        _preview = null;
        _readingPreview = true;
        NodePreview.IsReadOnly = true;
        NodePreview.Text = "";
        NodeMove.IsEnabled = NodeReload.IsEnabled = SelectedNode != null;
        NodeEdit.IsEnabled = NodeChanges.IsEnabled = false;
        if (SelectedNode is { } node)
        {
            NodeTitle.Text = node.Label;
            var depthText = UxText.Format("UxCode_Workbench_AdeDepthFormat", node.Depth + 1);
            NodeIdentity.Text = NodeTypeLabel(node) + " · " + depthText + " · " + node.Digest[..Math.Min(12, node.Digest.Length)];
            ToolTipService.SetToolTip(NodeIdentity, node.Ref + Environment.NewLine + node.NodeId);
            AdeStatus.Text = node.Label + " · " + NodeTypeLabel(node) + " · " + node.Ref;
            ShowNodeLinks(node);
            FillNodePreview(node);
        }
        _readingPreview = false;
        UpdateTaskControls();
        NodeInfoPane.ChangeView(null, 0, null, true);
    }

    private void FillNodePreview(AdeGraphNode node)
    {
        bool writable = node.Type is "annotation" or "claim" or "block" or "code" or "dataset"
            || node.Type == "artifact" && !_documents.Any(d => d.Id == node.Ref);
        try { _preview = ReadNode(node); }
        catch (Exception ex) { AdeStatus.Text = UxText.Get("UxCode_Workbench_AgentLoadIntoEditorFailedPrefix") + ex.Message; }
        NodePreview.Text = _preview?.Text ?? node.Label;
        NodeEdit.IsEnabled = writable && _preview != null;
        var editing = NodeEdit.IsEnabled && _nodeDrafts.ContainsKey(node.NodeId);
        NodePreview.IsReadOnly = !editing;
        NodeChanges.IsEnabled = editing;
        NodeMode.Text = !writable ? UxText.Get("UxCode_Workbench_NodePlain")
            : _preview is null ? UxText.Get("UxCode_Workbench_NodeUnavailable")
            : editing ? UxText.Get("UxCode_Workbench_NodeDraft") : UxText.Get("UxCode_Workbench_NodeRead");
        if (_preview is not null && !_preview.Matches(node, OwnerDocument(node), _adeGraphDigest))
            NodeMode.Text = UxText.Get("UxCode_Workbench_NodeConflict");
        if (node.Type == "artifact" && _documents.Any(d => d.Id == node.Ref))
            NodeMode.Text = UxText.Get("UxCode_Workbench_NodePreviewLimit");
    }

    private void OnNodeEdit(object sender, RoutedEventArgs e)
    {
        if (_preview is not { } draft) return;
        _nodeDrafts[draft.Node.NodeId] = draft;
        NodePreview.IsReadOnly = false;
        UpdateTaskControls();
        NodeChanges.IsEnabled = true;
        NodeMode.Text = UxText.Get("UxCode_Workbench_NodeDraft");
        AdeStatus.Text = draft.Node.Label + UxText.Get("UxCode_Workbench_AgentLoadedIntoEditor");
        NodePreview.Focus(FocusState.Programmatic);
    }

    private void OnNodeTextChanged(object sender, TextChangedEventArgs e)
    {
        if (_readingPreview || _preview is not { } draft || NodePreview.IsReadOnly) return;
        _preview = draft with { Text = AdeNodeDraft.EditedText(draft.Before, NodePreview.Text) };
        _nodeDrafts[draft.Node.NodeId] = _preview;
        AdeDiffText.Text = "";
        UpdateTaskControls();
    }

    private void OnNodeChanges(object sender, RoutedEventArgs e)
    {
        if (_preview is not { } draft) return;
        AdeDiffText.Text = draft.Text == draft.Before ? UxText.Get("UxCode_Workbench_NodeNoChange")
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
        if (_nodeDrafts.TryGetValue(node.NodeId, out var draft) && draft.Before != draft.Text)
        {
            var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Workbench_NodeDiscard"),
                PrimaryButtonText = UxText.Get("UxCode_Workbench_NodeConfirm"), CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"),
                DefaultButton = ContentDialogButton.Close };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary || node != SelectedNode) return;
        }
        _nodeDrafts.Remove(node.NodeId);
        ShowNodeSelection();
    }
}
