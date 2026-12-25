# G-04 补测报告：ReflowService 分支与行覆盖

- tree: `tree-8e24d54d8f5d9ac3`; task: `g-04`
- 测量时间: 2026-12-26（Asia/Shanghai）
- 测量时 Head: `427a98d85`（工作树含并行会话未提交改动）
- 模块: NFStudio.App.Core.dll（分母仍为 25,360 行 / 13,572 分支，未剔文件）

## 做了什么

在现有 NFStudio.App.Core.Tests 控制台 runner 里为 ReflowService 新增真实行为测试（不改产品逻辑、不 mock 核心、不新建测试框架）：

| 文件 | 内容 |
|---|---|
| `app/windows/tests/NFStudio.App.Core.Tests/ReflowServiceTests.cs`（新增，982 行，183 个 Check 点） | 构造 ReflowService(client, 临时 home)，走真 CoreClient DLL 的 reflow-show / reflow-start / reflow-select / reflow-decide / reflow-check / reflow-apply / sdir-import / canonical，逐条断言信封 Ok/Exit/Error.Code/Message、落盘文件与 JSON 语义 |
| `app/windows/tests/NFStudio.App.Core.Tests/ReflowFixtureData.cs`（新增，13 行） | 真 CLI 生成的来源夹具（order / run / provenance / result.md / recipe 的原始 JSON），无机器绝对路径；result.md 字节 sha256 与 provenance.artifact_digest 一致（5c5b1834…6143） |
| `app/windows/tests/NFStudio.App.Core.Tests/Program.cs` | 仅追加 1 行 `NFStudio.App.Core.Tests.ReflowServiceTests.Run(Check);`（同文件其它新增 Run 来自并行会话） |

来源夹具怎么来的：用仓库既有 `app/tests/reflow_fixture.py::make_source` 走真 CLI——`nf order new --legacy --from` → `nf order release` → `nf order run --plan --spec --inputs`（真实 assemble-run 产 result.md/provenance.json 并 order-record-run）；产物只读取所需 5 个 JSON/文本文件，原样嵌成 C# 常量。测试每次 `CoreTestSupport.NewHome` 建独立临时 home，把夹具落到 home 后调用 ReflowService，全在 finally 里清理（CoreTestSupport.TryDelete），不写共享固定路径。

覆盖的真实行为（按分组）：

