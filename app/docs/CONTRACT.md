# NF APP 契约层（A0 · 冻结件 v1）

> ⛔ 操作指令：本件是 APP 实施（`NF-APP-Final-方案-2026-11-15.md`）的 A0 契约冻结。任何 schema / 语义 / 错误码变更**必须**先改本件 + 对应 `app/schema/*.schema.json` + 夹具，再改两处实现（Rust 参考实现 `app/core/` 与 Python 消费面 `app/cli/`），并重跑 `app/gates/run_gates.py`。
> 状态：A0 冻结（2026-11-15）。性质：结果/契约件（不是规划件）。
> 依据：APP Final §4（粒度）/§6（数据模型）/§7（FR/NFR）/§9（Pack 更新）/§10（AI 与 CCOS）/§12（安全）/§18（验收）。

## 1. 范围与术语

APP = 人的控制面（Android/桌面/平板）；CCOS = 执行面；TUI/CLI = 终端与检验。本契约层冻结**三端共享的持久化格式与核心操作语义**：

| 名称 | 文件 | 用途 |
|---|---|---|
| `nf-pack/1` | `nf-pack.json` | Pack 清单（id/version/items/hashes/requires；item.kind 含 `module`） |
| `nf-module/1` | `modules/*.json` | 装配模块声明（id/version/kind/accepts/emits/template/constraints）；摘要由 pack item 与计划 module_ref 钉住 |
| `nf-import/1` | `*.nfimport.json` | 导入识别结果（嗅探/结构抽取/映射建议） |
| `nf-doc/1` | `*.nfdoc.json` | 结构化文档（meta/sources/blocks；再装配输入） |
| `nf-capability-grant/1` | 会话授权（JSON） | 显式 granted/denied + read_only；默认拒绝，denied 压过 granted |
| `nf-pack-set-lock/1` | 版本锁（JSON） | 根 Pack + 递归依赖的 id/version/tree 集合；set_digest 只取三元组，顺序无关 |
| `nf-edit/1` | 编辑日志（JSONL 一行一条） | 块级编辑归属（actor/target/basis/patch/approval）；prev 串链，重放逐条校验 |
| `nf-run/1` | `<run_dir>/run.json` | 执行器状态机快照（status/steps/next/gate/stale；无时间戳，写盘与读取两侧自检） |
| `nf-patch/1` | `*.nfpatch.json` | 语义补丁（blockId 的 replace/insert/delete/move/set-slot） |
| `nf-protocol-pack/1` | `app/schema/nf-protocol-pack.schema.json`（schema） | 协议包（条款/字段/规则/示例/兼容/迁移） |
| `nf-pipeline-graph/1` | `*.nfg.json` | 作者管线图（节点/边/权重/参数/绑定） |
| `nf-md-spec/1` | `*.nfspec.json` | Markdown 规范（章节/槽位/约束/示例/验收/预算） |
| `nf-assembly-plan/1` | `*.nfplan.json` | 编译产物（步骤/模块/资产/权重/槽位/输出/回退） |
| `nf-validate-report/1` | `*.nfreport.json` | 校验报告（L0/L1/L2 + issue 定位 + fix） |
| `nf-template/1` | `template/nf-template.json` | 模板包（内嵌 protocol/spec 快照 + hashes） |
| `nf-pack-update/1` | `*.nfupdate.json` | base+overlay 更新计划（changes/impact/merge/conflicts） |
| `nf-overlay/1` | `overlay/nf-overlay.json` | 用户覆盖层（条款开关/参数/预设/自定义资产） |
| `nf-project/1` | `project.nfproject.json` | 项目引用集合（pack/protocol/graph/spec/assembly + 评审） |
| `nf-draft/1` | `drafts/<id>/draft.json` | 草稿正文（块/slot_ref/版本/来源）；结构真源仍是 nf-md-spec |
| `nf-recipe/1` | `recipes/*.nfrecipe.json` | 配方引用（Pack/Graph/Spec/Module/Asset）+ overrides + 输出预设 |
| `nf-suggestion/1` | 建议 JSON（运行时/本地） | AI 建议：目标草稿/块 + 结构化 patch + 理由/置信度 |
| `nf-agent-plan/1` | Agent 计划 JSON（运行时/本地） | 白箱任务计划：步骤/工具/风险/预算/能力范围 |
| `nf-agent-trace/1` | Agent 轨迹 JSON（运行时/本地） | 计划校验轨迹（step 事件 + plan_digest；v1 读取面） |
| `nf-agent-trace/2` | Agent 轨迹 JSON（运行时/本地） | 真实执行轨迹（plan_created/step_start/tool_call/tool_result/approval/error/artifact/undo） |
| `nf-tool-spec/1` | 工具声明 JSON（Pro/本地） | 组合既有 op 成工具；不写代码 |
| `nf-block-spec/1` | 块声明 JSON（Pro/本地） | 自定义块模板/导出/a11y；不覆盖内置块 |
| `nf-transform/1` | 变换声明 JSON（Pro/本地） | 文本变换；只产 `nf-suggestion/1` |
| `nf-policy/1` | 策略声明 JSON（Pro/本地） | allow/ask/deny 规则；不能提权 |
| `nf-layout-spec/1` | 布局声明 JSON（Pro/本地） | 页面/边距/字体/行高；屏幕/打印同源 |
| `nf-eval/1` | 评估集 JSON（Pro/本地） | 任务/指标/通过线；本地不联网 |
| `nf-assemble-result/1` | `result.meta.json` | 装配元数据（digest/slots/missing） |
| `nf-export-manifest/1` | `*.nfmanifest.json` | 导出清单（files/source digest） |
| `nf-backup/1` | `nf-backup.json` | 更新备份清单（本地，时间戳仅此处允许） |
| `ccos-task/1` | `*.ccos-task.json` | 交给 CCOS 的执行任务（APP 不直连 API） |
| `ccos-result/1` | `*.ccos-result.json` | CCOS 回传结果 + 证据 + 人工复核状态 |

**单点真相**：协议/模块/资产/管线**内容**的真源仍是仓库根（`01`–`07`、`03_管线库`、`04_模块库`、`05_资产库`、`protocol/`）；APP 只新增**作者态/装配态/交付态**格式，不复制内容真源。任何 APP 产物引用真源一律用「ID + digest」双钉。

## 2. 规范 JSON（nf-canonical/1）与摘要

- 编码：UTF-8，无 BOM；换行 LF；禁用浮点（需要小数用整数定点或字符串）。
- 值域：null / bool / int / str / list / object（键必须是 str）；禁 NaN/Infinity。
- 文本：`json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)` 的 UTF-8 字节（等价：键按 Unicode 码点序，紧凑分隔，最小转义 `" \\ \b \f \n \r \t` 与 `\\u00XX` 小写）。
- 摘要：`sha256(canonical_bytes)` 的 64 位小写十六进制。
- 文件项摘要：`sha256(file_bytes)`；**tree 摘要**：`sha256(canonical([{path, sha256, size}] 按 path 升序))`（不含 `nf-pack.json` 自身与签名文件）。
- 引用钉：`{id, version, digest}` 三元组；digest 缺一不可；unknown 引用 fail-closed。

**复算口径**：Rust `app/core` 为参考实现；Python `app/cli` 与 Kotlin 端必须逐字节一致（golden 夹具见 `app/fixtures/golden/`）。

## 3. 通用文件纪律

- 路径：一律 POSIX 相对路径；禁 `..`、绝对路径、盘符、UNC、NUL、保留设备名；路径字符集 = 可打印 UTF-8 去控制字符。
- 符号链接：导入/解包**拒绝** symlink/junction/硬链（fail-closed，错误码 `NF-SEC-002`）。
- 包限制（默认，写在 `app/schema/limits.json`，可被测试夹具覆盖）：单文件 ≤ 64 MiB；包解压总量 ≤ 512 MiB；条目数 ≤ 5000；单 entry 压缩比 ≤ 100:1；zip 嵌套 ≤ 1 层；JSON 深度 ≤ 64；YAML 别名展开 ≤ 1000；XML 实体禁用。
- 未知字段：schema 顶层 `additionalProperties: false`；`x-` 前缀扩展字段允许（实现必须原样保留或明确拒收，不得静默丢弃）。
- 未知 enum/格式/规则 op：**fail-closed**（exit 3，错误码 `NF-E-UNKNOWN-*`），不得降级放行。

## 4. 错误模型与退出码

