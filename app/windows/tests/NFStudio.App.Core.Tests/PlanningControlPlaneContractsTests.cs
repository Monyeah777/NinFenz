using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>
/// branch-80: planning / authoring control-plane wrappers (TaskCenter, MyActions, Mapping,
/// Regression, ObjectType, Context, Projection). Asserted through CoreClient.CreateForTest:
/// wire op ids, trimmed/omitted optionals, write gates and error propagation.
/// </summary>
internal static class PlanningControlPlaneContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        TaskCenter(check);
        MyActions(check);
        Mapping(check);
        RegressionContractsTests.Run(check);
        ObjectTypeContractsTests.Run(check);
        ContextContractsTests.Run(check);
        ProjectionContractsTests.Run(check);
    }

    private static void TaskCenter(Action<bool, string> check)
    {
        const string p = "branch80.taskcenter.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-taskcenter");
            try
            {
                var svc = new TaskCenterService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new TaskCenterService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                var r = svc.Submit(NullText, NullText, NullText, NullText, 0, NullText, false, NullText);
                check(r.Ok && probe.Last.Op == "task-center-submit" && probe.Last.In["kind"]?.GetValue<string>() == ""
                    && !probe.Last.In.ContainsKey("title") && !probe.Last.In.ContainsKey("input")
                    && probe.Last.In["content"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("pace_ms")
                    && !probe.Last.In.ContainsKey("idempotency_key") && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "" && probe.Last.In["submitted_via"]?.GetValue<string>() == "studio"
                    && probe.Last.In["by"]?.GetValue<string>() == "studio" && probe.Last.In["root"]?.GetValue<string>() == home, p + "submit nulls");
                r = svc.Submit("  assemble ", "  Title ", "  in/x ", "ignored", 25, "  idem  ", true, " why ");
                check(probe.Last.In["kind"]?.GetValue<string>() == "assemble" && probe.Last.In["title"]?.GetValue<string>() == "Title"
                    && probe.Last.In["input"]?.GetValue<string>() == "in/x" && !probe.Last.In.ContainsKey("content")
                    && probe.Last.In["pace_ms"]?.GetValue<int>() == 25 && probe.Last.In["idempotency_key"]?.GetValue<string>() == "idem"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == " why ", p + "submit full");
                r = svc.Submit("export", "   ", "   ", " body ", -3, "   ", true, "r");
                check(!probe.Last.In.ContainsKey("title") && !probe.Last.In.ContainsKey("input")
                    && probe.Last.In["content"]?.GetValue<string>() == " body " && !probe.Last.In.ContainsKey("pace_ms")
                    && !probe.Last.In.ContainsKey("idempotency_key"), p + "submit blank input keeps content and drops non-positive pace");

                r = svc.Run("  t1 ", false, false, NullText);
                check(r.Ok && probe.Last.Op == "task-center-run" && probe.Last.In["id"]?.GetValue<string>() == "t1"
                    && !probe.Last.In.ContainsKey("resume") && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["reason"]?.GetValue<string>() == "", p + "run defaults");
                r = svc.Run("t1", true, true, "go");
                check(probe.Last.In["resume"]?.GetValue<bool>() == true && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["reason"]?.GetValue<string>() == "go", p + "run resume confirmed");

                r = svc.Cancel(NullText, false, NullText);
                check(r.Ok && probe.Last.Op == "task-center-cancel" && probe.Last.In["id"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "cancel nulls");
                r = svc.Cancel("  t2 ", true, " stop ");
                check(probe.Last.In["id"]?.GetValue<string>() == "t2" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["reason"]?.GetValue<string>() == " stop ", p + "cancel full");

                r = svc.Retry(NullText, NullText, false, NullText);
                check(r.Ok && probe.Last.Op == "task-center-retry" && probe.Last.In["id"]?.GetValue<string>() == ""
                    && !probe.Last.In.ContainsKey("retry_key") && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["submitted_via"]?.GetValue<string>() == "studio", p + "retry nulls");
                r = svc.Retry("  t3 ", "  rk1  ", true, " again ");
                check(probe.Last.In["id"]?.GetValue<string>() == "t3" && probe.Last.In["retry_key"]?.GetValue<string>() == "rk1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == " again ", p + "retry full");
                r = svc.Retry("t3", "   ", false, NullText);
                check(!probe.Last.In.ContainsKey("retry_key"), p + "retry blank key omitted");

                r = svc.Show(NullText);
                check(r.Ok && probe.Last.Op == "task-center-show" && probe.Last.In["id"]?.GetValue<string>() == "", p + "show null");
                r = svc.Show("  t4 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "t4", p + "show trims");

                r = svc.List(NullText, NullText, NullText);
                check(r.Ok && probe.Last.Op == "task-center-list" && probe.Last.In.Count == 1, p + "list defaults");
                r = svc.List("  import ", "  queued ", "  studio ");
                check(probe.Last.In["kind"]?.GetValue<string>() == "import" && probe.Last.In["status"]?.GetValue<string>() == "queued"
                    && probe.Last.In["submitted_via"]?.GetValue<string>() == "studio", p + "list filters trim");
                r = svc.List("   ", "   ", "   ");
                check(probe.Last.In.Count == 1, p + "list blank filters omitted");

                r = svc.Logs("  t5 ", 0, NullText);
                check(r.Ok && probe.Last.Op == "task-center-logs" && probe.Last.In["id"]?.GetValue<string>() == "t5"
                    && !probe.Last.In.ContainsKey("limit") && !probe.Last.In.ContainsKey("level"), p + "logs defaults");
                r = svc.Logs("t5", -1, "   ");
                check(!probe.Last.In.ContainsKey("limit") && !probe.Last.In.ContainsKey("level"), p + "logs negative limit and blank level omitted");
                r = svc.Logs("t5", 20, "  warn ");
                check(probe.Last.In["limit"]?.GetValue<int>() == 20 && probe.Last.In["level"]?.GetValue<string>() == "warn", p + "logs limit and level");
                r = svc.Verify(NullText);
                check(r.Ok && probe.Last.Op == "task-center-verify" && probe.Last.In["id"]?.GetValue<string>() == "", p + "verify null");
                r = svc.Verify("  t6 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "t6", p + "verify trims");

                probe.Fail = true;
                var failed = svc.Submit("ai", NullText, NullText, NullText, 0, NullText, true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void MyActions(Action<bool, string> check)
    {
        const string p = "branch80.myactions.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-myactions");
            try
            {
                var svc = new MyActionsService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new MyActionsService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                JsonObject NewAction() => new JsonObject { ["name"] = "a" };
                JsonObject NewParameters() => new JsonObject { ["x"] = 1 };

                var r = svc.Save(NewAction(), false, NullText);
                check(r.Ok && probe.Last.Op == "my-action-save" && probe.Last.In["action"]?["name"]?.GetValue<string>() == "a"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "save defaults");
                r = svc.Save(NewAction(), true, " why ", "  me ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == " why "
                    && probe.Last.In["by"]?.GetValue<string>() == "me", p + "save full");
                r = svc.Save(NewAction(), false, NullText, "   ");
                check(probe.Last.In["by"]?.GetValue<string>() == "studio", p + "save blank by falls back");

                r = svc.Update(null, null, NewAction(), null, false, NullText);
                check(r.Ok && probe.Last.Op == "my-action-update" && !probe.Last.In.ContainsKey("name")
                    && !probe.Last.In.ContainsKey("id") && !probe.Last.In.ContainsKey("expected_version")
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "update defaults");
                r = svc.Update("  n1 ", "  i1 ", NewAction(), 0, false, "r");
                check(probe.Last.In["name"]?.GetValue<string>() == "n1" && probe.Last.In["id"]?.GetValue<string>() == "i1"
                    && !probe.Last.In.ContainsKey("expected_version"), p + "update zero version omitted");
                r = svc.Update("n1", "i1", NewAction(), -2, false, "r");
                check(!probe.Last.In.ContainsKey("expected_version"), p + "update negative version omitted");
                r = svc.Update("n1", "i1", NewAction(), 2, true, "r", "  me ");
                check(probe.Last.In["expected_version"]?.GetValue<int>() == 2 && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["by"]?.GetValue<string>() == "me", p + "update positive version + by");
                r = svc.Update("   ", "   ", NewAction(), 2, false, "r", "   ");
                check(!probe.Last.In.ContainsKey("name") && !probe.Last.In.ContainsKey("id")
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "update blank ids omitted");

                r = svc.List();
                check(r.Ok && probe.Last.Op == "my-action-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");
                r = svc.Show(null, null, null, null);
                check(r.Ok && probe.Last.Op == "my-action-show" && probe.Last.In.Count == 1, p + "show defaults");
                r = svc.Show("  n1 ", "  i1 ", 0, NewParameters());
                check(probe.Last.In["name"]?.GetValue<string>() == "n1" && probe.Last.In["id"]?.GetValue<string>() == "i1"
                    && !probe.Last.In.ContainsKey("version") && probe.Last.In["params"]?["x"]?.GetValue<int>() == 1, p + "show zero version omitted params kept");
                r = svc.Show("n1", "i1", 3, null);
                check(probe.Last.In["version"]?.GetValue<int>() == 3 && !probe.Last.In.ContainsKey("params"), p + "show version");
                r = svc.Show("   ", "   ", -1, null);
                check(!probe.Last.In.ContainsKey("name") && !probe.Last.In.ContainsKey("id") && !probe.Last.In.ContainsKey("version"), p + "show blanks omitted");

                r = svc.Run("  n1 ", null, null, NewParameters(), null!);
                check(r.Ok && probe.Last.Op == "my-action-run" && probe.Last.In["name"]?.GetValue<string>() == "n1"
                    && probe.Last.In["params"]?["x"]?.GetValue<int>() == 1 && !probe.Last.In.ContainsKey("approve_steps")
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "run null approve step list");
                r = svc.Run(null, "  i1 ", 2, null, new[] { "  step1 ", "   ", "", " step2 " }, "  me ");
                check(probe.Last.In["id"]?.GetValue<string>() == "i1" && probe.Last.In["version"]?.GetValue<int>() == 2
                    && probe.Last.In["by"]?.GetValue<string>() == "me"
                    && probe.Last.In["approve_steps"] is JsonArray { Count: 2 } steps
                    && steps[0]?.GetValue<string>() == "step1" && steps[1]?.GetValue<string>() == "step2", p + "run trims and skips blank approve steps");
                r = svc.Run("n1", "i1", 0, null, Array.Empty<string>(), "   ");
                check(!probe.Last.In.ContainsKey("version") && !probe.Last.In.ContainsKey("approve_steps")
                    && probe.Last.In["by"]?.GetValue<string>() == "studio", p + "run no approvals and blank by");
                r = svc.Run("n1", "i1", null, null, new[] { "   ", "" });
                check(!probe.Last.In.ContainsKey("approve_steps"), p + "run all-blank approve steps omitted");

                probe.Fail = true;
                var failed = svc.Save(NewAction(), true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;

                // regression: a caller-held JsonObject/JsonObject param reused across consecutive calls.
                // Before the DeepClone fix the first call parented it into req and the next call threw
                // InvalidOperationException("The node already has a parent.").
                var reuseAction = new JsonObject { ["name"] = "reuse" };
                var reuseParams = new JsonObject { ["x"] = 1 };
                r = svc.Save(reuseAction, false, "r1");
                check(r.Ok && probe.Last.Op == "my-action-save" && probe.Last.In["action"]?["name"]?.GetValue<string>() == "reuse", p + "reused action save #1");
                r = svc.Save(reuseAction, false, "r2");
                check(r.Ok && probe.Last.In["action"]?["name"]?.GetValue<string>() == "reuse", p + "reused action save #2");
                r = svc.Update("n1", "i1", reuseAction, 2, true, "r3");
                check(r.Ok && probe.Last.Op == "my-action-update" && probe.Last.In["action"]?["name"]?.GetValue<string>() == "reuse", p + "reused action update");
                r = svc.Show("n1", null, null, reuseParams);
                check(r.Ok && probe.Last.Op == "my-action-show" && probe.Last.In["params"]?["x"]?.GetValue<int>() == 1, p + "reused params show #1");
                r = svc.Show("n1", null, null, reuseParams);
                check(r.Ok && probe.Last.In["params"]?["x"]?.GetValue<int>() == 1, p + "reused params show #2");
                r = svc.Run("n1", null, null, reuseParams, new[] { "step1" }, "me");
                check(r.Ok && probe.Last.Op == "my-action-run" && probe.Last.In["params"]?["x"]?.GetValue<int>() == 1
                    && probe.Last.In["approve_steps"] is JsonArray { Count: 1 }, p + "reused params run #1");
                r = svc.Run("n1", null, null, reuseParams, new[] { "step1" }, "me");
                check(r.Ok && probe.Last.In["params"]?["x"]?.GetValue<int>() == 1, p + "reused params run #2");
                check(reuseAction.Parent is null && reuseAction["name"]?.GetValue<string>() == "reuse"
                    && reuseParams.Parent is null && reuseParams["x"]?.GetValue<int>() == 1, p + "caller nodes keep no parent after reuse");
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void Mapping(Action<bool, string> check)
    {
        const string p = "branch80.mapping.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-mapping");
            try
            {
                var svc = new MappingService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new MappingService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var draft = new JsonObject { ["id"] = "m1" };
                var order = new JsonObject { ["id"] = "o1" };

                var r = svc.List();
                check(r.Ok && probe.Last.Op == "mapping-list" && probe.Last.In.Count == 1, p + "list defaults");
                r = svc.List("  c1 ");
                check(probe.Last.In["contract_id"]?.GetValue<string>() == "c1", p + "list contract trims");
                r = svc.List("   ");
                check(!probe.Last.In.ContainsKey("contract_id"), p + "list blank contract omitted");
                r = svc.Show("  m1 ");
                check(r.Ok && probe.Last.Op == "mapping-show" && probe.Last.In["id"]?.GetValue<string>() == "m1"
                    && !probe.Last.In.ContainsKey("version"), p + "show without version");
                r = svc.Show(NullText, 0);
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["version"]?.GetValue<int>() == 0, p + "show null id + zero version");
                r = svc.Show("m1", 2);
                check(probe.Last.In["version"]?.GetValue<int>() == 2, p + "show version");

                r = svc.Validate(draft);
                check(r.Ok && probe.Last.Op == "mapping-validate" && probe.Last.In["mapping"]?["id"]?.GetValue<string>() == "m1"
                    && !probe.Last.In.ContainsKey("contract_id") && !probe.Last.In.ContainsKey("contract_version"), p + "validate defaults");
                r = svc.Validate(draft, "  c1 ", "  1.0 ");
                check(probe.Last.In["contract_id"]?.GetValue<string>() == "c1" && probe.Last.In["contract_version"]?.GetValue<string>() == "1.0", p + "validate optionals trim");
                r = svc.Validate(draft, "   ", "   ");
                check(!probe.Last.In.ContainsKey("contract_id") && !probe.Last.In.ContainsKey("contract_version"), p + "validate blanks omitted");

                r = svc.Save(draft, false);
                check(r.Ok && probe.Last.Op == "mapping-save" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "save defaults");
                r = svc.Save(draft, true, "  2026-12-27  ", "  me ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["at"]?.GetValue<string>() == "2026-12-27"
                    && probe.Last.In["by"]?.GetValue<string>() == "me", p + "save optionals trim");
                r = svc.Save(draft, false, "   ", "   ");
                check(!probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "save blanks omitted");

                r = svc.Preview(NullText, "   ", "   ", null, null, null, null, null, null, null);
                check(r.Ok && probe.Last.Op == "mapping-preview" && probe.Last.In["text"]?.GetValue<string>() == ""
                    && probe.Last.In["format"]?.GetValue<string>() == "csv" && probe.Last.In["source_name"]?.GetValue<string>() == "data.csv"
                    && probe.Last.In.Count == 4, p + "preview defaults");
                r = svc.Preview(" a,b ", "  json ", "   ", "  m1 ", 0, "  s1 ", "  {\"r\":1} ", "  {\"t\":1} ", "  dm1 ", null);
                check(probe.Last.In["text"]?.GetValue<string>() == " a,b " && probe.Last.In["format"]?.GetValue<string>() == "json"
                    && probe.Last.In["source_name"]?.GetValue<string>() == "data.json" && probe.Last.In["mapping_id"]?.GetValue<string>() == "m1"
                    && probe.Last.In["mapping_version"]?.GetValue<int>() == 0 && probe.Last.In["slot"]?.GetValue<string>() == "s1"
                    && probe.Last.In["recipe"]?.GetValue<string>() == "{\"r\":1}" && probe.Last.In["template"]?.GetValue<string>() == "{\"t\":1}"
                    && probe.Last.In["default_mapping"]?["id"]?.GetValue<string>() == "dm1"
                    && !probe.Last.In["default_mapping"]!.AsObject().ContainsKey("version"), p + "preview full optional mapping");
                r = svc.Preview("t", "csv", " src.csv ", "   ", null, "   ", "   ", "   ", "  dm2 ", 4);
                check(probe.Last.In["source_name"]?.GetValue<string>() == "src.csv" && !probe.Last.In.ContainsKey("mapping_id")
                    && !probe.Last.In.ContainsKey("slot") && !probe.Last.In.ContainsKey("recipe") && !probe.Last.In.ContainsKey("template")
                    && probe.Last.In["default_mapping"]?["id"]?.GetValue<string>() == "dm2"
                    && probe.Last.In["default_mapping"]?["version"]?.GetValue<int>() == 4, p + "preview defaults dm version");
                r = svc.Preview("t", "json", "src.json", null, null, null, null, null, "   ", 5);
                check(!probe.Last.In.ContainsKey("default_mapping"), p + "preview blank default mapping omitted");

                r = svc.Apply(NullText, "   ", "   ", NullText, null, null, null, null, null, null, false, null, null);
                check(r.Ok && probe.Last.Op == "mapping-apply" && probe.Last.In["text"]?.GetValue<string>() == ""
                    && probe.Last.In["slot"]?.GetValue<string>() == "" && probe.Last.In["format"]?.GetValue<string>() == "csv"
                    && probe.Last.In["source_name"]?.GetValue<string>() == "data.csv" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In.Count == 6, p + "apply defaults");
                r = svc.Apply("a,b", "  json ", "   ", "  s1 ", "  m1 ", 2, "  recipe ", "  tmpl ", "  dm ", 3, true, "  at ", "  me ");
                check(probe.Last.In["format"]?.GetValue<string>() == "json" && probe.Last.In["source_name"]?.GetValue<string>() == "data.json"
                    && probe.Last.In["slot"]?.GetValue<string>() == "s1" && probe.Last.In["mapping_id"]?.GetValue<string>() == "m1"
                    && probe.Last.In["mapping_version"]?.GetValue<int>() == 2 && probe.Last.In["recipe"]?.GetValue<string>() == "recipe"
                    && probe.Last.In["template"]?.GetValue<string>() == "tmpl" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["at"]?.GetValue<string>() == "at" && probe.Last.In["by"]?.GetValue<string>() == "me"
                    && probe.Last.In["default_mapping"]?["id"]?.GetValue<string>() == "dm"
                    && probe.Last.In["default_mapping"]?["version"]?.GetValue<int>() == 3, p + "apply full");
                r = svc.Apply("x", "csv", "f.csv", "s", "   ", null, "   ", "   ", "   ", 4, false, "   ", "   ");
                check(probe.Last.In["source_name"]?.GetValue<string>() == "f.csv" && !probe.Last.In.ContainsKey("mapping_id")
                    && !probe.Last.In.ContainsKey("recipe") && !probe.Last.In.ContainsKey("template")
                    && !probe.Last.In.ContainsKey("default_mapping") && !probe.Last.In.ContainsKey("at")
                    && !probe.Last.In.ContainsKey("by"), p + "apply blanks omitted");

                r = svc.Archive(order, "  m1 ", null, null, null, null, false, null, null);
                check(r.Ok && probe.Last.Op == "mapping-archive" && probe.Last.In["order"]?["id"]?.GetValue<string>() == "o1"
                    && probe.Last.In["mapping_id"]?.GetValue<string>() == "m1" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In.Count == 4, p + "archive defaults");
                r = svc.Archive(order, NullText, 1, "  slot ", "  ds1 ", "  hd ", true, "  at ", "  me ");
                check(probe.Last.In["mapping_id"]?.GetValue<string>() == "" && probe.Last.In["mapping_version"]?.GetValue<int>() == 1
                    && probe.Last.In["slot"]?.GetValue<string>() == "slot" && probe.Last.In["dataset_id"]?.GetValue<string>() == "ds1"
                    && probe.Last.In["source_header_digest"]?.GetValue<string>() == "hd" && probe.Last.In["confirm"]?.GetValue<bool>() == true
                    && probe.Last.In["at"]?.GetValue<string>() == "at" && probe.Last.In["by"]?.GetValue<string>() == "me", p + "archive full");
                r = svc.Archive(order, "m1", null, "   ", "   ", "   ", false, "   ", "   ");
                check(!probe.Last.In.ContainsKey("mapping_version") && !probe.Last.In.ContainsKey("slot")
                    && !probe.Last.In.ContainsKey("dataset_id") && !probe.Last.In.ContainsKey("source_header_digest")
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "archive blanks omitted");
                r = svc.OrderView(order);
                check(r.Ok && probe.Last.Op == "mapping-order-view" && probe.Last.In["order"]?["id"]?.GetValue<string>() == "o1"
                    && probe.Last.In["root"]?.GetValue<string>() == home, p + "order view");

                probe.Fail = true;
                var failed = svc.Save(draft, true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

}
