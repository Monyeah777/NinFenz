import XCTest
@testable import NFStudioCore

final class IadeReceiptTests: XCTestCase {
    func testVerifiesCrossLanguageFixture() throws {
        var app = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { app.deleteLastPathComponent() }
        let home = app.appendingPathComponent("fixtures/iade/cross")
        let data = try Data(contentsOf: home.appendingPathComponent("iade/receipts/r_cross-test.json"))
        let object = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        let text = ["schema", "id", "subject_digest", "operation", "actor", "created_at", "payload_digest"]
            .map { object[$0] as? String ?? "" }.joined(separator: "\n")
        print("CROSS_TEXT=" + text)
        print("CROSS_PUB=" + ((try? IadeSigningService(home: home).publicKeyBase64()) ?? "nil"))
        XCTAssertTrue(try IadeReceiptService(home: home).verify(object))
    }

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
