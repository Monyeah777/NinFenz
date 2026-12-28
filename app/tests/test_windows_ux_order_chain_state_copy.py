"""A2: the OrderChain state is this order's suggested next step, not a globally current step for the user."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def _val(lang: str) -> str:
    root = ET.parse(RES / lang / "Resources.resw").getroot()
    return next(d.findtext("value") for d in root.findall("data") if d.attrib["name"] == "UxCode_OrderChain_Current")


def test_order_chain_current_label_is_scoped_next_step() -> None:
    assert _val("zh-CN") == "下一步"
    assert _val("en-US") == "Next step"
