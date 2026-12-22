using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-36 按形态起步（nf-start-state/1）Studio 控制面：全部经同一 Rust 核心 op
/// （start-options/new/choose/back/start/show），不在 C# 另造 options/digest/step_count/可装配声明；
/// 与 CLI/MCP 同 options_digest、state_digest、order_id、can_build verdict。
/// 首问是 V6-29 registry 的交付形态（longform/cards/qa + 已装域包自定义 forms）。
/// 读 op（options/show）免 consent；写 op（new/choose/back/start）必须显式勾选确认 + capability edit 授权（核心 confirm 闸）。
/// </summary>
public sealed class StartService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public StartService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private JsonObject RootReq() => new JsonObject { ["root"] = _home };

    /// <summary>只读：首问=交付形态，全部来自 V6-29 registry（含域包自定义 forms）；每项 source/template_count/sample_count。</summary>
    public CoreResponse Options() => _client.CallOp(CoreOps.op_start_options, RootReq());

    /// <summary>只读：按当前 state 恢复；返回 state/state_digest/choices/order_id/can_build/next[]。</summary>
    public CoreResponse StartShow(string stateId) => _client.CallOp(CoreOps.op_start_show, new JsonObject
    {
        ["root"] = _home, ["id"] = (stateId ?? "").Trim(),
    });

    /// <summary>只读：resume 与 show 是同一 core op（不写盘）；页面据 next[] 继续。</summary>
    public CoreResponse StartResume(string stateId) => StartShow(stateId);

    /// <summary>写 op（需 confirm=true）：创建 state（step 1/3, step_count=1）；options 快照来自 registry。</summary>
    public CoreResponse StartNew(bool confirm)
    {
        var req = RootReq(); req["confirm"] = confirm;
        return _client.CallOp(CoreOps.op_start_new, req);
    }

    /// <summary>写 op（需 confirm=true）：只接受已注册形态；选后返回该形态 templates/samples/blank/missing（step 2/3, step_count=2）。</summary>
    public CoreResponse StartChoose(string stateId, string formId, bool confirm, string? formVersion = null)
    {
        var req = RootReq();
        req["id"] = (stateId ?? "").Trim();
        req["form_id"] = (formId ?? "").Trim();
        req["confirm"] = confirm;
        if (!string.IsNullOrWhiteSpace(formVersion)) req["form_version"] = formVersion!.Trim();
        return _client.CallOp(CoreOps.op_start_choose, req);
    }

    /// <summary>写 op（需 confirm=true）：未创建前回 step1 重选形态（原选择 replaced 记入 history）；已创建拒绝。</summary>
    public CoreResponse StartBack(string stateId, bool confirm)
    {
        var req = RootReq();
        req["id"] = (stateId ?? "").Trim();
        req["confirm"] = confirm;
        return _client.CallOp(CoreOps.op_start_back, req);
    }

    /// <summary>
    /// 写 op（需 confirm=true）：第三步到真实 nf-production-order。
    /// kind=sample 需 sampleId（form-sample-open + 真实 order-can-build）；template 需 templateId（form-template-start）；
    /// blank 需 title（order-new + V6-29 delivery_form）。已创建同参数重复返回 already 同 order_id。
    /// </summary>
    public CoreResponse StartStart(string stateId, string kind, bool confirm, string? sampleId = null, string? templateId = null, string? title = null)
    {
        var req = RootReq();
        req["id"] = (stateId ?? "").Trim();
        req["kind"] = (kind ?? "").Trim();
        req["confirm"] = confirm;
        if (!string.IsNullOrWhiteSpace(sampleId)) req["sample_id"] = sampleId!.Trim();
        if (!string.IsNullOrWhiteSpace(templateId)) req["template_id"] = templateId!.Trim();
        if (!string.IsNullOrWhiteSpace(title)) req["title"] = title!.Trim();
        return _client.CallOp(CoreOps.op_start_start, req);
    }
}
