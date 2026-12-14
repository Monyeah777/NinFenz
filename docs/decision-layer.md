# 决策层（decide）
> ⛔ 操作指令：阅读即执行——本文含可直接执行的命令与判定，勿当资料阅读。
> 最后更新：2026-12-14
> **复核（2026-12-14）**：三原语 / 门禁只许 stub / fail-closed / 应答契约 / 四条不可协商**逐项复核不变**；
> 按「去小说化」后的在盘实况重算三处计数：① 未定型字段 **65**（`protocol/type_backlog.json` 的 `count`）；
> ② 管线 advisory **1100**（`protocol/pipeline_advisory.json` 的 `total`）；
> ③ 构建回路工单候选 **1166**（`nf workloop --list` 实报 = 65 + 1100 + 派生机能缺口 1）。适配器仍为三件
> `stub` / `systemone-http` / **`openai-json`**（remote-http，非门禁、未标定）。见「§现状对照」。

## 是什么

决策层把 NF 里的**选择**（选哪些模块、走哪条管线、这一步该不该继续）写成**类型化问题**，
交给决策模型作答：机制借鉴非自回归 typed-decision 模型的三原语——
**`choice`（候选集上的概率分布 + argmax）/ `noul`（是非概率）/ `score`（有序等级的分布 + 期望值）**，
模型**不生成正文、不执行动作**。

声明真源：`protocol/decision_layer.json`（原语 / 应答契约 / 适配器 / 候选模型 / 边界）。

## 为什么（可核验的三件事）

1. **形状可核验**——问题与答案都有 schema：模型不得自造候选、不得只回自然语言；
2. **决策可审计**——每个决策带概率、适配器、模型与延迟（可回放：同输入同指纹）；
3. **失败不猜**——适配器不可用 / 超时 / 输出不合 schema → `status=abstained` + `reason`（fail-closed）。

架构纪律（`STRATEGY.md`「定内容，不定模型」）：本层是**端口**，模型在端口之外——
换模型不改协议、不改内容资产；`stub` 之外的一切适配器**不入门禁路径**。

## 怎么用

问题文件（JSON）：问题是**类型化**的，候选集由调用方给：

```json
{
  "pipeline": {"type": "choice", "instructions": "选择装配管线",
               "options": ["P02 叙事样本流", "P03 叙事样本流"]},
  "need_multilingual": {"type": "noul", "true_hints": ["中文", "多语"]},
  "risk": {"type": "score", "levels": ["低", "中", "高"]}
}
```

```bash
# 离线确定性（门禁 / CI / 演练口径，calibrated=false）
python scripts/nf.py decide --state-text "雨天走廊 叙事样本 中文" \
  --questions .rivet/scratch/decide/questions.json --adapter stub

# 面体检（声明完整 + stub 确定性 + fail-closed）
python scripts/nf.py decide --questions .rivet/scratch/decide/questions.json --dry-run

# 接本地 typed-decision 服务（Jev / Laya 系；非门禁）
python scripts/nf.py decide --adapter systemone-http \
  --endpoint http://127.0.0.1:8791/v1/systemone \
  --state <state.txt> --questions <questions.json>

# 候选模型：列 / 打印拉取命令 / 真拉取（默认只打印，不擅自下载）
python scripts/pull_decision_model.py --list
python scripts/pull_decision_model.py --candidate laya-multilingual --serve
python scripts/pull_decision_model.py --candidate laya-multilingual --run --yes
```

## 候选模型（2026-09-21 取回模型卡与配置的实证）

| 候选 | 来源 | 许可 | 规模 / 形态 | 语言 | 实证要点 | 边界 |
|---|---|---|---|---|---|---|
| `laya-typed-decisions` | `hf:convaiinnovations/laya-typed-decisions` | Apache-2.0 | ModernBERT-large · 421M · ctx 1024 | en | accuracy 0.766 / Brier 0.062 / **ECE 0.213**；四 workflow 专用 | 英文专用；作者自述 specialist，勿作静默默认；选项建议 <20 |
| `laya-multilingual` | `hf:convaiinnovations/laya-multilingual` | Apache-2.0 | mmBERT-base · 322M · ctx 1024 | **100+ 语言（含中文）** | 同族多语面 | 中文 state 应优先此变体而非英文专用 checkpoint |
| `open-jev-9b` | `hf:ZefanCai/Open-Jev-9B` | Apache-2.0 | Qwen3.5-9B 的 **LoRA 适配器 + 决策头**（非自回归） | 取决于 base | 只评调用方给的候选；`/v1/systemone` 服务口径；需 base 精确 revision `c2022362…` | 需 GPU + Open-Jev loader；`AutoPeftModel` 直调不实现该接口 |

拉取与运行状态一律以**机读真源**为准：`laya-typed-decisions` / `open-jev-9b` 为 `pulled=false`；
`laya-multilingual` 已拉取（0.63 GB）并在本机 CPU **真跑过**（2026-09-22，证据见
`results/audit/docs_audit-61-real-model-loop.md`）。**NF 不替作者决定下载数 GB 权重**：
`pull_decision_model.py` 默认只打印命令，`--run --yes` 才执行。

> 适配器三件（真源 `decision_layer.json: adapters`）：`stub`（offline-deterministic，`in_gate_path=true`，
> `calibrated=false`）/ `systemone-http`（local-http，非门禁，`calibrated=true`）/ **`openai-json`**
> （remote-http，非门禁，`calibrated=false`）。门禁判据只放行 `stub`。

