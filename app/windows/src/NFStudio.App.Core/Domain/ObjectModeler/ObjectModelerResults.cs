using System.Globalization;

namespace NFStudio.App.Core.Domain.ObjectModeler;

public sealed record ObjectIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";

    public string Line => Code + " " + Path + ": " + Message + " → " + Fix;
    public string ErrorLine => Code + " " + Path + ": " + Message + CoreUxText.Get("UxCode_ObjectModeler_ErrorLineFixSep") + Fix;
    public string Brief => Code + " " + Path + " " + Message;
}

public sealed record ObjectInvalidFile(string Path, string Code, string Message)
{
    public string Line => "! " + Path + " " + Code + ": " + Message;
}

public sealed record ObjectTypeRow
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string Version { get; init; } = "";
    public string Origin { get; init; } = "";
    public int FieldCount { get; init; }
    public string TypeDigest { get; init; } = "";
    public string SchemaDigest { get; init; } = "";
    public int VersionsCount { get; init; }
    public string Path { get; init; } = "";

    public string Line => Id + "@" + Version + " [" + Origin + "] fields=" + FieldCount.ToString(CultureInfo.InvariantCulture) +
        " type_digest=" + ObjectDigest.Short(TypeDigest) + " schema_digest=" + ObjectDigest.Short(SchemaDigest) +
        " versions=" + VersionsCount.ToString(CultureInfo.InvariantCulture) + " path=" + Path;
}

public sealed record ObjectTypeListView
{
    public IReadOnlyList<ObjectTypeRow> Types { get; init; } = Array.Empty<ObjectTypeRow>();
    public IReadOnlyList<ObjectInvalidFile> Invalid { get; init; } = Array.Empty<ObjectInvalidFile>();
}

public sealed record ObjectTypeValidateView
{
    public bool Valid { get; init; }
    public IReadOnlyList<ObjectIssueView> Issues { get; init; } = Array.Empty<ObjectIssueView>();
    public ObjectTypeDefinition? Type { get; init; }
    public string TypeDigest { get; init; } = "";
    public string SchemaDigest { get; init; } = "";
    public string CompiledJson { get; init; } = "";
}

public sealed record ObjectTypeShowView
{
    public bool Found { get; init; }
    public bool Valid { get; init; }
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string ActiveVersion { get; init; } = "";
    public string Origin { get; init; } = "";
    public string SchemaDigest { get; init; } = "";
    public ObjectTypeDefinition? Type { get; init; }
    public string CompiledJson { get; init; } = "";
    public ObjectFormView? Form { get; init; }
    public IReadOnlyList<ObjectTypeVersionRef> Versions { get; init; } = Array.Empty<ObjectTypeVersionRef>();
    public IReadOnlyList<ObjectIssueView> Issues { get; init; } = Array.Empty<ObjectIssueView>();
}

