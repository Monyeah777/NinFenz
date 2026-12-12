# app/schema —— APP 契约层单一真源（A0）

> ⛔ 操作指令：本目录是 APP 三端共享格式的**唯一真源**。改任何 schema 前先读 `app/docs/CONTRACT.md` §2–§8；改完必须同步 `app/docs/CLI.md`、`app/fixtures/` 与两处实现（`app/core` Rust / `app/cli` Python），并跑 `python app/gates/run_gates.py`。

## 文件

| 文件 | schema | 说明 |
|---|---|---|
| `nf-pack.schema.json` | `nf-pack/1` | Pack 清单（items/tree/requires/compat；item.kind 含 module/recipe） |
| `nf-module.schema.json` | `nf-module/1` | 装配模块声明（kind/accepts/emits/template/constraints；摘要由 pack/计划钉） |
| `nf-capability-grant.schema.json` | `nf-capability-grant/1` | 会话能力授权（granted/denied/read_only；默认拒绝） |
| `nf-pack-set-lock.schema.json` | `nf-pack-set-lock/1` | 版本锁集合（root + 依赖 id/version/tree；set_digest 顺序无关） |
| `nf-edit.schema.json` | `nf-edit/1` | 块级编辑归属（actor/target/basis/patch/approval；prev 串链，重放校验） |
| `nf-run-state.schema.json` | `nf-run/1` | 执行器状态（mode/status/steps/next/gate/stale；无时间戳，写读两侧自检） |
| `nf-import.schema.json` | `nf-import/1` | 导入识别（source/detected/structure/suggested/warnings） |
| `nf-protocol-pack.schema.json` | `nf-protocol-pack/1` | 协议包（clauses/fields/rules/examples/compat/migrations） |
| `nf-pipeline-graph.schema.json` | `nf-pipeline-graph/1` | 作者管线图（nodes/edges/weights/params/settings） |
| `nf-pipeline-graph-v2.schema.json` | `nf-pipeline-graph/2` | 0.4 执行器图（增 operation/gate 节点；op 白名单由核心校验） |
| `nf-md-spec.schema.json` | `nf-md-spec/1` | MD 规范（sections/slots/constraints/acceptance/references） |
| `nf-assembly-plan.schema.json` | `nf-assembly-plan/1` | 装配计划（steps/modules/assets/weights/slots/output/fallback） |
| `nf-assembly-plan-v2.schema.json` | `nf-assembly-plan/2` | 0.4 执行计划（executor/inputs_digest/produces/effects/gate + provenance） |
| `nf-validate-report.schema.json` | `nf-validate-report/1` | 校验报告（L0/L1/L2 + issues + verdict） |
| `nf-template.schema.json` | `nf-template/1` | 模板包（内嵌 protocol/spec 快照 + hashes） |
| `nf-pack-update.schema.json` | `nf-pack-update/1` | Pack 更新（changes/impact/merge/conflicts） |
| `nf-overlay.schema.json` | `nf-overlay/1` | 用户覆盖层（clauses/params/presets/custom_assets） |
| `nf-project.schema.json` | `nf-project/1` | 项目引用 + 状态机 + 评审 + history |
| `nf-draft.schema.json` | `nf-draft/1` | 草稿正文（块/slot_ref/版本/来源）；不存结构（结构真源 = nf-md-spec） |
| `nf-artifact-graph.schema.json` | `nf-artifact-graph/1` | IDE/ADE 共享工件图索引（节点引用+digest，不复制正文） |
| `nf-artifact-task.schema.json` | `nf-artifact-task/1` | 粒度选择 + 白箱计划 + revision 绑定 |
| `nf-artifact-patch.schema.json` | `nf-artifact-patch/1` | 工件语义补丁（replace-block/code/artifact + before_digest） |
| `nf-recipe.schema.json` | `nf-recipe/1` | 配方引用（Pack/Graph/Spec/Module/Asset）+ overrides + 输出预设；不复制结构/正文 |
| `nf-suggestion.schema.json` | `nf-suggestion/1` | AI 建议（目标草稿/块 + 结构化 patch + 理由/置信度）；应用由 suggestion-apply 落盘 |
| `nf-agent-plan.schema.json` | `nf-agent-plan/1` | Agent 任务计划（步骤/工具/风险/预算/能力范围）；白箱可预览 |
| `nf-agent-trace.schema.json` | `nf-agent-trace/1` | 计划校验轨迹（step 事件 + plan_digest）；v1 读取面 |
| `nf-agent-trace-v2.schema.json` | `nf-agent-trace/2` | 真实执行轨迹（步骤/工具结果/审批/错误/产物/撤销事件） |
| `nf-tool-spec.schema.json` | `nf-tool-spec/1` | Pro 声明式组合既有 op 成工具（不写代码） |
| `nf-block-spec.schema.json` | `nf-block-spec/1` | Pro 声明式自定义块（模板/导出/a11y；不覆盖内置块） |
| `nf-transform.schema.json` | `nf-transform/1` | Pro 声明式文本变换（只产 suggestion） |
| `nf-policy.schema.json` | `nf-policy/1` | Pro allow/ask/deny 策略；不能提权 |
| `nf-layout-spec.schema.json` | `nf-layout-spec/1` | 屏幕/打印同源布局（页面/边距/字体/行高） |
| `nf-eval.schema.json` | `nf-eval/1` | 本地评估集（任务/指标/通过线） |
| `nf-assemble-result.schema.json` | `nf-assemble-result/1` | 装配元数据（result.meta.json：digest/slots/missing/stage/block） |
| `nf-export-manifest.schema.json` | `nf-export-manifest/1` | 导出清单（format/files/source digest） |
| `nf-backup.schema.json` | `nf-backup/1` | 更新备份清单（本地备份，时间戳仅此处允许） |
| `ccos-task.schema.json` | `ccos-task/1` | CCOS 任务（输入/约束/验收/预算/策略/来源） |
| `ccos-result.schema.json` | `ccos-result/1` | CCOS 结果（artifacts/evidence/report/provenance/人审） |
| `nf-sdir.schema.json` | `nf-sdir/1` | 语义文档 IR（类型化块/关系/可访问性/块级溯源） |
| `nf-build-graph.schema.json` | `nf-build-graph/1` | 内容寻址构建图（节点/边/输出/环境指纹） |
| `nf-evidence.schema.json` | `nf-evidence/1` | 证据随包（产物/输入/校验/谱系/Ed25519 签名） |
| `nf-extension.schema.json` | `nf-extension/1` | 声明式扩展（adapter/renderer/validator/theme/preset） |
| `nf-prefs.schema.json` | `nf-prefs/1` | 单文件设置（模块/UI/语言/动作/校验/工作流） |
| `nf-workflow.schema.json` | `nf-workflow/1` | 工作流预设（只改视图与默认值） |
| `nf-action-policy.schema.json` | `nf-action-policy/1` | 动作策略（AI/合并/Pack/宏） |
| `nf-validation-policy.schema.json` | `nf-validation-policy/1` | 校验策略（off/on_demand/delivery/strict） |
| `nf-contract-ir.schema.json` | `nf-contract-ir/1` | 合同 IR（槽位/类型/约束/依赖图/digest） |
| `nf-contract-result.schema.json` | `nf-contract-result/1` | 合同求解结果（assignments/issues/unsat_core） |
| `nf-build.schema.json` | `nf-build/1` | 构建 journal（节点/产物/跳过/verdict） |
| `nf-fragment.schema.json` | `nf-fragment/1` | 可复用片段（blocks/slots/tags/digest） |
| `nf-composition.schema.json` | `nf-composition/1` | 片段组合旁车（roots/fragments id+digest） |
| `nf-source.schema.json` | `nf-source/1` | 本地来源（摘录/摘要/状态/许可） |
| `nf-source-chain.schema.json` | `nf-source-chain/1` | 来源哈希链（entries/head/digest） |
| `nf-fidelity.schema.json` | `nf-fidelity/1` | 保真报告（mapped/unmapped/lost/score） |
| `nf-macro.schema.json` | `nf-macro/1` | 语义宏（steps/actions/params/digest） |
| `nf-ai-run.schema.json` | `nf-ai-run/1` | AI 运行记录（tasks/usage/status，无密钥） |
| `nf-prompt-pack.schema.json` | `nf-prompt-pack/1` | 提示词包（tasks/bundle_markdown，spec 摘要锚定，无时间戳） |
| `nf-style-template.schema.json` | `nf-style-template/1` | 样式模板（DOCX OOXML 片段/digest） |
| `limits.json` | `nf-app-limits/1` | 解析/解包上限（实现必须读取，不得散落字面量） |
| `error_codes.json` | `nf-app-error-codes/1` | 错误码登记（code/severity/exit/message/fix） |

