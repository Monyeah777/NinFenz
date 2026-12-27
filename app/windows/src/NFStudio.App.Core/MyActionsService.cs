using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-60 我的动作（用户组合）Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// my-action-save / my-action-update / my-action-list / my-action-show / my-action-run。
/// 动作只是已注册 op 的命名参数化组合（core 校验注册表白名单/params/{{param}}/禁 script-shell-eval 后门）；
/// list/show 只读零写；save/update 是写 op（fs_write + capability edit + consent + confirm=true + 非空 reason，核心校验）。
/// run：每步经同一 core op 分派层；只读步骤直接；写步骤必须显式 approveSteps 含该 step id（页面由用户逐个勾选，不自动批准）
/// + 会话 grant 允许该步 op 能力桶 + 该步有效参数已显式 confirm/reason；缺任一该步 blocked 并停（不自动补 consent/confirm）。
/// 失败给 step id/op/code/message/fix + completed_steps/pending_steps/run_digest。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态结构与测试断言，方案 §10 如实登记）。
/// </summary>
public sealed class MyActionsService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public MyActionsService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    /// <summary>写 op（fs_write + capability edit + consent + confirm + reason）：保存动作规格 {name,description?,params?,steps} → nf-my-action-operation/1。</summary>
    public CoreResponse Save(JsonObject action, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["action"] = action?.DeepClone(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        return _client.Call(CoreOps.op_my_action_save, req);
    }

    /// <summary>写 op（fs_write + capability edit + consent + confirm + reason）：以新完整规格更新并按版本保留历史 → nf-my-action-operation/1。</summary>
    public CoreResponse Update(string? name, string? id, JsonObject action, int? expectedVersion, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["action"] = action?.DeepClone(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        if (!string.IsNullOrWhiteSpace(name)) req["name"] = name.Trim();
        if (!string.IsNullOrWhiteSpace(id)) req["id"] = id.Trim();
        if (expectedVersion.HasValue && expectedVersion.Value > 0) req["expected_version"] = expectedVersion.Value;
        return _client.Call(CoreOps.op_my_action_update, req);
    }

    /// <summary>只读：扫 &lt;root&gt;/my-actions/actions/*.json 列出动作（坏/被改记录进 invalid 不静默跳过）→ nf-my-action-list/1。</summary>
    public CoreResponse List() =>
        _client.Call(CoreOps.op_my_action_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：按 name 或 id 展示动作（可指定历史 version），给 parameters 时预览有效参数/每步是否写 → nf-my-action-show/1。</summary>
    public CoreResponse Show(string? name, string? id, int? version, JsonObject? parameters)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(name)) req["name"] = name.Trim();
        if (!string.IsNullOrWhiteSpace(id)) req["id"] = id.Trim();
        if (version.HasValue && version.Value > 0) req["version"] = version.Value;
        if (parameters is not null) req["params"] = parameters.DeepClone();
        return _client.Call(CoreOps.op_my_action_show, req);
    }

    /// <summary>按序执行：只读步骤直接；写步骤只有显式列入 approveSteps 的 step id 才进入写门检查（grant + 显式 confirm/reason，不自动添加）。</summary>
    public CoreResponse Run(string? name, string? id, int? version, JsonObject? parameters, string[] approveSteps, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        if (!string.IsNullOrWhiteSpace(name)) req["name"] = name.Trim();
        if (!string.IsNullOrWhiteSpace(id)) req["id"] = id.Trim();
        if (version.HasValue && version.Value > 0) req["version"] = version.Value;
        if (parameters is not null) req["params"] = parameters.DeepClone();
        var approve = new JsonArray();
        foreach (var s in approveSteps ?? Array.Empty<string>())
        {
            if (!string.IsNullOrWhiteSpace(s)) approve.Add(s.Trim());
        }
        if (approve.Count > 0) req["approve_steps"] = approve;
        return _client.Call(CoreOps.op_my_action_run, req);
    }
}
