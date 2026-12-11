import Foundation

public struct OutlineStats {
    public let sections: Int
    public let words: Int
    public let shortest: Int
    public let longest: Int
    public var balance: Double { longest == 0 ? 0 : Double(shortest) / Double(longest) }
}

public final class OutlineAnalyzer {
    public init() {}

    public func analyze(_ markdown: String) -> OutlineStats {
        let service = OutlineService()
        let ranges = service.sections(markdown)
        let lengths = ranges.map { markdown[markdown.index(markdown.startIndex, offsetBy: $0.start)..<markdown.index(markdown.startIndex, offsetBy: $0.end)].filter(\.isLetter).count + markdown[markdown.index(markdown.startIndex, offsetBy: $0.start)..<markdown.index(markdown.startIndex, offsetBy: $0.end)].filter(\.isNumber).count }
        return OutlineStats(sections: lengths.count, words: lengths.reduce(0, +), shortest: lengths.min() ?? 0, longest: lengths.max() ?? 0)
    }

    public func generate(title: String, material: String, template: String) -> String {
        let t = title.trimmingCharacters(in: .whitespaces).isEmpty ? "新章节" : title
        switch template {
        case "argument": return "## \(t)\n\n**论点**\n\n\(material)\n\n**论据**\n\n- \n\n**小结**\n"
        case "steps": return "## \(t)\n\n1. \(material)\n2. \n3. \n"
        default: return "## \(t)\n\n\(material)\n"
        }
    }
}
