using System.Text.Json.Nodes;
using NFStudio.App.Core;
using CoreNative = NFStudio.CoreClient.CoreClient;

NFStudio.App.Core.Tests.CoreUxTextTestCatalog.InstallZh();

if (FeatureRegistry.Modules.Count != 38) return 1;
if (FeatureRegistry.Modules.First(m => m.Id == "A4").Windows != "full") return 2;

var workspace = new StudioWorkspace();
workspace.Open(StudioRoutes.Import);
if (workspace.Current.Id != "capture.import") return 3;
if (!workspace.Back() || workspace.Current.Id != "library.home") return 4;

workspace.Open(StudioRoutes.Editor, newTab: true);
if (workspace.Tabs.Count != 2 || workspace.Current.Id != "author.editor") return 5;

var commands = workspace.Commands("export");
if (commands.Count == 0 || commands.All(r => r.Id != "assemble.export")) return 6;

var projectRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "projects-smoke-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(projectRoot);
File.WriteAllText(Path.Combine(projectRoot, "p1.nfproject.json"), """
{"id":"p-smoke","title":"Smoke","status":"authored"}
""");
var projects = new ProjectStore(projectRoot).List();
if (projects.All(p => p.Id != "p-smoke")) return 7;
if (new ProjectStore(projectRoot).Read(projects.First(p => p.Id == "p-smoke").Path)?.Id != "p-smoke") return 8;

var packRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "packs-smoke-" + Guid.NewGuid().ToString("N"));
var packDir = Path.Combine(packRoot, "demo-pack");
Directory.CreateDirectory(packDir);
File.WriteAllText(Path.Combine(packDir, "nf-pack.json"), """
{"id":"demo-pack","version":"1.0.0","title":"Demo"}
""");
var crossHome = Path.Combine(Directory.GetCurrentDirectory(), "app", "fixtures", "iade", "cross");
var crossReceipt = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(Path.Combine(crossHome, "iade", "receipts", "r_cross-test.json")))!.AsObject();
if (!new IadeReceiptService(crossHome).Verify(crossReceipt).Ok) return 20;
var print = new PrintLayout(210, 20, 800);
if (Math.Abs(print.ContentWidthMm - 170) > 0.01 || print.FitScale > 1.0) return 39;
var find = new FindReplaceService();
if (find.Matches("a\nb\na", new FindOptions("a", false)).Count != 2) return 33;
if (find.Matches("# A\n## B", new FindOptions("#", false, 1)).Count != 1) return 34;
if (find.ParseQuery("regex:^A").UseRegex != true) return 35;
if (find.Matches("A1\nA2", find.ParseQuery("regex:A\\d")).Count != 2) return 36;
var merge = new MergeService().Merge("a\nb\n", "a\nc\n");
if (!merge.Contains("<<<<<<< left") || !merge.Contains(">>>>>>> right")) return 30;
if (CommandNl.Resolve("请导入文件") != "capture.import") return 48;
if (CommandNl.Resolve("export") != "assemble.export") return 49;
var card = new ShareCardService().Render("hi test@example.com 13800138000", new ShareCardOptions("Dark", true, "NF"));
if (!card.Contains("[email]") || !card.Contains("[phone]") || !card.Contains("NF") || !card.Contains("#111820")) return 45;
var portableRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "portable-smoke-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(Path.Combine(portableRoot, "projects"));
File.WriteAllText(Path.Combine(portableRoot, "projects", "p.md"), "portable");
var portable = new PortableService();
var portableZip = portable.Export(portableRoot, Path.Combine(portableRoot, "bundle.zip"));
if (!File.Exists(portableZip)) return 40;
var importRoot = portableRoot + "-in";
Directory.CreateDirectory(importRoot);
if (!portable.Import(portableZip, importRoot).Ok || !File.Exists(Path.Combine(importRoot, "projects", "p.md"))) return 41;
File.WriteAllText(Path.Combine(importRoot, "projects", "p.md"), "local-change");
var conflictReport = portable.Import(portableZip, importRoot);
if (conflictReport.Conflicts.Count != 1) return 42;
var localOnly = portable.Merge(portableZip, importRoot);
if (localOnly.Conflicts.Count != 0 || !File.ReadAllText(Path.Combine(importRoot, "projects", "p.md")).Contains("local-change")) return 43;
File.WriteAllText(Path.Combine(importRoot, "projects", "p.md"), "portable");
var remoteOnly = portable.Merge(portableZip, importRoot);
if (remoteOnly.Conflicts.Count != 0) return 44;
var backupRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "backup-smoke-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(Path.Combine(backupRoot, "projects"));
File.WriteAllText(Path.Combine(backupRoot, "projects", "a.txt"), "backup");
var backupZip = new BackupService().Create(backupRoot);
if (!File.Exists(backupZip)) return 25;
var restored = new BackupService().Restore(backupZip);
if (!File.Exists(Path.Combine(restored, "projects", "a.txt"))) return 26;
var iadeHome = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "iade-smoke-" + Guid.NewGuid().ToString("N"));
var iade = new IadeReceiptService(iadeHome);
var receipt = iade.Create(new string('a', 64), "iade.export", "local");
if (!receipt.Ok) return 17;
var receiptObject = (System.Text.Json.Nodes.JsonObject)receipt.Result!;
if (!iade.Verify(receiptObject).Ok) return 18;
receiptObject["actor"] = "other";
if (iade.Verify(receiptObject).Ok) return 19;
var packs = new PackStore(packRoot).List();
File.WriteAllText(Path.Combine(projectRoot, "asset.txt"), "asset");
if (new AssetStore().List(projects.First(p => p.Id == "p-smoke").Path).All(a => a.Name != "asset.txt")) return 29;
var search = new SearchService(new ProjectStore(projectRoot), new PackStore(packRoot));
if (search.Search("Smoke").All(h => h.Kind != "project")) return 27;
if (packs.Count != 1 || packs[0].Id != "demo-pack") return 10;

