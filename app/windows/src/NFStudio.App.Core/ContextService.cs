using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-48 上下文装配单（nf-context-manifest/1 · nf-context-list/1 · nf-context-verify/1）Studio 控制面：
/// 全部经同一 Rust 核心 op：context-assemble / context-show / context-list / context-verify。
/// 不在 C# 侧另算 digest/token：token_estimate（nf-char-ceil-div4 v1）、tokens_used、
/// included/truncated/dropped 决定、before/after tokens、context_text、context_digest 都由 core 产出；
/// 页面只展示「AI 当时看到什么」与预算/裁剪/摘要，并按 call_id 查询/核验。
/// context-assemble 是唯一写 op（fs_write + capability edit + consent）；读 op 零写。
/// </summary>
public sealed class ContextService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ContextService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    private CoreResponse Call(string op, JsonObject req) => _client.Call(op, req);

    private static JsonNode? TryParse(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        try { return JsonNode.Parse(json!)?.DeepClone(); } catch { return null; }
    }

    /// <summary>写 op（fs_write + capability edit + consent）：装配并保存 &lt;root&gt;/context-manifests/&lt;call_id&gt;.json。</summary>
    public CoreResponse Assemble(string callId, string? taskId, string? taskJson, long tokenBudget, string? refsJson, string? at = null, string? by = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["call_id"] = (callId ?? "").Trim(),
            ["token_budget"] = tokenBudget,
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by!.Trim(),
        };
        var tid = (taskId ?? "").Trim();
        if (tid.Length > 0) req["task_id"] = tid;
        var task = TryParse(taskJson);
        if (task is not null) req["task"] = task;
        else if (!string.IsNullOrWhiteSpace(taskJson)) req["task"] = taskJson!.Trim();
        var refs = TryParse(refsJson);
        if (refs is not null) req["refs"] = refs;
        else if (!string.IsNullOrWhiteSpace(refsJson)) req["refs"] = refsJson!.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return Call("context-assemble", req);
    }

    /// <summary>只读：按 call_id 取回「AI 当时看到什么」（items/decisions/skipped/context_text/context_digest）。</summary>
    public CoreResponse Show(string callId)
        => Call("context-show", new JsonObject { ["root"] = _home, ["call_id"] = (callId ?? "").Trim() });

    /// <summary>只读：扫 &lt;root&gt;/context-manifests/*.json 列摘要；坏/被改进 invalid，不静默跳过。</summary>
    public CoreResponse List() => Call("context-list", new JsonObject { ["root"] = _home });

    /// <summary>只读：复核全部或指定 call_id（schema/digest/id/tokens_used/budget/items-decisions 一致）。</summary>
    public CoreResponse Verify(string? callId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        var cid = (callId ?? "").Trim();
        if (cid.Length > 0) req["call_id"] = cid;
        return Call("context-verify", req);
    }
}
