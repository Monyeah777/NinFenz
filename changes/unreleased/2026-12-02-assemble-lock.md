type: feat
note: 装配前立锁（D2 App 侧接线）：新增 `PackLockEdit` 纯函数（pack-resolve 请求体、把 lock+available 并入 assemble 请求、摘要短显、覆盖性前置提示）；`runAssemble` 在有绑定 Pack 时先 `ensurePackLock()`，锁拿不到就不装配（不带锁装配等于把版本钉死作废），锁摘要显示给用户。Rust 侧 `assemble` 已支持带锁先校验（上一提交）。新增 4 条纯函数单测。顺带修 `CcosQueueStore` 的真实 bug：id 只取毫秒时间戳，同一毫秒连续 add 会撞 id、remove 一次删两条（全量跑时暴露）——改为时间戳+序号去重，并加回归用例。Android JVM 731 用例 failures=0
surface: app/android
