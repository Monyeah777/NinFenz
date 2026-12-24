namespace NFStudio.App.Core;

/// <summary>
/// UX P1-1 主页与首次导览的文案：全部走 Localization.T（英文查表、中文基线）。
/// 放在 Core 而不是 Pages/*.xaml.cs，避免触碰 i18n 的 cjk_code_literals 棘轮与页面 x:Uid 计数。
/// </summary>
public static class HomeCopy
{
    private static string T(string key, string zh) =>
        Localization.IsEnglish && HomeTranslations.TryGet(key, out var en) ? en ?? zh : zh;

    public static string Title() => T("home.title", "主页");
    public static string Subtitle() => T("home.subtitle", "从这里开始：新建或继续一张生产单，或者导入已有资料。");
    public static string HeroTitle() => T("home.hero_title", "你要做什么？");

    public static string ActionNew() => T("home.action_new", "新建生产单");
    public static string ActionNewDetail() => T("home.action_new_detail", "选一种交付形态，再填标题。");
    public static string ActionContinue() => T("home.action_continue", "继续上次");
    public static string ActionContinueEmpty() => T("home.action_continue_empty", "继续上次（暂无记录）");
    public static string ActionContinueDetail(string title) => string.Format(T("home.action_continue_detail", "回到 {0}"), title);
    public static string ActionImport() => T("home.action_import", "导入已有资料");
    public static string ActionImportDetail() => T("home.action_import_detail", "填写或选择本地文件。");
    public static string ImportFocusStatus() => T("home.import_focus_status", "在下方填写或选择文件，再点「导入」。");

    public static string RecentTitle() => T("home.recent_title", "最近使用");
    public static string RecentEmpty() => T("home.recent_empty", "还没有最近使用记录。");

    public static string QueueTitle() => T("home.queue_title", "待我处理");
    public static string QueueHint() => T("home.queue_hint", "阻断或等你补输入的生产单，先看最靠前的 3 张。");
    public static string QueueLoading() => T("home.queue_loading", "正在读取你的生产单…");
    public static string QueueUnavailable() => T("home.queue_unavailable", "核心尚未就绪，暂时读不到生产单。");
    public static string QueueEmpty() => T("home.queue_empty", "现在没有待处理的生产单。");
    public static string QueueMore(int count) => string.Format(T("home.queue_more", "还有 {0} 条待处理，查看全部 →"), count);
    public static string QueueAll() => T("home.queue_all", "查看全部生产单 →");
    public static string QueueCount(int pending, int shown) =>
        string.Format(T("home.queue_count", "待处理 {0} 张 · 显示 {1} 张"), pending, shown);
    public static string QueueError(string message) => string.Format(T("home.queue_error", "读取生产单失败：{0}"), message);
    public static string QueueItemAutomation(string title, string status, string subtitle) =>
        string.Format(T("home.queue_item_automation", "{0}，{1}，{2}"), title, status, subtitle);

    public static string TourEyebrow(int index, int total) =>
        string.Format(T("home.tour_eyebrow", "第 {0} 步，共 {1} 步"), index + 1, total);
    public static string TourWelcome() => T("home.tour_welcome", "欢迎使用 NF Studio");
    public static string TourIntro() => T("home.tour_intro", "3 步看懂一张生产单。一次只讲一件事，随时可以跳过。");

    public static string TourTitle(int index) => index switch
    {
        0 => T("home.tour_step1_title", "一张生产单，收好一次交付"),
        1 => T("home.tour_step2_title", "五段链，一眼看到下一步"),
        _ => T("home.tour_step3_title", "每个结果，都有证据可查"),
    };

    public static string TourBody(int index) => index switch
    {
        0 => T("home.tour_step1_body", "生产单把这次要交付的东西收在一处：你给它输入，选好做法，它记得做到哪、还缺什么。先用内置样例「批处理成本结论」看一遍——只读预览，不写进你的数据。"),
        1 => T("home.tour_step2_body", "输入 → 做法 → 运行 → 产物 → 交付。五段依次往前走；当前段会告诉你缺什么、下一步是什么。"),
        _ => T("home.tour_step3_body", "结果不是一句话：用了哪些输入、谁确认过、能不能回滚，都记在证据里。平时收起不挡路，需要时可展开核对。"),
    };

    public static string TourNote(int index) => index switch
    {
        0 => T("home.tour_step1_note", "样例单：批处理成本结论 · 长文 · 内置只读样例"),
        1 => T("home.tour_step2_note", "输入 → 做法 → 运行 → 产物 → 交付"),
        _ => T("home.tour_step3_note", "证据：输入来源 · 确认人 · 版本与回滚"),
    };

    public static string TourNext() => T("home.tour_next", "下一步");
    public static string TourFinish() => T("home.tour_finish", "完成导览");
    public static string TourSkip() => T("home.tour_skip", "跳过导览");
    public static string TourBack() => T("home.tour_back", "上一步");
    public static string TourFinished() => T("home.tour_finished", "导览已完成。需要时可以重看。");
    public static string TourSkipped() => T("home.tour_skipped", "已跳过导览。需要时可以重看。");
    public static string TourReplay() => T("home.tour_replay", "重看 3 步导览");

    public static string SampleTitle() => T("home.sample_title", "试用样例");
    public static string SampleHint() => T("home.sample_hint", "在独立样例区（不在数据根内）生成一份清楚标注的样例文档，用来试导入。它不是你的真实数据，可随时清除。");
    public static string SampleCreate() => T("home.sample_create", "生成试用样例");
    public static string SampleClear() => T("home.sample_clear", "清除试用样例");
    public static string SampleReady(string path) => string.Format(T("home.sample_ready", "试用样例已放在独立样例区（非真实数据）：{0}"), path);
    public static string SampleCleared() => T("home.sample_cleared", "已清除试用样例。你的生产单没有改动。");
    public static string SampleNone() => T("home.sample_none", "当前没有试用样例。");
    public static string SamplePath(string path) => string.Format(T("home.sample_path", "样例位置：{0}"), path);
    public static string SampleFailed(string message) => string.Format(T("home.sample_failed", "试用样例操作失败：{0}"), message);
    public static string SampleUnavailable() => T("home.sample_unavailable", "样例区不可写，无法生成试用样例。请检查系统临时目录权限。");

    public static string ImportTitle() => T("home.import_title", "导入已有资料");
    public static string ImportHint() => T("home.import_hint", "把本地 Markdown、文本、JSON、YAML 或 CSV 加入当前工作区，开始一次导入。");
    public static string Browse() => T("home.browse", "选择文件…");
    public static string SampleButton() => T("home.sample_button", "生成试用样例并导入");
    public static string ImportAction() => T("home.import_action", "导入");
    public static string PathHeader() => T("home.path_header", "本地文件路径");
    public static string PathPlaceholder() => T("home.path_placeholder", "D:\\docs\\input.md");

    public static string SampleMarker() => T("home.sample_marker",
        "NF Studio 试用样例（不是真实数据）\n\n此目录由主页「生成试用样例」创建，不属于你的数据根，也不是生产单。\n可以在主页「清除试用样例」一键删除。\n");

    public static string SampleMarkdown() => T("home.sample_markdown", SampleMarkdownZh);

    private const string SampleMarkdownZh = """
# 试用样例：一次最小交付

这是 NF Studio 生成的试用样例，不是你的真实数据；可随时在主页清除。

## 这次要交付什么
用 300 字以内讲清：我们为什么改用批处理，成本降了多少。

## 输入
- 一句话目标
- 两条事实

## 做法
先给结论，再给两条依据。
""";
}
