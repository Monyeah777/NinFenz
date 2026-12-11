# IADE HTML/EPUB 导出（2026-12-11）

## 做了什么

- `ProductionService.export` 新增本地 `html` / `epub`：
  - HTML 复用 `MarkdownRenderer.toHtml`；
  - EPUB 本地写 `mimetype`（STORED）、`META-INF/container.xml`、`OEBPS/content.xhtml`、`OEBPS/content.opf`；
  - 不调 core export，不改 Markdown 真源。
- `ProduceScreen` 格式按钮加入 `html`/`epub`，提示改为“PDF 平台打印；HTML/EPUB 本地导出”。
- 新增单测：HTML/EPUB 生成文件，且 FakeBridge 的 `calls` 为空。

## 命令与结果

```text
source D:/tmp/app-toolchain/env.sh
cd app/desktop
./gradlew test --tests '*ProductionServiceTest*' --console=plain
→ BUILD SUCCESSFUL

./gradlew test --console=plain
→ BUILD SUCCESSFUL (13s, 9 actionable tasks)
```

```text
bash verify.sh --checks-only
→ PASS=100 WARN=2 FAIL=8
```

FAIL 为仓库既有治理/生成物漂移（非本改动文件）：

- check35：一致性报告 root/verdict 过期；
- check38：`changes/unreleased/2026-12-07-p6-desktop-ci.md` 缺合法 type；
- check54：CQ6 评分卡与实时重算不一致；
- check55：自扫描聚合件不一致；
- check56：跨实现矩阵报告不一致。

本轮未修这些既有治理件。

## 未验

- 未手点桌面 UI 导出 HTML/EPUB。
- PDF 未实现：仍由平台打印生成；core 不支持 PDF。
- EPUB 未做阅读器兼容性/校验（EPUBCheck 未跑）。

## 改动文件

- `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/ProductionService.kt`
- `app/desktop/src/main/kotlin/dev/ninfenz/studio/ui/screens/ProduceScreen.kt`
- `app/desktop/src/test/kotlin/dev/ninfenz/studio/production/ProductionServiceTest.kt`
