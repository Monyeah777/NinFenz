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
        if (AdeGraphList.SelectedIndex < 0 && _adeView.Count > 0) AdeGraphList.SelectedIndex = 0;
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = UxText.Get("UxCode_Workbench_SelectAdeNodeFirst"); return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        // Ticks 的十六进制当前只有 15 位；补零到 16 位（原 [..16] 会抛 ArgumentOutOfRangeException）。
        var taskId = "at_" + DateTime.UtcNow.Ticks.ToString("x").PadLeft(16, '0');
        var task = new WorkbenchAdeTask(taskId, node.NodeId, node.Type);
        _adeTask = task;
        _adeTaskSteps.Clear();
        AdeTaskList.Items.Clear();
        _adeTaskGraphDigest = _adeGraphDigest;
        var taskPath = SaveAdeTrace("tasks", taskId, WorkbenchJsonBoundary.AdeTaskJson(task));
        AdeStatus.Text = UxText.Format("UxCode_Workbench_AdeTaskCreatedFormat", taskId, node.Type, taskPath);
    }

    private void OnAdeAddTaskStep(object sender, RoutedEventArgs e)
    {
        if (_adeTask is null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeTaskNotGenerated"); return; }
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = UxText.Get("UxCode_Workbench_SelectAdeNodeFirst"); return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        var step = new AdeTaskStep(node.NodeId, node.Type, node.Ref, BlockText.Text, SelectedDocId);
        _adeTaskSteps.Add(step);
        AdeTaskList.Items.Add($"{_adeTaskSteps.Count}. {node.Type} · {node.Ref}");
        _adeTask.AddStep(node.NodeId);
        AdeStatus.Text = UxText.Format("UxCode_Workbench_AdeTaskStepAddedFormat", _adeTaskSteps.Count);
    }

    private void OnAdeApply(object sender, RoutedEventArgs e)
    {
        if (_adeTask is null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeTaskNotGenerated"); return; }
        if (_adeTaskGraphDigest is not null && _adeTaskGraphDigest != _adeGraphDigest)
        {
            AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeTaskStale");
            _adeTask = null;
            _adeTaskGraphDigest = null;
            return;
        }
        if (_adeTaskSteps.Count > 0)
        {
            ApplyAdeTaskSteps();
            return;
        }
        ApplyAdeSelectedNode();
    }

    private void ApplyAdeTaskSteps()
    {
        var diffs = new System.Text.StringBuilder();
        var applied = 0;
        foreach (var step in _adeTaskSteps)
        {
            if (step.Type is "artifact" or "code" or "dataset")
            {
                var artifact = AdeArtifactApplier.Apply(HomePaths.DataHome(), step.Type, step.Ref, step.Text);
                if (!artifact.Ok) continue;
                _adeHistory.Push(new AdeRollback("artifact", artifact.Before, null, null, artifact.Path, artifact.Diff));
                diffs.AppendLine(artifact.Diff);
                applied++;
            }
            else if (step.Type == "claim")
            {
                var claims = WorkbenchViewParser.Claims(_svc.IadeWorkspace.Require().ClaimList());
                var target = claims.FirstOrDefault(c => c.Id == step.Ref);
                var old = target?.Text;
                if (old is null) continue;
                if (!_svc.IadeWorkspace.Require().ClaimUpdate(step.Ref, text: step.Text).Ok) continue;
                var diff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(old, step.Text);
                _adeHistory.Push(new AdeRollback("claim", old, null, step.Ref, null, diff));
                diffs.AppendLine(diff);
                applied++;
            }
            else if (step.Type == "block" && step.DocId is not null)
            {
                var current = _blocks.FirstOrDefault(b => b.Id == step.Ref)?.Text;
                if (current is null) continue;
                if (!_svc.IadeWorkspace.Require().UpdateBlock(step.DocId, step.Ref, step.Text).Ok) continue;
                var diff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(current, step.Text);
                _adeHistory.Push(new AdeRollback("block", current, step.Ref, null, null, diff));
                diffs.AppendLine(diff);
                applied++;
            }
        }
        AdeDiffText.Text = diffs.ToString();
        AdeStatus.Text = UxText.Format("UxCode_Workbench_AdeMultiStepAppliedFormat", applied, _adeTaskSteps.Count, _adeHistory.Count);
        _adeTaskSteps.Clear();
        AdeTaskList.Items.Clear();
        OnDocSelected(this, null!);
        return;
    }

    private void ApplyAdeSelectedNode()
    {
        if (_adeTask is null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeTaskNotGenerated"); return; }
        if (AdeGraphList.SelectedIndex < 0 && _adeView.Count > 0) AdeGraphList.SelectedIndex = 0;
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = UxText.Get("UxCode_Workbench_SelectAdeNodeFirst"); return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        var request = new AdeApplyRequest
        {
            NodeId = node.NodeId,
            NodeType = node.Type,
            NodeRef = node.Ref,
            NodeDigest = node.Digest,
            Text = BlockText.Text,
            DocumentId = SelectedDocId,
            Blocks = _blocks,
            TaskId = _adeTask.Id,
            GraphDigest = _adeGraphDigest,
            DataHome = HomePaths.DataHome(),
            RollbackCount = _adeHistory.Count + 1,
        };
        ShowAdeApplyOutcome(AdeApplyCoordinator.TryApply(request, new AdeServiceGateway(_svc)));
    }

    private void ShowAdeApplyOutcome(AdeApplyOutcome outcome)
    {
        AdeStatus.Text = outcome.Message;
        if (!outcome.Ok || outcome.Rollback is not { } entry) return;
        _adeHistory.Push(new AdeRollback(entry.Kind, entry.Before, entry.BlockId, entry.ClaimId, entry.ArtifactPath, entry.Diff));
        AdeDiffText.Text = outcome.Diff;
        if (outcome.RefreshDocument) OnDocSelected(this, null!);
        if (outcome.SaveSession) SaveSession();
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

    private void OnAdeRollback(object sender, RoutedEventArgs e)
    {
        if (_adeHistory.Count == 0) { AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeNothingToRollback"); return; }
        var item = _adeHistory.Pop();
        if (item.Kind == "artifact" && item.ArtifactPath is not null)
        {
            AtomicFile.WriteAllText(item.ArtifactPath, item.Before);
            AdeStatus.Text = UxText.Format("UxCode_Workbench_AdeArtifactRolledBackFormat", item.ArtifactPath, _adeHistory.Count);
            AdeDiffText.Text = item.Diff;
            SaveSession();
            return;
        }
        if (item.Kind == "claim" && item.ClaimId is not null)
        {
            var claimResponse = _svc.IadeWorkspace.Require().ClaimUpdate(item.ClaimId, text: item.Before);
            AdeStatus.Text = claimResponse.Ok
                ? UxText.Format("UxCode_Workbench_AdeRolledBackFormat", item.ClaimId, _adeHistory.Count)
                : UxText.Get("UxCode_Workbench_RollbackFailed") + claimResponse.Error?.Code;
            if (claimResponse.Ok) { AdeDiffText.Text = item.Diff; OnDocSelected(this, null!); }
            return;
        }
        if (item.Kind == "annotation" && item.ClaimId is not null)
        {
            var annotationResponse = _svc.IadeWorkspace.Require().UpdateAnnotation(item.ClaimId, item.Before, item.BlockId ?? "evidence");
            AdeStatus.Text = annotationResponse.Ok
                ? UxText.Format("UxCode_Workbench_AdeRolledBackFormat", item.ClaimId, _adeHistory.Count)
                : UxText.Get("UxCode_Workbench_RollbackFailed") + annotationResponse.Error?.Code;
            if (annotationResponse.Ok) { AdeDiffText.Text = item.Diff; OnDocSelected(this, null!); }
            return;
        }
        var doc = SelectedDocId;
        if (doc is null || item.BlockId is null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeNothingToRollback"); return; }
        var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, item.BlockId, item.Before);
        AdeStatus.Text = response.Ok
            ? UxText.Format("UxCode_Workbench_AdeRolledBackFormat", item.BlockId, _adeHistory.Count)
            : UxText.Get("UxCode_Workbench_RollbackFailed") + response.Error?.Code;
        if (response.Ok) { AdeDiffText.Text = item.Diff; OnDocSelected(this, null!); }
    }

}
