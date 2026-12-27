using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Projection;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ProjectionPage typed view / parser / tweak 请求构造 / 文案 / ViewModel 边界单测（不依赖 core/UI）。</summary>
internal static class ProjectionViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            ListingViews(check);
            DetailViews(check);
            ImpactViews(check);
            WriteViews(check);
            BoolAndShapeSemantics(check);
            TweakDraftAndRequest(check);
            TextHelpers(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "ProjectionViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string ListingJson = """
        {
          "schema":"nf-projection-list/1",
          "count":3,
          "projections":[
            {"id":"proj_aaaa","title":"标题A","state":"fresh","affected":0,"fresh":5,"placement_count":5,"projection_digest":"abcdef0123456789abcdef0123456789"},
            {"id":"proj_bbbb","title":"标题B","state":"affected","affected":2,"fresh":3,"placement_count":5,"projection_digest":"short"},
            "skip",
            {"id":"proj_cccc"}
          ]
        }
        """;

    private const string DetailJson = """
        {
          "schema":"nf-projection-show/1",
          "projection_digest":"digest-0123456789abcdef-XYZ",
          "state":"affected",
          "fresh":2,
          "affected":3,
          "historical":true,
          "sources":[
            {"id":"src_a","kind":"point_unit","ref":"pt_1","recorded_digest":"rec1","current_digest":"cur1","state":"changed","link":{"path":"units.pt_1","extra":1}},
            {"id":"src_b","kind":"computed_number","ref":"cn_2","recorded_digest":"","current_digest":null,"state":"fresh","link":"not-object"}
          ],
          "placements":[
            {"id":"pl_a","state":"affected","form":"longform","unit_id":"u1","path":"longform.p[0]","source_id":"src_a","source_digest":"sdig-aaaa","render_digest":"rdig-bbbb","rendered":"渲染文本A","source_version":3,"tweak":{"prefix":"前缀","suffix":"后缀","label":"标签","emphasis":"strong"},"tweak_digest":"tdig1"},
            {"id":"pl_b","state":"fresh","form":"cards","unit_id":"u2","path":"cards.p[0]","source_id":"src_b","source_digest":"sdig-cccc","render_digest":"rdig-dddd","rendered":"","source_version":1,"tweak":null,"tweak_digest":""},
            {"id":"pl_c","state":"weird state","form":"qa","unit_id":"u3","path":"qa.p[0]","source_id":"src_a","source_digest":"s","render_digest":"r","rendered":"R","tweak":"not-object"},
            "skip",
            {"id":"pl_d","state":"fresh"}
          ],
          "issues":[
            {"code":"NF-PRJ-001","path":"src_a","message":"坏 source","fix":"修 source"},
            "skip",
            null,
            {"code":"NF-PRJ-002"}
          ]
        }
        """;

    private const string ImpactJson = """
        {
          "schema":"nf-projection-impact/1",
          "impact_digest":"impact-digest-1234567890",
          "complete":false,
          "summary":{"total":5,"affected":2,"fresh":3,"tweaked_affected":1},
          "changed_sources":[
            {"id":"src_a","kind":"point_unit","old_digest":"old-a-0123456789","new_digest":"new-a-0123456789"},
            {"id":"src_b","old_digest":"o","new_digest":"n"},
            "skip",
            null
          ],
          "affected":[
            {"placement_id":"pl_a","form":"longform","unit_id":"u1","path":"longform.p[0]","source_id":"src_a","tweaked":true,"old_digest":"old-a-0123456789","new_digest":"new-a-0123456789","old_render_digest":"or-a","new_render_digest":"nr-a"},
            {"placement_id":"pl_b","form":"cards","unit_id":"u2","path":"cards.p[0]","source_id":"src_a","tweaked":"true","old_digest":"x","new_digest":"y","old_render_digest":"","new_render_digest":""},
            "skip"
          ],
          "issues":[{"code":"NF-PRJ-010","path":"src_b","message":"missing","fix":"补回"}]
        }
        """;

    private static void ListingViews(Action<bool, string> check)
    {
        var l = ProjectionViewParser.Listing(Resp(ListingJson));
        check(l is not null, "listing parsed");
        if (l is null) return;
        check(l.Count == "3" && l.Projections.Count == 3, "listing count and object projections only");
        var p0 = l.Projections[0];
        check(p0.Id == "proj_aaaa" && p0.Title == "标题A" && p0.State == "fresh" && p0.Affected == "0" &&
              p0.Fresh == "5" && p0.PlacementCount == "5" &&
              p0.ProjectionDigest == "abcdef0123456789abcdef0123456789", "listing item fields");
        Eq(check, ProjectionPageText.ListLine(p0),
            "proj_aaaa · 标题A · state=fresh · affected=0 · fresh=5 · placements=5 · digest=abcdef0123456789…",
            "listing line");
        Eq(check, ProjectionPageText.ListLine(l.Projections[1]),
            "proj_bbbb · 标题B · state=affected · affected=2 · fresh=3 · placements=5 · digest=short",
            "listing affected line");
        Eq(check, ProjectionPageText.ListLine(l.Projections[2]),
            "proj_cccc ·  · state= · affected= · fresh= · placements= · digest=",
            "listing missing fields line");
        Eq(check, ProjectionPageText.ListStatus(l),
            "投影图数：3（只读列表；选择后点「加载投影」或回车）", "listing status");
        var odd = ProjectionViewParser.Listing(Resp("{\"count\":\"x\",\"projections\":\"nope\"}"));
        check(odd is not null && odd.Count == "x" && odd.Projections.Count == 0, "listing non-array projections empty");
    }

    private static void DetailViews(Action<bool, string> check)
    {
        var d = ProjectionViewParser.Detail(Resp(DetailJson));
        check(d is not null, "detail parsed");
        if (d is null) return;
        check(d.ProjectionDigest == "digest-0123456789abcdef-XYZ" && d.State == "affected" &&
              d.Fresh == "2" && d.Affected == "3" && d.Historical, "detail header fields");
        check(d.Sources.Count == 2 && d.Placements.Count == 4 && d.Issues.Count == 4,
            "detail object sources/placements and raw issues length");

        var s0 = d.Sources[0];
        check(s0.Id == "src_a" && s0.Kind == "point_unit" && s0.Ref == "pt_1" &&
              s0.RecordedDigest == "rec1" && s0.CurrentDigest == "cur1" &&
              s0.State == "changed" && s0.LinkPath == "units.pt_1", "source fields with link object path");
        check(d.Sources[1].LinkPath == "" && d.Sources[1].CurrentDigest == "", "source non-object link and null digest empty");
        Eq(check, ProjectionPageText.SourceLine(s0),
            "src_a · point_unit · ref=pt_1 · recorded=rec1 · current=cur1 · state=changed · link=units.pt_1",
            "source line");
        Eq(check, ProjectionPageText.SourceLine(d.Sources[1]),
            "src_b · computed_number · ref=cn_2 · recorded= · current= · state=fresh · link=",
            "source line empty fields");

        var p0 = d.Placements[0];
        check(p0.Id == "pl_a" && p0.State == "affected" && p0.Form == "longform" && p0.UnitId == "u1" &&
              p0.Path == "longform.p[0]" && p0.SourceId == "src_a" && p0.SourceDigest == "sdig-aaaa" &&
              p0.RenderDigest == "rdig-bbbb" && p0.Rendered == "渲染文本A" &&
              p0.SourceVersion == "3" && p0.TweakDigest == "tdig1", "placement fields");
        check(p0.HasTweak, "placement object tweak detected");
        var legacyDoc = JsonNode.Parse(DetailJson);
        var legacyTweak = legacyDoc?["placements"]?[0]?["tweak"]?.ToJsonString() ?? "";
        Eq(check, p0.TweakText, legacyTweak, "placement tweak text equals legacy ToJsonString");

        var p1 = d.Placements[1];
        check(!p1.HasTweak && p1.TweakText == "null", "null tweak is not object and renders null");
        var p2 = d.Placements[2];
        check(!p2.HasTweak && p2.TweakText == "null", "string tweak is not object");
        var p3 = d.Placements[3];
        check(p3.Id == "pl_d" && p3.State == "fresh" && p3.Form == "" && p3.HasTweak == false, "missing placement fields empty");

        Eq(check, ProjectionPageText.PlacementLine(p0),
            "[AFFECTED] pl_a · form=longform · unit=u1 · path=longform.p[0] · src=src_a · digest=sdig-aaaa · tweaked=true · render=rdig-bbbb",
            "placement affected line");
        Eq(check, ProjectionPageText.PlacementLine(p1),
            "[fresh] pl_b · form=cards · unit=u2 · path=cards.p[0] · src=src_b · digest=sdig-cccc · tweaked=false · render=rdig-dddd",
            "placement fresh line");
        Eq(check, ProjectionPageText.PlacementLine(p2),
            "[weird state] pl_c · form=qa · unit=u3 · path=qa.p[0] · src=src_a · digest=s · tweaked=false · render=r",
            "placement other state tag line");
        Eq(check, ProjectionPageText.PlacementLine(p3),
            "[fresh] pl_d · form= · unit= · path= · src= · digest= · tweaked=false · render=",
            "placement missing fields line");

        Eq(check, ProjectionPageText.DetailSummary(d),
            "projection_digest=digest-0123456789abcdef-XYZ · state=affected · fresh=2 · affected=3 · historical snapshot",
            "detail summary text");
        Eq(check, ProjectionPageText.LoadedStatus("proj_a", d.Placements.Count),
            "已加载投影 proj_a（4 placements；受影响行有 [AFFECTED] 文字标记）", "loaded status text");

        Eq(check, ProjectionPageText.IssueLines(d.Issues),
            "[NF-PRJ-001] src_a 坏 source → 修复：修 source\n" +
            "[]   → 修复：\n" +
            "[]   → 修复：\n" +
            "[NF-PRJ-002]   → 修复：",
            "detail issue lines include non-object/null entries");
        Eq(check, ProjectionPageText.IssueLines(Array.Empty<ProjectionIssueView>()), "",
            "empty issue lines empty");

        Eq(check, ProjectionPageText.PlacementDetail(p0, "pl_a"),
            "placement pl_a · state=affected · rendered: 渲染文本A · render_digest=rdig-bbbb · source_id=src_a" +
            " · source_version=3 · source_digest=sdig-aaaa · tweak=" + legacyTweak + " · tweak_digest=tdig1",
            "placement detail with object tweak");
        Eq(check, ProjectionPageText.PlacementDetail(p1, "pl_b"),
            "placement pl_b · state=fresh · rendered:  · render_digest=rdig-dddd · source_id=src_b" +
            " · source_version=1 · source_digest=sdig-cccc · tweak=null · tweak_digest=",
            "placement detail without tweak");
    }

    private static void ImpactViews(Action<bool, string> check)
    {
        var imp = ProjectionViewParser.Impact(Resp(ImpactJson));
        check(imp is not null, "impact parsed");
        if (imp is null) return;
        check(imp.Affected.Count == 2, "impact affected object items only");
        check(imp.Summary.Affected == "2" && imp.Summary.Fresh == "3" && imp.Summary.TweakedAffected == "1",
            "impact summary fields");
        check(imp.ImpactDigest == "impact-digest-1234567890" && imp.IsIncomplete, "impact digest and incomplete");
        check(imp.ChangedSources.Count == 4, "changed_sources raw array items retained");

        var a0 = imp.Affected[0];
        check(a0.PlacementId == "pl_a" && a0.Form == "longform" && a0.UnitId == "u1" &&
              a0.Path == "longform.p[0]" && a0.SourceId == "src_a" && a0.Tweaked &&
              a0.OldDigest == "old-a-0123456789" && a0.NewDigest == "new-a-0123456789" &&
              a0.OldRenderDigest == "or-a" && a0.NewRenderDigest == "nr-a", "impact affected fields");
        check(!imp.Affected[1].Tweaked, "tweaked string true is not JSON true");
        Eq(check, ProjectionPageText.ImpactLine(a0),
            "pl_a · form=longform · unit=u1 · path=longform.p[0] · source=src_a · tweaked=true" +
            " · old=old-a-0123456789 → new=new-a-0123456789 · old_render=or-a → new_render=nr-a",
            "impact affected line");
        Eq(check, ProjectionPageText.ImpactLine(imp.Affected[1]),
            "pl_b · form=cards · unit=u2 · path=cards.p[0] · source=src_a · tweaked=false" +
            " · old=x → new=y · old_render= → new_render=",
            "impact affected line false tweaked");

        check(imp.ChangedSources[0].Id == "src_a" && imp.ChangedSources[0].OldDigest == "old-a-0123456789" &&
              imp.ChangedSources[0].NewDigest == "new-a-0123456789", "changed source fields");
        check(imp.ChangedSources[2].Id == "" && imp.ChangedSources[3].Id == "", "changed source non-object items empty");
        Eq(check, ProjectionPageText.ChangedSources(imp.ChangedSources),
            "src_a:old-a-0123456789→new-a-0123456789, src_b:o→n, :→, :→", "changed sources text");
        Eq(check, ProjectionPageText.ImpactStatus(imp),
            "影响面：affected=2 · fresh=3 · tweaked_affected=1 · changed_sources=[src_a:old-a-0123456789→new-a-0123456789, src_b:o→n, :→, :→]" +
            " · impact_digest=impact-digest-12… · INCOMPLETE（有坏 source，见 issues）",
            "impact status text");
        Eq(check, ProjectionPageText.IssueLines(imp.Issues),
            "[NF-PRJ-010] src_b missing → 修复：补回", "impact issue lines");

        var noIssues = ProjectionViewParser.Impact(Resp(
            "{\"complete\":true,\"summary\":{\"affected\":0},\"changed_sources\":[],\"affected\":[],\"issues\":[]}"));
        check(noIssues is not null && !noIssues.IsIncomplete && noIssues.Affected.Count == 0 &&
              noIssues.ChangedSources.Count == 0 && noIssues.Issues.Count == 0, "complete impact empty arrays");
        if (noIssues is not null)
            Eq(check, ProjectionPageText.ImpactStatus(noIssues),
                "影响面：affected=0 · fresh= · tweaked_affected= · changed_sources=[] · impact_digest="
                , "impact status minimal");
    }

    private static void WriteViews(Action<bool, string> check)
    {
        var w = ProjectionViewParser.Write(Resp(
            "{\"changed\":[{\"placement_id\":\"pl_a\"},\"x\",null],\"untouched\":7,\"projection_digest\":\"proj-digest-0123456789abcdef\",\"already\":true}"));
        check(w is not null, "write parsed");
        if (w is null) return;
        check(w.ChangedCount == 3 && w.Untouched == "7" &&
              w.ProjectionDigest == "proj-digest-0123456789abcdef" && w.Already, "write fields and raw changed count");
        Eq(check, ProjectionPageText.WriteStatus(
                "已重投影 affected placements（fresh 字节不变；旧 projection 快照保留）", w),
            "已重投影 affected placements（fresh 字节不变；旧 projection 快照保留） · changed=3 · untouched=7" +
            " · projection_digest=proj-digest-0123… · already（幂等，未写盘）",
            "write status already");
        var reset = ProjectionViewParser.Write(Resp("{\"changed\":[],\"untouched\":0,\"projection_digest\":\"d\"}"));
        check(reset is not null && reset.ChangedCount == 0 && !reset.Already, "write defaults");
        if (reset is not null)
            Eq(check, ProjectionPageText.WriteStatus("已还原 pl_a 到 canonical source（来源链不变）", reset),
                "已还原 pl_a 到 canonical source（来源链不变） · changed=0 · untouched=0 · projection_digest=d",
                "write status without already");
        var noChanged = ProjectionViewParser.Write(Resp("{\"changed\":\"nope\",\"single\":true}"));
        check(noChanged is not null && noChanged.ChangedCount == 0 && noChanged.Untouched == "" && !noChanged.Already,
            "write non-array changed counts zero");
    }

    private static void BoolAndShapeSemantics(Action<bool, string> check)
    {
        check(ProjectionViewParser.Listing(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null,
            "missing result -> null listing");
        foreach (var body in new[] { "[]", "null", "5", "\"text\"", "true" })
        {
            var res = Resp(body);
            check(ProjectionViewParser.Listing(res) is null && ProjectionViewParser.Detail(res) is null &&
                  ProjectionViewParser.Impact(res) is null && ProjectionViewParser.Write(res) is null,
                "non-object result -> all parsers null: " + body);
        }

        var empty = Resp("{}");
        var el = ProjectionViewParser.Listing(empty);
        var ed = ProjectionViewParser.Detail(empty);
        var ei = ProjectionViewParser.Impact(empty);
        var ew = ProjectionViewParser.Write(empty);
        check(el is not null && el.Count == "" && el.Projections.Count == 0, "empty object listing defaults");
        check(ed is not null && ed.ProjectionDigest == "" && ed.State == "" && ed.Fresh == "" && ed.Affected == "" &&
              !ed.Historical && ed.Sources.Count == 0 && ed.Placements.Count == 0 && ed.Issues.Count == 0,
            "empty object detail defaults");
        check(ei is not null && ei.Affected.Count == 0 && ei.Summary.Affected == "" && ei.Summary.Fresh == "" &&
              ei.Summary.TweakedAffected == "" && ei.ChangedSources.Count == 0 && ei.ImpactDigest == "" &&
              !ei.IsIncomplete && ei.Issues.Count == 0, "empty object impact defaults");
        check(ew is not null && ew.ChangedCount == 0 && ew.Untouched == "" && ew.ProjectionDigest == "" && !ew.Already,
            "empty object write defaults");

        var histString = ProjectionViewParser.Detail(Resp("{\"historical\":\"true\"}"));
        check(histString is not null && !histString.Historical, "historical string true is not true");
        var histNumber = ProjectionViewParser.Detail(Resp("{\"historical\":1}"));
        check(histNumber is not null && !histNumber.Historical, "historical number 1 is not true");
        var histNull = ProjectionViewParser.Detail(Resp("{\"historical\":null}"));
        check(histNull is not null && !histNull.Historical, "historical null is not true");

        var incompleteTrue = ProjectionViewParser.Impact(Resp("{\"complete\":true}"));
        check(incompleteTrue is not null && !incompleteTrue.IsIncomplete, "complete JSON true not incomplete");
        var incompleteMissing = ProjectionViewParser.Impact(Resp("{}"));
        check(incompleteMissing is not null && !incompleteMissing.IsIncomplete, "complete missing not incomplete");
        var incompleteString = ProjectionViewParser.Impact(Resp("{\"complete\":\"false\"}"));
        check(incompleteString is not null && !incompleteString.IsIncomplete, "complete string false not incomplete");
        var incompleteZero = ProjectionViewParser.Impact(Resp("{\"complete\":0}"));
        check(incompleteZero is not null && !incompleteZero.IsIncomplete, "complete number 0 not incomplete");
        var incompleteNull = ProjectionViewParser.Impact(Resp("{\"complete\":null}"));
        check(incompleteNull is not null && !incompleteNull.IsIncomplete, "complete null not incomplete");

        var tweaked = ProjectionViewParser.Impact(Resp(
            "{\"affected\":[{\"placement_id\":\"a\",\"tweaked\":true},{\"placement_id\":\"b\",\"tweaked\":\"true\"},{\"placement_id\":\"c\",\"tweaked\":1}]}"));
        check(tweaked is not null && tweaked.Affected.Count == 3 && tweaked.Affected[0].Tweaked &&
              !tweaked.Affected[1].Tweaked && !tweaked.Affected[2].Tweaked,
            "impact tweaked only JSON true");

        var alreadyString = ProjectionViewParser.Write(Resp("{\"already\":\"true\"}"));
        check(alreadyString is not null && !alreadyString.Already, "already string true is not true");
        var alreadyNumber = ProjectionViewParser.Write(Resp("{\"already\":1}"));
        check(alreadyNumber is not null && !alreadyNumber.Already, "already number 1 is not true");

        var oddDetail = ProjectionViewParser.Detail(Resp(
            "{\"sources\":{},\"placements\":\"x\",\"issues\":{},\"historical\":\"true\"}"));
        check(oddDetail is not null && oddDetail.Sources.Count == 0 && oddDetail.Placements.Count == 0 &&
              oddDetail.Issues.Count == 0 && !oddDetail.Historical, "detail non-array shapes default empty");
        var oddImpact = ProjectionViewParser.Impact(Resp(
            "{\"affected\":{},\"summary\":\"nope\",\"changed_sources\":{},\"issues\":\"x\",\"complete\":\"false\"}"));
        check(oddImpact is not null && oddImpact.Affected.Count == 0 && oddImpact.Summary.Affected == "" &&
              oddImpact.ChangedSources.Count == 0 && oddImpact.Issues.Count == 0 && !oddImpact.IsIncomplete,
            "impact non-object/array shapes default empty");
        var oddWrite = ProjectionViewParser.Write(Resp("{\"changed\":{},\"already\":\"true\"}"));
        check(oddWrite is not null && oddWrite.ChangedCount == 0 && !oddWrite.Already, "write odd shapes default");

        var text = ProjectionViewParser.Detail(Resp(
            "{\"projection_digest\":14,\"state\":true,\"fresh\":{\"a\":1},\"affected\":null,\"historical\":false}"));
        check(text is not null && text.ProjectionDigest == "14" && text.State == "true" &&
              text.Fresh == "{\"a\":1}" && text.Affected == "" && !text.Historical,
            "S text semantics number/string/bool/object/null");
        var quoted = ProjectionViewParser.Detail(Resp("{\"projection_digest\":\"中文\\\"引号\"}"));
        check(quoted is not null && quoted.ProjectionDigest == "中文\"引号", "S text string raw value");
    }

    private static void TweakDraftAndRequest(Action<bool, string> check)
    {
        var d1 = ProjectionTweakDraft.FromInputs(" 前 ", " 后 ", null, 0);
        check(d1.Prefix == " 前 " && d1.Suffix == " 后 " && d1.Label == "" && d1.Emphasis == "" && !d1.IsEmpty,
            "tweak draft keeps raw values and maps none emphasis");
        var blank = ProjectionTweakDraft.FromInputs(" ", "\t", null, 0);
        check(blank.IsEmpty, "whitespace-only tweak draft is empty like legacy Count == 0");
        var dStrong = ProjectionTweakDraft.FromInputs("", "", "标签", 1);
        var dEm = ProjectionTweakDraft.FromInputs("", "", null, 2);
        var dOther = ProjectionTweakDraft.FromInputs("", "", null, 3);
        check(dStrong.Emphasis == "strong" && !dStrong.IsEmpty, "emphasis index 1 is strong");
        check(dEm.Emphasis == "em", "emphasis index 2 is em");
        check(dOther.Emphasis == "" && dOther.IsEmpty, "emphasis other index is empty");

        var draft = ProjectionTweakDraft.FromInputs(" 前 ", "  ", "标签", 1);
        var req = ProjectionRequestJson.Tweak(draft);
        var expected = new JsonObject { ["prefix"] = " 前 ", ["label"] = "标签", ["emphasis"] = "strong" };
        check(JsonNode.DeepEquals(req, expected), "tweak request object matches legacy BuildTweak keys/values");
        check(req.Count == 3 && !req.ContainsKey("suffix"), "blank suffix excluded from tweak request");
        var emptyReq = ProjectionRequestJson.Tweak(blank);
        check(emptyReq.Count == 0, "empty tweak draft request count zero");
        var fullReq = ProjectionRequestJson.Tweak(d1);
        check(JsonNode.DeepEquals(fullReq, new JsonObject { ["prefix"] = " 前 ", ["suffix"] = " 后 " }),
            "prefix/suffix tweak request without emphasis");

        var threw = false;
        try { ProjectionRequestJson.Tweak(null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "tweak request rejects null draft");
    }

    private static void TextHelpers(Action<bool, string> check)
    {
        Eq(check, ProjectionPageText.Short(null), "", "short null");
        Eq(check, ProjectionPageText.Short(""), "", "short empty");
        Eq(check, ProjectionPageText.Short("0123456789abcdef"), "0123456789abcdef", "short 16 unchanged");
        Eq(check, ProjectionPageText.Short("0123456789abcdefX"), "0123456789abcdef…", "short 17 ellipsis");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new ProjectionPageViewModel();
        check(vm.GraphId == "" && vm.CurrentDigest == "" && vm.SelectedPlacement == "" &&
              vm.PlacementIds.Count == 0, "vm initially empty");
        check(vm.PlacementIndex("x") == -1 && vm.PlacementIdAt(-1) == "" && vm.PlacementIdAt(0) == "",
            "vm initial lookups");

        var d = ProjectionViewParser.Detail(Resp(DetailJson));
        check(d is not null, "detail parsed for vm");
        if (d is null) return;
        vm.AcceptDetail("proj_a", d);
        check(vm.GraphId == "proj_a" && vm.CurrentDigest == "digest-0123456789abcdef-XYZ" &&
              vm.PlacementIds.Count == 4, "vm accepts detail graph/digest/placement ids");
        check(vm.PlacementIds[0] == "pl_a" && vm.PlacementIds[3] == "pl_d" &&
              vm.PlacementIndex("pl_c") == 2 && vm.PlacementIndex("missing") == -1,
            "vm placement ids keep object placement order");
        check(vm.PlacementIdAt(1) == "pl_b" && vm.PlacementIdAt(4) == "", "vm placement id at bounds");
        vm.SelectPlacement("pl_c");
        check(vm.SelectedPlacement == "pl_c", "vm selects placement");

        var d2 = ProjectionViewParser.Detail(Resp("{\"projection_digest\":\"d2\",\"placements\":[{\"id\":\"pl_x\"}]}"));
        check(d2 is not null, "second detail parsed");
        if (d2 is not null) vm.AcceptDetail("proj_b", d2);
        check(vm.GraphId == "proj_b" && vm.CurrentDigest == "d2" && vm.PlacementIds.Count == 1 &&
              vm.PlacementIds[0] == "pl_x", "vm replaces graph and placement ids");
        check(vm.SelectedPlacement == "" && !vm.CanWrite("proj_b", false), "switch graph drops prior review and selection");
        var impact = new ProjectionImpactView { GraphId = "proj_b", GraphDigest = "d2", ImpactDigest = "i", ConfirmedComplete = true };
        vm.Review(impact);
        vm.SelectPlacement("pl_x");
        check(vm.CanWrite("proj_b", true) && !vm.CanWrite("proj_a", false), "review belongs to displayed graph");
        vm.Review(impact with { GraphDigest = "d1" });
        check(!vm.CanWrite("proj_b", false), "stale impact cannot authorize write");
        vm.Review(impact with { ConfirmedComplete = false });
        check(!vm.CanWrite("proj_b", true), "incomplete impact cannot authorize write");
        var failed = ProjectionViewParser.Detail(Resp("[]"));
        check(failed is null && vm.GraphId == "proj_b" && vm.CurrentDigest == "d2",
            "failed parse does not change vm state");
        var threw = false;
        try { vm.AcceptDetail("x", null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "vm rejects null detail");
    }
}
