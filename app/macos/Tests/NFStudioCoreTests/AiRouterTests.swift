import XCTest
@testable import NFStudioCore

private struct FakeAi: AiProviding {
    let ok: Bool
    func complete(system: String, prompt: String) async -> AiResult {
        ok ? AiResult(ok: true, text: "ok", error: "") : AiResult(ok: false, text: "", error: "down")
    }
}

final class AiRouterTests: XCTestCase {
    func testBudgetAndFallback() async {
        let budget = AiBudgetLedger(dailyLimit: 0.10)
        let router = AiRouter(
            models: [AiModelOption(id: "high", quality: 9, costPerCall: 0.20, latencyMs: 10),
                     AiModelOption(id: "cheap", quality: 5, costPerCall: 0.01, latencyMs: 50)],
            budget: budget,
            factory: { model in FakeAi(ok: model.id == "cheap") })
        let result = await router.complete(system: "s", prompt: "p")
        XCTAssertTrue(result.ok)
        XCTAssertEqual(budget.remaining, 0.09, accuracy: 0.0001)
    }

    func testExhaustedBudgetDoesNotCall() async {
        let budget = AiBudgetLedger(dailyLimit: 0.01)
        let router = AiRouter(models: [AiModelOption(id: "x", quality: 1, costPerCall: 0.20, latencyMs: 1)], budget: budget,
                              factory: { _ in FakeAi(ok: true) })
        let result = await router.complete(system: "s", prompt: "p")
        XCTAssertFalse(result.ok)
    }
}
