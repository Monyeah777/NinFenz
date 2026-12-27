"""A-02：ProjectionPage 接入 typed Domain/Projection 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. ProjectionPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue< / JsonElement / JsonDocument / JsonSerializer）。
2. 读/展示/写回路径全部经 Domain/Projection 的 typed view / parser / text / view model / tweak 请求边界；
   页面仍保留原 ProjectionService 调用（含 ServiceGraph.Projections 的 List/Show/Impact/Tweak/Reset/Reproject）。
3. XAML 控件名/事件/旧文案/v6_30 静态锚点不变。
4. Domain/Projection 不依赖 UI；JSON 节点类型只允许出现在 tweak 请求边界文件（ProjectionRequestJson.cs）。
5. Core 测试已接线并覆盖 parser / text / tweak 请求 / ViewModel。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Projection"
PAGE = SRC / "NFStudio.App" / "Pages" / "ProjectionPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ProjectionPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
SERVICE = SRC / "NFStudio.App.Core" / "ProjectionService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

DOMAIN_FILES = (
    "ProjectionViews.cs",
    "ProjectionJson.cs",
    "ProjectionViewParser.cs",
    "ProjectionText.cs",
    "ProjectionPageViewModel.cs",
    "ProjectionTweakDraft.cs",
    "ProjectionRequestJson.cs",
)
JSON_NODE_FILES = tuple(n for n in DOMAIN_FILES if n != "ProjectionRequestJson.cs")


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
    assert not missing, f"zh-CN resw 缺少 Projection 引用的 key: {missing}"
    return "\n".join(resw[key].replace("\n", "\\n") for key in keys)


def test_projection_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Projection typed 领域文件 {name}"


def test_projection_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "JsonSerializer"):
        assert forbidden not in page, f"ProjectionPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page
    assert "_svc.Ensure()" not in page


def test_projection_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Projection;",
        "ProjectionPageViewModel",
        "ProjectionViewParser.",
        "ProjectionPageText.",
        "ProjectionTweakDraft",
        "ProjectionRequestJson.Tweak(",
        "_vm.AcceptDetail(",
        "_vm.SelectedPlacement",
        "_vm.CurrentDigest",
        "_vm.GraphId",
        "_vm.PlacementIds",
        "_vm.PlacementIndex(",
        "private ProjectionTweakDraft BuildTweak()",
    ):
        assert needle in page, f"ProjectionPage 未接 typed view model：{needle}"

    for call in (
        "ProjectionViewParser.Listing(",
        "ProjectionViewParser.Detail(",
        "ProjectionViewParser.Impact(",
        "ProjectionViewParser.Write(",
        "ProjectionPageText.ListLine(",
        "ProjectionPageText.ListStatus(",
        "ProjectionPageText.SourceLine(",
        "ProjectionPageText.PlacementLine(",
        "ProjectionPageText.DetailSummary(",
        "ProjectionPageText.IssueLines(",
        "ProjectionPageText.LoadedStatus(",
        "ProjectionPageText.ImpactLine(",
        "ProjectionPageText.ImpactStatus(",
        "ProjectionPageText.PlacementDetail(",
        "ProjectionPageText.WriteStatus(",
    ):
        assert call in page, f"ProjectionPage 未走 typed 解析/文案：{call}"

    # 同一 ProjectionService 的读/写调用仍在页面（v6_30 经 ProjectionService 走同一核心 op）。
    for service_call in (
        "_svc.Projections.List()",
        "_svc.Projections.Show(id)",
        "_svc.Projections.Impact(id)",
        "_svc.Projections.Show(_vm.GraphId)",
        "_svc.Projections.Require().Tweak(_vm.GraphId, _vm.SelectedPlacement, ProjectionRequestJson.Tweak(t), true, _vm.CurrentDigest)",
        "_svc.Projections.Require().Reset(_vm.GraphId, _vm.SelectedPlacement, true, _vm.CurrentDigest)",
        "_svc.Projections.Reproject(_vm.GraphId, true, _vm.CurrentDigest, expectImpactDigest: _vm.ImpactDigest)",
    ):
        assert service_call in page, f"ProjectionPage 未保留同一 ProjectionService 调用：{service_call}"

    vm = _read(DOMAIN / "ProjectionPageViewModel.cs")
    assert "public sealed class ProjectionPageViewModel" in vm
    for member in ("GraphId", "CurrentDigest", "SelectedPlacement", "PlacementIds",
                   "AcceptDetail(", "SelectPlacement(", "PlacementIndex(", "PlacementIdAt("):
        assert member in vm, f"ProjectionPageViewModel 缺 {member}"
    assert "ProjectionService" not in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_projection_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"

    for name in JSON_NODE_FILES:
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", texts[name]), \
                f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"

    payload = texts["ProjectionRequestJson.cs"]
    assert "System.Text.Json.Nodes" in payload
    assert "public static JsonObject Tweak(ProjectionTweakDraft draft)" in payload
    assert 't["prefix"] = draft.Prefix' in payload
    assert 't["suffix"] = draft.Suffix' in payload
    assert 't["label"] = draft.Label' in payload
    assert 't["emphasis"] = draft.Emphasis' in payload
    assert "JsonNode" not in re.sub(r"\bJsonObject\b", "", re.sub(r"\bJsonNodeOptions\b", "", payload))

    views = texts["ProjectionViews.cs"]
    for name in (
        "ProjectionListView", "ProjectionListItemView", "ProjectionSourceView", "ProjectionPlacementView",
        "ProjectionIssueView", "ProjectionDetailView", "ProjectionImpactSummaryView",
        "ProjectionImpactAffectedView", "ProjectionChangedSourceView", "ProjectionImpactView",
        "ProjectionWriteView",
    ):
        assert name in views, f"ProjectionViews 缺 typed view {name}"
    assert "HasTweak" in views and "TweakText" in views and "Historical" in views and "IsIncomplete" in views
    assert "ChangedCount" in views

    parser = texts["ProjectionViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Listing(CoreResponse", "Detail(CoreResponse", "Impact(CoreResponse", "Write(CoreResponse"):
        assert method in parser, f"ProjectionViewParser 缺 {method}"
    assert "class ProjectionViewParser" in parser
    assert "ObjectItems(r, \"sources\")" in parser and "ObjectItems(r, \"placements\")" in parser
    assert "ObjectItems(r, \"projections\")" in parser and "ObjectItems(r, \"affected\")" in parser
    assert "AnyItems(r, \"changed_sources\")" in parser and "AnyItems(root, \"issues\")" in parser
    assert "ArrayCount(r, \"changed\")" in parser
    assert "class ProjectionPageText" in texts["ProjectionText.cs"]
    assert "class ProjectionTweakDraft" in texts["ProjectionTweakDraft.cs"]
    assert "IsEmpty" in texts["ProjectionTweakDraft.cs"] and "FromInputs(" in texts["ProjectionTweakDraft.cs"]

    helper = texts["ProjectionJson.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper
    assert "ValueKind == JsonValueKind.True" in helper and "ValueKind == JsonValueKind.False" in helper, \
        "旧 GetValue<bool>() 严格布尔语义丢失"
    assert "GetArrayLength()" in helper, "旧 changed 数组原始长度语义丢失"


def test_projection_text_copy_anchors() -> None:
    text_src = _read(DOMAIN / "ProjectionText.cs")
    text = text_src + "\n" + _zh_copy(text_src)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "Short", "…", " · ", "state=", "affected=", "fresh=", "placements=", "digest=",
        "投影图数：", "（只读列表；选择后点「加载投影」或回车）",
        "recorded=", "current=", " · state=", " · link=",
        "[AFFECTED]", "[fresh]", '"[" + p.State + "]"',
        " · form=", " · unit=", " · path=", " · src=", " · tweaked=", " · render=",
        " · historical snapshot", "projection_digest=",
        " → 修复：", "已加载投影 ", " placements；受影响行有 [AFFECTED] 文字标记）",
        " → new=", " · old_render=", " → new_render=",
        " · source=", " · old=", " · source_version=", " · source_digest=",
        " · tweaked_affected=", " · changed_sources=[", " · impact_digest=",
        " · INCOMPLETE（有坏 source，见 issues）",
        " · rendered: ", " · render_digest=", " · source_id=", " · tweak=", " · tweak_digest=",
        " · untouched=", " · already（幂等，未写盘）",
    ):
        assert anchor in text, f"ProjectionText 缺旧文案锚点 {anchor!r}"

    page_src = _read(PAGE)
    page = page_src + "\n" + _zh_copy(page_src)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "投影服务未就绪：", "请稍后重试", "读取 projection 列表失败",
        "请选择或输入 projection graph id", "加载投影失败", "请先加载投影",
        "写操作需先勾选「确认写入」（零副作用）", "请先在 placements 列表选一个 placement",
        "tweak 至少填 prefix/suffix/label/emphasis 之一",
        "重投影需要先勾选「确认写入」（零副作用）",
        "写操作失败（未写入/按核心错误零写入）",
        "已本地微调 ", "（来源链保留）", "已还原 ", " 到 canonical source（来源链不变）",
        "已重投影 affected placements（fresh 字节不变；旧 projection 快照保留）",
        "跳转到 placement ", "数据根：", "(未就绪)",
        " · 来源本体：<root>/point-units、<root>/computed-numbers（只读引用不复制）；投影：<root>/projections、<root>/projection-history",
    ):
        assert anchor in page, f"ProjectionPage 缺旧文案/行为锚点 {anchor}"

    combined = page + "\n" + _read(XAML) + "\n" + text + "\n" + _read(SERVICE)
    for anchor in (
        "AutomationProperties.Name", "AccessKey", "LiveSetting", "projection-show", "projection-impact",
        "projection-reproject", "projection-tweak", "projection-reset", "affected", "INCOMPLETE",
        "未实跑", "不只颜色", "读屏",
    ):
        assert anchor in combined, f"ProjectionPage 缺旧契约锚点 {anchor}"


def test_projection_page_keeps_handlers_controls_and_v6_30_anchors() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    back = _read(PAGE_BACK)
    for handler in ("OnRefresh", "OnProjectionSelected", "OnProjectionKeyDown", "OnLoad", "OnImpact",
                    "OnImpactSelected", "OnImpactKeyDown", "OnPlacementSelected", "OnPlacementKeyDown",
                    "OnReproject", "OnTweak", "OnReset"):
        assert handler in xaml, f"ProjectionPage.xaml 缺事件 {handler}"
        assert handler in page, f"ProjectionPage 缺处理器 {handler}"
    assert "OnBack" in xaml and "OnBack" in back, "ProjectionPage 返回处理器/绑定丢失"
    for control in (
        "BackButton", "RootText", "IdBox", "RefreshButton", "LoadButton", "ImpactButton", "ProjectionList",
        "ProjectionDigestText", "SourceList", "PlacementList", "PlacementDetailText", "ReprojectButton",
        "ConfirmBox", "PrefixBox", "SuffixBox", "LabelBox", "EmphasisBox", "TweakButton", "ResetButton",
        "ImpactList", "StatusText", "ErrorText",
    ):
        assert control in xaml, f"ProjectionPage.xaml 缺控件 {control}"
    for method in ("RefreshList", "OnRefresh", "IdFromSelection", "OnProjectionSelected", "OnProjectionKeyDown",
                   "OnLoad", "OnImpact", "LoadProjection", "LoadImpact", "OnImpactSelected",
                   "JumpToSelectedImpact", "OnImpactKeyDown", "OnPlacementSelected", "ShowSelectedPlacement",
                   "OnPlacementKeyDown", "BuildTweak", "EnsureWritable", "OnTweak", "OnReset", "OnReproject",
                   "HandleWrite"):
        assert method in page, f"ProjectionPage 缺旧方法锚点 {method}"
    for anchor in ("VirtualKey.Enter", "projection-show", "projection-impact"):
        assert anchor in page, f"ProjectionPage 缺 v6_30 静态锚点 {anchor}"
    assert "affected" in page.lower(), "v6_30 静态断面要求页面源码含 affected"
    svc = _read(SERVICE)
    for anchor in ("CoreOps.op_projection_impact", "CoreOps.op_projection_reproject",
                   "CoreOps.op_projection_tweak", "CoreOps.op_projection_reset"):
        assert anchor in svc, f"ProjectionService 缺 v6_30 锚点 {anchor}"
    assert "AutomationProperties.Name" in xaml and "AccessKey" in xaml and "reproject" in xaml.lower()


def test_projection_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ProjectionViewTests.Run(Check)" in program
    tests = _read(TESTS / "ProjectionViewTests.cs")
    for needle in (
        "ProjectionViewParser.Listing", "ProjectionViewParser.Detail", "ProjectionViewParser.Impact",
        "ProjectionViewParser.Write", "ProjectionPageText.ListLine", "ProjectionPageText.ListStatus",
        "ProjectionPageText.SourceLine", "ProjectionPageText.PlacementLine", "ProjectionPageText.DetailSummary",
        "ProjectionPageText.IssueLines", "ProjectionPageText.LoadedStatus", "ProjectionPageText.ImpactLine",
        "ProjectionPageText.ImpactStatus", "ProjectionPageText.PlacementDetail", "ProjectionPageText.WriteStatus",
        "ProjectionPageText.Short", "ProjectionPageText.ChangedSources", "ProjectionTweakDraft",
        "ProjectionRequestJson.Tweak", "ProjectionPageViewModel", "AcceptDetail", "SelectPlacement",
        "PlacementIndex", "PlacementIdAt", "ToJsonString", "JsonNode.DeepEquals",
        "[AFFECTED]", "[fresh]", "historical snapshot", "INCOMPLETE（有坏 source，见 issues）",
        "already（幂等，未写盘）", " → 修复：", "NF-PRJ-001", "proj-digest-0123…",
        "string true", "tweaked", "changed_sources",
    ):
        assert needle in tests, f"ProjectionViewTests 未覆盖 {needle}"


def test_projection_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    text = _read(DOMAIN / "ProjectionText.cs")
    keys = set(UX_REF.findall(page)) | set(UX_REF.findall(text))
    assert len(keys) >= 24, f"Projection UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"Projection 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Projection 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
        assert sorted(re.findall(r"\{\d+\}", zh[key])) == sorted(re.findall(r"\{\d+\}", en[key])), f"占位符不一致: {key}"
    assert 'UxText.Get("UxCode_Projection_EmphasisNone")' in page
    assert 'UxText.Format("UxCode_Projection_RootTextFormat"' in page
    assert 'UxText.Format("UxCode_Projection_ServiceNotReadyFormat"' in page
    assert 'UxText.Format("UxCode_Projection_TweakedFormat"' in page
    assert 'UxText.Get("UxCode_Projection_ReprojectConfirmRequired")' in page
    assert 'UxText.Get("UxCode_Projection_LoadFirst")' in page
    assert 'CoreUxText.Format("UxCode_Projection_ListStatusFormat"' in text
    assert 'CoreUxText.Format("UxCode_Projection_IssueLineFormat"' in text
    assert 'CoreUxText.Format("UxCode_Projection_ImpactStatusFormat"' in text
    assert 'CoreUxText.Get("UxCode_Projection_ImpactIncompleteSuffix")' in text
    assert 'CoreUxText.Get("UxCode_Projection_AlreadyNote")' in text
    for src in (page, text):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    for p in sorted(DOMAIN.glob("*.cs")):
        src = _read(p)
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))], f"{p.name} 出现 CJK 字面量"
    assert "投影服务未就绪：" not in page and "投影图数：" not in text
    assert " · already（幂等，未写盘）" not in text and "已加载投影 " not in text
