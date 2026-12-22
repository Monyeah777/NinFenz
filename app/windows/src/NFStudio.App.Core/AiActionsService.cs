using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-47 AI 动作 = 类型化操作（nf-ai-action/1 · nf-action-journal/1 · nf-ai-doc/1）Studio 控制面：
/// 全部经同一 Rust 核心 op：action-kinds / preview / show / journal / sessions / replay / verify /
/// apply / undo / redo / reject / session-undo。
/// 不在这里另算 digest：action_id/session_id、before_digest/after_digest、diff、affected、journal 链、replay/verify
/// 都由 core 产出；mutating kind 只能走注册白名单（slot-edit / block-rewrite / suggestion-insert / query / validate），
/// append-text 等未注册 kind 由 core 以 NF-ACT-002 拒绝。
/// </summary>
public sealed class AiActionsService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public AiActionsService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonNode? ParseJson(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        return JsonNode.Parse(json!)?.DeepClone();
    }

    /// <summary>只读：已注册 kind 白名单（5 个）+ mutating + arg_schema + kinds_digest。</summary>
    public CoreResponse Kinds() => _client.CallOp(CoreOps.op_action_kinds, new JsonObject { });

    /// <summary>只读：按 action_id 或 session_id+seq 显示动作投影（status/events/preview）。</summary>
    public CoreResponse Show(string? actionId, string? sessionId = null, int? seq = null)
    {
        var req = new JsonObject { ["root"] = _home };
        var id = (actionId ?? "").Trim();
        if (id.Length > 0) req["action_id"] = id;
        var sid = (sessionId ?? "").Trim();
        if (sid.Length > 0) req["session_id"] = sid;
        if (seq.HasValue) req["seq"] = seq.Value;
        return _client.CallOp(CoreOps.op_action_show, req);
    }

    /// <summary>只读：完整 append-only journal（entries seq/prev_digest/entry_digest + head/journal digest）。</summary>
    public CoreResponse Journal(string sessionId)
        => _client.CallOp(CoreOps.op_action_journal, new JsonObject { ["root"] = _home, ["session_id"] = (sessionId ?? "").Trim() });

    /// <summary>只读：列会话（坏/被改/缺 journal 进 invalid，不静默跳过）。</summary>
    public CoreResponse Sessions() => _client.CallOp(CoreOps.op_action_sessions, new JsonObject { ["root"] = _home });

    /// <summary>只读：从 journal 事件重建 target digest 并与记录/live 比对。</summary>
    public CoreResponse Replay(string sessionId, int? toSeq = null)
    {
        var req = new JsonObject { ["root"] = _home, ["session_id"] = (sessionId ?? "").Trim() };
        if (toSeq.HasValue) req["to_seq"] = toSeq.Value;
        return _client.CallOp(CoreOps.op_action_replay, req);
    }

    /// <summary>只读：核验 journal 摘要链与 live target 摘要。</summary>
    public CoreResponse Verify(string? sessionId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        var sid = (sessionId ?? "").Trim();
        if (sid.Length > 0) req["session_id"] = sid;
        return _client.CallOp(CoreOps.op_action_verify, req);
    }

    /// <summary>写（只写 journal preview 事件，不写 target；query/validate 只读零写）：注册 kind 的 preview。</summary>
    public CoreResponse Preview(string kind, string target, string argsJson, string actor, string? model = null, string? provider = null, string? sessionId = null, string? goal = null)
    {
        var a = new JsonObject { ["agent"] = string.IsNullOrWhiteSpace(actor) ? "agent:studio" : actor!.Trim() };
        if (!string.IsNullOrWhiteSpace(model)) a["model"] = model!.Trim();
        if (!string.IsNullOrWhiteSpace(provider)) a["provider"] = provider!.Trim();
        var req = new JsonObject
        {
            ["root"] = _home,
            ["kind"] = (kind ?? "").Trim(),
            ["target"] = (target ?? "").Trim(),
            ["args"] = ParseJson(argsJson) ?? new JsonObject(),
            ["actor"] = a,
            ["by"] = "studio",
        };
        var sid = (sessionId ?? "").Trim();
        if (sid.Length > 0) req["session_id"] = sid;
        if (!string.IsNullOrWhiteSpace(goal)) req["goal"] = goal!.Trim();
        return _client.CallOp(CoreOps.op_action_preview, req);
    }

    /// <summary>写门：confirm=true 才应用 previewed 动作（core 复核 before_digest + 契约后写 target 并 append apply）。</summary>
    public CoreResponse Apply(string actionId, bool confirm)
        => _client.CallOp(CoreOps.op_action_apply, new JsonObject { ["root"] = _home, ["action_id"] = (actionId ?? "").Trim(), ["confirm"] = confirm, ["by"] = "studio" });

    /// <summary>写门：confirm=true 撤销 applied 动作（恢复 before_text 并 append undo）。</summary>
    public CoreResponse Undo(string? actionId, string? sessionId, bool confirm)
    {
        var req = new JsonObject { ["root"] = _home, ["confirm"] = confirm, ["by"] = "studio" };
        var id = (actionId ?? "").Trim(); if (id.Length > 0) req["action_id"] = id;
        var sid = (sessionId ?? "").Trim(); if (sid.Length > 0) req["session_id"] = sid;
        return _client.CallOp(CoreOps.op_action_undo, req);
    }

    /// <summary>写门：confirm=true 重做 undone 动作（写回 after_text 并 append redo）。</summary>
    public CoreResponse Redo(string? actionId, string? sessionId, bool confirm)
    {
        var req = new JsonObject { ["root"] = _home, ["confirm"] = confirm, ["by"] = "studio" };
        var id = (actionId ?? "").Trim(); if (id.Length > 0) req["action_id"] = id;
        var sid = (sessionId ?? "").Trim(); if (sid.Length > 0) req["session_id"] = sid;
        return _client.CallOp(CoreOps.op_action_redo, req);
    }

    /// <summary>写（只 append reject 事件，不改 target）：需要非空 reason。</summary>
    public CoreResponse Reject(string actionId, string reason)
        => _client.CallOp(CoreOps.op_action_reject, new JsonObject { ["root"] = _home, ["action_id"] = (actionId ?? "").Trim(), ["reason"] = (reason ?? "").Trim(), ["by"] = "studio" });

    /// <summary>写门：整会话撤销到 to_seq（默认 0=初始）；confirm=true；按 apply 序号倒序 append undo。</summary>
    public CoreResponse SessionUndo(string sessionId, int toSeq, bool confirm)
        => _client.CallOp(CoreOps.op_action_session_undo, new JsonObject { ["root"] = _home, ["session_id"] = (sessionId ?? "").Trim(), ["to_seq"] = toSeq, ["confirm"] = confirm, ["by"] = "studio" });
}
