using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace NFStudio.CoreClient;

/// <summary>
/// Low-level core loader diagnostics bridge to the WinUI resw catalog. The App host
/// installs UxText.Get at startup; CoreClient tests install a resw-backed lookup too.
/// A missing lookup or key returns the key itself (never a hidden Chinese literal).
/// </summary>
public static class CoreClientText
{
    public static Func<string, string>? Lookup { get; set; }

    public static string Get(string key)
    {
        var value = Lookup?.Invoke(key);
        return string.IsNullOrEmpty(value) ? key : value;
    }

    public static string Format(string key, params object?[] args) =>
        string.Format(System.Globalization.CultureInfo.CurrentCulture, Get(key), args);
}

/// <summary>A-08：CoreError 的结构化失败类别，页面据此决定提示/重试/是否可继续。</summary>
public enum FailureKind
{
    Validation,
    Usage,
    PermissionDenied,
    DependencyMissing,
    Conflict,
    Cancelled,
    Transient,
    Internal,
    Unknown,
}

public sealed record CoreError(string Code, string Message, string Fix, int Exit, string? Path = null)
{
    /// <summary>按核心的 exit 约定 + 可识别的错误码族归类。</summary>
    public FailureKind Kind
    {
        get
        {
            var c = Code.ToUpperInvariant();
            if (c.Contains("CANCEL") || c.Contains("ABORT")) return FailureKind.Cancelled;
            if (c.Contains("TIMEOUT") || c.Contains("LOCK") || c.Contains("BUSY")) return FailureKind.Transient;
            if (c.Contains("CONFLICT")) return FailureKind.Conflict;
            return Exit switch
            {
                1 => FailureKind.Validation,
                2 => FailureKind.Usage,
                3 => FailureKind.PermissionDenied,
                4 => FailureKind.DependencyMissing,
                > 4 => FailureKind.Internal,
                _ => FailureKind.Unknown,
            };
        }
    }

    /// <summary>仅超时/锁等暂时性失败与取消可重试；权限/校验类重试无意义。</summary>
    public bool Retryable => Kind is FailureKind.Transient or FailureKind.Cancelled;
}

public sealed record CoreResponse(bool Ok, int Exit, JsonNode? Result, CoreError? Error)
{
    /// <summary>结构化结果（JSON object）。页面读写 Result 的键入别名，不改变信封。</summary>
    public JsonObject? StructuredContent => Result as JsonObject;

    public static CoreResponse Parse(string json)
    {
        var root = JsonNode.Parse(json) as JsonObject
            ?? throw new InvalidOperationException(CoreClientText.Get("UxCode_CoreB_CoreClient_001"));
        var ok = root["ok"]?.GetValue<bool>() ?? false;
        var exit = root["exit"]?.GetValue<int>() ?? 1;
        var error = root["error"] as JsonObject;
        var parsedError = error is null
            ? null
            : new CoreError(
                error["code"]?.GetValue<string>() ?? "NF-E-005",
                error["message"]?.GetValue<string>() ?? "unknown",
                error["fix"]?.GetValue<string>() ?? "",
                error["exit"]?.GetValue<int>() ?? exit,
                error["path"] is JsonValue pathValue && pathValue.TryGetValue<string>(out var pathText) ? pathText : null);
        // Detach the result subtree instead of deep-cloning the whole result DOM (order-list returns 1,000 rows).
        // The local root is discarded immediately, so no other reference can observe the detached node.
        JsonNode? result = null;
        if (root.ContainsKey("result")) root.Remove("result", out result);
        return new CoreResponse(ok, exit, result, parsedError);
    }
}

/// <summary>Rust nf-app-core 的 C ABI 客户端；不复制业务语义。</summary>
public sealed class CoreClient : IDisposable
{
    private delegate IntPtr CallFn(IntPtr reqJson);
    private delegate void FreeFn(IntPtr ptr);
    private delegate IntPtr AbiFn();

    // Dispose rejects new callers immediately. SafeHandle keeps all exports mapped
    // until the last in-flight call has finished using and freeing native memory.
    private sealed class ModuleHandle : SafeHandle
    {
        internal ModuleHandle(IntPtr module) : base(IntPtr.Zero, true) => SetHandle(module);
        public override bool IsInvalid => handle == IntPtr.Zero;
        protected override bool ReleaseHandle()
        {
            NativeLibrary.Free(handle);
            return true;
        }
    }

    private readonly ModuleHandle _library;
    private readonly CallFn _call;
    private readonly FreeFn _free;
    private readonly AbiFn _abiVersion;
    private int _disposed;

    public string LibraryPath { get; }

    private CoreClient(string libraryPath, IntPtr library, CallFn call, FreeFn free, AbiFn abiVersion)
    {
        LibraryPath = libraryPath;
        _library = new ModuleHandle(library);
        _call = call;
        _free = free;
        _abiVersion = abiVersion;
    }

