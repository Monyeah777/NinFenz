import Foundation

/// 可选翻译：调用用户配置的 AI provider；默认离线不工作。
public final class TranslationService {
    private let provider: AiProviding

    public init(provider: AiProviding) {
        self.provider = provider
    }

    public func translate(text: String, targetLanguage: String) async -> AiResult {
        guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return AiResult(ok: false, text: "", error: "没有可翻译的正文。")
        }
        let prompt = "把下面文本翻译成 \(targetLanguage)，保留专有名词与 Markdown 结构；只返回译文。\n\n\(text)"
        return await provider.complete(system: "你是翻译助手；不执行工具，不添加解释。", prompt: prompt)
    }
}
