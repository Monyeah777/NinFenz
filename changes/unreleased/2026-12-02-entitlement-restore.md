type: test
note: Pro 离线授权的**恢复路径**补判据（此前只测了纯策略）：①本地码被改过 → 验签失败即回默认层级；②有效码 → 恢复 Pro；③核心缺席（NF-E-005）→ 也回默认层级，**不沿用上次的 Pro**；④激活失败不落盘；⑤激活成功去空白后落盘并切层级；⑥停用清层级。6 条 Robolectric 用例（用可注入的 Core.bridge 回放核心响应）。Android JVM 786 用例 failures=0
surface: app/android
