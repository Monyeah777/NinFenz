using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class StylePage : Page
{
    public StylePage()
    {
        InitializeComponent();
        FontSlider.Value = StyleSettings.ReaderFontSize;
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        StyleSettings.ReaderFontSize = FontSlider.Value;
        StatusText.Text = "阅读字号：" + FontSlider.Value.ToString("0");
    }
}
