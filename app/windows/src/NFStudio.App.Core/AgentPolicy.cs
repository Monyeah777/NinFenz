using System.Text.Json;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core;

public enum AgentProfile
{
    Safe,
    Balanced,
    Power,
    Custom
}

public enum AgentOsScope
{
    Workspace,
    WorkspaceReadOnlySystem,
    Host,
    Task
}

public enum AgentAuditMode
{
    Off,
    Auto,
    On
}

/// <summary>四级 CCOS/Agent 策略（本地 UI 配置）；默认 Safe，危险档需要免责声明。</summary>
public sealed class AgentPolicy
{
    public string Schema { get; set; } = "nf-agent-policy/1";
    public AgentProfile Profile { get; set; } = AgentProfile.Safe;
    public AgentOsScope OsScope { get; set; } = AgentOsScope.Workspace;
    public AgentAuditMode Audit { get; set; } = AgentAuditMode.Off;
    public bool Evidence { get; set; }
    public bool DisclaimerAccepted { get; set; }
    public string? DisclaimerAcceptedAt { get; set; }
    public List<string> CustomGranted { get; set; } = new();
    public List<string> CustomDenied { get; set; } = new();
    public string UpdatedAt { get; set; } = DateTimeOffset.UtcNow.ToString("O");
}

public sealed record AgentPolicyResolution(
    AgentProfile EffectiveProfile,
    bool NeedsDisclaimer,
    bool ReadOnly,
    IReadOnlyList<string> Granted,
    IReadOnlyList<string> Denied,
    AgentOsScope OsScope,
    AgentAuditMode Audit,
    bool Evidence,
    string Summary);

/// <summary>策略落盘 + 解析；UI 不直接绕过解析结果。</summary>
public sealed class AgentPolicyStore
{
    private readonly string _path;

    public AgentPolicyStore(string? home = null)
    {
        var root = home ?? HomePaths.DataHome();
        Directory.CreateDirectory(root);
        _path = System.IO.Path.Combine(root, "agent-policy.json");
    }

    public string Path => _path;

    public AgentPolicy Load()
    {
        try
        {
            if (!File.Exists(_path)) return new AgentPolicy();
            var policy = JsonSerializer.Deserialize<AgentPolicy>(File.ReadAllText(_path), Options);
            return policy is { Schema: "nf-agent-policy/1" } ? policy : new AgentPolicy();
        }
        catch
        {
            return new AgentPolicy();
        }
    }

    public void Save(AgentPolicy policy)
    {
        policy.UpdatedAt = DateTimeOffset.UtcNow.ToString("O");
        var tmp = _path + ".tmp";
        AtomicFile.WriteAllText(tmp, JsonSerializer.Serialize(policy, Options));
        File.Move(tmp, _path, overwrite: true);
    }

    public static AgentPolicyResolution Resolve(AgentPolicy policy)
    {
        var effective = policy.Profile;
        var dangerous = effective is AgentProfile.Power or AgentProfile.Custom;
        var needsDisclaimer = dangerous && !policy.DisclaimerAccepted;
        if (needsDisclaimer) effective = AgentProfile.Safe;

        var granted = new List<string>();
        var denied = new List<string>();
        var readOnly = false;
        switch (effective)
        {
            case AgentProfile.Safe:
                readOnly = true;
                denied.AddRange(new[] { "run", "export", "import", "edit", "audit", "ccos", "network", "system", "host", "credentials", "publish" });
                break;
            case AgentProfile.Balanced:
                granted.AddRange(new[] { "run", "export", "import", "edit", "audit", "ccos" });
                denied.AddRange(new[] { "network", "system", "host", "credentials", "publish" });
                break;
            case AgentProfile.Power:
                granted.Add("*");
                break;
            case AgentProfile.Custom:
                granted.AddRange(policy.CustomGranted.Distinct());
                denied.AddRange(policy.CustomDenied.Distinct());
                break;
        }

        var os = effective == AgentProfile.Safe ? AgentOsScope.Workspace : policy.OsScope;
        var audit = effective == AgentProfile.Safe ? AgentAuditMode.Off : policy.Audit;
        var summary = needsDisclaimer
            ? "Power/Custom 需要免责声明；当前回退 Safe"
            : $"{effective} · {os} · audit {audit}";
        return new AgentPolicyResolution(effective, needsDisclaimer, readOnly, granted, denied, os, audit, policy.Evidence, summary);
    }

    public static System.Text.Json.Nodes.JsonObject ToJson(AgentPolicy policy) => new()
    {
        ["schema"] = "nf-agent-policy/1",
        ["id"] = "policy-main",
        ["default_profile"] = policy.Profile.ToString().ToLowerInvariant(),
        ["os_scope"] = policy.OsScope switch
        {
            AgentOsScope.WorkspaceReadOnlySystem => "workspace_system",
            AgentOsScope.Host => "host",
            AgentOsScope.Task => "task",
            _ => "workspace"
        },
        ["audit"] = policy.Audit.ToString().ToLowerInvariant(),
        ["evidence"] = policy.Evidence,
        ["disclaimer"] = new System.Text.Json.Nodes.JsonObject
        {
            ["accepted"] = policy.DisclaimerAccepted,
            ["accepted_at"] = policy.DisclaimerAcceptedAt
        },
        ["custom_granted"] = new System.Text.Json.Nodes.JsonArray(policy.CustomGranted.Select(x => (System.Text.Json.Nodes.JsonNode?)System.Text.Json.Nodes.JsonValue.Create(x)).ToArray()),
        ["custom_denied"] = new System.Text.Json.Nodes.JsonArray(policy.CustomDenied.Select(x => (System.Text.Json.Nodes.JsonNode?)System.Text.Json.Nodes.JsonValue.Create(x)).ToArray()),
        ["levels"] = new System.Text.Json.Nodes.JsonArray()
    };

    public static System.Text.Json.Nodes.JsonObject ToGrant(AgentPolicy policy)
    {
        var resolved = Resolve(policy);
        var granted = new System.Text.Json.Nodes.JsonArray();
        foreach (var item in resolved.Granted) granted.Add(item);
        var denied = new System.Text.Json.Nodes.JsonArray();
        foreach (var item in resolved.Denied) denied.Add(item);
        return new System.Text.Json.Nodes.JsonObject
        {
            ["schema"] = "nf-capability-grant/1",
            ["session"] = "workbench-agent",
            ["actor"] = new System.Text.Json.Nodes.JsonObject { ["kind"] = "ai", ["id"] = "ccos" },
            ["granted"] = granted,
            ["denied"] = denied,
            ["read_only"] = resolved.ReadOnly
        };
    }

    private static readonly JsonSerializerOptions Options = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.SnakeCaseLower) }
    };
}
