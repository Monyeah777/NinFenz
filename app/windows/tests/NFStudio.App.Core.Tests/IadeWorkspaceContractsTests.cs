using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>
/// branch-80: IadeWorkspaceService is an orchestration-only bridge: every method stamps the
/// shared data-plane envelope (home + created_at) and forwards the rest to the iade-* core op.
/// Asserted over the managed CoreClient seam, including the Restore consent gate.
/// </summary>
internal static class IadeWorkspaceContractsTests
{
    public static void Run(Action<bool, string> check)
    {
        const string p = "branch80.iadeworkspace.";
        try
        {
            using var probe = new CoreWrapperProbe();
            var home = CoreTestSupport.NewHome("b80-iadeworkspace");
            try
            {
                var svc = new IadeWorkspaceService(probe.Client, home);
                void Envelope(string label)
                {
                    check(probe.Last.In["home"]?.GetValue<string>() == home
                        && DateTimeOffset.TryParse(probe.Last.In["created_at"]?.GetValue<string>(), out _), p + label + " envelope");
                }

                var r = svc.ImportFile("f.txt");
                check(r.Ok && probe.Last.Op == "iade-import-file" && probe.Last.In["path"]?.GetValue<string>() == "f.txt"
                    && !probe.Last.In.ContainsKey("name"), p + "import file without name");
                Envelope("import file");
                r = svc.ImportFile("f.txt", "   ");
                check(!probe.Last.In.ContainsKey("name"), p + "import file blank name omitted");
                r = svc.ImportFile("f.txt", "named.txt");
                check(probe.Last.In["name"]?.GetValue<string>() == "named.txt", p + "import file with name");
                r = svc.ImportFolder("dirA");
                check(r.Ok && probe.Last.Op == "iade-import-folder" && probe.Last.In["dir"]?.GetValue<string>() == "dirA"
                    && probe.Last.In["recursive"]?.GetValue<bool>() == false, p + "import folder default");
                Envelope("import folder");
                r = svc.ImportFolder("dirB", true);
                check(probe.Last.In["recursive"]?.GetValue<bool>() == true, p + "import folder recursive");
                r = svc.ImportText("n.md", "body");
                check(r.Ok && probe.Last.Op == "iade-import-text" && probe.Last.In["name"]?.GetValue<string>() == "n.md"
                    && probe.Last.In["text"]?.GetValue<string>() == "body", p + "import text");
                Envelope("import text");
                r = svc.Repair();
                check(r.Ok && probe.Last.Op == "iade-repair" && probe.Last.In.Count == 2, p + "repair");
                Envelope("repair");
                r = svc.Stats();
                check(r.Ok && probe.Last.Op == "iade-stats" && probe.Last.In.Count == 2, p + "stats");
                r = svc.List();
                check(r.Ok && probe.Last.Op == "iade-list" && probe.Last.In.Count == 2, p + "list");
                r = svc.Open("d1");
                check(r.Ok && probe.Last.Op == "iade-open" && probe.Last.In["document_id"]?.GetValue<string>() == "d1", p + "open");
                Envelope("open");
                r = svc.Annotate("d1", "b1", "evidence text");
                check(r.Ok && probe.Last.Op == "iade-annotate" && probe.Last.In["kind"]?.GetValue<string>() == "evidence"
                    && probe.Last.In["block_id"]?.GetValue<string>() == "b1", p + "annotate default kind");
                r = svc.Annotate("d1", "b1", "note text", "note");
                check(probe.Last.In["kind"]?.GetValue<string>() == "note" && probe.Last.In["text"]?.GetValue<string>() == "note text", p + "annotate explicit kind");
                r = svc.UpdateBlock("d1", "b1", "new text");
                check(r.Ok && probe.Last.Op == "iade-update-block" && probe.Last.In["text"]?.GetValue<string>() == "new text", p + "update block");
                r = svc.Backup("out/bk.zip");
                check(r.Ok && probe.Last.Op == "iade-backup" && probe.Last.In["out_path"]?.GetValue<string>() == "out/bk.zip", p + "backup");
                r = svc.ImportCcosResult("result.json");
                check(r.Ok && probe.Last.Op == "iade-ccos-import-result" && probe.Last.In["path"]?.GetValue<string>() == "result.json", p + "import ccos result");
                r = svc.VerifyCatalog("catalog.json");
                check(r.Ok && probe.Last.Op == "iade-catalog-verify" && probe.Last.In["catalog_path"]?.GetValue<string>() == "catalog.json", p + "verify catalog");
                r = svc.ExportCatalog("catalog-out.json");
                check(r.Ok && probe.Last.Op == "iade-catalog-export" && probe.Last.In["out_path"]?.GetValue<string>() == "catalog-out.json", p + "export catalog");

                r = svc.CreateCcosTask("d1", "outA");
                check(r.Ok && probe.Last.Op == "iade-ccos-task" && probe.Last.In["document_id"]?.GetValue<string>() == "d1"
                    && probe.Last.In["out_dir"]?.GetValue<string>() == "outA" && !probe.Last.In.ContainsKey("block_ids"), p + "ccos task no block ids");
                Envelope("ccos task");
                r = svc.CreateCcosTask("d1", "outA", Array.Empty<string>());
                check(!probe.Last.In.ContainsKey("block_ids"), p + "ccos task empty block ids omitted");
                r = svc.CreateCcosTask("d1", "outA", new[] { "   ", "", "\t" });
                check(!probe.Last.In.ContainsKey("block_ids"), p + "ccos task whitespace block ids filtered out");
                r = svc.CreateCcosTask("d1", "outA", new[] { " b1 ", "b2" });
                check(probe.Last.In["block_ids"] is JsonArray { Count: 2 } ccosIds && ccosIds[1]?.GetValue<string>() == "b2", p + "ccos task keeps non-blank block ids");

                r = svc.CreateAsset("d1", "outA");
                check(r.Ok && probe.Last.Op == "iade-asset-create" && !probe.Last.In.ContainsKey("block_ids"), p + "asset create no block ids");
                Envelope("asset create");
                r = svc.CreateAsset("d1", "outA", Array.Empty<string>());
                check(!probe.Last.In.ContainsKey("block_ids"), p + "asset create empty block ids omitted");
                r = svc.CreateAsset("d1", "outA", new[] { "   ", "" });
                check(!probe.Last.In.ContainsKey("block_ids"), p + "asset create whitespace block ids filtered out");
                r = svc.CreateAsset("d1", "outA", new[] { " b1 ", "b2" });
                check(probe.Last.In["block_ids"] is JsonArray { Count: 2 } assetIds && assetIds[1]?.GetValue<string>() == "b2", p + "asset create keeps non-blank block ids");

                r = svc.VerifyAsset("manifest.json");
                check(r.Ok && probe.Last.Op == "iade-asset-verify" && probe.Last.In["manifest_path"]?.GetValue<string>() == "manifest.json", p + "verify asset");
                r = svc.ExportAnnotations("notes.json");
                check(r.Ok && probe.Last.Op == "iade-export-annotations" && probe.Last.In["out_path"]?.GetValue<string>() == "notes.json"
                    && !probe.Last.In.ContainsKey("document_id"), p + "export annotations all docs");
                r = svc.ExportAnnotations("notes.json", "   ");
                check(!probe.Last.In.ContainsKey("document_id"), p + "export annotations blank doc omitted");
                r = svc.ExportAnnotations("notes.json", " d1 ");
                check(probe.Last.In["document_id"]?.GetValue<string>() == " d1 ", p + "export annotations doc passthrough");
                r = svc.CreateReceipt("digest", "export", "human:tester");
                check(r.Ok && probe.Last.Op == "iade-receipt-create" && probe.Last.In["subject_digest"]?.GetValue<string>() == "digest"
                    && probe.Last.In["operation"]?.GetValue<string>() == "export" && probe.Last.In["actor"]?.GetValue<string>() == "human:tester", p + "create receipt");
                var receipt = new JsonObject { ["id"] = "rc1" };
                r = svc.VerifyReceipt(receipt);
                check(r.Ok && probe.Last.Op == "iade-receipt-verify" && probe.Last.In["receipt"]?["id"]?.GetValue<string>() == "rc1", p + "verify receipt");
                r = svc.ExportSync("sync-out");
                check(r.Ok && probe.Last.Op == "iade-sync-export" && probe.Last.In["out_path"]?.GetValue<string>() == "sync-out", p + "export sync");
                r = svc.ImportSync("sync-in");
                check(r.Ok && probe.Last.Op == "iade-sync-import" && probe.Last.In["path"]?.GetValue<string>() == "sync-in"
                    && probe.Last.In["conflict"]?.GetValue<string>() == "skip", p + "import sync default conflict");
                r = svc.ImportSync("sync-in", "overwrite");
                check(probe.Last.In["conflict"]?.GetValue<string>() == "overwrite", p + "import sync explicit conflict");

                var beforeRestore = probe.Count;
                r = svc.Restore("archive.zip", false);
                check(!r.Ok && r.Exit == 2 && r.Error?.Code == "NF-E-CONSENT" && probe.Count == beforeRestore,
                    p + "restore without consent is refused before core");
                r = svc.Restore("archive.zip", true);
                check(r.Ok && probe.Last.Op == "iade-restore" && probe.Last.In["archive"]?.GetValue<string>() == "archive.zip"
                    && probe.Last.In["confirm"]?.GetValue<bool>() == true, p + "restore with consent calls core");
                Envelope("restore");

                r = svc.ReviewAnnotation("an1", "accept");
                check(r.Ok && probe.Last.Op == "iade-review-annotation" && probe.Last.In["id"]?.GetValue<string>() == "an1"
                    && probe.Last.In["decision"]?.GetValue<string>() == "accept", p + "review annotation");
                r = svc.Annotations("d1");
                check(r.Ok && probe.Last.Op == "iade-annotations" && probe.Last.In["document_id"]?.GetValue<string>() == "d1", p + "annotations");
                r = svc.UpdateAnnotation("an1", "text");
                check(r.Ok && probe.Last.Op == "iade-update-annotation" && probe.Last.In["kind"]?.GetValue<string>() == "evidence", p + "update annotation default kind");
                r = svc.UpdateAnnotation("an1", "text", "note");
                check(probe.Last.In["kind"]?.GetValue<string>() == "note", p + "update annotation explicit kind");
                r = svc.DeleteDocument("d1");
                check(r.Ok && probe.Last.Op == "iade-delete-document" && probe.Last.In["document_id"]?.GetValue<string>() == "d1", p + "delete document");
                r = svc.RenameDocument("d1", "new name");
                check(r.Ok && probe.Last.Op == "iade-rename-document" && probe.Last.In["name"]?.GetValue<string>() == "new name", p + "rename document");
                r = svc.DeleteAnnotation("an1");
                check(r.Ok && probe.Last.Op == "iade-delete-annotation" && probe.Last.In["id"]?.GetValue<string>() == "an1", p + "delete annotation");

                r = svc.ClaimCreate("d1", "b1", "claim");
                check(r.Ok && probe.Last.Op == "iade-claim-create" && !probe.Last.In.ContainsKey("evidence_refs"), p + "claim create without evidence refs");
                r = svc.ClaimCreate("d1", "b1", "claim", Array.Empty<string>());
                check(probe.Last.In["evidence_refs"] is JsonArray { Count: 0 }, p + "claim create empty evidence refs kept");
                r = svc.ClaimCreate("d1", "b1", "claim", new[] { "ref1", "ref2" });
                check(probe.Last.In["evidence_refs"] is JsonArray { Count: 2 } evidenceRefs && evidenceRefs[0]?.GetValue<string>() == "ref1", p + "claim create evidence refs");
                r = svc.ClaimList();
                check(r.Ok && probe.Last.Op == "iade-claim-list" && !probe.Last.In.ContainsKey("document_id"), p + "claim list all");
                r = svc.ClaimList("   ");
                check(!probe.Last.In.ContainsKey("document_id"), p + "claim list blank omitted");
                r = svc.ClaimList("d1");
                check(probe.Last.In["document_id"]?.GetValue<string>() == "d1", p + "claim list by doc");
                r = svc.ClaimUpdate("cl1");
                check(r.Ok && probe.Last.Op == "iade-claim-update" && probe.Last.In["id"]?.GetValue<string>() == "cl1"
                    && !probe.Last.In.ContainsKey("status") && !probe.Last.In.ContainsKey("text"), p + "claim update defaults");
                r = svc.ClaimUpdate("cl1", "   ", "   ");
                check(!probe.Last.In.ContainsKey("status") && !probe.Last.In.ContainsKey("text"), p + "claim update blanks omitted");
                r = svc.ClaimUpdate("cl1", "accepted", "new claim");
                check(probe.Last.In["status"]?.GetValue<string>() == "accepted" && probe.Last.In["text"]?.GetValue<string>() == "new claim", p + "claim update fields");

                r = svc.WorkbenchGraph();
                check(r.Ok && probe.Last.Op == "iade-workbench-graph" && probe.Last.In["include_evidence"]?.GetValue<bool>() == false
                    && probe.Last.In["granularity"]?.GetValue<string>() == "all"
                    && !probe.Last.In.ContainsKey("modules") && !probe.Last.In.ContainsKey("artifacts"), p + "graph defaults");
                Envelope("graph");
                r = svc.WorkbenchGraph(new[] { new JsonObject { ["id"] = "m1" } }, true,
                    new[] { new JsonObject { ["id"] = "a1" } }, "module");
                check(probe.Last.In["include_evidence"]?.GetValue<bool>() == true && probe.Last.In["granularity"]?.GetValue<string>() == "module"
                    && probe.Last.In["modules"] is JsonArray { Count: 1 } modules && modules[0]?["id"]?.GetValue<string>() == "m1"
                    && probe.Last.In["artifacts"] is JsonArray { Count: 1 } artifacts && artifacts[0]?["id"]?.GetValue<string>() == "a1", p + "graph modules and artifacts");
                r = svc.WorkbenchGraph(Array.Empty<JsonObject>(), false, Array.Empty<JsonObject>());
                check(probe.Last.In["modules"] is JsonArray { Count: 0 } && probe.Last.In["artifacts"] is JsonArray { Count: 0 }, p + "graph empty arrays kept");

                r = svc.Search("q");
                check(r.Ok && probe.Last.Op == "iade-search" && probe.Last.In["query"]?.GetValue<string>() == "q"
                    && probe.Last.In["limit"]?.GetValue<int>() == 200 && probe.Last.In["offset"]?.GetValue<int>() == 0
                    && probe.Last.In["field"]?.GetValue<string>() == "all" && probe.Last.In["sort"]?.GetValue<string>() == "default", p + "search defaults");
                Envelope("search");
                r = svc.Search("needle", 5, 3, "title", "newest");
                check(probe.Last.In["query"]?.GetValue<string>() == "needle" && probe.Last.In["limit"]?.GetValue<int>() == 5
                    && probe.Last.In["offset"]?.GetValue<int>() == 3 && probe.Last.In["field"]?.GetValue<string>() == "title"
                    && probe.Last.In["sort"]?.GetValue<string>() == "newest", p + "search explicit paging");

                probe.Fail = true;
                var failed = svc.ImportText("a", "b");
                check(!failed.Ok && failed.Exit == 1 && failed.Error?.Code == "NF-PROBE-001", p + "error envelope propagates");
                probe.Fail = false;
            }
            finally { CoreTestSupport.TryDelete(home); }
        }
        catch (Exception ex) { check(false, p + "crashed: " + ex.Message); }
    }
}