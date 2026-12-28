using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Pages;

/// <summary>
/// UX P1-1 主页（ImportPage 内的 Home 区域，不新增 Page）+ 首次 3 步导览 + 可清除的临时区试用样例。
/// 所有文案来自 Core.HomeCopy（Localization.T）；UI 树在代码里拼，不新增 pages/x:Uid/Button 基线。
/// </summary>
public sealed partial class ImportPage
{
    private readonly HomeOnboardingProgress _tour = new();
    private bool _homeBuilt;
    private bool _tourReplay;
    private StackPanel? _tourHost;
    private StackPanel? _queueItemsHost;
    private TextBlock? _queueMeta;
    private HyperlinkButton? _queueMoreLink;
    private TextBlock? _sampleStateText;
    private Button? _sampleCreateButton;
    private Button? _sampleClearButton;
    private HomeSampleArea? _sampleArea;

    private void BuildHome()
    {
        if (_homeBuilt) return;
        _homeBuilt = true;
        PageTitleText.Text = HomeCopy.Title();
        AutomationProperties.SetName(PageTitleText, HomeCopy.Title());
        ApplyImportCopy();
        _tourHost = new StackPanel();
        HomeRoot.Children.Add(_tourHost);
        // UX P2-2：壳层帮助里的「重看 3 步导览」只投递一次性请求；这里消费后从头展示既有 3 步（完成标记不动）。
        if (HomeTourReplay.Consume()) { _tourReplay = true; _tour.Restart(); }
        RenderTour();
        HomeRoot.Children.Add(BuildHeroCard());
        // Frequent/relevant object work comes before low-frequency help and the trial sample.
        HomeRoot.Children.Add(BuildQueueCard());
        HomeRoot.Children.Add(BuildRecentCard());
        // Progressive disclosure: low-frequency help and trial sample start collapsed.
        var more = new Expander
        {
            Name = "HomeMoreExpander",
            Header = HomeCopy.MoreHelpAndSample(),
            IsExpanded = false,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
        };
        var moreBody = new StackPanel { Spacing = 8 };
        moreBody.Children.Add(BuildHelpCard());
        moreBody.Children.Add(BuildSampleCard());
        more.Content = moreBody;
        HomeRoot.Children.Add(more);
    }

    private void ApplyImportCopy()
    {
        PathBox.Header = HomeCopy.PathHeader();
        PathBox.PlaceholderText = HomeCopy.PathPlaceholder();
        BrowseButton.Content = HomeCopy.Browse();
        SampleButton.Content = HomeCopy.SampleButton();
        ImportButton.Content = HomeCopy.ImportAction();
        ImportHintText.Text = HomeCopy.ImportHint();
        AutomationProperties.SetName(PathBox, HomeCopy.PathHeader());
        AutomationProperties.SetName(BrowseButton, HomeCopy.Browse());
        AutomationProperties.SetName(SampleButton, HomeCopy.SampleButton());
        AutomationProperties.SetName(ImportButton, HomeCopy.ImportAction());
        ImportSection.Children.Insert(0, Heading(HomeCopy.ImportTitle(), "SubtitleTextBlockStyle"));
    }

    private void AddWorkspaceLink<T>(StackPanel panel, string label) where T : Page
    {
        var link = new HyperlinkButton { Content = label };
        AutomationProperties.SetName(link, label);
        link.Click += (_, _) => Frame.Navigate(typeof(T), ServiceGraph.Current);
        panel.Children.Add(link);
    }

