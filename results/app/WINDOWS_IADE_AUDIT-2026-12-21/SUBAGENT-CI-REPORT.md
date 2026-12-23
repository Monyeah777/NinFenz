# SUBAGENT-CI-REPORT · CI / 质量治理（G-04..G-08）

> 代理：ci-governance（子代理）· tree=`tree-e8bb4897137fe5a7` · task=`r12-blueprint-v3`
> 日期：2026-12-23（Asia/Shanghai）· HEAD=`2fb58146c955163e99d7c6ed5d8b9d69cf560967`（工作树含并发代理未提交改动）
> 允许面：`.github/**`、`scripts/**`、`results/app/**` 新文件、`app/tests` 新文件；另经 lead 明确批准最小修改 `desktop/tests/test_dependabot_contract.py`。
> 未改：`app/windows/src/**`、`app/core/src/**`、既有 `REMEDIATION-2026-12-21.md`、任何 baseline 阈值/既有 gate。

## 0. 一句话状态

| 工单 | 本代理交付 | 真实状态 |
|---|---|---|
| G-04 C# coverage | 新工程 + evaluator/ratchet 脚本 + CI `windows-dotnet-coverage` job + baseline | **部分**：工具/门已写；本机 `dotnet test` 被沙箱拒绝父进程句柄，**没有可信的实测数值**；阈值 20% 是静态分析的下限占位，首次 CI 实测必须回填 `measured.*` |
| G-05 NuGet 治理 | `.github/dependabot.yml` 新增 4 个 `nuget` 目录面；契约测试同步（lead 已批准） | **部分**：dependabot 面 + 契约门完成；`packages.lock.json` / 漏洞审计 job / SBOM 未做 |
| G-06 GATES freshness | 只读 `scripts/windows_gates_freshness.py`（--check/--json/--self-test）+ xfail advisory 测试 | **脚本完成，现状红**：`GATES.head=5ab6cba…` ≠ HEAD `2fb5814…`、`SELF_AUDIT.head` 同旧、`gates` 只剩 QA8（缺 QA0..QA7）。按 lead 决定**不接阻塞 CI**、不伪造 GATES |
| G-07 文档数字 | `scripts/windows_docs_stats.py`（collect / --check / --write / --self-test）+ 测试 + 快照 | **完成**：`--check` 绿（82 页 / 8 测试项目 / 6 可执行冒烟 / 77 主窗按钮 / 685 页按钮 / 76 nav targets，且与 baseline.ui.* 一致） |
| G-08 风险台账 | `results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json` + `scripts/windows_risk_ledger.py` + 测试 | **完成**：36 条（SR-01..25 + Q-01..11），fixed=17 / accepted=16 / open=3；validator 绿灯、self-test 证明坏件必红 |

## 1. 改了/新增了哪些文件

CI / 配置
- `.github/dependabot.yml` — 增加 ⑦ nuget 段（4 个目录，weekly，prefix ci，labels dependencies，minor/patch 分组）；头部覆盖纪律注释补 nuget。
- `.github/workflows/coverage.yml` — 追加 job `windows-dotnet-coverage`（不改 `core-coverage` 口径契约）。
- `.github/workflows/app-native.yml` — 只在 Windows 静态门 pytest 行追加 5 个新测试文件（`test_windows_ops_registered.py` 也补进同一行）。
- `desktop/tests/test_dependabot_contract.py` — `ECOSYSTEMS` 加 `nuget`；`expected_surfaces()` 从受跟踪的含 `<PackageReference>` 的 csproj 目录推导 nuget 面；新增 `test_nuget_surfaces_derived_from_package_reference_csproj`；mutation self-test 增加「删 nuget 面必报」。

