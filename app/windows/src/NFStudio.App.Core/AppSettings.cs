using System.Text.Json;

namespace NFStudio.App.Core;

/// <summary>
/// 本机偏好（JSON，随数据目录走）。当前只有一项：验收/审计面是否显示。
/// 默认关闭：门禁与校验在后台静默运行（fail-closed），界面上不摆审计面板——
/// 底座的卖点是产线，审计是保险丝，不是发动机。
/// </summary>
public static class AppSettings
{
    private static bool _loaded;
    private static bool _showAuditSurface;
    private static bool _homeOnboardingDone;
    private static bool _screenshotMode;
    private static bool _workbenchSnapGuides = true;
    private static int _workbenchAdeGranularity;
    private static string _theme = AppearanceOptions.ThemeSystem;
    private static string _density = AppearanceOptions.DensityComfortable;
    private static int _fontScalePercent = AppearanceOptions.DefaultFontScalePercent;
    private static string _motion = AppearanceOptions.MotionSystem;
    private static List<string> _recentPages = new();
    private static string? _recentOrderPath;
    private static string? _recentOrderTitle;
    private static string _lastDeliveryFormId = "";
    private static string? _path;

    /// <summary>设置变化时触发（界面据此重排导航）。</summary>
    public static event Action? Changed;

    public static bool ShowAuditSurface
    {
        get { EnsureLoaded(); return _showAuditSurface; }
    }

    private static string FilePath => _path ??= Path.Combine(HomePaths.DataHome(), "settings.json");

    /// <summary>UX P1-1：首次运行 3 步导览是否已经完成/跳过（settings.json 标记；只出现一次）。</summary>
    public static bool HomeOnboardingDone
    {
        get { EnsureLoaded(); return _homeOnboardingDone; }
    }

    /// <summary>UX P2-4：可分享截图模式（隐藏证据/内部编号的壳层与页面展示；默认关闭，随 settings.json 持久化）。</summary>
    public static bool ScreenshotMode
    {
        get { EnsureLoaded(); return _screenshotMode; }
    }

    /// <summary>Workbench ADE node snap guides: persisted preference, default true when settings are missing.</summary>
    public static bool WorkbenchSnapGuides
    {
        get { EnsureLoaded(); return _workbenchSnapGuides; }
    }

    public static void SetWorkbenchSnapGuides(bool value)
    {
        EnsureLoaded();
        if (_workbenchSnapGuides == value) return;
        _workbenchSnapGuides = value;
        Save();
        Changed?.Invoke();
    }

    /// <summary>P12: last ADE granularity filter index; a view preference, never business content.</summary>
    public static int WorkbenchAdeGranularity
    {
        get { EnsureLoaded(); return _workbenchAdeGranularity; }
    }

    /// <summary>p31: remember the last chosen delivery form; a convenience default, never forced content.</summary>
    public static string LastDeliveryFormId
    {
        get { EnsureLoaded(); return _lastDeliveryFormId; }
    }

    public static void SetLastDeliveryFormId(string? value)
    {
        EnsureLoaded();
        var next = (value ?? "").Trim();
        if (_lastDeliveryFormId == next) return;
        _lastDeliveryFormId = next;
        Save();
        Changed?.Invoke();
    }

    public static void SetWorkbenchAdeGranularity(int value)
    {
        EnsureLoaded();
        var next = Math.Clamp(value, 0, 10);
        if (_workbenchAdeGranularity == next) return;
        _workbenchAdeGranularity = next;
        Save();
        Changed?.Invoke();
    }

    /// <summary>开/关截图模式：只写偏好并通知界面重排；不写任何核心对象。</summary>
    public static void SetScreenshotMode(bool value)
    {
        EnsureLoaded();
        if (_screenshotMode == value) return;
        _screenshotMode = value;
        Save();
        Changed?.Invoke();
    }

    /// <summary>工具条开关的语义化入口：在截图模式与普通模式之间切换。</summary>
    public static void ToggleScreenshotMode() => SetScreenshotMode(!ScreenshotMode);

    /// <summary>UX P2-1：System / Light / Dark；随 settings.json 持久化，启动即生效。</summary>
    public static string Theme
    {
        get { EnsureLoaded(); return _theme; }
    }

