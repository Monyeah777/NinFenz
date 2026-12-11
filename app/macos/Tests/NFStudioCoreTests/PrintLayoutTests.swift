import XCTest
@testable import NFStudioCore

final class PrintLayoutTests: XCTestCase {
    func testContentWidthAndFit() {
        let layout = PrintLayout(pageWidthMm: 210, marginMm: 20, screenWidthDips: 800)
        XCTAssertEqual(layout.contentWidthMm, 170, accuracy: 0.01)
        XCTAssertLessThanOrEqual(layout.fitScale, 1.0)
    }
}
