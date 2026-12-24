using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.ObjectModeler;

/// <summary>JsonElement 读取助手：语义对齐旧页面 PageUi.S / Truth 的容错读取（缺键/null 给默认值）。</summary>
internal static class ObjectJsonRead
{
    private static readonly JsonSerializerOptions PrettyOptions = new() { WriteIndented = true };

    public static string Str(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var value)) return "";
        return StrValue(value);
    }

    public static string StrValue(JsonElement value) => ObjectValue.From(value).DisplayText;

    public static bool Bool(JsonElement obj, string name) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.True;

    public static int Int(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var value)) return 0;
        if (value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out var number)) return number;
        if (value.ValueKind == JsonValueKind.String &&
            int.TryParse(value.GetString(), NumberStyles.Integer, CultureInfo.InvariantCulture, out number)) return number;
        return 0;
    }

    public static long Long(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var value)) return 0;
        if (value.ValueKind == JsonValueKind.Number && value.TryGetInt64(out var number)) return number;
        if (value.ValueKind == JsonValueKind.String &&
            long.TryParse(value.GetString(), NumberStyles.Integer, CultureInfo.InvariantCulture, out number)) return number;
        return 0;
    }

    public static ObjectValue Value(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var value)) return ObjectValue.Missing;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return ObjectValue.Missing;
        return ObjectValue.From(value);
    }

    public static IReadOnlyList<JsonElement> Arr(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.Array)
            return Array.Empty<JsonElement>();
        var items = new List<JsonElement>();
        foreach (var item in value.EnumerateArray()) items.Add(item);
        return items;
    }

    public static JsonElement? Object(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.Object)
            return null;
        return value;
    }

    public static string PrettyObject(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object || !parent.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.Object)
            return "";
        return JsonSerializer.Serialize(value, PrettyOptions);
    }
}

/// <summary>A-02：核心 op 返回的 JsonElement → typed 视图（对象建模器所有 JSON 读取集中在此）。</summary>
public static partial class ObjectModelerParser
{
    public static ObjectIssueView ParseIssue(JsonElement issue) => new()
    {
        Code = ObjectJsonRead.Str(issue, "code"),
        Path = ObjectJsonRead.Str(issue, "path"),
        Message = ObjectJsonRead.Str(issue, "message"),
        Fix = ObjectJsonRead.Str(issue, "fix"),
    };

    public static IReadOnlyList<ObjectIssueView> ParseIssues(JsonElement parent, string name)
    {
        var issues = new List<ObjectIssueView>();
        foreach (var item in ObjectJsonRead.Arr(parent, name))
            if (item.ValueKind == JsonValueKind.Object) issues.Add(ParseIssue(item));
        return issues;
    }

    public static IReadOnlyList<string> ParseStringArray(JsonElement parent, string name)
    {
        var items = new List<string>();
        foreach (var item in ObjectJsonRead.Arr(parent, name)) items.Add(ObjectJsonRead.StrValue(item));
        return items;
    }

    public static ObjectTypeListView ParseTypeList(JsonElement root)
    {
        var types = new List<ObjectTypeRow>();
        foreach (var t in ObjectJsonRead.Arr(root, "types"))
        {
            if (t.ValueKind != JsonValueKind.Object) continue;
            types.Add(new ObjectTypeRow
            {
                Id = ObjectJsonRead.Str(t, "id"),
                Title = ObjectJsonRead.Str(t, "title"),
                Version = ObjectJsonRead.Str(t, "version"),
                Origin = ObjectJsonRead.Str(t, "origin"),
                FieldCount = ObjectJsonRead.Int(t, "field_count"),
                TypeDigest = ObjectJsonRead.Str(t, "type_digest"),
                SchemaDigest = ObjectJsonRead.Str(t, "schema_digest"),
                VersionsCount = ObjectJsonRead.Int(t, "versions_count"),
                Path = ObjectJsonRead.Str(t, "path"),
            });
        }
        var invalid = new List<ObjectInvalidFile>();
        foreach (var inv in ObjectJsonRead.Arr(root, "invalid"))
            if (inv.ValueKind == JsonValueKind.Object)
                invalid.Add(new ObjectInvalidFile(ObjectJsonRead.Str(inv, "path"), ObjectJsonRead.Str(inv, "code"), ObjectJsonRead.Str(inv, "message")));
        return new ObjectTypeListView { Types = types, Invalid = invalid };
    }

