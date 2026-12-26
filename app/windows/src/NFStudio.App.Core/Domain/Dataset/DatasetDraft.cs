using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Dataset;

/// <summary>A-02：DatasetPage 的 typed 草稿（契约/绑定）；只在 App.Core 边界序列化成核心请求。</summary>
public sealed class DatasetContractDraft
{
    [JsonPropertyName("schema")] public string Schema { get; init; } = "nf-dataset-contract/1";
    [JsonPropertyName("id")] public string Id { get; init; } = "";
    [JsonPropertyName("title")] public string Title { get; init; } = "";
    [JsonPropertyName("version")] public string Version { get; init; } = "";
    [JsonPropertyName("columns")] public List<DatasetContractColumnDraft> Columns { get; init; } = new();
    [JsonPropertyName("primary_key")] public List<string>? PrimaryKey { get; init; }
}

public sealed class DatasetContractColumnDraft
{
    [JsonPropertyName("name")] public string Name { get; init; } = "";
    [JsonPropertyName("type")] public string Type { get; init; } = "";
    [JsonPropertyName("required")] public bool? Required { get; init; }
    [JsonPropertyName("unique")] public bool? Unique { get; init; }
    [JsonPropertyName("minimum")] public double? Minimum { get; init; }
    [JsonPropertyName("maximum")] public double? Maximum { get; init; }
    [JsonPropertyName("min_length")] public int? MinLength { get; init; }
    [JsonPropertyName("max_length")] public int? MaxLength { get; init; }
    [JsonPropertyName("enum")] public List<string>? EnumValues { get; init; }
    [JsonPropertyName("pattern")] public string? Pattern { get; init; }
}

public sealed class DatasetBindingDraft
{
    [JsonPropertyName("schema")] public string Schema { get; init; } = "nf-dataset-binding/1";
    [JsonPropertyName("id")] public string Id { get; init; } = "";
    [JsonPropertyName("slot")] public string Slot { get; init; } = "";
    [JsonPropertyName("target")] public DatasetBindingTargetDraft Target { get; init; } = new();
    [JsonPropertyName("scope")] public DatasetBindingScopeDraft Scope { get; init; } = new();
    [JsonPropertyName("template")] public string? Template { get; init; }
    [JsonPropertyName("roles")] public DatasetBindingRolesDraft? Roles { get; init; }
}

public sealed class DatasetBindingTargetDraft
{
    [JsonPropertyName("kind")] public string Kind { get; init; } = "";
    [JsonPropertyName("ref")] public string Ref { get; init; } = "";
}

public sealed class DatasetBindingScopeDraft
{
    [JsonPropertyName("columns")] public List<string> Columns { get; init; } = new();
    [JsonPropertyName("rows")] public DatasetBindingRowsDraft Rows { get; init; } = new();
}

public sealed class DatasetBindingRowsDraft
{
    [JsonPropertyName("mode")] public string Mode { get; init; } = "all";
    [JsonPropertyName("start")] public int? Start { get; init; }
    [JsonPropertyName("end")] public int? End { get; init; }
    [JsonPropertyName("indexes")] public List<int>? Indexes { get; init; }
    [JsonPropertyName("digests")] public List<string>? Digests { get; init; }
    [JsonPropertyName("where")] public JsonElement? Where { get; init; }
    [JsonPropertyName("values")] public JsonElement? Values { get; init; }
}

public sealed class DatasetBindingRolesDraft
{
    [JsonPropertyName("x")] public string? X { get; init; }
    [JsonPropertyName("y")] public List<string>? Y { get; init; }
    [JsonPropertyName("series")] public string? Series { get; init; }
    [JsonPropertyName("label")] public string? Label { get; init; }
}

/// <summary>页面控件的原始文本 -> typed 绑定草稿（同一套校验/报错文案）。</summary>
public sealed record DatasetBindingForm(
    string Id, string Slot, string Kind, string Ref, string ColumnsText, string RowsMode, string RowsValue,
    string Template, string X, string Y, string Series, string Label);

