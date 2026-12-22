using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-49 约束包（nf-constraint-pack/1 · nf-constraint-report/1 · nf-constraint-list/1 · nf-constraint-validate/1 · nf-constraint-attachment/1）Studio 控制面：
/// 全部经同一 Rust 核心 op：constraint-pack-list / constraint-pack-show / constraint-pack-validate / constraint-eval / constraint-attach / constraint-pack-save。
/// 不在 C# 侧另算 digest/判定/定位：pack_digest、规则判定（必需词/禁止词/必含字段/长度/语气/引用）、违规 rule_id/path/offset/line/column/match/context、
/// report_digest 都由 core 产出；页面只展示包列表、规则清单、检测结果与违规定位、启用/禁用开关。
/// 读 op（show/list/validate/eval）零写；写 op constraint-attach（capability edit + consent）生成新 task 版本（旧任务文件不变=旧引用 pinned）。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面）。
/// </summary>
public sealed class ConstraintService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ConstraintService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonNode? TryParse(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        try { return JsonNode.Parse(json!)?.DeepClone(); } catch { return null; }
    }

    /// <summary>只读：扫 &lt;root&gt;/constraint-packs/&lt;id&gt;/&lt;version&gt;.json 列包（坏/被改进 invalid 不静默跳过）。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_constraint_pack_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：取包并展示规则清单（复核 schema/id+version/pack_digest；被改→NF-CPT-014）。</summary>
    public CoreResponse Show(string packId, string? version = null)
    {
        var req = new JsonObject { ["root"] = _home, ["pack_id"] = (packId ?? "").Trim() };
        var v = (version ?? "").Trim();
        if (v.Length > 0) req["version"] = v;
        return _client.CallOp(CoreOps.op_constraint_pack_show, req);
    }

    /// <summary>只读：校验内联包 JSON（或已存包 packId）→ nf-constraint-validate/1。</summary>
    public CoreResponse Validate(string? packJson = null, string? packId = null, string? version = null)
    {
        var req = new JsonObject { ["root"] = _home };
        var parsed = TryParse(packJson);
        if (parsed is not null) req["pack"] = parsed;
        var id = (packId ?? "").Trim();
        if (id.Length > 0) req["pack_id"] = id;
        var v = (version ?? "").Trim();
        if (v.Length > 0) req["version"] = v;
        return _client.CallOp(CoreOps.op_constraint_pack_validate, req);
    }

    /// <summary>只读：按已存约束包判定纯文本（--text → core 按 {"text": text} 判）→ nf-constraint-report/1；违规带 offset/line/column/context。</summary>
    public CoreResponse Eval(string packId, string? version, string text, string? disabledRulesCsv = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["pack_id"] = (packId ?? "").Trim(),
            ["text"] = text ?? "",
        };
        var v = (version ?? "").Trim();
        if (v.Length > 0) req["version"] = v;
        var dis = (disabledRulesCsv ?? "")
            .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (dis.Length > 0)
        {
            var arr = new JsonArray();
            foreach (var d in dis) arr.Add(d);
            req["disabled_rules"] = arr;
        }
        return _client.CallOp(CoreOps.op_constraint_eval, req);
    }

    /// <summary>只读：校验候选输出对象 JSON（--output）→ nf-constraint-report/1（支持 required_fields/显式 path）。</summary>
    public CoreResponse EvalOutput(string packId, string? version, string outputJson, string? disabledRulesCsv = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["pack_id"] = (packId ?? "").Trim(),
            ["output"] = TryParse(outputJson) ?? JsonValue.Create(outputJson ?? ""),
        };
        var v = (version ?? "").Trim();
        if (v.Length > 0) req["version"] = v;
        var dis = (disabledRulesCsv ?? "")
            .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (dis.Length > 0)
        {
            var arr = new JsonArray();
            foreach (var d in dis) arr.Add(d);
            req["disabled_rules"] = arr;
        }
        return _client.CallOp(CoreOps.op_constraint_eval, req);
    }

    /// <summary>
    /// 写 op（fs_write + capability edit + consent；confirm+reason 必填）：把 pinned 约束包与 disabled_rules 挂到槽位任务，
    /// 生成新 task_digest/id 的新任务版本（旧任务文件不变=旧引用仍钉旧包版本/摘要）。disabled_rules=挂接处启用/禁用开关（给完整列表）。
    /// </summary>
    public CoreResponse Attach(string packId, string? version, string taskId, string? disabledRulesCsv, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["target"] = "task",
            ["task_id"] = (taskId ?? "").Trim(),
            ["pack_id"] = (packId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
        };
        var v = (version ?? "").Trim();
        if (v.Length > 0) req["version"] = v;
        var dis = (disabledRulesCsv ?? "")
            .Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (dis.Length > 0)
        {
            var arr = new JsonArray();
            foreach (var d in dis) arr.Add(d);
            req["disabled_rules"] = arr;
        }
        return _client.CallOp(CoreOps.op_constraint_attach, req);
    }
}
