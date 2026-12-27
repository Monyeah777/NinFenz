using System.Security.Cryptography;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>一条 registry 能力在 Studio 目录里的只读投影（参数以 registry input_schema 为准）。</summary>
public sealed record StudioCapability(
    string Name,
    string Title,
    string Summary,
    string Risk,
    string SideEffect,
    string? Capability,
    bool ConsentRequired,
    bool Deprecated,
    string? ReplacedBy,
    IReadOnlyList<string> RequiredFields,
    IReadOnlyList<string> InputFields,
    IReadOnlyList<string> Surfaces)
{
    public string Describe()
    {
        var text = new StringBuilder();
        text.AppendLine(CoreUxText.Get("UxCode_CoreA_Capability_001") + Name + " · " + Title);
        text.AppendLine(CoreUxText.Get("UxCode_CoreA_Capability_002") + Risk + CoreUxText.Get("UxCode_CoreA_Capability_003") + SideEffect + " · capability: " + (Capability ?? "-")
            + " · consent_required: " + (ConsentRequired ? "true" : "false"));
        text.AppendLine(CoreUxText.Get("UxCode_CoreA_Capability_004") + string.Join(", ", Surfaces));
        text.AppendLine(CoreUxText.Get("UxCode_CoreA_Capability_005") + string.Join(", ", InputFields));
        text.AppendLine(CoreUxText.Get("UxCode_CoreA_Capability_006") + string.Join(", ", RequiredFields));
        text.AppendLine(Deprecated
            ? CoreUxText.Get("UxCode_CoreA_Capability_007") + (ReplacedBy ?? "-")
            : CoreUxText.Get("UxCode_CoreA_Capability_008"));
        text.AppendLine(Summary);
        return text.ToString();
    }
}

/// <summary>
/// Studio 读取 nf-capability-registry/1 的唯一入口：读全文、复算 canonical digest、
/// 对不上就拒绝（不展示可能过期的菜单）；搜索按 name/title/risk/capability/surfaces。
/// </summary>
public sealed class CapabilityCatalog
{
    public const string Schema = "nf-capability-registry/1";
    private static readonly JsonSerializerOptions StringOptions = new()
    {
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };

    public string RegistryVersion { get; }
    public string RegistryDigest { get; }
    public IReadOnlyList<StudioCapability> Entries { get; }

    private CapabilityCatalog(string version, string digest, IReadOnlyList<StudioCapability> entries)
    {
        RegistryVersion = version;
        RegistryDigest = digest;
        Entries = entries;
    }

    public static string DefaultPath => Path.Combine(AppContext.BaseDirectory, "capability-registry.json");

    public static CapabilityCatalog LoadDefault() => Load(DefaultPath);

    public static CapabilityCatalog Load(string path)
    {
        var raw = File.ReadAllText(path, Encoding.UTF8);
        using var doc = JsonDocument.Parse(raw);
        var root = doc.RootElement;
        var header = ReadHeader(root);
        if (!root.TryGetProperty("entries", out var entriesEl) || entriesEl.ValueKind != JsonValueKind.Array)
            throw new InvalidDataException(CoreUxText.Get("UxCode_CoreA_Capability_009"));
        return new CapabilityCatalog(header.Version, header.Digest, ReadEntries(entriesEl));
    }

    /// <summary>顶层形状 / schema / digest 校验，返回目录头字段。</summary>
    private static (string Version, string Digest) ReadHeader(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException(CoreUxText.Get("UxCode_CoreA_Capability_010"));
        var schema = root.TryGetProperty("schema", out var schemaEl) ? schemaEl.GetString() : null;
        if (schema != Schema)
            throw new InvalidDataException(CoreUxText.Get("UxCode_CoreA_Capability_011") + Schema);
        var version = root.TryGetProperty("version", out var v) ? v.GetString() ?? "" : "";
        var digest = root.TryGetProperty("registry_digest", out var d) ? d.GetString() ?? "" : "";
        if (digest.Length != 64 || !digest.All(c => "0123456789abcdef".Contains(c)))
            throw new InvalidDataException(CoreUxText.Get("UxCode_CoreA_Capability_012"));
        var actual = CanonicalDigest(root);
        if (!StringComparer.Ordinal.Equals(actual, digest))
            throw new InvalidDataException(CoreUxText.Get("UxCode_CoreA_Capability_013"));
        return (version, digest);
    }

    private static List<StudioCapability> ReadEntries(JsonElement entriesEl)
    {
        var entries = new List<StudioCapability>();
        var names = new HashSet<string>(StringComparer.Ordinal);
        foreach (var e in entriesEl.EnumerateArray())
        {
            if (e.ValueKind != JsonValueKind.Object) continue;
            entries.Add(ReadEntry(e, names));
        }
        return entries;
    }

