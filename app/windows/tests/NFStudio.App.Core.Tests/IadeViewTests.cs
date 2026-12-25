using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Iade;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：IadePage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 GetValue&lt;string&gt;() / GetValue&lt;int&gt;() / as 对象 / is 数组 + OfType / Count 的读取语义。</summary>
internal static class IadeViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            DocumentsShape(check);
            OpenShape(check);
            SearchShape(check);
            StatsShape(check);
            OperationShapes(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "IadeViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-IADE-001\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static string? LegacyString(JsonNode? node) => node?.GetValue<string>();

    private static int? LegacyInt(JsonNode? node) => node?.GetValue<int>();

    private static bool Throws<T>(Action action) where T : Exception
    {
        try { action(); return false; }
        catch (T) { return true; }
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        foreach (var json in new[] { "\"x\"", "\"\"", "null" })
        {
            var legacy = LegacyString(JsonNode.Parse("{\"v\":" + json + "}")?["v"]);
            check(IadeText.StringOrNull(El("{\"v\":" + json + "}"), "v") == legacy, "iade string matches legacy GetValue: " + json);
        }
        check(IadeText.StringOrNull(El("{}"), "v") is null, "iade string missing null");
        check(IadeText.StringOrNull(El("{\"v\":7}"), "v") is null, "iade string non-string null");
        check(IadeText.StringOrNull(El("{\"v\":true}"), "v") is null, "iade string bool null");
        check(IadeText.StringOrNull(El("{\"v\":[]}"), "v") is null, "iade string array null");
        check(IadeText.StringOrNull(El("[]"), "v") is null, "iade string non-object parent null");

        foreach (var json in new[] { "0", "1", "42", "-7", "null" })
        {
            var legacy = LegacyInt(JsonNode.Parse("{\"v\":" + json + "}")?["v"]);
            check(IadeText.IntOrNull(El("{\"v\":" + json + "}"), "v") == legacy, "iade int matches legacy GetValue: " + json);
        }
        check(IadeText.IntOrNull(El("{}"), "v") is null, "iade int missing null");
        check(IadeText.IntOrNull(El("{\"v\":\"5\"}"), "v") is null, "iade int string null");
        check(IadeText.IntOrNull(El("{\"v\":1.5}"), "v") is null, "iade int fraction null");
        check(IadeText.IntOrNull(El("{\"v\":true}"), "v") is null, "iade int bool null");
        check(IadeText.IntOrNull(El("[]"), "v") is null, "iade int non-object parent null");

        check(IadeText.Object(El("{\"d\":{\"a\":1}}"), "d") is not null, "iade object helper");
        check(IadeText.Object(El("{\"d\":[]}"), "d") is null, "iade object helper non-object null");
        check(IadeText.Object(El("{\"d\":null}"), "d") is null, "iade object helper null null");
        check(IadeText.Object(El("{}"), "d") is null, "iade object helper missing null");

        var items = IadeText.ObjectItems(El("{\"a\":[{\"k\":1},\"x\",null,[1],{\"k\":2}]}"), "a");
        check(items.Count == 2, "iade object items skip non-object");
        check(items[0].GetProperty("k").GetInt32() == 1 && items[1].GetProperty("k").GetInt32() == 2, "iade object items keep objects in order");
        check(IadeText.ObjectItems(El("{\"a\":{}}"), "a").Count == 0, "iade object items non-array empty");
        check(IadeText.ObjectItems(El("{}"), "a").Count == 0, "iade object items missing empty");
        check(IadeText.ArrayCount(El("{\"a\":[\"x\",1,null,{\"k\":1}]}"), "a") == 4, "iade array count raw");
        check(IadeText.ArrayCount(El("{\"a\":{}}"), "a") == 0, "iade array count non-array zero");
        check(IadeText.ArrayCount(El("{}"), "a") == 0, "iade array count missing zero");

        check(IadeText.Root(Resp("{\"a\":1}")) is not null, "iade root object element");
        check(IadeText.Root(Resp("[]")) is null, "iade root array null");
        check(IadeText.Root(Resp("\"x\"")) is null, "iade root scalar null");
        check(IadeText.Root(ErrorResp()) is null, "iade root error envelope null");
        var nullResult = new CoreResponse(true, 0, null, null);
        check(IadeText.Root(nullResult) is null, "iade root null result null");
    }

    private static void DocumentsShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"iade-list/1","documents":[
               {"id":"doc_a","name":"Alpha.md","blocks":2},
               {"id":"doc_b","name":"Beta.md"}],
             "count":2}
            """;
        var docs = IadeViewParser.Documents(Resp(json));
        check(docs is not null, "iade documents parsed");
        if (docs is null) return;
        check(docs.Documents.Count == 2, "iade documents count");
        check(docs.Documents[0].Id == "doc_a" && docs.Documents[0].Name == "Alpha.md", "iade document id name");
        check(docs.Documents[1].Id == "doc_b" && docs.Documents[1].Name == "Beta.md", "iade second document");

        var defaults = IadeViewParser.Documents(Resp("{}"));
        check(defaults is not null && defaults.Documents.Count == 0, "iade documents defaults empty");
        var nonArray = IadeViewParser.Documents(Resp("{\"documents\":{}}"));
        check(nonArray is not null && nonArray.Documents.Count == 0, "iade documents non-array empty");
        var mixed = IadeViewParser.Documents(Resp("{\"documents\":[{\"id\":\"d\"},\"junk\",null,[1]]}"));
        check(mixed is not null && mixed.Documents.Count == 1 && mixed.Documents[0].Id == "d" && mixed.Documents[0].Name is null, "iade documents skip non-object");
        var nullable = IadeViewParser.Documents(Resp("{\"documents\":[{\"id\":null,\"name\":7}]}"));
        check(nullable is not null && nullable.Documents.Count == 1 && nullable.Documents[0].Id is null && nullable.Documents[0].Name is null, "iade document null fields null");
    }

    private static void OpenShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"iade-open/1","document":{"id":"doc_a","name":"Alpha.md"},
             "blocks":[
               {"id":"blk_1","kind":"heading","text":"# Title","order":0},
               {"id":"blk_2","kind":"paragraph","text":"Body text"}],
             "annotations":[
               {"id":"ann_1","text":"evidence","review_status":"accepted","block_id":"blk_1"},
               {"id":"ann_2","text":"claim"}]}
            """;
        var open = IadeViewParser.Open(Resp(json));
        check(open is not null, "iade open parsed");
        if (open is null) return;
        check(open.DocumentName == "Alpha.md", "iade open document name");
        check(open.Blocks.Count == 2, "iade open blocks count");
        check(open.Blocks[0].Id == "blk_1" && open.Blocks[0].Kind == "heading" && open.Blocks[0].Text == "# Title", "iade open block fields");
        check(open.Blocks[1].Id == "blk_2" && open.Blocks[1].Kind == "paragraph" && open.Blocks[1].Text == "Body text", "iade open second block");
        check(open.Annotations.Count == 2, "iade open annotations count");
        check(open.Annotations[0].Id == "ann_1" && open.Annotations[0].Text == "evidence" && open.Annotations[0].ReviewStatus == "accepted", "iade open annotation fields");
        check(open.Annotations[1].Id == "ann_2" && open.Annotations[1].ReviewStatus is null && open.Annotations[1].Text == "claim", "iade open annotation missing status null");

        var defaults = IadeViewParser.Open(Resp("{}"));
        check(defaults is not null && defaults.DocumentName is null && defaults.Blocks.Count == 0 && defaults.Annotations.Count == 0, "iade open defaults empty");
        var nonObject = IadeViewParser.Open(Resp("{\"document\":\"oops\",\"blocks\":{},\"annotations\":7}"));
        check(nonObject is not null && nonObject.DocumentName is null && nonObject.Blocks.Count == 0 && nonObject.Annotations.Count == 0, "iade open non-object fields empty");
        var mixed = IadeViewParser.Open(Resp("{\"document\":{\"name\":null},\"blocks\":[{\"id\":\"b\"},\"junk\",null],\"annotations\":[\"junk\",{\"id\":\"a\"}]}"));
        check(mixed is not null && mixed.DocumentName is null && mixed.Blocks.Count == 1 && mixed.Annotations.Count == 1, "iade open lists skip non-object");
        if (mixed is not null)
        {
            check(mixed.Blocks[0].Id == "b" && mixed.Blocks[0].Text is null && mixed.Blocks[0].Kind is null, "iade open block missing fields null");
            check(mixed.Annotations[0].Id == "a" && mixed.Annotations[0].Text is null && mixed.Annotations[0].ReviewStatus is null, "iade open annotation missing fields null");
        }
    }

    private static void SearchShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"iade-search/1","query":"revenue","total":120,"offset":50,"limit":50,
             "hits":[
               {"document_id":"doc_a","block_id":"blk_1","name":"Alpha.md","text":"Q3 revenue was 100","score":1.5},
               {"document_id":"doc_b","block_id":"blk_9","name":"Beta.md","text":"growth 10%"}]}
            """;
        var search = IadeViewParser.Search(Resp(json));
        check(search is not null, "iade search parsed");
        if (search is null) return;
        check(search.Total == 120, "iade search total");
        check(search.Hits.Count == 2, "iade search hits count");
        check(search.Hits[0].DocumentId == "doc_a" && search.Hits[0].BlockId == "blk_1", "iade search hit document block");
        check(search.Hits[0].Name == "Alpha.md" && search.Hits[0].Text == "Q3 revenue was 100", "iade search hit name text");
        check(search.Hits[1].DocumentId == "doc_b" && search.Hits[1].BlockId == "blk_9", "iade search second hit ids");

        var defaults = IadeViewParser.Search(Resp("{}"));
        check(defaults is not null && defaults.Total is null && defaults.Hits.Count == 0, "iade search defaults null total");
        check(defaults is not null && defaults.Hits.Count == 0, "iade search defaults no hits");
        var nullTotal = IadeViewParser.Search(Resp("{\"total\":null}"));
        check(nullTotal is not null && nullTotal.Total is null, "iade search null total null");
        var stringTotal = IadeViewParser.Search(Resp("{\"total\":\"5\"}"));
        check(stringTotal is not null && stringTotal.Total is null, "iade search non-int total null");
        var zeroTotal = IadeViewParser.Search(Resp("{\"total\":0}"));
        check(zeroTotal is not null && zeroTotal.Total == 0, "iade search zero total");
        var mixed = IadeViewParser.Search(Resp("{\"hits\":[{\"name\":\"n\"},\"junk\",null],\"total\":3}"));
        check(mixed is not null && mixed.Hits.Count == 1 && mixed.Hits[0].Name == "n" && mixed.Hits[0].DocumentId is null, "iade search hits skip non-object");
        var nonArray = IadeViewParser.Search(Resp("{\"hits\":{},\"total\":true}"));
        check(nonArray is not null && nonArray.Hits.Count == 0 && nonArray.Total is null, "iade search non-array hits empty");
    }

    private static void StatsShape(Action<bool, string> check)
    {
        var stats = IadeViewParser.Stats(Resp("{\"documents\":3,\"blocks\":12,\"annotations\":5,\"candidates\":2,\"accepted\":2,\"rejected\":1}"));
        check(stats is not null, "iade stats parsed");
        if (stats is null) return;
        check(stats.Documents == 3 && stats.Blocks == 12 && stats.Annotations == 5, "iade stats counts");
        check(stats.Candidates == 2 && stats.Accepted == 2 && stats.Rejected == 1, "iade stats review counts");
        var defaults = IadeViewParser.Stats(Resp("{}"));
        check(defaults is not null && defaults.Documents is null && defaults.Blocks is null && defaults.Annotations is null, "iade stats defaults null");
        if (defaults is not null) check(defaults.Candidates is null && defaults.Accepted is null && defaults.Rejected is null, "iade stats defaults review null");
        var nonInt = IadeViewParser.Stats(Resp("{\"documents\":\"3\",\"blocks\":true,\"annotations\":1.5,\"candidates\":null}"));
        check(nonInt is not null && nonInt.Documents is null && nonInt.Blocks is null && nonInt.Annotations is null && nonInt.Candidates is null, "iade stats non-int null");
        var zero = IadeViewParser.Stats(Resp("{\"documents\":0,\"blocks\":0}"));
        check(zero is not null && zero.Documents == 0 && zero.Blocks == 0, "iade stats zero kept");
    }

    private static void OperationShapes(Action<bool, string> check)
    {
        var import = IadeViewParser.Import(Resp("{\"document\":{\"id\":\"doc_a\",\"name\":\"Alpha.md\"},\"blocks\":2}"));
        check(import is not null && import.DocumentId == "doc_a", "iade import document id");
        var importMissing = IadeViewParser.Import(Resp("{}"));
        check(importMissing is not null && importMissing.DocumentId == "", "iade import missing document id empty");
        var importNullId = IadeViewParser.Import(Resp("{\"document\":{\"id\":null}}"));
        check(importNullId is not null && importNullId.DocumentId == "", "iade import null id empty");
        var importNonObject = IadeViewParser.Import(Resp("{\"document\":\"oops\"}"));
        check(importNonObject is not null && importNonObject.DocumentId == "", "iade import non-object document empty");

        var folder = IadeViewParser.FolderImport(Resp("{\"imported\":4,\"skipped\":1,\"errors\":[{\"path\":\"x\"},\"junk\"]}"));
        check(folder is not null && folder.Imported == 4 && folder.Skipped == 1 && folder.ErrorCount == 2, "iade folder import counts");
        var folderDefaults = IadeViewParser.FolderImport(Resp("{}"));
        check(folderDefaults is not null && folderDefaults.Imported == 0 && folderDefaults.Skipped == 0 && folderDefaults.ErrorCount == 0, "iade folder import defaults zero");
        var folderNonInt = IadeViewParser.FolderImport(Resp("{\"imported\":\"4\",\"skipped\":true,\"errors\":{}}"));
        check(folderNonInt is not null && folderNonInt.Imported == 0 && folderNonInt.Skipped == 0 && folderNonInt.ErrorCount == 0, "iade folder import non-int zero");

        var repair = IadeViewParser.Repair(Resp("{\"rebuilt_blocks\":7,\"missing_objects\":[1,2],\"orphan_annotations\":[3]}"));
        check(repair is not null && repair.RebuiltBlocks == 7 && repair.MissingObjects == 2 && repair.OrphanAnnotations == 1, "iade repair counts");
        var repairDefaults = IadeViewParser.Repair(Resp("{}"));
        check(repairDefaults is not null && repairDefaults.RebuiltBlocks == 0 && repairDefaults.MissingObjects == 0 && repairDefaults.OrphanAnnotations == 0, "iade repair defaults zero");
        var repairNull = IadeViewParser.Repair(Resp("{\"rebuilt_blocks\":null,\"missing_objects\":null,\"orphan_annotations\":{}}"));
        check(repairNull is not null && repairNull.RebuiltBlocks == 0 && repairNull.MissingObjects == 0 && repairNull.OrphanAnnotations == 0, "iade repair null zero");

        var ccos = IadeViewParser.CcosImport(Resp("{\"imported\":2,\"candidates\":5,\"conflicts\":[1,2,3]}"));
        check(ccos is not null && ccos.Imported == 2 && ccos.Candidates == 5 && ccos.ConflictCount == 3, "iade ccos import counts");
        var ccosDefaults = IadeViewParser.CcosImport(Resp("{}"));
        check(ccosDefaults is not null && ccosDefaults.Imported == 0 && ccosDefaults.Candidates == 0 && ccosDefaults.ConflictCount == 0, "iade ccos import defaults zero");

        var sync = IadeViewParser.SyncImport(Resp("{\"imported\":3,\"skipped\":4,\"overwritten\":1,\"conflicts\":[1,2]}"));
        check(sync is not null && sync.Imported == 3 && sync.Skipped == 4 && sync.Overwritten == 1 && sync.ConflictCount == 2, "iade sync import counts");
        var syncDefaults = IadeViewParser.SyncImport(Resp("{\"conflicts\":[]}"));
        check(syncDefaults is not null && syncDefaults.Imported == 0 && syncDefaults.Skipped == 0 && syncDefaults.Overwritten == 0 && syncDefaults.ConflictCount == 0, "iade sync import defaults zero");
        var syncNonArray = IadeViewParser.SyncImport(Resp("{\"conflicts\":{\"a\":1}}"));
        check(syncNonArray is not null && syncNonArray.ConflictCount == 0, "iade sync import non-array conflicts zero");

        var catalog = IadeViewParser.CatalogVerify(Resp("{\"assets\":9,\"ok\":true}"));
        check(catalog is not null && catalog.Assets == 9, "iade catalog verify assets");
        var catalogDefaults = IadeViewParser.CatalogVerify(Resp("{}"));
        check(catalogDefaults is not null && catalogDefaults.Assets == 0, "iade catalog verify defaults zero");

        var path = IadeViewParser.Path(Resp("{\"path\":\"out/ccos-task.json\"}"));
        check(path is not null && path.Path == "out/ccos-task.json", "iade path view parsed");
        var pathMissing = IadeViewParser.Path(Resp("{}"));
        check(pathMissing is not null && pathMissing.Path == "", "iade path missing empty");
        var pathNull = IadeViewParser.Path(Resp("{\"path\":null}"));
        check(pathNull is not null && pathNull.Path == "", "iade path null empty");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new IadePageViewModel();
        check(vm.Documents.Count == 0 && vm.Blocks.Count == 0 && vm.Annotations.Count == 0 && vm.Hits.Count == 0, "iade vm starts empty");

        var first = IadeViewParser.Documents(Resp("{\"documents\":[{\"id\":\"doc_a\",\"name\":\"Alpha.md\"},{\"id\":\"doc_b\"}]}"))!;
        vm.AcceptDocuments(first.Documents);
        check(vm.Documents.Count == 2 && vm.Documents[0].Id == "doc_a" && vm.Documents[1].Id == "doc_b", "iade vm accepts documents");
        check(vm.FindDocumentIndex("doc_b") == 1 && vm.FindDocumentIndex("missing") == -1, "iade vm find document index");
        check(vm.FindDocument("doc_a") is not null && vm.FindDocument("doc_a")!.Name == "Alpha.md", "iade vm find document");
        check(vm.FindDocument("missing") is null, "iade vm find document missing null");
        vm.AcceptDocuments(IadeViewParser.Documents(Resp("{\"documents\":[{\"id\":\"doc_c\"}]}"))!.Documents);
        check(vm.Documents.Count == 1 && vm.Documents[0].Id == "doc_c" && vm.FindDocument("doc_a") is null, "iade vm accept documents replaces");

        var open = IadeViewParser.Open(Resp("{\"blocks\":[{\"id\":\"b1\",\"text\":\"one\"},{\"id\":\"b2\",\"text\":\"two\"}],\"annotations\":[{\"id\":\"a1\",\"text\":\"ann\"}]}"))!;
        vm.AcceptOpen(open);
        check(vm.Blocks.Count == 2 && vm.Annotations.Count == 1, "iade vm accepts open");
        check(vm.Blocks[0].Id == "b1" && vm.Blocks[1].Text == "two" && vm.Annotations[0].Id == "a1", "iade vm open fields");
        check(vm.FindBlockIndex("b2") == 1 && vm.FindBlockIndex("missing") == -1, "iade vm find block index");
        var openNext = IadeViewParser.Open(Resp("{\"blocks\":[{\"id\":\"b9\",\"text\":\"nine\"}],\"annotations\":[]}"))!;
        vm.AcceptOpen(openNext);
        check(vm.Blocks.Count == 1 && vm.Blocks[0].Id == "b9" && vm.Annotations.Count == 0, "iade vm accept open replaces both lists");

        var search = IadeViewParser.Search(Resp("{\"hits\":[{\"document_id\":\"doc_c\",\"block_id\":\"b9\",\"name\":\"n\",\"text\":\"t\"}],\"total\":1}"))!;
        vm.AcceptHits(search.Hits);
        check(vm.Hits.Count == 1 && vm.Hits[0].DocumentId == "doc_c" && vm.Hits[0].BlockId == "b9", "iade vm accepts hits");
        vm.ClearHits();
        check(vm.Hits.Count == 0, "iade vm clear hits");
        vm.AcceptHits(search.Hits);
        vm.AcceptHits(IadeViewParser.Search(Resp("{\"hits\":[]}"))!.Hits);
        check(vm.Hits.Count == 0, "iade vm accept hits replaces");

        check(Throws<ArgumentNullException>(() => vm.AcceptDocuments(null!)), "iade vm rejects null documents");
        check(Throws<ArgumentNullException>(() => vm.AcceptOpen(null!)), "iade vm rejects null open");
        check(Throws<ArgumentNullException>(() => vm.AcceptHits(null!)), "iade vm rejects null hits");

        vm.AcceptDocuments(first.Documents);
        vm.AcceptOpen(open);
        vm.AcceptHits(search.Hits);
        vm.Clear();
        check(vm.Documents.Count == 0 && vm.Blocks.Count == 0 && vm.Annotations.Count == 0 && vm.Hits.Count == 0, "iade vm clear resets state");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        check(IadeViewParser.Documents(ErrorResp()) is null, "iade parser documents error envelope null");
        check(IadeViewParser.Open(ErrorResp()) is null, "iade parser open error envelope null");
        check(IadeViewParser.Search(ErrorResp()) is null, "iade parser search error envelope null");
        check(IadeViewParser.Stats(ErrorResp()) is null, "iade parser stats error envelope null");
        check(IadeViewParser.Import(ErrorResp()) is null, "iade parser import error envelope null");
        check(IadeViewParser.FolderImport(ErrorResp()) is null, "iade parser folderimport error envelope null");
        check(IadeViewParser.Repair(ErrorResp()) is null, "iade parser repair error envelope null");
        check(IadeViewParser.CcosImport(ErrorResp()) is null, "iade parser ccosimport error envelope null");
        check(IadeViewParser.SyncImport(ErrorResp()) is null, "iade parser syncimport error envelope null");
        check(IadeViewParser.CatalogVerify(ErrorResp()) is null, "iade parser catalogverify error envelope null");
        check(IadeViewParser.Path(ErrorResp()) is null, "iade parser path error envelope null");
        var nullResult = new CoreResponse(true, 0, null, null);
        check(IadeViewParser.Documents(nullResult) is null, "iade parser documents null result null");
        check(IadeViewParser.Open(nullResult) is null, "iade parser open null result null");
        check(IadeViewParser.Search(nullResult) is null, "iade parser search null result null");
        check(IadeViewParser.Stats(nullResult) is null, "iade parser stats null result null");
        check(IadeViewParser.Import(nullResult) is null, "iade parser import null result null");
        check(IadeViewParser.FolderImport(nullResult) is null, "iade parser folderimport null result null");
        check(IadeViewParser.Repair(nullResult) is null, "iade parser repair null result null");
        check(IadeViewParser.CcosImport(nullResult) is null, "iade parser ccosimport null result null");
        check(IadeViewParser.SyncImport(nullResult) is null, "iade parser syncimport null result null");
        check(IadeViewParser.CatalogVerify(nullResult) is null, "iade parser catalogverify null result null");
        check(IadeViewParser.Path(nullResult) is null, "iade parser path null result null");
        check(IadeViewParser.Documents(Resp("[]")) is null, "iade parser documents non-object result null");
        check(IadeViewParser.Open(Resp("\"x\"")) is null, "iade parser open non-object result null");
        check(IadeViewParser.Search(Resp("7")) is null, "iade parser search non-object result null");
        check(IadeViewParser.Stats(Resp("null")) is null, "iade parser stats non-object result null");
        check(IadeViewParser.Import(Resp("[]")) is null, "iade parser import non-object result null");
        check(IadeViewParser.FolderImport(Resp("[]")) is null, "iade parser folderimport non-object result null");
        check(IadeViewParser.Repair(Resp("[]")) is null, "iade parser repair non-object result null");
        check(IadeViewParser.CcosImport(Resp("[]")) is null, "iade parser ccosimport non-object result null");
        check(IadeViewParser.SyncImport(Resp("[]")) is null, "iade parser syncimport non-object result null");
        check(IadeViewParser.CatalogVerify(Resp("[]")) is null, "iade parser catalogverify non-object result null");
        check(IadeViewParser.Path(Resp("[]")) is null, "iade parser path non-object result null");
    }
}
