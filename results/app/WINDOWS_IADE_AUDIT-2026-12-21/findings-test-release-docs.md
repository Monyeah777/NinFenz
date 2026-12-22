# Windows IADE 审计 · L6.1 测试有效性 / L6.2 CI 门禁 / L6.3 构建发布供应链 / L6.6 文档真实性

取证日期：2026-12-21（晚）。对象：app/windows/**、.github/workflows/*、app/scripts/*、app/gates/*、app/tests/test_windows_ops_registered.py、app/docs/WINDOWS_IADE_ARCHITECTURE.md（工作区未提交的 12-21 重核版，1189 行）。

证据标签：【实测】= 本轮实际执行命令得到输出；【实测-日志】= lead 在 scratch 副本执行 MSBuild、本 agent 读取日志并独立复核（未重跑 MSBuild）；【静态】= 只读源码/文件系统/计数；【未验证】= 未运行。

基线：HEAD 557e92f08（2026-12-21 15:56）；git status --short -- app/windows 为空（app/windows 工作树干净，构建阻断都在 HEAD 里）；文档是唯一未提交的 Windows 相关文件（git diff --stat = 113 insertions / 19 deletions）。V6 窗口 af341b914..e8472a6ea 与 HEAD 的 app/windows 差异相同（43 commits / 162 files / +28,793 / -9，已复核）。

复跑脚本（全部只读，落在本目录）：trd_counts.py、trd_nav.py、trd_ops.py、trd_asserts.py、trd_v6cov2.py、trd_gitcounts.py、trd_gate*.py、trd_doc_v6groups.py。环境：$env:PYTHONIOENCODING='utf-8'。

---

## 0. 一页结论

1. **当前 HEAD 的 WinUI 壳编译不出来**：4 个 XAML 属性含裸 <（WMC9997），绕过 XAML 后还有 3 波 C# 阻断（16 → 1 → 106 条 error）。所有 bin/dist 都是 12-14～12-16 的 V6 残缺快照。
2. **V6 的 51 个新 service 里只有 2 个被任何测试工程按名字引用**（CapabilityCatalog 在 App.Core.Tests；ProductionOrderService 在 App.Core.Smoke 的 NF_CORE_DLL 门控块里，CI 永远跳过）；49 个新页里只有 OrdersPage → OrderDetailPage 被 UiSmoke 的流程碰到；48 个 V6 新导航按钮不在 UiSmoke 的 nav 列表；WorkbenchSmoke 自 V6 起一行未改。
3. **CI 只跑 8 个工程里的 4 个**，且 App.Core.Smoke 在 CI 不设 NF_CORE_DLL → 57 个核心集成 return 门控全跳过，末尾仍无条件打印 studio-core-smoke: ok（假绿）。UiSmoke/WorkbenchSmoke/IadeSmoke/App.Core.Tests 完全不进 CI。CI 里唯一碰 Windows 新源码的是 ubuntu 上的 pytest 文本断言（token in source），在连 XML 都不合法的树上照样通过。
4. **发布物过期 + gate 现状红**：dist/win-x64 为 82 文件 / 80,892,311 bytes（77.14 MiB），全部文件时间 ≤ 2026-12-14 14:39:39，早于 V6 首个提交（12-15 13:25）；Pages/*.xbf 33 个对源 82 页。dist/RELEASE-ARTIFACTS-win-x64.json 还是 12-12 的 size/hash，按文档 §14.2 原样跑 release_gate --allow-unsigned → ok:false / hashes_ok:false，exit 1。
5. **§0 / §18.1 的‘重算’数有一组是错的**：C# 唯一 Call op 91 → 实测 **431**（471 处 / 57 文件）；C# 行 35,118 → **34,920**；‘76 个导航按钮’ → 75 个导航按钮 + 1 个 New Window（<Button 总数 76）；Rust .rs 172 → **173**（含 src/bin/nf-app-core.rs）。其余（82 页、199 .cs、App.Core 111、855 op、8 测试工程、43/162/+28,793）复核一致。

---

## A. 构建 / 发布 / 供应链

### TRD-01 [S1] 【实测-日志】当前 HEAD 的 WinUI 壳 MSBuild Release x64 因 4 个 XAML 非法字符直接失败（WMC9997）
- **结论**：NFStudio.App 在 12-21 的 HEAD 上无法编译；4 个页面的属性值里有未转义的 <。
- **证据**：`.nf-logs/win-audit-2026-12-21/msbuild-release.log` 末尾 4 条 Xaml Xml Parsing Error error WMC9997，分别指 Pages/DeliveryFormPage.xaml:10（属性值 `数据根与注册表来源：<root>/domain_packs/...`）、Pages/DomainPackWizardPage.xaml:19（`须为 <类别>:M`）、Pages/ReferenceImpactPage.xaml:70（`ref_<16hex>`）、Pages/WorkspaceBundlePage.xaml:52（`locks/<order>` 等）。独立复核：Python xml.etree.ElementTree 解析 82 个 Pages + App.xaml + MainWindow.xaml 共 84 个 XAML → 恰 4 个 not well-formed（10:116 / 19:78 / 70:72 / 52:186，0-based col）。4 个文件最后提交分别在 e448592c4(V6-29)、fa967f34c(V6-11–27)、06ea49530(V6-59) 等 V6 批次；git status --short -- app/windows 为空。
- **为什么重要**：没有当前可执行体 → 全部 UIA 冒烟（UiSmoke/WorkbenchSmoke/IadeSmoke）不可能在 HEAD 上复跑；publish.ps1 与 CI 的 msbuild/MSIX 步骤必红。§18.1 的‘重算’是静态清点，并未验证过构建。
- **复跑**：& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal（预期 4×WMC9997）；或 python -c 用 ElementTree 扫 84 个 XAML 得 xaml total 84 bad 4。

### TRD-02 [S1] 【实测-日志】绕过 4 个 XAML 之后，V6 页面代码还有三波独立编译阻断（合计 123 条 error 诊断）
- **结论**：V6 新增的 C# 页面在 12-15–18 期间从未整体通过编译；它们调用了 NFStudio.CoreClient 不存在的成员，另有保留字参数、坏字符串字面量、缺 using、未赋值局部变量与作用域冲突。
- **三波证据**（均为 `.nf-logs/win-audit-2026-12-21/` 下 lead 的 scratch 副本日志，本 agent 解析统计）：

| 波 | 日志 | error 诊断 | 归因 |
|---|---|---|---|
| 1 | msbuild-scratch.log | 16 条：CS1001×1 / CS1010×2 / CS1003×3 / CS1525×4 / CS1002×4 / CS1026×2 | Pages/OrderDetailPage.xaml.cs:761,763,768 把 C# 保留字 lock 当参数名（private void FillLockPackages(JsonObject? lock)）；Pages/SlotTasksPage.xaml.cs:309-310 字符串字面量跨行缺闭合引号 |
| 2 | msbuild-scratch2.log | 1 条 CS0246 | Pages/RecipePage.xaml.cs:137 ErrText(CoreResponse res) 缺 using NFStudio.CoreClient（文件顶部只有 using System.Text.Json.Nodes;） |
| 3 | msbuild-scratch3.log | **106 条**：CS1061×103 + CS0165×2 + CS0136×1，横跨 26 个页面/文件 | CS1061 103 = CoreResponse.StructuredContent 50 + CoreError.Path 48 + Environment 遮蔽致 Environment.GetEnvironmentVariable/SetEnvironmentVariable 5；CS0165 = CandidatesPage.xaml.cs:176（its）、PackageSourcePage.xaml.cs:235（found）；CS0136 = MappingPage.xaml.cs:382（e） |

- **接口根因（静态）**：NFStudio.CoreClient/CoreClient.cs:10 的 CoreResponse 只有 (Ok, Exit, Result, Error)；:8 的 CoreError 只有 (Code, Message, Fix, Exit)，没有 StructuredContent/Path。全 src 搜 StructuredContent 命中 48 行 / 7 文件。AppServices.cs:49 新增 public static EnvironmentService? Environment { get; private set; }，在同一 static class 内遮蔽 System.Environment，导致 AppServices.cs:87,89,104,119,122 的 5 条 CS1061。
- **为什么重要**：这不是风格问题：V6 页面在编译面就失败，任何「V6 已交付/已实测」的表述都不成立。
- **复跑**：看上述日志并按 Select-String -Path <log> -Pattern ': error CS' 计数；或在本目录 scratch 副本上用 MSBuild 逐步绕过前一波后重跑（本审计未改源）。

### TRD-03 [S1] 【静态】所有现存构建产物都停留在 V6 之前或 V6 中段，没有一份覆盖 82 页的产物
- **结论**：盘上最新的壳产物是 12-16 的局部构建（36 个 Pages xbf），dist 是 12-14 的 33 页版本；源 82 页。
- **证据**：app/windows/dist/win-x64：82 文件 / 80,892,311 bytes；Pages/*.xbf 33 个（全是旧 33 页，含 WorkbenchPage.xbf），再 + 根 App.xbf/MainWindow.xbf 共 35 个 xbf；最新文件 2026-12-14 14:39:39。bin/x64/Release/.../Pages 36 个（最新 12-16 21:44:52，含 OrdersPage、OrderDetailPage、RecipePage、ReflowPage，缺 46 页）；bin/Debug/.../Pages 38 个（12-16 23:47:13，缺 44 页）；bin/x64/Debug/.../Pages 33 个（12-14）；bin/Release/.../Pages 3 个、bin/Release/.../win-x64/Pages 32 个、bin/x64/Release/.../win-x64/Pages 33 个。V6 首个 Windows 提交 ef7851a3d（2026-12-15 13:25:24），晚于 dist 全树最新时间。
- **为什么重要**：即使不谈编译失败，任何现存 exe 都只包含旧 33 页 UI；V6 新页面在所有分发/运行路径上会 XamlParse/文件缺失。bin/x64/Release 有 OrdersPage/OrderDetailPage/RecipePage/ReflowPage 却没有其余 V6 页，说明它是 V6 中段产物，不是「82 页已构建过」。
- **复跑**：逐个 bin 目录比较 Pages/*.xbf 的 BaseName 与 Pages/*.xaml 的 BaseName（本轮输出：dist 33/82、x64Release 36/82、Debug 38/82）。

### TRD-04 [S2] 【静态】publish.ps1 先删目标目录再编译，且无条件拷贝 bin 里剩余的 xbf；失败或半成品会让原有发布物消失、残缺包仍可过哈希 gate
- **结论**：publish.ps1:50 在任何构建验证之前 Remove-Item $OutDir -Recurse -Force；随后 :55-65 才 MSBuild，$LASTEXITCODE 失败即 throw。在当前 HEAD 上严格执行默认命令，会先删掉现存唯一可用的 dist/win-x64（12-14 快照）再失败。:71-77 只把 bin/x64/Release/.../win-x64 的 *.xbf 原样复制，不检查 xbf 数是否等于源页数、也不看时间戳。
- **证据**：app/windows/publish.ps1:50,55-65,68,71-77。app/scripts/release_artifacts.py:40-50 的 tree_digest 只按相对路径收集所有文件求 sha/大小；app/scripts/release_gate.py:116-132 只校验存在/大小/sha/签名。两者都没有「xbf 覆盖页面清单」判据 —— 一个 33 页的残缺目录只要 manifest 是按它自己生成的，就能 ok:true。
- **为什么重要**：发布脚本没有「失败不动旧产物」的原子性；gate 只能证明『字节约是我记的这份』，不能证明『这是当前源码的完整发布』。当前 dist 就是反例：12-14 的 33 页包曾经过 release_gate ok:true / unsigned。
- **复跑**：读脚本；或在临时 -OutDir（不要指向 app\windows\dist）执行 powershell -File app\windows\publish.ps1 -OutDir <临时目录> 观察目录在 MSBuild 前已被清空（本审计未执行，避免改 app/ 与误删）。

### TRD-05 [S2] 【实测】按文档 §14.2 的 manifest 跑发布 gate，现在返回 ok:false / hashes_ok:false，exit 1
- **结论**：app/windows/dist/RELEASE-ARTIFACTS-win-x64.json 还是 12-12 重新发布前的内容（size 54,962,963 = 52.4 MiB 的旧包）；dist 已在 12-14 变成 80,892,311 / 77.14 MiB，manifest 未重生成。
- **证据**：该 JSON 的 files[0].size=54962963、sha256=cb188f41…。实跑 python app/scripts/release_gate.py --manifest app/windows/dist/RELEASE-ARTIFACTS-win-x64.json --allow-unsigned → ok:false, hashes_ok:false, size_ok:false, sha256_ok:false，exit 1。改用 results/app/RELEASE_ARTIFACTS-2026-12-14.json（内含 win-x64 size 80,892,311 / sha c63ed214…）→ ok:true, hashes_ok:true，exit 0（四类产物均 matches，unsigned/unknown）。
- **为什么重要**：文档 §14.2 给的「产物清单与闸」命令今天直接红；若照 §17/§14.3 说 gate 通过，引的是 results/app 的 12-14 manifest，而不是 dist 下这份。两份 manifest 并存且一份过期，读者很容易拿错。
- **复跑**：python app/scripts/release_gate.py --manifest app/windows/dist/RELEASE-ARTIFACTS-win-x64.json --allow-unsigned; 看 $LASTEXITCODE。

### TRD-06 [S3] 【静态】版本号手工副本仍存在，但文档指认的第三处 DeliveryService.cs:45 已被修掉；真实漂移面是 app.manifest + MSIX 脚本默认值 + workflow
- **证据**：app/version.properties：product.version=0.4.0、product.preview=preview.2（经 csproj:26 EmbeddedResource → BuildInfo.Display=0.4.0-preview.2）。手工副本：app/windows/src/NFStudio.App/app.manifest:3 = 0.4.0.0；app/scripts/package_winui_msix.py:56 default 0.4.0.0；.github/workflows/app-native.yml:56 显式 --version 0.4.0.0 以及输出名 NFStudio-0.4.0.msix。NFStudio.App.Core/DeliveryService.cs:16,49 已改为参数 version=''，空时写 unspecified；Pages/DeliveryPage.xaml.cs:19 传入 BuildInfo.Display。文档 §3.3（:134）与 §15 P1#11 仍写 DeliveryService.cs:45 的硬编码。
- **为什么重要**：小问题但属文档锚点失效；真正需要关注的是 manifest/MSIX 版本不随 version.properties 自动派生（workflow 写死 0.4.0.0）。§17 的修复清单本身没有说 DeliveryService 已改，基数口径落后。
- **复跑**：Select-String -Path app/windows/src/NFStudio.App/app.manifest,app/scripts/package_winui_msix.py,.github/workflows/app-native.yml -Pattern '0\.4\.0|version'；再 Select-String DeliveryService.cs。

### TRD-07 [S3] 【实测】§13.4 的两条门禁现状已过期：workflow 策略 0 issue，verification_report 日期 2026-12-15
- **证据**：python scripts/workflow_policy.py --json → issues: [], stats: pinned_uses 95 / requirements_files 4 / with_explicit_permissions 26 / workflows 26 / warns []。protocol/verification_report.json built_for_date=2026-12-15。文档 :812 仍写「built_for_date 仍是 2026-11-15、workflow_policy.scan 22 条未钉 SHA（app-native 占 8 条）」。python scripts/nf.py approve --verify 仍 exit 1（protocol/conformance_report.json 批准已失效），这一句文档是对的。
- **为什么重要**：门禁状态类陈述一过期就让读者误判 CI 供应链风险；这条也说明文档的『重核』只重算了 §0/§18，没有重跑它自己引用的门禁命令。
- **复跑**：上面三条命令（只读）。

---

## B. 测试有效性（L6.1）

### TRD-08 [S1] 【静态】V6 增量在 C# 测试面的覆盖近乎为零：51 个新 service 只被按名引用 2 个、49 个新页只有 Orders/OrderDetail 被 UiSmoke 流程触及、WorkbenchSmoke 未改
- **口径**：把文档 §18.4 的 51 个 service 名、§18.3 的 49 个页名逐个在 app/windows/tests/**/*.cs（排 bin/obj）做精确词边界匹配：
  - services 命中：ProductionOrderService（只在 NFStudio.App.Core.Smoke 的新增 12 行里，且处于 if (library != null && File.Exists(library)) 的块 → CI 不设 NF_CORE_DLL 永不跑）；CapabilityCatalog（App.Core.Tests 的 V6-04 新增 9 条 Check）。其余 49 个 = 0 引用。
  - pages 按类名：0 / 49。UiSmoke 的 27 项 nav 字符串 = 原 26 个旧按钮 + V6 的 Orders；Page(...) 26 次指向 25 个旧页 + Orders（Reader 重复一次）。它与 V6-01..07 的 Orders/OrderDetail 流程（dry-run/explain/can-build/from-goal/address）和 V6-08 recipe card 是唯一行为级 V6 断言，但 48 个 V6 新导航按钮从未被 nav 断言，49 个新页中的其余 47 个从未被任何 UI 测试打开。
  - git diff --stat af341b914..HEAD -- app/windows/tests 只有 5 个文件变化：App.Core.Smoke/Program.cs(+12)、App.Core.Tests/{Program.cs(+28),csproj(+1)}、UiSmoke/{Program.cs(+343),csproj(+1)}；**NFStudio.WorkbenchSmoke 和 NFStudio.IadeSmoke 一行未改**，不覆盖任何新功能。
