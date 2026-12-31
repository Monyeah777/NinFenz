---
id: AUD-0013
title: 真模型接入构建回路并落定两项——laya-multilingual 本地跑通（CPU）· 判据按实测修正 · 两项类型缺口闭环
date: 2026-09-22
scope: 作者指令「执行」（承接「让这些模型替我干活，来构建 NF」）——真拉取 laya-multilingual、写 NF 口径本地服务、用真模型驱动回路挑活并落笔两项、按实测修正概率判据；本件只对可复现的本地运行事实建档
verdict: pass
auditor: 本轮执行者
subjects:
  - scripts/serve_decision_model.py:bbb36dff0e3816c2253150b7de6ab619877c3c78269a644c4c966083df15afee
  - desktop/src/core/decision_layer.py:841a556f2719165b32e858d591a78f7e5233c099c3fea864e6188b52223ed733
  - desktop/src/core/purity_scan.py:8cc7b51c240760eddbd8094085f379e972d8773942bde152c68e566b25d695a7
  - protocol/decision_layer.json:9330d4057f07647d67f15daa6f37c84913834b7eed65f4e360bf5c7c413e5e06
  - community/通用核心基础包/modules/M94_通用节拍桥.md:5c4f1b41d851000503a075e653c293eaef231e09675af5e02ef8b5062c139c41
  - docs/decision-layer.md:8c9b1f860f0af2e6d794d7ddf50a857c56b243dfd6780e1a3d1e406fe6bc26f9
  - desktop/tests/test_decision_layer.py:91e6fb67f0d8cbd6bd03ca021492f7fe4e657628d6cdb208b300e758d9b1bba4

---
> 重审（2026-12-31）：CI 门禁收口：风格/导入整理后重绑（2026-12-31）

> 重审（2026-12-14）：U-017 收尾 R5：子代理修复与 ruff/导入修复落定后重绑

> 重审（2026-12-14）：U-019：trust CRLF 归一 + 并发基线/报告刷新

> 重审（2026-12-13）：去叙事样本包：文档与门禁脚本改动后机械重绑

> 重审（2026-11-28）：0.3.7-preview.1 直装发布：合并 origin/main 后对象字节变化，机械重绑

> 重审（2026-11-15）：NF-Final WP-51 收尾：crosscheck.py unlink 为 temp 夹具删除，登记 purity SINK_ALLOW（含理由）；派生面重算

> 重审（2026-11-13）：决策层文档顶尖化（修三处计数陈旧 101/1142/1244 + 补 openai-json 适配器 / 三原语三候选活绑定 / 现状对照 / 复现）+ 契约判据 test_decision_layer_doc_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-11-08）：快照锁 + sink 登记（lock 自清）

> 重审（2026-11-08）：纯度：numpy/PIL 软导入登记

> 重审（2026-11-07）：载体层：WebP/MP4/PDF 附加块 + PNG 像素水印；Pillow 软依赖登记

> 重审（2026-11-06）：快照门禁清理进纯度放行表（临时目录自清）

> 重审（2026-10-29）：恢复分支全量验证：接线 meta-cockpit 公共模块、清理零引用、修复 ReDoS/CLI 闸门/公开文档路径后重绑；既有结论不变

> 重审（2026-10-23）：Rust 快线加速收口：新增常驻 worker / PyO3 原语 / Rayon 解析并行与 code_metrics 接线；被审判据语义未变，digest 随实现同步

> 重审（2026-10-22）：S1：scratch GC 只删 nf-<12hex> + 根标记（重冻）

> 重审（2026-10-19）：CRLF 归一后派生面重算：被审承重件 digest 校准，审计结论未变

> 重审（2026-10-18）：P3：缓存脚本去掉删除面（保 Rust 快线 purity 口径一致）

> 重审（2026-10-18）：P3：判定缓存 + 分层档位（sink 登记）

> 重审（2026-10-15）：门禁提速批：测试面进程内化（check12 热点）+ 新增 gate_engine/gate_labels 单进程门禁引擎 + 派生基线重冻；被审对象字节已变，按本仓 rebind 流程重绑 digest


> 重审（2026-10-14 · 核心文档改名/路径迁移）：被审对象随本波改名或引用替换而变，subjects 依「重审并更新 digest」机械重绑；本轮不主张新的语义审计。

> 重审（2026-10-11 · §15 审计修复波）：被审对象随修复波改动，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（作者裁定 A）：修复波本身带判据与全量测试证据（doctor 17/17、四棘轮与基线相等、分块全量测试除本项外全绿），非新的语义审计。

> 签收位：本件**未填 `accepted_by`/`accepted_at`**——验收签收属作者动作，执行者不自签。
> subjects = 本波承重件八件（服务 shim / 决策端口 / 纯度登记 / 决策层声明 / 两个被落笔的模块 / 对外文档 / 单测）。
> **口径**：subjects 不含派生物（回执 / 生成物等由 check31/check33/check35 自证）。

> **重审（2026-12-13）**：受审对象（轻混组合包模块）随叙事样本包退役而移除，本审计仅存档剩余对象。

