# IADE：IDE + ADE 统一工作台（产品定位与现状）

> IADE = NF Studio 内的 **IDE（编辑）+ ADE（装配/交付）统一工作台**：编辑、证据、装配、交付、资产回库同一条链。
> 它不是第二产品，不是写作工具，也不是“只做资料的旁路入口”。
> 0.4.0-preview.2 的桌面发布面是 Windows 原生；macOS 按需；Android 是同一工作台的移动端，当前先落子集；Compose reference 不是发布 UI。

## 一条链

```text
编辑（文档/模块/资产/产物，粒度可切换）
  → 证据（可选，默认关闭：标注/引用/审阅）
  → plan/2（步骤/模块/槽位/granularity）
  → assemble（确定性装配/代码生成/数据变换）
  → 门（validate L0–L2 / lint / schema）
  → 交付（md/docx/pdf/epub/文件树/patch/csv/json）
  → 资产回库
```

证据层不是必选；关闭时就是“编辑 → 装配 → 交付”。CCOS 是外部自主系统（自动审计、辅助 agent 思考），通过 task/result 接入，不是 IADE 内部按钮。

## 当前原生 v0（Windows）

已落的是“证据子集”，不是完整 IADE：

| 能力 | 当前 |
|---|---|
| 导入 md/txt/json/yaml/csv/html/docx/epub/pdf | 原生 core |
| 文件夹导入（顶层/递归） | 原生 core |
| 切块 / 编辑块 / 修复块缓存 | 原生 core |
| 标注 / 人审 / CSV | 原生 core |
| 搜索（分页） | 原生 core |
| 备份/恢复 / 同步 | 原生 core |
| 签名资产/目录 / CCOS task/result | 原生 core |
| 文档删除 / 统计 | 原生 core |
| 统一视图 / 粒度切换 / 模块操作 / 拖给 agent | **未实现** |
| plan/2 / assemble / 门 / 交付 / 资产回库在 IADE 内 | **未接入** |
| ADE / artifact graph 的旧能力复活 | **未接入** |

所以：当前 Windows 原生 IADE 只能算 **IDE+ADE 工作台的第一块（证据与资料）**。不要把它写成完整 IADE，也不要把 Compose reference 的旧屏当作目标形态。

存储（原生 v0）：

```text
<iade-home>/iade/workspace.json
<iade-home>/iade/objects/<sha>.txt
<iade-home>/iade/blocks/<doc>.json
<iade-home>/iade/keys/*
<iade-home>/iade/receipts/*
<iade-home>/iade/assets/*
<iade-home>/iade/ccos/tasks/*
<iade-home>/iade/reviews.json
```

## 目标交互（P15，不是当前实现）

- **统一视图**：文档、模块、资产、证据、产物是同一张可缩放/可嵌套图上的对象；不是四个独立页面。
- **粒度**：自动识别 + 尽可能提取所有可用粒度（工作区 → 产物 → 模块 → 块 → 资产/证据/字段），并允许手动覆盖、按对象类型定义。
- **模块操作**：`【模块A】` 这类对象可直接精细编辑、替换内部资产、拖拽给 agent、运行/回滚。
- **人机同视图**：人看到的和 agent 操作的是同一套对象/粒度；不是“人一个界面、agent 一个 API”。
- **证据默认关闭**：需要时开启标注/引用/审阅；不把审计面常驻首屏。
- **ADE**：旧的 artifact graph / 执行 / diff / apply / rollback 能力要重做 UI 后回到主视图，不是丢掉。
- **CCOS**：外部自主系统，接自动审计与 agent 增强；IADE 只负责任务/结果边界。

## Android

同一 IADE 工作台的移动端，不是“阉割伴侣”。当前先落：

- 本地导入/段落块/标注；
- CCOS 候选审阅（accept/reject）；
- `nf-iade-sync/1` 文档/标注交换；
- 不承担签名/发布/完整装配。

目标：与桌面共享接近完整的能力、实时同步编辑结果，并发挥移动端独特优势；当前离目标还有距离，不能写成已对等。

## Compose reference

`app/desktop` 的 13 屏旧 UI、PDFBox/POI/FTS5 实现是历史设计参考，不是 0.4.0-preview.2 发布面，也不代表 Android/原生现状。它的 ADE/artifact graph 想法保留，UI 不作为目标形态。

## 边界

- 资产签名/目录签名/公钥指纹是**本机公钥**，不是第三方身份背书。
- 许可字段由用户声明，不做法律审查。
- 没有自动发布、没有遥测、没有强制账号。
- PDF 只有基础文本抽取，扫描件明确失败，不伪造 OCR。
