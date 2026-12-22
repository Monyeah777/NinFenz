using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>V6-62 装配视图 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// assembly-view-show / assembly-view-select / assembly-view-actions /
/// assembly-view-submit-task / assembly-view-execute。不在 C# 重算 view_digest/diff；
/// 写面 submit-task/execute 仍由核心 fs_write + capability edit + consent + confirm + 非空 reason 把关，
/// execute 经 V6-56 human-gate-apply，blocked 原样返回 NF-HC-030。本机 WinUI 构建/UI smoke/读屏器未跑（§10）。</summary>
public sealed class AssemblyViewService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;
    public AssemblyViewService(CoreNative client, string? home = null) { _client = client; _home = home ?? HomePaths.DataHome(); }
    public CoreResponse Show(string orderId) => _client.Call(CoreOps.op_assembly_view_show, new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim() });
    public CoreResponse Actions(string orderId, string nodeId)
    {
        var req = new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(nodeId)) req["node_id"] = nodeId.Trim();
        return _client.Call(CoreOps.op_assembly_view_actions, req);
    }
    public CoreResponse Select(string orderId, string nodeId, string against = "", string expectView = "")
    {
        var req = new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim(), ["node_id"] = (nodeId ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(against)) req["against"] = against.Trim();
        if (!string.IsNullOrWhiteSpace(expectView)) req["expected_view_digest"] = expectView.Trim();
        return _client.Call(CoreOps.op_assembly_view_select, req);
    }
    /// <summary>写 op（fs_write + edit + consent + confirm + reason）：V6-58 task-center 真落任务 + assembly-view/links 回链。</summary>
    public CoreResponse SubmitTask(string orderId, string nodeId, string kind, string content, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim(), ["node_id"] = (nodeId ?? "").Trim(),
            ["confirm"] = confirm, ["reason"] = reason ?? "", ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim() };
        if (!string.IsNullOrWhiteSpace(kind)) req["kind"] = kind.Trim();
        if (content is not null && content.Length > 0) req["content"] = content;
        return _client.Call(CoreOps.op_assembly_view_submit_task, req);
    }
    /// <summary>写 op：经 V6-56 human-gate-apply；缺具名人类确认被拒，无绕过参数。</summary>
    public CoreResponse Execute(string orderId, string nodeId, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim(), ["node_id"] = (nodeId ?? "").Trim(),
            ["confirm"] = confirm, ["reason"] = reason ?? "", ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim() };
        return _client.Call(CoreOps.op_assembly_view_execute, req);
    }
}
