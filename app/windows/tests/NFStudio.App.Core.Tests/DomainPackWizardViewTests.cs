using System.Text.Json;
using NFStudio.App.Core.Domain.DomainPackWizard;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：DomainPackWizardPage typed view / parser / 文本语义单测（不依赖 core/UI）。</summary>
internal static class DomainPackWizardViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            ListParsing(check);
            DraftParsing(check);
            DraftEdgeShapes(check);
            CheckParsing(check);
            TemplatesAndRepo(check);
        }
        catch (Exception ex)
        {
            check(false, "DomainPackWizardViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void TextSemantics(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse("{\"s\":\"hi\",\"n\":12.5,\"b\":true,\"z\":null,\"o\":{\"a\":1},\"a\":[1,2],\"e\":\"\"}");
        var r = doc.RootElement;
        check(DomainPackText.Read(r, "s") == "hi", "wizard text string raw");
        check(DomainPackText.Read(r, "n") == "12.5", "wizard text number compact");
        check(DomainPackText.Read(r, "b") == "true", "wizard text bool lowercase");
        check(DomainPackText.Read(r, "z") == "" && DomainPackText.Read(r, "missing") == "", "wizard text null/missing empty");
        check(DomainPackText.Read(r, "e") == "", "wizard text empty string");
        check(DomainPackText.Read(r, "o") == "{\"a\":1}", "wizard text object compact json");
        check(DomainPackText.Read(r, "a") == "[1,2]", "wizard text array compact json");
        check(DomainPackText.NodeText(null) == "", "wizard NodeText null empty");

        using var shapes = JsonDocument.Parse("{\"a\":[{\"id\":\"x\"},7,{},\"y\",[1],null],\"o\":{},\"s\":\"x\"}");
        var e = shapes.RootElement;
        check(DomainPackText.ArrayCount(e, "a") == 6, "wizard array count raw includes junk");
        check(DomainPackText.ArrayCount(e, "o") == 0 && DomainPackText.ArrayCount(e, "missing") == 0, "wizard array count non-array/missing is 0");
        var items = DomainPackText.ObjectItems(e, "a");
        check(items.Count == 2 && items[0].GetProperty("id").GetString() == "x" && items[1].ValueKind == JsonValueKind.Object, "wizard object items skip junk");
        check(DomainPackText.Object(e, "o") is not null && DomainPackText.Object(e, "s") is null, "wizard Object only object");
        check(DomainPackText.Read((JsonElement?)null, "x") == "", "wizard read null parent empty");

        using var bools = JsonDocument.Parse("{\"t\":true,\"f\":false,\"st\":\"true\",\"su\":\"TRUE\",\"sf\":\"false\",\"n\":1,\"z\":null}");
        var b = bools.RootElement;
        check(DomainPackText.Truth(b, "t") && !DomainPackText.Truth(b, "f"), "wizard truth bool");
        check(DomainPackText.Truth(b, "st") && DomainPackText.Truth(b, "su") && !DomainPackText.Truth(b, "sf"), "wizard truth string case-insensitive");
        check(!DomainPackText.Truth(b, "n") && !DomainPackText.Truth(b, "z") && !DomainPackText.Truth(b, "missing"), "wizard truth number/null missing false");

        check(DomainPackText.Root(Resp("[]")) is null && DomainPackText.Root(Resp("null")) is null, "wizard root object only");
        check(DomainPackText.Root(new CoreResponse(false, 1, null, null)) is null, "wizard root null result");
        check(DomainPackText.Root(Resp("{\"k\":1}")) is not null, "wizard root object ok");
    }

    private static void ListParsing(Action<bool, string> check)
    {
        var list = DomainPackViewParser.List(Resp("""
        {"schema":"nf-domain-pack-list/1","root":"/root","count":2,"drafts":[
          {"id":"dpd_1","state":"validated","pack_id":"pack-a","title":"T","version":"1.0.0","draft_digest":"0123456789abcdef0123","validated_digest":"v","validation_ok":true,"installed":false},
          7,
          {"id":"dpd_2","state":"installed","pack_id":"pack-b","draft_digest":"fedcba9876543210fedc","installed":true}
        ],"invalid":[]}
        """));
        check(list is { Drafts.Count: 2 }, "wizard list typed parsed skips junk");
        if (list is null) return;
        check(list.Drafts[0].Id == "dpd_1" && list.Drafts[0].State == "validated" && list.Drafts[0].PackId == "pack-a", "wizard list row identity");
        check(list.Drafts[0].DraftDigest == "0123456789abcdef0123" && list.Drafts[0].Installed == "false", "wizard list row digest/installed bool text");
        check(list.Drafts[1].Installed == "true" && list.Drafts[1].State == "installed", "wizard list row installed true");
        check(DomainPackViewParser.List(Resp("{\"count\":0}")) is { Drafts.Count: 0 }, "wizard list missing drafts empty ok");
        check(DomainPackViewParser.List(Resp("{\"drafts\":null}")) is { Drafts.Count: 0 }, "wizard list null drafts empty ok");
        check(DomainPackViewParser.List(Resp("{\"drafts\":\"bad\"}")) is { Drafts.Count: 0 }, "wizard list non-array drafts empty ok");
        check(DomainPackViewParser.List(Resp("[]")) is null && DomainPackViewParser.List(Resp("null")) is null, "wizard list non-object result null");
        check(DomainPackViewParser.List(new CoreResponse(false, 1, null, null)) is null, "wizard list null result null");
    }

    private static void DraftParsing(Action<bool, string> check)
    {
        var draft = DomainPackViewParser.Draft(Resp("""
        {"schema":"nf-domain-pack-draft/1","id":"dpd_abc","state":"validated","draft_digest":"abcdef0123456789abcdef",
         "params":{"domain":"域","category":"cat-x","pack_id":"pack-x","title":"标题","module_prefix":"Dp","version":"1.0.0","license":"MIT","language":"zh-CN","description":"简介"},
         "basis":{"template":{"id":"domain-pack-basic","version":"1.0.0","digest":"td"},"copied_from":null},
         "allocation":{"pack_id":"pack-x","category":"cat-x","module_ids":["cat-x:M01","cat-x:M02"],"pipeline_ids":["P81"],"asset_keys":["K1"],"sample_ids":["S01"]},
         "derived_from":{"params_digest":"pd","copied_from":null},
         "files":[
           {"kind":"protocol","path":"protocol.yaml","digest":"0123456789abcdef","content":"schema_version: 1"},
           {"kind":"module","path":"modules/A.md","digest":"fedcba9876543210","content":"# A"},
           7
         ],
         "validation":{"ok":"true","evaluated_digest":"ed","validated_digest":"vd","validated_at":"t0","validator":"v",
           "issues":[{"code":"C1","source":"schema_lint","path":"$","message":"m","fix":"f"},42,{"code":"C2","source":"s","path":"$.x","message":"m2","fix":"f2"}],
           "checks":[{"name":"schema_lint","ok":true},{"name":"pipelinerun","ok":false},"junk",{"name":"weird","ok":"TRUE"}]},
         "install":{"status":"installed","path":"/home/installed/pack-x","installed_at":"t0","tree_digest":"tdig","local_repo":"/home/local_repo"}
        }
        """));
        check(draft is not null, "wizard draft typed parsed");
        if (draft is null) return;
        check(draft.Id == "dpd_abc" && draft.State == "validated" && draft.DraftDigest == "abcdef0123456789abcdef", "wizard draft root fields");
        check(draft.Params is { Domain: "域", Category: "cat-x", PackId: "pack-x", Title: "标题", ModulePrefix: "Dp", Version: "1.0.0", License: "MIT", Language: "zh-CN", Description: "简介" }, "wizard draft params");
        check(draft.Basis?.Template is { Id: "domain-pack-basic", Version: "1.0.0", Digest: "td" }, "wizard draft basis template");
        check(draft.Basis?.CopiedFromText == "" && draft.Basis?.CopiedFromTreeDigest == "", "wizard draft copied_from null empty");
        check(draft.Allocation is { PackId: "pack-x", Category: "cat-x", PipelineIds: "[\"P81\"]", AssetKeys: "[\"K1\"]", SampleIds: "[\"S01\"]" }, "wizard draft allocation texts");
        check(draft.Allocation?.ModuleIds == "[\"cat-x:M01\",\"cat-x:M02\"]", "wizard draft allocation module ids json text");
        check(draft.DerivedFrom?.ParamsDigest == "pd", "wizard draft derived_from params_digest");
        check(draft.Files.Count == 2, "wizard draft files skip junk");
        check(draft.Files[0] is { Kind: "protocol", Path: "protocol.yaml", Digest: "0123456789abcdef", Content: "schema_version: 1" }, "wizard draft file 0");
        check(draft.Files[1] is { Kind: "module", Path: "modules/A.md", Digest: "fedcba9876543210", Content: "# A" }, "wizard draft file 1");
        check(draft.Validation is { Ok: true, ValidatedDigest: "vd", IssuesCount: 3 }, "wizard draft validation truth/count");
        check(draft.Validation is { Checks.Count: 3 } && draft.Validation.Checks[0] is { Name: "schema_lint", Ok: true } && draft.Validation.Checks[1] is { Name: "pipelinerun", Ok: false } && draft.Validation.Checks[2] is { Name: "weird", Ok: true }, "wizard draft validation checks");
        check(draft.Validation is { Issues.Count: 2 } && draft.Validation.Issues[0] is { Code: "C1", Source: "schema_lint", Path: "$", Message: "m", Fix: "f" }, "wizard draft validation issues");
        check(draft.Validation?.Issues[1] is { Code: "C2", Source: "s", Path: "$.x", Message: "m2", Fix: "f2" }, "wizard draft validation issue 2");
        check(draft.Install is { Status: "installed", Path: "/home/installed/pack-x", InstalledAt: "t0", TreeDigest: "tdig", LocalRepo: "/home/local_repo" }, "wizard draft install");
    }

    private static void DraftEdgeShapes(Action<bool, string> check)
    {
        var copied = DomainPackViewParser.Draft(Resp("""
        {"id":"b","state":"stale","draft_digest":"dg","params":null,"derived_from":null,"validation":null,"install":null,"files":[],
         "basis":{"template":null,"copied_from":{"pack":"community/demo","id":"dpd_old","version":"1.0.0","tree_digest":"tree1"}}}
        """));
        check(copied is not null, "wizard copied draft parsed");
        if (copied is null) return;
        check(copied.Params is null && copied.DerivedFrom is null && copied.Validation is null && copied.Install is null, "wizard draft null object fields");
        check(copied.Files.Count == 0, "wizard draft empty files");
        check(copied.Basis is { Template: null, CopiedFromTreeDigest: "tree1" }, "wizard draft copied_from tree digest");
        check(copied.Basis?.CopiedFromText == "{\"pack\":\"community/demo\",\"id\":\"dpd_old\",\"version\":\"1.0.0\",\"tree_digest\":\"tree1\"}", "wizard draft copied_from raw compact json");

        var shortCopy = DomainPackViewParser.Draft(Resp("{\"id\":\"s\",\"basis\":{\"copied_from\":\"ab\"}}"));
        check(shortCopy?.Basis?.CopiedFromText == "ab" && shortCopy?.Basis?.CopiedFromTreeDigest == "", "wizard draft short copied_from text keeps raw");
        var stringCopy = DomainPackViewParser.Draft(Resp("{\"id\":\"s\",\"basis\":{\"copied_from\":\"community/demo\"}}"));
        check(stringCopy?.Basis?.CopiedFromText == "community/demo" && stringCopy?.Basis?.CopiedFromTreeDigest == "", "wizard draft string copied_from not object tree empty");

        var badShapes = DomainPackViewParser.Draft(Resp("{\"id\":\"x\",\"basis\":\"bad\",\"allocation\":[],\"derived_from\":\"bad\",\"validation\":[],\"install\":\"bad\",\"files\":\"bad\"}"));
        check(badShapes is not null, "wizard draft bad child shapes still parse");
        if (badShapes is not null)
            check(badShapes.Basis is null && badShapes.Allocation is null && badShapes.DerivedFrom is null && badShapes.Validation is null && badShapes.Install is null && badShapes.Files.Count == 0, "wizard draft bad child shapes all null/empty");

        var empty = DomainPackViewParser.Draft(Resp("{\"id\":\"e\"}"));
        check(empty is not null && empty.State == "" && empty.DraftDigest == "" && empty.Basis is null && empty.Validation is null && empty.Install is null && empty.Files.Count == 0, "wizard draft missing fields default");
        check(DomainPackViewParser.Draft(Resp("[]")) is null && DomainPackViewParser.Draft(Resp("null")) is null, "wizard draft non-object result null");
        check(DomainPackViewParser.Draft(new CoreResponse(false, 1, null, null)) is null, "wizard draft null result null");
    }

    private static void CheckParsing(Action<bool, string> check)
    {
        var ok = DomainPackViewParser.Check(Resp("""
        {"schema":"nf-domain-pack-namespace/1","ok":true,"params":{"domain":"d"},"conflicts":[],
         "allocation":{"pack_id":"p","category":"c","module_ids":["c:M01"],"pipeline_ids":["P81","P82"],"asset_keys":["K"],"sample_ids":["S01"]},
         "suggestions":{"pipeline_ids":["P81","P82","P83"],"pack_ids":[],"categories":[]}}
        """));
        check(ok is { Ok: true, Conflicts.Count: 0, Message: "", Fix: "" }, "wizard check ok parsed");
        check(ok?.Allocation is { PackId: "p", Category: "c" } && ok.Allocation.PipelineIds == "[\"P81\",\"P82\"]", "wizard check ok allocation");
        check(ok?.Suggestions?.PipelineIds == "[\"P81\",\"P82\",\"P83\"]" && ok.Suggestions?.PackIds == "[]" && ok.Suggestions?.Categories == "[]", "wizard check ok suggestions");

        var bad = DomainPackViewParser.Check(Resp("""
        {"ok":false,"params":{},"conflicts":[{"namespace":"pack","value":"p","owner":"community/x","fix":"换号"},3,{"namespace":"category","value":"c","owner":"community/y","fix":"换类别"}],
         "suggestions":{"pipeline_ids":["P84"],"pack_ids":["p-2"],"categories":["c-2"]},"message":"冲突","fix":"换号后重试"}
        """));
        check(bad is { Ok: false, Allocation: null, Message: "冲突", Fix: "换号后重试" }, "wizard check conflict parsed");
        check(bad is { Conflicts.Count: 2 } && bad.Conflicts[0] is { Namespace: "pack", Value: "p", Owner: "community/x", Fix: "换号" }, "wizard check conflict row 0");
        check(bad?.Conflicts[1] is { Namespace: "category", Value: "c", Owner: "community/y", Fix: "换类别" }, "wizard check conflict row 1 skips junk");
        check(bad?.Suggestions is { PipelineIds: "[\"P84\"]", PackIds: "[\"p-2\"]", Categories: "[\"c-2\"]" }, "wizard check conflict suggestions");

        var noSuggestions = DomainPackViewParser.Check(Resp("{\"ok\":false,\"message\":\"m\"}"));
        check(noSuggestions is not null && noSuggestions.Suggestions is null && noSuggestions.Allocation is null, "wizard check missing suggestions stays null");
        var truthString = DomainPackViewParser.Check(Resp("{\"ok\":\"TrUe\"}"));
        check(truthString is { Ok: true }, "wizard check ok string truth tolerated");
        check(DomainPackViewParser.Check(Resp("{\"ok\":1}")) is { Ok: false }, "wizard check ok number is false");
        check(DomainPackViewParser.Check(Resp("{\"suggestions\":\"bad\"}")) is { Suggestions: null }, "wizard check non-object suggestions null");
        check(DomainPackViewParser.Check(Resp("[]")) is null && DomainPackViewParser.Check(Resp("null")) is null, "wizard check non-object result null");
    }

    private static void TemplatesAndRepo(Action<bool, string> check)
    {
        var tpl = DomainPackViewParser.Templates(Resp("""
        {"schema":"nf-domain-pack-template/1","id":"domain-pack-basic","version":"1.0.0","digest":"td","renderer":"builtin",
         "files":[{"kind":"protocol","path_pattern":"protocol.yaml"},{"kind":"module"},"junk"],"placeholders":["@@A@@","@@B@@"]}
        """));
        check(tpl is { Id: "domain-pack-basic", Version: "1.0.0", Digest: "td", Renderer: "builtin", FilesCount: 3 }, "wizard templates parsed");
        check(tpl?.Placeholders == "[\"@@A@@\",\"@@B@@\"]", "wizard templates placeholders raw json");
        check(DomainPackViewParser.Templates(Resp("{\"id\":\"t\"}")) is { FilesCount: 0, Placeholders: "", Renderer: "" }, "wizard templates missing fields default");
        check(DomainPackViewParser.Templates(Resp("{\"files\":\"bad\"}")) is { FilesCount: 0 }, "wizard templates non-array files count 0");
        check(DomainPackViewParser.Templates(Resp("[]")) is null, "wizard templates non-object result null");

        var repo = DomainPackViewParser.Repo(Resp("""
        {"kind":"domain-pack-repo","root":"/r","path":"/r/domain_packs/local_repo","packs":3,"workbench_hint":"nf combine workbench catalog --repo /r/domain_packs/local_repo"}
        """));
        check(repo is { Path: "/r/domain_packs/local_repo", Packs: "3", WorkbenchHint: "nf combine workbench catalog --repo /r/domain_packs/local_repo" }, "wizard repo parsed");
        check(DomainPackViewParser.Repo(Resp("[]")) is null && DomainPackViewParser.Repo(Resp("null")) is null, "wizard repo non-object result null");
    }
}
