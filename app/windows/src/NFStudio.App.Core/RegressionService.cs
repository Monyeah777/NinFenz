using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-42 样例回归集（nf-regression-suite/1 · nf-regression-report/1）Studio 控制面：
/// 全部经同一 Rust 核心 op regression-suite-validate/show/list/save · regression-run · regression-report-show/verify/list/save · regression-deliverable。
/// 不在这里另算 digest：suite_digest/report_digest/逐例 pass/fail/diff/first_diff/deliverable 由 core 产出；
/// 只读 run 不写数据根（临时目录导出后清理）；保存 suite/报告走 confirm + reason（写 op：fs_write + capability edit + consent）。
/// </summary>
public sealed class RegressionService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public RegressionService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：校验 nf-regression-suite/1 草稿（schema/input_digest/expected/suite_digest）。</summary>
    public CoreResponse Validate(JsonObject suite)
    {
        return _client.CallOp(CoreOps.op_regression_suite_validate, new JsonObject { ["suite"] = suite.DeepClone() });
    }

    /// <summary>只读：列出 root/regression-suites/*.json（valid/issues/cases/pack/recipe/digest）。</summary>
    public CoreResponse ListSuites() => _client.CallOp(CoreOps.op_regression_suite_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：按 suite id 显示已保存 suite（复算校验不过 → NF-REG-003）。</summary>
    public CoreResponse ShowSuite(string suiteId)
    {
        return _client.CallOp(CoreOps.op_regression_suite_show, new JsonObject { ["root"] = _home, ["id"] = (suiteId ?? "").Trim() });
    }

    /// <summary>写 op（confirm+reason）：保存 suite 到 root/regression-suites/&lt;suite_id&gt;.json（同内容幂等、不覆盖异内容）。</summary>
    public CoreResponse SaveSuite(JsonObject suite, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["suite"] = suite.DeepClone(), ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(), ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_regression_suite_save, req);
    }

    /// <summary>只读执行：按 suite（id / JSON / 文件）真实调用既有 op → nf-regression-report/1；changed 只重跑受影响 case。</summary>
    public CoreResponse Run(string? suiteId, JsonObject? suite, string? suitePath, string? changed, bool save, bool confirm, string reason)
    {
        var req = new JsonObject { ["root"] = _home };
        if (suite is not null) req["suite"] = suite.DeepClone();
        else if (!string.IsNullOrWhiteSpace(suitePath)) req["suite_path"] = suitePath!.Trim();
        else if (!string.IsNullOrWhiteSpace(suiteId)) req["suite_id"] = suiteId!.Trim();
        if (!string.IsNullOrWhiteSpace(changed))
        {
            var arr = new JsonArray();
            foreach (var tok in changed!.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)) arr.Add(tok);
            req["changed"] = arr;
        }
        // 注意：core regression-run 不写 root（无 save 参数）；保存报告另走 regression-report-save（由 Code-behind 在显式确认 + 原因后调用）。
        return _client.CallOp(CoreOps.op_regression_run, req);
    }

    /// <summary>只读：列出 root/regression-reports/*.json（valid/verdict/passed/failed/skipped/digest）。</summary>
    public CoreResponse ListReports() => _client.CallOp(CoreOps.op_regression_report_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：显示并复核一份报告（被改/不自洽 → NF-REG-011）。</summary>
    public CoreResponse ShowReport(string reportId)
    {
        return _client.CallOp(CoreOps.op_regression_report_show, new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim() });
    }

    /// <summary>只读：复核报告完整性 + 当前 suite 是否仍同 digest（current/stale）。</summary>
    public CoreResponse VerifyReport(string reportId)
    {
        return _client.CallOp(CoreOps.op_regression_report_verify, new JsonObject { ["root"] = _home, ["id"] = (reportId ?? "").Trim() });
    }

    /// <summary>写 op（confirm+reason）：保存前复核完整性，存 root/regression-reports/&lt;rr_id&gt;.json（旧报告不覆盖）。</summary>
    public CoreResponse SaveReport(JsonObject report, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["report"] = report.DeepClone(), ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(), ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_regression_report_save, req);
    }

    /// <summary>只读交付门：无 suite / 0 case / 不可执行 / 版本不符 → deliverable=false + reason/fix。</summary>
    public CoreResponse Deliverable(string? packId, string? packVersion, string? recipeId, string? recipeVersion, string? suiteId)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(packId)) req["pack_id"] = packId!.Trim();
        if (!string.IsNullOrWhiteSpace(packVersion)) req["pack_version"] = packVersion!.Trim();
        if (!string.IsNullOrWhiteSpace(recipeId)) req["recipe_id"] = recipeId!.Trim();
        if (!string.IsNullOrWhiteSpace(recipeVersion)) req["recipe_version"] = recipeVersion!.Trim();
        if (!string.IsNullOrWhiteSpace(suiteId)) req["suite_id"] = suiteId!.Trim();
        return _client.CallOp(CoreOps.op_regression_deliverable, req);
    }
}
