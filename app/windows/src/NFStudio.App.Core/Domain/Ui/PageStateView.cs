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
    /// <summary>重试按钮文案；经 App.Core → resw 桥读取，随界面语言切换。</summary>
    public static string RetryLabel => CoreUxText.Get("UxCode_PageState_RetryLabel");

    public static PageStateView Loading(string subject) =>
        new(PageStateKind.Loading, LoadingGlyph, CoreUxText.Format("UxCode_PageState_LoadingHeadlineFormat", subject),
            CoreUxText.Get("UxCode_PageState_LoadingMessage"), "", "");

    public static PageStateView Empty(string headline, string message, string actionLabel, string? actionAutomationName = null) =>
        new(PageStateKind.Empty, EmptyGlyph, headline, message, actionLabel,
            actionLabel.Length == 0 ? "" : actionAutomationName ?? actionLabel)
        {
            Illustration = StateIllustrationKind.Empty,
        };

    public static PageStateView Error(string headline, string message, string? fix = null, bool canRetry = true, string? actionLabel = null) =>
        new(PageStateKind.Error, ErrorGlyph,
            string.IsNullOrWhiteSpace(headline) ? CoreUxText.Get("UxCode_PageState_ErrorFallbackHeadline") : headline,
            ErrorMessage(message, fix), actionLabel ?? (canRetry ? RetryLabel : ""),
            actionLabel ?? (canRetry ? RetryLabel : ""));

    private static string ErrorMessage(string message, string? fix)
    {
        var text = string.IsNullOrWhiteSpace(message) ? CoreUxText.Get("UxCode_PageState_ErrorFallbackMessage") : message.Trim();
        return string.IsNullOrWhiteSpace(fix) ? text : CoreUxText.Format("UxCode_PageState_ErrorMessageFixFormat", text, fix.Trim());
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

    // ---- 第二批接入（ux-states3）：同步工具页的空态/失败态 + 域包向导草案列表的加载/空/失败 ----

    public static PageStateView RebuildNoEntries() =>
        Empty("这次重建没有可比条目", "重建在比较前就已被阻断，原因见下方阻断列表；先修复，再重新验证。", "重新验证");

    public static PageStateView RebuildFailed(string? detail) =>
        Error("重建验证没有完成", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的重建结果。" : detail,
            "确认生产单已经 release 并跑过一次 run，再重新验证。");

    public static PageStateView RebuildServiceUnavailable(string? detail) =>
        Error("重建验证服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再重新验证。");

    public static PageStateView InputLockNoInputs() =>
        Empty("这把锁里没有输入", "空输入清单也是合法的锁，但它没有记录任何输入；先给生产单绑定真实输入再构建。", "去生产单绑定输入");

    public static PageStateView InputLockNoDiff() =>
        Empty("两份锁都是空输入清单", "两次记录里都没有输入项，所以没有可比较的差异；先给生产单绑定输入再构建输入锁。", "去生产单绑定输入");

    public static PageStateView InputLockFailed(string? detail) =>
        Error("输入指纹锁没有构建出来", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的输入锁。" : detail,
            "检查生产单的输入是否都指向真实文件，再重新构建。");

    public static PageStateView InputLockDiffFailed(string? detail) =>
        Error("输入差异没有比较出来", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的差异结果。" : detail,
            "确认两份锁文件都可读且没被改动，再重新比较。");

    public static PageStateView InputLockServiceUnavailable(string? detail) =>
        Error("输入指纹锁服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再重新构建。");

    public static PageStateView RegressionNoCases() =>
        Empty("这次回归没有逐例结果", "套件里没有被选中的样例，或全部被显式跳过；清空变更筛选后可以重跑全部样例。", "重新运行");

    public static PageStateView RegressionFailed(string? detail) =>
        Error("样例回归没有运行出来", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的回归报告。" : detail,
            "确认套件存在且可读，再重新运行。");

    public static PageStateView RegressionServiceUnavailable(string? detail) =>
        Error("样例回归服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再重新运行。");

    public static PageStateView StaleAllFresh() =>
        Empty("没有陈旧项", "所有产物的依赖摘要都与当前活动数据一致；可以按新稿交付。", "查看已保存报告");

    public static PageStateView StaleNoSavedReports() =>
        Empty("还没有已保存的报告", "检查数据陈旧、重算或记录 ignore 之后，报告会保存在这里。", "去检查数据陈旧");

    public static PageStateView StaleServiceUnavailable(string? detail) =>
        Error("数据陈旧服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再重新检查。");

    public static PageStateView StaleCheckFailed(string? detail) =>
        Error("数据陈旧检查没有完成", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的检查结果。" : detail,
            "确认本机数据根可读，再重新检查。");

    public static PageStateView ConstraintNoViolations() =>
        Empty("这次检测没有违规", "所选约束包的全部规则都通过了；可以清空输出继续检测其他文本，或挂接到任务。", "清空后继续检测");

    public static PageStateView ConstraintEvalFailed(string? detail) =>
        Error("这次约束检测没有完成", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的检测报告。" : detail,
            "确认约束包存在且没有被改动，再重新检测。");

    public static PageStateView ConstraintServiceUnavailable(string? detail) =>
        Error("约束包服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再重新检测。");

    public static PageStateView ReflowNoIssues() =>
        Empty("回槽校验没有发现问题", "草案的校验与样例回放都通过了；勾选确认后可以入库为新做法。", "去确认入库");

    public static PageStateView ReflowCoreNotReady(string? detail) =>
        Error("回槽服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再重新载入交付物。");

    public static PageStateView ReflowCheckFailed(string? detail) =>
        Error("回槽校验没有完成", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的校验结果。" : detail,
            "确认草案仍然存在，再重新校验。");

    public static PageStateView ReflowLoadFailed(string? detail) =>
        Error("回槽草案没有载入出来", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的草案。" : detail,
            "确认生产单已完成 run 且交付物可读，再重新载入。");

    public static PageStateView InductionNoIssues() =>
        Empty("样例反推校验没有发现问题", "候选与同形预览都通过了校验；勾选确认后可以保存为新做法。", "去确认保存");

    public static PageStateView InductionCoreNotReady(string? detail) =>
        Error("样例反推服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再重新载入样张。");

    public static PageStateView InductionCheckFailed(string? detail) =>
        Error("样例反推校验没有完成", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的校验结果。" : detail,
            "确认草案已经生成，再重新校验。");

    public static PageStateView InductionStartFailed(string? detail) =>
        Error("样例反推草案没有生成出来", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的草案。" : detail,
            "确认样张文件路径可读，再重新载入样张。");

    public static PageStateView StartNoTemplates() =>
        Empty(CoreUxText.Get("UxCode_PageState_StartNoTemplatesHeadline"),
            CoreUxText.Get("UxCode_PageState_StartNoTemplatesMessage"),
            CoreUxText.Get("UxCode_PageState_StartBlankAction"));

    public static PageStateView StartNoSamples() =>
        Empty(CoreUxText.Get("UxCode_PageState_StartNoSamplesHeadline"),
            CoreUxText.Get("UxCode_PageState_StartNoSamplesMessage"),
            CoreUxText.Get("UxCode_PageState_StartBlankAction"));

    public static PageStateView StartServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_StartServiceNotReadyHeadline"),
            string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail,
            CoreUxText.Get("UxCode_PageState_StartServiceNotReadyFix"));

    public static PageStateView StartLoadFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_StartLoadFailedHeadline"),
            string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_StartLoadFailedDetailFallback") : detail,
            CoreUxText.Get("UxCode_PageState_StartLoadFailedFix"));

    public static PageStateView SlotTasksNoIssues() =>
        Empty("这次校验没有发现问题", "候选输出满足任务的输出模式、约束与验收；勾选确认并填原因后可以入稿。", "去确认入稿");

    public static PageStateView SlotTasksServiceUnavailable(string? detail) =>
        Error("槽位任务服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再重新校验。");

    public static PageStateView SlotTasksFailed(string? detail) =>
        Error("槽位任务操作没有完成", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的槽位任务结果。" : detail,
            "确认任务编号与输入可读，再重新校验。");

    public static PageStateView DomainPackDraftsLoading() => Loading("已保存草案");

    public static PageStateView DomainPackDraftsEmpty() =>
        Empty("还没有保存过的域包草案", "生成或复制一份草案并保存后，会出现在这里；也可以先刷新列表。", "刷新草案列表");

    public static PageStateView DomainPackDraftsFailed(string? detail) =>
        Error("已保存草案列表没有读出来", string.IsNullOrWhiteSpace(detail) ? "核心没有返回可用的草案列表。" : detail,
            "确认本机数据目录可读，再刷新草案列表。");

    public static PageStateView DomainPackServiceUnavailable(string? detail) =>
        Error("域包向导服务未就绪", string.IsNullOrWhiteSpace(detail) ? "核心尚未加载完成。" : detail, "稍等片刻再刷新草案列表。");
}
