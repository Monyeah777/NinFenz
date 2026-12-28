"""E5: routine candidate completions should be polite; only errors interrupt."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "CandidatesPage.xaml"


def test_candidate_verdict_announcement_is_polite_and_errors_remain_assertive() -> None:
    xaml = XAML.read_text(encoding="utf-8")
    verdict = xaml.split('x:Name="VerdictText"', 1)[1].split("/>", 1)[0]
    error = xaml.split('x:Name="ErrorText"', 1)[1].split("/>", 1)[0]
    assert 'AutomationProperties.LiveSetting="Polite"' in verdict
    assert 'AutomationProperties.LiveSetting="Assertive"' not in verdict
    assert 'AutomationProperties.LiveSetting="Assertive"' in error
