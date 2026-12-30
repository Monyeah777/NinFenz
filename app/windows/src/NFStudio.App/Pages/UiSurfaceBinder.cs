using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

/// <summary>A-03：把 Core 产出的声明式 UiSurface 机械套到同名控件（只认控件类型，不含业务判断/文案）。</summary>
internal static class UiSurfaceBinder
{
    public static void Apply(FrameworkElement host, UiSurface surface)
    {
        foreach (var binding in surface.Texts) ApplyText(host, binding);
        foreach (var binding in surface.Items) ApplyItems(host, binding);
        foreach (var binding in surface.Shown) ApplyShown(host, binding);
        foreach (var binding in surface.Enabled) ApplyEnabled(host, binding);
        foreach (var binding in surface.Selected) ApplySelected(host, binding);
    }

    private static void ApplyText(FrameworkElement host, UiText binding)
    {
        switch (host.FindName(binding.Control))
        {
            case TextBlock block: block.Text = binding.Text; break;
            case TextBox box when box.Text != binding.Text: box.Text = binding.Text; break;
            case Button button: button.Content = binding.Text; break;
        }
    }

    private static void ApplyItems(FrameworkElement host, UiItems binding)
    {
        if (host.FindName(binding.Control) is not ListView list) return;
        if (list.Items.Count == binding.Items.Count && list.Items.Cast<object>().SequenceEqual(binding.Items)) return;
        list.Items.Clear();
        foreach (var item in binding.Items) list.Items.Add(item);
    }

    private static void ApplyShown(FrameworkElement host, UiShown binding)
    {
        if (host.FindName(binding.Control) is UIElement element)
            element.Visibility = binding.Visible ? Visibility.Visible : Visibility.Collapsed;
    }

    private static void ApplyEnabled(FrameworkElement host, UiEnabled binding)
    {
        if (host.FindName(binding.Control) is Control control) control.IsEnabled = binding.Enabled;
    }

    private static void ApplySelected(FrameworkElement host, UiSelected binding)
    {
        if (host.FindName(binding.Control) is ListView list) list.SelectedIndex = binding.Index;
    }
}

/// <summary>A-03：键盘 Enter 的统一入口（只做键判定；动作由调用方给的委托决定）。</summary>
internal static class UiInput
{
    public static void OnEnter(KeyRoutedEventArgs e, Action action)
    {
        if (e.Key != Windows.System.VirtualKey.Enter) return;
        e.Handled = true;
        action();
    }
}

/// <summary>A-03：FrameworkElement 版的 OrderDetail 控件端口（FindName 读/写 + 导航到回槽向导）。</summary>
internal sealed class FrameworkElementOrderHost : IOrderDetailHost
{
    private readonly FrameworkElement _root;
    private readonly Action<string> _reflow;
    public FrameworkElementOrderHost(FrameworkElement root, Action<string> reflow) { _root = root; _reflow = reflow; }
    public string Text(string control) => _root.FindName(control) is TextBox box ? box.Text ?? "" : "";
    public bool Checked(string control) => _root.FindName(control) is CheckBox check && check.IsChecked == true;
    public int SelectedIndex(string control) => _root.FindName(control) is ListView list ? list.SelectedIndex : -1;
    public void Apply(UiSurface surface) => UiSurfaceBinder.Apply(_root, surface);
    public void FocusControl(string control)
    {
        if (_root.FindName(control) is not Control c) return;
        c.Focus(FocusState.Programmatic);
        (AutomationProperties.GetLabeledBy(c) ?? c).StartBringIntoView(new BringIntoViewOptions { VerticalAlignmentRatio = 0.3, AnimationDesired = false });
    }
    public void NavigateReflow(string orderId) => _reflow(orderId);
}

/// <summary>A-03：OrderParamFormView（Core typed）→ 参数表单控件；自动化名/ID 与字段名一致。</summary>
internal static class UiFormBinder
{
    public static bool Rebind(Panel panel, OrderParamFormView form, IDictionary<string, Control> controls, LocalDrafts drafts, string path)
    {
        drafts.Leave();
        controls.Clear();
        panel.Children.Clear();
        Build(panel, form.Fields, controls);
        static string Part(string s) => s.Length + ":" + s;
        var schema = string.Concat(form.Fields.Select(f => Part(f.Name) + Part(f.Kind.ToString()) + Part(string.Concat(f.Options.Select(Part)))));
        return drafts.Enter(Part(path) + Part(form.OrderId) + schema, controls.Values.ToArray());
    }

    public static void Build(Panel panel, IReadOnlyList<OrderParamFieldView> fields, IDictionary<string, Control> store)
    {
        foreach (var field in fields)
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
                var ck = new CheckBox { IsChecked = field.Checked };
                ctl = ck;
            }
            else
            {
                var textHint = UxText.Get("UxCode_OrderParam_TextFieldHint") + " " + UxText.Get("UxCode_Polish_FieldValues");
                var tb = new TextBox { Text = field.Text, PlaceholderText = textHint };
                AutomationProperties.SetHelpText(tb, textHint);
                ToolTipService.SetToolTip(tb, textHint);
                ctl = tb;
            }
            // Label in Name: the accessible name must contain the visible label.
            // field.Name remains the stable automation id/store key, not the spoken label.
            AutomationProperties.SetName(ctl, string.IsNullOrWhiteSpace(field.Label) ? field.Name : field.Label);
            AutomationProperties.SetLabeledBy(ctl, label);
            AutomationProperties.SetAutomationId(ctl, "ParamField_" + field.Name);
            store[field.Name] = ctl;
            panel.Children.Add(label);
            panel.Children.Add(ctl);
        }
    }

    /// <summary>A-03：把参数表单当前控件值收回 typed OrderParamInput（控件 → Core 写请求的唯一方向）。</summary>
    public static List<OrderParamInput> Collect(IDictionary<string, Control> controls)
    {
        var values = new List<OrderParamInput>();
        foreach (var kv in controls)
            if (kv.Value is ComboBox cb) values.Add(OrderParamInput.ForEnum(kv.Key, cb.SelectedItem as string));
            else if (kv.Value is CheckBox ck) values.Add(OrderParamInput.ForBoolean(kv.Key, ck.IsChecked == true));
            else if (kv.Value is TextBox tb) values.Add(OrderParamInput.ForJson(kv.Key, tb.Text ?? ""));
        return values;
    }
}
