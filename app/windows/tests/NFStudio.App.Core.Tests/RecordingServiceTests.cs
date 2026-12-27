using System.Text;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>test-depth：RecordingService 真实 Core 行为补测（真 nf_app_core + 临时 home；成功/失败/边界）。</summary>
internal static class RecordingServiceTests
{
    private static bool Fail(CoreResponse r) => !r.Ok && r.Error is not null;
    private static string Id(CoreResponse r) => r.Result?["id"]?.GetValue<string>() ?? "";
    private static string State(CoreResponse r) => r.Result?["state"]?.GetValue<string>() ?? "";

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "depth.recording native core load: " + loadErr);
            return;
        }
        var home = CoreTestSupport.NewHome("rec-depth");
        var defaultHome = CoreTestSupport.NewHome("rec-depth-default");
        var savedHome = Environment.GetEnvironmentVariable("NFSTUDIO_HOME");
        try
        {
            var svc = new RecordingService(client, home);
            check(svc.Root == home, "depth.recording explicit home exposed via Root");
            try
            {
                Environment.SetEnvironmentVariable("NFSTUDIO_HOME", defaultHome);
                var defaultSvc = new RecordingService(client);
                check(defaultSvc.Root == Path.GetFullPath(defaultHome), "depth.recording default home resolves NFSTUDIO_HOME");
            }
            finally
            {
                Environment.SetEnvironmentVariable("NFSTUDIO_HOME", savedHome);
            }

            // 没有 active：本地 Fail 路径（不写盘、带 fix）。
            var none = svc.Active();
            check(Fail(none) && none.Error!.Code == "NF-REC-014" && !string.IsNullOrWhiteSpace(none.Error.Message) && !string.IsNullOrWhiteSpace(none.Error.Fix), "depth.recording Active without recording fails closed with fix");
            check(Fail(svc.Show("rec_missing")) && svc.Show("rec_missing").Error!.Code == "NF-REC-014", "depth.recording Show missing recording fails");

            // 成功：全可选缺省 start → active → 4 步 → stop → decide → recompile → check → replay(confirm) → save。
            var started = svc.Start(null, null, null, null, null);
            var rid = Id(started);
            check(started.Ok && State(started) == "recording" && rid.StartsWith("rec_", StringComparison.Ordinal) && started.Result?["schema"]?.GetValue<string>() == "nf-recipe-recording/1", "depth.recording Start creates recording state with schema [" + started.Error?.Code + "]");
            check(File.Exists(Path.Combine(home, "recordings", "active.json")), "depth.recording Start writes active.json");
            var active = svc.Active();
            check(active.Ok && Id(active) == rid, "depth.recording Active reads active.json and shows recording");

            // 边界：已有进行中的录制再 start；空白/空集合可选字段走省略分支。
            var again = svc.Start("重复", null, null, null, null);
            check(Fail(again) && again.Error!.Code == "NF-REC-003", "depth.recording second Start while active rejected NF-REC-003 [" + again.Error?.Code + "]");
            var blankStart = svc.Start("   ", "   ", "   ", new Dictionary<string, string>(), new Dictionary<string, string>());
            check(Fail(blankStart) && blankStart.Error!.Code == "NF-REC-003", "depth.recording blank optionals still reach core rejection [" + blankStart.Error?.Code + "]");

            var s1 = svc.Step(rid, "slot.set", new JsonObject { ["slot"] = "body", ["value"] = "正文A" }, "  自定义标签  ");
            check(s1.Ok && s1.Result?["steps"] is JsonArray { Count: 1 } && s1.Result!["steps"]![0]?["label"]?.GetValue<string>() == "自定义标签", "depth.recording Step trims label and appends seq 1 [" + s1.Error?.Code + "]");
            var s2 = svc.Step(rid, "param.set", new JsonObject { ["param"] = "tone", ["value"] = "formal" }, "   ");
            check(s2.Ok && s2.Result?["steps"] is JsonArray { Count: 2 }, "depth.recording Step blank label omitted [" + s2.Error?.Code + "]");
            var s3 = svc.Step(rid, "assemble", new JsonObject());
            var s4 = svc.Step(rid, "export", new JsonObject { ["format"] = "md" });
            check(s3.Ok && s4.Ok && s4.Result?["steps"] is JsonArray { Count: 4 }, "depth.recording Steps reach 4 semantic actions");
            var badStep = svc.Step(rid, "eval", new JsonObject { ["code"] = "1" });
            check(Fail(badStep) && badStep.Error!.Code == "NF-REC-002", "depth.recording disallowed action rejected NF-REC-002 [" + badStep.Error?.Code + "]");

            var stopped = svc.Stop(rid);
            check(stopped.Ok && State(stopped) == "stopped", "depth.recording Stop freezes draft [" + stopped.Error?.Code + "]");
            var afterStopStep = svc.Step(rid, "assemble", new JsonObject());
            check(Fail(afterStopStep) && afterStopStep.Error!.Code == "NF-REC-003", "depth.recording Step after Stop rejected [" + afterStopStep.Error?.Code + "]");
            check(Fail(svc.Active()) && svc.Active().Error!.Code == "NF-REC-014", "depth.recording Active absent after Stop");
            var shownStopped = svc.Show(rid);
            check(shownStopped.Ok && State(shownStopped) == "stopped", "depth.recording Show returns stored draft [" + shownStopped.Error?.Code + "]");

            // 审阅：edit(label/value/format) / remove / restore + 非法 seq。
            var editLabel = svc.Decide(rid, 1, "edit", "  改标签  ");
            check(editLabel.Ok && editLabel.Result?["steps"]![0]?["label"]?.GetValue<string>() == "改标签" && editLabel.Result?["steps"]![0]?["status"]?.GetValue<string>() == "edited", "depth.recording Decide edit trims label and marks edited [" + editLabel.Error?.Code + "]");
            var removed = svc.Decide(rid, 2, "remove");
            check(removed.Ok && removed.Result?["steps"]![1]?["status"]?.GetValue<string>() == "removed", "depth.recording Decide remove marks removed [" + removed.Error?.Code + "]");
            var restored = svc.Decide(rid, 2, "restore");
            check(restored.Ok && restored.Result?["steps"]![1]?["status"]?.GetValue<string>() == "kept", "depth.recording Decide restore marks kept [" + restored.Error?.Code + "]");
            var editValue = svc.Decide(rid, 1, "edit", null, JsonValue.Create("新正文"));
            check(editValue.Ok && editValue.Result?["steps"]![0]?["input"]?["value"]?.GetValue<string>() == "新正文", "depth.recording Decide edit value branch [" + editValue.Error?.Code + "]");
            var editFormat = svc.Decide(rid, 4, "edit", null, null, "json");
            check(editFormat.Ok && editFormat.Result?["steps"]![3]?["input"]?["format"]?.GetValue<string>() == "json", "depth.recording Decide edit format branch [" + editFormat.Error?.Code + "]");
            var badSeq = svc.Decide(rid, 99, "remove");
            check(Fail(badSeq) && badSeq.Error!.Code == "NF-REC-004", "depth.recording Decide out-of-range seq rejected [" + badSeq.Error?.Code + "]");

            var recompiled = svc.Recompile(rid);
            check(recompiled.Ok && State(recompiled) == "compiled", "depth.recording Recompile recomputes state [" + recompiled.Error?.Code + "]");
            var checked1 = svc.Check(rid);
            check(checked1.Ok && checked1.Result?["verdict"]?.GetValue<string>() == "verified", "depth.recording Check verified after recompile [" + checked1.Error?.Code + "]");
            check(Fail(svc.Check("rec_missing")), "depth.recording Check missing recording fails closed");

            // 回放：未确认不得写回草稿（exit 3 + NF-E-003）；确认后才落盘。
            var replayNo = svc.Replay(rid);
            check(!replayNo.Ok && replayNo.Exit == 3 && replayNo.Error?.Code == "NF-E-003" && replayNo.Result is not null, "depth.recording Replay without confirm refuses write-back (exit 3) [" + replayNo.Error?.Code + "]");
            check(State(svc.Show(rid)) == "compiled", "depth.recording Replay without confirm leaves draft state unchanged");
            var replayYes = svc.Replay(rid, true);
            check(replayYes.Ok, "depth.recording Replay confirm=true succeeds [" + replayYes.Error?.Code + "]");
            var shownAfterReplay = svc.Show(rid);
            check(shownAfterReplay.Ok && State(shownAfterReplay) == "replay_ok" && shownAfterReplay.Result?["replay"] is JsonObject, "depth.recording confirmed Replay writes updated draft state replay_ok");
            var checked2 = svc.Check(rid);
            check(checked2.Ok && checked2.Result?["verdict"]?.GetValue<string>() == "verified", "depth.recording Check verified after confirmed replay");

            // 保存门：confirm=false / expect_digest 不符 / 成功 / 幂等。
            var saveNo = svc.Save(rid, false);
            check(Fail(saveNo) && saveNo.Error!.Code == "NF-REC-009", "depth.recording Save without confirm rejected [" + saveNo.Error?.Code + "]");
            var saveWrong = svc.Save(rid, true, new string('0', 64));
            check(Fail(saveWrong) && saveWrong.Error!.Code == "NF-REC-009", "depth.recording Save expect_digest mismatch rejected [" + saveWrong.Error?.Code + "]");
            var saved = svc.Save(rid, true, "  ");
            var recipeId = saved.Result?["recipe"]?["id"]?.GetValue<string>() ?? "";
            check(saved.Ok && saved.Result?["applied"]?.GetValue<bool>() == true && saved.Result?["already_saved"]?.GetValue<bool>() == false && recipeId.Length > 0, "depth.recording Save confirm writes recipe/spec/graph [" + saved.Error?.Code + " " + saved.Error?.Message + "]");
            check(recipeId.Length > 0 && File.Exists(Path.Combine(home, "recipes", recipeId + ".json")) && File.Exists(Path.Combine(home, "specs", (saved.Result?["spec"]?["id"]?.GetValue<string>() ?? "") + ".json")), "depth.recording Save materializes recipes/specs files");
            var savedAgain = svc.Save(rid, true);
            check(savedAgain.Ok && savedAgain.Result?["already_saved"]?.GetValue<bool>() == true, "depth.recording Save second time is idempotent [" + savedAgain.Error?.Code + "]");
            var shownSaved = svc.Show(rid);
            check(shownSaved.Ok && shownSaved.Result?["recipe"] is JsonObject, "depth.recording saved draft references recipe");
            var decideSaved = svc.Decide(rid, 1, "remove");
            check(Fail(decideSaved) && decideSaved.Error!.Code == "NF-REC-003", "depth.recording saved recording is immutable [" + decideSaved.Error?.Code + "]");

            // cancel 用例：带 slots/parameters 成功路径 + Cancel → rejected 不可 replay。
            var started2 = svc.Start("取消用例", null, null, new Dictionary<string, string> { ["audience"] = "读者" }, new Dictionary<string, string> { ["tone"] = "neutral" });
            var rid2 = Id(started2);
            check(started2.Ok && rid2.Length > 0 && rid2 != rid, "depth.recording second Start with slots/parameters gets new id [" + started2.Error?.Code + "]");
            var s2a = svc.Step(rid2, "slot.set", new JsonObject { ["slot"] = "body", ["value"] = "要取消" });
            check(s2a.Ok, "depth.recording second recording Step works [" + s2a.Error?.Code + "]");
            var cancelled = svc.Cancel(rid2);
            check(cancelled.Ok && State(cancelled) == "rejected", "depth.recording Cancel marks rejected [" + cancelled.Error?.Code + "]");
            var replayRejected = svc.Replay(rid2);
            check(Fail(replayRejected) && replayRejected.Error!.Code == "NF-REC-003", "depth.recording Cancel makes Replay refuse [" + replayRejected.Error?.Code + "]");
            check(Fail(svc.Active()) && svc.Active().Error!.Code == "NF-REC-014", "depth.recording Cancel clears active");

            // start 的可选文件路径分支：缺失 order/recipe、坏 recipe、schema 不全的 order/recipe 被核心拒。
            var missingOrder = svc.Start("缺单", "no_such_order", null, null, null);
            check(Fail(missingOrder) && missingOrder.Error!.Code == "NF-REC-014", "depth.recording Start missing order fails locally NF-REC-014 [" + missingOrder.Error?.Code + "]");
            var missingRecipe = svc.Start("缺配方", null, Path.Combine(home, "recipes", "missing.json"), null, null);
            check(Fail(missingRecipe) && missingRecipe.Error!.Code == "NF-REC-001", "depth.recording Start missing recipe fails locally NF-REC-001 [" + missingRecipe.Error?.Code + "]");
            Directory.CreateDirectory(Path.Combine(home, "orders"));
            File.WriteAllText(Path.Combine(home, "orders", "bad_order.json"), "{\"id\":\"bad_order\",\"title\":\"x\"}", new UTF8Encoding(false));
            var badOrder = svc.Start(null, "  bad_order  ", null, null, null);
            check(Fail(badOrder), "depth.recording Start schema-incomplete order rejected by core [" + badOrder.Error?.Code + "]");
            var recipeFile = Path.Combine(home, "recipe-incomplete.json");
            File.WriteAllText(recipeFile, "{\"id\":\"rcp_bad\"}", new UTF8Encoding(false));
            var badRecipe = svc.Start(null, null, "  \"" + recipeFile + "\"  ", null, null);
            check(Fail(badRecipe), "depth.recording Start schema-incomplete recipe rejected by core [" + badRecipe.Error?.Code + "]");
            var brokenFile = Path.Combine(home, "recipe-broken.json");
            File.WriteAllText(brokenFile, "{bad", new UTF8Encoding(false));
            var brokenRecipe = svc.Start(null, null, brokenFile, null, null);
            check(Fail(brokenRecipe) && brokenRecipe.Error!.Code == "NF-REC-001", "depth.recording Start unreadable recipe fails locally [" + brokenRecipe.Error?.Code + "]");
        }
        catch (Exception ex)
        {
            check(false, "depth.recording crashed: " + ex.Message);
        }
        finally
        {
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", savedHome);
            CoreTestSupport.TryDelete(home);
            CoreTestSupport.TryDelete(defaultHome);
        }
    }
}