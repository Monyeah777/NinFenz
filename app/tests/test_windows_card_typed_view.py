"""A-02：CardPage 接入 typed Card domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁六件事：
1. CardPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode / JsonArray /
   JsonValue / GetValue< / ToJsonString / JsonElement）。
2. 读/展示/操作路径全部经 Domain/Card 的 CardViewParser + typed view + CardPageText + CardPageViewModel。
3. typed domain 只用 JsonElement/JsonSerializer；唯一 JSON 节点构造在 CardRequestJson（CardService.Tweak
   既有参数面仍要求 JsonObject）。
4. 页面保留 XAML 控件名/事件/旧文案与 V6-31 页面契约锚点。
5. CardService 调用仍由 VM 原样转发（参数、confirm、expectDeckDigest 不丢）。
6. Core 测试接线存在。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Card"
PAGE = SRC / "NFStudio.App" / "Pages" / "CardPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "CardPage.xaml"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


def _read(path: Path) -> str:
    # conftest 历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：旧中文锚点改从 zh-CN resw 读回。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Card 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def test_card_domain_files_exist() -> None:
    for name in (
        "CardViews.cs",
        "CardJson.cs",
        "CardViewParser.cs",
        "CardPageText.cs",
        "CardPageViewModel.cs",
        "CardTweakDraft.cs",
        "CardRequestJson.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Card typed 领域文件 {name}"


def test_card_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"CardPage.xaml.cs 仍含 {forbidden}"
    assert ".ToJsonString(" not in page
    assert "JsonDocument" not in page and "JsonElement" not in page
    assert "Newtonsoft" not in page
    assert "PageUi.S(" not in page and "PageUi.Truth(" not in page

    for path in DOMAIN.glob("*.cs"):
        text = _read(path)
        assert "Microsoft.UI.Xaml" not in text, f"{path.name} 不应依赖 XAML"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{path.name} 不应回接旧页面 JSON 助手"
        if path.name == "CardRequestJson.cs":
            # 唯一写请求边界：CardService.Tweak 既有签名要求 JsonObject 参数，服务不在 A-02 可改面。
            assert "new JsonObject()" in text, "CardRequestJson 应构造 card-tweak 请求对象"
            assert "System.Text.Json.Nodes" in text
            assert not re.search(r"\b(?:JsonNode|JsonArray|JsonValue)\b", text), path.name
            assert "GetValue<" not in text
        else:
            for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
                assert not re.search(r"\b" + forbidden + r"\b", text), f"{path.name} 仍含节点类型 {forbidden}"
            assert "GetValue<" not in text, f"{path.name} 仍含 GetValue<"
            assert "System.Text.Json.Nodes" not in text, f"{path.name} 不应引用 JSON 节点命名空间"

    helper = _read(DOMAIN / "CardJson.cs")
    for anchor in (
        "Root(", "NodeText(", "Property(", "Object(", "Read(", "Truth(", "ObjectItems(", "ArrayCount(", "Compact(",
        "JsonValueKind.String", "JsonValueKind.True", "JsonValueKind.Array",
        "JsonSerializer.SerializeToElement", "JsonSerializer.Serialize(",
    ):
        assert anchor in helper, f"CardJson 缺 {anchor}"
    assert "List<JsonElement>" in helper, "CardJson.ObjectItems 应返回 JsonElement 列表"


def test_card_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Card;",
        "CardPageViewModel", "CardPageText.", "CardCall<CardWriteView>", "CardDiffView?", "CardItemView",
        "_vm.List()", "_vm.RuleShow(", "_vm.Show(", "_vm.Diff(", "_vm.Reproject(", "_vm.Tweak(", "_vm.Reset(",
        "res.Value is not { }", "Err(res.Response)", "_svc.Cards is null || _vm is null",
        "CardTweakDraft.FromInputs(", "ConfirmBox.IsChecked != true", "VirtualKey.Enter",
    ):
        assert needle in page, f"CardPage 未接 typed domain：{needle}"

    vm = _read(DOMAIN / "CardPageViewModel.cs")
    for needle in (
        "CardCall<T>", "CardPageViewModel", "CardService", "CoreResponse",
        "_service.List()", "_service.RuleShow(id)", "_service.Show(id)",
        "_service.Diff(fromId, fromDigest, toId, toDigest)",
        "_service.Reproject(id, confirm, expectDeckDigest)",
        "_service.Tweak(id, cardId, CardRequestJson.Tweak(tweak), confirm, expectDeckDigest)",
        "_service.Reset(id, cardId, confirm, expectDeckDigest)",
        "CardViewParser.List(response)", "CardViewParser.Rule(response)", "CardViewParser.Show(response)",
        "CardViewParser.Diff(response)", "CardViewParser.Write(response)",
    ):
        assert needle in vm, f"CardPageViewModel 缺 {needle}"
    assert "System.Text.Json" not in vm and "JsonObject" not in vm

    parser = _read(DOMAIN / "CardViewParser.cs")
    for name in (
        "public static CardListView? List(CoreResponse response)",
        "public static CardRuleView? Rule(CoreResponse response)",
        "public static CardDeckView? Show(CoreResponse response)",
        "public static CardDiffView? Diff(CoreResponse response)",
        "public static CardWriteView? Write(CoreResponse response)",
        "CardJson.Root(response)", "CardJson.ObjectItems", "CardJson.ArrayCount", "CardJson.Truth",
        "CardJson.Compact", "FirstSourceRef", "GetArrayLength()",
    ):
        assert name in parser, f"CardViewParser 缺 {name}"

    views = _read(DOMAIN / "CardViews.cs")
    for name in (
        "CardListView", "CardListDeckView", "CardPendingCountsView", "CardRuleView", "CardRuleDetailView",
        "CardDeckView", "CardItemView", "CardRationaleView", "CardTweakView", "CardSourceRefView",
        "CardIssueView", "CardDiffView", "CardDiffSummaryView", "CardDiffCardView", "CardDiffSideView",
        "CardDiffChangedView", "CardWriteView",
    ):
        assert name in views, f"CardViews 缺 typed view {name}"

    text_src = _read(DOMAIN / "CardPageText.cs")
    text = text_src + "\n" + _zh_copy(text_src)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        " · state=", " · ready=", " · cards=", " · pending(changed=", " added=", " removed=", " unchanged=",
        ") · digest=", "卡片组数：", "（只读列表；选择后点「加载卡片组」或回车）",
        "规则 ", "（builtin=", "）：order=", " · cover=", " · body=", " · source_footnote=",
        " · rule_digest=", " · valid=",
        "[OUTDATED]", "[INVALID]", "[REMOVED]", "[fresh]", " · tweaked=",
        " · rule=", " v", " digest=", " · rule_changed=", " · source_graph=", " · source_version_digest=",
        " · historical snapshot", " → 修复：", "已加载卡片组 ", " 张卡", "；pending changed=", "；状态行有文字标记）",
        "card ", " · role=", " · ordinal=", "title: ", "body: ", "rationale: rule=", " rule_id=",
        " basis=", " why=", " path=", "tweak=", " · tweak_digest=", "source_ref: source_id=", " kind=",
        " ref=", "source_digest=", " · base_digest=", " · render_digest=",
        "[ADDED] + ", "[REMOVED] - ", "[CHANGED] ~ ", " · before=", " / ", " · after=",
        " · before_digest=", " · after_digest=", " · source=", "[UNCHANGED] ", " 张未变 · diff_digest=",
        "diff：changed=", " · diff_digest=", "（行首 [ADDED]/[REMOVED]/[CHANGED]/[UNCHANGED] 文字标记）",
        " · changed=", " · added=", " · removed=", " · untouched=", " · deck_digest=", " · already（幂等，未写盘）",
    ):
        assert anchor in text, f"CardPageText 缺旧文案锚点 {anchor}"


def test_card_page_keeps_v6_anchors_and_copy() -> None:
    page = _read(PAGE)
    text = _read(DOMAIN / "CardPageText.cs")
    surface = page + "\n" + text + "\n" + _zh_copy(page, text)
    for token in (
        "OnRefresh", "OnLoad", "OnRule", "OnDeckSelected", "OnDeckKeyDown", "OnCardSelected", "OnCardKeyDown",
        "OnReproject", "OnDiff", "OnTweak", "OnReset", "IdFromSelection", "EnsureWritable", "RenderDiff",
        "HandleWrite", "ShowSelectedCard", "LoadDeck", "RefreshList",
        "[OUTDATED]", "[CHANGED]", "[ADDED]", "[REMOVED]", "rationale", "V6-31", "V6-30", "V6-26",
        "one_point_cards", "card-show", "Reproject(", "Tweak(", "Reset(", "Show(", "RenderDiff",
    ):
        assert token in surface, f"CardPage 缺 V6 契约锚点 {token}"
    for anchor in (
        "卡片服务未就绪：", "请稍后重试", "读取卡片组列表失败",
        "请选择或输入 deck id（deck_...）", "加载卡片组失败",
        "请先加载卡片组", "请先在卡片序列里选一张卡",
        "写操作需先勾选「确认写入」（零副作用）", "重投影需要先勾选「确认写入」（零副作用）",
        "tweak 至少填 title/body/prefix/suffix/emphasis 之一；清除用 reset",
        "已逐张微调 ", "（source_refs/source_digest/rule 保留；其他卡不动）",
        "已还原 ", " 到 canonical 文本（来源链不变；其他卡不动）",
        "已重投影（保留 tweak；只更新 changed/added/removed；fresh 卡字节不变；旧 deck 快照保留）",
        "差异：history ", " → 当前 ", "没有差异数据（先加载卡片组或重投影）",
        "差异：当前记录 → 预期（pending；重投影后应用）",
        "写操作失败（未写入/按核心错误零写入）",
        "数据根：", " · 来源：<root>/projections（V6-30 只读）+ <root>/point-units（V6-26 只读）；规则：<root>/card-rules；卡片组：<root>/card-decks；旧版：<root>/card-deck-history",
        "(无)", "strong", "em",
    ):
        assert anchor in surface, f"CardPage 缺旧文案/行为锚点 {anchor}"
    assert "source_refs（source_id/point/version/digest/path）" in page
    assert "不只颜色" in page


def test_card_page_keeps_xaml_handlers_controls() -> None:
    xaml = _read(XAML)
    page = _read(PAGE)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted({
        "OnBack", "OnRefresh", "OnLoad", "OnRule", "OnDeckSelected", "OnDeckKeyDown",
        "OnCardSelected", "OnCardKeyDown", "OnReproject", "OnDiff", "OnTweak", "OnReset",
    }), f"CardPage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        if handler == "OnBack":
            # OnBack 由生成的 PageBack.g.cs 提供（继承 CancellablePage 的统一返回）
            assert "OnBack" in xaml
        else:
            assert handler in page, f"CardPage 缺 XAML 事件处理器 {handler}"
    for control in (
        "BackButton", "RootText", "DeckIdBox", "RefreshButton", "LoadButton", "RuleButton",
        "DeckList", "DeckDigestText", "CardList", "CardDetailText", "ReprojectButton", "DiffButton",
        "ConfirmBox", "TitleBox", "BodyBox", "PrefixBox", "SuffixBox", "EmphasisBox",
        "TweakButton", "ResetButton", "DiffList", "StatusText", "ErrorText",
    ):
        assert f'x:Name="{control}"' in xaml, f"CardPage XAML 缺控件 {control}"
    for control in (
        "RootText", "DeckIdBox", "DeckList", "DeckDigestText", "CardList", "CardDetailText",
        "ConfirmBox", "TitleBox", "BodyBox", "PrefixBox", "SuffixBox", "EmphasisBox",
        "DiffList", "StatusText", "ErrorText",
    ):
        assert control in page, f"CardPage 代码未使用控件 {control}"
    assert "AutomationProperties.Name=" in xaml and 'AutomationProperties.LiveSetting="Polite"' in xaml
    assert "AccessKey=" in xaml


def test_card_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "CardViewTests.Run(Check)" in program
    tests = _read(TESTS / "CardViewTests.cs")
    for needle in (
        "CardViewParser.List(", "CardViewParser.Rule(", "CardViewParser.Show(",
        "CardViewParser.Diff(", "CardViewParser.Write(",
        "CardJson.NodeText(", "CardJson.Root(", "CardJson.Read(", "CardJson.Truth(",
        "CardJson.ObjectItems(", "CardJson.ArrayCount(",
        "CardPageText.DeckLine(", "CardPageText.ListStatus(", "CardPageText.RuleStatus(",
        "CardPageText.CardLine(", "CardPageText.CardTag(", "CardPageText.DeckDigestLine(",
        "CardPageText.IssuesText(", "CardPageText.LoadedStatus(", "CardPageText.CardDetail(",
        "CardPageText.Short(", "CardPageText.DiffLines(", "CardPageText.DiffStatus(",
        "CardPageText.WriteStatus(",
        "CardTweakDraft.FromInputs(", "CardRequestJson.Tweak(", "CoreResponse.Parse(",
    ):
        assert needle in tests, f"CardViewTests 未覆盖 {needle}"


def test_card_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    text = _read(DOMAIN / "CardPageText.cs")
    keys = set(UX_REF.findall(page)) | set(UX_REF.findall(text))
    assert len(keys) >= 28, f"Card UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"Card 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Card 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Card_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_Card_TweakEmptyError")' in page
    assert 'CoreUxText.Format("UxCode_Card_DomainRuleStatusFormat"' in text
    assert 'CoreUxText.Get("UxCode_Card_DomainAlreadySuffix")' in text
    for src in (page, text):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "卡片服务未就绪" not in page and "卡片组数：" not in text
