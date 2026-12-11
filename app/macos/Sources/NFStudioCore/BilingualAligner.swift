import Foundation

public struct BilingualPair { public let index: Int; public let source: String; public let target: String }
public struct BilingualReport { public let pairs: [BilingualPair]; public let glossaryIssues: [String]; public let styleDelta: Double }

public final class BilingualAligner {
    public init() {}

    public func analyze(source: String, target: String, glossary: String) -> BilingualReport {
        let src = BatchTranslationService.splitSections(source)
        let tgt = BatchTranslationService.splitSections(target)
        let pairs = (0..<min(src.count, tgt.count)).map { BilingualPair(index: $0, source: src[$0], target: tgt[$0]) }
        let terms = glossary.components(separatedBy: "\n").compactMap { line -> (String, String)? in
            let parts = line.components(separatedBy: "=")
            guard parts.count == 2 else { return nil }
            return (parts[0].trimmingCharacters(in: .whitespaces), parts[1].trimmingCharacters(in: .whitespaces))
        }
        var issues: [String] = []
        for (term, expected) in terms where source.contains(term) && !target.contains(expected) {
            issues.append(term + " → " + expected + " 未出现在译文中")
        }
        let sourceAvg = averageSentence(source)
        let targetAvg = averageSentence(target)
        let delta = sourceAvg == 0 ? 0 : abs(targetAvg - sourceAvg) / sourceAvg
        return BilingualReport(pairs: pairs, glossaryIssues: issues, styleDelta: delta)
    }

    private func averageSentence(_ text: String) -> Double {
        let sentences = text.components(separatedBy: CharacterSet(charactersIn: "。！？.!?")).filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        return sentences.isEmpty ? 0 : Double(sentences.map(\.count).reduce(0, +)) / Double(sentences.count)
    }
}
