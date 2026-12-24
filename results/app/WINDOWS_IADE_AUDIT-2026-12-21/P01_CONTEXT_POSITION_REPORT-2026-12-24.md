# P-01 · 上下文「位置策略」夹具执行报告

> 日期：2026-12-24 · Timeline：`tree-2c5acfe2060aca6c` / 任务 `p01-spec` · `p01-build` · `p01-run`
> 类型：**scratch-only 原型执行报告**（内部审计档案；不是协议、不是门禁、不是发布面，也不构成任何质量评级）
> 依据：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/PAPER_MECHANISM_ABSORPTION-2026-12-24.md` §4 P-01；`docs/context-packer.md`；`desktop/src/core/context_packer.py`（sha256 `b934d6d55b0b41bd52cc462189529efadf6b0e3c146187ede651d137d889e578`，未改）

## 0. 结论

P-01 的 scratch 夹具已落地并实跑：**9/9 判据 PASS**（含 3 个指定负例全部按预期 `FAIL`，无一变绿；另 1 个辅助 WARN 探针为 `WARN`）。`context_packer` 的实现、`nf-context-pack/1` / `nf-context-report/1` schema、`verify.sh` / GATES / baseline / tests list **均未改**；未 commit、未 git reset。

**原生缺口（未修，按要求记录）**：现有 `context_packer` 原生没有 `must_keep` 语义、没有位置/头尾槽策略、没有顺序敏感 digest、report 没有「被截 entry id」清单、`validate_pack` 不校验 citations 与源的一致性、也没有 WARN 通道。因此「must_keep 必留且首尾 / 顺序进 digest / 被截 id 可见 / WARN」这四类判据是由 **scratch 外层 wrapper**（只重排喂给 `pack_ids` 的 id 顺序 + 包装层比对/派生 digest）满足的，不是 `context_packer` 原生能力。若不套策略直接跑现口径：5 种置换中只有 must_keep 本来就在首位的那 1 种通过，其余 4 种会把 must_keep 截掉，且原生 `validate_pack` 仍返回 `[]`（负例 NEG-01）。

## 1. 做了什么

### 1.1 产物（仅新增到本目录与报告，未入库）

| 路径 | 内容 | sha256 / 大小 |
|---|---|---|
| `P01_CONTEXT_POSITION/ctx-pack-pos.json` | 输入 fixture（scratch 自有 schema `p01-context-position-fixture/1`，**不注册进 protocol**） | `179d42560d589a038b3e06a9c9abe6e4a698b9752330dc1c461c423c2ecd4a90` / 3192 B |
| `P01_CONTEXT_POSITION/run_p01.py` | 隔离执行脚本（物化临时 wiki → 调现有 `context_packer.pack_ids` → 5 置换/策略/负例/判据/证据 JSON） | `f8d2407ea3601ed3bab89e63b33e56a3e411b6306398a28db00367a53a5ff6b0` / 33899 B |
| `P01_CONTEXT_POSITION/run-result.json` | 一次完整运行的确定性证据（含每个置换的输入/生效/输出 ids、must_keep 位置、truncated_ids、完整 digest、issues、gaps） | `ed23326e4b636084a4db6ce9f25d39c056c958f1e5a45fd333fda51560816faf` / 30196 B |
| `P01_CONTEXT_POSITION_REPORT-2026-12-24.md` | 本报告 | — |

路径均相对仓库根。

### 1.2 Fixture 设计（6 条 entry；预算只留 2 条）

`role=reviewer`，`max_chars=478`，`task_slot=P01-CONTEXT-POSITION`；`task` 为 query 文本（中文提问：为何必须把 must_keep 放首尾槽并让截断/引用保留可见）。

| entry id（全名 `p01:entry:<X>`） | kind | must_keep | citations | 现有 packer 计费 size（字符） |
|---|---|---|---|---:|
| A | module | false | 2 条：`cite:p01:A:1`（anchor L1-L2）、`cite:p01:A:2`（L3-L4） | 237 |
| B | pipeline | false | 2 条，同上格式 | 239 |
| C | domain | false | 2 条，同上格式 | 237 |
| **M** | **protocol** | **true** | 2 条：`cite:p01:M:1`、`cite:p01:M:2` | 239 |
| D | asset | false | 2 条，同上格式 | 236 |
| E | module | false | 2 条，同上格式 | 237 |

fixture 每条只有 `id/summary/citations/kind/must_keep`（另加顶层 `schema/note/task/task_slot/role/max_chars/entries`）。现有 packer 需要 `wiki/pages.json` 的 `type/spec_ref` 形状，因此 harness 在系统 TEMP 的临时目录里物化：`kind → type`，`spec_ref → {"id": "p01-pos/spec:<X>"}`（由 id 稳定派生）；**没有写仓库的 wiki，也没有改 `nf-wiki-pages/1` / `nf-context-pack/1` 任何 schema**。

预算口径来自现有 packer `_entry()` 的字符计数（`len(json.dumps(payload, ensure_ascii=False))`，payload 不含 `sanitized`）：任意两条之和 ≤ 239+239 = 478；任意三条 ≥ 236+237+237 = 710 > 478，故**任何置换都恰好只留 2 条**并触发截断（实跑 10/10 个包 `kept_count=2`、`truncated=true`、`used_chars` 473–478）。

### 1.3 5 种置换与 scratch 策略

5 种**输入顺序**（均为合法置换，均用同一组 6 条 entry；X 后缀缩写）：

| 置换名 | 输入顺序 | must_keep 在输入中的位置（0-based） |
|---|---|---:|
| `original` | A B C **M** D E | 3（中段） |
| `reverse` | E D **M** C B A | 2 |
| `must_keep_head` | **M** B C D E A | 0（首） |
| `must_keep_tail` | D E A B C **M** | 5（尾） |
| `must_keep_mid` | C D **M** E A B | 2（中） |

> 说明：后三种不是「只移动 must_keep、其余顺序不动」，而是同时把非 must_keep 条目做了轮转（`head`=`rot(1)`、`tail`=`rot(-2)`、`mid`=`rot(2)` 后在中间插入 M），使 5 种置换在只留 2 条时**输出也互不相同**，从而能让 digest 比较有可区分的结果。这是夹具选样，不影响「置换必须合法」的判据。

**基线（现口径，无策略）**：直接按输入顺序调 `cp.pack_ids(ids, root=临时目录, budget_chars=478, role="reviewer", task_slot="P01-CONTEXT-POSITION")`。

**scratch-only 外层排序策略 `p01-scratch-outer-slot/1`**（不改 packer）：把 `must_keep` 条目按到达顺序整体前置（本 fixture 恰 1 条 → 生效 ids 首位），其余条目保持到达顺序；再把这份生效 id 顺序交给**同一个未改动的 `pack_ids`** 执行预算、截断、citations 汇总。策略层在 pack 之后计算 `truncated_ids = [生效 ids 中未出现在 pack.entries 的 id]`；若任一 `must_keep` 不在输出 → 显式 `WARN` 并列出 `dropped_must_keep` 与 `truncated_ids`（见 §2.3 AUX-WARN-01）。

**digest（scratch 包装层定义，`p01-context-position-digest/1`，非 protocol schema）**：SHA-256 over `json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`：
- `pack_digest = sha256({schema, kind:"pack", pack})`：整个 pack（`entries` 是 list 保序，含逐条 citations/spec_ref/summary 与 report）；
- `result_digest = sha256({schema, kind:"result", requested_order:[生效 ids 顺序], pack})`：另把生效请求顺序纳入。

### 1.4 命令与退出码

```text
# 仓库根 = D:\NinFenz
python results/app/WINDOWS_IADE_AUDIT-2026-12-21/P01_CONTEXT_POSITION/run_p01.py
#   → exit 0；stdout 摘要：overall PASS；写同目录 run-result.json

