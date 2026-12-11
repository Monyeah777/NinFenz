import Foundation
import CommonCrypto

public struct DeliveryResult {
    public let ok: Bool
    public let packagePath: String
    public let manifestPath: String
    public let message: String
}

/// 可复现交付包：多格式 + manifest + 内容哈希；不联网。
public final class DeliveryService {
    private let production: ProductionService

    public init(production: ProductionService) {
        self.production = production
    }

    public func create(title: String, markdown: String, root: String, formats: [String], cover: String = "") throws -> DeliveryResult {
        let stamp = ISO8601DateFormatter().string(from: Date()).replacingOccurrences(of: ":", with: "-")
        let packageDir = (root as NSString).appendingPathComponent("deliveries/NF-\(stamp)")
        try FileManager.default.createDirectory(atPath: packageDir, withIntermediateDirectories: true)
        let temp = (root as NSString).deletingLastPathComponent + "/.nf-delivery-tmp-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: temp, withIntermediateDirectories: true)
        var files: [[String: String]] = []
        for format in Array(Set(formats)).sorted() {
            _ = try production.export(title: title, markdown: markdown, outDir: temp, format: format)
            let enumerator = FileManager.default.enumerator(atPath: temp)
            for case let relative as String in enumerator ?? FileManager.default.enumerator(atPath: temp)! {
                let source = (temp as NSString).appendingPathComponent(relative)
                var isDir: ObjCBool = false
                if FileManager.default.fileExists(atPath: source, isDirectory: &isDir), isDir.boolValue { continue }
                let target = (packageDir as NSString).appendingPathComponent(relative)
                try FileManager.default.createDirectory(atPath: (target as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
                if FileManager.default.fileExists(atPath: target) { try? FileManager.default.removeItem(atPath: target) }
                try FileManager.default.copyItem(atPath: source, toPath: target)
                files.append(["path": relative, "sha256": sha(source)])
                try? FileManager.default.removeItem(atPath: source)
            }
        }
        let manifest: [String: Any] = [
            "schema": "nf-delivery/1",
            "title": title,
            "cover": cover,
            "version": "0.4.0-preview.2",
            "formats": Array(Set(formats)).sorted(),
            "files": files
        ]
        let manifestPath = (packageDir as NSString).appendingPathComponent("manifest.json")
        try JSONSerialization.data(withJSONObject: manifest, options: [.prettyPrinted, .sortedKeys]).write(to: URL(fileURLWithPath: manifestPath))
        let zip = (root as NSString).appendingPathComponent("deliveries/NF-\(stamp).zip")
        try run("/usr/bin/ditto", ["-c", "-k", "--keepParent", packageDir, zip])
        return DeliveryResult(ok: true, packagePath: zip, manifestPath: manifestPath, message: "\(files.count) 个文件")
    }

    public func history(root: String) -> [String] {
        let dir = (root as NSString).appendingPathComponent("deliveries")
        return ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).sorted(by: >).map { (dir as NSString).appendingPathComponent($0) }
    }

    private func sha(_ path: String) -> String {
        guard let data = FileManager.default.contents(atPath: path) else { return "" }
        var hash = [UInt8](repeating: 0, count: 32)
        data.withUnsafeBytes { _ = CC_SHA256($0.baseAddress, CC_LONG(data.count), &hash) }
        return hash.map { String(format: "%02x", $0) }.joined()
    }

    private func run(_ path: String, _ args: [String]) throws {
        let p = Process(); p.executableURL = URL(fileURLWithPath: path); p.arguments = args
        try p.run(); p.waitUntilExit()
        if p.terminationStatus != 0 { throw NSError(domain: "NFDelivery", code: Int(p.terminationStatus)) }
    }
}
