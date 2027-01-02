# I/O 类型面（io_types）
> ⛔ 操作指令：阅读即执行——本文含可直接执行的命令与判定，勿当资料阅读。
> 最后更新：2027-01-02

## 是什么

`machine_contract` 的可选键（01 §7 **V1 字段级新增**，非 bump）：`outputs` = token→kind、
`inputs` = 依赖模块→期望 kind。词表 `string|integer|number|boolean|array|object|event|state|untyped`。

> **复核（2027-01-02）**：取值来源改为**模块 publish 事件作用域**证据（裸字段跨事件首个声明只用于识别并迁移旧自动值）；
> 机读契约模块 **223** · L0 未承载 **0** · 已标注 **245/995 字段（24.6%）**（其中 outputs 有唯一派生证据 **33** · 无证据标注 **0**）· 可证不匹配 **0**；
> `module types --write` 幂等（本轮迁移 5 件，复跑 0 件）。见「§现状对照」。

## 判定原则（只判可证）

- kind 越词表 → **FAIL**；消费方声明期望 kind 且提供方已声明类型、无一匹配 → **FAIL**；
- `outputs` 只在「本模块 publish 事件」里**唯一**已知类型时推导；已知与 `untyped` 并存 → 歧义（保持 `untyped` + WARN）；多个已知类型矛盾 → **FAIL**；重复键 → **FAIL**；
- 生成器只填空/迁移旧自动值；与证据不同的显式（人工）类型保留不覆盖并给 WARN；证据冲突不得被显式值掩盖；
- 未收窄（`untyped`）或未标 → **WARN**（如实缺口，**不判死**）；
- `untyped` 是合法值（与 `protocol/event_registry.json` 措辞一致）——**禁止为省事编造类型**。

## 取值来源（确定性、有据可依）

1. `outputs[token]`：取该模块 `events.publish` 所列事件的 `event_registry.json` 载荷字段证据（事件 ID + 字段）；唯一已知类型 → 该类型；已知与 `untyped` 并存 → 歧义保持 `untyped`；多个已知类型 → 证据冲突；无证据 → `untyped`。
2. `inputs[M00]`（含跨包 `通用:M00`）= `state`；其余依赖 → `untyped`。
2b. 消费方可写 `inputs["M10#tick"] = number` 精确绑定提供方输出 token：token 不存在或已声明类型不同 → **FAIL**；token 为 `untyped` → 未知不误报（不 FAIL）；`apply` 保留显式 token 项且不再生成同 base 的普通派生项。
3. 旧自动值识别：裸字段跨事件首个声明只用于识别旧自动派生值并迁移；不得作为新推导证据，显式类型不被覆盖。

## 怎么用

```bash
python scripts/nf.py module types            # 覆盖率 + 可证不匹配
python scripts/nf.py module types --write    # 按上述规则补标（幂等）
```

## 现状对照（2026-12-14 · 以 `coverage()` 实读为准）

| 面 | 现值 | 复核方式 |
|---|---|---|
| 词表 | **9 值**（`io_types.KINDS`） | `python -c "…print(io_types.KINDS)"` |
| 机读契约模块 | **223** | `coverage()['modules_with_contract']` |
| L0 未承载 | **0** | `coverage()['l0_modules']` |
| 已标注字段 | **245** / 995（**24.6%**） | `coverage()['typed_fields'] / total` |
| 证据有效类型（outputs） | **33** 有唯一证据 / **0** 无证据 | `coverage()['typed_outputs_with_evidence'] / [..._without_evidence]` |
| 可证不匹配 | **0** | `nf module types` 尾行「✓ 无可证类型不匹配」 |
| `--write` 幂等 | 是（本轮迁移 5 件，复跑 0 件） | 连跑两次第二次必为 0 |

> 覆盖率只随「模块是否显式声明 outputs」变；本轮按证据撤回 4 个无证据旧类型、新增 2 个真证据类型，总标注 247→245、有唯一证据的 outputs 31→33（无证据 4→0）。
>
> **口径重测（2027-01-02）**：分母 `declared_fields` = 已标注 + untyped + **未标 io_types 模块声明字段**（995 = 245 + 750 + 0，防删标提分）；来源 `explicit/derived/migrated/untyped` = 0/245/0/750；非法类型 0 · 可证 mismatch 0；`evidence_coverage` = 100.0%（outputs 33/33）。统计键见 `coverage()` / `provenance()`。

## 复现与引用口径

```bash
python scripts/nf.py module types            # 覆盖率 + 可证不匹配（0 即绿）
python -m pytest desktop/tests/test_io_types.py -q   # 20 项
```

- 引用本文时：「只判可证，不编造类型；`untyped` 是合法缺口」= 长期口径；数字以 `coverage()` 实读为准。
- `--write` 只按上方确定性规则补标/迁移，不猜类型；写后应连跑一次确认 0 变更。

## 边界

覆盖率取决于模块**显式声明 outputs**；未声明就只能是 `untyped`——这是内容侧的活。

## 相关

- 命令式 guard 表达式（封闭、可静态检查 + 执行）：docs/nfal.md。
