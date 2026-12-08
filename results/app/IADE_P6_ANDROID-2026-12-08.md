# IADE Android 伴侣首片：候选审阅（2026-12-08）

## 交付

- Android 新路由 `Detail.IadeReview`；
- PortableScreen 增加“审阅 CCOS 候选”入口；
- `IadeReviewService`：
  - 通过 SAF 选择 `nf-iade-ccos-result/1` JSON；
  - 解析 candidates（block_id/kind/text/confidence）；
  - accept/reject 决策；
  - 保存到 `filesDir/iade/reviews/<task_id>.json`；
  - `human_review=true` 结果拒绝，不允许跳过审阅。
- `IadeReviewServiceTest`；Android JVM **2035 / 0 failed / 4 skipped**（523 类）。

## 边界

- 只审阅候选，不加载原文块/不写回桌面；不是完整 Android IADE。
- 没有同步/回传；决策只在 Android 本地。
- 没有 Android 上的资产签名/发布。
- UI 未在模拟器点按；只编译 + 服务单测。
