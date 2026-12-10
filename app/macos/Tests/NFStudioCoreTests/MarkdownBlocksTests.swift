import XCTest
@testable import NFStudioCore

final class MarkdownBlocksTests: XCTestCase {
    func testInsert() {
        XCTAssertTrue(MarkdownBlocks.insert("x", kind: "h1", text: "T").contains("# T"))
        XCTAssertTrue(MarkdownBlocks.insert("x", kind: "code", text: "c").contains("```"))
    }
}
