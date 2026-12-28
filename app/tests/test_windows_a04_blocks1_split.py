"""A-04 块行数收口（blocks-1）：RunAssemble / FillAdeNodes / OnPrint 实质拆分的静态门。

锁（只读 ratchet 的口径，不改阈值/baseline）：
1. 三个指定成员块 ≤60 行。
2. 触碰文件全部成员块 ≤60 行（新 Core helper 同样受锁）。
3. 页面实质委派到 Core：WorkbenchAssembleFlow / AdeGraphProjector / PrintPaginator.TaskTitle，
   旧本地函数（AddBlock / RootOf / DepthOf）已移除，控件/服务/文案锚点保持。
4. 新 Core helper 已由 App.Core.Tests.A04BlockHelperTests 接线覆盖（≥20 条 check）。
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
    spec = importlib.util.spec_from_file_location("a04_blocks1_ratchet", RATCHET)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._member_blocks(mod._read_all())


def _find(blocks: list[dict], file_suffix: str, signature_part: str) -> dict:
    hits = [b for b in blocks if b["file"].endswith("/" + file_suffix) and signature_part in b["signature"]]
    assert hits, f"没找到成员块 {file_suffix}::{signature_part}"
    return hits[0]


def test_a04_blocks1_assigned_blocks_are_at_most_60() -> None:
    blocks = _blocks()
    for suffix, signature in (
        ("WorkbenchPage.Assemble.cs", "private bool RunAssemble(bool allSources)"),
        ("WorkbenchPage.Agent.cs", "private void FillAdeNodes(WorkbenchGraphView graph)"),
        ("ReaderPage.xaml.cs", "private async void OnPrint(object sender, RoutedEventArgs e)"),
    ):
        block = _find(blocks, suffix, signature)
        assert block["lines"] <= 60, f"{suffix}::{signature} 回胀：{block['lines']} 行（A-04 ≤60）"


def test_a04_blocks1_touched_files_stay_at_most_60() -> None:
    touched = (
        "WorkbenchPage.Assemble.cs",
        "WorkbenchPage.Agent.cs",
        "ReaderPage.xaml.cs",
        "WorkbenchAssembleFlow.cs",
        "AdeGraphProjector.cs",
        "PrintPaginator.cs",
    )
    blocks = [b for b in _blocks() if any(b["file"].endswith("/" + name) for name in touched)]
    assert blocks, "blocks-1 目标文件没有解析到成员块"
    worst = max(blocks, key=lambda b: b["lines"])
    assert worst["lines"] <= 60, f"目标文件仍有 >60 行成员块：{worst}"


def test_a04_blocks1_pages_delegate_to_core_helpers() -> None:
    assemble = _read(PAGES / "WorkbenchPage.Assemble.cs")
    for needle in (
        "WorkbenchAssembleFlow.ResolveTitle(allSources, DocTitleText.Text)",
        "WorkbenchAssembleFlow.ComposeSourceText(sourceTexts, BlockText.Text)",
        "WorkbenchAssembleFlow.DescribePlan(",
        "WorkbenchAssembleFlow.DescribeAssembled(",
        "WorkbenchAssembleFlow.DescribeMissingPlan(",
        "private List<WorkbenchClaimView> ReadAssembleClaims()",
        "private string ResolveAssembleText(bool allSources)",
        "private void ShowAssemblePlan(ProductionWorkbench workbench)",
        "private void PersistAssembleProvenance(ProductionWorkbench workbench)",
        "WorkbenchJsonBoundary.ClaimObjects(claims)",
        "WorkbenchJsonBoundary.AssembleInputsObject(_assembleInputs)",
        "WorkbenchJsonBoundary.ProvenanceFor(_assembleInputs, _assetProvenance)",
        "WorkbenchJsonBoundary.AttachAssetProvenance(workbench, provenance)",
        "WorkbenchJsonBoundary.ProvenanceIndented(provenance)",
        "_svc.Production.Require().Validate(workbench.Markdown, workbench.LastSpec, workbench.LastPlan, \"L0\")",
    ):
        assert needle in assemble, f"WorkbenchPage.Assemble.cs 缺锚点/未委派：{needle}"
    assert "void AddBlock(" not in assemble, "RunAssemble 的内联 AddBlock 应已拆出"
    assert "var sourceTexts = new List<string>();" not in assemble, "正文收集仍内联在 RunAssemble"

    agent = _read(PAGES / "WorkbenchPage.Agent.cs")
    for needle in (
        "AdeGraphProjector.Project(graph)",
        "var byId = projection.Nodes.DistinctBy(n => n.NodeId).ToDictionary(n => n.NodeId);",
        "_adeNodes.Add(node);",
        "_adeChildren[pair.Key] = pair.Value",
        "ApplyAdeFilter();",
    ):
        assert needle in agent, f"WorkbenchPage.Agent.cs 缺 ADE 图投影委派锚点：{needle}"
    assert "int DepthOf(" not in agent and "string RootOf(" not in agent, "ADE 图本地递归函数应已搬进 Core"

    main = _read(PAGES / "WorkbenchPage.xaml.cs")
    assert "List<AdeGraphNode> _adeNodes" in main and "List<AdeGraphNode> _adeView" in main
    assert "AdeGraphNode? node" in main
    assert "record AdeNode(" not in main, "页面私有 AdeNode 已由 Core AdeGraphNode 取代"

    reader = _read(PAGES / "ReaderPage.xaml.cs")
    for needle in (
        "TryBeginPrint(out var hwnd)",
        "BuildPrintPages();",
        "AttachPrintDocument();",
        "AttachPrintTask(hwnd);",
        "DetachPrintTask();",
        "PrintPaginator.TaskTitle(DocTitleLabel())",
        "private bool TryBeginPrint(out IntPtr hwnd)",
        "private void BuildPrintPages()",
        "private static StackPanel BuildPrintPage(string chunk)",
        "private void AttachPrintDocument()",
        "private void AttachPrintTask(IntPtr hwnd)",
        "private void DetachPrintTask()",
        "private void ShowPrintNote(string text)",
        "App.ReportUiException(uiEx, \"OnPrint\")",
        "PrintTrace(\"paginate-event\")",
        "PrintTrace(\"preview page=\" + args.PageNumber)",
        "_printManager.PrintTaskRequested -= _printTaskRequested",
    ):
        assert needle in reader, f"ReaderPage.xaml.cs 缺打印拆分锚点：{needle}"

    flow = _read(CORE / "Domain" / "Workbench" / "WorkbenchAssembleFlow.cs")
    for needle in (
        "public static class WorkbenchAssembleFlow",
        "public static string ComposeSourceText(",
        "public static string ResolveTitle(bool allSources, string? docTitle)",
        "public static string DescribePlan(",
        "public static string DescribeMissingPlan(string? planSchema)",
        "public static string DescribeAssembled(int markdownLength, int uncitedCount)",
    ):
        assert needle in flow, f"WorkbenchAssembleFlow 缺 {needle}"

    projector = _read(CORE / "Domain" / "Workbench" / "AdeGraphProjector.cs")
    for needle in (
        "public sealed record AdeGraphNode(",
        "public sealed class AdeGraphProjection",
        "public static class AdeGraphProjector",
        "public static AdeGraphProjection Project(WorkbenchGraphView graph)",
        "private static string RootOf(",
        "private static int DepthOf(",
        "private static int Compare(",
        "if (!seen.Add(id)) return id;",
        "if (!kids.Contains(to)) kids.Add(to);",
        "if (parentOf.TryGetValue(id, out var target)) return RootOf(target, seen, types, parentOf, docOf);",
        "type is \"document\" or \"module\" or \"artifact\" or \"code\" or \"dataset\"",
    ):
        assert needle in projector, f"AdeGraphProjector 缺 {needle}"

    paginator = _read(CORE / "PrintPaginator.cs")
    assert "public static string TaskTitle(string? docTitle)" in paginator
    assert "string.IsNullOrWhiteSpace(docTitle) ? \"NF Studio\" : docTitle" in paginator


def test_a04_blocks1_core_helpers_are_tested() -> None:
    program = _read(TESTS / "Program.cs")
    assert "A04BlockHelperTests.Run(Check)" in program, "App.Core.Tests 未接线 A04BlockHelperTests"
    tests = _read(TESTS / "A04BlockHelperTests.cs")
    for needle in (
        "WorkbenchAssembleFlow.ComposeSourceText",
        "WorkbenchAssembleFlow.ResolveTitle",
        "WorkbenchAssembleFlow.DescribePlan",
        "WorkbenchAssembleFlow.DescribeMissingPlan",
        "WorkbenchAssembleFlow.DescribeAssembled",
        "AdeGraphProjector.Project",
        "AdeGraphNode",
        "PrintPaginator.TaskTitle",
    ):
        assert needle in tests, f"A04BlockHelperTests 未覆盖 {needle}"
    checks = len(re.findall(r"\bcheck\(", tests))
    assert checks >= 20, f"A04BlockHelperTests 只有 {checks} 条 check 断言"