| 退出码 | 含义 |
|---|---|
| 0 | 成功（`--json` 时 stdout 为单行 JSON） |
| 1 | 校验失败（报告已写出；`verdict` 为 `fail`/`warn` 由调用方按等级判定） |
| 2 | 用法/IO 错误 |
| 3 | 拒绝（策略/未知格式/超限/不支持的版本；fail-closed） |
| 4 | 环境缺失（工具/依赖不在场，如 docx/pdf 导出器） |

错误码登记表 = `app/schema/error_codes.json`（单一真源；实现与测试都从它取，不允许散落字面量）。错误码前缀：`NF-IMP-`（导入）、`NF-MAP-`（映射）、`NF-PRT-`（协议）、`NF-GRF-`（管线）、`NF-SPC-`（md spec）、`NF-ASM-`（装配）、`NF-VAL-`（校验）、`NF-EXP-`（导出）、`NF-PCK-`（Pack/更新）、`NF-SEC-`（安全）、`NF-CCOS-`（交接）。

## 5. 核心操作语义（A0–A5）

### 5.1 Pack

- `pack verify`：校验 manifest schema（L0）→ 逐 item `sha256/size` → tree digest → `requires` 解析 → 输出 `nf-validate-report/1`。
- `pack hash`：给定目录生成 `items`（按 path 升序）+ tree digest；**确定性**：同输入同字节。
- 安装/替换：只写 app 数据目录（`library/packs/<id>/<version>`），base 只读；同 id 不同 version 并存；`latest` 指针单独文件。

### 5.2 导入/嗅探/映射（A3）

- 嗅探顺序：**魔数 → MIME/扩展 → 内容特征**；置信度 = 整数百分比 0–100（**禁浮点**，canonical 只有 int），低置信（< 60）必须在 `detected.candidates` 给候选且不得自动入库。
- 首版适配器：`text`、`markdown`、`json`、`yaml`、`zip`、`nftpl`（模板包）、`nfpack`（Pack）。次版：`html`、`docx`、`pdf`、`ocr`——**未实现即 exit 3 + NF-IMP-004**，不得静默当文本。
- 结构抽取：标题（行、级别、文本）、段落数、代码块（语言、行数）、表格（列名、行数）；总量上限按 §3。
- 映射建议：标题→章节（`heading`→`section`）、段落→槽位（`paragraph`→`slot`）、代码块→示例（`code_block`→`example`）、表格→结构化（`table`→`structured`）；每条带 `confidence` + `rationale`；无法映射入 `unmapped`（素材/未分类）。
- `nf-import/1` 必须保留原文（`text` 或 `text_digest`+原文文件）与来源；**不静默覆盖**已有项目（只生成 DraftProject）。

### 5.3 协议包（A2）

- 条款渲染：`text` 中的占位符 `{{field_id}}` 用字段值替换；缺必填字段 → `NF-PRT-003`；未知占位符 → `NF-PRT-004`（fail-closed）。
- 规则求值：封闭 JSON 表达式 DSL，op 白名单：`and/or/not/eq/ne/gt/gte/lt/lte/in/matches/exists/len`；字段操作数形如 `{"field":"F-001"}`；未知 op/类型不匹配 → `NF-PRT-005`。
- 兼容：`compat.protocol_min/max` 与 `proto_version` 不符 → 拒绝（NF-PRT-006）；`migrations` 只允许声明不可执行脚本。

### 5.4 管线图（A2）

- 节点 id `N\d{2,3}`、边 id `E\d{2,3}`，全图唯一。
- 校验（L0）：节点/边引用存在；边 from/to 存在；端口在声明集合内；kind↔必填字段（module 节点必须有 `module_ref`）；权重仅 stage/module 且 0..100；`settings.required_stages` 必须被满足；图必须有 ≥1 stage、≥1 module。
- 校验（L1）：**无环**（拓扑排序失败 → NF-GRF-004）；入口/出口可达；分支节点出边 ≥2、merge 节点入边 ≥2；`mode=simple` 时禁止 branch/merge/asset 节点。
- 编译 `graph compile`：拓扑序 → `nf-assembly-plan/1` steps（`S\d{2}` 连续编号，从 01）；step 带 stage/module/weight/inputs（来自入边 `from_port`）；**step.stage = 该模块节点沿入边反向最近的 stage 节点 id**（不是下游 stage；找不到 → NF-GRF-005）；输出 plan digest = sha256(canonical(plan 去掉 digest))。

### 5.5 MD spec（A2）

- 章节 `SEC-\d{2}`、槽位 `SLT-\d{2,3}`；order 唯一且从 1 连续；slot.section 必须存在于 sections；sections.slots 与 slots.section 双向一致（NF-SPC-002）。
- 约束：`min_chars/max_chars/max_tokens` 正整数且 min ≤ max；`acceptance[].id` 唯一（`A-\d{2}`）；引用 `references[]` 必须有 digest。
- 预算：全 spec 预算 = Σ slot 预算；`nf-md-spec/1` 可选顶层 `budget.{max_total_chars,max_total_tokens}`——**给了才判**，超出 → NF-SPC-004（未给则不判总预算，不默认放行单元预算约束）。

### 5.6 装配（A2/A5）

- 输入：plan + spec + `inputs`（slot→值）；输出：Markdown + `nf-assemble-result/1` 元数据（plan/spec digest、slot 填充、缺失槽位、耗时不算（禁时间戳进产物））。
- 渲染规则（确定性）：按 section.order → section.slots 顺序；标题层级：spec 的 `heading_level`（默认 2）+ section 深度；槽位缺失：required → `NF-ASM-002`（fail），optional → 记 `missing`；代码块围栏语言取 slot.kind=code 的 `lang`。
- 阶段预览：`assemble --stage ST##` 只渲染该阶段可达 section；整篇 = 全部。
- 块级编辑：`assemble --block <section_id> --base-markdown <既有 Markdown>` 只替换该节（保留其余字节）；缺 `base_markdown` → NF-ASM-004（不猜全文）；块编辑后必须重跑 L0 校验。
- 失败回灌：渲染/校验失败必须给出 `path`（指向 plan step 或 spec slot）与 fix；不得静默跳过（NF-ASM-003）。

### 5.7 校验（A2）

- L0 结构：目标是否满足其 schema + 引用在场。
- L1 契约：spec 的 constraints/acceptance 对装配结果逐条求值；issue 路径 = `result.sections[i].slots[j]`。
- L2（可选 NF）：调用仓库协议层判据（`nf` CLI 子进程）——环境缺失 → exit 4（NF-VAL-005），不得降级当通过。
- 报告必须带 `target.digest`；同输入两次报告逐字节一致（禁时间戳）。

### 5.8 导出（A5）

- 形式：`md`、`zip`、`json`、`docx`、`skill`。`docx` = 核心直出 OOXML（WordprocessingML，确定性 zip，Unicode/CJK 可用）；`skill` = skill/MCP 脚手架包（`SKILL.md` + `mcp.json` + `README.md` + 可选 result.md/meta，`nf-mcp-scaffold/1`）。`pdf` **不内置**：用平台打印另存为 PDF（Android PrintManager / 桌面 javax.print）→ 核心 `export --format pdf` 返回 exit 4 + NF-EXP-004（OPEN，不冒充）。
- zip 确定性：entry 顺序 = path 升序；mtime 固定 1980-01-01T00:00:00Z；权限 0644/0755；不写 extra field；同名冲突拒绝（NF-EXP-003）。
- manifest（`nf-export-manifest/1`）：输出件摘要 + 来源 project/plan/spec digest；同输入同字节。

### 5.9 Pack 更新 / Overlay（A4）

- diff：base vs new（目录）→ added/removed/modified（path 升序）；impact = 受影响项目（引用该 pack 且 digest 变化）+ overlay 键；breaking = 删除或 schema 变更。
- overlay 迁移：稳定 ID（clause/field/slot/node 的 id）自动迁移；**冲突三类**：删除（本地有改动而新版删除）、重命名（同 ID 不同 path）、schema 变更（字段类型/必填变化）；冲突不静默丢，必须进 `conflicts[]` 并要求用户决定（默认 `defer`）。
- 应用：备份（`backups/<ts>/...`？——时间戳只进**本地备份指针**，不进 canonical 产物）→ 原子替换 → 复验 → 失败回滚；旧版保留。
- 同 id+version 不同 digest = 篡改/冲突 → 拒绝（NF-PCK-004）。

### 5.10 项目（A6 前置）

