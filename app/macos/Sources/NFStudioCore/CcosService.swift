import Foundation

/// CCOS 任务生成：core ccos-build-task；不执行 agent。
public final class CcosService {
    private let client: CoreCalling

    public init(client: CoreCalling) {
        self.client = client
    }

    public func importResult(taskPath: String, resultPath: String) throws -> CoreResponse {
        guard let task = readObject(taskPath), let result = readObject(resultPath) else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "任务/结果解析失败", fix: "检查 JSON", exit: 2))
        }
        return try client.call(op: "ccos-import-result", payload: ["task": task, "result": result])
    }

    public func reviewResult(taskPath: String, resultPath: String, approve: Bool, reviewer: String, note: String) throws -> CoreResponse {
        guard !reviewer.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-003", message: "reviewer/note 不能为空", fix: "补充字段", exit: 2))
        }
        guard var task = readObject(taskPath), var result = readObject(resultPath) else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "任务/结果解析失败", fix: "检查 JSON", exit: 2))
        }
        result["human_review"] = [
            "required": true,
            "state": approve ? "approved" : "rejected",
            "reviewer": reviewer,
            "note": note
        ]
        let validated = try client.call(op: "ccos-import-result", payload: ["task": task, "result": result])
        guard validated.ok else { return validated }
        let data = try JSONSerialization.data(withJSONObject: result, options: [.prettyPrinted, .sortedKeys])
        try data.write(to: URL(fileURLWithPath: resultPath), options: .atomic)
        return validated
    }

    private func readObject(_ path: String) -> [String: Any]? {
        guard let data = FileManager.default.contents(atPath: path) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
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
