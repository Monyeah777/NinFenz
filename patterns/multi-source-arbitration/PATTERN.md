---
id: multi-source-arbitration
name: 多源表态 → 确定性仲裁 → 单次广播
status: active
scope:
  - 协议层
  - 代码层
applies_to:
  - desktop/src/core/registry_cross.py
  - desktop/src/core/gate_router.py
  - library/NF-1.md
rules:
  - 一个决策点只广播一次：先仲裁出唯一结论，再发一条事件（禁止每个来源各发一条）
  - 仲裁必须给出理由链（tally + 加权分 + 打破规则），不能只给赢家
  - 否决权优先于分数：veto 来源阻断时结论为 blocked，且阻断源必须可追溯到具体 id
  - 无有效提交时结论为 undecided，不得挑默认赢家
  - 并列必须用确定性键打破（优先级降序 → 来源 id 升序），不得依赖输入顺序
evidence:
  - check16
  - desktop/src/core/registry_cross.py
  - library/NF-1.md
---

# 多源表态 → 确定性仲裁 → 单次广播

## 为什么

多来源系统最常见的两个坏味道：

1. **事件风暴**：每个来源各自广播，下游收到 N 条互斥结论，只好「谁最后到听谁的」——结果依赖调度顺序，不可复现。
2. **无理由结论**：只留赢家，事后无法回答「为什么不是另一个」；分数与权重被折叠成一个布尔值。

NF 里这两个面都真实存在：`registry_cross` 查「事件有没有发布方」（声明面唯一性），`gate_router` 按影响闭包选专家（选择面），但**没有**「跑完之后怎么加权合成」的规则。这条 pattern 补的就是那一段。

## 怎么用

1. 登记来源：`register(source_id, weight, priority, veto)`；权重与优先级由调用方决定，规则层不内嵌。
2. 收集表态：一源一点一票；重复提交覆盖并在记录里保留 `replaces`。
3. 仲裁：`resolve(point_id)` → 三态之一（`resolved` / `blocked` / `undecided`）+ `tally` + `reason` + `digest`。
4. 广播：一次 `broadcast(point_id)` 产一条 `signal_resolved`（含单调 `seq_no`）。

排序键固定为 `(weighted desc, priority desc, source_id asc)`——第三键是并列可复现的唯一保证。

## 反例

- 用字典遍历顺序当排序 → 两遍结果不同，digest 对不上。
- 否决源分数低就被忽略 → 该阻断的放行了。
- 无票时默认选第一个候选 → 凭空造结论。
- 只留赢家不留 dissents → 事后无法解释。

## 与其它 pattern 的关系

- `single-source-truth`：仲裁结论是**唯一**广播源，与「真源 + 投影」同构（结论是源，广播是投影）。
- `predicate-single-source`：一条判据只许一处实现——仲裁规则同样只许一处（不要在每个调用点各写一套打分）。
- `fail-closed-verification`：`undecided` 是 fail-closed 的仲裁版——没有依据就不给结论。
