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
public sealed partial class ObjectModelerPage : Page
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
        if (modeler is null)
        {
            ErrorText.Text = "对象类型建模器服务未就绪";
            return null;
        }
        ErrorText.Text = "";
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
        RootText.Text = "数据根：" + (Modeler?.Root ?? "(未就绪)") +
            " · 类型库 <root>/object-types/<id>/<version>.json；实例 <root>/object-instances/<id>.json；只读本地，不联网。";
        LinksText.Text = "互操作：ref 目标按 V6-07 nf:// 地址解析（object 指向本库实例）；V6-17 域包 types/*.json 与 V6-20 已装离线包类型自动进类型列表；" +
            "V6-19 nf refs who-uses --kind object_type|object_instance 可查谁用；CLI nf object-type / nf object 与 MCP 同 digest。";
        ExportOutBox.Text = "exports/obj_export.json";
        if (Modeler is null)
        {
            StatusText.Text = "对象类型建模器服务未就绪：" + (_svc.Error ?? "请稍后重试");
            return;
        }
        StatusText.Text = "就绪：先「刷新类型列表」→ 选类型；字段编辑器内改完点「更新选中字段」或「添加字段」→ 实时预览 → 勾选确认 → 注册；再到实例区自动表单填写/校验/保存/导出/搜索。";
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
            StatusText.Text = "列类型失败：" + res.Error;
            return;
        }
        foreach (var t in r.Types) TypeList.Items.Add(t.Line);
        foreach (var inv in r.Invalid) TypeList.Items.Add(inv.Line);
        StatusText.Text = "对象类型 count=" + r.Types.Count + " · invalid=" + r.Invalid.Count +
            " · 每 id 活动版本（本地库优先，其次已装域包/V6-20 离线包）";
    }

    private void OnRefreshTypes(object sender, RoutedEventArgs e)
    {
        if (_svc.ObjectTypes is null)
        {
            ErrorText.Text = "对象类型建模器服务未就绪";
            return;
        }
        RefreshTypes();
    }

    private void OnNewType(object sender, RoutedEventArgs e)
    {
        _loading = true;
        try
        {
            TypeIdBox.Text = "";
            TypeTitleBox.Text = "";
            TypeVersionBox.Text = "1.0.0";
            TypeDescBox.Text = "";
            TypeSourceText.Text = "（新类型：source/type_digest 由核心在保存时填入 local 来源并重算）";
            SchemaDigestText.Text = "";
            SchemaPreviewText.Text = "";
            TypeIssueList.Items.Clear();
            _vm.ResetForNewType();
            FieldList.Items.Clear();
            PreviewType(false);
        }
        finally { _loading = false; }
        StatusText.Text = "新建类型：填 id/title/version 与字段（名称/标签/类型/必填/默认/枚举/约束/ref）→ 校验并预览。";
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
            SchemaPreviewText.Text = "（校验未通过，暂无编译 schema；先修 issues）";
            if (fillError && r.Issues.Count > 0) ErrorText.Text = r.Issues[0].ErrorLine;
        }
    }

    private void OnPreviewType(object sender, RoutedEventArgs e)
    {
        PreviewType(true);
        StatusText.Text = "已按当前字段表实时调用核心 object-type-validate（同一编译 schema；不写盘）。";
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
            ErrorText.Text = r is not null ? "未找到类型 " + id : res.Error;
            return;
        }
        _loading = true;
        try
        {
            var t = r.Type ?? new ObjectTypeDefinition();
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
        StatusText.Text = "已载入类型 " + id + (version is null ? "（活动版本）" : "@" + version) + "：字段 " + _vm.Fields.Count + " 个；自动表单已按字段生成。";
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

    private void LoadFieldIntoEditors(ObjectFieldDefinition f)
    {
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
        StatusText.Text = "字段类型 " + ty + "：控件按 type 自动切换（" +
            (ty == "enum" ? "填 enum 选项，逗号分隔 → 下拉/校验同源" :
             ty == "ref" ? "填 ref.kind（object/order/document/module/asset/any）与可选 ref.type/scope → 保存时解析目标" :
             ty == "string" ? "用 min_length/max_length/pattern" :
             ty == "number" || ty == "integer" ? "用 minimum/maximum" : "无额外约束（可选 default）") + "）。";
    }

    private void OnAddField(object sender, RoutedEventArgs e)
    {
        var f = FieldFromEditors();
        if (f is null) return;
        if (!_vm.TryAddField(f, out var error)) { ErrorText.Text = error; return; }
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = "已添加字段 " + f.Name + "（" + _vm.Fields.Count + " 个）；预览已实时重算；记得勾选确认并注册。";
    }

    private void OnUpdateField(object sender, RoutedEventArgs e)
    {
        if (_vm.SelectedField < 0 || _vm.SelectedField >= _vm.Fields.Count) { ErrorText.Text = "先在字段列表选中一行再更新"; return; }
        var f = FieldFromEditors();
        if (f is null) return;
        if (!_vm.TryUpdateSelectedField(f, out var error)) { ErrorText.Text = error; return; }
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = "已更新字段 " + f.Name + "（实时预览已重算）。";
    }

    private void OnRemoveField(object sender, RoutedEventArgs e)
    {
        if (!_vm.TryRemoveSelectedField(out var name, out var error)) { ErrorText.Text = error; return; }
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = "已删除字段 " + name + "（" + _vm.Fields.Count + " 个）；预览已重算。";
    }

    private void OnMoveUp(object sender, RoutedEventArgs e) => MoveField(-1);
    private void OnMoveDown(object sender, RoutedEventArgs e) => MoveField(1);

    private void MoveField(int delta)
    {
        if (!_vm.TryMoveSelectedField(delta)) return;
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = "字段顺序已调整（上下移）；schema required 顺序随声明顺序变化，schema_digest 随之重算。";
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
            StatusText.Text = "已注册 " + r.Id + "@" + r.Version + "（already=" + BoolText(r.Already) + "）· type_digest=" +
                r.TypeDigest + " · schema_digest=" + r.SchemaDigest + " · path=" + r.Path;
            ErrorText.Text = "";
            RefreshTypes();
        }
        else
        {
            ErrorText.Text = res.Error;
            StatusText.Text = "注册失败：" + res.Error;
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
        {
            var name = fo.Name;
            var label = fo.Label;
            var control = fo.Control;
            var required = fo.Required;
            var desc = fo.Description;
            var stack = new StackPanel { Spacing = 2 };
            var header = new TextBlock { Text = label + " (" + name + ")" + (required ? " *必填" : "") + " · " + control, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold };
            AutomationProperties.SetName(header, "字段 " + name + " " + label + (required ? " 必填" : " 可选") + " 控件类型 " + control);
            stack.Children.Add(header);
            if (desc.Length > 0)
            {
                stack.Children.Add(new TextBlock { Text = desc, Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.Gray), TextWrapping = TextWrapping.Wrap });
            }
            FrameworkElement editor;
            var defText = fo.DefaultText;
            switch (control)
            {
                case "checkbox":
                    var cb = new CheckBox { Content = label, IsChecked = defText == "true" };
                    editor = cb;
                    break;
                case "select":
                    var combo = new ComboBox();
                    var defVal = defText;
                    foreach (var opt in fo.Options)
                    {
                        combo.Items.Add(new ComboBoxItem { Content = opt });
                        if (opt == defVal) combo.SelectedIndex = combo.Items.Count - 1;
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
            AutomationProperties.SetName(editor, "自动表单字段 " + name + " " + label + " 控件 " + control + (required ? " 必填" : " 可选"));
            stack.Children.Add(editor);
            var err = new TextBlock { Text = "", Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.DarkRed), TextWrapping = TextWrapping.Wrap, FontSize = 12 };
            AutomationProperties.SetName(err, "字段 " + name + " 的错误提示");
            stack.Children.Add(err);
            _controls[name] = editor;
            _errorSlots[name] = err;
            _controlKinds[name] = control;
            FormPanel.Children.Add(stack);
        }
        if (values is not null) FillForm(values);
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
        if (typeId.Length == 0) { ErrorText.Text = "先选类型或在实例类型 id 里填类型 id"; return; }
        var res = modeler.TypeShow(typeId);
        var r = res.Value;
        if (r is null || !r.Found || r.Form is null)
        {
            ErrorText.Text = r is not null ? "类型不存在：先用 object-type register 注册 " + typeId : res.Error;
            return;
        }
        _vm.ApplyNewInstanceShow(r);
        InstanceIdBox.Text = "";
        InstanceTypeBox.Text = typeId;
        BuildForm(r.Form, null);
        ShowIssues(null);
        StaleText.Text = "";
        ExportResultText.Text = "";
        StatusText.Text = "已按类型 " + typeId + " 自动生成空白表单（控件/必填/默认/枚举/说明全部来自字段定义）。填写后点「校验」或「保存」。";
    }

    private void OnValidateInstance(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var typeId = TypeIdForInstance();
        if (typeId.Length == 0) { ErrorText.Text = "缺少实例类型 id"; return; }
        var id = (InstanceIdBox.Text ?? "").Trim();
        var res = modeler.InstanceValidate(typeId, CollectForm(), DeferRefsCheck.IsChecked == true, id.Length > 0 ? id : null);
        var r = res.Value;
        if (r is null) { ErrorText.Text = res.Error; return; }
        ShowIssues(r.Issues);
        ErrorText.Text = r.Valid ? "" : ("校验未通过：" + r.Issues.Count + " 条 issues（见下方与字段旁文字）");
        StatusText.Text = "valid=" + BoolText(r.Valid) + " · type=" + r.TypeId + "@" + r.TypeVersion +
            " · defaulted=[" + string.Join(",", r.Defaulted) + "]" +
            " · schema_digest=" + ShortDigest(r.SchemaDigest) + " · instance_digest=" + ShortDigest(r.InstanceDigest);
    }

    private void OnSaveInstance(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var typeId = TypeIdForInstance();
        if (typeId.Length == 0) { ErrorText.Text = "缺少实例类型 id"; return; }
        var id = (InstanceIdBox.Text ?? "").Trim();
        var upgrade = UpgradeCheck.IsChecked == true;
        var res = modeler.InstanceSave(typeId, CollectForm(), id.Length > 0 ? id : null,
            ConfirmCheck.IsChecked == true, upgrade ? _vm.ActiveVersion : null, upgrade,
            DeferRefsCheck.IsChecked == true);
        var r = res.Value;
        if (r is not null)
        {
            InstanceIdBox.Text = r.Id;
            StatusText.Text = "已保存 " + r.Id + " · type=" + r.Type + "@" + r.Version + " · already=" + BoolText(r.Already) +
                " · instance_digest=" + r.InstanceDigest + " · defaulted=[" + string.Join(",", r.Defaulted) + "] · path=" + r.Path;
            ErrorText.Text = "";
            RefreshInstances();
        }
        else
        {
            ErrorText.Text = res.Error;
            StatusText.Text = "保存被拒（原实例文件未改动，草稿仍在表单里）：" + res.Error;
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
            ErrorText.Text = r is not null ? "未找到实例 " + id : res.Error;
            return;
        }
        var inst = r.Instance;
        if (inst is null) { ErrorText.Text = "实例内容不可读：" + id; return; }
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
            ? "stale=true：实例绑定 type=" + ty + "@" + ver + "（旧版本，仍可检）；活动版本=" + r.ActiveVersion + "。改字段后旧实例不自动改；显式保存时勾选 upgrade 或新建实例。"
            : "stale=false：实例绑定当前活动版本 " + ver + "。";
        StatusText.Text = "已重开 " + id + " · valid=" + BoolText(r.Valid) + " · type=" + ty + "@" + ver +
            " · instance_digest=" + ShortDigest(inst.InstanceDigest) + " · defaulted=[" + string.Join(",", r.Defaulted) + "]";
        ErrorText.Text = r.Valid ? "" : "重验未通过（见 issues / 字段旁文字）";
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
        StatusText.Text = "重验 count=" + r.Count + " · valid=" + r.Valid + " · stale=" + r.Stale + " · invalid=" + r.Invalid +
            " · missing_type=" + r.MissingType + "（旧实例不自动迁移/改数据）";
        RefreshInstances();
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var id = (InstanceIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "先选中/打开一个实例再导出"; return; }
        var res = modeler.InstanceExport(id, (ExportOutBox.Text ?? "").Trim(), ConfirmCheck.IsChecked == true);
        var r = res.Value;
        if (r is not null)
        {
            ExportResultText.Text = "已导出 " + r.Id + " → " + r.Out + " · schema_valid=" + BoolText(r.SchemaValid) +
                " · type_digest=" + r.TypeDigest + " · schema_digest=" + r.SchemaDigest + " · instance_digest=" + r.InstanceDigest +
                "（导出物=完整 nf-object-instance/1，可独立过该版本 schema）";
            StatusText.Text = "导出成功；未通过校验的实例不会导出（失败零写入）。";
            ErrorText.Text = "";
        }
        else
        {
            ErrorText.Text = res.Error;
            ExportResultText.Text = "导出失败：" + res.Error;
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
            ExportResultText.Text = "读取导出物失败：" + file.Message + "（先导出再核验）";
            return;
        }
        if (file.Status == ObjectExportVerifyFileStatus.NotObject)
        {
            ExportResultText.Text = "导出物不是 JSON object：" + rel;
            return;
        }
        var res = file.Verify;
        var r = res.Value;
        if (r is not null)
        {
            var issues = r.Issues;
            ExportResultText.Text = "独立核验 valid=" + BoolText(r.Valid) + " · type=" + r.TypeId + "@" + r.TypeVersion +
                " · schema_digest=" + r.SchemaDigest + " · instance_digest=" + r.InstanceDigest +
                (issues.Count == 0 ? "（结构 + digest 重算 + 类型 schema 全过）" : " · issues=" + string.Join("; ", issues.Select(q => q.Code + " " + q.Path + " " + q.Message)));
            StatusText.Text = "object-export-verify 只读复核完成。";
        }
        else ErrorText.Text = res.Error;
    }

    private void OnDeleteInstance(object sender, RoutedEventArgs e)
    {
        var modeler = ReadyModeler();
        if (modeler is null) return;
        var id = (InstanceIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "先选中/打开一个实例再删除"; return; }
        var res = modeler.InstanceDelete(id, ConfirmCheck.IsChecked == true);
        var r = res.Value;
        if (r is not null)
        {
            StatusText.Text = "已删除实例 " + id + "（path=" + r.Path + "）；指向它的 ref 重验将报 NF-OBJ-028（不静默有效）。";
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
        if (q.Length == 0) { ErrorText.Text = "搜索词不能为空（按实例的 type / fields 字段名 / 字段值子串匹配）"; return; }
        var typeId = (InstanceTypeBox.Text ?? "").Trim();
        var field = (SearchFieldBox.Text ?? "").Trim();
        var res = modeler.InstanceSearch(q, typeId.Length > 0 ? typeId : null, field.Length > 0 ? field : null, null);
        var r = res.Value;
        if (r is null) { ErrorText.Text = res.Error; return; }
        SearchResultList.Items.Clear();
        foreach (var ho in r.Hits) SearchResultList.Items.Add(ho.Line);
        StatusText.Text = "搜索 " + q + " → total=" + r.Total + " · count=" + r.Count +
            "（统一索引：实例自带 type 元数据 + fields；新类型无需额外配置，旧类型不受影响）";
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
