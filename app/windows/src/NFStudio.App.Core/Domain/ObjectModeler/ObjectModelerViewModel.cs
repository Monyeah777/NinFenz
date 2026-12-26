using System.Globalization;

namespace NFStudio.App.Core.Domain.ObjectModeler;

/// <summary>
/// A-02：对象建模器的 typed ViewModel。持有字段表/选中行/已载入类型/自动表单等页面状态；
/// 字段编辑器的输入解析（原页面 FieldFromEditors）、草稿组装、列表增删改/上下移都在这里单测。
/// 不引用任何 XAML 控件类型。
/// </summary>
public sealed class ObjectModelerViewModel
{
    private readonly List<ObjectFieldDefinition> _fields = new();

    public IReadOnlyList<ObjectFieldDefinition> Fields => _fields;
    public int SelectedField { get; private set; } = -1;
    public ObjectTypeDefinition? LoadedType { get; private set; }
    public ObjectFormView? Form { get; private set; }
    public string FormTypeId { get; private set; } = "";
    public string? ActiveVersion { get; private set; }

    public ObjectFieldDefinition? SelectedFieldDefinition =>
        SelectedField >= 0 && SelectedField < _fields.Count ? _fields[SelectedField] : null;

    public void ResetForNewType()
    {
        _fields.Clear();
        SelectedField = -1;
        LoadedType = null;
    }

    public ObjectTypeDraft BuildDraft(string id, string title, string version, string description) => new()
    {
        Id = id.Trim(),
        Title = title.Trim(),
        Version = version.Trim(),
        Description = description.Trim(),
        Fields = _fields.ToArray(),
    };

    public void ApplyTypeShow(ObjectTypeShowView show)
    {
        LoadedType = show.Type;
        _fields.Clear();
        if (show.Type is not null) _fields.AddRange(show.Type.Fields);
        SelectedField = -1;
        ActiveVersion = show.ActiveVersion;
        Form = show.Form;
        if (show.Form is not null) FormTypeId = show.Form.TypeId;
    }

    public void ApplyValidatedType(ObjectTypeValidateView view)
    {
        if (view.Valid) LoadedType = view.Type;
    }

    public void ApplyNewInstanceShow(ObjectTypeShowView show)
    {
        ActiveVersion = show.ActiveVersion;
        LoadedType = show.Type;
    }

    public void SetForm(ObjectFormView form)
    {
        Form = form;
        FormTypeId = form.TypeId;
    }

    public void SetActiveVersion(string activeVersion) => ActiveVersion = activeVersion;

    public ObjectFieldDefinition? SelectField(int index)
    {
        if (index < 0 || index >= _fields.Count) return null;
        SelectedField = index;
        return _fields[index];
    }

    public bool TryAddField(ObjectFieldDefinition field, out string error)
    {
        error = "";
        if (_fields.Any(existing => existing.Name == field.Name))
        {
            error = CoreUxText.Get("UxCode_ObjectModeler_DomainDuplicateFieldPrefix") + field.Name + CoreUxText.Get("UxCode_ObjectModeler_DomainFieldNamesUnique");
            return false;
        }
        _fields.Add(field);
        SelectedField = _fields.Count - 1;
        return true;
    }

    public bool TryUpdateSelectedField(ObjectFieldDefinition field, out string error)
    {
        error = "";
        if (SelectedField < 0 || SelectedField >= _fields.Count)
        {
            error = CoreUxText.Get("UxCode_ObjectModeler_SelectFieldBeforeUpdate");
            return false;
        }
        for (var i = 0; i < _fields.Count; i++)
        {
            if (i == SelectedField || _fields[i].Name != field.Name) continue;
            error = CoreUxText.Get("UxCode_ObjectModeler_DomainDuplicateFieldPrefix") + field.Name;
            return false;
        }
        _fields[SelectedField] = field;
        return true;
    }