## 校验命令

```bash
# 全部正样例过 schema + 反样例按 EXPECTED 被拒（需要 jsonschema）
python -m pytest app/tests/test_schema_valid.py app/tests/test_schema_negative.py -q
# 直接校验单件
python - <<'PY'
import json, jsonschema
schema = json.load(open('app/schema/nf-project.schema.json', encoding='utf-8'))
doc = json.load(open('app/fixtures/schema/valid/nf-project.json', encoding='utf-8'))
jsonschema.Draft202012Validator(schema).validate(doc)
print('OK')
PY
```

## 冻结纪律

- schema 的 `schema` 常量 = 版本；**破坏性变更必须升版本号**并声明 migration。
- 未知版本 fail-closed（`NF-E-001`）；未知 enum/op fail-closed（`NF-E-002`）。
- `additionalProperties: false` 是默认；`x-` 前缀是唯一合法扩展位。
- 确定性：canonical 产物禁时间戳/随机/绝对路径（契约 §7）；`nf-project.history[].at` / `ccos-*.provenance.*_at` 是人读例外，按其 schema 注解从 digest 剔除。
## IADE 本地数据面（ADR-APP-021）

| 文件 | schema | 说明 |
|---|---|---|
| `nf-iade-workspace.schema.json` | `nf-iade-workspace/1` | 本地工作区索引（sources/documents/annotations；不存原始内容） |
| `nf-iade-source.schema.json` | `nf-iade-source/1` | 通用来源（许可/tier/scope/provenance） |
| `nf-iade-document.schema.json` | `nf-iade-document/1` | 归一化文档（正文在 CAS） |
| `nf-iade-block.schema.json` | `nf-iade-block/1` | 语义块（稳定 id + content_digest） |
| `nf-iade-annotation.schema.json` | `nf-iade-annotation/1` | 人工/候选标注 |
| `nf-iade-claim.schema.json` | `nf-iade-claim/1` | 断言/证据候选（不自动视为事实） |
| `nf-iade-asset.schema.json` | `nf-iade-asset/1` | 可发布资产（签名/来源/许可） |
| `nf-iade-receipt.schema.json` | `nf-iade-receipt/1` | 签名回执（只证字节未被篡改） |
| `nf-iade-catalog.schema.json` | `nf-iade-catalog/1` | 网站/客户端资产目录（不含原始内容） |

> 这些契约与现有 `nf-source/1`（来源摘录）、`nf-block/1`（正文块）、`nf-asset/1`（素材）**不同义**，禁止混用。
