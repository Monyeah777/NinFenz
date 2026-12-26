using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.ObjectModeler;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ObjectModeler typed 解析 / 编辑器字段构造 / ViewModel / 请求编码单测（纯领域，不依赖 core/UI）。</summary>
internal static class ObjectModelerDomainTests
{
    private const string ShowJson = """
    {
      "schema": "nf-object-type-show/1",
      "found": true,
      "valid": true,
      "id": "bug",
      "version": "1.2.0",
      "active_version": "1.2.0",
      "origin": "local",
      "schema_digest": "sd",
      "compiled": {"type": "object", "required": ["title"], "properties": {"title": {"type": "string"}}},
      "type": {
        "schema": "nf-object-type/1", "id": "bug", "title": "缺陷", "version": "1.2.0",
        "type_digest": "td",
        "source": {"kind": "local", "id": "local", "path": "object-types/bug/1.2.0.json", "digest": "abc"},
        "fields": [
          {"name": "title", "label": "标题", "type": "string", "required": true, "min_length": 1, "max_length": 80},
          {"name": "severity", "label": "严重度", "type": "enum", "enum": ["low", "high"], "default": "low"}
        ]
      },
      "form": {
        "schema": "nf-object-form/1",
        "type": "bug",
        "fields": [
          {"name":"title","label":"标题","control":"text","required":true,"has_default":false,"description":"一句话","options":[],"constraints":{"min_length":1,"max_length":80},"ref":null},
          {"name":"severity","label":"严重度","control":"select","required":false,"has_default":true,"default":"high","description":"","options":[{"value":"low","label":"low"},{"value":"high","label":"high"}],"constraints":{},"ref":null},
          {"name":"score","label":"分数","control":"number","required":false,"has_default":true,"default":5.5,"description":"","options":[],"constraints":{"minimum":1,"maximum":9.5},"ref":null},
          {"name":"count","label":"数量","control":"integer","required":false,"has_default":true,"default":3,"description":"","options":[],"constraints":{"minimum":0,"maximum":100},"ref":null},
          {"name":"fixed","label":"已修","control":"checkbox","required":false,"has_default":true,"default":true,"description":"","options":[],"constraints":{},"ref":null},
          {"name":"owner","label":"负责人","control":"ref","required":false,"has_default":false,"description":"","options":[],"constraints":{},"ref":{"kind":"object","type":"member","scope":"local"}}
        ]
      },
      "versions": [{"version":"1.2.0","type_digest":"td","schema_digest":"sd","origin":"local","path":"object-types/bug/1.2.0.json","valid":true}],
      "issues": []
    }
    """;

    public static void Run(Action<bool, string> check)
    {
        CoreUxTextTestCatalog.InstallZh();
        try
        {
            TypeListParsing(check);
            FieldParsing(check);
            TypeShowAndFormParsing(check);
            TypeValidateParsing(check);
            EditorFieldConstruction(check);
            EditorFieldErrors(check);
            DraftEncoding(check);
            ViewModelState(check);
            ViewModelFieldOperations(check);
            FieldValuesAndErrors(check);
            RegisterSaveListParsing(check);
            InstanceShowAndRevalidateParsing(check);
            ExportDeleteSearchParsing(check);
            JsonTextParity(check);
        }
        catch (Exception ex)
        {
            check(false, "ObjectModelerDomainTests crashed: " + ex.Message);
        }
    }

    private static void TypeListParsing(Action<bool, string> check)
    {
        const string json = """
        {
          "types": [
            {"id":"bug","title":"缺陷","version":"1.2.0","type_digest":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","schema_digest":"fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210","field_count":3,"origin":"local","source_kind":"local","source_id":"local","path":"object-types/bug/1.2.0.json","versions_count":2},
            "skip-me"
          ],
          "invalid": [{"path":"object-types/bad/1.0.0.json","code":"NF-OBJ-001","message":"坏文件"}, 42]
        }
        """;
        using var doc = JsonDocument.Parse(json);
        var list = ObjectModelerParser.ParseTypeList(doc.RootElement);
        check(list.Types.Count == 1 && list.Invalid.Count == 1, "obj list skips non-object rows");
        check(list.Types[0].Line == "bug@1.2.0 [local] fields=3 type_digest=0123456789abcdef… schema_digest=fedcba9876543210… versions=2 path=object-types/bug/1.2.0.json", "obj type row line matches old page");
        check(list.Invalid[0].Line == "! object-types/bad/1.0.0.json NF-OBJ-001: 坏文件", "obj invalid line matches old page");
        check(list.Types[0].FieldCount == 3 && list.Types[0].VersionsCount == 2 && list.Types[0].Title == "缺陷", "obj type row typed fields");
    }

