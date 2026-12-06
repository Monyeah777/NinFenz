type: fix
note: 真机暴露的两个产品级问题：①**能力闸会把 App 变砖**——旧 .so 没有 `capability-list` 时闸拿不到注册表，fail-closed 连只读的 `graph-compile` 都拦，整个 App 只会报 NF-E-005。改为「降级放行 + `degraded` 标记」（判据不成立时拦掉一切比降级明示更糟）；用例从"必须拒绝"改成"必须放行且标记"。②**升级安装不补装产线包**——onboarding 只出现一次，旧用户装过 demo-pack 后 creator-pack 永远不落盘（真机实测目录为空）。新增 `SampleSeeder.expectedVersion()` 与启动时一次性自动补装（版本不符才装，避免每次启动复制 8MB）。Android debug 826 用例 0 失败
surface: app/android
