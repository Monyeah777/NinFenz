using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-61 锁定槽位 / 保护对象 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// protection-lock-list / show / digest / check-change（只读零写）与 protection-lock-create / release（写 op：fs_write + edit + consent + confirm + 非空 reason + 具名人类 by）。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态结构与测试断言，方案 §10 如实登记）。
/// </summary>
public sealed class ProtectionLockService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ProtectionLockService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    /// <summary>只读：扫 &lt;root&gt;/protection-locks/*.json 列出保护锁（可按 status/kind/path 过滤）→ nf-protection-lock-list/1。</summary>
    public CoreResponse List(string? status = null, string? kind = null, string? path = null)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(status)) req["status"] = status.Trim();
        if (!string.IsNullOrWhiteSpace(kind)) req["kind"] = kind.Trim();
        if (!string.IsNullOrWhiteSpace(path)) req["path"] = path.Trim();
        return _client.Call(CoreOps.op_protection_lock_list, req);
    }

    /// <summary>只读：按 id 展示锁记录与当下复核（stale/current_digest）；被改/坏记录 → NF-PL-005 → nf-protection-lock-show/1。</summary>
    public CoreResponse Show(string id) =>
        _client.Call(CoreOps.op_protection_lock_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：按 target 复算当前受保护区域摘要 → nf-protection-lock-digest/1。</summary>
    public CoreResponse Digest(JsonObject target) =>
        _client.Call(CoreOps.op_protection_lock_digest, new JsonObject { ["root"] = _home, ["target"] = target?.DeepClone() });

    /// <summary>只读公共 guard：before/after 字节比对全部 active 锁 → 命中 → NF-PL-030/020/021 blocked + lock id/reason/path/fix → nf-protection-guard/1。</summary>
    public CoreResponse CheckChange(JsonArray changes) =>
        _client.Call(CoreOps.op_protection_lock_check_change, new JsonObject { ["root"] = _home, ["changes"] = changes?.DeepClone() });

    /// <summary>写 op（fs_write + edit + consent + confirm + non-empty reason + named human by）：创建 active 保护锁 → nf-protection-lock-operation/1。</summary>
    public CoreResponse Create(JsonObject target, string? digest, string by, string? byName, string role, string reason, bool confirm, string? at = null)
    {
        if (string.IsNullOrWhiteSpace(digest))
        {
            // 页面允许把 digest 留空：由核心 protection-lock-digest 复算当前摘要后再创建。
            // 复算与创建各用独立 clone：调用方的 target 不再被两个 JsonObject 争用父节点。
            var dg = Digest((JsonObject)target.DeepClone());
            if (!dg.Ok) return dg;
            digest = dg.Result?["digest"]?.GetValue<string>();
        }
        var req = new JsonObject
        {
            ["root"] = _home,
            ["target"] = target.DeepClone(),
            ["reason"] = reason ?? "",
            ["confirm"] = confirm,
            ["by"] = (by ?? "").Trim(),
        };
        if (!string.IsNullOrWhiteSpace(digest)) req["digest"] = digest.Trim();
        if (!string.IsNullOrWhiteSpace(byName)) req["by_name"] = byName.Trim();
        if (!string.IsNullOrWhiteSpace(role)) req["role"] = role.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at.Trim();
        return _client.Call(CoreOps.op_protection_lock_create, req);
    }

    /// <summary>写 op：具名人类 + 原因释放保护锁（保留记录与 previous_lock_digests 链）→ nf-protection-lock-operation/1。</summary>
    public CoreResponse Release(string id, string by, string? byName, string role, string reason, bool confirm, string? at = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["id"] = (id ?? "").Trim(),
            ["reason"] = reason ?? "",
            ["confirm"] = confirm,
            ["by"] = (by ?? "").Trim(),
        };
        if (!string.IsNullOrWhiteSpace(byName)) req["by_name"] = byName.Trim();
        if (!string.IsNullOrWhiteSpace(role)) req["role"] = role.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at.Trim();
        return _client.Call(CoreOps.op_protection_lock_release, req);
    }
}