    private Border BuildHeroCard()
    {
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(Heading(HomeCopy.HeroTitle(), "SubtitleTextBlockStyle"));
        panel.Children.Add(Hint(HomeCopy.Subtitle()));
        var actions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        var newOrder = new Button { Content = HomeCopy.ActionNew() };
        ToolTipService.SetToolTip(newOrder, HomeCopy.ActionNewDetail());
        AutomationProperties.SetName(newOrder, HomeCopy.ActionNew() + "：" + HomeCopy.ActionNewDetail());
        newOrder.Click += (_, _) => Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);
        actions.Children.Add(newOrder);
        actions.Children.Add(BuildContinueButton());
        var import = new Button { Content = HomeCopy.ActionImport() };
        ToolTipService.SetToolTip(import, HomeCopy.ActionImportDetail());
        AutomationProperties.SetName(import, HomeCopy.ActionImport() + "：" + HomeCopy.ActionImportDetail());
        import.Click += (_, _) =>
        {
            StatusText.Text = HomeCopy.ImportFocusStatus();
            PathBox.Focus(FocusState.Programmatic);
            PathBox.StartBringIntoView();
        };
        actions.Children.Add(import);
        panel.Children.Add(actions);
        var general = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        AddWorkspaceLink<EditorPage>(general, UxText.Get("UxCode_Studio_Edit"));
        AddWorkspaceLink<IadePage>(general, UxText.Get("UxCode_Studio_Organize"));
        AddWorkspaceLink<WorkbenchPage>(general, UxText.Get("UxCode_Studio_Workbench"));
        panel.Children.Add(general);
        return Card(panel);
    }

    private Button BuildContinueButton()
    {
        var recentKey = AppSettings.RecentPages.FirstOrDefault(k => !string.Equals(k, nameof(ImportPage), StringComparison.Ordinal));
        if (recentKey is null)
        {
            var empty = new Button { Name = "HomeContinueButton", Content = HomeCopy.ActionContinueEmpty(), IsEnabled = false };
            AutomationProperties.SetName(empty, HomeCopy.ActionContinueEmpty());
            return empty;
        }
        var title = AppNavigation.TitleForPageKey(recentKey);
        if (string.Equals(recentKey, nameof(OrderDetailPage), StringComparison.Ordinal))
            title = RecentOrderTitleOr(title);
        var label = HomeCopy.ActionContinueDetail(title);
        var button = new Button { Name = "HomeContinueButton", Content = label };
        ToolTipService.SetToolTip(button, label);
        AutomationProperties.SetName(button, label);
        button.Click += (_, _) => NavigateToPageKey(recentKey);
        return button;
    }

    /// <summary>B2: name the actual recent order on Home Continue, not just the generic page title.</summary>
    private string RecentOrderTitleOr(string fallback)
    {
        if (AppSettings.RecentOrderPath is not { Length: > 0 } path || _svc.Orders is not { } orders) return fallback;
        if (AppSettings.RecentOrderTitle is { Length: > 0 } cachedTitle) return cachedTitle;
        try
        {
            var row = orders.ListOrders().Orders.FirstOrDefault(o => string.Equals(o.Path, path, StringComparison.Ordinal));
            if (string.IsNullOrWhiteSpace(row?.Title)) return fallback;
            AppSettings.RecordRecentOrderTitle(row.Title);
            return row.Title;
        }
        catch { return fallback; }
    }

    private Border BuildRecentCard()
    {
        var panel = new StackPanel { Spacing = 6 };
        panel.Children.Add(Heading(HomeCopy.RecentTitle(), "BodyStrongTextBlockStyle"));
        var keys = AppSettings.RecentPages
            .Where(k => !string.Equals(k, nameof(ImportPage), StringComparison.Ordinal))
            .Take(4).ToList();
        if (keys.Count == 0)
        {
            panel.Children.Add(Hint(HomeCopy.RecentEmpty()));
        }
        else
        {
            var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 4 };
            foreach (var key in keys)
            {
                var title = AppNavigation.TitleForPageKey(key);
                if (string.Equals(key, nameof(OrderDetailPage), StringComparison.Ordinal))
                    title = RecentOrderTitleOr(title);
                var link = new HyperlinkButton { Content = title };
                AutomationProperties.SetName(link, title);
                link.Click += (_, _) => NavigateToPageKey(key);
                row.Children.Add(link);
            }
            panel.Children.Add(row);
        }
        return Card(panel);
    }

    /// <summary>UX P2-2：常驻 inline 快速说明（3 句 + F1 提示）；不折叠、不依赖覆盖层。</summary>
    private Border BuildHelpCard()
    {
        var panel = new StackPanel { Spacing = 6 };
        panel.Children.Add(Heading(HelpCenter.InlineTitle(), "SubtitleTextBlockStyle"));
        panel.Children.Add(Hint(HelpCenter.InlineIntro()));
        foreach (var tip in HelpCenter.InlineTips())
            panel.Children.Add(Body("•  " + tip));
        panel.Children.Add(Hint(HelpCenter.InlineFooter()));
        return Card(panel);
    }

    private Border BuildQueueCard()
    {
        var panel = new StackPanel { Spacing = 6 };
        panel.Children.Add(Heading(HomeCopy.QueueTitle(), "SubtitleTextBlockStyle"));
        panel.Children.Add(Hint(HomeCopy.QueueHint()));
        _queueItemsHost = new StackPanel { Spacing = 4 };
        panel.Children.Add(_queueItemsHost);
        _queueMeta = Hint("");
        panel.Children.Add(_queueMeta);
        var all = new HyperlinkButton { Content = HomeCopy.QueueAll() };
        AutomationProperties.SetName(all, HomeCopy.QueueAll());
        all.Click += (_, _) => Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);
        panel.Children.Add(all);
        _queueMoreLink = new HyperlinkButton { Visibility = Visibility.Collapsed };
        _queueMoreLink.Click += (_, _) => Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);
        panel.Children.Add(_queueMoreLink);
        RenderQueueMessage(HomeCopy.QueueLoading());
        return Card(panel);
    }

    private Border BuildSampleCard()
    {
        var panel = new StackPanel { Spacing = 6 };
        panel.Children.Add(Heading(HomeCopy.SampleTitle(), "SubtitleTextBlockStyle"));
        panel.Children.Add(Hint(HomeCopy.SampleHint()));
        var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        _sampleCreateButton = new Button { Content = HomeCopy.SampleCreate() };
        AutomationProperties.SetName(_sampleCreateButton, HomeCopy.SampleCreate());
        _sampleCreateButton.Click += OnHomeCreateSample;
        row.Children.Add(_sampleCreateButton);
        _sampleClearButton = new Button { Content = HomeCopy.SampleClear() };
        AutomationProperties.SetName(_sampleClearButton, HomeCopy.SampleClear());
        _sampleClearButton.Click += OnHomeClearSample;
        row.Children.Add(_sampleClearButton);
        panel.Children.Add(row);
        _sampleStateText = Hint("");
        panel.Children.Add(_sampleStateText);
        RenderSampleState();
        return Card(panel);
    }

    private async void OnHomeLoaded(object sender, RoutedEventArgs e)
    {
        try
        {
            Loaded -= OnHomeLoaded;
            var lease = PageOps.Begin();
            await _svc.EnsureAsync();
            if (PageOps.IsCurrent(lease)) await RefreshQueueAsync(lease);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnHomeLoaded"); }
    }

    private void RenderQueueMessage(string message)
    {
        if (_queueItemsHost is null) return;
        _queueItemsHost.Children.Clear();
        _queueItemsHost.Children.Add(Hint(message));
        if (_queueMeta is not null) _queueMeta.Text = "";
        if (_queueMoreLink is not null) _queueMoreLink.Visibility = Visibility.Collapsed;
    }

    private async Task RefreshQueueAsync(PageOperationLease lease)
    {
        if (_queueItemsHost is null) return;
        var orders = _svc.Orders;
        if (orders is null) { RenderQueueMessage(HomeCopy.QueueUnavailable()); return; }
        try
        {
            await PageOps.RunAsync(lease, ct => BackgroundWork.Run(() => orders.ListOrders(), ct),
                snapshot => RenderQueue(HomeQueue.Build(snapshot.Orders, HomeQueue.DefaultTake)));
        }
        catch (Exception ex) { if (PageOps.IsCurrent(lease)) RenderQueueMessage(HomeCopy.QueueError(ex.Message)); }
    }

    private void RenderQueue(HomeQueueResult result)
    {
        if (_queueItemsHost is null) return;
        _queueItemsHost.Children.Clear();
        if (result.Items.Count == 0) _queueItemsHost.Children.Add(Hint(HomeCopy.QueueEmpty()));
        foreach (var item in result.Items)
        {
            var label = new TextBlock { Text = item.Title + "  ·  " + item.StatusLabel + "  ·  " + item.ActionText, TextWrapping = TextWrapping.Wrap };
            var button = new Button { Content = label, HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Left };
            AutomationProperties.SetName(button, item.AutomationName);
            ToolTipService.SetToolTip(button, item.Path);
            var path = item.Path;
            button.Click += (_, _) => Frame.Navigate(typeof(OrderDetailPage), path);
            _queueItemsHost.Children.Add(button);
        }
        if (_queueMeta is not null)
            _queueMeta.Text = result.PendingCount > 0 ? HomeCopy.QueueCount(result.PendingCount, result.Items.Count) : "";
        if (_queueMoreLink is not null)
        {
            _queueMoreLink.Visibility = result.HasMore ? Visibility.Visible : Visibility.Collapsed;
            var more = HomeCopy.QueueMore(result.MoreCount);
            _queueMoreLink.Content = more;
            AutomationProperties.SetName(_queueMoreLink, more);
        }
    }

    private void RenderTour()
    {
        if (_tourHost is null) return;
        _tourHost.Children.Clear();
        var show = _tourReplay || !AppSettings.HomeOnboardingDone;
        // The tour lives in Help once first-run is done/skipped: no permanent
        // replay link or leave-behind message on the main screen.
        if (!show) return;
        var step = _tour.Current;
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(Hint(step.Eyebrow + "  ·  " + HomeCopy.TourWelcome()));
        panel.Children.Add(Hint(HomeCopy.TourIntro()));
        panel.Children.Add(Heading(step.Title, "SubtitleTextBlockStyle"));
        panel.Children.Add(Body(step.Body));
        panel.Children.Add(Hint(step.Note));
        var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        if (_tour.HasPrevious)
        {
            var back = new Button { Content = HomeCopy.TourBack() };
            AutomationProperties.SetName(back, HomeCopy.TourBack());
            back.Click += (_, _) => { _tour.Back(); RenderTour(); };
            row.Children.Add(back);
        }
        var next = new Button { Content = step.PrimaryAction };
        AutomationProperties.SetName(next, step.PrimaryAction);
        next.Click += (_, _) =>
        {
            if (_tour.IsLastStep) FinishTour(false);
            else { _tour.Next(); RenderTour(); }
        };
        row.Children.Add(next);
        var skip = new HyperlinkButton { Content = HomeCopy.TourSkip() };
        AutomationProperties.SetName(skip, HomeCopy.TourSkip());
        skip.Click += (_, _) => FinishTour(true);
        row.Children.Add(skip);
        panel.Children.Add(row);
        _tourHost.Children.Add(Card(panel));
    }

    private void FinishTour(bool skipped)
    {
        _tourReplay = false;
        if (skipped) _tour.Skip(); else _tour.Complete();
        AppSettings.CompleteHomeOnboarding();
        RenderTour();
    }

    private string CreateTrialSample()
    {
        var area = HomeSampleArea.TryCreateWritable();
        if (area is null)
        {
            StatusText.Text = HomeCopy.SampleUnavailable();
            RenderSampleState();
            return "";
        }
        _sampleArea = area;
        var path = area.SamplePath;
        PathBox.Text = path;
        RenderSampleState();
        return path;
    }

    private void OnHomeCreateSample(object sender, RoutedEventArgs e)
    {
        var path = CreateTrialSample();
        if (path.Length > 0) StatusText.Text = HomeCopy.SampleReady(path);
    }

    private void OnHomeClearSample(object sender, RoutedEventArgs e)
    {
        try
        {
            var area = _sampleArea;
            if (area is null) { RenderSampleState(); return; }
            var removed = area.Clear();
            if (removed && area.IsSamplePath(PathBox.Text)) PathBox.Text = "";
            StatusText.Text = removed ? HomeCopy.SampleCleared() : HomeCopy.SampleNone();
            RenderSampleState();
        }
        catch (Exception ex)
        {
            StatusText.Text = HomeCopy.SampleFailed(ex.Message);
        }
    }

    private void RenderSampleState()
    {
        if (_sampleStateText is null) return;
        try
        {
            if (_sampleArea is null) _sampleArea = new HomeSampleArea();
            _sampleStateText.Text = _sampleArea.Exists ? HomeCopy.SamplePath(_sampleArea.SamplePath) : HomeCopy.SampleNone();
            if (_sampleClearButton is not null) _sampleClearButton.IsEnabled = _sampleArea.Exists;
        }
        catch (Exception uiEx)
        {
            _sampleStateText.Text = HomeCopy.SampleFailed(uiEx.Message);
            if (_sampleClearButton is not null) _sampleClearButton.IsEnabled = false;
            if (_sampleCreateButton is not null) _sampleCreateButton.IsEnabled = false;
        }
    }

    private void NavigateToPageKey(string pageKey)
    {
        if (string.IsNullOrWhiteSpace(pageKey)) return;
        if (string.Equals(pageKey, nameof(OrderDetailPage), StringComparison.Ordinal))
        {
            // P5: a page key is not enough for a parameterized detail page; reuse the concrete order path.
            if (AppSettings.RecentOrderPath is { Length: > 0 } recentOrderPath)
                Frame.Navigate(typeof(OrderDetailPage), recentOrderPath);
            else
                Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);
            return;
        }
        var pageType = typeof(ImportPage).Assembly.GetType("NFStudio.App.Pages." + pageKey, throwOnError: false);
        if (pageType is not null && typeof(Page).IsAssignableFrom(pageType)) Frame.Navigate(pageType, ServiceGraph.Current);
    }

    private static TextBlock Heading(string text, string styleKey)
    {
        var block = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap };
        var style = ResourceValue(styleKey) as Style;
        if (style is not null) block.Style = style;
        else { block.FontSize = 20; block.FontWeight = Microsoft.UI.Text.FontWeights.SemiBold; }
        return block;
    }

    private static TextBlock Body(string text) => new() { Text = text, TextWrapping = TextWrapping.Wrap, FontSize = 14 };

    private static TextBlock Hint(string text)
    {
        var block = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, FontSize = 12 };
        var brush = ResourceValue("TextFillColorSecondaryBrush") as Brush;
        if (brush is not null) block.Foreground = brush;
        return block;
    }

    private static Border Card(UIElement child)
    {
        var border = new Border
        {
            Child = child,
            Padding = new Thickness(16),
            CornerRadius = new CornerRadius(8),
            BorderThickness = new Thickness(1),
        };
        var background = ResourceValue("CardBackgroundFillColorDefaultBrush") as Brush;
        if (background is not null) border.Background = background;
        var stroke = ResourceValue("CardStrokeColorDefaultBrush") as Brush;
        if (stroke is not null) border.BorderBrush = stroke;
        return border;
    }

    private static object? ResourceValue(string key)
    {
        try { return Application.Current.Resources[key]; }
        catch (Exception) { return null; }
    }
}