/// <summary>列定义/绑定草稿解析；抛出的 FormatException 文案与旧 DatasetPage 一致。</summary>
public static class DatasetDraftBuilder
{
    public static DatasetContractDraft Contract(string idText, string titleText, string versionText, string columnsText, string primaryKeyText)
    {
        var id = (idText ?? "").Trim();
        var title = string.IsNullOrWhiteSpace(titleText) ? id : (titleText ?? "").Trim();
        var version = string.IsNullOrWhiteSpace(versionText) ? "1.0.0" : (versionText ?? "").Trim();
        var cols = new List<DatasetContractColumnDraft>();
        foreach (var raw in (columnsText ?? "").Replace("\r", "").Split('\n'))
        {
            var line = raw.Trim();
            if (line.Length == 0 || line.StartsWith("#")) continue;
            cols.Add(ParseColumn(line));
        }
        var pk = (primaryKeyText ?? "").Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToList();
        return new DatasetContractDraft
        {
            Id = id, Title = title, Version = version, Columns = cols,
            PrimaryKey = pk.Count > 0 ? pk : null,
        };
    }

    private static DatasetContractColumnDraft ParseColumn(string line)
    {
        var parts = line.Split(':');
        if (parts.Length < 2) throw new FormatException(CoreUxText.Format("UxCode_Dataset_DraftBadLine", line));
        string? required = null, unique = null, pattern = null;
        double? min = null, max = null;
        int? minLen = null, maxLen = null;
        List<string>? enums = null;
        for (var i = 2; i < parts.Length; i++)
        {
            var tok = parts[i].Trim();
            if (tok.Length == 0) continue;
            if (tok == "required") { required = "true"; continue; }
            if (tok == "unique") { unique = "true"; continue; }
            if (tok.StartsWith("min=")) { min = double.Parse(tok.Substring(4), CultureInfo.InvariantCulture); continue; }
            if (tok.StartsWith("max=")) { max = double.Parse(tok.Substring(4), CultureInfo.InvariantCulture); continue; }
            if (tok.StartsWith("minlen=")) { minLen = int.Parse(tok.Substring(7), CultureInfo.InvariantCulture); continue; }
            if (tok.StartsWith("maxlen=")) { maxLen = int.Parse(tok.Substring(7), CultureInfo.InvariantCulture); continue; }
            if (tok.StartsWith("enum="))
            {
                enums = new List<string>();
                foreach (var v in tok.Substring(5).Split('|'))
                {
                    if (v.Trim().Length > 0) enums.Add(v.Trim());
                }
                continue;
            }
            if (tok.StartsWith("pattern="))
            {
                pattern = string.Join(":", parts.Skip(i).ToArray()).Substring(8);
                break;
            }
            throw new FormatException(CoreUxText.Format("UxCode_Dataset_DraftUnknownConstraint", tok));
        }
        return new DatasetContractColumnDraft
        {
            Name = parts[0].Trim(), Type = parts[1].Trim(),
            Required = required == "true" ? true : null,
            Unique = unique == "true" ? true : null,
            Minimum = min, Maximum = max, MinLength = minLen, MaxLength = maxLen,
            EnumValues = enums, Pattern = pattern,
        };
    }

    public static DatasetBindingDraft Binding(DatasetBindingForm form)
    {
        var kind = form.Kind ?? "";
        var mode = form.RowsMode ?? "";
        if (mode.Length == 0) mode = "all";
        var value = (form.RowsValue ?? "").Trim();
        var rows = BuildRows(mode, value);
        var cols = (form.ColumnsText ?? "").Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToList();
        DatasetBindingRolesDraft? roles = null;
        if (kind == "chart")
        {
            var ys = (form.Y ?? "").Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToList();
            roles = new DatasetBindingRolesDraft
            {
                X = string.IsNullOrWhiteSpace(form.X) ? null : (form.X ?? "").Trim(),
                Y = ys.Count > 0 ? ys : null,
                Series = string.IsNullOrWhiteSpace(form.Series) ? null : (form.Series ?? "").Trim(),
                Label = string.IsNullOrWhiteSpace(form.Label) ? null : (form.Label ?? "").Trim(),
            };
        }
        return new DatasetBindingDraft
        {
            Id = (form.Id ?? "").Trim(),
            Slot = form.Slot ?? "",
            Target = new DatasetBindingTargetDraft { Kind = kind, Ref = (form.Ref ?? "").Trim() },
            Scope = new DatasetBindingScopeDraft { Columns = cols, Rows = rows },
            Template = kind == "text" && !string.IsNullOrWhiteSpace(form.Template) ? form.Template : null,
            Roles = roles,
        };
    }

