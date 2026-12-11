import XCTest
@testable import NFStudioCore

final class BilingualAlignerTests: XCTestCase {
    func testAlign() {
        let report = BilingualAligner().analyze(source: "# A\n\na\n## B\n\nb", target: "# A\n\nA\n## B\n\nB", glossary: "a=A")
        XCTAssertEqual(report.pairs.count, 2)
        XCTAssertTrue(report.glossaryIssues.isEmpty)
    }
}
