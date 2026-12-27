# SUBAGENT G-01 · 静态失败收口报告（2026-12-27）

- Timeline: `tree=tree-8e24d54d8f5d9ac3` / `task=g-01`
- 仓库：`D:\NinFenz`；HEAD `37c931145324cbdd17d2375d063efed503d2ae9e`（未 commit）。
- 范围：G-01 全量 pytest 后 18 个非性能静态失败 + `test_native_lib_freshness`。
- 结论：**18/18 target 通过；native freshness 通过（真实重建了两份 Android .so，不是 touch 时间戳）。未跑全量 pytest，不声称全绿。**

## 做了什么

### 1. 18 个静态失败：逐个读断言后只改测试锚点，未删除检验、未放宽阈值

根因均不是功能回退：UX P0-1 把长读屏名/内部术语从 Pages/*.xaml 移除，文案迁入 zh-CN `Resources.resw` 的 `UxCode_*`（页面经 `UxText`/domain `CoreUxText` 引用）；`OnBack` 统一收口到 `PageBack.g.cs`；ObjectModeler 的 op 引用改为生成的 `CoreOps.g.cs` 常量；surface matrix 由 lead `--write` 到 2b1bc9d 后计数变化。

| 测试 target | 修正 |
|---|---|
| `test_v6_17_contract.py::test_studio_wizard_static_accessibility_and_no_fake_green` | 增补 cs 引用 key 对应的 zh resw `copy`；`V6-14/15/16`、`修复指引` 等断言改查 `xaml/cs/copy`。 |
| `test_v6_18_contract.py::test_studio_upgrade_ui_static_accessibility_and_links` | RecipePage：增补 `copy`；xaml/cs 断言改查 `copy`（`V6-07/08/16`、`expected_preview_digest`、`old_lock_digest`、`new_lock_digest`、`can_build=unknown` 仍在 resw 动态文案中）。 |
| `test_v6_19_contract.py::test_studio_reference_impact_ui_static_accessibility_and_links` | `V6-07` 改查 cs 的 resw `copy`；cs 事件断言可认共享 `PageBack.g.cs` partial 的 `OnBack`。 |
| `test_v6_21_contract.py::test_studio_modeler_ui_static_accessibility_and_links` | `可独立过该版本 schema` 改查 resw `copy`；非 op 断言认 `PageBack.g.cs`；`object-*` 8 个 op 改认 `CoreOps.op_*` 常量，并同时校验 `CoreOps.g.cs` 中 `public const string op_* = "object-..."` 的映射。 |
| `test_v6_23_contract.py::test_studio_number_ui_static_accessibility_and_links` | 增补 `copy`，`trace_digest` 等断言改查 `cs/xaml/copy`。 |
| `test_v6_41_e2e.py::test_q10_three_surfaces_same_digest_and_studio_static` | EnvironmentPage：`copy` 同时解析页面 cs 与 `Domain/Environment/EnvironmentText.cs` 的 CoreUxText key；xaml 断言改查 `xaml/cs/copy`（`environment_digest`、`屏幕阅读器` 声明）。服务调用锚点保留 conftest shim 下的 `AppServices.Environments.*`。 |
| `test_v6_42_e2e.py::test_q11_cli_registry_consent_and_studio_static` | RegressionPage：xaml 断言改查 `xaml/cs/copy`；`NF-REG-015`（UX 后已不在页面可见文案）改为 `UxCode_Regression_RunFailedStatus` 锚点（错误码仍由本文件 CLI/CONTRACT/error_codes 断言覆盖）；服务调用锚点保留 `AppServices.Regression.*`。 |
| `test_v6_44_e2e.py::test_q13_studio_static_accessibility_and_wiring` | VariablesPage：`copy` 解析页面 cs 与 `Domain/Variables/VariablesText.cs`；`variables_digest` 等改查 `xaml/cs/copy`；服务调用锚点保留 `AppServices.Variables.*`。 |
| `test_v6_45_e2e.py::test_q13_studio_static_accessibility_and_wiring` | SlotTasksPage：`NF-STASK-032`、`[NF-STASK-030/031/032/033]`、`[ACCEPTED 已接受]`、`[REJECTED 已拒绝]` 等改查 `copy/xaml/cs`。 |
| `test_v6_48_e2e.py::test_q12_studio_static_accessibility_keyboard_and_unrun_declaration` | ContextPage：增补 `copy` 与 `PageBack.g.cs`；kind 词改为页面实际展示的 `document/block/constraint/evidence`；错误码改查 resw 码族（`NF-CTX-040 被改 / 041 结构 / 042 JSON 坏 / 043 不自洽 / 004 缺失`）+ 断言页面用 `i.Code`/`Err(res)` 动态展示 + 断言 004/010/014/041/042/043 仍定义于 `app/core/src/context_manifest.rs`。 |
| `test_v6_57_e2e.py` 5 个 target（test_04/05/09/13） | 计数按当前再生矩阵更新：`missing+not_applicable 1263→1262`、`studio_not_wired 424→423`、studio present `431→432`、missing `424→423`、human `present=431→432`、inventory studio `431→432`。 |
| `test_v6_58_e2e.py::test_14_regression_surface_matrix_existing_generators_and_plan_sec10` | studio present `431→432`。 |
| `test_v6_59_e2e.py::test_14_regression_generators_surface_matrix_plan_and_existing_tests` | studio present `431→432`。 |
| `test_v6_60_e2e.py::test_01_schema_fixtures_registry_docs_errors_and_studio_static` | MyActionsPage：增补 cs 引用 key 的 zh resw `copy`（含 domain 引用 key），`NF-MA-` 等断言改查 `page_cs/page_xaml/copy`。 |
| `test_v6_61_e2e.py::test_01_schema_fixtures_registry_docs_errors_and_studio_static` | ProtectionLockPage：`copy` 解析页面 cs 与 `Domain/ProtectionLock/*.cs` 引用 key 的 zh resw；`released_by`、`previous_lock_digests` 等断言改查 `page_cs/page_xaml/domain/copy`。 |

共修改 15 个测试文件（`git diff --stat -- app/tests`：15 files changed，114 insertions(+), 39 deletions(-)）。未改 conftest、GATES/SELF_AUDIT、性能阈值/基线、生成物。

### 2. surface generator consistency

- 未改生成器或矩阵；lead 已写入的矩阵 digest `2b1bc9d002b64b6f1b9172678b9eda11d1e27a95093236e9462bc814d086e476`。
- `scripts/nf_surface_matrix.py --check` → `surface-matrix: OK ops=855 digest=2b1bc9d002b64b6f`，exit 0；无过期。
- 当前 summary：studio present=432 / missing=423；android present=16 / missing=838 / NA=1；status_totals missing=1261 / NA=1 / present=3013；reason_codes studio_not_wired=423、android_not_in_daily_registry=838、op_deprecated_replaced=1。
- 受影响生成器全部 --check 通过：`nf_surface_matrix.py`、`nf_tools.py`、`nf_capabilities.py`、`agent_tools.py`、`app/scripts/app_ops.py`（exit 0）。

### 3. `test_native_lib_freshness`（真实重建 Android .so，非 touch）

- 原因：`app/core/src/ops/order.rs` mtime 2026-12-27T13:55:21 晚于旧 jniLibs .so（2026-12-24）。
- 本机已有 cargo 1.99.1 / rustup Android targets / `.nf-logs/ndk-install/android-ndk-r27d`，因此按 `app/scripts/build_core_android.sh` 的同等参数（NDK clang.exe、API 26、`-Wl,-z,max-page-size=16384`）重新 cargo build --release 并复制产物（无 bash，用 pwsh 显式设置 `CARGO_TARGET_*_LINKER/RUSTFLAGS`；源码目录/target 目录未做 touch）。
- 结果：
  - `arm64-v8a/libnf_app_core.so`：31,964,760 bytes，2026-12-27T14:54:23；ELF64 AArch64；LOAD align 0x4000；SHA-256 `0E31623EDBF52E13D2F0FA65824A32354F0924D25983C6AC3484C1B7F42407ED`；构建耗时 5m34s。
  - `x86_64/libnf_app_core.so`：36,345,456 bytes，2026-12-27T14:58:19；ELF64 x86-64；LOAD align 0x4000；SHA-256 `71CC092C243215963A1DAB7F53A972ACB568AFE73BEC6B13A263BA3ADE98BB95`；构建耗时 3m55s。
- `python -X utf8 -m pytest app/tests/test_native_lib_freshness.py -q` → `1 passed`。
- 未重建 APK（不在本次范围；仅更新本地 jniLibs 构建产物）。

## 验证证据

| 命令 | 结果 |
|---|---|
| 18 个原失败 target（node id 定向运行） | **18 passed in 53.51s**；日志 `.nf-logs/g01-static-closure-targets.log` |
| `pytest app/tests/test_native_lib_freshness.py -q` | **1 passed** |
| 5 个受影响 generator `--check` | 全部 exit 0（见上） |
| `git diff` review | 仅 15 个测试文件；未碰 conftest/GATES/SELF_AUDIT/阈值/生成物 |

## 剩余 / 遗留

- 本次分配范围内**无剩余失败**：18/18 static target + native freshness 均通过。
- 未重跑全量 pytest（避免重复 lead 提到的空参数 collection 问题；只做定向 target 与 generator check）。因此不声称全仓全绿；其他非本范围失败需由 lead 汇总。
- 未做 WinUI/MSBuild/UI smoke/真实读屏器实测（只做静态断言与 Android 原生库重建）。

## 设计偏差 / 说明

- 测试锚点改为读取页面实际引用的 zh-CN resw 文案（与已存在的 `test_windows_*_typed_view.py` 的 `_zh_copy` 做法一致），不是关掉断言；仍逐 token 断言。
- ContextPage 的 `NF-CTX-004/010/014/041/042/043` 全码已从 Windows 可见文案移除（UX P0-1 有意为之）：原 UI 静态断言改为新 UX 码族文案 + 动态 `i.Code`/`Err(res)` 断言 + core 定义断言；本文件 q7/q8 的逐码行为断言仍在。
- `NF-REG-015` 同理：Studio 页不再静态展示该码，改为断言失败状态文案 `UxCode_Regression_RunFailedStatus`；同一测试文件的 CLI/CONTRACT/error_codes 断言继续锁该码。
- 计数更新是基于再生矩阵（lead `--write`）的事实修订，不是调松门槛；没有把 `present` 改成动态/范围来绕过。
- Android 原生库是 gitignored 本地构建产物，`git status` 不显示；两份 .so 为新编译产物（非伪造时间戳）。

## 追加：HEAD 46e7822b4 后再次真实重建（2026-12-27 22:31–22:37）

- Timeline: `tree=tree-b7203ba04c2ddfe4` / `task=g-01`；HEAD `46e7822b42685b043716c3c52fc1adf4a0c5b427`（未 commit）。
- 起因：defect hunter 改了 Rust core（`app/core/src/task_center.rs` mtime 2026-12-27T22:10:15，及 workspace_bundle/reading_set/offline_task_package/build_plan_render 等 22:09:15），旧 jniLibs .so（14:54/14:58）变旧，`test_native_lib_freshness` 再次失败。
- 处理：继续用 NDK r27d + cargo 1.99.1，按 `app/scripts/build_core_android.sh` 同等参数（clang.exe、API26、`-Wl,-z,max-page-size=16384`）真实 `cargo build --release --target aarch64-linux-android` 与 `--target x86_64-linux-android`，成功后复制到 jniLibs；没有只有 touch 时间戳。
- 结果：
  - `arm64-v8a/libnf_app_core.so`：31,988,104 bytes，2026-12-27T22:34:29；ELF64 AArch64；LOAD align 0x4000；SHA-256 `4440A337B295C3D52EDF22084F98FF33F1972D638BAA2F46132BED4BF7CC7570`；构建 2m45s。
  - `x86_64/libnf_app_core.so`：36,315,736 bytes，2026-12-27T22:36:53；ELF64 x86-64；LOAD align 0x4000；SHA-256 `DD67C774E67152961E42D5A77B8B9C8A8ECC2D365C3B99C44C38F8E5126DFD51`；构建 2m24s。
- `cargo build --release --manifest-path app/core/Cargo.toml` → exit 0（Finished release in 0.17s，up-to-date；host release artifacts 22:13 已由同一源构建）。
- `python -X utf8 -m pytest app/tests/test_native_lib_freshness.py -q` → **1 passed**。
- 本次无测试源码改动（前一轮 15 个测试文件改动仍保留）；未 commit。
