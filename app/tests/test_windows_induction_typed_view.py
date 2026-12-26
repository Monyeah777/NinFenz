"""A-02：InductionPage 接入 typed InductionPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. InductionPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示/写入路径全部经 Domain/Induction 的 typed view model/parser/text/proposal。
3. XAML 控件名/事件/旧文案锚点保持不变，core 测试接线存在。
4. Domain/Induction 不依赖 UI；读面只用 JsonElement，JSON 节点类型只允许出现在 InductionProposal.cs
   这一个 Edit 请求边界文件里。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Induction"
PAGE = SRC / "NFStudio.App" / "Pages" / "InductionPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "InductionPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
SERVICE = SRC / "NFStudio.App.Core" / "InductionService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

DOMAIN_FILES = (
    "InductionViews.cs",
    "InductionJson.cs",
    "InductionParser.cs",
    "InductionProposal.cs",
    "InductionText.cs",
    "InductionPageViewModel.cs",
)

# 唯一允许出现 JSON 节点类型的文件：InductionService.Edit 仍要求 JsonObject 入参（请求边界）。
NODE_BOUNDARY_FILE = "InductionProposal.cs"


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：旧中文锚点改从 zh-CN resw 读回；resw 实际换行还原为旧 C# 字面量的 \\n 转义形式。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Induction 引用的 key: {missing}"
    return "\n".join(resw[key].replace("\n", "\\n") for key in keys)


def test_induction_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Induction typed 领域文件 {name}"


def test_induction_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"InductionPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "JsonDocument" not in page
    assert "using System.Text.Json" not in page
    assert '["' not in page


def test_induction_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "InductionPageViewModel", "InductionDraftView", "InductionCandidateView", "InductionProposal",
        "InductionProposalParse", "InductionApplyView", "InductionText.", "_vm", "call.Value", "call.Response",
        "report.InductionDigest", "c.Proposal", "p.Flag(", "p.Text(", "report.Issues",
        "p.ExamplesText", "p.CompactText", "result?.Draft", "r.Draft", "SetDraft(call.Value)",
    ):
        assert needle in page, f"InductionPage 未接 typed view model：{needle}"

    for call in ("vm.Start(", "vm.Accept(", "vm.Reject(", "vm.Edit(", "vm.Check(", "vm.Apply("):
        assert call in page, f"InductionPage 未走 typed view model 调用：{call}"

    for text in (
        "InductionText.StartStatus(", "InductionText.DigestLine(", "InductionText.CandidateLine(",
        "InductionText.CandidateDetail(", "InductionText.EvidenceLine(", "InductionText.DecideStatus(",
        "InductionText.EditStatus(", "InductionText.CheckStatus(", "InductionText.ShapePreview(",
        "InductionText.IssueLine(", "InductionText.ApplyStatus(", "InductionText.AppliedText(",
    ):
        assert text in page, f"InductionPage 未走 typed 文案：{text}"

    vm = _read(DOMAIN / "InductionPageViewModel.cs")
    assert "public InductionCall<" in vm and "CoreResponse" in vm and "InductionService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    for service_call in (
        "_service.Start(", "_service.Accept(", "_service.Reject(", "_service.Edit(", "_service.Check(",
        "_service.Apply(", "_service.Show(",
    ):
        assert service_call in vm, f"InductionPageViewModel 未调用同一 InductionService：{service_call}"
    assert "proposal.ToRequest()" in vm
    assert "Root => _service.Root" in vm
    assert "public InductionCall<InductionDraftView> Edit(" in vm
    assert "public InductionCall<InductionCheckView> Check(" in vm
    assert "public InductionCall<InductionApplyView> Apply(" in vm


def test_induction_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        if name != NODE_BOUNDARY_FILE:
            for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
                assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应使用旧的 JSON 节点类型：{forbidden}"
        else:
            assert "JsonObject" in text and "JsonArray" in text, "请求边界文件应只在这里造 Edit 的 JsonObject/JsonArray"
            assert "ToRequest()" in text and "JsonDocument.Parse" in text
            assert "JsonObject.Create" in text and "JsonArray.Create" in text
            assert "RootElement.Clone()" in text, "JsonDocument 释放前 Clone，避免 disposed JsonDocument"

    views = texts["InductionViews.cs"]
    for name in (
        "InductionDraftView", "InductionCandidateView", "InductionEvidenceView", "InductionIssueView",
        "InductionInstanceCheckView", "InductionShapeCheckView", "InductionCheckReportView",
        "InductionCheckView", "InductionRefView", "InductionApplyView",
    ):
        assert name in views, f"InductionViews 缺 typed view {name}"
    for anchor in ("HasOriginalProposal", "OriginalProposalIsObject", "OriginalProposalText",
                   "ProposalIsObject", "DiffIsNonEmptyArray", "DiffText", "InductionProposal Proposal"):
        assert anchor in views, f"InductionViews 缺语义字段 {anchor}"

    parser = texts["InductionParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Draft(", "ParseDraft(", "ParseCandidate(", "Check(", "ParseReport(", "ParseShapeCheck(", "Apply(", "Ref("):
        assert method in parser, f"InductionParser 缺 {method}"
    for anchor in ("ValueKind == JsonValueKind.Object", "ObjectItems", "IsNull", "GetArrayLength",
                   "DiffIsNonEmptyArray", "OriginalProposalIsObject", "HasOriginalProposal", "DiffText",
                   "InductionProposal.FromElement", "InductionProposal.Empty()"):
        assert anchor in parser, f"InductionParser 缺语义锚点 {anchor}"

    helper = texts["InductionJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "OrdinalIgnoreCase" in helper, "Truth 字符串 true 语义丢失"
    assert "ValueKind == JsonValueKind.True" in helper, "Truth 严格 JSON true 语义丢失"
    assert "EnumerateArray" in helper, "object items 枚举丢失"
    assert "ValueKind is JsonValueKind.Null or JsonValueKind.Undefined" in helper, "JSON null 按缺失处理丢失"

    proposal = texts["InductionProposal.cs"]
    proposal += "\n" + _zh_copy(texts["InductionProposal.cs"])  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in ("SetName(", "SetKind(", "SetRequired(", "SetLabel(", "SetLevel(", "TrySetExamples(",
                   "TryParse(", "CompactText", "ExamplesText", "Flag(", "InvalidJson", "NotObject",
                   "examples 必须是 JSON 字符串数组", "examples 不是合法 JSON："):
        assert anchor in proposal, f"InductionProposal 缺编辑/解析锚点 {anchor}"

    text = texts["InductionText.cs"]
    text += "\n" + _zh_copy(texts["InductionText.cs"])  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "已打开反推草案（state=", "）· 候选 ", " 条；请逐条接受/修改/丢弃后 check",
        "induction_id=", " · state=", " · induction_digest=",
        " · support=", " · coverage=", " · evidence=", " (edited)", "…",
        "选中 ", " 候选 ", " · status=", " · support=", " / coverage=", " · 候选不是事实，接受/修改才进最终做法",
        "证据（来源样例 + 块路径）：", " 引文：", " · diff=", " · 原提案=",
        'action == "accept" ? CoreUxText.Get("UxCode_Induction_AcceptVerb") : CoreUxText.Get("UxCode_Induction_RejectVerb")',
        "；改过候选后请重新 check（同形/摘要会重算）。",
        "已修改 ", " · diff=", "[]",
        "verdict=", " · ok=", " · state=", " · 空输入同形 same_shape=", " · same_text=", "（同形≠同文）",
        "空/占位输入生成骨架（不是最终成品）：", "样例实例回放同形：", " · fix: ",
        "已入库新做法：recipe=", " · template=", " · spec=", " · already_applied=",
        "新对象：", "\\n下一单：recipe start ", " --spec ", " · 做法卡：recipe card ",
    ):
        assert anchor in text, f"InductionText 缺旧文案锚点 {anchor}"


def test_induction_page_keeps_handlers_and_old_copy_anchors() -> None:
    page_src = _read(PAGE) + "\n" + (_read(PAGE_BACK) if PAGE_BACK.is_file() else "")
    page = page_src + "\n" + _zh_copy(_read(PAGE))  # P1-4：旧中文锚点改从 zh-CN resw 读回
    xaml = _read(XAML)
    for handler in ("OnStart", "OnCandidateSelected", "OnAccept", "OnReject", "OnEdit", "OnCheck", "OnApply"):
        assert handler in xaml, f"InductionPage.xaml 缺事件 {handler}"
        assert handler in page, f"InductionPage 缺处理器 {handler}"
    assert "OnBack" in page and "OnBack" in xaml, "InductionPage 缺返回处理器/绑定"
    assert 'Click="OnStart"' in xaml and 'Click="OnEdit"' in xaml and 'Click="OnApply"' in xaml
    for control in (
        "RootText", "SamplesBox", "TitleBox", "DraftStatusText", "ErrorState", "DigestText", "CandidatesList",
        "CandidateDetailText", "EvidenceText", "ProposalEditBox", "NameBox", "KindBox", "RequiredCheck",
        "ExamplesBox", "LabelBox", "LevelBox", "AcceptButton", "RejectButton", "EditButton", "DecideStatusText",
        "FromLibraryCheck", "CheckButton", "CheckStatusText", "ShapePreviewText", "IssuesList",
        "IssuesEmptyState", "ConfirmApplyCheck", "ApplyButton", "ApplyStatusText", "AppliedText",
    ):
        assert control in xaml, f"InductionPage.xaml 缺控件 {control}"
    for anchor in (
        "数据根：", "核心尚未就绪：", "开始前需要至少一份样例文件（每行一个 .md 或样例 JSON 文件路径）",
        "载入/起步失败：", "先点①载入样张生成候选，再选一条候选", "先载入样张生成候选", "先选一条候选",
        "proposal 不是合法 JSON：", "proposal 必须是 JSON object", "edit 失败：",
        "check 调用失败：", "check 未返回 report", "apply 被拒：", "请先勾选「我确认…」——未确认不会写入",
        "PageStates.InductionCoreNotReady", "PageStates.InductionStartFailed",
        "PageStates.InductionCheckFailed", "ShowNoIssues", "HideNoIssues", "Err(",
        "ShowNoIssues();", "HideNoIssues();", "IssueLine(",
    ):
        assert anchor in page, f"InductionPage 缺旧文案/行为锚点 {anchor}"
    assert "无问题）" not in page, "旧内联空态占位不应回到页面（仍在 PageStates.InductionNoIssues）"

    combined = (page + "\n" + xaml + "\n" + _read(DOMAIN / "InductionText.cs") + "\n" +
                _read(DOMAIN / "InductionProposal.cs") + "\n" + _read(DOMAIN / "InductionParser.cs") + "\n" +
                _zh_copy(_read(DOMAIN / "InductionText.cs"), _read(DOMAIN / "InductionProposal.cs")))
    for anchor in (
        "AutomationProperties", "样例反推向导：从样例反推做法", "候选不是事实", "同形≠同文",
        "induction_digest", "same_shape", "same_text", "skeleton_markdown", "instance_checks",
        "fix: ", "support=", "coverage=", "evidence=", "verdict=", "same_shape=", "same_text=",
        "SamplesBox", "证据（来源样例 + 块路径）", "原提案=", "引文：",
    ):
        assert anchor in combined, f"InductionPage 缺旧契约锚点 {anchor}"
    assert xaml.count("AutomationProperties.Name=") >= 20, "XAML 可访问性名被删"

    # 其余 V6-12 行为分支仍保留在页面/文案/请求边界里。
    for anchor in ("FromLibraryCheck.IsChecked == true", "ConfirmApplyCheck.IsChecked != true",
                   "_lastDigest.Length > 0 ? _lastDigest : null", "confirm: true",
                   "int.TryParse((LevelBox.Text ?? \"\").Trim(), out var lv)",
                   'KindBox.SelectedItem as string ?? p.Text("kind")',
                   "c.Kind", '"slot"', '"structure"', '"Header"',
                   "RequiredCheck.IsChecked == true", "KindBox.SelectedIndex = 0"):
        assert anchor in page, f"InductionPage 缺旧行为分支 {anchor}"


def test_induction_service_contract_unchanged() -> None:
    svc = _read(SERVICE)
    for needle in (
        "public CoreResponse Start(IEnumerable<string> samplePaths, string? title = null)",
        "public CoreResponse Show(string inductionId)",
        "public CoreResponse Accept(string inductionId, string cid)",
        "public CoreResponse Reject(string inductionId, string cid)",
        "public CoreResponse Edit(string inductionId, string cid, JsonObject proposal)",
        "public CoreResponse Check(string inductionId, bool fromLibrary = false)",
        "public CoreResponse Apply(string inductionId, string? expectDigest = null, bool confirm = true)",
        "public string Root => _home;",
        "op_induction_start", "op_induction_decide", "op_induction_check", "op_induction_apply",
    ):
        assert needle in svc, f"InductionService 契约不应被本任务改动：{needle}"


def test_induction_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "InductionViewTests.Run(Check)" in program
    tests = _read(TESTS / "InductionViewTests.cs")
    for needle in (
        "InductionParser.Draft(Resp(DraftJson))", "InductionParser.Check(Resp(CheckJson))",
        "InductionParser.Apply(Resp(ApplyJson))", "InductionProposal.TryParse(", "TrySetExamples(",
        "InductionText.CandidateLine(", "InductionText.EvidenceLine(", "InductionText.CandidateDetail(",
        "InductionText.CheckStatus(", "InductionText.ShapePreview(", "InductionText.IssueLine(",
        "InductionText.ApplyStatus(", "InductionText.AppliedText(", "InductionText.DecideStatus(",
        "InductionText.EditStatus(", "InductionText.DigestLine(", "InductionText.StartStatus(",
        "InductionJson.Truth(", "InductionJson.IsNull(", "InductionPageViewModel",
        "non-object draft result -> null", "Flag(\"required\")", "in-place edits keep key order",
        "candidate line truncates at 70", "examples 不是合法 JSON：", "examples 必须是 JSON 字符串数组",
        "shape preview copy", "apply status copy", "applied text copy",
    ):
        assert needle in tests, f"InductionViewTests 未覆盖 {needle}"


def test_induction_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    text = _read(DOMAIN / "InductionText.cs")
    proposal = _read(DOMAIN / "InductionProposal.cs")
    keys = set(UX_REF.findall(page)) | set(UX_REF.findall(text)) | set(UX_REF.findall(proposal))
    assert len(keys) >= 32, f"Induction UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"Induction 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Induction 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Induction_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_Induction_LoadSamplesFirst")' in page
    assert 'UxText.Format("UxCode_Induction_DecideFailedFormat"' in page
    assert 'UxText.Get("UxCode_Induction_ConfirmApplyRequired")' in page
    assert 'CoreUxText.Format("UxCode_Induction_StartStatusFormat"' in text
    assert 'CoreUxText.Format("UxCode_Induction_CandidateDetailFormat"' in text
    assert 'CoreUxText.Get("UxCode_Induction_EvidenceHeader")' in text
    assert 'CoreUxText.Get("UxCode_Induction_ExamplesMustBeStringArray")' in proposal
    assert 'CoreUxText.Format("UxCode_Induction_ExamplesInvalidJsonFormat"' in proposal
    for src in (page, text, proposal):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    for p in sorted(DOMAIN.glob("*.cs")):
        src = _read(p)
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"
    assert "在 inductions/；apply 只写新 recipe/spec/template/graph" not in page
    assert "已打开反推草案（state=" not in text and "examples 必须是 JSON 字符串数组" not in proposal
