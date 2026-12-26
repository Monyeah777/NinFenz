"""A-02：InputLockPage 接入 typed Domain/InputLock 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. InputLockPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / JsonElement / JsonDocument / GetValue< / ToJsonString / Parse）。
2. 构建/显示/保存/复核/比较路径全部经 Domain/InputLock 的 typed view / parser / view model；
   五个 InputLockService 调用仍在页面，入参形态与旧页一致。
3. XAML 控件名/事件/旧文案锚点保持不变，v6_38 静态锚点仍在。
4. Domain/InputLock 不依赖 UI；旧节点类型只允许出现在 InputLockDocuments.cs 文档句柄边界。
5. Core 测试已接线，typed view/parser/document/text/VM 均有单测。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "InputLock"
PAGE = SRC / "NFStudio.App" / "Pages" / "InputLockPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "InputLockPage.xaml"
SERVICE = SRC / "NFStudio.App.Core" / "InputLockService.cs"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
STATE_PAGE = SRC / "NFStudio.App" / "Pages" / "InputLockPage.States.cs"
DOMAIN_TEXT = DOMAIN / "InputLockText.cs"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')

DOMAIN_FILES = (
    "InputLockViews.cs",
    "InputLockJson.cs",
    "InputLockViewParser.cs",
    "InputLockText.cs",
    "InputLockDocuments.cs",
    "InputLockPageViewModel.cs",
)
JSON_NODE_FILES = tuple(n for n in DOMAIN_FILES if n != "InputLockDocuments.cs")


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 替换 _svc.；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """I-02 G1：旧中文锚点改从 zh-CN resw 读回（格式模板的转义花括号还原为字面花括号）。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 InputLock 引用的 key: {missing}"
    return "\n".join(resw[key].replace("{{", "{").replace("}}", "}") for key in keys)


def test_inputlock_domain_files_exist() -> None:
    for name in DOMAIN_FILES:
        assert (DOMAIN / name).is_file(), f"缺少 A-02 InputLock typed 领域文件 {name}"


def test_inputlock_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<",
                      "JsonElement", "JsonDocument", "JsonSerializer"):
        assert forbidden not in page, f"InputLockPage.xaml.cs 仍含 {forbidden}"
    for forbidden in ("Truth(", ".ToJsonString(", ".DeepClone(", "JsonNode.Parse(", " as JsonObject", " as JsonArray",
                      "File.ReadAllText(", "PageUi.S(", "_lock"):
        assert forbidden not in page, f"InputLockPage.xaml.cs 仍含旧边 {forbidden}"
    assert "using System.Text.Json" not in page
    assert "using System.IO;" not in page, "锁文件读取已迁到 Domain 文档边界，页面不再做文件 IO"
    # 旧页的服务未就绪分支保留（旧 _lock 检查改为 typed VM/Document）。
    assert page.count("_svc.InputLocks is null") == 5
    assert page.count("_vm.Current") == 2
    assert page.count("if (snapshot is null)") == 2, "OnSave/OnVerify 的旧 _lock 空态分支改用 typed VM 当前快照"


def test_inputlock_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.InputLock;",
        "InputLockPageViewModel",
        "InputLockViewParser.",
        "InputLockPageText.",
        "InputLockDocument.LoadFile(",
        "_vm",
        "AcceptLock(",
        "_vm.Clear(",
        "snapshot.View",
        "snapshot.Document",
    ):
        assert needle in page, f"InputLockPage 未接 typed view model：{needle}"

    for call in (
        "InputLockViewParser.Lock(",
        "InputLockViewParser.Saved(",
        "InputLockViewParser.Verified(",
        "InputLockViewParser.Diff(",
        "InputLockPageText.LockHeader(",
        "InputLockPageText.EntryLines(",
        "InputLockPageText.SaveStatus(",
        "InputLockPageText.VerifyReport(",
        "InputLockPageText.DiffSummary(",
        "InputLockPageText.DiffChangeLines(",
    ):
        assert call in page, f"InputLockPage 未走 typed 解析/文案边界：{call}"

    # 同一 InputLockService 的五个调用仍在页面（v6_38 经 InputLockService 走同一核心 op）。
    for service_call in (
        "_svc.InputLocks.Build(oid)",
        "_svc.InputLocks.Show(oid)",
        "_svc.InputLocks.Save(snapshot.Document, confirm, reason)",
        "_svc.InputLocks.Verify(snapshot.Document)",
        "_svc.InputLocks.Diff(fromLock, toLock)",
    ):
        assert service_call in page, f"InputLockPage 未保留同一 InputLockService 调用：{service_call}"
    assert "var confirm = SaveConfirmCheck.IsChecked == true;" in page, "保存确认语义丢失"
    assert "var reason = (SaveReasonBox.Text ?? \"\").Trim();" in page, "保存原因 Trim 语义丢失"
    assert "InputLockDocument? fromLock, toLock;" in page, "diff 两份锁的 typed 句柄声明丢失"
    assert "var res = _svc.InputLocks.Save(snapshot.Document, confirm, reason);" in page

    vm = _read(DOMAIN / "InputLockPageViewModel.cs")
    assert "public sealed class InputLockPageViewModel" in vm
    assert "public InputLockSnapshot? Current" in vm
    assert "public bool HasLock" in vm
    for method in ("AcceptLock(", "Clear("):
        assert method in vm, f"InputLockPageViewModel 缺方法 {method}"
    for forbidden in ("InputLockService", "Microsoft.UI.Xaml", "JsonObject", "JsonNode", "System.Text.Json"):
        assert forbidden not in vm, f"InputLockPageViewModel 不应依赖 {forbidden}"


