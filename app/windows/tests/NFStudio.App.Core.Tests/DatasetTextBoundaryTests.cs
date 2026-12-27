using System.Text.Json;
using NFStudio.App.Core.Domain.Dataset;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>coverage-gaps：DatasetText 展示文案的 null/缺失/非数组/非字符串 JSON 边界（不引入新规则，只固定既有降级语义）。</summary>
internal static class DatasetTextBoundaryTests
{
    public static void Run(Action<bool, string> check)
    {
        try { NodeAndCollections(check); } catch (Exception ex) { check(false, "dataset.text node crashed: " + ex.Message); }
        try { IssueAndColumns(check); } catch (Exception ex) { check(false, "dataset.text issue crashed: " + ex.Message); }
        try { DigestAndShowText(check); } catch (Exception ex) { check(false, "dataset.text digest crashed: " + ex.Message); }
        try { ResolvedAndRows(check); } catch (Exception ex) { check(false, "dataset.text resolved crashed: " + ex.Message); }
        try { RowsAndBindings(check); } catch (Exception ex) { check(false, "dataset.text bindings crashed: " + ex.Message); }
        try { RenderedAndManifest(check); } catch (Exception ex) { check(false, "dataset.text rendered crashed: " + ex.Message); }
    }

    private static CoreResponse Resp(string resultJson) => CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");
    private static T Read<T>(string resultJson) where T : class => DatasetJson.Read<T>(Resp(resultJson)) ?? throw new InvalidOperationException("bad typed view: " + typeof(T).Name + " " + resultJson);
    private static JsonElement El(string json) { using var doc = JsonDocument.Parse(json); return doc.RootElement.Clone(); }
    private static string Lf(string s) => s.Replace("\r\n", "\n");

    private static void NodeAndCollections(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse("{\"s\":\"hi\",\"n\":12.50,\"t\":true,\"f\":false,\"z\":null,\"o\":{\"a\":1},\"a\":[1,\"x\",true,null]}");
        var root = doc.RootElement;
        check(DatasetText.NodeText(root.GetProperty("s")) == "hi", "dataset.text NodeText string");
        check(DatasetText.NodeText(root.GetProperty("n")) == "12.50", "dataset.text NodeText number keeps raw lexical form");
        check(DatasetText.NodeText(root.GetProperty("t")) == "true" && DatasetText.NodeText(root.GetProperty("f")) == "false", "dataset.text NodeText booleans");
        check(DatasetText.NodeText(root.GetProperty("z")) == "", "dataset.text NodeText null is empty");
        check(DatasetText.NodeText(root.GetProperty("o")) == "{\"a\":1}" && DatasetText.NodeText(root.GetProperty("a")) == "[1,\"x\",true,null]", "dataset.text NodeText object/array raw JSON");
        check(DatasetText.NodeText((JsonElement?)null) == "", "dataset.text NodeText nullable null is empty");
        root.TryGetProperty("missing", out var undefined);
        check(undefined.ValueKind == JsonValueKind.Undefined && DatasetText.NodeText(undefined) == "", "dataset.text NodeText undefined is empty");
        check(DatasetText.RawOrNull((JsonElement?)null) is null && DatasetText.RawOrNull(root.GetProperty("z")) is null && DatasetText.RawOrNull(undefined) is null, "dataset.text RawOrNull absent/null is null");
        check(DatasetText.RawOrNull(root.GetProperty("n")) == "12.50" && DatasetText.RawOrNull(root.GetProperty("s")) == "\"hi\"", "dataset.text RawOrNull keeps raw JSON");
        check(DatasetText.JoinArray(null) == "" && DatasetText.JoinArray(root.GetProperty("o")) == "" && DatasetText.JoinArray(root.GetProperty("z")) == "", "dataset.text JoinArray non-array is empty");
        check(DatasetText.JoinArray(root.GetProperty("a")) == "1,x,true,", "dataset.text JoinArray maps each item through NodeText");
        check(DatasetText.ArrayCount(null) == 0 && DatasetText.ArrayCount(root.GetProperty("o")) == 0 && DatasetText.ArrayCount(root.GetProperty("a")) == 4, "dataset.text ArrayCount only counts arrays");
        check(DatasetText.Bool(true) == "true" && DatasetText.Bool(false) == "false" && DatasetText.Num(null) == "" && DatasetText.Num(42) == "42", "dataset.text Bool/Num scalar formats");
    }

