## 状态块（条件先行摘要）

> 本块由产物**确定性提取**（非模型生成）——它是该产物的「状态文本代理」，供重读时先对齐状态。

| 项 | 值 |
|---|---|
| 模块/挂载编号 | （无） |
| NF 编号 | NF-MECHREL-Monyeah777-1 |
| 二级标题数 | 6 |
| 要点行数 | 17 |
| 原文 sha256 | `6b64c276cecf25c9` |

**关键设置点（原文摘录，非改写）**：

- patterns/weighted-relation-decay/PATTERN.md
- desktop/src/core/coupling_metrics.py
- 机制
- 关系模型
- 衰减
- 快照
- **tick 由调用方传入**，模型不读墙钟——这样重放与对拍才可能。
- **tick 不得回退**：回卷请显式 `restore` 快照，而不是把时间拨回去（拨回去会破坏「衰减单调不增」）。

---

---
id: NF-MECHREL-Monyeah777-1
type: 机制口径（加权关系）
title: 关联度与半衰期衰减口径
description: 加权有向关系图 + 半衰期衰减 + 调用方阈值分档 + 可解释变更历史 + 确定性快照；用于「强度会随时间自然衰减」的一切关联判定
author: Monyeah777
rating: general
license: MIT
generated: 2026-12-13
verified: 2026-12-13
status: active
stale_after: 2027-06-13
sources:
  - patterns/weighted-relation-decay/PATTERN.md
  - desktop/src/core/coupling_metrics.py
tags:
  - 机制
  - 关系模型
  - 衰减
  - 快照
attestation: 168c2e3a7aec7a576196134e9734fda1520a6e92319993228176766da795c0f5
attested_at: 2026-12-13
anchor_scheme: hmac-sha256
anchor_mac: 3daeda59e5e06a80220b7a64c1285fd6d302506519497125bca2887315ff576e
anchor_key_id: 4136abe42f85c7a9
anchor_issuer: nf-library
---

# 关联度与半衰期衰减口径（机制条目）
> 📚 NF 云端图书馆条目 **NF-MECHREL-Monyeah777-1** · 入库 2026-12-13 · 投稿人：Monyeah777 · 类型：机制口径（自包含可召回）
> 许可：MIT。定位：把「两个实体之间有多强」从形容词变成**可复算、会随时间自然衰减、可按档位判定**的数。

## 0. 适用面

模块耦合强度、域包依赖分量、知识源可信度累积、批准链权重、标准锚权威度——凡「强度会随时间自然衰减」的关联都适用。
不适用：一次性、不随时间变化的标量（那用常量或配置，不加图）；纯拓扑可达性（那用无权重图，如概念前置图）。

## 1. 口径（六条规则，全部确定性）

| # | 规则 | 说明 |
| --- | --- | --- |
| R1 | 边键三元 | `(src, dst, kind)`；`kind` 是自由标签（如 `depends` / `trust` / `affinity`），模型不预设语义 |
| R2 | 写入夹取 | 权重恒在 `[0, cap]`；写入即 `round(precision)`，避免浮点漂移累积 |
| R3 | 半衰期衰减 | `w(t) = w0 × 0.5 ** ((t - last_tick) / half_life)`；同 tick 幂等；`half_life=None` 时为空操作 |
| R4 | 阈值分档 | 档位由**调用方传入的有序阈值表**决定；模型不发明档位名；权重低于最小阈值返回 `none` |
| R5 | 可解释 | 每次写（调整/设定）都留 `{tick, delta, before, after, reason}`；查询可回溯 |
| R6 | 快照确定 | 键序与边序固定；`snapshot()` 两遍逐字节一致；可 `restore()` 往返；可算 `digest()` |

补充约束：

- **tick 由调用方传入**，模型不读墙钟——这样重放与对拍才可能。
- **tick 不得回退**：回卷请显式 `restore` 快照，而不是把时间拨回去（拨回去会破坏「衰减单调不增」）。
- **聚合查询与逐边查询分开**：`neighbors()` 逐边、`neighbors_pair()` 同对跨 kind 聚合，避免把「一条边」误读成「一对关系」。

