import Foundation
import CommonCrypto

public struct PortableReport {
    public let ok: Bool
    public let message: String
    public let conflicts: [String]
}

/// 本地优先 portable 导出/导入/合并；使用系统 ditto，不联网。
public final class PortableService {
    private let manifestName = ".nf-portable.json"
    private let baseName = ".nf-sync-base.json"

    public init() {}

    public func export(root: String, zipPath: String) throws -> String {
        let temp = try makeTemp(prefix: "nf-portable-")
        try copyTree(from: root, to: temp)
        try writeManifest(temp)
        if FileManager.default.fileExists(atPath: zipPath) { try FileManager.default.removeItem(atPath: zipPath) }
        try run("/usr/bin/ditto", ["-c", "-k", "--sequesterRsrc", "--keepParent", temp, zipPath])
        return zipPath
    }

    public func importBundle(zipPath: String, root: String, overwrite: Bool = false) throws -> PortableReport {
        let temp = try makeTemp(prefix: "nf-portable-in-")
        try run("/usr/bin/ditto", ["-x", "-k", zipPath, temp])
        let source = try manifestRoot(temp)
        let manifest = try readManifest(source)
        var conflicts: [String] = []
        var base = readBase(root)
        for (relative, hash) in manifest {
            let target = (root as NSString).appendingPathComponent(relative)
            if FileManager.default.fileExists(atPath: target) {
                if sha(target) == hash { base[relative] = hash; continue }
                conflicts.append(relative)
                if !overwrite { continue }
            }
            try copyFile(source, relative, target)
            base[relative] = hash
        }
        writeBase(root, base)
        return PortableReport(ok: true, message: overwrite ? "已导入/覆盖" : "已导入；冲突项跳过", conflicts: conflicts)
    }

    public func merge(zipPath: String, root: String) throws -> PortableReport {
        let temp = try makeTemp(prefix: "nf-portable-mg-")
        try run("/usr/bin/ditto", ["-x", "-k", zipPath, temp])
        let source = try manifestRoot(temp)
        let manifest = try readManifest(source)
        var conflicts: [String] = []
        var base = readBase(root)
        for (relative, remoteHash) in manifest {
            let target = (root as NSString).appendingPathComponent(relative)
            if !FileManager.default.fileExists(atPath: target) {
                try copyFile(source, relative, target)
                base[relative] = remoteHash
                continue
            }
            let localHash = sha(target)
            if localHash == remoteHash { base[relative] = remoteHash; continue }
            let baseHash = base[relative] ?? ""
            if baseHash == remoteHash { continue }
            if baseHash == localHash || baseHash.isEmpty {
                try copyFile(source, relative, target)
                base[relative] = remoteHash
                continue
            }
            let backup = (root as NSString).appendingPathComponent("backups/portable/\(Int(Date().timeIntervalSince1970))/\(relative)")
            try FileManager.default.createDirectory(atPath: (backup as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
            try? FileManager.default.removeItem(atPath: backup)
            try FileManager.default.copyItem(atPath: target, toPath: backup)
            try copyFile(source, relative, target)
            base[relative] = remoteHash
            conflicts.append(relative)
        }
        writeBase(root, base)
        return PortableReport(ok: true, message: "三向本地优先合并；冲突前已备份", conflicts: conflicts)
    }

    private func makeTemp(prefix: String) throws -> String {
        let dir = (NSTemporaryDirectory() as NSString).appendingPathComponent(prefix + UUID().uuidString)
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        return dir
    }

    private func copyTree(from root: String, to target: String) throws {
        let e = FileManager.default.enumerator(atPath: root)!
        for case let relative as String in e {
            if relative.hasPrefix("backups/") { continue }
            var isDir: ObjCBool = false
            if FileManager.default.fileExists(atPath: (root as NSString).appendingPathComponent(relative), isDirectory: &isDir), isDir.boolValue { continue }
            try copyFile(root, relative, (target as NSString).appendingPathComponent(relative))
        }
    }

    private func copyFile(_ root: String, _ relative: String, _ target: String) throws {
        try FileManager.default.createDirectory(atPath: (target as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        if FileManager.default.fileExists(atPath: target) { try FileManager.default.removeItem(atPath: target) }
        try FileManager.default.copyItem(atPath: (root as NSString).appendingPathComponent(relative), toPath: target)
    }

    private func writeManifest(_ root: String) throws {
        var files: [String: String] = [:]
        let e = FileManager.default.enumerator(atPath: root)!
        for case let relative as String in e {
            if relative.hasPrefix("backups/") || relative == manifestName { continue }
            var isDir: ObjCBool = false
            if FileManager.default.fileExists(atPath: (root as NSString).appendingPathComponent(relative), isDirectory: &isDir), isDir.boolValue { continue }
            files[relative] = sha((root as NSString).appendingPathComponent(relative))
        }
        let data = try JSONSerialization.data(withJSONObject: ["schema": "nf-portable/1", "files": files], options: [.sortedKeys])
        try data.write(to: URL(fileURLWithPath: (root as NSString).appendingPathComponent(manifestName)))
    }

    private func readManifest(_ root: String) throws -> [String: String] {
        let data = try Data(contentsOf: URL(fileURLWithPath: (root as NSString).appendingPathComponent(manifestName)))
        let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        return object?["files"] as? [String: String] ?? [:]
    }

    private func readBase(_ root: String) -> [String: String] {
        guard let data = FileManager.default.contents(atPath: (root as NSString).appendingPathComponent(baseName)),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: String] else { return [:] }
        return object
    }

    private func writeBase(_ root: String, _ map: [String: String]) {
        guard let data = try? JSONSerialization.data(withJSONObject: map, options: [.sortedKeys]) else { return }
        try? data.write(to: URL(fileURLWithPath: (root as NSString).appendingPathComponent(baseName)))
    }

    private func manifestRoot(_ temp: String) throws -> String {
        if FileManager.default.fileExists(atPath: (temp as NSString).appendingPathComponent(manifestName)) { return temp }
        let children = try FileManager.default.contentsOfDirectory(atPath: temp)
        for child in children {
            let candidate = (temp as NSString).appendingPathComponent(child)
            if FileManager.default.fileExists(atPath: (candidate as NSString).appendingPathComponent(manifestName)) { return candidate }
        }
        throw NSError(domain: "NFPortable", code: 1, userInfo: [NSLocalizedDescriptionKey: "bundle 缺 manifest"])
    }

    private func sha(_ path: String) -> String {
        guard let data = FileManager.default.contents(atPath: path) else { return "" }
        var hash = [UInt8](repeating: 0, count: 32)
        data.withUnsafeBytes { _ = CC_SHA256($0.baseAddress, CC_LONG(data.count), &hash) }
        return hash.map { String(format: "%02x", $0) }.joined()
    }

    private func run(_ path: String, _ args: [String]) throws {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        try p.run()
        p.waitUntilExit()
        if p.terminationStatus != 0 { throw NSError(domain: "NFPortable", code: Int(p.terminationStatus)) }
    }
}
