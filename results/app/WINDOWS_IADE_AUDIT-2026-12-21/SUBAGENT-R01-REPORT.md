# SUBAGENT-R01-REPORT — R-01 缺口补实（ADR、季度红队实际注入、变更大小度量）

- Timeline: tree=tree-8e24d54d8f5d9ac3；task=r-01
- 日期: 2026-12-25；仓库 D:\NinFenz；HEAD f2a79029e（未 commit/reset）
- 范围: 新增 3 篇 ADR、真实红队探针与 1 处安全修复、变更大小脚本、更新 REDTEAM；未改 threshold/quality baseline/GATES/conftest/decisions 目录，未 commit/reset/stash/checkout。

## 做了什么

### 1) 三篇 ADR（编号顺延到 0004–0006，位置沿用审计目录已有 ADR-0001..0003）

- `ADR-0004-typed-model-orders-first.md`：A-02/A-03 的按模块 typed model + VM 决策（Orders 先行，8 个 typed 域；诚实写明 UI 仍有 1,017 处 JsonObject、A-02/A-03 仅 partial）。
- `ADR-0005-page-cancellation-lease.md`：PageOperationScope/PageOperationLease/CancellablePage 的 epoch+CancellationToken 取消语义、RunAsync 陈旧结果抑制、82 页接线；诚实写明 `cancellation_token` 仍只有 26（目标 200）。
- `ADR-0006-data-root-boundary.md`：数据根优先级/布局/原子锁/回退告警，及 DataRootPath 目录边界 + 链接解析；记录本轮 R-01 真实 junction 发现和修复。
- 为什么不在 `decisions/`：该目录 README + test_publish_boundary 规定公开仓只留 ADR-0000/9xxx 模板，真实 ADR 不放；审计目录的 ADR-0001..0003 才是现有 R-01 证据所在。

### 2) 季度红队：实际注入/复跑（至少 2 条，含 1 个真实缺陷先红后绿）

新增永久 C# 探针 `app/windows/tests/NFStudio.App.Core.Tests/QuarterlyRedTeamTests.cs`，并在 `Program.cs` 的 R-01 注释处接入 `QuarterlyRedTeamTests.Run(Check)`（exit code 会因失败为 1）。

**#1 zip 条目 ../ / 绝对路径 / 超解压上限（真实恶意输入 + 隔离变异）**
- 真实构造 5 个恶意 zip 条目：`../escape.txt`、`sub/../../escape.txt`、`..\escape.txt`、`/escape-abs.txt`、`C:\escape-win.txt`；另 3 条目 vs maxEntries=2、4MiB 零字节压缩比炸弹；同时验证正常 zip 仍能解压（探针非真空）。
- 生产守卫结果：全部 `InvalidOperationException` 拒绝、越界目标不存在、dest 回滚为空，exit 0（`R01_EVIDENCE/02-redteam-after-fix.log`）。
- 为证明测试会红：`scripts/r01_zip_guard_mutation.py` 复制 App.Core/CoreClient/App.Core.Tests 到 `.ptc-tmp/` 隔离副本，仅在副本里把 SafeZip 边界校验置为不生效（`boundary.Length < 0 && ...`），跑同一套 App.Core.Tests → exit 1，`FAIL: R-01 zip slip rejected: ../escape.txt, R-01 zip slip wrote nothing outside: ../escape.txt, ...`（`03-zip-mutation-red.log`）。原工作区 SafeZip.cs 从未被改，sha256 前后相同（`05-zip-mutation-summary.json`），原工作区复跑 exit 0（`04-...log`）。

**#2 数据根越界 / junction 逃逸（真实缺陷：先红 → 修复 → 绿）**
- 词法输入（同前缀兄弟 `root-evil`、`..`、嵌套 `..`、root 自身）在修复前后均被拒；新增真实 junction：用 `cmd /d /c mklink /J <root>\link <outside>` 建链接，候选 `root\link\secret.txt` 调 `DataRootPath.IsInside`。
- 修复前运行：`FAIL: R-01 junction escape is not inside the data root`，exit 1（`01-redteam-before-fix.log`）——真实失败，不是只跑清单。根因：原实现只 `Path.GetFullPath` 后做字符串边界比较，不解析 reparse point；而 `WorkbenchPage.Ade.cs:105-109,154-162` 在 IsInside 通过后直接 `AtomicFile.WriteAllText`。
- 修复 `app/windows/src/NFStudio.App.Core/DataRootPath.cs`：`IsInside` 逐段对已存在路径的 ReparsePoint 调 `ResolveLinkTarget(returnFinalTarget: true)`，再按真实目录边界做严格子路径比较；分辨率异常写 StartupDiag（避免空 catch 让棘轮红）。
- 修复后：App.Core.Tests exit 0 / PASS（`02-redteam-after-fix.log`）；回归永久保留在 `QuarterlyRedTeamTests.DataRootJunctionEscapeIsRejected`。

### 3) 变更大小度量（可复算脚本 + 原始 JSON/文本）

