using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-56 人工确认点（恒真）Studio 控制面（静态面）：全部经同一 Rust 核心 op——
/// human-confirm / human-confirm-batch / human-confirm-show / human-confirm-list / human-confirm-verify /
/// human-gate / human-gate-apply。不在 C# 侧自算 confirmation_digest / batch_digest / gate_digest / action_digest。
/// 具名人类 principal{id,kind:"human",name,role?}；机器/模型身份、空 reason、无 digest 由核心拒绝（NF-HC-002/003/004 零写）；
/// 批量必须逐项列全 subject digest（缺项/计数/一键/默认全选核心拒绝 NF-HC-020/021）；
/// 恒真门：AI-origin 无匹配 digest 的具名人类确认→blocked（accepted=true 不能绕过），
/// gate-apply export/deliver/mark-reviewed 仅 allow 才写回执（blocked→NF-HC-030 零写）；确认只增不改不删、被改 tamper fail。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面，方案 §10 如实登记）。
/// </summary>
public sealed class HumanConfirmationService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public HumanConfirmationService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonObject Subject(string kind, string id, string digest, string? path = null, bool? aiOrigin = null)
    {
        var s = new JsonObject
        {
            ["kind"] = (kind ?? "").Trim(),
            ["id"] = (id ?? "").Trim(),
            ["digest"] = (digest ?? "").Trim(),
            ["path"] = string.IsNullOrWhiteSpace(path) ? null : path.Trim(),
        };
        if (aiOrigin.HasValue) s["ai_origin"] = aiOrigin.Value;
        return s;
    }

    private static JsonObject Principal(string id, string name, string? role)
    {
        var p = new JsonObject
        {
            ["id"] = (id ?? "").Trim(),
            ["kind"] = "human",
            ["name"] = (name ?? "").Trim(),
        };
        if (!string.IsNullOrWhiteSpace(role)) p["role"] = role.Trim();
        return p;
    }

    /// <summary>写 op（fs_write + capability edit + consent + confirm + 非空 reason）：单条具名人类确认 → nf-human-confirmation/1。</summary>
    public CoreResponse Confirm(string kind, string id, string digest, string principalId, string principalName,
        string role, string reason, bool confirm, string? path = null, string? at = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["subject"] = Subject(kind, id, digest, path),
            ["principal"] = Principal(principalId, principalName, role),
            ["reason"] = reason ?? "",
            ["confirm"] = confirm,
        };
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at.Trim();
        return _client.CallOp(CoreOps.op_human_confirm, req);
    }

    /// <summary>写 op：批量显式确认（subjects + 逐项 subject_digests 全列）→ 每项一条确认 + 批次记录；缺项/一键全选由核心拒。</summary>
    public CoreResponse Batch(JsonArray subjects, JsonArray subjectDigests, string principalId, string principalName,
        string role, string reason, bool confirm, string? at = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["subjects"] = subjects?.DeepClone(),
            ["subject_digests"] = subjectDigests?.DeepClone(),
            ["principal"] = Principal(principalId, principalName, role),
            ["reason"] = reason ?? "",
            ["confirm"] = confirm,
        };
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at.Trim();
        return _client.CallOp(CoreOps.op_human_confirm_batch, req);
    }

    /// <summary>只读恒真门：human-gate（action=export|deliver|mark-reviewed）→ decision allow/blocked + missing + confirmations。</summary>
    public CoreResponse Gate(string action, JsonArray subjects) => _client.CallOp(CoreOps.op_human_gate, new JsonObject
    {
        ["root"] = _home,
        ["action"] = (action ?? "").Trim(),
        ["subjects"] = subjects?.DeepClone(),
    });

    /// <summary>写 op：受门保护的 export/deliver/mark-reviewed；blocked→NF-HC-030 零写；allow→写 nf-human-gate-action/1。</summary>
    public CoreResponse GateApply(string action, JsonArray subjects, string reason, bool confirm, string by = "studio", string? at = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["action"] = (action ?? "").Trim(),
            ["subjects"] = subjects?.DeepClone(),
            ["reason"] = reason ?? "",
            ["confirm"] = confirm,
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at.Trim();
        return _client.CallOp(CoreOps.op_human_gate_apply, req);
    }

    /// <summary>只读：取回并复核单条确认（被改→NF-HC-040；缺→NF-HC-005）。</summary>
    public CoreResponse Show(string confirmationId) => _client.CallOp(CoreOps.op_human_confirm_show, new JsonObject
    {
        ["root"] = _home,
        ["confirmation_id"] = (confirmationId ?? "").Trim(),
    });

    /// <summary>只读：单条确认复核报告 nf-human-confirm-verify/1（ok=false + issues，不静默通过）。</summary>
    public CoreResponse Verify(string confirmationId) => _client.CallOp(CoreOps.op_human_confirm_verify, new JsonObject
    {
        ["root"] = _home,
        ["confirmation_id"] = (confirmationId ?? "").Trim(),
    });

    /// <summary>只读：列已存确认/批次（坏或被改进 invalid 不静默跳过）。</summary>
    public CoreResponse List(string? subjectId = null, string? principalId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(subjectId)) req["subject_id"] = subjectId.Trim();
        if (!string.IsNullOrWhiteSpace(principalId)) req["principal_id"] = principalId.Trim();
        return _client.CallOp(CoreOps.op_human_confirm_list, req);
    }
}
