import XCTest
@testable import NFStudioCore

final class ExportHistoryTests: XCTestCase {
    func testRecord() {
        let root = NSTemporaryDirectory() + "/nf-export-history-" + UUID().uuidString
        let h = ExportHistory(root: root)
        h.record(ExportRecord(outDir: "out", format: "md", status: "ok", message: "x", at: "now"))
        XCTAssertEqual(h.latest?.format, "md")
    }
}
