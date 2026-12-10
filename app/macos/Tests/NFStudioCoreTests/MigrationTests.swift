import XCTest
@testable import NFStudioCore

final class MigrationTests: XCTestCase {
    func testDraftToDoc() throws {
        let root = NSTemporaryDirectory() + "/nf-migration-test-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: true)
        let doc = root + "/draft.json"
        try #"{"schema":"nf-draft/1","id":"dr_x","title":"T","lang":"zh","digest":"0000000000000000000000000000000000000000000000000000000000000000","blocks":[{"id":"b_x","type":"paragraph","text":"hi"}]}"#
            .write(toFile: doc, atomically: true, encoding: .utf8)
        let client = try CoreClient(libraryPath: ProcessInfo.processInfo.environment["NF_CORE_DYLIB"] ?? "../target/release/libnf_app_core.dylib")
        let service = MigrationService(client: client)
        let plan = try service.plan(from: "nf-draft/1", to: "nf-doc/1")
        XCTAssertTrue(plan.ok)
        let planObject = (plan.result as? [String: Any])?["plan"] ?? [:]
        let applied = try service.apply(plan: planObject, docPath: doc, confirm: true)
        XCTAssertTrue(applied.ok)
    }
}
