"""A-04：EnsureCore / OnAdeApply / Display 三块 + ADE/FormPreview 写/渲染纯函数拆分的静态门。

锁：
1. 指定成员块行数：Display ≤20、OnAdeApply <25、EnsureCore <30；目标文件里所有成员块 ≤60。
2. 新 Core 纯函数/可测类型存在（AdePathPolicy / AdeArtifactApplier / AdeApplyCoordinator /
   AdeApplyOutcome / FormPreviewRenderer / PreviewViewModel），页面实质调用它们而不是只换名转调。
3. 两个新 App.Core.Tests 类已接线，且各自 ≥4 条 check 断言。
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
PAGES = SRC / "NFStudio.App" / "Pages"
CORE = SRC / "NFStudio.App.Core"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RATCHET = ROOT / "scripts" / "windows_internal_quality_ratchet.py"


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _blocks() -> list[dict]:
    spec = importlib.util.spec_from_file_location("a04_ratchet", RATCHET)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._member_blocks(mod._read_all())


def _find(blocks: list[dict], file_suffix: str, signature_part: str) -> dict:
    hits = [b for b in blocks if b["file"].endswith(file_suffix) and signature_part in b["signature"]]
    assert hits, f"没找到成员块 {file_suffix}::{signature_part}"
    return hits[0]


def test_a04_target_blocks_within_limits() -> None:
    blocks = _blocks()
    display = _find(blocks, "FormPreviewPage.xaml.cs", "private void Display(FormPreviewView p)")
    assert display["lines"] <= 20, f"FormPreviewPage.Display 回胀：{display['lines']} 行（目标 ≤20，A-04）"
    render_items = _find(blocks, "FormPreviewPage.xaml.cs", "private void RenderItems(PreviewViewModel vm)")
    assert render_items["lines"] <= 60, f"FormPreviewPage.RenderItems 回胀：{render_items['lines']} 行（A-04 ≤60）"
    on_apply = _find(blocks, "WorkbenchPage.Ade.cs", "private void OnAdeApply(object sender, RoutedEventArgs e)")
    assert on_apply["lines"] < 25, f"WorkbenchPage.OnAdeApply 回胀：{on_apply['lines']} 行（A-04 <25）"
    ensure_core = _find(blocks, "AppServices.cs", "private static bool EnsureCore(")
    assert ensure_core["lines"] < 30, f"AppServices.EnsureCore 回胀：{ensure_core['lines']} 行（A-01/A-04 <30）"
    for suffix, signature in (
        ("WorkbenchPage.Ade.cs", "private void ApplyAdeSelectedNode()"),
        ("WorkbenchPage.Ade.cs", "private void ApplyAdeTaskSteps()"),
        ("FormPreviewPage.xaml.cs", "private void RenderSources(PreviewViewModel vm)"),
        ("FormPreviewPage.xaml.cs", "private void RenderSummary(PreviewViewModel vm)"),
        ("FormPreviewRenderer.cs", "public static PreviewViewModel Render(FormPreviewView p)"),
        ("AdeApplyCoordinator.cs", "public static AdeApplyOutcome TryApply("),
        ("AdeApplyCoordinator.cs", "private static AdeApplyOutcome ApplyBlock("),
        ("AdeArtifactApplier.cs", "public static AdeArtifactApplyResult Apply("),
        ("AdePathPolicy.cs", "public static string? ResolveWritableRef("),
    ):
        block = _find(blocks, suffix, signature)
        assert block["lines"] <= 60, f"{suffix}::{signature} 回胀：{block['lines']} 行（A-04 ≤60）"


def test_a04_all_touched_file_blocks_stay_at_most_60() -> None:
    touched = (
        "WorkbenchPage.Ade.cs",
        "FormPreviewPage.xaml.cs",
        "FormPreviewRenderer.cs",
        "AdeApplyCoordinator.cs",
        "AdeArtifactApplier.cs",
        "AdePathPolicy.cs",
    )
    blocks = [b for b in _blocks() if any(b["file"].endswith("/" + name) for name in touched)]
    assert blocks, "A-04 目标文件没有解析到成员块"
    worst = max(blocks, key=lambda b: b["lines"])
    assert worst["lines"] <= 60, f"目标文件仍有 >60 行成员块：{worst}"


def test_a04_core_types_exist_and_pages_delegate_substantively() -> None:
    ade_policy = _read(CORE / "Domain" / "Workbench" / "AdePathPolicy.cs")
    applier = _read(CORE / "Domain" / "Workbench" / "AdeArtifactApplier.cs")
    coordinator = _read(CORE / "Domain" / "Workbench" / "AdeApplyCoordinator.cs")
    renderer = _read(CORE / "Domain" / "FormPreview" / "FormPreviewRenderer.cs")
    ade_page = _read(PAGES / "WorkbenchPage.Ade.cs")
    form_page = _read(PAGES / "FormPreviewPage.xaml.cs")

    for needle in (
        "public static class AdePathPolicy",
        "public static string? ResolveWritableRef(string dataHome, string reference)",
        "public static bool IsWritableRef(string dataHome, string reference)",
        "DataRootPath.IsInside(root, full)",
    ):
        assert needle in ade_policy, f"AdePathPolicy 缺 {needle}"
    for needle in (
        "public static class AdeArtifactApplier",
        "public static AdeArtifactApplyResult Apply(string dataHome, string nodeType, string reference, string text)",
        "AtomicFile.WriteAllText(path, text)",
        "WorkbenchCodeOps.DiffLines(before, text)",
    ):
        assert needle in applier, f"AdeArtifactApplier 缺 {needle}"
    for needle in (
        "public static class AdeApplyCoordinator",
        "public static AdeApplyOutcome TryApply(AdeApplyRequest request, IAdeApplyGateway gateway)",
        "public sealed class AdeApplyOutcome",
        "public interface IAdeApplyGateway",
        "public sealed class AdeApplyRequest",
        "public sealed record AdeApplyResponse",
        "private static AdeApplyOutcome ApplyArtifact(" ,
        "private static AdeApplyOutcome ApplyClaim(" ,
        "private static AdeApplyOutcome ApplyAnnotation(" ,
        "private static AdeApplyOutcome ApplyBlock(" ,
        "SHA256.HashData(Encoding.UTF8.GetBytes(WorkbenchJsonBoundary.AdePatchCompact(patch)))",
    ):
        assert needle in coordinator, f"AdeApplyCoordinator 缺 {needle}"
    for needle in (
        "public sealed class PreviewViewModel",
        "public sealed class PreviewPageButton",
        "public sealed class PreviewSourceItem",
        "public static class FormPreviewRenderer",
        "public static PreviewViewModel Render(FormPreviewView p)",
        "private static string StatusFor(string kind, FormPreviewKindView v)",
        "private static IReadOnlyList<PreviewPageButton> PageButtons(",
        "private static IReadOnlyList<PreviewSourceItem> SourceItems(",
        "FormPreviewText.NotAlignedSuffix()",
    ):
        assert needle in renderer, f"FormPreviewRenderer 缺 {needle}"

    for needle in (
        "AdeApplyCoordinator.TryApply(request, new AdeServiceGateway(_svc))",
        "private void ShowAdeApplyOutcome(AdeApplyOutcome outcome)",
        "AdeStepRunner.Run(_adeTaskSteps, _adeEdges, step =>",
        "var outcome = ApplyDraft(step);",
        "ExpectedText = step.Before",
        "private sealed class AdeServiceGateway : IAdeApplyGateway",
    ):
        assert needle in ade_page, f"WorkbenchPage.Ade.cs 未实质委派到 Core：{needle}"
    assert "SHA256" not in ade_page and "AdePatchJson(" not in ade_page, "patch trace/digest 构造仍在页面里"

    for needle in (
        "var vm = FormPreviewRenderer.Render(p);",
        "private void RenderSummary(PreviewViewModel vm)",
        "private void RenderItems(PreviewViewModel vm)",
        "private void RenderSources(PreviewViewModel vm)",
    ):
        assert needle in form_page, f"FormPreviewPage 未实质委派到 Core 渲染器：{needle}"
    for gone in ("FormPreviewText.BlockLine(", "FormPreviewText.PageBody(", "FormPreviewText.QaLine(", "FormPreviewText.CardsStatus("):
        assert gone not in form_page, f"FormPreviewPage 仍自行拼形态文案：{gone}"
    assert "FormPreviewText.SourceResult(" in form_page and "FormPreviewText.VerifyResult(" in form_page


def test_a04_core_tests_wired_with_at_least_four_checks_each() -> None:
    program = _read(TESTS / "Program.cs")
    for runner in ("AdeApplyTests.Run(Check)", "FormPreviewRendererTests.Run(Check)"):
        assert runner in program, f"App.Core.Tests runner 未接线 {runner}"
    for name, needles in (
        ("AdeApplyTests.cs", (
            "AdePathPolicy.IsWritableRef", "AdePathPolicy.ResolveWritableRef", "AdeArtifactApplier.Apply",
            "AdeApplyCoordinator.TryApply", "AdeApplyOutcome", "IAdeApplyGateway",
            "claim patch 已应用", "annotation patch 已应用", "找不到 claim", "先选文档",
        )),
        ("FormPreviewRendererTests.cs", (
            "FormPreviewRenderer.Render", "PreviewViewModel", "ShowLongform", "ShowCards", "ShowQa",
            "PageButtons", "SourceItems", "NotAlignedSuffix", "TabIndex", "DefaultAnchor",
        )),
    ):
        text = _read(TESTS / name)
        for needle in needles:
            assert needle in text, f"{name} 未覆盖 {needle}"
        checks = len(re.findall(r"\bcheck\(", text))
        assert checks >= 4, f"{name} 只有 {checks} 条 check 断言（A-04 要求 ≥4）"
