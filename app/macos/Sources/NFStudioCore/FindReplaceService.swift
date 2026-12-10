import Foundation

public struct FindOptions {
    public let pattern: String
    public let useRegex: Bool
    public let headingLevel: Int
    public init(pattern: String, useRegex: Bool = false, headingLevel: Int = 0) {
        self.pattern = pattern; self.useRegex = useRegex; self.headingLevel = headingLevel
    }
}

public final class FindReplaceService {
    public init() {}

    public func matches(_ text: String, options: FindOptions) -> [String] {
        guard !options.pattern.isEmpty else { return [] }
        return text.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n").filter { line in
            if options.headingLevel > 0 {
                let prefix = String(repeating: "#", count: options.headingLevel) + " "
                let trimmed = line.trimmingCharacters(in: .whitespaces)
                guard trimmed.hasPrefix(prefix) else { return false }
            }
            if options.useRegex {
                return (try? NSRegularExpression(pattern: options.pattern))?.firstMatch(in: line, range: NSRange(line.startIndex..., in: line)) != nil
            }
            return line.contains(options.pattern)
        }
    }

    public func replace(_ text: String, options: FindOptions, replacement: String) -> String {
        guard !options.pattern.isEmpty else { return text }
        if options.headingLevel > 0 {
            var lines = text.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
            let prefix = String(repeating: "#", count: options.headingLevel) + " "
            for i in lines.indices where lines[i].trimmingCharacters(in: .whitespaces).hasPrefix(prefix) {
                lines[i] = replaceLine(lines[i], options: options, replacement: replacement)
            }
            return lines.joined(separator: "\n")
        }
        return replaceLine(text, options: options, replacement: replacement)
    }

    public func parseQuery(_ query: String) -> FindOptions {
        let q = query.trimmingCharacters(in: .whitespaces)
        if q.hasPrefix("regex:") { return FindOptions(pattern: String(q.dropFirst(6)), useRegex: true) }
        if q.count == 2, q.first == "h", let level = Int(q.suffix(1)) { return FindOptions(pattern: "#", headingLevel: level) }
        return FindOptions(pattern: q)
    }

    private func replaceLine(_ line: String, options: FindOptions, replacement: String) -> String {
        if options.useRegex, let regex = try? NSRegularExpression(pattern: options.pattern) {
            return regex.stringByReplacingMatches(in: line, range: NSRange(line.startIndex..., in: line), withTemplate: replacement)
        }
        return line.replacingOccurrences(of: options.pattern, with: replacement)
    }
}