脚本（均为新增，LF/UTF-8）
- `scripts/windows_csharp_coverage.py` — 解析 Cobertura、定位最新 `coverage.cobertura.xml`、`--check`（阈值 + ratchet + fail-closed）、`--summary-json`、`--self-test`。
- `scripts/windows_gates_freshness.py` — 只读 freshness/同源/tally/完整性检查。
- `scripts/windows_docs_stats.py` — 从代码/baseline 生成页数、导航、按钮、测试项目等数字；`--check` / `--write` / `--self-test`。
- `scripts/windows_risk_ledger.py` — risk.json schema + 状态约束 + 来源完整性；`--check` / `--summary` / `--self-test`。

C# 覆盖工程（在 `app/tests` 下，遵守本代理写权限）
- `app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj` — net8.0 xunit 工程，`<Compile Include=../../windows/tests/NFStudio.CoreClient.Tests/CoreResponseTests.cs Link=...>`（不复制测试逻辑），`coverlet.collector 6.0.0` + Test.Sdk 17.11.1 + xunit 2.9.2 + xunit.runner.visualstudio 2.8.2，ProjectReference `NFStudio.CoreClient`。
- `app/tests/windows_csharp_coverage/Directory.Build.props` — 把 `BaseOutputPath`/`BaseIntermediateOutputPath` 重定向到 `app/windows/build/coverage-tests/`（gitignored）。原因：`app/tests/test_text_hygiene.py` 递归扫 app/tests 且**不跳过 bin/obj**，dotnet 生成的 CRLF `.json/.txt` 会让它红；重定向后 app/tests 下不再落构建物。
- `app/tests/windows_csharp_coverage/README.md` — 用法/范围说明。

pytest 包装（新增）
- `app/tests/test_windows_csharp_coverage.py`（self-test；baseline 形状；0-hit XML 必拒；>floor XML 必过；缺失 XML fail-closed）
- `app/tests/test_windows_docs_stats.py`
- `app/tests/test_windows_gates_freshness.py`（3 个常规测试 + 1 个 `@pytest.mark.xfail(strict=False)` 的 advisory）
- `app/tests/test_windows_risk_ledger.py`

results 新文件
- `results/app/WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json`
- `results/app/WINDOWS_IADE_DOCS_STATS-2026-12-23.json`（由 `windows_docs_stats.py --write` 生成）
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json`（G-08；放在审计目录根部，而非蓝图示例的 `DEBT_LEDGER/risk.json` 子目录）
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-CI-REPORT.md`（本文件）

## 2. G-04 · C# coverage — 做了什么 / 阻塞 / 怎么收尾

做了什么
- 新增覆盖工程（见上）与 `scripts/windows_csharp_coverage.py`。evaluator 读 `<coverage line-rate lines-covered lines-valid branch-rate …>`，`--check` 条件：schema 对、`lines_valid>0`、`line-rate% >= max(min_line_rate_percent, measured.line_rate_percent)`；任何缺失/坏 XML/坏 baseline 都非 0。
- `coverage.yml` 新 job `windows-dotnet-coverage`（windows-latest，timeout 20，setup-dotnet 8.0.x）：`dotnet test … -c Release --collect "XPlat Code Coverage" --results-directory $env:RUNNER_TEMP/csharp-coverage --logger trx` → `python scripts/windows_csharp_coverage.py --check --results-dir … --summary-json …` → `if: always()` 上传 `windows-csharp-coverage`（含 coverage.cobertura.xml + trx + summary，retention 7）。两个 action SHA 分别复用同 workflow/app-native 已固定的 checkout/setup-dotnet/upload-artifact 值；`test_ci_supply_chain.py` 通过。
- 本机离线 restore 可行：`dotnet restore … --source "C:\Program Files (x86)\Microsoft SDKs\NuGetPackages"`（该离线源有 `coverlet.collector 6.0.0`；nuget.org 本机 20s 超时不通）。restore exit 0，build exit 0。

