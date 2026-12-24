# ADR-0001：ServiceGraph 用不可变 ServiceCatalog + Volatile 原子发布

- 状态：accepted（2026-12-24）
- 背景：AppServices.EnsureCore 一度逐条写 63 个 static 服务属性，并发读者可能看到全 null → 部分非 null 的半发布状态。
- 决策：新增 ServiceCatalog 快照；ServiceGraph 每个属性 = Volatile.Read(ref _catalog).X；构造期修改 next.*，全部完成后一次 Volatile.Write 发布；fault-inject 也发布带 Error 的快照。
- 后果：读者只看到 全 null 或 完整 catalog 两态（或有意 Error 的 fail-closed 快照）；避免锁；发布前构建代码不再持有「写到一半」的共享状态。
- 证据：app/windows/src/NFStudio.App/ServiceCatalog.cs、ServiceGraph.cs；test_windows_quality_ratchet.py::test_servicegraph_atomic_catalog_publish。
