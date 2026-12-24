using System;
using System.Collections.Generic;

namespace NFStudio.App.Core;

/// <summary>
/// UX P2-2：帮助面板 / 主页快速说明的英文表。按主题拆成 3 个小词典，
/// 保持每个成员块 &lt; 60 行（quality ratchet 的 member block 只降不升）。
/// </summary>
internal static class HelpTranslations
{
    private static readonly Dictionary<string, string> Chrome = new(StringComparer.OrdinalIgnoreCase)
    {
        ["help.title"] = "Help & quick start",
        ["help.intro"] = "Get the basics in three minutes; press F1 to come back here any time.",
        ["help.quick_heading"] = "Quick start",
        ["help.shortcuts_heading"] = "Keyboard shortcuts",
        ["help.changelog_heading"] = "What's new",
        ["help.changelog_source"] = "Below is the latest section of the CHANGELOG.md shipped with the app; open the full changelog from the link below.",
        ["help.changelog_missing"] = "This build does not include CHANGELOG.md; you can still open the full changelog in the repository from the link below.",
        ["help.changelog_link"] = "Open the full changelog",
        ["help.changelog_opened"] = "Asked the system to open the full changelog.",
        ["help.changelog_link_failed"] = "Could not open the changelog: the system did not accept the link.",
        ["help.tour_replay"] = "Replay the 3-step tour",
        ["help.tour_hint"] = "First time here, or want to see it again?",
        ["help.close"] = "Close",
        ["help.shell_link"] = "Help",
        ["help.shell_link_tip"] = "Open Help & quick start (F1)",
        ["help.inline_title"] = "Quick help",
        ["help.inline_intro"] = "First time here? These three lines are enough.",
        ["help.inline_footer"] = "Press F1 or choose Help in the top bar to replay the 3-step tour and see what's new.",
    };

    private static readonly Dictionary<string, string> Topics = new(StringComparer.OrdinalIgnoreCase)
    {
        ["help.topic1_title"] = "Start from Home",
        ["help.topic1_body"] = "Home has three ways in: New production order, Continue last and Import existing material. “Waiting for you” lists only orders that need your action right now, at most 3 first.",
        ["help.topic2_title"] = "One order, five stages",
        ["help.topic2_body"] = "Input → Recipe → Run → Output → Delivery. Every production order follows the five stages; the current one says what is missing and where to go next.",
        ["help.topic3_title"] = "Results come with evidence",
        ["help.topic3_body"] = "Expand the evidence to see input sources, who confirmed it and the revision and rollback. A result without evidence is never shown as confirmed.",
        ["help.topic4_title"] = "Made a mistake?",
        ["help.topic4_body"] = "Actions that change data show a preview or ask for confirmation first. Check the undo hint in the top bar and press Ctrl+Z; inside a text box Ctrl+Z still undoes typing.",
    };

    private static readonly Dictionary<string, string> KeysAndTips = new(StringComparer.OrdinalIgnoreCase)
    {
        ["help.key_search"] = "Open global search",
        ["help.key_nav"] = "Collapse or expand navigation",
        ["help.key_undo"] = "Undo an undoable action (text undo inside text boxes)",
        ["help.key_redo"] = "Redo the action you just undid",
        ["help.key_help"] = "Open Help & quick start",
        ["help.key_esc"] = "Close Help, search or Expert Workbench",
        ["help.tip1"] = "Create a production order or import existing material; when unsure, start with the trial sample on Home (outside your data root and easy to clear).",
        ["help.tip2"] = "Five stages: Input → Recipe → Run → Output → Delivery. Whatever a step is missing, the page tells you directly.",
        ["help.tip3"] = "Press F1 to open Help: replay the 3-step tour and see what's new.",
    };

    public static bool TryGet(string key, out string? value)
    {
        if (Chrome.TryGetValue(key, out var chrome)) { value = chrome; return true; }
        if (Topics.TryGetValue(key, out var topic)) { value = topic; return true; }
        if (KeysAndTips.TryGetValue(key, out var tip)) { value = tip; return true; }
        value = null;
        return false;
    }
}
