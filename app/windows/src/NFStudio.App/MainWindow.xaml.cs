using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Pages;

namespace NFStudio.App;

public sealed partial class MainWindow : Window
{
    public MainWindow()
    {
        InitializeComponent();
        VersionText.Text = BuildInfo.Display;
        ContentFrame.Navigate(typeof(ImportPage));
    }

    private void OnSearch(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SearchPage));
    private void OnCommands(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CommandPalettePage));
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
    private void OnIade(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(IadePage));
    private void OnValidate(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(ValidationPage));
    private void OnMerge(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(MergePage));
    private void OnIncremental(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(IncrementalPage));

    private void OnAi(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AiPage));
    private void OnTranslate(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(TranslatePage));
    private void OnAgent(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(AgentPage));
    private void OnCcos(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(CcosPage));
    private void OnBoard(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BoardPage));
    private void OnPerf(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(PerformancePage));
    private void OnStyle(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(StylePage));
    private void OnShare(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SharePage));
    private void OnBackup(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(BackupPage));
    private void OnSettings(object sender, RoutedEventArgs e) => ContentFrame.Navigate(typeof(SettingsPage));
}