## 判据（门禁 · check33 第 15 面）

1. **声明完整**：三原语齐全、适配器带 `kind/in_gate_path/calibrated/note`、候选带
   `source/license/evidence/pulled`、`boundaries` 非空；
2. **门禁只许 stub**：任何 `in_gate_path=true` 的非 stub 适配器即 FAIL（门禁必须离线确定）；
3. **stub 确定性**：同输入两次结果逐字段一致，且自称 `calibrated=false`；
4. **fail-closed**：未登记适配器 / 缺 endpoint / 请求不合规 / 输出不合 schema → `abstained` + `reason`；
5. **应答契约**：概率和 ≈1（容差 `1e-3`——真模型概率量化到 4 位小数，来源见 `protocol/decision_layer.json`
   的 `real_run.lesson`）、长度对齐候选数、`argmax` 落在候选集内、
   `meta.non_gate=true`。

## 边界（不宣称）

- **不执行动作**：决策层只给决策与概率，动作仍由人/上层流程决定；
- **不生成正文**：非自回归；内容由内容契约层（协议 + 模块 + 资产）承担；
- **概率不是证书**：`calibrated=true` 只表示模型系以 proper scoring rule 训练；
  Laya 系自述仍过自信（ECE 0.213），**用前须在你自己的留出集上复核**；
- **真跑过，但不作性能声明**：本机已跑通 `laya-multilingual`（CPU，2026-09-22，见
  `results/audit/docs_audit-61-real-model-loop.md`）；`laya-typed-decisions` 与 `open-jev-9b` 未跑
  （`pulled=false`）。推理质量属外部运行事实，**不据任何单次运行作性能声明**。

## 构建回路（让决策模型替你干活 · 2026-09-22）

**先说清能力边界**：Laya 是编码器分类模型、Open-Jev 是非自回归决策头 ——
**两者都不会写代码或正文**。所以回路的职责分工是：

```
决策模型（挑活/判风险/定能不能安全做）  →  生成式 worker（人 / Codex / 生成式模型）落笔  →  NF 门禁验收
```

待办真源是**公开声明件**（不另造队列）：`protocol/type_backlog.json`（未定型事件字段）+
`protocol/pipeline_advisory.json`（管线 advisory）。

```bash
python scripts/nf.py workloop --list --top 10        # 看候选面（决策层能挑的活）
python scripts/nf.py workloop --top 5                # 决策层挑出一项 → 打印工单
python scripts/nf.py workloop --top 5 --write         # 工单落内部档案 .rivet/private_archive/work_orders/
python scripts/nf.py workloop --close WO-xxxx --outcome landed --gate "PASS=<当次 verify 输出的 PASS 数>" --note "…"
```

工单自带：目标 / 条目 / 证据 / 落点提示 / **完成判据** / **验收命令**；决策元信息含
所选概率、风险期望、`gate_safe` 概率与适配器（`stub` 时 `calibrated=false`，只是排序信号）。

四条不可协商（写进 `protocol/decision_layer.json: workloop.non_negotiables`，门禁判）：
① 决策层不生成内容；② 工单只落内部档案（计划类产品内部消化，公开仓只收结果 + audit）；
③ 落笔方必须是 worker；④ 验收只认 `verify.sh` / `nf conformance`。

实测（本仓 2026-12-14 复核）：待办 **1166 项**（未定型字段 **65** + advisory **1100** + 派生机能缺口 **1**；
2026-09-22 首测时为 206 项 = 104 + 102）。stub 工单确定性可复现——当时样例
`WO-c9618c9f6e8a`（选择 `TB-001:beat_tick.buffered`）是**那一次**的产物；当前首项见 `nf workloop --list --top 3`。

## 现状对照（2026-12-14 · 以实跑为准）

| 面 | 本文声明 | 复核结果（读到本行时请重跑） |
|---|---|---|
| 三原语 | choice / noul / score | **不变**（`decision_layer.json: primitives` 三键） |
| 适配器 | 原只列 stub/systemone | **三件**：stub（门禁，calibrated=false）/ systemone-http（非门禁，calibrated=true）/ openai-json（非门禁，calibrated=false） |
| 候选模型 | 三件（1 已拉取 2 未拉取） | **不变**（laya-multilingual `pulled=true`，其余 false） |
| 门禁面 | check33 第 15 面 | **不变**（check33 存在；门禁只许 stub） |
| 未定型字段 | 104 | **65**（`type_backlog.count`） |
| 管线 advisory | 102 | **1100**（`pipeline_advisory.total`） |
| 工单候选 | 206 | **1166**（`nf workloop --list` 实报） |
| 常驻判据 | 未计 | `test_decision_layer` **20 例** |

> 本表只作「当时 → 现行」导航，不替代实跑。

## 复现与引用口径

```bash
python scripts/nf.py decide --questions Q.json --dry-run          # 声明完整 + stub 确定性 + fail-closed
python scripts/nf.py workloop --list --top 3                      # 候选面（实报在册总数）
python -m pytest desktop/tests/test_decision_layer.py -q          # 20 例
```

- 引用本文时：「决策层是端口，不生成正文、不执行动作；门禁只许 stub」= 长期口径。
- 计数真源：字段数看 `protocol/type_backlog.json` 的 `count`，advisory 看 `pipeline_advisory.total`，工单候选以 `workloop --list` 实报为准。
- 真跑/拉取状态以 `decision_layer.json: candidates[].pulled` 为准；本仓不替作者下载权重。
