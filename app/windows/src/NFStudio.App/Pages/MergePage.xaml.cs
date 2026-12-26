using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class MergePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public MergePage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.MergeTitle;
    }

    private void OnMerge(object sender, RoutedEventArgs e)
    {
        try
        {
            var left = File.ReadAllText(LeftBox.Text.Trim());
            var right = File.ReadAllText(RightBox.Text.Trim());
            var merged = new NFStudio.App.Core.MergeService().Merge(left, right);
            AtomicFile.WriteAllText(OutBox.Text.Trim(), merged);
            StatusText.Text = UxText.Format("UxCode_Merge_MergedToFormat", OutBox.Text.Trim());
        }
        catch (Exception ex)
        {
            StatusText.Text = UxText.Format("UxCode_Merge_FailedFormat", ex.Message);
        }
    }
}
