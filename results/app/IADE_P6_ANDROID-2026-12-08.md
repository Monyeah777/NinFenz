# IADE Android 伴侣首片：候选审阅（2026-12-08）

## 交付

- Android 新路由 `Detail.IadeReview`、`Detail.IadeSource`；
- `IadeSourceStore`：本地文件 → 核心 `import` → 文档/块/标注（JSON 落盘，不上传）；
- PortableScreen 增加“审阅 CCOS 候选”入口；
- `IadeReviewService`：
  - 通过 SAF 选择 `nf-iade-ccos-result/1` JSON；
  - 解析 candidates（block_id/kind/text/confidence）；
  - accept/reject 决策；
  - 保存到 `filesDir/iade/reviews/<task_id>.json`；
  - `human_review=true` 结果拒绝，不允许跳过审阅。
- `IadeReviewServiceTest`、`IadeSourceStoreTest`；Android JVM **2036 / 0 failed / 4 skipped**（524 类）。

## 边界

- 已能本地导入/段落块/标注；但块仍是段落启发式，不加载完整文档树。
- 审阅结果不写回桌面；不是完整 Android IADE。
- 没有同步/回传；决策只在 Android 本地。
- 没有 Android 上的资产签名/发布。
- UI 未在模拟器点按；只编译 + 服务单测。
