import XCTest
@testable import NFStudioCore

final class ShareCardTests: XCTestCase {
    func testRedactAndWatermark() {
        let svg = ShareCardService().render(markdown: "hi test@example.com 13800138000", options: ShareCardOptions(theme: "Dark", redact: true, watermark: "NF"))
        XCTAssertTrue(svg.contains("[email]"))
        XCTAssertTrue(svg.contains("[phone]"))
        XCTAssertTrue(svg.contains("NF"))
        XCTAssertTrue(svg.contains("#111820"))
    }
}
