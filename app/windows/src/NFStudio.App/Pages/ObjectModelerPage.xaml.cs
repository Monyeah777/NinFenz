using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-21 对象类型可视化建模器 Studio 页：
/// 类型列表/来源 → 字段表格增删改/上下移（按 type 切换属性：enum 选项、ref kind/type/scope、string/number 约束）→
/// 实时 core 校验+编译 JSON Schema 预览（schema_digest）→ 勾选确认注册；→ 实例自动表单（控件由字段 type 自动生成：
/// text/number/integer/checkbox/select/ref；label/required/default/说明/枚举下拉；错误就地文字化）→ 校验/保存/重开/导出/搜索/重验。
/// 不在 C# 另造规则：全部经 ObjectTypeService 走同一 Rust 核心 op，与 CLI/MCP 同 schema_digest/instance_digest/issues。
/// 键盘可达（Tab/Enter）、AutomationProperties.Name、LiveSetting 读屏；状态以文字表达不只颜色。UI smoke / WinUI 实跑与否见方案 §10。
/// </summary>
public sealed partial class ObjectModelerPage : Page
{
    private readonly List<JsonObject> _fields = new();
    private int _selectedField = -1;
    private bool _loading;
    private string? _activeVersion;
    private string _formTypeId = "";
    private readonly Dictionary<string, FrameworkElement> _controls = new();
    private readonly Dictionary<string, TextBlock> _errorSlots = new();
    private readonly Dictionary<string, string> _controlKinds = new();

    public ObjectModelerPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static bool Truth(JsonNode? n)
    {
        try { return n is JsonValue v && v.TryGetValue<bool>(out var b) && b; } catch { return false; }
    }

    private static string ShortDigest(string v) => v.Length > 16 ? v.Substring(0, 16) + "…" : v;

