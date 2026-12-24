using System.Text.Json;

namespace NFStudio.App.Core.Domain.ObjectModeler;

/// <summary>A-02：对象建模器各写/读 op 结果 → typed 视图。</summary>
public static partial class ObjectModelerParser
{
    public static ObjectTypeValidateView ParseTypeValidate(JsonElement r)
    {
        ObjectTypeDefinition? type = null;
        if (ObjectJsonRead.Object(r, "type") is { } t) type = ParseTypeDefinition(t);
        return new ObjectTypeValidateView
        {
            Valid = ObjectJsonRead.Bool(r, "valid"),
            Issues = ParseIssues(r, "issues"),
            Type = type,
            TypeDigest = ObjectJsonRead.Str(r, "type_digest"),
            SchemaDigest = ObjectJsonRead.Str(r, "schema_digest"),
            CompiledJson = ObjectJsonRead.PrettyObject(r, "compiled"),
        };
    }

    public static ObjectTypeShowView ParseTypeShow(JsonElement r)
    {
        ObjectTypeDefinition? type = null;
        if (ObjectJsonRead.Object(r, "type") is { } t) type = ParseTypeDefinition(t);
        ObjectFormView? form = null;
        if (ObjectJsonRead.Object(r, "form") is { } f) form = ParseForm(f);
        var versions = new List<ObjectTypeVersionRef>();
        foreach (var v in ObjectJsonRead.Arr(r, "versions"))
        {
            if (v.ValueKind != JsonValueKind.Object) continue;
            versions.Add(new ObjectTypeVersionRef
            {
                Version = ObjectJsonRead.Str(v, "version"),
                TypeDigest = ObjectJsonRead.Str(v, "type_digest"),
                SchemaDigest = ObjectJsonRead.Str(v, "schema_digest"),
                Origin = ObjectJsonRead.Str(v, "origin"),
                Path = ObjectJsonRead.Str(v, "path"),
                Valid = ObjectJsonRead.Bool(v, "valid"),
            });
        }
        return new ObjectTypeShowView
        {
            Found = ObjectJsonRead.Bool(r, "found"),
            Valid = ObjectJsonRead.Bool(r, "valid"),
            Id = ObjectJsonRead.Str(r, "id"),
            Version = ObjectJsonRead.Str(r, "version"),
            ActiveVersion = ObjectJsonRead.Str(r, "active_version"),
            Origin = ObjectJsonRead.Str(r, "origin"),
            SchemaDigest = ObjectJsonRead.Str(r, "schema_digest"),
            Type = type,
            CompiledJson = ObjectJsonRead.PrettyObject(r, "compiled"),
            Form = form,
            Versions = versions,
            Issues = ParseIssues(r, "issues"),
        };
    }

    public static ObjectTypeRegisterView ParseTypeRegister(JsonElement r) => new()
    {
        Id = ObjectJsonRead.Str(r, "id"),
        Version = ObjectJsonRead.Str(r, "version"),
        Already = ObjectJsonRead.Bool(r, "already"),
        TypeDigest = ObjectJsonRead.Str(r, "type_digest"),
        SchemaDigest = ObjectJsonRead.Str(r, "schema_digest"),
        Path = ObjectJsonRead.Str(r, "path"),
    };

