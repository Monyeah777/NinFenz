# IADE 数据面迁入 Rust core + 原生壳（2026-12-12）

> 2026-12-12 作者决定：macOS 按需再做，存储后端以后有需求再做；当前 0.4.0-preview.2 的验证面以 Windows 原生为准。
> 定位：IADE 是 NF Studio 内的 IDE+ADE 统一工作台，不是第二产品；本件记录的是 v0 证据子集，不代表完整 IADE。统一视图、粒度、模块操作、装配/门/交付/资产回库、ADE 旧能力复活仍未完成。

## 目标纠正

0.4.0-preview.2 的发布面是原生：

- Windows：`app/windows/src/NFStudio.App`（WinUI 3）
- macOS：`app/macos`（SwiftUI + NFStudioCore）

`app/desktop` 是 Compose reference，不是 0.4.0-preview 的发布 UI。本件只记录原生路径。

## 做了什么

### 1. IADE 数据面进入共享 Rust core

新增 `app/core/src/iade.rs`，注册以下 op：

```text
iade-import-text
iade-import-file
iade-import-folder
iade-list
iade-open
iade-annotations
iade-annotate
iade-update-annotation
iade-delete-annotation
iade-delete-document
iade-repair
iade-stats
iade-update-block
iade-search
iade-backup
iade-restore
iade-sync-export
iade-sync-import
iade-receipt-create
iade-receipt-verify
iade-export-annotations
iade-asset-create
iade-asset-verify
iade-ccos-task
iade-ccos-import-result
iade-review-annotation
iade-catalog-export
iade-catalog-verify
```

存储（`home` 由原生端给）：

```text
<iade-home>/iade/workspace.json      # nf-iade-workspace/1 索引
<iade-home>/iade/objects/<sha>.txt   # 正文对象
<iade-home>/iade/blocks/<doc>.json   # 语义块缓存
```

- 索引不复制正文；
- 写入先 tmp 再 rename；
- 块 id 稳定（`b_<doc8>-<ordinal>`），改块不动 id；
- 标注在 workspace 里，`nf-iade-annotation/1` 的 `schema/status` 只出现在返回体，不污染工作区简化索引；标注支持更新 text/kind；
- 导入支持 `.md/.markdown/.txt/.json/.yaml/.yml/.csv/.html/.htm/.docx/.epub/.pdf`；
- PDF 是**基础文本抽取**：解析文字流（含 FlateDecode），扫描件/复杂字体编码会返回 `NF-IADE-004`，没有 OCR。

新增错误码：`NF-IADE-001..009`。

备份/恢复：

- `iade-backup` 把 `iade/` 打成带 `nf-backup/1` manifest 的 zip；
- `iade-restore` 必须 `confirm=true`，校验 manifest 的 tree，路径只允许 `iade/`，替换前保留旧目录，失败回滚；
- 原生 Windows 页面已有“备份…/恢复…”按钮；恢复有 ContentDialog 确认。
- `iade-sync-export` 产出 `nf-iade-sync/1` JSON；`iade-sync-import` 默认只合并（同 id 但正文摘要不同进 conflicts，不覆盖本地），显式 `conflict=overwrite` 才覆盖。原生导入弹窗让用户选择“保留本地/覆盖冲突”。

### 2. Windows 原生 IADE 页面

`app/windows/src/NFStudio.App/Pages/IadePage.xaml` 从“只做回执”扩成：

- 导入文件 / 导入文件夹（可选递归子目录）/ 载入示例 / 刷新 / 备份 / 恢复 / 导出同步 / 导入同步 / 导出标注 / 导出资产 / 校验资产 / 导出资产目录 / 校验资产目录 / 导出 CCOS 任务 / 导入 CCOS 结果 / 候选接受或拒绝；
- 文档列表；
- 语义块列表；
- 块正文编辑 + 保存；
- 标注添加/更新/删除；
- 搜索块（limit/offset 分页，默认 200，上限 1000）；原生按 50/页，提供“下一页”；命中项可点回文档/块；
- 备份与恢复（恢复需确认）；
- 同步包导出/导入（默认保留本地，冲突弹窗可显式覆盖）；
- 删除文档（同时清 blocks/标注/未引用对象，需确认）；
- 修复工作区（缺失块缓存重建；缺失对象/孤儿标注只报告不删）；
- 工作区统计（文档/块/标注/候选/接受/拒绝/资产/回执），原生刷新状态显示；
- 回执 section 保留；回执创建/验签已改调 core（同一套本机 Ed25519 密钥文件）。

