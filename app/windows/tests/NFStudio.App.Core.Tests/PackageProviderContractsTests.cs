using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Tests.CoreWrapperProbe;

namespace NFStudio.App.Core.Tests;

/// <summary>branch-80: PackageSource and Provider thin control-plane bridges over the managed CoreClient seam.</summary>
internal static class PackageProviderContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        PackageSource(check);
        Provider(check);
    }

    private static void PackageSource(Action<bool, string> check)
    {
        const string p = "branch80.packagesource.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-packagesource");
            try
            {
                var svc = new PackageSourceService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new PackageSourceService(probe.Client).Root == HomePaths.DataHome(), p + "root default");

                var r = svc.SourceList(NullText, null);
                check(r.Ok && probe.Last.Op == "package-source-list" && probe.Last.In["source"]?.GetValue<string>() == ""
                    && !probe.Last.In.ContainsKey("trust_path") && !probe.Last.In.ContainsKey("root"), p + "source list nulls");
                r = svc.SourceList("  folderA ", "  trust ");
                check(probe.Last.In["source"]?.GetValue<string>() == "folderA" && probe.Last.In["trust_path"]?.GetValue<string>() == "trust"
                    && !probe.Last.In.ContainsKey("root"), p + "source list trims folder");
                r = svc.SourceList("installed");
                check(probe.Last.In["root"]?.GetValue<string>() == home, p + "source list installed adds root");
                r = svc.SourceList("  installed  ");
                check(probe.Last.In["root"]?.GetValue<string>() == home && probe.Last.In["source"]?.GetValue<string>() == "installed", p + "source list padded installed");
                r = svc.SourceList("installed:abc");
                check(probe.Last.In["root"]?.GetValue<string>() == home, p + "source list installed prefix adds root");
                r = svc.SourceList("INSTALLED:abc");
                check(probe.Last.In["root"]?.GetValue<string>() == home, p + "source list installed prefix is case insensitive");
                r = svc.SourceList("other", "   ");
                check(!probe.Last.In.ContainsKey("trust_path") && !probe.Last.In.ContainsKey("root"), p + "source list blank trust omitted");

                r = svc.SourceShow(NullText, NullText);
                check(r.Ok && probe.Last.Op == "package-source-show" && probe.Last.In["source"]?.GetValue<string>() == ""
                    && probe.Last.In["id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("version")
                    && !probe.Last.In.ContainsKey("trust_path") && !probe.Last.In.ContainsKey("root"), p + "source show nulls");
                r = svc.SourceShow("  folder ", "  pkg ", "  1.0 ", "  trust ");
                check(probe.Last.In["source"]?.GetValue<string>() == "folder" && probe.Last.In["id"]?.GetValue<string>() == "pkg"
                    && probe.Last.In["version"]?.GetValue<string>() == "1.0" && probe.Last.In["trust_path"]?.GetValue<string>() == "trust", p + "source show trims");
                r = svc.SourceShow("installed", "p1");
                check(probe.Last.In["root"]?.GetValue<string>() == home, p + "source show installed adds root");
                r = svc.SourceShow("installed:sub", "p2");
                check(probe.Last.In["root"]?.GetValue<string>() == home, p + "source show installed prefix adds root");
                r = svc.SourceShow("INSTALLED:sub", "p3");
                check(probe.Last.In["root"]?.GetValue<string>() == home, p + "source show installed prefix case insensitive");
                r = svc.SourceShow("folder", "p4", "   ", "   ");
                check(!probe.Last.In.ContainsKey("version") && !probe.Last.In.ContainsKey("trust_path"), p + "source show blanks omitted");

                r = svc.Installed();
                check(r.Ok && probe.Last.Op == "package-installed-list" && probe.Last.In.Count == 1, p + "installed defaults");
                r = svc.Installed("  src ", "  trust ");
                check(probe.Last.In["source"]?.GetValue<string>() == "src" && probe.Last.In["trust_path"]?.GetValue<string>() == "trust", p + "installed trims");
                r = svc.Installed("   ", "   ");
                check(probe.Last.In.Count == 1, p + "installed blanks omitted");

                r = svc.Show("  id1 ");
                check(r.Ok && probe.Last.Op == "package-installed-show" && probe.Last.In["id"]?.GetValue<string>() == "id1"
                    && !probe.Last.In.ContainsKey("version") && !probe.Last.In.ContainsKey("trust_path"), p + "show installed defaults");
                r = svc.Show(NullText, "  2.0 ", "  trust ");
                check(probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["version"]?.GetValue<string>() == "2.0"
                    && probe.Last.In["trust_path"]?.GetValue<string>() == "trust", p + "show installed null id");
                r = svc.Show("id1", "   ", "   ");
                check(!probe.Last.In.ContainsKey("version") && !probe.Last.In.ContainsKey("trust_path"), p + "show installed blanks omitted");

                r = svc.Verify("  id1 ");
                check(r.Ok && probe.Last.Op == "package-verify" && probe.Last.In["id"]?.GetValue<string>() == "id1"
                    && probe.Last.In["root"]?.GetValue<string>() == home && !probe.Last.In.ContainsKey("source"), p + "verify installed default");
                r = svc.Verify("id1", "  1.0 ", "   ", "  trust ");
                check(probe.Last.In["version"]?.GetValue<string>() == "1.0" && probe.Last.In["trust_path"]?.GetValue<string>() == "trust"
                    && probe.Last.In["root"]?.GetValue<string>() == home && !probe.Last.In.ContainsKey("source"), p + "verify blank source uses root");
                r = svc.Verify("id1", null, "  folder  ", null);
                check(probe.Last.In["source"]?.GetValue<string>() == "folder" && !probe.Last.In.ContainsKey("root"), p + "verify folder source omits root");
                r = svc.Verify("id1", null, "installed:abc", null);
                check(probe.Last.In["source"]?.GetValue<string>() == "installed:abc" && probe.Last.In["root"]?.GetValue<string>() == home, p + "verify installed source adds root");
                r = svc.Verify("id1", null, "INSTALLED", null);
                check(probe.Last.In["root"]?.GetValue<string>() == home, p + "verify installed source is case insensitive");
                r = svc.Verify(NullText, "   ", null, "   ");
                check(probe.Last.In["id"]?.GetValue<string>() == "" && !probe.Last.In.ContainsKey("version")
                    && !probe.Last.In.ContainsKey("trust_path") && probe.Last.In["root"]?.GetValue<string>() == home, p + "verify null id");

                r = svc.Audit();
                check(r.Ok && probe.Last.Op == "package-audit-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "audit");

                r = svc.Install(NullText, NullText, null, null, false);
                check(r.Ok && probe.Last.Op == "package-install" && probe.Last.In["source"]?.GetValue<string>() == ""
                    && probe.Last.In["id"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("version") && !probe.Last.In.ContainsKey("trust_path")
                    && !probe.Last.In.ContainsKey("repo"), p + "install nulls");
                r = svc.Install("  src ", "  pkg ", "  1.0 ", "  trust ", true);
                check(probe.Last.In["source"]?.GetValue<string>() == "src" && probe.Last.In["id"]?.GetValue<string>() == "pkg"
                    && probe.Last.In["version"]?.GetValue<string>() == "1.0" && probe.Last.In["trust_path"]?.GetValue<string>() == "trust"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true, p + "install full");

                r = svc.Upgrade(NullText, NullText, null, null, false);
                check(r.Ok && probe.Last.Op == "package-upgrade" && probe.Last.In["id"]?.GetValue<string>() == ""
                    && probe.Last.In["source"]?.GetValue<string>() == "" && probe.Last.In["confirm"]?.GetValue<bool>() == false
                    && !probe.Last.In.ContainsKey("version") && !probe.Last.In.ContainsKey("trust_path"), p + "upgrade nulls");
                r = svc.Upgrade("  pkg ", "  src ", "  2.0 ", "  trust ", true);
                check(probe.Last.In["id"]?.GetValue<string>() == "pkg" && probe.Last.In["source"]?.GetValue<string>() == "src"
                    && probe.Last.In["version"]?.GetValue<string>() == "2.0" && probe.Last.In["trust_path"]?.GetValue<string>() == "trust"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true, p + "upgrade full");

                r = svc.Uninstall(NullText, null, false);
                check(r.Ok && probe.Last.Op == "package-uninstall" && probe.Last.In["id"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && !probe.Last.In.ContainsKey("version")
                    && !probe.Last.In.ContainsKey("ack_dependents"), p + "uninstall defaults");
                r = svc.Uninstall("  pkg ", "  1.0 ", true, true);
                check(probe.Last.In["id"]?.GetValue<string>() == "pkg" && probe.Last.In["version"]?.GetValue<string>() == "1.0"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["ack_dependents"]?.GetValue<bool>() == true, p + "uninstall full");
                r = svc.Uninstall("pkg", "   ", false, false);
                check(!probe.Last.In.ContainsKey("version") && !probe.Last.In.ContainsKey("ack_dependents"), p + "uninstall blank version and ack false omitted");

                using var repoProbe = new CoreWrapperProbe();
                var repoSvc = new PackageSourceService(repoProbe.Client, home, "  repo-x  ");
                repoSvc.Install("s", "p", null, null, true);
                var repoIn = repoProbe.Last.In;
                check(repoIn["repo"]?.GetValue<string>() == "repo-x", p + "repo trims into write request");
                check(repoIn["root"]?.GetValue<string>() == home && repoIn["confirm"]?.GetValue<bool>() == true, p + "repo write keeps root and confirm");
                repoSvc.SourceList("folder");
                check(!repoProbe.Last.In.ContainsKey("repo"), p + "read request does not carry repo");

                probe.Fail = true;
                var failed = svc.Install("s", "p", null, null, true);
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }

    private static void Provider(Action<bool, string> check)
    {
        const string p = "branch80.provider.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-provider");
            try
            {
                var svc = new ProviderService(probe.Client, home);
                check(svc.Root == home, p + "root explicit");
                check(new ProviderService(probe.Client).Root == HomePaths.DataHome(), p + "root default");
                var card = "{\"id\":\"pv1\",\"name\":\"local\"}";

                var r = svc.List();
                check(r.Ok && probe.Last.Op == "provider-card-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list");
                r = svc.Show("  pv1 ");
                check(r.Ok && probe.Last.Op == "provider-card-show" && probe.Last.In["provider_id"]?.GetValue<string>() == "pv1", p + "show trims");
                r = svc.Show(NullText);
                check(probe.Last.In["provider_id"]?.GetValue<string>() == "", p + "show null");

                r = svc.Validate();
                check(r.Ok && probe.Last.Op == "provider-card-validate" && probe.Last.In.Count == 1, p + "validate defaults");
                r = svc.Validate(card, "  pv1 ");
                check(probe.Last.In["card"]?["id"]?.GetValue<string>() == "pv1" && probe.Last.In["provider_id"]?.GetValue<string>() == "pv1", p + "validate card and id");
                r = svc.Validate("   ", "  pv2 ");
                check(!probe.Last.In.ContainsKey("card") && probe.Last.In["provider_id"]?.GetValue<string>() == "pv2", p + "validate blank card id only");
                r = svc.Validate("not-json", "   ");
                check(!probe.Last.In.ContainsKey("card") && !probe.Last.In.ContainsKey("provider_id") && probe.Last.In.Count == 1, p + "validate invalid card and blank id omitted");

                r = svc.SaveCard(card);
                check(r.Ok && probe.Last.Op == "provider-card-save" && probe.Last.In["card"]?["id"]?.GetValue<string>() == "pv1", p + "save card");
                r = svc.SaveCard("   ");
                check(!probe.Last.In.ContainsKey("card") && probe.Last.In.Count == 1, p + "save blank card omits card");
                r = svc.SaveCard("{bad");
                check(!probe.Last.In.ContainsKey("card"), p + "save invalid card omits card");

                r = svc.Plan("{\"need\":1}");
                check(r.Ok && probe.Last.Op == "route-plan" && probe.Last.In["needs"]?["need"]?.GetValue<int>() == 1, p + "plan valid");
                r = svc.Plan("   ");
                check(!probe.Last.In.ContainsKey("needs") && probe.Last.In.Count == 1, p + "plan blank omits needs");
                r = svc.Plan("{bad");
                check(!probe.Last.In.ContainsKey("needs"), p + "plan invalid omits needs");

                r = svc.PlanFromRequest("{\"request\":true}");
                check(r.Ok && probe.Last.Op == "route-plan" && probe.Last.In["request"]?["request"]?.GetValue<bool>() == true, p + "plan from request");
                r = svc.PlanFromRequest("   ");
                check(!probe.Last.In.ContainsKey("request") && probe.Last.In.Count == 1, p + "plan from blank request omits");
                r = svc.PlanFromRequest("{bad");
                check(!probe.Last.In.ContainsKey("request"), p + "plan from invalid request omits");

                r = svc.SavePlan("{\"need\":2}");
                check(r.Ok && probe.Last.Op == "route-save" && probe.Last.In["needs"]?["need"]?.GetValue<int>() == 2, p + "save plan");
                r = svc.SavePlan("   ");
                check(!probe.Last.In.ContainsKey("needs"), p + "save plan blank omits");
                r = svc.SavePlan("{bad");
                check(!probe.Last.In.ContainsKey("needs"), p + "save plan invalid omits");

                r = svc.ShowPlan("  rp1 ");
                check(r.Ok && probe.Last.Op == "route-show" && probe.Last.In["plan_id"]?.GetValue<string>() == "rp1", p + "show plan trims");
                r = svc.ShowPlan(NullText);
                check(probe.Last.In["plan_id"]?.GetValue<string>() == "", p + "show plan null");
                r = svc.ListPlans();
                check(r.Ok && probe.Last.Op == "route-list" && probe.Last.In["root"]?.GetValue<string>() == home, p + "list plans");

                r = svc.Verify();
                check(r.Ok && probe.Last.Op == "route-verify" && probe.Last.In.Count == 1, p + "verify defaults");
                r = svc.Verify("  rp1 ");
                check(probe.Last.In["plan_id"]?.GetValue<string>() == "rp1" && !probe.Last.In.ContainsKey("plan"), p + "verify plan id trimmed");
                r = svc.Verify("rp1", "{\"id\":\"rp2\"}");
                check(probe.Last.In["plan"]?["id"]?.GetValue<string>() == "rp2" && !probe.Last.In.ContainsKey("plan_id"), p + "verify inline plan wins");
                r = svc.Verify("   ", "{bad");
                check(!probe.Last.In.ContainsKey("plan") && !probe.Last.In.ContainsKey("plan_id") && probe.Last.In.Count == 1, p + "verify invalid inline and blank id omitted");
                r = svc.Verify("  rp1 ", "   ");
                check(probe.Last.In["plan_id"]?.GetValue<string>() == "rp1", p + "verify blank inline falls back to id");

                r = svc.AttachNeeds(NullText, null, null, "   ", false, NullText);
                check(r.Ok && probe.Last.Op == "provider-needs-attach" && probe.Last.In["target"]?.GetValue<string>() == ""
                    && probe.Last.In["confirm"]?.GetValue<bool>() == false && probe.Last.In["reason"]?.GetValue<string>() == ""
                    && probe.Last.In["by"]?.GetValue<string>() == "studio" && !probe.Last.In.ContainsKey("needs")
                    && !probe.Last.In.ContainsKey("task_id") && !probe.Last.In.ContainsKey("recipe_path"), p + "attach nulls");
                r = svc.AttachNeeds("  task ", "  tk1 ", "  rcp.json ", "{\"needs\":true}", true, "  why  ");
                check(probe.Last.In["target"]?.GetValue<string>() == "task" && probe.Last.In["task_id"]?.GetValue<string>() == "tk1"
                    && probe.Last.In["recipe_path"]?.GetValue<string>() == "rcp.json" && probe.Last.In["needs"]?["needs"]?.GetValue<bool>() == true
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true && probe.Last.In["reason"]?.GetValue<string>() == "  why  ", p + "attach full");
                r = svc.AttachNeeds("task", "   ", "   ", "{bad", true, "r");
                check(!probe.Last.In.ContainsKey("needs") && !probe.Last.In.ContainsKey("task_id") && !probe.Last.In.ContainsKey("recipe_path"), p + "attach invalid needs and blank targets omitted");

                probe.Fail = true;
                var failed = svc.AttachNeeds("task", null, null, card, true, "r");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}
