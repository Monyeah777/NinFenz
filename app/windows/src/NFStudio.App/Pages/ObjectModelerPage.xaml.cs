using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.ObjectModeler;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-21 对象类型可视化建模器 Studio 页：
/// 类型列表/来源 → 字段表格增删改/上下移（按 type 切换属性：enum 选项、ref kind/type/scope、string/number 约束）→
/// 实时 core 校验+编译 JSON Schema 预览（schema_digest）→ 勾选确认注册；→ 实例自动表单（控件由字段 type 自动生成：
/// text/number/integer/checkbox/select/ref；label/required/default/说明/枚举下拉；错误就地文字化）→ 校验/保存/重开/导出/搜索/重验。
/// 不在 C# 另造规则：全部经 ObjectTypeService 走同一 Rust 核心 op，与 CLI/MCP 同 schema_digest/instance_digest/issues。
/// 键盘可达（Tab/Enter）、AutomationProperties.Name、LiveSetting 读屏；状态以文字表达不只颜色。UI smoke / WinUI 实跑与否见方案 §10。
/// A-02：本页只做 XAML 控件映射；JSON 解析/typed 模型/状态在 Domain/ObjectModeler。
/// </summary>
public sealed partial class ObjectModelerPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private ObjectModelerViewModel _vm = new();
    private bool _loading;
    private readonly Dictionary<string, FrameworkElement> _controls = new();
    private readonly Dictionary<string, TextBlock> _errorSlots = new();
    private readonly Dictionary<string, string> _controlKinds = new();

    public ObjectModelerPage()
    {
        InitializeComponent();
    }

    private ObjectTypeModelerService? Modeler =>
        _svc.ObjectTypes is { } svc ? new ObjectTypeModelerService(svc) : null;

    private ObjectTypeModelerService? ReadyModeler()
    {
        var modeler = Modeler;
        ErrorText.Text = modeler is null ? UxText.Get("UxCode_ObjectModeler_ServiceNotReady") : "";
        return modeler;
    }

    private static string BoolText(bool value) => value ? "true" : "false";

    private static string ShortDigest(string v) => v.Length > 16 ? v.Substring(0, 16) + "…" : v;

    private static string Comp(ComboBox cb)
    {
        if (cb.SelectedItem is ComboBoxItem it) return it.Content?.ToString() ?? "";
        return cb.SelectedItem?.ToString() ?? "";
    }

    private static void SelectComp(ComboBox cb, string value)
    {
        for (var i = 0; i < cb.Items.Count; i++)
        {
            var text = cb.Items[i] is ComboBoxItem it ? it.Content?.ToString() ?? "" : cb.Items[i]?.ToString() ?? "";
            if (string.Equals(text, value, StringComparison.Ordinal)) { cb.SelectedIndex = i; return; }
        }
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Get("UxCode_ObjectModeler_DataRootPrefix") + (Modeler?.Root ?? UxText.Get("UxCode_ObjectModeler_NotReadyParen")) +
            UxText.Get("UxCode_ObjectModeler_RootStorageHint");
        LinksText.Text = UxText.Get("UxCode_ObjectModeler_InteropLine1") +
            UxText.Get("UxCode_ObjectModeler_InteropLine2");
        ExportOutBox.Text = "exports/obj_export.json";
        if (Modeler is null)
        {
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_ServiceNotReadyColon") + (_svc.Error ?? UxText.Get("UxCode_ObjectModeler_TryAgainLater"));
            return;
        }
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_ReadyHint");
        RefreshTypes();
    }

    // ------------------------------------------------------------ types

    private void RefreshTypes()
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var res = modeler.TypeList();
        TypeList.Items.Clear();
        var r = res.Value;
        if (r is null)
        {
            ErrorText.Text = res.Error;
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_ListTypesFailedPrefix") + res.Error;
            return;
        }
        foreach (var t in r.Types) TypeList.Items.Add(t.Line);
        foreach (var inv in r.Invalid) TypeList.Items.Add(inv.Line);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_TypeCountPrefix") + r.Types.Count + " · invalid=" + r.Invalid.Count +
            UxText.Get("UxCode_ObjectModeler_ActiveVersionHint");
    }

    private void OnRefreshTypes(object sender, RoutedEventArgs e)
    {
        if (_svc.ObjectTypes is null && !_svc.Ensure()) { ErrorText.Text = _svc.Error; return; }
        RefreshTypes();
    }

    private void OnNewType(object sender, RoutedEventArgs e)
    {
        _fieldDrafts.Leave();
        _loading = true;
        try
        {
            TypeIdBox.Text = "";
            TypeTitleBox.Text = "";
            TypeVersionBox.Text = "1.0.0";
            TypeDescBox.Text = "";
            TypeSourceText.Text = UxText.Get("UxCode_ObjectModeler_NewTypeSourceHint");
            SchemaDigestText.Text = "";
            SchemaPreviewText.Text = "";
            TypeIssueList.Items.Clear();
            _vm.ResetForNewType();
            FieldList.Items.Clear();
            PreviewType(false);
        }
        finally { _loading = false; }
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_NewTypeGuidance");
    }

    private ObjectTypeDraft BuildDraft() =>
        _vm.BuildDraft(TypeIdBox.Text ?? "", TypeTitleBox.Text ?? "", TypeVersionBox.Text ?? "", TypeDescBox.Text ?? "");

    private void OnTypeMetaChanged(object sender, TextChangedEventArgs e)
    {
        if (_loading) return;
        PreviewType(false);
    }

    private void PreviewType(bool fillError = true)
    {
        if (TypeIdBox is null) return;
        var modeler = Modeler;
        if (modeler is null) return;
        var res = modeler.TypeValidate(BuildDraft());
        var r = res.Value;
        if (r is null)
        {
            ErrorText.Text = res.Error;
            return;
        }
        TypeIssueList.Items.Clear();
        foreach (var it in r.Issues) TypeIssueList.Items.Add(it.Line);
        if (r.Valid)
        {
            _vm.ApplyValidatedType(r);
            SchemaDigestText.Text = "valid=true · type_digest=" + r.TypeDigest + " · schema_digest=" + r.SchemaDigest;
            SchemaPreviewText.Text = r.CompiledJson;
            if (fillError) ErrorText.Text = "";
        }
        else
        {
            SchemaDigestText.Text = "valid=false · issues=" + r.Issues.Count;
            SchemaPreviewText.Text = UxText.Get("UxCode_ObjectModeler_ValidationFailedNoType");
            if (fillError && r.Issues.Count > 0) ErrorText.Text = r.Issues[0].ErrorLine;
        }
    }

    private void OnPreviewType(object sender, RoutedEventArgs e)
    {
        PreviewType(true);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_LiveValidateReadOnly");
    }

    private void OnTypeSelected(object sender, SelectionChangedEventArgs e)
    {
        if (TypeList.SelectedItem is string line) LoadTypeFromLine(line);
    }

    private void OnTypeKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter && TypeList.SelectedItem is string line) LoadTypeFromLine(line);
    }

    private void LoadTypeFromLine(string line)
    {
        if (line.StartsWith("!")) return;
        var id = line.Split(' ')[0];
        var at = id.LastIndexOf('@');
        if (at <= 0) return;
        LoadType(id.Substring(0, at), id.Substring(at + 1));
    }

    private void LoadType(string id, string? version)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var res = modeler.TypeShow(id, version);
        var r = res.Value;
        if (r is null || !r.Found)
        {
            ErrorText.Text = r is not null ? UxText.Get("UxCode_ObjectModeler_TypeNotFoundPrefix") + id : res.Error;
            return;
        }
        _loading = true;
        try
        {
            var t = r.Type ?? new ObjectTypeDefinition();
            _fieldDrafts.Leave();
            TypeIdBox.Text = t.Id;
            TypeTitleBox.Text = t.Title;
            TypeVersionBox.Text = t.Version;
            TypeDescBox.Text = t.Description;
            var src = t.Source;
            TypeSourceText.Text = "origin=" + r.Origin + " · source.kind=" + src.Kind + " source.id=" + src.Id +
                " path=" + src.Path + " digest=" + src.Digest + " · active_version=" + r.ActiveVersion +
                " · versions=" + r.Versions.Count;
            SchemaDigestText.Text = "valid=" + BoolText(r.Valid) + " · type_digest=" + t.TypeDigest + " · schema_digest=" + r.SchemaDigest;
            SchemaPreviewText.Text = r.CompiledJson;
            _vm.ApplyTypeShow(r);
            RefreshFieldList();
            InstanceTypeBox.Text = t.Id;
            if (_vm.Form is not null) BuildForm(_vm.Form, null);
        }
        finally { _loading = false; }
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_LoadedTypePrefix") + id + (version is null ? UxText.Get("UxCode_ObjectModeler_ActiveVersionParen") : "@" + version) + UxText.Get("UxCode_ObjectModeler_FieldsColonPrefix") + _vm.Fields.Count + UxText.Get("UxCode_ObjectModeler_FieldsGeneratedSuffix");
    }

    // ------------------------------------------------------------ field editor

    private void RefreshFieldList()
    {
        FieldList.Items.Clear();
        foreach (var f in _vm.Fields) FieldList.Items.Add(f.Line);
        if (_vm.SelectedField >= 0 && _vm.SelectedField < FieldList.Items.Count) FieldList.SelectedIndex = _vm.SelectedField;
    }

    private void OnFieldSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || FieldList.SelectedIndex < 0 || FieldList.SelectedIndex >= _vm.Fields.Count) return;
        var field = _vm.SelectField(FieldList.SelectedIndex);
        if (field is not null) LoadFieldIntoEditors(field);
    }

    private void OnFieldKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter && FieldList.SelectedItem is string) OnUpdateField(sender, new RoutedEventArgs());
    }

    private readonly LocalDrafts _fieldDrafts = new();

    private void LoadFieldIntoEditors(ObjectFieldDefinition f)
    {
        _fieldDrafts.Leave();
        _loading = true;
        try
        {
            FieldNameBox.Text = f.Name;
            FieldLabelBox.Text = f.Label;
            SelectComp(FieldTypeBox, f.Type);
            FieldRequiredCheck.IsChecked = f.Required;
            FieldDefaultBox.Text = f.DefaultEditorText;
            FieldEnumBox.Text = f.EnumEditorText;
            FieldMinLengthBox.Text = f.MinLengthEditorText;
            FieldMaxLengthBox.Text = f.MaxLengthEditorText;
            FieldMinimumBox.Text = f.MinimumEditorText;
            FieldMaximumBox.Text = f.MaximumEditorText;
            FieldPatternBox.Text = f.PatternEditorText;
            FieldDescriptionBox.Text = f.Description;
            if (f.Ref is { } ro)
            {
                SelectComp(FieldRefKindBox, ro.Kind);
                FieldRefTypeBox.Text = ro.Type ?? "";
                SelectComp(FieldRefScopeBox, ro.Scope ?? "any");
            }
            else
            {
                SelectComp(FieldRefKindBox, "object");
                FieldRefTypeBox.Text = "";
                SelectComp(FieldRefScopeBox, "any");
            }
            if (_fieldDrafts.Enter(TypeIdBox.Text + "\n" + TypeVersionBox.Text + "\n" + f.Name,
                FieldNameBox, FieldLabelBox, FieldTypeBox, FieldRequiredCheck, FieldDefaultBox, FieldEnumBox,
                FieldMinLengthBox, FieldMaxLengthBox, FieldMinimumBox, FieldMaximumBox, FieldPatternBox,
                FieldDescriptionBox, FieldRefKindBox, FieldRefTypeBox, FieldRefScopeBox))
                StatusText.Text = UxText.Get("UxCode_Polish_Draft");
        }
        finally { _loading = false; }
    }

    private ObjectFieldDefinition? FieldFromEditors()
    {
        var input = new ObjectFieldEditorInput
        {
            Name = FieldNameBox.Text ?? "",
            Label = FieldLabelBox.Text ?? "",
            Type = Comp(FieldTypeBox),
            Required = FieldRequiredCheck.IsChecked == true,
            DefaultText = FieldDefaultBox.Text ?? "",
            EnumText = FieldEnumBox.Text ?? "",
            MinLengthText = FieldMinLengthBox.Text ?? "",
            MaxLengthText = FieldMaxLengthBox.Text ?? "",
            MinimumText = FieldMinimumBox.Text ?? "",
            MaximumText = FieldMaximumBox.Text ?? "",
            PatternText = FieldPatternBox.Text ?? "",
            RefKind = Comp(FieldRefKindBox),
            RefType = FieldRefTypeBox.Text ?? "",
            RefScope = Comp(FieldRefScopeBox),
            DescriptionText = FieldDescriptionBox.Text ?? "",
        };
        var result = ObjectModelerViewModel.FieldFromEditors(input);
        if (result.Field is null)
        {
            ErrorText.Text = result.Error;
            return null;
        }
        return result.Field;
    }

    private void OnFieldTypeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading) return;
        var ty = Comp(FieldTypeBox);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_FieldTypePrefix") + ty + UxText.Get("UxCode_ObjectModeler_ControlAutoSwitchPrefix") +
            (ty == "enum" ? UxText.Get("UxCode_ObjectModeler_EnumTypeHint") :
             ty == "ref" ? UxText.Get("UxCode_ObjectModeler_RefTypeHint") :
             ty == "string" ? UxText.Get("UxCode_ObjectModeler_StringTypeHint") :
             ty == "number" || ty == "integer" ? UxText.Get("UxCode_ObjectModeler_NumberTypeHint") : UxText.Get("UxCode_ObjectModeler_NoConstraintHint")) + UxText.Get("UxCode_ObjectModeler_CloseParenDot");
    }

    private void OnAddField(object sender, RoutedEventArgs e)
    {
        var f = FieldFromEditors();
        if (f is null) return;
        if (!_vm.TryAddField(f, out var error)) { ErrorText.Text = error; return; }
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_AddedFieldPrefix") + f.Name + UxText.Get("UxCode_ObjectModeler_OpenParenFullwidth") + _vm.Fields.Count + UxText.Get("UxCode_ObjectModeler_AddedFieldSuffix");
    }

    private void OnUpdateField(object sender, RoutedEventArgs e)
    {
        if (_vm.SelectedField < 0 || _vm.SelectedField >= _vm.Fields.Count) { ErrorText.Text = UxText.Get("UxCode_ObjectModeler_SelectFieldBeforeUpdate"); return; }
        var f = FieldFromEditors();
        if (f is null) return;
        if (!_vm.TryUpdateSelectedField(f, out var error)) { ErrorText.Text = error; return; }
        _fieldDrafts.Accept();
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_UpdatedFieldPrefix") + f.Name + UxText.Get("UxCode_ObjectModeler_LivePreviewRecalculated");
    }

    private void OnRemoveField(object sender, RoutedEventArgs e)
    {
        if (!_vm.TryRemoveSelectedField(out var name, out var error)) { ErrorText.Text = error; return; }
        _fieldDrafts.Accept();
        _fieldDrafts.Leave();
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_DeletedFieldPrefix") + name + UxText.Get("UxCode_ObjectModeler_OpenParenFullwidth") + _vm.Fields.Count + UxText.Get("UxCode_ObjectModeler_DeletedFieldSuffix");
    }

    private void OnMoveUp(object sender, RoutedEventArgs e) => MoveField(-1);
    private void OnMoveDown(object sender, RoutedEventArgs e) => MoveField(1);

    private void MoveField(int delta)
    {
        if (!_vm.TryMoveSelectedField(delta)) return;
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_FieldOrderAdjusted");
    }

    private void OnTypeSave(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var draft = BuildDraft();
        var confirm = ConfirmCheck.IsChecked == true;
        var res = modeler.TypeRegister(draft, confirm);
        var r = res.Value;
        if (r is not null)
        {
            var evidence = UxText.Get("UxCode_ObjectModeler_RegisteredPrefix") + r.Id + "@" + r.Version + UxText.Get("UxCode_ObjectModeler_OpenParenAlready") + BoolText(r.Already) + UxText.Get("UxCode_ObjectModeler_CloseParenSepTypeDigest") +
                r.TypeDigest + " · schema_digest=" + r.SchemaDigest + " · path=" + r.Path;
            EvidenceDrawer.Show(evidence);
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_RegisteredPrefix") + r.Id + "@" + r.Version + UxText.Get("UxCode_ObjectModeler_OpenParenAlready") + BoolText(r.Already) + UxText.Get("UxCode_ObjectModeler_DomainCloseParen") +
                " · path=" + r.Path;
            ErrorText.Text = "";
            RefreshTypes();
        }
        else
        {
            ErrorText.Text = res.Error;
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_RegistrationFailedPrefix") + res.Error;
        }
    }

    // ------------------------------------------------------------ instance auto form

    private void BuildForm(ObjectFormView form, ObjectFieldValues? values)
    {
        _controls.Clear();
        _errorSlots.Clear();
        _controlKinds.Clear();
        FormPanel.Children.Clear();
        _vm.SetForm(form);
        foreach (var fo in form.Fields)
            FormPanel.Children.Add(BuildFieldRow(fo));
        if (values is not null) FillForm(values);
    }

    private StackPanel BuildFieldRow(ObjectFormFieldView fo)
    {
        var name = fo.Name;
        var label = fo.Label;
        var control = fo.Control;
        var required = fo.Required;
        var stack = new StackPanel { Spacing = 2 };
        var header = new TextBlock { Text = label + " (" + name + ")" + (required ? UxText.Get("UxCode_ObjectModeler_RequiredMarker") : "") + " · " + control, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold };
        AutomationProperties.SetName(header, UxText.Get("UxCode_ObjectModeler_FieldLabelPrefix") + name + " " + label + (required ? UxText.Get("UxCode_ObjectModeler_RequiredSuffix") : UxText.Get("UxCode_ObjectModeler_OptionalSuffix")) + UxText.Get("UxCode_ObjectModeler_ControlTypePrefix") + control);
        stack.Children.Add(header);
        if (fo.Description.Length > 0)
        {
            stack.Children.Add(new TextBlock { Text = fo.Description, Style = (Microsoft.UI.Xaml.Style)Application.Current.Resources["AccessibleHintTextStyle"] });
        }
        var editor = BuildFieldEditor(fo);
        AutomationProperties.SetName(editor, UxText.Get("UxCode_ObjectModeler_AutoFormFieldPrefix") + name + " " + label + UxText.Get("UxCode_ObjectModeler_ControlSeparator") + control + (required ? UxText.Get("UxCode_ObjectModeler_RequiredSuffix") : UxText.Get("UxCode_ObjectModeler_OptionalSuffix")));
        stack.Children.Add(editor);
        var err = new TextBlock { Text = "", Style = (Microsoft.UI.Xaml.Style)Application.Current.Resources["AccessibleErrorTextStyle"], FontSize = 12 };
        AutomationProperties.SetName(err, UxText.Get("UxCode_ObjectModeler_FieldLabelPrefix") + name + UxText.Get("UxCode_ObjectModeler_ErrorHintSuffix"));
        stack.Children.Add(err);
        _controls[name] = editor;
        _errorSlots[name] = err;
        _controlKinds[name] = control;
        return stack;
    }

    private FrameworkElement BuildFieldEditor(ObjectFormFieldView fo)
    {
        var defText = fo.DefaultText;
        FrameworkElement editor;
        switch (fo.Control)
        {
            case "checkbox":
                editor = new CheckBox { Content = fo.Label, IsChecked = defText == "true" };
                break;
            case "select":
                var combo = new ComboBox();
                foreach (var opt in fo.Options)
                {
                    combo.Items.Add(new ComboBoxItem { Content = opt });
                    if (opt == defText) combo.SelectedIndex = combo.Items.Count - 1;
                }
                editor = combo;
                break;
            case "number":
            case "integer":
                var nb = new NumberBox { PlaceholderText = defText };
                if (double.TryParse(defText, NumberStyles.Float, CultureInfo.InvariantCulture, out var dv)) nb.Value = dv;
                if (fo.Minimum is { } mn) nb.Minimum = mn;
                if (fo.Maximum is { } mx) nb.Maximum = mx;
                editor = nb;
                break;
            default:
                var tb = new TextBox { Text = defText, AcceptsReturn = false };
                if (fo.Ref is { } ro)
                    tb.PlaceholderText = "nf://" + ro.Kind + (ro.Kind == "object" ? "/obj_…" : "/<id>");
                if (fo.MaxLength is { } ml) tb.MaxLength = ml;
                editor = tb;
                break;
        }
        AutomationProperties.SetName(editor, fo.Label);
        return editor;
    }

    private void FillForm(ObjectFieldValues values)
    {
        foreach (var kv in values.Items)
        {
            if (!_controls.TryGetValue(kv.Key, out var ctl)) continue;
            switch (ctl)
            {
                case TextBox tb: tb.Text = kv.Value.DisplayText; break;
                case CheckBox cb: cb.IsChecked = kv.Value.IsTrue; break;
                case NumberBox nb:
                    if (double.TryParse(kv.Value.DisplayText, NumberStyles.Float, CultureInfo.InvariantCulture, out var d)) nb.Value = d;
                    break;
                case ComboBox cm:
                    var want = kv.Value.DisplayText;
                    for (var i = 0; i < cm.Items.Count; i++)
                        if (cm.Items[i] is ComboBoxItem ci && (ci.Content?.ToString() ?? "") == want) { cm.SelectedIndex = i; break; }
                    break;
            }
        }
    }

    private ObjectFieldValues CollectForm()
    {
        var fields = new ObjectFieldValues();
        foreach (var kv in _controls)
        {
            var kind = _controlKinds.TryGetValue(kv.Key, out var k) ? k : "text";
            switch (kv.Value)
            {
                case TextBox tb:
                    var text = tb.Text ?? "";
                    if (text.Length > 0) fields.SetString(kv.Key, text);
                    break;
                case CheckBox cb:
                    fields.SetBool(kv.Key, cb.IsChecked == true);
                    break;
                case ComboBox cm:
                    if (cm.SelectedItem is ComboBoxItem ci) fields.SetString(kv.Key, ci.Content?.ToString() ?? "");
                    break;
                case NumberBox nb:
                    if (!double.IsNaN(nb.Value))
                    {
                        if (kind == "integer" && nb.Value == Math.Floor(nb.Value)) fields.SetInt64(kv.Key, (long)nb.Value);
                        else fields.SetDouble(kv.Key, nb.Value);
                    }
                    break;
            }
        }
        return fields;
    }

    private void ShowIssues(IReadOnlyList<ObjectIssueView>? issues)
    {
        InstanceIssueList.Items.Clear();
        foreach (var slot in _errorSlots.Values) slot.Text = "";
        foreach (var io in issues ?? Array.Empty<ObjectIssueView>())
        {
            InstanceIssueList.Items.Add(io.Line);
            var p = io.Path;
            var nm = p.StartsWith("$.") ? p.Substring(2).Split('.', '[')[0] : "";
            if (nm.Length > 0 && _errorSlots.TryGetValue(nm, out var slot))
                slot.Text = io.Code + " " + io.Message;
        }
    }

    private string TypeIdForInstance() => (InstanceTypeBox.Text ?? "").Trim().Length > 0 ? (InstanceTypeBox.Text ?? "").Trim() : _vm.FormTypeId;

    private void OnNewInstance(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var typeId = TypeIdForInstance();
        if (typeId.Length == 0) { ErrorText.Text = UxText.Get("UxCode_ObjectModeler_SelectTypeFirst"); return; }
        var res = modeler.TypeShow(typeId);
        var r = res.Value;
        if (r is null || !r.Found || r.Form is null)
        {
            ErrorText.Text = r is not null ? UxText.Get("UxCode_ObjectModeler_TypeNotExistRegisterPrefix") + typeId : res.Error;
            return;
        }
        _vm.ApplyNewInstanceShow(r);
        InstanceIdBox.Text = "";
        InstanceTypeBox.Text = typeId;
        BuildForm(r.Form, null);
        ShowIssues(null);
        StaleText.Text = "";
        ExportResultText.Text = "";
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_AutoFormForTypePrefix") + typeId + UxText.Get("UxCode_ObjectModeler_AutoFormGeneratedSuffix");
    }

    private void OnValidateInstance(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var typeId = TypeIdForInstance();
        if (typeId.Length == 0) { ErrorText.Text = UxText.Get("UxCode_ObjectModeler_MissingInstanceTypeId"); return; }
        var id = (InstanceIdBox.Text ?? "").Trim();
        var res = modeler.InstanceValidate(typeId, CollectForm(), DeferRefsCheck.IsChecked == true, id.Length > 0 ? id : null);
        var r = res.Value;
        if (r is null) { ErrorText.Text = res.Error; return; }
        ShowIssues(r.Issues);
        ErrorText.Text = r.Valid ? "" : (UxText.Get("UxCode_ObjectModeler_ValidationFailedPrefix") + r.Issues.Count + UxText.Get("UxCode_ObjectModeler_IssuesCountSuffix"));
        var evidence = "valid=" + BoolText(r.Valid) + " · type=" + r.TypeId + "@" + r.TypeVersion +
            " · defaulted=[" + string.Join(",", r.Defaulted) + "]" +
            " · schema_digest=" + ShortDigest(r.SchemaDigest) + " · instance_digest=" + ShortDigest(r.InstanceDigest);
        EvidenceDrawer.Show(evidence);
        StatusText.Text = "valid=" + BoolText(r.Valid) + " · type=" + r.TypeId + "@" + r.TypeVersion +
            " · defaulted=[" + string.Join(",", r.Defaulted) + "]";
    }

    private void OnSaveInstance(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var typeId = TypeIdForInstance();
        if (typeId.Length == 0) { ErrorText.Text = UxText.Get("UxCode_ObjectModeler_MissingInstanceTypeId"); return; }
        var id = (InstanceIdBox.Text ?? "").Trim();
        var upgrade = UpgradeCheck.IsChecked == true;
        var res = modeler.InstanceSave(typeId, CollectForm(), id.Length > 0 ? id : null,
            ConfirmCheck.IsChecked == true, upgrade ? _vm.ActiveVersion : null, upgrade,
            DeferRefsCheck.IsChecked == true);
        var r = res.Value;
        if (r is not null)
        {
            InstanceIdBox.Text = r.Id;
            var evidence = UxText.Get("UxCode_ObjectModeler_SavedPrefix") + r.Id + " · type=" + r.Type + "@" + r.Version + " · already=" + BoolText(r.Already) +
                " · instance_digest=" + r.InstanceDigest + " · defaulted=[" + string.Join(",", r.Defaulted) + "] · path=" + r.Path;
            EvidenceDrawer.Show(evidence);
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_SavedPrefix") + r.Id + " · type=" + r.Type + "@" + r.Version + " · already=" + BoolText(r.Already) +
                " · defaulted=[" + string.Join(",", r.Defaulted) + "] · path=" + r.Path;
            ErrorText.Text = "";
            RefreshInstances();
        }
        else
        {
            ErrorText.Text = res.Error;
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_SaveRejectedPrefix") + res.Error;
        }
    }

    private void RefreshInstances()
    {
        var modeler = Modeler;
        if (modeler is null) return;
        var res = modeler.InstanceList(null);
        InstanceList.Items.Clear();
        var r = res.Value;
        if (r is null) return;
        foreach (var io in r.Instances) InstanceList.Items.Add(io.Line);
    }

    private void OnInstanceSelected(object sender, SelectionChangedEventArgs e)
    {
        if (InstanceList.SelectedItem is string line) LoadInstance(line.Split(' ')[0]);
    }

    private void OnInstanceKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter && InstanceList.SelectedItem is string line) LoadInstance(line.Split(' ')[0]);
    }

    private void LoadInstance(string id)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var res = modeler.InstanceShow(id);
        var r = res.Value;
        if (r is null || !r.Found)
        {
            ErrorText.Text = r is not null ? UxText.Get("UxCode_ObjectModeler_InstanceNotFoundPrefix") + id : res.Error;
            return;
        }
        var inst = r.Instance;
        if (inst is null) { ErrorText.Text = UxText.Get("UxCode_ObjectModeler_InstanceUnreadablePrefix") + id; return; }
        var ty = inst.Type;
        var ver = inst.TypeVersion;
        InstanceIdBox.Text = inst.Id;
        InstanceTypeBox.Text = ty;
        var tshow = modeler.TypeShow(ty, ver);
        var ts = tshow.Value;
        if (ts is not null && ts.Found && ts.Form is not null)
            BuildForm(ts.Form, inst.Fields);
        ShowIssues(r.Issues);
        _vm.SetActiveVersion(r.ActiveVersion);
        var stale = r.Stale;
        StaleText.Text = stale
            ? UxText.Get("UxCode_ObjectModeler_StaleTruePrefix") + ty + "@" + ver + UxText.Get("UxCode_ObjectModeler_OldVersionStillInspectable") + r.ActiveVersion + UxText.Get("UxCode_ObjectModeler_OldInstanceNotAutoChanged")
            : UxText.Get("UxCode_ObjectModeler_StaleFalsePrefix") + ver + UxText.Get("UxCode_ObjectModeler_PeriodFullwidth");
        var evidence = UxText.Get("UxCode_ObjectModeler_ReopenedPrefix") + id + " · valid=" + BoolText(r.Valid) + " · type=" + ty + "@" + ver +
            " · instance_digest=" + ShortDigest(inst.InstanceDigest) + " · defaulted=[" + string.Join(",", r.Defaulted) + "]";
        EvidenceDrawer.Show(evidence);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_ReopenedPrefix") + id + " · valid=" + BoolText(r.Valid) + " · type=" + ty + "@" + ver +
            " · defaulted=[" + string.Join(",", r.Defaulted) + "]";
        ErrorText.Text = r.Valid ? "" : UxText.Get("UxCode_ObjectModeler_RevalidationFailed");
    }

    private void OnRevalidate(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var res = modeler.InstanceRevalidate(null);
        var r = res.Value;
        if (r is null) { ErrorText.Text = res.Error; return; }
        var lines = new List<string>();
        foreach (var x in r.Results)
        {
            var l = x.Id + " " + x.Type + "@" + x.TypeVersion + " state=" + x.State + " latest_valid=" + BoolText(x.LatestValid);
            if (x.LatestIssues.Count > 0)
                l += " latest_issues: " + string.Join("; ", x.LatestIssues.Select(q => q.Code + " " + q.Path + " " + q.Message));
            lines.Add(l);
        }
        foreach (var inv in r.InvalidFiles) lines.Add(inv.Line);
        StaleText.Text = string.Join("\n", lines.Take(12));
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_RevalidateCountPrefix") + r.Count + " · valid=" + r.Valid + " · stale=" + r.Stale + " · invalid=" + r.Invalid +
            " · missing_type=" + r.MissingType + UxText.Get("UxCode_ObjectModeler_OldInstanceNoAutoMigrate");
        RefreshInstances();
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var id = (InstanceIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_ObjectModeler_SelectInstanceBeforeExport"); return; }
        var res = modeler.InstanceExport(id, (ExportOutBox.Text ?? "").Trim(), ConfirmCheck.IsChecked == true);
        var r = res.Value;
        if (r is not null)
        {
            ExportResultText.Text = UxText.Get("UxCode_ObjectModeler_ExportedPrefix") + r.Id + " → " + r.Out + " · schema_valid=" + BoolText(r.SchemaValid) +
                " · type_digest=" + r.TypeDigest + " · schema_digest=" + r.SchemaDigest + " · instance_digest=" + r.InstanceDigest +
                UxText.Get("UxCode_ObjectModeler_ExportIsCompleteSchema");
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_ExportSucceededStatus");
            ErrorText.Text = "";
        }
        else
        {
            ErrorText.Text = res.Error;
            ExportResultText.Text = UxText.Get("UxCode_ObjectModeler_ExportFailedPrefix") + res.Error;
        }
    }

    private void OnVerifyExport(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var rel = (ExportOutBox.Text ?? "").Trim();
        var file = modeler.ExportVerifyFile(rel);
        if (file.Status == ObjectExportVerifyFileStatus.ReadFailed)
        {
            ExportResultText.Text = UxText.Get("UxCode_ObjectModeler_ReadExportFailedPrefix") + file.Message + UxText.Get("UxCode_ObjectModeler_ExportThenVerifyHint");
            return;
        }
        if (file.Status == ObjectExportVerifyFileStatus.NotObject)
        {
            ExportResultText.Text = UxText.Get("UxCode_ObjectModeler_ExportNotObjectPrefix") + rel;
            return;
        }
        var res = file.Verify;
        var r = res.Value;
        if (r is not null)
        {
            var issues = r.Issues;
            ExportResultText.Text = UxText.Get("UxCode_ObjectModeler_IndependentVerifyValidPrefix") + BoolText(r.Valid) + " · type=" + r.TypeId + "@" + r.TypeVersion +
                " · schema_digest=" + r.SchemaDigest + " · instance_digest=" + r.InstanceDigest +
                (issues.Count == 0 ? UxText.Get("UxCode_ObjectModeler_IndependentVerifyPassedSuffix") : " · issues=" + string.Join("; ", issues.Select(q => q.Code + " " + q.Path + " " + q.Message)));
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_ExportVerifyCompleted");
        }
        else ErrorText.Text = res.Error;
    }

    private void OnDeleteInstance(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var id = (InstanceIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_ObjectModeler_SelectInstanceBeforeDelete"); return; }
        var res = modeler.InstanceDelete(id, ConfirmCheck.IsChecked == true);
        var r = res.Value;
        if (r is not null)
        {
            StatusText.Text = UxText.Get("UxCode_ObjectModeler_DeletedInstancePrefix") + id + UxText.Get("UxCode_ObjectModeler_OpenParenPath") + r.Path + UxText.Get("UxCode_ObjectModeler_DeleteRefImpactSuffix");
            InstanceIdBox.Text = "";
            RefreshInstances();
            ErrorText.Text = "";
        }
        else ErrorText.Text = res.Error;
    }

    private void OnSearchKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) OnSearch(sender, new RoutedEventArgs());
    }

    private void OnSearch(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var q = (SearchBox.Text ?? "").Trim();
        if (q.Length == 0) { ErrorText.Text = UxText.Get("UxCode_ObjectModeler_SearchQueryRequiredHint"); return; }
        var typeId = (InstanceTypeBox.Text ?? "").Trim();
        var field = (SearchFieldBox.Text ?? "").Trim();
        var res = modeler.InstanceSearch(q, typeId.Length > 0 ? typeId : null, field.Length > 0 ? field : null, null);
        var r = res.Value;
        if (r is null) { ErrorText.Text = res.Error; return; }
        SearchResultList.Items.Clear();
        foreach (var ho in r.Hits) SearchResultList.Items.Add(ho.Line);
        StatusText.Text = UxText.Get("UxCode_ObjectModeler_SearchPrefix") + q + " → total=" + r.Total + " · count=" + r.Count +
            UxText.Get("UxCode_ObjectModeler_UnifiedIndexHint");
        ErrorText.Text = "";
    }

    private void OnSearchSelected(object sender, SelectionChangedEventArgs e)
    {
        if (SearchResultList.SelectedItem is not string line) return;
        var start = line.IndexOf("] ", StringComparison.Ordinal);
        if (start < 0) return;
        var rest = line.Substring(start + 2);
        var id = rest.Split(' ')[0];
        if (id.StartsWith("obj_")) LoadInstance(id);
    }
}
