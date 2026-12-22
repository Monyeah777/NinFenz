using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.Windows.AppLifecycle;
using Microsoft.UI.Windowing;
using NFStudio.App.Core;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace NFStudio.App;

public partial class App : Application
{
    public static Window? MainWindow { get; private set; }
    private static readonly List<Window> Windows = new();
    private Window? _window;
    private Window? _primaryWindow;
    private static bool _handlingUnhandled;
    private AppInstance? _mainInstance;
    private static System.Threading.Timer? _lockTimer;
    private readonly Dictionary<ulong, Window> _windowRegistry = new();
    private ActivationRequest? _pendingActivation;

    public static App Instance => (App)Application.Current;
    public static string? StartupNotice { get; private set; }

    /// <summary>仅排障用：NFSTUDIO_BOOT_DEBUG=1 时才写 %TEMP% 的启动调试日志（默认关闭）。</summary>
    private static void BootDebug(string text)
    {
        if (Environment.GetEnvironmentVariable("NFSTUDIO_BOOT_DEBUG") != "1") return;
        try { File.AppendAllText(Path.Combine(Path.GetTempPath(), "nfstudio-boot-debug.log"), DateTimeOffset.Now.ToString("O") + " " + text + "\n"); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    public App()
    {
        BootDebug("App ctor enter; NFSTUDIO_HOME=" + Environment.GetEnvironmentVariable("NFSTUDIO_HOME"));
        try
        {
            var resolved = HomePaths.Resolve();
            BootDebug("resolved=" + resolved.Root + " source=" + resolved.Source);
            Directory.CreateDirectory(resolved.Root);
            StartupNotice = HomePaths.MigrateLegacyIfNeeded(resolved.Root);
            HomePaths.EnsureLayout(resolved.Root);
            StartupDiag.Init(resolved.Root);
            StartupDiag.Mark("app_ctor_begin", new() { ["data_source"] = resolved.Source });
            if (!TrySingleInstance(resolved.Root)) return;
            if (!HomePaths.AcquireLock(resolved.Root))
            {
                StartupDiag.Mark("root_lock_held");
                Environment.Exit(2);
                return;
            }
            try { HomePaths.RunMaintenance(resolved.Root); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            AppDomain.CurrentDomain.ProcessExit += (_, _) => { try { HomePaths.ReleaseLock(resolved.Root); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } };
            _lockTimer = new System.Threading.Timer(_ => HomePaths.HeartbeatLock(resolved.Root), null, 30000, 30000);
        }
        catch (Exception ex)
        {
            BootDebug("App ctor preflight FAILED: " + ex);
            StartupDiag.Init(Path.Combine(Path.GetTempPath(), "NFStudio"));
            StartupDiag.WriteCrash(ex, "app_ctor");
        }
        InitializeComponent();
        StartupDiag.Mark("app_ctor_end");
        try
        {
            var scheme = Environment.GetEnvironmentVariable("NFSTUDIO_REGISTER_PROTOCOL");
            if (!string.IsNullOrWhiteSpace(scheme))
            {
                var exePath = Environment.ProcessPath ?? Process.GetCurrentProcess().MainModule?.FileName ?? "";
                ActivationRegistrationManager.RegisterForProtocolActivation(scheme, exePath + ",0", "NF Studio", exePath);
                StartupDiag.Mark("protocol_registered", new() { ["scheme"] = scheme });
            }
        }
        catch (Exception ex) { StartupDiag.Mark("protocol_register_failed", new() { ["error"] = ex.GetType().Name }); }
        UnhandledException += (_, args) =>
        {
            StartupDiag.WriteCrash(args.Exception, "unhandled_ui");
            try
            {
                var dir = HomePaths.DataHome();
                File.AppendAllText(Path.Combine(dir, "workbench-crash.log"), DateTimeOffset.Now + " " + args.Exception + Environment.NewLine);
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            if (_handlingUnhandled) return;
            args.Handled = true;
            _ = ShowUnhandledAsync(args.Exception);
        };
    }

    private static string ShortHash(string text)
    {
        var bytes = SHA256.HashData(Encoding.UTF8.GetBytes(text));
        return Convert.ToHexString(bytes).ToLowerInvariant()[..16];
    }

    private bool TrySingleInstance(string root)
    {
        var args = Environment.GetCommandLineArgs();
        if (args.Contains("--new-instance"))
        {
            StartupDiag.Mark("single_instance_skipped");
            return true;
        }
        try
        {
            var key = "NFStudio.App.Main." + ShortHash(Path.GetFullPath(root));
            var current = AppInstance.GetCurrent();
            var main = AppInstance.FindOrRegisterForKey(key);
            if (!main.IsCurrent)
            {
                StartupDiag.Mark("activation_redirected");
                main.RedirectActivationToAsync(current.GetActivatedEventArgs()).GetAwaiter().GetResult();
                Environment.Exit(0);
                return false;
            }
            _mainInstance = main;
            var uiQueue = Microsoft.UI.Dispatching.DispatcherQueue.GetForCurrentThread();
            main.Activated += (_, e) =>
            {
                var req = FromArgs(e);
                StartupDiag.Mark("activation_received", new() { ["kind"] = req.Kind, ["corr"] = req.CorrelationId });
                uiQueue?.TryEnqueue(() => Instance.HandleRedirectedActivation(req));
            };
            StartupDiag.Mark("single_instance_primary");
            return true;
        }
        catch (Exception ex)
        {
            StartupDiag.Mark("single_instance_unavailable", new() { ["error"] = ex.GetType().Name });
            return true;
        }
    }

    private static string KindName(ExtendedActivationKind kind) => kind switch
    {
        ExtendedActivationKind.File => "File",
        ExtendedActivationKind.Protocol => "Protocol",
        ExtendedActivationKind.StartupTask => "StartupTask",
        ExtendedActivationKind.Launch => "Launch",
        _ => "Unknown"
    };

    /// <summary>把 Windows App SDK 的 AppActivationArguments 归一化成 ActivationRequest（File/Protocol 保留 payload）。</summary>
    private static ActivationRequest FromArgs(AppActivationArguments a)
    {
        var kind = KindName(a.Kind);
        var payload = new List<string>();
        try
        {
            if (a.Kind == ExtendedActivationKind.File && a.Data is global::Windows.ApplicationModel.Activation.IFileActivatedEventArgs fa)
                foreach (var f in fa.Files) payload.Add(f.Path ?? "");
            else if (a.Kind == ExtendedActivationKind.Protocol && a.Data is global::Windows.ApplicationModel.Activation.IProtocolActivatedEventArgs pa)
                payload.Add(pa.Uri?.AbsoluteUri ?? "");
            else if (a.Kind == ExtendedActivationKind.Launch)
                payload.AddRange(Environment.GetCommandLineArgs().Skip(1).Where(x => !x.StartsWith("--")));
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        return new ActivationRequest(kind, payload.ToArray(), Guid.NewGuid().ToString("N"), DateTimeOffset.UtcNow.ToString("O"));
    }

    private void HandleRedirectedActivation(ActivationRequest req)
    {
        if (_primaryWindow is null)
        {
            _pendingActivation = req;
            StartupDiag.Mark("activation_queued", new() { ["kind"] = req.Kind });
            return;
        }
        try { _primaryWindow.Activate(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        DeliverActivation(req);
    }

    private void DeliverActivation(ActivationRequest req)
    {
        StartupDiag.Mark("activation_routed", new()
        {
            ["kind"] = req.Kind,
            ["corr"] = req.CorrelationId,
            ["args"] = string.Join(" ", req.Args.Select(x => Path.GetFileName(x ?? "")))
        });
        try
        {
            if (_primaryWindow is MainWindow mw) mw.DeliverActivation(req);
            else _pendingActivation = req;
        }
        catch (Exception ex) { StartupDiag.Mark("activation_delivery_failed", new() { ["error"] = ex.GetType().Name }); }
    }

    /// <summary>MainWindow 在 core 就绪后调用：消费启动早期排队的激活（pending queue）。</summary>
    public void FlushPendingActivation()
    {
        if (_pendingActivation is { } req)
        {
            _pendingActivation = null;
            DeliverActivation(req);
        }
    }

    private static async Task ShowUnhandledAsync(Exception exception)
    {
        _handlingUnhandled = true;
        try
        {
            var root = (MainWindow?.Content as FrameworkElement)?.XamlRoot;
            if (root is null) return;
            var dialog = new ContentDialog
            {
                Title = "发生未处理错误",
                Content = exception.Message + "\n\n已写入 crashes/ 与 workbench-crash.log；建议重启后再继续编辑。",
                CloseButtonText = "知道了",
                XamlRoot = root
            };
            await dialog.ShowAsync();
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        finally { _handlingUnhandled = false; }
    }

    /// <summary>async void 事件处理器的局部兜底：落 crash 日志并复用全局可见错误对话框。</summary>
    public static void ReportUiException(Exception exception, string phase)
    {
        StartupDiag.WriteCrash(exception, phase);
        try
        {
            var dir = HomePaths.DataHome();
            File.AppendAllText(Path.Combine(dir, "workbench-crash.log"), DateTimeOffset.Now + " " + exception + Environment.NewLine);
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        if (_handlingUnhandled) return;
        _ = ShowUnhandledAsync(exception);
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        StartupDiag.Mark("on_launched_begin");
        var sw = Stopwatch.StartNew();
        try
        {
            if (Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_ONLAUNCHED") == "1")
                throw new InvalidOperationException("injected on_launched failure (NFSTUDIO_FAULT_ONLAUNCHED=1)");
            ActivationRequest req;
            try
            {
                var ev = AppInstance.GetCurrent().GetActivatedEventArgs();
                req = FromArgs(ev);
                if (req.Kind == "Launch" && req.Args.Length == 0 && !string.IsNullOrWhiteSpace(args.Arguments))
                    req = req with { Args = new[] { args.Arguments } };
            }
            catch
            {
                req = new ActivationRequest("Launch", Environment.GetCommandLineArgs().Skip(1).Where(x => !x.StartsWith("--")).ToArray(),
                    Guid.NewGuid().ToString("N"), DateTimeOffset.UtcNow.ToString("O"));
            }
            StartupDiag.Mark("activation_kind", new() { ["kind"] = req.Kind, ["corr"] = req.CorrelationId });
            RouteActivation(req, sw);
        }
        catch (Exception ex)
        {
            StartupDiag.Mark("on_launched_failed", new() { ["error"] = ex.GetType().Name });
            StartupDiag.WriteCrash(ex, "on_launched");
            ShowFallbackWindow(ex);
        }
    }

    private void RouteActivation(ActivationRequest req, Stopwatch launchedAt)
    {
        if (_primaryWindow is not null)
        {
            try { _primaryWindow.Activate(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            StartupDiag.Mark("window_activated", new() { ["ms"] = launchedAt.ElapsedMilliseconds, ["existing"] = true });
            DeliverActivation(req);
            return;
        }
        StartupDiag.Mark("window_create_begin");
        var sw = Stopwatch.StartNew();
        var window = new MainWindow();
        StartupDiag.Mark("window_create_end", new() { ["ms"] = sw.ElapsedMilliseconds });
        _primaryWindow = window;
        _window = window;
        MainWindow = window;
        RegisterWindow(window, "primary");
        ApplyPlacement(window);
        HookPlacement(window);
        window.Activate();
        StartupDiag.Mark("window_activated", new() { ["ms"] = launchedAt.ElapsedMilliseconds });
        DeliverActivation(req);
    }

    private void RegisterWindow(Window window, string role)
    {
        Windows.Add(window);
        try { _windowRegistry[window.AppWindow.Id.Value] = window; } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        window.Closed += (_, _) =>
        {
            Windows.Remove(window);
            try { _windowRegistry.Remove(window.AppWindow.Id.Value); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            if (ReferenceEquals(window, _primaryWindow)) _primaryWindow = null;
            if (ReferenceEquals(window, MainWindow)) MainWindow = Windows.LastOrDefault();
        };
        StartupDiag.Mark("window_registered", new() { ["role"] = role, ["count"] = Windows.Count });
    }

    public static void OpenWindow()
    {
        try
        {
            var app = Instance;
            var window = new MainWindow();
            app.RegisterWindow(window, "secondary");
            ApplyPlacement(window);
            HookPlacement(window);
            window.Activate();
        }
        catch (Exception ex)
        {
            StartupDiag.Mark("open_window_failed", new() { ["error"] = ex.GetType().Name });
            StartupDiag.WriteCrash(ex, "open_window");
        }
    }

    private static void ShowFallbackWindow(Exception ex)
    {
        try
        {
            var w = new Window { Title = "NF Studio — 启动失败" };
            w.Content = new TextBlock
            {
                Text = "启动失败：" + ex.GetType().Name + "：" + ex.Message + "\n\n诊断：logs/startup-*.ndjson、crashes/。\n可关闭本窗后重试；详情见崩溃文件。",
                TextWrapping = TextWrapping.Wrap, Margin = new Thickness(24)
            };
            w.Activate();
            Windows.Add(w);
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    private static string PlacementPath => Path.Combine(HomePaths.DataHome(), "state", "window.json");

    private static WindowBounds? LoadPlacement()
    {
        try
        {
            if (!File.Exists(PlacementPath)) return null;
            using var doc = JsonDocument.Parse(File.ReadAllText(PlacementPath));
            var r = doc.RootElement;
            return new WindowBounds(r.GetProperty("x").GetInt32(), r.GetProperty("y").GetInt32(),
                r.GetProperty("w").GetInt32(), r.GetProperty("h").GetInt32(),
                r.TryGetProperty("maximized", out var m) && m.GetBoolean());
        }
        catch { return null; }
    }

    private static void ApplyPlacement(Window window)
    {
        try
        {
            var aw = window.AppWindow;
            var area = DisplayArea.GetFromWindowId(aw.Id, DisplayAreaFallback.Primary);
            var wa = area.WorkArea;
            var saved = LoadPlacement();
            var b = saved is null ? WindowPlacement.Default(wa.X, wa.Y, wa.Width, wa.Height)
                : WindowPlacement.Clamp(saved, wa.X, wa.Y, wa.Width, wa.Height);
            aw.MoveAndResize(new global::Windows.Graphics.RectInt32(b.X, b.Y, b.Width, b.Height));
            if (saved?.Maximized == true && aw.Presenter is OverlappedPresenter p) p.Maximize();
            StartupDiag.Mark("window_restore_placement", new() { ["restored"] = saved is not null, ["clamped_x"] = b.X, ["clamped_y"] = b.Y });
            SavePlacement(window);
        }
        catch (Exception ex)
        {
            StartupDiag.Mark("window_restore_placement_failed", new() { ["error"] = ex.GetType().Name });
        }
    }

    private static void HookPlacement(Window window)
    {
        DispatcherTimer? timer = null;
        try
        {
            window.AppWindow.Changed += (_, a) =>
            {
                if (!(a.DidPositionChange || a.DidSizeChange || a.DidPresenterChange)) return;
                timer?.Stop();
                timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) };
                timer.Tick += (_, _) => { timer?.Stop(); SavePlacement(window); };
                timer.Start();
            };
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    private static void SavePlacement(Window window)
    {
        try
        {
            var aw = window.AppWindow;
            var pos = aw.Position; var size = aw.Size;
            var max = aw.Presenter is OverlappedPresenter p && p.State == OverlappedPresenterState.Maximized;
            var path = PlacementPath;
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            var json = JsonSerializer.Serialize(new Dictionary<string, object?>
            { ["schema"] = "nfstudio-window/1", ["x"] = pos.X, ["y"] = pos.Y, ["w"] = size.Width, ["h"] = size.Height, ["maximized"] = max });
            AtomicFile.WriteAllText(path + ".tmp", json);
            File.Move(path + ".tmp", path, true);
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    public static void ApplyTheme(ElementTheme theme)
    {
        foreach (var window in Windows)
            if (window.Content is FrameworkElement root) root.RequestedTheme = theme;
    }
}
