using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;
using System.Security.Cryptography;
using System.Text;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private static string SaveAdeTrace(string kind, string id, string indentedJson)
    {
        var dir = Path.Combine(HomePaths.DataHome(), "ade", kind);
        Directory.CreateDirectory(dir);
        var path = Path.Combine(dir, id + ".json");
        AtomicFile.WriteAllText(path, indentedJson);
        return path;
    }

    private void OnAdeTask(object sender, RoutedEventArgs e)
    {
        if (AdeGraphList.SelectedIndex < 0 && _adeView.Count > 0) AdeGraphList.SelectedIndex = 0;
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = "先选 ADE 节点"; return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        var taskId = "at_" + DateTime.UtcNow.Ticks.ToString("x")[..16];
        var task = new WorkbenchAdeTask(taskId, node.NodeId, node.Type);
        _adeTask = task;
        _adeTaskSteps.Clear();
        AdeTaskList.Items.Clear();
        _adeTaskGraphDigest = _adeGraphDigest;
        var taskPath = SaveAdeTrace("tasks", taskId, WorkbenchJsonBoundary.AdeTaskJson(task));
        AdeStatus.Text = "ADE 任务 " + taskId + " · " + node.Type + " · 待应用 · " + taskPath;
    }

    private void OnAdeAddTaskStep(object sender, RoutedEventArgs e)
    {
        if (_adeTask is null) { AdeStatus.Text = "先生成 ADE 任务"; return; }
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = "先选 ADE 节点"; return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        var step = new AdeTaskStep(node.NodeId, node.Type, node.Ref, BlockText.Text, SelectedDocId);
        _adeTaskSteps.Add(step);
        AdeTaskList.Items.Add($"{_adeTaskSteps.Count}. {node.Type} · {node.Ref}");
        _adeTask.AddStep(node.NodeId);
        AdeStatus.Text = $"已加入任务步骤 {_adeTaskSteps.Count}；应用任务将按顺序执行";
    }

    private void OnAdeApply(object sender, RoutedEventArgs e)
    {
        if (_adeTask is null) { AdeStatus.Text = "先生成 ADE 任务"; return; }
        if (_adeTaskGraphDigest is not null && _adeTaskGraphDigest != _adeGraphDigest)
        {
            AdeStatus.Text = "ADE 任务已 stale（图 revision 变化）；请重新生成任务";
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
                var path = Path.GetFullPath(step.Ref);
                var root = Path.GetFullPath(HomePaths.DataHome());
                if (!NFStudio.App.Core.DataRootPath.IsInside(root, path) || !File.Exists(path)) continue;
                var before = File.ReadAllText(path);
                AtomicFile.WriteAllText(path, step.Text);
                var diff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(before, step.Text);
                _adeHistory.Push(new AdeRollback("artifact", before, null, null, path, diff));
                diffs.AppendLine(diff);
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
        AdeStatus.Text = $"多步任务已应用 {applied}/{_adeTaskSteps.Count} · 回滚栈 {_adeHistory.Count}";
        _adeTaskSteps.Clear();
        AdeTaskList.Items.Clear();
        OnDocSelected(this, null!);
        return;
    }

    private void ApplyAdeSelectedNode()
    {
        if (_adeTask is null) { AdeStatus.Text = "先生成 ADE 任务"; return; }
        if (AdeGraphList.SelectedIndex < 0 && _adeView.Count > 0) AdeGraphList.SelectedIndex = 0;
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = "先选 ADE 节点"; return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        if (node.Type is "artifact" or "code" or "dataset")
        {
            var path = Path.GetFullPath(node.Ref);
            var root = Path.GetFullPath(HomePaths.DataHome());
            if (!NFStudio.App.Core.DataRootPath.IsInside(root, path) || !File.Exists(path))
            {
                AdeStatus.Text = node.Type + " 路径不在 NFStudio 数据目录或文件不存在";
                return;
            }
            var beforeArtifact = File.ReadAllText(path);
            AtomicFile.WriteAllText(path, BlockText.Text);
            var artifactDiff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(beforeArtifact, BlockText.Text);
            _adeHistory.Push(new AdeRollback("artifact", beforeArtifact, null, null, path, artifactDiff));
            AdeDiffText.Text = artifactDiff;
            AdeStatus.Text = $"{node.Type} patch 已应用：{path} · 可回滚（{_adeHistory.Count}）";
            SaveSession();
            return;
        }
        if (node.Type == "claim")
        {
            var claim = WorkbenchViewParser.Claims(_svc.IadeWorkspace.Require().ClaimList());
            var target = claim.FirstOrDefault(c => c.Id == node.Ref);
            var oldText = target?.Text;
            if (oldText is null) { AdeStatus.Text = "找不到 claim"; return; }
            var claimResponse = _svc.IadeWorkspace.Require().ClaimUpdate(node.Ref, text: BlockText.Text);
            if (!claimResponse.Ok) { AdeStatus.Text = "claim apply 失败：" + claimResponse.Error?.Code + " " + claimResponse.Error?.Message; return; }
            var claimDiff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(oldText, BlockText.Text);
            _adeHistory.Push(new AdeRollback("claim", oldText, null, node.Ref, null, claimDiff));
            AdeDiffText.Text = claimDiff;
            AdeStatus.Text = $"claim patch 已应用：{node.Ref} · 可回滚（{_adeHistory.Count}）";
            OnDocSelected(this, null!);
            return;
        }
        if (node.Type == "annotation")
        {
            var annotationDoc = SelectedDocId;
            if (annotationDoc is null) { AdeStatus.Text = "先选文档"; return; }
            var annotations = WorkbenchViewParser.Annotations(_svc.IadeWorkspace.Require().Annotations(annotationDoc));
            var target = annotations.FirstOrDefault(a => a.Id == node.Ref);
            var oldText = target?.Text ?? "";
            var kind = target?.Kind ?? "evidence";
            var annotationResponse = _svc.IadeWorkspace.Require().UpdateAnnotation(node.Ref, BlockText.Text, kind);
            if (!annotationResponse.Ok) { AdeStatus.Text = "annotation apply 失败：" + annotationResponse.Error?.Code + " " + annotationResponse.Error?.Message; return; }
            var annotationDiff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(oldText, BlockText.Text);
            _adeHistory.Push(new AdeRollback("annotation", oldText, kind, node.Ref, null, annotationDiff));
            AdeDiffText.Text = annotationDiff;
            AdeStatus.Text = $"annotation patch 已应用：{node.Ref} · 可回滚（{_adeHistory.Count}）";
            OnDocSelected(this, null!);
            return;
        }
        if (node.Type != "block") { AdeStatus.Text = "当前只对 block/claim/annotation/artifact/code/dataset 应用 patch"; return; }
        var doc = SelectedDocId;
        if (doc is null) { AdeStatus.Text = "先选文档"; return; }
        var beforeText = _blocks.FirstOrDefault(b => b.Id == node.Ref)?.Text;
        if (beforeText is null) { AdeStatus.Text = "找不到块正文"; return; }
        var afterText = BlockText.Text;
        var taskId = _adeTask.Id;
        if (taskId is null) { AdeStatus.Text = "ADE 任务缺少 id"; return; }
        var patchId = "pt_" + DateTime.UtcNow.Ticks.ToString("x")[..16];
        var patch = new WorkbenchAdePatch(
            patchId, taskId, _adeGraphDigest ?? new string('0', 64), node.NodeId, afterText, node.Digest);
        var digest = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(WorkbenchJsonBoundary.AdePatchCompact(patch)))).ToLowerInvariant();
        var patchPath = SaveAdeTrace("patches", patchId, WorkbenchJsonBoundary.AdePatchJson(patch, digest));
        var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, node.Ref, afterText);
        if (!response.Ok) { AdeStatus.Text = "apply 失败：" + response.Error?.Code + " " + response.Error?.Message; return; }
        var blockDiff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(beforeText, afterText);
        _adeHistory.Push(new AdeRollback("block", beforeText, node.Ref, null, null, blockDiff));
        AdeDiffText.Text = blockDiff;
        AdeStatus.Text = $"patch 已应用：{node.Ref} · 可回滚（{_adeHistory.Count}） · {patchPath}";
        OnDocSelected(this, null!);
    }

    private void OnAdeRollback(object sender, RoutedEventArgs e)
    {
        if (_adeHistory.Count == 0) { AdeStatus.Text = "没有可回滚的 patch"; return; }
        var item = _adeHistory.Pop();
        if (item.Kind == "artifact" && item.ArtifactPath is not null)
        {
            AtomicFile.WriteAllText(item.ArtifactPath, item.Before);
            AdeStatus.Text = $"已回滚 artifact：{item.ArtifactPath} · 剩余 {_adeHistory.Count}";
            AdeDiffText.Text = item.Diff;
            SaveSession();
            return;
        }
        if (item.Kind == "claim" && item.ClaimId is not null)
        {
            var claimResponse = _svc.IadeWorkspace.Require().ClaimUpdate(item.ClaimId, text: item.Before);
            AdeStatus.Text = claimResponse.Ok
                ? $"已回滚 {item.ClaimId} · 剩余 {_adeHistory.Count}"
                : "回滚失败：" + claimResponse.Error?.Code;
            if (claimResponse.Ok) { AdeDiffText.Text = item.Diff; OnDocSelected(this, null!); }
            return;
        }
        if (item.Kind == "annotation" && item.ClaimId is not null)
        {
            var annotationResponse = _svc.IadeWorkspace.Require().UpdateAnnotation(item.ClaimId, item.Before, item.BlockId ?? "evidence");
            AdeStatus.Text = annotationResponse.Ok
                ? $"已回滚 {item.ClaimId} · 剩余 {_adeHistory.Count}"
                : "回滚失败：" + annotationResponse.Error?.Code;
            if (annotationResponse.Ok) { AdeDiffText.Text = item.Diff; OnDocSelected(this, null!); }
            return;
        }
        var doc = SelectedDocId;
        if (doc is null || item.BlockId is null) { AdeStatus.Text = "没有可回滚的 patch"; return; }
        var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, item.BlockId, item.Before);
        AdeStatus.Text = response.Ok
            ? $"已回滚 {item.BlockId} · 剩余 {_adeHistory.Count}"
            : "回滚失败：" + response.Error?.Code;
        if (response.Ok) { AdeDiffText.Text = item.Diff; OnDocSelected(this, null!); }
    }

}
