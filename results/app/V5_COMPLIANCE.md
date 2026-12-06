# v5 元能力册收口（2026-12-06）

> 判据来源：`.nf-logs/research/NF-APP-生产优先大方案-v5-元能力册-2026-12-02.md`
> 矩阵：`app/fixtures/v5/meta.json`；探针：`app/scripts/v5_probes.py`；
> 验收：`results/app/V5_ACCEPTANCE.json`、`results/app/V5_META.md`。

## 0. 结论

- **60 格 = done 50 / code 10 / bounded 0 / todo 0 / failed 0**；10 条行为探针全过。
- 「done」= 探针在真实 release core + Python 编译器上跑通；「code」= Android/Compose 消费面由 JVM 单测守。
- 全量 pytest：**1528 passed / 9 skipped / 0 failed**；v5 专项 37 条。
- Android 受影响 JVM 单测：v5 相关 14 条通过（MetaRegistry/MetaConsumer/MetaCatalog/MetaPane/RecipeCompiler）。
- 红线：元对象是数据；模板只做 `{{name}}` 字面替换；无脚本/网络/任意代码；未知对象 fail-closed；Daily 不展示元对象。
- 提交：`f08e7d0e0`（编译器/registry/消费面）、`abfe803e9`（Daily 自定义块菜单 + Pro Meta tab）。

## 1. 逐元功能（证据）

| 元功能 | 交付 | 证据 |
|---|---|---|
| 6.1 Block SDK | `nf-block-spec/1` 扩展 fields/sample/render/edit；编译器校验占位符/导出映射；render/to_blocks/expand；docx 导出保真探针 | `v5_probes.block_sdk`、`test_v5_meta_block_transform.py`、`MetaConsumerTest` |
| 6.2 Transform DSL | `nf-transform/1` 扩展 template/replacements/chain/forbid/require/句长；rules/model 两模式；suggestion→core suggestion-apply | `v5_probes.transform_dsl`、`MetaTransformRunnerTest` |
| 6.3 Recipe/Plan | refs id+digest 校验；`overrides.params` 在编译器侧合并进 graph；plan preview/AB/稳定 digest | `v5_probes.recipe_plan`、`test_v5_meta_kernel.py`、`RecipeCompilerTest` |
| 6.4 Outline grammar | 新增 `nf-outline-grammar/1`；类型/顺序/边界校验；候选 + 覆盖率/平衡/必选评分 + core outline-apply | `v5_probes.outline_grammar`、`test_v5_meta_kernel.py` |
| 6.5 Layout/Renderer | `nf-layout-spec/1` 扩展 flow/cjk/outputs；编译出版心/字号/行高；同一 `nf-layout-tree/1` → html/print | `v5_probes.layout_renderer`、`MetaLayoutSpec`/`MetaConsumerTest` |
| 6.6 Tool Builder | `nf-tool-spec/1` 支持 steps/input 映射；风险/副作用从 op 派生、拒绝自报降低；dry-run/run；自定义工具进 Agent 计划（`--meta-root`，Daily 拒绝） | `v5_probes.tool_builder`、`test_v5_meta_kernel.py`、`test_v5_meta_agent_tool.py` |
| 6.7 Prompt/Skill | 新增 `nf-skill/1`；prompt/工具白名单/output_schema；A/B 走 eval | `v5_probes.prompt_skill`、`test_v5_meta_kernel.py` |
| 6.8 Registry/Pack | 本地离线 registry（install/list/show/activate/rollback/remove/verify/rebuild）；`nf-meta-pack/1` 导出/导入逐项 digest 校验 | `v5_probes.registry_pack`、`MetaRegistryTest` |
| 6.9 Eval Harness | 新增 `nf-eval-result/1`；离线指标/20 条样例/baseline compare/rollback 判定 | `v5_probes.eval_harness`、`test_v5_meta_kernel.py` |
| 6.10 Policy Kernel | `nf-policy/1` 扩展 priority/default；冲突检测；allow 不提权、deny 不放宽；rule id 日志；接 `nf agent check/run --policy` | `v5_probes.policy_kernel`、`test_agent_policy*.py` |

## 1.1 与 v5 §2–§5 的映射（38 功能只引元函数，不重复造对象）

| 元函数 | 覆盖的 M3/M4 行 |
|---|---|
| Block SDK | A4/A11（自定义块、富块） |
| Transform DSL | A5/A7/A10/A12/B3（局部 AI/风格/多语/查找/重算） |
| Recipe/Plan | A8/B1（配方、一键装配） |
| Outline grammar | A3/B2（大纲、填槽） |
| Layout/Renderer | C4/C7/B10（阅读/导出/交付预设） |
| Tool Builder | D1（Agent 工具） |
| Prompt/Skill | A5/D1（prompt/Skill） |
| Registry/Pack | Pack/Recipe 的安装/更新/回滚 |
| Eval Harness | B7/D1/M4（质量、Agent、演化） |
| Policy Kernel | D6/Pro（能力/权限） |

M1（参数/模板/术语）与 M2（组合）是 v1–v4 既有能力；本轮只补 M3/M4 的对象、编译器、注册表与演化面。

## 2. 复跑命令

