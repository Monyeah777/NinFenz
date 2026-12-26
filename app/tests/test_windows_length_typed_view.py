"""A-02：LengthPage 接入 typed LengthPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. LengthPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示/写入路径全部经 Domain/Length 的 typed view model（LoadSpec/Check/SetSpecBudget/SavePreset）。
3. XAML 控件名/事件/旧文案锚点保持不变，v6_25 静态锚点仍在，core 测试接线存在。
4. Domain/Length 不依赖 UI；parser/views/text/Json 边界只用 JsonElement；
   LengthService 的 JsonObject 契约只在 LengthPageViewModel 薄边界出现。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Length"
PAGE = SRC / "NFStudio.App" / "Pages" / "LengthPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "LengthPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')

DOMAIN_FILES = (
    "LengthViews.cs",
    "LengthJson.cs",
    "LengthParser.cs",
    "LengthText.cs",
    "LengthPageViewModel.cs",
)


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()

def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """I-02 H2：旧中文锚点改从 zh-CN resw 读回（格式模板的转义花括号还原为字面花括号）。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Length 引用的 key: {missing}"
    return "\n".join(resw[key].replace("{{", "{").replace("}}", "}") for key in keys)


def test_length_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Length typed 领域文件 {name}"


def test_length_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"LengthPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page
    assert "_svc.Length.Require()" not in page


