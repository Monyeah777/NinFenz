import Foundation

/// 只读 build-incremental：比较 old/new graph outputs，不写产物。
public final class IncrementalService {
    private let client: CoreCalling

    public init(client: CoreCalling) {
        self.client = client
    }

    public func compare(oldGraphPath: String, newGraphPath: String, outDir: String? = nil) throws -> CoreResponse {
        guard let oldData = FileManager.default.contents(atPath: oldGraphPath),
              let newData = FileManager.default.contents(atPath: newGraphPath),
              let oldGraph = try JSONSerialization.jsonObject(with: oldData) as? [String: Any],
              let newGraph = try JSONSerialization.jsonObject(with: newData) as? [String: Any] else {
            return CoreResponse(ok: false, exit: 2, result: nil,
                                error: CoreError(code: "NF-E-002", message: "图解析失败", fix: "检查 JSON", exit: 2))
        }
        var payload: [String: Any] = ["old_graph": oldGraph, "new_graph": newGraph]
        if let outDir, !outDir.isEmpty { payload["out_dir"] = outDir }
        return try client.call(op: "build-incremental", payload: payload)
    }
}
