# SUBAGENT I-01 报告 · Diagnostics 结构化

- Timeline: `tree=tree-8e24d54d8f5d9ac3` / `task=i-01`
- 范围：I-01 审计未过项（每 op 字段、runId/session 关联、perf.json 同源、50×10MB 可配置轮转）；未 commit / reset / stash。
- 未改：threshold / baseline / GATES / SELF_AUDIT / conftest / tests list；未改其它服务逐条插桩。

## 做了什么

### 1) 统一出口 op 观测（不逐服务散落）
- `app/windows/src/NFStudio.CoreClient/CoreOpTrace.cs`：新增 `ICoreOpObserver` + `CoreOpTrace`（唯一 `op_id` 生成、Start/End 通知，observer 异常吞掉不影响核心调用）。
- `app/windows/src/NFStudio.CoreClient/CoreClient.cs`：`CoreClient.Call` 在原生 ABI 调用前后统一包一层 `Stopwatch`；成功/失败/异常/NULL 返回都走同一个 `finally`，记录 `{op_id, op, name, duration_ms, ok, error_code}`（并带 `errorCode` 别名 / `exit`）；异常路径 `error_code = 异常类型名`。所有服务 `_client.Call(...)` 自动覆盖，源码中 `CoreOpTrace.Notify*` 只出现在 `CoreClient.cs`。
- `CoreClient.CreateForTest(Func<string,string?>)`：仅测试用托管 invoker 走同一 `Call` 链（`InternalsVisibleTo NFStudio.App.Core.Tests`）；不改变生产 `Load` 行为；`Dispose` 对空库句柄加了保护。
- `app/windows/src/NFStudio.App.Core/CoreOpDiagnostics.cs`：observer 桥接 `StartupDiag`；`AsyncLocal` 维护当前 `op_id` 栈，同一操作期间任意 `StartupDiag.Mark(...)` 自动继承 `op_id`，start/end 共享同一 `op_id`、`run/runId/session/sessionId`；支持嵌套 op 的父子恢复。
- `app/windows/src/NFStudio.App.Core/StartupDiag.cs`：`Mark` 所有事件带 `run/runId/session/sessionId`；op 事件：`stage=core_op_start` / `core_op`，含 `event/op_id/op/name/op_name/duration_ms/ms/ok/error_code/errorCode/exit`。`WriteCrash` 同样带 run/session/op_id。`I01DiagnosticsLifecycleTests` 断言 start/end/操作中事件/失败 op 的关联与字段。

### 2) 可配置轮转：默认 50 文件 × 10MB，越界删最旧
- `StartupDiag.ConfigureRotation(maxLogBytes, maxLogFiles, maxCrashFiles)`，默认 `10L*1024*1024` / `50` / crash `20`；`MaxLogBytes/MaxLogFiles/MaxCrashFiles` 只读属性可查。
- `Mark` 追加前按 UTF-8 字节计算：`current + lineBytes > MaxLogBytes` 先轮转（`.ndjson` → `.1`，旧 `.i` → `.i+1`，删 `.MaxLogFiles-1`）；每次追加后 `TrimOldLogs` 按 `LastWriteTimeUtc` 从最旧删到总数 ≤ `MaxLogFiles`（跨日期也生效，不删当前活动文件）。
- 崩溃文件保留数也接入同一配置（默认 20）。
- 验证用可配置小尺寸 `ConfigureRotation(2048,50,3)` 写 400 条事件：文件数恰为 50、每文件 ≤2048 字节、最新 seq=399 保留、最旧 seq=0 被删、轮转后每行仍可 JSON 解析；另验 crash 轮转 = 3。未真的写 500MB。

