import XCTest
@testable import NFStudioCore

final class BatchJobTests: XCTestCase {
    func testManifest() throws {
        let path = ProcessInfo.processInfo.environment["NF_CORE_DYLIB"] ?? "../target/release/libnf_app_core.dylib"
        let client = try CoreClient(libraryPath: path)
        let root = NSTemporaryDirectory() + "/nf-batch-test-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        try "# A\n\nhello".write(toFile: root + "/a.md", atomically: true, encoding: .utf8)
        let result = try BatchJobService(production: ProductionService(client: client)).run(files: [root + "/a.md"], outDir: root + "/out")
        XCTAssertEqual(result.results.count, 1)
        XCTAssertTrue(FileManager.default.fileExists(atPath: result.manifestPath))
    }
}
