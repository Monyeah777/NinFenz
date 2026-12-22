using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-54 最小读集路由 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// reading-set-build / reading-set-show / reading-set-verify / reading-set-list /
/// reading-set-gate / reading-set-cites / reading-set-save / reading-set-attach。
/// 不在 C# 侧另算 reading_set_digest / reading_set_id / gate_digest / cites_digest：build/verify/gate/cites 由 core 产出；
/// 只读 6 个 op 零写；写 op（save/attach，capability edit + consent + confirm=true + 非空 reason）由核心校验；
/// gate 缺/坏/stale/无挂接读集 → allowed=false blocked（UI 显示 missing+fix，不放行）；
/// cites 只允许引用读集 item id 并显示 cited/unused；本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面，§10 如实登记）。
/// </summary>
public sealed class ReadingSetService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ReadingSetService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonNode? ParseFile(string path)
    {
        try { return string.IsNullOrWhiteSpace(path) ? null : JsonNode.Parse(File.ReadAllText(path)); }
        catch { return null; }
    }

    /// <summary>只读零写：按 V6-45 任务 + 声明路由索引 + needs 生成 nf-reading-set/1（why 逐项、digest 可复现）。</summary>
    public CoreResponse Build(string taskId, string needsJson, string indexPath)
    {
        var req = new JsonObject { ["root"] = _home, ["task_id"] = (taskId ?? "").Trim(), ["by"] = "studio" };
        if (!string.IsNullOrWhiteSpace(needsJson)) req["needs"] = JsonNode.Parse(needsJson);
        if (!string.IsNullOrWhiteSpace(indexPath)) req["index_path"] = indexPath.Trim();
        return _client.CallOp(CoreOps.op_reading_set_build, req);
    }

    /// <summary>只读零写：按已存读集 id 取回并复核 nf-reading-set/1。</summary>
    public CoreResponse Show(string readingSetId) => _client.CallOp(CoreOps.op_reading_set_show, new JsonObject { ["root"] = _home, ["reading_set_id"] = (readingSetId ?? "").Trim() });

    /// <summary>只读零写：复核已存读集（schema/digest/id/重复/required/path/token）→ nf-reading-set-verify/1。</summary>
    public CoreResponse Verify(string readingSetId) => _client.CallOp(CoreOps.op_reading_set_verify, new JsonObject { ["root"] = _home, ["reading_set_id"] = (readingSetId ?? "").Trim() });

    /// <summary>只读零写：扫 reading-sets/*.json 列摘要（坏/被改进 invalid 不静默跳过）。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_reading_set_list, new JsonObject { ["root"] = _home });

    /// <summary>只读门禁：按任务挂接（taskId 非空）或已存读集（setId）判定 allowed；blocked 带 missing/fix。</summary>
    public CoreResponse Gate(string taskId, string readingSetId)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(taskId)) req["task_id"] = taskId.Trim();
        else req["reading_set_id"] = (readingSetId ?? "").Trim();
        return _client.CallOp(CoreOps.op_reading_set_gate, req);
    }

    /// <summary>只读：校验输出 citations 只可来自读集 item id，报告 cited/unused；unknown/not_included 给 issue。</summary>
    public CoreResponse Cites(string readingSetId, string outputPath, string citationsJson)
    {
        var req = new JsonObject { ["root"] = _home, ["reading_set_id"] = (readingSetId ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(outputPath))
        {
            var output = ParseFile(outputPath);
            if (output is not null) req["output"] = output;
        }
        else if (!string.IsNullOrWhiteSpace(citationsJson))
        {
            req["citations"] = JsonNode.Parse(citationsJson);
        }
        return _client.CallOp(CoreOps.op_reading_set_cites, req);
    }

    /// <summary>写 op（capability edit + consent + confirm=true + 非空 reason）：复核后存 reading-sets/&lt;id&gt;.json（不可变；同摘要幂等）。</summary>
    public CoreResponse Save(string setPath, bool confirm, string reason, string by = "studio")
    {
        var parsed = ParseFile(setPath);
        var req = new JsonObject
        {
            ["root"] = _home,
            ["reading_set"] = parsed,
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        return _client.CallOp(CoreOps.op_reading_set_save, req);
    }

    /// <summary>写 op（capability edit + consent + confirm=true + 非空 reason）：复核任务/读集 task_digest 一致后写任务→读集挂接指针。</summary>
    public CoreResponse Attach(string taskId, string readingSetId, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["task_id"] = (taskId ?? "").Trim(),
            ["reading_set_id"] = (readingSetId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        return _client.CallOp(CoreOps.op_reading_set_attach, req);
    }
}
