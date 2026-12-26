using System;
using Microsoft.UI.Xaml;

namespace NFStudio.App.Pages;

// UX P0-5 收口：ErrorText 的每次变化同步到共享 StateView；重试回到本页主操作。
public sealed partial class FormTemplatePage
{
    protected override void OnPageStateReady() => PageStateBinder.BindError(ErrorState, ErrorText);

    private void OnErrorStateAction(object? sender, EventArgs e) => OnStartFromTemplate(this, new RoutedEventArgs());
}
