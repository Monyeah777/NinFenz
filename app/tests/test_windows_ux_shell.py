"""P0-2 / P0-4 static shell contract.

Locks the rebuilt top-level navigation shell in place:
- 8 primary entries are generated in code from AppNavigation.Primary (Home / Orders / Library /
  Workbench / Deliveries / Assets / Settings / Expert Workbench).
- the 77 legacy nav buttons stay byte-identical in MainWindow.xaml and all live inside the
  Expert Workbench overlay (so the i18n/doc-stat baselines do not move).
- Ctrl+K toggles the global search overlay (recent -> primary when empty, ranked search otherwise).
- Quick/Studio/Expert ModeText is rendered from one three-state machine (Idle / Loading / Ready)
  and ApplyMode never writes the stale "preparing" text again.
"""
from __future__ import annotations

import re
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


def test_shell_has_primary_recent_expert_and_global_search_containers() -> None:
    root = ET.fromstring(_xaml())
    for name in (
        "PrimaryNavPanel",
        "RecentHeaderText",
        "RecentPanel",
        "GlobalSearchHint",
        "ExpertWorkbenchToggle",
        "ExpertWorkbenchPanel",
        "ExpertFilterBox",
        "ExpertCloseButton",
        "CommandSearchOverlay",
        "GlobalSearchBox",
        "GlobalSearchList",
        "GlobalSearchMeta",
    ):
        _by_name(root, name)
    # New shell entries are code-built; the XAML Button count stays exactly at the 77 baseline.
    assert len(root.findall(f".//{P}Button")) == 77
    assert _xaml().count("<HyperlinkButton") >= 3  # search hint / expert toggle / close are not <Button>


def test_all_77_legacy_buttons_live_in_expert_workbench_with_attributes_intact() -> None:
    root = ET.fromstring(_xaml())
    all_buttons = root.findall(f".//{P}Button")
    expert = _by_name(root, "ExpertWorkbenchPanel")
    assert expert.get("Visibility") == "Collapsed", "expert workbench must start hidden; 8 entries are the first screen"
    inside = expert.findall(f".//{P}Button")
    assert len(inside) == 77
    assert len(all_buttons) == 77
    # every legacy attribute contract still holds inside the overlay
    assert sum(1 for b in inside if b.get(X + "Name")) == 68
    assert sum(1 for b in inside if b.get("AutomationProperties.Name")) == 44
    assert sum(1 for b in inside if b.get("AccessKey")) == 19
    assert sum(1 for b in inside if b.get("Click")) == 77
    chinese = [b for b in inside if re.search(r"[\u4e00-\u9fff]", b.get("Content", ""))]
    assert len(chinese) == 45
    assert all(b.get(X + "Uid") == b.get(X + "Name") for b in chinese)


def test_eight_primary_entries_and_77_expert_destinations_in_core_model() -> None:
    nav = (CORE / "AppNavigation.cs").read_text(encoding="utf-8")
    primary_block = nav.split("private static readonly NavItem[] PrimaryItems =", 1)[1].split("};", 1)[0]
    primary = re.findall(r'new\("([^"]+)",', primary_block)
    assert len(primary) == 8, primary
    assert primary == ["home", "orders", "library", "workbench", "deliveries", "assets", "settings", "expert.workbench"]
    # 77 expert entries (76 page destinations + the New Window action); 'expert.workbench' above is primary.
    assert len(re.findall(r'^\s*new\("expert\.', nav, re.M)) == 78
    for token in ("public static IReadOnlyList<NavHit> Search(", "public static IReadOnlyList<NavItem> Primary", "TitleForPageKey"):
        assert token in nav
    assert "AppNavigationTests.Run(Check);" in (TESTS / "Program.cs").read_text(encoding="utf-8")


def test_shell_wires_primary_recent_and_global_search() -> None:
    shell = (APP / "MainWindow.Navigation.cs").read_text(encoding="utf-8")
    for token in (
        "AppNavigation.Primary",
        "AppNavigation.Search(",
        "AppSettings.RecentPages",
        "AppSettings.RecordRecentPage",
        "ContentFrame.Navigated += OnContentFrameNavigated",
        "CommandSearchOverlay.Visibility = Visibility.Visible",
        "typeof(MainWindow).Assembly.GetType(\"NFStudio.App.Pages.\" + pageKey",
    ):
        assert token in shell, token
    xaml = _xaml()
    assert 'Key="K" Modifiers="Control" Invoked="OnCommandAccelerator"' in xaml
    assert "ToggleGlobalSearch();" in (APP / "MainWindow.xaml.cs").read_text(encoding="utf-8")


def test_quick_mode_text_is_three_state_and_apply_mode_never_resets_it() -> None:
    cs = (APP / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "enum CoreLoadState { Idle, Loading, Ready }" in cs
    assert len(re.findall(r"ModeText\.Text\s*=", cs)) == 1, "ModeText must have exactly one writer (RenderModeText)"
    assert "ModeText.Text = text;" in cs
    assert "核心准备中" not in cs, "stale 'preparing' text must be gone"
    for state in ("CoreLoadState.Loading", "CoreLoadState.Ready", "CoreLoadState.Idle", "_coreFailure"):
        assert state in cs
    apply_mode = cs.split("private void ApplyMode(string mode)", 1)[1].split("private void ApplyLegacyVisibility()", 1)[0]
    assert "ModeText.Text" not in apply_mode
    assert "RenderModeText();" in apply_mode
    # late-ready callback and success path both go through SetCoreState(Ready, abi)
    assert cs.count("SetCoreState(CoreLoadState.Ready, _svc.Workbench.Require().AbiVersion)") == 2
    assert "SetCoreState(CoreLoadState.Loading);" in cs
    assert "SetCoreState(CoreLoadState.Idle, failure: message);" in cs
