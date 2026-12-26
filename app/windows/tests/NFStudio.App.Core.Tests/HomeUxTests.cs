using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core.Tests;

/// <summary>UX P1-1：主页待办 / 首次 3 步导览 / 可清除的临时区试用样例 / settings 只出现一次。</summary>
internal static class HomeUxTests
{
    public static void Run(Action<bool, string> check)
    {
        var previousLanguage = Localization.Language;
        try
        {
            Localization.SetLanguage("zh-CN");
            Onboarding(check);
            Queue(check);
            Sample(check);
            Settings(check);
            CopyHasNoInternalTerms(check);
            Localization.SetLanguage("en-US");
            check(HomeCopy.Title() == "Home", "home en: title");
            check(HomeCopy.TourTitle(0).Contains("production order", StringComparison.Ordinal), "home en: tour title translated");
            check(HomeCopy.ActionNew() == "New production order", "home en: action translated");
            check(HomeCopy.SampleMarkdown().Contains("Trial sample", StringComparison.Ordinal), "home en: sample markdown translated");
        }
        catch (Exception ex)
        {
            check(false, "HomeUxTests crashed: " + ex.Message);
        }
        finally
        {
            Localization.SetLanguage(previousLanguage);
        }
    }

    private static bool HasInternalTerm(string value) =>
        value.Contains("V6-", StringComparison.OrdinalIgnoreCase)
        || value.Contains("nf-", StringComparison.OrdinalIgnoreCase)
        || value.Contains("digest", StringComparison.OrdinalIgnoreCase)
        || value.Contains("schema", StringComparison.OrdinalIgnoreCase);

    private static void CopyHasNoInternalTerms(Action<bool, string> check)
    {
        foreach (var text in new[]
                 {
                     HomeCopy.Title(), HomeCopy.HeroTitle(), HomeCopy.ActionNew(), HomeCopy.ActionContinue(),
                     HomeCopy.ActionImport(), HomeCopy.QueueTitle(), HomeCopy.QueueHint(), HomeCopy.TourWelcome(),
                     HomeCopy.TourTitle(0), HomeCopy.TourTitle(1), HomeCopy.TourTitle(2), HomeCopy.TourBody(0),
                     HomeCopy.TourBody(1), HomeCopy.TourBody(2), HomeCopy.TourNote(0), HomeCopy.TourNote(1),
                     HomeCopy.TourNote(2), HomeCopy.TourNext(), HomeCopy.TourFinish(), HomeCopy.TourSkip(),
                     HomeCopy.SampleTitle(), HomeCopy.SampleHint(), HomeCopy.SampleCreate(), HomeCopy.SampleClear(),
                     HomeCopy.ImportTitle(), HomeCopy.ImportHint(), HomeCopy.ImportAction(), HomeCopy.Browse(),
                 })
            check(!HasInternalTerm(text), "home copy has no internal term: " + text);
        check(HomeCopy.TourBody(0).Contains("只读预览", StringComparison.Ordinal), "home tour: sample preview is labelled read-only");
        check(HomeCopy.SampleHint().Contains("不是你的真实数据", StringComparison.Ordinal), "home sample: labelled not real data");
    }

    private static void Onboarding(Action<bool, string> check)
    {
        check(HomeOnboardingProgress.StepCount == 3, "home tour: exactly 3 steps");
        var progress = new HomeOnboardingProgress();
        check(progress.Index == 0 && !progress.IsFinished && !progress.HasPrevious && !progress.IsLastStep, "home tour: starts at step 1");
        var first = progress.Current;
        check(first.Number == 1 && first.Total == 3 && first.Eyebrow.Length > 0, "home tour: step 1 of 3 label");
        check(first.Title.Length > 0 && first.Body.Length > 0 && first.Note.Length > 0, "home tour: step copy present");
        check(first.PrimaryAction == HomeCopy.TourNext() && !first.IsLast, "home tour: step 1 continues");
        check(progress.Next() && progress.Index == 1 && progress.HasPrevious && !progress.IsLastStep, "home tour: step 2 reached");
        check(progress.Current.Number == 2 && progress.Current.Title != first.Title, "home tour: step 2 has its own idea");
        check(progress.Back() && progress.Index == 0, "home tour: back returns to step 1");
        check(!progress.Back() && progress.Index == 0, "home tour: back stops at first step");
        progress.Next();
        progress.Next();
        check(progress.Index == 2 && progress.IsLastStep, "home tour: step 3 is last");
        check(progress.Current.PrimaryAction == HomeCopy.TourFinish(), "home tour: last step finishes");
        check(!progress.Next() && progress.IsFinished, "home tour: finish closes tour");
        progress.Restart();
        check(progress.Index == 0 && !progress.IsFinished, "home tour: replay restarts at step 1");
        progress.Skip();
        check(progress.IsFinished && progress.Index == 0, "home tour: skip closes without walking");
    }