    /// <summary>加载并绑定三个导出。全路径校验 → TryLoad → 导出存在性校验；任一步失败都先 Free 库句柄。</summary>
    public static CoreClient Load(string libraryPath)
    {
        if (string.IsNullOrWhiteSpace(libraryPath))
            throw new ArgumentException(CoreClientText.Get("UxCode_CoreB_CoreClient_002"), nameof(libraryPath));
        var full = Path.GetFullPath(libraryPath);
        if (!File.Exists(full))
            throw new FileNotFoundException(CoreClientText.Get("UxCode_CoreB_CoreClient_003") + full, full);
        if (!NativeLibrary.TryLoad(full, out var handle) || handle == IntPtr.Zero)
            throw new BadImageFormatException(CoreClientText.Get("UxCode_CoreB_CoreClient_004") + full);
        try
        {
            var call = Bind<CallFn>(handle, "nf_app_core_call");
            var free = Bind<FreeFn>(handle, "nf_app_core_free");
            var abi = Bind<AbiFn>(handle, "nf_app_core_abi_version");
            return new CoreClient(full, handle, call, free, abi);
        }
        catch
        {
            NativeLibrary.Free(handle);
            throw;
        }
    }

    private static T Bind<T>(IntPtr handle, string exportName) where T : Delegate
    {
        if (!NativeLibrary.TryGetExport(handle, exportName, out var fn) || fn == IntPtr.Zero)
            throw new EntryPointNotFoundException(CoreClientText.Get("UxCode_CoreB_CoreClient_005") + exportName);
        return Marshal.GetDelegateForFunctionPointer<T>(fn);
    }

    public string AbiVersion()
    {
        AcquireModule();
        try
        {
            if (_library.IsInvalid) return "nf-app-core/1"; // managed test transport
            var ptr = _abiVersion();
            return ptr == IntPtr.Zero ? "" : Marshal.PtrToStringUTF8(ptr) ?? "";
        }
        finally { _library.DangerousRelease(); }
    }

    private void AcquireModule()
    {
        var acquired = false;
        try
        {
            _library.DangerousAddRef(ref acquired);
            ObjectDisposedException.ThrowIf(Volatile.Read(ref _disposed) != 0, this);
        }
        catch
        {
            if (acquired) _library.DangerousRelease();
            throw;
        }
    }

    public CoreResponse Call(string op, JsonObject payload)
    {
        AcquireModule();
        try { return CallBound(op, payload); }
        finally { _library.DangerousRelease(); }
    }

    private CoreResponse CallBound(string op, JsonObject payload)
    {
        var opId = CoreOpTrace.NextOpId();
        CoreOpTrace.NotifyStart(opId, op);
        var clock = Stopwatch.StartNew();
        CoreResponse? response = null;
        string? errorCode = null;
        try
        {
            ArgumentNullException.ThrowIfNull(payload);
            // Serialization does not attach the input to a second DOM or detach it from its caller.
            var bytes = JsonSerializer.SerializeToUtf8Bytes(new { op, @in = payload });
            response = InvokeNative(bytes);
            return response;
        }
        catch (Exception ex)
        {
            errorCode = ex.GetType().Name;
            throw;
        }
        finally
        {
            clock.Stop();
            var ok = response is not null && response.Ok;
            var code = errorCode ?? response?.Error?.Code ?? (ok ? "" : "NF-E-005");
            CoreOpTrace.NotifyEnd(opId, op, clock.Elapsed.TotalMilliseconds, ok, code, response?.Exit ?? -1);
        }
    }

    private CoreResponse InvokeNative(byte[] bytes)
    {
        var request = Marshal.AllocHGlobal(checked(bytes.Length + 1));
        try
        {
            Marshal.Copy(bytes, 0, request, bytes.Length);
            Marshal.WriteByte(request, bytes.Length, 0);
            var result = _call(request);
            if (result == IntPtr.Zero)
                return new CoreResponse(false, 4, null, new CoreError("NF-E-005", CoreClientText.Get("UxCode_CoreB_CoreClient_006"), CoreClientText.Get("UxCode_CoreB_CoreClient_007"), 4));
            try { return CoreResponse.Parse(Marshal.PtrToStringUTF8(result) ?? ""); }
            finally { _free(result); }
        }
        finally { Marshal.FreeHGlobal(request); }
    }

    /// <summary>测试用：不加载原生库，用托管 invoker 走同一 Call 观测链（InternalsVisibleTo App.Core.Tests）。</summary>
    internal static CoreClient CreateForTest(Func<string, string?> invoke)
    {
        CallFn call = requestPtr =>
        {
            var request = Marshal.PtrToStringUTF8(requestPtr) ?? "";
            var response = invoke(request) ?? "";
            return Marshal.StringToCoTaskMemUTF8(response);
        };
        FreeFn free = ptr => Marshal.FreeCoTaskMem(ptr);
        AbiFn abi = () => IntPtr.Zero;
        return new CoreClient("test", IntPtr.Zero, call, free, abi);
    }

    /// <summary>幂等释放；已释放后再调用会得到 ObjectDisposedException 而不是访问已卸载的导出。</summary>
    public void Dispose()
    {
        if (Interlocked.Exchange(ref _disposed, 1) != 0) return;
        _library.Dispose();
    }
}
