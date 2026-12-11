import Foundation
import CommonCrypto

public final class BatchController {
    private let gate = DispatchSemaphore(value: 1)
    private var paused = false
    private var cancelled = false
    private let lock = NSLock()

    public init() {}

    public func pause() { lock.lock(); paused = true; lock.unlock(); gate.wait() }
    public func resume() { lock.lock(); if paused { paused = false; gate.signal() }; lock.unlock() }
    public func cancel() { lock.lock(); cancelled = true; if paused { paused = false; gate.signal() }; lock.unlock() }

    func wait() -> Bool {
        lock.lock(); if paused { lock.unlock(); gate.wait(); gate.signal(); return !cancelled }
        let result = !cancelled; lock.unlock(); return result
    }
}

public struct BatchEvent { public let at: String; public let file: String; public let status: String; public let message: String }
public struct BatchJobResult { public let results: [BatchItemResult]; public let events: [BatchEvent]; public let manifestPath: String }

public final class BatchJobService {
    private let production: ProductionService
    public init(production: ProductionService) { self.production = production }

    public func run(files: [String], outDir: String, controller: BatchController = BatchController(), maxItems: Int = 500) throws -> BatchJobResult {
        try FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)
        var results: [BatchItemResult] = []
        var events: [BatchEvent] = []
        for file in files.prefix(maxItems) {
            if !controller.wait() { break }
            let at = ISO8601DateFormatter().string(from: Date())
            do {
                let imported = try production.importFile(file)
                guard imported.ok else {
                    results.append(BatchItemResult(path: file, ok: false, message: imported.error?.message ?? "import failed"))
                    events.append(BatchEvent(at: at, file: file, status: "failed", message: "import failed")); continue
                }
                let text = (imported.result as? [String: Any])?["text"] as? String ?? ""
                let built = try production.build(title: URL(fileURLWithPath: file).deletingPathExtension().lastPathComponent, text: text)
                guard built.ok else {
                    results.append(BatchItemResult(path: file, ok: false, message: built.error?.message ?? "assemble failed"))
                    events.append(BatchEvent(at: at, file: file, status: "failed", message: "assemble failed")); continue
                }
                let exported = try production.export(title: URL(fileURLWithPath: file).deletingPathExtension().lastPathComponent, markdown: ProductionService.markdown(of: built), outDir: outDir, format: "md")
                results.append(BatchItemResult(path: file, ok: exported.ok, message: exported.ok ? "ok" : (exported.error?.message ?? "export failed")))
                events.append(BatchEvent(at: at, file: file, status: exported.ok ? "ok" : "failed", message: exported.ok ? "ok" : "export failed"))
            } catch {
                results.append(BatchItemResult(path: file, ok: false, message: error.localizedDescription))
                events.append(BatchEvent(at: at, file: file, status: "failed", message: error.localizedDescription))
            }
        }
        var items: [[String: Any]] = []
        for r in results {
            items.append(["path": r.path, "ok": r.ok, "message": r.message, "sha256": FileManager.default.contents(atPath: r.path).map { sha($0) } ?? ""])
        }
        let manifest: [String: Any] = [
            "schema": "nf-batch-manifest/1", "created_at": ISO8601DateFormatter().string(from: Date()),
            "budget": ["max_items": maxItems], "items": items,
            "events": events.map { ["at": $0.at, "file": $0.file, "status": $0.status, "message": $0.message] }
        ]
        let manifestPath = (outDir as NSString).appendingPathComponent(".nf-batch-manifest.json")
        try JSONSerialization.data(withJSONObject: manifest, options: [.prettyPrinted, .sortedKeys]).write(to: URL(fileURLWithPath: manifestPath))
        return BatchJobResult(results: results, events: events, manifestPath: manifestPath)
    }

    public func replay(manifestPath: String, outDir: String, controller: BatchController = BatchController()) throws -> BatchJobResult {
        let data = try Data(contentsOf: URL(fileURLWithPath: manifestPath))
        let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        let items = object?["items"] as? [[String: Any]] ?? []
        let paths = items.compactMap { $0["path"] as? String }.filter { FileManager.default.fileExists(atPath: $0) }
        return try run(files: paths, outDir: outDir, controller: controller)
    }

    private func sha(_ data: Data) -> String {
        var hash = [UInt8](repeating: 0, count: 32)
        data.withUnsafeBytes { _ = CC_SHA256($0.baseAddress, CC_LONG(data.count), &hash) }
        return hash.map { String(format: "%02x", $0) }.joined()
    }
}
