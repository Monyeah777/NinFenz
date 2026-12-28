"""A6: viewing evidence preview must be independent from including evidence in the next assembly."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml.cs"
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml"


def test_evidence_view_toggle_is_separate_from_assembly_input() -> None:
    xaml = XAML.read_text(encoding="utf-8")
    assert 'x:Name="EvidenceViewToggle"' in xaml
    assert 'Toggled="OnEvidenceViewToggled"' in xaml
    page = PAGE.read_text(encoding="utf-8")
    assert "if (!EvidenceToggle.IsOn) return claims;" in (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Assemble.cs").read_text(encoding="utf-8")
    assert "EvidenceViewToggle.IsOn," in page
    toggle = page.split("private void OnEvidenceToggled", 1)[1].split("private void OnEvidenceViewToggled", 1)[0]
    assert "ClaimPreview.Visibility" not in toggle
    assert "RefreshFormalModule();" not in toggle
    view = page.split("private void OnEvidenceViewToggled", 1)[1].split("private void OnClaimCreate", 1)[0]
    assert "ClaimPreview.Visibility" in view
    assert "InvalidateOutput" not in view
