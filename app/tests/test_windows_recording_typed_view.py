"""A-02：RecordingPage 接入 typed Recording domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁七件事：
1. RecordingPage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/GetValue</System.Text.Json/旧 S/Raw/Truth）。
2. 读/展示路径全部经 Domain/Recording 的 RecordingViewParser + typed view + RecordingPageViewModel。
3. typed domain 自身只用 JsonElement/JsonSerializer 解析；节点类型名只在 VM 的请求构造别名行出现。
4. 页面保留 XAML 控件名/事件与 V6-13 旧文案锚点（文案格式化在 Domain/Recording/RecordingText）。
5. RecordingService 的既有调用（start/step/stop/cancel/decide/recompile/check/replay/save）原样覆盖，confirm=true 不丢。
6. XAML 未变：录制状态/停止/取消/审阅/回放/保存控件与事件集合保持。
7. Core 测试接线存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Recording"
PAGE = SRC / "NFStudio.App" / "Pages" / "RecordingPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "RecordingPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
CORE_UX_REF = re.compile(r'CoreUxText\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")


def _read(path: Path) -> str:
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*texts: str) -> str:
    """P1-4：经 UxText/CoreUxText 引用的 zh-CN 文案；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys: list[str] = []
    for text in texts:
        keys += UX_REF.findall(text) + CORE_UX_REF.findall(text)
    missing = [k for k in keys if k not in resw]
    assert not missing, f"zh-CN resw 缺少 Recording 引用的 key: {missing}"
    return "\n".join(resw[k] for k in keys)


def test_recording_domain_files_exist() -> None:
    for name in (
        "RecordingViews.cs",
        "RecordingText.cs",
        "RecordingViewParser.cs",
        "RecordingPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Recording typed 领域文件 {name}"


def test_recording_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement",
                      "JsonDocument", "GetValue<"):
        assert forbidden not in page, f"RecordingPage.xaml.cs 仍含 {forbidden}"
    for old_edge in ("Truth(", "ParseOrString(", ".ToJsonString(", ".DeepClone(", "private static string Raw",
                     "private static string S("):
        assert old_edge not in page, f"RecordingPage.xaml.cs 仍含旧本地解析边 {old_edge}"


def test_recording_domain_is_ui_free_and_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Recording 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        if name == "RecordingPageViewModel.cs":
            for line in text.splitlines():
                if re.search(r"\b(JsonObject|JsonNode|JsonArray|JsonValue)\b", line):
                    assert line.lstrip().startswith("using "), f"{name} 节点类型名只允许出现在别名 using 行：{line.strip()}"
            continue
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应出现节点类型 {forbidden}"

    views = texts["RecordingViews.cs"]
    for name in (
        "RecordingStepView", "RecordingFailureView", "RecordingReplayStepView", "RecordingReplayView",
        "RecordingRedactionView", "RecordingDraftView", "RecordingCheckIssueView",
        "RecordingCheckDependencyView", "RecordingCheckView", "RecordingReplayResultView",
        "RecordingSaveResultView",
    ):
        assert name in views, f"RecordingViews 缺 typed view {name}"

    text = texts["RecordingText.cs"]
    for name in (
        "Root(", "NodeText(", "Raw(", "Property(", "Object(", "Read(", "RawValue(", "Truth(", "ObjectItems(",
        "ArrayCount(", "StepLine(", "Banner(", "StepStatus(", "StepDetail(", "ReplayStatus(", "ReplayStepLine(",
        "ReplayFailure(", "CheckStatus(", "CheckIssues(", "RedactionsSuffix(", "SaveStatus(",
    ):
        assert name in text, f"RecordingText 缺 {name}"
    for needle in ("JsonValueKind.String", "JsonSerializer.SerializeToElement", "JsonValueKind.True"):
        assert needle in text, f"RecordingText 缺 {needle}"

    parser = texts["RecordingViewParser.cs"]
    for signature in (
        "RecordingDraftView? Draft(CoreResponse response)",
        "RecordingReplayResultView Replay(CoreResponse response)",
        "RecordingCheckView Check(CoreResponse response)",
        "RecordingSaveResultView Save(CoreResponse response)",
        "RecordingText.Root(response)",
        "RecordingText.ObjectItems",
        "RecordingText.RawValue",
        "RecordingText.Truth",
    ):
        assert signature in parser, f"RecordingViewParser 缺 {signature}"

    vm = texts["RecordingPageViewModel.cs"]
    for name in (
        "RecordingCall<T>", "RecordingPageViewModel", "RecordingService",
        "_service.Active()",
        "_service.Start(title, orderId, null, slots, null)",
        "_service.Step(recordingId, action, StepInput(action, slot, param, value, format), label)",
        "_service.Stop(recordingId)", "_service.Cancel(recordingId)",
        "_service.Decide(recordingId, seq, \"edit\", label.Length > 0 ? label : null, EditValue(value, paramSet), null)",
        "_service.Decide(recordingId, seq, action)",
        "_service.Recompile(recordingId)", "_service.Check(recordingId)",
        "_service.Replay(recordingId, confirm)", "_service.Save(recordingId, confirm)",
        "internal static JObject StepInput(", "internal static JNode? EditValue(",
        "\"slot.set\" || action == \"slot.edit\"", "action == \"param.set\"", "action == \"export\"",
    ):
        assert name in vm, f"RecordingPageViewModel 缺 {name}"
    assert "confirm" in vm and "RecordingService" in vm


