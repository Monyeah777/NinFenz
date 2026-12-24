using System;
using System.Collections.Generic;

namespace NFStudio.App.Core;

/// <summary>UX P2-2：帮助面板的一条快速上手问题（标题 + 一段解释）。</summary>
public sealed record HelpTopic(string Title, string Body);

/// <summary>UX P2-2：键盘快捷键表的一行（按键 + 动作）。</summary>
public sealed record HelpShortcut(string Keys, string Action);

/// <summary>
/// UX P2-2：壳层「帮助与快速说明」与主页 inline 快速说明的唯一文案/内容来源。
/// 全部经本地化查表（英文查 HelpTranslations）；不新增页面、不新增 resw 页前缀、不新增 XAML 按钮基线。
/// </summary>
public static class HelpCenter
{
    public const int TopicCount = 4;
    public const int ShortcutCount = 6;
    public const int InlineTipCount = 3;

    public static string Title() => T("help.title", "帮助与快速说明");
    public static string Intro() => T("help.intro", "三分钟看懂怎么用；按 F1 随时回到这里。");
    public static string QuickHeading() => T("help.quick_heading", "快速上手");
    public static string ShortcutsHeading() => T("help.shortcuts_heading", "键盘快捷键");
    public static string ChangelogHeading() => T("help.changelog_heading", "更新日志");
    public static string ChangelogSource() => T("help.changelog_source", "下面是随应用提供的 CHANGELOG.md 的最新一段；完整更新日志见下方链接。");
    public static string ChangelogMissing() => T("help.changelog_missing", "这次构建没有随附 CHANGELOG.md；仍可以用下方链接打开仓库里的完整更新日志。");
    public static string ChangelogLinkText() => T("help.changelog_link", "打开完整更新日志");
    public static string ChangelogOpened() => T("help.changelog_opened", "已请求打开完整更新日志。");
    public static string ChangelogLinkFailed() => T("help.changelog_link_failed", "没有打开更新日志：系统没有接受这个链接。");
    public static string TourReplayText() => T("help.tour_replay", "重看 3 步导览");
    public static string TourHint() => T("help.tour_hint", "第一次用，或者想再看一遍？");
    public static string CloseText() => T("help.close", "关闭");
    public static string ShellLinkText() => T("help.shell_link", "帮助");
    public static string ShellLinkTip() => T("help.shell_link_tip", "打开帮助与快速说明（F1）");
    public static string InlineTitle() => T("help.inline_title", "快速说明");
    public static string InlineIntro() => T("help.inline_intro", "第一次用？记住这三句就够了。");
    public static string InlineFooter() => T("help.inline_footer", "按 F1 或点顶部工具条的「帮助」，可以重看 3 步导览、查看更新日志。");

    /// <summary>快速上手主题：一段一个念头，只说用户能做的动作，不出现内部协议编号。</summary>
    public static IReadOnlyList<HelpTopic> Topics() => new[]
    {
        new HelpTopic(T("help.topic1_title", "从主页开始"),
            T("help.topic1_body", "主页有三个入口：新建生产单、继续上次、导入已有资料。下面的「待我处理」只列出现在需要你动手的单，最多先显示 3 张。")),
        new HelpTopic(T("help.topic2_title", "一张单，五段链"),
            T("help.topic2_body", "输入 → 做法 → 运行 → 产物 → 交付。每张生产单沿这五段走；当前段会说明缺什么、下一步去哪里。")),
        new HelpTopic(T("help.topic3_title", "结果和证据在一起"),
            T("help.topic3_body", "展开证据可以看到输入来源、确认人和版本与回滚。没有证据的结论不会被说成已确认。")),
        new HelpTopic(T("help.topic4_title", "改错了怎么办"),
            T("help.topic4_body", "会改数据的动作先给预览或确认。看顶部工具条的可撤销提示，再按 Ctrl+Z 撤销；文本框里的 Ctrl+Z 仍是文本撤销。")),
    };

    /// <summary>快捷键表：与 MainWindow 的 KeyboardAccelerator 现状逐条对应。</summary>
    public static IReadOnlyList<HelpShortcut> Shortcuts() => new[]
    {
        new HelpShortcut("Ctrl+K", T("help.key_search", "打开全局搜索")),
        new HelpShortcut("Ctrl+B", T("help.key_nav", "收起或展开导航")),
        new HelpShortcut("Ctrl+Z", T("help.key_undo", "撤销可撤销的动作（文本框内为文本撤销）")),
        new HelpShortcut("Ctrl+Y / Ctrl+Shift+Z", T("help.key_redo", "重做刚撤销的动作")),
        new HelpShortcut("F1", T("help.key_help", "打开帮助与快速说明")),
        new HelpShortcut("Esc", T("help.key_esc", "关闭帮助、搜索或专家工作台")),
    };

    /// <summary>主页 inline 快速说明的三句话（常驻可见，不折叠、不依赖打开覆盖层）。</summary>
    public static IReadOnlyList<string> InlineTips() => new[]
    {
        T("help.tip1", "新建生产单，或者直接导入已有资料；不确定时先用主页的试用样例（不在数据根里，可清除）。"),
        T("help.tip2", "五段链：输入 → 做法 → 运行 → 产物 → 交付。每一步缺什么，页面会直接告诉你。"),
        T("help.tip3", "按 F1 打开帮助：可以重看 3 步导览，也能查看更新日志。"),
    };

    private static string T(string key, string zh) =>
        Localization.IsEnglish && HelpTranslations.TryGet(key, out var en) && !string.IsNullOrEmpty(en) ? en : zh;
}
