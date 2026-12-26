"""A-02：RebuildPage 接入 typed Domain/Rebuild 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. RebuildPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示路径全部经 Domain/Rebuild 的 typed view / parser / view model；五个服务调用仍在页面。
3. XAML 控件名/事件/旧文案锚点保持不变，v6_39 静态锚点仍在。
4. Domain/Rebuild 不依赖 UI；JsonObject 只允许出现在 write-back payload 边界文件。
5. Core 测试已接线，payload 有原文往返单测。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Rebuild"
PAGE = SRC / "NFStudio.App" / "Pages" / "RebuildPage.xaml.cs"
STATES = SRC / "NFStudio.App" / "Pages" / "RebuildPage.States.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "RebuildPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
SERVICE = SRC / "NFStudio.App.Core" / "RebuildService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

DOMAIN_FILES = (
    "RebuildViews.cs",
    "RebuildJson.cs",
    "RebuildViewParser.cs",
    "RebuildText.cs",
    "RebuildReportPayload.cs",
    "RebuildPageViewModel.cs",
)
JSON_NODE_FILES = tuple(n for n in DOMAIN_FILES if n != "RebuildReportPayload.cs")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：旧中文锚点改从 zh-CN resw 读回；resw 实际换行还原为旧 C# 字面量的 \\n 转义形式。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Rebuild 引用的 key: {missing}"
    return "\n".join(resw[key].replace("\n", "\\n") for key in keys)


def test_rebuild_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Rebuild typed 领域文件 {name}"


def test_rebuild_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "JsonSerializer"):
        assert forbidden not in page, f"RebuildPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page
    assert "_svc.Ensure()" not in page


def test_rebuild_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Rebuild;",
        "RebuildPageViewModel",
        "RebuildReportView",
        "RebuildViewParser.",
        "RebuildPageText.",
        "_vm",
        "AcceptReport(",
        "_vm.Clear(",
        "_vm.Report",
        "_vm.EntryRows",
        "Payload",
    ):
        assert needle in page, f"RebuildPage 未接 typed view model：{needle}"

    for call in (
        "RebuildViewParser.Report(",
        "RebuildViewParser.Listing(",
        "RebuildViewParser.Verification(",
        "RebuildViewParser.Saved(",
        "RebuildPageText.ReportVerdict(",
        "RebuildPageText.ReportDigest(",
        "RebuildPageText.EntryLine(",
        "RebuildPageText.Blockers(",
        "RebuildPageText.EntryDetail(",
        "RebuildPageText.Listing(",
        "RebuildPageText.Verification(",
        "RebuildPageText.VerifyStatus(",
        "RebuildPageText.SavedStatus(",
    ):
        assert call in page, f"RebuildPage 未走 typed 解析/文案：{call}"

    # 同一 RebuildService 的五个调用仍在页面（v6_39 经 RebuildService 走同一核心 op）。
    for service_call in (
        "_svc.Rebuild.Verify(",
        "_svc.Rebuild.Show(",
        "_svc.Rebuild.VerifyReport(",
        "_svc.Rebuild.List(",
        "_svc.Rebuild.Save(",
    ):
        assert service_call in page, f"RebuildPage 未保留同一 RebuildService 调用：{service_call}"
    assert "_svc.Rebuild.Save(_vm.Report.Payload" in page, "Save 仍经 typed report 的 write-back payload"

    vm = _read(DOMAIN / "RebuildPageViewModel.cs")
    assert "public sealed class RebuildPageViewModel" in vm
    assert "public RebuildReportView? Report" in vm
    assert "EntryRows" in vm
    for method in ("Clear(", "AcceptReport("):
        assert method in vm, f"RebuildPageViewModel 缺方法 {method}"
    assert "RebuildService" not in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_rebuild_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"

    for name in JSON_NODE_FILES:
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", texts[name]), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"

    payload = texts["RebuildReportPayload.cs"]
    assert "System.Text.Json.Nodes" in payload
    assert "JsonSerializer.Deserialize<JsonObject>" in payload
    assert "implicit operator JsonObject" in payload
    assert "JsonNode" not in re.sub(r"\bJsonObject\b", "", re.sub(r"\bJsonNodeOptions\b", "", payload))

    views = texts["RebuildViews.cs"]
    for name in (
        "RebuildPairView", "RebuildFirstDiffView", "RebuildEntryView", "RebuildBlockerView",
        "RebuildReportSummaryView", "RebuildIsolationView", "RebuildRunRefView", "RebuildReportView",
        "RebuildReportRowView", "RebuildInvalidReportRowView", "RebuildReportListView",
        "RebuildVerifyIssueView", "RebuildVerifyView", "RebuildSaveView",
    ):
        assert name in views, f"RebuildViews 缺 typed view {name}"

    parser = texts["RebuildViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Report(", "Listing(", "Verification(", "Saved("):
        assert method in parser, f"RebuildViewParser 缺 {method}"
    assert "class RebuildViewParser" in parser
    assert "class RebuildPageText" in texts["RebuildText.cs"]

    helper = texts["RebuildJson.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "OrdinalIgnoreCase" in helper, "Truth 字符串 true 语义丢失"
    assert "ValueKind == JsonValueKind.True" in helper, "Truth 严格 JSON true 语义丢失"


def test_rebuild_text_copy_anchors() -> None:
    text_src = _read(DOMAIN / "RebuildText.cs")
    text = text_src + "\n" + _zh_copy(text_src)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "[EQUAL]", "[DIFFERENT]", "[MISSING]", "[EXTRA]", "ToUpperInvariant",
        "∅", " (", "B)",
        "verdict=", "通过：同输入同字节，全部条目相等", "不同：按条目 path / first_diff 定位",
        "阻断：见 blockers，错误码与 fix，不假通过",
        " · summary: total=", " equal=", " different=", " missing=", " extra=",
        " · by_kind: slot=", " file=", " output=",
        "报告 ", " · report_digest=", " · order=", " run=", "@r", " run_dir=",
        " · baseline_manifest_digest=", " rebuild_manifest_digest=",
        " · isolation: temp=", " temp_root_cleaned=", " original_unchanged=",
        " kind=", " key=", " slot=", " path=", " old=", " → new=", " relative_path=",
        "first_diff: offset=", " line=", " encoding=", " truncated=", r"\n  old: ", r"\n  new: ",
        "（state=equal：old/new digest+bytes 相同，无差异）",
        " · fix: ",
        "已保存重建报告 ", " 份（root=", "；旧报告不覆盖）", " · verdict=", " · valid=", " issues=",
        " · order=", " run=", " · report_digest=", " · ",
        "[INVALID] id=", " code=", " message=",
        "ok=", " valid=", " report_id=", " report_verdict=",
        "digest_match=", " id_match=", " schema_ok=", " summary_ok=", " verdict_ok=",
        " entries_checked=", " evidence_checked=", " computed_digest=", " verify_digest=",
        "问题 [", "] ", " · ",
        "已重建：通过 identical（同输入同字节）", "已重建：不同 different（见 entries 与 first_diff）",
        "已重建：阻断 blocked（见 blockers）",
        "已保存：", "（already=", "，report_digest=", "）",
    ):
        assert anchor in text, f"RebuildText 缺旧文案锚点 {anchor!r}"

    page_src = _read(PAGE)
    page = page_src + "\n" + _zh_copy(page_src)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "重建验证", "未重建：缺订单 id", "重建验证调用失败（见错误码与修复）",
        "[NF-RB-001] 需要生产单 id（po_...）；修复：先在订单页建单并 release + run",
        "（该行不是可比条目；可能为空表提示）", "已列出已保存重建报告",
        "[NF-RB-001] 需要报告 id（rb_...）；修复：先重建验证并保存，或从列表选择",
        "显示失败：报告被改/不自洽/不存在", "已显示报告（复算摘要/自洽通过）",
        "[NF-RB-001] 需要报告 id（rb_...）",
        "[NF-RB-025] 报告被改/不自洽或基线证据已变（stale）；修复：重新 rebuild verify 生成新报告",
        "复核失败：ok=false", "已复核：报告自洽且基线证据未变",
        "[NF-RB-001] 没有可保存的报告：先一键重建验证",
        "[NF-RB-021] 保存重建报告被拒绝：缺少显式确认（勾选确认框）；修复：看报告后勾选确认并填原因再保存",
        "未保存：缺确认",
        "[NF-RB-022] 保存重建报告被拒绝：原因不能为空；修复：填写非空保存原因",
        "未保存：空原因", "保存失败：旧报告不覆盖 / 报告不自洽 / 写盘失败",
        "数据根：", "(未就绪)",
        " · rebuild-verify 只在系统临时目录隔离重建并清理；不写原交付；只有保存报告才写 root/rebuild-reports/",
    ):
        assert anchor in page, f"RebuildPage 缺旧文案/行为锚点 {anchor}"

    combined = page + "\n" + _read(XAML) + "\n" + text + "\n" + _read(SERVICE)
    for anchor in (
        "AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground",
        "重建验证", "verdict", "identical", "different", "blocked", "first_diff", "offset", "line", "old", "new",
        "[EQUAL]", "[DIFFERENT]", "[MISSING]", "[EXTRA]", "report_digest", "NF-RB-030", "NF-RB-021",
        "NF-RB-022", "NF-RB-025", "rebuild-verify", "rebuild-report-save", "rebuild-report-verify",
        "rebuild-report-list", "未跑", "不只颜色", "读屏", "屏幕阅读器",
    ):
        assert anchor in combined, f"RebuildPage 缺旧契约锚点 {anchor}"


def test_rebuild_page_keeps_handlers_controls_and_v6_39_anchors() -> None:
    page = _read(PAGE)
    states = _read(STATES)
    xaml = _read(XAML)
    back = _read(PAGE_BACK)
    for handler in ("OnPageKeyDown", "OnOrderIdKeyDown", "OnVerify", "OnEntryClick", "OnList", "OnShow",
                    "OnVerifyReport", "OnSave", "OnEntriesEmptyAction", "OnErrorAction"):
        assert handler in xaml, f"RebuildPage.xaml 缺事件 {handler}"
        assert handler in page or handler in states, f"RebuildPage 缺处理器 {handler}"
    assert "OnBack" in xaml and "OnBack" in back, "RebuildPage 返回处理器/绑定丢失"
    for control in (
        "BackButton", "RootText", "OrderIdBox", "VerifyButton", "ListButton", "VerdictText", "DigestText",
        "EntriesList", "EntriesEmptyState", "DiffText", "BlockersText", "ReportIdBox", "ShowButton",
        "VerifyReportButton", "ReportVerifyText", "SaveConfirmCheck", "SaveReasonBox", "SaveButton",
        "StatusText", "ErrorText", "ErrorState",
    ):
        assert control in xaml, f"RebuildPage.xaml 缺控件 {control}"
    for method in ("ClearDisplay", "ShowReport", "OnVerify", "OnEntryClick", "OnList", "OnShow",
                   "OnVerifyReport", "OnSave", "OnPageKeyDown", "OnOrderIdKeyDown", "AddLines"):
        assert method in page, f"RebuildPage 缺旧方法锚点 {method}"
    page_copy = page + "\n" + _zh_copy(page)
    for anchor in ("VirtualKey.Escape", "VirtualKey.Enter", "NF-RB-001", "NF-RB-021", "NF-RB-022", "NF-RB-025"):
        assert anchor in page_copy, f"RebuildPage 缺 v6_39 静态锚点 {anchor}"
    for anchor in ("PageStates.RebuildFailed", "ShowEntriesEmpty", "HideEntriesEmpty", "ShowRebuildServiceUnavailable"):
        assert anchor in states, f"RebuildPage.States 缺状态接线 {anchor}"


def test_rebuild_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "RebuildViewTests.Run(Check)" in program
    tests = _read(TESTS / "RebuildViewTests.cs")
    for needle in (
        "RebuildViewParser.Report", "RebuildViewParser.Listing", "RebuildViewParser.Verification",
        "RebuildViewParser.Saved", "RebuildPageText.ReportVerdict", "RebuildPageText.ReportDigest",
        "RebuildPageText.EntryLine", "RebuildPageText.Blockers", "RebuildPageText.EntryDetail",
        "RebuildPageText.Listing", "RebuildPageText.Verification", "RebuildPageText.VerifyStatus",
        "RebuildPageText.SavedStatus", "RebuildPageText.Pair", "RebuildPageText.StateTag",
        "RebuildReportPayload", "RebuildPageViewModel", "AcceptReport", "Clear",
        "JsonNode.DeepEquals", "[EQUAL]", "[DIFFERENT]", "[MISSING]", "[EXTRA]", "first_diff",
        "∅", "NF-RB-030", "NF-RB-025", "（state=equal：old/new digest+bytes 相同，无差异）",
        "已保存重建报告 ", "[INVALID]", "TrUe", "already=false",
    ):
        assert needle in tests, f"RebuildViewTests 未覆盖 {needle}"


def test_rebuild_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    text = _read(DOMAIN / "RebuildText.cs")
    keys = set(UX_REF.findall(page)) | set(UX_REF.findall(text))
    assert len(keys) >= 32, f"Rebuild UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"Rebuild 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Rebuild 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
        assert sorted(re.findall(r"\{\d+\}", zh[key])) == sorted(re.findall(r"\{\d+\}", en[key])), f"占位符不一致: {key}"
    for needle in (
        'UxText.Format("UxCode_Rebuild_RootTextFormat"',
        'UxText.Get("UxCode_Rebuild_RootNotReady")',
        'UxText.Get("UxCode_Rebuild_OrderIdRequiredError")',
        'UxText.Get("UxCode_Rebuild_NoOrderIdNotRebuilt")',
        'UxText.Get("UxCode_Rebuild_VerifyCallFailed")',
        'UxText.Get("UxCode_Rebuild_EntryNotComparable")',
        'UxText.Get("UxCode_Rebuild_ListingSavedReports")',
        'UxText.Get("UxCode_Rebuild_ReportIdRequiredWithHintError")',
        'UxText.Get("UxCode_Rebuild_ShowFailedReportInvalid")',
        'UxText.Get("UxCode_Rebuild_ReportShownVerified")',
        'UxText.Get("UxCode_Rebuild_ReportIdRequiredError")',
        'UxText.Get("UxCode_Rebuild_VerifyOkStatus")',
        'UxText.Get("UxCode_Rebuild_VerifyStaleError")',
        'UxText.Get("UxCode_Rebuild_VerifyFailedStatus")',
        'UxText.Get("UxCode_Rebuild_NoSavableReportError")',
        'UxText.Get("UxCode_Rebuild_SaveConfirmRequiredError")',
        'UxText.Get("UxCode_Rebuild_SaveNotSavedNoConfirm")',
        'UxText.Get("UxCode_Rebuild_SaveReasonRequiredError")',
        'UxText.Get("UxCode_Rebuild_SaveNotSavedNoReason")',
        'UxText.Get("UxCode_Rebuild_SaveFailedStatus")',
    ):
        assert needle in page, f"RebuildPage 缺资源路由: {needle}"
    for needle in (
        'CoreUxText.Get("UxCode_Rebuild_VerdictMeaningIdentical")',
        'CoreUxText.Get("UxCode_Rebuild_VerdictMeaningDifferent")',
        'CoreUxText.Get("UxCode_Rebuild_VerdictMeaningBlocked")',
        'CoreUxText.Format("UxCode_Rebuild_ReportVerdictFormat"',
        'CoreUxText.Format("UxCode_Rebuild_ReportDigestFormat"',
        'CoreUxText.Get("UxCode_Rebuild_EntryEqualNoDiffNote")',
        'CoreUxText.Format("UxCode_Rebuild_ListingHeaderFormat"',
        'CoreUxText.Format("UxCode_Rebuild_IssueLineFormat"',
        'CoreUxText.Get("UxCode_Rebuild_VerifyStatusIdentical")',
        'CoreUxText.Get("UxCode_Rebuild_VerifyStatusDifferent")',
        'CoreUxText.Get("UxCode_Rebuild_VerifyStatusBlocked")',
        'CoreUxText.Format("UxCode_Rebuild_SavedStatusFormat"',
    ):
        assert needle in text, f"RebuildText 缺资源路由: {needle}"
    for src in (page, text):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    for p in sorted(DOMAIN.glob("*.cs")):
        src = _read(p)
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"
    assert "数据根：" not in page and "已重建：通过 identical（同输入同字节）" not in text
    assert "已保存重建报告 " not in text
