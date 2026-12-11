import Foundation

public final class MigrationService {
    private let client: CoreCalling

    public init(client: CoreCalling) {
        self.client = client
    }

    public func plan(from: String, to: String) throws -> CoreResponse {
        try client.call(op: "migrate-plan", payload: ["from_schema": from, "to_schema": to])
    }

    public func apply(plan: Any, docPath: String, confirm: Bool) throws -> CoreResponse {
        guard let data = FileManager.default.contents(atPath: docPath),
              let doc = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "文档解析失败", fix: "检查 JSON", exit: 2))
        }
        return try client.call(op: "migrate-apply", payload: ["plan": plan, "doc": doc, "confirm": confirm])
    }
}
