using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-23 可复算数字（nf-computed-number/1）Studio 控制面：薄桥接同一 Rust 核心 op
/// （number-validate / number-eval / number-show / number-list / number-trace / number-save / number-render）。
/// 不在 C# 另造公式求值/格式化/摘要规则；CLI/MCP/Studio 调同一 core op → 同 value_digest / formula_digest /
/// computed_digest / trace_digest / result.display。
/// 只读免 consent；写（number-save / number-render）必须 confirm=true（Studio 勾选确认；MCP 另需 capability grant + consent）。
/// 公式只接受受限 AST op 白名单；不执行任意字符串/脚本（formula_text 只用于展示，不参与求值）。
/// </summary>
public sealed class NumberService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public NumberService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static void PutDoc(JsonObject req, JsonObject doc)
    {
        // 接受纯 formula AST 或完整 nf-computed-number/1 节点草稿：发送同一 core op 认的字段。
        if (doc["schema"] is JsonValue sv && sv.TryGetValue<string>(out var schema) && schema == "nf-computed-number/1")
            req["node"] = doc.DeepClone();
        else
            req["formula"] = doc.DeepClone();
    }

    private static void Opt(JsonObject req, string key, string? value)
    {
        if (!string.IsNullOrWhiteSpace(value)) req[key] = value!.Trim();
    }

    /// <summary>只读：校验公式/节点（schema + op 白名单 + 列/类型/where/期间/精度）；给 slot 可求值预览。</summary>
    public CoreResponse Validate(JsonObject formulaOrNode, string? slot = null, string? datasetId = null, string? name = null)
    {
        var req = new JsonObject();
        PutDoc(req, formulaOrNode);
        Opt(req, "slot", slot); Opt(req, "dataset_id", datasetId); Opt(req, "name", name);
        if (!string.IsNullOrWhiteSpace(_home)) req["root"] = _home;
        return _client.CallOp(CoreOps.op_number_validate, req);
    }

    /// <summary>只读：求值并可预览 result/display/recomputable/digests（不落盘）。</summary>
    public CoreResponse Eval(JsonObject formulaOrNode, string? slot = null, string? datasetId = null, string? name = null, string? description = null)
    {
        var req = new JsonObject { ["root"] = _home };
        PutDoc(req, formulaOrNode);
        Opt(req, "slot", slot); Opt(req, "dataset_id", datasetId); Opt(req, "name", name); Opt(req, "description", description);
        return _client.CallOp(CoreOps.op_number_eval, req);
    }

    /// <summary>只读：看已保存节点（含 stale 标记与 history）。</summary>
    public CoreResponse Show(string id) =>
        _client.CallOp(CoreOps.op_number_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：列已保存可复算数字（可过滤 slot）。</summary>
    public CoreResponse List(string? slot = null)
    {
        var req = new JsonObject { ["root"] = _home };
        Opt(req, "slot", slot);
        return _client.CallOp(CoreOps.op_number_list, req);
    }

    /// <summary>只读：回溯证据（可指定旧 value_digest / computed_digest 快照）。</summary>
    public CoreResponse Trace(string id, string? valueDigest = null, string? computedDigest = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        Opt(req, "value_digest", valueDigest); Opt(req, "computed_digest", computedDigest);
        return _client.CallOp(CoreOps.op_number_trace, req);
    }

    /// <summary>写 op：保存可复算数字（confirm 必须 true；幂等 already；旧 trace 快照保留）。</summary>
    public CoreResponse Save(JsonObject formulaOrNode, string name, string slot, bool confirm,
        string? datasetId = null, string? description = null, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["confirm"] = confirm };
        PutDoc(req, formulaOrNode);
        Opt(req, "name", name); Opt(req, "slot", slot); Opt(req, "dataset_id", datasetId);
        Opt(req, "description", description); Opt(req, "at", at); Opt(req, "by", by);
        return _client.CallOp(CoreOps.op_number_save, req);
    }

    /// <summary>写 op：同一 computed-number AST 渲染 md/html/docx（confirm 必须 true；同节点同显示串；manifest 记 value_digest/display）。</summary>
    public CoreResponse Render(string markdown, string outDir, bool confirm, string[]? formats = null,
        string? title = null, string? datasetId = null, bool manifest = false)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["out_dir"] = (outDir ?? "").Trim(), ["markdown"] = markdown ?? "", ["confirm"] = confirm,
        };
        if (formats is { Length: > 0 })
            req["formats"] = new JsonArray(formats.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
        Opt(req, "title", title); Opt(req, "dataset_id", datasetId);
        if (manifest) req["manifest"] = true;
        return _client.CallOp(CoreOps.op_number_render, req);
    }
    // ------------------------------------------------------------ V6-27 量纲与 locale 预览（只读）

    /// <summary>V6-27 只读：nf-quantity/1 校验 + locale 显示预览（同一 core op → 与 CLI/MCP 同 value_digest/display_digest/display）。</summary>
    public CoreResponse QuantityValidate(string value, string unit, int decimals, string rounding, string scale, string locale)
    {
        var req = new JsonObject
        {
            ["value"] = value ?? "",
            ["unit"] = unit ?? "",
            ["precision"] = new JsonObject
            {
                ["decimals"] = decimals,
                ["rounding"] = string.IsNullOrWhiteSpace(rounding) ? "half_up" : rounding,
                ["scale"] = string.IsNullOrWhiteSpace(scale) ? "decimal" : scale,
            },
            ["locale"] = locale ?? "",
        };
        return _client.CallOp(CoreOps.op_quantity_validate, req);
    }

    /// <summary>V6-27 只读：locale display → 同 value/unit/precision 的 round-trip（非 canonical 由 core 报 NF-QTY-010）。</summary>
    public CoreResponse QuantityParse(string display, string locale, string rounding, string scale) =>
        _client.CallOp(CoreOps.op_quantity_parse, new JsonObject
        {
            ["display"] = display ?? "",
            ["locale"] = locale ?? "",
            ["rounding"] = string.IsNullOrWhiteSpace(rounding) ? "half_up" : rounding,
            ["scale"] = string.IsNullOrWhiteSpace(scale) ? "decimal" : scale,
        });

    /// <summary>V6-27 只读：声明的 locale 格式表（en-US/de-DE/zh-CN/fr-FR/ja-JP；未知 locale 不静默 fallback）。</summary>
    public CoreResponse QuantityLocales() => _client.CallOp(CoreOps.op_quantity_locales, new JsonObject());

    /// <summary>V6-27 只读：UCUM 子集单位/量纲/别名表（不做单位换算）。</summary>
    public CoreResponse QuantityUnits(string? dimension = null)
    {
        var req = new JsonObject();
        Opt(req, "dimension", dimension);
        return _client.CallOp(CoreOps.op_quantity_units, req);
    }
}
