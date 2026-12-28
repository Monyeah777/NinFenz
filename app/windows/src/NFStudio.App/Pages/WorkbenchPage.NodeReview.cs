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

    private void UpdateTaskControls()
    {
        _applyCaption ??= AdeApplyButton.Content;
        if (_adeTask == null) AdeApplyButton.Content = _applyCaption;
        var changed = _preview is { } d && d.Text != d.Before;
        var single = _adeTaskSteps.Count == 0;
        var current = _taskOrigin != null && _taskOrigin == SelectedNode;
        var taskVisible = _adeTask != null || !NodePreview.IsReadOnly;
        NodeTaskActions.Visibility = NodeTaskTarget.Visibility = taskVisible ? Visibility.Visible : Visibility.Collapsed;
        NodeTaskRecovery.Visibility = _adeTask != null || _adeHistory.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        NodeEndTask.Visibility = _adeTask != null ? Visibility.Visible : Visibility.Collapsed;
        AdeTaskList.Visibility = AdeTaskList.Items.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        AdeTaskButton.Visibility = _adeTask == null ? Visibility.Visible : Visibility.Collapsed;
        AdeAddStepButton.Visibility = AdeApplyButton.Visibility = _adeTask != null ? Visibility.Visible : Visibility.Collapsed;
        AdeTaskButton.IsEnabled = _adeTask == null && NodeEdit.IsEnabled;
        AdeApplyButton.IsEnabled = _adeTask != null && (!single || (current && changed));
        AdeAddStepButton.IsEnabled = _adeTask != null && changed;
        AdeRollbackButton.IsEnabled = _adeHistory.Count > 0;
        NodeEndTask.IsEnabled = _adeTask != null;
        var hint = _taskOrigin == null ? UxText.Get("UxCode_Workbench_NodeUpdated")
            : UxText.Format("UxCode_Workbench_NodeTask", _taskOrigin.Label + " · " + _taskOrigin.Ref, _adeTaskSteps.Count);
        if (_taskOrigin != null && single && !current) hint += Environment.NewLine + UxText.Get("UxCode_Workbench_NodeWrong");
        if (_adeTaskSteps.Any(s => s.Node.NodeId == _selectedNodeId)) hint += Environment.NewLine + UxText.Get("UxCode_Workbench_NodeQueued");
        NodeTaskTarget.Text = hint;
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
        AdeDiffText.Text = step.Node.Ref + Environment.NewLine + WorkbenchCodeOps.DiffLines(step.Before, step.Text);
    }

    private async Task ReviewTaskAsync()
    {
        _reviewing = true;
        try
        {
            var task = _adeTask;
            var queued = _adeTaskSteps.ToArray();
            var single = _preview;
            var steps = queued.Length != 0 ? queued : new[] { single! };
            var panel = new StackPanel { Spacing = 8 };
            panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Workbench_NodeReviewHint"), TextWrapping = TextWrapping.Wrap });
            foreach (var step in steps)
            {
                panel.Children.Add(new TextBlock { Text = step.Node.Label + " · " + step.Document + " / " + step.Node.Ref,
                    TextWrapping = TextWrapping.Wrap, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
                panel.Children.Add(new TextBlock { Text = WorkbenchCodeOps.DiffLines(step.Before, step.Text),
                    TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true });
            }
            var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Workbench_NodeReview"),
                Content = new ScrollViewer { Content = panel, MaxHeight = 380 },
                PrimaryButtonText = UxText.Get("UxCode_Workbench_NodeApply"),
                CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"), DefaultButton = ContentDialogButton.Close };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary || !IsLoaded || !CheckTask()) return;
            if (task != _adeTask || !queued.SequenceEqual(_adeTaskSteps) || (queued.Length == 0 && single != _preview))
            {
                AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeConflict");
                return;
            }
            if (queued.Length > 0) ApplyAdeTaskSteps();
            else ApplyAdeSelectedNode();
        }
        catch (Exception ex) { AdeStatus.Text = ex.Message; }
        finally { _reviewing = false; }
    }

    private void OnEndTask(object sender, RoutedEventArgs e)
    {
        AdeTaskList.Items.Clear();
        FinishTask();
    }

    private void FinishTask()
    {
        _adeTask = null;
        _taskOrigin = null;
        _taskDocument = _adeTaskGraphDigest = null;
        _adeTaskSteps.Clear();
        if (SelectedDocId != null) OnDocSelected(this, null!);
        else RefreshFormalModule();
        UpdateTaskControls();
    }
}