### 3) perf.json 同源 producer + consumer
- `StartupDiag.CoreOpCompleted` 同时写 JSONL 事件与内存 `OpSample`；`BuildPerfJson()` / `ExportPerf(path)` 从同一份 `_opSamples` 生成 `nf-windows-perf/1`（`percentile_method=nearest-rank`，`operations` 聚合 count/ok/failed/p50/p95/max/total/error_codes + 原始 `samples`，带 run/session/runId/sessionId）。
- `ExportBundle` 现在总在 zip 里加 `perf.json`（与 logs 同源）并在 manifest 加 `runId/sessionId/perf/features=core_op_trace...`；zip 内 logs/crashes/state 仍逐文件 `SecurityService.RedactText`，op 作用域里的 secret 也会脱敏。
- `scripts/windows_perf_json.py`：独立 producer/consumer，读 `stage==core_op` 的 NDJSON / 诊断目录 / 诊断 zip，`--out` 写 perf.json，`--check` 从同源重新推导并语义比较（忽略 generated_at）。
- 新 `app/tests/test_windows_i01_diagnostics.py` 覆盖：字段与聚合（p50=30/p95=50、失败 error_codes、两 op）、`--out` 后 `--check` ok、篡改 p95 必须 FAIL、诊断目录与 bundle zip 消费一致、CoreClient 统一出口静态断言、默认 50×10MB 与配置项、测试注册。

### 4) 新/改测试
- 新 `app/windows/tests/NFStudio.App.Core.Tests/I01DiagnosticsLifecycleTests.cs`，在 `Program.cs` 注册在既有 `DiagnosticsTests` 前：fake core 走真实 `CoreClient.Call`，断言每个成功/失败 op 的 `op_id/op/name/duration_ms/ok/error_code/errorCode`、start/end 关联、同 op 内 Mark 继承 `op_id/runId/sessionId`、perf samples 与 `core_op` JSONL 同源、perf 聚合 p50/p95、zip 含 perf.json 且脱敏、轮转/crash 配置。
- 既有 `DiagnosticsTests` 未删未改，仍通过（run/ms/secret redacted）。

## 验证证据（本机 2026-12-26）

| 命令 | 结果 |
|---|---|
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0**；`PASS: layout clamp/roundtrip + ...`（含新增 I-01 + 既有 Diagnostics） |
| `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0**（CoreClient/App.Core/App 构建成功；App.Core dotnet build 同时输出 0 warning / 0 error） |
| `python scripts/windows_internal_quality_ratchet.py --check` / `--self-test` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；`self-test ok` |
| `python -m pytest app/tests/test_windows_i01_diagnostics.py app/tests/test_windows_a05_cancellation.py app/tests/test_windows_ops_registered.py app/tests/test_windows_perf_slo.py -q` | **16 passed** |
| `python -m pytest app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_docs_stats.py -q` | **17 passed** |

## 遗留 / 设计偏差（如实）

- 没有 commit / 没有改阈值、baseline、GATES/SELF_AUDIT/conftest/tests list；`app/results/GATES.json` 与 `SELF_AUDIT.json` 的修改在我开始前已存在（并发 agent 产物），非本次 I-01 修改。
- 没有落一份「真机完整 WinUI 冷启动」的 perf.json 实测快照：本任务做到 producer + 运行时 `ExportPerf`/bundle 内 `perf.json` + 同源消费一致性测试；真正跑起 WinUI 采集真 UI 冷启动/页面 p95 仍属 P-01 范围。
- 轮转上限对「单条记录本身 > MaxLogBytes」的情形不截断（仍作为单独一条写入，以免破坏 JSONL 可解析性）；正常事件远小于 10MB，测试用 2048B 上限验证的是正常记录路径。
- `StartupDiag._events/_opSamples` 仍在进程内累积（沿用原设计），长时间运行未做内存上限；perf.json 每次导出聚合当前全部样本。
- `scripts/windows_perf_json.py` 与新 pytest 文件按「不改 tests list」要求没有写进 CI 测试清单；本地已运行。
- 仅观测 `CoreClient.Call`（全部核心 op 的统一入口）；`AbiVersion()` 不属于 op，不产生 op 记录。
