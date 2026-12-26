using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-04：WorkbenchPage.RunAssemble 的纯文本规则（正文合成、标题回退、状态文案）。
/// 页面只做控件/服务编排；这些分支规则由 App.Core.Tests 直接覆盖。</summary>
public static class WorkbenchAssembleFlow
{
    public static string AllSourcesTitle => CoreUxText.Get("UxCode_Workbench_DomainAssembleAllSourcesTitle");
    public static string DefaultTitle => CoreUxText.Get("UxCode_Workbench_DomainAssembleDefaultTitle");
    public static string PlaceholderDocTitle => CoreUxText.Get("UxCode_Workbench_NoDocTitlePlaceholder");

    /// <summary>原 AddBlock 过滤空白正文后，用空行拼接；全空时回退到编辑器正文。</summary>
    public static string ComposeSourceText(IEnumerable<string?> blockTexts, string? fallbackText)
    {
        var parts = new List<string>();
        foreach (var blockText in blockTexts)
            if (!string.IsNullOrWhiteSpace(blockText)) parts.Add(blockText);
        var joined = string.Join(System.Environment.NewLine + System.Environment.NewLine, parts);
        return string.IsNullOrWhiteSpace(joined) ? fallbackText ?? "" : joined;
    }

    /// <summary>全源合并固定标题；单源时占位/空白标题回退为 Workbench 报告。</summary>
    public static string ResolveTitle(bool allSources, string? docTitle)
    {
        if (allSources) return AllSourcesTitle;
        if (string.IsNullOrWhiteSpace(docTitle) || docTitle == PlaceholderDocTitle) return DefaultTitle;
        return docTitle;
    }

    /// <summary>原 RunAssemble 的 L0 三态状态文案（通过含 12 字 md 摘要 / 失败含 error / 未返回 spec-plan）。</summary>
    public static string DescribePlan(string? planSchema, int stepCount, int moduleCount, int slotCount,
        string? metaDigest, CoreResponse? validation)
    {
        if (validation is null) return DescribeMissingPlan(planSchema);
        if (!validation.Ok) return CoreUxText.Format("UxCode_Workbench_DomainAssembleL0FailedFormat", planSchema, validation.Error?.Code, validation.Error?.Message);
        var digest = metaDigest ?? "";
        return CoreUxText.Format("UxCode_Workbench_DomainAssembleL0PassedFormat", planSchema, stepCount, moduleCount, slotCount, digest[..Math.Min(12, digest.Length)]);
    }

    public static string DescribeMissingPlan(string? planSchema) => CoreUxText.Format("UxCode_Workbench_DomainAssembleMissingPlanFormat", planSchema);

    /// <summary>装配完成状态行：Markdown 字符数与未定位 claim 条数（0 条时不追加）。</summary>
    public static string DescribeAssembled(int markdownLength, int uncitedCount) =>
        CoreUxText.Format("UxCode_Workbench_DomainAssembleAssembledFormat", markdownLength) + (uncitedCount > 0 ? CoreUxText.Format("UxCode_Workbench_DomainAssembleUncitedFormat", uncitedCount) : "");
}
