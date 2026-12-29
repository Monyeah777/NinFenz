using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class OrdersPage
{
    private void InitializeTemplateListButton()
    {
        var templateListText = UxText.Get("UxCode_Orders_TemplateListButton");
        TemplateListButton.Content = templateListText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(TemplateListButton, templateListText);
        var saveTemplateText = UxText.Get("UxCode_Orders_TemplateSaveButton");
        SaveTemplateButton.Content = saveTemplateText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(SaveTemplateButton, saveTemplateText);
        var instantiateText = UxText.Get("UxCode_Orders_TemplateInstantiateButton");
        TemplateInstantiateButton.Content = instantiateText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(TemplateInstantiateButton, instantiateText);
    }

    private void OnTemplateList(object sender, RoutedEventArgs e)
    {
        var bridge = _svc.ProductionTemplates;
        if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_TemplateBridgeUnavailable")); return; }
        var response = bridge.ListTemplates();
        if (!response.Ok) { ShowStatus(UxText.ErrorStatus(response.Error?.Code ?? "", response.Error?.Message ?? "", response.Error?.Fix ?? "")); return; }
        var names = new List<string>();
        try
        {
            using var doc = System.Text.Json.JsonDocument.Parse(response.Result?.ToJsonString() ?? "{}");
            if (doc.RootElement.TryGetProperty("templates", out var rows) && rows.ValueKind == System.Text.Json.JsonValueKind.Array)
            {
                foreach (var row in rows.EnumerateArray())
                {
                    var name = row.TryGetProperty("name", out var n) ? n.GetString() ?? "" : "";
                    var id = row.TryGetProperty("id", out var i) ? i.GetString() ?? "" : "";
                    var version = row.TryGetProperty("version", out var v) && v.TryGetInt32(out var vv) ? vv : 0;
                    var status = row.TryGetProperty("status", out var st) ? st.GetString() ?? "" : "";
                    names.Add(name + " · " + id + " · v" + version + " · " + status);
                }
            }
        }
        catch (Exception ex) { ShowStatus(ex.Message); return; }
        ShowStatus(names.Count == 0 ? UxText.Get("UxCode_Orders_TemplateListEmpty") : UxText.Format("UxCode_Orders_TemplateListStatusFormat", names.Count, string.Join("；", names)));
    }
    private async void OnSaveTemplate(object sender, RoutedEventArgs e)
    {
        try
        {
            if (_listVm is null || OrderList.SelectedIndex < 0 || OrderList.SelectedIndex >= _listVm.DisplayRows.Count)
            { ShowStatus(UxText.Get("UxCode_Orders_TemplateSaveSelect")); return; }
            var row = _listVm.DisplayRows[OrderList.SelectedIndex];
            var nameBox = new TextBox { Text = row.Title, PlaceholderText = UxText.Get("UxCode_Orders_TemplateNamePlaceholder") };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(nameBox, UxText.Get("UxCode_Orders_TemplateNamePlaceholder"));
            var dialog = new ContentDialog
            {
                XamlRoot = XamlRoot,
                Title = UxText.Get("UxCode_Orders_TemplateSaveDialogTitle"),
                Content = nameBox,
                PrimaryButtonText = UxText.Get("UxCode_Orders_TemplateSavePrimary"),
                CloseButtonText = UxText.Get("UxCode_Orders_TemplateSaveCancel"),
                DefaultButton = ContentDialogButton.Close
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var name = nameBox.Text.Trim();
            if (name.Length == 0) { ShowStatus(UxText.Get("UxCode_Orders_TemplateNameRequired")); return; }
            var bridge = _svc.ProductionTemplates;
            if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_TemplateBridgeUnavailable")); return; }
            var response = bridge.SaveTemplate(row.Id, name);
            ShowStatus(response.Ok ? UxText.Format("UxCode_Orders_TemplateSavedFormat", name) : UxText.ErrorStatus(response.Error?.Code ?? "", response.Error?.Message ?? "", response.Error?.Fix ?? ""));
        }
        catch (Exception ex) { App.ReportUiException(ex, "Orders.SaveTemplate"); }
    }

    private async void OnInstantiateTemplate(object sender, RoutedEventArgs e)
    {
        try { await ShowInstantiateDialogAsync(); }
        catch (Exception ex) { App.ReportUiException(ex, "Orders.InstantiateTemplate"); }
    }

    private async Task ShowInstantiateDialogAsync()
    {
        var bridge = _svc.ProductionTemplates;
        if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_TemplateBridgeUnavailable")); return; }
        var response = bridge.ListTemplates();
        if (!response.Ok) { ShowStatus(UxText.ErrorStatus(response.Error?.Code ?? "", response.Error?.Message ?? "", response.Error?.Fix ?? "")); return; }
        var choices = new List<(string Id, string Label)>();
        try
        {
            using var doc = System.Text.Json.JsonDocument.Parse(response.Result?.ToJsonString() ?? "{}");
            if (doc.RootElement.TryGetProperty("templates", out var rows) && rows.ValueKind == System.Text.Json.JsonValueKind.Array)
                foreach (var row in rows.EnumerateArray())
                {
                    var id = row.GetProperty("id").GetString() ?? "";
                    var name = row.GetProperty("name").GetString() ?? "";
                    var ver = row.GetProperty("version").GetInt32();
                    choices.Add((id, name + " · " + id + " · v" + ver));
                }
        }
        catch (Exception ex) { ShowStatus(ex.Message); return; }
        if (choices.Count == 0) { ShowStatus(UxText.Get("UxCode_Orders_TemplateInstantiateEmpty")); return; }
        var chooser = new ComboBox { ItemsSource = choices.Select(c => c.Label).ToList(), SelectedIndex = 0, Header = UxText.Get("UxCode_Orders_TemplateChooseHeader") };
        var inputs = new TextBox { Text = "{}", PlaceholderText = UxText.Get("UxCode_Orders_TemplateInputsPlaceholder"), AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 72 };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(inputs, UxText.Get("UxCode_Orders_TemplateInputsHeader"));
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Orders_TemplateInputsHelp"), TextWrapping = TextWrapping.Wrap });
        panel.Children.Add(chooser);
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Orders_TemplateInputsHeader") });
        panel.Children.Add(inputs);
        var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Orders_TemplateInstantiateDialogTitle"), Content = panel, PrimaryButtonText = UxText.Get("UxCode_Orders_TemplateInstantiatePrimary"), CloseButtonText = UxText.Get("UxCode_Orders_TemplateSaveCancel"), DefaultButton = ContentDialogButton.Close };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        if (string.IsNullOrWhiteSpace(inputs.Text)) { ShowStatus(UxText.Get("UxCode_Orders_TemplateInputsRequired")); return; }
        var made = bridge.InstantiateTemplate(choices[chooser.SelectedIndex].Id, inputs.Text);
        if (!made.Ok) { ShowStatus(UxText.ErrorStatus(made.Error?.Code ?? "", made.Error?.Message ?? "", made.Error?.Fix ?? "")); return; }
        var orderId = "";
        try
        {
            using var doc = System.Text.Json.JsonDocument.Parse(made.Result?.ToJsonString() ?? "{}");
            if (doc.RootElement.TryGetProperty("order", out var order) && order.TryGetProperty("id", out var oid)) orderId = oid.GetString() ?? "";
        }
        catch { orderId = ""; }
        ShowStatus(orderId.Length > 0 ? UxText.Format("UxCode_Orders_TemplateInstantiatedFormat", orderId) : UxText.Get("UxCode_Orders_TemplateInstantiated"));
    }

    private void OnDeliveryFormChanged(object sender, SelectionChangedEventArgs e)
    {
        if (DeliveryFormBox.SelectedItem is string id) NFStudio.App.Core.AppSettings.SetLastDeliveryFormId(id);
    }

}
