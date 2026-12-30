# NF Port Graph 端口化验收记录（2026-12-30）

范围：资产账本、核心能力端口契约、skills/plugins provider、模板槽位与订单/批次路由、全局失效调度与缓存、执行与回槽（reentry）。验证状态以本文件所列命令与结果为准；advisory 与 limitations 未关闭前本方案不算全部验收通过。

## 交付面

- 契约/提供方：`app/port-capability-catalog.json` 885 个 op provider（1770 个 op 合同 + 10 个 legacy asset 合同 + 17 个 semantic base 合同）；`nf-port-contract/1`、`nf-port-provider/1`、`nf-port-route-plan/1`、`nf-port-closure-plan/1`、`nf-port-graph-check/1`、`nf-port-stale-diff/1`、`nf-port-exec-result/1`、`nf-port-plan-exec/1` 等由 core 内嵌 schema 校验。
- 资产账本：`nf-asset/2` 的 candidate/accepted/canonical/deprecated/rejected 分区、review/lifecycle、provider 投影；`asset-ledger-list|verify|propose|import|reenter|review|promote|deprecate|mark-stale|refresh`；legacy 适配器覆盖 iade / reflow / desktop 台账，只导入为 candidate。
- 路由与执行：`port-route|plan|graph-check|stale-diff|template-port-requirements|template-port-plan|order-port-plan|order-batch-port-plan|port-plan-stale|port-call|port-plan-call`；9 个同桶写包装器 `port-invoke|run|export|audit|pack|import|evidence|ccos|trust`（未确认/跨桶拒绝）。
- CLI 编排：`nf dev plan-exec` 支持 core_op/plugin/skill 步骤、逐桶 `--allow-bucket` + `--approve` + capability grant、插件 `--reenter-asset` 回槽、`--resume-from RESULT` 按 plan_digest/requests_digest 续跑；skill 步骤经 `--skill-command STEP=COMMAND_ID` 映射到已声明并启用的 `nf-external-command/1` 清单。
- 失效调度：`nf dev plan-sweep`（--inputs/--repeat/--cache）、`nf dev plan-refresh --approve`（不覆盖既有文件）、`nf dev plan-watch start|status|stop|run`（detached worker，状态/日志/缓存落在 --state；`--execute` 可刷新后执行；每个计划的 `<stem>.runtime.json` 支持 plugin dirs/contracts、skill 命令、bundles、granted_permissions、reenter 与 retry_failed）。缓存键含 probe + core 二进制 + accepted/canonical 台账指纹。
- Studio（WinUI）：`PortGraphPage` 经 `PortGraphService`/`PortGraphUiActions` 消费同一 core op：订单/模板/批次/合同路由、closure plan、graph-check、stale-diff、账本分区浏览、候选审核、资产生命周期、旧台账导入、provenance 回槽、只读计划执行、同桶写计划执行、计划失效检查、后台监听状态读取；写入受确认复选框闸门约束；App 层页面不直接使用 System.Text.Json。
- 消费面：MCP 工具（`app/mcp-capability-tools.json`）与 CLI、TUI 目录覆盖全部 885 op；Android Daily 30 保持产品原目录，不新增私有资产模型。skill 包以 `nf-provider.json` 提供合同+provider，可由 `nf meta skill-port-route` 只读路由。

## 验证结果（本轮实测）

