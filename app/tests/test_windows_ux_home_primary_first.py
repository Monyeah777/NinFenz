"""p3/p4: Home keeps primary work first and puts low-frequency help/sample behind a collapsed Expander."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ImportPage.Home.cs"


def test_home_primary_object_work_is_before_collapsed_help_and_sample() -> None:
    src = HOME.read_text(encoding="utf-8")
    order = [src.index(s) for s in (
        "HomeRoot.Children.Add(BuildHeroCard());",
        "HomeRoot.Children.Add(BuildQueueCard());",
        "HomeRoot.Children.Add(BuildRecentCard());",
        "HomeRoot.Children.Add(more);",
    )]
    assert order == sorted(order)
    assert "var more = new Expander" in src
    assert 'Name = "HomeMoreExpander"' in src
    assert "IsExpanded = false" in src
    body_order = [src.index(s) for s in (
        "moreBody.Children.Add(BuildHelpCard());",
        "moreBody.Children.Add(BuildSampleCard());",
    )]
    assert body_order == sorted(body_order)
