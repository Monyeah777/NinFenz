using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class OrdersPage : Page
{
    private List<ProductionOrderSummary> _rows = new();

    public OrdersPage()
    {
        InitializeComponent();
        Refresh();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private void OnOrderKeyDown(object sender, Microsoft.UI.Xaml.Input.KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter && OrderList.SelectedIndex >= 0)
        {
            var idx = OrderList.SelectedIndex;
            if (idx < _rows.Count)
            {
                e.Handled = true;
                Frame.Navigate(typeof(OrderDetailPage), _rows[idx].Path);
            }
        }
    }

    private void OnOrderClick(object sender, ItemClickEventArgs e)
    {
        var text = e.ClickedItem as string;
        var idx = OrderList.Items.IndexOf(text);
        if (idx >= 0 && idx < _rows.Count)
            Frame.Navigate(typeof(OrderDetailPage), _rows[idx].Path);
    }

    private void OnNewOrder(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Orders;
        if (svc is null)
        {
            StatusText.Text = "核心尚未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        var res = svc.CreateDraft(NewTitleBox.Text ?? "");
        if (!res.Ok)
        {
            StatusText.Text = "新建失败：" + (res.Error?.Message ?? "未知错误");
            return;
        }
        var path = res.Result?["path"]?.GetValue<string>() ?? "";
        NewTitleBox.Text = "";
        Refresh();
        if (path.Length > 0) Frame.Navigate(typeof(OrderDetailPage), path);
    }

    private void Refresh()
    {
        _rows = new List<ProductionOrderSummary>();
        OrderList.Items.Clear();
        InvalidText.Text = "";
        var svc = AppServices.Orders;
        if (svc is null)
        {
            StatusText.Text = "核心尚未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        var list = svc.List();
        _rows.AddRange(list.Items);
        foreach (var row in _rows)
            OrderList.Items.Add("● " + row.State + " · " + row.Title + " · " + row.Id + " · r" + row.Revision + " · 下一步 " + row.NextAction + " · " + row.UpdatedAt);
        var invalidPart = list.Invalid.Count > 0 ? "；" + list.Invalid.Count + " 个文件无效" : "";
        StatusText.Text = list.Items.Count == 0
            ? "还没有生产单。输入标题后点「新建生产单」；空草稿会先进入 draft。" + invalidPart
            : "共 " + list.Items.Count + " 张生产单" + invalidPart;
        if (list.Invalid.Count > 0)
            InvalidText.Text = "无效文件：" + string.Join(" | ", list.Invalid.Select(x => x.File + ": " + x.Message));
    }
}
