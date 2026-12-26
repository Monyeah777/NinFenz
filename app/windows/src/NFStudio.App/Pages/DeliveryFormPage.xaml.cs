using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.DeliveryForm;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-29 交付形态注册表 Studio 页：form-list 合并注册表（builtin longform/cards/qa + 已装域包 forms/*.json）
/// → 选单必选 delivery_form（未选提示；未知/冲突由核心 NF-DF-* 拒）→ 显示 units/order/target_formats/checks/source/digest
/// → 交付单元通用校验 issues（code/path/unit_id/message/fix）。全部只读，经 DeliveryFormService 调同一 core op。
/// 键盘：列表回车加载详情；按钮 AccessKey；读屏：AutomationProperties.Name + LiveSetting；状态文字化不只颜色。
/// UI smoke / WinUI 本机未实跑时在方案 §10 如实登记。
/// A-02：读/展示/校验路径经 Domain/DeliveryForm 的 typed view / parser / 文案 / ViewModel；页面不接触 JSON 节点。
/// </summary>
public sealed partial class DeliveryFormPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private bool _loading;
    private readonly DeliveryFormPageViewModel _vm = new();

    public DeliveryFormPage()
    {
        InitializeComponent();
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_DeliveryForm_RootTextFormat",
            _svc.DeliveryForms?.Root ?? UxText.Get("UxCode_DeliveryForm_RootNotInitialized"));
        RefreshList();
    }


    private void RefreshList()
    {
        if (_svc.DeliveryForms is null)
        {
            StatusText.Text = UxText.Format("UxCode_DeliveryForm_ServiceNotReadyFormat",
                _svc.Error ?? UxText.Get("UxCode_DeliveryForm_RetryLater"));
            return;
        }
        _loading = true;
        FormList.Items.Clear();
        OrderFormBox.Items.Clear();
        IssueList.Items.Clear();
        FormDetailText.Text = "";
        CheckDigestText.Text = "";
        ErrorText.Text = "";
        var res = _svc.DeliveryForms.List();
        var registry = DeliveryFormViewParser.Registry(res);
        if (registry is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_DeliveryForm_RegistryReadFailed");
            _loading = false;
            return;
        }
        _vm.AcceptRegistry(registry);
        foreach (var form in registry.Forms)
        {
            var label = DeliveryFormPageText.FormLabel(form);
            FormList.Items.Add(label);
            OrderFormBox.Items.Add(label);
        }
        RegistryDigestText.Text = DeliveryFormPageText.RegistryDigest(registry);
        foreach (var conflict in registry.Conflicts)
            FormList.Items.Add(DeliveryFormPageText.ConflictLine(conflict));
        foreach (var invalid in registry.Invalids)
            FormList.Items.Add(DeliveryFormPageText.InvalidLine(invalid));
        StatusText.Text = DeliveryFormPageText.Loaded(registry.FormsCount);
        _loading = false;
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshList();

    private string SelectedId()
    {
        var line = (FormList.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length == 0 || line.StartsWith("CONFLICT") || line.StartsWith("INVALID")) return "";
        return line.Split(' ')[0].Split('@')[0];
    }

    private void ShowSelected(string id)
    {
        if (id.Length == 0) return;
        var res = _svc.DeliveryForms is null ? null : _svc.DeliveryForms.Show(id);
        var form = res is null ? null : DeliveryFormViewParser.Form(res);
        if (form is null)
        {
            ErrorText.Text = res is null ? UxText.Get("UxCode_DeliveryForm_ServiceNotReady") : Err(res);
            return;
        }
        FormDetailText.Text = DeliveryFormPageText.Detail(form);
    }

    private void OnFormSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading) return;
        ShowSelected(SelectedId());
    }

    private void OnFormKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) ShowSelected(SelectedId());
    }

    private void OnShow(object sender, RoutedEventArgs e) => ShowSelected(SelectedId());

    private void OnOrderFormChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading) return;
        var line = (OrderFormBox.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length == 0)
        {
            SelectedFormText.Text = UxText.Get("UxCode_DeliveryForm_SelectBeforeNewOrder");
            return;
        }
        var id = line.Split(' ')[0].Split('@')[0];
        var o = _vm.FindForm(id);
        if (o is null) return;
        ShowSelected(id);
        SelectedFormText.Text = DeliveryFormPageText.Selected(id, o);
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        IssueList.Items.Clear();
        CheckDigestText.Text = "";
        if (_svc.DeliveryForms is null) { StatusText.Text = UxText.Get("UxCode_DeliveryForm_ServiceNotReady"); return; }
        var id = (OrderFormBox.SelectedItem?.ToString() ?? "").Trim();
        if (id.Length == 0)
        {
            StatusText.Text = UxText.Get("UxCode_DeliveryForm_NotPassedNoForm");
            SelectedFormText.Text = UxText.Get("UxCode_DeliveryForm_SelectRequiredForOrder");
            return;
        }
        id = id.Split(' ')[0].Split('@')[0];
        var draft = DeliveryFormCheckDraft.FromInputs(id, UnitsBox.Text, FormatsBox.Text, VersionBox.Text);
        var res = _svc.DeliveryForms.Check(draft.Id,
            DeliveryFormPayload.Array(draft.Units),
            DeliveryFormPayload.OptionalArray(draft.Formats),
            draft.Version);
        var rep = DeliveryFormViewParser.Check(res);
        if (rep is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_DeliveryForm_CheckFailed");
            return;
        }
        foreach (var issue in rep.Issues)
            IssueList.Items.Add(DeliveryFormPageText.IssueLine(issue));
        StatusText.Text = DeliveryFormPageText.CheckStatus(rep, id);
        CheckDigestText.Text = DeliveryFormPageText.CheckDigest(rep);
        if (rep.IssueCount > 0 && ErrorText.Text.Length == 0)
            ErrorText.Text = DeliveryFormPageText.CheckIssuesSummary(rep.IssueCount);
    }
}
