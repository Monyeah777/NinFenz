"""A-02：EnvironmentPage 接入 typed EnvironmentPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. EnvironmentPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示路径全部经 Domain/Environment 的 typed view / parser / view model；服务调用仍在页面
   （v6_41 静态契约锚点 AppServices.Environments.* 不丢）。
3. XAML 控件名/事件/旧文案锚点保持不变，v6_41 静态锚点仍在，core 测试接线存在。
4. Domain/Environment 不依赖 UI；parser/views/text/Json 边界只用 JsonElement；
   EnvironmentService 的 JsonObject 契约只在 EnvironmentPageViewModel 薄边界出现。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Environment"
PAGE = SRC / "NFStudio.App" / "Pages" / "EnvironmentPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "EnvironmentPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

DOMAIN_FILES = (
    "EnvironmentViews.cs",
    "EnvironmentJson.cs",
    "EnvironmentParser.cs",
    "EnvironmentText.cs",
    "EnvironmentPageViewModel.cs",
)


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：页面/Domain 经 UxText/CoreUxText 引用的 zh-CN 资源值；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Environment 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def test_environment_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Environment typed 领域文件 {name}"


def test_environment_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"EnvironmentPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page
    assert "_svc.Ensure()" not in page
    assert "_svc.Environments.Require()" not in page


def test_environment_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "EnvironmentPageViewModel",
        "EnvironmentFingerprintView",
        "EnvironmentViewParser.",
        "EnvironmentPageText.",
        "_vm",
        "AcceptCapture(",
        "AcceptShown(",
        "ClearCurrent(",
        "CurrentRaw",
        "PreviousRaw",
        "Current is null",
        "Previous is null",
    ):
        assert needle in page, f"EnvironmentPage 未接 typed view model：{needle}"

    for call in (
        "EnvironmentViewParser.Fingerprint(",
        "EnvironmentViewParser.Diff(",
        "EnvironmentViewParser.Listing(",
        "EnvironmentViewParser.Rebuild(",
        "EnvironmentViewParser.Save(",
        "EnvironmentPageText.Fingerprint(",
        "EnvironmentPageText.Digest(",
        "EnvironmentPageText.FontLines(",
        "EnvironmentPageText.Diff(",
        "EnvironmentPageText.DiffStatus(",
        "EnvironmentPageText.Listing(",
        "EnvironmentPageText.Baseline(",
        "EnvironmentPageText.RebuildDiff(",
        "EnvironmentPageText.Blockers(",
        "EnvironmentPageText.RebuildStatus(",
        "EnvironmentPageText.CaptureStatus(",
        "EnvironmentPageText.Saved(",
    ):
        assert call in page, f"EnvironmentPage 未走 typed 解析/文案：{call}"

    # 同一 EnvironmentService 的六个调用仍在页面（v6_41 静态契约会替换 _svc. 为 AppServices.）。
    for service_call in (
        "_svc.Environments.Capture(",
        "_svc.Environments.Diff(",
        "_svc.Environments.List(",
        "_svc.Environments.Show(",
        "_svc.Environments.Rebuild(",
        "_svc.Environments.Save(",
    ):
        assert service_call in page, f"EnvironmentPage 未保留同一 EnvironmentService 调用：{service_call}"

    vm = _read(DOMAIN / "EnvironmentPageViewModel.cs")
    assert "public sealed class EnvironmentPageViewModel" in vm
    assert "public EnvironmentFingerprintView? Current" in vm
    assert "public EnvironmentFingerprintView? Previous" in vm
    assert "public JsonObject? CurrentRaw" in vm
    assert "public JsonObject? PreviousRaw" in vm
    for method in ("ClearCurrent(", "AcceptCapture(", "AcceptShown("):
        assert method in vm, f"EnvironmentPageViewModel 缺方法 {method}"
    assert "JsonNode.Parse(" in vm and "RawJson" in vm
    assert "EnvironmentService" not in vm, "VM 不发服务调用；服务调用保留在页面"
    assert "Microsoft.UI.Xaml" not in vm


def test_environment_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
    for name, text in texts.items():
        if name == "EnvironmentPageViewModel.cs":
            # 只有 ViewModel 薄边界可以把 JsonObject/JsonNode 交给既有 EnvironmentService JSON 契约。
            assert "JsonObject" in text and "JsonNode" in text
            continue
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"

    views = texts["EnvironmentViews.cs"]
    for name in (
        "EnvironmentFontEntry", "EnvironmentFingerprintView", "EnvironmentDiffField", "EnvironmentDiffSummary",
        "EnvironmentDiffView", "EnvironmentSnapshotRow", "EnvironmentRunRow", "EnvironmentInvalidRow",
        "EnvironmentListView", "EnvironmentSaveView", "EnvironmentRebuildDiff", "EnvironmentRebuildEnvironment",
        "EnvironmentBlockerView", "EnvironmentRebuildView",
    ):
        assert name in views, f"EnvironmentViews 缺 typed view {name}"

    parser = texts["EnvironmentParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Fingerprint(", "Diff(", "Listing(", "Rebuild(", "Save("):
        assert method in parser, f"EnvironmentViewParser 缺 {method}"

    helper = texts["EnvironmentJson.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "OrdinalIgnoreCase" in helper, "Truth 字符串 true 语义丢失"
    assert "ValueKind == JsonValueKind.True" in helper, "Truth 严格 JSON true 语义丢失"


def test_environment_text_copy_anchors() -> None:
    domain = _read(DOMAIN / "EnvironmentText.cs")
    text = domain + "\n" + _zh_copy(domain)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "os=", " · arch=", " · core=", " · locale=", "（source=", " · timezone=",
        " · overrides: locale=", " timezone=", " source=", " · fonts: available=",
        " returned=", " limit=", " truncated=", " · reason=",
        "环境指纹 ", " · environment_digest=", " · captured_at=", " · schema=",
        "…（仅显示前 60 / 共 ", " 项；完整清单见 JSON）",
        "（空：字体目录不可读或未发现字体；见 fonts_info.available/reason）",
        "[DIFF]", "[EQUAL]", "环境差异 ", " · equal=", " · diff_digest=", " · old=", " → new=", " → ",
        "[ADDED]", "[REMOVED]", "[CHANGED]", " 字体（",
        "summary: total=", " equal=", " diff=", " state=", " changed_fields=", " effective_changed_fields=",
        "环境指纹清单（root=", "）：快照 ", " 份 · runs ", " 个",
        "[SNAPSHOT] ", " · valid=", " issues=", " · os=", " arch=", " core=",
        " · locale=", " timezone=", " · fonts=", " · digest=",
        "[RUN] ", " · has_environment=", " · env=",
        "[INVALID] ", " · fix: ",
        '"baseline", "rebuild"', "（null：基线 run 未记录 environment）", " · overrides(locale=",
        ", timezone=", ", source=", "diff_digest=", " · summary=",
        "（无环境差异字段 / 基线无环境可比较）",
        "已覆盖重跑：", " · report=", " · report_digest=",
        "已采集环境指纹：", "（若填了覆盖，已记入 overrides 并进 digest）",
        "已保存：", "（already=", "，environment_digest=",
        "已显示环境快照（摘要/id 复算自洽）", "已列出环境快照与运行环境",
        "已对比：环境相同（equal=true）", "已对比：环境有差异（见 [DIFF] 与字体变更）",
    ):
        assert anchor in text, f"EnvironmentText 缺旧文案锚点 {anchor}"

    raw_page = _read(PAGE)
    page = raw_page + "\n" + _zh_copy(raw_page)
    for anchor in (
        "environment_difference", "content_difference", "environment_only", "unclassified", "blocked", "identical",
        "[ENVIRONMENT_DIFFERENCE] 环境差异（先按环境对齐重跑，不直接判内容坏）",
        "[CONTENT_DIFFERENCE] 内容差异（有效环境相同）",
        "[ENVIRONMENT_ONLY] 仅环境不同（内容逐项相等）",
        "[IDENTICAL] 内容逐项相等、环境相同",
        "[UNCLASSIFIED] 旧 run 未记录环境，不能归因",
        "[BLOCKED] 阻断（见 blockers）",
        " · verdict=", " · comparison=", " · effective_changed_fields=", "原因：",
    ):
        assert anchor in page, f"EnvironmentPage 缺归类旧文案锚点 {anchor}"


def test_environment_page_keeps_handlers_controls_and_v6_41_anchors() -> None:
    raw_page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    xaml = _read(XAML)
    page = raw_page + "\n" + _zh_copy(raw_page)  # P1-4：NF-ENV-005/006 等旧文案锚点从 zh-CN resw 读回
    for handler in ("OnPageKeyDown", "OnOrderIdKeyDown", "OnCapture", "OnDiff", "OnList", "OnRebuild", "OnShow", "OnSave"):
        assert handler in xaml, f"EnvironmentPage.xaml 缺事件 {handler}"
        assert handler in page, f"EnvironmentPage 缺处理器 {handler}"
    assert "OnBack" in page and "OnBack" in xaml, "EnvironmentPage 缺返回处理器/绑定"
    for control in (
        "BackButton", "RootText", "LocaleBox", "TimezoneBox", "CaptureButton", "DiffButton", "ListButton",
        "EnvironmentText", "DigestText", "FontsList", "DiffText", "OrderIdBox", "AlignBaselineCheck",
        "RebuildButton", "ClassificationText", "BaselineText", "EnvIdBox", "ShowButton", "SaveConfirmCheck",
        "SaveReasonBox", "SaveButton", "StatusText", "ErrorText",
    ):
        assert control in xaml, f"EnvironmentPage.xaml 缺控件 {control}"
    for method in ("ClearDisplay", "ShowFingerprint", "OnCapture", "OnDiff", "OnList", "OnRebuild", "OnShow", "OnSave"):
        assert method in page, f"EnvironmentPage 缺旧方法锚点 {method}"
    for anchor in (
        "VirtualKey.Escape", "VirtualKey.Enter",
        "NF-ENV-005", "NF-ENV-006", "environment_difference", "content_difference",
        "环境指纹服务未就绪：", "请稍后重试", "采集失败（见错误码与修复）",
        "[NF-ENV-001] 需要先采集两次（可用不同 locale/timezone 覆盖）再对比", "未对比：缺两次采集",
        "[NF-ENV-001] 需要生产单 id（po_...）；先在订单页建单并 release + run", "未重跑：缺订单 id",
        "重跑失败（见错误码与修复）",
        "[NF-ENV-001] 需要 env_id（env_...）；修复：先 nf environment list 或 capture --save",
        "显示失败：快照不存在/被改/不自洽",
        "[NF-ENV-001] 没有可保存的环境指纹：先采集",
        "[NF-ENV-005] 保存环境指纹被拒绝：缺少显式确认（勾选确认框）；修复：看指纹后勾选确认并填原因再保存",
        "未保存：缺确认",
        "[NF-ENV-006] 保存环境指纹被拒绝：原因不能为空；修复：填写非空保存原因", "未保存：空原因",
        "保存失败：旧快照不覆盖 / 指纹被改 / 写盘失败",
        "数据根：", "capture/diff/show/list/rebuild 只读不写数据根（rebuild 只在系统临时目录隔离重建并清理）；只有保存快照才写 root/environment-snapshots/",
    ):
        assert anchor in page, f"EnvironmentPage 缺旧文案/行为锚点 {anchor}"

    combined = page + "\n" + xaml + "\n" + _read(DOMAIN / "EnvironmentText.cs") + "\n" + _zh_copy(_read(DOMAIN / "EnvironmentText.cs"))
    for anchor in (
        "AutomationProperties", "LiveSetting", "AccessKey", "TabIndex", "读屏", "不只颜色", "environment_digest", "environment-snapshots",
        "environment_difference", "content_difference", "[DIFF]", "[EQUAL]", "[ADDED]", "[REMOVED]", "[CHANGED]",
        "NF-ENV-005", "NF-ENV-006", "fonts_info", "overrides", "classification", "truncated",
    ):
        assert anchor in combined, f"EnvironmentPage 缺旧契约锚点 {anchor}"

    # v6_41 的静态锚点（conftest 会把页面里的 _svc. 换成 AppServices.）。
    for anchor in (
        "AppServices.Environments.Capture", "AppServices.Environments.Diff", "AppServices.Environments.Rebuild",
        "AppServices.Environments.Save", "AppServices.Environments.List", "AppServices.Environments.Show",
        "VirtualKey.Escape", "VirtualKey.Enter", "NF-ENV-005", "NF-ENV-006",
        "environment_difference", "content_difference",
    ):
        assert anchor.replace("AppServices.", "_svc.") in page, f"v6_41 静态锚点丢失 {anchor}"


def test_environment_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "EnvironmentViewTests.Run(Check)" in program
    tests = _read(TESTS / "EnvironmentViewTests.cs")
    for needle in (
        "EnvironmentViewParser.Fingerprint", "EnvironmentViewParser.Diff", "EnvironmentViewParser.Listing",
        "EnvironmentViewParser.Rebuild", "EnvironmentViewParser.Save",
        "EnvironmentPageText.Fingerprint", "EnvironmentPageText.Digest", "EnvironmentPageText.FontLines",
        "EnvironmentPageText.Diff", "EnvironmentPageText.DiffStatus", "EnvironmentPageText.Listing",
        "EnvironmentPageText.Baseline", "EnvironmentPageText.RebuildDiff", "EnvironmentPageText.Blockers",
        "EnvironmentPageText.RebuildStatus", "EnvironmentPageText.CaptureStatus", "EnvironmentPageText.Saved",
        "EnvironmentPageViewModel", "AcceptCapture", "AcceptShown", "ClearCurrent", "CurrentRaw", "PreviousRaw",
        "[DIFF] locale: de-DE → en-US", "…（仅显示前 60 / 共 62 项；完整清单见 JSON）",
    ):
        assert needle in tests, f"EnvironmentViewTests 未覆盖 {needle}"



def test_environment_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    domain = _read(DOMAIN / "EnvironmentText.cs")
    page_keys = set(UX_REF.findall(page))
    domain_keys = set(UX_REF.findall(domain))
    assert len(page_keys) >= 25, f"EnvironmentPage UxText key 数量异常: {len(page_keys)}"
    assert len(domain_keys) >= 16, f"Domain/Environment CoreUxText key 数量异常: {len(domain_keys)}"
    for key in sorted(page_keys | domain_keys):
        assert key in zh and key in en, f"Environment 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Environment 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Environment_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_Environment_SaveConfirmRequiredError")' in page
    assert 'UxText.Get("UxCode_Environment_ClassEnvironmentDifference")' in page
    assert 'CoreUxText.Format("UxCode_Environment_FingerprintFormat"' in domain
    assert 'CoreUxText.Get("UxCode_Environment_FontsEmpty")' in domain
    assert 'CoreUxText.Get("UxCode_Environment_DiffEqualStatus")' in domain
    for name, src in (("EnvironmentPage.xaml.cs", page), ("EnvironmentText.cs", domain)):
        left = [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
        assert not left, f"{name} 仍含 CJK 字符串字面量：{left[:5]}"
    assert "数据根：" not in page and "环境指纹 " not in domain
