import Foundation

/// 只读 agent-plan-check；不执行 agent。
public final class AgentService {
    private let client: CoreCalling

    public init(client: CoreCalling) {
        self.client = client
    }

    public func checkPlan(path: String) throws -> CoreResponse {
        guard let data = FileManager.default.contents(atPath: path),
              let plan = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "计划解析失败", fix: "检查 JSON", exit: 2))
        }
        return try client.call(op: "agent-plan-check", payload: ["plan": plan])
    }

    public func executePlan(path: String, maxSteps: Int = 10) throws -> CoreResponse {
        guard let data = FileManager.default.contents(atPath: path),
              let plan = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "计划解析失败", fix: "检查 JSON", exit: 2))
        }
        return try client.call(op: "agent-plan-execute", payload: ["plan": plan, "max_steps": maxSteps])
    }
}
