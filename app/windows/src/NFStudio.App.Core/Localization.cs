using System;
using System.Collections.Generic;

namespace NFStudio.App.Core;

/// <summary>轻量 i18n 入口（基建）：中文为基线、英文查表；未命中回退基线。语言来自 NFSTUDIO_LANG（默认 zh-CN）。</summary>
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
        ["shell.search_hint"] = "⌘K Search",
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


    private static readonly Dictionary<string, string> NavEn = new(StringComparer.Ordinal)
    {
        ["装配视图"] = "Assembly View",
        ["组合工作台"] = "Combo Workbench",
        ["域包向导"] = "Domain Pack Wizard",
        ["谁在用"] = "Who Uses It",
        ["离线包源"] = "Offline Package Sources",
        ["对象类型建模器"] = "Object Type Modeler",
        ["数据槽位"] = "Data Slots",
        ["输入映射表"] = "Input Mapping",
        ["交付形态"] = "Delivery Forms",
        ["同源投影"] = "Multi-form Projection",
        ["图文卡片"] = "Card Deck",
        ["长文问答"] = "Q&A",
        ["形态一致性"] = "Form Consistency",
        ["形态模板与样例"] = "Form Templates & Samples",
        ["按形态起步"] = "Start by Form",
        ["形态专用预览"] = "Form Preview",
        ["输入指纹锁"] = "Input Fingerprint Lock",
        ["输入→产物影响面"] = "Input→Output Impact",
        ["重建验证"] = "Rebuild Verification",
        ["环境指纹"] = "Environment Fingerprint",
        ["槽位任务合同"] = "Slot Task Contract",
        ["候选区与真源隔离"] = "Candidates",
        ["AI 动作 = 类型化操作"] = "AI Actions (Typed)",
        ["本地模型接入"] = "Local Model",
        ["AI 运行史料"] = "AI Run Ledger",
        ["离线任务包"] = "Offline Task Package",
        ["最小读集路由"] = "Minimal Reading Set",
        ["证据缺口提示"] = "Evidence Gaps",
        ["统一任务中心"] = "Task Center",
        ["我的动作"] = "My Actions",
        ["保护锁（锁定槽位）"] = "Protection Locks",
        ["工作区可携带包"] = "Workspace Bundle",
        ["人工确认点（恒真）"] = "Human Confirm",
        ["上下文装配单"] = "Context Manifest",
        ["约束包"] = "Constraint Pack",
        ["供应商能力卡 / 模型无关路由"] = "Provider Cards",
        ["可变项声明"] = "Variables",
        ["样例回归集"] = "Regression Suite",
        ["产物 diff / 两次装配对照"] = "Artifact Diff",
        ["形态投影声明"] = "Projection Spec",
        ["可复算数字"] = "Computable Numbers",
        ["数据陈旧标记"] = "Stale Marker",
        ["要点单元"] = "Point Units",
        ["长度预算"] = "Length Budget",
        ["工作台"] = "Workbench",
    };

    /// <summary>主窗口导航标签：英文模式查表，否则原样。</summary>
    public static string Nav(string zh) => IsEnglish && NavEn.TryGetValue(zh, out var en) ? en : zh;

    /// <summary>导航中文名 → 英文名（与当前语言无关；全局面板搜索两种文案都要能搜到）。</summary>
    public static string NavEnglish(string zh) => NavEn.TryGetValue(zh, out var en) ? en : zh;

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