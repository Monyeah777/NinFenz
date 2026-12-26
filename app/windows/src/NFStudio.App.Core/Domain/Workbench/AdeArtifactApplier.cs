using System.IO;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-04：artifact/code/dataset 节点的写盘结果（Before/Diff 可直接进回滚栈）。</summary>
public sealed class AdeArtifactApplyResult
{
    public bool Ok { get; init; }
    public string Message { get; init; } = "";
    public string Path { get; init; } = "";
    public string Before { get; init; } = "";
    public string Diff { get; init; } = "";
}

/// <summary>A-04：ADE artifact 节点的原子写 + diff。从 WorkbenchPage.ApplyAdeSelectedNode 搬出的实质逻辑，
/// 只依赖文件系统/AtomicFile/WorkbenchCodeOps，可脱离 UI 与核心服务测试。</summary>
public static class AdeArtifactApplier
{
    public static AdeArtifactApplyResult Apply(string dataHome, string nodeType, string reference, string text)
    {
        var path = AdePathPolicy.ResolveWritableRef(dataHome, reference);
        if (path is null)
        {
            return new AdeArtifactApplyResult
            {
                Ok = false,
                Message = CoreUxText.Format("UxCode_Workbench_DomainAdeArtifactPathInvalidFormat", nodeType),
            };
        }
        var before = File.ReadAllText(path);
        AtomicFile.WriteAllText(path, text);
        return new AdeArtifactApplyResult
        {
            Ok = true,
            Path = path,
            Before = before,
            Diff = WorkbenchCodeOps.DiffLines(before, text),
        };
    }
}
