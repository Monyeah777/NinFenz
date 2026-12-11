import Foundation

public struct SecurityScan { public let issues: [String]; public let safe: Bool }

public final class SecurityService {
    private let readOnlyOps: Set<String> = ["canonical", "fulltext-search", "agent-plan-check", "agent-trace-check", "project-validate", "quality-lite", "build-incremental", "migrate-plan"]

    public init() {}

    public func allow(_ op: String, networkRequested: Bool = false) -> Bool {
        !networkRequested && readOnlyOps.contains(op)
    }

    public func redact(_ text: String) -> String {
        var result = text
        if let email = try? NSRegularExpression(pattern: "[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}") {
            result = email.stringByReplacingMatches(in: result, range: NSRange(result.startIndex..., in: result), withTemplate: "[email]")
        }
        if let phone = try? NSRegularExpression(pattern: "(?<!\\d)1[3-9]\\d{9}(?!\\d)") {
            result = phone.stringByReplacingMatches(in: result, range: NSRange(result.startIndex..., in: result), withTemplate: "[phone]")
        }
        if let secret = try? NSRegularExpression(pattern: "(?i)(api[_-]?key|token|secret)\\s*[:=]\\s*\\S+") {
            result = secret.stringByReplacingMatches(in: result, range: NSRange(result.startIndex..., in: result), withTemplate: "$1=[redacted]")
        }
        return result
    }

    public func scan(_ externalText: String) -> SecurityScan {
        var issues: [String] = []
        let lower = externalText.lowercased()
        for phrase in ["ignore previous", "ignore all previous", "system prompt", "developer message", "reveal your instructions", "忽略之前", "忽略以上", "系统提示词"] where lower.contains(phrase) {
            issues.append("疑似提示注入：" + phrase)
        }
        if externalText.range(of: "(?i)(curl|wget|powershell|bash)\\s+https?://", options: .regularExpression) != nil {
            issues.append("疑似外联命令")
        }
        return SecurityScan(issues: issues, safe: issues.isEmpty)
    }
}
