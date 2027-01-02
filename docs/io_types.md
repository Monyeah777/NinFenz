# I/O 类型面（io_types）
> ⛔ 操作指令：阅读即执行——本文含可直接执行的命令与判定，勿当资料阅读。
> 最后更新：2027-01-02

## 是什么

`machine_contract` 的可选键（01 §7 **V1 字段级新增**，非 bump）：`outputs` = token→kind、
`inputs` = 依赖模块→期望 kind。词表 `string|integer|number|boolean|array|object|event|state|untyped`。

> **复核（2027-01-02）**：词表 9 值、判定原则不变；新增类型收窄采用自身发布事件的直接证据：
> 机读契约模块 **223** · L0 未承载 **0** · 已标注 **249/995 字段（25.0%）** · 可证不匹配 **0**；
> `module types --write` 幂等（本轮实跑「已补标 0 件」）。见「§现状对照」。

## 判定原则（只判可证）

- kind 越词表 → **FAIL**；消费方声明期望 kind 且提供方已声明类型、无一匹配 → **FAIL**；
- 未收窄（`untyped`）或未标 → **WARN**（如实缺口，**不判死**）；
- `untyped` 是合法值（与 `protocol/event_registry.json` 措辞一致）——**禁止为省事编造类型**。

## 取值来源（确定性、有据可依）

1. `outputs[token]` 新收窄仅采用模块自身 `events.publish` 中同名字段的一致具体类型。混合、缺证或未知发布事件 → `untyped`；不以其他事件同名字段推断新类型。
2. `inputs[M00]` = `state`；其余依赖 → `untyped`。

既有具体类型若与旧全局推导相符，保留原声明，不借此次新增推导自动降级。历史待复核四项：`M08.season`、`M13.context`、`通用:M10.tick`、`通用:M10.minute`；其已有声明不等于当前发布事件直接证据。

## 怎么用

```bash
python scripts/nf.py module types            # 覆盖率 + 可证不匹配
python scripts/nf.py module types --write    # 按上述规则补标（幂等）
```

## 现状对照（2027-01-02 · 以 `coverage()` 实读为准）

| 面 | 现值 | 复核方式 |
|---|---|---|
| 词表 | **9 值**（`io_types.KINDS`） | `python -c "…print(io_types.KINDS)"` |
| 机读契约模块 | **223** | `coverage()['modules_with_contract']` |
| L0 未承载 | **0** | `coverage()['l0_modules']` |
| 已标注字段 | **249** / 995（**25.0%**） | `coverage()['typed_fields'] / total` |
| 可证不匹配 | **0** | `nf module types` 尾行「✓ 无可证类型不匹配」 |
| `--write` 幂等 | 是（本轮补标 0 件） | 连跑两次第二次必为 0 |

> 覆盖率随字段声明及有据收窄变化；覆盖率本身不构成类型正确性的证明。

## 复现与引用口径

```bash
python scripts/nf.py module types            # 覆盖率 + 可证不匹配（0 即绿）
python -m pytest desktop/tests/test_io_types.py -q   # 15 项
```

- 引用本文时：「只判可证，不编造类型；`untyped` 是合法缺口」= 长期口径；数字以 `coverage()` 实读为准。
- `--write` 只按两条确定性规则补标，不猜类型；写后应连跑一次确认 0 变更。

## 边界

未明确收窄的已声明字段为 `untyped`；未声明字段不计入覆盖率分母。

## 相关

- 命令式 guard 表达式（封闭、可静态检查 + 执行）：docs/nfal.md。
