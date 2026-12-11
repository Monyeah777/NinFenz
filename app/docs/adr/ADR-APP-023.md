# ADR-APP-023：桌面 2× 以 0.4.0 Android 基线为分母

- 状态：Accepted
- 日期：2026-12-09
- 关联：ADR-APP-022、`app/scripts/app_platforms.py`

## 背景

平台矩阵为 38 模块 × 3 级，单端上限
`38 × (1 + 2 + 4) = 266`。原规则要求：
`windows >= 2 * android` 且 `macos >= 2 * android`。

当前 Android 分数为 `133.0`，因此桌面要求正好是 `266.0`，
只有全模块全级 `full` 才能满足。若 Android 再增加一分，
2× 要求变成 `268.0`，超过矩阵上限，规则永久不可达。

## 决策

桌面 2× 的分母冻结为 **0.4.0 计划的 Android 基线 `133.0`**：

- `DESKTOP_REQUIRED = 2 × 133.0 = 266.0`；
- Windows 与 macOS 都必须 `>= 266.0`；
- Android 后续增长不反向提高桌面门槛；
- `python app/scripts/app_platforms.py --gate` 作为显式门禁，
  未达 266 时退出 1。

## 后果

- 2× 规则在 0.4.0 合同内数学可达，不会因 Android 增长而失效。
- 若未来要求“对当前 Android 的 2×”，必须同时增加桌面独有模块/权重，
  不能只改阈值；该变更需要新 ADR。
- 当前 Windows/macOS 均为 `45.5`，`--gate` 仍失败；不能写成已达成。

## 替代方案（未采用）

- `min(2 × android, 266)`：会在 Android 增长时静默降低桌面要求。
- 直接提高上限：需要新增矩阵模块，当前 38 模块合同不允许。
- 把 Android 分数冻结在 133：会掩盖 Android 的真实进展。
