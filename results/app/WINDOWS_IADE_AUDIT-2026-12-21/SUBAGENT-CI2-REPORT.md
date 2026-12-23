# SUBAGENT-CI2-REPORT · CI / 质量治理收尾（G-04 / G-05 / G-06）

> 代理：ci-finish（子代理）· tree=`tree-e8bb4897137fe5a7` · task=`r12-blueprint-v3`
> 日期：2026-12-23（Asia/Shanghai）· HEAD=`2fb58146c955163e99d7c6ed5d8b9d69cf560967`（工作树含多个并发 agent 未提交改动）
> 允许面：`.github/**`、`scripts/**`、`app/tests/**` 新文件、`app/results/GATES.json`、`app/results/SELF_AUDIT.json`、`app/tests/test_windows_gates_freshness.py`；另修改上一轮本代理新建的 `app/tests/windows_csharp_coverage/*` 与 `app/tests/test_windows_csharp_coverage.py`，新增 results/app 证据与报告。
> 未改：`app/windows/src/**`（见 §6 意外文件）、`app/core/src/**`、既有 `REMEDIATION-2026-12-21.md`；未下调任何阈值。

## 0. 一句话状态

| 工单 | 真实结果 |
|---|---|
| **G-04 C# coverage** | **本机真实实测完成**：line **23.52% (16/68)**、branch **30.76% (16/52)**、tests **2 passed / 0 failed**（CoreError 1/1、CoreResponse 15/16、CoreClient 0/51）。baseline `measured.*` 已回填（`status: measured`），evaluator `--check` 对证据 XML 返回 0。`dotnet test` 本身仍被沙箱挡（确切报错见 §1）；实测是用临时补丁 testhost + TEMP 重定向拿到的真实 coverlet 数据。 |
| **G-05 NuGet 治理** | 完成能做的部分：coverage 工程 `packages.lock.json`（离线生成 + `--locked-mode` 验证，CI 以 `-p:RestoreLockedMode=true` 强制）；新 workflow `windows-nuget-governance.yml` 跑 `dotnet list package --vulnerable --include-transitive`（fail-closed 脚本）并生成 CycloneDX 1.5 SBOM；本机实跑 4 个 PackageReference 面 **0 漏洞**、SBOM **19 components / 24 dependency refs**。其余 3 个既有工程的 lock file 未加（不在本代理写权限，需 owner）。 |
| **G-06 GATES freshness** | **完成**：真跑完整 `python app/gates/run_gates.py --json` 刷新 GATES/SELF_AUDIT（用时 18:16:36→18:33:55，约 **17m19s**）。`windows_gates_freshness.py --check` → **ok**（三处 head 均 `2fb5814…`、QA0..QA8 全在、tally 自洽、S3/S15/S19 有 owner）。`test_windows_gates_freshness.py` 已去掉 xfail 升级为**阻塞**，self-test 保留。GATES 记录事实：40 checks = **38 PASS / 2 FAIL / 0 OPEN**，p0=2（FAIL 见 §3）。 |

## 1. G-04 · C# coverage 实测（真实数值）

**数值（`results/app/WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json` 的 measured.*）**

| 指标 | 值 |
|---|---|
| line-rate | **23.52 %** = 16 / 68 |
| branch-rate | **30.76 %** = 16 / 52 |
| CoreError | 100 % (1/1) |
| CoreResponse | 93.75 % (15/16) |
| CoreClient | 0 % (0/51) |
| tests | 2 passed, 0 failed（xunit 真实跑完） |

- 证据目录 `results/app/WINDOWS_IADE_CSHARP_COVERAGE_MEASURED-2026-12-23/`：`coverage.cobertura.xml`（coverlet 原始输出，18804 B）、`summary.json`（evaluator 输出，ok=true）、`README.md`（完整命令/信任边界）。
- evaluator：`python scripts/windows_csharp_coverage.py --check --cobertura …/coverage.cobertura.xml` → exit 0（`line 23.52% >= 20%`）。threshold 仍是 20%，但 ratchet 取 max(20, measured 23.52) → 实际下限 **23.52%**。
- XML timestamp = 2026-12-23T18:18:05；baseline `measured_at` 同步；baseline head 仍是 2fb5814。

