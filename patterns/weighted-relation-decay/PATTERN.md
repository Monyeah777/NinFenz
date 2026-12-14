---
id: weighted-relation-decay
name: 加权关系 + 半衰期衰减 + 阈值分档
status: active
scope:
  - 代码层
  - 资产层
applies_to:
  - desktop/src/core/coupling_metrics.py
  - desktop/src/core/concept_graph.py
  - library/NF-MECHREL-Monyeah777-1.md
rules:
  - 权重写入即定精度并在 [0, cap] 内夹取，禁止让浮点漂移累积
  - 衰减按半衰期：w(t) = w0 * 0.5 ** ((t - last_tick) / half_life)，同 tick 幂等
  - 档位由调用方传入的有序阈值表决定，模型不发明档位名
  - 每次写入留可解释记录（tick / before / after / reason），查询可回溯
  - 快照键序固定、可往返、可算摘要（同输入同 digest）
evidence:
  - desktop/src/core/coupling_metrics.py
  - desktop/src/core/concept_graph.py
  - protocol/coupling_baseline.json
---

# 加权关系 + 半衰期衰减 + 阈值分档

## 为什么

NF 现有两个图实现都是**无权重**的：`coupling_metrics.graph()` 算模块导入关系（Ca/Ce/不稳定度），`concept_graph` 判前置图健康（无环 / 无悬空）。它们回答「有没有边」，不回答「这条边有多强、三个月后还强不强」。

一旦要表达「强度会自然衰减」——模块耦合在重构后减弱、知识源可信度随时间过期、批准链权重随版本漂移——就需要三件同时在场：权重、衰减、档位。缺任何一件都会退化成形容词。

## 怎么用

1. 建图：`RelationGraph(decay_half_life=..., weight_cap=...)`；边键 `(src, dst, kind)`，`kind` 是自由标签。
2. 写：`adjust()` 增减（夹取 + 定精度 + 留历史）；`set_weight()` 直接设定（等价于 adjust 到目标）。
3. 推进：每回合调 `decay_to(tick)`；tick 由调用方传入，模型不读墙钟。
4. 判：`level(src, dst, kind, thresholds)` 按调用方阈值表分档；`neighbors_pair()` 取「一对关系」的聚合强度。
5. 存：`snapshot()` / `restore()` / `digest()`——确定性快照，可对拍。

## 反例

- 把档位名写进模型（陌生/熟悉/紧密）→ 换域即失真。
- 查询时顺手衰减 → 查询频率改变了结果。
- tick 回退后衰减 → 强度凭空变大（回卷应 restore 快照，不是拨时间）。
- 快照丢历史或未定精度 → 两遍 digest 不同，无法对拍。

## 与其它 pattern 的关系

- `single-source-truth`：权重只存在图里一处，档位判定只读不算写。
- `dependency-direction`：图的方向就是依赖方向，衰减只作用于强度、不改变方向。
- `fail-closed-verification`：阈值表缺失时拒绝分档（而不是返回一个默认档位）。