    public static ObjectInstanceListView ParseInstanceList(JsonElement r)
    {
        var instances = new List<ObjectInstanceRow>();
        foreach (var item in ObjectJsonRead.Arr(r, "instances"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            instances.Add(new ObjectInstanceRow
            {
                Id = ObjectJsonRead.Str(item, "id"),
                Type = ObjectJsonRead.Str(item, "type"),
                TypeVersion = ObjectJsonRead.Str(item, "type_version"),
                State = ObjectJsonRead.Str(item, "state"),
                InstanceDigest = ObjectJsonRead.Str(item, "instance_digest"),
                Path = ObjectJsonRead.Str(item, "path"),
            });
        }
        return new ObjectInstanceListView { Instances = instances };
    }

    public static ObjectInstanceValidateView ParseInstanceValidate(JsonElement r) => new()
    {
        Valid = ObjectJsonRead.Bool(r, "valid"),
        TypeId = ObjectJsonRead.Str(r, "type_id"),
        TypeVersion = ObjectJsonRead.Str(r, "type_version"),
        SchemaDigest = ObjectJsonRead.Str(r, "schema_digest"),
        InstanceDigest = ObjectJsonRead.Str(r, "instance_digest"),
        Defaulted = ParseStringArray(r, "defaulted"),
        Issues = ParseIssues(r, "issues"),
    };

    public static ObjectInstanceSaveView ParseInstanceSave(JsonElement r) => new()
    {
        Id = ObjectJsonRead.Str(r, "id"),
        Type = ObjectJsonRead.Str(r, "type"),
        Version = ObjectJsonRead.Str(r, "version"),
        Already = ObjectJsonRead.Bool(r, "already"),
        InstanceDigest = ObjectJsonRead.Str(r, "instance_digest"),
        Defaulted = ParseStringArray(r, "defaulted"),
        Path = ObjectJsonRead.Str(r, "path"),
    };

    public static ObjectInstanceShowView ParseInstanceShow(JsonElement r)
    {
        ObjectInstanceRecord? instance = null;
        if (ObjectJsonRead.Object(r, "instance") is { } inst)
        {
            var fields = new ObjectFieldValues();
            if (ObjectJsonRead.Object(inst, "fields") is { } fv)
                foreach (var property in fv.EnumerateObject()) fields.Set(property.Name, ObjectValue.From(property.Value));
            instance = new ObjectInstanceRecord
            {
                Id = ObjectJsonRead.Str(inst, "id"),
                Type = ObjectJsonRead.Str(inst, "type"),
                TypeVersion = ObjectJsonRead.Str(inst, "type_version"),
                InstanceDigest = ObjectJsonRead.Str(inst, "instance_digest"),
                Fields = fields,
                RawJson = inst.GetRawText(),
            };
        }
        return new ObjectInstanceShowView
        {
            Found = ObjectJsonRead.Bool(r, "found"),
            Valid = ObjectJsonRead.Bool(r, "valid"),
            Stale = ObjectJsonRead.Bool(r, "stale"),
            ActiveVersion = ObjectJsonRead.Str(r, "active_version"),
            Instance = instance,
            Issues = ParseIssues(r, "issues"),
            Defaulted = ParseStringArray(r, "defaulted"),
        };
    }

    public static ObjectRevalidateView ParseRevalidate(JsonElement r)
    {
        var results = new List<ObjectRevalidateRow>();
        foreach (var item in ObjectJsonRead.Arr(r, "results"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            results.Add(new ObjectRevalidateRow
            {
                Id = ObjectJsonRead.Str(item, "id"),
                Type = ObjectJsonRead.Str(item, "type"),
                TypeVersion = ObjectJsonRead.Str(item, "type_version"),
                State = ObjectJsonRead.Str(item, "state"),
                LatestValid = ObjectJsonRead.Bool(item, "latest_valid"),
                LatestIssues = ParseIssues(item, "latest_issues"),
            });
        }
        var invalidFiles = new List<ObjectInvalidFile>();
        foreach (var inv in ObjectJsonRead.Arr(r, "invalid_files"))
            if (inv.ValueKind == JsonValueKind.Object)
                invalidFiles.Add(new ObjectInvalidFile(ObjectJsonRead.Str(inv, "path"), ObjectJsonRead.Str(inv, "code"), ObjectJsonRead.Str(inv, "message")));
        return new ObjectRevalidateView
        {
            Count = ObjectJsonRead.Int(r, "count"),
            Valid = ObjectJsonRead.Int(r, "valid"),
            Stale = ObjectJsonRead.Int(r, "stale"),
            Invalid = ObjectJsonRead.Int(r, "invalid"),
            MissingType = ObjectJsonRead.Int(r, "missing_type"),
            Results = results,
            InvalidFiles = invalidFiles,
        };
    }

    public static ObjectExportView ParseExport(JsonElement r) => new()
    {
        Id = ObjectJsonRead.Str(r, "id"),
        Out = ObjectJsonRead.Str(r, "out"),
        SchemaValid = ObjectJsonRead.Bool(r, "schema_valid"),
        TypeDigest = ObjectJsonRead.Str(r, "type_digest"),
        SchemaDigest = ObjectJsonRead.Str(r, "schema_digest"),
        InstanceDigest = ObjectJsonRead.Str(r, "instance_digest"),
    };

    public static ObjectExportVerifyView ParseExportVerify(JsonElement r) => new()
    {
        Valid = ObjectJsonRead.Bool(r, "valid"),
        TypeId = ObjectJsonRead.Str(r, "type_id"),
        TypeVersion = ObjectJsonRead.Str(r, "type_version"),
        SchemaDigest = ObjectJsonRead.Str(r, "schema_digest"),
        InstanceDigest = ObjectJsonRead.Str(r, "instance_digest"),
        Issues = ParseIssues(r, "issues"),
    };

    public static ObjectDeleteView ParseDelete(JsonElement r) => new()
    {
        Id = ObjectJsonRead.Str(r, "id"),
        Path = ObjectJsonRead.Str(r, "path"),
    };

    public static ObjectSearchView ParseSearch(JsonElement r)
    {
        var hits = new List<ObjectSearchHit>();
        foreach (var item in ObjectJsonRead.Arr(r, "hits"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            hits.Add(new ObjectSearchHit
            {
                Type = ObjectJsonRead.Str(item, "type"),
                TypeKnown = ObjectJsonRead.Bool(item, "type_known"),
                Id = ObjectJsonRead.Str(item, "id"),
                Score = ObjectJsonRead.Long(item, "score"),
                MatchedFields = ParseStringArray(item, "matched_fields"),
                Path = ObjectJsonRead.Str(item, "path"),
                Snippet = ObjectJsonRead.Str(item, "snippet"),
            });
        }
        return new ObjectSearchView
        {
            Hits = hits,
            Total = ObjectJsonRead.Int(r, "total"),
            Count = ObjectJsonRead.Int(r, "count"),
        };
    }
}
