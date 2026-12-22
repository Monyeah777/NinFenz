using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-46 候选区与真源隔离（nf-candidate-batch/1 · nf-candidate-item/1 · nf-candidate-acceptance/1）Studio 控制面：
/// 全部经同一 Rust 核心 op candidate-list / show / diff / verify / submit / accept / reject / revise / discard。
/// 不在这里另算 digest：batch_id/candidate_id、item_digest/batch_digest、acceptance_digest、diff、issues 都由 core 产出；
/// submit/reject/revise/discard 只写 candidates/（不写 target）；只有 accept（confirm+reason+baseline 仍匹配+输出校验通过）
/// 才写 candidates/acceptances/ 并把 output.text 应用到 target（写 op：fs_write + capability edit + consent）。
/// </summary>
public sealed class CandidatesService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public CandidatesService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonNode? ParseJson(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        return JsonNode.Parse(json!)?.DeepClone();
    }

    private static JsonObject BuildOrigin(string? actor, string? provider, string? modelName, string? contextDigest)
    {
        var o = new JsonObject
        {
            ["actor"] = string.IsNullOrWhiteSpace(actor) ? "agent:studio" : actor!.Trim(),
            ["context_digest"] = (contextDigest ?? "").Trim(),
        };
        var m = new JsonObject();
        if (!string.IsNullOrWhiteSpace(provider)) m["provider"] = provider!.Trim();
        if (!string.IsNullOrWhiteSpace(modelName)) m["name"] = modelName!.Trim();
        if (m.Count > 0) o["model"] = m;
        return o;
    }

    /// <summary>只读：扫 candidates/batches 列候选/批次（坏/被改进 invalid，不静默跳过）。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_candidate_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：显示候选 cd_…（状态/revision/validation/diff/history/接受记录）或整批 cb_…。</summary>
    public CoreResponse Show(string id)
    {
        var key = (id ?? "").Trim();
        var req = new JsonObject { ["root"] = _home };
        if (key.StartsWith("cb_")) req["batch_id"] = key; else req["candidate_id"] = key;
        return _client.CallOp(CoreOps.op_candidate_show, req);
    }

    /// <summary>只读：候选 output.text 对 target baseline 的 before/after + Myers 行级 diff + stale。</summary>
    public CoreResponse Diff(string candidateId)
        => _client.CallOp(CoreOps.op_candidate_diff, new JsonObject { ["root"] = _home, ["candidate_id"] = (candidateId ?? "").Trim() });

    /// <summary>只读复核：batch_digest/item_digest/接受记录绑定/目标 applied 摘要；ok=false→exit 1 + issues。</summary>
    public CoreResponse Verify(string? id = null)
    {
        var req = new JsonObject { ["root"] = _home };
        var key = (id ?? "").Trim();
        if (key.StartsWith("cb_")) req["batch_id"] = key;
        else if (key.Length > 0) req["candidate_id"] = key;
        return _client.CallOp(CoreOps.op_candidate_verify, req);
    }

    /// <summary>写候选区（不改 target）：outputsJson 可以是数组（多候选）或单个输出对象；必填 actor+contextDigest（保留来源/模型/上下文）。</summary>
    public CoreResponse Submit(string target, string outputsJson, string? actor, string? provider, string? modelName, string? contextDigest, string? taskId = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["target"] = (target ?? "").Trim(),
            ["origin"] = BuildOrigin(actor, provider, modelName, contextDigest),
            ["by"] = "studio",
        };
        var parsed = ParseJson(outputsJson);
        if (parsed is JsonArray arr) req["outputs"] = arr.DeepClone();
        else if (parsed is not null) req["outputs"] = new JsonArray(parsed.DeepClone());
        if (!string.IsNullOrWhiteSpace(taskId)) req["task_id"] = taskId!.Trim();
        return _client.CallOp(CoreOps.op_candidate_submit, req);
    }

    /// <summary>写门（入稿）：confirm+reason；baseline 仍匹配且输出校验通过才写接受记录并应用 target；无效→rejected 零改 target。</summary>
    public CoreResponse Accept(string candidateId, bool confirm, string reason)
        => _client.CallOp(CoreOps.op_candidate_accept, new JsonObject
        {
            ["root"] = _home,
            ["candidate_id"] = (candidateId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        });

    /// <summary>写候选区：pending/needs_revision→rejected（不进源、不改 target）；需 reason。</summary>
    public CoreResponse Reject(string candidateId, string reason)
        => _client.CallOp(CoreOps.op_candidate_reject, new JsonObject
        {
            ["root"] = _home,
            ["candidate_id"] = (candidateId ?? "").Trim(),
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        });

    /// <summary>写候选区：带 output→revision+1 归档 history→pending；不带 output→needs_revision；需 reason。</summary>
    public CoreResponse Revise(string candidateId, string? outputJson, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["candidate_id"] = (candidateId ?? "").Trim(),
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        var o = ParseJson(outputJson);
        if (o is not null) req["output"] = o.DeepClone();
        return _client.CallOp(CoreOps.op_candidate_revise, req);
    }

    /// <summary>写候选区：整批丢弃所有 pending/needs_revision（accepted 保留；不改 target）；需 reason。</summary>
    public CoreResponse Discard(string batchId, string reason)
        => _client.CallOp(CoreOps.op_candidate_discard, new JsonObject
        {
            ["root"] = _home,
            ["batch_id"] = (batchId ?? "").Trim(),
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        });
}
