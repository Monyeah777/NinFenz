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

## 当前原生（Windows）

已落的是「资料/证据页 + 三车道工作台」两页，不是完整 IADE：`WorkbenchPage` 承担布局/证据/ADE/装配/交付/Agent，`IadePage` 承担导入/块/标注/搜索/备份/同步/资产/CCOS/回执。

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
| 三车道工作台（预设/作用域布局/浮出/四卡形态） | 原生 shell（`WorkbenchPage`） |
| claims CRUD / 证据层开关 / 三源 demo | 原生 core + 工作台 |
| plan/2 → assemble → L0/L1 → 交付 md/docx/html/epub/zip/json | 工作台已接 |
| 装配检查点 run/resume/rollback | 工作台已接（`assemble-run/-resume/-rollback`） |
| ADE 图/任务/patch/apply/rollback（block/claim/artifact/code/dataset） | 工作台内已接（`nf-artifact-task/patch` trace），不是旧 Compose 屏复活 |
| Agent 四级策略/计划/只读-R1 执行/报告 | 部分：报告写路径 + 只读/R1 步骤，不是通用自主执行 |
| 统一视图 / 粒度切换 | 全息图根：`iade-workbench-graph` 增 workspace 根、自动模块（# 标题 / 【模块A】）、资产节点与 derived_from 回连；`granularity` 可按 workspace/artifact/module/block/evidence/asset 收窄（digest 锚全图）；工作台粒度下拉含 workspace/evidence/asset，block/claim/annotation/artifact/code/dataset 可 apply/rollback；缩放式嵌套与文档改名仍未实现 |
| 模块精细编辑 | 工作台 module 节点可编辑：正式模块 JSON 对话框保存到 `<home>/iade/modules/<id>.json`（nf-module/1 校验）；文档结构模块编辑标题块经 `iade-update-block` 写回并重新识别；"拖给 agent 运行/回滚"仍未接 |
| 资产回库到装配链 | 工作台「资产入槽」：验签资产 → 正文填槽 → `workbench-assemble-v2` inputs；跨文档可复用；装配成功把 slot→asset(id, sha256) 写进 `plan.asset_provenance` 与 `<home>/workbench-provenance.json` |
| PDF 交付 | 核心 `export` 已产 PDF（文本版式 + 预定义 CJK 字体 STSong-Light，不嵌字体）；Windows 导出/交付含 pdf；Reader 另有系统打印 |
| OCR | 默认 `nf-ocr.exe`（Windows.Media.Ocr，图片与 ≤20 页 PDF），可用 `NF_APP_OCR_CMD` 换引擎；未配置且无 helper 时 NF-IADE-004 |
| L2 门 | 需 `NF_APP_L2_CMD`；未配置 fail-closed（NF-VAL-005） |

所以：当前 Windows 原生 IADE 仍是 **IDE+ADE 工作台的两页拼合**：装配/交付/ADE/Agent 在 `WorkbenchPage`，资料/证据/备份/同步在 `IadePage`。
统一视图（workspace/资产/自动模块）、粒度收窄、模块标题/正式模块编辑与资产 provenance 已接上（见上表）；缩放式嵌套、跨对象改名、模块拖给 agent 后运行/回滚仍未完成——它还不是完整 IADE，不要把 Compose reference 的旧屏当作目标形态。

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
<iade-home>/iade/claims.json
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
