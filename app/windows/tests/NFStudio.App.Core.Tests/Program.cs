using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;
using NFStudio.App.Core.Domain.Workbench;

// P-01：perf harness 是同一测试程序的一个模式，不新增测试项目（windows_docs_stats 计数/README 保持 8）。
if (args.Length > 0 && args[0] == "--perf-harness")
{
    return NFStudio.App.Core.Tests.P01PerfHarness.Run(args[1..]);
}

NFStudio.App.Core.Tests.CoreUxTextTestCatalog.InstallZh();
var failures = new List<string>();
var checkCount = 0;
void Check(bool ok, string label)
{
    Interlocked.Increment(ref checkCount);
    if (!ok) { lock (failures) failures.Add(label); }
}

if (args.Contains("--shared-runtime"))
{
    NFStudio.App.Core.Tests.SharedRuntimeTests.Run(Check);
    foreach (var failure in failures) Console.Error.WriteLine(failure);
    Console.WriteLine($"Runtime: {checkCount} checks, {failures.Count} failures");
    return failures.Count == 0 ? 0 : 1;
}

if (args.Contains("--batch-execution-regressions"))
{
    NFStudio.App.Core.Tests.BatchExecutionTests.Run(Check);
    foreach (var failure in failures) Console.Error.WriteLine(failure);
    Console.WriteLine($"Batch execution regressions: {checkCount} checks, {failures.Count} failures");
    return failures.Count == 0 ? 0 : 1;
}

var reviewRows = ReviewLines.Read("alpha\r\nbeta\rgamma\nalpha");
Check(reviewRows.Count == 4 && reviewRows[2].Offset == "alpha\r\nbeta\r".Length, "review respects mixed line endings");
Check(ReviewLines.Locate(reviewRows, reviewRows[0]) == -1, "review never guesses repeated anchors");
Check(ReviewLines.Locate(ReviewLines.Read("x\nbeta"), reviewRows[1]) == 1, "review follows unique text");
var comparedRows = ReviewLines.Compare(reviewRows, ReviewLines.Read("gamma\nnew\nalpha"));
Check(comparedRows == new ReviewCounts(1, 1, 1, 1), "review separates duplicates from exact and unmatched");
var inspected = ReviewLines.Read("""{"a/b~":[null,"",0,false,{}]}""", true);
Check(inspected[2].Path == "/a~1b~0/2" && inspected.Select(r => r.Value).SequenceEqual(new[] { "null", "\"\"", "0", "false", "{}" }), "review preserves typed values and escapes pointers");
Check(ReviewLines.Read("{broken", true).Single().Value == "{broken", "review keeps invalid source intact");
Check(ReviewLines.Read(new string('\n', 2400)).Count == ReviewLines.Limit, "bounded review");
var boundaryNodes = new[] { "a", "b", "x" }.Select(id => new AdeGraphNode(id, "block", id, id, "v", 0));
var boundaryEdges = new WorkbenchGraphEdgeView[] { new("x","a","uses"), new("x","b","uses"),
    new("a","b","uses"), new("b","a","uses"), new("b","missing","uses") };
var boundaryView = NodeBoundary.Inspect(boundaryNodes, boundaryEdges, new HashSet<string> { "a", "b" });
Check(boundaryView.HasCycle && boundaryView.Inputs.Count == 2 && boundaryView.Outputs.Count == 1 &&
    boundaryView.Shared.Single() == "x" && boundaryView.Missing.Single() == "missing", "trace cycles and shared boundary");
Check(!NodeBoundary.Inspect(boundaryNodes, boundaryEdges, new HashSet<string> { "a" }).HasCycle, "outside cycle is not internal");

var layout = WorkbenchLayoutStore.Default();
Check(layout.Preset == WorkbenchPreset.Studio, "default preset studio");
layout.LeftWidth = 10;
layout.RightWidth = 9999;
var normalized = WorkbenchLayoutStore.Normalize(layout);
Check(normalized.LeftWidth == WorkbenchLayoutStore.MinLeft, "left min clamp");
Check(normalized.RightWidth == WorkbenchLayoutStore.MaxRight, "right max clamp");

