using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Number;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：NumberPage typed 公式 builder / 边界解析 / 旧文案逐字单测（不依赖 core/UI）。</summary>
internal static class NumberViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            FormulaSumAndCount(check);
            FormulaRatioAndRound(check);
            FormulaGrowthAndYoy(check);
            FormulaErrors(check);
            ListParsing(check);
            ShowAndNodeText(check);
            ValidateParsing(check);
            EvalParsing(check);
            TraceText(check);
            SaveAndRenderText(check);
            QuantityParsing(check);
        }
        catch (Exception ex)
        {
            check(false, "NumberViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson)
    {
        var envelope = "{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}";
        return CoreResponse.Parse(envelope);
    }

    private static NumberFormulaForm Form(
        string op, string column = "amount", string where = "", string secondOp = "sum",
        string secondColumn = "", string secondWhere = "", string timeColumn = "", string grain = "month",
        string offset = "1", bool uniquePeriod = false, string decimals = "1", string scale = "percent",
        string rounding = "half_up", bool grouping = false, string roundDecimals = "2", string roundMode = "half_up") =>
        new(op, column, where, secondOp, secondColumn, secondWhere, timeColumn, grain, offset, uniquePeriod,
            new NumberPrecisionForm(decimals, scale, rounding, grouping), roundDecimals, roundMode);

    private static JsonObject Doc(NumberFormula formula) => formula.Document;

    private static void FormulaSumAndCount(Action<bool, string> check)
    {
        var sum = Doc(NumberFormulaBuilder.Build(Form("sum", " amount ", " {\"region\":\"east\"} ")));
        check((string?)sum["op"] == "sum" && (string?)sum["column"] == "amount", "sum op/column trim");
        check((string?)sum["where"]?["region"] == "east", "sum where kept");
        check((int?)sum["precision"]?["decimals"] == 1 && (string?)sum["precision"]?["scale"] == "percent", "sum precision defaults");
        check((bool?)sum["precision"]?["grouping"] == false && (string?)sum["precision"]?["rounding"] == "half_up", "sum precision grouping/rounding");
        check(sum.ContainsKey("numerator") == false && sum.ContainsKey("decimals") == false, "sum omits unrelated fields");

        var count = Doc(NumberFormulaBuilder.Build(Form("count", column: "  ")));
        check((string?)count["op"] == "count" && count.ContainsKey("column") == false, "count empty column omitted");
        check((string?)count["precision"]?["scale"] == "percent", "count precision kept");

        var defaults = Doc(NumberFormulaBuilder.Build(Form("avg", decimals: "bad", scale: "", rounding: "")));
        check((int?)defaults["precision"]?["decimals"] == 1, "precision decimals fallback 1");
        check((string?)defaults["precision"]?["scale"] == "" && (string?)defaults["precision"]?["rounding"] == "", "precision empty selectors kept");
    }

    private static void FormulaRatioAndRound(Action<bool, string> check)
    {
        var ratio = Doc(NumberFormulaBuilder.Build(Form("ratio", "amount", "{\"region\":\"east\"}", "avg", "tax", "{\"region\":\"west\"}")));
        check((string?)ratio["op"] == "ratio" && ratio.ContainsKey("column") == false, "ratio top-level shape");
        check((string?)ratio["numerator"]?["op"] == "avg" && (string?)ratio["numerator"]?["column"] == "amount", "ratio numerator");
        check((string?)ratio["numerator"]?["where"]?["region"] == "east", "ratio numerator where");
        check((string?)ratio["denominator"]?["column"] == "tax" && (string?)ratio["denominator"]?["where"]?["region"] == "west", "ratio denominator");
        check(ratio["denominator"] is JsonObject dn && dn.ContainsKey("precision") == false, "ratio aggregate has no precision");

        var percent = Doc(NumberFormulaBuilder.Build(Form("percent", "amount", "", "sum")));
        check((string?)percent["op"] == "percent" && (string?)percent["value"]?["column"] == "amount", "percent value aggregate");
        check(percent.ContainsKey("decimals") == false && percent.ContainsKey("mode") == false, "percent omits round fields");

        var round = Doc(NumberFormulaBuilder.Build(Form("round", "amount", "", "max", roundDecimals: "4", roundMode: "half_even")));
        check((int?)round["decimals"] == 4 && (string?)round["mode"] == "half_even", "round decimals/mode");
        check((int?)round["precision"]?["decimals"] == 1, "round keeps display precision");

        var emptyWhere = Doc(NumberFormulaBuilder.Build(Form("sum", "amount", "{}")));
        check(emptyWhere.ContainsKey("where") == false, "empty where object omitted");
    }

    private static void FormulaGrowthAndYoy(Action<bool, string> check)
    {
        var growth = Doc(NumberFormulaBuilder.Build(Form("growth", "amount", "", "avg", "amount", "{\"region\":\"east\"}")));
        check((string?)growth["op"] == "growth" && (string?)growth["value"]?["op"] == "avg", "growth value");
        check((string?)growth["previous"]?["column"] == "amount" && (string?)growth["previous"]?["where"]?["region"] == "east", "growth previous");
        check(growth.ContainsKey("numerator") == false && growth.ContainsKey("metric") == false, "growth omits other aggregates");

        var yoy = Doc(NumberFormulaBuilder.Build(Form("yoy", "amount", "{\"region\":\"east\"}", "avg", "", "", " month ", "quarter", "0", true)));
        check((string?)yoy["op"] == "yoy" && (string?)yoy["time_column"] == "month" && (string?)yoy["grain"] == "quarter", "yoy fields");
        check((int?)yoy["offset"] == 1, "yoy offset clamps to 1");
        check((bool?)yoy["require_unique_period"] == true, "yoy unique period true");
        check((string?)yoy["metric"]?["op"] == "avg" && (string?)yoy["metric"]?["column"] == "amount", "yoy metric aggregate");
        check(yoy["metric"] is JsonObject metric && metric.ContainsKey("where") == false, "yoy metric ignores where");
        check((string?)yoy["where"]?["region"] == "east", "yoy top-level where");
        check((int?)yoy["precision"]?["decimals"] == 1, "yoy precision");

        var plain = Doc(NumberFormulaBuilder.Build(Form("yoy", "amount", "", "sum", "", "", "month", "month", "12", false)));
        check(plain.ContainsKey("require_unique_period") == false && plain.ContainsKey("where") == false, "yoy omits false unique/empty where");
        check((int?)plain["offset"] == 12, "yoy offset kept");
    }

    private static void FormulaErrors(Action<bool, string> check)
    {
        string Error(NumberFormulaForm form)
        {
            try { NumberFormulaBuilder.Build(form); return ""; }
            catch (FormatException ex) { return ex.Message; }
        }
        check(Error(Form("sum", "  ")) == "sum 需要 column（integer/number 数值列）", "sum missing column old message");
        check(Error(Form("ratio", "amount", secondColumn: " ")) == "ratio 需要主列（分子）与第二列（分母）", "ratio missing column old message");
        check(Error(Form("round", "")) == "round 需要主列 column（其值做子聚合）", "round missing column old message");
        check(Error(Form("growth", "amount", secondColumn: "")) == "growth 需要主列（value）与第二列（previous）", "growth missing column old message");
        check(Error(Form("yoy", "")) == "yoy 需要主列 column（指标聚合列）", "yoy missing column old message");
        check(Error(Form("yoy", "amount", timeColumn: "")) == "yoy 需要 time_column（date 列，如 month）", "yoy missing time column old message");
        check(Error(Form("median")) == "未知 op：median", "unknown op old message");
        check(Error(Form("sum", "amount", "[1,2]")) == "where 不是合法 JSON 对象：where（只能写静态等值过滤，如 {\"region\":\"east\"}）", "where array old message");
        check(Error(Form("sum", "amount", "{bad")) == "where 不是合法 JSON 对象：where（只能写静态等值过滤，如 {\"region\":\"east\"}）", "where invalid json old message");
        check(Error(Form("sum", "amount", "", secondWhere: "not-json")) == "where 不是合法 JSON 对象：第二 where（只能写静态等值过滤，如 {\"region\":\"east\"}）", "second where old message");
        // 旧页面先解析 where 再查必填列；错误顺序一致。
        check(Error(Form("sum", "", "[1]")).StartsWith("where 不是合法 JSON 对象：where"), "where error before column error");
    }

    private static void ListParsing(Action<bool, string> check)
    {
        var list = NumberViewParser.List(Resp("""
        {"schema":"nf-computed-number-list/1","count":1,"nodes":[{"id":"num_a","name":"east_share","slot":"sales","dataset_id":"ds_1","dataset_digest":"dd","result":{"display":"33.3%","value":"0.333"},"formula_text":"f","formula_digest":"ff","value_digest":"vvvvvvvvvvvvvvvvvvvvvv","computed_digest":"cccccccccccccccccccccc","stale":true,"path":"computed-numbers/num_a.json"}]}
        """));
        check(list is not null && list.Count == 1 && list.Nodes is { Count: 1 }, "list typed parsed");
        var item = list?.Nodes?[0];
        check(item is not null && item.Stale == true && item.Result?.Display == "33.3%", "list item typed fields");
        check(item is not null && NumberText.ListLine(item) ==
            "num_a · east_share · slot=sales · display=33.3% · value=0.333 · stale=true · value_digest=vvvvvvvvvvvvvvvv… · computed_digest=cccccccccccccccc…",
            "list line old text");
        check(NumberViewParser.List(Resp("{\"count\":0}")) is null, "list missing nodes falls back");
        check(NumberViewParser.List(Resp("{\"nodes\":null}")) is null, "list null nodes falls back");
        check(NumberViewParser.List(Resp("[]")) is null, "list non-object falls back");
    }

    private static void ShowAndNodeText(Action<bool, string> check)
    {
        var nodeJson = """
        {"id":"num_6687e72da09284c5","name":"east_share","slot":"sales","dataset_id":"ds_1","dataset_digest":"dd","contract_digest":"cd","formula":{"op":"ratio","numerator":{"column":"amount"}},"formula_text":"(sum(amount)) / (sum(amount))","formula_digest":"fd","value_digest":"vd","computed_digest":"cdg","trace_digest":"td","recomputable":true,"unit":"percent","result":{"display":"33.3%","value":"0.333"},"dependencies":{"rows_used":2,"null_rows":0,"rows_scanned":2}}
        """;
        var show = NumberViewParser.Show(Resp("{\"found\":true,\"node\":" + nodeJson + ",\"stale\":false}"));
        check(show is not null && show.Found == true && show.Stale == false && show.Node is not null, "show typed parsed");
        var node = show?.Node;
        if (node is null) { check(false, "show node parsed"); return; }
        check(node.Formula?.Column is null, "ratio node has no formula.column");
        check(node.Document is not null && (string?)node.Document["schema"] is null, "show attaches internal node document");
        check(NumberText.DigestLine(node) ==
            "formula_digest=fd · value_digest=vd · computed_digest=cdg · trace_digest=td · dataset_digest=dd · contract_digest=cd",
            "digest line old text");
        check(NumberText.ResultLine(node, false) ==
            "recomputable=true · display=33.3% · value=0.333 · unit=percent · formula=(sum(amount)) / (sum(amount)) · stale=false · rows_used=2 · null_rows=0 · rows_scanned=2",
            "result line old text");
        check(NumberText.NodeSummary(node, null) ==
            "display=33.3% · value=0.333 · formula_digest=fd · value_digest=vd · computed_digest=cdg · trace_digest=td · dataset_digest=dd · contract_digest=cd",
            "summary old text");

        var missing = NumberViewParser.Show(Resp("{\"found\":false,\"node\":null,\"stale\":null}"));
        check(missing is not null && missing.Found == false && missing.Node is null, "show not found typed");

        using var d1 = JsonDocument.Parse("{\"region\":\"east\"}");
        var objectText = NumberText.NodeText(d1.RootElement);
        check(objectText == "{\"region\":\"east\"}", "node text object raw");
        using var d2 = JsonDocument.Parse("\"east\"");
        check(NumberText.NodeText(d2.RootElement) == "east", "node text string");
        using var d3 = JsonDocument.Parse("12.50");
        check(NumberText.NodeText(d3.RootElement) == "12.50", "node text number raw");
        check(NumberText.NodeText((JsonElement?)null) == "", "node text null empty");
        check(NumberText.Bool(false) == "false" && NumberText.Bool(null) == "", "bool text");
    }

    private static void ValidateParsing(Action<bool, string> check)
    {
        var ok = NumberViewParser.Read<NumberValidateView>(Resp("""
        {"valid":true,"evaluated":true,"issues":[],"error_count":0,"formula_digest":"fd","formula_text":"sum(amount where region=\"east\")","result":{"display":"10.00","value":"10"}}
        """));
        check(ok is not null && ok.Valid == true && ok.Evaluated == true && ok.Issues is { Count: 0 }, "validate ok parsed");
        check(ok is not null && NumberText.ValidateDigestText(ok) ==
            "valid=true · evaluated=true · formula_digest=fd · formula=sum(amount where region=\"east\") · result=10.00 (10)",
            "validate digest text old text");

        var bad = NumberViewParser.Read<NumberValidateView>(Resp("""
        {"valid":false,"evaluated":false,"issues":[{"code":"NF-CALC-001","path":"$.formula.column","message":"缺列","fix":"补 column"}],"error_count":1,"formula_digest":null,"formula_text":null,"result":null}
        """));
        check(bad is not null && bad.Valid == false && bad.Issues is { Count: 1 } && bad.ErrorCount == 1, "validate invalid parsed");
        check(bad is not null && NumberText.ValidateDigestText(bad) == "valid=false · evaluated=false · formula_digest= · formula=", "validate null fields empty");
        check(bad is not null && NumberText.ValidateErrorText(bad) == "公式未通过校验：1 个问题，见下方列表（每条含 code/path/fix）", "validate error old text");
        check(bad?.Issues?[0] is { } issue && NumberText.IssueLine(issue) == "[NF-CALC-001] $.formula.column : 缺列 → 修复：补 column", "issue line old text");
    }

    private static void EvalParsing(Action<bool, string> check)
    {
        var eval = NumberViewParser.Eval(Resp("""
        {"ok":true,"node":{"id":"num_a","name":"east_share","slot":"sales","formula":{"column":"amount"},"result":{"display":"10.00","value":"10"},"computed_digest":"cdg"},"trace":{"schema":"nf-computed-number-trace/1"}}
        """));
        check(eval is not null && eval.Node is not null && eval.Node.Id == "num_a", "eval typed parsed");
        check(eval?.Node?.Document is not null, "eval attaches node document for recompute");
        check(eval?.Issues is null, "eval missing issue_list stays null");
        check(NumberViewParser.Eval(Resp("{\"ok\":false}")) is { Node: null }, "eval without node parsed");
        check(NumberViewParser.Eval(Resp("null")) is null, "eval null result falls back");
        var withIssues = NumberViewParser.Eval(Resp("""
        {"ok":true,"issue_list":[{"code":"NF-CALC-005","path":"$","message":"空集","fix":"换 where"}],"node":{"id":"num_b"}}
        """));
        check(withIssues?.Issues is { Count: 1 } && withIssues.Issues[0].Code == "NF-CALC-005", "eval issue_list parsed");
    }

    private static void TraceText(Action<bool, string> check)
    {
        var trace = NumberViewParser.Read<NumberTraceView>(Resp("""
        {"node_id":"num_x","name":"n","slot":"s","formula_text":"sum(amount)","formula_digest":"fd","value_digest":"vd","computed_digest":"cd","trace_digest":"td","dataset":{"dataset_id":"ds","dataset_digest":"dd","contract_digest":"c","rows_digest":"r","row_count":2},"columns":[{"name":"amount","type":"integer","roles":["aggregate"]}],"aggregates":[{"path":"$.formula","op":"sum","column":"amount","where":null,"rows_matched":1,"rows_used":1,"null_rows":0,"period":null},{"path":"$.formula.metric","op":"avg","column":"amount","where":{"region":"east"},"rows_matched":1,"rows_used":1,"null_rows":1,"period":"2026-01"}],"time":{"column":"month","grain":"month","offset":1,"require_unique_period":true,"current":{"key":"2026-01","start":"2026-01-01","end":"2026-01-31","rows":1},"previous":{"key":"2025-01","start":"2025-01-01","end":"2025-01-31","rows":1}},"rows_scanned":3,"rows_used":1,"null_rows":1,"result":{"display":"1.0","value":"1"},"unit":"number"}
        """));
        check(trace is not null, "trace parsed");
        if (trace is null) return;
        var expected = string.Join("\n", new[]
        {
            "回溯 num_x · n · slot=s",
            "formula: sum(amount)",
            "formula_digest=fd · value_digest=vd · computed_digest=cd · trace_digest=td",
            "dataset_id=ds · dataset_digest=dd · contract_digest=c · rows_digest=r · row_count=2",
            "rows_scanned=3 · rows_used=1 · null_rows=1",
            "result: display=1.0 · value=1 · unit=number",
            "  column amount:integer roles=[\"aggregate\"]",
            "  agg $.formula · sum column=amount where= rows_matched=1 rows_used=1 null_rows=0",
            "  agg $.formula.metric · avg column=amount where={\"region\":\"east\"} rows_matched=1 rows_used=1 null_rows=1 period=2026-01",
            "time: {\"column\":\"month\",\"grain\":\"month\",\"offset\":1,\"require_unique_period\":true,\"current\":{\"key\":\"2026-01\",\"start\":\"2026-01-01\",\"end\":\"2026-01-31\",\"rows\":1},\"previous\":{\"key\":\"2025-01\",\"start\":\"2025-01-01\",\"end\":\"2025-01-31\",\"rows\":1}}",
        });
        check(NumberText.TraceText(trace) == expected, "trace text old text (columns/aggregates/time)");

        var empty = NumberViewParser.Read<NumberTraceView>(Resp("{\"node_id\":\"num_y\"}"));
        check(empty is not null && !NumberText.TraceText(empty).Contains("column "), "trace missing arrays skipped");
    }

    private static void SaveAndRenderText(Action<bool, string> check)
    {
        var save = NumberViewParser.Read<NumberSaveView>(Resp("""
        {"already":false,"id":"num_x","value_digest":"vd","formula_digest":"fd","computed_digest":"cd","dataset_digest":"dd","path":"computed-numbers/num_x.json","result":{"display":"33.3%","value":"0.333"}}
        """));
        check(save is not null && save.Already == false && save.Id == "num_x", "save parsed");
        check(save is not null && NumberText.SaveDigestText(save) ==
            "id=num_x · already=false · value_digest=vd · formula_digest=fd · computed_digest=cd · dataset_digest=dd · path=computed-numbers/num_x.json",
            "save digest text old text");
        check(save is not null && NumberText.SaveResultText(save) ==
            "recomputable=true · display=33.3% · value=0.333 · fresh_or_updated=false", "save result text old text");
        var savedAgain = NumberViewParser.Read<NumberSaveView>(Resp("{\"already\":true,\"id\":\"num_x\"}"));
        check(savedAgain is not null && NumberText.SaveResultText(savedAgain).EndsWith("fresh_or_updated=true"), "save already true text");

        var render = NumberViewParser.Read<NumberRenderView>(Resp("""
        {"formats":["md","html","docx"],"ast_digest":"ast","files":[{"format":"md","name":"result.md","bytes":21,"sha256":"sha"}],"computed":[{"id":"num_x","name":"east_share","display":"33.3%","value":"0.333","value_digest":"vd"}]}
        """));
        check(render is not null, "render parsed");
        if (render is null) return;
        var expected = string.Join("\n", new[]
        {
            "已渲染：formats=[\"md\",\"html\",\"docx\"] · ast_digest=ast",
            "  md → result.md · bytes=21 · sha256=sha",
            "  num_x east_share → display=33.3% · value=0.333 · value_digest=vd",
            "三格式同 AST 同节点同显示串；manifest 记录 value/display/value_digest/formula_digest/computed_digest。",
        });
        check(NumberText.RenderText(render) == expected, "render text old text");
    }

    private static void QuantityParsing(Action<bool, string> check)
    {
        var quantityJson = """
        {"id":"qty_x","value":"1234.5","unit":"m","dimension":"length","locale":"en-US","display":"1,234.5 m","value_digest":"vd","display_digest":"dd","precision":{"decimals":1,"rounding":"half_up","scale":"decimal"}}
        """;
        var valid = NumberViewParser.Read<NumberQuantityValidateView>(Resp("{\"valid\":true,\"quantity\":" + quantityJson + "}"));
        check(valid is not null && valid.Valid == true && valid.Quantity is not null, "quantity validate parsed");
        var q = valid?.Quantity;
        if (q is null) { check(false, "quantity node parsed"); return; }
        check(NumberText.QuantityResultText(q) ==
            "display=1,234.5 m · value=1234.5 · unit=m · dimension=length · locale=en-US", "quantity result old text");
        check(NumberText.QuantityDigestText(q) ==
            "id=qty_x · value_digest=vd · display_digest=dd · precision={\"decimals\":1,\"rounding\":\"half_up\",\"scale\":\"decimal\"}",
            "quantity digest old text");

        var parsed = NumberViewParser.Read<NumberQuantityParseView>(Resp("{\"locale\":\"en-US\",\"quantity\":" + quantityJson + ",\"roundtrip\":{\"display_equal\":true}}"));
        check(parsed is not null && parsed.Quantity is not null && parsed.Roundtrip?.DisplayEqual == true, "quantity parse parsed");
        var pq = parsed?.Quantity;
        check(pq is not null && NumberText.QuantityParseText(pq, parsed?.Roundtrip?.DisplayEqual == true, true) ==
            "round-trip display_equal=True · value=1234.5 · unit=m · precision={\"decimals\":1,\"rounding\":\"half_up\",\"scale\":\"decimal\"} · id=qty_x · 与预览同值/同单位/同精度/同摘要=True · value_digest=vd · display_digest=dd",
            "quantity parse old text (capital True/False)");
        var noRoundtrip = NumberViewParser.Read<NumberQuantityParseView>(Resp("{\"quantity\":" + quantityJson + "}"));
        check(noRoundtrip?.Roundtrip is null, "quantity parse missing roundtrip");
        if (pq is not null && noRoundtrip is not null)
            check(NumberText.QuantityParseText(pq, noRoundtrip.Roundtrip?.DisplayEqual == true, false).Contains("display_equal=False") &&
                NumberText.QuantityParseText(pq, false, false).Contains("同摘要=False"), "quantity parse bools capital False");
        check(NumberViewParser.Read<NumberQuantityValidateView>(Resp("{\"valid\":true}"))?.Quantity is null, "quantity missing node");
    }
}