本机实测被什么挡住（不是假绿）
- 原 `NFStudio.CoreClient.Tests` 与新工程运行 `dotnet test` 都崩在同一处：testhost 17.11.1 `DefaultEngineInvoker.SetParentProcessExitCallback` → `Process.EnableRaisingEvents` → `OpenProcess` 父进程 `Win32Exception (5): 拒绝访问`（vstest.console pid）。`dotnet vstest`、VS 的 `vstest.console.exe` 结果相同；pwsh 子进程能正常打开父进程句柄（已做对照实验）。
- 变通尝试：用 SDK 9.0.321 的 testhost 17.14.2 覆盖输出 + runtimeconfig `MSTest.EnableParentProcessQuery=false` → 2 个测试通过，但 `coverlet.collector 6.0.0` 报 `Hits file:'…NFStudio.CoreClient_<guid>' not found for module` → cobertura `line-rate=0 / lines-covered=0 / lines-valid=68`（29+ 个 branch 同理 0）。这是**测试宿主替换后的假 0**，不是覆盖事实；evaluator `--check` 对它返回 1（`line-rate 0.00% < floor 20.00%`）。
- 因此 baseline `measured.*` 全为 `null`（`status: not-measured-locally` + blocker 文字），没有把 0% 或估计值写成 measured。

阈值与收尾
- `min_line_rate_percent = 20.0` 是**静态分析下限占位**：两个 [Fact] 走 `CoreResponse.Parse`（14 个可覆盖行中预计 13 行）+ 记录 getter ≈ 15/68 ≈ 22%；向下取整到 20% 作为首版下限。`threshold_basis` 字段明确写了 provisional / not instrumented。
- 第一次 CI 成功跑出 cobertura 后：把 `measured.line_rate_percent / lines_covered / lines_valid / branch_rate_percent` 与 `measured.status` 回填到 baseline（人审 diff）；之后 ratchet 取 max(threshold, measured)。在此之前 CI 的 `--check` 用 20% 下限，若实测 <20% 会 fail-closed（届时先查原因，不要下调）。
- 范围缺口：只有 CoreClient 被量；App.Core / App / smoke 是 console exe，不是 vstest 工程，无 xunit 套件 => 未测。要量化 App.Core 需另立工程/改测试框架，超出本轮。

## 3. G-05 · NuGet 依赖治理

- `.github/dependabot.yml` 新增 4 个 nuget directory（`dependabot` 的 nuget 生态不递归子目录）：`/app/windows/src/NFStudio.App`、`/app/windows/src/NFStudio.App.Core`、`/app/windows/tests/NFStudio.CoreClient.Tests`、`/app/tests/windows_csharp_coverage`；weekly、open-pull-requests-limit 5、commit-message prefix `ci`、labels `[dependencies]`、`nuget-minor-patch` 分组（只收 minor/patch，major 单独进 PR）。
- 契约门同步（lead 批准的最小改动）：`desktop/tests/test_dependabot_contract.py`：`ECOSYSTEMS` 加 `nuget`；`expected_surfaces()` 对受跟踪文件里含 `<PackageReference>` 的 `.csproj` 推导 `(nuget, /目录)`；新增测试断言 3 个已知目录被推导；mutation 自证删 nuget 面会「缺跟进」。新覆盖工程的 csproj 现在未被 git 跟踪，提交后会被自动推导；dependabot 已提前登记该目录（目录已存在）。
- 验证：`yaml.safe_load` 通过；`pytest desktop/tests/test_dependabot_contract.py test_coverage_workflow_contract.py test_ci_supply_chain.py test_ci_diagnostics.py -q` → **33 passed**。
- 未做（挂账）：`packages.lock.json`（需给 csproj 加 RestorePackagesWithLockFile/锁定，且会改 app/windows/src 或 tests 的既有工程——不在本代理写权限）、`dotnet list package --vulnerable --include-transitive`（本机不通网）、SBOM。蓝图验收的「CI 有对应 job；PR 自动」只完成了自动跟进面，漏洞审计 job 未加。

## 4. G-06 · GATES / SELF_AUDIT freshness（只读，未伪造）

