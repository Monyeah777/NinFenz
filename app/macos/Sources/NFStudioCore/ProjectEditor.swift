import Foundation

/// 项目评审写回：canonical 前像 → history → project-validate → 原子写。
public final class ProjectEditor {
    private let client: CoreCalling

    public init(client: CoreCalling) {
        self.client = client
    }

    public func review(path: String, approve: Bool, reviewer: String, note: String) throws -> CoreResponse {
        if reviewer.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-003", message: "评审人不能为空", fix: "填写 reviewer", exit: 2))
        }
        if note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-003", message: "评审意见不能为空", fix: "填写 note", exit: 2))
        }
        let url = URL(fileURLWithPath: path).standardizedFileURL
        guard let data = FileManager.default.contents(atPath: url.path),
              var root = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "项目解析失败", fix: "检查 JSON", exit: 2))
        }
        let canonical = try client.call(op: "canonical", payload: ["value": root])
        guard canonical.ok, let canonicalObject = canonical.result as? [String: Any],
              let digest = canonicalObject["digest"] as? String, !digest.isEmpty else { return canonical }

        root["status"] = approve ? "reviewed" : (root["status"] as? String ?? "authoring")
        root["review"] = [
            "state": approve ? "approved" : "rejected",
            "reviewer": reviewer,
            "note": note,
            "subject_digest": digest
        ]
        var history = root["history"] as? [[String: Any]] ?? []
        history.append([
            "op": "review",
            "at": ISO8601DateFormatter().string(from: Date()),
            "digest": digest
        ])
        root["history"] = history

        let validated = try client.call(op: "project-validate", payload: ["project": root])
        guard validated.ok else { return validated }

        let output = try JSONSerialization.data(withJSONObject: root, options: [.prettyPrinted, .sortedKeys])
        let dir = url.deletingLastPathComponent()
        let temp = dir.appendingPathComponent(".nf-project-\(UUID().uuidString).json")
        try output.write(to: temp, options: .atomic)
        _ = try FileManager.default.replaceItemAt(url, withItemAt: temp)
        return CoreResponse(ok: true, exit: 0, result: ["path": url.path, "project": root], error: nil)
    }
}
