# G-04 补测报告：RecipeUpgradeService / QaService / ProductionService 分支与行覆盖

- tree: `tree-8e24d54d8f5d9ac3`; task: `g-04`
- 测量时间: 2026-12-26（Asia/Shanghai）
- 模块: `NFStudio.App.Core.dll`（分母仍为 25,360 行 / 13,572 分支，未剔文件）

## 做了什么

在现有 `NFStudio.App.Core.Tests` 控制台 runner 里新增三个真实行为测试文件（真 `app/core/target/release/nf_app_core.dll`、真 Core 返回、临时 home 目录 `finally` 清理；不改产品逻辑、不 mock 核心、不新建测试框架）：

| 文件 | 行数 | 静态 `check(` 调用点 | 覆盖的真实行为 |
|---|---:|---:|---|
| `app/windows/tests/NFStudio.App.Core.Tests/RecipeUpgradeServiceTests.cs` | 231 | 67 | 默认/显式 home 构造；`RecipeByDigest` 的无目录/空 id/空 digest/坏 JSON/非 object/无 id/数字 id（S catch）/float（canonical 失败）/id 不符/精确命中 v1、v2；`Diff` 用真实 canonical digest 两版合法 nf-recipe/1 得到真 `nf-recipe-diff/1`（缺任一侧 → `NF-MIG-007` exit 3）；`Upgrades` null/空白/过滤/未知 id；`Preview` / `RollbackPreview` / `Apply` / `Stay` / `Rollback` 的 `parameters` 空/非法 JSON/非 object、`plan`/`inventory` 缺失/坏 JSON/非 object、`revision`、`by`/`reason`/`expectedDigest` 的 null/空白/非空全部分支（wrapper 自产错误精确断言 code+exit，核心错误只断言 envelope 并核对 NF 码）；`List` 空 root 真 `nf-recipe-migration-list/1` + 损坏记录进入 `invalid[]`；`Show`/`Verify` null 与非法 id |
| `app/windows/tests/NFStudio.App.Core.Tests/QaServiceTests.cs` | 189 | 49 | 默认/显式 home 构造；`RuleList`/`RuleShow` 真内置 rule；`RuleValidate` 内置有效 + 空草稿结构化 issues；由内置 rule 生成自定义 rule，用真实 `canonical.digest` 复算 `rule_digest` 后 `RuleSave`：无 confirm 不落盘、内置 id 拒绝 `NF-QA-013`、confirmed 真写 `qa-rules/qa_g04_custom.json`（at/by 透传）、同 digest 幂等、`RuleList` 计入自定义、`RuleShow` 取回；`List` 空 root + 损坏 qa-set 进 `invalid[]`；`Show`/`History`/`SourceMap` 的 null/空白/带空格 digest 与缺失 set 的 `NF-QA-005`/`NF-QA-014`；`Validate` 空 set 结构化 valid=false；`Generate` 的 graphId null、ruleId null/空白/自定义/不存在（`NF-QA-013`）/内置；`Confirm`/`Edit`/`Delete`/`Reproject` 全部可选字段的 null/空白/非空三态（含 question-only / answer-only / 显式空串） |
| `app/windows/tests/NFStudio.App.Core.Tests/ProductionServiceTests.cs` | 168 | 42 | `AbiVersion`/`Client`；`ImportFile` 真 markdown → `nf-import/1`（source name/kind、detected format）+ 缺文件核心错误；`Build` 空白/null 正文 `NF-E-003` exit 2、空标题回退、真 `draft-create` + `quick-assemble` → `nf-assemble-result/1`（meta/spec/plan/markdown）；`BuildV2` 空白/null 正文、标题回退、inputs/claims 的 null/空/非空分支（真实 plan/2、显式 slot input 进入 markdown、claims 进 plan steps）；`AgentReport` 安全/平衡 policy（true 成功、balanced+outDir 真 `nf-export-manifest/1` 导出、module 非空、空白标题/outDir）；`Export` md 真写 `result.md` + manifest、逐一遍历 docx/zip/json/html/epub/pdf、非法格式族（null/空/空白/各种长度与首字符/大小写）全部由 wrapper 前置拒绝且不写盘；`MarkdownOf` 成功 / null result / 缺 markdown；`Validate` 真实 BuildV2 spec/plan 的 L0 默认与显式 L1、空对象报告；`RunAssemble` 默认 all 真 `nf-run/1` + `dry_run`，`ResumeAssemble` true/false，`RollbackAssemble`，缺失 run 的核心错误；临时目录清理 |
| `app/windows/tests/NFStudio.App.Core.Tests/Program.cs` | +4 行 | — | 仅追加 `RecipeUpgradeServiceTests.Run(Check)` / `QaServiceTests.Run(Check)` / `ProductionServiceTests.Run(Check)` 3 个注册与 1 行注释（同一位置的 ReflowServiceTests 注册来自并行会话 g04-branch-reflow，不是本会话改动） |

