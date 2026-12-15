using NFStudio.App.Core;

var failures = new List<string>();
void Check(bool ok, string label) { if (!ok) failures.Add(label); }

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

if (failures.Count > 0)
{
    Console.Error.WriteLine("FAIL: " + string.Join(", ", failures));
    return 1;
}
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
Console.WriteLine("PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library");
return 0;