def test_recording_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    assert "using NFStudio.App.Core.Domain.Recording;" in page
    for needle in (
        "RecordingPageViewModel", "RecordingDraftView", "RecordingStepView", "RecordingCheckView",
        "RecordingSaveResultView", "RecordingReplayResultView",
        "RecordingText.Banner(", "RecordingText.StepLine(", "RecordingText.StepStatus(",
        "RecordingText.StepDetail(", "RecordingText.ReplayStatus(", "RecordingText.ReplayStepLine(",
        "RecordingText.ReplayFailure(", "RecordingText.CheckStatus(", "RecordingText.CheckIssues(",
        "RecordingText.RedactionsSuffix(", "RecordingText.SaveStatus(",
        "_svc.Recordings", "new RecordingPageViewModel(svc)", "call.Response.Ok", "call.Value", "SetDraft(",
    ):
        assert needle in page, f"RecordingPage 未接 typed 域：{needle}"


def test_recording_page_keeps_xaml_handlers_controls() -> None:
    xaml = _read(XAML)
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|KeyDown|TextChanged)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnPageKeyDown", "OnBack", "OnStart", "OnStop", "OnCancel", "OnActionChanged",
        "OnStep", "OnStepSelected", "OnEdit", "OnRemove", "OnRestore", "OnCheck",
        "OnRecompile", "OnReplay", "OnSave",
    }), f"RecordingPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        assert handler in page, f"RecordingPage 缺 XAML 事件处理器 {handler}"
    names = [
        "BackButton", "RootText", "RecordingBannerText", "TitleBox", "OrderIdBox", "SlotsBox",
        "StartButton", "StopButton", "CancelButton", "StartStatusText", "ActionBox", "SlotBox",
        "ParamBox", "ValueBox", "LabelBox", "FormatBox", "StepButton", "StepStatusText", "StepsList",
        "StepDetailText", "ReviewLabelBox", "ReviewValueBox", "EditButton", "RemoveButton",
        "RestoreButton", "ReviewStatusText", "CheckButton", "RecompileButton", "ReplayButton",
        "CheckStatusText", "ReplayStatusText", "ReplayList", "IssuesText", "ConfirmSaveCheck",
        "SaveButton", "SaveStatusText",
    ]
    for control in names:
        assert f'x:Name="{control}"' in xaml, f"RecordingPage XAML 缺控件 {control}"
    for control in names:
        if control == "BackButton":
            continue
        assert control in _read(PAGE), f"RecordingPage 代码未使用控件 {control}"