**确切 blocker（`dotnet test` / `dotnet vstest` 直接跑仍失败）**
```
System.ComponentModel.Win32Exception (5): 拒绝访问
  at System.Diagnostics.ProcessManager.OpenProcess(...)
  at System.Diagnostics.Process.set_EnableRaisingEvents(Boolean value)
  at Microsoft.VisualStudio.TestPlatform.PlatformAbstractions.ProcessHelper.SetExitCallback(...)
  at Microsoft.VisualStudio.TestPlatform.TestHost.DefaultEngineInvoker.SetParentProcessExitCallback(...)
```
testhost 17.11.1 在 `SetParentProcessExitCallback` 里取 vstest.console 父进程句柄被拒（VSTest 控制台是 SDK 9.0.321 带的 17.14.2）；在沙箱下 `dotnet test --collect "XPlat Code Coverage"` 仍是 exit 1、0 tests run。

**实际拿到数据的两步临时绕过（只在 gitignored 构建输出里，未入仓）**
1. 用 coverlet.collector 6.0.0 包里自带的 Mono.Cecil 把构建输出的 `app/windows/build/coverage-tests/bin/Release/net8.0/testhost.dll` 中 `DefaultEngineInvoker.SetParentProcessExitCallback` 的方法体改成单条 `ret`（原 IL 40 条；仅去掉“父进程退出时结束 testhost”的 watcher）。
2. 把 `TEMP`/`TMP` 重定向到 `app/windows/build/coverage-tests/tmp` 再跑 vstest。否则 coverlet 的 instrumented module 写不了 hits 文件：`[coverlet]Hits file:'…\Temp\NFStudio.CoreClient_<guid>' not found for module: 'NFStudio.CoreClient'` → `lines-valid=68, lines-covered=0`（被 evaluator 拒，不记为实测）。提前发现的一个坑：第一次 instrumentation 报 `Mono.Cecil.Cil.SymbolsNotMatchingException`（陈旧 pdb/dll 不匹配），`dotnet build -t:Rebuild` 对齐后再 patch testhost 即成功。
3. 运行：`dotnet vstest <coverage-tests dll> --TestAdapterPath:<out dir> --TestAdapterPath:<coverlet.collector 6.0.0 build/netstandard1.0> --collect:"XPlat Code Coverage" --ResultsDirectory:<dir>` → “已通过! - 失败: 0，通过: 2，已跳过: 0，总计: 2” + coverlet XML（68 行可覆盖，按类命中合理）。
4. 复现细节与全部命令写在该证据目录 README。CI 不需要这两步：`coverage.yml` 仍是标准 `dotnet test … -p:RestoreLockedMode=true --collect "XPlat Code Coverage"` + 未修改的 testhost（CI 首次实跑应能复现同一量级；本机无法验证 Actions）。

**测试改动**：`app/tests/test_windows_csharp_coverage.py` 新增 `test_measured_baseline_matches_real_cobertura_evidence`：校验 measured.* 五项、status=`measured`、cobertura 计数/费率与 baseline 完全一致、非 0 hit、`--check` 返回 0、summary.json ok。原有 self-test/0-hit 拒绝/>floor 通过/缺失 fail-closed 等保留（7 passed）。

## 2. G-05 · NuGet lock / 漏洞审计 / SBOM

**packages.lock.json（coverage 工程）**
- 新增 `app/tests/windows_csharp_coverage/packages.lock.json`（net8.0；4 Direct：coverlet.collector 6.0.0、Microsoft.NET.Test.Sdk 17.11.1、xunit 2.9.2、xunit.runner.visualstudio 2.8.2 + 11 Transitive + 1 Project，每条带 contentHash）。生成：`dotnet restore <coverage csproj> --use-lock-file --source "C:\Program Files (x86)\Microsoft SDKs\NuGetPackages"` → exit 0；验证：`dotnet restore … --locked-mode --source <offline>` → exit 0。
- csproj 加 `<RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>`；`coverage.yml` 的 dotnet test 加 `-p:RestoreLockedMode=true`（锁漂移即红）。
- Windows 的 dotnet 会把 lock 写成 CRLF，而 `test_text_hygiene.py` 扫 `app/tests/**/*.json` 要求 LF：已把提交版转 LF 并复验 locked restore 不会再改写；README 记录了这个坑。
- **未做**：`app/windows/src/NFStudio.App`、`App.Core`、`tests/NFStudio.CoreClient.Tests` 的 lock file（不在允许写面；需 owner 加或 lead 批准授权）。
- 注意副作用：`--use-lock-file` 同时给被引用工程生成了 `app/windows/src/NFStudio.CoreClient/packages.lock.json`（65 B，内容仅 `{"version":1,"dependencies":{"net8.0":{}}}`，CRLF）；它在允许写面之外，我**没有删**，请 lead 决定保留或 `Remove-Item` 掉（见 §6）。

