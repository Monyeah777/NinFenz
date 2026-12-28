"""p3/p4: Home puts queue and recent objects before low-frequency help and sample cards."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ImportPage.Home.cs"


def test_home_primary_object_work_comes_before_help_and_sample() -> None:
    src = HOME.read_text(encoding="utf-8")
    section = src.split("HomeRoot.Children.Add(BuildHeroCard());", 1)[1].split("}", 1)[0] if False else src
    order = [src.index(s) for s in (
        "HomeRoot.Children.Add(BuildHeroCard());",
        "HomeRoot.Children.Add(BuildQueueCard());",
        "HomeRoot.Children.Add(BuildRecentCard());",
        "HomeRoot.Children.Add(BuildHelpCard());",
        "HomeRoot.Children.Add(BuildSampleCard());",
    )]
    assert order == sorted(order)