    private static string Err(CoreResponse r) =>
        (r.Error?.Code ?? "") + " · " + (r.Error?.Message ?? "") + " · 修复指引：" + (r.Error?.Fix ?? "");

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
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.ObjectTypes?.Root ?? "(未就绪)") +
            " · 类型库 <root>/object-types/<id>/<version>.json；实例 <root>/object-instances/<id>.json；只读本地，不联网。";
        LinksText.Text = "互操作：ref 目标按 V6-07 nf:// 地址解析（object 指向本库实例）；V6-17 域包 types/*.json 与 V6-20 已装离线包类型自动进类型列表；" +
            "V6-19 nf refs who-uses --kind object_type|object_instance 可查谁用；CLI nf object-type / nf object 与 MCP 同 digest。";
        ExportOutBox.Text = "exports/obj_export.json";
        if (AppServices.ObjectTypes is null)
        {
            StatusText.Text = "对象类型建模器服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        StatusText.Text = "就绪：先「刷新类型列表」→ 选类型；字段编辑器内改完点「更新选中字段」或「添加字段」→ 实时预览 → 勾选确认 → 注册；再到实例区自动表单填写/校验/保存/导出/搜索。";
        RefreshTypes();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private bool Ready()
    {
        if (AppServices.ObjectTypes is null)
        {
            ErrorText.Text = "对象类型建模器服务未就绪";
            return false;
        }
        ErrorText.Text = "";
        return true;
    }

    // ------------------------------------------------------------ types

    private void RefreshTypes()
    {
        if (!Ready()) return;
        var svc = AppServices.ObjectTypes!;
        var res = svc.TypeList();
        TypeList.Items.Clear();
        if (res.Result is not JsonObject r)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "列类型失败：" + Err(res);
            return;
        }
        var n = 0;
        foreach (var t in r["types"] as JsonArray ?? new JsonArray())
        {
            if (t is not JsonObject to) continue;
            n++;
            TypeList.Items.Add(S(to["id"]) + "@" + S(to["version"]) + " [" + S(to["origin"]) + "] fields=" + S(to["field_count"]) +
                " type_digest=" + ShortDigest(S(to["type_digest"])) + " schema_digest=" + ShortDigest(S(to["schema_digest"])) +
                " versions=" + S(to["versions_count"]) + " path=" + S(to["path"]));
        }
        foreach (var inv in r["invalid"] as JsonArray ?? new JsonArray())
        {
            if (inv is JsonObject io) TypeList.Items.Add("! " + S(io["path"]) + " " + S(io["code"]) + ": " + S(io["message"]));
        }
        StatusText.Text = "对象类型 count=" + n + " · invalid=" + ((r["invalid"] as JsonArray)?.Count ?? 0) +
            " · 每 id 活动版本（本地库优先，其次已装域包/V6-20 离线包）";
    }

    private void OnRefreshTypes(object sender, RoutedEventArgs e) => RefreshTypes();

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
            _fields.Clear();
            _selectedField = -1;
            FieldList.Items.Clear();
            _loadedType = null;
            PreviewType(false);
        }
        finally { _loading = false; }
        StatusText.Text = "新建类型：填 id/title/version 与字段（名称/标签/类型/必填/默认/枚举/约束/ref）→ 校验并预览。";
    }

    private JsonObject? _loadedType;

    private JsonObject BuildDraft()
    {
        var arr = new JsonArray();
        foreach (var f in _fields) arr.Add(f.DeepClone());
        var draft = new JsonObject
        {
            ["schema"] = "nf-object-type/1",
            ["id"] = (TypeIdBox.Text ?? "").Trim(),
            ["title"] = (TypeTitleBox.Text ?? "").Trim(),
            ["version"] = (TypeVersionBox.Text ?? "").Trim(),
            ["fields"] = arr,
        };
        var desc = (TypeDescBox.Text ?? "").Trim();
        if (desc.Length > 0) draft["description"] = desc;
        return draft;
    }

    private void OnTypeMetaChanged(object sender, TextChangedEventArgs e)
    {
        if (_loading) return;
        PreviewType(false);
    }

    private void PreviewType(bool fillError = true)
    {
        if (AppServices.ObjectTypes is null || TypeIdBox is null) return;
        var res = AppServices.ObjectTypes.TypeValidate(BuildDraft());
        if (res.Result is not JsonObject r)
        {
            ErrorText.Text = Err(res);
            return;
        }
        TypeIssueList.Items.Clear();
        foreach (var it in r["issues"] as JsonArray ?? new JsonArray())
        {
            if (it is JsonObject io)
                TypeIssueList.Items.Add(S(io["code"]) + " " + S(io["path"]) + ": " + S(io["message"]) + " → " + S(io["fix"]));
        }
        if (Truth(r["valid"]))
        {
            _loadedType = r["type"] as JsonObject;
            SchemaDigestText.Text = "valid=true · type_digest=" + S(r["type_digest"]) + " · schema_digest=" + S(r["schema_digest"]);
            var compiled = r["compiled"] as JsonObject;
            SchemaPreviewText.Text = compiled?.ToJsonString(new JsonSerializerOptions { WriteIndented = true }) ?? "";
            if (fillError) ErrorText.Text = "";
        }
        else
        {
            SchemaDigestText.Text = "valid=false · issues=" + ((r["issues"] as JsonArray)?.Count ?? 0);
            SchemaPreviewText.Text = "（校验未通过，暂无编译 schema；先修 issues）";
            if (fillError && r["issues"] is JsonArray ia && ia.Count > 0 && ia[0] is JsonObject io)
                ErrorText.Text = S(io["code"]) + " " + S(io["path"]) + ": " + S(io["message"]) + " · 修复：" + S(io["fix"]);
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
        if (!Ready()) return;
        var res = AppServices.ObjectTypes!.TypeShow(id, version);
        if (res.Result is not JsonObject r || !Truth(r["found"]))
        {
            ErrorText.Text = res.Result is JsonObject rr ? "未找到类型 " + id : Err(res);
            return;
        }
        _loading = true;
        try
        {
            var t = r["type"] as JsonObject ?? new JsonObject();
            TypeIdBox.Text = S(t["id"]);
            TypeTitleBox.Text = S(t["title"]);
            TypeVersionBox.Text = S(t["version"]);
            TypeDescBox.Text = S(t["description"]);
            var src = t["source"] as JsonObject ?? new JsonObject();
            TypeSourceText.Text = "origin=" + S(r["origin"]) + " · source.kind=" + S(src["kind"]) + " source.id=" + S(src["id"]) +
                " path=" + S(src["path"]) + " digest=" + S(src["digest"]) + " · active_version=" + S(r["active_version"]) +
                " · versions=" + ((r["versions"] as JsonArray)?.Count ?? 0);
            SchemaDigestText.Text = "valid=" + S(r["valid"]) + " · type_digest=" + S(t["type_digest"]) + " · schema_digest=" + S(r["schema_digest"]);
            SchemaPreviewText.Text = (r["compiled"] as JsonObject)?.ToJsonString(new JsonSerializerOptions { WriteIndented = true }) ?? "";
            _loadedType = t;
            _fields.Clear();
            foreach (var f in t["fields"] as JsonArray ?? new JsonArray())
                if (f is JsonObject fo) _fields.Add(fo.DeepClone().AsObject());
            _selectedField = -1;
            RefreshFieldList();
            InstanceTypeBox.Text = S(t["id"]);
            _activeVersion = S(r["active_version"]);
            _form = r["form"] as JsonObject;
            if (_form is not null) BuildForm(_form, null);
        }
        finally { _loading = false; }
        StatusText.Text = "已载入类型 " + id + (version is null ? "（活动版本）" : "@" + version) + "：字段 " + _fields.Count + " 个；自动表单已按字段生成。";
    }

    // ------------------------------------------------------------ field editor

    private static string FieldLine(JsonObject f)
    {
        var parts = new List<string>();
        if (Truth(f["required"])) parts.Add("required");
        if (f.ContainsKey("default")) parts.Add("default=" + (f["default"]?.ToJsonString() ?? "null"));
        if (f["enum"] is JsonArray ea) parts.Add("enum=[" + string.Join(",", ea.Select(S)) + "]");
        if (f["ref"] is JsonObject ro) parts.Add("ref=" + S(ro["kind"]) + (ro["type"] is not null ? ":" + S(ro["type"]) : "") + (ro["scope"] is not null ? "/" + S(ro["scope"]) : ""));
        foreach (var k in new[] { "min_length", "max_length", "minimum", "maximum", "pattern" })
            if (f[k] is not null) parts.Add(k + "=" + S(f[k]));
        return S(f["name"]) + " (" + S(f["label"]) + ") " + S(f["type"]) + " [" + string.Join(" ", parts) + "]";
    }

    private void RefreshFieldList()
    {
        FieldList.Items.Clear();
        foreach (var f in _fields) FieldList.Items.Add(FieldLine(f));
        if (_selectedField >= 0 && _selectedField < FieldList.Items.Count) FieldList.SelectedIndex = _selectedField;
    }

    private void OnFieldSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || FieldList.SelectedIndex < 0 || FieldList.SelectedIndex >= _fields.Count) return;
        _selectedField = FieldList.SelectedIndex;
        LoadFieldIntoEditors(_fields[_selectedField]);
    }

    private void OnFieldKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter && FieldList.SelectedItem is string) OnUpdateField(sender, new RoutedEventArgs());
    }

    private void LoadFieldIntoEditors(JsonObject f)
    {
        _loading = true;
        try
        {
            FieldNameBox.Text = S(f["name"]);
            FieldLabelBox.Text = S(f["label"]);
            SelectComp(FieldTypeBox, S(f["type"]));
            FieldRequiredCheck.IsChecked = Truth(f["required"]);
            FieldDefaultBox.Text = f.ContainsKey("default") ? (f["default"]?.ToJsonString() ?? "") : "";
            FieldEnumBox.Text = f["enum"] is JsonArray ea ? string.Join(",", ea.Select(S)) : "";
            FieldMinLengthBox.Text = f["min_length"] is not null ? S(f["min_length"]) : "";
            FieldMaxLengthBox.Text = f["max_length"] is not null ? S(f["max_length"]) : "";
            FieldMinimumBox.Text = f["minimum"] is not null ? S(f["minimum"]) : "";
            FieldMaximumBox.Text = f["maximum"] is not null ? S(f["maximum"]) : "";
            FieldPatternBox.Text = S(f["pattern"]);
            FieldDescriptionBox.Text = S(f["description"]);
            if (f["ref"] is JsonObject ro)
            {
                SelectComp(FieldRefKindBox, S(ro["kind"]));
                FieldRefTypeBox.Text = S(ro["type"]);
                SelectComp(FieldRefScopeBox, ro["scope"] is null ? "any" : S(ro["scope"]));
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

    private static bool TryInt(string? text, out long v)
    {
        v = 0;
        return long.TryParse((text ?? "").Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out v);
    }

    private JsonObject? FieldFromEditors()
    {
        var name = (FieldNameBox.Text ?? "").Trim();
        var label = (FieldLabelBox.Text ?? "").Trim();
        var ty = Comp(FieldTypeBox);
        if (name.Length == 0 || label.Length == 0)
        {
            ErrorText.Text = "字段 name 与 label 不能为空（type=" + ty + "）";
            return null;
        }
        var f = new JsonObject { ["name"] = name, ["label"] = label, ["type"] = ty };
        if (FieldRequiredCheck.IsChecked == true) f["required"] = true;
        var defText = (FieldDefaultBox.Text ?? "").Trim();
        if (defText.Length > 0)
        {
            try { f["default"] = JsonNode.Parse(defText); }
            catch { f["default"] = JsonValue.Create(defText); }
        }
        if (ty == "enum")
        {
            var opts = (FieldEnumBox.Text ?? "").Replace("，", ",").Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToList();
            var arr = new JsonArray();
            foreach (var o in opts) arr.Add(o);
            f["enum"] = arr;
        }
        if (ty == "string")
        {
            if (!string.IsNullOrWhiteSpace(FieldMinLengthBox.Text))
            {
                if (!TryInt(FieldMinLengthBox.Text, out var v)) { ErrorText.Text = "min_length 必须是非负整数"; return null; }
                f["min_length"] = v;
            }
            if (!string.IsNullOrWhiteSpace(FieldMaxLengthBox.Text))
            {
                if (!TryInt(FieldMaxLengthBox.Text, out var v)) { ErrorText.Text = "max_length 必须是非负整数"; return null; }
                f["max_length"] = v;
            }
            var p = (FieldPatternBox.Text ?? "").Trim();
            if (p.Length > 0) f["pattern"] = p;
        }
        if (ty == "number" || ty == "integer")
        {
            if (!string.IsNullOrWhiteSpace(FieldMinimumBox.Text))
            {
                if (!double.TryParse(FieldMinimumBox.Text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v)) { ErrorText.Text = "minimum 必须是数字"; return null; }
                f["minimum"] = v;
            }
            if (!string.IsNullOrWhiteSpace(FieldMaximumBox.Text))
            {
                if (!double.TryParse(FieldMaximumBox.Text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v)) { ErrorText.Text = "maximum 必须是数字"; return null; }
                f["maximum"] = v;
            }
        }
        if (ty == "ref")
        {
            var r = new JsonObject { ["kind"] = Comp(FieldRefKindBox) };
            var rt = (FieldRefTypeBox.Text ?? "").Trim();
            if (rt.Length > 0) r["type"] = rt;
            r["scope"] = Comp(FieldRefScopeBox);
            f["ref"] = r;
        }
        var desc = (FieldDescriptionBox.Text ?? "").Trim();
        if (desc.Length > 0) f["description"] = desc;
        return f;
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
        var name = S(f["name"]);
        if (_fields.Any(x => S(x["name"]) == name)) { ErrorText.Text = "字段名重复：" + name + "（字段名必须唯一）"; return; }
        _fields.Add(f);
        _selectedField = _fields.Count - 1;
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = "已添加字段 " + name + "（" + _fields.Count + " 个）；预览已实时重算；记得勾选确认并注册。";
    }

    private void OnUpdateField(object sender, RoutedEventArgs e)
    {
        if (_selectedField < 0 || _selectedField >= _fields.Count) { ErrorText.Text = "先在字段列表选中一行再更新"; return; }
        var f = FieldFromEditors();
        if (f is null) return;
        var name = S(f["name"]);
        var dup = _fields.Where((x, i) => i != _selectedField && S(x["name"]) == name).Any();
        if (dup) { ErrorText.Text = "字段名重复：" + name; return; }
        _fields[_selectedField] = f;
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = "已更新字段 " + name + "（实时预览已重算）。";
    }

    private void OnRemoveField(object sender, RoutedEventArgs e)
    {
        if (_selectedField < 0 || _selectedField >= _fields.Count) { ErrorText.Text = "先在字段列表选中一行再删除"; return; }
        var name = S(_fields[_selectedField]["name"]);
        _fields.RemoveAt(_selectedField);
        _selectedField = Math.Min(_selectedField, _fields.Count - 1);
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = "已删除字段 " + name + "（" + _fields.Count + " 个）；预览已重算。";
    }

    private void OnMoveUp(object sender, RoutedEventArgs e) => MoveField(-1);
    private void OnMoveDown(object sender, RoutedEventArgs e) => MoveField(1);

    private void MoveField(int delta)
    {
        var i = _selectedField;
        var j = i + delta;
        if (i < 0 || i >= _fields.Count || j < 0 || j >= _fields.Count) return;
        (_fields[i], _fields[j]) = (_fields[j], _fields[i]);
        _selectedField = j;
        RefreshFieldList();
        PreviewType(false);
        StatusText.Text = "字段顺序已调整（上下移）；schema required 顺序随声明顺序变化，schema_digest 随之重算。";
    }

    private void OnTypeSave(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var draft = BuildDraft();
        var confirm = ConfirmCheck.IsChecked == true;
        var res = AppServices.ObjectTypes!.TypeRegister(draft, confirm);
        if (res.Result is JsonObject r)
        {
            StatusText.Text = "已注册 " + S(r["id"]) + "@" + S(r["version"]) + "（already=" + S(r["already"]) + "）· type_digest=" +
                S(r["type_digest"]) + " · schema_digest=" + S(r["schema_digest"]) + " · path=" + S(r["path"]);
            ErrorText.Text = "";
            RefreshTypes();
        }
        else
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "注册失败：" + Err(res);
        }
    }

    // ------------------------------------------------------------ instance auto form

    private JsonObject? _form;

    private static TextBox TextEditor(JsonObject fo, string value)
    {
        var tb = new TextBox { Text = value, AcceptsReturn = false };
        if ((fo["ref"] as JsonObject) is JsonObject ro)
            tb.PlaceholderText = "nf://" + S(ro["kind"]) + (S(ro["kind"]) == "object" ? "/obj_…" : "/<id>");
        return tb;
    }

    private static string DefaultText(JsonObject fo)
    {
        if (!fo.ContainsKey("default") || fo["default"] is null) return "";
        var n = fo["default"];
        if (n is JsonValue v)
        {
            try
            {
                if (v.TryGetValue<string>(out var s)) return s;
                if (v.TryGetValue<bool>(out var b)) return b ? "true" : "false";
            }
            catch { }
            return n.ToJsonString();
        }
        return n.ToJsonString();
    }

    private void BuildForm(JsonObject form, JsonObject? values)
    {
        _controls.Clear();
        _errorSlots.Clear();
        _controlKinds.Clear();
        FormPanel.Children.Clear();
        _form = form;
        _formTypeId = S(form["type"]);
        foreach (var fn in form["fields"] as JsonArray ?? new JsonArray())
        {
            if (fn is not JsonObject fo) continue;
            var name = S(fo["name"]);
            var label = S(fo["label"]);
            var control = S(fo["control"]);
            var required = Truth(fo["required"]);
            var desc = S(fo["description"]);
            var stack = new StackPanel { Spacing = 2 };
            var header = new TextBlock { Text = label + " (" + name + ")" + (required ? " *必填" : "") + " · " + control, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold };
            AutomationProperties.SetName(header, "字段 " + name + " " + label + (required ? " 必填" : " 可选") + " 控件类型 " + control);
            stack.Children.Add(header);
            if (desc.Length > 0)
            {
                stack.Children.Add(new TextBlock { Text = desc, Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.Gray), TextWrapping = TextWrapping.Wrap });
            }
            FrameworkElement editor;
            var defText = DefaultText(fo);
            switch (control)
            {
                case "checkbox":
                    var cb = new CheckBox { Content = label, IsChecked = defText == "true" };
                    editor = cb;
                    break;
                case "select":
                    var combo = new ComboBox();
                    var defVal = defText;
                    foreach (var opt in fo["options"] as JsonArray ?? new JsonArray())
                    {
                        if (opt is JsonObject oo)
                        {
                            var val = S(oo["value"]);
                            combo.Items.Add(new ComboBoxItem { Content = val });
                            if (val == defVal) combo.SelectedIndex = combo.Items.Count - 1;
                        }
                    }
                    editor = combo;
                    break;
                case "number":
                case "integer":
                    var nb = new NumberBox { PlaceholderText = defText };
                    if (double.TryParse(defText, NumberStyles.Float, CultureInfo.InvariantCulture, out var dv)) nb.Value = dv;
                    if (fo["constraints"] is JsonObject cons)
                    {
                        if (cons["minimum"] is not null && double.TryParse(S(cons["minimum"]), NumberStyles.Float, CultureInfo.InvariantCulture, out var mn)) nb.Minimum = mn;
                        if (cons["maximum"] is not null && double.TryParse(S(cons["maximum"]), NumberStyles.Float, CultureInfo.InvariantCulture, out var mx)) nb.Maximum = mx;
                    }
                    editor = nb;
                    break;
                default:
                    var tb = TextEditor(fo, defText);
                    if (fo["constraints"] is JsonObject cs)
                    {
                        if (cs["max_length"] is not null && int.TryParse(S(cs["max_length"]), out var ml) && ml > 0) tb.MaxLength = ml;
                    }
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

    private static string ValText(JsonNode? n)
    {
        if (n is null) return "";
        if (n is JsonValue v)
        {
            try
            {
                if (v.TryGetValue<string>(out var s)) return s;
                if (v.TryGetValue<bool>(out var b)) return b ? "true" : "false";
            }
            catch { }
            return n.ToJsonString();
        }
        return n.ToJsonString();
    }

    private void FillForm(JsonObject values)
    {
        foreach (var kv in values)
        {
            if (!_controls.TryGetValue(kv.Key, out var ctl)) continue;
            switch (ctl)
            {
                case TextBox tb: tb.Text = ValText(kv.Value); break;
                case CheckBox cb: cb.IsChecked = Truth(kv.Value); break;
                case NumberBox nb:
                    if (double.TryParse(ValText(kv.Value), NumberStyles.Float, CultureInfo.InvariantCulture, out var d)) nb.Value = d;
                    break;
                case ComboBox cm:
                    var want = ValText(kv.Value);
                    for (var i = 0; i < cm.Items.Count; i++)
                        if (cm.Items[i] is ComboBoxItem ci && (ci.Content?.ToString() ?? "") == want) { cm.SelectedIndex = i; break; }
                    break;
            }
        }
    }

    private JsonObject CollectForm()
    {
        var fields = new JsonObject();
        foreach (var kv in _controls)
        {
            var kind = _controlKinds.TryGetValue(kv.Key, out var k) ? k : "text";
            switch (kv.Value)
            {
                case TextBox tb:
                    var text = tb.Text ?? "";
                    if (text.Length > 0) fields[kv.Key] = text;
                    break;
                case CheckBox cb:
                    fields[kv.Key] = cb.IsChecked == true;
                    break;
                case ComboBox cm:
                    if (cm.SelectedItem is ComboBoxItem ci) fields[kv.Key] = ci.Content?.ToString() ?? "";
                    break;
                case NumberBox nb:
                    if (!double.IsNaN(nb.Value))
                    {
                        if (kind == "integer" && nb.Value == Math.Floor(nb.Value)) fields[kv.Key] = (long)nb.Value;
                        else fields[kv.Key] = nb.Value;
                    }
                    break;
            }
        }
        return fields;
    }

    private void ShowIssues(JsonArray? issues)
    {
        InstanceIssueList.Items.Clear();
        foreach (var slot in _errorSlots.Values) slot.Text = "";
        foreach (var it in issues ?? new JsonArray())
        {
            if (it is not JsonObject io) continue;
            InstanceIssueList.Items.Add(S(io["code"]) + " " + S(io["path"]) + ": " + S(io["message"]) + " → " + S(io["fix"]));
            var p = S(io["path"]);
            var nm = p.StartsWith("$.") ? p.Substring(2).Split('.', '[')[0] : "";
            if (nm.Length > 0 && _errorSlots.TryGetValue(nm, out var slot))
                slot.Text = S(io["code"]) + " " + S(io["message"]);
        }
    }

    private string TypeIdForInstance() => (InstanceTypeBox.Text ?? "").Trim().Length > 0 ? (InstanceTypeBox.Text ?? "").Trim() : _formTypeId;

    private void OnNewInstance(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var typeId = TypeIdForInstance();
        if (typeId.Length == 0) { ErrorText.Text = "先选类型或在实例类型 id 里填类型 id"; return; }
        var res = AppServices.ObjectTypes!.TypeShow(typeId);
        if (res.Result is not JsonObject r || !Truth(r["found"]) || r["form"] is not JsonObject form)
        {
            ErrorText.Text = res.Result is JsonObject ? "类型不存在：先用 object-type register 注册 " + typeId : Err(res);
            return;
        }
        _activeVersion = S(r["active_version"]);
        _loadedType = r["type"] as JsonObject;
        InstanceIdBox.Text = "";
        InstanceTypeBox.Text = typeId;
        BuildForm(form, null);
        ShowIssues(null);
        StaleText.Text = "";
        ExportResultText.Text = "";
        StatusText.Text = "已按类型 " + typeId + " 自动生成空白表单（控件/必填/默认/枚举/说明全部来自字段定义）。填写后点「校验」或「保存」。";
    }

    private void OnValidateInstance(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var typeId = TypeIdForInstance();
        if (typeId.Length == 0) { ErrorText.Text = "缺少实例类型 id"; return; }
        var id = (InstanceIdBox.Text ?? "").Trim();
        var res = AppServices.ObjectTypes!.InstanceValidate(typeId, CollectForm(), DeferRefsCheck.IsChecked == true, id.Length > 0 ? id : null);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var issues = r["issues"] as JsonArray;
        ShowIssues(issues);
        ErrorText.Text = Truth(r["valid"]) ? "" : ("校验未通过：" + ((issues?.Count ?? 0)) + " 条 issues（见下方与字段旁文字）");
        StatusText.Text = "valid=" + S(r["valid"]) + " · type=" + S(r["type_id"]) + "@" + S(r["type_version"]) +
            " · defaulted=[" + string.Join(",", (r["defaulted"] as JsonArray ?? new JsonArray()).Select(S)) + "]" +
            " · schema_digest=" + ShortDigest(S(r["schema_digest"])) + " · instance_digest=" + ShortDigest(S(r["instance_digest"]));
    }

    private void OnSaveInstance(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var typeId = TypeIdForInstance();
        if (typeId.Length == 0) { ErrorText.Text = "缺少实例类型 id"; return; }
        var id = (InstanceIdBox.Text ?? "").Trim();
        var upgrade = UpgradeCheck.IsChecked == true;
        var res = AppServices.ObjectTypes!.InstanceSave(typeId, CollectForm(), id.Length > 0 ? id : null,
            ConfirmCheck.IsChecked == true, upgrade ? _activeVersion : null, upgrade,
            null, DeferRefsCheck.IsChecked == true);
        if (res.Result is JsonObject r)
        {
            InstanceIdBox.Text = S(r["id"]);
            StatusText.Text = "已保存 " + S(r["id"]) + " · type=" + S(r["type"]) + "@" + S(r["version"]) + " · already=" + S(r["already"]) +
                " · instance_digest=" + S(r["instance_digest"]) + " · defaulted=[" + string.Join(",", (r["defaulted"] as JsonArray ?? new JsonArray()).Select(S)) + "] · path=" + S(r["path"]);
            ErrorText.Text = "";
            RefreshInstances();
        }
        else
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "保存被拒（原实例文件未改动，草稿仍在表单里）：" + Err(res);
        }
    }

    private void RefreshInstances()
    {
        if (AppServices.ObjectTypes is null) return;
        var res = AppServices.ObjectTypes.InstanceList(null);
        InstanceList.Items.Clear();
        if (res.Result is not JsonObject r) return;
        foreach (var i in r["instances"] as JsonArray ?? new JsonArray())
        {
            if (i is not JsonObject io) continue;
            InstanceList.Items.Add(S(io["id"]) + " type=" + S(io["type"]) + "@" + S(io["type_version"]) + " state=" + S(io["state"]) +
                " instance_digest=" + ShortDigest(S(io["instance_digest"])) + " path=" + S(io["path"]));
        }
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
        if (!Ready()) return;
        var res = AppServices.ObjectTypes!.InstanceShow(id);
        if (res.Result is not JsonObject r || !Truth(r["found"]))
        {
            ErrorText.Text = res.Result is JsonObject ? "未找到实例 " + id : Err(res);
            return;
        }
        var inst = r["instance"] as JsonObject;
        if (inst is null) { ErrorText.Text = "实例内容不可读：" + id; return; }
        var ty = S(inst["type"]);
        var ver = S(inst["type_version"]);
        InstanceIdBox.Text = S(inst["id"]);
        InstanceTypeBox.Text = ty;
        var tshow = AppServices.ObjectTypes.TypeShow(ty, ver);
        if (tshow.Result is JsonObject ts && Truth(ts["found"]) && ts["form"] is JsonObject form)
        {
            BuildForm(form, inst["fields"] as JsonObject ?? new JsonObject());
        }
        ShowIssues(r["issues"] as JsonArray);
        _activeVersion = S(r["active_version"]);
        var stale = Truth(r["stale"]);
        StaleText.Text = stale
            ? "stale=true：实例绑定 type=" + ty + "@" + ver + "（旧版本，仍可检）；活动版本=" + _activeVersion + "。改字段后旧实例不自动改；显式保存时勾选 upgrade 或新建实例。"
            : "stale=false：实例绑定当前活动版本 " + ver + "。";
        StatusText.Text = "已重开 " + id + " · valid=" + S(r["valid"]) + " · type=" + ty + "@" + ver +
            " · instance_digest=" + ShortDigest(S(inst["instance_digest"])) + " · defaulted=[" + string.Join(",", (r["defaulted"] as JsonArray ?? new JsonArray()).Select(S)) + "]";
        ErrorText.Text = Truth(r["valid"]) ? "" : "重验未通过（见 issues / 字段旁文字）";
    }

    private void OnRevalidate(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var res = AppServices.ObjectTypes!.InstanceRevalidate(null);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>();
        foreach (var x in r["results"] as JsonArray ?? new JsonArray())
        {
            if (x is not JsonObject xo) continue;
            var l = S(xo["id"]) + " " + S(xo["type"]) + "@" + S(xo["type_version"]) + " state=" + S(xo["state"]) + " latest_valid=" + S(xo["latest_valid"]);
            if (xo["latest_issues"] is JsonArray la && la.Count > 0)
                l += " latest_issues: " + string.Join("; ", la.OfType<JsonObject>().Select(q => S(q["code"]) + " " + S(q["path"]) + " " + S(q["message"])));
            lines.Add(l);
        }
        foreach (var inv in r["invalid_files"] as JsonArray ?? new JsonArray())
            if (inv is JsonObject io) lines.Add("! " + S(io["path"]) + " " + S(io["code"]) + ": " + S(io["message"]));
        StaleText.Text = string.Join("\n", lines.Take(12));
        StatusText.Text = "重验 count=" + S(r["count"]) + " · valid=" + S(r["valid"]) + " · stale=" + S(r["stale"]) + " · invalid=" + S(r["invalid"]) +
            " · missing_type=" + S(r["missing_type"]) + "（旧实例不自动迁移/改数据）";
        RefreshInstances();
    }

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var id = (InstanceIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "先选中/打开一个实例再导出"; return; }
        var res = AppServices.ObjectTypes!.InstanceExport(id, (ExportOutBox.Text ?? "").Trim(), ConfirmCheck.IsChecked == true);
        if (res.Result is JsonObject r)
        {
            ExportResultText.Text = "已导出 " + S(r["id"]) + " → " + S(r["out"]) + " · schema_valid=" + S(r["schema_valid"]) +
                " · type_digest=" + S(r["type_digest"]) + " · schema_digest=" + S(r["schema_digest"]) + " · instance_digest=" + S(r["instance_digest"]) +
                "（导出物=完整 nf-object-instance/1，可独立过该版本 schema）";
            StatusText.Text = "导出成功；未通过校验的实例不会导出（失败零写入）。";
            ErrorText.Text = "";
        }
        else
        {
            ErrorText.Text = Err(res);
            ExportResultText.Text = "导出失败：" + Err(res);
        }
    }

    private void OnVerifyExport(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var rel = (ExportOutBox.Text ?? "").Trim();
        var root = AppServices.ObjectTypes!.Root;
        var path = System.IO.Path.Combine(root, rel.Replace('/', System.IO.Path.DirectorySeparatorChar));
        try
        {
            var doc = JsonNode.Parse(System.IO.File.ReadAllText(path)) as JsonObject;
            if (doc is null) { ExportResultText.Text = "导出物不是 JSON object：" + rel; return; }
            var res = AppServices.ObjectTypes.ExportVerify(doc, null, true);
            if (res.Result is JsonObject r)
            {
                var issues = r["issues"] as JsonArray ?? new JsonArray();
                ExportResultText.Text = "独立核验 valid=" + S(r["valid"]) + " · type=" + S(r["type_id"]) + "@" + S(r["type_version"]) +
                    " · schema_digest=" + S(r["schema_digest"]) + " · instance_digest=" + S(r["instance_digest"]) +
                    (issues.Count == 0 ? "（结构 + digest 重算 + 类型 schema 全过）" : " · issues=" + string.Join("; ", issues.OfType<JsonObject>().Select(q => S(q["code"]) + " " + S(q["path"]) + " " + S(q["message"]))));
                StatusText.Text = "object-export-verify 只读复核完成。";
            }
            else ErrorText.Text = Err(res);
        }
        catch (Exception ex)
        {
            ExportResultText.Text = "读取导出物失败：" + ex.Message + "（先导出再核验）";
        }
    }

    private void OnDeleteInstance(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var id = (InstanceIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "先选中/打开一个实例再删除"; return; }
        var res = AppServices.ObjectTypes!.InstanceDelete(id, ConfirmCheck.IsChecked == true);
        if (res.Result is JsonObject r)
        {
            StatusText.Text = "已删除实例 " + id + "（path=" + S(r["path"]) + "）；指向它的 ref 重验将报 NF-OBJ-028（不静默有效）。";
            InstanceIdBox.Text = "";
            RefreshInstances();
            ErrorText.Text = "";
        }
        else ErrorText.Text = Err(res);
    }

    private void OnSearchKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) OnSearch(sender, new RoutedEventArgs());
    }

    private void OnSearch(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var q = (SearchBox.Text ?? "").Trim();
        if (q.Length == 0) { ErrorText.Text = "搜索词不能为空（按实例的 type / fields 字段名 / 字段值子串匹配）"; return; }
        var typeId = (InstanceTypeBox.Text ?? "").Trim();
        var field = (SearchFieldBox.Text ?? "").Trim();
        var res = AppServices.ObjectTypes!.InstanceSearch(q, typeId.Length > 0 ? typeId : null, field.Length > 0 ? field : null, null);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        SearchResultList.Items.Clear();
        foreach (var h in r["hits"] as JsonArray ?? new JsonArray())
        {
            if (h is not JsonObject ho) continue;
            SearchResultList.Items.Add("[" + S(ho["type"]) + (Truth(ho["type_known"]) ? "" : " unknown-type") + "] " + S(ho["id"]) +
                " score=" + S(ho["score"]) + " fields=" + string.Join(",", (ho["matched_fields"] as JsonArray ?? new JsonArray()).Select(S)) +
                " path=" + S(ho["path"]) + " · " + S(ho["snippet"]));
        }
        StatusText.Text = "搜索 " + q + " → total=" + S(r["total"]) + " · count=" + S(r["count"]) +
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
