using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Recording;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：RecordingPage typed view / parser / 文本语义 / 请求构造单测（不依赖 core/UI）。</summary>
internal static class RecordingViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            TextSemantics(check);
            DraftParsing(check);
            ReplayParsing(check);
            CheckParsing(check);
            SaveParsing(check);
            Copy(check);
            RequestInputs(check);
        }
        catch (Exception ex)
        {
            check(false, "RecordingViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void TextSemantics(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse("{\"s\":\"x\",\"n\":12,\"t\":true,\"f\":false,\"z\":null,\"o\":{\"a\":1},\"a\":[1,2],\"u\":\"TRUE\"}");
        var r = doc.RootElement;
        check(RecordingText.Read(r, "s") == "x", "recording read string");
        check(RecordingText.Read(r, "n") == "12", "recording read number");
        check(RecordingText.Read(r, "t") == "true" && RecordingText.Read(r, "f") == "false", "recording read bool");
        check(RecordingText.Read(r, "z") == "" && RecordingText.Read(r, "missing") == "", "recording read null/missing");
        check(RecordingText.Read(r, "o") == "{\"a\":1}", "recording read object compact");
        check(RecordingText.Read(r, "a") == "[1,2]", "recording read array compact");
        check(RecordingText.RawValue(r, "a") == "[1,2]" && RecordingText.RawValue(r, "s") == "\"x\"", "recording raw present");
        check(RecordingText.RawValue(r, "z") == "" && RecordingText.RawValue(r, "missing") == "", "recording raw null/missing empty");
        check(RecordingText.Truth(r, "t") && !RecordingText.Truth(r, "f"), "recording truth bool");
        check(RecordingText.Truth(r, "u") && !RecordingText.Truth(r, "s"), "recording truth string true only");
        check(RecordingText.ArrayCount(r, "a") == 2 && RecordingText.ArrayCount(r, "missing") == 0, "recording array count");
        using var junk = JsonDocument.Parse("{\"items\":[{\"id\":\"a\"},1,null,\"x\",[1],{}]}");
        var j = junk.RootElement;
        check(RecordingText.ObjectItems(j, "items").Count == 2, "recording object items skip junk");
        check(RecordingText.ArrayCount(j, "items") == 6, "recording array count includes junk");
        check(RecordingText.Root(Resp("[]")) is null && RecordingText.Root(Resp("null")) is null, "recording root object only");
        check(RecordingText.Root(new CoreResponse(false, 1, null, null)) is null, "recording root null result");
    }

    private static void DraftParsing(Action<bool, string> check)
    {
        var d = RecordingViewParser.Draft(Resp("""
{
  "id":"rec_1","state":"stopped","recording_digest":"dg","recipe":null,
  "steps":[
    {"seq":1,"action":"slot.set","label":"填写正文","status":"kept","exposure":"public",
     "preview":"正文","target":"nf://x","before_digest":"b1","after_digest":"a1",
     "input":{"slot":"body","value":"这是正文。"},"original":null},
    {"seq":2,"action":"param.set","label":"设置语气","status":"edited","exposure":"redacted",
     "preview":"[redacted]","target":"t2","before_digest":"b2","after_digest":"a2",
     "input":{"param":"tone"},"original":{"diff":[{"path":"$.label","from":"a","to":"b"}]}},
    "junk",
    {"seq":3,"action":"assemble","label":"装配","status":"kept","exposure":"",
     "preview":"p","target":"t3","before_digest":"b3","after_digest":"a3","input":{},"original":null}
  ],
  "redactions":[{"seq":2,"field":"tone","exposure":"redacted"},"junk"],
  "replay":{"ok":true,"fresh_root":true,"final_digest":"fd","expected_final_digest":"efd","replay_digest":"rd",
    "steps":[{"seq":1,"action":"slot.set","match":true,"status":"match","expected_after":"ea","actual_after":"aa"},"junk"],
    "failure":null}
}
"""));
        check(d is not null, "recording draft parsed");
        if (d is null) return;
        check(d.Id == "rec_1" && d.State == "stopped" && d.RecordingDigest == "dg" && !d.HasRecipe, "recording draft root fields");
        check(d.StepCount == 4, "recording draft step count includes junk");
        check(d.Steps.Count == 3, "recording draft steps skip junk");
        check(d.StepSlots.Count == 4 && d.StepSlots[0] is not null && d.StepSlots[2] is null && d.StepSlots[3] is not null, "recording draft raw step slots keep junk position");
        check(d.Steps[0].Seq == "1" && d.Steps[0].Action == "slot.set" && d.Steps[0].Label == "填写正文", "recording step fields");
        check(d.Steps[0].Status == "kept" && d.Steps[0].Exposure == "public" && d.Steps[0].Preview == "正文", "recording step status/exposure/preview");
        check(d.Steps[0].Target == "nf://x" && d.Steps[0].BeforeDigest == "b1" && d.Steps[0].AfterDigest == "a1", "recording step target/digests");
        check(d.Steps[0].ReviewValue == "这是正文。", "recording review value public");
        check(!d.Steps[0].HasOriginal && d.Steps[0].OriginalDiff == "", "recording step no original");
        check(d.Steps[1].ReviewValue == "", "recording review value redacted is empty");
        check(d.Steps[1].HasOriginal && d.Steps[1].OriginalDiff.Contains("$.label"), "recording step original diff raw");
        check(d.Steps[2].InputValue == "" && d.Steps[2].Exposure == "", "recording step missing input/exposure defaults");
        check(d.HasRedactions && d.Redactions.Count == 1, "recording redactions skip junk");
        check(d.Redactions[0].Seq == "2" && d.Redactions[0].Field == "tone" && d.Redactions[0].Exposure == "redacted", "recording redaction fields");
        check(d.Replay is not null && d.Replay.Ok && d.Replay.OkText == "true", "recording draft replay parsed");
        if (d.Replay is null) return;
        check(d.Replay.FreshRoot == "true" && d.Replay.FinalDigest == "fd" && d.Replay.ExpectedFinalDigest == "efd" && d.Replay.ReplayDigest == "rd", "recording replay digests");
        check(d.Replay.Steps.Count == 1 && d.Replay.Steps[0].Match && d.Replay.Steps[0].Action == "slot.set", "recording replay steps skip junk");
        check(d.Replay.Failure is null, "recording replay no failure");

        var saved = RecordingViewParser.Draft(Resp("{\"id\":\"r2\",\"recipe\":{\"id\":\"rc\"},\"replay\":\"bad\",\"redactions\":[]}"));
        check(saved is not null && saved.HasRecipe && saved.Replay is null && !saved.HasRedactions, "recording draft recipe/replay/redaction presence");
        check(saved is not null && saved.StepCount == 0 && saved.Steps.Count == 0 && saved.State == "", "recording draft missing arrays default");
        check(RecordingViewParser.Draft(Resp("[]")) is null && RecordingViewParser.Draft(Resp("null")) is null, "recording draft non-object result null");
        check(RecordingViewParser.Draft(new CoreResponse(false, 1, null, null)) is null, "recording draft null result null");
    }

    private static void ReplayParsing(Action<bool, string> check)
    {
        var rr = RecordingViewParser.Replay(Resp("""
{"draft":{"id":"rec_2","state":"replay_ok"},"report":{"ok":true,"fresh_root":true,
 "final_digest":"fd","expected_final_digest":"efd","replay_digest":"rd",
 "steps":[{"seq":1,"action":"slot.set","match":true,"status":"match","expected_after":"ea","actual_after":"aa"}],"failure":null}}
"""));
        check(rr.Draft is not null && rr.Draft.Id == "rec_2" && rr.Draft.State == "replay_ok", "recording replay draft");
        check(rr.Report is not null && rr.Report.Ok && rr.Report.FreshRoot == "true", "recording replay report ok");
        if (rr.Report is not null)
            check(rr.Report.FinalDigest == "fd" && rr.Report.ExpectedFinalDigest == "efd" && rr.Report.ReplayDigest == "rd", "recording replay report digests");
        if (rr.Report is not null && rr.Report.Steps.Count == 1)
            check(rr.Report.Steps[0].Match && rr.Report.Steps[0].Status == "match" && rr.Report.Steps[0].ExpectedAfter == "ea" && rr.Report.Steps[0].ActualAfter == "aa", "recording replay report row");

        var fail = RecordingViewParser.Replay(Resp("""
{"draft":null,"report":{"ok":false,"fresh_root":false,"final_digest":null,
 "expected_final_digest":"efd","replay_digest":"rd",
 "steps":[{"seq":2,"action":"param.set","match":false,"status":"mismatch","expected_after":"ea","actual_after":"aa"}],
 "failure":{"seq":2,"code":"NF-REC-011","expected":"e","actual":"a","fix":"fix it","message":"msg"}}}
"""));
        check(fail.Draft is null && fail.Report is not null && !fail.Report.Ok && fail.Report.FinalDigest == "", "recording replay failure report");
        check(fail.Report?.Failure is not null, "recording replay failure present");
        if (fail.Report?.Failure is { } f)
            check(f.Seq == "2" && f.Code == "NF-REC-011" && f.Expected == "e" && f.Actual == "a" && f.Fix == "fix it" && f.Message == "msg", "recording replay failure fields");
        check(fail.Report?.Steps.Count == 1 && !fail.Report.Steps[0].Match && fail.Report.Steps[0].Status == "mismatch", "recording replay mismatch row");

        var noReport = RecordingViewParser.Replay(Resp("{\"draft\":{\"id\":\"r3\"}}"));
        check(noReport.Draft is not null && noReport.Draft.Id == "r3" && noReport.Report is null, "recording replay missing report");
        var empty = RecordingViewParser.Replay(Resp("[]"));
        check(empty.Draft is null && empty.Report is null, "recording replay non-object result default");
    }

    private static void CheckParsing(Action<bool, string> check)
    {
        var ck = RecordingViewParser.Check(Resp("""
{"ok":true,"verdict":"verified","state":"stopped","chain_ok":true,"dependencies_ok":true,
 "digest_ok":true,"base_ok":true,"recording_digest":"dg",
 "issues":[{"code":"NF-REC-007","seq":3,"path":"$.steps[2]","message":"缺槽位","fix":"补一步","expected":"x"},"junk"],
 "dependencies":[{"seq":3,"what":"slot body","needs_seq":1},"junk"]}
"""));
        check(ck.Ok && ck.OkText == "true" && ck.Verdict == "verified" && ck.State == "stopped", "recording check root");
        check(ck.ChainOk == "true" && ck.DependenciesOk == "true" && ck.DigestOk == "true" && ck.BaseOk == "true" && ck.RecordingDigest == "dg", "recording check flags");
        check(ck.Issues.Count == 1, "recording check issues skip junk");
        check(ck.Issues[0].Code == "NF-REC-007" && ck.Issues[0].Seq == "3" && ck.Issues[0].Path == "$.steps[2]" && ck.Issues[0].Message == "缺槽位" && ck.Issues[0].Fix == "补一步", "recording check issue fields");
        check(ck.Dependencies.Count == 1 && ck.Dependencies[0].Seq == "3" && ck.Dependencies[0].What == "slot body" && ck.Dependencies[0].NeedsSeq == "1", "recording check dependency fields");

        var stringTrue = RecordingViewParser.Check(Resp("{\"ok\":\"TRUE\",\"verdict\":\"verified\",\"issues\":[],\"dependencies\":[]}"));
        check(stringTrue.Ok && stringTrue.OkText == "TRUE", "recording check truth accepts string true");
        var empty = RecordingViewParser.Check(Resp("[]"));
        check(!empty.Ok && empty.OkText == "" && empty.Verdict == "" && empty.Issues.Count == 0 && empty.Dependencies.Count == 0, "recording check non-object result default");
    }

    private static void SaveParsing(Action<bool, string> check)
    {
        var sv = RecordingViewParser.Save(Resp("""
{"applied":true,"already_saved":false,"recipe":{"id":"r1","version":"0.1.0","digest":"rd"},
 "spec":{"id":"s1"},"graph":{"id":"g1"},"draft":{"id":"rec_1","state":"replay_ok"}}
"""));
        check(sv.Draft is not null && sv.Draft.Id == "rec_1" && sv.Draft.State == "replay_ok", "recording save draft");
        check(sv.RecipeId == "r1" && sv.RecipeVersion == "0.1.0" && sv.RecipeDigest == "rd" && sv.AlreadySaved == "false" && sv.SpecId == "s1" && sv.GraphId == "g1", "recording save fields");
        var repeat = RecordingViewParser.Save(Resp("{\"already_saved\":true,\"recipe\":{\"id\":\"r1\",\"version\":1,\"digest\":\"rd\"}}"));
        check(repeat.AlreadySaved == "true" && repeat.RecipeVersion == "1" && repeat.SpecId == "" && repeat.GraphId == "" && repeat.Draft is null, "recording save repeat/missing nested");
        var empty = RecordingViewParser.Save(Resp("[]"));
        check(empty.Draft is null && empty.RecipeId == "" && empty.AlreadySaved == "" && empty.SpecId == "" && empty.GraphId == "", "recording save default");
    }

    private static void Copy(Action<bool, string> check)
    {
        var step = new RecordingStepView
        {
            Seq = "1", Action = "slot.set", Label = "填写正文", Status = "kept", Exposure = "redacted",
            Preview = "[redacted]", Target = "t", BeforeDigest = "b", AfterDigest = "a",
            HasOriginal = true, OriginalDiff = "[{\"path\":\"$.label\"}]", InputValue = "secret",
        };
        check(RecordingText.StepLine(step) == "#1 [slot.set] 填写正文 · kept · exposure=redacted 🔒 · 结果: [redacted]", "recording step line redacted mark");
        check(RecordingText.StepDetail(step).Contains("敏感值只记 [redacted] + value_digest") && RecordingText.StepDetail(step).Contains("original/diff="), "recording step detail sensitive/original");
        check(RecordingText.StepDetail(step).Contains("before=b → after=a"), "recording step detail digests");
        var pub = new RecordingStepView { Seq = "2", Action = "assemble", Label = "装配", Status = "kept", Exposure = "public", Preview = "p" };
        check(RecordingText.StepLine(pub) == "#2 [assemble] 装配 · kept · exposure=public · 结果: p", "recording step line public");
        check(RecordingText.StepDetail(pub).IndexOf("敏感值只记", StringComparison.Ordinal) < 0 && !RecordingText.StepDetail(pub).Contains("original/diff="), "recording step detail public no sensitive/original");
        var noExp = new RecordingStepView { Seq = "3", Action = "assemble", Exposure = "" };
        check(RecordingText.StepLine(noExp) == "#3 [assemble]  ·  · exposure= · 结果: ", "recording step line empty exposure");

        var rec = new RecordingDraftView { State = "recording", StepCount = 3 };
        check(RecordingText.Banner(rec) == "● 录制中 · 3 步", "recording banner recording");
        check(RecordingText.StepStatus(rec) == "录制中 · 已有 3 步；可继续记录语义动作，停止后审阅。", "recording step status recording");
        var stopped = new RecordingDraftView { State = "stopped", StepCount = 3 };
        check(RecordingText.Banner(stopped) == "○ stopped · 3 步（已冻结/已停止）", "recording banner stopped");
        check(RecordingText.StepStatus(stopped) == "审阅/重验后请 Replay；最终 digest 一致才可保存。", "recording step status stopped");
        var okDraft = new RecordingDraftView { State = "replay_ok", StepCount = 2 };
        check(RecordingText.StepStatus(okDraft) == "回放通过（replay_ok）：可确认保存为新做法。", "recording step status replay_ok");

        var replay = new RecordingReplayView { OkText = "true", FreshRoot = "true", FinalDigest = "fd", ExpectedFinalDigest = "efd", ReplayDigest = "rd" };
        check(RecordingText.ReplayStatus(replay) == "回放 ok=true · fresh_root=true · final_digest=fd · expected=efd", "recording replay status embedded");
        check(RecordingText.ReplayStatus(replay, true) == "回放 ok=true · fresh_root=true · final_digest=fd · expected=efd · replay_digest=rd", "recording replay status direct");
        var row = new RecordingReplayStepView { Seq = "1", Action = "slot.set", Match = true, Status = "match", ExpectedAfter = "ea", ActualAfter = "aa" };
        check(RecordingText.ReplayStepLine(row) == "#1 [slot.set] match · expected_after=ea · actual_after=aa", "recording replay row match");
        var badRow = new RecordingReplayStepView { Seq = "2", Action = "param.set", Match = false, Status = "mismatch", ExpectedAfter = "ea", ActualAfter = "" };
        check(RecordingText.ReplayStepLine(badRow) == "#2 [param.set] mismatch · expected_after=ea · actual_after=", "recording replay row mismatch");
        var failure = new RecordingFailureView { Seq = "2", Code = "NF-REC-011", Expected = "e", Actual = "a", Fix = "fix", Message = "msg" };
        check(RecordingText.ReplayFailure(failure) == "回放失败 seq=2 · code=NF-REC-011 · expected=e · actual=a\nfix: fix", "recording replay failure embedded");
        check(RecordingText.ReplayFailure(failure, true) == "回放失败 seq=2 · code=NF-REC-011 · expected=e · actual=a\nmessage: msg\nfix: fix", "recording replay failure direct");

        var ck = new RecordingCheckView
        {
            Verdict = "blocked", OkText = "false", State = "stopped", ChainOk = "true", DependenciesOk = "false",
            DigestOk = "true", BaseOk = "true", RecordingDigest = "dg",
            Issues = new[] { new RecordingCheckIssueView { Code = "NF-REC-007", Seq = "3", Path = "$.steps[2]", Message = "缺槽位", Fix = "补一步" } },
            Dependencies = new[] { new RecordingCheckDependencyView { Seq = "3", What = "slot body", NeedsSeq = "1" } },
        };
        check(RecordingText.CheckStatus(ck) == "verdict=blocked · ok=false · state=stopped · chain_ok=true · dependencies_ok=false · digest_ok=true · base_ok=true · recording_digest=dg", "recording check status");
        check(RecordingText.CheckIssues(ck) == "NF-REC-007 · seq=3 · $.steps[2] · 缺槽位 · fix: 补一步\n依赖: 第 3 步需要 slot body（缺失来源 seq=1）", "recording check issues lines");
        check(RecordingText.CheckIssues(new RecordingCheckView { Ok = true }) == "完整性校验通过", "recording check issues pass text");
        check(RecordingText.CheckIssues(new RecordingCheckView { Ok = false }) == "", "recording check issues empty fail");
        var reds = new[] { new RecordingRedactionView { Seq = "2", Field = "tone", Exposure = "redacted" }, new RecordingRedactionView { Seq = "3", Field = "api_key", Exposure = "redacted" } };
        check(RecordingText.RedactionsSuffix(reds) == "\n敏感脱敏登记（原文不入录制/错误/recipe）: seq=2:tone(redacted), seq=3:api_key(redacted)", "recording redactions suffix");
        var save = new RecordingSaveResultView { RecipeId = "r1", RecipeVersion = "0.1.0", RecipeDigest = "rd", AlreadySaved = "false", SpecId = "s1", GraphId = "g1" };
        check(RecordingText.SaveStatus(save) == "已保存新做法：recipe=r1 v0.1.0 · digest=rd · already_saved=false · spec=s1 · graph=g1（新 id/version；derived_from.kind=recipe-recording；旧 order/recipe 未改）", "recording save status");
    }

    private static void RequestInputs(Action<bool, string> check)
    {
        var slot = RecordingPageViewModel.StepInput("slot.set", " body ", " tone ", "这是值", "json");
        check((string?)slot["slot"] == "body" && (string?)slot["value"] == "这是值" && slot.Count == 2, "recording input slot.set");
        var slotEdit = RecordingPageViewModel.StepInput("slot.edit", " body ", "", " 保留空格 ", "md");
        check((string?)slotEdit["slot"] == "body" && (string?)slotEdit["value"] == " 保留空格 ", "recording input slot.edit raw value");
        var paramObj = RecordingPageViewModel.StepInput("param.set", "", " tone ", "{\"a\":1}", "md");
        check((string?)paramObj["param"] == "tone" && paramObj["value"]?["a"]?.GetValue<int>() == 1, "recording input param.set json object");
        var paramNum = RecordingPageViewModel.StepInput("param.set", "", "tone", "12", "md");
        check(paramNum["value"] is JsonValue nv && nv.GetValue<int>() == 12, "recording input param.set json number");
        var paramBool = RecordingPageViewModel.StepInput("param.set", "", "tone", "true", "md");
        check(paramBool["value"] is JsonValue bv && bv.GetValue<bool>(), "recording input param.set json bool");
        var paramBad = RecordingPageViewModel.StepInput("param.set", "", "tone", "not json", "md");
        check((string?)paramBad["value"] == "not json", "recording input param.set invalid json as string");
        var paramEmpty = RecordingPageViewModel.StepInput("param.set", "", "tone", "", "md");
        check(paramEmpty["value"] is JsonValue ev && ev.GetValue<string>() == "", "recording input param.set empty string");
        var paramNull = RecordingPageViewModel.StepInput("param.set", "", "tone", "null", "md");
        check(paramNull["value"] is JsonValue nv2 && nv2.GetValue<string>() == "", "recording input param.set literal null falls back to empty string");
        var export = RecordingPageViewModel.StepInput("export", "", "", "", "json");
        check((string?)export["format"] == "json" && export.Count == 1, "recording input export format");
        var exportEmpty = RecordingPageViewModel.StepInput("export", "", "", "", "");
        check((string?)exportEmpty["format"] == "", "recording input export preserves empty format from UI");
        var assemble = RecordingPageViewModel.StepInput("assemble", "body", "tone", "ignored", "json");
        check(assemble.Count == 0, "recording input assemble empty object");
        check(RecordingPageViewModel.StepInput("other", "body", "tone", "x", "md").Count == 0, "recording input unknown action empty object");

        check(RecordingPageViewModel.EditValue("", true) is null && RecordingPageViewModel.EditValue("", false) is null, "recording edit empty value null");
        var editedText = RecordingPageViewModel.EditValue("12", false);
        check(editedText is JsonValue tv && tv.GetValue<string>() == "12", "recording edit non-param value as string");
        var editedParam = RecordingPageViewModel.EditValue("{\"x\":2}", true);
        check(editedParam is JsonObject eo && eo["x"]?.GetValue<int>() == 2, "recording edit param json object");
        check(RecordingPageViewModel.EditValue("null", true) is null, "recording edit param literal null omits value");
        var editedParamText = RecordingPageViewModel.EditValue("plain", true);
        check(editedParamText is JsonValue pv && pv.GetValue<string>() == "plain", "recording edit param invalid json as string");
        var editedBool = RecordingPageViewModel.EditValue("true", true);
        check(editedBool is JsonValue bv2 && bv2.GetValue<bool>(), "recording edit param bool");
    }
}