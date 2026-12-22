using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-52 AI 运行史料 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// ai-ledger-append / ai-ledger-history / ai-ledger-trace / ai-ledger-verify / ai-ledger-export。
/// 不在 C# 侧另算 record_digest / entry_digest / ledger_digest / export_digest / manifest_digest：
/// 史料构建、来源复核、摘要链、追源（V6-48 context manifest / V6-45 task / V6-50 provider 卡 / V6-46 candidate / V6-47 action）、
/// 导出与复核全部由 core 产出；页面只筛选/展示。读 op（history/trace/verify）零写；写 op（append/export，capability edit + consent，
/// 还需显式 confirm=true + 非空 reason）由核心校验；缺 confirm/reason 零写。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面，方案 §10 如实登记）。
/// </summary>
public sealed class AiLedgerService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public AiLedgerService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static void AddFilters(JsonObject req, string? objectRef, string? kind, string? id, string? path,
        string? pathPrefix, string? digest, string? taskId, string? candidateId, string? actionId)
    {
        var k = (kind ?? "").Trim();
        var i = (id ?? "").Trim();
        var o = (objectRef ?? "").Trim();
        if (o.Length > 0 && k.Length == 0 && i.Length == 0)
        {
            var at = o.IndexOf(':');
            if (at > 0 && at < o.Length - 1) { k = o.Substring(0, at).Trim(); i = o.Substring(at + 1).Trim(); }
        }
        if (k.Length > 0) req["kind"] = k;
        if (i.Length > 0) req["id"] = i;
        if (!string.IsNullOrWhiteSpace(path)) req["path"] = path!.Trim();
        if (!string.IsNullOrWhiteSpace(pathPrefix)) req["path_prefix"] = pathPrefix!.Trim();
        if (!string.IsNullOrWhiteSpace(digest)) req["digest"] = digest!.Trim();
        if (!string.IsNullOrWhiteSpace(taskId)) req["task_id"] = taskId!.Trim();
        if (!string.IsNullOrWhiteSpace(candidateId)) req["candidate_id"] = candidateId!.Trim();
        if (!string.IsNullOrWhiteSpace(actionId)) req["action_id"] = actionId!.Trim();
    }

    /// <summary>只读：按对象/路径/摘要/任务/候选/动作筛选史料 → nf-ai-history/1；同对象按 at 时序。</summary>
    public CoreResponse History(string objectRef = "", string kind = "", string id = "", string path = "", string pathPrefix = "",
        string digest = "", string taskId = "", string candidateId = "", string actionId = "")
    {
        var req = new JsonObject { ["root"] = _home };
        AddFilters(req, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId);
        return _client.CallOp(CoreOps.op_ai_ledger_history, req);
    }

    /// <summary>只读：--record aip_…|record_digest 或过滤条件 → nf-ai-trace/1；一跳回查 task/context manifest/provider 卡/candidate/action/acceptance。</summary>
    public CoreResponse Trace(string recordId = "", string objectRef = "", string kind = "", string id = "", string path = "",
        string pathPrefix = "", string digest = "", string taskId = "", string candidateId = "", string actionId = "")
    {
        var req = new JsonObject { ["root"] = _home };
        AddFilters(req, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId);
        if (!string.IsNullOrWhiteSpace(recordId)) req["record_id"] = recordId!.Trim();
        return _client.CallOp(CoreOps.op_ai_ledger_trace, req);
    }

    /// <summary>只读：复核账本摘要链 → nf-ai-ledger-verify/1（被改 ok=false + issues，绝不静默通过）。</summary>
    public CoreResponse Verify() => _client.CallOp(CoreOps.op_ai_ledger_verify, new JsonObject { ["root"] = _home });

    /// <summary>写 op（capability edit + consent + confirm + reason）：从真实 candidate/action/local-run 构建并 append 史料；同来源同内容幂等 already。</summary>
    public CoreResponse Append(string sourceKind, string sourceId, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["source_kind"] = (sourceKind ?? "").Trim(),
            ["source_id"] = (sourceId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_ai_ledger_append, req);
    }

    /// <summary>写 op（capability edit + consent + confirm + reason）：按过滤导出 JSON/CSV 实际文件 + FILE.manifest.json；不改原对象。</summary>
    public CoreResponse Export(string format, string outPath, bool confirm, string reason, string objectRef = "", string kind = "",
        string id = "", string path = "", string pathPrefix = "", string digest = "", string taskId = "", string candidateId = "", string actionId = "")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["format"] = (format ?? "").Trim(),
            ["out"] = (outPath ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
        };
        AddFilters(req, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId);
        return _client.CallOp(CoreOps.op_ai_ledger_export, req);
    }
}
