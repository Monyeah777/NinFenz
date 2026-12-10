import XCTest
@testable import NFStudioCore

final class JobStoreTests: XCTestCase {
    func testPersistAndRun() throws {
        let path = ProcessInfo.processInfo.environment["NF_CORE_DYLIB"] ?? "../target/release/libnf_app_core.dylib"
        let client = try CoreClient(libraryPath: path)
        let root = NSTemporaryDirectory() + "/nf-job-test-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        try "# A\n\nhello".write(toFile: root + "/a.md", atomically: true, encoding: .utf8)
        let store = JobStore(root: root)
        let job = JobRecord(title: "j", outDir: root + "/out", files: [root + "/a.md"])
        let result = BoardJobService(batch: BatchJobService(production: ProductionService(client: client)), store: store).run(job)
        XCTAssertEqual(result.status, "done")
        XCTAssertEqual(store.list().count, 1)
    }
}

final class JobReplayTests: XCTestCase {
    func testReplay() throws {
        let path = ProcessInfo.processInfo.environment["NF_CORE_DYLIB"] ?? "../target/release/libnf_app_core.dylib"
        let client = try CoreClient(libraryPath: path)
        let root = NSTemporaryDirectory() + "/nf-job-replay-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        try "# A".write(toFile: root + "/a.md", atomically: true, encoding: .utf8)
        let store = JobStore(root: root)
        let job = JobRecord(title: "j", outDir: root + "/out", files: [root + "/a.md"])
        let service = BoardJobService(batch: BatchJobService(production: ProductionService(client: client)), store: store)
        let done = service.run(job)
        XCTAssertEqual(service.replay(done).status, "done")
    }
}