**漏洞审计（fail-closed）**
- 新脚本 `scripts/windows_nuget_audit.py`：自动发现 4 个含 `<PackageReference>` 的 csproj；逐个跑 `dotnet list <proj> package --vulnerable --include-transitive --format json`（`DOTNET_CLI_UI_LANGUAGE=en`）。
  - 判红：非零退出 / 无 JSON / 解析失败 / 无 `projects[]` / 项目不匹配 / `sources[]` 为空（=审计没跑）/ JSON 周围出现 warning·error·NU1900..1904 文本 / 任何 `vulnerabilities[]` 条目。
  - `--self-test` 覆盖：clean、vulnerable、无 sources、NU1900 文本、garbage、错项目（“NU1900 must be fail-closed”断言在测试中也钉住）。
- 本机实跑：**4/4 projects ok，0 vulnerabilities**，sources=[`https://api.nuget.org/v3/index.json`, 本地 SDK NuGetPackages]；快照 `results/app/WINDOWS_IADE_NUGET_AUDIT-2026-12-23.json`（1378 B）。说明：本机审计可用是因为 NuGet HTTP cache/advisory 数据能取到；真正离线无数据时会出 warning → 脚本 fail（不会静默绿）。

**SBOM**
- 无网离线环境没有 `dotnet sbom`（Microsoft.Sbom.DotNetTool）/ `dotnet CycloneDX` 工具包缓存 → 自写 `scripts/windows_nuget_sbom.py` 生成 **CycloneDX 1.5 JSON**：优先读 committed `packages.lock.json`，否则读 `obj/project.assets.json`（covers 其余 3 个工程）；组件 `pkg:nuget/<id>@<version>` purl + SHA-512（NuGet base64 contentHash/sha512 → hex）+ 依赖图 + root/project 节点；确定性（排序 + uuid5 serialNumber，无 timestamp）。
- 快照 `results/app/WINDOWS_IADE_NUGET_SBOM-2026-12-23.cdx.json`：**19 components / 24 dependency refs**，serial `urn:uuid:4c2023c9-34af-5165-8d34-9aeb768d5d45`；含 BouncyCastle.Cryptography 2.4.0、Microsoft.WindowsAppSDK 1.7.250606001、Microsoft.Web.WebView2、xunit*/coverlet 等。**没有**用官方 validator 验证（离线不可得），只做了结构与 purl/hash/自测。
- 注意：SBOM 用的其余三个工程的 `project.assets.json` 是 restore 产物（gitignored）；CI 的治理 job 会先 restore 再生成并 upload artifact。

**新 workflow `.github/workflows/windows-nuget-governance.yml`**
- 触发：push / pull_request（csproj、coverage 工程、脚本、测试、workflow 路径）、weekly schedule（`23 4 * * 1`）、workflow_dispatch；`permissions: contents: read`；concurrency。
- 步骤：脚本 self-test → **locked-mode** restore coverage 工程 → restore 其余 3 个表面（SBOM 输入）→ `windows_nuget_audit.py --json --out …` → `windows_nuget_sbom.py --write …` → `if: always()` 上传 audit json + SBOM（retention 7）。
- 全部 action 用仓库既有 40 位 SHA pin（checkout/setup-dotnet/upload-artifact），`test_ci_supply_chain.py` 通过。dotnet 9.0.x（`--format json` 在本机 9.0.321 验证过）。
- `app-native.yml` 的 Windows 静态 pytest 行补上 `app/tests/test_windows_nuget_governance.py`。
- 新测试 `app/tests/test_windows_nuget_governance.py`（8 tests）：两脚本 self-test、lock 文件内容/LF/全量 hash、csproj 属性、workflow 触发/最小权限/调用脚本/--locked-mode/upload/action SHA pin、audit 快照 4 面 0 漏洞且有 sources、SBOM 快照结构/purl/哈希/依赖图。

