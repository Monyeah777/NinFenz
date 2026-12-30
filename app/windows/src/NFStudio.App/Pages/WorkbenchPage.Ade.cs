using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private static string SaveAdeTrace(string kind, string id, string indentedJson)
        => AdeTraceStore.Write(HomePaths.DataHome(), kind, id, indentedJson);

    private void OnAdeTask(object sender, RoutedEventArgs e)
    {
        if (_reviewing) return;
        if (NodeWorkspace.Visibility != Visibility.Visible) { OnToggleNodes(sender, e); return; }
        if (_adeTask != null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_NodePending"); return; }
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = UxText.Get("UxCode_Workbench_SelectAdeNodeFirst"); return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        if (!NodeEdit.IsEnabled || _preview == null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeNoChange"); return; }
        CreateNodeTask(node);
    }

    private void CreateNodeTask(AdeGraphNode node)
    {
        // Ticks 的十六进制当前只有 15 位；补零到 16 位（原 [..16] 会抛 ArgumentOutOfRangeException）。
        var taskId = "at_" + DateTime.UtcNow.Ticks.ToString("x").PadLeft(16, '0');
        var task = new WorkbenchAdeTask(taskId, node.NodeId, node.Type);
        try
        {
            var taskPath = SaveAdeTrace("tasks", taskId, WorkbenchJsonBoundary.AdeTaskJson(task));
            _adeTask = task;
            _taskOrigin = node;
            _taskDocument = _graphDocument;
            _adeTaskGraphDigest = _adeGraphDigest;
            _stepReports.Clear();
            AdeTaskList.Items.Clear();
            UpdateTaskControls();
            AdeStatus.Text = UxText.Format("UxCode_Workbench_AdeTaskCreatedFormat", node.Label, NodeTypeLabel(node), node.Ref);
            ToolTipService.SetToolTip(NodeTaskTarget, taskPath);
        }
        catch (Exception ex) { AdeStatus.Text = ex.Message; }
    }

    private void OnAdeAddTaskStep(object sender, RoutedEventArgs e)
    {
        if (_adeTask is null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeTaskNotGenerated"); return; }
        if (_reviewing || !CheckTask() || !ReadyDraft(out var step)) return;
        if (DraftIssue(step) is { } issue) { AdeStatus.Text = issue; return; }
        _stepMode = true;
        _stepReports.Remove(step.Node.NodeId);
        var index = _adeTaskSteps.FindIndex(s => s.Node.NodeId == step.Node.NodeId);
        if (index >= 0) _adeTaskSteps[index] = step;
        else _adeTaskSteps.Add(step);
        RefreshStepList();
        AdeStatus.Text = UxText.Format("UxCode_Workbench_AdeTaskStepAddedFormat", _adeTaskSteps.Count);
    }

    private void OnAdeApply(object sender, RoutedEventArgs e)
    {
        if (NodeWorkspace.Visibility != Visibility.Visible) { OnToggleNodes(sender, e); return; }
        if (_reviewing) return;
        if (ReviewIssue() is { } issue) { AdeStatus.Text = issue; return; }
        if (_adeTaskSteps.Count == 0 && !ReadyDraft(out _)) return;
        _ = ReviewTaskAsync();
    }

    private bool TaskIsCurrent() => _adeTask != null && !string.IsNullOrEmpty(_adeTaskGraphDigest)
        && _adeTaskGraphDigest == _adeGraphDigest && _taskDocument == _graphDocument && _graphDocument == SelectedDocId;

    private bool CheckTask()
    {
        if (TaskIsCurrent()) return true;
        AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeTaskStale");
        return false;
    }

    private bool CheckSingleTarget()
    {
        if (_taskOrigin == SelectedNode && SelectedNode?.NodeId == _adeTask?.NodeId) return true;
        AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeWrong");
        return false;
    }

    private bool ReadyDraft(out AdeNodeDraft draft)
    {
        draft = _preview!;
        if (draft != null && draft.Text != draft.Before && draft.Matches(SelectedNode, OwnerDocument(draft.Node), _adeGraphDigest)) return true;
        AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeNoChange");
        return false;
    }

    private void ApplyAdeTaskSteps()
    {
        var results = AdeStepRunner.Run(_adeTaskSteps, _adeEdges, step =>
        {
            var outcome = ApplyDraft(step);
            if (outcome.Rollback is { } entry) _adeHistory.Push(entry);
            return outcome;
        });
        _adeTaskSteps.Clear();
        foreach (var result in results)
        {
            var draft = result.Draft;
            _stepReports[draft.Node.NodeId] = result;
            if (!result.Outcome.Ok) _adeTaskSteps.Add(draft);
            else if (_adeButtonById.ContainsKey(draft.Node.NodeId)) PaintNode(draft.Node.NodeId, draft.Node.NodeId == _selectedNodeId, false);
        }
        RefreshStepList();
        var applied = results.Count - _adeTaskSteps.Count;
        if (applied > 0) { _svc.Workbench?.InvalidateOutput(); SaveSession(); }
        if (_adeTaskSteps.Count == 0) FinishTask();
        else ShowNodeSelection();
        AdeDiffText.Text = string.Join(Environment.NewLine, results.Select(r => r.Draft.Node.Label + Environment.NewLine +
            (r.Outcome.Ok ? r.Outcome.Diff : r.Outcome.Message)));
        AdeStatus.Text = UxText.Format("UxCode_Workbench_AdeMultiStepAppliedFormat", applied, results.Count, _adeTaskSteps.Count);
    }

    private AdeApplyOutcome ApplyDraft(AdeNodeDraft step)
    {
        var node = step.Node;
        if (DraftIssue(step) is { } issue) return AdeApplyOutcome.Reject(issue);
        var request = new AdeApplyRequest
        {
            NodeId = node.NodeId, NodeType = node.Type, NodeRef = node.Ref, NodeDigest = node.Digest,
            Text = step.Text, ExpectedText = step.Before, ExpectedKind = step.Kind, DocumentId = step.Document,
            Blocks = node.Type == "block" ? CurrentBlocks(step.Document) : Array.Empty<WorkbenchBlockView>(),
            TaskId = _adeTask?.Id, GraphDigest = _adeGraphDigest, DataHome = HomePaths.DataHome(),
            RollbackCount = _adeHistory.Count + 1,
        };
        var outcome = AdeApplyCoordinator.TryApply(request, new AdeServiceGateway(_svc));
        if (outcome.Ok) _nodeDrafts.Remove(node.NodeId);
        return outcome;
    }

    private void ApplyAdeSelectedNode()
    {
        if (!CheckSingleTarget() || !ReadyDraft(out var draft)) return;
        ShowAdeApplyOutcome(ApplyDraft(draft));
    }

    private void ShowAdeApplyOutcome(AdeApplyOutcome outcome)
    {
        AdeStatus.Text = outcome.Message;
        if (!outcome.Ok || outcome.Rollback is not { } entry) return;
        _adeHistory.Push(entry);
        _svc.Workbench?.InvalidateOutput();
        SaveSession();
        FinishTask();
        AdeDiffText.Text = outcome.Diff;
        AdeStatus.Text = outcome.Message;
    }

    /// <summary>A-04：把 ServiceGraph 的 IADE 服务面适配成 Core 协调器需要的网关（只做调用与 Ok/Error 映射）。</summary>
    private sealed class AdeServiceGateway : IAdeApplyGateway
    {
        private readonly ServiceGraph _svc;

        public AdeServiceGateway(ServiceGraph svc) => _svc = svc;

        public IReadOnlyList<WorkbenchClaimView> Claims() =>
            WorkbenchViewParser.Claims(_svc.IadeWorkspace.Require().ClaimList());

        public IReadOnlyList<WorkbenchAnnotationView> Annotations(string documentId) =>
            WorkbenchViewParser.Annotations(_svc.IadeWorkspace.Require().Annotations(documentId));

        public AdeApplyResponse ClaimUpdate(string id, string text)
        {
            var response = _svc.IadeWorkspace.Require().ClaimUpdate(id, text: text);
            return new AdeApplyResponse(response.Ok, response.Error?.Code, response.Error?.Message);
        }

        public AdeApplyResponse UpdateAnnotation(string id, string text, string kind)
        {
            var response = _svc.IadeWorkspace.Require().UpdateAnnotation(id, text, kind);
            return new AdeApplyResponse(response.Ok, response.Error?.Code, response.Error?.Message);
        }

        public AdeApplyResponse UpdateBlock(string documentId, string blockId, string text)
        {
            var response = _svc.IadeWorkspace.Require().UpdateBlock(documentId, blockId, text);
            return new AdeApplyResponse(response.Ok, response.Error?.Code, response.Error?.Message);
        }
    }

    private AdeGraphNode? RollbackTarget(AdeRollbackEntry item)
    {
        if (item.Kind == "artifact") return null;
        var reference = item.Kind == "block" ? item.BlockId : item.ClaimId;
        return _adeNodes.FirstOrDefault(node => node.Type == item.Kind && node.Ref == reference
            && OwnerDocument(node) == item.DocumentId);
    }

    private async Task<bool> ConfirmRollbackAsync(AdeRollbackEntry item)
    {
        var target = RollbackTarget(item);
        if (target != null && target == SelectedNode && _preview?.Text == _preview?.Before) return true;
        var document = _documents.FirstOrDefault(d => d.Id == item.DocumentId)?.Name ?? item.DocumentId;
        var name = target == null ? item.ArtifactPath ?? item.ClaimId ?? item.BlockId : TargetName(target);
        var panel = new StackPanel { Spacing = 10 };
        panel.Children.Add(new TextBlock { Text = UxText.Format("UxCode_Workbench_NodeRestoreTarget", document, name),
            TextWrapping = TextWrapping.Wrap });
        panel.Children.Add(new TextBlock { Text = item.Before, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true });
        var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Workbench_NodeRestoreReview"),
            Content = new ScrollViewer { Content = panel, MaxHeight = 320 },
            PrimaryButtonText = UxText.Get("UxCode_Workbench_NodeRestoreConfirm"),
            CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"), DefaultButton = ContentDialogButton.Close };
        return await dialog.ShowAsync() == ContentDialogResult.Primary && IsLoaded && _adeHistory.TryPeek(out var head)
            && ReferenceEquals(head, item);
    }

    private async void OnAdeRollback(object sender, RoutedEventArgs e)
    {
        if (_reviewing) return;
        if (NodeWorkspace.Visibility != Visibility.Visible) { OnToggleNodes(sender, e); return; }
        if (_adeHistory.Count == 0) { AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeNothingToRollback"); return; }
        var item = _adeHistory.Peek();
        _reviewing = true;
        try
        {
            if (item.Kind == "block" && item.DocumentId != null && item.BlockId != null
                && _bodyDrafts.ContainsKey((item.DocumentId, item.BlockId)))
            {
                AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeBusy");
                return;
            }
            if (!await ConfirmRollbackAsync(item)) return;
            if (!TryRestore(item))
            {
                AdeStatus.Text = UxText.Get("UxCode_Studio_RollbackConflict");
                return;
            }
            _adeHistory.Pop();
            if (_stepReports.Count != 0)
            {
                foreach (var report in _stepReports.Values.Where(r => ReferenceEquals(r.Outcome.Rollback, item)).ToArray())
                    _stepReports.Remove(report.Draft.Node.NodeId);
                RefreshStepList();
            }
            _svc.Workbench?.InvalidateOutput();
            SaveSession();
            if (item.DocumentId == SelectedDocId && SelectedDocId != null) OnDocSelected(this, null!);
            else ShowNodeSelection();
            AdeDiffText.Text = item.Diff;
            AdeStatus.Text = item.Kind == "artifact"
                ? UxText.Format("UxCode_Workbench_AdeArtifactRolledBackFormat", item.ArtifactPath, _adeHistory.Count)
                : UxText.Format("UxCode_Workbench_AdeRolledBackFormat", item.ClaimId ?? item.BlockId, _adeHistory.Count);
            UpdateTaskControls();
        }
        catch (Exception ex)
        {
            AdeStatus.Text = UxText.Get("UxCode_Workbench_RollbackFailed") + ex.Message;
            App.ReportUiException(ex, "Workbench.AdeRollback");
        }
        finally { _reviewing = false; }
    }

    private string? ReadBlock(string document, string block)
    {
        var response = _svc.IadeWorkspace.Require().Open(document);
        return response.Ok ? WorkbenchViewParser.Open(response)?.Blocks.FirstOrDefault(b => b.Id == block)?.Text : null;
    }

    private bool TryRestore(AdeRollbackEntry item)
    {
        if (item.AfterDigest is null) return false;
        if (item.Kind == "artifact" && item.ArtifactPath is not null)
        {
            var path = AdePathPolicy.ResolveWritableRef(HomePaths.DataHome(), item.ArtifactPath);
            if (path is null || !item.Matches(File.ReadAllText(path))) return false;
            AtomicFile.WriteAllText(path, item.Before);
            return true;
        }
        var gateway = new AdeServiceGateway(_svc);
        if (item.Kind == "claim" && item.ClaimId is { } claim)
            return item.Matches(gateway.Claims().FirstOrDefault(c => c.Id == claim)?.Text)
                && gateway.ClaimUpdate(claim, item.Before).Ok;
        if (item.DocumentId is not { } doc) return false;
        if (item.Kind == "annotation" && item.ClaimId is { } annotation)
        {
            var current = gateway.Annotations(doc).FirstOrDefault(a => a.Id == annotation);
            return current is not null && current.Kind == item.BlockId && item.Matches(current.Text)
                && gateway.UpdateAnnotation(annotation, item.Before, item.BlockId ?? "evidence").Ok;
        }
        return item.Kind == "block" && item.BlockId is { } block && item.Matches(ReadBlock(doc, block))
            && gateway.UpdateBlock(doc, block, item.Before).Ok;
    }

    /// <summary>恢复共享工作台会话：先刷新到磁盘基线并清掉本地回滚栈，再应用对方的会话。</summary>
    private void RestoreSession()
    {
        var session = SessionFlow.Load();
        _lastRunDir = session.LastRunDir;
        _adeHistory.Clear();
        foreach (var entry in Enumerable.Reverse(session.Rollback))
            _adeHistory.Push(entry);
        if (_adeHistory.Count > 0)
            AdeStatus.Text = UxText.Format("UxCode_Workbench_RollbackRestored", _adeHistory.Count);
        if (!string.IsNullOrWhiteSpace(session.DocumentId))
            SelectDocById(session.DocumentId);
        var hadSession = !string.IsNullOrWhiteSpace(session.DocumentId)
            || !string.IsNullOrWhiteSpace(session.LastRunDir)
            || _adeHistory.Count > 0;
        if (hadSession)
            SetStatus(UxText.Get("UxCode_Workbench_SessionRestoredHint"));
    }

    /// <summary>会话被另一窗口改动时显式询问：重新载入采用对方版本 / 保留本地才覆盖；关闭则继续待决不写。</summary>
    private async Task ShowSessionConflictAsync()
    {
        if (_sessionConflictPrompting) return;
        _sessionConflictPrompting = true;
        try
        {
            while (SessionFlow.HasConflict)
            {
                var dialog = new ContentDialog
                {
                    Title = UxText.Get("UxCode_Workbench_SessionConflictTitle"),
                    Content = UxText.Get("UxCode_Workbench_SessionConflictContent"),
                    PrimaryButtonText = UxText.Get("UxCode_Workbench_SessionConflictReload"),
                    SecondaryButtonText = UxText.Get("UxCode_Workbench_SessionConflictKeepLocal"),
                    CloseButtonText = UxText.Get("UxCode_Workbench_SessionConflictCancel"),
                    // Enter must not silently discard local session changes.
                    DefaultButton = ContentDialogButton.Close,
                    XamlRoot = XamlRoot,
                };
                var choice = await dialog.ShowAsync();
                if (choice == ContentDialogResult.Primary)
                {
                    RestoreSession();
                    SetStatus(UxText.Get("UxCode_Workbench_SessionConflictReloaded"));
                    return;
                }
                if (choice != ContentDialogResult.Secondary)
                {
                    SetStatus(UxText.Get("UxCode_Workbench_SessionConflictPending"));
                    return;
                }
                if (SessionFlow.KeepLocal())
                {
                    SetStatus(UxText.Get("UxCode_Workbench_SessionConflictLocalKept"));
                    return;
                }
                SetStatus(UxText.Get("UxCode_Workbench_SessionConflictRetry"));
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "ShowSessionConflictAsync"); }
        finally { _sessionConflictPrompting = false; }
    }
}
