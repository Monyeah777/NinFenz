import Foundation

public struct RecipeSummary: Identifiable, Sendable {
    public let id: String
    public let title: String
    public let version: String
}

/// 读取 ~/NFStudio/recipes/*.json；只读，不执行配方。
public final class RecipeStore {
    public let root: String

    public init(root: String? = nil) {
        self.root = root ?? FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("NFStudio/recipes").path
    }

    public func list() -> [RecipeSummary] {
        guard let files = try? FileManager.default.contentsOfDirectory(atPath: root) else { return [] }
        return files.filter { $0.hasSuffix(".json") }.sorted().compactMap { name in
            let path = URL(fileURLWithPath: root).appendingPathComponent(name).path
            guard let data = FileManager.default.contents(atPath: path),
                  let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let id = object["id"] as? String, !id.isEmpty else { return nil }
            return RecipeSummary(id: id, title: object["title"] as? String ?? id, version: object["version"] as? String ?? "")
        }
    }
}