    private static void IssueAndColumns(Action<bool, string> check)
    {
        var arrow = CoreUxText.Get("UxCode_Dataset_IssueFixArrow");
        var bare = Read<DatasetIssue>("{\"severity\":\"error\",\"message\":\"m\"}");
        check(DatasetText.IssueLine(bare) == "[]  : m" + arrow, "dataset.text IssueLine minimal/error severity omits optional prefixes");
        var nullSev = Read<DatasetIssue>("{\"code\":\"C\",\"severity\":null,\"path\":\"$.x\",\"message\":\"m\",\"fix\":\"f\"}");
        check(DatasetText.IssueLine(nullSev) == "[C] $.x : m" + arrow + "f", "dataset.text IssueLine null severity/absent position");

        var longDigest = Read<DatasetContractListItem>("{\"id\":\"c\",\"version\":\"1\",\"title\":\"T\",\"column_count\":2,\"contract_digest\":\"0123456789abcdefXYZ\",\"schema_digest\":\"fedcba9876543210QQ\",\"path\":\"p\"}");
        check(DatasetText.ContractLine(longDigest) == "c@1 · T · columns=2 · contract_digest=0123456789abcdef… · schema_digest=fedcba9876543210… · p", "dataset.text ContractLine truncates long digests with ellipsis");
        check(DatasetText.ContractLine(Read<DatasetContractListItem>("{}")) == "@ ·  · columns= · contract_digest= · schema_digest= · ", "dataset.text ContractLine missing optional fields");

        var nonArrayEnum = Read<DatasetContractColumnView>("{\"name\":\"x\",\"type\":\"string\",\"enum\":\"not-an-array\",\"pattern\":null}");
        check(DatasetText.ColumnDefinitionLine(nonArrayEnum) == "x:string", "dataset.text ColumnDefinitionLine ignores non-array enum and null pattern");
        var emptyDetail = Read<DatasetContractDetail>("{}");
        check(DatasetText.ContractColumnsText(emptyDetail) == "" && DatasetText.PrimaryKeyText(emptyDetail) == "", "dataset.text contract detail without columns/pk is empty");
        check(DatasetText.ContractShowDigestText(Read<DatasetContractShowView>("{}")) == "contract_digest= · schema_digest= · versions=", "dataset.text ContractShowDigestText missing values");
    }

    private static void DigestAndShowText(Action<bool, string> check)
    {
        var showNoVerify = Read<DatasetShowView>("{\"verify\":null}");
        var dsEmpty = Read<DatasetRecordView>("{}");
        check(DatasetText.DatasetShowDigestText(showNoVerify, dsEmpty) == "dataset= · dataset_digest= · rows_digest= · schema_digest= · source_digest= · verify=?", "dataset.text DatasetShowDigestText without verify shows ?");
        var showNoVerdict = Read<DatasetShowView>("{\"verify\":{}}");
        check(DatasetText.DatasetShowDigestText(showNoVerdict, dsEmpty) == "dataset= · dataset_digest= · rows_digest= · schema_digest= · source_digest= · verify=", "dataset.text DatasetShowDigestText verify without verdict shows empty verdict");

        var verifyNoChecks = Read<DatasetVerifyView>("{\"id\":\"x\",\"ok\":true}");
        check(DatasetText.VerifyDigestText(verifyNoChecks) == "verify x · ok=true · verdict= · checks=", "dataset.text VerifyDigestText absent checks is empty");
        var verifyNullChecks = Read<DatasetVerifyView>("{\"id\":null,\"verdict\":null,\"checks\":null}");
        check(DatasetText.VerifyDigestText(verifyNullChecks) == "verify  · ok=false · verdict= · checks=", "dataset.text VerifyDigestText null fields");
        var verifyNumberChecks = Read<DatasetVerifyView>("{\"id\":\"n\",\"ok\":true,\"checks\":5}");
        check(DatasetText.VerifyDigestText(verifyNumberChecks) == "verify n · ok=true · verdict= · checks=5", "dataset.text VerifyDigestText non-object checks keep raw JSON");

        var imported = Read<DatasetImportView>("{\"id\":\"ds\",\"dataset_digest\":\"dd\",\"rows_digest\":\"rd\",\"schema_digest\":\"sd\",\"source_digest\":\"src\",\"row_count\":3,\"already\":true}");
        check(DatasetText.ImportDigestText(imported) == "dataset_id=ds · dataset_digest=dd · rows_digest=rd · schema_digest=sd · source_digest=src · rows=3 · already=true", "dataset.text ImportDigestText populated");
        check(DatasetText.ImportDigestText(Read<DatasetImportView>("{}")) == "dataset_id= · dataset_digest= · rows_digest= · schema_digest= · source_digest= · rows= · already=false", "dataset.text ImportDigestText empty defaults");

        var withRows = Read<DatasetDataCheckView>("{\"valid\":true,\"format\":\"json\",\"row_count\":1,\"source_digest\":\"s\",\"dataset_digest\":\"d\",\"rows_digest\":null}");
        check(DatasetText.DataCheckDigestText(withRows) == "valid=true · format=json · rows=1 · source_digest=s · dataset_digest=d · rows_digest=", "dataset.text DataCheckDigestText dataset with null rows digest");
        check(DatasetText.DatasetLine(Read<DatasetListItem>("{}")) == " · slot= · contract=@ · rows= · state= · dataset_digest= · rows_digest= · schema_digest=", "dataset.text DatasetLine empty defaults");
        check(DatasetText.SlotLine(Read<DatasetSlotListItem>("{}")) == " · contract=@ · dataset_id= · bindings= · stale=false · dataset_digest=", "dataset.text SlotLine empty defaults");
        check(DatasetText.BindingLine(new DatasetBindingListItem("", "", "", "")) == " · slot= · target= · binding_digest=", "dataset.text BindingLine empty defaults");
    }

