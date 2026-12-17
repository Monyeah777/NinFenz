using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-37 形态专用预览（nf-form-preview/1）Studio 控制面：全部经同一 Rust 核心 op
/// preview-build / preview-show / preview-verify / preview-source（全只读、免 consent）。
/// 不在 C# 另造视图/正文/摘要/parity 规则；与 CLI/MCP 同 preview_digest、export_parity、verify_digest、source_digest。
/// 形态化视图由核心决定：longform=blocks、cards=pages（分页）、qa=list；本服务只转发同一 op。
/// </summary>
public sealed class FormPreviewService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public FormPreviewService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    private CoreResponse Call(string op, JsonObject req) => _client.Call(op, req);

    private static string NormFormat(string? format) => string.IsNullOrWhiteSpace(format) ? "md" : format!.Trim();

    /// <summary>只读：从内联 artifact（nf-projection-graph/1 / nf-card-deck/1 / nf-qa-set/1）生成 nf-form-preview/1。</summary>
    public CoreResponse BuildArtifact(JsonObject artifact, string format = "md", int? pageCapacity = null, string? formId = null)
    {
        var req = new JsonObject { ["root"] = _home, ["artifact"] = artifact.DeepClone(), ["format"] = NormFormat(format) };
        if (pageCapacity.HasValue) req["page_capacity"] = pageCapacity.Value;
        if (!string.IsNullOrWhiteSpace(formId)) req["form_id"] = formId!.Trim();
        return Call("preview-build", req);
    }

    /// <summary>只读：按数据根里真实 artifact（--graph/--deck/--qaset，可 digest 历史快照）生成同一预览。</summary>
    public CoreResponse ShowArtifact(string kind, string id, string format = "md", int? pageCapacity = null, string? digest = null)
    {
        var art = new JsonObject { ["kind"] = (kind ?? "").Trim(), ["id"] = (id ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(digest)) art["digest"] = digest!.Trim();
        var req = new JsonObject { ["root"] = _home, ["artifact"] = art, ["format"] = NormFormat(format) };
        if (pageCapacity.HasValue) req["page_capacity"] = pageCapacity.Value;
        return Call("preview-show", req);
    }

    /// <summary>只读：longform 专用预览（projection_graph → blocks）；不是长文页套卡片。</summary>
    public CoreResponse BuildGraph(string id, string format = "md", string? digest = null) =>
        ShowArtifact("projection_graph", id, format, null, digest);

    /// <summary>只读：cards 专用预览（card_deck → pages 分页）。</summary>
    public CoreResponse BuildDeck(string id, string format = "md", int? pageCapacity = null, string? digest = null) =>
        ShowArtifact("card_deck", id, format, pageCapacity, digest);

    /// <summary>只读：qa 专用预览（qa_set → list 问答列表）。</summary>
    public CoreResponse BuildQaSet(string id, string format = "md", string? digest = null) =>
        ShowArtifact("qa_set", id, format, null, digest);

    /// <summary>只读：复核 preview（复算 digest/html/id、重跑真实 export parity、按 root 检查 stale 与来源锚点）。</summary>
    public CoreResponse Verify(JsonObject preview, string? kind = null, string? id = null)
    {
        var req = new JsonObject { ["preview"] = preview.DeepClone(), ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(kind) && !string.IsNullOrWhiteSpace(id))
            req["artifact"] = new JsonObject { ["kind"] = kind!.Trim(), ["id"] = id!.Trim() };
        return Call("preview-verify", req);
    }

    /// <summary>只读：按 item_id 或 anchor 回源（root 下真实读 point/computed/graph 文件并复算 digest → fresh/stale/missing）。</summary>
    public CoreResponse Source(JsonObject preview, string? itemId = null, string? anchor = null)
    {
        var req = new JsonObject { ["preview"] = preview.DeepClone(), ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(itemId)) req["item_id"] = itemId!.Trim();
        if (!string.IsNullOrWhiteSpace(anchor)) req["anchor"] = anchor!.Trim();
        return Call("preview-source", req);
    }
}