    public static ObjectFieldRef ParseFieldRef(JsonElement obj)
    {
        string? type = null;
        if (obj.TryGetProperty("type", out var typeValue) && typeValue.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined))
            type = ObjectJsonRead.StrValue(typeValue);
        string? scope = null;
        if (obj.TryGetProperty("scope", out var scopeValue) && scopeValue.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined))
            scope = ObjectJsonRead.StrValue(scopeValue);
        return new ObjectFieldRef(ObjectJsonRead.Str(obj, "kind"), type, scope);
    }

    public static ObjectFieldDefinition ParseField(JsonElement field)
    {
        var hasDefault = field.TryGetProperty("default", out var defaultValue);
        var hasEnum = field.TryGetProperty("enum", out var enumValue) && enumValue.ValueKind == JsonValueKind.Array;
        var options = new List<string>();
        if (hasEnum)
            foreach (var item in enumValue.EnumerateArray()) options.Add(ObjectJsonRead.StrValue(item));
        ObjectFieldRef? reference = null;
        if (field.TryGetProperty("ref", out var refValue) && refValue.ValueKind == JsonValueKind.Object)
            reference = ParseFieldRef(refValue);
        return new ObjectFieldDefinition
        {
            Name = ObjectJsonRead.Str(field, "name"),
            Label = ObjectJsonRead.Str(field, "label"),
            Type = ObjectJsonRead.Str(field, "type"),
            Required = ObjectJsonRead.Bool(field, "required"),
            HasDefault = hasDefault,
            Default = hasDefault ? ObjectValue.From(defaultValue) : ObjectValue.Missing,
            HasEnum = hasEnum,
            EnumOptions = options,
            MinLength = ObjectJsonRead.Value(field, "min_length"),
            MaxLength = ObjectJsonRead.Value(field, "max_length"),
            Minimum = ObjectJsonRead.Value(field, "minimum"),
            Maximum = ObjectJsonRead.Value(field, "maximum"),
            Pattern = ObjectJsonRead.Value(field, "pattern"),
            Ref = reference,
            Description = ObjectJsonRead.Str(field, "description"),
            RawJson = field.GetRawText(),
        };
    }

    public static ObjectTypeDefinition ParseTypeDefinition(JsonElement type)
    {
        var fields = new List<ObjectFieldDefinition>();
        foreach (var field in ObjectJsonRead.Arr(type, "fields"))
            if (field.ValueKind == JsonValueKind.Object) fields.Add(ParseField(field));
        var source = new ObjectTypeSource();
        if (type.ValueKind == JsonValueKind.Object && type.TryGetProperty("source", out var src) && src.ValueKind == JsonValueKind.Object)
        {
            source = new ObjectTypeSource
            {
                Kind = ObjectJsonRead.Str(src, "kind"),
                Id = ObjectJsonRead.Str(src, "id"),
                Path = ObjectJsonRead.Str(src, "path"),
                Digest = ObjectJsonRead.Str(src, "digest"),
            };
        }
        return new ObjectTypeDefinition
        {
            Id = ObjectJsonRead.Str(type, "id"),
            Title = ObjectJsonRead.Str(type, "title"),
            Version = ObjectJsonRead.Str(type, "version"),
            Description = ObjectJsonRead.Str(type, "description"),
            TypeDigest = ObjectJsonRead.Str(type, "type_digest"),
            RawJson = type.ValueKind == JsonValueKind.Object ? type.GetRawText() : "",
            Source = source,
            Fields = fields,
        };
    }

    public static ObjectFormFieldView ParseFormField(JsonElement field)
    {
        var hasDefault = field.TryGetProperty("default", out var defaultValue);
        var options = new List<string>();
        foreach (var option in ObjectJsonRead.Arr(field, "options"))
            if (option.ValueKind == JsonValueKind.Object) options.Add(ObjectJsonRead.Str(option, "value"));
        var minimum = ObjectValue.Missing;
        var maximum = ObjectValue.Missing;
        var maxLength = ObjectValue.Missing;
        if (field.TryGetProperty("constraints", out var constraints) && constraints.ValueKind == JsonValueKind.Object)
        {
            minimum = ObjectJsonRead.Value(constraints, "minimum");
            maximum = ObjectJsonRead.Value(constraints, "maximum");
            maxLength = ObjectJsonRead.Value(constraints, "max_length");
        }
        ObjectFieldRef? reference = null;
        if (field.TryGetProperty("ref", out var refValue) && refValue.ValueKind == JsonValueKind.Object)
            reference = ParseFieldRef(refValue);
        return new ObjectFormFieldView
        {
            Name = ObjectJsonRead.Str(field, "name"),
            Label = ObjectJsonRead.Str(field, "label"),
            Control = ObjectJsonRead.Str(field, "control"),
            Required = ObjectJsonRead.Bool(field, "required"),
            Description = ObjectJsonRead.Str(field, "description"),
            HasDefault = hasDefault,
            Default = hasDefault ? ObjectValue.From(defaultValue) : ObjectValue.Missing,
            Options = options,
            MinimumConstraint = minimum,
            MaximumConstraint = maximum,
            MaxLengthConstraint = maxLength,
            Ref = reference,
        };
    }

    public static ObjectFormView ParseForm(JsonElement form)
    {
        var fields = new List<ObjectFormFieldView>();
        foreach (var field in ObjectJsonRead.Arr(form, "fields"))
            if (field.ValueKind == JsonValueKind.Object) fields.Add(ParseFormField(field));
        return new ObjectFormView { TypeId = ObjectJsonRead.Str(form, "type"), Fields = fields };
    }
}
