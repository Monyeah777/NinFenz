"""A-02：AiActionsPage 接入 typed AiActions domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. AiActionsPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/System.Text.Json/GetValue<）。
2. 读/展示路径全部经 Domain/AiActions 的 AiActionsViewParser + typed view + AiActionsPageViewModel。
3. 页面仍直接调 AiActionsService 的 12 个 op（_svc.AiActions.*），保住 V6-47 的 Studio 静态契约与 undo/journal 通知。
4. XAML 控件名/事件/旧文案锚点保持不变（undo/redo/session-undo/reject 写门不能回退）。
5. Core 测试接线存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "AiActions"
PAGE = SRC / "NFStudio.App" / "Pages" / "AiActionsPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "AiActionsPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 历史兼容层会给旧测试注入 _svc.→AppServices. 等；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


_RES_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')


def _zh_copy(page_text: str) -> str:
    """AiActionsPage 引用的 zh-CN 资源文案（旧中文锚点改从 resw 读；不放松断言）。"""
    tree = ET.parse(SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}
    keys = sorted(set(_RES_REF.findall(page_text)))
    missing = [k for k in keys if k not in zh]
    assert not missing, f"AiActionsPage 引用的 resw key 在 zh-CN 缺失：{missing}"
    assert keys, "AiActionsPage 未接入 UxText/resw"
    return "\n".join(zh[k] for k in keys)


def test_aiactions_domain_files_exist() -> None:
    for name in (
        "AiActionsViews.cs",
        "AiActionsText.cs",
        "AiActionsViewParser.cs",
        "AiActionsPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 AiActions typed 领域文件 {name}"


def test_aiactions_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"AiActionsPage.xaml.cs 仍含 {forbidden}"
    assert ".ToJsonString(" not in page
    assert "Truth(" not in page


def test_aiactions_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    assert "using NFStudio.App.Core.Domain.AiActions;" in page
    for needle in (
        "AiActionsPageViewModel", "_vm.ApplyAction(", "_vm.Reset(", "_vm.ShouldFillSession(", "_vm.ShouldFillActionId(",
        "_vm.SessionFillText", "_vm.ActionIdFillText", "AiActionView", "AiActionDiff", "AiActionIssue",
        "AiActionsViewParser.Kinds(", "AiActionsViewParser.Action(", "AiActionsViewParser.Sessions(",
        "AiActionsViewParser.Journal(", "AiActionsViewParser.Replay(", "AiActionsViewParser.Verify(",
        "AiActionsViewParser.SessionUndo(", ".Preview?.Diff", ".Result is { } res", "r.ReadOnly", "r.Issues",
    ):
        assert needle in page, f"AiActionsPage 未接 typed 域：{needle}"
    assert "using System.Text.Json" not in page

    parser = _read(DOMAIN / "AiActionsViewParser.cs")
    for name in (
        "Kinds(", "Action(", "Sessions(", "Journal(", "Replay(", "Verify(", "SessionUndo(",
        "ParseKinds(", "ParseAction(", "ParseSessions(", "ParseJournal(", "ParseReplay(", "ParseVerify(",
        "ParseSessionUndo(", "ParsePreview(", "ParseDiff(", "ParseHunk(", "ParseResult(", "ParseIssues(",
        "ParseSessionSummary(", "ParseReplayStep(", "ParseReplayState(",
    ):
        assert name in parser, f"AiActionsViewParser 缺 {name}"
    assert "JsonSerializer" not in parser
    assert "JsonDocument.Parse(" in parser and "JsonElement" in parser

    views = _read(DOMAIN / "AiActionsViews.cs")
    for name in (
        "AiActionIssue", "AiActionTarget", "AiActionActor", "AiActionDiffStats", "AiActionDiffLine",
        "AiActionDiffHunk", "AiActionDiff", "AiActionAffected", "AiActionEvent", "AiActionQueryHit",
        "AiActionResult", "AiActionPreview", "AiActionView", "AiActionKind", "AiActionKindsView",
        "AiActionSessionInvalid", "AiActionSessionSummary", "AiActionSessionsView", "AiActionJournalEntry",
        "AiActionJournalView", "AiActionReplayStep", "AiActionReplayState", "AiActionReplayView",
        "AiActionVerifyView", "AiActionRestoredState", "AiActionSessionUndoView",
    ):
        assert name in views, f"AiActionsViews 缺 typed view {name}"
    assert "System.Text.Json" not in views

    vm = _read(DOMAIN / "AiActionsPageViewModel.cs")
    for name in ("CurrentAction", "ApplyAction(", "Reset(", "ShouldFillSession(", "ShouldFillActionId(",
                 "SessionFillText", "ActionIdFillText"):
        assert name in vm, f"AiActionsPageViewModel 缺 {name}"
    assert "System.Text.Json" not in vm

    text = _read(DOMAIN / "AiActionsText.cs")
    assert "NodeText(" in text and "JsonValueKind.String" in text and "JsonSerializer.Serialize" in text
    assert "Truth(" in text and "RawOr(" in text and "ArrayCount(" in text


def test_aiactions_domain_has_no_json_node_or_xaml_dependencies() -> None:
    for path in DOMAIN.glob("*.cs"):
        text = _read(path)
        assert "Microsoft.UI.Xaml" not in text, f"{path.name} 不应依赖 XAML"
        for forbidden in (r"\bJsonObject\b", r"\bJsonNode\b", r"\bJsonArray\b", r"\bJsonValue\b", r"GetValue<"):
            assert not re.search(forbidden, text), f"{path.name} 不应含 {forbidden}"
        assert "System.Text.Json.Nodes" not in text


def test_page_keeps_v6_47_service_and_undo_state_anchors() -> None:
    page = _read(PAGE)
    copy = _zh_copy(page)
    for call in (
        "_svc.AiActions.Kinds()",
        "_svc.AiActions.Preview(Kind(), TargetBox.Text, ArgsBox.Text, ActorBox.Text, ModelBox.Text, ProviderBox.Text, SessionBox.Text, GoalBox.Text)",
        "_svc.AiActions.Show(ActionIdBox.Text, SessionBox.Text, IntOrNull(SeqBox.Text))",
        "_svc.AiActions.Sessions()",
        "_svc.AiActions.Journal(SessionBox.Text)",
        "_svc.AiActions.Replay(SessionBox.Text, IntOrNull(SeqBox.Text))",
        "_svc.AiActions.Verify(SessionBox.Text)",
        "_svc.AiActions.Apply(ActionIdBox.Text, true)",
        "_svc.AiActions.Undo(ActionIdBox.Text, SessionBox.Text, true)",
        "_svc.AiActions.Redo(ActionIdBox.Text, SessionBox.Text, true)",
        "_svc.AiActions.Reject(ActionIdBox.Text, ReasonBox.Text)",
        "_svc.AiActions.SessionUndo(SessionBox.Text, toSeq, true)",
    ):
        assert call in page, f"AiActionsPage 缺既有 AiActionsService 调用锚点 {call}"
    assert "_svc = e.Parameter as ServiceGraph ?? _svc;" in page
    for token in (
        "VirtualKey.Escape", "VirtualKey.Enter", "OnPageKeyDown", "OnActionIdKeyDown", "OnKinds", "OnPreview",
        "OnShow", "OnJournal", "OnSessions", "OnReplay", "OnVerify", "OnApply", "OnUndo", "OnRedo", "OnReject",
        "OnSessionUndo", "ShowIssues", "RenderAction", "RenderDiff", "Err(res)",
    ):
        assert token in page, f"AiActionsPage 缺 V6-47 方法/文案锚点 {token}"
    # 写门：apply/undo/redo/session-undo 仍需勾选确认；reject 仍需非空原因。
    assert page.count("ConfirmCheckBox.IsChecked != true") == 4
    assert "if (string.IsNullOrWhiteSpace(ReasonBox.Text))" in page
    for handler in ("OnApply", "OnUndo", "OnRedo", "OnSessionUndo"):
        body = page.split(f"private void {handler}(object sender, RoutedEventArgs e)", 1)[1]
        assert "ShellActivity.NotifyActionJournalChanged();" in body.split("private void ", 1)[0], handler
    assert page.count("ShellActivity.NotifyActionJournalChanged();") >= 4
    # undo/action-journal 既有行为锚点：apply→target+journal；undo/redo 恢复 before/after；session-undo append-only。
    for anchor in (
        "before_digest", "after_digest", "result_digest", "redo_count", "already", "rejection_reason",
        "undone_action_ids", "restored_states",
    ):
        assert anchor in page or anchor in _read(DOMAIN / "AiActionsViewParser.cs"), anchor
    for anchor in (
        "已应用：target 已写，journal 已追加 apply 事件；result_digest=",
        "已撤销：target 恢复 preview.before_digest，journal 追加 undo 事件；status=",
        "已重做：target 回到 preview.after_digest，journal 追加 redo 事件；redo_count=",
        "整会话已撤销到 seq=",
        "：journal 保留全部旧事件（append-only），每个 target 恢复到该 seq 的状态 digest",
    ):
        assert anchor in page or anchor in copy, f"AiActionsPage 缺 undo/action-journal 文案锚点 {anchor}"


def test_page_keeps_xaml_handlers_controls_and_old_copy() -> None:
    xaml = _read(XAML)
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    copy = _zh_copy(_read(PAGE))
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted(
        {"OnPageKeyDown", "OnBack", "OnActionIdKeyDown", "OnKinds", "OnPreview", "OnShow", "OnSessions",
         "OnJournal", "OnReplay", "OnVerify", "OnApply", "OnUndo", "OnRedo", "OnReject", "OnSessionUndo"}
    ), f"AiActionsPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        assert handler in page, f"AiActionsPage 缺 XAML 事件处理器 {handler}"
    names = re.findall(r'x:Name="([^"]+)"', xaml)
    assert names == [
        "BackButton", "RootText", "KindBox", "KindsButton", "TargetBox", "ArgsBox", "ActorBox", "ModelBox",
        "ProviderBox", "SessionBox", "GoalBox", "PreviewButton", "PreviewText", "ActionText", "ActionIdBox",
        "SeqBox", "ShowButton", "SessionsButton", "JournalButton", "ReplayButton", "ToSeqBox", "VerifyButton",
        "JournalText", "ReplayText", "ReasonBox", "ConfirmCheckBox", "ApplyButton", "UndoButton", "RedoButton",
        "RejectButton", "SessionUndoButton", "VerdictText", "IssuesList", "IssuesEmptyState", "ErrorText", "ErrorState",
    ], f"AiActionsPage.xaml 控件集合变了：{names}"
    for control in names:
        assert f'x:Name="{control}"' in xaml, f"AiActionsPage 控件缺失：{control}"
    for anchor in (
        "数据根：", " · kinds/show/journal/sessions/replay/verify 只读不写；preview 只写 journal preview 事件（不改 target；query/validate 只读零写）；apply/undo/redo/session-undo 写 journal+target（需勾选确认）；reject 只写 journal 不改目标",
        "（无 issue）", "  diff: algorithm=", " · exact=", " · changed=", "  stats: +", "  @@ -", "  diff: algorithm=",
        "  affected: ", "  event seq=", "query: ", " · total=", " · count=", " · truncated=", "validate: valid=",
        " · summary=", "已注册 AI 动作 kind ", " 个 · kinds_digest=", "（只读；白名单之外一律 NF-ACT-002 拒）",
        " · required=", " · optional=",
        "没有 append-text / 直接写文本 op：写文本只能走 slot-edit / block-rewrite / suggestion-insert 的 preview→apply。",
        "白名单已加载（5 个注册 kind）", "preview 被拒绝（零写 target）",
        "只读 kind：不写 journal、不建目录、不写 target（root 零变化）",
        "preview 已写入 journal 的 preview 事件（target 尚未改动）；核对 before/after/diff 后勾选确认再点「应用 preview」",
        "动作投影 status=", "（journal 是唯一真源；被改 journal 会拒绝）", "动作会话 ", " 个 · invalid ",
        " · sessions_digest=", "  [INVALID] ", " · fix: ",
        "会话列表（只读）：坏/被改/缺 journal 的会话进 INVALID，不静默跳过",
        "journal session_id=", " · entries=", " · head_digest=", " · journal_digest=", "  #", " entry_digest=",
        "journal 只追加：entry_digest/head_digest/journal_digest 已复算通过；被改→NF-ACT-040；seq/prev 断链→NF-ACT-041",
        "replay session=", " · to_seq=", " · replay_digest=", "  state ", " matches_live=", " matches_journal=",
        "replay 与执行一致：重建 digest == journal 记录 == live 文件摘要", "replay 不一致：",
        " 条 issue（目标漂移 NF-ACT-020 或 journal 被改 NF-ACT-040）",
        "verify ok=", " · checked_sessions=", " · checked_entries=", " · verify_digest=",
        "核验通过：journal 摘要链 / 快照自洽 / live target 摘要一致",
        " 条 issue（NF-ACT-040 被改 / NF-ACT-041 断链 / NF-ACT-020 漂移）",
        "[NF-ACT-030] apply 被拒绝：缺少显式确认（请勾选确认框）；修复：核对 preview 的 before/after/diff 后勾选确认；零写",
        "apply 被拒绝（target 未改动）",
        "已应用：target 已写，journal 已追加 apply 事件；result_digest=",
        "[NF-ACT-030] undo 被拒绝：缺少显式确认（请勾选确认框）；零写", "undo 被拒绝（target 未改动）",
        "已撤销：target 恢复 preview.before_digest，journal 追加 undo 事件；status=",
        "[NF-ACT-030] redo 被拒绝：缺少显式确认（请勾选确认框）；零写", "redo 被拒绝（target 未改动）",
        "已重做：target 回到 preview.after_digest，journal 追加 redo 事件；redo_count=",
        "[NF-ACT-031] reject 被拒绝：原因不能为空；修复：填写非空原因；零写",
        "preview 已拒绝（不改 target，只追加 reject 事件）；status=", " · reason=",
        "[NF-ACT-030] session-undo 被拒绝：缺少显式确认（请勾选确认框）；零写", "session-undo 被拒绝（零写）",
        "session-undo: session=", "  undone_action_ids=", "  restored ", " digest=",
        "整会话已撤销到 seq=", "：journal 保留全部旧事件（append-only），每个 target 恢复到该 seq 的状态 digest",
        "动作 ", " · kind=", " · journaled=", " · read_only=", " · result_digest=", "  redo_count=",
        " · already=", " · summary=",
    ):
        assert anchor in page or anchor in copy, f"AiActionsPage 缺旧文案 {anchor}"
    for token in (
        "类型化", "白名单", "append-text", "preview", "before_digest", "after_digest", "affected", "diff",
        "journal", "replay", "verify", "undo", "redo", "session-undo", "NF-ACT-002", "NF-ACT-030", "NF-ACT-020",
        "NF-ACT-040", "NF-ACT-041", "NF-ACT-031",
    ):
        assert token in xaml or token in page or token in copy, f"V6-47 关键字丢失：{token}"


def test_aiactions_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "AiActionsViewTests.Run(Check)" in program
    tests = _read(TESTS / "AiActionsViewTests.cs")
    for needle in (
        "AiActionsViewParser.Kinds(", "AiActionsViewParser.Action(", "AiActionsViewParser.Sessions(",
        "AiActionsViewParser.Journal(", "AiActionsViewParser.Replay(", "AiActionsViewParser.Verify(",
        "AiActionsViewParser.SessionUndo(", "new AiActionsPageViewModel()", "ShouldFillSession(",
        "ShouldFillActionId(", "AiActionsText.NodeText(", "AiActionsText.Truth(", "AiActionsText.RawOr(",
        "CoreResponse.Parse(",
    ):
        assert needle in tests, f"AiActionsViewTests 未覆盖 {needle}"