新增 `NFStudio.App.Core/IadeWorkspaceService.cs`，只调 core `iade-*`。
`AppServices` 增加 `IadeWorkspace`，数据目录用 `HomePaths.DataHome()`（用户目录失败时退到程序目录旁）。

### 3. macOS 原生 IADE

新增 `NFStudioCore/IadeWorkspaceService.swift`，同样只调 core。
`NFStudioApp.swift` 的 `IadeView` 扩展为文档/块/标注/搜索；`StudioModel` 增加对应状态与方法（含备份/恢复/同步）。
作者 2026-12-12 明确 macOS “以后有需求再做”，当前为 **deferred**；**未在 macOS 上编译/运行**，本机没有 Swift/macOS 环境。

## 验证

### Rust core

```text
cd app/core
cargo test --offline
→ 全部 suites 通过（含新增 iade 21 tests：文本/HTML/DOCX/PDF/文件夹/备份恢复/同步空库/同步冲突覆盖/回执验签/标注 CSV/签名资产/资产目录/CCOS 任务/CCOS 结果/标注人审）
cargo build --release --offline
→ BUILD SUCCESSFUL
```

### Windows 原生

```text
"C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe" \
  app/windows/src/NFStudio.App/NFStudio.App.csproj \
  -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal
→ 生成成功（仅 ExportPage 既有 nullable 警告）
```

原生 UI 实测（`0.4.0-preview.2`）：

- 点 IADE；
- 点“载入示例”；
- 状态显示“已打开：3 块 / 1 标注”；
- 文档 `iade-sample.md`、块 heading/paragraph、标注 `Q3 must match metrics.csv` 均显示；
- 原生 Import IADE file 选择 `.nf-logs/native-sample.pdf` 后，文档列表出现 `native-sample.pdf`，块正文显示 `Native PDF import works`；
- 原生“备份…”写出 `.nf-logs/iade-backup-test.zip`（2638 bytes）；“恢复…”选中该 zip 后出现确认对话框，确认后恢复流程完成；
- 原生“导出同步…”写出 `.nf-logs/iade-sync-test.json`（3421 bytes）；“导入同步…”选中该文件，流程完成；
- 原生“导出资产目录…”写出 `.nf-logs/iade-catalog-test.json`（414 bytes）；“校验资产目录…”选中后状态显示“资产目录校验通过：0 项”；
- 原生导入一个被改成冲突正文的 sync 包，出现“同步冲突”对话框（保留本地/覆盖冲突/取消）；点击覆盖后对话框关闭；
- IADE 页面 `Loaded` 自动刷新：进入页面即列出文档并自动选中第一篇（当前数据为 `native-sample.pdf`），块正文直接显示 `Native PDF import works`；
- 选中 `iade-sample.md` → 删除文档 → 确认后 DocList 只剩 `native-sample.pdf`。

### Windows 原生绿色目录

- `app/windows/publish.ps1` 出框架依赖绿色目录（约 74 文件 / 52.4 MB）；
- 目标机需 Windows App Runtime 1.7；
- `release_artifacts.py --dir` + `release_gate.py --allow-unsigned` 通过；启动后进程存活；
- 自包含形态启动崩溃（0xC000027B），未作为当前验收路径；
- 发布物不是 Compose MSI。

### macOS

未编译；`swiftc` 不在本机。作者 2026-12-12 决定按需再做，不能写成 macOS 通过。

## 边界

- 签名资产导出/校验、资产目录导出/验签已进 core；资产 license 字段仍按 `needs-review` 记录，许可证策略未定。PDF 仅完成基础文本抽取（无 OCR/复杂字体解码）；同步 merge 已完成基础版（同摘要合并，冲突可显式覆盖）；本机回执已进 core。
- Windows 备份/恢复、同步导出/导入、资产目录导出/校验已原生点验；资产导出（文件夹选择）尚未点验。
- Windows 原生 IADE 已是默认 IADE 页面；Compose reference 不再作为 0.4.0-preview 证据。
- 本地 commit 已落 10 个；未 push；公开提交待作者确认。
