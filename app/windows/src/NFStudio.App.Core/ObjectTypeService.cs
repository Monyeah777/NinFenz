using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-21 对象类型可视化建模器 Studio 控制面：薄桥接同一 Rust 核心 op（object-type-* / object-instance-* /
/// object-export-verify）。不在 C# 另造 schema/摘要/校验规则；CLI/Studio/MCP 同 schema_digest/instance_digest/issues。
/// 只读免 consent；写（register/save/export/delete）必须 confirm=true（Studio 勾选确认；MCP 另需 capability grant + consent）。
/// </summary>
public sealed class ObjectTypeService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ObjectTypeService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static void Opt(JsonObject req, string key, string? value)
    {
        if (!string.IsNullOrWhiteSpace(value)) req[key] = value!.Trim();
    }

    /// <summary>只读：类型列表（本地库 + V6-17 域包 + V6-20 离线包；每 id 活动版本；坏文件进 invalid）。</summary>
    public CoreResponse TypeList() => _client.CallOp(CoreOps.op_object_type_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：类型详情（定义 + compiled JSON Schema + 自动表单 + 来源/版本）。</summary>
    public CoreResponse TypeShow(string id, string? version = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        Opt(req, "version", version);
        return _client.CallOp(CoreOps.op_object_type_show, req);
    }

    /// <summary>只读：校验类型草稿并编译（不落盘）；草稿由字段表动态生成。</summary>
    public CoreResponse TypeValidate(JsonObject draft) =>
        _client.CallOp(CoreOps.op_object_type_validate, new JsonObject { ["type"] = draft.DeepClone() });

    /// <summary>写 op：注册/升版本（confirm 必须 true；新版本必须更高；同 version 异 digest 拒）。</summary>
    public CoreResponse TypeRegister(JsonObject draft, bool confirm, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["type"] = draft.DeepClone(), ["confirm"] = confirm };
        Opt(req, "at", at);
        Opt(req, "by", by);
        return _client.CallOp(CoreOps.op_object_type_register, req);
    }

    /// <summary>只读：实例列表（state=current/stale/missing_type/invalid）。</summary>
    public CoreResponse InstanceList(string? typeId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        Opt(req, "type_id", typeId);
        return _client.CallOp(CoreOps.op_object_instance_list, req);
    }

    /// <summary>只读：实例详情（按自身 type_version 重验，报告 stale）。</summary>
    public CoreResponse InstanceShow(string id) =>
        _client.CallOp(CoreOps.op_object_instance_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：实例字段校验（default 应用并记 defaulted；不隐式转换；issues 带 path/fix）。</summary>
    public CoreResponse InstanceValidate(string typeId, JsonObject fields, bool deferRefs = false,
        string? id = null, string? typeVersion = null)
    {
        var req = new JsonObject { ["root"] = _home, ["type_id"] = typeId, ["fields"] = fields.DeepClone() };
        Opt(req, "id", id);
        Opt(req, "type_version", typeVersion);
        if (deferRefs) req["defer_refs"] = true;
        return _client.CallOp(CoreOps.op_object_instance_validate, req);
    }

    /// <summary>写 op：保存/编辑实例（confirm 必须 true；已有实例默认沿用旧 type_version；切版本需 upgrade）。</summary>
    public CoreResponse InstanceSave(string typeId, JsonObject fields, string? id, bool confirm,
        string? typeVersion = null, bool upgrade = false, string? ifMatchDigest = null,
        bool deferRefs = false, string? seed = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["type_id"] = typeId, ["fields"] = fields.DeepClone(), ["confirm"] = confirm,
        };
        Opt(req, "id", id);
        Opt(req, "type_version", typeVersion);
        Opt(req, "if_match_digest", ifMatchDigest);
        Opt(req, "seed", seed);
        if (upgrade) req["upgrade"] = true;
        if (deferRefs) req["defer_refs"] = true;
        return _client.CallOp(CoreOps.op_object_instance_save, req);
    }

    /// <summary>只读：统一搜索（实例 type 元数据 + fields 名/值；可按 type/field 过滤；无 per-type 分支）。</summary>
    public CoreResponse InstanceSearch(string query, string? typeId = null, string? field = null, int? limit = null)
    {
        var req = new JsonObject { ["root"] = _home, ["query"] = (query ?? "").Trim() };
        Opt(req, "type_id", typeId);
        Opt(req, "field", field);
        if (limit is > 0) req["limit"] = limit.Value;
        return _client.CallOp(CoreOps.op_object_instance_search, req);
    }

    /// <summary>只读：全量重验（valid/stale/invalid/missing_type + latest_valid/latest_issues；不自动改旧数据）。</summary>
    public CoreResponse InstanceRevalidate(string? typeId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        Opt(req, "type_id", typeId);
        return _client.CallOp(CoreOps.op_object_instance_revalidate, req);
    }

    /// <summary>写 op：导出到数据根内相对路径（confirm 必须 true；失败零写入）。</summary>
    public CoreResponse InstanceExport(string id, string outRel, bool confirm)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["id"] = (id ?? "").Trim(), ["out"] = (outRel ?? "").Trim(), ["confirm"] = confirm,
        };
        return _client.CallOp(CoreOps.op_object_instance_export, req);
    }

    /// <summary>写 op：删除该实例（confirm 必须 true；只删 object-instances/&lt;id&gt;.json）。</summary>
    public CoreResponse InstanceDelete(string id, bool confirm, string? ifMatchDigest = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["confirm"] = confirm };
        Opt(req, "if_match_digest", ifMatchDigest);
        return _client.CallOp(CoreOps.op_object_instance_delete, req);
    }

    /// <summary>只读：独立核验导出物（结构 + instance_digest 重算 + 类型 schema）。</summary>
    public CoreResponse ExportVerify(JsonObject exportDoc, JsonObject? typeDef = null, bool useRoot = false)
    {
        var req = new JsonObject { ["export"] = exportDoc.DeepClone() };
        if (typeDef is not null) req["type"] = typeDef.DeepClone();
        if (useRoot) req["root"] = _home;
        return _client.CallOp(CoreOps.op_object_export_verify, req);
    }
}
