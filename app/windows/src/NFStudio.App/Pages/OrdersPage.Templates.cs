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
        var batchPlanText = UxText.Get("UxCode_Orders_BatchPlanButton");
        BatchPlanButton.Content = batchPlanText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(BatchPlanButton, batchPlanText);
        var batchRunText = UxText.Get("UxCode_Orders_BatchRunButton");
        BatchRunButton.Content = batchRunText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(BatchRunButton, batchRunText);
        var batchRetryText = UxText.Get("UxCode_Orders_BatchRetryButton");
        BatchRetryButton.Content = batchRetryText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(BatchRetryButton, batchRetryText);
        var batchShowText = UxText.Get("UxCode_Orders_BatchShowButton");
        BatchShowButton.Content = batchShowText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(BatchShowButton, batchShowText);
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

    private void OnBatchSourceDragOver(object sender, DragEventArgs e)
    {
        e.AcceptedOperation = Windows.ApplicationModel.DataTransfer.DataPackageOperation.Copy;
    }

    private async void OnBatchSourceDrop(object sender, DragEventArgs e)
    {
        try
        {
            if (sender is not TextBox box || !e.DataView.Contains(Windows.ApplicationModel.DataTransfer.StandardDataFormats.StorageItems)) return;
            var items = await e.DataView.GetStorageItemsAsync();
            var file = items.OfType<Windows.Storage.StorageFile>().FirstOrDefault(f => f.FileType.Equals(".csv", StringComparison.OrdinalIgnoreCase) || f.FileType.Equals(".json", StringComparison.OrdinalIgnoreCase));
            if (file is null) { ShowStatus(UxText.Get("UxCode_Orders_BatchDropUnsupported")); return; }
            box.Text = file.Path;
            ShowStatus(UxText.Format("UxCode_Orders_BatchSourceChosenFormat", Path.GetFileName(file.Path)));
        }
        catch (Exception ex) { App.ReportUiException(ex, "Orders.BatchSourceDrop"); }
    }

    private Button MakeBatchSourceButton(TextBox target)
    {
        var button = new Button { Content = UxText.Get("UxCode_Orders_BatchBrowseButton"), Tag = target };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, UxText.Get("UxCode_Orders_BatchBrowseButton"));
        button.Click += OnBatchSourceBrowse;
        return button;
    }

    private async void OnBatchSourceBrowse(object sender, RoutedEventArgs e)
    {
        try
        {
            if (sender is not Button { Tag: TextBox box }) return;
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".csv");
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is not null) { box.Text = file.Path; ShowStatus(UxText.Format("UxCode_Orders_BatchSourceChosenFormat", Path.GetFileName(file.Path))); }
        }
        catch (Exception ex) { App.ReportUiException(ex, "Orders.BatchSourceBrowse"); }
    }

    private bool _loadingDeliveryForms;

    private void SelectRememberedDeliveryForm()
    {
        var remembered = DeliveryFormBox.Items.IndexOf(NFStudio.App.Core.AppSettings.LastDeliveryFormId);
        _loadingDeliveryForms = true;
        try { DeliveryFormBox.SelectedIndex = Math.Max(0, remembered); }
        finally { _loadingDeliveryForms = false; }
        DeliveryMemoryHint.Text = remembered >= 0 ? UxText.Get("UxCode_Orders_DeliveryMemoryUsed") : "";
    }

    private void OnDeliveryFormChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loadingDeliveryForms) return;
        if (DeliveryFormBox.SelectedItem is string id)
        {
            NFStudio.App.Core.AppSettings.SetLastDeliveryFormId(id);
            DeliveryMemoryHint.Text = "";
        }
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

    private async void OnBatchPlan(object sender, RoutedEventArgs e)
    {
        try { await ShowBatchPlanDialogAsync(); }
        catch (Exception ex) { App.ReportUiException(ex, "Orders.BatchPlan"); }
    }

    private async Task ShowBatchPlanDialogAsync(string templateId = "", string source = "", string mapping = "", string versionText = "")
    {
        var bridge = _svc.OrderBatches;
        if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_BatchBridgeUnavailable")); return; }
        var templateBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchPlanTemplateHeader"), PlaceholderText = "pt_...", Text = templateId };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(templateBox, UxText.Get("UxCode_Orders_BatchPlanTemplateHeader"));
        var sourceBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchPlanSourceHeader"), PlaceholderText = "inputs.csv / sources.json", Text = source };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(sourceBox, UxText.Get("UxCode_Orders_BatchPlanSourceHeader")); sourceBox.AllowDrop = true; sourceBox.DragOver += OnBatchSourceDragOver; sourceBox.Drop += OnBatchSourceDrop;
        var mappingBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchPlanMappingHeader"), PlaceholderText = "[{\"column\":\"title\",\"slot\":\"SLOT-01\"}]", AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 72, Text = mapping };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(mappingBox, UxText.Get("UxCode_Orders_BatchPlanMappingHeader"));
        var versionBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchPlanVersionHeader"), PlaceholderText = UxText.Get("UxCode_Orders_BatchPlanVersionHeader"), Text = versionText };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(versionBox, UxText.Get("UxCode_Orders_BatchPlanVersionHeader"));
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Orders_BatchPlanHelp"), TextWrapping = TextWrapping.Wrap });
        var sourceRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 }; sourceRow.Children.Add(sourceBox); sourceRow.Children.Add(MakeBatchSourceButton(sourceBox));
        panel.Children.Add(templateBox); panel.Children.Add(sourceRow); panel.Children.Add(mappingBox); panel.Children.Add(versionBox);
        var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Orders_BatchPlanDialogTitle"), Content = panel, PrimaryButtonText = UxText.Get("UxCode_Orders_BatchPlanPrimary"), CloseButtonText = UxText.Get("UxCode_Orders_TemplateSaveCancel"), DefaultButton = ContentDialogButton.Close };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        templateId = templateBox.Text.Trim(); source = sourceBox.Text.Trim(); mapping = mappingBox.Text.Trim(); versionText = versionBox.Text.Trim();
        if (templateId.Length == 0 || source.Length == 0 || mapping.Length == 0) { ShowStatus(UxText.Get("UxCode_Orders_BatchPlanRequired")); await ShowBatchPlanDialogAsync(templateId, source, mapping, versionText); return; }
        int? version = null;
        if (versionText.Length > 0)
        {
            if (!int.TryParse(versionText, out var parsedVersion) || parsedVersion <= 0) { ShowStatus(UxText.Get("UxCode_Orders_BatchPlanVersionInvalid")); await ShowBatchPlanDialogAsync(templateId, source, mapping, versionText); return; }
            version = parsedVersion;
        }
        ShowStatus(UxText.Get("UxCode_Orders_BatchPlanPending"));
        await Task.Yield();
        var response = bridge.PlanBatch(templateId, source, mapping, version);
        var plan = OrderBatchService.ReadPlan(response);
        if (response.Ok)
        {
            ShowStatus(plan is { } okPlan ? UxText.Format("UxCode_Orders_BatchPlanSummaryFormat", okPlan.Total, okPlan.ValidRows, okPlan.InvalidRows) + BatchPlanIssueText(okPlan) : UxText.Get("UxCode_Orders_BatchPlanCompleted"));
            return;
        }
        var failure = UxText.ErrorStatus(response.Error?.Code ?? "", response.Error?.Message ?? "", response.Error?.Fix ?? "");
        ShowStatus(plan is { } badPlan ? UxText.Format("UxCode_Orders_BatchPlanSummaryFormat", badPlan.Total, badPlan.ValidRows, badPlan.InvalidRows) + BatchPlanIssueText(badPlan) + " " + failure : failure);
        await ShowBatchPlanDialogAsync(templateId, source, mapping, versionText);
    }

    private async void OnBatchRun(object sender, RoutedEventArgs e)
    {
        try { await ShowBatchRunDialogAsync(); }
        catch (Exception ex) { App.ReportUiException(ex, "Orders.BatchRun"); }
    }

    private async Task ShowBatchRunDialogAsync()
    {
        var bridge = _svc.OrderBatches;
        if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_BatchBridgeUnavailable")); return; }
        var templateBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchPlanTemplateHeader"), PlaceholderText = "pt_..." };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(templateBox, UxText.Get("UxCode_Orders_BatchPlanTemplateHeader"));
        var sourceBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchPlanSourceHeader"), PlaceholderText = "inputs.csv / sources.json" };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(sourceBox, UxText.Get("UxCode_Orders_BatchPlanSourceHeader")); sourceBox.AllowDrop = true; sourceBox.DragOver += OnBatchSourceDragOver; sourceBox.Drop += OnBatchSourceDrop;
        var mappingBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchPlanMappingHeader"), PlaceholderText = "[{\"column\":\"title\",\"slot\":\"SLOT-01\"}]", AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 72 };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(mappingBox, UxText.Get("UxCode_Orders_BatchPlanMappingHeader"));
        var versionBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchPlanVersionHeader"), PlaceholderText = UxText.Get("UxCode_Orders_BatchPlanVersionHeader") };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(versionBox, UxText.Get("UxCode_Orders_BatchPlanVersionHeader"));
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Orders_BatchRunHelp"), TextWrapping = TextWrapping.Wrap });
        var sourceRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 }; sourceRow.Children.Add(sourceBox); sourceRow.Children.Add(MakeBatchSourceButton(sourceBox));
        panel.Children.Add(templateBox); panel.Children.Add(sourceRow); panel.Children.Add(mappingBox); panel.Children.Add(versionBox);
        var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Orders_BatchRunDialogTitle"), Content = panel, PrimaryButtonText = UxText.Get("UxCode_Orders_BatchRunPrimary"), CloseButtonText = UxText.Get("UxCode_Orders_TemplateSaveCancel"), DefaultButton = ContentDialogButton.Close };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        var templateId = templateBox.Text.Trim(); var source = sourceBox.Text.Trim(); var mapping = mappingBox.Text.Trim(); var versionText = versionBox.Text.Trim();
        if (templateId.Length == 0 || source.Length == 0 || mapping.Length == 0) { ShowStatus(UxText.Get("UxCode_Orders_BatchPlanRequired")); return; }
        int? version = null;
        if (versionText.Length > 0)
        {
            if (!int.TryParse(versionText, out var parsedVersion) || parsedVersion <= 0) { ShowStatus(UxText.Get("UxCode_Orders_BatchPlanVersionInvalid")); return; }
            version = parsedVersion;
        }
        await RunConfirmedBatchAsync(bridge, templateId, source, mapping, version);
    }

    private static string BatchPlanIssueText(OrderBatchPlanSummary plan)
    {
        if (plan.Issues.Count == 0) return "";
        var text = " " + UxText.Get("UxCode_Orders_BatchPlanIssuesPrefix") + string.Join("；", plan.Issues.Take(3).Select(i => UxText.Format("UxCode_Orders_BatchPlanIssueFormat", i.Row, i.Code, i.Message, i.Fix)));
        if (plan.Issues.Count > 3) text += " " + UxText.Format("UxCode_Orders_BatchPlanMoreIssuesFormat", plan.Issues.Count - 3);
        return text;
    }

    private async Task RunConfirmedBatchAsync(OrderBatchService bridge, string templateId, string source, string mapping, int? version)
    {
        ShowStatus(UxText.Get("UxCode_Orders_BatchRunPending"));
        await Task.Yield();
        var planResponse = bridge.PlanBatch(templateId, source, mapping, version);
        var plan = OrderBatchService.ReadPlan(planResponse);
        if (plan is null || !plan.Valid)
        {
            if (plan is not null) ShowStatus(UxText.Format("UxCode_Orders_BatchPlanSummaryFormat", plan.Total, plan.ValidRows, plan.InvalidRows) + BatchPlanIssueText(plan));
            if (plan is null || planResponse.Error is not null) ShowStatus(UxText.ErrorStatus(planResponse.Error?.Code ?? "", planResponse.Error?.Message ?? "", planResponse.Error?.Fix ?? ""));
            return;
        }
        var runResponse = bridge.RunBatch(templateId, source, mapping, version);
        var run = OrderBatchService.ReadRunSummary(runResponse);
        if (run is not null) { ShowStatus(UxText.Format("UxCode_Orders_BatchRunSummaryFormat", run.BatchId, run.Total, run.Succeeded, run.Failed, run.Queued)); return; }
        ShowStatus(UxText.ErrorStatus(runResponse.Error?.Code ?? "", runResponse.Error?.Message ?? "", runResponse.Error?.Fix ?? ""));
    }

    private async void OnBatchRetry(object sender, RoutedEventArgs e)
    {
        try { await ShowBatchRetryDialogAsync(); }
        catch (Exception ex) { App.ReportUiException(ex, "Orders.BatchRetry"); }
    }

    private async Task ShowBatchRetryDialogAsync()
    {
        var bridge = _svc.OrderBatches;
        if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_BatchBridgeUnavailable")); return; }
        var idBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchRetryIdHeader"), PlaceholderText = "ob_..." };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(idBox, UxText.Get("UxCode_Orders_BatchRetryIdHeader"));
        var rowBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchRetryRowHeader"), PlaceholderText = "1" };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(rowBox, UxText.Get("UxCode_Orders_BatchRetryRowHeader"));
        var sourceBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchRetrySourceHeader"), PlaceholderText = "inputs.csv / sources.json" };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(sourceBox, UxText.Get("UxCode_Orders_BatchRetrySourceHeader")); sourceBox.AllowDrop = true; sourceBox.DragOver += OnBatchSourceDragOver; sourceBox.Drop += OnBatchSourceDrop;
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Orders_BatchRetryHelp"), TextWrapping = TextWrapping.Wrap });
        var sourceRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 }; sourceRow.Children.Add(sourceBox); sourceRow.Children.Add(MakeBatchSourceButton(sourceBox));
        panel.Children.Add(idBox); panel.Children.Add(rowBox); panel.Children.Add(sourceRow);
        var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Orders_BatchRetryDialogTitle"), Content = panel, PrimaryButtonText = UxText.Get("UxCode_Orders_BatchRetryPrimary"), CloseButtonText = UxText.Get("UxCode_Orders_TemplateSaveCancel"), DefaultButton = ContentDialogButton.Close };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        var id = idBox.Text.Trim(); var rowText = rowBox.Text.Trim(); var source = sourceBox.Text.Trim();
        if (id.Length == 0 || rowText.Length == 0) { ShowStatus(UxText.Get("UxCode_Orders_BatchRetryRequired")); return; }
        if (!int.TryParse(rowText, out var row) || row < 1) { ShowStatus(UxText.Get("UxCode_Orders_BatchRetryRowInvalid")); return; }
        ShowStatus(UxText.Get("UxCode_Orders_BatchRetryPending"));
        await Task.Yield();
        var response = bridge.RetryBatch(id, row, source.Length > 0 ? source : null);
        var summary = OrderBatchService.ReadRunSummary(response);
        if (summary is not null)
        {
            var text = UxText.Format("UxCode_Orders_BatchRetrySummaryFormat", id, row, summary.Total, summary.Succeeded, summary.Failed, summary.Queued);
            if (response.Error is not null) text += " " + UxText.ErrorStatus(response.Error.Code, response.Error.Message, response.Error.Fix);
            ShowStatus(text); return;
        }
        ShowStatus(UxText.ErrorStatus(response.Error?.Code ?? "", response.Error?.Message ?? "", response.Error?.Fix ?? ""));
    }

    private async void OnBatchShow(object sender, RoutedEventArgs e)
    {
        try { await ShowBatchDetailDialogAsync(); }
        catch (Exception ex) { App.ReportUiException(ex, "Orders.BatchShow"); }
    }

    private async Task ShowBatchDetailDialogAsync()
    {
        var bridge = _svc.OrderBatches;
        if (bridge is null) { ShowStatus(UxText.Get("UxCode_Orders_BatchBridgeUnavailable")); return; }
        var idBox = new TextBox { Header = UxText.Get("UxCode_Orders_BatchRetryIdHeader"), PlaceholderText = "ob_..." };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(idBox, UxText.Get("UxCode_Orders_BatchRetryIdHeader"));
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Orders_BatchShowHelp"), TextWrapping = TextWrapping.Wrap });
        panel.Children.Add(idBox);
        var dialog = new ContentDialog { XamlRoot = XamlRoot, Title = UxText.Get("UxCode_Orders_BatchShowDialogTitle"), Content = panel, PrimaryButtonText = UxText.Get("UxCode_Orders_BatchShowPrimary"), CloseButtonText = UxText.Get("UxCode_Orders_TemplateSaveCancel"), DefaultButton = ContentDialogButton.Close };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        var id = idBox.Text.Trim();
        if (id.Length == 0) { ShowStatus(UxText.Get("UxCode_Orders_BatchShowRequired")); return; }
        ShowStatus(UxText.Get("UxCode_Orders_BatchShowPending"));
        await Task.Yield();
        var response = bridge.ShowBatch(id);
        var detail = OrderBatchService.ReadDetail(response);
        if (detail is null)
        {
            ShowStatus(response.Error is null ? UxText.Get("UxCode_Orders_BatchShowCompleted") : UxText.ErrorStatus(response.Error?.Code ?? "", response.Error?.Message ?? "", response.Error?.Fix ?? ""));
            return;
        }
        var text = UxText.Format("UxCode_Orders_BatchShowSummaryFormat", detail.BatchId, detail.Total, detail.Succeeded, detail.Failed, detail.Queued);
        if (detail.FailedRows.Count > 0)
        {
            text += " " + UxText.Get("UxCode_Orders_BatchShowFailedPrefix") + string.Join("；", detail.FailedRows.Take(5).Select(f => UxText.Format("UxCode_Orders_BatchShowFailedRowFormat", f.Row, f.Code, f.Message)));
            if (detail.FailedRows.Count > 5) text += " " + UxText.Format("UxCode_Orders_BatchShowMoreFormat", detail.FailedRows.Count - 5);
        }
        ShowStatus(text);
    }

}
