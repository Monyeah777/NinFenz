"""HelpLink accessible name must not be the raw dotted resource key anymore."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELP = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Help.cs"
RESW = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"
SMOKE = ROOT / "scripts" / "windows_ui_uia_smoke.ps1"


def test_help_link_uses_nondotted_resource_and_uia_check_rejects_raw_keys() -> None:
    help_src = HELP.read_text(encoding="utf-8")
    assert 'UxText.Get("UxCode_HelpLinkTip")' in help_src
    assert "AutomationProperties.SetName(HelpLink, helpLinkTip);" in help_src
    for lang in ("zh-CN", "en-US"):
        text = (RESW / lang / "Resources.resw").read_text(encoding="utf-8")
        assert 'name="UxCode_HelpLinkTip"' in text
        assert "打开帮助与快速说明（F1）" in text or "Open Help &amp; quick start (F1)" in text
    smoke = SMOKE.read_text(encoding="utf-8-sig")
    assert "-and $helpInfo.name -notmatch '^(help|home|UxCode)\\.'" in smoke
