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
        var sw = System.Diagnostics.Stopwatch.StartNew();
        StartupDiag.Mark("window_ctor_begin");
        InitializeComponent();
        StartupDiag.Mark("window_xaml_init", new() { ["ms"] = sw.ElapsedMilliseconds });
        ModeBox.SelectedIndex = 2;
        ModeBox.SelectionChanged += OnModeChanged;
        ApplyMode("Expert");
        StartupDiag.Mark("window_mode_applied", new() { ["ms"] = sw.ElapsedMilliseconds });
        // 验收/审计面是可选面：设置里打开才出现在导航里（默认关闭，门禁仍在后台静默跑）。
        _onSettingsChanged = () => ApplyMode(_mode);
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
        catch { }
        try
        {
            ExtendsContentIntoTitleBar = true;
            SetTitleBar(AppTitleBar);
        }
        catch { }
    }

    private async void OnRootGridLoaded(object sender, RoutedEventArgs e)
    {
        var sw = System.Diagnostics.Stopwatch.StartNew();
        StartupDiag.Mark("first_frame");
        // 先把 core 的异步加载发起（BeginStartupAsync 在首个 await 前只做轻量状态），再并行做 chrome 与首屏导航。
        var startupTask = BeginStartupAsync();
        ApplyChrome();
        StartupDiag.Mark("window_chrome_applied", new() { ["ms"] = sw.ElapsedMilliseconds });
        ContentFrame.Navigate(typeof(ImportPage));
        StartupDiag.Mark("first_page_navigated", new() { ["ms"] = sw.ElapsedMilliseconds });
        await startupTask;
    }

    /// <summary>v1 启动链：首帧后才做重活（core 加载/ABI/服务），失败用明示横幅进入 Degraded。</summary>
    public async Task BeginStartupAsync()
    {
        if (_startupStarted) return;
        _startupStarted = true;
        StartupDiag.Mark("orchestrator_begin");
        try
        {
            // 并行：boot 标记（读盘）与 core Ensure 同时开始；不等 boot 完成才加载 core。
            var sw = System.Diagnostics.Stopwatch.StartNew();
            var timeout = Task.Delay(15000);
            var ensureTask = Task.Run(() => AppServices.Ensure());
            bool recovery = false;
            try { recovery = await Task.Run(() => StartupDiag.BeginBoot()); } catch { }
            if (recovery)
            {
                StartupBanner.Severity = Microsoft.UI.Xaml.Controls.InfoBarSeverity.Warning;
                StartupBanner.Title = "恢复模式";
                StartupBanner.Message = "10 分钟内有多次未完成的启动：已进入恢复模式（跳过可选预热）。";
                StartupBanner.IsOpen = true;
                StartupDiag.Mark("recovery_mode");
            }
            var first = await Task.WhenAny(ensureTask, timeout);
            if (first != ensureTask)
            {
                StartupDiag.Mark("core_timeout", new() { ["ms"] = sw.ElapsedMilliseconds });
                ShowCoreFailure("核心加载超时（15s）", "仍在后台等待；可点「重试」。");
                _ = ensureTask.ContinueWith(t =>
                {
                    if (t.Status != TaskStatus.RanToCompletion || !t.Result) return;
                    DispatcherQueue.TryEnqueue(() =>
                    {
                        StartupDiag.Mark("core_ready_late", new() { ["ms"] = sw.ElapsedMilliseconds });
                        ModeText.Text = _mode + " 模式；核心 ABI " + AppServices.Workbench!.AbiVersion;
                        StartupBanner.IsOpen = false;
                        StartupDiag.CompleteBoot();
                        StartupDiag.Mark("ready");
                    });
                }, TaskScheduler.Default);
                return;
            }
            var ok = ensureTask.Result;
            StartupDiag.Mark(ok ? "core_ready" : "core_failed", new() { ["ms"] = sw.ElapsedMilliseconds });
            if (!ok)
            {
                ShowCoreFailure("核心不可用（Degraded）", AppServices.Error ?? "nf_app_core.dll 加载失败");
                return;
            }
            StartupBanner.ActionButton = null;
            StartupBanner.IsOpen = recovery;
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
            StartupDiag.CompleteBoot();
            (Application.Current as App)?.FlushPendingActivation();
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "startup_async");
            StartupDiag.Mark("startup_async_failed", new() { ["error"] = ex.GetType().Name });
            ShowCoreFailure("启动失败：" + ex.GetType().Name, ex.Message);
        }
    }

    /// <summary>核心失败的 Degraded 展示 + 「重试」动作（重试重新走 BeginStartupAsync）。</summary>
    private void ShowCoreFailure(string title, string message)
    {
        StartupBanner.Severity = Microsoft.UI.Xaml.Controls.InfoBarSeverity.Error;
        StartupBanner.Title = title;
        StartupBanner.Message = message;
        StartupBanner.IsOpen = true;
        ModeText.Text = _mode + " 模式；核心不可用（Degraded）";
        if (StartupBanner.ActionButton is null)
        {
            var retry = new Button { Content = "重试" };
            retry.Click += async (_, _) =>
            {
                StartupBanner.ActionButton = null;
                StartupBanner.IsOpen = false;
                StartupDiag.Mark("startup_retry");
                _startupStarted = false;
                await BeginStartupAsync();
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
                timer.Stop();
                StartupBanner.ActionButton = null;
                StartupBanner.IsOpen = false;
                StartupDiag.Mark("startup_retry");
                _startupStarted = false;
                await BeginStartupAsync();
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
    private void OnOrders(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(OrdersPage));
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
    private void OnCombo(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ComboWorkbenchPage));
    private void OnDomainPack(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DomainPackWizardPage));

    private void OnRefs(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ReferenceImpactPage));
    private void OnPackages(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PackageSourcePage));

    private void OnModeler(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ObjectModelerPage));
    private void OnDataset(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DatasetPage));
    private void OnNumber(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(NumberPage));
    private void OnMapping(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MappingPage));
    private void OnDeliveryForm(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DeliveryFormPage));
    private void OnProjection(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ProjectionPage));
    private void OnCard(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CardPage));
    private void OnQa(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(QaPage));
    private void OnConsistency(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ConsistencyPage));
    private void OnFormTemplates(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(FormTemplatePage));
    private void OnStart(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(StartPage));
    private void OnFormPreview(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(FormPreviewPage));
    private void OnInputLock(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(InputLockPage));
    private void OnRebuild(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(RebuildPage));
    private void OnImpact(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ImpactPage));
    private void OnEnvironment(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(EnvironmentPage));
    private void OnProvider(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ProviderPage));
    private void OnLocalModel(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(LocalModelPage));
    private void OnAiLedger(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AiLedgerPage));
    private void OnOfflineTaskPackage(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(OfflineTaskPackagePage));
    private void OnReadingSet(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ReadingSetPage));
    private void OnEvidenceGap(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(EvidenceGapPage));
    private void OnTaskCenter(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(TaskCenterPage));
    private void OnMyActions(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MyActionsPage));
    private void OnProtectionLock(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ProtectionLockPage));
    private void OnWorkspaceBundle(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(WorkspaceBundlePage));
    private void OnHumanConfirm(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(HumanConfirmPage));
    private void OnVariables(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(VariablesPage));
    private void OnSlotTasks(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SlotTasksPage));
    private void OnCandidates(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CandidatesPage));
    private void OnAiActions(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AiActionsPage));
    private void OnContext(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ContextPage));
    private void OnConstraint(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ConstraintPage));
    private void OnRegression(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(RegressionPage));
    private void OnDiff(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DiffPage));
    private void OnProjectionSpec(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ProjectionSpecPage));
    private void OnStale(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(StalePage));
    private void OnPoint(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PointPage));
    private void OnLength(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(LengthPage));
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