- 构造：显式 home 的 Root；缺省 Root == HomePaths.DataHome()。
- Start 输入边界：空/缺失/坏 JSON/非对象 order；无 runs / runs 非数组 / 空 runs / runs 含非对象；runArg = null、latest、run_id、run_dir、run_dir 末段、未知 run。
- SafeRel：空串、绝对路径（/）、反斜杠、冒号、空段（//）、./、../、"."、".."、数字 run_dir；逐条都通过真实 Start 被 NF-RFL-003 拒。安全相对路径后 run.json 缺失/坏、provenance 缺失/坏、provenance.artifact 空/绝对/回溯/反斜杠/非字符串、artifact 缺失/非 UTF-8/空/目录，分别得到 NF-RFL-001/002/003。
- 显式 --sdir：非 JSON、数组、错 schema、非字符串 schema 被拒；真 sdir-import 得到的合法文档可 Start（document_id 来自传入文档且 7 块锚定）；篡改 sources[0].bytes_sha 被核心拒；文档含 float 无法 canonical（NF-E-006）；自动 sdir-import 缺 created_at 时原样返回失败；空白 artifact 无法锚定被核心拒。
- pack_ref（FindPackRef）：recipe=null 时省略（并重算 release_digest 保持订单合法）；recipe 非对象/空 id/空 digest 被核心拒；recipes 目录缺失省略；目录里坏 JSON、异 id、同 id 异 digest、同 id+digest 但 refs.pack 非对象、完全无 refs 的文档都被跳过且不报错；正常 recipe 正确绑定 demo-pack。
- SaveDocument：同 id 异内容 → NF-RFL-003；既有文档坏 JSON / 数组视为无冲突可重开且不覆盖坏文件；删除后重开按 canonical 重写；同内容不同排版（canonical digest 相同）不冲突、不重写。
- Select：block 选区返回 text/text_digest/utf-16；range 精确切片（"品牌"）；未知 block / 空 range → NF-RFL-004；缺草案 → NF-RFL-011。
- Decide / DecideRemoveBlock：invalid role；缺草案；fixed 的 sha256 == 源文本 sha256；slot 自动 SLT-01；append 同整块范围替换旧决定、不同 range 保留并追加、重复相同 range 不重复；replace 折叠 range 分区；remove 只删目标块、空 blockId 被核心拒、未知块 no-op；决定落盘为 canonical 单行 JSON。
- 完整 verified 流程：未决 Check → blocked（covered 0 / total 7 / missing 7 / issues 非空）；3 个决定后 covered 3 / missing 4；7 个决定（fixed×2/slot×3/rule×1/asset×1）后 verdict verified、coverage 7/7、replay matched 且 expected==actual==artifact sha256、replay.inputs 为 SLT-01..03 样例、derived 计数 3/2/1/1/0。
- 库模板：apply 前 from-library → NF-RFL-011（缺模板）；apply 后 from-library replay matched；改 template.md 固定原文 → report.ok=false / matched=false / NF-RFL-007；还原后再次 verified。
- Apply：confirm=false 被 NF-RFL-009 拒且不写 templates/assets；错误 expectDigest 被 NF-RFL-009 拒；正确 digest 成功，applied=true/already_applied=false，新 recipe id rcp-rfl-*，写出 recipes/specs/graphs/templates（template.md 含 {{SLT-01..03}} 与原 fixed 文本）、资产 id 由内容 digest 派生、assets/content/<digest> 落盘，Show 变 applied；二次 apply 幂等 already_applied=true 同 recipe id。
- stale：改 order.title / provenance.artifact_digest / document 块文本 / artifact 字节 → Check 报 stale + NF-RFL-008；stale 下 Apply 被 NF-RFL-008 拒；源还原后再次 verified。
- ContextOf 分支：order 缺失/坏、run.json 缺失、provenance 缺失、document 缺失/坏、artifact 缺失/非 UTF-8、provenance.artifact 空/回溯、draft.run_ref.run_dir 指向不存在目录/回溯路径、draft.order_ref.order_id 指向缺失订单、artifact_kind=iade-doc 且 blocks.json 缺失/数组/坏——都经真实 reflow-check 走到对应分支并断言 blocked 或 core 拒绝。

## 覆盖数字（真实 Cobertura 计数器）

测量文件：`.nf-logs/g04-reflow-branch-coverage-2.xml`（专属路径，未覆盖既有 final evidence；raw，6,538,436 字节）
sha256: `2dc5c40078bc1c5189d459e48c254b03a7d354279664c00c69f69b1de14a5e7d`

| 范围 | 指标 | 补测前（已提交测量：order-branch 报告） | 本次实测 | 变化 |
|---|---|---:|---:|---:|
| ReflowService.cs | line | 0 / 185 | **185 / 185 = 100 %** | +185 行 |
| ReflowService.cs | branch | 0 / 206 | **183 / 206 = 88.83 %** | **+183 条** |
| 整个 App.Core | line | 20,494 / 25,360 = 80.81 % | **20,927 / 25,360 = 82.52 %** | +433 行 / +1.71 pp |
| 整个 App.Core | branch | 8,922 / 13,572 = 65.74 % | **9,346 / 13,572 = 68.86 %** | **+424 条 / +3.12 pp** |

说明：
- 本次采集是同一次 runner 全量测量，里面**同时包含并行会话新增的 RecipeUpgradeServiceTests / QaServiceTests / ProductionServiceTests**（及更早提交的 ProductionOrder/RecipeCard/Orders VM 测试）。逐文件 Cobertura 计数：ReflowService **+183 分支 / +185 行**；RecipeUpgradeService +93 分支 / +104 行；QaService +76 / +52；ProductionService +72 / +89。ReflowService 的增量归因不受并行测试影响。
- 相对补测前已提交的 65.74 %，整库 +424 条分支里本次 Reflow 贡献 183 条（43 %）；其余来自并行会话。
- **App.Core branch 仍未到 70 % 验收目标**：70 % 需要 9,501 / 13,572，当前 9,346，仍差 **155 条分支（1.14 pp）**；80 % 目标更远。本次只补 ReflowService 一个最大缺口文件，不等同于整库达标。

