import Foundation

public enum Glossary {
    public static func prompt(_ text: String) -> String {
        let entries = text.components(separatedBy: "\n").compactMap { line -> String? in
            let parts = line.components(separatedBy: "=")
            guard parts.count == 2, !parts[0].trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
            return parts[0].trimmingCharacters(in: .whitespaces) + " = " + parts[1].trimmingCharacters(in: .whitespaces)
        }
        return entries.isEmpty ? "" : "\n术语表（必须遵守）：\n" + entries.joined(separator: "\n")
    }
}