    private static void ResolvedAndRows(Action<bool, string> check)
    {
        check(DatasetText.ResolvedText(null) == "", "dataset.text ResolvedText null is empty");
        check(DatasetText.ResolvedText(Read<DatasetResolvedView>("{}")) == "", "dataset.text ResolvedText empty view is empty");
        foreach (var (json, expected) in new[] { ("42", "rendered text:\n42\n"), ("\"txt\"", "rendered text:\ntxt\n"), ("true", "rendered text:\ntrue\n"), ("false", "rendered text:\nfalse\n") })
            check(Lf(DatasetText.ResolvedText(Read<DatasetResolvedView>("{\"text\":" + json + "}"))) == expected, "dataset.text ResolvedText primitive " + json);
        check(DatasetText.ResolvedText(Read<DatasetResolvedView>("{\"text\":[1],\"kind\":null,\"row_count\":null}")) == "", "dataset.text ResolvedText non-primitive text ignored");
        var table = Read<DatasetResolvedView>("{\"table\":{\"columns\":[\"a\"],\"display_rows\":[\"skip\",[\"x\",1]]}}");
        check(Lf(DatasetText.ResolvedText(table)) == "table columns=a\n  | x | 1\n", "dataset.text ResolvedText skips non-array display rows");
        var badCols = Read<DatasetResolvedView>("{\"table\":{\"columns\":\"not-array\"}}");
        check(Lf(DatasetText.ResolvedText(badCols)) == "table columns=\n", "dataset.text ResolvedText non-array table columns joins empty");
        var ids = Read<DatasetResolvedView>("{\"row_identities\":[null,{\"row_number\":1,\"row_digest\":\"0123456789abcdefXYZ\",\"pk\":null}]}");
        check(Lf(DatasetText.ResolvedText(ids)) == "  row_number=1 row_digest=0123456789abcdef… pk=null\n", "dataset.text ResolvedText skips null identity and renders null pk literal");

        check(DatasetText.RowsValueText(null) == "", "dataset.text RowsValueText null rows is empty");
        check(DatasetText.RowsValueText(Read<DatasetBindingRowsView>("{\"mode\":null}")) == "" && DatasetText.RowsValueText(Read<DatasetBindingRowsView>("{\"mode\":\"unknown\"}")) == "", "dataset.text RowsValueText missing/unknown mode is empty");
        check(DatasetText.RowsValueText(Read<DatasetBindingRowsView>("{\"mode\":\"index\",\"indexes\":[0,2]}")) == "0,2", "dataset.text RowsValueText index mode");
        check(DatasetText.RowsValueText(Read<DatasetBindingRowsView>("{\"mode\":\"range\",\"start\":true,\"end\":null}")) == "true,", "dataset.text RowsValueText range uses NodeText semantics");
    }

