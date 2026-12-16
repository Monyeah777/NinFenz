# `nf-app-core` CLI / FFI 面（A0 冻结 v1）

> ⛔ 操作指令：本件与 `CONTRACT.md` 同属冻结层。**新增/改名 op 或改请求/响应字段 = 破坏性变更**：先改本件 + `app/core/src/cli.rs` + `app/tests/`，再改 Python/Android/Desktop 消费面。所有 op 名与错误码见 `app/schema/error_codes.json`。

## 1. 进程约定

```
nf-app-core --abi-version            # → {"abi":"nf-app-core/1","version":"<semver>"}
nf-app-core <op> --in <req.json|->   # → stdout: 单行 JSON（响应信封）；exit 按 §4
```

- `--in -` 或省略 = 读 stdin（一次读完，UTF-8）。
- `--json` 可省：默认就只输出 JSON（无人类可读噪声）；诊断信息走 stderr。
- 元数据形状：装配元数据 = `nf-assemble-result/1`；导出清单 = `nf-export-manifest/1`；备份 = `nf-backup/1`（三者均有 schema 文件）。
- **不写盘**的唯一例外：`assemble` / `export` / `pack-merge` / `overlay-apply` 需要在请求里显式给 `out_dir`，且必须已存在（核心不建用户目录树，除 out_dir 内子目录）。
- 确定性：同请求同字节输出；**禁**时间戳/随机/环境（`created_at` 等由请求显式给，测试用固定值）。

## 2. 响应信封

```json
{"ok": true, "exit": 0, "result": { ... }, "error": null}
{"ok": false, "exit": 3, "result": null, "error": {"code": "NF-SEC-001", "message": "...", "fix": "...", "path": "$.path"}}
```

- `error` 必带 `code`/`message`/`fix`；有定位时带 `path`（RFC 6901 JSON Pointer 或 schema 路径）。
- 校验失败（exit 1）时 `result` = `nf-validate-report/1`（不是 null）；`ok=false`。
- `ok=true` 严格等价 `exit == 0`。

## 3. Op 表（A0 冻结）

