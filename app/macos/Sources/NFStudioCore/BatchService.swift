import Foundation

public struct BatchItemResult: Sendable {
    public let path: String
    public let ok: Bool
    public let message: String
}

/// 桌面批量：每个文件独立 import→assemble→export；单项失败不阻断。
public final class BatchService {
    private let service: ProductionService

    public init(service: ProductionService) {
        self.service = service
    }

    public func run(files: [String], outDir: String) -> [BatchItemResult] {
        try? FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)
        var results: [BatchItemResult] = []
        for path in files {
            do {
                let imported = try service.importFile(path)
                guard imported.ok else {
                    results.append(BatchItemResult(path: path, ok: false, message: imported.error?.message ?? "import failed"))
                    continue
                }
                let text: String
                if let object = imported.result as? [String: Any], let value = object["text"] as? String {
                    text = value
                } else {
                    text = try String(contentsOfFile: path, encoding: .utf8)
                }
                let title = URL(fileURLWithPath: path).deletingPathExtension().lastPathComponent
                let built = try service.build(title: title, text: text)
                guard built.ok else {
                    results.append(BatchItemResult(path: path, ok: false, message: built.error?.message ?? "assemble failed"))
                    continue
                }
                let exported = try service.export(title: title, markdown: ProductionService.markdown(of: built), outDir: outDir)
                results.append(BatchItemResult(path: path, ok: exported.ok, message: exported.ok ? "ok" : (exported.error?.message ?? "export failed")))
            } catch {
                results.append(BatchItemResult(path: path, ok: false, message: error.localizedDescription))
            }
        }
        return results
    }
}