- `scripts/windows_gates_freshness.py` 只读 `app/results/GATES.json`、`app/results/SELF_AUDIT.json`、`app/gates/gates.json`，从不写 GATES。检查：schema；`GATES.head == SELF_AUDIT.head == git rev-parse HEAD`；`GATES.self_audit == SELF_AUDIT.summary`；dimensions/open_items 完全相等；open_items 每项有 owner；`GATES.gates` tally 可由 `GATES.results` 重算出来；`app/gates/gates.json` 的每个 gate 都出现在 `GATES.gates`（验收「gates 只剩 QA8」为不完整）。
- 当前实测输出（必须如实记录）：
  - `git HEAD = 2fb58146c955163e99d7c6ed5d8b9d69cf560967`
  - `GATES.head = SELF_AUDIT.head = 5ab6cba2a2640f789790c5ab494d921d9f77eee9` → stale against HEAD（两条 ISSUE）
  - `gates present = QA8`；`gates missing = QA0..QA7` → ISSUE `GATES incomplete`
  - `GATES.self_audit` 与 `SELF_AUDIT.summary`、dimensions、open_items 是同一份（这条不报）；open_items=S3,S15,S19 均有 owner。
  - `--check` exit=1；`--self-test` exit=0（验证 stale head / summary 漂移 / tally 谎报 / 部分运行 / 缺 owner / 空 HEAD 都会被报）。
- `app/tests/test_windows_gates_freshness.py`：self-test 通过、只读 JSON 报告不修改 GATES.json、`test_report_names_stale_head_when_stale` 通过；`test_gates_freshness_green_currently_stale` 标 `@pytest.mark.xfail(strict=False)`，原因写在 decorator 里 = 当前 stale + lead 决定先 advisory。
- 按 lead 决定**没有**把 freshness 检查接成阻塞 CI（也未改 run_gates）。刷新路径（待你执行）：真实跑 `python app/gates/run_gates.py`（它会用同一轮写 GATES.json + SELF_AUDIT.json 的 head；`run_gates.py::_head()` 已存在）→ 再跑 `python scripts/windows_gates_freshness.py --check` 应绿 → 之后可把该检查接为阻塞并去掉 xfail。本代理未在本机运行 run_gates（耗时/写 app/results 既有文件，超出权限，也不允许假刷新）。

## 5. G-07 · 文档数字单一来源