public sealed record ObjectTypeRegisterView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public bool Already { get; init; }
    public string TypeDigest { get; init; } = "";
    public string SchemaDigest { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record ObjectInstanceRow
{
    public string Id { get; init; } = "";
    public string Type { get; init; } = "";
    public string TypeVersion { get; init; } = "";
    public string State { get; init; } = "";
    public string InstanceDigest { get; init; } = "";
    public string Path { get; init; } = "";

    public string Line => Id + " type=" + Type + "@" + TypeVersion + " state=" + State +
        " instance_digest=" + ObjectDigest.Short(InstanceDigest) + " path=" + Path;
}

public sealed record ObjectInstanceListView
{
    public IReadOnlyList<ObjectInstanceRow> Instances { get; init; } = Array.Empty<ObjectInstanceRow>();
}

public sealed record ObjectInstanceValidateView
{
    public bool Valid { get; init; }
    public string TypeId { get; init; } = "";
    public string TypeVersion { get; init; } = "";
    public string SchemaDigest { get; init; } = "";
    public string InstanceDigest { get; init; } = "";
    public IReadOnlyList<string> Defaulted { get; init; } = Array.Empty<string>();
    public IReadOnlyList<ObjectIssueView> Issues { get; init; } = Array.Empty<ObjectIssueView>();
}

public sealed record ObjectInstanceSaveView
{
    public string Id { get; init; } = "";
    public string Type { get; init; } = "";
    public string Version { get; init; } = "";
    public bool Already { get; init; }
    public string InstanceDigest { get; init; } = "";
    public IReadOnlyList<string> Defaulted { get; init; } = Array.Empty<string>();
    public string Path { get; init; } = "";
}

public sealed record ObjectInstanceRecord
{
    public string Id { get; init; } = "";
    public string Type { get; init; } = "";
    public string TypeVersion { get; init; } = "";
    public string InstanceDigest { get; init; } = "";
    public ObjectFieldValues Fields { get; init; } = new();
    public string RawJson { get; init; } = "";
}

public sealed record ObjectInstanceShowView
{
    public bool Found { get; init; }
    public bool Valid { get; init; }
    public bool Stale { get; init; }
    public string ActiveVersion { get; init; } = "";
    public ObjectInstanceRecord? Instance { get; init; }
    public IReadOnlyList<ObjectIssueView> Issues { get; init; } = Array.Empty<ObjectIssueView>();
    public IReadOnlyList<string> Defaulted { get; init; } = Array.Empty<string>();
}

public sealed record ObjectRevalidateRow
{
    public string Id { get; init; } = "";
    public string Type { get; init; } = "";
    public string TypeVersion { get; init; } = "";
    public string State { get; init; } = "";
    public bool LatestValid { get; init; }
    public IReadOnlyList<ObjectIssueView> LatestIssues { get; init; } = Array.Empty<ObjectIssueView>();
}

public sealed record ObjectRevalidateView
{
    public int Count { get; init; }
    public int Valid { get; init; }
    public int Stale { get; init; }
    public int Invalid { get; init; }
    public int MissingType { get; init; }
    public IReadOnlyList<ObjectRevalidateRow> Results { get; init; } = Array.Empty<ObjectRevalidateRow>();
    public IReadOnlyList<ObjectInvalidFile> InvalidFiles { get; init; } = Array.Empty<ObjectInvalidFile>();
}

public sealed record ObjectExportView
{
    public string Id { get; init; } = "";
    public string Out { get; init; } = "";
    public bool SchemaValid { get; init; }
    public string TypeDigest { get; init; } = "";
    public string SchemaDigest { get; init; } = "";
    public string InstanceDigest { get; init; } = "";
}

public sealed record ObjectExportVerifyView
{
    public bool Valid { get; init; }
    public string TypeId { get; init; } = "";
    public string TypeVersion { get; init; } = "";
    public string SchemaDigest { get; init; } = "";
    public string InstanceDigest { get; init; } = "";
    public IReadOnlyList<ObjectIssueView> Issues { get; init; } = Array.Empty<ObjectIssueView>();
}

public sealed record ObjectDeleteView
{
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record ObjectSearchHit
{
    public string Type { get; init; } = "";
    public bool TypeKnown { get; init; }
    public string Id { get; init; } = "";
    public long Score { get; init; }
    public IReadOnlyList<string> MatchedFields { get; init; } = Array.Empty<string>();
    public string Path { get; init; } = "";
    public string Snippet { get; init; } = "";

    public string Line => "[" + Type + (TypeKnown ? "" : " unknown-type") + "] " + Id +
        " score=" + Score.ToString(CultureInfo.InvariantCulture) +
        " fields=" + string.Join(",", MatchedFields) + " path=" + Path + " · " + Snippet;
}

public sealed record ObjectSearchView
{
    public IReadOnlyList<ObjectSearchHit> Hits { get; init; } = Array.Empty<ObjectSearchHit>();
    public int Total { get; init; }
    public int Count { get; init; }
}
