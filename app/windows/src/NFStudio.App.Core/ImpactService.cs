using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-40 输入→产物影响面（nf-change-impact/1）Studio 控制面：全部经同一 Rust 核心 op
/// impact-analyze / impact-report-show / impact-report-verify / impact-report-list / impact-report-save / impact-apply。
/// 不在这里另算 digest 或猜依赖：跨形态 affected、old→new digest、rebuild_plan 全部由 core 产出；
/// analyze 只读零写；apply/save 需显式 confirm + 非空 reason（写 op：fs_write + capability edit + consent）。
/// </summary>
public sealed class ImpactService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ImpactService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读预演：proposed change（kind/target/old_digest/new_digest）→ 跨形态影响清单；不写任何字节。</summary>
    public CoreResponse Analyze(string kind, string target, string oldDigest, string newDigest)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["kind"] = (kind ?? "").Trim(),
            ["target"] = (target ?? "").Trim(),
            ["old_digest"] = (oldDigest ?? "").Trim(),
            ["new_digest"] = (newDigest ?? "").Trim(),
            ["source"] = "studio",
        };
        return _client.CallOp(CoreOps.op_impact_analyze, req);
    }

    /// <summary>只读预演：直接传 V6-38 input-lock diff（nf-input-fingerprint-diff/1）。</summary>
    public CoreResponse AnalyzeDiff(JsonObject diff)
    {
        var req = new JsonObject { ["root"] = _home, ["diff"] = diff.DeepClone() };
        return _client.CallOp(CoreOps.op_impact_analyze, req);
    }

    /// <summary>只读：显示已保存/给定报告（复算 report_digest/id/summary/rebuild_plan 自洽）。</summary>
    public CoreResponse Show(string reportId)
        => _client.CallOp(CoreOps.op_impact_report_show, new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim() });

    /// <summary>只读：复核报告 + 给 root 时重扫证据快照（已变→stale，不假绿）。</summary>
    public CoreResponse Verify(string reportId)
        => _client.CallOp(CoreOps.op_impact_report_verify, new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim() });

    /// <summary>只读：列出 root/impact-reports 已保存报告（坏/被改列 invalid）。</summary>
    public CoreResponse List()
        => _client.CallOp(CoreOps.op_impact_report_list, new JsonObject { ["root"] = _home });

    /// <summary>写 op（需 confirm+reason）：保存报告到 root/impact-reports/&lt;imp_id&gt;.json；旧报告不覆盖。</summary>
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
        return _client.CallOp(CoreOps.op_impact_report_save, req);
    }

    /// <summary>写 op（需 confirm+reason）：只执行 rebuild_plan 中 auto 的 projection→card→qa reproject；失败整体回滚。</summary>
    public CoreResponse Apply(JsonObject report, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["report"] = report.DeepClone(),
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_impact_apply, req);
    }
}
