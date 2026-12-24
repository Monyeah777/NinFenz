using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.ObjectModeler;

/// <summary>旧页面 ShortDigest：>16 字符截断 + 省略号。</summary>
public static class ObjectDigest
{
    public static string Short(string value) => value.Length > 16 ? value.Substring(0, 16) + "…" : value;
}

/// <summary>字段 ref 定义；Type/Scope 为 null 表示原 JSON 缺该键或为 null（保存草稿时省略）。</summary>
public sealed record ObjectFieldRef(string Kind, string? Type, string? Scope);

/// <summary>
/// A-02：对象字段 typed 定义。RawJson 承载从核心读回的原字段 JSON（保留 quantity 等未编辑键），
/// 未编辑字段回写草稿时原样输出；编辑器重建的新字段 RawJson 为空，由 typed 属性重新编码。
/// </summary>
public sealed record ObjectFieldDefinition
{
    public string Name { get; init; } = "";
    public string Label { get; init; } = "";
    public string Type { get; init; } = "";
    public bool Required { get; init; }
    public bool HasDefault { get; init; }
    public ObjectValue Default { get; init; }
    public bool HasEnum { get; init; }
    public IReadOnlyList<string> EnumOptions { get; init; } = Array.Empty<string>();
    public ObjectValue MinLength { get; init; }
    public ObjectValue MaxLength { get; init; }
    public ObjectValue Minimum { get; init; }
    public ObjectValue Maximum { get; init; }
    public ObjectValue Pattern { get; init; }
    public ObjectFieldRef? Ref { get; init; }
    public string Description { get; init; } = "";
    public string RawJson { get; init; } = "";

    public string DefaultEditorText => HasDefault ? Default.JsonText : "";
    public string EnumEditorText => HasEnum ? string.Join(",", EnumOptions) : "";
    public string MinLengthEditorText => MinLength.IsNull ? "" : MinLength.DisplayText;
    public string MaxLengthEditorText => MaxLength.IsNull ? "" : MaxLength.DisplayText;
    public string MinimumEditorText => Minimum.IsNull ? "" : Minimum.DisplayText;
    public string MaximumEditorText => Maximum.IsNull ? "" : Maximum.DisplayText;
    public string PatternEditorText => Pattern.IsNull ? "" : Pattern.DisplayText;

    public string Line => ObjectFieldText.Line(this);
}

/// <summary>字段列表行文案（逐字对齐旧页面 FieldLine）。</summary>
public static class ObjectFieldText
{
    public static string Line(ObjectFieldDefinition f)
    {
        var parts = new List<string>();
        if (f.Required) parts.Add("required");
        if (f.HasDefault) parts.Add("default=" + (f.Default.IsNull ? "null" : f.Default.JsonText));
        if (f.HasEnum) parts.Add("enum=[" + string.Join(",", f.EnumOptions) + "]");
        if (f.Ref is { } r)
            parts.Add("ref=" + r.Kind + (r.Type is not null ? ":" + r.Type : "") + (r.Scope is not null ? "/" + r.Scope : ""));
        Add(parts, "min_length", f.MinLength);
        Add(parts, "max_length", f.MaxLength);
        Add(parts, "minimum", f.Minimum);
        Add(parts, "maximum", f.Maximum);
        Add(parts, "pattern", f.Pattern);
        return f.Name + " (" + f.Label + ") " + f.Type + " [" + string.Join(" ", parts) + "]";
    }

    private static void Add(List<string> parts, string key, ObjectValue value)
    {
        if (!value.IsNull) parts.Add(key + "=" + value.DisplayText);
    }
}