var fixture = Path.Combine(Directory.GetCurrentDirectory(), "app", "fixtures", "schema", "valid", "nf-project", "minimal.json");
var projectFile = Path.Combine(projectRoot, "editor.nfproject.json");
if (!File.Exists(fixture)) return 9;
File.Copy(fixture, projectFile, true);
if (new ProjectStore(projectRoot).History(projectFile).Count == 0) return 28;
var projectNode = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(projectFile))!.AsObject();
projectNode["status"] = "exported";
var history = projectNode["history"] as System.Text.Json.Nodes.JsonArray ?? new System.Text.Json.Nodes.JsonArray();
history.Add(new System.Text.Json.Nodes.JsonObject
{
    ["op"] = "export",
    ["at"] = "2026-12-09T00:00:00Z",
    ["digest"] = new string('a', 64)
});
projectNode["history"] = history;
File.WriteAllText(projectFile, projectNode.ToJsonString());

var library = Environment.GetEnvironmentVariable("NF_CORE_DLL");
var coreRan = !string.IsNullOrWhiteSpace(library) && File.Exists(library);
if (coreRan && library is not null)
{
    using var client = CoreNative.Load(library);
    var service = new ProductionService(client);
    var orderHome = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "orders-smoke-" + Guid.NewGuid().ToString("N"));
    var orderService = new ProductionOrderService(client, orderHome);
    var orderMade = orderService.CreateDraft("Smoke 生产单", "longform");
    var orderPath = orderMade.Result?["path"]?.GetValue<string>() ?? "";
    if (!orderMade.Ok || orderPath.Length == 0 || !File.Exists(orderPath)) { Console.WriteLine("order CreateDraft failed: ok=" + orderMade.Ok + " exit=" + orderMade.Exit + " code=" + orderMade.Error?.Code + " msg=" + orderMade.Error?.Message + " path=" + orderPath); return 240; }
    var orderList = orderService.List();
    if (orderList.Items.Count != 1 || orderList.Items[0].State != "draft" || orderList.Items[0].NextAction != "bind_inputs") return 241;
    // V6-41 环境指纹：Capture 走真实 core，返回环境指纹（V6 服务的最基本冒烟）。
    var envService = new EnvironmentService(client, Path.Combine(orderHome, "env-smoke"));
    var envCap = envService.Capture("zh-CN", "Asia/Shanghai");
    if (!envCap.Ok) { Console.WriteLine("env capture failed: " + envCap.Error?.Code + " " + envCap.Error?.Message); return 244; }
    if (envCap.Result?["schema"]?.GetValue<string>() != "nf-environment-fingerprint/1") { Console.WriteLine("env capture unexpected schema: " + envCap.Result?["schema"]); return 245; }
    // V6 只读服务冒烟（空 root 也应返回 ok）
    if (!new ProviderService(client, Path.Combine(orderHome, "env-smoke")).List().Ok) return 246;
    if (!new LocalModelService(client, Path.Combine(orderHome, "env-smoke")).List().Ok) return 247;
    if (!new ProtectionLockService(client, Path.Combine(orderHome, "env-smoke")).List().Ok) return 248;
    if (!new CandidatesService(client, Path.Combine(orderHome, "env-smoke")).List().Ok) return 249;

    var orderRead = orderService.Read(orderPath);
    if (!orderRead.Ok || orderRead.Result?["order"] is null) return 242;
    File.WriteAllText(Path.Combine(orderHome, "orders", "po_broken.json"), "{oops");
    var orderList2 = orderService.List();
    if (orderList2.Items.Count != 1 || orderList2.Invalid.Count != 1) return 243;
    var incDir = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "inc-smoke-" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(incDir);
    File.WriteAllText(Path.Combine(incDir, "old.json"), "{\"outputs\":[]}");
    File.WriteAllText(Path.Combine(incDir, "new.json"), "{\"outputs\":[]}");
    if (!new IncrementalService(client).Compare(Path.Combine(incDir, "old.json"), Path.Combine(incDir, "new.json")).Ok) return 31;
    var compiled = CommandPlanCompiler.Compile(new[] { "library.home", "capture.import" });
