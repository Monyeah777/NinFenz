import Foundation

public struct AiModelOption: Sendable {
    public let id: String
    public let quality: Int
    public let costPerCall: Double
    public let latencyMs: Int
    public init(id: String, quality: Int, costPerCall: Double, latencyMs: Int) {
        self.id = id; self.quality = quality; self.costPerCall = costPerCall; self.latencyMs = latencyMs
    }
}

/// 本机日预算；不持久化，不联网。
public final class AiBudgetLedger {
    public let dailyLimit: Double
    private var day: Date
    private var spent: Double = 0

    public init(dailyLimit: Double, now: Date = Date()) {
        self.dailyLimit = dailyLimit
        self.day = now
    }

    public var remaining: Double {
        roll(); return max(0, dailyLimit - spent)
    }

    public func canSpend(_ cost: Double) -> Bool { cost <= remaining }

    public func record(_ cost: Double) {
        roll(); spent += cost
    }

    private func roll() {
        let today = Calendar.current.startOfDay(for: Date())
        if today != day { day = today; spent = 0 }
    }
}

/// 可选模型路由：质量/成本/延迟 Pareto，失败回退；预算不足即停。
public final class AiRouter {
    private let models: [AiModelOption]
    private let budget: AiBudgetLedger
    private let factory: (AiModelOption) -> AiProviding

    public init(models: [AiModelOption], budget: AiBudgetLedger, factory: @escaping (AiModelOption) -> AiProviding) {
        self.models = models
        self.budget = budget
        self.factory = factory
    }

    public func complete(system: String, prompt: String) async -> AiResult {
        let candidates = models
            .sorted { a, b in
                if a.quality != b.quality { return a.quality > b.quality }
                if a.costPerCall != b.costPerCall { return a.costPerCall < b.costPerCall }
                return a.latencyMs < b.latencyMs
            }
            .filter { budget.canSpend($0.costPerCall) }
        guard !candidates.isEmpty else {
            return AiResult(ok: false, text: "", error: "日预算不足/没有可用模型；未发请求。")
        }
        var errors: [String] = []
        for model in candidates {
            let result = await factory(model).complete(system: system, prompt: prompt)
            if result.ok {
                budget.record(model.costPerCall)
                return result
            }
            errors.append(model.id + ": " + result.error)
        }
        return AiResult(ok: false, text: "", error: "所有模型失败；" + errors.joined(separator: " | "))
    }
}
