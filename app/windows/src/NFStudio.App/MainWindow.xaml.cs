using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Pages;

namespace NFStudio.App;

public sealed partial class MainWindow : Window
{
    private string _mode = "Expert";

    public MainWindow()
    {
        InitializeComponent();
        ModeBox.SelectedIndex = 2;
        ModeBox.SelectionChanged += OnModeChanged;
        ApplyMode("Expert");
        // 验收/审计面是可选面：设置里打开才出现在导航里（默认关闭，门禁仍在后台静默跑）。
        AppSettings.Changed += () => ApplyMode(_mode);
        VersionText.Text = BuildInfo.Display;
        ContentFrame.Navigate(typeof(ImportPage));
    }

    private void OnSearch(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SearchPage));
    private void OnCommands(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CommandPalettePage));
    private void OnCommandAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        ContentFrame.Navigate(typeof(CommandPalettePage));
        args.Handled = true;
    }
    private void OnLibrary(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(LibraryPage));
    private void OnNewWindow(object sender, RoutedEventArgs e) => App.OpenWindow();

    private void OnImport(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ImportPage));
    private void OnEditor(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(EditorPage));
    private void OnReader(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ReaderPage));
    private void OnOutline(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(OutlinePage));
    private void OnBlocks(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BlocksPage));
    private void OnExport(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ExportPage));
    private void OnBatch(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BatchPage));
    private void OnRecipes(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(RecipePage));
    private void OnPacks(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PackPage));
    private void OnWorkbench(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(WorkbenchPage));
    private void OnIade(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(IadePage));
    private void OnValidate(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ValidationPage));
    private void OnSecurity(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SecurityPage));
    private void OnMerge(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MergePage));
    private void OnIncremental(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(IncrementalPage));

    private void OnModeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (ModeText is null || CCOSNav is null) return;
        ApplyMode((ModeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "Expert");
    }

    private void ApplyMode(string mode)
    {
        _mode = mode;
        var quick = mode == "Quick";
        var expert = mode == "Expert";
        var advanced = new[] { PacksNav, BatchNav, RecipesNav, SearchNav, CommandsNav, BoardNav, PerfNav, StyleNav, ShareNav, BackupNav };
        var expertOnly = new[] { CCOSNav, IADENav, AgentNav, MergeNav, IncrementalNav, AINav, TranslateNav };
        foreach (var button in advanced) button.Visibility = quick ? Visibility.Collapsed : Visibility.Visible;
        foreach (var button in expertOnly) button.Visibility = expert ? Visibility.Visible : Visibility.Collapsed;
        // 验收/审计面：默认关闭；打开后才显示（与 Quick/Studio/Expert 无关）。
        foreach (var button in new[] { ValidateNav })
            button.Visibility = AppSettings.ShowAuditSurface ? Visibility.Visible : Visibility.Collapsed;
        var abi = AppServices.Ensure() ? AppServices.Workbench!.AbiVersion : "unavailable";
        ModeText.Text = mode + " 模式；核心 ABI " + abi + "；同一草稿，切换不丢状态。";
    }

    private void OnAi(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AiPage));
    private void OnTranslate(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(TranslatePage));
    private void OnAgent(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AgentPage));
    private void OnCcos(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CcosPage));
    private void OnBoard(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BoardPage));
    private void OnPerf(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PerformancePage));
    private void OnStyle(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(StylePage));
    private void OnShare(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SharePage));
    private void OnPortable(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PortablePage));
    private void OnMigration(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MigrationPage));
    private void OnDelivery(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(DeliveryPage));
    private void OnBackup(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BackupPage));
    private void OnSettings(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SettingsPage));
}
