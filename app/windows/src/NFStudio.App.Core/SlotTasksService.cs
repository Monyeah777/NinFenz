using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-45 槽位任务合同（nf-slot-task/1）Studio 控制面：全部经同一 Rust 核心 op
/// slot-task-slots / validate / show / list / submit / accept / verify / chain。
/// 不在这里另算 digest：task_digest/id、submission_digest/status、acceptance_digest、issues 与 slot 解析都由 core 产出；
/// create/accept 走 confirm + reason（写 op：fs_write + capability edit + consent；accept 只有 schema+constraints+acceptance 全过才写入稿，无效零写）。
/// </summary>
public sealed class SlotTasksService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public SlotTasksService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonNode? ParseJson(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        return JsonNode.Parse(json!)?.DeepClone();
    }

    private static JsonObject? Model(string? provider, string? name, string? id)
    {
        var m = new JsonObject();
        if (!string.IsNullOrWhiteSpace(provider)) m["provider"] = provider!.Trim();
        if (!string.IsNullOrWhiteSpace(name)) m["name"] = name!.Trim();
        if (!string.IsNullOrWhiteSpace(id)) m["id"] = id!.Trim();
        return m.Count == 0 ? null : m;
    }

    /// <summary>只读：当前 root 的真实可声明槽位（模板单元 units.&lt;unit_id&gt; + 真实 placement）。</summary>
    public CoreResponse Slots() => _client.CallOp(CoreOps.op_slot_task_slots, new JsonObject { ["root"] = _home });

    /// <summary>只读：校验 nf-slot-task/1 草稿（slot 解析/refs digest/output_schema 封闭子集/constraints/acceptance/task_digest）。</summary>
    public CoreResponse Validate(string taskJson)
    {
        var req = new JsonObject { ["root"] = _home };
        var t = ParseJson(taskJson);
        if (t is not null) req["task"] = t;
        return _client.CallOp(CoreOps.op_slot_task_validate, req);
    }

    /// <summary>写 op（需 confirm+reason）：保存任务到 root/slot-tasks/&lt;task_id&gt;.json（同合同幂等；不可变）。</summary>
    public CoreResponse Create(string taskJson, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        var t = ParseJson(taskJson);
        if (t is not null) req["task"] = t;
        return _client.CallOp(CoreOps.op_slot_task_create, req);
    }

    /// <summary>只读：按 task_id 显示已存任务并复核（被改/槽位失效/refs 陈旧→错误码）。</summary>
    public CoreResponse Show(string id)
        => _client.CallOp(CoreOps.op_slot_task_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：列 slot-tasks/*.json 并汇总 accepted/submissions；坏/被改文件进 invalid。</summary>
    public CoreResponse List()
        => _client.CallOp(CoreOps.op_slot_task_list, new JsonObject { ["root"] = _home });

    /// <summary>只读判定：按已存任务的 output_schema+constraints+acceptance 校验输出（accepted/rejected + issues path/fix；不写 root）。</summary>
    public CoreResponse Submit(string taskId, string outputJson, string? provider = null, string? modelName = null, string? modelId = null)
    {
        var req = new JsonObject { ["root"] = _home, ["task_id"] = (taskId ?? "").Trim() };
        var o = ParseJson(outputJson);
        if (o is not null) req["output"] = o;
        var m = Model(provider, modelName, modelId);
        if (m is not null) req["model"] = m;
        return _client.CallOp(CoreOps.op_slot_task_submit, req);
    }

    /// <summary>写入稿：只有全部验收通过才写 submission+acceptance；无效→零写返回 rejected（exit 1）；缺 confirm/空 reason→NF-STASK-032/033。</summary>
    public CoreResponse Accept(string taskId, string outputJson, bool confirm, string reason, string? provider = null, string? modelName = null, string? modelId = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["task_id"] = (taskId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        var o = ParseJson(outputJson);
        if (o is not null) req["output"] = o;
        var m = Model(provider, modelName, modelId);
        if (m is not null) req["model"] = m;
        return _client.CallOp(CoreOps.op_slot_task_accept, req);
    }

    /// <summary>只读复核：整条链（task+submissions+acceptances 重算 digest/status/验收）。</summary>
    public CoreResponse Verify(string taskId)
        => _client.CallOp(CoreOps.op_slot_task_verify, new JsonObject { ["root"] = _home, ["task_id"] = (taskId ?? "").Trim() });

    /// <summary>只读追溯：task → slot → submission → acceptance。</summary>
    public CoreResponse Chain(string taskId)
        => _client.CallOp(CoreOps.op_slot_task_chain, new JsonObject { ["root"] = _home, ["task_id"] = (taskId ?? "").Trim() });
}
