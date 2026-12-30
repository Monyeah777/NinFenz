using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private AdeGraphNode? _taskOrigin;
    private string? _taskDocument;
    private bool _reviewing;
    private object? _applyCaption;
    private object? _addCaption;
    private bool _stepMode;
    private readonly Dictionary<string, AdeStepResult> _stepReports = new();

    private string TargetName(AdeGraphNode node) => NodeCaption(node) + " · " + node.Label;

    private string? DraftIssue(AdeNodeDraft step)
    {
        if (!_nodeById.TryGetValue(step.Node.NodeId, out var current)
            || !step.Matches(current, OwnerDocument(current), _adeGraphDigest))
            return UxText.Get("UxCode_Workbench_NodeConflict");
        if (step.Node.Type == "block" && step.Document != null && _bodyDrafts.ContainsKey((step.Document, step.Node.Ref)))
            return UxText.Get("UxCode_Workbench_NodeBusy");
        if (_nodeDrafts.GetValueOrDefault(step.Node.NodeId) != step)
            return UxText.Get("UxCode_Workbench_NodeStepChanged");
        return null;
    }

    private string? ReviewIssue()
    {
        if ((_adeTask != null && !TaskIsCurrent()) || _graphDocument != SelectedDocId)
            return UxText.Get("UxCode_Workbench_AdeTaskStale");
        if (!_stepMode)
        {
            if (_adeTask != null && _taskOrigin != SelectedNode) return UxText.Get("UxCode_Workbench_NodeWrong");
            if (_preview == null || _preview.Before == _preview.Text) return UxText.Get("UxCode_Workbench_NodeNoChange");
            if (SelectedNode?.NodeId != _preview.Node.NodeId) return UxText.Get("UxCode_Workbench_NodeWrong");
            return DraftIssue(_preview);
        }
        if (_adeTaskSteps.Count == 0) return UxText.Get("UxCode_Workbench_NodeEmptySteps");
        foreach (var draft in _adeTaskSteps)
            if (DraftIssue(draft) is { } issue) return TargetName(draft.Node) + Environment.NewLine + issue;
        return null;
    }

    private void UpdateTaskControls()
    {
        _applyCaption ??= AdeApplyButton.Content;
        _addCaption ??= AdeAddStepButton.Content;
        if (_adeTask == null) AdeApplyButton.Content = _applyCaption;
        var changed = _preview is { } d && d.Text != d.Before;
        var queued = _adeTaskSteps.FirstOrDefault(s => s.Node.NodeId == SelectedNode?.NodeId);
        var taskVisible = _adeTask != null || !NodePreview.IsReadOnly || changed;
        var issue = _adeTask != null || changed ? ReviewIssue() : null;
        NodeTaskActions.Visibility = NodeTaskTarget.Visibility = taskVisible ? Visibility.Visible : Visibility.Collapsed;
        NodeTaskRecovery.Visibility = _adeTask != null || _adeHistory.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        NodeEndTask.Visibility = _adeTask != null ? Visibility.Visible : Visibility.Collapsed;
        AdeTaskList.Visibility = AdeTaskList.Items.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        AdeTaskButton.Visibility = _adeTask == null ? Visibility.Visible : Visibility.Collapsed;
        AdeAddStepButton.Visibility = _adeTask != null ? Visibility.Visible : Visibility.Collapsed;
        AdeApplyButton.Visibility = _adeTask != null || changed ? Visibility.Visible : Visibility.Collapsed;
        AdeTaskButton.IsEnabled = _adeTask == null && NodeEdit.IsEnabled;
        AdeApplyButton.IsEnabled = (_adeTask != null || changed) && issue == null;
        AdeAddStepButton.Content = queued == null ? _addCaption : UxText.Get("UxCode_Workbench_NodeUpdateStep");
        AdeAddStepButton.IsEnabled = TaskIsCurrent() && changed && queued != _preview && DraftIssue(_preview!) == null;
        NodeRemoveStep.Visibility = queued != null ? Visibility.Visible : Visibility.Collapsed;
        NodeGoTarget.Visibility = TaskIsCurrent() && _taskOrigin != SelectedNode && _taskOrigin != null
            && _nodeById.ContainsKey(_taskOrigin.NodeId) ? Visibility.Visible : Visibility.Collapsed;
        AdeRollbackButton.IsEnabled = _adeHistory.Count > 0;
        NodeEndTask.IsEnabled = _adeTask != null;
        var hint = _taskOrigin == null ? issue ?? (changed && _preview != null
            ? UxText.Format("UxCode_Workbench_NodeTask", TargetName(_preview.Node)) : UxText.Get("UxCode_Workbench_NodeUpdated"))
            : _stepMode ? UxText.Format("UxCode_Workbench_NodeStepCount", _adeTaskSteps.Count)
            : UxText.Format("UxCode_Workbench_NodeTask", TargetName(_taskOrigin));
        if (_taskOrigin != null && issue != null) hint += Environment.NewLine + issue;
        if (_stepMode && changed && queued == null)
            hint += Environment.NewLine + UxText.Get("UxCode_Workbench_NodeNotQueued");
        if (queued != null && queued == _preview && issue == null)
            hint += Environment.NewLine + UxText.Get("UxCode_Workbench_NodeQueued");
        NodeTaskTarget.Text = hint;
    }

    private void OnGoTarget(object sender, RoutedEventArgs e)
    {
        if (!TaskIsCurrent() || _taskOrigin == null || !_nodeById.ContainsKey(_taskOrigin.NodeId)) return;
        VisitNode(_taskOrigin.NodeId);
        NodePreview.Focus(FocusState.Programmatic);
    }

    private void OnRemoveStep(object sender, RoutedEventArgs e)
    {
        if (_reviewing || SelectedNode is not { } node || _adeTask == null) return;
        if (_adeTaskSteps.RemoveAll(step => step.Node.NodeId == node.NodeId) == 0) return;
        _stepReports.Remove(node.NodeId);
        RefreshStepList();
        AdeDiffText.Text = "";
        AdeStatus.Text = UxText.Format("UxCode_Workbench_NodeStepRemoved", TargetName(node));
    }

    private void RefreshStepList()
    {
        if (_adeTask != null)
        {
            var task = new WorkbenchAdeTask(_adeTask.Id, _adeTask.NodeId, _adeTask.NodeType);
            foreach (var step in _adeTaskSteps)
                if (step.Node.NodeId != task.NodeId) task.AddStep(step.Node.NodeId);
            _adeTask = task;
        }
        AdeTaskList.Items.Clear();
        foreach (var item in _adeTaskSteps)
        {
            var label = TargetName(item.Node);
            if (_stepReports.TryGetValue(item.Node.NodeId, out var report) && !report.Outcome.Ok && report.Draft == item)
                label += Environment.NewLine + UxText.Get("UxCode_Workbench_NodeFailed") + " · " + report.Outcome.Message;
            AddStepRow(item, label);
        }
        foreach (var done in _stepReports.Values.Where(r => r.Outcome.Ok))
            AddStepRow(done.Draft, UxText.Get("UxCode_Workbench_NodeDone") + " · " + TargetName(done.Draft.Node));
        AdeApplyButton.Content = _adeTaskSteps.Any(d => _stepReports.TryGetValue(d.Node.NodeId, out var r) && !r.Outcome.Ok)
            ? UxText.Get("UxCode_Workbench_NodeRetry") : _applyCaption;
        UpdateTaskControls();
    }

    private void AddStepRow(AdeNodeDraft draft, string text)
    {
        var item = new ListViewItem { Tag = draft, Content = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap } };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(item, text);
        AdeTaskList.Items.Add(item);
        AdeTaskList.Visibility = Visibility.Visible;
    }

    private void OnStepSelected(object sender, SelectionChangedEventArgs e)
    {
        if (AdeTaskList.SelectedItem is not ListViewItem { Tag: AdeNodeDraft step }) return;
        if (_nodeById.ContainsKey(step.Node.NodeId)) VisitNode(step.Node.NodeId);
        var description = TargetName(step.Node);
        if (_stepReports.TryGetValue(step.Node.NodeId, out var report) && report.Draft == step)
            description += Environment.NewLine + (report.Outcome.Ok ? UxText.Get("UxCode_Workbench_NodeDone") : report.Outcome.Message);
        else if (_nodeDrafts.GetValueOrDefault(step.Node.NodeId) != step)
            description += Environment.NewLine + UxText.Get("UxCode_Workbench_NodeStepChanged");
        AdeDiffText.Text = description + Environment.NewLine + WorkbenchCodeOps.DiffLines(step.Before, step.Text);
        AdeTaskList.SelectedIndex = -1;
        AdeDiffText.StartBringIntoView();
    }

    private async Task ReviewTaskAsync()
    {
        _reviewing = true;
        try
        {
            var task = _adeTask;
            var documentId = SelectedDocId;
            var graph = _adeGraphDigest;
            var queued = _adeTaskSteps.ToArray();
            var single = _preview;
            var steps = queued.Length != 0 ? queued : new[] { single! };
            var panel = new StackPanel { Spacing = 8 };
            var hint = steps.Length == 1 ? UxText.Get("UxCode_Workbench_NodeReviewOne") : UxText.Get("UxCode_Workbench_NodeReviewHint");
            panel.Children.Add(new TextBlock { Text = hint, TextWrapping = TextWrapping.Wrap });
            foreach (var step in steps)
            {
                var document = _documents.FirstOrDefault(d => d.Id == step.Document)?.Name ?? step.Document;
                panel.Children.Add(new TextBlock { Text = document + " / " + TargetName(step.Node),
                    TextWrapping = TextWrapping.Wrap, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
                panel.Children.Add(new TextBlock { Text = WorkbenchCodeOps.DiffLines(step.Before, step.Text),
                    TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true });
            }
            var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Workbench_NodeReview"),
                Content = new ScrollViewer { Content = panel, MaxHeight = 380 },
                PrimaryButtonText = UxText.Get("UxCode_Workbench_NodeApply"),
                CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"), DefaultButton = ContentDialogButton.Close };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary || !IsLoaded || NodeWorkspace.Visibility != Visibility.Visible) return;
            if (task != _adeTask || documentId != SelectedDocId || graph != _adeGraphDigest
                || !queued.SequenceEqual(_adeTaskSteps) || (queued.Length == 0 && single != _preview))
            {
                AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeConflict");
                return;
            }
            if (ReviewIssue() is { } issue) { AdeStatus.Text = issue; return; }
            // A one-off edit has no task or trace until the user approves its exact diff.
            if (task == null)
            {
                if (single == null || queued.Length != 0 || SelectedNode is not { } node) return;
                CreateNodeTask(node);
                if (_adeTask == null) return;
            }
            if (!CheckTask()) return;
            if (queued.Length > 0) ApplyAdeTaskSteps();
            else ApplyAdeSelectedNode();
        }
        catch (Exception ex) { AdeStatus.Text = ex.Message; }
        finally { _reviewing = false; }
    }

    private void OnEndTask(object sender, RoutedEventArgs e)
    {
        if (_reviewing) return;
        _stepReports.Clear();
        AdeTaskList.Items.Clear();
        FinishTask();
    }

    private void FinishTask()
    {
        _stepMode = false;
        _adeTask = null;
        _taskOrigin = null;
        _taskDocument = _adeTaskGraphDigest = null;
        _adeTaskSteps.Clear();
        if (SelectedDocId != null) OnDocSelected(this, null!);
        else RefreshFormalModule();
        UpdateTaskControls();
    }
}
