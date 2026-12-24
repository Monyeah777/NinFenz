using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>P1-5 自适应主窗几何单测：1366×768 可用、窄窗抽屉、停靠主栏可收。</summary>
internal static class ShellLayoutTests
{
    public static void Run(Action<bool, string> check)
    {
        // 宽度分档：1366 停靠；默认窗口 1092（1366×768 工作区上的默认放置）与 960 最小窗走抽屉。
        check(ShellLayout.ModeFor(1366) == ShellNavMode.Docked, "shell: 1366 docks the nav");
        check(ShellLayout.ModeFor(ShellLayout.DockedMinWidth) == ShellNavMode.Docked, "shell: threshold docks (inclusive)");
        check(ShellLayout.ModeFor(ShellLayout.DockedMinWidth - 1) == ShellNavMode.Drawer, "shell: below threshold is a drawer");
        check(ShellLayout.ModeFor(1092) == ShellNavMode.Drawer, "shell: 1092 default placement is a drawer");
        check(ShellLayout.ModeFor(960) == ShellNavMode.Drawer, "shell: min window is a drawer");
        check(ShellLayout.ModeFor(0) == ShellNavMode.Drawer, "shell: zero width is a drawer");

        // 1366×768：停靠展开时主内容 1158×700，满足 880×600 底线。
        var wide = ShellLayout.Resolve(1366, navCollapsed: false, drawerOpen: false);
        check(wide.Mode == ShellNavMode.Docked && wide.NavVisible && !wide.IsOverlay, "shell: 1366 default is docked + visible, not overlay");
        check(wide.NavColumnWidth == 208 && wide.NavPaneWidth == 208, "shell: docked nav is 208 wide");
        check(ShellLayout.ContentWidth(1366, wide) == 1158, "shell: 1366 content width is 1158");
        check(ShellLayout.ContentHeight(768) == 700, "shell: 768 content height is 700 after title+shell bars");
        check(ShellLayout.IsUsableAt(ShellLayout.DesignWidth, ShellLayout.DesignHeight), "shell: 1366x768 meets the usable floor");
        check(!ShellLayout.IsUsableAt(800, 600), "shell: too narrow/short is not called usable");

        // 宽窗「收起导航」：列宽 0、导航隐藏、内容占满；偏好只影响停靠态。
        var collapsed = ShellLayout.Resolve(1366, navCollapsed: true, drawerOpen: false);
        check(collapsed.Mode == ShellNavMode.Docked && !collapsed.NavVisible && !collapsed.IsOverlay, "shell: collapsed docked nav is hidden, not overlay");
        check(collapsed.NavColumnWidth == 0 && collapsed.NavPaneWidth == 0, "shell: collapsed docked nav frees its column");
        check(ShellLayout.ContentWidth(1366, collapsed) == 1366, "shell: collapsed nav gives content full width");

        // 抽屉关闭：列宽 0 且不显示；抽屉打开：列宽仍 0，覆盖层 300 宽，内容宽度不变（不重排）。
        var shut = ShellLayout.Resolve(1092, navCollapsed: false, drawerOpen: false);
        check(shut.Mode == ShellNavMode.Drawer && !shut.NavVisible && !shut.IsOverlay && shut.NavPaneWidth == 0, "shell: drawer closed has no pane");
        check(shut.NavColumnWidth == 0 && ShellLayout.ContentWidth(1092, shut) == 1092, "shell: drawer mode never squeezes content");
        var open = ShellLayout.Resolve(1092, navCollapsed: false, drawerOpen: true);
        check(open.Mode == ShellNavMode.Drawer && open.NavVisible && open.IsOverlay, "shell: open drawer is visible overlay");
        check(open.NavColumnWidth == 0 && open.NavPaneWidth == 300, "shell: open drawer keeps column 0 and is 300 wide");
        check(ShellLayout.ContentWidth(1092, open) == 1092, "shell: open drawer does not reflow content");

        // 两个状态互不污染：宽窗收起偏好不影响窄窗抽屉；宽窗时抽屉标志被忽略。
        var narrowWithPref = ShellLayout.Resolve(1092, navCollapsed: true, drawerOpen: true);
        check(narrowWithPref.NavVisible && narrowWithPref.NavPaneWidth == 300, "shell: docked collapse pref does not hide narrow drawer");
        var wideWithDrawerFlag = ShellLayout.Resolve(1366, navCollapsed: false, drawerOpen: true);
        check(wideWithDrawerFlag.NavVisible && !wideWithDrawerFlag.IsOverlay && wideWithDrawerFlag.NavColumnWidth == 208, "shell: drawer flag ignored when docked");

        // 极窄窗：抽屉不超过窗口宽度，不渲染到屏幕外。
        check(ShellLayout.Resolve(240, false, true).NavPaneWidth == 240, "shell: drawer clamps to window width");
        check(ShellLayout.Resolve(240, false, false).NavPaneWidth == 0, "shell: closed drawer has zero pane even when tiny");
        check(ShellLayout.Resolve(double.NaN, false, true).Mode == ShellNavMode.Drawer, "shell: NaN width falls back to drawer");
        check(ShellLayout.Resolve(-10, false, true).NavPaneWidth == 0, "shell: negative width yields no pane");
    }
}
