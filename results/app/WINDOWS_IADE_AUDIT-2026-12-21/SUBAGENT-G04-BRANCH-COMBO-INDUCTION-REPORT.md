# G-04 补测报告：ComboWorkbenchService / InductionService 分支与行覆盖

- tree: `tree-8e24d54d8f5d9ac3`; task: `g-04`
- 测量时间: 2026-12-26（Asia/Shanghai）
- 测量时 Head: `427a98d8562ba31d84e4af47296f1066b6874033`（工作树含并行会话未提交改动）
- 模块: NFStudio.App.Core.dll（分母仍为 25,360 行 / 13,572 分支，未剔文件、未调阈值/baseline）
- 相对基线: 上一份并行采集 `.nf-logs/g04-reflow-branch-coverage-2.xml`（line 20,927/25,360 = 82.52 %；branch 9,346/13,572 = 68.86 %）

## 做了什么

在现有 NFStudio.App.Core.Tests 控制台 runner 里新增真实行为测试（不改产品逻辑、不 mock 核心、不建新测试框架；沿用 Program.cs 的 Run(Check) 风格）：

| 文件 | 内容 |
|---|---|
| app/windows/tests/NFStudio.App.Core.Tests/ComboWorkbenchServiceTests.cs（新增，452 行，约 109 个 Check/ExpectArgv 调用点） | ① 构造/默认 Root/6 个写操作的同意闸门（无确认零副作用、不留文件）；② **真实** `scripts/nf.py combine workbench`：catalog / list / new（真实 pack_combo.combine→nf-combo-workbench/1）/ solve（Csv trim/空/null 元素与空选择）/ show（current、revision=0/负值当缺省、旧 revision 快照、不存在 id NF-CWB-003、非法 id NF-CWB-011）/ edit（revision 1→2、旧 expectedRevision → NF-CWB-002）/ compat preview（warn 报告 CLI exit1 → exit-code gate NF-CWB-EXIT）/ compat-save（warn 报告、soft finding）/ compat-list / compat-show / compat-check（warn exit1 拒绝→ack 后 ok exit0）/ compat-ack（未知 finding NF-CC-008、by 空白默认 local-user、state→ok）/ preview materialize（默认/命名/空白包名）/ materialize confirmed=true 但 expectedRevision 不符→NF-CWB-002（写盘前被拒）/ create-order confirmed=true 同样参数分支与错误 revision 拒绝、真实成功建 draft（order 文件落临时 home/orders、workbench→r3 ordered、released=false/ran=false、repo 中不产生任何订单或 community 包）/ show r2/r3；③ **临时 scripts/nf.py 夹具**（只覆盖真实 CLI 不会产生的越界输出，及其解码/失败路径）：argv 精确桥接、exit0 仍 ok:false 信封（含缺 code/exit/非整数 exit/缺 message/fix/非字符串 message/fix）、非 JSON（exit0/1，短/长输出截断 200/400）、空 stdout（exit0/1）、JSON 数组、无 schema 对象、missing interpreter（NF_PYTHON 指向不存在 exe→NF-E-005 exit4）、预取消与运行中取消（子进程被杀、ProcessRegistry 归零）；④ 临时 `NF_CACHE_DIR` 与临时 home，所有真实 CLI 调用只写临时目录。 |
| app/windows/tests/NFStudio.App.Core.Tests/InductionServiceTests.cs（新增，378 行，约 89 个 Check 调用点） | ① 无核边界：显式/默认 Root；空文件、非 UTF-8、不存在、目录、空白/空列表、null/空白/引号空路径、文件被独占锁定（ReadAllBytes 抛错→NF-IND-002）、第二份坏路径中止 start、失败零落盘；② **真核心** induction-*/canonical/sdir-import：双样张真实 start（id rind_16hex、state=draft、title、samples sid/format/source_digest/path、canonical 写盘无 BOM、digest 为 sha256 hex）、同源重开不覆盖、引号/空白路径同源重开、空白 title 用核心默认标题、`.txt/.markdown/.rst/.MD→markdown`、`.json→sdir` 非 sdir/坏 JSON → NF-IND-003、真 sdir-import 生成的 nf-sdir/1 JSON 与 .md 混用成功（format=sdir、source_digest=文件 bytes sha256）、结构异构/重复样张/纯空白 → 核心拒绝 NF-IND-004/NF-IND-002；③ decide/check：Accept（状态 accepted）/未知 cid NF-IND-005、Reject、Edit（克隆 proposal 改 level→edited+diff+original_proposal→非法 proposal NF-IND-005 且不改盘→改回原值 accepted）、部分接受时 Check → blocked 报告、接受全部 structure+slot 后 Check → verified 报告 + 写回 draft（state/induction_digest 落盘）、target.template_id 生成；④ from-library：未 apply 前模板不存在→NF-IND-011、未知 id→NF-IND-011、apply 后 Check(fromLibrary:true)→verified 且 same_shape=true；⑤ apply：未知 id NF-IND-011、confirm=false NF-IND-009、expect_digest 不符 NF-IND-009、匹配 digest 成功（applied=true / already_applied=false / recipe+spec+graph+template 文件落临时 home / draft state=applied）、再次 Apply 幂等 already_applied=true；⑥ stale 分支（独立临时 home）：源文件被删→Check stale 报告且 state 落盘 stale；源文件被独占锁定→CurrentSamples catch→stale；schema 合法但样例无 path 的草案→CurrentSamples 返回 null→Check stale、Apply 拒绝 NF-IND-008。 |
| app/windows/tests/NFStudio.App.Core.Tests/Program.cs | 仅追加 2 个 Run(Check) 注册（ComboWorkbenchServiceTests / InductionServiceTests），未触碰并行会话的注册行；未改 tests list。 |