- **为什么重要**：V6 占了 49/82 个新页、51/111 个 App.Core 源文件的增量；§18.5 自己只承认『没有逐页 UIA 跑 49 页』，但没有量化到『服务层只有 2/51 被引用、UI 只有 2/49 被触及（且只靠流程）』。重构 49 个 service 中任一，测试全绿。
- **复跑**：python .nf-logs/win-audit-2026-12-21/trd_v6cov2.py；git diff --stat af341b914..HEAD -- app/windows/tests。

### TRD-09 [S1] 【静态】CI 只跑 8 个工程中的 4 个；App.Core.Smoke 的 57 个核心集成门控在 CI 被跳过却仍打印 studio-core-smoke: ok（假绿）
- **证据**：.github/workflows/app-native.yml:42-51 只有 NFStudio.CoreClient.Tests、CoreClientSmoke（env NF_CORE_DLL 在 44-47）、NFStudio.AiSmoke、NFStudio.App.Core.Smoke（无 env，:50-51）。:53-61 MSBuild + package_winui_msix.py + upload MSIX。UiSmoke/WorkbenchSmoke/IadeSmoke/NFStudio.App.Core.Tests 不在任何 workflow；dotnet-build.yml 只构建 engine/dotnet（与本面无关）。
- **假绿机制**：app/windows/tests/NFStudio.App.Core.Smoke/Program.cs:106-107 读 NF_CORE_DLL，if 块以 library 非空为条件；return <code> 门控共 91 处：行 1-105 段 33 处，DLL 块（106-275）**57 处**，末尾 1 处。CI 中 library 为空 → 57 个门控全部不执行 → 直接走到 :277 Console.WriteLine('studio-core-smoke: ok')，exit 0。其中还包含 V6 新加的 ProductionOrderService 4 个 return 240-243 —— 也就是说这项新增测试在 CI 永远不会被执行。
- **为什么重要**：CI 的绿灯只证明「静态类 + 信封」能跑；核心集成、所有 UIA（含所有会碰新页面的）都不在 CI。加上当前 HEAD 根本编译不过，CI 的 msbuild 步骤才是唯一会红的地方，而它在 4 个 dotnet run 之后 —— 也就是说 CI 会在白跑完 4 个测试后才红。
- **复跑**：读 workflow；Select-String -Path app/windows/tests/NFStudio.App.Core.Smoke/Program.cs -Pattern 'return \d+' 分三段计数（33/57/1）。

