namespace NFStudio.App.Core;

/// <summary>P0-2 导航条目：一级入口 8 个 + 专家工作台里的 V6 工具页。纯数据，不依赖 XAML。</summary>
public sealed record NavItem(
    string Id,
    string TitleKey,
    string EnglishTitle,
    string AreaKey,
    string KeywordsKey,
    string PageKey)
{
    // Resolution is lazy so CoreUxText.Lookup can be installed after type initialization,
    // and the active resource language is honoured on every access.
    public string Title => NavText(TitleKey);
    public string Area => NavText(AreaKey);
    public string Keywords => NavText(KeywordsKey);

    private static string NavText(string key) => key.Length == 0 ? "" : CoreUxText.Get(key);
}

/// <summary>全局搜索命中：Recent 标记来自最近访问；Score 越大越靠前。</summary>
public sealed record NavHit(NavItem Item, bool Recent, int Score);

/// <summary>
/// P0-2 的导航索引：8 个一级入口（主页/生产单/资料/工作台/交付/资产/设置/专家工作台），
/// 以及收进专家工作台的 77 个既有导航按钮（V6 工具页）。搜索 = 标题 + 角色关键词 + 最近。
/// </summary>
public static class AppNavigation
{
    public const string ExpertWorkbenchId = "expert.workbench";
    public const int MaxRecent = 8;

    private static readonly NavItem[] PrimaryItems =
    {
        new("home", "UxCode_Nav_Title_home", "Home", "UxCode_Nav_Area_Start", "UxCode_Nav_Keywords_home", "ImportPage"),
        new("orders", "UxCode_Nav_Title_orders", "Orders", "UxCode_Nav_Area_Delivery", "UxCode_Nav_Keywords_orders", "OrdersPage"),
        new("library", "UxCode_Nav_Title_library", "Library", "UxCode_Nav_Area_Library", "UxCode_Nav_Keywords_library", "LibraryPage"),
        new("workbench", "UxCode_Nav_Title_workbench", "Workbench", "UxCode_Nav_Area_Creation", "UxCode_Nav_Keywords_workbench", "WorkbenchPage"),
        new("deliveries", "UxCode_Nav_Title_deliveries", "Deliveries", "UxCode_Nav_Area_Delivery", "UxCode_Nav_Keywords_deliveries", "DeliveryPage"),
        new("assets", "UxCode_Nav_Title_assets", "Assets", "UxCode_Nav_Area_Assets", "UxCode_Nav_Keywords_assets", "DatasetPage"),
        new("settings", "UxCode_Nav_Title_settings", "Settings", "UxCode_Nav_Area_System", "UxCode_Nav_Keywords_settings", "SettingsPage"),
        new("expert.workbench", "UxCode_Nav_Title_expertworkbench", "Expert Workbench", "UxCode_Nav_Area_Expert", "UxCode_Nav_Keywords_expertworkbench", ""),
    };

