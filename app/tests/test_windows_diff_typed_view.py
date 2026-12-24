"""A-02：DiffPage 接入 typed Diff domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. DiffPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/System.Text.Json/GetValue<）。
2. 读/展示路径全部经 Domain/Diff 的 DiffViewParser + typed view + DiffPageViewModel；diff-save 经 DiffJson 原样回传。
3. 页面仍直接调 DiffService 的 8 个 op（_svc.Diff.*），保住 V6-43 的 Studio 静态契约。
4. XAML 控件名/事件/旧文案锚点保持不变。
5. Core 测试接线存在。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Diff"
PAGE = SRC / "NFStudio.App" / "Pages" / "DiffPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "DiffPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 历史兼容层会给旧测试注入 _svc.→AppServices. 等；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def test_diff_domain_files_exist() -> None:
    for name in (
        "DiffViews.cs",
        "DiffText.cs",
        "DiffViewParser.cs",
        "DiffResultParser.cs",
        "DiffPageViewModel.cs",
        "DiffJson.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Diff typed 领域文件 {name}"


def test_diff_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"DiffPage.xaml.cs 仍含 {forbidden}"
    assert ".ToJsonString(" not in page
    assert "Truth(" not in page


def test_diff_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    assert "using NFStudio.App.Core.Domain.Diff;" in page
    for needle in (
        "DiffPageViewModel", "_vm.ApplyReport(", "_vm.Reset(", "_vm.Changes", "_vm.CurrentReportId(",
        "_vm.ResolveChangeId(", "DiffReport", "DiffChange", "DiffViewParser.Report(", "DiffViewParser.Verify(",
        "DiffViewParser.ReportList(", "DiffViewParser.Save(", "DiffViewParser.Accept(", "DiffViewParser.AcceptanceList(",
        "DiffViewParser.Source(", "DiffJson.ReportObject(_vm.CurrentReport)",
    ):
        assert needle in page, f"DiffPage 未接 typed 域：{needle}"

    parser = _read(DOMAIN / "DiffViewParser.cs") + _read(DOMAIN / "DiffResultParser.cs")
    for name in (
        "Report(", "ReportList(", "Verify(", "Save(", "Accept(", "AcceptanceList(", "Source(",
        "ParseReport(", "ParseSummary(", "ParseInputSide(", "ParseChange(", "ParseSide(", "ParseLineDiff(",
        "ParseHunk(", "ParseReportList(", "ParseVerify(", "ParseAcceptanceList(", "ParseSource(", "ParseIssues(",
        "ParseInvalid(",
    ):
        assert name in parser, f"DiffViewParser 缺 {name}"
    assert "JsonSerializer" not in parser and "JsonSerializer" not in _read(DOMAIN / "DiffViews.cs")

    views = _read(DOMAIN / "DiffViews.cs")
    for name in (
        "DiffSourceRef", "DiffSide", "DiffLine", "DiffHunk", "DiffLineDiff", "DiffChange", "DiffSummary",
        "DiffInputSide", "DiffInputs", "DiffAlign", "DiffReport", "DiffInvalidFile", "DiffReportRow",
        "DiffReportListView", "DiffIssue", "DiffVerifyInput", "DiffVerifyView", "DiffSaveView", "DiffChosen",
        "DiffAcceptView", "DiffAcceptPointer", "DiffAcceptCurrent", "DiffAcceptRow", "DiffAcceptanceListView",
        "DiffSourceSummary", "DiffSourceItem", "DiffSourceView",
    ):
        assert name in views, f"DiffViews 缺 typed view {name}"

    for path in DOMAIN.glob("*.cs"):
        text = _read(path)
        assert "Microsoft.UI.Xaml" not in text, f"{path.name} 不应依赖 XAML"
    vm = _read(DOMAIN / "DiffPageViewModel.cs")
    for name in ("CurrentReportId(", "ResolveChangeId(", "ApplyReport(", "Reset(", "CurrentReport", "Changes"):
        assert name in vm, f"DiffPageViewModel 缺 {name}"
    assert "System.Text.Json" not in vm and "JsonObject" not in vm
    json = _read(DOMAIN / "DiffJson.cs")
    assert "report.RawJson" in json and "JsonNode.Parse" in json and "JsonObject" in json
    text = _read(DOMAIN / "DiffText.cs")
    assert "NodeText(" in text and "JsonValueKind.String" in text and "JsonSerializer.Serialize" in text


def test_page_keeps_v6_43_diff_service_and_state_anchors() -> None:
    page = _read(PAGE)
    for call in (
        "_svc.Diff.Build(fromSpec, toSpec)", "_svc.Diff.Show(id)", "_svc.Diff.Verify(id)", "_svc.Diff.List()",
        "_svc.Diff.Save(DiffJson.ReportObject(_vm.CurrentReport)", "_svc.Diff.Accept(id, side, true",
        "_svc.Diff.ListAcceptances()", "_svc.Diff.Source(id, cid)",
    ):
        assert call in page, f"DiffPage 缺既有 DiffService 调用锚点 {call}"
    assert "_svc = e.Parameter as ServiceGraph ?? _svc;" in page
    for token in (
        "VirtualKey.Escape", "VirtualKey.Enter", "NF-AD-001", "NF-AD-002", "NF-AD-003", "NF-AD-005", "NF-AD-006",
        "NF-AD-007", "NF-AD-008", "NF-AD-009", "NF-AD-011", "NF-AD-012", "NF-AD-013", "NF-AD-014", "NF-AD-016",
        "line_diff", "source_refs", "report_digest", "[CHANGED]", "[ADDED]", "[REMOVED]", "[IDENTICAL]", "[?]",
        "StateTag(", "diff 服务未就绪：",
    ):
        assert token in page, f"DiffPage 缺旧契约/文案锚点 {token}"


def test_page_keeps_xaml_handlers_controls_and_old_copy() -> None:
    xaml = _read(XAML)
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted(
        {"OnPageKeyDown", "OnBack", "OnFromKeyDown", "OnToKeyDown", "OnBuild", "OnListReports", "OnChangeSelected",
         "OnShowReport", "OnVerifyReport", "OnSource", "OnSaveReport", "OnAccept", "OnListAcceptances"}
    ), f"DiffPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        assert handler in page, f"DiffPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "RootText", "FromBox", "ToBox", "SummaryText", "DigestText", "BeforeList", "AfterList", "ChangesList",
        "HunkText", "VerifyText", "SourceText", "ReportIdBox", "ChangeIdBox", "AcceptSideBox", "AcceptConfirmCheck",
        "AcceptReasonBox", "AcceptanceText", "SaveConfirmCheck", "SaveReasonBox", "StatusText", "ErrorText",
    ):
        assert f'x:Name="{control}"' in xaml and control in page, f"DiffPage 控件名/使用缺失：{control}"
    for anchor in (
        "数据根：", " · diff build/show/verify/list/source 只读不写数据根、不改交付指针；只有显式保存才写 assembly-diffs/；只有显式选侧 + 确认的 accept 才写 delivery-acceptances/ 记录与 current.json 指针",
        "[NF-AD-001] 需要 from 与 to（如 run:runs/po_demo/r1 与 run:runs/po_demo/r2，或 output:out/from.md 与 output:out/to.md）",
        "比较失败（见错误码与修复；形态不一致 NF-AD-016，输入不安全 NF-AD-002，摘要不符 NF-AD-003）",
        "（只读：未写数据根、未改交付指针）", "line_diff algorithm=", "@@ -", " · state=",
        "[before] digest=", "[after]  digest=", " ordinal=",
        "（无 before：added）", "（无 after：removed）", "[IDENTICAL] 0 changes · from/to 内容 digest 相同 → identical=",
        "两侧装配结果一致：没有 [CHANGED] / [ADDED] / [REMOVED]；identical 只在 0 changes 且内容 digest 相同 时为 true",
        "diff 报告清单：共 ", "[DIFF] ", "[INVALID] ", "已列出 diff 报告", "需要报告 id（ad_...）或先比较一次",
        "显示失败：报告被改（NF-AD-005）或不存在（NF-AD-006）", "已显示并复核 diff 报告 ",
        " · current=", " · recomputed=", " · verify_digest=", "[INPUT ", " resolved=", "[ISSUE] ",
        "已复核 diff 报告：valid=", "stale=", "需要 change id（chg_...）或先选中一条 change", "source ",
        " · source_digest=", " · excerpt=", "已回源：", " fresh",
        "[NF-AD-007] 保存 diff 报告被拒绝：缺少显式确认（勾选确认框）；修复：先看报告，再勾选确认并填非空原因",
        "未保存：缺确认", "[NF-AD-008] 保存 diff 报告被拒绝：原因不能为空；修复：填写非空保存原因", "未保存：空原因",
        "没有可保存的 diff 报告：先比较一次",
        "保存失败：报告被改 NF-AD-005 / 同 id 异内容 NF-AD-009 / 写盘失败；未改交付指针",
        "已保存 diff 报告：", "保存未改交付指针）", "需要已保存报告 id（ad_...）：接受只针对已保存报告",
        "未接受：未选侧",
        "[NF-AD-011] 接受 diff 结果被拒绝：必须显式选择 side=from 或 side=to（绝不默认选边/不自动选新）",
        "未接受：缺确认",
        "[NF-AD-012] 接受 diff 结果被拒绝：缺少显式确认（勾选确认框）；修复：先看差异，再勾选确认并填原因",
        "接受被拒绝：stale NF-AD-013 / 被改 NF-AD-005 / 冲突 NF-AD-014（见错误码与修复）",
        "已显式接受：side=", " · acceptance=", " · accepted_by=", " · accept_digest=",
        " · 记录存于 delivery-acceptances/", ".json，current.json 指针指向它（比较/保存从未改指针）",
        "已接受 diff 结果：side=", "接受记录：共 ", " 条 · invalid ", "[CURRENT] valid=", " · acceptance=",
        "[CURRENT] 无（还没有显式 accept；比较/保存不会自动产生交付版指针；绝不自动选新）", "[ACCEPT] ",
        "已列出接受记录与当前交付版指针",
    ):
        assert anchor in page, f"DiffPage 缺旧文案 {anchor}"


def test_diff_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "DiffViewTests.Run(Check)" in program
    tests = _read(TESTS / "DiffViewTests.cs")
    for needle in (
        "DiffViewParser.Report(", "DiffViewParser.ReportList(", "DiffViewParser.Verify(", "DiffViewParser.Save(",
        "DiffViewParser.Accept(", "DiffViewParser.AcceptanceList(", "DiffViewParser.Source(", "DiffJson.ReportObject(",
        "new DiffPageViewModel()", "JsonNode.DeepEquals(", "CoreResponse.Parse(",
    ):
        assert needle in tests, f"DiffViewTests 未覆盖 {needle}"
