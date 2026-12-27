using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Pages;

namespace NFStudio.App;

public sealed partial class MainWindow : Window
{
    private readonly ProcessScope _processScope = new("window-" + Guid.NewGuid().ToString("N"));
    private readonly ServiceGraph _svc;

    /// <summary>A-06：本窗口拥有的子进程范围；窗口关闭只杀这里的进程。</summary>
    internal ProcessScope OwnedProcesses => _processScope;

    private string _mode = "Expert";
    private readonly Action _onSettingsChanged;

    /// <summary>P0-4：核心加载的三态。ModeText 只由 RenderModeText 按此状态渲染，模式切换不再写「准备中」。</summary>
    private enum CoreLoadState { Idle, Loading, Ready }

    private CoreLoadState _coreState = CoreLoadState.Idle;
    private string? _coreAbi;
    private string? _coreFailure;
    private string? _activationNotice;

    public MainWindow()
    {
        _svc = ServiceGraph.ForWindow(_processScope);
        var sw = System.Diagnostics.Stopwatch.StartNew();
        StartupDiag.Mark("window_ctor_begin");
        InitializeComponent();
        StartupDiag.Mark("window_xaml_init", new() { ["ms"] = sw.ElapsedMilliseconds });
        if (Localization.IsEnglish)
            foreach (var child in NavPanel.Children)
                if (child is Button navButton && navButton.Content is string navText)
                {
                    // x:Uid 已按 en-US 资源填好英文时，词典不会再命中：只在译文与当前 Content 不同时才改写。
                    var navEn = Localization.Nav(navText);
                    if (!string.Equals(navEn, navText, StringComparison.Ordinal))
                        navButton.Content = navEn;
                }
        BuildNavigationShell();
        InitializeActionHistory();
        InitializeHelp();
        InitializeAppearance();
        ModeBox.SelectedIndex = 2;
        ModeBox.SelectionChanged += OnModeChanged;
        ApplyMode("Expert");
        StartupDiag.Mark("window_mode_applied", new() { ["ms"] = sw.ElapsedMilliseconds });
        // 验收/审计面是可选面：设置里打开才出现在导航里（默认关闭，门禁仍在后台静默跑）。
        // UX P2-1：同一 Changed 里重新套用主题 / 密度 / 字体缩放 / reduced-motion。
        _onSettingsChanged = () =>
        {
            ApplyMode(_mode);
            ApplyAppearance();
        };
        AppSettings.Changed += _onSettingsChanged;
        Closed += (_, _) => AppSettings.Changed -= _onSettingsChanged;
        VersionText.Text = BuildInfo.Display;
        // 首屏 ImportPage 延迟到 RootGrid.Loaded（T2 之后）再导航：构造只做窗壳。
        RootGrid.Loaded += OnRootGridLoaded;
        StartupDiag.Mark("window_ctor_end", new() { ["ms"] = sw.ElapsedMilliseconds });
    }

    private bool _startupStarted;
    private bool _autoRetryUsed;