没有改 `app/windows/src/**` 产品逻辑；没有改阈值 / baseline / GATES / SELF_AUDIT / conftest / tests list；没有 commit、reset。

## 覆盖数字（真实 Cobertura 计数器）

测量文件：`.nf-logs/g04-combo-induction-coverage.xml`（专属路径；raw，6,539,154 bytes）
sha256: `83B978F4DAF2477C96E05DC75C149F6E408D3FDC248B3F305B84FD4937E2CCC7`

| 范围 | 指标 | 基线（g04-reflow-branch-coverage-2.xml） | 本次实测 | 变化 |
|---|---|---:|---:|---:|
| 整个 App.Core | line | 20,927 / 25,360 = 82.52 % | **21,133 / 25,360 = 83.33 %** | **+206 行 / +0.81 pp** |
| 整个 App.Core | branch | 9,346 / 13,572 = 68.86 % | **9,528 / 13,572 = 70.20 %** | **+182 条 / +1.34 pp（≥70 达标）** |
| ComboWorkbenchService.cs | line | 8 / 111 | **106 / 111 = 95.50 %** | +98 |
| ComboWorkbenchService.cs | branch | 3 / 118 | **106 / 118 = 89.83 %** | **+103** |
| InductionService.cs | line | 5 / 121 | **113 / 121 = 93.39 %** | +108 |
| InductionService.cs | branch | 1 / 104 | **80 / 104 = 76.92 %** | **+79** |

说明：整体 +182 分支 / +206 行 == 两个目标文件各自增量之和（103+79 / 98+108），本次采集未出现其它文件增量。基线为并行会话 Reflow/misc 测试合入后的最新一份 XML；本会话只新增上述两个测试文件与 2 行注册。逐文件计数按 Cobertura 中所有 class 条目按 filename 汇总（含编译器生成的 lambda 条目）。整体 branch 已过 70 % 验收线。

## 复现命令（本次实际执行）

    dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
    # → 0 个警告 / 0 个错误（exit 0）

    $env:TEMP = "$PWD\.nf-logs\g04-combo-cov-tmp"; $env:TMP = $env:TEMP
    dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build
    # → PASS: layout clamp/roundtrip + agent policy + ... + asset library；exit 0

    $dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
    ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" -f cobertura -o .nf-logs/g04-combo-induction-coverage.xml -if $dll --nologo
    # → 代码覆盖率结果 .nf-logs/g04-combo-induction-coverage.xml（exit 0），日志含 PASS

    python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura .nf-logs/g04-combo-induction-coverage.xml --summary-json .nf-logs/g04-combo-induction-ratchet-summary.json
    # → CSHARP COVERAGE: ok (scope appcore; line 83.33% >= 80.81%; branch 70.20% >= 65.74%)，exit 0，issues []

## 验证记录

- dotnet build ...App.Core.Tests.csproj -c Release --nologo → **0 warnings / 0 errors**，exit 0（新增两文件编译通过；也包含并行会话当时已落盘的测试）。
- 无采集 dotnet run → **PASS**，exit 0（先前两次失败已按真实行为修正断言后重跑：最终无 FAIL）。
- dotnet-coverage 18.12.0 collect（本机 tool-path .nf-cache/dotnet-tools）→ 真实计数器见上表；cov_exit=0，日志内 PASS。
- scripts/windows_csharp_coverage.py --check --scope appcore → ok:true，issues []，exit 0（基线未改；min line 80.81 / min branch 65.74 棘轮通过）。
- 逐文件汇总/未覆盖行提取脚本：`.nf-logs/g04-ci-analyze.py`、`.nf-logs/g04-ci-missing.py`（只读分析，不是产品代码）。

## 遗留 / 未覆盖分支（如实）

