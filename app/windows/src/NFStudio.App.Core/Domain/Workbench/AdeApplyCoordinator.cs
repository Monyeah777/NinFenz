using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-04：ADE 任务/补丁 trace 的原子落盘（dataHome/ade/{kind}/{id}.json）。</summary>
public static class AdeTraceStore
{
    public static string Write(string dataHome, string kind, string id, string text)
    {
        var dir = Path.Combine(dataHome, "ade", kind);
        Directory.CreateDirectory(dir);
        var path = Path.Combine(dir, id + ".json");
        AtomicFile.WriteAllText(path, text);
        return path;
    }
}

/// <summary>A-04：一次 ADE 写操作的统一结果：Ok/Message/Diff 由页面直接展示；Rollback 为 null 表示没有写成功。</summary>
public sealed class AdeApplyOutcome
{
    public bool Ok { get; private init; }
    public string Message { get; private init; } = "";
    public AdeRollbackEntry? Rollback { get; private init; }
    public bool RefreshDocument { get; private init; }
    public bool SaveSession { get; private init; }
    public string Diff => Rollback?.Diff ?? "";

    public static AdeApplyOutcome Reject(string message) => new() { Ok = false, Message = message };

    public static AdeApplyOutcome Applied(AdeRollbackEntry rollback, string message, bool refreshDocument, bool saveSession) =>
        new() { Ok = true, Message = message, Rollback = rollback, RefreshDocument = refreshDocument, SaveSession = saveSession };
}

/// <summary>A-04：选节点写操作的纯数据输入（页面 UI 状态快照）。</summary>
public sealed class AdeApplyRequest
{
    public string NodeId { get; init; } = "";
    public string NodeType { get; init; } = "";
    public string NodeRef { get; init; } = "";
    public string NodeDigest { get; init; } = "";
    public string? ExpectedText { get; init; }
    public string? ExpectedKind { get; init; }
    public string Text { get; init; } = "";
    public string? DocumentId { get; init; }
    public IReadOnlyList<WorkbenchBlockView> Blocks { get; init; } = Array.Empty<WorkbenchBlockView>();
    public string? TaskId { get; init; }
    public string? GraphDigest { get; init; }
    public string DataHome { get; init; } = "";
    /// <summary>本次 push 后回滚栈深度（仅用于状态文案）。</summary>
    public int RollbackCount { get; init; }
    /// <summary>测试可注入固定 patch id；生产留空由当前时钟生成。</summary>
    public string? PatchId { get; init; }
}

/// <summary>A-04：一次写调用结果的最小形状（由 CoreResponse 的 Ok/Error 映射而来）。</summary>
public sealed record AdeApplyResponse(bool Ok, string? ErrorCode = null, string? ErrorMessage = null);

/// <summary>A-04：ADE 写路径需要的 IADE 服务面；页面用 ServiceGraph 适配，App.Core.Tests 用 Fake。</summary>
public interface IAdeApplyGateway
{
    IReadOnlyList<WorkbenchClaimView> Claims();
    IReadOnlyList<WorkbenchAnnotationView> Annotations(string documentId);
    AdeApplyResponse ClaimUpdate(string id, string text);
    AdeApplyResponse UpdateAnnotation(string id, string text, string kind);
    AdeApplyResponse UpdateBlock(string documentId, string blockId, string text);
}

/// <summary>A-04：ADE 选节点写入的协调器。原 WorkbenchPage.ApplyAdeSelectedNode 的 claim/annotation/block/artifact
/// 分支、回滚条目、状态文案与 patch trace/digest 构造整体搬到这里；页面只负责 UI 选择与把 Outcome 落到控件/栈。</summary>
public static class AdeApplyCoordinator
{
    public static string UnsupportedMessage => CoreUxText.Get("UxCode_Workbench_DomainAdeUnsupported");

    public static AdeApplyOutcome TryApply(AdeApplyRequest request, IAdeApplyGateway gateway)
    {
        switch (request.NodeType)
        {
            case "artifact":
            case "code":
            case "dataset":
                return ApplyArtifact(request);
            case "claim":
                return ApplyClaim(request, gateway);
            case "annotation":
                return ApplyAnnotation(request, gateway);
            case "block":
                return ApplyBlock(request, gateway);
            default:
                return AdeApplyOutcome.Reject(UnsupportedMessage);
        }
    }

    private static string ErrorMessage(string prefix, AdeApplyResponse response) =>
        prefix + response.ErrorCode + " " + response.ErrorMessage;

    private static AdeApplyOutcome ApplyArtifact(AdeApplyRequest request)
    {
        var applied = AdeArtifactApplier.Apply(request.DataHome, request.NodeType, request.NodeRef, request.Text, request.ExpectedText);
        if (!applied.Ok) return AdeApplyOutcome.Reject(applied.Message);
        var entry = new AdeRollbackEntry("artifact", applied.Before, null, null, applied.Path, applied.Diff).Bind(request.DocumentId, request.Text);
        var message = CoreUxText.Format("UxCode_Workbench_DomainAdeArtifactPatchAppliedFormat", request.NodeType, applied.Path, request.RollbackCount);
        return AdeApplyOutcome.Applied(entry, message, refreshDocument: false, saveSession: true);
    }