覆盖断言不是“返回非空”：逐项校验真实 schema/状态/字段/digest/错误码/exit code、落盘文件存在与内容、幂等 `already` 标记、wrapper 自产错误的精确 code+exit+message、核心错误必须带 `NF-` 码；`RuleSave` 的自定义 rule 是核心认可的合法 nf-qa-rule/1 并真实落盘。

## 覆盖数字（真实 Cobertura 计数器）

测量文件：`.nf-logs/g04-misc-final-coverage-015626.xml`（专属路径，未覆盖既有 final evidence；raw，6,538,430 bytes；sha256 `0117a1268c97887458dab8c41ada997b440c8f4a13ad7c98feb1602aaa4913e4`）
棘轮检查输出：`.nf-logs/g04-misc-final-ratchet-summary.json`；`CSHARP COVERAGE: ok (scope appcore; line 82.52% >= 80.81%; branch 68.85% >= 65.74%)`，exit 0，issues []。

### 整个 App.Core

| 指标 | 交接口径（branch-order 报告） | 本次最终实测 | 变化 |
|---|---:|---:|---:|
| line | 20,494 / 25,360 = 80.81 % | **20,927 / 25,360 = 82.52 %** | +433 行 / +1.71 pp |
| branch | 8,922 / 13,572 = 65.74 % | **9,344 / 13,572 = 68.85 %** | **+422 条 / +3.11 pp** |

归因：本次三个目标文件贡献 **+241 条分支**（93 + 76 + 72）与 **+247 行**（105 + 52 + 90；ProductionService 基线原有 1 行）；整库 +422/-+433 中其余（+181 分支 / +186 行）来自同一 runner 里并行会话在本轮补测期间新增的其它文件测试（Reflow/Combo 等），逐文件归因不受影响。整库 branch 仍差 **157 条**到 70 % 验收线（70 % 需 9,501 / 13,572；本次 9,344）。

### 三个目标文件

| 文件 | line 前 → 后 | branch 前 → 后 | 本次增量 |
|---|---:|---:|---:|
| `RecipeUpgradeService.cs` | 0 / 105 → **105 / 105 = 100.00 %** | 0 / 96 → **93 / 96 = 96.88 %** | +105 行 / +93 分支 |
| `QaService.cs` | 0 / 52 → **52 / 52 = 100.00 %** | 0 / 76 → **76 / 76 = 100.00 %** | +52 行 / +76 分支 |
| `ProductionService.cs` | 1 / 93 → **91 / 93 = 97.85 %** | 0 / 78 → **72 / 78 = 92.31 %** | +90 行 / +72 分支 |
| 三文件合计 | 1 / 250 → **248 / 250 = 99.20 %** | 0 / 250 → **241 / 250 = 96.40 %** | +247 行 / +241 分支 |

