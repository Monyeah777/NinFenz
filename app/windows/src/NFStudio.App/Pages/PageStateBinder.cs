using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Controls;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

/// <summary>UX P0-5 收口：页面原有 ErrorText 接到共享 StateView；清空错误即隐藏，重新出现即再展示。</summary>
internal static class PageStateBinder
{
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

        errorText.RegisterPropertyChangedCallback(TextBlock.TextProperty, (_, _) => Sync());
        Sync();
    }
}
