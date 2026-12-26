using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.InputLock;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：InputLockPage typed view / parser / 文档句柄 / 文案 / ViewModel 边界单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / 严格布尔判读 / as 对象 / is 数组 / ToJsonString / _lock 原样回传的读取语义。</summary>
internal static class InputLockViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            TextSemantics(check);
            LockViews(check);
            VerifyViews(check);
            SavedViews(check);
            DiffViews(check);
            DocumentBoundaries(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "InputLockViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch (InvalidOperationException) { return node.ToJsonString(); }
    }

    private static JsonObject Echo(JsonObject value) => value;

    private static void TextSemantics(Action<bool, string> check)
    {
        foreach (var json in new[] { "null", "\"hi\"", "12", "1.5", "true", "false", "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"中文\\n\"", "[\"中文\"]", "{\"k\":\"中文\"}" })
        {
            check(InputLockJson.NodeText(El(json)) == LegacyS(JsonNode.Parse(json)), "inputlock text matches legacy S: " + json);
        }
        check(InputLockJson.NodeText(null) == "", "inputlock text missing null empty");
        var parent = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"z\":null,\"arr\":[]}");
        check(InputLockJson.Text(parent, "a") == "x", "inputlock field string raw");
        check(InputLockJson.Text(parent, "n") == "3", "inputlock field number text");
        check(InputLockJson.Text(parent, "b") == "false", "inputlock field bool text");
        check(InputLockJson.Text(parent, "o") == "{\"k\":1}", "inputlock field object compact");
        check(InputLockJson.Text(parent, "z") == "", "inputlock field json null empty");
        check(InputLockJson.Text(parent, "missing") == "", "inputlock field missing empty");
        check(InputLockJson.Text(El("[]"), "a") == "", "inputlock field non-object empty");

        check(InputLockJson.IsTrue(El("{\"b\":true}"), "b"), "inputlock strict bool true");
        foreach (var json in new[] { "false", "\"true\"", "\"TRUE\"", "1", "0", "null", "{}", "[]" })
        {
            check(!InputLockJson.IsTrue(El("{\"b\":" + json + "}"), "b"), "inputlock strict bool only JSON true: " + json);
        }
        check(!InputLockJson.IsTrue(El("{}"), "b"), "inputlock strict bool missing false");

        check(InputLockJson.CompactArray(El("{\"v\":[\"a\",\"b\"]}"), "v") == "[\"a\",\"b\"]", "changed_fields compact array raw");
        check(InputLockJson.CompactArray(El("{\"v\":[{\"k\":\"中文\"}]}"), "v") == LegacyS(JsonNode.Parse("[{\"k\":\"中文\"}]")), "changed_fields array matches legacy ToJsonString");
        foreach (var json in new[] { "\"a\"", "null", "{}", "3", "true" })
        {
            check(InputLockJson.CompactArray(El("{\"v\":" + json + "}"), "v") == "", "changed_fields non-array empty: " + json);
        }
        check(InputLockJson.CompactArray(El("{}"), "v") == "", "changed_fields missing empty");
        check(InputLockJson.CompactArray(El("[]"), "v") == "", "changed_fields non-object parent empty");

        check(InputLockJson.Root(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "root missing result null");
        check(InputLockJson.Root(Resp("[]")) is null, "root array null");
        check(InputLockJson.Root(Resp("null")) is null, "root json null null");
        check(InputLockJson.Root(Resp("{\"a\":1}")) is not null, "root object present");
        check(InputLockJson.Object(parent, "o") is not null && InputLockJson.Object(parent, "a") is null, "object helper only objects");
    }

    private const string LockJson = """
        {
          "schema":"nf-input-fingerprint-lock/1",
          "id":"fp_abc",
          "lock_digest":"ld_1",
          "order_ref":"po_fpr-1",
          "order_revision":2,
          "summary":{"inputs":3,"with_digest":"2","bytes_total":1234},
          "entries":[
            {"slot":"brief","kind":"file","uri":"brief.txt","digest":"d_brief","bytes":100,"source":"brief.txt"},
            {"slot":"notes","kind":"text","uri":"notes.md","digest":"d_notes","bytes":200,"source":"inline:inputs[notes]"},
            {"slot":"sales","kind":"dataset","uri":"nf://dataset/sales_contract","digest":"d_sales","bytes":"300","source":"datasets/sales_contract.json","dataset_digest":"ds_digest_1","dataset_id":"x"},
            {"slot":"odd","kind":"weird","uri":{"a":1},"digest":["x"],"bytes":true,"source":null,"dataset_digest":7},
            "skip",
            null
          ],
          "unresolved":[]
        }
        """;

    private static void LockViews(Action<bool, string> check)
    {
        var snapshot = InputLockViewParser.Lock(Resp(LockJson));
        check(snapshot is not null, "lock parsed");
        if (snapshot is null) return;
        var v = snapshot.View;
        check(v.Id == "fp_abc" && v.LockDigest == "ld_1" && v.OrderRef == "po_fpr-1" && v.OrderRevision == "2", "lock header fields");
        check(v.Summary.Inputs == "3" && v.Summary.WithDigest == "2" && v.Summary.BytesTotal == "1234", "lock summary fields");
        check(v.Entries.Count == 4, "lock entries keeps only object entries");
        if (v.Entries.Count == 4)
        {
            var e = v.Entries[0];
            check(e.Kind == "file" && e.Slot == "brief" && e.Uri == "brief.txt" && e.Digest == "d_brief" && e.Bytes == "100" && e.Source == "brief.txt" && e.DatasetDigest == "", "lock entry file");
            var notes = v.Entries[1];
            check(notes.Kind == "text" && notes.Slot == "notes" && notes.Source == "inline:inputs[notes]", "lock entry text");
            var sales = v.Entries[2];
            check(sales.Kind == "dataset" && sales.DatasetDigest == "ds_digest_1" && sales.Slot == "sales", "lock entry dataset_digest kept");
            var odd = v.Entries[3];
            check(odd.Uri == "{\"a\":1}" && odd.Digest == "[\"x\"]" && odd.Bytes == "true" && odd.Source == "" && odd.DatasetDigest == "7", "lock entry S semantics");
        }
        Eq(check, InputLockPageText.LockHeader(v),
            "输入指纹锁 fp_abc · lock_digest=ld_1 · order=po_fpr-1@r2 · inputs=3 with_digest=2 bytes_total=1234",
            "lock header text");
        var lines = InputLockPageText.EntryLines(v);
        check(lines.Count == 4, "entry lines one per object entry");
        Eq(check, lines[0], "[file] slot=brief uri=brief.txt digest=d_brief bytes=100 source=brief.txt", "entry line file");
        Eq(check, lines[1], "[text] slot=notes uri=notes.md digest=d_notes bytes=200 source=inline:inputs[notes]", "entry line text");
        Eq(check, lines[2], "[dataset] slot=sales uri=nf://dataset/sales_contract digest=d_sales bytes=300 source=datasets/sales_contract.json dataset_digest=ds_digest_1", "entry line dataset_digest appended");
        Eq(check, lines[3], "[weird] slot=odd uri={\"a\":1} digest=[\"x\"] bytes=true source= dataset_digest=7", "entry line S semantics");

        var empty = InputLockViewParser.Lock(Resp("{\"id\":\"fp_empty\",\"summary\":{},\"entries\":[]}"));
        check(empty is not null && empty.View.Entries.Count == 0 && empty.View.Summary.Inputs == "", "empty entries and summary");
        if (empty is not null)
        {
            Eq(check, InputLockPageText.LockHeader(empty.View), "输入指纹锁 fp_empty · lock_digest= · order=@r · inputs= with_digest= bytes_total=", "empty header text");
            check(InputLockPageText.EntryLines(empty.View).Count == 0, "empty entry lines");
        }
        var noSummary = InputLockViewParser.Lock(Resp("{\"id\":\"fp_nosum\",\"entries\":{\"not\":\"array\"}}"));
        check(noSummary is not null && noSummary.View.Summary.Inputs == "" && noSummary.View.Entries.Count == 0, "missing summary and non-array entries default empty");
        var noEntries = InputLockViewParser.Lock(Resp("{\"id\":\"fp_noentries\"}"));
        check(noEntries is not null && noEntries.View.Entries.Count == 0, "missing entries empty");

        check(InputLockViewParser.Lock(Resp("[]")) is null, "lock array result null");
        check(InputLockViewParser.Lock(Resp("null")) is null, "lock json null result null");
        check(InputLockViewParser.Lock(Resp("\"x\"")) is null, "lock scalar result null");
        check(InputLockViewParser.Lock(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "lock missing result null");
    }

    private const string VerifyJson = """
        {
          "schema":"nf-input-fingerprint-verify/1",
          "ok":true,"verdict":"pass","schema_ok":true,"normalized":true,
          "digest_match":true,"id_match":true,"content_checked":true,"entries_checked":2,
          "lock_digest":"ld_1","computed_digest":"ld_1",
          "issues":[
            {"severity":"error","code":"NF-FPR-017","path":"lock_digest","message":"摘要不符","fix":"重新构建"},
            {"severity":"warn","code":"NF-FPR-020"},
            "junk", null
          ],
          "missing":[]
        }
        """;

    private static void VerifyViews(Action<bool, string> check)
    {
        var rep = InputLockViewParser.Verified(Resp(VerifyJson));
        check(rep is not null, "verify parsed");
        if (rep is null) return;
        check(rep.Ok && rep.OkText == "true" && rep.Verdict == "pass" && rep.SchemaOk == "true" && rep.Normalized == "true", "verify header truthy fields");
        check(rep.DigestMatch == "true" && rep.IdMatch == "true" && rep.ContentChecked == "true" && rep.EntriesChecked == "2", "verify match fields");
        check(rep.LockDigest == "ld_1" && rep.ComputedDigest == "ld_1", "verify digests");
        check(rep.Issues.Count == 2, "verify keeps only object issues");
        if (rep.Issues.Count == 2)
        {
            var i0 = rep.Issues[0];
            check(i0.Severity == "error" && i0.Code == "NF-FPR-017" && i0.Path == "lock_digest" && i0.Message == "摘要不符" && i0.Fix == "重新构建", "verify issue fields");
            var i1 = rep.Issues[1];
            check(i1.Severity == "warn" && i1.Code == "NF-FPR-020" && i1.Path == "" && i1.Message == "" && i1.Fix == "", "verify issue missing fields empty");
        }
        Eq(check, InputLockPageText.VerifyReport(rep),
            "ok=true verdict=pass schema_ok=true normalized=true digest_match=true id_match=true content_checked=true entries_checked=2\n" +
            "lock_digest=ld_1 computed_digest=ld_1\n" +
            "[error] NF-FPR-017 lock_digest · 摘要不符 · 修复：重新构建\n" +
            "[warn] NF-FPR-020  ·  · 修复：",
            "verify report text");

        var fail = InputLockViewParser.Verified(Resp("{\"ok\":false,\"verdict\":\"fail\",\"entries_checked\":0,\"issues\":[{\"severity\":\"error\",\"code\":\"NF-FPR-007\",\"path\":\"entries[brief].digest\",\"message\":\"内容不符\",\"fix\":\"重算\"}]}"));
        check(fail is not null && !fail.Ok && fail.OkText == "false", "verify ok false parsed");
        if (fail is not null)
            Eq(check, InputLockPageText.VerifyReport(fail),
                "ok=false verdict=fail schema_ok= normalized= digest_match= id_match= content_checked= entries_checked=0\n" +
                "lock_digest= computed_digest=\n" +
                "[error] NF-FPR-007 entries[brief].digest · 内容不符 · 修复：重算",
                "verify fail text");

        foreach (var json in new[] { "\"true\"", "\"TRUE\"", "1", "0", "null", "{}", "[]" })
        {
            var odd = InputLockViewParser.Verified(Resp("{\"ok\":" + json + ",\"verdict\":\"pass\"}"));
            check(odd is not null && !odd.Ok, "verify ok strict bool only JSON true: " + json);
        }
        var stringTrue = InputLockViewParser.Verified(Resp("{\"ok\":\"true\",\"verdict\":\"pass\",\"issues\":[]}"));
        check(stringTrue is not null && !stringTrue.Ok && stringTrue.OkText == "true", "verify string true keeps text but not ok");
        if (stringTrue is not null)
            Eq(check, InputLockPageText.VerifyReport(stringTrue),
                "ok=true verdict=pass schema_ok= normalized= digest_match= id_match= content_checked= entries_checked=\n" +
                "lock_digest= computed_digest=",
                "verify string true display text");
        var numberOdd = InputLockViewParser.Verified(Resp("{\"ok\":1}"));
        check(numberOdd is not null && !numberOdd.Ok && numberOdd.OkText == "1", "verify non-string ok keeps S text");
        check(InputLockViewParser.Verified(Resp("{\"issues\":{},\"ok\":true}")) is not null, "verify non-array issues tolerated");
        var nonArray = InputLockViewParser.Verified(Resp("{\"issues\":{},\"ok\":true}"));
        check(nonArray is not null && nonArray.Issues.Count == 0, "verify non-array issues empty");
        check(InputLockViewParser.Verified(Resp("[]")) is null, "verify array result null");
        check(InputLockViewParser.Verified(Resp("null")) is null, "verify json null result null");
        check(InputLockViewParser.Verified(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "verify missing result null");
    }

    private static void SavedViews(Action<bool, string> check)
    {
        var saved = InputLockViewParser.Saved(Resp("{\"lock_path\":\"input-locks/po_fpr-1/ld_1.json\",\"head_path\":\"input-locks/po_fpr-1/head.json\",\"already\":false,\"by\":\"studio\",\"reason\":\"锁输入\"}"));
        check(saved is not null, "save parsed");
        if (saved is null) return;
        check(saved.LockPath == "input-locks/po_fpr-1/ld_1.json" && saved.HeadPath == "input-locks/po_fpr-1/head.json", "save paths");
        check(saved.Already == "false" && saved.By == "studio" && saved.Reason == "锁输入", "save receipt fields");
        Eq(check, InputLockPageText.SaveStatus(saved),
            "已保存输入指纹锁：lock_path=input-locks/po_fpr-1/ld_1.json head=input-locks/po_fpr-1/head.json already=false by=studio reason=锁输入",
            "save status text");
        var empty = InputLockViewParser.Saved(Resp("{}"));
        check(empty is not null && empty.LockPath == "" && empty.Already == "" && empty.Reason == "", "save missing fields empty");
        if (empty is not null)
            Eq(check, InputLockPageText.SaveStatus(empty), "已保存输入指纹锁：lock_path= head= already= by= reason=", "save empty status text");
        check(InputLockViewParser.Saved(Resp("[]")) is null, "save array result null");
        check(InputLockViewParser.Saved(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "save missing result null");
    }

    private const string DiffJson = """
        {
          "schema":"nf-input-fingerprint-diff/1",
          "summary":{"total":4,"added":1,"removed":1,"changed":1,"equal":1},
          "diff_digest":"dd_1",
          "changes":[
            {"slot":"new","state":"added","old_digest":null,"old_bytes":0,"new_digest":"dn","new_bytes":12,"old_entry":null,"new_entry":{"slot":"new"}},
            {"slot":"gone","state":"removed","old_digest":"dg","old_bytes":"9","new_digest":null,"new_bytes":null},
            {"slot":"brief","state":"changed","old_digest":"d1","old_bytes":5,"new_digest":"d2","new_bytes":6,"changed_fields":["digest","bytes"]},
            {"slot":"same","state":"equal","old_digest":"ds","old_bytes":10,"new_digest":"ds","new_bytes":10,"changed_fields":["should-not-print"]},
            {"slot":"mixed","state":"Changed","old_digest":"o","old_bytes":1,"new_digest":"n","new_bytes":2,"changed_fields":{"not":"array"}},
            "junk", 7, null
          ]
        }
        """;

    private static void DiffViews(Action<bool, string> check)
    {
        // Mixed-case state flows through InputLockPageText.DiffChangeLine's ToUpperInvariant (e.g. "Changed" -> "[CHANGED]").
        var diff = InputLockViewParser.Diff(Resp(DiffJson));
        check(diff is not null, "diff parsed");
        if (diff is null) return;
        check(diff.Summary.Total == "4" && diff.Summary.Added == "1" && diff.Summary.Removed == "1" && diff.Summary.Changed == "1" && diff.Summary.Equal == "1", "diff summary fields");
        check(diff.DiffDigest == "dd_1", "diff digest field");
        check(diff.Changes.Count == 5, "diff keeps only object changes");
        if (diff.Changes.Count == 5)
        {
            var added = diff.Changes[0];
            check(added.State == "added" && added.Slot == "new" && added.OldDigest == "" && added.OldBytes == "0" && added.NewDigest == "dn" && added.NewBytes == "12" && added.ChangedFields == "", "diff added change");
            var removed = diff.Changes[1];
            check(removed.State == "removed" && removed.OldDigest == "dg" && removed.OldBytes == "9" && removed.NewDigest == "" && removed.NewBytes == "", "diff removed change");
            var changed = diff.Changes[2];
            check(changed.State == "changed" && changed.ChangedFields == "[\"digest\",\"bytes\"]", "diff changed_fields compact array");
            var equal = diff.Changes[3];
            check(equal.State == "equal" && equal.ChangedFields == "[\"should-not-print\"]", "diff equal still carries raw changed_fields view");
            var mixed = diff.Changes[4];
            check(mixed.State == "Changed" && mixed.ChangedFields == "", "diff non-array changed_fields empty view");
        }
        Eq(check, InputLockPageText.DiffSummary(diff),
            "summary total=4 added=1 removed=1 changed=1 equal=1 · diff_digest=dd_1", "diff summary text");
        var lines = InputLockPageText.DiffChangeLines(diff);
        check(lines.Count == 5, "diff one line per object change");
        Eq(check, lines[0], "[ADDED] slot=new old_digest= (0B) → new_digest=dn (12B)", "diff added line");
        Eq(check, lines[1], "[REMOVED] slot=gone old_digest=dg (9B) → new_digest= (B)", "diff removed line");
        Eq(check, lines[2], "[CHANGED] slot=brief old_digest=d1 (5B) → new_digest=d2 (6B) changed_fields=[\"digest\",\"bytes\"]", "diff changed line");
        Eq(check, lines[3], "[EQUAL] slot=same old_digest=ds (10B) → new_digest=ds (10B)", "diff equal line omits changed_fields");
        Eq(check, lines[4], "[CHANGED] slot=mixed old_digest=o (1B) → new_digest=n (2B) changed_fields=", "diff CHANGED non-array changed_fields blank suffix");

        var noSummary = InputLockViewParser.Diff(Resp("{\"diff_digest\":\"dd_2\",\"changes\":[]}"));
        check(noSummary is not null && noSummary.Summary.Total == "" && noSummary.Changes.Count == 0, "diff missing summary default empty");
        if (noSummary is not null)
            Eq(check, InputLockPageText.DiffSummary(noSummary), "summary total= added= removed= changed= equal= · diff_digest=dd_2", "diff missing summary text");
        var noChanges = InputLockViewParser.Diff(Resp("{\"summary\":{\"total\":0},\"changes\":{}}"));
        check(noChanges is not null && noChanges.Changes.Count == 0, "diff non-array changes empty");
        check(InputLockViewParser.Diff(Resp("[]")) is null, "diff array result null");
        check(InputLockViewParser.Diff(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "diff missing result null");
    }

    private static void DocumentBoundaries(Action<bool, string> check)
    {
        var res = CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":{\"id\":\"fp_doc\",\"lock_digest\":\"ld_doc\",\"entries\":[{\"slot\":\"brief\",\"bytes\":12}],\"flag\":true,\"note\":null}}");
        var doc = InputLockDocument.From(res);
        check(doc is not null, "document from object result");
        if (doc is not null)
        {
            JsonObject passthrough = doc;
            check(ReferenceEquals(passthrough, res.Result), "document keeps the exact core result object reference");
            check(ReferenceEquals(Echo(doc), res.Result), "implicit conversion works for service argument");
            Eq(check, passthrough["entries"]?.ToJsonString() ?? "", "[{\"slot\":\"brief\",\"bytes\":12}]", "document preserves untouched nested entries");
            check(passthrough["flag"]?.GetValue<bool>() == true && passthrough["note"] is null, "document preserves flag/null values");
        }
        check(InputLockDocument.From(Resp("[]")) is null, "document from array null");
        check(InputLockDocument.From(Resp("null")) is null, "document from json null null");
        check(InputLockDocument.From(Resp("\"x\"")) is null, "document from scalar null");
        check(InputLockDocument.From(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "document missing result null");

        var root = Path.Combine(AppContext.BaseDirectory, "inputlock-doc-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            check(InputLockDocument.LoadFile("") is null, "LoadFile empty path null");
            check(InputLockDocument.LoadFile("   ") is null, "LoadFile blank path null");
            check(InputLockDocument.LoadFile(Path.Combine(root, "missing.json")) is null, "LoadFile missing file null");
            var file = Path.Combine(root, "lock.json");
            File.WriteAllText(file, "{\"id\":\"fp_file\",\"lock_digest\":\"ld_file\",\"n\":2}");
            var loaded = InputLockDocument.LoadFile("  " + file + "  ");
            check(loaded is not null, "LoadFile trims path and parses object");
            if (loaded is not null)
            {
                JsonObject fromFile = loaded;
                check(fromFile["id"]?.GetValue<string>() == "fp_file" && fromFile["lock_digest"]?.GetValue<string>() == "ld_file", "LoadFile document fields");
                check(fromFile["n"]?.GetValue<int>() == 2, "LoadFile keeps number value");
            }
            var runDir = Path.Combine(root, "runA");
            Directory.CreateDirectory(runDir);
            File.WriteAllText(Path.Combine(runDir, "input-lock.json"), "{\"id\":\"fp_run\"}");
            var runDoc = InputLockDocument.LoadFile(runDir);
            check(runDoc is not null, "LoadFile directory resolves input-lock.json");
            if (runDoc is not null)
            {
                JsonObject fromRunDir = runDoc;
                check(fromRunDir["id"]?.GetValue<string>() == "fp_run", "LoadFile directory document content");
            }
            var emptyDir = Path.Combine(root, "empty");
            Directory.CreateDirectory(emptyDir);
            check(InputLockDocument.LoadFile(emptyDir) is null, "LoadFile directory without input-lock.json null");
            var nonObject = Path.Combine(root, "nonobject.json");
            foreach (var json in new[] { "[1,2]", "null", "12", "\"x\"", "true" })
            {
                File.WriteAllText(nonObject, json);
                check(InputLockDocument.LoadFile(nonObject) is null, "LoadFile non-object null: " + json);
            }
            var badFile = Path.Combine(root, "bad.json");
            File.WriteAllText(badFile, "{bad");
            string? legacyMessage = null;
            try { _ = JsonNode.Parse(File.ReadAllText(badFile)) as JsonObject; }
            catch (Exception ex) { legacyMessage = ex.Message; }
            string? newMessage = null;
            try { _ = InputLockDocument.LoadFile(badFile); }
            catch (Exception ex) { newMessage = ex.Message; }
            check(legacyMessage is not null && newMessage == legacyMessage, "LoadFile invalid JSON surfaces the same exception message as legacy JsonNode.Parse");
        }
        finally
        {
            try { Directory.Delete(root, true); } catch { }
        }
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new InputLockPageViewModel();
        check(vm.Current is null && !vm.HasLock, "vm initially empty");
        var snapshot = InputLockViewParser.Lock(Resp(LockJson));
        check(snapshot is not null, "lock parsed for vm");
        if (snapshot is null) return;
        vm.AcceptLock(snapshot);
        check(ReferenceEquals(vm.Current, snapshot) && vm.HasLock, "vm accepts snapshot");
        check(vm.Current is not null && vm.Current.View.Id == "fp_abc" && vm.Current.View.LockDigest == "ld_1", "vm exposes current typed view");
        check(vm.Current is not null && ReferenceEquals(vm.Current.Document, snapshot.Document), "vm keeps document handle for save/verify");
        vm.Clear();
        check(vm.Current is null && !vm.HasLock, "vm clear resets current lock");
        var threw = false;
        try { vm.AcceptLock(null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "vm rejects null snapshot");
    }
}
