using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.InputLock;

/// <summary>A-02：InputLockPage 的当前锁 / 比较文件句柄（旧 `_lock`、LoadLockFile 的 typed 形态）。
/// 既有 InputLockService.Save/Verify/Diff 的文档参数是旧节点对象，这里按旧页原样持有/解析文档并经隐式转换传回；
/// 旧节点类型只出现在本文件，页面、parser、views、text、VM 都不接触。</summary>
public sealed class InputLockDocument
{
    private readonly JsonObject _document;

    private InputLockDocument(JsonObject document) => _document = document;

    /// <summary>旧页只接受 JSON 对象结果（引用同一对象，服务内部自行 DeepClone）。</summary>
    public static InputLockDocument? From(CoreResponse response) =>
        response.Result is JsonObject document ? new InputLockDocument(document) : null;

    /// <summary>旧 LoadLockFile：Trim → 空返回 null → 目录拼 input-lock.json → 不存在返回 null → 解析为对象节点（非对象返回 null）。
    /// 解析异常原样外抛，由页面沿用旧的 try/catch 文案。</summary>
    public static InputLockDocument? LoadFile(string path)
    {
        var p = path.Trim();
        if (p.Length == 0) return null;
        if (Directory.Exists(p)) p = Path.Combine(p, "input-lock.json");
        if (!File.Exists(p)) return null;
        return JsonNode.Parse(File.ReadAllText(p)) as JsonObject is { } document ? new InputLockDocument(document) : null;
    }

    /// <summary>旧页把 `_lock` 原样交给 InputLockService.Save/Verify/Diff 的转换。</summary>
    public static implicit operator JsonObject(InputLockDocument document) => document._document;
}
