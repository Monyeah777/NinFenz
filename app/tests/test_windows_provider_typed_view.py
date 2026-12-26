"""A-02：ProviderPage 接入 typed ProviderPageViewModel 的静态门（纯静态，不依赖 dotnet/Windows）。

锁四件事：
1. ProviderPage.xaml.cs 不再直接接触 JSON（System.Text.Json / JsonObject / JsonNode /
   JsonArray / JsonValue / GetValue<）。
2. 读/展示/操作路径全部经 Domain/Provider 的 typed view model（list/show/validate/
   save-card/plan/plan-from-request/save-plan/show-plan/list-plans/verify/attach-needs）。
3. XAML 控件名/事件/旧文案锚点保持不变，core 测试接线存在。
4. Domain/Provider 不依赖 UI，旧 JsonNode 节点类型不回流；旧 PageUi.S 文本语义保留在边界。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Provider"
PAGE = SRC / "NFStudio.App" / "Pages" / "ProviderPage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "ProviderPage.xaml"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
RESW_EN = SRC / "NFStudio.App" / "Strings" / "en-US" / "Resources.resw"
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


def _read(path: Path) -> str:
    # conftest 的历史兼容层会给 Pages/*.cs 的 read_text 追加 OnBack 标记；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(path: Path) -> dict[str, str]:
    return {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(path).getroot().findall("data")}


def _zh_copy(*sources: str) -> str:
    """P1-4：页面/Domain 经 UxText/CoreUxText 引用的 zh-CN 资源值；旧中文锚点改从真实 resw 读回。"""
    resw = _resw(RESW_ZH)
    keys = [key for src in sources for key in UX_REF.findall(src)]
    missing = [key for key in keys if key not in resw]
    assert not missing, f"zh-CN resw 缺少 Provider 引用的 key: {missing}"
    return "\n".join(resw[key] for key in keys)


def test_provider_domain_files_exist() -> None:
    for name in (
        "ProviderViews.cs",
        "ProviderText.cs",
        "ProviderJson.cs",
        "ProviderParser.cs",
        "ProviderPageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Provider typed 领域文件 {name}"


def test_provider_page_has_no_json_types_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"ProviderPage.xaml.cs 仍含 {forbidden}"
    assert "Newtonsoft" not in page
    assert "Truth(" not in page
    assert ".ToJsonString(" not in page
    assert "PageUi.S(" not in page
    assert "using System.Text.Json" not in page


def test_provider_page_uses_typed_view_model_for_all_paths() -> None:
    page = _read(PAGE)
    for needle in (
        "using NFStudio.App.Core.Domain.Provider;",
        "ProviderPageViewModel",
        "ProviderCardView",
        "ProviderCandidateView",
        "ProviderPlanView",
        "ProviderPlanRowView",
        "ProviderValidateView",
        "ProviderVerifyView",
        "ProviderAttachView",
        "ProviderListView",
        "ProviderText.",
        "_vm",
        "call.Value is not { } r",
        "call.Response.Error is not null",
        "Err(call.Response)",
        "_svc.Providers is null || _vm is null",
    ):
        assert needle in page, f"ProviderPage 未接 typed view model：{needle}"

    for call in (
        "_vm.List(", "_vm.Show(", "_vm.Validate(", "_vm.SaveCard(",
        "_vm.Plan(", "_vm.PlanFromRequest(", "_vm.SavePlan(", "_vm.ShowPlan(",
        "_vm.ListPlans(", "_vm.Verify(", "_vm.AttachNeeds(",
    ):
        assert call in page, f"ProviderPage 未走 typed view model 调用：{call}"

    for text in (
        "ProviderText.Card(", "ProviderText.ListLine(", "ProviderText.ListSummary(",
        "ProviderText.InvalidLine(", "ProviderText.ValidateHeader(", "ProviderText.IssueLine(",
        "ProviderText.CardSaved(", "ProviderText.PlanCounts(", "ProviderText.Chosen(",
        "ProviderText.PlanDigest(", "ProviderText.CandidateLine(", "ProviderText.MissingLine(",
        "ProviderText.PlanSaved(", "ProviderText.PlanRowLine(", "ProviderText.PlanListSummary(",
        "ProviderText.CandidateDetail(", "ProviderText.Verify(", "ProviderText.AttachSummary(",
        "ProviderText.PlanInvalidLine(",
    ):
        assert text in page, f"ProviderPage 未走 typed 文案：{text}"

    vm = _read(DOMAIN / "ProviderPageViewModel.cs")
    assert "public ProviderCall<" in vm and "CoreResponse" in vm and "ProviderService" in vm
    assert "Microsoft.UI.Xaml" not in vm
    for method in (
        "List(", "Show(", "Validate(", "SaveCard(", "Plan(", "PlanFromRequest(",
        "SavePlan(", "ShowPlan(", "ListPlans(", "Verify(", "AttachNeeds(",
    ):
        assert "public ProviderCall<" in vm and method in vm, f"ProviderPageViewModel 缺方法 {method}"
    for op in (
        "_service.List()", "_service.Show(", "_service.Validate(", "_service.SaveCard(",
        "_service.Plan(", "_service.PlanFromRequest(", "_service.SavePlan(",
        "_service.ShowPlan(", "_service.ListPlans(", "_service.Verify(", "_service.AttachNeeds(",
    ):
        assert op in vm, f"ProviderPageViewModel 未保留旧服务调用：{op}"


def test_provider_domain_is_ui_free_and_boundary_parse_is_typed() -> None:
    texts = {p.name: _read(p) for p in DOMAIN.glob("*.cs")}
    assert texts, "Domain/Provider 为空"
    for name, text in texts.items():
        assert "Microsoft.UI.Xaml" not in text, f"{name} 不应依赖 XAML"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue"):
            assert not re.search(r"\b" + forbidden + r"\b", text), f"{name} 不应直接使用旧 JSON 节点类型：{forbidden}"
        assert "GetValue<" not in text, f"{name} 不应直接使用 GetValue<"
        assert "PageUi.S(" not in text and "PageUi.Truth(" not in text, f"{name} 不应回接旧页面 JSON 助手"

    views = texts["ProviderViews.cs"]
    for name in (
        "ProviderCostView", "ProviderStatsView", "ProviderCardView", "ProviderInvalidView",
        "ProviderListView", "ProviderIssueView", "ProviderValidateView", "ProviderRequirementView",
        "ProviderCandidateView", "ProviderChosenView", "ProviderPlanView", "ProviderPlanRowView",
        "ProviderPlanListView", "ProviderVerifyView", "ProviderAttachView",
    ):
        assert name in views, f"ProviderViews 缺 typed view {name}"

    parser = texts["ProviderParser.cs"]
    assert "System.Text.Json" in parser and "JsonElement" in parser
    for method in (
        "ListProviders(", "ShowProvider(", "ValidateCard(", "SaveCard(", "Plan(",
        "SavePlan(", "ShowPlan(", "ListPlans(", "Verify(", "AttachNeeds(",
    ):
        assert method in parser, f"ProviderParser 缺 {method}"
    helper = texts["ProviderJson.cs"]
    assert "JsonSerializer.SerializeToElement" in helper, "边界未把核心结果转 typed JsonElement"
    assert "JsonSerializer.Serialize(" in helper, "缺少旧 S 语义的紧凑 JSON 文本转换"
    assert "JsonValueKind.String" in helper and "JsonValueKind.Null" in helper, "旧 S 的 null/字符串语义丢失"
    assert "TextItems(" in helper and "ArrayCount(" in helper and "HasValue(" in helper, "旧 Arr/Count/is null 语义丢失"

    domain_raw = texts["ProviderText.cs"]
    text = domain_raw + "\n" + _zh_copy(domain_raw)  # P1-4：旧中文锚点改从 zh-CN resw 读回
    for anchor in (
        "provider 能力卡 ", "provider_digest=", "  capabilities=", "  cost=", "  limits=", "  stats={",
        "provider 能力卡共 ", "· invalid=", " · list_digest=", "[INVALID] ",
        "能力卡校验 ok=", " · validate_digest=", " · source=", " · fix: ",
        "能力卡已保存：<root>/provider-cards/", " · 同 id 改卡会生成新 digest",
        "候选 ", "（LOCAL ", " / ONLINE ", "合格 eligible=", " · routable=", " · blocked=",
        "chosen = null（没有 provider 被选中；不静默 fallback；原因见缺项/无效卡：",
        "route plan ", " · plan_digest=", " · scoring=", " · catalog_digest=", " · needs_digest=",
        "  source=", "  needs=", "  summary: ", "MISSING ", " · need=", " actual=",
        "路线计划已保存：<root>/route-plans/", "路线计划 ", " 个 · invalid ",
        "复核 ok=", " · recomputed_plan_digest=", "  current_catalog_digest=", " · stale=", " · verify_digest=",
        "provider_needs 已挂接：target=", "  provider_needs=", " · already=", " · changed=",
        "  receipt_digest=", " reason=",
        "换 provider 不改 provider_needs / task 合同摘要 / recipe 做法；更新能力卡后请重新 route plan。",
    ):
        assert anchor in text, f"ProviderText 缺旧文案锚点 {anchor}"


def test_provider_page_keeps_handlers_and_old_copy_anchors() -> None:
    page_raw = _read(PAGE)
    page = page_raw + "\n" + _zh_copy(page_raw)  # P1-4：旧中文锚点从 zh-CN resw 读回
    xaml = _read(XAML)
    domain_raw = _read(DOMAIN / "ProviderText.cs")
    text = domain_raw + "\n" + _zh_copy(domain_raw)
    for handler in (
        "OnPageKeyDown", "OnProviderIdKeyDown", "OnNeedsKeyDown", "OnPlanIdKeyDown",
        "OnList", "OnProviderSelected", "OnShow", "OnValidate", "OnSaveCard",
        "OnPlan", "OnSavePlan", "OnShowPlan", "OnListPlans", "OnPlanSelected",
        "OnCandidateSelected", "OnVerify", "OnAttach", "OnClear", "OnHelp",
    ):
        assert handler in xaml, f"ProviderPage.xaml 缺事件 {handler}"
        assert handler in page, f"ProviderPage 缺处理器 {handler}"
    assert "OnBack" in xaml, "ProviderPage.xaml 缺 OnBack 事件"
    for control in (
        "RootText", "BackButton", "ProviderIdBox", "ShowButton", "ValidateButton", "ListButton",
        "ProviderList", "ProviderSummaryText", "CardSummaryText", "CardJsonBox", "SaveCardButton",
        "NeedsBox", "RequestBox", "PlanButton", "SavePlanButton", "LocalOnlineText", "ChosenText",
        "PlanDigestText", "CandidateList", "CandidateDetailText", "MissingList", "InvalidList",
        "PlanIdBox", "ShowPlanButton", "ListPlansButton", "VerifyButton", "PlanJsonBox", "PlanList",
        "VerifyText", "TaskIdBox", "RecipePathBox", "ReasonBox", "ConfirmCheck", "AttachButton",
        "AttachSummaryText", "ErrorText", "ClearButton", "HelpButton", "HelpText",
    ):
        assert control in xaml, f"ProviderPage.xaml 缺控件 {control}"

    for anchor in (
        "VirtualKey.Escape", "VirtualKey.Enter", "AutomationProperties",
        "能力卡服务未就绪：", "请稍后重试", "查看失败（能力卡不存在或被改）",
        "请先在能力卡 JSON 输入框填写 nf-provider-capability/1 能力卡",
        "（无 provider 能力卡；先用 provider-card-save 保存本地/在线能力卡）",
        "（无缺项：候选满足全部 needs，或没有候选）",
        "请填 needs JSON（required_capabilities/min_context_tokens/min_privacy_level/requires_offline/max_cost），或 nf-routing-request/1 JSON",
        "保存路线计划需要 needs JSON（NeedsBox）",
        "请填 plan_id（rp_…）或先计算/列出计划",
        "挂接 needs 需要 task_id（st_…）或 recipe_path（root 内相对路径）",
        "挂接 needs 需要 needs JSON（NeedsBox 只含能力/上下文/隐私/离线/成本）",
        "口径：隐私顺序 public<organization<private<local_only",
        "能力卡校验 ok=", "路线计划已保存", "provider_needs 已挂接",
    ):
        assert (anchor in page) or (anchor in text) or (anchor in xaml), f"ProviderPage 缺旧文案/行为锚点 {anchor}"
    assert "AutomationProperties.Name=" in xaml and "AutomationProperties.LiveSetting=" in xaml
    assert "AccessKey=" in xaml and "TabIndex=" in xaml


def test_provider_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "ProviderViewTests.Run(Check)" in program
    tests = _read(TESTS / "ProviderViewTests.cs")
    for needle in (
        "ProviderParser.ListProviders", "ProviderParser.ShowProvider", "ProviderParser.ValidateCard",
        "ProviderParser.SaveCard", "ProviderParser.Plan", "ProviderParser.ListPlans",
        "ProviderParser.Verify", "ProviderParser.AttachNeeds",
        "ProviderText.Card", "ProviderText.ListLine", "ProviderText.ListSummary",
        "ProviderText.ValidateHeader", "ProviderText.CardSaved", "ProviderText.PlanCounts",
        "ProviderText.Chosen", "ProviderText.PlanDigest", "ProviderText.CandidateLine",
        "ProviderText.MissingLine", "ProviderText.PlanSaved", "ProviderText.PlanRowLine",
        "ProviderText.PlanListSummary", "ProviderText.CandidateDetail", "ProviderText.Verify",
        "ProviderText.AttachSummary",
    ):
        assert needle in tests, f"ProviderViewTests 未覆盖 {needle}"


def test_provider_localized_copy_keys_are_bilingual_and_routed() -> None:
    zh = _resw(RESW_ZH)
    en = _resw(RESW_EN)
    page = _read(PAGE)
    domain = _read(DOMAIN / "ProviderText.cs")
    page_keys = set(UX_REF.findall(page))
    domain_keys = set(UX_REF.findall(domain))
    assert len(page_keys) >= 14, f"ProviderPage UxText key 数量异常: {len(page_keys)}"
    assert len(domain_keys) >= 13, f"Domain/Provider CoreUxText key 数量异常: {len(domain_keys)}"
    for key in sorted(page_keys | domain_keys):
        assert key in zh and key in en, f"Provider 资源 key 未同时存在于 zh-CN/en-US: {key}"
        assert zh[key] and en[key], f"Provider 资源值为空: {key}"
        assert zh[key] != en[key], f"en-US 与 zh-CN 相同（未翻译？）: {key}"
        assert not CJK.search(en[key]), f"en-US 仍含中文: {key}"
    assert 'UxText.Format("UxCode_Provider_RootTextFormat"' in page
    assert 'UxText.Format("UxCode_Provider_ServiceNotReadyFormat"' in page
    assert 'UxText.Get("UxCode_Provider_HelpText")' in page
    assert 'CoreUxText.Format("UxCode_Provider_CardHeaderFormat"' in domain
    assert 'CoreUxText.Get("UxCode_Provider_KindLocal")' in domain
    assert 'CoreUxText.Get("UxCode_Provider_AttachFooter")' in domain
    for name, src in (("ProviderPage.xaml.cs", page), ("ProviderText.cs", domain)):
        left = [m.group(0) for m in LITERAL.finditer(src) if CJK.search(m.group(0))]
        assert not left, f"{name} 仍含 CJK 字符串字面量：{left[:5]}"
    assert "能力卡服务未就绪" not in page and "provider 能力卡 " not in domain
