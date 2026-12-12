# IADE Windows/macOS 收口（2026-12-12）

## 做了什么

### G4：IADE 同步墓碑接线

- `IadeBundleExporter` 导出 `tombstones`，标注带 `id`。
- `IadeSyncImporter` 先应用 document/annotation 墓碑，再导入文档；墓碑 id 不被重新导入。
- `IadeRepository.deleteAnnotation` 产生 annotation 墓碑；`addAnnotation` 清除同 id 墓碑。
- 新增两条行为测试：删除文档后导出→新库导入不复活；删除标注后导出→新库导入标注不复活。

### G5：导入会话状态机

- 新增 `IadeImportSession`：`EMPTY → SOURCE → PREVIEW → MAPPING → DRAFT`，非法转移报错，`reset()` 只清阶段。
- `IadeScreen` 接入 stage 显示与“重置会话”按钮；重置不删除 service 中已保存资料。
- 新增状态机单测：合法转移、非法转移、reset。

### Windows 打包运行时修复

- `build.gradle.kts` jlink modules 增加 `java.sql`、`jdk.httpserver`、`jdk.crypto.ec`、`jdk.zipfs`。
- `CoreBridgeJna` 原生库解包增加 fallback：临时目录 → `~/.nf-studio/native` → `./.nf-studio-native/native`；先读全部资源字节再写，避免首次失败后 stream 关闭。
- `Main.kt` 为 JNA 设置工作区 `jna.tmpdir`，避免受限 `%TEMP%` 下 JNA 自身解包失败。

## 验证

```text
cd app/desktop
source D:/tmp/app-toolchain/env.sh
./gradlew test --console=plain
→ BUILD SUCCESSFUL；test-results: 37 XML / 70 tests / 0 failures / 0 errors

./gradlew createDistributable --console=plain
→ BUILD SUCCESSFUL
→ app/desktop/build/compose/binaries/main/app/NFStudio/NFStudio.exe

./gradlew packageMsi --console=plain
→ BUILD SUCCESSFUL
→ app/desktop/build/compose/binaries/main/msi/NFStudio-0.4.0.msi
→ 103,856,070 bytes；sha256 715e1a07d91c71d50d8f44230766337adb391d6f4300184789ea65357b458243

NFStudio.exe --local-api=18999
GET /health
→ {"schema":"nf-local-api/1","ok":true,"backend":"jna-native","abi":"nf-app-core/1","loopback":true}
GET /ops
→ 核心 capability-list 正常返回

python app/scripts/release_artifacts.py --msi ... --out /tmp/nf-ci-release.json
python app/scripts/release_gate.py --manifest /tmp/nf-ci-release.json --allow-unsigned
→ ok=true；sha256_ok=true；signature=unsigned；STATUS=NotSigned
```

默认 `java.io.tmpdir` 被本机沙箱拒绝时，上面的 fallback 使打包应用仍能加载核心；这是本机沙箱适配，不改变业务写边界。

## 未做 / 边界

- **macOS 未构建/未运行**：本机是 Windows，无 macOS 环境；Compose 代码共用，但 `createDistributable`/签名/公证必须在 macOS 上跑。状态仍是 OPEN-EXTERNAL。
- 已验证 macOS 脚本在本机 fail-closed：`build_core_macos.sh` → exit 4「非 macOS」；`notarize_macos.sh` → exit 4「OPEN-EXTERNAL」。这不是 macOS 通过证据。
- `.github/workflows/app-desktop.yml` 有 `macos-latest` 的 `gradlew test` job，但本会话没有触发/查看过 CI 结果；不能写成 macOS 通过。
- 要拿到 macOS 证据，需要把当前改动推到可触发 CI 的分支（公开 commit）或提供 macOS runner；本轮未获授权，因此停在 OPEN-EXTERNAL。
- G1/G2 仍是 `code`：后端测试通过，UI 手验未做。
- G3 OCR 仍是 `author`：需选本地 OCR 引擎/许可。
- 没有写业务数据；本轮只改 IADE 同步协议、导入会话、桌面运行时。

## 改动文件

- `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeBundleExporter.kt`
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeSyncImporter.kt`
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeRepository.kt`
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeService.kt`
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeImportSession.kt`（新增）
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/ui/screens/IadeScreen.kt`
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/core/CoreBridgeJna.kt`
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/Main.kt`
- `app/desktop/build.gradle.kts`
- `app/desktop/src/test/kotlin/dev/ninfenz/studio/production/IadeSyncImporterTest.kt`
- `app/desktop/src/test/kotlin/dev/ninfenz/studio/production/IadeImportSessionTest.kt`（新增）
