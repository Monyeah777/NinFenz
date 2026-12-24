"""P1-5 adaptive shell contract: 1366x768 usable, narrow-window nav drawer, collapsible nav pane."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
P = "{http://schemas.microsoft.com/winfx/2006/xaml/presentation}"
X = "{http://schemas.microsoft.com/winfx/2006/xaml}"


def _xaml() -> str:
    return (APP / "MainWindow.xaml").read_text(encoding="utf-8")


def _by_name(root: ET.Element, name: str) -> ET.Element:
    for el in root.iter():
        if el.get(X + "Name") == name:
            return el
    raise AssertionError("MainWindow.xaml missing x:Name=" + name)


def test_shell_layout_geometry_is_pure_and_unit_tested() -> None:
    src = (CORE / "ShellLayout.cs").read_text(encoding="utf-8")
    for token in (
        "enum ShellNavMode { Docked, Drawer }",
        "DockedMinWidth = 1100",
        "DockedNavWidth = 208",
        "DrawerWidth = 300",
        "DesignWidth = 1366",
        "DesignHeight = 768",
        "public static ShellLayoutState Resolve(double windowWidth, bool navCollapsed, bool drawerOpen)",
        "public static double ContentWidth(double windowWidth, ShellLayoutState state)",
        "public static double ContentHeight(double windowHeight)",
        "public static bool IsUsableAt(double windowWidth, double windowHeight)",
    ):
        assert token in src, token
    # pure geometry: no WinUI / Windows SDK types in the helper
    assert "Microsoft.UI" not in src and "Windows." not in src
    checks = (TESTS / "ShellLayoutTests.cs").read_text(encoding="utf-8")
    for token in (
        "ShellLayout.IsUsableAt(ShellLayout.DesignWidth, ShellLayout.DesignHeight)",
        "ShellLayout.ModeFor(1092) == ShellNavMode.Drawer",
        "ShellLayout.ContentWidth(1366, wide) == 1158",
        "ShellLayout.ContentHeight(768) == 700",
        "shell: open drawer does not reflow content",
        "shell: drawer flag ignored when docked",
        "shell: drawer clamps to window width",
    ):
        assert token in checks, token
    program = (TESTS / "Program.cs").read_text(encoding="utf-8")
    assert "NFStudio.App.Core.Tests.ShellLayoutTests.Run(Check);" in program


def test_mainwindow_has_adaptive_shell_regions() -> None:
    xaml = _xaml()
    root = ET.fromstring(xaml)
    for name in (
        "NavColumn",
        "NavHost",
        "ContentHost",
        "ShellBar",
        "NavToggleButton",
        "ShellContextText",
        "NavDrawerScrim",
        "StartupBanner",
        "ContentFrame",
        "ExpertWorkbenchPanel",
        "CommandSearchOverlay",
        "PrimaryNavPanel",
        "RecentPanel",
    ):
        _by_name(root, name)
    # the 77 legacy Button baseline must not move: the new toggle is a HyperlinkButton
    assert len(root.findall(f".//{P}Button")) == 77
    root_el = _by_name(root, "RootGrid")
    assert root_el.get("SizeChanged") == "OnRootGridSizeChanged"
    assert root_el.get("KeyDown") == "OnRootKeyDown"
    assert 'Key="B" Modifiers="Control" Invoked="OnNavToggleAccelerator"' in xaml
    # Ctrl+K global search accelerator stays wired
    assert 'Key="K" Modifiers="Control" Invoked="OnCommandAccelerator"' in xaml
    nav = _by_name(root, "NavHost")
    assert nav.get("Grid.ColumnSpan") == "2"
    assert nav.get("HorizontalAlignment") == "Left"
    assert int(nav.get("Canvas.ZIndex")) == 2
    scrim = _by_name(root, "NavDrawerScrim")
    assert scrim.get("Visibility") == "Collapsed"
    assert scrim.get("Tapped") == "OnNavScrimTapped"
    assert int(scrim.get("Canvas.ZIndex")) == 1
    assert int(_by_name(root, "ExpertWorkbenchPanel").get("Canvas.ZIndex")) > 2
    assert int(_by_name(root, "CommandSearchOverlay").get("Canvas.ZIndex")) > 2
    # ShellBar sits above the InfoBar + Frame; toggle is not inside the SetTitleBar drag region
    assert _by_name(root, "StartupBanner").get("Grid.Row") == "1"
    assert _by_name(root, "ContentFrame").get("Grid.Row") == "2"
    title_bar = _by_name(root, "AppTitleBar")
    assert all(el.get(X + "Name") != "NavToggleButton" for el in title_bar.iter())
    # initial XAML state is the wide/docked layout, code switches by measured width
    assert _by_name(root, "NavColumn").get("Width") == "208"


def test_mainwindow_responsive_partial_wires_dock_drawer_and_collapse() -> None:
    cs = (APP / "MainWindow.Responsive.cs").read_text(encoding="utf-8")
    for token in (
        "ShellLayout.Resolve(windowWidth, _navCollapsedByUser, _drawerOpen)",
        "NavColumn.Width = new GridLength(state.NavColumnWidth);",
        "NavHost.Width = state.NavPaneWidth;",
        "NavHost.Visibility = state.NavVisible ? Visibility.Visible : Visibility.Collapsed;",
        "NavDrawerScrim.Visibility = state.IsOverlay ? Visibility.Visible : Visibility.Collapsed;",
        "private void OnRootGridSizeChanged(object sender, SizeChangedEventArgs e)",
        "private void OnNavToggleClick(object sender, RoutedEventArgs e) => ToggleNavigationPane();",
        "private void OnNavToggleAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)",
        "private void OnNavScrimTapped(object sender, TappedRoutedEventArgs e) => CloseNavDrawer(focusToggle: true);",
        "private void OnRootKeyDown(object sender, KeyRoutedEventArgs e)",
        "if (e.Key != VirtualKey.Escape) return;",
        "AutomationProperties.SetName(NavToggleButton, tip);",
        "ToolTipService.SetToolTip(NavToggleButton, tip);",
        "private void CloseNavDrawer(bool focusToggle = false)",
        "private void UpdateShellContext(string pageKey)",
        "if (PrimaryNavPanel.Children.Count > 0 && PrimaryNavPanel.Children[0] is Button first)",
        "if (_shellMode == ShellNavMode.Docked) _navCollapsedByUser = !_navCollapsedByUser;",
    ):
        assert token in cs, token
    nav = (APP / "MainWindow.Navigation.cs").read_text(encoding="utf-8")
    close_body = nav.split("private void CloseOverlays()", 1)[1].split("}", 1)[0]
    assert "CloseNavDrawer();" in close_body, "overlay close / navigation must also collapse the drawer"
    assert "UpdateShellContext(e.SourcePageType.Name);" in nav
    open_expert = nav.split("private void OpenExpertWorkbench()", 1)[1].split("}", 1)[0]
    assert "CloseNavDrawer();" in open_expert
    open_search = nav.split("private void OpenGlobalSearch()", 1)[1].split("}", 1)[0]
    assert "CloseNavDrawer();" in open_search
    shell = (APP / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "ApplyShellLayout(RootGrid.ActualWidth);" in shell
    loc = (CORE / "Localization.cs").read_text(encoding="utf-8")
    for key in ("shell.nav_collapse", "shell.nav_expand", "shell.nav_open_drawer", "shell.nav_close_drawer"):
        assert f'["{key}"]' in loc, key
