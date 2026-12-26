using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Dataset;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：DatasetPage typed view model 边界解析/草稿序列化/展示文案单测（不依赖 core/UI）。</summary>
internal static class DatasetViewTests
{
    public static void Run(Action<bool, string> check)
    {
        CoreUxTextTestCatalog.InstallZh();
        try
        {
            ContractDraft(check);
            ContractErrors(check);
            BindingDraft(check);
            BindingErrors(check);
            Checks(check);
            ContractShow(check);
            DatasetAndSlots(check);
            BindingDisplay(check);
            ResolvedAndReassemble(check);
            SwapAndManifest(check);
            ListParsers(check);
        }
        catch (Exception ex)
        {
            check(false, "DatasetViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson)
    {
        var envelope = "{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}";
        return CoreResponse.Parse(envelope);
    }

    private static JsonObject J(string json) => JsonNode.Parse(json) as JsonObject ?? throw new InvalidOperationException("bad test json");
    private static JsonArray A(JsonNode? n) => n as JsonArray ?? throw new InvalidOperationException("bad test array");
    private static string Lf(string s) => s.Replace("\r\n", "\n");

    private static void ContractDraft(Action<bool, string> check)
    {
        var draft = DatasetDraftBuilder.Contract(" sales_contract ", "销售明细", "1.0.0",
            "region:string:required\nmonth:date:required\namount:number:required:min=0\nnote:string", "region,month");
        var json = J(DatasetJson.ToJsonText(draft));
        check((string?)json["schema"] == "nf-dataset-contract/1", "contract draft schema");
        check((string?)json["id"] == "sales_contract", "contract draft id trimmed");
        check((string?)json["title"] == "销售明细" && (string?)json["version"] == "1.0.0", "contract draft title/version");
        var cols = A(json["columns"]);
        check(cols.Count == 4, "contract draft columns count");
        var amount = cols[2] as JsonObject ?? throw new InvalidOperationException("missing amount column");
        check(amount["required"] is not null, "contract draft column required");
        check(amount["minimum"] is not null, "contract draft column minimum");
        check(amount.ContainsKey("unique") == false && amount.ContainsKey("pattern") == false, "contract draft omits absent constraints");
        check(A(json["primary_key"]).Count == 2, "contract draft primary key");

        var rich = DatasetDraftBuilder.Contract("c_rich", "", "", "# comment\ns:string:unique:enum=a|b|c:pattern=^a:b$", "");
        var rj = J(DatasetJson.ToJsonText(rich));
        check((string?)rj["title"] == "c_rich" && (string?)rj["version"] == "1.0.0", "contract draft default title/version");
        check(rj.ContainsKey("primary_key") == false, "contract draft omits empty primary key");
        var rc = A(rj["columns"])[0] as JsonObject ?? throw new InvalidOperationException("missing rich column");
        check(rc["pattern"] is not null && rc["pattern"]!.GetValue<string>() == "^a:b$", "contract draft pattern keeps colons");
        check(rc["enum"] is JsonArray ea && ea.Count == 3, "contract draft enum values");
        check(rc["unique"] is not null, "contract draft unique");
    }

    private static void ContractErrors(Action<bool, string> check)
    {
        var threw = false;
        try { DatasetDraftBuilder.Contract("c", "", "", "broken", ""); }
        catch (FormatException ex) { threw = ex.Message.Contains("列定义至少 name:type：broken"); }
        check(threw, "contract draft bad line throws FormatException with old text");
        threw = false;
        try { DatasetDraftBuilder.Contract("c", "", "", "a:string:bogus=1", ""); }
        catch (FormatException ex) { threw = ex.Message.StartsWith("未知列约束标记：bogus=1"); }
        check(threw, "contract draft unknown constraint throws FormatException");
    }

    private static void BindingDraft(Action<bool, string> check)
    {
        var text = DatasetDraftBuilder.Binding(new DatasetBindingForm(
            " sales_text ", "sales", "text", " body:paragraph.2 ", "region, month ,amount", "all", "",
            "{region} {month}: {amount}", "region", "amount", "", ""));
        var tj = J(DatasetJson.ToJsonText(text));
        check((string?)tj["schema"] == "nf-dataset-binding/1", "binding draft schema");
        check((string?)tj["id"] == "sales_text" && (string?)tj["slot"] == "sales", "binding draft id/slot");
        check((string?)tj["template"] == "{region} {month}: {amount}", "binding draft template kept raw");
        check(tj.ContainsKey("roles") == false, "binding draft text omits roles");
        var target = tj["target"] as JsonObject ?? throw new InvalidOperationException("missing target");
        check((string?)target["kind"] == "text" && (string?)target["ref"] == "body:paragraph.2", "binding draft target trimmed");
        var scope = tj["scope"] as JsonObject ?? throw new InvalidOperationException("missing scope");
        check(A(scope["columns"]).Count == 3, "binding draft scope columns");
        check((string?)(scope["rows"] as JsonObject)?["mode"] == "all", "binding draft rows all");

        var chart = DatasetDraftBuilder.Binding(new DatasetBindingForm(
            "chart_1", "sales", "chart", "chart:1", "region,amount", "range", " 0 , 2 ",
            "ignored", " region ", "amount, tax ", " region ", " month "));
        var cj = J(DatasetJson.ToJsonText(chart));
        check(cj.ContainsKey("template") == false, "binding draft chart omits template");
        var cr = (cj["scope"] as JsonObject)?["rows"] as JsonObject ?? throw new InvalidOperationException("missing chart rows");
        check((string?)cr["mode"] == "range" && (int?)cr["start"] == 0 && (int?)cr["end"] == 2, "binding draft range rows");
        var roles = cj["roles"] as JsonObject ?? throw new InvalidOperationException("missing roles");
        check((string?)roles["x"] == "region" && (string?)roles["series"] == "region" && (string?)roles["label"] == "month", "binding draft chart roles trimmed");
        check(roles["y"] is JsonArray ys && ys.Count == 2 && (string?)ys[1] == "tax", "binding draft chart y list");

        var index = J(DatasetJson.ToJsonText(DatasetDraftBuilder.Binding(new DatasetBindingForm(
            "i", "sales", "table", "table:1", "a", "index", "0, 2,,4", "", "", "", "", ""))));
        var ir = (index["scope"] as JsonObject)?["rows"] as JsonObject ?? throw new InvalidOperationException("missing index rows");
        check(ir["indexes"] is JsonArray ia && ia.Count == 3 && (int?)ia[2] == 4, "binding draft index rows");

        var digest = J(DatasetJson.ToJsonText(DatasetDraftBuilder.Binding(new DatasetBindingForm(
            "d", "sales", "table", "table:1", "a", "digest", "aa, bb", "", "", "", "", ""))));
        var dr = (digest["scope"] as JsonObject)?["rows"] as JsonObject ?? throw new InvalidOperationException("missing digest rows");
        check(dr["digests"] is JsonArray da && da.Count == 2 && (string?)da[1] == "bb", "binding draft digest rows");

        var where = J(DatasetJson.ToJsonText(DatasetDraftBuilder.Binding(new DatasetBindingForm(
            "w", "sales", "table", "table:1", "region", "where", " [{\"column\":\"region\",\"op\":\"eq\",\"value\":\"east\"}] ", "", "", "", "", ""))));
        var wr = (where["scope"] as JsonObject)?["rows"] as JsonObject ?? throw new InvalidOperationException("missing where rows");
        check((string?)(wr["where"] as JsonArray)?[0]?["column"] == "region", "binding draft where array kept");

        var pk = J(DatasetJson.ToJsonText(DatasetDraftBuilder.Binding(new DatasetBindingForm(
            "p", "sales", "table", "table:1", "region,month", "pk", "[[\"east\",\"2026-01-01\"]]", "", "", "", "", ""))));
        var pr = (pk["scope"] as JsonObject)?["rows"] as JsonObject ?? throw new InvalidOperationException("missing pk rows");
        check(pr["values"] is JsonArray pva && pva.Count == 1 && pva[0] is JsonArray, "binding draft pk array kept");

        var trimmed = J(DatasetJson.ToJsonText(DatasetDraftBuilder.Binding(new DatasetBindingForm(
            "t", "sales", "text", "body:1", "a", "all", "", "   ", "", "", "", ""))));
        check(trimmed.ContainsKey("template") == false, "binding draft whitespace template omitted");
    }

    private static void BindingErrors(Action<bool, string> check)
    {
        var threw = false;
        try { DatasetDraftBuilder.Binding(new DatasetBindingForm("b", "s", "table", "t", "a", "where", "{\"a\":1}", "", "", "", "", "")); }
        catch (FormatException ex) { threw = ex.Message == "where 需要 JSON 数组：[{\"column\":\"region\",\"op\":\"eq\",\"value\":\"east\"}]"; }
        check(threw, "binding draft where object throws old message");
        threw = false;
        try { DatasetDraftBuilder.Binding(new DatasetBindingForm("b", "s", "table", "t", "a", "range", "1", "", "", "", "", "")); }
        catch (FormatException ex) { threw = ex.Message.StartsWith("range 需要 start,end"); }
        check(threw, "binding draft bad range throws old message");
        threw = false;
        try { DatasetDraftBuilder.Binding(new DatasetBindingForm("b", "s", "table", "t", "a", "bogus", "", "", "", "", "", "")); }
        catch (FormatException ex) { threw = ex.Message == "未知 rows.mode：bogus"; }
        check(threw, "binding draft unknown mode throws old message");
    }

    private static void Checks(Action<bool, string> check)
    {
        var invalid = DatasetJson.Read<DatasetDataCheckView>(Resp(
            "{\"valid\":false,\"format\":\"csv\",\"row_count\":2,\"source_digest\":\"sd\",\"dataset_digest\":null,\"rows_digest\":null," +
            "\"issue_count\":1,\"formula_risk_count\":0,\"issues\":[{\"code\":\"NF-DS-101\",\"severity\":\"warn\",\"path\":\"$.rows[0].amount\"," +
            "\"column\":\"amount\",\"row\":0,\"line\":2,\"message\":\"bad\",\"fix\":\"fix it\"}]}"));
        check(invalid is not null && !invalid.Valid && invalid.IssueCount == 1 && invalid.FormulaRiskCount == 0, "data check typed shape");
        check(invalid is not null && DatasetText.DataCheckDigestText(invalid) == "valid=false · format=csv · rows=2 · source_digest=sd", "data check digest text without dataset");
        check(invalid is not null && invalid.Issues is { Count: 1 } && DatasetText.IssueLine(invalid.Issues[0]) ==
            "[NF-DS-101](warn) $.rows[0].amount column=amount row=0 line=2 : bad → 修复：fix it", "issue line text");

        var valid = DatasetJson.Read<DatasetDataCheckView>(Resp(
            "{\"valid\":true,\"format\":\"json\",\"row_count\":3,\"source_digest\":\"sd\",\"dataset_digest\":\"dd\",\"rows_digest\":\"rd\",\"issue_count\":0,\"formula_risk_count\":2,\"issues\":[]}"));
        check(valid is not null && DatasetText.DataCheckDigestText(valid) ==
            "valid=true · format=json · rows=3 · source_digest=sd · dataset_digest=dd · rows_digest=rd", "data check digest text with dataset");

        var checkView = DatasetJson.Read<DatasetContractCheckView>(Resp(
            "{\"valid\":\"true\",\"contract_digest\":\"cd\",\"schema_digest\":\"sd\",\"issues\":[]}"));
        check(checkView is not null && checkView.Valid, "bool converter reads string true");
        check(checkView is not null && DatasetText.ContractCheckDigestText(checkView) == "valid=true · contract_digest=cd · schema_digest=sd", "contract check text");

        var verify = DatasetJson.Read<DatasetVerifyView>(Resp(
            "{\"id\":\"ds_abc\",\"ok\":false,\"verdict\":\"stale\",\"checks\":{\"rows\":true},\"issues\":[]}"));
        check(verify is not null && DatasetText.VerifyDigestText(verify) == "verify ds_abc · ok=false · verdict=stale · checks={\"rows\":true}", "verify checks raw json text");
    }

    private static void ContractShow(Action<bool, string> check)
    {
        var show = DatasetJson.Read<DatasetContractShowView>(Resp(
            "{\"found\":true,\"contract\":{\"id\":\"sales_contract\",\"title\":\"销售\",\"version\":\"2.0.0\",\"primary_key\":[\"region\",\"month\"]," +
            "\"columns\":[{\"name\":\"amount\",\"type\":\"number\",\"required\":true,\"unique\":true,\"minimum\":0.0,\"maximum\":10," +
            "\"min_length\":1,\"max_length\":5,\"enum\":[\"a\",\"b\"],\"pattern\":\"^a:b$\"},{\"name\":\"note\",\"type\":\"string\"}]}," +
            "\"contract_digest\":\"cd\",\"schema_digest\":\"sd\",\"versions\":[\"1.0.0\",\"2.0.0\"],\"issues\":[]}"));
        check(show is not null && show.Found && show.Contract is not null, "contract show typed shape");
        if (show?.Contract is null) return;
        check(DatasetText.PrimaryKeyText(show.Contract) == "region,month", "contract primary key text");
        check(Lf(DatasetText.ContractColumnsText(show.Contract)) ==
            "amount:number:required:unique:min=0.0:max=10:minlen=1:maxlen=5:enum=a|b:pattern=^a:b$\nnote:string", "contract columns definition text");
        check(DatasetText.ContractShowDigestText(show) == "contract_digest=cd · schema_digest=sd · versions=1.0.0,2.0.0", "contract show digest text");

        var missing = DatasetJson.Read<DatasetContractShowView>(Resp(
            "{\"found\":false,\"contract\":null,\"contract_digest\":null,\"schema_digest\":null,\"versions\":[],\"issues\":[]}"));
        check(missing is not null && !missing.Found && missing.Contract is null, "contract show not found stays typed");
        check(DatasetJson.Read<DatasetContractShowView>(Resp("\"not-an-object\"")) is null, "non-object result parses to null");
    }

    private static void DatasetAndSlots(Action<bool, string> check)
    {
        var show = DatasetJson.Read<DatasetShowView>(Resp(
            "{\"found\":true,\"dataset\":{\"id\":\"ds_abc\",\"dataset_digest\":\"dd\",\"rows_digest\":\"rd\",\"schema_digest\":\"sd\",\"source_digest\":\"src\"}," +
            "\"verify\":{\"verdict\":\"pass\",\"issues\":[{\"code\":\"NF-DS-900\",\"severity\":\"warn\",\"path\":\"$\",\"message\":\"v\",\"fix\":\"f\"}]}," +
            "\"issues\":[]}"));
        check(show is not null && show.Found && show.Dataset is not null && show.Verify?.Verdict == "pass", "dataset show typed shape");
        if (show?.Dataset is null) return;
        check(DatasetText.DatasetShowDigestText(show, show.Dataset) ==
            "dataset=ds_abc · dataset_digest=dd · rows_digest=rd · schema_digest=sd · source_digest=src · verify=pass", "dataset show digest text");
        check(show.Verify?.Issues is { Count: 1 }, "dataset verify issues typed");

        var slot = DatasetJson.Read<DatasetSlotShowView>(Resp(
            "{\"found\":true,\"slot_doc\":{\"id\":\"sales\",\"title\":\"销售\",\"contract_id\":\"sales_contract\",\"contract_version\":\"1.0.0\"," +
            "\"contract_digest\":\"cd\",\"schema_digest\":\"sd\",\"dataset_id\":\"ds_abc\",\"dataset_digest\":\"dd\",\"rows_digest\":\"rd\"}," +
            "\"bindings\":[{\"id\":\"sales_text\",\"target\":{\"kind\":\"text\",\"ref\":\"body:1\"},\"binding_digest\":\"bd\"}],\"issues\":[]}"));
        check(slot is not null && slot.Found && slot.Slot is not null && slot.Bindings is { Count: 1 }, "slot show typed shape");
        if (slot is null) return;
        check(Lf(DatasetText.SlotShowText(slot)) ==
            "槽位 sales · title=销售 · contract=sales_contract@1.0.0 · contract_digest=cd · schema_digest=sd\n" +
            "dataset_id=ds_abc · dataset_digest=dd · rows_digest=rd\n" +
            "  binding sales_text → {\"kind\":\"text\",\"ref\":\"body:1\"} · digest=bd\n", "slot show text");
    }

    private static void BindingDisplay(Action<bool, string> check)
    {
        var show = DatasetJson.Read<DatasetBindingShowView>(Resp(
            "{\"found\":true,\"binding\":{\"id\":\"sales_text\",\"target\":{\"kind\":\"text\",\"ref\":\"body:paragraph.2\"}," +
            "\"scope\":{\"columns\":[\"region\",\"month\",\"amount\"],\"rows\":{\"mode\":\"where\",\"where\":[{\"column\":\"region\",\"op\":\"eq\",\"value\":\"east\"}]}}," +
            "\"template\":\"{region} {month}: {amount}\",\"roles\":{\"x\":\"region\",\"y\":[\"amount\",\"tax\"],\"series\":\"s\",\"label\":\"l\"}," +
            "\"binding_digest\":\"bd\",\"sample_rendering\":{\"kind\":\"text\",\"row_count\":3,\"text\":\"east 2026-01: 5\"}},\"issues\":[]}"));
        check(show is not null && show.Found && show.Binding is not null, "binding show typed shape");
        if (show?.Binding is null) return;
        var b = show.Binding;
        check(b.Target is not null && b.Target.Kind == "text" && b.Target.Ref == "body:paragraph.2", "binding target typed");
        check(DatasetText.JoinArray(b.Scope?.Columns) == "region,month,amount", "binding scope columns text");
        check(DatasetText.RowsValueText(b.Scope?.Rows) == "[{\"column\":\"region\",\"op\":\"eq\",\"value\":\"east\"}]", "binding where rows text");
        check(DatasetText.NodeText(b.Roles?.X) == "region" && DatasetText.JoinArray(b.Roles?.Y) == "amount,tax", "binding roles text");
        check(Lf(DatasetText.ResolvedText(b.SampleRendering)) == "kind=text · rows=3\nrendered text:\n" + "east 2026-01: 5\n", "binding preview resolved text");

        var range = new DatasetBindingRowsView { Mode = "range", Start = JsonDocumentText("0"), End = JsonDocumentText("2") };
        check(DatasetText.RowsValueText(range) == "0,2", "range rows text");
        var pkRows = BindingRowsViewFrom("{\"mode\":\"pk\",\"values\":null}");
        check(DatasetText.RowsValueText(pkRows) == "[]", "pk rows null text fallback");
        var digest = BindingRowsViewFrom("{\"mode\":\"digest\",\"digests\":[\"a\",\"b\"]}");
        check(DatasetText.RowsValueText(digest) == "a,b", "digest rows text");
    }

    private static System.Text.Json.JsonElement JsonDocumentText(string json)
    {
        using var doc = System.Text.Json.JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static DatasetBindingRowsView BindingRowsViewFrom(string json) =>
        System.Text.Json.JsonSerializer.Deserialize<DatasetBindingRowsView>(json, new System.Text.Json.JsonSerializerOptions { PropertyNameCaseInsensitive = true })
            ?? throw new InvalidOperationException("bad rows json");

    private static void ResolvedAndReassemble(Action<bool, string> check)
    {
        var resolved = DatasetJson.Read<DatasetResolvedView>(Resp(
            "{\"kind\":\"table\",\"row_count\":2,\"text\":\"hello\",\"table\":{\"columns\":[\"a\",\"b\"],\"display_rows\":[[1,\"x\"],[2,\"y\"]]}," +
            "\"chart\":{\"type\":\"bar\"},\"row_identities\":[{\"row_number\":0,\"row_digest\":\"0123456789abcdef0123456789abcdef\",\"pk\":[\"east\"]}]}"));
        check(resolved is not null, "resolved view typed parse");
        if (resolved is null) return;
        var expected = "kind=table · rows=2\nrendered text:\nhello\n" +
            "table columns=a,b\n  | 1 | x\n  | 2 | y\nchart={\"type\":\"bar\"}\n" +
            "  row_number=0 row_digest=0123456789abcdef… pk=[\"east\"]\n";
        check(Lf(DatasetText.ResolvedText(resolved)) == expected, "resolved text full rendering");

        var reassemble = DatasetJson.Read<DatasetReassembleView>(Resp(
            "{\"ok\":true,\"output_digest\":\"od\",\"dataset\":{\"dataset_id\":\"ds\",\"dataset_digest\":\"dd\",\"rows_digest\":\"rd\",\"schema_digest\":\"sd\"}," +
            "\"previous\":{\"dataset_id\":\"old\",\"dataset_digest\":\"odig\",\"output_digest\":\"prevo\",\"ok\":true},\"same_as_previous\":false," +
            "\"rendered\":{\"body:1\":\"hello\",\"table:1\":{\"columns\":[\"a\",\"b\"],\"display_rows\":[[\"1\",\"x\"]]},\"chart:1\":{\"type\":\"bar\"},\"nil\":null}," +
            "\"issues\":[]}"));
        check(reassemble is not null && reassemble.Ok, "reassemble typed parse");
        if (reassemble is null) return;
        var rtext = "ok=true · output_digest=od\n" +
            "dataset_id=ds · dataset_digest=dd · rows_digest=rd · schema_digest=sd\n" +
            "previous dataset=old · dataset_digest=odig · output_digest=prevo · same_as_previous=false\n" +
            "rendered[body:1] text:\nhello\n" +
            "rendered[table:1] table columns=a,b\n  | 1 | x\n" +
            "rendered[chart:1]={\"type\":\"bar\"}\n" +
            "rendered[nil]=\n";
        check(Lf(DatasetText.ReassembleText(reassemble)) == rtext, "reassemble rendered text");
    }

    private static void SwapAndManifest(Action<bool, string> check)
    {
        var swap = DatasetJson.Read<DatasetSwapPreviewView>(Resp(
            "{\"can_swap\":false,\"contract_same\":true,\"swap_digest\":\"swd\",\"old\":{\"dataset_id\":\"old\",\"dataset_digest\":\"odd\",\"rows_digest\":\"ord\"}," +
            "\"new\":{\"dataset_id\":\"new\",\"dataset_digest\":\"ndd\",\"rows_digest\":\"nrd\",\"schema_digest\":\"nsd\"}," +
            "\"bindings\":[{\"id\":\"b1\",\"valid\":false,\"target\":{\"kind\":\"text\",\"ref\":\"body:1\"}}],\"issues\":[]}"));
        check(swap is not null && !swap.CanSwap && swap.NewRef is not null, "swap preview typed parse");
        if (swap is null) return;
        check(Lf(DatasetText.SwapPreviewText(swap)) ==
            "can_swap=false · contract_same=true · swap_digest=swd\n" +
            "旧 dataset_digest=odd · rows_digest=ord\n" +
            "新 dataset_digest=ndd · rows_digest=nrd · schema_digest=nsd\n" +
            "  binding b1 · valid=false · {\"kind\":\"text\",\"ref\":\"body:1\"}\n", "swap preview text");

        var manifest = DatasetJson.Read<DatasetManifestView>(Resp(
            "{\"manifest_digest\":\"md\",\"count\":3,\"contracts\":[{},{}],\"datasets\":[{\"id\":\"ds\",\"slot\":\"sales\",\"state\":\"pass\"," +
            "\"dataset_digest\":\"dd\",\"schema_digest\":\"sd\",\"rows_digest\":\"rd\",\"source_digest\":\"src\"}]," +
            "\"slots\":[{\"id\":\"sales\",\"dataset_state\":\"pass\",\"bindings\":2,\"binding_state\":\"present\",\"stale\":false,\"dataset_digest\":\"dd\"}]," +
            "\"bindings\":[{},{},{}],\"outputs\":[{\"output_digest\":\"od\",\"slot\":\"sales\",\"dataset_digest\":\"dd\",\"rows_digest\":\"rd\"}]," +
            "\"invalid\":[{\"kind\":\"dataset\",\"code\":\"NF-DS-003\",\"path\":\"datasets/x.json\",\"message\":\"bad\"}]}"));
        check(manifest is not null && manifest.Datasets is { Count: 1 } && manifest.Invalid is { Count: 1 }, "manifest typed parse");
        if (manifest is null) return;
        check(Lf(DatasetText.ManifestText(manifest)) ==
            "manifest_digest=md · count=3 · invalid=1\n" +
            "contracts=2 · datasets=1 · slots=1 · bindings=3 · outputs=1\n" +
            "dataset ds · slot=sales · state=pass · dataset_digest=dd · schema_digest=sd · rows_digest=rd · source_digest=src\n" +
            "slot sales · dataset_state=pass · bindings=2(present) · stale=false · dataset_digest=dd\n" +
            "output od · slot=sales · dataset_digest=dd · rows_digest=rd\n" +
            "invalid dataset · NF-DS-003 · datasets/x.json : bad\n", "manifest text");
    }

    private static void ListParsers(Action<bool, string> check)
    {
        check(DatasetViewParser.ContractList(Resp("{\"contracts\":null}")) is null, "contract list null array -> null");
        check(DatasetViewParser.ContractList(Resp("{\"count\":0}")) is null, "contract list missing array -> null");
        var contracts = DatasetViewParser.ContractList(Resp("{\"contracts\":[]}"));
        check(contracts is not null && contracts.Contracts.Count == 0, "contract list empty array accepted");
        check(DatasetViewParser.DatasetList(Resp("{\"datasets\":null}")) is null, "dataset list null array -> null");
        check(DatasetViewParser.SlotList(Resp("{\"slots\":null}")) is null, "slot list null array -> null");
        check(DatasetViewParser.BindingList(Resp("{\"bindings\":null}")) is null, "binding list null array -> null");

        var contract = DatasetViewParser.ContractList(Resp(
            "{\"contracts\":[{\"id\":\"sales_contract\",\"version\":\"1.0.0\",\"title\":\"销售\",\"column_count\":4," +
            "\"contract_digest\":\"cd\",\"schema_digest\":\"sd\",\"path\":\"dataset-contracts/sales_contract/1.0.0.json\"}]}"));
        check(contract is not null && contract.Contracts.Count == 1, "contract list parsed one item");
        if (contract is not null)
        {
            var line = DatasetText.ContractLine(contract.Contracts[0]);
            check(line == "sales_contract@1.0.0 · 销售 · columns=4 · contract_digest=cd · schema_digest=sd · dataset-contracts/sales_contract/1.0.0.json", "contract line text");
        }
        var datasets = DatasetViewParser.DatasetList(Resp(
            "{\"datasets\":[{\"id\":\"ds_abc\",\"slot\":\"sales\",\"contract_id\":\"sales_contract\",\"contract_version\":\"1.0.0\",\"row_count\":4," +
            "\"state\":\"pass\",\"dataset_digest\":\"dd\",\"rows_digest\":\"rd\",\"schema_digest\":\"sd\"}]}"));
        check(datasets is not null && datasets.Datasets.Count == 1 && DatasetText.DatasetLine(datasets.Datasets[0]) ==
            "ds_abc · slot=sales · contract=sales_contract@1.0.0 · rows=4 · state=pass · dataset_digest=dd · rows_digest=rd · schema_digest=sd", "dataset line text");
        var slots = DatasetViewParser.SlotList(Resp(
            "{\"slots\":[{\"id\":\"sales\",\"contract_id\":\"sales_contract\",\"contract_version\":\"1.0.0\",\"dataset_id\":\"ds_abc\"," +
            "\"binding_count\":2,\"stale\":true,\"dataset_digest\":\"dd\"}]}"));
        check(slots is not null && slots.Slots.Count == 1 && DatasetText.SlotLine(slots.Slots[0]) ==
            "sales · contract=sales_contract@1.0.0 · dataset_id=ds_abc · bindings=2 · stale=true · dataset_digest=dd", "slot line text");
        var bindings = DatasetViewParser.BindingList(Resp(
            "{\"bindings\":[{\"id\":\"sales_text\",\"slot\":\"sales\",\"target\":{\"kind\":\"text\",\"ref\":\"body:1\"},\"binding_digest\":\"bd\"}]}"));
        check(bindings is not null && bindings.Bindings.Count == 1 && bindings.Bindings[0].TargetDisplay == "text:body:1", "binding list target display");
        check(bindings is not null && DatasetText.BindingLine(bindings.Bindings[0]) ==
            "sales_text · slot=sales · target=text:body:1 · binding_digest=bd", "binding line text");
    }
}
