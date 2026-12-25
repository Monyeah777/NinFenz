using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.OfflineTaskPackage;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：OfflineTaskPackagePage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / PageUi.Truth / as 对象 / is 数组 / Count / ToJsonString 的读取语义。</summary>
internal static class OfflineTaskPackageViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            ExportShape(check);
            InspectShape(check);
            VerifyShape(check);
            ListShape(check);
            RunResultShape(check);
            ImportResultShape(check);
            ConfirmShape(check);
            ResultShowShape(check);
            ResultVerifyShape(check);
            ResultListShape(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "OfflineTaskPackageViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-OTP-001\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch (Exception) { return node.ToJsonString(); }
    }

    private static bool LegacyTruth(JsonNode? node)
    {
        if (node is null) return false;
        if (node is JsonValue v)
        {
            try { if (v.TryGetValue<bool>(out var b)) return b; } catch (Exception) { }
            try { if (v.TryGetValue<string>(out var s)) return string.Equals(s, "true", StringComparison.OrdinalIgnoreCase); } catch (Exception) { }
        }
        return false;
    }

    private static bool Throws<T>(Action action) where T : Exception
    {
        try { action(); return false; }
        catch (T) { return true; }
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        foreach (var json in new[]
        {
            "null", "\"hi\"", "12", "1.5", "true", "false",
            "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"中文\\n\""
        })
        {
            var legacy = LegacyS(JsonNode.Parse(json));
            check(OfflineTaskPackageText.Text(El(json)) == legacy, "offline text matches legacy S: " + json);
        }
        check(OfflineTaskPackageText.Text((JsonElement?)null) == "", "offline text missing null empty");
        check(OfflineTaskPackageText.Text(El("null")) == "", "offline text json null empty");
        check(OfflineTaskPackageText.Text(El("\"hi\"")) == "hi", "offline text string raw");
        check(OfflineTaskPackageText.Text(El("12")) == "12", "offline text number");
        check(OfflineTaskPackageText.Text(El("true")) == "true", "offline text bool");
        check(OfflineTaskPackageText.Text(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "offline text object compact json");
        check(OfflineTaskPackageText.Text(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "offline text array compact json");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"arr\":[1,2]}");
        check(OfflineTaskPackageText.Text(obj, "a") == "x", "offline str string raw");
        check(OfflineTaskPackageText.Text(obj, "n") == "3", "offline str number text");
        check(OfflineTaskPackageText.Text(obj, "b") == "false", "offline str bool text");
        check(OfflineTaskPackageText.Text(obj, "o") == "{\"k\":1}", "offline str object compact");
        check(OfflineTaskPackageText.Text(obj, "arr") == "[1,2]", "offline str array compact");
        check(OfflineTaskPackageText.Text(obj, "missing") == "", "offline str missing empty");
        check(OfflineTaskPackageText.Text(El("[]"), "a") == "", "offline str non-object empty");

        foreach (var json in new[]
        {
            "null", "true", "false", "\"true\"", "\"TRUE\"", "\"True\"", "\"false\"",
            "\"yes\"", "1", "0", "{}", "[]", "\"\""
        })
        {
            check(OfflineTaskPackageText.Truth(El(json)) == LegacyTruth(JsonNode.Parse(json)), "offline truth matches legacy: " + json);
        }
        check(OfflineTaskPackageText.Truth(obj, "missing") == false, "offline truth missing false");
        check(OfflineTaskPackageText.Truth(El("{\"b\":true}"), "b"), "offline truth obj bool true");
        check(OfflineTaskPackageText.Truth(El("{\"b\":\"true\"}"), "b"), "offline truth obj string true");
        check(!OfflineTaskPackageText.Truth(El("{\"b\":\"false\"}"), "b"), "offline truth obj string false");

        check(OfflineTaskPackageText.Object(El("{\"summary\":{\"a\":1}}"), "summary") is not null, "offline object helper");
        check(OfflineTaskPackageText.Object(El("{\"summary\":[]}"), "summary") is null, "offline object helper non-object null");
        check(OfflineTaskPackageText.Object(El("{\"summary\":null}"), "summary") is null, "offline object helper null null");

        foreach (var json in new[] { "null", "{\"a\":1}", "\"x\"", "[1,2]", "false" })
        {
            var node = JsonNode.Parse("{\"human_confirm\":" + json + "}")?["human_confirm"];
            var legacy = node?.ToJsonString() ?? "null";
            check(OfflineTaskPackageText.CompactOr(El("{\"human_confirm\":" + json + "}"), "human_confirm", "null") == legacy,
                "offline compact matches legacy ToJsonString: " + json);
        }
        check(OfflineTaskPackageText.CompactOr(El("{}"), "human_confirm", "null") == "null", "offline compact missing fallback");

        var items = OfflineTaskPackageText.ArrayItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a");
        check(items.Count == 3, "offline array items keeps all elements");
        check(items[0].GetProperty("k").GetInt32() == 1, "offline array items keeps object");
        check(OfflineTaskPackageText.Text(items[1], "k") == "", "offline array items scalar reads empty");
        check(OfflineTaskPackageText.ArrayItems(El("{\"a\":{}}"), "a").Count == 0, "offline array items non-array empty");
        var objects = OfflineTaskPackageText.ObjectItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a");
        check(objects.Count == 1 && objects[0].GetProperty("k").GetInt32() == 1, "offline object items skips non-object");
        check(OfflineTaskPackageText.ArrayCount(El("{\"a\":[\"x\",1,null]}"), "a") == 3, "offline array count raw");
        check(OfflineTaskPackageText.ArrayCount(El("{\"a\":{}}"), "a") == 0, "offline array count non-array zero");

        check(OfflineTaskPackageText.Root(Resp("{\"a\":1}")) is not null, "offline root object element");
        check(OfflineTaskPackageText.Root(Resp("[]")) is null, "offline root array null");
        check(OfflineTaskPackageText.Root(Resp("\"x\"")) is null, "offline root scalar null");
        check(OfflineTaskPackageText.Root(ErrorResp()) is null, "offline root error envelope null");
    }

    private static void ExportShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-offline-task-package-export/1","ok":true,"package_id":"otp_0123456789abcdef",
             "package_digest":"pd","task_digest":"td","context_digest":"cd","profile_digest":"pf",
             "zip_path":"task-packages/otp_0123456789abcdef.zip","zip_sha256":"zs","zip_bytes":123,
             "file_count":6,"input_count":2,"already":false,"export_digest":"ed"}
            """;
        var exp = OfflineTaskPackageViewParser.Export(Resp(json));
        check(exp is not null, "offline export parsed");
        if (exp is null) return;
        check(exp.PackageId == "otp_0123456789abcdef", "offline export package id");
        check(exp.PackageDigest == "pd" && exp.TaskDigest == "td", "offline export package task digest");
        check(exp.ContextDigest == "cd" && exp.ProfileDigest == "pf", "offline export context profile digest");
        check(exp.ZipPath == "task-packages/otp_0123456789abcdef.zip" && exp.ZipSha256 == "zs", "offline export zip path sha");
        check(exp.ZipBytes == "123" && exp.FileCount == "6" && exp.InputCount == "2", "offline export counts text");
        check(exp.Already == "false" && exp.ExportDigest == "ed", "offline export already digest");
        var defaults = OfflineTaskPackageViewParser.Export(Resp("{}"));
        check(defaults is not null, "offline export defaults parsed");
        if (defaults is not null)
        {
            check(defaults.PackageId == "" && defaults.PackageDigest == "" && defaults.ZipBytes == "", "offline export defaults empty");
            check(defaults.Already == "" && defaults.ExportDigest == "", "offline export defaults already empty");
        }
    }

    private static void InspectShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-offline-task-package-inspect/1","zip_sha256":"zs","inspect_digest":"idg",
             "summary":{"package_id":"otp_x","package_digest":"pd","task_digest":"td","context_digest":"cd",
                        "profile_digest":"pf","file_count":6,"input_count":2},
             "entries":[{"role":"manifest","path":"manifest.json","bytes":12},
                        {"role":"task","path":"payload/task.json","bytes":34}]}
            """;
        var ins = OfflineTaskPackageViewParser.Inspect(Resp(json));
        check(ins is not null, "offline inspect parsed");
        if (ins is null) return;
        check(ins.ZipSha256 == "zs" && ins.InspectDigest == "idg", "offline inspect zip sha inspect digest");
        check(ins.Summary is not null, "offline inspect summary parsed");
        if (ins.Summary is not null)
        {
            check(ins.Summary.PackageId == "otp_x" && ins.Summary.PackageDigest == "pd", "offline inspect summary package id digest");
            check(ins.Summary.TaskDigest == "td" && ins.Summary.ContextDigest == "cd" && ins.Summary.ProfileDigest == "pf", "offline inspect summary digests");
            check(ins.Summary.FileCount == "6" && ins.Summary.InputCount == "2", "offline inspect summary counts");
        }
        check(ins.Entries.Count == 2, "offline inspect entries count");
        check(ins.Entries[0].Role == "manifest" && ins.Entries[0].Path == "manifest.json" && ins.Entries[0].Bytes == "12", "offline inspect entry fields");
        check(ins.Entries[1].Role == "task" && ins.Entries[1].Bytes == "34", "offline inspect second entry");

        var defaults = OfflineTaskPackageViewParser.Inspect(Resp("{}"));
        check(defaults is not null, "offline inspect defaults parsed");
        if (defaults is not null)
        {
            check(defaults.Summary is null && defaults.Entries.Count == 0, "offline inspect defaults no summary entries");
            check(defaults.ZipSha256 == "" && defaults.InspectDigest == "", "offline inspect defaults empty");
        }
        var nonObject = OfflineTaskPackageViewParser.Inspect(Resp("{\"summary\":\"oops\",\"entries\":{}}"));
        check(nonObject is not null && nonObject.Summary is null && nonObject.Entries.Count == 0, "offline inspect non-object summary entries");
        var mixed = OfflineTaskPackageViewParser.Inspect(Resp("{\"summary\":[],\"entries\":[{\"role\":\"manifest\"},\"junk\",null,{\"path\":\"p\"}]}"));
        check(mixed is not null && mixed.Entries.Count == 2, "offline inspect entries skip non-object");
        if (mixed is not null)
        {
            check(mixed.Entries[0].Role == "manifest" && mixed.Entries[0].Path == "" && mixed.Entries[0].Bytes == "", "offline inspect entry missing fields empty");
            check(mixed.Entries[1].Path == "p" && mixed.Entries[1].Role == "", "offline inspect second entry partial empty");
        }
    }

    private static void VerifyShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-offline-task-package-verify/1","ok":true,
             "package_digest":"pd","recomputed_package_digest":"pd2",
             "task_digest":"td","recomputed_task_digest":"td2",
             "context_digest":"cd","recomputed_context_digest":"cd2",
             "profile_digest":"pf","recomputed_profile_digest":"pf2",
             "files_checked":6,"inputs_checked":2,"verify_digest":"vd",
             "issues":[{"code":"NF-OTP-041","path":"payload/task.json","message":"digest mismatch","fix":"re-export"}]}
            """;
        var ver = OfflineTaskPackageViewParser.Verify(Resp(json));
        check(ver is not null, "offline verify parsed");
        if (ver is null) return;
        check(ver.Ok == "true" && ver.OkValue, "offline verify ok text truth");
        check(ver.PackageDigest == "pd" && ver.RecomputedPackageDigest == "pd2", "offline verify package digest pair");
        check(ver.TaskDigest == "td" && ver.RecomputedTaskDigest == "td2", "offline verify task digest pair");
        check(ver.ContextDigest == "cd" && ver.RecomputedContextDigest == "cd2", "offline verify context digest pair");
        check(ver.ProfileDigest == "pf" && ver.RecomputedProfileDigest == "pf2", "offline verify profile digest pair");
        check(ver.FilesChecked == "6" && ver.InputsChecked == "2" && ver.VerifyDigest == "vd", "offline verify counts digest");
        check(ver.Issues.Count == 1 && ver.Issues[0].Code == "NF-OTP-041", "offline verify issue parsed");
        check(ver.Issues[0].Path == "payload/task.json" && ver.Issues[0].Message == "digest mismatch" && ver.Issues[0].Fix == "re-export", "offline verify issue fields");

        var defaults = OfflineTaskPackageViewParser.Verify(Resp("{}"));
        check(defaults is not null && defaults.Ok == "" && !defaults.OkValue, "offline verify defaults empty");
        if (defaults is not null)
        {
            check(defaults.Issues.Count == 0 && defaults.RecomputedPackageDigest == "" && defaults.VerifyDigest == "", "offline verify defaults no issues");
        }
        var stringTrue = OfflineTaskPackageViewParser.Verify(Resp("{\"ok\":\"TRUE\"}"));
        check(stringTrue is not null && stringTrue.OkValue && stringTrue.Ok == "TRUE", "offline verify string truth true");
        var numberOk = OfflineTaskPackageViewParser.Verify(Resp("{\"ok\":1}"));
        check(numberOk is not null && !numberOk.OkValue && numberOk.Ok == "1", "offline verify number ok text not truth");
        var falseOk = OfflineTaskPackageViewParser.Verify(Resp("{\"ok\":false}"));
        check(falseOk is not null && !falseOk.OkValue && falseOk.Ok == "false", "offline verify bool false text");
        var nonArray = OfflineTaskPackageViewParser.Verify(Resp("{\"issues\":{},\"ok\":true}"));
        check(nonArray is not null && nonArray.Issues.Count == 0, "offline verify non-array issues empty");
        var mixed = OfflineTaskPackageViewParser.Verify(Resp("{\"issues\":[{\"code\":\"x\"},\"junk\",null],\"ok\":false}"));
        check(mixed is not null && mixed.Issues.Count == 1 && mixed.Issues[0].Code == "x" && mixed.Issues[0].Fix == "", "offline verify issues skip non-object");
    }

    private static void ListShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-offline-task-package-list/1","count":2,"list_digest":"ld",
             "packages":[{"package_id":"otp_a","package_digest":"pda","task_id":"st_a","zip_path":"task-packages/otp_a.zip","zip_bytes":100},
                         {"package_id":"otp_b","package_digest":"pdb","task_id":"st_b","zip_path":"task-packages/otp_b.zip","zip_bytes":200}],
             "invalid":[{"path":"task-packages/bad.zip","code":"NF-OTP-030","message":"bad zip"},"junk",null]}
            """;
        var list = OfflineTaskPackageViewParser.List(Resp(json));
        check(list is not null, "offline list parsed");
        if (list is null) return;
        check(list.Count == "2" && list.ListDigest == "ld", "offline list count digest");
        check(list.InvalidCount == 3, "offline list invalid count raw");
        check(list.Invalid.Count == 1, "offline list invalid skips non-object");
        check(list.Invalid[0].Path == "task-packages/bad.zip" && list.Invalid[0].Code == "NF-OTP-030" && list.Invalid[0].Message == "bad zip", "offline list invalid fields");
        check(list.Invalid[0].Fix == "", "offline list invalid missing fix empty");
        check(list.Packages.Count == 2, "offline list packages count");
        check(list.Packages[0].PackageId == "otp_a" && list.Packages[0].PackageDigest == "pda", "offline list package id digest");
        check(list.Packages[0].TaskId == "st_a" && list.Packages[0].ZipPath == "task-packages/otp_a.zip" && list.Packages[0].ZipBytes == "100", "offline list package task zip bytes");
        check(list.Packages[1].PackageId == "otp_b" && list.Packages[1].ZipBytes == "200", "offline list second package");

        var defaults = OfflineTaskPackageViewParser.List(Resp("{}"));
        check(defaults is not null, "offline list defaults parsed");
        if (defaults is not null)
        {
            check(defaults.Count == "" && defaults.ListDigest == "" && defaults.InvalidCount == 0, "offline list defaults empty");
            check(defaults.Packages.Count == 0 && defaults.Invalid.Count == 0, "offline list defaults no arrays");
        }
        var nonArray = OfflineTaskPackageViewParser.List(Resp("{\"packages\":{},\"invalid\":{\"a\":1}}"));
        check(nonArray is not null && nonArray.Packages.Count == 0 && nonArray.InvalidCount == 0 && nonArray.Invalid.Count == 0, "offline list non-array zero");
        var mixed = OfflineTaskPackageViewParser.List(Resp("{\"packages\":[{\"package_id\":\"x\"},\"junk\",null]}"));
        check(mixed is not null && mixed.Packages.Count == 1 && mixed.Packages[0].PackageId == "x" && mixed.Packages[0].ZipBytes == "", "offline list packages skip non-object");
    }

    private static void RunResultShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-result/1","id":"otr_0123456789abcdef","status":"completed","human_confirm":null,
             "result_digest":"rd","output_digest":"od","provider":"local-stub","model":"stub-1"}
            """;
        var rr = OfflineTaskPackageViewParser.RunResult(Resp(json));
        check(rr is not null, "offline runresult parsed");
        if (rr is null) return;
        check(rr.Id == "otr_0123456789abcdef" && rr.Status == "completed", "offline runresult id status");
        check(rr.HumanConfirm == "", "offline runresult null human_confirm text empty");
        check(rr.ResultDigest == "rd" && rr.OutputDigest == "od", "offline runresult digests");
        check(rr.Provider == "local-stub" && rr.Model == "stub-1", "offline runresult provider model");

        var boolTrue = OfflineTaskPackageViewParser.RunResult(Resp("{\"human_confirm\":true,\"status\":\"completed\"}"));
        check(boolTrue is not null && boolTrue.HumanConfirm == "true", "offline runresult bool human_confirm text");
        var defaults = OfflineTaskPackageViewParser.RunResult(Resp("{}"));
        check(defaults is not null && defaults.Id == "" && defaults.Status == "" && defaults.HumanConfirm == "" && defaults.Provider == "", "offline runresult defaults empty");
    }

    private static void ImportResultShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-result-import/1","result_id":"otr_x","accepted":true,"already":false,
             "status":"confirmed","human_confirmed":true,
             "result_digest":"rd","output_digest":"od","package_digest":"pd","task_digest":"td","context_digest":"cd",
             "result_path":"task-results/otr_x.json","import_digest":"idg",
             "human_confirm":{"confirmed_by":"alice","at":"T","reason":"reviewed","confirm_digest":"cdg"}}
            """;
        var imp = OfflineTaskPackageViewParser.ImportResult(Resp(json));
        check(imp is not null, "offline importresult parsed");
        if (imp is null) return;
        check(imp.ResultId == "otr_x" && imp.Accepted == "true" && imp.Already == "false", "offline importresult ids flags");
        check(imp.Status == "confirmed" && imp.HumanConfirmed == "true" && imp.HumanConfirmedValue, "offline importresult confirmed text truth");
        check(imp.ResultDigest == "rd" && imp.OutputDigest == "od" && imp.PackageDigest == "pd" && imp.TaskDigest == "td" && imp.ContextDigest == "cd", "offline importresult digests");
        check(imp.ResultPath == "task-results/otr_x.json" && imp.ImportDigest == "idg", "offline importresult path import digest");
        check(imp.HumanConfirm is not null, "offline importresult human_confirm parsed");
        if (imp.HumanConfirm is not null)
        {
            check(imp.HumanConfirm.ConfirmedBy == "alice" && imp.HumanConfirm.At == "T", "offline importresult confirmed by at");
            check(imp.HumanConfirm.Reason == "reviewed" && imp.HumanConfirm.ConfirmDigest == "cdg", "offline importresult reason confirm digest");
        }

        var pending = OfflineTaskPackageViewParser.ImportResult(Resp("{\"status\":\"pending_confirmation\",\"human_confirmed\":false}"));
        check(pending is not null && pending.HumanConfirmed == "false" && !pending.HumanConfirmedValue && pending.HumanConfirm is null, "offline importresult pending not confirmed");
        var stringTrue = OfflineTaskPackageViewParser.ImportResult(Resp("{\"human_confirmed\":\"TRUE\"}"));
        check(stringTrue is not null && stringTrue.HumanConfirmedValue && stringTrue.HumanConfirmed == "TRUE", "offline importresult string truth true");
        var numberTruth = OfflineTaskPackageViewParser.ImportResult(Resp("{\"human_confirmed\":1}"));
        check(numberTruth is not null && !numberTruth.HumanConfirmedValue && numberTruth.HumanConfirmed == "1", "offline importresult number truth false");
        var nonObjectConfirm = OfflineTaskPackageViewParser.ImportResult(Resp("{\"human_confirm\":\"oops\",\"human_confirmed\":true}"));
        check(nonObjectConfirm is not null && nonObjectConfirm.HumanConfirm is null && nonObjectConfirm.HumanConfirmedValue, "offline importresult non-object human_confirm null");
        var defaults = OfflineTaskPackageViewParser.ImportResult(Resp("{}"));
        check(defaults is not null && defaults.ResultId == "" && defaults.HumanConfirm is null && !defaults.HumanConfirmedValue, "offline importresult defaults parsed");
    }

    private static void ConfirmShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-confirmation/1","status":"confirmed","already":false,
             "human_confirm":{"confirmed_by":"alice","at":"T2","reason":"looks good","confirm_digest":"cdg"},
             "confirmation_path":"task-results/otr_x.confirm.json","result_digest":"rd","receipt_digest":"rct"}
            """;
        var cf = OfflineTaskPackageViewParser.Confirm(Resp(json));
        check(cf is not null, "offline confirm parsed");
        if (cf is null) return;
        check(cf.Status == "confirmed" && cf.Already == "false", "offline confirm status already");
        check(cf.ConfirmationPath == "task-results/otr_x.confirm.json" && cf.ResultDigest == "rd" && cf.ReceiptDigest == "rct", "offline confirm path digests");
        check(cf.HumanConfirm is not null, "offline confirm human_confirm parsed");
        if (cf.HumanConfirm is not null)
        {
            check(cf.HumanConfirm.ConfirmedBy == "alice" && cf.HumanConfirm.At == "T2", "offline confirm by at");
            check(cf.HumanConfirm.Reason == "looks good" && cf.HumanConfirm.ConfirmDigest == "cdg", "offline confirm reason digest");
        }
        var defaults = OfflineTaskPackageViewParser.Confirm(Resp("{}"));
        check(defaults is not null && defaults.Status == "" && defaults.HumanConfirm is null && defaults.ReceiptDigest == "", "offline confirm defaults empty");
        var nonObject = OfflineTaskPackageViewParser.Confirm(Resp("{\"human_confirm\":[],\"status\":\"confirmed\"}"));
        check(nonObject is not null && nonObject.HumanConfirm is null && nonObject.Status == "confirmed", "offline confirm non-object human_confirm null");
    }

    private static void ResultShowShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-result/1","id":"otr_x","status":"confirmed",
             "human_confirm":{"confirmed_by":"alice","at":"T2","reason":"looks good","confirm_digest":"cdg"},
             "result_digest":"rd","output_digest":"od","provider":"local-stub","model":"stub-1"}
            """;
        var show = OfflineTaskPackageViewParser.ResultShow(Resp(json));
        check(show is not null, "offline resultshow parsed");
        if (show is null) return;
        check(show.Id == "otr_x" && show.Status == "confirmed", "offline resultshow id status");
        check(show.ResultDigest == "rd" && show.OutputDigest == "od" && show.Provider == "local-stub" && show.Model == "stub-1", "offline resultshow digests provider model");
        var legacy = JsonNode.Parse(json)?["human_confirm"]?.ToJsonString() ?? "null";
        check(show.HumanConfirmJson == legacy && show.HumanConfirmJson.StartsWith("{", StringComparison.Ordinal), "offline resultshow human_confirm compact json");

        var nullConfirm = OfflineTaskPackageViewParser.ResultShow(Resp("{\"id\":\"otr_y\",\"human_confirm\":null}"));
        check(nullConfirm is not null && nullConfirm.HumanConfirmJson == "null", "offline resultshow null human_confirm display null");
        var missingConfirm = OfflineTaskPackageViewParser.ResultShow(Resp("{}"));
        check(missingConfirm is not null && missingConfirm.HumanConfirmJson == "null" && missingConfirm.Id == "", "offline resultshow missing human_confirm display null");
        var stringConfirm = OfflineTaskPackageViewParser.ResultShow(Resp("{\"human_confirm\":\"x\"}"));
        check(stringConfirm is not null && stringConfirm.HumanConfirmJson == "\"x\"", "offline resultshow string human_confirm json quoted");
        var arrayConfirm = OfflineTaskPackageViewParser.ResultShow(Resp("{\"human_confirm\":[1,true]}"));
        check(arrayConfirm is not null && arrayConfirm.HumanConfirmJson == "[1,true]", "offline resultshow array human_confirm compact");
    }

    private static void ResultVerifyShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-result-verify/1","ok":true,"status":"confirmed","human_confirmed":true,
             "result_digest":"rd","recomputed_result_digest":"rd2",
             "output_digest":"od","recomputed_output_digest":"od2",
             "confirm_digest":"cdg","recomputed_confirm_digest":"cdg2",
             "confirmation_path":"task-results/otr_x.confirm.json",
             "issues":[{"code":"NF-OTP-048","path":"task-results/otr_x.json","message":"tampered","fix":"restore"}]}
            """;
        var rv = OfflineTaskPackageViewParser.ResultVerify(Resp(json));
        check(rv is not null, "offline resultverify parsed");
        if (rv is null) return;
        check(rv.Ok == "true" && rv.OkValue, "offline resultverify ok text truth");
        check(rv.Status == "confirmed" && rv.HumanConfirmed == "true", "offline resultverify status human_confirmed");
        check(rv.ResultDigest == "rd" && rv.RecomputedResultDigest == "rd2", "offline resultverify result digest pair");
        check(rv.OutputDigest == "od" && rv.RecomputedOutputDigest == "od2", "offline resultverify output digest pair");
        check(rv.ConfirmDigest == "cdg" && rv.RecomputedConfirmDigest == "cdg2", "offline resultverify confirm digest pair");
        check(rv.ConfirmationPath == "task-results/otr_x.confirm.json", "offline resultverify confirmation path");
        check(rv.Issues.Count == 1 && rv.Issues[0].Code == "NF-OTP-048" && rv.Issues[0].Fix == "restore", "offline resultverify issue fields");

        var defaults = OfflineTaskPackageViewParser.ResultVerify(Resp("{}"));
        check(defaults is not null && defaults.Ok == "" && !defaults.OkValue && defaults.Issues.Count == 0, "offline resultverify defaults empty");
        if (defaults is not null) check(defaults.RecomputedConfirmDigest == "" && defaults.ConfirmationPath == "", "offline resultverify defaults digests empty");
        var stringTrue = OfflineTaskPackageViewParser.ResultVerify(Resp("{\"ok\":\"true\"}"));
        check(stringTrue is not null && stringTrue.OkValue && stringTrue.Ok == "true", "offline resultverify string truth true");
        var numberOk = OfflineTaskPackageViewParser.ResultVerify(Resp("{\"ok\":1}"));
        check(numberOk is not null && !numberOk.OkValue && numberOk.Ok == "1", "offline resultverify number ok text not truth");
        var nonArray = OfflineTaskPackageViewParser.ResultVerify(Resp("{\"issues\":{},\"ok\":false}"));
        check(nonArray is not null && nonArray.Issues.Count == 0 && !nonArray.OkValue, "offline resultverify non-array issues empty");
        var mixed = OfflineTaskPackageViewParser.ResultVerify(Resp("{\"issues\":[{\"code\":\"x\"},\"junk\",null]}"));
        check(mixed is not null && mixed.Issues.Count == 1 && mixed.Issues[0].Code == "x" && mixed.Issues[0].Path == "", "offline resultverify issues skip non-object");
    }

    private static void ResultListShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-result-list/1","count":2,"list_digest":"ld",
             "results":[{"result_id":"otr_a","status":"confirmed","human_confirmed":true,"confirmed_by":"alice",
                         "package_id":"otp_a","output_digest":"od","path":"task-results/otr_a.json"},
                        {"result_id":"otr_b","status":"pending_confirmation","human_confirmed":false,"confirmed_by":"",
                         "package_id":"otp_b","output_digest":"od2","path":"task-results/otr_b.json"}],
             "invalid":[{"path":"task-results/bad.json","code":"NF-OTP-048","message":"tampered"},"junk",null]}
            """;
        var rl = OfflineTaskPackageViewParser.ResultList(Resp(json));
        check(rl is not null, "offline resultlist parsed");
        if (rl is null) return;
        check(rl.Count == "2" && rl.ListDigest == "ld", "offline resultlist count digest");
        check(rl.InvalidCount == 3 && rl.Invalid.Count == 1, "offline resultlist invalid count raw objects only");
        check(rl.Invalid[0].Path == "task-results/bad.json" && rl.Invalid[0].Code == "NF-OTP-048" && rl.Invalid[0].Message == "tampered", "offline resultlist invalid fields");
        check(rl.Results.Count == 2, "offline resultlist results count");
        check(rl.Results[0].ResultId == "otr_a" && rl.Results[0].Status == "confirmed" && rl.Results[0].HumanConfirmed == "true", "offline resultlist first result");
        check(rl.Results[0].ConfirmedBy == "alice" && rl.Results[0].PackageId == "otp_a" && rl.Results[0].OutputDigest == "od" && rl.Results[0].Path == "task-results/otr_a.json", "offline resultlist first result fields");
        check(rl.Results[1].ResultId == "otr_b" && rl.Results[1].Status == "pending_confirmation" && rl.Results[1].HumanConfirmed == "false", "offline resultlist second result");
        check(rl.Results[1].ConfirmedBy == "" && rl.Results[1].PackageId == "otp_b", "offline resultlist second result empty by");

        var defaults = OfflineTaskPackageViewParser.ResultList(Resp("{}"));
        check(defaults is not null, "offline resultlist defaults parsed");
        if (defaults is not null)
        {
            check(defaults.Count == "" && defaults.ListDigest == "" && defaults.InvalidCount == 0, "offline resultlist defaults empty");
            check(defaults.Results.Count == 0 && defaults.Invalid.Count == 0, "offline resultlist defaults no arrays");
        }
        var nonArray = OfflineTaskPackageViewParser.ResultList(Resp("{\"results\":{},\"invalid\":{}}"));
        check(nonArray is not null && nonArray.Results.Count == 0 && nonArray.InvalidCount == 0, "offline resultlist non-array zero");
        var mixed = OfflineTaskPackageViewParser.ResultList(Resp("{\"results\":[{\"result_id\":\"x\"},\"junk\",null]}"));
        check(mixed is not null && mixed.Results.Count == 1 && mixed.Results[0].ResultId == "x" && mixed.Results[0].Path == "", "offline resultlist results skip non-object");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new OfflineTaskPackagePageViewModel();
        check(vm.LastExport is null && vm.LastInspect is null && vm.LastVerify is null && vm.LastList is null, "offline vm starts empty");
        check(vm.LastRunResult is null && vm.LastImportResult is null && vm.LastConfirm is null, "offline vm starts empty results");
        check(vm.LastResultShow is null && vm.LastResultVerify is null && vm.LastResultList is null, "offline vm starts empty read results");

        var export = OfflineTaskPackageViewParser.Export(Resp("{\"package_id\":\"otp_x\"}"))!;
        vm.AcceptExport(export);
        check(vm.LastExport == export, "offline vm accepts export");
        var inspect = OfflineTaskPackageViewParser.Inspect(Resp("{}"))!;
        vm.AcceptInspect(inspect);
        check(vm.LastInspect == inspect, "offline vm accepts inspect");
        var verify = OfflineTaskPackageViewParser.Verify(Resp("{\"ok\":true}"))!;
        vm.AcceptVerify(verify);
        check(vm.LastVerify == verify, "offline vm accepts verify");
        var list = OfflineTaskPackageViewParser.List(Resp("{\"packages\":[{\"package_id\":\"a\"}]}"))!;
        vm.AcceptList(list);
        check(vm.LastList == list && vm.LastList.Packages.Count == 1, "offline vm accepts list");
        var runResult = OfflineTaskPackageViewParser.RunResult(Resp("{\"id\":\"otr_x\"}"))!;
        vm.AcceptRunResult(runResult);
        check(vm.LastRunResult == runResult, "offline vm accepts run result");
        var importResult = OfflineTaskPackageViewParser.ImportResult(Resp("{\"result_id\":\"otr_x\"}"))!;
        vm.AcceptImportResult(importResult);
        check(vm.LastImportResult == importResult, "offline vm accepts import result");
        var confirm = OfflineTaskPackageViewParser.Confirm(Resp("{\"status\":\"confirmed\"}"))!;
        vm.AcceptConfirm(confirm);
        check(vm.LastConfirm == confirm, "offline vm accepts confirm");
        var resultShow = OfflineTaskPackageViewParser.ResultShow(Resp("{\"id\":\"otr_x\"}"))!;
        vm.AcceptResultShow(resultShow);
        check(vm.LastResultShow == resultShow, "offline vm accepts result show");
        var resultVerify = OfflineTaskPackageViewParser.ResultVerify(Resp("{\"ok\":true}"))!;
        vm.AcceptResultVerify(resultVerify);
        check(vm.LastResultVerify == resultVerify, "offline vm accepts result verify");
        var resultList = OfflineTaskPackageViewParser.ResultList(Resp("{\"count\":1}"))!;
        vm.AcceptResultList(resultList);
        check(vm.LastResultList == resultList, "offline vm accepts result list");

        check(Throws<ArgumentNullException>(() => vm.AcceptExport(null!)), "offline vm rejects null export");
        check(Throws<ArgumentNullException>(() => vm.AcceptInspect(null!)), "offline vm rejects null inspect");
        check(Throws<ArgumentNullException>(() => vm.AcceptVerify(null!)), "offline vm rejects null verify");
        check(Throws<ArgumentNullException>(() => vm.AcceptList(null!)), "offline vm rejects null list");
        check(Throws<ArgumentNullException>(() => vm.AcceptRunResult(null!)), "offline vm rejects null run result");
        check(Throws<ArgumentNullException>(() => vm.AcceptImportResult(null!)), "offline vm rejects null import result");
        check(Throws<ArgumentNullException>(() => vm.AcceptConfirm(null!)), "offline vm rejects null confirm");
        check(Throws<ArgumentNullException>(() => vm.AcceptResultShow(null!)), "offline vm rejects null result show");
        check(Throws<ArgumentNullException>(() => vm.AcceptResultVerify(null!)), "offline vm rejects null result verify");
        check(Throws<ArgumentNullException>(() => vm.AcceptResultList(null!)), "offline vm rejects null result list");

        vm.Clear();
        check(vm.LastExport is null && vm.LastInspect is null && vm.LastVerify is null && vm.LastList is null, "offline vm clear resets state");
        check(vm.LastRunResult is null && vm.LastImportResult is null && vm.LastConfirm is null, "offline vm clear resets results");
        check(vm.LastResultShow is null && vm.LastResultVerify is null && vm.LastResultList is null, "offline vm clear resets read results");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        check(OfflineTaskPackageViewParser.Export(ErrorResp()) is null, "offline parser export error envelope null");
        check(OfflineTaskPackageViewParser.Inspect(ErrorResp()) is null, "offline parser inspect error envelope null");
        check(OfflineTaskPackageViewParser.Verify(ErrorResp()) is null, "offline parser verify error envelope null");
        check(OfflineTaskPackageViewParser.List(ErrorResp()) is null, "offline parser list error envelope null");
        check(OfflineTaskPackageViewParser.RunResult(ErrorResp()) is null, "offline parser runresult error envelope null");
        check(OfflineTaskPackageViewParser.ImportResult(ErrorResp()) is null, "offline parser importresult error envelope null");
        check(OfflineTaskPackageViewParser.Confirm(ErrorResp()) is null, "offline parser confirm error envelope null");
        check(OfflineTaskPackageViewParser.ResultShow(ErrorResp()) is null, "offline parser resultshow error envelope null");
        check(OfflineTaskPackageViewParser.ResultVerify(ErrorResp()) is null, "offline parser resultverify error envelope null");
        check(OfflineTaskPackageViewParser.ResultList(ErrorResp()) is null, "offline parser resultlist error envelope null");
        var nullResult = new CoreResponse(true, 0, null, null);
        check(OfflineTaskPackageViewParser.Export(nullResult) is null, "offline parser export null result null");
        check(OfflineTaskPackageViewParser.Inspect(nullResult) is null, "offline parser inspect null result null");
        check(OfflineTaskPackageViewParser.Verify(nullResult) is null, "offline parser verify null result null");
        check(OfflineTaskPackageViewParser.List(nullResult) is null, "offline parser list null result null");
        check(OfflineTaskPackageViewParser.RunResult(nullResult) is null, "offline parser runresult null result null");
        check(OfflineTaskPackageViewParser.ImportResult(nullResult) is null, "offline parser importresult null result null");
        check(OfflineTaskPackageViewParser.Confirm(nullResult) is null, "offline parser confirm null result null");
        check(OfflineTaskPackageViewParser.ResultShow(nullResult) is null, "offline parser resultshow null result null");
        check(OfflineTaskPackageViewParser.ResultVerify(nullResult) is null, "offline parser resultverify null result null");
        check(OfflineTaskPackageViewParser.ResultList(nullResult) is null, "offline parser resultlist null result null");
        check(OfflineTaskPackageViewParser.Export(Resp("[]")) is null, "offline parser export non-object result null");
        check(OfflineTaskPackageViewParser.Inspect(Resp("\"x\"")) is null, "offline parser inspect non-object result null");
        check(OfflineTaskPackageViewParser.Verify(Resp("7")) is null, "offline parser verify non-object result null");
        check(OfflineTaskPackageViewParser.List(Resp("null")) is null, "offline parser list non-object result null");
        check(OfflineTaskPackageViewParser.RunResult(Resp("[]")) is null, "offline parser runresult non-object result null");
        check(OfflineTaskPackageViewParser.ImportResult(Resp("[]")) is null, "offline parser importresult non-object result null");
        check(OfflineTaskPackageViewParser.Confirm(Resp("[]")) is null, "offline parser confirm non-object result null");
        check(OfflineTaskPackageViewParser.ResultShow(Resp("[]")) is null, "offline parser resultshow non-object result null");
        check(OfflineTaskPackageViewParser.ResultVerify(Resp("[]")) is null, "offline parser resultverify non-object result null");
        check(OfflineTaskPackageViewParser.ResultList(Resp("[]")) is null, "offline parser resultlist non-object result null");
    }
}
