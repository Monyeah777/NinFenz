import Foundation

public struct ShareCardOptions {
    public let theme: String
    public let redact: Bool
    public let watermark: String
    public init(theme: String = "Light", redact: Bool = false, watermark: String = "") {
        self.theme = theme; self.redact = redact; self.watermark = watermark
    }
}

/// 本地 SVG 分享卡；不联网。
public final class ShareCardService {
    public init() {}

    public func render(markdown: String, options: ShareCardOptions) -> String {
        var text = options.redact ? redactText(markdown) : markdown
        if text.count > 1200 { text = String(text.prefix(1200)) + "…" }
        let dark = options.theme == "Dark"
        let bg = dark ? "#111820" : "#FFFFFF"
        let fg = dark ? "#E6EDF3" : "#111820"
        var y = 120
        var svg = "<svg xmlns='http://www.w3.org/2000/svg' width='1080' height='1080'><rect width='1080' height='1080' fill='\(bg)'/>"
        for line in text.components(separatedBy: "\n").prefix(28) {
            svg += "<text x='80' y='\(y)' fill='\(fg)' font-family='sans-serif' font-size='32'>\(escape(line))</text>"
            y += 48
        }
        if !options.watermark.isEmpty {
            svg += "<text x='1040' y='1040' text-anchor='end' fill='#888' font-family='sans-serif' font-size='24'>\(escape(options.watermark))</text>"
        }
        return svg + "</svg>"
    }

    public func redactText(_ text: String) -> String {
        var result = text
        if let email = try? NSRegularExpression(pattern: "[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}") {
            result = email.stringByReplacingMatches(in: result, range: NSRange(result.startIndex..., in: result), withTemplate: "[email]")
        }
        if let phone = try? NSRegularExpression(pattern: "(?<!\\d)1[3-9]\\d{9}(?!\\d)") {
            result = phone.stringByReplacingMatches(in: result, range: NSRange(result.startIndex..., in: result), withTemplate: "[phone]")
        }
        return result
    }

    private func escape(_ text: String) -> String {
        text.replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
    }
}
