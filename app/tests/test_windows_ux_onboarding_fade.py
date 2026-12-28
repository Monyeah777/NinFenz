"""UX research slice: the Home onboarding must fade out after completion or skip.

Help remains the only rewatch path (its HomeTourReplay request still restarts the tour).
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"


def test_home_has_no_permanent_tour_replay_or_leave_behind_message() -> None:
    home = (APP / "Pages" / "ImportPage.Home.cs").read_text(encoding="utf-8")
    assert "_tourMessage" not in home
    assert "HomeCopy.TourReplay()" not in home
    assert "if (!show) return;" in home
    assert "HomeTourReplay.Consume()" in home
    assert "_tourReplay = true;" in home and "_tour.Restart();" in home

    help_cs = (APP / "MainWindow.Help.cs").read_text(encoding="utf-8")
    assert "HomeTourReplay.Request();" in help_cs
