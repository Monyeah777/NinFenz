using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-44 可变项声明（nf-runtime-variables/1）Studio 控制面：全部经同一 Rust 核心 op
/// var-resolve/show/list/usage/audit/diff/freeze/refresh。
/// 不在这里另算 digest：variables_digest/id、used_by 解析、artifact 核验与审计、diff 都由 core 产出；
/// 冻结/刷新走 confirm + reason（写 op：fs_write + capability edit + consent；同配置 freeze 幂等、旧快照不覆盖）。
/// </summary>
public sealed class VariablesService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public VariablesService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonNode? ParseVariables(string? variablesJson)
    {
        if (string.IsNullOrWhiteSpace(variablesJson)) return null;
        var node = JsonNode.Parse(variablesJson!);
        if (node is JsonObject obj && obj["variables"] is JsonArray arr) return arr.DeepClone();
        if (node is JsonArray a) return a.DeepClone();
        return node?.DeepClone();
    }

    /// <summary>只读：按声明解析当前值（变量声明 JSON 或 root 的 declaration.json；at 为显式时钟）。</summary>
    public CoreResponse Resolve(string? variablesJson = null, string? at = null)
    {
        var req = new JsonObject { ["root"] = _home };
        var vars = ParseVariables(variablesJson);
        if (vars is not null) { req.Remove("root"); req["variables"] = vars; }
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return _client.CallOp(CoreOps.op_var_resolve, req);
    }

    /// <summary>只读：显示清单（rv id / active；复算 variables_digest/id 自洽；逐变量值+used_by 使用位置）。</summary>
    public CoreResponse Show(string id)
        => _client.CallOp(CoreOps.op_var_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：列 runtime-variables 快照 + active 摘要 + runs 的 lock.json.runtime_variables 摘要。</summary>
    public CoreResponse List()
        => _client.CallOp(CoreOps.op_var_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：used_by 哪里用了「今天」；给 runDir 时核验 artifact 是否存在（resolved=true/false）。</summary>
    public CoreResponse Usage(string id, string? runDir = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "active").Trim() };
        if (!string.IsNullOrWhiteSpace(runDir)) req["run_dir"] = runDir!.Trim();
        return _client.CallOp(CoreOps.op_var_usage, req);
    }

    /// <summary>只读：扫 run 主内容产物对照 used_by（NF-VAR-020 未记录用法 / 021 artifact 缺失 / 022 声明未出现）。</summary>
    public CoreResponse Audit(string id, string? runDir = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "active").Trim() };
        if (!string.IsNullOrWhiteSpace(runDir)) req["run_dir"] = runDir!.Trim();
        return _client.CallOp(CoreOps.op_var_audit, req);
    }

    /// <summary>只读：两份清单按 name 对齐的变量级 diff。</summary>
    public CoreResponse Diff(JsonObject oldManifest, JsonObject newManifest)
        => _client.CallOp(CoreOps.op_var_diff, new JsonObject { ["old"] = oldManifest.DeepClone(), ["new"] = newManifest.DeepClone() });

    /// <summary>写 op（需 confirm+reason）：冻结当前值为 active（同配置幂等；写 runtime-variables/{declaration,<rv_id>,active}.json）。</summary>
    public CoreResponse Freeze(string? variablesJson, string? at, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        var vars = ParseVariables(variablesJson);
        if (vars is not null) req["variables"] = vars;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return _client.CallOp(CoreOps.op_var_freeze, req);
    }

    /// <summary>写 op（需 confirm+reason）：显式刷新（date/time 按 at；random draw+1；值变→新 id/digest，同值 changed=false）。</summary>
    public CoreResponse Refresh(string? variablesJson, string? at, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["confirm"] = confirm,
            ["reason"] = (reason ?? "").Trim(),
            ["by"] = "studio",
        };
        var vars = ParseVariables(variablesJson);
        if (vars is not null) req["variables"] = vars;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return _client.CallOp(CoreOps.op_var_refresh, req);
    }
}
