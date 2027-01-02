using System;
using System.IO;
using NFStudio.CoreClient;
using Xunit;

namespace NFStudio.CoreClient.Tests;

public sealed class CoreClientCoverageTests
{
    private sealed class RecordingObserver : ICoreOpObserver
    {
        public int Starts;
        public int Ends;
        public string LastOp = "";
        public bool Throw;

        public void OnOpStart(string opId, string op, string opName)
        {
            if (Throw) throw new InvalidOperationException("boom");
            Starts++;
            LastOp = op;
        }

        public void OnOpEnd(string opId, string op, string opName, double durationMs, bool ok, string errorCode, int exit)
        {
            if (Throw) throw new InvalidOperationException("boom");
            Ends++;
            LastOp = op;
        }
    }

    [Fact]
    public void TextLookupFallbackAndFormat()
    {
        var saved = CoreClientText.Lookup;
        try
        {
            CoreClientText.Lookup = null;
            Assert.Equal("key", CoreClientText.Get("key"));
            CoreClientText.Lookup = _ => "";
            Assert.Equal("key", CoreClientText.Get("key"));
            CoreClientText.Lookup = _ => "n={0}";
            Assert.Equal("n={0}", CoreClientText.Get("key"));
            Assert.Equal("n=7", CoreClientText.Format("key", 7));
        }
        finally
        {
            CoreClientText.Lookup = saved;
        }
    }

    [Theory]
    [InlineData("NF-CANCEL-1", 1, FailureKind.Cancelled, true)]
    [InlineData("X-ABORT-2", 2, FailureKind.Cancelled, true)]
    [InlineData("NF-TIMEOUT", 1, FailureKind.Transient, true)]
    [InlineData("NF-LOCK", 0, FailureKind.Transient, true)]
    [InlineData("NF-BUSY", 9, FailureKind.Transient, true)]
    [InlineData("NF-CONFLICT", 1, FailureKind.Conflict, false)]
    [InlineData("NF-E-001", 1, FailureKind.Validation, false)]
    [InlineData("NF-E-002", 2, FailureKind.Usage, false)]
    [InlineData("NF-E-003", 3, FailureKind.PermissionDenied, false)]
    [InlineData("NF-E-004", 4, FailureKind.DependencyMissing, false)]
    [InlineData("NF-E-005", 5, FailureKind.Internal, false)]
    [InlineData("NF-E-000", 0, FailureKind.Unknown, false)]
    public void CoreErrorKindsAndRetryable(string code, int exit, FailureKind kind, bool retryable)
    {
        var err = new CoreError(code, "m", "f", exit);
        Assert.Equal(kind, err.Kind);
        Assert.Equal(retryable, err.Retryable);
    }

    [Fact]
    public void ParseDefaultsPathAndStructuredContent()
    {
        var withPath = CoreResponse.Parse("""{"error":{"message":"m","fix":"f","path":"a/b","exit":9}}""");
        Assert.False(withPath.Ok);
        Assert.Equal(1, withPath.Exit);
        Assert.Equal("NF-E-005", withPath.Error?.Code);
        Assert.Equal("m", withPath.Error?.Message);
        Assert.Equal("f", withPath.Error?.Fix);
        Assert.Equal(9, withPath.Error?.Exit);
        Assert.Equal("a/b", withPath.Error?.Path);
        Assert.Null(withPath.StructuredContent);
        var arrayResult = CoreResponse.Parse("""{"ok":true,"exit":0,"result":[1,2]}""");
        Assert.Null(arrayResult.StructuredContent);
        var objResult = CoreResponse.Parse("""{"ok":true,"exit":0,"result":{"a":1}}""");
        Assert.NotNull(objResult.StructuredContent);
        Assert.Throws<InvalidOperationException>(() => CoreResponse.Parse("[]"));
    }

    [Fact]
    public void TraceWithoutObserver()
    {
        var saved = CoreOpTrace.Observer;
        try
        {
            CoreOpTrace.Observer = null;
            CoreOpTrace.NotifyStart("op-1", "catalog");
            CoreOpTrace.NotifyEnd("op-1", "catalog", 1.0, true, "", 0);
            Assert.StartsWith("op-", CoreOpTrace.NextOpId());
        }
        finally
        {
            CoreOpTrace.Observer = saved;
        }
    }

    [Fact]
    public void TraceObserverAndSwallowedFailures()
    {
        var saved = CoreOpTrace.Observer;
        var observer = new RecordingObserver();
        try
        {
            CoreOpTrace.Observer = observer;
            CoreOpTrace.NotifyStart("op-2", "catalog");
            CoreOpTrace.NotifyEnd("op-2", "catalog", 2.0, false, "NF-E-005", 4);
            Assert.Equal(1, observer.Starts);
            Assert.Equal(1, observer.Ends);
            Assert.Equal("catalog", observer.LastOp);
            observer.Throw = true;
            CoreOpTrace.NotifyStart("op-3", "catalog");
            CoreOpTrace.NotifyEnd("op-3", "catalog", 3.0, true, "", 0);
        }
        finally
        {
            CoreOpTrace.Observer = saved;
        }
    }

    [Fact]
    public void LoadRejectsBadInputs()
    {
        Assert.Throws<ArgumentException>(() => CoreClient.Load(" "));
        var missing = Path.Combine(Path.GetTempPath(), "nf-missing-" + Guid.NewGuid().ToString("N") + ".dll");
        Assert.Throws<FileNotFoundException>(() => CoreClient.Load(missing));
        var bad = Path.Combine(AppContext.BaseDirectory, "nf-bad-" + Guid.NewGuid().ToString("N") + ".dll");
        File.WriteAllText(bad, "not a native library");
        try
        {
            Assert.Throws<BadImageFormatException>(() => CoreClient.Load(bad));
        }
        finally
        {
            File.Delete(bad);
        }
    }

    [Fact]
    public void LoadRejectsLibraryWithoutCoreExports()
    {
        var kernel32 = Path.Combine(Environment.SystemDirectory, "kernel32.dll");
        Assert.True(File.Exists(kernel32));
        Assert.Throws<EntryPointNotFoundException>(() => CoreClient.Load(kernel32));
    }
}