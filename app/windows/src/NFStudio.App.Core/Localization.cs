using System;
using System.Collections.Generic;

namespace NFStudio.App.Core;

/// <summary>轻量 i18n 入口（基建）：壳层词典中文为基线、英文查表；未命中回退基线。语言来自 NFSTUDIO_LANG（默认 zh-CN）。导航标题由 resw（UxCode_Nav_*）拥有，不再在代码里保留中文→英文词典。</summary>
public static class Localization
{
    private static readonly Dictionary<string, string> En = new(StringComparer.OrdinalIgnoreCase)
    {
        ["nav.workbench"] = "Workbench",
        ["nav.assembly_view"] = "Assembly View",
        ["nav.task_center"] = "Task Center",
        ["nav.orders"] = "Orders",
        ["main.mode_preparing"] = " mode; core is loading asynchronously after first frame…",
        ["main.mode_abi"] = " mode; core ABI ",
        ["main.mode"] = " mode",
        ["main.mode_idle"] = "; core not loaded yet",
        ["main.mode_loading"] = "; loading core…",
        ["main.mode_degraded"] = "; core unavailable (Degraded)",
        ["main.mode_abi_suffix"] = "; core ABI ",
        ["shell.recent"] = "Recent",
        ["shell.recent_empty"] = "No recent pages yet",
        ["shell.search_hint"] = "Ctrl+K Search",
        ["shell.expert_workbench"] = "Expert Workbench",
        ["shell.expert_hint"] = "All V6 tools and audit pages; filter by name.",
        ["shell.expert_filter"] = "Filter tools…",
        ["shell.expert_close"] = "Back to main",
        ["shell.search_title"] = "Global search",
        ["shell.search_placeholder"] = "Search pages, tools, actions or recent… (Enter opens, Esc closes)",
        ["shell.search_meta"] = " results",
        ["shell.search_footer"] = "Up/Down select · Enter open · Esc close",
        ["shell.palette_recent"] = "Recent · ",
        ["shell.nav_collapse"] = "Collapse navigation",
        ["shell.nav_expand"] = "Expand navigation",
        ["shell.nav_open_drawer"] = "Open navigation",
        ["shell.nav_close_drawer"] = "Close navigation",
        ["shell.nav_collapse_tip"] = "Collapse navigation (Ctrl+B)",
        ["shell.nav_expand_tip"] = "Expand navigation (Ctrl+B)",
        ["shell.nav_close_drawer_tip"] = "Close the navigation drawer (Esc)",
        ["shell.nav_drawer_tip"] = "Open the navigation drawer (Ctrl+B); Esc closes",
    };


    /// <summary>当前语言（默认 zh-CN；可由 NFSTUDIO_LANG 覆盖为 en-US 等）。</summary>
    public static string Language { get; private set; } = Detect();

    public static bool IsEnglish => Language.StartsWith("en", StringComparison.OrdinalIgnoreCase);

    /// <summary>取本地化文案：英文且命中键 → 英文，否则回退中文基线。</summary>
    public static string T(string key, string zh) => IsEnglish ? LookupEnglish(key) ?? zh : zh;

    /// <summary>英文查表：壳层词典优先，其次按主题拆分的首页词典（HomeTranslations，保持每个成员块 &lt; 60 行）。</summary>
    private static string? LookupEnglish(string key)
    {
        if (En.TryGetValue(key, out var en)) return en;
        return HomeTranslations.TryGet(key, out var home) ? home : null;
    }

    public static void SetLanguage(string? lang)
    {
        if (!string.IsNullOrWhiteSpace(lang)) Language = lang.Trim();
    }

    private static string Detect()
    {
        var env = Environment.GetEnvironmentVariable("NFSTUDIO_LANG");
        return string.IsNullOrWhiteSpace(env) ? "zh-CN" : env.Trim();
    }
}