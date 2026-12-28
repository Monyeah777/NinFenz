"""F4: a closed mid-reveal overlay resumes from the last visible opacity instead of snapping back to zero."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APPEARANCE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Appearance.cs"
NAV = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Navigation.cs"


def test_overlay_reveal_resumes_from_current_opacity_after_close() -> None:
    src = APPEARANCE.read_text(encoding="utf-8")
    assert "private double _overlayResumeOpacity;" in src
    assert "private void RememberOverlayRevealForResume()" in src
    assert "_overlayResumeOpacity = Math.Clamp(_overlayRevealTarget.Opacity, 0, 1);" in src
    assert "ReferenceEquals(_overlayResumeTarget, overlay)" in src
    assert "From = from," in src
    assert "storyboard.Completed +=" in src
    nav = NAV.read_text(encoding="utf-8")
    for splitter in ("private void CloseOverlays()\n    {\n", "private void CloseOverlays(bool restoreFocus)\n    {\n"):
        block = nav.split(splitter, 1)[1].split("    }", 1)[0]
        assert "RememberOverlayRevealForResume();" in block
