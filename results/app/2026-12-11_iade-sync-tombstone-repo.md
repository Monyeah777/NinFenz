# IADE 同步墓碑：仓储层（2026-12-11）

## 做了什么

- `IadeRepository` 新增 `iade_tombstones(kind,id,deleted_at)` 表。
- `deleteDocument` 写入 `('document', id)` 墓碑。
- `insertImported` 清除同 id 的 document 墓碑（重导入即“复活”）。
- 新增 `addTombstone/tombstones/clearTombstones`。
- 单测：删除产生墓碑；重导入清除墓碑。

## 结果

```text
source D:/tmp/app-toolchain/env.sh
cd app/desktop
./gradlew test --tests '*IadeRepositoryTest*' → BUILD SUCCESSFUL
./gradlew test → BUILD SUCCESSFUL
```

## 未做 / 边界

- 尚未把墓碑写入 `nf-iade-sync/1` bundle（`IadeBundleExporter`）。
- 尚未在 `IadeSyncImporter` 执行删除/墓碑（G4 仍为 code，不是 done）。
- UI 未手验。
- verify 仍为已知红门禁；按用户决定“接受红门禁，最后集中修治理”，本轮不修。

## 改动

- `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeRepository.kt`
- `app/desktop/src/test/kotlin/dev/ninfenz/studio/production/IadeRepositoryTest.kt`
