# C4 V2 屏幕/打印同源排版（2026-12-06）

> 结果件：说明「同源」落在哪、边界在哪，避免把平台打印能力冒充成已实现。
> 代码：`app/android/app/src/main/java/dev/ninfenz/mobile/data/PrintLayout.kt`、
> `.../ui/screens/ReaderScreen.kt`（「打印版式」开关）。
> 复跑：`cd app/android && ./gradlew :app:testDebugUnitTest --tests "dev.ninfenz.mobile.data.PrintLayoutTest" --tests "dev.ninfenz.mobile.ui.ReaderScreenTest"`

## 同源的部分

1. **一份源**：阅读页与打印预览都从同一份 Markdown（同一草稿）渲染，不生成第二份排版文本。
2. **一个版式模型**：`PrintLayout` 定义页宽/页边距/字号缩放/行高，`A4`/`LETTER`/`SCREEN` 三个预设；
   阅读页「打印版式」把整页按屏宽缩放（`ReaderColumn.fitZoom`），正文列宽 = 页面内容宽度 × 缩放，
   因此屏幕上看到的换行位置与 A4 页面同源（只是等比缩小）。
3. **可解释**：预览下方显示「A4 版式 · 按屏宽缩放 N%」，缩放比例可复算（`fitZoom` 纯函数 + 测试）。

## 边界（不冒充）

- **真打印/PDF 分页**由平台打印服务或导出器负责（`export` 的 `pdf` 仍是平台打印，核心契约未含 layout 参数）；
  本版没有给 `nf-export` 增加版式字段，也就没有「导出器按同一 layout 排版」的承诺。
- 屏幕预览是**版式近似**：设备最小字号/系统字体缩放、分页符位置仍以平台为准；真机打印保真属 AUTHOR。
- 因此同源覆盖「源文本 + 版式参数 + 折行宽度」；不覆盖「平台分页引擎」。

## 测试

- `PrintLayoutTest`：内容宽 = 页宽 − 2×边距；`fitZoom` 不超过 1；列宽钳制与缩放下限。
- `ReaderScreenTest.printPreviewShowsPageFrameAndNote`：开关切换出现/消失页面框与缩放说明。
