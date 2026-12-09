using System.Text.Json.Nodes;
using NFStudio.App.Core;
using CoreNative = NFStudio.CoreClient.CoreClient;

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

var library = Environment.GetEnvironmentVariable("NF_CORE_DLL");
if (!string.IsNullOrWhiteSpace(library) && File.Exists(library))
{
    using var client = CoreNative.Load(library);
    var service = new ProductionService(client);
    var dir = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "csharp-p0-" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(dir);
    var source = Path.Combine(dir, "input.md");
    File.WriteAllText(source, "# 标题\n\n正文 2026。\n");
    var imported = service.ImportFile(source);
    if (!imported.Ok) return 7;
    var text = imported.Result?["text"]?.GetValue<string>() ?? "";
    var built = service.Build("C# P0", text);
    if (!built.Ok) return 8;
    var markdown = ProductionService.MarkdownOf(built);
    if (string.IsNullOrWhiteSpace(markdown)) return 9;
    var outDir = Path.Combine(dir, "out");
    Directory.CreateDirectory(outDir);
    var exported = service.Export("C# P0", markdown, outDir, "md");
    if (!exported.Ok)
    {
        Console.WriteLine("export failed: " + exported.Error?.Code + " " + exported.Error?.Message + " " + exported.Error?.Fix);
        return 10;
    }
    if (!Directory.EnumerateFiles(outDir, "*.md", SearchOption.AllDirectories).Any()) return 11;
    Console.WriteLine("studio-p0-smoke: import→assemble→export ok");
}

Console.WriteLine("studio-core-smoke: ok");
return 0;
