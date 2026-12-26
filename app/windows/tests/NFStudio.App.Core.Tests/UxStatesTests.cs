using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Core.Tests;

/// <summary>UX P0-5/P0-6：共享页面状态文案与生产单五段链 Stepper 的纯 Core 测试。</summary>
internal static class UxStatesTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            PageStateCopy(check);
            Batch2StateCopy(check);
            Chain(check);
            UxIllustrationTests.Run(check);
        }
        catch (Exception ex)
        {
            check(false, "UxStatesTests crashed: " + ex.Message);
        }
    }

    private static void PageStateCopy(Action<bool, string> check)
    {
        var loading = PageStates.OrderDetailLoading();
        check(loading.Kind == PageStateKind.Loading && loading.Headline.Contains("加载"), "p0-5: loading state copy");
        check(!loading.HasAction && loading.ActionLabel.Length == 0, "p0-5: loading has no dead CTA");
        var noPath = PageStates.OrderDetailNoPath();
        check(noPath.Kind == PageStateKind.Error && !noPath.HasAction, "p0-5: no-path error has no retry");
        var failed = PageStates.OrderDetailReadFailed("读取失败：不存在", "从备份恢复");
        check(failed.Kind == PageStateKind.Error && failed.HasAction && failed.Message.Contains("从备份恢复"), "p0-5: readable error carries fix + retry");
        var fallback = PageStates.OrderDetailReadFailed(null, null);
        check(fallback.Message.Contains("读取失败"), "p0-5: error falls back to a user-language message");
        check(fallback.ActionLabel == PageStates.RetryLabel, "p0-5: error retry label");
        var lib = PageStates.LibraryEmpty();
        check(lib.Kind == PageStateKind.Empty && lib.HasAction && lib.ActionAutomationName.Length > 0, "p0-5: empty state carries a CTA");
        check(PageStates.SearchInitial().HasAction && PageStates.SearchNoHits().HasAction, "p0-5: search empty states carry CTAs");
        var project = PageStates.ProjectUnreadable();
        check(project.Kind == PageStateKind.Error && project.ActionLabel == "回到资料库", "p0-5: custom error action");
        check(!project.HasAction || project.ActionAutomationName.Length > 0, "p0-5: error CTA has screen-reader name");
    }

    private static void Batch2StateCopy(Action<bool, string> check)
    {
        var empties = new[]
        {
            PageStates.RebuildNoEntries(), PageStates.InputLockNoInputs(), PageStates.InputLockNoDiff(),
            PageStates.RegressionNoCases(), PageStates.StaleAllFresh(), PageStates.StaleNoSavedReports(),
            PageStates.ConstraintNoViolations(), PageStates.ReflowNoIssues(), PageStates.InductionNoIssues(),
            PageStates.StartNoTemplates(), PageStates.StartNoSamples(), PageStates.SlotTasksNoIssues(),
            PageStates.DomainPackDraftsEmpty(),
        };
        foreach (var s in empties)
            check(s.Kind == PageStateKind.Empty && s.HasAction && s.ActionAutomationName.Length > 0,
                "p0-5b: empty state has a CTA: " + s.Headline);
        var loading = PageStates.DomainPackDraftsLoading();
        check(loading.Kind == PageStateKind.Loading && !loading.HasAction && loading.Headline.Contains("加载"),
            "p0-5b: drafts loading state has no dead CTA");
        var detail = "读取失败：目录不可读";
        var failed = PageStates.DomainPackDraftsFailed(detail);
        check(failed.Kind == PageStateKind.Error && failed.HasAction && failed.Message.Contains(detail) && failed.Message.Contains("怎么办"),
            "p0-5b: drafts failure keeps detail + fix");
        foreach (var err in new[]
        {
            PageStates.RebuildFailed(null), PageStates.InputLockFailed(detail), PageStates.InputLockDiffFailed(detail),
            PageStates.RegressionFailed(detail), PageStates.StaleCheckFailed(detail), PageStates.ConstraintEvalFailed(detail),
            PageStates.ReflowCheckFailed(detail), PageStates.InductionCheckFailed(detail), PageStates.StartLoadFailed(detail),
            PageStates.SlotTasksFailed(detail),
        })
            check(err.Kind == PageStateKind.Error && err.HasAction && err.Message.Length > 0,
                "p0-5b: failure state is actionable: " + err.Headline);
        foreach (var svc in new[]
        {
            PageStates.RebuildServiceUnavailable(null), PageStates.InputLockServiceUnavailable(null),
            PageStates.RegressionServiceUnavailable(null), PageStates.StaleServiceUnavailable(null),
            PageStates.ConstraintServiceUnavailable(null), PageStates.ReflowCoreNotReady(null),
            PageStates.InductionCoreNotReady(null), PageStates.StartServiceUnavailable(null),
            PageStates.SlotTasksServiceUnavailable(null), PageStates.DomainPackServiceUnavailable(null),
        })
            check(svc.Kind == PageStateKind.Error && svc.HasAction && svc.Headline.Contains("未就绪"),
                "p0-5b: service unavailable state: " + svc.Headline);
    }

    private static void Chain(Action<bool, string> check)
    {
        var draftSteps = OrderChainPresentation.Build(OrderDetailView.From(OrderTestData.View("draft"), "x"));
        check(draftSteps.Count == OrderChainPresentation.StepCount && OrderChainPresentation.StepCount == 5, "p0-6: five chain steps");
        check(string.Join(",", draftSteps.Select(s => s.Title)) == "输入,做法,运行,产物,交付", "p0-6: chain titles in user language");
        check(draftSteps[0].State == OrderChainStepState.Current && draftSteps[0].Glyph == "▶", "p0-6: draft starts at input");
        check(draftSteps.Skip(1).Take(3).All(s => s.State == OrderChainStepState.Pending), "p0-6: later steps stay pending");
        check(draftSteps[0].Summary.Contains("下一步：绑定输入"), "p0-6: current step says the next action");
        check(draftSteps.All(s => s.AutomationName.Contains("第 ") && s.StatusLabel.Length > 0), "p0-6: every step has a screen-reader name");

        var releaseSteps = OrderChainPresentation.Build(OrderDetailView.From(Full("draft"), "x"));
        check(releaseSteps[0].State == OrderChainStepState.Done && releaseSteps[1].State == OrderChainStepState.Done, "p0-6: input and recipe done");
        check(releaseSteps[2].State == OrderChainStepState.Current && releaseSteps[2].Summary.Contains("下一步：释放"), "p0-6: draft moves to deliver when ready to release");

        var releasedView = OrderDetailView.From(Full("released"), "x", "cd", "latest-run-1");
        var releasedSteps = OrderChainPresentation.Build(releasedView);
        check(releasedSteps.Count(s => s.State == OrderChainStepState.Current) == 1 && releasedSteps[3].State == OrderChainStepState.Current, "p0-6: released order with runs inspects outputs");
        check(releasedSteps[4].State == OrderChainStepState.Unknown, "p0-6: release is not delivery");
        check(OrderChainPresentation.HasNextStep(releasedView) && OrderChainPresentation.PrimaryActionText(releasedView) == "继续：检查运行", "p0-6: primary action is user language");

        var errorView = OrderDetailView.From(Full("draft"), "x");
        var withError = errorView with { LastError = new OrderErrorView("NF-X-001", "写盘失败", "检查磁盘空间后重试", "2026-12-24T00:00:00Z") };
        var errorSteps = OrderChainPresentation.Build(withError);
        check(errorSteps[2].State == OrderChainStepState.Attention && errorSteps[2].Glyph == "⚠", "p0-6: failure marks the current step");
        check(errorSteps[2].Summary.Contains("上次失败") && errorSteps[2].Summary.Contains("检查磁盘空间"), "p0-6: failure summary carries the fix");

        var archivedView = OrderDetailView.From(Full("archived"), "x", "cd", "latest-run-1");
        var archivedSteps = OrderChainPresentation.Build(archivedView);
        check(archivedSteps[4].State == OrderChainStepState.Unknown && OrderChainPresentation.FindCurrent(archivedView) is null, "p0-6: archive does not imply delivery or require input");
        check(!OrderChainPresentation.HasNextStep(archivedView), "p0-6: archived order has no primary CTA");
    }

    private static OrderView Full(string state) => OrderTestData.View(state, o =>
    {
        if (state != "draft") o["release_digest"] = new string('d', 64);
        o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = "file:///a.md", ["digest"] = new string('a', 64), ["kind"] = "file" } };
        o["recipe"] = new JsonObject { ["id"] = "rc_1", ["version"] = "1.0.0", ["digest"] = new string('b', 64) };
        o["targets"] = new JsonArray { new JsonObject { ["form"] = "longform", ["format"] = "docx", ["profile"] = "default", ["required"] = true } };
        o["gates"] = new JsonArray { new JsonObject { ["id"] = "preflight", ["mode"] = "block" } };
        o["runs"] = new JsonArray { new JsonObject { ["run_id"] = "0123456789abcdef", ["revision"] = 1, ["run_dir"] = "runs/po_test-0001/run-1" } };
    });
}
