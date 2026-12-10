import XCTest
@testable import NFStudioCore

final class OutlineTests: XCTestCase {
    func testReorderAndAdd() {
        let service = OutlineService()
        let md = "# A\n\na\n## B\n\nb"
        XCTAssertEqual(service.headings(md).count, 2)
        XCTAssertTrue(service.addSection(md, title: "C").contains("## C"))
        let reordered = service.reorder(md, order: ["## B", "# A"])
        XCTAssertLessThan(reordered.range(of: "## B")!.lowerBound, reordered.range(of: "# A")!.lowerBound)
        XCTAssertFalse(service.deleteSection(md, index: 1).contains("## B"))
    }
}
