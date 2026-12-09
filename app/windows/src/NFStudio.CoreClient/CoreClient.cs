using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace NFStudio.CoreClient;

public sealed record CoreError(string Code, string Message, string Fix, int Exit);

public sealed record CoreResponse(bool Ok, int Exit, JsonNode? Result, CoreError? Error)
{
    public static CoreResponse Parse(string json)
    {
        var root = JsonNode.Parse(json) as JsonObject
            ?? throw new InvalidOperationException("核心返回不是 JSON object");
        var ok = root["ok"]?.GetValue<bool>() ?? false;
        var exit = root["exit"]?.GetValue<int>() ?? 1;
        var error = root["error"] as JsonObject;
        var parsedError = error is null
            ? null
            : new CoreError(
                error["code"]?.GetValue<string>() ?? "NF-E-005",
                error["message"]?.GetValue<string>() ?? "unknown",
                error["fix"]?.GetValue<string>() ?? "",
                error["exit"]?.GetValue<int>() ?? exit);
        return new CoreResponse(ok, exit, root["result"]?.DeepClone(), parsedError);
    }
}

/// <summary>Rust nf-app-core 的 C ABI 客户端；不复制业务语义。</summary>
public sealed class CoreClient : IDisposable
{
    private delegate IntPtr CallFn(IntPtr reqJson);
    private delegate void FreeFn(IntPtr ptr);
    private delegate IntPtr AbiFn();

    private readonly IntPtr _library;
    private readonly CallFn _call;
    private readonly FreeFn _free;
    private readonly AbiFn _abiVersion;

    private CoreClient(IntPtr library, CallFn call, FreeFn free, AbiFn abiVersion)
    {
        _library = library;
        _call = call;
        _free = free;
        _abiVersion = abiVersion;
    }

    public static CoreClient Load(string libraryPath)
    {
        var handle = NativeLibrary.Load(libraryPath);
        var call = Marshal.GetDelegateForFunctionPointer<CallFn>(NativeLibrary.GetExport(handle, "nf_app_core_call"));
        var free = Marshal.GetDelegateForFunctionPointer<FreeFn>(NativeLibrary.GetExport(handle, "nf_app_core_free"));
        var abi = Marshal.GetDelegateForFunctionPointer<AbiFn>(NativeLibrary.GetExport(handle, "nf_app_core_abi_version"));
        return new CoreClient(handle, call, free, abi);
    }

    public string AbiVersion()
    {
        var ptr = _abiVersion();
        return ptr == IntPtr.Zero ? "" : Marshal.PtrToStringUTF8(ptr) ?? "";
    }

    public CoreResponse Call(string op, JsonObject payload)
    {
        var request = new JsonObject { ["op"] = op, ["in"] = payload.DeepClone() }.ToJsonString();
        var bytes = Encoding.UTF8.GetBytes(request);
        var requestPtr = Marshal.AllocHGlobal(bytes.Length + 1);
        try
        {
            Marshal.Copy(bytes, 0, requestPtr, bytes.Length);
            Marshal.WriteByte(requestPtr, bytes.Length, 0);
            var resultPtr = _call(requestPtr);
            if (resultPtr == IntPtr.Zero)
            {
                return new CoreResponse(false, 4, null, new CoreError("NF-E-005", "核心返回 NULL", "查看 core stderr", 4));
            }
            try
            {
                var json = Marshal.PtrToStringUTF8(resultPtr) ?? "";
                return CoreResponse.Parse(json);
            }
            finally
            {
                _free(resultPtr);
            }
        }
        finally
        {
            Marshal.FreeHGlobal(requestPtr);
        }
    }

    public void Dispose() => NativeLibrary.Free(_library);
}
