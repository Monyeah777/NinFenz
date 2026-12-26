"""A-02：SlotTasksPage 接入 typed SlotTasksPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. SlotTasksPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示/操作路径全部经 Domain/SlotTasks 的 typed view model（slots/validate/create/show/
   list/submit/accept/verify/chain）。
3. XAML 控件名/事件/旧文案锚点保持不变，StateView 第二批改动没有被回退，core 测试接线存在。
4. Domain/SlotTasks 不依赖 UI，旧 JsonNode 节点类型不回流；旧 PageUi.S/Truth 语义保留。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "SlotTasks"
PAGE = SRC / "NFStudio.App" / "Pages" / "SlotTasksPage.xaml.cs"
PAGE_STATES = SRC / "NFStudio.App" / "Pages" / "SlotTasksPage.States.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "SlotTasksPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：页面/Domain 经 UxText/CoreUxText 引用的 zh-CN 资源值；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 SlotTasks 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def test_slottasks_domain_files_exist() -> None:
    for name in (
        "SlotTaskViews.cs",
        "SlotTaskText.cs",
        "SlotTaskJson.cs",
        "SlotTaskParser.cs",
        "SlotTasksPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 SlotTasks typed 领域文件 {name}"


def test_slottasks_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"SlotTasksPage.xaml.cs 仍含 {forbidden}"
    # 旧的本地 JSON 解析/文本助手不应回潮。
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page


def test_slottasks_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "SlotTasksPageViewModel",
        "SlotTaskView",
        "SlotResolutionView",
        "SlotSubmissionView",
        "SlotTaskText.",
        "_vm",
        "call.Value is not { } r",
        "call.Response",
    ):
        assert needle in page, f"SlotTasksPage 未接 typed view model：{needle}"

    for call in (
        "_vm.Slots(",
        "_vm.Validate(",
        "_vm.Create(",
        "_vm.Show(",
        "_vm.List(",
        "_vm.Submit(",
        "_vm.Accept(",
        "_vm.Verify(",
        "_vm.Chain(",
    ):
        assert call in page, f"SlotTasksPage 未走 typed view model 调用：{call}"

    for text in (
        "SlotTaskText.TaskCard(",
        "SlotTaskText.IssueLine(",
        "SlotTaskText.SlotsList(",
        "SlotTaskText.ValidateStatus(",
        "SlotTaskText.StoredStatus(",
        "SlotTaskText.CreateSavedDigest(",
        "SlotTaskText.CreateRejectedDigest(",
        "SlotTaskText.AcceptDigest(",
        "SlotTaskText.TaskList(",
        "SlotTaskText.VerifyDigest(",
        "SlotTaskText.ChainList(",
    ):
        assert text in page, f"SlotTasksPage 未走 typed 文案：{text}"

    vm = _read(DOMAIN / "SlotTasksPageViewModel.cs")
    assert "public SlotTaskCall<" in vm and "CoreResponse" in vm and "SlotTasksService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    for method in (
        "Slots(", "Validate(", "Create(", "Show(", "List(",
        "Submit(", "Accept(", "Verify(", "Chain(",
    ):
        assert "public SlotTaskCall<" in vm and method in vm, f"SlotTasksPageViewModel 缺方法 {method}"


def test_slottasks_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/SlotTasks 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"

    views = texts["SlotTaskViews.cs"]
    for name in (
        "SlotResolutionView", "SlotTaskSlotRefView", "SlotTaskRefView", "SlotTaskSchemaPropertyView",
        "SlotTaskOutputSchemaView", "SlotTaskConstraintView", "SlotTaskAcceptanceView", "SlotTaskView",
        "SlotTaskIssueView", "SlotTaskGraphView", "SlotTaskSlotsView", "SlotTaskReportView",
        "SlotTaskCreateView", "SlotSubmissionCheckView", "SlotSubmissionView", "SlotTaskAcceptView",
        "SlotTaskListRowView", "SlotTaskInvalidView", "SlotTaskListView", "SlotTaskVerifyView",
        "SlotChainSubmissionView", "SlotChainAcceptanceView", "SlotTaskChainView",
    ):
        assert name in views, f"SlotTaskViews 缺 typed view {name}"

    parser = texts["SlotTaskParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in (
        "Slots(", "Validate(", "Create(", "Show(", "List(",
        "Submit(", "Accept(", "Verify(", "Chain(",
    ):
        assert method in parser, f"SlotTaskParser 缺 {method}"
    helper = texts["SlotTaskJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "OrdinalIgnoreCase" in helper, "Truth 字符串 true 语义丢失"

    domain_raw = texts["SlotTaskText.cs"]
    text = domain_raw + "\n" + _zh_copy(domain_raw)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "任务卡 ", "slot: form=", "解析: mode=", "input_refs=", "    in:  ", "    ctx: ",
        "output_schema（closed 子集）: type=", "    prop ", "  constraint ", "  acceptance ",
        " · fix: ", " · rule=", "  projection graph ", "可声明槽位 ",
        "validate: valid=", " · validate_digest=", "stored: valid=",
        "已保存任务：task_id=", "入稿成功：acceptance_id=", "槽位任务清单 ",
        "ACCEPTED 已入稿", "NOT ACCEPTED 未入稿", "  [INVALID] ",
        "verify: kind=", "verify_digest=",
        "追溯链 task→slot→submission→acceptance: accepted=", "  slot: mode=",
        "  submission ", "acceptance: (无 —— 尚未 accepted/入稿)",
    ):
        assert anchor in text, f"SlotTaskText 缺旧文案锚点 {anchor}"


def test_slottasks_page_keeps_handlers_and_old_copy_anchors() -> None:
    page_raw = _read(PAGE) + "\n" + _read(PAGE_BACK)
    page = page_raw + "\n" + _zh_copy(page_raw)  # P1-4：旧中文锚点从 zh-CN resw 读回
    xaml = _read(XAML)
    domain_raw = _read(DOMAIN / "SlotTaskText.cs")
    text = domain_raw + "\n" + _zh_copy(domain_raw)
    for handler in (
        "OnBack", "OnPageKeyDown", "OnTaskIdKeyDown", "OnReasonKeyDown", "OnModelNameKeyDown",
        "OnSlots", "OnValidate", "OnCreate", "OnList", "OnSubmit", "OnAccept",
        "OnVerify", "OnChain",
    ):
        assert handler in xaml, f"SlotTasksPage.xaml 缺事件 {handler}"
        assert handler in page, f"SlotTasksPage 缺处理器 {handler}"
    # OnShow 由 TaskIdBox 的 Enter (OnTaskIdKeyDown) 触发，xaml 不直接引用。
    assert "OnShow" in page, "SlotTasksPage 缺处理器 OnShow"
    for handler in ("OnIssuesEmptyAction", "OnErrorAction"):
        assert handler in xaml, f"SlotTasksPage.xaml 缺 StateView ActionInvoked {handler}"
        assert handler in _read(PAGE_STATES), f"SlotTasksPage.States.cs 缺处理器 {handler}"
    for control in (
        "RootText", "BackButton", "TaskBox", "SlotsButton", "ValidateButton", "CreateButton",
        "ListButton", "VerifyButton", "ChainButton", "TaskIdBox", "ReasonBox", "ConfirmCheckBox",
        "OutputBox", "ModelProviderBox", "ModelNameBox", "ModelIdBox", "SubmitButton", "AcceptButton",
        "TaskCardText", "DigestText", "VerdictText", "IssuesList", "IssuesEmptyState",
        "ErrorText", "ErrorState", "ListText",
    ):
        assert control in xaml, f"SlotTasksPage.xaml 缺控件 {control}"

    # v6_45 的静态锚点：旧测试直接查页面源码。
    for anchor in (
        "VirtualKey.Escape", "VirtualKey.Enter", "AutomationProperties",
        "ShowIssues", "ShowTask", "ShowSubmission",
        "[NF-STASK-030]", "[NF-STASK-031]", "[NF-STASK-032]", "[NF-STASK-033]",
        "[ACCEPTED 已接受]", "[REJECTED 已拒绝]",
    ):
        assert anchor in page, f"SlotTasksPage 缺旧行为锚点 {anchor}"

    # UX P0-5 第二批 StateView 改动不得回退。
    for anchor in (
        "ResetStateViews", "ShowNoIssues", "HideNoIssues",
        "ShowSlotTasksFailure", "ShowSlotTasksServiceUnavailable", "ErrorState.Hide()",
    ):
        assert anchor in page, f"SlotTasksPage 缺 StateView 第二批接线 {anchor}"
    states = _read(PAGE_STATES)
    for anchor in (
        "PageStates.SlotTasksNoIssues", "PageStates.SlotTasksFailed",
        "PageStates.SlotTasksServiceUnavailable", "OnIssuesEmptyAction", "OnErrorAction",
    ):
        assert anchor in states, f"SlotTasksPage.States.cs 缺 StateView 第二批锚点 {anchor}"

    combined = page + "\n" + xaml + "\n" + text
    for anchor in (
        "ConfirmCheckBox", "AutomationProperties", "LiveSetting", "AccessKey", "读屏",
        "槽位清单（只读）：模板单元槽 path=units.<unit_id>；placement 槽必须逐字匹配真实 projection graph 的 (form, unit_id, path)",
        "任务卡：未生成（草稿校验不过：无槽位 / 字段非法 / output_schema 非封闭子集等）",
        "任务合同有效：槽位真实可解析、refs digest 相符、output_schema 在封闭子集内、constraints/acceptance 定义合法、task_digest 可复算",
        "任务合同无效：共 ",
        "任务已保存（同合同重复保存幂等 already=true；任务不可变：任何合同内容改动都是新摘要新任务）",
        "任务保存被拒绝（零写）：任务合同不合法，共 ",
        "已存任务复核通过（source=stored）：id/task_digest 可复算、槽位仍可解析、refs 未陈旧",
        "已存任务复核不过：", "入稿被拒绝（零写，不能入稿）：",
        "复核通过：task/submission/acceptance schema 与 id/digest 复算一致、重算 status 一致、入稿链有效",
        "复核不过：", "链完整：已被接受并入稿（重算 digest/status/验收通过）",
        "链完整：尚无有效入稿记录（未 accepted）", "链有问题：", " · 只读，不写 root",
        "[ACCEPTED 已入稿] 任务 → 槽位 → 提交 → 入稿记录 可追；submission_path=",
        " · 同 task+output+model 重放幂等 already=true",
        "全部 schema+constraints+acceptance 检查通过；只有 slot-task accept 写门（确认+原因）才能入稿",
        "不合 schema/constraints/acceptance：不能 accepted、不能入稿（按 issues 的 path/fix 修输出）",
        "task_digest=", "slot_digest=", "submission_digest=", "acceptance_digest=",
        "已保存任务：task_id=", "入稿成功：acceptance_id=",
        "可声明槽位 ", "槽位任务清单 ", "[INVALID] ",
    ):
        assert anchor in combined, f"SlotTasksPage 缺旧文案/行为锚点 {anchor}"


def test_slottasks_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "SlotTasksViewTests.Run(Check)" in program
    tests = _read(TESTS / "SlotTasksViewTests.cs")
    for needle in (
        "SlotTaskParser.Slots", "SlotTaskParser.Validate", "SlotTaskParser.Create",
        "SlotTaskParser.Show", "SlotTaskParser.List", "SlotTaskParser.Submit",
        "SlotTaskParser.Accept", "SlotTaskParser.Verify", "SlotTaskParser.Chain",
        "SlotTaskText.TaskCard", "SlotTaskText.IssueLine", "SlotTaskText.SlotsList",
        "SlotTaskText.ValidateStatus", "SlotTaskText.StoredStatus",
        "SlotTaskText.CreateSavedDigest", "SlotTaskText.CreateRejectedDigest",
        "SlotTaskText.AcceptDigest", "SlotTaskText.TaskList",
        "SlotTaskText.VerifyDigest", "SlotTaskText.ChainList",
    ):
        assert needle in tests, f"SlotTasksViewTests 未覆盖 {needle}"


def test_slottasks_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    domain = _read(DOMAIN / "SlotTaskText.cs")
    page_keys = set(UX_REF.findall(page))
    domain_keys = set(UX_REF.findall(domain))
    assert len(page_keys) >= 26, f"SlotTasksPage UxText key 数量异常: {len(page_keys)}"
    assert len(domain_keys) >= 11, f"Domain/SlotTasks CoreUxText key 数量异常: {len(domain_keys)}"
    for key in sorted(page_keys | domain_keys):
        assert key in zh and key in en, f"SlotTasks 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"SlotTasks 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_SlotTasks_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_SlotTasks_CreateConfirmRequiredError")' in page
    assert 'UxText.Format("UxCode_SlotTasks_AcceptSucceededVerdictFormat"' in page
    assert 'CoreUxText.Format("UxCode_SlotTasks_TaskCardHeaderFormat"' in domain
    assert 'CoreUxText.Format("UxCode_SlotTasks_AcceptDigestFormat"' in domain
    assert 'CoreUxText.Get("UxCode_SlotTasks_ChainNoAcceptance")' in domain
    for name, src in (("SlotTasksPage.xaml.cs", page), ("SlotTaskText.cs", domain)):
        left = [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
        assert not left, f"{name} 仍含 CJK 字符串字面量：{left[:5]}"
    assert "槽位清单（只读）" not in page and "任务卡 " not in domain
