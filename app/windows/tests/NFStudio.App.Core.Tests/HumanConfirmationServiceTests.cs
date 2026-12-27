using System.Text;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>test-depth：HumanConfirmationService 真实 Core 行为补测（真 nf_app_core + 临时 home；恒真门/具名人类/批量/篡改）。</summary>
internal static class HumanConfirmationServiceTests
{
    private static readonly string D1 = new('a', 64);
    private static readonly string D2 = new('b', 64);
    private static readonly string D3 = new('c', 64);
    private static bool Fail(CoreResponse r) => !r.Ok && r.Error is not null;
    private static JsonObject Subject(string id, string digest) => new() { ["kind"] = "candidate", ["id"] = id, ["digest"] = digest };
    private static JsonArray Subjects(params JsonObject[] items) => new(items.Select(i => (JsonNode?)i.DeepClone()).ToArray());
    private static JsonArray Digests(params string[] items) => new(items.Select(i => (JsonNode?)JsonValue.Create(i)).ToArray());
    private static string Ids(CoreResponse r) => r.Result?["confirmation_ids"]?[0]?.GetValue<string>() ?? "";

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "depth.humanconfirm native core load: " + loadErr);
            return;
        }
        var home = CoreTestSupport.NewHome("hc-depth");
        try
        {
            var svc = new HumanConfirmationService(client, home);
            check(svc.Root == home, "depth.humanconfirm home exposed via Root");
            var empty = svc.List();
            check(empty.Ok && empty.Result?["count"]?.GetValue<int>() == 0 && empty.Result?["ok"]?.GetValue<bool>() == true, "depth.humanconfirm List empty home works [" + empty.Error?.Code + "]");

            var subjX = Subject("cd_x", D1);
            // Regression: a single caller-held JsonArray reused across Gate/GateApply/Batch calls.
            // The services used to attach it directly into each request JsonObject (second call threw
            // "The node already has a parent."); they must DeepClone and leave the caller's node parentless.
            var gateSubjects = Subjects(subjX);
            // 恒真门：AI 类 subject 未确认 → blocked（accepted=true 不存在绕过入口，服务只发 subject 摘要）。
            var gateBlocked = svc.Gate("export", gateSubjects);
            check(gateBlocked.Ok && gateBlocked.Result?["decision"]?.GetValue<string>() == "blocked" && gateBlocked.Result?["allowed"]?.GetValue<bool>() == false && gateBlocked.Result?["missing"] is JsonArray { Count: 1 }, "depth.humanconfirm Gate blocks unconfirmed AI subject [" + gateBlocked.Error?.Code + "]");
            var gateBlank = svc.Gate("   ", gateSubjects);
            check(Fail(gateBlank) && gateBlank.Error!.Code == "NF-HC-001", "depth.humanconfirm Gate blank action rejected NF-HC-001 [" + gateBlank.Error?.Code + "]");

            // 单条确认失败矩阵：机器身份 / 空 reason / 未 confirm / 缺 digest / 缺 name。
            var machine = svc.Confirm("candidate", "cd_x", D1, "ai", "Bot", "editor", "reviewed", true);
            check(Fail(machine) && machine.Error!.Code == "NF-HC-002", "depth.humanconfirm machine principal rejected NF-HC-002 [" + machine.Error?.Code + "]");
            var noName = svc.Confirm("candidate", "cd_x", D1, "human:alice", "   ", "", "reviewed", true);
            check(Fail(noName), "depth.humanconfirm blank principal name rejected [" + noName.Error?.Code + "]");
            var noReason = svc.Confirm("candidate", "cd_x", D1, "human:alice", "Alice", "editor", "   ", true);
            check(Fail(noReason) && noReason.Error!.Code == "NF-HC-003", "depth.humanconfirm blank reason rejected NF-HC-003 [" + noReason.Error?.Code + "]");
            var noConfirm = svc.Confirm("candidate", "cd_x", D1, "human:alice", "Alice", "editor", "reviewed", false);
            check(Fail(noConfirm) && noConfirm.Error!.Code == "NF-HC-003", "depth.humanconfirm confirm=false rejected NF-HC-003 [" + noConfirm.Error?.Code + "]");
            var noDigest = svc.Confirm("candidate", "cd_x", "   ", "human:alice", "Alice", "editor", "reviewed", true);
            check(Fail(noDigest) && noDigest.Error!.Code.StartsWith("NF-HC-", StringComparison.Ordinal), "depth.humanconfirm missing digest rejected [" + noDigest.Error?.Code + "]");
            check(!Directory.Exists(Path.Combine(home, "human-confirmations")) || !Directory.EnumerateFiles(Path.Combine(home, "human-confirmations"), "*.json").Any(), "depth.humanconfirm rejected confirms write nothing");

            // 合法单条确认：成功、落盘、幂等、同 subject 另一人类另存。
            var confirmed = svc.Confirm("  candidate  ", "  cd_x  ", D1, "  human:alice  ", "  Alice  ", "  editor  ", "reviewed against source", true, "drafts/article.md", "2026-12-27T05:00:00+08:00");
            var cid = Ids(confirmed);
            check(confirmed.Ok && cid.StartsWith("hc_", StringComparison.Ordinal) && confirmed.Result?["count"]?.GetValue<int>() == 1 && confirmed.Result?["already"]?.GetValue<bool>() == false, "depth.humanconfirm Confirm valid single writes confirmation id [" + confirmed.Error?.Code + "]");
            var confPath = Path.Combine(home, confirmed.Result?["confirmation_paths"]?[0]?.GetValue<string>() ?? "missing");
            check(File.Exists(confPath), "depth.humanconfirm confirmation_paths[0] exists under home");
            var confirmedAgain = svc.Confirm("candidate", "cd_x", D1, "human:alice", "Alice", "editor", "reviewed against source", true, "drafts/article.md", "2026-12-27T05:00:00+08:00");
            check(confirmedAgain.Ok && confirmedAgain.Result?["already"]?.GetValue<bool>() == true && Ids(confirmedAgain) == cid, "depth.humanconfirm same confirmation is idempotent [" + confirmedAgain.Error?.Code + "]");
            var secondHuman = svc.Confirm("candidate", "cd_x", D1, "human:bob", "Bob", "   ", "second independent review", true, "   ", "   ");
            check(secondHuman.Ok && Ids(secondHuman) != cid && secondHuman.Result?["already"]?.GetValue<bool>() == false, "depth.humanconfirm second human with blank role/path/at gets new record [" + secondHuman.Error?.Code + "]");

            // Show / Verify / List（含过滤与空白）。
            var shown = svc.Show("  " + cid + "  ");
            check(shown.Ok && shown.Result?["id"]?.GetValue<string>() == cid && shown.Result?["principal"]?["name"]?.GetValue<string>() == "Alice" && shown.Result?["reason"]?.GetValue<string>() == "reviewed against source", "depth.humanconfirm Show trims id and returns traceable human record [" + shown.Error?.Code + "]");
            var missingShow = svc.Show("hc_" + new string('f', 16));
            check(Fail(missingShow) && missingShow.Error!.Code == "NF-HC-005", "depth.humanconfirm Show missing confirmation fails NF-HC-005 [" + missingShow.Error?.Code + "]");
            var badShow = svc.Show("bad");
            check(Fail(badShow), "depth.humanconfirm Show malformed id fails [" + badShow.Error?.Code + "]");
            var verify = svc.Verify("  " + cid + "  ");
            check(verify.Ok && verify.Result?["ok"]?.GetValue<bool>() == true && verify.Result?["issues"] is JsonArray { Count: 0 }, "depth.humanconfirm Verify intact record ok [" + verify.Error?.Code + "]");
            var all = svc.List();
            check(all.Ok && all.Result?["count"]?.GetValue<int>() == 2 && all.Result?["ok"]?.GetValue<bool>() == true, "depth.humanconfirm List sees two confirmations [" + all.Error?.Code + "]");
            var bySubject = svc.List("  cd_x  ", "   ");
            check(bySubject.Ok && bySubject.Result?["count"]?.GetValue<int>() == 2, "depth.humanconfirm List subject filter with blank principal branch [" + bySubject.Error?.Code + "]");
            var byPrincipal = svc.List(null, "  human:bob  ");
            check(byPrincipal.Ok && byPrincipal.Result?["count"]?.GetValue<int>() == 1, "depth.humanconfirm List principal filter [" + byPrincipal.Error?.Code + "]");
            var byNobody = svc.List("cd_none");
            check(byNobody.Ok && byNobody.Result?["count"]?.GetValue<int>() == 0, "depth.humanconfirm List unknown subject returns 0 [" + byNobody.Error?.Code + "]");

            // 恒真门在确认后 allow；GateApply 门禁：无 confirm/空 reason 拒；confirmed 才写回执。
            var gateAllow = svc.Gate("export", gateSubjects);
            check(gateAllow.Ok && gateAllow.Result?["decision"]?.GetValue<string>() == "allow" && gateAllow.Result?["allowed"]?.GetValue<bool>() == true, "depth.humanconfirm Gate allows after human confirmation [" + gateAllow.Error?.Code + "]");
            check(gateSubjects.Parent is null && gateSubjects.Count == 1 && gateSubjects[0]?["id"]?.GetValue<string>() == "cd_x", "depth.humanconfirm Gate reuses the same caller JsonArray without reparenting it");
            var applyNoConfirm = svc.GateApply("export", Subjects(Subject("cd_unconfirmed", D3)), "try export", false);
            check(Fail(applyNoConfirm) && applyNoConfirm.Error!.Code == "NF-HC-003", "depth.humanconfirm GateApply without confirm rejected NF-HC-003 [" + applyNoConfirm.Error?.Code + "]");
            var applyBlankReason = svc.GateApply("export", Subjects(subjX), "   ", true);
            check(Fail(applyBlankReason) && applyBlankReason.Error!.Code == "NF-HC-003", "depth.humanconfirm GateApply blank reason rejected NF-HC-003 [" + applyBlankReason.Error?.Code + "]");
            var applyBlocked = svc.GateApply("deliver", Subjects(Subject("cd_unconfirmed", D3)), "deliver it", true, "human:alice", "2026-12-27T05:10:00+08:00");
            check(Fail(applyBlocked) && applyBlocked.Error!.Code == "NF-HC-030", "depth.humanconfirm GateApply unconfirmed subject blocked NF-HC-030 [" + applyBlocked.Error?.Code + "]");
            check(!Directory.Exists(Path.Combine(home, "human-gate-actions")), "depth.humanconfirm blocked GateApply writes no receipt");
            var exportGateSubjects = Subjects(subjX);
            var applyAllow = svc.GateApply("export", exportGateSubjects, "human confirmed export", true, "   ", "2026-12-27T05:11:00+08:00");
            check(applyAllow.Ok && applyAllow.Result?["action"]?.GetValue<string>() == "export" && applyAllow.Result?["by"]?.GetValue<string>() == "studio" && applyAllow.Result?["already"]?.GetValue<bool>() == false, "depth.humanconfirm GateApply allowed writes receipt and blank by defaults studio [" + applyAllow.Error?.Code + "]");
            var applyAgain = svc.GateApply("export", exportGateSubjects, "human confirmed export", true, "studio", "2026-12-27T05:11:00+08:00");
            check(applyAgain.Ok && applyAgain.Result?["already"]?.GetValue<bool>() == true, "depth.humanconfirm GateApply same receipt is idempotent [" + applyAgain.Error?.Code + "]");
            check(exportGateSubjects.Parent is null && exportGateSubjects[0]?["id"]?.GetValue<string>() == "cd_x", "depth.humanconfirm GateApply reuses the same caller JsonArray without reparenting it");

            // Batch：显式逐项 digest（乱序一一对应）成功；缺 digest / 空 reason 拒；null 输入 fail-closed。
            var batchSubjects = Subjects(Subject("cd_b1", D1), Subject("cd_b2", D2));
            var batchDigests = Digests(D2, D1);
            var batch = svc.Batch(batchSubjects, batchDigests, "human:bob", "Bob", "  approver  ", "all explicitly reviewed", true, "2026-12-27T06:00:00+08:00");
            check(batch.Ok && batch.Result?["count"]?.GetValue<int>() == 2 && batch.Result?["batch_id"]?.GetValue<string>()?.StartsWith("hcb_", StringComparison.Ordinal) == true, "depth.humanconfirm Batch explicit digests creates 2 confirmations + batch [" + batch.Error?.Code + "]");
            var batchReuse = svc.Batch(batchSubjects, batchDigests, "human:bob", "Bob", "  approver  ", "all explicitly reviewed", true, "2026-12-27T06:00:00+08:00");
            check(batchReuse.Ok && batchReuse.Result?["already"]?.GetValue<bool>() == true, "depth.humanconfirm Batch reuses the same caller subjects/digests arrays on a repeat call [" + batchReuse.Error?.Code + "]");
            check(batchSubjects.Parent is null && batchSubjects.Count == 2 && batchDigests.Parent is null && batchDigests.Count == 2, "depth.humanconfirm Batch leaves caller arrays parentless");
            var batchMissing = svc.Batch(Subjects(Subject("cd_b1", D1), Subject("cd_b2", D2)), Digests(D1), "human:bob", "Bob", "approver", "missing one", true, "2026-12-27T06:01:00+08:00");
            check(Fail(batchMissing) && batchMissing.Error!.Code == "NF-HC-020", "depth.humanconfirm Batch missing one digest rejected NF-HC-020 [" + batchMissing.Error?.Code + "]");
            var batchBlankReason = svc.Batch(Subjects(Subject("cd_b3", D3)), Digests(D3), "human:bob", "Bob", "approver", "   ", true);
            check(Fail(batchBlankReason) && batchBlankReason.Error!.Code == "NF-HC-003", "depth.humanconfirm Batch blank reason rejected NF-HC-003 [" + batchBlankReason.Error?.Code + "]");
            var batchNulls = svc.Batch(null!, null!, "human:bob", "Bob", "approver", "x", true);
            check(Fail(batchNulls), "depth.humanconfirm Batch null arrays fail closed [" + batchNulls.Error?.Code + "]");
            var batchNoConfirm = svc.Batch(Subjects(Subject("cd_b3", D3)), Digests(D3), "human:bob", "Bob", "approver", "reviewed", false);
            check(Fail(batchNoConfirm) && batchNoConfirm.Error!.Code == "NF-HC-003", "depth.humanconfirm Batch confirm=false rejected [" + batchNoConfirm.Error?.Code + "]");

            // 篡改 fail-closed：改已落盘确认的 reason（保留旧 digest）→ verify ok=false / show 040 / gate blocked / apply 不写。
            var origBytes = File.ReadAllBytes(confPath);
            try
            {
                var tampered = JsonNode.Parse(Encoding.UTF8.GetString(origBytes))!.AsObject();
                tampered["reason"] = "tampered reason";
                File.WriteAllText(confPath, tampered.ToJsonString(), new UTF8Encoding(false));
                var verifyTampered = svc.Verify(cid);
                check(verifyTampered.Ok && verifyTampered.Result?["ok"]?.GetValue<bool>() == false && verifyTampered.Result?["issues"] is JsonArray { Count: > 0 }, "depth.humanconfirm tampered record Verify reports ok=false + issues [" + verifyTampered.Error?.Code + "]");
                var showTampered = svc.Show(cid);
                check(Fail(showTampered) && showTampered.Error!.Code == "NF-HC-040", "depth.humanconfirm tampered record Show fails NF-HC-040 [" + showTampered.Error?.Code + "]");
                var listTampered = svc.List("cd_x");
                check(listTampered.Ok && listTampered.Result?["ok"]?.GetValue<bool>() == false && listTampered.Result?["invalid_count"]?.GetValue<int>() >= 1, "depth.humanconfirm tampered record List reports invalid (not skipped) [" + listTampered.Error?.Code + "]");
                var gateTampered = svc.Gate("export", Subjects(subjX));
                check(gateTampered.Ok && gateTampered.Result?["decision"]?.GetValue<string>() == "blocked", "depth.humanconfirm tampered record blocks Gate [" + gateTampered.Error?.Code + "]");
                var applyTampered = svc.GateApply("deliver", Subjects(subjX), "deliver tampered", true);
                check(Fail(applyTampered) && applyTampered.Error!.Code == "NF-HC-030", "depth.humanconfirm tampered record GateApply rejected NF-HC-030 [" + applyTampered.Error?.Code + "]");
            }
            finally
            {
                File.WriteAllBytes(confPath, origBytes);
            }
            var restoredGate = svc.Gate("export", Subjects(subjX));
            check(restoredGate.Ok && restoredGate.Result?["decision"]?.GetValue<string>() == "allow", "depth.humanconfirm restoring original bytes restores allow [" + restoredGate.Error?.Code + "]");
        }
        catch (Exception ex)
        {
            check(false, "depth.humanconfirm crashed: " + ex.Message);
        }
        finally
        {
            CoreTestSupport.TryDelete(home);
        }
    }
}