using NFStudio.App.Core.Domain.Provider;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ProviderPage typed view / parser / 文案单测（不依赖 core/UI）。</summary>
internal static class ProviderViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            JsonSemantics(check);
            CardAndListViews(check);
            ValidateViews(check);
            PlanViews(check);
            PlanListView(check);
            VerifyAndAttachViews(check);
            NullFallbacks(check);
        }
        catch (Exception ex)
        {
            check(false, "ProviderViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string CardJson = """
        {"id":"p_local","name":"本地 Qwen","kind":"local","version":"1.2.3",
         "capabilities":["text","json_schema"],"context_limit":8192,
         "cost":{"amount":0,"unit":"usd_per_1k_tokens"},"privacy_level":"local_only",
         "offline":true,"limits":["无网络"],"availability":"available","provider_digest":"dig",
         "stats":{"latency_ms_p50":42,"throughput_tokens_per_second":100,"max_output_tokens":2048}}
        """;

    private const string OnlineCardJson = """
        {"id":"p_online","name":"在线 Cheap","kind":"online","version":"0.1.0",
         "capabilities":["text"],"context_limit":4096,
         "cost":{"amount":1,"unit":"usd_per_1k_tokens"},"privacy_level":"public",
         "offline":false,"limits":[],"availability":"degraded","provider_digest":"dig2"}
        """;

    private static void JsonSemantics(Action<bool, string> check)
    {
        var v = ProviderParser.ShowProvider(Resp("{\"id\":\"p\",\"name\":null,\"version\":7,\"kind\":\"local\"," +
            "\"capabilities\":[\"text\",7,null,true],\"limits\":\"not_array\",\"offline\":false,\"provider_digest\":{\"a\":1}}"));
        check(v is not null, "card parsed");
        if (v is null) return;
        check(v.Id == "p" && v.Name == "" && v.Version == "7" && v.Kind == "local", "S semantics: string/null/number");
        check(v.Offline == "false", "S semantics: bool lowercase");
        check(v.ProviderDigest == "{\"a\":1}", "S semantics: object compact JSON");
        check(v.Capabilities.Count == 4 && v.Capabilities[0] == "text" && v.Capabilities[1] == "7" && v.Capabilities[2] == "" && v.Capabilities[3] == "true", "S semantics in arrays (null -> empty, number/bool text)");
        Eq(check, ProviderText.Card(v),
            "provider 能力卡 p ·  · kind=local（本地）· version=7" +
            "\n  provider_digest={\"a\":1}" +
            "\n  capabilities=[text, 7, , true] · context_limit= tokens" +
            "\n  cost=  · privacy_level= · offline=false · availability=" +
            "\n  limits=[]" +
            "\n  stats={\"latency_ms_p50\":,\"throughput_tokens_per_second\":,\"max_output_tokens\":}",
            "card text: missing cost/stats/limits non-array fallback");
    }

    private static void CardAndListViews(Action<bool, string> check)
    {
        var card = ProviderParser.ShowProvider(Resp(CardJson));
        check(card is not null, "card parsed");
        if (card is null) return;
        Eq(check, ProviderText.Card(card), string.Join("\n", new[] {
            "provider 能力卡 p_local · 本地 Qwen · kind=local（本地）· version=1.2.3",
            "  provider_digest=dig",
            "  capabilities=[text, json_schema] · context_limit=8192 tokens",
            "  cost=0 usd_per_1k_tokens · privacy_level=local_only · offline=true · availability=available",
            "  limits=[无网络]",
            "  stats={\"latency_ms_p50\":42,\"throughput_tokens_per_second\":100,\"max_output_tokens\":2048}",
        }), "card text");
        Eq(check, ProviderText.Card(card, true), "[LOCAL] " + ProviderText.Card(card), "card prefix text");
        Eq(check, ProviderText.ListLine(card),
            "[LOCAL] p_local · 本地 Qwen · v1.2.3 · caps=[text, json_schema] · ctx=8192 · cost=0 usd_per_1k_tokens" +
            " · privacy=local_only · offline=true · availability=available · digest=dig", "list line");
        Eq(check, ProviderText.Card(new ProviderCardView()),
            "provider 能力卡  ·  · kind=（在线）· version=\n  provider_digest=\n  capabilities=[] · context_limit= tokens" +
            "\n  cost=  · privacy_level= · offline= · availability=\n  limits=[]" +
            "\n  stats={\"latency_ms_p50\":,\"throughput_tokens_per_second\":,\"max_output_tokens\":}", "empty card text");

        var json = "{\"count\":2,\"local_count\":1,\"online_count\":1,\"list_digest\":\"ld\"," +
            "\"providers\":[" + CardJson + ",\"skip\"," + OnlineCardJson + "]," +
            "\"invalid\":[{\"provider_id\":\"bad_p\",\"path\":\"provider-cards/bad_p.json\",\"code\":\"NF-RTE-014\",\"message\":\"被改\",\"fix\":\"重存\"},\"skip\"]}";
        var list = ProviderParser.ListProviders(Resp(json));
        check(list is not null, "list parsed");
        if (list is null) return;
        check(list.Providers.Count == 2 && list.Providers[0].Id == "p_local" && list.Providers[1].Id == "p_online", "list providers object items only");
        check(list.Invalid.Count == 1 && list.Invalid[0].ProviderId == "bad_p", "list invalid object items only");
        check(list.InvalidCount == 2, "list invalid raw array count semantics");
        check(list.Count == "2" && list.LocalCount == "1" && list.OnlineCount == "1" && list.ListDigest == "ld", "list header");
        Eq(check, ProviderText.ListLine(list.Providers[1]),
            "[ONLINE] p_online · 在线 Cheap · v0.1.0 · caps=[text] · ctx=4096 · cost=1 usd_per_1k_tokens" +
            " · privacy=public · offline=false · availability=degraded · digest=dig2", "online list line");
        Eq(check, ProviderText.ListSummary(list), string.Join("\n", new[] {
            "provider 能力卡共 2 张（local=1 / online=1）· invalid=2 · list_digest=ld",
            "[INVALID] bad_p · provider-cards/bad_p.json · NF-RTE-014: 被改 · fix: 重存",
        }), "list summary incl invalid lines");
        Eq(check, ProviderText.InvalidLine(list.Invalid[0]),
            "[INVALID] bad_p · provider-cards/bad_p.json · NF-RTE-014: 被改 · fix: 重存", "invalid line");
    }

    private static void ValidateViews(Action<bool, string> check)
    {
        var json = "{\"ok\":true,\"source\":\"inline\",\"provider_digest\":\"dig\",\"validate_digest\":\"vd\"," +
            "\"card\":" + CardJson + "," +
            "\"issues\":[{\"severity\":\"warn\",\"code\":\"NF-RTE-002\",\"path\":\"$.x\",\"message\":\"小问题\",\"fix\":\"改\"},\"skip\"]}";
        var v = ProviderParser.ValidateCard(Resp(json));
        check(v is not null, "validate parsed");
        if (v is null) return;
        check(v.Ok == "true" && v.Source == "inline" && v.ProviderDigest == "dig" && v.ValidateDigest == "vd", "validate fields");
        check(v.Card is not null && v.Card.Id == "p_local", "validate card parsed");
        check(v.Issues.Count == 1, "validate issues object items only");
        Eq(check, ProviderText.ValidateHeader(v),
            "能力卡校验 ok=true · source=inline · provider_digest=dig · validate_digest=vd", "validate header");
        Eq(check, ProviderText.IssueLine(v.Issues[0]), "[warn] NF-RTE-002 @ $.x: 小问题 · fix: 改", "issue line");
        var bad = ProviderParser.ValidateCard(Resp("{\"ok\":false,\"source\":\"stored\",\"card\":null,\"issues\":[]}"));
        check(bad is not null && bad.Card is null && bad.Ok == "false" && bad.Issues.Count == 0, "validate rejected shape");
        var saved = ProviderParser.SaveCard(Resp(CardJson));
        check(saved is not null && saved.Id == "p_local", "save card parsed");
        if (saved is not null)
            Eq(check, ProviderText.CardSaved(saved),
                "能力卡已保存：<root>/provider-cards/p_local.json · provider_digest=dig" +
                " · 同 id 改卡会生成新 digest（旧 route plan 复核→stale）；用 provider-card-list 刷新。", "card saved text");
    }

    private const string CandidateLocalJson = """
        {"provider_id":"p_local","name":"本地 Qwen","kind":"local","eligible":true,"chosen":true,"score":130,
         "capabilities":["text","json_schema"],"context_limit":8192,"cost":{"amount":0,"unit":"usd_per_1k_tokens"},
         "privacy_level":"local_only","offline":true,"availability":"available","provider_digest":"dig",
         "why":"合格：全部 needs 满足","limits":["无网络"],
         "met":[{"need":"capability","value":"text","required":true,"actual":true}],"missing":[]}
        """;

    private const string CandidateOnlineJson = """
        {"provider_id":"p_online","name":"在线 Cheap","kind":"online","eligible":false,"chosen":false,"score":95,
         "capabilities":["text"],"context_limit":4096,"cost":{"amount":1,"unit":"usd_per_1k_tokens"},
         "privacy_level":"public","offline":false,"availability":"degraded","provider_digest":"dig2",
         "why":"不合格：隐私级别不足","limits":[],"met":[],
         "missing":[{"need":"privacy","value":"min_privacy_level","required":"local_only","actual":"public","message":"隐私级别不足：需要 local_only 实际 public"}]}
        """;

    private static void PlanViews(Action<bool, string> check)
    {
        var json = "{\"id\":\"rp_1\",\"plan_digest\":\"pd\",\"scoring\":\"score-v1\",\"catalog_digest\":\"cd\",\"needs_digest\":\"nd\"," +
            "\"candidate_count\":2,\"local_count\":1,\"online_count\":1,\"eligible_count\":1,\"routable\":true,\"blocked\":false," +
            "\"summary\":\"选中 p_local\",\"source\":{\"kind\":\"needs\"},\"needs\":{\"required_capabilities\":[\"text\"],\"min_context_tokens\":1000}," +
            "\"chosen\":{\"provider_id\":\"p_local\",\"name\":\"本地 Qwen\",\"kind\":\"local\",\"score\":130,\"provider_digest\":\"dig\"}," +
            "\"candidates\":[" + CandidateLocalJson + ",\"skip\"," + CandidateOnlineJson + "]," +
            "\"invalid_providers\":[{\"provider_id\":\"bad_p\",\"path\":\"x\",\"code\":\"NF-RTE-014\",\"message\":\"被改\",\"fix\":\"重存\"},\"skip\"]}";
        var r = ProviderParser.Plan(Resp(json));
        check(r is not null, "plan parsed");
        if (r is null) return;
        check(r.Candidates.Count == 2 && r.InvalidProviders.Count == 1, "plan object items only");
        check(r.Chosen is not null && r.Chosen.ProviderId == "p_local", "plan chosen object");
        Eq(check, ProviderText.PlanCounts(r),
            "候选 2（LOCAL 1 / ONLINE 1）· 合格 eligible=1 · routable=true · blocked=false · 全部本地与在线 provider 都列在候选表（不合格也列出）", "plan counts");
        Eq(check, ProviderText.Chosen(r), "chosen = p_local · 本地 Qwen · [LOCAL] · score=130 · provider_digest=dig", "plan chosen text");
        Eq(check, ProviderText.PlanDigest(r), string.Join("\n", new[] {
            "route plan rp_1 · plan_digest=pd · scoring=score-v1 · catalog_digest=cd · needs_digest=nd",
            "  source={\"kind\":\"needs\"}",
            "  needs={\"required_capabilities\":[\"text\"],\"min_context_tokens\":1000}",
            "  summary: 选中 p_local",
        }), "plan digest text with raw source/needs JSON");
        Eq(check, ProviderText.CandidateLine(r.Candidates[0]),
            "[LOCAL] p_local · 本地 Qwen · eligible=true · chosen=true · score=130 · caps=[text, json_schema]" +
            " · ctx=8192 · cost=0 · privacy=local_only · offline=true · availability=available", "local candidate line");
        Eq(check, ProviderText.CandidateLine(r.Candidates[1]),
            "[ONLINE] p_online · 在线 Cheap · eligible=false · chosen=false · score=95 · caps=[text]" +
            " · ctx=4096 · cost=1 · privacy=public · offline=false · availability=degraded", "online candidate line");
        Eq(check, ProviderText.MissingLine(r.Candidates[1], r.Candidates[1].Missing[0]),
            "MISSING p_online [ONLINE] · need=privacy value=min_privacy_level required=local_only actual=public" +
            " · 隐私级别不足：需要 local_only 实际 public", "missing line");
        Eq(check, ProviderText.CandidateDetail(r.Candidates[0]), string.Join("\n", new[] {
            "[LOCAL] p_local · eligible=true · chosen=true · score=130 · provider_digest=dig",
            "  why: 合格：全部 needs 满足",
            "  capabilities=[text, json_schema] · context_limit=8192 · privacy_level=local_only · offline=true · availability=available",
            "  limits=[无网络]",
            "  met:",
            "    OK need=capability value=text required=true actual=true",
            "  missing:",
        }), "candidate detail local");
        Eq(check, ProviderText.CandidateDetail(r.Candidates[1]), string.Join("\n", new[] {
            "[ONLINE] p_online · eligible=false · chosen=false · score=95 · provider_digest=dig2",
            "  why: 不合格：隐私级别不足",
            "  capabilities=[text] · context_limit=4096 · privacy_level=public · offline=false · availability=degraded",
            "  limits=[]",
            "  met:",
            "  missing:",
            "    MISSING need=privacy value=min_privacy_level required=local_only actual=public · 隐私级别不足：需要 local_only 实际 public",
        }), "candidate detail online");
        Eq(check, ProviderText.PlanSaved(r), "路线计划已保存：<root>/route-plans/rp_1.json（同 id 同 digest 幂等；被改拒覆盖）", "plan saved text");
        Eq(check, ProviderText.InvalidLine(r.InvalidProviders[0]), "[INVALID] bad_p · x · NF-RTE-014: 被改 · fix: 重存", "plan invalid provider line");
        Eq(check, ProviderText.PlanInvalidLine(r.InvalidProviders[0]), "[INVALID] x · NF-RTE-014: 被改 · fix: 重存", "plan invalid line (no provider id)");

        var noChosen = ProviderParser.Plan(Resp("{\"summary\":\"无合格 provider\",\"chosen\":null,\"candidates\":[],\"source\":null}"));
        check(noChosen is not null && noChosen.Chosen is null && noChosen.Candidates.Count == 0, "chosen null shape");
        if (noChosen is not null)
            Eq(check, ProviderText.Chosen(noChosen), "chosen = null（没有 provider 被选中；不静默 fallback；原因见缺项/无效卡：无合格 provider）", "chosen null text");
        if (noChosen is not null)
            Eq(check, ProviderText.PlanDigest(noChosen), "route plan  · plan_digest= · scoring= · catalog_digest= · needs_digest=\n  source={}\n  needs={}\n  summary: 无合格 provider", "plan raw null fallback");
        var oddChosen = ProviderParser.Plan(Resp("{\"chosen\":\"x\",\"chosen_obj\":{}}"));
        check(oddChosen is not null && oddChosen.Chosen is null, "chosen non-object -> null");
    }

    private static void PlanListView(Action<bool, string> check)
    {
        var json = "{\"count\":2,\"list_digest\":\"ld\",\"plans\":[" +
            "{\"id\":\"rp_1\",\"plan_digest\":\"pd\",\"chosen_provider_id\":\"p_local\",\"candidate_count\":2,\"eligible_count\":1,\"routable\":true,\"blocked\":false,\"needs_digest\":\"nd\"}," +
            "{\"id\":\"rp_2\",\"plan_digest\":\"pd2\",\"chosen_provider_id\":null,\"candidate_count\":0,\"eligible_count\":0,\"routable\":false,\"blocked\":true,\"needs_digest\":\"nd2\"},\"skip\"]," +
            "\"invalid\":[{\"path\":\"route-plans/bad.json\",\"plan_id\":\"rp_bad\",\"code\":\"NF-RTE-014\",\"message\":\"被改\",\"fix\":\"重存\"},\"skip\"]}";
        var r = ProviderParser.ListPlans(Resp(json));
        check(r is not null, "plan list parsed");
        if (r is null) return;
        check(r.Plans.Count == 2 && r.Invalid.Count == 1 && r.InvalidCount == 2, "plan list counts");
        check(r.Plans[0].ChosenProviderIdPresent && r.Plans[0].ChosenProviderId == "p_local", "plan row chosen present");
        check(!r.Plans[1].ChosenProviderIdPresent && r.Plans[1].ChosenProviderId == "", "plan row chosen null missing");
        Eq(check, ProviderText.PlanRowLine(r.Plans[0]),
            "rp_1 · plan_digest=pd · chosen=p_local · candidates=2 · eligible=1 · routable=true · blocked=false · needs_digest=nd", "plan row line");
        Eq(check, ProviderText.PlanRowLine(r.Plans[1]),
            "rp_2 · plan_digest=pd2 · chosen=null · candidates=0 · eligible=0 · routable=false · blocked=true · needs_digest=nd2", "plan row null chosen line");
        Eq(check, ProviderText.PlanListSummary(r), "路线计划 2 个 · invalid 2 · list_digest=ld", "plan list summary");
        var missingChosen = ProviderParser.ListPlans(Resp("{\"plans\":[{\"id\":\"rp_x\"}]}"));
        check(missingChosen is not null && !missingChosen.Plans[0].ChosenProviderIdPresent, "missing chosen_provider_id -> not present");
        if (missingChosen is not null)
            Eq(check, ProviderText.PlanRowLine(missingChosen.Plans[0]),
                "rp_x · plan_digest= · chosen=null · candidates= · eligible= · routable= · blocked= · needs_digest=", "missing chosen_provider_id line");
    }

    private static void VerifyAndAttachViews(Action<bool, string> check)
    {
        var json = "{\"ok\":false,\"source\":\"inline\",\"plan_id\":\"rp_1\",\"plan_digest\":\"pd\",\"recomputed_plan_digest\":\"pd2\"," +
            "\"current_catalog_digest\":\"cd\",\"stale\":true,\"verify_digest\":\"vd\"," +
            "\"issues\":[{\"severity\":\"error\",\"code\":\"NF-RTE-014\",\"path\":\"$.catalog_digest\",\"message\":\"stale\",\"fix\":\"重算\"},\"skip\"]}";
        var v = ProviderParser.Verify(Resp(json));
        check(v is not null, "verify parsed");
        if (v is null) return;
        check(v.Issues.Count == 1 && v.Stale == "true" && v.Ok == "false", "verify fields");
        Eq(check, ProviderText.Verify(v), string.Join("\n", new[] {
            "复核 ok=false · source=inline · plan_id=rp_1",
            "  plan_digest=pd · recomputed_plan_digest=pd2",
            "  current_catalog_digest=cd · stale=true · verify_digest=vd",
            "[error] NF-RTE-014 @ $.catalog_digest: stale · fix: 重算",
        }), "verify text");

        var attachJson = "{\"target_kind\":\"task\",\"previous_target_id\":\"st_a\",\"target_id\":\"st_b\",\"already\":false,\"changed\":true," +
            "\"provider_needs\":{\"required_capabilities\":[\"text\"],\"min_context_tokens\":1000}," +
            "\"needs_digest\":\"nd\",\"target_path\":\"slot-tasks/st_b.json\",\"target_digest\":\"td\",\"receipt_digest\":\"rd\"," +
            "\"by\":\"studio\",\"at\":\"2026-12-18T03:56:00+08:00\",\"reason\":\"挂\"}";
        var a = ProviderParser.AttachNeeds(Resp(attachJson));
        check(a is not null, "attach parsed");
        if (a is null) return;
        check(a.TargetKind == "task" && a.TargetId == "st_b" && a.PreviousTargetId == "st_a" && a.Already == "false" && a.Changed == "true", "attach fields");
        Eq(check, ProviderText.AttachSummary(a), string.Join("\n", new[] {
            "provider_needs 已挂接：target=task st_a -> st_b · already=false · changed=true",
            "  provider_needs={\"required_capabilities\":[\"text\"],\"min_context_tokens\":1000}",
            "  needs_digest=nd · target_path=slot-tasks/st_b.json · target_digest=td",
            "  receipt_digest=rd · by=studio at=2026-12-18T03:56:00+08:00 reason=挂",
            "  换 provider 不改 provider_needs / task 合同摘要 / recipe 做法；更新能力卡后请重新 route plan。",
        }), "attach summary text");
        var minimal = ProviderParser.AttachNeeds(Resp("{}"));
        check(minimal is not null && minimal.ProviderNeedsJson == "{}", "attach missing provider_needs -> raw fallback {}");
        var nullNeeds = ProviderParser.AttachNeeds(Resp("{\"provider_needs\":null,\"target_kind\":\"recipe\"}"));
        check(nullNeeds is not null && nullNeeds.ProviderNeedsJson == "{}", "attach null provider_needs -> raw fallback {}");
    }

    private static void NullFallbacks(Action<bool, string> check)
    {
        foreach (var bad in new[] { "[]", "null", "5", "\"x\"" })
        {
            check(ProviderParser.ListProviders(Resp(bad)) is null, "list non-object -> null: " + bad);
            check(ProviderParser.ShowProvider(Resp(bad)) is null, "show non-object -> null: " + bad);
            check(ProviderParser.ValidateCard(Resp(bad)) is null, "validate non-object -> null: " + bad);
            check(ProviderParser.SaveCard(Resp(bad)) is null, "save card non-object -> null: " + bad);
            check(ProviderParser.Plan(Resp(bad)) is null, "plan non-object -> null: " + bad);
            check(ProviderParser.ListPlans(Resp(bad)) is null, "list plans non-object -> null: " + bad);
            check(ProviderParser.Verify(Resp(bad)) is null, "verify non-object -> null: " + bad);
            check(ProviderParser.AttachNeeds(Resp(bad)) is null, "attach non-object -> null: " + bad);
        }
        var errorOnly = CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-RTE-004\",\"message\":\"缺\",\"fix\":\"补\",\"exit\":1}}");
        check(ProviderParser.ShowProvider(errorOnly) is null, "core error envelope -> null");
        var emptyObj = ProviderParser.Plan(Resp("{}"));
        check(emptyObj is not null && emptyObj.Chosen is null && emptyObj.Candidates.Count == 0 && emptyObj.SourceJson == "{}" && emptyObj.NeedsJson == "{}", "empty object plan shape");
        if (emptyObj is not null)
            Eq(check, ProviderText.Chosen(emptyObj), "chosen = null（没有 provider 被选中；不静默 fallback；原因见缺项/无效卡：）", "empty plan chosen text");
    }
}
