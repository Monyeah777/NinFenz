"""A-02：CandidatesPage 接入 typed Candidates domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. CandidatesPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/System.Text.Json/GetValue<）。
2. 读/展示路径全部经 Domain/Candidates 的 CandidatesViewParser + typed view + CandidatesPageViewModel；
   typed domain 自身只用 JsonElement/JsonDocument，不再出现 JsonObject/JsonNode 等节点类型。
3. 页面保留 XAML 控件名/事件/旧文案与 V6-46 页面契约锚点。
4. CandidatesService 的 9 个 op 调用仍由 VM 原样转发（不改核心信封/请求）。
5. Core 测试接线存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Candidates"
PAGE = SRC / "NFStudio.App" / "Pages" / "CandidatesPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "CandidatesPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 历史兼容层会给旧测试注入 _svc.→AppServices. 等；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


_RES_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _zh_copy(page_text: str) -> str:
    """CandidatesPage 引用的 zh-CN 资源文案（旧中文锚点改从 resw 读；不放松断言）。"""
    tree = ET.parse(SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}
    keys = sorted(set(_RES_REF.findall(page_text)))
    missing = [k for k in keys if k not in zh]
    assert not missing, f"CandidatesPage 引用的 resw key 在 zh-CN 缺失：{missing}"
    assert keys, "CandidatesPage 未接入 UxText/resw"
    return "\n".join(zh[k] for k in keys)


def test_candidates_domain_files_exist() -> None:
    for name in (
        "CandidatesViews.cs",
        "CandidatesText.cs",
        "CandidatesViewParser.cs",
        "CandidatesPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Candidates typed 领域文件 {name}"


def test_candidates_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"CandidatesPage.xaml.cs 仍含 {forbidden}"
    assert ".ToJsonString(" not in page
    assert "Truth(" not in page
    for path in DOMAIN.glob("*.cs"):
        text = _read(path)
        assert "Microsoft.UI.Xaml" not in text, f"{path.name} 不应依赖 XAML"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
            assert not re.search(r"\\b" + forbidden.replace("<", "") + r"\\b", text), f"{path.name} 仍含节点类型 {forbidden}"


def test_candidates_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    assert "using NFStudio.App.Core.Domain.Candidates;" in page
    for needle in (
        "CandidatesPageViewModel",
        "_vm = _svc.Candidates is null ? null : new CandidatesPageViewModel(_svc.Candidates);",
        "_vm.Submit(", "_vm.List()", "_vm.Show(", "_vm.Diff(", "_vm.Verify(",
        "_vm.Accept(", "_vm.Reject(", "_vm.Revise(", "_vm.Discard(",
        "CandidateItem", "CandidateBatch", "CandidateDiff", "CandidateIssue",
        "ShowIssues(", "ShowItem(", "ShowProvenance(", "RenderDiff(",
    ):
        assert needle in page, f"CandidatesPage 未接 typed 域：{needle}"

    parser = _read(DOMAIN / "CandidatesViewParser.cs")
    for name in (
        "Submit(", "List(", "Show(", "Diff(", "Verify(", "Accept(", "Reject(",
        "Revise(", "Discard(", "Parse(", "ParseBatch(", "ParseItem(", "ParseDiff(",
        "ParseIssues(", "ParseHistory(", "ParseOrigin(", "ParseTarget(", "ParseHistoryEntry(",
        "JsonDocument.Parse(",
    ):
        assert name in parser, f"CandidatesViewParser 缺 {name}"

    views = _read(DOMAIN / "CandidatesViews.cs")
    for name in (
        "CandidateIssue", "CandidateValidation", "CandidateDecision", "CandidateHistoryEntry",
        "CandidateDiffLine", "CandidateDiffHunk", "CandidateDiffStats", "CandidateDiff",
        "CandidateAcceptance", "CandidateTarget", "CandidateOrigin", "CandidateItem", "CandidateBatch",
        "CandidateSubmitView", "CandidateListItem", "CandidateInvalid", "CandidateListView",
        "CandidateShowView", "CandidateDiffView", "CandidateVerifyItem", "CandidateVerifyBatch",
        "CandidateVerifyView", "CandidateAcceptView", "CandidateRejectView", "CandidateReviseView",
        "CandidateDiscardView",
    ):
        assert name in views, f"CandidatesViews 缺 typed view {name}"

    vm = _read(DOMAIN / "CandidatesPageViewModel.cs")
    for name in (
        "CandidatesCall<T>", "Submit(", "List()", "Show(", "Diff(", "Verify(", "Accept(",
        "Reject(", "Revise(", "Discard(", "CandidatesViewParser.Submit(",
        "CandidatesViewParser.List(", "CandidatesViewParser.Show(", "CandidatesViewParser.Diff(",
        "CandidatesViewParser.Verify(", "CandidatesViewParser.Accept(", "CandidatesViewParser.Reject(",
        "CandidatesViewParser.Revise(", "CandidatesViewParser.Discard(",
    ):
        assert name in vm, f"CandidatesPageViewModel 缺 {name}"
    assert "System.Text.Json" not in vm and "JsonObject" not in vm

    text = _read(DOMAIN / "CandidatesText.cs")
    for name in ("NodeText(", "Read(", "Truth(", "RawOrFallback(", "JsonValueKind.String", "JsonSerializer.Serialize"):
        assert name in text, f"CandidatesText 缺 {name}"


def test_page_keeps_v6_46_candidates_page_anchors() -> None:
    page = _read(PAGE)
    assert "_svc = e.Parameter as ServiceGraph ?? _svc;" in page
    assert "_svc.Candidates?.Root" in page
    copy = _zh_copy(page)
    for token in (
        "OnPageKeyDown", "VirtualKey.Escape", "VirtualKey.Enter", "ShowIssues", "ShowItem",
        "ShowProvenance", "RenderDiff", "[NF-CAND-030]", "[NF-CAND-031]", "[ACCEPTED 已接受]",
        "[REJECTED 已拒绝]", "OnList", "OnSubmit", "OnShow", "OnDiff", "OnVerify", "OnAccept",
        "OnReject", "OnRevise", "OnDiscard", "NF-CAND-020", "候选区服务未就绪：",
    ):
        assert token in page or token in copy, f"CandidatesPage 缺旧契约/文案锚点 {token}"


def test_candidates_page_keeps_xaml_handlers_controls_and_old_copy() -> None:
    xaml = _read(XAML)
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    copy = _zh_copy(_read(PAGE))
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted(
        {"OnPageKeyDown", "OnBack", "OnSubmit", "OnList", "OnShow", "OnDiff", "OnVerify",
         "OnCandidateIdKeyDown", "OnReasonKeyDown", "OnAccept", "OnReject", "OnRevise", "OnDiscard"}
    ), f"CandidatesPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        assert handler in page, f"CandidatesPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "RootText", "TargetBox", "OutputsBox", "ActorBox", "ModelProviderBox",
        "ModelNameBox", "ContextDigestBox", "TaskIdBox", "SubmitButton", "CandidateIdBox",
        "ListButton", "ShowButton", "DiffButton", "VerifyButton", "ListText", "CandidateCardText",
        "ProvenanceText", "DiffText", "HistoryText", "DigestText", "ReasonBox", "ConfirmCheckBox",
        "AcceptButton", "RejectButton", "DiscardButton", "ReviseOutputBox", "ReviseButton",
        "VerdictText", "IssuesList", "ErrorText",
    ):
        assert f'x:Name="{control}"' in xaml, f"CandidatesPage XAML 缺控件 {control}"
    for control in (
        "RootText", "TargetBox", "OutputsBox", "ActorBox", "ModelProviderBox", "ModelNameBox",
        "ContextDigestBox", "TaskIdBox", "CandidateIdBox", "ListText", "CandidateCardText",
        "ProvenanceText", "DiffText", "HistoryText", "DigestText", "ReasonBox", "ConfirmCheckBox",
        "ReviseOutputBox", "VerdictText", "IssuesList", "ErrorText",
    ):
        assert control in page, f"CandidatesPage 代码未使用控件 {control}"
    for anchor in (
        "数据根：", " · list/show/diff/verify 只读不写；submit 只写 candidates/batches（target 原字节不变）；accept 写 candidates/acceptances 并把 output.text 应用到 target；reject/revise/discard 只改候选区",
        "（无 issue）", " · rule=", " · fix: ", "候选卡 ", "  target 基线=", "  acceptance_id=",
        "  校验: valid=", "    issue ", "  最近决定: ", " · baseline_digest=", " · baseline_bytes=",
        " · 快照候选区保存", "origin: actor=", " · provider=", " · model=", " · context_digest=",
        " · session=", " · input_refs=", "  diff: algorithm=", " · before_digest=", "  stats: +",
        "  @@ -", "submit: batch_id=", " · candidate_ids=", " · receipt_digest=",
        "候选已写入候选区（只写 candidates/batches/", "候选 ", " · list_digest=", " · root=",
        "  [INVALID] ", "候选清单（只读）：坏/被改/文件名非法的批次进 INVALID，不静默跳过",
        "历史 revision ", " 个（再改保留旧版本）", "acceptance_id=", " · acceptance_valid=",
        " · applied_digest=", "show: valid=", " · batch_digest=", " · show_digest=",
        " · 尚未接受（无接受记录）", "候选视图复核通过", "候选视图复核不过：见 issues", "批次 ",
        " · status=", "批次视图（只读）", " 对目标 ", " 的对照：status=",
        "  --- before（target baseline 快照）", "  --- after（候选 output.text）", "(无有效 text)",
        "diff_digest=", "候选已过期（target 已变，不再等于 baseline）：accept 会被 NF-CAND-020 拒绝；请在新 baseline 上重新提交",
        "候选与当前 target 的基線一致：可对照后显式接受/拒绝/再改/整批丢弃", "核验 ok=", " · checked=",
        " · verify_digest=", "  batch ", " digest_match=", " target==baseline:", " target==applied:",
        " acceptance_ok=", "核验通过：批次/候选摘要、接受记录绑定、diff 重算一致", "核验不过：",
        " 条 issue（被改/损坏/接受记录不符 → 不可信）",
        "[NF-CAND-030] 接受被拒绝：缺少显式确认（请勾选确认框）；修复：先对照 diff，再勾选确认并填非空原因；零写",
        "[NF-CAND-031] 接受被拒绝：原因不能为空；修复：填写非空原因后再接受；零写",
        "accept: acceptance_id=", " · acceptance_path=", " · already=", " · changed=",
        "[ACCEPTED 已接受] 候选 ", " 已写接受记录并把 output.text 应用到目标 ",
        "；同候选重放幂等 already=true",
        "[REJECTED 已拒绝] 候选输出校验未通过：标 rejected、不能入稿、target 未改动（零写目标）",
        "accept rejected: status=", " · applied=", "[NF-CAND-031] 拒绝被拒绝：原因不能为空；零写",
        "reject: candidate_id=",
        "[REJECTED 已拒绝] 候选被拒绝：不进源、不改 target；已 rejected 重放幂等 already=true",
        "[NF-CAND-031] 再改被拒绝：原因不能为空；零写", "revise: candidate_id=", " · revision=",
        " · history_count=", "已标记 needs_revision：须再给新输出 revise 回 pending 后才能接受",
        "已再改：旧版本归档 history，revision+1，status=pending（可重新对照/接受；target 仍未改动）",
        "[NF-CAND-031] 整批丢弃被拒绝：原因不能为空；零写", "discard: batch_id=", " · discarded=",
        " · kept=", " · accepted_kept=",
        "整批丢弃完成：一次把该批所有 pending/needs_revision 置 discarded；accepted 保留；rejected 保留；target 未被改写",
    ):
        assert anchor in page or anchor in copy, f"CandidatesPage 缺旧文案 {anchor}"


def test_candidates_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "CandidatesViewTests.Run(Check)" in program
    tests = _read(TESTS / "CandidatesViewTests.cs")
    for needle in (
        "CandidatesViewParser.Submit(", "CandidatesViewParser.List(", "CandidatesViewParser.Show(",
        "CandidatesViewParser.Diff(", "CandidatesViewParser.Verify(", "CandidatesViewParser.Accept(",
        "CandidatesViewParser.Reject(", "CandidatesViewParser.Revise(", "CandidatesViewParser.Discard(",
        "CandidateText.Read(", "CandidateText.Truth(", "CandidateText.RawValue(", "CoreResponse.Parse(",
    ):
        assert needle in tests, f"CandidatesViewTests 未覆盖 {needle}"
