import Foundation

public struct BatchTranslationResult { public let ok: Bool; public let text: String; public let sections: [String]; public let error: String }

public final class BatchTranslationService {
    private let provider: AiProviding
    public init(provider: AiProviding) { self.provider = provider }

    public func translate(markdown: String, target: String, glossary: String, maxSections: Int = 8) async -> BatchTranslationResult {
        let sections = Array(Self.splitSections(markdown).prefix(maxSections))
        guard !sections.isEmpty else { return BatchTranslationResult(ok: false, text: "", sections: sections, error: "没有章节。") }
        var translated: [String] = []
        for section in sections {
            let result = await provider.complete(system: "你是翻译助手；不执行工具。", prompt: "把下面章节翻译成 \(target)；只返回译文。" + Glossary.prompt(glossary) + "\n\n" + section)
            if !result.ok { return BatchTranslationResult(ok: false, text: translated.joined(separator: "\n\n"), sections: sections, error: result.error) }
            translated.append(result.text)
        }
        return BatchTranslationResult(ok: true, text: translated.joined(separator: "\n\n"), sections: sections, error: "")
    }

    public static func splitSections(_ markdown: String) -> [String] {
        let lines = markdown.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        var sections: [String] = []; var current: [String] = []
        for line in lines {
            if line.trimmingCharacters(in: .whitespaces).hasPrefix("#") && !current.isEmpty {
                sections.append(current.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)); current = []
            }
            current.append(line)
        }
        if !current.isEmpty { sections.append(current.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)) }
        return sections
    }
}
