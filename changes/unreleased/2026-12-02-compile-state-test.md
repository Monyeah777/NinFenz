type: test
note: 补 `compilePlan` 的状态级判据（此前这条主路径零测试）：FakeCoreBridge 回放核心响应 + 真随包文件构造 AuthorArtifacts，断言编译成功后 plan/rawPlan/inputs/draft 都落地、失败时不留半份 plan。过程中发现两处真实的隐式契约：①能力闸首次调用会先取注册表（队列第一条必须是它）；②闸有进程内注册表缓存，用例之间不 reset 会把队列读错位（已在 @Before/@After 清）。Android JVM 756 用例 failures=0
surface: app/android