    public bool TryRemoveSelectedField(out string removedName, out string error)
    {
        removedName = "";
        error = "";
        if (SelectedField < 0 || SelectedField >= _fields.Count)
        {
            error = CoreUxText.Get("UxCode_ObjectModeler_SelectFieldBeforeDelete");
            return false;
        }
        removedName = _fields[SelectedField].Name;
        _fields.RemoveAt(SelectedField);
        SelectedField = Math.Min(SelectedField, _fields.Count - 1);
        return true;
    }

    public bool TryMoveSelectedField(int delta)
    {
        var i = SelectedField;
        var j = i + delta;
        if (i < 0 || i >= _fields.Count || j < 0 || j >= _fields.Count) return false;
        (_fields[i], _fields[j]) = (_fields[j], _fields[i]);
        SelectedField = j;
        return true;
    }

    /// <summary>字段编辑器 → typed 字段定义（逐字保留旧页面校验文案与默认值/枚举/约束/ref 规则）。</summary>
    public static ObjectFieldEditorResult FieldFromEditors(ObjectFieldEditorInput input)
    {
        var name = input.Name.Trim();
        var label = input.Label.Trim();
        var ty = input.Type;
        if (name.Length == 0 || label.Length == 0)
            return ObjectFieldEditorResult.Fail(CoreUxText.Get("UxCode_ObjectModeler_DomainNameLabelRequiredPrefix") + ty + CoreUxText.Get("UxCode_ObjectModeler_DomainCloseParen"));
        var field = new ObjectFieldDefinition { Name = name, Label = label, Type = ty, Required = input.Required };
        var defaultText = input.DefaultText.Trim();
        if (defaultText.Length > 0)
            field = field with { HasDefault = true, Default = ObjectValue.FromJsonLiteral(defaultText) };
        if (ty == "enum")
        {
            var options = input.EnumText.Replace("，", ",").Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToList();
            field = field with { HasEnum = true, EnumOptions = options };
        }
        if (ty == "string")
        {
            if (!string.IsNullOrWhiteSpace(input.MinLengthText))
            {
                if (!TryLong(input.MinLengthText, out var min)) return ObjectFieldEditorResult.Fail(CoreUxText.Get("UxCode_ObjectModeler_DomainMinLengthNonNegative"));
                field = field with { MinLength = ObjectValue.FromInt64(min) };
            }
            if (!string.IsNullOrWhiteSpace(input.MaxLengthText))
            {
                if (!TryLong(input.MaxLengthText, out var max)) return ObjectFieldEditorResult.Fail(CoreUxText.Get("UxCode_ObjectModeler_DomainMaxLengthNonNegative"));
                field = field with { MaxLength = ObjectValue.FromInt64(max) };
            }
            var pattern = input.PatternText.Trim();
            if (pattern.Length > 0) field = field with { Pattern = ObjectValue.FromString(pattern) };
        }
        if (ty is "number" or "integer")
        {
            if (!string.IsNullOrWhiteSpace(input.MinimumText))
            {
                if (!TryDouble(input.MinimumText, out var min)) return ObjectFieldEditorResult.Fail(CoreUxText.Get("UxCode_ObjectModeler_DomainMinimumNumber"));
                field = field with { Minimum = ObjectValue.FromDouble(min) };
            }
            if (!string.IsNullOrWhiteSpace(input.MaximumText))
            {
                if (!TryDouble(input.MaximumText, out var max)) return ObjectFieldEditorResult.Fail(CoreUxText.Get("UxCode_ObjectModeler_DomainMaximumNumber"));
                field = field with { Maximum = ObjectValue.FromDouble(max) };
            }
        }
        if (ty == "ref")
        {
            var refType = input.RefType.Trim();
            field = field with { Ref = new ObjectFieldRef(input.RefKind, refType.Length > 0 ? refType : null, input.RefScope) };
        }
        var description = input.DescriptionText.Trim();
        if (description.Length > 0) field = field with { Description = description };
        return ObjectFieldEditorResult.Success(field);
    }

    private static bool TryLong(string text, out long value) =>
        long.TryParse(text.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out value);

    private static bool TryDouble(string text, out double value) =>
        double.TryParse(text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out value);
}
