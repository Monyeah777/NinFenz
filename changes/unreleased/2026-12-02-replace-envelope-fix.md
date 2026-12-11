type: fix
note: 修一个 App 侧真断点：`plan-replace` 的返回是 `{schema, digest_…, plan}` 外壳，`applyCandidate` 却把**外壳当计划**去 `PlanModel.parse`——必然解析失败，异常被 catch 成"换模块失败"，于是 App 里的「换模块」从来没有真正生效过（计划始终是旧的）。修法：`ReplaceFlow.classify` 的 Merged 携带 `result.plan`，action 直接用它；`rawPlan` 也存计划本身而不是外壳。新增 3 条状态级用例（成功写回/冲突不动计划/立锁失败不调 assemble），其中第一条正是抓到这个 bug 的
surface: app/android
