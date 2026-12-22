using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-51 本地模型接入 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// local-provider-save / local-provider-show / local-provider-list / local-model-check /
/// local-model-run / local-model-show / local-model-list / local-model-verify。
/// 不在 C# 侧另算 config_digest / run_digest / context_digest：配置归一化、连通检查、槽位任务+上下文清单的运行、
/// output_schema/acceptance/约束包校验、失败原因（NF-LMP-*）都由 core 产出；页面只展示。
/// 读 op（show/list、check/show/list/verify）零写；写 op（local-provider-save / local-model-run，capability edit + consent，
/// 还需显式 confirm=true + 非空 reason）由核心校验；缺 confirm/reason 零写。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面，方案 §10 如实登记）。
/// </summary>
public sealed class LocalModelService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public LocalModelService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonNode? TryParse(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        try { return JsonNode.Parse(json!)?.DeepClone(); } catch { return null; }
    }

    /// <summary>只读：扫 &lt;root&gt;/local-providers/*.json 列全部本地 provider 配置（坏/被改进 invalid）。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_local_provider_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：取已存本地 provider 配置（复核 schema/id/config_digest/关联能力卡；缺→NF-LMP-004，被改→NF-LMP-011）。</summary>
    public CoreResponse Show(string providerId) =>
        _client.CallOp(CoreOps.op_local_provider_show, new JsonObject { ["root"] = _home, ["provider_id"] = (providerId ?? "").Trim() });

    /// <summary>写 op（capability edit + consent + confirm + reason）：归一化 nf-local-provider/1 并保存 local-providers/&lt;id&gt;.json。</summary>
    public CoreResponse SaveConfig(string configJson, bool confirm, string reason)
    {
        var req = new JsonObject { ["root"] = _home, ["confirm"] = confirm, ["reason"] = reason ?? "", ["by"] = "studio" };
        var parsed = TryParse(configJson);
        if (parsed is not null) req["config"] = parsed;
        return _client.CallOp(CoreOps.op_local_provider_save, req);
    }

    /// <summary>只读零写：本地连通检查（command --version 或 localhost Ollama /api/tags）；失败返回 NF-LMP-020..025 带 reason/fix。</summary>
    public CoreResponse Check(string providerId) =>
        _client.CallOp(CoreOps.op_local_model_check, new JsonObject { ["root"] = _home, ["provider_id"] = (providerId ?? "").Trim() });

    /// <summary>写 op（capability edit + consent + confirm + reason）：取 V6-45 任务 + V6-48 context manifest → 本地 provider → 校验 → 写 local-runs/&lt;run_id&gt;.json。</summary>
    public CoreResponse Run(string providerId, string taskId, string callId, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["provider_id"] = (providerId ?? "").Trim(),
            ["task_id"] = (taskId ?? "").Trim(),
            ["call_id"] = (callId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_local_model_run, req);
    }

    /// <summary>只读：按 run_id 取回 nf-local-run/1 并复核摘要/篡改（缺→NF-LMP-045，被改→NF-LMP-044）。</summary>
    public CoreResponse ShowRun(string runId) =>
        _client.CallOp(CoreOps.op_local_model_show, new JsonObject { ["root"] = _home, ["run_id"] = (runId ?? "").Trim() });

    /// <summary>只读：扫 &lt;root&gt;/local-runs/*.json 列出运行记录摘要；坏/被改进 invalid。</summary>
    public CoreResponse ListRuns() => _client.CallOp(CoreOps.op_local_model_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：复核已存运行记录的 run_digest/run_id/output_digest/status/validation → nf-local-run-verify/1。</summary>
    public CoreResponse Verify(string runId) =>
        _client.CallOp(CoreOps.op_local_model_verify, new JsonObject { ["root"] = _home, ["run_id"] = (runId ?? "").Trim() });
}