    private static void FieldParsing(Action<bool, string> check)
    {
        const string json = """
        {
          "id": "bug", "title": "缺陷", "version": "1.2.0", "type_digest": "td",
          "source": {"kind":"local","id":"local","path":"object-types/bug/1.2.0.json","digest":"abc"},
          "fields": [
            {"name":"title","label":"标题","type":"string","required":true,"min_length":1,"max_length":80,"pattern":"^.{1,80}$","description":"一句话","quantity":"3"},
            {"name":"severity","label":"严重度","type":"enum","enum":["low","high"],"default":"low"},
            {"name":"score","label":"分数","type":"number","minimum":0,"maximum":10.5},
            {"name":"count","label":"数量","type":"integer","default":3},
            {"name":"fixed","label":"已修","type":"boolean","default":false},
            {"name":"owner","label":"负责人","type":"ref","ref":{"kind":"object","type":"member","scope":"local"}},
            "skip-me"
          ]
        }
        """;
        using var doc = JsonDocument.Parse(json);
        var type = ObjectModelerParser.ParseTypeDefinition(doc.RootElement);
        check(type.Fields.Count == 6, "obj field count");
        check(type.Fields[0].Line == "title (标题) string [required min_length=1 max_length=80 pattern=^.{1,80}$]", "obj string field line");
        check(type.Fields[1].Line == """severity (严重度) enum [default="low" enum=[low,high]]""", "obj enum field line");
        check(type.Fields[2].Line == "score (分数) number [minimum=0 maximum=10.5]", "obj number field line");
        check(type.Fields[3].Line == "count (数量) integer [default=3]", "obj integer default field line");
        check(type.Fields[4].Line == "fixed (已修) boolean [default=false]", "obj bool default field line");
        check(type.Fields[5].Line == "owner (负责人) ref [ref=object:member/local]", "obj ref field line");
        check(type.Fields[0].MinLengthEditorText == "1" && type.Fields[0].MaxLengthEditorText == "80" && type.Fields[0].PatternEditorText == "^.{1,80}$", "obj string editor texts");
        check(type.Fields[1].Default.TryGetString(out var severityDefault) && severityDefault == "low" && type.Fields[1].DefaultEditorText.Contains("low"), "obj enum default string");
        check(type.Fields[4].HasDefault && type.Fields[4].Default.Kind == JsonValueKind.False, "obj false default preserved");
        check(type.Fields[5].Ref is { Kind: "object", Type: "member", Scope: "local" }, "obj ref typed");
        check(ObjectModelerJson.FieldToJson(type.Fields[0]) == type.Fields[0].RawJson, "obj loaded field raw JSON roundtrip preserves quantity");
        check(type.Source.Kind == "local" && type.Source.Digest == "abc" && type.TypeDigest == "td", "obj type source typed");
    }

    private static void TypeShowAndFormParsing(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse(ShowJson);
        var show = ObjectModelerParser.ParseTypeShow(doc.RootElement);
        check(show.Found && show.Valid && show.ActiveVersion == "1.2.0" && show.Origin == "local" && show.SchemaDigest == "sd", "obj type show header");
        check(show.Type is { Id: "bug", Title: "缺陷", Version: "1.2.0", TypeDigest: "td" }, "obj type show definition");
        check(show.Type is not null && show.Type.Source.Digest == "abc" && show.Type.Fields.Count == 2, "obj type show source/fields");
        check(show.Versions.Count == 1 && show.Versions[0].TypeDigest == "td" && show.Versions[0].Valid, "obj type show versions");
        check(show.CompiledJson.Length > 0 && show.CompiledJson.Contains('\n'), "obj compiled pretty JSON");
        using var compiled = JsonDocument.Parse(show.CompiledJson);
        check(compiled.RootElement.GetProperty("type").GetString() == "object", "obj compiled JSON parses to object schema");

        check(show.Form is { TypeId: "bug" } && show.Form.Fields.Count == 6, "obj form parsed");
        if (show.Form is null) return;
        var fields = show.Form.Fields;
        check(fields[0].Control == "text" && fields[0].Required && fields[0].DefaultText == "" && fields[0].MaxLength == 80 && fields[0].Minimum is null && fields[0].Description == "一句话", "obj text form field");
        check(fields[1].Control == "select" && fields[1].DefaultText == "high" && fields[1].Options.Count == 2 && fields[1].Options[0] == "low" && fields[1].Options[1] == "high", "obj select form field");
        check(fields[2].Control == "number" && fields[2].DefaultText == "5.5" && fields[2].Minimum == 1 && fields[2].Maximum == 9.5, "obj number form field");
        check(fields[3].Control == "integer" && fields[3].DefaultText == "3" && fields[3].Minimum == 0 && fields[3].Maximum == 100, "obj integer form field");
        check(fields[4].Control == "checkbox" && fields[4].DefaultText == "true", "obj checkbox form field");
        check(fields[5].Ref is { Kind: "object", Type: "member", Scope: "local" } && fields[5].DefaultText == "", "obj ref form field");
    }

