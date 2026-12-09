using NFStudio.App.Core;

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

Console.WriteLine("studio-core-smoke: ok");
return 0;
