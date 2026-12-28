"""J3: English result counts must not read "1 results"."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
RESW = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"


def _values() -> dict[str, str]:
    root = ET.parse(RESW).getroot()
    return {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}


def test_english_result_counts_are_count_neutral() -> None:
    values = _values()
    assert values["UxCode_MainWindow_ShellSearchMetaFormat"] == "Results: {0}"
    assert values["UxCode_Search_ResultCountFormat"] == "Local results: {0}"
    assert "{0} results" not in values.values()