    private void ApplyChrome()
    {
        try
        {
            if (Microsoft.UI.Composition.SystemBackdrops.MicaController.IsSupported())
                SystemBackdrop = new Microsoft.UI.Xaml.Media.MicaBackdrop();
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        try
        {
            ExtendsContentIntoTitleBar = true;
            SetTitleBar(AppTitleBar);
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    private async void OnRootGridLoaded(object sender, RoutedEventArgs e)
    {
        try
        {
            var sw = System.Diagnostics.Stopwatch.StartNew();
            StartupDiag.Mark("first_frame");
            // P1-5：首帧即按真实窗口宽度套用导航几何（宽窗停靠 / 窄窗抽屉），避免先闪一下 208 宽侧栏。
            if (RootGrid.ActualWidth > 0) ApplyShellLayout(RootGrid.ActualWidth);
            // 先把 core 的异步加载发起（BeginStartupAsync 在首个 await 前只做轻量状态），再并行做 chrome 与首屏导航。
            var startupTask = BeginStartupAsync();
            ApplyChrome();
            StartupDiag.Mark("window_chrome_applied", new() { ["ms"] = sw.ElapsedMilliseconds });
            ContentFrame.Navigate(typeof(ImportPage), _svc);
            StartupDiag.Mark("first_page_navigated", new() { ["ms"] = sw.ElapsedMilliseconds });
            await startupTask;
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRootGridLoaded"); }
    }

    /// <summary>v1 启动链：首帧后才做重活（core 加载/ABI/服务），失败用明示横幅进入 Degraded。</summary>
    public async Task BeginStartupAsync()
    {
        if (_startupStarted) return;
        _startupStarted = true;
        StartupDiag.Mark("orchestrator_begin");
        _coreFailure = null;
        _activationNotice = null;
        SetCoreState(CoreLoadState.Loading);
        try
        {
            await RunStartupAsync();
        }
        catch (Exception ex)
        {
            ReportStartupFailure(ex);
        }
    }

    /// <summary>启动主链：并行 boot/core，超时走 Degraded，成功后再预热并收尾。</summary>
    private async Task RunStartupAsync()
    {
        // 并行：boot 标记（读盘）与 core Ensure 同时开始；不等 boot 完成才加载 core。
        var sw = System.Diagnostics.Stopwatch.StartNew();
        var timeout = Task.Delay(15000);
        var ensureTask = _svc.EnsureAsync();
        var recovery = await ReadRecoveryFlagAsync();
        var first = await Task.WhenAny(ensureTask, timeout);
        if (first != ensureTask)
        {
            HandleStartupTimeout(ensureTask, sw);
            return;
        }
        var ok = ensureTask.Result;
        StartupDiag.Mark(ok ? "core_ready" : "core_failed", new() { ["ms"] = sw.ElapsedMilliseconds });
        if (!ok)
        {
            ShowCoreFailure(UxText.Get("UxCode_MainWindow_CoreDegradedTitle"), _svc.Error ?? UxText.Get("UxCode_MainWindow_CoreLoadFailedFallback"));
            return;
        }
        await FinishStartupAsync(recovery, sw);
    }

    private async Task<bool> ReadRecoveryFlagAsync()
    {
        bool recovery = false;
        try { recovery = await Task.Run(() => StartupDiag.BeginBoot()); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        if (recovery)
        {
            StartupBanner.Severity = Microsoft.UI.Xaml.Controls.InfoBarSeverity.Warning;
            StartupBanner.Title = UxText.Get("UxCode_MainWindow_RecoveryTitle");
            StartupBanner.Message = UxText.Get("UxCode_MainWindow_RecoveryMessage");
            StartupBanner.IsOpen = true;
            StartupDiag.Mark("recovery_mode");
        }
        return recovery;
    }

    private void HandleStartupTimeout(Task<bool> ensureTask, System.Diagnostics.Stopwatch sw)
    {
        StartupDiag.Mark("core_timeout", new() { ["ms"] = sw.ElapsedMilliseconds });
        _svc.CancelEnsure();
        ShowCoreFailure(UxText.Get("UxCode_MainWindow_CoreTimeoutTitle"), UxText.Get("UxCode_MainWindow_CoreTimeoutMessage"));
        _ = ensureTask.ContinueWith(t =>
        {
            if (t.Status != TaskStatus.RanToCompletion || !t.Result) return;
            DispatcherQueue.TryEnqueue(() =>
            {
                StartupDiag.Mark("core_ready_late", new() { ["ms"] = sw.ElapsedMilliseconds });
                SetCoreState(CoreLoadState.Ready, _svc.Workbench.Require().AbiVersion);
                StartupBanner.IsOpen = false;
                StartupDiag.CompleteBoot();
                StartupDiag.Mark("ready");
            });
        }, TaskScheduler.Default);
    }

    private async Task FinishStartupAsync(bool recovery, System.Diagnostics.Stopwatch sw)
    {
        StartupBanner.ActionButton = null;
        StartupBanner.IsOpen = recovery;
        SetCoreState(CoreLoadState.Ready, _svc.Workbench.Require().AbiVersion);
        await WarmupAsync(recovery);
        if (!string.IsNullOrWhiteSpace(App.StartupNotice))
        {
            StartupBanner.Severity = Microsoft.UI.Xaml.Controls.InfoBarSeverity.Informational;
            StartupBanner.Title = UxText.Get("UxCode_MainWindow_DataRootNoticeTitle");
            StartupBanner.Message = App.StartupNotice!;
            StartupBanner.IsOpen = true;
        }
        StartupDiag.Mark("ready");
        StartupDiag.CompleteBoot();
        (Application.Current as App)?.FlushPendingActivation();
    }

    /// <summary>Recovery 真实降级：跳过可选预热；正常路径做一次工作区统计预热。</summary>
    private async Task WarmupAsync(bool recovery)
    {
        if (recovery)
        {
            StartupDiag.Mark("warmup_skipped");
            return;
        }
        StartupDiag.Mark("warmup_begin");
        try { await Task.Run(() => _svc.IadeWorkspace.Require().Stats()); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        StartupDiag.Mark("warmup_done");
    }

    private void ReportStartupFailure(Exception ex)
    {
        StartupDiag.WriteCrash(ex, "startup_async");
        StartupDiag.Mark("startup_async_failed", new() { ["error"] = ex.GetType().Name });
        ShowCoreFailure(UxText.Format("UxCode_MainWindow_StartupFailedTitleFormat", ex.GetType().Name), ex.Message);
    }

    /// <summary>核心失败的 Degraded 展示 + 「重试」动作（重试重新走 BeginStartupAsync）。</summary>
    private void ShowCoreFailure(string title, string message)
    {
        StartupBanner.Severity = Microsoft.UI.Xaml.Controls.InfoBarSeverity.Error;
        StartupBanner.Title = title;
        StartupBanner.Message = message;
        StartupBanner.IsOpen = true;
        SetCoreState(CoreLoadState.Idle, failure: message);
        if (StartupBanner.ActionButton is null)
        {
            var retry = new Button { Content = UxText.Get("UxCode_MainWindow_Retry") };
            retry.Click += async (_, _) =>
            {
                try
                {
                    StartupBanner.ActionButton = null;
                    StartupBanner.IsOpen = false;
                    StartupDiag.Mark("startup_retry");
                    _startupStarted = false;
                    await BeginStartupAsync();
                }
                catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRetryClick"); }
            };
            StartupBanner.ActionButton = retry;
        }
        // 故障注入（测试专用）：核心失败后自动走与「重试」按钮相同的方法，验证 retry 路径。
        if (Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_RETRY_ON_FAIL") == "1" && !_autoRetryUsed && _startupStarted)
        {
            _autoRetryUsed = true;
            var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(300) };
            timer.Tick += async (_, _) =>
            {
                try
                {
                    timer.Stop();
                    StartupBanner.ActionButton = null;
                    StartupBanner.IsOpen = false;
                    StartupDiag.Mark("startup_retry");
                    _startupStarted = false;
                    await BeginStartupAsync();
                }
                catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRetryTimer"); }
            };
            timer.Start();
        }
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
                var r = _svc.IadeWorkspace?.ImportFile(path);
                if (r is not null)
                {
                    var fileName = Path.GetFileName(path);
                    _activationNotice = r.Ok
                        ? UxText.Format("UxCode_MainWindow_ActivationImportedFormat", fileName)
                        : UxText.Format("UxCode_MainWindow_ActivationImportFailedFormat", fileName);
                    RenderModeText();
                }
            }
            catch (Exception ex)
            {
                StartupDiag.Mark("activation_deliver_failed", new() { ["error"] = ex.GetType().Name });
            }
        }
    }

    private void OnSearch(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SearchPage), _svc);
    private void OnCommands(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CommandPalettePage), _svc);
    private void OnCommandAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        ToggleGlobalSearch();
        args.Handled = true;
    }
    private void OnLibrary(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(LibraryPage), _svc);
    private void OnOrders(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(OrdersPage), _svc);
    private void OnAssemblyView(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AssemblyViewPage), _svc);
    private void OnNewWindow(object sender, RoutedEventArgs e) => App.OpenWindow();

