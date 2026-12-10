import Foundation

public struct OutlinePlan { public let targetSections: Int; public let targetWords: Int; public let budgets: [Int]; public let rationale: String }
public struct ArgumentEdge { public let from: String; public let to: String; public let kind: String }
public struct RhythmReport { public let sections: Int; public let mean: Double; public let variance: Double; public let score: Int; public let reasons: [String] }

public final class OutlineSolver {
    public init() {}

    public func solve(_ markdown: String, targetSections: Int, targetWords: Int) -> OutlinePlan {
        let count = max(1, targetSections)
        let words = max(count * 100, targetWords)
        let base = words / count
        var budgets = Array(repeating: base, count: count)
        budgets[count - 1] += words - base * count
        let existing = OutlineService().sections(markdown).count
        let rationale = existing < count ? "现有 \(existing) 节，目标 \(count) 节：先补 \(count - existing) 个章节。" : "现有 \(existing) 节，目标 \(count) 节：按 \(words) 字均分。"
        return OutlinePlan(targetSections: count, targetWords: words, budgets: budgets, rationale: rationale)
    }

    public func graph(_ markdown: String) -> [ArgumentEdge] {
        let headings = OutlineService().headings(markdown)
        return (1..<max(1, headings.count)).map { ArgumentEdge(from: headings[$0 - 1], to: headings[$0], kind: "next") }
    }

    public func rhythm(_ markdown: String) -> RhythmReport {
        let ranges = OutlineService().sections(markdown)
        let lengths = ranges.map { Double(markdown[markdown.index(markdown.startIndex, offsetBy: $0.start)..<markdown.index(markdown.startIndex, offsetBy: $0.end)].filter(\.isLetter).count) }
        guard !lengths.isEmpty else { return RhythmReport(sections: 0, mean: 0, variance: 0, score: 0, reasons: ["没有章节"]) }
        let mean = lengths.reduce(0, +) / Double(lengths.count)
        let variance = lengths.map { pow($0 - mean, 2) }.reduce(0, +) / Double(lengths.count)
        let score = Int(max(0, min(100, 100 - sqrt(variance) / max(1, mean) * 50)))
        var reasons = ["均值 \(Int(mean)) 字，标准差 \(Int(sqrt(variance)))"]
        if lengths.contains(where: { $0 < mean * 0.5 }) { reasons.append("有过短章节") }
        if lengths.contains(where: { $0 > mean * 2 }) { reasons.append("有过长章节") }
        if reasons.count == 1 { reasons.append("章节长度较均衡") }
        return RhythmReport(sections: lengths.count, mean: mean, variance: variance, score: score, reasons: reasons)
    }
}
