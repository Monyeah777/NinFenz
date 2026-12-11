import XCTest
@testable import NFStudioCore

final class TextValidationTests: XCTestCase {
    func testAnalyzeAndFix() {
        let report = TextValidationService().analyze("# A\n\n" + String(repeating: "长", count: 120) + "  x")
        XCTAssertTrue((0...100).contains(report.score))
        XCTAssertFalse(report.stats.isEmpty)
        XCTAssertEqual(TextValidationService().fix("a  b\n\n\n"), "a b\n")
    }
}