    private static StudioCapability ReadEntry(JsonElement e, HashSet<string> names)
    {
        var name = e.TryGetProperty("name", out var n) ? n.GetString() ?? "" : "";
        if (name.Length == 0 || !names.Add(name))
            throw new InvalidDataException(CoreUxText.Get("UxCode_CoreA_Capability_014") + name);
        var ann = e.TryGetProperty("annotations", out var a) && a.ValueKind == JsonValueKind.Object ? a : default;
        var readOnly = ann.ValueKind == JsonValueKind.Object && ann.TryGetProperty("readOnlyHint", out var ro)
            && ro.ValueKind == JsonValueKind.True;
        var (inputFields, required) = ReadInputFields(e);
        var surfaces = ReadSurfaces(e);
        return new StudioCapability(
            name,
            e.TryGetProperty("title", out var t) ? t.GetString() ?? name : name,
            e.TryGetProperty("summary", out var su) ? su.GetString() ?? "" : "",
            readOnly ? CoreUxText.Get("UxCode_CoreA_Capability_015") : CoreUxText.Get("UxCode_CoreA_Capability_016"),
            e.TryGetProperty("side_effect", out var se) ? se.GetString() ?? "" : "",
            e.TryGetProperty("capability", out var c) && c.ValueKind == JsonValueKind.String ? c.GetString() : null,
            e.TryGetProperty("consent_required", out var cr) && cr.ValueKind == JsonValueKind.True,
            e.TryGetProperty("deprecated", out var dp) && dp.ValueKind == JsonValueKind.True,
            e.TryGetProperty("replaced_by", out var rp) && rp.ValueKind == JsonValueKind.String ? rp.GetString() : null,
            required,
            inputFields,
            surfaces);
    }

    private static (List<string> InputFields, List<string> Required) ReadInputFields(JsonElement e)
    {
        var inputFields = new List<string>();
        var required = new List<string>();
        if (!e.TryGetProperty("input_schema", out var inp) || inp.ValueKind != JsonValueKind.Object)
            return (inputFields, required);
        if (inp.TryGetProperty("properties", out var props) && props.ValueKind == JsonValueKind.Object)
            foreach (var p in props.EnumerateObject()) inputFields.Add(p.Name);
        if (inp.TryGetProperty("required", out var req) && req.ValueKind == JsonValueKind.Array)
            foreach (var r in req.EnumerateArray())
                if (r.ValueKind == JsonValueKind.String) required.Add(r.GetString() ?? "");
        return (inputFields, required);
    }

    private static List<string> ReadSurfaces(JsonElement e)
    {
        var surfaces = new List<string>();
        if (e.TryGetProperty("surfaces", out var surf) && surf.ValueKind == JsonValueKind.Object)
            foreach (var s in surf.EnumerateObject())
                if (s.Value.ValueKind != JsonValueKind.Null && s.Value.ValueKind != JsonValueKind.False)
                    surfaces.Add(s.Name);
        return surfaces;
    }

    public IReadOnlyList<StudioCapability> Search(string? query)
    {
        if (string.IsNullOrWhiteSpace(query)) return Entries;
        var q = query.Trim();
        return Entries.Where(e =>
            e.Name.Contains(q, StringComparison.OrdinalIgnoreCase) ||
            e.Title.Contains(q, StringComparison.OrdinalIgnoreCase) ||
            e.Summary.Contains(q, StringComparison.OrdinalIgnoreCase) ||
            e.Risk.Contains(q, StringComparison.OrdinalIgnoreCase) ||
            (e.Capability ?? "").Contains(q, StringComparison.OrdinalIgnoreCase) ||
            e.SideEffect.Contains(q, StringComparison.OrdinalIgnoreCase) ||
            e.Surfaces.Any(s => s.Contains(q, StringComparison.OrdinalIgnoreCase))).ToList();
    }

    /// <summary>与 Python canonical_bytes 同口径：对象键序、无空白、UTF-8；排除 registry_digest。</summary>
    public static string CanonicalDigest(JsonElement root)
    {
        var sb = new StringBuilder();
        if (root.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException(CoreUxText.Get("UxCode_CoreA_Capability_017"));
        WriteObject(root, sb, skipDigest: true);
        var bytes = Encoding.UTF8.GetBytes(sb.ToString());
        return Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    }

    private static void WriteObject(JsonElement obj, StringBuilder sb, bool skipDigest)
    {
        sb.Append('{');
        var first = true;
        foreach (var prop in obj.EnumerateObject().OrderBy(p => p.Name, StringComparer.Ordinal))
        {
            if (skipDigest && prop.Name == "registry_digest") continue;
            if (!first) sb.Append(',');
            first = false;
            sb.Append(JsonSerializer.Serialize(prop.Name, StringOptions));
            sb.Append(':');
            WriteValue(prop.Value, sb);
        }
        sb.Append('}');
    }

    private static void WriteValue(JsonElement value, StringBuilder sb)
    {
        switch (value.ValueKind)
        {
            case JsonValueKind.Object:
                WriteObject(value, sb, skipDigest: false);
                break;
            case JsonValueKind.Array:
                sb.Append('[');
                var first = true;
                foreach (var item in value.EnumerateArray())
                {
                    if (!first) sb.Append(',');
                    first = false;
                    WriteValue(item, sb);
                }
                sb.Append(']');
                break;
            case JsonValueKind.String:
                sb.Append(JsonSerializer.Serialize(value.GetString(), StringOptions));
                break;
            case JsonValueKind.Number:
                sb.Append(value.GetRawText());
                break;
            case JsonValueKind.True:
                sb.Append("true");
                break;
            case JsonValueKind.False:
                sb.Append("false");
                break;
            default:
                sb.Append("null");
                break;
        }
    }
}
