import Foundation

/// 本机备份：用系统 ditto 打 zip；不含云端/加密。
public final class BackupService {
    public init() {}

    public func create(root: String) throws -> String {
        let outDir = URL(fileURLWithPath: root).deletingLastPathComponent()
            .appendingPathComponent("NFStudio-backups")
        try FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        let path = outDir.appendingPathComponent("NFStudio-\(formatter.string(from: Date())).zip").path
        try run("/usr/bin/ditto", ["-c", "-k", "--sequesterRsrc", root, path])
        return path
    }

    public func restore(zipPath: String) throws -> String {
        let dest = URL(fileURLWithPath: zipPath).deletingLastPathComponent()
            .appendingPathComponent("restore-" + UUID().uuidString.prefix(8)).path
        try FileManager.default.createDirectory(atPath: dest, withIntermediateDirectories: true)
        try run("/usr/bin/ditto", ["-x", "-k", zipPath, dest])
        return dest
    }

    private func run(_ tool: String, _ arguments: [String]) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: tool)
        process.arguments = arguments
        let pipe = Pipe()
        process.standardError = pipe
        try process.run()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            throw NSError(domain: "NFStudioCore", code: Int(process.terminationStatus), userInfo: [
                NSLocalizedDescriptionKey: String(data: data, encoding: .utf8) ?? "ditto failed"
            ])
        }
    }
}
