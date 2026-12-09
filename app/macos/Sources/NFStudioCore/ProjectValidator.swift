import Foundation

/// 只读 project-validate；不写回。
public final class ProjectValidator {
    private let client: CoreCalling

    public init(client: CoreCalling) {
        self.client = client
    }

    public func validate(path: String) throws -> CoreResponse {
        guard let data = FileManager.default.contents(atPath: path),
              let project = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "项目解析失败", fix: "检查 JSON", exit: 2))
        }
        return try client.call(op: "project-validate", payload: ["project": project])
    }
}