def test_recording_page_keeps_v6_copy_and_anchors() -> None:
    page = _read(PAGE)
    domain = "\n".join(_read(p) for p in DOMAIN.glob("*.cs"))
    copy = _zh_copy(page, domain)
    text = page + "\n" + domain + "\n" + copy
    for token in (
        "V6-13", "RecordingPage", "recording_digest", "recording_id=", "replay_ok", "rejected", "compiled",
        "replay_failed", "stopped", "recording",
    ):
        assert token in text, f"RecordingPage 缺 V6 契约锚点 {token}"
    for anchor in (
        "● 录制中 · ", " 步", "○ ", " 步（已冻结/已停止）", " · exposure=", " 🔒", " · 结果: ",
        "录制中 · 已有 ", " 步；可继续记录语义动作，停止后审阅。",
        "回放通过（replay_ok）：可确认保存为新做法。",
        "审阅/重验后请 Replay；最终 digest 一致才可保存。",
        "回放 ok=", " · fresh_root=", " · final_digest=", " · expected=", " · replay_digest=",
        " · expected_after=", " · actual_after=", "match",
        "回放失败 seq=", " · code=", " · expected=", " · actual=", "\\nmessage: ", "\\nfix: ",
        " · original/diff=", " · 敏感值只记 [redacted] + value_digest（原文不显示、不写入录制）",
        " · before=", " → after=", " · target=", " · status=", " · exposure=",
        "敏感脱敏登记（原文不入录制/错误/recipe）: ", "seq=",
        "verdict=", " · ok=", " · state=", " · chain_ok=", " · dependencies_ok=", " · digest_ok=",
        " · base_ok=", " · recording_digest=", " · fix: ",
        "依赖: 第 ", " 步需要 ", "（缺失来源 seq=", "）", "完整性校验通过",
        "已保存新做法：recipe=", " v", " · digest=", " · already_saved=", " · spec=", " · graph=",
        "（新 id/version；derived_from.kind=recipe-recording；旧 order/recipe 未改）",
        "数据根：", "(未就绪)", " · 草案在 recordings/；save 只写新 recipe/spec/graph（新 id），不改旧对象",
        "核心尚未就绪：", "开始录制失败：", "已开始录制 ", "（显式 start）。敏感字段只记 [redacted]；原文不写入录制。",
        "先开始录制", "stop 失败：",
        "已停止（stopped）：步骤冻结；可审阅 edit/remove/restore 后 check → recompile → Replay → Save。",
        "cancel 失败：", "已取消（rejected）：已录步骤保留审计、不参与回放/保存。",
        "先开始录制（start）", "step 失败：", "（值原文不会回显）",
        "已记录一步。敏感字段只记录脱敏占位，不保存原文。", "先开始录制并停止", "先在步骤列表选一步",
        "edit 失败：", "已修改第 ", " 步（edited，original/diff 保留）；旧回放作废，需重新 check/recompile/Replay。",
        " 失败：", "已 ", " 第 ", " 步；removed 保留记录但不参与回放，必须重新校验/回放。",
        "check 调用失败：", "recompile 失败：", "已按当前 kept 步骤重算期望（state=compiled）：下一步 Replay。",
        "replay 调用失败：", "replay 未返回 report",
        "先勾选确认再回放：回放会从干净基准写回 recording 草稿（recordings/<id>.json）；未确认不写盘。",
        "回放通过（每一步 match 且最终 digest 一致）：可确认保存为新做法。",
        "先勾选「我确认保存为新的做法」再保存（未确认不写任何文件）", "保存失败：",
    ):
        assert anchor in text, f"RecordingPage 缺旧文案 {anchor}"


def test_recording_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "RecordingViewTests.Run(Check)" in program
    tests = _read(TESTS / "RecordingViewTests.cs")
    for needle in (
        "RecordingViewParser.Draft(", "RecordingViewParser.Replay(", "RecordingViewParser.Check(",
        "RecordingViewParser.Save(", "RecordingText.Read(", "RecordingText.RawValue(",
        "RecordingText.Truth(", "RecordingText.StepLine(", "RecordingText.Banner(",
        "RecordingText.StepDetail(", "RecordingText.ReplayStatus(", "RecordingText.CheckIssues(",
        "RecordingText.RedactionsSuffix(", "RecordingText.SaveStatus(",
        "RecordingPageViewModel.StepInput(", "RecordingPageViewModel.EditValue(", "CoreResponse.Parse(",
    ):
        assert needle in tests, f"RecordingViewTests 未覆盖 {needle}"


def test_recording_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    keys = set(UX_REF.findall(page))
    assert len(keys) >= 29, f"RecordingPage UxText key 数量异常: {len(keys)}"
    core_refs: set[str] = set()
    for p in DOMAIN.glob("*.cs"):
        core_refs.update(CORE_UX_REF.findall(_read(p)))
    assert len(core_refs) >= 14, f"Domain/Recording CoreUxText key 数量异常: {len(core_refs)}"
    for key in sorted(keys | core_refs):
        assert key in zh and key in en, f"Recording 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Recording 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Recording_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_Recording_StartRecordingFirst")' in page
    text = _read(DOMAIN / "RecordingText.cs")
    assert 'CoreUxText.Format("UxCode_Recording_StepLineFormat"' in text
    assert 'CoreUxText.Get("UxCode_Recording_CheckPassed")' in text
    assert "● 录制中 · " not in text and "敏感脱敏登记" not in text
