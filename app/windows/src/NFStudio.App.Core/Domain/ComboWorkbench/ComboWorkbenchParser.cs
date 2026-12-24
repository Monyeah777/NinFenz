using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ComboWorkbench;

/// <summary>A-02：ComboWorkbenchService 的 CoreResponse → typed view 的唯一边界。
/// 形状不符（result 不是 JSON 对象/不可解析）返回 null，由页面沿用旧 Err 文案或空文案；
/// 字段级读取与旧页面的 S / I / Truth / as JsonObject / is JsonArray 容错语义一致。</summary>
public static class ComboWorkbenchParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        var raw = response.Result?.ToJsonString();
        if (string.IsNullOrEmpty(raw)) return null;
        try
        {
            using var doc = JsonDocument.Parse(raw);
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return null;
            return parse(doc.RootElement);
        }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    public static ComboCatalog? Catalog(CoreResponse response) => Read(response, ParseCatalog);
    public static ComboSolveView? Solve(CoreResponse response) => Read(response, ParseSolve);
    public static ComboWorkbenchListView? WorkbenchList(CoreResponse response) => Read(response, ParseWorkbenchList);
    public static ComboWorkbenchDoc? Show(CoreResponse response) => Read(response, ParseDoc);
    public static ComboMaterializePreview? PreviewMaterialize(CoreResponse response) => Read(response, ParsePreview);
    public static ComboMaterializeResult? Materialize(CoreResponse response) => Read(response, ParseMaterialized);
    public static ComboOrderResult? CreateOrder(CoreResponse response) => Read(response, ParseOrder);
    public static ComboCompatReport? Compat(CoreResponse response) => Read(response, ParseCompat);
    public static ComboCompatListView? CompatList(CoreResponse response) => Read(response, ParseCompatList);

    private static ComboCatalog ParseCatalog(JsonElement e)
    {
        var counts = ComboRead.Object(e, "counts");
        var packs = new List<ComboCatalogPack>();
        foreach (var item in ComboRead.Array(e, "packs"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            packs.Add(new ComboCatalogPack
            {
                Name = ComboText.Str(item, "name"),
                ModuleCount = ComboText.Int(item, "module_count"),
                AssetCount = ComboRead.ArrayCountOrNull(item, "assets"),
            });
        }
        var modules = new List<ComboCatalogModule>();
        foreach (var item in ComboRead.Array(e, "modules"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            modules.Add(new ComboCatalogModule
            {
                Id = ComboText.Str(item, "id"),
                Pack = ComboText.Str(item, "pack"),
                Layer = ComboText.Str(item, "layer"),
            });
        }
        var assets = new List<ComboCatalogAsset>();
        foreach (var item in ComboRead.Array(e, "assets"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            assets.Add(new ComboCatalogAsset { Spec = ComboText.Str(item, "spec") });
        }
        return new ComboCatalog
        {
            PackCount = ComboText.Int(counts, "packs"),
            ModuleCount = ComboText.Int(counts, "modules"),
            AssetCount = ComboText.Int(counts, "assets"),
            Packs = packs,
            Modules = modules,
            Assets = assets,
        };
    }

    private static ComboSolveView ParseSolve(JsonElement e) => new()
    {
        Legal = ComboText.Str(e, "legal"),
        State = ComboText.Str(e, "state"),
        SelectionDigest = ComboText.Str(e, "selection_digest"),
        Result = ComboRead.Object(e, "result") is { } r ? ParseResult(r) : null,
    };

    private static ComboResult ParseResult(JsonElement e) => new()
    {
        ComboDigest = ComboText.Str(e, "combo_digest"),
        EngineCertificateDigest = ComboText.Str(e, "engine_certificate_digest"),
        Union = ComboRead.Object(e, "union") is { } u ? ParseUnion(u) : null,
        Dedupe = ComboRead.Object(e, "dedupe") is { } d ? ParseDedupe(d) : null,
        Usage = ComboRead.Object(e, "usage") is { } us ? ParseUsage(us) : null,
        GapCount = ComboRead.ArrayCount(e, "gaps"),
        Gaps = ParseGaps(e),
    };

    private static ComboUnion ParseUnion(JsonElement e)
    {
        var counts = ComboRead.Object(e, "counts");
        return new ComboUnion
        {
            ModuleCount = ComboText.Int(counts, "modules"),
            AssetCount = ComboText.Int(counts, "assets"),
            Modules = ComboRead.Texts(e, "modules"),
        };
    }

    private static ComboDedupe ParseDedupe(JsonElement e) => new()
    {
        RawModuleMentions = ComboText.Int(e, "raw_module_mentions"),
        UniqueModules = ComboText.Int(e, "unique_modules"),
        DuplicatesCount = ComboRead.ArrayCountOrNull(e, "duplicates"),
        UnknownModuleMentions = ComboText.Int(e, "unknown_module_mentions"),
        RawAssets = ComboText.Int(e, "raw_assets"),
        UniqueAssets = ComboText.Int(e, "unique_assets"),
        UnresolvedAssetMentions = ComboText.Int(e, "unresolved_asset_mentions"),
        BorrowedModules = ComboText.Int(e, "borrowed_modules"),
    };

    private static ComboUsage ParseUsage(JsonElement e)
    {
        var borrowed = new List<ComboBorrowedModule>();
        foreach (var item in ComboRead.Array(e, "modules_borrowed"))
        {
            borrowed.Add(new ComboBorrowedModule
            {
                Module = ComboText.Str(item, "module"),
                From = ComboText.Str(item, "from"),
                Mode = ComboText.Str(item, "mode"),
                Why = ComboText.Str(item, "why"),
            });
        }
        return new ComboUsage
        {
            Modules = ComboText.Int(e, "modules"),
            Assets = ComboText.Int(e, "assets"),
            ByOrigin = ComboText.Str(e, "by_origin"),
            Borrowed = ComboText.Str(e, "borrowed"),
            References = ComboText.Int(e, "references"),
            ByPack = ComboRead.ObjectPairs(e, "by_pack"),
            ByLayer = ComboRead.ObjectPairs(e, "by_layer"),
            ModulesBorrowed = borrowed,
        };
    }

    private static List<ComboGap> ParseGaps(JsonElement e)
    {
        var gaps = new List<ComboGap>();
        foreach (var item in ComboRead.Array(e, "gaps"))
        {
            gaps.Add(new ComboGap
            {
                Kind = ComboText.Str(item, "kind"),
                Target = ComboText.Str(item, "target"),
                Detail = ComboText.Str(item, "detail"),
                Fix = ComboText.Str(item, "fix"),
            });
        }
        return gaps;
    }

    private static ComboWorkbenchListView ParseWorkbenchList(JsonElement e)
    {
        var rows = new List<ComboWorkbenchRow>();
        foreach (var item in ComboRead.Array(e, "workbenches"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            rows.Add(new ComboWorkbenchRow
            {
                Id = ComboText.Str(item, "id"),
                Name = ComboText.Str(item, "name"),
                Revision = ComboText.Int(item, "revision"),
                State = ComboText.Str(item, "state"),
                Legal = ComboText.Truth(item, "legal"),
                SelectionDigest = ComboText.Str(item, "selection_digest"),
            });
        }
        return new ComboWorkbenchListView { Workbenches = rows, InvalidCount = ComboRead.ArrayCount(e, "invalid") };
    }

    private static ComboWorkbenchDoc ParseDoc(JsonElement e) => new()
    {
        Id = ComboText.Str(e, "id"),
        Name = ComboText.Str(e, "name"),
        Revision = ComboText.Int(e, "revision"),
        State = ComboText.Str(e, "state"),
        SelectionDigest = ComboText.Str(e, "selection_digest"),
        Selection = ComboRead.Object(e, "selection") is { } s ? ParseSelection(s) : new ComboSelection(),
        Result = ComboRead.Object(e, "result") is { } r ? ParseResult(r) : null,
        Freshness = ComboRead.Object(e, "freshness") is { } fr ? ParseFreshness(fr) : null,
        Materialized = ComboRead.Object(e, "materialized") is { } m ? ParseMaterializedDoc(m) : null,
        OrderRef = ComboRead.Object(e, "order_ref") is { } o ? ParseOrderRef(o) : null,
    };

    private static ComboSelection ParseSelection(JsonElement e) => new()
    {
        Packs = ComboRead.Texts(e, "packs"),
        Modules = ComboRead.Texts(e, "modules"),
        Assets = ComboRead.Texts(e, "assets"),
    };

    private static ComboFreshness ParseFreshness(JsonElement e) => new()
    {
        Fresh = ComboText.Str(e, "fresh"),
        FreshIsTrue = ComboText.Truth(e, "fresh"),
        Reason = ComboText.Str(e, "reason"),
        StoredComboDigest = ComboText.Str(e, "stored_combo_digest"),
        CurrentComboDigest = ComboText.Str(e, "current_combo_digest"),
    };

    private static ComboMaterialized ParseMaterializedDoc(JsonElement e) => new()
    {
        Package = ComboText.Str(e, "package"),
        Path = ComboText.Str(e, "path"),
        Pipeline = ComboText.Str(e, "pipeline"),
        Digest = ComboText.Str(e, "digest"),
        ComboDigest = ComboText.Str(e, "combo_digest"),
    };

    private static ComboOrderRef ParseOrderRef(JsonElement e) => new()
    {
        OrderId = ComboText.Str(e, "order_id"),
        Revision = ComboText.Int(e, "revision"),
        Address = ComboText.Str(e, "address"),
        SelectionDigest = ComboText.Str(e, "selection_digest"),
        ComboDigest = ComboText.Str(e, "combo_digest"),
    };

    private static ComboMaterializePreview ParsePreview(JsonElement e) => new()
    {
        Package = ComboText.Str(e, "package"),
        Pipeline = ComboText.Str(e, "pipeline"),
        Files = ComboText.Int(e, "files"),
        WillWrite = ComboText.Int(e, "will_write"),
        References = ComboText.Int(e, "references"),
        ComboDigest = ComboText.Str(e, "combo_digest"),
        Paths = ComboRead.Texts(e, "paths"),
    };

    private static ComboMaterializeResult ParseMaterialized(JsonElement e) => new()
    {
        Package = ComboText.Str(e, "package"),
        Path = ComboText.Str(e, "path"),
        Pipeline = ComboText.Str(e, "pipeline"),
        Written = ComboText.Int(e, "written"),
        PackageDigest = ComboText.Str(e, "package_digest"),
        Registered = ComboText.Str(e, "registered"),
        Paths = ComboRead.Texts(e, "paths"),
        Workbench = ComboRead.Object(e, "workbench") is { } w ? ParseDoc(w) : null,
    };

    private static ComboOrderResult ParseOrder(JsonElement e)
    {
        var order = ComboRead.Object(e, "order");
        var links = ComboRead.Object(e, "links");
        var combo = ComboRead.Object(e, "combo_workbench");
        return new ComboOrderResult
        {
            OrderId = ComboText.Str(order ?? default, "id"),
            OrderState = ComboText.Str(order ?? default, "state"),
            OrderLink = ComboText.Str(links ?? default, "order"),
            RecipeId = ComboText.Str(links ?? default, "recipe"),
            ComboDigest = ComboText.Str(combo ?? default, "combo_digest"),
            SelectionDigest = ComboText.Str(combo ?? default, "selection_digest"),
            Workbench = ComboRead.Object(e, "workbench") is { } w ? ParseDoc(w) : null,
        };
    }

    private static ComboCompatReport ParseCompat(JsonElement e) => new()
    {
        Id = ComboText.Str(e, "id"),
        ReportDigest = ComboText.Str(e, "report_digest"),
        State = ComboText.Str(e, "state"),
        Fresh = ComboText.Str(e, "fresh"),
        StaleReason = ComboText.Str(e, "stale_reason"),
        Summary = ComboRead.Object(e, "summary") is { } s ? ParseCompatSummary(s) : null,
        WorkbenchRef = ComboRead.Object(e, "workbench_ref") is { } w ? ParseCompatRef(w) : null,
        FindingsCount = ComboRead.ArrayCount(e, "findings"),
        Findings = ParseFindings(e),
        DeliveryCoverage = ParseCoverage(e),
    };

    private static ComboCompatSummary ParseCompatSummary(JsonElement e) => new()
    {
        Hard = ComboText.Int(e, "hard"),
        Soft = ComboText.Int(e, "soft"),
        Info = ComboText.Int(e, "info"),
        Acked = ComboText.Int(e, "acked"),
        SoftUnacked = ComboText.Int(e, "soft_unacked"),
        CanMaterialize = ComboText.Str(e, "can_materialize"),
        CanCreateOrder = ComboText.Str(e, "can_create_order"),
        CanMaterializeIsTrue = ComboText.Truth(e, "can_materialize"),
        CanCreateOrderIsTrue = ComboText.Truth(e, "can_create_order"),
    };

    private static ComboCompatWorkbenchRef ParseCompatRef(JsonElement e) => new()
    {
        WorkbenchId = ComboText.Str(e, "workbench_id"),
        WorkbenchRevision = ComboText.Int(e, "workbench_revision"),
        ComboDigest = ComboText.Str(e, "combo_digest"),
    };

    private static List<ComboCompatFinding> ParseFindings(JsonElement e)
    {
        var findings = new List<ComboCompatFinding>();
        foreach (var item in ComboRead.Array(e, "findings"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            findings.Add(new ComboCompatFinding
            {
                Id = ComboText.Str(item, "id"),
                Severity = ComboText.Str(item, "severity"),
                Code = ComboText.Str(item, "code"),
                Category = ComboText.Str(item, "category"),
                Target = ComboText.Str(item, "target"),
                Message = ComboText.Str(item, "message"),
                Path = ComboText.Str(item, "path"),
                Fix = ComboText.Str(item, "fix"),
                Evidence = ParseEvidence(item),
                GapsJson = ComboRead.RawJsonOr(item, "gaps", "[]"),
            });
        }
        return findings;
    }

    private static List<ComboCompatEvidence> ParseEvidence(JsonElement e)
    {
        var evidence = new List<ComboCompatEvidence>();
        foreach (var item in ComboRead.Array(e, "evidence"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            evidence.Add(new ComboCompatEvidence
            {
                Kind = ComboText.Str(item, "kind"),
                PathOrPack = ComboRead.PathOrPack(item),
                Digest = ComboText.Str(item, "digest"),
            });
        }
        return evidence;
    }

    private static List<ComboCompatCoverage> ParseCoverage(JsonElement e)
    {
        var coverage = new List<ComboCompatCoverage>();
        foreach (var item in ComboRead.Array(e, "delivery_coverage"))
        {
            coverage.Add(new ComboCompatCoverage
            {
                Form = ComboText.Str(item, "form"),
                Status = ComboText.Str(item, "status"),
                SourcesJson = ComboRead.RawJsonOr(item, "sources", "[]"),
                GapsJson = ComboRead.RawJsonOr(item, "gaps", "[]"),
            });
        }
        return coverage;
    }

    private static ComboCompatListView ParseCompatList(JsonElement e)
    {
        var rows = new List<ComboCompatReportRow>();
        foreach (var item in ComboRead.Array(e, "reports"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            rows.Add(new ComboCompatReportRow
            {
                Id = ComboText.Str(item, "id"),
                WorkbenchRevision = ComboText.Int(item, "workbench_revision"),
                State = ComboText.Str(item, "state"),
                Fresh = ComboText.Str(item, "fresh"),
            });
        }
        return new ComboCompatListView { Reports = rows };
    }
}
