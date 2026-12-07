# nf-shared

三端共享领域层（Kotlin/JVM 0.1）。设计与边界见 `app/docs/SHARED.md`、ADR-APP-019。

## 构建/测试

```bash
./app/desktop/gradlew -p app/shared test
./app/desktop/gradlew -p app/shared publishToMavenLocal
```

产物：`dev.ninfenz:nf-shared:0.1.0`。Android/Desktop 在 P1 接入 `mavenLocal()`。

## 当前内容

- `sync/SyncModels.kt`：device/state/bundle/conflict 数据契约。
- 测试：round-trip、未知字段 fail-closed、墓碑/默认值。

## 边界

- 不依赖 Compose/Android/JNA；不执行 core op。
- 不做共享 UI（ADR-APP-019）。
- Android target 后置；先稳定 JVM 共享层。
