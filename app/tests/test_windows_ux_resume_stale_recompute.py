"""P29: Workbench resume reacts to NF-ASM-011 stale steps with a safe confirm and explicit recompute."""
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "ProductionService.cs"
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Assemble.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_resume_reports_recompute_flag_to_core() -> None:
    core = CORE.read_text(encoding="utf-8")
    assert "ResumeAssemble(string runDir, bool confirmGate, bool recompute = false, JsonObject? plan = null)" in core
    assert '["recompute"] = recompute' in core
    assert 'if (plan is not null) args["plan"] = plan.DeepClone();' in core
    page = PAGE.read_text(encoding="utf-8")
    assert 'response.Error?.Code == "NF-ASM-011"' in page
    assert 'var plan = _svc.Workbench?.LastPlan;' in page
    assert 'ResumeAssemble(directory, confirmGate: false, plan: plan)' in page
    assert 'ResumeAssemble(directory, confirmGate: false, recompute: true, plan: plan)' in page
    assert 'ResumeAssemble(directory, confirmGate: true, recompute: recompute, plan: plan)' in page


def test_stale_recompute_dialog_is_safe_and_explicit() -> None:
    page = PAGE.read_text(encoding="utf-8")
    start = page.index("private async void OnResumeCheckpoint")
    block = page[start:page.index("private void OnRollbackCheckpoint", start)]
    assert block.index('NF-ASM-011') < block.index('NF-ASM-009')
    assert 'Title = UxText.Get("UxCode_Workbench_StaleRecomputeTitle")' in block
    assert 'PrimaryButtonText = UxText.Get("UxCode_Workbench_StaleRecomputeAction")' in block
    assert 'DefaultButton = ContentDialogButton.Close' in block
    assert 'CloseButtonText = UxText.Get("UxCode_Studio_KeepPaused")' in block
    assert 'if (await staleDialog.ShowAsync() != ContentDialogResult.Primary || !PageOps.IsCurrent(staleLease)) return;' in block
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        names = {d.attrib["name"] for d in root.findall("data")}
        for key in ("UxCode_Workbench_StaleRecomputeTitle", "UxCode_Workbench_StaleRecomputeBody", "UxCode_Workbench_StaleRecomputeAction"):
            assert key in names
