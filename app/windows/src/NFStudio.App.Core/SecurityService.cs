using System.Text.RegularExpressions;

namespace NFStudio.App.Core;

public sealed record SecurityScan(IReadOnlyList<string> Issues, bool Safe);

/// <summary>本机安全策略：只读能力、默认无网络、脱敏、提示注入扫描。</summary>
public sealed class SecurityService
{
    private static readonly HashSet<string> ReadOnlyOps = new(StringComparer.Ordinal)
    {
        "canonical", "fulltext-search", "agent-plan-check", "agent-trace-check",
        "project-validate", "quality-lite", "build-incremental", "migrate-plan"
    };

    public bool Allow(string op, bool networkRequested = false) =>
        !networkRequested && ReadOnlyOps.Contains(op);

    public string Redact(string text) => RedactText(text);

    internal static bool IsSensitiveField(string name) =>
        Regex.IsMatch(name, @"(?:api[_-]?key|token|secret(?:[_-]?key)?|password|passwd|pwd|authorization|connection[_-]?string)$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    /// <summary>SR-10/13：日志/错误/崩溃统一脱敏（静态，供日志与 AI 错误调用）。</summary>
    public static string RedactText(string? text)
    {
        if (string.IsNullOrEmpty(text)) return text ?? "";
        var result = Regex.Replace(text, @"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----", "[redacted-private-key]");
        // URL 内嵌凭据 https://user:pass@host
        result = Regex.Replace(result, @"(?i)\b(https?|postgres(?:ql)?|mysql|redis|mongodb)://[^/\s:@]+:[^/\s@]+@", "$1://[redacted]@");
        // 授权头与独立 Bearer / sk- 密钥
        result = Regex.Replace(result, @"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{4,}", "Bearer [redacted]");
        result = Regex.Replace(result, @"\bsk-[A-Za-z0-9_-]{8,}", "[redacted]");
        // JSON 引号形式与 key=value 形式：api_key / token / secret / password / authorization / connection string
        result = Regex.Replace(result, """(?i)(["']?(?:api[_-]?key|apikey|access[_-]?token|refresh[_-]?token|id[_-]?token|auth[_-]?token|token|client[_-]?secret|secret[_-]?key|secret|password|passwd|pwd|authorization)["']?\s*[:=]\s*["']?)[^"'\s,;}\]]+""", "$1[redacted]");
        // 连接串中的 Password/Pwd=...；保留其它字段可见
        result = Regex.Replace(result, @"(?i)\b(password|pwd)\s*=\s*[^;\r\n]+", "$1=[redacted]");
        result = Regex.Replace(result, @"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[email]");
        return Regex.Replace(result, @"(?<!\d)1[3-9]\d{9}(?!\d)", "[phone]");
    }

    public SecurityScan Scan(string externalText)
    {
        var issues = new List<string>();
        var lower = externalText.ToLowerInvariant();
        foreach (var phrase in new[] { "ignore previous", "ignore all previous", "system prompt", "developer message", "reveal your instructions", "忽略之前", "忽略以上", "系统提示词" })
            if (lower.Contains(phrase, StringComparison.Ordinal)) issues.Add(CoreUxText.Get("UxCode_CoreB_Security_001") + phrase);
        if (Regex.IsMatch(externalText, @"(?i)(curl|wget|powershell|bash)\s+https?://")) issues.Add(CoreUxText.Get("UxCode_CoreB_Security_002"));
        return new SecurityScan(issues, issues.Count == 0);
    }
}