    /// <summary>UX P2-1：壳层密度 Comfortable / Compact（字体缩放达到 130% 时按设计规则回退舒适）。</summary>
    public static string InterfaceDensity
    {
        get { EnsureLoaded(); return _density; }
    }

    /// <summary>UX P2-1：界面字体缩放百分比（90-150，步进 10；100 为原样）。</summary>
    public static int FontScalePercent
    {
        get { EnsureLoaded(); return _fontScalePercent; }
    }

    /// <summary>UX P2-1：动效偏好 System（跟随 Windows）/ Reduce / Allow。</summary>
    public static string Motion
    {
        get { EnsureLoaded(); return _motion; }
    }

    /// <summary>切换主题并持久化；归一化后无变化则不写盘也不通知。</summary>
    public static void SetTheme(string? value)
    {
        EnsureLoaded();
        var next = AppearanceOptions.NormalizeTheme(value);
        if (_theme == next) return;
        _theme = next;
        Save();
        Changed?.Invoke();
    }

    public static void SetInterfaceDensity(string? value)
    {
        EnsureLoaded();
        var next = AppearanceOptions.NormalizeDensity(value);
        if (_density == next) return;
        _density = next;
        Save();
        Changed?.Invoke();
    }

    public static void SetFontScalePercent(int value)
    {
        EnsureLoaded();
        var next = AppearanceOptions.NormalizeFontScalePercent(value);
        if (_fontScalePercent == next) return;
        _fontScalePercent = next;
        Save();
        Changed?.Invoke();
    }

    public static void SetMotion(string? value)
    {
        EnsureLoaded();
        var next = AppearanceOptions.NormalizeMotion(value);
        if (_motion == next) return;
        _motion = next;
        Save();
        Changed?.Invoke();
    }

    /// <summary>记下导览已完成/跳过（幂等；不触发 Changed，不重排导航）。</summary>
    public static void CompleteHomeOnboarding()
    {
        EnsureLoaded();
        if (_homeOnboardingDone) return;
        _homeOnboardingDone = true;
        Save();
    }

    /// <summary>测试钩子：指向临时 settings 文件并清空内存态（仅 Core 测试程序集可见）。</summary>
    internal static void ResetForTests(string settingsPath)
    {
        _path = settingsPath;
        _loaded = false;
        _showAuditSurface = false;
        _homeOnboardingDone = false;
        _screenshotMode = false;
        _theme = AppearanceOptions.ThemeSystem;
        _density = AppearanceOptions.DensityComfortable;
        _fontScalePercent = AppearanceOptions.DefaultFontScalePercent;
        _motion = AppearanceOptions.MotionSystem;
        _recentPages = new List<string>();
        _recentOrderPath = null;
        _recentOrderTitle = null;
    }

    /// <summary>P0-2 最近访问的页面类型名（最新在前，最多 AppNavigation.MaxRecent 条；随 settings.json 持久化）。</summary>
    public static IReadOnlyList<string> RecentPages
    {
        get { EnsureLoaded(); return _recentPages.ToList(); }
    }

    /// <summary>记一次页面访问：置顶、去重、截断；只写偏好文件，不触发 Changed（避免重排导航）。</summary>
    public static void RecordRecentPage(string pageKey)
    {
        if (string.IsNullOrWhiteSpace(pageKey)) return;
        EnsureLoaded();
        _recentPages.Remove(pageKey);
        _recentPages.Insert(0, pageKey);
        if (_recentPages.Count > AppNavigation.MaxRecent)
            _recentPages.RemoveRange(AppNavigation.MaxRecent, _recentPages.Count - AppNavigation.MaxRecent);
        Save();
    }

    /// <summary>P5: the page name alone cannot reopen OrderDetailPage; remember the last concrete order path.</summary>
    public static string? RecentOrderPath
    {
        get { EnsureLoaded(); return _recentOrderPath; }
    }

    public static string? RecentOrderTitle
    {
        get { EnsureLoaded(); return _recentOrderTitle; }
    }

    public static void RecordRecentOrderPath(string? orderPath)
    {
        if (string.IsNullOrWhiteSpace(orderPath)) return;
        EnsureLoaded();
        if (string.Equals(_recentOrderPath, orderPath, StringComparison.Ordinal)) return;
        _recentOrderPath = orderPath;
        _recentOrderTitle = null;
        Save();
    }