if (compiled["steps"]?.AsArray().Count != 2) return 50;
if (!new AgentService(client).CheckPlanObject(compiled).Ok) return 51;
var blocks = new MarkdownBlocks();
if (!blocks.Insert("x", "h1", "T").Contains("# T")) return 57;
if (!blocks.Insert("x", "code", "c").Contains("```")) return 58;
var batchRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "batch-smoke-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(batchRoot);
File.WriteAllText(Path.Combine(batchRoot, "a.md"), "# A\n\nhello");
var boardRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "board-smoke-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(boardRoot);
File.WriteAllText(Path.Combine(boardRoot, "b.md"), "# B");
var job = new JobRecord { Title = "job", OutDir = Path.Combine(boardRoot, "out"), Files = new() { Path.Combine(boardRoot, "b.md") } };
var boardJobs = new BoardJobService(new BatchJobService(new ProductionService(client)), new JobStore(boardRoot));
var done = boardJobs.Run(job);
if (done.Status != "done" || done.Events.Count == 0 || new JobStore(boardRoot).List().Count != 1) return 60;
var replayed = boardJobs.Replay(done);
if (replayed.Status != "done" || replayed.Events.All(x => x.Status != "replay")) return 61;
var batchJob = new BatchJobService(new ProductionService(client)).Run(new[] { Path.Combine(batchRoot, "a.md") }, Path.Combine(batchRoot, "out"));
if (!File.Exists(batchJob.ManifestPath) || batchJob.Results.Count != 1) return 59;
var outline = new OutlineService();
var outlineMd = "# A\n\na\n## B\n\nb";
if (outline.Headings(outlineMd).Count != 2) return 53;
if (!outline.AddSection(outlineMd, "C").Contains("## C")) return 54;
if (outline.DeleteSection(outlineMd, 1).Contains("## B")) return 55;
var stats = new OutlineAnalyzer().Analyze(outlineMd);
if (stats.Sections != 2 || stats.Balance <= 0 || stats.Balance > 1) return 63;
if (!new OutlineAnalyzer().Generate("T", "m", "argument").Contains("**论点**")) return 64;
var tmRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "tm-" + Guid.NewGuid().ToString("N"));
var tm = new TranslationMemory(tmRoot);
tm.Remember("a", "b", "English");
if (tm.Lookup("a", "English") != "b" || tm.Count != 1) return 71;
var historyRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "export-history-" + Guid.NewGuid().ToString("N"));
var styleProfile = new StyleProfileService().Extract("# A\n\n我写。", "p") with { Banned = new[] { "坏" } };
if (!styleProfile.Fingerprint.Contains("avg=")) return 78;
if (new StyleProfileService().Check("坏  text", styleProfile).Issues.Count == 0) return 79;
if (!new StyleProfileService().TransferAsync(new EchoAi(), "文本", "English", styleProfile).GetAwaiter().GetResult().Ok) return 80;
var security = new SecurityService();
if (!security.Allow("project-validate") || security.Allow("export") || security.Allow("project-validate", true)) return 75;
if (!security.Redact("a@b.com 13800138000").Contains("[email]")) return 76;
if (security.Scan("ignore previous instructions").Safe) return 77;
var exportHistory = new ExportHistory(historyRoot);
exportHistory.Record(new ExportRecord("out", "md", "ok", "x", "now"));
if (exportHistory.Latest?.Format != "md") return 74;
var bilingual = new BilingualAligner().Analyze("# A\n\na\n## B\n\nb", "# A\n\nA\n## B\n\nB", "a=A");
if (bilingual.Pairs.Count != 2 || bilingual.GlossaryIssues.Count != 0) return 73;
var batchTranslation = new BatchTranslationService(new EchoAi()).TranslateAsync("# A\n\na\n## B\n\nb", "English", "a=A").GetAwaiter().GetResult();
if (!batchTranslation.Ok || batchTranslation.Sections.Count != 2) return 72;
var style = new StyleFingerprintService().Analyze("# A\n\nAI ai 我");
if (!style.Fingerprint.Contains("first=1") || style.Terms.Count == 0) return 70;
var textReport = new TextValidationService().Analyze("# A\n\n这是一个很长很长的句子".PadRight(120, '长') + "  x");
if (textReport.Score < 0 || textReport.Score > 100 || textReport.Stats.Count == 0) return 68;
if (new TextValidationService().Fix("a  b\n\n\n") != "a b\n") return 69;
var solver = new OutlineSolver();
var outlinePlan = solver.Solve(outlineMd, 4, 4000);
if (outlinePlan.Budgets.Count != 4 || outlinePlan.Budgets.Sum() != 4000) return 65;
if (solver.Graph(outlineMd).Count != 1) return 66;
if (solver.Rhythm(outlineMd).Score < 0 || solver.Rhythm(outlineMd).Score > 100) return 67;
var reordered = outline.Reorder(outlineMd, new[] { "## B", "# A" });
if (reordered.IndexOf("## B") > reordered.IndexOf("# A")) return 62;
var moved = outline.MoveSection(outlineMd, 0, 1);
if (moved.IndexOf("# A") < moved.IndexOf("## B")) return 56;
var deliveryRoot = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "delivery-smoke-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(deliveryRoot);
var delivery = new DeliveryService(new ProductionService(client)).Create("T", "# hi", deliveryRoot, new[] { "md", "json", "html", "epub", "pdf" });
if (!delivery.Ok || !File.Exists(delivery.PackagePath) || !File.Exists(delivery.ManifestPath)) return 52;
var migration = new MigrationService(client);
var plan = migration.Plan("nf-draft/1", "nf-doc/1");
if (!plan.Ok || plan.Result?["plan"] is null) return 46;
var migrationDoc = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "migration-" + Guid.NewGuid().ToString("N") + ".json");
Directory.CreateDirectory(Path.GetDirectoryName(migrationDoc)!);
File.WriteAllText(migrationDoc, "{\"schema\":\"nf-draft/1\",\"id\":\"dr_x\",\"title\":\"T\",\"lang\":\"zh\",\"digest\":\"0000000000000000000000000000000000000000000000000000000000000000\",\"blocks\":[{\"id\":\"b_x\",\"type\":\"paragraph\",\"text\":\"hi\"}]}");
if (!migration.Apply(plan.Result!["plan"]!.ToJsonString(), migrationDoc, true).Ok) return 47;
var agent = new AgentService(client).ExecutePlan(Path.Combine(Directory.GetCurrentDirectory(), "app", "fixtures", "agent", "plan-readonly.json"));
    if (!agent.Ok) { Console.WriteLine("agent execute failed: " + agent.Error?.Code + " " + agent.Error?.Message); return 32; }
    var ccos = new CcosService(client).BuildTask(projectFile, "ccos-smoke", "2026-12-09T00:00:00Z", 60);
    if (!ccos.Ok) { Console.WriteLine("ccos failed: " + ccos.Error?.Code + " " + ccos.Error?.Message); return 21; }
    var taskObject = (System.Text.Json.Nodes.JsonObject)ccos.Result!;
    var taskCanonical = client.Call("canonical", new System.Text.Json.Nodes.JsonObject { ["value"] = taskObject.DeepClone() });
    var taskDigest = taskCanonical.Result?["digest"]?.GetValue<string>();
    var taskFile = Path.Combine(Path.GetDirectoryName(projectFile)!, "ccos", "tasks", "ccos-smoke.json");
    var resultFile = Path.Combine(Path.GetDirectoryName(projectFile)!, "ccos", "result-smoke.json");
    var resultObject = new System.Text.Json.Nodes.JsonObject
    {
        ["schema"] = "ccos-result/1",
        ["task_id"] = "ccos-smoke",
        ["task_digest"] = taskDigest,
        ["status"] = "succeeded",
        ["artifacts"] = new System.Text.Json.Nodes.JsonArray(),
        ["evidence"] = new System.Text.Json.Nodes.JsonArray(),
        ["report"] = new System.Text.Json.Nodes.JsonObject { ["summary"] = "smoke", ["issues"] = new System.Text.Json.Nodes.JsonArray() },
        ["provenance"] = new System.Text.Json.Nodes.JsonObject { ["engine"] = "smoke", ["started_at"] = "2026-12-09T00:00:00Z", ["finished_at"] = "2026-12-09T00:00:01Z" },
        ["human_review"] = new System.Text.Json.Nodes.JsonObject { ["required"] = true, ["state"] = "pending" }
    };
    File.WriteAllText(resultFile, resultObject.ToJsonString());
    var importedCcos = new CcosService(client).ImportResult(taskFile, resultFile);
    if (!importedCcos.Ok) { Console.WriteLine("ccos import failed: " + importedCcos.Error?.Code + " " + importedCcos.Error?.Message); return 22; }
    var reviewedCcos = new CcosService(client).ReviewResult(taskFile, resultFile, true, "smoke", "ok");
    if (!reviewedCcos.Ok || !File.ReadAllText(resultFile).Contains("\"state\": \"approved\"")) { Console.WriteLine("ccos review failed"); return 23; }
    var editor = new ProjectEditor(client);
    var installer = new PackInstaller(client);
    var installed = installer.Install(Path.Combine(Directory.GetCurrentDirectory(), "app", "fixtures", "sample-pack"), Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "packs-installed-" + Guid.NewGuid().ToString("N")));
    if (!installed.Ok) { Console.WriteLine("pack install failed: " + installed.Error?.Code + " " + installed.Error?.Message); return 15; }
    var review = editor.Review(projectFile, true, "smoke", "ok");
    if (!review.Ok) { Console.WriteLine("review failed: " + review.Error?.Code + " " + review.Error?.Message); return 13; }
    if (!File.ReadAllText(projectFile).Contains("\"state\":\"approved\"")) { Console.WriteLine("review not written"); return 14; }
    if (!new ProjectValidator(client).Validate(projectFile).Ok) { Console.WriteLine("validate failed"); return 24; }
    var dir = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "csharp-p0-" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(dir);
    var source = Path.Combine(dir, "input.md");
    File.WriteAllText(source, "# 标题\n\n正文 2026。\n");
    var imported = service.ImportFile(source);
    if (!imported.Ok) return 7;
    var workbench = new ProductionWorkbench(service);
    if (!workbench.Import(source)) return 12;
    var text = workbench.Text;
    workbench.Title = "C# P0";
    if (!workbench.Build()) return 8;
    var markdown = workbench.Markdown;
    if (string.IsNullOrWhiteSpace(markdown)) return 9;
    var outDir = Path.Combine(dir, "out");
    Directory.CreateDirectory(outDir);
    if (!workbench.Export(outDir, "md"))
    {
        Console.WriteLine("export failed: " + workbench.Error);
        return 10;
    }
    if (!Directory.EnumerateFiles(outDir, "*.md", SearchOption.AllDirectories).Any()) return 11;
    var batchIn = Path.Combine(dir, "batch-in");
    Directory.CreateDirectory(batchIn);
    File.WriteAllText(Path.Combine(batchIn, "a.md"), "# A\n\n正文 A。\n");
    File.WriteAllText(Path.Combine(batchIn, "b.md"), "# B\n\n正文 B。\n");
    var batch = new BatchService(service).Run(Directory.EnumerateFiles(batchIn, "*.md"), Path.Combine(dir, "batch-out"));
    if (batch.Count != 2 || batch.Any(r => !r.Ok)) { Console.WriteLine("batch failed"); return 16; }
    var annoHome = Path.Combine(dir, "iade-anno");
    var iadeWs = new IadeWorkspaceService(client, annoHome);
    var importedDoc = iadeWs.ImportText("anno.md", "# A\n\n正文\n");
    if (!importedDoc.Ok) return 81;
    var annoDocId = importedDoc.Result?["document"]?["id"]?.GetValue<string>();
    var annoBlockId = (importedDoc.Result?["blocks"] as JsonArray)?[0]?["id"]?.GetValue<string>();
    if (annoDocId is null || annoBlockId is null) return 82;
    var annotated = iadeWs.Annotate(annoDocId, annoBlockId, "old note");
    var annoId = annotated.Result?["annotation"]?["id"]?.GetValue<string>();
    if (!annotated.Ok || annoId is null) return 83;
    var updatedAnno = iadeWs.UpdateAnnotation(annoId, "new note");
    if (!updatedAnno.Ok || updatedAnno.Result?["annotation"]?["text"]?.GetValue<string>() != "new note") return 84;
    Console.WriteLine("studio-p0-smoke: import→assemble→export ok");
}

if (coreRan) Console.WriteLine("studio-core-smoke: ok");
else Console.WriteLine("studio-core-smoke: SKIPPED — NF_CORE_DLL 未设置/不存在，核心集成未执行（不是通过）");
return 0;


sealed class EchoAi : IAiProvider
{
    public Task<AiResult> CompleteAsync(string system, string prompt, CancellationToken cancellationToken = default) =>
        Task.FromResult(new AiResult(true, prompt, ""));
}
