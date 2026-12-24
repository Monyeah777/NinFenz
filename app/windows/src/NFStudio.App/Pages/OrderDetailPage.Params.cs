using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Pages;

public sealed partial class OrderDetailPage
{
    // ---------------- V6-09 装配参数：从 param-table 自动生成控件（不手写字段清单） ----------------
    private readonly Dictionary<string, Control> _paramControls = new();
    private string _paramOrderId = "";

    private void BuildParamForm()
    {
        _paramControls.Clear();
        ParamFormPanel.Children.Clear();
        ParamStatusText.Text = "";
        if (_svc.Orders is null) return;
        var form = Panels().Param.Load(OrderIdText, _path);
        _paramOrderId = form.OrderId;
        if (!form.HasSchema)
        {
            ParamStatusText.Text = form.StatusText;
            ParamSaveButton.IsEnabled = false;
            return;
        }
        foreach (var field in form.Fields)
        {
            var label = new TextBlock { Text = field.Label, TextWrapping = TextWrapping.Wrap };
            Control ctl;
            if (field.Kind == OrderParamFieldKind.Enum)
            {
                var cb = new ComboBox();
                foreach (var option in field.Options) cb.Items.Add(option);
                cb.SelectedItem = field.SelectedOption;
                ctl = cb;
            }
            else if (field.Kind == OrderParamFieldKind.Boolean)
            {
                ctl = new CheckBox { IsChecked = field.Checked };
            }
            else
            {
                ctl = new TextBox { Text = field.Text };
            }
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(ctl, field.Name);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetAutomationId(ctl, "ParamField_" + field.Name);
            _paramControls[field.Name] = ctl;
            ParamFormPanel.Children.Add(label);
            ParamFormPanel.Children.Add(ctl);
        }
        ParamStatusText.Text = form.StatusText;
        ParamSaveButton.IsEnabled = form.CanSave;
    }

    private void SaveParams()
    {
        var values = new List<OrderParamInput>();
        foreach (var kv in _paramControls)
        {
            if (kv.Value is ComboBox cb) values.Add(OrderParamInput.ForEnum(kv.Key, cb.SelectedItem as string));
            else if (kv.Value is CheckBox ck) values.Add(OrderParamInput.ForBoolean(kv.Key, ck.IsChecked == true));
            else if (kv.Value is TextBox tb) values.Add(OrderParamInput.ForJson(kv.Key, tb.Text ?? ""));
        }
        var saved = Panels().Param.Save(_paramOrderId, values);
        ParamStatusText.Text = Panels().Param.StatusText;
        if (saved) Load();
    }
}
