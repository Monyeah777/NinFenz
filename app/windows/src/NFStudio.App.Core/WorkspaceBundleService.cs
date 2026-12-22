using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-59 工作区可携带包 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// workspace-bundle-export / workspace-bundle-import / workspace-bundle-verify /
/// workspace-bundle-show / workspace-bundle-list。
/// 不在 C# 侧另算 manifest_digest / zip sha256 / missing：导出、复核、导入、缺件与续跑状态全部由 core 产出；
/// 只读 op 零写 root；写 op（export/import，capability edit + consent）还需 confirm=true + 非空 reason，由核心校验；
/// 导入后 status=incomplete / ready_for_continue=false 时绝不显示成可续跑；完整包导入后由用户在页面上按既有命令继续 rebuild verify / impact analyze。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面，方案 §10 如实登记）。
/// </summary>
public sealed class WorkspaceBundleService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public WorkspaceBundleService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    /// <summary>写 op（fs_write + capability edit + consent + confirm + reason）：导出单项目确定性 zip 到 out（省略=默认 <root>/workspace-bundles/<bundle_id>.zip）。</summary>
    public CoreResponse Export(string orderId, string outPath, string projectId, string projectName, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["order_id"] = (orderId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        if (!string.IsNullOrWhiteSpace(outPath)) req["out"] = outPath.Trim();
        if (!string.IsNullOrWhiteSpace(projectId)) req["project_id"] = projectId.Trim();
        if (!string.IsNullOrWhiteSpace(projectName)) req["project_name"] = projectName.Trim();
        return _client.Call(CoreOps.op_workspace_bundle_export, req);
    }

    /// <summary>写 op（fs_write + edit + consent + confirm + reason）：校验 zip 后恢复到目标 root；冲突拒收零写；missing 非空仍 incomplete。</summary>
    public CoreResponse Import(string zipPath, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["zip"] = (zipPath ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        return _client.Call(CoreOps.op_workspace_bundle_import, req);
    }

    /// <summary>只读：复核外部 zip → nf-workspace-bundle-verify/1（逐文件 sha256/bytes、manifest_digest/bundle_id、安全 zip）。</summary>
    public CoreResponse VerifyZip(string zipPath) =>
        _client.Call(CoreOps.op_workspace_bundle_verify, new JsonObject { ["zip"] = (zipPath ?? "").Trim() });

    /// <summary>只读：复核已导入 root 的包与恢复后的文件 → nf-workspace-bundle-verify/1（被改/缺文件给 issues）。</summary>
    public CoreResponse VerifyImported(string bundleId) =>
        _client.Call(CoreOps.op_workspace_bundle_verify, new JsonObject { ["root"] = _home, ["bundle_id"] = (bundleId ?? "").Trim() });

    /// <summary>只读：查看外部 zip manifest 全量 → nf-workspace-bundle-show/1。</summary>
    public CoreResponse ShowZip(string zipPath) =>
        _client.Call(CoreOps.op_workspace_bundle_show, new JsonObject { ["zip"] = (zipPath ?? "").Trim() });

    /// <summary>只读：查看已导入 root 包 manifest 全量 + import_status → nf-workspace-bundle-show/1。</summary>
    public CoreResponse ShowImported(string bundleId) =>
        _client.Call(CoreOps.op_workspace_bundle_show, new JsonObject { ["root"] = _home, ["bundle_id"] = (bundleId ?? "").Trim() });

    /// <summary>只读：扫 <root>/workspace-bundles/*.zip → nf-workspace-bundle-list/1（坏包/坏回执进 invalid 不静默跳过）。</summary>
    public CoreResponse List() =>
        _client.Call(CoreOps.op_workspace_bundle_list, new JsonObject { ["root"] = _home });
}
