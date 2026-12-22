using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-38 输入指纹锁（nf-input-fingerprint-lock/1）Studio 控制面：全部经同一 Rust 核心 op
/// input-lock-build / input-lock-show / input-lock-verify / input-lock-diff / input-lock-save。
/// 不在这里另算 digest 或伪造摘要：缺 digest / 内容不符 / 文件缺失由 core 直接报 NF-FPR-* 错误；
/// 保存走 confirm + reason（写 op：fs_write + capability edit + consent）。
/// </summary>
public sealed class InputLockService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public InputLockService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：按 order.inputs 每槽位实际内容复算输入指纹锁（缺 digest/不符/缺文件直接失败，不自动填）。</summary>
    public CoreResponse Build(string orderId, JsonObject? texts = null)
    {
        var req = new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim() };
        if (texts is not null) req["texts"] = texts.DeepClone();
        return _client.CallOp(CoreOps.op_input_lock_build, req);
    }

    /// <summary>只读：取已保存 head / 最新 run 的输入锁（或直接给锁对象）。</summary>
    public CoreResponse Show(string orderId)
    {
        var req = new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim() };
        return _client.CallOp(CoreOps.op_input_lock_show, req);
    }

    public CoreResponse ShowLock(JsonObject lockDoc)
    {
        var req = new JsonObject { ["lock"] = lockDoc.DeepClone() };
        return _client.CallOp(CoreOps.op_input_lock_show, req);
    }

    /// <summary>只读：复核锁（复算 digest/id/规范化；给 root 逐条现场重算实际内容；内联 text 需 texts）。</summary>
    public CoreResponse Verify(JsonObject lockDoc, JsonObject? texts = null)
    {
        var req = new JsonObject { ["lock"] = lockDoc.DeepClone(), ["root"] = _home };
        if (texts is not null) req["texts"] = texts.DeepClone();
        return _client.CallOp(CoreOps.op_input_lock_verify, req);
    }

    /// <summary>只读：两次运行/两个保存点的锁按 slot 主键 diff（added/removed/changed/equal；old/new 完整 entry）。</summary>
    public CoreResponse Diff(JsonObject fromLock, JsonObject toLock)
    {
        var req = new JsonObject { ["from_lock"] = fromLock.DeepClone(), ["to_lock"] = toLock.DeepClone() };
        return _client.CallOp(CoreOps.op_input_lock_diff, req);
    }

    /// <summary>写 op（需 confirm+reason）：保存输入锁到 root/input-locks/&lt;order&gt;/&lt;lock_digest&gt;.json + head。</summary>
    public CoreResponse Save(JsonObject lockDoc, bool confirm, string reason, JsonObject? texts = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["lock"] = lockDoc.DeepClone(),
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        if (texts is not null) req["texts"] = texts.DeepClone();
        return _client.CallOp(CoreOps.op_input_lock_save, req);
    }
}
