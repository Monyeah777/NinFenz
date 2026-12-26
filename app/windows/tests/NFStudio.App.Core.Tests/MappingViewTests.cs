using System.Text.Json;
using NFStudio.App.Core.Domain.Mapping;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：MappingPage typed view / parser / 文案 / 请求边界 / ViewModel 单测（不依赖 core/UI）。</summary>
internal static class MappingViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            ListAndText(check);
            ShowAndText(check);
            ValidateSave(check);
            PreviewAndText(check);
            ArchiveAndOrderView(check);
            PayloadBoundary(check);
            JsonHelperAndEdgeCases(check);
            ViewModelShape(check);
        }
        catch (Exception ex)
        {
            check(false, "MappingViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson, bool ok = true) =>
        CoreResponse.Parse("{\"ok\":" + (ok ? "true" : "false") + ",\"exit\":0,\"result\":" + resultJson + "}");

    private static JsonElement El(string json) => JsonDocument.Parse(json).RootElement.Clone();

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string ListJson = """
        {
          "count": 4,
          "mappings": [
            {"id": "map_sales_zh", "version": 2, "name": "销售中文表头预设", "contract_id": "sales_contract",
             "format": "csv", "extra_columns": "error", "column_count": 3,
             "mapping_digest": "0123456789abcdef0123456789abcdef",
             "versions": [{"version": 1, "mapping_digest": "aa"}, {"version": 2, "mapping_digest": "bb"}, "junk"]},
            "junk",
            {"id": "map_x", "version": null, "versions": "not-array"}
          ]
        }
        """;

    private const string ShowJson = """
        {
          "found": true, "mapping_id": "map_sales_zh", "mapping_version": 2,
          "mapping_name": "销售中文表头预设", "digest_ok": true,
          "contract_id": "sales_contract", "contract_version": "1.0.0", "contract_digest": "cd",
          "format": "csv", "extra_columns": "error", "path": "input-mappings/map_sales_zh@2.json",
          "mapping_digest": "0123456789abcdef0123456789abcdef",
          "mapping_columns": [
            {"source": "订单编号", "target": "order_id", "type": "string", "required": true},
            {"source": "地区", "target": "region", "type": null, "required": "true"},
            "junk"
          ],
          "versions": [
            {"version": 1, "mapping_digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
            {"version": 2, "mapping_digest": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"},
            "junk"
          ],
          "mapping": {"schema": "nf-input-mapping/1", "id": "map_sales_zh", "name": "Sales Preset",
            "version": 2, "columns": [{"source": "s", "target": "t"}]},
          "issues": [
            {"code": "NF-MAP-101", "path": "$.columns[0].source", "source_column": "订单编号",
             "target_column": "order_id", "message": "m", "fix": "f", "suggestion": "s"},
            "junk",
            {"code": "X"}
          ],
          "available_ids": ["map_sales_zh", "map_a"]
        }
        """;

    private const string ValidateJson = """
        {"valid": true, "mapping_digest": "md", "contract_digest": "cd",
         "issues": [{"code": "NF-MAP-101", "path": "p", "message": "m", "fix": "f"}]}
        """;

    private const string SaveJson = """
        {"mapping_id": "map_sales_zh", "mapping_version": 2, "already": false,
         "mapping_digest": "md", "issues": []}
        """;

    private const string PreviewJson = """
        {
          "action": "preview", "ok": true, "valid": true,
          "mapping_id": "map_sales_zh", "mapping_version": 1, "mapping_source": "explicit",
          "mapping_digest": "md", "mapping_overridden": true,
          "source_header_digest": "shd", "dataset_digest": "dd", "rows_digest": "rd",
          "contract_id": "sales_contract", "contract_version": "1.0.0", "format": "csv",
          "extra_columns": "error", "row_count": 3, "id": "ds_sales_0123",
          "default_mapping": {"id": "map_default", "version": 2},
          "mapping_columns": [{"source": "a", "target": "order_id", "type": "string", "required": true}, "junk"],
          "extras_ignored": ["note", "x"],
          "issues": [{"code": "c", "path": "p", "message": "m", "fix": "f"}]
        }
        """;

    private const string ArchiveJson = """
        {"mapping_id": "map_sales_zh", "mapping_version": 1, "already": false, "mapping_digest": "md",
         "slot": "sales",
         "archive": {"dataset_id": "ds_1", "source_header_digest": "shd"},
         "order": {"id": "po_1", "revision": 2, "state": "draft", "inputs": [{"slot": "sales"}],
                   "input_mappings": [{"slot": "sales"}]},
         "issues": []}
        """;

    private const string OrderViewJson = """
        {
          "order_id": "po_1", "order_revision": 2, "order_state": "draft", "count": 2,
          "legacy_without_mapping": false, "valid": false,
          "entries": [
            {"slot": "sales", "mapping_id": "map_sales_zh", "mapping_version": 1, "state": "ok",
             "mapping_digest": "md", "digest_ok": true, "dataset_id": "ds_1",
             "mapping_columns": [{"source": "订单编号", "target": "order_id", "type": "string", "required": true},
                                {"source": "地区", "target": "region"}, "junk"]},
            "junk",
            {"slot": null, "mapping_id": "m2", "mapping_version": 1, "state": "tampered",
             "digest_ok": "true", "mapping_columns": []}
          ],
          "slots_without_mapping": ["sales2", "other"],
          "issues": [{"code": "NF-MAP-108", "path": "$.input_mappings[0].mapping_digest", "message": "m", "fix": "f"}]
        }
        """;

    private static void ListAndText(Action<bool, string> check)
    {
        var v = MappingParser.List(Resp(ListJson));
        check(v is not null, "list parses");
        if (v is not null)
        {
            check(v.Count == 3, "list Count is raw array length (incl junk)");
            check(v.Rows.Count == 2, "list rows skip non-object entries");
            Eq(check, MappingText.ListRow(v.Rows[0]),
                "map_sales_zh@2 · 销售中文表头预设 · contract=sales_contract · format=csv · extra=error · columns=3" +
                " · digest=0123456789abcdef… · versions=3", "list row copy + short digest + raw versions count");
            Eq(check, MappingText.ListRow(v.Rows[1]),
                "map_x@ ·  · contract= · format= · extra= · columns= · digest= · versions=0", "list row defaults");
            Eq(check, MappingText.ListStatus(v.Count), "映射预设列表：count=3（只读）", "list status copy");
        }
        check(MappingParser.List(Resp("{\"mappings\": {}}")) is null, "mappings non-array -> null (old else Err branch)");
        check(MappingParser.List(Resp("{}")) is null, "mappings missing -> null");
        Eq(check, MappingText.ShortDigest(null), "", "short digest null");
        Eq(check, MappingText.ShortDigest("0123456789abcdef"), "0123456789abcdef", "short digest exactly 16");
        Eq(check, MappingText.ShortDigest("0123456789abcdefX"), "0123456789abcdef…", "short digest 17 truncates");
    }

    private static void ShowAndText(Action<bool, string> check)
    {
        var v = MappingParser.Show(Resp(ShowJson));
        check(v is not null, "show parses");
        if (v is not null)
        {
            check(v.Found && v.DigestOk, "show found + digest_ok");
            Eq(check, v.MappingId, "map_sales_zh", "show mapping id");
            Eq(check, v.MappingVersion, "2", "show version text");
            Eq(check, v.MappingDigest, "0123456789abcdef0123456789abcdef", "show mapping digest");
            check(v.MappingColumns is { Count: 2 }, "show columns skip non-object entries");
            check(v.MappingColumns is not null && v.MappingColumns[0].Required, "show required JSON true");
            check(v.MappingColumns is not null && !v.MappingColumns[1].Required, "show required string \"true\" is false (strict local Truth)");
            check(v.Versions is { Count: 2 }, "show versions skip non-object entries");
            Eq(check, v.MappingJson ?? "NULL",
                "{\"schema\":\"nf-input-mapping/1\",\"id\":\"map_sales_zh\",\"name\":\"Sales Preset\",\"version\":2,\"columns\":[{\"source\":\"s\",\"target\":\"t\"}]}",
                "show mapping doc compact text (order preserved)");
            Eq(check, v.AvailableIds, "[\"map_sales_zh\",\"map_a\"]", "show available ids compact");
            check(v.Issues.Count == 2, "show issues skip non-object entries");
            Eq(check, MappingText.IssueLine(v.Issues[0]),
                "[NF-MAP-101] $.columns[0].source [source=订单编号 → target=order_id] : m → 修复：f · 建议：s",
                "issue line with source/target/suggestion");
            Eq(check, MappingText.IssueLine(v.Issues[1]), "[X]  :  → 修复：", "issue line defaults");
            Eq(check, MappingText.ShowDetail(v),
                "预设 map_sales_zh@2 · 销售中文表头预设 · digest_ok=True\n" +
                "contract=sales_contract@1.0.0 · contract_digest=cd\n" +
                "format=csv · extra_columns=error · path=input-mappings/map_sales_zh@2.json\n" +
                "source→target 表：\n" +
                "  订单编号 → order_id (string, required)\n" +
                "  地区 → region ()\n" +
                "versions: v1(aaaaaaaaaaaaaaaa…), v2(bbbbbbbbbbbbbbbb…)", "show detail copy");
            Eq(check, MappingText.ShowDigest(v),
                "mapping_digest=0123456789abcdef0123456789abcdef · contract_digest=cd", "show digest copy");
        }

        var nf = MappingParser.Show(Resp("{\"found\": false, \"available_ids\": [\"map_a\", \"map_b\"]}"));
        check(nf is not null && !nf.Found, "not-found show still parses typed view");
        if (nf is not null)
            Eq(check, MappingText.NotFound("map_missing", nf), "未找到预设 map_missing；已有=[\"map_a\",\"map_b\"]", "not-found copy keeps available ids");
        var nfMissing = MappingParser.Show(Resp("{\"found\": false}"));
        if (nfMissing is not null)
            Eq(check, MappingText.NotFound("map_x", nfMissing), "未找到预设 map_x；已有=[]", "not-found available_ids fallback []");
        var nfNull = MappingParser.Show(Resp("{\"found\": false, \"available_ids\": null}"));
        if (nfNull is not null)
            Eq(check, nfNull.AvailableIds, "[]", "not-found available_ids JSON null fallback []");
        var stringFound = MappingParser.Show(Resp("{\"found\": \"true\"}"));
        check(stringFound is not null && !stringFound.Found, "show found string \"true\" is not true (strict local Truth)");
        var minimal = MappingParser.Show(Resp("{}"));
        check(minimal is not null && minimal.MappingColumns is null && minimal.Versions is null && minimal.MappingJson is null,
            "show non-array columns/versions are absent; missing mapping leaves draft box untouched");
        if (minimal is not null)
        {
            Eq(check, MappingText.ShowDetail(minimal),
                "预设 @ ·  · digest_ok=False\ncontract=@ · contract_digest=\nformat= · extra_columns= · path=\nsource→target 表：",
                "minimal show detail copy (no versions line when non-array)");
        }
        var emptyArrays = MappingParser.Show(Resp("{\"found\": true, \"mapping_columns\": [], \"versions\": []}"));
        if (emptyArrays is not null)
        {
            check(emptyArrays.MappingColumns is { Count: 0 } && emptyArrays.Versions is { Count: 0 }, "empty arrays are present lists");
            Eq(check, MappingText.ShowDetail(emptyArrays),
                "预设 @ ·  · digest_ok=False\ncontract=@ · contract_digest=\nformat= · extra_columns= · path=\nsource→target 表：\nversions: ",
                "empty versions array still adds versions line");
        }
    }

    private static void ValidateSave(Action<bool, string> check)
    {
        var v = MappingParser.Validate(Resp(ValidateJson));
        check(v is not null, "validate parses");
        if (v is not null)
        {
            check(v.Valid, "validate valid");
            check(v.Issues.Count == 1, "validate issues parsed");
            Eq(check, MappingText.ValidateDigest(v), "valid=True · mapping_digest=md · contract_digest=cd", "validate digest copy");
            Eq(check, MappingText.ValidateStatus(v), "校验映射：通过（target 属于契约/required 全映射/唯一）", "validate pass status");
        }
        var invalid = MappingParser.Validate(Resp("{\"valid\": false, \"issues\": [{\"code\": \"NF-MAP-101\"}]}"));
        check(invalid is not null && !invalid.Valid && invalid.Issues.Count == 1, "validate invalid still parses issues");
        if (invalid is not null)
        {
            Eq(check, invalid.MappingDigest, "", "validate missing digest empty");
            Eq(check, MappingText.ValidateDigest(invalid), "valid=False · mapping_digest= · contract_digest=", "validate invalid digest copy");
            Eq(check, MappingText.ValidateStatus(invalid), "校验映射：未通过，见问题列表", "validate fail status");
        }
        var stringValid = MappingParser.Validate(Resp("{\"valid\": \"true\"}"));
        check(stringValid is not null && !stringValid.Valid, "validate string \"true\" is false (strict local Truth)");

        var s = MappingParser.Save(Resp(SaveJson));
        check(s is not null, "save parses when ok + object result");
        if (s is not null)
        {
            Eq(check, MappingText.SaveDigest(s), "saved=map_sales_zh@2 · already=False · mapping_digest=md", "save digest copy");
        }
        var already = MappingParser.Save(Resp("{\"mapping_id\": \"m\", \"mapping_version\": 1, \"already\": true}"));
        if (already is not null)
            Eq(check, MappingText.SaveDigest(already), "saved=m@1 · already=True · mapping_digest=", "save already copy");
        check(MappingParser.Save(Resp(SaveJson, ok: false)) is null, "save ok=false -> null (old rejection branch)");
        check(MappingParser.Save(Resp("[]")) is null, "save non-object result -> null");
        var saveIssues = MappingParser.Issues(Resp("{\"issues\": [{\"code\": \"NF-MAP-101\", \"path\": \"p\", \"message\": \"m\", \"fix\": \"f\"}]}"));
        check(saveIssues.Count == 1 && saveIssues[0].Code == "NF-MAP-101", "error branch issues parse from any object result");
        check(MappingParser.Issues(Resp("[]")).Count == 0, "issues for non-object result empty");
        check(MappingParser.Issues(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")).Count == 0, "issues for missing result empty");
    }

    private static void PreviewAndText(Action<bool, string> check)
    {
        var p = MappingParser.Preview(Resp(PreviewJson));
        check(p is not null, "preview parses");
        if (p is not null)
        {
            Eq(check, p.DefaultMapping, "{\"id\":\"map_default\",\"version\":2}", "default_mapping compact text");
            Eq(check, p.DatasetId, "ds_sales_0123", "dataset id from result id");
            Eq(check, p.RowCount, "3", "row_count text");
            check(p.MappingColumns is { Count: 1 } && p.MappingColumns[0].Required, "preview columns parsed");
            check(p.HasExtrasIgnoredArray && p.ExtrasIgnored == "[\"note\",\"x\"]", "extras_ignored array text");
            Eq(check, MappingText.PreviewDigest(p),
                "mapping_digest=md · mapping_source=explicit · overridden=True · source_header_digest=shd · dataset_digest=dd · rows_digest=rd",
                "preview digest copy");
            Eq(check, MappingText.PreviewOutput(p),
                "action=preview · ok=True · mapping=map_sales_zh@1 (explicit) · default={\"id\":\"map_default\",\"version\":2}\n" +
                "contract=sales_contract@1.0.0 · format=csv · extra_columns=error · rows=3 · dataset_id=ds_sales_0123\n" +
                "  a → order_id (string, required)\n" +
                "extras_ignored=[\"note\",\"x\"]", "preview output copy");
            Eq(check, MappingText.PreviewStatus(p), "映射结果有效（V6-22 校验通过）", "preview valid status copy");
            Eq(check, MappingText.IssueLine(p.Issues[0]), "[c] p : m → 修复：f", "preview issue line without columns");
        }
        var sparse = MappingParser.Preview(Resp("{\"valid\": false}"));
        check(sparse is not null && !sparse.Valid, "preview invalid parses");
        if (sparse is not null)
        {
            Eq(check, sparse.DefaultMapping, "null", "default_mapping missing fallback null");
            check(!sparse.HasExtrasIgnoredArray && sparse.ExtrasIgnored == "", "missing extras_ignored omits line");
            Eq(check, MappingText.PreviewOutput(sparse),
                "action= · ok=False · mapping=@ () · default=null\n" +
                "contract=@ · format= · extra_columns= · rows= · dataset_id=", "minimal preview output copy");
            Eq(check, MappingText.PreviewStatus(sparse), "映射结果无效/错列，见问题列表（不落盘）", "preview invalid status copy");
        }
        var nullDefault = MappingParser.Preview(Resp("{\"default_mapping\": null, \"extras_ignored\": []}"));
        if (nullDefault is not null)
        {
            Eq(check, nullDefault.DefaultMapping, "null", "default_mapping JSON null fallback null");
            check(nullDefault.HasExtrasIgnoredArray && nullDefault.ExtrasIgnored == "[]", "empty extras_ignored array still adds line");
            Eq(check, MappingText.PreviewOutput(nullDefault),
                "action= · ok=False · mapping=@ () · default=null\n" +
                "contract=@ · format= · extra_columns= · rows= · dataset_id=\n" +
                "extras_ignored=[]", "empty extras array line copy");
        }
        var nonArrayExtras = MappingParser.Preview(Resp("{\"extras_ignored\": \"x\", \"mapping_columns\": {\"s\": 1}}"));
        if (nonArrayExtras is not null)
        {
            check(!nonArrayExtras.HasExtrasIgnoredArray && nonArrayExtras.MappingColumns is null, "non-array extras/columns omitted");
            check(!MappingText.PreviewOutput(nonArrayExtras).Contains("extras_ignored="), "non-array extras_ignored not rendered");
        }
        var stringValid = MappingParser.Preview(Resp("{\"valid\": \"true\", \"ok\": \"true\"}"));
        check(stringValid is not null && !stringValid.Valid && !stringValid.Ok, "preview string \"true\" is false (strict local Truth)");
        check(MappingParser.Preview(Resp("[]")) is null, "preview non-object result -> null");
    }

    private static void ArchiveAndOrderView(Action<bool, string> check)
    {
        var a = MappingParser.Archive(Resp(ArchiveJson));
        check(a is not null, "archive parses when ok + object result + order object");
        if (a is not null)
        {
            Eq(check, MappingText.ArchiveDigest(a), "archived map_sales_zh@1 · already=False · mapping_digest=md", "archive digest copy");
            Eq(check, MappingText.ArchiveOrderText(a),
                "archive: slot=sales · mapping_digest=md · dataset_id=ds_1 · source_header_digest=shd", "archive order text copy");
            check(a.UpdatedOrderJson.Contains("\n") && a.UpdatedOrderJson.Contains("  \"id\": \"po_1\"") && a.UpdatedOrderJson.Contains("  \"state\": \"draft\""),
                "archive updated order is indented JSON with untouched fields");
            using var doc = JsonDocument.Parse(a.UpdatedOrderJson);
            check(doc.RootElement.GetProperty("inputs").GetArrayLength() == 1 &&
                  doc.RootElement.GetProperty("input_mappings").GetArrayLength() == 1 &&
                  doc.RootElement.GetProperty("revision").GetInt32() == 2, "archive updated order roundtrips complete order");
        }
        var noArchive = MappingParser.Archive(Resp("{\"mapping_id\": \"m\", \"order\": {\"id\": \"po_1\"}}"));
        check(noArchive is not null && noArchive.DatasetId == "" && noArchive.SourceHeaderDigest == "", "archive missing archive object yields empty digest fields");
        check(MappingParser.Archive(Resp(ArchiveJson, ok: false)) is null, "archive ok=false -> null");
        check(MappingParser.Archive(Resp("{\"mapping_id\": \"m\"}")) is null, "archive without order object -> null (old else Err branch)");
        check(MappingParser.Archive(Resp("{\"order\": []}")) is null, "archive order non-object -> null");
        check(MappingParser.Archive(Resp("[]")) is null, "archive non-object result -> null");

        var o = MappingParser.OrderView(Resp(OrderViewJson));
        check(o is not null, "order-view parses");
        if (o is not null)
        {
            Eq(check, o.OrderId, "po_1", "order id");
            Eq(check, o.Count, "2", "order count text");
            check(!o.LegacyWithoutMapping && !o.Valid, "order bool flags");
            check(o.Entries.Count == 2, "order entries skip non-object entries");
            if (o.Entries.Count == 2)
            {
                check(o.Entries[0].DigestOk && o.Entries[0].HasColumnsArray && o.Entries[0].Columns.Count == 2, "order entry columns parsed");
                check(!o.Entries[1].DigestOk, "order entry digest_ok string \"true\" is false (strict local Truth)");
                check(o.Entries[1].HasColumnsArray && o.Entries[1].Columns.Count == 0, "order entry empty columns array is present");
            }
            check(o.HasSlotsWithoutMapping && o.SlotsWithoutMapping == "[\"sales2\",\"other\"]", "slots_without_mapping compact text");
            Eq(check, MappingText.OrderViewOutput(o),
                "order=po_1 · revision=2 · state=draft · count=2 · legacy_without_mapping=False\n" +
                "  slot=sales · map_sales_zh@1 · state=ok · mapping_digest=md · digest_ok=True · dataset_id=ds_1\n" +
                "    订单编号→order_id; 地区→region\n" +
                "  slot= · m2@1 · state=tampered · mapping_digest= · digest_ok=False · dataset_id=\n" +
                "    \n" +
                "slots_without_mapping=[\"sales2\",\"other\"]", "order-view output copy");
            Eq(check, MappingText.OrderViewStatus(o), "订单档案复核失败，见问题列表", "order-view invalid status copy");
        }
        var pass = MappingParser.OrderView(Resp("{\"valid\": true, \"entries\": [], \"slots_without_mapping\": []}"));
        check(pass is not null, "minimal order-view parses");
        if (pass is not null)
        {
            check(!pass.HasSlotsWithoutMapping && pass.Entries.Count == 0, "empty slots_without_mapping does not add line");
            Eq(check, MappingText.OrderViewOutput(pass),
                "order= · revision= · state= · count= · legacy_without_mapping=False", "minimal order-view output copy");
            Eq(check, MappingText.OrderViewStatus(pass), "订单档案映射快照复核通过（旧单旧 digest 可复算）", "order-view valid status copy");
        }
        var entryNoColumns = MappingParser.OrderView(Resp("{\"entries\": [{\"slot\": \"sales\"}]}"));
        check(entryNoColumns is not null && entryNoColumns.Entries.Count == 1 && !entryNoColumns.Entries[0].HasColumnsArray,
            "entry without mapping_columns has no column line flag");
        check(MappingParser.OrderView(Resp("[]")) is null, "order-view non-object result -> null");
    }

    private static void PayloadBoundary(Action<bool, string> check)
    {
        var draft = MappingDraftPayload.Parse("{\"id\": \"m\", \"columns\": []}", out var derr);
        check(draft is not null && derr == "", "draft object parses");
        if (draft is not null)
            Eq(check, draft.Value["id"]?.GetValue<string>() ?? "", "m", "draft payload preserves original object");
        check(MappingDraftPayload.Parse("[]", out var aerr) is null && aerr == "mapping 草稿必须是 JSON object", "draft array keeps old error copy");
        check(MappingDraftPayload.Parse("null", out var nerr) is null && nerr == "mapping 草稿必须是 JSON object", "draft null keeps old error copy");
        check(MappingDraftPayload.Parse("\"x\"", out var serr) is null && serr == "mapping 草稿必须是 JSON object", "draft string keeps old error copy");
        check(MappingDraftPayload.Parse("{bad", out var perr) is null && perr.StartsWith("mapping JSON 解析失败：", StringComparison.Ordinal), "draft parse error keeps old prefix + exception message");
        check(MappingDraftPayload.Parse("", out var eerr) is null && eerr.StartsWith("mapping JSON 解析失败：", StringComparison.Ordinal), "draft empty text parse error");
        check(MappingDraftPayload.Parse(null, out var xerr) is null && xerr.StartsWith("mapping JSON 解析失败：", StringComparison.Ordinal), "draft null text parse error");

        var order = MappingOrderPayload.Parse("{\"id\": \"po_1\", \"revision\": 2}");
        check(order is not null && order.Value["id"]?.GetValue<string>() == "po_1", "order object payload parses");
        check(MappingOrderPayload.Parse("[]") is null, "order array payload -> null");
        check(MappingOrderPayload.Parse("\"x\"") is null, "order string payload -> null");
        check(MappingOrderPayload.Parse("null") is null, "order JSON null payload -> null");
        var threw = false;
        try { _ = MappingOrderPayload.Parse("{bad"); } catch (JsonException) { threw = true; }
        check(threw, "order invalid JSON throws (page catch keeps 读取生产单失败 copy)");
    }

    private static void JsonHelperAndEdgeCases(Action<bool, string> check)
    {
        foreach (var json in new[] { "[]", "\"x\"", "null", "5", "true" })
        {
            check(MappingParser.List(Resp(json)) is null, "non-object list result -> null: " + json);
            check(MappingParser.Show(Resp(json)) is null, "non-object show result -> null: " + json);
            check(MappingParser.Validate(Resp(json)) is null, "non-object validate result -> null: " + json);
            check(MappingParser.Save(Resp(json)) is null, "non-object save result -> null: " + json);
            check(MappingParser.Preview(Resp(json)) is null, "non-object preview result -> null: " + json);
            check(MappingParser.Archive(Resp(json)) is null, "non-object archive result -> null: " + json);
            check(MappingParser.OrderView(Resp(json)) is null, "non-object order-view result -> null: " + json);
        }
        var noResult = CoreResponse.Parse("{\"ok\":false,\"exit\":1}");
        check(MappingJson.Root(noResult) is null, "missing result -> Root null");
        check(MappingParser.List(noResult) is null && MappingParser.Show(noResult) is null && MappingParser.Preview(noResult) is null, "missing result -> parser null");
        check(MappingParser.Validate(noResult) is null && MappingParser.Save(noResult) is null && MappingParser.Archive(noResult) is null && MappingParser.OrderView(noResult) is null, "missing result -> all parser null");

        check(MappingJson.Truth(El("true")), "Truth accepts JSON true");
        check(!MappingJson.Truth(El("\"true\"")), "Truth rejects string true (MappingPage local Truth, unlike PageUi.Truth)");
        check(!MappingJson.Truth(El("\"TRUE\"")), "Truth rejects string TRUE");
        check(!MappingJson.Truth(El("false")), "Truth rejects JSON false");
        check(!MappingJson.Truth(El("1")), "Truth rejects number 1");
        check(!MappingJson.Truth(null), "Truth null false");
        Eq(check, MappingJson.NodeText(null), "", "NodeText null empty");
        Eq(check, MappingJson.NodeText(El("null")), "", "NodeText JSON null empty");
        Eq(check, MappingJson.NodeText(El("\"x\"")), "x", "NodeText string raw");
        Eq(check, MappingJson.NodeText(El("3")), "3", "NodeText number compact");
        Eq(check, MappingJson.NodeText(El("true")), "true", "NodeText bool compact");
        Eq(check, MappingJson.NodeText(El("[1,2]")), "[1,2]", "NodeText array compact");
        var parent = El("{\"a\":null,\"b\":[1,2],\"c\":\"x\",\"o\":{\"k\":1},\"arr\":[{\"k\":1},\"junk\"]}");
        Eq(check, MappingJson.Compact(parent, "a", "FB"), "FB", "Compact JSON null -> fallback");
        Eq(check, MappingJson.Compact(parent, "missing", "FB"), "FB", "Compact missing -> fallback");
        Eq(check, MappingJson.Compact(parent, "b", "FB"), "[1,2]", "Compact array text");
        Eq(check, MappingJson.Compact(parent, "c", "FB"), "\"x\"", "Compact string keeps quotes");
        Eq(check, MappingJson.Read(parent, "c"), "x", "Read string raw");
        Eq(check, MappingJson.Read(parent, "b"), "[1,2]", "Read non-string compact");
        check(MappingJson.IsArray(parent, "b") && !MappingJson.IsArray(parent, "c"), "IsArray semantics");
        check(MappingJson.ArrayCount(parent, "b") == 2 && MappingJson.ArrayCount(parent, "c") == 0, "ArrayCount raw length");
        check(MappingJson.ObjectItems(parent, "b").Count == 0, "ObjectItems skips non-object items");
        check(MappingJson.ObjectItems(parent, "o").Count == 0, "ObjectItems non-array property yields none");
        check(MappingJson.ObjectItems(parent, "arr").Count == 1, "ObjectItems keeps object items of arrays");
        Eq(check, MappingJson.Serialized(El("\"x\"")), "\"x\"", "Serialized keeps JSON quotes (old ToJsonString)");
        var pretty = MappingJson.Pretty(parent).Replace("\r\n", "\n");
        Eq(check, pretty, "{\n  \"a\": null,\n  \"b\": [\n    1,\n    2\n  ],\n  \"c\": \"x\",\n  \"o\": {\n    \"k\": 1\n  },\n  \"arr\": [\n    {\n      \"k\": 1\n    },\n    \"junk\"\n  ]\n}", "Pretty matches old WriteIndented output");
    }

    private static void ViewModelShape(Action<bool, string> check)
    {
        var vm = new MappingPageViewModel(new MappingService(null!, "root-x"));
        Eq(check, vm.Root, "root-x", "view model Root forwards service");
        var response = Resp("{\"issues\": [{\"code\": \"X\"}]}");
        var call = new MappingCall<MappingListView>(null, response);
        check(call.Value is null && call.Response == response && call.Issues.Count == 1 && call.HasResult, "MappingCall carries value/response/issues/has-result");
        var noResult = new MappingCall<MappingListView>(null, CoreResponse.Parse("{\"ok\":false,\"exit\":1}"));
        check(!noResult.HasResult && noResult.Issues.Count == 0, "MappingCall missing result");
        check(typeof(MappingCall<MappingPreviewView>).IsGenericType, "typed preview call shape");
    }
}
