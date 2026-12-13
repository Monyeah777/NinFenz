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
Console.WriteLine("PASS: layout clamp/roundtrip + agent policy + code ops");
return 0;
