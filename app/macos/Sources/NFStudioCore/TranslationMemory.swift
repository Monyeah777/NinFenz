import Foundation

public struct TranslationEntry: Codable, Sendable {
    public let source: String
    public let target: String
    public let language: String
    public let updatedAt: String
}

public final class TranslationMemory {
    private let path: String
    private var entries: [TranslationEntry] = []

    public init(root: String) {
        try? FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        path = (root as NSString).appendingPathComponent("translation-memory.json")
        if let data = FileManager.default.contents(atPath: path) { entries = (try? JSONDecoder().decode([TranslationEntry].self, from: data)) ?? [] }
    }

    public func lookup(_ source: String, language: String) -> String? {
        entries.first { $0.language == language && $0.source == source }?.target
    }

    public func remember(_ source: String, target: String, language: String) {
        entries.removeAll { $0.language == language && $0.source == source }
        entries.insert(TranslationEntry(source: source, target: target, language: language, updatedAt: ISO8601DateFormatter().string(from: Date())), at: 0)
        if entries.count > 500 { entries.removeLast(entries.count - 500) }
        if let data = try? JSONEncoder().encode(entries) { try? data.write(to: URL(fileURLWithPath: path)) }
    }

    public var count: Int { entries.count }
}
