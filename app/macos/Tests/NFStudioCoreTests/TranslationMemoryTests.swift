import XCTest
@testable import NFStudioCore

final class TranslationMemoryTests: XCTestCase {
    func testRememberLookup() {
        let root = NSTemporaryDirectory() + "/nf-tm-" + UUID().uuidString
        let tm = TranslationMemory(root: root)
        tm.remember("a", target: "b", language: "English")
        XCTAssertEqual(tm.lookup("a", language: "English"), "b")
        XCTAssertEqual(tm.count, 1)
    }
}
