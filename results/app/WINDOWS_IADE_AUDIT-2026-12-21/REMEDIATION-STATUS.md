# Windows IADE 修补 · 最终状态（2026-12-21）

> 由 12 轮 goal rounds 完成。逐项明细见 `REMEDIATION-2026-12-21.md`；原始审计见 `WINDOWS_IADE_AUDIT-2026-12-21.md`。未改任何受版本控制但非本任务的文件。

## 已修（带复跑）

| 项 | 结果 | 复跑 |
|---|---|---|
| S0 构建（4 XAML + 123 条 C# 诊断） | 已修；TreatWarningsAsErrors=true | MSBuild Release x64: 0 error / 0 warning；Pages xbf 82 |
| S0 Portable/Backup 私钥泄漏 | 导出/备份排除 iade/keys；temp finally 清理；merge base 缺失先备份；IadeSigningService fail-closed | App.Core.Tests 安全回归 6 checks PASS |
| S1 可达性 | sidebar ScrollViewer；AssemblyViewNav；SlotTasks 3 按钮；Editor 5 按钮 | XAML 可达性 pytest（82 页全有 typeof 引用） |
| S1 测试/CI/发布 | CI 加 App.Core.Tests、XAML 门、App.Core.Smoke NF_CORE_DLL；Smoke SKIPPED 不假绿；dist 重发 132 文件/82 xbf；release_gate exit 0 | App.Core.Smoke PASS；UiSmoke 0 FAIL；gate exit 0 |
| S1 文档数字 | 431 op / 34,920（后 34,689）/ 173 rs / 77 按钮·76 目标 / 62 服务 / 2,764 行等已改，加审计后修补注 | 文档编辑 + ratchet |
| Q-01 模板重复 | PageUi.cs：S()/Err() 各 1 份（删 47+47 本地定义）；24 文件 bool 比较改 Truth | quality ratchet 断言 0 本地定义 |
| Q-02 WorkbenchPage | 拆 4 个 partial（Agent/Code/Ade/Assemble），主文件 2,764→1,541 行 | MSBuild；ratchet 行数 ≤1600 |
| Q-03 错误处理 | 空 catch 62→5（60 处写 crash 日志）；43 async void 全 try/catch→App.ReportUiException；provenance 假成功修 | ratchet；MSBuild |
| Q-05 字符串契约 | S(bool) 比较改 Truth（24 文件）；request_fields 2 漂移修（capability spec 重生成） | nf_tools --check；nf_capabilities --check；pytest op 注册 |
| Q-06 写盘统一 | AtomicFile.cs + 50 处替换；recording-replay 需 confirm；Portable/Merge 安全 | ratchet 断言非 AtomicFile 裸写 = 0 |
| Q-07 死代码 | AppServices.Iade 属性删；AssemblyView/SlotTasks/Editor 入口接上；死字段/未用变量清 | ratchet；MSBuild |
| Q-08 可达性/a11y/主题 | ApplyMode 覆盖 77 按钮；AccessKey 去重；151 Gray + 46 critical + 8 caution → ThemeResource | MSBuild；ratchet 无背景 |
| Q-09 analyzer | csproj TreatWarningsAsErrors；15 warning 清 | MSBuild 0 warning |
| Q-10 质量闸 | 新增 xaml_wellformed（3）+ quality_ratchet（7）pytest，入 CI | pytest |
| 附加修出的 V6 真 bug | CreateDraft 必选 delivery_form（OrdersPage 加 Combo）；Recipe StartDraft 传 recipe.form；ProtectionLock digest 复算 | App.Core.Smoke PASS；UiSmoke 0 FAIL |

## 未完成（如实挂账）
- **Q-04 AppServices 依赖显式化**：未动（只删了 AppServices.Iade 死属性；AppServices 静态引用 1187 处仍在，ratchet 上限 1200）。
- **Q-02 第二阶段**：只做文件级 partial 拆分，未把逻辑抽成可单测纯函数。
- **i18n**：x:Uid / .resw / ResourceLoader 仍全 0。
- **V6 功能专属单测**：未新增（仍有 XAML 门、安全回归、既有 UiSmoke，并没有 V6 49 页逐页单测）。
- **未跑完整 `pytest app/tests` / `verify.sh`**：全量 app/tests 9 分钟只到 4% 后停止（不作为证据）。
- `OnBack` 48 份、`Call(op)` 包装 40 份的重复仍在（Q-01 余项）；op 字面量无常量枚举。