## 复现命令（本次实际执行）

    dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
    # → 0 个警告 / 0 个错误（exit 0）

    $env:TEMP = "$PWD\.nf-logs\g04-reflow-cov-tmp2"; $env:TMP = $env:TEMP
    dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build
    # → PASS: ... ；exit 0

    $dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
    ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" -f cobertura -o .nf-logs/g04-reflow-branch-coverage-2.xml -if $dll --nologo
    # → 代码覆盖率结果 .nf-logs/g04-reflow-branch-coverage-2.xml（exit 0）

    python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura .nf-logs/g04-reflow-branch-coverage-2.xml --summary-json .nf-logs/g04-reflow-branch-ratchet-summary-2.json
    # → CSHARP COVERAGE: ok (scope appcore; line 82.52% >= 80.81%; branch 68.86% >= 65.74%)，exit 0
    # summary: lines 20927/25360, branches 9346/13572, ok=true, issues=[]

## 验证记录

- `dotnet build ...App.Core.Tests.csproj -c Release --nologo` → **0 warnings / 0 errors**，exit 0。
- `dotnet run ... -c Release --no-build` → **PASS**，exit 0（含并行会话的测试注册）。
- `dotnet-coverage 18.12.0 collect` → 真实计数器：整体 line 20,927 / 25,360 = 82.52%；branch 9,346 / 13,572 = 68.86%；ReflowService line 185/185、branch 183/206。
- `scripts/windows_csharp_coverage.py --check --scope appcore` → ok: true，issues []，exit 0（棘轮 min line 80.81 / min branch 65.74 均过；baseline/阈值文件未改）。
- 第一次 collect `.nf-logs/g04-reflow-branch-coverage.xml`（加最后两个缺草案 case 前，Reflow 181/206、整体 9,344）保留作中间记录；最终数字来自 `-2.xml`（加 Check/Apply 缺草案 two cases 后 183/206、9,346）。

## 遗留 / 设计偏差（如实）

- 整库 branch 仍差 155 条到 70 %；本次任务只补 ReflowService，没有为凑数改产品/阈值/baseline/GATES/SELF_AUDIT/conftest/tests list，没有 commit/reset。
- ReflowService 尚有 23 条分支未命中（183/206），都是真实核心正常路径到不了的防御性分支：S 的 `?? ""` / try-catch 成功侧（25）、CanonicalText `r.Result?.` null 条件（31）、canonical ok 却无 canonical 文本（56/57）、sdir-import ok 却非对象（144）、reflow-start ok 却无 id（161/162）、核心成功后 WriteCanonical 写失败返回非 Ok（166/188/199/262）、Select 对 schema 必有 source/blocks 的 null 条件（175）、ContextOf 对 schema 必有 order_ref/run_ref 的 `?? new JsonObject()`（204-206）、Check `upd is not null` false（259，核心总返回 reflow）、template 必有 target.template 的 null 条件（250），以及 foreach 循环退出侧的少量条件（247/273）。
- **产品观察（未改产品逻辑）**：ReflowService.ContextOf 的 iade-doc 分支 `blocks = (ReadObj(documents/<id>.blocks.json))?.DeepClone() as JsonArray` 永远拿不到 blocks——ReadObj 返回 JsonObject，而 blocks.json 是顶层 JSON 数组，`as JsonArray` 恒为 null（对应 230/237 两条不可达分支）。因此任何 artifact_kind=iade-doc 的草案经此服务 Check/Apply 都会因缺 iade_blocks 被核心拒。本次只按现状覆盖了可达侧并记录，未修改产品代码。
- 来源夹具是真实 CLI 产物但以静态常量入库（不依赖测试时再跑 Python CLI）；测试时的真实路径是 CoreClient → nf_app_core.dll（reflow-*/sdir-import/canonical）与临时 home 文件系统。未新增/修改任何产品源文件。
