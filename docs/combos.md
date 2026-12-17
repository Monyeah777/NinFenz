# 域包自由组合（combos）
> ⛔ 操作指令：阅读即执行——本文含可直接执行的命令与判定，勿当资料阅读。
> 最后更新：2026-12-14
> **复核（2026-12-14）**：五条不变量、传递闭包、产物化纪律**复核不变**；按「去小说化」后的在盘实况重算：
> ① **107 个已登记协议包**（100 域包 + 3 个产物化组合包 + 既有社区包），两两全集 **C(107,2) = 5671**；
> ② 证书 **16 条**（按包数：0×2〔全装极限 / 组件级混搭〕 / 两包 6 / 三包 4 / 四包 4）；
> ③ 产物化组合包**实为 3 个**（组合包-检索栈 / 数据管线 / 受监管行业）。

## 是什么

100 个 AI 品类域包 + 既有社区包（共 **107 个已登记协议包**）**任意子集**可自由组合；包内组件
（协议 / 管线 / 模块 / 资产）也可**单独取用**。组合广度 = 2^111（不预先枚举），
深度质量 = 每条组合必须过**五条可机检不变量**，产出 = **可复算证书**（T4）。

```
python scripts/nf.py combine plan --packs "大语言模型域包,视觉模型域包,数据采集与清洗域包"
python scripts/nf.py combine plan --modules "大语言模型:M01,视觉模型:M01" --assets "量化金融域包:QUANT_METRICS"
python scripts/nf.py combine breadth --triples 400 --quads 200 --quints 120 --sexts 60   # 广度证明
python scripts/nf.py combine materialize --packs "大语言模型域包,嵌入与检索表示域包,向量库与检索管线域包" --id 组合包-检索栈 --write
python scripts/nf.py combine verify                              # 在盘证书逐条复算（T4）
```

## 五条不变量（任一不成立即非法，不许静默降级）

| # | 不变量 | 判据 |
|---|---|---|
| 1 | 模块唯一可定位 | 选中模块 id 唯一，且能定位到机读契约（缺契约即报 `module_missing_contract`） |
| 2 | 依赖闭合 | 模块 `inputs` ⊆ 组合内模块 ∪ 官方核心 13 件（否则 `dependency_closure.dangling`） |
| 3 | 事件闭合 | 任一 `subscribe` 在组合内（含核心模块）有发布方（否则 `event_closure.unbridged`；无人发布者记 `events_unpublished`） |
| 4 | 层位堆叠确定 | 同层多包默认挂载按（**规范包序** → 模块 id）堆叠，产出 `layer_stacks`；调用者给序不影响结果 |
| 5 | 资产可寻址 | 跨包资产以 `asset_readonly` 借阅，键须在源包 provenance 台账（否则 `assets_unresolved`） |

**传递闭包**：组合包声明 `references` 时，引擎自动借入被引模块，并**递归**拉入其
`inputs` 与所需事件的发布方（`modules_borrowed` 记录每一步的 `why`）。

## 广度证明（不靠枚举）

`nf combine breadth` 对 **C(107,2) = 5671 组两两组合** + 定种子抽样的三元 / 四元组合跑同一套
不变量，断言「任意组合合法」。实测（2026-09-23；2026-12-14 复核重跑）：

| 规模 | 数量 | 合法 |
|---|---|---|
| 两两（全集） | 5671 | **5671** |
| 三元（抽样） | 400 | **400** |
| 四元（抽样） | 200 | **200** |
| 五元（抽样） | 120 | **120** |
| 六元（抽样） | 60 | **60** |
| 极限（全部 223 模块同装） | 1 | **合法**（223 模块 / 0 悬挂 / 0 未桥） |

参与面 = `community/` 下**全部已登记协议包**（100 域包 + 3 个产物化组合包 + 既有社区包）
——组合包本身也当组合成员参与抽样（其 `references` 摊平后不变量仍须成立）。
单次组合求解 < 2 ms（画像缓存后），check32 `combos` 子扫描（含广度证明）约 3 s。

## 组合包产物化（把一次组合落成可装载的包）

`nf combine materialize --packs <包名,包名,…> [--id <组合包名>] [--write]`：把求解通过的
组合**落成一个真正的协议包**（dry-run 缺省，`--write` 才落盘 + 登记）。

| 产物 | 说明 |
|---|---|
| `protocol.yaml` | **0 自有模块**（`module_id_range: []`）+ `references` 逐条只读借阅（`asset_readonly: true`）+ `mount_layers` 写 `available`（`default` 留空，规避同层 default 冲突） |
| `pipelines/Pxxx_*装配流管线.md` | 派生自 P00 骨架的九层装配流；`allowed_modules` = 官方核心 ∪ 借阅模块 |
| `outputs/`（8 面） | 借阅索引 / 系统卡 / 层栈图（Vega-Lite）/ 装载序图（Mermaid）/ 依赖图（GraphML）/ 三件 schema / **T4 组合证书** `COMBO_CERT.json` |
| 登记三要件 | 02 §8 段（`模块（0）`）+ `verify.sh` DOMAIN 名单 + `registry protocols[]` 投影 |

