"""D5 regression guard: no ContentDialog may make its Primary action the default Enter key."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"


def test_no_content_dialog_defaults_to_its_primary_action() -> None:
    sources = [p.read_text(encoding="utf-8", errors="ignore") for p in APP.rglob("*.cs") if "\\obj\\" not in str(p) and "\\bin\\" not in str(p)]
    joined = "\n".join(sources)
    assert "DefaultButton = ContentDialogButton.Primary" not in joined
    assert "DefaultButton = ContentDialogButton.Close" in joined
