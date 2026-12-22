using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-28 数据输入映射表（nf-input-mapping/1）Studio 控制面：薄桥接同一 Rust 核心 op
/// （mapping-validate/save/list/show/preview/apply/archive/order-view）。不在 C# 另造 schema/摘要/
/// 校验规则；CLI/Studio/MCP 调同一 core op → 同 mapping_digest / dataset_digest / issues。
/// 只读（validate/list/show/preview/order-view）免 consent；写（save/apply/archive）必须 confirm=true。
/// </summary>
public sealed class MappingService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public MappingService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static void Opt(JsonObject req, string key, string? value)
    {
        if (!string.IsNullOrWhiteSpace(value)) req[key] = value!.Trim();
    }

    private static void OptInt(JsonObject req, string key, int? value)
    {
        if (value.HasValue) req[key] = value.Value;
    }

    /// <summary>只读：列映射预设（全部版本/digest_ok/contract）。</summary>
    public CoreResponse List(string? contractId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        Opt(req, "contract_id", contractId);
        return _client.CallOp(CoreOps.op_mapping_list, req);
    }

    /// <summary>只读：预设详情（source→target 表/类型/required/版本历史/digest）。</summary>
    public CoreResponse Show(string id, int? version = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        OptInt(req, "version", version);
        return _client.CallOp(CoreOps.op_mapping_show, req);
    }

    /// <summary>只读：校验映射草稿（target 属于契约/required 全映射/唯一/digest）。</summary>
    public CoreResponse Validate(JsonObject draft, string? contractId = null, string? contractVersion = null)
    {
        var req = new JsonObject { ["root"] = _home, ["mapping"] = draft.DeepClone() };
        Opt(req, "contract_id", contractId);
        Opt(req, "contract_version", contractVersion);
        return _client.CallOp(CoreOps.op_mapping_validate, req);
    }

    /// <summary>写 op：保存预设（confirm=true；version 不可变；旧版本保留）。</summary>
    public CoreResponse Save(JsonObject draft, bool confirm, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["mapping"] = draft.DeepClone(), ["confirm"] = confirm };
        Opt(req, "at", at); Opt(req, "by", by);
        return _client.CallOp(CoreOps.op_mapping_save, req);
    }

    /// <summary>只读：选预设预览 CSV/JSON（V6-22 校验/digest；错列带 source/target/path/fix/suggestion）。</summary>
    public CoreResponse Preview(string text, string format, string sourceName, string? mappingId = null, int? mappingVersion = null,
        string? slot = null, string? recipeJson = null, string? templateJson = null, string? defaultMappingId = null, int? defaultMappingVersion = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["text"] = text ?? "",
            ["format"] = string.IsNullOrWhiteSpace(format) ? "csv" : format.Trim(),
            ["source_name"] = string.IsNullOrWhiteSpace(sourceName) ? "data." + (string.IsNullOrWhiteSpace(format) ? "csv" : format.Trim()) : sourceName.Trim(),
        };
        Opt(req, "mapping_id", mappingId);
        OptInt(req, "mapping_version", mappingVersion);
        Opt(req, "slot", slot);
        Opt(req, "recipe", recipeJson);
        Opt(req, "template", templateJson);
        if (!string.IsNullOrWhiteSpace(defaultMappingId))
        {
            var dm = new JsonObject { ["id"] = defaultMappingId!.Trim() };
            if (defaultMappingVersion.HasValue) dm["version"] = defaultMappingVersion.Value;
            req["default_mapping"] = dm;
        }
        return _client.CallOp(CoreOps.op_mapping_preview, req);
    }

    /// <summary>写 op：按预设应用并导入数据集（confirm=true；映射快照归档到 dataset.input_mapping）。</summary>
    public CoreResponse Apply(string text, string format, string sourceName, string slot, string? mappingId = null, int? mappingVersion = null,
        string? recipeJson = null, string? templateJson = null, string? defaultMappingId = null, int? defaultMappingVersion = null,
        bool confirm = false, string? at = null, string? by = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["text"] = text ?? "", ["slot"] = (slot ?? "").Trim(),
            ["format"] = string.IsNullOrWhiteSpace(format) ? "csv" : format.Trim(),
            ["source_name"] = string.IsNullOrWhiteSpace(sourceName) ? "data." + (string.IsNullOrWhiteSpace(format) ? "csv" : format.Trim()) : sourceName.Trim(),
            ["confirm"] = confirm,
        };
        Opt(req, "mapping_id", mappingId);
        OptInt(req, "mapping_version", mappingVersion);
        Opt(req, "recipe", recipeJson);
        Opt(req, "template", templateJson);
        if (!string.IsNullOrWhiteSpace(defaultMappingId))
        {
            var dm = new JsonObject { ["id"] = defaultMappingId!.Trim() };
            if (defaultMappingVersion.HasValue) dm["version"] = defaultMappingVersion.Value;
            req["default_mapping"] = dm;
        }
        Opt(req, "at", at); Opt(req, "by", by);
        return _client.CallOp(CoreOps.op_mapping_apply, req);
    }

    /// <summary>写 op：把映射快照归档到生产单 input_mappings（confirm=true；仅 draft；旧单不变）。</summary>
    public CoreResponse Archive(JsonObject order, string mappingId, int? mappingVersion = null, string? slot = null,
        string? datasetId = null, string? sourceHeaderDigest = null, bool confirm = false, string? at = null, string? by = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["order"] = order.DeepClone(), ["mapping_id"] = (mappingId ?? "").Trim(),
            ["confirm"] = confirm,
        };
        OptInt(req, "mapping_version", mappingVersion);
        Opt(req, "slot", slot);
        Opt(req, "dataset_id", datasetId);
        Opt(req, "source_header_digest", sourceHeaderDigest);
        Opt(req, "at", at); Opt(req, "by", by);
        return _client.CallOp(CoreOps.op_mapping_archive, req);
    }

    /// <summary>只读：查看/复核生产单归档的映射快照/digest（旧单 legacy_without_mapping=true）。</summary>
    public CoreResponse OrderView(JsonObject order) =>
        _client.CallOp(CoreOps.op_mapping_order_view, new JsonObject { ["root"] = _home, ["order"] = order.DeepClone() });
}