```bash
python -m pytest app/tests -q                     # 1528 passed / 9 skipped
python app/scripts/v5_probes.py                   # 10/10 probes
python app/scripts/v5_acceptance.py               # 60 格，0 todo/0 problems
cd app/android && ./gradlew :app:testDebugUnitTest \
  --tests 'dev.ninfenz.mobile.data.Meta*Test' \
  --tests 'dev.ninfenz.mobile.ui.MetaPaneTest' \
  --tests 'dev.ninfenz.mobile.data.RecipeCompilerTest'
```

CLI 示例：

```bash
python -m nf_app meta install --kind block --spec block.json --root ./meta
python -m nf_app meta transform-apply --spec tr.json --draft draft.json --block b_1 --apply
python -m nf_app meta recipe-preview --spec rcp.json --graph graph.json
python -m nf_app meta outline-solve --spec ogm.json --draft draft.json --apply 1
python -m nf_app meta layout-render --spec lay.json --draft draft.json --format print
python -m nf_app meta eval-run --spec eval.json --target tr.json --baseline baseline.json
python -m nf_app meta policy-check --spec pol.json --tool pack-update --ops pack-update --scopes pack --risk R2 --log policy.log
python -m nf_app meta pack --id mpk-demo --out pack.json
```

## 3. 偏差与边界（不写成全绿）

1. **UI 的 10 个 code 格是「消费逻辑 + 组件 + JVM 单测」**：`BlockEditorScreen` 已接 registry 的自定义块菜单（`DraftEditorMetaTest`），`ProConsoleScreen` 已挂 Meta tab（`ProConsoleMetaTest`），`MetaTransformRunner`/`MetaLayoutSpec` 有消费测试；Transform 已在 SuggestPane 增加自定义变换 chip（`SuggestPaneCustomTransformTest`）；**桌面 NF Studio 未新增 Meta Studio 屏**。
2. **Android 不在设备上编译元对象**：预编译 `libnf_app_core.so` 无 NDK 可重编；端上只消费 `nf-meta-pack/1`（Kotlin 做展开/规则变换/布局映射），编译器在 CLI/Studio 侧。
3. **Recipe `overrides.params`**：Python 编译器与 Android `RecipeCompiler` 包装层都先合并 params 再交 core；**core `recipe-compile` 本身仍只合并 weights**（改 Rust 会让 jniLibs `.so` 过期，而本机无 NDK）。直接调 core op 的调用方仍会忽略 params，这是已知缺口。
4. **Layout 不产 PDF**：产出 `nf-layout-tree/1` + html + print 输入；PDF 仍由平台打印器生成（与 C4 既有边界一致），`tree_digest` 保证屏幕/打印同源，不是像素级一致。
5. **Transform 模型模式**只声明 prompt；运行时需要调用方提供模型输出，不在这里联网。离线验收走 rules 模式。
6. **meta pack 未签名**：逐项 digest 只能证明 spec 未被篡改，不能证明发布者身份；v5 §6.8 写明签名可选。发布包签名仍走既有 pack-release/trust-root 链，未与 meta pack 合流。
7. **Policy 执行面**：`nf meta tool-run` 与 `nf agent check/run --policy` 已用策略内核；**legacy `nf dev tool run` 仍只信 spec 自报 risk**，未迁到内核（保留兼容，不在本轮删）。
8. **Eval 不产生模型输出**：`eval-run --outputs/--target` 由调用方给文本/规则变换；不冒充真实模型质量。
9. **Block 的 docx/html**：docx 走 core export 探针；html 走 spec 的 `exports.html` 模板；编辑器内渲染未做像素级验收。
10. **AUTHOR（不代签）**：真机插入/导出截图与 TalkBack、真实模型质量、`p95` 手感、10k 块性能、打印/PDF 保真。

## 4. 红线核对

| 红线 | 结果 |
|---|---|
| 不做任意代码/插件运行时 | 模板只允许 `{{name}}`；编译期拒绝 `{{#`/`{{>`/`<script`/`javascript:`/`eval(` |
| 不让 Daily 看到元对象 | Pro 列表组件单独存在；Daily 路径不引入 `MetaPane`/Catalog 展示 |
| 不绕过 Pack/Project/Spec/Graph | recipe 只做引用+覆盖；plan 仍由 core graph-compile 产出；draft 落盘仍走 suggestion-apply |
| 未知对象 fail-closed | 未知 kind/schema/版本/引用/占位符/op 全部 NF-E-002/003，不降级猜测 |
| 离线 | registry 本地文件；pack 单文件；无网络调用 |

## 5. 五维自评

- **静态可核验**：pytest 1528 全绿；schema 正反样例补齐（87 个 schema）；文本卫生全绿。
- **动态可执行**：10 条探针真跑 release core（draft-create/suggestion-apply/recipe-compile/outline-suggest/outline-apply/export docx）。
- **架构纯度**：spec 唯一真源；compiled 派生缓存；Android 不复制编译器；policy 内核接 Agent 计划。
- **资产密度**：10 个元对象 + 9 类 registry + 1 个 pack 格式；模板/规则可复用。
- **文档可执行性**：CLI 示例与复跑命令可直接执行；偏差段写明未挂载入口，不把 code 当 done。
