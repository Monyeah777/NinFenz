using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Sharing;
using Windows.System;

namespace NFStudio.App;

/// <summary>
/// P0-2 导航壳层（partial）：8 个一级入口 + 最近访问 + 专家工作台（旧 77 按钮）+ ⌘K 全局搜索。
/// 旧按钮与处理器全部留在 MainWindow.xaml / MainWindow.xaml.cs 原处（合同与 i18n 基线不动）。
/// </summary>
public sealed partial class MainWindow
{
    private IReadOnlyList<NavItem> _navItems = Array.Empty<NavItem>();
    private readonly List<PaletteRow> _paletteRows = new();
    private Control? _overlayOpener;
    private (int Start, int Length)? _overlayRange;
    private string _searchQuery = "";
    private bool _pickedResult;
    private string _targetPath = "";

    private sealed class PaletteRow
    {
        public PaletteRow(NavHit hit) { Hit = hit; }
        public NavHit Hit { get; }
        public override string ToString()
        {
            var recent = Hit.Recent ? UxText.Get("UxCode_MainWindow_PaletteRecentPrefix") : "";
            var area = Hit.Item.Area;
            var verb = Hit.Item.PageKey == nameof(Pages.OrderDetailPage) && AppSettings.RecentOrderPath != null
                ? UxText.Get("UxCode_Polish_OpenObject") : Hit.Item.Id == "expert.newWindow"
                ? UxText.Get("UxCode_Polish_New") : UxText.Get("UxCode_Polish_Go");
            return verb + " " + recent + AppNavigation.DisplayTitle(Hit.Item) + "   ·   " + area;
        }
    }

    private void BuildNavigationShell()
    {
        _navItems = AppNavigation.All;
        PrimaryNavPanel.Children.Clear();
        foreach (var item in AppNavigation.Primary)
        {
            var button = new Button
            {
                Content = AppNavigation.DisplayTitle(item),
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Left,
                Tag = item.Id,
            };
            AutomationProperties.SetName(button, AppNavigation.DisplayTitle(item));
            button.Click += (_, _) => ActivateDestination(item);
            PrimaryNavPanel.Children.Add(button);
        }
        ApplyShellLanguage();
        ContentFrame.Navigated += OnContentFrameNavigated;
        RenderRecent();
    }

    private void ApplyShellLanguage()
    {
        InitializeReview();
        RecentHeaderText.Text = UxText.Get("UxCode_MainWindow_ShellRecent");
        GlobalSearchHint.Content = UxText.Get("UxCode_MainWindow_ShellSearchHint");
        ExpertWorkbenchToggle.Content = UxText.Get("UxCode_MainWindow_ShellExpertWorkbench");
        ExpertWorkbenchTitle.Text = UxText.Get("UxCode_MainWindow_ShellExpertWorkbench");
        ExpertWorkbenchHint.Text = UxText.Get("UxCode_MainWindow_ShellExpertHint");
        ExpertFilterBox.PlaceholderText = UxText.Get("UxCode_MainWindow_ShellExpertFilter");
        ExpertCloseButton.Content = UxText.Get("UxCode_MainWindow_ShellExpertClose");
        GlobalSearchTitle.Text = UxText.Get("UxCode_MainWindow_ShellSearchTitle");
        GlobalSearchBox.PlaceholderText = UxText.Get("UxCode_MainWindow_ShellSearchPlaceholder");
        GlobalSearchFooter.Text = UxText.Get("UxCode_MainWindow_ShellSearchFooter");
    }

    private void OnContentFrameNavigated(object sender, NavigationEventArgs e)
    {
        ResetReview();
        if (e.SourcePageType is not null)
        {
            AppSettings.RecordRecentPage(e.SourcePageType.Name);
            if (string.Equals(e.SourcePageType.Name, "OrderDetailPage", StringComparison.Ordinal)
                && e.Parameter is string orderPath && orderPath.Length > 0)
                AppSettings.RecordRecentOrderPath(orderPath);
            _targetPath = e.Parameter as string ?? "";
            RenderRecent();
            UpdateShellContext(e.SourcePageType.Name);
            OnShellPageChanged(e.SourcePageType.Name);
            ApplyScreenshotMode();
            ScheduleAppearanceRefresh();
        }
        CloseOverlays();
    }

