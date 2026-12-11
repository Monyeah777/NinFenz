import XCTest
@testable import NFStudioCore

final class FindReplaceTests: XCTestCase {
    func testLiteralAndRegex() {
        let service = FindReplaceService()
        XCTAssertEqual(service.matches("a\nb\na", options: FindOptions(pattern: "a")).count, 2)
        XCTAssertEqual(service.matches("A1\nA2", options: service.parseQuery("regex:A\\d")).count, 2)
    }

    func testHeadingAndPreview() {
        let service = FindReplaceService()
        XCTAssertEqual(service.matches("# A\n## B", options: FindOptions(pattern: "#", headingLevel: 1)).count, 1)
        let preview = service.preview("a\nb", options: FindOptions(pattern: "a"), replacement: "x")
        XCTAssertEqual(preview.count, 1)
        XCTAssertEqual(service.replaceAt("a\nb", lineIndex: 0, options: FindOptions(pattern: "a"), replacement: "x"), "x\nb")
    }
}
