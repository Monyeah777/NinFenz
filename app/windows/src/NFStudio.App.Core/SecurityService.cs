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

    public string Redact(string text)
    {
        var result = Regex.Replace(text, @"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[email]");
        result = Regex.Replace(result, @"(?<!\d)1[3-9]\d{9}(?!\d)", "[phone]");
        return Regex.Replace(result, @"(?i)(api[_-]?key|token|secret)\s*[:=]\s*\S+", "$1=[redacted]");
    }

    public SecurityScan Scan(string externalText)
    {
        var issues = new List<string>();
        var lower = externalText.ToLowerInvariant();
        foreach (var phrase in new[] { "ignore previous", "ignore all previous", "system prompt", "developer message", "reveal your instructions", "忽略之前", "忽略以上", "系统提示词" })
            if (lower.Contains(phrase, StringComparison.Ordinal)) issues.Add("疑似提示注入：" + phrase);
        if (Regex.IsMatch(externalText, @"(?i)(curl|wget|powershell|bash)\s+https?://")) issues.Add("疑似外联命令");
        return new SecurityScan(issues, issues.Count == 0);
    }
}
