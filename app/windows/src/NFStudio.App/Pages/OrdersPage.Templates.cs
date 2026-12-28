using Microsoft.UI.Xaml;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class OrdersPage
{
    private void InitializeTemplateListButton()
    {
        var templateListText = UxText.Get("UxCode_Orders_TemplateListButton");
        TemplateListButton.Content = templateListText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(TemplateListButton, templateListText);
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
}
