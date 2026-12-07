# nf-shared：三端共享领域层（P1 设计与落点）

> 状态：P0 设计草案。决策见 `app/docs/adr/ADR-APP-019.md`（能力对齐，不共享全部 UI）与 ADR-APP-011（JSON-C ABI，不引入 UniFFI）。
> 目标：Android / Windows / macOS 共享 Project/Draft/Route/Command/Sync/Format 的数据契约，UI 各自原生 Compose。

## 0. 为什么需要

现状：

- Android 566 个 Kotlin 文件；Desktop 8 屏；两端各自定义 Project/Graph/Ccos 模型，已经漂移（Desktop Graph 只支持 v1，打不开 Android v2）。
- Android 与 Desktop 都直连 JSON-C ABI，但调用点/模型/门禁各写一套；`NfProDetail` 绕过 `safeCall`。
- 同步没有共享对象模型，无法做三端合并。

## 1. 模块边界

```text
app/shared/
  build.gradle.kts            # Kotlin/JVM 0.1；Android target 后置
  src/main/kotlin/dev/ninfenz/shared/
    project/ProjectRef.kt     # 项目引用/状态（不复制 Pack/Spec 正文）
    draft/BlockDocument.kt    # nf-draft 11 块型 + 编辑命令
    route/RouteId.kt          # 稳定路由/参数/恢复
    command/CommandId.kt      # 命令 id/标题/门/快捷键
    sync/SyncModels.kt        # device/state/bundle/conflict
    format/FormatRegistry.kt  # 导入/导出的格式 id/能力
  src/test/kotlin/...         # 序列化/契约/golden
```

**依赖**：Kotlin stdlib + `kotlinx.serialization`；不依赖 Compose/Android/JNA；不执行 core op。Core 调用仍由各壳的 `safeCall` 做，共享层只定义请求/响应数据。

## 2. 接入方式

1. `app/shared` 先做纯 JVM 库，`publishToMavenLocal()` 为 `dev.ninfenz:nf-shared:0.1.0`。
2. `app/android` 与 `app/desktop` 的 `repositories` 增加 `mavenLocal()`，依赖 `dev.ninfenz:nf-shared:0.1.0`。
3. CI 顺序：`shared:test` → `shared:publishToMavenLocal` → Android/Desktop 构建；避免两端各自复制模型。
4. Android target 后置：等 P1 验证 JVM 共享层稳定后，再加 `androidTarget()`；不阻塞 Windows/macOS。
5. 不把 `shared` 做成 UI 库；不新增第二套 core。

## 3. 数据契约

### ProjectRef
```kotlin
data class ProjectRef(
  val id: String,              // p_...
  val title: String,
  val state: ProjectState,     // draft/authoring/assembled/validated/exported/reviewed
  val packId: String?,
  val packVersion: String?,
  val digests: Map<String, String>, // pack/tree/graph/spec
  val updatedAt: String?       // 仅显示，不参与 merge 唯一判据
)
```

### BlockDocument
- `Block(id,type,text,level,attrs,sourceRefs)`；`type` 以 `nf-draft` 11 型为准。
- `EditCommand`：insert/update/move/delete/changeType/setLevel/replaceAll。
- `apply(command)` 纯函数；undo/redo 由壳的栈持有。
- `nf-doc`/sdir 用 adapter 映射；不静默降 paragraph。

### RouteId/CommandId
- Route：稳定 id + 参数 + restore 策略；三端同一 id。
- Command：id/标题/能力门/快捷键；命令面板与 Agent 计划共用。

### Sync
- `DeviceInfo`、`SyncState`、`SyncBundle`、`SyncConflict`；字段与 `app/docs/SYNC.md` 一致。
- 序列化保持 canonical：键排序、无浮点、UTF-8、LF；JSON 直方图/golden 测试。

### FormatRegistry
- 导入/导出格式 id、扩展名、MIME、能力（读/写/平台限制）；UI 只消费注册表，不硬编码格式列表。

## 4. 迁移顺序

1. `SyncModels` + serialization tests（最小、无 UI 依赖）。
2. `ProjectRef`/`BlockDocument`；Android/Desktop 各接一个只读路径，验证同项目可解析。
3. `RouteId`/`CommandId`；导航/命令面板逐步替换硬编码。
4. `FormatRegistry`；导入/导出 UI 从注册表生成。
5. 删除重复模型：Desktop Graph v1、Android `NfDoc` 折叠逻辑、`MarkdownBlocks` 第二/第三套。

## 5. 测试

- Serialization round-trip/golden；未知字段 fail-closed。
- 与 `app/schema/*` 的字段一致性（schema parity test）。
- 同一 `nf-draft` JSON 在 shared/Android/Desktop 解析后字段一致。
- 同一 `nf-sync-bundle` 在 shared 生成、Python/Rust 读取一致（互操作 golden）。
- 不允许 shared 依赖 Android/Desktop/Compose。

## 6. 非目标

- 不做共享 UI/Compose 组件库（ADR-019）。
- 不做 core op 实现（Rust 唯一）。
- 不做网络/账号/遥测。
- 不一次性迁移 566 个 Android 文件；按能力逐步替换。