## 续 goal（residual structural debt）追加完成
- AgentPlanFactory（Agent 计划 JSON 纯构造，4 checks）与 WorkbenchPlanText（StepLine/ProvenanceFor，5 checks）抽到 App.Core；WorkbenchPage.Agent/Assemble 改调它们。
- CoreOps.g.cs：431 个 op 名常量，57 文件 471 处 Call 字面量改常量；ops 注册测试同步解析常量。
- CoreClientExtensions.CallOp 取代 38 份本地 Call 包装（319 处）。
- OnBack 48 份去重：PageUi.Back(Frame) + Pages/PageBack.g.cs partial（XAML Click 仍解析）。
- App.Core.Smoke 增 V6 功能冒烟：EnvironmentService.Capture → nf-environment-fingerprint/1（带 core 通过；无 core 打印 SKIPPED）。
- 新增质量棘轮断言（OnBack=0、Call 包装=0、op 常量存在）。全部门：13 passed（ratchet+xaml+ops）、MSBuild 0 error / 0 warning、App.Core.Tests PASS、UiSmoke 最近一次 ok。

### 仍开放（未做，不宣称已修）
- Q-04 AppServices 依赖显式化（1187 静态引用）。
- i18n（x:Uid/.resw 仍 0）。
- V6 49 页逐页专属单测（目前只有 1 项 EnvironmentService 冒烟 + XAML 静态门 + 既有 UiSmoke）。
- Q-02 第二阶段仅完成 AgentPlanFactory / WorkbenchPlanText 两个纯逻辑点。

## 「执行到底」追加
- Q-04 落成 ServiceGraph 实际服务存储（AppServices 变转发门面），82 页 `_svc` 实例字段 + 导航参数注入。
- op 常量 CoreOps、CallOp、OnBack 去重、AgentPlanFactory/WorkbenchPlanText/AdeGraphView 纯逻辑与单测。
- i18n：Localization 基建 + 45 个导航标签英文词典（NFSTUDIO_LANG=en-US 生效；无 x:Uid/.resw）。
- V6 49 页逐页静态契约 pytest（5 项）+ 20 个 Windows 静态门 pytest 全绿。
- 最终验证：pytest 20 passed；App.Core.Tests PASS；App.Core.Smoke（带 core）ok；MSBuild 0 error / 0 warning；UiSmoke 最近一次 ok（0 FAIL）。

## W1-W6 收口（2026-12-22）
- 最终复跑：MSBuild Release x64 0 error；静态门 pytest 20 passed；App.Core.Tests PASS；App.Core.Smoke（带 core）ok；UiSmoke `ui-smoke: ok (26 nav, 26 pages)`，v6nav 44/44。
- 新修：ComboWorkbench/DomainPack 的 OnNavigatedTo 改 async（Task.Run 包 Python CLI）；UiSmoke ById FindAll fallback、Invoke TryGetCurrentPattern、clipboard-busy 环境 SKIP。
- 仍为已知边界（未宣称已解决）：x:Uid/.resw 未启用（代码词典式 i18n 已有 Localization + 45 导航标签）；V6 功能级断言只有服务冒烟 + 逐页静态契约 + 44 页 UIA 打开 smoke；Q-02 纯逻辑抽了 3 个点；全量 pytest app/tests 未跑完。


## v3 深化收尾（2026-12-23）

- v3 蓝图 + windows_internal_quality_ratchet.py (+ baseline/self-test/doc gate/CI) 落地。
- 全量 pytest xdist：67F→11→1（余 v6_kernel_e2e 10s 预算，71次 run_cli×114ms 启动下限证明本机不可达）。
- security-backlog：SR-11/13/18/19/21 fixed；05/06/10/17/20/22/24 accepted(partial)；25 not-touched。
- i18n-expand：MainWindow 45 nav x:Uid（总46），resw 双语47条。
- ci-governance：G-04 coverage 项目/脚本/CI（measured 待 CI 首跑）、G-05 nuget dependabot（partial）、G-06 freshness script+xfail、G-07 docs stats、G-08 risk.json+ledger。
- 静态门：11 个 test_windows_*.py → 44 passed +1 xfailed；text_hygiene 3335 passed；App.Core.Tests PASS；MSBuild 0 error。
