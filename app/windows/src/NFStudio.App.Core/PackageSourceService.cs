using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-20 离线包源 Studio 控制面：薄桥接同一 Rust 核心 op
/// package-source-list / package-source-show / package-installed-list / package-installed-show /
/// package-verify / package-audit-list（只读）与 package-install / package-upgrade / package-uninstall
/// （写：必须 confirm=true；MCP 侧另需 consent + capability grant）。
/// 不在 C# 另造验签/摘要规则；CLI/Studio/MCP 同 digest/records/audit；全程本地 folder/zip/installed，不联网。
/// </summary>
public sealed class PackageSourceService
{
    private readonly CoreNative _client;
    private readonly string _home;
    private readonly string? _repo;
    public string Root => _home;

    public PackageSourceService(CoreNative client, string? home = null, string? repo = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
        _repo = repo;
    }


    private static void Opt(JsonObject req, string key, string? value)
    {
        if (!string.IsNullOrWhiteSpace(value)) req[key] = value!.Trim();
    }

    /// <summary>只读源视图：本地 folder/zip（source）；source="installed" 时列已装区作为源。</summary>
    public CoreResponse SourceList(string source, string? trustRoot = null)
    {
        var req = new JsonObject { ["source"] = (source ?? "").Trim() };
        Opt(req, "trust_path", trustRoot);
        if (string.Equals((source ?? "").Trim(), "installed", StringComparison.OrdinalIgnoreCase)
            || (source ?? "").StartsWith("installed:", StringComparison.OrdinalIgnoreCase))
            req["root"] = _home;
        return _client.CallOp(CoreOps.op_package_source_list, req);
    }

    /// <summary>只读源内包详情：manifest/files/digest/signature/状态/来源。</summary>
    public CoreResponse SourceShow(string source, string id, string? version = null, string? trustRoot = null)
    {
        var req = new JsonObject { ["source"] = (source ?? "").Trim(), ["id"] = (id ?? "").Trim() };
        Opt(req, "version", version);
        Opt(req, "trust_path", trustRoot);
        if (string.Equals((source ?? "").Trim(), "installed", StringComparison.OrdinalIgnoreCase)
            || (source ?? "").StartsWith("installed:", StringComparison.OrdinalIgnoreCase))
            req["root"] = _home;
        return _client.CallOp(CoreOps.op_package_source_show, req);
    }

    /// <summary>只读已装列表（V6-20 安装库 + V6-17 已装域包）；给 source 时列出 available upgrades（不自动安装）。</summary>
    public CoreResponse Installed(string? source = null, string? trustRoot = null)
    {
        var req = new JsonObject { ["root"] = _home };
        Opt(req, "source", source);
        Opt(req, "trust_path", trustRoot);
        return _client.CallOp(CoreOps.op_package_installed_list, req);
    }

    /// <summary>只读已装详情（record= nf-package-install/1）。</summary>
    public CoreResponse Show(string id, string? version = null, string? trustRoot = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        Opt(req, "version", version);
        Opt(req, "trust_path", trustRoot);
        return _client.CallOp(CoreOps.op_package_installed_show, req);
    }

    /// <summary>验签 + 完整性复核：给 source → 候选；否则已装。缺信任根 → verdict=unverified（不冒充 verified）。</summary>
    public CoreResponse Verify(string id, string? version = null, string? source = null, string? trustRoot = null)
    {
        var req = new JsonObject { ["id"] = (id ?? "").Trim() };
        Opt(req, "version", version);
        Opt(req, "trust_path", trustRoot);
        if (!string.IsNullOrWhiteSpace(source))
        {
            req["source"] = source!.Trim();
            if (source.StartsWith("installed", StringComparison.OrdinalIgnoreCase)) req["root"] = _home;
        }
        else
        {
            req["root"] = _home;
        }
        return _client.CallOp(CoreOps.op_package_verify, req);
    }

    /// <summary>只读审计列表：install/upgrade/uninstall 事件（event_digest 可复算）。</summary>
    public CoreResponse Audit() => _client.CallOp(CoreOps.op_package_audit_list, new JsonObject { ["root"] = _home });

    private JsonObject WriteReq(bool confirm)
    {
        var req = new JsonObject { ["root"] = _home, ["confirm"] = confirm };
        Opt(req, "repo", _repo);
        return req;
    }

    /// <summary>显式安装（写 op：confirm 必须 true；坏签/未知根/吊销/回滚/同版本异内容拒装）。</summary>
    public CoreResponse Install(string source, string id, string? version, string? trustRoot, bool confirm)
    {
        var req = WriteReq(confirm);
        req["source"] = (source ?? "").Trim();
        req["id"] = (id ?? "").Trim();
        Opt(req, "version", version);
        Opt(req, "trust_path", trustRoot);
        return _client.CallOp(CoreOps.op_package_install, req);
    }

    /// <summary>显式升级到本地源里的更高版本（写 op：confirm 必须 true；旧版本/旧单/旧锁不变）。</summary>
    public CoreResponse Upgrade(string id, string source, string? version, string? trustRoot, bool confirm)
    {
        var req = WriteReq(confirm);
        req["id"] = (id ?? "").Trim();
        req["source"] = (source ?? "").Trim();
        Opt(req, "version", version);
        Opt(req, "trust_path", trustRoot);
        return _client.CallOp(CoreOps.op_package_upgrade, req);
    }

    /// <summary>只卸载该包/版本的安装记录与它自己的文件（写 op：confirm 必须 true；不回滚别的内容）。</summary>
    public CoreResponse Uninstall(string id, string? version, bool confirm, bool ackDependents = false)
    {
        var req = WriteReq(confirm);
        req["id"] = (id ?? "").Trim();
        Opt(req, "version", version);
        if (ackDependents) req["ack_dependents"] = true;
        return _client.CallOp(CoreOps.op_package_uninstall, req);
    }
}
