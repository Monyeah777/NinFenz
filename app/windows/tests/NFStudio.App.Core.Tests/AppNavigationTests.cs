using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>P0-2 导航索引纯逻辑单测：8 个一级入口、77 个专家工具页、最近优先与中英文搜索。</summary>
internal static class AppNavigationTests
{
    public static void Run(Action<bool, string> check)
    {
        var previousLanguage = Localization.Language;
        try
        {
            Localization.SetLanguage("zh-CN");
            check(AppNavigation.Primary.Count == 8, "nav: primary entries == 8");
            check(AppNavigation.Primary[0].Id == "home", "nav: home is first primary");
            check(AppNavigation.Primary.Any(p => p.Id == AppNavigation.ExpertWorkbenchId), "nav: expert workbench is one of 8");
            var expertEntries = AppNavigation.All.Where(i => i.Id.StartsWith("expert.", StringComparison.Ordinal) && i.Id != AppNavigation.ExpertWorkbenchId).ToList();
            check(expertEntries.Count == 77, "nav: 77 expert destinations indexed");
            check(expertEntries.Count(i => i.PageKey.Length > 0) == 76, "nav: 76 expert pages + 1 new-window action");
            check(AppNavigation.All.Any(i => i.Id == "expert.AssemblyViewPage" && i.PageKey == "AssemblyViewPage"), "nav: assembly view in expert index");
            check(AppNavigation.TitleForPageKey("OrdersPage") == "生产单", "nav: page title resolves primary");
            check(AppNavigation.TitleForPageKey("OrderDetailPage") == "生产单详情", "nav: detail page title");
            var recent = new[] { "AssemblyViewPage", "ImportPage" };
            var empty = AppNavigation.Search("", AppNavigation.All, recent, 12);
            check(empty.Count >= 8, "nav: empty query shows recent + primary");
            check(empty[0].Item.PageKey == "AssemblyViewPage" && empty[0].Recent, "nav: most recent first");
            check(empty[1].Item.PageKey == "ImportPage", "nav: second recent");
            check(empty.Count(h => h.Item.Id == "home") == 1, "nav: recent import dedups home");
            var byZh = AppNavigation.Search("生产单", AppNavigation.All, recent, 12);
            check(byZh.Count > 0 && byZh[0].Item.Id == "orders", "nav: zh title hit ranks primary orders first");
            var byEn = AppNavigation.Search("orders", AppNavigation.All, recent, 12);
            check(byEn.Count > 0 && byEn[0].Item.Id == "orders", "nav: en title hit works");
            var byAction = AppNavigation.Search("装配视图", AppNavigation.All, Array.Empty<string>(), 12);
            check(byAction.Any(h => h.Item.Id == "expert.AssemblyViewPage"), "nav: expert tool is searchable");
            var byKeyword = AppNavigation.Search("审计", AppNavigation.All, Array.Empty<string>(), 12);
            check(byKeyword.Any(h => h.Item.Id == "settings"), "nav: keyword search finds settings");
            var none = AppNavigation.Search("zzzz-not-a-thing", AppNavigation.All, recent, 12);
            check(none.Count == 0, "nav: unknown query returns none");
            var tokens = AppNavigation.Search("生产单 新建", AppNavigation.All, Array.Empty<string>(), 12);
            check(tokens.Count > 0 && tokens[0].Item.Id == "orders", "nav: multi token AND query");
            Localization.SetLanguage("en-US");
            check(AppNavigation.DisplayTitle(AppNavigation.Primary[1]) == "Orders", "nav: english display title");
            check(AppNavigation.Search("orders", AppNavigation.All, Array.Empty<string>(), 12).Count > 0, "nav: english search works in en mode");
        }
        catch (Exception ex)
        {
            check(false, "AppNavigationTests crashed: " + ex.Message);
        }
        finally
        {
            Localization.SetLanguage(previousLanguage);
        }
    }
}
