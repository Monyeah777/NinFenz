using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

/// <summary>IADE 共享数据面（iade-*）：只编排 core op，不复制语义。</summary>
public sealed class IadeWorkspaceService
{
    private readonly NFStudio.CoreClient.CoreClient _core;
    private readonly string _home;

    public IadeWorkspaceService(NFStudio.CoreClient.CoreClient core, string home)
    {
        _core = core;
        _home = home;
    }

    private static string At() => DateTimeOffset.UtcNow.ToString("O");

    private CoreResponse Call(string op, JsonObject args)
    {
        args["home"] = _home;
        if (!args.ContainsKey("created_at")) args["created_at"] = At();
        return _core.Call(op, args);
    }

    public CoreResponse ImportFile(string path, string? name = null)
    {
        var args = new JsonObject { ["path"] = path };
        if (!string.IsNullOrWhiteSpace(name)) args["name"] = name;
        return Call("iade-import-file", args);
    }

    public CoreResponse ImportFolder(string dir, bool recursive = false)
        => Call("iade-import-folder", new JsonObject { ["dir"] = dir, ["recursive"] = recursive });

    public CoreResponse ImportText(string name, string text)
        => Call("iade-import-text", new JsonObject { ["name"] = name, ["text"] = text });

    public CoreResponse Repair() => Call("iade-repair", new JsonObject());

    public CoreResponse Stats() => Call("iade-stats", new JsonObject());

    public CoreResponse List() => Call("iade-list", new JsonObject());

    public CoreResponse Open(string documentId)
        => Call("iade-open", new JsonObject { ["document_id"] = documentId });

    public CoreResponse Annotate(string documentId, string blockId, string text, string kind = "evidence")
        => Call("iade-annotate", new JsonObject
        {
            ["document_id"] = documentId,
            ["block_id"] = blockId,
            ["text"] = text,
            ["kind"] = kind
        });

    public CoreResponse UpdateBlock(string documentId, string blockId, string text)
        => Call("iade-update-block", new JsonObject
        {
            ["document_id"] = documentId,
            ["block_id"] = blockId,
            ["text"] = text
        });

    public CoreResponse Backup(string outPath)
        => Call("iade-backup", new JsonObject { ["out_path"] = outPath });

    public CoreResponse ImportCcosResult(string path)
        => Call("iade-ccos-import-result", new JsonObject { ["path"] = path });

    public CoreResponse VerifyCatalog(string catalogPath)
        => Call("iade-catalog-verify", new JsonObject { ["catalog_path"] = catalogPath });

    public CoreResponse ExportCatalog(string outPath)
        => Call("iade-catalog-export", new JsonObject { ["out_path"] = outPath });

    public CoreResponse CreateCcosTask(string documentId, string outDir, IEnumerable<string>? blockIds = null)
    {
        var args = new JsonObject { ["document_id"] = documentId, ["out_dir"] = outDir };
        if (blockIds is not null)
        {
            var ids = blockIds.Where(id => !string.IsNullOrWhiteSpace(id)).ToArray();
            if (ids.Length > 0)
            {
                var arr = new JsonArray();
                foreach (var id in ids) arr.Add(id);
                args["block_ids"] = arr;
            }
        }
        return Call("iade-ccos-task", args);
    }

    public CoreResponse CreateAsset(string documentId, string outDir, IEnumerable<string>? blockIds = null)
    {
        var args = new JsonObject { ["document_id"] = documentId, ["out_dir"] = outDir };
        if (blockIds is not null)
        {
            var ids = blockIds.Where(id => !string.IsNullOrWhiteSpace(id)).ToArray();
            if (ids.Length > 0)
            {
                var arr = new JsonArray();
                foreach (var id in ids) arr.Add(id);
                args["block_ids"] = arr;
            }
        }
        return Call("iade-asset-create", args);
    }

    public CoreResponse VerifyAsset(string manifestPath)
        => Call("iade-asset-verify", new JsonObject { ["manifest_path"] = manifestPath });