纪律：组合包**不改源包**（模块不改号、资产不复制），借阅永远是只读；组合包不新增内容资产，
它的机验面是「结构合法性 + 可复算证书」，不是内容质量背书。
当前已产物化 **3 个组合包**：`组合包-检索栈`（P109）· `组合包-数据管线`（P108）·
`组合包-受监管行业`（P110）。

## 证书（可机验产出）

`protocol/combo_certificates.json`：**16 条声明证书**（按包数分布：0 包 **2**〔全装极限 / 组件级混搭〕 /
两包 **6** / 三包 **4** / 四包 **4**；语义类别由各条 `label` 承载）。每条含：包清单 / 模块集 /
层栈 / 依赖闭包 / 事件闭包 / 资产借阅 / 模块借入 / 合法性 / **规范摘要**。

机检（check32 `combos` 子扫描）三层：① 证书过 `CERT_SCHEMA`（JSON Schema 2020-12 子集）；
② 按 `packs + extra_modules` **重算**逐字段比对（T4）；③ 广度证明不变量全成立。

台账去重键 = **组合输入本身**（`packs + extra_modules`），不是摘要——引擎升级会改摘要，
按摘要去重会留下历史快照。被更大极限工况取代的旧极限证书由 `refresh` 脚本清理，
台账只保留当前有效声明。

## 边界与不宣称

- 组合**不改源包**：借阅只读（模块不改号、资产不复制）；组合本身不产生新的内容资产。
- 广度证明是**抽样 + 全集两两**，不是 2^111 全枚举；不变量在抽样上成立不等于逐条枚举，
  但两两全集 + 定种子二至六元抽样已覆盖「层位堆叠 / 事件闭包 / 依赖闭合 / 资产借阅」交叉面。
- 组合证书只证明**结构合法与可复算**，不证明组合出的内容质量；内容质量仍由各包口径与 T4 面承担。


## 组合工作台（V6-14）

`combine` 之上有可命名、可保存、可重开、可再编辑的**组合工作台**（`nf-combo-workbench/1`，
数据根 `<root>/combos/workbenches/<cwb_id>.json` + 旧 revision 快照 `revisions/<cwb_id>/rN.json`）。
它不另算一套合法性：求解/投影全部来自 `pack_combo.combine` 的 `nf-combo/1` 证书，
物化复用 `pack_combo.materialize`。

```
python scripts/nf.py combine workbench catalog --query 视觉
python scripts/nf.py combine workbench new --name "检索 + 数据管线" \
    --packs "大语言模型域包,嵌入与检索表示域包" --modules "大语言模型:M01" --confirm --json
python scripts/nf.py combine workbench show <cwb_id> --json          # 四块 + freshness；源变 -> state=stale
python scripts/nf.py combine workbench edit <cwb_id> --expected-revision 1 --add-packs "视觉模型域包" --confirm
python scripts/nf.py combine workbench solve <cwb_id> --json          # 只读求解，不写源
python scripts/nf.py combine workbench materialize <cwb_id>           # 默认 dry-run 预览（不写盘）
python scripts/nf.py combine workbench materialize <cwb_id> --write --confirm   # 落成组合包并登记
python scripts/nf.py combine workbench create-order <cwb_id> --confirm --json   # draft，带 digest/来源
```

- 四块：`union`（去重模块/资产 + 来源归属）、`dedupe`（raw 提及 vs 唯一数 + 重复项）、
  `usage`（by_pack/by_layer/by_origin/borrowed/references + 借入 why）、`gaps`（unknown_pack、
  unknown_module、module_ambiguous、module_source_conflict、module_missing_contract、
  dependency_dangling、event_unbridged、event_unpublished、reference_unresolved、asset_unresolved；
  每项 kind/target/detail/fix；`legal=false` 不可物化/建单）。
- `selection_digest = sha256(canonical(selection))`；`combo_digest = sha256(canonical(nf-combo/1 certificate))`；
  name 只是标签，改名不改 digest；旧 revision 保留；`expected_revision` 冲突拒绝（NF-CWB-002）；
  源包/证书变 → `state=stale`（NF-CWB-005），需重新 solve/save 后才能物化/建单。
- 物化：默认预览，`--write --confirm` 才写 `community/<组合包>`（0 自有模块、references 只读借阅、
  `mount_layers.available` 层栈、8 件机验产出面含 T4 证书）并登记三要件；不覆盖已有包；失败按快照回滚。
- 建单：仅合法且当前的工作台可建 `nf-production-order/1` **draft**（不 release、不 run）；
  order 顶层 `combo_workbench` 记 workbench_id/revision/selection_digest/combo_digest/来源包与组件；
  随后用既有 `nf_app order can-build`（V6-05）与 `nf_app order dry-run`（V6-02）预检/干跑。
