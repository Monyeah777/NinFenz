using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ReaderPage : Page
{
    public ReaderPage()
    {
        InitializeComponent();
        BodyText.FontSize = NFStudio.App.Core.StyleSettings.ReaderFontSize;
        BodyText.Text = AppServices.Ensure() && !string.IsNullOrWhiteSpace(AppServices.Workbench!.Markdown)
            ? AppServices.Workbench.Markdown
            : "先导入并装配，再进入 Reader。";
    }
}
