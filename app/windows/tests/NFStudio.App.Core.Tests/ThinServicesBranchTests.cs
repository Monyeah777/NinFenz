using System;
using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Tests;

/// <summary>W0 branch coverage：薄控制面服务的参数校验/可选字段分支（只经 CoreWrapperProbe，不落盘）。</summary>
internal static class ThinServicesBranchTests
{
    public static void Run(Action<bool, string> check)
    {
        const string p = "thin.services.";
        var home = CoreTestSupport.NewHome("w0-thin");
        try
        {
            using var probe = new CoreWrapperProbe();
            var cs = new ConsistencyService(probe.Client, home);
            check(cs.PolicyList().Ok, p + "cons.policylist");
            check(cs.PolicyShow(CoreWrapperProbe.NullText).Ok && probe.Last.In["id"]?.ToString() == "", p + "cons.policyshow.null");
            check(cs.PolicyShow("  p1 ").Ok && probe.Last.In["id"]?.ToString() == "p1", p + "cons.policyshow.trim");
            check(cs.PolicyValidate(new JsonObject()).Ok, p + "cons.policyvalidate");
            check(cs.PolicySave(new JsonObject()).Ok && probe.Last.In["replace"] is null, p + "cons.policysave.defaults");
            check(cs.PolicySave(new JsonObject(), true, true, "  at  ", "  by  ").Ok, p + "cons.policysave.full");
            check(cs.Check(CoreWrapperProbe.NullText).Ok && probe.Last.In["artifacts"] is null, p + "cons.check.policyonly");
            check(cs.Check(" p1 ", " d1 ", " q1 ").Ok, p + "cons.check.both");
            check(cs.Check("p1", null, "q1").Ok, p + "cons.check.qa");
            check(cs.Check("p1", "d1", null).Ok, p + "cons.check.deck");
            check(cs.ReportList().Ok, p + "cons.reportlist");
            check(cs.ReportShow(CoreWrapperProbe.NullText).Ok && probe.Last.In["id"]?.ToString() == "", p + "cons.reportshow.null");
            check(cs.ReportShow(" r1 ").Ok && probe.Last.In["id"]?.ToString() == "r1", p + "cons.reportshow.trim");
            check(cs.ReportVerify(CoreWrapperProbe.NullText).Ok, p + "cons.reportverify.null");
            check(cs.ReportVerify(" r1 ").Ok && probe.Last.In["id"]?.ToString() == "r1", p + "cons.reportverify.trim");
            check(cs.ReportVerifyValue(new JsonObject()).Ok, p + "cons.reportverifyvalue");
            check(cs.ReportSave(new JsonObject()).Ok, p + "cons.reportsave.defaults");
            check(cs.ReportSave(new JsonObject(), true, " at ", " by ").Ok, p + "cons.reportsave.full");

            var lm = new LocalModelService(probe.Client, home);
            check(lm.List().Ok, p + "lm.list");
            check(lm.Show(CoreWrapperProbe.NullText).Ok && probe.Last.In["provider_id"]?.ToString() == "", p + "lm.show.null");
            check(lm.Show(" p1 ").Ok && probe.Last.In["provider_id"]?.ToString() == "p1", p + "lm.show.trim");
            check(lm.SaveConfig(CoreWrapperProbe.NullText, false, CoreWrapperProbe.NullText).Ok && probe.Last.In["config"] is null, p + "lm.save.null");
            check(lm.SaveConfig("   ", true, "why").Ok && probe.Last.In["config"] is null, p + "lm.save.blank");
            check(lm.SaveConfig("{\"id\":\"p1\"}", true, "why").Ok && probe.Last.In["config"] is not null, p + "lm.save.valid");
            check(lm.SaveConfig("{bad", true, "why").Ok && probe.Last.In["config"] is null, p + "lm.save.badjson");
            check(lm.Check(CoreWrapperProbe.NullText).Ok, p + "lm.check.null");
            check(lm.Check(" p1 ").Ok && probe.Last.In["provider_id"]?.ToString() == "p1", p + "lm.check.trim");
            check(lm.Run(CoreWrapperProbe.NullText, CoreWrapperProbe.NullText, CoreWrapperProbe.NullText, false, CoreWrapperProbe.NullText).Ok, p + "lm.run.null");
            check(lm.Run(" p1 ", " t1 ", " c1 ", true, "why").Ok && probe.Last.In["provider_id"]?.ToString() == "p1", p + "lm.run.full");
            check(lm.ShowRun("  ").Ok, p + "lm.showrun");
            check(lm.ShowRun(" r1 ").Ok && probe.Last.In["run_id"]?.ToString() == "r1", p + "lm.showrun.trim");
            check(lm.ListRuns().Ok, p + "lm.listruns");
            check(lm.Verify("  ").Ok, p + "lm.verify.blank");
            check(lm.Verify(" r1 ").Ok && probe.Last.In["run_id"]?.ToString() == "r1", p + "lm.verify.trim");

            var ds = new DataStaleService(probe.Client, home);
            check(ds.Check().Ok, p + "stale.check.null");
            check(ds.Check(new string[0]).Ok, p + "stale.check.empty");
            check(ds.Check(new[] { "", "   " }).Ok, p + "stale.check.blank");
            check(ds.Check(new[] { " o1 ", "", "o2" }).Ok, p + "stale.check.values");
            check(ds.Preflight().Ok && ds.Preflight(new[] { "o1" }).Ok, p + "stale.preflight");
            check(ds.Show().Ok && ds.Show("  ").Ok && ds.Show(" id ").Ok, p + "stale.show");
            check(ds.Recompute(false).Ok, p + "stale.recompute.defaults");
            check(ds.Recompute(true, new[] { "o1" }, " at ", " by ", " digest ").Ok, p + "stale.recompute.full");
            check(ds.Recompute(true, null, null, null, null).Ok, p + "stale.recompute.nulls");
            check(ds.Ignore(CoreWrapperProbe.NullText, null, false).Ok, p + "stale.ignore.nulls");
            check(ds.Ignore(" me ", " note ", true, new[] { "o1" }, " at ").Ok, p + "stale.ignore.full");
            check(ds.Ignore("  ", "", true).Ok, p + "stale.ignore.blank");

            var es = new EnvironmentService(probe.Client, home);
            check(es.Capture().Ok, p + "env.capture.defaults");
            check(es.Capture(" en-US ", " UTC ", 10).Ok, p + "env.capture.full");
            check(es.Capture("", "", 0).Ok, p + "env.capture.zero");
            check(es.Capture(null, null, 2001).Ok, p + "env.capture.big");
            check(es.Capture("x", null, 1).Ok, p + "env.capture.one");
            check(es.Diff(new JsonObject(), new JsonObject()).Ok, p + "env.diff");
            check(es.Show(CoreWrapperProbe.NullText).Ok && es.Show(" env ").Ok, p + "env.show");
            check(es.List().Ok, p + "env.list");
            check(es.Save(new JsonObject(), false, CoreWrapperProbe.NullText).Ok, p + "env.save.defaults");
            check(es.Save(new JsonObject(), true, " why ").Ok, p + "env.save.full");
            check(es.Rebuild(CoreWrapperProbe.NullText).Ok, p + "env.rebuild.null");
            check(es.Rebuild(" o1 ", " en ", " UTC ", true, " run ").Ok, p + "env.rebuild.full");
            check(es.Rebuild("o1", null, null, false, null).Ok, p + "env.rebuild.optional-nulls");

            var wb = new WorkspaceBundleService(probe.Client, home);
            check(wb.Export(CoreWrapperProbe.NullText, CoreWrapperProbe.NullText, CoreWrapperProbe.NullText, CoreWrapperProbe.NullText, false, CoreWrapperProbe.NullText, "  ").Ok, p + "bundle.export.defaults");
            check(wb.Export(" o1 ", " out.zip ", " p1 ", " proj ", true, " why ", " me ").Ok, p + "bundle.export.full");
            check(wb.Import(CoreWrapperProbe.NullText, false, CoreWrapperProbe.NullText, "  ").Ok, p + "bundle.import.defaults");
            check(wb.Import(" in.zip ", true, " why ", " me ").Ok, p + "bundle.import.full");
            check(wb.VerifyZip(CoreWrapperProbe.NullText).Ok && wb.VerifyZip(" z ").Ok, p + "bundle.verifyzip");
            check(wb.VerifyImported(CoreWrapperProbe.NullText).Ok && wb.VerifyImported(" b ").Ok, p + "bundle.verifyimported");
            check(wb.ShowZip(CoreWrapperProbe.NullText).Ok && wb.ShowZip(" z ").Ok, p + "bundle.showzip");
            check(wb.ShowImported(CoreWrapperProbe.NullText).Ok && wb.ShowImported(" b ").Ok, p + "bundle.showimported");
            check(wb.List().Ok, p + "bundle.list");
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
        finally { CoreTestSupport.TryDelete(home); }
    }
}