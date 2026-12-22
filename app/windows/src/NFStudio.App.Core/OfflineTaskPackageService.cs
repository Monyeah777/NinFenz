using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-53 CCOS 离线任务包 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// task-package-export / task-package-inspect / task-package-verify / task-package-list /
/// task-package-run-result / task-package-import-result / task-package-confirm /
/// task-package-result-show / task-package-result-verify / task-package-result-list。
/// 不在 C# 侧另算 package_digest / result_digest / output_digest / confirm_digest：导出/校验/导回/确认全部由 core 产出；
/// 只读 op 零写；写 op（export/import-result/confirm，capability edit + consent，还需 confirm=true + 非空 reason）由核心校验；
/// import-result 不会自动确认（status=pending_confirmation），confirm 必须由人显式给 by（机器/模型/自动身份被拒 NF-OTP-052），
/// 人的确认永久保留（重复 import 不降级、改签被拒 NF-OTP-047）。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面，方案 §10 如实登记）。
/// </summary>
public sealed class OfflineTaskPackageService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public OfflineTaskPackageService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>写 op（fs_write + capability edit + consent + confirm + reason）：导出确定性 zip 到 out（省略=默认 <root>/task-packages/<package_id>.zip）。</summary>
    public CoreResponse Export(string taskId, string callId, string outPath, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["task_id"] = (taskId ?? "").Trim(),
            ["call_id"] = (callId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        if (!string.IsNullOrWhiteSpace(outPath)) req["out"] = outPath.Trim();
        return _client.CallOp(CoreOps.op_task_package_export, req);
    }

    /// <summary>只读：安全解包并读取 manifest/entries → nf-offline-task-package-inspect/1（路径穿越/重名/zip bomb 等拒）。</summary>
    public CoreResponse Inspect(string zipPath) => _client.CallOp(CoreOps.op_task_package_inspect, new JsonObject { ["zip"] = (zipPath ?? "").Trim() });

    /// <summary>只读：完整复核 zip → nf-offline-task-package-verify/1（逐文件 sha256/task/context/profile/inputs；ok=false 给 issues）。</summary>
    public CoreResponse Verify(string zipPath) => _client.CallOp(CoreOps.op_task_package_verify, new JsonObject { ["zip"] = (zipPath ?? "").Trim() });

    /// <summary>只读：扫 <root>/task-packages/*.zip → nf-offline-task-package-list/1（坏包进 invalid 不静默跳过）。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_task_package_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：把已复核 V6-51 local-run 转成 nf-task-result/1 机器结果（status=completed、human_confirm=null；不写盘不确认）。</summary>
    public CoreResponse RunResult(string zipPath, string runId)
    {
        var req = new JsonObject { ["root"] = _home, ["run_id"] = (runId ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(zipPath)) req["zip"] = zipPath.Trim();
        return _client.CallOp(CoreOps.op_task_package_run_result, req);
    }

    /// <summary>写 op：导回外部 nf-task-result/1（result_file 或 stdin 由 CLI；Studio 走 result_file 路径）→ 校验摘要/输出合同；通过存 pending_confirmation。</summary>
    public CoreResponse ImportResult(string zipPath, string resultPath, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["zip"] = (zipPath ?? "").Trim(),
            ["result_file"] = (resultPath ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        return _client.CallOp(CoreOps.op_task_package_import_result, req);
    }

    /// <summary>写 op（独立显式人确认）：必须 confirm=true + 非空 reason + 人 by；机器/模型/自动身份被拒 NF-OTP-052；已确认改签被拒 NF-OTP-047。</summary>
    public CoreResponse Confirm(string resultId, string by, string reason, bool confirm)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["result_id"] = (resultId ?? "").Trim(),
            ["by"] = (by ?? "").Trim(),
            ["reason"] = reason ?? "",
            ["confirm"] = confirm,
        };
        return _client.CallOp(CoreOps.op_task_package_confirm, req);
    }

    /// <summary>只读：取回已存 result 并复核（被改/确认不一致 → NF-OTP-048）。</summary>
    public CoreResponse ResultShow(string resultId) => _client.CallOp(CoreOps.op_task_package_result_show, new JsonObject { ["root"] = _home, ["result_id"] = (resultId ?? "").Trim() });

    /// <summary>只读：复核已存 result 与独立确认记录 → nf-task-result-verify/1（ok=false 给 issues；pending 不是 confirmed）。</summary>
    public CoreResponse ResultVerify(string resultId) => _client.CallOp(CoreOps.op_task_package_result_verify, new JsonObject { ["root"] = _home, ["result_id"] = (resultId ?? "").Trim() });

    /// <summary>只读：扫 <root>/task-results/*.json → nf-task-result-list/1（列出 status/human_confirmed/confirmed_by）。</summary>
    public CoreResponse ResultList() => _client.CallOp(CoreOps.op_task_package_result_list, new JsonObject { ["root"] = _home });
}
