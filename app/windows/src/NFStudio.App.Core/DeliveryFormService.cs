using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-29 交付形态注册表（nf-delivery-form/1）Studio 控制面：全部经同一 Rust 核心 op
/// （form-list / form-show / form-validate / form-check），不在 C# 另造 schema/digest/校验规则；
/// 与 CLI/MCP 同 registry_digest / form_digest / check_digest。全部只读（无写 op、免 consent）。
/// 新增形态只写数据：域包 forms/*.json（经已装域包/packages 写闸 consent 落盘）。
/// </summary>
public sealed class DeliveryFormService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public DeliveryFormService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    private CoreResponse Call(string op, JsonObject req) => _client.Call(op, req);

    /// <summary>只读：合并注册表（builtin longform/cards/qa + 已装域包 forms；冲突/坏数据列出）。</summary>
    public CoreResponse List() => Call("form-list", new JsonObject { ["root"] = _home });

    /// <summary>只读：一个已注册形态（units/order/target_formats/checks/source/form_digest）。</summary>
    public CoreResponse Show(string id, string? version = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(version)) req["version"] = version!.Trim();
        return Call("form-show", req);
    }

    /// <summary>只读：校验 nf-delivery-form/1 草稿（schema + required/order 一致 + checks 白名单 + digest）。</summary>
    public CoreResponse Validate(JsonObject draft) =>
        Call("form-validate", new JsonObject { ["form"] = draft.DeepClone() });

    /// <summary>只读：按已注册形态校验交付单元 → nf-delivery-form-check/1（issues: code/path/unit_id/message/fix）。</summary>
    public CoreResponse Check(string id, JsonArray units, JsonArray? formats = null, string? version = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["units"] = units.DeepClone() };
        if (formats is not null) req["formats"] = formats.DeepClone();
        if (!string.IsNullOrWhiteSpace(version)) req["version"] = version!.Trim();
        return Call("form-check", req);
    }
}
