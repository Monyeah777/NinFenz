# v5 元能力册逐格状态（10 元功能 × 6 面）

> 生成物：`python app/scripts/v5_acceptance.py`。矩阵见 `app/fixtures/v5/meta.json`，
> 行为探针见 `app/scripts/v5_probes.py`（真实 core）。手改本文件会被下一次生成覆盖。

> 汇总：60 格 = done 50 / code 10 / bounded 0 / todo 0 / author 0 / out 0 / failed 0；探针 10 条，失败 0 条；问题格 0。

| 元功能 | 面 | 状态 | 能力 | 验收 | 证据 / 缺口 |
|---|---|---|---|---|---|
| Block SDK | object | done | nf-block-spec/1：type/fields/template/exports/a11y；禁止覆盖内置块 | Given 元能力 Block SDK 的 object 面；When 按 v5 §6.1 执行；Then 对象/编译/运行结果可复算且有证据 | block_sdk |
| Block SDK | compile | done | 占位符白名单 + md/html/docx 导出映射校验 + preview/digest | Given 元能力 Block SDK 的 compile 面；When 按 v5 §6.1 执行；Then 对象/编译/运行结果可复算且有证据 | block_sdk |
| Block SDK | registry | done | block 对象的安装/列版本/rollback/verify/pack | Given 元能力 Block SDK 的 registry 面；When 按 v5 §6.1 执行；Then 对象/编译/运行结果可复算且有证据 | block_sdk |
| Block SDK | runtime | done | render + to_blocks（真实 core 解析）+ expand_draft；CLI 消费 | Given 元能力 Block SDK 的 runtime 面；When 按 v5 §6.1 执行；Then 对象/编译/运行结果可复算且有证据 | block_sdk |
| Block SDK | evolution | done | 1.0→1.1 安装与回滚 + 导出保真复核 | Given 元能力 Block SDK 的 evolution 面；When 按 v5 §6.1 执行；Then 对象/编译/运行结果可复算且有证据 | block_sdk |
| Block SDK | ui | code | Daily 编辑器插入/导出展开；Pro/Studio 块列表与导入 | Given 元能力 Block SDK 的 ui 面；When 按 v5 §6.1 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/data/DraftEditorMetaTest.kt::insertsMetaBlockThroughEditorSession, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaConsumerTest.kt::insertsCustomBlockForEditorPalette, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaConsumerTest.kt::expandsCustomBlockToBuiltinBlocks, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaCatalogTest.kt::listsAllKindsForProAndFiltersDailyBlocks |
| Transform DSL | object | done | nf-transform/1：template/replacements/chain/forbid/require/sentence 约束 | Given 元能力 Transform DSL 的 object 面；When 按 v5 §6.2 执行；Then 对象/编译/运行结果可复算且有证据 | transform_dsl |
| Transform DSL | compile | done | 规则编译 + dry-run diff + 约束校验 + mode(rules/model) | Given 元能力 Transform DSL 的 compile 面；When 按 v5 §6.2 执行；Then 对象/编译/运行结果可复算且有证据 | transform_dsl |
| Transform DSL | registry | done | transform 对象的安装/版本/rollback/verify | Given 元能力 Transform DSL 的 registry 面；When 按 v5 §6.2 执行；Then 对象/编译/运行结果可复算且有证据 | transform_dsl |
| Transform DSL | runtime | done | apply → nf-suggestion/1 → core suggestion-apply；第二篇同样生效 | Given 元能力 Transform DSL 的 runtime 面；When 按 v5 §6.2 执行；Then 对象/编译/运行结果可复算且有证据 | transform_dsl |
| Transform DSL | evolution | done | eval A/B + 回滚判定（不低于基线才保留） | Given 元能力 Transform DSL 的 evolution 面；When 按 v5 §6.2 执行；Then 对象/编译/运行结果可复算且有证据 | transform_dsl |
| Transform DSL | ui | code | Daily 选区变换/采纳拒绝；Pro/Studio 变换列表 | Given 元能力 Transform DSL 的 ui 面；When 按 v5 §6.2 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/ui/SuggestPaneCustomTransformTest.kt::customTransformChipInvokesCallback, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaConsumerTest.kt::transformRunnerProducesSuggestion |
| Recipe / Plan 编译器 | object | done | nf-recipe/1：refs/overrides/output_presets；不复制 Graph/Spec | Given 元能力 Recipe / Plan 编译器 的 object 面；When 按 v5 §6.3 执行；Then 对象/编译/运行结果可复算且有证据 | recipe_plan |
| Recipe / Plan 编译器 | compile | done | refs id+digest 校验、params 合并、plan preview、稳定 digest | Given 元能力 Recipe / Plan 编译器 的 compile 面；When 按 v5 §6.3 执行；Then 对象/编译/运行结果可复算且有证据 | recipe_plan |
| Recipe / Plan 编译器 | registry | done | recipe 对象的安装/版本/rollback | Given 元能力 Recipe / Plan 编译器 的 registry 面；When 按 v5 §6.3 执行；Then 对象/编译/运行结果可复算且有证据 | recipe_plan |
| Recipe / Plan 编译器 | runtime | done | recipe-preview/recipe-ab 走真实 recipe-compile；A/B 可比 | Given 元能力 Recipe / Plan 编译器 的 runtime 面；When 按 v5 §6.3 执行；Then 对象/编译/运行结果可复算且有证据 | recipe_plan |
| Recipe / Plan 编译器 | evolution | done | 两版配方 plan digest A/B + 回滚 | Given 元能力 Recipe / Plan 编译器 的 evolution 面；When 按 v5 §6.3 执行；Then 对象/编译/运行结果可复算且有证据 | recipe_plan |
| Recipe / Plan 编译器 | ui | code | Delivery/Studio 配方预览与 A/B（现有 RecipeScreen 扩展） | Given 元能力 Recipe / Plan 编译器 的 ui 面；When 按 v5 §6.3 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/data/RecipePreflightTest.kt::allRefsResolve, app/android/app/src/test/java/dev/ninfenz/mobile/ui/MetaPaneTest.kt::showsInstalledMetaObjects |
| 大纲语法 / 结构求解 | object | done | nf-outline-grammar/1：章节类型/顺序/长度/覆盖约束 | Given 元能力 大纲语法 / 结构求解 的 object 面；When 按 v5 §6.4 执行；Then 对象/编译/运行结果可复算且有证据 | outline_grammar |
| 大纲语法 / 结构求解 | compile | done | 类型/顺序/边界校验 + 规则说明 | Given 元能力 大纲语法 / 结构求解 的 compile 面；When 按 v5 §6.4 执行；Then 对象/编译/运行结果可复算且有证据 | outline_grammar |
| 大纲语法 / 结构求解 | registry | done | grammar 对象安装/版本/rollback | Given 元能力 大纲语法 / 结构求解 的 registry 面；When 按 v5 §6.4 执行；Then 对象/编译/运行结果可复算且有证据 | outline_grammar |
| 大纲语法 / 结构求解 | runtime | done | solve 候选 + 可解释评分 + core outline-apply 逐条接受 | Given 元能力 大纲语法 / 结构求解 的 runtime 面；When 按 v5 §6.4 执行；Then 对象/编译/运行结果可复算且有证据 | outline_grammar |
| 大纲语法 / 结构求解 | evolution | done | 候选评分 + 10 章覆盖率验收 + 回滚 | Given 元能力 大纲语法 / 结构求解 的 evolution 面；When 按 v5 §6.4 执行；Then 对象/编译/运行结果可复算且有证据 | outline_grammar |
| 大纲语法 / 结构求解 | ui | code | OutlinePane 候选/评分展示；Android 删第二实现（bounded） | Given 元能力 大纲语法 / 结构求解 的 ui 面；When 按 v5 §6.4 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/ui/OutlinePaneCoverageTest.kt::showsLengthSpreadWhenProvided |
| Layout / Renderer 协议 | object | done | nf-layout-spec/1：页面/边距/字体/行高/flow/cjk/outputs | Given 元能力 Layout / Renderer 协议 的 object 面；When 按 v5 §6.5 执行；Then 对象/编译/运行结果可复算且有证据 | layout_renderer |
| Layout / Renderer 协议 | compile | done | 版心/字号/行高/流式规则校验 + 编译模型 | Given 元能力 Layout / Renderer 协议 的 compile 面；When 按 v5 §6.5 执行；Then 对象/编译/运行结果可复算且有证据 | layout_renderer |
| Layout / Renderer 协议 | registry | done | layout 对象安装/版本/rollback | Given 元能力 Layout / Renderer 协议 的 registry 面；When 按 v5 §6.5 执行；Then 对象/编译/运行结果可复算且有证据 | layout_renderer |
| Layout / Renderer 协议 | runtime | done | 同一 nf-layout-tree/1 → html/print；tree_digest 同源 | Given 元能力 Layout / Renderer 协议 的 runtime 面；When 按 v5 §6.5 执行；Then 对象/编译/运行结果可复算且有证据 | layout_renderer |
| Layout / Renderer 协议 | evolution | done | tree digest 复算 + 版本回滚 | Given 元能力 Layout / Renderer 协议 的 evolution 面；When 按 v5 §6.5 执行；Then 对象/编译/运行结果可复算且有证据 | layout_renderer |
| Layout / Renderer 协议 | ui | code | PrintLayout/PdfExporter 读 layout-spec（bounded：平台 PDF 仍各自渲染） | Given 元能力 Layout / Renderer 协议 的 ui 面；When 按 v5 §6.5 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaConsumerTest.kt::layoutSpecMapsToPrintLayout, app/android/app/src/test/java/dev/ninfenz/mobile/data/PrintLayoutTest.kt::contentWidthIsPageMinusMargins |
| Tool Builder | object | done | nf-tool-spec/1：ops/steps/effect/risk/scopes/reversible | Given 元能力 Tool Builder 的 object 面；When 按 v5 §6.6 执行；Then 对象/编译/运行结果可复算且有证据 | tool_builder |
| Tool Builder | compile | done | op 白名单 + 风险/副作用从 op 派生，拒绝自报降低 + dry-run | Given 元能力 Tool Builder 的 compile 面；When 按 v5 §6.6 执行；Then 对象/编译/运行结果可复算且有证据 | tool_builder |
| Tool Builder | registry | done | tool 对象安装/版本/rollback | Given 元能力 Tool Builder 的 registry 面；When 按 v5 §6.6 执行；Then 对象/编译/运行结果可复算且有证据 | tool_builder |
| Tool Builder | runtime | done | tool-dry-run/tool-run 逐 op 判定并执行；Agent 工具表消费 | Given 元能力 Tool Builder 的 runtime 面；When 按 v5 §6.6 执行；Then 对象/编译/运行结果可复算且有证据 | tool_builder |
| Tool Builder | evolution | done | 版本/回滚 + 两版 dry-run 决策对比 | Given 元能力 Tool Builder 的 evolution 面；When 按 v5 §6.6 执行；Then 对象/编译/运行结果可复算且有证据 | tool_builder |
| Tool Builder | ui | code | Pro 工具列表与调用；Agent 计划消费（bounded） | Given 元能力 Tool Builder 的 ui 面；When 按 v5 §6.6 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/ui/ProConsoleMetaTest.kt::metaTabListsInstalledObjects, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaCatalogTest.kt::listsAllKindsForProAndFiltersDailyBlocks, app/android/app/src/test/java/dev/ninfenz/mobile/ui/MetaPaneTest.kt::showsInstalledMetaObjects |
| Prompt / Skill Studio | object | done | nf-skill/1：prompt + 工具白名单 + output_schema + eval | Given 元能力 Prompt / Skill Studio 的 object 面；When 按 v5 §6.7 执行；Then 对象/编译/运行结果可复算且有证据 | prompt_skill |
| Prompt / Skill Studio | compile | done | 白名单/输出 schema 校验 + prompt digest | Given 元能力 Prompt / Skill Studio 的 compile 面；When 按 v5 §6.7 执行；Then 对象/编译/运行结果可复算且有证据 | prompt_skill |
| Prompt / Skill Studio | registry | done | skill 对象安装/版本/rollback | Given 元能力 Prompt / Skill Studio 的 registry 面；When 按 v5 §6.7 执行；Then 对象/编译/运行结果可复算且有证据 | prompt_skill |
| Prompt / Skill Studio | runtime | done | skill-check 输出 schema；A/B 走 eval | Given 元能力 Prompt / Skill Studio 的 runtime 面；When 按 v5 §6.7 执行；Then 对象/编译/运行结果可复算且有证据 | prompt_skill |
| Prompt / Skill Studio | evolution | done | 两版 skill 在 nf-eval/1 上 A/B + 回滚判定 | Given 元能力 Prompt / Skill Studio 的 evolution 面；When 按 v5 §6.7 执行；Then 对象/编译/运行结果可复算且有证据 | prompt_skill |
| Prompt / Skill Studio | ui | code | Pro Skill 列表/编辑（bounded） | Given 元能力 Prompt / Skill Studio 的 ui 面；When 按 v5 §6.7 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/ui/ProConsoleMetaTest.kt::metaTabListsInstalledObjects, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaCatalogTest.kt::listsAllKindsForProAndFiltersDailyBlocks |
| Registry / Pack 签名 | object | done | nf-meta-pack/1：kind/id/version/digest/spec/compiled | Given 元能力 Registry / Pack 签名 的 object 面；When 按 v5 §6.8 执行；Then 对象/编译/运行结果可复算且有证据 | registry_pack |
| Registry / Pack 签名 | compile | done | pack 导出/导入逐项 digest 校验；篡改拒绝 | Given 元能力 Registry / Pack 签名 的 compile 面；When 按 v5 §6.8 执行；Then 对象/编译/运行结果可复算且有证据 | registry_pack |
| Registry / Pack 签名 | registry | done | 本地离线 registry：安装/激活/回滚/删除/verify/rebuild | Given 元能力 Registry / Pack 签名 的 registry 面；When 按 v5 §6.8 执行；Then 对象/编译/运行结果可复算且有证据 | registry_pack |
| Registry / Pack 签名 | runtime | done | CLI + Android 导入 pack 后离线消费（Android 数据层） | Given 元能力 Registry / Pack 签名 的 runtime 面；When 按 v5 §6.8 执行；Then 对象/编译/运行结果可复算且有证据 | registry_pack |
| Registry / Pack 签名 | evolution | done | 版本激活/回滚 + verify 复核 | Given 元能力 Registry / Pack 签名 的 evolution 面；When 按 v5 §6.8 执行；Then 对象/编译/运行结果可复算且有证据 | registry_pack |
| Registry / Pack 签名 | ui | code | Android Pro 导入/列表/回滚；Desktop Meta Studio（bounded） | Given 元能力 Registry / Pack 签名 的 ui 面；When 按 v5 §6.8 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/ui/ProConsoleMetaTest.kt::metaTabListsInstalledObjects, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaRegistryTest.kt::importsPackVerifiesDigestAndRollsBack, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaRegistryTest.kt::rollbackMovesActiveToOlderVersion |
| Eval Harness | object | done | nf-eval/1 + nf-eval-result/1：任务/指标/通过线/基线 | Given 元能力 Eval Harness 的 object 面；When 按 v5 §6.9 执行；Then 对象/编译/运行结果可复算且有证据 | eval_harness |
| Eval Harness | compile | done | 任务唯一/指标白名单/阈值校验 | Given 元能力 Eval Harness 的 compile 面；When 按 v5 §6.9 执行；Then 对象/编译/运行结果可复算且有证据 | eval_harness |
| Eval Harness | registry | done | eval 对象安装/版本/rollback | Given 元能力 Eval Harness 的 registry 面；When 按 v5 §6.9 执行；Then 对象/编译/运行结果可复算且有证据 | eval_harness |
| Eval Harness | runtime | done | 离线 run/run_transform：20 条样例、确定性指标 | Given 元能力 Eval Harness 的 runtime 面；When 按 v5 §6.9 执行；Then 对象/编译/运行结果可复算且有证据 | eval_harness |
| Eval Harness | evolution | done | baseline compare + 差则 rollback 判定 | Given 元能力 Eval Harness 的 evolution 面；When 按 v5 §6.9 执行；Then 对象/编译/运行结果可复算且有证据 | eval_harness |
| Eval Harness | ui | code | Pro 评估运行/结果列表（bounded） | Given 元能力 Eval Harness 的 ui 面；When 按 v5 §6.9 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/ui/ProConsoleMetaTest.kt::metaTabListsInstalledObjects, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaCatalogTest.kt::listsAllKindsForProAndFiltersDailyBlocks |
| Policy / Capability Kernel | object | done | nf-policy/1：rules(subject/name/decision/risk/scopes/priority) + default | Given 元能力 Policy / Capability Kernel 的 object 面；When 按 v5 §6.10 执行；Then 对象/编译/运行结果可复算且有证据 | policy_kernel |
| Policy / Capability Kernel | compile | done | 冲突检测（同优先级 deny/allow）+ 规则规范化 | Given 元能力 Policy / Capability Kernel 的 compile 面；When 按 v5 §6.10 执行；Then 对象/编译/运行结果可复算且有证据 | policy_kernel |
| Policy / Capability Kernel | registry | done | policy 对象安装/版本/rollback | Given 元能力 Policy / Capability Kernel 的 registry 面；When 按 v5 §6.10 执行；Then 对象/编译/运行结果可复算且有证据 | policy_kernel |
| Policy / Capability Kernel | runtime | done | apply_policy 接 agent-plan：deny 不放宽、allow 不提权、rule id 可查 | Given 元能力 Policy / Capability Kernel 的 runtime 面；When 按 v5 §6.10 执行；Then 对象/编译/运行结果可复算且有证据 | policy_kernel |
| Policy / Capability Kernel | evolution | done | 规则版本/回滚 + JSONL 日志 | Given 元能力 Policy / Capability Kernel 的 evolution 面；When 按 v5 §6.10 执行；Then 对象/编译/运行结果可复算且有证据 | policy_kernel |
| Policy / Capability Kernel | ui | code | Pro 策略列表/编辑（bounded） | Given 元能力 Policy / Capability Kernel 的 ui 面；When 按 v5 §6.10 执行；Then 对象/编译/运行结果可复算且有证据 | app/android/app/src/test/java/dev/ninfenz/mobile/ui/ProConsoleMetaTest.kt::metaTabListsInstalledObjects, app/android/app/src/test/java/dev/ninfenz/mobile/data/MetaCatalogTest.kt::listsAllKindsForProAndFiltersDailyBlocks, app/android/app/src/test/java/dev/ninfenz/mobile/ui/MetaPaneTest.kt::showsInstalledMetaObjects |