    private static OrderRowView Row(string id, string title, OrderState state, string nextAction, string updatedAt) =>
        new(OrderId.Parse(id), title, state, 1, nextAction, updatedAt, "", "/mem/" + id + ".json");

    private static void Queue(Action<bool, string> check)
    {
        var now = new DateTimeOffset(2026, 12, 24, 22, 0, 0, TimeSpan.Zero);
        var rows = new[]
        {
            Row("po_home-0001", "需要输入的单", OrderState.Draft, "bind_inputs", "2026-12-24T20:00:00Z"),
            Row("po_home-0002", "阻断的单", OrderState.Draft, "bogus_action", "2026-12-24T19:00:00Z"),
            Row("po_home-0003", "草稿单", OrderState.Draft, "release", "2026-12-24T21:00:00Z"),
            Row("po_home-0004", "运行中的单", OrderState.Released, "inspect_runs", "2026-12-24T18:00:00Z"),
            Row("po_home-0005", "已交付的单", OrderState.Closed, "archive", "2026-12-24T17:00:00Z"),
            Row("po_home-0006", "归档的单", OrderState.Archived, "none", "2026-12-24T16:00:00Z"),
        };
        var top = HomeQueue.Build(rows, 3, now);
        check(top.TotalCount == 6 && top.PendingCount == 4 && top.Items.Count == 3, "home queue: top 3 of all pending");
        check(top.MoreCount == 1 && top.HasMore, "home queue: more count reported");
        check(top.Items[0].Title == "阻断的单" && top.Items[0].Status == OrderListStatus.Blocked, "home queue: blocked first");
        check(top.Items[1].Title == "需要输入的单" && top.Items[1].Status == OrderListStatus.NeedsInput, "home queue: needs-input second");
        check(top.Items[2].Title == "草稿单" && top.Items[2].Status == OrderListStatus.Draft, "home queue: draft third");
        check(top.Items.All(i => i.AutomationName.Contains(i.Title, StringComparison.Ordinal)), "home queue: readable automation name");
        check(top.Items.All(i => i.ActionText.Length > 0 && i.StatusLabel.Length > 0 && i.Path.StartsWith("/mem/", StringComparison.Ordinal)), "home queue: row fields present");
        var all = HomeQueue.Build(rows, 10, now);
        check(all.Items.Count == 4 && !all.HasMore && all.MoreCount == 0, "home queue: delivered rows never listed");
        check(all.Items.All(i => i.Status is not (OrderListStatus.Closed or OrderListStatus.Archived)), "home queue: delivered excluded");
        check(all.Items.Any(i => i.Status == OrderListStatus.HasRuns), "home queue: running row kept when room");
        var empty = HomeQueue.Build(Array.Empty<OrderRowView>(), 3, now);
        check(empty.Items.Count == 0 && empty.PendingCount == 0 && empty.TotalCount == 0 && !empty.HasMore, "home queue: empty list");
        var deliveredOnly = HomeQueue.Build(new[] { rows[4], rows[5] }, 3, now);
        check(deliveredOnly.Items.Count == 0 && deliveredOnly.PendingCount == 0 && deliveredOnly.TotalCount == 2, "home queue: only delivered means nothing to do");
        check(HomeQueue.Priority(OrderListStatus.Blocked) < HomeQueue.Priority(OrderListStatus.HasRuns), "home queue: blocked beats running");
    }

