import XCTest
@testable import NFStudioCore

final class OutlineAnalyzerTests: XCTestCase {
    func testStatsAndGenerate() {
        let md = "# A\n\na\n## B\n\nb"
        let stats = OutlineAnalyzer().analyze(md)
        XCTAssertEqual(stats.sections, 2)
        XCTAssertTrue(stats.balance > 0 && stats.balance <= 1)
        XCTAssertTrue(OutlineAnalyzer().generate(title: "T", material: "m", template: "argument").contains("**论点**"))
    }
}
