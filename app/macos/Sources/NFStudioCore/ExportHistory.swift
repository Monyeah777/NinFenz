import Foundation
import CommonCrypto

public struct ExportRecord: Codable, Sendable {
    public let outDir: String
    public let format: String
    public let status: String
    public let message: String
    public let at: String
    public init(outDir: String, format: String, status: String, message: String, at: String) {
        self.outDir = outDir; self.format = format; self.status = status; self.message = message; self.at = at
    }
}

public final class ExportHistory {
    private let path: String
    public init(root: String) {
        try? FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        path = (root as NSString).appendingPathComponent("export-history.json")
    }

    public func list() -> [ExportRecord] {
        guard let data = FileManager.default.contents(atPath: path) else { return [] }
        return (try? JSONDecoder().decode([ExportRecord].self, from: data)) ?? []
    }

    public func record(_ r: ExportRecord) {
        var items = list(); items.insert(r, at: 0)
        if items.count > 50 { items.removeLast(items.count - 50) }
        if let data = try? JSONEncoder().encode(items) { try? data.write(to: URL(fileURLWithPath: path)) }
    }

    public var latest: ExportRecord? { list().first }
}

public struct ExportVerify { public let file: String; public let exists: Bool; public let sha256: String }

public final class ExportVerifier {
    public init() {}
    public func verify(outDir: String, formats: [String]) -> [ExportVerify] {
        formats.map { format in
            let file = (outDir as NSString).appendingPathComponent("export-\(format).\(format)")
            let exists = FileManager.default.fileExists(atPath: file)
            return ExportVerify(file: format, exists: exists, sha256: exists ? sha(file) : "")
        }
    }
    private func sha(_ path: String) -> String {
        guard let data = FileManager.default.contents(atPath: path) else { return "" }
        var hash = [UInt8](repeating: 0, count: 32)
        data.withUnsafeBytes { _ = CC_SHA256($0.baseAddress, CC_LONG(data.count), &hash) }
        return hash.map { String(format: "%02x", $0) }.joined()
    }
}
