using System.Diagnostics;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class PerformancePage : Page
{
    public PerformancePage()
    {
        InitializeComponent();
    }

    private void OnMeasure(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var dir = Path.Combine(Path.GetTempPath(), "nf-perf-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        var file = Path.Combine(dir, "input.md");
        File.WriteAllText(file, "# Perf\n\n" + string.Join(" ", Enumerable.Repeat("正文", 200)));
        var watch = Stopwatch.StartNew();
        var workbench = new ProductionWorkbench(new ProductionService(AppServices.Workbench!.Client));
        var imported = workbench.Import(file);
        var built = imported && workbench.Build();
        var exported = built && workbench.Export(Path.Combine(dir, "out"), "md");
        watch.Stop();
        StatusText.Text = $"{(imported ? "import ok" : "import fail")} · {(built ? "build ok" : "build fail")} · {(exported ? "export ok" : "export fail")} · {watch.ElapsedMilliseconds} ms";
    }
}
