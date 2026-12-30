"""P17: dragging an ADE node snaps to another node's edge/center with temporary guide lines."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"


def test_ade_node_drag_snaps_with_temporary_guides() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert "private const double AdeSnapThreshold = 6;" in src
    assert "private double SnapAdeCanvasAxis(Button moving, double proposed, bool horizontal, out double guide)" in src
    assert "ReadOnlySpan<double> mine = [proposed, proposed + size / 2, proposed + size];" in src
    assert "ReadOnlySpan<double> theirs = [at, at + otherSize / 2, at + otherSize];" in src
    assert "SnapAdeCanvasAxis(_adeDragButton" in src
    assert "ShowAdeGuide(_adeGuideVertical, guideX" in src
    assert "HideAdeGuides();" in src
    assert "IsHitTestVisible = false" in src


def test_snap_can_be_disabled_or_temporarily_bypassed_with_shift() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert "private bool _adeSnapEnabled = true;" in src
    assert "e.KeyModifiers.HasFlag(VirtualKeyModifiers.Shift)" in src
    assert "private void OnAdeSnapToggled(object sender, RoutedEventArgs e)" in src
    xaml = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    assert 'x:Name="AdeSnapToggle"' in xaml
    assert 'Checked="OnAdeSnapToggled" Unchecked="OnAdeSnapToggled"' in xaml


def test_snap_toggle_preference_is_persisted_and_defaults_on() -> None:
    settings = (ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "AppSettings.cs").read_text(encoding="utf-8")
    assert "public static bool WorkbenchSnapGuides" in settings
    assert "public static void SetWorkbenchSnapGuides(bool value)" in settings
    assert "doc.WorkbenchSnapGuides ?? true" in settings
    src = PAGE.read_text(encoding="utf-8")
    assert "AppSettings.SetWorkbenchSnapGuides(_adeSnapEnabled);" in src
    assert "if (sender is not CheckBox box) return;" in src
