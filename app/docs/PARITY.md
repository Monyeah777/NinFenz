# NF 三端能力对齐（2026-12-07 证据版）

> 口径：只写“有代码 + 有测试/构建证据”的能力；`partial` = 主路径可用但未覆盖全部入口；`unknown` 不写。
> 功能总数仍以 [`APP_FEATURES.md`](APP_FEATURES.md) 为准；逐模块平台状态见 [`PLATFORM_MATRIX.md`](PLATFORM_MATRIX.md)。

## 1. 交付状态

| 端 | 构建/测试 | 发布状态 |
|---|---|---|
| Android | JVM 2037 tests / 0 failed；connected 3/3；QUICK→导出冒烟 | `0.4.0-preview.2` APK/AAB **未签名** |
| Windows | Compose reference 60 tests；原生 WinUI：VS MSBuild 构建 + 框架依赖目录启动 + 托管冒烟全通过（2026-12-13） | Compose MSI `0.4.0` **未签名**；原生绿色目录**未签名**、未在干净目标机验证 |
| macOS | Compose reference 60 tests；原生 SwiftUI 骨架未构建验证 | 原生 macOS 未产；旧 Compose 参考包 `1.0.0` **未签名/未公证** |
| CLI | core/pytest 1589 passed | 开发者面 |

## 2. 能力

| 能力 | Android | Windows | macOS | CLI |
|---|---|---|---|---|
| 导入 md/txt/docx/pdf/epub | yes（+OCR） | partial（核心 import，无 OCR） | partial（CI 构建，未运行） | yes |
| 正文/块编辑 | yes | partial（纯文本/Markdown） | partial | no |
| 快速装配 quick-assemble | yes | yes | partial | yes |
| 手工 Graph/DSL 作者 | yes | partial（v1 图/DSL） | partial | yes |
| 导出 md/docx/zip/json | yes | yes | partial | yes |
| 导出 pdf/epub/html/skill | yes（端上） | no（核心不产 PDF、打印未实现；epub/html 只在 build-run 路径） | no | partial |
| 项目新建/状态/评审写回 | yes | yes（nf-project/1） | partial | yes |
| Pack 安装/校验/列表 | yes | yes | partial | yes |
| 批量/系列 | partial（批量） | yes（批量 + series-plan） | partial | no |
| 同步包导出/导入/冲突 | partial（导出/导入/逐对象冲突；已实机顺序往返） | yes（目录/zip；冲突策略/墓碑） | partial（同代码，未运行） | yes |
| 许可/Pro 授权 | yes（离线码） | no | no | core verify |
| 签名/公证 | 未签名 | 未签名 | 未签名/未公证 | — |

## 3. 主要证据

- Android：`results/app/ANDROID_0_4_TESTS-2026-12-07.md`、`ANDROID_0_4_CONNECTED-2026-12-07.md`、`ANDROID_0_4_SMOKE-2026-12-07.md`。
- Windows/macOS：`results/app/P2_WINDOWS-2026-12-07.md`、`P3_MACOS-2026-12-07.md`、`P6_DESKTOP_CI-2026-12-07.md`。
- 同步：`results/app/P4_SYNC-2026-12-07.md`。
- 产物哈希：`results/app/CI_ARTIFACTS-2026-12-07.json`、`RELEASE_ARTIFACTS-2026-12-07.json`。

## 4. 缺口

- Android 同步 UI 未接；三端往返未真机验证。
- macOS 只有 CI 构建，未真机运行/签名/公证。
- Windows/Android 均未签名；Android 未跑完整 34 Detail 真机 UI；Windows 原生未做干净目标机（仅装 Windows App Runtime 1.7）验证。
- 逐模块 `platforms` 仍为 `unknown`；本表不替代逐格验收。

## 5. 2026-12-09 原生骨架

- 2026-12-09 原生骨架落地；2026-12-12/13 Windows 原生补到「可构建 + 可启动 + IADE 两页与工作台可点验 + 绿色目录发布」；macOS 仍未在本机执行。
- 证据：`results/app/NATIVE_SCAFFOLD-2026-12-09.md`。
