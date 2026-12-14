## 状态块（条件先行摘要）

> 本块由产物**确定性提取**（非模型生成）——它是该产物的「状态文本代理」，供重读时先对齐状态。

| 项 | 值 |
|---|---|
| 模块/挂载编号 | （无） |
| NF 编号 | NF-1 |
| 二级标题数 | 7 |
| 要点行数 | 17 |
| 原文 sha256 | `d15ff8053af7a429` |

**关键设置点（原文摘录，非改写）**：

- patterns/multi-source-arbitration/PATTERN.md
- protocol/event_registry.json
- 机制
- 仲裁
- 决策
- 单次广播
- **一源一点一票**：重复提交覆盖旧票，并在记录里保留 `replaces`（旧结论），不静默替换。
- **权重不内嵌**：谁有权重、权重多少由调用方登记；口径只规定怎么算，不规定谁重。

---

---
id: NF-1
type: 机制口径（多源仲裁）
title: 多源加权仲裁与单次广播口径
description: 多个来源对同一决策点表态 → 确定性仲裁 → 唯一结论 + 理由链 + 单次广播；含否决优先、并列打破、无票不兜底三分支
author: NinFenz（NF）作者
rating: general
license: MIT
generated: 2026-12-13
verified: 2026-12-13
status: active
stale_after: 2027-06-13
sources:
  - patterns/multi-source-arbitration/PATTERN.md
  - protocol/event_registry.json
tags:
  - 机制
  - 仲裁
  - 决策
  - 单次广播
attestation: 418edd2c3a0eda8f4f12e085fa45577e984effa0ee122693a3e5a5f8a3c847c3
attested_at: 2026-12-13
anchor_scheme: hmac-sha256
anchor_mac: 0b8ea5422f0db072e462f7ac95c3217d81bc6951d75c45c1311fef0e18117f4c
anchor_key_id: 4136abe42f85c7a9
anchor_issuer: nf-library
---

# 多源加权仲裁与单次广播口径（机制条目）
> 📚 NF 云端图书馆条目 **NF-1** · 入库 2026-12-13 · 投稿人：NinFenz（NF）作者 · 类型：机制口径（自包含可召回）
> 许可：MIT（登记表同列同值；许可证门双源校验）。
> 定位：这条不是「某个域怎么写」，而是「**多个来源对同一决策点表态时，怎么得出一个可复算的结论**」。

## 0. 适用面

需要「多源表态 → 一个结论」的所有场景：门禁专家路由、发布前多签、评审多方意见聚合、跨实现一致性判定、质量分档。
不适用：单一来源直接决定的场景（那是值传递，不是仲裁）；需要保留全部候选而非择一的场景（那是排序，不是仲裁）。

## 1. 口径（五条规则，按序执行，全部确定性）

| # | 规则 | 说明 |
| --- | --- | --- |
| R1 | 否决优先 | 登记为 `veto=true` 的来源提交 `block=true` → 结论 `blocked`，赢家为空，理由列否决源 id |
| R2 | 无票不兜底 | 没有任何有效提交 → 结论 `undecided`，**不得挑默认赢家** |
| R3 | 加权分 | `weighted = round(score × weight, 6)`；同分不合并，逐源留档 |
| R4 | 排序键 | `(weighted desc, priority desc, source_id asc)` —— 第三键保证并列可复现 |
| R5 | 少数派留档 | 与赢家结论不同的来源全部进 `dissents`，不丢弃、不改写 |

补充约束：

- **一源一点一票**：重复提交覆盖旧票，并在记录里保留 `replaces`（旧结论），不静默替换。
- **权重不内嵌**：谁有权重、权重多少由调用方登记；口径只规定怎么算，不规定谁重。
- **不产文本**：只出结构化 tally 与理由串；渲染归上层，避免口径层夹带表现偏好。

## 2. 结论与事件形状

```json
{
  "schema": "nf-signal-arbiter/1",
  "point_id": "p1",
  "status": "resolved",
  "winner": "keep",
  "tally": [
    {"source": "s_high", "decision": "keep", "score": 10.0, "weight": 2.0,
     "priority": 0, "weighted": 20.0, "rationale": "", "veto": false},
    {"source": "s_low", "decision": "drop", "score": 15.0, "weight": 1.0,
     "priority": 0, "weighted": 15.0, "rationale": "", "veto": false}
  ],
  "dissents": ["drop"],
  "blockers": [],
  "reason": "加权仲裁：keep = 20.000000（来源 s_high）",
  "tick": 3,
  "digest": "sha256:…"
}
```