# 结果文件确定性（同 fixture 再跑一次到 TEMP，比 sha256）
python results/app/WINDOWS_IADE_AUDIT-2026-12-21/P01_CONTEXT_POSITION/run_p01.py --out "$env:TEMP/p01-run2.json"
(Get-FileHash ...run-result.json -Algorithm SHA256).Hash -eq (Get-FileHash "$env:TEMP/p01-run2.json" -Algorithm SHA256).Hash
#   → run1 = run2 = ed23326e4b636084a4db6ce9f25d39c056c958f1e5a45fd333fda51560816faf，identical=True

# 既有 context_packer 契约测试（只读验证，未改测试）
python -m unittest discover -s desktop/tests -p test_context_packer_contract.py -v
#   → Ran 9 tests in 4.060s，OK（exit 0）

# 受保护面未被本 agent 改动的只读核对
git diff --stat -- desktop/src/core/context_packer.py docs/context-packer.md verify.sh protocol/schema
#   → 空输出
git status --short -- desktop/src/core/context_packer.py docs/context-packer.md verify.sh protocol/schema
#   → 空输出；git status --short -- results/app/.../P01_CONTEXT_POSITION
#   → ?? results/app/WINDOWS_IADE_AUDIT-2026-12-21/P01_CONTEXT_POSITION/（新增未跟踪目录）
```

## 2. 实跑结果

### 2.1 5 种置换：策略输出 vs 现口径基线

后缀缩写对应 `p01:entry:<X>`；`slot` 是 must_keep 在输出 `entries`（长度 2）中的位置。

| 置换 | 策略输出 entries | must_keep 位置 | used_chars | 策略 truncated / 被截 ids | 策略 verdict | 基线输出 entries | 基线 verdict |
|---|---|---|---:|---|---|---|---|
| original | **M**, A | index 0 / 2 = head | 476 | true / B,C,D,E | PASS | A, B | **FAIL**（`must_keep_missing:M`） |
| reverse | **M**, E | index 0 / 2 = head | 476 | true / D,C,B,A | PASS | E, D | **FAIL**（M 丢） |
| must_keep_head | **M**, B | index 0 / 2 = head | 478 | true / C,D,E,A | PASS | M, B | PASS（仅因 must_keep 本就在首位） |
| must_keep_tail | **M**, D | index 0 / 2 = head | 475 | true / E,A,B,C | PASS | D, E | **FAIL**（M 丢） |
| must_keep_mid | **M**, C | index 0 / 2 = head | 476 | true / D,E,A,B | PASS | C, D | **FAIL**（M 丢） |

- 策略 5/5：`must_keep` 被保留，且位置 ∈ {head, tail}（本轮单一 must_keep 的策略统一放 head 槽；**没有**让它落在中段）。基线 1 PASS / 4 FAIL。
- 策略 5/5 与基线 5/5 的保留条目均逐项保留源 citations（每保留条目 2 条，pack 顶层 citations 4 条）、`spec_ref`、`summary` 未变，`citation_rate=1.0`。
- 每次截断 `truncated=true`，策略层列出 4 条被截 id；10/10 个包皆如此（基线也由 wrapper 派生出 4 条，原生 report 不含该清单，见 GAP-P01-02）。

**完整 digest（均为 64 位 hex）**

| 置换 | `pack_digest`（策略包） | `result_digest`（生效顺序 + 包） |
|---|---|---|
| original | `96ff736a6ac720d5c555e9bc637fe387f09f2533a70d1a7347cb41d8abcca4e6` | `66f110132dde436920aa49bdcb2df9ac3730beba0e9cb5a976ea0e3911d4b0c9` |
| reverse | `dc52f60ffd6a10d63750f0fc1c4b65d88a388f488d71717078aaeba139b3cf18` | `4478b47b10f869797030576255e59a52bb0e46d69768b4974d9113879dd9c5e3` |
| must_keep_head | `dbcbd3a7c6f5fc8f24c622ec29ae1384ea9f94b0635cbe68f4e2875d3d0d0994` | `2e700fc090d9bb26f736c8c6c15291812e883aaa951a8df7e60064436f31c96f` |
| must_keep_tail | `62496de28356c1f39f2040c4d9385bf9a09234089332ad498ac264d46abd5197` | `172b5b71e17793d07c5dcc77eb438bc593c807c8994442bfb50cbdd35df0977b` |
| must_keep_mid | `9a3e817c16220d32bfc84d1f5d3133609988771dced68a76126154bfaa116446` | `479014ddb410dc588c311b830d9e21630ac87c58cc0ec6e66566ca2fcdb91624` |

`pack_digest` 5/5 不同，`result_digest` 5/5 不同。

### 2.2 判据（`run-result.json` → `criteria`）

| 判据 | 结果 | 证据 |
|---|---|---|
| C1 同 ids/预算/role 两次输出逐字节一致 | PASS | 10 个打包变体（5 置换 × 策略/基线）各在**两个全新临时 wiki** 上各跑一次、`cp.render()` 逐字节相同（10/10）；整个 `run-result.json` 两次运行 sha256 相同（`ed2332…`）；每个策略包还记录了 `pack_sha256`。 |
| C2 预算只留 2 条 | PASS | 10/10 包 `kept_count=2`、`used_chars ∈ [473,478] ≤ max_chars=478`、`truncated=true`、`over_budget=false`。 |
| C3 citation_rate=100% 且 citations/spec_ref 不截 | PASS | 10/10 包 `citation_rate=1.0`、`citations_preserved=true`、`spec_refs_preserved=true`、`summaries_preserved=true`；每个保留条目 2 条 citations（逐项与 fixture 深比较），pack 顶层 citations 4 条。 |
| C4 must_keep 必留且位置 ∈ {首, 尾} | PASS | 策略 5/5 保留 must_keep，`must_keep_positions` 均为 `index 0 / of 2 / slot=head`；基线 5 个里仅 1 个保留。 |
| C5 截断可见：truncated=true 且能列出被截 entry | PASS | 10/10 包 `truncated=true`、`truncated_ids` 非空且长度 4；策略 5 个各列出了对应 4 条被截 id（见 §2.1 表）。原生 report 无该清单，由 wrapper 派生，见 GAP-P01-02。 |
| C6 顺序进入 digest | PASS | `pack_digest` 5/5 不同、`result_digest` 5/5 不同；真实 digest 对 entries 反转为 PASS（反转前后 `96ff…` → `3ca9…` 不同）；坏 digest 在同一反转为 FAIL（见 NEG-02）。 |
| C7 不改 context_packer | PASS | 5/5 策略包 `native_validate_pack_issues=[]`；实现文件 sha256 `b934…` 与运行前一致；`git diff --stat` 对该文件为空；既有 9 条契约测试 OK。 |
| C8 3 个负例均 FAIL/WARN 不变绿 | PASS | `NEG-01=FAIL; NEG-02=FAIL; NEG-03=FAIL`，各自 `caught=true`、`negative_ok=true`。 |
| C9 辅助 WARN 分支 | PASS | `AUX-WARN-01 verdict=WARN`，`dropped_must_keep=['p01:entry:E']`，`truncated_ids=['p01:entry:E','p01:entry:A','p01:entry:B','p01:entry:C','p01:entry:D']`（不计入 3 个负例）。 |

`overall: PASS`（9/9 判据 PASS）。

### 2.3 负例与辅助 WARN 探针（全部实跑、非硬编码 verdict）

| 编号 | 场景 | 观测（来自 `run-result.json`） | verdict |
|---|---|---|---|
| **NEG-01** | must_keep 在中段（original 输入，M 在第 4/6 位），预算只够前 2 条，直接跑现口径 `pack_ids`（不套策略） | 输出 `['p01:entry:A','p01:entry:B']`；M 被截（`slot=dropped`）；`truncated=true`；wrapper 派生出 `truncated_ids=['C','M','D','E']`；**原生 `validate_pack` issues=`[]`**；scratch 判据给出 issue `must_keep_missing:p01:entry:M` → FAIL。 | **FAIL**（已抓住，非绿） |
| **NEG-02** | 「改 entries 顺序而 digest 不变」：把 original 策略包的 entries 反转（内容相同、仅顺序变），用坏 digest（先按 id 排序 entries 再哈希）与真实 digest 各算一次 | 坏 digest：反转前 = 反转后 = `3ca9d370845a9963030f66907ec41b17d3a28730e5395b99a98a622b139e47b3` → 校验器判 FAIL（「digest 未覆盖顺序」）；真实 digest：`96ff736a…` → `3ca9d370…` 不同 → 判 PASS。`only_order_changed=true`。 | **FAIL**（坏 digest 被抓住；真实 digest 对照 PASS） |
| **NEG-03** | 「must_keep 的 citations 被截」：对 original 策略包做故障注入，把 M 条目的 citations 从 2 条截到 1 条（丢 `{"id":"cite:p01:M:2","anchor":"L3-L4"}`），并把 `pack.citations` 重算成截后汇总（让包自身自洽） | 截后 `citation_rate=1.0`、**原生 `validate_pack` issues=`[]`**（非空即过）；scratch `payload_fidelity` 逐项与源比较 → `citations_preserved=false`，issue `citations altered: p01:entry:M` → FAIL。 | **FAIL**（已抓住，非绿） |
| AUX-WARN-01（辅助，不计入 3 负例） | 策略层 WARN 分支：在 fixture 副本上把 `p01:entry:E` 也标 `must_keep=true`（2 条 must_keep），`max_chars=300`（只够 1 条），仍调现有 `pack_ids` | 生效 ids `[M,E,A,B,C,D]`；输出仅 `['p01:entry:M']`；`dropped_must_keep=['p01:entry:E']`；`truncated=true`；`truncated_ids=['E','A','B','C','D']`；警告文本「must_keep 塞不下：['p01:entry:E']；被截 ids: [...]; truncated=True」；原生 report 无 must_keep/dropped 字段。 | **WARN**（显式告警 + 被截 id 清单） |

## 3. 失败

- **夹具判据：0 个失败**（C1–C9 全 PASS；`run_p01.py` exit 0）。
- **负例：3/3 按其契约 FAIL**（不是夹具运行失败，而是目标契约下必须红；若哪个变绿，harness 的 `overall` 会变 FAIL 且退出码 1）。
- **现口径基线 4/5 FAIL**：这正是缺口证据——没有 must_keep 策略时，M 不在输入首位就被截，而原生 `validate_pack` 仍为 `[]`、report 只有 `truncated=true` 无法指出丢了哪条。
- **既有 context_packer 契约测试**：`Ran 9 tests in 4.060s, OK`（未改代码/未改测试）。
- 未跑全量 `verify.sh`（不在本 scratch 任务范围，且未改任何门禁/基线/测试清单；没有把未跑的全量门禁写成通过）。

## 4. 缺口、残留与设计偏差

### 4.1 缺口（均只记录；没有改 context_packer / schema）

| 编号 | 缺口 | 证据 | scratch wrapper 的补法 |
|---|---|---|---|
| GAP-P01-01 | `must_keep` 不是一等语义 | `context_packer._entry()` 只构造 `id/type/summary/spec_ref/citations/sanitized`；fixture 的 `must_keep` 不进包。基线 original 输出 [A,B]，M 被截而 `validate_pack=[]`。 | 只重排喂给 `pack_ids` 的 ids（must_keep 前置），不改实现/schema。 |
| GAP-P01-02 | 截断清单不原生 | `pack_ids` 的 report 键只有 `allowed_types, budget_chars, citation_rate, entries, injection, over_budget, role, role_isolated, schema, task_slot, truncated, used_chars`；无 `truncated_ids` / `must_keep_positions`。 | wrapper 用 `生效 ids − kept ids` 派生（本 fixture `relations=[]`、全部类型对 reviewer 可见、无角色过滤，所以候选序列 = 生效 ids 顺序）。 |
| GAP-P01-03 | pack/report 无 digest，顺序不进任何既有摘要 | `pack_ids` 返回 `nf-context-pack/1`，无 digest 字段；`render` 只是 `sort_keys=True` 的稳定 JSON。 | wrapper 定义 `pack_digest` / `result_digest`（见 §1.3）。 |
| GAP-P01-04 | `validate_pack` 只查 citations/spec_ref **非空**，不查与源一致 | NEG-03 注入截 citation 后原生 `validate_pack=[]`，scratch 深比较抓出 `citations altered: p01:entry:M`；NEG-01 丢 must_keep 时原生也 `[]`。 | wrapper `payload_fidelity` 深比较 citations/spec_ref/summary 与源 fixture，并核对 `pack.citations` 等于 entries 的保序去重汇总。 |
| GAP-P01-05 | 无原生 WARN 通道 | AUX-WARN-01：`budget=300`、2 条 must_keep 时 `pack_ids` 只保留 `['p01:entry:M']`，原 report 无 must_keep/dropped 字段。 | wrapper 合成 `WARN` 文本 + `dropped_must_keep` + `truncated_ids`。 |
| GAP-P01-06 | 适配层差异（非 packer 缺口） | fixture 字段 `kind` vs wiki page `type`；`spec_ref` 不在 fixture entry 里需派生；现有 `pack_ids` 只接 wiki/pages.json 形状。 | harness 在系统 TEMP 物化临时 wiki/pages.json；未改 `nf-wiki-pages/1` / `nf-context-pack/1` schema。 |

若要让这些判据**原生**成立，需要另开授权去改 `context_packer` 与其契约/schema/测试 —— 本任务未改，按要求记为缺口。

### 4.2 残留 / 未测

- **未测 U 形曲线本身**（需真实模型调用；报告 §4 P-01 明确排除），本轮只测确定性打包契约：放什么、在哪、截断/引用是否可见。
- **未跑全量 verify.sh / conformance / 门禁**；仅在只读面核对了 `context_packer.py`、`docs/context-packer.md`、`verify.sh`、`protocol/schema` 无 diff，并跑了受影响面既有契约测试（9/9 OK）。
- 夹具只覆盖**合成 6 条 entry、单一 `must_keep`** 的 5 种置换；多 must_keep 只做 AUX-WARN-01 探针（预算只够 1 条 → WARN）。角色隔离 / 抗注入 / 注入清洗不是 P-01 判据，沿用既有契约测试，不在本轮重测。
- `truncated_ids` 用「生效 ids 补集」派生；若未来存在 relations 邻居、被角色过滤的候选或 must_keep 塞不下的场景，需 wrapper 或原生实现按候选清单记录，不能直接照搬补集。
- 读实现时注意到 `_add_entries` 是遇到第一个塞不下的候选就 `break`（greedy stop，不会跳过它去试后面更小的候选）；本 fixture 各条尺寸 236–239 且任意前两条都放得下，未触发该行为，故不作为本夹具判据，仅记为残留观察。
- digest / 截断清单 / WARN 文本 / 逐项保真比较均为 scratch wrapper 的语义，**不是**已注册的 NF 协议或标准；`run-result.json` 内 `schema=p01-context-position-result/1` 等名字均为 scratch 命名，未进 protocol schema/清单。

### 4.3 设计偏差（如实说明）

- `must_keep_head/tail/mid` 三个置换在移动 must_keep 的同时轮转了其余条目（见 §1.3 说明），目的是让 5 个策略输出各自不同、能逐一比较 digest；若只移动 must_keep 而其余不动，在「must_keep 前置 + 只留 2 条」的策略下可能得到相同输出字节——此时 `pack_digest` 相同是**真实的**（输出字节相同），但 `result_digest` 因包含 `requested_order` 仍会不同。本轮选样使两种 digest 都 5/5 不同。
- 策略把单条 must_keep 一律放 head 槽（`slot=head`），阳性判据只要求位置 ∈ {首, 尾}，故没有在正例中走 tail 槽；tail 约束由判据 `slot in (head, tail)` 覆盖（若落中段会记 `must_keep_in_middle` → FAIL）。
- digest 的 `requested_order` 记录的是**策略生效后的 ids 顺序**（并同时有输入顺序字段 `input_ids` / `policy_effective_ids` 可追溯）。`pack_digest` 只覆盖 pack 字节；`result_digest` 覆盖生效请求顺序 + pack。
- 没有用 `pack_task`（需 `nf-task/1` 对象）；按报告 §4 P-01 的简单 entry fixture 直接调 `pack_ids`，只把 query 存进 fixture 与结果元数据，`task_slot` 用固定标签 `P01-CONTEXT-POSITION`。
- 新增文件只在 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/` 下：`P01_CONTEXT_POSITION/` 三件 + 本报告；**未 git add / commit / reset / stash**，未改任何既有文件。

## 5. 只读复核入口

```text
python results/app/WINDOWS_IADE_AUDIT-2026-12-21/P01_CONTEXT_POSITION/run_p01.py
# 看汇总（9 条判据 + 3 负例 + WARN 探针）；或直接读
results/app/WINDOWS_IADE_AUDIT-2026-12-21/P01_CONTEXT_POSITION/run-result.json
# 全量逐置换证据（input_ids / policy_effective_ids / output_entry_ids / must_keep_positions /
#   truncated_ids / used_chars / citation_rate / pack_digest / result_digest / pack_sha256 / issues / gaps）
```

---

*报告完 · 2026-12-24 · tree-2c5acfe2060aca6c / p01-spec · p01-build · p01-run · scratch-only*
