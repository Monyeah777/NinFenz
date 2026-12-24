using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Sharing;

namespace NFStudio.App.Core.Tests;

/// <summary>UX P2-4：截图模式的纯文本脱敏、页面白名单、settings 持久化与列表 ShareSafe 派生。</summary>
internal static class ScreenshotModeTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            Text(check);
            Policy(check);
            Settings(check);
            OrderList(check);
        }
        catch (Exception ex)
        {
            check(false, "ScreenshotModeTests crashed: " + ex.Message);
        }
        finally
        {
            AppSettings.ResetForTests(Path.Combine(AppContext.BaseDirectory, "nf-screenshot-after-" + Guid.NewGuid().ToString("N") + ".json"));
        }
    }

    private static void Text(Action<bool, string> check)
    {
        check(ShareSafeText.Sanitize(null) == "", "share text: null becomes empty");
        check(ShareSafeText.Sanitize("") == "", "share text: empty stays empty");
        var plain = "下一步：绑定输入 · 3/5 · 已保存 · 2026-12-25 12:30";
        check(ShareSafeText.Sanitize(plain) == plain, "share text: ordinary copy untouched");
        check(!ShareSafeText.ContainsInternal(plain), "share text: ordinary copy has no internal tokens");
        var raw = "V6-62 · nf-assembly-view/1 · nf://order/po_alpha-0001 · digest=abc123 · NF-E-005 · ABI 1.2.3 · D:\\Users\\alice\\data.json";
        var cleaned = ShareSafeText.Sanitize(raw);
        foreach (var token in new[] { "V6-62", "nf-assembly-view", "nf://", "po_alpha", "digest=", "abc123", "NF-E-005", "ABI 1.2.3", "alice" })
            check(!cleaned.Contains(token, StringComparison.OrdinalIgnoreCase), "share text: masks " + token);
        check(cleaned.Contains(ShareSafeText.Hidden, StringComparison.Ordinal), "share text: placeholder present");
        check(ShareSafeText.Sanitize(cleaned) == cleaned, "share text: sanitize is idempotent");
        check(ShareSafeText.ContainsInternal(raw), "share text: detector sees internal tokens");
        var hex = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
        var digestText = ShareSafeText.Sanitize("sha256:" + hex);
        check(!digestText.Contains(hex, StringComparison.OrdinalIgnoreCase), "share text: 64-hex digest masked");
        check(!ShareSafeText.ContainsInternal(digestText), "share text: sanitized digest is clean");
    }

    private static void Policy(Action<bool, string> check)
    {
        check(ScreenshotPolicy.IsShareSafe("ImportPage"), "share policy: home is share-safe");
        check(ScreenshotPolicy.IsShareSafe("OrdersPage"), "share policy: orders is share-safe");
        check(ScreenshotPolicy.IsShareSafe("EditorPage"), "share policy: editor is share-safe");
        check(!ScreenshotPolicy.IsShareSafe("SettingsPage"), "share policy: settings with core path/ABI is masked");
        check(!ScreenshotPolicy.IsShareSafe("AssemblyViewPage"), "share policy: evidence page is masked");
        check(!ScreenshotPolicy.IsShareSafe("OrderDetailPage"), "share policy: order detail is masked");
        check(!ScreenshotPolicy.IsShareSafe("UnknownNewPage"), "share policy: unknown page fails closed");
        check(!ScreenshotPolicy.IsShareSafe("") && !ScreenshotPolicy.IsShareSafe(null), "share policy: empty page key is masked");
        check(ScreenshotPolicy.ShareSafePageKeys.Count >= 6 && ScreenshotPolicy.ShareSafePageKeys.Distinct().Count() == ScreenshotPolicy.ShareSafePageKeys.Count, "share policy: whitelist is a deduplicated set");
        check(ScreenshotPolicy.ShareSafePageKeys.All(k => ScreenshotPolicy.IsShareSafe(k)), "share policy: whitelist entries resolve");
    }

    private static void Settings(Action<bool, string> check)
    {
        var dir = Path.Combine(AppContext.BaseDirectory, "nf-screenshot-settings-" + Guid.NewGuid().ToString("N"));
        var path = Path.Combine(dir, "settings.json");
        Directory.CreateDirectory(dir);
        var fired = 0;
        Action onChanged = () => fired++;
        try
        {
            AppSettings.ResetForTests(path);
            check(!AppSettings.ScreenshotMode, "share settings: default off");
            AppSettings.Changed += onChanged;
            AppSettings.SetScreenshotMode(true);
            check(AppSettings.ScreenshotMode && fired == 1, "share settings: on fires Changed once");
            AppSettings.SetScreenshotMode(true);
            check(fired == 1, "share settings: same value does not re-fire");
            AppSettings.SetShowAuditSurface(true);
            check(AppSettings.ShowAuditSurface && fired == 2, "share settings: audit surface still updates");
            AppSettings.RecordRecentPage("OrdersPage");
            AppSettings.CompleteHomeOnboarding();
            check(fired == 2, "share settings: recent/onboarding do not re-fire Changed");
            var json = File.ReadAllText(path);
            check(json.Contains("\"ScreenshotMode\": true", StringComparison.Ordinal), "share settings: persisted as settings.json key");
            AppSettings.Changed -= onChanged;
            AppSettings.ResetForTests(path);
            check(AppSettings.ScreenshotMode, "share settings: survives reload");
            check(AppSettings.ShowAuditSurface && AppSettings.RecentPages.Contains("OrdersPage") && AppSettings.HomeOnboardingDone, "share settings: other preferences intact");
            AppSettings.ToggleScreenshotMode();
            check(!AppSettings.ScreenshotMode, "share settings: toggle turns off");
            File.WriteAllText(path, "{bad");
            AppSettings.ResetForTests(path);
            check(!AppSettings.ScreenshotMode && !AppSettings.ShowAuditSurface, "share settings: corrupt file fails closed to off");
            AppSettings.ResetForTests(Path.Combine(dir, "fresh.json"));
            check(!AppSettings.ScreenshotMode, "share settings: fresh path starts off");
        }
        finally
        {
            AppSettings.Changed -= onChanged;
            AppSettings.ResetForTests(Path.Combine(AppContext.BaseDirectory, "nf-screenshot-after-" + Guid.NewGuid().ToString("N") + ".json"));
            try { Directory.Delete(dir, true); } catch (IOException) { }
        }
    }

    private static void OrderList(Action<bool, string> check)
    {
        var now = new DateTimeOffset(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
        static OrderRowView Row(string id, string title, OrderState state, string next) =>
            new(OrderId.Parse(id), title, state, 3, next, "2026-12-24T20:00:00Z", "", "/mem/" + id + ".json");
        var rows = new[]
        {
            Row("po_alpha-0001", "Alpha 标准说明书", OrderState.Draft, "bind_inputs"),
            Row("po_beta-0002", "Beta 交付包", OrderState.Closed, "archive"),
            Row("po_gamma-0003", "Gamma 归档单", OrderState.Archived, "none"),
        };
        var fake = new FakeOrdersService { ListResult = new OrderListSnapshot(rows, Array.Empty<OrderIssueView>()) };
        var vm = new OrderListViewModel(fake, () => now);
        vm.Refresh();
        var normal = vm.DisplayRows.First(r => r.Id == "po_alpha-0001");
        check(normal.Subtitle.Contains("· r3", StringComparison.Ordinal), "share list: normal card keeps revision");
        check(normal.AddressText == "nf://order/po_alpha-0001", "share list: normal card keeps address");
        check(vm.DisplayRows.Any(r => r.ActionText == "查看证据"), "share list: normal delivered action remains");
        vm.SetShareSafe(true);
        check(vm.ShareSafe && vm.Rows.Count == 3 && vm.TotalCount == 3, "share list: snapshot rows kept");
        var safe = vm.DisplayRows.First(r => r.Id == "po_alpha-0001");
        check(!safe.Subtitle.Contains("r3", StringComparison.Ordinal) && safe.Subtitle.Contains("绑定输入", StringComparison.Ordinal), "share list: revision dropped, human next step kept");
        check(safe.AddressText.Length == 0 && safe.ActionText == "继续 →", "share list: address dropped, plain action kept");
        check(vm.DisplayRows.All(r => r.ActionText != "查看证据" && r.AddressText.Length == 0), "share list: no evidence action or object address");
        check(!ShareSafeText.ContainsInternal(safe.AutomationName), "share list: screen-reader name is clean");
        check(vm.DisplayRows.First(r => r.Id == "po_beta-0002").ActionText == "打开", "share list: delivered action is neutral");
        check(vm.DisplayRows.First(r => r.Id == "po_gamma-0003").Subtitle == "已归档", "share list: archived revision dropped");
        vm.SetSearch("Alpha");
        vm.SetFilter(1);
        check(vm.VisibleCount == 1 && vm.DisplayRows[0].Id == "po_alpha-0001", "share list: search and filter still work");
        vm.ClearFilters();
        vm.SetShareSafe(false);
        check(vm.DisplayRows.First(r => r.Id == "po_alpha-0001").Subtitle.Contains("· r3", StringComparison.Ordinal), "share list: off restores revision");
        check(vm.DisplayRows.First(r => r.Id == "po_beta-0002").ActionText == "查看证据", "share list: off restores evidence action");
    }
}

