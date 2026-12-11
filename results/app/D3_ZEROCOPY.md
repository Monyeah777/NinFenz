# D3 V2 零拷贝评估（2026-12-06）

> 结果件：给「要不要上零拷贝通道」一个可复跑的测量，不承诺实现。
> 复跑：`cd app/android && ./gradlew :app:testDebugUnitTest --tests "dev.ninfenz.mobile.data.ZeroCopyAssessmentTest"`
> 测量点：`app/android/app/src/test/java/dev/ninfenz/mobile/data/ZeroCopyAssessmentTest.kt`

## 测量口径

- 输入：10,000 块草稿（每 20 块一个层级 2 标题），`nf-draft/1` 形状。
- 一次「ABI 往返」的 JVM 侧成本 = JSON 序列化 + UTF-8 字节化 + 反序列化（不含 JNA/FFI 真实拷贝与核心侧解析）。
- 先预热一次再计时；单次样本，测的是量级不是基准。

## 实测（本机 JVM，2026-12-06）

| 指标 | 值 |
|---|---|
| 块数 | 10,000 |
| JSON 字节 | **1,363,060 B（≈1.30 MiB）** |
| 一次序列化+反序列化 | **21.82 ms** |

## 结论（评估，不是实现）

1. 10k 块的一次往返 ≈ **1.3 MiB / 22 ms**（JVM 侧）；对「一次装配/一次导出」的命令式 op 调用，
   这个量级不构成帧内瓶颈（编辑器分析已按 512 块/帧分片，见 `BlockAnalysis`）。
2. 零拷贝的收益主要在**高频小调用**或**大 payload 反复往返**；当前 op 面是「一次命令一次结果」，
   收益不足以承担 ABI 变更成本（`nf-app-core/1` 契约 + 全端消费者 + 绑定层）。
3. 复审条件（写进评估）：单次 payload > 4 MiB，或出现每帧多次 op 调用的路径，
   再评估共享内存/借用式通道；届时先补 FFI 级基准（真机，AUTHOR）。
4. 未做：真机 FFI 拷贝实测、核心侧零拷贝解析——本文件只覆盖 JVM 侧 JSON 成本，不冒充真机结论。
