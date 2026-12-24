using System.Text;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.ObjectModeler;

/// <summary>A-02：typed 草稿/字段 → 核心请求 JSON 文本（只在这里接触 JSON 编码，UI 不碰）。</summary>
public static class ObjectModelerJson
{
    public static string DraftToJson(ObjectTypeDraft draft)
    {
        using var stream = new MemoryStream();
        using (var writer = new Utf8JsonWriter(stream)) WriteDraft(writer, draft);
        return Encoding.UTF8.GetString(stream.ToArray());
    }

    public static void WriteDraft(Utf8JsonWriter writer, ObjectTypeDraft draft)
    {
        writer.WriteStartObject();
        writer.WriteString("schema", "nf-object-type/1");
        writer.WriteString("id", draft.Id);
        writer.WriteString("title", draft.Title);
        writer.WriteString("version", draft.Version);
        writer.WritePropertyName("fields");
        writer.WriteStartArray();
        foreach (var field in draft.Fields) WriteField(writer, field);
        writer.WriteEndArray();
        if (draft.Description.Length > 0) writer.WriteString("description", draft.Description);
        writer.WriteEndObject();
    }

    public static string FieldToJson(ObjectFieldDefinition field)
    {
        using var stream = new MemoryStream();
        using (var writer = new Utf8JsonWriter(stream)) WriteField(writer, field);
        return Encoding.UTF8.GetString(stream.ToArray());
    }

    public static void WriteField(Utf8JsonWriter writer, ObjectFieldDefinition field)
    {
        if (field.RawJson.Length > 0)
        {
            writer.WriteRawValue(field.RawJson);
            return;
        }
        writer.WriteStartObject();
        writer.WriteString("name", field.Name);
        writer.WriteString("label", field.Label);
        writer.WriteString("type", field.Type);
        if (field.Required) writer.WriteBoolean("required", true);
        WriteValue(writer, "default", field.Default, field.HasDefault);
        if (field.HasEnum)
        {
            writer.WritePropertyName("enum");
            writer.WriteStartArray();
            foreach (var option in field.EnumOptions) writer.WriteStringValue(option);
            writer.WriteEndArray();
        }
        WriteValue(writer, "min_length", field.MinLength, !field.MinLength.IsNull);
        WriteValue(writer, "max_length", field.MaxLength, !field.MaxLength.IsNull);
        WriteValue(writer, "minimum", field.Minimum, !field.Minimum.IsNull);
        WriteValue(writer, "maximum", field.Maximum, !field.Maximum.IsNull);
        WriteValue(writer, "pattern", field.Pattern, !field.Pattern.IsNull);
        if (field.Ref is { } r)
        {
            writer.WritePropertyName("ref");
            writer.WriteStartObject();
            writer.WriteString("kind", r.Kind);
            if (r.Type is not null) writer.WriteString("type", r.Type);
            if (r.Scope is not null) writer.WriteString("scope", r.Scope);
            writer.WriteEndObject();
        }
        if (field.Description.Length > 0) writer.WriteString("description", field.Description);
        writer.WriteEndObject();
    }

    private static void WriteValue(Utf8JsonWriter writer, string name, ObjectValue value, bool present)
    {
        if (!present) return;
        writer.WritePropertyName(name);
        value.WriteTo(writer);
    }
}
