namespace NFStudio.App.Core.Domain.DeliveryForm;

/// <summary>A-02：DeliveryFormPage 校验输入的 typed 草稿：旧 SplitCsv 的逗号/换行/全角逗号切分与 Trim/丢空段语义保持；
/// 页面把单位/格式文本交到这里，再由 DeliveryFormPayload 把 typed 列表装成 DeliveryFormService.Check 的节点入参数组。</summary>
public sealed record DeliveryFormCheckDraft
{
    public string Id { get; init; } = "";
    public string? Version { get; init; }
    public IReadOnlyList<string> Units { get; init; } = Array.Empty<string>();
    public IReadOnlyList<string>? Formats { get; init; }

    public static DeliveryFormCheckDraft FromInputs(string id, string unitsText, string formatsText, string versionText)
    {
        var version = versionText.Trim();
        return new DeliveryFormCheckDraft
        {
            Id = id,
            Version = version.Length == 0 ? null : version,
            Units = SplitCsv(unitsText),
            Formats = formatsText.Trim().Length == 0 ? null : SplitCsv(formatsText),
        };
    }

    /// <summary>旧页 SplitCsv：换行与全角逗号视作分隔符，逐段 Trim，丢弃空段。</summary>
    public static List<string> SplitCsv(string s)
    {
        var values = new List<string>();
        foreach (var part in s.Replace('\n', ',').Replace('，', ',').Split(','))
        {
            var t = part.Trim();
            if (t.Length > 0) values.Add(t);
        }
        return values;
    }
}
