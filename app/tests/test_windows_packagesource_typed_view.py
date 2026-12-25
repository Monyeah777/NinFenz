"""A-02：PackageSourcePage 接入 typed PackageSourcePageViewModel / PackageSourceViewParser 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. PackageSourcePage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/GetValue</System.Text.Json）。
2. 读/展示/操作路径全部经 Domain/PackageSource 的 typed view / parser / view model（列表/详情/验签/写操作/审计）。
3. XAML 控件名 / 事件 / 旧文案 / 服务调用锚点保持不变。
4. core 测试接线存在。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "PackageSource"
PAGE = SRC / "NFStudio.App" / "Pages" / "PackageSourcePage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "PackageSourcePage.xaml"
PAGE_BACK = SRC / "NFStudio.App" / "Pages" / "PageBack.g.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def test_package_source_domain_files_exist() -> None:
    for name in (
        "PackageSourceViews.cs",
        "PackageSourceText.cs",
        "PackageSourceViewParser.cs",
        "PackageSourcePageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 PackageSource typed 领域文件 {name}"


def test_package_source_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"PackageSourcePage.xaml.cs 仍含 {forbidden}"
    # 旧的本地 JSON 解析 helper 不应回潮。
    assert ".ToJsonString(" not in page
    assert "JsonSerializer" not in page
    assert "JsonDocument" not in page
    assert "JsonElement" not in page


def test_package_source_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "PackageSourcePageViewModel",
        "PackageSourceViewParser.Operation",
        "PackageSourceCall<PackageSourceDetailView>",
        "PackageSourceSignature?",
        "view.Source",
        "d.Package",
        "v.Checks",
        "o.Audit",
        ".SourceList(",
        ".Installed(",
        ".SourceShow(",
        ".Show(",
        ".Verify(",
        ".Install(",
        ".Upgrade(",
        ".Uninstall(",
        ".Audit(",
    ):
        assert needle in page, f"PackageSourcePage 未接 typed view model：{needle}"
    # 页面仍经 ServiceGraph 快照取 PackageSourceService（V6 页级行为锚点），每个 click handler 内真实调用 .
    assert page.count("_svc.PackageSources!") >= 8, "Click handler 内 _svc.PackageSources 真实锚点缺失"
    assert "_svc.PackageSources?.Root" in page

    vm = _read(DOMAIN / "PackageSourcePageViewModel.cs")
    for method in (
        "SourceList(", "Installed(", "SourceShow(", "Show(", "Verify(",
        "Install(", "Upgrade(", "Uninstall(", "Audit(",
    ):
        assert "public PackageSourceCall<" in vm and method in vm, f"PackageSourcePageViewModel 缺方法 {method}"
    for call in (
        "_service.SourceList(source, trustRoot)",
        "_service.Installed(source, trustRoot)",
        "_service.SourceShow(source, id, version, trustRoot)",
        "_service.Show(id, version, trustRoot)",
        "_service.Verify(id, version, source, trustRoot)",
        "_service.Install(source, id, version, trustRoot, confirm)",
        "_service.Upgrade(id, source, version, trustRoot, confirm)",
        "_service.Uninstall(id, version, confirm, ackDependents)",
        "_service.Audit()",
    ):
        assert call in vm, f"ViewModel 未保留旧服务调用：{call}"
    assert "CoreResponse" in vm and "PackageSourceService" in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_package_source_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/PackageSource 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        for forbidden in (r"\bJsonObject\b", r"\bJsonNode\b", r"\bJsonArray\b", r"\bJsonValue\b", r"GetValue<"):
            assert not re.search(forbidden, text), f"{name} 不应使用 JSON 节点类型 {forbidden}"
    views = texts["PackageSourceViews.cs"]
    for name in (
        "PackageSourceSignature", "PackageSourceRef", "PackageSourceInvalidEntry",
        "PackageSourcePackageItem", "PackageSourceListView", "PackageSourceInstalledItem",
        "PackageSourceUpgradeItem", "PackageSourceInstalledListView", "PackageSourceManifest",
        "PackageSourceFile", "PackageSourceIssue", "PackageSourceRecord",
        "PackageSourceDetailView", "PackageSourceVerifyChecks", "PackageSourceVerifyView",
        "PackageSourceLockAdvisory", "PackageSourceOperationRecord", "PackageSourceRemoved",
        "PackageSourceAuditEvent", "PackageSourceOperationView", "PackageSourceAuditListView",
    ):
        assert name in views, f"PackageSourceViews 缺 typed view {name}"
    text_helpers = texts["PackageSourceText.cs"]
    for name in ("NodeText(", "Str(", "Obj(", "ObjectItems(", "ArrayCount(", "StrictBool(", "StringValue(", "RawOr("):
        assert name in text_helpers, f"PackageSourceText 缺旧语义 helper {name}"
    parser = texts["PackageSourceViewParser.cs"]
    for name in ("SourceList(", "InstalledList(", "SourceShow(", "Show(", "Verify(", "Operation(", "Audit("):
        assert name in parser, f"PackageSourceViewParser 缺入口 {name}"
    assert "JsonDocument.Parse" in parser and "response.Result?.ToJsonString()" in parser
    assert "ValueKind != JsonValueKind.Object" in parser


def test_package_source_page_keeps_handlers_and_old_copy_anchors() -> None:
    page = _read(PAGE) + "\n" + _read(PAGE_BACK)
    own = _read(PAGE)
    xaml = _read(XAML)
    for handler in (
        "OnBack", "OnSourceSelected", "OnInstalledSelected", "OnUpgradeSelected",
        "OnSourceKeyDown", "OnInstalledKeyDown", "OnListSource", "OnListInstalled",
        "OnShow", "OnVerify", "OnInstall", "OnUpgrade", "OnUninstall", "OnAudit",
    ):
        assert handler in xaml, f"PackageSourcePage.xaml 缺事件 {handler}"
        assert handler in page, f"PackageSourcePage 缺处理器 {handler}"
    for control in (
        "SourceBox", "TrustBox", "ListSourceButton", "ListInstalledButton", "ShowButton",
        "VerifyButton", "InstallButton", "UpgradeButton", "UninstallButton", "AuditButton",
        "SourceList", "InstalledList", "UpgradesList", "IdBox", "VersionBox", "ConfirmCheck",
        "AckDependentsCheck", "DetailText", "SignatureText", "StatusText", "ErrorText",
        "VerifyResultText", "OperationResultText", "DependentsText", "AuditList", "AvailableText",
        "RootText", "LinksText", "OfflineText",
    ):
        assert control in xaml, f"PackageSourcePage.xaml 缺控件 {control}"
    for anchor in (
        "OnBack", "ConfirmOk", "ApplyOperation", "ShortDigest", "SourceArg", "FillIdVersion",
        "signature=", "signer=", "fingerprint=", "trust_root_digest=", "valid=", "installable=",
        "verdict=", "lock_advisory", "local_repo", "event_digest=", "record:", "removed:",
        "warn ", "audit event_digest=", "依赖者：无", "依赖者（未删/未回滚）：",
        "未找到包（", "signature=unknown（未找到）", "可用升级：0", "验签复核 target=",
        "验签完成：", "列源失败：", "列已装失败：", "看详情失败：", "操作失败：",
        "写操作失败（未留半成品）：", "审计失败：", "写操作完成：", "审计事件 count=",
        "离线包源就绪：", "数据根：", "(未就绪)", "NF-PKG-010", "写操作需显式确认：",
        "未确认：没有写入任何内容", "只写本地安装库", "旧单旧锁不变", "不自动安装",
        "读屏", "不只颜色", "AutomationProperties", "LiveSetting",
    ):
        assert anchor in own or anchor in page or anchor in xaml, f"PackageSourcePage 缺旧文案/行为锚点 {anchor}"
    for old_copy in (
        "以下全部只读本地源（folder/zip/installed）；不访问网络、不调用 URL。",
        "离线包源服务未就绪：",
        "· 旧单与旧锁不变；新版本只在新装/显式换锁后使用（nf lock change）",
        "（只写本地安装库；源与其它已装包未动，旧单旧锁不变）",
        "（每条 event_digest 可复算：源路径/摘要/签名者/前后状态/by/at）",
    ):
        assert old_copy in own, f"PackageSourcePage 缺旧文案 {old_copy}"


def test_package_source_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "PackageSourceViewTests.Run(Check)" in program
    tests = _read(TESTS / "PackageSourceViewTests.cs")
    for needle in (
        "PackageSourceText.Str", "PackageSourceText.StrictBool", "PackageSourceText.StringValue",
        "PackageSourceText.RawOr", "PackageSourceViewParser.SourceList",
        "PackageSourceViewParser.InstalledList", "PackageSourceViewParser.SourceShow",
        "PackageSourceViewParser.Show", "PackageSourceViewParser.Verify",
        "PackageSourceViewParser.Operation", "PackageSourceViewParser.Audit",
        "PackageSourcePageViewModel", "PackageSourceCall<",
    ):
        assert needle in tests, f"PackageSourceViewTests 未覆盖 {needle}"