- `nf-project/1` 只存**引用** + 状态 + 评审；不内嵌 pack 内容（模板包除外）。引用两形：**Pack 引用** `{id,version,tree}`；**作者态文件引用** `{id,version,digest,path,sha256}`（语义身份 + 内容摘要 + 文件身份；graph/spec/assembly 三件同形——`nf-project.schema.json#/$defs/artifactRef`，禁止只给其一）。protocol 引用 = `{id,version,digest}`；overlay 引用 = `{path,sha256}`。
- 状态机：`draft → authoring → assembled → validated → exported → reviewed`；回退必须显式 `--force` 且记 history（append-only，禁时间戳进 canonical？history 允许 at 字段但只用于人读，digest 计算排除 history）。
- 评审：`review.state` ∈ none/pending/approved/rejected；approved 必须带 reviewer + note + subject digest（绑定被批对象，改一处即失效）。

### 5.11 CCOS 交接（A6）

- `ccos-task/1` 由项目生成：携带 pack/protocol/pipeline/spec digest、inputs、variables、constraints、acceptance、budget、policy、provenance；**禁**含密钥/绝对路径/本机用户名。
- `ccos-result/1` 导入：校验 task_digest 回钉 → artifacts 摘要 → evidence → 状态；`human_review.required` 恒 true（APP 人审确认）；密钥/预算/策略字段出现即拒（NF-CCOS-003）。
- 传输：文件/zip 默认；QR/本地桥可选（OPEN）。

### 5.12 0.4 执行器契约（graph/2 · plan/2）

> 来源：整合执行包 §4（0.4 P0 契约摘要）。方案原文 `规划输入/NF-0.4-方案…md` 不在仓库，
> 本节按摘要落成，**形状待作者确认**；骨架先钉死，细节改动走本文件修订。
> 语义：AI 只产出图（`provenance.author=ai`），人审节点、插闸门、确认后执行。

**graph/2（`nf-pipeline-graph/2`，schema 文件 `nf-pipeline-graph-v2.schema.json`）**

- 在 v1 结构上增 `operation` 节点：必填 `op`（白名单 = `app/nf-tools.json` 的 `ops[].name`）+ `params` 对象；`op` 未登记 → `NF-ASM-007`，缺 `op` → `NF-ASM-006`。
- `gate` 节点：`gate.prompt`（非空）+ `gate.block_on ∈ {always, fail}`；缺 `gate` 对象由核心判 `NF-ASM-006`，缺字段由 schema 判结构错（`NF-GRF-001`）。
- 图的「Pro 判据」= 图里存在 `operation` 或 `gate` 节点，**不看 mode**；v1 图行为不变。
- v2 允许没有 module 节点（至少 1 个 stage + 1 个可执行节点：module 或 operation）；权重可挂 stage/module/operation/gate。

**plan/2（`nf-assembly-plan/2`，schema 文件 `nf-assembly-plan-v2.schema.json`）**

- 每 step 显式 `executor ∈ {module, operation, gate}`；operation/gate step 可无 `module`。
- step 增 `inputs_digest`（64 hex，`canonical(inputs+outputs+params)` 摘要）、`produces`（输出端口列表）、`effects[]`（`{kind: none|fs_write, target?}`，operation 的 kind 取工具清单 `side_effect`）、`gate`（gate step 必带）。
- 顶层增 `provenance`：`graph_digest`（图 canonical 摘要）、`parent_digest`（首版为 `""`）、`revision`（≥0）、`author ∈ {ai, human}`。
- 修订产新文件 `*.nfplan.rN.json`，**不覆盖**旧版（文件层规则，W3 执行器落实）。
- 未登记 executor / 缺 provenance → `NF-ASM-008`。

**错误码（本批新增，登记于 `app/schema/error_codes.json`）**

| 码 | 触发 |
|---|---|
| `NF-ASM-006` | graph/2 结构不合法（operation 缺 op、gate 缺 prompt/block_on） |
| `NF-ASM-007` | operation 的 op 不在工具清单白名单 |
| `NF-ASM-008` | plan/2 结构不合法（executor 缺失/未登记、provenance 不全） |
| `NF-ASM-009` | gate 未取得人显式确认（`confirm_gate` 不得由端壳自动置真） |
| `NF-ASM-011` | 上游产物过期（stale），下游不得沿用 |

**边界**：运行期（检查点目录/续跑/回滚/dry-run）属 plan/2 的消费侧，见 W3；本节只钉数据结构与错误语义。

### 5.13 0.4 执行器（run/resume/rollback/inspect）

- 只接受 `nf-assembly-plan/2`（v1 无 executor，不可执行）；非 /2 → `NF-ASM-008`。
- `granularity{module,paragraph,slot}`：module 默认 true；paragraph/slot 为预留层，置 true 时执行器 fail-closed（`NF-ASM-013`，exit 3），不静默忽略。
- 检查点目录：`run.json`（`nf-run/1`，schema 文件 `app/schema/nf-run-state.schema.json`）、`plan.json`（计划原文，
  canonical）、`.journal`、每步 `Sxx/artifact.json`（gate 步为 `Sxx/gate.json`）。**每执行完一步立即落检查点**——
  进程被杀后 resume 只依赖盘上状态。
- 状态自检：四个 op 在**写盘前**与**读盘后**都按 `nf-run-state` 校验；不过 → `NF-E-002` (3)。手工改坏 `run.json`
  （改 `status`、删 `executor`）在 inspect/resume 就会被拒，不会滑到产物面。
- 计划形状：`pipeline{id,version,digest}` 与每步 `id/node/executor` 在**入口**校验，不合规 → `NF-ASM-008` (1)；
  非法计划不进入状态文件（两种错的修法不同，错误码不混）。
- `run.json` 字段：`run_id`（plan_digest 前 16 位）、`plan_digest`、`pipeline`、`mode`、`status`
  （`stopped|awaiting_gate|completed`）、`steps[]`（id/node/executor/status/inputs_digest/artifact/artifact_digest；
  step `status` 只有 `pending|done`）、`next`、`gate`、`stale`。无时间戳、无绝对路径，键序固定（canonical）。
  要记时间必须升版 `nf-run-state/2` 并在实例里声明 `x-digest-exclude`，不许在原地加字段。
- `.journal` **由状态派生**（不是追加日志）：回滚后重写即一致，杜绝「删了产物、日志还留着」的脏态。
- `mode`：`step`（跑一步）/`until`（跑到 `until` 步）/`all`（跑到 gate 或结束）。V6-02 起旧 `dry_run`
  模式已删除（不再返回看起来已完成的 `nf-run/1`）；零写盘预报走 `assemble-dry-run`（`nf-dry-run/1`）。
- gate 步不执行：`status=awaiting_gate`，`next` 指向 gate 步；`assemble-resume` 必须显式
  `confirm_gate=true`（`NF-ASM-009`），确认后写 `Sxx/gate.json`（`{confirmed:true, by:"human"}`）。
  端壳/脚本都不得自动置真。
- 计划变更后 resume：逐 step 比对 `inputs_digest`，首个不等步及其下游标 stale 并报
  `NF-ASM-011`；`recompute=true` 才删产物重算。
- 回滚：`assemble-rollback {run_dir, to?}` 按步逆序删产物、重置状态与 journal；`to` 缺省 = 全部回滚。
  验收口径：回滚后目录与该步检查点**逐字节一致**（测试 `ops_run::rollback_restores_checkpoint_bytes`）。
- 上限：`app/schema/limits.json` 的 `run.max_steps`（当前 2000）；step.id 为 `^S[0-9]{2,4}$`（S 加 2–4 位数字，最多 9999 步）；slot id 为 `^SLT-[0-9]{2,5}$`（容纳 10,000 槽预算）。
- `nf-run/1` 可选 `preflight_digest`：`order run --from-dry-run <digest>` 通过校验后写入，
  只是那次 run 携带的预报身份，不是第二份预报；不带则字段不出现（run.json 旧形状逐字节不变）。
- 边界（W3 内不做）：真实模块装配/导出仍由 `assemble`/`export` 承担；本执行器先钉**状态机与可复算工件**，
  内容执行面在后续版本接入。

### 5.13.1 V6-02 装配干跑（`assemble-dry-run` / `dry-run-compare` / `nf-dry-run/1`）

- `assemble-dry-run {order, plan}` 是纯函数：`nf-production-order/1` × `nf-assembly-plan/2` → `nf-dry-run/1`，
  不读文件、不写盘、不拿锁。`verdict=ready|blocked`；blocked ⇔ `blocking[]` 非空（一次性列全）。