    private static void TypeValidateParsing(Action<bool, string> check)
    {
        const string validJson = """
        {"valid":true,"type_digest":"td","schema_digest":"sd","issues":[],"compiled":{"type":"object"},"type":{"id":"bug","title":"T","version":"1.0.0","type_digest":"td","fields":[]}}
        """;
        using (var doc = JsonDocument.Parse(validJson))
        {
            var view = ObjectModelerParser.ParseTypeValidate(doc.RootElement);
            check(view.Valid && view.TypeDigest == "td" && view.SchemaDigest == "sd" && view.Issues.Count == 0, "obj validate valid header");
            check(view.Type is { Id: "bug" } && view.Type.Fields.Count == 0, "obj validate valid type");
            using var compiled = JsonDocument.Parse(view.CompiledJson);
            check(compiled.RootElement.GetProperty("type").GetString() == "object", "obj validate compiled JSON");
        }
        const string invalidJson = """
        {"valid":false,"type_digest":"td","schema_digest":"sd","issues":[{"code":"NF-OBJ-001","path":"$.title","message":"缺少 title","fix":"补 title"},{"code":"NF-OBJ-002","path":"$.id","message":"坏 id","fix":"改 id"}],"compiled":null,"type":null}
        """;
        using (var doc = JsonDocument.Parse(invalidJson))
        {
            var view = ObjectModelerParser.ParseTypeValidate(doc.RootElement);
            check(!view.Valid && view.Type is null && view.CompiledJson == "" && view.Issues.Count == 2, "obj validate invalid shape");
            check(view.Issues[0].Line == "NF-OBJ-001 $.title: 缺少 title → 补 title", "obj issue line");
            check(view.Issues[0].ErrorLine == "NF-OBJ-001 $.title: 缺少 title · 修复：补 title", "obj issue error line");
            check(view.Issues[1].Brief == "NF-OBJ-002 $.id 坏 id", "obj issue brief");
        }
    }

    private static void EditorFieldConstruction(Action<bool, string> check)
    {
        var result = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput
        {
            Name = " title ", Label = " 标题 ", Type = "string", Required = true, DefaultText = " \"x\" ",
            MinLengthText = "1", MaxLengthText = "80", PatternText = " ^a+$ ", DescriptionText = " desc ",
        });
        if (result.Field is null) { check(false, "obj editor string ok: " + result.Error); return; }
        var f = result.Field;
        check(f.Name == "title" && f.Label == "标题" && f.Type == "string" && f.Required, "obj editor string names trimmed");
        check(f.HasDefault && f.Default.TryGetString(out var def) && def == "x", "obj editor default JSON literal parsed");
        check(f.MinLength.Kind == JsonValueKind.Number && f.MinLength.DisplayText == "1" && f.MaxLength.DisplayText == "80", "obj editor length numbers");
        check(f.Pattern.DisplayText == "^a+$" && f.Description == "desc" && !f.HasEnum && f.RawJson == "", "obj editor pattern/description");
        check(ObjectModelerJson.FieldToJson(f).Length > 0, "obj editor field encodes JSON");

