"""A-04 blocks-3：六个长成员块拆分后的静态门（不依赖 dotnet/Windows）。

锁：
1. 六个分配块均 <=60 行（quality ratchet max_member_block_lines 目标）。
2. 分配文件里所有成员块均 <=60（防止拆出的 helper 回胀）。
3. 新 helper 方法名存在，证明是实质拆分而不是压行。
4. ObjectModelerPage code-behind 仍 <=800 行（A-02 既有上限）。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
RATCHET = ROOT / "scripts" / "windows_internal_quality_ratchet.py"

TARGETS = (
    ("NFStudio.App/MainWindow.xaml.cs", "public async Task BeginStartupAsync()"),
    ("NFStudio.App.Core/Domain/Number/NumberFormula.cs", "public static NumberFormula Build(NumberFormulaForm form)"),
    ("NFStudio.App/Pages/ObjectModelerPage.xaml.cs", "private void BuildForm(ObjectFormView form, ObjectFieldValues? values)"),
    ("NFStudio.App.Core/Domain/FormTemplates/FormTemplateParser.cs", "public static FormSampleVerifyView? SampleVerify(CoreResponse response)"),
    ("NFStudio.App.Core/CapabilityCatalog.cs", "public static CapabilityCatalog Load(string path)"),
    ("NFStudio.App.Core/ProjectEditor.cs", "public CoreResponse Review(string path, bool approve, string reviewer, string note)"),
)

FILES = tuple(dict.fromkeys(path for path, _ in TARGETS))


def _blocks() -> list[dict]:
    spec = importlib.util.spec_from_file_location("a04_blocks3_ratchet", RATCHET)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._member_blocks(mod._read_all())


def _read(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


def test_a04_assigned_blocks_are_split_to_at_most_60() -> None:
    blocks = _blocks()
    for path, signature in TARGETS:
        hits = [b for b in blocks if b["file"] == path and b["signature"] == signature]
        assert hits, f"没找到成员块 {path}::{signature}"
        assert hits[0]["lines"] <= 60, f"{path}::{signature} 仍 {hits[0]['lines']} 行（目标 <=60）"


def test_a04_assigned_files_have_no_block_over_60() -> None:
    blocks = [b for b in _blocks() if b["file"] in FILES]
    assert blocks
    for b in blocks:
        assert b["lines"] <= 60, f"{b['file']} 仍有 {b['lines']} 行成员块：{b['signature']}"


def test_a04_helper_methods_exist_for_substantive_split() -> None:
    needles = {
        "NFStudio.App/MainWindow.xaml.cs": (
            "RunStartupAsync()", "ReadRecoveryFlagAsync()", "HandleStartupTimeout(",
            "FinishStartupAsync(bool recovery", "WarmupAsync(bool recovery)", "ReportStartupFailure(Exception ex)",
        ),
        "NFStudio.App.Core/Domain/Number/NumberFormula.cs": (
            "BuildAggregate(", "BuildCount(", "BuildRatio(", "BuildScaled(", "BuildGrowth(", "BuildYoy(",
        ),
        "NFStudio.App/Pages/ObjectModelerPage.xaml.cs": ("BuildFieldRow(", "BuildFieldEditor("),
        "NFStudio.App.Core/Domain/FormTemplates/FormTemplateParser.cs": (
            "ReadVerifyIssues(", "ReadVerifyOpen(", "ReadVerifyFormCheck(", "ReadVerifyCanBuild(",
            "ReadVerifyExport(", "ReadVerifyFormats(",
        ),
        "NFStudio.App.Core/CapabilityCatalog.cs": (
            "ReadHeader(", "ReadEntries(", "ReadEntry(", "ReadInputFields(", "ReadSurfaces(",
        ),
        "NFStudio.App.Core/ProjectEditor.cs": ("ReadProject(", "BuildReviewed(", "WriteReviewed("),
    }
    for path, names in needles.items():
        text = _read(path)
        for name in names:
            assert name in text, f"{path} 缺拆分 helper {name}"


def test_a04_object_modeler_page_stays_within_800_lines() -> None:
    page = _read("NFStudio.App/Pages/ObjectModelerPage.xaml.cs")
    assert len(page.splitlines()) <= 800, f"ObjectModelerPage code-behind {len(page.splitlines())} 行 > 800"
