using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.LocalModel;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：LocalModelPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / Arr / as 对象 / is JsonArray / Count / ToJsonString 的读取语义。</summary>
internal static class LocalModelViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            ProviderShape(check);
            ListingShape(check);
            CheckShape(check);
            RunShape(check);
            RunListingShape(check);
            VerifyShape(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "LocalModelViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-LMP-020\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch (InvalidOperationException) { return node.ToJsonString(); }
    }

    private static string LegacyArr(JsonNode? n)
    {
        if (n is not JsonArray a) return "[]";
        return "[" + string.Join(", ", a.Select(x => LegacyS(x))) + "]";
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
            check(LocalModelText.Text(El(json)) == legacy, "localmodel text matches legacy S: " + json);
        }
        check(LocalModelText.Text((JsonElement?)null) == "", "localmodel text missing null empty");
        check(LocalModelText.Text(El("null")) == "", "localmodel text json null empty");
        check(LocalModelText.Text(El("\"hi\"")) == "hi", "localmodel text string raw");
        check(LocalModelText.Text(El("12")) == "12", "localmodel text number");
        check(LocalModelText.Text(El("true")) == "true", "localmodel text bool");
        check(LocalModelText.Text(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "localmodel text object compact json");
        check(LocalModelText.Text(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "localmodel text array compact json");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"arr\":[1,2],\"nil\":null}");
        check(LocalModelText.Text(obj, "a") == "x", "localmodel str string raw");
        check(LocalModelText.Text(obj, "n") == "3", "localmodel str number text");
        check(LocalModelText.Text(obj, "b") == "false", "localmodel str bool text");
        check(LocalModelText.Text(obj, "o") == "{\"k\":1}", "localmodel str object compact");
        check(LocalModelText.Text(obj, "arr") == "[1,2]", "localmodel str array compact");
        check(LocalModelText.Text(obj, "missing") == "", "localmodel str missing empty");
        check(LocalModelText.Text(obj, "nil") == "", "localmodel str json null empty");
        check(LocalModelText.Text(El("[]"), "a") == "", "localmodel str non-object empty");

        foreach (var json in new[]
        {
            "[]", "[\"PATH\",\"HOME\"]", "[1,true,null,\"x\"]",
            "[{\"a\":1},\"b\"]", "[\"中文\",2]"
        })
        {
            var node = JsonNode.Parse("{\"arr\":" + json + "}");
            var legacy = LegacyArr(node?["arr"]);
            check(LocalModelText.ArrayText(El("{\"arr\":" + json + "}"), "arr") == legacy, "localmodel array text matches legacy Arr: " + json);
        }
        check(LocalModelText.ArrayText(El("{}"), "env_allowlist") == "[]", "localmodel array text missing empty");
        check(LocalModelText.ArrayText(El("{\"a\":null}"), "a") == "[]", "localmodel array text null empty");
        check(LocalModelText.ArrayText(El("{\"a\":\"x\"}"), "a") == "[]", "localmodel array text non-array empty");
        check(LocalModelText.ArrayText(El("{\"a\":{}}"), "a") == "[]", "localmodel array text object empty");
        check(LocalModelText.ArrayText(El("{\"a\":[\"x\"]}"), "a") == "[x]", "localmodel array text strings unquoted");
        check(LocalModelText.ArrayText(El("{\"a\":[1,null,true]}"), "a") == "[1, , true]", "localmodel array text null element empty");

        foreach (var json in new[] { "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"x\"", "9", "true" })
        {
            var legacy = JsonNode.Parse(json)?.ToJsonString();
            check(LocalModelText.JsonOr(El("{\"v\":" + json + "}"), "v", "{}") == legacy, "localmodel json or matches ToJsonString: " + json);
        }
        check(LocalModelText.JsonOr(El("{}"), "v", "{}") == "{}", "localmodel json or missing fallback");
        check(LocalModelText.JsonOr(El("{\"v\":null}"), "v", "null") == "null", "localmodel json or null fallback");
        check(LocalModelText.JsonOr(El("[]"), "v", "{}") == "{}", "localmodel json or non-object fallback");

        var items = LocalModelText.ArrayItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a");
        check(items.Count == 3, "localmodel array items keeps all elements");
        check(items[0].GetProperty("k").GetInt32() == 1, "localmodel array items keeps object");
        check(LocalModelText.ArrayItems(El("{\"a\":{}}"), "a").Count == 0, "localmodel array items non-array empty");
        var objects = LocalModelText.ObjectItems(El("{\"a\":[{\"k\":1},\"x\",null,{\"k\":2}]}"), "a");
        check(objects.Count == 2, "localmodel object items skips non-objects");
        check(LocalModelText.ObjectItems(El("{\"a\":{}}"), "a").Count == 0, "localmodel object items non-array empty");
        check(LocalModelText.ObjectItems(El("{}"), "a").Count == 0, "localmodel object items missing empty");

        check(LocalModelText.ArrayCountOrNull(El("{\"a\":[1,\"x\",null]}"), "a") == 3, "localmodel array count raw");
        check(LocalModelText.ArrayCountOrNull(El("{\"a\":[]}"), "a") == 0, "localmodel array count empty zero");
        check(LocalModelText.ArrayCountOrNull(El("{\"a\":{}}"), "a") is null, "localmodel array count non-array null");
        check(LocalModelText.ArrayCountOrNull(El("{\"a\":null}"), "a") is null, "localmodel array count null null");
        check(LocalModelText.ArrayCountOrNull(El("{}"), "a") is null, "localmodel array count missing null");

        check(LocalModelText.StrictTrue(El("{\"ok\":true}"), "ok"), "localmodel strict true bool true");
        check(!LocalModelText.StrictTrue(El("{\"ok\":false}"), "ok"), "localmodel strict true bool false");
        check(!LocalModelText.StrictTrue(El("{\"ok\":\"true\"}"), "ok"), "localmodel strict true string false");
        check(!LocalModelText.StrictTrue(El("{\"ok\":1}"), "ok"), "localmodel strict true number false");
        check(!LocalModelText.StrictTrue(El("{\"ok\":null}"), "ok"), "localmodel strict true null false");
        check(!LocalModelText.StrictTrue(El("{}"), "ok"), "localmodel strict true missing false");

        check(LocalModelText.Root(Resp("{\"a\":1}")) is not null, "localmodel root object element");
        check(LocalModelText.Root(Resp("[]")) is null, "localmodel root array null");
        check(LocalModelText.Root(Resp("\"x\"")) is null, "localmodel root scalar null");
        check(LocalModelText.Root(ErrorResp()) is null, "localmodel root error envelope null");
        check(LocalModelText.Root(new CoreResponse(true, 0, null, null)) is null, "localmodel root null result null");
    }

    private static void ProviderShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-local-provider/1","id":"local_stub","name":"本地 stub","mode":"command",
             "command":"stub-tool","args":["--json"],"model":"fixture-stub","timeout_ms":30000,
             "env_allowlist":["PATH","HOME"],"network_policy":"local_only",
             "provider_card_id":"card_local","config_digest":"cfgdig"}
            """;
        var provider = LocalModelViewParser.Provider(Resp(json));
        check(provider is not null, "localmodel provider parsed");
        if (provider is null) return;
        check(provider.Id == "local_stub" && provider.Name == "本地 stub", "localmodel provider id name");
        check(provider.Mode == "command" && provider.Model == "fixture-stub", "localmodel provider mode model");
        check(provider.TimeoutMs == "30000", "localmodel provider timeout text");
        check(provider.EnvAllowlist == "[PATH, HOME]", "localmodel provider env allowlist formatted");
        check(provider.NetworkPolicy == "local_only" && provider.ProviderCardId == "card_local" && provider.ConfigDigest == "cfgdig", "localmodel provider policy card digest");

        var empty = LocalModelViewParser.Provider(Resp("{}"));
        check(empty is not null, "localmodel provider defaults parsed");
        if (empty is not null)
        {
            check(empty.Id == "" && empty.Name == "" && empty.Mode == "" && empty.Model == "", "localmodel provider defaults empty");
            check(empty.TimeoutMs == "" && empty.NetworkPolicy == "" && empty.ProviderCardId == "" && empty.ConfigDigest == "", "localmodel provider defaults tail empty");
            check(empty.EnvAllowlist == "[]", "localmodel provider missing env allowlist empty");
        }
        var badEnv = LocalModelViewParser.Provider(Resp("{\"env_allowlist\":\"PATH\",\"timeout_ms\":null,\"id\":7}"));
        check(badEnv is not null && badEnv.EnvAllowlist == "[]", "localmodel provider non-array env allowlist empty");
        check(badEnv is not null && badEnv.TimeoutMs == "" && badEnv.Id == "7", "localmodel provider null number fields text");
        var mixedEnv = LocalModelViewParser.Provider(Resp("{\"env_allowlist\":[\"A\",2,null,{\"k\":1}]}"));
        check(mixedEnv is not null && mixedEnv.EnvAllowlist == "[A, 2, , {\"k\":1}]", "localmodel provider env allowlist mixed elements");
    }

    private static void ListingShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-local-provider-list/1","count":2,"list_digest":"ld",
             "providers":[
               {"id":"local_a","name":"A","mode":"command","model":"ma","timeout_ms":30000,"env_allowlist":["PATH"],"network_policy":"local_only","provider_card_id":"ca","config_digest":"da"},
               {"id":"local_b","mode":"ollama_http","model":"mb","config_digest":"db"},"junk",null
             ],
             "invalid":[{"provider_id":"local_bad","code":"NF-LMP-011","message":"被改","fix":"恢复原文件"},"junk"]}
            """;
        var list = LocalModelViewParser.Listing(Resp(json));
        check(list is not null, "localmodel listing parsed");
        if (list is null) return;
        check(list.Count == "2" && list.ListDigest == "ld", "localmodel listing count digest");
        check(list.InvalidCount == 2, "localmodel listing invalid count raw includes non-objects");
        check(list.Providers.Count == 2, "localmodel listing providers skips non-objects");
        check(list.Providers[0].Id == "local_a" && list.Providers[0].Mode == "command" && list.Providers[0].Model == "ma", "localmodel listing provider fields");
        check(list.Providers[0].ConfigDigest == "da" && list.Providers[0].EnvAllowlist == "[PATH]", "localmodel listing provider digest env");
        check(list.Providers[1].Id == "local_b" && list.Providers[1].Mode == "ollama_http" && list.Providers[1].Model == "mb", "localmodel listing provider second");
        check(list.Providers[1].EnvAllowlist == "[]" && list.Providers[1].ProviderCardId == "", "localmodel listing provider second defaults");
        check(list.Invalid.Count == 1, "localmodel listing invalid skips non-objects");
        check(list.Invalid[0].ProviderId == "local_bad" && list.Invalid[0].Code == "NF-LMP-011", "localmodel listing invalid fields");
        check(list.Invalid[0].Message == "被改" && list.Invalid[0].Fix == "恢复原文件", "localmodel listing invalid message fix");

        var defaults = LocalModelViewParser.Listing(Resp("{}"));
        check(defaults is not null && defaults.Count == "" && defaults.ListDigest == "" && defaults.InvalidCount is null, "localmodel listing defaults empty");
        if (defaults is not null)
            check(defaults.Providers.Count == 0 && defaults.Invalid.Count == 0, "localmodel listing missing arrays empty");
        var emptyInvalid = LocalModelViewParser.Listing(Resp("{\"invalid\":[]}"));
        check(emptyInvalid is not null && emptyInvalid.InvalidCount == 0, "localmodel listing empty invalid array zero");
        var nonArray = LocalModelViewParser.Listing(Resp("{\"invalid\":{},\"providers\":\"bad\"}"));
        check(nonArray is not null && nonArray.InvalidCount is null && nonArray.Providers.Count == 0, "localmodel listing non-array invalid null");
        var mixed = LocalModelViewParser.Listing(Resp("{\"providers\":[{\"id\":1}],\"invalid\":[{\"provider_id\":\"p\"},\"junk\",null,{\"provider_id\":\"q\"}]}"));
        check(mixed is not null && mixed.Providers.Count == 1 && mixed.Providers[0].Id == "1", "localmodel listing number provider id text");
        check(mixed is not null && mixed.Invalid.Count == 2 && mixed.InvalidCount == 4, "localmodel listing invalid count raw while objects filtered");
    }

    private static void CheckShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-local-check/1","ok":true,"status":"available","provider_id":"local_stub","mode":"command",
             "model":"fixture-stub","transport":"command_stdio","version":"stub 1.0","detail":"说明",
             "latency_ms":12,"checked_at":"T1","config_digest":"cd","provider_card_digest":"pcd","check_digest":"chk"}
            """;
        var view = LocalModelViewParser.Check(Resp(json));
        check(view is not null, "localmodel check parsed");
        if (view is null) return;
        check(view.Ok == "true" && view.Status == "available" && view.ProviderId == "local_stub", "localmodel check ok status provider");
        check(view.Mode == "command" && view.Model == "fixture-stub" && view.Transport == "command_stdio", "localmodel check mode model transport");
        check(view.Version == "stub 1.0" && view.Detail == "说明" && view.LatencyMs == "12", "localmodel check version detail latency");
        check(view.CheckedAt == "T1" && view.ConfigDigest == "cd" && view.ProviderCardDigest == "pcd" && view.CheckDigest == "chk", "localmodel check timestamps digests");
        var failed = LocalModelViewParser.Check(Resp("{\"ok\":false,\"status\":\"unavailable\",\"detail\":null,\"latency_ms\":0}"));
        check(failed is not null && failed.Ok == "false" && failed.Status == "unavailable" && failed.Detail == "" && failed.LatencyMs == "0", "localmodel check failed fields text");
        var empty = LocalModelViewParser.Check(Resp("{}"));
        check(empty is not null && empty.Ok == "" && empty.Status == "" && empty.CheckDigest == "", "localmodel check defaults empty");
    }

    private static void RunShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-local-run/1","run_id":"lr_0123456789abcdef","status":"accepted","provider_id":"local_stub",
             "mode":"command","model":"fixture-stub","task_id":"st_0123456789abcdef","task_digest":"td",
             "context_call_id":"call_x","context_digest":"cd","context_chars":120,"output_digest":"od",
             "duration_ms":7,"run_digest":"rd","usage":{"input_tokens":3,"output_tokens":5},
             "network":{"policy":"local_only","core_outbound":"none"},"output":{"text":"你好"},"validation":{"ok":true}}
            """;
        var view = LocalModelViewParser.Run(Resp(json));
        check(view is not null, "localmodel run parsed");
        if (view is null) return;
        check(view.RunId == "lr_0123456789abcdef" && view.Status == "accepted" && view.ProviderId == "local_stub", "localmodel run id status provider");
        check(view.Mode == "command" && view.Model == "fixture-stub" && view.TaskId == "st_0123456789abcdef" && view.TaskDigest == "td", "localmodel run mode model task");
        check(view.ContextCallId == "call_x" && view.ContextDigest == "cd" && view.ContextChars == "120", "localmodel run context fields");
        check(view.OutputDigest == "od" && view.DurationMs == "7" && view.RunDigest == "rd", "localmodel run digest duration");
        check(view.Usage == "{\"input_tokens\":3,\"output_tokens\":5}", "localmodel run usage compact json");
        check(view.Network == "{\"policy\":\"local_only\",\"core_outbound\":\"none\"}", "localmodel run network compact json");
        check(view.Output == JsonNode.Parse(json)?["output"]?.ToJsonString(), "localmodel run output compact json");

        var defaults = LocalModelViewParser.Run(Resp("{}"));
        check(defaults is not null, "localmodel run defaults parsed");
        if (defaults is not null)
        {
            check(defaults.RunId == "" && defaults.Status == "" && defaults.RunDigest == "", "localmodel run defaults empty");
            check(defaults.Usage == "{}" && defaults.Network == "{}" && defaults.Output == "null", "localmodel run missing payload defaults");
        }
        var nulls = LocalModelViewParser.Run(Resp("{\"usage\":null,\"network\":null,\"output\":null}"));
        check(nulls is not null && nulls.Usage == "{}" && nulls.Network == "{}" && nulls.Output == "null", "localmodel run null payload defaults");
        var scalars = LocalModelViewParser.Run(Resp("{\"usage\":\"u\",\"network\":[1,2],\"output\":\"raw\"}"));
        check(scalars is not null && scalars.Usage == "\"u\"", "localmodel run string usage json");
        check(scalars is not null && scalars.Network == "[1,2]", "localmodel run array network compact");
        check(scalars is not null && scalars.Output == "\"raw\"", "localmodel run string output json");

        const string showJson = """
            {"run_id":"lr_show","status":"accepted","provider_id":"local_stub","mode":"command","model":"fixture-stub",
             "task_id":"st_x","task_digest":"td","context_call_id":"call_x","context_digest":"cd","output_digest":"od",
             "run_digest":"rd","at":"T2","by":"studio","reason":"本地运行","output":{"text":"复核"}}
            """;
        var record = LocalModelViewParser.RunRecord(Resp(showJson));
        check(record is not null, "localmodel run record parsed");
        if (record is null) return;
        check(record.RunId == "lr_show" && record.Status == "accepted" && record.ProviderId == "local_stub", "localmodel run record id status provider");
        check(record.Model == "fixture-stub" && record.TaskId == "st_x" && record.TaskDigest == "td", "localmodel run record model task");
        check(record.ContextCallId == "call_x" && record.ContextDigest == "cd" && record.OutputDigest == "od" && record.RunDigest == "rd", "localmodel run record context digests");
        check(record.At == "T2" && record.By == "studio" && record.Reason == "本地运行", "localmodel run record audit fields");
        check(record.Output == JsonNode.Parse(showJson)?["output"]?.ToJsonString(), "localmodel run record output json");
        var emptyRecord = LocalModelViewParser.RunRecord(Resp("{}"));
        check(emptyRecord is not null && emptyRecord.RunId == "" && emptyRecord.Output == "null", "localmodel run record defaults empty");
        var nullOutput = LocalModelViewParser.RunRecord(Resp("{\"output\":null}"));
        check(nullOutput is not null && nullOutput.Output == "null", "localmodel run record null output default");
    }

    private static void RunListingShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-local-run-list/1","count":2,"list_digest":"rld",
             "runs":[
               {"run_id":"lr_a","provider_id":"local_a","model":"ma","status":"accepted","run_digest":"da","task_id":"st_a"},
               {"run_id":"lr_b","provider_id":"local_b","model":"mb","status":"failed","run_digest":"db"},"junk",null
             ],
             "invalid":[{"run_id":"lr_bad","code":"NF-LMP-044","message":"被改","fix":"恢复原记录"},"junk"]}
            """;
        var list = LocalModelViewParser.RunListing(Resp(json));
        check(list is not null, "localmodel run listing parsed");
        if (list is null) return;
        check(list.Count == "2" && list.ListDigest == "rld" && list.InvalidCount == 2, "localmodel run listing count digest invalid count raw");
        check(list.Runs.Count == 2, "localmodel run listing runs skip non-objects");
        check(list.Runs[0].RunId == "lr_a" && list.Runs[0].ProviderId == "local_a" && list.Runs[0].Model == "ma", "localmodel run listing summary fields");
        check(list.Runs[0].Status == "accepted" && list.Runs[0].RunDigest == "da", "localmodel run listing summary status digest");
        check(list.Runs[1].RunId == "lr_b" && list.Runs[1].Status == "failed" && list.Runs[1].RunDigest == "db", "localmodel run listing summary second");
        check(list.Invalid.Count == 1 && list.Invalid[0].RunId == "lr_bad" && list.Invalid[0].Code == "NF-LMP-044", "localmodel run listing invalid fields");
        check(list.Invalid[0].Message == "被改" && list.Invalid[0].Fix == "恢复原记录", "localmodel run listing invalid message fix");
        var defaults = LocalModelViewParser.RunListing(Resp("{}"));
        check(defaults is not null && defaults.Count == "" && defaults.ListDigest == "" && defaults.InvalidCount is null, "localmodel run listing defaults empty");
        if (defaults is not null) check(defaults.Runs.Count == 0 && defaults.Invalid.Count == 0, "localmodel run listing missing arrays empty");
        var emptyInvalid = LocalModelViewParser.RunListing(Resp("{\"invalid\":[]}"));
        check(emptyInvalid is not null && emptyInvalid.InvalidCount == 0, "localmodel run listing empty invalid zero");
        var nonArray = LocalModelViewParser.RunListing(Resp("{\"invalid\":{},\"runs\":7}"));
        check(nonArray is not null && nonArray.InvalidCount is null && nonArray.Runs.Count == 0, "localmodel run listing non-array invalid null");
        var missingRunId = LocalModelViewParser.RunListing(Resp("{\"runs\":[{\"provider_id\":\"p\",\"run_id\":99}]}"));
        check(missingRunId is not null && missingRunId.Runs.Count == 1 && missingRunId.Runs[0].RunId == "99" && missingRunId.Runs[0].Model == "", "localmodel run listing number run id text");
    }

    private static void VerifyShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-local-run-verify/1","ok":false,"source":"local-runs/lr_x.json","run_id":"lr_x",
             "run_digest":"rd","recomputed_run_digest":"rd2","verify_digest":"vd",
             "issues":[{"code":"NF-LMP-044","path":"run_digest","message":"摘要不符","fix":"恢复原记录"},"junk",null]}
            """;
        var view = LocalModelViewParser.Verify(Resp(json));
        check(view is not null, "localmodel verify parsed");
        if (view is null) return;
        check(view.Ok == "false" && !view.OkStrict, "localmodel verify ok false text and strict");
        check(view.Source == "local-runs/lr_x.json" && view.RunId == "lr_x", "localmodel verify source run id");
        check(view.RunDigest == "rd" && view.RecomputedRunDigest == "rd2" && view.VerifyDigest == "vd", "localmodel verify digests");
        check(view.Issues.Count == 1, "localmodel verify issues skip non-objects");
        check(view.Issues[0].Code == "NF-LMP-044" && view.Issues[0].Path == "run_digest", "localmodel verify issue code path");
        check(view.Issues[0].Message == "摘要不符" && view.Issues[0].Fix == "恢复原记录", "localmodel verify issue message fix");
        var okTrue = LocalModelViewParser.Verify(Resp("{\"ok\":true}"));
        check(okTrue is not null && okTrue.Ok == "true" && okTrue.OkStrict, "localmodel verify bool true");
        var stringTrue = LocalModelViewParser.Verify(Resp("{\"ok\":\"TRUE\"}"));
        check(stringTrue is not null && stringTrue.Ok == "TRUE" && !stringTrue.OkStrict, "localmodel verify string truth not strict");
        var numberOk = LocalModelViewParser.Verify(Resp("{\"ok\":1}"));
        check(numberOk is not null && numberOk.Ok == "1" && !numberOk.OkStrict, "localmodel verify number ok text not strict");
        var empty = LocalModelViewParser.Verify(Resp("{}"));
        check(empty is not null && empty.Ok == "" && !empty.OkStrict && empty.Issues.Count == 0, "localmodel verify defaults empty");
        var nonArrayIssues = LocalModelViewParser.Verify(Resp("{\"issues\":{}}"));
        check(nonArrayIssues is not null && nonArrayIssues.Issues.Count == 0, "localmodel verify non-array issues empty");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new LocalModelPageViewModel();
        check(vm.ProviderIds.Count == 0 && vm.RunIds.Count == 0, "localmodel vm starts empty ids");
        check(vm.Listing is null && vm.RunListing is null && vm.CurrentProvider is null, "localmodel vm starts empty views");
        check(vm.CurrentCheck is null && vm.CurrentRun is null && vm.CurrentVerify is null, "localmodel vm starts empty dash views");
        check(vm.ProviderIdAt(0) == "" && vm.RunIdAt(0) == "", "localmodel vm id at without list empty");

        var list = LocalModelViewParser.Listing(Resp("{\"providers\":[{\"id\":\"local_a\"},{\"id\":\"local_b\"},{\"id\":\"local_c\"}],\"invalid\":[{\"provider_id\":\"bad\"}]}"));
        check(list is not null, "localmodel vm listing fixture");
        if (list is not null)
        {
            vm.AcceptProviderList(list);
            check(ReferenceEquals(vm.Listing, list), "localmodel vm accepts provider list");
            check(vm.ProviderIds.Count == 3, "localmodel vm provider ids count");
            check(vm.ProviderIdAt(0) == "local_a" && vm.ProviderIdAt(2) == "local_c", "localmodel vm provider id at");
            check(vm.ProviderIdAt(3) == "" && vm.ProviderIdAt(-1) == "", "localmodel vm provider id invalid index empty");
        }
        var list2 = LocalModelViewParser.Listing(Resp("{\"providers\":[{\"id\":\"local_z\"}]}"));
        if (list2 is not null)
        {
            vm.AcceptProviderList(list2);
            check(vm.ProviderIds.Count == 1 && vm.ProviderIdAt(0) == "local_z", "localmodel vm accept list resets ids");
        }
        vm.AcceptProviderList(null);
        check(vm.ProviderIds.Count == 0 && vm.Listing is null && vm.ProviderIdAt(0) == "", "localmodel vm accepts null provider list clears");

        var runs = LocalModelViewParser.RunListing(Resp("{\"runs\":[{\"run_id\":\"lr_a\"},{\"run_id\":\"lr_b\"}]}"));
        check(runs is not null, "localmodel vm run listing fixture");
        if (runs is not null)
        {
            vm.AcceptRunList(runs);
            check(ReferenceEquals(vm.RunListing, runs), "localmodel vm accepts run list");
            check(vm.RunIds.Count == 2 && vm.RunIdAt(1) == "lr_b" && vm.RunIdAt(2) == "" && vm.RunIdAt(-1) == "", "localmodel vm run id at");
        }
        vm.AcceptRunList(null);
        check(vm.RunIds.Count == 0 && vm.RunListing is null && vm.RunIdAt(0) == "", "localmodel vm accepts null run list clears");

        var provider = LocalModelViewParser.Provider(Resp("{\"id\":\"local_p\"}"));
        if (provider is not null)
        {
            vm.AcceptProvider(provider);
            check(ReferenceEquals(vm.CurrentProvider, provider), "localmodel vm accepts provider");
        }
        var checkView = LocalModelViewParser.Check(Resp("{\"ok\":true}"));
        if (checkView is not null)
        {
            vm.AcceptCheck(checkView);
            check(ReferenceEquals(vm.CurrentCheck, checkView), "localmodel vm accepts check");
        }
        var run = LocalModelViewParser.Run(Resp("{\"run_id\":\"lr_vm\"}"));
        if (run is not null)
        {
            vm.AcceptRun(run);
            check(ReferenceEquals(vm.CurrentRun, run), "localmodel vm accepts run");
        }
        var verify = LocalModelViewParser.Verify(Resp("{\"ok\":true}"));
        if (verify is not null)
        {
            vm.AcceptVerify(verify);
            check(ReferenceEquals(vm.CurrentVerify, verify), "localmodel vm accepts verify");
        }
        vm.AcceptProviderList(list2);
        vm.AcceptRunList(runs);
        vm.Clear();
        check(vm.ProviderIds.Count == 0 && vm.RunIds.Count == 0, "localmodel vm clear resets ids");
        check(vm.Listing is null && vm.RunListing is null && vm.CurrentProvider is null, "localmodel vm clear resets views");
        check(vm.CurrentCheck is null && vm.CurrentRun is null && vm.CurrentVerify is null, "localmodel vm clear resets dash views");
        vm.AcceptProvider(null);
        vm.AcceptCheck(null);
        vm.AcceptRun(null);
        vm.AcceptVerify(null);
        check(vm.CurrentProvider is null && vm.CurrentCheck is null && vm.CurrentRun is null && vm.CurrentVerify is null, "localmodel vm accepts null views");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        check(LocalModelViewParser.Provider(ErrorResp()) is null, "localmodel parser provider error envelope null");
        check(LocalModelViewParser.Listing(ErrorResp()) is null, "localmodel parser listing error envelope null");
        check(LocalModelViewParser.Check(ErrorResp()) is null, "localmodel parser check error envelope null");
        check(LocalModelViewParser.Run(ErrorResp()) is null, "localmodel parser run error envelope null");
        check(LocalModelViewParser.RunRecord(ErrorResp()) is null, "localmodel parser run record error envelope null");
        check(LocalModelViewParser.RunListing(ErrorResp()) is null, "localmodel parser run listing error envelope null");
        check(LocalModelViewParser.Verify(ErrorResp()) is null, "localmodel parser verify error envelope null");
        var nullResult = new CoreResponse(true, 0, null, null);
        check(LocalModelViewParser.Provider(nullResult) is null, "localmodel parser provider null result null");
        check(LocalModelViewParser.Listing(nullResult) is null, "localmodel parser listing null result null");
        check(LocalModelViewParser.Check(nullResult) is null, "localmodel parser check null result null");
        check(LocalModelViewParser.Run(nullResult) is null, "localmodel parser run null result null");
        check(LocalModelViewParser.RunRecord(nullResult) is null, "localmodel parser run record null result null");
        check(LocalModelViewParser.RunListing(nullResult) is null, "localmodel parser run listing null result null");
        check(LocalModelViewParser.Verify(nullResult) is null, "localmodel parser verify null result null");
        check(LocalModelViewParser.Provider(Resp("[]")) is null, "localmodel provider non-object result null");
        check(LocalModelViewParser.Listing(Resp("\"x\"")) is null, "localmodel listing non-object result null");
        check(LocalModelViewParser.Check(Resp("7")) is null, "localmodel check non-object result null");
        check(LocalModelViewParser.Run(Resp("[]")) is null, "localmodel run non-object result null");
        check(LocalModelViewParser.RunRecord(Resp("null")) is null, "localmodel run record non-object result null");
        check(LocalModelViewParser.RunListing(Resp("true")) is null, "localmodel run listing non-object result null");
        check(LocalModelViewParser.Verify(Resp("[]")) is null, "localmodel verify non-object result null");
    }
}
