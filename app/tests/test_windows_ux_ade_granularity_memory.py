"""P12: the ADE granularity filter is remembered as a view preference (default 0); startup applies it and snap preference."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SET = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "AppSettings.cs"
AGENT = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Agent.cs"
CS = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml.cs"


def test_ade_granularity_and_snap_preference_are_applied_on_load() -> None:
    set_src = SET.read_text(encoding="utf-8")
    assert "public static int WorkbenchAdeGranularity" in set_src
    assert "public static void SetWorkbenchAdeGranularity(int value)" in set_src
    assert "Math.Clamp(doc.WorkbenchAdeGranularity ?? 0, 0, 10)" in set_src
    agent = AGENT.read_text(encoding="utf-8")
    assert "AppSettings.SetWorkbenchAdeGranularity(GranularityBox.SelectedIndex);" in agent
    cs = CS.read_text(encoding="utf-8")
    assert "GranularityBox.SelectedIndex = Math.Clamp(AppSettings.WorkbenchAdeGranularity, 0, GranularityBox.Items.Count - 1);" in cs
    assert "_adeSnapEnabled = AppSettings.WorkbenchSnapGuides;" in cs
    assert "AdeSnapToggle.IsChecked = _adeSnapEnabled;" in cs
