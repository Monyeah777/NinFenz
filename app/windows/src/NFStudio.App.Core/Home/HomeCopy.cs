namespace NFStudio.App.Core;

/// <summary>
/// UX P1-1 主页与首次导览的文案：全部走 Localization.T（英文查表、中文基线）。
/// 放在 Core 而不是 Pages/*.xaml.cs，避免触碰 i18n 的 cjk_code_literals 棘轮与页面 x:Uid 计数。
/// </summary>
public static class HomeCopy
{
    private static string T(string key) =>
        Localization.IsEnglish && HomeTranslations.TryGet(key, out var en) && !string.IsNullOrEmpty(en)
            ? en : CoreUxText.Get(key);

    public static string Title() => T("home.title");
    public static string Subtitle() => T("home.subtitle");
    public static string HeroTitle() => T("home.hero_title");

    public static string ActionNew() => T("home.action_new");
    public static string ActionNewDetail() => T("home.action_new_detail");
    public static string ActionContinue() => T("home.action_continue");
    public static string ActionContinueEmpty() => T("home.action_continue_empty");
    public static string ActionContinueDetail(string title) => string.Format(T("home.action_continue_detail"), title);
    public static string ActionImport() => T("home.action_import");
    public static string ActionImportDetail() => T("home.action_import_detail");
    public static string ImportFocusStatus() => T("home.import_focus_status");

    public static string RecentTitle() => T("home.recent_title");
    public static string RecentEmpty() => T("home.recent_empty");

    public static string QueueTitle() => T("home.queue_title");
    public static string QueueHint() => T("home.queue_hint");
    public static string QueueLoading() => T("home.queue_loading");
    public static string QueueUnavailable() => T("home.queue_unavailable");
    public static string QueueEmpty() => T("home.queue_empty");
    public static string QueueMore(int count) => string.Format(T("home.queue_more"), count);
    public static string QueueAll() => T("home.queue_all");
    public static string QueueCount(int pending, int shown) =>
        string.Format(T("home.queue_count"), pending, shown);
    public static string QueueError(string message) => string.Format(T("home.queue_error"), message);
    public static string QueueItemAutomation(string title, string status, string subtitle) =>
        string.Format(T("home.queue_item_automation"), title, status, subtitle);

    public static string TourEyebrow(int index, int total) =>
        string.Format(T("home.tour_eyebrow"), index + 1, total);
    public static string TourWelcome() => T("home.tour_welcome");
    public static string TourIntro() => T("home.tour_intro");

    public static string TourTitle(int index) => index switch
    {
        0 => T("home.tour_step1_title"),
        1 => T("home.tour_step2_title"),
        _ => T("home.tour_step3_title"),
    };

    public static string TourBody(int index) => index switch
    {
        0 => T("home.tour_step1_body"),
        1 => T("home.tour_step2_body"),
        _ => T("home.tour_step3_body"),
    };

    public static string TourNote(int index) => index switch
    {
        0 => T("home.tour_step1_note"),
        1 => T("home.tour_step2_note"),
        _ => T("home.tour_step3_note"),
    };

    public static string TourNext() => T("home.tour_next");
    public static string TourFinish() => T("home.tour_finish");
    public static string TourSkip() => T("home.tour_skip");
    public static string TourBack() => T("home.tour_back");
    public static string TourFinished() => T("home.tour_finished");
    public static string TourSkipped() => T("home.tour_skipped");
    public static string TourReplay() => T("home.tour_replay");

    public static string MoreHelpAndSample() => T("home.more_help_sample");

    public static string SampleTitle() => T("home.sample_title");
    public static string SampleHint() => T("home.sample_hint");
    public static string SampleCreate() => T("home.sample_create");
    public static string SampleClear() => T("home.sample_clear");
    public static string SampleReady(string path) => string.Format(T("home.sample_ready"), path);
    public static string SampleCleared() => T("home.sample_cleared");
    public static string SampleNone() => T("home.sample_none");
    public static string SamplePath(string path) => string.Format(T("home.sample_path"), path);
    public static string SampleFailed(string message) => string.Format(T("home.sample_failed"), message);
    public static string SampleUnavailable() => T("home.sample_unavailable");

    public static string ImportTitle() => T("home.import_title");
    public static string ImportHint() => T("home.import_hint");
    public static string Browse() => T("home.browse");
    public static string SampleButton() => T("home.sample_button");
    public static string ImportAction() => T("home.import_action");
    public static string PathHeader() => T("home.path_header");
    public static string PathPlaceholder() => T("home.path_placeholder");

    public static string SampleMarker() => T("home.sample_marker");

    public static string SampleMarkdown() => T("home.sample_markdown");

}
