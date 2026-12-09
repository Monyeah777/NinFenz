using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class MergePage : Page
{
    public MergePage()
    {
        InitializeComponent();
    }

    private void OnMerge(object sender, RoutedEventArgs e)
    {
        try
        {
            var left = File.ReadAllText(LeftBox.Text.Trim());
            var right = File.ReadAllText(RightBox.Text.Trim());
            var merged = new NFStudio.App.Core.MergeService().Merge(left, right);
            File.WriteAllText(OutBox.Text.Trim(), merged);
            StatusText.Text = "已合并到 " + OutBox.Text.Trim();
        }
        catch (Exception ex)
        {
            StatusText.Text = "合并失败：" + ex.Message;
        }
    }
}