## 复现命令（本次实际执行）

    dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
    # → 0 个警告 / 0 个错误（exit 0）

    $env:TEMP = "$PWD\.nf-logs\g04-misc-tmp"; $env:TMP = $env:TEMP
    dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build
    # → PASS: ...；exit 0

    $tmp = "$PWD\.nf-logs\g04-misc-final-cov-tmp"; New-Item -ItemType Directory -Force $tmp | Out-Null
    $env:TEMP = $tmp; $env:TMP = $tmp
    $dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
    ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" -f cobertura -o .nf-logs/g04-misc-final-coverage-015626.xml -if $dll --nologo
    # → 代码覆盖率结果 ...；exit 0

    python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura .nf-logs/g04-misc-final-coverage-015626.xml --summary-json .nf-logs/g04-misc-final-ratchet-summary.json
    # → CSHARP COVERAGE: ok ...；exit 0

## 验证记录

- `dotnet build ...App.Core.Tests.csproj -c Release --nologo` → **0 warnings / 0 errors**，exit 0。
- `dotnet run ... -c Release --no-build` → 既有 PASS 行、exit 0（同一 runner 已含 g04-branch-ordersvm / g04-branch-order / g04-branch-reflow 等并行会话新增测试）。
- `dotnet-coverage 18.12.0 collect` → 真实计数器：line 20,927 / 25,360 = 82.52 %；branch 9,344 / 13,572 = 68.85 %。
- `scripts/windows_csharp_coverage.py --check --scope appcore` → `ok: true`，issues []，exit 0（未改基线/阈值；基线文件被并行治理会话更新为 line 80.81 / branch 65.74，本会话未触碰）。
- `git diff --name-only -- app/windows/src` → 空：本会话没有改任何产品逻辑；未改 baseline / 阈值 / GATES / SELF_AUDIT / conftest / tests list；未 commit / 未 reset。

## 遗留 / 设计偏差（如实）

- 整库 branch 仍未达 70 %：本次最终 9,344 / 13,572 = 68.85 %，需 9,501 / 13,572，差 **157 条**。本任务只负责三个文件；三文件本身已到 241/250 分支（96.40 %）。
- 剩余 9 条未覆盖分支（`RecipeUpgradeService` 3 条 + `ProductionService` 6 条），逐行核对如下，正常 API 下不可达或属防御分支：
  - `RecipeUpgradeService.cs:30` 的 `node.GetValue<string>() ?? ""` 的 null 合并右支——从 JSON 解析出的 string 节点不会是 null（JSON null 在上一行已走 `node is null`；数字 id 已覆盖 catch → `ToJsonString`）；
  - `RecipeUpgradeService.cs:40` 的 `canon.Result?["canonical"]` 空条件分支——真实 canonical op 在 Ok 时必返回含 canonical 的对象；`canon.Ok == false` 已由 float recipe 覆盖；
  - `RecipeUpgradeService.cs:41` 的 `text.Length == 0` 真支——真实 canonical 成功结果不可能是空串；
  - `ProductionService.cs:42/94/118` 的 `if (!draft.Ok) return draft;` 真支——Build/BuildV2/AgentReport 已在前置拒绝空白/null 正文，剩余非空文本经真实 `draft-create` 必成功（id/title/block schema 均由核心确定性生成，无失败输入面）；`draft.Result is not JsonObject`（43/95）真支——真实核心 Ok 时 Result 必为对象；
  - `ProductionService.cs:136` 的格式白名单 pattern 编译分支 33/34——已用 md/docx/zip/json/html/epub/pdf 七种合法值以及 null/空/空白/长度 2–7/首字符各档/大小写共 19 个非法值覆盖，最后的 1 条是编译器生成的不可达比较分支。
- 测量方式沿用既有 runner 的 `dotnet-coverage collect` 动态插桩真实 `NFStudio.App.Core.dll`（绝对路径 `-if`），本机 TEMP/TMP 指向工作区 `.nf-logs` 专属目录；没有在 GitHub Runner 上重跑 workflow（未改 workflow）。
- 本轮测量期间并行会话 g04-branch-reflow 曾短暂把全套 runner 跑崩（其 `ReflowServiceTests` 的 no-core 用例触发 `_client.Call` null）；其 owner 已修复（真实非法 UTF-8 序列），本会话最后在修复后重新 build/run/collect，最终测量 exit 0。该传输问题不影响本会话文件与其覆盖归因。
