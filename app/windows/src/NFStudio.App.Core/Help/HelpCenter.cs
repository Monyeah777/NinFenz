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

    public static string Title() => T("help.title");
    public static string Intro() => T("help.intro");
    public static string QuickHeading() => T("help.quick_heading");
    public static string ShortcutsHeading() => T("help.shortcuts_heading");
    public static string ChangelogHeading() => T("help.changelog_heading");
    public static string ChangelogSource() => T("help.changelog_source");
    public static string ChangelogMissing() => T("help.changelog_missing");
    public static string ChangelogLinkText() => T("help.changelog_link");
    public static string ChangelogOpened() => T("help.changelog_opened");
    public static string ChangelogLinkFailed() => T("help.changelog_link_failed");
    public static string TourReplayText() => T("help.tour_replay");
    public static string TourHint() => T("help.tour_hint");
    public static string CloseText() => T("help.close");
    public static string ShellLinkText() => T("help.shell_link");
    public static string ShellLinkTip() => T("help.shell_link_tip");
    public static string InlineTitle() => T("help.inline_title");
    public static string InlineIntro() => T("help.inline_intro");
    public static string InlineFooter() => T("help.inline_footer");

    /// <summary>快速上手主题：一段一个念头，只说用户能做的动作，不出现内部协议编号。</summary>
    public static IReadOnlyList<HelpTopic> Topics() => new[]
    {
        new HelpTopic(T("help.topic1_title"),
            T("help.topic1_body")),
        new HelpTopic(T("help.topic2_title"),
            T("help.topic2_body")),
        new HelpTopic(T("help.topic3_title"),
            T("help.topic3_body")),
        new HelpTopic(T("help.topic4_title"),
            T("help.topic4_body")),
    };

    /// <summary>快捷键表：与 MainWindow 的 KeyboardAccelerator 现状逐条对应。</summary>
    public static IReadOnlyList<HelpShortcut> Shortcuts() => new[]
    {
        new HelpShortcut("Ctrl+K", T("help.key_search")),
        new HelpShortcut("Ctrl+B", T("help.key_nav")),
        new HelpShortcut("Ctrl+Z", T("help.key_undo")),
        new HelpShortcut("Ctrl+Y / Ctrl+Shift+Z", T("help.key_redo")),
        new HelpShortcut("F1", T("help.key_help")),
        new HelpShortcut("Esc", T("help.key_esc")),
    };

    /// <summary>主页 inline 快速说明的三句话（常驻可见，不折叠、不依赖打开覆盖层）。</summary>
    public static IReadOnlyList<string> InlineTips() => new[]
    {
        T("help.tip1"),
        T("help.tip2"),
        T("help.tip3"),
    };

    private static string T(string key) =>
        Localization.IsEnglish && HelpTranslations.TryGet(key, out var en) && !string.IsNullOrEmpty(en)
            ? en : CoreUxText.Get(key);
}