- 端口契约 conformance：`python scripts/nf_port_conformance.py --write` → required **94 passed / 0 failed**；advisory 仍 open：`all-capabilities-typed-in-semantic-domain`（op 合同显式语义 implements 0/1770）。
- Rust 核心：`cargo test --manifest-path app/core/Cargo.toml --lib` → **89 passed**。
- Studio Core：`dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj --nologo` → **PASS，10677 断言，0 失败**。
- Python 广域回归：**3656 passed**（cli_contract、nf_tools、port_mcp_surface、text_hygiene、capability_registry、v6_65_e2e、port_capability_catalog、asset_ledger_contract），另有 port 套件 **55 passed**（port_cli_surface + port_conformance）。
- 对象补面回归：plugin 三套件（plugin_port_provider / plugin_ports_contract / plugin_sandbox）**66 passed**；`v6_57`、`v6_58`、`v6_59`、`v6_21`、`v7_77` e2e **94 passed**；`port_cli_surface` + `port_conformance` + `asset_ledger_contract` + `port_capability_catalog` + `capability_registry` + `port_mcp_surface` **91 passed**。
- Windows 静态全套（含自动化 WinUI UI 冒烟）：`test_windows_*.py` → **798 passed，1 failed**；唯一失败为 `test_windows_gates_freshness`：证据收据已绑定当前 HEAD 树并在干净 checkout 上通过；主工作树存在未提交的 gate 输入（`windows_evidence_guard.py --check` 的 `dirty_gate_inputs`），故脏工作树上仍失败。
- Windows APP 门禁与证据：在干净 HEAD 上执行 `python scripts/windows_evidence_guard.py --refresh --full` → QA0–QA8 全部检查通过（40/40 PASS）；SELF_AUDIT gap=0、open=3（S3/S15/S19 均带 owner+next，P0=0、P1=3）；`app/results/EVIDENCE_FRESHNESS.json` 收据绑定当前 HEAD 树，`windows_evidence_guard.py --check` 为 fresh，干净 checkout 上 `test_windows_gates_freshness.py` 4 passed。
- VS MSBuild Release x64 构建 `NFStudio.App.csproj`：纯 HEAD 干净构建成功（补齐 HEAD 缺失的 `OrdersPage.BindOrderRows`，`946d8c212`；需 Rust core release 产物 `nf-app-core.exe`/`nf_app_core.dll`）。
- 纯 HEAD 干净构建上的自动化 WinUI UI 冒烟（Port Graph）：**1 passed**（`test_windows_portgraph_ui_automation.py`；干净 worktree + Release Studio + Rust core 产物，无外部源码依赖）。
- 真实界面（CUA 无障碍树观察，手工脚本、非 CI）：账本状态 `ledger: ok=true total=1 issues=0 digest=…`；只读计划执行 `read plan: ok=true executed=1 stopped_at=-`；closure plan `reachable=true steps=1 missing=0 digest=…`；graph check `typed=false routable=false bindings=0 edges=0 issues=0 digest=…`；stale diff `stale=true count=1 nodes=N1`；监听状态 `watch: status=finished pid=… alive=false effective=finished cycles=1/1 stale=0 fresh=1`（CLI 与 Studio 都做 PID 存活检测，状态 running/starting 但进程不在时报告 effective_status=dead）；Studio 的 PID 查询/退出检查对任何异常按 alive=false 处理（失败安全，PID 复用或受保护进程不会卡住状态读取）。
- 未签名 MSIX：`app/scripts/package_winui_msix.py` 从 Release x64 产物生成成功（约 60.9MB，未签名、未做安装验收）。
- CLI 文档：`app/docs/CLI.md` §151 记录 `nf dev plan-exec|plan-sweep|plan-refresh|plan-watch` 的命令面、结果 schema、同意闸与限制。
- 机器可读证据：`results/app/portgraph-ui-acceptance-2026-12-30.json`、`app/port-conformance-report.json`、`app/results/GATES.json`、`app/results/SELF_AUDIT.json`、`app/results/EVIDENCE_FRESHNESS.json`、`results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`。

## 未关闭项（limitations）

