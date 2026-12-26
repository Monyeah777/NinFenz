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
    public static PageStateView OrderDetailLoading() => Loading(CoreUxText.Get("UxCode_PageState_OrderDetailSubject"));

    public static PageStateView OrderDetailNoPath() =>
        Error(CoreUxText.Get("UxCode_PageState_OrderDetailNoPathHeadline"), CoreUxText.Get("UxCode_PageState_OrderDetailNoPathMessage"), null, canRetry: false);

    public static PageStateView OrderDetailReadFailed(string? message, string? fix) =>
        Error(CoreUxText.Get("UxCode_PageState_OrderDetailReadFailedHeadline"), string.IsNullOrWhiteSpace(message) ? OrderPageText.UnknownReadFailure : message,
            string.IsNullOrWhiteSpace(fix) ? CoreUxText.Get("UxCode_PageState_OrderDetailReadFailedFix") : fix);

    public static PageStateView OrderDetailCoreNotReady(string? coreError) =>
        Error(CoreUxText.Get("UxCode_PageState_OrderDetailCoreNotReadyHeadline"), OrderPageText.CoreNotReady(coreError), CoreUxText.Get("UxCode_PageState_OrderDetailCoreNotReadyFix"));

    public static PageStateView LibraryEmpty() =>
        Empty(CoreUxText.Get("UxCode_PageState_LibraryEmptyHeadline"), CoreUxText.Get("UxCode_PageState_LibraryEmptyMessage"), CoreUxText.Get("UxCode_PageState_LibraryEmptyAction")) with
        {
            Illustration = StateIllustrationKind.EmptyLibrary,
        };

    public static PageStateView SearchInitial() =>
        Empty(CoreUxText.Get("UxCode_PageState_SearchInitialHeadline"), CoreUxText.Get("UxCode_PageState_SearchInitialMessage"), CoreUxText.Get("UxCode_PageState_SearchInitialAction")) with
        {
            Illustration = StateIllustrationKind.EmptySearch,
        };

    public static PageStateView SearchNoHits() =>
        Empty(CoreUxText.Get("UxCode_PageState_SearchNoHitsHeadline"), CoreUxText.Get("UxCode_PageState_SearchNoHitsMessage"), CoreUxText.Get("UxCode_PageState_SearchNoHitsAction")) with
        {
            Illustration = StateIllustrationKind.EmptySearchNoHits,
        };

    public static PageStateView ProjectUnreadable() =>
        Error(CoreUxText.Get("UxCode_PageState_ProjectUnreadableHeadline"), CoreUxText.Get("UxCode_PageState_ProjectUnreadableMessage"), null, canRetry: false, actionLabel: CoreUxText.Get("UxCode_PageState_ProjectUnreadableAction"));

    // ---- 第二批接入（ux-states3）：同步工具页的空态/失败态 + 域包向导草案列表的加载/空/失败 ----

    public static PageStateView RebuildNoEntries() =>
        Empty(CoreUxText.Get("UxCode_PageState_RebuildNoEntriesHeadline"), CoreUxText.Get("UxCode_PageState_RebuildNoEntriesMessage"), CoreUxText.Get("UxCode_PageState_RebuildNoEntriesAction"));

    public static PageStateView RebuildFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_RebuildFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_RebuildFailedMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_RebuildFailedFix"));

    public static PageStateView RebuildServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_RebuildServiceUnavailableHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_RebuildServiceUnavailableFix"));

    public static PageStateView InputLockNoInputs() =>
        Empty(CoreUxText.Get("UxCode_PageState_InputLockNoInputsHeadline"), CoreUxText.Get("UxCode_PageState_InputLockNoInputsMessage"), CoreUxText.Get("UxCode_PageState_InputLockBindInputsAction"));

    public static PageStateView InputLockNoDiff() =>
        Empty(CoreUxText.Get("UxCode_PageState_InputLockNoDiffHeadline"), CoreUxText.Get("UxCode_PageState_InputLockNoDiffMessage"), CoreUxText.Get("UxCode_PageState_InputLockBindInputsAction"));

    public static PageStateView InputLockFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_InputLockFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_InputLockFailedMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_InputLockFailedFix"));

    public static PageStateView InputLockDiffFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_InputLockDiffFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_InputLockDiffFailedMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_InputLockDiffFailedFix"));

    public static PageStateView InputLockServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_InputLockServiceUnavailableHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_InputLockServiceUnavailableFix"));

    public static PageStateView RegressionNoCases() =>
        Empty(CoreUxText.Get("UxCode_PageState_RegressionNoCasesHeadline"), CoreUxText.Get("UxCode_PageState_RegressionNoCasesMessage"), CoreUxText.Get("UxCode_PageState_RegressionNoCasesAction"));

    public static PageStateView RegressionFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_RegressionFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_RegressionFailedMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_RegressionFailedFix"));

    public static PageStateView RegressionServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_RegressionServiceUnavailableHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_RegressionServiceUnavailableFix"));

    public static PageStateView StaleAllFresh() =>
        Empty(CoreUxText.Get("UxCode_PageState_StaleAllFreshHeadline"), CoreUxText.Get("UxCode_PageState_StaleAllFreshMessage"), CoreUxText.Get("UxCode_PageState_StaleAllFreshAction"));

    public static PageStateView StaleNoSavedReports() =>
        Empty(CoreUxText.Get("UxCode_PageState_StaleNoSavedReportsHeadline"), CoreUxText.Get("UxCode_PageState_StaleNoSavedReportsMessage"), CoreUxText.Get("UxCode_PageState_StaleNoSavedReportsAction"));

    public static PageStateView StaleServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_StaleServiceUnavailableHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_StaleServiceUnavailableFix"));

    public static PageStateView StaleCheckFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_StaleCheckFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_StaleCheckFailedMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_StaleCheckFailedFix"));

    public static PageStateView ConstraintNoViolations() =>
        Empty(CoreUxText.Get("UxCode_PageState_ConstraintNoViolationsHeadline"), CoreUxText.Get("UxCode_PageState_ConstraintNoViolationsMessage"), CoreUxText.Get("UxCode_PageState_ConstraintNoViolationsAction"));

    public static PageStateView ConstraintEvalFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_ConstraintEvalFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_ConstraintEvalFailedMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_ConstraintEvalFailedFix"));

    public static PageStateView ConstraintServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_ConstraintServiceUnavailableHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_ConstraintServiceUnavailableFix"));

    public static PageStateView ReflowNoIssues() =>
        Empty(CoreUxText.Get("UxCode_PageState_ReflowNoIssuesHeadline"), CoreUxText.Get("UxCode_PageState_ReflowNoIssuesMessage"), CoreUxText.Get("UxCode_PageState_ReflowNoIssuesAction"));

    public static PageStateView ReflowCoreNotReady(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_ReflowCoreNotReadyHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_ReflowCoreNotReadyFix"));

    public static PageStateView ReflowCheckFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_ReflowCheckFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_ValidationResultMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_ReflowCheckFailedFix"));

    public static PageStateView ReflowLoadFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_ReflowLoadFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_DraftMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_ReflowLoadFailedFix"));

    public static PageStateView InductionNoIssues() =>
        Empty(CoreUxText.Get("UxCode_PageState_InductionNoIssuesHeadline"), CoreUxText.Get("UxCode_PageState_InductionNoIssuesMessage"), CoreUxText.Get("UxCode_PageState_InductionNoIssuesAction"));

    public static PageStateView InductionCoreNotReady(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_InductionCoreNotReadyHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_InductionCoreNotReadyFix"));

    public static PageStateView InductionCheckFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_InductionCheckFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_ValidationResultMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_InductionCheckFailedFix"));

    public static PageStateView InductionStartFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_InductionStartFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_DraftMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_InductionStartFailedFix"));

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
        Empty(CoreUxText.Get("UxCode_PageState_SlotTasksNoIssuesHeadline"), CoreUxText.Get("UxCode_PageState_SlotTasksNoIssuesMessage"), CoreUxText.Get("UxCode_PageState_SlotTasksNoIssuesAction"));

    public static PageStateView SlotTasksServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_SlotTasksServiceUnavailableHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_SlotTasksServiceUnavailableFix"));

    public static PageStateView SlotTasksFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_SlotTasksFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_SlotTasksFailedMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_SlotTasksFailedFix"));

    public static PageStateView DomainPackDraftsLoading() => Loading(CoreUxText.Get("UxCode_PageState_DomainPackDraftsSubject"));

    public static PageStateView DomainPackDraftsEmpty() =>
        Empty(CoreUxText.Get("UxCode_PageState_DomainPackDraftsEmptyHeadline"), CoreUxText.Get("UxCode_PageState_DomainPackDraftsEmptyMessage"), CoreUxText.Get("UxCode_PageState_DomainPackDraftsEmptyAction"));

    public static PageStateView DomainPackDraftsFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_DomainPackDraftsFailedHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_DomainPackDraftsFailedMessageFallback") : detail,
            CoreUxText.Get("UxCode_PageState_DomainPackDraftsFailedFix"));

    public static PageStateView DomainPackServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_DomainPackServiceUnavailableHeadline"), string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail, CoreUxText.Get("UxCode_PageState_DomainPackServiceUnavailableFix"));

    // ---- 全站收口（ux-p0-5 closure）：页面通用的错误态，一句话给原因 + 一个可做的下一步 ----

    public static PageStateView OperationFailed(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_OperationFailedHeadline"),
            string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_ErrorFallbackMessage") : detail,
            CoreUxText.Get("UxCode_PageState_OperationFailedFix"));


    // ---- 全站收口（ux-p0-5 closure）：旧内联列表空态迁到共享 StateView，旧文案 key 继续作消息体 ----

    public static PageStateView AiActionsNoIssues(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_AiActionsNoIssuesHeadline"), message, CoreUxText.Get("UxCode_PageState_AiActionsNoIssuesAction"));

    public static PageStateView CandidatesNoIssues(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_CandidatesNoIssuesHeadline"), message, CoreUxText.Get("UxCode_PageState_CandidatesNoIssuesAction"));

    public static PageStateView ContextNoIssues(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_ContextNoIssuesHeadline"), message, CoreUxText.Get("UxCode_PageState_ContextNoIssuesAction"));

    public static PageStateView ContextNoInvalid(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_ContextNoInvalidHeadline"), message, CoreUxText.Get("UxCode_PageState_ContextNoInvalidAction"));

    public static PageStateView DiffNoChanges(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_DiffNoChangesHeadline"), message, CoreUxText.Get("UxCode_PageState_DiffNoChangesAction"));

    public static PageStateView PointLibraryEmpty(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_PointLibraryEmptyHeadline"), message, CoreUxText.Get("UxCode_PageState_PointLibraryEmptyAction"));

    public static PageStateView PointNoUsage(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_PointNoUsageHeadline"), message, CoreUxText.Get("UxCode_PageState_PointNoUsageAction"));

    public static PageStateView ProviderNoCandidates(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_ProviderNoCandidatesHeadline"), message, CoreUxText.Get("UxCode_PageState_ProviderNoCandidatesAction"));

    public static PageStateView ProviderNoMissing(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_ProviderNoMissingHeadline"), message, CoreUxText.Get("UxCode_PageState_ProviderNoMissingAction"));

    public static PageStateView RecipeNoFieldChanges(string sameRaw) =>
        Empty(CoreUxText.Get("UxCode_PageState_RecipeNoFieldChangesHeadline"), CoreUxText.Get("UxCode_Recipe_NoFieldChangesSuffix") + sameRaw + CoreUxText.Get("UxCode_Recipe_CloseParenFullwidth"), CoreUxText.Get("UxCode_PageState_RecipeNoFieldChangesAction"));

    public static PageStateView RecipePreviewNoIssues(string detail) =>
        Empty(CoreUxText.Get("UxCode_PageState_RecipePreviewNoIssuesHeadline"), detail, CoreUxText.Get("UxCode_PageState_RecipePreviewNoIssuesAction"));

    public static PageStateView RecipeNoMigrationRecords() =>
        Empty(CoreUxText.Get("UxCode_PageState_RecipeNoMigrationRecordsHeadline"), CoreUxText.Get("UxCode_Recipe_NoMigrationRecordsYet"), CoreUxText.Get("UxCode_PageState_RecipeNoMigrationRecordsAction"));

    public static PageStateView RecipeRollbackPreviewNoIssues() =>
        Empty(CoreUxText.Get("UxCode_PageState_RecipeRollbackPreviewNoIssuesHeadline"), CoreUxText.Get("UxCode_Recipe_RollbackPreviewNoIssues"), CoreUxText.Get("UxCode_PageState_RecipeRollbackPreviewNoIssuesAction"));

    public static PageStateView RecipeLibraryEmpty(string message) =>
        Empty(CoreUxText.Get("UxCode_PageState_RecipeLibraryEmptyHeadline"), message, CoreUxText.Get("UxCode_PageState_RecipeLibraryEmptyAction"));

    public static PageStateView ServiceUnavailable(string? detail) =>
        Error(CoreUxText.Get("UxCode_PageState_ServiceUnavailableHeadline"),
            string.IsNullOrWhiteSpace(detail) ? CoreUxText.Get("UxCode_PageState_CoreNotLoaded") : detail,
            CoreUxText.Get("UxCode_PageState_ServiceUnavailableFix"));
}