- `plan_digest` = `canonical(plan)` 的 sha256（与 run.json 同口径，不是 plan 自报的 digest 字段）。
- `slots[]` 按 plan.slots 顺序一槽一条：`bound`（同名 order.input 且 digest 非 null）/`pending`
  （同名输入 digest 为 null → NF-DRY-002）/`ambiguous`（多个同名输入 → NF-DRY-003，不悄悄取第一个）/
  `candidate`（无输入绑定但有候选来源）/`missing`（无绑定无候选，两者都是 NF-DRY-001）。
  候选顺序固定：order.input 下标升序 → plan.asset（key 同名）→ plan.step（outputs/produces 含槽名）。
  已绑定的 source 不进 candidates（它是 source，不是「还有谁」的候选）；pending/ambiguous/无输入时才把 order.input 列进 candidates。
  v1 不读输入文件（`order stale` 才是文件级检查），所以 `stale/unverifiable` 枚举保留但不由本 op 产生；
  非 file 的已绑定输入会给 `NF-DRY-W02`（unverifiable）warning。
- `steps[]` 按 plan 步顺序一对一：`decision=would_run|would_gate`（与 run 共用 `run::decision_for`/
  `is_gate`/`plan_steps`），没有 `status=done`；`would_artifact_digest` 与 run 的 `artifact_digest` 用同一个
  `artifact_for` 投影（gate 为 null）。**干跑不是成功保证**：非 gate 步各带 `NF-DRY-W01` warning。
- `dry_run_digest` = 除该字段外整个对象的 canonical sha256；`order_ref` = {order_id, revision,
  canonical_digest}，改 order/plan/输入 digest 都会换 digest。`order run --from-dry-run <digest>` 必须与
  当前 order+plan 重算出的 digest 相同且 verdict=ready，否则 NF-DRY-004 / NF-DRY-005（旧预报不能授权新执行）。
- `dry-run-compare {dry_run, run}` → `nf-dry-run-compare/1 {match, divergences[]}`：比 plan_digest、
  步骤顺序/executor、gate 位置/定义、已完成步的 artifact_digest、order_ref、preflight_digest。
- 计划不合法 → `NF-DRY-006` (1) 带 JSON Pointer（fail-closed，不返回半份结果）；
  `assemble-run` 的 `mode=dry_run` 已删除（同口径只留一个干跑）。
- 缺口闭合（2026-12-15 二轮）：`step.id` 位宽 `S` + 2–4 位、`slot.id` `SLT-` + 2–5 位；`limits.run.max_steps` 200→2000；
  graph-compile 的 99 步上限→9999；Android `STEP_ID` 同步。1,000 步 plan 与 10,000 槽 plan 现为合法输入（见 §10 S5）。

### 5.13.2 V6-03 装配解释（`nf-provenance/1` / `nf-source-card/1`）

- `assemble with_provenance=true`（需 `order`: nf-production-order/1）在写 out_dir 之前构建 `nf-provenance/1`：fragments 用 UTF-16 锚（start/end/quote/prefix/suffix/text_digest），entities/activities/agents/edges/gaps；`provenance_digest` = 省略该字段的 canonical sha256。无源（槽没有 step outputs/produces 声明）→ NF-EXPL-001 exit 1 且 out_dir 不落半份产物；out_dir 同时写 provenance.json。
- 实体：order/plan/recipe（Plan）、inputs（slot→digest）、assets、modules、gate（digest=canonical(gate)）、variables（step params + order parameters）；每 step 一个 activity（used 含 slot:/asset:/variable:/parameter:/gate:/module:/order/recipe；hadPlan；wasAttributedTo agent:module:*）；fragment wasGeneratedBy activity、wasDerivedFrom slot input。已绑定的 source 不进 candidates（那是 V6-02 的槽位预测词汇；V6-03 用 graph 的 used）。
- `assemble-explain {provenance, fragment_id?, order?, plan?, run?, artifact?}`：有 fragment_id → `nf-source-card/1`（anchor/slots/module/assets/variables/transforms/gate/links/gaps/provenance_digest）；无 → `nf-explain-coverage/1`（fragments/unexplained[]）。上下文 stale → NF-EXPL-003 (3)；digest 不符 → NF-EXPL-002 (1)；fragment 不存在 → NF-EXPL-006 (2)。
- `assemble-explain-check {provenance, order?, plan?, run?, artifact?}` → `nf-explain-check/1 {ok, verdict, issues, coverage}`：独立复算 schema/digest/text_digest/引用闭包/覆盖/上下文 stale；失败 verdict=fail ~ (CLI explain-check 按 issue code 抛错)。
- `assemble-explain-state {run, plan}` → `nf-state-explanation/1`（blocked_step/gate/produced_steps/not_produced_steps；未产出片段不冒充存在）。
- `order run --spec <nf-md-spec> --inputs <{slot:text}>`：构建时渲染 markdown+meta+provenance → run_dir/result.md,result.meta.json,provenance.json；`order explain [--run latest|<run_id>] --fragment|--list|--state`；`order explain-check`。MCP `nf_order action=explain` 同一 core 结果。
- 设计偏差：方案提议的 `NF-EXP-*` 错误码已被 export 占用 → 解释用 `NF-EXPL-001..008` + `NF-EXPL-W01`；`order explain` 读路径只做廉价形状/上下文校验（单卡 p95 ≤200ms 预算），整图 schema+digest+闭包复算由 `assemble-explain-check` 负责。

### 5.13.3 V6-05 可满足性预检（`order-can-build` / `nf-can-build/1` / `nf-can-build-inventory/1`）

- `order-can-build {order, plan, inventory?, max_nodes?}` 是只读纯函数：`nf-production-order/1` × `nf-assembly-plan/2` × `nf-can-build-inventory/1` 快照 → `nf-can-build/1`。不读盘、不写盘、不拿锁、不建 run；verdict 是答案不是错误（exit 0）。
- 三 verdict：`can_build` ⇔ witness 非 null 且 blockers 空；`cannot_build` ⇔ 有 blockers（+ unsat_core/reasons）；`unknown` ⇔ 没穷尽（hit_limit）或缺 inventory —— unknown 绝不当 true，也不发 unsat_core。
- `requirements[]`（每类有 id/kind/path/text/status/evidence）：`slot`（已装模块 provides）、`input`（digest 非 null）、`module`（plan.modules 的 id@version 已装）、`asset`（plan.assets.key 已装）、`gate`（order.gates.id 已装）、`recipe`（order.recipe 的 id+version 已装且 digest 相符）、`target`（至少一个 required target）、`budget`（inventory.budget 存在时）。path 是以 `$` 为根的 JSON Pointer，落在 `{order, plan, inventory}` 合成根上可复验（`$.plan.slots[i]` / `$.order.inputs[i]` / `$.inventory.budget` …）。
- `blockers[]` 按需求顺序一次性列全：`{id:blk:N, kind, path, message, reason, reason_code, requirements[], fix_options[] | fix_note}`。`fix_options[].action` ∈ install_pack / install_module / install_asset / install_gate / install_recipe / use_alternative / bind_input / add_gate / add_target / bind_recipe / raise_budget / change_version；target 必须指向 inventory/candidates 里的真实 id（或 order 字段 pointer）；凭空编不出就 `fix_options:[]` + `fix_note`。
- `witness = {selection[id@version], fills{slot→id@version}, cost, covered_requirements, witness_digest}`：存在性见证，不是运行方案；`witness_digest` = 除该字段外的 canonical sha256。`can_build_digest` = 除该字段外整个报告的 canonical sha256（无时间/随机/locale/绝对路径）。
- `search = {engine:"plan-solve", nodes, limit, hit_limit, timed_out, exhausted}`：有界 DFS（槽→已装模块的 provides，requires（模块 id / asset:key）闭包，conflicts 对称，cost ≤ budget）；节点触顶 → hit_limit=true、verdict=unknown，unsat_core 为空。解不出来且耗尽 → 对「槽位需求 + budget」做删除式收缩得 `unsat_core`（≤40 条件时收缩；不声称数学最小）。
- inventory 快照 `nf-can-build-inventory/1`：已装 packs/modules/assets/gates/recipes 一栏；可选 `budget`；可选 `candidates`（未装但可装，只用于 fix_options，绝不当已装）。不给 inventory → inventory_digest=canonical(null) 的 sha256，依赖 inventory 的 requirements 为 unknown、verdict=unknown。
- CLI：`order can-build <id> --plan <plan> [--inventory <file>] [--max-nodes N] [--json]`（inventory 缺省 `<root>/inventory.json`）；`order dry-run ... --from-can-build <digest>` 与 `order run ... --from-can-build <digest>` 重算预检并比对 digest，过期/不符 → NF-CAN-004（verdict 非 can_build → NF-CAN-005）；`order run --require-can-build` 无 digest 也必须 verdict=can_build（否则 NF-CAN-006）。run 状态可选记录 `can_build_digest`。
- MCP `nf_order action=can_build` 与 CLI/Studio 读同一个 `nf-can-build/1` 与同一个 `can_build_digest`。错误码：NF-CAN-001..007 + NF-CAN-W01；schema：`nf-can-build.schema.json` / `nf-can-build-inventory.schema.json`。
- `plan-solve` 的 hit_limit 已修：节点触顶且无解 → `verdict:"unknown"`, `satisfiable:null`, `hit_limit:true`, `unsat_core:[]`（不再是 satisfiable:false）；正常 unsat 带 `search_exhausted:true`。
- 与 V6-02 的关系：can-build 回答「有没有方案」，dry-run 回答「给定方案逐步会不会被挡」；can_build 不等于 dry-run ready，更不等于 run 成功。

