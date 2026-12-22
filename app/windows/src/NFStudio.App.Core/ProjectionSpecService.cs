using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-35 形态投影声明（nf-projection-spec/1）Studio 控制面：全部经同一 Rust 核心 op
/// （projection-spec-list/show/validate/preview/apply），不在 C# 另造 schema/digest/校验/模板规则；
/// 与 CLI/MCP 同 spec_digest/graph_digest/preview_digest/projection_digest。
/// 读 op（list/show/validate/preview）免 consent 且零写盘；写 op（apply）必须显式确认并带 capability edit 授权。
/// 模板仅白名单 {placeholder}，不 eval；本服务不做任何表达式求值。
/// </summary>
public sealed class ProjectionSpecService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ProjectionSpecService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：builtin + &lt;root&gt;/projection-specs 声明列表（valid/spec_digest/rules/source；坏文件列 invalid）。</summary>
    public CoreResponse SpecList() => _client.CallOp(CoreOps.op_projection_spec_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：按 id 看一个已存声明（builtin spec_core_three / spec_longform_compact 或 root/projection-specs/id.json）。</summary>
    public CoreResponse SpecShow(string id) =>
        _client.CallOp(CoreOps.op_projection_spec_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：校验声明的 schema/form/unit/path/占位符/禁 eval/冲突/spec_digest。</summary>
    public CoreResponse SpecValidate(JsonObject spec) =>
        _client.CallOp(CoreOps.op_projection_spec_validate, new JsonObject { ["root"] = _home, ["spec"] = spec.DeepClone() });

    /// <summary>只读零写盘：按声明 + sources/source_graph 预览 would-be placements/rendered/digests/graph_digest。</summary>
    public CoreResponse SpecPreview(JsonObject spec, JsonArray? sources = null, string? sourceGraph = null, string? graphId = null, string? title = null)
    {
        var req = new JsonObject { ["root"] = _home, ["spec"] = spec.DeepClone() };
        if (sources is not null) req["sources"] = sources.DeepClone();
        if (!string.IsNullOrWhiteSpace(sourceGraph)) req["source_graph"] = sourceGraph!.Trim();
        if (!string.IsNullOrWhiteSpace(graphId)) req["graph_id"] = graphId!.Trim();
        if (!string.IsNullOrWhiteSpace(title)) req["title"] = title!.Trim();
        return _client.CallOp(CoreOps.op_projection_spec_preview, req);
    }

    /// <summary>写 op（需显式确认 consent + edit grant）：经 V6-30 projection-create 真实生成 graph；改声明 → 新 spec_digest → 新派生 graph id，旧 graph 不重写。</summary>
    public CoreResponse SpecApply(JsonObject spec, bool confirm, JsonArray? sources = null, string? sourceGraph = null, string? graphId = null, string? title = null)
    {
        var req = new JsonObject { ["root"] = _home, ["spec"] = spec.DeepClone(), ["confirm"] = confirm };
        if (sources is not null) req["sources"] = sources.DeepClone();
        if (!string.IsNullOrWhiteSpace(sourceGraph)) req["source_graph"] = sourceGraph!.Trim();
        if (!string.IsNullOrWhiteSpace(graphId)) req["graph_id"] = graphId!.Trim();
        if (!string.IsNullOrWhiteSpace(title)) req["title"] = title!.Trim();
        return _client.CallOp(CoreOps.op_projection_spec_apply, req);
    }
}
