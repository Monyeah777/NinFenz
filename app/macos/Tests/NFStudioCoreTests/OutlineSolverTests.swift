import XCTest
@testable import NFStudioCore

final class OutlineSolverTests: XCTestCase {
    func testPlanGraphRhythm() {
        let md = "# A\n\na\n## B\n\nb"
        let plan = OutlineSolver().solve(md, targetSections: 4, targetWords: 4000)
        XCTAssertEqual(plan.budgets.count, 4)
        XCTAssertEqual(plan.budgets.reduce(0, +), 4000)
        XCTAssertEqual(OutlineSolver().graph(md).count, 1)
        XCTAssertTrue((0...100).contains(OutlineSolver().rhythm(md).score))
    }
}
