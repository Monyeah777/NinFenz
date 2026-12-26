"""A-02：ProtectionLockPage 接入 typed Domain/ProtectionLock 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. ProtectionLockPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示路径全部经 Domain/ProtectionLock 的 typed view / parser / view model；五个服务调用仍在页面。
3. XAML 控件名/事件/旧文案锚点保持不变，v6_61 静态锚点仍在。
4. Domain/ProtectionLock 不依赖 UI；旧节点类型只允许出现在 ProtectionLockPayloads.cs 请求边界。
5. Core 测试已接线，typed view/parser/payload/文案/VM 均有单测。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "ProtectionLock"
PAGE = SRC / "NFStudio.App" / "Pages" / "ProtectionLockPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ProtectionLockPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "ProtectionLockService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"

DOMAIN_FILES = (
    "ProtectionLockViews.cs",
    "ProtectionLockJson.cs",
    "ProtectionLockViewParser.cs",
    "ProtectionLockText.cs",
    "ProtectionLockPayloads.cs",
    "ProtectionLockPageViewModel.cs",
)
JSON_NODE_FILES = tuple(n for n in DOMAIN_FILES if n != "ProtectionLockPayloads.cs")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _zh_resw() -> dict[str, str]:
    tree = ET.parse(SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def _zh_protectionlock() -> str:
    # I-02：旧中文文案已迁入 zh-CN resw；锚点改读真实资源值（不放松断言）。
    return "\n".join(v for k, v in _zh_resw().items() if k.startswith("UxCode_ProtectionLock_"))


def test_protectionlock_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 ProtectionLock typed 领域文件 {name}"


def test_protectionlock_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "JsonSerializer"):
        assert forbidden not in page, f"ProtectionLockPage.xaml.cs 仍含 {forbidden}"
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page
    # 旧页的服务未就绪分支保留（Ensure + ErrorText）。
    assert page.count("_svc.Ensure()") == 5


def test_protectionlock_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.ProtectionLock;",
        "ProtectionLockPageViewModel",
        "ProtectionLockViewParser.",
        "ProtectionLockPageText.",
        "ProtectionLockPayloads.",
        "_vm",
        "AcceptList(",
        "_vm.Clear(",
        "IdAt(",
    ):
        assert needle in page, f"ProtectionLockPage 未接 typed view model：{needle}"

    for call in (
        "ProtectionLockViewParser.Listing(",
        "ProtectionLockViewParser.Show(",
        "ProtectionLockViewParser.Created(",
        "ProtectionLockViewParser.Released(",
        "ProtectionLockViewParser.Checked(",
        "ProtectionLockPageText.LockItem(",
        "ProtectionLockPageText.ListStatus(",
        "ProtectionLockPageText.Show(",
        "ProtectionLockPageText.CreateStatus(",
        "ProtectionLockPageText.ReleaseStatus(",
        "ProtectionLockPageText.CheckStatus(",
        "ProtectionLockPayloads.Target(",
        "ProtectionLockPayloads.Changes(",
    ):
        assert call in page, f"ProtectionLockPage 未走 typed 解析/文案/请求边界：{call}"

    # 同一 ProtectionLockService 的五个调用仍在页面（v6_61 经 ProtectionLockService 走同一核心 op）。
    for service_call in (
        "_svc.ProtectionLocks.Require().List(",
        "_svc.ProtectionLocks.Require().Show(",
        "_svc.ProtectionLocks.Require().Create(",
        "_svc.ProtectionLocks.Require().Release(",
        "_svc.ProtectionLocks.Require().CheckChange(",
    ):
        assert service_call in page, f"ProtectionLockPage 未保留同一 ProtectionLockService 调用：{service_call}"
    assert "_svc.ProtectionLocks.Require().Create(target, DigestBox.Text, ByBox.Text ?? \"\", ByNameBox.Text, RoleBox.Text ?? \"\", ReasonBox.Text ?? \"\", ConfirmCheck.IsChecked == true)" in page, "Create 的旧入参顺序/确认语义丢失"
    assert "_svc.ProtectionLocks.Require().CheckChange(changes)" in page, "CheckChange 仍经 typed changes payload"
    assert "ProtectionLockPayloads.Changes((ChangePathBox.Text ?? \"\").Trim(), BeforeBox.Text ?? \"\", AfterBox.Text ?? \"\")" in page, "check-change 请求构造丢失 Trim/原文语义"

    vm = _read(DOMAIN / "ProtectionLockPageViewModel.cs")
    assert "public sealed class ProtectionLockPageViewModel" in vm
    assert "public IReadOnlyList<string> LockIds" in vm
    for method in ("Clear(", "AcceptList(", "IdAt("):
        assert method in vm, f"ProtectionLockPageViewModel 缺方法 {method}"
    assert "ProtectionLockService" not in vm
    assert "Microsoft.UI.Xaml" not in vm


def test_protectionlock_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"

    for name in JSON_NODE_FILES:
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", texts[name]), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"

    payload = texts["ProtectionLockPayloads.cs"]
    assert "System.Text.Json.Nodes" in payload
    assert "new JsonObject" in payload and "public JsonArray Value" in payload
    assert "implicit operator JsonObject" in payload
    assert "implicit operator JsonArray" in payload
    assert "int.TryParse" in payload, "BuildTarget 的 block 起止行 int 语义丢失"
    assert "JsonNode" not in re.sub(r"\bJsonObject\b", "", re.sub(r"\bJsonNodeOptions\b", "", payload))

    views = texts["ProtectionLockViews.cs"]
    for name in (
        "ProtectionLockTargetView", "ProtectionLockPrincipalView", "ProtectionLockRecordView",
        "ProtectionLockRowView", "ProtectionLockInvalidView", "ProtectionLockListView",
        "ProtectionLockShowView", "ProtectionLockCreateView", "ProtectionLockReleaseView",
        "ProtectionLockViolationView", "ProtectionLockCheckView",
    ):
        assert name in views, f"ProtectionLockViews 缺 typed view {name}"

    parser = texts["ProtectionLockViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Listing(", "Show(", "Created(", "Released(", "Checked("):
        assert method in parser, f"ProtectionLockViewParser 缺 {method}"
    assert "class ProtectionLockViewParser" in parser
    assert "class ProtectionLockPageText" in texts["ProtectionLockText.cs"]

    helper = texts["ProtectionLockJson.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper
    assert "ValueKind == JsonValueKind.True" in helper, "旧页严格布尔（仅 JSON true）语义丢失"
    assert "OrdinalIgnoreCase" not in helper, "blocked/stale 不得走兼容字符串 true 的 Truth 语义"


def test_protectionlock_text_copy_anchors() -> None:
    text = _read(DOMAIN / "ProtectionLockText.cs")
    zh = _zh_protectionlock()
    text_copy = text + "\n" + zh
    for anchor in (
        "保护锁 total=", " count=", " active=", " released=", " invalid=",
        " · INVALID ", " · STALE(锁外已改)", " · 已释放 by ", " 原因:", " · 原因:", " · 锁定人:",
        " pointer=", " lines=", " selector=", " · ",
        "锁 ", " status=", " stale=", " digest=", " current=", " reason=", " locked_by=",
        " released_by=", " release_reason=", " previous_lock_digests=",
        "create lock_id=", " already=", " changed=", " record_path=", " lock_digest=",
        "release lock_id=", " released_at=", " 记录保留:",
        "[BLOCKED ", "] 锁 ", " · 路径:", " · 修复:",
        "blocked", "allow", " · decision=", " · changes_checked=", " · active_locks=",
        "field", "block", "slot",
    ):
        assert anchor in text_copy, f"ProtectionLockText 缺旧文案锚点 {anchor!r}"

    page = _read(PAGE)
    page_copy = page + "\n" + zh
    for anchor in (
        "保护锁详情：", "保护锁创建结果：", "保护锁释放结果（留痕）：", "写前检查结果：",
        "错误与修复提示：",
        "帮助已切换：锁定后要改受保护内容必须先具名 release 并填原因；尝试写入会被公共 guard 阻塞零写并给出锁 id/原因/路径/fix",
        "数据根：", "(未就绪)",
        " · list/show/digest/check-change 只读零写；create/release 写 op（fs_write + capability edit + consent + confirm + 非空 reason + 具名人类 by）",
        " · active 锁在 candidate accept / ai-action apply / projection reproject 等写入前由公共 guard 拦截 → 阻塞零写并给锁 id/原因/路径/fix",
        "A-02：读/展示路径经 Domain/ProtectionLock 的 typed view + ProtectionLockViewParser + ProtectionLockPageViewModel；页面不碰 JSON 节点。",
    ):
        assert anchor in page_copy, f"ProtectionLockPage 缺旧文案/行为锚点 {anchor}"

    combined = page + "\n" + _read(XAML) + "\n" + text + "\n" + _read(SERVICE)
    for anchor in (
        "AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground",
        "protection-lock", "NF-PL-", "released_by", "previous_lock_digests", "blocked", "fix", "stale",
        "selector", "NF-PL-030", "NF-PL-020", "NF-PL-021", "NF-PL-009", "NF-PL-003",
        "protection-lock-list", "protection-lock-create", "protection-lock-release", "protection-lock-check-change",
        "未跑", "读屏",
    ):
        assert anchor in combined, f"ProtectionLockPage 缺旧契约锚点 {anchor}"


def test_protectionlock_page_keeps_handlers_controls_and_v6_61_anchors() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    for handler in ("OnPageKeyDown", "OnHelp", "OnList", "OnLockSelected", "OnShow", "OnCreate", "OnRelease", "OnCheck"):
        assert handler in xaml, f"ProtectionLockPage.xaml 缺事件 {handler}"
        assert handler in page, f"ProtectionLockPage 缺处理器 {handler}"
    for control in (
        "BackButton", "HelpButton", "RootText", "HelpText", "FilterStatusBox", "FilterKindBox", "FilterPathBox",
        "ListButton", "LocksList", "StatusText", "KindBox", "PathBox", "PointerBox", "LineStartBox", "LineEndBox",
        "CollectionBox", "SelectorIdBox", "DigestBox", "ByBox", "ByNameBox", "RoleBox", "ReasonBox", "ConfirmCheck",
        "CreateButton", "IdBox", "ShowButton", "ReleaseByBox", "ReleaseByNameBox", "ReleaseRoleBox",
        "ReleaseReasonBox", "ReleaseButton", "ChangePathBox", "CheckButton", "BeforeBox", "AfterBox",
        "BlockText", "ResultText", "ErrorText",
    ):
        assert control in xaml, f"ProtectionLockPage.xaml 缺控件 {control}"
    for method in ("OnPageKeyDown", "OnHelp", "ShowError", "OnList", "OnLockSelected", "OnShow", "OnCreate",
                   "OnRelease", "OnCheck"):
        assert method in page, f"ProtectionLockPage 缺旧方法锚点 {method}"
    for anchor in ("VirtualKey.Escape", "AutomationProperties.SetName", "Frame.CanGoBack", "ErrorText.Text",
                   "ConfirmCheck.IsChecked == true", "ReleaseByNameBox.Text", "ByNameBox.Text", "DigestBox.Text"):
        assert anchor in page, f"ProtectionLockPage 缺旧行为锚点 {anchor}"
    for anchor in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "TabIndex="):
        assert anchor in xaml, f"ProtectionLockPage.xaml 缺无障碍锚点 {anchor}"
    # 旧页 BuildTarget 的组值逻辑迁到 Domain payload 边界，不在页面。
    assert "BuildTarget" not in page
    payload = _read(DOMAIN / "ProtectionLockPayloads.cs")
    for anchor in ("_kind == \"field\"", "_kind == \"block\"", "_kind == \"slot\"", "[\"selector\"]", "int.TryParse",
                   "_lineStart.Trim()", "_lineEnd.Trim()", "_pointer.Trim()", "_collection.Trim()", "_selectorId.Trim()"):
        assert anchor in payload, f"ProtectionLockPayloads 缺旧 BuildTarget 锚点 {anchor}"


def test_protectionlock_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ProtectionLockViewTests.Run(Check)" in program
    tests = _read(TESTS / "ProtectionLockViewTests.cs")
    for needle in (
        "ProtectionLockViewParser.Listing", "ProtectionLockViewParser.Show", "ProtectionLockViewParser.Created",
        "ProtectionLockViewParser.Released", "ProtectionLockViewParser.Checked",
        "ProtectionLockPageText.LockItem", "ProtectionLockPageText.ListStatus", "ProtectionLockPageText.Show",
        "ProtectionLockPageText.CreateStatus", "ProtectionLockPageText.ReleaseStatus", "ProtectionLockPageText.CheckStatus",
        "ProtectionLockPayloads.Target", "ProtectionLockPayloads.Changes",
        "ProtectionLockPageViewModel", "AcceptList", "Clear", "IdAt",
        "STALE(锁外已改)", "已释放 by ", "previous_lock_digests=", "[BLOCKED ", "记录保留:",
        "strict bool only JSON true", "\"true\"", "selector", "line_start", "line_end", "int",
        "implicit conversion", "fresh value", "non-array shapes empty",
    ):
        assert needle in tests, f"ProtectionLockViewTests 未覆盖 {needle}"