var dir = Path.Combine(AppContext.BaseDirectory, "workbench-smoke-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(dir);
try
{
    var store = new WorkbenchLayoutStore(dir);
    var saved = WorkbenchLayoutStore.Default(WorkbenchPreset.Ade);
    saved.DarkTheme = true;
    store.Save(saved);
    var loaded = store.Load();
    Check(loaded.Preset == WorkbenchPreset.Ade, "preset roundtrip");
    Check(loaded.DarkTheme, "theme roundtrip");
    Check(loaded.LeftWidth == 240, "width roundtrip");
    var project = WorkbenchLayoutStore.Default(WorkbenchPreset.Simple);
    project.LeftWidth = 300;
    project.CompactCards = true;
    store.SaveScope("project-abc", project);
    var projectLoaded = store.LoadScope("project-abc");
    Check(projectLoaded.Preset == WorkbenchPreset.Simple, "project preset roundtrip");
    Check(projectLoaded.LeftWidth == 300, "project width roundtrip");
    Check(projectLoaded.CompactCards, "compact cards roundtrip");
    Check(store.Load().Preset == WorkbenchPreset.Ade, "global unaffected by project");
}
finally
{
    try { Directory.Delete(dir, true); } catch { }
}

var safe = AgentPolicyStore.Resolve(new AgentPolicy());
Check(safe.ReadOnly, "safe read only");
Check(safe.EffectiveProfile == AgentProfile.Safe, "safe profile");

var power = new AgentPolicy { Profile = AgentProfile.Power, DisclaimerAccepted = false };
var blocked = AgentPolicyStore.Resolve(power);
Check(blocked.NeedsDisclaimer, "power needs disclaimer");
Check(blocked.EffectiveProfile == AgentProfile.Safe, "power falls back safe");
power.DisclaimerAccepted = true;
var allowed = AgentPolicyStore.Resolve(power);
Check(allowed.EffectiveProfile == AgentProfile.Power, "power allowed");
Check(allowed.Granted.Contains("*"), "power wildcard");

// 导出校验：核心 export 写 result.<fmt>，不是 export-<fmt>.<fmt>（2026-12-13 修）
var exportDir = Path.Combine(AppContext.BaseDirectory, "export-verify-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(exportDir);
try
{
    File.WriteAllText(Path.Combine(exportDir, "result.md"), "# hi");
    var verified = new ExportVerifier().Verify(exportDir, new[] { "md", "docx" });
    Check(verified.Count == 2, "verifier count");
    Check(verified[0].Exists && verified[0].Path.EndsWith("result.md", StringComparison.Ordinal), "verifier finds result.md");
    Check(!verified[1].Exists, "verifier missing docx");
}
finally { try { Directory.Delete(exportDir, true); } catch { } }

// 数据根：默认根都收敛到 HomePaths.DataHome()（2026-12-13 修）
var home = HomePaths.DataHome();
Check(new ProjectStore().Root.StartsWith(home, StringComparison.OrdinalIgnoreCase), "project root under home");
Check(new PackStore().Root.StartsWith(home, StringComparison.OrdinalIgnoreCase), "pack root under home");
Check(new RecipeStore().Root.StartsWith(home, StringComparison.OrdinalIgnoreCase), "recipe root under home");
var previousHome = Environment.GetEnvironmentVariable("NFSTUDIO_HOME");
var overrideHome = Path.Combine(AppContext.BaseDirectory, "nf-home-" + Guid.NewGuid().ToString("N"));
try
{
    Environment.SetEnvironmentVariable("NFSTUDIO_HOME", overrideHome);
    Check(HomePaths.DataHome() == overrideHome, "NFSTUDIO_HOME honored");
}
finally { Environment.SetEnvironmentVariable("NFSTUDIO_HOME", previousHome); }

// SetMarkdown：大纲/校验改装配结果，不再写草稿（2026-12-13 修）
var workbench = new ProductionWorkbench(null!);
workbench.SetMarkdown("# 已装配");
Check(workbench.Markdown == "# 已装配", "set markdown");

// 工作台会话：跨进程恢复字段 + 回滚栈上限 + 坏文件回退（2026-12-13 新增）
var sessionDir = Path.Combine(AppContext.BaseDirectory, "session-" + Guid.NewGuid().ToString("N"));
try
{
    var store = new WorkbenchSessionStore(sessionDir);
    var session = new WorkbenchSession
    {
        DocumentId = "d_01",
        LastRunDir = "runs/x",
        Rollback = { new AdeRollbackEntry("block", "before", "b_01", null, null, "- a") }
    };
    store.Save(session);
    var loaded = store.Load();
    Check(loaded.DocumentId == "d_01", "session document roundtrip");
    Check(loaded.LastRunDir == "runs/x", "session run dir roundtrip");
    Check(loaded.Rollback.Count == 1 && loaded.Rollback[0].Before == "before", "session rollback roundtrip");
    var many = new WorkbenchSession();
    for (var i = 0; i < 30; i++)
        many.Rollback.Add(new AdeRollbackEntry("block", "b" + i, "b_" + i, null, null, ""));
    store.Save(many);
    Check(store.Load().Rollback.Count == WorkbenchSessionStore.MaxRollback, "session rollback capped");
    File.WriteAllText(store.Path, "{bad");
    var corrupt = store.Load();
Check(corrupt.Rollback.Count == 0 && corrupt.DocumentId is null, "session corrupt falls back");
}
finally { try { Directory.Delete(sessionDir, true); } catch { } }

// 打印分页：字符/行双上限、不丢行、不产生空页（2026-12-14 能力补齐）
var printLines = string.Join("\n", Enumerable.Range(1, 120).Select(i => "line " + i));
var pages = PrintPaginator.Paginate(printLines, maxChars: 400, maxLines: 10);
Check(pages.Count >= 12, "print paginator page count");
Check(pages.All(p => p.Length <= 400), "print paginator chars limit");
Check(pages.All(p => p.Split('\n').Length <= 10), "print paginator lines limit");
Check(string.Join("\n", pages) == printLines, "print paginator keeps all lines");
Check(PrintPaginator.Paginate("").Count == 0, "print paginator empty");

// 资产库：扫描 iade/assets，坏 manifest 跳过，正文可读（2026-12-14 资产回库）
var assetHome = Path.Combine(AppContext.BaseDirectory, "assets-" + Guid.NewGuid().ToString("N"));
try
{
    var assetDir = Path.Combine(assetHome, "iade", "assets", "as_test");
    Directory.CreateDirectory(assetDir);
    File.WriteAllText(Path.Combine(assetDir, "manifest.json"),
        "{\"schema\":\"nf-iade-asset/1\",\"id\":\"as_test\",\"name\":\"a.md\",\"digest\":\"" + new string('a', 64) + "\"}");
    File.WriteAllText(Path.Combine(assetDir, "content.md"), "资产正文");
    var badDir = Path.Combine(assetHome, "iade", "assets", "as_bad");
    Directory.CreateDirectory(badDir);
    File.WriteAllText(Path.Combine(badDir, "manifest.json"), "{bad");
    var assets = AssetLibrary.List(assetHome);
    Check(assets.Count == 1 && assets[0].Id == "as_test", "asset library lists valid only");
    Check(AssetLibrary.ReadContent(assets[0]) == "资产正文", "asset library content");
}
finally { try { Directory.Delete(assetHome, true); } catch { } }

// V6-04：Studio 能力目录直接读取 registry；digest 对不上必须拒绝，搜索按风险/能力/面可命中。
try
{
    var catalog = CapabilityCatalog.LoadDefault();
    Check(catalog.Entries.Count >= 150, "capability catalog loads entries");
    Check(catalog.RegistryDigest.Length == 64, "capability catalog digest length");
    Check(catalog.Search("canonical").Any(e => e.Name == "canonical"), "capability search by name");
    Check(catalog.Search("写").Any(e => e.Risk == "写"), "capability search by risk text");
    Check(catalog.Search("asset").Any(e => e.Name.Contains("asset", StringComparison.OrdinalIgnoreCase)),
        "capability search by capability/name");
    var can = catalog.Entries.First(e => e.Name == "canonical");
    Check(can.RequiredFields.SequenceEqual(new[] { "value" }), "canonical required fields from registry");
    var raw = File.ReadAllText(CapabilityCatalog.DefaultPath);
    var tampered = raw.Replace("\"title\":\"canonical\"", "\"title\":\"tampered\"");
    Check(tampered != raw, "catalog tamper fixture changes registry");
    var badPath = Path.Combine(AppContext.BaseDirectory, "capability-tampered-" + Guid.NewGuid().ToString("N") + ".json");
    File.WriteAllText(badPath, tampered);
    var refused = false;
    try { CapabilityCatalog.Load(badPath); }
    catch (InvalidDataException) { refused = true; }
    finally { try { File.Delete(badPath); } catch { } }
    Check(refused, "capability catalog refuses digest mismatch");
}
catch (Exception ex)
{
    failures.Add("capability catalog smoke crashed: " + ex.Message);
}

// 2026-12-21 审计修补回归：Portable 不导出私钥、Merge base 缺失先备份、签名钥匙 fail-closed
try
{
    var secBase = Path.Combine(AppContext.BaseDirectory, "sec-" + Guid.NewGuid().ToString("N"));
    var secRoot = Path.Combine(secBase, "home");
    Directory.CreateDirectory(Path.Combine(secRoot, "iade", "keys"));
    File.WriteAllText(Path.Combine(secRoot, "iade", "keys", "ed25519-private.pk8"), "PRIVATE");
    File.WriteAllText(Path.Combine(secRoot, "keep.txt"), "keep");
    var secZip = Path.Combine(secBase, "export.zip");
    new PortableService().Export(secRoot, secZip);
    using (var z = System.IO.Compression.ZipFile.OpenRead(secZip))
        Check(z.Entries.All(e => !e.FullName.Contains("iade/keys")), "portable export excludes iade keys");
    Check(Directory.GetDirectories(secBase, "nf-portable-*").Length == 0, "portable export temp cleaned");
    var remoteRoot = Path.Combine(secBase, "remote");
    Directory.CreateDirectory(remoteRoot);
    File.WriteAllText(Path.Combine(remoteRoot, "keep.txt"), "remote-different");
    var remoteZip = Path.Combine(secBase, "remote.zip");
    new PortableService().Export(remoteRoot, remoteZip);
    var mr = new PortableService().Merge(remoteZip, secRoot);
    Check(mr.Conflicts.Contains("keep.txt"), "portable merge missing-base counts conflict");
    Check(Directory.GetFiles(Path.Combine(secRoot, "backups", "portable"), "*", SearchOption.AllDirectories).Length > 0, "portable merge backs up before overwrite");
    var signHome = Path.Combine(secBase, "sign");
    var signer1 = new IadeSigningService(signHome);
    _ = signer1.PublicKeyBase64();
    var privPath = Path.Combine(signHome, "iade", "keys", "ed25519-private.pk8");
    var prvBefore = File.ReadAllBytes(privPath);
    File.Delete(Path.Combine(signHome, "iade", "keys", "ed25519-public.x509"));
    var refused = false;
    try { _ = new IadeSigningService(signHome).Fingerprint(); }
    catch (InvalidOperationException) { refused = true; }
    Check(refused, "signing missing public key fails closed");
    Check(File.ReadAllBytes(privPath).SequenceEqual(prvBefore), "signing missing public key keeps private key bytes");
    try { Directory.Delete(secBase, true); } catch { }
}
catch (Exception ex) { failures.Add("security regressions crashed: " + ex.Message); }

// 2026-12-21 Q-02 第二阶段：Agent 计划纯构造抽到 AgentPlanFactory（可单测）
var agentPlan = AgentPlanFactory.BuiltinPlan("g", "suggest", "d1", "T", "# body", "ap_test");
Check(agentPlan["schema"]?.GetValue<string>() == "nf-agent-plan/1", "agent plan factory schema");
Check(agentPlan["steps"] is System.Text.Json.Nodes.JsonArray aps && aps.Count == 1 && aps[0]?["tool"]?.GetValue<string>() == "fulltext-search", "agent plan factory builtin step");
var agentAuto = AgentPlanFactory.AutoPlanSteps("请做质量检查", "d1", "T", "# body");
Check(agentAuto.Count == 2 && agentAuto[1]?["tool"]?.GetValue<string>() == "quality-lite", "agent plan factory auto quality");
Check(AgentPlanFactory.AutoPlanSteps("hello", "d1", "T", "# body").Count == 1, "agent plan factory auto single");

// 2026-12-21 Q-02 第二阶段：WorkbenchPlanText（StepLine / ProvenanceFor）
var wptLine = WorkbenchPlanText.StepLine(new System.Text.Json.Nodes.JsonObject { ["id"] = "S01", ["stage"] = "N01", ["executor"] = "module", ["module"] = "mod-a" });
Check(wptLine == "S01 · N01 · module · mod-a", "workbench plan text step line");
Check(WorkbenchPlanText.StepLine(new System.Text.Json.Nodes.JsonObject { ["id"] = "S02" }) == "S02 ·  · ", "workbench plan text no module");
var wptInputs = new System.Text.Json.Nodes.JsonObject { ["SLT-01"] = "x", ["SLT-02"] = "y" };
var wptProv = new Dictionary<string, string> { ["SLT-01"] = "asset-1" };
var wptResult = WorkbenchPlanText.ProvenanceFor(wptInputs, wptProv);
Check(wptResult.Provenance.Count == 1 && wptResult.Provenance["SLT-01"]?.GetValue<string>() == "asset-1", "workbench plan text provenance");
Check(wptResult.Labels.Count == 1 && wptResult.Labels[0] == "SLT-01 ← asset-1", "workbench plan text provenance label");

// 2026-12-22 i18n 基建：Localization 默认中文 + en-US 查表 + 回退
Localization.SetLanguage("zh-CN");
Check(Localization.T("nav.workbench", "工作台") == "工作台", "localization zh baseline");
Check(CoreUxText.Get("UxCode_Nav_Title_workbench") == "工作台", "localization nav zh from resw");
var navWorkbench = AppNavigation.Primary.First(i => i.Id == "workbench");
Check(AppNavigation.DisplayTitle(navWorkbench) == "工作台", "localization nav display zh");
Localization.SetLanguage("en-US");
Check(AppNavigation.DisplayTitle(navWorkbench) == "Workbench", "localization nav display en");
Check(AppNavigation.Search("Workbench", AppNavigation.All, Array.Empty<string>(), 12).Any(h => h.Item.Id == "workbench"), "localization nav search en");
Localization.SetLanguage("zh-CN");
Localization.SetLanguage("en-US");
Check(Localization.T("nav.workbench", "工作台") == "Workbench", "localization en lookup");
Check(Localization.T("no.such.key", "回退中文") == "回退中文", "localization fallback");
Localization.SetLanguage("zh-CN");

// 2026-12-22 Q-02: AdeGraphView.ScopeClosure（ADE 粒度过滤的闭包）
var adeChildren = new Dictionary<string, List<string>> { ["scope"] = new() { "a", "b" }, ["a"] = new() { "c" } };
var adeClosure = AdeGraphView.ScopeClosure(adeChildren, "scope");
Check(adeClosure.SetEquals(new[] { "scope", "a", "b", "c" }), "ade graph closure includes descendants");
Check(AdeGraphView.ScopeClosure(new Dictionary<string, List<string>>(), "x").SetEquals(new[] { "x" }), "ade graph closure single node");

// SR-09：AI BaseUrl 只允许 https 或本机回环 http
Check(AiProviderConfig.IsAllowedBaseUrl("https://api.openai.com/v1"), "ai url https allowed");
Check(!AiProviderConfig.IsAllowedBaseUrl("http://api.openai.com/v1"), "ai url http remote rejected");
Check(AiProviderConfig.IsAllowedBaseUrl("http://127.0.0.1:11434/v1"), "ai url loopback http allowed");
Check(!AiProviderConfig.IsAllowedBaseUrl("https://user:pw@api.example.com"), "ai url userinfo rejected");
Check(!AiProviderConfig.IsAllowedBaseUrl("file:///c:/x"), "ai url file rejected");

// SR-07：数据根路径包含性按目录边界，不被同前缀兄弟目录绕过
var drRoot = Path.Combine(Path.GetTempPath(), "nfroot-arena");
Check(DataRootPath.IsInside(drRoot, Path.Combine(drRoot, "sub", "a.txt")), "data root inside allowed");
Check(!DataRootPath.IsInside(drRoot, drRoot + "-evil" + Path.DirectorySeparatorChar + "a.txt"), "data root sibling prefix rejected");
Check(!DataRootPath.IsInside(drRoot, Path.Combine(drRoot, "..", "outside.txt")), "data root traversal rejected");

// SR-03：SafeZip 有界解压 + 越界拒绝
var szdir = Path.Combine(Environment.CurrentDirectory, "nf-safezip-" + Guid.NewGuid().ToString("N")); // Temp 目录在本机 dotnet 进程被拒（UnauthorizedAccess）；改 repo 临时目录
Directory.CreateDirectory(szdir);
try
{
    var szbytes = System.Text.Encoding.UTF8.GetBytes("hello-zip");
    File.WriteAllBytes(Path.Combine(szdir, "a.txt"), szbytes);
    var szzip = szdir + ".zip";
    System.IO.Compression.ZipFile.CreateFromDirectory(szdir, szzip);
    var szout = Path.Combine(szdir, "out");
    SafeZip.ExtractTo(szzip, szout);
    Check(File.ReadAllText(Path.Combine(szout, "a.txt")) == "hello-zip", "safe zip extract ok");
    var threwEntries = false; try { SafeZip.ExtractTo(szzip, Path.Combine(szdir, "out2"), maxEntries: 0); } catch (InvalidOperationException) { threwEntries = true; }
    Check(threwEntries, "safe zip entry cap");
    var threwBytes = false; try { SafeZip.ExtractTo(szzip, Path.Combine(szdir, "out3"), maxBytes: 3); } catch (InvalidOperationException) { threwBytes = true; }
    Check(threwBytes, "safe zip byte cap");
}
finally { try { Directory.Delete(szdir, true); } catch { } try { File.Delete(szdir + ".zip"); } catch { } }

// 2026-12-23 安全整改续回归（新文件 SecurityRegressions.cs）
NFStudio.App.Core.Tests.SecurityRegressions.Run(Check);
NFStudio.App.Core.Tests.ProcessRunnerTests.Run(Check);
NFStudio.App.Core.Tests.BatchExecutionTests.Run(Check);
NFStudio.App.Core.Tests.PackInstallerTests.Run(Check);
NFStudio.App.Core.Tests.EnsureConcurrencyTests.Run(Check);
NFStudio.App.Core.Tests.WorkbenchPersistenceTests.Run(Check);

// 2026-12-24 A-08：FailureKind / Retryable 单测
{
    static NFStudio.CoreClient.CoreError Err(string code, int exit) => new(code, "m", "f", exit);
    Check(Err("NF-X-001", 1).Kind == NFStudio.CoreClient.FailureKind.Validation, "FailureKind validation");
    Check(Err("NF-X-002", 2).Kind == NFStudio.CoreClient.FailureKind.Usage, "FailureKind usage");
    Check(Err("NF-X-003", 3).Kind == NFStudio.CoreClient.FailureKind.PermissionDenied, "FailureKind permission");
    Check(Err("NF-X-004", 4).Kind == NFStudio.CoreClient.FailureKind.DependencyMissing, "FailureKind dependency");
    Check(Err("NF-X-TIMEOUT", 1).Kind == NFStudio.CoreClient.FailureKind.Transient, "FailureKind timeout");
    Check(Err("NF-X-TIMEOUT", 1).Retryable && Err("NF-X-003", 3).Retryable == false, "Retryable classification");
}

// 2026-12-24 A-02/A-03：Orders typed 领域 + ViewModel 四态单测
NFStudio.App.Core.Tests.OrderDomainTests.Run(Check);
NFStudio.App.Core.Tests.ProductionContinuityTests.Run(Check);
NFStudio.App.Core.Tests.RoundTripTests.Run(Check);
NFStudio.App.Core.Tests.OrderViewModelTests.Run(Check);
NFStudio.App.Core.Tests.OrderDetailDisplayTests.Run(Check);
NFStudio.App.Core.Tests.OrderDetailBindingTests.Run(Check);
NFStudio.App.Core.Tests.ObjectModelerDomainTests.Run(Check);

// 2026-12-24 A-02：DatasetPage typed view model 边界解析/草稿/文案单测
NFStudio.App.Core.Tests.DatasetViewTests.Run(Check);

// 2026-12-25 A-02：NumberPage typed 公式 builder / 边界解析 / 文案单测
NFStudio.App.Core.Tests.NumberViewTests.Run(Check);

// 2026-12-25 A-02：PointPage typed view / parser / 文案单测
NFStudio.App.Core.Tests.PointViewTests.Run(Check);

// 2026-12-24 A-02：DiffPage typed view / parser / view model 单测
NFStudio.App.Core.Tests.DiffViewTests.Run(Check);

// 2026-12-25 A-02：AiActionsPage typed view / parser / view model 单测
NFStudio.App.Core.Tests.AiActionsViewTests.Run(Check);

// 2026-12-24 A-02：FormTemplatePage typed view / parser / 文案单测
NFStudio.App.Core.Tests.FormTemplateViewTests.Run(Check);

// 2026-12-26 A-04: ProjectEditor.Review 拆出的评审文档纯函数 BuildReviewed 单测（不改公开 Signature）
NFStudio.App.Core.Tests.ProjectReviewDocumentTests.Run(Check);

// 2026-12-24 A-02：ComboWorkbenchPage typed view / parser / view model 单测
NFStudio.App.Core.Tests.ComboWorkbenchViewTests.Run(Check);

// 2026-12-24 A-02：CandidatesPage typed view / parser 单测
NFStudio.App.Core.Tests.CandidatesViewTests.Run(Check);

// 2026-12-24 P0-2：导航索引 8 个一级入口 + 77 个专家工具 + 最近/全局搜索纯逻辑单测
NFStudio.App.Core.Tests.AppNavigationTests.Run(Check);

// 2026-12-24 P1-5：自适应主窗几何（1366×768 可用 / 窄窗抽屉 / 停靠主栏可收）单测
NFStudio.App.Core.Tests.ShellLayoutTests.Run(Check);

// 2026-12-24 P1-1：主页待办 / 首次 3 步导览 / 临时区试用样例 / settings 一次性标记单测
NFStudio.App.Core.Tests.HomeUxTests.Run(Check);

// 2026-12-25 P1-3：无障碍纯逻辑（焦点环 / 标题层级 / WCAG 对比度）单测
NFStudio.App.Core.Tests.AccessibilityTests.Run(Check);

// 2026-12-25 P1-2：动作 journal → 可撤销/可重做快照；壳层保存状态机（纯逻辑）单测
NFStudio.App.Core.Tests.ActionUndoTests.Run(Check);

// 2026-12-25 P2-2：帮助内容 / 更新日志解析 / 壳层重看导览一次性请求（纯逻辑）单测
NFStudio.App.Core.Tests.HelpUxTests.Run(Check);

// 2026-12-25 P2-4：可分享截图模式（ShareSafeText / 页面白名单 / settings / 列表 ShareSafe 派生）单测
NFStudio.App.Core.Tests.ScreenshotModeTests.Run(Check);

// 2026-12-25 P2-1：外观偏好（主题/密度/字体缩放/reduced-motion）归一化 + AppSettings 持久化单测
NFStudio.App.Core.Tests.AppearanceSettingsTests.Run(Check);

// 2026-12-25 A-05: page CTS cancellation / stale continuation suppression / background token boundary
NFStudio.App.Core.Tests.PageOperationScopeTests.Run(Check);

// 2026-12-25 R-01: quarterly red team — hostile zip and data-root junction inputs
NFStudio.App.Core.Tests.QuarterlyRedTeamTests.Run(Check);

// 2026-12-25 A-02: SlotTasksPage typed view / parser / 文案单测
NFStudio.App.Core.Tests.SlotTasksViewTests.Run(Check);

// 2026-12-25 A-02: RecipePage typed view / parser / 文案单测
NFStudio.App.Core.Tests.RecipeViewTests.Run(Check);

// 2026-12-25 A-02: RecordingPage typed view / parser / 文案 / 请求构造单测
NFStudio.App.Core.Tests.RecordingViewTests.Run(Check);

// 2026-12-25 A-02: PackageSourcePage typed view / parser / VM 单测
NFStudio.App.Core.Tests.PackageSourceViewTests.Run(Check);

// 2026-12-25 A-02: ReflowPage typed view / parser / decide 请求构造 / 文案单测
NFStudio.App.Core.Tests.ReflowViewTests.Run(Check);

// 2026-12-25 A-02: DomainPackWizardPage typed view / parser / 文本语义单测
NFStudio.App.Core.Tests.DomainPackWizardViewTests.Run(Check);

// 2026-12-25 A-02: ConsistencyPage typed view / parser / 文本语义单测
NFStudio.App.Core.Tests.ConsistencyViewTests.Run(Check);

// 2026-12-25 A-02: ProviderPage typed view / parser / 文案单测
NFStudio.App.Core.Tests.ProviderViewTests.Run(Check);

// 2026-12-25 A-02: RegressionPage typed view / parser / 文本语义单测
NFStudio.App.Core.Tests.RegressionViewTests.Run(Check);

// 2026-12-25 A-02: StartPage typed view / parser / 文本语义 / ViewModel 单测
NFStudio.App.Core.Tests.StartViewTests.Run(Check);

// 2026-12-25 A-02: CardPage typed view / parser / 文案 / tweak 请求构造单测
NFStudio.App.Core.Tests.CardViewTests.Run(Check);

// 2026-12-25 A-02: FormPreviewPage typed view / parser / 文案单测
NFStudio.App.Core.Tests.FormPreviewViewTests.Run(Check);

// 2026-12-26 A-04: FormPreviewRenderer.Render → PreviewViewModel 纯渲染单测
NFStudio.App.Core.Tests.FormPreviewRendererTests.Run(Check);

// 2026-12-25 A-02: LengthPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.LengthViewTests.Run(Check);

// 2026-12-25 A-02: EnvironmentPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.EnvironmentViewTests.Run(Check);

// 2026-12-25 A-02: ReferenceImpactPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.ReferenceImpactViewTests.Run(Check);

// 2026-12-25 A-02: ImpactPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.ImpactViewTests.Run(Check);

// 2026-12-25 A-02: InductionPage typed view / parser / proposal 编辑 / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.InductionViewTests.Run(Check);

// 2026-12-25 A-02: MappingPage typed view / parser / 文案 / 请求边界 / ViewModel 单测
NFStudio.App.Core.Tests.MappingViewTests.Run(Check);

// 2026-12-25 A-02: StalePage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.StaleViewTests.Run(Check);

// 2026-12-25 A-02: AiLedgerPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.AiLedgerViewTests.Run(Check);

// 2026-12-25 A-02: QaPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.QaViewTests.Run(Check);

// 2026-12-25 A-02: VariablesPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.VariablesViewTests.Run(Check);

// 2026-12-25 A-02: MyActionsPage typed view / parser / payload / 文案单测
NFStudio.App.Core.Tests.MyActionsViewTests.Run(Check);

// 2026-12-25 A-02: ConstraintPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.ConstraintViewTests.Run(Check);

// 2026-12-25 A-02: RebuildPage typed view / parser / payload / 文案单测
NFStudio.App.Core.Tests.RebuildViewTests.Run(Check);

// 2026-12-25 A-02: ProjectionPage typed view / parser / tweak 请求 / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.ProjectionViewTests.Run(Check);

// 2026-12-25 A-02: ProtectionLockPage typed view / parser / payload / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.ProtectionLockViewTests.Run(Check);

// 2026-12-25 A-02: ContextPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.ContextViewTests.Run(Check);

// 2026-12-25 A-02: InputLockPage typed view / parser / 文档句柄 / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.InputLockViewTests.Run(Check);

// 2026-12-25 A-02: WorkbenchPage 全组 partial typed view / parser / JsonObject 边界 / 文案单测
NFStudio.App.Core.Tests.WorkbenchViewTests.Run(Check);

// 2026-12-26 A-04: ADE 选节点写路径 AdePathPolicy / AdeArtifactApplier / AdeApplyCoordinator / AdeApplyOutcome
NFStudio.App.Core.Tests.AdeApplyTests.Run(Check);

// 2026-12-26 A-04: RunAssemble / FillAdeNodes / OnPrint 拆出的纯函数（AssembleFlow / AdeGraphProjector / TaskTitle）
NFStudio.App.Core.Tests.A04BlockHelperTests.Run(Check);

// 2026-12-26 A-02: DeliveryFormPage typed view / parser / 校验草稿 / payload 边界 / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.DeliveryFormViewTests.Run(Check);

// 2026-12-25 A-02: ProjectionSpecPage typed view / parser / 输入请求边界 / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.ProjectionSpecViewTests.Run(Check);

// 2026-12-26 A-02: TaskCenterPage typed view / parser / operation / logs / verify / ViewModel 单测
NFStudio.App.Core.Tests.TaskCenterViewTests.Run(Check);

// 2026-12-26 A-02: AssemblyViewPage typed view / parser / 文本语义 / ViewModel 单测
NFStudio.App.Core.Tests.AssemblyViewViewTests.Run(Check);

// 2026-12-26 A-02: CommandPalettePage typed view / parser / plan payload / ViewModel 单测
NFStudio.App.Core.Tests.CommandPaletteViewTests.Run(Check);

// 2026-12-26 A-02: EvidenceGapPage typed view / parser / report / link / listing / ViewModel 单测
NFStudio.App.Core.Tests.EvidenceGapViewTests.Run(Check);

// 2026-12-26 A-02: LocalModelPage typed view / parser / provider / check / run / verify / ViewModel 单测
NFStudio.App.Core.Tests.LocalModelViewTests.Run(Check);

// 2026-12-26 A-02: HumanConfirmPage typed view / parser / payload / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.HumanConfirmViewTests.Run(Check);

// 2026-12-26 A-02: ReadingSetPage typed view / parser / 文案 / ViewModel 单测
NFStudio.App.Core.Tests.ReadingSetViewTests.Run(Check);

// 2026-12-26 A-02: OfflineTaskPackagePage typed view / parser / inspect / verify / list / result / ViewModel 单测
NFStudio.App.Core.Tests.OfflineTaskPackageViewTests.Run(Check);

// 2026-12-26 A-02: IadePage typed view / parser / documents / open / search / stats / receipt payload / ViewModel 单测
NFStudio.App.Core.Tests.IadeViewTests.Run(Check);

// 2026-12-26 A-02: WorkspaceBundlePage typed view / parser / 文案 单测
NFStudio.App.Core.Tests.WorkspaceBundleViewTests.Run(Check);

// 2026-12-26 A-02: WindowPlacementStore / ActionUndoInputFactory（App 层 JSON 退场）单测
NFStudio.App.Core.Tests.WindowPlacementStoreTests.Run(Check);
NFStudio.App.Core.Tests.ActionUndoInputTests.Run(Check);

// 2026-12-26 G-04: 从目标倒推面板 / nf:// 地址 / 详情辅助面板真实行为补测（有原生 core 时挂真实服务）
NFStudio.App.Core.Tests.OrdersGoalPanelsTests.Run(Check);
NFStudio.App.Core.Tests.OrderDetailPanelsTests.Run(Check);

// 2026-12-26 G-04: ProductionOrderService / RecipeCardService 真实行为补测（真核心 order-*/recipe-card/canonical，临时 home 隔离）
NFStudio.App.Core.Tests.ProductionOrderServiceTests.Run(Check);
NFStudio.App.Core.Tests.RecipeCardServiceTests.Run(Check);

// 2026-12-26 G-04: ReflowService 真实行为补测（真核心 reflow-*/sdir-import/canonical + 真 CLI 来源夹具，临时 home 隔离）
NFStudio.App.Core.Tests.ReflowServiceTests.Run(Check);

// 2026-12-26 G-04: RecipeUpgradeService / QaService / ProductionService 真实行为补测（真核心 op + 临时 home 隔离）
NFStudio.App.Core.Tests.RecipeUpgradeServiceTests.Run(Check);
NFStudio.App.Core.Tests.QaServiceTests.Run(Check);
NFStudio.App.Core.Tests.ProductionServiceTests.Run(Check);

// 2026-12-26 G-04: ComboWorkbenchService（真 scripts/nf.py combine workbench + 临时 home；异常输出夹具）/
// InductionService（真核心 induction-*/sdir-import/canonical + 临时 home）真实行为补测
NFStudio.App.Core.Tests.ComboWorkbenchServiceTests.Run(Check);
NFStudio.App.Core.Tests.InductionServiceTests.Run(Check);

// A-01: ServiceGraph 原子发布——真实多线程并发读 Current/Snapshot + 并发 Publish 替换（不依赖原生 core）
NFStudio.App.Core.Tests.ServiceGraphConcurrencyTests.Run(Check);

// 2026-12-26 A-04 blocks-2: BuildAddressStore / ReflowService.Start / RecipeCardService.StartDraft 拆出的 helper 单测
NFStudio.App.Core.Tests.A04Blocks2HelperTests.Run(Check);

// 2026-12-26 P-01/SR-23: Myers DiffLines 精确性测试 + 5000/10000 行性能测试（注册在失败门之前）
NFStudio.App.Core.Tests.P01DiffTests.Run(Check);

// T-01 closure: baseline pages without dedicated *ViewTests get executable happy+error service behavior (no WinUI/UIA claim)
NFStudio.App.Core.Tests.BaselinePageBehaviorTests.Run(Check);

// test-depth: highest-value 0%-coverage services get real Core behavior tests (native core + temp home; success/failure/boundary)
NFStudio.App.Core.Tests.FindReplaceServiceTests.Run(Check);
NFStudio.App.Core.Tests.RecordingServiceTests.Run(Check);
NFStudio.App.Core.Tests.DatasetServiceTests.Run(Check);
NFStudio.App.Core.Tests.NumberServiceTests.Run(Check);
NFStudio.App.Core.Tests.ConstraintServiceTests.Run(Check);
NFStudio.App.Core.Tests.HumanConfirmationServiceTests.Run(Check);

// 2026-12-27 transaction-boundary: 两个 WorkbenchSessionStore 实例共享 Home → 后写者 stale 冲突零覆盖并记冲突
NFStudio.App.Core.Tests.TransactionBoundaryTests.Run(Check);

// 2026-12-27 setparams-cas + session-conflict-ui: 订单锁/CAS 读时版本（真核心）+ 工作台会话冲突选择行为
NFStudio.App.Core.Tests.SetParamsCasTests.Run(Check);
NFStudio.App.Core.Tests.SessionConflictFlowTests.Run(Check);

// branch-80: thin Studio control-plane bridges — op ids, trimmed/omitted optionals, write gates and error propagation
// over CoreClient.CreateForTest (managed invoker through the real Call/CoreResponse.Parse path).
NFStudio.App.Core.Tests.AiControlPlaneContractsTests.Run(Check);
NFStudio.App.Core.Tests.PlanningControlPlaneContractsTests.Run(Check);
NFStudio.App.Core.Tests.RegressionContractsTests.Run(Check);
NFStudio.App.Core.Tests.ObjectTypeContractsTests.Run(Check);
NFStudio.App.Core.Tests.ContextContractsTests.Run(Check);
NFStudio.App.Core.Tests.ProjectionContractsTests.Run(Check);
NFStudio.App.Core.Tests.PackageProviderContractsTests.Run(Check);
NFStudio.App.Core.Tests.IadeWorkspaceContractsTests.Run(Check);
NFStudio.App.Core.Tests.ProtectionSlotContractsTests.Run(Check);
NFStudio.App.Core.Tests.VariablesReadingContractsTests.Run(Check);
NFStudio.App.Core.Tests.OfflineDiffContractsTests.Run(Check);
NFStudio.App.Core.Tests.AssemblyViewContractsTests.Run(Check);

var diff = WorkbenchCodeOps.DiffLines(string.Join(((char)10).ToString(), new[] { "a", "b", "c" }), string.Join(((char)10).ToString(), new[] { "a", "B", "c" }));
if (!diff.Contains("- b") || !diff.Contains("+ B") || !diff.Contains("  a")) throw new Exception("diff lines failed");
var jsonOk = WorkbenchCodeOps.Check("JSON", "{\"a\":1}");
if (!jsonOk.Ok) throw new Exception("json check failed");
var jsonBad = WorkbenchCodeOps.Check("JSON", "{bad");
if (jsonBad.Ok) throw new Exception("json bad accepted");
var balance = WorkbenchCodeOps.Check("Python", "f(1)");
if (!balance.Ok) throw new Exception("balance check failed");
var pclamp = WindowPlacement.Clamp(new WindowBounds(-99999, -99999, 5000, 5000), 0, 0, 1920, 1040);
if (pclamp.X != 0 || pclamp.Y != 0 || pclamp.Width != 1920 || pclamp.Height != 1040) throw new Exception("placement clamp failed");
var pdef = WindowPlacement.Default(0, 0, 1920, 1040);
if (pdef.Width > 1920 || pdef.Height > 1040 || pdef.X < 0 || pdef.Y < 0) throw new Exception("placement default failed");
var ptiny = WindowPlacement.Clamp(new WindowBounds(10, 10, 100, 100), 0, 0, 800, 600);
if (ptiny.Width != 800 || ptiny.Height != 600) throw new Exception("placement tiny work area clamp failed");
// 2026-12-26 I-01: core op trace lifecycle (op_id/run/session/duration/ok/error_code) + perf.json 同源 + 50 文件可配置轮转
NFStudio.App.Core.Tests.I01DiagnosticsLifecycleTests.Run(Check);
// W0：以下是已入仓但主运行器一直未接线的 coverage-gaps 边界套件（用户可见状态/订单锁/生产单契约/Home 生命周期/交付包校验/UX 状态）。
NFStudio.App.Core.Tests.DatasetTextBoundaryTests.Run(Check);
NFStudio.App.Core.Tests.DeliveryVerificationBoundaryTests.Run(Check);
NFStudio.App.Core.Tests.HomePathsLifecycleTests.Run(Check);
NFStudio.App.Core.Tests.OrderFileLockBoundaryTests.Run(Check);
NFStudio.App.Core.Tests.ProductionOrderServiceContractTests.Run(Check);
NFStudio.App.Core.Tests.UxStatesTests.Run(Check);
NFStudio.App.Core.Tests.ThinServicesBranchTests.Run(Check);
NFStudio.App.Core.Tests.AccessibilityZoomLayoutTests.Run(Check);
NFStudio.App.Core.Tests.DiagnosticsTests.Run(Check);
NFStudio.App.Core.Tests.SharedRuntimeTests.Run(Check);
if (failures.Count > 0)
{
    Console.Error.WriteLine("FAIL: " + string.Join(", ", failures));
    return 1;
}
Console.WriteLine($"Assertions: {checkCount}, failures: {failures.Count}");
Console.WriteLine("PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library");
return 0;
