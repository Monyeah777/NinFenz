using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Pages;

namespace NFStudio.App;

public sealed partial class MainWindow : Window
{
    private string _mode = "Expert";
    private readonly Action _onSettingsChanged;

    public MainWindow()
    {
        InitializeComponent();
        try
        {
            if (Microsoft.UI.Composition.SystemBackdrops.MicaController.IsSupported())
                SystemBackdrop = new Microsoft.UI.Xaml.Media.MicaBackdrop();
        }
        catch { }
        try
        {
            ExtendsContentIntoTitleBar = true;
            SetTitleBar(AppTitleBar);
        }
        catch { }
        ModeBox.SelectedIndex = 2;
        ModeBox.SelectionChanged += OnModeChanged;
        ApplyMode("Expert");
        // 验收/审计面是可选面：设置里打开才出现在导航里（默认关闭，门禁仍在后台静默跑）。
        _onSettingsChanged = () => ApplyMode(_mode);
        AppSettings.Changed += _onSettingsChanged;
        Closed += (_, _) => AppSettings.Changed -= _onSettingsChanged;
        VersionText.Text = BuildInfo.Display;
        ContentFrame.Navigate(typeof(ImportPage));
        RootGrid.Loaded += OnRootGridLoaded;
        StartupDiag.Mark("window_ctor_end");
    }

    private bool _startupStarted;

    private async void OnRootGridLoaded(object sender, RoutedEventArgs e)
    {
        StartupDiag.Mark("first_frame");
        await BeginStartupAsync();
    }

    /// <summary>v1 启动链：首帧后才做重活（core 加载/ABI/服务），失败用明示横幅进入 Degraded。</summary>
    public async Task BeginStartupAsync()
    {
        if (_startupStarted) return;
        _startupStarted = true;
        StartupDiag.Mark("orchestrator_begin");
        bool recovery = false;
        try { recovery = StartupDiag.BeginBoot(); } catch { }
        if (recovery)
        {
            StartupBanner.Severity = Microsoft.UI.Xaml.Controls.InfoBarSeverity.Warning;
            StartupBanner.Title = "恢复模式";
            StartupBanner.Message = "10 分钟内多次启动崩溃：已进入恢复模式（可选预热跳过）。";
            StartupBanner.IsOpen = true;
            StartupDiag.Mark("recovery_mode");
        }
        var sw = System.Diagnostics.Stopwatch.StartNew();
        var ok = await Task.Run(() => AppServices.Ensure());
        StartupDiag.Mark(ok ? "core_ready" : "core_failed", new() { ["ms"] = sw.ElapsedMilliseconds });
        if (!ok)
        {
            StartupBanner.Severity = Microsoft.UI.Xaml.Controls.InfoBarSeverity.Error;
            StartupBanner.Title = "核心不可用（Degraded）";
            StartupBanner.Message = AppServices.Error ?? "nf_app_core.dll 加载失败";
            StartupBanner.IsOpen = true;
            ModeText.Text = _mode + " 模式；核心不可用（Degraded）";
            return;
        }
        ModeText.Text = _mode + " 模式；核心 ABI " + AppServices.Workbench!.AbiVersion;
        // Recovery 真实降级：跳过可选预热；正常路径做一次工作区统计预热。
        if (recovery) StartupDiag.Mark("warmup_skipped");
        else
        {
            StartupDiag.Mark("warmup_begin");
            try { await Task.Run(() => AppServices.IadeWorkspace!.Stats()); } catch { }
            StartupDiag.Mark("warmup_done");
        }
        if (!string.IsNullOrWhiteSpace(App.StartupNotice))
        {
            StartupBanner.Severity = Microsoft.UI.Xaml.Controls.InfoBarSeverity.Informational;
            StartupBanner.Title = "数据根提示";
            StartupBanner.Message = App.StartupNotice!;
            StartupBanner.IsOpen = true;
        }
        StartupDiag.Mark("ready");
        (Application.Current as App)?.FlushPendingActivation();
    }

    /// <summary>激活路由的落点：File 激活交给 IADE 工作区导入；其余 kind 目前仅记录（correlation 已写 startup 日志）。</summary>
    public void DeliverActivation(ActivationRequest req)
    {
        StartupDiag.Mark("activation_delivered", new() { ["kind"] = req.Kind, ["corr"] = req.CorrelationId });
        if (req.Kind != "File") return;
        foreach (var path in req.Args)
        {
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path)) continue;
            try
            {
                var r = AppServices.IadeWorkspace?.ImportFile(path);
                if (r is not null)
                    ModeText.Text = (r.Ok ? "已由激活导入：" : "激活导入失败：") + Path.GetFileName(path);
            }
            catch (Exception ex)
            {
                StartupDiag.Mark("activation_deliver_failed", new() { ["error"] = ex.GetType().Name });
            }
        }
    }

    private void OnSearch(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SearchPage));
    private void OnCommands(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CommandPalettePage));
    private void OnCommandAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        ContentFrame.Navigate(typeof(CommandPalettePage));
        args.Handled = true;
    }
    private void OnLibrary(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(LibraryPage));
    private void OnNewWindow(object sender, RoutedEventArgs e) => App.OpenWindow();

    private void OnImport(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ImportPage));
    private void OnEditor(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(EditorPage));
    private void OnReader(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ReaderPage));
    private void OnOutline(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(OutlinePage));
    private void OnBlocks(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BlocksPage));
    private void OnExport(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ExportPage));
    private void OnBatch(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BatchPage));
    private void OnRecipes(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(RecipePage));
    private void OnPacks(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PackPage));
    private void OnWorkbench(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(WorkbenchPage));
    private void OnIade(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(IadePage));
    private void OnValidate(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ValidationPage));
    private void OnSecurity(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SecurityPage));
    private void OnMerge(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MergePage));
    private void OnIncremental(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(IncrementalPage));

    private void OnModeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (ModeText is null || CCOSNav is null) return;
        ApplyMode((ModeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "Expert");
    }

    private void ApplyMode(string mode)
    {
        _mode = mode;
        var quick = mode == "Quick";
        var expert = mode == "Expert";
        var advanced = new[] { PacksNav, BatchNav, RecipesNav, SearchNav, CommandsNav, BoardNav, PerfNav, StyleNav, ShareNav, BackupNav };
        var expertOnly = new[] { CCOSNav, IADENav, AgentNav, MergeNav, IncrementalNav, AINav, TranslateNav, SecurityNav, PortableNav, MigrationNav, DeliveryNav };
        foreach (var button in advanced) button.Visibility = quick ? Visibility.Collapsed : Visibility.Visible;
        foreach (var button in expertOnly) button.Visibility = expert ? Visibility.Visible : Visibility.Collapsed;
        // 验收/审计面：默认关闭；打开后才显示（与 Quick/Studio/Expert 无关）。
        foreach (var button in new[] { ValidateNav })
            button.Visibility = AppSettings.ShowAuditSurface ? Visibility.Visible : Visibility.Collapsed;
        ModeText.Text = mode + " 模式；核心准备中…（首帧后异步加载）";
    }

    private void OnAi(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AiPage));
    private void OnTranslate(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(TranslatePage));
    private void OnAgent(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AgentPage));
    private void OnCcos(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CcosPage));
    private void OnBoard(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BoardPage));
    private void OnPerf(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PerformancePage));
    private void OnStyle(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(StylePage));
    private void OnShare(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SharePage));
    private void OnPortable(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PortablePage));
    private void OnMigration(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MigrationPage));
    private void OnDelivery(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DeliveryPage));
    private void OnBackup(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BackupPage));
    private void OnSettings(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SettingsPage));
}
