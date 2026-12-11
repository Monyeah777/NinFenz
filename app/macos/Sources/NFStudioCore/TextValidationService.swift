import Foundation

public struct TextValidationReport {
    public let score: Int
    public let issues: [String]
    public let stats: [String]
}

public final class TextValidationService {
    public init() {}

    public func analyze(_ markdown: String) -> TextValidationReport {
        let text = markdown.replacingOccurrences(of: "\r\n", with: "\n")
        let sentences = text.components(separatedBy: CharacterSet(charactersIn: "。！？.!?")).filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        let average = sentences.isEmpty ? 0 : Double(sentences.map(\.count).reduce(0, +)) / Double(sentences.count)
        let long = sentences.filter { $0.count > 80 }.count
        let headings = text.components(separatedBy: "\n").filter { $0.trimmingCharacters(in: .whitespaces).hasPrefix("#") }.count
        let words = text.lowercased().components(separatedBy: CharacterSet.alphanumerics.inverted).filter { $0.count > 1 }
        let repeated = Dictionary(grouping: words, by: { $0 }).filter { $0.value.count > 3 }.keys.sorted().prefix(5)
        var issues: [String] = []
        if long > 0 { issues.append("\(long) 个长句（>80 字符）") }
        if !repeated.isEmpty { issues.append("重复词：" + repeated.joined(separator: "、")) }
        if headings == 0 { issues.append("没有标题，覆盖结构不足") }
        if text.contains("  ") { issues.append("存在连续空格") }
        let score = max(0, min(100, 100 - long * 5 - repeated.count * 3 - (headings == 0 ? 20 : 0)))
        return TextValidationReport(score: score, issues: issues, stats: ["句子 \(sentences.count)", "平均长度 \(String(format: "%.1f", average))", "标题 \(headings)", "词数 \(words.count)"])
    }

    public func fix(_ markdown: String) -> String {
        var text = markdown.replacingOccurrences(of: "\r\n", with: "\n")
        while text.contains("  ") { text = text.replacingOccurrences(of: "  ", with: " ") }
        while text.contains("\n\n\n") { text = text.replacingOccurrences(of: "\n\n\n", with: "\n\n") }
        return text.trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
    }
}
