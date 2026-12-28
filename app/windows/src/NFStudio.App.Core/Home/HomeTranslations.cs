using System;
using System.Collections.Generic;

namespace NFStudio.App.Core;

/// <summary>
/// UX P1-1 主页/导览/试用样例的英文表。单独按主题拆成 3 个小词典：
/// 避免把 Localization.En 的成员块撑到 60 行以上（quality ratchet 的 member_blocks_ge_60 只降不升）。
/// </summary>
internal static class HomeTranslations
{
    private static readonly Dictionary<string, string> Core = new(StringComparer.OrdinalIgnoreCase)
    {
        ["home.title"] = "Home",
        ["home.subtitle"] = "Start here: create a new production order, continue one, or import existing material.",
        ["home.hero_title"] = "What do you want to do?",
        ["home.action_new"] = "New production order",
        ["home.action_new_detail"] = "Pick a delivery form, then enter a title.",
        ["home.action_continue"] = "Continue last",
        ["home.action_continue_empty"] = "Continue last (nothing yet)",
        ["home.action_continue_detail"] = "Back to {0}",
        ["home.action_import"] = "Import existing material",
        ["home.action_import_detail"] = "Type or choose a local file.",
        ["home.import_focus_status"] = "Fill in or choose a file below, then select Import.",
        ["home.recent_title"] = "Recently used",
        ["home.recent_empty"] = "No recent pages yet.",
        ["home.queue_title"] = "Waiting for you",
        ["home.queue_hint"] = "Orders that are blocked or need your input; the top 3 first.",
        ["home.queue_loading"] = "Reading your production orders…",
        ["home.queue_unavailable"] = "Core is not ready yet; production orders cannot be read.",
        ["home.queue_empty"] = "No production orders need your attention right now.",
        ["home.queue_more"] = "{0} more waiting — see all →",
        ["home.queue_all"] = "See all production orders →",
        ["home.queue_count"] = "{0} waiting · showing {1}",
        ["home.queue_error"] = "Could not read production orders: {0}",
        ["home.queue_item_automation"] = "{0}, {1}, {2}",
    };

    private static readonly Dictionary<string, string> Tour = new(StringComparer.OrdinalIgnoreCase)
    {
        ["home.tour_eyebrow"] = "Step {0} of {1}",
        ["home.tour_welcome"] = "Welcome to NF Studio",
        ["home.tour_intro"] = "Understand a production order in 3 steps. One idea at a time; skip whenever you like.",
        ["home.tour_step1_title"] = "One production order holds one delivery",
        ["home.tour_step1_body"] = "A production order keeps a delivery in one place: give it inputs, pick a recipe, and it remembers where you are and what is missing. Take the built-in sample “Batch processing cost brief” for a look — read-only, never written to your data.",
        ["home.tour_step1_note"] = "Sample order: Batch processing cost brief · longform · built-in read-only sample",
        ["home.tour_step2_title"] = "Five stages show the next step",
        ["home.tour_step2_body"] = "Input → Recipe → Run → Output → Delivery. Move through the five stages in order; the current one tells you what is missing and what comes next.",
        ["home.tour_step2_note"] = "Input → Recipe → Run → Output → Delivery",
        ["home.tour_step3_title"] = "Every result comes with evidence",
        ["home.tour_step3_body"] = "A result is more than a sentence: which inputs were used, who confirmed it and whether it can be rolled back are kept as evidence. Folded away until you need to check.",
        ["home.tour_step3_note"] = "Evidence: input sources · confirmer · revision and rollback",
        ["home.tour_next"] = "Next",
        ["home.tour_finish"] = "Finish tour",
        ["home.tour_skip"] = "Skip tour",
        ["home.tour_back"] = "Back",
        ["home.tour_finished"] = "Tour complete. Replay it whenever you like.",
        ["home.tour_skipped"] = "Tour skipped. Replay it whenever you like.",
        ["home.tour_replay"] = "Replay the 3-step tour",
    };

    private static readonly Dictionary<string, string> Sample = new(StringComparer.OrdinalIgnoreCase)
    {
        ["home.more_help_sample"] = "More help and trial sample",
        ["home.sample_title"] = "Trial sample",
        ["home.sample_hint"] = "Creates a clearly labelled sample document in a separate sample area outside your data root for trying import. It is not your real data and can be cleared at any time.",
        ["home.sample_create"] = "Create trial sample",
        ["home.sample_clear"] = "Clear trial sample",
        ["home.sample_ready"] = "Trial sample created in the separate sample area (not real data): {0}",
        ["home.sample_cleared"] = "Trial sample cleared. Your production orders are untouched.",
        ["home.sample_none"] = "No trial sample right now.",
        ["home.sample_path"] = "Sample location: {0}",
        ["home.sample_failed"] = "Trial sample operation failed: {0}",
        ["home.sample_unavailable"] = "The sample area is not writable, so the trial sample cannot be created. Check your temporary folder permissions.",
        ["home.import_title"] = "Import existing material",
        ["home.import_hint"] = "Add local Markdown, text, JSON, YAML or CSV to the current workspace to start an import.",
        ["home.browse"] = "Choose file…",
        ["home.sample_button"] = "Create trial sample and import",
        ["home.import_action"] = "Import",
        ["home.path_header"] = "Local file path",
        ["home.path_placeholder"] = "D:\\docs\\input.md",
        ["home.sample_marker"] = "NF Studio trial sample (not real data)\n\nThis folder was created by Home → Create trial sample. It is outside your data root and is not a production order.\nUse Clear trial sample on Home to remove it.\n",
        ["home.sample_markdown"] = "# Trial sample: a smallest delivery\n\nThis is a trial sample generated by NF Studio. It is not your real data and can be cleared from Home at any time.\n\n## What to deliver\nExplain in 300 words or fewer why we switched to batch processing, and how much cost went down.\n\n## Inputs\n- One goal sentence\n- Two facts\n\n## Recipe\nGive the conclusion first, then two supporting points.\n",
    };

    public static bool TryGet(string key, out string? value)
    {
        if (Core.TryGetValue(key, out var core)) { value = core; return true; }
        if (Tour.TryGetValue(key, out var tour)) { value = tour; return true; }
        if (Sample.TryGetValue(key, out var sample)) { value = sample; return true; }
        value = null;
        return false;
    }
}
