using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-22 数据槽位（Dataset Slot）Studio 控制面：薄桥接同一 Rust 核心 op
/// （dataset-contract-* / dataset-validate / dataset-import / dataset-show/list/verify /
/// dataset-slot-* / dataset-binding-* / dataset-swap* / dataset-reassemble / dataset-output-* /
/// dataset-manifest / dataset-order-view）。不在 C# 另造 schema/摘要/校验规则；
/// CLI/Studio/MCP 调同一 core op → 同 dataset_digest / rows_digest / schema_digest / issues。
/// 只读免 consent；写（contract register/import/slot save/binding save/swap apply/output save）
/// 必须 confirm=true（Studio 勾选确认；MCP 另需 capability grant + consent）。
/// </summary>
public sealed class DatasetService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public DatasetService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static void Opt(JsonObject req, string key, string? value)
    {
        if (!string.IsNullOrWhiteSpace(value)) req[key] = value!.Trim();
    }

    /// <summary>只读：列已注册契约（坏文件进 invalid）。</summary>
    public CoreResponse ContractList() => _client.CallOp(CoreOps.op_dataset_contract_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：契约详情（列/约束/主键/版本/digest）。</summary>
    public CoreResponse ContractShow(string id, string? version = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        Opt(req, "version", version);
        return _client.CallOp(CoreOps.op_dataset_contract_show, req);
    }

    /// <summary>只读：校验契约草稿（列名唯一/类型/约束/主键 + contract_digest/schema_digest）。</summary>
    public CoreResponse ContractValidate(JsonObject draft) =>
        _client.CallOp(CoreOps.op_dataset_contract_validate, new JsonObject { ["contract"] = draft.DeepClone() });

    /// <summary>写 op：注册契约（confirm 必须 true；新版本必须更高；同 version 同 digest 幂等）。</summary>
    public CoreResponse ContractRegister(JsonObject draft, bool confirm, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["contract"] = draft.DeepClone(), ["confirm"] = confirm };
        Opt(req, "at", at); Opt(req, "by", by);
        return _client.CallOp(CoreOps.op_dataset_contract_register, req);
    }

    /// <summary>只读：按已注册契约校验 CSV/JSON 文本（错误定位到列/行/字段；不落盘）。</summary>
    public CoreResponse ValidateData(string contractId, string text, string format, string sourceName, string? slot = null, string? contractVersion = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["contract_id"] = (contractId ?? "").Trim(), ["text"] = text ?? "",
            ["format"] = string.IsNullOrWhiteSpace(format) ? "csv" : format.Trim(),
            ["source_name"] = string.IsNullOrWhiteSpace(sourceName) ? "dataset." + format : sourceName.Trim(),
        };
        Opt(req, "slot", slot); Opt(req, "contract_version", contractVersion);
        return _client.CallOp(CoreOps.op_dataset_validate, req);
    }

    /// <summary>只读：按 inline 契约草稿校验 CSV/JSON 文本（用于保存契约前预览）。</summary>
    public CoreResponse ValidateDataWithContract(JsonObject draft, string text, string format, string sourceName, string? slot = null)
    {
        var req = new JsonObject
        {
            ["contract"] = draft.DeepClone(), ["text"] = text ?? "",
            ["format"] = string.IsNullOrWhiteSpace(format) ? "csv" : format.Trim(),
            ["source_name"] = string.IsNullOrWhiteSpace(sourceName) ? "dataset." + format : sourceName.Trim(),
        };
        Opt(req, "slot", slot);
        return _client.CallOp(CoreOps.op_dataset_validate, req);
    }

    /// <summary>写 op：导入 CSV/JSON 为 nf-dataset/1（confirm 必须 true；不合 schema 拒且定位到列/行）。</summary>
    public CoreResponse Import(string contractId, string text, string format, string sourceName, string slot, bool confirm, string? at = null, string? by = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["contract_id"] = (contractId ?? "").Trim(), ["text"] = text ?? "",
            ["format"] = string.IsNullOrWhiteSpace(format) ? "csv" : format.Trim(),
            ["source_name"] = string.IsNullOrWhiteSpace(sourceName) ? "dataset." + format : sourceName.Trim(),
            ["slot"] = (slot ?? "").Trim(), ["confirm"] = confirm,
        };
        Opt(req, "at", at); Opt(req, "by", by);
        return _client.CallOp(CoreOps.op_dataset_import, req);
    }

    /// <summary>只读：数据集记录 + 行 + verify（digest 复算）。</summary>
    public CoreResponse DatasetShow(string id) =>
        _client.CallOp(CoreOps.op_dataset_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：列数据集与摘要状态（可过滤 slot/contract_id）。</summary>
    public CoreResponse DatasetList(string? slot = null, string? contractId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        Opt(req, "slot", slot); Opt(req, "contract_id", contractId);
        return _client.CallOp(CoreOps.op_dataset_list, req);
    }

    /// <summary>只读：复算 rows/dataset/contract/schema/id 摘要 + 可选源字节 → pass/failed/stale。</summary>
    public CoreResponse DatasetVerify(string id, string? text = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        if (text is not null) req["text"] = text;
        return _client.CallOp(CoreOps.op_dataset_verify, req);
    }

    /// <summary>只读：列槽位（contract/dataset/bindings/stale）。</summary>
    public CoreResponse SlotList() => _client.CallOp(CoreOps.op_dataset_slot_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：槽位详情 + 绑定摘要。</summary>
    public CoreResponse SlotShow(string slot) =>
        _client.CallOp(CoreOps.op_dataset_slot_show, new JsonObject { ["root"] = _home, ["slot"] = (slot ?? "").Trim() });

    /// <summary>写 op：声明/更新槽位（confirm 必须 true；槽位不能静默改契约或换数据）。</summary>
    public CoreResponse SlotSave(string slot, string contractId, string? datasetId, bool confirm,
        string? contractVersion = null, string? title = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["slot"] = (slot ?? "").Trim(), ["contract_id"] = (contractId ?? "").Trim(),
            ["confirm"] = confirm,
        };
        Opt(req, "dataset_id", datasetId); Opt(req, "contract_version", contractVersion); Opt(req, "title", title);
        return _client.CallOp(CoreOps.op_dataset_slot_save, req);
    }

    /// <summary>只读：校验草稿绑定并按数据集解析（列名/行键/范围/角色类型/模板占位符）。</summary>
    public CoreResponse BindingValidate(JsonObject binding, string? datasetId = null)
    {
        var req = new JsonObject { ["root"] = _home, ["binding"] = binding.DeepClone() };
        Opt(req, "dataset_id", datasetId);
        return _client.CallOp(CoreOps.op_dataset_binding_validate, req);
    }

    /// <summary>写 op：保存绑定（confirm 必须 true；对当前/指定数据集解析失败拒）。</summary>
    public CoreResponse BindingSave(JsonObject binding, bool confirm, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["binding"] = binding.DeepClone(), ["confirm"] = confirm };
        Opt(req, "at", at); Opt(req, "by", by);
        return _client.CallOp(CoreOps.op_dataset_binding_save, req);
    }

    /// <summary>只读：列绑定（可过滤 slot）。</summary>
    public CoreResponse BindingList(string? slot = null)
    {
        var req = new JsonObject { ["root"] = _home };
        Opt(req, "slot", slot);
        return _client.CallOp(CoreOps.op_dataset_binding_list, req);
    }

    /// <summary>只读：绑定详情（含 sample_rendering）。</summary>
    public CoreResponse BindingShow(string id) =>
        _client.CallOp(CoreOps.op_dataset_binding_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：换数据预览（同 schema + 新数据上绑定全部解析通过才 can_swap）。</summary>
    public CoreResponse SwapPreview(string slot, string datasetId) =>
        _client.CallOp(CoreOps.op_dataset_swap_preview, new JsonObject { ["root"] = _home, ["slot"] = (slot ?? "").Trim(), ["dataset_id"] = (datasetId ?? "").Trim() });

    /// <summary>写 op：应用换数据（confirm 必须 true；异 schema/绑定失败拒；旧 dataset/产物保留）。</summary>
    public CoreResponse SwapApply(string slot, string datasetId, bool confirm)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["slot"] = (slot ?? "").Trim(), ["dataset_id"] = (datasetId ?? "").Trim(), ["confirm"] = confirm,
        };
        return _client.CallOp(CoreOps.op_dataset_swap, req);
    }

    /// <summary>只读：按槽位绑定从数据集重装配正文/表格/图表 + output_digest（可 compare 旧 dataset）。</summary>
    public CoreResponse Reassemble(string slot, string? datasetId = null, string[]? bindingIds = null, string? compareToDatasetId = null)
    {
        var req = new JsonObject { ["root"] = _home, ["slot"] = (slot ?? "").Trim() };
        Opt(req, "dataset_id", datasetId); Opt(req, "compare_to_dataset_id", compareToDatasetId);
        if (bindingIds is { Length: > 0 }) req["binding_ids"] = new JsonArray(bindingIds.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
        return _client.CallOp(CoreOps.op_dataset_reassemble, req);
    }

    /// <summary>写 op：保存重装配产物记录（confirm 必须 true；按 output_digest 命名，旧产物不覆盖）。</summary>
    public CoreResponse OutputSave(string slot, string? datasetId, string[]? bindingIds, string? outRel, bool confirm)
    {
        var req = new JsonObject { ["root"] = _home, ["slot"] = (slot ?? "").Trim(), ["confirm"] = confirm };
        Opt(req, "dataset_id", datasetId); Opt(req, "out", outRel);
        if (bindingIds is { Length: > 0 }) req["binding_ids"] = new JsonArray(bindingIds.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
        return _client.CallOp(CoreOps.op_dataset_output_save, req);
    }

    /// <summary>只读：看已保存产物（output_digest → dataset/binding/output 链）。</summary>
    public CoreResponse OutputShow(string outputDigest) =>
        _client.CallOp(CoreOps.op_dataset_output_show, new JsonObject { ["root"] = _home, ["output_digest"] = (outputDigest ?? "").Trim() });

    /// <summary>只读：数据槽位清单（contracts/datasets/slots/bindings/outputs 全 digest + manifest_digest）。</summary>
    public CoreResponse Manifest() => _client.CallOp(CoreOps.op_dataset_manifest, new JsonObject { ["root"] = _home });

    /// <summary>只读：order inputs 视图（kind=dataset 解析到 dataset/schema/rows digest；非 dataset 明确 n/a）。</summary>
    public CoreResponse OrderView(JsonObject order) =>
        _client.CallOp(CoreOps.op_dataset_order_view, new JsonObject { ["root"] = _home, ["order"] = order.DeepClone() });
}
