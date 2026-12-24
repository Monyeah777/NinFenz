namespace NFStudio.App.Core;

/// <summary>P1-5 主窗导航的两种呈现：宽窗停靠（Docked）/ 窄窗抽屉（Drawer）。</summary>
public enum ShellNavMode { Docked, Drawer }

/// <summary>P1-5 一次窗口宽度解析后的导航几何（纯值，便于单测）。</summary>
public readonly record struct ShellLayoutState(
    ShellNavMode Mode,
    bool NavVisible,
    bool IsOverlay,
    double NavColumnWidth,
    double NavPaneWidth);

/// <summary>
/// P1-5 自适应主窗几何（纯逻辑，可脱离 WinUI 单测）。
/// - 窗口宽 &gt;= DockedMinWidth：导航停靠在第 0 列（208），用户可整栏收起为 0 宽；
/// - 窗口宽 &lt; DockedMinWidth：第 0 列宽 0（内容占满），导航按需以 300 宽抽屉覆盖在内容上方；
/// - 抽屉不占列宽，打开/关闭不引起内容重排；停靠折叠偏好与抽屉开合互不干扰。
/// </summary>
public static class ShellLayout
{
    /// <summary>停靠阈（有效像素，含标题栏）：1366 宽屏可用，1366×768 下默认窗口 1092 宽走抽屉。</summary>
    public const double DockedMinWidth = 1100;
    public const double DockedNavWidth = 208;
    public const double DrawerWidth = 300;
    public const double DesignWidth = 1366;
    public const double DesignHeight = 768;
    public const double TitleBarHeight = 32;
    public const double ShellBarHeight = 36;
    /// <summary>判定「可用」的设计底线：主内容区不低于 880×600（1366×768 实测 1158×700）。</summary>
    public const double MinUsableContentWidth = 880;
    public const double MinUsableContentHeight = 600;

    public static ShellNavMode ModeFor(double windowWidth)
        => windowWidth >= DockedMinWidth ? ShellNavMode.Docked : ShellNavMode.Drawer;

    public static ShellLayoutState Resolve(double windowWidth, bool navCollapsed, bool drawerOpen)
    {
        var width = double.IsNaN(windowWidth) || double.IsInfinity(windowWidth) ? 0 : Math.Max(0, windowWidth);
        if (ModeFor(width) == ShellNavMode.Docked)
        {
            var visible = !navCollapsed;
            var column = visible ? DockedNavWidth : 0;
            return new ShellLayoutState(ShellNavMode.Docked, visible, false, column, column);
        }
        var pane = drawerOpen ? Math.Min(DrawerWidth, width) : 0;
        return new ShellLayoutState(ShellNavMode.Drawer, drawerOpen, drawerOpen, 0, pane);
    }

    /// <summary>主内容栏实际宽度：停靠时扣掉导航列，抽屉模式/收起时占满。</summary>
    public static double ContentWidth(double windowWidth, ShellLayoutState state)
        => Math.Max(0, windowWidth - state.NavColumnWidth);

    /// <summary>主内容栏可用高度：扣掉自绘标题栏（32）与壳层工具条（36）。</summary>
    public static double ContentHeight(double windowHeight)
        => Math.Max(0, windowHeight - TitleBarHeight - ShellBarHeight);

    /// <summary>设计基线：1366×768 窗口在默认（导航停靠展开）状态下主内容区仍达 880×600 底线。</summary>
    public static bool IsUsableAt(double windowWidth, double windowHeight)
    {
        var state = Resolve(windowWidth, navCollapsed: false, drawerOpen: false);
        return ContentWidth(windowWidth, state) >= MinUsableContentWidth
            && ContentHeight(windowHeight) >= MinUsableContentHeight;
    }
}
