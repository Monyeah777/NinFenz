"""Evidence toggle copy must describe its actual assembly-input consequence."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"


def test_evidence_toggle_describes_next_assembly_not_just_display() -> None:
    xaml = (APP / "Pages" / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    assert 'Header="将证据纳入装配"' in xaml
    assert "显示证据层" not in xaml
    for lang in ("zh-CN", "en-US"):
        resw = (APP / "Strings" / lang / "Resources.resw").read_text(encoding="utf-8")
        assert "显示证据层" not in resw
        assert "Show Evidence Layer" not in resw
        assert "下一次装配" in resw if lang == "zh-CN" else "next assembly" in resw
        assert "Evidence layer:" not in resw
    assemble = (APP / "Pages" / "WorkbenchPage.Assemble.cs").read_text(encoding="utf-8")
    assert "if (!EvidenceToggle.IsOn) return claims;" in assemble
