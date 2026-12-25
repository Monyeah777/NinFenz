# ADR-0004：按模块建立 typed model 与 ViewModel（Orders 先行）

- 状态：accepted（2026-12-25）
- 背景：A-02/A-03 前，页面直接处理 `JsonObject`/`GetValue<T>`，缺 typed 契约与 VM；一次全 UI 重写风险大，审计快照仍有 1,017 处 UI `JsonObject`、199 处 `GetValue<`、50 个页面 using System.Text.Json。
- 决策：按模块逐一迁，不一次全改。每个模块建立 typed 记录 + 带路径错误的 parser + 状态迁移 + 服务契约/VM/测试替身；页面只做控件映射与 VM 调用。业务不变量仍以 core 为准，parser 只做结构与枚举校验。Orders 先行，随后 Candidates / ComboWorkbench / Dataset / Diff / FormTemplates / ObjectModeler。
- 后果：OrdersPage 353→150 行；typed 域扩展为 8 个（Orders 含 List/Detail VM 与 FakeOrdersService）；UI 仍有 1,017 处 JsonObject，A-02/A-03 只能记 partial，不能写全量退场。typed 测试为领域/VM 行为断言 + 静态锚点，不是 WinUI 点击 E2E。
- 证据：app/windows/src/NFStudio.App.Core/Domain/Orders/（OrderId、OrderState、OrderView、OrderParser、OrderTransitions、OrderDetailView、OrderServiceContracts、OrderListViewModel、OrderDetailViewModel、FakeOrdersService）；Domain/{Candidates,ComboWorkbench,Dataset,Diff,FormTemplates,ObjectModeler}/；app/windows/tests/NFStudio.App.Core.Tests/{OrderDomainTests,OrderViewModelTests}.cs；app/tests/test_windows_orders_typed_view.py；SUBAGENT-A02A03-REPORT.md。
