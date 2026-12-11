import Foundation

public struct ProjectSummary: Identifiable, Sendable {
    public let id: String
    public let title: String
    public let status: String
    public let path: String
}

/// 读取 ~/NFStudio/projects 的 nf-project/1 摘要；只读。
public final class ProjectStore {
    public let root: String

    public init(root: String? = nil) {
        self.root = root ?? FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("NFStudio/projects").path
    }

    public func refs(path: String) -> [(slot: String, id: String, version: String)] {
        guard let data = FileManager.default.contents(atPath: path),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let refs = root["refs"] as? [String: Any] else { return [] }
        return refs.sorted { $0.key < $1.key }.map { key, value in
            let object = value as? [String: Any] ?? [:]
            return (slot: key, id: object["id"] as? String ?? "", version: object["version"] as? String ?? "")
        }
    }

    public func assets(path: String) -> [(name: String, bytes: Int)] {
        let dir = URL(fileURLWithPath: path).deletingLastPathComponent()
        guard let names = try? FileManager.default.contentsOfDirectory(atPath: dir.path) else { return [] }
        return names.filter { !$0.hasSuffix(".nfproject.json") }.sorted().compactMap { name in
            let full = dir.appendingPathComponent(name).path
            let attrs = try? FileManager.default.attributesOfItem(atPath: full)
            return (name: name, bytes: (attrs?[.size] as? Int) ?? 0)
        }
    }

    public func history(path: String) -> [(op: String, at: String, digest: String)] {
        guard let data = FileManager.default.contents(atPath: path),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let items = root["history"] as? [[String: Any]] else { return [] }
        return items.map { (
            op: $0["op"] as? String ?? "",
            at: $0["at"] as? String ?? "",
            digest: $0["digest"] as? String ?? ""
        ) }
    }

    public func list() -> [ProjectSummary] {
        guard let files = try? FileManager.default.contentsOfDirectory(atPath: root) else { return [] }
        return files.filter { $0.hasSuffix(".nfproject.json") }.sorted().compactMap { name in
            let path = URL(fileURLWithPath: root).appendingPathComponent(name).path
            guard let data = FileManager.default.contents(atPath: path),
                  let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let id = object["id"] as? String, !id.isEmpty else { return nil }
            return ProjectSummary(
                id: id,
                title: object["title"] as? String ?? "",
                status: object["status"] as? String ?? "",
                path: path
            )
        }
    }
}