## 一、真模型接入（可复现步骤与实测数字）

| 步 | 事实 |
|---|---|
| 装运行时 | `python -m pip install laya` → **laya 0.3.5**（依赖 torch 2.14.0 / transformers 5.17.0 / huggingface_hub 1.32.0；装到用户级 site-packages） |
| 拉权重 | `snapshot_download('convaiinnovations/laya-multilingual', local_dir='.rivet/scratch/models/laya-multilingual')` → **0.63 GB**（`.rivet/` 内，`.gitignore` 已加 `checkpoints/`、`*.safetensors`、`*.gguf` 防误提交） |
| 起服务 | 新增 `scripts/serve_decision_model.py`：**NF 口径 shim**（stdlib HTTP；`laya` 为**软依赖**并登记进 `purity_scan.SOFT_IMPORTS`）；把 NF 的 `choice.options` → Laya `criteria` 字典、`score.levels` → `criteria` 列表、`noul` → 仅 instructions；返回概率归一 + `confidence` + `usage` |
| 首跑（真值） | 604 input tokens；`next_item` p=0.6067（选中 `TB-001`）· `risk` 期望 1.29 · **`gate_safe` noul=0.9857**，CPU 单次预测 ~数秒（加载 ~25s） |

## 二、判据按实测修正（真模型第一次就撞上自家门禁）

真模型回传的概率**四舍五入到 4 位**（和 = 0.9999），被 NF 原来的 `|Σp−1| ≤ 1e-6` 判据判为不合规 →
`abstained`。这不是模型的错，是**判据没考虑真值量的量化**：

| 处置 | 内容 |
|---|---|
| 容差 | `PROB_TOL` **1e-6 → 1e-3**（4 位小数的量化误差上界），注释里写明实证来源与日期 |
| 归一化 | 适配器侧 `normalize_probs()` 先归一再入档，并把**原始概率和**记进 `meta.raw_prob_sums`（**判据放松、证据不放松**） |
| 附带上报 | `meta.confidence`（模型自报置信度）与 `meta.usage`（token 用量）随决策一起留档 |

## 三、真模型驱动的两轮落笔（决策 → 落笔 → 验收 → 收口）

| 轮 | 决策（真模型/stub） | 落笔（worker） | 结果 |
|---|---|---|---|
| 1 | stub `WO-c9618c9f6e8a` → `TB-001:beat_tick.buffered` | M94 补机读事件契约（`origin=string` / `buffered=boolean`） | 载荷覆盖 **42.9%→44.0%**；backlog **104→102**；io_types 35.4%→41.7% |
| 2 | **真模型 `WO-870f096918d6`** → `TB-003:campus_anonymous_gift.source_package`（p=0.275 · risk 期望 **2.15** · risk_probs [0.032, 0.785, 0.183] · **gate_safe=0.9852**） | M92 补机读事件契约（`item`/`source_package`/`origin` 定型为 string；`qty`/`quality`/`tick` 透传数值） | 载荷覆盖 **44.0%→45.6%**；backlog **102→99**；io_types **41.7%→43.1%** |

两轮的门禁反应一致且被遵守：`module-signature` 报边界漂移 → **显式重冻结**（48 模块），旧审计摘要重绑；
`bash verify.sh` 最终 **PASS=61 · WARN=0 · FAIL=0**，`nf conformance` **27/27**，unittest **981 例全绿**。
收口件：`.rivet/private_archive/work_orders/WO-*.close.json`（两份，均 landed · PASS=61 · 27/27）。

## 四、声明面同步（状态不许含糊）

`protocol/decision_layer.json: candidates[laya-multilingual]` 置 `pulled: true` 并附 `local`
（怎么拉 / 体积 / 运行时 / 由谁服务 / 真跑记录含 tokens、选中项、置信度与那条判据教训）；
门禁同步加判据：**`pulled` 必须为布尔，且 `pulled=true` 必须自带 `local.how/runtime/served_by`**
（拉取是显式动作，状态要可追溯）——原有的"候选默认未拉取"测试随之升级为"已拉取须带本地证据 +
至少保留未拉取候选（拉取按模型逐个授权）"。

## 五、遗留与不宣称

1. **只在 CPU、单机、单模型上跑通**：本轮验证 `laya-multilingual`（322M）在 CPU 上可用；
   未测 `laya-typed-decisions`（英文专用）与 `open-jev-9b`（需 GPU + 专属 loader），二者仍 `pulled=false`。
2. **不做质量宣称**：模型给的是**选择与概率**，其校准性按模型卡自述仍偏自信（ECE 0.213 那个检查点；
   本轮用的多语 checkpoint 未做校准复核）——用前须在自有留出集上复核，本件不作效果声明。
3. **服务是本地开发件**：`serve_decision_model.py` 只监听回环、不入门禁路径；关掉进程即回到 stub 口径
   （回路与门禁都不依赖它）。
4. **决策仍不等于落笔**：两轮的实际改动都由 worker（本轮执行者）完成；模型只提供排序与概率。