def test_inputlock_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {name: _read(DOMAIN / name) for name in DOMAIN_FILES}
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"
        assert "Microsoft.UI" not in text, f"{name} 应是 UI-free 的 Core domain"

    for name in JSON_NODE_FILES:
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", texts[name]), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"
        assert "System.Text.Json.Nodes" not in texts[name], f"{name} 不应引用旧节点命名空间"

    docs = texts["InputLockDocuments.cs"]
    assert "System.Text.Json.Nodes" in docs
    assert "JsonNode.Parse(File.ReadAllText(p)) as JsonObject" in docs, "LoadLockFile 的旧解析语义丢失"
    assert "public static implicit operator JsonObject(InputLockDocument document)" in docs, "缺到 JsonObject 的隐式转换"
    assert "response.Result is JsonObject document ? new InputLockDocument(document) : null" in docs, "From 必须只接受对象结果并沿用同一对象"
    assert "Directory.Exists(p)" in docs and "Path.Combine(p, \"input-lock.json\")" in docs and "File.Exists(p)" in docs, "旧 LoadLockFile 的目录/存在性语义丢失"
    assert "new JsonObject" not in docs, "边界只原样持有/解析文档，不构造业务 JSON"
    assert "Where(" not in docs and "Remove(" not in docs, "边界不得改写核心返回对象"

    views = texts["InputLockViews.cs"]
    for name in (
        "InputLockSummaryView", "InputLockEntryView", "InputLockView", "InputLockIssueView",
        "InputLockVerifyView", "InputLockSavedView", "InputLockDiffSummaryView",
        "InputLockDiffChangeView", "InputLockDiffView", "InputLockSnapshot",
    ):
        assert name in views, f"InputLockViews 缺 typed view {name}"
    assert "InputLockDocument Document" in views, "快照需持有原始锁文档句柄供保存/复核回传"

    parser = texts["InputLockViewParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in ("Lock(", "Verified(", "Saved(", "Diff(", "ParseLock(", "ParseEntry(", "ParseIssue(", "ParseChange("):
        assert method in parser, f"InputLockViewParser 缺 {method}"
    assert "class InputLockViewParser" in parser
    assert "class InputLockPageText" in texts["InputLockText.cs"]

    helper = texts["InputLockJson.cs"]
    assert "System.Text.Json" in helper and "JsonElement" in helper
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper
    assert "ValueKind == JsonValueKind.True" in helper, "旧页严格布尔（仅 JSON true）语义丢失"
    assert "OrdinalIgnoreCase" not in helper, "ok 不得走兼容字符串 true 的 Truth 语义"
    assert "CompactArray" in helper and "JsonValueKind.Array" in helper, "changed_fields 只在数组时输出紧凑 JSON"
    assert "ObjectItems" in helper, "entries/issues/changes 的旧 is JsonObject 过滤丢失"


def test_inputlock_text_copy_anchors() -> None:
    text_src = _read(DOMAIN_TEXT)
    text = text_src + "\n" + _zh_copy(text_src)  # I-02 G1：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "输入指纹锁 ", " · lock_digest=", " · order=", "@r", " · inputs=", " with_digest=", " bytes_total=",
        "\"] slot=\"", " uri=", " digest=", " bytes=", " source=", " dataset_digest=",
        "已保存输入指纹锁：lock_path=", " head=", " already=", " by=", " reason=",
        "ok=", " verdict=", " schema_ok=", " normalized=", " digest_match=", " id_match=",
        " content_checked=", " entries_checked=", "lock_digest=", " computed_digest=", " · 修复：",
        "summary total=", " added=", " removed=", " changed=", " equal=", " · diff_digest=",
        " old_digest=", "B) → new_digest=", " changed_fields=", "CHANGED", "ToUpperInvariant",
        "IsNullOrEmpty(entry.DatasetDigest)",
    ):
        assert anchor in text, f"InputLockText 缺旧文案锚点 {anchor!r}"

    page_src = _read(PAGE)
    page = page_src + "\n" + _zh_copy(page_src)  # I-02 G1：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "输入指纹锁", "input-lock-build", "input-lock-show", "input-lock-verify", "input-lock-diff", "input-lock-save",
        "数据根：", "(未就绪)", "不自动填 digest；保存写入 input-locks/<order>/",
        "[NF-FPR-014] 需要生产单 id（po_...）；修复：先在订单页建单并绑定真实输入",
        "未构建：缺订单 id",
        "构建失败：输入缺失、内容不符或文件缺失；不会自动补全输入",
        "已构建输入指纹锁（只读）：已校验每个输入槽位的实际内容，可继续复核或比较",
        "[NF-FPR-014] 需要生产单 id 才能显示已保存/最新 run 的锁",
        "未显示：缺订单 id",
        "没有可显示的已保存输入指纹锁，请先构建或保存一份",
        "已显示已保存 head / 最新 run 的输入指纹锁（只读）",
        "[NF-FPR-016] 先构建或显示出输入指纹锁再保存",
        "未保存：没有当前锁",
        "保存被拒绝或失败：请勾选确认并填写非空原因；未写入任何内容",
        "[NF-FPR-016] 先构建或显示出输入指纹锁再复核",
        "未复核：没有当前锁",
        "复核失败（核心直接报错）",
        "输入指纹锁复核通过（ok=true；给 root 时已逐条现场重算实际内容）",
        "[NF-FPR-020] 输入指纹锁复核失败/被改：看 issues 的 code/path/message/fix；不得把失败当通过",
        "输入指纹锁复核失败（被改/过期/内容不符）",
        "[NF-FPR-016] 读取输入指纹锁文件失败：",
        " · 修复：给 run 目录（含 input-lock.json）或 nf-input-fingerprint-lock/1 JSON 文件",
        "[NF-FPR-023] 找不到旧/新输入指纹锁文件；修复：给两次 run 目录或两份锁 JSON 文件",
        "未比较：缺一份锁",
        "diff 失败（坏锁/被改锁不能拿来比较）",
        "已比较两份输入指纹锁：按槽位对比了新增、删除与变化",
        "NF-FPR-030", "未跑", "A-02：读/展示/比较路径经 Domain/InputLock",
    ):
        assert anchor in page, f"InputLockPage 缺旧文案/行为锚点 {anchor}"

    combined = page + "\n" + _read(XAML) + "\n" + text + "\n" + _read(SERVICE)
    for anchor in (
        "AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground",
        "[ADDED]", "[REMOVED]", "[CHANGED]", "[EQUAL]", "changed_fields", "content_checked",
        "digest_match", "normalized", "lock_digest", "diff_digest", "slot", "kind", "uri", "digest",
        "bytes", "source", "NF-FPR-030", "未跑", "读屏", "缺 digest",
    ):
        assert anchor in combined, f"InputLockPage 缺旧契约锚点 {anchor}"


def test_inputlock_page_keeps_handlers_controls_and_v6_38_anchors() -> None:
    page = _read(PAGE)
    xaml = _read(XAML)
    for handler in ("OnPageKeyDown", "OnOrderIdKeyDown", "OnBuild", "OnShow", "OnSave", "OnVerify", "OnDiff"):
        assert handler in xaml, f"InputLockPage.xaml 缺事件 {handler}"
        assert handler in page, f"InputLockPage 缺处理器 {handler}"
    for control in (
        "BackButton", "RootText", "OrderIdBox", "BuildButton", "ShowButton", "LockDigestText",
        "EntriesList", "EntriesEmptyState", "SaveConfirmCheck", "SaveReasonBox", "SaveButton",
        "VerifyButton", "VerifyResultText", "FromPathBox", "ToPathBox", "DiffButton",
        "DiffSummaryText", "DiffList", "DiffEmptyState", "DiffErrorState", "StatusText", "ErrorText", "ErrorState",
    ):
        assert control in xaml, f"InputLockPage.xaml 缺控件 {control}"
    for method in ("OnPageKeyDown", "OnOrderIdKeyDown", "ClearDisplay", "ShowLock", "OnBuild", "OnShow",
                   "OnSave", "OnVerify", "OnDiff", "AddLines"):
        assert method in page, f"InputLockPage 缺旧方法锚点 {method}"
    for anchor in ("VirtualKey.Escape", "VirtualKey.Enter", "Frame.CanGoBack", "ErrorText.Text", "StatusText.Text",
                   "VerifyResultText.Text", "DiffSummaryText.Text", "LockDigestText.Text", "SaveConfirmCheck.IsChecked == true",
                   "ShowInputLockFailure(Err(res))", "ShowInputLockDiffFailure(Err(res))", "ShowInputLockServiceUnavailable()",
                   "ResetStateViews()", "HideErrorViews()", "HideDiffStateViews()", "ShowEntriesEmpty()", "ShowDiffEmpty()"):
        assert anchor in page, f"InputLockPage 缺旧行为锚点 {anchor}"
    for anchor in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey=", "TabIndex="):
        assert anchor in xaml, f"InputLockPage.xaml 缺无障碍锚点 {anchor}"
    # v6_38 Q9：五个 op 名与 Studio 静态接线仍在页面/服务/XAML 三面之内。
    for op in ("input-lock-build", "input-lock-show", "input-lock-verify", "input-lock-diff", "input-lock-save"):
        assert op in page or op in xaml or op in _read(SERVICE), f"v6_38 静态锚点丢失：{op}"
    # 锁文件读取已迁到 Domain：页面不再 File/Path/Directory。
    for used in ("File.", "Directory.", "Path."):
        assert used not in page, f"InputLockPage 不应再做文件 IO：{used}"


def test_inputlock_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "NFStudio.App.Core.Tests.InputLockViewTests.Run(Check);" in program
    tests = _read(TESTS / "InputLockViewTests.cs")
    for needle in (
        "ToUpperInvariant", "InputLockViewParser.Lock", "InputLockViewParser.Verified", "InputLockViewParser.Saved", "InputLockViewParser.Diff",
        "InputLockPageText.LockHeader", "InputLockPageText.EntryLines", "InputLockPageText.SaveStatus",
        "InputLockPageText.VerifyReport", "InputLockPageText.DiffSummary", "InputLockPageText.DiffChangeLines",
        "InputLockDocument.From", "InputLockDocument.LoadFile", "InputLockDocument",
        "implicit conversion works for service argument", "keeps the exact core result object reference",
        "strict bool only JSON true", "\"true\"", "normalized", "content_checked", "digest_match",
        "dataset_digest=", "changed_fields compact array", "CHANGED", "ToUpperInvariant",
        "InputLockPageViewModel", "AcceptLock", "Clear", "HasLock",
        "invalid JSON surfaces the same exception message", "directory resolves input-lock.json",
        "non-object null", "missing file null", "entry line S semantics", "verify report text",
        "diff changed line", "diff added line", "diff removed line", "diff equal line omits changed_fields",
    ):
        assert needle in tests, f"InputLockViewTests 未覆盖 {needle}"



def test_inputlock_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    states = _read(STATE_PAGE)
    text = _read(DOMAIN_TEXT)
    keys = set(UX_REF.findall(page)) | set(UX_REF.findall(states)) | set(UX_REF.findall(text))
    assert len(keys) == 29, f"InputLock UxText key 数量异常: {len(keys)}"
    for key in sorted(keys):
        assert key in zh and key in en, f"InputLock 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"InputLock 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
        assert set(re.findall(r"\{(\d+)\}", zh[key])) == set(re.findall(r"\{(\d+)\}", en[key])), key
    assert 'UxText.Format("UxCode_InputLock_RootTextFormat"' in page
    assert 'UxText.Get("UxCode_InputLock_BuildNeedsOrderIdError")' in page
    assert 'UxText.Format("UxCode_InputLock_ReadLockFileFailedFormat"' in page
    assert 'UxText.Format("UxCode_InputLock_ServiceNotReadyFormat"' in states
    assert 'CoreUxText.Format("UxCode_InputLock_LockHeaderFormat"' in text
    assert 'CoreUxText.Format("UxCode_InputLock_SaveStatusFormat"' in text
    assert 'CoreUxText.Format("UxCode_InputLock_IssueLineFormat"' in text
    for src in (page, states, text):
        assert not [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
    assert "输入指纹锁服务未就绪" not in states
    assert "输入指纹锁 " not in text and "已保存输入指纹锁：lock_path=" not in text and " · 修复：" not in text
