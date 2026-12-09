import Foundation

/// CCOS 任务生成：core ccos-build-task；不执行 agent。
public final class CcosService {
    private let client: CoreCalling

    public init(client: CoreCalling) {
        self.client = client
    }

    public func buildTask(projectPath: String, taskId: String, createdAt: String, maxSeconds: Int) throws -> CoreResponse {
        let url = URL(fileURLWithPath: projectPath).standardizedFileURL
        guard let data = FileManager.default.contents(atPath: url.path),
              let project = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "项目解析失败", fix: "检查 JSON", exit: 2))
        }
        let response = try client.call(op: "ccos-build-task", payload: [
            "project": project,
            "task_id": taskId,
            "created_at": createdAt,
            "budget": ["max_tokens": 4000, "max_chars": 8000, "max_seconds": maxSeconds]
        ])
        guard response.ok, let task = response.result as? [String: Any] else { return response }
        let dir = url.deletingLastPathComponent().appendingPathComponent("ccos/tasks")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let out = try JSONSerialization.data(withJSONObject: task, options: [.prettyPrinted, .sortedKeys])
        try out.write(to: dir.appendingPathComponent(taskId + ".json"), options: .atomic)
        return response
    }
}
