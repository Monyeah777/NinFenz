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
        return Call(CoreOps.op_iade_import_file, args);
    }

    public CoreResponse ImportFolder(string dir, bool recursive = false)
        => Call(CoreOps.op_iade_import_folder, new JsonObject { ["dir"] = dir, ["recursive"] = recursive });

    public CoreResponse ImportText(string name, string text)
        => Call(CoreOps.op_iade_import_text, new JsonObject { ["name"] = name, ["text"] = text });

    public CoreResponse Repair() => Call(CoreOps.op_iade_repair, new JsonObject());

    public CoreResponse Stats() => Call(CoreOps.op_iade_stats, new JsonObject());

    public CoreResponse List() => Call(CoreOps.op_iade_list, new JsonObject());

    public CoreResponse Open(string documentId)
        => Call(CoreOps.op_iade_open, new JsonObject { ["document_id"] = documentId });

    public CoreResponse Annotate(string documentId, string blockId, string text, string kind = "evidence")
        => Call(CoreOps.op_iade_annotate, new JsonObject
        {
            ["document_id"] = documentId,
            ["block_id"] = blockId,
            ["text"] = text,
            ["kind"] = kind
        });

    public CoreResponse UpdateBlock(string documentId, string blockId, string text)
        => Call(CoreOps.op_iade_update_block, new JsonObject
        {
            ["document_id"] = documentId,
            ["block_id"] = blockId,
            ["text"] = text
        });

    public CoreResponse Backup(string outPath)
        => Call(CoreOps.op_iade_backup, new JsonObject { ["out_path"] = outPath });

    public CoreResponse ImportCcosResult(string path)
        => Call(CoreOps.op_iade_ccos_import_result, new JsonObject { ["path"] = path });

    public CoreResponse VerifyCatalog(string catalogPath)
        => Call(CoreOps.op_iade_catalog_verify, new JsonObject { ["catalog_path"] = catalogPath });

    public CoreResponse ExportCatalog(string outPath)
        => Call(CoreOps.op_iade_catalog_export, new JsonObject { ["out_path"] = outPath });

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
        return Call(CoreOps.op_iade_ccos_task, args);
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
        return Call(CoreOps.op_iade_asset_create, args);
    }

    public CoreResponse VerifyAsset(string manifestPath)
        => Call(CoreOps.op_iade_asset_verify, new JsonObject { ["manifest_path"] = manifestPath });

    public CoreResponse ExportAnnotations(string outPath, string? documentId = null)
    {
        var args = new JsonObject { ["out_path"] = outPath };
        if (!string.IsNullOrWhiteSpace(documentId)) args["document_id"] = documentId;
        return Call(CoreOps.op_iade_export_annotations, args);
    }

    public CoreResponse CreateReceipt(string subjectDigest, string operation, string actor)
        => Call(CoreOps.op_iade_receipt_create, new JsonObject
        {
            ["subject_digest"] = subjectDigest,
            ["operation"] = operation,
            ["actor"] = actor
        });

    public CoreResponse VerifyReceipt(JsonObject receipt)
        => Call(CoreOps.op_iade_receipt_verify, new JsonObject { ["receipt"] = receipt.DeepClone() });

    public CoreResponse ExportSync(string outPath)
        => Call(CoreOps.op_iade_sync_export, new JsonObject { ["out_path"] = outPath });

    public CoreResponse ImportSync(string path, string conflict = "skip")
        => Call(CoreOps.op_iade_sync_import, new JsonObject { ["path"] = path, ["conflict"] = conflict });

    // SR-06：confirm 由调用方（页面对话框确认后）显式传入，不在 service 写死 true。
    public CoreResponse Restore(string archive, bool confirmed = false)
        => confirmed
            ? Call(CoreOps.op_iade_restore, new JsonObject { ["archive"] = archive, ["confirm"] = true })
            : new CoreResponse(false, 2, null, new CoreError("NF-E-CONSENT", CoreUxText.Get("UxCode_CoreB_IadeWorkspace_001"), CoreUxText.Get("UxCode_CoreB_IadeWorkspace_002"), 2));

    public CoreResponse ReviewAnnotation(string id, string decision)
        => Call(CoreOps.op_iade_review_annotation, new JsonObject { ["id"] = id, ["decision"] = decision });

    public CoreResponse Annotations(string documentId)
        => Call(CoreOps.op_iade_annotations, new JsonObject { ["document_id"] = documentId });

    public CoreResponse UpdateAnnotation(string id, string text, string kind = "evidence")
        => Call(CoreOps.op_iade_update_annotation, new JsonObject { ["id"] = id, ["text"] = text, ["kind"] = kind });

    public CoreResponse DeleteDocument(string documentId)
        => Call(CoreOps.op_iade_delete_document, new JsonObject { ["document_id"] = documentId });

    public CoreResponse RenameDocument(string documentId, string name)
        => Call(CoreOps.op_iade_rename_document, new JsonObject { ["document_id"] = documentId, ["name"] = name });

    public CoreResponse DeleteAnnotation(string id)
        => Call(CoreOps.op_iade_delete_annotation, new JsonObject { ["id"] = id });

    public CoreResponse ClaimCreate(string documentId, string blockId, string text, IEnumerable<string>? evidenceRefs = null)
    {
        var args = new JsonObject { ["document_id"] = documentId, ["block_id"] = blockId, ["text"] = text };
        if (evidenceRefs is not null)
        {
            var arr = new JsonArray();
            foreach (var r in evidenceRefs) arr.Add(r);
            args["evidence_refs"] = arr;
        }
        return Call(CoreOps.op_iade_claim_create, args);
    }

    public CoreResponse ClaimList(string? documentId = null)
    {
        var args = new JsonObject();
        if (!string.IsNullOrWhiteSpace(documentId)) args["document_id"] = documentId;
        return Call(CoreOps.op_iade_claim_list, args);
    }

    public CoreResponse ClaimUpdate(string id, string? status = null, string? text = null)
    {
        var args = new JsonObject { ["id"] = id };
        if (!string.IsNullOrWhiteSpace(status)) args["status"] = status;
        if (!string.IsNullOrWhiteSpace(text)) args["text"] = text;
        return Call(CoreOps.op_iade_claim_update, args);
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
        return Call(CoreOps.op_iade_workbench_graph, args);
    }

    public CoreResponse Search(string query, int limit = 200, int offset = 0, string field = "all", string sort = "default")
        => Call(CoreOps.op_iade_search, new JsonObject { ["query"] = query, ["limit"] = limit, ["offset"] = offset, ["field"] = field, ["sort"] = sort });
}
