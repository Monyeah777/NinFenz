"""P11/D4 copy: parameter save success should not mix untranslated parameter/draft jargon."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_param_save_success_is_plain_localized_copy() -> None:
    root = ET.parse(RES / "zh-CN" / "Resources.resw").getroot()
    vals = {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}
    assert vals["UxCode_CoreA_OrderDetailText_012"] == "已保存参数（草稿）"