    private void RenderRecent()
    {
        if (RecentPanel is null) return;
        RecentPanel.Children.Clear();
        var recent = AppSettings.RecentPages;
        if (recent.Count == 0)
        {
            RecentPanel.Children.Add(new TextBlock
            {
                Text = UxText.Get("UxCode_MainWindow_ShellRecentEmpty"),
                FontSize = 12,
                TextWrapping = TextWrapping.Wrap,
            });
            return;
        }
        foreach (var pageKey in recent.Take(6))
        {
            if (AppSettings.ScreenshotMode && !ScreenshotPolicy.IsShareSafe(pageKey)) continue;
            var title = AppNavigation.TitleForPageKey(pageKey);
            if (string.Equals(pageKey, nameof(Pages.OrderDetailPage), StringComparison.Ordinal)
                && AppSettings.RecentOrderTitle is { Length: > 0 } recentOrderTitle)
                title = AppSettings.ScreenshotMode ? title : UxText.Get("UxCode_Polish_OpenObject") + " " + recentOrderTitle;
            var link = new HyperlinkButton
            {
                Content = title,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Left,
                Tag = pageKey,
            };
            AutomationProperties.SetName(link, title);
            link.Click += (_, _) => NavigateToPage(pageKey);
            RecentPanel.Children.Add(link);
        }
    }

    private void NavigateToPage(string pageKey)
    {
        if (string.IsNullOrWhiteSpace(pageKey)) return;
        if (string.Equals(pageKey, nameof(Pages.OrderDetailPage), StringComparison.Ordinal))
        {
            // P5: shell Recent links must not reopen OrderDetailPage with an empty path.
            if (AppSettings.RecentOrderPath is { Length: > 0 } recentOrderPath
                && (System.IO.File.Exists(recentOrderPath) || System.IO.Directory.Exists(recentOrderPath)))
                ContentFrame.Navigate(typeof(Pages.OrderDetailPage), recentOrderPath);
            else
            {
                ContentFrame.Navigate(typeof(Pages.OrdersPage), _svc);
                if (!AppSettings.ScreenshotMode) ActionStatusText.Text = UxText.Get("UxCode_Polish_OrderUnavailable");
            }
            return;
        }
        var pageType = typeof(MainWindow).Assembly.GetType("NFStudio.App.Pages." + pageKey, throwOnError: false);
        if (pageType is null || !typeof(Page).IsAssignableFrom(pageType)) return;
        ContentFrame.Navigate(pageType, _svc);
    }

    private void ActivateDestination(NavItem item)
    {
        if (item.Id == AppNavigation.ExpertWorkbenchId) { OpenExpertWorkbench(); return; }
        if (item.Id == "expert.newWindow") { App.OpenWindow(); CloseOverlays(); return; }
        NavigateToPage(item.PageKey);
    }

    private void OnExpertWorkbenchClick(object sender, RoutedEventArgs e) => OpenExpertWorkbench();

    private void CloseOverlays()
    {
        RememberOverlayRevealForResume();
        FinishOverlayReveal();
        ExpertWorkbenchPanel.Visibility = Visibility.Collapsed;
        CommandSearchOverlay.Visibility = Visibility.Collapsed;
        HelpOverlay.Visibility = Visibility.Collapsed;
        CloseNavDrawer();
        _overlayOpener = null;
    }

    private void CloseOverlays(bool restoreFocus)
    {
        var wasOpen = ExpertWorkbenchPanel.Visibility == Visibility.Visible || CommandSearchOverlay.Visibility == Visibility.Visible || HelpOverlay.Visibility == Visibility.Visible;
        RememberOverlayRevealForResume();
        FinishOverlayReveal();
        ExpertWorkbenchPanel.Visibility = Visibility.Collapsed;
        CommandSearchOverlay.Visibility = Visibility.Collapsed;
        HelpOverlay.Visibility = Visibility.Collapsed;
        CloseNavDrawer();
        var opener = _overlayOpener;
        _overlayOpener = null;
        if (wasOpen && restoreFocus)
        {
            if (opener is { IsLoaded: true, Visibility: Visibility.Visible })
            {
                opener.Focus(FocusState.Programmatic);
                if (opener is TextBox box && _overlayRange is { } range && range.Start + range.Length <= box.Text.Length)
                    box.Select(range.Start, range.Length);
                opener.StartBringIntoView(new BringIntoViewOptions { AnimationDesired = false });
            }
            else if (FocusManager.FindFirstFocusableElement(ContentFrame) is Control fallback)
                fallback.Focus(FocusState.Programmatic); // opener disappeared; do not strand keyboard focus
        }
    }

