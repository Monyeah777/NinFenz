import Foundation

public struct StyleReport {
    public let fingerprint: String
    public let terms: [String]
    public let stats: [String]
}

public final class StyleFingerprintService {
    public init() {}

    public func analyze(_ markdown: String) -> StyleReport {
        let text = markdown.replacingOccurrences(of: "\r\n", with: "\n")
        let sentences = text.components(separatedBy: CharacterSet(charactersIn: "。！？.!?")).filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        let avg = sentences.isEmpty ? 0 : Double(sentences.map(\.count).reduce(0, +)) / Double(sentences.count)
        let first = text.components(separatedBy: CharacterSet(charactersIn: "我我们本人")).count - 1
        let passive = text.components(separatedBy: CharacterSet(charactersIn: "被受到予以")).count - 1
        let punctuation = text.filter { "，。！？；：".contains($0) }.count
        let words = text.components(separatedBy: CharacterSet.alphanumerics.inverted).filter { $0.count > 1 && $0.first?.isLetter == true }
        let variants = Dictionary(grouping: words, by: { $0.lowercased() }).filter { Set($0.value).count > 1 }.keys.sorted()
        return StyleReport(fingerprint: "avg=\(String(format: "%.1f", avg));first=\(first);passive=\(passive);punct=\(punctuation)", terms: variants, stats: ["平均句长 \(String(format: "%.1f", avg))", "第一人称 \(first)", "被动标记 \(passive)", "标点 \(punctuation)"])
    }
}
