using NFStudio.App.Core.Domain.Card;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：CardPage typed view / parser / 文案 / tweak 请求构造单测（不依赖 core/UI）。</summary>
internal static class CardViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            JsonSemantics(check);
            ListAndRule(check);
            ShowView(check);
            DiffAndWrite(check);
            TweakDraftAndRequest(check);
            NullFallbacks(check);
        }
        catch (Exception ex)
        {
            check(false, "CardViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private static void JsonSemantics(Action<bool, string> check)
    {
        check(CardJson.NodeText(null) == "", "NodeText null -> empty");
        var doc = CardJson.Root(Resp("{\"s\":\"text\",\"n\":12,\"b\":true,\"z\":null,\"o\":{\"a\":1},\"a\":[1,2]}"));
        check(doc is not null, "Root object parsed");
        if (doc is null) return;
        check(CardJson.Read(doc, "s") == "text", "S semantics: string verbatim");
        check(CardJson.Read(doc, "n") == "12", "S semantics: number compact JSON");
        check(CardJson.Read(doc, "b") == "true", "S semantics: bool lowercase");
        check(CardJson.Read(doc, "z") == "", "S semantics: JSON null -> empty");
        check(CardJson.Read(doc, "missing") == "", "S semantics: missing -> empty");
        check(CardJson.Read(doc, "o") == "{\"a\":1}", "S semantics: object compact JSON");
        check(CardJson.Read(doc, "a") == "[1,2]", "S semantics: array compact JSON");
        check(CardJson.Truth(doc, "b"), "Truth: JSON true");
        check(!CardJson.Truth(doc, "s"), "Truth: string 'text' is not true");
        var strTrue = CardJson.Root(Resp("{\"flag\":\"true\"}"));
        check(strTrue is not null && !CardJson.Truth(strTrue, "flag"), "Truth: string 'true' is not JSON true");
        check(CardJson.ObjectItems(doc, "missing").Count == 0, "ObjectItems missing -> empty");
        check(CardJson.ArrayCount(doc, "a") == 2, "ArrayCount array length");
        check(CardJson.ArrayCount(doc, "s") == 0, "ArrayCount non-array -> 0");
    }

    private static void ListAndRule(Action<bool, string> check)
    {
        var list = CardViewParser.List(Resp("{\"count\":2,\"decks\":[" +
            "{\"id\":\"deck_a\",\"title\":null,\"state\":\"outdated\",\"ready\":true,\"card_count\":3," +
            "\"pending\":{\"changed\":1,\"added\":2,\"removed\":0,\"unchanged\":4},\"deck_digest\":\"0123456789abcdefXYZ\"}," +
            "{\"id\":\"deck_b\",\"title\":\"B\",\"state\":\"fresh\",\"ready\":false,\"card_count\":0}," +
            "\"skip\"]}"));
        check(list is not null, "list parsed");
        if (list is null) return;
        check(list.Count == "2" && list.Decks.Count == 2, "list count + object items only");
        Eq(check, CardPageText.DeckLine(list.Decks[0]),
            "deck_a ·  · state=outdated · ready=true · cards=3 · pending(changed=1 added=2 removed=0 unchanged=4) · digest=0123456789abcdef…",
            "deck line full");
        Eq(check, CardPageText.DeckLine(list.Decks[1]),
            "deck_b · B · state=fresh · ready=false · cards=0 · pending(changed= added= removed= unchanged=) · digest=",
            "deck line missing pending/digest");
        Eq(check, CardPageText.ListStatus(list),
            "卡片组数：2（只读列表；选择后点「加载卡片组」或回车）", "list status text");

        var rule = CardViewParser.Rule(Resp("{\"id\":\"one_point_cards\",\"builtin\":true," +
            "\"rule\":{\"order\":\"cover,body,sources\",\"cover\":\"enabled\",\"body\":\"one_point_one_card\",\"source_footnote\":\"end\"}," +
            "\"rule_digest\":\"abcdefghijklmnopQRST\",\"valid\":true}"));
        check(rule is not null, "rule parsed");
        if (rule is not null)
        {
            Eq(check, CardPageText.RuleStatus(rule),
                "规则 one_point_cards（builtin=true）：order=cover,body,sources · cover=enabled · body=one_point_one_card · source_footnote=end · rule_digest=abcdefghijklmnop… · valid=true",
                "rule status text");
            check(rule.Rule.Order == "cover,body,sources" && rule.Valid == "true", "rule detail fields");
        }
        var emptyRule = CardViewParser.Rule(Resp("{\"id\":\"r\"}"));
        check(emptyRule is not null && emptyRule.Rule.Order == "" && emptyRule.Rule.Cover == "" &&
            emptyRule.Rule.Body == "" && emptyRule.Rule.SourceFootnote == "" && emptyRule.Builtin == "" && emptyRule.Valid == "",
            "rule missing rule object -> empty detail defaults");
        if (emptyRule is not null)
            Eq(check, CardPageText.RuleStatus(emptyRule),
                "规则 r（builtin=）：order= · cover= · body= · source_footnote= · rule_digest= · valid=",
                "rule missing detail text");
    }

    private const string ShowJson = """
        {
          "deck_digest": "deckdig1234567890XYZ",
          "state": "outdated",
          "ready": true,
          "rule_id": "one_point_cards",
          "rule_version": "1.0.0",
          "rule_digest": "ruledig1234567890XYZ",
          "rule_changed": false,
          "source_version_digest": "srcdig1234567890XYZ",
          "historical": true,
          "deck": {"id":"deck_a","source_graph":{"id":"graph_42"}},
          "cards": [
            {"id":"card_cover","role":"cover","ordinal":0,"state":"fresh","title":"封面","body":"",
             "rationale":{"rule":"r1","rule_id":"rid","basis":"basis-1","why":"why-1","path":"cards[0]"},
             "tweak": null,
             "source_refs": [{"source_id":"src1","kind":"point_unit","ref":"p1","version":"1","digest":"d1","path":"p1.md"}, "skip", {"source_id":"src2","kind":"point_unit","ref":"p2","version":"2","digest":"d2","path":"p2.md"}],
             "source_digest":"sd1","base_digest":"bd1","render_digest":"rd1","tweak_digest":"td1"},
            {"id":"card_point","role":"point","ordinal":1,"state":"outdated","title":"要点","body":"line1\nline2",
             "rationale":{"rule":"r2","rule_id":"rid2","basis":"basis-2","why":"why-2","path":"cards[1]"},
             "tweak": {"title":"T","body":"B","prefix":"P","suffix":"S","emphasis":"strong"},
             "source_refs": [{"source_id":"src1","kind":"point_unit","ref":"p1","version":"1","digest":"d1","path":"p1.md"}],
             "source_digest":"sd2","base_digest":"bd2","render_digest":"rd2","tweak_digest":"td2"},
            "skip"
          ],
          "issues": [{"code":"NF-CDR-003","path":"cards[1]","message":"坏来源","fix":"重跑来源"}, "skip"],
          "pending_summary": {"changed":1,"added":2,"removed":3,"unchanged":4},
          "pending": {
            "summary": {"changed":1,"added":2,"removed":3,"unchanged":4},
            "diff_digest": "diffdig1234567890XYZ",
            "added": [{"card_id":"card_added","role":"point","ordinal":5}],
            "removed": [{"card_id":"card_removed","role":"point","ordinal":6}],
            "changed": [
              {"card_id":"card_point","role":"point",
               "before":{"title":"旧标题","body":"旧正文"},"after":{"title":"新标题","body":"新正文"},
               "source_refs":[{"source_id":"src1","path":"p1.md"},"skip"],
               "before_digest":"beforedig1234567890XYZ","after_digest":"afterdig1234567890XYZ"},
              {"card_id":"card_point2","role":"point",
               "source_refs":["skip",{"source_id":"src2","path":"p2.md"}]}
            ]
          }
        }
        """;

    private static void ShowView(Action<bool, string> check)
    {
        var sh = CardViewParser.Show(Resp(ShowJson));
        check(sh is not null, "show parsed");
        if (sh is null) return;
        check(sh.Cards.Count == 2, "show cards object items only");
        check(sh.Issues.Count == 1 && sh.Issues[0].Code == "NF-CDR-003" && sh.Issues[0].Fix == "重跑来源",
            "show issues object items only");
        check(sh.SourceGraphId == "graph_42" && sh.Historical && sh.Pending is not null && sh.PendingSummary.Unchanged == "4",
            "show deck/source_graph/historical/pending fields");
        check(sh.State == "outdated" && sh.Ready == "true" && sh.RuleVersion == "1.0.0" && sh.RuleChanged == "false",
            "show scalar fields");
        Eq(check, CardPageText.DeckDigestLine(sh, "deckdig1234567890XYZ"),
            "deck_digest=deckdig1234567890XYZ · state=outdated · ready=true · rule=one_point_cards v1.0.0 digest=ruledig123456789… · rule_changed=false · source_graph=graph_42 · source_version_digest=srcdig1234567890… · historical snapshot",
            "deck digest line historical");
        var plain = new CardDeckView { DeckDigest = "d", State = "fresh", Ready = "true", RuleId = "r", RuleVersion = "2",
            RuleDigest = "x", RuleChanged = "false", SourceVersionDigest = "y", Historical = false };
        Eq(check, CardPageText.DeckDigestLine(plain, "d"),
            "deck_digest=d · state=fresh · ready=true · rule=r v2 digest=x · rule_changed=false · source_graph= · source_version_digest=y",
            "deck digest line non-historical");
        Eq(check, CardPageText.IssuesText(sh), "[NF-CDR-003] cards[1] 坏来源 → 修复：重跑来源", "issues text");
        Eq(check, CardPageText.LoadedStatus(sh, "deck_a", 2),
            "已加载卡片组 deck_a（2 张卡；pending changed=1 added=2 removed=3 unchanged=4；状态行有文字标记）",
            "loaded status outdated");
        Eq(check, CardPageText.LoadedStatus(plain, "deck_b", 0),
            "已加载卡片组 deck_b（0 张卡；状态行有文字标记）", "loaded status fresh");

        var cover = sh.Cards[0];
        Eq(check, CardPageText.CardTag(cover.State), "[fresh]", "tag fresh");
        Eq(check, CardPageText.CardTag("outdated"), "[OUTDATED]", "tag outdated");
        Eq(check, CardPageText.CardTag("invalid"), "[INVALID]", "tag invalid");
        Eq(check, CardPageText.CardTag("removed"), "[REMOVED]", "tag removed");
        Eq(check, CardPageText.CardTag("anything"), "[fresh]", "tag default fresh");
        check(cover.Tweak is null && cover.Rationale.Why == "why-1" && cover.Rationale.Path == "cards[0]",
            "cover tweak null + rationale fields");
        check(cover.SourceRefs.Count == 2 && cover.SourceRefs[1].SourceId == "src2" && cover.SourceRefs[1].Digest == "d2",
            "source_refs skip non-object items");
        Eq(check, CardPageText.CardLine(cover), "[fresh] #0 cover · 封面 ·  · tweaked=false", "cover card line");
        Eq(check, CardPageText.CardDetail(cover, "card_cover"), string.Join("\n", new[] {
            "card card_cover · role=cover · ordinal=0 · state=fresh",
            "title: 封面",
            "body: ",
            "rationale: rule=r1 rule_id=rid basis=basis-1 why=why-1 path=cards[0]",
            "tweak=null · tweak_digest=td1",
            "source_ref: source_id=src1 kind=point_unit ref=p1 v1 digest=d1 path=p1.md",
            "source_ref: source_id=src2 kind=point_unit ref=p2 v2 digest=d2 path=p2.md",
            "source_digest=sd1 · base_digest=bd1 · render_digest=rd1",
        }), "cover card detail");

        var point = sh.Cards[1];
        check(point.Tweak is not null, "point tweak object view");
        if (point.Tweak is not null)
        {
            check(point.Tweak.Title == "T" && point.Tweak.Body == "B" && point.Tweak.Prefix == "P" &&
                point.Tweak.Suffix == "S" && point.Tweak.Emphasis == "strong", "tweak fields");
            Eq(check, point.Tweak.RawJson, "{\"title\":\"T\",\"body\":\"B\",\"prefix\":\"P\",\"suffix\":\"S\",\"emphasis\":\"strong\"}",
                "tweak RawJson compact like old ToJsonString");
        }
        Eq(check, CardPageText.CardLine(point), "[OUTDATED] #1 point · 要点 · line1 / line2 · tweaked=true", "point card line");
        Eq(check, CardPageText.CardDetail(point, "card_point"), string.Join("\n", new[] {
            "card card_point · role=point · ordinal=1 · state=outdated",
            "title: 要点",
            "body: line1\nline2",
            "rationale: rule=r2 rule_id=rid2 basis=basis-2 why=why-2 path=cards[1]",
            "tweak={\"title\":\"T\",\"body\":\"B\",\"prefix\":\"P\",\"suffix\":\"S\",\"emphasis\":\"strong\"} · tweak_digest=td2",
            "source_ref: source_id=src1 kind=point_unit ref=p1 v1 digest=d1 path=p1.md",
            "source_digest=sd2 · base_digest=bd2 · render_digest=rd2",
        }), "point card detail");

        var longCard = new CardItemView { Id = "c", Role = "point", Ordinal = "9", State = "removed", Title = "长",
            Body = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" };
        Eq(check, CardPageText.CardLine(longCard),
            "[REMOVED] #9 point · 长 · abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUV… · tweaked=false",
            "card line body truncated at 48");
        Eq(check, CardPageText.Short("0123456789abcdefXYZ"), "0123456789abcdef…", "Short >16 adds ellipsis");
        Eq(check, CardPageText.Short("short"), "short", "Short <=16 unchanged");
    }

    private static void DiffAndWrite(Action<bool, string> check)
    {
        var diff = CardViewParser.Diff(Resp("{}"));
        check(diff is not null && diff.DiffDigest == "", "empty diff object parses defaults");
        var parsedShow = CardViewParser.Show(Resp(ShowJson));
        check(parsedShow?.Pending is not null, "pending diff parsed");
        if (parsedShow is null || parsedShow.Pending is null) return;
        var d = parsedShow.Pending;
        check(d.Added.Count == 1 && d.Added[0].CardId == "card_added" && d.Added[0].Ordinal == "5", "diff added view");
        check(d.Removed.Count == 1 && d.Removed[0].CardId == "card_removed", "diff removed view");
        check(d.Changed.Count == 2, "diff changed view count");
        check(d.Changed[0].Before.Title == "旧标题" && d.Changed[0].After.Body == "新正文", "diff before/after view");
        check(d.Changed[0].FirstSourceRef is not null && d.Changed[0].FirstSourceRef!.SourceId == "src1" &&
            d.Changed[0].FirstSourceRef!.Path == "p1.md", "diff changed first source_ref[0]");
        check(d.Changed[1].FirstSourceRef is null && d.Changed[1].Before.Title == "" && d.Changed[1].After.Body == "",
            "diff changed second: non-object source_refs[0] ignored, missing before/after empty");
        Eq(check, string.Join("\n", CardPageText.DiffLines(d)), string.Join("\n", new[] {
            "[ADDED] + card_added · role=point · ordinal=5",
            "[REMOVED] - card_removed · role=point · ordinal=6",
            "[CHANGED] ~ card_point · role=point · before=旧标题 / 旧正文 · after=新标题 / 新正文 · before_digest=beforedig1234567… · after_digest=afterdig12345678… · source=src1 · path=p1.md",
            "[CHANGED] ~ card_point2 · role=point · before= /  · after= /  · before_digest= · after_digest=",
            "[UNCHANGED] 4 张未变 · diff_digest=diffdig123456789…",
        }), "diff lines");
        Eq(check, CardPageText.DiffStatus(d),
            "diff：changed=1 added=2 removed=3 unchanged=4 · diff_digest=diffdig123456789…（行首 [ADDED]/[REMOVED]/[CHANGED]/[UNCHANGED] 文字标记）",
            "diff status text");

        var write = CardViewParser.Write(Resp("{\"previous_deck_digest\":\"prev\"," +
            "\"changed\":[1,2],\"added\":[{\"x\":1}],\"removed\":[\"skip\"],\"untouched\":2," +
            "\"deck_digest\":\"newdig1234567890XYZ\",\"already\":true," +
            "\"diff\":{\"summary\":{\"unchanged\":\"7\"},\"diff_digest\":\"d2\"}}"));
        check(write is not null, "write parsed");
        if (write is null) return;
        check(write.PreviousDeckDigest == "prev" && write.ChangedCount == 2 && write.AddedCount == 1 &&
            write.RemovedCount == 1 && write.Untouched == "2" && write.Already, "write counts from raw array length");
        check(write.Diff is not null && write.Diff.Summary.Unchanged == "7" && write.Diff.DiffDigest == "d2", "write diff view");
        Eq(check, CardPageText.WriteStatus(write, "已微调"),
            "已微调 · changed=2 · added=1 · removed=1 · untouched=2 · deck_digest=newdig1234567890… · already（幂等，未写盘）",
            "write status with already");
        var strAlready = CardViewParser.Write(Resp("{\"already\":\"true\"}"));
        check(strAlready is not null && !strAlready.Already && strAlready.ChangedCount == 0 && strAlready.Diff is null,
            "write already strict JSON true; missing arrays -> 0; missing diff -> null");
        if (strAlready is not null)
            Eq(check, CardPageText.WriteStatus(strAlready, "ok"), "ok · changed=0 · added=0 · removed=0 · untouched= · deck_digest=",
                "write status defaults");
    }

    private static void TweakDraftAndRequest(Action<bool, string> check)
    {
        check(CardTweakDraft.FromInputs(null, null, null, null, 0).IsEmpty, "draft null inputs empty");
        check(CardTweakDraft.FromInputs("   ", "", "\t", " ", 0).IsEmpty, "draft whitespace-only inputs empty");
        var d = CardTweakDraft.FromInputs(" T ", "", null, "S", 0);
        check(!d.IsEmpty && d.Title == " T " && d.Body == "" && d.Prefix == "" && d.Suffix == "S" && d.Emphasis == "",
            "draft FromInputs keeps raw text (no trim) + emphasis index 0 -> empty");
        var t = CardRequestJson.Tweak(d);
        check(t.Count == 2 && t["title"]?.GetValue<string>() == " T " && t["suffix"]?.GetValue<string>() == "S",
            "request json only non-blank fields with raw values");
        check(t["body"] is null && t["prefix"] is null && t["emphasis"] is null, "request json omits blank fields");
        var em = CardTweakDraft.FromInputs("", "", "", "", 2);
        check(em.Emphasis == "em" && !em.IsEmpty, "emphasis index 2 -> em is non-empty draft");
        var t2 = CardRequestJson.Tweak(em);
        check(t2.Count == 1 && t2["emphasis"]?.GetValue<string>() == "em", "request json emphasis only");
        var em0 = CardTweakDraft.FromInputs("", "", "", "", 0);
        check(em0.Emphasis == "" && em0.IsEmpty && CardRequestJson.Tweak(em0).Count == 0, "emphasis index 0 -> omitted, empty request");
        var em9 = CardTweakDraft.FromInputs("", "", "", "", 9);
        check(em9.Emphasis == "" && em9.IsEmpty, "emphasis unknown index -> empty");
        var raw = CardTweakDraft.FromInputs("原样", "B", "P", "S", 0);
        var t3 = CardRequestJson.Tweak(raw);
        check(t3.Count == 4 && t3["title"]?.GetValue<string>() == "原样" && t3["body"]?.GetValue<string>() == "B" &&
            t3["prefix"]?.GetValue<string>() == "P" && t3["suffix"]?.GetValue<string>() == "S", "request json four text fields");
    }

    private static void NullFallbacks(Action<bool, string> check)
    {
        var fail = CoreResponse.Parse("{\"ok\":false,\"exit\":3,\"error\":{\"code\":\"NF-CDR-005\",\"message\":\"m\",\"fix\":\"f\"}}");
        check(CardViewParser.List(fail) is null && CardViewParser.Rule(fail) is null && CardViewParser.Show(fail) is null &&
            CardViewParser.Diff(fail) is null && CardViewParser.Write(fail) is null, "no result -> all parsers null (page Err path)");
        var arrayRoot = Resp("[1,2]");
        check(CardViewParser.List(arrayRoot) is null && CardViewParser.Rule(arrayRoot) is null && CardViewParser.Show(arrayRoot) is null &&
            CardViewParser.Diff(arrayRoot) is null && CardViewParser.Write(arrayRoot) is null, "non-object result -> all parsers null");
        var strRoot = Resp("\"x\"");
        check(CardViewParser.List(strRoot) is null && CardViewParser.Show(strRoot) is null, "string result -> null");
        var emptyObj = Resp("{}");
        var list = CardViewParser.List(emptyObj);
        check(list is not null && list.Count == "" && list.Decks.Count == 0, "empty object list defaults");
        var show = CardViewParser.Show(emptyObj);
        check(show is not null && show.Cards.Count == 0 && show.Issues.Count == 0 && show.Pending is null &&
            show.Historical == false && show.State == "" && show.PendingSummary.Changed == "", "empty object show defaults");
        var write = CardViewParser.Write(emptyObj);
        check(write is not null && write.ChangedCount == 0 && write.Already == false && write.Diff is null,
            "empty object write defaults");
        check(CardPageText.IssuesText(new CardDeckView()) == "", "empty issues text");
        Eq(check, CardPageText.DiffLines(new CardDiffView())[0],
            "[UNCHANGED]  张未变 · diff_digest=", "empty diff still has unchanged line");
    }
}