    private static void RowsAndBindings(Action<bool, string> check)
    {
        var checkView = Read<DatasetBindingCheckView>("{\"valid\":true,\"binding_digest\":\"bd\",\"row_count\":3}");
        check(DatasetText.BindingCheckDigestText(checkView) == "valid=true · binding_digest=bd · rows=3", "dataset.text BindingCheckDigestText populated");
        check(DatasetText.BindingCheckDigestText(Read<DatasetBindingCheckView>("{}")) == "valid=false · binding_digest= · rows=", "dataset.text BindingCheckDigestText empty defaults");
        check(DatasetText.BindingCheckDigestText(Read<DatasetBindingCheckView>("{\"row_count\":null}")) == "valid=false · binding_digest= · rows=", "dataset.text BindingCheckDigestText null row count");

        var minimalSwap = Read<DatasetSwapPreviewView>("{}");
        check(Lf(DatasetText.SwapPreviewText(minimalSwap)) ==
            "can_swap=false · contract_same=false · swap_digest=\n" +
            CoreUxText.Get("UxCode_Dataset_SwapOldPrefix") + " · rows_digest=\n" +
            CoreUxText.Get("UxCode_Dataset_SwapNewPrefix") + " · rows_digest= · schema_digest=\n",
            "dataset.text SwapPreviewText empty/null refs");
        var oddSwap = Read<DatasetSwapPreviewView>("{\"bindings\":[1,{\"id\":\"b\",\"valid\":\"TRUE\",\"target\":null},{\"valid\":false}]}");
        check(Lf(DatasetText.SwapPreviewText(oddSwap)).EndsWith("  binding b · valid=true · \n  binding  · valid=false · \n", StringComparison.Ordinal),
            "dataset.text SwapPreviewText skips non-object binding and handles string truth/null target/missing id");
        var nonArrayBindings = Read<DatasetSwapPreviewView>("{\"bindings\":{}}");
        check(Lf(DatasetText.SwapPreviewText(nonArrayBindings)).Split('\n').Length == 4, "dataset.text SwapPreviewText ignores non-array bindings");
    }

    private static void RenderedAndManifest(Action<bool, string> check)
    {
        var minimal = Read<DatasetReassembleView>("{}");
        check(Lf(DatasetText.ReassembleText(minimal)) ==
            "ok=false · output_digest=\n" +
            "dataset_id= · dataset_digest= · rows_digest= · schema_digest=\n",
            "dataset.text ReassembleText empty dataset/previous/rendered");
        check(DatasetText.ReadRendered(null).Count == 0 && DatasetText.ReadRendered(El("\"text\"")).Count == 0 && DatasetText.ReadRendered(El("[]")).Count == 0, "dataset.text ReadRendered non-object is empty");
        var entries = DatasetText.ReadRendered(El("{\"n\":42,\"t\":true,\"f\":false,\"tg\":{\"columns\":\"bad\"},\"rows\":{\"columns\":[\"a\"],\"display_rows\":[\"bad\",[\"x\",1]]},\"nullcols\":{\"columns\":null},\"noc\":{}}"));
        check(entries.Count == 7, "dataset.text ReadRendered keeps one entry per rendered key");
        var byKey = entries.ToDictionary(e => e.Key, e => e);
        check(byKey["n"].Kind == DatasetRenderedKind.Text && byKey["n"].Text == "42", "dataset.text ReadRendered number becomes text");
        check(byKey["t"].Kind == DatasetRenderedKind.Text && byKey["t"].Text == "true" && byKey["f"].Text == "false", "dataset.text ReadRendered booleans become text");
        check(byKey["tg"].Kind == DatasetRenderedKind.Table && byKey["tg"].Columns.Count == 0 && byKey["tg"].DisplayRows.Count == 0, "dataset.text ReadRendered object with non-array columns is a table with no columns");
        check(byKey["rows"].Kind == DatasetRenderedKind.Table && byKey["rows"].Columns.SequenceEqual(new[] { "a" }) && byKey["rows"].DisplayRows.Count == 1 && byKey["rows"].DisplayRows[0].SequenceEqual(new[] { "x", "1" }), "dataset.text ReadRendered table skips non-array rows");
        check(byKey["nullcols"].Kind == DatasetRenderedKind.Raw && byKey["nullcols"].RawJson == "{\"columns\":null}", "dataset.text ReadRendered null columns is raw");
        check(byKey["noc"].Kind == DatasetRenderedKind.Raw && byKey["noc"].RawJson == "{}", "dataset.text ReadRendered object without columns is raw");
        var withTable = Read<DatasetReassembleView>("{\"rendered\":{\"t\":{\"columns\":[\"a\"],\"display_rows\":[\"skip\",[\"x\"]]}}}");
        check(Lf(DatasetText.ReassembleText(withTable)).Contains("rendered[t] table columns=a\n  | x\n", StringComparison.Ordinal), "dataset.text ReassembleText renders table rows only for arrays");

        var emptyManifest = Read<DatasetManifestView>("{}");
        check(Lf(DatasetText.ManifestText(emptyManifest)) ==
            "manifest_digest= · count= · invalid=0\n" +
            "contracts=0 · datasets=0 · slots=0 · bindings=0 · outputs=0\n",
            "dataset.text ManifestText null collections default to empty");
    }
}
