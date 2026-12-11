import XCTest
@testable import NFStudioCore

final class BackupServiceTests: XCTestCase {
    func testCreateAndRestore() throws {
        let root = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("nf-backup-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: root.appendingPathComponent("projects"), withIntermediateDirectories: true)
        try "backup".write(to: root.appendingPathComponent("projects/a.txt"), atomically: true, encoding: .utf8)
        let service = BackupService()
        let zip = try service.create(root: root.path)
        XCTAssertTrue(FileManager.default.fileExists(atPath: zip))
        let restored = try service.restore(zipPath: zip)
        XCTAssertTrue(FileManager.default.fileExists(atPath: restored + "/projects/a.txt"))
    }
}
