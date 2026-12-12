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
Console.WriteLine("PASS: layout clamp/roundtrip + agent policy");
return 0;
