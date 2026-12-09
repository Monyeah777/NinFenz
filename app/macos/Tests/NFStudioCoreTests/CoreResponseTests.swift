import XCTest
@testable import NFStudioCore

final class CoreResponseTests: XCTestCase {
    func testParsesErrorEnvelope() throws {
        let json = #"{"ok":false,"exit":2,"result":null,"error":{"code":"NF-E-003","message":"bad","fix":"fix it","exit":2}}"#
        let response = try CoreResponse.parse(Data(json.utf8))
        XCTAssertFalse(response.ok)
        XCTAssertEqual(response.exit, 2)
        XCTAssertEqual(response.error?.code, "NF-E-003")
    }

    func testParsesOkEnvelope() throws {
        let json = #"{"ok":true,"exit":0,"result":{"id":"x"},"error":null}"#
        let response = try CoreResponse.parse(Data(json.utf8))
        XCTAssertTrue(response.ok)
        XCTAssertEqual((response.result as? [String: Any])?["id"] as? String, "x")
    }
}
