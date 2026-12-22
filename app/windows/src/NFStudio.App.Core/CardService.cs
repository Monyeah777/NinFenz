using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-31 长文→图文卡片（nf-card-rule/1 · nf-card-deck/1 · nf-card-diff/1）Studio 控制面：全部经同一 Rust 核心 op
/// （card-rule-list/rule-show/rule-validate/rule-save/project/show/list/history/diff/validate/reproject/tweak/reset），
/// 不在 C# 另造切片/来源解释/deck_digest/render_digest 规则；与 CLI/MCP 同 deck_digest / diff_digest。
/// 读 op 免 consent；写 op 必须 confirm=true（本页勾选确认）。
/// </summary>
public sealed class CardService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public CardService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：内置 one_point_cards 与 root/card-rules 自定义规则。</summary>
    public CoreResponse RuleList() => _client.CallOp(CoreOps.op_card_rule_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：看一条 nf-card-rule/1（cover/body/source_footnote/order/rule_digest）。</summary>
    public CoreResponse RuleShow(string id) => _client.CallOp(CoreOps.op_card_rule_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：校验 nf-card-rule/1 草稿（schema + order + cards form 可用 + digest 复算）。</summary>
    public CoreResponse RuleValidate(JsonObject rule) =>
        _client.CallOp(CoreOps.op_card_rule_validate, new JsonObject { ["root"] = _home, ["rule"] = rule.DeepClone() });

    /// <summary>写 op（confirm 必需）：保存自定义 rule 到 root/card-rules/&lt;id&gt;.json（内置不可覆盖）。</summary>
    public CoreResponse RuleSave(JsonObject rule, bool confirm = false, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["rule"] = rule.DeepClone(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_card_rule_save, req);
    }

    /// <summary>只读：校验 nf-card-deck/1（schema + 一卡一点/顺序/来源链/rationale + 摘要复算 + cards form-check 重算）。</summary>
    public CoreResponse Validate(JsonObject deck) =>
        _client.CallOp(CoreOps.op_card_validate, new JsonObject { ["root"] = _home, ["deck"] = deck.DeepClone() });

    /// <summary>写 op（confirm 必需）：从 V6-30 来源图的 point_unit sources 按 rule 生成 deck（封面→一卡一点→来源脚注）。</summary>
    public CoreResponse Project(string graphId, string? ruleId = null, bool confirm = false, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["graph_id"] = (graphId ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(ruleId)) req["rule_id"] = ruleId!.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_card_project, req);
    }

    /// <summary>只读：列出 root/card-decks/*.json 及 fresh/outdated/pending 摘要。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_card_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：看 deck 卡片序列/每卡 state/source_refs/rationale/tweak/pending diff/history；digest 读旧快照。</summary>
    public CoreResponse Show(string id, string? digest = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(digest)) req["digest"] = digest!.Trim();
        return _client.CallOp(CoreOps.op_card_show, req);
    }

    /// <summary>只读：旧 deck 快照列表（card-deck-history/&lt;id&gt;/&lt;digest&gt;.json）。</summary>
    public CoreResponse History(string id) => _client.CallOp(CoreOps.op_card_history, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：card-diff → nf-card-diff/1（changed before/after + source path、added、removed、unchanged）。</summary>
    public CoreResponse Diff(string fromId, string? fromDigest, string toId, string? toDigest)
    {
        var req = new JsonObject { ["root"] = _home, ["from_id"] = (fromId ?? "").Trim(), ["to_id"] = (toId ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(fromDigest)) req["from_digest"] = fromDigest!.Trim();
        if (!string.IsNullOrWhiteSpace(toDigest)) req["to_digest"] = toDigest!.Trim();
        return _client.CallOp(CoreOps.op_card_diff, req);
    }

    /// <summary>写 op（confirm 必需）：source/rule 变后重算并保留 tweak；只更新 changed/added/removed；fresh 字节不变；旧 deck 入 history。</summary>
    public CoreResponse Reproject(string id, bool confirm, string? expectDeckDigest = null, string? at = null, string? by = null, string? ruleId = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(ruleId)) req["rule_id"] = ruleId;
        if (!string.IsNullOrWhiteSpace(expectDeckDigest)) req["expect_deck_digest"] = expectDeckDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_card_reproject, req);
    }

    /// <summary>写 op（confirm 必需）：只改所选卡的 title/body/prefix/suffix/emphasis，保留 source_refs/source_digest/rule。</summary>
    public CoreResponse Tweak(string id, string cardId, JsonObject tweak, bool confirm, string? expectDeckDigest = null, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["card_id"] = (cardId ?? "").Trim(), ["tweak"] = tweak.DeepClone(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(expectDeckDigest)) req["expect_deck_digest"] = expectDeckDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_card_tweak, req);
    }

    /// <summary>写 op（confirm 必需）：清除所选卡 tweak，按所钉 source_digest 的 canonical 文本还原，来源链不变。</summary>
    public CoreResponse Reset(string id, string cardId, bool confirm, string? expectDeckDigest = null, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["card_id"] = (cardId ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(expectDeckDigest)) req["expect_deck_digest"] = expectDeckDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_card_reset, req);
    }
}