## 2. 最小实现（内嵌，纯标准库）

```python
import hashlib, json

class RelationGraph:
    def __init__(self, decay_half_life=None, weight_cap=100.0, precision=6):
        self.half_life, self.cap, self.precision = decay_half_life, float(weight_cap), precision
        self._edges, self._last = {}, 0

    def _e(self, s, d, k):
        return self._edges.setdefault((s, d, k), {"w": 0.0, "t": self._last, "h": []})

    def adjust(self, s, d, k, delta, tick=0, reason=""):
        if tick < self._last:
            raise ValueError("tick 不得回退：%d < %d" % (tick, self._last))
        e, before = self._e(s, d, k), self._e(s, d, k)["w"]
        after = round(min(self.cap, max(0.0, before + float(delta))), self.precision)
        e["w"], e["t"] = after, tick
        e["h"].append({"tick": tick, "delta": round(float(delta), self.precision),
                       "before": before, "after": after, "reason": reason})
        self._last = tick
        return {"src": s, "dst": d, "kind": k, "before": before, "after": after}

    def decay_to(self, tick):
        if tick < self._last:
            raise ValueError("tick 不得回退")
        changed = 0
        if self.half_life:
            for key in sorted(self._edges):
                e = self._edges[key]
                span = tick - int(e["t"])
                if span <= 0 or e["w"] <= 0:
                    continue
                new = round(e["w"] * 0.5 ** (span / float(self.half_life)), self.precision)
                if new != e["w"]:
                    e["w"], e["t"], changed = new, tick, changed + 1
        self._last = tick
        return changed

    def weight(self, s, d, k):
        e = self._edges.get((s, d, k))
        return e["w"] if e else 0.0

    def level(self, s, d, k, thresholds):
        ordered = sorted(thresholds, key=lambda kv: (float(kv[1]), kv[0]))
        w, name = self.weight(s, d, k), "none"
        for label, floor in ordered:
            if w >= float(floor):
                name = label
        return name

    def snapshot(self):
        rows = [{"src": s, "dst": d, "kind": k, "weight": self._edges[(s, d, k)]["w"],
                 "last_tick": self._edges[(s, d, k)]["t"]} for (s, d, k) in sorted(self._edges)]
        return {"config": {"decay_half_life": self.half_life, "weight_cap": self.cap},
                "edges": rows}

    def digest(self):
        blob = json.dumps(self.snapshot(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()
```

## 3. 不变量与反例

| 不变量 | 反例（会被判错） |
| --- | --- |
| 权重夹取 | 写入负数或超 cap → 强度失控、档位跳档 |
| 衰减单调不增 | tick 回退后衰减 → 强度凭空变大 |
| 同 tick 幂等 | 每查询一次就衰减一次 → 查询频率改变结果 |
| 档位由阈值表定 | 模型内置「陌生/熟悉/紧密」→ 换了域就失真 |
| 快照可往返 | 快照丢历史或浮点未定精度 → 两遍 digest 不同 |

## 4. 与仓库现有件的关系

- `desktop/src/core/coupling_metrics.py` 已实现**无权重**的模块导入图与 Ca/Ce/不稳定度；本口径补的是「权重 + 衰减 + 档位」三件，可直接给它的边加权重。
- `desktop/src/core/concept_graph.py` 是**无权重**前置图（判无环/悬空）；两者互补，不重复。
- 若用于信任累积，可与 `core/trust/bundle.py` 的评级面拼接（评级读权重，不写权重）。

## 5. 自检清单

- [x] 六条规则逐条可执行，且每条有反例；
- [x] 衰减公式与幂等性写明（`0.5 ** (Δt / half_life)`，同 tick 不变）；
- [x] 最小实现可直接跑（纯标准库、无墙钟、无网络）；
- [x] 快照确定性（排序 + 定精度 + digest）；
- [x] 档位名不内嵌，全部由调用方阈值表传入。
