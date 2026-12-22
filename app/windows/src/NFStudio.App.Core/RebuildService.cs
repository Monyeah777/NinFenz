using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-39 重建验证（nf-rebuild-report/1）Studio 控制面：全部经同一 Rust 核心 op
/// rebuild-verify / rebuild-report-show / rebuild-report-verify / rebuild-report-list / rebuild-report-save。
/// 不在这里另算 digest 或伪造摘要：隔离重建/逐项 old→new digest 比对/first_diff 定位全部由 core 产出；
/// 保存走 confirm + reason（写 op：fs_write + capability edit + consent；旧报告不覆盖）。
/// </summary>
public sealed class RebuildService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public RebuildService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读一键重建验证：隔离临时目录按同输入真重建，逐 slot/file/output 比 old/new digest/bytes + first_diff。</summary>
    public CoreResponse Verify(string orderId, string? run = null, JsonObject? at = null)
    {
        var req = new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(run)) req["run_id"] = run!.Trim();
        return _client.CallOp(CoreOps.op_rebuild_verify, req);
    }

    /// <summary>只读：显示已保存报告（复算 report_digest/id 与 summary/verdict 自洽；被改拒绝）。</summary>
    public CoreResponse Show(string reportId)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim() };
        return _client.CallOp(CoreOps.op_rebuild_report_show, req);
    }

    /// <summary>只读：复核报告 + 给 root 时核对当前基线证据（stale → NF-RB-025）。</summary>
    public CoreResponse VerifyReport(string reportId)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim() };
        return _client.CallOp(CoreOps.op_rebuild_report_verify, req);
    }

    /// <summary>只读：列出 <root>/rebuild-reports/ 已保存报告（坏/被改列 invalid）。</summary>
    public CoreResponse List()
    {
        return _client.CallOp(CoreOps.op_rebuild_report_list, new JsonObject { ["root"] = _home });
    }

    /// <summary>写 op（需 confirm+reason）：保存报告到 root/rebuild-reports/&lt;rb_id&gt;.json；旧报告不覆盖。</summary>
    public CoreResponse Save(JsonObject report, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["report"] = report.DeepClone(),
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_rebuild_report_save, req);
    }
}
