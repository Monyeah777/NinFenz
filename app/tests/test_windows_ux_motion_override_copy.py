"""F5: enabling Allow motion must tell the user it overrides Windows' reduced-motion switch."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def _res(lang: str) -> dict[str, str]:
    root = ET.parse(RES / lang / "Resources.resw").getroot()
    return {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}


def test_allow_motion_discloses_system_override_in_settings() -> None:
    zh = _res("zh-CN")
    en = _res("en-US")
    assert "覆盖系统" in zh["UxCode_Settings_MotionFull"]
    assert "覆盖系统的减少动效" in zh["UxCode_Settings_MotionHint"]
    assert "overrides Windows" in en["UxCode_Settings_MotionFull"]
    assert "overrides the Windows reduced-motion setting" in en["UxCode_Settings_MotionHint"]
