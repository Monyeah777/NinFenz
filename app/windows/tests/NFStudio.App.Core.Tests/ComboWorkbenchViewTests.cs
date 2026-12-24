using System.Text.Json;
using NFStudio.App.Core.Domain.ComboWorkbench;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ComboWorkbenchPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 S / I / Truth / as JsonObject / is JsonArray 的读取语义与 VM 状态规则。</summary>
internal static class ComboWorkbenchViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            ScalarSemantics(check);
            CatalogShape(check);
            SolveShape(check);
            ShowShape(check);
            WorkbenchListShape(check);
            MaterializeShapes(check);
            OrderShape(check);
            CompatShape(check);
            CompatListShape(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "ComboWorkbenchViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void ScalarSemantics(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse(
            "{\"s\":\"hi\",\"n\":46,\"d\":1.5,\"b\":true,\"f\":false,\"st\":\"True\",\"sn\":\"46\"," +
            "\"o\":{\"a\":1,\"b\":\"x\"},\"a\":[1,\"x\"],\"z\":null}");
        var root = doc.RootElement;
        check(ComboText.Str(root, "s") == "hi", "S string raw text");
        check(ComboText.Str(root, "n") == "46" && ComboText.Str(root, "d") == "1.5", "S number compact text");
        check(ComboText.Str(root, "b") == "true" && ComboText.Str(root, "f") == "false", "S bool true/false lowercase like ToJsonString");
        check(ComboText.Str(root, "z") == "" && ComboText.Str(root, "missing") == "", "S null/missing empty");
        check(ComboText.Str(root, "o") == "{\"a\":1,\"b\":\"x\"}", "S object compact JSON text");
        check(ComboText.Str(root, "a") == "[1,\"x\"]", "S array compact JSON text");
        check(ComboText.Int(root, "n") == 46 && ComboText.Int(root, "d") == 0, "I only integer numbers");
        check(ComboText.Int(root, "sn") == 0 && ComboText.Int(root, "b") == 0 && ComboText.Int(root, "missing") == 0, "I non-number shape is 0");
        check(ComboText.Truth(root, "b") && !ComboText.Truth(root, "f"), "Truth real bool");
        check(ComboText.Truth(root, "st"), "Truth string true case-insensitive");
        check(!ComboText.Truth(root, "n") && !ComboText.Truth(root, "missing"), "Truth other shapes false");
        check(ComboText.Str((JsonElement?)null, "x") == "" && ComboText.Int((JsonElement?)null, "x") == 0 &&
              !ComboText.Truth((JsonElement?)null, "x"), "nullable parent degrades like missing object");
        check(ComboText.NodeText(null) == "", "NodeText null");
    }

    private static void CatalogShape(Action<bool, string> check)
    {
        var cat = ComboWorkbenchParser.Catalog(Resp(
            "{\"counts\":{\"packs\":2,\"modules\":3,\"assets\":4}," +
            "\"packs\":[{\"name\":\"alpha\",\"module_count\":2,\"assets\":[\"a:1\",\"a:2\"]}," +
            "{\"name\":\"beta\",\"module_count\":\"3\",\"assets\":\"not-array\"},7,{\"name\":null}]," +
            "\"modules\":[{\"id\":\"m1\",\"pack\":\"alpha\",\"layer\":\"core\"},\"oops\",{\"id\":\"m2\"}]," +
            "\"assets\":[{\"spec\":\"alpha:a1\"},{\"spec\":\"beta:b1\"},42]}"));
        check(cat is not null, "catalog parsed");
        if (cat is null) return;
        check(cat.PackCount == 2 && cat.ModuleCount == 3 && cat.AssetCount == 4, "catalog counts from counts{}");
        check(cat.Packs.Count == 3 && cat.Modules.Count == 2 && cat.Assets.Count == 2, "catalog skips non-object entries");
        check(cat.Packs[0].Name == "alpha" && cat.Packs[0].ModuleCount == 2 && cat.Packs[0].AssetCount == 2, "pack fields + assets array count");
        check(cat.Packs[1].Name == "beta" && cat.Packs[1].ModuleCount == 0 && cat.Packs[1].AssetCount is null, "pack string number -> 0, non-array assets -> null");
        check(cat.Packs[2].Name == "" && cat.Packs[2].AssetCount is null, "pack null name -> empty, missing assets -> null");
        check(cat.Modules[0].Id == "m1" && cat.Modules[0].Pack == "alpha" && cat.Modules[0].Layer == "core", "module fields");
        check(cat.Modules[1].Id == "m2" && cat.Modules[1].Pack == "" && cat.Modules[1].Layer == "", "module missing fields empty");
        check(cat.Assets[0].Spec == "alpha:a1" && cat.Assets[1].Spec == "beta:b1", "asset specs");
        var empty = ComboWorkbenchParser.Catalog(Resp("{\"packs\":\"not-array\",\"modules\":null}"));
        check(empty is not null && empty.Packs.Count == 0 && empty.Modules.Count == 0 && empty.Assets.Count == 0 &&
              empty.PackCount == 0, "catalog non-array lists/absent counts degrade to empty/0");
        check(ComboWorkbenchParser.Catalog(Resp("[]")) is null, "catalog root not object -> null");
        check(ComboWorkbenchParser.Catalog(new CoreResponse(true, 0, null, null)) is null, "catalog null result -> null");
    }

    private static void SolveShape(Action<bool, string> check)
    {
        var view = ComboWorkbenchParser.Solve(Resp(
            "{\"legal\":true,\"state\":\"solved\",\"selection_digest\":\"sel1\",\"result\":{" +
            "\"combo_digest\":\"cd1\",\"engine_certificate_digest\":\"ecd1\"," +
            "\"union\":{\"counts\":{\"modules\":2,\"assets\":3},\"modules\":[\"m1\",\"m2\",{\"odd\":true},null]}," +
            "\"dedupe\":{\"raw_module_mentions\":4,\"unique_modules\":2,\"duplicates\":[{\"id\":\"m1\"}]," +
            "\"unknown_module_mentions\":1,\"raw_assets\":5,\"unique_assets\":3,\"unresolved_asset_mentions\":0,\"borrowed_modules\":1}," +
            "\"usage\":{\"modules\":2,\"assets\":3,\"by_pack\":{\"alpha\":2,\"beta\":1},\"by_layer\":{\"core\":2,\"ui\":1}," +
            "\"by_origin\":{\"pack\":2,\"explicit\":1,\"borrowed\":0},\"borrowed\":{\"modules\":1,\"assets\":0},\"references\":7," +
            "\"modules_borrowed\":[{\"module\":\"m2\",\"from\":\"beta\",\"mode\":\"closure_pull\",\"why\":\"依赖\"},\"bad\"," +
            "{\"module\":\"m3\",\"from\":\"gamma\",\"mode\":\"module_borrow\"}]}," +
            "\"gaps\":[{\"kind\":\"unknown_pack\",\"target\":\"x\",\"detail\":\"d\",\"fix\":\"f\"},9]}}"));
        check(view is not null && view.Result is not null, "solve parsed");
        if (view is null || view.Result is null) return;
        check(view.Legal == "true" && view.State == "solved" && view.SelectionDigest == "sel1", "solve header S text");
        var r = view.Result;
        check(r.ComboDigest == "cd1" && r.EngineCertificateDigest == "ecd1", "result digests");
        check(r.Union?.ModuleCount == 2 && r.Union?.AssetCount == 3, "union counts");
        var mods = r.Union?.Modules ?? Array.Empty<string>();
        check(mods.Count == 4 && mods[0] == "m1" && mods[1] == "m2" && mods[2] == "{\"odd\":true}" && mods[3] == "", "union modules are S text per item");
        var dd = r.Dedupe;
        check(dd is not null && dd.RawModuleMentions == 4 && dd.UniqueModules == 2 && dd.DuplicatesCount == 1, "dedupe module counts + duplicates array count");
        check(dd is not null && dd.UnknownModuleMentions == 1 && dd.RawAssets == 5 && dd.UniqueAssets == 3 &&
              dd.UnresolvedAssetMentions == 0 && dd.BorrowedModules == 1, "dedupe asset/borrow counts");
        var u = r.Usage;
        check(u is not null && u.Modules == 2 && u.Assets == 3 && u.References == 7, "usage counts");
        check(u is not null && u.ByPack.Count == 2 && u.ByPack[0].Key == "alpha" && u.ByPack[0].Value == "2" &&
              u.ByPack[1].Key == "beta" && u.ByPack[1].Value == "1", "by_pack preserves JSON order and S values");
        check(u is not null && u.ByLayer.Count == 2 && u.ByLayer[0].Key == "core" && u.ByLayer[1].Value == "1", "by_layer pairs");
        check(u is not null && u.ByOrigin == "{\"pack\":2,\"explicit\":1,\"borrowed\":0}", "by_origin S object compact text");
        check(u is not null && u.Borrowed == "{\"modules\":1,\"assets\":0}", "borrowed S object compact text");
        var borrowed = u?.ModulesBorrowed ?? Array.Empty<ComboBorrowedModule>();
        check(borrowed.Count == 3 && borrowed[0].Module == "m2" && borrowed[0].From == "beta" &&
              borrowed[0].Mode == "closure_pull" && borrowed[0].Why == "依赖", "modules_borrowed fields");
        check(borrowed[1].Module == "" && borrowed[1].From == "" && borrowed[1].Mode == "" && borrowed[1].Why == "", "non-object borrowed entry degrades to empty strings");
        check(borrowed[2].Module == "m3" && borrowed[2].Why == "", "borrowed missing why empty");
        check(r.GapCount == 2 && r.Gaps.Count == 2, "gap count raw array length, gaps keep every entry");
        check(r.Gaps[0].Kind == "unknown_pack" && r.Gaps[0].Target == "x" && r.Gaps[0].Detail == "d" && r.Gaps[0].Fix == "f", "gap fields");
        check(r.Gaps[1].Kind == "" && r.Gaps[1].Fix == "", "non-object gap degrades to empty strings");
        var noResult = ComboWorkbenchParser.Solve(Resp("{\"legal\":false}"));
        check(noResult is not null && noResult.Result is null && noResult.Legal == "false" && noResult.State == "", "solve without result object");
    }

    private static void ShowShape(Action<bool, string> check)
    {
        var doc = ComboWorkbenchParser.Show(Resp(
            "{\"schema\":\"nf-combo-workbench/1\",\"id\":\"cwb_0123456789abcdef\",\"name\":\"检索 + 数据管线\",\"revision\":3," +
            "\"state\":\"solved\",\"selection\":{\"packs\":[\"alpha\"],\"modules\":[\"m1\",3],\"assets\":[\"alpha:a1\"]}," +
            "\"selection_digest\":\"seld\",\"result\":{\"combo_digest\":\"cd\",\"engine_certificate_digest\":\"ecd\"}," +
            "\"freshness\":{\"fresh\":true,\"reason\":\"\",\"stored_combo_digest\":\"old\",\"current_combo_digest\":\"cd\"}," +
            "\"materialized\":{\"package\":\"组合包-alpha\",\"path\":\"community/组合包-alpha\",\"pipeline\":\"P21\",\"digest\":\"pd\",\"combo_digest\":\"cd\"}," +
            "\"order_ref\":{\"order_id\":\"po_demo\",\"revision\":2,\"address\":\"nf://order/po_demo@2\",\"selection_digest\":\"seld\",\"combo_digest\":\"cd\"}}"));
        check(doc is not null, "doc parsed");
        if (doc is null) return;
        check(doc.Id == "cwb_0123456789abcdef" && doc.Name == "检索 + 数据管线" && doc.Revision == 3 &&
              doc.State == "solved" && doc.SelectionDigest == "seld", "doc header fields");
        check(doc.Selection.Packs.Count == 1 && doc.Selection.Packs[0] == "alpha" &&
              doc.Selection.Modules.Count == 2 && doc.Selection.Modules[1] == "3" &&
              doc.Selection.Assets.Count == 1 && doc.Selection.Assets[0] == "alpha:a1", "selection lists are S text per item");
        check(doc.Result?.ComboDigest == "cd" && doc.Result?.EngineCertificateDigest == "ecd", "doc result digests");
        check(doc.Freshness is not null && doc.Freshness.Fresh == "true" && doc.Freshness.FreshIsTrue &&
              doc.Freshness.Reason == "" && doc.Freshness.StoredComboDigest == "old" &&
              doc.Freshness.CurrentComboDigest == "cd", "freshness fields");
        check(doc.Materialized is not null && doc.Materialized.Package == "组合包-alpha" &&
              doc.Materialized.Path == "community/组合包-alpha" && doc.Materialized.Pipeline == "P21" &&
              doc.Materialized.Digest == "pd" && doc.Materialized.ComboDigest == "cd", "materialized fields");
        check(doc.OrderRef is not null && doc.OrderRef.OrderId == "po_demo" && doc.OrderRef.Revision == 2 &&
              doc.OrderRef.Address == "nf://order/po_demo@2" && doc.OrderRef.SelectionDigest == "seld" &&
              doc.OrderRef.ComboDigest == "cd", "order_ref fields");
        var loose = ComboWorkbenchParser.Show(Resp("{\"id\":\"cwb_x\",\"freshness\":{\"fresh\":\"True\"}, \"selection\":[], \"materialized\":\"no\", \"order_ref\":[], \"result\":7}"));
        check(loose is not null, "loose doc parsed");
        if (loose is null) return;
        check(loose.Selection.Packs.Count == 0 && loose.Selection.Modules.Count == 0 && loose.Selection.Assets.Count == 0, "non-object selection means empty lists");
        check(loose.Freshness is not null && loose.Freshness.Fresh == "True" && loose.Freshness.FreshIsTrue, "freshness string True: S text + Truth true");
        check(loose.Materialized is null && loose.OrderRef is null && loose.Result is null, "non-object nested sections are null");
        var weird = ComboWorkbenchParser.Show(Resp("{\"id\":\"cwb_y\",\"freshness\":{\"fresh\":\"yes\"}}"));
        check(weird?.Freshness is not null && weird.Freshness.Fresh == "yes" && !weird.Freshness.FreshIsTrue, "freshness string yes: Truth false");
    }

    private static void WorkbenchListShape(Action<bool, string> check)
    {
        var list = ComboWorkbenchParser.WorkbenchList(Resp(
            "{\"workbenches\":[{\"id\":\"cwb_a\",\"name\":\"n\",\"revision\":2,\"state\":\"solved\",\"legal\":true,\"selection_digest\":\"abcdef01234567\"}," +
            "{\"id\":\"cwb_b\",\"legal\":\"true\",\"revision\":\"3\"},\"bad\"]," +
            "\"invalid\":[{\"file\":\"combos/workbenches/bad.json\",\"error\":{\"code\":\"NF-CWB-001\"}}]}"));
        check(list is not null, "workbench list parsed");
        if (list is null) return;
        check(list.Workbenches.Count == 2 && list.InvalidCount == 1, "list skips non-object rows; invalid[] raw count");
        check(list.Workbenches[0].Id == "cwb_a" && list.Workbenches[0].Name == "n" && list.Workbenches[0].Revision == 2 &&
              list.Workbenches[0].State == "solved" && list.Workbenches[0].Legal &&
              list.Workbenches[0].SelectionDigest == "abcdef01234567", "row fields + legal bool");
        check(list.Workbenches[1].Legal && list.Workbenches[1].Revision == 0 && list.Workbenches[1].Name == "", "row legal string true -> true, string revision -> 0");
        var empty = ComboWorkbenchParser.WorkbenchList(Resp("{}"));
        check(empty is not null && empty.Workbenches.Count == 0 && empty.InvalidCount == 0, "missing lists -> empty/0");
    }

    private static void MaterializeShapes(Action<bool, string> check)
    {
        var preview = ComboWorkbenchParser.PreviewMaterialize(Resp(
            "{\"dry_run\":true,\"package\":\"pkg\",\"pipeline\":\"P21\",\"files\":4,\"will_write\":2,\"references\":1," +
            "\"combo_digest\":\"cd\",\"paths\":[\"a\",\"b\",5]}"));
        check(preview is not null && preview.Package == "pkg" && preview.Pipeline == "P21" && preview.Files == 4 &&
              preview.WillWrite == 2 && preview.References == 1 && preview.ComboDigest == "cd", "preview fields");
        check(preview is not null && preview.Paths.Count == 3 && preview.Paths[0] == "a" && preview.Paths[2] == "5", "preview paths S text per item");
        var mat = ComboWorkbenchParser.Materialize(Resp(
            "{\"dry_run\":false,\"package\":\"pkg\",\"path\":\"community/pkg\",\"pipeline\":\"P21\",\"written\":3," +
            "\"package_digest\":\"pd\",\"registered\":{\"section02\":true,\"domain_list\":true,\"protocols\":\"abc\"}," +
            "\"paths\":[\"x\"],\"workbench\":{\"id\":\"cwb_0123456789abcdef\",\"revision\":4,\"state\":\"materialized\",\"selection\":{\"packs\":[\"alpha\"]}}}"));
        check(mat is not null && mat.Package == "pkg" && mat.Path == "community/pkg" && mat.Pipeline == "P21" &&
              mat.Written == 3 && mat.PackageDigest == "pd", "materialize result fields");
        check(mat is not null && mat.Registered == "{\"section02\":true,\"domain_list\":true,\"protocols\":\"abc\"}", "registered object as S compact text");
        check(mat is not null && mat.Paths.Count == 1 && mat.Paths[0] == "x", "materialize paths");
        check(mat?.Workbench is not null && mat.Workbench.Id == "cwb_0123456789abcdef" && mat.Workbench.Revision == 4 &&
              mat.Workbench.State == "materialized" && mat.Workbench.Selection.Packs.Count == 1, "embedded workbench typed doc");
        var noWb = ComboWorkbenchParser.Materialize(Resp("{\"package\":\"p\"}"));
        check(noWb is not null && noWb.Workbench is null && noWb.Paths.Count == 0 && noWb.Written == 0, "materialize missing/odd fields degrade");
    }

    private static void OrderShape(Action<bool, string> check)
    {
        var order = ComboWorkbenchParser.CreateOrder(Resp(
            "{\"order\":{\"id\":\"po_x\",\"state\":\"draft\",\"revision\":1}," +
            "\"links\":{\"order\":\"nf://order/po_x@1\",\"recipe\":\"rcp_1\",\"recipe_card_hint\":\"hint\"}," +
            "\"combo_workbench\":{\"combo_digest\":\"cd\",\"selection_digest\":\"sd\"}," +
            "\"workbench\":{\"id\":\"cwb_0123456789abcdef\",\"revision\":5,\"state\":\"ordered\",\"order_ref\":{\"order_id\":\"po_x\",\"revision\":1,\"address\":\"nf://order/po_x@1\"}}}"));
        check(order is not null, "order parsed");
        if (order is null) return;
        check(order.OrderId == "po_x" && order.OrderState == "draft", "order id/state");
        check(order.OrderLink == "nf://order/po_x@1" && order.RecipeId == "rcp_1", "links order/recipe");
        check(order.ComboDigest == "cd" && order.SelectionDigest == "sd", "combo_workbench digests");
        check(order.Workbench is not null && order.Workbench.Id == "cwb_0123456789abcdef" && order.Workbench.Revision == 5 &&
              order.Workbench.State == "ordered" && order.Workbench.OrderRef?.OrderId == "po_x", "embedded workbench + order_ref");
        var noRecipe = ComboWorkbenchParser.CreateOrder(Resp(
            "{\"order\":{\"id\":\"po_y\",\"state\":\"draft\"},\"links\":{\"order\":\"nf://order/po_y@1\",\"recipe\":null}}"));
        check(noRecipe is not null && noRecipe.RecipeId == "" && noRecipe.OrderId == "po_y" && noRecipe.Workbench is null, "null recipe -> empty id, absent workbench null");
        var bare = ComboWorkbenchParser.CreateOrder(Resp("{}"));
        check(bare is not null && bare.OrderId == "" && bare.OrderState == "" && bare.OrderLink == "" &&
              bare.ComboDigest == "" && bare.SelectionDigest == "", "missing nested objects degrade to empty");
    }

    private static void CompatShape(Action<bool, string> check)
    {
        var rep = ComboWorkbenchParser.Compat(Resp(
            "{\"schema\":\"nf-combo-compat/1\",\"id\":\"ccp_0123456789abcdef\",\"report_digest\":\"rd\",\"state\":\"warn\"," +
            "\"fresh\":false,\"stale_reason\":\"workbench_revision_changed\"," +
            "\"workbench_ref\":{\"workbench_id\":\"cwb_x\",\"workbench_revision\":3,\"selection_digest\":\"sd\",\"combo_digest\":\"cd\"}," +
            "\"summary\":{\"hard\":1,\"soft\":2,\"info\":3,\"acked\":1,\"soft_unacked\":1,\"can_materialize\":false,\"can_create_order\":false}," +
            "\"findings\":[{\"id\":\"F-001\",\"severity\":\"hard\",\"code\":\"NF-CC-101\",\"category\":\"id_conflict\"," +
            "\"target\":\"t\",\"message\":\"msg\",\"path\":\"selection.packs[0]\",\"fix\":\"fix it\",\"gaps\":[{\"kind\":\"unknown_pack\"}]," +
            "\"evidence\":[{\"kind\":\"module\",\"path\":\"community/a/x.md\",\"pack\":\"a\",\"digest\":\"0123456789abcdef\"}," +
            "{\"kind\":\"source_pack\",\"pack\":\"alpha\",\"digest\":\"short\"},{\"kind\":\"output\",\"path\":null,\"pack\":\"beta\",\"digest\":\"abcdefgh\"},42]}," +
            "\"not-a-finding\"]," +
            "\"delivery_coverage\":[{\"form\":\"markdown\",\"status\":\"covered\",\"sources\":[\"alpha\"],\"gaps\":[],\"required_by\":[\"alpha\"]}," +
            "{\"form\":\"pdf\",\"status\":\"uncovered\",\"sources\":null,\"gaps\":[\"missing pdf\"],\"required_by\":[]},7]," +
            "\"acks\":[{\"finding_id\":\"F-002\",\"report_digest\":\"rd\",\"at\":\"t\",\"by\":\"local-user\"}]}"));
        check(rep is not null, "compat parsed");
        if (rep is null) return;
        check(rep.Id == "ccp_0123456789abcdef" && rep.ReportDigest == "rd" && rep.State == "warn" &&
              rep.Fresh == "false" && rep.StaleReason == "workbench_revision_changed", "compat header fields");
        var s = rep.Summary;
        check(s is not null && s.Hard == 1 && s.Soft == 2 && s.Info == 3 && s.Acked == 1 && s.SoftUnacked == 1, "compat summary counts");
        check(s is not null && s.CanMaterialize == "false" && !s.CanMaterializeIsTrue &&
              s.CanCreateOrder == "false" && !s.CanCreateOrderIsTrue, "can_* bool as S text + Truth");
        check(rep.WorkbenchRef is not null && rep.WorkbenchRef.WorkbenchId == "cwb_x" && rep.WorkbenchRef.WorkbenchRevision == 3 &&
              rep.WorkbenchRef.ComboDigest == "cd", "compat workbench_ref");
        check(rep.FindingsCount == 2 && rep.Findings.Count == 1, "findings raw count vs object-only typed list");
        var f = rep.Findings[0];
        check(f.Id == "F-001" && f.Severity == "hard" && f.Code == "NF-CC-101" && f.Category == "id_conflict" &&
              f.Target == "t" && f.Message == "msg" && f.Path == "selection.packs[0]" && f.Fix == "fix it", "finding fields");
        check(f.Evidence.Count == 3, "evidence skips non-object entries");
        check(f.Evidence[0].Kind == "module" && f.Evidence[0].PathOrPack == "community/a/x.md" &&
              f.Evidence[0].Digest == "0123456789abcdef" && f.Evidence[0].Brief == "module:community/a/x.md#01234567", "evidence path + digest8");
        check(f.Evidence[1].PathOrPack == "alpha" && f.Evidence[1].Brief == "source_pack:alpha#short", "evidence missing path falls back to pack; short digest kept");
        check(f.Evidence[2].PathOrPack == "beta" && f.Evidence[2].Brief == "output:beta#abcdefgh", "evidence null path falls back to pack");
        check(f.EvidenceBrief == "module:community/a/x.md#01234567; source_pack:alpha#short; output:beta#abcdefgh", "EvidenceBrief joins with semicolon");
        check(f.GapsJson == "[{\"kind\":\"unknown_pack\"}]", "finding gaps as compact JSON text");
        check(rep.DeliveryCoverage.Count == 3, "coverage keeps every array entry");
        var c0 = rep.DeliveryCoverage[0];
        check(c0.Form == "markdown" && c0.Status == "covered" && c0.SourcesJson == "[\"alpha\"]" && c0.GapsJson == "[]", "coverage 0 fields/json");
        var c1 = rep.DeliveryCoverage[1];
        check(c1.Form == "pdf" && c1.Status == "uncovered" && c1.SourcesJson == "[]" && c1.GapsJson == "[\"missing pdf\"]", "coverage null sources falls back to []");
        var c2 = rep.DeliveryCoverage[2];
        check(c2.Form == "" && c2.Status == "" && c2.SourcesJson == "[]" && c2.GapsJson == "[]", "non-object coverage entry degrades to empties/[]");
        var odd = ComboWorkbenchParser.Compat(Resp(
            "{\"id\":\"ccp_odd\",\"summary\":{\"can_materialize\":\"true\",\"can_create_order\":1},\"findings\":\"no\"," +
            "\"delivery_coverage\":{\"form\":\"x\"},\"sources\":\"top\"}"));
        check(odd is not null && odd.FindingsCount == 0 && odd.Findings.Count == 0 && odd.DeliveryCoverage.Count == 0 &&
              odd.Summary is not null && odd.Summary.CanMaterialize == "true" && odd.Summary.CanMaterializeIsTrue &&
              !odd.Summary.CanCreateOrderIsTrue, "compat odd shapes degrade + string true Truth");
        check(odd is not null && odd.WorkbenchRef is null && odd.Summary?.Hard == 0, "missing summary fields/ref degrade");
        var stray = ComboWorkbenchParser.Compat(Resp(
            "{\"id\":\"ccp_s\",\"findings\":[{\"id\":\"F-009\",\"gaps\":\"weird\",\"evidence\":[{\"kind\":\"k\",\"path\":{\"p\":1},\"digest\":\"d\"}]}]}"));
        check(stray is not null && stray.Findings.Count == 1 && stray.Findings[0].GapsJson == "\"weird\"", "gaps string raw ToJsonString keeps quotes");
        check(stray is not null && stray.Findings[0].Evidence.Count == 1 && stray.Findings[0].Evidence[0].PathOrPack == "{\"p\":1}", "evidence object path as compact text");
    }

    private static void CompatListShape(Action<bool, string> check)
    {
        var list = ComboWorkbenchParser.CompatList(Resp(
            "{\"reports\":[{\"id\":\"ccp_1\",\"workbench_revision\":2,\"state\":\"ok\",\"fresh\":true}," +
            "{\"id\":\"ccp_2\",\"state\":\"stale\",\"fresh\":false,\"workbench_revision\":\"x\"},\"bad\"]," +
            "\"invalid\":[{\"file\":\"bad.json\"}],\"count\":3}"));
        check(list is not null && list.Reports.Count == 2, "compat list skips non-object rows");
        if (list is null) return;
        check(list.Reports[0].Id == "ccp_1" && list.Reports[0].WorkbenchRevision == 2 &&
              list.Reports[0].State == "ok" && list.Reports[0].Fresh == "true", "compat list row 0");
        check(list.Reports[1].Id == "ccp_2" && list.Reports[1].WorkbenchRevision == 0 &&
              list.Reports[1].State == "stale" && list.Reports[1].Fresh == "false", "compat list row 1 string revision -> 0");
        var empty = ComboWorkbenchParser.CompatList(Resp("{}"));
        check(empty is not null && empty.Reports.Count == 0, "compat list missing reports -> empty");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new ComboWorkbenchViewModel();
        check(vm.Catalog is null && vm.Doc is null && vm.Compat is null && vm.Id == "" && vm.LastOrderId == "" &&
              vm.CompatFilter == "" && vm.CompatFindings.Count == 0 && !vm.Suppress, "fresh VM empty state");
        check(vm.SelectedCompatFinding(0) is null && vm.SelectedCompatFinding(-1) is null, "fresh VM selection null");

        var cat = ComboWorkbenchParser.Catalog(Resp("{\"counts\":{\"packs\":1}}"));
        vm.ApplyCatalog(cat);
        check(vm.Catalog is not null && vm.Catalog.PackCount == 1, "ApplyCatalog stores typed catalog");

        var doc = ComboWorkbenchParser.Show(Resp("{\"id\":\"cwb_aaaa\",\"revision\":2}"));
        vm.ApplyDoc(doc);
        check(vm.Doc is not null && vm.Id == "cwb_aaaa", "ApplyDoc stores doc + derives Id");
        vm.ApplyDoc(null);
        check(vm.Doc is null && vm.Id == "cwb_aaaa", "ApplyDoc(null) clears Doc but keeps old Id (old SetDoc early return)");

        var multi = ComboWorkbenchParser.Compat(Resp(
            "{\"id\":\"ccp_m\",\"state\":\"warn\",\"findings\":[" +
            "{\"id\":\"F-001\",\"category\":\"license\",\"severity\":\"soft\"}," +
            "{\"id\":\"F-002\",\"category\":\"delivery\",\"severity\":\"soft\"}," +
            "{\"id\":\"F-003\",\"category\":\"license\",\"severity\":\"info\"}]}"));
        vm.ApplyCompat(multi);
        check(vm.Compat is not null && vm.Compat.Id == "ccp_m" && vm.CompatFindings.Count == 3, "ApplyCompat stores report and all object findings");
        check(vm.SelectedCompatFinding(0)?.Id == "F-001" && vm.SelectedCompatFinding(2)?.Id == "F-003" &&
              vm.SelectedCompatFinding(3) is null && vm.SelectedCompatFinding(-1) is null, "SelectedCompatFinding bounds");
        vm.SetCompatFilter("license");
        check(vm.CompatFilter == "license" && vm.CompatFindings.Count == 2 &&
              vm.CompatFindings[0].Id == "F-001" && vm.CompatFindings[1].Id == "F-003", "filter by exact category keeps order");
        vm.SetCompatFilter("delivery");
        check(vm.CompatFindings.Count == 1 && vm.CompatFindings[0].Id == "F-002", "filter switches category");
        vm.SetCompatFilter("License");
        check(vm.CompatFindings.Count == 0 && vm.SelectedCompatFinding(0) is null, "filter is case-sensitive exact match");
        vm.SetCompatFilter("");
        check(vm.CompatFindings.Count == 3, "empty filter = all");
        vm.ApplyCompat(multi);
        check(vm.CompatFindings.Count == 3, "ApplyCompat rebuilds findings with current filter");
        vm.SetCompatFilter("license");
        vm.ApplyCompat(null);
        check(vm.Compat is null && vm.CompatFilter == "" && vm.CompatFindings.Count == 0, "ApplyCompat(null) behaves like ResetCompat");
        vm.ApplyCompat(multi);
        vm.SetCompatFilter("delivery");
        vm.ResetCompat();
        check(vm.Compat is null && vm.CompatFilter == "" && vm.CompatFindings.Count == 0, "ResetCompat clears report/filter/findings");
        vm.RebuildCompatFindings();
        check(vm.CompatFindings.Count == 0, "Rebuild without report stays empty");
        vm.LastOrderId = "po_demo";
        vm.Suppress = true;
        check(vm.LastOrderId == "po_demo" && vm.Suppress, "LastOrderId/Suppress hold page list state");
    }
}