### TRD-10 [S2] 【实测】test_windows_ops_registered.py 的阈值 >=50 已被实际 431 个 op 甩开一个数量级；只做单向、只扫字面量
- **实测**：用测试同一个正则（\bCall\(\s* 加引号开头的 [a-z][a-z0-9-]*）扫 app/windows/src/**/*.cs（排 bin/obj）→ **distinct 431 / 出现 471 次 / 57 个文件**；全部在 NFStudio.App.Core（App/CoreClient 项目 0）。unknown 为空（431 ⊂ 855）。python -m pytest app/tests/test_windows_ops_registered.py -q → 1 passed in 0.67s。
- **证据**：app/tests/test_windows_ops_registered.py:31-36 唯一 assert len(calls) >= 50；它只断言 calls - registered == []，不查反向（855 - 431 = 424 个已登记 op 在本轮零调用）也不设上限/基线。阈值按当年 51 个 op 定的，现在把扫描面砍掉 8 成也仍绿。同文件正则只收字面量；全 src 另有 80 处非字面量 Call(（wrapper 定义 Call(string op, JsonObject req) => _client.Call(op, req) 等）——若调用方经变量/插值传 op，注册检查看不到。
- **补充**：nf-tools.json 的 431 个被调 op 中 **84 个 documented:false**（文档化 486 / 未文档化 369 全量）；python scripts/nf_tools.py --check 仍报一致（op 855 · digest bb41883597dc…）。
- **为什么重要**：L6.2 的注册门本该防 op 漂移，现在只剩『别全是 0』的 smoke；更关键的是它不限制未用 op 增加，也不验证调用 op 的契约字段/返回用法。
- **复跑**：python .nf-logs/win-audit-2026-12-21/trd_ops.py；pytest app/tests/test_windows_ops_registered.py -q；python scripts/nf_tools.py --check。

### TRD-11 [S2] 【实测+静态】UiSmoke 的结语仍是硬编码的 ui-smoke: ok (26 nav, 26 pages)，与它的 83 个 Check 位点、27 项 nav、133 条 ok 日志矛盾；文档仍写 52 项
- **静态**：app/windows/tests/NFStudio.UiSmoke/Program.cs 共 84 个 Check( 文本（含 1 个本地函数定义）→ **83 个 Check 调用位点**；foreach (var nav in new[]{…}) 27 项（:51），Page(...) 26 次（:82-442）；:452 的 Console.WriteLine('ui-smoke: ok (' + 26 + ' nav, 26 pages)') 写死常量。V6 新增的 Check 集中在 :86-425（订单/流程/配方卡），但无一进入 nav 列表。
- **动态**：唯一 V6 后的实际运行痕迹是未入统一证据的 .nf-logs/scratch/ui-smoke-v609.log（写于 2026-12-16 14:24:41）：139 行、=ok 133、=FAIL 0，最后仍是那句写死的 ui-smoke: ok (26 nav, 26 pages)；results/app 里没有任何 V6 后 UIA 证据（最新的 iade/windows 证据文件是 2026-12-14）。
- **文档**：§13.1 :770 仍写「26 个导航项 + 26 个页面标记 …（52 项检查）」「2026-12-13 … 52 项全 ok」；§17.1 :1091 同。文档 §18.5 只说“没有逐页 UIA 跑 V6 的 49 页”，没有更新 §13 的 52 项口径。
- **为什么重要**：测试日志末尾写着『26 nav/26 pages』会让人以为和旧版一样；真实读取只能看到 133 个 ok 但不知道覆盖什么。且这份动态证据在 scratch（可清理、不在 results/app），复查者不能从仓库正式证据链找到它。
- **复跑**：Select-String -Path app/windows/tests/NFStudio.UiSmoke/Program.cs -Pattern 'Check\(' | Measure-Object（84 含定义）；统计 .nf-logs/scratch/ui-smoke-v609.log 的 =ok 行（133）。

### TRD-12 [S2] 【静态】WorkbenchSmoke 的 code 模式只验证进程活过 2.5 秒，却打印 PASS code editor inline highlight；p2 的修复断言仍接受『重建 0』
- **证据**：app/windows/tests/NFStudio.WorkbenchSmoke/Program.cs:45-52：设置 NF_WORKBENCH_CODE_SMOKE=1 → Thread.Sleep(2500) → if (process.HasExited) return 40 → Log('PASS code editor inline highlight'); return 0。应用侧对应钩子 Pages/WorkbenchPage.xaml.cs:102-106 只是把 BlockText.Text 设成样例 JSON 并 SetCodeMode(true, 'smoke.json')，没有任何高亮/染色断言。:220 if (!repair.Contains('修复：重建')) return 22; → 状态含「修复：重建 0 个…」也通过（文档 §13.2 自己也承认）。
- **为什么重要**：这是把『打开代码模式没崩』命名为『内联高亮』；p2 是回归门，重建 0 也绿会让修复回归被漏过。
- **复跑**：读上述行；Select-String -Path app/windows/src/NFStudio.App/Pages/WorkbenchPage.xaml.cs -Pattern 'NF_WORKBENCH_CODE_SMOKE' -Context 2,4。

---

## C. CI / 门禁（L6.2）

### TRD-13 [S2] 【实测】verify.sh 与 app/gates 对 app/windows 零覆盖；只有 app-native/app-ci 两个 workflow 间接涉及
- **实测**：Select-String -Path verify.sh -SimpleMatch 'app/windows' | Measure-Object → 0；verify.sh 中 pytest 命中 0。app/gates/gates.json 共 9 gates / 40 checks；文本里 windows 仅 1 次 = q6-scripts.paths 的 app/scripts/sign_windows.ps1（gates.json:341，只是一条文件存在检查）；app/windows、UiSmoke、WorkbenchSmoke、App.Core、dotnet 命中均 0。app-ci.yml:57-58 在 ubuntu 上 python -m pytest app/tests -q，其中只有 10 个 test_v6_* 文件 + test_windows_ops_registered.py 引用 app/windows，且全是源码字符串 token 断言（例：app/tests/test_v6_26_contract.py:206-219 断言 PointPage.xaml/.cs、PointService.cs 中含若干 token）。
- **反证实测**：在当前连 XAML 都不合法的树上跑 python -m pytest app/tests/test_v6_26_contract.py -q → 6 passed in 3.01s。这些『Windows 契约』只证明字符串出现过，不证明文件是合法 XML/C#，更不证明能构建运行。
- **为什么重要**：仓库级门禁与 APP 门禁都看不到 Windows 面；唯一编译/打包相关的 app-native 只跑 4/8 个工程（见 TRD-09）。绿色 pytest 会被误读为『Windows 契约已覆盖』。
- **复跑**：上述 Select-String 计数；python app/gates/run_gates.py --json（若需）；python -m pytest app/tests/test_v6_26_contract.py -q。

### TRD-14 [S1] 【静态】AssemblyViewPage 全仓无任何导航/引用 → 不可达；文档 §4.5 声称『无不可达旧问题』与事实不符
- **证据**：82 页 XAML、82 个 xaml.cs；全 src 的 Navigate(typeof(<Page>)) 去重 81 个类型（出现在 97 处），缺的唯一页 = AssemblyViewPage（从 MainWindow.xaml.cs 的 75 个目标里也缺；其余 6 个不在主窗的页 — OrderDetail/ProjectDetail/Review/Induction/Recording/Reflow — 都能从别的页面 Navigate）。grep -r AssemblyViewPage app/windows 只有 Pages/AssemblyViewPage.xaml:3、AssemblyViewPage.xaml.cs:21,31 三处（自身声明与构造器）；无 x:Name/无 Click/无 Activated/无 Page 构造。
- **文档**：§4.5 :176 写「XAML 的按钮按 x:Name/Click 可达，无『不可达四页』旧问题（Security/Portable/Migration/Delivery 已有按钮）」；§18.3 把 AssemblyViewPage 标为 V6-62 新增页。
- **为什么重要**：V6-62 的核心交付（装配视图五段链）用户从任何入口都点不到；文档把『按钮可达』当成『页面可达』是口径错误。
- **复跑**：python .nf-logs/win-audit-2026-12-21/trd_nav.py（输出 never Navigate(typeof): ['AssemblyViewPage']）。

### TRD-15 [S3] 【静态】CI 触发器 vs 测试归属：V6 期间 CI 文件零改动，测试新增全部依赖人工 scratch 运行
- **证据**：git diff --name-only af341b914..HEAD -- .github app/gates app/tests/test_windows_ops_registered.py scripts/verify_workbench_full.ps1 scripts/verify_p2_iade.ps1 verify.sh 为空；.github/workflows/app-native.yml 最后改动 7df6af54e（2026-12-14），早于 V6 全部提交；scripts/verify_workbench_full.ps1 只调用 WorkbenchSmoke 的 core/code/agent/p2/minimal 五种旧模式。
- **为什么重要**：V6 增了 49 页 51 服务，却没有增任何一个 CI 入口、门禁或验收脚本；所谓『可运行判据仍以 tests 与 §13/§17 为准』在 §17 是 12-13 的旧输出。
- **复跑**：git diff --name-only af341b914..HEAD -- .github app/gates scripts verify.sh。

---

## D. 文档真实性（L6.6）

### TRD-16 [S1] 【实测】§0 与 §18.1 重算表 5 项有 2 项错、2 项口径含混；91 和 35,118 是硬错
| 项 | 文档值 | 实测 | 结论 |
|---|---|---|---|
| 原生壳页面 | 82（+49） | 82；新增 49 | ✅ |
| 主窗口导航按钮 / Navigate 目标 | 76 / 75 | <Button> 76（含 1 个 New Window）= **导航按钮 75 个**；MainWindow.xaml.cs 的 Navigate(typeof) 出现 77 次 / 去重 75 种（Import、CommandPalette 各重复 1 次）；全 src 去重 81 种 | ⚠️ 76 不是导航数；75 对 |
| C# 源码行 / .cs | 35,118 / 199 | **34,920** / 199（splitlines；换行符计 34,919；src+tests 36,917；不含 bin/obj） | ❌ 差 +198 |
| App.Core 顶层 .cs | 111（+51 service） | 111；V6 新增 51 个 .cs，与 §18.4 的 51 个名字完全相等 | ✅ |
| C# 唯一调用 op | 91（原 51） | **431 distinct** / 471 次 / 57 文件；另有 80 处非字面量 Call( | ❌ 差 340 |
| nf-tools op | 855 | count=855、ops 长 855、nf_tools --check 一致（digest bb41883597dc…）；documented_count=486、undocumented=369 | ✅ |
| Rust .rs | 172 | **173**（含 app/core/src/bin/nf-app-core.rs；若排除 bin 为 172，文档未声明边界） | ⚠️ 边界 |
| 测试工程 | 8 | 8 个目录 | ✅ |
| V6 git 量 | 43 commits / 162 files / +28,793 / -9 | 同（af341b914..e8472a6ea 与 ..HEAD 对 app/windows 相同） | ✅ |

- **为什么重要**：91 op 与 35,118 行被写进摘要、事实 #10、§18.1；它们是读者会直接引用的『重算值』。这类硬错说明重核是手写而非脚本回填。
- **复跑**：python .nf-logs/win-audit-2026-12-21/trd_counts.py、trd_ops.py、trd_nav.py、trd_gitcounts.py。

### TRD-17 [S2] 【静态】正文大量 12-13 基线残留，与 §0/§18 的新数和已修记录互相矛盾（过期清单）
| 行 | 仍写 | 当前事实 |
|---|---|---|
| :4 / :19 / :1113 | C# 35,118 行 | 34,920 |
| :11 / :18 / :38 / :1115 | 唯一调用 op 91 个 | 431；:38 还据此写「V6 新增 op 的调用点见 §18」（§18 没有） |
| :37 | dist 是 12-12 旧快照、缺 WorkbenchPage.xbf | dist 是 12-14，含 WorkbenchPage.xbf（与同句前半的「82 文件/77.1 MB」和 :25、:849 自相矛盾） |
| :69 | 33 个 Page | 82 |
| :116 | 「所有 12 个服务在局部变量构造」 | AppServices 64 个 nullable service 属性、61 个 new（svccount.py） |
| :146 | 28 个导航 Button；锚点 MainWindow.xaml:10-52 | 75 个导航按钮（+New Window），StackPanel 在 :21-106 |
| :158 | 页面可达性矩阵（33 页） | 82 页；且矩阵里 4 个『不可达』的已加按钮、另有新不可达页 AssemblyViewPage（TRD-14） |
| :514 / :942 | IadeWorkspaceService 31 个 iade op | 33 个 distinct iade-* 字面量（trd_svcops.py） |
| :581 / :598 / :600 | op 面 164 名；Windows 调用 51 个；一致 167 op / digest 4a77… | 855 / 431 / 855，digest bb41883597dc… |
| :610-611 | PDF 导出不实现（NF-EXP-004）；打印未实现 | 已实现：app/core/src/ops/export.rs:303,318、app/core/src/pdf.rs、Pages/ReaderPage.xaml:13、ReaderPage.xaml.cs:92,106（§17 自己记了 12-14 修复） |
| :621-623 | §9.4 仍把「picker 给 pdf/docx」「导出找 export-<fmt>」「nf-tools 缺 2 op」列为现患 | 已修：ImportPage.xaml.cs:47-51 只留 md/markdown/txt/json/yaml…；ExportHistory.cs:43-45 找 result.<fmt>；§17 有修复记录 |
| :741 | 本件 §5–§7 的代码清点：33 页、51 op | 82 / 431 |
| :770 / :896 / :1047 / :1091 | UiSmoke 26 导航 + 26 页面 = 52 项 | 83 个 Check 位点、27 个 nav 标签（含 Orders）、133 个 ok 的实际日志；结语行写死 |
| :847 | dist 74 文件 / 52.4 MB | 82 文件 / 80,892,311 bytes（77.14 MiB）；同节 :849 又说 82 / 77.1，未标哪句是历史 |
| :896 | 「UiSmoke 已重写为 52 项真判据」 | 同上 |
| :934 | MainWindow 两列壳、28 个导航 | 75 个导航按钮（含 V6 48 个），且无 ScrollViewer |
| :935 | AppServices「12 个服务装配」 | 64 个 service 属性 |
| :939 | 「其余 31 页（§5）」 | 其余 80 页（82-2），V6 的 49 页在 §18.3 只有标题清单 |
| :949 | ops/mod.rs op 分派（164 名） | 855 |
| :13.1 表（:767） | App.Core.Tests「布局 clamp/roundtrip、Agent 策略」 | 还覆盖 export verifier、HomePaths、SetMarkdown、session store、PrintPaginator、AssetLibrary、CapabilityCatalog（V6）等 |
| :13.1（:765） | CoreClient.Tests「2 条断言」 | 2 个 [Fact]、5 个 Assert.*（3+2） |

- 注：§18.5（:1188）与开头（:4）已声明 §2/§4.1/§5/§9.2 是 12-13 基线未逐段重写；但正文没有任何就地『已过时』标记，读者按目录顺序阅读仍会被误导；而 §9.3/§9.4 的已修项连声明都没有覆盖。
- **复跑**：Select-String -Path app/docs/WINDOWS_IADE_ARCHITECTURE.md 搜 '33 页|28 个|12 个服务|164|51 个 op|52 项|35,118|91 个'；再对照 TRD-16 的脚本。

### TRD-18 [S2] 【静态】发行状态的内部矛盾 + 12-13 的『实测』被当成现证据
- **矛盾**：§0 表 :25 写「待重发：dist/win-x64 仍是 2026-12-14 快照，未含 V6 增量」；同页 :37 写「dist/ 不入仓且是 12-12 旧快照（缺 WorkbenchPage.xbf）」；§14.3 :847 写「74 文件 / 52.4 MB」，:849 写「已重发为 82 文件 / 77.1 MB」。实测唯一现状：82 文件 / 80,892,311 bytes，含 WorkbenchPage.xbf（33 个 Pages xbf），不含任何 V6 页。
- **证据链**：§17.1 :1058-1091 全部是 2026-12-13/14 的输出（含 UiSmoke 52 项、WorkbenchSmoke -- p2 重建 1）；results/app 的 2026-12-12_iade-* 与 RELEASE_ARTIFACTS-2026-12-14.json 是 12-14 的；没有 12-15 之后 V6 的任何 results/app 记录。§18.5 声明不把 V6 写成『已通过』，但 §13.1 的『已知状态』列与 §17.1 仍是现在时。
- **为什么重要**：当前真实状态是『HEAD 不能构建 + 无当前证据』；文档同时保留「已重发 82 文件/77.1MB」「12-12 旧快照」「待重发」三种互斥说法，读者无法知道该信哪一个。
- **复跑**：Get-ChildItem app\windows\dist\win-x64 -Recurse -File | Measure-Object Length -Sum；Select-String -Path app/docs/WINDOWS_IADE_ARCHITECTURE.md -Pattern '12-12 旧快照|待重发|74 文件|82 文件'。

### TRD-19 [S3] 【实测】§13.1 的测试工程覆盖描述过窄/过时：App.Core.Tests 的 47 个 Check + 7 throw 只被写成『布局 + Agent』；IadeSmoke 的 5 个 Check 状态描述仍准确
- **App.Core.Tests**：Check 调用 47 处 + 行 173-186 的 7 处 throw new Exception = 54 个布尔判据；覆盖 layout（8）、AgentPolicy（6）、ExportVerifier（3）、HomePaths（4）、SetMarkdown（1）、session store（5）、PrintPaginator（5）、AssetLibrary（2）、CapabilityCatalog（9，V6 新增）。文档 §13.1 只列前两项。
- **IadeSmoke**：源码 5 个 Check（iade-page、import-file-picker、search-pagination、repair-workspace、export-asset-picker），any fail → exit 3；.nf-logs/iade-smoke/run.log 实为 1 PASS / 4 FAIL（repair-workspace：状态是「修复：重建 0 个块缓存」→ 它的判据明确拒绝重建 0），文档『四项全 FAIL』准确但漏了 iade-page 是 PASS。
- **复跑**：python .nf-logs/win-audit-2026-12-21/trd_asserts.py / trd_asserts3.py。

---

## E. 『V6 批次未编译』单列统计（供 lead 直接引用）

**结论：V6-01–V6-62 的 Windows 增量（43 commits / 162 files / +28,793）从未整体通过一次编译。** 阻断分 4 波，逐波绕过（只在 .nf-logs/.../buildtest、cfix 的 scratch 副本里 patch）后，错误数仍为 4 → 16 → 1 → 106；日志与错误分类都是实测（lead 跑、本 agent 读日志与源码复核）。

| 波 | 触发条件 | 日志 | error 诊断数 | 主要位置 |
|---|---|---:|---:|---|
| 0 | 原始 HEAD，Release x64 MSBuild | msbuild-release.log | 4（WMC9997×4） | DeliveryFormPage.xaml:10 / DomainPackWizardPage.xaml:19 / ReferenceImpactPage.xaml:70 / WorkspaceBundlePage.xaml:52 |
| 1 | 副本中修掉 4 个 XAML 后 | msbuild-scratch.log | 16 | OrderDetailPage.xaml.cs:761,763,768（lock 参数，CS1001/CS1003/CS1525/CS1002/CS1026）；SlotTasksPage.xaml.cs:309-310（跨行字符串，CS1010/CS1002） |
| 2 | 副本中修掉该两处 C# 后 | msbuild-scratch2.log | 1（CS0246） | RecipePage.xaml.cs:137 CoreResponse 缺 using |
| 3 | 副本中加 using 后 | msbuild-scratch3.log（同 v6-cfix5-msbuild.log） | **106**：CS1061 103 / CS0165 2 / CS0136 1；26 个文件 | CoreResponse.StructuredContent 50（7 文件 48 行）；CoreError.Path 48（24 文件 24 行静态 grep）；AppServices.Environment 遮蔽 5（AppServices.cs:49,87,89,104,119,122）；CS0165 CandidatesPage:176、PackageSourcePage:235；CS0136 MappingPage:382 |

**佐证**：App.Core 单独 dotnet build 通过（lead 实测：0 warning / 0 error / 10.32s）；CoreClient 只有 4 个成员、没有 V6 页面要用的 StructuredContent / Path；bin/x64/Release Pages xbf 36（12-16 21:44），bin/Debug 38（12-16 23:47），源 82；git status --short -- app/windows = 空。也就是说：**不是 dirty tree 的偶发问题，是 V6 提交本身没有经过构建。**

复跑入口：Get-ChildItem .nf-logs/win-audit-2026-12-21 -Filter 'msbuild-*.log' 后 Select-String -Path <log> -Pattern ': error '；XML 独立复核见 trd_errorstats.py（输出 xaml total 84 bad 4）。

---

## F. 附录

### F.1 八个测试工程：断言位点与覆盖（静态计数，排 bin/obj）
| 工程 | 类型 | 断言位点（静态） | 覆盖面 | CI（app-native） |
|---|---|---|---|---|
| NFStudio.CoreClient.Tests | xUnit | 2 [Fact] / 5 Assert.* | CoreResponse.Parse ok/err 两例（CoreResponseTests.cs:9-28） | ✅ dotnet test |
| CoreClientSmoke | console | 4 个 return 门控 + DLL 存在才跑的 ABI/capability-list | 信封 ok/err（内联）+ FFI 装载/ABI/capability-list（:15-23） | ✅ 给了 NF_CORE_DLL |
| NFStudio.AiSmoke | console | 5 个 return 门控（1,3,4,5,2） | Offline provider 必失败、Translation fake、AiRouter+预算、预算耗尽、本地 loopback OpenAI-compatible mock | ✅ |
| NFStudio.App.Core.Tests | console | **47 Check + 7 throw = 54** | layout/agent/export verifier/HomePaths/SetMarkdown/session/PrintPaginator/AssetLibrary/**CapabilityCatalog（V6-04，9）** | ❌ 不进 CI |
| NFStudio.App.Core.Smoke | console | **91 个 return N 门控**：前 105 行 33，DLL 块 57，末尾 1 | 静态：FeatureRegistry/StudioWorkspace/project/pack/receipt/print/find-merge/share/portable/backup/style/security/translation…；DLL 块：Production/IADE/订单(240-243)/增量/CCOS/Agent/Batch/Delivery/Migration 等 | ✅ 跑，但无 NF_CORE_DLL → 57 门控全跳、仍打印 ok |
| NFStudio.UiSmoke | UIA | **83 个 Check 调用位点**（含本地 Check 定义共 84 文本）；27 nav 名；26 次 Page() | 26 个旧页 + Orders/OrderDetail 流程（V6-01..07）；Recipes 做法卡（V6-08）；Import/Editor 装配；**48 个 V6 nav 未断言** | ❌ |
| NFStudio.WorkbenchSmoke | UIA | 0 Check/Assert；32 个 return N；7 模式 | 旧 WorkbenchPage（W1-W5/p2/code/agent/print/minimal）；**V6 后未改** | ❌ |
| NFStudio.IadeSmoke | UIA | 5 个 Check；fail→exit 3 | 旧 IadePage：页存在、文件选择器、搜索分页、修复、资产导出选择器；最近日志 1 PASS/4 FAIL | ❌ |

### F.2 复跑输出节选（本轮实跑）
- python trd_counts.py → src cs files 199 lines 34920；pages xaml 82；Button tags MainWindow 76；Navigate(typeof) MainWindow.cs 77 distinct 75；nf-tools count 855；rs 173；tests dirs 8。
- python trd_ops.py → literal-op distinct 431 total occurrences 471 files 57；unknown []；registered 855；Call( non-literal count 80。
- python trd_nav.py → never Navigate(typeof): ['AssemblyViewPage']；nav button labels NOT in UiSmoke list 48。
- python -m pytest app/tests/test_windows_ops_registered.py -q → 1 passed in 0.67s。
- python -m pytest app/tests/test_v6_26_contract.py -q → 6 passed in 3.01s（同一棵 XAML 不合法的树）。
- python scripts/nf_tools.py --check → 一致（op 855 · digest bb41883597dc…）exit 0。
- python scripts/workflow_policy.py --json → issues: []，pinned_uses 95。
- python scripts/nf.py approve --verify → [FAIL] 批准已失效（对象内容已改）：protocol/conformance_report.json，exit 1。
- python app/scripts/release_gate.py --manifest app/windows/dist/RELEASE-ARTIFACTS-win-x64.json --allow-unsigned → ok:false hashes_ok:false size_ok:false sha256_ok:false，exit 1；换 results/app/RELEASE_ARTIFACTS-2026-12-14.json → ok:true hashes_ok:true exit 0。
- python trd_errorstats.py → xaml total 84 bad 4；scratch3 total error lines 106；Counter({'StructuredContent': 50, 'CoreError.Path': 48, 'Environment shadow': 5, 'CS0165': 2, 'CS0136': 1})；distinct files 26。
- python trd_gitcounts.py → af341b914: 99 .cs / 9832 行 / pages 33 / call 53 / appcore 60 / rs 110 / nf-tools 168；e8472a6ea 与 HEAD: 199 .cs / 34920 行 / pages 82 / call 431 / appcore 111 / rs 173 / nf-tools 590（e8472a6ea）→ 855（HEAD）。

### F.3 未验证 / 边界
- 我**没有**重跑 MSBuild 或任何 UIA/WorkbenchSmoke/App.Core.Tests（HEAD 不可构建；UIA 需真实桌面 + 当前 exe）。第 0 波 4×WMC9997 来自 lead 的 msbuild-release.log；第 1-3 波来自 lead 的 scratch 日志，本 agent 只复核了日志统计、XML 解析与源码行。
- 未跑完整 verify.sh（小时级）、未跑完整 pytest app/tests（尝试 11 个文件的组合在 120s 内未完成，未取到结论，故不引用）。
- results/app 中 Windows 相关证据的最新时间：RELEASE_ARTIFACTS-2026-12-14.json 2026-12-14 14:48；iade 证据 12-12/12-13；未发现 V6 后新增的正式证据文件。
- 文档 §3.x/§5.x/§6/§7 的逐条代码锚点未全量重核（本轮范围是 L6.1/L6.2/L6.3/L6.6 的数字与清单）；只看与本次结论相关的锚点。
