import Foundation

public enum MarkdownBlocks {
    public static func insert(_ markdown: String, kind: String, text: String = "") -> String {
        let body = text.trimmingCharacters(in: .whitespaces)
        let block: String
        switch kind {
        case "h1": block = "# " + (body.isEmpty ? "标题" : body)
        case "h2": block = "## " + (body.isEmpty ? "标题" : body)
        case "list": block = "- " + (body.isEmpty ? "条目" : body)
        case "quote": block = "> " + (body.isEmpty ? "引用" : body)
        case "code": block = "```\n" + (body.isEmpty ? "code" : body) + "\n```"
        default: block = body
        }
        return markdown.trimmingCharacters(in: .whitespacesAndNewlines) + "\n\n" + block + "\n"
    }
}
