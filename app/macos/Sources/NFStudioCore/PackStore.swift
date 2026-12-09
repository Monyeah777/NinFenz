import Foundation

public struct PackSummary: Identifiable, Sendable {
    public let id: String
    public let version: String
    public let title: String
    public let path: String
}

/// 读取 ~/NFStudio/packs 的 nf-pack.json 摘要；只读。
public final class PackStore {
    public let root: String

    public init(root: String? = nil) {
        self.root = root ?? FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("NFStudio/packs").path
    }

    public func list() -> [PackSummary] {
        guard let dirs = try? FileManager.default.contentsOfDirectory(atPath: root) else { return [] }
        return dirs.sorted().compactMap { name in
            let dir = URL(fileURLWithPath: root).appendingPathComponent(name)
            let manifest = dir.appendingPathComponent("nf-pack.json")
            guard let data = FileManager.default.contents(atPath: manifest.path),
                  let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let id = object["id"] as? String, !id.isEmpty else { return nil }
            return PackSummary(
                id: id,
                version: object["version"] as? String ?? "",
                title: object["title"] as? String ?? id,
                path: dir.path
            )
        }
    }
}
