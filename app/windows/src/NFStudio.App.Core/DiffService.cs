using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-43 产物 diff / 两次装配对照（nf-assembly-diff/1）Studio 控制面：
/// 全部经同一 Rust 核心 op diff-build/show/verify/list/save/accept/acceptance-list/acceptance-show/source。
/// 不在 C# 另算 digest / 对齐 / Myers 行级差异 / source 状态：全部由 core 产出。
/// build/show/verify/list/source 只读不写数据根、不改交付指针；save 需 confirm+reason；accept 必须显式 side=from|to + confirm（写 op：fs_write + capability edit + consent）。
/// </summary>
public sealed class DiffService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public DiffService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>把 CLI 形状的 kind:ref 规范成 core 的 from/to 输入对象（无前缀按形状猜 kind）。</summary>
    public static JsonObject ParseInput(string spec)
    {
        var raw = (spec ?? "").Trim();
        var kind = "";
        var r = raw;
        foreach (var k in new[] { "run", "output", "assembly" })
        {
            if (raw.StartsWith(k + ":", StringComparison.Ordinal)) { kind = k; r = raw[(k.Length + 1)..].Trim(); break; }
        }
        if (kind.Length == 0)
        {
            var norm = raw.Replace('\\', '/');
            var low = raw.ToLowerInvariant();
            if (norm.StartsWith("runs/", StringComparison.Ordinal) || norm.Contains("/runs/", StringComparison.Ordinal)) kind = "run";
            else if (low.EndsWith(".md", StringComparison.Ordinal) || low.EndsWith(".txt", StringComparison.Ordinal)) kind = "output";
            else kind = "assembly";
        }
        return new JsonObject { ["kind"] = kind, ["ref"] = r };
    }

    /// <summary>只读：比较两次装配/两个产物 → nf-assembly-diff/1（同输入同 report_digest；不写 root、不改交付指针）。</summary>
    public CoreResponse Build(string fromSpec, string toSpec, int? context = null)
    {
        var req = new JsonObject { ["root"] = _home, ["from"] = ParseInput(fromSpec), ["to"] = ParseInput(toSpec) };
        if (context.HasValue) req["context"] = context.Value;
        return _client.CallOp(CoreOps.op_diff_build, req);
    }

    /// <summary>只读：显示并复核已保存 diff 报告（被改/不自洽 → NF-AD-005）。</summary>
    public CoreResponse Show(string reportId) => _client.CallOp(CoreOps.op_diff_show, new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim() });

    /// <summary>只读：复核报告 + 当前 from/to 输入 digest → current/stale（旧报告不冒充当前）。</summary>
    public CoreResponse Verify(string reportId) => _client.CallOp(CoreOps.op_diff_verify, new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim() });

    /// <summary>只读：列出 root/assembly-diffs/*.json（valid/issues_count/summary/report_digest；坏文件不静默跳过）。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_diff_list, new JsonObject { ["root"] = _home });

    /// <summary>写 op（confirm+reason）：保存前复核完整性后存 root/assembly-diffs/&lt;ad_id&gt;.json（同 id 异内容 NF-AD-009 不覆盖；不写交付指针）。</summary>
    public CoreResponse Save(JsonObject report, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["report"] = report.DeepClone(), ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(), ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_diff_save, req);
    }

    /// <summary>写 op（side + confirm）：显式接受 from|to 一侧为交付版 → nf-diff-accept/1 记录 + current.json 指针（缺 side NF-AD-011，缺 confirm NF-AD-012，stale NF-AD-013）。</summary>
    public CoreResponse Accept(string reportId, string side, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["id"] = (reportId ?? "").Trim(), ["side"] = (side ?? "").Trim(),
            ["confirm"] = confirm, ["reason"] = (reason ?? "").Trim(), ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_diff_accept, req);
    }

    /// <summary>只读：列出接受记录 + 当前交付版指针（valid/issues；坏记录/坏指针不静默跳过）。</summary>
    public CoreResponse ListAcceptances() => _client.CallOp(CoreOps.op_diff_acceptance_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：显示当前交付版接受记录（缺省/current）或按 ac_id 显示一条 nf-diff-accept/1。</summary>
    public CoreResponse ShowAcceptance(string? acceptanceId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(acceptanceId)) req["id"] = acceptanceId!.Trim();
        return _client.CallOp(CoreOps.op_diff_acceptance_show, req);
    }

    /// <summary>只读：把某条 change 的 before/after source_refs 回钉到当前源（fresh/stale/missing；不伪造链接）。</summary>
    public CoreResponse Source(string reportId, string changeId)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim(), ["change_id"] = (changeId ?? "").Trim() };
        return _client.CallOp(CoreOps.op_diff_source, req);
    }
}
