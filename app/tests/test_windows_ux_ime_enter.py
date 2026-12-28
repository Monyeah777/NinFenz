"""IME composition Enter must select candidates, not submit candidate operations."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"


def test_candidate_id_and_reason_enter_are_guarded_during_ime_composition() -> None:
    xaml = (APP / "Pages" / "CandidatesPage.xaml").read_text(encoding="utf-8")
    for name, prefix in (("CandidateIdBox", "CandidateId"), ("ReasonBox", "Reason")):
        box = xaml.split(f'x:Name="{name}"', 1)[1].split("/>", 1)[0]
        assert f'TextCompositionStarted="On{prefix}CompositionStarted"' in box
        assert f'TextCompositionEnded="On{prefix}CompositionEnded"' in box
    code = (APP / "Pages" / "CandidatesPage.xaml.cs").read_text(encoding="utf-8")
    assert "private bool _candidateIdComposing;" in code
    assert "private bool _reasonComposing;" in code
    assert "e.Key == VirtualKey.Enter && !_candidateIdComposing" in code
    assert "e.Key != VirtualKey.Enter || _reasonComposing" in code
    assert "OnCandidateIdCompositionStarted(TextBox sender, TextCompositionStartedEventArgs args)" in code
    assert "OnReasonCompositionEnded(TextBox sender, TextCompositionEndedEventArgs args)" in code
    assert "_candidateIdComposing = false;" in code and "_reasonComposing = false;" in code