    private static DatasetBindingRowsDraft BuildRows(string mode, string value)
    {
        switch (mode)
        {
            case "all":
                return new DatasetBindingRowsDraft { Mode = "all" };
            case "range":
                {
                    var p = value.Split(',').Select(x => int.Parse(x.Trim(), CultureInfo.InvariantCulture)).ToArray();
                    if (p.Length != 2) throw new FormatException(CoreUxText.Get("UxCode_Dataset_DraftRangeNeedsPair"));
                    return new DatasetBindingRowsDraft { Mode = "range", Start = p[0], End = p[1] };
                }
            case "index":
                return new DatasetBindingRowsDraft
                {
                    Mode = "index",
                    Indexes = value.Split(',').Where(x => x.Trim().Length > 0)
                        .Select(x => int.Parse(x.Trim(), CultureInfo.InvariantCulture)).ToList(),
                };
            case "digest":
                return new DatasetBindingRowsDraft
                {
                    Mode = "digest",
                    Digests = value.Split(',').Where(x => x.Trim().Length > 0).Select(x => x.Trim()).ToList(),
                };
            case "where":
                return new DatasetBindingRowsDraft
                {
                    Mode = "where",
                    Where = ParseArray(value, CoreUxText.Get("UxCode_Dataset_DraftWhereNeedsJsonArray")),
                };
            case "pk":
                return new DatasetBindingRowsDraft
                {
                    Mode = "pk",
                    Values = ParseArray(value, CoreUxText.Get("UxCode_Dataset_DraftPkNeedsJsonArray")),
                };
            default:
                throw new FormatException(CoreUxText.Format("UxCode_Dataset_DraftUnknownRowsMode", mode));
        }
    }

    private static JsonElement ParseArray(string value, string message)
    {
        using var doc = JsonDocument.Parse(value);
        if (doc.RootElement.ValueKind != JsonValueKind.Array) throw new FormatException(message);
        return doc.RootElement.Clone();
    }
}

/// <summary>App.Core 边界：typed 草稿/视图的序列化与核心响应反序列化。</summary>
public static class DatasetJson
{
    private static readonly JsonSerializerOptions Options = CreateOptions();

    private static JsonSerializerOptions CreateOptions()
    {
        var options = new JsonSerializerOptions
        {
            PropertyNameCaseInsensitive = false,
            DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
            NumberHandling = JsonNumberHandling.AllowReadingFromString,
        };
        options.Converters.Add(new DatasetBoolConverter());
        return options;
    }

    public static string ToJsonText<T>(T value) where T : class => JsonSerializer.Serialize(value, Options);

    public static JsonObject ToObject<T>(T value) where T : class =>
        (JsonSerializer.SerializeToNode(value, Options) as JsonObject) ?? new JsonObject();

    public static T? Read<T>(CoreResponse response) where T : class
    {
        var text = response.Result?.ToJsonString();
        if (string.IsNullOrEmpty(text)) return null;
        try { return JsonSerializer.Deserialize<T>(text, Options); }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }
}

/// <summary>与旧 PageUi.Truth 同样兼容 JSON 字符串 true/false 的布尔读取。</summary>
public sealed class DatasetBoolConverter : JsonConverter<bool>
{
    public override bool Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
    {
        if (reader.TokenType == JsonTokenType.True) return true;
        if (reader.TokenType == JsonTokenType.False) return false;
        if (reader.TokenType == JsonTokenType.String)
            return string.Equals(reader.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        if (reader.TokenType == JsonTokenType.Null) return false;
        reader.Skip();
        return false;
    }

    public override void Write(Utf8JsonWriter writer, bool value, JsonSerializerOptions options) =>
        writer.WriteBooleanValue(value);
}