    /// <summary>打开覆盖层前记住焦点来源；从一个覆盖层切到另一个时保留最初来源。</summary>
    private void RememberOverlayOpener()
    {
        var alreadyOpen = ExpertWorkbenchPanel.Visibility == Visibility.Visible || CommandSearchOverlay.Visibility == Visibility.Visible || HelpOverlay.Visibility == Visibility.Visible;
        if (alreadyOpen) return;
        var xamlRoot = RootGrid.XamlRoot;
        if (xamlRoot is not null) _overlayOpener = FocusManager.GetFocusedElement(xamlRoot) as Control;
        _overlayRange = _overlayOpener is TextBox box ? (box.SelectionStart, box.SelectionLength) : null;
    }

    /// <summary>P1-3：覆盖层内的 Tab / Shift+Tab 焦点陷阱；焦点出了 scope 就回卷到对侧边界。</summary>
    private void OnOverlayPreviewKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Tab || sender is not FrameworkElement scope) return;
        var xamlRoot = RootGrid.XamlRoot;
        if (xamlRoot is null) return;
        var shift = (Microsoft.UI.Input.InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift)
            & Windows.UI.Core.CoreVirtualKeyStates.Down) != 0;
        var focused = FocusManager.GetFocusedElement(xamlRoot) as DependencyObject;
        if (FocusTrapPolicy.ShouldEnterScope(IsWithinScope(scope, focused)))
        {
            FocusOverlayEdge(scope, shift);
            e.Handled = true;
            return;
        }
        var next = FocusManager.FindNextFocusableElement(shift ? FocusNavigationDirection.Previous : FocusNavigationDirection.Next);
        if (!FocusTrapPolicy.ShouldWrap(true, IsWithinScope(scope, next))) return;
        FocusOverlayEdge(scope, shift);
        e.Handled = true;
    }

    /// <summary>Modal dialogs live in a Popup outside RootGrid; shell shortcuts must not act underneath them.</summary>
    private bool IsFocusOutsideRootForShortcut()
    {
        var xamlRoot = RootGrid.XamlRoot;
        if (xamlRoot is null) return false;
        return FocusManager.GetFocusedElement(xamlRoot) is DependencyObject focused
            && !IsWithinScope(RootGrid, focused);
    }

    private static bool IsWithinScope(DependencyObject scope, object? element)
    {
        var node = element as DependencyObject;
        while (node is not null)
        {
            if (ReferenceEquals(node, scope)) return true;
            node = VisualTreeHelper.GetParent(node);
        }
        return false;
    }

    private static void FocusOverlayEdge(FrameworkElement scope, bool reverse)
    {
        var edge = reverse ? FocusManager.FindLastFocusableElement(scope) : FocusManager.FindFirstFocusableElement(scope);
        if (edge is Control control) control.Focus(FocusState.Programmatic);
    }

    private void OnExpertWorkbenchCloseClick(object sender, RoutedEventArgs e) => CloseOverlays(restoreFocus: true);

    private void OnExpertWorkbenchKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape) return;
        CloseOverlays(restoreFocus: true);
        e.Handled = true;
    }

    private void OpenExpertWorkbench()
    {
        HideReview(false);
        RememberOverlayOpener();
        CommandSearchOverlay.Visibility = Visibility.Collapsed;
        HelpOverlay.Visibility = Visibility.Collapsed;
        CloseNavDrawer();
        ExpertWorkbenchPanel.Visibility = Visibility.Visible;
        PlayOverlayEntrance(ExpertWorkbenchPanel);
        ExpertFilterBox.Text = "";
        ApplyExpertFilter("");
        ExpertFilterBox.Focus(FocusState.Programmatic);
    }

    private void OnExpertFilterChanged(AutoSuggestBox sender, AutoSuggestBoxTextChangedEventArgs args)
    {
        if (args.Reason == AutoSuggestionBoxTextChangeReason.UserInput) ApplyExpertFilter(sender.Text);
    }

    /// <summary>专家工作台内按名称/说明筛选；先按当前模式恢复基线可见性，再隐藏不匹配项。</summary>
    private void ApplyExpertFilter(string? query)
    {
        ApplyLegacyVisibility();
        var q = (query ?? "").Trim();
        if (q.Length == 0) return;
        foreach (var button in NavPanel.Children.OfType<Button>())
        {
            var hay = (button.Content as string ?? "") + " " + AutomationProperties.GetName(button) + " " + button.Name;
            if (!hay.Contains(q, StringComparison.OrdinalIgnoreCase)) button.Visibility = Visibility.Collapsed;
        }
    }

    private void OpenGlobalSearch()
    {
        HideReview(false);
        RememberOverlayOpener();
        ExpertWorkbenchPanel.Visibility = Visibility.Collapsed;
        HelpOverlay.Visibility = Visibility.Collapsed;
        CloseNavDrawer();
        CommandSearchOverlay.Visibility = Visibility.Visible;
        PlayOverlayEntrance(CommandSearchOverlay);
        _pickedResult = false;
        GlobalSearchBox.Text = "";
        RefreshGlobalSearch("");
        GlobalSearchBox.Focus(FocusState.Programmatic);
    }

    private void ToggleGlobalSearch()
    {
        if (CommandSearchOverlay.Visibility == Visibility.Visible) CloseOverlays(restoreFocus: true);
        else OpenGlobalSearch();
    }

    private void OnGlobalSearchClick(object sender, RoutedEventArgs e) => OpenGlobalSearch();

    private void OnGlobalSearchTextChanged(AutoSuggestBox sender, AutoSuggestBoxTextChangedEventArgs args)
    {
        if (args.Reason == AutoSuggestionBoxTextChangeReason.UserInput) RefreshGlobalSearch(sender.Text);
    }

    private void OnGlobalSearchQuerySubmitted(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args)
    {
        if (_searchQuery != (args.QueryText ?? "")) { RefreshGlobalSearch(args.QueryText ?? ""); return; }
        if (GlobalSearchList.SelectedItem is PaletteRow row) ActivateDestination(row.Hit.Item);
    }

    /// <summary>↑/↓ moves the result highlight instead of always opening the first hit on Enter.</summary>
    private void OnGlobalSearchBoxKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Down && e.Key != VirtualKey.Up) return;
        if (_paletteRows.Count == 0) { e.Handled = true; return; }
        var next = GlobalSearchList.SelectedIndex + (e.Key == VirtualKey.Down ? 1 : -1);
        if (next < 0) next = 0;
        if (next >= _paletteRows.Count) next = _paletteRows.Count - 1;
        if (next != GlobalSearchList.SelectedIndex)
        {
            GlobalSearchList.SelectedIndex = next;
            _pickedResult = true;
            GlobalSearchList.ScrollIntoView(GlobalSearchList.SelectedItem);
        }
        e.Handled = true;
    }

    private void OnGlobalSearchItemClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is PaletteRow row) ActivateDestination(row.Hit.Item);
    }

    private void OnGlobalSearchKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape) return;
        CloseOverlays(restoreFocus: true);
        e.Handled = true;
    }

    private void RefreshGlobalSearch(string query)
    {
        var pickedId = _pickedResult ? (GlobalSearchList.SelectedItem as PaletteRow)?.Hit.Item.Id : null;
        _searchQuery = query;
        var take = AppSettings.ScreenshotMode ? _navItems.Count + AppSettings.RecentPages.Count : 12;
        var hits = AppNavigation.Search(query, _navItems, AppSettings.RecentPages, take);
        if (AppSettings.ScreenshotMode)
            hits = hits.Where(h => ScreenshotPolicy.IsShareSafe(h.Item.PageKey)).Take(12).ToList();
        _paletteRows.Clear();
        GlobalSearchList.Items.Clear();
        foreach (var hit in hits)
        {
            var row = new PaletteRow(hit);
            _paletteRows.Add(row);
            GlobalSearchList.Items.Add(row);
        }
        ApplyFontScaleToTree(GlobalSearchList);
        GlobalSearchMeta.Text = hits.Count == 0 && query.Trim().Length > 0
            ? UxText.Get("UxCode_MainWindow_ShellSearchNoHits")
            : UxText.Format("UxCode_MainWindow_ShellSearchMetaFormat", hits.Count);
        if (hits.Count > 0)
        {
            GlobalSearchList.SelectedIndex = _pickedResult ? _paletteRows.FindIndex(r => r.Hit.Item.Id == pickedId) : 0;
            if (GlobalSearchList.SelectedItem != null) GlobalSearchList.ScrollIntoView(GlobalSearchList.SelectedItem);
            else GlobalSearchMeta.Text = UxText.Get("UxCode_Polish_PickAgain");
        }
    }
}
