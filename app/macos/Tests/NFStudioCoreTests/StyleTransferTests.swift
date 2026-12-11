import XCTest
@testable import NFStudioCore

private struct StyleEcho: AiProviding {
    func complete(system: String, prompt: String) async -> AiResult { AiResult(ok: true, text: prompt, error: "") }
}

final class StyleTransferTests: XCTestCase {
    func testTransferPrompt() async {
        let service = StyleProfileService()
        let profile = service.extract("# A\n\n正文", name: "p")
        let r = await service.transfer(provider: StyleEcho(), text: "正文", targetLanguage: "English", profile: profile)
        XCTAssertTrue(r.ok)
        XCTAssertTrue(r.text.contains("风格指纹"))
    }
}
