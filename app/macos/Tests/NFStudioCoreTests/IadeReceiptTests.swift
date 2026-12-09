import XCTest
@testable import NFStudioCore

final class IadeReceiptTests: XCTestCase {
    func testCreateAndVerify() throws {
        let home = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("nf-iade-\(UUID().uuidString)")
        let service = IadeReceiptService(home: home)
        let receipt = try service.create(subjectDigest: String(repeating: "a", count: 64), operation: "iade.export", actor: "local")
        XCTAssertTrue(try service.verify(receipt.object))
        var tampered = receipt.object
        tampered["actor"] = "other"
        XCTAssertFalse(try service.verify(tampered))
    }
}
