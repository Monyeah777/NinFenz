type: feat
note: APP Draft/Recipe 契约地基 + APP CI（draft/recipe/suggestion schema、agent policy/plan/exec 初版、Android 草稿/Quick/Reader/Pro 控制台）
surface: app

# APP：Draft/Recipe 契约地基 + APP CI

## 变更

- 新增 `nf-draft/1`：正文块/`slot_ref`/版本/来源；不存 sections/slots（结构真源仍是 `nf-md-spec`）。
- 新增 `nf-recipe/1`：Pack/Graph/Spec/Module/Asset 引用 + overrides + 输出预设；不复制结构/正文。
- `nf-pack/1` item kind 增加 `recipe`（additive；旧客户端 fail-closed）。
- 新增核心 op：`draft-create`、`draft-block-op`（insert/update/delete/move；不写盘）、`recipe-compile`（引用校验 + overrides.weights + 复用 graph-compile）、`suggestion-apply`、`draft-diff`、`recipe-validate`、`draft-to-spec`（正文→Spec 投影）、`quick-assemble`（draft→spec→plan→assemble）。
- 新增 `nf-suggestion/1`（AI 建议只经确定性 patch 落盘）与 `nf-agent-plan/1`（白箱任务计划）。
- 新增 `agent_policy.py`（Daily 30 / Pro 全量，R0–R4 + scopes）与 ADR-APP-014。
- 新增 `agent_plan.py` + `nf_app agent check`（计划 schema/权限决策，不执行工具）。
- 新增 `agent_exec.py` + `nf_app agent run`（allow 才调 op；ask 停等；deny 拒绝；dry-run）。
- 新增 `scripts/offline_e2e.py`：11 个本地任务（草稿/块/spec/装配/建议/diff/导出/pack-verify）全过。
- 新增 `nf_app dev ops/run`（Pro 开发者面：Op Explorer + run_op；R3/R4 需 --approve）。
- 新增 `app/agent-tools.json` + `scripts/agent_tools.py`（跨端注册表：Daily 30 / Pro 142）。
- 新增 `nf-tool-spec/1` + `nf_app dev tool validate`（Pro 声明式工具，ops 必须已登记）。
- 新增 `nf-block-spec/1` + `nf_app dev block validate`（Pro 自定义块，不覆盖内置块）。
- 新增 `nf-transform/1` + `nf_app dev transform validate`（Pro 文本变换，只产 suggestion）。
- 新增 `nf-policy/1` + `nf_app dev policy validate`（Pro allow/ask/deny，不提权、不重复）。
- 新增 `nf-layout-spec/1` / `nf-eval/1` + `dev layout/eval validate`。
- 新增 `nf_app quick`：素材→草稿→Markdown 的一条命令闭环（无 AI、离线）。
- 新增 `nf_app dev audit list/run`：Pro Audit Console（审计 op 列表/执行，R3/R4 需 --approve）。
- 新增 `nf_app dev schema list/show`：Pro Schema Browser。
- 新增 `nf_app dev tool run`：执行 nf-tool-spec（逐 op；R2+ 需 --approve）。
- 新增 `nf_app draft spec`：草稿→Spec 投影的 CLI 入口。
- `nf_app agent check/run --policy`：策略只能收紧（allow→ask/deny），不能绕过风险。
- Android `DraftIndex.kt`：Project↔Draft sidecar（put/get/remove/rebuild），2 条 Robolectric/JVM 测试。
- Android `DraftStore.kt`：core 调用（draft-create/block-op/quick-assemble）+ 原子落盘 + 索引更新，2 条 JVM 测试。
- Android `QuickSession.kt`：Quick 状态机 Idle/Running/Done/Failed，1 条 JVM 测试。
- Android `ReaderStateStore.kt`：阅读位置/百分比/字号/主题（本地，不进导出），1 条 JVM 测试。
- Android `QuickScreen.kt`：Quick 起稿界面（Idle/Running/Done/Failed），zh/en 文案；路由待接。
- `QuickScreenSnapshotTest`：Paparazzi Idle/Done 两态；修复 NfScaffold 内嵌套滚动。
- Android `ReaderScreen.kt`：阅读模式（Markdown/字号/进度）+ Paparazzi 截图；路由待接。
- Android `Quick` 路由：Library 快速起稿入口 → Detail.Quick → QuickScreen；codec 往返。
- Quick 默认标题改资源串，修复 UI 中文硬编码测试。
- Android `Reader` 路由：Quick Done → Detail.Reader → ReaderScreen（加载/装配/字号持久化）。
- Android `Pro 控制台`：Me→Detail.Pro→ProConsoleScreen（能力/Op 列表 + 点击执行 JSON，仅 Pro 可见）+ 截图。
- Quick/Reader/Pro 控件补 48dp 触控目标；A11yComposeTest 覆盖 Quick 生成与 Reader 字号。
- Pro 执行面：audit/evidence/ccos/trust/contract 类 op 二次确认（高风险）。
- Pro 控制台支持按 op/能力过滤（44 项可用）。
- 新增 `drafts/index.json` sidecar（Project↔Draft，可重建）与 `nf_app draft create/block/index` 命令。
- 新增 ADR-APP-012（Draft 投影）、ADR-APP-013（Recipe 门面）。
- 新增 `.github/workflows/app-ci.yml`：Rust/pytest/Android JVM/QA0 四 job。
- 更新 schema 注册、正反夹具、CLI 文档、`nf-tools.json` 与 schema 计数。

## 证据

- `cd app/core && cargo test --offline`（全绿）
- `python -m pytest app/tests -q`（1042 passed）
- `python app/gates/run_gates.py`（QA0–QA6 全 PASS）
- `app/core/tests/ops_draft.rs`（5 条）
