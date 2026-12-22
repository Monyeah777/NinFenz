using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-41 环境指纹（nf-environment-fingerprint/1 · nf-environment-diff/1）Studio 控制面：
/// 全部经同一 Rust 核心 op environment-capture/diff/show/list/save/rebuild。
/// 不在这里另算 digest：environment_digest/字段级 diff/归类 environment_difference vs content_difference 全部由 core 产出；
/// 保存走 confirm + reason（写 op：fs_write + capability edit + consent；同摘要幂等、不覆盖异内容）。
/// </summary>
public sealed class EnvironmentService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public EnvironmentService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：采集环境指纹（OS/arch/core/locale/timezone/fonts[] 清单 + digest）；不 dump 环境变量/密钥。</summary>
    public CoreResponse Capture(string? locale = null, string? timezone = null, int? fontsLimit = null)
    {
        var req = new JsonObject();
        if (!string.IsNullOrWhiteSpace(locale)) req["locale"] = locale!.Trim();
        if (!string.IsNullOrWhiteSpace(timezone)) req["timezone"] = timezone!.Trim();
        if (fontsLimit is int n && n >= 1 && n <= 2000) req["fonts_limit"] = n;
        return _client.CallOp(CoreOps.op_environment_capture, req);
    }

    /// <summary>只读：两份环境指纹字段级 old/new/equal/diff + fonts added/removed/changed + summary。</summary>
    public CoreResponse Diff(JsonObject oldFp, JsonObject newFp)
    {
        return _client.CallOp(CoreOps.op_environment_diff, new JsonObject { ["old"] = oldFp.DeepClone(), ["new"] = newFp.DeepClone() });
    }

    /// <summary>只读：显示已保存快照（root+id；复算 digest/id 自洽）。</summary>
    public CoreResponse Show(string envId)
    {
        return _client.CallOp(CoreOps.op_environment_show, new JsonObject { ["root"] = _home, ["id"] = (envId ?? "").Trim() });
    }

    /// <summary>只读：列出 <root>/environment-snapshots/ 快照与 runs 的环境摘要（坏/被改列 invalid 或 valid=false）。</summary>
    public CoreResponse List()
    {
        return _client.CallOp(CoreOps.op_environment_list, new JsonObject { ["root"] = _home });
    }

    /// <summary>写 op（需 confirm+reason）：保存指纹到 root/environment-snapshots/&lt;env_id&gt;.json；同摘要幂等、不覆盖异内容。</summary>
    public CoreResponse Save(JsonObject fingerprint, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["fingerprint"] = fingerprint.DeepClone(),
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        return _client.CallOp(CoreOps.op_environment_save, req);
    }

    /// <summary>只读：基于 V6-39 隔离重建，以 locale/timezone/align_baseline 覆盖重跑 → 新指纹 + 环境 diff + classification。</summary>
    public CoreResponse Rebuild(string orderId, string? locale = null, string? timezone = null, bool alignBaseline = false, string? run = null)
    {
        var req = new JsonObject { ["root"] = _home, ["order_id"] = (orderId ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(run)) req["run_id"] = run!.Trim();
        if (!string.IsNullOrWhiteSpace(locale)) req["locale"] = locale!.Trim();
        if (!string.IsNullOrWhiteSpace(timezone)) req["timezone"] = timezone!.Trim();
        if (alignBaseline) req["align_baseline"] = true;
        return _client.CallOp(CoreOps.op_environment_rebuild, req);
    }
}
