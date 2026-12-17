using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-29 交付形态注册表 Studio 页：form-list 合并注册表（builtin longform/cards/qa + 已装域包 forms/*.json）
/// → 选单必选 delivery_form（未选提示；未知/冲突由核心 NF-DF-* 拒）→ 显示 units/order/target_formats/checks/source/digest
/// → 交付单元通用校验 issues（code/path/unit_id/message/fix）。全部只读，经 DeliveryFormService 调同一 core op。
/// 键盘：列表回车加载详情；按钮 AccessKey；读屏：AutomationProperties.Name + LiveSetting；状态文字化不只颜色。
/// UI smoke / WinUI 本机未实跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class DeliveryFormPage : Page
{
    private bool _loading;
    private JsonArray _forms = new();

    public DeliveryFormPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查 form/delivery 输入");

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.DeliveryForms?.Root ?? "(未就绪)") +
            " · 来源：builtin 内置数据 + <root>/domain_packs/installed/<pack>/forms/*.json（source/pack/path/form_digest 可追）";
        RefreshList();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void RefreshList()
    {
        if (AppServices.DeliveryForms is null)
        {
            StatusText.Text = "交付形态服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        _loading = true;
        FormList.Items.Clear();
        OrderFormBox.Items.Clear();
        IssueList.Items.Clear();
        FormDetailText.Text = "";
        CheckDigestText.Text = "";
        ErrorText.Text = "";
        var res = AppServices.DeliveryForms.List();
        if (res.Result is not JsonObject reg)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取交付形态注册表失败";
            _loading = false;
            return;
        }
        _forms = reg["forms"] as JsonArray ?? new JsonArray();
        foreach (var f in _forms)
        {
            if (f is not JsonObject o) continue;
            var src = o["source"] as JsonObject;
            var kind = S(src?["kind"]);
            var pack = S(src?["pack_id"]);
            var label = S(o["id"]) + "@" + S(o["version"]) + " · " + S(o["title"]) +
                " · 来源=" + kind + (pack.Length > 0 && pack != "builtin" ? ":" + pack : "") +
                " · digest=" + Short(S(o["form_digest"])) +
                " · required=" + ((o["required_units"] as JsonArray)?.Count ?? 0) +
                " · formats=" + S(o["target_formats"] is JsonArray tf ? tf.ToString() : null);
            FormList.Items.Add(label);
            OrderFormBox.Items.Add(label);
        }
        var counts = reg["counts"] as JsonObject;
        RegistryDigestText.Text = "registry_digest=" + S(reg["registry_digest"]) +
            " · forms=" + S(counts?["forms"]) + " · conflicts=" + S(counts?["conflicts"]) + " · invalid=" + S(counts?["invalid"]);
        foreach (var c in (reg["conflicts"] as JsonArray) ?? new JsonArray())
        {
            if (c is JsonObject co)
                FormList.Items.Add("CONFLICT [" + S(co["kind"]) + "] " + S(co["id"]) + " · " + S(co["message"]) + " → 修复：" + S(co["fix"]));
        }
        foreach (var iv in (reg["invalid"] as JsonArray) ?? new JsonArray())
        {
            if (iv is JsonObject io)
                FormList.Items.Add("INVALID " + S(io["path"]) + " · [" + S(io["code"]) + "] " + S(io["message"]) + " → 修复：" + S(io["fix"]));
        }
        StatusText.Text = "注册表已加载：forms=" + _forms.Count + "（只读；选择 delivery_form 后填写交付单元再点「校验交付」）";
        _loading = false;
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshList();

    private string SelectedId()
    {
        var line = (FormList.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length == 0 || line.StartsWith("CONFLICT") || line.StartsWith("INVALID")) return "";
        return line.Split(' ')[0].Split('@')[0];
    }

    private JsonObject? FormById(string id)
    {
        foreach (var f in _forms)
            if (f is JsonObject o && S(o["id"]) == id) return o;
        return null;
    }

    private void ShowSelected(string id)
    {
        if (id.Length == 0) return;
        var res = AppServices.DeliveryForms is null ? null : AppServices.DeliveryForms.Show(id);
        if (res is null || res.Result is not JsonObject r || r["form"] is not JsonObject o)
        {
            ErrorText.Text = res is null ? "服务未就绪" : Err(res);
            return;
        }
        var src = o["source"] as JsonObject;
        FormDetailText.Text = "形态 " + S(o["id"]) + "@" + S(o["version"]) + " · " + S(o["title"]) +
            "\nsource=" + S(src?["kind"]) + ":" + S(src?["pack_id"]) + " · path=" + S(src?["path"]) +
            "\nform_digest=" + S(o["form_digest"]) +
            "\nrequired_units=" + S(o["required_units"]) + " · order=" + S(o["order"]) +
            "\ntarget_formats=" + S(o["target_formats"]) + " · checks=" + S(o["checks"]);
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
            SelectedFormText.Text = "尚未选择交付形态：新建生产单必选 delivery_form（未选不得建单 NF-DF-007）";
            return;
        }
        var id = line.Split(' ')[0].Split('@')[0];
        var o = FormById(id);
        if (o is null) return;
        ShowSelected(id);
        SelectedFormText.Text = "已选 delivery_form=" + id + " · 必备单元=" + S(o["required_units"]) +
            " · 顺序=" + S(o["order"]) + " · 允许格式=" + S(o["target_formats"]) +
            "（建单时归档 id/version/form_digest/source/snapshot，之后改形态不静默改旧单）";
    }

    private static JsonArray SplitCsv(string s)
    {
        var arr = new JsonArray();
        foreach (var part in s.Replace('\n', ',').Replace('，', ',').Split(','))
        {
            var t = part.Trim();
            if (t.Length > 0) arr.Add(t);
        }
        return arr;
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        IssueList.Items.Clear();
        CheckDigestText.Text = "";
        if (AppServices.DeliveryForms is null) { StatusText.Text = "服务未就绪"; return; }
        var id = (OrderFormBox.SelectedItem?.ToString() ?? "").Trim();
        if (id.Length == 0)
        {
            StatusText.Text = "不通过：未选择交付形态（delivery_form 必选，缺选不静默通过）";
            SelectedFormText.Text = "尚未选择交付形态：新建生产单必选 delivery_form";
            return;
        }
        id = id.Split(' ')[0].Split('@')[0];
        var version = VersionBox.Text.Trim();
        var units = SplitCsv(UnitsBox.Text);
        var formats = FormatsBox.Text.Trim().Length == 0 ? null : SplitCsv(FormatsBox.Text);
        var res = AppServices.DeliveryForms.Check(id, units, formats, version.Length == 0 ? null : version);
        if (res.Result is not JsonObject rep)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "校验失败（未通过；见错误与修复）";
            return;
        }
        foreach (var it in (rep["issues"] as JsonArray) ?? new JsonArray())
        {
            if (it is not JsonObject io) continue;
            IssueList.Items.Add("[" + S(io["code"]) + "] path=" + S(io["path"]) + " · unit=" + S(io["unit_id"]) +
                " · " + S(io["message"]) + " → 修复：" + S(io["fix"]));
        }
        var passed = rep["passed"] is JsonValue pv && pv.TryGetValue<bool>(out var pb) && pb;
        StatusText.Text = passed ? "通过：交付单元满足形态 " + id : "不通过：issues=" + ((rep["issues"] as JsonArray)?.Count ?? 0) + "（按 issues 的 unit/path/fix 修后重新校验）";
        CheckDigestText.Text = "check_digest=" + S(rep["check_digest"]) + " · form_digest=" + S(rep["form_digest"]) +
            " · form=" + S(rep["form_id"]) + "@" + S(rep["form_version"]);
        if (rep["issues"] is JsonArray arr && arr.Count > 0 && ErrorText.Text.Length == 0)
            ErrorText.Text = "交付形态校验 issues=" + arr.Count + "（NF-DF-008 对应；逐条见列表）";
    }
}
