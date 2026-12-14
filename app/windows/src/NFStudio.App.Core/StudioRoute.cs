namespace NFStudio.App.Core;

public enum StudioGroup
{
    Library,
    Capture,
    Author,
    Assemble,
    Review,
    Packs,
    Automate,
    Sync,
    System
}

public sealed record StudioRoute(string Id, string Title, StudioGroup Group, string? ModuleId = null);

public static class StudioRoutes
{
    public static readonly StudioRoute Home = new("library.home", "Library", StudioGroup.Library, "C1");
    public static readonly StudioRoute Search = new("library.search", "Search", StudioGroup.Library, "D2");
    public static readonly StudioRoute Import = new("capture.import", "Import", StudioGroup.Capture, "A1");
    public static readonly StudioRoute NewProject = new("capture.new", "New Project", StudioGroup.Capture, "B10");
    public static readonly StudioRoute Quick = new("capture.quick", "Quick", StudioGroup.Capture, "A2");
    public static readonly StudioRoute Editor = new("author.editor", "Editor", StudioGroup.Author, "A4");
    public static readonly StudioRoute Reader = new("author.reader", "Reader", StudioGroup.Author, "C4");
    public static readonly StudioRoute Project = new("author.project", "Project Detail", StudioGroup.Author, "C5");
    public static readonly StudioRoute Flow = new("author.flow", "Flow", StudioGroup.Author, "A3");
    public static readonly StudioRoute Delivery = new("assemble.delivery", "Delivery", StudioGroup.Assemble, "B1");
    public static readonly StudioRoute Plan = new("assemble.plan", "Plan", StudioGroup.Assemble, "B2");
    public static readonly StudioRoute Export = new("assemble.export", "Export Center", StudioGroup.Assemble, "C7");
    public static readonly StudioRoute Review = new("review.review", "Review", StudioGroup.Review, "D1");
    public static readonly StudioRoute Validation = new("review.validation", "Validation", StudioGroup.Review, "B7");
    public static readonly StudioRoute DecisionLog = new("review.decision", "Decision Log", StudioGroup.Review, "D4");
    public static readonly StudioRoute PackCenter = new("packs.center", "Pack Center", StudioGroup.Packs, "C3");
    public static readonly StudioRoute PackBuilder = new("packs.builder", "Pack Builder", StudioGroup.Packs, "A8");
    public static readonly StudioRoute PackUpdate = new("packs.update", "Pack Update", StudioGroup.Packs, "C3");
    public static readonly StudioRoute Batch = new("automate.batch", "Batch", StudioGroup.Automate, "B5");
    public static readonly StudioRoute Series = new("automate.series", "Series", StudioGroup.Automate, "B5");
    public static readonly StudioRoute Ccos = new("automate.ccos", "CCOS", StudioGroup.Automate, "D1");
    public static readonly StudioRoute Agent = new("automate.agent", "Agent", StudioGroup.Automate, "D1");
    public static readonly StudioRoute Tui = new("automate.tui", "TUI", StudioGroup.Automate, "C8");
    public static readonly StudioRoute Sync = new("sync.sync", "Sync", StudioGroup.Sync, "C9");
    public static readonly StudioRoute Backup = new("sync.backup", "Backup", StudioGroup.Sync, "C9");
    public static readonly StudioRoute Settings = new("system.settings", "Settings", StudioGroup.System, "C10");
    public static readonly StudioRoute Pro = new("system.pro", "Pro", StudioGroup.System, "C10");
    public static readonly StudioRoute Print = new("system.print", "Print", StudioGroup.System, "C7");
    public static readonly StudioRoute Security = new("system.security", "Security", StudioGroup.System, "D6");
    public static readonly StudioRoute Migration = new("system.migration", "Migration", StudioGroup.System, "D4");
    public static readonly StudioRoute Portable = new("sync.portable", "Portable", StudioGroup.Sync, "C9");

    public static readonly IReadOnlyList<StudioRoute> All = new[]
    {
        Home, Search, Import, NewProject, Quick, Editor, Reader, Project, Flow,
        Delivery, Plan, Export, Review, Validation, DecisionLog,
        PackCenter, PackBuilder, PackUpdate, Batch, Series, Ccos, Agent, Tui,
        Sync, Backup, Settings, Pro, Print, Security, Migration, Portable
    };
}