    public CoreResponse ExportAnnotations(string outPath, string? documentId = null)
    {
        var args = new JsonObject { ["out_path"] = outPath };
        if (!string.IsNullOrWhiteSpace(documentId)) args["document_id"] = documentId;
        return Call("iade-export-annotations", args);
    }

    public CoreResponse CreateReceipt(string subjectDigest, string operation, string actor)
        => Call("iade-receipt-create", new JsonObject
        {
            ["subject_digest"] = subjectDigest,
            ["operation"] = operation,
            ["actor"] = actor
        });

    public CoreResponse VerifyReceipt(JsonObject receipt)
        => Call("iade-receipt-verify", new JsonObject { ["receipt"] = receipt.DeepClone() });

    public CoreResponse ExportSync(string outPath)
        => Call("iade-sync-export", new JsonObject { ["out_path"] = outPath });

    public CoreResponse ImportSync(string path, string conflict = "skip")
        => Call("iade-sync-import", new JsonObject { ["path"] = path, ["conflict"] = conflict });

    public CoreResponse Restore(string archive)
        => Call("iade-restore", new JsonObject { ["archive"] = archive, ["confirm"] = true });

    public CoreResponse ReviewAnnotation(string id, string decision)
        => Call("iade-review-annotation", new JsonObject { ["id"] = id, ["decision"] = decision });

    public CoreResponse Annotations(string documentId)
        => Call("iade-annotations", new JsonObject { ["document_id"] = documentId });

    public CoreResponse UpdateAnnotation(string id, string text, string kind = "evidence")
        => Call("iade-update-annotation", new JsonObject { ["id"] = id, ["text"] = text, ["kind"] = kind });

    public CoreResponse DeleteDocument(string documentId)
        => Call("iade-delete-document", new JsonObject { ["document_id"] = documentId });

    public CoreResponse RenameDocument(string documentId, string name)
        => Call("iade-rename-document", new JsonObject { ["document_id"] = documentId, ["name"] = name });

    public CoreResponse DeleteAnnotation(string id)
        => Call("iade-delete-annotation", new JsonObject { ["id"] = id });

    public CoreResponse ClaimCreate(string documentId, string blockId, string text, IEnumerable<string>? evidenceRefs = null)
    {
        var args = new JsonObject { ["document_id"] = documentId, ["block_id"] = blockId, ["text"] = text };
        if (evidenceRefs is not null)
        {
            var arr = new JsonArray();
            foreach (var r in evidenceRefs) arr.Add(r);
            args["evidence_refs"] = arr;
        }
        return Call("iade-claim-create", args);
    }

    public CoreResponse ClaimList(string? documentId = null)
    {
        var args = new JsonObject();
        if (!string.IsNullOrWhiteSpace(documentId)) args["document_id"] = documentId;
        return Call("iade-claim-list", args);
    }

    public CoreResponse ClaimUpdate(string id, string? status = null, string? text = null)
    {
        var args = new JsonObject { ["id"] = id };
        if (!string.IsNullOrWhiteSpace(status)) args["status"] = status;
        if (!string.IsNullOrWhiteSpace(text)) args["text"] = text;
        return Call("iade-claim-update", args);
    }

    public CoreResponse WorkbenchGraph(IEnumerable<JsonObject>? modules = null, bool includeEvidence = false, IEnumerable<JsonObject>? artifacts = null, string granularity = "all")
    {
        var args = new JsonObject { ["include_evidence"] = includeEvidence, ["granularity"] = granularity };
        if (modules is not null)
        {
            var arr = new JsonArray();
            foreach (var module in modules) arr.Add(module.DeepClone());
            args["modules"] = arr;
        }
        if (artifacts is not null)
        {
            var arr = new JsonArray();
            foreach (var artifact in artifacts) arr.Add(artifact.DeepClone());
            args["artifacts"] = arr;
        }
        return Call("iade-workbench-graph", args);
    }

    public CoreResponse Search(string query, int limit = 200, int offset = 0, string field = "all", string sort = "default")
        => Call("iade-search", new JsonObject { ["query"] = query, ["limit"] = limit, ["offset"] = offset, ["field"] = field, ["sort"] = sort });
}
