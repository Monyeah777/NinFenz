using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using Windows.System;

namespace NFStudio.App;

/// <summary>
/// P1-5 自适应主窗（partial）：宽度 &gt;= ShellLayout.DockedMinWidth 时导航停靠（可整栏收起）；
/// 更窄时第 0 列收为 0、导航改为覆盖在内容上的抽屉；Esc / 点遮罩 / 导航 / Ctrl+B 可收。
/// 只动壳层：8 primary + 专家工作台 + ⌘K 覆盖层的既有接线不变。
/// </summary>
public sealed partial class MainWindow
{
    private bool _navCollapsedByUser;
    private bool _drawerOpen;
    private bool _shellLayoutReady;
    private ShellNavMode _shellMode = ShellNavMode.Docked;

    private void OnRootGridSizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (e.NewSize.Width > 0) ApplyShellLayout(e.NewSize.Width);
    }

    /// <summary>按窗口宽度解析并套用导航几何；只写列宽/可见性，不触碰页面与覆盖层内容。</summary>
    private void ApplyShellLayout(double windowWidth)
    {
        if (windowWidth <= 0) return;
        var state = ShellLayout.Resolve(windowWidth, _navCollapsedByUser, _drawerOpen);
        if (state.Mode == ShellNavMode.Docked) _drawerOpen = false;
        _shellMode = state.Mode;
        _shellLayoutReady = true;
        ActionStatusText.MaxWidth = Math.Clamp(windowWidth - state.NavColumnWidth - 550 * AppSettings.FontScalePercent / 100.0, 0, 360);
        DrawerBack.Visibility = state.IsOverlay ? Visibility.Visible : Visibility.Collapsed;
        DrawerBack.Content = UxText.Get("UxCode_MainWindowResponsive_NavCloseDrawer");
        AutomationProperties.SetName(DrawerBack, (string)DrawerBack.Content);
        NavColumn.Width = new GridLength(state.NavColumnWidth);
        NavHost.Width = state.NavPaneWidth;
        NavHost.Visibility = state.NavVisible ? Visibility.Visible : Visibility.Collapsed;
        NavDrawerScrim.Visibility = state.IsOverlay ? Visibility.Visible : Visibility.Collapsed;
        UpdateNavToggleUi(state);
    }

    private void UpdateNavToggleUi(ShellLayoutState state)
    {
        string label;
        string tip;
        if (state.Mode == ShellNavMode.Docked)
        {
            label = state.NavVisible ? UxText.Get("UxCode_MainWindowResponsive_NavCollapse") : UxText.Get("UxCode_MainWindowResponsive_NavExpand");
            tip = state.NavVisible ? UxText.Get("UxCode_MainWindowResponsive_NavCollapseTip") : UxText.Get("UxCode_MainWindowResponsive_NavExpandTip");
        }
        else
        {
            label = state.NavVisible ? UxText.Get("UxCode_MainWindowResponsive_NavCloseDrawer") : UxText.Get("UxCode_MainWindowResponsive_NavOpenDrawer");
            tip = state.NavVisible ? UxText.Get("UxCode_MainWindowResponsive_NavCloseDrawerTip") : UxText.Get("UxCode_MainWindowResponsive_NavDrawerTip");
        }
        NavToggleButton.Content = "☰ " + label;
        AutomationProperties.SetName(NavToggleButton, tip);
        ToolTipService.SetToolTip(NavToggleButton, tip);
    }

    private void OnNavToggleClick(object sender, RoutedEventArgs e) => ToggleNavigationPane();

    private void OnDrawerBack(object sender, RoutedEventArgs e) => CloseNavDrawer(focusToggle: true);

    private void OnNavToggleAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (IsFocusOutsideRootForShortcut()) return;
        ToggleNavigationPane();
        args.Handled = true;
    }

    private void ToggleNavigationPane()
    {
        if (_shellMode == ShellNavMode.Docked) _navCollapsedByUser = !_navCollapsedByUser;
        else _drawerOpen = !_drawerOpen;
        ApplyShellLayout(RootGrid.ActualWidth);
        if (_shellMode != ShellNavMode.Drawer) return;
        if (_drawerOpen) FocusFirstPrimaryNavItem();
        else NavToggleButton.Focus(FocusState.Programmatic);
    }

    private void FocusFirstPrimaryNavItem()
    {
        if (PrimaryNavPanel.Children.Count > 0 && PrimaryNavPanel.Children[0] is Button first)
            first.Focus(FocusState.Programmatic);
    }

    private void OnNavScrimTapped(object sender, TappedRoutedEventArgs e) => CloseNavDrawer(focusToggle: true);

    private void OnRootKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape) return;
        if (CommandSearchOverlay.Visibility == Visibility.Visible || ExpertWorkbenchPanel.Visibility == Visibility.Visible || HelpOverlay.Visibility == Visibility.Visible)
        {
            CloseOverlays(restoreFocus: true);
            e.Handled = true;
            return;
        }
        if (_shellMode != ShellNavMode.Drawer || !_drawerOpen) return;
        CloseNavDrawer(focusToggle: true);
        e.Handled = true;
    }

    /// <summary>关闭窄窗抽屉（宽窗停靠态不受影响）；可由遮罩、Esc 或 overlay 接管调用。</summary>
    private void CloseNavDrawer(bool focusToggle = false)
    {
        if (!_drawerOpen) return;
        _drawerOpen = false;
        if (_shellLayoutReady) ApplyShellLayout(RootGrid.ActualWidth);
        if (focusToggle) NavToggleButton.Focus(FocusState.Programmatic);
    }

    /// <summary>壳层工具条上的当前位置（让抽屉/折叠导航下的用户仍知道「我在哪」）。</summary>
    private void UpdateShellContext(string pageKey)
    {
        var title = AppNavigation.TitleForPageKey(pageKey);
        ShellContextText.Text = string.IsNullOrWhiteSpace(title) ? pageKey : title;
    }
}
