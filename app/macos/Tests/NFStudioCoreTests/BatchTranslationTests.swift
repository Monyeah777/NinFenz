import XCTest
@testable import NFStudioCore

private struct EchoAi: AiProviding {
    func complete(system: String, prompt: String) async -> AiResult { AiResult(ok: true, text: prompt, error: "") }
}

final class BatchTranslationTests: XCTestCase {
    func testSections() async {
        let service = BatchTranslationService(provider: EchoAi())
        let result = await service.translate(markdown: "# A\n\na\n## B\n\nb", target: "English", glossary: "a=A")
        XCTAssertTrue(result.ok)
        XCTAssertEqual(result.sections.count, 2)
        XCTAssertTrue(result.text.contains("术语表"))
    }
}