    public static void RecordRecentOrderTitle(string? title)
    {
        if (string.IsNullOrWhiteSpace(title)) return;
        EnsureLoaded();
        if (string.Equals(_recentOrderTitle, title, StringComparison.Ordinal)) return;
        _recentOrderTitle = title;
        Save();
    }

    public static void SetShowAuditSurface(bool value)
    {
        EnsureLoaded();
        if (_showAuditSurface == value) return;
        _showAuditSurface = value;
        Save();
        Changed?.Invoke();
    }

    private static void EnsureLoaded()
    {
        if (_loaded) return;
        _loaded = true;
        try
        {
            if (!File.Exists(FilePath)) return;
            var doc = JsonSerializer.Deserialize<Model>(File.ReadAllText(FilePath));
            if (doc is not null)
            {
                _showAuditSurface = doc.ShowAuditSurface;
                _homeOnboardingDone = doc.HomeOnboardingDone;
                _screenshotMode = doc.ScreenshotMode;

                _workbenchSnapGuides = doc.WorkbenchSnapGuides ?? true;
                _workbenchAdeGranularity = Math.Clamp(doc.WorkbenchAdeGranularity ?? 0, 0, 10);
                _lastDeliveryFormId = string.IsNullOrWhiteSpace(doc.LastDeliveryFormId) ? "" : doc.LastDeliveryFormId.Trim();
                _theme = AppearanceOptions.NormalizeTheme(doc.Theme);
                _density = AppearanceOptions.NormalizeDensity(doc.Density);
                _fontScalePercent = AppearanceOptions.NormalizeFontScalePercent(doc.FontScalePercent ?? AppearanceOptions.DefaultFontScalePercent);
                _motion = AppearanceOptions.NormalizeMotion(doc.Motion);
                if (doc.RecentPages is not null)
                    _recentPages = doc.RecentPages.Where(p => !string.IsNullOrWhiteSpace(p)).Distinct().Take(AppNavigation.MaxRecent).ToList();
                _recentOrderPath = string.IsNullOrWhiteSpace(doc.RecentOrderPath) ? null : doc.RecentOrderPath;
                _recentOrderTitle = string.IsNullOrWhiteSpace(doc.RecentOrderTitle) ? null : doc.RecentOrderTitle;
            }
        }
        catch
        {
            // 坏文件按默认值处理；不因为偏好读不出来挡住启动。
            _showAuditSurface = false;
            _screenshotMode = false;
            _theme = AppearanceOptions.ThemeSystem;
            _density = AppearanceOptions.DensityComfortable;
            _fontScalePercent = AppearanceOptions.DefaultFontScalePercent;
            _motion = AppearanceOptions.MotionSystem;
            _recentOrderPath = null;
            _recentOrderTitle = null;
            _lastDeliveryFormId = "";
        }
    }

    private static void Save()
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(FilePath).Require());
            AtomicFile.WriteAllText(FilePath, JsonSerializer.Serialize(new Model { ShowAuditSurface = _showAuditSurface, RecentPages = _recentPages, RecentOrderPath = _recentOrderPath, RecentOrderTitle = _recentOrderTitle, HomeOnboardingDone = _homeOnboardingDone, ScreenshotMode = _screenshotMode, WorkbenchSnapGuides = _workbenchSnapGuides, WorkbenchAdeGranularity = _workbenchAdeGranularity, Theme = _theme, Density = _density, FontScalePercent = _fontScalePercent, Motion = _motion, LastDeliveryFormId = _lastDeliveryFormId },
                new JsonSerializerOptions { WriteIndented = true }));
        }
        catch
        {
            // 偏好写不进去不阻断使用（下次启动回到默认关闭）。
        }
    }

    private sealed class Model
    {
        public bool ShowAuditSurface { get; set; }
        public List<string>? RecentPages { get; set; }
        public string? RecentOrderPath { get; set; }
        public string? RecentOrderTitle { get; set; }
        public bool HomeOnboardingDone { get; set; }
        public bool ScreenshotMode { get; set; }
        public bool? WorkbenchSnapGuides { get; set; }
        public int? WorkbenchAdeGranularity { get; set; }
        public string? Theme { get; set; }
        public string? Density { get; set; }
        public int? FontScalePercent { get; set; }
        public string? Motion { get; set; }
        public string? LastDeliveryFormId { get; set; }
    }
}
