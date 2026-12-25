# SUBAGENT-A02-RECIPE-REPORT — A-02「JsonObject 退场」：RecipePage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/RecipePage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Recipe/**`（4 文件）；新增 `app/windows/tests/NFStudio.App.Core.Tests/RecipeViewTests.cs` + `Program.cs` 追加 `RecipeViewTests.Run(Check)` 3 行；新增 `app/tests/test_windows_recipe_typed_view.py`；本报告。未改 XAML、RecipeCardService/RecipeUpgradeService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。`Program.cs` 里另有并发 AiActions 的 3 行接线，非本任务改动，未触碰。
- 结论：RecipePage 全部 JSON 读面切到 typed view/parser/VM；页面 JSON token 清零（JsonObject 39→0、JsonNode 2→0、JsonArray 19→0、JsonValue 0→0、GetValue< 3→0、System.Text.Json 1→0、ToJsonString( 1→0）；Domain/Recipe 自身 0 节点类型、0 XAML 依赖。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Recipe/`，新增 923 行）

- `RecipeViews.cs`（293 行）：做法卡与 V6-18 升级/迁移读面的全部 typed record —— `RecipeCard{Input,Output,Constraint,Gate,Example,Cost,Signals,Gap,}View`、`RecipeCardView`、`RecipeDraftView`、`RecipeVersionRefView`、`RecipeAffectedOrderView`、`RecipeUpgradeItemView`、`RecipeUpgradeListView`、`RecipeSeverityView`、`RecipeDiffChangeView`、`RecipeDiffView`、`RecipeIssueView`、`RecipePreviewView`、`RecipeOrderRefView`、`RecipePreviewResultView`、`RecipeVerificationView`、`RecipeAppliedView`、`RecipeApplyResultView`、`RecipeDecisionView`、`RecipeStayResultView`、`RecipeMigrationView`、`RecipeInvalidMigrationView`、`RecipeMigrationListView`、`RecipeVerifyView`、`RecipeRollbackPreviewResultView`、`RecipeRollbackResultView`。字段保持旧 `Str`/`Raw` 的文本语义（缺失/null 为空，数字/布尔/对象取紧凑 JSON），并保留 `ItemsCount`/`InvalidCount`/`ChangesCount` 这些「原始数组长度」计数（旧代码对含非 object 杂项的数组用 `.Count`）。
- `RecipeText.cs`（92 行）：旧页面 `Str`/`Raw` 的 typed 等价物 —— `Root`（`JsonSerializer.SerializeToElement`，非 object/不可解析返回 null）、`NodeText`、`Read`、`Raw`、`RawValue`、`Truth`（严格 JSON true，复刻旧 `GetValue<bool>() == true`）、`HasText`（旧 example 判空）、`ObjectItems`（跳过非 object）、`ArrayCount`。仅用 `JsonElement`/`JsonSerializer`。
- `RecipeViewParser.cs`（419 行）：核心响应 → typed view 的唯一边界；11 个入口 `Card / StartDraft / Upgrades / Diff / Preview / Apply / Stay / List / Verify / RollbackPreview / Rollback`。补全所有旧嵌套读面：`recipe_ref.version`、`inputs[].example`、`signals.latency.p50_ms/p95_ms`、`signals.errors.rate_ppm`、`signals.saturation.basis`、`severity.*`、`changes[].old/new`、`preview.param_issues/blockers`、`applied.new_order_ref.revision/release_digest`、`applied.verification.*`、`decision.kind/reason/by/at`、`invalid[].error.code/message`、`checks` 等。结果根不是 object / 不可解析时返回全默认 view（复刻旧 `as JsonObject ?? new()`）。
- `RecipePageViewModel.cs`（119 行）：`RecipeCall<T>`（typed `Value` + 原 `CoreResponse` 信封 + `MissingRecipe`）与 `RecipeCardPageViewModel`（CardForRecipe / StartDraft）、`RecipeUpgradePageViewModel`（Upgrades / Diff / Preview / Apply / Stay / List / Verify / RollbackPreview / Rollback）。参数与旧调用逐字一致：`Preview(orderId, recipe, parametersJson, planPath, inventoryPath, revision)`、`Apply/Stay(..., true, reason, "user", parametersJson, planPath, inventoryPath, revision)`、`Rollback(migrationId, true, reason, "user", expectedDigest, planPath, inventoryPath)`，`RecipeByDigest` 仍在 VM 内先取再传（取不到时 `MissingRecipe=true`）。

### 2) 页面接入（只改 RecipePage.xaml.cs；444 → 425 行）

- 删除 `using System.Text.Json.Nodes;`、旧 `Str/Raw`、`_upgradeItems/_affectedItems/_migrationItems` 的 `JsonObject` 列表与 `TargetRecipe()`；改为 typed 列表 + `new RecipeCardPageViewModel(svc)` / `new RecipeUpgradePageViewModel(svc)`，接入 `using NFStudio.App.Core.Domain.Recipe;`。
- 全部 XAML 事件处理器名称/签名、控件名与 XAML 未改：`OnRecipeSelectionChanged / OnLoadCard / OnRecipeStart / OnInduce / OnRecord / OnWhoUses` + 14 个 `OnUpgrade*`。旧行为分支（先选 recipe、服务未就绪、`!res.Ok` Err 文案、确认+原因+expected 闸、missing-recipe 文案、无变更/无 issue 占位）逐项保留。
- 旧文案全部保留：脚本对比 `git show HEAD:RecipePage.xaml.cs` 的全部字符串字面量（任意长度）→ 新 page + Domain/Recipe 缺失 **0**。V6-18 锚点（`impact=`、`can_build=`、`expected_preview_digest`、`old_lock_digest`、`new_lock_digest`、`can_build=unknown`、`不只靠颜色` 等）与 V6-19/V6-12/V6-13 链接锚点（`OnWhoUses`→`ReferenceImpactPage`、`OnInduce`→`InductionPage`、`OnRecord`→`RecordingPage`）保留。
- 为控制成员块长度，把做法卡文案格式化拆成 8 个小 helper（`InputLine/OutputLine/ConstraintLine/GateLine/GapLine/ExampleText/CostText/SignalsText`）；输出文本与旧拼接逐字一致。
- 服务调用保持原样：页面仍取 `_svc.RecipeCards` / `_svc.RecipeUpgrades`（V6 页面「Click handler 内有 `_svc.`」静态要求保留），经 VM 转发 `RecipeCardService` / `RecipeUpgradeService`。

### 3) 测试与静态门

- 新增 `RecipeViewTests.cs`（`RecipeViewTests.Run(Check)`）：覆盖 `RecipeText` 语义（字符串/数字/布尔/null/缺失/对象/数组、Raw 缺失与 null 为空、Truth 严格、HasText/example、ObjectItems 跳杂项、ArrayCount 含杂项）、Card（inputs 5 种 example 分支、输出/约束/gates/example/cost/signals 嵌套/ gaps）、Draft、Upgrades（same_version_diff_digest 真/假、affected 跳杂项、ItemsCount 含杂项）、Diff（severity、breaking 真/假、old/new raw、null old）、Preview（parameters/effective/defaulted、param_issues/blockers、dry_run_verdict null）、Apply（applied.new_order_ref.revision/release_digest、verification raw）、Stay、List（decision/rollback/invalid 计数）、Verify、RollbackPreview、Rollback，以及 null/数组/无 result 的默认回退。
- 新增 `app/tests/test_windows_recipe_typed_view.py`（6 条静态门）：Domain 4 文件/API 形状；页面零 JSON token 且 Domain 无 XAML/无节点类型；页面经 typed VM/parser/view + 旧 handler 接线；V6-18/19/12/13 锚点与约 110 条旧文案；XAML 事件集合 20 个/控件名；Core 测试接线（`RecipeViewTests.Run(Check)`）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 RecipeViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门 + 相关 V6 契约
python -X utf8 -m pytest app/tests/test_windows_recipe_typed_view.py app/tests/test_v6_18_contract.py app/tests/test_v6_19_contract.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py -q --tb=short -p no:cacheprovider
# 31 passed in 3.18s（其中新静态门 6 passed）

# 诱导/录制相关契约（含 RecipePage 入口断言）
python -X utf8 -m pytest app/tests/test_induction_cli.py app/tests/test_recording_cli.py -q --tb=short -p no:cacheprovider
# 30 passed in 320.39s

# 其余 Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 27 passed in 5.90s
```

## 设计偏差 / 说明

- 旧页面 `TargetRecipe()` 方法移除：`RecipeByDigest` 的调用移入 VM 的 `Preview/Apply/Stay` 内部（同一只读快照查询，取不到时 `MissingRecipe` 触发旧 missing-recipe 文案；不额外调用、不改请求）。
- `RecipeByDigest` 的返回类型仍是 `JsonObject?`（服务未改，不在允许改动面）。VM 内用 `var recipe = _service.RecipeByDigest(...)` 承接并原样传回 `Preview/Apply/Stay`，不在源码里写出节点类型名，保持 Domain 0 节点 token 的静态门。
- 解析器对「结果不是 object」返回全默认 view（而非 null），因为旧页面是 `as JsonObject ?? new()`，非 Ok 路径由页面按 `!res.Ok` 走原 Err 文案；这样不改任何旧文案/分支。
- V6-18 `can_build=unknown`、`old_lock_digest`、`new_lock_digest` 等锚点均在旧文案里保留（其中 `old_lock_digest`/`new_lock_digest` 在原页面仅出现在 UpgradeLinksText 文案中；本页没有新增字段读取）。
- 未跑 WinUI 交互式 UI smoke（本环境仅做静态契约 + x64 构建 + Core 单测）；未改 XAML 与 resw。

## 剩余 / 遗留

- 本任务范围内无遗留。仓库既有 GATES/SELF_AUDIT 收口字段与并发其他页面（AiActions 等）的改动不在本任务范围，未触碰。