    // expert 组 0..25
    private static readonly NavItem[] ExpertA =
    {
        new("expert.newWindow", "New Window", "New Window", "UxCode_Nav_Area_Basics", "", ""),
        new("expert.SearchPage", "Search", "Search", "UxCode_Nav_Area_Basics", "", "SearchPage"),
        new("expert.PortGraphPage", "Port Graph", "Port Graph", "UxCode_Nav_Area_Basics", "ports contracts assets ledger", "PortGraphPage"),
        new("expert.CommandPalettePage", "Commands", "Commands", "UxCode_Nav_Area_Basics", "", "CommandPalettePage"),
        new("expert.LibraryPage", "Library", "Library", "UxCode_Nav_Area_Basics", "", "LibraryPage"),
        new("expert.OrdersPage", "Orders", "Orders", "UxCode_Nav_Area_Basics", "", "OrdersPage"),
        new("expert.AssemblyViewPage", "UxCode_Nav_Title_expertAssemblyViewPage", "Assembly View", "UxCode_Nav_Area_ProductionChain", "UxCode_Nav_Keywords_expertAssemblyViewPage", "AssemblyViewPage"),
        new("expert.ImportPage", "Import", "Import", "UxCode_Nav_Area_ProductionChain", "", "ImportPage"),
        new("expert.EditorPage", "Editor", "Editor", "UxCode_Nav_Area_ProductionChain", "", "EditorPage"),
        new("expert.ReaderPage", "Reader", "Reader", "UxCode_Nav_Area_ProductionChain", "", "ReaderPage"),
        new("expert.OutlinePage", "Outline", "Outline", "UxCode_Nav_Area_ProductionChain", "", "OutlinePage"),
        new("expert.BlocksPage", "Blocks", "Blocks", "UxCode_Nav_Area_ProductionChain", "", "BlocksPage"),
        new("expert.ExportPage", "Export", "Export", "UxCode_Nav_Area_ProductionChain", "", "ExportPage"),
        new("expert.BatchPage", "Batch", "Batch", "UxCode_Nav_Area_ProductionChain", "", "BatchPage"),
        new("expert.RecipePage", "Recipes", "Recipes", "UxCode_Nav_Area_ProductionChain", "", "RecipePage"),
        new("expert.PackPage", "Packs", "Packs", "UxCode_Nav_Area_ProductionChain", "", "PackPage"),
        new("expert.ComboWorkbenchPage", "UxCode_Nav_Title_expertComboWorkbenchPage", "Combo Workbench", "UxCode_Nav_Area_ProductionChain", "UxCode_Nav_Keywords_expertComboWorkbenchPage", "ComboWorkbenchPage"),
        new("expert.DomainPackWizardPage", "UxCode_Nav_Title_expertDomainPackWizardPage", "Domain Pack Wizard", "UxCode_Nav_Area_ProductionChain", "UxCode_Nav_Keywords_expertDomainPackWizardPage", "DomainPackWizardPage"),
        new("expert.ReferenceImpactPage", "UxCode_Nav_Title_expertReferenceImpactPage", "Who Uses It", "UxCode_Nav_Area_ProductionChain", "UxCode_Nav_Keywords_expertReferenceImpactPage", "ReferenceImpactPage"),
        new("expert.PackageSourcePage", "UxCode_Nav_Title_expertPackageSourcePage", "Offline Package Sources", "UxCode_Nav_Area_Forms", "UxCode_Nav_Keywords_expertPackageSourcePage", "PackageSourcePage"),
        new("expert.ObjectModelerPage", "UxCode_Nav_Title_expertObjectModelerPage", "Object Type Modeler", "UxCode_Nav_Area_Forms", "UxCode_Nav_Keywords_expertObjectModelerPage", "ObjectModelerPage"),
        new("expert.DatasetPage", "UxCode_Nav_Title_expertDatasetPage", "Data Slots", "UxCode_Nav_Area_Forms", "UxCode_Nav_Keywords_expertDatasetPage", "DatasetPage"),
        new("expert.MappingPage", "UxCode_Nav_Title_expertMappingPage", "Input Mapping", "UxCode_Nav_Area_Forms", "UxCode_Nav_Keywords_expertMappingPage", "MappingPage"),
        new("expert.DeliveryFormPage", "UxCode_Nav_Title_expertDeliveryFormPage", "Delivery Forms", "UxCode_Nav_Area_Forms", "UxCode_Nav_Keywords_expertDeliveryFormPage", "DeliveryFormPage"),
        new("expert.ProjectionPage", "UxCode_Nav_Title_expertProjectionPage", "Multi-form Projection", "UxCode_Nav_Area_Forms", "UxCode_Nav_Keywords_expertProjectionPage", "ProjectionPage"),
        new("expert.CardPage", "UxCode_Nav_Title_expertCardPage", "Card Deck", "UxCode_Nav_Area_Forms", "UxCode_Nav_Keywords_expertCardPage", "CardPage"),
        new("expert.QaPage", "UxCode_Nav_Title_expertQaPage", "Q&A", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertQaPage", "QaPage"),
    };

    // expert 组 26..51
    private static readonly NavItem[] ExpertB =
    {
        new("expert.ConsistencyPage", "UxCode_Nav_Title_expertConsistencyPage", "Form Consistency", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertConsistencyPage", "ConsistencyPage"),
        new("expert.FormTemplatePage", "UxCode_Nav_Title_expertFormTemplatePage", "Form Templates & Samples", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertFormTemplatePage", "FormTemplatePage"),
        new("expert.StartPage", "UxCode_Nav_Title_expertStartPage", "Start by Form", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertStartPage", "StartPage"),
        new("expert.FormPreviewPage", "UxCode_Nav_Title_expertFormPreviewPage", "Form Preview", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertFormPreviewPage", "FormPreviewPage"),
        new("expert.InputLockPage", "UxCode_Nav_Title_expertInputLockPage", "Input Fingerprint Lock", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertInputLockPage", "InputLockPage"),
        new("expert.ImpactPage", "UxCode_Nav_Title_expertImpactPage", "Input→Output Impact", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertImpactPage", "ImpactPage"),
        new("expert.RebuildPage", "UxCode_Nav_Title_expertRebuildPage", "Rebuild Verification", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertRebuildPage", "RebuildPage"),
        new("expert.EnvironmentPage", "UxCode_Nav_Title_expertEnvironmentPage", "Environment Fingerprint", "UxCode_Nav_Area_Validation", "UxCode_Nav_Keywords_expertEnvironmentPage", "EnvironmentPage"),
        new("expert.SlotTasksPage", "UxCode_Nav_Title_expertSlotTasksPage", "Slot Task Contract", "UxCode_Nav_Area_AiTasks", "UxCode_Nav_Keywords_expertSlotTasksPage", "SlotTasksPage"),
        new("expert.CandidatesPage", "UxCode_Nav_Title_expertCandidatesPage", "Candidates", "UxCode_Nav_Area_AiTasks", "UxCode_Nav_Keywords_expertCandidatesPage", "CandidatesPage"),
        new("expert.AiActionsPage", "UxCode_Nav_Title_expertAiActionsPage", "AI Actions (Typed)", "UxCode_Nav_Area_AiTasks", "UxCode_Nav_Keywords_expertAiActionsPage", "AiActionsPage"),
        new("expert.LocalModelPage", "UxCode_Nav_Title_expertLocalModelPage", "Local Model", "UxCode_Nav_Area_AiTasks", "UxCode_Nav_Keywords_expertLocalModelPage", "LocalModelPage"),
        new("expert.AiLedgerPage", "UxCode_Nav_Title_expertAiLedgerPage", "AI Run Ledger", "UxCode_Nav_Area_AiTasks", "UxCode_Nav_Keywords_expertAiLedgerPage", "AiLedgerPage"),
        new("expert.OfflineTaskPackagePage", "UxCode_Nav_Title_expertOfflineTaskPackagePage", "Offline Task Package", "UxCode_Nav_Area_AiTasks", "UxCode_Nav_Keywords_expertOfflineTaskPackagePage", "OfflineTaskPackagePage"),
        new("expert.ReadingSetPage", "UxCode_Nav_Title_expertReadingSetPage", "Minimal Reading Set", "UxCode_Nav_Area_AiTasks", "UxCode_Nav_Keywords_expertReadingSetPage", "ReadingSetPage"),
        new("expert.EvidenceGapPage", "UxCode_Nav_Title_expertEvidenceGapPage", "Evidence Gaps", "UxCode_Nav_Area_AiTasks", "UxCode_Nav_Keywords_expertEvidenceGapPage", "EvidenceGapPage"),
        new("expert.TaskCenterPage", "UxCode_Nav_Title_expertTaskCenterPage", "Task Center", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertTaskCenterPage", "TaskCenterPage"),
        new("expert.MyActionsPage", "UxCode_Nav_Title_expertMyActionsPage", "My Actions", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertMyActionsPage", "MyActionsPage"),
        new("expert.ProtectionLockPage", "UxCode_Nav_Title_expertProtectionLockPage", "Protection Locks", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertProtectionLockPage", "ProtectionLockPage"),
        new("expert.WorkspaceBundlePage", "UxCode_Nav_Title_expertWorkspaceBundlePage", "Workspace Bundle", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertWorkspaceBundlePage", "WorkspaceBundlePage"),
        new("expert.HumanConfirmPage", "UxCode_Nav_Title_expertHumanConfirmPage", "Human Confirm", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertHumanConfirmPage", "HumanConfirmPage"),
        new("expert.ContextPage", "UxCode_Nav_Title_expertContextPage", "Context Manifest", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertContextPage", "ContextPage"),
        new("expert.ConstraintPage", "UxCode_Nav_Title_expertConstraintPage", "Constraint Pack", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertConstraintPage", "ConstraintPage"),
        new("expert.ProviderPage", "UxCode_Nav_Title_expertProviderPage", "Provider Cards", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertProviderPage", "ProviderPage"),
        new("expert.VariablesPage", "UxCode_Nav_Title_expertVariablesPage", "Variables", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertVariablesPage", "VariablesPage"),
        new("expert.RegressionPage", "UxCode_Nav_Title_expertRegressionPage", "Regression Suite", "UxCode_Nav_Area_ConfirmRules", "UxCode_Nav_Keywords_expertRegressionPage", "RegressionPage"),
    };

    // expert 组 52..76
    private static readonly NavItem[] ExpertC =
    {
        new("expert.DiffPage", "UxCode_Nav_Title_expertDiffPage", "Artifact Diff", "UxCode_Nav_Area_CompareNumbers", "UxCode_Nav_Keywords_expertDiffPage", "DiffPage"),
        new("expert.ProjectionSpecPage", "UxCode_Nav_Title_expertProjectionSpecPage", "Projection Spec", "UxCode_Nav_Area_CompareNumbers", "UxCode_Nav_Keywords_expertProjectionSpecPage", "ProjectionSpecPage"),
        new("expert.NumberPage", "UxCode_Nav_Title_expertNumberPage", "Computable Numbers", "UxCode_Nav_Area_CompareNumbers", "UxCode_Nav_Keywords_expertNumberPage", "NumberPage"),
        new("expert.StalePage", "UxCode_Nav_Title_expertStalePage", "Stale Marker", "UxCode_Nav_Area_CompareNumbers", "UxCode_Nav_Keywords_expertStalePage", "StalePage"),
        new("expert.PointPage", "UxCode_Nav_Title_expertPointPage", "Point Units", "UxCode_Nav_Area_CompareNumbers", "UxCode_Nav_Keywords_expertPointPage", "PointPage"),
        new("expert.LengthPage", "UxCode_Nav_Title_expertLengthPage", "Length Budget", "UxCode_Nav_Area_CompareNumbers", "UxCode_Nav_Keywords_expertLengthPage", "LengthPage"),
        new("expert.WorkbenchPage", "UxCode_Nav_Title_expertWorkbenchPage", "Workbench", "UxCode_Nav_Area_WorkbenchSystem", "", "WorkbenchPage"),
        new("expert.IadePage", "IADE", "IADE", "UxCode_Nav_Area_WorkbenchSystem", "", "IadePage"),
        new("expert.ValidationPage", "Validate", "Validate", "UxCode_Nav_Area_WorkbenchSystem", "", "ValidationPage"),
        new("expert.MergePage", "Merge", "Merge", "UxCode_Nav_Area_WorkbenchSystem", "", "MergePage"),
        new("expert.IncrementalPage", "Incremental", "Incremental", "UxCode_Nav_Area_WorkbenchSystem", "", "IncrementalPage"),
        new("expert.AiPage", "AI", "AI", "UxCode_Nav_Area_WorkbenchSystem", "", "AiPage"),
        new("expert.TranslatePage", "Translate", "Translate", "UxCode_Nav_Area_WorkbenchSystem", "", "TranslatePage"),
        new("expert.AgentPage", "Agent", "Agent", "UxCode_Nav_Area_WorkbenchSystem", "", "AgentPage"),
        new("expert.CcosPage", "CCOS", "CCOS", "UxCode_Nav_Area_WorkbenchSystem", "", "CcosPage"),
        new("expert.BoardPage", "Board", "Board", "UxCode_Nav_Area_WorkbenchSystem", "", "BoardPage"),
        new("expert.PerformancePage", "Perf", "Perf", "UxCode_Nav_Area_WorkbenchSystem", "", "PerformancePage"),
        new("expert.StylePage", "Style", "Style", "UxCode_Nav_Area_WorkbenchSystem", "", "StylePage"),
        new("expert.SharePage", "Share", "Share", "UxCode_Nav_Area_WorkbenchSystem", "", "SharePage"),
        new("expert.BackupPage", "Backup", "Backup", "UxCode_Nav_Area_WorkbenchSystem", "", "BackupPage"),
        new("expert.SecurityPage", "Security", "Security", "UxCode_Nav_Area_WorkbenchSystem", "", "SecurityPage"),
        new("expert.PortablePage", "Portable", "Portable", "UxCode_Nav_Area_WorkbenchSystem", "", "PortablePage"),
        new("expert.MigrationPage", "Migration", "Migration", "UxCode_Nav_Area_WorkbenchSystem", "", "MigrationPage"),
        new("expert.DeliveryPage", "Delivery", "Delivery", "UxCode_Nav_Area_WorkbenchSystem", "", "DeliveryPage"),
        new("expert.SettingsPage", "Settings", "Settings", "UxCode_Nav_Area_WorkbenchSystem", "", "SettingsPage"),
    };

    private static readonly IReadOnlyList<NavItem> AllItems = BuildAll();

    /// <summary>一级入口（固定 8 个）。</summary>
    public static IReadOnlyList<NavItem> Primary => PrimaryItems;

    /// <summary>一级入口 + 专家工作台的全部工具页。</summary>
    public static IReadOnlyList<NavItem> All => AllItems;

    private static IReadOnlyList<NavItem> BuildAll()
    {
        var all = new List<NavItem>(PrimaryItems);
        all.AddRange(ExpertA);
        all.AddRange(ExpertB);
        all.AddRange(ExpertC);
        return all;
    }

    /// <summary>中文/英文界面下的显示标题。</summary>
    public static string DisplayTitle(NavItem item) => Localization.IsEnglish ? item.EnglishTitle : item.Title;

    /// <summary>按页面类型名反查导航条目（最近列表与标题用）。</summary>
    public static NavItem? FindByPageKey(string pageKey)
    {
        if (string.IsNullOrWhiteSpace(pageKey)) return null;
        foreach (var item in AllItems)
            if (string.Equals(item.PageKey, pageKey, StringComparison.Ordinal)) return item;
        return null;
    }

    /// <summary>最近访问里显示的人话标题；不在导航目录里的页退回页名去掉 Page。</summary>
    public static string TitleForPageKey(string pageKey)
    {
        var item = FindByPageKey(pageKey);
        if (item is not null) return DisplayTitle(item);
        var extra = ExtraTitle(pageKey);
        if (extra is not null) return Localization.IsEnglish ? extra.Value.En : extra.Value.Zh;
        return pageKey.EndsWith("Page", StringComparison.Ordinal) ? pageKey[..^4] : pageKey;
    }

    private static (string Zh, string En)? ExtraTitle(string pageKey) => pageKey switch
    {
        "OrderDetailPage" => (CoreUxText.Get("UxCode_Nav_Extra_OrderDetail"), "Order Detail"),
        "ProjectDetailPage" => (CoreUxText.Get("UxCode_Nav_Extra_ProjectDetail"), "Project Detail"),
        "InductionPage" => (CoreUxText.Get("UxCode_Nav_Extra_Induction"), "Induction"),
        "RecordingPage" => (CoreUxText.Get("UxCode_Nav_Extra_Recording"), "Recording"),
        "ReflowPage" => (CoreUxText.Get("UxCode_Nav_Extra_Reflow"), "Reflow"),
        "ReviewPage" => (CoreUxText.Get("UxCode_Nav_Extra_Review"), "Review"),
        _ => null,
    };

    /// <summary>P0-2 全局搜索：空查询 = 最近 → 8 个一级入口；非空 = 多词 AND，标题命中优先，其次专家工具。</summary>
    public static IReadOnlyList<NavHit> Search(string? query, IReadOnlyList<NavItem> items, IReadOnlyList<string> recentPageKeys, int take = 12)
    {
        var q = (query ?? string.Empty).Trim();
        var hits = new List<NavHit>();
        if (q.Length == 0)
        {
            foreach (var key in recentPageKeys)
            {
                var recent = items.FirstOrDefault(i => string.Equals(i.PageKey, key, StringComparison.Ordinal));
                if (recent is not null && hits.All(h => h.Item.Id != recent.Id)) hits.Add(new NavHit(recent, true, 0));
            }
            foreach (var primary in items.Where(i => PrimaryItems.Any(p => p.Id == i.Id)))
                if (hits.All(h => h.Item.Id != primary.Id)) hits.Add(new NavHit(primary, false, 0));
            return hits.Take(take).ToList();
        }
        var recentKeys = new HashSet<string>(recentPageKeys, StringComparer.Ordinal);
        foreach (var item in items)
        {
            var score = Score(item, q);
            if (score <= 0) continue;
            var isRecent = item.PageKey.Length > 0 && recentKeys.Contains(item.PageKey);
            var isPrimary = PrimaryItems.Any(p => p.Id == item.Id);
            hits.Add(new NavHit(item, isRecent, score + (isPrimary ? 30 : 0) + (isRecent ? 25 : 0)));
        }
        return hits.OrderByDescending(h => h.Score).ThenBy(h => h.Item.Id, StringComparer.Ordinal).Take(take).ToList();
    }

    private static int Score(NavItem item, string query)
    {
        var tokens = query.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        if (tokens.Length == 0) return 0;
        var title = item.Title + " " + item.EnglishTitle;
        var hay = title + " " + item.Keywords + " " + item.Area + " " + item.Id;
        var score = 0;
        foreach (var token in tokens)
        {
            if (title.StartsWith(token, StringComparison.OrdinalIgnoreCase)) score += 80;
            else if (title.IndexOf(token, StringComparison.OrdinalIgnoreCase) >= 0) score += 55;
            else if (hay.IndexOf(token, StringComparison.OrdinalIgnoreCase) >= 0) score += 15;
            else return 0;
        }
        return score;
    }
}
