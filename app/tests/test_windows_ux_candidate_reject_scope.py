"""A5: rejecting one candidate is a one-off decision, not a standing rule for future candidates."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def _val(lang: str) -> str:
    root = ET.parse(RES / lang / "Resources.resw").getroot()
    return next(d.findtext("value") for d in root.findall("data") if d.attrib["name"] == "UxCode_Candidates_RejectedVerdict")


def test_candidate_reject_verdict_scopes_one_off_decision() -> None:
    z = _val("zh-CN")
    e = _val("en-US")
    assert "正文和目标保持不变" in z and "不会成为以后候选的规则" in z
    assert "text and target are unchanged" in e and "does not become a rule" in e
