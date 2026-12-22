using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-32 长文→问答（nf-qa-rule/1 · nf-qa-set/1 · nf-qa-source-map/1）Studio 控制面：全部经同一 Rust 核心 op
/// （qa-rule-list/rule-show/rule-validate/rule-save/generate/show/list/history/source-map/validate/confirm/edit/delete/reproject），
/// 不在 C# 另造候选生成/source_refs/confirmed 门槛/set_digest 规则；与 CLI/MCP 同 set_digest / map_digest。
/// 读 op 免 consent；写 op 必须 confirm=true（本页勾选确认）。
/// </summary>
public sealed class QaService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public QaService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：内置 qa_one_per_point 与 root/qa-rules 自定义规则。</summary>
    public CoreResponse RuleList() => _client.CallOp(CoreOps.op_qa_rule_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：看一条 nf-qa-rule/1（question/answer/source_kind/status/max_items/rule_digest）。</summary>
    public CoreResponse RuleShow(string id) => _client.CallOp(CoreOps.op_qa_rule_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：校验 nf-qa-rule/1 草稿（schema + target_form=qa + 模板/variants + qa form 可用 + digest 复算）。</summary>
    public CoreResponse RuleValidate(JsonObject rule) =>
        _client.CallOp(CoreOps.op_qa_rule_validate, new JsonObject { ["root"] = _home, ["rule"] = rule.DeepClone() });

    /// <summary>写 op（confirm 必需）：保存自定义 rule 到 root/qa-rules/&lt;id&gt;.json（内置不可覆盖）。</summary>
    public CoreResponse RuleSave(JsonObject rule, bool confirm = false, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["rule"] = rule.DeepClone(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_qa_rule_save, req);
    }

    /// <summary>只读：列出 root/qa-sets/*.json 及 fresh/outdated/invalid、状态计数、pending 摘要。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_qa_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：看 set（state fresh/outdated/invalid、逐条 status/effective_status/state/source_refs、pending diff、history）；digest 读旧快照。</summary>
    public CoreResponse Show(string id, string? digest = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(digest)) req["digest"] = digest!.Trim();
        return _client.CallOp(CoreOps.op_qa_show, req);
    }

    /// <summary>只读：旧 set 快照列表（qa-set-history/&lt;id&gt;/&lt;digest&gt;.json）。</summary>
    public CoreResponse History(string id) => _client.CallOp(CoreOps.op_qa_history, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：双向 qa-source-map → nf-qa-source-map/1（source→items 列表/计数/path；missing；map_digest）。</summary>
    public CoreResponse SourceMap(string id, string? digest = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(digest)) req["digest"] = digest!.Trim();
        return _client.CallOp(CoreOps.op_qa_source_map, req);
    }

    /// <summary>只读：校验 nf-qa-set/1（schema + Q/A 成对 + source_refs 解析 + status gate + 摘要复算 + qa form-check 重算）。</summary>
    public CoreResponse Validate(JsonObject set) =>
        _client.CallOp(CoreOps.op_qa_validate, new JsonObject { ["root"] = _home, ["set"] = set.DeepClone() });

    /// <summary>写 op（confirm 必需）：从 V6-30 来源图 point_unit sources 按 rule 生成候选问答集（初始 candidate；qa form-check 通过才 ready）。</summary>
    public CoreResponse Generate(string graphId, string? ruleId = null, bool confirm = false, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["graph_id"] = (graphId ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(ruleId)) req["rule_id"] = ruleId!.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_qa_generate, req);
    }

    /// <summary>写 op（confirm 必需）：显式确认一条 item→confirmed；门槛：source_refs 有效且非 outdated、非 deleted。</summary>
    public CoreResponse Confirm(string id, string itemId, bool confirm, string? note = null, string? expectSetDigest = null, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["item_id"] = (itemId ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(note)) req["note"] = note;
        if (!string.IsNullOrWhiteSpace(expectSetDigest)) req["expect_set_digest"] = expectSetDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_qa_confirm, req);
    }

    /// <summary>写 op（confirm 必需）：改一条 item 的 question/answer；保留 source_refs/derived_from；status→needs_review；追加 edits/history。</summary>
    public CoreResponse Edit(string id, string itemId, string? question, string? answer, bool confirm, string? note = null, string? expectSetDigest = null, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["item_id"] = (itemId ?? "").Trim(), ["confirm"] = confirm };
        if (question is not null) req["question"] = question;
        if (answer is not null) req["answer"] = answer;
        if (!string.IsNullOrWhiteSpace(note)) req["note"] = note;
        if (!string.IsNullOrWhiteSpace(expectSetDigest)) req["expect_set_digest"] = expectSetDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_qa_edit, req);
    }

    /// <summary>写 op（confirm 必需）：删一条 item→deleted tombstone（不消失；保留来源/文本/历史；其它 item 不动）。</summary>
    public CoreResponse Delete(string id, string itemId, bool confirm, string? note = null, string? expectSetDigest = null, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["item_id"] = (itemId ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(note)) req["note"] = note;
        if (!string.IsNullOrWhiteSpace(expectSetDigest)) req["expect_set_digest"] = expectSetDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_qa_delete, req);
    }

    /// <summary>写 op（confirm 必需）：source/rule 变后重算（保留 edits；只更新 changed/added/removed；confirmed 遇源改版→needs_review；旧 set 入 history）。</summary>
    public CoreResponse Reproject(string id, bool confirm, string? expectSetDigest = null, string? at = null, string? by = null, string? ruleId = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(ruleId)) req["rule_id"] = ruleId;
        if (!string.IsNullOrWhiteSpace(expectSetDigest)) req["expect_set_digest"] = expectSetDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_qa_reproject, req);
    }
}
