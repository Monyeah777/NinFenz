"""A-02：RecipePage 接入 typed Recipe domain 的静态门（纯静态，不依赖 dotnet/Windows）。

锁五件事：
1. RecipePage.xaml.cs 不再直接接触 JSON（JsonObject/JsonNode/JsonArray/JsonValue/GetValue</System.Text.Json/ToJsonString）。
2. 读/展示路径全部经 Domain/Recipe 的 RecipeViewParser + typed view + RecipeCardPageViewModel/RecipeUpgradePageViewModel；
   typed domain 自身只用 JsonElement/JsonSerializer，不再出现节点类型。
3. 页面保留 XAML 控件名/事件/旧文案与 V6-18/V6-19 页面契约锚点。
4. RecipeCards/RecipeUpgrades 的调用仍由 VM 原样转发（confirm=true / by=user 不丢）。
5. Core 测试接线存在。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
DOMAIN = SRC / "NFStudio.App.Core" / "Domain" / "Recipe"
PAGE = SRC / "NFStudio.App" / "Pages" / "RecipePage.xaml.cs"
XAML = SRC / "NFStudio.App" / "Pages" / "RecipePage.xaml"
RESW_ZH = SRC / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    # conftest 历史兼容层会给旧测试注入 _svc.→AppServices. 等；这里量真实源码。
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw_text() -> str:
    import xml.etree.ElementTree as ET
    root = ET.parse(RESW_ZH).getroot()
    values = []
    for data in root.findall("data"):
        node = data.find("value")
        if node is not None and node.text:
            values.append(node.text.replace("\r", "").replace("\n", "\\n"))
    return "\n".join(values)


def test_recipe_domain_files_exist() -> None:
    for name in (
        "RecipeViews.cs",
        "RecipeText.cs",
        "RecipeViewParser.cs",
        "RecipePageViewModel.cs",
    ):
        assert (DOMAIN / name).is_file(), f"缺少 A-02 Recipe typed 领域文件 {name}"


def test_recipe_page_has_zero_json_tokens_or_parser_edges() -> None:
    page = _read(PAGE)
    for forbidden in ("System.Text.Json", "JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
        assert forbidden not in page, f"RecipePage.xaml.cs 仍含 {forbidden}"
    assert ".ToJsonString(" not in page
    assert "JsonDocument" not in page and "JsonElement" not in page
    for path in DOMAIN.glob("*.cs"):
        text = _read(path)
        assert "Microsoft.UI.Xaml" not in text, f"{path.name} 不应依赖 XAML"
        for forbidden in ("JsonObject", "JsonNode", "JsonArray", "JsonValue", "GetValue<"):
            assert not re.search(r"\b" + forbidden.replace("<", "") + r"\b", text), f"{path.name} 仍含节点类型 {forbidden}"


def test_recipe_page_uses_typed_parser_view_and_viewmodel() -> None:
    page = _read(PAGE)
    assert "using NFStudio.App.Core.Domain.Recipe;" in page
    for needle in (
        "RecipeCardPageViewModel", "RecipeUpgradePageViewModel",
        "_svc.RecipeCards", "_svc.RecipeUpgrades",
        "CardForRecipe(", "StartDraft(", "Upgrades(", "Diff(", "Preview(", "Apply(", "Stay(",
        "List(", "Verify(", "RollbackPreview(", "Rollback(",
        "RecipeCardInputView", "RecipeCardOutputView", "RecipeCardConstraintView", "RecipeCardGateView",
        "RecipeCardGapView", "RecipeCardExampleView", "RecipeCardCostView", "RecipeCardSignalsView",
        "RecipeUpgradeItemView", "RecipeAffectedOrderView", "RecipeMigrationView",
        "call.Value", "MissingRecipe",
    ):
        assert needle in page, f"RecipePage 未接 typed 域：{needle}"

    parser = _read(DOMAIN / "RecipeViewParser.cs")
    for name in (
        "RecipeCardView Card(", "RecipeDraftView StartDraft(",
        "RecipeUpgradeListView Upgrades(", "RecipeDiffView Diff(", "RecipePreviewResultView Preview(",
        "RecipeApplyResultView Apply(", "RecipeStayResultView Stay(", "RecipeMigrationListView List(",
        "RecipeVerifyView Verify(", "RecipeRollbackPreviewResultView RollbackPreview(",
        "RecipeRollbackResultView Rollback(",
        "RecipeText.Root(response)",
    ):
        assert name in parser, f"RecipeViewParser 缺 {name}"

    views = _read(DOMAIN / "RecipeViews.cs")
    for name in (
        "RecipeCardInputView", "RecipeCardOutputView", "RecipeCardConstraintView", "RecipeCardGateView",
        "RecipeCardExampleView", "RecipeCardCostView", "RecipeCardSignalsView", "RecipeCardGapView",
        "RecipeCardView", "RecipeDraftView", "RecipeVersionRefView", "RecipeAffectedOrderView",
        "RecipeUpgradeItemView", "RecipeUpgradeListView", "RecipeSeverityView", "RecipeDiffChangeView",
        "RecipeDiffView", "RecipeIssueView", "RecipePreviewView", "RecipeOrderRefView",
        "RecipePreviewResultView", "RecipeVerificationView", "RecipeAppliedView", "RecipeApplyResultView",
        "RecipeDecisionView", "RecipeStayResultView", "RecipeMigrationView", "RecipeInvalidMigrationView",
        "RecipeMigrationListView", "RecipeVerifyView", "RecipeRollbackPreviewResultView",
        "RecipeRollbackResultView",
    ):
        assert name in views, f"RecipeViews 缺 typed view {name}"

    vm = _read(DOMAIN / "RecipePageViewModel.cs")
    for name in (
        "RecipeCall<T>", "MissingRecipe", "RecipeCardPageViewModel", "RecipeUpgradePageViewModel",
        "RecipeCardService", "RecipeUpgradeService",
        "_service.CardForRecipe(recipeId)", "_service.StartDraft(recipeId)",
        "_service.Upgrades(recipeId)", "_service.Diff(recipeId, fromDigest, toDigest)",
        "_service.RecipeByDigest(recipeId, toDigest)",
        "_service.Preview(orderId, recipe, parametersJson, planPath, inventoryPath, revision)",
        "_service.Apply(orderId, recipe, expectedDigest, true, reason, \"user\", parametersJson,",
        "_service.Stay(orderId, recipe, expectedDigest, true, reason, \"user\", parametersJson,",
        "_service.List(orderId)", "_service.Verify(migrationId)",
        "_service.RollbackPreview(migrationId, planPath, inventoryPath)",
        "_service.Rollback(migrationId, true, reason, \"user\", expectedDigest, planPath, inventoryPath)",
        "Missing<RecipePreviewResultView>()", "Missing<RecipeApplyResultView>()", "Missing<RecipeStayResultView>()",
    ):
        assert name in vm, f"RecipePageViewModel 缺 {name}"
    assert "System.Text.Json" not in vm and "JsonObject" not in vm

    text = _read(DOMAIN / "RecipeText.cs")
    for name in (
        "Root(", "NodeText(", "Read(", "Raw(", "RawValue(", "Truth(", "HasText(", "ObjectItems(", "ArrayCount(",
        "JsonValueKind.String", "JsonSerializer.SerializeToElement",
    ):
        assert name in text, f"RecipeText 缺 {name}"


def test_recipe_page_keeps_v6_anchors_and_copy() -> None:
    page = _read(PAGE)
    text = page + "\n" + _resw_text()
    for token in (
        "OnUpgradeRefresh", "OnUpgradeDiff", "OnUpgradePreview", "OnUpgradeApply", "OnUpgradeStay",
        "OnUpgradeRollbackPreview", "OnUpgradeRollback", "OnUpgradeVerify", "OnUpgradeList",
        "OnUpgradeSelected", "OnAffectedOrderSelected", "OnUpgradeMigrationSelected",
        "OnUpgradeListKeyDown", "OnUpgradeMigrationListKeyDown",
        "OnWhoUses", "ReferenceImpactPage", "OnInduce", "InductionPage", "OnRecord", "RecordingPage",
        "impact=", "can_build=", "expected_preview_digest", "old_lock_digest", "new_lock_digest",
        "can_build=unknown", "不只靠颜色", "V6-07", "V6-08", "V6-16",
    ):
        assert token in text, f"RecipePage 缺 V6 契约锚点（页面或 zh resw） {token}"
    for anchor in (
        "先选一个 recipe", "核心尚未就绪，做法卡不可用", "做法卡读取失败：", "status=", " · runnable=",
        " · form=", "目的: ", "card_id=", " · card_digest=", " · source_digest=", " required=",
        " example=unknown", " example=yes", "inputs(", "outputs(", "constraints(", "gates(",
        "step=", " block_on=", " prompt=", "example: ", " · last_result=", " · expected=",
        "cost_hint: ", "signals(", "): runs=", " · p50_ms=", " · p95_ms=", " · errors.rate_ppm=",
        " · saturation=", " · as_of=", "gaps(", " · fix: ",
        "做法卡可跑：点「跑这个」走 order-new 建 draft（不 release / 不 run）",
        "已建 draft 生产单（state=draft，未 release / 未 run）：",
        "核心尚未就绪：", "扫描升级候选失败：", "同版本异 digest（不冒充同版）", " · breaking=",
        " · 受影响=", "只读扫描完成（未改任何旧单/旧 recipe）：升级候选 ",
        " 个。旧单不自动升级；新单才用新版。选候选→对比 diff；选受影响旧单→迁移预览（只读）。",
        "关联：V6-07 地址解析（nf://recipe/<id>@<version>，只读）",
        "已选升级候选 ", "；点「对比两版 diff」看字段级 breaking（文字标记，不只颜色）。旧/新 digest=",
        "V6-07 地址：nf://recipe/", "V6-16 运行锁：迁移记 old_lock_digest；新 revision 无 run 不冒充有锁（new_lock_digest=null）。",
        "已选受影响旧单 ", "，is_current=",
        "）。预览/迁移只作用于当前 revision；历史旧快照只读留作基线。点「迁移预览（只读）」。",
        "diff（只读）· ", " · same=", " · same_version_diff_digest=", " · compatible=", " · reasons=",
        "\\nfrom.digest=", "\\nto.digest=", "\\ndiff_digest=", "⚠ BREAKING", "✓ ok", " · reason=",
        "\\n  old=", "\\n  new=", "（无字段变更；same=",
        " 条变更；breaking 用「⚠ BREAKING」文字+符号，不只靠颜色。",
        "先从受影响旧单列表选一张单（或填 order id）", "先点「扫描升级候选」并选候选（确定目标新 recipe）",
        "找不到目标新 recipe 快照（先显式登记到 <root>/recipes/）", "预览失败（未写盘）：",
        "只读预览（未写盘）· impact=", " · dry_run_verdict=", " · parameters_source=",
        "\\nparameters=", "\\n  effective=", " · defaulted=", "\\norder_ref=", " · from=", " → to=",
        "preview migration_digest（= expected_preview_digest）=", " · diff_digest=", " · id=",
        "param_issue ", "blocker ",
        "（无参数问题/阻断；can_build=", "。没有 plan 时 can_build=unknown，不冒充通过）",
        "预览完成：impact=",
        "拒绝写入：先勾选「我确认…」（迁移/继续/回滚必须显式确认）",
        "拒绝写入：原因不能为空（写入迁移记录审计）",
        "拒绝写入：先预览拿到 migration_digest（expected_preview_digest）",
        "找不到目标新 recipe 快照（先扫描并选中更新候选；新 recipe 必须登记在 <root>/recipes/）",
        "迁移被拒绝/失败（旧单未改）：", "已显式迁移：state=", " · 新 revision r",
        " · 旧 revision 保留为快照、旧 recipe 未改；release_digest=", " · migration_digest=",
        "\\n迁移后校验：param_ok=", "\\n可回滚：选中该迁移记录→回滚预览（只读）→勾选确认+原因→回滚（追加 reverse 记录+新 revision）。",
        "找不到目标新 recipe 快照（先扫描并选中候选）", "继续旧版被拒绝/失败：",
        "已显式继续旧版：state=", " · decision.kind=",
        " · 旧单/旧 recipe 零改，未写新 revision（只追加 rejected 记录）。migration_digest=",
        "读取迁移记录失败：", " → new_rev=", " · rollback_of=", " · rolled_back_by=", " · reason=",
        "（还没有迁移/继续/回滚记录）", "坏记录 ", "迁移记录（只读）· total=", " · invalid=",
        "。选中记录后可「回滚预览」「复核」或「回滚」（回滚必须确认+原因）。",
        "已选迁移记录 ", " · by=", " · at=", "\\nfrom=",
        "先在迁移记录列表选一条记录", "复核失败：", "复核（只读）· ", " · ok=", " · verdict=",
        " · state=", " · digest_match=", "checks=", "issue ",
        "先在迁移记录列表选一条 applied 的迁移记录", "回滚预览被拒（未写盘）：",
        "回滚预览（只读，未写盘）· rollback_of=",
        "回滚预览 migration_digest（可作 expected_preview_digest）=", "（回滚预览无参数问题/阻断）",
        "拒绝回滚：先勾选「我确认…」（回滚必须显式确认+原因）", "拒绝回滚：原因不能为空",
        "回滚被拒绝/失败（旧记录未删、无半迁移）：", "已显式回滚：reverse 记录 ",
        " 恢复旧 recipe/参数/refs/release_digest · 旧迁移记录保留并标 rolled_back",
    ):
        assert anchor in text, f"RecipePage 缺旧文案（页面或 zh resw） {anchor}"


def test_recipe_page_keeps_xaml_handlers_controls() -> None:
    xaml = _read(XAML)
    page = _read(PAGE)
    handlers = sorted(set(re.findall(r'(?:Click|SelectionChanged|TextChanged|KeyDown)="([A-Za-z0-9_]+)"', xaml)))
    assert handlers == sorted(
        {"OnRecipeSelectionChanged", "OnLoadCard", "OnRecipeStart", "OnInduce", "OnRecord", "OnWhoUses",
         "OnUpgradeRefresh", "OnUpgradeDiff", "OnUpgradeSelected", "OnUpgradeListKeyDown",
         "OnAffectedOrderSelected", "OnUpgradePreview", "OnUpgradeApply", "OnUpgradeStay",
         "OnUpgradeRollbackPreview", "OnUpgradeRollback", "OnUpgradeVerify", "OnUpgradeList",
         "OnUpgradeMigrationSelected", "OnUpgradeMigrationListKeyDown"}
    ), f"RecipePage.xaml 事件集合变了：{handlers}"
    for handler in handlers:
        assert handler in page, f"RecipePage 缺 XAML 事件处理器 {handler}"
    for control in (
        "RootText", "RecipeList", "LoadCardButton", "RecipeStartButton", "InduceButton", "RecordButton",
        "WhoUsesButton", "StatusText", "RecipeCardStatusText", "RecipeCardTitleText",
        "RecipeCardPurposeText", "RecipeCardDigestText", "RecipeCardInputsText",
        "RecipeCardOutputsText", "RecipeCardConstraintsText", "RecipeCardGatesText",
        "RecipeCardExampleText", "RecipeCardCostText", "RecipeCardSignalsText", "RecipeCardGapsText",
        "RecipeStartStatusText", "UpgradeLinksText", "UpgradeRefreshButton", "UpgradeDiffButton",
        "UpgradeStatusText", "UpgradeList", "UpgradeDiffSummaryText", "UpgradeDiffList",
        "AffectedOrdersList", "UpgradeOrderIdBox", "UpgradeRevisionBox", "UpgradeParametersBox",
        "UpgradePlanPathBox", "UpgradeInventoryPathBox", "UpgradePreviewButton",
        "UpgradePreviewStatusText", "UpgradePreviewDigestText", "UpgradePreviewIssuesList",
        "UpgradeExpectedDigestBox", "UpgradeReasonBox", "UpgradeConfirmCheck", "UpgradeApplyButton",
        "UpgradeStayButton", "UpgradeRollbackPreviewButton", "UpgradeRollbackButton",
        "UpgradeVerifyButton", "UpgradeListButton", "UpgradeResultText", "UpgradeMigrationList",
        "UpgradeVerifyText",
    ):
        assert f'x:Name="{control}"' in xaml, f"RecipePage XAML 缺控件 {control}"
    for control in (
        "RootText", "RecipeList", "RecipeStartButton", "StatusText", "RecipeCardStatusText",
        "RecipeCardTitleText", "RecipeCardPurposeText", "RecipeCardDigestText", "RecipeCardInputsText",
        "RecipeCardOutputsText", "RecipeCardConstraintsText", "RecipeCardGatesText",
        "RecipeCardExampleText", "RecipeCardCostText", "RecipeCardSignalsText", "RecipeCardGapsText",
        "RecipeStartStatusText", "UpgradeLinksText", "UpgradeStatusText", "UpgradeList",
        "UpgradeDiffSummaryText", "UpgradeDiffList", "AffectedOrdersList", "UpgradeOrderIdBox",
        "UpgradeRevisionBox", "UpgradeParametersBox", "UpgradePlanPathBox", "UpgradeInventoryPathBox",
        "UpgradePreviewStatusText", "UpgradePreviewDigestText", "UpgradePreviewIssuesList",
        "UpgradeExpectedDigestBox", "UpgradeReasonBox", "UpgradeConfirmCheck", "UpgradeResultText",
        "UpgradeMigrationList", "UpgradeVerifyText",
    ):
        assert control in page, f"RecipePage 代码未使用控件 {control}"


def test_recipe_core_tests_wired() -> None:
    program = _read(TESTS / "Program.cs")
    assert "RecipeViewTests.Run(Check)" in program
    tests = _read(TESTS / "RecipeViewTests.cs")
    for needle in (
        "RecipeViewParser.Card(", "RecipeViewParser.StartDraft(", "RecipeViewParser.Upgrades(",
        "RecipeViewParser.Diff(", "RecipeViewParser.Preview(", "RecipeViewParser.Apply(",
        "RecipeViewParser.Stay(", "RecipeViewParser.List(", "RecipeViewParser.Verify(",
        "RecipeViewParser.RollbackPreview(", "RecipeViewParser.Rollback(",
        "RecipeText.Read(", "RecipeText.RawValue(", "RecipeText.Truth(", "RecipeText.HasText(",
        "RecipeText.ObjectItems(", "RecipeText.ArrayCount(", "CoreResponse.Parse(",
    ):
        assert needle in tests, f"RecipeViewTests 未覆盖 {needle}"
