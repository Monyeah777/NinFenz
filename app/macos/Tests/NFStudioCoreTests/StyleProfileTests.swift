import XCTest
@testable import NFStudioCore

final class StyleProfileTests: XCTestCase {
    func testExtractCheck() {
        let service = StyleProfileService()
        var p = service.extract("# A\n\n我写。", name: "p")
        p.banned = ["坏"]
        XCTAssertTrue(p.fingerprint.contains("avg="))
        XCTAssertFalse(service.check("坏  text", profile: p).issues.isEmpty)
    }
}
