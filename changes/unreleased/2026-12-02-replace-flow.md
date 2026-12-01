type: refactor
note: 替换结果三分类抽成纯函数 `ReplaceFlow.classify`（Merged / NeedsDecision / Failed），`applyCandidate` 改用它：结构化 conflicts → 弹裁决、普通失败 → 错误、成功但无 result → 失败（不当成功）。补 4 条单测，钉住「别把冲突当失败、别把失败当冲突去问人」。Android JVM 754 用例 failures=0
surface: app/android