- ComboWorkbenchService.cs 尚有 12 条 valid branch 未命中：第 31/34 行 for/while 的“遍历到 null 仍未找到仓库根”不可达（测试 exe 在仓库内，回退一定找到）；第 66/67 行 `repo.Length==0` 与 `cli 不存在` 的失败分支（需要产品进程之外移走 scripts/nf.py，测试里不能删仓库文件，且 FindRepoRoot 与再次 File.Exists 之间的 TOCTOU 不可稳定构造）；第 87 行 180s 超时（不实际等待 3 分钟）；第 52 行 S 对非字符串 node 的 catch（真实错误字段总是字符串，服务 api 返回的都是字符串）；第 55 行私有未使用的 `B()` 辅助（全仓无调用点）；第 106 行内部 `exit = badObj["exit"]?.GetValue<int>()` 的某一条 null-coalescing 子分支（已覆盖缺 exit/non-int exit，仍有一个 IL 分支未命中）；第 109 行三元里的次级分支。
- InductionService.cs 尚有 24 条 valid branch 未命中：第 26 行 S 非字符串 catch（合法 schema 下相关字段均为 string）、第 35/40/51/52/53 行 canonical 失败或空 canonical（真核心 canonical 对任意 JSON 都成功返回非空）、第 65 行 `SampleFromFile` 的 out sample 为 null 的防线条目（同一函数成功时必已赋值）、第 98 行 “非空路径但读取未返回样张” 防御分支、第 108/113 行“核心未返回 id/canonical 写入失败”的防线条目（真核心不会）、第 121/128 行 Decide 写回失败、第 137/141 行 schema 校验已挡住 samples 为空/元素非对象（ShowDraft 先 validate schema）、第 161 行 `tid.Length==0 || !File.Exists(tp)` 的某个短路组合、第 168 行 Check 的 `!env.Ok`（真核心 induction-check 对 blocked 仍是 Ok=true + report.ok=false 的原始 op 信封；CLI 才把它映射成错误信封）、第 173 行 Check 写回失败。
- 设计偏差：① 真实 CLI 的“成功/业务错误”路径全部走真 `scripts/nf.py`（临时 --root/NF_CACHE_DIR/home）；只有真实 CLI 不会产生的**越界输出**（exit0 仍 ok:false、非 JSON、数组、无 schema、非字符串 error 字段）、进程不可执行、取消路径用临时 `scripts/nf.py` 夹具——这是桥接解包与 fail-closed 的真实契约测试，不 mock core 业务。② 本机沙箱下真 CLI 的 disk_cache 探针（tempfile.TemporaryDirectory）在用户缓存目录不可写时会空转很久，所以测试把 `NF_CACHE_DIR` 指到临时 home/nfcache（也满足隔离，不在仓库/用户目录留缓存）；真实 CLI 的 repo root 仍由 `NF_REPO_ROOT` 或回退发现指向真实仓库，仓库本体不写。③ 失败分支 NF_REPO_ROOT 指向“有目录但无 scripts/nf.py”的假根时，C# FindRepoRoot 确实回退并找到真 CLI；但该 env 也会被 CLI 子进程继承并被 core 用于读 library，故 CLI 自身返回 NF-CWB-EXIT exit1（测试断言的是“不是 NF-E-005 找不到 CLI，CLI 已执行”），不是 CLI 成功。④ Materialize 的 confirmed=true **成功写盘**路径蓄意未执行：ComboWorkbenchService 只向 CLI 追加 `--root`，没有 `--repo` 参数，真成功物化会把组合包写进真实仓库 `community/<包>` 并登记——会污染产品仓；因此仅测只读预览、同意闸门、expectedRevision 不符在写盘前被拒、仓库 community 下无同名临时包。⑤ 测试需要本机 python（默认 `python` 或 `NF_PYTHON`）；找不到时新增套件会给出明确 FAIL 提示并跳过真实 CLI 部分（本机存在 Python 3.11.9，全部执行；未改 workflow）。⑥ 未在真实 GitHub Runner 跑；未改任何 workflow/baseline/阈值（交给 lead 决定是否把本轮实测回填 baseline）。

## 本次改动文件清单

- 新增：`app/windows/tests/NFStudio.App.Core.Tests/ComboWorkbenchServiceTests.cs`
- 新增：`app/windows/tests/NFStudio.App.Core.Tests/InductionServiceTests.cs`
- 修改：`app/windows/tests/NFStudio.App.Core.Tests/Program.cs`（仅 +2 个 Run(Check) 注册 + 2 行注释）
- 新增：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-G04-BRANCH-COMBO-INDUCTION-REPORT.md`（本报告）
- 测量产物（.nf-logs 专属、未覆盖他人 evidence）：`g04-combo-induction-coverage.xml`、`g04-combo-induction-ratchet-summary.json`、`g04-combo-induction-cov.log`、`g04-ci-analyze.py`、`g04-ci-missing.py`
