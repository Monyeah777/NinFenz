using NFStudio.CoreClient;

var ok = CoreResponse.Parse("""
{"ok":true,"exit":0,"result":{"id":"x"},"error":null}
""");
if (!ok.Ok || ok.Result?["id"]?.GetValue<string>() != "x") return 1;

var bad = CoreResponse.Parse("""
{"ok":false,"exit":2,"result":null,"error":{"code":"NF-E-003","message":"bad","fix":"fix","exit":2}}
""");
if (bad.Ok || bad.Error?.Code != "NF-E-003" || bad.Exit != 2) return 2;

var library = Environment.GetEnvironmentVariable("NF_CORE_DLL")
    ?? (args.Length > 0 ? args[0] : Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..", "..", "core", "target", "release", "nf_app_core.dll"));
if (File.Exists(library))
{
    using var client = CoreClient.Load(Path.GetFullPath(library));
    var abi = client.AbiVersion();
    if (string.IsNullOrWhiteSpace(abi)) return 3;
    var caps = client.Call("capability-list", new System.Text.Json.Nodes.JsonObject());
    if (!caps.Ok) return 4;
    Console.WriteLine("core-client-ffi: " + abi + " capability-list=ok");
}

Console.WriteLine("core-client-smoke: ok");
return 0;
