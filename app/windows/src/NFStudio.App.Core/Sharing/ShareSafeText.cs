using System.Text.RegularExpressions;

namespace NFStudio.App.Core.Sharing;

/// <summary>
/// UX P2-4 可分享截图模式：展示层的纯文本过滤器。
/// 只把「证据 / 内部编号」替换成占位符，不改对象、不写盘、不回写核心返回值。
/// 默认（截图模式关闭）不调用；普通编辑模式与既有文案完全不变。
/// </summary>
public static class ShareSafeText
{
    /// <summary>被隐去内容的统一占位符。</summary>
    public static string Hidden => CoreUxText.Get("UxCode_MainWindowShot_HiddenPlaceholder");

    private static readonly Regex Address = new(@"\bnf://[^\s<>""'，。；）)]+", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex WorkCode = new(@"\bV6-\d+\b", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex ProtocolName = new(@"\bnf-[A-Za-z0-9][A-Za-z0-9._/-]*", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex LabeledDigest = new(@"\b(?:view_digest|node_digest|context_digest|diff_digest|task_digest|detail_digest|package_digest|ledger_digest|plan_digest|lock_digest|record_digest|output_digest|input_digest|digest)\s*[=:]\s*[^\s,;，；]+", RegexOptions.Compiled | RegexOptions.CultureInvariant | RegexOptions.IgnoreCase);
    private static readonly Regex Digest = new(@"\b(?:sha-?256[:\s]*)?[0-9a-fA-F]{32,}\b", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex ErrorCode = new(@"\bNF-[A-Z0-9]+-\d+\b", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex ObjectId = new(@"\b(?:po|aip|act|ctx|ev|evd|cand|run|tsk|rec|del|iade|sess|slot|node|edge|claim|lock|pack|rcp|wsp|mod|doc|blk)_[A-Za-z0-9][A-Za-z0-9_-]*\b", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex AbiValue = new(@"\bABI\s+[0-9][A-Za-z0-9._-]*", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex WindowsPath = new(@"(?:[A-Za-z]:\\|\\\\)[^\s""'<>|，。；）)]+", RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex[] Patterns =
    {
        Address, WorkCode, ProtocolName, LabeledDigest, Digest, ErrorCode, ObjectId, AbiValue, WindowsPath,
    };

    /// <summary>把一段展示文本里的内部编号 / 协议名 / 摘要 / 本机路径替换为占位符；普通文本原样返回。</summary>
    public static string Sanitize(string? text)
    {
        if (string.IsNullOrEmpty(text)) return text ?? "";
        var result = text;
        foreach (var pattern in Patterns) result = pattern.Replace(result, Hidden);
        return result;
    }

    /// <summary>只读探测：文本是否含应被截图模式隐藏的证据或内部编号（用于门/诊断，不改文本）。</summary>
    public static bool ContainsInternal(string? text)
    {
        if (string.IsNullOrEmpty(text)) return false;
        foreach (var pattern in Patterns)
        {
            if (pattern.IsMatch(text)) return true;
        }
        return false;
    }
}