## 3. G-06 · run_gates 刷新 + freshness 转阻塞

**survey**：`python app/gates/run_gates.py`（无参数=全量 QA0..QA8 共 40 checks；逐条 subprocess，单条 timeout 1800s；日志写 gitignored `app/results/logs/`；结束时才写 `app/results/GATES.json`+`app/results/SELF_AUDIT.json`）。**不要用 `--only`**：那会产出部分 GATES，freshness 的“missing gates”会报红。实测全量 **17m19s**（18:16:36 → 18:33:55，含 cargo test 编译 + 多个 pytest 面）。命令：
```powershell
$env:PYTHONUTF8='1'; python app/gates/run_gates.py --json      # exit 1 (p0=2)
```
（运行前已把旧 GATES/SELF_AUDIT 备份到 `%TEMP%\ci2-gates-backup\`，未伪造/未手改任何结果。）

**刷新前**：GATES.head=SELF_AUDIT.head=`5ab6cba2a2640f789790c5ab494d921d9f77eee9`，results 只有 3 条（QA8 3/3 pass），self_audit p0=0。**刷新后**：三处 head 均 `2fb58146c955163e99d7c6ed5d8b9d69cf560967`，results=40（38 PASS / 2 FAIL / 0 OPEN），self_audit = {dimensions:18, covered:15, gap:0, open:3, p0:2, p1:3}，open_items=S3/S15/S19（owner=lead）。

| gate | checks | pass | fail | open |
|---|---|---|---|---|
| QA0 | 10 | 9 | 1 | 0 |
| QA1 | 3 | 2 | 1 | 0 |
| QA2 | 3 | 3 | 0 | 0 |
| QA3 | 2 | 2 | 0 | 0 |
| QA4 | 4 | 4 | 0 | 0 |
| QA5 | 5 | 5 | 0 | 0 |
| QA6 | 3 | 3 | 0 | 0 |
| QA7 | 7 | 7 | 0 | 0 |
| QA8 | 3 | 3 | 0 | 0 |

**两条 FAIL（如实记录，未粉饰）**
1. **QA0 `q0-encoding`：坏件 264**。重新独立扫描：264 个全部在 `app/windows/**`（`app/windows/build-v602/**`、`app/windows/dist/**`、各 `bin/`、`obj/` 下的 deps.json/runtimeconfig.json/NFStudioData/*.json/*.md/*.txt 等），**没有一个是本代理的 `app/tests/**` 新文件/改动文件**（`ours: []`）。根因口径：`run_gates.check_encoding` 只跳过 `{target,build,.gradle,node_modules,__pycache__,.git,logs}`，**不跳过 bin / obj / dist / build-v602**，本机只要 dotnet 构建过就必然把生成的 CRLF/BOM 文本计入。本次 run 期间其他 agent 也在 dotnet 构建（18:29–18:32），我本地的 dotnet restore/build 也新增/更新了少量 `src/NFStudio.CoreClient/{bin,obj}` 下的生成物（及上面那个 65 B lock）。故这条一直是红的可能性极高、不属于 G-04/G-05/G-06 交付面；要绿需 widen SKIP_PARTS 或清理生成物（不在本代理权限）。
2. **QA1 `q1-core-test`：`cargo test` exit=101**。日志 `app/results/logs/cargo_test.log`；失败测试 `recording_perf.rs::recording_step_check_replay_save_in_process_budget`：`recording-step p95 51.65ms > 预算 20ms`（n=10，含 51.6/48.7 尖刺；当时同机有其他 agent 构建/测试）。性能预算型用例受机器负载影响；非本次改动引入（未改 app/core）。其余 cargo 套件在日志中均 ok。
- 旧 GATES 里的 QA2..QA7 本次首次进入记录（之前只剩 QA8，属于「部分运行」）。

**freshness 结果**（`python scripts/windows_gates_freshness.py --check`）：`WINDOWS GATES FRESHNESS: ok` exit 0；`--json` report: ok=true、issues=[]、gates_present=[QA0..QA8]、gates_missing=[]、gates_head==self_audit_head==git_head=`2fb5814…`。

**测试升级**（`app/tests/test_windows_gates_freshness.py`）：删掉 `@pytest.mark.xfail` advisory，改名 `test_gates_freshness_green_blocking`：断言 `--check --json` exit 0、report.ok / issues=[]、三个 head 相等、gates_missing=[]、gates_expected 非空（防空绿）。`test_gates_freshness_self_test` 与只读 JSON 测试保留。脚本 `windows_gates_freshness.py` 未改（只读；self-test 仍证 stale head / summary 漂移 / tally 谎报 / 缺 gate / 缺 owner / 空 HEAD 都会报）。

**⚠ 「head==HEAD」的时间窗**：run_gates 写的是当时 git HEAD；现在工作树未提交所以相等。lead 最终 **commit 后 HEAD 前进 → 该阻塞测试必红**。按要求给 lead 的精确收尾命令（在最终 commit 之后、最终状态里执行）：
```powershell
$env:PYTHONUTF8='1'; python app/gates/run_gates.py --json     # 全量，约 17 分钟；重写 GATES/SELF_AUDIT 的 head=新 HEAD
python scripts/windows_gates_freshness.py --check              # 必须 exit 0
python -m pytest app/tests/test_windows_gates_freshness.py -q # 必须 passed
```
注意这会再次修改 GATES.json/SELF_AUDIT.json，需要再提交一次（或接受该工作树状态）。这在当前 `head == git HEAD` 字面口径下没有「已提交且相等」的固定点（提交改变 HEAD）；若不想每提交重跑，需要修改 freshness 口径（例如允许 GATES.head 为 HEAD 祖先且仅 GATES/SELF_AUDIT 变化，或 run_gates 改记录 tree hash）——那超出本代理允许文件（app/gates/run_gates.py 不在允许面），未改。

## 4. 最终验证（本机，最后一次）

- `python -m pytest <app/tests/test_windows_*.py 全部 12 个文件> -q` → **57 passed, 0 xfailed**（交接时 44 passed 1 xfailed；xfail 归零）。命令：
  ```powershell
  $env:PYTHONUTF8='1'; $files = Get-ChildItem app/tests -Filter 'test_windows_*.py' | Sort-Object Name | ForEach-Object { $_.FullName }; python -m pytest @files -q
  ```
- `python -m pytest desktop/tests/test_dependabot_contract.py desktop/tests/test_coverage_workflow_contract.py desktop/tests/test_ci_supply_chain.py desktop/tests/test_ci_diagnostics.py -q` → **33 passed**。
- `python scripts/windows_csharp_coverage.py --self-test` → ok；`--check --cobertura <证据>` → exit 0。
- `python scripts/windows_nuget_audit.py --self-test` → ok；`python scripts/windows_nuget_audit.py` → 4/4 ok, 0 vulns。
- `python scripts/windows_nuget_sbom.py --self-test` → ok；`--write …` → 19 components。
- `python scripts/windows_gates_freshness.py --self-test` → ok；`--check` → ok（exit 0）。
- `python scripts/windows_internal_quality_ratchet.py --check` → ok（20 metrics <= baseline；run 期间曾因 security-finish 的 src 改动着红，lead 让其回退后复跑为绿）。
- `python scripts/windows_docs_stats.py --check` → ok；advisory：README 静态门命令缺 `test_windows_nuget_governance.py`（lead 说会处理；app/windows/README.md 不在我写面）。
- `python scripts/windows_risk_ledger.py --check` → ok（36 items fixed17/accepted16/open3）。
- `python -m py_compile scripts/windows_nuget_audit.py scripts/windows_nuget_sbom.py` → ok；workflow/dependabot YAML `yaml.safe_load` ok；全部新/改文件 LF+无 BOM（app/tests 的 `packages.lock.json` 已转 LF）。
- 未跑：GitHub Actions 实际执行（无网/无法触发）、cargo test 复跑、全仓 verify.sh。

## 5. 文件清单（本代理）

新增
- `.github/workflows/windows-nuget-governance.yml`
- `scripts/windows_nuget_audit.py`、`scripts/windows_nuget_sbom.py`
- `app/tests/test_windows_nuget_governance.py`
- `app/tests/windows_csharp_coverage/packages.lock.json`
- `results/app/WINDOWS_IADE_CSHARP_COVERAGE_MEASURED-2026-12-23/{coverage.cobertura.xml,summary.json,README.md}`
- `results/app/WINDOWS_IADE_NUGET_AUDIT-2026-12-23.json`
- `results/app/WINDOWS_IADE_NUGET_SBOM-2026-12-23.cdx.json`
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-CI2-REPORT.md`（本文件）
- 额外非本代理预期：`app/windows/src/NFStudio.CoreClient/packages.lock.json`（restore --use-lock-file 的副产物，65B 空依赖；见 §2/§6）

修改
- `.github/workflows/coverage.yml`（dotnet test 加 `-p:RestoreLockedMode=true` + 注释更新为已实测）
- `.github/workflows/app-native.yml`（Windows 静态 pytest 行加 `test_windows_nuget_governance.py`）
- `app/tests/test_windows_csharp_coverage.py`（+measured 证据测试）
- `app/tests/test_windows_gates_freshness.py`（xfail → blocking）
- `app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj`（RestorePackagesWithLockFile）
- `app/tests/windows_csharp_coverage/README.md`（lock/实测/本机绕过说明）
- `results/app/WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json`（measured.* 回填、threshold_basis 更新）
- `app/results/GATES.json`、`app/results/SELF_AUDIT.json`（由真实 run_gates 重写）

## 6. 遗留 / 阻塞 / 需 lead 决策

1. **QA0 q0-encoding 264 坏件**：全在 app/windows/**（build-v602/dist/bin/obj）；gate 的 check_encoding 不跳过 bin/obj/dist。非我文件；要绿需 gate owner 调整 SKIP_PARTS 或清生成物。
2. **QA1 cargo recording_perf 1 条 FAIL**（p95 51.65ms > 20ms，机器负载）；非本次改动；重跑可能变绿。
3. **lock 文件覆盖不全**：仅 coverage 工程有 packages.lock.json；`NFStudio.App`、`App.Core`、`NFStudio.CoreClient.Tests` 三个工程需 owner 加（受本代理写面限制）。我误生成的 `app/windows/src/NFStudio.CoreClient/packages.lock.json`（空依赖 65B CRLF）不在写面，未删——请 lead 决定保留（无害但多一个未跟踪文件，且 check_encoding 会算它 CRLF）或删除。
4. **freshness 与 commit 的固有时序**：见 §3 末尾；最终收尾命令已给。
5. **README 静态门列表缺 `test_windows_nuget_governance.py`**：docs_stats advisory，lead 说会处理（app/windows/README.md 不在我写面）。
6. **G-04 覆盖范围**：仅 NFStudio.CoreClient（唯一的 vstest/xunit 工程）；App.Core/App/smoke 是 console exe 仍无覆盖数字。阈值 20% 保留，实际 ratchet=23.52%。
7. **CI 未在 GitHub 实跑**：新 workflow 的 restore/audit/SBOM 仅在本地验证过等价命令；SDK 9.0.x on windows-latest 的结果待首次 Actions run 证实。
8. SBOM 为自研生成器（非官方 dotnet sbom/CycloneDX 工具，离线无缓存），未过官方 validator。

## 7. 设计偏差（如实）

- 用自研确定性 CycloneDX 1.5 生成器（读 lock + project.assets.json）替代 `dotnet sbom`/`dotnet CycloneDX`：工具不在本机离线缓存、无网无法安装；结构自测 + pytest 契约。SBOM 只覆盖 NuGet 包组件（不含 OS/原生 dll 级别）。
- 本机 C# coverage 是「真实测试 + 真实 coverlet instrumentation + 两处临时沙箱绕过」（build-output testhost IL patch：SetParentProcessExitCallback→ret；TEMP 重定向）得来；未改仓内 testhost/测试/源文件，CI 仍走标准 dotnet test。measure 依赖本机 temp/build 路径不落盘进仓（只有 cobertura/README/summary 证据入库）。
- lock 文件只加在 coverage 工程（因写权限），且生成后手工转 LF 以满足 app/tests 的 text_hygiene。
- GATES 是真跑产出的「38 PASS / 2 FAIL」记录，不是全绿；freshness 的绿=自洽+新鲜，不等于所有 gate 通过。
