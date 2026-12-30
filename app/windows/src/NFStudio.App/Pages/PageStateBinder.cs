using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Controls;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

/// <summary>UX P0-5 收口：页面原有 ErrorText 接到共享 StateView；清空错误即隐藏，重新出现即再展示。</summary>
internal static class PageStateBinder
{
    public static void Pause(StateView loading, ContentControl region, bool hasSnapshot, TextBlock status)
    {
        loading.Hide();
        region.Visibility = hasSnapshot ? Visibility.Visible : Visibility.Collapsed;
        region.IsEnabled = false;
        if (hasSnapshot) status.Text = UxText.Get("UxCode_Polish_Previous");
    }

    public static void Resume(StateView loading, StateView error, ContentControl region, string key)
    {
        region.Tag = key;
        region.IsEnabled = true;
        region.Visibility = Visibility.Visible;
        loading.Hide();
        error.Hide();
    }

    private static readonly System.Runtime.CompilerServices.ConditionalWeakTable<TextBlock, StateView> Bound = new();

    public static void BindError(StateView stateView, TextBlock errorText)
    {
        void Sync()
        {
            var detail = errorText.Text;
            if (string.IsNullOrWhiteSpace(detail))
            {
                if (stateView.State is not null) stateView.Hide();
                return;
            }
            stateView.Show(PageStates.OperationFailed(detail));
        }

        if (!Bound.TryGetValue(errorText, out _))
        {
            Bound.Add(errorText, stateView);
            errorText.RegisterPropertyChangedCallback(TextBlock.TextProperty, (_, _) => Sync());
        }
        Sync();
    }
}
