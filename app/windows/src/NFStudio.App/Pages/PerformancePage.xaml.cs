using System.Diagnostics;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class PerformancePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public PerformancePage()
    {
        InitializeComponent();
    }

    private void OnMeasure(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var dir = Path.Combine(Path.GetTempPath(), "nf-perf-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        var file = Path.Combine(dir, "input.md");
        AtomicFile.WriteAllText(file, "# Perf\n\n" + string.Join(" ", Enumerable.Repeat("Body", 200)));
        var watch = Stopwatch.StartNew();
        var workbench = new ProductionWorkbench(new ProductionService(_svc.Workbench.Require().Client));
        var imported = workbench.Import(file);
        var built = imported && workbench.Build();
        var outDir = Path.Combine(dir, "out");
        Directory.CreateDirectory(outDir);
        var exported = built && workbench.Export(outDir, "md");
        watch.Stop();
        StatusText.Text = $"{(imported ? "import ok" : "import fail")} · {(built ? "build ok" : "build fail")} · {(exported ? "export ok" : "export fail")} · {watch.ElapsedMilliseconds} ms";
    }
}
