using Microsoft.UI.Xaml;

namespace NFStudio.App;

public partial class App : Application
{
    public static Window? MainWindow { get; private set; }
    private static readonly List<Window> Windows = new();
    private Window? _window;

    public App()
    {
        InitializeComponent();
        UnhandledException += (_, args) =>
        {
            try
            {
                var dir = NFStudio.App.Core.HomePaths.DataHome();
                File.AppendAllText(Path.Combine(dir, "workbench-crash.log"), DateTimeOffset.Now + " " + args.Exception + Environment.NewLine);
            }
            catch { }
        };
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        _window = new MainWindow();
        MainWindow = _window;
        Windows.Add(_window);
        _window.Activate();
    }

    public static void OpenWindow()
    {
        var window = new MainWindow();
        Windows.Add(window);
        window.Activate();
    }
}
