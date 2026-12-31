using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: ProtectionLockService and SlotTasksService contract tests over the managed CoreClient seam.</summary>
internal static class ProtectionSlotContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        ProtectionLock(check);
        SlotTasks(check);
    }

    private static void ProtectionLock(Action<bool, string> check)
    {
        const string p = "branch80.protectionlock.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-protectionlock");
            try
            {
                var svc = new ProtectionLockService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new ProtectionLockService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                JsonObject NewTarget() => new JsonObject { ["path"] = "doc.md" };

                var r = svc.List();
                check(r.Ok && probe.Last.Op == "protection-lock-list" && probe.Last.In["root"]?.GetValue<string>() == home
                    && !probe.Last.In.ContainsKey("status") && !probe.Last.In.ContainsKey("kind")
                    && !probe.Last.In.ContainsKey("path"), p + "list defaults");
                r = svc.List("  active ", "  file ", "  /doc.md ");
                check(probe.Last.In["status"]?.GetValue<string>() == "active" && probe.Last.In["kind"]?.GetValue<string>() == "file"
                    && probe.Last.In["path"]?.GetValue<string>() == "/doc.md", p + "list trims filters");
                r = svc.List("   ", "   ", "   ");
                check(probe.Last.In.Count == 1, p + "list blank filters omitted");

                r = svc.Show(NullText);
                check(r.Ok && probe.Last.Op == "protection-lock-show" && probe.Last.In["id"]?.GetValue<string>() == "", p + "show null");
                r = svc.Show("  l1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "l1", p + "show trims");
                r = svc.Digest(NewTarget());
                check(r.Ok && probe.Last.Op == "protection-lock-digest" && probe.Last.In["target"]?["path"]?.GetValue<string>() == "doc.md"
                    && probe.Last.In["root"]?.GetValue<string>() == home, p + "digest");
                var changes = new JsonArray { new JsonObject { ["path"] = "doc.md" } };
                r = svc.CheckChange(changes);
                check(r.Ok && probe.Last.Op == "protection-lock-check-change" && probe.Last.In["changes"] is JsonArray { Count: 1 }
                    && probe.Last.In["root"]?.GetValue<string>() == home, p + "check change");

                r = svc.Create(NewTarget(), "  dg  ", "  alice ", "  Alice ", "  owner ", "  why  ", true, "  at  ");
                check(r.Ok && probe.Last.Op == "protection-lock-create" && probe.Last.In["target"]?["path"]?.GetValue<string>() == "doc.md"
                    && probe.Last.In["digest"]?.GetValue<string>() == "dg" && probe.Last.In["by"]?.GetValue<string>() == "alice"
                    && probe.Last.In["by_name"]?.GetValue<string>() == "Alice" && probe.Last.In["role"]?.GetValue<string>() == "owner"
                    && probe.Last.In["reason"]?.GetValue<string>() == "  why  " && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["at"]?.GetValue<string>() == "at", p + "create full");
                r = svc.Create(NewTarget(), "dg2", "bob", null, NullText, NullText, false);
                check(probe.Last.In["digest"]?.GetValue<string>() == "dg2" && probe.Last.In["by"]?.GetValue<string>() == "bob"
                    && probe.Last.In["reason"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("by_name") && !probe.Last.In.ContainsKey("role")
                    && !probe.Last.In.ContainsKey("at"), p + "create optional nulls");

                probe.Clear();
                probe.Result = new JsonObject { ["digest"] = "computed-dg" };
                var reusableTarget = NewTarget();
                r = svc.Create(reusableTarget, "   ", NullText, "   ", "   ", "r", false, "   ");
                check(r.Ok && probe.Count == 2 && probe.Calls[0].Op == "protection-lock-digest"
                    && probe.Calls[0].In["target"]?["path"]?.GetValue<string>() == "doc.md"
                    && probe.Last.Op == "protection-lock-create" && probe.Last.In["digest"]?.GetValue<string>() == "computed-dg"
                    && probe.Last.In["target"]?["path"]?.GetValue<string>() == "doc.md"
                    && probe.Last.In["by"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("by_name")
                    && !probe.Last.In.ContainsKey("role") && !probe.Last.In.ContainsKey("at")
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "create blank digest recomputed");
                r = svc.Create(reusableTarget, "explicit-dg", "bob", null, NullText, "r", true);
                check(r.Ok && probe.Last.Op == "protection-lock-create" && probe.Last.In["digest"]?.GetValue<string>() == "explicit-dg"
                    && probe.Last.In["target"]?["path"]?.GetValue<string>() == "doc.md", p + "create target remains reusable after blank-digest create");
                probe.Result = null;
                probe.Clear();
                r = svc.Create(NewTarget(), null, "bob", null, NullText, "r", false);
                check(r.Ok && probe.Count == 2 && probe.Calls[0].Op == "protection-lock-digest"
                    && probe.Last.Op == "protection-lock-create" && !probe.Last.In.ContainsKey("digest"), p + "create missing digest result omits digest");
                probe.Clear();
                probe.Fail = true;
                r = svc.Create(NewTarget(), null, "bob", null, NullText, "r", true);
                check(!r.Ok && r.Exit == 1 && r.Error?.Code == "NF-PROBE-001" && probe.Count == 1
                    && probe.Last.Op == "protection-lock-digest", p + "create digest failure short-circuits before create");
                probe.Fail = false;

                r = svc.Release("  l1 ", "  alice ", "  Alice ", "  owner ", "  why  ", true, "  at  ");
                check(r.Ok && probe.Last.Op == "protection-lock-release" && probe.Last.In["id"]?.GetValue<string>() == "l1"
                    && probe.Last.In["by"]?.GetValue<string>() == "alice" && probe.Last.In["by_name"]?.GetValue<string>() == "Alice"
                    && probe.Last.In["role"]?.GetValue<string>() == "owner" && probe.Last.In["reason"]?.GetValue<string>() == "  why  "
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["at"]?.GetValue<string>() == "at", p + "release full");
                r = svc.Release(NullText, NullText, null, NullText, NullText, false);
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["by"]?.GetValue<string>() == ""
                    && probe.Last.In["reason"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("by_name") && !probe.Last.In.ContainsKey("role")
                    && !probe.Last.In.ContainsKey("at"), p + "release nulls");
                r = svc.Release("l1", "bob", "   ", "   ", "r", true, "   ");
                check(!probe.Last.In.ContainsKey("by_name") && !probe.Last.In.ContainsKey("role") && !probe.Last.In.ContainsKey("at"), p + "release blanks omitted");

                probe.Fail = true;
                var failed = svc.Release("l1", "bob", null, NullText, "r", true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "release error envelope propagates");
                probe.Fail = false;

                // regression: the same caller-held target/changes node reused across readonly calls must not throw.
                var reusedTarget = new JsonObject { ["path"] = "doc.md" };
                var reusedChanges = new JsonArray { new JsonObject { ["path"] = "doc.md" } };
                r = svc.Digest(reusedTarget);
                check(r.Ok && probe.Last.Op == "protection-lock-digest" && probe.Last.In["target"]?["path"]?.GetValue<string>() == "doc.md", p + "reused target digest #1");
                r = svc.Digest(reusedTarget);
                check(r.Ok && probe.Last.In["target"]?["path"]?.GetValue<string>() == "doc.md", p + "reused target digest #2");
                r = svc.CheckChange(reusedChanges);
                check(r.Ok && probe.Last.Op == "protection-lock-check-change" && probe.Last.In["changes"] is JsonArray { Count: 1 }, p + "reused changes check #1");
                r = svc.CheckChange(reusedChanges);
                check(r.Ok && probe.Last.In["changes"] is JsonArray { Count: 1 }, p + "reused changes check #2");
                r = svc.Create(reusedTarget, "dg", "bob", null, NullText, "r", true);
                check(r.Ok && probe.Last.Op == "protection-lock-create" && probe.Last.In["target"]?["path"]?.GetValue<string>() == "doc.md", p + "reused target create");
                check(reusedTarget.Parent is null && reusedTarget["path"]?.GetValue<string>() == "doc.md"
                    && reusedChanges.Parent is null && reusedChanges.Count == 1
                    && reusedChanges[0]?["path"]?.GetValue<string>() == "doc.md", p + "caller nodes keep no parent after reuse");
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void SlotTasks(Action<bool, string> check)
    {
        const string p = "branch80.slottasks.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-slottasks");
            try
            {
                var svc = new SlotTasksService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new SlotTasksService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                const string taskJson = "{\"task_id\":\"st1\"}";

                var r = svc.Slots();
                check(r.Ok && probe.Last.Op == "slot-task-slots" && probe.Last.In["root"]?.GetValue<string>() == home, p + "slots");
                r = svc.Validate(taskJson);
                check(r.Ok && probe.Last.Op == "slot-task-validate" && probe.Last.In["task"]?["task_id"]?.GetValue<string>() == "st1", p + "validate task");
                r = svc.Validate("   ");
                check(probe.Last.In.Count == 1, p + "validate blank omits task");
                var before = probe.Count;
                var threw = false;
                try { svc.Validate("{bad"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "validate invalid json throws without calling core");

                r = svc.Create(taskJson, true, "  why  ");
                check(r.Ok && probe.Last.Op == "slot-task-create" && probe.Last.In["task"]?["task_id"]?.GetValue<string>() == "st1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "why"
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "create task");
                r = svc.Create("   ", false, NullText);
                check(!probe.Last.In.ContainsKey("task") && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "", p + "create blank task and null reason");
                before = probe.Count;
                threw = false;
                try { svc.Create("{bad", true, "r"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "create invalid json throws without calling core");

                r = svc.Show(NullText);
                check(r.Ok && probe.Last.Op == "slot-task-show" && probe.Last.In["id"]?.GetValue<string>() == "", p + "show null");
                r = svc.Show("  st1 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "st1", p + "show trims");
                r = svc.List();
                check(r.Ok && probe.Last.Op == "slot-task-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");

                r = svc.Submit(NullText, NullText);
                check(r.Ok && probe.Last.Op == "slot-task-submit" && probe.Last.In["task_id"]?.GetValue<string>() == ""
                    && !probe.Last.In.ContainsKey("output") && !probe.Last.In.ContainsKey("model"), p + "submit nulls");
                r = svc.Submit("  t1 ", "{\"text\":\"x\"}");
                check(probe.Last.In["task_id"]?.GetValue<string>() == "t1" && probe.Last.In["output"]?["text"]?.GetValue<string>() == "x"
                    && !probe.Last.In.ContainsKey("model"), p + "submit output without model");
                r = svc.Submit("t1", "   ", "  prov ", null, null);
                check(!probe.Last.In.ContainsKey("output") && probe.Last.In["model"] is JsonObject { Count: 1 } providerModel
                    && providerModel["provider"]?.GetValue<string>() == "prov", p + "submit provider-only model");
                r = svc.Submit("t1", NullText, null, "  name ", null);
                check(probe.Last.In["model"] is JsonObject { Count: 1 } nameModel && nameModel["name"]?.GetValue<string>() == "name", p + "submit name-only model");
                r = svc.Submit("t1", NullText, null, null, "  id1 ");
                check(probe.Last.In["model"] is JsonObject { Count: 1 } idModel && idModel["id"]?.GetValue<string>() == "id1", p + "submit id-only model");
                r = svc.Submit("t1", NullText, "  prov ", "  name ", "  id1 ");
                check(probe.Last.In["model"]?["provider"]?.GetValue<string>() == "prov"
                    && probe.Last.In["model"]?["name"]?.GetValue<string>() == "name"
                    && probe.Last.In["model"]?["id"]?.GetValue<string>() == "id1", p + "submit full model");
                r = svc.Submit("t1", NullText, "   ", "   ", "   ");
                check(!probe.Last.In.ContainsKey("model"), p + "submit blank model omitted");
                before = probe.Count;
                threw = false;
                try { svc.Submit("t1", "{bad"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "submit invalid output json throws without calling core");

                r = svc.Accept("  t1 ", "{\"text\":\"y\"}", false, NullText);
                check(r.Ok && probe.Last.Op == "slot-task-accept" && probe.Last.In["task_id"]?.GetValue<string>() == "t1"
                    && probe.Last.In["output"]?["text"]?.GetValue<string>() == "y" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "" && probe.Last.In["by"]?.GetValue<string>() == "studio"
                    && !probe.Last.In.ContainsKey("model"), p + "accept output defaults");
                r = svc.Accept("t1", "   ", true, "  why  ", "  p ", "  n ", "  i ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "why"
                    && !probe.Last.In.ContainsKey("output") && probe.Last.In["model"]?["provider"]?.GetValue<string>() == "p"
                    && probe.Last.In["model"]?["name"]?.GetValue<string>() == "n" && probe.Last.In["model"]?["id"]?.GetValue<string>() == "i", p + "accept full");
                r = svc.Accept("t1", NullText, false, NullText, "   ", "   ", "   ");
                check(!probe.Last.In.ContainsKey("output") && !probe.Last.In.ContainsKey("model") && probe.Last.In["reason"]?.GetValue<string>() == "", p + "accept nulls");
                before = probe.Count;
                threw = false;
                try { svc.Accept("t1", "{bad", true, "r"); } catch (JsonException) { threw = true; }
                check(threw && probe.Count == before, p + "accept invalid output json throws without calling core");

                r = svc.Verify(NullText);
                check(r.Ok && probe.Last.Op == "slot-task-verify" && probe.Last.In["task_id"]?.GetValue<string>() == "", p + "verify null");
                r = svc.Verify("  t1 ");
                check(probe.Last.In["task_id"]?.GetValue<string>() == "t1", p + "verify trims");
                r = svc.Chain(NullText);
                check(r.Ok && probe.Last.Op == "slot-task-chain" && probe.Last.In["task_id"]?.GetValue<string>() == "", p + "chain null");
                r = svc.Chain("  t1 ");
                check(probe.Last.In["task_id"]?.GetValue<string>() == "t1", p + "chain trims");

                probe.Fail = true;
                var failed = svc.Accept("t1", taskJson, true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