def test_length_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "LengthPageViewModel",
        "LengthBudgetView",
        "LengthCheckReportView",
        "LengthItemView",
        "LengthText.",
        "_vm",
        "call.Value",
        "call.Response",
        "load.Value",
        "load.Value is not { } budget",
    ):
        assert needle in page, f"LengthPage 未接 typed view model：{needle}"

    for call in ("_vm.LoadSpec(", "_vm.Check(", "_vm.SetSpecBudget(", "_vm.SavePreset("):
        assert call in page, f"LengthPage 未走 typed view model 调用：{call}"

    for text in (
        "LengthText.Budget(", "LengthText.ItemLine(", "LengthText.Summary(", "LengthText.Usage(",
        "LengthText.Over(", "LengthText.Detail(", "LengthText.StatusAfterCheck(",
        "LengthText.Preflight(", "LengthText.PreflightStatus(",
        "LengthText.SavedTemplateBudget(", "LengthText.SavedPreset(",
    ):
        assert text in page, f"LengthPage 未走 typed 文案：{text}"

    vm = _read(DOMAIN / "LengthPageViewModel.cs")
    assert "public LengthCall<" in vm and "CoreResponse" in vm and "LengthService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    for method in ("LoadSpec(", "Check(", "SetSpecBudget(", "SavePreset("):
        assert "public LengthCall<" in vm and method in vm, f"LengthPageViewModel 缺方法 {method}"
    for service_call in ("_service.BuildBudget(", "_service.Check(", "_service.SetSpecBudget(", "_service.SaveBudget("):
        assert service_call in vm, f"LengthPageViewModel 未调用同一 LengthService：{service_call}"


def test_length_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
    for name, text in texts.items():
        if name == "LengthPageViewModel.cs":
            # 只有 ViewModel 薄边界可以把 JsonObject/JsonNode 交给既有 LengthService JSON 契约。
            assert "JsonObject" in text and "JsonNode" in text
            continue
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"

    views = texts["LengthViews.cs"]
    for name in (
        "LengthBudgetView", "LengthBudgetSlotView", "LengthBudgetSectionView", "LengthBudgetTotalView",
        "LengthSummaryView", "LengthItemView", "LengthIssueView", "LengthCheckReportView",
        "LengthOperationView",
    ):
        assert name in views, f"LengthViews 缺 typed view {name}"

    parser = texts["LengthParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Budget(", "Report(", "Operation("):
        assert method in parser, f"LengthParser 缺 {method}"
    helper = texts["LengthJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "OrdinalIgnoreCase" in helper, "Truth 字符串 true 语义丢失"
    assert "ValueKind == JsonValueKind.True" in helper, "Truth 严格 JSON true 语义丢失"

    text = texts["LengthText.cs"] + "\n" + _zh_copy(texts["LengthText.cs"])
    for anchor in (
        "▲ OVER（超限）", "▼ UNDER（不足）", "？UNKNOWN（缺内容）", "✓ OK", "— N/A",
        "budget_id=", "budget_digest=",
        "units: chars=unicode_scalar_lf / words=whitespace_tokens / tokens=ascii_runs_cjk_v1",
        "槽位 ", "章节 ", "全篇 ", "无预算（n/a）：未声明任何长度约束；不是通过。",
        "state=", " · applicable=", " · ok=", " over=", " under=", " unknown=", " total=",
        " · check_digest=", " · budget_digest=",
        "｜", " · used=", " · min=", " max=", " · remaining=", " · over_by=", " under_by=",
        " · path=", " · 修复：", "）已用 ", " / 上限 ", " · 剩余 ", "（下限 ",
        " · 超 ", " · 还差 ", " · 缺内容 unknown（不等于 ok）",
        "无超限/不足/缺内容。", "无预算（n/a）：没有可超限/不足的约束。",
        " · kind=", " · id=", " · slot_id=", " · section_id=", " · unit=",
        "检查完成（只读）：有超限/不足（预检会阻断）——按每项修复调整内容或预算，不自动截断原文。",
        "检查完成（只读）：有预算槽位缺内容（unknown 不等于 ok，预检会阻断）。",
        "检查完成（只读）：无预算 n/a（不冒充通过，不误拦）。",
        "检查完成（只读）：全部长度预算满足。",
        "无预算（n/a）：未声明长度约束，不显示绿色通过，也不误拦预检。", "实时用量[",
        "阻断（blocking=true）：有 ", "n/a：未声明长度预算，不误拦预检（无预算不冒充通过）。",
        "通过：全部长度预算满足（ok=", " · 首项：[", "长度预检：state=",
        "长度预检完成（只读）：state=", "；与 nf order can-build --length 同一判定口径。",
        "模板预算已写（需确认通过）：slot=", " · changed_slots=", "。槽位正文与其他字段未改。",
        "预算已保存到数据根（需确认通过）：",
    ):
        assert anchor in text, f"LengthText 缺旧文案锚点 {anchor}"

    vm = texts["LengthPageViewModel.cs"] + "\n" + _zh_copy(texts["LengthPageViewModel.cs"])
    for anchor in (
        "spec 路径越界：必须是数据根内的相对路径（不允许 .. 或绝对路径）。",
        "spec 文件不存在：", "（把模板的 nf-md-spec/1 放到数据根内，或用 CLI nf length budget show --spec ... 查看）",
        "spec JSON 顶层必须是对象。", "该文件不是 nf-md-spec/1（schema=", "读取/解析 spec 失败：",
        "请填写要改预算的槽位 slot_id（如 SLT-01）。",
        "至少填 min 或 max 之一（或勾选清除）。", "min 必须是 >=0 的整数。", "max 必须是 >=1 的整数。",
        "先加载模板预算（只读），再编辑预算。", "先加载模板预算（只读），再保存预算。",
    ):
        assert anchor in vm, f"LengthPageViewModel 缺旧文案/校验锚点 {anchor}"


def test_length_page_keeps_handlers_and_old_copy_anchors() -> None:
    page_src = _read(PAGE)
    page = page_src + "\n" + _read(PAGE_BACK) + "\n" + _zh_copy(page_src)
    xaml = _read(XAML)
    text_src = _read(DOMAIN / "LengthText.cs")
    text = text_src + "\n" + _zh_copy(text_src)
    for handler in (
        "OnLoadSpec", "OnCheck", "OnItemSelected", "OnItemKeyDown",
        "OnJumpToSlot", "OnPreflight", "OnSaveBudget", "OnSavePreset",
    ):
        assert handler in xaml, f"LengthPage.xaml 缺事件 {handler}"
        assert handler in page, f"LengthPage 缺处理器 {handler}"
    # 槽位输入框是运行时在 RebuildSlotBoxes 里建的（TextChanged += OnSlotTextChanged），XAML 不直接引用。
    assert "OnSlotTextChanged" in page, "LengthPage 缺处理器 OnSlotTextChanged"
    assert "OnBack" in page and "OnBack" in xaml, "LengthPage 缺返回处理器/绑定"
    for control in (
        "BackButton", "RootText", "HintText", "LinksText", "StatusText", "ErrorText",
        "SpecPathBox", "LoadButton", "BudgetText", "SlotsPanel", "SummaryText", "UsageText",
        "OverText", "ItemsList", "DetailText", "JumpButton", "PreflightText", "PreflightButton",
        "CheckButton", "SlotIdBox", "UnitBox", "MinBox", "MaxBox", "ConfirmCheck", "ClearCheck",
        "SaveBudgetButton", "SavePresetButton", "ResultText",
    ):
        assert control in xaml, f"LengthPage.xaml 缺控件 {control}"
    for method in ("FillBudget", "FillReport", "RunCheck", "RebuildSlotBoxes", "JumpToSelected"):
        assert method in page, f"LengthPage 缺旧方法锚点 {method}"
    for anchor in (
        "VirtualKey.Enter", "VirtualKey.Space", "Focus(FocusState.Programmatic)",
        "AutomationProperties.SetName", "TextChanged +=", "LiveSetting", "AutomationProperties",
        "已加载模板预算（只读）：budget_digest=",
        "输入槽位内容即实时重算；无预算为 n/a，不冒充通过。",
        " 内容（输入即实时计算；不自动截断）",
        " 内容：输入时调用同一核心 length-check 实时显示已用 上限 剩余 超多少或还差多少",
        "该模板没有槽位级长度预算（可能只声明了章节/全篇预算或无预算 n/a）；无需输入槽位内容。",
        "先点「加载模板预算（只读）」，再检查用量。",
        "先在列表中选择一个检查项（或先检查出有问题的槽位），再跳到槽位。",
        "所选项不是槽位级预算（kind=", "已跳到槽位 ",
        "先加载模板预算并输入槽位内容，再做长度预检。",
        "先加载模板预算（只读），再编辑预算。",
        "保存模板预算是写入：请先勾选「我确认本次写入（需确认）」。缺省不写入、零副作用。",
        "模板预算已保存并重新加载：预算变更会让旧检查 stale；请重新检查/预检。",
        "先加载模板预算（只读），再保存预算。",
        "保存预算到数据根是写入：请先勾选「我确认本次写入（需确认）」。缺省不写入。",
        "规范化长度预算已落盘（length/budgets/<id>.json）；不修改任何槽位正文。",
        "长度服务未就绪。", "_svc.Length",
    ):
        assert anchor in page, f"LengthPage 缺旧文案/行为锚点 {anchor}"

    combined = page + "\n" + xaml + "\n" + text
    for anchor in (
        "ConfirmCheck", "AutomationProperties", "LiveSetting", "读屏",
        "不自动截断", "不修改正文", "重新检查", "无预算", "n/a", "不只颜色",
        "check_digest", "over_by", "under_by", "remaining", "slot_id", "path", "fix",
    ):
        assert anchor in combined, f"LengthPage 缺旧契约锚点 {anchor}"

    # v6_25 的静态锚点：旧测试直接查页面 + XAML。
    for anchor in (
        "StatusText", "ErrorText", "RootText", "HintText", "LinksText", "BudgetText",
        "SlotsPanel", "SummaryText", "UsageText", "OverText", "ItemsList", "DetailText",
        "PreflightText", "PreflightButton", "CheckButton", "SlotIdBox", "UnitBox", "MinBox",
        "MaxBox", "ConfirmCheck", "ClearCheck", "SaveBudgetButton", "SavePresetButton", "ResultText",
    ):
        assert anchor in combined, f"v6_25 静态锚点丢失 {anchor}"


def test_length_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "LengthViewTests.Run(Check)" in program
    tests = _read(TESTS / "LengthViewTests.cs")
    for needle in (
        "LengthParser.Budget", "LengthParser.Report", "LengthParser.Operation",
        "LengthText.Budget", "LengthText.Summary", "LengthText.ItemLine", "LengthText.Usage",
        "LengthText.Over", "LengthText.Detail", "LengthText.StatusAfterCheck",
        "LengthText.Preflight", "LengthText.PreflightStatus",
        "LengthText.SavedTemplateBudget", "LengthText.SavedPreset", "LengthText.Icon", "LengthText.Label",
        "LengthPageViewModel", "LengthPageViewModel.ApplyBounds",
        "LengthParser.Budget(Resp(BudgetJson))", "LengthParser.Report(Resp(ReportJson))",
    ):
        assert needle in tests, f"LengthViewTests 未覆盖 {needle}"