/// <summary>字段编辑器当前输入（页面只搬运控件文本；全部校验/组装逻辑在 VM/领域）。</summary>
public sealed record ObjectFieldEditorInput
{
    public string Name { get; init; } = "";
    public string Label { get; init; } = "";
    public string Type { get; init; } = "";
    public bool Required { get; init; }
    public string DefaultText { get; init; } = "";
    public string EnumText { get; init; } = "";
    public string MinLengthText { get; init; } = "";
    public string MaxLengthText { get; init; } = "";
    public string MinimumText { get; init; } = "";
    public string MaximumText { get; init; } = "";
    public string PatternText { get; init; } = "";
    public string RefKind { get; init; } = "";
    public string RefType { get; init; } = "";
    public string RefScope { get; init; } = "";
    public string DescriptionText { get; init; } = "";
}

public sealed record ObjectFieldEditorResult
{
    public ObjectFieldDefinition? Field { get; init; }
    public string Error { get; init; } = "";
    public bool Ok => Field is not null;

    public static ObjectFieldEditorResult Fail(string error) => new() { Error = error };
    public static ObjectFieldEditorResult Success(ObjectFieldDefinition field) => new() { Field = field };
}

public sealed record ObjectTypeSource
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
    public string Digest { get; init; } = "";
}

public sealed record ObjectTypeVersionRef
{
    public string Version { get; init; } = "";
    public string TypeDigest { get; init; } = "";
    public string SchemaDigest { get; init; } = "";
    public string Origin { get; init; } = "";
    public string Path { get; init; } = "";
    public bool Valid { get; init; }
}

public sealed record ObjectTypeDefinition
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string Version { get; init; } = "";
    public string Description { get; init; } = "";
    public string TypeDigest { get; init; } = "";
    public string RawJson { get; init; } = "";
    public ObjectTypeSource Source { get; init; } = new();
    public IReadOnlyList<ObjectFieldDefinition> Fields { get; init; } = Array.Empty<ObjectFieldDefinition>();
}

/// <summary>类型草稿（typed）：页面/VM 不再组装 JsonObject。</summary>
public sealed record ObjectTypeDraft
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string Version { get; init; } = "";
    public string Description { get; init; } = "";
    public IReadOnlyList<ObjectFieldDefinition> Fields { get; init; } = Array.Empty<ObjectFieldDefinition>();

    public string ToJson() => ObjectModelerJson.DraftToJson(this);
}

public sealed record ObjectFormFieldView
{
    public string Name { get; init; } = "";
    public string Label { get; init; } = "";
    public string Control { get; init; } = "";
    public bool Required { get; init; }
    public string Description { get; init; } = "";
    public bool HasDefault { get; init; }
    public ObjectValue Default { get; init; }
    public IReadOnlyList<string> Options { get; init; } = Array.Empty<string>();
    public ObjectValue MinimumConstraint { get; init; }
    public ObjectValue MaximumConstraint { get; init; }
    public ObjectValue MaxLengthConstraint { get; init; }
    public ObjectFieldRef? Ref { get; init; }

    /// <summary>旧页面 DefaultText：无 default 或为 null 给空串；字符串给原文；布尔给 true/false；其它给紧凑 JSON。</summary>
    public string DefaultText
    {
        get
        {
            if (!HasDefault || Default.IsNull) return "";
            if (Default.TryGetString(out var s)) return s;
            if (Default.Kind is JsonValueKind.True or JsonValueKind.False) return Default.IsTrue ? "true" : "false";
            return Default.JsonText;
        }
    }

    public double? Minimum => TryNumber(MinimumConstraint);
    public double? Maximum => TryNumber(MaximumConstraint);

    public int? MaxLength
    {
        get
        {
            if (MaxLengthConstraint.IsNull) return null;
            var text = MaxLengthConstraint.DisplayText;
            if (int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out var value) && value > 0) return value;
            return null;
        }
    }

    private static double? TryNumber(ObjectValue value)
    {
        if (value.IsNull) return null;
        return value.TryGetDouble(out var number) ? number : null;
    }
}

public sealed record ObjectFormView
{
    public string TypeId { get; init; } = "";
    public IReadOnlyList<ObjectFormFieldView> Fields { get; init; } = Array.Empty<ObjectFormFieldView>();
}