- 新脚本 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/change_size.py`：对 first-parent 最近 N 个提交逐个 `git show --numstat --no-renames --diff-merges=first-parent`；定义 `changed_lines = additions + deletions`（重命名按删+增；binary 计文件不计行）。`--limit` 默认 400；默认只报告，`--enforce` 有超限则 exit 1。
- 命令：`python -X utf8 results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/change_size.py --count 10 --limit 400`（JSON 追加 `--json`）。
- 结果（HEAD f2a79029e，最近 10 个 first-parent 提交）：**4 within / 6 over**；min 2、median 853、max 3110、total 12080 changed lines。逐项：f2a79029e 2246（200 files, +1800/-446，OVER）；de348c957 3110（OVER）；37bafacbf 1151；0fd8744f9 2545；5907792e5 2104；99f1c6511 555。within：4d992a9b4 38、97eef76d6 221、191d87c93 108、a4d5fabc0 2。`--enforce` exit 1。
- 结论：R-01 的「未度量」缺口已补；但理想 ≤400 行并未达到（最近 10 条 6 条超），不是合规绿。本任务自身未提交的改动不计入提交度量。原始输出：`R01_EVIDENCE/06-change-size.txt` / `.json`。

### 4) 更新 REDTEAM-2026-12-24.md
- 保留原清单与历史证据；追加「2026-12-25 季度执行结果（R-01）」：状态、#1/#2 实际输入/结果、#3–#8 本轮未复跑、复跑命令、证据文件、残留。
- `R01_EVIDENCE/README.md` 为证据索引。

## 验证（实际运行）

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo` → exit 0，PASS（`02-redteam-after-fix.log`）。
- `scripts/r01_zip_guard_mutation.py` → 隔离副本 exit 1 且探针命中；原工作区 exit 0、SafeZip sha256 未变（`05-...json`）。
- MSBuild Release x64：`& 'C:/Program Files/Microsoft Visual Studio/2022/Community/MSBuild/Current/Bin/MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` → exit 0（CoreClient/App.Core/App 均生成）。
- `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`（中途发现新增 2 个空 catch 使 `empty_catch 0→2` 红，已改成带 StartupDiag 的 catch，复跑绿；未改阈值/baseline）。
- `python -X utf8 scripts/windows_risk_ledger.py --check --json` → ok=true，issues=[]，total 36（fixed 19 / accepted 14 / open 3）。
- 相关 pytest：`app/tests/test_windows_risk_ledger.py test_windows_internal_quality_ratchet.py test_windows_quality_ratchet.py test_windows_a05_cancellation.py test_windows_orders_typed_view.py` → **29 passed in 3.95s**（`07-targeted-pytest.log`）。
- 全量 `app/tests/test_windows_*.py` → **248 passed in 138.32s**（`08-pytest-test_windows.log`）。

## 遗留 / 残留（如实）

- 红队本轮只覆盖 #1、#2；#3–#8 未重跑，仍只有历史/静态证据，不写成已过。
- #2 修复只解析已存在路径的 ReparsePoint；`IsInside` 检查到实际写入之间仍有 TOCTOU（未做句柄级 containment），悬空链接未覆盖。
- 变更大小「已度量但不达标」：最近 10 条 6 条 >400 行（median 853，max 3110，HEAD 2246）；如需门禁需 owner 另立规则，脚本只提供 `--enforce` 可选退出码。
- R-01 的原始上层范围仍 partial：typed model 只 8 个域、UI JsonObject 仍 1,017；页面取消 `cancellation_token` 仍 26 << 200；这些不是本轮改动。R-01 可从「未度量/未实际复测」改为「已补 ADR/已实测 #1#2/变更已度量」，但不宜写成整个蓝图全绿。
- 未更新 `app/results/GATES.json`、`SELF_AUDIT.json`、`THREE_BLUEPRINT_CHECKLIST`（GATES/SELF_AUDIT 在我开始前已被其他会话修改，我未触碰）；未改 `risk.json`（保持历史台账 36 项，3 个 open 仍 SR-12/SR-23/SR-25）。
- 设计偏差：ADR 落在审计结果目录而非 `decisions/`（公开仓政策禁止真实 ADR 入库）；修复 DataRootPath 属于红队发现的真实产品代码改动，超出纯文档范围但未改阈值/门禁。

## 本轮改动文件

代码/测试：`app/windows/src/NFStudio.App.Core/DataRootPath.cs`（修改）、`app/windows/tests/NFStudio.App.Core.Tests/QuarterlyRedTeamTests.cs`（新）、`app/windows/tests/NFStudio.App.Core.Tests/Program.cs`（加 1 处调用）。

证据/报告：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/ADR-0004-typed-model-orders-first.md`、`ADR-0005-page-cancellation-lease.md`、`ADR-0006-data-root-boundary.md`、`REDTEAM-2026-12-24.md`（追加结果）、`SUBAGENT-R01-REPORT.md`（本文件）、`R01_EVIDENCE/**`、`scripts/change_size.py`、`scripts/r01_zip_guard_mutation.py`。
