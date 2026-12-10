import XCTest
@testable import NFStudioCore

final class StyleFingerprintTests: XCTestCase {
    func testFingerprint() {
        let report = StyleFingerprintService().analyze("# A\n\nAI ai 我")
        XCTAssertTrue(report.fingerprint.contains("first=1"))
        XCTAssertFalse(report.terms.isEmpty)
    }
}
