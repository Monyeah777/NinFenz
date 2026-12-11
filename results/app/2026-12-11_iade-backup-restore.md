# IADE 备份恢复（2026-12-11）

## 做了什么

- `IadeBackupService.restore(archive, targetRoot, closeCurrent)`：
  - 校验 `nf-iade-backup/1` manifest；
  - 只接受 `index.sqlite` 与 `objects/*`，拒绝未知文件/路径穿越；
  - 先解压到 staging；校验通过后才替换当前库；
  - 当前库移到 `.iade-before-restore-*`，失败回滚；
  - 支持 `closeCurrent` 关闭当前 SQLite。
- `IadeScreen`：
  - 新增“恢复备份”入口 + 确认对话框；
  - 确认后关闭旧服务、恢复、`key(epoch)` 重建全部 IADE 服务。
- 修复备份导出时 WAL 未 checkpoint 导致恢复后 sources 为空：
  - `IadeBackupService.export` 先 `PRAGMA wal_checkpoint(FULL)`。

## 命令与结果

```text
source D:/tmp/app-toolchain/env.sh
cd app/desktop
./gradlew test --tests '*IadeBackupServiceTest*' --console=plain
→ BUILD SUCCESSFUL

./gradlew test --console=plain
→ BUILD SUCCESSFUL
```

新增测试：

- `restoreRoundTripIntoFreshHome`：导出 → 恢复新 home → sources=1、document 可读；
- `restoreInvalidArchiveKeepsExistingLibrary`：坏 zip 失败且原库 marker 仍在。

## 未验

- 未在真实 `~/NFStudio/iade` 上执行恢复（避免覆盖用户数据）；测试只用临时目录。
- 未手点桌面 UI 的“恢复备份”确认流程。
- 恢复后旧库 `.iade-before-restore-*` 未做自动清理。
- `verify.sh --checks-only` 连续第 2 轮红：PASS=100 WARN=2 FAIL=8（既有 check35/38/54/55/56 治理漂移）。按启动卡停止条件，本轮后停止并 handoff。

## 改动文件

- `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeBackupService.kt`
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/ui/screens/IadeScreen.kt`
- `app/desktop/src/test/kotlin/dev/ninfenz/studio/production/IadeBackupServiceTest.kt`
