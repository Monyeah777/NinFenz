"""P18: shared Workbench status (CenterStatusBottom) and OrderDetail main status are polite live regions."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"


def test_shared_status_texts_are_polite_live_regions() -> None:
    wb = (PAGES / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    center = next(l for l in wb.splitlines() if 'x:Name="CenterStatusBottom"' in l)
    assert 'AutomationProperties.LiveSetting="Polite"' in center
    detail = (PAGES / "OrderDetailPage.xaml").read_text(encoding="utf-8")
    status = next(l for l in detail.splitlines() if 'x:Name="StatusText"' in l)
    assert 'AutomationProperties.LiveSetting="Polite"' in status

    # SetStatus mirrors the same text in three blocks; only the always-visible center copy is live to avoid triple speech.
    assert 'x:Name="LeftStatus"' in wb
    for line in wb.splitlines():
        if 'x:Name="LeftStatus"' in line or 'x:Name="RightStatus"' in line:
            assert 'LiveSetting' not in line


def test_workbench_plan_status_is_also_a_polite_live_region() -> None:
    wb = (PAGES / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    plan = next(l for l in wb.splitlines() if 'x:Name="PlanStatus"' in l)
    assert 'AutomationProperties.LiveSetting="Polite"' in plan