| op | 请求字段 | result | exit 语义 |
|---|---|---|---|
| `canonical` | `value`: 任意 JSON | `{canonical: str, digest: sha256}` | float/NaN/非字符串键 → NF-E-006 (1) |
| `pack-hash` | `root`: dir | `{items: [{path,kind,sha256,size}], hashes:{tree,count}}` | 路径不安全 → NF-PCK-003 (3) |
| `pack-verify` | `root`: dir | `nf-validate-report/1`（target=manifest） | 不符 → 1 |
| `import-sniff` | `name`, `mime?`, `file?/bytes_path?` | `{format, confidence, candidates:[{format,confidence}]}` | 未知 → NF-IMP-001 (3)；未实现格式 → NF-IMP-004 (3) |
| `import` | `file`, `source:{kind,name,mime?,size?,sha256?}` | `nf-import/1` | 低置信 → NF-IMP-002 (warn, exit 0)；未实现格式/超限 → 3 |
| `map-suggest` | `import`: nf-import/1, `spec?`: nf-md-spec/1 | `nf-import/1`（`suggested` 已填） | 无候选 → NF-MAP-001 (warn) |
| `zero-slice` | `text`, `spec?` | `{title, sections, mappings, exceptions, coverage}`（0–100 整数） | 空内容 → 2；spec.slots[] 缺 id/name → 2 |
| `draft-create` | `title?`, `project_id?`, `lang?`, `text?`, `blocks?` | `nf-draft/1`（正文投影；结构仍由 spec 承载） | 空 text/blocks → 2（NF-E-003） |
| `draft-block-op` | `draft`, `op`（insert/update/delete/move）, `block?`, `block_id?`, `index?` | `nf-draft/1`（新 digest） | 未知 op/块不存在/删到空 → 2（NF-E-003） |
| `draft-diff` | `from`, `to`（均 nf-draft/1） | `{schema:nf-draft-diff/1, from, to, changes[]}`（added/removed/changed/moved） | 草稿非法 → 3（NF-E-002） |
| `draft-to-spec` | `draft`: nf-draft/1, `id?`, `title?` | `nf-md-spec/1`（按标题分节、按块建槽；不复制正文） | 草稿非法 → 3；投影非法 → 3（NF-E-002） |
| `outline-suggest` | `draft`: nf-draft/1, `max_sections?`: int（默认 8，截断 1–20） | `{schema:nf-outline-suggest/1, source:rules, outline[], coverage:{blocks,covered,percent}}` | 草稿非法 → 3；有标题按标题分节，无标题按段落聚类 |
| `outline-apply` | `draft`: nf-draft/1, `outline[]`（`{title, level?, block_ids[]}`）, `reorder?`: bool（默认 true） | `nf-draft/1`（outline 写入 + 按大纲重排块 + 新 digest） | 空大纲/块不存在/块重复引用 → 2（NF-E-003）；草稿非法 → 3 |
| `variant-build` | `draft`: nf-draft/1, `forms?`: [summary/qa/cards/report/outline/long] | `nf-variant/1`（每个变体独立 digest；共享 base_digest） | 草稿非法 → 3；未知形态/空 forms → 2（NF-E-003） |
| `draft-merge` | `base`, `ours`, `theirs`（均 nf-draft/1） | `{schema:nf-draft-merge/1, draft:nf-draft/1, conflicts[], stats}` | 草稿非法 → 3；三方删空 → 2；冲突默认保留 ours 并逐条列出 |
| `quality-lite` | `draft`: nf-draft/1, `style?`: nf-style/1 | `nf-quality-lite/1`（可读性/重复/术语/结构；blocking 恒 false） | 草稿/风格非法 → 3；只建议不阻断导出 |
| `reader-render` | `draft`: nf-draft/1 | `nf-reader/1`（目录+块+统计；只读） | 草稿非法 → 3 |
| `fulltext-search` | `documents[]`（`{id,title?,text?}`）, `query?`, `limit?` | `nf-search/1`（AND 语义；中文按二元组；title 权重 2；snippet 首命中前后各 30 字） | documents 非数组/元素非对象/缺 id → 2（NF-E-003） |
| `agent-plan-check` | `plan`（`nf-agent-plan/1`） | `nf-agent-plan-check/1`（verdict + summary{steps,risky,irreversible,scopes} + issues；step 重复/工具空白/预算不足/scope 重复/R3 不可逆 都记为 issue） | 计划不合 schema → 3（NF-E-002） |
| `agent-trace-check` | `plan`（`nf-agent-plan/1`）, `trace`（`nf-agent-trace/1` 或 `nf-agent-trace/2`） | `nf-agent-trace-check/1`（verdict + summary + issues；step 缺失/重复/乱序/未知 step 都记为 issue；v2 只以 `tool_result` 计步骤覆盖，`step_start` 不算完成） | plan_digest 与计划摘要不一致 → 3（NF-E-002）；trace 不合 schema → 3（NF-E-002） |
| `agent-plan-execute` | `plan`（`nf-agent-plan/1`）, `max_steps?`, `start_at_ms?`, `grant?`（`nf-capability-grant/1`，写工具授权） | `nf-agent-execute/1`（只执行白名单只读工具 + R0/R1 步骤，产出 `nf-agent-trace/1` 轨迹并用 `agent-trace-check` 自检；非白名单 → blocked + `NF-EXEC-001`，超预算 → skipped + `NF-EXEC-002`，高风险 → blocked + `NF-EXEC-003`，重复 step → blocked + `NF-EXEC-004`，执行失败 → failed + `NF-EXEC-005` 且继续后续步骤；步数硬上限 50） | 计划不合 schema → 3（NF-E-002） |
| `series-plan` | `title?`, `recipe_id?`, `output_preset?`, `inputs[]`（字符串或 `{label,values}`） | `nf-series/1`（jobs 全 queued；只产计划不执行） | 空/超 1000 条/values 非字符串 → 2（NF-E-003） |
| `export-preset` | `draft`: nf-draft/1, `preset?`: longform/report/course, `out_dir` | `{schema:nf-export-preset/1, preset, files[](format/status/files/sha256), platform[], manifest}`（核心产 md/docx/json/zip；epub/html/pdf 记 platform；每个成功格式带逐文件 sha256） | 未知预设/空装配 → 2；草稿非法 → 3；单格式失败逐项记 failed 不中断 |
| `quick-assemble` | `draft`: nf-draft/1, `inputs?`: {slot: str}（覆盖按块直填；未知槽位 → 2） | `{markdown, meta, spec, plan}`（draft→spec→plan→assemble；复用既有引擎） | 草稿/投影/装配失败 → 1/2/3 |
| `suggestion-apply` | `draft`: nf-draft/1, `suggestion`: nf-suggestion/1 | `nf-draft/1`（新 digest） | 目标草稿不一致/块不存在/删到空 → 2；schema 非法 → 3 |
| `protocol-validate` | `pack`: nf-protocol-pack/1 | `nf-validate-report/1` | 结构/引用 → 1 |
| `protocol-render` | `pack`, `values`: {field_id: value} | `{clauses:[{id, text}], warnings:[...]}` | 缺必填 → NF-PRT-003 (1)；未知占位符 → NF-PRT-004 (1)；规则不满足 → NF-PRT-005 语义（1） |
| `graph-validate` | `graph`: nf-pipeline-graph/1 或 /2（/2 校验 operation/gate 节点） | `nf-validate-report/1`（L0+L1） | 失败 → 1（/2 结构错 NF-ASM-006/007） |
| `graph-compile` | `graph`（/1 或 /2）, `spec?`（用于 slots 推导）, `granularity?`（/2 专用：`{module,paragraph,slot}`，缺省 `{true,false,false}`）, `ranker_version?`（/2 专用：`ranker-v<数字>`，写进 settings 并入摘要） | `nf-assembly-plan/1` 或 /2（/2 带 executor/effects/provenance/granularity） | 校验失败 → 1；未知粒度键/非布尔/ranker_version 非法 → 2（NF-E-003） |
| `recipe-compile` | `recipe`: nf-recipe/1, `graph`: nf-pipeline-graph/1 或 /2, `spec?`: nf-md-spec/1 | `nf-assembly-plan/1` 或 /2（复用 graph-compile；overrides.weights 合并到 graph.weights） | 配方/引用不一致 → 1/2/3；图校验失败 → 1 |
| `recipe-validate` | `recipe`: nf-recipe/1, `graph?`, `spec?`（可选引用对齐） | `nf-validate-report/1`（target=recipe） | 失败 → 1（NF-E-002） |
| `spec-validate` | `spec`: nf-md-spec/1 | `nf-validate-report/1` | 失败 → 1 |
| `prompt-compile` | `spec`: nf-md-spec/1, `inputs?`: {slot: str}, `style?`, `lang?` | `nf-prompt-pack/1` | spec 非法/空 slots/素材含绝对路径或密钥/bundle 超限 → NF-AI-003 (1)；inputs 未知槽位 → NF-AI-004 (1) |
| `license-verify` | `code`: str（`NF1.<payload>.<sig>`）; `app_major?`: int（默认 0） | `nf-license-verify/1`（`valid`/`edition`/`major`/`order`/`reason`） | **恒 0**：valid=false 不是协议错误（无授权 ≠ 产物校验失败） |
| `assemble` | `plan`, `spec`, `inputs`: {slot: str}, `stage?`, `block?`, `base_markdown?`（给 block 时必填）, `out_dir?`, `lock?` + `available?`, `with_spans?`, `with_provenance?` + `order?`: nf-production-order/1 | `{markdown: str, meta: nf-assemble-result/1, spans?, provenance?: nf-provenance/1}`（`out_dir` + with_provenance 时写 `result.md` + `result.meta.json` + `provenance.json`） | 必填缺失 → NF-ASM-002 (1)；digest 不匹配 → NF-ASM-001 (1)；锁不符 → NF-PCK-008 (1)；无源不产出 → NF-EXPL-001 (1) |
| `validate` | `markdown`, `spec`, `plan`, `level`: L0/L1/L2 | `nf-validate-report/1` | fail → 1；L2 不可用 → NF-VAL-005 (4) |
| `export` | `markdown`/`result`, `plan_digest?`, `spec_digest?`, `project_id?`, `title?`, `format`: md/zip/json/**docx**/**html**/**epub**/**pdf**/**skill**, `out_dir`, `manifest?: bool` | `nf-export-manifest/1` | 越界 → NF-EXP-002 (3)；重名 → NF-EXP-003 (1)；pdf → NF-EXP-004 (4，平台打印) |
| `assemble-run` | `plan`: nf-assembly-plan/2, `mode`: step/until/all, `until`?, `run_dir`, `order_ref?`: {order_id,revision}, `preflight_digest?`: 64hex（`--from-dry-run` 校验通过后写入） | `nf-run/1`（run.json：status/steps/next/gate/order_ref?/preflight_digest?，过 `nf-run-state` schema） | 计划非 /2 / 形状不合规 → NF-ASM-008 (1)；粒度未实现 → NF-ASM-013 (3)；缺 run_dir → NF-E-003 (2)；旧 mode=dry_run 已删除（改用 assemble-dry-run） |
| `assemble-resume` | `run_dir`, `plan`?, `confirm_gate`?, `recompute`? | `nf-run/1` | gate 未确认 → NF-ASM-009 (1)；计划变更下游过期 → NF-ASM-011 (1)；run.json 不合 schema → NF-E-002 (3) |
| `assemble-rollback` | `run_dir`, `to`? | `nf-run/1`（回滚后状态） | 目标步不存在 → NF-E-003 (2) |
| `assemble-inspect` | `run_dir` | `nf-run-inspect/1`（只读摘要） | run.json 缺失 → NF-E-004 (2)；schema 自检不过（含版本不符） → NF-E-002 (3) |
| `assemble-dry-run` | `order`: nf-production-order/1, `plan`: nf-assembly-plan/2 | `nf-dry-run/1`（slots/steps/gates/blocking/warnings/summary/dry_run_digest；不写盘、不拿锁） | 订单不合法 → NF-ORD-001 (1)；计划不合法 → NF-DRY-006 (1) 带 JSON Pointer；blocked 是结果不是错误（exit 0） |
| `dry-run-compare` | `dry_run`: nf-dry-run/1, `run`: nf-run/1 | `nf-dry-run-compare/1` {match, divergences[], dry_run_digest, run_plan_digest, steps_compared, gates_compared, artifacts_compared, pending_steps} | 任一输入形状不对 → NF-DRY-008 (3) |
| `order-can-build` | `order`: nf-production-order/1, `plan`: nf-assembly-plan/2, `inventory?`: object（nf-can-build-inventory/1 快照；缺 → unknown，不猜已装）, `max_nodes?`: integer（缺省 200000） | `nf-can-build/1`（verdict=can_build/cannot_build/unknown；requirements/blockers/fix_options/witness/unsat_core/search/can_build_digest；不写盘、不拿锁） | inventory 不合法 → NF-CAN-001 (1)；计划不合法 → NF-CAN-002 (1)；自检失败 → NF-CAN-003 (3)；cannot_build/unknown 是结果不是错误（exit 0） |
| `order-from-goal` | `sample?`: str（markdown 文本）, `sample_name?`: str, `spec?`: object（nf-md-spec/1）, `form?`: longform/cards/qa/custom, `format?`: str, `profile?`: str, `candidates?`: array, `title?`: str | `nf-order-proposal/1`（proposal_digest/source/goal/target/requirements/slots/inputs_needed/candidate_paths/gaps/assumptions；只读，不写 store） | sample 与 spec 都缺 → NF-GOAL-002 (1)；spec/输入非法 → NF-GOAL-001 (1)；提案自检不过 → NF-GOAL-003 (3) |
| `order-proposal-edit` | `proposal`: object（nf-order-proposal/1）, `edits`: array（op: accept/reject/reopen/set_requirement/set_evidence/set_input/set_slot/select_path/remove_gap/confirm_all/set_goal/set_target） | 新的 `nf-order-proposal/1`（proposal_digest 重算） | 非法 edit → NF-GOAL-006 (1)；digest 不符 → NF-GOAL-004 (3)；无 evidence 不能 confirmed → NF-GOAL-005 (1) |
| `order-proposal-check` | `proposal`: object（nf-order-proposal/1） | `nf-order-proposal-check/1` {ok, issues[], digest_ok, status, buildable, build_blockers[]} | 只看报告（exit 0） |
| `order-from-proposal` | `proposal`: object（nf-order-proposal/1）, `id`: str（po_...）, `at`: str, `actor?`: str, `title?`: str, `sample?`: str, `spec?`: object | `{order, view, canonical_digest, frozen_digest, proposal_digest}` → nf-production-order/1 draft（不 release、不 run） | 未确认 → NF-GOAL-005 (1)；过期 → NF-GOAL-004 (3)；冲突/歧义 gap 未解决 → NF-GOAL-007 (1) |
| `address-parse` | `address`: str（nf://…） | `nf-object-address/1`（uri canonical / kind / id / pin / subpath） | 语法/编码/pin 非法 → NF-ADDR-001 (1) |
| `address-resolve` | `address`: str, `store?`: object（orders/revisions/runs/documents/modules/assets/aliases/forbidden 快照） | `nf-address-result/1`（state=resolved|moved|missing|retired|forbidden|invalid + object/successor/message/fix/code；只读） | 结果未过 schema → NF-ADDR-008 (3)；state=invalid/missing 是结果不是错误（exit 0） |
| `address-alias-add` | `aliases`: array, `alias`: object（from/to/reason/at/by）, `store?`: object | `nf-address-alias-table/1` {count, aliases} | 非法/覆盖已有 from/成环/kind 不一致/目标不可解析 → NF-ADDR-004 (1) |
| `address-index` | `store`: object | `nf-address-index/1` {count, digest, addresses[]} | 只读（exit 0） |
| `recipe-card` | `recipe`: object, `spec?`: object, `graph?`: object, `runs?`: array, `example?`: object, `example_results?`: array, `owner?`: object, `now?`: string, `expected_source_digest?`: string | `nf-recipe-card/1`（只读派生：source_digest/card_digest、inputs/outputs/constraints/gates、example.last_result、signals、gaps、status） | 缺 ref → gaps NF-CARD-002/003 且 status=blocked（exit 0 结果）；结果 schema 自检失败 NF-CARD-001 (3) |
| `param-validate` | `schema`: object（nf-recipe.parameter_schema 的 JSON Schema 子集）, `values`: object | `nf-param-check/1`（ok, issues[], explicit, effective, defaulted[], overridden[], parameters_digest, schema_digest） | 校验失败是结果 ok=false（exit 0）；schema 自检失败 NF-PARAM-011 (3) |
| `param-table` | `recipe`: object（含 parameter_schema） | `nf-param-table/1`（recipe_ref, has_schema, schema_digest, rows[], issues[]） | 只读（exit 0）；无 schema → has_schema=false |
| `param-diff` | `left`: object, `right`: object, `left_defaulted?`: array, `right_defaulted?`: array | `nf-param-diff/1`（same, changes[], counts, left/right_digest） | 只读（exit 0） |
| `repro-export` | `root`, `order_id`, `out_dir`, `run?`, `recipe_path?`, `spec_path?`, `graph_path?`, `inputs_path?`, `inventory_path?`, `include_inputs?`, `digest_only?`, `source_date_epoch?` | `nf-repro-bundle/1`（data/nf-repro.json + BagIt + RO-Crate；导出结果为该对象 + `bundle_dir`/`ok`/`written`） | 源运行不可打包/缺硬快照 → NF-REPRO-007/006 (1)；目标非空 → NF-REPRO-008 (3)；含本机绝对路径 → NF-REPRO-010 (3)；缺件写入 missing[] 且 state=incomplete（CLI exit 1，NF-REPRO-004） |
| `repro-verify` | `dir` | `nf-repro-verify/1`（ok/verdict, bag_valid, crate_valid, bundle_valid, bundle_id, repro_digest, state, missing[], outputs[], divergences[]） | 只读结果（op exit 0）；CLI `bundle verify` 在 ok=false 时抛首条 divergence 码（通常 NF-REPRO-001，exit 1）；路径不安全 → NF-REPRO-005 (3) |
| `repro-import` | `bundle_dir`, `root` | `nf-repro-import/1`（order/recipe/spec/run/bundle_store/files） | 包校验失败 → NF-REPRO-001 (1)；缺件 → NF-REPRO-004 (1)；目标冲突/与包重叠 → NF-REPRO-008 (3)；路径不安全 → NF-REPRO-005 (3) |
| `repro-rebuild` | `bundle_dir`, `out`, `confirm_gates?` | `nf-repro-rebuild/1`（ok/verdict/state, outputs[matched|differs|missing|extra], divergences, missing, summary, capability_registry_match, dry_run_verdict） | 输出不一致 → NF-REPRO-002 (1)；gate/干跑/预检不符 → NF-REPRO-003 (1)；能力/依赖不符 → NF-REPRO-006 (1)；缺件先于任何写盘拒绝 → NF-REPRO-004 (1)；目标与包重叠 → NF-REPRO-008 (3) |
| `assemble-explain` | `provenance`: nf-provenance/1, `fragment_id?`（无则 coverage）, `order?`, `plan?`, `run?`, `artifact?`（上下文用于 stale/digest 复算） | 有 `fragment_id` → `nf-source-card/1`；无 → `nf-explain-coverage/1`（fragments + unexplained[]） | 无源/覆盖 → NF-EXPL-004 (1)；digest 不符 → NF-EXPL-002 (1)；过期 → NF-EXPL-003 (3)；fragment 不存在 → NF-EXPL-006 (2) |
| `assemble-explain-check` | 同 `assemble-explain` 的上下文（不含 fragment_id） | `nf-explain-check/1` {ok, verdict, issues[], coverage, provenance_digest} | `verdict=fail` → exit 1（schema/digest/闭包/stale） |
| `assemble-explain-state` | `run`: nf-run/1, `plan`: nf-assembly-plan/2 | `nf-state-explanation/1`（blocked_step/gate/produced_steps/not_produced_steps） | 门停/失败状态解释；未产出片段不冒充存在 |
| `module-recall` | `need`, `pipeline`, `assets`?, `modules`? 或 `pack_root`?, `history`?, `limit`?（默认 20，上限 20） | `nf-module-recall/1`（candidates[] 带 score/signals/reason + rejected[]） | 缺 need/pipeline 或 limit 越界 → NF-E-003 (2)；模块不过 nf-module → NF-E-002 (3) |
| `plan-replace` | `old`, `new`（均 plan/2）, `edited`?, `decisions`? | `nf-plan-replace/1`（合并计划 + adopted/kept/added/removed） | 非 plan/2 → NF-ASM-008 (1)；两边都改未裁决 → exit 1 + `nf-plan-replace-conflict/1`（conflicts[]）；decisions 非 bool → NF-E-003 (2) |
| `edit-append` | `log`: [nf-edit/1], `edit`: nf-edit/1 | `nf-edit-log/1`（count/op_digest/log） | edit 不过 schema → NF-E-002 (3)；seq/prev 接不上 → NF-EDT-001 (1) |
| `edit-replay` | `doc`: nf-sdir/1, `log`: [nf-edit/1] | `nf-edit-replay/1`（doc/doc_digest/applied/log_digest） | 链或 basis 不符 → NF-EDT-001 (1)；块不存在 → NF-EDT-002 (3)；patch 未实现 → NF-EDT-003 (3) |
| `pack-resolve` | `root`: nf-pack/1, `available`?: [nf-pack/1] | `nf-pack-set-lock/1`（root/packs/set_digest） | 依赖缺失/区间无解 → NF-PCK-005 (1)；同 id+version 双树 → NF-PCK-004 (3) |
| `pack-lock-verify` | `lock`: nf-pack-set-lock/1, `available`?: [nf-pack/1] | `nf-pack-lock-verify/1`（ok/checked/set_digest） | 缺件/树不符/摘要被改 → NF-PCK-008 (1)；锁不过 schema → NF-E-002 (3) |
| `capability-list` | — | `nf-capabilities/1`（version/digest/capabilities/ops） | 注册表缺失/非法 → NF-E-002 (3) |
| `capability-registry` | — | `nf-capability-registry/1`（entries 完整契约 + registry_digest） | 只读；V6-04 统一能力注册表 |
| `capability-get` | `name` | `nf-capability-card/1` {name, entry, registry_version, registry_digest} | 未知 name → NF-E-003 (2) |
| `cap-check` | `grant`: nf-capability-grant/1, `capability` | `nf-cap-check/1`（allowed/reason/session/actor） | 未授权/被收回/只读会话 → NF-AUTH-001 (1)；未知能力 → NF-E-003 (2)；grant 不合 schema → NF-E-002 (3) |
| `pack-diff` | `old_root`, `new_root`, `projects?: [nf-project/1]` | `nf-pack-update/1` | 清单不符 → 1 |
| `pack-merge` | `update`, `base_root`, `new_root`, `overlay?`, `decisions?: {conflict_id: option}`, `out_dir` | `{applied: bool, conflicts:[...], result_tree: sha256}` | 冲突未裁决 → NF-PCK-006 (1)；摘要不符 → NF-PCK-004 (3) |
| `pack-update` | `release`, `trust_path?`, `pack_root?` + `pack-merge` 入参 | 同 `pack-merge` | 未签名/树不符/回滚 → 1 |
| `pack-release-create` | `pack_root`, `release_version`, `created_at`, `private_key`, `channel?` | `nf-pack-release/1` | 清单/树非法 → 1 |
| `pack-release-verify` | `release`, `pack_root?`, `trust_path?` | `nf-pack-release-verify/1` | 签名/树/回滚 → 1 |
| `pack-release-freeze` | `release`, `trust_path`, `created_at?`, `allow_rollback?` | `nf-trust-store/1` | 回滚/同版本换树 → 1（NF-PCK-009） |
| `overlay-apply` | `base_root`, `overlay`, `out_dir` | `{tree: sha256, base: ref}` | base 不符 → NF-PCK-002 (1) |
| `ccos-build-task` | `project`, `task_id`（调用方生成，确定性）, `created_at`（显式）, `budget`, `variables?` | `ccos-task/1` | 项目未 validated → NF-CCOS-001 (1)；含密钥形状 → NF-CCOS-003 (3) |
| `ccos-import-result` | `task`, `result` | `{status, review:{state}, issues}` | digest 不符 → NF-CCOS-002 (1)；缺人审 → NF-CCOS-004 (warn) |
| `project-validate` | `project` | `nf-validate-report/1` | 引用失配/状态非法 → 1 |
| `iade-import-text` | `home`, `name`, `text`, `id?`, `created_at?` | `{document, blocks, source}` | 空正文/重复 id → NF-IADE-001/006 |
| `iade-import-file` | `home`, `path`, `name?`, `created_at?` | 同 `iade-import-text`；支持 md/txt/json/yaml/csv/html/docx/epub/pdf（文本抽取；无文本且配置 `NF_APP_OCR_CMD` 时交外部 OCR）与 png/jpg/jpeg（必须 `NF_APP_OCR_CMD`：可执行文件路径直 exec，或 shell 命令行，路径作为最后参数） | 不支持格式/无文本且未配 OCR → NF-IADE-004 (3) |
| `iade-import-folder` | `home`, `dir`, `recursive?`, `created_at?` | `{imported, skipped, errors}`（默认仅顶层，递归需显式） | 目录不存在 → NF-IADE-005 (2) |
| `iade-list` | `home` | `{sources, documents, annotations}` | 工作区损坏 → NF-IADE-002 (3) |
| `iade-open` | `home`, `document_id` | `{document, source, blocks, annotations}` | 文档不存在 → NF-IADE-003 (3) |
| `iade-annotate` | `home`, `document_id`, `block_id`, `text`, `kind?`, `id?`, `created_at?` | `{annotation}` | 文档/块不存在 → NF-IADE-003 (3) |
| `iade-annotations` | `home`, `document_id` | `{annotations}` | 文档不存在 → NF-IADE-003 (3) |
| `iade-update-annotation` | `home`, `id`, `text?`/`kind?` | `{annotation}` | 标注不存在/字段非法 → NF-IADE-003/001 |
| `iade-delete-annotation` | `home`, `id` | `{deleted}` | 标注不存在 → NF-IADE-003 (3) |
| `iade-update-block` | `home`, `document_id`, `block_id`, `text`, `created_at?` | `{document_id, blocks}` | 块不存在 → NF-IADE-003 (3) |
| `iade-delete-document` | `home`, `document_id`, `created_at?` | `{deleted, annotations}` | 文档不存在 → NF-IADE-003 (3)；同时清 blocks/标注/未引用对象 |
| `iade-repair` | `home`, `created_at?` | `{documents, rebuilt_blocks, missing_objects, orphan_annotations}` | 只重建块缓存/报告缺失；不删除标注 |
| `iade-stats` | `home`, `created_at?` | `{documents, blocks, annotations, candidates, accepted, rejected, assets, receipts}` | 只读统计 |
| `iade-search` | `home`, `query`, `limit?`(≤1000), `offset?`, `field?`(all/title/text), `sort?`(default/title) | `{query, hits, total, limit, offset}` | 工作区损坏 → NF-IADE-002 (3) |
| `iade-backup` | `home`, `out_path`, `created_at?` | `{archive, tree, files, bytes}`（manifest=nf-backup/1） | IO/工作区缺失 → NF-IADE-005 (2) |
| `iade-restore` | `home`, `archive`, `confirm` | `{restored, tree, files}` | 非 confirm/摘要不符/路径非法 → NF-IADE-001/002 |
| `iade-sync-export` | `home`, `out_path`, `created_at?` | `{path, documents, bytes, digest}`（nf-iade-sync/1） | IO/工作区 → NF-IADE-005/002 |
| `iade-sync-import` | `home`, `path`, `conflict?`(skip/overwrite), `created_at?` | `{imported, skipped, overwritten, conflicts}` | schema/包非法 → NF-IADE-002；默认不同正文不覆盖 |
| `iade-receipt-create` | `home`, `subject_digest`(64 hex), `operation`, `actor`, `created_at?` | `{receipt, path}`（nf-iade-receipt/1，本机 Ed25519） | 字段非法 → NF-IADE-001 |
| `iade-receipt-verify` | `home`, `receipt` | `{verified, id}` | 摘要/签名不匹配 → NF-IADE-007 (3) |
| `iade-export-annotations` | `home`, `out_path`, `document_id?` | `{path, annotations, bytes}`（CSV，含 review_status） | 无标注 → NF-IADE-003 (3) |
| `iade-asset-create` | `home`, `document_id`, `out_dir`, `block_ids?`, `kind?`, `created_at?` | `{manifest, path}`（nf-iade-asset/1，本机 Ed25519） | 文档/块非法 → NF-IADE-001/003 |
| `iade-asset-verify` | `home`, `manifest_path` | `{verified, id}` | 文件/签名不符 → NF-IADE-008 (3) |
| `iade-ccos-task` | `home`, `document_id`, `out_dir`, `block_ids?`, `created_at?` | `{task, path, cache}`（nf-iade-ccos-task/1） | 文档/块非法 → NF-IADE-003/001 |
| `iade-ccos-import-result` | `home`, `path`（nf-iade-ccos-result/1） | `{imported, candidates, conflicts}` | schema/摘要/human_review 非法 → NF-IADE-002/001 |
| `iade-review-annotation` | `home`, `id`, `decision`(accept/reject), `created_at?` | `{annotation}`（带 review_status） | 标注不存在/decision 非法 → NF-IADE-003/001 |
| `iade-catalog-export` | `home`, `out_path`, `created_at?` | `{path, assets, skipped, bytes}`（nf-iade-catalog/1；逐个校验签名） | IO → NF-IADE-005/002 |
| `iade-catalog-verify` | `home`, `catalog_path` | `{verified, assets}` | schema/签名/指纹不符 → NF-IADE-009 (3) |
| `sdir-import` | `markdown` / `doc` / `docx_path` / `epub_path`, `source:{name,mime,bytes_sha?}?`, `created_at`, `title?`, `lang?` | `nf-sdir/1` | 源/摘要不符 → 1；不支持格式 → 3 |
| `layout-import` | `source:{name,mime,bytes_sha,size}`, `created_at`, `pages:[{number,width,height,words}]`, `lang?` | `nf-sdir/1`（page/bbox/fidelity） | 无词/摘要非法 → 1/3 |
| `sdir-repair` | `sdir` | `nf-sdir-repair/1` | 修复后仍非法 → 1（NF-SDIR-005） |
| `sdir-validate` | `sdir` | `nf-validate-report/1` | 结构/关系/溯源/可访问性失败 → 1 |
| `sdir-diff` | `from`, `to` | `nf-sdir-diff/1` | 输入非法 → 2 |
| `sdir-merge` | `base`, `ours`, `theirs` | `nf-sdir-merge/1` | 未裁决冲突 → 1（NF-SDIR-004） |
| `build-plan` | `sdir`, `outputs:[{path,format,profile?}]`, `plan_sha?`, `locale?`, `font_hashes?` | `nf-build-graph/1` | 输出非法 → 1；不安全路径 → 3 |
| `build-run` | `sdir`, `graph?`, `outputs?`, `out_dir` | `nf-build-result/1` | 图/缓存不符 → 1/3；IO → 2 |
| `build-incremental` | `old_graph`, `new_graph`, `out_dir?` | `nf-incremental-plan/1` | 输入非法 → 2 |
| `evidence-create` | `artifact_path`, `sdir`, `graph`, `created_at`, `private_key`, `profile?` | `nf-evidence/1` | 摘要/签名失败 → 1/3 |
| `evidence-verify` | `evidence`, `artifact_path?` | `nf-evidence-verify/1` | 摘要/签名失败 → 1 |
| `evidence-pack` | `artifact_path`, `evidence`, `out_path`, `version?` | `nf-evidence-package/1` | 摘要不符 → 1；IO → 2 |
| `evidence-verify-package` | `package_path`, `trust_path?` | `nf-evidence-verify/1` | 包/摘要/签名/冻结失败 → 1 |
| `evidence-freeze` | `package_path`, `trust_path`, `created_at?`, `allow_rollback?` | `nf-trust-store/1` | 回滚/同版本换包 → 1（NF-EVD-004） |
| `evidence-keygen` | `seed` | `nf-evidence-key/1` | 非法种子 → 3 |
| `plan-solve` | `slots`, `modules:[{id,provides,requires?,cost?,conflicts?}]`, `budget?`, `assets?` | `nf-plan-result/1` | 不可满足 → satisfiable=false + unsat_core |
| `plan-explain` | `result?` 或 solve 入参 | `nf-plan-explain/1` | 同上 |
| `reuse-index` | `projects:[{id,sdir}]` | `nf-reuse-index/1` | SDIR 非法 → 1 |
| `reuse-impact` | `index`, `changed:[hash]` | `nf-reuse-impact/1` | 参数缺失 → 2 |
| `export-profile` | `sdir`, `profile`, `formats?`, `out_dir` | `nf-build-result/1` + `profile` | 未知 profile → 1；路径/IO → 3/2 |
| `export-accessible` | `sdir`, `formats?`, `out_dir` | `nf-build-result/1` + `accessibility` | 缺 alt/表头/顺序 → 1 |
| `block-plan` | `sdir` | `nf-block-plan/1`（块 hash + 渲染摘要 + output） | SDIR 非法 → 1 |
| `block-incremental` | `sdir`, `old_blocks` | `nf-block-plan/1` + recompute/reuse/stale | 参数缺失 → 2 |
| `graph-typecheck` | `graph` | `nf-validate-report/1` | 类型/扇入错误 → 1（NF-GRF-008） |
| `schema-induce` | `docs:[sdir]`, `min_support?`, `id?`, `title?` | `nf-md-spec/1` | 归纳/校验失败 → 1 |
| `sdir-fuse` | `sources:[sdir]` | `nf-sdir-fusion/1` | 多源差异未裁决 → 1（NF-SDIR-004） |
| `template-induce` | `docs:[sdir]`, `min_support?` | `nf-template-induction/1` | 输入非法 → 1 |
| `template-migrate` | `template`, `sdir` | `nf-template-migration/1` | 迁移后校验失败 → 1 |
| `compose-run` | `out_dir`, `jobs:[{id,sdir,outputs}]` | `nf-compose-result/1` | 单 job 失败隔离，不拖垮其他 job |
| `claim-add` / `claim-verify` | `ledger?`, `claim` / `ledger`, `evidence_dir?` | `nf-claim-ledger/1` / `nf-claim-report/1` | evidence 不符 → 1 |
| `budget-check` | `budget` | `nf-budget/1` | 超限 fail → 1 |
| `migrate-plan` / `migrate-apply` | `from_schema,to_schema` / `plan,doc,created_at,confirm?` | `nf-migration/1` / `nf-migration-result/1` | 不可逆未确认 → 1 |
| `audit-append` / `audit-verify` | `audit?,at,actor,action,subject_sha256` / `audit` | `nf-audit/1` / `nf-audit-report/1` | 断链 → 1 |
| `trust-root-add/rotate/verify/revoke` | `trust,root,fingerprint?,old_id?` | `nf-trust-root/1` / `nf-trust-report/1` | 签名/吊销 → 1 |
| `report-fidelity` / `report-a11y` | `sdir` | `nf-report/1` | blocker → 1 |
| `extension-list/verify/apply` | `dir` / `manifest,strict?` | `nf-extension-list/1` / report | 非法/未签名 strict → 1 |
| `preset-list` / `preset-apply` | `presets?` / `preset,prefs?` | `nf-preset-list/1` / apply | 预设非法 → 1 |
| `sync-status` | `state?`: nf-sync-state/1, `objects[]`: `{kind,id,digest,deleted?}` | `nf-sync-status/1`（added/changed/removed + counts） | 未知 kind/digest/重复对象 → 2（NF-E-003） |
| `sync-export` | `project_id`, `device_id`, `created_at`, `base_digest?`, `state?`, `objects[]`, `tombstones[]?` | `nf-sync-bundle/1`（按 state 过滤；bundle_id/manifest_sha256 确定性） | 缺字段/未知 kind/digest → 2；无写盘 |
| `sync-merge` | `project_id`, `base[]`, `local[]`, `remote[]` | `nf-sync-merge/1`（objects + conflicts；草稿块级合并） | 未知 kind/digest/重复对象 → 2；同块冲突 exit 0 + ok=false |
| `sync-apply` | `project_id`, `base[]`, `local[]`, `remote[]`, `resolutions[]` | `nf-sync-apply/1`（objects + 未解决 conflicts + applied） | 未知 resolution/对象不存在 → 2 |
| `portable-export/import/exit` | `created_at,projects,prefs,packs,contents?,out_path?` / `zip_path?` | `nf-portable/1` | 清单/冲突 → 1 |
| `sdir-export` / `sdir-load` | `sdir` | `nf-sdir/1` JSON | 非法 → 1 |
| `order-new` | `id`, `title`, `at`, `patch?`, `actor?` | `{order, view, canonical_digest, frozen_digest}`（nf-production-order/1） | id/title/at/patch 非法 → NF-ORD-001 (1) |
| `order-edit` | `order`, `patch`, `at`, `actor?`, `expected_revision?` | 同上（新 order/view/digest） | 非 draft → NF-ORD-002 (3)；revision 冲突 → NF-ORD-004 (3) |
| `order-release` | `order`, `at`, `actor?`, `expected_revision?` | 同上（state=released，release_digest 已写） | 前置不满足 → NF-ORD-003 (1)；非 draft → NF-ORD-002 (3) |
| `order-revise` | `order`, `at`, `actor?`, `expected_revision?` | 同上（revision+1，state=draft，parent_revision=旧） | 非 released → NF-ORD-002 (3)；revision 冲突 → NF-ORD-004 (3) |
| `order-close` | `order`, `at`, `actor?`, `reason`, `expected_revision?` | 同上（state=closed） | reason 空 → NF-ORD-005 (1)；非 released → NF-ORD-002 (3) |
| `order-archive` | `order`, `at`, `actor?`, `expected_revision?` | 同上（state=archived） | 只允许 draft/closed → 否则 NF-ORD-002 (3) |
| `order-record-run` | `order`, `run_ref`: {run_id,revision,run_dir}, `at`, `actor?`, `expected_revision?` | 同上（runs 追加；view.latest_run 指最后一项） | 非 released → NF-ORD-002 (3)；revision 不符/重复 run_dir → NF-ORD-001 (1) |
| `order-check` | `order` | `{valid, state?, next_action?, latest_run?, canonical_digest?, frozen_digest?, summary?, issues?}` | 始终 exit 0（valid:false 给 issues） |
| `order-list` | `dir` | `{total, orders:[{id,title,state,revision,latest_run,next_action,updated_at,tag_count,file}], invalid:[{file,error}]}` | 只读；坏文件放 invalid；目录不存在→空 |

> 硬技术 op 是**加法**：ABI 仍为 `nf-app-core/1`，旧 op 语义不变；新消费者按 op 名探测能力。

## 4. 退出码

0 成功；1 校验失败（报告仍输出）；2 用法/IO；3 拒绝（安全/未知/超限/版本）；4 环境缺失。见 `CONTRACT.md` §4。

## 5. FFI（JSON over C ABI）

Android/Desktop 通过 JNA/cinterop 调用同一套 op：

```c
const char* nf_app_core_abi_version(void);          // 静态字符串 "nf-app-core/1"
char*       nf_app_core_call(const char* req_json); // 返回堆 JSON（响应信封 + op 字段），失败返回 NULL
void        nf_app_core_free(char* ptr);            // 释放 call 返回值
```

- `req_json` 形如 `{"op":"graph-validate","in":{...}}`；响应 = §2 信封 **+ 顶层 `op` 字段**（FFI 面回带 op 便于端壳多路复用；CLI 面不带，二者仅此一处差异）。
- `NULL` 只在 **panic 兜底** 时返回（stderr 必须留诊断）；正常错误一律走信封。
- 线程：必须可重入（不共享可变全局；`limits` 只读加载）。
- **为什么不是 UniFFI**：本机离线工具链无法获取 uniffi 依赖；APP Final §5.1 明确 Core Bridge = `UniFFI / JSON`，选 JSON-C ABI 是同一条契约的等价实现（ADR-APP-011 记录偏差与回切条件：获取到 uniffi 依赖后可在不破 ABI 的前提下加 UDL 生成绑定）。

## 6. 一致性判据

- `app/tests/test_cli_contract.py`：每个 op 的请求/响应字段与退出码逐条断言（含负例）。
- `app/tests/test_golden.py`：golden 夹具逐 op 逐字节比对（Rust 生成，Python 复核）。
- Kotlin 侧 `app/android/.../CoreBridgeTest.kt`（设备/单测）与 Desktop 同名测试：同一请求 → 同一响应字节。

## 7. `nf bundle` 子命令（V6-10 一键复现包）

> 核心 op 是 `repro-export/verify/import/rebuild`（见 §3）；该子命令是面向操作者的薄控制面（同参、同结果、同错误码）。

- `nf bundle export <po_id> --out <dir> [--root <data_root>] [--run latest|run_id|run_dir] [--recipe F --spec F --graph F --inputs F --inventory F] [--include-inputs | --digest-only] [--source-date-epoch N] [--json]`
  —— 把 released 单的**最新 completed run** 打成 BagIt 目录：`bagit.txt` / `bag-info.txt` / `manifest-sha256.txt` / `tagmanifest-sha256.txt` + `data/`（RO-Crate metadata、`nf-repro.json`、order/recipe/spec/plan/inputs/capability snapshot、run 全目录 `outputs/`）；`--out` 必须为空或不存在（绝不覆盖）。
- `nf bundle verify <bundle-dir> [--json]` —— 只读校验 BagIt 清单/标签/RO-Crate 实体闭包/`nf-repro.json` 自摘要与各快照引用；ok=false 时 exit 1 并在 `result.divergences[]` 给出 code/path/message/fix/expected/actual，`missing[]` 逐项给出 slot/reason/expected_digest/where/fix。
- `nf bundle import <bundle-dir> --root <fresh-root> [--json]` —— 校验 + 完整检查后把 order/recipe/spec/graph/inventory/run 快照与整包（`<root>/repro/<bundle_id>/`）装入全新 root；幂等，已有不同内容 → NF-REPRO-008，绝不改包。
- `nf bundle rebuild <bundle-dir> --out <fresh-root> [--confirm-gates] [--json]` —— 仅用包内 order/recipe/spec/plan/inputs/params，在全新 root 走真实 `assemble` + `assemble-run` 入口（dry-run 必须 ready；记录过 preflight/can-build digest 时重算核对；计划含 gate 步且未传 `--confirm-gates` 时在写任何重建产物之前 fail-closed：NF-REPRO-003、divergences 报 awaiting_gate、声明 outputs 逐项 missing、out 不创建；`--confirm-gates` 才是人显式确认），再按 `outputs[].compare_rule`（`exact_bytes` / `canonical_json`）逐项比对，多出/缺少/不同都失败（NF-REPRO-002）。

缺件/未知/版本不符一律 fail-closed：`missing[]` 非空 → `state=incomplete`，`export` exit 1；`verify` ok=false；`import`/`rebuild` 拒绝且不写出任何重建产物。包内路径只允许相对 POSIX，拒绝绝对路径、`..`、反斜杠、symlink/硬链接、大小写冲突与超限。