        var fallback = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "note", Label = "说明", Type = "string", DefaultText = "accepted" });
        check(fallback.Field is not null && fallback.Field.Default.TryGetString(out var raw) && raw == "accepted", "obj editor default fallback string");

        var nullDefault = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "n", Label = "N", Type = "string", DefaultText = "null" });
        check(nullDefault.Field is { HasDefault: true } && nullDefault.Field.Default.Kind == JsonValueKind.Null, "obj editor null default literal");
        check(nullDefault.Field is not null && nullDefault.Field.DefaultEditorText == "" && nullDefault.Field.Line.Contains("default=null"), "obj editor null default texts");

        var falseDefault = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "flag", Label = "F", Type = "boolean", DefaultText = "false" });
        check(falseDefault.Field is { HasDefault: true } && falseDefault.Field.Default.Kind == JsonValueKind.False && falseDefault.Field.DefaultEditorText == "false", "obj editor false default preserved");

        var enumResult = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "level", Label = "级", Type = "enum", EnumText = "高，中, 低,," });
        check(enumResult.Field is { HasEnum: true } && enumResult.Field.EnumOptions.SequenceEqual(new[] { "高", "中", "低" }), "obj editor enum chinese comma split");

        var refResult = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "owner", Label = "负责人", Type = "ref", RefKind = "object", RefType = " member ", RefScope = "local" });
        check(refResult.Field is not null && refResult.Field.Ref is { Kind: "object", Type: "member", Scope: "local" }, "obj editor ref typed");

        var refNoType = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "anyref", Label = "引用", Type = "ref", RefKind = "any", RefType = "  ", RefScope = "store" });
        check(refNoType.Field is not null && refNoType.Field.Ref is { Kind: "any", Type: null, Scope: "store" }, "obj editor ref without type");

        var number = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "score", Label = "分数", Type = "number", MinimumText = " 1.5 ", MaximumText = "10" });
        check(number.Field is not null && number.Field.Minimum.DisplayText == "1.5" && number.Field.Maximum.DisplayText == "10", "obj editor numeric constraints");
        var integer = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "count", Label = "数量", Type = "integer", MinimumText = "0" });
        check(integer.Field is not null && integer.Field.Minimum.DisplayText == "0" && integer.Field.Required == false, "obj editor integer constraints");
    }

    private static void EditorFieldErrors(Action<bool, string> check)
    {
        var missing = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = " ", Label = "L", Type = "string" });
        check(!missing.Ok && missing.Error == "字段 name 与 label 不能为空（type=string）", "obj editor empty name error");
        var minError = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "a", Label = "A", Type = "string", MinLengthText = "abc" });
        check(!minError.Ok && minError.Error == "min_length 必须是非负整数", "obj editor min_length error");
        var maxError = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "a", Label = "A", Type = "string", MaxLengthText = "x" });
        check(!maxError.Ok && maxError.Error == "max_length 必须是非负整数", "obj editor max_length error");
        var minNum = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "a", Label = "A", Type = "number", MinimumText = "abc" });
        check(!minNum.Ok && minNum.Error == "minimum 必须是数字", "obj editor minimum error");
        var maxNum = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "a", Label = "A", Type = "number", MaximumText = "x" });
        check(!maxNum.Ok && maxNum.Error == "maximum 必须是数字", "obj editor maximum error");
    }

    private static void DraftEncoding(Action<bool, string> check)
    {
        ObjectFieldDefinition raw;
        using (var rawDoc = JsonDocument.Parse("""{"name":"qty","label":"数量","type":"integer","quantity":"2"}"""))
            raw = ObjectModelerParser.ParseField(rawDoc.RootElement);
        var vm = new ObjectModelerViewModel();
        check(vm.TryAddField(raw, out _), "obj draft add raw field");
        var editor = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput
        {
            Name = "title", Label = "标题", Type = "string", Required = true, DefaultText = "\"x\"",
            MinLengthText = "1", MaxLengthText = "80", PatternText = "^a+$", DescriptionText = "说明",
        });
        if (editor.Field is null) { check(false, "obj draft editor field"); return; }
        check(vm.TryAddField(editor.Field, out _), "obj draft add editor field");
        var draft = vm.BuildDraft(" bug ", " 缺陷 ", " 1.2.0 ", " 描述 ");
        check(draft.Id == "bug" && draft.Title == "缺陷" && draft.Version == "1.2.0" && draft.Description == "描述" && draft.Fields.Count == 2, "obj draft meta trimmed");
        using var doc = JsonDocument.Parse(draft.ToJson());
        var root = doc.RootElement;
        check(root.GetProperty("schema").GetString() == "nf-object-type/1" && root.GetProperty("id").GetString() == "bug", "obj draft schema/id");
        check(root.GetProperty("title").GetString() == "缺陷" && root.GetProperty("version").GetString() == "1.2.0" && root.GetProperty("description").GetString() == "描述", "obj draft meta JSON");
        var fields = root.GetProperty("fields");
        check(fields.GetArrayLength() == 2, "obj draft fields count");
        check(fields[0].GetProperty("quantity").GetString() == "2", "obj draft preserved loaded raw field quantity");
        check(fields[1].GetProperty("name").GetString() == "title" && fields[1].GetProperty("min_length").GetInt64() == 1, "obj draft editor field JSON");
        check(fields[1].GetProperty("pattern").GetString() == "^a+$" && fields[1].GetProperty("default").GetString() == "x", "obj draft editor pattern/default JSON");
        using var noDesc = JsonDocument.Parse(vm.BuildDraft("bug", "缺陷", "1.2.0", "   ").ToJson());
        check(!noDesc.RootElement.TryGetProperty("description", out _), "obj draft empty description omitted");

        var refField = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "owner", Label = "负责人", Type = "ref", RefKind = "object", RefType = "member", RefScope = "local" });
        if (refField.Field is null) { check(false, "obj draft ref field"); return; }
        using var refDoc = JsonDocument.Parse(ObjectModelerJson.FieldToJson(refField.Field));
        check(refDoc.RootElement.GetProperty("ref").GetProperty("kind").GetString() == "object" && refDoc.RootElement.GetProperty("ref").GetProperty("type").GetString() == "member", "obj field JSON ref");
        var refNoType = ObjectModelerViewModel.FieldFromEditors(new ObjectFieldEditorInput { Name = "anyref", Label = "引用", Type = "ref", RefKind = "any", RefType = "", RefScope = "local" });
        if (refNoType.Field is null) { check(false, "obj draft ref-no-type field"); return; }
        using var refNoTypeDoc = JsonDocument.Parse(ObjectModelerJson.FieldToJson(refNoType.Field));
        check(!refNoTypeDoc.RootElement.GetProperty("ref").TryGetProperty("type", out _), "obj field JSON omits empty ref type");
        using var noDescField = JsonDocument.Parse(ObjectModelerJson.FieldToJson(new ObjectFieldDefinition { Name = "a", Label = "A", Type = "string" }));
        check(!noDescField.RootElement.TryGetProperty("description", out _) && !noDescField.RootElement.TryGetProperty("required", out _), "obj field JSON omits empty optional keys");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse(ShowJson);
        var show = ObjectModelerParser.ParseTypeShow(doc.RootElement);
        var vm = new ObjectModelerViewModel();
        vm.ApplyTypeShow(show);
        check(vm.Fields.Count == 2 && vm.SelectedField == -1 && vm.LoadedType is { Id: "bug" }, "obj vm apply type show");
        check(vm.ActiveVersion == "1.2.0" && vm.FormTypeId == "bug" && vm.Form is { Fields.Count: 6 }, "obj vm show form/version");
        check(vm.SelectField(1) is { Name: "severity" } && vm.SelectedField == 1 && vm.SelectedFieldDefinition?.Name == "severity", "obj vm select field");
        check(vm.SelectField(9) is null && vm.SelectedField == 1, "obj vm invalid select ignored");
        vm.ApplyTypeShow(show);
        check(vm.SelectedField == -1 && vm.Fields.Count == 2, "obj vm reload resets selection");
        vm.ResetForNewType();
        check(vm.Fields.Count == 0 && vm.SelectedField == -1 && vm.LoadedType is null && vm.Form is not null, "obj vm new type reset keeps form like old page");

        var validOnly = new ObjectModelerViewModel();
        validOnly.ApplyValidatedType(new ObjectTypeValidateView { Valid = false, Type = new ObjectTypeDefinition { Id = "x" } });
        check(validOnly.LoadedType is null, "obj vm invalid validate keeps loaded type");
        validOnly.ApplyValidatedType(new ObjectTypeValidateView { Valid = true, Type = new ObjectTypeDefinition { Id = "y" } });
        check(validOnly.LoadedType is { Id: "y" }, "obj vm valid validate sets loaded type");
        validOnly.ApplyNewInstanceShow(show);
        check(validOnly.ActiveVersion == "1.2.0" && validOnly.LoadedType is { Id: "bug" }, "obj vm new instance show");
        validOnly.SetForm(new ObjectFormView { TypeId = "bug2" });
        check(validOnly.FormTypeId == "bug2", "obj vm set form type id");
        validOnly.SetActiveVersion("3.0.0");
        check(validOnly.ActiveVersion == "3.0.0", "obj vm set active version");
    }

    private static void ViewModelFieldOperations(Action<bool, string> check)
    {
        var vm = new ObjectModelerViewModel();
        ObjectFieldDefinition F(string name) => new() { Name = name, Label = name.ToUpperInvariant(), Type = "string" };
        check(vm.TryAddField(F("a"), out _), "obj vm add a");
        check(vm.SelectedField == 0 && vm.Fields.Count == 1, "obj vm add selects last");
        check(!vm.TryAddField(F("a"), out var dupAdd) && dupAdd == "字段名重复：a（字段名必须唯一）" && vm.Fields.Count == 1, "obj vm add duplicate error");
        check(vm.TryAddField(F("b"), out _) && vm.SelectedField == 1, "obj vm add b");
        check(!vm.TryUpdateSelectedField(F("a"), out var dupUpdate) && dupUpdate == "字段名重复：a" && vm.Fields[1].Name == "b", "obj vm update duplicate error");
        check(vm.TryMoveSelectedField(-1) && vm.SelectedField == 0 && vm.Fields[0].Name == "b" && vm.Fields[1].Name == "a", "obj vm move up swaps+selects");
        check(!vm.TryMoveSelectedField(-1) && vm.Fields[0].Name == "b", "obj vm move out of range no-op");
        check(vm.TryUpdateSelectedField(F("c"), out _) && vm.Fields[0].Name == "c", "obj vm update selected");
        check(vm.TryRemoveSelectedField(out var removed, out _) && removed == "c" && vm.Fields.Count == 1 && vm.SelectedField == 0, "obj vm remove selected");
        check(vm.TryRemoveSelectedField(out var removedLast, out _) && removedLast == "a" && vm.Fields.Count == 0 && vm.SelectedField == -1, "obj vm remove last clears selection");
        check(!vm.TryRemoveSelectedField(out _, out var removeError) && removeError == "先在字段列表选中一行再删除", "obj vm remove without selection error");
        check(!vm.TryUpdateSelectedField(F("x"), out var updateError) && updateError == "先在字段列表选中一行再更新", "obj vm update without selection error");
    }

    private static void FieldValuesAndErrors(Action<bool, string> check)
    {
        var text = ObjectValue.FromString("文本");
        check(text.DisplayText == "文本" && text.TryGetString(out var textValue) && textValue == "文本", "obj value string display");
        check(ObjectValue.FromBool(true).DisplayText == "true" && ObjectValue.FromBool(true).IsTrue && ObjectValue.FromBool(false).DisplayText == "false", "obj value bool display");
        check(ObjectValue.FromInt64(7).DisplayText == "7" && ObjectValue.FromDouble(1.5).DisplayText == "1.5", "obj value number display");
        check(ObjectValue.Missing.DisplayText == "" && ObjectValue.Missing.IsNull && ObjectValue.Missing.JsonText == "", "obj value missing");
        var literalNull = ObjectValue.FromJsonLiteral("null");
        check(literalNull.IsNull && literalNull.JsonText == "" && literalNull.Kind == JsonValueKind.Null, "obj value null literal");
        check(ObjectValue.FromJsonLiteral("accepted").TryGetString(out var fallback) && fallback == "accepted", "obj value fallback literal");
        check(ObjectValue.FromJsonLiteral("[1,2]").Kind == JsonValueKind.Array && ObjectValue.FromJsonLiteral("[1,2]").DisplayText.Contains("[1"), "obj value composite display");

        var values = new ObjectFieldValues();
        values.SetString("name", "文本");
        values.SetBool("ok", true);
        values.SetInt64("count", 3);
        values.SetDouble("ratio", 1.5);
        values.Set("nothing", literalNull);
        check(values.Count == 5 && values.Names.SequenceEqual(new[] { "name", "ok", "count", "ratio", "nothing" }), "obj field values ordered");
        check(values.TryGetValue("name", out var nameValue) && nameValue.TryGetString(out var nameText) && nameText == "文本", "obj field values lookup");
        check(values.TryGetValue("ok", out var okValue) && okValue.IsTrue && values.TryGetValue("count", out var countValue) && countValue.DisplayText == "3", "obj field values scalars");
        using var doc = JsonDocument.Parse(values.ToJson());
        var root = doc.RootElement;
        check(root.GetProperty("name").GetString() == "文本" && root.GetProperty("ok").GetBoolean(), "obj field values JSON string/bool");
        check(root.GetProperty("count").GetInt64() == 3 && root.GetProperty("ratio").GetDouble() == 1.5, "obj field values JSON numbers");
        check(root.GetProperty("nothing").ValueKind == JsonValueKind.Null, "obj field values JSON null");
        values.SetString("name", "新");
        check(values.Count == 5 && values.Names[0] == "name", "obj field values overwrite keeps order");
        check(values.TryGetValue("name", out var replaced) && replaced.DisplayText == "新", "obj field values overwrite value");

        check(ObjectModelerErrors.Format(new CoreResponse(false, 1, null, new CoreError("NF-OBJ-001", "坏", "修", 1, "$.id"))) == "[NF-OBJ-001] 坏 · 修复：修 · path=$.id", "obj error format with path");
        check(ObjectModelerErrors.Format(new CoreResponse(false, 1, null, new CoreError("NF-OBJ-036", "需要确认", "勾选确认", 1))) == "[NF-OBJ-036] 需要确认 · 修复：勾选确认", "obj error format without path");
        check(ObjectModelerErrors.Format(new CoreResponse(false, 9, null, null)) == "[NF-E] 核心调用失败 · 修复：检查输入", "obj error format null error");
    }

    private static void RegisterSaveListParsing(Action<bool, string> check)
    {
        using (var doc = JsonDocument.Parse("""{"id":"bug","version":"1.0.0","already":true,"type_digest":"td","schema_digest":"sd","path":"object-types/bug/1.0.0.json"}"""))
        {
            var register = ObjectModelerParser.ParseTypeRegister(doc.RootElement);
            check(register.Id == "bug" && register.Version == "1.0.0" && register.Already && register.TypeDigest == "td" && register.SchemaDigest == "sd" && register.Path == "object-types/bug/1.0.0.json", "obj register parsed");
        }
        using (var doc = JsonDocument.Parse("""{"valid":false,"type_id":"bug","type_version":"1.0.0","schema_digest":"sd","instance_digest":null,"defaulted":["a",1,null],"issues":[{"code":"NF-OBJ-026","path":"$.x","message":"坏","fix":"改"}]}"""))
        {
            var validate = ObjectModelerParser.ParseInstanceValidate(doc.RootElement);
            check(!validate.Valid && validate.TypeId == "bug" && validate.TypeVersion == "1.0.0" && validate.SchemaDigest == "sd" && validate.InstanceDigest == "", "obj instance validate parsed");
            check(validate.Defaulted.SequenceEqual(new[] { "a", "1", "" }), "obj instance validate defaulted strings");
            check(validate.Issues.Count == 1 && validate.Issues[0].Line == "NF-OBJ-026 $.x: 坏 → 改", "obj instance validate issue");
        }
        using (var doc = JsonDocument.Parse("""{"id":"obj_abc","type":"bug","version":"1.0.0","already":false,"instance_digest":"idig","defaulted":["owner"],"path":"object-instances/obj_abc.json"}"""))
        {
            var save = ObjectModelerParser.ParseInstanceSave(doc.RootElement);
            check(save.Id == "obj_abc" && save.Type == "bug" && save.Version == "1.0.0" && !save.Already && save.InstanceDigest == "idig" && save.Defaulted.SequenceEqual(new[] { "owner" }) && save.Path == "object-instances/obj_abc.json", "obj instance save parsed");
        }
        using (var doc = JsonDocument.Parse("""{"instances":[{"id":"obj_abc","type":"bug","type_version":"1.0.0","state":"stale","instance_digest":"0123456789abcdefXYZ","path":"object-instances/obj_abc.json"}],"invalid":[{"x":1}]}"""))
        {
            var list = ObjectModelerParser.ParseInstanceList(doc.RootElement);
            check(list.Instances.Count == 1 && list.Instances[0].State == "stale", "obj instance list parsed");
            check(list.Instances[0].Line == "obj_abc type=bug@1.0.0 state=stale instance_digest=0123456789abcdef… path=object-instances/obj_abc.json", "obj instance row line");
        }
    }

    private static void InstanceShowAndRevalidateParsing(Action<bool, string> check)
    {
        const string showJson = """
        {"found":true,"valid":true,"stale":true,"active_version":"2.0.0","instance":{"id":"obj_abc","type":"bug","type_version":"1.0.0","instance_digest":"idig","fields":{"title":"崩溃","count":2,"fixed":true,"nested":{"a":1}}},"issues":[],"defaulted":["title"]}
        """;
        using (var doc = JsonDocument.Parse(showJson))
        {
            var show = ObjectModelerParser.ParseInstanceShow(doc.RootElement);
            check(show.Found && show.Valid && show.Stale && show.ActiveVersion == "2.0.0" && show.Instance is { Id: "obj_abc", Type: "bug", TypeVersion: "1.0.0", InstanceDigest: "idig" }, "obj instance show header");
            check(show.Defaulted.SequenceEqual(new[] { "title" }) && show.Issues.Count == 0, "obj instance show defaulted/issues");
            if (show.Instance is null) { check(false, "obj instance show record missing"); return; }
            check(show.Instance.Fields.Count == 4 && show.Instance.Fields.TryGetValue("title", out var title) && title.DisplayText == "崩溃", "obj instance show field string");
            check(show.Instance.Fields.TryGetValue("count", out var count) && count.DisplayText == "2" && show.Instance.Fields.TryGetValue("fixed", out var fixedValue) && fixedValue.IsTrue, "obj instance show field scalars");
            check(show.Instance.Fields.TryGetValue("nested", out var nested) && nested.Kind == JsonValueKind.Object && nested.DisplayText.Contains("\"a\""), "obj instance show nested object value");
        }
        using (var doc = JsonDocument.Parse("""{"found":false,"valid":false,"stale":false,"active_version":null,"instance":null,"issues":[{"code":"NF-OBJ-033","path":"$","message":"不存在","fix":"检查 id"}],"defaulted":[]}"""))
        {
            var notFound = ObjectModelerParser.ParseInstanceShow(doc.RootElement);
            check(!notFound.Found && notFound.Instance is null && notFound.Issues.Count == 1 && notFound.ActiveVersion == "", "obj instance show not found");
        }
        const string revalidateJson = """
        {"count":2,"valid":1,"stale":1,"invalid":0,"missing_type":0,"results":[{"id":"obj_abc","type":"bug","type_version":"1.0.0","state":"stale","latest_valid":false,"latest_issues":[{"code":"NF-OBJ-026","path":"$.x","message":"坏","fix":"改"}]}],"invalid_files":[{"path":"object-instances/bad.json","code":"NF-OBJ-040","message":"损坏"}]}
        """;
        using (var doc = JsonDocument.Parse(revalidateJson))
        {
            var revalidate = ObjectModelerParser.ParseRevalidate(doc.RootElement);
            check(revalidate.Count == 2 && revalidate.Valid == 1 && revalidate.Stale == 1 && revalidate.Invalid == 0 && revalidate.MissingType == 0, "obj revalidate counts");
            check(revalidate.Results.Count == 1 && revalidate.Results[0].State == "stale" && !revalidate.Results[0].LatestValid, "obj revalidate row");
            check(revalidate.Results[0].LatestIssues.Count == 1 && revalidate.Results[0].LatestIssues[0].Brief == "NF-OBJ-026 $.x 坏", "obj revalidate latest issue");
            check(revalidate.InvalidFiles.Count == 1 && revalidate.InvalidFiles[0].Line == "! object-instances/bad.json NF-OBJ-040: 损坏", "obj revalidate invalid file line");
        }
    }

    private static void JsonTextParity(Action<bool, string> check)
    {
        var node = JsonNode.Parse("""{"b":"中","a":[1,2.5],"n":null}""");
        if (node is null) { check(false, "obj json parity fixture"); return; }
        var options = new JsonSerializerOptions { WriteIndented = true };
        var compact = node.ToJsonString();
        using var doc = JsonDocument.Parse(compact);
        check(compact == JsonSerializer.Serialize(doc.RootElement), "obj compact JSON parity with JsonNode.ToJsonString");
        check(node.ToJsonString(options) == JsonSerializer.Serialize(doc.RootElement, options), "obj indented JSON parity with JsonNode.ToJsonString");
        check(ObjectValue.From(doc.RootElement).JsonText == compact, "obj ObjectValue.JsonText parity");
    }

    private static void ExportDeleteSearchParsing(Action<bool, string> check)
    {
        using (var doc = JsonDocument.Parse("""{"id":"obj_abc","out":"exports/x.json","schema_valid":true,"type_digest":"td","schema_digest":"sd","instance_digest":"idig"}"""))
        {
            var export = ObjectModelerParser.ParseExport(doc.RootElement);
            check(export.Id == "obj_abc" && export.Out == "exports/x.json" && export.SchemaValid && export.TypeDigest == "td" && export.SchemaDigest == "sd" && export.InstanceDigest == "idig", "obj export parsed");
        }
        using (var doc = JsonDocument.Parse("""{"valid":false,"type_id":"bug","type_version":"1.0.0","schema_digest":null,"instance_digest":null,"issues":[{"code":"NF-OBJ-032","path":"$.instance_digest","message":"不一致","fix":"不要改"}]}"""))
        {
            var verify = ObjectModelerParser.ParseExportVerify(doc.RootElement);
            check(!verify.Valid && verify.TypeId == "bug" && verify.TypeVersion == "1.0.0" && verify.SchemaDigest == "" && verify.InstanceDigest == "", "obj export verify parsed");
            check(verify.Issues.Count == 1 && verify.Issues[0].Brief == "NF-OBJ-032 $.instance_digest 不一致", "obj export verify issue");
        }
        using (var doc = JsonDocument.Parse("""{"id":"obj_abc","path":"object-instances/obj_abc.json"}"""))
        {
            var delete = ObjectModelerParser.ParseDelete(doc.RootElement);
            check(delete.Id == "obj_abc" && delete.Path == "object-instances/obj_abc.json", "obj delete parsed");
        }
        const string searchJson = """
        {"total":3,"count":2,"hits":[{"type":"bug","type_known":true,"id":"obj_abc","score":3,"matched_fields":["title"],"path":"object-instances/obj_abc.json","snippet":"崩溃"},{"type":"legacy","type_known":false,"id":"obj_old","score":1,"matched_fields":[],"path":"object-instances/obj_old.json","snippet":""}]}
        """;
        using (var doc = JsonDocument.Parse(searchJson))
        {
            var search = ObjectModelerParser.ParseSearch(doc.RootElement);
            check(search.Total == 3 && search.Count == 2 && search.Hits.Count == 2, "obj search header");
            check(search.Hits[0].Line == "[bug] obj_abc score=3 fields=title path=object-instances/obj_abc.json · 崩溃", "obj search hit line");
            check(search.Hits[1].Line == "[legacy unknown-type] obj_old score=1 fields= path=object-instances/obj_old.json · ", "obj search hit line unknown type");
        }
    }
}