- `scripts/windows_docs_stats.py`：`collect()` 直接读代码（`Pages/*.xaml`、MainWindow.xaml/.xaml.cs、app/windows/tests/*.csproj、app/tests/test_windows_*.py 等），读 README 与 `WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`；`--check` 校验 README 的「N 页」「N 个测试项目」「N 个可执行冒烟」、旧名 `WorkbenchSmoke` 不得出现、baseline.ui.{pages,main_window_buttons,page_buttons} 与代码一致；`--write` 写快照；`--self-test` 证明页数/测试数/冒烟数/旧名/baseline 漂移都会被报。
- 当前值：pages=82、xaml_files=84、nav_targets=76、main_window_buttons=77、page_buttons=685、page_x_uid=0、test_projects=8、smoke_projects=6、executable_test_projects=7、app_test_files=311（原 baseline 记 307；该字段不在 ratchet `_flat` 内，只是快照）。`--check` → ok（exit 0）。
- 快照：`results/app/WINDOWS_IADE_DOCS_STATS-2026-12-23.json`（generated_at/head/stats/issues/advisories）。
- advisory（不阻塞）：README 的静态门命令只列 6 个旧测试，缺 `test_windows_doc_numbers.py`、`test_windows_ops_registered.py` 与本轮 4 个新测试（共 6 个文件名）。README 不在本代理允许写路径（app/windows/README.md），所以仅在快照 advisories 与本报告记录；建议 lead 后续把那行命令补全。

## 6. G-08 · 结构化风险台账

- 文件：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json`（schema `nf-windows-risk-ledger/1`）。每条含 `id, severity, found_at, commit, status, owner, evidence, deadline, accept_reason`（外加 `title/fix_note/residual/note` 说明）。`commit` = 审计基线 `5ab6cba2a2640f789790c5ab494d921d9f77eee9`，不是修复 commit；`generated_at/head` 记录生成时点。
- 汇总：**36 条 = fixed 17 / accepted 16 / open 3**；severity S0=1, S1=8, S2=23, S3=4。
  - FIXED（17）：SR-01,02,03,04,07,08,09,11,13,14,15,16,18,19,21 + Q-01, Q-04。
  - ACCEPTED（16，带 accept_reason + deadline，均为部分修复/残余风险）：SR-05,06,10,17,20,22,24 + Q-02,03,05,06,07,08,09,10,11。
  - OPEN（3，均 owner=lead）：SR-12（PackInstaller verify→copy TOCTOU，S3）、SR-23（DiffLines 整表 LCS，S2）、SR-25（性能核查未动，S3）。
- 证据来源：`REMEDIATION-2026-12-21.md`、`DEBT_LEDGER-2026-12-21.md`、`findings-security-reliability.md`、security-backlog 的最终 SR 清单与它的 `SUBAGENT-SECURITY-REPORT.md`、当前 `app/windows/tests/NFStudio.App.Core.Tests/Program.cs` 与 `SecurityRegressions.cs`（SecurityRegressions 的 7 组回归：RedactionAndLogs、ReceiptAndSigning、ConsentGates、RootLock、JobsAndBatchCancel、ZipRollbackAndBackupRestore、MaintenancePreservesUserBackups）。SR-15/SR-16 的 evidence 是源文件锚点 + UiSmoke/ConsentGates（没有专门新增单测）。
- `scripts/windows_risk_ledger.py --check`：schema/必填/唯一 id；`open` 必有 owner；`fixed` 必须 evidence 非空、每个 evidence path 存在、至少一条含 test 的路径（test(s)/…）；`accepted` 必有 accept_reason + deadline；evidence path 对所有状态都必须存在；还从 findings（SR）与 DEBT_LEDGER（Q）解析全部旧账 id 要求都在台账里。self-test 证明 fixed 无 evidence、open 无 owner、accepted 无 reason/deadline、evidence 路径缺失、fixed 无 test 路径、重复 id、漏来源 id 都会红。
- 注意：`deadline` 统一填了 `2027-03-31`（我建议的下一季度评审点，**并非已获批准**）；可改。accepted 的残余说明在 `residual` 里，逐条可读。状态为生成时点快照（含 security-backlog 未提交的工作树改动）；若其后续再改源码/测试，请复跑 `python scripts/windows_risk_ledger.py --check` 并更新。

## 7. 最终复跑证据（本机，本轮最后一次）

- 既有 Windows 静态门 + 新增 4 个测试：`python -m pytest <app/tests/test_windows_*.py 全部 11 个文件> -q` → **44 passed, 1 xfailed in 14.62s**（xfailed = G-06 advisory stale gate）。PowerShell 不会展开通配符，需用文件列表；命令见下文。
- `python scripts/windows_internal_quality_ratchet.py --check` → **ok (20 metrics <= baseline)**（empty_catch=6, task_run=8, async_void=44, max_lines=143, new_core_error=97, null_forgiving=356）。
- `python scripts/windows_risk_ledger.py --check` → ok（36 items, fixed 17 / accepted 16 / open 3）。
- `python scripts/windows_docs_stats.py --check` → ok；self-test ok。
- `python scripts/windows_csharp_coverage.py --self-test` → ok；对本机 0-hit cobertura `--check` → exit 1（被 floor 拒）。
- `python scripts/windows_gates_freshness.py --self-test` → ok；`--check` → exit 1（stale，真实状态）。
- 契约：`pytest desktop/tests/test_dependabot_contract.py desktop/tests/test_coverage_workflow_contract.py desktop/tests/test_ci_supply_chain.py desktop/tests/test_ci_diagnostics.py -q` → **33 passed**；`test_l3_frozen_contract.py` 也在前一次合并运行中通过（该次只有 text_hygiene 失败）。
- `yaml.safe_load` 三个被改 workflow/dependabot 文件 → ok。
- `python -m pytest app/tests/test_text_hygiene.py -q` → **1 failed, 3334 passed**：唯一失败是无关的 `app/fixtures/capability-index/verified-examples.json`（CRLF，工作树已由别的代理改成 `M`；不在本代理允许写路径，未动）。本代理新增/修改的所有文件 LF/UTF-8 检查通过（包括重定向构建物之后 app/tests 下无 bin/obj）。

复跑命令（PowerShell）：
```powershell
$files = Get-ChildItem app/tests -Filter 'test_windows_*.py' | Sort-Object Name | ForEach-Object { $_.FullName }
python -m pytest @files -q
python scripts/windows_docs_stats.py --check
python scripts/windows_risk_ledger.py --check
python scripts/windows_gates_freshness.py --check
python scripts/windows_csharp_coverage.py --self-test
```

## 8. 遗留 / 阻塞（需要 lead 或后续轮处理）

1. **G-04 实测值与阈值**：本机无法跑通 `dotnet test`（testhost 17.11.1 打开 vstest.console 父进程被拒，Win32Exception 5；换 SDK testhost 得到 hits-file-missing 的假 0）。需由 CI（GitHub windows-latest，正常 testhost 17.11.1）首次产出 cobertura，审阅后回填 baseline.measured.*；阈值当前只是 20% 静态下限。若 CI 首次实测也命中 `Hits file not found`（coverlet.collector 6.0.0 与 Test.Sdk 17.11.1 的组合问题），需要把 Test.Sdk 升到 17.12+ 或换 coverlet 版本——届时如实处理，不要调低阈值造绿。
2. **G-05 余项**：`packages.lock.json`（需改 csproj，本代理无权）、`dotnet list package --vulnerable --include-transitive` 的审计 job（本机无网未验）、SBOM。
3. **G-06**：GATES/SELF_AUDIT 仍 stale（head=5ab6cba，缺 QA0..QA7）。需真正跑 `app/gates/run_gates.py` 刷新后，把 freshness 检查从 advisory 升为阻塞（去掉 xfail、接 CI）。本代理不伪造、不代跑。
4. **G-07 advisory**：`app/windows/README.md` 的静态门命令漏列 6 个测试文件（doc_numbers、ops_registered + 本轮 4 个）；README 不在允许写面，未改。
5. **text_hygiene 无关失败**：`app/fixtures/capability-index/verified-examples.json` 为 CRLF（别的代理改动后未转 LF），本代理未动；需要由该文件 owner 处理。
6. 风险台账的 accepted deadline（2027-03-31）为建议值；SR-05/06/10/17/20/22/24 与 Q 系列残余都是部分修复，非 fully fixed。

## 9. 设计偏差（如实）

- C# coverage 工程放在 `app/tests/windows_csharp_coverage/` 而不是给 `app/windows/tests/NFStudio.CoreClient.Tests.csproj` 加 PackageReference：受本代理写权限限制（不得改 app/windows/** 既有文件）；采用「链接既有测试源 + coverlet.collector」避免复制测试逻辑。构建输出经 Directory.Build.props 重定向到 `app/windows/build/coverage-tests/`，因为 text_hygiene 会扫 app/tests 下生成物。
- G-04 阈值不是仪器实测值，而是标注清楚的 provisional 静态下限（20%）；measured.* 保持 null 直到 CI 首次真实产出。这满足「不假绿」，但离「先量再定阈值」还差 CI 那一步。
- G-06 按 lead 最新决定是只读脚本 + xfail advisory，没有加阻塞 CI job；`run_gates.py` 本身已有 `_head()` 写 head，未改它。
- risk.json 放在审计目录根部（蓝图 §1 写「DEBT_LEDGER/risk.json」；本代理取 `WINDOWS_IADE_AUDIT-2026-12-21/risk.json`，并在台账 source/header 说明）。validator 发现位置变化时 `--ledger` 可指定。
- 无既有 gate/阈值被削弱；未改 app/windows/src、app/core/src、既有 REMEDIATION。
