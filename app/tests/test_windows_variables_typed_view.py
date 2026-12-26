"""A-02：VariablesPage 接入 typed VariablesPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. VariablesPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示路径全部经 Domain/Variables 的 typed view / parser / view model；服务调用仍在页面
   （v6_44 静态契约锚点 _svc.Variables.* 不丢）。
3. XAML 控件名/事件/旧文案锚点保持不变，v6_44 静态锚点仍在，core 测试接线存在。
4. Domain/Variables 不依赖 UI；所有边界只用 JsonElement（无旧 JSON 节点类型）。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Variables"
PAGE = SRC / "NFStudio.App" / "Pages" / "VariablesPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "VariablesPage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

DOMAIN_FILES = (
    "VariablesViews.cs",
    "VariablesJson.cs",
    "VariablesParser.cs",
    "VariablesText.cs",
    "VariablesPageViewModel.cs",
)


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：旧中文锚点改从 zh-CN resw 读回；格式模板里的 {{{{ }}}} 还原为字面 { }。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Variables 引用的 key: {missing}"
    return "\n".join(resw[key].replace("{{", "{").replace("}}", "}") for key in keys)


def test_variables_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Variables typed 领域文件 {name}"


def test_variables_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"VariablesPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page
    assert "_svc.Ensure()" not in page


def test_variables_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "VariablesPageViewModel",
        "VariableManifestView",
        "VariableReceiptView",
        "VariablesViewParser.",
        "VariablesPageText.",
        "_vm",
        "AcceptManifest(",
        "ClearCurrent(",
    ):
        assert needle in page, f"VariablesPage 未接 typed view model：{needle}"

    for call in (
        "VariablesViewParser.Manifest(",
        "VariablesViewParser.Listing(",
        "VariablesViewParser.Usage(",
        "VariablesViewParser.Audit(",
        "VariablesViewParser.Receipt(",
        "VariablesPageText.Manifest(",
        "VariablesPageText.Digest(",
        "VariablesPageText.ResolveStatus(",
        "VariablesPageText.ShowStatus(",
        "VariablesPageText.Listing(",
        "VariablesPageText.ListStatus(",
        "VariablesPageText.Usage(",
        "VariablesPageText.UsageStatus(",
        "VariablesPageText.Audit(",
        "VariablesPageText.AuditStatus(",
        "VariablesPageText.Receipt(",
    ):
        assert call in page, f"VariablesPage 未走 typed 解析/文案：{call}"

    # 同一 VariablesService 的七个调用仍在页面（v6_44 静态契约会替换 _svc. 为 AppServices.）。
    for service_call in (
        "_svc.Variables.Resolve(",
        "_svc.Variables.Show(",
        "_svc.Variables.List(",
        "_svc.Variables.Usage(",
        "_svc.Variables.Audit(",
        "_svc.Variables.Freeze(",
        "_svc.Variables.Refresh(",
    ):
        assert service_call in page, f"VariablesPage 未保留同一 VariablesService 调用：{service_call}"

    vm = _read(DOMAIN / "VariablesPageViewModel.cs")
    assert "public sealed class VariablesPageViewModel" in vm
    assert "public VariableManifestView? Current" in vm
    for method in ("ClearCurrent(", "AcceptManifest("):
        assert method in vm, f"VariablesPageViewModel 缺方法 {method}"
    assert "VariablesService" not in vm, "VM 不发服务调用；服务调用保留在页面"
    assert "Microsoft.UI.Xaml" not in vm


def test_variables_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"

    views = texts["VariablesViews.cs"]
    for name in (
        "VariableUsedByView", "VariableEntryView", "VariableManifestView", "VariableManifestDisplay",
        "VariableSnapshotRow", "VariableRunRow", "VariableInvalidRow", "VariableListView",
        "VariableLocationView", "VariableUsageView", "VariableAuditSummaryView",
        "VariableAuditMatchView", "VariableAuditIssueView", "VariableAuditView", "VariableReceiptView",
    ):
        assert name in views, f"VariablesViews 缺 typed view {name}"

    parser = texts["VariablesParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Manifest(", "Listing(", "Usage(", "Audit(", "Receipt("):
        assert method in parser, f"VariablesViewParser 缺 {method}"
    assert "class VariablesViewParser" in parser
    assert "class VariablesPageText" in texts["VariablesText.cs"]

    helper = texts["VariablesJson.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "OrdinalIgnoreCase" in helper, "Truth 字符串 true 语义丢失"
    assert "ValueKind == JsonValueKind.True" in helper, "Truth 严格 JSON true 语义丢失"


def test_variables_text_copy_anchors() -> None:
    text_src = _read(DOMAIN / "VariablesText.cs")
    text = text_src + "\n" + _zh_copy(text_src)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "运行时变量清单 ", " · schema=", " · 变量 ", " 个", " · timezone=", " · seed=", " · draw=", " · env=",
        " · frozen=", " · source=", " = ", "（无定位符）", " · ",
        "    （未声明 used_by：若产物中实际出现该值，审计会报 NF-VAR-020 未记录用法）",
        "    ↳ 用于 ",
        "变量摘要 variables_digest=", " · id=", " · captured_at=", " · revision=",
        "（captured_at/revision 不进摘要；与 CLI/MCP 同摘要）",
        "已解析变量清单：", "（未冻结：frozen=false；要挂 run 需先冻结 freeze）",
        "已显示可变项清单：校验通过", "已列出运行时变量快照与运行清单",
        "运行时变量清单库（root=", "）：快照 ", " 份 · active=", "（valid=", "） · runs ",
        "[SNAPSHOT] ", " · valid=", " issues=", " · rev=", " · frozen_all=", " · digest=",
        "[RUN] ", " · has_runtime_variables=", " · rv=", "[INVALID] ",
        "变量使用位置（", " · artifact_checked=", "）· ",
        "[UNVERIFIED] 未核验", "[RESOLVED] 已定位", "[UNRESOLVED] 未找到", " → ", "  ",
        " · reason=", "（没有任何 used_by 位置；可读性缺口，不伪造位置）",
        "已查看变量使用位置（哪里用了「今天」/ 哪个槽位 / 产物）",
        "变量使用审计：", " · verdict=", " · run_dir=", " · 扫描产物 ", " 个 · 值出现 ",
        " 次 · 已声明 ", " · 未声明 ", " · artifact 缺失 ", " · 声明未出现 ",
        "[已声明] ", "[未声明] ", " 在 ", " 出现 ", " 次", " · 修复：",
        "未检查：没有给 run 目录（用 运行目录 输入框）→ 无法扫描产物；不是通过",
        "已审计变量实际用法：verdict=",
        "已完成 ", " · changed=", " · already=",
        "（值未变化：不伪造新值/新摘要；refresh 可用新 at 或 random draw+1）",
    ):
        assert anchor in text, f"VariablesText 缺旧文案锚点 {anchor}"

    page_src = _read(PAGE)
    page = page_src + "\n" + _zh_copy(page_src)
    for anchor in (
        "解析失败（见错误码与修复）", "显示失败：清单不存在/被改/不自洽",
        "usage 失败（见错误码与修复）", "审计失败（见错误码与修复）",
        "冻结失败：见错误码与修复（旧快照不覆盖/被改拒绝）", "刷新失败：见错误码与修复",
        "运行时变量服务未就绪：", "请稍后重试",
        "[NF-VAR-005] 冻结/刷新运行时变量被拒绝：缺少显式确认（勾选确认框）；修复：看清单后勾选确认并填原因再试",
        "未写入：缺确认",
        "[NF-VAR-006] 冻结/刷新运行时变量被拒绝：原因不能为空；修复：填写非空原因",
        "未写入：空原因", "数据根：",
        "resolve/show/list/usage/audit/diff 只读不写数据根；只有 freeze/refresh 写 root/runtime-variables/{active,declaration,<rv_id>}.json",
        "NF-VAR-020",
    ):
        assert anchor in page, f"VariablesPage 缺旧文案/行为锚点 {anchor}"

    combined = page + "\n" + _read(XAML) + "\n" + text
    for anchor in (
        "AutomationProperties", "LiveSetting", "AccessKey", "TabIndex", "读屏", "不只颜色",
        "variables_digest", "runtime-variables", "used_by", "NF-VAR-020", "NF-VAR-021", "NF-VAR-022",
        "variable_drift", "确认", "未跑", "屏幕阅读器", "今天", "[RESOLVED]", "[UNRESOLVED]", "[UNVERIFIED]",
        "NF-VAR-005", "NF-VAR-006",
    ):
        assert anchor in combined, f"VariablesPage 缺旧契约锚点 {anchor}"


def test_variables_page_keeps_handlers_controls_and_v6_44_anchors() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    for handler in ("OnPageKeyDown", "OnAtKeyDown", "OnReasonKeyDown", "OnResolve", "OnFreeze",
                    "OnRefresh", "OnShow", "OnList", "OnUsage", "OnAudit", "OnBack"):
        assert handler in xaml, f"VariablesPage.xaml 缺事件 {handler}"
        assert handler in (page + "\n" + _read(PAGE_BACK)), f"VariablesPage 缺处理器 {handler}"
    for control in (
        "BackButton", "RootText", "VarsBox", "AtBox", "ResolveButton", "FreezeButton", "RefreshButton",
        "ManifestText", "DigestText", "VariablesList", "IdBox", "RunDirBox", "ShowButton", "ListButton",
        "UsageButton", "AuditButton", "UsageText", "AuditText", "WriteConfirmCheck", "ReasonBox",
        "StatusText", "ErrorText",
    ):
        assert control in xaml, f"VariablesPage.xaml 缺控件 {control}"
    for method in ("ClearDisplay", "ShowManifest", "OnResolve", "OnShow", "OnList", "OnUsage",
                   "OnAudit", "CheckWriteGate", "ShowReceipt", "OnFreeze", "OnRefresh"):
        assert method in page, f"VariablesPage 缺旧方法锚点 {method}"
    for anchor in ("VirtualKey.Escape", "VirtualKey.Enter", "NF-VAR-005", "NF-VAR-006", "NF-VAR-020"):
        assert anchor in page, f"VariablesPage 缺 v6_44 静态锚点 {anchor}"
    # v6_44 的静态锚点（conftest 会把页面里的 _svc. 换成 AppServices.）。
    for anchor in (
        "AppServices.Variables.Resolve", "AppServices.Variables.Show", "AppServices.Variables.List",
        "AppServices.Variables.Usage", "AppServices.Variables.Audit", "AppServices.Variables.Freeze",
        "AppServices.Variables.Refresh",
    ):
        assert anchor.replace("AppServices.", "_svc.") in page, f"v6_44 静态锚点丢失 {anchor}"
    assert "OnBack" in xaml and "OnBack" in _read(PAGE_BACK), "VariablesPage 返回处理器/绑定丢失"


def test_variables_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "VariablesViewTests.Run(Check)" in program
    tests = _read(TESTS / "VariablesViewTests.cs")
    for needle in (
        "VariablesViewParser.Manifest", "VariablesViewParser.Listing", "VariablesViewParser.Usage",
        "VariablesViewParser.Audit", "VariablesViewParser.Receipt",
        "VariablesPageText.Manifest", "VariablesPageText.Digest", "VariablesPageText.ResolveStatus",
        "VariablesPageText.Listing", "VariablesPageText.Usage", "VariablesPageText.Audit",
        "VariablesPageText.Receipt", "VariablesPageText.UsedByText",
        "VariablesPageViewModel", "AcceptManifest", "ClearCurrent",
        "used_by", "[RESOLVED] 已定位", "[UNRESOLVED] 未找到", "[UNVERIFIED] 未核验", "（无定位符）",
        "not_checked", "changed=false",
    ):
        assert needle in tests, f"VariablesViewTests 未覆盖 {needle}"


def test_variables_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    text = _read(DOMAIN / "VariablesText.cs")
    keys = set(UX_REF.findall(page)) | set(UX_REF.findall(text))
    assert len(keys) >= 37, f"Variables UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"Variables 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Variables 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Variables_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_Variables_NfVar005ConfirmRequiredError")' in page
    assert 'UxText.Get("UxCode_Variables_NfVar006ReasonRequiredError")' in page
    assert 'CoreUxText.Format("UxCode_Variables_ManifestHeaderFormat"' in text
    assert 'CoreUxText.Get("UxCode_Variables_UsageStateUnverified")' in text
    for src in (page, text):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "运行时变量服务未就绪" not in page
    assert "运行时变量清单 " not in text and "变量使用审计：" not in text