    private static void Sample(Action<bool, string> check)
    {
        var baseDir = Path.Combine(AppContext.BaseDirectory, "nf-home-test-" + Guid.NewGuid().ToString("N"));
        var dataHome = Path.Combine(baseDir, "data-root");
        var sampleRoot = Path.Combine(baseDir, "trial-sample");
        Directory.CreateDirectory(dataHome);
        try
        {
            var area = new HomeSampleArea(sampleRoot, dataHome);
            check(!area.Exists, "home sample: starts absent");
            check(!area.Clear(), "home sample: clearing absent is a no-op");
            var path = area.Ensure();
            check(File.Exists(path) && File.Exists(area.MarkerPath) && area.Exists, "home sample: ensure writes sample and marker");
            check(path == area.SamplePath && area.SamplePath.StartsWith(sampleRoot, StringComparison.OrdinalIgnoreCase), "home sample: writes inside its own temp dir");
            check(HomeCopy.SampleMarker().Contains("不是真实数据", StringComparison.Ordinal), "home sample: marker labels not-real-data");
            check(File.ReadAllText(path).Contains("试用样例", StringComparison.Ordinal), "home sample: document labelled trial sample");
            check(area.IsSamplePath(path) && !area.IsSamplePath(Path.Combine(dataHome, "x.md")), "home sample: path ownership check");
            check(Directory.GetFileSystemEntries(dataHome).Length == 0, "home sample: never writes inside data root");
            check(area.Clear() && !area.Exists && !File.Exists(path) && !File.Exists(area.MarkerPath), "home sample: clear removes sample and marker");
            check(!area.Clear(), "home sample: clear is idempotent");
            var rejected = false;
            try { _ = new HomeSampleArea(dataHome, dataHome); } catch (InvalidOperationException) { rejected = true; }
            check(rejected, "home sample: rejects the data root as its root");
            rejected = false;
            try { _ = new HomeSampleArea(Path.Combine(dataHome, "nested"), dataHome); } catch (InvalidOperationException) { rejected = true; }
            check(rejected, "home sample: rejects a folder inside data root");
            var defaultRoot = Path.GetFullPath(HomeSampleArea.DefaultRoot());
            check(defaultRoot.StartsWith(Path.GetFullPath(Path.GetTempPath()), StringComparison.OrdinalIgnoreCase), "home sample: default root is the temp area");
            var fallbackHome = Path.Combine(baseDir, "data-root-2");
            Directory.CreateDirectory(fallbackHome);
            check(HomeSampleArea.CandidateRoots(fallbackHome).Count() >= 2, "home sample: fallback candidates exist outside the data root");
            var created = HomeSampleArea.TryCreateWritable(fallbackHome);
            check(created is not null, "home sample: writable fallback succeeds when temp is denied");
            if (created is not null)
            {
                check(created.Exists, "home sample: fallback writes a labelled sample");
                check(!DataRootPath.IsInside(fallbackHome, created.Root) && !string.Equals(created.Root, fallbackHome, StringComparison.OrdinalIgnoreCase), "home sample: fallback stays outside the data root");
                check(created.Clear() && !created.Exists, "home sample: fallback sample is clearable");
            }
        }
        finally
        {
            try { if (Directory.Exists(baseDir)) Directory.Delete(baseDir, true); } catch (IOException) { }
        }
    }

    private static void Settings(Action<bool, string> check)
    {
        var dir = Path.Combine(AppContext.BaseDirectory, "nf-home-settings-" + Guid.NewGuid().ToString("N"));
        var settingsPath = Path.Combine(dir, "settings.json");
        Directory.CreateDirectory(dir);
        try
        {
            AppSettings.ResetForTests(settingsPath);
            check(!AppSettings.HomeOnboardingDone, "home settings: onboarding not done on first run");
            AppSettings.RecordRecentPage("OrdersPage");
            AppSettings.CompleteHomeOnboarding();
            check(AppSettings.HomeOnboardingDone, "home settings: onboarding marked done");
            AppSettings.CompleteHomeOnboarding();
            var text = File.ReadAllText(settingsPath);
            check(text.Contains("\"HomeOnboardingDone\": true", StringComparison.Ordinal), "home settings: onboarding flag persisted in settings.json");
            check(text.Contains("OrdersPage", StringComparison.Ordinal), "home settings: recent pages still coexist");
            AppSettings.ResetForTests(settingsPath);
            check(AppSettings.HomeOnboardingDone, "home settings: onboarding stays done after reload");
            check(AppSettings.RecentPages.Contains("OrdersPage"), "home settings: recent pages survive reload");
            AppSettings.ResetForTests(Path.Combine(dir, "fresh.json"));
            check(!AppSettings.HomeOnboardingDone, "home settings: a fresh settings file starts onboarding again");
        }
        finally
        {
            try { Directory.Delete(dir, true); } catch (IOException) { }
            AppSettings.ResetForTests(Path.Combine(AppContext.BaseDirectory, "nf-home-settings-after-" + Guid.NewGuid().ToString("N") + ".json"));
        }
    }
}
