using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class OrderDetailPage
{
    private void Load() => Load(_svc.Orders, _svc.Error);
    private void Load(IOrdersService? orders, string? coreError)
    {
        ClearLists();
        _detailVm = null;
        ShowLoading();
        if (orders is null)
        {
            StatusText.Text = OrderPageText.CoreNotReady(coreError);
            ShowReadFailure(PageStates.OrderDetailCoreNotReady(coreError));
            return;
        }
        if (string.IsNullOrWhiteSpace(_path))
        {
            StatusText.Text = OrderPageText.NoOrderPath;
            ShowReadFailure(PageStates.OrderDetailNoPath());
            return;
        }
        var vm = new OrderDetailViewModel(orders);
        vm.Load(_path);
        _detailVm = vm;
        if (vm.State != OrderUiState.Loaded || vm.View is null)
        {
            StatusText.Text = vm.ErrorMessage ?? OrderPageText.UnknownReadFailure;
            ShowReadFailure(PageStates.OrderDetailReadFailed(vm.ErrorMessage, vm.ErrorFix));
            return;
        }
        ShowDetail(vm);
    }

    private async Task CopyAddressAsync()
    {
        var lease = PageOps.Begin();
        var text = OrderPageText.CopyAddressText(AddressText.Text);
        if (text.Length == 0) { CopyAddressStatusText.Text = OrderPageText.NoAddressToCopy; return; }
        Exception? lastCopyError = null;
        for (var copyAttempt = 0; copyAttempt < 3; copyAttempt++)
        {
            try
            {
                var pkg = new Windows.ApplicationModel.DataTransfer.DataPackage();
                pkg.SetText(text);
                Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(pkg);
                if (!PageOps.IsCurrent(lease)) return;
                CopyAddressStatusText.Text = OrderPageText.Copied(text);
                return;
            }
            catch (Exception ex)
            {
                lastCopyError = ex;
                // A-05: don't block the UI thread; abort retry waits when the page is left.
                try { await Task.Delay(120, lease.Token); }
                catch (OperationCanceledException) { return; }
            }
        }
        if (!PageOps.IsCurrent(lease)) return;
        var copyMsg = lastCopyError?.Message;
        if (string.IsNullOrWhiteSpace(copyMsg)) copyMsg = lastCopyError?.GetType().Name + " 0x" + (lastCopyError?.HResult ?? 0).ToString("X8");
        CopyAddressStatusText.Text = OrderPageText.CopyFailed(copyMsg ?? "");
    }
}