    private void OnImport(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ImportPage), _svc);
    private void OnEditor(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(EditorPage), _svc);
    private void OnReader(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ReaderPage), _svc);
    private void OnOutline(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(OutlinePage), _svc);
    private void OnBlocks(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BlocksPage), _svc);
    private void OnExport(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ExportPage), _svc);
    private void OnBatch(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BatchPage), _svc);
    private void OnRecipes(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(RecipePage), _svc);
    private void OnPacks(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PackPage), _svc);
    private void OnCombo(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ComboWorkbenchPage), _svc);
    private void OnDomainPack(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DomainPackWizardPage), _svc);

    private void OnRefs(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ReferenceImpactPage), _svc);
    private void OnPackages(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PackageSourcePage), _svc);

    private void OnModeler(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ObjectModelerPage), _svc);
    private void OnDataset(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DatasetPage), _svc);
    private void OnNumber(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(NumberPage), _svc);
    private void OnMapping(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MappingPage), _svc);
    private void OnDeliveryForm(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DeliveryFormPage), _svc);
    private void OnProjection(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ProjectionPage), _svc);
    private void OnCard(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CardPage), _svc);
    private void OnQa(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(QaPage), _svc);
    private void OnConsistency(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ConsistencyPage), _svc);
    private void OnFormTemplates(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(FormTemplatePage), _svc);
    private void OnStart(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(StartPage), _svc);
    private void OnFormPreview(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(FormPreviewPage), _svc);
    private void OnInputLock(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(InputLockPage), _svc);
    private void OnRebuild(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(RebuildPage), _svc);
    private void OnImpact(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ImpactPage), _svc);
    private void OnEnvironment(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(EnvironmentPage), _svc);
    private void OnProvider(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ProviderPage), _svc);
    private void OnLocalModel(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(LocalModelPage), _svc);
    private void OnAiLedger(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AiLedgerPage), _svc);
    private void OnOfflineTaskPackage(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(OfflineTaskPackagePage), _svc);
    private void OnReadingSet(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ReadingSetPage), _svc);
    private void OnEvidenceGap(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(EvidenceGapPage), _svc);
    private void OnTaskCenter(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(TaskCenterPage), _svc);
    private void OnMyActions(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MyActionsPage), _svc);
    private void OnProtectionLock(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ProtectionLockPage), _svc);
    private void OnWorkspaceBundle(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(WorkspaceBundlePage), _svc);
    private void OnHumanConfirm(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(HumanConfirmPage), _svc);
    private void OnVariables(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(VariablesPage), _svc);
    private void OnSlotTasks(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SlotTasksPage), _svc);
    private void OnCandidates(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CandidatesPage), _svc);
    private void OnAiActions(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AiActionsPage), _svc);
    private void OnContext(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ContextPage), _svc);
    private void OnConstraint(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ConstraintPage), _svc);
    private void OnRegression(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(RegressionPage), _svc);
    private void OnDiff(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DiffPage), _svc);
    private void OnProjectionSpec(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ProjectionSpecPage), _svc);
    private void OnStale(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(StalePage), _svc);
    private void OnPoint(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PointPage), _svc);
    private void OnLength(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(LengthPage), _svc);
    private void OnWorkbench(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(WorkbenchPage), _svc);
    private void OnIade(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(IadePage), _svc);
    private void OnValidate(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ValidationPage), _svc);
    private void OnSecurity(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SecurityPage), _svc);
    private void OnMerge(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MergePage), _svc);
    private void OnIncremental(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(IncrementalPage), _svc);

    private void OnModeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (ModeText is null || CCOSNav is null) return;
        ApplyMode((ModeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "Expert");
    }

    private void ApplyMode(string mode)
    {
        _mode = mode;
        ApplyLegacyVisibility();
        ApplyScreenshotMode();
        if (ExpertWorkbenchPanel.Visibility == Visibility.Visible) ApplyExpertFilter(ExpertFilterBox.Text);
        RenderModeText();
    }

    /// <summary>旧 77 按钮的模式可见性（仍在专家工作台内按 Quick/Studio/Expert 筛选；审计面另有开关）。</summary>
    private void ApplyLegacyVisibility()
    {
        var quick = _mode == "Quick";
        var expert = _mode == "Expert";
        var advanced = new[] { PacksNav, BatchNav, RecipesNav, SearchNav, CommandsNav, BoardNav, PerfNav, StyleNav, ShareNav, BackupNav, OrdersNav, AssemblyViewNav, ComboNav, DomainPackNav, RefsNav, PackagesNav, ModelerNav, DatasetNav, MappingNav, DeliveryFormNav, ProjectionNav, CardNav, QaNav, ConsistencyNav, FormTemplatesNav, StartNav, FormPreviewNav, InputLockNav, ImpactNav, RebuildNav, EnvironmentNav, SlotTasksNav, CandidatesNav, AiActionsNav, LocalModelNav, AiLedgerNav, OfflineTaskPackageNav, ReadingSetNav, EvidenceGapNav, TaskCenterNav, MyActionsNav, ProtectionLockNav, WorkspaceBundleNav, HumanConfirmNav, ContextNav, ConstraintNav, ProviderNav, VariablesNav, RegressionNav, DiffNav, ProjectionSpecNav, NumberNav, StaleNav, PointNav, LengthNav };
        var expertOnly = new[] { CCOSNav, IADENav, AgentNav, MergeNav, IncrementalNav, AINav, TranslateNav, SecurityNav, PortableNav, MigrationNav, DeliveryNav };
        foreach (var button in advanced) button.Visibility = quick ? Visibility.Collapsed : Visibility.Visible;
        foreach (var button in expertOnly) button.Visibility = expert ? Visibility.Visible : Visibility.Collapsed;
        // 验收/审计面：默认关闭；打开后才显示（与 Quick/Studio/Expert 无关）。
        foreach (var button in new[] { ValidateNav })
            button.Visibility = AppSettings.ShowAuditSurface ? Visibility.Visible : Visibility.Collapsed;
    }

    private void SetCoreState(CoreLoadState state, string? abi = null, string? failure = null)
    {
        _coreState = state;
        _coreAbi = abi;
        _coreFailure = failure;
        RenderModeText();
        if (state == CoreLoadState.Ready) OnCoreReadyForActionHistory();
    }

    /// <summary>P0-4：唯一写 ModeText 的地方。三态 = Idle / Loading / Ready；失败挂在 Idle 上显示 Degraded。</summary>
    private void RenderModeText()
    {
        var text = _mode + UxText.Get("UxCode_MainWindow_ModeSuffix");
        if (_coreState == CoreLoadState.Loading)
            text += UxText.Get("UxCode_MainWindow_ModeLoading");
        else if (_coreState == CoreLoadState.Ready)
        {
            // P2-4：截图模式不显示内部 ABI 编号（普通模式保持原样）。
            if (!AppSettings.ScreenshotMode)
                text += UxText.Get("UxCode_MainWindow_ModeAbiSuffix") + (_coreAbi ?? "");
        }
        else if (!string.IsNullOrEmpty(_coreFailure))
            text += UxText.Get("UxCode_MainWindow_ModeDegraded");
        else
            text += UxText.Get("UxCode_MainWindow_ModeIdle");
        if (!AppSettings.ScreenshotMode && !string.IsNullOrEmpty(_activationNotice)) text += " · " + _activationNotice;
        ModeText.Text = text;
    }

    private void OnAi(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AiPage), _svc);
    private void OnTranslate(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(TranslatePage), _svc);
    private void OnAgent(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AgentPage), _svc);
    private void OnCcos(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CcosPage), _svc);
    private void OnBoard(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BoardPage), _svc);
    private void OnPerf(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PerformancePage), _svc);
    private void OnStyle(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(StylePage), _svc);
    private void OnShare(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SharePage), _svc);
    private void OnPortable(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PortablePage), _svc);
    private void OnMigration(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MigrationPage), _svc);
    private void OnDelivery(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DeliveryPage), _svc);
    private void OnBackup(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BackupPage), _svc);
    private void OnSettings(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SettingsPage), _svc);
}
