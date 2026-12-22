using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-34 形态模板与样例（nf-form-template/1 · nf-form-sample/1）Studio 控制面：全部经同一 Rust 核心 op
/// （form-template-list/show/validate/start、form-sample-list/show/validate/verify/open/export），
/// 不在 C# 另造 schema/digest/校验规则；与 CLI/MCP 同 template_digest/sample_digest/verify_digest/registry_digest。
/// 读 op 免 consent；写 op（start/open/export）必须显式确认并带 capability edit 授权（核心 confirm 闸）。
/// </summary>
public sealed class FormTemplateService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public FormTemplateService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：模板注册表（builtin 3 + 已装域包 templates；缺模板/冲突/坏数据显式列出）。</summary>
    public CoreResponse TemplateList() => _client.CallOp(CoreOps.op_form_template_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：模板全文 + form_check + 关联样例。</summary>
    public CoreResponse TemplateShow(string id, string? version = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(version)) req["version"] = version!.Trim();
        return _client.CallOp(CoreOps.op_form_template_show, req);
    }

    /// <summary>只读：校验 nf-form-template/1 草稿。</summary>
    public CoreResponse TemplateValidate(JsonObject draft) =>
        _client.CallOp(CoreOps.op_form_template_validate, new JsonObject { ["root"] = _home, ["template"] = draft.DeepClone() });

    /// <summary>写 op（需显式确认 consent + edit grant）：以模板开新 nf-production-order/1；不修改模板/样例。</summary>
    public CoreResponse TemplateStart(string templateId, bool confirm) =>
        _client.CallOp(CoreOps.op_form_template_start, new JsonObject
        {
            ["root"] = _home, ["template_id"] = (templateId ?? "").Trim(), ["confirm"] = confirm,
        });

    /// <summary>只读：样例注册表（builtin 3 + 已装域包 samples；缺样例/冲突/坏数据显式列出）。</summary>
    public CoreResponse SampleList() => _client.CallOp(CoreOps.op_form_sample_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：样例全文（order/document/build/expected/source/sample_digest）。</summary>
    public CoreResponse SampleShow(string id) =>
        _client.CallOp(CoreOps.op_form_sample_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：校验 nf-form-sample/1 草稿。</summary>
    public CoreResponse SampleValidate(JsonObject draft) =>
        _client.CallOp(CoreOps.op_form_sample_validate, new JsonObject { ["root"] = _home, ["sample"] = draft.DeepClone() });

    /// <summary>只读：真实打开不变量 + 真实 can-build + 临时目录真实 export 比对 expected → nf-form-sample-verify/1。</summary>
    public CoreResponse SampleVerify(string id) =>
        _client.CallOp(CoreOps.op_form_sample_verify, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>写 op（需显式确认 consent + edit grant）：样例订单原样写入本机 orders/（不覆盖不同内容）。</summary>
    public CoreResponse SampleOpen(string id, bool confirm) =>
        _client.CallOp(CoreOps.op_form_sample_open, new JsonObject
        {
            ["root"] = _home, ["id"] = (id ?? "").Trim(), ["confirm"] = confirm,
        });

    /// <summary>写 op（需显式确认 consent + edit grant）：真实走 V6-10 export 写文件 + manifest.json。</summary>
    public CoreResponse SampleExport(string id, string format, bool confirm) =>
        _client.CallOp(CoreOps.op_form_sample_export, new JsonObject
        {
            ["root"] = _home, ["id"] = (id ?? "").Trim(), ["format"] = (format ?? "").Trim(), ["confirm"] = confirm,
        });
}
