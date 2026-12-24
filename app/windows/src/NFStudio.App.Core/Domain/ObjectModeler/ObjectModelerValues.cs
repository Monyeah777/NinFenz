using System.Globalization;
using System.Text;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.ObjectModeler;

/// <summary>
/// A-02：对象建模器里「任意 JSON 值」的 typed 包装（字段 default / 实例字段值）。
/// 展示文案对齐旧页面的 ValText / DefaultText：string 取原文，bool 写 true/false，其它值写紧凑 JSON，null 写空串。
/// </summary>
public readonly struct ObjectValue
{
    private readonly JsonElement _raw;

    private ObjectValue(JsonElement raw)
    {
        _raw = raw;
    }

    public static ObjectValue Missing => default;

    public static ObjectValue From(JsonElement element)
    {
        if (element.ValueKind == JsonValueKind.Undefined) return default;
        return new ObjectValue(element.Clone());
    }

    public static ObjectValue FromString(string value) => From(JsonSerializer.SerializeToElement(value));
    public static ObjectValue FromBool(bool value) => From(JsonSerializer.SerializeToElement(value));
    public static ObjectValue FromInt64(long value) => From(JsonSerializer.SerializeToElement(value));
    public static ObjectValue FromDouble(double value) => From(JsonSerializer.SerializeToElement(value));

    /// <summary>旧页面 default 输入框语义：能解析成 JSON 字面量就用解析结果，否则退化为字符串。</summary>
    public static ObjectValue FromJsonLiteral(string text)
    {
        try
        {
            using var doc = JsonDocument.Parse(text);
            return From(doc.RootElement);
        }
        catch (JsonException)
        {
            return FromString(text);
        }
    }

    public JsonValueKind Kind => _raw.ValueKind;

    public bool IsNull => _raw.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined;

    public bool IsTrue => _raw.ValueKind == JsonValueKind.True;

    public string DisplayText
    {
        get
        {
            switch (_raw.ValueKind)
            {
                case JsonValueKind.Undefined:
                case JsonValueKind.Null:
                    return "";
                case JsonValueKind.String:
                    return _raw.GetString() ?? "";
                case JsonValueKind.True:
                    return "true";
                case JsonValueKind.False:
                    return "false";
                default:
                    return JsonSerializer.Serialize(_raw);
            }
        }
    }

    /// <summary>紧凑 JSON 文本；null/Undefined 返回空串（对齐旧页面 node?.... ?? "" 的默认值编辑框语义）。</summary>
    public string JsonText => IsNull ? "" : JsonSerializer.Serialize(_raw);

    public bool TryGetString(out string value)
    {
        value = "";
        if (_raw.ValueKind != JsonValueKind.String) return false;
        value = _raw.GetString() ?? "";
        return true;
    }

    public bool TryGetDouble(out double value)
    {
        value = 0;
        if (_raw.ValueKind == JsonValueKind.Number) return _raw.TryGetDouble(out value);
        if (_raw.ValueKind == JsonValueKind.String)
            return double.TryParse(_raw.GetString(), NumberStyles.Float, CultureInfo.InvariantCulture, out value);
        return false;
    }

    public void WriteTo(Utf8JsonWriter writer)
    {
        if (_raw.ValueKind == JsonValueKind.Undefined) writer.WriteNullValue();
        else _raw.WriteTo(writer);
    }
}

/// <summary>实例字段名 → 值的保序表（FillForm / CollectForm / 请求序列化共用）。</summary>
public sealed class ObjectFieldValues
{
    private readonly List<string> _names = new();
    private readonly Dictionary<string, ObjectValue> _values = new(StringComparer.Ordinal);

    public IReadOnlyList<string> Names => _names;
    public int Count => _names.Count;

    public void Set(string name, ObjectValue value)
    {
        if (_values.ContainsKey(name))
        {
            _values[name] = value;
            return;
        }
        _names.Add(name);
        _values[name] = value;
    }

    public void SetString(string name, string value) => Set(name, ObjectValue.FromString(value));
    public void SetBool(string name, bool value) => Set(name, ObjectValue.FromBool(value));
    public void SetInt64(string name, long value) => Set(name, ObjectValue.FromInt64(value));
    public void SetDouble(string name, double value) => Set(name, ObjectValue.FromDouble(value));

    public bool TryGetValue(string name, out ObjectValue value) => _values.TryGetValue(name, out value);

    public IEnumerable<KeyValuePair<string, ObjectValue>> Items
    {
        get
        {
            foreach (var name in _names) yield return new KeyValuePair<string, ObjectValue>(name, _values[name]);
        }
    }

    public void WriteTo(Utf8JsonWriter writer)
    {
        writer.WriteStartObject();
        foreach (var name in _names)
        {
            writer.WritePropertyName(name);
            _values[name].WriteTo(writer);
        }
        writer.WriteEndObject();
    }

    public string ToJson()
    {
        using var stream = new MemoryStream();
        using (var writer = new Utf8JsonWriter(stream)) WriteTo(writer);
        return Encoding.UTF8.GetString(stream.ToArray());
    }
}
