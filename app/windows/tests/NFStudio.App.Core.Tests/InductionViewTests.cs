using System.Text.Json;
using NFStudio.App.Core.Domain.Induction;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：InductionPage typed view / parser / proposal 编辑 / 文案 / ViewModel 边界单测（不依赖 core/UI）。</summary>
internal static class InductionViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            DraftAndText(check);
            ProposalEditing(check);
            CheckReport(check);
            ApplyResult(check);
            EdgeCases(check);
            ViewModelShape(check);
        }
        catch (Exception ex)
        {
            check(false, "InductionViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string DraftJson = """
        {
          "id": "rind_abc",
          "state": "draft",
          "induction_digest": "d1",
          "candidates": [
            {"cid": "c1", "kind": "slot", "status": "proposed", "support": 2, "coverage": "2/2",
             "evidence": [{"sid": "S2", "path": "blocks/0", "quote": "q2"}, {"sid": "S1", "path": "blocks/1"}, "skip"],
             "proposal": {"name": "Body", "kind": "text", "required": true, "examples": ["a", "b"]},
             "diff": [{"path": "/name", "op": "replace"}],
             "original_proposal": {"name": "old"}},
            "junk",
            {"cid": "c2", "kind": "structure", "status": "accepted", "support": "3", "coverage": "1/1",
             "evidence": "not-array",
             "proposal": {"node": "Header", "label": "Risk", "level": 2},
             "original_proposal": null,
             "diff": []},
            {"cid": "c3", "kind": "term", "status": "edited", "proposal": "not-object", "diff": null}
          ]
        }
        """;

    private static void DraftAndText(Action<bool, string> check)
    {
        var d = InductionParser.Draft(Resp(DraftJson));
        check(d is not null, "draft parses");
        if (d is null) return;
        Eq(check, d.Id, "rind_abc", "draft id");
        Eq(check, d.State, "draft", "draft state");
        Eq(check, d.InductionDigest, "d1", "draft induction digest");
        Eq(check, InductionText.DigestLine(d), "induction_id=rind_abc · state=draft · induction_digest=d1", "digest line");
        Eq(check, InductionText.StartStatus(d, d.Candidates.Count),
            "已打开反推草案（state=draft）· 候选 3 条；请逐条接受/修改/丢弃后 check", "start status");
        check(d.Candidates.Count == 3, "candidates skip non-object entries");
        if (d.Candidates.Count != 3) return;

        const string PropJson = "{\"name\":\"Body\",\"kind\":\"text\",\"required\":true,\"examples\":[\"a\",\"b\"]}";
        var c1 = d.Candidates[0];
        Eq(check, c1.Kind + "|" + c1.Cid + "|" + c1.Status, "slot|c1|proposed", "candidate fields");
        Eq(check, c1.Support, "2", "numeric support text");
        Eq(check, c1.Coverage, "2/2", "coverage text");
        check(c1.Evidence.Count == 2, "evidence skips non-object entries");
        Eq(check, c1.Evidence[0].Sid + "@" + c1.Evidence[0].Path + "=" + c1.Evidence[0].Quote, "S2@blocks/0=q2", "evidence full");
        Eq(check, c1.Evidence[1].Sid + "@" + c1.Evidence[1].Path + "=" + c1.Evidence[1].Quote, "S1@blocks/1=", "evidence quote missing");
        check(c1.HasOriginalProposal && c1.OriginalProposalIsObject, "object original_proposal marks edited");
        Eq(check, c1.OriginalProposalText, "{\"name\":\"old\"}", "original proposal compact text");
        check(c1.ProposalIsObject && c1.DiffIsNonEmptyArray, "proposal object + non-empty diff array");
        Eq(check, c1.DiffText ?? "?", "[{\"path\":\"/name\",\"op\":\"replace\"}]", "diff compact text");
        Eq(check, c1.Proposal.CompactText, PropJson, "proposal roundtrip text");
        Eq(check, c1.Proposal.Text("name"), "Body", "proposal text field");
        Eq(check, c1.Proposal.Text("required"), "true", "proposal bool text");
        check(c1.Proposal.Flag("required"), "proposal Flag bool true");
        Eq(check, c1.Proposal.Text("examples"), "[\"a\",\"b\"]", "proposal array text");
        Eq(check, c1.Proposal.ExamplesText, "[\"a\",\"b\"]", "proposal ExamplesText");
        Eq(check, c1.Proposal.Text("missing"), "", "proposal missing field empty");
        Eq(check, InductionText.CandidateLine(c1),
            "slot · c1 · proposed · support=2 · coverage=2/2 · evidence=S1,S2 (edited) · " + PropJson, "candidate line");
        Eq(check, InductionText.CandidateDetail(c1),
            "选中 slot 候选 c1 · status=proposed · support=2 / coverage=2/2 · 候选不是事实，接受/修改才进最终做法", "candidate detail");
        Eq(check, InductionText.EvidenceLine(c1),
            "证据（来源样例 + 块路径）：S2 @ blocks/0 引文：q2 | S1 @ blocks/1 · diff=[{\"path\":\"/name\",\"op\":\"replace\"}] · 原提案={\"name\":\"old\"}", "evidence line");
        Eq(check, InductionText.EditStatus("c1", c1),
            "已修改 c1 · status=proposed · diff=[{\"path\":\"/name\",\"op\":\"replace\"}]", "edit status");
        Eq(check, InductionText.DecideStatus("accept", "c1"), "已接受 c1；改过候选后请重新 check（同形/摘要会重算）。", "accept status");
        Eq(check, InductionText.DecideStatus("reject", "c1"), "已丢弃 c1；改过候选后请重新 check（同形/摘要会重算）。", "reject status");

        var c2 = d.Candidates[1];
        Eq(check, c2.Support + "|" + c2.Coverage, "3|1/1", "string support and coverage text");
        check(c2.Evidence.Count == 0, "non-array evidence yields no items");
        check(!c2.HasOriginalProposal && !c2.OriginalProposalIsObject && c2.OriginalProposalText == "", "null original_proposal is not present");
        check(c2.ProposalIsObject && !c2.DiffIsNonEmptyArray, "empty diff array is not non-empty");
        Eq(check, c2.DiffText ?? "?", "[]", "empty diff array compact text");
        Eq(check, c2.Proposal.Text("node"), "Header", "proposal node text");
        Eq(check, c2.Proposal.Text("level"), "2", "proposal number text");
        check(!c2.Proposal.Flag("required"), "missing required false");
        Eq(check, c2.Proposal.ExamplesText, "", "non-array examples text empty");
        Eq(check, InductionText.CandidateLine(c2),
            "structure · c2 · accepted · support=3 · coverage=1/1 · evidence= · {\"node\":\"Header\",\"label\":\"Risk\",\"level\":2}", "candidate line c2");
        Eq(check, InductionText.EvidenceLine(c2), "证据（来源样例 + 块路径）：", "evidence line c2");
        Eq(check, InductionText.EditStatus("c2", c2), "已修改 c2 · status=accepted · diff=[]", "edit status c2");

        var c3 = d.Candidates[2];
        check(!c3.ProposalIsObject && c3.Proposal.CompactText == "{}", "non-object proposal -> empty object");
        check(c3.DiffText is null && !c3.DiffIsNonEmptyArray && !c3.HasOriginalProposal, "null diff/original defaults");
        Eq(check, c3.Proposal.Text("name"), "", "empty proposal text field");
        Eq(check, InductionText.CandidateLine(c3), "term · c3 · edited · support= · coverage= · evidence= · ", "candidate line c3");
        Eq(check, InductionText.EditStatus("c3", c3), "已修改 c3 · status=edited · diff=[]", "edit status c3 null diff falls back to []");
        Eq(check, InductionText.EditStatus("ghost", null), "已修改 ghost · status= · diff=[]", "edit status missing candidate");
        Eq(check, InductionText.StartStatus(null, 0),
            "已打开反推草案（state=）· 候选 0 条；请逐条接受/修改/丢弃后 check", "start status without draft");

        var parsed = InductionProposal.TryParse("{\"name\":\"" + new string('x', 80) + "\"}", out var longProposal, out _);
        check(parsed == InductionProposalParse.Ok && longProposal is not null, "long proposal parses");
        if (longProposal is not null)
        {
            var line = InductionText.CandidateLine(new InductionCandidateView { Kind = "slot", Cid = "c-long", ProposalIsObject = true, Proposal = longProposal });
            Eq(check, line, "slot · c-long ·  · support= · coverage= · evidence= · " + longProposal.CompactText[..70] + "…", "candidate line truncates at 70");
        }
    }

    private static void ProposalEditing(Action<bool, string> check)
    {
        const string original = "{\"at\":0,\"name\":\"Old\",\"kind\":\"text\",\"required\":true,\"slot_id\":\"SLT-01\",\"examples\":[\"x\"]}";
        var status = InductionProposal.TryParse(original, out var p, out var error);
        check(status == InductionProposalParse.Ok && p is not null && error.Length == 0, "proposal parses as object");
        if (p is null) return;
        Eq(check, p.CompactText, original, "proposal roundtrip keeps order and compact text");
        check(p.Flag("required") && p.Text("kind") == "text", "proposal reads fields");
        p.SetName("New");
        p.SetKind("list");
        p.SetRequired(false);
        Eq(check, p.CompactText,
            "{\"at\":0,\"name\":\"New\",\"kind\":\"list\",\"required\":false,\"slot_id\":\"SLT-01\",\"examples\":[\"x\"]}",
            "in-place edits keep key order");
        check(p.TrySetExamples("[\"a\", \"b\"]", out var exError) && exError.Length == 0, "examples array accepted");
        Eq(check, p.CompactText,
            "{\"at\":0,\"name\":\"New\",\"kind\":\"list\",\"required\":false,\"slot_id\":\"SLT-01\",\"examples\":[\"a\",\"b\"]}",
            "examples replace in place and normalize");
        Eq(check, p.ExamplesText, "[\"a\",\"b\"]", "examples text after set");
        p.SetLabel("Heading");
        p.SetLevel(3);
        Eq(check, p.CompactText,
            "{\"at\":0,\"name\":\"New\",\"kind\":\"list\",\"required\":false,\"slot_id\":\"SLT-01\",\"examples\":[\"a\",\"b\"],\"label\":\"Heading\",\"level\":3}",
            "new keys append at end");
        Eq(check, p.Text("label"), "Heading", "label text after set");
        Eq(check, p.Text("level"), "3", "level number text after set");
        var before = p.CompactText;
        check(!p.TrySetExamples("{bad", out var badJson) && badJson.StartsWith("examples 不是合法 JSON：", StringComparison.Ordinal), "invalid examples json rejected with old copy");
        check(!p.TrySetExamples("{\"a\":1}", out var notArray) && notArray == "examples 必须是 JSON 字符串数组", "examples object rejected with old copy");
        check(!p.TrySetExamples("null", out var nullEx) && nullEx == "examples 必须是 JSON 字符串数组", "examples null rejected");
        check(!p.TrySetExamples("5", out var numEx) && numEx == "examples 必须是 JSON 字符串数组", "examples number rejected");
        Eq(check, p.CompactText, before, "failed examples edits leave proposal unchanged");

        check(InductionProposal.TryParse("[1,2]", out var notObj, out var notObjError) == InductionProposalParse.NotObject && notObj is null && notObjError.Length == 0, "non-object proposal reports NotObject");
        check(InductionProposal.TryParse("null", out _, out _) == InductionProposalParse.NotObject, "json null proposal is NotObject");
        check(InductionProposal.TryParse("5", out _, out _) == InductionProposalParse.NotObject, "json number proposal is NotObject");
        check(InductionProposal.TryParse("", out var emptyP, out var emptyError) == InductionProposalParse.InvalidJson && emptyP is null && emptyError.Length > 0, "empty proposal is InvalidJson with message");
        check(InductionProposal.TryParse("{bad", out _, out var brokenError) == InductionProposalParse.InvalidJson && brokenError.Length > 0, "broken proposal is InvalidJson with message");
        check(InductionProposal.TryParse("{}", out var emptyObject, out _) == InductionProposalParse.Ok && emptyObject is not null && emptyObject.CompactText == "{}", "empty object proposal parses");
        if (emptyObject is not null)
        {
            Eq(check, emptyObject.Text("name"), "", "missing proposal text empty");
            check(emptyObject.ExamplesText == "" && !emptyObject.Flag("required"), "empty proposal defaults");
            emptyObject.SetName("N");
            emptyObject.SetRequired(true);
            Eq(check, emptyObject.CompactText, "{\"name\":\"N\",\"required\":true}", "empty proposal new keys appended in order");
        }
        CheckFlag(check, "{\"required\":true}", true, "json true");
        CheckFlag(check, "{\"required\":\"true\"}", true, "string true");
        CheckFlag(check, "{\"required\":\"TRUE\"}", true, "string TRUE");
        CheckFlag(check, "{\"required\":\"false\"}", false, "string false");
        CheckFlag(check, "{\"required\":1}", false, "number 1");
        CheckFlag(check, "{\"required\":null}", false, "json null");
        CheckFlag(check, "{}", false, "missing");
        CheckFlag(check, "{\"required\":{\"a\":1}}", false, "object");
        CheckFlag(check, "{\"required\":[true]}", false, "array");
    }

    private static void CheckFlag(Action<bool, string> check, string json, bool expected, string label)
    {
        var status = InductionProposal.TryParse(json, out var p, out _);
        check(status == InductionProposalParse.Ok && p is not null && p.Flag("required") == expected, "proposal Flag " + label);
    }

    private const string CheckJson = """
        {
          "report": {
            "verdict": "verified", "ok": true, "state": "verified", "induction_digest": "d2",
            "shape_check": {"same_shape": true, "same_text": false, "skeleton_markdown": "# T\n",
              "instance_checks": [{"sid": "S1", "same_shape": true}, "skip", {"sid": "S2", "same_shape": false}]},
            "issues": [{"code": "NF-IND-007", "path": "$.candidates[0]", "message": "m", "fix": "f"}, "skip", {"code": "x"}]
          },
          "draft": {"id": "rind_x", "state": "verified", "induction_digest": "d2", "candidates": []}
        }
        """;

    private static void CheckReport(Action<bool, string> check)
    {
        var view = InductionParser.Check(Resp(CheckJson));
        check(view is not null && view.Draft is not null && view.Report is not null, "check result parses draft+report");
        if (view is null || view.Draft is null || view.Report is null) return;
        Eq(check, view.Draft.Id, "rind_x", "check draft id");
        Eq(check, view.Draft.State, "verified", "check draft state");
        var report = view.Report;
        Eq(check, report.Verdict, "verified", "report verdict");
        Eq(check, report.Ok, "true", "report ok text");
        Eq(check, report.State, "verified", "report state");
        Eq(check, report.InductionDigest, "d2", "report induction digest");
        check(report.ShapeCheck is not null, "shape_check parses");
        if (report.ShapeCheck is not null)
        {
            var sc = report.ShapeCheck;
            Eq(check, sc.SameShape, "true", "shape same_shape");
            Eq(check, sc.SameText, "false", "shape same_text");
            Eq(check, sc.SkeletonMarkdown, "# T\n", "skeleton markdown");
            check(sc.InstanceChecks.Count == 2, "instance checks skip non-object");
            Eq(check, sc.InstanceChecks[0].Sid, "S1", "instance check sid");
            Eq(check, sc.InstanceChecks[0].SameShape, "true", "instance same_shape true text");
            Eq(check, sc.InstanceChecks[1].SameShape, "false", "instance same_shape false text");
        }
        check(report.Issues.Count == 2, "issues skip non-object");
        Eq(check, InductionText.IssueLine(report.Issues[0]), "NF-IND-007 · $.candidates[0] · m · fix: f", "issue line");
        Eq(check, InductionText.IssueLine(report.Issues[1]), "x ·  ·  · fix: ", "sparse issue line");
        Eq(check, InductionText.CheckStatus(report),
            "verdict=verified · ok=true · state=verified · induction_digest=d2 · 空输入同形 same_shape=true · same_text=false（同形≠同文）", "check status copy");
        Eq(check, InductionText.ShapePreview(report),
            "空/占位输入生成骨架（不是最终成品）：\n# T\n\n样例实例回放同形：S1:true S2:false", "shape preview copy");

        var sparseView = InductionParser.Check(Resp("{\"report\":{}}"));
        check(sparseView is not null && sparseView.Report is not null && sparseView.Draft is null, "report-only check view parses; missing draft null");
        if (sparseView is not null && sparseView.Report is not null)
        {
            var sparse = sparseView.Report;
            check(sparse.ShapeCheck is null && sparse.Issues.Count == 0, "sparse report defaults");
            Eq(check, InductionText.CheckStatus(sparse),
                "verdict= · ok= · state= · induction_digest= · 空输入同形 same_shape= · same_text=（同形≠同文）", "sparse check status copy");
            Eq(check, InductionText.ShapePreview(sparse), "空/占位输入生成骨架（不是最终成品）：\n\n样例实例回放同形：", "sparse shape preview copy");
        }
        var badShape = InductionParser.Check(Resp("{\"report\":{\"shape_check\":\"nope\",\"issues\":{\"a\":1}}}"));
        check(badShape is not null && badShape.Report is not null && badShape.Report.ShapeCheck is null && badShape.Report.Issues.Count == 0, "non-object shape_check/issues ignored");
        var noReport = InductionParser.Check(Resp("{\"draft\":{\"id\":\"rind_y\",\"candidates\":[1]}}"));
        check(noReport is not null && noReport.Report is null && noReport.Draft is not null && noReport.Draft.Id == "rind_y" && noReport.Draft.Candidates.Count == 0, "check without report keeps draft");
    }

    private const string ApplyJson = """
        {
          "already_applied": false,
          "induction_digest": "d3",
          "recipe": {"id": "rcp_1", "path": "recipes/rcp_1.json"},
          "spec": {"id": "spec_1", "path": "specs/spec_1.json"},
          "template": {"id": "tpl_1", "path": "templates/tpl_1.json"},
          "graph": {"id": "graph_1"},
          "draft": {"id": "rind_x", "state": "applied", "induction_digest": "d3", "candidates": []}
        }
        """;

    private static void ApplyResult(Action<bool, string> check)
    {
        var a = InductionParser.Apply(Resp(ApplyJson));
        check(a is not null, "apply parses");
        if (a is null) return;
        Eq(check, a.Recipe?.Id ?? "?", "rcp_1", "apply recipe id");
        Eq(check, a.Recipe?.Path ?? "?", "recipes/rcp_1.json", "apply recipe path");
        Eq(check, a.Spec?.Id ?? "?", "spec_1", "apply spec id");
        Eq(check, a.Template?.Id ?? "?", "tpl_1", "apply template id");
        Eq(check, a.Template?.Path ?? "?", "templates/tpl_1.json", "apply template path");
        Eq(check, a.Graph?.Id ?? "?", "graph_1", "apply graph id");
        Eq(check, a.Graph?.Path ?? "?", "", "apply graph path defaults empty");
        Eq(check, a.InductionDigest, "d3", "apply induction digest");
        Eq(check, a.AlreadyApplied, "false", "apply already_applied text");
        check(a.Draft is not null && a.Draft.State == "applied" && a.Draft.Candidates.Count == 0, "apply draft parsed");
        Eq(check, InductionText.ApplyStatus(a),
            "已入库新做法：recipe=rcp_1 · template=tpl_1 · spec=spec_1 · induction_digest=d3 · already_applied=false", "apply status copy");
        Eq(check, InductionText.AppliedText(a),
            "新对象：recipes/rcp_1.json · specs/spec_1.json · templates/tpl_1.json · \n下一单：recipe start rcp_1 --spec specs/spec_1.json · 做法卡：recipe card rcp_1", "applied text copy");

        var sparse = InductionParser.Apply(Resp("{\"recipe\":\"x\",\"spec\":[],\"template\":null,\"graph\":5,\"already_applied\":true}"));
        check(sparse is not null, "sparse apply parses");
        if (sparse is not null)
        {
            check(sparse.Recipe is null && sparse.Spec is null && sparse.Template is null && sparse.Graph is null && sparse.Draft is null, "non-object refs -> null");
            Eq(check, sparse.AlreadyApplied, "true", "already_applied true text");
            Eq(check, InductionText.ApplyStatus(sparse), "已入库新做法：recipe= · template= · spec= · induction_digest= · already_applied=true", "sparse apply status copy");
            Eq(check, InductionText.AppliedText(sparse), "新对象： ·  ·  · \n下一单：recipe start  --spec  · 做法卡：recipe card ", "sparse applied text copy");
        }
        var noDraft = InductionParser.Apply(Resp("{\"draft\":[1],\"recipe\":{}}"));
        check(noDraft is not null && noDraft.Draft is null && noDraft.Recipe is not null && noDraft.Recipe.Id == "" && noDraft.Recipe.Path == "", "non-object draft null; empty object ref defaults");
    }

    private static void EdgeCases(Action<bool, string> check)
    {
        var empty = InductionParser.Draft(Resp("{}"));
        check(empty is not null && empty.Id == "" && empty.State == "" && empty.InductionDigest == "" && empty.Candidates.Count == 0, "empty draft defaults");
        if (empty is not null)
        {
            Eq(check, InductionText.StartStatus(empty, 0), "已打开反推草案（state=）· 候选 0 条；请逐条接受/修改/丢弃后 check", "empty start status copy");
            Eq(check, InductionText.DigestLine(empty), "induction_id= · state= · induction_digest=", "empty digest line copy");
        }
        var malformed = InductionParser.Draft(Resp("{\"candidates\":{\"a\":1},\"id\":null}"));
        check(malformed is not null && malformed.Candidates.Count == 0 && malformed.Id == "", "non-array candidates ignored; null id empty");
        foreach (var json in new[] { "[]", "\"x\"", "null", "5", "true" })
        {
            check(InductionParser.Draft(Resp(json)) is null, "non-object draft result -> null: " + json);
            check(InductionParser.Check(Resp(json)) is null, "non-object check result -> null: " + json);
            check(InductionParser.Apply(Resp(json)) is null, "non-object apply result -> null: " + json);
        }
        var noResult = CoreResponse.Parse("{\"ok\":false,\"exit\":1}");
        check(InductionParser.Draft(noResult) is null && InductionParser.Check(noResult) is null && InductionParser.Apply(noResult) is null, "missing result -> null");
        Eq(check, InductionJson.NodeText(null), "", "NodeText null empty");
        Eq(check, InductionJson.NodeText(JsonSerializer.SerializeToElement(5)), "5", "NodeText number");
        Eq(check, InductionJson.NodeText(JsonSerializer.SerializeToElement(true)), "true", "NodeText bool");
        Eq(check, InductionJson.NodeText(JsonSerializer.SerializeToElement("s")), "s", "NodeText string");
        check(InductionJson.Truth(JsonSerializer.SerializeToElement(true)), "Truth json true");
        check(InductionJson.Truth(JsonSerializer.SerializeToElement("TRUE")), "Truth string TRUE");
        check(!InductionJson.Truth(JsonSerializer.SerializeToElement("false")), "Truth string false");
        check(!InductionJson.Truth(JsonSerializer.SerializeToElement(1)), "Truth number false");
        check(!InductionJson.Truth(null), "Truth null false");
        check(InductionJson.IsNull(null), "IsNull null true");
        var weird = InductionParser.Draft(Resp("{\"candidates\":[{\"cid\":\"cx\",\"evidence\":[{\"sid\":\"S1\"},{\"sid\":null}],\"original_proposal\":\"str\"},{\"cid\":\"cy\",\"original_proposal\":\"\"}]}"));
        check(weird is not null && weird.Candidates.Count == 2, "weird candidates parse");
        if (weird is not null && weird.Candidates.Count == 2)
        {
            var cx = weird.Candidates[0];
            check(!cx.ProposalIsObject && cx.Proposal.CompactText == "{}", "missing proposal -> empty object");
            check(cx.HasOriginalProposal && !cx.OriginalProposalIsObject && cx.OriginalProposalText == "", "non-object original still marks edited");
            check(cx.Evidence.Count == 2 && cx.Evidence[1].Sid == "", "evidence null sid becomes empty");
            Eq(check, InductionText.CandidateLine(cx), " · cx ·  · support= · coverage= · evidence=,S1 (edited) · ", "candidate line sorts empty sid first");
            Eq(check, InductionText.EvidenceLine(cx), "证据（来源样例 + 块路径）：S1 @  |  @ ", "evidence line empty fields");
            check(weird.Candidates[1].HasOriginalProposal, "empty string original_proposal is present (edited)");
        }
    }

    private static void ViewModelShape(Action<bool, string> check)
    {
        var vm = new InductionPageViewModel(new InductionService(null!, "root-x"));
        Eq(check, vm.Root, "root-x", "view model Root forwards service");
        check(typeof(InductionCall<InductionDraftView>).IsGenericType, "typed call wrapper exists");
        foreach (var name in new[] { "Start", "Accept", "Reject", "Edit", "Check", "Apply", "Show" })
            check(typeof(InductionPageViewModel).GetMethod(name) is not null, "view model method " + name);
    }
}
