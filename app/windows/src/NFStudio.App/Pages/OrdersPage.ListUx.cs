using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Pages;

/// <summary>UX P0-3：Orders 列表工具栏（搜索/状态筛选/排序/计数）与空状态。文案全部来自 typed OrderListViewModel。</summary>
public sealed partial class OrdersPage
{
    private bool _listSyncing;
    private void BindOrderRows(OrderListViewModel vm)
    {
        var selectedPath = (OrderList.SelectedItem as OrderListRow)?.Path;
        OrderList.ItemsSource = vm.DisplayRows;
        if (selectedPath != null)
            OrderList.SelectedItem = vm.DisplayRows.FirstOrDefault(r => r.Path == selectedPath);
    }
    private long _readVersion;
    private DateTimeOffset? _listLoadedAt;

    private async Task RefreshListAsync()
    {
        var version = ++_readVersion;
        var lease = PageOps.Begin();
        await _svc.EnsureAsync();
        if (!PageOps.IsCurrent(lease) || version != _readVersion) return;
        var svc = _svc.Orders;
        if (svc is null)
        {
            if (_listVm == null) ApplyListChrome(null);
            ShowStatus(OrderPageText.CoreNotReady(_svc.Error));
            return;
        }
        if (DeliveryFormBox.Items.Count == 0) LoadDeliveryForms();
        var vm = new OrderListViewModel(svc);
        await PageOps.RunAsync(lease, ct => NFStudio.App.Core.BackgroundWork.Run(() => svc.ListOrders(), ct),
            snapshot =>
            {
                if (version != _readVersion) return;
                if (_listVm is { } previous)
                {
                    vm.SetSearch(previous.SearchText);
                    vm.SetFilter(previous.FilterIndex);
                    vm.SetSort(previous.SortIndex);
                }
                vm.LoadSnapshot(snapshot);
                _listVm = vm;
                _listLoadedAt = DateTimeOffset.Now;
                ApplyList();
            });
    }


    private void ApplyListChrome(OrderListViewModel? vm)
    {
        _listSyncing = true;
        try
        {
            if (vm is null)
            {
                SearchBox.Text = "";
                SearchBox.PlaceholderText = "";
                StatusFilterBox.Header = null;
                StatusFilterBox.ItemsSource = null;
                SortBox.Header = null;
                SortBox.ItemsSource = null;
                ListSummaryText.Text = "";
                ClearFiltersButton.Visibility = Visibility.Collapsed;
                EmptyStatePanel.Visibility = Visibility.Collapsed;
                return;
            }
            SearchBox.PlaceholderText = vm.SearchPlaceholder;
            if (!string.Equals(SearchBox.Text ?? "", vm.SearchText, StringComparison.Ordinal))
                SearchBox.Text = vm.SearchText;
            StatusFilterBox.Header = vm.FilterHeader;
            StatusFilterBox.ItemsSource = vm.FilterOptions;
            StatusFilterBox.SelectedIndex = vm.FilterIndex;
            SortBox.Header = vm.SortHeader;
            SortBox.ItemsSource = vm.SortOptions;
            SortBox.SelectedIndex = vm.SortIndex;
            ListSummaryText.Text = vm.ListSummaryText;
            ClearFiltersButton.Visibility = vm.HasActiveQuery ? Visibility.Visible : Visibility.Collapsed;
            EmptyStatePanel.Visibility = vm.ShowEmptyState ? Visibility.Visible : Visibility.Collapsed;
            EmptyStateGlyph.Text = vm.EmptyStateGlyph;
            EmptyStateTitle.Text = vm.EmptyStateTitle;
            EmptyStateExplain.Text = vm.EmptyStateExplain;
            EmptyStateCta.Content = vm.EmptyStateCtaText;
            EmptyStateCta.Visibility = vm.ShowEmptyState ? Visibility.Visible : Visibility.Collapsed;
        }
        finally
        {
            _listSyncing = false;
        }
    }

    private void OnSearchChanged(object sender, TextChangedEventArgs e)
    {
        if (_listSyncing || _listVm is null) return;
        _listVm.SetSearch(SearchBox.Text ?? "");
        ApplyList();
    }

    private void OnFilterChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_listSyncing || _listVm is null) return;
        _listVm.SetFilter(StatusFilterBox.SelectedIndex);
        ApplyList();
    }

    private void OnSortChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_listSyncing || _listVm is null) return;
        _listVm.SetSort(SortBox.SelectedIndex);
        ApplyList();
    }

    private void OnClearFilters(object sender, RoutedEventArgs e)
    {
        var vm = _listVm;
        if (vm is null) return;
        vm.ClearFilters();
        ApplyList();
    }

    private void HandleEmptyStateCta()
    {
        var vm = _listVm;
        if (vm is null) return;
        if (vm.EmptyAction == OrderListEmptyAction.NewOrder)
        {
            NewTitleBox.Focus(FocusState.Programmatic);
            return;
        }
        vm.ClearFilters();
        ApplyList();
    }

    /// <summary>虚拟化列表回收/复用容器时把 typed 行写进模板控件（全程无 x:Bind 文本资源，避免破坏 i18n 门基线）。</summary>
    private void OnOrderCardChanging(ListViewBase sender, ContainerContentChangingEventArgs args)
    {
        if (args.InRecycleQueue || args.Item is not OrderListRow row) return;
        if (args.ItemContainer.ContentTemplateRoot is not FrameworkElement root) return;
        SetCardText(root, "CardStatusGlyph", row.StatusGlyph);
        SetCardText(root, "CardStatusLabel", row.StatusLabel);
        SetCardText(root, "CardTitle", row.Title);
        SetCardText(root, "CardUpdated", row.UpdatedText);
        SetCardText(root, "CardAction", row.ActionText);
        if (root.FindName("CardSubtitle") is TextBlock subtitle)
        {
            subtitle.Text = row.Subtitle;
            ToolTipService.SetToolTip(subtitle, row.AddressText);
        }
    }

    private static void SetCardText(FrameworkElement root, string name, string text)
    {
        if (root.FindName(name) is TextBlock block) block.Text = text;
    }
}
