"""P11: parameter save errors lead with the human reason and fix, not the error code."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
TEXT = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "Domain" / "Orders" / "OrderDetailPageText.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_param_save_error_leads_with_reason_then_code() -> None:
    src = TEXT.read_text(encoding="utf-8")
    block = src.split("public static string ParamSaveRejected", 1)[1].split("public static string SaveConfirmRejected", 1)[0]
    assert '+ reason + nextStep + codeSuffix' in block
    assert "codeSuffix" in block and "nextStep" in block
    for lang, expected in (("zh-CN", "无法保存参数："), ("en-US", "Could not save parameters: ")):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        vals = {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}
        assert vals["UxCode_CoreA_OrderDetailText_014"] == expected