广播侧只发**一条**事件 `signal_resolved`（ASCII 小写蛇形，合 `^[a-z][a-z0-9_]{0,39}$`），载荷即上面的对象 + 单调 `seq_no`。这样下游只需按 `seq_no` 排序，不会被「每个来源各发一条」的事件风暴打乱。

## 3. 最小实现（内嵌，纯标准库，可直接跑）

```python
import hashlib, json

class Arbiter:
    def __init__(self, precision=6):
        self.precision = precision
        self._src, self._subs, self._seq = {}, {}, 0

    def register(self, source_id, weight=1.0, priority=0, veto=False):
        if source_id in self._src:
            raise ValueError("来源重复登记：%s" % source_id)
        self._src[source_id] = {"weight": float(weight),
                                "priority": int(priority), "veto": bool(veto)}

    def submit(self, source_id, point_id, decision, score, rationale="", block=False):
        if source_id not in self._src:
            raise ValueError("未登记来源不得提交：%s" % source_id)
        sub = self._subs.setdefault(point_id, {})
        prev = sub.get(source_id)
        sub[source_id] = {"decision": str(decision), "score": float(score),
                          "rationale": rationale, "block": bool(block),
                          "replaces": (prev or {}).get("decision")}

    def resolve(self, point_id, tick=0):
        subs = self._subs.get(point_id) or {}
        if not subs:
            return {"status": "undecided", "winner": None, "tally": [], "dissents": [],
                    "blockers": [], "reason": "无有效提交", "tick": tick}
        blockers = sorted(s for s, v in subs.items()
                          if v["block"] and self._src[s]["veto"])
        if blockers:
            return {"status": "blocked", "winner": None, "blockers": blockers,
                    "tally": self._tally(subs), "dissents": [],
                    "reason": "否决生效：%s" % "、".join(blockers), "tick": tick}
        tally = self._tally(subs)
        top = tally[0]
        tied = [r for r in tally if r["weighted"] == top["weighted"]
                and r["priority"] == top["priority"]]
        winner = sorted(tied, key=lambda r: r["source"])[0]["decision"]
        out = {"status": "resolved", "winner": winner, "tally": tally,
               "dissents": sorted({r["decision"] for r in tally
                                   if r["decision"] != winner}),
               "blockers": [], "tick": tick,
               "reason": "加权仲裁：%s = %.6f" % (winner, top["weighted"])}
        if len(tied) > 1:
            out["reason"] = "tie：%d 源同权同优先，取 id 最小者 %s" % (
                len(tied), sorted(tied, key=lambda r: r["source"])[0]["source"])
        out["digest"] = hashlib.sha256(
            json.dumps(out, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return out

    def _tally(self, subs):
        rows = [{"source": s, "decision": v["decision"], "score": v["score"],
                 "weight": self._src[s]["weight"], "priority": self._src[s]["priority"],
                 "weighted": round(v["score"] * self._src[s]["weight"], self.precision),
                 "rationale": v["rationale"], "veto": self._src[s]["veto"]}
                for s, v in subs.items()]
        rows.sort(key=lambda r: (-r["weighted"], -r["priority"], r["source"]))
        return rows
```

## 4. 不变量与反例

| 不变量 | 反例（会被判错） |
| --- | --- |
| 同输入同结论同 digest | 用字典遍历顺序或时间戳参与排序 → 两遍结果不同 |
| 否决优先于分数 | 否决源分数很低就被忽略 → 该阻断的放行了 |
| 无票不兜底 | 没提交时默认选第一个候选 → 凭空造结论 |
| 并列可复现 | 并列时取「先到的」→ 结果依赖调用顺序 |
| 少数派可追溯 | 只留赢家 → 事后无法解释「为什么不是另一个」 |

## 5. 与仓库现有件的关系

- `desktop/src/core/registry_cross.py` 查「事件有没有发布方」——那是**声明面**的唯一性；本口径补的是**表决面**的合成规则，两者不重叠。
- `desktop/src/core/gate_router.py` 按影响闭包选专家——那是**选择**（选谁跑），本口径是**合成**（跑完怎么合）。
- 事件面在册：`protocol/event_registry.json`（新增 `signal_resolved` 走 additive，append 一条即可）。

## 6. 自检清单

- [x] 五条规则逐条可执行，且每条都有对应反例；
- [x] 三分支（resolved / blocked / undecided）都有明确返回，无隐式兜底；
- [x] 最小实现可直接跑（无第三方依赖、无墙钟、无网络）；
- [x] 事件名合词法，载荷字段与 tally 行同集；
- [x] 少数派与否决源均可追溯到具体 source id。