### 5.13.4 V6-06 从目标倒推生产单（`order-from-goal` / `nf-order-proposal/1`）

- `order-from-goal {sample?, sample_name?, spec?, form?, format?, profile?, candidates?, title?}` 是只读纯函数：markdown 目标样张 + / 或 nf-md-spec/1 → `nf-order-proposal/1`（draft/ephemeral）；不写 store、不建单。sample 与 spec 都缺 → NF-GOAL-002 (1)；spec 不过 nf-md-spec/1 → NF-GOAL-001 (1)；结果自检不过 → NF-GOAL-003 (3)。
- `source = {kind: target_sample|delivery_spec, uri: sample_name, digest: canonical(sample text 归一化 CRLF→LF), form, spec_digest}`；`proposal_digest` = 除该字段外 canonical sha256；同 sample+spec 两次同一结果（无时间/随机/locale/绝对路径）。改 sample/spec → digest 变。
- requirements[]：观测（样张的 H 标题计数/逐个标题/字符行数，origin=observed，evidence kind=quote|measure）+ 声明（spec 的 sections/slots/acceptance/constraints/budget，origin=declared，evidence kind=spec_pointer）。每条有 id/statement/kind/origin/path/evidence/status/verification；初始 status=proposed。没有 evidence 的 requirement 只能 unknown（proposal-edit 里删掉 evidence 会自动降 unknown）。
- slots[] 来自 spec.slots（need=required/optional, why 指向 section+slot, origin=declared）；inputs_needed[] 每个 spec slot 一条 {slot,kind:text,hint,source:declared,digest:null,why,required}；**uri/digest 不编造**，缺必填 digest → gap missing_input。无 spec 时只给样张观测（slots 空），gap missing_input，不伪造槽位。
- candidate_paths[]：来自请求 `candidates[]` 与 spec.references 的 pipeline 引用；{kind,id,version?,digest?,fit:high|medium|low,why,missing[],selected}。fit 按 form/format 匹配（高）/未声明（中）/不匹配（低）；可 `select_path` 选一条（最多一条 selected）；未选 → order.recipe=null；选中的 recipe 路径 → order.recipe{id,version,digest}。
- gaps[]：id/kind/path/message/fix；kind ∈ missing_input|missing_recipe|ambiguous|conflict|malformed|unknown。样张 vs spec 的标题数量/文本不一致 → conflict；重名标题 → ambiguous；建单时未解决的 conflict/ambiguous/malformed/unknown 阻断（NF-GOAL-007），需 edit remove_gap 或重新分析。
- 编辑：`order-proposal-edit {proposal, edits[]}`（纯函数）→ 新 proposal + 重算 digest。op ∈ accept/reject/reopen/set_requirement/set_evidence/set_input/set_slot/select_path/remove_gap/confirm_all/set_goal/set_target。无 evidence 不能 confirmed → NF-GOAL-005；非法 edit → NF-GOAL-006；digest 不符 → NF-GOAL-004 (3)。
- 建单：`order-from-proposal {proposal, id, at, actor?, title?, sample?, spec?}` → `{order, view, canonical_digest, frozen_digest, proposal_digest}`（nf-production-order/1 draft）。要求所有 requirement 为 confirmed/rejected 且至少 1 confirmed（否则 NF-GOAL-005），无未解决 conflict/ambiguous/malformed/unknown gap（否则 NF-GOAL-007）；给了 sample/spec 则比对 source.digest/spec_digest，不一致 → NF-GOAL-004 (3)。只写 draft（state=draft, runs=[], release_digest=null, recipe=null 或选中 recipe）；inputs 的 uri/digest 保持 null；目标由 target 写 targets[]；history 追加 from_proposal（detail 含 proposal_digest）；**不 release、不 run**。
- CLI：`order from-goal --sample <md> [--spec <json>] [--candidates <json>] [--out <file>] [--json]`；`order proposal-edit <proposal.json> [--edits <json>] [--accept/--reject id]… [--confirm-all] [--select-path N] [--out <file>]`；`order from-proposal <proposal.json> [--id po_…] [--title …] [--sample <md>] [--spec <json>] [--plan <plan>] [--inventory <inv>]`（--plan 时附带可选 can-build + dry-run 对照 `preflight`，仅参考、不授权 run）。
- MCP：`nf_order action=from_goal`（sample + spec → 同一 proposal/digest）；写 draft 走独立写工具 `nf_order_from_proposal`（fs_write，ingress 同意闸，只建 draft，与 CLI 同 result）。
- 错误码：NF-GOAL-001..007 + NF-GOAL-W01；schema：`nf-order-proposal.schema.json`。`order-proposal-check` 返回 `nf-order-proposal-check/1 {ok, issues[], digest_ok, status, buildable, build_blockers[]}`（只读报告）。

### 5.13.5 V6-07 对象地址（`nf-object-address/1` / `nf-address-result/1` / `nf-address-alias/1`）

- canonical 语法：`nf://{kind}/{id}[@{pin}][/{subkind}/{subid}]`；kind ∈ order/document/module/asset；子路径 order→slot|run，document→block；pin：order→revision（正整数）、module→version、asset/document→digest(64hex)；无 query/fragment/尾斜线/空段。
- 规范化：scheme/kind 小写；id 段 RFC3986 percent-encoding（unreserved 保持；其余 %XX 大写）；%XX 解码后过安全检验：非空、≤256 字符、不为 . / ..、不以 / 开头、无反斜杠/盘符/控制字符、段内不得 . 或 ..；总长 ≤2048。同一逻辑地址的不同 encoding 变体解析为同一 canonical；非法 → NF-ADDR-001。
- `address-parse {address}` → nf-object-address/1（uri canonical/kind/id/pin/subpath）；非法 → NF-ADDR-001 (1)。
- `address-resolve {address, store?}` → nf-address-result/1：{address, state, kind, id, pin, object, successor, message, fix, code}。state 六态 resolved|moved|missing|retired|forbidden|invalid。只读纯函数：store 是调用方给的读时快照（orders/revisions/runs/documents/modules/assets/aliases/forbidden）。
- store 快照：orders[{id,revision,title,state,canonical_digest,slots[]}]、revisions[…]、runs[{order_id,revision,run_key,run_id,run_dir,plan_digest,canonical_digest}]、documents[{id,digest,title,blocks[{id,digest}]}]、modules[{id,version,digest}]、assets[{id,digest}]、aliases[]、forbidden[]。CLI 从 data_root 构：orders/*.json、orders/revisions/<id>/rN.json、runs/**/run.json；可选 address-store.json 提供 documents/modules/assets/forbidden；address-aliases.json 为别名表。
- 语义：unpinned order 取当前 head 并在 object.revision 标注；@revision 只在 revisions 快照/同修订存在时 resolved；不存在→invalid NF-ADDR-003，绝不回退 head；archived→retired NF-ADDR-006；缺 id / slot 不在 slots / run 不在该修订 / block 不在文档 → missing NF-ADDR-002。run 地址 = 修订下的 run_key（run_dir 尾段）；同一 plan 两次 run（run_id 相同）用 run_key 区分。asset 可按 id 或 64hex digest 查。module 无 pin 取最高版本。
- alias：`address-alias-add {aliases, alias:{from,to,reason,at,by}, store?}` 纯函数返回 nf-address-alias-table/1；只增不删，不允许覆盖已有 from、成环、kind 不一致；提供 store 时 to 必须可解析；非法 → NF-ADDR-004 (1)。解析 old → state=moved + successor（并附 object），旧地址永久保留。
- forbidden：store.forbidden 里的 canonical 地址 → state=forbidden NF-ADDR-005（object=null，不泄露存在性）；地址不含凭据，受保护对象仍走 capability/consent。
- `address-index {store}` → nf-address-index/1 {count,digest,addresses[]}（排序去重的全量可寻址地址）。
- provenance：V6-03 source-card links[] 在原有 kind/id/doc/ref 之外附加 address（order→nf://order/<id>@<rev>；input→…/slot/<slot>；module→nf://module/<id>@<ver>；asset→nf://asset/<key>），兼容旧字段。
- CLI：`nf_app address resolve <nf_uri> [--json]`；`nf_app address alias-add --from <uri> --to <uri> [--reason --at --by]`；`nf_app address index`；`--root` 同 order。CLI 错误信封 error 增可选 address（order 相关错误自动填 nf://order/<order_id>）。
- MCP：`nf_address_resolve {address}` 只读工具，与 CLI 同一 result。
- Studio：OrderDetailPage 显示对象地址 + 复制地址；OrdersPage 地址框按地址打开（resolved→OrderDetailPage；moved→successor；missing/invalid→可读 message/fix）。UI smoke 机检。
- perf：100,000 地址 index 421.6 ms（≤2s）；单地址 resolve p95 1.276 ms（≤20ms）；失败 0.006 ms（≤5ms）。

