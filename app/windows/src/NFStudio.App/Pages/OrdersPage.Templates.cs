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
        var batchListText = UxText.Get("UxCode_Orders_BatchListButton");
        BatchListButton.Content = batchListText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(BatchListButton, batchListText);
    }

    private void OnTemplateList(object sender, RoutedEventArgs e)
    {
        var bridge = _svc.ProductionTemplates;
        if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_TemplateBridgeUnavailable")); return; }
        var response = bridge.ListTemplates();
        if (!response.Ok) { ShowStatus(UxText.ErrorStatus(response.Error?.Code ?? "", response.Error?.Message ?? "", response.Error?.Fix ?? "")); return; }
        var choices = ProductionTemplateService.ReadChoices(response);
        var names = choices.Select(c => c.Name + " · " + c.Id + " · v" + c.Version + " · " + c.Status).ToList();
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
        var choices = ProductionTemplateService.ReadChoices(response).Select(c => (c.Id, Label: c.Name + " · " + c.Id + " · v" + c.Version)).ToList();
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
        var orderId = ProductionTemplateService.InstantiatedOrderId(made);
        ShowStatus(orderId.Length > 0 ? UxText.Format("UxCode_Orders_TemplateInstantiatedFormat", orderId) : UxText.Get("UxCode_Orders_TemplateInstantiated"));
    }

    private void OnDeliveryFormChanged(object sender, SelectionChangedEventArgs e)
    {
        if (DeliveryFormBox.SelectedItem is string id) NFStudio.App.Core.AppSettings.SetLastDeliveryFormId(id);
    }

    private void OnBatchList(object sender, RoutedEventArgs e)
    {
        var bridge = _svc.OrderBatches;
        if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_BatchBridgeUnavailable")); return; }
        var response = bridge.ListBatches();
        if (!response.Ok) { ShowStatus(UxText.ErrorStatus(response.Error?.Code ?? "", response.Error?.Message ?? "", response.Error?.Fix ?? "")); return; }
        var rows = OrderBatchService.ReadSummaries(response);
        var labels = rows.Select(r => UxText.Format("UxCode_Orders_BatchListRowFormat", r.Id, r.Total, r.Succeeded, r.Failed, r.Queued)).ToList();
        ShowStatus(labels.Count == 0 ? UxText.Get("UxCode_Orders_BatchListEmpty") : UxText.Format("UxCode_Orders_BatchListStatusFormat", labels.Count, string.Join("；", labels)));
    }

}