    private static AdeApplyOutcome ApplyClaim(AdeApplyRequest request, IAdeApplyGateway gateway)
    {
        var target = gateway.Claims().FirstOrDefault(c => c.Id == request.NodeRef);
        var oldText = target?.Text;
        if (oldText is null) return AdeApplyOutcome.Reject(CoreUxText.Get("UxCode_Workbench_DomainAdeClaimNotFound"));
        if (request.ExpectedText is { } before && oldText != before) return Conflict();
        var response = gateway.ClaimUpdate(request.NodeRef, request.Text);
        if (!response.Ok) return AdeApplyOutcome.Reject(ErrorMessage(CoreUxText.Get("UxCode_Workbench_DomainAdeClaimApplyFailedPrefix"), response));
        var diff = WorkbenchCodeOps.DiffLines(oldText, request.Text);
        var entry = new AdeRollbackEntry("claim", oldText, null, request.NodeRef, null, diff).Bind(request.DocumentId, request.Text);
        var message = CoreUxText.Format("UxCode_Workbench_DomainAdeClaimPatchAppliedFormat", request.NodeRef, request.RollbackCount);
        return AdeApplyOutcome.Applied(entry, message, refreshDocument: true, saveSession: false);
    }

    private static AdeApplyOutcome ApplyAnnotation(AdeApplyRequest request, IAdeApplyGateway gateway)
    {
        if (request.DocumentId is null) return AdeApplyOutcome.Reject(CoreUxText.Get("UxCode_Workbench_DomainAdeSelectDocumentFirst"));
        var target = gateway.Annotations(request.DocumentId).FirstOrDefault(a => a.Id == request.NodeRef);
        if (request.ExpectedText is { } before && (target?.Text != before || target.Kind != request.ExpectedKind)) return Conflict();
        var oldText = target?.Text ?? "";
        var kind = target?.Kind ?? "evidence";
        var response = gateway.UpdateAnnotation(request.NodeRef, request.Text, kind);
        if (!response.Ok) return AdeApplyOutcome.Reject(ErrorMessage(CoreUxText.Get("UxCode_Workbench_DomainAdeAnnotationApplyFailedPrefix"), response));
        var diff = WorkbenchCodeOps.DiffLines(oldText, request.Text);
        var entry = new AdeRollbackEntry("annotation", oldText, kind, request.NodeRef, null, diff).Bind(request.DocumentId, request.Text);
        var message = CoreUxText.Format("UxCode_Workbench_DomainAdeAnnotationPatchAppliedFormat", request.NodeRef, request.RollbackCount);
        return AdeApplyOutcome.Applied(entry, message, refreshDocument: true, saveSession: false);
    }

    private static AdeApplyOutcome Conflict() => AdeApplyOutcome.Reject(CoreUxText.Get("UxCode_Workbench_NodeConflict"));

    private static AdeApplyOutcome ApplyBlock(AdeApplyRequest request, IAdeApplyGateway gateway)
    {
        var documentId = request.DocumentId;
        if (documentId is null) return AdeApplyOutcome.Reject(CoreUxText.Get("UxCode_Workbench_DomainAdeSelectDocumentFirst"));
        var beforeText = request.Blocks.FirstOrDefault(b => b.Id == request.NodeRef)?.Text;
        if (beforeText is null) return AdeApplyOutcome.Reject(CoreUxText.Get("UxCode_Workbench_DomainAdeBlockNotFound"));
        if (request.ExpectedText is { } expected && beforeText != expected) return Conflict();
        var taskId = request.TaskId;
        if (taskId is null) return AdeApplyOutcome.Reject(CoreUxText.Get("UxCode_Workbench_DomainAdeTaskIdRequired"));
        // Ticks 的十六进制当前只有 15 位，原页面的 [..16] 会抛 ArgumentOutOfRangeException；补零到固定 16 位再取。
        var patchId = request.PatchId ?? "pt_" + DateTime.UtcNow.Ticks.ToString("x").PadLeft(16, '0');
        var patch = new WorkbenchAdePatch(
            patchId, taskId, request.GraphDigest ?? new string('0', 64), request.NodeId, request.Text, request.NodeDigest);
        var digest = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(WorkbenchJsonBoundary.AdePatchCompact(patch)))).ToLowerInvariant();
        var patchPath = AdeTraceStore.Write(request.DataHome, "patches", patchId, WorkbenchJsonBoundary.AdePatchJson(patch, digest));
        var response = gateway.UpdateBlock(documentId, request.NodeRef, request.Text);
        if (!response.Ok) return AdeApplyOutcome.Reject(ErrorMessage(CoreUxText.Get("UxCode_Workbench_DomainAdeApplyFailedPrefix"), response));
        var diff = WorkbenchCodeOps.DiffLines(beforeText, request.Text);
        var entry = new AdeRollbackEntry("block", beforeText, request.NodeRef, null, null, diff).Bind(request.DocumentId, request.Text);
        var message = CoreUxText.Format("UxCode_Workbench_DomainAdeBlockPatchAppliedFormat", request.NodeRef, request.RollbackCount, patchPath);
        return AdeApplyOutcome.Applied(entry, message, refreshDocument: true, saveSession: false);
    }
}