### 5.13.6 V6-08 做法卡（`nf-recipe-card/1`）

- 派生视图：`recipe-card {recipe, spec?, graph?, runs?, example?, example_results?, owner?, now?, expected_source_digest?}` → `nf-recipe-card/1`（只读；不写 store、不跑）。缺证据 → gaps + status。
- 字段：schema/card_id(rcpt_<16hex>)/source_digest/card_digest/recipe_ref{id,version,digest}/title/form/purpose/purpose_from/when_to_use/not_for/inputs[]/outputs[]/constraints[]/gates[]/steps[]/example{name,input,input_digest,expected_output_digest,last_result,run_ref}/cost_hint{basis,note}/signals{window,as_of,runs,latency{p50_ms,p95_ms},traffic{runs},errors{failed,total,rate_ppm,by_code},saturation{basis,value}}/owner{team,contact}/when_to_stop[]/source_versions[]/gaps[]{code,message,path,fix}/status/runnable/as_of。
- 来源映射：inputs←spec.slots（slot/name/required/kind/description/example/from）；constraints←spec.constraints + spec.slots[].constraints + spec.acceptance；gates←graph.nodes[kind=gate].gate{prompt,block_on}（step=node id）；steps←其余 graph 节点；outputs←recipe.output_presets；source_versions←recipe.refs（pack/protocol/graph/spec/modules/assets）；purpose←spec.title。无证据 → unknown / [] / null，不编造。
- digest：`source_digest = digest_value({"recipe": recipe_digest, "sources": source_versions})`（recipe_digest = digest_value(recipe)）（refs digest=已解析文档 canonical digest；源变即变）；`card_digest = digest_value(card 去 card_id/card_digest)`；`card_id = rcpt_ + card_digest[:16]`。所有数值只用整数（latency ms、rate_ppm），保证 canonical digest 可复算。
- example：`example.last_result ∈ verified|failed|unverified`；verified 需 `example_results` 有 name+input_digest 匹配、ok=true 且 output_digest==expected_output_digest（64hex）；否则 failed（NF-CARD-004）或 unverified（NF-CARD-005）。无 example 时可由 spec.slots[].examples 派生 input（name=spec-examples，仍 unverified）。
- signals：窗口 last_20_runs（取 runs 尾部 20）；latency p50/p95 = 最近 20 个 duration_ms 的最近秩 percentile（整数 ms）；traffic.runs = n；errors = failed/total/rate_ppm(整数百万分率)/by_code；saturation basis=none value=null；无样本 → runs 0、latency/rate_ppm null、cost_hint.basis=unknown（note=no_data，不写估算秒数）；有样本 → cost_hint.basis=measured + p50/p95 note。
- status/runnable：`stale`（给了 expected_source_digest 且 ≠ 当前 source_digest，NF-CARD-006）> `blocked`（有 NF-CARD-002/003/004/005/007）> `ready`；runnable == (status==ready)。未 verified 的卡绝不 ready。
- 错误码：NF-CARD-001 结果 schema 自检失败 (3)；002 ref 未解析；003 ref 不一致/digest stale；004 example failed；005 example unverified；006 card stale；007 无 output_presets；008 CLI/Studio 找不到 recipe（结果里是 gaps，exit 0；自检失败 3）。
- CLI：`nf_app recipe card <recipe.json|id> [--spec F --graph F --runs F --example F --example-results F --owner F --now T --expected-source-digest D --root R --json]`（只读派生；按 id 时从 <root>/recipes/*.json 找）；`nf_app recipe start <recipe.json|id> [--spec F --title T --order-id ID --at T --actor A]` =「跑这个」正门：调 order-new 建 draft（带 recipe ref/targets/inputs digest=null），不 release、不 run。
- MCP：`nf_recipe_card {recipe, spec?, graph?, runs?, example?, example_results?, owner?, now?, expected_source_digest?}` 只读工具（STRUCTURED_FIELDS 白名单），与 CLI 同一 core 结果/同一 card_digest。
- Studio：RecipePage 选中 recipe → RecipeCardService.CardForRecipe（spec 从 <datahome>/specs、graph 从 <datahome>/graphs 按 id 解析；example 证据可选 <datahome>/recipe-examples/<recipe_id>.json{example,example_results}）→ 卡详情文本（status/card_digest/purpose/inputs/gates/example/signals/gaps）；「跑这个」按钮仅 status=ready 可点 → StartDraft 建 draft → OrderDetailPage。

### 5.14 召回与排序 v0（`module-recall`，C1/C2）

- 输入：`need`（需求文本）+ `pipeline` + `assets[]`；模块来源二选一——内联 `modules[]`（`nf-module/1`）
  或 `pack_root` 下的 `modules/*.json`；`history[]` 可选（`{module, uses, wins, recent_rank?}`）。
- 硬过滤：`accepts.pipelines`（`*` 通配）与 `accepts.assets`（`*` 通配）；不合者进 `rejected[]`
  并给一行理由，**不静默丢弃**。
- 排序信号只有四项，全部可解释：`context`（需求词元命中；ASCII 词 + 汉字二元组）、`freq`（同管线用过几次）、
  `success`（成功占比）、`recency`（最近排序）。权重来自 `protocol/ranker_weights.json`（编译期内嵌，
  和必须为 1000，否则 `NF-E-002` (3)），版本与摘要进结果。
- 分数是 **0–1000 的整数**（定点，禁浮点——canonical 本来就禁浮点）；并列按模块 id 升序，输入顺序不影响结果。
- **缺信号要报**：没有 `history` 时 `signals_missing` 列出 `freq/success/recency`，候选的 `signals` 只含
  `context`。不拿 0 冒充「跑过但没成功」——这两件事在排序里必须能分开。
- `limit` 默认 20、上限 20；越界 `NF-E-003` (2)。候选模块不过 `nf-module/1` → `NF-E-002` (3)（不跳过坏模块）。
- 计划侧：`graph-compile` 接受 `ranker_version`（`^ranker-v[0-9]+$`，仅 v2），写进
  `plan.settings.ranker_version` 并纳入计划摘要；同一 ranker 版本才能复算出同一份候选顺序。

### 5.15 替换与三方合并（`plan-replace`，C3 后端切片）

- 输入：`old`（用户手上那份 plan/2）、`new`（替换模块后重新编译的 plan/2）、`edited[]`（人改过的步 id）、
  `decisions{step: bool}`（`true`=采用重编译结果、`false`=保留人工改动）。
- 三条规则：**下层未改 → 跟随**；**人改过且重编译没动它 → 保留**；**两边都改 → 不静默取一边**：
  返回 exit 1 + `nf-plan-replace-conflict/1`（`conflicts[]` 是步骤 id 列表、`plan` 是保留人工改动的预览），
  调用方拿结构去问人，再用 `decisions{step: bool}` 重调；不从错误文案里抠 id。
- 输出 `nf-plan-replace/1`：合并后的 plan（重算 digest、过 plan/2 自检）+ 台账
  `adopted/kept/added/removed/resolved` + 前后摘要。
- 与执行器联动：`step.inputs_digest` 覆盖 `inputs/outputs/params/**executor/module**`——换模块必须让该步及其下游变
  stale（`NF-ASM-011`），否则「换了模块但产物没变」会被静默放过。`assemble-resume` 的 `recompute=true` 只从首个
  stale 步往下跑，上游产物逐字节不变。
- 边界：合并只管计划结构与步归属，不管内容执行；`nf-edit/1` 的块级归属在阶段 D。

### 5.16 编辑归属（`nf-edit/1`，D1）

- 一条编辑记录：`actor{kind,id,session}`、`target{doc,block,layer}`、`basis{digest,ops}`、`patch{kind,value}`、
  `approval{required,by,at}`；`seq` 0 起，`prev` 串成链（`prev` = 上一条的 `entry_digest`）。
- `edit-append {log, edit}`：校验 schema → `seq` 必须是追加位置 → `prev` 必须等于上一条摘要；不符即
  `NF-EDT-001`。返回新日志与 `op_digest`（`prev` 与 `approval.at` 不入摘要）。
- `edit-replay {doc, log}`：按 `seq` 排序后逐条校验**链**与 **basis**（`basis.digest` 必须等于当时的文档摘要），
  再应用补丁、按 sdir 口径重算块 hash 与祖先 hash。任何一处对不上 → `NF-EDT-001`，不静默修补。
- 补丁只作用于 `nf-sdir/1`：`replace`/`insert`/`delete`/`move`；`set-slot` 明确未实现（`NF-EDT-003`）。
  `insert` 必须能定归属——新块自动继承锚点块的 `source_id`/`input_hashes`，并补一条
  `accessibility`（`reading_order` 取现有最大值 +1）；锚点无溯源则 `NF-EDT-002`。
  `delete` 同时清掉该块在 `provenance`/`accessibility`/`relations` 里的引用，避免留下悬空引用。
- `target.doc` 必须等于 `basis.digest`：一条编辑只能基于**它改的那份文档**（`NF-EDT-001`）。
- `approval.required=true` 时 `by` 不得为空；`actor.kind=ai` 时 `by` 也不能是操作者自己——AI 不得自签（`NF-EDT-001`）。
- 不做三态合并 UI；冲突裁决留给 `plan-replace` 的 `decisions`。

### 5.17 版本锁（`nf-pack-set-lock/1`，D2）

- `pack-resolve {root, available[]}`：从根 Pack 出发递归解析 `requires[]`（`{id,min,max}` 语义版本区间），
  区间内取**最高**版本；依赖缺失或找不到满足区间的版本 → `NF-PCK-005` (1)；
  同一 id+version 出现不同 tree → `NF-PCK-004` (3)（叠包/冲突不能静默取一个）。
- 集合按 id 升序，`set_digest` 只对 `[{id,version,tree}]` 取 canonical 摘要——**同契约的同一组 Pack，
  不管可用列表顺序、安装路径怎么变，摘要恒定**；这就是「可复现装配」的锚。
- `pack-lock-verify {lock, available[]}`：逐条比对锁与现场 Pack；缺件、树不符、或 `set_digest` 与
  `packs` 内容不一致（锁被改过）→ `NF-PCK-008` (1)，不做「尽量装配」。
- `assemble` 带 `lock`（+ `available[]`）时**先过锁再装配**：锁不符即 `NF-PCK-008`，不做「尽量装配」；
  不带 `lock` 时行为不变（兼容旧调用）。

### 5.18 会话能力授权（`nf-capability-grant/1`，D3）

- 能力注册表 = `protocol/capabilities.json`（op → 能力名）。**只给会落盘/改状态的 op 发能力**；
  读 op 不在表里，也不需要授权。`capability-list` 把注册表与版本/摘要一起吐出来，便于对账。
- 会话授权 `nf-capability-grant/1`：`granted[]` / `denied[]`（支持 `*`）/ `read_only`（布尔）。
  判定顺序固定：**read_only 先拦写** → **denied 压过 granted** → granted（含 `*`）→ 其余一律拒绝。
- `cap-check {grant, capability}`：放行返回 `nf-cap-check/1`（含 reason / session / actor / 注册表版本与摘要）；
  拒绝 → `NF-AUTH-001` (1)，消息里必须区分「未授予」与「被显式收回」——这两种错的处理方式不同。
  未知能力 → `NF-E-003` (2)（拼错不该被当成「已授权」）。
- 能力表与工具清单不许漂移：`app/tests/test_capabilities_map.py` 断言「每个 fs_write op 都有能力」且
  「能力表里没有只读 op」。
- 边界：MCP 面仍只读；`cap-check` 是判定原语，具体入口（MCP/CLI/App）的接线与授权持久化在下一步。

### 5.19 草稿（`nf-draft/1`，0.5 投影）

- `draft-create`：从 `text` 或显式 `blocks` 生成草稿；不写盘。空 `text`+空 `blocks` → exit 2（`NF-E-003`）。
- 草稿只承载正文：`blocks[].text`、`slot_ref`、`source_refs`、`origin`、`versions`、`digest`；**不承载 sections/slots 定义**。
- 章节/槽位/约束的真源仍是 `nf-md-spec/1`；改章节/槽位走 spec op，不写草稿结构字段。
- 装配时 `blocks[].text` 作为 slot value（`slot_ref` 对应 Spec）；无 `slot_ref` 的自由块走 fallback，不静默丢弃。
- Project 不新增字段；Draft 带 `project_id`，本地 `drafts/index.json` 做映射，索引可重建（ADR-APP-012）。

### 5.20 配方（`nf-recipe/1`，0.5 门面）

- 配方只存 `refs`（Pack/Protocol/Graph/Spec/Module/Asset）+ `overrides` + `output_presets` + `style_id`；**不复制结构/正文**。
- `recipe-compile` 编译为 `nf-assembly-plan/2`；结构仍来自 Graph/Spec，模块仍来自 Pack。
- 配方可作为 Pack item（`kind: recipe`，`recipes/*.nfrecipe.json`）分发；本地覆盖存 overlay，不改 base Pack。
- 旧客户端遇 `kind: recipe` fail-closed（`NF-PCK-001`）并给升级指引，不静默忽略（ADR-APP-013）。

### 5.21 建议（`nf-suggestion/1`，0.5 建议面）

- AI 只产出 `nf-suggestion/1`；`suggestion-apply` 是唯一落盘路径，patch 确定性应用。
- `target.draft_id` 必须与当前草稿一致；`target.block_ids` 至少 1 个；`confidence` 0–100。
- `patch.op ∈ {replace, insert, delete}`；块不存在/删到空 → exit 2；schema 非法 → exit 3。
- `draft-diff` 只读：输出 `nf-draft-diff/1`（added/removed/changed/moved），不写盘。

### 5.22 V6-10 一键复现包（`nf-repro-bundle/1` / `nf-repro-verify/1` / `nf-repro-rebuild/1` / `nf-repro-import/1`）

- 形状：BagIt 1.0 目录（`bagit.txt` / `bag-info.txt` / `manifest-sha256.txt` / `tagmanifest-sha256.txt`）+ `data/` payload + `data/ro-crate-metadata.json`（RO-Crate 1.2 JSON-LD：Root Dataset / File / CreateAction / SoftwareApplication / license / conformsTo，所有 `@id` 可解析）+ `data/nf-repro.json`。payload 含 order/recipe/spec/graph(可选)/inventory(可选)/plan/run 快照、inputs（或 missing 声明）、capability snapshot、`outputs/` 全文件；BagIt 目录是 canonical 形态（zip 派生后置）。
- 确定性：`source_date_epoch` 显式优先、否则取记录中的 logical 时间（`order.updated_at`，绝不取本机 mtime/时钟）；路径按码点排序、mtime 归一、写入 LF；`bundle_id = rb_ + sha256(canonical(source_date_epoch + order_ref + recipe_ref + parameters_digest + plan_digest + outputs[]))[:16]`；`repro_digest = sha256(canonical(nf-repro.json 去掉 bundle_id/repro_digest/source_date_epoch))`（不包含时间）；同源同 epoch 两次打包逐字节一致，移动源 root 不改变包字节；生成物不含本机绝对路径（快照 uri/path 为绝对 → NF-REPRO-010）。
- 单快照：`order_ref{order_id,revision,canonical_digest,frozen_digest}`、`recipe_ref{id,version,digest}`（canonical digest 必须等于 `order.recipe.digest`）、`parameters_effective/parameters_digest`（V6-09：有 schema 走 effective + 默认值，`parameter_schema_digest` 随包）、`source_versions[]`（pack/spec/graph/modules/assets 的 id/version/digest 依赖锁快照）、`plan_digest`（plan canonical digest，与 run.json 同口径）、`run_ref{run_id,revision,run_dir}` + `run_status`、`provenance_digest`、`capability_snapshot{registry_digest,registry_version,tool_versions,snapshot_path,snapshot_sha256}`（完整 `nf-capability-registry/1` 一并入包）。
- 导出前置（v1）：只打 released 单的**最新 completed run**，且该 run 必须由 `order run --spec --inputs` 生成（有 result.md/result.meta.json/provenance.json）；run_dir 来自 `<root>/runs/...` 且不能越出 root。pre-run order 由最终 order 去掉末条 run 与末条 `run_recorded` history 还原，并要求其 digest/frozen digest 与 provenance.order_ref 相符（重建时 assemble 用的是它，才能逐字节复现 provenance.json）。
- `nf-repro.json`: `state=complete|incomplete`（`missing[]` 非空 ⇔ incomplete）；`inputs[]` 每项 `{slot,kind,digest,included,path,bytes,uri?,why?}`，included=false 必须对应 `missing[]` 一项（kind/slot/reason/expected_digest/digest/where/fix 齐全）；`outputs[]` 是全文件列表 `{path(包内 outputs/…),sha256,bytes,mediaType,compare_rule∈exact_bytes|canonical_json}`，run 目录每个文件都在内（含 run.json/plan.json/Sxx/artifact.json/.journal/result.md/provenance.json）；`rebuild{command,deterministic:"SOURCE_DATE_EPOCH",expected,compare_rules}`。
- BagIt：`manifest-sha256.txt` 逐行 `<64hex>  data/<rel>`，精确覆盖 `data/` 每个 payload 文件（多/少都无效）；`tagmanifest-sha256.txt` 覆盖除自身外全部根 tag 文件；`bag-info.txt` 必带 Source-Organization / NF-Order-Id / NF-Revision / NF-Bundle-Id / NF-Repro-Digest / Source-Date-Epoch 并与 nf-repro 对账。`verify` 逐文件核对 payload/tag 摘要并报 path/expected/actual sha256/size；任何一字节改动、删除、清单改动、RO-Crate 实体悬空/摘要不符、nf-repro 自摘要或引用不符 → ok=false（CLI exit 1）。
- 缺件：export 把可解析输入（`--inputs` 文本或 `<root>/<uri>` 文件；digest 必须逐字节相符）/依赖闭包（inventory 可选核对；未锁 digest 的 asset/module → `dependency_unpinned`；run 记录过 `can_build_digest` 但包内无 inventory → `inventory_not_included`）**一次列全**写入 `missing[]`；有缺件时仍写出诚实声明的 incomplete 包但 export exit 1（NF-REPRO-004），verify ok=false，import/rebuild 拒绝；rebuild 在写任何重建产物前返回（不建 out 目录）。v1 assemble 只接受文本输入，二进制输入记 `binary_input_not_supported` 缺件。
- 重建：`repro-rebuild {bundle_dir,out,confirm_gates?}` 先在全新 root 安装快照（同 import），再：核对能力注册表 digest == 包内快照（不符 → NF-REPRO-006）；由最终 order 反推 pre-run order 并核对 provenance.order_ref；`assemble-dry-run` 必须 ready，记录过 `preflight_digest` 时必须一致（否则 NF-REPRO-003）；记录过 `can_build_digest` 时用包内 inventory 重算 `order-can-build` 并核对（不符/缺 inventory → NF-REPRO-003）；走真实 `assemble`（with_spans/with_provenance/order=pre-run order）+ `assemble-run mode=all`（带源记录的 preflight/can_build digest）；计划含 gate 步且未传 `--confirm-gates` → 在写任何重建产物之前 fail-closed（NF-REPRO-003，divergences 报 awaiting_gate、声明 outputs 逐项 missing、out 不创建），只有 `--confirm-gates` 显式确认后才 `assemble-resume confirm_gate=true`（不跳过 gate）；用真实 `order-record-run` 还原最终 order 快照（digest 必须等于 order_ref.canonical_digest）。
- 比较：重建 run 目录逐文件对 `outputs[]`：`exact_bytes` 比 sha256+bytes，`canonical_json` 比 canonical JSON 摘要；逐项 `matched|differs|missing`，重建中多出的未声明文件记 `extra` 且失败；任何不一致 → ok=false、CLI NF-REPRO-002 exit 1，`divergences[]` 给 path/expected/actual/fix；不产“近似成功”。`nf-repro-rebuild/1` 含 outputs[]/summary{total,matched,differs,missing,extra}/capability_registry_match/dry_run_verdict。
- 安全：文件夹包只收普通文件与相对 POSIX 路径；walk 拒绝绝对路径/`..`/反斜杠/symlink/硬链接/设备/大小写冲突/超限（NF-REPRO-005 exit 3）；manifest 行严格 `<64hex>  <path>` 且必须 `data/` 前缀；import/rebuild 的 root 与包目录互不包含（NF-REPRO-008）；目标已存在且不同 → 冲突拒绝，绝不覆盖；重建只读包与原 root，只写全新 root。不执行包内任何命令；rebuild 入口固定为上述白名单核心 op。
- 三面：CLI `nf bundle export/verify/import/rebuild` 薄封装 `repro-*` 核心 op；MCP 只读 `nf_repro_verify {dir}` 返回同一 `nf-repro-verify/1`（ok=false 是结果不是假 pass），写/重建由 registry 生成的 `repro-export/import/rebuild` 工具走 capability（export/import/run）+ ingress consent；Studio OrderDetailPage 的「制作复现包 / 校验复现包 / 导入后重建」调同样 `repro-*` op，显示 bundle_id/repro_digest/state/missing fix/outputs 比对/divergences。
- 错误码：NF-REPRO-001 校验失败 (1)；002 重建输出 differs/missing/extra (1)；003 gate/干跑/预检阻断 (1)；004 缺件 incomplete (1)；005 路径不安全/超限 (3)；006 依赖/快照/能力不符 (1)；007 源运行不可打包 (1)；008 目标冲突/非空/与包重叠 (3)；009 参数校验失败或 schema stale (1)；010 本机绝对路径泄漏 (3)；011 结果自检失败 (3)。

## 6. 安全纪律（A0 冻结）

- 解析：zip slip / zip bomb / symlink / YAML bomb / XML entity / JSON depth / 大小上限——默认全拒并给 NF-SEC 错误码；负例进 `app/tests/test_security_negative.py`。
- WebView（若 UI 用）：JS 关闭、文件访问关闭、无网络、CSP；WebView 只用于**本地只读预览**。
- 组件：Android `exported=false` 默认；深链/intent 参数校验；FileProvider 路径限定；分享只读 URI + 临时缓存清理。
- 隐私：本地处理、无遥测、无账号；诊断只落本地；密钥只在 CCOS；分享前预览 + 脱敏（绝对路径/用户名/邮箱模式）。
- 供应链：APP 依赖不引入网络拉取脚本；构建隔离（check41 口径）；依赖版本钉死并留 LOCK。

## 7. 确定性（NFR-DET）

- 所有 canonical 产物（pack/import/protocol/graph/spec/plan/report/export/update/task/result）**禁时间戳、禁随机、禁绝对路径、禁环境信息**；同输入两次运行逐字节一致。
- 唯一例外：`nf-project/1.history[].at` 与 `ccos-*/provenance.*_at` 是人读字段；计算 digest 时按各 schema 的 `digest_exclude` 声明剔除（schema 内 `x-digest-exclude` 注解，实现必须遵守）。
- 排序一律按码点升序（path/键/id 列表），不使用 locale 排序。

## 8. 兼容与版本

- 每个 schema 的 `schema` 常量即版本（`nf-xxx/1`）；破坏性变更 = 新版本号 + migration 声明；未知版本 fail-closed（NF-E-VERSION）。
- `compat` 块（pack/protocol/template）声明 `min_app_version`；APP 启动检查不满足即拒绝加载并给升级指引。

## 9. 与仓库既有格式的边界

| 既有 | APP 侧 | 关系 |
|---|---|---|
| `protocol/production/assembly.schema.json`（nf-assembly/1） | `nf-assembly-plan/1` | **不同物**：前者是仓库生产平面计划（pipeline P## + 模块字符串），后者是 APP 作者图编译产物（节点/权重/槽位）。桥接 = `graph compile` 输出 + 仓库适配器（A2 后续），不互改 |
| `protocol/schema/pipeline.schema.json`（P## 声明） | `nf-pipeline-graph/1` | 同上：声明 vs 作者图 |
| `protocol/production/spec.schema.json`（nf-spec/1） | `nf-md-spec/1` | 前者是引用三元组（kind/ref/digest），后者是 MD 章节/槽位/预算；APP 的 references 字段引用前者 |
| `protocol/*.json` 真源 | Pack 内容 | APP 不复制；只按 ID+digest 引用 |

## 10. 验收钩子

- schema 正/反样例：`app/fixtures/schema/{valid,invalid}/`；每个 schema ≥1 正 ≥2 反（反例必须指定期望错误码）。
- golden：`app/fixtures/golden/<op>/`（input + expected）. 由 Rust 参考实现生成、Python 消费面复核；`--bless` 只允许在人工确认后使用。
- 门禁：`python app/gates/run_gates.py` → `app/results/GATES.json` + `app/results/SELF_AUDIT.json`（S0–S15）。
