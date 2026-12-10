import XCTest
@testable import NFStudioCore

final class PortableTests: XCTestCase {
    func testExportImportAndConflict() throws {
        let base = NSTemporaryDirectory() + "/nf-portable-test-" + UUID().uuidString
        let root = base + "/root"
        try FileManager.default.createDirectory(atPath: root + "/projects", withIntermediateDirectories: true)
        try "portable".write(toFile: root + "/projects/p.md", atomically: true, encoding: .utf8)
        let zip = base + "/bundle.zip"
        let service = PortableService()
        _ = try service.export(root: root, zipPath: zip)
        XCTAssertTrue(FileManager.default.fileExists(atPath: zip))

        let imported = base + "/imported"
        try FileManager.default.createDirectory(atPath: imported, withIntermediateDirectories: true)
        let report = try service.importBundle(zipPath: zip, root: imported)
        XCTAssertTrue(report.conflicts.isEmpty)
        XCTAssertEqual(try String(contentsOfFile: imported + "/projects/p.md", encoding: .utf8), "portable")

        try "local".write(toFile: imported + "/projects/p.md", atomically: true, encoding: .utf8)
        XCTAssertEqual(try service.importBundle(zipPath: zip, root: imported).conflicts.count, 1)
        XCTAssertEqual(try service.merge(zipPath: zip, root: imported).conflicts.count, 1)
        XCTAssertEqual(try String(contentsOfFile: imported + "/projects/p.md", encoding: .utf8), "portable")
    }
}