- 独立页面/接口：`nf combine workbench`（CLI）、`combo-workbench-*`（registry/MCP；写需 consent+capability edit）、
  Studio「组合工作台」页；错误码 `NF-CWB-001..012`；契约见 `app/docs/CLI.md §11` 与 `app/docs/CONTRACT.md §5.24`。

## 组合相容性报告（V6-15）

物化/建单前，用当前工作台的 revision/selection/combo digest 与真实 `nf-combo/1` 证书 + 源包元数据生成
可复算、可保存、可重开的 `nf-combo-compat/1`（不是 `nf-conflict` 同步冲突，不是第二套组合不变量，也不是法律意见）。
每条 finding 带 category（id_conflict/slot_conflict/dependency/license/delivery）、severity（hard/soft/info）、
code（NF-CC-1xx）、path/target、message、fix 与 evidence；`delivery_coverage` 列出 covered/partial/uncovered
的交付形态及在盘证据；`report_digest = sha256(canonical({schema,workbench_ref,generated_from,findings,delivery_coverage,disclaimer}))`，
`id = ccp_ + report_digest[:16]`；acks/state/summary/时间不进 digest。

```
python scripts/nf.py combine workbench compat <cwb_id> --json            # 只读生成（exit 0 仅 fresh 且 ok）
python scripts/nf.py combine workbench compat-save <cwb_id> --confirm    # 保存到 <root>/combos/compat_reports/
python scripts/nf.py combine workbench compat-show <ccp_id> --json       # 重开/复算 digest/fresh/state
python scripts/nf.py combine workbench compat-check <ccp_id> --json      # fresh 且 state=ok 才 exit 0
python scripts/nf.py combine workbench compat-ack <ccp_id> --finding F-00x --by <who> --confirm
python scripts/nf.py combine workbench compat-list --json
python scripts/nf.py combine workbench materialize <cwb_id> --write --confirm [--report <ccp_id>]
python scripts/nf.py combine workbench create-order <cwb_id> --confirm [--report <ccp_id>]
```

- 同 id 冲突按内容：同 id 同内容重复 = info（去重为一份，不阻断）；同 id 不同内容 = hard（含双方包/模块/摘要证据与 fix）。
- 同槽冲突：模块 `machine_contract.slots` / 源包 `protocol.package.slots` 的 type/required/constraints 不兼容 = hard；
  元数据缺失无法判定 = soft unknown；完全一致的兼容重合 = info（不误报）。
- 缺依赖/缺合同/未知包或模块/事件未桥或无发布者/references 未解析/资产未解析：映射 V6-14 `gaps[]`（每条 finding 的
  `gaps[]{kind,target}` 可逐条对账，同一事件双报合并为一条），全部 hard；fix 让用户改选择/补依赖后重算，不改源包。
- 许可：源包 `protocol.yaml` 的 `license`（SPDX 风格声明）只做声明级比对；缺失/不可判定（含 NOASSERTION）= soft unknown
  （不冒充兼容）；显式不可调和（小表或源包 `license_conflicts_with`）= hard；声明不同未命中显式规则 = info（不下法律结论）。
- 交付形态覆盖：源包 `outputs/INDEX.json` 的 form 聚合，输出文件在盘且摘要可验才记 covered；部分缺失 = partial；
  无证据/仅被 `required_forms`/`delivery_forms` 要求 = uncovered（并给 soft finding）。结构合法不等于内容覆盖。
- 保存/重开/stale/ack：`<root>/combos/compat_reports/<ccp_id>.json`；acks 只对 soft、带 finding_id/report_digest/by/at；
  hard 不可 ack；报告绑定 workbench_revision+selection_digest+combo_digest+源包/元数据摘要，任一变化 → stale；
  旧报告保留审计但不可作通过凭据。`compat-save`/`compat-ack` 写需 `--confirm`（MCP 需 consent + capability grant `edit`）。
- 物化/建单门：必须有与当前 revision 一致的 fresh 保存报告；无 → NF-CC-006；过期/绑定失效 → NF-CC-003；
  hard>0 → NF-CC-004（带 report id/digest + findings/fix，不写盘不建单）；未 ack soft>0 → NF-CC-005；
  ack 全部 soft 且无 hard 才放行，`materialized.compat`/`order_ref.compat`/order `combo_workbench.compat` 记来源链。
- 三面：CLI `compat*/compat-save/compat-ack`（见 CLI.md §11.1）、registry/MCP `combo-workbench-compat*`（读写同表）、
  Studio ComboWorkbenchPage「相容性报告」区块（筛选/展开/定位/ack/保存/重开；hard 或未 ack soft 禁用物化/建单按钮）。
  错误码 NF-CC-001..012；契约 `app/docs/CONTRACT.md §5.26`、`app/docs/CLI.md §11.1`。
