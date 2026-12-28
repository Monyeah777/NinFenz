"""P11: AgentPage errors lead with the human message and fix, error code last; no message gets a localized fallback."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
UX = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "UxText.cs"
AGENT = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "AgentPage.xaml.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_agent_error_status_is_reason_first_with_code_last() -> None:
    ux = UX.read_text(encoding="utf-8")
    assert "public static string ErrorStatus(string? code, string? message, string? fix = null)" in ux
    assert 'Get("UxCode_UiError_MissingMessage")' in ux
    assert "text += \" · \" + code.Trim();" in ux
    agent = AGENT.read_text(encoding="utf-8")
    assert "UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)" in agent
    assert 'response.Error?.Code + ": "' not in agent
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        assert any(d.attrib["name"] == "UxCode_UiError_MissingMessage" for d in root.findall("data"))


def test_no_simple_code_first_page_error_concat_remains() -> None:
    pages = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"
    offenders = []
    for path in sorted(pages.glob("*.cs")):
        text = path.read_text(encoding="utf-8")
        if ".Error?.Code + \": \" +" in text and ".Error?.Message" in text:
            offenders.append(path.name)
    assert offenders == []
    assert "UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)" in (pages / "AgentPage.xaml.cs").read_text(encoding="utf-8")
    assert "UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)" in (pages / "IadePage.xaml.cs").read_text(encoding="utf-8")


def test_shared_pageui_error_format_is_reason_first() -> None:
    page_ui = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "PageUi.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_PageUi_ErrorFormat", message, fix, code)' in page_ui
    import xml.etree.ElementTree as ET
    res = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"
    for lang, expected in (("zh-CN", "{0} · 修复：{1} · 错误代码：{2}"), ("en-US", "{0} · Fix: {1} · Code: {2}")):
        root = ET.parse(res / lang / "Resources.resw").getroot()
        value = next(d.findtext("value") for d in root.findall("data") if d.attrib["name"] == "UxCode_PageUi_ErrorFormat")
        assert value == expected


def test_prefixed_code_first_error_messages_are_gone() -> None:
    import re
    pages = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"
    pat = re.compile(r"Error\?\.Code\s*\+\s*\" \"\s*\+.*Error\?\.Message")
    offenders = [p.name for p in pages.glob("*.cs") if pat.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
    agent = (pages / "WorkbenchPage.Agent.cs").read_text(encoding="utf-8")
    assert "UxText.ErrorStatus(check.Error?.Code, check.Error?.Message, check.Error?.Fix)" in agent
    recipe = (pages / "RecipePage.xaml.cs").read_text(encoding="utf-8")
    assert "UxText.ErrorStatus(res.Error?.Code, res.Error?.Message, res.Error?.Fix)" in recipe


def test_workbench_assemble_errors_place_message_before_code() -> None:
    assemble = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Assemble.cs").read_text(encoding="utf-8")
    assert 'UxText.Format("UxCode_Workbench_AssembleAssetVerifyFailedFormat", verified.Error?.Message ?? UxText.Get("UxCode_Workbench_AssembleSeeResultIssues"), verified.Error?.Code)' in assemble
    assert "response.Error?.Message ?? UxText.Get(\"UxCode_Workbench_AssembleSeeResultIssues\"), response.Error?.Code ?? \"N/A\")" in assemble
    assert 'UxText.Format("UxCode_Workbench_AssembleCheckpointFailedFormat", response.Error?.Message ?? "", response.Error?.Code)' in assemble
