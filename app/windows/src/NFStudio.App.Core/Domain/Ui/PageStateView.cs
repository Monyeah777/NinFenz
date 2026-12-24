using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core.Domain.Ui;

/// <summary>UX P0-5：页面级状态（加载 / 空 / 错误）的统一种类。</summary>
public enum PageStateKind
{
    Loading,
    Empty,
    Error,
}

/// <summary>UX P2-3：空态轻量矢量插画的主题键（纯展示，不依赖 XAML；加载/错误默认 None）。</summary>
public enum StateIllustrationKind
{
    None,
    Empty,
    EmptyLibrary,
    EmptySearch,
    EmptySearchNoHits,
}

/// <summary>UX P0-5：共享状态视图的纯展示模型（无 XAML 类型）。Action 为空表示没有下一步。</summary>
public sealed record PageStateView(
    PageStateKind Kind,
    string Glyph,
    string Headline,
    string Message,
    string ActionLabel,
    string ActionAutomationName)
{
    public bool HasAction => ActionLabel.Length > 0;

    /// <summary>UX P2-3：空态插画键；空态工厂默认通用 Empty，具体页面工厂可覆盖。</summary>
    public StateIllustrationKind Illustration { get; init; }
}

/// <summary>UX P0-5：页面状态文案与构造的唯一来源；空态默认带来一个可做的下一步。</summary>
public static class PageStates
{
    public const string LoadingGlyph = "◌";
    public const string EmptyGlyph = "◇";
    public const string ErrorGlyph = "⚠";
    public const string RetryLabel = "重试";

    public static PageStateView Loading(string subject) =>
        new(PageStateKind.Loading, LoadingGlyph, subject + "加载中…", "正在读取本地数据，请稍候。", "", "");

    public static PageStateView Empty(string headline, string message, string actionLabel, string? actionAutomationName = null) =>
        new(PageStateKind.Empty, EmptyGlyph, headline, message, actionLabel,
            actionLabel.Length == 0 ? "" : actionAutomationName ?? actionLabel)
        {
            Illustration = StateIllustrationKind.Empty,
        };

    public static PageStateView Error(string headline, string message, string? fix = null, bool canRetry = true, string? actionLabel = null) =>
        new(PageStateKind.Error, ErrorGlyph, string.IsNullOrWhiteSpace(headline) ? "出了点问题" : headline,
            ErrorMessage(message, fix), actionLabel ?? (canRetry ? RetryLabel : ""),
            actionLabel ?? (canRetry ? RetryLabel : ""));

    private static string ErrorMessage(string message, string? fix)
    {
        var text = string.IsNullOrWhiteSpace(message) ? "读取本地数据失败，请稍后再试。" : message.Trim();
        return string.IsNullOrWhiteSpace(fix) ? text : text + " 怎么办：" + fix.Trim();
    }

    // ---- 第一批接入页面的专用文案（Pages 代码不写字面量，全部从这里取） ----
    public static PageStateView OrderDetailLoading() => Loading("生产单");

    public static PageStateView OrderDetailNoPath() =>
        Error("没有选择生产单", "请回到生产单列表，选择一张单再打开。", null, canRetry: false);

    public static PageStateView OrderDetailReadFailed(string? message, string? fix) =>
        Error("这张生产单没有读出来", string.IsNullOrWhiteSpace(message) ? OrderPageText.UnknownReadFailure : message,
            string.IsNullOrWhiteSpace(fix) ? "确认这张单仍在本机数据目录里，再重试。" : fix);

    public static PageStateView OrderDetailCoreNotReady(string? coreError) =>
        Error("核心还没有就绪", OrderPageText.CoreNotReady(coreError), "稍等片刻，或重新打开这个页面。");

    public static PageStateView LibraryEmpty() =>
        Empty("还没有项目", "导入一份 Markdown 并装配后，项目会出现在这里。", "去导入资料") with
        {
            Illustration = StateIllustrationKind.EmptyLibrary,
        };

    public static PageStateView SearchInitial() =>
        Empty("从本机资料里找", "输入项目名、资料包名称或关键词；搜索只查这台机器，不联网。", "输入关键词") with
        {
            Illustration = StateIllustrationKind.EmptySearch,
        };

    public static PageStateView SearchNoHits() =>
        Empty("没有找到匹配项", "换一个更短的关键词，或清空后重新输入。", "重新输入") with
        {
            Illustration = StateIllustrationKind.EmptySearchNoHits,
        };

    public static PageStateView ProjectUnreadable() =>
        Error("这个项目没有读出来", "它可能已被移动、删除，或路径不正确。", null, canRetry: false, actionLabel: "回到资料库");
}