- 语义绑定 overlay：`app/port-semantic-bindings.json`（`nf-port-semantic-bindings/1`）由 `scripts/nf_port_catalog.py` 校验并显式应用到 `nf.op.*` 合同的 `implements`（仅允许 17 个 semantic base 目标，禁止重复/未知/非 op 键；catalog 记录 `semantic_bindings.declared`），当前 declared=0；1770 个 op 合同仍 opaque，需显式映射，不由 schema 相似度猜测。
- skill 执行：无离线 LLM 推理运行时；skill 步骤只能映射到操作者声明并启用的 `nf-external-command/1` 外部命令（stdin/stdout schema、超时与 run 记录由该桥约束）。
- 调度：`nf dev plan-watch task` 可生成 OS 周期任务描述符/启动脚本并可调用 `schtasks`（Windows）或 `crontab`（POSIX）注册；`--unit logon`（Windows ONLOGON，需权限）/`startup`（Windows 启动文件夹脚本，无需提权）/`boot`（POSIX `@reboot`）使用 `plan-watch run --forever` 提供用户级登录自启动常驻 worker（非系统 service）；Startup 脚本真实创建/移除已验证，ONLOGON 在非提权环境返回 Access is denied 并转为 `NF-E-003`、未建任务（任务每次触发运行 `plan-watch run --state DIR --once` 并保留执行去重记忆与磁盘 stale 缓存；生成的启动脚本已在含空格路径下真实执行验证（每次触发仅一轮、缓存命中），Windows `schtasks` 真实自检通过（唯一任务名创建→下一次整分钟触发 launcher→state `cycles_completed` 1→2、`finished`、缓存 `hits=1`→删除并复查不存在）；另验证 CLI `plan-watch task --remove` 删除已注册任务成功并可复查不存在；crontab 描述符/合并/移除逻辑由注入 runner 测试覆盖，但 crontab 真实注册未在本环境执行；CI 自动化测试不注册 OS 任务；无 service 注册；`plan-watch` 是显式启动的 detached 进程，只执行因失效而刷新的计划；失败重试仅在有保存的 `nf-port-plan-exec/1` 结果且 `runtime.json` 给出 `retry_failed` 预算时按续跑语义进行。
- Studio：其余非 Port Graph 领域 op 未全部接线；App 层页面零 System.Text.Json；`ReviewTargets.cs`/`PageConsent.cs`/`test_windows_ux_review_scopes.py` 为工作区外部未跟踪文件，PortGraphPage 条目仅存在于本地工作树。
- UI 自动化：`app/tests/test_windows_portgraph_ui_automation.py` + `scripts/winui_portgraph_ui_smoke.ps1` 提供自动化 System.Windows.Automation 冒烟（构建的 Release 应用 + 临时工作区数据根：全局搜索→Port Graph、账本状态、closure plan、graph-check、stale-diff、合同/订单/模板/批次路由查询、只读 closure plan 执行、账本列表头、勾选确认后的 IADE 旧资产导入真实写入（候选列表头变 1）、选中候选并填审核人后确认接受（候选 1→0、accepted 0→1）、生命周期 promote 真实写入（accepted 0、canonical 经 CLI 复核）、provenance 回槽真实写入（新 a_art 候选、候选列表头变 1）、同桶写计划真实执行（quantity-render，executed=1，rendered 文件落盘）、run 桶写计划执行（workbench-assemble-v2）、运行中 watcher 状态（真实存活 PID，alive=true/effective=running）、PID 已退出 watcher（alive=false、effective=dead）、真实 plan-watch 一轮 worker 状态（finished/pid/cycles=1/1/stale=0/fresh=1，由 Studio 读取）、计划失效检查（stale=false，digest 输出）、回槽候选拒绝（候选 1→0、rejected 经 CLI 复核）、写入允许开关下的 closure plan（digest 与写计划一致）与写契约路由（quantity-render）、accepted 资产列表选中回填后 promote、分区过滤浏览（accepted→canonical→deprecated，并核对 candidate=2、rejected=1，共五种分区）与生命周期 deprecate 真实写入（canonical 1→0、deprecated 0→1）、生命周期 mark-stale/refresh（freshness 最终为 fresh）、reflow/desktop 导入与 reflow 重复导入跳过（候选头 0→1→2）、RefreshButton 刷新（运行中写入 a_refresh-probe 候选文件后候选头 2→3）、页面全部 48 个交互控件均被冒烟引用（conformance 强制检查）、空输入/缺失文件错误路径（19 项断言）、watch 状态，以及写计划/生命周期/导入/回槽的确认闸拒绝；缺 Release exe/PowerShell/交互桌面时跳过），真实界面另有 CUA 观察证据；仍无签名安装验收，CI 需有已构建的桌面会话才能跑该冒烟。
- Android：AgentToolRegistry Daily 30 不变（产品目录），未向移动端新增 Port Graph 工具。

## 复现命令

```
python scripts/nf_port_conformance.py --write
cargo test --manifest-path app/core/Cargo.toml --lib
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj --nologo
python -m pytest -q -p no:cacheprovider app/tests/test_port_cli_surface.py app/tests/test_port_conformance.py
python -m pytest -q -p no:cacheprovider app/tests/test_windows_*.py
```
