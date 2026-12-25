"""A-02：FormPreviewPage 接入 typed FormPreviewPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. FormPreviewPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示/操作路径全部经 Domain/FormPreview 的 typed view model（show/build/verify/source）。
3. A-04 拆出的 RenderSummary/RenderItems/RenderSources 形态渲染分工不回退。
4. XAML 控件名/事件/旧文案锚点保持不变，core 测试接线存在。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "FormPreview"
PAGE = SRC / "NFStudio.App" / "Pages" / "FormPreviewPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "FormPreviewPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def test_formpreview_domain_files_exist() -> None:
    for name in (
        "FormPreviewViews.cs",
        "FormPreviewText.cs",
        "FormPreviewJson.cs",
        "FormPreviewParser.cs",
        "FormPreviewPageViewModel.cs",
        "FormPreviewDocument.cs",
        "FormPreviewRenderer.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 FormPreview typed 领域文件 {name}"


def test_formpreview_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "JsonElement", "GetValue<"):
        assert forbidden not in page, f"FormPreviewPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "JsonNode.Parse" not in page


def test_formpreview_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "FormPreviewPageViewModel",
        "FormPreviewDocument",
        "FormPreviewView",
        "FormPreviewText.",
        "_vm",
        "Vm is not { } vm",
        "private void Handle(FormPreviewCall<FormPreviewDocument> call)",
    ):
        assert needle in page, f"FormPreviewPage 未接 typed view model：{needle}"

    for call in (
        "vm.ShowArtifact(",
        "vm.BuildFromText(",
        "vm.Source(",
        "vm.Verify(",
        "vm.Verify(_preview, _kind, _artifactId)",
    ):
        assert call in page, f"FormPreviewPage 未走 typed view model 调用：{call}"

    renderer_text = _read(DOMAIN / "FormPreviewRenderer.cs")
    for text in (
        "FormPreviewText.DigestLine(",
        "FormPreviewText.ParityLine(",
        "FormPreviewText.HtmlSummaryLine(",
        "FormPreviewText.BlockLine(",
        "FormPreviewText.PageButtonContent(",
        "FormPreviewText.PageButtonTag(",
        "FormPreviewText.PageButtonAutomationName(",
        "FormPreviewText.PageBody(",
        "FormPreviewText.CardsStatus(",
        "FormPreviewText.QaLine(",
        "FormPreviewText.QaStatus(",
        "FormPreviewText.UnknownStatus(",
        "FormPreviewText.BlocksStatus(",
        "FormPreviewText.NotAlignedSuffix(",
        "FormPreviewText.SourceItemContent(",
        "FormPreviewText.SourceItemAutomationName(",
    ):
        assert text in renderer_text, f"FormPreviewRenderer 未走 typed 文案：{text}"
    for text in (
        "FormPreviewText.SourceResult(",
        "FormPreviewText.SourceStatus(",
        "FormPreviewText.VerifyResult(",
        "FormPreviewText.VerifyStatus(",
    ):
        assert text in page, f"FormPreviewPage 未走 typed 文案：{text}"
    assert "FormPreviewRenderer.Render(" in page

    vm = _read(DOMAIN / "FormPreviewPageViewModel.cs")
    assert "public FormPreviewCall<" in vm and "CoreResponse" in vm and "FormPreviewService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    for method in ("ShowArtifact(", "BuildFromText(", "Verify(", "Source("):
        assert method in vm, f"FormPreviewPageViewModel 缺方法 {method}"
    for call in ("_service.ShowArtifact(", "_service.BuildArtifact(", "_service.Verify(", "_service.Source("):
        assert call in vm, f"FormPreviewPageViewModel 未保留服务调用：{call}"


def test_formpreview_a04_render_helpers_stay_split() -> None:
    """A-04：形态分发/逐项文案搬进 Core 的 FormPreviewRenderer→PreviewViewModel；页面只做控件赋值。"""
    page = _read(PAGE)
    renderer = _read(DOMAIN / "FormPreviewRenderer.cs")
    assert "private void Display(FormPreviewView p)" in page
    assert "var vm = FormPreviewRenderer.Render(p);" in page
    assert "private void RenderSummary(PreviewViewModel vm)" in page
    assert "private void RenderItems(PreviewViewModel vm)" in page
    assert "private void RenderSources(PreviewViewModel vm)" in page
    for call in ("RenderSummary(vm);", "RenderItems(vm);", "RenderSources(vm);"):
        assert call in page, f"显示内容未按 A-04 分成摘要/主体/来源三个绑定：{call}"
    for kind in ("blocks", "pages", "list"):
        assert f'kind == "{kind}"' in page, f"FormPreviewPage 缺 view.kind 面板分支：{kind}"
    assert "class FormPreviewRenderer" in renderer
    assert "public static PreviewViewModel Render(FormPreviewView p)" in renderer
    assert "class PreviewViewModel" in renderer
    for kind in ("blocks", "pages", "list"):
        assert f'"{kind}"' in renderer, f"FormPreviewRenderer 缺 view.kind 分发：{kind}"
    for field in ("ShowLongform", "ShowCards", "ShowQa", "StatusLine", "PageButtons", "SourceItems"):
        assert field in renderer, f"PreviewViewModel 缺渲染字段 {field}"
    assert "TabIndex = 15 + pageNavIndex++" in page, "分页导航按钮的唯一 TabIndex 仍在页面赋值"


def test_formpreview_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/FormPreview 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert ".ToJsonString(" not in text, f"{name} 不应回退到旧 JsonNode 文本助手"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
    for name in (
        "FormPreviewViews.cs", "FormPreviewText.cs", "FormPreviewJson.cs",
        "FormPreviewParser.cs", "FormPreviewPageViewModel.cs",
    ):
        text = texts[name]
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"
    # 唯一的载荷桥：保留原 preview 对象回传 verify/source，并解析内联 artifact 文本。
    bridge = texts["FormPreviewDocument.cs"]
    assert "internal JsonObject Payload" in bridge
    assert "response.Result is JsonObject payload" in bridge
    assert "JsonNode.Parse(text) as JsonObject" in bridge

    views = texts["FormPreviewViews.cs"]
    for name in (
        "FormPreviewSourceLinkView", "FormPreviewItemView", "FormPreviewCardView",
        "FormPreviewPageView", "FormPreviewMismatchView", "FormPreviewParityView",
        "FormPreviewKindView", "FormPreviewView", "FormPreviewIssueView",
        "FormPreviewSourceLinkDetailView", "FormPreviewSourceResultView",
        "FormPreviewVerifyParityView", "FormPreviewVerifyView",
    ):
        assert name in views, f"FormPreviewViews 缺 typed view {name}"

    parser = texts["FormPreviewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Document(", "Preview(", "Source(", "Verify("):
        assert method in parser, f"FormPreviewParser 缺 {method}"
    helper = texts["FormPreviewJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"

    text = texts["FormPreviewText.cs"]
    for anchor in (
        "preview id=", "export_parity: aligned=", "未对齐（blocker，不能通过）first_diff at_char=",
        "· 预览与真实导出可见文本一致（对齐）", "preview_html: bytes=", "无 script 元素=",
        "已加载卡片专用预览：pages 分页 · 每张卡恰好一页一次",
        "已加载问答专用预览：list 问答列表 · status/resolved 文字化 · deleted 不进导出",
        "已加载长文专用预览：blocks 分块（标题/导语/小节/段落/来源，按形态顺序）· 不是卡片或问答",
        "已加载预览：view.kind=", " · aligned=false：预览未与导出一致（blocker）",
        "回源解析 preview=", "回源完成：anchor=", "未解析（缺失/过期不造假链接）",
        "复核：valid=", "复核完成：valid=", "（当前稿与导出一致）", "（不能通过：按 issues 修）",
        "来源锚点 ", "已确认", "待复核", "待确认", "已删除（不进导出）",
    ):
        assert anchor in text, f"FormPreviewText 缺旧文案锚点 {anchor}"


def test_formpreview_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    xaml = _read(XAML)
    text = _read(DOMAIN / "FormPreviewText.cs")
    for handler in (
        "OnBack", "OnLoad", "OnLoadFile", "OnSourceSelectionChanged", "OnSourceKeyDown",
        "OnResolveSource", "OnVerify", "OnPageKeyDown",
    ):
        assert handler in xaml, f"FormPreviewPage.xaml 缺事件 {handler}"
        assert handler in page, f"FormPreviewPage 缺处理器 {handler}"
    assert "OnPageNavClick" in page and "btn.Click += OnPageNavClick" in page
    for control in (
        "RootText", "KindBox", "ArtifactIdBox", "FormatBox", "CapacityBox", "LoadButton",
        "FilePathBox", "LoadFileButton", "DigestText", "ParityText", "HtmlSummaryText",
        "LongformPanel", "BlockList", "CardsPanel", "PageNavPanel", "PageList",
        "QaPanel", "QaList", "SourceList", "SourceAnchorBox", "SourceButton",
        "SourceResultText", "VerifyButton", "VerifyResultText", "StatusText", "ErrorText",
        "BackButton",
    ):
        assert control in xaml, f"FormPreviewPage.xaml 缺控件 {control}"

    combined = page + "\n" + xaml + "\n" + text
    for anchor in (
        "形态专用预览", "长文", "卡片", "分页", "问答", "回源", "只读", "不写盘",
        "预览未生成（只读操作失败，未写盘）",
        "需要 artifact id（projections/card-decks/qa-sets 下真实 id）", "未加载：缺 artifact id",
        "需要内联 artifact JSON 文件路径", "未加载：缺文件路径",
        "[NF-PRV-005] 文件不是 JSON object；修复：给 nf-projection-graph/1 或 nf-card-deck/1 或 nf-qa-set/1",
        "[NF-PRV-001] 读/解析 artifact 文件失败：",
        "修复：检查路径与 JSON 语法（UTF-8、无 BOM）", "未加载：文件读取失败",
        "形态专用预览服务未就绪", "[NF-PRV-001] 先加载预览，再按来源锚点回源",
        "[NF-PRV-024] 需要 anchor（src_NNNN）", "[NF-PRV-001] 先加载预览，再复核",
        "卡片分页导航：", "（分页内容见页面下方分页列表；页内卡片各有来源锚点，可用 preview-source 回源）",
        "AutomationProperties", "LiveSetting", "AccessKey", "TabIndex", "读屏",
        "TabIndex = 15 + pageNavIndex++",
        "mismatch", "first_diff", "blocks", "pages", "list", "aligned",
        "本机 WinUI 构建 / UI smoke / 读屏实测未跑",
    ):
        assert anchor in combined, f"FormPreviewPage 缺旧文案/行为锚点 {anchor}"


def test_formpreview_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "FormPreviewViewTests.Run(Check)" in program
    tests = _read(TESTS / "FormPreviewViewTests.cs")
    for needle in (
        "FormPreviewParser.Document", "FormPreviewParser.Preview",
        "FormPreviewParser.Source", "FormPreviewParser.Verify",
        "FormPreviewText.DigestLine", "FormPreviewText.ParityLine",
        "FormPreviewText.HtmlSummaryLine", "FormPreviewText.BlockLine",
        "FormPreviewText.PageButtonContent", "FormPreviewText.PageButtonTag",
        "FormPreviewText.PageBody", "FormPreviewText.QaLine",
        "FormPreviewText.SourceResult", "FormPreviewText.VerifyResult",
        "FormPreviewDocument.ParseArtifact",
    ):
        assert needle in tests, f"FormPreviewViewTests 未覆盖 {needle}"

    assert "FormPreviewRendererTests.Run(Check)" in program
    renderer_tests = _read(TESTS / "FormPreviewRendererTests.cs")
    for needle in (
        "FormPreviewRenderer.Render", "PreviewViewModel", "ShowLongform", "ShowCards", "ShowQa",
        "PageButtons", "SourceItems", "NotAlignedSuffix", "TabIndex",
    ):
        assert needle in renderer_tests, f"FormPreviewRendererTests 未覆盖 {needle}"
