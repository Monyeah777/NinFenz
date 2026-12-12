# IADE 资料/证据入口（使用说明）

> IADE 是 NF 底座的可选「资料/证据入口面」，不是第二产品，也不是写作工具。
> 0.4.0-preview.2 的发布面是 Windows 原生（WinUI）；macOS 按需再做；Compose reference / Android 不是发布面。

IADE 负责把资料变成可引用的证据：导入 → 切块 → 标注 → 搜索 → 导出 source/asset。
它不负责模块、计划、装配、门和产物发布；这些仍在 NF base 的 `plan/2` / `assemble` / gate。

## 原生 IADE（0.4.0-preview.2）

平台：Windows WinUI 3；共享 Rust core `app/core/src/iade.rs`；macOS SwiftUI 代码保留，但当前未编译、按需再做。

支持：

| 能力 | 状态 |
|---|---|
| 导入 md / txt / json / yaml / csv | 原生 core |
| 导入 html / docx / epub | 原生 core |
| 导入 pdf | 原生 core，基础文本抽取；扫描件/复杂字体无 OCR |
| 文件夹导入 | 顶层默认；可显式递归（上限 1000 文件 / 深度 8） |
| 切块 / 编辑块 | 稳定块 id；块缓存可修复 |
| 标注 / 更新 / 删除 / 人审 | accept / reject；CSV 导出含 review_status |
| 搜索 | 块文本匹配，limit/offset 分页 |
| 备份 / 恢复 | zip + manifest；恢复需显式确认 |
| 同步 | `nf-iade-sync/1`；默认不覆盖冲突，显式 overwrite |
| 签名资产 / 目录 | `nf-iade-asset/1` / `nf-iade-catalog/1`，本机 Ed25519 |
| CCOS | 导出 `nf-iade-ccos-task/1`；导入 `nf-iade-ccos-result/1` 候选 |
| 文档删除 / 工作区修复 / 统计 | 原生页面提供 |

存储：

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

原生流程：

1. 导入文件/文件夹，或载入示例；
2. 选中文档，编辑块并保存；
3. 添加/更新/接受/拒绝标注；
4. 搜索块并跳回文档；
5. 备份/同步/资产目录/CCOS 交接；
6. 需要时用“修复工作区”重建块缓存。

## 在 NF 底座中的位置

```text
（可选）IADE：导入 → 切块 → 标注 → source / asset
        ↓
NF base：规范 → 需求/输入 → plan/2 → assemble → 门 → 产物 → 资产回库
```

IADE 是旁路输入，不是第七段，也不是另一条生产线。当前缺口：IADE 块/标注还没有导出成 `nf-sdir`/source/claim；IADE asset 还没有被装配链消费；IADE CCOS task 还没有接 `plan/2`。在这些桥完成前，IADE 只能算**旁路工作台**，不能写成“已接入装配底座”。

## Compose reference / Android（历史参考，不是发布面）

下面内容描述旧的 Compose/Android 参考实现，仅供设计参考：

- 桌面 Compose reference 使用 PDFBox / POI / jsoup / FTS5；当前原生 core 不使用这些实现。
- Android IADE 使用 PdfTextImporter，支持 `nf-iade-sync/1` 同步包；不是 0.4.0-preview.2 发布面。
- Compose reference 的旧流程（块托盘、FTS5、Android 同步）不构成原生验收证据。

## 信任边界

- 资产签名、目录签名、公钥指纹都是**本机公钥**，不是第三方身份背书。
- 许可字段是用户手工声明，不做法律审查。
- 没有自动发布、没有遥测、没有强制账号。
- PDF 只有基础文本层抽取，扫描件明确失败，不伪造 OCR。
