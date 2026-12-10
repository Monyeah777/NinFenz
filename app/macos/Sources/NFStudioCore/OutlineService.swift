import Foundation

public struct SectionRange { public let start: Int; public let end: Int }

public final class OutlineService {
    public init() {}

    public func headings(_ markdown: String) -> [String] {
        markdown.components(separatedBy: "\n").filter { $0.trimmingCharacters(in: .whitespaces).hasPrefix("#") }.map { $0.trimmingCharacters(in: .whitespaces) }
    }

    public func sections(_ markdown: String) -> [SectionRange] {
        let lines = markdown.components(separatedBy: "\n")
        var offsets = [0]
        for i in 0..<max(0, lines.count - 1) { offsets.append(offsets[i] + lines[i].count + 1) }
        let starts = lines.enumerated().filter { $0.element.trimmingCharacters(in: .whitespaces).hasPrefix("#") }.map { offsets[$0.offset] }
        return starts.enumerated().map { i, start in SectionRange(start: start, end: i + 1 < starts.count ? starts[i + 1] : markdown.count) }
    }

    public func addSection(_ markdown: String, title: String) -> String {
        let t = title.trimmingCharacters(in: .whitespaces).isEmpty ? "新章节" : title.trimmingCharacters(in: .whitespaces)
        return markdown.trimmingCharacters(in: .whitespacesAndNewlines) + "\n\n## " + t + "\n\n"
    }

    public func deleteSection(_ markdown: String, index: Int) -> String {
        let ranges = sections(markdown)
        guard ranges.indices.contains(index) else { return markdown }
        let start = markdown.index(markdown.startIndex, offsetBy: ranges[index].start)
        let end = markdown.index(markdown.startIndex, offsetBy: ranges[index].end)
        return String(markdown[..<start] + markdown[end...]).trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
    }

    public func reorder(_ markdown: String, order: [String]) -> String {
        let ranges = sections(markdown)
        let bodies = ranges.map { String(markdown[markdown.index(markdown.startIndex, offsetBy: $0.start)..<markdown.index(markdown.startIndex, offsetBy: $0.end)]) }
        let titles = bodies.map { String($0.components(separatedBy: "\n").first ?? "") }
        var used = Set<Int>(); var output: [String] = []
        for title in order {
            if let i = titles.firstIndex(where: { $0.trimmingCharacters(in: .whitespaces) == title.trimmingCharacters(in: .whitespaces) }), used.insert(i).inserted {
                output.append(bodies[i])
            }
        }
        for i in bodies.indices where !used.contains(i) { output.append(bodies[i]) }
        return output.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
    }

    public func mergeWithNext(_ markdown: String, index: Int) -> String {
        let ranges = sections(markdown)
        guard ranges.indices.contains(index), ranges.indices.contains(index + 1) else { return markdown }
        let first = String(markdown[markdown.index(markdown.startIndex, offsetBy: ranges[index].start)..<markdown.index(markdown.startIndex, offsetBy: ranges[index].end)]).trimmingCharacters(in: .whitespacesAndNewlines)
        let second = String(markdown[markdown.index(markdown.startIndex, offsetBy: ranges[index + 1].start)..<markdown.index(markdown.startIndex, offsetBy: ranges[index + 1].end)])
        let start = markdown.index(markdown.startIndex, offsetBy: ranges[index].start)
        let end = markdown.index(markdown.startIndex, offsetBy: ranges[index + 1].end)
        return String(markdown[..<start] + first + "\n" + second + markdown[end...]).trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
    }
}
