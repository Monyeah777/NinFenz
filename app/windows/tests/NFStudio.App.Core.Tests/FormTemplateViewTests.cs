using NFStudio.App.Core.Domain.FormTemplates;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：FormTemplatePage typed view / parser / 文案单测（不依赖 core/UI）。</summary>
internal static class FormTemplateViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            TemplateRegistries(check);
            SampleRegistries(check);
            TemplateDetails(check);
            SampleDetails(check);
            OperationViews(check);
            VerifyViews(check);
            ExportViews(check);
        }
        catch (Exception ex)
        {
            check(false, "FormTemplateViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string TemplateRegistryJson = """
        {
          "templates": [
            {"id":"tmpl_a","version":"1.0.0","title":"卡片模板","form_id":"cards","form_version":"1.0.0",
             "template_digest":"0123456789abcdef0123456789abcdef","source":{"kind":"builtin"},"ignored":1},
            {"id":"tmpl_b","version":2,"title":null,"form_id":"qa","form_version":"1.0.0",
             "template_digest":"short","source":{"kind":"domain-pack","pack_id":"brief_pack","path":"templates/b.json"}},
            42
          ],
          "conflicts":[{"kind":"builtin_conflict","id":"tmpl_c","message":"消息","fix":"修复动作"},"skip"],
          "invalid":[{"path":"templates/x.json","code":"bad_json","message":"坏数据","fix":"修 JSON"}],
          "forms_without_template":[{"form_id":"forms_a","form_version":"1.0.0"},{"form_id":"forms_b"}],
          "counts":{"conflicts":1,"invalid":"2"},
          "registry_digest":"reg_digest_1"
        }
        """;

    private const string SampleRegistryJson = """
        {
          "samples":[
            {"id":"sample_cards","title":"卡片样例","form_id":"cards","template_id":"tmpl_a","order_id":"po_1",
             "expected":{"export_formats":["md","docx"]},
             "sample_digest":"abcdef0123456789abcdef0123456789","source":{"kind":"builtin"}},
            {"id":"s2","title":"t2","form_id":"f","template_id":"t","order_id":"o2",
             "expected":{"export_formats":"md"},"sample_digest":"short","source":{"kind":"domain-pack"}},
            null
          ],
          "conflicts":[{"kind":"digest_conflict","id":"s_conf","message":"冲突","fix":"处理冲突"}],
          "invalid":[{"path":"samples/bad.json","code":"bad_json","message":"坏样例","fix":"修样例"}],
          "forms_without_sample":[{"form_id":"f1","form_version":"2"}],
          "templates_without_sample":[{"template_id":"t1","version":"3"}],
          "counts":{"conflicts":0,"invalid":0},
          "registry_digest":"sreg_digest_1"
        }
        """;

    private static void TemplateRegistries(Action<bool, string> check)
    {
        var t = FormTemplateParser.TemplateRegistry(Resp(TemplateRegistryJson));
        check(t is not null, "template registry parsed");
        if (t is null) return;
        check(t.TemplateCount == 3 && t.Templates.Count == 2, "template raw count vs object items");
        check(t.Conflicts.Count == 1 && t.Invalid.Count == 1 && t.FormsWithoutTemplate.Count == 2, "template registry side lists");
        check(t.ConflictsCount == "1" && t.InvalidCount == "2" && t.RegistryDigest == "reg_digest_1", "template registry header fields");
        Eq(check, FormTemplateText.TemplateLine(t.Templates[0]),
            "tmpl_a@1.0.0 · 卡片模板 · form=cards@1.0.0 · source=builtin · template_digest=0123456789abcdef…", "template line builtin");
        Eq(check, FormTemplateText.TemplateLine(t.Templates[1]),
            "tmpl_b@2 ·  · form=qa@1.0.0 · source=domain-pack:brief_pack · template_digest=short", "template line domain pack / S semantics");
        Eq(check, FormTemplateText.ConflictLine(t.Conflicts[0]),
            "CONFLICT [builtin_conflict] tmpl_c · 消息 → 修复：修复动作", "conflict line");
        Eq(check, FormTemplateText.InvalidLine(t.Invalid[0]),
            "INVALID templates/x.json · [bad_json] 坏数据 → 修复：修 JSON", "invalid line");
        Eq(check, FormTemplateText.MissingTemplateLine(t.FormsWithoutTemplate[0]),
            "缺模板：形态 forms_a@1.0.0（可放 <root>/domain_packs/installed/<pack>/templates/*.json）", "missing template line");
        Eq(check, FormTemplateText.MissingTemplateLine(t.FormsWithoutTemplate[1]),
            "缺模板：形态 forms_b@（可放 <root>/domain_packs/installed/<pack>/templates/*.json）", "missing template optional version");
        var empty = FormTemplateParser.TemplateRegistry(Resp("{}"));
        check(empty is not null && empty.Templates.Count == 0 && empty.TemplateCount == 0 && empty.RegistryDigest == "" && empty.ConflictsCount == "",
            "empty object registry tolerated");
        check(FormTemplateParser.TemplateRegistry(Resp("[1,2]")) is null, "non-object result rejected");
        check(FormTemplateParser.TemplateRegistry(CoreResponse.Parse("{\"ok\":true,\"exit\":0}")) is null, "missing result rejected");
    }

    private static void SampleRegistries(Action<bool, string> check)
    {
        var s = FormTemplateParser.SampleRegistry(Resp(SampleRegistryJson));
        check(s is not null, "sample registry parsed");
        if (s is null) return;
        check(s.SampleCount == 3 && s.Samples.Count == 2, "sample raw count vs object items");
        check(s.Conflicts.Count == 1 && s.Invalid.Count == 1 && s.FormsWithoutSample.Count == 1 && s.TemplatesWithoutSample.Count == 1,
            "sample registry side lists");
        check(s.ConflictsCount == "0" && s.InvalidCount == "0" && s.RegistryDigest == "sreg_digest_1", "sample registry header fields");
        Eq(check, FormTemplateText.SampleLine(s.Samples[0]),
            "sample_cards · 卡片样例 · form=cards · template=tmpl_a · order=po_1 · formats=[\"md\",\"docx\"] · sample_digest=abcdef0123456789… · source=builtin",
            "sample line formats array");
        Eq(check, FormTemplateText.SampleLine(s.Samples[1]),
            "s2 · t2 · form=f · template=t · order=o2 · formats=md · sample_digest=short · source=domain-pack", "sample line formats string");
        Eq(check, FormTemplateText.ConflictLine(s.Conflicts[0]),
            "CONFLICT [digest_conflict] s_conf · 冲突 → 修复：处理冲突", "sample conflict line");
        Eq(check, FormTemplateText.InvalidLine(s.Invalid[0]),
            "INVALID samples/bad.json · [bad_json] 坏样例 → 修复：修样例", "sample invalid line");
        Eq(check, FormTemplateText.MissingSampleForFormLine(s.FormsWithoutSample[0]),
            "缺样例：形态 f1@2", "missing sample line");
        Eq(check, FormTemplateText.MissingSampleForTemplateLine(s.TemplatesWithoutSample[0]),
            "缺样例：模板 t1@3", "missing sample template line");
        check(FormTemplateText.SelectExportFormat(s.Samples[0]) == "md", "first export format selected");
        check(FormTemplateText.SelectExportFormat(s.Samples[1]) == "md", "export format defaults when not array");
        check(FormTemplateText.SelectExportFormat(null) == "md", "export format defaults without sample");
        var t = FormTemplateParser.TemplateRegistry(Resp(TemplateRegistryJson));
        if (t is not null)
        {
            Eq(check, FormTemplateText.RegistryDigestLine(t, s),
                "templates registry_digest=reg_digest_1 · templates=3 · conflicts=1 · invalid=2 · samples registry_digest=sreg_digest_1 · samples=3 · conflicts=0 · invalid=0",
                "registry digest line");
            Eq(check, FormTemplateText.LoadedStatus(t.TemplateCount, s.SampleCount),
                "已加载：templates=3 · samples=3（只读；选模板可看 units/starter，勾选确认后可「以此形态开一单」；样例可打开/验证/导出）",
                "loaded status line");
        }
        check(FormTemplateParser.SampleRegistry(Resp("null")) is null, "null result rejected");
    }

    private const string TemplateShowJson = """
        {
          "found":true,
          "template":{
            "id":"tmpl_cards","version":"1.0.0","title":"卡片模板","form_id":"cards","form_version":"1.0.0",
            "form_digest":"fd1","template_digest":"td1",
            "source":{"kind":"domain-pack","pack_id":"brief_pack","path":"templates/t.json"},
            "starter":{"title":"开一单","target_formats":["md","docx"],"recipe_id":"r1","recipe_version":2},
            "units":[
              {"unit_id":"title","required":true,"prompt":"标题"},
              {"unit_id":"body","required":false,"prompt":"正文"},
              "skip-me"
            ]
          },
          "form_check":{"passed":true,"check_digest":"cd1"},
          "samples":[{"id":"sample_cards","sample_digest":"abcdef0123456789xyz"},"skip"],
          "registry_digest":"reg1"
        }
        """;

    private static void TemplateDetails(Action<bool, string> check)
    {
        var v = FormTemplateParser.TemplateShow(Resp(TemplateShowJson));
        check(v is not null, "template detail parsed");
        if (v is null) return;
        check(v.Units.Count == 2 && v.Units[0].Required == "true" && v.Units[1].Required == "false", "template unit required S semantics");
        check(v.Source.Kind == "domain-pack" && v.Source.PackId == "brief_pack" && v.Source.Path == "templates/t.json", "template detail source");
        check(v.Starter.TargetFormatsText == "[\"md\",\"docx\"]" && v.Starter.RecipeVersion == "2", "template starter S semantics");
        check(v.FormCheckPassed == "true" && v.FormCheckDigest == "cd1" && v.Samples.Count == 1, "template form_check / samples");
        Eq(check, FormTemplateText.TemplateDetail(v),
            "模板 tmpl_cards@1.0.0 · 卡片模板\n" +
            "所属形态=cards@1.0.0 · form_digest=fd1 · template_digest=td1\n" +
            "来源=domain-pack:brief_pack · path=templates/t.json\n" +
            "starter.title=开一单 · target_formats=[\"md\",\"docx\"] · recipe=r1@2\n" +
            "填写单元（按形态顺序）：\n" +
            "  - title（required=true）：标题\n" +
            "  - body（required=false）：正文\n" +
            "form_check: passed=true · check_digest=cd1\n" +
            "关联样例：sample_cards(abcdef0123456789…)",
            "template detail text");
        Eq(check, FormTemplateText.TemplateDetailDigest(v), "template_digest=td1 · registry_digest=reg1", "template detail digest");
        check(FormTemplateParser.TemplateShow(Resp("{\"template\":42}")) is null, "template detail without object rejected");
        var noSamples = FormTemplateParser.TemplateShow(Resp("{\"template\":{\"id\":\"t\"},\"samples\":\"bad\"}"));
        check(noSamples is not null && noSamples.Samples.Count == 0 && noSamples.Units.Count == 0, "template detail optional arrays default empty");
        if (noSamples is not null)
            check(FormTemplateText.TemplateDetail(noSamples).EndsWith("关联样例：（无：缺样例显式提示）", StringComparison.Ordinal), "template detail no samples text");
    }

    private const string SampleShowJson = """
        {
          "found":true,
          "sample":{
            "id":"sample_cards","title":"卡片样例","form_id":"cards","form_version":"1.0.0",
            "template_id":"tmpl_cards","template_digest":"td1","sample_digest":"sd1",
            "order":{
              "id":"po_1","state":"draft","title":"订单1",
              "delivery_form":{"id":"cards","version":"1.0.0"},
              "inputs":[1,2,3],
              "form_origin":{"kind":"form_template_start","template_id":"tmpl_cards","template_version":"1.0.0","template_digest":"td1"}
            },
            "document":{"title":"文档1","markdown":"# 标题\n正文"},
            "expected":{
              "form_check":true,"can_build":false,"export_formats":["md","docx"],
              "outputs":[{"format":"md","name":"result.md","bytes":1234,"sha256":"abc"},{"format":"docx","bytes":"notnum"},"skip"]
            }
          },
          "registry_digest":"sreg1"
        }
        """;

    private static void SampleDetails(Action<bool, string> check)
    {
        var v = FormTemplateParser.SampleShow(Resp(SampleShowJson));
        check(v is not null, "sample detail parsed");
        if (v is null) return;
        check(v.Order.InputCount == 3 && v.Order.DeliveryFormId == "cards" && v.Order.FormOriginTemplateVersion == "1.0.0", "sample order fields");
        check(v.Document.Markdown.Length == 7 && v.Document.Title == "文档1", "sample markdown length");
        check(v.Expected.FormCheck == "true" && v.Expected.CanBuild == "false" && v.Expected.ExportFormats == "[\"md\",\"docx\"]", "sample expected S semantics");
        check(v.Expected.Outputs.Count == 2 && v.Expected.Outputs[1].Bytes == "notnum" && v.Expected.Outputs[1].Name == "", "sample outputs object items / S semantics");
        Eq(check, FormTemplateText.SampleDetail(v),
            "样例 sample_cards · 卡片样例\n" +
            "form=cards@1.0.0 · template=tmpl_cards · template_digest=td1 · sample_digest=sd1\n" +
            "order=po_1 · state=draft · title=订单1 · delivery_form=cards · inputs=3\n" +
            "form_origin: kind=form_template_start · template=tmpl_cards@1.0.0 · template_digest=td1\n" +
            "document: 文档1 · markdown 字数=7\n" +
            "expected: form_check=true · can_build=false · export_formats=[\"md\",\"docx\"]\n" +
            "  output md name=result.md bytes=1234 sha256=abc\n" +
            "  output docx name= bytes=notnum sha256=\n",
            "sample detail text");
        Eq(check, FormTemplateText.SampleDetailDigest(v), "sample_digest=sd1 · registry_digest=sreg1", "sample detail digest");
        check(FormTemplateParser.SampleShow(Resp("{\"sample\":null}")) is null, "sample detail null object rejected");
        var empty = FormTemplateParser.SampleShow(Resp("{\"sample\":{}}"));
        check(empty is not null && empty.Id == "" && empty.Order.InputCount == 0 && empty.Document.Markdown == "", "sample detail empty object tolerated");
    }

    private static void OperationViews(Action<bool, string> check)
    {
        var started = FormTemplateParser.TemplateStart(Resp(
            "{\"order_id\":\"po_ft-1\",\"path\":\"/root/orders/po_ft-1.json\",\"form_id\":\"cards\",\"form_version\":\"1.0.0\",\"template_digest\":\"td1\",\"form_digest\":\"fd1\"}"));
        check(started is not null, "template start parsed");
        if (started is not null)
        {
            Eq(check, FormTemplateText.TemplateStartStatus(started),
                "已以此形态开一单：order_id=po_ft-1 · path=/root/orders/po_ft-1.json · delivery_form=cards@1.0.0 · 模板只读未改（可点「打开订单列表」查看/继续）",
                "template start status");
            Eq(check, FormTemplateText.TemplateStartDigest(started),
                "order_id=po_ft-1 · template_digest=td1 · form_digest=fd1 · path=/root/orders/po_ft-1.json", "template start digest");
        }
        var opened = FormTemplateParser.SampleOpen(Resp(
            "{\"already\":true,\"order_id\":\"po_1\",\"path\":\"/root/orders/po_1.json\",\"sample_digest\":\"sd1\"}"));
        check(opened is not null && opened.Already, "sample open already true");
        if (opened is not null)
        {
            Eq(check, FormTemplateText.SampleOpenStatus(opened),
                "样例订单已存在（already，幂等，未覆盖）：po_1 → /root/orders/po_1.json（可点「打开订单列表」或 nf order show）", "sample open already status");
            Eq(check, FormTemplateText.SampleOpenDigest(opened), "sample_digest=sd1 · order_id=po_1 · path=/root/orders/po_1.json", "sample open digest");
        }
        var fresh = FormTemplateParser.SampleOpen(Resp("{\"already\":\"true\",\"order_id\":\"po_2\",\"path\":\"/p\"}"));
        check(fresh is not null && !fresh.Already, "sample open string true is not bool true");
        if (fresh is not null)
            Eq(check, FormTemplateText.SampleOpenStatus(fresh), "已打开样例订单：po_2 → /p（可点「打开订单列表」或 nf order show）", "sample open fresh status");
        check(FormTemplateParser.TemplateStart(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "template start missing result rejected");
        check(FormTemplateParser.SampleOpen(Resp("[]")) is null, "sample open non-object rejected");
        var call = new FormTemplateCall<FormTemplateStartView>(new FormTemplateStartView { OrderId = "po_x" }, Resp("{}"));
        check(call.Value?.OrderId == "po_x" && call.Response.Result is not null, "call carries typed value and original response");
        check(new FormTemplateCall<FormTemplateStartView>(null, Resp("{}")).Value is null, "call carries null typed value");
    }

    private const string VerifyOkJson = """
        {
          "sample_id":"sample_cards","sample_digest":"sd1","verify_digest":"vd1","passed":true,
          "issues":[{"code":"c1","path":"$.build","message":"m1","fix":"f1"},7],
          "open":{"valid":true,"order_id":"po_1","title":"订单1","state":"draft","delivery_form":{"id":"cards"}},
          "form_check":{"passed":true,"check_digest":"cd1"},
          "can_build":{"verdict":"can_build","passed":true,"witness_present":true,"can_build_digest":"cbd1"},
          "export":{"passed":true,"formats":[
            {"format":"md","ok":true,"actual_sha256":"a1","actual_bytes":10,"manifest_sha256":"m1","expected_matches":true},
            "bad"
          ]}
        }
        """;

    private static void VerifyViews(Action<bool, string> check)
    {
        var v = FormTemplateParser.SampleVerify(Resp(VerifyOkJson));
        check(v is not null, "verify parsed");
        if (v is null) return;
        check(v.Passed && v.IssueCount == 2 && v.Issues.Count == 1, "verify passed / raw issue count / object issues");
        check(v.CanBuild.CanBuildDigest == "cbd1" && v.Export.Formats.Count == 1, "verify nested views");
        Eq(check, FormTemplateText.VerifyIssueLine(v.Issues[0]), "[c1] path=$.build · m1 → 修复：f1", "verify issue line");
        Eq(check, FormTemplateText.VerifyDetail(v),
            "样例验证 sample_cards：通过\n" +
            "open: valid=true · order=po_1 · title=订单1 · state=draft · form=cards\n" +
            "form_check: passed=true · check_digest=cd1\n" +
            "can_build: verdict=can_build · passed=true · witness=true · can_build_digest=cbd1\n" +
            "export: passed=true\n" +
            "  md ok=true · actual_sha256=a1 · bytes=10 · manifest_sha256=m1 · expected_matches=true\n",
            "verify detail text");
        Eq(check, FormTemplateText.VerifyStatus(v),
            "样例验证通过：可打开 + form-check + 真实 can-build + 真实导出与 expected 一致", "verify passed status");
        Eq(check, FormTemplateText.VerifyDigest(v), "verify_digest=vd1 · sample_digest=sd1 · can_build_digest=cbd1", "verify digest");
        var failed = FormTemplateParser.SampleVerify(Resp(
            "{\"passed\":\"true\",\"issues\":[{\"code\":\"c1\"}],\"sample_id\":\"s\",\"can_build\":{\"verdict\":\"error\",\"passed\":false}}"));
        check(failed is not null && !failed.Passed, "verify string true is not bool true");
        if (failed is not null)
        {
            Eq(check, FormTemplateText.VerifyStatus(failed), "样例验证不通过（issues=1；见列表与修复）", "verify failed status");
            Eq(check, FormTemplateText.VerifyDetail(failed),
                "样例验证 s：不通过\n" +
                "open: valid= · order= · title= · state= · form=\n" +
                "form_check: passed= · check_digest=\n" +
                "can_build: verdict=error · passed=false · witness= · can_build_digest=\n" +
                "export: passed=\n",
                "verify failed detail defaults");
            Eq(check, FormTemplateText.VerifyDigest(failed), "verify_digest= · sample_digest= · can_build_digest=", "verify failed digest defaults");
        }
        check(FormTemplateParser.SampleVerify(Resp("\"bad\"")) is null, "verify non-object rejected");
    }

    private static void ExportViews(Action<bool, string> check)
    {
        var v = FormTemplateParser.SampleExport(Resp("""
            {
              "sample_id":"sample_cards","out_dir":"/tmp/out","format":"md","expected_matches":true,
              "manifest_path":"/tmp/out/manifest.json","manifest_sha256":"msha",
              "export_digest":"ed1","sample_digest":"sd1",
              "files":[{"name":"result.md","sha256":"fs1","bytes":42,"path":"/tmp/out/result.md"},{"name":"x"},"bad"]
            }
            """));
        check(v is not null, "export parsed");
        if (v is null) return;
        check(v.Files.Count == 2 && v.ManifestSha256 == "msha" && v.SampleDigest == "sd1", "export fields / object file items");
        Eq(check, FormTemplateText.ExportDetail(v),
            "样例导出成功：sample_cards → /tmp/out · format=md · expected_matches=true\n" +
            "manifest: /tmp/out/manifest.json · manifest_sha256=msha\n" +
            "  result.md · sha256=fs1 · bytes=42 · path=/tmp/out/result.md\n" +
            "  x · sha256= · bytes= · path=\n",
            "export detail text");
        Eq(check, FormTemplateText.ExportStatus(v), "样例导出成功：文件+manifest 已落盘（expected_matches=true）", "export status");
        Eq(check, FormTemplateText.ExportDigest(v), "export_digest=ed1 · manifest_sha256=msha · sample_digest=sd1 · out_dir=/tmp/out", "export digest");
        check(FormTemplateParser.SampleExport(Resp("{\"files\":{},\"sample_id\":7}")) is not null, "export missing files tolerated");
        check(FormTemplateParser.SampleExport(Resp("[]")) is null, "export non-object rejected");
    }
}
