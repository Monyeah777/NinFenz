using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.ProtectionLock;

/// <summary>A-02：ProtectionLockPage 的请求构造 / write-back 唯一节点边界。
/// 既有 ProtectionLockService.Create(target, ...) 与 CheckChange(changes) 的签名接收 JSON 节点；
/// 这里只按旧页 BuildTarget / 检查请求原样组值，不读/不改业务字段；页面与其它 Domain 文件不接触节点类型。</summary>
public static class ProtectionLockPayloads
{
    public static ProtectionTargetPayload Target(string kind, string path, string pointer, string lineStart,
        string lineEnd, string collection, string selectorId) =>
        new(kind, path, pointer, lineStart, lineEnd, collection, selectorId);

    public static ProtectionChangesPayload Changes(string path, string before, string after) =>
        new(path, before, after);
}

public sealed class ProtectionTargetPayload
{
    private readonly string _kind;
    private readonly string _path;
    private readonly string _pointer;
    private readonly string _lineStart;
    private readonly string _lineEnd;
    private readonly string _collection;
    private readonly string _selectorId;

    internal ProtectionTargetPayload(string kind, string path, string pointer, string lineStart,
        string lineEnd, string collection, string selectorId)
    {
        _kind = kind;
        _path = path;
        _pointer = pointer;
        _lineStart = lineStart;
        _lineEnd = lineEnd;
        _collection = collection;
        _selectorId = selectorId;
    }

    /// <summary>旧 BuildTarget 的组值顺序：kind/path 恒有；field 带 Trim 后非空 pointer；block 带可解析的起止行；slot 恒有 selector 对象。</summary>
    public JsonObject Value
    {
        get
        {
            var target = new JsonObject { ["kind"] = _kind, ["path"] = _path };
            if (_kind == "field" && !string.IsNullOrWhiteSpace(_pointer)) target["pointer"] = _pointer.Trim();
            if (_kind == "block")
            {
                if (int.TryParse(_lineStart.Trim(), out var s)) target["line_start"] = s;
                if (int.TryParse(_lineEnd.Trim(), out var e2)) target["line_end"] = e2;
            }
            if (_kind == "slot")
            {
                var sel = new JsonObject();
                if (!string.IsNullOrWhiteSpace(_collection)) sel["collection"] = _collection.Trim();
                if (!string.IsNullOrWhiteSpace(_selectorId)) sel["id"] = _selectorId.Trim();
                target["selector"] = sel;
            }
            return target;
        }
    }

    public static implicit operator JsonObject(ProtectionTargetPayload payload) => payload.Value;
}

public sealed class ProtectionChangesPayload
{
    private readonly string _path;
    private readonly string _before;
    private readonly string _after;

    internal ProtectionChangesPayload(string path, string before, string after)
    {
        _path = path;
        _before = before;
        _after = after;
    }

    /// <summary>旧 OnCheck 的单条 changes 数组：path 已由页面 Trim，before/after 原样。</summary>
    public JsonArray Value =>
        new() { new JsonObject { ["path"] = _path, ["before"] = _before, ["after"] = _after } };

    public static implicit operator JsonArray(ProtectionChangesPayload payload) => payload.Value;
}
