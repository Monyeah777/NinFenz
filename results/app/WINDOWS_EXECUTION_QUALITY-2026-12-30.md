# Windows 批处理与任务执行质量实测结果 · 2026-12-30

范围为 Windows 的 BatchJobService、BatchService、JobStore、BoardJobService、ProcessRunner，以及 Batch/Board 页面和回滚异常上报。批量执行继续调用 Rust 核心的 import、assemble、export，不增加领域特例。

## 已落地行为

| 维度 | 实现结果 | 验证 |
|---|---|---|
| Correctness | 每次运行建立独立目录，每个输入出现位置建立独立产物目录；同名输入、重复输入、再次运行均保留各自产物。清单记录实际导入摘要和产物路径。 | 原生核心回归；Windows 看板实际运行两批，四份产物保留。 |
| Robustness | 取消后暂停不会阻塞；在导入、装配之间检查暂停/取消。丢失、变化或没有可核对摘要的重放源返回失败项。输入超限在处理前拒绝。 | 缺源、改源、未知摘要、超限和取消回归。 |
| Readability | 批处理拆分为输入检查、单项执行、清单保存；看板共用一个任务执行入口。 | Windows 内部质量棘轮 20 项不超过基线。 |
| Maintainability | BatchService 委托同一批处理实现；看板保存结构化单项结果，重试按完整路径筛选，不解析显示文案。 | 同名文件部分失败、持久化后重试、成功任务拒绝重试的回归。 |
| Performance & Resource | 使用核心返回的源摘要，取消批次结束后的重复读盘散列；目录扫描移出看板 UI 线程；选中任务使用当前显示快照；暂停控制不再持有未释放的 ManualResetEventSlim。 | 原生与 UI 实测；未据此宣称整端性能提升比例。 |
| Convention | 新提示接入中英资源；回滚异常接入统一上报；子进程启动前校验取消、超时和重定向，输出读取受同一超时约束。 | 资源、异步处理、XAML、op 注册、质量棘轮及进程生命周期测试。 |

JobStore 的命名互斥量覆盖同一数据路径的读改写事务，24 个独立实例并发写入均保留。无效 JSON 记录先隔离保留；普通 I/O 异常不再当作损坏数据移动。看板防止同页重复启动，导航离开后取消该任务，选择项以当前可见列表为准。

## 验收结果

| 项目 | 结果 | 本机证据文件 |
|---|---|---|
| 修复前原生批处理回归 | 8 个失败点被复现 | `before.log` |
| NFStudio.App.Core.Tests 全程序 | 10,630 条断言，0 失败，exit 0 | `core-accepted.log` |
| NFStudio.App.Core.Smoke | import→assemble→export、Board/Batch 等集成冒烟通过，exit 0 | `native-smoke-final.log` |
| Windows 静态门 | 59 passed，exit 0 | `static-final.log` |
| WinUI Release x64 构建 | exit 0 | `winui-final.log` |
| 实际 Windows 看板 UIA | 两输入产出、再次运行保留历史、变化源拒绝重放、未变源完成重放，通过 | `ui-board-expanded.log` |
| 变更空白检查 | `git diff --check` 通过 | 本机命令结果 |

上述本机日志位于 `.nf-logs/win-execution-quality-b5187a6f7c584c14855614a6ce518bd0/`，不随公开仓分发。UIA 使用独立数据目录和独立构建产物。现有 Rust DLL 的 SHA-256 为 `d33d4f54e9714de63c14d9fb5b878ef73cd3edc238533b25ede420a2da3147b9`；本轮未重编全部 Rust 核心，因此不把结果宣称为当前全部 Rust 提交的验证。

测试入口的失败汇总已移到所有断言之后，最后的诊断与无障碍断言同样控制退出码。诊断耗时断言使用数值读取器；原生冒烟复用现有资源加载器，并将固定项目/包临时目录改为唯一目录。

复跑入口为 `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests`、`dotnet run --project app/windows/tests/NFStudio.App.Core.Smoke`。UIA 入口为 `dotnet run --project app/windows/tests/NFStudio.UiSmoke -- --batch-board`；`NF_UI_EXE` 指定待测应用，`NF_CORE_DLL` 指定核心，`NF_UI_TEST_ROOT` 可指定隔离数据的父目录。

## 兼容性与未覆盖范围

- 批量产物现在位于输出根下的 `batch-<id>/<序号>/result.md`。返回结果和清单提供实际路径；根目录中的旧文件不会被本轮运行覆盖。
- 原 `nf-batch-manifest/1` 保留，增加单项状态及产物路径。重放依据源摘要；没有摘要的旧记录需要显式新建批次。旧任务台账仍可读取，缺少结构化结果的旧任务不推断重试范围。
- 此入口仍是既有文件 import→assemble→Markdown export 链；未扩充成任意模态或任意生产拓扑调度器。
- 暂停/取消发生在同步核心调用之间，不承诺中断正在执行的 Rust 调用。互斥量保护采用同一 JobStore 协议的写入者，不覆盖外部直接编辑 JSON 的程序。
- 本轮 GUI 验证覆盖看板这条路径；其他页面、多窗口长时压力、完整发布安装、签名和干净目标机验证未在本轮完成。全仓 verify/check12 未跑。
- 现存测试夹具仍产生可空性编译警告；本结果不等于零警告、全端完成或 0.1.0-preview 已可公开发布。
