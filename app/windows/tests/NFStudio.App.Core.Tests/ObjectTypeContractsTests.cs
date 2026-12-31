using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: ObjectTypeService bridging contract over the managed CoreClient seam.</summary>
internal static class ObjectTypeContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        const string p = "branch80.objecttype.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-objecttype");
            try
            {
                var svc = new ObjectTypeService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new ObjectTypeService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var draft = new JsonObject { ["id"] = "t1" };
                var fields = new JsonObject { ["name"] = "x" };
                var exportDoc = new JsonObject { ["id"] = "e1" };

                var r = svc.TypeList();
                check(r.Ok && probe.Last.Op == "object-type-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "type list");
                r = svc.TypeShow("  t1 ");
                check(r.Ok && probe.Last.Op == "object-type-show" && probe.Last.In["id"]?.GetValue<string>() == "t1"
                    && !probe.Last.In.ContainsKey("version"), p + "type show");
                r = svc.TypeShow(NullText, "  1.0 ");
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["version"]?.GetValue<string>() == "1.0", p + "type null id + version");
                r = svc.TypeShow("t1", "   ");
                check(!probe.Last.In.ContainsKey("version"), p + "type blank version omitted");
                r = svc.TypeValidate(draft);
                check(r.Ok && probe.Last.Op == "object-type-validate" && probe.Last.In.Count == 1 && probe.Last.In["type"]?["id"]?.GetValue<string>() == "t1", p + "type validate");
                r = svc.TypeRegister(draft, false);
                check(r.Ok && probe.Last.Op == "object-type-register" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "type register defaults");
                r = svc.TypeRegister(draft, true, "  at ", "  me ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["at"]?.GetValue<string>() == "at"
                    && probe.Last.In["by"]?.GetValue<string>() == "me", p + "type register optionals");
                r = svc.TypeRegister(draft, false, "   ", "   ");
                check(!probe.Last.In.ContainsKey("at") && !probe.Last.In.ContainsKey("by"), p + "type register blanks omitted");

                r = svc.InstanceList();
                check(r.Ok && probe.Last.Op == "object-instance-list" && probe.Last.In.Count == 1, p + "instance list defaults");
                r = svc.InstanceList("   ");
                check(!probe.Last.In.ContainsKey("type_id"), p + "instance list blank omitted");
                r = svc.InstanceList("  t1 ");
                check(probe.Last.In["type_id"]?.GetValue<string>() == "t1", p + "instance list trims type");
                r = svc.InstanceShow("  i1 ");
                check(r.Ok && probe.Last.Op == "object-instance-show" && probe.Last.In["id"]?.GetValue<string>() == "i1", p + "instance show trims");
                r = svc.InstanceShow(NullText);
                check(probe.Last.In["id"]?.GetValue<string>() == "", p + "instance show null");

                r = svc.InstanceValidate("t1", fields);
                check(r.Ok && probe.Last.Op == "object-instance-validate" && probe.Last.In["type_id"]?.GetValue<string>() == "t1"
                    && probe.Last.In["fields"]?["name"]?.GetValue<string>() == "x"
                    && !probe.Last.In.ContainsKey("defer_refs") && !probe.Last.In.ContainsKey("id")
                    && !probe.Last.In.ContainsKey("type_version"), p + "instance validate defaults");
                r = svc.InstanceValidate("t1", fields, true, "  i1 ", "  1.0 ");
                check(probe.Last.In["defer_refs"]?.GetValue<bool>() == true && probe.Last.In["id"]?.GetValue<string>() == "i1"
                    && probe.Last.In["type_version"]?.GetValue<string>() == "1.0", p + "instance validate all options");
                r = svc.InstanceValidate("t1", fields, false, "   ", "   ");
                check(!probe.Last.In.ContainsKey("defer_refs") && !probe.Last.In.ContainsKey("id") && !probe.Last.In.ContainsKey("type_version"), p + "instance validate blank options omitted");

                r = svc.InstanceSave("t1", fields, null, false);
                check(r.Ok && probe.Last.Op == "object-instance-save" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && probe.Last.In["type_id"]?.GetValue<string>() == "t1" && !probe.Last.In.ContainsKey("id")
                    && !probe.Last.In.ContainsKey("type_version") && !probe.Last.In.ContainsKey("if_match_digest")
                    && !probe.Last.In.ContainsKey("seed") && !probe.Last.In.ContainsKey("upgrade")
                    && !probe.Last.In.ContainsKey("defer_refs"), p + "instance save defaults");
                r = svc.InstanceSave("t1", fields, "  i1 ", true, "  1.0 ", true, "  dg ", true, "  seed1 ");
                check(probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["id"]?.GetValue<string>() == "i1"
                    && probe.Last.In["type_version"]?.GetValue<string>() == "1.0" && probe.Last.In["upgrade"]?.GetValue<bool>() == true
                    && probe.Last.In["if_match_digest"]?.GetValue<string>() == "dg" && probe.Last.In["defer_refs"]?.GetValue<bool>() == true
                    && probe.Last.In["seed"]?.GetValue<string>() == "seed1", p + "instance save all options");
                r = svc.InstanceSave("t1", fields, "   ", false, "   ", false, "   ", false, "   ");
                check(!probe.Last.In.ContainsKey("id") && !probe.Last.In.ContainsKey("type_version")
                    && !probe.Last.In.ContainsKey("if_match_digest") && !probe.Last.In.ContainsKey("seed"), p + "instance save blanks omitted");

                r = svc.InstanceSearch("  q ", null, null, null);
                check(r.Ok && probe.Last.Op == "object-instance-search" && probe.Last.In["query"]?.GetValue<string>() == "q"
                    && !probe.Last.In.ContainsKey("type_id") && !probe.Last.In.ContainsKey("field")
                    && !probe.Last.In.ContainsKey("limit"), p + "instance search defaults");
                r = svc.InstanceSearch("q", "  t1 ", "  name ", 0);
                check(probe.Last.In["type_id"]?.GetValue<string>() == "t1" && probe.Last.In["field"]?.GetValue<string>() == "name"
                    && !probe.Last.In.ContainsKey("limit"), p + "instance search zero limit omitted");
                r = svc.InstanceSearch(NullText, "   ", "   ", -3);
                check(probe.Last.In["query"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("type_id")
                    && !probe.Last.In.ContainsKey("field") && !probe.Last.In.ContainsKey("limit"), p + "instance search negative limit omitted");
                r = svc.InstanceSearch("q", "t1", "name", 10);
                check(probe.Last.In["limit"]?.GetValue<int>() == 10, p + "instance search positive limit");

                r = svc.InstanceRevalidate();
                check(r.Ok && probe.Last.Op == "object-instance-revalidate" && probe.Last.In.Count == 1, p + "revalidate defaults");
                r = svc.InstanceRevalidate("   ");
                check(!probe.Last.In.ContainsKey("type_id"), p + "revalidate blank omitted");
                r = svc.InstanceRevalidate("  t1 ");
                check(probe.Last.In["type_id"]?.GetValue<string>() == "t1", p + "revalidate trims");
                r = svc.InstanceExport("  i1 ", "  out.json ", true);
                check(r.Ok && probe.Last.Op == "object-instance-export" && probe.Last.In["id"]?.GetValue<string>() == "i1"
                    && probe.Last.In["out"]?.GetValue<string>() == "out.json" && probe.Last.In["confirm"]?.GetValue<bool>() == true, p + "instance export");
                r = svc.InstanceExport(NullText, NullText, false);
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["out"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false, p + "instance export nulls");
                r = svc.InstanceDelete("  i1 ", true, "  dg ");
                check(r.Ok && probe.Last.Op == "object-instance-delete" && probe.Last.In["id"]?.GetValue<string>() == "i1"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["if_match_digest"]?.GetValue<string>() == "dg", p + "instance delete");
                r = svc.InstanceDelete(NullText, false, "   ");
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("if_match_digest"), p + "instance delete nulls");

                r = svc.ExportVerify(exportDoc);
                check(r.Ok && probe.Last.Op == "object-export-verify" && probe.Last.In.Count == 1
                    && probe.Last.In["export"]?["id"]?.GetValue<string>() == "e1", p + "export verify defaults");
                r = svc.ExportVerify(exportDoc, draft, true);
                check(probe.Last.In["type"]?["id"]?.GetValue<string>() == "t1" && probe.Last.In["root"]?.GetValue<string>() == home, p + "export verify type and root");
                r = svc.ExportVerify(exportDoc, draft, false);
                check(probe.Last.In["type"] is not null && !probe.Last.In.ContainsKey("root"), p + "export verify without root");

                probe.Fail = true;
                var failed = svc.InstanceDelete("i1", true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
