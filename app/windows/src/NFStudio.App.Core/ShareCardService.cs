using System.Text.RegularExpressions;
using System.Security;

namespace NFStudio.App.Core;

public sealed record ShareCardOptions(string Theme = "Light", bool Redact = false, string Watermark = "");

/// <summary>本地 SVG 分享卡；不联网，不调用图片服务。</summary>
public sealed class ShareCardService
{
    public string Render(string markdown, ShareCardOptions options)
    {
        var text = options.Redact ? RedactText(markdown) : markdown;
        text = text.Length > 1200 ? text[..1200] + "…" : text;
        var dark = options.Theme == "Dark";
        var background = dark ? "#111820" : "#FFFFFF";
        var foreground = dark ? "#E6EDF3" : "#111820";
        var lines = text.Replace("\r\n", "\n").Split('\n');
        var svg = new System.Text.StringBuilder();
        svg.Append($"<svg xmlns='http://www.w3.org/2000/svg' width='1080' height='1080'><rect width='1080' height='1080' fill='{background}'/>");
        var y = 120;
        foreach (var line in lines.Take(28))
        {
            svg.Append($"<text x='80' y='{y}' fill='{foreground}' font-family='sans-serif' font-size='32'>{SecurityElement.Escape(line)}</text>");
            y += 48;
        }
        if (!string.IsNullOrWhiteSpace(options.Watermark))
            svg.Append($"<text x='1040' y='1040' text-anchor='end' fill='#888' font-family='sans-serif' font-size='24'>{SecurityElement.Escape(options.Watermark)}</text>");
        svg.Append("</svg>");
        return svg.ToString();
    }

    public static string RedactText(string text)
    {
        var noEmail = Regex.Replace(text, @"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[email]");
        return Regex.Replace(noEmail, @"(?<!\d)1[3-9]\d{9}(?!\d)", "[phone]");
    }
}
